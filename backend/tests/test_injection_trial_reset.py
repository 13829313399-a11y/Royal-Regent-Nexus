"""Only the designated local SQLite trial can retire a published test run."""

from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from app.core.config import BACKEND_DIR, Settings
from app.db import Base
from app.models.injection_center import Change, Draft, Release, Shipment, Shot
from app.services.injection_center import catalog, local_store, pace
from app.services.injection_center import service as svc
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from test_injection_center import A, B, T, assign, order, post, report, station, step, u
from test_injection_schedule_reset import command


@pytest.fixture
def trial(tmp_path, monkeypatch):
    path = (tmp_path / "injection-trial.db").resolve()
    engine = create_engine("sqlite:///" + path.as_posix())
    Base.metadata.create_all(
        engine,
        tables=[
            t
            for t in Base.metadata.tables.values()
            if t.name.startswith("injection_center_")
        ],
    )
    engine.dispose()
    monkeypatch.setattr(local_store, "TRIAL_DATABASE", path)
    monkeypatch.setattr(
        local_store,
        "settings",
        Settings(
            _env_file=None,
            app_env="development",
            database_url="sqlite:///"
            + (BACKEND_DIR / "data/royal_regent_nexus.db").as_posix(),
            injection_center_enabled=True,
            injection_center_local_trial=True,
        ),
    )
    engine = local_store.local_schedule_engine(path)
    with Session(engine, autoflush=False) as db:
        yield db
    engine.dispose()


def publish(db):
    station(db)
    oid = order(db, color="红")
    assign(db, oid)
    return oid, post(db, "publish", ids=[oid])["version"]


def withdraw(db, version):
    return {**command(db), "withdrawRelease": version}


def test_trial_clear_and_restore_does_not_republish_or_restart_old_shots(
    trial, monkeypatch
):
    db = trial
    clock = [T]
    monkeypatch.setattr(svc, "current", lambda: clock[0])
    monkeypatch.setattr(svc, "business_now", lambda: clock[0])
    oid, version = publish(db)
    old_up = step(db, "up")
    svc.execute(db, A, u, old_up)
    alert = step(db, "issue", note="试机")
    svc.execute(db, A, u, alert)
    post(db, "resolve", ref=alert["key"])
    clock[0] += timedelta(hours=1)
    report(db, oid, 25)
    before = svc.board(db, A)
    assert before["rows"][0]["status"] == "生产中"
    impact = {"release": version, "mounted": 1, "running": 1}
    assert before["scheduleReset"]["trial"] == impact
    assert not before["scheduleReset"]["blocked"]
    assert svc.board(db, A, True)["feedback"]
    stale = step(db, "down")
    clock[0] += timedelta(hours=1)
    cmd = withdraw(db, version)
    svc.execute(db, A, u, cmd)
    assert svc.execute(db, A, u, cmd)["replayed"]
    db.expire_all()
    board = svc.board(db, A)
    backup = board["scheduleReset"]["backups"][0]
    assert backup["trial"] == impact and backup["shots"] == 1
    assert "snapshot" not in backup
    saved = db.scalar(select(Change.details).where(Change.kind == "schedule-clear"))
    assert saved["snapshot"]["mounted"]["1"]["tool"] == "MX"
    assert saved["ledger"] == before["shots"]
    assert db.get(Release, (A, version)).rows == before["published"]
    assert len(db.scalars(select(Change).where(Change.kind == "handover")).all()) == 2
    assert db.get(Draft, catalog.SHARED).data["uses"][A] == []
    assert not any(
        board[k] for k in ("rows", "shots", "mounted", "releases", "handoverLog")
    )
    floor = svc.board(db, A, True)
    assert not any(
        floor[k] for k in ("rows", "steps", "feedback", "preparations", "version")
    )
    with pytest.raises(HTTPException, match="变化"):
        svc.execute(db, A, u, stale)

    restore = command(db, backup["id"])
    local_store.settings.app_env = "production"
    with pytest.raises(HTTPException, match="本地试跑库"):
        svc.execute(db, A, u, restore)
    local_store.settings.app_env = "development"
    svc.execute(db, A, u, restore)
    assert svc.execute(db, A, u, restore)["replayed"]
    after = svc.board(db, A)
    assert not after["mounted"] and not after["handoverLog"] and not after["releases"]
    assert not svc.board(db, A, True)["rows"]
    assert (
        after["shots"] == before["shots"] and len(db.scalars(select(Shot)).all()) == 1
    )
    assert after["rows"][0]["done"] == 25 and after["rows"][0]["status"] == "已排"
    assert after["rows"][0]["slot"]["setup"] > 0
    assert not after["scheduleReset"]["backups"]
    post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException, match="变化"):
        svc.execute(db, A, u, {**old_up, "key": uuid4().hex})
    svc.execute(db, A, u, step(db, "up"))
    clock[0] += timedelta(minutes=10)
    report(db, oid, 2)
    again = svc.board(db, A)
    assert again["rows"][0]["status"] == "生产中" and again["rows"][0]["done"] == 27
    assert len(again["handoverLog"]) == 1
    svc.execute(db, A, u, withdraw(db, again["releases"]))
    assert not svc.board(db, A)["rows"]


