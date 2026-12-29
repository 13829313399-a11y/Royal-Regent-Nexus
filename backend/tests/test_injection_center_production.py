"""Formal scheduling access, reversible empty install, and real PostgreSQL races."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import importlib
from io import BytesIO
import json
import os
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.api.injection_center import export, intake, router, simulate, standards
from app.core.config import settings
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.models.injection_center import Change, Draft, Shot, verify_schema
from app.services.auth import (
    AuthContext, AuthGrantContext, AuthOverrideContext, ROLE_PERMISSIONS,
    get_current_user, to_auth_response,
)
from app.services import iam
from app.services.injection_center import PLANTS, access, catalog, catalog_excel, service
from app.services.permission_codes import INJECTION_CENTER_MANAGE as MANAGE
from app.services.permission_scope_policy import permission_scope_policy
from app.services.system_positions import SHIPPING_ADMIN_ROLE_ID
from test_injection_center import A, B, assign, entry, order, post, station

REGULAR = AuthGrantContext("ic", "排期员", A, "production", frozenset({MANAGE}))
ADMIN = AuthGrantContext("admin", "系统管理员", "*", "*", frozenset(), role_code="admin")
DENY = AuthOverrideContext("denied", MANAGE, "deny", A, "production")


def operator(*grants, overrides=()):
    return AuthContext(
        id="ic-staff", username="ic-staff", display_name="排产验收",
        roles=(), role_codes=(), permissions=frozenset(),
        factory_scopes=tuple(g.factory_id for g in grants), department_scopes=("production",),
        grants=grants, overrides=overrides, active_permission_codes=frozenset({MANAGE}),
        permission_catalog_loaded=True,
    )


def test_permission_is_opt_in_and_does_not_inherit_shipping_or_manager_scope(monkeypatch):
    assert {role for role, codes in ROLE_PERMISSIONS.items() if MANAGE in codes} == {"admin"}
    assert permission_scope_policy(MANAGE).departments == ("production",)
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://localhost/example")
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "injection_center_local_trial", False)
    monkeypatch.setattr(settings, "injection_center_enabled", False)
    monkeypatch.setattr(settings, "injection_center_postgres_enabled", False)
    assert to_auth_response(operator(ADMIN)).injection_center_factories == []
    monkeypatch.setattr(settings, "injection_center_postgres_enabled", True)
    assert set(to_auth_response(operator(ADMIN)).injection_center_factories) == set(PLANTS)
    assert to_auth_response(operator(REGULAR)).injection_center_factories == [A]
    assert set(access.visible_factories(operator(ADMIN, overrides=(DENY,)))) == set(PLANTS) - {A}
    allow = replace(DENY, effect="allow")
    basic = replace(REGULAR, permissions=frozenset())
    assert access.visible_factories(operator(basic, overrides=(allow,))) == [A]
    assert access.visible_factories(operator(replace(basic, role_id=SHIPPING_ADMIN_ROLE_ID), overrides=(allow,))) == []
    assert access.visible_factories(operator(basic, overrides=(allow, DENY))) == []
    assert access.visible_factories(operator(replace(basic, factory_id=B), overrides=(allow,))) == []
    for person in (
        operator(basic), operator(replace(REGULAR, department="engineering")),
        operator(replace(REGULAR, valid_until="2000-01-01 00:00:00")),
        operator(replace(REGULAR, valid_from="2099-01-01 00:00:00")),
        operator(replace(REGULAR, factory_ceiling=(B,))),
        replace(operator(ADMIN), active_permission_codes=frozenset()),
        replace(operator(ADMIN), account_available=False), replace(operator(ADMIN), force_password_change=True),
    ):
        assert access.visible_factories(person) == []


def test_wildcard_grants_never_expand_scheduling_and_denials_still_apply(monkeypatch):
    role = replace(REGULAR, unrestricted_department=True, scope_mode="cross_factory_read")
    def employee(grant=role, *overrides):
        return replace(operator(grant, overrides=overrides), factory_scopes=("*",))
    def plants(user):
        return {f for f in PLANTS if access.allowed(user, f, managed=True)}
    assert plants(employee()) == {A}
    assert plants(employee(replace(role, scope_mode="cross_factory_operate"))) == {A}
    assert plants(employee(replace(role, factory_id="*"))) == set()
    assert plants(employee(replace(role, department="*"))) == set()
    basic = replace(role, permissions=frozenset())
    allow = replace(DENY, effect="allow", factory_id=B)
    assert plants(employee(basic, allow)) == {B}
    for f, d in [("*", "*"), ("*", "production"), (B, "*")]:
        assert plants(employee(basic, replace(allow, factory_id=f, department=d))) == set()
    deny = replace(DENY, factory_id="*", department="*")
    assert plants(employee(basic, allow, deny)) == set()
    assert plants(operator(ADMIN, overrides=(deny,))) == set()

    monkeypatch.setattr(iam, "_permission_by_code", lambda *_: SimpleNamespace(id="p", name=MANAGE))
    monkeypatch.setattr(iam, "_permission_status", lambda *_: "active")
    monkeypatch.setattr(iam, "_permission_risk", lambda *_: "high")
    def normalize(item):
        return iam._normalize_user_operations(None, "u", [], [item], "", "")
    for f, d in [("*", "*"), ("*", "production"), (B, "*"), ("huakang-c", "production"), (A, "qc")]:
        with pytest.raises(HTTPException) as error:
            normalize(replace(allow, factory_id=f, department=d))
        assert error.value.status_code == 400
    assert normalize(allow)[0]["factory_id"] == B
    assert normalize(deny)[0]["effect"] == "deny"


def migrate(engine, *, down=False):
    # The installed migration, not ORM create_all, is the contract under test.
    from pathlib import Path
    path = Path(__file__).parents[1] / "alembic/versions/20261229_injection_center.py"
    spec = importlib.util.spec_from_file_location("scheduling_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        (migration.downgrade if down else migration.upgrade)()


def test_migration_refuses_unversioned_or_populated_tables_and_checks_replay_keys():
    engine = create_engine("sqlite://")
    migrate(engine)
    with engine.connect() as connection:
        verify_schema(connection)
    migrate(engine, down=True)
    assert not inspect(engine).get_table_names()
    migrate(engine)
    with pytest.raises(RuntimeError, match="Unversioned"):
        migrate(engine)
    with engine.begin() as connection:
        connection.execute(Shot.__table__.insert(), dict(
            id="s", line="o", factory=A, day="2026-01-01", shift="白班", qty=1,
            actor="a", stamp="2026-01-01", note="",
        ))
    with pytest.raises(RuntimeError, match="data exists"):
        migrate(engine, down=True)
    with engine.begin() as connection:
        assert connection.scalar(select(Shot.qty)) == 1
        connection.exec_driver_sql("DROP INDEX ix_center_shots_order_day")
        with pytest.raises(RuntimeError, match="index"):
            verify_schema(connection)
    assert len(inspect(engine).get_table_names()) == 6
    engine.dispose()


@pytest.fixture
def postgres():
    uri = os.getenv("INJECTION_CENTER_TEST_POSTGRES_URL")
    if not uri:
        pytest.skip("Set INJECTION_CENTER_TEST_POSTGRES_URL to an isolated loopback ic_test database")
    url = make_url(uri)
    if not (url.get_backend_name() == "postgresql" and url.host in {"127.0.0.1", "::1"}
            and url.database == "ic_test" and not url.query):
        pytest.fail("Use only a local, isolated ic_test database", pytrace=False)
    schema = "ic_test_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema} -clock_timeout=9000"})
    try:
        migrate(engine)
        with engine.begin() as connection:
            verify_schema(connection)
            AuthAuditLog.__table__.create(connection)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def test_postgres_authorization_covers_all_routes_and_rechecks_each_request(postgres):
    api = FastAPI()
    api.include_router(router)
    def session():
        with Session(postgres, autoflush=False) as db:
            yield db
    api.dependency_overrides[get_db] = session
    path = f"/api/injection-center/{A}"
    with TestClient(api) as client:
        assert client.get(path + "/board").status_code == 401
        api.dependency_overrides[get_current_user] = lambda: operator(ADMIN)
        for factory in PLANTS:
            res = client.get(f"/api/injection-center/{factory}/board")
            assert res.status_code == 200 and res.json()["rows"] == []
            assert res.json()["factory"] == factory and res.json()["version"] == 0
        for factory in ("group", "huakang-c", "huakang-d"):
            assert client.get(f"/api/injection-center/{factory}/board").status_code == 403
        api.dependency_overrides[get_current_user] = lambda: operator(REGULAR)
        assert client.get(path + "/revision").status_code == 200
        assert client.get(f"/api/injection-center/{B}/board").status_code == 403
        api.dependency_overrides[get_current_user] = lambda: operator(ADMIN, overrides=(DENY,))
        for route in router.routes:
            url = route.path.format(factory=A, line="any")
            method = next(iter(route.methods))
            if url.endswith("/import"):
                res = client.post(url, files={"file": ("in.xlsx", b"empty")}, data={"options": "{}"})
            elif method == "GET":
                res = client.get(url, params={"q": ""})
            else:
                res = client.post(url, json={})
            assert res.status_code == 403, (url, res.status_code)
        with Session(postgres) as db:
            assert db.scalar(select(func.count()).select_from(Draft)) == 0
            assert db.scalar(select(func.count()).select_from(Change)) == 0
            assert db.scalar(select(func.count()).select_from(AuthAuditLog)) >= len(router.routes)


def test_postgres_racing_reports_have_one_winner_and_no_partial_journal(postgres):
    user = operator(REGULAR)
    with Session(postgres, autoflush=False) as db:
        station(db)
        line = order(db)
        assign(db, line)
        post(db, "publish", ids=[line])
        original = service.board(db, A)
        version = original["version"]
        assert service.board(db, B)["rows"] == []
    barrier = Barrier(2)
    def save(qty):
        payload = dict(version=version, key=uuid4().hex, kind="progress", entries=[entry(line, qty)])
        with Session(postgres, autoflush=False) as db:
            barrier.wait(timeout=10)
            try:
                service.execute(db, A, user, payload)
                return 200, payload
            except HTTPException as exc:
                db.rollback()
                return exc.status_code, payload
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(pool.map(save, (20, 35)))
    assert set(results) == {200, 409}
    winner = results[200]
    with Session(postgres, autoflush=False) as db:
        assert service.execute(db, A, user, winner)["replayed"]
        board = service.board(db, A)
        assert board["version"] == version + 1
        assert board["rows"][0]["done"] == winner["entries"][0]["qty"]
        assert db.scalar(select(func.count()).select_from(Shot)) == 1
        assert db.scalar(select(func.count()).select_from(Change).where(Change.key == results[409]["key"])) == 0
        assert "price" not in service.board(db, A, True)["rows"][0]
    with pytest.raises(RuntimeError, match="data exists"):
        migrate(postgres, down=True)


@pytest.mark.parametrize("action", ["standard", "custom", "machines", "simulate", "catalog", "import-catalog", "import-standard"])
def test_postgres_concurrent_write_invalidates_preview_or_export(postgres, monkeypatch, action):
    with Session(postgres, autoflush=False) as db:
        station(db)
        line = order(db)
        assign(db, line)
        post(db, "publish", ids=[line])
        version, _ = service.read(db, A)
        payload = dict(version=version, catalogVersion=catalog.revision(db), ids=[line],
                       start="2026-01-01", end="2026-01-02", fields=["id"], machine="1")
        if action == "standard":
            payload["standard"] = True
        if action == "machines":
            payload["template"] = "machines"
        if action.startswith("import-"):
            payload["type"] = action.removeprefix("import-")
            if payload["type"] == "catalog":
                raw = catalog_excel.workbook("catalog", A, [{"values": item} for item in catalog.library(db)])
            else:
                raw = export(A, {**payload, "standard": True}, operator(REGULAR), db).body
        def run():
            if action.startswith("import-"):
                book = SimpleNamespace(filename="test.xlsx", file=BytesIO(raw))
                return intake(A, book, json.dumps(payload), operator(REGULAR), db)
            if action == "catalog":
                return standards(A, operator(REGULAR), db)
            return (simulate if action == "simulate" else export)(A, payload, operator(REGULAR), db)
        assert run() is not None
        original = service.read
        def race(session, factory):
            before = original(session, factory)
            monkeypatch.setattr(service, "read", original)
            with Session(postgres, autoflush=False) as peer:
                post(peer, "progress", entries=[entry(line, 25)])
            return before
        monkeypatch.setattr(service, "read", race)
        with pytest.raises(HTTPException) as exc:
            run()
        assert exc.value.status_code == 409 and exc.value.detail == service.CONFLICT


def test_postgres_large_total_correction_fits_signed_ledger(postgres):
    with Session(postgres, autoflush=False) as db:
        station(db)
        line = order(db)
        assign(db, line)
        post(db, "publish", ids=[line])
        for _ in range(3):
            post(db, "progress", entries=[entry(line, 1_000_000_000)])
        post(db, "progress", entries=[dict(entry(line, 0), mode="total")])
        assert db.scalar(select(func.min(Shot.qty))) == -3_000_000_000
        assert db.scalar(select(func.sum(Shot.qty))) == 0
