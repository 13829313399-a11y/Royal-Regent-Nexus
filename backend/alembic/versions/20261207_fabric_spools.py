"""Create the fabric warehouse's independent spool loan ledger."""
import sqlalchemy as sa
from alembic import op

revision = '20261207_fabric_spools'
down_revision = '20261206_fabric_budget'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'fabric_spool_ledger_state',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.CheckConstraint("factory_id = 'huakang-c'", name='ck_fabric_spool_state_factory'),
        sa.CheckConstraint('revision >= 0', name='ck_fabric_spool_state_revision'),
    )
    op.create_table(
        'fabric_spool_entries',
        sa.Column('request_id', sa.String(36), primary_key=True),
        sa.Column('factory_id', sa.String(64), sa.ForeignKey('fabric_spool_ledger_state.factory_id'), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('request_hash', sa.String(64), nullable=False),
        sa.Column('business_date', sa.Date(), nullable=False),
        sa.Column('party_key', sa.String(64), nullable=False),
        sa.Column('party_type', sa.String(8), nullable=False),
        sa.Column('party_name', sa.String(128), nullable=False),
        sa.Column('direction', sa.String(6), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('actor_id', sa.String(64), nullable=False),
        sa.Column('actor_name', sa.String(128), nullable=False),
        sa.Column('note', sa.String(500), nullable=False),
        sa.Column('occurred_at', sa.String(40), nullable=False),
        sa.UniqueConstraint('factory_id', 'sequence', name='uq_fabric_spool_sequence'),
        sa.CheckConstraint("party_type IN ('SUPPLIER', 'WORKSHOP')", name='ck_fabric_spool_party_type'),
        sa.CheckConstraint("direction IN ('LEND', 'RETURN')", name='ck_fabric_spool_direction'),
        sa.CheckConstraint('quantity BETWEEN 1 AND 1000000000', name='ck_fabric_spool_quantity'),
    )
    op.create_index('ix_fabric_spool_party_day', 'fabric_spool_entries',
                    ['factory_id', 'party_key', 'business_date', 'sequence'])


def downgrade():
    op.drop_index('ix_fabric_spool_party_day', table_name='fabric_spool_entries')
    op.drop_table('fabric_spool_entries')
    op.drop_table('fabric_spool_ledger_state')
