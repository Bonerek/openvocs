"""Optional real MariaDB tests; explicitly provision two disposable test databases.

OPENVOCS_TEST_MARIADB_URL must name an EMPTY openvocs_migration_check_* database.
The same account must also own its EMPTY openvocs_migration_restore_* counterpart.
No application database is accepted; both disposable schemas are cleared at exit.
"""
import gzip
import os

import pytest
import sqlalchemy as sa
from pymysql.constants import CLIENT

import app
import db_migrations as migrations
from migrations.schema_0001 import metadata as baseline

URL = os.environ.get('OPENVOCS_TEST_MARIADB_URL')
pytestmark = pytest.mark.skipif(not URL, reason='Disposable MariaDB test databases are not configured')

def clear_test_schema(engine):
    assert engine.url.database.startswith(('openvocs_migration_check_', 'openvocs_migration_restore_'))
    with engine.connect() as connection:
        connection.exec_driver_sql('SET FOREIGN_KEY_CHECKS=0')
        for name in sa.inspect(connection).get_table_names():
            connection.exec_driver_sql('DROP TABLE ' + connection.dialect.identifier_preparer.quote(name))
        connection.exec_driver_sql('SET FOREIGN_KEY_CHECKS=1')
        connection.commit()

def test_real_mariadb_fresh_legacy_restore_and_partial_ddl(tmp_path, monkeypatch):
    url = sa.engine.make_url(URL)
    assert url.database.startswith('openvocs_migration_check_')
    restored_url = url.set(database=url.database.replace('openvocs_migration_check_', 'openvocs_migration_restore_', 1))
    engine = sa.create_engine(url, hide_parameters=True)
    restored = sa.create_engine(restored_url, hide_parameters=True, connect_args={'client_flag':CLIENT.MULTI_STATEMENTS})
    assert not sa.inspect(engine).get_table_names(), 'Test schema must initially be empty'
    assert not sa.inspect(restored).get_table_names(), 'Restore schema must initially be empty'
    try:
        # The real dialect must support creation, JSON reflection and concrete FK checks.
        migrations.upgrade(engine, app.metadata, backup_dir=tmp_path / 'backups')
        migrations.require_current(engine, app.metadata)
        assert not migrations.upgrade(engine, app.metadata)['changed']
        with engine.begin() as connection:
            with pytest.raises(sa.exc.IntegrityError):
                connection.execute(app.tables['users'].insert().values(id='invalid', version=1, project_id='missing'))
        clear_test_schema(engine)

        # Upgrade a legacy schema with actual rows and test SQL quoting during restore.
        baseline.create_all(engine)
        name = "O'Brien; mission \\ test\nUnicode Î©"
        with engine.begin() as connection:
            connection.execute(baseline.tables['adm_domains'].insert().values(id='domain', name=name, version=1))
            connection.execute(baseline.tables['adm_users'].insert().values(id='user', name=name, version=7, domain_id='domain'))
            connection.execute(baseline.tables['adm_user_credentials'].insert().values(user_id='user', password={'hash':'dummy','salt':'dummy'}))
        result = migrations.upgrade(engine, app.metadata, backup_dir=tmp_path / 'backups')
        migrations.require_current(engine, app.metadata)
        with engine.connect() as connection:
            assert connection.execute(sa.select(app.tables['users'].c.name)).scalar_one() == name
        with gzip.open(result['backup'], 'rt', encoding='utf-8') as source:
            dump = source.read()
        with restored.connect() as connection:
            cursor = connection.connection.driver_connection.cursor()
            cursor.execute(dump)
            while cursor.nextset():
                pass
            cursor.close()
            connection.commit()
            assert connection.exec_driver_sql('SELECT name,version FROM adm_users').one() == (name, 7)
            assert 'project_id' not in {c['name'] for c in sa.inspect(connection).get_columns('adm_users')}
        clear_test_schema(engine)

        # MariaDB DDL commits implicitly: a failed revision must remain retryable.
        callback = migrations.record_revision
        def fail_second_revision(ctx, step, heads, run_args):
            if step.up_revision_id == '0002_user_project':
                raise RuntimeError('Simulated failure after MariaDB DDL')
            return callback(ctx, step, heads, run_args)
        with monkeypatch.context() as patch:
            patch.setattr(migrations, 'record_revision', fail_second_revision)
            with pytest.raises(RuntimeError, match='after MariaDB DDL'):
                migrations.upgrade(engine, app.metadata, backup_dir=tmp_path / 'backups')
        assert migrations.status(engine)['current'] == ['0001_initial']
        migrations.upgrade(engine, app.metadata, backup_dir=tmp_path / 'backups')
        migrations.require_current(engine, app.metadata)
    finally:
        clear_test_schema(engine)
        clear_test_schema(restored)
        engine.dispose()
        restored.dispose()
