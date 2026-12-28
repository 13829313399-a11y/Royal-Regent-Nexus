"""Keep fabric receipt budget revisions outside the warehouse stock ledger."""
import sqlalchemy as sa
from alembic import op

revision = "20261206_fabric_budget"
down_revision = "20261202_planning_merge"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "fabric_receipt_budgets",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("factory_id", sa.String(64), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount", sa.String(32), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("actor_name", sa.String(128), nullable=False),
        sa.Column("occurred_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("factory_id", "month", "revision", name="uq_fabric_budget_revision"),
        sa.CheckConstraint("factory_id = 'huakang-c'", name="ck_fabric_budget_factory"),
        sa.CheckConstraint("currency IN ('CNY','HKD','USD','EUR')", name="ck_fabric_budget_currency"),
        sa.CheckConstraint("CAST(amount AS NUMERIC) > 0", name="ck_fabric_budget_amount"),
    )


def downgrade():
    op.drop_table("fabric_receipt_budgets")
