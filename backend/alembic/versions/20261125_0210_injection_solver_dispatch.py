"""Durable solver handoff for independently operated API and worker processes."""

from alembic import op
import sqlalchemy as sa
from app.migration_support.injection_planning_schema_0205 import define_tables
from app.migration_support.injection_planning_schema_0208 import add_optimizer
from app.migration_support.injection_planning_schema_0210 import add_dispatch

revision = "20261125_0210"
down_revision = "20261125_0209"
branch_labels = None
depends_on = None


def schema():
    meta = sa.MetaData()
    define_tables(meta)
    add_optimizer(meta)
    return add_dispatch(meta)


def upgrade():
    schema().create(op.get_bind(), checkfirst=False)


def downgrade():
    table = schema()
    if op.get_bind().scalar(sa.select(sa.func.count()).select_from(table)):
        raise RuntimeError("仍有未结束的独立求解任务，请先排空或取消")
    table.drop(op.get_bind())
