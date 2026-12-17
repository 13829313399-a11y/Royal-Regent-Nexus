"""Synthetic fixtures only. Browser trials and real-workbook reconciliation are separate."""

from copy import deepcopy
from datetime import datetime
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
from app.services.auth import get_current_user
from app.services.injection_center import engine as en
from app.services.injection_center import excel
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
    id="trial", display_name="登记员", username="tester", factory_scopes=(A,)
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


def order(db, number=1, plant=A, **values):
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


def test_aging_machine_and_missing_time(db):
    station(db)
    oid = order(db, rating="10A")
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
        rating="10A",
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
    return svc.receipts(db, A)[0]["id"]


def test_handoff_one_mold_and_closed_receiver_scope(db):
    station(db)
    station(db, B)
    one = order(db, mold="mx")
    other = order(db, 2)
    assign(db, one)
    assign(db, other)
    report(db, one, 30)
    post(db, "publish", ids=[one, other])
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
    report(db, loan, 220, B)
    assert svc.board(db, A)["rows"][0]["done"] == 250
    post(db, "return", B, ref=ref)
    post(db, "arrive", ref=ref)
    assert not svc.board(db, A, True)["rows"]
    assign(db, one)
    report(db, one, 50)
    assert svc.board(db, B)["rows"][0]["done"] == 250
    with pytest.raises(HTTPException):
        post(db, "archive", ids=[one])
    post(db, "receive", ref=ref, index=0, qty=800)
    post(db, "archive", ids=[one])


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
    v, d = svc.read(db, A)
    shots, totals = svc.journal(db, d)
    book = excel.export_standard(A, v, d, shots, totals, T, [])
    assert excel.preview_standard(d, book, A, v)["rows"] == []
    wb = load_workbook(BytesIO(book))
    assert wb.active["M2"].value == "=K2-L2"
    wb.active["M2"] = 1234
    wb["班次明细"]["D2"] = 500000
    wb.active["N2"] = 600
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
    assert r["left"] == 100 and r["target"] == 600
    with pytest.raises(HTTPException):
        excel.preview_standard(d, raw, A, v + 1)


def test_actor_and_plant_scope(db):
    AuthAuditLog.__table__.create(db.get_bind())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: u
    client = TestClient(app)
    assert client.get("/api/injection-center/huaxing/board").status_code == 200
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


def test_warehouse_text_number_choices_and_dedup(db):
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
        values={"rating": "14A两边抽芯", "material": "ABS", "price": 0.15},
    )
    preview = excel.preview_warehouse(db, A, en.blank(), raw)
    assert all(
        row["coreRequirement"] == REQUIRED and row["rating"] == "14A"
        for row in preview["rows"]
    )
    assert len(preview["rows"]) == 2 and preview["rows"][0]["conflicts"] == {
        "material": ["ABS"]
    }
    p = {"version": 1, "key": "import-key", "kind": "import", "type": "warehouse"}
    with pytest.raises(HTTPException):
        svc.execute(db, A, u, p, raw)
    p["choices"] = {"4.material": -1, "5.material": 0}
    svc.execute(db, A, u, p, raw)
    assert svc.execute(db, A, u, p, raw)["replayed"]
    rows = svc.board(db, A)["rows"]
    assert [r["material"] for r in rows] == ["PP", "ABS"]
    assert all(
        r["coreRequirement"] == REQUIRED and "14A两边抽芯" in r["coreEvidence"]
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


def test_report_preview_replans_downstream_without_writes(db):
    station(db)
    first, second = order(db), order(db, 2)
    assign(db, first)
    assign(db, second)
    post(db, "status", ids=[first], status="生产中")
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
    assert result[first]["kg"] == 0.505 and result[first]["value"] == 20.0
    assert result[second]["slot"]["end"] < before["rows"][1]["slot"]["end"]
    db.commit()
    assert not svc.board(db, A)["shots"]
    assert svc.board(db, A)["version"] == before["version"]
    report(db, first, 300)
    post(db, "status", ids=[second], status="生产中")


@pytest.mark.parametrize(
    ("need", "capability", "expected"),
    [
        (REQUIRED, True, "可接"),
        (REQUIRED, False, "不可接"),
        (REQUIRED, None, "待核"),
        (NOT_REQUIRED, True, "可接"),
        (NOT_REQUIRED, False, "可接"),
        (NOT_REQUIRED, None, "可接"),
        (UNKNOWN, True, "可接"),
        (UNKNOWN, False, "待核"),
        (UNKNOWN, None, "待核"),
    ],
)
def test_approved_mold_still_needs_core_check(db, need, capability, expected):
    station(db, core=capability)
    oid = order(db)
    if need != UNKNOWN:
        post(db, "master", mold="mx", values={"coreRequirement": need})
    v, data = svc.read(db, A)
    r = data["orders"][oid]
    assert r["coreRequirement"] == need
    assert en.fit(data, r, data["machines"]["1"])["level"] == expected
    assert bool(en.trial(deepcopy(data), {}, T, [oid])["moves"]) == (expected == "可接")
    if expected == "不可接":
        with pytest.raises(HTTPException, match="机台无抽芯功能"):
            assign(db, oid)
        assert svc.read(db, A)[0] == v
        return
    assign(db, oid)
    if expected == "待核":
        with pytest.raises(HTTPException, match="抽芯"):
            post(db, "publish", ids=[oid])
        with pytest.raises(HTTPException):
            post(db, "status", ids=[oid], status="生产中")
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
    assert svc.board(db, B)["rows"][0]["coreRequirement"] == UNKNOWN
    post(db, "master", mold="MX", values={"coreRequirement": UNKNOWN})
    assert svc.board(db, A)["rows"][0]["coreEvidence"].startswith("人工设为待核")
    assert svc.board(db, A, True)["held"] == ["1"]
    assert all(r["slot"]["level"] == "待核" for r in svc.board(db, A)["rows"])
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
    post(db, "master", mold="MX", values={"rating": "14A抽芯"})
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
    post(db, "master", mold="MX", values={"rating": "14A抽芯"})
    mine = order(db)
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
    post(db, "master", mold="MX", values={"coreRequirement": NOT_REQUIRED})
    mine = order(db)
    ref = send(db, mine)
    post(db, "accept", B, ref=ref)
    loan = svc.board(db, B)["rows"][0]
    assert loan["coreRequirement"] == NOT_REQUIRED
    assign(db, loan["id"], B)
    post(db, "publish", B, ids=[loan["id"]])
    post(db, "master", mold="MX", values={"coreRequirement": REQUIRED})
    post(db, "master", B, mold="MX", values={"coreRequirement": NOT_REQUIRED})
    assert svc.board(db, B)["rows"][0]["slot"]["level"] == "不可接"
    assert svc.board(db, B, True)["held"] == ["1"]
    assert not svc.board(db, B)["rows"][0].get("price")
