"""Create or validate/adopt the existing pre-migration administration schema."""
from alembic import op
from migrations.schema_0001 import metadata

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    # All existing tables were checked before any DDL by the migration runner.
    # Missing tables also make this revision restartable after MariaDB partial DDL.
    metadata.create_all(op.get_bind(), checkfirst=True)

def downgrade():
    raise RuntimeError('Initial schema cannot be dropped by a downgrade. Restore the pre-upgrade SQL backup.')

