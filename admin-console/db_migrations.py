"""Version checks, serialized Alembic upgrades and private pre-upgrade SQL backups."""
import csv
import gzip
import hashlib
import os
import subprocess
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parent
VERSION_TABLE = 'adm_schema_version'
LEDGER = sa.Table('adm_schema_revisions', sa.MetaData(),
    sa.Column('revision', sa.String(32), primary_key=True),
    sa.Column('checksum', sa.String(64), nullable=False),
    sa.Column('applied_at', sa.String(40), nullable=False))
TRACKING = {VERSION_TABLE, LEDGER.name}
SQLITE_LOCK = threading.RLock()

class MigrationError(RuntimeError):
    pass

def config(connection=None):
    cfg = Config(str(ROOT / 'alembic.ini'))
    if connection is not None:
        cfg.attributes['connection'] = connection
        cfg.attributes['on_version_apply'] = record_revision
    return cfg

def script():
    return ScriptDirectory.from_config(config())

def checksum(revision):
    digest = hashlib.sha256(Path(script().get_revision(revision).path).read_bytes().replace(b'\r\n', b'\n'))
    if revision == '0001_initial':
        digest.update((ROOT / 'migrations/schema_0001.py').read_bytes().replace(b'\r\n', b'\n'))
    return digest.hexdigest()

def record_revision(ctx, step, heads, run_args):
    if not step.is_upgrade:
        raise MigrationError('Use a reviewed SQL backup to restore an older schema.')
    revision = step.up_revision_id
    ctx.connection.execute(LEDGER.insert().values(revision=revision, checksum=checksum(revision),
        applied_at=datetime.now(timezone.utc).isoformat()))

def applied_revisions(connection):
    return MigrationContext.configure(connection, opts={'version_table': VERSION_TABLE}).get_current_heads()

def verify_checksums(connection, heads):
    if not heads:
        return
    try:
        required = {r.revision for head in heads for r in script().iterate_revisions(head, 'base')}
    except Exception as error:
        raise MigrationError('Database revision is unknown to this application; use the matching application version.') from error
    if LEDGER.name not in sa.inspect(connection).get_table_names():
        raise MigrationError('Migration history is missing; refusing an unverified schema version.')
    recorded = dict(connection.execute(sa.select(LEDGER.c.revision, LEDGER.c.checksum)).all())
    if set(recorded) != required:
        raise MigrationError('Migration history does not match the database version.')
    for revision in required:
        if recorded[revision] != checksum(revision):
            raise MigrationError('Applied migration was modified: ' + revision + '. Restore its released source and add a new revision.')

def status(engine):
    with engine.connect() as connection:
        heads = applied_revisions(connection)
        verify_checksums(connection, heads)
        target = script().get_current_head()
        history = [dict(r) for r in connection.execute(sa.select(LEDGER).order_by(LEDGER.c.applied_at)).mappings()] if heads else []
    return {'current': list(heads), 'head': target, 'ready': heads == (target,), 'history': history}

def compatible_type(actual, wanted, checks, column):
    if isinstance(wanted, sa.JSON):
        if isinstance(actual, sa.JSON):
            return True
        # MariaDB represents JSON as LONGTEXT guarded by json_valid().
        return (isinstance(actual, sa.Text) or actual.__class__.__name__ == 'LONGTEXT') and any('json_valid(' + column.lower() + ')' in
            str(c.get('sqltext', '')).lower().replace('`', '').replace('"', '').replace(' ', '') for c in checks)
    if isinstance(wanted, sa.Boolean):
        return isinstance(actual, sa.Boolean) or (actual.__class__.__name__ == 'TINYINT' and actual.display_width == 1)
    if isinstance(wanted, sa.Integer):
        return isinstance(actual, sa.Integer) and not getattr(actual, 'unsigned', False)
    if isinstance(wanted, sa.String):
        return isinstance(actual, sa.String) and actual.length == wanted.length
    return type(actual) is type(wanted)

