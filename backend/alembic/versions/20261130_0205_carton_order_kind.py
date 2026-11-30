"""Keep all new carton order kinds on the existing purchase order header."""
from alembic import op
import sqlalchemy as sa

revision = "20261130_0205"
down_revision = "20261129_0204"
branch_labels = None
depends_on = None


def upgrade():
    # Inline constraint works with SQLite ADD COLUMN without rebuilding a referenced table.
    op.add_column("carton_orders", sa.Column("order_kind", sa.String(16),
        sa.CheckConstraint("order_kind = 'REGULAR' OR (order_kind IN ('SAMPLE','WORKSHOP_MISC') AND quantity_basis = 'EXPLICIT')",
                           name="ck_carton_order_kind"), nullable=False, server_default="REGULAR"))
    op.add_column("carton_orders", sa.Column("requester_name", sa.String(128), nullable=False, server_default=""))
    op.add_column("carton_orders", sa.Column("workshop_id", sa.String(96), nullable=False, server_default=""))

    from app.models.carton_special_requests import archive_guard_statements
    for statement in archive_guard_statements(op.get_bind().dialect.name):
        op.execute(statement)


def downgrade():
    raise RuntimeError("订单类型及提报资料属于业务历史，请从验证过的备份恢复")
