"""Isolated field work. Workbook imports must use the normal production ledger."""

import json
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from app.api.injection_center import router
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.services.auth import get_current_user
from app.services.injection_center import service as svc
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from test_injection_center import (
    A,
    B,
    T,
    _pace_run,
    assign,
    entry,
    order,
    post,
    send,
    station,
    step,
    u,
)
from test_injection_center import db as trial_database

db = trial_database
PATH = "/api/injection-center/" + A


@pytest.fixture
def clock(monkeypatch):
    now = [T + timedelta(days=2)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    return now


@pytest.fixture
def client(db, clock):
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    with TestClient(app) as http:
        yield http


def _version(db, factory=A):
    b = svc.board(db, factory)
    return {k: b[k] for k in ("version", "catalogVersion")}


def _export(db, client, ids, crew="白夜班", day="2026-01-01", factory=A):
    r = client.post(
        f"/api/injection-center/{factory}/export",
        json={
            **_version(db, factory),
            "template": "shift",
            "ids": ids,
            "day": day,
            "crew": crew,
        },
    )
    assert r.status_code == 200, r.text[:180] if not r.is_success else ""
    return load_workbook(BytesIO(r.content))


def _file(wb):
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _upload(client, raw, ver, factory=A, **kw):
    return client.post(
        f"/api/injection-center/{factory}/import",
        files={"file": ("回单.xlsx", raw, "application/octet-stream")},
        data={"options": json.dumps({**ver, "type": "shift", **kw})},
    )


def _ready(db):
    station(db)
    ids = [order(db, n, mold="M" + str(n)) for n in range(2)]
    for oid in ids:
        assign(db, oid)
    post(db, "publish", ids=ids)
    return ids


def test_return_both_shifts_sorted_zero_blank_replay_and_correct(db, client):
    x, y = _ready(db)
    v = _version(db)
    wb = _export(db, client, [x, y])
    ws = wb.active
    assert (
        len(wb.sheetnames) == 1
        and ws.freeze_panes == "C4"
        and ws.column_dimensions["K"].hidden
    )
    assert ws["I3"].value == "白班（啤）" and ws["J3"].value == "夜班（啤）"
    ws["I4"], ws["J4"], ws["I5"] = 200, 100, 0
    for a, b in zip(ws[4], ws[5]):
        a.value, b.value = b.value, a.value
    raw = _file(wb)
    check = _upload(client, raw, v)
    assert check.status_code == 200, check.text
    p = check.json()
    assert not p["issues"] and p["empty"] == 1 and not p["same"]
    assert [(e["id"], e["qty"]) for e in p["entries"]] == [(y, 0), (x, 200), (x, 100)]
    assert not svc.board(db, A)["shots"]
    query = {
        "digest": p["digest"],
        "key": uuid4().hex,
        "confirm": True,
        "entries": [entry(y, 999)],
    }
    assert (
        _upload(client, raw, v, **{**query, "digest": "different"}).status_code == 409
    )
    assert _upload(client, raw, v, **query).status_code == 200
    assert _upload(client, raw, v, **query).json()["replayed"]
    b = svc.board(db, A)
    assert len(b["shots"]) == 3 and b["releases"] == v["version"]
    assert next(r for r in b["rows"] if r["id"] == x)["left"] == 0
    v = _version(db)
    repeat = _upload(client, raw, v).json()
    assert not repeat["entries"] and repeat["same"] == 3
    assert (
        _upload(
            client, raw, v, confirm=True, key=uuid4().hex, digest=repeat["digest"]
        ).status_code
        == 422
    )
    wb = _export(db, client, [y, x], "夜班")
    assert wb.active["I4"].value is None and wb.active["I5"].value == 100
    wb.active["I5"] = 85
    revised = _file(wb)
    p = _upload(client, revised, v).json()
    assert p["entries"][0]["before"] == 100
    assert (
        _upload(
            client, revised, v, confirm=True, key=uuid4().hex, digest=p["digest"]
        ).status_code
        == 200
    )
    assert sorted(r["qty"] for r in svc.board(db, A)["shots"]) == [-15, 0, 100, 200]
    guard = _upload(client, raw, _version(db)).json()
    assert not guard["entries"] and guard["issues"][0]["cell"] == "J5"


def test_return_concurrent_report_preserved_and_changed_machine(db, client):
    x, y = _ready(db)
    wb = _export(db, client, [x, y], "白班")
    wb.active["I4"], wb.active["I5"] = 60, 71
    raw = _file(wb)
    original = _version(db)
    p = _upload(client, raw, original).json()
    post(db, "progress", entries=[entry(x, 51)])
    assert (
        _upload(
            client, raw, original, confirm=True, key=uuid4().hex, digest=p["digest"]
        ).status_code
        == 409
    )
    updated = _upload(client, raw, _version(db)).json()
    assert [e["id"] for e in updated["entries"]] == [y]
    assert updated["issues"][0]["cell"] == "I4"
    station(db, mid="2")
    assign(db, y, mid="2")
    updated = _upload(client, raw, _version(db)).json()
    assert len(updated["issues"]) == 2 and not updated["entries"]
    assert len(svc.board(db, A)["shots"]) == 1


@pytest.mark.parametrize(
    "cell,value",
    [
        ("B1", "华登"),
        ("D1", "2026-01-02"),
        ("F1", "白班"),
        ("I3", "晚班"),
        ("C4", "调换"),
        ("B4", "=4+2"),
        ("K4", "错误编号"),
        ("L4", "[]"),
        ("M4", None),
    ],
)
def test_return_prevents_wrong_file_or_row(db, client, cell, value):
    wb = _export(db, client, _ready(db))
    wb.active["I4"] = 300
    wb.active[cell] = value
    assert _upload(client, _file(wb), _version(db)).status_code == 422
    assert not svc.board(db, A)["shots"]


@pytest.mark.parametrize("value", ["=A5+1", "#DIV/0!", "x", -1, 1.5, 1000000001, True])
def test_partial_return_skips_invalid_cell_but_review_is_bound_to_original(
    db, client, value
):
    x, y = _ready(db)
    wb = _export(db, client, [x, y])
    ws = wb.active
    ws["I4"], ws["I5"] = value, 30
    v = _version(db)
    raw = _file(wb)
    assert _upload(client, raw, v, factory=B).status_code == 403
    p = _upload(client, raw, v).json()
    assert [e["qty"] for e in p["entries"]] == [30]
    assert [e["cell"] for e in p["issues"]] == ["I4"]
    ws["I5"] = 31
    assert (
        _upload(
            client, _file(wb), v, confirm=True, key=uuid4().hex, digest=p["digest"]
        ).status_code
        == 409
    )
    assert (
        _upload(
            client, raw, v, confirm=True, key=uuid4().hex, digest=p["digest"]
        ).status_code
        == 200
    )
    assert [x["qty"] for x in svc.board(db, A)["shots"]] == [30]


def test_return_future_and_duplicate_identity(db, client, clock):
    wb = _export(db, client, _ready(db), day=clock[0].date().isoformat())
    ws = wb.active
    ws["I4"], ws["J4"] = 100, 110
    v = _version(db)
    p = _upload(client, _file(wb), v).json()
    assert len(p["entries"]) == 1 and p["issues"][0]["reason"] == "班次尚未开始"
    clock[0] += timedelta(hours=12)
    assert (
        _upload(
            client, _file(wb), v, confirm=True, key=uuid4().hex, digest=p["digest"]
        ).status_code
        == 409
    )
    for a, b in zip(ws[4], ws[5]):
        b.value = a.value
    assert _upload(client, _file(wb), v).status_code == 422
    ws.delete_rows(5)
    assert _upload(client, _file(wb), v).status_code == 422


def test_issue_to_handler_and_return_receipt_without_moving_any_job(db, client, clock):
    x, _y = _ready(db)
    initial = svc.board(db, A, True)
    msg = step(db, "issue", category="物料未到", line=x)
    svc.execute(db, A, u, msg)
    assert svc.execute(db, A, u, msg)["replayed"]
    floor = svc.board(db, A, True)
    assert floor["rows"] == initial["rows"] and floor["steps"] == initial["steps"]
    assert floor["version"] == initial["version"] and not svc.board(db, A)["shots"]
    issue = floor["feedback"][0]
    assert (
        issue["tool"] == "M0" and issue["bill"] == "O0" and issue["note"] == "物料未到"
    )
    assert not svc.board(db, B, True)["feedback"]
    with pytest.raises(HTTPException, match="已反馈"):
        svc.execute(db, A, u, {**msg, "key": uuid4().hex})
    with pytest.raises(HTTPException, match="200"):
        post(db, "resolve", ref=msg["key"], reply="1" * 201)
    with pytest.raises(HTTPException, match="已被处理"):
        post(db, "resolve", B, ref=msg["key"])
    assert svc.board(db, A)["floorIssues"][msg["key"]] == issue
    clock[0] += timedelta(minutes=8)
    post(db, "resolve", ref=msg["key"], reply="  物料已送到  ")
    assert not svc.board(db, A)["floorIssues"]
    result = svc.board(db, A, True)["feedback"][0]
    assert result["reply"] == "物料已送到" and result["closedBy"] == u.display_name
    assert result["closedAt"] > result["stamp"]
    assert svc.board(db, A)["handoverLog"][0]["reply"] == result["reply"]
    assert not svc.board(db, B, True)["feedback"]
    clock[0] += timedelta(days=8)
    assert not svc.board(db, A, True)["feedback"]
    assert svc.board(db, A)["handoverLog"][0]["reply"] == result["reply"]


def test_issue_only_against_recognized_published_task(db, client):
    x, y = _ready(db)
    for args in ({"line": x, "category": "非标准"}, {"note": "  "}):
        assert (
            client.post(PATH + "/actions", json=step(db, "issue", **args)).status_code
            == 422
        )
    assert (
        client.post(
            PATH + "/actions", json=step(db, "issue", line=y, category="缺夹具")
        ).status_code
        == 409
    )
    svc.execute(db, A, u, step(db, "up"))
    valid = step(db, "issue", line=y, category="模具异常", note="水路未接")
    svc.execute(db, A, u, valid)
    alert = svc.board(db, A, True)["feedback"][0]
    assert alert["tool"] == "M1" and alert["line"] == y
    old = step(db, "issue", line=y, note="仍在核对")
    post(db, "publish", ids=[x, y])
    assert client.post(PATH + "/actions", json=old).status_code == 409
    assert len(svc.board(db, A, True)["feedback"]) == 1


def test_prep_uses_released_time_and_holds_draft_moves_and_unmounted_reporting(
    db, clock
):
    x, y = _ready(db)
    first = svc.board(db, A, True)
    assert [p["id"] for p in first["preparations"]] == [x]
    assert first["preparations"][0]["period"] == "已到计划时间"
    station(db, mid="2")
    assign(db, y, mid="2")
    assert svc.board(db, A, True)["preparations"] == first["preparations"]
    clock[0] += timedelta(hours=12)
    prepared = svc.board(db, A, True)["preparations"]
    assert prepared[1]["machine"] == "1" and prepared[1]["id"] == y
    assert prepared[1]["ahead"] == x and prepared[1]["period"] == "下一班"
    post(db, "progress", entries=[{**entry(x, 12), "day": "2026-01-03"}])
    assert [p["id"] for p in svc.board(db, A, True)["preparations"]] == [y]
    assert not svc.board(db, A)["mounted"]
    station(db, stopped=True, reason="停机核实")
    assert not svc.board(db, A, True)["preparations"]


def test_prep_mounted_skips_same_tool_continuation_but_keeps_color_changes(db, clock):
    a, b, c = [
        order(db, n, color=color, qty=15) for n, color in enumerate(("红", "红", "黄"))
    ]
    station(db, tool="MX", color="红")
    for oid in (a, b, c):
        assign(db, oid)
    post(db, "publish", ids=[a, b, c])
    before = svc.board(db, A, True)
    assert len(before["preparations"]) == 1 and before["preparations"][0]["id"] == c
    assert before["preparations"][0]["ahead"] == b
    clock[0] += timedelta(minutes=70)
    post(
        db,
        "progress",
        entries=[
            {**entry(oid, q), "day": "2026-01-03"}
            for oid, q in [(a, 15), (b, 15), (c, 1)]
        ],
    )
    assert not svc.board(db, A, True)["preparations"]


def _report(db, client):
    r = client.post(PATH + "/capacity-preview", json=_version(db))
    assert r.status_code == 200, r.text
    return r.json()


def test_capacity_closed_only_corrected_stable_and_read_only(db, client, monkeypatch):
    now, x, _y, _ = _pace_run(db, monkeypatch)
    before = svc.board(db, A)
    floor = svc.board(db, A, True)
    result = _report(db, client)
    assert result["through"] == before["pace"]["through"] and len(result["groups"]) == 1
    g = result["groups"][0]
    assert g["machine"] == "1" and g["tool"] == "MX" and g["standard"] == 1200
    assert [s["qty"] for s in g["samples"]] == [800, 790, 800, 810, 800]
    assert g["recent"] == {"count": 5, "median": 800} and not g["prior"]["count"]
    assert before == svc.board(db, A) and floor == svc.board(db, A, True)
    v = _version(db)
    assert (
        client.post(PATH.replace(A, B) + "/capacity-preview", json=v).status_code == 403
    )
    for key in v:
        assert (
            client.post(PATH + "/capacity-preview", json={**v, key: -1}).status_code
            == 409
        )
    post(
        db,
        "progress",
        entries=[
            {**entry(x, 850), "mode": "total"},
            {**entry(x, 111), "day": "2026-01-04", "shift": "夜班"},
        ],
    )
    corrected = _report(db, client)["groups"][0]
    assert corrected["samples"][0]["qty"] == 850 and corrected["recent"] == g["recent"]
    now[0] += timedelta(days=7)
    older = _report(db, client)["groups"][0]
    assert older["prior"] == g["recent"] and older["recent"] == {
        "count": 1,
        "median": None,
    }
    now[0] += timedelta(days=8)
    assert not _report(db, client)["groups"]


def test_capacity_excludes_zero_mixed_shifts_and_unresolved_intervals(
    db, client, monkeypatch
):
    now, x, y, _ = _pace_run(db, monkeypatch, values=(800, 0, 900, 980, 650))
    post(db, "progress", entries=[entry(y, 50)])
    now[0] += timedelta(hours=1)
    notice = step(db, "issue", category="机台故障")
    svc.execute(db, A, u, notice)
    post(
        db,
        "progress",
        entries=[{**entry(x, 321), "day": "2026-01-04", "shift": "夜班"}],
    )
    now[0] += timedelta(hours=12)
    result = _report(db, client)
    assert [s["qty"] for s in result["groups"][0]["samples"]] == [900, 980, 650]
    assert result["omitted"] == {
        "同班混产或转机": 2,
        "零产或冲回": 1,
        "交接或现场异常": 1,
    }
    post(db, "resolve", ref=notice["key"])
    assert _report(db, client) == result


def test_capacity_short_finish_and_fluctuation_do_not_set_rate(db, client, monkeypatch):
    _pace_run(db, monkeypatch, values=(100, 1000, 120, 1100, 100), quantity=2420)
    result = _report(db, client)
    assert result["omitted"] == {"收尾班": 1}
    assert result["groups"][0]["recent"] == {"count": 4, "median": None}


def test_sheet_rejects_changed_actor_quantity_and_prior_corrections_with_same_total(
    db, client, monkeypatch
):
    x, y = _ready(db)
    post(db, "progress", entries=[entry(x, 12)])
    wb = _export(db, client, [x, y], "白班")
    wb.active["I4"] = 19
    wb.active["I5"] = 30
    v = _version(db)
    raw = _file(wb)
    p = _upload(client, raw, v).json()
    assert len(p["entries"]) == 2
    with monkeypatch.context() as m:
        m.setattr(u, "id", "another-user")
        assert (
            _upload(
                client, raw, v, confirm=True, key=uuid4().hex, digest=p["digest"]
            ).status_code
            == 409
        )
    post(db, "progress", entries=[entry(x, 2), entry(x, -2)])
    post(db, "order", id=y, values={"qty": 480})
    check = _upload(client, raw, _version(db)).json()
    assert not check["entries"] and [i["cell"] for i in check["issues"]] == ["I4", "I5"]
    assert [s["qty"] for s in svc.board(db, A)["shots"]].count(30) == 0


def test_capacity_feedback_for_later_job_does_not_discount_running_mold(
    db, client, monkeypatch
):
    now, x, y, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(hours=1)
    alert = step(db, "issue", line=y, category="缺夹具")
    svc.execute(db, A, u, alert)
    post(
        db,
        "progress",
        entries=[{**entry(x, 790), "day": "2026-01-04", "shift": "夜班"}],
    )
    now[0] += timedelta(hours=12)
    green = _report(db, client)
    assert green["groups"][0]["recent"] == {"count": 6, "median": 800}
    assert not green["omitted"]
    post(db, "resolve", ref=alert["key"])
    assert _report(db, client) == green


def test_capacity_whole_stopped_interval_remains_excluded_after_restart(
    db, client, monkeypatch
):
    now, x, _, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(hours=3)
    station(db, stopped=True, reason="检修")
    now[0] += timedelta(hours=36)
    station(db, stopped=False, reason="恢复")
    post(
        db,
        "progress",
        entries=[
            {**entry(x, 60), "day": day, "shift": shift}
            for day, shift in [
                ("2026-01-04", "夜班"),
                ("2026-01-05", "白班"),
                ("2026-01-05", "夜班"),
                ("2026-01-06", "白班"),
            ]
        ],
    )
    now[0] += timedelta(hours=21)
    post(
        db,
        "progress",
        entries=[{**entry(x, 805), "day": "2026-01-06", "shift": "夜班"}],
    )
    report = _report(db, client)
    assert report["omitted"] == {"交接或现场异常": 4}
    assert report["groups"][0]["samples"][-1]["qty"] == 805


def test_capacity_no_release_no_projection_and_no_writes(db, client):
    station(db)
    oid = order(db, qty=5000)
    assign(db, oid)
    post(db, "progress", entries=[entry(oid, 100)])
    v = _version(db)
    report = _report(db, client)
    assert not report["groups"]
    assert report["omitted"] == {"无完整发布依据或停产": 1}
    assert _version(db) == v


def test_capacity_pause_after_handover_does_not_erase_valid_history(
    db, client, monkeypatch
):
    now, x, _, _ = _pace_run(db, monkeypatch)
    before = _report(db, client)
    now[0] += timedelta(minutes=5)
    post(db, "status", ids=[x], status="暂停")
    now[0] += timedelta(minutes=5)
    post(db, "status", ids=[x], status="恢复")
    assert _report(db, client) == before
    post(
        db,
        "progress",
        entries=[{**entry(x, 600), "day": "2026-01-04", "shift": "夜班"}],
    )
    now[0] += timedelta(hours=12)
    updated = _report(db, client)
    assert updated["groups"] == before["groups"]
    assert updated["omitted"] == {"交接或现场异常": 1}


def test_capacity_reissue_at_new_machine_cannot_turn_mixed_shift_into_full_shift(
    db, client, clock
):
    clock[0] = T - timedelta(hours=1)
    x, y = order(db, qty=24000, target=2400), order(db, 2, mold="MY", qty=2500)
    station(db, tool="MX")
    station(db, mid="2", allow="MY")
    for oid in (x, y):
        assign(db, oid)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    post(db, "publish", ids=[x, y])
    clock[0] = T + timedelta(hours=13)
    post(db, "progress", entries=[entry(x, 500), entry(y, 350)])
    before = _report(db, client)
    assert before["omitted"] == {"同班混产或转机": 2}
    assert not before["groups"]
    assign(db, y, mid="2")
    assert _report(db, client) == before
    post(db, "publish", ids=[x, y])
    assert _report(db, client) == before


def test_archived_sender_does_not_block_other_cells_in_receiving_sheet(
    db, client, monkeypatch
):
    station(db)
    station(db, B)
    x = order(db)
    assign(db, x)
    post(db, "progress", entries=[entry(x, 100)])
    post(db, "status", ids=[x], status="暂停")
    ref = send(db, x)
    post(db, "accept", B, ref=ref)
    loan = svc.board(db, B)["rows"][0]["id"]
    assign(db, loan, B)
    post(db, "progress", B, entries=[entry(loan, 200)])
    y = order(db, 2, plant=B, mold="MY")
    assign(db, y, B)
    monkeypatch.setattr(u, "factory_scopes", (B,))
    monkeypatch.setattr(u, "grants", (replace(u.grants[0], factory_id=B),))
    wb = _export(db, client, [loan, y], "白班", factory=B)
    assert wb.active["I4"].value == 200
    wb.active["I4"], wb.active["I5"] = 190, 200
    raw = _file(wb)
    pre = _upload(client, raw, _version(db, B), factory=B).json()
    assert len(pre["entries"]) == 2
    post(db, "receive", ref=ref, index=0, qty=800)
    post(db, "archive", ids=[x])
    v = _version(db, B)
    origin = _version(db)
    assert (
        _upload(
            client,
            raw,
            v,
            factory=B,
            key=uuid4().hex,
            confirm=True,
            digest=pre["digest"],
        ).status_code
        == 409
    )
    review = _upload(client, raw, v, factory=B).json()
    assert [e["cell"] for e in review["issues"]] == ["I4"]
    assert [e["id"] for e in review["entries"]] == [y]
    assert (
        client.post(
            f"/api/injection-center/{B}/progress-preview",
            json={**v, "entries": review["entries"]},
        ).status_code
        == 200
    )
    saved = _upload(
        client,
        raw,
        v,
        factory=B,
        key=uuid4().hex,
        confirm=True,
        digest=review["digest"],
    )
    assert saved.status_code == 200, saved.text
    assert {r["id"]: r["done"] for r in svc.board(db, B)["rows"]} == {loan: 300, y: 200}
    assert _version(db) == origin


def test_capacity_after_transfer_late_correction_belongs_to_original_shift_and_station(
    db, client, clock
):
    clock[0] = T - timedelta(hours=1)
    x = order(db, qty=24000, target=2400)
    station(db, tool="MX")
    station(db, mid="2")
    assign(db, x)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    post(db, "publish", ids=[x])
    for index in range(3):
        clock[0] = T + timedelta(hours=(index + 1) * 12)
        post(
            db,
            "progress",
            entries=[
                {
                    **entry(x, 800),
                    "day": (T + timedelta(hours=index * 12)).date().isoformat(),
                    "shift": "夜班" if index % 2 else "白班",
                }
            ],
        )
    before = _report(db, client)
    assert before["groups"][0]["recent"] == {"count": 3, "median": 800}
    clock[0] += timedelta(minutes=5)
    svc.execute(db, A, u, step(db, "down"))
    assign(db, x, mid="2")
    post(db, "publish", ids=[x])
    assert _report(db, client) == before
    clock[0] += timedelta(minutes=5)
    post(db, "progress", entries=[{**entry(x, 805), "mode": "total"}])
    corrected = _report(db, client)
    assert not corrected["omitted"]
    assert len(corrected["groups"]) == 1
    group = corrected["groups"][0]
    assert group["machine"] == "1" and group["recent"] == {"count": 3, "median": 800}
    assert [s["qty"] for s in group["samples"]] == [805, 800, 800]
    post(db, "publish", ids=[x])
    assert _report(db, client) == corrected
