"""Sales edits use the existing HTTP actions. Never rewrite a warehouse file or a purchase."""

import pytest
from fastapi import HTTPException

from test_carton_schedule_huakang_b import BASE, FACTORY, confirm, customer, row, start, summary, workbook
from test_carton_procurement_api import _order_payload
from test_molding_sample_api import login_as, make_client

LEDGER = "/api/customer-order-ledger/lines"


@pytest.fixture
def client(monkeypatch, tmp_path):
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")
    monkeypatch.setitem(auth.TEST_USER_SPECS, "b-sales", ("b-sales", "b-sales", "position_sales_business",
                                                         "huakang-b", "sales-business"))
    with make_client(monkeypatch) as session:
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(session, "admin")
        yield session


def line_for(client, code="AA", factory=FACTORY, reference="SO-A"):
    result = client.get(LEDGER, params=factory)
    assert result.status_code == 200, result.text
    return next(x for x in result.json()["items"] if x["customer_code"] == code
                and (not reference or x["reference_no"] == reference))


def act(client, line, method, factory=FACTORY, expected=200, **changes):
    result = client.post(f"{LEDGER}/{line['id']}/{method}", params=factory, json=dict(
        expected_revision=line["revision"], reason="模拟客户更正原订单", **changes))
    assert result.status_code == expected, result.text
    return result.json()


def purchase(batch, contract="A", number=5):
    return {**_order_payload(), **FACTORY, "customer_name": "Alpha", "customer_code": "AA",
            "contract_no": contract, "item_no": "ROOT-X", "customer_po": "PO-" + contract,
            "product_order_quantity": "60", "customer_due_date": "2026-12-10",
            "schedule_source": {"batch_id": batch, "source_sheet": "ITEM表", "source_row": number}}


def test_reupload_edit_undo_and_replay(client, monkeypatch):
    customer(client, "AA", "Alpha")
    customer(client, "BB", "Beta")
    first = workbook([row("Alpha", "A"), row("Beta", "A")])
    # Warehouse-first, then business adopts the exact same evidence.
    confirm(client, *start(client, first))
    login_as(client, "b-sales")
    confirm(client, *start(client, first, "business"))
    other = line_for(client, "BB")
    act(client, other, "amend", quantity="66", requested_ship_date="2026-12-10")
    second = workbook([row("Alpha", "A", quantity=90)])
    job = start(client, second, "business")
    receipt = confirm(client, *job)
    assert receipt["preview"]["ledger"]["updated"] == 1
    batch = receipt["batches"][0]["batch_id"]
    orig = line_for(client)
    changed = act(client, orig, "amend", quantity="120", requested_ship_date="2026-12-25", note="内部备注不下传")
    act(client, orig, "cancel", expected=409)
    confirm(client, *job, expected=409)  # The stale confirmation cannot overwrite a newer edit.
    assert confirm(client, *start(client, second, "business"))["batches"][0]["duplicate"]
    login_as(client, "admin")
    items = summary(client)["items"]
    assert len(items) == 2
    assert sorted(x["quantity"] for x in items) == [66, 120]
    active = next(x for x in items if x["quantity"] == 120)
    assert active["customer_due_date"] == "2026-12-25"
    assert not active.get("inspection_window")
    assert "内部备注不下传" not in str(active)
    assert client.post(BASE + "/orders", json=purchase(batch)).status_code == 409
    identical = list(row("Alpha", "A", quantity=120))
    identical[10] = "2026-12-25T00:00:00+00:00"
    confirm(client, *start(client, workbook([identical]), "warehouse", day="2026-12-04"))
    stale_qty = [*identical]
    stale_qty[7] = 60
    confirm(client, *start(client, workbook([stale_qty]), "warehouse", day="2026-12-05"), expected=409)
    cancelled = act(client, changed, "cancel")
    assert not any(x["can_order"] and x["quantity"] == 120 for x in summary(client)["items"])
    assert client.post(BASE + "/orders", json=purchase(active["batch_id"])).status_code == 409
    report = workbook([], cancelled=[row("Alpha", "A", kind="取消单", quantity=120)])
    confirm(client, *start(client, report, "warehouse", day="2026-12-04"))
    # A new export with different bytes must not resurrect the cancelled demand.
    stale = workbook([row("Alpha", "A", quantity=96)])
    confirm(client, *start(client, stale, "warehouse", day="2026-12-05"), expected=409)
    confirm(client, *start(client, stale, "business", day="2026-12-05"), expected=409)
    restored = act(client, cancelled, "restore", confirmed=True)
    live = next(x for x in summary(client)["items"] if x["quantity"] == 120)
    assert live["can_order"] and live["batch_id"] != active["batch_id"]
    from app.db import SessionLocal
    from app.services.carton_dashboard import read_alerts
    with SessionLocal() as db:
        assert not any("CANCELLED" in x["kind"] for x in read_alerts(db, "huakang-b")[3])
    from app.services import carton_import_batches
    def fail(*args, **kwargs):
        raise HTTPException(409, "模拟一次仓库写入失败")
    monkeypatch.setattr(carton_import_batches, "create_import_batch", fail)
    act(client, restored, "cancel", expected=409)
    assert line_for(client)["revision"] == restored["revision"]
    assert next(x for x in summary(client)["items"] if x["quantity"] == 120)["can_order"]