def validate_schema(connection, metadata, legacy=False):
    """Check all existing owned tables before adopting; never stamp arbitrary tables."""
    inspector = sa.inspect(connection)
    existing = set(inspector.get_table_names())
    unexpected = {t for t in existing if t.startswith('adm_')} - set(metadata.tables) - TRACKING
    if unexpected:
        raise MigrationError('Unrecognized administration tables: ' + ', '.join(sorted(unexpected)))
    for table in metadata.sorted_tables:
        if table.name not in existing:
            if legacy:
                continue
            raise MigrationError('Missing table: ' + table.name)
        columns = {c['name']: c for c in inspector.get_columns(table.name)}
        optional = {'project_id'} if legacy and table.name == 'adm_users' else set()
        expected = set(table.columns.keys())
        if set(columns) - expected or expected - set(columns) - optional:
            raise MigrationError('Unexpected columns in ' + table.name)
        checks = inspector.get_check_constraints(table.name)
        if connection.dialect.name in ('mysql', 'mariadb'):
            # Some SQLAlchemy/MariaDB combinations omit inline JSON checks from reflection.
            checks += list(connection.execute(sa.text('''
                SELECT cc.CHECK_CLAUSE AS sqltext
                FROM information_schema.CHECK_CONSTRAINTS cc
                JOIN information_schema.TABLE_CONSTRAINTS tc
                  ON tc.CONSTRAINT_SCHEMA=cc.CONSTRAINT_SCHEMA AND tc.CONSTRAINT_NAME=cc.CONSTRAINT_NAME
                WHERE tc.CONSTRAINT_SCHEMA=DATABASE() AND tc.TABLE_NAME=:name AND tc.CONSTRAINT_TYPE='CHECK'
            '''), {'name': table.name}).mappings())
        for name, actual in columns.items():
            wanted = table.c[name]
            if actual['nullable'] != wanted.nullable or not compatible_type(actual['type'], wanted.type, checks, name):
                raise MigrationError('Incompatible column: ' + table.name + '.' + name)
        if set(inspector.get_pk_constraint(table.name)['constrained_columns']) != {c.name for c in table.primary_key}:
            raise MigrationError('Unexpected primary key: ' + table.name)
        def fk_key(columns, target_table, target_columns, action):
            return (tuple(columns), target_table, tuple(target_columns), 'CASCADE' if action == 'CASCADE' else (action if action not in (None, 'RESTRICT', 'NO ACTION') else 'RESTRICT'))
        expected_fks = {fk_key(f.column_keys, f.elements[0].column.table.name,
                              [e.column.name for e in f.elements], f.ondelete)
                        for f in table.foreign_key_constraints if all(k in columns for k in f.column_keys)}
        actual_fks = {fk_key(f['constrained_columns'], f['referred_table'], f['referred_columns'], f.get('options', {}).get('ondelete'))
                      for f in inspector.get_foreign_keys(table.name)}
        if legacy:
            expected_fks = {f for f in expected_fks if not (table.name == 'adm_users' and f[0] == ('project_id',))}
            actual_fks = {f for f in actual_fks if not (table.name == 'adm_users' and f == fk_key(['project_id'], 'adm_projects', ['id'], None))}
        if expected_fks != actual_fks:
            raise MigrationError('Unexpected foreign keys: ' + table.name)
        uniques = {tuple(u['column_names']) for u in inspector.get_unique_constraints(table.name)}
        wanted_uniques = {tuple(c.name for c in u.columns) for u in table.constraints if isinstance(u, sa.UniqueConstraint)}
        if uniques != wanted_uniques:
            raise MigrationError('Unexpected unique constraints: ' + table.name)
        indexes = {i['name']: (tuple(i['column_names']), i['unique']) for i in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if indexes.get(index.name) != (tuple(c.name for c in index.columns), index.unique):
                raise MigrationError('Missing or incompatible index: ' + index.name)
        if legacy and table.name == 'adm_users' and 'project_id' in columns:
            orphan = connection.execute(sa.text('''
                SELECT u.id FROM adm_users u LEFT JOIN adm_projects p ON p.id=u.project_id
                WHERE u.project_id IS NOT NULL AND p.id IS NULL LIMIT 1
            ''')).first()
            if orphan:
                raise MigrationError('User project references must be repaired before adding the foreign key.')

def legacy_metadata():
    from migrations.schema_0001 import metadata
    result = sa.MetaData()
    for table in metadata.sorted_tables:
        table.to_metadata(result)
    result.tables['adm_users'].append_column(sa.Column('project_id', sa.String(128), sa.ForeignKey('adm_projects.id'), nullable=True))
    return result

def require_current(engine, metadata):
    info = status(engine)
    if not info['ready']:
        raise MigrationError('Database upgrade required. Run: python migrate.py upgrade (application must be stopped).')
    with engine.connect() as connection:
        validate_schema(connection, metadata)

@contextmanager
def migration_lock(engine):
    with SQLITE_LOCK, engine.connect() as connection:
        mysql = engine.dialect.name in ('mysql', 'mariadb')
        if mysql:
            name = 'openvocs-schema-' + hashlib.sha256(engine.url.database.encode()).hexdigest()[:32]
            locked = connection.execute(sa.text('SELECT GET_LOCK(:name, 30)'), {'name': name}).scalar()
            connection.commit()
            if locked != 1:
                raise MigrationError('Another process is migrating this database.')
        elif engine.dialect.name != 'sqlite':
            raise MigrationError('Supported migration databases are MariaDB/MySQL and SQLite.')
        try:
            if not mysql:
                connection.exec_driver_sql('BEGIN IMMEDIATE')
            yield connection
            connection.commit()
        finally:
            if connection.in_transaction():
                connection.rollback()
            if mysql:
                connection.execute(sa.text('SELECT RELEASE_LOCK(:name)'), {'name': name})
                connection.commit()

def private_directory(path):
    path.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        result = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, text=True, check=True)
        sid = next(csv.reader(result.stdout.strip().splitlines()))[1]
        subprocess.run(['icacls', str(path), '/inheritance:r', '/grant:r', '*' + sid + ':(OI)(CI)F'],
                       capture_output=True, check=True)
    else:
        path.chmod(0o700)

