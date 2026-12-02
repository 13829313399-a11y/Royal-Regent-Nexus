"""Allow only the old in-flight carton requests to finish on their original documents."""
from alembic import op
import sqlalchemy as sa

revision = "20261130_0206"
down_revision = "20261130_0205"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "carton_special_continuations",
        sa.Column("request_id", sa.String(96), primary_key=True),
        sa.Column("factory_id", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["request_id", "factory_id"],
                                ["carton_special_requests.id", "carton_special_requests.factory_id"]),
    )
    op.execute(sa.text("""
        INSERT INTO carton_special_continuations (request_id, factory_id)
        SELECT id, factory_id FROM carton_special_requests
        WHERE kind IN ('SAMPLE', 'WORKSHOP_MISC')
          AND status IN ('SUBMITTED', 'SENT', 'QUOTED', 'READY', 'PARTIALLY_RECEIVED')
    """))
    from app.models.carton_legacy_guards import continuation_guard_statements
    for statement in continuation_guard_statements(op.get_bind().dialect.name):
        op.execute(statement)


def downgrade():
    raise RuntimeError("旧纸箱在办单可能已经收尾，请从验证过的升级前备份恢复")
