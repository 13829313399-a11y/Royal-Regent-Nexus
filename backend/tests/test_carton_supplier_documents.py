"""Supplier document visibility, batch acceptance and Excel export boundaries."""
from hashlib import sha256
from io import BytesIO
import json
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from pypdf import PdfWriter
from test_molding_sample_api import make_client, login_as
from test_carton_procurement_api import _create_order, _order_payload
from test_carton_supplier_portal import BASE, setup_portal, accept_all
from test_carton_replenishment_api import setup as setup_replenishment, body as replenishment_body, replenish
from app.services.carton_supplier_portal import SUPPLIER_ORDER_IMPORT_HEADERS, _dongkang_remark, _supplier_import_dimensions


def test_historical_supplier_attachment_prevents_reassignment(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        order = _create_order(client, submit_supplier=False)
        assert order["status"] == "CONFIRMED"
        pdf = PdfWriter()
        pdf.add_blank_page(width=100, height=100)
        content = BytesIO()
        pdf.write(content)
        original = content.getvalue()
        uploaded = client.post(BASE + f"/internal/orders/{order['id']}/attachments",
                               data={"factory_id": "huaxing"},
                               files={"file": ("supplier-a.pdf", original)})
        assert uploaded.status_code == 409, uploaded.text
        assert "历史订单附件仅供查阅" in uploaded.json()["detail"]
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonSupplier
        from app.models.carton_supplier_portal import SupplierAttachment
        with SessionLocal() as db:
            db.add(SupplierAttachment(id="original-supplier-attachment", factory_id="huaxing", order_id=order["id"],
                                      filename="supplier-a.pdf", media_type="application/pdf", version=1,
                                      size=len(original), sha256=sha256(original).hexdigest(), content=original,
                                      created_by="admin", created_at="2026-09-21"))
            db.add(CartonSupplier(id="new-supplier", factory_id="huaxing", supplier_code="OTHER",
                                  supplier_name="其他供应商", status="ACTIVE",
                                  created_at="2026-09-21", updated_at="2026-09-21"))
            db.commit()
        update = {**_order_payload(), "expected_revision": order["revision"],
                  "reason": "供应商改派安全回归", "supplier_id": "new-supplier"}
        response = client.patch(f"/api/carton-procurement/orders/{order['order_no']}", json=update)
        assert response.status_code == 409, response.text
        assert "不能改派供应商" in response.text


def test_batch_accept_is_atomic_per_factory_and_shipping_needs_acceptance(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        order = client.get(BASE + "/workspace", params={"factory_id": "huaxing"}).json()["orders"][0]
        lines = [{
            "order_line_id": line["id"], "issue_id": order["issue_id"],
            "expected_revision": line["commitment_revision"], "promised_date": "2026-09-25",
        } for line in order["lines"]]
        assert len(lines) >= 2
        shipment = {
            "factory_id": "huaxing", "request_id": str(uuid4()),
            "delivery_note_no": "DN-BATCH-GATE", "delivery_date": "2026-09-25",
            "lines": [{"order_line_id": order["lines"][0]["id"], "issue_id": order["issue_id"], "quantity": 1}],
        }
        assert client.post(BASE + "/shipments", json=shipment).status_code == 409
        bad = [dict(line) for line in lines]
        bad[-1]["expected_revision"] += 1
        rejected = client.put(BASE + "/commitments/batch", json={"factory_id": "huaxing", "lines": bad})
        assert rejected.status_code == 409, rejected.text
        after_reject = client.get(BASE + "/workspace", params={"factory_id": "huaxing"}).json()["orders"][0]
        assert all(not line["accepted"] for line in after_reject["lines"])
        first = client.put(BASE + f"/papers/{lines[0]['order_line_id']}/commitment", json={
            "factory_id": "huaxing", "issue_id": lines[0]["issue_id"],
            "expected_revision": 0, "promised_date": "2026-09-25"})
        assert first.status_code == 200, first.text
        partly_shipped = client.post(BASE + "/shipments", json=shipment)
        assert partly_shipped.status_code == 409
        assert "整单接单" in partly_shipped.text
        accepted = client.put(BASE + "/commitments/batch", json={"factory_id": "huaxing", "lines": lines[1:]})
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["order_ids"] == [order["id"]]
        assert all(line["accepted"] for line in client.get(
            BASE + "/workspace", params={"factory_id": "huaxing"}).json()["orders"][0]["lines"])
        assert client.post(BASE + "/shipments", json=shipment).status_code == 201


def test_supplier_documents_export_and_audit_are_scoped(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        order = client.get(BASE + "/workspace", params={"factory_id": "huaxing"}).json()["orders"][0]
        selection = {"factory_id": "huaxing", "kind": "PURCHASE", "id": order["issue_id"]}
        export = {"documents": [selection], "acknowledge_unaccepted": True}
        assert client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json() == []
        for path in ("/documents/export.xlsx", "/documents/order-import.xlsx"):
            assert client.post(BASE + path, json=export).status_code == 404

        lines = [{
            "order_line_id": line["id"], "issue_id": order["issue_id"],
            "expected_revision": line["commitment_revision"], "promised_date": "2026-09-25",
        } for line in order["lines"]]
        for index, line in enumerate(lines):
            accepted = client.put(BASE + "/commitments/batch", json={"factory_id": "huaxing", "lines": [line]})
            assert accepted.status_code == 200, accepted.text
            if index < len(lines) - 1:
                assert client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json() == []
                assert client.post(BASE + "/documents/order-import.xlsx", json=export).status_code == 404
        docs = client.get(BASE + "/documents", params={"factory_id": "huaxing"})
        assert docs.status_code == 200, docs.text
        purchase = next(row for row in docs.json() if row["kind"] == "PURCHASE")
        assert purchase["export_count"] == 0
        # Counts must not include an event with the same document ID in another factory.
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent
        with SessionLocal() as db:
            db.add(CartonAuditEvent(
                id=f"CAE-{uuid4().hex}", factory_id="huakang-a",
                event_type="SUPPLIER_DOCUMENT_EXPORTED", entity_type="carton_purchase_order_issue",
                entity_id=purchase["id"], actor_user_id="test", actor_name="test",
                created_at="2026-09-24T00:00:00"))
            db.commit()
        purchase_after_other_factory_event = next(row for row in client.get(
            BASE + "/documents", params={"factory_id": "huaxing"}).json() if row["id"] == purchase["id"])
        assert purchase_after_other_factory_event["export_count"] == 0
        assert purchase["orders"][0]["contract_no"]
        assert purchase["lines"]
        assert "unit_price" not in docs.text and "supplier_id" not in docs.text
        assert client.get(BASE + "/documents", params={"factory_id": "huadeng"}).status_code in (403, 422)
        assert client.get(BASE + "/activity", params={"factory_id": "huadeng"}).status_code in (403, 422)

        sent = client.post(BASE + "/shipments", json={
            "factory_id": "huaxing", "request_id": str(uuid4()),
            "delivery_note_no": "DN-DOCS", "delivery_date": "2026-09-25",
            "lines": [{"order_line_id": order["lines"][0]["id"], "issue_id": order["issue_id"], "quantity": 3}],
        })
        assert sent.status_code == 201, sent.text
        delivery = next(row for row in client.get(
            BASE + "/documents", params={"factory_id": "huaxing"}).json() if row["kind"] == "DELIVERY")
        assert delivery["export_count"] == 0
        assert delivery["document_no"] == "DN-DOCS"
        assert {row["order_no"] for row in delivery["orders"]} == {order["order_no"]}
        selected = [
            {"factory_id": "huaxing", "kind": "PURCHASE", "id": purchase["id"]},
            {"factory_id": "huaxing", "kind": "DELIVERY", "id": delivery["id"]},
        ]
        exported = client.post(BASE + "/documents/export.xlsx", json={"documents": selected})
        assert exported.status_code == 200, exported.text
        book = load_workbook(BytesIO(exported.content), read_only=True)
        assert book.sheetnames == ["采购单", "送货单"]
        purchase_rows = list(book["采购单"].values)
        delivery_rows = list(book["送货单"].values)
        assert purchase["document_no"] in [row[1] for row in purchase_rows[1:]]
        assert "DN-DOCS" in [row[1] for row in delivery_rows[1:]]
        assert isinstance(delivery_rows[1][13], (int, float))
        book.close()
        counted = {row["id"]: row["export_count"] for row in client.get(
            BASE + "/documents", params={"factory_id": "huaxing"}).json()}
        assert counted[purchase["id"]] == 1
        assert counted[delivery["id"]] == 1
        # Duplicate selections are rejected before generating a workbook or recording exports.
        assert client.post(BASE + "/documents/export.xlsx", json={"documents": [
            selected[1], selected[1],
        ]}).status_code == 422
        assert client.post(BASE + "/documents/export.xlsx", json={"documents": [
            selected[1],
        ]}).status_code == 200
        counted = {row["id"]: row["export_count"] for row in client.get(
            BASE + "/documents", params={"factory_id": "huaxing"}).json()}
        assert counted[purchase["id"]] == 1
        assert counted[delivery["id"]] == 2
        activity = client.get(BASE + "/activity", params={"factory_id": "huaxing"})
        assert activity.status_code == 200
        actions = {row["action"] for row in activity.json()}
        assert {"待接单版本已发送", "纸品已确认接单", "供应商已确认发货"}.issubset(actions)
        assert "detail_json" not in activity.text and "unit_price" not in activity.text
        assert client.post(BASE + "/documents/export.xlsx", json={"documents": [
            *selected, {"factory_id": "huadeng", "kind": "PURCHASE", "id": purchase["id"]},
        ]}).status_code in (403, 422)
        assert client.post(BASE + "/documents/export.xlsx", json={"documents": [
            {"factory_id": "huaxing", "kind": "DELIVERY", "id": "forged-id"},
        ]}).status_code == 404
        counted = {row["id"]: row["export_count"] for row in client.get(
            BASE + "/documents", params={"factory_id": "huaxing"}).json()}
        assert counted[purchase["id"]] == 1
        assert counted[delivery["id"]] == 2


def test_dongkang_remark_omits_delivery_bookkeeping_but_preserves_instructions():
    purchase = "CT-261109-E20F52-P00"
    header = "补录供应商送货单 2026100127 的正式需求；来源行 CSS-899acd2ca40541908844753caabef7f1-U007。本次送货数量不代表整张订单需求。"
    paper = "送货单 2026100127 本次已送 692.0000 个；总需求另行核对"
    assert _dongkang_remark(purchase, header, paper, "") == purchase
    assert _dongkang_remark(purchase, header + "按样生产", paper + "；加防潮袋", "补单说明") == (
        purchase + "；按样生产；加防潮袋；补单说明")
    assert _dongkang_remark(purchase, "先打样；" + header + "；确认后生产", None, "") == (
        purchase + "；先打样；确认后生产")
    assert _dongkang_remark(purchase, "分两批交货", "分两批交货", "送货单 请盖章") == purchase + "；分两批交货；送货单 请盖章"


@pytest.mark.parametrize("value,expected", [
    (None, ""), ("  ", ""), ("工艺备注：   ", ""), ("压三道线", "工艺备注：压三道线"),
    (" 工艺备注:  压三道线 ", "工艺备注：压三道线"), ("工艺备注：工艺备注:压三道线", "工艺备注：压三道线"),
])
def test_dongkang_production_remark_prefix(value, expected):
    from app.services.carton_supplier_portal import _dongkang_production_remark

    assert _dongkang_production_remark(value) == expected


def test_scored_card_delivery_excel_requires_the_ordered_folds(monkeypatch):
    from test_carton_supplier_portal import _dongkang_delivery_file
    order = _order_payload()
    order["lines"][1].update(packaging_type="压线卡", specification="11*(1+11+6+6)")
    monkeypatch.setattr("test_carton_procurement_api._order_payload", lambda: order)
    with make_client(monkeypatch) as client:
        setup_portal(client)
        accepted = accept_all(client)
        for spec, ready in [("11×（1＋11＋6＋6）", True), ("11*(11+1+6+6)", False),
                            ("11*24", False), ("11*(1+11+6+6) cm", False)]:
            accepted["lines"][1]["specification"] = spec
            data = _dongkang_delivery_file(accepted, source_price=3.75)
            result = client.post(BASE + "/shipments/import-preview", files={"file": ("送货明细.xlsx", data)})
            assert result.status_code == 200, result.text
            group = result.json()["groups"][0]
            assert group["ready"] is ready, (spec, [row["reason"] for row in group["rows"]])


def test_scored_card_export_keeps_axis_and_process_note(monkeypatch):
    order = _order_payload()
    spec = "11*（5+5+5+5）"
    order["lines"][1].update(packaging_type="压线卡", specification=spec, process_note="按签样")
    monkeypatch.setattr("test_carton_procurement_api._order_payload", lambda: order)
    with make_client(monkeypatch) as client:
        setup_portal(client)
        accept_all(client)
        purchase = next(row for row in client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
                        if row["kind"] == "PURCHASE")
        selection = {"factory_id": "huaxing", "kind": "PURCHASE", "id": purchase["id"]}
        exported = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert exported.status_code == 200, exported.text
        book = load_workbook(BytesIO(exported.content), read_only=True, data_only=True)
        row = list(book.active.values)[2]
        book.close()
        assert row[3:6] == (11, 20, None)
        assert spec in row[12] and "按签样" in row[12]
        assert purchase["lines"][1]["specification"] == spec


@pytest.mark.parametrize(("spec", "expected"), [
    ("(6+5+7+6)*10", "24*10"), ("11 × （5＋5＋5＋5） inch", "11*20"),
    ("11x(0.1+0.2)", "11*0.3"), ("11*(0+1)", None), ("(1+2)*(3+4)", None),
    ("11*(55+*5+5)", None), ("11*(1+2", None), ("11*(1+-2)", None), ("11*(1+2)*3", None),
])
def test_scored_card_expansion(spec, expected):
    from app.services.carton_material_identity import expanded_score_specification
    assert expanded_score_specification(spec, "压线卡") == expected
    assert expanded_score_specification(spec, "平卡") is None


def test_scored_card_delivery_requires_exact_segments():
    from app.services.carton_material_identity import material_conflicts
    def card(spec):
        return {"packaging_type": "压线卡", "specification": spec}
    ordered = card("(1+11+6+6)*10")
    for other in ("(11+1+6+6)*10", "24*10", "10*(1+11+6+6)"):
        assert "规格" in material_conflicts(card(other), ordered, dongkang_delivery=True)
    assert not material_conflicts(card("（1.0＋11＋6＋6） × 10"), ordered, dongkang_delivery=True)


def test_supplier_order_import_template_uses_issued_delta_and_business_keys(monkeypatch):
    for specification in ("18*12.5*17.25", "18 12.5 17.25", "18×12.5×17.25", "１８ ｘ １２.５ ｘ １７.２５"):
        assert _supplier_import_dimensions(specification, "PO") == [18.0, 12.5, 17.25]
    order = _order_payload()
    note = "沿长方向压线 6.25 + 6 + 6.5 + 5.625"
    order["note"] = "按签样生产"
    order["lines"][1].update(packaging_type="压线卡", specification="24.375*6", process_note=note, note="旧纸品说明")
    monkeypatch.setattr("test_carton_procurement_api._order_payload", lambda: order)
    with make_client(monkeypatch) as client:
        setup_portal(client)
        accept_all(client)
        purchase = next(row for row in client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
                        if row["kind"] == "PURCHASE")
        selection = {"factory_id": "huaxing", "kind": "PURCHASE", "id": purchase["id"]}
        assert purchase["order_import_export_count"] == 0
        assert purchase["order_import_last_export_at"] is None
        exported = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert exported.status_code == 200, exported.text
        book = load_workbook(BytesIO(exported.content), read_only=True, data_only=True)
        assert book.sheetnames == ["006 (2)"]
        rows = list(book.active.values)
        assert list(rows[0]) == SUPPLIER_ORDER_IMPORT_HEADERS
        assert len(rows[0]) == 21 and rows[0][18:21] == ("备注1", "备注2", "备注3")
        assert len(rows) == 3
        assert all(row[0] == purchase["orders"][0]["contract_no"] for row in rows[1:])
        assert all(row[1] == purchase["orders"][0]["item_no"] for row in rows[1:])
        assert rows[1][3:6] == (31.5, 11.125, 11.25)
        assert rows[1][6] == float(purchase["lines"][0]["change_quantity"])
        assert rows[1][9] == "inch"
        assert rows[1][11].date().isoformat() == purchase["orders"][0]["planned_date"]
        assert rows[2][3:6] == (24.375, 6, None)
        source_no = purchase["document_no"]
        assert rows[1][18] == f"{source_no}；按签样生产"
        assert rows[2][18] == f"{source_no}；按签样生产；旧纸品说明"
        assert rows[1][12:14] == (None, None)
        assert rows[2][12:14] == (f"工艺备注：{note}", None)
        assert all(row[19:21] == (None, None) for row in rows[1:])
        assert purchase["lines"][1]["process_note"] == note
        book.close()
        counted = next(row for row in client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
                       if row["id"] == purchase["id"])
        assert counted["export_count"] == 1
        assert counted["order_import_export_count"] == 1
        assert counted["order_import_last_export_at"]
        download = client.post(BASE + "/documents/export.xlsx", json={"documents": [selection]})
        assert download.status_code == 200, download.text
        book = load_workbook(BytesIO(download.content), read_only=True)
        regular_rows = list(book["采购单"].values)
        assert regular_rows[0][-1] == "备注" and "工艺备注" not in regular_rows[0]
        assert [row[-1] for row in regular_rows[1:]] == ["按签样生产", f"按签样生产；{note}"]
        book.close()
        after_download = next(row for row in client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
                              if row["id"] == purchase["id"])
        assert after_download["export_count"] == 2
        assert after_download["order_import_export_count"] == 1
        assert after_download["order_import_last_export_at"] == counted["order_import_last_export_at"]
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonPurchaseOrderIssue
        with SessionLocal() as db:
            issue = db.get(CartonPurchaseOrderIssue, purchase["id"])
            snapshot = json.loads(issue.snapshot_json)
            snapshot["lines"][0]["specification"] = "18 12.5 17.25"
            snapshot["lines"][0]["dimension_unit"] = ""
            snapshot["order"].pop("note")
            snapshot["lines"][1].pop("process_note")
            issue.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
            db.commit()
        cm_export = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert cm_export.status_code == 200, cm_export.text
        cm_book = load_workbook(BytesIO(cm_export.content), read_only=True, data_only=True)
        _, cm_row, legacy_paper = list(cm_book.active.values)
        assert cm_row[3:6] == (18, 12.5, 17.25)
        assert cm_row[9] == "cm"
        assert cm_row[18] == source_no and legacy_paper[18] == f"{source_no}；旧纸品说明"
        assert cm_row[12] is None and legacy_paper[12] is None
        cm_book.close()
        plain = client.post(BASE + "/documents/export.xlsx", json={"documents": [selection]})
        assert plain.status_code == 200, plain.text
        book = load_workbook(BytesIO(plain.content), read_only=True)
        assert "备注" not in next(book["采购单"].values)
        book.close()
        with SessionLocal() as db:
            issue = db.get(CartonPurchaseOrderIssue, purchase["id"])
            snapshot = json.loads(issue.snapshot_json)
            snapshot["order"]["note"] = "补录供应商送货单 2026100127 的正式需求；来源行 CSS-test-U007。本次送货数量不代表整张订单需求。"
            snapshot["lines"][0]["note"] = "送货单 2026100127 本次已送 692.0000 个；总需求另行核对"
            issue.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
            db.commit()
        backfill = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert backfill.status_code == 200, backfill.text
        book = load_workbook(BytesIO(backfill.content), read_only=True)
        _, backfill_row, other_paper = book.active.values
        assert backfill_row[12:14] == (None, None) and backfill_row[18] == source_no
        assert other_paper[18] == f"{source_no}；旧纸品说明"
        book.close()
        rejected = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [
            {**selection, "id": "forged-id"},
        ]})
        assert rejected.status_code == 404
        rejected_kind = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [
            {**selection, "kind": "DELIVERY"},
        ]})
        assert rejected_kind.status_code == 422
        with SessionLocal() as db:
            issue = db.get(CartonPurchaseOrderIssue, purchase["id"])
            snapshot = json.loads(issue.snapshot_json)
            snapshot["lines"][0]["specification"] = "13213"
            issue.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
            db.commit()
        malformed = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert malformed.status_code == 422
        assert "无法拆成" in malformed.json()["detail"]
        counted = next(row for row in client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
                       if row["id"] == purchase["id"])
        assert counted["export_count"] == 5
        assert counted["order_import_export_count"] == 3