def backup(connection, directory):
    """A restorable SQL dump of owned tables, using a consistent data snapshot."""
    directory = Path(directory).resolve()
    private_directory(directory)
    name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.sql.gz'
    path = directory / name
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as raw, gzip.open(raw, 'wt', encoding='utf-8', newline='\n') as output:
            if connection.dialect.name == 'sqlite':
                # The held BEGIN IMMEDIATE prevents writes during this dump.
                for line in connection.connection.driver_connection.iterdump():
                    output.write(line + '\n')
            else:
                connection.commit()
                connection.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                connection.exec_driver_sql('START TRANSACTION WITH CONSISTENT SNAPSHOT')
                quote = connection.dialect.identifier_preparer.quote
                driver = connection.connection.driver_connection
                with driver.cursor() as cursor:
                    cursor.execute('SELECT @@SESSION.sql_mode')
                    output.write('-- OPENVOCS administration pre-upgrade backup; restore while the application is stopped.\nSET NAMES utf8mb4;\n')
                    output.write(cursor.mogrify('SET SESSION sql_mode = %s;\n', (cursor.fetchone()[0],)))
                    output.write('SET FOREIGN_KEY_CHECKS=0;\n')
                    names = sorted(t for t in sa.inspect(connection).get_table_names() if t.startswith('adm_'))
                    for table in names:
                        quoted = quote(table)
                        cursor.execute('SHOW CREATE TABLE ' + quoted)
                        ddl = cursor.fetchone()[1]
                        output.write('DROP TABLE IF EXISTS ' + quoted + ';\n' + ddl + ';\n')
                        cursor.execute('SELECT * FROM ' + quoted)
                        columns = ','.join(quote(c[0]) for c in cursor.description)
                        insert = 'INSERT INTO ' + quoted + ' (' + columns + ') VALUES (' + ','.join(['%s'] * len(cursor.description)) + ');\n'
                        while True:
                            rows = cursor.fetchmany(500)
                            if not rows:
                                break
                            for row in rows:
                                output.write(cursor.mogrify(insert, row))
                    output.write('SET FOREIGN_KEY_CHECKS=1;\n')
                connection.rollback()
            output.flush()
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise

def upgrade(engine, metadata, target='head', backup_dir=None):
    scripts = script()
    destination = scripts.get_current_head() if target == 'head' else scripts.get_revision(target).revision
    with migration_lock(engine) as connection:
        heads = applied_revisions(connection)
        verify_checksums(connection, heads)
        if heads == (destination,):
            if destination == scripts.get_current_head():
                validate_schema(connection, metadata)
            return {'current': list(heads), 'changed': False, 'backup': None}
        if len(heads) > 1:
            raise MigrationError('Multiple database heads require a reviewed merge migration.')
        if heads and destination not in {r.revision for r in scripts.iterate_revisions('heads', heads[0])}:
            raise MigrationError('Downgrades are not automatic; restore a reviewed pre-upgrade SQL backup.')
        tables = set(sa.inspect(connection).get_table_names())
        if not heads:
            if tables & TRACKING:
                raise MigrationError('Incomplete migration history; inspect the database before retrying.')
            validate_schema(connection, legacy_metadata(), legacy=True)
        backup_path = None
        if any(t.startswith('adm_') for t in tables):
            if backup_dir is False:
                if engine.dialect.name != 'sqlite':
                    raise MigrationError('A pre-upgrade backup is mandatory for MariaDB.')
            else:
                backup_path = backup(connection, backup_dir or ROOT / '.backups/migrations')
        LEDGER.create(connection, checkfirst=True)
        command.upgrade(config(connection), destination)
        if destination == scripts.get_current_head():
            validate_schema(connection, metadata)
        verify_checksums(connection, applied_revisions(connection))
        return {'current': list(applied_revisions(connection)), 'changed': True,
                'backup': str(backup_path) if backup_path else None}
