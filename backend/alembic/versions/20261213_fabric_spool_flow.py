"""Track returnable thread cores separately from pre-cutover loans."""
import sqlalchemy as sa
from alembic import op

revision = '20261213_fabric_spool_flow'
down_revision = '20261207_fabric_periods'
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        'fabric_spool_flows',
        sa.Column('id', sa.String(80), primary_key=True),
        sa.Column('factory_id', sa.String(64), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('business_date', sa.String(10), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=False),
        sa.CheckConstraint("factory_id = 'huakang-c'", name='ck_fabric_flow_factory'),
        sa.UniqueConstraint('factory_id', 'sequence', name='uq_fabric_flow_sequence'),
    )


def downgrade():
    op.drop_table('fabric_spool_flows')
