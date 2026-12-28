"""Versioned master data, review records and takeover ledger."""
import sqlalchemy as sa
from alembic import op
from app.migration_support.injection_planning_schema_0205 import define_tables

revision = "20261125_0205"
down_revision = "20261125_0204"
branch_labels = None
depends_on = None


def upgrade():
    schema = sa.MetaData()
    tables = define_tables(schema)
    schema.create_all(op.get_bind(), checkfirst=False)
    op.bulk_insert(tables["factories"], [{"id": f, "revision": 0} for f in ("huaxing", "huakang-a", "huakang-b", "huadeng")])


def downgrade():
    schema = sa.MetaData()
    tables = define_tables(schema)
    db = op.get_bind()
    if any(db.execute(sa.select(sa.literal(1)).select_from(t).limit(1)).scalar()
           for k,t in tables.items() if k != "factories"):
        raise RuntimeError("接管域已有业务记录，须从迁移前完整备份恢复")
    schema.drop_all(db, checkfirst=False)
