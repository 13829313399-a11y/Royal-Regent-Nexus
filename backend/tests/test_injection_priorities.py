"""Synthetic factory trials: material notes, mold reservation and downstream safety."""

from datetime import timedelta
from uuid import uuid4

import pytest
from app.api.injection_center import router
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.services.auth import get_current_user
from app.services.injection_center import catalog, engine
from app.services.injection_center import service as svc
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_injection_center import A, B, T, assign, order, post, report, station, u
from test_injection_center import db as trial_db

db = trial_db


@pytest.mark.parametrize(
    "note,resin",
    [
        ("不可抽芯 · 不能啤PC", "PC 1250Y"),
        ("机器不稳定 · PVC不行", "软PVC 95度"),
        ("禁止生产ＰＣ", "ABS+PC"),
        ("不能啤PC", "ＰＣ 1250Y"),
    ],
)
def test_notes_exclude_auto_and_publication_until_reviewed(db, note, resin):
    station(db, limits=note)
    oid = order(db, material=resin)
    board = svc.board(db, A)
    assert board["materialChecks"][0]["machine"] == "1"
    _, data = svc.read(db, A)
    trial = engine.trial(data, {}, T, [oid])
    assert not trial["moves"] and trial["skipped"]
    assign(db, oid)
    slot = svc.board(db, A)["rows"][0]["slot"]
    assert slot["level"] == "待核" and slot["checkMaterial"]
    with pytest.raises(HTTPException):
        post(db, "publish")
    station(db, limits="现场确认可用")
    post(db, "publish")
    station(db, limits=note)
    assert svc.board(db, A)["releaseHolds"] == [oid]
    assert not svc.board(db, A, True)["rows"]
    station(db, limits=note, ban="PVC" if "PVC" in resin else "PC", reason="现场复核")
    board = svc.board(db, A)
    assert not board["materialChecks"] and board["rows"][0]["slot"]["level"] == "不可接"
    with pytest.raises(HTTPException):
        post(db, "publish")


def test_confirmed_fullwidth_ban_keeps_blocking_mixed_material(db):
    station(db, limits="不能啤PC", ban="Ｐｃ", reason="现场核对")
    oid = order(db, material="abs+pc 1250Y")
    with pytest.raises(HTTPException, match="禁用材料"):
        assign(db, oid)
    board = svc.board(db, A)
    assert board["materialChecks"] == []
    assert not board["rows"][0]["machine"]


def test_machine_notes_do_not_ban_positive_or_partial_material_names(db):
    station(db, kind="高速", limits="可以啤PVC · 不能啤PC")
    for i, material in enumerate(["PVC 90", "PCBA", "PP"]):
        oid = order(db, number=i, material=material)
        assign(db, oid)
    assert all(r["slot"]["level"] == "可接" for r in svc.board(db, A)["rows"])


def pair(db, monkeypatch, delay=1):
    monkeypatch.setattr(svc, "current", lambda: T)
    monkeypatch.setattr(svc, "business_now", lambda: T)
    station(db, mid="1", available=(T + timedelta(minutes=delay)).isoformat())
    station(db, mid="2")
    a = order(db, 1, qty=80, due="2026-01-04")
    b = order(db, 2, qty=300, due="2026-01-07")
    assign(db, a)
    assign(db, b, mid="2")
    return a, b


def request(db, **extra):
    return dict(
        actor=u.id,
        version=svc.read(db, A)[0],
        catalogVersion=catalog.revision(db),
        tool="MX",
        **extra,
    )


def test_tool_priority_preview_and_versioned_adoption(db, monkeypatch):
    AuthAuditLog.__table__.create(db.get_bind(), checkfirst=True)
    a, b = pair(db, monkeypatch)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    root = "/api/injection-center/" + A
    p = request(db)
    preview = client.post(root + "/tool-preview", json=p)
    assert preview.status_code == 200
    offer = preview.json()
    assert offer["first"] == b and offer["second"] == a
    assert offer["comparison"]["before"] == 1 and offer["comparison"]["after"] == 0
    assert (
        client.post("/api/injection-center/" + B + "/tool-preview", json=p).status_code
        == 403
    )
    assert svc.read(db, A)[0] == p["version"]
    action = {**p, "key": uuid4().hex, "kind": "tool-priority", "token": offer["token"]}
    for kwargs in (
        {"token": "tampered"},
        {"actor": "other"},
        {"catalogVersion": -1},
    ):
        assert (
            client.post(root + "/actions", json={**action, **kwargs}).status_code == 409
        )
    assert client.post(root + "/actions", json=action).status_code == 200
    assert client.post(root + "/actions", json=action).json()["replayed"]
    assert client.post(root + "/tool-preview", json=p).status_code == 409
    result = svc.board(db, A)
    assert not result["releases"] and result["sharedTools"][0]["reserved"]
    rows = {r["id"]: r for r in result["rows"]}
    assert rows[b]["slot"]["prepare"] == rows[a]["slot"]["end"]
    assert all(r["slot"]["late"] == 0 for r in rows.values())
    default = svc.tool_preview(db, A, u.id, request(db))["comparison"]
    assert default["changed"][0]["id"] == a
    assert default["changed"][0]["nextLate"] > 0
    assert "新增或加重迟交" in default["problem"]
    assert result["machines"][1].get("available", "") == ""
    post(db, "status", ids=[a], status="暂停")
    assert not svc.read(db, A)[1].get("toolPriority")


