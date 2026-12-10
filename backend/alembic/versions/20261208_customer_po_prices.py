"""Versioned customer PO price references, isolated by factory and customer."""
from alembic import op
import sqlalchemy as sa
revision = '20261208_po_prices'
down_revision = '20261207_schedule_merge'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('customer_po_price_references',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('customer_code', sa.String(64), primary_key=True),
        sa.Column('revision', sa.Integer(), primary_key=True),
        sa.Column('file_name', sa.String(255), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('actor', sa.String(255), nullable=False),
        sa.Column('created_at', sa.String(40), nullable=False),
        sa.Column('entries', sa.JSON(), nullable=False),
        sa.Column('content', sa.LargeBinary(), nullable=False),
        sa.CheckConstraint('revision > 0', name='ck_po_price_revision'))


def downgrade():
    op.drop_table('customer_po_price_references')
