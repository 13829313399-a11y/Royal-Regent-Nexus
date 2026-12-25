"""Synthetic fixtures only. Browser trials and real-workbook reconciliation are separate."""

import json
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.injection_center import router
from app.db import Base, get_db
from app.models.auth import AuthAuditLog
from app.models.injection_center import Draft, Master
from app.services.auth import AuthGrantContext, get_current_user
from app.services.injection_center import (
    catalog,
    catalog_excel,
    changeover,
    deadlines,
    delivery,
    excel,
    planning,
)
from app.services.injection_center import engine as en
from app.services.injection_center import service as svc
from app.services.injection_center.core_pull import (
    NOT_REQUIRED,
    REQUIRED,
    UNKNOWN,
    master_view,
    rating_code,
)

A = "huaxing"
B = "huakang-a"
u = SimpleNamespace(
    id="trial", display_name="登记员", username="tester", factory_scopes=(A,),
    grants=(AuthGrantContext("trial", "登记员", A, "production", frozenset()),),
)
T = datetime.fromisoformat("2026-01-01T08:00:00")


@pytest.fixture
def db():
    e = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(
        e,
        tables=[
            t
            for t in Base.metadata.tables.values()
            if t.name.startswith("injection_center_")
        ],
    )
    with Session(e, autoflush=False) as s:
        yield s
    e.dispose()


def post(db, kind, f=A, **kw):
    v, _ = svc.read(db, f)
    kw.setdefault("catalogVersion", catalog.revision(db))
    return svc.execute(db, f, u, dict(kind=kind, key=uuid4().hex, version=v, **kw))


def station(db, f=A, mid="1", **values):
    post(
        db,
        "machine",
        f,
        values={
            "id": mid,
            "workshop": "C车间",
            "rating": "14A",
            "allow": "MX",
            "core": True,
            **values,
        },
    )


def standard(**values):
    return dict(
        {
            "rating": "14A",
            "coreRequirement": NOT_REQUIRED,
            "name": "测试件",
            "arm": "无需",
            "target": 300,
            "weight": 10,
        },
        **values,
    )


def order(db, number=1, plant=A, *, registered=True, **values):
    mold = catalog.code(values.get("mold", "MX"))
    if registered and not db.get(Master, (catalog.SHARED, mold)):
        catalog.edit(
            db,
            mold,
            standard(
                **{
                    k: values[k]
                    for k in ("rating", "name", "target", "weight")
                    if k in values
                }
            ),
        )
        db.flush()
    post(
        db,
        "order",
        plant,
        values={
            "bill": f"O{number}",
            "mold": "MX",
            "material": "PP",
            "qty": 300,
            "rating": "14A",
            "target": 300,
            "name": "测试件",
            "weight": 10,
            "price": 0.4,
            "due": "2026-01-05",
            **values,
        },
    )
    return list(svc.read(db, plant)[1]["orders"])[-1]


def report(db, oid, qty, f=A):
    return post(db, "progress", f, entries=[entry(oid, qty)])


def entry(oid, qty):
    return {"id": oid, "qty": qty, "shift": "白班", "day": "2026-01-01", "note": "实收"}


def assign(db, oid, f=A, mid="1"):
    return post(db, "move", f, moves=[{"ids": [oid], "machine": mid}])


def stop_and_requeue(db, oid, factory=A):
    post(db, "status", factory, ids=[oid], status="暂停")
    post(db, "status", factory, ids=[oid], status="恢复")


def test_ledger_release_replay_and_corrections(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    assert svc.board(db, A, True)["rows"] == []
    post(db, "publish", ids=[oid])
    p = {
        "version": 4,
        "kind": "progress",
        "key": "progress-a",
        "entries": [entry(oid, 200), entry(oid, 50)],
    }
    svc.execute(db, A, u, p)
    assert svc.execute(db, A, u, p)["replayed"]
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, {**p, "key": "stale001"})
    b = svc.board(db, A)
    assert [s["qty"] for s in b["shots"]] == [200, 50]
    r = b["rows"][0]
    assert (r["done"], r["left"], r["kg"], r["value"]) == (250, 50, 0.505, 20)
    assert r["status"] == "生产中"
    with pytest.raises(HTTPException, match="在制"):
        post(db, "order", id=oid, values={"note": "草稿限定"})
    post(db, "status", ids=[oid], status="暂停")
    post(db, "order", id=oid, values={"note": "草稿限定"})
    released = svc.board(db, A, True)["rows"][0]
    assert (
        released["done"] == 250 and not released.get("note") and "price" not in released
    )
    with pytest.raises(HTTPException):
        report(db, oid, -251)
    db.rollback()
    report(db, oid, 60)
    assert svc.board(db, A)["rows"][0]["left"] == -10
    report(db, oid, -10)
    post(db, "archive", ids=[oid])
    assert not svc.board(db, A, True)["rows"]
    post(db, "restore", ids=[oid])
    assert not svc.board(db, A, True)["rows"]
    assert len(svc.board(db, A)["shots"]) == 4


def test_sequence_capacity_shift_and_lock(db):
    station(db)
    station(db, mid="2")
    oid = order(db)
    oid2 = order(db, 2)
    assign(db, oid)
    assign(db, oid2)
    data = svc.read(db, A)[1]
    out = en.plan(data, {}, T)
    assert out[oid2]["start"] == out[oid]["end"] and out[oid2]["setup"] == 0
    assert out[oid]["late"] == 0 and out[oid2]["late"] == 1
    data["daysOff"] = ["2026-01-02"]
    assert en.plan(data, {}, T)[oid]["late"] == 1
    data["orders"][oid2]["color"] = "蓝"
    assert en.plan(data, {}, T)[oid2]["change"] == "转色"
    data["orders"][oid2]["machine"] = "2"
    assert en.plan(data, {}, T)[oid2]["prepare"] >= en.plan(data, {}, T)[oid]["end"]
    data["orders"][oid]["machine"] = ""
    data["orders"][oid2]["locked"] = True
    with pytest.raises(HTTPException):
        en.trial(deepcopy(data), {}, T, [oid], "1")
    assert en.trial(deepcopy(data), {}, T, [oid])["moves"][0]["machine"] == "2"
    assert [en.last_shift(T.replace(hour=h)) for h in (7, 8, 20)] == [
        {"day": "2025-12-31", "shift": "白班"},
        {"day": "2025-12-31", "shift": "夜班"},
        {"day": "2026-01-01", "shift": "白班"},
    ]


@pytest.mark.parametrize("factory", ["huaxing", "huakang-a", "huakang-b", "huadeng"])
def test_10a_trial_uses_shared_12a_time_but_keeps_10a_capacity(db, factory):
    assert svc.board(db, factory)["rates"]["10A"] == en.RATES["12A"] == [64.8, 36]
    station(db, factory, rating="10A")
    station(db, factory, mid="2", rating="7A")
    oid = order(db, plant=factory, rating="10A", color="红", powder="01")
    v, data = svc.read(db, factory)
    trial = en.trial(deepcopy(data), {}, T, [oid])
    assert trial["skipped"] == [] and trial["moves"][0]["machine"] == "1"
    slot = trial["diff"][0]["new"]
    assert (slot["change"], slot["setup"], slot["level"]) == ("转模转色", 100.8, "可接")
    assert slot["start"] == "2026-01-01T09:40:48"
    assert slot["end"] == "2026-01-02T09:40:48"
    assert svc.board(db, factory)["version"] == v
    with pytest.raises(HTTPException, match="禁止大模上小机"):
        assign(db, oid, factory, mid="2")
    assign(db, oid, factory)
    bigger = order(db, 2, plant=factory, mold="BIG", rating="12A")
    with pytest.raises(HTTPException, match="禁止大模上小机"):
        assign(db, bigger, factory)
    assert svc.board(db, factory, True)["rows"] == []
    post(db, "publish", factory, ids=[oid])
    assert svc.board(db, factory, True)["rows"][0]["setup"] == 100.8


@pytest.mark.parametrize("stored", [None, [20, 15]])
def test_10a_legacy_calendar_board_plan_and_export_agree(db, stored):
    station(db)
    oid = order(db, rating="10A", color="白")
    assign(db, oid)
    draft = db.get(Draft, A)
    old = deepcopy(draft.data)
    old["rates"].pop("10A")
    if stored:
        old["rates"]["10A"] = stored
    old["rates"]["12A"] = [88, 33]
    draft.data = old
    db.commit()
    v, data = svc.read(db, A)
    board = svc.board(db, A)
    assert board["rates"]["10A"] == [64.8, 36]
    assert board["rates"]["12A"] == [88, 33]
    assert board["rows"][0]["slot"]["setup"] == 100.8
    assert board["rows"][0]["slot"]["level"] == "可接"
    raw = excel.export_standard(A, v, data, [], {}, T, [])
    with BytesIO(raw) as source:
        book = load_workbook(source, read_only=True)
        try:
            assert [c.value for c in book["工模资料"]["O2:P2"][0]] == [64.8, 36]
        finally:
            book.close()
    calendar = {"anchor": "2026-01-01T08:00", "daysOff": [], "rating": "10.0Ａ"}
    with pytest.raises(HTTPException, match="四厂统一"):
        post(db, "calendar", **calendar, setup=30, wash=15)
    assert svc.board(db, A)["version"] == v
    post(db, "calendar", **calendar, setup=64.8, wash=36)
    assert db.get(Draft, A).data["rates"] == old["rates"]
    assert svc.board(db, A)["rows"][0]["slot"]["start"] == "2026-01-01T09:40:48"


def test_10a_reorder_recalculates_preparation_and_preserves_release(db):
    station(db)
    post(db, "calendar", daysOff=[], anchor=T.isoformat())
    first = order(db, rating="10A", color="红", powder="01")
    same = order(db, 2, rating="10A", color="红", powder="01")
    powder = order(db, 3, rating="10A", color="红", powder="02")
    other = order(db, 4, rating="10A", mold="SECOND", color="红", powder="02")
    for oid in [first, same, powder, other]:
        assign(db, oid)

    def slots():
        return {r["id"]: r["slot"] for r in svc.board(db, A)["rows"]}

    original = slots()
    assert [original[i]["setup"] for i in (first, same, powder, other)] == [
        100.8,
        0,
        36,
        64.8,
    ]
    post(db, "publish", ids=[first, same, powder, other])
    released = svc.board(db, A, True)["rows"]
    post(db, "move", moves=[{"ids": [other], "machine": "1", "before": same}])
    moved = slots()
    assert moved[other]["setup"] == moved[same]["setup"] == 100.8
    assert moved[powder]["end"] > original[powder]["end"]
    post(db, "order", id=other, values={"wash": 15})
    assert slots()[other]["setup"] == 79.8
    assert slots()[same]["setup"] == 100.8
    post(db, "order", id=other, values={"wash": ""})
    assert slots() == moved
    assert svc.board(db, A, True)["rows"] == released


def test_aging_machine_and_missing_time(db):
    station(db, rating="40A")
    oid = order(db, rating="40A")
    assign(db, oid)
    with pytest.raises(HTTPException):
        post(db, "publish", ids=[oid])
    post(db, "order", id=oid, values={"setup": 20, "wash": 15})
    estimated = svc.board(db, A)["rows"][0]["slot"]
    assert estimated["end"] and estimated["level"] == "待核"
    with pytest.raises(HTTPException):
        post(db, "publish", ids=[oid])
    post(
        db,
        "calendar",
        anchor="2026-01-01T08:00",
        daysOff=[],
        rating="40A",
        setup=20,
        wash=15,
    )
    post(db, "publish", ids=[oid])
    station(db, ban="PP，PVC", reason="现场复核")
    row = svc.board(db, A)["rows"][0]
    assert row["slot"]["level"] == "不可接"
    assert svc.board(db, A, True)["held"] == ["1"]
    assert not svc.board(db, A, True)["rows"]
    with pytest.raises(HTTPException):
        post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException):
        post(db, "order", id=oid, values={"material": None})
    with pytest.raises(HTTPException):
        station(db, available="2026-01-01T08:00:00Z")


def send(db, oid, to=B):
    post(
        db,
        "ship",
        ids=[oid],
        tool="MX",
        target=to,
        items=[{"line": oid, "name": "胶件", "qty": 800, "unit": "件"}],
    )
    return svc.read(db, A)[1]["orders"][oid]["shipment"]


def test_handoff_one_mold_and_closed_receiver_scope(db):
    station(db)
    station(db, B)
    one = order(db, mold="mx")
    other = order(db, 2)
    assign(db, one)
    assign(db, other)
    report(db, one, 30)
    post(db, "publish", ids=[one, other])
    with pytest.raises(HTTPException, match="请先停机"):
        send(db, one)
    post(db, "status", ids=[one], status="暂停")
    ref = send(db, one)
    assert not svc.board(db, A, True)["rows"]
    assert svc.read(db, A)[1]["orders"][other]["status"] == "等模"
    with pytest.raises(HTTPException):
        assign(db, other)
    post(db, "accept", B, ref=ref)
    b = svc.board(db, B)
    assert len(b["rows"]) == 1 and b["rows"][0]["done"] == 30
    assert b["shots"][0]["shift"] == "期初" and not b["rows"][0].get("price")
    loan = b["rows"][0]["id"]
    with pytest.raises(HTTPException):
        order(db, 3, plant=B, tool=b["rows"][0]["tool"])
    assign(db, loan, B)
    assert svc.board(db, B)["rows"][0]["status"] == "已排"
    report(db, loan, 220, B)
    assert svc.board(db, A)["rows"][0]["done"] == 250
    assert svc.board(db, B)["rows"][0]["status"] == "生产中"
    with pytest.raises(HTTPException, match="在制"):
        post(db, "return", B, ref=ref)
    post(db, "status", B, ids=[loan], status="暂停")
    post(db, "return", B, ref=ref)
    post(db, "arrive", ref=ref)
    assert not svc.board(db, A, True)["rows"]
    post(db, "status", ids=[one], status="恢复")
    assign(db, one)
    assert svc.read(db, A)[1]["orders"][one]["status"] == "已排"
    report(db, one, 50)
    assert svc.board(db, B)["rows"][0]["done"] == 250
    with pytest.raises(HTTPException):
        post(db, "archive", ids=[one])
    post(db, "receive", ref=ref, index=0, qty=800)
    post(db, "archive", ids=[one])


@pytest.mark.parametrize("correction", ["after", "in_transit", "withdraw", "legacy"])
def test_returning_tool_needs_new_output_even_on_previously_finished_lines(
    db, monkeypatch, correction
):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    station(db)
    station(db, B)
    done, sent = order(db), order(db, 2)
    assign(db, done)
    assign(db, sent)
    report(db, done, 300)
    ref = send(db, sent)
    if correction != "withdraw":
        post(db, "accept", B, ref=ref)
    if correction in {"in_transit", "withdraw"}:
        report(db, done, -3)
        report(db, done, 1)
        assert svc.board(db, A)["rows"][0]["status"] == "已排"
    if correction != "withdraw":
        post(db, "return", B, ref=ref)
    post(db, "arrive", ref=ref)
    if correction == "legacy":
        draft = db.get(Draft, A)
        draft.data = {k: v for k, v in draft.data.items() if k != "toolRunAfter"}
        db.commit()
    if correction in {"after", "legacy"}:
        report(db, done, -2)
    row = next(r for r in svc.board(db, A)["rows"] if r["id"] == done)
    assert (row["done"], row["status"], row["slot"]["setup"]) == (298, "已排", 86.4)
    report(db, done, 1)
    row = next(r for r in svc.board(db, A)["rows"] if r["id"] == done)
    assert row["status"] == "生产中" and row["slot"]["setup"] == 0


def test_external_and_internal_receipt_complete(db):
    station(db, B)
    oid = order(db)
    ref = send(db, oid)
    post(db, "accept", B, ref=ref)
    loan = svc.board(db, B)["rows"][0]["id"]
    assign(db, loan, B)
    report(db, loan, 300, B)
    post(db, "receive", ref=ref, index=0, qty=400)
    with pytest.raises(HTTPException):
        post(db, "archive", ids=[oid])
    post(db, "receive", ref=ref, index=0, qty=400)
    post(db, "archive", ids=[oid])
    with pytest.raises(HTTPException):
        report(db, loan, -20, B)
    post(db, "return", B, ref=ref)
    post(db, "arrive", ref=ref)
    two = order(db, 2)
    post(
        db,
        "ship",
        ids=[two],
        tool="MX",
        target="hunan",
        items=[{"line": two, "name": "胶件", "qty": 25, "unit": "套"}],
    )
    outside = next(t for t in svc.receipts(db, A) if t["target"] == "hunan")
    post(db, "receive", ref=outside["id"], index=0, qty=25)
    post(db, "archive", ids=[two])
    assert next(r for r in svc.board(db, A)["rows"] if r["id"] == two)["done"] == 0


