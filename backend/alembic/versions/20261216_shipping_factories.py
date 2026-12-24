"""Factory-local shipping aliases, revision history and permanent usage marks."""
from alembic import op
import sqlalchemy as sa

revision = '20261216_shipping_factories'
down_revision = '20261215_shipment_confirm'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'shipping_factory_mappings',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('data_json', sa.Text(), nullable=False),
        sa.Column('history_json', sa.Text(), nullable=False),
        sa.Column('used_at', sa.String(40), nullable=False),
    )


def downgrade():
    op.drop_table('shipping_factory_mappings')
