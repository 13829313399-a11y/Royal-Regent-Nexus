"""Keep the exact workbooks produced by each fabric month lock."""
import sqlalchemy as sa
from alembic import op

revision = '20261216_fabric_archive'
down_revision = '20261215_fabric_merge'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'fabric_month_archives',
        sa.Column('request_id', sa.String(36), sa.ForeignKey('fabric_period_events.request_id'), primary_key=True),
        sa.Column('content', sa.LargeBinary(), nullable=False),
    )


def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM fabric_month_archives LIMIT 1')).first():
        raise RuntimeError('已存有锁月原版报表，须先完成保留原件的迁移方案')
    op.drop_table('fabric_month_archives')
