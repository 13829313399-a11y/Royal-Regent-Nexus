"""Confirmation adds a PO detail once to the business workbook; no live databases."""
from functools import lru_cache
from io import BytesIO
import json

from openpyxl import load_workbook
from openpyxl.comments import Comment

from test_buzzbee_workbook_collaboration import accounts, book, ok, patch, edit, upload, simultaneous, BASE, FACTORY, ITEMS
from test_customer_order_huaxing_unified import template, data
from test_customer_order_buzzbee import build_wmu_po


def source(lane="water"):
    wb = template()
    ws = wb[ITEMS[lane]]
    ws["D4"], ws["F4"], ws["G4"], ws["H4"] = "OLD", "PO-HIST", "WMU", "11019"
    summary = wb["接单表"]
    summary["J5"] = 2
    summary["P8"], summary["Q8"] = "接单金额合计", "=SUM(Q4:Q5)"
    summary["C15"] = "历史行"
    summary["C15"].comment = Comment("保留原备注", "测试")
    extra = wb.create_sheet("附页")
    extra["B3"] = "='接单表'!C15"
    return data(wb)


stable_po = lru_cache(maxsize=1)(build_wmu_po)


def form_files(content):
    return [("po_files", ("WMU.xlsx", stable_po())), ("schedule_file", ("BuzzBee.xlsx", content))]


def preview(client, content):
    return ok(client.post("/api/customer-orders/buzzbee/preview-batch",
        data={**FACTORY,"received_date":"2026-11-15"}, files=form_files(content)))


def save(client, content, parsed, **form):
    return client.post("/api/customer-order-ledger/imports/buzzbee",
        data={**FACTORY, "received_date":"2026-11-15", "confirmed":"true",
              "preview_fingerprint":parsed["preview_fingerprint"], **form}, files=form_files(content))


def test_actual_confirm_and_concurrent_retry_add_every_po_once(accounts, monkeypatch, tmp_path):
    from app.services import customer_order_jobs
    monkeypatch.setattr(customer_order_jobs, 'LOCK_PATH', tmp_path/'confirm-worker.lock')
    alice, bob = accounts("confirm_alice"), accounts("confirm_bob")
    content = source()
    ok(upload(alice, content))
    parsed = preview(alice, content)
    assert len(parsed["rows"]) > 1
    assert all(r["item_sheet_name"] == ITEMS["water"] for r in parsed["rows"])
    n = len(parsed["rows"])
    before = {s:book(alice,s)["total"] for s in ("order","review",*ITEMS)}
    assert save(alice, content, parsed, confirmed="false").status_code == 400
    assert save(alice, content, parsed, preview_fingerprint="stale").status_code == 409
    assert ok(save(alice, content, parsed, source_kind="supplementary"))["created_count"] == n
    assert book(alice, "order")["total"] == before["order"]
    responses = simultaneous(lambda:save(alice, content, parsed), lambda:save(bob, content, parsed))
    assert any(r.status_code == 200 for r in responses)
    # The normal file worker admits one large Excel job at a time. Retrying
    # its explicit backpressure must observe the first committed projection.
    results = [ok(save(bob, content, parsed) if r.status_code == 429 else r)["schedule_sync"] for r in responses]
    assert sorted(r["added"] for r in results) == [0, 3*n]
    assert not any(r["pending"] for r in results)
    for s, total in before.items():
        assert book(alice,s)["total"] == total + (n if s in ("order","review","water") else 0)
    po = parsed["rows"][0]["po_no"]
    def read(s):
        return next(r for r in book(alice,s)["rows"] if r["values"].get("po_no") == po)
    ok(patch(alice, [edit(read("order"), "order", "quantity", "700")]))
    assert read("review")["values"]["quantity"] == read("water")["values"]["quantity"] == "700"
    assert ok(save(bob, content, parsed))["schedule_sync"]["added"] == 0
    assert read("order")["values"]["quantity"] == "700"
    response = alice.get(BASE + "/export", params=FACTORY)
    assert response.status_code == 200, response.text
    saved = load_workbook(BytesIO(response.content))
    assert saved["接单表"][f"C{15+n}"].comment.text == "保留原备注"
    assert saved["附页"]["B3"].value == f"='接单表'!C{15+n}"
    assert saved["接单表"][f"Q{8+n}"].value == f"=SUM(Q4:Q{7+n})"
    assert saved["接单表"][f"J{read('order')['position']}"].value == 700
    assert saved["接单表"][f"E{read('order')['position']}"].value == po
    assert sum(c.value == po for c in saved["接单表"]["E"]) == 1
    for s in ("order", "review", "water"):
        assert read(s)["linked"]
    report = ok(upload(alice, response.content))
    assert not report["unmatched"] and not report["conflicts"]
    assert book(alice,"order")["total"] == before["order"] + n