def test_revoked_session_under_lock_cannot_change_demand(client, monkeypatch):
    from app.services import carton_special_requests
    from app.models.auth import AuthSession
    from sqlalchemy import update

    customer(client, "AA", "Alpha")
    confirm(client, *start(client, workbook([row("Alpha", "A")]), "business"))
    original = line_for(client)
    lock = carton_special_requests.locked_actor

    def revoke(db, actor, factory):
        user = lock(db, actor, factory)
        db.execute(update(AuthSession).values(status="revoked"))
        return user

    with monkeypatch.context() as local:
        local.setattr(carton_special_requests, "locked_actor", revoke)
        act(client, original, "cancel", expected=401)
    assert line_for(client)["revision"] == original["revision"]
    assert summary(client)["items"][0]["can_order"]


def test_restore_unknown_quantity_never_invents_a_count():
    from app.services.carton_ledger_corrections import _correct
    from types import SimpleNamespace
    line = SimpleNamespace(status="active", quantity=None, data={})
    restored = _correct(dict(quantity=60, carton_count="10"), line, ("cancelled", None, ""), True)
    assert restored["quantity"] is None and restored["carton_count"] == ""


@pytest.mark.parametrize("via_withdrawal", [False, True])
def test_held_cancellation_never_reopens_from_warehouse(client, via_withdrawal, monkeypatch):
    import test_molding_sample_api as auth
    monkeypatch.setitem(auth.TEST_USER_SPECS, "b-chief", ("b-chief", "模拟主管", "position_warehouse_supervisor",
                                                         "huakang-b", "pmc-warehouse"))
    import json
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonImportBatch
    from test_carton_schedule_huakang_b import jp_report
    from test_carton_schedule_final_closure import preview_request
    customer(client, "JP", "JP")
    first = confirm(client, *start(client, jp_report(), "business"))["batches"][0]["batch_id"]
    # Reproduce a direct business batch saved before per-row links existed.
    with SessionLocal() as db:
        batch = db.get(CartonImportBatch, first)
        data = json.loads(batch.parse_summary_json)
        for row in data["rows"]:
            row.pop("ledger_link", None)
        batch.parse_summary_json = json.dumps(data, ensure_ascii=False)
        db.commit()
    if via_withdrawal:
        login_as(client, "b-chief")
    origin = "warehouse" if via_withdrawal else "business"
    changed = confirm(client, *start(client, jp_report(changed=True), origin, day="2026-12-15"))
    held = {"id": changed["batches"][0]["batch_id"], **FACTORY}
    def split():
        return next(x for x in summary(client)["items"] if x["contract_no"] == "SPLIT")

    assert not split()["can_order"]
    login_as(client, "admin")
    cancelled = act(client, line_for(client, "JP", reference="SPLIT"), "cancel")
    from app.services.carton_ledger_corrections import conflicts_with_hkb_ledger
    with SessionLocal() as db:
        candidate = next(x for x in data["rows"] if x["contract_no"] == "SPLIT")
        generic = {k: v for k, v in candidate.items() if k != "huakang_b"}
        assert conflicts_with_hkb_ledger(db, [generic])
        assert conflicts_with_hkb_ledger(db, [dict(candidate, customer_po="ANOTHER-PO")])
        assert not conflicts_with_hkb_ledger(db, [dict(generic, source_reference="OTHER-SO")])
    if via_withdrawal:
        login_as(client, "b-chief")
        preview, payload = preview_request(client, held)
        assert any("业务台账" in reason for reason in preview["blockers"])
        result = client.post(f"{BASE}/imports/{held['id']}/undo", json=payload)
        assert result.status_code == 409, result.text[:120]
    else:
        before = summary(client)["items"]
        source = jp_report(restored=True)
        confirm(client, *start(client, source, "warehouse", day="2026-12-16"), expected=409)
        assert summary(client)["items"] == before
    assert not split()["can_order"]
    login_as(client, "admin")
    act(client, cancelled, "restore", confirmed=True)
    if via_withdrawal:
        login_as(client, "b-chief")
        preview, payload = preview_request(client, held)
        assert not preview["blockers"], preview["blockers"]
        assert client.post(f"{BASE}/imports/{held['id']}/undo", json=payload).status_code == 200
    else:
        confirm(client, *start(client, source, "warehouse", day="2026-12-16"))
    assert split()["can_order"]


