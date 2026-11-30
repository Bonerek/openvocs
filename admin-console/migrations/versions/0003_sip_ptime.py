"""Expose SIP transmit packetization per gateway, preserving the 20 ms default."""
from alembic import op
import sqlalchemy as sa

revision = '0003_sip_ptime'
down_revision = '0002_user_project'
branch_labels = None
depends_on = None

def upgrade():
    connection = op.get_bind()
    columns = {c['name']: c for c in sa.inspect(connection).get_columns('adm_sip_gateways')}
    if 'ptime_ms' not in columns:
        op.add_column('adm_sip_gateways', sa.Column('ptime_ms', sa.Integer(), nullable=True, server_default='20'))
    else:
        column = columns['ptime_ms']
        if not isinstance(column['type'], sa.Integer) or not column['nullable']:
            raise RuntimeError('Unexpected existing SIP packetization column')

def downgrade():
    raise RuntimeError('Removing SIP packetization loses configuration. Restore the pre-upgrade SQL backup.')
