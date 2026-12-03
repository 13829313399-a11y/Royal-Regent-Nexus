from dataclasses import dataclass, replace
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from app.models.auth import AuthSession, AuthUserAuthorizationRevision
from app.services.auth import authenticated_session_user
from app.core.config import settings
from app.services.auth import AuthContext, authorization_decision, get_current_user
from app.services.internal_members import is_internal
from .catalog import ACTIONS, FACTORIES


EMPLOYEE_VIEWS = frozenset({"board_read", "history_read"})


def operating_factories() -> tuple[str, ...]:
    if settings.injection_planning_employee_operations_enabled:
        return FACTORIES
    return ("huaxing",) if settings.injection_planning_huaxing_enabled else ()


def revalidator(request, db):
    def verify(scope):
        session_id = getattr(request.state, "auth_session_id", None)
        if not session_id:
            raise HTTPException(401, "登录已失效")
        db.expire_all()
        session = db.scalar(
            select(AuthSession).where(AuthSession.id == session_id).with_for_update()
        )
        db.scalar(
            select(AuthUserAuthorizationRevision)
            .where(AuthUserAuthorizationRevision.user_id == scope.user.id)
            .with_for_update()
        )
        current = authenticated_session_user(
            db, session, method=request.method, path=request.url.path
        )
        if (
            current.id != scope.user.id
            or current.authorization_version != scope.user.authorization_version
            or (current.identity or {}).get("effective_context_key")
            != (scope.user.identity or {}).get("effective_context_key")
            or (current.identity or {}).get("employment_epoch")
            != (scope.user.identity or {}).get("employment_epoch")
        ):
            raise HTTPException(403, "任职或权限已更新，请重新核验")
        return Scope(scope.factory, current)

    return verify


@dataclass(frozen=True)
class Scope:
    factory: str
    user: AuthContext

    def employee_access(self, action: str) -> bool:
        return self.factory in FACTORIES and (
            (settings.injection_planning_employee_operations_enabled and action in ACTIONS)
            or (settings.injection_planning_employee_read_enabled and action in EMPLOYEE_VIEWS)
        ) and is_internal(self.user)

    def enabled_for(self, action: str) -> bool:
        return self.enabled or self.employee_access(action)

    def allows(self, action: str) -> bool:
        code = "injection_planning:" + action
        if self.employee_access(action):
            # Default access spans departments. An effective personal deny in the
            # selected factory must still apply to that action.
            allowed, source, _, _ = authorization_decision(self.user, code, self.factory)
            return allowed or source == "default"
        # Only concrete-factory assignments participate. Retain all denies,
        # including global denies, and evaluate dates and ceilings canonically.
        for dep in ACTIONS[action][1]:
            explicit = replace(
                self.user,
                grants=tuple(
                    g
                    for g in self.user.grants
                    if g.factory_id == self.factory
                    and g.department == dep
                    and code in g.permissions
                ),
                overrides=tuple(
                    o
                    for o in self.user.overrides
                    if o.effect == "deny"
                    or (o.factory_id == self.factory and o.department == dep)
                ),
            )
            if (
                authorization_decision(self.user, code, self.factory, dep)[0]
                and authorization_decision(explicit, code, self.factory, dep)[0]
            ):
                return True
        return False

    @property
    def enabled(self) -> bool:
        return self.factory in operating_factories()

    def require(self, *actions: str):
        if not all(self.allows(a) for a in actions):
            raise HTTPException(403, "当前厂区缺少该操作授权")
        if not all(self.enabled_for(a) for a in actions):
            raise HTTPException(503, "本厂尚未启用注塑接管")
        return self


def get_scope(request: Request, user: AuthContext = Depends(get_current_user)) -> Scope:
    values = request.query_params.getlist("factory_id")
    if len(values) != 1 or not values[0]:
        raise HTTPException(422, "请提供唯一明确的厂区")
    factory = values[0]
    if factory in ("group", "huakang-c", "huakang-d"):
        raise HTTPException(403, "该厂区不在注塑接管范围")
    if factory not in FACTORIES:
        raise HTTPException(422, "厂区标识无效")
    scope = Scope(factory, user)
    if not any(scope.allows(action) for action in ACTIONS):
        raise HTTPException(403, "当前厂区缺少试点授权")
    return scope