def binary(wb):
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_round_trip_ignores_calculations(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    report(db, oid, 200)
    post(db, "status", ids=[oid], status="暂停")
    v, d = svc.read(db, A)
    shots, totals = svc.journal(db, d)
    book = excel.export_standard(A, v, d, shots, totals, T, [])
    assert excel.preview_standard(d, book, A, v)["rows"] == []
    wb = load_workbook(BytesIO(book))
    assert wb.active["M2"].value == "=K2-L2"
    wb.active["M2"] = 1234
    wb["班次明细"]["D2"] = 500000
    wb.active["N2"] = 600
    wb.active["Q2"] = "ABS"
    raw = binary(wb)
    with pytest.raises(HTTPException):
        excel.preview_standard(d, raw, B, v)
    svc.execute(
        db,
        A,
        u,
        {"kind": "import", "type": "standard", "version": v, "key": "standard1"},
        raw,
    )
    r = svc.board(db, A)["rows"][0]
    assert r["left"] == 100 and r["target"] == 300 and r["material"] == "ABS"
    with pytest.raises(HTTPException):
        excel.preview_standard(d, raw, A, v + 1)


def delivery_scenario(db, plant=A):
    station(db, plant, mid="A机")
    station(db, plant, mid="B机", rating="12A")
    post(db, "calendar", plant, daysOff=[], anchor=T.isoformat())
    ids = []
    for index, (mid, qty, due, bill) in enumerate(
        [
            ("A机", 1200, 8, "A旧单"),
            ("A机", 300, 5, "新单"),
            ("B机", 600, 16, "B旧单"),
            ("B机", 300, 5, "新单"),
        ]
    ):
        oid = order(
            db,
            index,
            plant,
            bill=bill,
            mold=f"M{index}",
            qty=qty,
            due=f"2026-01-{due:02d}",
            rating="12A" if index >= 2 else "14A",
        )
        assign(db, oid, plant, mid=mid)
        ids.append(oid)
    return ids


@pytest.mark.parametrize("plant", en.PLANTS)
def test_delivery_preview_read_only_same_plan_as_explicit_trial(db, plant):
    ids = delivery_scenario(db, plant)
    prior = deepcopy(db.get(Draft, plant).data)
    snapshot = svc.board(db, plant)
    data, _, totals, _ = svc.planning_state(db, plant, svc.read(db, plant)[1])
    data["_asOf"] = T
    copy = deepcopy(data)
    result = delivery.compare(data, totals, T, ids[1::2], [])
    assert data == copy
    assert (result["worst"], result["late"], result["unknown"]) == (4, 2, 0)
    assert result["recheck"] is None
    assert not result["partial"] and result["checked"] == 5
    assert [(o["type"], o["worst"], o["late"]) for o in result["options"]] == [
        ("steady", 4, 1),
        ("tradeoff", 2, 1),
    ]
    for o in result["options"]:
        actual = en.trial(deepcopy(data), totals, T, [], moves=[o["move"]])
        assert actual["diff"] == o["diff"]
        slipped = [d["id"] for d in o["diff"] if d["old"]["late"] < d["new"]["late"]]
        assert slipped == ([ids[0]] if o["type"] == "tradeoff" else [])
    with_moves = delivery.compare(
        data, totals, T, ids[1::2], [result["options"][0]["move"]]
    )
    assert with_moves["late"] == 1 and data == copy
    assert db.get(Draft, plant).data == prior
    assert svc.board(db, plant) == snapshot


def test_delivery_uses_actual_balances_and_checks_historical_anchor(db):
    first, a, other, b = delivery_scenario(db)
    extra = order(db, 9, bill="新单", mold="M9", qty=200)
    report(db, other, 15)
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    data["_asOf"] = T + timedelta(days=2)
    previous = deepcopy(data)
    res = delivery.compare(data, totals, T, [a, b], [])
    assert res["unknown"] == 1 and res["recheck"]["unknown"] == 1
    assert (
        res["recheck"]["at"] == "2026-01-03T08:00:00" and res["recheck"]["worst"] == 6
    )
    assert res["options"] and data == previous
    for option in res["options"]:
        assert not any(x["id"] in (other, extra) for x in option["diff"])
        assert option["recheck"]["worst"] <= res["recheck"]["worst"]
        if option["type"] == "steady":
            assert not any(
                x["after"] > x["before"] for x in option["recheck"]["changes"]
            )
    post(db, "lock", ids=[first])
    post(db, "lock", ids=[b])
    locked, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    assert not delivery.compare(locked, totals, T, [a, b], [])["options"]


def test_delivery_partial_scan_and_unknown_dependencies_never_promise_on_time(
    db, monkeypatch
):
    first, a, _, b = delivery_scenario(db)
    post(db, "order", id=first, values={"due": ""})
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    data["_asOf"] = T
    assert not delivery.compare(data, totals, T, [a], [])["options"]
    monkeypatch.setattr(delivery, "MAX_PROBES", 1)
    res = delivery.compare(data, totals, T, [a, b], [])
    assert res["partial"] and res["checked"] == 1


def test_delivery_shared_tool_chain_and_prior_run_match_full_replay(db, monkeypatch):
    _, a, _, b = delivery_scenario(db)
    for mid in ("C机", "D机", "E机", "独立机"):
        station(db, mid=mid)
    extra = []
    for n, (mid, mold) in enumerate(
        [("C机", "M1"), ("C机", "M5"), ("D机", "M5"), ("E机", "M6"), ("独立机", "M7")],
        start=5,
    ):
        oid = order(db, n, bill=f"后单{n}", mold=mold, qty=100, due="2026-02-10")
        assign(db, oid, mid=mid)
        extra.append(oid)
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    data["_asOf"] = T + timedelta(days=1, seconds=37)
    data["_previousRuns"] = {"E机": {"tool": data["orders"][extra[2]]["tool"]}}
    data["_startAt"] = {"E机": T + timedelta(hours=1)}
    connected = delivery._connected(data, en.plan(data, totals, T))
    assert connected["A机"] == connected["D机"] == connected["E机"]
    assert connected["独立机"] == {extra[-1]}
    before = deepcopy(data)
    result = delivery.compare(data, totals, T, [a, b], [])
    assert result["options"] and result["recheck"]["at"] == "2026-01-02T08:00:00"
    monkeypatch.setattr(
        delivery,
        "_connected",
        lambda view, _: dict.fromkeys(view["machines"], frozenset(view["orders"])),
    )
    assert delivery.compare(data, totals, T, [a, b], []) == result
    for option in result["options"]:
        exact = en.trial(deepcopy(data), totals, T, [], moves=[option["move"]])
        assert exact["diff"] == option["diff"]
    assert data == before


def test_delivery_preview_api_conflict_scope_and_snapshot(db):
    first, a, _, b = delivery_scenario(db)
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    path = "/api/injection-center/huaxing/delivery-preview"
    before = svc.board(db, A)
    payload = {
        "ids": [a, b],
        "moves": [],
        "version": before["version"],
        "catalogVersion": before["catalogVersion"],
    }
    response = client.post(path, json=payload)
    assert (
        response.status_code == 200
        and response.headers["cache-control"] == "private, no-store"
    )
    assert response.json()["eligible"] == 2
    assert client.post(path.replace("huaxing", B), json=payload).status_code == 403
    for bad in ([], [a, a], [first, a], ["other-plant"]):
        assert client.post(path, json={**payload, "ids": bad}).status_code == 422
    for field in ("version", "catalogVersion"):
        assert client.post(path, json={**payload, field: -1}).status_code == 409
    assert (
        client.post(
            path, json={**payload, "moves": [{"ids": [a], "machine": "B机"}]}
        ).status_code
        == 422
    )
    assert svc.board(db, A) == before


def test_actor_and_plant_scope(db):
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    assert client.get("/api/injection-center/huaxing/board").status_code == 200
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(**{**vars(u), "grants": ()})
    assert client.get("/api/injection-center/huaxing/board").status_code == 403
    app.dependency_overrides[get_current_user] = lambda: u
    floor = client.get("/api/injection-center/huaxing/floor")
    assert floor.status_code == 200 and floor.json()["rows"] == []
    assert floor.headers["cache-control"] == "private, no-store"
    db.add_all(Master(factory=A, mold=f"A{i}", data={}) for i in range(105))
    entry = {"fields": {"rating": ["14A两边抽芯"]}}
    db.add_all(
        Master(factory=code, mold=mold, data=entry)
        for code, mold in [(A, "Z1"), (B, "Z2")]
    )
    db.commit()
    path = "/api/injection-center/huaxing/master"
    assert len(client.get(path, params={"q": ""}).json()) == 100
    filtered = client.get(path, params={"q": "", "core": REQUIRED}).json()
    assert [x["mold"] for x in filtered] == ["Z1"]
    assert (
        filtered[0]["coreRequirement"] == REQUIRED
        and "两边抽芯" in filtered[0]["coreEvidence"]
    )
    assert client.get(path, params={"q": "", "core": "bad"}).status_code == 422
    assert (
        client.post("/api/injection-center/huakang-a/actions", json={}).status_code
        == 403
    )
    for plant in (
        B,
        "huakang-b",
        "huadeng",
        "group",
        "huakang-c",
        "huakang-d",
        "unknown",
    ):
        assert (
            client.get("/api/injection-center/" + plant + "/board").status_code == 403
        )
        assert (
            client.get("/api/injection-center/" + plant + "/floor").status_code == 403
        )


def test_warehouse_text_number_order_material_and_dedup(db):
    w = Workbook()
    s = w.active
    s.append(["啤 机 部 生 产 啤 货 表"])
    s.append(["单号:", "T-1", "交货日期:2026-02-14"])
    s.append(
        [
            "",
            "款号",
            "模具编号",
            "工模名称",
            "数量",
            "总套数",
            "啤数",
            "颜色",
            "色粉号",
            "用料名称",
            "模具日产量",
            "整啤毛重",
            "整啤净重",
            "总毛重",
            "啤机复期",
            "总净重",
            "水口比例",
            "备注",
        ]
    )
    for _ in range(2):
        s.append(["", "sku", "mx", "件", 12, 6, "3", "蓝", "20", "PP", 2400, 5, 4])
    s.append(["", "备注"])
    raw = binary(w)
    post(
        db,
        "master",
        mold="MX",
        values=standard(rating="14A两边抽芯", coreRequirement=REQUIRED),
    )
    db.add(
        Master(
            factory=A,
            mold="MX",
            data={"fields": {"material": ["ABS"], "price": [0.15]}},
        )
    )
    db.commit()
    preview = excel.preview_warehouse(db, A, en.blank(), raw)
    assert all(
        row["coreRequirement"] == REQUIRED and row["rating"] == "14A"
        for row in preview["rows"]
    )
    assert len(preview["rows"]) == 2 and not preview["rows"][0]["conflicts"]
    p = {
        "version": 1,
        "catalogVersion": 1,
        "key": "import-key",
        "kind": "import",
        "type": "warehouse",
    }
    svc.execute(db, A, u, p, raw)
    assert svc.execute(db, A, u, p, raw)["replayed"]
    rows = svc.board(db, A)["rows"]
    assert [r["material"] for r in rows] == ["PP", "PP"]
    assert all(
        r["coreRequirement"] == REQUIRED
        and r["target"] == 300
        and r["original"]["target"] == 2400
        for r in rows
    )
    assert all(r["qty"] == 3 and r["price"] == 0.15 for r in rows)
    for row in rows:
        post(db, "order", id=row["id"], values={"bill": "updated"})
    assert excel.preview_warehouse(db, A, svc.read(db, A)[1], raw)["duplicate"]


def test_repeated_shipment_cannot_hide_unreceived_items(db):
    station(db, B)
    oid = order(db)
    first = send(db, oid)
    post(db, "accept", B, ref=first)
    loan = svc.board(db, B)["rows"][0]["id"]
    assign(db, loan, B)
    report(db, loan, 200, B)
    post(db, "status", B, ids=[loan], status="暂停")
    post(db, "return", B, ref=first)
    post(db, "arrive", ref=first)
    post(
        db,
        "ship",
        ids=[oid],
        tool="MX",
        target=B,
        items=[{"line": oid, "name": "补交", "qty": 100, "unit": "件"}],
    )
    second = next(s["id"] for s in svc.receipts(db, A) if s["id"] != first)
    post(db, "accept", B, ref=second)
    loan2 = next(x["id"] for x in svc.board(db, B)["rows"] if x["loan"] == second)
    assign(db, loan2, B)
    report(db, loan2, 100, B)
    post(db, "receive", ref=second, index=0, qty=100)
    with pytest.raises(HTTPException):
        post(db, "archive", ids=[oid])
    post(db, "receive", ref=first, index=0, qty=800)
    post(db, "archive", ids=[oid])
    assert svc.board(db, A)["rows"][0]["done"] == 300


def test_mold_crosses_back_to_same_station_needs_setup(db):
    station(db, mid="2")
    station(db, mid="1", available="2026-01-01T12:00")
    first, second, third = [order(db, i) for i in range(3)]
    for oid, mid in ((first, "2"), (second, "2"), (third, "1")):
        assign(db, oid, mid=mid)
    slots = en.plan(svc.read(db, A)[1], {}, T)
    assert slots[first]["end"] == slots[third]["prepare"]
    assert slots[third]["end"] == slots[second]["prepare"]
    assert slots[second]["change"] == "转模"
    assert slots[second]["setup"] > 0


def test_future_shift_whole_batch_rolls_back(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    with pytest.raises(HTTPException):
        post(
            db,
            "progress",
            entries=[entry(oid, 75), {**entry(oid, 20), "day": "2999-01-01"}],
        )
    db.rollback()
    assert svc.board(db, A)["rows"][0]["done"] == 0


def test_external_unreceived_orders_stay_external_on_later_tool_trip(db):
    station(db)
    original, later = order(db), order(db, 2)
    first = send(db, original, "hunan")
    post(db, "arrive", ref=first)
    send(db, later)
    second = next(s["id"] for s in svc.receipts(db, A) if s["id"] != first)
    post(db, "arrive", ref=second)
    orders = svc.read(db, A)[1]["orders"]
    assert orders[original]["status"] == "外发"
    assert orders[later]["status"] == "待排"
    with pytest.raises(HTTPException):
        assign(db, original)
    post(db, "receive", ref=first, index=0, qty=800)
    post(db, "archive", ids=[original])


def test_report_preview_excludes_time_drift_on_an_unrelated_machine(db, monkeypatch):
    station(db, mid="X")
    station(db, mid="Y")
    x = order(db, 1, mold="XA")
    y = order(db, 2, mold="YB", qty=1, due="2026-01-04")
    assign(db, x, mid="X")
    assign(db, y, mid="Y")
    at = T.replace(hour=22, minute=28)
    monkeypatch.setattr(svc, "current", lambda: at)
    first = svc.board(db, A)
    original = next(r["slot"] for r in first["rows"] if r["id"] == y)
    assert original["late"] == 0
    at += timedelta(minutes=1)
    payload = {"version": first["version"], "entries": [entry(x, 10)]}
    assert "beforeSlot" not in svc.preview_progress(db, A, payload)[x]
    preview = svc.preview_progress(db, A, {**payload, "withBaseline": True})
    fresh = {r["id"]: r for r in svc.board(db, A)["rows"]}
    assert preview[x]["beforeSlot"] == fresh[x]["slot"]
    assert y not in preview and fresh[y]["slot"]["late"] == 1
    assert not svc.board(db, A)["shots"]


def test_report_preview_replans_downstream_without_writes(db):
    station(db)
    first, second = order(db), order(db, 2)
    assign(db, first)
    assign(db, second)
    before = svc.board(db, A)
    result = svc.preview_progress(
        db,
        A,
        {
            "version": before["version"],
            "entries": [entry(first, 200), entry(first, 50)],
        },
    )
    assert result[first]["done"] == 250 and result[first]["left"] == 50
    assert result[first]["slot"]["change"] == "生产中"
    assert result[first]["slot"]["setup"] == 0
    assert result[first]["kg"] == 0.505 and result[first]["value"] == 20.0
    assert result[second]["slot"]["end"] < before["rows"][1]["slot"]["end"]
    db.commit()
    assert not svc.board(db, A)["shots"]
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    assert svc.board(db, A)["version"] == before["version"]
    report(db, first, 300)
    report(db, second, 1)
    assert svc.board(db, A)["rows"][1]["status"] == "生产中"


@pytest.mark.parametrize(
    ("need", "capability", "expected"),
    [
        (REQUIRED, True, "可接"),
        (REQUIRED, False, "不可接"),
        (REQUIRED, None, "待核"),
        (NOT_REQUIRED, True, "可接"),
        (NOT_REQUIRED, False, "可接"),
        (NOT_REQUIRED, None, "可接"),
        (UNKNOWN, True, "不可接"),
        (UNKNOWN, False, "不可接"),
        (UNKNOWN, None, "不可接"),
    ],
)
def test_approved_mold_still_needs_core_check(db, need, capability, expected):
    station(db, core=capability)
    oid = order(db, registered=need != UNKNOWN)
    if need != UNKNOWN:
        post(db, "master", mold="mx", values={"coreRequirement": need})
    v, data = svc.read(db, A)
    r = data["orders"][oid]
    assert r["coreRequirement"] == need
    assert en.fit(data, r, data["machines"]["1"])["level"] == expected
    assert bool(en.trial(deepcopy(data), {}, T, [oid])["moves"]) == (expected == "可接")
    if expected == "不可接":
        with pytest.raises(
            HTTPException, match="工模资料待补" if need == UNKNOWN else "机台无抽芯功能"
        ):
            assign(db, oid)
        assert svc.read(db, A)[0] == v
        return
    assign(db, oid)
    if expected == "待核":
        with pytest.raises(HTTPException, match="抽芯"):
            post(db, "publish", ids=[oid])
        report(db, oid, 1)
        assert svc.board(db, A)["rows"][0]["status"] == "已排"
    else:
        post(db, "publish", ids=[oid])
        assert svc.board(db, A, True)["rows"][0]["coreRequirement"] == need


def test_core_requirement_is_shared_within_plant_and_held_if_corrected(db):
    station(db, core=False)
    a, b = order(db), order(db, 2)
    order(db, plant=B)
    for oid in [a, b]:
        assign(db, oid)
    post(db, "master", mold="MX", values={"coreRequirement": NOT_REQUIRED})
    post(db, "publish", ids=[a, b])
    assert len(svc.board(db, A, True)["rows"]) == 2
    version = svc.read(db, A)[0]
    with pytest.raises(HTTPException):
        post(db, "master", mold="MX", values={"coreRequirement": False})
    request = {
        "catalogVersion": catalog.revision(db),
        "version": version,
        "key": "core-pull-confirm",
        "kind": "master",
        "mold": "mx",
        "values": {"coreRequirement": REQUIRED},
    }
    svc.execute(db, A, u, request)
    assert svc.execute(db, A, u, request)["replayed"]
    with pytest.raises(HTTPException) as stale:
        svc.execute(db, A, u, {**request, "key": "core-pull-stale"})
    assert stale.value.status_code == 409
    # An unchecked legacy order checkbox cannot remove a master requirement.
    post(db, "order", id=b, values={"needsCore": False, "note": "补数"})
    assert all(r["slot"]["level"] == "不可接" for r in svc.board(db, A)["rows"])
    assert svc.board(db, A, True)["held"] == ["1"]
    assert not svc.board(db, A, True)["rows"]
    assert svc.board(db, B)["rows"][0]["coreRequirement"] == REQUIRED
    with pytest.raises(HTTPException, match="抽芯"):
        post(db, "master", mold="MX", values={"coreRequirement": UNKNOWN})
    assert svc.board(db, A, True)["held"] == ["1"]
    assert all(r["slot"]["level"] == "不可接" for r in svc.board(db, A)["rows"])
    post(db, "master", mold="MX", values={"coreRequirement": NOT_REQUIRED})
    station(db, core=False, ban="PP", reason="现场禁料")
    assert svc.board(db, A)["rows"][0]["slot"]["level"] == "不可接"


def test_core_master_evidence_and_excel_are_not_a_second_write_path(db):
    for rating in [
        "14A两边抽芯",
        "14A双抽芯",
        "14A模小长/电热+抽芯",
        "14A 抽芯模",
        "14A双+抽芯",
    ]:
        assert rating_code(rating) == "14A"
        assert (
            master_view({"fields": {"rating": [rating]}})["coreRequirement"] == REQUIRED
        )
    for ratings in [["7A"], ["7A不需抽芯"], ["14A", "14A抽芯"], ["抽芯待核"]]:
        assert (
            master_view({"fields": {"rating": ratings}})["coreRequirement"] == UNKNOWN
        )
    post(
        db,
        "master",
        mold="MX",
        values=standard(rating="14A抽芯", coreRequirement=REQUIRED),
    )
    order(db)
    v, data = svc.read(db, A)
    raw = excel.export_standard(A, v, data, [], {}, T, [])
    book = load_workbook(BytesIO(raw))
    molds = book["工模资料"]
    col = [c.value for c in molds[1]].index("抽芯要求") + 1
    assert molds.cell(2, col).value == REQUIRED
    molds.cell(2, col).value = NOT_REQUIRED
    assert not excel.preview_standard(data, binary(book), A, v)["rows"]
    assert svc.board(db, A)["rows"][0]["coreRequirement"] == REQUIRED


def test_legacy_trial_machine_edit_does_not_confirm_core_and_positive_order_is_protected(
    db,
):
    station(db)
    oid = order(db, needsCore=True)
    post(db, "master", mold="MX", values={"coreRequirement": NOT_REQUIRED})
    # Old offline exports had core=True for unmarked machines. A prior approval
    # changes the general edit date, but says nothing about the capability.
    draft = db.get(Draft, A)
    old = deepcopy(draft.data)
    old["source"] = "试跑"
    old["machines"]["1"].pop("coreConfirmedAt")
    assert old["machines"]["1"]["changedAt"]
    draft.data = old
    db.commit()
    assert svc.read(db, A)[1]["machines"]["1"]["core"] is None
    post(db, "machine", values={"id": "1", "allow": "MX,MY"})
    assert svc.read(db, A)[1]["machines"]["1"]["core"] is None
    assign(db, oid)
    with pytest.raises(HTTPException, match="抽芯"):
        post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException, match="原单已明确要求抽芯"):
        post(db, "order", id=oid, values={"needsCore": False})
    post(db, "machine", values={"id": "1", "core": True})
    post(db, "publish", ids=[oid])
    assert svc.board(db, A, True)["rows"][0]["coreRequirement"] == REQUIRED
    post(db, "machine", values={"id": "1", "core": False})
    assert svc.board(db, A, True)["held"] == ["1"]


def test_prior_accepted_loan_checks_the_specific_sending_line(db):
    station(db, B, core=False)
    post(
        db,
        "master",
        mold="MX",
        values=standard(rating="14A抽芯", coreRequirement=REQUIRED),
    )
    mine = order(db, needsCore=True)
    ref = send(db, mine)
    post(db, "accept", B, ref=ref)
    dest = db.get(Draft, B)
    old = deepcopy(dest.data)
    loan = next(iter(old["orders"].values()))
    loan.pop("loanCore")
    dest.data = old
    db.commit()
    post(db, "master", B, mold="MX", values={"coreRequirement": NOT_REQUIRED})
    row = svc.board(db, B)["rows"][0]
    assert row["coreRequirement"] == REQUIRED
    assert "14A抽芯" not in row["coreEvidence"]
    with pytest.raises(HTTPException, match="机台无抽芯功能"):
        assign(db, loan["id"], B)


def test_core_restrictions_follow_the_explicit_loan_only(db):
    station(db, B, core=False)
    post(db, "master", mold="MX", values=standard())
    mine = order(db)
    ref = send(db, mine)
    post(db, "accept", B, ref=ref)
    loan = svc.board(db, B)["rows"][0]
    assert loan["coreRequirement"] == NOT_REQUIRED
    assign(db, loan["id"], B)
    post(db, "publish", B, ids=[loan["id"]])
    post(db, "master", mold="MX", values={"coreRequirement": REQUIRED})
    assert svc.board(db, B)["rows"][0]["slot"]["level"] == "不可接"
    assert svc.board(db, B, True)["held"] == ["1"]
    assert not svc.board(db, B)["rows"][0].get("price")


def test_catalog_is_complete_four_plant_only_and_stale_update_is_rejected(db):
    for f in en.PLANTS:
        order(db, plant=f, registered=False)
    for bad in (
        {"rating": "14A"},
        standard(weight=0),
        standard(gross=8),
        standard(water=10),
        standard(material="ABS"),
        standard(price=9),
    ):
        with pytest.raises(HTTPException):
            post(db, "master", mold="mx", values=bad)
    assert not catalog.library(db)
    post(
        db,
        "master",
        mold=" mx ",
        values=standard(gross=12, pieceWeight=2, water="10%", rating="14Ａ"),
    )
    for f in en.PLANTS:
        row = svc.board(db, f)["rows"][0]
        assert (
            not row["missingMaster"] and row["water"] == 0.1 and row["rating"] == "14A"
        )
        assert row["kg"] == 3.03
    with pytest.raises(HTTPException) as exc:
        post(db, "master", B, mold="MX", values={"target": 900}, catalogVersion=0)
    assert exc.value.status_code == 409
    post(db, "master", B, mold="MX", values={"target": 900})
    assert svc.board(db, A)["rows"][0]["target"] == 900
    assert set(catalog.library(db)[0]) == set(catalog.FIELDS)
    with pytest.raises(HTTPException):
        svc.read(db, catalog.SHARED)


def test_pending_one_per_code_highlights_and_imports_only_valid_rows(db):
    station(db)
    one = order(db, registered=False, material="ABS", gross=0)
    two = order(db, 2, registered=False, material="PP")
    data = svc.read(db, A)[1]
    with pytest.raises(HTTPException, match="工模资料待补"):
        assign(db, one)
    assert svc.board(db, A)["rows"][0]["kg"] is None
    v, _ = svc.read(db, A)
    shots, totals = svc.journal(db, data)
    exported = excel.export_standard(A, v, data, shots, totals, T, [])
    tab = load_workbook(BytesIO(exported)).active
    assert tab["R2"].value is None and tab["N2"].value is None
    assert not excel.preview_standard(data, exported, A, v)["rows"]
    items = catalog.pending(db, A, data)
    assert (
        len(items) == 1
        and items[0]["affected"] == 2
        and items[0]["values"]["weight"] == 10
    )
    assert items[0]["values"]["gross"] is None and "material" not in items[0]["values"]
    raw = catalog_excel.workbook("catalog", A, items)
    wb = load_workbook(BytesIO(raw))
    ws = wb.active
    assert ws["D2"].fill.fgColor.rgb.endswith("FFEA97")
    assert ws["B2"].value == "测试件" and ws["F2"].value == 300 and ws["G2"].value == 10
    ws["D2"], ws["E2"] = "否", "无需"
    ws.append(["BAD", "缺少机安", "双色机", "是", "双臂", 400, "=1+1"])
    ws.append(["dup", "胶件", "14A", "是", "单臂", 50, 3])
    ws.append(["DUP", "胶件", "14A", "是", "单臂", 50, 3])
    raw = binary(wb)
    preview = catalog_excel.preview(db, A, data, raw, "catalog")
    assert preview["summary"] == {"新增": 1, "待修正": 3}
    assert "公式" in preview["rows"][1]["errors"]["weight"]
    assert all("重复" in row["errors"]["mold"] for row in preview["rows"][2:])
    fix = load_workbook(
        BytesIO(catalog_excel.corrections("catalog", A, preview["rows"]))
    )
    assert fix.active.max_row == 4 and fix.active["G2"].value is None
    assert fix.active["C2"].value == "双色机"
    p = {
        "version": 3,
        "kind": "import",
        "key": uuid4().hex,
        "type": "catalog",
        "digest": preview["digest"],
    }
    with pytest.raises(HTTPException, match="文件已变更"):
        svc.execute(db, A, u, {**p, "digest": "wrong"}, raw)
    svc.execute(db, A, u, p, raw)
    assert svc.execute(db, A, u, p, raw)["replayed"]
    assert [x["mold"] for x in catalog.library(db)] == ["MX"]
    data = svc.read(db, A)[1]
    assert not catalog.pending(db, A, data)
    assert [data["orders"][i]["material"] for i in (one, two)] == ["ABS", "PP"]
    assert set(en.trial(deepcopy(data), {}, T, [one, two])["skipped"]) == set()
    again = catalog_excel.preview(db, B, en.blank(), raw, "catalog")
    assert again["summary"] == {"相同": 1, "待修正": 3}
    ws["F2"] = 500
    assert catalog_excel.preview(db, B, en.blank(), binary(wb), "catalog")["rows"][0][
        "diff"
    ] == {"target": 300}


def test_smaller_machine_never_accepts_even_approved_and_batch_correction(db):
    station(db, rating="12A", allow="MX", ban="PVC", reason="试验")
    station(db, mid="2", rating="18A")
    oid = order(db)
    with pytest.raises(HTTPException, match="大模上小机"):
        assign(db, oid)
    v, data = svc.read(db, A)
    assert en.trial(deepcopy(data), {}, T, [oid])["moves"][0]["machine"] == "2"
    items = [
        {"values": catalog_excel.machine_record(m)} for m in data["machines"].values()
    ]
    wb = load_workbook(BytesIO(catalog_excel.workbook("machines", A, items)))
    wb.active["B2"] = "14A"
    raw = binary(wb)
    with pytest.raises(HTTPException, match="厂区"):
        catalog_excel.preview(db, B, data, raw, "machines")
    preview = catalog_excel.preview(db, A, data, raw, "machines")
    assert preview["summary"] == {"更新": 1, "相同": 1}
    svc.execute(
        db,
        A,
        u,
        {
            "version": v,
            "kind": "import",
            "key": uuid4().hex,
            "type": "machines",
            "digest": preview["digest"],
        },
        raw,
    )
    assert svc.read(db, A)[1]["machines"]["1"]["ban"] == "PVC"
    assign(db, oid)
    post(db, "publish", ids=[oid])
    post(db, "machine", values={"id": "1", "rating": "12A"})
    assert svc.board(db, A, True)["held"] == ["1"]
    with pytest.raises(HTTPException):
        post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException):
        post(db, "machine", values={"id": "1", "rating": "双色机"})


