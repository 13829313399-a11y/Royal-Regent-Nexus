"""Exercise whole-schedule replacement with synthetic data only."""

from copy import deepcopy
from uuid import uuid4

import pytest
from app.api.injection_center import router
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.models.injection_center import Change, Draft, Shipment, Shot
from app.services.auth import get_current_user
from app.services.injection_center import catalog
from app.services.injection_center import service as svc
from app.services.injection_center.engine import PLANTS
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_injection_center import (
    A,
    B,
    assign,
    order,
    post,
    report,
    standard,
    station,
    u,
    warehouse_command,
    warehouse_sample,
)
from test_injection_center import db as trial_database

db = trial_database


def command(db, backup=None, factory=A):
    return {
        "key": uuid4().hex,
        "actor": u.id,
        "version": svc.read(db, factory)[0],
        "catalogVersion": catalog.revision(db),
        "kind": "schedule-restore" if backup else "schedule-clear",
        "confirm": ("恢复" if backup else "清空") + PLANTS[factory] + "排期",
        **({"backupId": backup} if backup else {}),
    }


def clear(db):
    cmd = command(db)
    receipt = svc.execute(db, A, u, cmd)
    assert svc.execute(db, A, u, cmd)["replayed"]
    after = svc.board(db, A)
    assert after["version"] == receipt["version"] == cmd["version"] + 1
    assert not after["rows"] and not after["shots"]
    return after["scheduleReset"]["backups"][0]["id"]


def test_clear_reimport_identical_workbook_then_restore_without_reposting(db):
    station(db)
    post(db, "master", mold="MX", values=standard())
    raw = warehouse_sample({"qty": 510}, {"qty": 80, "mold": "MY"})
    old = svc.execute(db, A, u, warehouse_command(db), raw)["ids"]
    assign(db, old[0])
    report(db, old[0], 110)
    report(db, old[0], -10)
    post(db, "status", ids=[old[0]], status="暂停")
    before = svc.board(db, A)
    saved = deepcopy(db.get(Draft, A).data)
    backup = clear(db)
    empty = svc.board(db, A)
    for field in ("machines", "tools", "rates", "daysOff"):
        assert before[field] == empty[field]
    assert not empty["source"] and not empty["issues"] and not empty["anchor"]
    assert "imports" not in db.get(Draft, A).data
    assert "snapshot" not in empty["scheduleReset"]["backups"][0]
    assert svc.board(db, A, True)["rows"] == []
    assert "scheduleReset" not in svc.board(db, A, True)
    current = svc.execute(db, A, u, warehouse_command(db), raw)["ids"]
    assert set(old).isdisjoint(current)
    imported = svc.board(db, A)
    assert len(imported["rows"]) == 2 and not imported["shots"]
    assert all(r["done"] == 0 for r in imported["rows"])
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, command(db, backup))
    assert svc.board(db, A)["version"] == imported["version"]
    next_backup = clear(db)
    restore = command(db, backup)
    svc.execute(db, A, u, restore)
    assert svc.execute(db, A, u, restore)["replayed"]
    result = svc.board(db, A)
    assert result["shots"] == before["shots"]
    assert len(db.scalars(select(Shot)).all()) == 2
    assert db.get(Draft, A).data["orders"] == saved["orders"]
    assert db.get(Draft, A).data["imports"] == saved["imports"]
    assert [b["id"] for b in result["scheduleReset"]["backups"]] == [next_backup]
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, warehouse_command(db), raw)
    clear(db)
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, command(db, backup))


def test_factory_scope_confirmations_snapshot_privacy_and_stale_views(db):
    station(db)
    oid = order(db)
    other = order(db, 2, B, mold="MB")
    old = svc.read(db, B)
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    path = f"/api/injection-center/{A}"
    cmd = command(db)
    assert (
        client.post(
            f"/api/injection-center/{B}/actions", json=command(db, factory=B)
        ).status_code
        == 403
    )
    for invalid in (
        {"confirm": True},
        {"confirm": "清空华康 A排期"},
        {"actor": "other"},
        {"version": 0},
        {"catalogVersion": -1},
    ):
        assert client.post(path + "/actions", json={**cmd, **invalid}).status_code in (
            409,
            422,
        )
    assert not db.scalar(select(Change).where(Change.kind == "schedule-clear"))
    assert client.post(path + "/actions", json=cmd).status_code == 200
    assert client.get(path + "/history/" + oid).status_code == 404
    assert (
        client.post(path + "/actions", json={**cmd, "key": uuid4().hex}).status_code
        == 409
    )
    empty = client.get(path + "/board").json()
    assert not empty["rows"] and not empty["shots"]
    backup = empty["scheduleReset"]["backups"][0]["id"]
    assert not svc.board(db, B)["scheduleReset"]["backups"]
    assert svc.read(db, B) == old and other in old[1]["orders"]
    assert client.post(path + "/actions", json=command(db, backup)).status_code == 200
    assert "snapshot" not in client.get(path + "/history/" + oid).text


@pytest.mark.parametrize("guard", ["publish", "lock", "mounted", "shipment", "running"])
def test_no_bulk_reset_of_protected_work(db, guard):
    station(db)
    oid = order(db)
    assign(db, oid)
    if guard in {"publish", "lock"}:
        post(db, guard, ids=[oid])
    elif guard == "mounted":
        row = db.get(Draft, A)
        row.data = {**row.data, "mounted": {"1": {"tool": "MX", "line": oid}}}
        db.commit()
    elif guard == "shipment":
        db.add(Shipment(id="shipment", origin=A, target=B, data={"state": "待接模"}))
        db.commit()
    else:
        report(db, oid, 20)
    version = svc.read(db, A)[0]
    assert svc.board(db, A)["scheduleReset"]["blocked"]
    with pytest.raises(HTTPException) as exc:
        svc.execute(db, A, u, command(db))
    assert exc.value.status_code == 409 and svc.read(db, A)[0] == version
    assert not db.scalar(select(Change).where(Change.kind == "schedule-clear"))