@pytest.mark.parametrize(
    "env", ["production", "prod", "test", "staging", "disabled", "other-file"]
)
def test_no_client_override_for_other_stores_or_environments(
    trial, monkeypatch, tmp_path, env
):
    db = trial
    _, version = publish(db)
    svc.execute(db, A, u, step(db, "up"))
    if env == "disabled":
        local_store.settings.injection_center_enabled = False
    elif env == "other-file":
        monkeypatch.setattr(local_store, "TRIAL_DATABASE", tmp_path / "different.db")
    else:
        local_store.settings.app_env = env
    before = svc.read(db, A)
    info = svc.board(db, A)["scheduleReset"]
    assert "发布" in info["blocked"] and "trial" not in info
    with pytest.raises(HTTPException, match="发布"):
        svc.execute(db, A, u, {**withdraw(db, version), "trial": True, "local": True})
    assert svc.read(db, A) == before and svc.release(db, A).version == version


def test_trial_without_mount_requires_exact_release_and_keeps_peer_and_shift_history(
    trial, monkeypatch
):
    db = trial
    clock = [T]
    monkeypatch.setattr(svc, "current", lambda: clock[0])
    monkeypatch.setattr(svc, "business_now", lambda: clock[0])
    station(db, B, allow="MY")
    peer = order(db, 2, B, mold="MY")
    assign(db, peer, B)
    post(db, "publish", B, ids=[peer])
    peer_floor = svc.board(db, B, True)
    oid, version = publish(db)
    clock[0] += timedelta(hours=12)
    before = svc.board(db, A)
    assert before["shiftChecks"] and not before["scheduleReset"]["trial"]["mounted"]
    for bad in (command(db), withdraw(db, version - 1), withdraw(db, True)):
        with pytest.raises(HTTPException, match="撤下"):
            svc.execute(db, A, u, bad)
    cmd = withdraw(db, version)
    post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException) as conflict:
        svc.execute(db, A, u, cmd)
    assert conflict.value.status_code == 409
    svc.execute(db, A, u, withdraw(db, svc.release(db, A).version))
    backup = svc.board(db, A)["scheduleReset"]["backups"][0]
    # Reconstructing a missing legacy index must not reserve a retired mold.
    index = db.get(Draft, catalog.SHARED)
    state = deepcopy(index.data)
    state["uses"].pop(A)
    index.data = state
    db.commit()
    assert catalog.coordinator(db)[1]["uses"][A] == []
    svc.execute(db, A, u, command(db, backup["id"]))
    assert not svc.board(db, A)["shiftChecks"]
    current = post(db, "publish", ids=[oid])
    assert not svc.board(db, A)["shiftChecks"]
    windows = pace.release_windows(
        db,
        A,
        svc.release(db, A),
        clock[0] + timedelta(hours=1),
        timedelta(days=7),
        lambda release: {},
    )
    assert [w.version for w in windows] == [current["version"]]
    assert svc.board(db, B, True) == peer_floor


@pytest.mark.parametrize("guard", ["issue", "locked", "shipment", "overlap"])
def test_trial_keeps_unresolved_and_cross_factory_protections(trial, guard):
    db = trial
    oid, version = publish(db)
    if guard == "issue":
        svc.execute(db, A, u, step(db, "issue", note="待核实"))
    elif guard == "locked":
        post(db, "lock", ids=[oid])
    elif guard == "shipment":
        db.add(Shipment(id="out", origin=A, target=B, data={"state": "待接模"}))
        db.commit()
    else:
        index = db.get(Draft, catalog.SHARED)
        state = deepcopy(index.data)
        state["uses"][B] = [catalog.serial("MX")]
        index.data = state
        db.commit()
    before = svc.read(db, A)
    assert svc.board(db, A)["scheduleReset"]["blocked"]
    with pytest.raises(HTTPException) as rejected:
        svc.execute(db, A, u, withdraw(db, version))
    assert rejected.value.status_code == 409
    assert svc.read(db, A) == before and svc.release(db, A).version == version


def test_trial_initial_machine_installation_is_archived_without_reappearing(trial):
    db = trial
    station(db)
    oid = order(db)
    station(db, tool="MX", color="红", powder="01")
    assign(db, oid)
    svc.execute(db, A, u, withdraw(db, 0))
    empty = svc.board(db, A)
    backup = empty["scheduleReset"]["backups"][0]
    assert backup["trial"] == {"release": 0, "mounted": 1, "running": 0}
    assert not empty["machines"][0]["tool"]
    assert db.get(Draft, catalog.SHARED).data["uses"][A] == []
    svc.execute(db, A, u, command(db, backup["id"]))
    assert not svc.board(db, A)["machines"][0]["tool"]
    post(db, "publish", ids=[oid])
    assert svc.board(db, A, True)["steps"]["1"]["action"] == "up"
