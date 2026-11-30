"""Add the project scope of a user and ensure its foreign key exists."""
from alembic import op
import sqlalchemy as sa

revision = '0002_user_project'
down_revision = '0001_initial'
branch_labels = None
depends_on = None

def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    exists = 'project_id' in {c['name'] for c in inspector.get_columns('adm_users')}
    foreign_key = any(f['constrained_columns'] == ['project_id'] and
                      f['referred_table'] == 'adm_projects' and f['referred_columns'] == ['id']
                      for f in inspector.get_foreign_keys('adm_users'))
    if connection.dialect.name == 'sqlite':
        if not exists:
            # SQLite can add a nullable column and inline FK without rebuilding data.
            op.execute('ALTER TABLE adm_users ADD COLUMN project_id VARCHAR(128) NULL REFERENCES adm_projects(id)')
        elif not foreign_key:
            with op.batch_alter_table('adm_users') as batch:
                batch.create_foreign_key('fk_adm_users_project_id', 'adm_projects', ['project_id'], ['id'])
    else:
        if not exists:
            op.add_column('adm_users', sa.Column('project_id', sa.String(128), nullable=True))
        if not foreign_key:
            op.create_foreign_key('fk_adm_users_project_id', 'adm_users', 'adm_projects', ['project_id'], ['id'])

def downgrade():
    raise RuntimeError('Removing user project scopes can lose configuration. Restore the pre-upgrade SQL backup.')

