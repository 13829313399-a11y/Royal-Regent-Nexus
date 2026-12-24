"""Keep a manual dispatch receipt per factory, document and saved revision."""
from alembic import op
import sqlalchemy as sa

revision = '20261215_shipment_confirm'
down_revision = '20261208_po_prices'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'shipping_shipment_confirmations',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('doc_id', sa.String(64), primary_key=True),
        sa.Column('module', sa.String(32), primary_key=True),
        sa.Column('revision', sa.String(64), primary_key=True),
        sa.Column('so_number', sa.Text(), nullable=False),
        sa.Column('confirmed_by', sa.String(64), nullable=False),
        sa.Column('confirmed_by_name', sa.Text(), nullable=False),
        sa.Column('confirmed_at', sa.String(40), nullable=False),
    )


def downgrade():
    op.drop_table('shipping_shipment_confirmations')