@pytest.mark.parametrize("published", [False, True])
def test_unmounted_tool_can_be_transferred_after_all_finished_rows_are_closed(
    db, published
):
    station(db)
    station(db, B)
    first, second = order(db), order(db, 2)
    peer = order(db, plant=B)
    assign(db, first)
    assign(db, second)
    if published:
        post(db, "publish", ids=[first, second])
    report(db, first, 301)
    report(db, second, 300)
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, peer, B)
    with pytest.raises(HTTPException, match="全部占用"):
        post(db, "archive", ids=[first], tool="MX")
    post(db, "archive", ids=[first, second], tool="MX")
    assign(db, peer, B)
    assert svc.board(db, B)["rows"][0]["slot"]["level"] == "可接"
    assert svc.board(db, A)["mounted"] == {}
    assert svc.board(db, A, True)["rows"] == []
    post(db, "restore", ids=[first])
    report(db, first, -11)
    restored = next(r for r in svc.board(db, A)["rows"] if r["id"] == first)
    assert restored["machine"] == "1" and restored["left"] == 10
    assert restored["detached"] and not restored["slot"]
    assert excel.export_fields(restored, restored["done"])["status"] == "待重排"
    assert not svc.board(db, A, True)["rows"]
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, first)
    assert svc.board(db, B)["rows"][0]["slot"]["level"] == "可接"


def test_transfer_after_reduced_demand_closes_only_the_old_floor_entry(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    post(db, "publish", ids=[oid])
    post(db, "order", id=oid, values={"qty": 200})
    report(db, oid, 200)
    before = svc.board(db, A)
    assert svc.board(db, A, True)["rows"][0]["left"] == 100
    post(db, "archive", ids=[oid], tool="MX")
    after = svc.board(db, A)
    assert (
        after["published"] == before["published"] and after["shots"] == before["shots"]
    )
    assert after["rows"][0]["detached"] and not svc.board(db, A, True)["rows"]
    post(db, "restore", ids=[oid])
    report(db, oid, -10)
    assert not svc.board(db, A)["rows"][0]["slot"]
    assign(db, oid)
    assert svc.board(db, A)["rows"][0]["slot"]["level"] == "可接"


def test_physical_tool_reserved_and_independent_duplicate_registered(db):
    station(db)
    station(db, B)
    a = order(db)
    b = order(db, plant=B)
    assign(db, a)
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, b, B)
    post(db, "tool", B, mold="MX", tool="MX-02")
    post(db, "order", B, id=b, values={"tool": "MX-02"})
    assign(db, b, B)
    assert svc.board(db, B)["rows"][0]["slot"]["level"] == "可接"


def test_tail_is_stable_tardy_insertion_is_opt_in_and_protects_locks(db):
    station(db)
    first = order(db, qty=1200, due="2026-01-08")
    urgent = order(db, 2, mold="NEW", due="2026-01-05")
    assign(db, first)
    data = svc.read(db, A)[1]
    trial = en.trial(deepcopy(data), {}, T, [urgent])
    assert trial["moves"] == [{"ids": [urgent], "machine": "1", "before": ""}]
    assert [x["id"] for x in trial["diff"]] == [urgent]
    assert trial["diff"][0]["new"]["late"] > 0
    alternative = trial["alternatives"][0]
    assert alternative["before"] == first and not alternative["slot"]["late"]
    assert any(
        x["id"] == first and x["new"]["end"] > x["old"]["end"]
        for x in alternative["diff"]
    )
    assert not svc.read(db, A)[1]["orders"][urgent]["machine"]
    manual = {"ids": [urgent], "machine": "1", "before": first}
    result = en.trial(deepcopy(data), {}, T, [urgent], moves=[manual])
    assert result["moves"] == [manual] and len(result["diff"]) == 2
    post(db, "lock", ids=[first])
    data = svc.read(db, A)[1]
    assert not en.trial(deepcopy(data), {}, T, [urgent])["alternatives"]
    with pytest.raises(HTTPException):
        post(db, "move", moves=[manual])


def test_fast_machine_gets_long_order_preference_without_invented_throughput(db):
    for mid, kind in (("1", "普通"), ("2", "高速机"), ("3", "普通"), ("4", "普通")):
        station(db, mid=mid, kind=kind)
    oid = order(db, qty=1600)
    data = svc.read(db, A)[1]
    out = en.trial(deepcopy(data), {}, T, [oid])
    candidates = out["recommendations"][oid]
    assert len(candidates) == 3 and candidates[0]["machine"] == "2"
    assert len({c["slot"]["end"] for c in candidates}) == 1


def test_total_mode_corrects_shift_and_preserves_explicit_zero(db):
    station(db)
    oid = order(db, qty=1000)
    assign(db, oid)

    def shift(qty, which="白班"):
        return {**entry(oid, qty), "mode": "total", "note": "", "shift": which}

    post(db, "progress", entries=[shift(600), shift(0, "夜班")])
    p = {"version": 4, "entries": [shift(550)]}
    assert svc.preview_progress(db, A, p)[oid]["left"] == 450
    assert svc.board(db, A)["rows"][0]["done"] == 600
    post(db, "progress", entries=p["entries"])
    logs = svc.board(db, A)["shots"]
    assert [s["qty"] for s in logs] == [600, 0, -50]
    assert logs[1]["shift"] == "夜班" and "600 → 550" in logs[2]["note"]
    with pytest.raises(HTTPException):
        post(db, "progress", entries=[shift(-1)])
    post(db, "progress", entries=[shift(0)])
    assert svc.board(db, A)["rows"][0]["done"] == 0
    assert svc.board(db, A)["rows"][0]["status"] == "已排"


@pytest.mark.parametrize("factory", en.PLANTS)
def test_output_starts_the_head_without_a_scan_or_release(db, factory):
    station(db, factory, mid="旧07")
    post(db, "calendar", factory, daysOff=[], anchor=T.isoformat())
    oid = order(
        db,
        plant=factory,
        mold="MX-2406",
        name="外壳",
        color="红色",
        qty=16000,
        target=4600,
    )
    assign(db, oid, factory, "旧07")
    before = svc.board(db, factory)
    assert before["rows"][0]["slot"]["setup"] == 122.4
    with pytest.raises(HTTPException, match="自动判断"):
        post(db, "status", factory, ids=[oid], status="生产中")
    entries = [{**entry(oid, 1900), "mode": "total"}]
    preview = svc.preview_progress(
        db, factory, {"version": before["version"], "entries": entries}
    )
    assert svc.board(db, factory)["rows"] == before["rows"]
    post(db, "progress", factory, entries=entries)
    current = svc.board(db, factory)
    row = current["rows"][0]
    assert (row["done"], row["left"], row["status"]) == (1900, 14100, "生产中")
    assert row["slot"] == preview[oid]["slot"]
    assert row["slot"]["change"] == "生产中" and row["slot"]["setup"] == 0
    assert row["slot"]["end"] == "2026-01-04T09:34:00"
    assert (
        not current["releases"]
        and not current["mounted"]
        and not current["handoverLog"]
    )
    assert current["version"] == before["version"] + 1
    assert "_localOutput" not in db.get(Draft, factory).data
    with pytest.raises(HTTPException, match="恢复排期"):
        post(db, "status", factory, ids=[oid], status="恢复")
    post(db, "publish", factory, ids=[oid])
    post(db, "publish", factory, ids=[oid])
    published = svc.board(db, factory, True)
    assert published["rows"][0]["setup"] == 0
    assert svc.board(db, factory)["rows"][0]["status"] == "生产中"
    report(db, oid, -1900, factory)
    row = svc.board(db, factory)["rows"][0]
    assert row["status"] == "已排" and row["slot"]["setup"] == 122.4
    floor = svc.board(db, factory, True)
    assert floor["version"] == published["version"]
    assert floor["rows"][0]["setup"] == 0 and floor["rows"][0]["done"] == 0


def test_legacy_draft_recomputed_on_read_without_rewriting_history(db):
    station(db)
    first, second = order(db), order(db, 2, mold="SECOND")
    assign(db, first)
    assign(db, second)
    report(db, first, 100)
    draft = db.get(Draft, A)
    old = deepcopy(draft.data)
    old["orders"][first]["status"] = "已排"
    old["orders"][second]["status"] = "生产中"
    draft.data = old
    db.commit()
    revision = draft.version
    board = svc.board(db, A)
    assert [r["status"] for r in board["rows"]] == ["生产中", "已排"]
    assert not board["rows"][0]["slot"]["setup"]
    with pytest.raises(HTTPException, match="生产中任务不能移动"):
        assign(db, first)
    assert db.get(Draft, A).data == old
    assert db.get(Draft, A).version == revision
    assert len(svc.board(db, A)["shots"]) == 1


def test_production_follows_the_queue_not_entry_order_or_batch_intermediates(db):
    station(db)
    first, second, third = [order(db, i, mold="M" + str(i)) for i in range(3)]
    for line in (first, second, third):
        assign(db, line)
    report(db, second, 25)
    assert [r["status"] for r in svc.board(db, A)["rows"]] == ["已排"] * 3
    post(db, "progress", entries=[entry(third, 10), entry(first, 50)])
    current = svc.board(db, A)
    assert [r["status"] for r in current["rows"]] == ["生产中", "已排", "已排"]
    with pytest.raises(HTTPException, match="在制"):
        post(db, "move", moves=[{"ids": [third], "machine": "1", "before": first}])
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    with pytest.raises(HTTPException, match="在制"):
        en.trial(data, totals, T, [third], "1", first)
    entries = [entry(first, 250), entry(second, 10), entry(second, -10)]
    preview = svc.preview_progress(
        db, A, {"version": current["version"], "entries": entries}
    )
    assert preview[first]["slot"] is None
    assert preview[second]["slot"]["change"] == "生产中"
    post(db, "progress", entries=entries)
    rows = svc.board(db, A)["rows"]
    assert [r["status"] for r in rows] == ["已完工", "生产中", "已排"]
    assert [r["left"] for r in rows] == [0, 275, 290]
    report(db, second, 280)
    rows = svc.board(db, A)["rows"]
    assert rows[1]["left"] == -5 and rows[1]["slot"] is None
    assert rows[2]["status"] == "生产中"


@pytest.mark.parametrize("reason", ["暂停", "待料", "改模", "待通知"])
def test_holds_override_late_entries_and_reactivation_needs_fresh_output(
    db, monkeypatch, reason
):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    station(db)
    oid = order(db)
    assign(db, oid)
    report(db, oid, 30)
    post(db, "status", ids=[oid], status=reason)
    report(db, oid, 5)
    held = svc.board(db, A)["rows"][0]
    assert held["status"] == reason and held["done"] == 35 and not held["slot"]
    post(db, "status", ids=[oid], status="恢复")
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    # The previous night ended at 08:00. Late paperwork counts, but cannot restart the job.
    late = {**entry(oid, 50), "day": "2025-12-31", "shift": "夜班"}
    post(db, "progress", entries=[late])
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    report(db, oid, 5)
    assert svc.board(db, A)["rows"][0]["status"] == "生产中"
    report(db, oid, -5)
    row = svc.board(db, A)["rows"][0]
    assert row["done"] == 85 and row["status"] == "已排"


def test_resume_cannot_displace_a_task_already_running_on_the_machine(db):
    station(db)
    first, second, third = [order(db, i, mold="M" + str(i)) for i in range(3)]
    for line in (first, second, third):
        assign(db, line)
    report(db, first, 10)
    post(db, "status", ids=[first], status="待料")
    report(db, second, 40)
    before = next(r for r in svc.board(db, A)["rows"] if r["id"] == second)
    post(db, "status", ids=[first], status="恢复")
    rows = svc.board(db, A)["rows"]
    assert [r["id"] for r in rows] == [second, first, third]
    assert rows[0]["status"] == "生产中" and rows[0]["slot"] == before["slot"]
    assert rows[1]["status"] == "已排" and rows[1]["done"] == 10


@pytest.mark.parametrize("method", ["correction", "qty", "excel", "resume"])
def test_returning_work_stays_behind_running_and_locked_tasks(db, method, monkeypatch):
    # Compare the same planning minute even when the workbook spans a clock tick.
    clock = iter(T + timedelta(seconds=i) for i in range(60))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    monkeypatch.setattr(svc, "current", lambda: T + timedelta(minutes=1))
    station(db)
    station(db, mid="2")
    post(db, "calendar", daysOff=[], anchor=T.isoformat())
    old, live, fixed = [order(db, i, mold="M" + str(i)) for i in range(3)]
    for oid in (old, live, fixed):
        assign(db, oid)
    if method == "resume":
        post(db, "status", ids=[old], status="待料")
    else:
        report(db, old, 300)
    post(db, "publish", ids=[live, fixed])
    if method == "correction":
        svc.execute(db, A, u, step(db, "up"))
    report(db, live, 10)
    post(db, "lock", ids=[fixed])
    before = svc.board(db, A)
    version = before["version"]
    prior = {r["id"]: r["slot"] for r in before["rows"]}
    if method == "correction":
        entries = [entry(old, -1)]
        preview = svc.preview_progress(db, A, {"version": version, "entries": entries})
        assert set(preview) == {old}
        assert preview[old]["slot"]["prepare"] == prior[fixed]["end"]
        assert svc.board(db, A)["rows"] == before["rows"]
        post(db, "progress", entries=entries)
    elif method == "qty":
        post(db, "order", id=old, values={"qty": 301})
    elif method == "excel":
        actual, shots, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
        book = load_workbook(
            BytesIO(excel.export_standard(A, version, actual, shots, totals, T, []))
        )
        book.active["K2"] = 301
        svc.execute(
            db,
            A,
            u,
            {
                "kind": "import",
                "type": "standard",
                "version": version,
                "catalogVersion": before["catalogVersion"],
                "key": uuid4().hex,
            },
            binary(book),
        )
    else:
        post(db, "status", ids=[old], status="恢复")
    current = svc.board(db, A)
    assert current["published"] == before["published"]
    active, protected, waiting = current["rows"]
    assert [active["id"], protected["id"], waiting["id"]] == [live, fixed, old]
    assert active["status"] == "生产中" and active["slot"] == prior[live]
    assert protected["locked"] and protected["slot"] == prior[fixed]
    assert waiting["status"] == "已排"
    assert waiting["slot"]["prepare"] == protected["slot"]["end"]
    with pytest.raises(HTTPException, match="生产中任务不能移动"):
        assign(db, live, mid="2")
    report(db, live, 290)
    report(db, fixed, 300)
    assert svc.board(db, A)["rows"][-1]["status"] == "已排"


def test_first_late_slip_cannot_start_a_different_machine(db, monkeypatch):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    station(db)
    station(db, mid="2")
    oid = order(db)
    assign(db, oid)
    post(db, "publish", ids=[oid])
    assign(db, oid, mid="2")
    late = {**entry(oid, 50), "day": "2025-12-31", "shift": "夜班"}
    post(db, "progress", entries=[late])
    row = svc.board(db, A)["rows"][0]
    assert row["done"] == 50 and row["status"] == "已排" and row["slot"]["setup"] > 0
    assert svc.board(db, A, True)["rows"][0]["machine"] == "1"
    report(db, oid, 20)
    assert svc.board(db, A)["rows"][0]["status"] == "生产中"


def test_legacy_station_mismatch_survives_republishing(db):
    station(db)
    station(db, mid="2")
    first, second = order(db), order(db, 2, mold="B")
    assign(db, first)
    assign(db, second)
    post(db, "publish", ids=[first, second])
    report(db, second, 10)
    assign(db, second, mid="2")
    d = db.get(Draft, A)
    old = deepcopy(d.data)
    old.pop("runAfter")
    assert list(old["runStations"].values()) == [["1", "B"]]
    d.data = old
    db.commit()

    def check():
        row = next(r for r in svc.board(db, A)["rows"] if r["id"] == second)
        assert row["status"] == "已排" and row["slot"]["setup"] == 86.4

    check()
    post(db, "publish", ids=[first, second])
    assert "runStations" not in db.get(Draft, A).data
    check()


@pytest.mark.parametrize(
    "event", ["move", "republish", "resume", "restore", "requeue", "reorder"]
)
def test_legacy_draft_replays_only_real_interruptions(db, monkeypatch, event):
    clock = iter(T + timedelta(seconds=i) for i in range(200))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    station(db)
    station(db, mid="2")
    if event in {"move", "republish", "reorder"}:
        other = order(db, 2, mold="OTHER")
        assign(db, other)
    oid = order(db)
    assign(db, oid)
    if event == "republish":
        post(db, "publish", ids=[other, oid])
    report(db, oid, 300 if event == "restore" else 20)
    if event in {"move", "republish"}:
        assign(db, oid, mid="2")
        if event == "republish":
            post(db, "publish", ids=[other, oid])
    elif event == "resume":
        stop_and_requeue(db, oid)
    elif event == "restore":
        post(db, "archive", ids=[oid])
        post(db, "restore", ids=[oid])
        report(db, oid, -5)
    elif event == "requeue":
        post(db, "publish", ids=[oid])
        svc.execute(db, A, u, step(db, "up"))
        svc.execute(db, A, u, step(db, "down"))
        report(db, oid, 5)
        assign(db, oid)
        post(db, "publish", ids=[oid])
    else:
        post(db, "move", moves=[{"ids": [oid], "machine": "1", "before": other}])

    # Earlier drafts kept the same operation journal, but neither cutoff map.
    draft = db.get(Draft, A)
    old = deepcopy(draft.data)
    old.pop("toolRunAfter")
    old.pop("runAfter")
    old["orders"][oid]["status"] = "已排"
    assert not old.get("runStations")
    draft.data = old
    db.commit()

    def current():
        return next(r for r in svc.board(db, A)["rows"] if r["id"] == oid)

    row = current()
    assert db.get(Draft, A).data == old
    if event == "reorder":
        assert row["status"] == "生产中" and row["slot"]["setup"] == 0
        return
    assert row["status"] == "已排" and row["slot"]["setup"] > 0
    assert row["done"] == {"restore": 295, "requeue": 25}.get(event, 20)
    report(db, oid, 2)
    assert current()["status"] == "生产中"
    report(db, oid, -2)
    assert current()["status"] == "已排"


def test_recommendation_prices_the_new_head_like_trial_and_save(db):
    station(db)
    station(db, mid="2")
    post(db, "calendar", daysOff=[], anchor=T.isoformat())
    first, second = order(db), order(db, 2)
    assign(db, first)
    assign(db, second)
    report(db, second, 10)
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    rec = planning.recommend(data, totals, T, [], first)
    suggested = next(x["slot"] for x in rec["top"] if x["machine"] == "2")
    assert data["orders"][second]["status"] == "已排"
    trial = en.trial(data, totals, T, [first], "2")
    estimates = {x["id"]: x["new"] for x in trial["diff"]}
    assert estimates[second]["change"] == "生产中"
    post(db, "move", moves=trial["moves"])
    rows = {r["id"]: r for r in svc.board(db, A)["rows"]}
    assert rows[second]["status"] == "生产中"
    assert estimates[first] == suggested == rows[first]["slot"]
    assert rows[second]["slot"] == estimates[second]


def test_unloaded_or_moved_output_never_proves_a_new_run(db, monkeypatch):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    station(db)
    station(db, mid="2")
    oid = order(db)
    assign(db, oid)
    post(db, "publish", ids=[oid])
    svc.execute(db, A, u, step(db, "up"))
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    report(db, oid, 10)
    assert svc.board(db, A)["rows"][0]["status"] == "生产中"
    svc.execute(db, A, u, step(db, "down"))
    report(db, oid, 5)
    off = svc.board(db, A)["rows"][0]
    assert off["status"] == "已排" and off["detached"] and not off["slot"]
    assign(db, oid, mid="2")
    post(db, "publish", ids=[oid])
    before = svc.board(db, A)
    assert before["rows"][0]["status"] == "已排"
    late = {**entry(oid, 20), "day": "2025-12-31", "shift": "夜班"}
    post(db, "progress", entries=[late])
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    report(db, oid, 8)
    row = svc.board(db, A)["rows"][0]
    assert row["status"] == "生产中" and row["done"] == 43
    assert "2" not in svc.board(db, A)["mounted"]
    post(db, "publish", ids=[oid])
    report(db, oid, -8)
    assert svc.board(db, A)["rows"][0]["status"] == "已排"
    assert len(svc.board(db, A)["handoverLog"]) == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_clearing_an_initial_installation_ends_the_existing_run(
    db, monkeypatch, legacy
):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    oid = order(db)
    station(db, tool="MX")
    assign(db, oid)
    report(db, oid, 50)
    station(db, reason="核对初始资料")
    assert svc.board(db, A)["rows"][0]["status"] == "生产中"
    station(db, tool="")
    if legacy:
        draft = db.get(Draft, A)
        draft.data = {k: v for k, v in draft.data.items() if k != "toolRunAfter"}
        db.commit()
    row = svc.board(db, A)["rows"][0]
    assert row["status"] == "已排" and row["slot"]["setup"] == 86.4
    assert row["done"] == 50
    report(db, oid, 10)
    assert svc.board(db, A)["rows"][0]["status"] == "生产中"


@pytest.mark.parametrize("legacy", [False, True])
def test_unloading_ends_old_runs_of_this_physical_tool_on_other_machines(
    db, monkeypatch, legacy
):
    clock = iter(T + timedelta(seconds=i) for i in range(100))
    monkeypatch.setattr(svc, "business_now", lambda: next(clock))
    for mid in ("1", "2", "3"):
        station(db, mid=mid)
    first, second = order(db), order(db, 2)
    post(db, "tool", mold="MX", tool="MX-COPY")
    copy = order(db, 3, tool="MX-COPY")
    for mid, oid in enumerate([first, second, copy], 1):
        assign(db, oid, mid=str(mid))
    report(db, second, 10)
    report(db, first, 20)
    report(db, copy, 30)
    post(db, "publish", ids=[first, second, copy])
    svc.execute(db, A, u, step(db, "up"))
    before = {r["id"]: r for r in svc.board(db, A)["rows"]}
    svc.execute(db, A, u, step(db, "down"))
    if legacy:
        draft = db.get(Draft, A)
        draft.data = {k: v for k, v in draft.data.items() if k != "toolRunAfter"}
        db.commit()
    rows = {r["id"]: r for r in svc.board(db, A)["rows"]}
    assert rows[first]["detached"]
    assert rows[copy]["status"] == "生产中"
    row = rows[second]
    assert row["machine"] == "2" and row["rank"] == before[second]["rank"]
    assert not row.get("detached") and row["done"] == 10
    assert row["status"] == "已排" and row["slot"]["setup"] == 86.4
    if legacy:
        assert "toolRunAfter" not in db.get(Draft, A).data
    report(db, second, 5)
    row = next(r for r in svc.board(db, A)["rows"] if r["id"] == second)
    assert row["status"] == "生产中" and row["slot"]["setup"] == 0


def test_same_tool_is_not_running_on_two_machines_and_stopped_machine_is_excluded(db):
    station(db)
    station(db, mid="2")
    first, second = order(db), order(db, 2)
    assign(db, first)
    assign(db, second, mid="2")
    post(db, "progress", entries=[{**entry(second, 10), "shift": "夜班"}])
    report(db, first, 10)
    rows = {r["id"]: r for r in svc.board(db, A)["rows"]}
    assert rows[second]["status"] == "生产中"
    assert rows[first]["status"] == "已排"
    assert rows[first]["slot"]["prepare"] >= rows[second]["slot"]["end"]
    station(db, mid="2", stopped=True, reason="检修")
    stopped = next(r for r in svc.board(db, A)["rows"] if r["id"] == second)
    assert stopped["status"] != "生产中" and stopped["slot"]["blocked"]


