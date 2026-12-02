from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.injection_planning import router
from app.core.config import settings
from app.services.auth import (
    AuthContext,
    AuthGrantContext,
    AuthOverrideContext,
    get_current_user,
)
from app.services.injection_planning.authz import Scope
from app.services.injection_planning.catalog import CODES, FACTORIES


def operator(factory="huaxing"):
    grant = AuthGrantContext("pilot", "岗位", factory, "production", frozenset(CODES))
    return AuthContext(
        "test",
        "test",
        "测试",
        (),
        (),
        frozenset(CODES),
        (factory,),
        ("production",),
        (grant,),
    )


def test_raw_factory_and_enablement(monkeypatch):
    monkeypatch.setattr(settings, "injection_planning_huaxing_enabled", True)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    path = "/api/injection-planning/access"
    app.dependency_overrides[get_current_user] = operator
    for suffix in (
        "",
        "?factory_id=",
        "?factory_id=unknown",
        "?factory_id=huaxing&factory_id=huaxing",
    ):
        assert client.get(path + suffix).status_code == 422
    for factory in ("group", "huakang-c", "huakang-d", "huakang-b"):
        assert client.get(path, params={"factory_id": factory}).status_code == 403
    for factory in FACTORIES:
        app.dependency_overrides[get_current_user] = lambda: operator(factory)
        response = client.get(path, params={"factory_id": factory})
        assert response.status_code == 200
        assert response.json()["enabled"] is (factory == "huaxing")
        assert "cost_read" not in response.json()["actions"]


def test_explicit_grant_insufficient_when_denied_revoked_or_out_of_scope():
    user = operator()
    wild = replace(
        user.grants[0],
        role_code="admin",
        factory_id="*",
        department="*",
        permissions=frozenset(),
    )
    user = replace(user, grants=(wild,))
    assert not Scope("huaxing", user).allows("import_confirm")
    allow = AuthOverrideContext(
        "a", "injection_planning:import_confirm", "allow", "huaxing", "production"
    )
    user = replace(user, overrides=(allow,))
    assert Scope("huaxing", user).allows("import_confirm")
    assert not Scope("huakang-a", user).allows("import_confirm")
    assert not Scope(
        "huaxing",
        replace(user, overrides=(allow, replace(allow, id="d", effect="deny"))),
    ).allows("import_confirm")
    assert not Scope("huaxing", replace(user, account_available=False)).allows(
        "import_confirm"
    )
    assert not Scope("huaxing", replace(user, permission_catalog_loaded=True)).allows(
        "import_confirm"
    )
    assert not Scope(
        "huaxing", replace(user, overrides=(replace(allow, valid_until="2000-01-01"),))
    ).allows("import_confirm")
    assert not Scope(
        "huaxing",
        replace(
            operator(),
            grants=(replace(operator().grants[0], factory_ceiling=("huadeng",)),),
        ),
    ).allows("read")