def test_first_business_version_rejects_warehouse_po_switch(client):
    customer(client, "AA", "Alpha")
    confirm(client, *start(client, workbook([row("Alpha", "A")]), "business"))
    changed = list(row("Alpha", "A"))
    changed[4] = "ANOTHER-PO"
    replacement = workbook([changed, row("Alpha", "B")])
    job, preview = start(client, replacement, day="2026-12-04")
    from test_carton_schedule_huakang_b import B
    response = client.post(f"{B}/jobs/{job}/confirm", params=FACTORY,
                           json={"fingerprint": preview["fingerprint"], "overrides": {}})
    act(client, line_for(client), "cancel")
    assert not any(x["can_order"] and x["contract_no"] == "A" for x in summary(client)["items"]), response.status_code
    assert response.status_code == 409
    assert not any(x["contract_no"] == "B" for x in summary(client)["items"])


def test_adopted_warehouse_row_survives_later_backfill(client):
    from app.db import SessionLocal
    from app.services.carton_dashboard import read_alerts
    customer(client, "AA", "Alpha")
    first = workbook([row("Alpha", "A")])
    confirm(client, *start(client, first))
    confirm(client, *start(client, first, "business"))
    def backfill(code, day):
        source = workbook([row("Alpha", "A"), row("Alpha", code)])
        confirm(client, *start(client, source, "warehouse", day=day))

    backfill("B", "2026-12-04")
    cancelled = act(client, line_for(client), "cancel")
    assert not any(x["can_order"] and x["contract_no"] == "A" for x in summary(client)["items"])
    act(client, cancelled, "restore", confirmed=True)
    backfill("C", "2026-12-05")
    with SessionLocal() as db:
        assert not any("CANCELLED" in a["kind"] and a["status"] == "OPEN"
                       for a in read_alerts(db, "huakang-b")[3])


def test_existing_purchase_and_pending_submission(client):
    customer(client, "AA", "Alpha")
    batch = confirm(client, *start(client, workbook([row("Alpha", "A"), row("Alpha", "B")]),
                                   "business"))["batches"][0]["batch_id"]
    def submit(order):
        return client.post(f"{BASE}/orders/{order['order_no']}/submit-supplier",
                           json={**FACTORY, "expected_revision": order["revision"]})
    a, b = [client.post(BASE + "/orders", json=purchase(batch, c, n)).json() for c, n in (("A", 5), ("B", 6))]
    assert submit(a).status_code == 200
    original = client.get(BASE + "/orders", params=FACTORY).json()["items"]
    changed = act(client, line_for(client), "amend", quantity="90", requested_ship_date="2026-12-10")
    item = next(x for x in summary(client)["items"] if x["contract_no"] == "A")
    assert item["queue"] == "ATTENTION" and not item["can_order"] and item["quantity"] == 90
    cancelled = act(client, changed, "cancel")
    draft = act(client, line_for(client, reference="SO-B"), "amend", quantity="75",
                requested_ship_date="2026-12-10")
    assert submit(b).status_code == 409
    act(client, draft, "cancel")
    assert submit(b).status_code == 409
    act(client, cancelled, "restore", confirmed=True)
    item = next(x for x in summary(client)["items"] if x["contract_no"] == "A")
    assert not item["can_order"]
    def facts(items):
        return sorted((x["id"], x["revision"], x["status"], x["product_order_quantity"]) for x in items)
    assert facts(client.get(BASE + "/orders", params=FACTORY).json()["items"]) == facts(original)


