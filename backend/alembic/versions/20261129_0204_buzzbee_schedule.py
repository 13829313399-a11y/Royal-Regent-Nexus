"""Huaxing BuzzBee transition workbook and cell edit journal."""
from alembic import op
import sqlalchemy as sa

revision = "20261129_0204"
down_revision = "20261124_0203"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("buzzbee_schedule_books",
        sa.Column("id", sa.String(64), primary_key=True), sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("source", sa.LargeBinary(), nullable=False), sa.Column("layout", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False), sa.Column("last_digest", sa.String(64), nullable=False))
    op.create_table("buzzbee_schedule_rows",
        sa.Column("id", sa.String(64), primary_key=True), sa.Column("sheet", sa.String(16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False), sa.Column("identity", sa.String(64), nullable=False),
        sa.Column("link", sa.String(64), nullable=False), sa.Column("cells", sa.JSON(), nullable=False),
        sa.Column("baseline", sa.JSON(), nullable=False), sa.Column("versions", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.UniqueConstraint("sheet", "position", name="uq_buzzbee_schedule_position"))
    op.create_index("ix_buzzbee_schedule_rows_link", "buzzbee_schedule_rows", ["link"])
    op.create_table("buzzbee_schedule_edits",
        sa.Column("id", sa.String(64), primary_key=True), sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(255), nullable=False), sa.Column("at", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False), sa.Column("details", sa.JSON(), nullable=False))
    op.create_index("ix_buzzbee_schedule_edits_revision", "buzzbee_schedule_edits", ["revision"])


def downgrade():
    op.drop_table("buzzbee_schedule_edits")
    op.drop_table("buzzbee_schedule_rows")
    op.drop_table("buzzbee_schedule_books")
