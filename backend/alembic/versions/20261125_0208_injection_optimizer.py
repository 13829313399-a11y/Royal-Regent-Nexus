"""Add locally authorized solver jobs without rewriting planning or production facts."""

import sqlalchemy as sa
from alembic import op
from app.migration_support.injection_planning_schema_0205 import define_tables
from app.migration_support.injection_planning_schema_0208 import add_optimizer

revision = "20261125_0208"
down_revision = "20261125_0207"
branch_labels = None
depends_on = None


def schema():
    metadata = sa.MetaData()
    define_tables(metadata)
    return add_optimizer(metadata)


def upgrade():
    schema().create(op.get_bind(), checkfirst=False)


def downgrade():
    table = schema()
    if op.get_bind().scalar(sa.select(sa.func.count()).select_from(table)):
        raise RuntimeError("优化方案仍有试算或审计记录，请先按授权归档")
    table.drop(op.get_bind())