def test_confirmed_status_matches_standard_and_custom_exports(db):
    station(db)
    oid = order(db)
    assign(db, oid)
    for delta, status in (
        (20, "生产中"),
        (280, "已完工"),
        (1, "已完工"),
        (-301, "已排"),
    ):
        report(db, oid, delta)
        v, raw = svc.read(db, A)
        data, shots, totals, _ = svc.planning_state(db, A, raw)
        standard = excel.export_standard(A, v, data, shots, totals, T, [])
        book = load_workbook(BytesIO(standard))
        assert book.active.cell(2, excel.MAIN.index("status") + 1).value == status
        assert not excel.preview_standard(data, standard, A, v)["rows"]
        custom = excel.customized(
            data, totals, {}, T, [oid], ["status", "setup"], "试跑"
        )
        sheet = load_workbook(BytesIO(custom)).active
        assert sheet["A2"].value == status
        assert sheet["B2"].value == {"生产中": 0, "已排": 86.4}.get(status)


@pytest.mark.parametrize(
    ("mold", "color", "powder", "setup", "change"),
    [
        ("MX", "红", "01", 0, "续啤"),
        ("MX", "黄", "01", 36, "转色"),
        ("MX", "红", "02", 36, "转色"),
        ("NEW", "红", "01", 64.8, "转模"),
        ("NEW", "黄", "02", 100.8, "转模转色"),
    ],
)
def test_finish_advances_one_machine_without_fake_handover(
    db, monkeypatch, mold, color, powder, setup, change
):
    now = T + timedelta(hours=2, minutes=34, seconds=29)
    monkeypatch.setattr(svc, "business_now", lambda: now)
    monkeypatch.setattr(svc, "current", lambda: now)
    station(db)
    station(db, mid="2")
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    first = order(db, rating="10A", qty=16000, target=4600, color="红", powder="01")
    second = order(db, 2, mold=mold, rating="10A", color=color, powder=powder)
    other = order(db, 3, mold="ELSE")
    assign(db, first)
    assign(db, second)
    assign(db, other, mid="2")
    post(db, "publish", ids=[first, second, other])
    report(db, first, 1900)
    before = svc.board(db, A)
    before_by_id = {r["id"]: r for r in before["rows"]}
    assert before_by_id[first]["status"] == "生产中"
    assert before_by_id[second]["slot"]["setup"] == setup
    raw = deepcopy(db.get(Draft, A).data)
    entries = [entry(first, 14100)]
    preview = svc.preview_progress(
        db, A, {"version": before["version"], "entries": entries}
    )
    assert preview[first]["status"] == "已完工" and not preview[first]["slot"]
    assert db.get(Draft, A).data == raw and svc.board(db, A) == before
    post(db, "progress", entries=entries)
    after = svc.board(db, A)
    rows = {r["id"]: r for r in after["rows"]}
    actual = rows[second]["slot"]
    assert rows[first]["status"] == "已完工" and rows[first]["left"] == 0
    assert rows[second]["status"] == "已排" and actual == preview[second]["slot"]
    assert (actual["change"], actual["setup"]) == (change, setup)
    assert (
        actual["prepare"]
        == "2026-01-01T10:34:00"
        < before_by_id[second]["slot"]["prepare"]
    )
    assert rows[other]["slot"] == before_by_id[other]["slot"]
    assert (
        after["published"] == before["published"]
        and after["releases"] == before["releases"]
    )
    assert after["mounted"] == {} and not after["handoverLog"]
    assert not any(k.startswith("_") for k in db.get(Draft, A).data)
    assert svc.board(db, A, True)["steps"]["1"]["nextId"] == second
    report(db, first, 200)
    row = next(r for r in svc.board(db, A)["rows"] if r["id"] == first)
    assert (row["status"], row["done"], row["left"], row["kg"], row["value"]) == (
        "已完工",
        16200,
        -200,
        0,
        0,
    )
    post(db, "order", id=first, values={"note": "已核对"})
    with pytest.raises(HTTPException, match="需求不能低于"):
        post(db, "order", id=first, values={"qty": 15000})
    with pytest.raises(HTTPException, match="已完工"):
        assign(db, first, mid="2")
    report(db, second, 1)
    active = next(r for r in svc.board(db, A)["rows"] if r["id"] == second)
    assert active["status"] == "生产中" and not active["slot"]["blocked"]


def test_finished_run_respects_future_anchor_machine_availability_and_rest_days(
    db, monkeypatch
):
    monkeypatch.setattr(svc, "business_now", lambda: T)
    monkeypatch.setattr(svc, "current", lambda: T)
    station(db, available="2026-01-02T12:00:00")
    a, b = order(db), order(db, 2)
    assign(db, a)
    assign(db, b)
    report(db, a, 300)

    def prepare():
        return next(r for r in svc.board(db, A)["rows"] if r["id"] == b)["slot"][
            "prepare"
        ]

    assert prepare() == "2026-01-02T12:00:00"
    post(db, "calendar", anchor="2026-01-04T10:00:00", daysOff=[])
    assert prepare() == "2026-01-04T10:00:00"
    post(db, "calendar", anchor="2026-01-04T10:00:00", daysOff=["2026-01-04"])
    assert prepare() == "2026-01-05T08:00:00"


@pytest.mark.parametrize("same_batch", [True, False])
def test_correction_does_not_preempt_next_actual_task_on_published_floor(
    db, same_batch
):
    station(db)
    first, second = order(db), order(db, 2, mold="NEW")
    assign(db, first)
    assign(db, second)
    post(db, "publish", ids=[first, second])
    report(db, first, 300)
    before = svc.board(db, A)
    if not same_batch:
        report(db, second, 5)
    changes = [entry(first, -3)] + ([entry(second, 5)] if same_batch else [])
    post(db, "progress", entries=changes)
    b = svc.board(db, A)
    assert [(r["id"], r["status"]) for r in b["rows"]] == [
        (second, "生产中"),
        (first, "已排"),
    ]
    assert b["rows"][1]["left"] == 3 and b["releaseHolds"] == [first]
    assert b["published"] == before["published"] and b["releases"] == before["releases"]
    floor = svc.board(db, A, True)
    assert floor["steps"]["1"]["nextId"] == second
    assert [r["id"] for r in floor["rows"]] == [second]
    post(db, "publish", ids=[second, first])
    assert not svc.board(db, A)["releaseHolds"]
    assert [r["id"] for r in svc.board(db, A, True)["rows"]] == [second, first]


@pytest.mark.parametrize("case", ["同模", "异模", "同批", "未开工", "异机"])
def test_corrected_release_respects_only_real_unpublished_output_on_this_machine(
    db, case
):
    station(db)
    station(db, mid="2")
    first = order(db)
    assign(db, first)
    post(db, "publish", ids=[first])
    second = order(db, 2, mold="MX" if case == "同模" else "NEXT")
    assign(db, second, mid="2" if case == "异机" else "1")
    report(db, first, 300)
    if case not in {"同批", "未开工"}:
        report(db, second, 10)
    before = svc.board(db, A)
    entries = [entry(first, -10)]
    if case == "同批":
        entries.append(entry(second, 10))
    post(db, "progress", entries=entries)
    after = svc.board(db, A)
    floor = svc.board(db, A, True)
    assert (
        after["published"] == before["published"]
        and floor["version"] == before["releases"]
    )
    assert after["handoverLog"] == before["handoverLog"] and not after["mounted"]
    if case in {"未开工", "异机"}:
        assert not after["releaseHolds"]
        assert [r["id"] for r in floor["rows"]] == [first]
    else:
        assert after["releaseHolds"] == [first]
        assert not floor["rows"]
        assert [(r["id"], r["status"]) for r in after["rows"]] == [
            (second, "生产中"),
            (first, "已排"),
        ]


@pytest.mark.parametrize("way", ["待料", "需求变更", "调序"])
def test_reopened_floor_prefix_is_checked_separately_from_the_draft(db, way):
    station(db)
    first, second = order(db), order(db, 2, mold="NEXT")
    assign(db, first)
    assign(db, second)
    post(db, "publish", ids=[first, second])
    if way == "待料":
        post(db, "status", ids=[first], status="待料")
    if way == "调序":
        post(db, "move", moves=[{"ids": [second], "machine": "1", "before": first}])
    report(db, first, 320)
    report(db, second, 10)
    if way == "需求变更":
        post(db, "order", id=first, values={"qty": 330})
    before = svc.board(db, A, True)
    assert before["steps"]["1"]["nextId"] == second
    report(db, first, -30)
    after = svc.board(db, A, True)
    assert (
        after["version"] == before["version"]
        and after["steps"]["1"]["nextId"] == second
    )
    assert [r["id"] for r in after["rows"]] == [second]
    if way == "待料":
        post(db, "status", ids=[first], status="恢复")
    active, waiting = svc.board(db, A)["rows"]
    assert active["status"] == "生产中" and active["id"] == second
    assert waiting["id"] == first and waiting["left"] == (
        40 if way == "需求变更" else 10
    )
    assert first in svc.board(db, A)["releaseHolds"]
    assert svc.board(db, A, True)["steps"]["1"]["nextId"] == second


def test_transferring_reported_line_does_not_revive_older_mold_or_change_lock(db):
    station(db)
    station(db, mid="2")
    x, y, z = order(db), order(db, 2), order(db, 3, mold="Z")
    for oid in (x, y, z):
        assign(db, oid)
    report(db, x, 300)
    report(db, z, 10)
    post(db, "lock", ids=[y])
    prior = svc.board(db, A)
    fixed = next(r for r in prior["rows"] if r["id"] == y)["slot"]
    assert fixed["setup"] == 86.4
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    plan = en.trial(data, totals, svc.base_time(data), [z], "2")
    assert [d["id"] for d in plan["diff"]] == [z]
    post(db, "move", moves=plan["moves"])
    after = svc.board(db, A)
    assert next(r for r in after["rows"] if r["id"] == y)["slot"] == fixed
    assert (
        next(r for r in after["rows"] if r["id"] == z)["slot"] == plan["diff"][0]["new"]
    )
    # A slip for a shift that ended before the transfer cannot reinstall X.
    report(db, x, 5)
    assert (
        next(r for r in svc.board(db, A)["rows"] if r["id"] == y)["slot"]["setup"]
        == 86.4
    )


def test_finished_run_keeps_reported_color_after_an_edit_and_republish(db):
    station(db)
    first, second = (
        order(db, color="红", powder="02"),
        order(db, 2, color="红", powder="02"),
    )
    assign(db, first)
    assign(db, second)
    post(db, "publish", ids=[first, second])
    report(db, first, 300)
    post(db, "order", id=first, values={"color": "蓝", "powder": "01"})
    before = svc.board(db, A)
    assert before["rows"][1]["slot"]["setup"] == 0
    post(db, "publish", ids=[second], replaceRelease=before["releases"])
    after = svc.board(db, A)
    assert after["rows"][1]["slot"]["setup"] == after["published"][0]["setup"] == 0
    assert not after["mounted"]
    # A later quantity correction still belongs to the same red production run.
    report(db, first, 5)
    assert svc.board(db, A)["rows"][1]["slot"]["setup"] == 0
    # With the entire run reversed, a new positive run uses the edited color.
    report(db, first, -305)
    report(db, first, 300)
    assert svc.board(db, A)["rows"][1]["slot"]["setup"] == 36


@pytest.mark.parametrize("next_done", [0, 10])
def test_held_report_advances_time_without_assuming_physical_continuity(
    db, monkeypatch, next_done
):
    now = T + timedelta(minutes=135)
    monkeypatch.setattr(svc, "business_now", lambda: now)
    monkeypatch.setattr(svc, "current", lambda: now)
    station(db)
    post(db, "calendar", daysOff=[], anchor=T.isoformat())
    first, second = order(db), order(db, 2)
    assign(db, first)
    assign(db, second)
    report(db, first, 20)
    post(db, "status", ids=[first], status="待料")
    if next_done:
        report(db, second, next_done)
    report(db, first, 280)
    finished, successor = svc.board(db, A)["rows"]
    assert finished["status"] == "已完工"
    assert successor["slot"]["prepare"] == now.isoformat()
    assert successor["slot"]["setup"] == (0 if next_done else 86.4)
    assert not successor["slot"]["blocked"]


@pytest.mark.parametrize("reason", ["不良", "少件"])
def test_supplement_is_new_net_demand_only_once_and_retains_production_requirements(
    db, reason
):
    station(db)
    original = order(
        db,
        qty=16000,
        pieces=32000,
        sets=8000,
        price=0.38,
        sku="RR",
        color="红",
        powder="31",
        needsCore=True,
        note="禁加水口料",
    )
    assign(db, original)
    post(db, "publish", ids=[original])
    report(db, original, 16200)
    before = svc.board(db, A)
    source = before["rows"][0]
    req = {
        "version": before["version"],
        "catalogVersion": before["catalogVersion"],
        "kind": "supplement",
        "key": uuid4().hex,
        "id": original,
        "reason": reason,
        "qty": 30,
        "due": "2026-02-20",
    }
    created = svc.execute(db, A, u, req)
    assert len(created["ids"]) == 1
    extra = created["ids"][0]
    assert extra != original
    assert svc.execute(db, A, u, req) == {**created, "replayed": True}
    with pytest.raises(HTTPException) as stale:
        svc.execute(db, A, u, {**req, "key": uuid4().hex})
    assert stale.value.status_code == 409
    now = svc.board(db, A)
    assert now["rows"][0] == source and now["shots"] == before["shots"]
    assert now["published"] == before["published"] and len(now["rows"]) == 2
    line = now["rows"][1]
    assert (
        line["id"] == extra
        and line["supplementOf"] == original
        and line["supplementReason"] == reason
    )
    assert (line["status"], line["qty"], line["left"], line["done"], line["due"]) == (
        "待排",
        30,
        30,
        0,
        "2026-02-20",
    )
    assert not any(
        line.get(k)
        for k in (
            "machine",
            "loan",
            "shipment",
            "price",
            "sets",
            "pieces",
            "opening",
            "slot",
            "value",
        )
    )
    assert "禁加水口料" in line["note"]
    assert all(
        line[k] == source[k]
        for k in (
            "bill",
            "owner",
            "mold",
            "tool",
            "sku",
            "color",
            "powder",
            "material",
            "needsCore",
            "target",
            "weight",
        )
    )
    with pytest.raises(HTTPException, match="身份"):
        post(db, "order", id=extra, values={"bill": "DIFFERENT"})
    actual, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    proposal = en.trial(actual, totals, svc.base_time(actual), [extra])
    assert not proposal["skipped"] and proposal["moves"][0]["ids"] == [extra]
    assert proposal["diff"][0]["new"]["setup"] == 0
    post(db, "move", moves=proposal["moves"])
    report(db, extra, 30)
    done = svc.board(db, A)
    assert [(r["done"], r["status"]) for r in done["rows"]] == [
        (16200, "已完工"),
        (30, "已完工"),
    ]
    assert (
        done["published"] == before["published"]
        and svc.board(db, A, True)["rows"][0]["done"] == 16200
    )
    with pytest.raises(HTTPException, match="原单"):
        post(db, "supplement", id=extra, qty=1, reason=reason)


def test_supplement_validates_origin_arguments_and_draft(db):
    station(db)
    a = order(db)
    assign(db, a)
    with pytest.raises(HTTPException, match="已完工"):
        post(db, "supplement", id=a, qty=20, reason="不良")
    report(db, a, 300)
    before = svc.board(db, A)
    for qty in (None, 0, -1, True, 1.5, "10", 1000000001):
        with pytest.raises(HTTPException, match="正整数"):
            post(db, "supplement", id=a, qty=qty, reason="少件")
    with pytest.raises(HTTPException, match="不良或少件"):
        post(db, "supplement", id=a, qty=20, reason="重复下单")
    with pytest.raises(HTTPException, match="本厂"):
        post(db, "supplement", B, id=a, qty=20, reason="不良")
    with pytest.raises(HTTPException, match="共享工模资料"):
        post(db, "supplement", catalogVersion=-1, id=a, qty=20, reason="不良")
    assert svc.board(db, A) == before


def step(db, action, mid="1", **extra):
    floor = svc.board(db, A, True)
    return dict(
        kind="handover",
        key=uuid4().hex,
        machine=mid,
        release=floor["version"],
        token=floor["steps"][mid]["token"],
        operation=action,
        **extra,
    )


@pytest.mark.parametrize(("last_color", "minutes"), [("红", 36), ("黄", 0)])
def test_10a_actual_last_color_follows_released_run_and_corrections(
    db, last_color, minutes
):
    station(db)
    first, second, third = [
        order(db, i, rating="10A", color=color, powder="01" if color == "红" else "02")
        for i, color in enumerate(["红", "黄", last_color], 1)
    ]
    for oid in (first, second, third):
        assign(db, oid)
    post(db, "publish", ids=[first, second, third])
    svc.execute(db, A, u, step(db, "up"))
    post(db, "order", id=second, values={"color": "蓝", "powder": "03"})

    def latest():
        board = svc.board(db, A)
        rows = {r["id"]: r for r in board["rows"]}
        return board["mounted"]["1"], rows[third]["slot"]

    # The slip order and draft color differ from the floor.
    entries = [entry(second, 300), entry(first, 300)]
    version = svc.board(db, A)["version"]
    preview = svc.preview_progress(db, A, {"version": version, "entries": entries})
    assert preview[third]["slot"]["setup"] == minutes
    assert latest()[0]["color"] == "红" and not svc.board(db, A)["shots"]
    post(db, "progress", entries=entries)
    state, slot = latest()
    assert (state["color"], state["powder"], slot["setup"]) == ("黄", "02", minutes)
    assert svc.board(db, A, True)["rows"][1]["color"] == "黄"
    report(db, second, -300)
    assert latest()[0]["color"] == "红"
    report(db, second, 300)
    post(db, "publish", ids=[third], replaceRelease=svc.board(db, A)["releases"])
    assert latest()[1]["setup"] == minutes
    assert svc.board(db, A, True)["rows"][0]["setup"] == minutes


def test_10a_down_keeps_last_actual_color_without_counting_late_slips(db):
    station(db)
    first = order(db, rating="10A", color="红", powder="01")
    second = order(db, 2, rating="10A", color="黄", powder="02")
    third = order(db, 3, mold="NEW", rating="10A", color="黄", powder="02")
    for oid in (first, second, third):
        assign(db, oid)
    post(db, "publish", ids=[first, second, third])
    svc.execute(db, A, u, step(db, "up"))
    report(db, first, 300)
    report(db, second, 300)
    assert svc.board(db, A)["rows"][-1]["slot"]["setup"] == 64.8
    svc.execute(db, A, u, step(db, "down"))
    report(db, first, -1)
    board = svc.board(db, A)
    assert board["mounted"]["1"]["tool"] == ""
    assert board["mounted"]["1"]["powder"] == "02"
    assert board["rows"][-1]["slot"]["setup"] == 64.8
    svc.execute(db, A, u, step(db, "up"))
    assert svc.board(db, A)["rows"][-1]["slot"]["setup"] == 0


def test_10a_same_tool_on_other_machine_or_another_run_never_sets_this_color(db):
    station(db)
    station(db, mid="2")
    first = order(db, rating="10A", color="红")
    second = order(db, 2, rating="10A", color="黄")
    other = order(db, 3, mold="NEW", rating="10A", color="红")
    later = order(db, 4, rating="10A", color="蓝")
    for oid in (first, second, other, later):
        assign(db, oid)
    report(db, second, 1)
    post(db, "publish", ids=[first, second, other, later])
    report(db, second, 1)
    svc.execute(db, A, u, step(db, "up"))
    report(db, later, 1)
    assert svc.board(db, A)["mounted"]["1"]["color"] == "红"
    assign(db, second, mid="2")
    report(db, second, 1)
    assert svc.board(db, A)["mounted"]["1"]["color"] == "红"


@pytest.mark.parametrize("report_before_move", [True, False])
def test_10a_trial_and_saved_draft_keep_the_reporting_machine(db, report_before_move):
    station(db)
    station(db, mid="2")
    first = order(db, rating="10A", color="红", powder="01")
    second = order(db, 2, rating="10A", color="黄", powder="02")
    third = order(db, 3, rating="10A", color="黄", powder="02")
    for oid in (first, second, third):
        assign(db, oid)
    post(db, "publish", ids=[first, second, third])
    svc.execute(db, A, u, step(db, "up"))
    report(db, first, 300)
    if not report_before_move:
        assign(db, second, mid="2")
    report(db, second, 150)
    expected = 0 if report_before_move else 36
    expected_color = "黄" if report_before_move else "红"
    if report_before_move:
        with pytest.raises(HTTPException, match="生产中任务不能移动"):
            assign(db, second, mid="2")
        stop_and_requeue(db, second)
    v, data = svc.read(db, A)
    actual, _, totals, pub = svc.planning_state(db, A, data)
    assert actual["mounted"]["1"]["color"] == expected_color
    mid = "2" if report_before_move else "1"
    trial = en.trial(actual, totals, T, [second], mid)
    predicted = en.plan(actual, totals, T)[third]
    assert predicted["setup"] == expected
    assert svc.board(db, A)["version"] == v
    post(db, "move", moves=trial["moves"])
    board = svc.board(db, A)
    assert board["mounted"]["1"]["color"] == expected_color
    assert (
        next(r for r in board["rows"] if r["id"] == third)["slot"]["setup"] == expected
    )
    post(db, "publish", ids=[third], replaceRelease=pub.version)
    assert "runStations" not in db.get(Draft, A).data
    assert svc.board(db, A, True)["rows"][0]["setup"] == expected
    assert svc.board(db, A)["shots"] == board["shots"]


def test_10a_correcting_a_shift_after_move_reverses_the_original_color(db):
    station(db)
    station(db, mid="2")
    first = order(db, rating="10A", color="红")
    second = order(db, 2, rating="10A", color="黄")
    third = order(db, 3, rating="10A", color="黄")
    for oid in (first, second, third):
        assign(db, oid)
    post(db, "publish", ids=[first, second, third])
    svc.execute(db, A, u, step(db, "up"))
    report(db, first, 300)
    report(db, second, 150)
    stop_and_requeue(db, second)
    assign(db, second, mid="2")

    def colors():
        b = svc.board(db, A)
        slot = next(r for r in b["rows"] if r["id"] == third)["slot"]
        return b["mounted"]["1"]["color"], slot["setup"]

    report(db, second, -100)
    assert colors() == ("黄", 0)
    # Another shift on machine 2 must not cover a zero on machine 1.
    post(db, "progress", entries=[{**entry(second, 20), "shift": "夜班"}])
    correction = [{**entry(second, 0), "mode": "total"}]
    b = svc.board(db, A)
    preview = svc.preview_progress(
        db, A, {"version": b["version"], "entries": correction}
    )
    assert preview[third]["slot"]["setup"] == 36
    assert colors() == ("黄", 0)
    post(db, "progress", entries=correction)
    assert colors() == ("红", 36)
    report(db, second, 30)
    assert colors() == ("红", 36)
    post(db, "publish", ids=[third], replaceRelease=b["releases"])
    assert svc.board(db, A, True)["rows"][0]["setup"] == 36
    assert next(r for r in svc.board(db, A)["rows"] if r["id"] == second)["done"] == 50


def test_preparation_export_only_uses_complete_slots_and_normalizes_blank_powder(db):
    station(db, rating="60A")
    pending = order(db, rating="10A", color="红", setup=23)
    first = order(db, 2, rating="10A", color="红")
    same = order(db, 3, rating="10A", color="红", powder=" ")
    partial = order(db, 4, mold="B", rating="40A", color="黄", setup=77)
    missing = order(db, 5, mold="C", rating="40A", color="白")
    for oid in (first, same, partial, missing):
        assign(db, oid)
    _, data = svc.read(db, A)
    ids = [pending, first, same, partial, missing]
    assert en.same_color({"color": "红"}, {"color": " 红 ", "powder": None})
    assert en.same_color({"color": "红"}, {"color": "红", "powder": ""})
    assert not en.same_color({"color": "红"}, {"color": "红", "powder": "01"})
    assert en.plan(data, {}, T)[same]["change"] == "续啤"
    raw = excel.customized(data, {}, {}, T, ids, ["id", "setup"], "核对准备时间")
    book = load_workbook(BytesIO(raw), read_only=True)
    try:
        assert list(book.active.values)[1:] == list(
            zip(ids, [None, 100.8, 0, None, None])
        )
    finally:
        book.close()


