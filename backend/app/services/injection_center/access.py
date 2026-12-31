"""Use the same effective factory and action checks for the session and every API."""
from app.core.config import settings
from app.services.auth import AuthContext, can, has_factory_scope
from app.services.permission_codes import INJECTION_CENTER_MANAGE, INJECTION_CENTER_READ
from app.services.system_positions import SHIPPING_ADMIN_ROLE_ID

from . import PLANTS


def allowed(user: AuthContext, factory: str, *, managed: bool) -> bool:
    if factory not in PLANTS or not has_factory_scope(user, factory, exclude_role_id=SHIPPING_ADMIN_ROLE_ID):
        return False
    # A local SQLite trial retains its original factory login. Never infer a
    # managed permission from the visible menu, a production title or APP_ENV.
    return not managed or can(user, INJECTION_CENTER_MANAGE, factory, "production")


def can_view(user: AuthContext, factory: str, *, managed: bool) -> bool:
    return allowed(user, factory, managed=managed) or (
        factory in PLANTS and has_factory_scope(user, factory)
        and can(user, INJECTION_CENTER_READ, factory, "production")
    )


def visible_factories(user: AuthContext) -> list[str]:
    store = settings.injection_center_store
    if not store or user.force_password_change or not user.account_available:
        return []
    return [f for f in PLANTS if can_view(user, f, managed=store == "postgresql")]
