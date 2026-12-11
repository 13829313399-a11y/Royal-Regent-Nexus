"""Confirmation adds a PO detail once to the business workbook; no live databases."""
from copy import copy
from functools import lru_cache
from io import BytesIO
import json

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill

from test_buzzbee_workbook_collaboration import accounts, book, ok, patch, edit, upload, simultaneous, BASE, FACTORY, ITEMS
from test_customer_order_huaxing_unified import template, data
from test_customer_order_buzzbee import build_wmu_po


HISTORY_CONTRACT = "DEMO-CT-041"
HISTORY_PO = "0010000041"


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
    original = load_workbook(BytesIO(source()))
    original["接单表"]["J5"].font = Font(name="Arial", bold=True, color="FF008000")
    original["接单表"]["J5"].fill = PatternFill("solid", fgColor="FFFFFF00")
    original["接单表"]["J5"].number_format = "#,##0"
    content = data(original)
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
    assert not any(r.get("native_output_required") for r in results)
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
    for s, title in (("order", "接单表"), ("review", "正单评审表"), ("water", ITEMS["water"])):
        assert read(s)["linked"]
        generated = saved[title][read(s)["position"]]
        assert all(cell.font.color.type == "rgb" and cell.font.color.rgb == "FF271CFA"
                   for cell in generated if cell.value is not None)
    quantity = saved["接单表"][f"J{read('order')['position']}"]
    assert quantity.font.name == "Arial" and quantity.font.bold
    assert quantity.fill == copy(original["接单表"]["J5"].fill)
    assert quantity.number_format == original["接单表"]["J5"].number_format
    assert saved["接单表"]["J5"].font == copy(original["接单表"]["J5"].font)
    report = ok(upload(alice, response.content))
    assert not report["unmatched"] and not report["conflicts"]
    assert book(alice,"order")["total"] == before["order"] + n


def with_wmc_history(original):
    revised = load_workbook(BytesIO(original))
    for name in ("接单表", "正单评审表"):
        ws = revised[name]
        ws["B6"], ws["C6"], ws["E6"], ws["F6"], ws["G6"], ws["J6"] = (
            "正式PO", HISTORY_CONTRACT, HISTORY_PO, "Demo Market", "90041", 1800)
    item = revised[ITEMS["bullet"]]
    item["B6"], item["D6"], item["F6"], item["G6"], item["H6"], item["K6"] = (
        "正单", HISTORY_CONTRACT, HISTORY_PO, "Demo Market", "90041-2", 1800)
    return data(revised)


def test_revisioned_reupload_restores_complete_history_despite_unchanged_duplicate_rows(accounts):
    client = accounts("buzzbee_recover_history")
    original = load_workbook(BytesIO(source()))
    water = original[ITEMS["water"]]
    water["D5"], water["F5"], water["H5"], water["K5"] = "OLD", "PO-HIST", "11019", 500
    seed = data(original)
    ok(upload(client, seed))
    before = [r for r in book(client, "water")["rows"] if r["values"].get("contract_no") == "OLD"]
    assert len(before) == 2
    observed = book(client, "order")["revision"]
    new = with_wmc_history(seed)
    path = "/api/customer-order-ledger/workbooks/buzzbee/import"

    def refresh():
        return client.post(path, params=FACTORY, data={"expected_revision": observed},
                           files={"file": ("BuzzBee.xlsx", new)})

    report = ok(refresh())
    assert report["imported"] == 3 and not report.get("kept_layout")
    assert not report["ambiguous"]
    for sheet in ("order", "review", "bullet"):
        rows = [r for r in book(client, sheet)["rows"] if r["values"].get("contract_no") == HISTORY_CONTRACT]
        assert len(rows) == 1 and rows[0]["linked"]
        assert rows[0]["values"]["po_no"] == HISTORY_PO
    after = [r for r in book(client, "water")["rows"] if r["values"].get("contract_no") == "OLD"]
    assert [r["id"] for r in after] == [r["id"] for r in before]
    assert [r["values"] for r in after] == [r["values"] for r in before]
    assert ok(refresh())["duplicate"]