def test_two_step_handover_is_idempotent_releases_early_and_allows_late_slip(db):
    station(db)
    a = order(db)
    b = order(db, 2, mold="B")
    for i in (a, b):
        assign(db, i)
    assert not svc.board(db, A, True)["steps"]
    post(db, "publish", ids=[a, b])
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, step(db, "down"))
    p = step(db, "up")
    svc.execute(db, A, u, p)
    assert svc.execute(db, A, u, p)["replayed"]
    with pytest.raises(HTTPException) as exc:
        svc.execute(db, A, u, {**p, "key": uuid4().hex})
    assert exc.value.status_code == 409
    assert not svc.board(db, A)["shots"]
    with pytest.raises(HTTPException, match="下模"):
        send(db, a)
    down = step(db, "down")
    svc.execute(db, A, u, down)
    assert svc.board(db, A, True)["steps"]["1"]["nextId"] == b
    assert svc.board(db, A)["rows"][0]["detached"]
    svc.execute(db, A, u, step(db, "up"))
    assert svc.board(db, A)["mounted"]["1"]["tool"] == "B"
    report(db, a, 275)
    assert svc.board(db, A)["rows"][0]["left"] == 25
    assert not svc.board(db, A)["rows"][0]["slot"]
    assert svc.board(db, A)["rows"][1]["done"] == 0
    assign(db, a)
    assert not svc.read(db, A)[1]["orders"][a].get("detached")
    assert len(svc.board(db, A)["handoverLog"]) == 3


def test_handover_same_tool_color_run_later_occurrence_and_feedback(db):
    station(db)
    a = order(db)
    a2 = order(db, 2, color="红")
    b = order(db, 3, mold="B")
    a3 = order(db, 4)
    for i in (a, a2, b, a3):
        assign(db, i)
    post(db, "publish", ids=[a, a2, b, a3])
    svc.execute(db, A, u, step(db, "up"))
    current = svc.board(db, A, True)["steps"]["1"]
    assert (
        current["continues"]
        and current["afterId"] == b
        and current["groupIds"] == [a, a2]
    )
    notice = step(db, "issue", note="夹具待取")
    svc.execute(db, A, u, notice)
    assert svc.board(db, A)["floorIssues"][notice["key"]]["note"] == "夹具待取"
    post(db, "resolve", ref=notice["key"])
    assert svc.board(db, A)["floorIssues"] == {}
    report(db, a, 300)
    assert svc.board(db, A, True)["steps"]["1"]["currentId"] == a2
    report(db, a2, 300)
    assert svc.board(db, A, True)["steps"]["1"]["currentId"] == a2
    svc.execute(db, A, u, step(db, "down"))
    assert not svc.read(db, A)[1]["orders"][a3].get("detached")
    assert svc.board(db, A, True)["steps"]["1"]["nextId"] == b


def test_stale_release_and_mounted_tool_prevent_wrong_install(db):
    station(db)
    station(db, mid="2")
    a = order(db)
    b = order(db, 2)
    assign(db, a)
    assign(db, b, mid="2")
    old = post(db, "publish", ids=[a, b])
    p = step(db, "up")
    with pytest.raises(HTTPException, match="撤下"):
        post(db, "publish", ids=[a])
    post(db, "publish", ids=[a], replaceRelease=old["version"])
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, p)
    post(db, "publish", ids=[a, b])
    svc.execute(db, A, u, step(db, "up"))
    assert "下模" in svc.board(db, A, True)["steps"]["2"]["blocked"]
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, step(db, "up", "2"))
    assert svc.board(db, A)["mounted"]["1"]["tool"] == "MX"
    report(db, b, 5)
    other = next(r for r in svc.board(db, A)["rows"] if r["id"] == b)
    assert other["done"] == 5 and other["status"] == "已排"
    assert other["slot"]["change"] != "生产中"


def test_position_probe_recalculates_all_and_only_affected_resources():
    data = en.blank()
    data["daysOff"] = ["2026-01-02"]
    totals = {}

    def add(oid, machine, rank, mold):
        data["tools"][mold] = {"mold": mold}
        data["orders"][oid] = {
            **standard(),
            "id": oid,
            "rank": rank,
            "machine": machine,
            "mold": mold,
            "tool": mold,
            "qty": 162,
            "material": "ABS",
            "due": "2026-01-07",
            "status": "已排" if machine else "待排",
            "color": "蓝" if rank % 2 else "白",
        }

    for j in range(8):
        mid = str(j)
        data["machines"][mid] = {"id": mid, "rating": "14A", "core": True}
        for k in range(4):
            oid = f"{j}/{k}"
            # The first four queues are linked transitively, the other four are independent.
            mold = f"pair{j + k}" if j < 4 and k <= 1 else oid
            add(oid, mid, k + 1, mold)
    add("new", "", 1, "pair1")
    data["orders"]["2/2"]["locked"] = True
    totals["0/2"] = 141
    totals["5/1"] = 162
    baseline = en.plan(data, totals, T)
    for oid in ("new", "4/2", "0/1"):
        check = planning.PositionCheck(data, totals, T, baseline, oid)
        for mid in data["machines"]:
            for anchor in ("", mid + "/0", mid + "/3"):
                full = deepcopy(data)
                try:
                    en.move(full, [oid], mid, anchor, totals=totals)
                    slots = en.plan(full, totals, T)
                    valid = en.respects_locks(full["orders"], baseline, slots)
                except HTTPException:
                    valid = False
                for stable in (True, False):
                    actual = check.test(mid, anchor, stable)
                    if valid and (
                        not stable
                        or all(
                            i == oid or baseline.get(i) == v for i, v in slots.items()
                        )
                    ):
                        assert actual and {**baseline, **actual} == slots
                    else:
                        assert actual is None
    assert en.plan(data, totals, T) == baseline


def warehouse_list():
    w = Workbook()
    s = w.active
    for idx, value in {
        1: "机位",
        2: "机号",
        6: "机型",
        7: "工模",
        8: "名称",
        9: "单号",
        10: "货号",
        11: "订单数(套)",
        12: "需啤啤数",
        13: "已啤数",
        14: "欠数",
        15: "计划日目标",
        16: "水口比例",
        17: "颜色",
        18: "色粉",
        19: "用料",
        20: "净重",
        21: "毛重",
        26: "下单期",
        28: "交货期",
        44: "仓库",
        45: "备注",
    }.items():
        s.cell(1, idx, value)
    for n in (2, 3, 4):
        for idx, value in {
            6: "12A",
            7: "mx",
            8: "样品",
            9: "C" if n == 4 else "A",
            10: "P",
            11: 200,
            12: 120,
            15: 100,
            19: "ABS" if n == 2 else "PP",
            20: 11,
            28: datetime.fromisoformat("2026-12-24"),
        }.items():
            s.cell(n, idx, value)
    s["B3"] = "库存"
    s["F2"] = "14A双抽芯"
    return w


def test_new_order_list_selects_whole_bills_once_and_holds_inventory(db):
    station(db)
    catalog.edit(db, "MX", standard())
    db.flush()
    w = warehouse_list()
    s = w.active
    for cell, value in {
        "A2": "=1",
        "B3": '="库存"',
        "F2": '="14A双抽芯"',
        "M3": "=20+5",
        "N3": "=1",
        "AG3": "=1",
        "AH3": "=1",
        "AI3": "=1",
    }.items():
        previous = s[cell].value
        s[cell] = value
        with pytest.raises(HTTPException, match="公式缺少计算结果"):
            excel.warehouse(binary(w))
        s[cell] = previous
    raw = binary(w)

    def ingest(bills):
        v, _ = svc.read(db, A)
        return svc.execute(
            db,
            A,
            u,
            {
                "kind": "import",
                "type": "warehouse",
                "version": v,
                "catalogVersion": catalog.revision(db),
                "key": uuid4().hex,
                "bills": bills,
            },
            raw,
        )["ids"]

    with pytest.raises(HTTPException, match="选择"):
        ingest([])
    ref = send(db, order(db, 9))
    a, stock = ingest(["A"])
    view = excel.preview_warehouse(db, A, svc.read(db, A)[1], raw)
    assert view["duplicateBills"] == ["A"] and not view["duplicate"]
    with pytest.raises(HTTPException, match="已导入"):
        ingest(["A", "C"])
    assert len(ingest(["C"])) == 1
    with pytest.raises(HTTPException, match="不能重复"):
        ingest(["C"])
    rows = svc.read(db, A)[1]["orders"]
    assert rows[a]["material"] == "ABS" and rows[stock]["material"] == "PP"
    assert rows[a]["needsCore"] and rows[a]["coreRequirement"] == REQUIRED
    assert (
        rows[a]["weight"] == 10
        and rows[a]["target"] == 300
        and rows[a]["rating"] == "14A"
    )
    assert rows[a]["reference"]["净重（未标口径）"] == "11"
    assert rows[stock]["status"] == "待核" and rows[stock]["inventoryReview"]
    assert not svc.board(db, A)["shots"]
    post(db, "order", id=stock, values={"note": "只是备注"})
    assert svc.read(db, A)[1]["orders"][stock]["status"] == "待核"
    post(db, "arrive", ref=ref)
    assert svc.read(db, A)[1]["orders"][stock]["status"] == "待核"
    station(db, core=False)
    with pytest.raises(HTTPException, match="抽芯"):
        assign(db, a)
    with pytest.raises(HTTPException):
        assign(db, stock)
    with pytest.raises(HTTPException, match="库存"):
        post(db, "status", ids=[stock], status="恢复")
    ref = send(db, a)
    post(db, "status", ids=[stock], status="恢复", confirmDemand=True)
    assert svc.read(db, A)[1]["orders"][stock]["status"] == "等模"
    post(db, "arrive", ref=ref)
    assign(db, stock)
    s["M2"] = 1
    with pytest.raises(HTTPException, match="含机台"):
        excel.warehouse(binary(w))


def test_legacy_physical_reservations_survive_index_bootstrap_and_free_after_drop(db):
    station(db)
    station(db, B)
    oid = order(db)
    peer = order(db, plant=B)
    assign(db, oid)
    post(db, "publish", ids=[oid])
    # Emulate a legacy assignment that predates the shared occupancy snapshot.
    db.delete(db.get(Draft, catalog.SHARED))
    db.commit()
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, peer, B)
    svc.execute(db, A, u, step(db, "up"))
    epoch = db.get(Draft, catalog.SHARED).version
    report(db, oid, 5)
    assert db.get(Draft, catalog.SHARED).version == epoch
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, peer, B)
    svc.execute(db, A, u, step(db, "down"))
    assign(db, peer, B)
    report(db, oid, 20)
    assert svc.board(db, A)["rows"][0]["done"] == 25
    assert svc.board(db, B)["rows"][0]["done"] == 0
    with pytest.raises(HTTPException, match="其他厂区"):
        assign(db, oid)


def test_floor_uses_published_labels_and_detaches_a_held_installation(db):
    station(db)
    a = order(db)
    assign(db, a)
    post(db, "publish", ids=[a])
    svc.execute(db, A, u, step(db, "up"))
    post(db, "master", mold="MX", values={"name": "未发布的更名"})
    assert svc.board(db, A, True)["rows"][0]["name"] == "测试件"
    assert svc.board(db, A)["rows"][0]["name"] == "未发布的更名"
    post(db, "master", mold="MX", values={"rating": "18A"})
    floor = svc.board(db, A, True)
    assert not floor["rows"] and floor["held"] == ["1"]
    assert svc.board(db, A)["releaseHolds"] == [a]
    assert floor["steps"]["1"]["action"] == "down"
    svc.execute(db, A, u, step(db, "down"))
    assert svc.read(db, A)[1]["orders"][a]["detached"]
    assert not svc.board(db, A)["shots"]


def test_tool_ids_are_unique_case_insensitive_and_initial_tool_must_fit(db):
    order(db)
    with pytest.raises(HTTPException, match="实物编号重复"):
        post(db, "tool", mold="MX", tool="mx")
    post(db, "tool", mold="MX", tool="MX-a")
    with pytest.raises(HTTPException, match="实物编号重复"):
        post(db, "tool", mold="MX", tool="mx-A ")
    with pytest.raises(HTTPException, match="初始实物"):
        station(db, rating="12A", tool="MX")
    station(db, rating="18A", tool="MX")
    with pytest.raises(HTTPException, match="其他机台"):
        station(db, mid="2", tool="MX")


def test_legacy_marked_order_keeps_positive_core_evidence(db):
    station(db, core=False)
    a = order(db)
    draft = db.get(Draft, A)
    prior = deepcopy(draft.data)
    prior["orders"][a]["rating"] = "14A双抽芯"
    draft.data = prior
    db.commit()
    r = svc.board(db, A)["rows"][0]
    assert r["needsCore"] and r["coreRequirement"] == REQUIRED
    with pytest.raises(HTTPException, match="抽芯"):
        assign(db, a)


@pytest.mark.parametrize("complete_second", [False, True])
def test_down_covers_completed_prefix_even_after_late_correction(db, complete_second):
    station(db)
    first, second, other, later = (
        order(db),
        order(db, 2),
        order(db, 3, mold="B"),
        order(db, 4),
    )
    for oid in (first, second, other, later):
        assign(db, oid)
    post(db, "publish", ids=[first, second, other, later])
    svc.execute(db, A, u, step(db, "up"))
    report(db, first, 300)
    if complete_second:
        report(db, second, 300)
    assert svc.board(db, A, True)["steps"]["1"]["groupIds"] == [first, second]
    svc.execute(db, A, u, step(db, "down"))
    report(db, first, -5)
    if complete_second:
        report(db, second, -7)
    floor = svc.board(db, A, True)
    assert [r["id"] for r in floor["rows"]] == [other, later]
    assert floor["steps"]["1"]["nextId"] == other
    prior = next(r for r in svc.board(db, A)["rows"] if r["id"] == first)
    assert prior["left"] == 5 and prior["detached"] and not prior["slot"]


def test_loan_passes_special_instructions_without_private_fields(db):
    station(db, B)
    oid = order(db)
    draft = db.get(Draft, A)
    data = deepcopy(draft.data)
    data["orders"][oid].update(special="严禁加水口料", original={"私有": "不能外传"})
    draft.data = data
    db.commit()
    ref = send(db, oid)
    post(db, "accept", B, ref=ref)
    local = svc.board(db, B)["rows"][0]
    assert (
        local["special"] == "严禁加水口料"
        and not local.get("price")
        and not local.get("original")
    )
    assign(db, local["id"], B)
    post(db, "publish", B, ids=[local["id"]])
    assert svc.board(db, B, True)["rows"][0]["special"] == "严禁加水口料"


def test_equipment_and_restricted_material_require_positive_match(db):
    station(db, only="PP, ABS", reason="限料", arm="无单臂")
    oid = order(db, material="PPA")
    with pytest.raises(HTTPException, match="仅限"):
        assign(db, oid)
    post(db, "order", id=oid, values={"material": "PP+ABS"})
    with pytest.raises(HTTPException, match="仅限"):
        assign(db, oid)
    post(db, "order", id=oid, values={"material": "pp"})
    post(db, "master", mold="MX", values={"arm": "单臂"})
    with pytest.raises(HTTPException, match="机械手"):
        assign(db, oid)
    station(db, arm="新型机械手+单臂")
    assign(db, oid)
    assert en.capability_matches("arm", "单臂", "单臂三轴")
    assert not en.capability_matches("arm", "单臂", "不支持单臂")
    assert not en.capability_matches("kind", "高速", "非高速机")
    assert en.capability_matches("kind", "高速", "高速机")


def test_initial_machine_error_can_be_cleared_only_before_release(db):
    oid = order(db)
    station(db, tool="MX", color="红", powder="1")
    station(db, tool="")
    machine = svc.read(db, A)[1]["machines"]["1"]
    assert not any(machine[k] for k in ("tool", "color", "powder"))
    station(db, tool="MX")
    assign(db, oid)
    post(db, "publish", ids=[oid])
    with pytest.raises(HTTPException, match="换模交接"):
        station(db, tool="")
    svc.execute(db, A, u, step(db, "down"))
    assert svc.board(db, A)["mounted"]["1"]["tool"] == ""


def test_out_of_range_estimate_blocks_publication_and_can_be_repaired(db):
    station(db)
    first = order(db, target=1, qty=3200000)
    second = order(db, 2, mold="B")
    assign(db, first)
    assign(db, second)
    slots = [r["slot"] for r in svc.board(db, A)["rows"]]
    assert all(s["blocked"] and not s.get("end") for s in slots)
    assert "预计日期超出范围" in slots[0]["issues"][0]
    with pytest.raises(HTTPException, match="超出范围"):
        post(db, "publish", ids=[first, second])
    post(db, "master", mold="MX", values={"target": 20000})
    assert all(r["slot"]["end"] for r in svc.board(db, A)["rows"])
    post(db, "calendar", anchor="9999-12-31T08:00", daysOff=["9999-12-31"])
    assert all(r["slot"]["blocked"] for r in svc.board(db, A)["rows"])


def test_grouped_values_do_not_turn_malformed_weights_or_targets_into_larger_numbers():
    assert excel.number("1,200", True, True) == 1200
    assert catalog.field("weight", "1,001.5") == 1001.5
    with pytest.raises(HTTPException, match="千位"):
        excel.number("2,50", True, True)
    _, errors = catalog.validate(
        {"mold": "M", **standard(weight="1,5", target="2,30", rating="14Ａ双抽芯")}
    )
    assert set(errors) == {"weight", "target", "coreRequirement"}


@pytest.mark.parametrize("moved", [False, True])
def test_down_while_held_clears_release_run_without_erasing_reassigned_draft(db, moved):
    station(db)
    station(db, mid="2")
    first, second, other, later = (
        order(db),
        order(db, 2),
        order(db, 3, mold="B"),
        order(db, 4),
    )
    for oid in (first, second, other, later):
        assign(db, oid)
    post(db, "publish", ids=[first, second, other, later])
    svc.execute(db, A, u, step(db, "up"))
    if moved:
        assign(db, first, mid="2")
    else:
        report(db, first, 300)
    station(db, stopped=True, reason="停机检查")
    floor = svc.board(db, A, True)
    held = floor["steps"]["1"]
    assert not floor["rows"] and held["held"] and held["action"] == "down"
    assert not held["currentId"] and not held["nextId"]
    assert held["groupIds"] == [first, second]
    svc.execute(db, A, u, step(db, "down"))
    assert not svc.board(db, A, True)["steps"]["1"]["action"]
    station(db, stopped=False, reason="恢复生产")
    floor = svc.board(db, A, True)
    assert [r["id"] for r in floor["rows"]] == [other, later]
    assert floor["steps"]["1"]["nextId"] == other
    work = svc.read(db, A)[1]["orders"]
    assert bool(work[first].get("detached")) is not moved
    if moved:
        assert work[first]["machine"] == "2"
    assert work[second]["detached"] and not work[later].get("detached")


@pytest.mark.parametrize("floor", [False, True])
def test_board_rejects_old_values_paired_with_concurrently_changed_revision(
    db, monkeypatch, floor
):
    station(db)
    oid = order(db)
    assign(db, oid)
    post(db, "publish", ids=[oid])
    before = svc.board(db, A)
    journal = svc.journal

    def alternate(session, data):
        monkeypatch.setattr(svc, "journal", journal)
        with Session(db.get_bind(), autoflush=False) as peer:
            post(
                peer,
                "master",
                B,
                mold="MX",
                values={"name": "新版本", "target": 1200, "limits": "全新料"},
            )
        return journal(session, data)

    monkeypatch.setattr(svc, "journal", alternate)
    with pytest.raises(HTTPException) as conflict:
        svc.board(db, A, floor)
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException, match="共享工模资料"):
        post(db, "publish", ids=[oid], catalogVersion=before["catalogVersion"])
    latest = svc.board(db, A)
    assert latest["rows"][0]["target"] == 1200 and latest["releaseHolds"] == [oid]


def test_old_reference_machine_text_preserves_core_pull_through_transfer(db):
    station(db, core=False)
    station(db, B, core=False)
    oid = order(db)
    draft = db.get(Draft, A)
    saved = deepcopy(draft.data)
    saved["orders"][oid]["reference"] = {"机型": "14A双抽芯"}
    draft.data = saved
    db.commit()
    with pytest.raises(HTTPException, match="抽芯"):
        assign(db, oid)
    ref = send(db, oid)
    post(db, "accept", B, ref=ref)
    loan = svc.board(db, B)["rows"][0]
    assert loan["needsCore"] and loan["coreRequirement"] == REQUIRED
    with pytest.raises(HTTPException, match="抽芯"):
        assign(db, loan["id"], B)


@pytest.mark.parametrize("factory", list(en.PLANTS))
def test_shift_check_preserves_published_window_and_zeros(db, monkeypatch, factory):
    clock = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: clock[0])
    monkeypatch.setattr(svc, "business_now", lambda: clock[0])
    station(db, factory)
    station(db, factory, mid="2")
    post(db, "calendar", factory, daysOff=[], anchor=T.isoformat())
    a = order(db, plant=factory, qty=100)
    b = order(db, 2, plant=factory, qty=100)
    assign(db, a, factory)
    assign(db, b, factory)
    assert not svc.board(db, factory)["shiftChecks"]  # draft only
    post(db, "publish", factory, ids=[a])
    clock[0] = T + timedelta(hours=12)
    assign(db, a, factory, "2")
    # A release at the end of the shift cannot rewrite its checklist.
    post(db, "publish", factory, ids=[a, b])
    post(db, "calendar", factory, daysOff=["2026-01-01"])
    before = svc.board(db, factory)
    assert before["shift"] == {"day": "2026-01-01", "shift": "白班"}
    assert before["shiftChecks"] == [{"id": a, "machines": ["1"], "source": "发布"}]
    assert "shiftChecks" not in svc.board(db, factory, True)
    assert (
        not before["shots"] and svc.board(db, factory)["version"] == before["version"]
    )
    post(db, "progress", factory, entries=[dict(entry(a, 0), mode="total")])
    assert not svc.board(db, factory)["shiftChecks"]
    assert svc.board(db, factory)["rows"][0]["done"] == 0


def test_shift_check_uses_actual_handover_excludes_next_and_prior_day(db, monkeypatch):
    clock = [T + timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: clock[0])
    monkeypatch.setattr(svc, "business_now", lambda: clock[0])
    station(db)
    a, b = order(db), order(db, 2, mold="MY")
    assign(db, a)
    assign(db, b)
    post(db, "calendar", daysOff=[], anchor="2026-01-03T08:00")
    post(db, "publish", ids=[a, b])
    svc.execute(db, A, u, step(db, "up"))
    clock[0] = T + timedelta(days=1)
    assert svc.board(db, A)["shiftChecks"] == [
        {"id": a, "source": "交接", "machines": ["1"]}
    ]
    svc.execute(db, A, u, step(db, "down"))
    assert svc.board(db, A)["shiftChecks"] == [
        {"id": a, "source": "交接", "machines": ["1"]}
    ]
    post(
        db,
        "progress",
        entries=[dict(entry(a, 10), shift="夜班"), dict(entry(a, -10), shift="夜班")],
    )
    assert not svc.board(db, A)["shiftChecks"]
    clock[0] += timedelta(hours=12)
    assert not svc.board(db, A)["shiftChecks"]