def test_unmapped_sku_can_be_completed_later_without_readding_summaries(accounts, monkeypatch, tmp_path):
    from app.services import customer_order_jobs
    monkeypatch.setattr(customer_order_jobs, 'LOCK_PATH', tmp_path/'unknown-worker.lock')
    client = accounts("admin", role=None)
    wb = load_workbook(BytesIO(source()))
    wb[ITEMS["water"]]["H4"] = "ANOTHER"
    content = data(wb)
    ok(upload(client, content))
    parsed = preview(client, content)
    res = ok(save(client, content, parsed))
    n = len(parsed["rows"])
    assert res["schedule_sync"]["added"] == 2*n
    assert res["schedule_sync"]["pending"] == n
    assert all("ITEM 分类" in msg for msg in res["warnings"])
    controls = []
    for row in parsed["rows"]:
        issue = next(i for i in row["issues"] if i.get("edit_field") == "buzzbee_item_lane")
        controls.append(dict(row_id=row["id"], field="buzzbee_item_lane", issue_key=issue["skip_key"], value="套装"))
    def corrected():
        return ok(save(client, content, parsed, manual_overrides=json.dumps(controls), confirmation_reason="业务核对为套装分类"))
    assert corrected()["schedule_sync"]["added"] == n
    assert corrected()["schedule_sync"]["added"] == 0
    assert corrected()["schedule_sync"]["pending"] == 0
    assert sum(r["values"].get("product_no") == "11019" for r in book(client,"set")["rows"]) == n


def confirm_details(rows):
    from app.db import SessionLocal
    from app.api.customer_order_ledger import transaction
    from app.services.customer_order_ledger import import_preview
    with SessionLocal() as db:
        return transaction(db, lambda: import_preview(db, preview={**FACTORY, "customer_code":"buzzbee", "rows":rows},
            files=[("test.xlsx", b"synthetic PO", "formal")], source_kind="formal", actor="测试跟客",
            reason="", controls={}, sync_buzzbee=True))["schedule_sync"]


def test_simultaneous_transactions_preserve_distinct_sos_and_online_cells(accounts):
    client = accounts("confirm_overlap")
    ok(upload(client, source()))
    first = dict(id="1", contract_no="CT-New", reference_no="SO-1", po_no="PO-New", product_no="00011",
                 quantity=20, units_per_carton=4, item_sheet_name=ITEMS["figure"])
    second = {**first,"id":"2","reference_no":"SO-2"}
    rows = [first, second]
    reports = simultaneous(lambda:confirm_details(rows), lambda:confirm_details(rows))
    assert sorted(report["added"] for report in reports) == [0,6]
    for sheet in ("order","review","figure"):
        assert {r["values"]["reference_no"] for r in book(client,sheet)["rows"]
                if r["values"].get("po_no") == "PO-New"} == {"SO-1","SO-2"}
    conflict = confirm_details([{**first, "item_sheet_name":ITEMS["water"]}])
    assert (conflict["added"], conflict["pending"]) == (0,1)


def test_partial_history_adopts_current_identity_and_preserves_online_fields(accounts):
    client = accounts("confirm_history")
    wb = load_workbook(BytesIO(source()))
    order = wb["接单表"]
    order["C4"], order["E4"], order["G4"], order["H4"] = "CT-A","PO-A","OLD-SKU","原名"
    ok(upload(client, data(wb)))
    original = next(r for r in book(client,"order")["rows"] if r["values"].get("contract_no") == "CT-A")
    ok(patch(client, [edit(original,"order","product_no","NEW-SKU"),edit(original,"order","product_name_zh","线上名称")]))
    po = dict(id="a", contract_no="CT-A", reference_no="CT-A", po_no="PO-A", product_no="NEW-SKU",
              product_name_zh="原名", quantity=13, item_sheet_name=ITEMS["set"])
    assert confirm_details([po])["added"] == 2
    assert confirm_details([po])["reused"] == 3
    for sheet in ("order","review","set"):
        matched = [r for r in book(client,sheet)["rows"] if r["values"].get("product_no") == "NEW-SKU"]
        assert len(matched) == 1 and matched[0]["values"]["product_name_zh"] == "线上名称"


def test_sparse_history_cannot_be_claimed_by_first_of_two_batch_orders(accounts):
    client = accounts("confirm_sparse")
    wb = load_workbook(BytesIO(source()))
    order = wb["接单表"]
    order["C4"], order["G4"] = "SAME-CT","076"
    ok(upload(client, data(wb)))
    first = dict(id="1", contract_no="SAME-CT", reference_no="SO-1", po_no="PO-1", product_no="076",
                 quantity=10, item_sheet_name=ITEMS["bullet"])
    second = {**first,"reference_no":"SO-2","po_no":"PO-2","id":"2"}
    for rows in ([first,second],[second,first]):
        report = confirm_details(rows)
        assert (report["added"], report["pending"]) == (0,2)
    assert not next(r for r in book(client,"order")["rows"] if r["values"].get("product_no") == "076")["linked"]
