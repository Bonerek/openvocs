"""Exercise real migration paths, not metadata.create_all as a substitute."""
import gzip
import sqlite3

import pytest
import sqlalchemy as sa

import app
import db_migrations as migrations
from migrations.schema_0001 import metadata as baseline

@pytest.fixture
def database(tmp_path):
    engine = sa.create_engine('sqlite:///' + str(tmp_path / 'schema.db'))
    @sa.event.listens_for(engine, 'connect')
    def foreign_keys(connection, record):
        connection.execute('PRAGMA foreign_keys=ON')
    yield engine
    engine.dispose()

def legacy_data(engine, metadata=baseline):
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(metadata.tables['adm_domains'].insert().values(id='domain', version=1, name='Original domain'))
        connection.execute(metadata.tables['adm_projects'].insert().values(id='project', version=1, domain_id='domain'))
        connection.execute(metadata.tables['adm_users'].insert().values(id='user', version=7, name='Original user', domain_id='domain'))
        connection.execute(metadata.tables['adm_user_credentials'].insert().values(user_id='user', password={'hash':'retained-hash','salt':'retained-salt'}))

def test_fresh_database_uses_revision_chain_and_real_foreign_key(database):
    result = migrations.upgrade(database, app.metadata, backup_dir=False)
    assert result == {'current':['0004_sip_rtcp_mux'], 'changed':True, 'backup':None}
    migrations.require_current(database, app.metadata)
    assert [r['revision'] for r in migrations.status(database)['history']] == ['0001_initial','0002_user_project','0003_sip_ptime','0004_sip_rtcp_mux']
    with database.begin() as connection:
        with pytest.raises(sa.exc.IntegrityError):
            connection.execute(app.tables['users'].insert().values(id='invalid', version=1, project_id='missing'))

def test_legacy_upgrade_preserves_rows_credentials_and_restorable_backup(database, tmp_path):
    legacy_data(database)
    result = migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    migrations.require_current(database, app.metadata)
    with database.connect() as connection:
        user = connection.execute(sa.select(app.tables['users'])).mappings().one()
        assert user['id']=='user' and user['name']=='Original user' and user['version']==7 and user['project_id'] is None
        assert connection.execute(sa.select(app.credentials.c.password)).scalar_one() == {'hash':'retained-hash','salt':'retained-salt'}
    restored = sqlite3.connect(tmp_path / 'restored.db')
    with gzip.open(result['backup'], 'rt', encoding='utf-8') as dump:
        restored.executescript(dump.read())
    assert restored.execute('SELECT name,version FROM adm_users').fetchone() == ('Original user',7)
    assert 'project_id' not in {row[1] for row in restored.execute('PRAGMA table_info(adm_users)')}
    restored.close()

def test_current_unversioned_schema_is_adopted_without_recreating_data(database, tmp_path):
    legacy_data(database, migrations.legacy_metadata())
    with database.begin() as connection:
        connection.execute(app.tables['users'].update().values(project_id='project'))
    migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    with database.connect() as connection:
        assert connection.execute(sa.select(app.tables['users'].c.project_id)).scalar_one() == 'project'

def test_repeated_upgrade_is_read_only(database, tmp_path):
    legacy_data(database)
    migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    before = migrations.status(database)
    result = migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    assert not result['changed'] and result['backup'] is None
    assert migrations.status(database) == before
    assert len(list((tmp_path / 'backups').glob('*.sql.gz'))) == 1

def test_startup_refuses_unversioned_database_without_mutating_it(database, monkeypatch):
    legacy_data(database)
    monkeypatch.setattr(app, 'engine', database)
    with pytest.raises(migrations.MigrationError, match='upgrade required'):
        app.initialize()
    assert migrations.VERSION_TABLE not in sa.inspect(database).get_table_names()
    assert 'project_id' not in {c['name'] for c in sa.inspect(database).get_columns('adm_users')}

def test_older_revision_is_upgradeable_but_application_requires_head(database):
    migrations.upgrade(database, app.metadata, target='0001_initial', backup_dir=False)
    with pytest.raises(migrations.MigrationError, match='upgrade required'):
        migrations.require_current(database, app.metadata)
    migrations.upgrade(database, app.metadata, backup_dir=False)
    migrations.require_current(database, app.metadata)

@pytest.mark.parametrize('change',[
    'ALTER TABLE adm_users ADD COLUMN unknown_field TEXT',
    'CREATE TABLE adm_unknown (id TEXT PRIMARY KEY)',
    'ALTER TABLE adm_users RENAME COLUMN name TO incompatible_name',
])
def test_unrecognized_legacy_schema_is_rejected_before_writes(database, tmp_path, change):
    legacy_data(database)
    with database.begin() as connection:
        connection.exec_driver_sql(change)
    with pytest.raises(migrations.MigrationError):
        migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    assert migrations.VERSION_TABLE not in sa.inspect(database).get_table_names()
    assert not (tmp_path / 'backups').exists()
    with database.connect() as connection:
        assert connection.exec_driver_sql('SELECT version FROM adm_users').scalar_one() == 7