def test_shift_check_clips_releases_and_excludes_unworked_days(db, monkeypatch):
    clock = [T - timedelta(minutes=5)]
    monkeypatch.setattr(svc, "current", lambda: clock[0])
    monkeypatch.setattr(svc, "business_now", lambda: clock[0])
    station(db)
    a, b = order(db), order(db, 2)
    assign(db, a)
    assign(db, b)
    post(db, "calendar", daysOff=[], anchor="2026-01-01T14:30")
    post(db, "publish", ids=[a, b])
    clock[0] = T + timedelta(hours=5)
    assign(db, a)
    post(db, "publish", ids=[b], replaceRelease=svc.board(db, A)["releases"])
    clock[0] = T + timedelta(hours=12)
    assert [x["id"] for x in svc.board(db, A)["shiftChecks"]] == [b]
    clock[0] += timedelta(hours=12)
    post(db, "calendar", daysOff=["2026-01-02"])
    clock[0] += timedelta(hours=12)
    assert svc.board(db, A)["shiftChecks"] == []


def warehouse_sample(*lines, bill="改-01", due="2026-12-30", ids=False):
    w = Workbook()
    s = w.active
    s.append(["啤机部生产啤货表"])
    s.append(["单号:", bill, "交货日期:" + due])
    s.append(
        [
            "仓库明细编号" if ids else "",
            "款号",
            "模具编号",
            "工模名称",
            "数量",
            "总套数",
            "啤数",
            "颜色",
            "色粉号",
            "用料名称",
            "模具日产量",
            "整啤毛重",
            "整啤净重",
            "总毛重",
            "啤机复期",
            "总净重",
            "水口比例",
            "备注",
        ]
    )
    for r in lines:
        s.append(
            [
                r.get("ref"),
                r.get("sku", "X"),
                r.get("mold", "MX"),
                "配件",
                500,
                100,
                r.get("qty", 350),
                r.get("color", "蓝"),
                "25",
                r.get("material", "PP"),
                2400,
                7,
                6,
                None,
                None,
                None,
                0.1,
                r.get("note", ""),
            ]
        )
    s.append(["", "备注"])
    return binary(w)


def warehouse_command(db, **kw):
    return dict(
        kind="import",
        type="warehouse",
        key=uuid4().hex,
        version=svc.read(db, A)[0],
        catalogVersion=catalog.revision(db),
        **kw,
    )


def compare_sheet(db, raw):
    return svc.warehouse_preview(db, A, svc.read(db, A)[1], raw)["review"]


def test_warehouse_change_preview_apply_no_duplicate_or_stale_replay(db):
    station(db)
    post(db, "master", mold="MX", values=standard())
    before = warehouse_sample({}, {"sku": "02"})
    a, b = svc.execute(db, A, u, warehouse_command(db), before)["ids"]
    assign(db, a)
    assign(db, b)
    raw = warehouse_sample(
        {"sku": "02"}, {"qty": 600, "color": "雪白", "material": "ABS"}
    )
    snapshot = svc.board(db, A)
    orig = deepcopy(snapshot["rows"][0]["original"])
    review = compare_sheet(db, raw)
    assert review["unchanged"] == review["count"] == 1 and review["token"]
    item = review["items"][0]
    assert (
        item["old"][0]["id"] == a and item["new"][0]["row"] == 5 and not item["reason"]
    )
    assert [x["key"] for x in item["fields"]] == ["qty", "material", "color"]
    assert {e["id"] for e in review["effects"]} == {a, b}
    assert svc.board(db, A)["version"] == snapshot["version"]
    command = warehouse_command(db, reviewToken=review["token"])
    with pytest.raises(HTTPException, match="重新预览"):
        svc.execute(db, A, u, command, warehouse_sample({"qty": 555}, {"sku": "02"}))
    with pytest.raises(HTTPException, match="重复"):
        svc.execute(db, A, u, warehouse_command(db), raw)
    changed = svc.execute(db, A, u, command, raw)
    assert changed["ids"] == [a]
    assert svc.execute(db, A, u, command, raw)["replayed"]
    result = svc.board(db, A)
    first, other = result["rows"]
    assert len(result["rows"]) == 2 and first["id"] == a and first["qty"] == 600
    assert (
        first["original"] == orig
        and first["material"] == "ABS"
        and first["color"] == "雪白"
    )
    assert first["machine"] == other["machine"] == "1" and first["rank"] < other["rank"]
    assert result["shots"] == [] and not result["releases"]
    assert compare_sheet(db, raw)["unchanged"] == 2
    assert "已处理" in compare_sheet(db, before)["items"][0]["reason"]
    newer = warehouse_sample(
        {"qty": 450, "color": "雪白", "material": "ABS"}, {"sku": "02"}
    )
    assert compare_sheet(db, newer)["count"] == 1
    post(db, "order", id=a, values={"qty": 580})
    assert "另行修改" in compare_sheet(db, newer)["items"][0]["reason"]
    with pytest.raises(HTTPException, match="更新"):
        svc.execute(db, A, u, {**command, "key": uuid4().hex}, raw)


def test_warehouse_matching_uses_stable_source_key_and_protects_repeats(db):
    a1, a2 = {"ref": "021"}, {"ref": "022"}
    old = warehouse_sample(a1, a2, ids=True)
    _, b = svc.execute(db, A, u, warehouse_command(db), old)["ids"]
    changed = warehouse_sample({**a2, "qty": 222}, a1, ids=True)
    review = compare_sheet(db, changed)
    assert review["count"] == 1 and review["items"][0]["old"][0]["id"] == b
    assert review["unchanged"] == 1
    for new in (
        warehouse_sample({}, {}),
        warehouse_sample(a1, ids=True),
        warehouse_sample(a1, a2, {"ref": "023"}, ids=True),
        warehouse_sample(a1, {**a2, "sku": "OTHER"}, ids=True),
    ):
        result = compare_sheet(db, new)
        assert result["items"] and not result["count"] and not result["token"]
    with pytest.raises(HTTPException, match="编号重复"):
        compare_sheet(db, warehouse_sample(a1, a1, ids=True))
    raw = warehouse_sample({}, {}, bill="多行")
    svc.execute(db, A, u, warehouse_command(db), raw)
    assert compare_sheet(db, raw)["unchanged"] == 2
    uncertain = compare_sheet(db, warehouse_sample({"qty": 30}, {}, bill="多行"))
    assert not uncertain["token"] and len(uncertain["items"][0]["old"]) == 2
    assert "配对" in uncertain["items"][0]["reason"]


def test_warehouse_blocks_incompatible_changes_and_preserves_actuals(db):
    station(db, ban="PC", reason="试跑用料限制")
    post(db, "master", mold="MX", values=standard())
    oid = svc.execute(db, A, u, warehouse_command(db), warehouse_sample({}))["ids"][0]
    assign(db, oid)
    changed = warehouse_sample({"qty": 60})
    assert not compare_sheet(db, warehouse_sample({"material": "PC"}))["token"]
    assert not compare_sheet(db, warehouse_sample({"color": ""}))["token"]
    post(db, "lock", ids=[oid])
    assert not compare_sheet(db, changed)["count"]
    post(db, "lock", ids=[oid])
    post(db, "publish", ids=[oid])
    assert "现场安排" in compare_sheet(db, changed)["items"][0]["reason"]
    report(db, oid, 100)
    view = compare_sheet(db, changed)
    assert not view["count"] and view["items"][0]["old"][0]["done"] == 100
    assert "低于" in view["items"][0]["reason"]
    assert svc.board(db, A, True)["rows"][0]["qty"] == 350
    assert svc.board(db, A)["rows"][0]["done"] == 100


def setup_run(db, plant=A, *, assigned=True, mid="1", **values):
    station(db, plant)
    post(db, "calendar", plant, daysOff=[], anchor=T.isoformat())
    ids = []
    for index, (mod, shade) in enumerate([("MX", "蓝"), ("MY", "红"), ("MX", "蓝")]):
        r = {
            "mold": mod,
            "color": shade,
            "powder": "99" if shade == "红" else "01",
            "qty": 35,
            "due": "2030-01-01",
        }
        if index == 2:
            r.update(values)
        oid = order(db, index, plant, **r)
        if assigned:
            assign(db, oid, plant, mid)
        ids.append(oid)
    return ids


def opportunity(db, ids, plant=A, moves=None):
    view, _, totals, _ = svc.planning_state(db, plant, svc.read(db, plant)[1])
    before = deepcopy(view)
    choice = changeover.suggest(view, totals, svc.base_time(view), ids, moves)
    assert view == before
    return choice


@pytest.mark.parametrize("factory", list(en.PLANTS))
def test_changeover_suggestion_respects_undo_and_matches_saved_schedule(db, factory):
    first, red, last = setup_run(db, factory)
    snapshot = svc.board(db, factory)
    offer = opportunity(db, [last], factory)["option"]
    assert offer["move"] == {"ids": [last], "machine": "1", "before": red}
    assert offer["molds"] == 1 and offer["colors"] == 1 and offer["minutes"] == 122.4
    assert offer["pushed"] == 1 and offer["sameTool"] and offer["partner"] == first
    assert offer["recheck"] and offer["recheck"]["minutes"] == 122.4
    assert offer["after"]["minutes"] + offer["minutes"] == offer["before"]["minutes"]
    assert all(d["new"]["late"] <= d["old"]["late"] for d in offer["diff"])
    assert not opportunity(db, [last], factory, [offer["move"]])["option"]
    assert svc.board(db, factory)["version"] == snapshot["version"]
    post(db, "move", factory, moves=[offer["move"]])
    actual = svc.board(db, factory)
    assert {r["id"]: r["slot"] for r in actual["rows"] if r["id"] in {red, last}} == {
        d["id"]: d["new"] for d in offer["diff"]
    }
    assert actual["releases"] == 0


def test_auto_changeover_only_reorders_uncommitted_equal_dated_tail(db):
    first, red, last = setup_run(db, assigned=False)
    data = svc.read(db, A)[1]
    view, _, totals, _ = svc.planning_state(db, A, data)
    result = en.trial(deepcopy(view), totals, T, [first, red, last])
    assert result["grouped"] == {"molds": 1, "colors": 1, "minutes": 122.4}
    assert [m["ids"][0] for m in result["moves"]] == [first, last, red]
    assert all(m["before"] == "" for m in result["moves"])
    replay = en.trial(deepcopy(view), totals, T, [], moves=result["moves"])
    assert replay["diff"] == result["diff"]
    manual = en.trial(
        deepcopy(view), totals, T, [red, last], moves=[result["moves"][0]]
    )
    # Two new tasks can continue an existing run. Only the fresh pair swaps.
    assert manual["grouped"] == result["grouped"]
    assert manual["moves"][0] == result["moves"][0]
    assert [m["ids"][0] for m in manual["moves"]] == [first, last, red]
    fixed = en.trial(
        deepcopy(view),
        totals,
        T,
        [last],
        moves=[result["moves"][0], result["moves"][2]],
    )
    assert not fixed.get("grouped")
    assert [m["ids"][0] for m in fixed["moves"]] == [first, red, last]


@pytest.mark.parametrize(
    "change",
    [
        {"material": "ABS"},
        {"powder": "900"},
        {"color": "绿"},
        {"color": ""},
        {"note": "不能加水口"},
        {"urgent": True},
    ],
)
def test_changeover_no_false_merge(db, change):
    *_, last = setup_run(db, **change)
    assert not opportunity(db, [last])["option"]


@pytest.mark.parametrize(
    "why", ["lock", "running", "unknown", "urgent", "late", "currently_late"]
)
def test_changeover_never_displaces_protected_jobs(db, why):
    first, red, last = setup_run(db)
    if why == "lock":
        post(db, "lock", ids=[red])
    elif why == "running":
        report(db, first, 10)
    elif why == "unknown":
        post(db, "order", id=red, values={"due": ""})
    elif why == "urgent":
        post(db, "order", id=red, values={"urgent": True})
    else:
        # Ending just before midnight means inserting a third run costs a delivery day.
        at = T.replace(hour=13)
        if why == "late":
            post(db, "calendar", daysOff=[], anchor=at.isoformat())
        post(
            db,
            "order",
            id=red,
            values={"due": "2026-01-04" if why == "late" else "2026-01-05"},
        )
        data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
        data["_asOf"] = at + timedelta(days=1) if why == "currently_late" else at
        assert not changeover.suggest(data, totals, svc.base_time(data), [last])[
            "option"
        ]
        return
    assert not opportunity(db, [last])["option"]


@pytest.mark.parametrize("accept_changes", [False, True])
def test_warehouse_mixed_bills_require_explicit_update(db, accept_changes):
    w = warehouse_list()
    s = w.active
    s["AU1"] = "仓库明细ID"
    s["AU2"], s["AU3"], s["AU4"] = "001", "002", "001"
    a, stock = svc.execute(db, A, u, warehouse_command(db, bills=["A"]), binary(w))[
        "ids"
    ]
    s["L2"] = 255
    raw = binary(w)
    review = compare_sheet(db, raw)
    assert review["count"] == review["unchanged"] == 1
    assert review["items"][0]["old"][0]["id"] == a
    assert review["items"][0]["new"][0]["warehouseId"] == "001"
    changed = svc.execute(
        db,
        A,
        u,
        warehouse_command(
            db, bills=["C"], reviewToken=review["token"] if accept_changes else ""
        ),
        raw,
    )
    assert len(changed["ids"]) == 1 + int(accept_changes)
    live = svc.read(db, A)[1]["orders"]
    assert len(live) == 3 and live[stock]["inventoryReview"]
    assert live[a]["qty"] == (255 if accept_changes else 120)
    assert live[a]["original"]["qty"] == 120
    assert compare_sheet(db, raw)["count"] == int(not accept_changes)
    s["AU2"] = '="001"'
    with pytest.raises(HTTPException, match="公式缺少计算结果"):
        compare_sheet(db, binary(w))


def test_warehouse_manual_identity_change_and_zero_record_held(db):
    a, b = svc.execute(
        db, A, u, warehouse_command(db), warehouse_sample({}, {"sku": "B"})
    )["ids"]
    post(db, "order", id=a, values={"sku": "X2"})
    source = warehouse_sample({"sku": "X2", "qty": 200}, {"sku": "B", "qty": 400})
    review = compare_sheet(db, source)
    assert "货号" in review["items"][0]["reason"]
    assert "整单保留" in review["items"][1]["reason"]
    assert not review["token"]
    station(db)
    post(db, "master", mold="MX", values=standard())
    post(db, "order", id=a, values={"sku": "X"})
    assign(db, b)
    post(db, "progress", entries=[{**entry(b, 0), "mode": "total"}])
    after = compare_sheet(db, warehouse_sample({}, {"sku": "B", "qty": 500}))
    assert not after["count"] and "记录" in after["items"][0]["reason"]


def test_shift_check_excludes_completed_before_shift_and_external_credit(
    db, monkeypatch
):
    now = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    a, b = order(db, qty=20), order(db, 2, qty=20)
    assign(db, a)
    assign(db, b)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    post(db, "publish", ids=[a, b])
    post(db, "progress", entries=[dict(entry(a, 20), day="2025-12-31", shift="夜班")])
    now[0] = T + timedelta(hours=12)
    result = svc.board(db, A)
    assert [c["id"] for c in result["shiftChecks"]] == [b]
    # A receiver's shift ledger cannot stand in for the owner's missing entry.
    data, events, _, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    entry_from_receiver = SimpleNamespace(
        factory=B, line=b, day="2026-01-01", shift="白班", qty=10
    )
    assert (
        svc.shift_review.missing(
            db, A, data, events + [entry_from_receiver], result["shift"]
        )
        == result["shiftChecks"]
    )


def test_color_only_candidate_and_cross_machine_same_tool(db):
    a, _, c = setup_run(db, mold="MZ")
    hint = opportunity(db, [c])["option"]
    assert not hint["sameTool"] and hint["molds"] == 0 and hint["colors"] == 1
    assert hint["partner"] == a
    station(db, mid="2")
    d = order(db, 4, mold="MX", color="蓝", powder="01", qty=60, due="2030-01-01")
    assign(db, d, mid="2")
    option = opportunity(db, [d])["option"]
    assert option["sameTool"] and option["partner"] == a
    assert option["move"]["machine"] == "1"
    assert option["move"]["ids"] == [d]
    assert all(x["new"]["late"] <= x["old"]["late"] for x in option["diff"])


def test_changeover_api_and_revised_upload_are_local_readonly_versioned(db):
    a, _, c = setup_run(db)
    svc.execute(db, A, u, warehouse_command(db), warehouse_sample({}))
    source = warehouse_sample({"qty": 400})
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    state = svc.board(db, A)
    base = f"/api/injection-center/{A}"
    snap = {k: state[k] for k in ("version", "catalogVersion")}

    def read_only(path, snapshot):
        if path.endswith("import"):
            return client.post(
                path,
                files={"file": ("revision.xlsx", source)},
                data={"options": json.dumps({"type": "warehouse", **snapshot})},
            )
        return client.post(path, json=snapshot)

    for path in (base + "/changeover-preview", base + "/import"):
        response = read_only(path, snap)
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "private, no-store"
        )
        if path.endswith("import"):
            assert response.json()["review"]["count"] == 1
        else:
            assert response.json()["option"]["partner"] in [a, c]
        assert read_only(path.replace(A, B), snap).status_code == 403
        for key in snap:
            assert read_only(path, {**snap, key: -1}).status_code == 409
    for invalid in ([], [c, c], ["another-factory"]):
        assert (
            read_only(
                base + "/changeover-preview", {**snap, "ids": invalid}
            ).status_code
            == 422
        )
    assert svc.board(db, A)["version"] == state["version"]
    assert svc.board(db, A)["rows"] == state["rows"]
    assert client.get(base + "/revision").json()["shift"] == state["shift"]


def test_changeover_cost_cap_keeps_full_replay_of_the_selected_move(db, monkeypatch):
    _, _, last = setup_run(db)
    monkeypatch.setattr(changeover, "MAX_PROBE_ROWS", 2)
    report = opportunity(db, [last])
    assert report["partial"] and report["checked"] == 1
    selected = report["option"]
    assert selected and selected["minutes"] == 122.4
    post(db, "move", moves=[selected["move"]])
    updated = {r["id"]: r["slot"] for r in svc.board(db, A)["rows"]}
    assert all(updated[d["id"]] == d["new"] for d in selected["diff"])


