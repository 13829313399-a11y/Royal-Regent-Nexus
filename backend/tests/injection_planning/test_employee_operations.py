"""Temporary employee access through the native session, worker and scheduling APIs."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.injection_planning import router
from app.core.config import settings
from app.db import Base, get_db
from app.models.auth import AuthPermission, AuthSession, AuthUser
from app.models.injection_planning import tables
from app.schemas.injection_daily import Draft, DraftChanges, Execution, Publish
from app.services.auth import AuthOverrideContext, SESSION_COOKIE_NAME, build_auth_context, hash_session_token
from app.services.injection_planning import worker
from app.services.injection_planning.authz import Scope
from app.services.injection_planning.catalog import ACTIONS, CODES, FACTORIES
from app.services.injection_planning.ledger import revision
from app.services.injection_planning.preview import SHANGHAI
from app.services.injection_planning.workbook_layout import SAMPLE_REGIONS
from test_manual_schedule import seed_schedule
from test_takeover import build as seed_frozen_intake
from test_workbook import sample


@pytest.fixture
def employee(db, engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "injection_planning_employee_operations_enabled", True)
    monkeypatch.setattr(settings, "injection_planning_huaxing_enabled", False)
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", False)
    monkeypatch.setattr(settings, "injection_planning_private_dir", tmp_path / "uploads")
    Base.metadata.create_all(engine)
    user = AuthUser(id="ordinary-employee", username="employee", password_salt="", password_hash="")
    db.add(user)
    db.add_all(AuthPermission(id=code, code=code) for code in CODES)
    db.commit()
    token = "synthetic-session"
    db.add(AuthSession(id="test-session", user_id=user.id, token_hash=hash_session_token(token),
                       expires_at=(datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(worker, "SessionLocal", sessions)

    def request_db():
        with sessions() as session:
            yield session

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = request_db
    with TestClient(app, base_url="http://testserver/api/injection-planning/") as client:
        assert client.get("access", params={"factory_id": "huaxing"}).status_code == 401
        client.cookies.set(SESSION_COOKIE_NAME, token)
        yield client, build_auth_context(db, user)


def test_action_catalog_respects_employee_identity_and_iam_exceptions(employee, monkeypatch):
    client, user = employee
    assert not user.grants
    for factory in FACTORIES:
        query = {"factory_id": factory}
        access = client.get("access", params=query).json()
        assert set(access["actions"]) == set(ACTIONS)
        assert access["readiness_enabled"] and access["optimizer_enabled"]
        assert client.get("readiness", params=query).status_code == 200
        assert access["readiness_template_available"] == (factory == "huaxing")
        assert client.get("readiness/template", params=query).status_code == (200 if factory == "huaxing" else 404)
    for factory in ("group", "huakang-c", "huakang-d"):
        assert client.get("access", params={"factory_id": factory}).status_code == 403

    deny = AuthOverrideContext("d", "injection_planning:plan_publish", "deny", "huakang-a", "production")
    denied = replace(user, overrides=(deny,))
    assert not Scope("huakang-a", denied).allows("plan_publish")
    assert Scope("huakang-a", denied).allows("plan_write")
    assert Scope("huaxing", denied).allows("plan_publish")
    assert not Scope("huaxing", replace(user, active_permission_codes=frozenset())).allows("plan_publish")
    for ineligible in (replace(user, account_available=False),
                       replace(user, identity={"employment_status": "left"}),
                       replace(user, permissions=frozenset({"carton_supplier:read"}))):
        assert not any(Scope("huaxing", ineligible).allows(a) for a in ACTIONS)

    monkeypatch.setattr(settings, "injection_planning_employee_operations_enabled", False)
    assert client.get("access", params={"factory_id": "huakang-a"}).status_code == 403
    monkeypatch.setattr(settings, "injection_planning_employee_read_enabled", True)
    actions = client.get("access", params={"factory_id": "huakang-a"}).json()["actions"]
    assert set(actions) == {"board_read", "history_read"}


def test_employee_upload_worker_edit_and_publish_are_factory_scoped(employee, db, tmp_path):
    client, user = employee
    factory = "huakang-a"
    query = {"factory_id": factory}
    other = {"factory_id": "huadeng"}
    upload = client.post("imports/sources", params=query | {"mode": "initial"},
                         content=sample(tmp_path / "input.xlsx").read_bytes(),
                         headers={"Content-Type": "application/octet-stream"})
    assert upload.status_code == 202
    batch = upload.json()["id"]
    job = worker.claim()
    assert job[:2] == (factory, batch)
    asyncio.run(worker.run(job))
    assert client.get(f"imports/{batch}", params=query).json()["state"] == "ready"
    assert client.get(f"imports/{batch}", params=other).status_code == 404

    demand, command = seed_schedule(db, Scope(factory, user))
    anchor = datetime(2025, 5, 30, 9, tzinfo=SHANGHAI)

    def post(path, body):
        return client.post(path, params=query, json=body.model_dump(mode="json"))

    assert post(f"execution/{demand}", command(Execution, event="material_ready", at=anchor)).status_code == 200
    draft = post("schedule/drafts", command(Draft, anchor=anchor)).json()["id"]
    path = f"schedule/drafts/{draft}"
    edit = command(DraftChanges, expected_version=1, edits=[{"demand_id": demand, "sequence": 1}])
    assert post(path + "/commands", edit).status_code == 200
    assert post(path + "/publish", command(Publish, expected_version=1)).status_code == 409
    publish = command(Publish, expected_version=2)
    assert post(path + "/publish", publish).status_code == 200
    assert post(path + "/publish", publish).status_code == 200
    assert client.get("board", params=query).json()["published"] == draft
    assert client.get("board", params=other).json()["published"] is None
    assert revision(db, other["factory_id"]) == 0
    audit = tables["audit"]
    assert db.scalars(select(audit.c.actor).where(audit.c.action == "plan_publish")).all() == [user.id]


def test_known_huaxing_source_ownership_precedes_install_and_approval(employee, db, tmp_path, monkeypatch):
    client, user = employee
    factory = "huakang-b"
    query = {"factory_id": factory}
    region = {"scheduled": [4, 5]}
    known_file = sample(tmp_path / "known.xlsx")
    with ZipFile(known_file, "a") as archive:
        archive.comment = b"synthetic Huaxing source"
    workbook = known_file.read_bytes()
    fingerprint = sha256(workbook).hexdigest()
    monkeypatch.setitem(SAMPLE_REGIONS, fingerprint, region)

    def upload(factory_id):
        return client.post("imports/sources", params={"factory_id": factory_id, "mode": "initial"},
                           content=workbook, headers={"Content-Type": "application/octet-stream"})

    assert upload(factory).status_code == 422
    assert db.scalar(select(tables["sources"].c.id)) is None
    assert db.scalar(select(tables["batches"].c.id)) is None
    assert not list((settings.injection_planning_private_dir / factory).iterdir())
    assert upload("huaxing").status_code == 202

    # A different file of the same layout gets its own factory mapping and review.
    batch_id, confirm, freeze = seed_frozen_intake(db, Scope(factory, user), tmp_path)
    sources = tables["sources"]
    digest = db.scalar(select(sources.c.digest).where(sources.c.factory_id == factory))
    assert digest != fingerprint
    # Simulate a batch already parsed, individually reviewed and frozen under older rules.
    monkeypatch.setitem(SAMPLE_REGIONS, digest, region)
    path = f"imports/{batch_id}"
    for endpoint in (path, path + "/rows", path + "/source", path + "/profiles"):
        assert client.get(endpoint, params=query).status_code == 422
    for endpoint, body in (("/preview", freeze), ("/confirm", confirm)):
        response = client.post(path + endpoint, params=query, json=body.model_dump(mode="json"))
        assert response.status_code == 422 and "属于华兴" in response.json()["detail"]
    report = client.get("readiness", params=query).json()["items"]
    source = next(item for item in report if item["id"] == "source/" + batch_id)
    assert source["status"] == "pending" and "属于华兴" in source["reasons"][0]
    assert db.scalar(select(tables["openings"].c.id)) is None
