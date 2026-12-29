"""Dedicated injection scheduling tables. No reads of trial or retired data."""
from alembic import op
import sqlalchemy as sa

revision = "20261229_injection_center"
down_revision = "20261224_shipping_fabric_merge"
branch_labels = None
depends_on = None

TABLES = tuple("injection_center_" + name for name in (
    "drafts", "masters", "shots", "changes", "releases", "shipments",
))


def upgrade():
    if not op.get_context().as_sql:
        db = op.get_bind()
        if db.dialect.name == "sqlite" and not db.connection.driver_connection.in_transaction:
            db.exec_driver_sql("BEGIN IMMEDIATE")
        present = set(sa.inspect(db).get_table_names()) & set(TABLES)
        if present:
            raise RuntimeError("Unversioned injection center tables exist. Preserve and reconcile before migration.")
    op.create_table(
        "injection_center_drafts",
        sa.Column("factory", sa.String(24), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_table(
        "injection_center_masters",
        sa.Column("factory", sa.String(24), primary_key=True),
        sa.Column("mold", sa.String(180), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_table(
        "injection_center_shots",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("line", sa.String(64), nullable=False),
        sa.Column("factory", sa.String(24), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("shift", sa.String(8), nullable=False),
        sa.Column("qty", sa.BigInteger(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("stamp", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
    )
    op.create_index("ix_center_shots_order_day", "injection_center_shots", ["line", "day"])
    op.create_table(
        "injection_center_changes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("factory", sa.String(24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(96), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("stamp", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.UniqueConstraint("factory", "version"),
        sa.UniqueConstraint("factory", "key"),
    )
    op.create_table(
        "injection_center_releases",
        sa.Column("factory", sa.String(24), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("stamp", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
    )
    op.create_table(
        "injection_center_shipments",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("origin", sa.String(24), nullable=False),
        sa.Column("target", sa.String(24), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Inspect scheduling data online before downgrade.")
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.exec_driver_sql("LOCK TABLE " + ", ".join(TABLES) + " IN ACCESS EXCLUSIVE MODE")
    elif db.dialect.name == "sqlite" and not db.connection.driver_connection.in_transaction:
        db.exec_driver_sql("BEGIN IMMEDIATE")
    for name in TABLES:
        if db.scalar(sa.text(f"SELECT 1 FROM {name} LIMIT 1")):
            raise RuntimeError("Injection center data exists. Disable the feature and preserve the database.")
    for name in reversed(TABLES):
        op.drop_table(name)