@pytest.mark.parametrize("kind", ["publish", "down"])
def test_shift_window_excludes_orders_removed_exactly_at_start(db, monkeypatch, kind):
    now = [T - timedelta(hours=5)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    station(db, mid="2")
    a, b = order(db), order(db, 2, mold="MY")
    assign(db, a)
    assign(db, b, mid="2")
    post(db, "calendar", anchor=now[0].isoformat(), daysOff=[])
    release = post(db, "publish", ids=[a, b])
    if kind == "down":
        svc.execute(db, A, u, step(db, "up"))
    now[0] = T
    if kind == "publish":
        post(db, "publish", ids=[b], replaceRelease=release["version"])
    else:
        svc.execute(db, A, u, step(db, "down"))
    now[0] += timedelta(hours=12)
    assert svc.board(db, A)["shiftChecks"] == [
        {"id": b, "source": "发布", "machines": ["2"]}
    ]


def test_warehouse_rejects_formatted_or_reordered_previous_versions(db):
    raw = warehouse_sample({"qty": 350}, {"sku": "B"})
    a, _ = svc.execute(db, A, u, warehouse_command(db), raw)["ids"]
    for qty in (500, 690):
        raw = warehouse_sample({"qty": qty}, {"sku": "B"})
        token = compare_sheet(db, raw)["token"]
        svc.execute(db, A, u, warehouse_command(db, reviewToken=token), raw)
    for qty in (350, 500):
        w = load_workbook(BytesIO(warehouse_sample({"sku": "B"}, {"qty": qty})))
        w.properties.title = "仓库重发"
        w.active["G5"].number_format = "#,##0"
        old = binary(w)
        review = compare_sheet(db, old)
        assert not review["token"] and "回退" in review["items"][0]["reason"]
        with pytest.raises(HTTPException, match="重新预览"):
            svc.execute(db, A, u, warehouse_command(db, reviewToken=token), old)
    assert svc.read(db, A)[1]["orders"][a]["qty"] == 690


def test_warehouse_requires_unique_complete_keys(db):
    svc.execute(db, A, u, warehouse_command(db), warehouse_sample({"sku": ""}))
    held = compare_sheet(db, warehouse_sample({"sku": "", "qty": 210}))
    assert not held["token"] and "缺少货号" in held["items"][0]["reason"]
    stable = {"ref": "W002", "sku": ""}
    svc.execute(
        db,
        A,
        u,
        warehouse_command(db),
        warehouse_sample(stable, ids=True, bill="有编号"),
    )
    assert (
        compare_sheet(
            db, warehouse_sample({**stable, "qty": 210}, ids=True, bill="有编号")
        )["count"]
        == 1
    )


@pytest.mark.parametrize("ledger", [(0,), (20, -20)])
def test_changeover_protects_explicit_and_corrected_zero(db, ledger):
    _, _, last = setup_run(db)
    for value in ledger:
        post(
            db,
            "progress",
            entries=[
                entry(last, value) if value else dict(entry(last, 0), mode="total")
            ],
        )
    assert not opportunity(db, [last])["option"]


@pytest.mark.parametrize("unmount", [False, True])
def test_shift_checks_uninterrupted_tool_with_next_line_already_current(
    db, monkeypatch, unmount
):
    now = [T + timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    a, b, c = order(db, qty=100), order(db, 2, qty=100), order(db, 3, qty=100)
    for oid in (a, b, c):
        assign(db, oid)
    post(db, "calendar", anchor="2026-01-03T08:00", daysOff=[])
    post(db, "publish", ids=[a, b, c])
    svc.execute(db, A, u, step(db, "up"))
    now[0] = T + timedelta(hours=10)
    report(db, a, 100)
    assert svc.board(db, A, True)["steps"]["1"]["currentId"] == b
    now[0] = T + timedelta(days=1)
    if unmount:
        svc.execute(db, A, u, step(db, "down"))
    assert svc.board(db, A)["shiftChecks"] == [
        {"id": b, "source": "交接", "machines": ["1"]}
    ]


@pytest.mark.parametrize("prior,change,wanted", [(100, 100, True), (300, 400, False)])
def test_shift_preserves_quantity_in_published_snapshot(
    db, monkeypatch, prior, change, wanted
):
    now = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    a = order(db, qty=300)
    assign(db, a)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    post(db, "publish", ids=[a])
    post(
        db, "progress", entries=[dict(entry(a, prior), day="2025-12-31", shift="夜班")]
    )
    now[0] = T + timedelta(hours=12)
    assert bool(svc.board(db, A)["shiftChecks"]) == wanted
    if wanted:
        post(db, "status", ids=[a], status="暂停")
    post(db, "order", id=a, values={"qty": change})
    assert bool(svc.board(db, A)["shiftChecks"]) == wanted


@pytest.mark.parametrize("qty,reason", [(None, "留空"), (0, "零需求")])
def test_warehouse_blank_or_zero_only_for_comparing_existing_bill(db, qty, reason):
    workbook = warehouse_list()
    sheet = workbook.active
    sheet["J3"] = "K"
    sheet["L2"] = qty
    with pytest.raises(HTTPException):
        svc.warehouse_preview(db, A, svc.read(db, A)[1], binary(workbook))
    sheet["L2"] = 120
    a, _ = svc.execute(db, A, u, warehouse_command(db, bills=["A"]), binary(workbook))[
        "ids"
    ]
    sheet["L2"] = qty
    raw = binary(workbook)
    review = compare_sheet(db, raw)
    assert not review["count"] and reason in review["items"][0]["reason"]
    assert review["items"][0]["new"][0]["qty"] == qty
    result = svc.execute(db, A, u, warehouse_command(db, bills=["C"]), raw)
    assert len(result["ids"]) == 1 and svc.read(db, A)[1]["orders"][a]["qty"] == 120
    with pytest.raises(HTTPException):
        compare_sheet(db, warehouse_sample({"qty": qty}))
    svc.execute(db, A, u, warehouse_command(db), warehouse_sample({}))
    assert (
        reason
        in compare_sheet(db, warehouse_sample({"qty": qty}))["items"][0]["reason"]
    )


@pytest.mark.parametrize("unmount", [False, True])
def test_shift_excludes_replaced_first_line_of_uninterrupted_mold(
    db, monkeypatch, unmount
):
    now = [T + timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    a, b = order(db, qty=100), order(db, 2, qty=100)
    assign(db, a)
    assign(db, b)
    post(db, "calendar", anchor="2026-01-03T08:00", daysOff=[])
    release = post(db, "publish", ids=[a, b])
    svc.execute(db, A, u, step(db, "up"))
    now[0] = T + timedelta(hours=10)
    report(db, a, 100)
    post(db, "publish", ids=[b], replaceRelease=release["version"])
    now[0] = T + timedelta(days=1)
    expected = [{"id": b, "source": "交接", "machines": ["1"]}]
    assert svc.board(db, A)["shiftChecks"] == expected
    if unmount:
        svc.execute(db, A, u, step(db, "down"))
    post(db, "order", id=a, values={"qty": 200})
    assert svc.board(db, A)["shiftChecks"] == expected


def test_shift_matches_initial_equipment_to_release_without_scan(db, monkeypatch):
    now = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    a, b = order(db), order(db, 2)
    station(db, tool="MX")
    assign(db, a)
    assign(db, b)
    post(db, "calendar", anchor="2026-01-03T08:00", daysOff=[])
    post(db, "publish", ids=[a, b])
    now[0] = T + timedelta(hours=12)
    assert svc.board(db, A, True)["steps"]["1"]["currentId"] == a
    expected = [{"id": a, "source": "发布", "machines": ["1"]}]
    assert svc.board(db, A)["shiftChecks"] == expected
    post(db, "machine", values={"id": "1", "limits": "改备注"})
    assert svc.board(db, A)["shiftChecks"] == expected
    now[0] += timedelta(minutes=1)
    svc.execute(db, A, u, step(db, "down"))
    assert svc.board(db, A)["shiftChecks"] == expected
    now[0] += timedelta(hours=24)
    assert svc.board(db, A)["shiftChecks"] == []


def test_initial_machine_added_after_end_does_not_backfill_shift(db, monkeypatch):
    now = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    a = order(db)
    station(db)
    assign(db, a)
    post(db, "calendar", anchor="2026-01-03T08:00", daysOff=[])
    post(db, "publish", ids=[a])
    now[0] = T + timedelta(hours=12)
    post(db, "machine", values={"id": "1", "tool": "MX"})
    assert svc.board(db, A)["shiftChecks"] == []


def _pace_run(
    db,
    monkeypatch,
    values=(800, 790, 800, 810, 800),
    *,
    due="2026-01-16",
    quantity=24000,
):
    now = [T - timedelta(hours=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    a = order(db, qty=quantity, target=2400, due=due)
    b = order(db, 2, qty=1200, color="红", due=due)
    station(db, tool="MX")
    assign(db, a)
    assign(db, b)
    post(db, "calendar", anchor=T.isoformat(), daysOff=["2026-01-03"])
    post(db, "publish", ids=[a, b])
    version = svc.board(db, A)["releases"]
    for i, n in zip((0, 1, 2, 3, 6), values, strict=False):
        start = T + timedelta(hours=i * 12)
        now[0] = start + timedelta(hours=12)
        if n is not None:
            post(
                db,
                "progress",
                entries=[
                    {
                        "id": a,
                        "day": start.date().isoformat(),
                        "shift": "白班" if not i % 2 else "夜班",
                        "qty": n,
                        "mode": "total",
                    }
                ],
            )
    return now, a, b, version


def test_pace_frozen_plan_actual_and_downstream_scenario(db, monkeypatch):
    now, a, b, v = _pace_run(db, monkeypatch)
    before = deepcopy(svc.read(db, A))
    floor = svc.board(db, A, True)
    board = svc.board(db, A)
    report = board["pace"]
    assert report["through"] == "2026-01-04T20:00:00" and report["release"] == v
    run = report["lines"][a]
    assert (run["planned"], run["actual"], run["median"]) == (6000, 4000, 800)
    assert [s["qty"] for s in run["samples"]] == [800, 790, 800, 810, 800]
    estimate = run["estimate"]
    assert estimate["warning"] and not estimate["afterRun"]
    assert (
        estimate["standardEnd"] == "2026-01-13T04:00:00"
        and estimate["standardLate"] == 0
    )
    assert estimate["end"] == "2026-01-17T08:00:00" and estimate["late"] == 4
    following = report["lines"][b]
    assert following["estimate"]["afterRun"] and following["estimate"]["warning"]
    assert following["estimate"]["end"] > "2026-01-17T20:00:00"
    assert "planned" not in following
    first = next(x for x in board["rows"] if x["id"] == a)
    assert first["slot"]["late"] == 0 and first["target"] == 2400
    assert (
        svc.read(db, A) == before
        and floor == svc.board(db, A, True)
        and "pace" not in floor
    )
    # A calendar edit and a new release *after* close cannot rewrite this shift.
    now[0] += timedelta(minutes=20)
    post(db, "calendar", anchor="", daysOff=[])
    post(db, "publish", ids=[a, b])
    fresh = svc.board(db, A)
    assert fresh["releases"] > v and fresh["pace"]["release"] == v
    assert fresh["pace"]["lines"][a] == run


@pytest.mark.parametrize(
    ("values", "reason", "plan"),
    [
        ((800, 800, None, 800, 800), "未登记", None),
        ((800, 800, 800, 800, None), "未登记", None),
        ((800, 800, 800, 800, 0), "未生产", 6000),
        ((800, 800, 0, 800, 800), "不足 3 班", 6000),
        ((800, 800), "不足 3 班", 2400),
        ((800, 50, 60, 800, 810), "波动较大", 6000),
    ],
)
def test_pace_unknown_is_not_a_delivery_warning(db, monkeypatch, values, reason, plan):
    _, a, b, _ = _pace_run(db, monkeypatch, values)
    info = svc.board(db, A)["pace"]["lines"]
    assert info[a].get("planned") == plan and reason in info[a]["reason"]
    assert "estimate" not in info[a] and b not in info


def test_pace_every_correction_replaces_the_same_shift_without_changing_the_plan(
    db, monkeypatch
):
    now, a, b, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(minutes=10)
    last = {"id": a, "day": "2026-01-04", "shift": "白班", "mode": "total"}
    post(db, "progress", entries=[dict(last, qty=0)])
    result = svc.board(db, A)["pace"]["lines"]
    assert result[a]["actual"] == 3200 and result[a]["planned"] == 6000
    assert "estimate" not in result[a] and b not in result
    post(db, "progress", entries=[dict(last, qty=880)])
    changes = svc.board(db, A)["pace"]["lines"][a]
    assert (changes["actual"], changes["median"], len(changes["samples"])) == (
        4080,
        800,
        5,
    )
    assert changes["samples"][-1]["qty"] == 880
    post(db, "progress", entries=[dict(last, qty=100, shift="夜班")])
    during = svc.board(db, A)["pace"]["lines"]
    assert during[a]["actual"] == 4080 and during[a]["planned"] == 6000
    assert (
        "本班" in during[a]["reason"]
        and "estimate" not in during[a]
        and b not in during
    )


@pytest.mark.parametrize(
    ("values", "median"),
    [
        ((1150, 1150, 1150), 1150),
        ((1250, 1250, 1250, 1250, 1180), 1250),
        ((810, 840, 820, 850), 830),
    ],
)
def test_pace_gaps_without_delivery_impact_do_not_create_alerts(
    db, monkeypatch, values, median
):
    _, a, b, _ = _pace_run(db, monkeypatch, values, due="2026-02-10")
    result = svc.board(db, A)["pace"]["lines"]
    assert result[a]["median"] == median
    assert (
        result[a]["actual"] == sum(values)
        and result[a]["actual"] != result[a]["planned"]
    )
    assert not result[a]["estimate"]["warning"] and b not in result


def test_pace_stale_anchor_cannot_manufacture_a_slowdown(db, monkeypatch):
    _, a, b, _ = _pace_run(db, monkeypatch, values=(1200,) * 5, due="2026-01-14")
    data = svc.board(db, A)
    result = data["pace"]["lines"]
    forecast = result[a]["estimate"]
    assert forecast["late"] == 1 and forecast["standardLate"] == 1
    assert not forecast["warning"] and b not in result


def test_pace_suppresses_an_alert_already_in_the_current_draft(db, monkeypatch):
    _, a, b, _ = _pace_run(db, monkeypatch)
    post(db, "calendar", anchor="2026-01-12T08:00", daysOff=[])
    result = svc.board(db, A)["pace"]["lines"]
    assert result[a]["estimate"]["late"] > result[a]["estimate"]["standardLate"]
    assert not result[a]["estimate"]["warning"] and b not in result


def test_pace_pause_and_restart_cannot_reuse_old_shifts(db, monkeypatch):
    now, a, b, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(minutes=10)
    stop_and_requeue(db, a)
    removed = svc.board(db, A)["pace"]["lines"]
    assert b not in removed and "estimate" not in removed.get(a, {})
    now[0] = T + timedelta(days=4)
    post(
        db,
        "progress",
        entries=[{"id": a, "day": "2026-01-04", "shift": "夜班", "qty": 770}],
    )
    result = svc.board(db, A)["pace"]["lines"]
    assert b not in result and "estimate" not in result.get(a, {})


def test_pace_never_samples_before_the_first_publish_or_across_factories(
    db, monkeypatch
):
    now = [T]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    a = order(db, qty=20000, target=2400, due="2026-01-16")
    station(db, tool="MX")
    assign(db, a)
    now[0] = T + timedelta(days=2, hours=1)
    post(
        db,
        "progress",
        entries=[
            {"id": a, "day": day, "shift": shift, "qty": 750}
            for day in ("2026-01-01", "2026-01-02")
            for shift in ("白班", "夜班")
        ],
    )
    assert svc.board(db, A)["pace"]["lines"] == {}
    post(db, "publish", ids=[a])
    report = svc.board(db, A)["pace"]
    assert report["release"] == 0 and report["lines"] == {}
    assert svc.board(db, B)["pace"]["lines"] == {}
    now[0] = T + timedelta(days=2, hours=12)
    post(
        db,
        "progress",
        entries=[{"id": a, "day": "2026-01-03", "shift": "白班", "qty": 700}],
    )
    data = svc.board(db, A)["pace"]["lines"][a]
    assert data["planned"] == 4100 and data["actual"] == 3700
    assert data["samples"] == [] and "estimate" not in data


def test_pace_remains_available_after_projected_finish_until_actual_completion(
    db, monkeypatch
):
    now, a, _, _ = _pace_run(db, monkeypatch, quantity=5400, due="2026-01-07")
    p = svc.board(db, A)["pace"]["lines"][a]
    assert p["planned"] == 5400 and p["actual"] == 4000
    assert not p["estimate"]["warning"] and p["estimate"]["late"] == 1
    now[0] += timedelta(minutes=10)
    post(db, "progress", entries=[{**entry(a, 1400), "day": "2026-01-04"}])
    board = svc.board(db, A)
    assert not board["pace"]["lines"]
    assert next(x for x in board["rows"] if x["id"] == a)["status"] == "已完工"


def test_pace_same_station_multi_task_is_not_a_whole_shift(db, monkeypatch):
    now, a, b, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(minutes=10)
    post(db, "progress", entries=[{**entry(b, 100), "day": "2026-01-04"}])
    report = svc.board(db, A)["pace"]
    assert report["lines"][a]["actual"] == 4000
    assert report["lines"][a]["samples"] == []
    assert "estimate" not in report["lines"][a]
    assert "estimate" not in report["lines"].get(b, {})


def test_pace_reissue_preserves_matching_shifts_and_plan_ignores_late_corrections(
    db, monkeypatch
):
    now, a, b, _ = _pace_run(db, monkeypatch, values=(800, 800, 800))
    # Reissue at the same stamp as a prior report. A further posting after
    # publication also shares the stamp, but changes only the real count.
    post(db, "calendar", anchor="", daysOff=["2026-01-03"])
    post(db, "publish", ids=[a, b])
    post(db, "progress", entries=[{**entry(a, 860), "mode": "total"}])
    now[0] += timedelta(hours=12)
    post(
        db,
        "progress",
        entries=[{**entry(a, 800), "day": "2026-01-02", "shift": "夜班"}],
    )
    board = svc.board(db, A)
    result = board["pace"]["lines"][a]
    assert board["pace"]["release"] == board["releases"]
    assert result["actual"] == 3260 and result["planned"] == 3600
    assert result["median"] == 800 and len(result["samples"]) == 4
    # Calendar changes do not retrospectively create work on a released holiday.
    now[0] += timedelta(days=1)
    post(db, "calendar", anchor="", daysOff=[])
    new = svc.board(db, A)["pace"]["lines"][a]
    assert new["planned"] == 3600 and new["samples"] == result["samples"]


def test_pace_api_board_only_rejects_other_scope_and_preserves_release(db, monkeypatch):
    _, a, b, _ = _pace_run(db, monkeypatch)
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    path = "/api/injection-center/huaxing"
    before = svc.board(db, A)
    response = client.get(path + "/board")
    assert (
        response.status_code == 200
        and response.headers["cache-control"] == "private, no-store"
    )
    assert set(response.json()["pace"]["lines"]) == {a, b}
    assert "pace" not in client.get(path + "/floor").json()
    assert "pace" not in client.get(path + "/revision").json()
    assert client.get(path.replace("huaxing", B) + "/board").status_code == 403
    assert svc.board(db, A) == before


def test_pace_uses_immutable_preparation_window_and_handles_old_anchor(db, monkeypatch):
    now = [T - timedelta(minutes=1)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    station(db)
    a = order(db, qty=24000, target=2400, due="2026-01-15", color="红")
    assign(db, a)
    post(db, "calendar", anchor=T.isoformat(), daysOff=[])
    post(db, "publish", ids=[a])
    now[0] = T + timedelta(hours=12)
    report(db, a, 920)
    data = svc.board(db, A)
    start = datetime.fromisoformat(data["published"][0]["start"])
    assert start > T
    line = data["pace"]["lines"][a]
    assert (
        line["planned"] == int((now[0] - start).total_seconds() * 2400 / 86400) < 1200
    )
    assert line["samples"] == []
    post(db, "publish", ids=[a])
    now[0] += timedelta(hours=12)
    post(db, "progress", entries=[{**entry(a, 900), "shift": "夜班"}])
    line = svc.board(db, A)["pace"]["lines"][a]
    assert "早于发布" in line["reason"] and "estimate" not in line


def test_pace_late_change_is_never_silently_merged_into_the_plan(db, monkeypatch):
    now, a, b, _ = _pace_run(db, monkeypatch, due="2026-01-14")
    before = svc.board(db, A)
    task = before["pace"]["lines"][a]
    assert task["estimate"]["late"] > task["estimate"]["standardLate"] > 0
    assert task["estimate"]["warning"]
    # Changing a due date can legitimately resolve only the follower's risk.
    now[0] += timedelta(minutes=30)
    post(db, "order", id=b, values={"due": "2026-02-13"})
    board = svc.board(db, A)
    assert board["published"] == before["published"]
    assert board["pace"]["lines"][a] == task and b not in board["pace"]["lines"]


def test_pace_includes_queue_wait_for_the_same_physical_tool_elsewhere(db, monkeypatch):
    now, a, _, _ = _pace_run(db, monkeypatch)
    now[0] += timedelta(minutes=10)
    station(db, mid="2")
    c = order(db, 3, qty=3600, due="2026-01-18")
    assign(db, c, mid="2")
    board = svc.board(db, A)
    later = board["pace"]["lines"][c]
    assert "actual" not in later and "samples" not in later
    assert later["estimate"]["warning"] and later["estimate"]["afterRun"]
    assert later["estimate"]["end"] > board["pace"]["lines"][a]["estimate"]["end"]
    assert c not in {x["id"] for x in board["published"]}


def test_pace_ignores_foreign_opening_and_linked_output(db, monkeypatch):
    _, a, b, _ = _pace_run(db, monkeypatch)
    data, shots, totals, pub = svc.planning_state(db, A, svc.read(db, A)[1])
    visible = svc.release_view(db, A, data, pub, totals)[0]
    shift = en.last_shift(data["_asOf"])
    slots = en.plan(data, totals, T)
    before = deepcopy(data)
    local = svc.pace.outlook(db, A, data, shots, totals, pub, visible, slots, shift)
    assert set(local["lines"]) == {a, b}
    assert data == before
    for source, period in ((A, "期初"), (B, "白班")):
        extra = SimpleNamespace(line=a, factory=source, shift=period, qty=4000)
        info = svc.pace.outlook(
            db, A, data, [*shots, extra], totals, pub, visible, slots, shift
        )
        assert not info["lines"]
    data["orders"][a]["linked"] = ["outside"]
    assert (
        svc.pace.outlook(db, A, data, shots, totals, pub, visible, slots, shift)[
            "lines"
        ]
        == {}
    )


def test_pace_no_guess_when_the_released_identity_changes(db, monkeypatch):
    _, a, _, _ = _pace_run(db, monkeypatch)
    data, shots, totals, pub = svc.planning_state(db, A, svc.read(db, A)[1])
    visible = svc.release_view(db, A, data, pub, totals)[0]
    shift = en.last_shift(data["_asOf"])
    for field, new in (
        ("material", "ABS"),
        ("color", "红色"),
        ("qty", 25000),
        ("powder", "T101"),
    ):
        changed = deepcopy(data)
        changed["orders"][a][field] = new
        info = svc.pace.outlook(
            db,
            A,
            changed,
            shots,
            totals,
            pub,
            visible,
            en.plan(changed, totals, T),
            shift,
        )
        assert "不一致" in info["lines"][a]["reason"]
        assert "estimate" not in info["lines"][a]


@pytest.mark.parametrize("correction", [False, True])
def test_pace_explicit_or_corrected_zero_does_not_hide_a_followers_delay(
    db, monkeypatch, correction
):
    now, a, b, _ = _pace_run(db, monkeypatch)
    original = svc.board(db, A)["pace"]["lines"]
    actual = {"id": b, "day": "2026-01-04", "shift": "白班", "mode": "total"}
    if correction:
        now[0] += timedelta(minutes=5)
        post(db, "progress", entries=[{**actual, "qty": 10}])
    now[0] += timedelta(minutes=10)
    post(db, "progress", entries=[{**actual, "qty": 0}])
    tracked = svc.board(db, A)["pace"]["lines"]
    assert tracked[a]["estimate"] == original[a]["estimate"]
    assert tracked[b]["estimate"] == original[b]["estimate"]
    assert tracked[b]["estimate"]["afterRun"] and tracked[b]["estimate"]["warning"]
    assert "median" not in tracked[b]


def test_pace_replaced_after_close_keeps_last_shift_comparison_without_publishing_a_forecast(
    db, monkeypatch
):
    now, a, b, v = _pace_run(db, monkeypatch)
    now[0] += timedelta(minutes=10)
    station(db, mid="2")
    c = order(db, 3, mold="MC", qty=1800, target=2400, due="2026-01-18")
    assign(db, c, mid="2")
    post(db, "calendar", anchor="", daysOff=[])
    post(db, "publish", ids=[c], replaceRelease=v)
    board = svc.board(db, A)
    assert board["releases"] > v and board["pace"]["release"] == v
    info = board["pace"]["lines"]
    assert (info[a]["planned"], info[a]["actual"]) == (6000, 4000)
    assert "estimate" not in info[a] and b not in info and c not in info
    assert [line["id"] for line in svc.board(db, A, True)["rows"]] == [c]
    now[0] += timedelta(hours=12)
    fresh = svc.board(db, A)["pace"]
    assert fresh["release"] == board["releases"]
    assert "planned" not in fresh["lines"].get(a, {})


def _pace_move_run(db, monkeypatch, factory=A, wheel_qty=3500, *, reopen=False):
    first = T + timedelta(hours=12)
    now = [first - timedelta(minutes=15)]
    monkeypatch.setattr(svc, "current", lambda: now[0])
    monkeypatch.setattr(svc, "business_now", lambda: now[0])
    ids = []
    shifts = [[] for _ in range(6)]
    for mid, name, mold, color, qty, target, due, amounts in (
        (
            "旧07",
            "外壳",
            "MX-2406",
            "红色",
            16000,
            3200,
            "2026-01-11",
            [1100, 1050, 1000, 1150, 1080, 1020],
        ),
        ("旧07", "电池盖", "MX-2573", "米白", 5400, 4200, "2026-01-12", []),
        (
            "新34",
            "手柄",
            "MX-2416",
            "蓝色",
            19500,
            3900,
            "2026-01-13",
            [1940, 1920, 1950, 1940, 1960, 1990],
        ),
        ("新34", "车轮座", "MX-2577", "米白", wheel_qty, 4200, "2026-01-16", []),
    ):
        oid = order(
            db,
            len(ids) + 1,
            factory,
            mold=mold,
            name=name,
            color=color,
            qty=qty,
            target=target,
            due=due,
        )
        if amounts:
            station(db, factory, mid, tool=mold, color=color)
        assign(db, oid, factory, mid)
        ids.append(oid)
        for j, n in enumerate(amounts):
            start = first + timedelta(hours=12 * j)
            shifts[j].append(
                {
                    "id": oid,
                    "qty": n,
                    "day": start.date().isoformat(),
                    "shift": "白班" if start.hour == 8 else "夜班",
                    "mode": "total",
                }
            )
    if reopen:
        prefix = order(
            db, 0, factory, mold="MX-2416", qty=10, color="蓝色", due="2026-01-12"
        )
        post(
            db,
            "move",
            factory,
            moves=[{"ids": [prefix], "before": ids[2], "machine": "新34"}],
        )
        ids.append(prefix)
        first_shift = {
            "id": prefix,
            "day": first.date().isoformat(),
            "shift": "夜班",
            "qty": 10,
            "mode": "total",
        }
        shifts[0].insert(0, first_shift)
    post(db, "calendar", factory, anchor=first.isoformat(), daysOff=[])
    post(db, "publish", factory, ids=ids)
    for j, entries in enumerate(shifts, 1):
        now[0] = first + timedelta(hours=12 * j)
        post(db, "progress", factory, entries=entries)
    now[0] += timedelta(minutes=15)
    post(db, "calendar", factory, anchor="", daysOff=[])
    if reopen:
        post(db, "progress", factory, entries=[{**first_shift, "qty": 9}])
    return now, *ids


def _pace_request(board, oid, *, undo=False):
    p = board["pace"]
    body = {
        "kind": "pace-undo" if undo else "pace-adopt",
        "key": uuid4().hex,
        "actor": u.id,
        "id": oid,
        "version": board["version"],
        "catalogVersion": board["catalogVersion"],
        "through": p["through"],
    }
    if not undo:
        body["suggestion"] = p["lines"][oid]["suggestion"]
    return body


@pytest.mark.parametrize("plant", en.PLANTS)
def test_board_deadlines_apply_only_to_current_plant_and_follow_draft(
    db, monkeypatch, plant
):
    now, shell, cover, _, _ = _pace_move_run(db, monkeypatch, plant)
    before = svc.read(db, plant)
    floor = svc.board(db, plant, True)
    board = svc.board(db, plant, actor_id=u.id)
    plan = board["deadlines"]
    assert plan["at"] == now[0].isoformat(timespec="minutes")
    assert plan["runs"]["旧07"] == {
        "id": shell,
        "count": 2,
        "limit": cover,
        "required": 1269,
        "median": 1050,
        "best": 1150,
    }
    assert plan["lines"][cover]["goal"] == "2026-01-12T23:56:24"
    assert plan["lines"][shell]["best"] == "2026-01-12T00:26:00"
    trial = plan["trials"][cover]
    assert trial["run"]["required"] == 1156 and trial["run"]["limit"] == shell
    assert trial["head"]["goal"] == "2026-01-11T23:55:00"
    assert trial["latest"] == "2026-01-08T15:41"
    assert trial["stock"] == "2026-01-12T02:35:48"
    assert "deadlines" not in floor and svc.read(db, plant) == before
    assert svc.board(db, B if plant != B else A)["deadlines"]["lines"] == {}
    svc.execute(db, plant, u, _pace_request(board, cover))
    updated = svc.board(db, plant, actor_id=u.id)
    assert updated["deadlines"]["runs"]["旧07"] == trial["run"]
    assert updated["deadlines"]["lines"][shell] == trial["head"]
    assert updated["deadlines"]["lines"][cover]["latest"] == trial["latest"]
    assert svc.board(db, plant, True) == floor
    assert next(r["target"] for r in updated["rows"] if r["id"] == shell) == 3200


@pytest.mark.parametrize(
    "off", [[], ["2026-01-05"], ["2026-01-06", "2026-01-07"], ["2026-01-09"]]
)
def test_reverse_queue_minimum_is_exact_with_fractional_prep_and_rest(
    db, monkeypatch, off
):
    now, shell, cover, _, _ = _pace_move_run(db, monkeypatch)
    post(db, "calendar", anchor="", daysOff=off)
    board = svc.board(db, A)
    result = board["deadlines"]
    rate = result["runs"]["旧07"]["required"]
    assert rate and rate >= 1269
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])
    for candidate in (rate, rate - 1):
        data["orders"][shell]["target"] = candidate * 2
        actual = en.plan(data, totals, now[0])
        assert any(actual[i]["late"] for i in (shell, cover)) == (candidate < rate)
        if candidate == rate:
            for oid in (shell, cover):
                assert result["lines"][oid]["goal"] == actual[oid]["stock"]
    # The last whole minute is feasible. The following one misses the date.
    t = datetime.fromisoformat(result["lines"][cover]["latest"])
    copy = {**data, "orders": {cover: data["orders"][cover]}}
    for dt in (0, 1):
        next_slot = en.plan(copy, totals, t + timedelta(minutes=dt))[cover]
        assert bool(next_slot["late"]) == bool(dt)


def test_deadline_trial_does_not_project_a_receiving_queue_with_a_loan(db, monkeypatch):
    _, shell, cover, handle, wheel = _pace_move_run(db, monkeypatch, B)
    remote = order(db, target=3600, due="2026-01-18")
    post(db, "accept", B, ref=send(db, remote))
    accepted = next(r for r in svc.board(db, B)["rows"] if r.get("loan"))
    assign(db, accepted["id"], B, "新34")
    board = svc.board(db, B)
    guidance = board["deadlines"]
    assert board["pace"]["lines"][cover]["suggestion"]["machine"] == "新34"
    assert guidance["runs"]["旧07"]["id"] == shell
    assert {handle, wheel, accepted["id"]}.isdisjoint(guidance["lines"])
    assert cover not in guidance["trials"]
    # Existing move checks still decide eligibility, not this optional forecast.
    svc.execute(db, B, u, _pace_request(board, cover))
    assert cover not in svc.board(db, B)["deadlines"]["lines"]


def test_deadline_trial_excludes_new_cross_machine_use_of_one_tool(db, monkeypatch):
    _, _, cover, _, _ = _pace_move_run(db, monkeypatch, wheel_qty=4500)
    other = order(
        db, 9, mold="MX-2573", qty=150, target=4200, due="2026-01-16", color="other"
    )
    post(db, "move", moves=[{"ids": [other], "machine": "旧07", "before": cover}])
    board = svc.board(db, A)
    assert board["pace"]["lines"][cover]["suggestion"]["machine"] == "新34"
    assert "旧07" in board["deadlines"]["runs"]
    assert cover not in board["deadlines"]["trials"]
    svc.execute(db, A, u, _pace_request(board, cover))
    updated = svc.board(db, A)["deadlines"]
    assert not updated["runs"] and not updated["lines"]


def test_deadlines_do_not_promote_uncertain_or_impossible_results(db, monkeypatch):
    now, shell, cover, handle, _ = _pace_move_run(db, monkeypatch)
    snap = svc.board(db, A)
    data, _, totals, _ = svc.planning_state(db, A, svc.read(db, A)[1])

    def guide(held=()):
        return deadlines.guidance(
            data, A, totals, en.plan(data, totals, now[0]), snap["pace"], now[0], held
        )

    assert "旧07" not in guide({"旧07"})["runs"]
    assert cover not in guide({"新34"})["trials"]
    with monkeypatch.context() as m:
        m.setitem(data["orders"][handle], "tool", data["orders"][cover]["tool"])
        assert not guide()["runs"]
    with monkeypatch.context() as m:
        m.setitem(data["orders"][cover], "due", None)
        assert "旧07" not in guide()["runs"]
    with monkeypatch.context() as m:
        m.setitem(data["orders"][cover], "due", "2026-01-06")
        result = guide()
        assert result["runs"]["旧07"]["required"] is None
        assert "goal" not in result["lines"][shell]
    with monkeypatch.context() as m:
        m.setitem(data["orders"][cover], "due", "0001-01-01")
        assert "旧07" not in guide()["runs"]
    snap["pace"]["lines"][shell].pop("median")
    assert "旧07" not in guide()["runs"]


@pytest.mark.parametrize("plant", en.PLANTS)
def test_pace_move_draft_only_replay_and_exact_undo(db, monkeypatch, plant):
    _, shell, cover, _, wheel = _pace_move_run(db, monkeypatch, plant)
    board = svc.board(db, plant, actor_id=u.id)
    initial = svc.read(db, plant)
    floor = svc.board(db, plant, True)
    info = board["pace"]["lines"]
    assert info[shell]["estimate"]["warning"] and "suggestion" not in info[shell]
    assert info[cover]["estimate"]["stock"][:10] == "2026-01-13"
    option = info[cover]["suggestion"]
    assert (
        option["machine"],
        option["after"],
        option["before"],
        option["stock"][:10],
    ) == ("新34", wheel, "", "2026-01-12")
    assert (option["setup"], option["saved"]) == (86.4, 36)
    assert svc.read(db, plant) == initial

    body = _pace_request(board, cover)
    result = svc.execute(db, plant, u, body)
    assert result["version"] == initial[0] + 1 and not result["replayed"]
    assert svc.execute(db, plant, u, body)["replayed"]
    after = svc.board(db, plant, actor_id=u.id)
    assert after["pace"]["adopted"] == {
        "id": cover,
        "from": "旧07",
        "machine": "新34",
        "stock": option["stock"],
    }
    assert "adopted" not in svc.board(db, plant, actor_id="other")["pace"]
    assert not after["pace"]["lines"].get(cover, {}).get("estimate", {}).get("warning")
    assert after["pace"]["lines"][shell]["estimate"] == info[shell]["estimate"]

    def others(b):
        return {r["id"]: r["slot"] for r in b["rows"] if r["id"] != cover}

    assert others(board) == others(after)
    assert board["published"] == after["published"] and board["shots"] == after["shots"]
    assert floor == svc.board(db, plant, True)
    undo = _pace_request(after, cover, undo=True)
    peer = SimpleNamespace(id="other", display_name="同事")
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, plant, peer, {**undo, "actor": peer.id})
    assert refused.value.status_code == 409
    assert svc.execute(db, plant, u, undo)["version"] == initial[0] + 2
    assert svc.execute(db, plant, u, undo)["replayed"]
    restored = svc.board(db, plant, actor_id=u.id)
    assert restored["pace"] == board["pace"] and restored["rows"] == board["rows"]
    assert svc.read(db, plant)[1] == initial[1]
    assert floor == svc.board(db, plant, True)


def test_pace_move_no_insert_that_steals_time_even_when_both_can_deliver(
    db, monkeypatch
):
    _, _, cover, _, wheel = _pace_move_run(db, monkeypatch, wheel_qty=9000)
    # Inserting before the wheel would meet BOTH due dates but change its hours.
    before = svc.board(db, A)
    line = before["pace"]["lines"][cover]
    assert line["estimate"]["warning"] and "suggestion" not in line
    slots = {r["id"]: r["slot"] for r in before["rows"]}
    post(db, "move", moves=[{"ids": [cover], "machine": "新34", "before": wheel}])
    after = {r["id"]: r["slot"] for r in svc.board(db, A)["rows"]}
    assert after[wheel]["late"] == after[cover]["late"] == 0
    assert after[wheel]["start"] > slots[wheel]["start"]


def test_pace_move_cannot_advance_the_old_follower_or_delay_a_third_machine(
    db, monkeypatch
):
    _, _, cover, _, _ = _pace_move_run(db, monkeypatch)
    extra = order(db, 6, mold="MX-A", qty=15000, target=2200, due="2026-01-24")
    assign(db, extra, mid="旧07")
    row = svc.board(db, A)["pace"]["lines"][cover]
    assert row["estimate"]["warning"] and "suggestion" not in row
    # A third machine is using the same physical mold in a narrower window.
    station(db, mid="03", available="2026-01-07T19:00:00")
    other = order(db, 5, mold="MX-2573", qty=100, due="2026-01-20", color="灰")
    assign(db, other, mid="03")
    assign(db, extra, mid="03")
    before = svc.board(db, A)
    row = before["pace"]["lines"][cover]
    assert row["estimate"]["warning"] and "suggestion" not in row
    assign(db, cover, mid="新34")

    def start(b):
        return next(r["slot"]["prepare"] for r in b["rows"] if r["id"] == other)

    assert start(svc.board(db, A)) > start(before)


@pytest.mark.parametrize(
    "reason",
    [
        "locked",
        "zero",
        "corrected",
        "mounted",
        "missing",
        "stopped",
        "rating",
        "incident",
        "pending",
        "shift",
    ],
)
def test_pace_move_no_silent_fallback_with_risky_line_or_station(
    db, monkeypatch, reason
):
    _, _, cover, handle, _ = _pace_move_run(db, monkeypatch)
    before = svc.board(db, A)
    offered = _pace_request(before, cover)
    if reason == "locked":
        post(db, "lock", ids=[cover])
    elif reason in ("zero", "corrected", "shift"):
        record = {
            "id": cover,
            "qty": 0,
            "day": "2026-01-02",
            "shift": "白班",
            "mode": "total",
        }
        if reason == "corrected":
            post(db, "progress", entries=[{**record, "qty": 100}])
        if reason == "shift":
            record.update(id=handle, qty=90, day="2026-01-04", shift="夜班")
        post(db, "progress", entries=[record])
    else:
        draft = db.get(Draft, A)
        data = deepcopy(draft.data)
        machine = data["machines"]["新34"]
        if reason == "mounted":
            data.setdefault("mounted", {})["新34"] = {"tool": "mx-2573", "line": cover}
        elif reason == "missing":
            data["orders"][cover]["material"] = ""
        elif reason == "incident":
            data["floorIssues"] = {"x": {"machine": "新34", "note": "停机待核"}}
        elif reason == "pending":
            machine["rating"] = ""
        elif reason == "rating":
            machine["rating"] = "12A"
        else:
            machine["stopped"] = True
        draft.data = data
        db.commit()
    b = svc.board(db, A)
    assert "suggestion" not in b["pace"]["lines"].get(cover, {})
    current = svc.read(db, A)
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, A, u, {**offered, "version": current[0]})
    assert refused.value.status_code == 409
    assert svc.read(db, A) == current


def test_pace_move_time_passes_and_shift_rollover_during_commit(db, monkeypatch):
    now, _, cover, _, _ = _pace_move_run(db, monkeypatch, wheel_qty=7000)
    before = svc.board(db, A)
    q = _pace_request(before, cover)
    initial = svc.read(db, A)
    now[0] += timedelta(hours=3)
    report = svc.board(db, A)["pace"]
    assert report["through"] == q["through"]
    assert report["lines"][cover]["estimate"]["warning"]
    assert "suggestion" not in report["lines"][cover]
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, A, u, q)
    assert refused.value.status_code == 409 and svc.read(db, A) == initial
    now[0] -= timedelta(hours=3)
    original = catalog.coordinate

    def advance(*args):
        original(*args)
        now[0] += timedelta(hours=12)

    with monkeypatch.context() as m:
        m.setattr(catalog, "coordinate", advance)
        with pytest.raises(HTTPException) as refused:
            svc.execute(db, A, u, q)
        assert refused.value.status_code == 409 and "交班" in str(refused.value.detail)
    assert svc.read(db, A) == initial
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, A, u, q)
    assert refused.value.status_code == 409 and svc.read(db, A) == initial