def test_restore_refuses_another_plants_new_tool_reservation(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    backup = clear(db)
    station(db, B)
    peer = order(db, 2, B)
    assign(db, peer, B)
    with pytest.raises(HTTPException, match="其他厂区"):
        svc.execute(db, A, u, command(db, backup))
    assert not svc.board(db, A)["rows"]
    assert svc.board(db, B)["rows"][0]["id"] == peer
    assert svc.board(db, A)["scheduleReset"]["backups"][0]["id"] == backup


def test_changed_ledger_stops_restore_and_keeps_backup(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    report(db, oid, 12)
    post(db, "status", ids=[oid], status="暂停")
    backup = clear(db)
    db.scalar(select(Shot)).qty = 6
    db.commit()
    with pytest.raises(HTTPException, match="班产"):
        svc.execute(db, A, u, command(db, backup))
    assert not svc.board(db, A)["rows"]


@pytest.mark.parametrize(
    "damage", ["machine", "archived", "tool", "overlap", "external"]
)
def test_incompatible_legacy_draft_cannot_be_cleared(db, damage):
    station(db)
    oid = order(db)
    assign(db, oid)
    row = db.get(Draft, A)
    if damage == "overlap":
        shared = db.get(Draft, catalog.SHARED)
        data = deepcopy(shared.data)
        data["uses"][B] = [catalog.serial("MX")]
        shared.data = data
    else:
        data = deepcopy(row.data)
        if damage in {"machine", "archived"}:
            data["orders"][oid]["machine"] = "旧99"
            if damage == "archived":
                data["orders"][oid]["status"] = "已归档"
        elif damage == "external":
            data["orders"][oid]["status"] = "外发"
        else:
            data["tools"].pop("MX")
        row.data = data
    db.commit()
    version = row.version
    if damage == "machine":
        with pytest.raises(HTTPException, match="机台不存在"):
            svc.board(db, A)
    else:
        assert svc.board(db, A)["scheduleReset"]["blocked"]
    with pytest.raises(HTTPException) as error:
        svc.execute(db, A, u, command(db))
    assert error.value.status_code == 409
    assert row.version == version and oid in row.data["orders"]


def test_idle_mold_used_elsewhere_and_machine_edits_are_preserved(db):
    station(db)
    order(db)
    station(db, B)
    assign(db, order(db, 2, B), B)
    backup = clear(db)
    station(db, mid="2")
    svc.execute(db, A, u, command(db, backup))
    assert len(svc.board(db, A)["machines"]) == 2
    assert len(svc.board(db, A)["rows"]) == 1
    assert svc.board(db, A)["tools"]["MX"]["inUseElsewhere"]


@pytest.mark.parametrize(
    "interruption", ["remove", "new-shot", "other-machine", "none"]
)
def test_restore_does_not_infer_continuity_across_intervening_work(db, interruption):
    station(db)
    first, second = order(db, color="红"), order(db, 2, color="红")
    assign(db, first)
    assign(db, second)
    report(db, first, 300)

    def setup_minutes():
        return next(
            row["slot"]["setup"]
            for row in svc.board(db, A)["rows"]
            if row["id"] == second
        )

    assert setup_minutes() == 0
    backup = clear(db)
    if interruption == "remove":
        station(db, tool="MX")
        station(db, tool="")
    elif interruption in {"new-shot", "other-machine"}:
        fresh = order(db, 3, mold="MY" if interruption == "new-shot" else "MX")
        mid = "2" if interruption == "other-machine" else "1"
        station(db, mid=mid, allow="MX,MY")
        assign(db, fresh, mid=mid)
        report(db, fresh, 300)
        clear(db)
    svc.execute(db, A, u, command(db, backup))
    # After a break the 14A setup (86.4) and red wash (36) are both due.
    required = 0 if interruption == "none" else 122.4
    assert setup_minutes() == required
    again = clear(db)
    svc.execute(db, A, u, command(db, again))
    assert setup_minutes() == required


def test_cancelled_incoming_shipment_does_not_strand_a_backup(db):
    order(db)
    backup = clear(db)
    shipment = Shipment(id="cancelled", origin=B, target=A, data={"state": "已撤回"})
    db.add(shipment)
    db.commit()
    svc.execute(db, A, u, command(db, backup))
    assert len(svc.board(db, A)["rows"]) == 1
    assert db.get(Shipment, "cancelled").data["state"] == "已撤回"


def test_switch_back_does_not_cancel_the_other_batchs_own_run(db):
    station(db)

    def produce(number):
        first, second = order(db, number, color="红"), order(db, number + 1, color="红")
        assign(db, first)
        assign(db, second)
        report(db, first, 300)
        return clear(db)

    a, b = produce(1), produce(3)
    svc.execute(db, A, u, command(db, a))
    assert (
        next(r for r in svc.board(db, A)["rows"] if r["left"])["slot"]["setup"] == 122.4
    )
    clear(db)
    svc.execute(db, A, u, command(db, b))
    assert next(r for r in svc.board(db, A)["rows"] if r["left"])["slot"]["setup"] == 0
