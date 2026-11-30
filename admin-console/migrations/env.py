"""The application wrapper supplies the locked connection and credentials."""
from alembic import context

connection = context.config.attributes.get('connection')
if connection is None:
    raise RuntimeError('Use python migrate.py; direct Alembic commands bypass backups and locking.')
context.configure(connection=connection, version_table='adm_schema_version',
                  transaction_per_migration=True,
                  on_version_apply=context.config.attributes['on_version_apply'])
with context.begin_transaction():
    context.run_migrations()