@pytest.mark.parametrize("conflicting", [False, True])
def test_other_factory_formal_report(client, conflicting):
    from test_customer_order_goliath import european_po, template
    files = [("po_files", ("po.pdf", european_po())), ("schedule_file", ("schedule.xlsx", template()))]
    factory = {"factory_id": "huadeng"}
    data = dict(**factory, received_date="2026-09-07")
    preview = client.post("/api/customer-orders/goliath/preview-batch", data=data, files=files)
    response = client.post("/api/customer-order-ledger/imports/goliath", files=files, data={
        **data, "confirmed": "true", "preview_fingerprint": preview.json()["preview_fingerprint"]})
    assert response.status_code == 200, response.text
    assert response.json()["warehouse_sync"]["status"] == "SUCCESS"
    def live():
        return next(x for x in client.get(BASE + "/schedule-summary", params=factory).json()["items"]
                    if x["contract_no"] == "T_10130-PEU25_00642")
    line = line_for(client, "goliath", factory, None)
    assert live()["quantity"] == 30000
    if conflicting:
        from app.db import SessionLocal
        from app.models.customer_order_ledger import OrderLedgerLine
        with SessionLocal() as db:
            original = db.get(OrderLedgerLine, line["id"])
            values = {c.name: getattr(original, c.name) for c in OrderLedgerLine.__table__.columns}
            variant = OrderLedgerLine(**dict(values, id="variant", identity_key="other-source", quantity=30001))
            db.add(variant)
            db.commit()
        before = live()["batch_id"]
        act(client, dict(line, id="variant"), "cancel", factory)
        assert live()["batch_id"] == before
        return
    lookup = {**factory, "customer_code": live()["customer_code"]}
    original = client.get(BASE + "/schedule-summary/original", params=lookup)
    assert original.status_code == 200
    edit = act(client, line, "amend", factory, quantity="27000", requested_ship_date="2026-12-31")
    assert live()["quantity"] == 27000, (line["data"], live())
    cancelled = act(client, edit, "cancel", factory)
    assert not live()["can_order"]
    again = client.get(BASE + "/schedule-summary/original", params=lookup)
    assert again.status_code == 200 and again.content == original.content
    from test_customer_order_carton_schedule import upload
    from io import BytesIO
    from openpyxl import load_workbook
    book = load_workbook(BytesIO(original.content))
    target = next(cell for sheet in book for cells in sheet for cell in cells if cell.value == 30000)
    target.value = 30001
    output = BytesIO()
    book.save(output)
    retry = upload(client, output.getvalue(), factory="huadeng", customer="goliath")
    assert retry.status_code == 409, retry.text
    assert not live()["can_order"]
    act(client, cancelled, "restore", factory, confirmed=True)
    assert live()["quantity"] == 27000 and live()["customer_due_date"] == "2026-12-31"
    assert not summary(client)["items"]


def test_packing_and_cleared_date_block_stale_drafts_but_not_new_ones(client):
    customer(client, "AA", "Alpha")
    initial = workbook([row("Alpha", code) for code in ("A", "B", "C")])
    start_batch = confirm(client, *start(client, initial, "business"))["batches"][0]["batch_id"]
    def create(batch, code, n):
        response = client.post(BASE + "/orders", json=purchase(batch, code, n))
        assert response.status_code == 201, response.text
        return response.json()
    a = create(start_batch, "A", 5)
    b = create(start_batch, "B", 6)
    updated = []
    for code in ("A", "C"):
        item = list(row("Alpha", code))
        item[8] = 12
        updated.append(item)
    changed = confirm(client, *start(client, workbook(updated), "business"))["batches"][0]["batch_id"]
    act(client, line_for(client, reference="SO-B"), "amend", quantity="60", requested_ship_date="")
    c = create(changed, "C", 6)
    def submit(order):
        return client.post(f"{BASE}/orders/{order['order_no']}/submit-supplier",
                           json={**FACTORY, "expected_revision": order["revision"]})
    for old in (a, b):
        response = submit(old)
        assert response.status_code == 409 and "草稿" in response.text, response.text
    combined = client.post(BASE + "/orders/bulk-submit-supplier", json={**FACTORY, "items": [
        dict(order_no=o["order_no"], expected_revision=o["revision"]) for o in (c, a)]})
    assert combined.status_code == 409 and "草稿" in combined.text, combined.text
    assert submit(c).status_code == 200
