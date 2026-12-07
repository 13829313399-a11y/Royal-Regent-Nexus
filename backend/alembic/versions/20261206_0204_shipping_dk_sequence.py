"""Persist the last issued DK cabinet number per factory and business day."""
from alembic import op
import sqlalchemy as sa

revision = '20261206_0204'
down_revision = '20261124_0203'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'shipping_dk_daily_numbers',
        sa.Column('factory_id', sa.String(64), primary_key=True),
        sa.Column('business_day', sa.String(10), primary_key=True),
        sa.Column('last_number', sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table('shipping_dk_daily_numbers')
