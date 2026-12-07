"""Isolate workbook positions and edit receipts while retaining existing row IDs."""
from alembic import op
import sqlalchemy as sa

revision = "20261206_0207"
down_revision = "20261130_0206"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("buzzbee_schedule_rows") as batch:
        batch.add_column(sa.Column("book_id", sa.String(64), nullable=False, server_default="huaxing/buzzbee"))
        batch.drop_constraint("uq_buzzbee_schedule_position", type_="unique")
        batch.create_unique_constraint("uq_buzzbee_schedule_position", ["book_id", "sheet", "position"])
    with op.batch_alter_table("buzzbee_schedule_edits") as batch:
        batch.add_column(sa.Column("book_id", sa.String(64), nullable=False, server_default="huaxing/buzzbee"))
        batch.create_index("ix_buzzbee_schedule_edits_book_id", ["book_id"])


def downgrade():
    raise RuntimeError("请使用迁移前的数据库备份恢复，避免合并不同客户的排期")