@pytest.mark.parametrize("responsibility", ["OWN", "SUPPLIER"])
def test_supplier_order_import_exports_replenishment_delta_with_settlement_note(monkeypatch, responsibility):
    with make_client(monkeypatch) as client:
        order, stocks = setup_replenishment(client, monkeypatch)
        created = replenish(client, order, replenishment_body(order, stocks, responsibility, qty=2))
        assert created.status_code == 201, created.text
        issue = created.json()["issue"]
        setup_portal(client)
        documents = client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
        assert all(row["id"] != issue["id"] for row in documents)
        selection = {"factory_id": "huaxing", "kind": "PURCHASE", "id": issue["id"]}
        blocked = client.post(BASE + "/documents/order-import.xlsx", json={
            "documents": [selection], "acknowledge_unaccepted": True})
        assert blocked.status_code == 404
        accepted = client.put(BASE + "/commitments/batch", json={"factory_id": "huaxing", "lines": [{
            "order_line_id": order["lines"][0]["id"], "issue_id": issue["id"],
            "expected_revision": 0, "promised_date": "2026-09-25",
        }]})
        assert accepted.status_code == 200, accepted.text
        documents = client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
        purchase = next(row for row in documents if row["id"] == issue["id"])
        assert purchase["replenishment"] is True
        assert purchase["export_count"] == 0
        response = client.post(BASE + "/documents/order-import.xlsx", json={"documents": [selection]})
        assert response.status_code == 200, response.text
        book = load_workbook(BytesIO(response.content), read_only=True, data_only=True)
        rows = list(book.active.values)
        book.close()
        assert len(rows) == 2  # The other original paper line has no replacement quantity.
        exported = rows[1]
        assert exported[0:2] == (purchase["orders"][0]["contract_no"], purchase["orders"][0]["item_no"])
        assert exported[6] == 2  # B01 delta, not the original cumulative demand.
        assert exported[18].startswith(issue["document_no"] + "；")
        assert exported[18].count(issue["document_no"]) == 1
        assert "送货单注明补单号" in exported[18] and "交期待确认" not in exported[18]
        assert exported[12:14] == (None, None)
        if responsibility == "SUPPLIER":
            assert exported[10] == 0
            assert "供应商免费换补" in exported[18]
        else:
            assert exported[10] > 0
            assert "我方按实收结算" in exported[18]
        refreshed = client.get(BASE + "/documents", params={"factory_id": "huaxing"}).json()
        assert next(row for row in refreshed if row["id"] == issue["id"])["export_count"] == 1
