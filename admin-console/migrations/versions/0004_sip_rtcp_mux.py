"""Add per-line RTCP multiplexing policy; preserve separate RTP/RTCP by default."""
from alembic import op
import sqlalchemy as sa

revision = '0004_sip_rtcp_mux'
down_revision = '0003_sip_ptime'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('adm_sip_lines', sa.Column('rtcp_mux', sa.String(512), nullable=True, server_default='no'))


def downgrade():
    raise RuntimeError('Restore the pre-upgrade SQL backup to remove SIP multiplexing policy.')
