"""Retain verified P4 computation inputs independently of mutable production facts."""

from alembic import op
import sqlalchemy as sa
from app.migration_support.injection_planning_schema_0205 import define_tables
from app.migration_support.injection_planning_schema_0209 import add_solver_images

revision = "20261125_0209"
down_revision = "20261125_0208"
branch_labels = None
depends_on = None


def schema():
    metadata = sa.MetaData()
    define_tables(metadata)
    return add_solver_images(metadata)


def upgrade():
    schema().create(op.get_bind(), checkfirst=False)


def downgrade():
    table = schema()
    if op.get_bind().scalar(sa.select(sa.func.count()).select_from(table)):
        raise RuntimeError("仍有封存的求解输入，请先按授权归档")
    table.drop(op.get_bind())