def test_download_uses_intake_workbook_when_registered_history_is_incomplete(accounts, monkeypatch, tmp_path):
    from app.services import customer_order_jobs

    monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "intake-history-worker.lock")
    client = accounts("buzzbee_intake_history")
    original = source()
    ok(upload(client, original))
    old = book(client, "water")["rows"][0]
    ok(patch(client, [edit(old, "water", "product_name_zh", "已在线核定")]))
    online_only = dict(id="online", contract_no="ONLINE", po_no="PO-ONLINE", product_no="ONLINE-PRODUCT",
                       quantity=20, units_per_carton=4, item_sheet_name=ITEMS["water"])
    assert confirm_details([online_only])["added"] == 3
    content = with_wmc_history(original)
    parsed = preview(client, content)
    first = ok(save(client, content, parsed))
    assert first["schedule_sync"]["native_output_required"]
    assert any("线上未收录的原有订单" in message for message in first["warnings"])

    response = client.post("/api/customer-orders/buzzbee/export-batch",
        data={**FACTORY, "received_date":"2026-11-15", "confirmed":"true",
              "preview_fingerprint":parsed["preview_fingerprint"]},
        files=form_files(content))
    assert response.status_code == 200, response.text
    exported = load_workbook(BytesIO(response.content))
    for name, contract_column, po_column in (("接单表", "C", "E"), ("正单评审表", "C", "E"),
                                            (ITEMS["bullet"], "D", "F")):
        history = [c.row for c in exported[name][contract_column] if c.value == HISTORY_CONTRACT]
        assert len(history) == 1
        assert exported[name][f"{po_column}{history[0]}"].value == HISTORY_PO
    for sheet in ("接单表", "正单评审表"):
        assert sum(c.value == parsed["rows"][0]["po_no"] for c in exported[sheet]["E"]) == 1
        assert all(c.value != "PO-ONLINE" for c in exported[sheet]["E"])
    retry = ok(save(client, content, parsed))
    assert retry["schedule_sync"]["native_output_required"]
    assert retry["created_count"] == retry["schedule_sync"]["added"] == 0
    assert next(r for r in book(client,"water")["rows"] if r["id"] == old["id"])["values"]["product_name_zh"] == "已在线核定"
    assert sum(r["values"].get("po_no") == "PO-ONLINE" for r in book(client, "order")["rows"]) == 1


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


def test_intake_download_retains_confirmed_item_category(accounts, monkeypatch, tmp_path):
    from app.services import customer_order_jobs

    monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "intake-item-worker.lock")
    client = accounts("admin", role=None)
    seed = load_workbook(BytesIO(source()))
    seed[ITEMS["water"]]["H4"] = "ANOTHER"
    original = data(seed)
    ok(upload(client, original))
    content = with_wmc_history(original)
    parsed = preview(client, content)
    choices = {row["id"]: ITEMS["set"] for row in parsed["rows"]}
    overrides = [
        dict(row_id=row["id"], field=issue["edit_field"], issue_key=issue["skip_key"], value=choices[row["id"]])
        for row in parsed["rows"] for issue in row["issues"] if issue.get("edit_field") == "buzzbee_item_lane"
    ]
    assert len(overrides) == len(choices)
    saved = ok(save(client, content, parsed, manual_overrides=json.dumps(overrides),
                    schedule_item_choices=json.dumps(choices)))["schedule_sync"]
    assert saved["native_output_required"] and not saved["pending"]
    response = client.post("/api/customer-orders/buzzbee/export-batch",
        data={**FACTORY, "received_date":"2026-11-15", "confirmed":"true",
              "preview_fingerprint":parsed["preview_fingerprint"], "manual_overrides":json.dumps(overrides)},
        files=form_files(content))
    assert response.status_code == 200, response.text
    exported = load_workbook(BytesIO(response.content))
    assert sum(c.value == "11019" for c in exported[ITEMS["set"]]["H"]) == len(choices)
    assert sum(c.value == HISTORY_CONTRACT for c in exported[ITEMS["bullet"]]["D"]) == 1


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
