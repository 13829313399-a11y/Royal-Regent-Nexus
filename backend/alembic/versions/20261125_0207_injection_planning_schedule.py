"""Huaxing daily schedules, execution ledgers, private views and explicit IAM actions."""

from datetime import datetime, timezone
import sqlalchemy as sa
from alembic import op
from app.migration_support.injection_planning_schema_0205 import define_tables
from app.migration_support.injection_planning_schema_0207 import add_schedule

revision = "20261125_0207"
down_revision = "20261125_0206"
branch_labels = None
depends_on = None

PERMISSIONS = {
    "plan_read": "查看生产日计划",
    "plan_write": "编辑手工排程草稿",
    "plan_publish": "发布生产计划",
    "material_ready": "确认生产物料齐套",
    "execution_write": "登记生产与换模停机",
    "quality_confirm": "确认签板与试装",
    "report_write": "登记班次有效啤数",
    "report_correct": "更正班次报工",
    "board_read": "查看已发布车间大屏",
    "history_read": "查阅生产历史",
    "export": "导出日计划",
}


def schema():
    md = sa.MetaData()
    define_tables(md)
    return md, list(add_schedule(md).values())


def upgrade():
    db = op.get_bind()
    md, domain = schema()
    codes = ["injection_planning:" + a for a in PERMISSIONS]
    permissions, metadata = [
        sa.Table(name, sa.MetaData(), autoload_with=db)
        for name in ("auth_permissions", "auth_permission_metadata")
    ]
    if db.scalar(
        sa.select(permissions.c.id).where(permissions.c.code.in_(codes)).limit(1)
    ):
        raise RuntimeError("P2 权限已有同码记录，请核对来源")
    md.create_all(db, tables=domain, checkfirst=False)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for order, (action, label) in enumerate(PERMISSIONS.items(), start=10):
        code = "injection_planning:" + action
        ident = "perm-" + code.replace(":", "-")
        db.execute(
            permissions.insert().values(
                id=ident, code=code, name=label, description=label
            )
        )
        db.execute(
            metadata.insert().values(
                permission_id=ident,
                module_code="injection_planning",
                action=action,
                risk_level="normal"
                if action in ("plan_read", "board_read")
                else "high",
                access_kind="read" if action.endswith("_read") else "operate",
                scope_type="factory_department",
                status="active",
                sort_order=order,
                created_at=stamp,
                updated_at=stamp,
            )
        )


def downgrade():
    db = op.get_bind()
    md, domain = schema()
    ids = ["perm-injection_planning-" + a for a in PERMISSIONS]
    for table in domain:
        if db.scalar(sa.select(sa.literal(1)).select_from(table).limit(1)):
            raise RuntimeError("已有排产、执行或视图记录，请从备份恢复")
    for name in (
        "auth_role_permissions",
        "auth_user_permission_overrides",
        "auth_access_request_items",
    ):
        t = sa.Table(name, sa.MetaData(), autoload_with=db)
        if db.scalar(
            sa.select(sa.literal(1)).where(t.c.permission_id.in_(ids)).limit(1)
        ):
            raise RuntimeError("P2 授权已被引用，请从备份恢复")
    for name, col in (
        ("auth_permission_metadata", "permission_id"),
        ("auth_permissions", "id"),
    ):
        t = sa.Table(name, sa.MetaData(), autoload_with=db)
        db.execute(t.delete().where(t.c[col].in_(ids)))
    md.drop_all(db, tables=domain, checkfirst=False)
