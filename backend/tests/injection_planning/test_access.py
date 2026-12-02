from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.api.injection_planning import router
from app.core.config import settings
from app.db import get_db
from app.models.injection_planning import tables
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
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", False)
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


def test_employee_views_show_only_requested_factory_and_published_history(db, monkeypatch):
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", True)
    monkeypatch.setattr(settings, "injection_planning_huaxing_enabled", True)
    base = dict(base_revision=0, version=1, actor="planner", reason="test",
                anchor="2026-12-01T00:00:00+00:00", created_at="2026-12-01T00:00:00+00:00")
    for factory in ("huakang-a", "huaxing"):
        for status in ("published", "draft"):
            ident = f"{factory}-{status}"
            db.execute(tables["plans"].insert().values(
                **base, factory_id=factory, id=ident, status=status,
                published_at=base["anchor"] if status == "published" else None,
            ))
            if status == "published":
                db.execute(tables["published"].insert().values(factory_id=factory, id="current", plan_id=ident))
    db.commit()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app, base_url="http://testserver/api/injection-planning/")
    assert client.get("board", params={"factory_id": "huakang-a"}).status_code == 401
    employee = replace(operator(), grants=(), permissions=frozenset())
    app.dependency_overrides[get_current_user] = lambda: employee
    draft = dict(operation_id="employee-test", expected_revision=0, reason="test", anchor=base["anchor"])
    for factory in FACTORIES:
        query = {"factory_id": factory}
        access = client.get("access", params=query).json()
        assert access["enabled"] and set(access["actions"]) == {"board_read", "history_read"}
        assert not access["readiness_enabled"] and not access["optimizer_enabled"]
        published = f"{factory}-published" if factory in {"huakang-a", "huaxing"} else None
        assert client.get("board", params=query).json()["published"] == published
        history = client.get("history", params=query).json()["data"]
        assert [item["id"] for item in history] == ([published] if published else [])
        for path in ("history/sources", "schedule/drafts", "master/price_rule", "readiness"):
            assert client.get(path, params=query).status_code == 403
        assert client.post("daily/export", params=query, json={}).status_code == 403
        assert client.post("schedule/drafts", params=query, json=draft).status_code == 403
    for factory in ("group", "huakang-c", "huakang-d"):
        assert client.get("access", params={"factory_id": factory}).status_code == 403
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", False)
    assert client.get("board", params={"factory_id": "huakang-a"}).status_code == 403
    assert client.get("access", params={"factory_id": "huaxing"}).status_code == 403
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", True)
    app.dependency_overrides[get_current_user] = lambda: operator("huakang-a")
    assert client.post("schedule/drafts", params={"factory_id": "huakang-a"}, json=draft).status_code == 503
    assert set(db.scalars(select(tables["factories"].c.revision))) == {0}


def test_employee_views_respect_denies_and_existing_operating_scope(monkeypatch):
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", True)
    monkeypatch.setattr(settings, "injection_planning_huaxing_enabled", True)
    deny = AuthOverrideContext("d", "injection_planning:board_read", "deny", "huakang-a", "production")
    user = replace(operator(), overrides=(deny,))
    assert not Scope("huakang-a", user).allows("board_read")
    assert Scope("huakang-a", user).allows("history_read")
    assert Scope("huaxing", user).allows("board_read")
    assert Scope("huaxing", user).allows("plan_publish")
    assert Scope("huakang-a", replace(user, overrides=(replace(deny, valid_until="2000-01-01"),))).allows("board_read")
    assert not Scope("huaxing", replace(user, account_available=False)).allows("history_read")
    assert not Scope("huaxing", replace(user, permission_catalog_loaded=True)).allows("history_read")
    assert not Scope("huakang-a", operator("huakang-a")).enabled_for("plan_publish")