def test_pace_move_server_verifies_same_offer_actor_revision_and_master(
    db, monkeypatch
):
    _, _, cover, _, _ = _pace_move_run(db, monkeypatch)
    b = svc.board(db, A)
    q = _pace_request(b, cover)
    option = q["suggestion"]
    initial = svc.read(db, A)
    for altered in (
        {"id": "other"},
        {"through": "2026-01-02T08:00:00"},
        {"actor": "peer"},
        {"version": q["version"] - 1},
        {"suggestion": {}},
        *({"suggestion": {**option, k: "forged"}} for k in option),
        {"moves": []},
        {"ids": [cover]},
    ):
        with pytest.raises(HTTPException) as refused:
            svc.execute(db, A, u, {**q, **altered})
        assert refused.value.status_code == (
            422 if "moves" in altered or "ids" in altered else 409
        )
        assert svc.read(db, A) == initial
    post(db, "master", B, mold="MX-2406", values={"name": "外壳更新"})
    assert svc.read(db, A)[0] == initial[0]
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, A, u, q)
    assert (
        refused.value.status_code == 409 and catalog.revision(db) > q["catalogVersion"]
    )


@pytest.mark.parametrize("event", ["progress", "publish", "new_shift", "catalog"])
def test_pace_move_new_facts_or_publication_supersede_undo(db, monkeypatch, event):
    now, _, cover, handle, _ = _pace_move_run(db, monkeypatch)
    original = svc.board(db, A, True)
    q = _pace_request(svc.board(db, A), cover)
    svc.execute(db, A, u, q)
    saved = svc.board(db, A, actor_id=u.id)
    undo = _pace_request(saved, cover, undo=True)
    assert "adopted" in saved["pace"]
    if event == "progress":
        post(
            db,
            "progress",
            entries=[
                {
                    "id": handle,
                    "qty": 50,
                    "day": "2026-01-04",
                    "shift": "夜班",
                    "mode": "total",
                }
            ],
        )
    elif event == "publish":
        assert svc.board(db, A, True) == original
        post(db, "publish", ids=[r["id"] for r in saved["rows"]])
        floor = svc.board(db, A, True)
        assert floor["version"] > saved["version"]
        assert next(r["machine"] for r in floor["rows"] if r["id"] == cover) == "新34"
    elif event == "new_shift":
        now[0] += timedelta(hours=12)
    else:
        post(db, "master", B, mold="MX-2573", values={"name": "更新电池盖"})
    current = svc.board(db, A, actor_id=u.id)
    assert "adopted" not in current["pace"]
    for body in [
        undo,
        {
            **undo,
            "version": current["version"],
            "through": current["pace"]["through"],
            "catalogVersion": current["catalogVersion"],
        },
    ]:
        with pytest.raises(HTTPException) as refused:
            svc.execute(db, A, u, body)
        assert refused.value.status_code == 409
    assert svc.execute(db, A, u, q)["replayed"]
    assert svc.board(db, A, actor_id=u.id) == current


def test_pace_move_inside_idle_mold_gap_restores_sparse_ranks_and_cutoffs(
    db, monkeypatch
):
    _, shell, cover, _, _ = _pace_move_run(db, monkeypatch, wheel_qty=9000)
    for mid in ("A", "B"):
        station(db, mid=mid)
    lead = order(
        db, 5, mold="MC-X", qty=20000, target=4000, due="2026-01-23", color="红色"
    )
    delayed = order(
        db, 6, mold="MC-X", qty=14000, target=4000, due="2026-01-23", color="蓝色"
    )
    assign(db, lead, mid="A")
    assign(db, delayed, mid="B")
    draft = db.get(Draft, A)
    data = deepcopy(draft.data)
    for key, rank in ((shell, 8), (cover, 17), (delayed, 11)):
        data["orders"][key]["rank"] = rank
    data.setdefault("runAfter", {})[cover] = "2025-12-31T08:00:00"
    draft.data = data
    db.commit()
    before = svc.read(db, A)[1]
    b = svc.board(db, A)
    body = _pace_request(b, cover)
    assert body["suggestion"]["machine"] == "B"
    assert body["suggestion"]["before"] == delayed and not body["suggestion"]["after"]
    svc.execute(db, A, u, body)
    saved = svc.board(db, A, actor_id=u.id)

    def slot(board):
        return next(r["slot"] for r in board["rows"] if r["id"] == delayed)

    old, new = slot(b), slot(saved)
    assert new["idle"] < old["idle"] and new == {**old, "idle": new["idle"]}
    svc.execute(db, A, u, _pace_request(saved, cover, undo=True))
    assert svc.read(db, A)[1] == before
    assert svc.board(db, A) == b | {"version": b["version"] + 2}


def test_pace_move_api_history_only_shows_public_move_and_uses_existing_scope(
    db, monkeypatch
):
    _, _, cover, _, _ = _pace_move_run(db, monkeypatch)
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    prefix = "/api/injection-center/"
    path = prefix + A
    initial = client.get(path + "/board").json()
    body = _pace_request(initial, cover)
    assert client.post(prefix + B + "/actions", json=body).status_code == 403
    assert client.post(path + "/actions", json=body).status_code == 200
    assert client.post(path + "/actions", json=body).json()["replayed"]
    saved = client.get(path + "/board").json()
    assert saved["pace"]["adopted"]["id"] == cover
    assert "pace" not in client.get(path + "/floor").json()
    assert saved["published"] == initial["published"]
    assert "paceRestore" not in json.dumps(saved)

    def history():
        result = client.get(path + "/history/" + cover)
        assert result.status_code == 200 and "paceRestore" not in result.text
        log = result.json()["logs"][0]
        assert log["kind"] == "move" and log["details"]["ids"] == [cover]
        return log["details"]["pace"]

    assert history() == "adopt"
    assert (
        client.post(
            path + "/actions", json=_pace_request(saved, cover, undo=True)
        ).status_code
        == 200
    )
    assert (
        history() == "undo"
        and client.get(path + "/board").json()["rows"] == initial["rows"]
    )


def test_pace_move_conservative_arrival_at_midnight_and_recheck_as_clock_advances(
    db, monkeypatch
):
    now, _, cover, _, _ = _pace_move_run(db, monkeypatch, wheel_qty=3060)
    b = svc.board(db, A)
    q = _pace_request(b, cover)
    # At the close, 3 days after forecast completion would be Jan 11.
    # Fifteen minutes later, today's draft has already crossed midnight.
    assert q["suggestion"]["end"].startswith("2026-01-08T23:")
    assert q["suggestion"]["stock"] == "2026-01-12"
    svc.execute(db, A, u, q)
    saved = svc.board(db, A, actor_id=u.id)
    slot = next(r["slot"] for r in saved["rows"] if r["id"] == cover)
    assert slot["stock"].startswith("2026-01-12T00:") and not slot["late"]
    assert saved["pace"]["adopted"]["stock"] == "2026-01-12"
    now[0] += timedelta(hours=1)
    svc.execute(db, A, u, _pace_request(saved, cover, undo=True))
    assert svc.board(db, A)["pace"]["lines"][cover]["estimate"]["warning"]


def test_pace_move_rollback_when_stored_queue_no_longer_matches_trial(db, monkeypatch):
    _, shell, cover, _, _ = _pace_move_run(db, monkeypatch)
    before = svc.board(db, A)
    q = _pace_request(before, cover)
    original = svc.move

    def mismatch(data, *args, **kwargs):
        original(data, *args, **kwargs)
        data["orders"][shell]["qty"] += 500

    monkeypatch.setattr(svc, "move", mismatch)
    with pytest.raises(HTTPException) as refused:
        svc.execute(db, A, u, q)
    assert refused.value.status_code == 409
    assert svc.board(db, A) == before
    assert svc.board(db, A, actor_id=u.id)["pace"] == before["pace"]


def test_pace_move_deferred_release_protects_published_and_current_stations(
    db, monkeypatch
):
    _, _, cover, _, _, prefix = _pace_move_run(db, monkeypatch, reopen=True)
    original = svc._release_holds
    for mid in ("新34", "新35"):
        if mid == "新35":
            station(db, mid=mid)
            assign(db, prefix, mid=mid)
        b = svc.board(db, A)
        assert b["releaseHolds"] == [prefix]
        line = b["pace"]["lines"][cover]
        assert line["estimate"]["warning"] and "suggestion" not in line
        # Offer the same position as a client missing the release hold would.
        with monkeypatch.context() as m:

            def omit(*args, mid=mid):
                ids, stations = original(*args)
                assert mid in stations
                return ids, stations - {mid}

            m.setattr(svc, "_release_holds", omit)
            q = _pace_request(svc.board(db, A), cover)
            assert q["suggestion"]["machine"] == mid
        with pytest.raises(HTTPException) as refused:
            svc.execute(db, A, u, q)
        assert refused.value.status_code == 409
        assert svc.board(db, A) == b
    station(db, mid="新36")
    assert _pace_request(svc.board(db, A), cover)["suggestion"]["machine"] == "新36"


@pytest.mark.parametrize("crossing", ["late", "safe", "repeated"])
def test_pace_move_rechecks_in_same_shift_when_commit_crosses_minute(
    db, monkeypatch, crossing
):
    now, _, cover, _, _ = _pace_move_run(
        db, monkeypatch, wheel_qty=7000 if crossing == "late" else 3500
    )
    now[0] = datetime.fromisoformat("2026-01-04T21:39:59")
    before = svc.board(db, A)
    initial = svc.read(db, A)
    q = _pace_request(before, cover)
    assert q["suggestion"]["stock"] == "2026-01-12"
    original = catalog.coordinate
    calls = []

    def advance(*args):
        original(*args)
        calls.append(now[0])
        if len(calls) == 1 or crossing == "repeated":
            now[0] += timedelta(seconds=2 if len(calls) == 1 else 60)

    monkeypatch.setattr(catalog, "coordinate", advance)
    if crossing == "safe":
        saved = svc.execute(db, A, u, q)
        assert len(calls) == 2 and saved["version"] == before["version"] + 1
        assert svc.execute(db, A, u, q)["replayed"]
        after = svc.board(db, A, actor_id=u.id)
        assert after["releases"] == before["releases"]
        assert after["pace"]["adopted"]["id"] == cover
        assert not next(r["slot"]["late"] for r in after["rows"] if r["id"] == cover)
        svc.execute(db, A, u, _pace_request(after, cover, undo=True))
        assert svc.read(db, A)[1] == initial[1]
    else:
        with pytest.raises(HTTPException) as refused:
            svc.execute(db, A, u, q)
        assert refused.value.status_code == 409 and svc.read(db, A) == initial
        assert len(calls) == (1 if crossing == "late" else 2)
        if crossing == "late":
            assert "suggestion" not in svc.board(db, A)["pace"]["lines"][cover]