def test_one_minute_risk_and_release_of_priority(db, monkeypatch):
    a, _b = pair(db, monkeypatch, delay=0)
    offer = svc.tool_preview(db, A, u.id, request(db))
    assert offer["first"] == a and offer["stress"]["before"] == 1
    assert offer["stress"]["after"] == 0
    post(db, "tool-priority", actor=u.id, tool="MX", token=offer["token"])
    view = svc.tool_preview(db, A, u.id, request(db))
    assert view["reserved"] and view["priority"] is None
    post(db, "tool-priority", actor=u.id, tool="MX", token=view["token"])
    assert not svc.read(db, A)[1].get("toolPriority")


def test_no_contention_for_separate_physical_copies_or_three_heads(db, monkeypatch):
    monkeypatch.setattr(svc, "current", lambda: T)
    for mid in ["1", "2", "3", "4"]:
        station(db, mid=mid)
    assign(db, order(db))
    post(db, "tool", mold="MX", tool="MX-COPY")
    assign(db, order(db, 2, tool="MX-COPY"), mid="2")
    board = svc.board(db, A)
    assert not board["sharedTools"]
    assert len({r["slot"]["prepare"] for r in board["rows"]}) == 1
    assign(db, order(db, 3), mid="3")
    assert [p["tool"] for p in svc.board(db, A)["sharedTools"]] == ["MX"]
    assign(db, order(db, 4), mid="4")
    assert not svc.board(db, A)["sharedTools"]


def test_confirmed_minute_protection_preserves_release_and_expires_with_actuals(
    db, monkeypatch
):
    a, _ = pair(db, monkeypatch, delay=0)
    post(db, "publish")
    prior = svc.release(db, A)
    offer = svc.tool_preview(db, A, u.id, request(db))
    post(db, "tool-priority", actor=u.id, tool="MX", token=offer["token"])
    station(db, available=(T + timedelta(minutes=1)).isoformat())
    board = svc.board(db, A)
    assert board["sharedTools"][0]["reserved"]
    assert all(not r["slot"]["late"] for r in board["rows"])
    assert svc.release(db, A).version == prior.version
    assert svc.release(db, A).rows == prior.rows
    report(db, a, 0)
    assert not svc.read(db, A)[1].get("toolPriority")
    assert "token" not in svc.tool_preview(db, A, u.id, request(db))


def test_live_recheck_on_historical_anchor(db, monkeypatch):
    pair(db, monkeypatch)
    post(db, "calendar", daysOff=[], anchor=T.isoformat())
    monkeypatch.setattr(svc, "current", lambda: T + timedelta(minutes=5))
    offer = svc.tool_preview(db, A, u.id, request(db))
    assert offer["at"] == T.isoformat()
    assert offer["recheck"]["problem"] == ""
    assert offer["recheck"]["before"] == offer["recheck"]["after"] == 0


def test_protected_task_excluded(db, monkeypatch):
    a, _b = pair(db, monkeypatch)
    p = request(db)
    offer = svc.tool_preview(db, A, u.id, p)
    post(db, "lock", ids=[a])
    assert "token" not in svc.tool_preview(db, A, u.id, request(db))
    with pytest.raises(HTTPException):
        post(db, "tool-priority", actor=u.id, tool="MX", token=offer["token"])


@pytest.mark.parametrize("update", ["change", "mount", "lock"])
def test_reservation_expires_when_facts_change(db, monkeypatch, update):
    a, b = pair(db, monkeypatch)
    offer = svc.tool_preview(db, A, u.id, request(db))
    post(db, "tool-priority", actor=u.id, tool="MX", token=offer["token"])
    if update == "change":
        station(db, mid="1", available="2026-02-01T00:00:00")
        row = next(r for r in svc.board(db, A)["rows"] if r["id"] == b)
        assert row["slot"]["late"] == 0
    elif update == "mount":
        station(db, mid="2", tool="MX")
    else:
        post(db, "lock", ids=[a])
    assert not svc.read(db, A)[1].get("toolPriority")


def test_lock_wait_into_next_minute_cancels_confirmation(db, monkeypatch):
    pair(db, monkeypatch)
    p = request(db)
    offer = svc.tool_preview(db, A, u.id, p)
    original = catalog.coordinate

    def wait(*args, **kw):
        original(*args, **kw)
        monkeypatch.setattr(svc, "current", lambda: T + timedelta(minutes=1))

    monkeypatch.setattr(catalog, "coordinate", wait)
    with pytest.raises(HTTPException) as exc:
        post(db, "tool-priority", actor=u.id, tool="MX", token=offer["token"])
    assert exc.value.status_code == 409
    assert svc.read(db, A)[0] == p["version"]
    assert not svc.read(db, A)[1].get("toolPriority")
