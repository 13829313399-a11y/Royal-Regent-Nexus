"""Keep shipment register exclusions separate from documents and dispatch receipts."""
from alembic import op
import sqlalchemy as sa

revision = '20261224_shipment_exclusions'
down_revision = '20261216_shipping_factories'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'shipping_shipment_exclusions',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('module', sa.String(32), primary_key=True),
        sa.Column('doc_id', sa.String(64), primary_key=True),
        sa.Column('revision', sa.String(64), nullable=False),
        sa.Column('excluded_by', sa.String(64), nullable=False),
        sa.Column('excluded_at', sa.String(40), nullable=False),
    )


def downgrade():
    op.drop_table('shipping_shipment_exclusions')
