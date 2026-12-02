"""Register factory-scoped injection planning permissions without assigning roles."""
from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa

revision = "20261125_0204"
down_revision = "20261124_0203"
branch_labels = None
depends_on = None

ACTIONS = {
    "read": "查看注塑基础资料", "master_write": "维护机台、工模与工艺",
    "settings_write": "维护厂区配置", "import_preview": "解析与核对接管资料",
    "import_confirm": "确认接管期初及候选队列", "template_approve": "批准或停用字段映射",
    "source_download": "下载接管原件", "opening_correct": "冲正期初",
    "cost_read": "查看注塑成本", "cost_write": "维护注塑成本",
}


def upgrade():
    db = op.get_bind()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for order, (action, label) in enumerate(ACTIONS.items()):
        code = "injection_planning:" + action
        key = db.execute(sa.text("SELECT id FROM auth_permissions WHERE code=:code"), {"code": code}).scalar()
        if key is not None:
            raise RuntimeError("注塑权限命名空间已有记录，请核对迁移来源")
        if key is None:
            key = "perm-" + code.replace(":", "-")
            db.execute(sa.text("INSERT INTO auth_permissions (id,code,name,description) VALUES (:id,:code,:name,:description)"),
                       {"id": key, "code": code, "name": label, "description": label})
        if db.execute(sa.text("SELECT 1 FROM auth_permission_metadata WHERE permission_id=:id"), {"id": key}).scalar() is None:
            db.execute(sa.text("""INSERT INTO auth_permission_metadata
                (permission_id,module_code,action,risk_level,access_kind,scope_type,status,sort_order,created_at,updated_at)
                VALUES (:id,'injection_planning',:action,:risk,:kind,'factory_department','active',:n,:now,:now)"""),
                {"id": key, "action": action, "risk": "normal" if action == "read" else "high",
                 "kind": "read" if action in ("read", "cost_read") else "operate", "n": order, "now": now})


def downgrade():
    # A database with actual business grants must be restored from its pre-upgrade backup.
    db = op.get_bind()
    for action in ACTIONS:
        key = db.execute(sa.text("SELECT id FROM auth_permissions WHERE code=:code"),
                         {"code": "injection_planning:" + action}).scalar()
        for table in ("auth_role_permissions", "auth_user_permission_overrides", "auth_access_request_items"):
            if db.execute(sa.text(f"SELECT 1 FROM {table} WHERE permission_id=:id LIMIT 1"), {"id": key}).scalar():
                raise RuntimeError("存在试点权限记录，须使用迁移前备份恢复")
        db.execute(sa.text("DELETE FROM auth_permission_metadata WHERE permission_id=:id"), {"id": key})
        db.execute(sa.text("DELETE FROM auth_permissions WHERE id=:id"), {"id": key})
