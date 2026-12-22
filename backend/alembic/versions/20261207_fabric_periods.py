"""Version fabric month controls and preserve locking history."""
import sqlalchemy as sa
from alembic import op

revision = '20261207_fabric_periods'
down_revision = '20261207_fabric_spools'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'fabric_period_events',
        sa.Column('request_id', sa.String(36), primary_key=True),
        sa.Column('factory_id', sa.String(64), nullable=False),
        sa.Column('month', sa.String(7), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(12), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=False),
        sa.Column('request_hash', sa.String(64), nullable=False),
        sa.Column('actor_name', sa.String(128), nullable=False),
        sa.Column('actor_id', sa.String(64), nullable=False),
        sa.Column('occurred_at', sa.String(40), nullable=False),
        sa.UniqueConstraint('factory_id', 'month', 'revision', name='uq_fabric_period_revision'),
    )
    op.create_index('ix_fabric_period_month', 'fabric_period_events', ['factory_id', 'month', 'revision'])


def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM fabric_period_events LIMIT 1')).first():
        raise RuntimeError('账期参数与锁月已有审计记录，须先完成保留审计的迁移方案')
    op.drop_index('ix_fabric_period_month', table_name='fabric_period_events')
    op.drop_table('fabric_period_events')