def test_changed_applied_revision_is_rejected(database):
    migrations.upgrade(database, app.metadata, backup_dir=False)
    with database.begin() as connection:
        connection.execute(migrations.LEDGER.update().where(migrations.LEDGER.c.revision=='0001_initial').values(checksum='0'*64))
    with pytest.raises(migrations.MigrationError, match='migration was modified'):
        migrations.require_current(database, app.metadata)
    with pytest.raises(migrations.MigrationError):
        migrations.upgrade(database, app.metadata, backup_dir=False)

def test_unknown_future_revision_is_not_downgraded(database):
    migrations.upgrade(database, app.metadata, backup_dir=False)
    with database.begin() as connection:
        connection.exec_driver_sql("UPDATE adm_schema_version SET version_num='future_release'")
    with pytest.raises(migrations.MigrationError, match='revision is unknown'):
        migrations.upgrade(database, app.metadata, backup_dir=False)

def test_backup_failure_prevents_schema_changes(database, monkeypatch, tmp_path):
    legacy_data(database)
    def failed_backup(*args):
        raise OSError('Backup storage is unavailable')
    monkeypatch.setattr(migrations, 'backup', failed_backup)
    with pytest.raises(OSError, match='Backup storage'):
        migrations.upgrade(database, app.metadata, backup_dir=tmp_path / 'backups')
    assert migrations.VERSION_TABLE not in sa.inspect(database).get_table_names()
    assert 'project_id' not in {c['name'] for c in sa.inspect(database).get_columns('adm_users')}

def test_sqlite_migration_failure_does_not_advance_history(database, monkeypatch):
    migrations.upgrade(database, app.metadata, target='0001_initial', backup_dir=False)
    def failed_revision(*args, **kwargs):
        raise RuntimeError('Simulated migration failure')
    monkeypatch.setattr(migrations, 'record_revision', failed_revision)
    with pytest.raises(RuntimeError, match='Simulated migration failure'):
        migrations.upgrade(database, app.metadata, backup_dir=False)
    assert migrations.status(database)['current'] == ['0001_initial']
    assert 'project_id' not in {c['name'] for c in sa.inspect(database).get_columns('adm_users')}

def test_orphaned_legacy_project_is_rejected_before_schema_changes(database):
    legacy_data(database)
    with database.begin() as connection:
        connection.exec_driver_sql('ALTER TABLE adm_users ADD COLUMN project_id VARCHAR(128)')
        connection.exec_driver_sql("UPDATE adm_users SET project_id='missing'")
    with pytest.raises(migrations.MigrationError, match='project references'):
        migrations.upgrade(database, app.metadata, backup_dir=False)
    assert migrations.VERSION_TABLE not in sa.inspect(database).get_table_names()

def test_sip_packetization_migration_preserves_gateways(database):
    migrations.upgrade(database, app.metadata, target='0002_user_project', backup_dir=False)
    with database.begin() as connection:
        connection.exec_driver_sql("INSERT INTO adm_nodes (id,version,name) VALUES ('node',3,'Node')")
        connection.exec_driver_sql("INSERT INTO adm_sip_gateways (id,version,name,node_id,sip_port) VALUES ('gateway',7,'Existing gateway','node',5060)")
    migrations.upgrade(database, app.metadata, backup_dir=False)
    with database.connect() as connection:
        row=connection.execute(sa.select(app.tables['sip_gateways'])).mappings().one()
        assert row['ptime_ms']==20 and row['version']==7 and row['name']=='Existing gateway' and row['sip_port']==5060


def test_rtcp_mux_migration_preserves_line_ports(database):
    migrations.upgrade(database, app.metadata, target='0003_sip_ptime', backup_dir=False)
    with database.begin() as connection:
        connection.exec_driver_sql("INSERT INTO adm_nodes (id,version) VALUES ('n',1)")
        connection.exec_driver_sql("INSERT INTO adm_sip_gateways (id,version,node_id) VALUES ('g',2,'n')")
        connection.exec_driver_sql("INSERT INTO adm_loops (id,version) VALUES ('l',1)")
        connection.exec_driver_sql("INSERT INTO adm_sip_lines (id,version,gateway_id,loop_id,rtp_port) VALUES ('s',7,'g','l',52256)")
    migrations.upgrade(database, app.metadata, backup_dir=False)
    with database.connect() as connection:
        line=connection.execute(sa.select(app.tables['sip_lines'])).mappings().one()
        assert line['rtcp_mux']=='no' and line['rtp_port']==52256 and line['version']==7
