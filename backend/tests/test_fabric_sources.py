from io import BytesIO
from uuid import uuid4
import importlib
import json
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import Workbook

from test_fabric_procurement import BASE, FIELDS, book, commit, row, stored, upload
from test_fabric_receiving import request, receive
from test_fabric_receipt_history import history
from test_molding_sample_api import login_as
from test_warehouse_operations import workspace
from warehouse_location_fixtures import make_client

FACTORY = {"factory_id": "huakang-c"}


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def add_source(client, **changes):
    body = dict(**FACTORY, request_id=str(uuid4()), source_type="LOCAL", usage="INDONESIA",
        supplier="样本供应商", material_code="M2-LINE", material_name="印尼用多规格线",
        material_category="THREAD", unit="筒", quantity="25", unit_price="8.50", currency="CNY",
        expected_date="2026-12-18", note="小批自采")
    body.update(changes)
    return checked(client.post(BASE + "/lines/manual", json=body)), body


def customer_assignments(version=1):
    from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
    with importlib.import_module("app.db").SessionLocal() as db:
        for factory, code, name, release, style in (
            ("huakang-c", "A1", "甲方客户", "RELEASE-100", "STYLE-100"),
            ("huakang-c", "B7", "乙方客户", "RELEASE-200", "B7-200"),
            ("huakang-a", "XY", "其他厂客户", "RELEASE-100", "B7-200"),
        ):
            identifier = factory + code
            if not db.get(OrderLedgerLine, identifier):
                db.add(OrderLedgerLine(id=identifier, factory_id=factory, customer_code=code, customer_name=name,
                    identity_key=identifier, reference_no="合同号不能充当放产号", product_no=style, data={},
                    created_at="2026-09-01", updated_at="2026-09-01"))
                db.flush()
            db.add(OrderLedgerDispatch(id=f"{identifier}-{version}", line_id=identifier, factory_id=factory, recipient="cutting",
                version=version, snapshot=dict(customer_name=name, customer_code=code, customer_release_no=release, product_no=style,
                    reference_no="合同号不能充当放产号"), actor="测试", created_at="2026-09-01"))
        db.commit()


def mixed_book(number):
    workbook = Workbook()
    pending = workbook.active
    pending.title = "未回物料"
    headers = [*FIELDS, "货号", "供应商复期"]
    pending.append(headers)
    def append(sheet, value, names=headers):
        sheet.append([value.get(field) for field in names])
    append(pending, row(订单号="BUG-REF", 采购明细ID="BAD-REF", 交货明细="10+5", 入库数量="#REF!"))
    append(pending, row(订单号="DUP-A", 采购明细ID="DUP-ID"))
    for i in range(number - 1):
        append(pending, row(订单号="M2-ORDER" if i < 2 else f"M2-ORDER-{i:03d}", 采购明细ID=f"EX-{i:03d}",
            物料编码=f"M2-CODE-{i:03d}", 物料名称=f"跨页物料 {i:03d}",
            生产单号="RELEASE-100" if i == 0 else "" if i == 1 else "P001",
            货号="B7-200" if i == 1 else "", 交货明细="", 入库数量=0,
            供应商复期="2026/12/17 先交 20 码" if i == 0 else "先交12.5码"))
    append(pending, row(订单号="DUP-B", 采购明细ID="DUP-ID"))
    pending.append([None] * FIELDS.index("入库数量") + ["#VALUE!"])
    supplement = workbook.create_sheet("补数未回物料")
    supplement.append([*headers, "补数单号"])
    append(supplement, row(订单号="M2-ORDER", 采购明细ID="EX-000", 物料编码="M2-SUPPLEMENT",
        补数单号="补-1", 入库数量=0, 交货明细=""), [*headers, "补数单号"])
    returned = workbook.create_sheet("退货记录 11-6")
    returned.append([*FIELDS, "退货数量", "退货单号", "退货日期"])
    append(returned, row(退货数量=7, 退货单号="RT-M2", 退货日期="2026/11/6"), [*FIELDS, "退货数量", "退货单号", "退货日期"])
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


def test_shared_evaluate_positive_cache_with_empty_delivery_stays_visible_as_an_error():
    from app.services.fabric_procurement_parser import NS, parse_workbook
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "未回物料"
    sheet.append(FIELDS)
    for index in range(2, 5):
        values = row(订单号=f"共享-{index}", 订单数量=20, 交货明细=None, 入库数量=f"=EVALUATE(L{index})")
        sheet.append([values.get(field) for field in FIELDS])
    original, updated = BytesIO(), BytesIO()
    workbook.save(original)
    with ZipFile(original) as source, ZipFile(updated, "w") as target:
        for path in source.namelist():
            raw = source.read(path)
            if path == "xl/worksheets/sheet1.xml":
                tree = ElementTree.fromstring(raw)
                for index, cached in [(2, "0"), (3, "20"), (4, "#VALUE!")]:
                    cell = tree.find(f".//s:c[@r='M{index}']", NS)
                    formula = cell.find("s:f", NS)
                    formula.attrib.update(t="shared", si="4")
                    if index == 2:
                        formula.set("ref", "M2:M4")
                    else:
                        formula.text = None
                    cell.find("s:v", NS).text = cached
                    if index == 4:
                        cell.set("t", "e")
                raw = ElementTree.tostring(tree)
            target.writestr(path, raw)
    anchor, invalid, compatible = parse_workbook("共享复期.xlsx", updated.getvalue())["rows"]
    assert invalid["row_key"] == "未回物料:3" and invalid["facts"]["reported_received_quantity"] is None
    assert "M3 公式无法证明" in invalid["errors"][0]
    for item in (anchor, compatible):
        assert item["errors"] == []
        assert item["facts"]["reported_received_quantity"] == "0"
        assert item["facts"]["reported_received_quantity_basis"] == "EMPTY_PENDING_DELIVERY"


def test_mixed_workbook_preserves_each_source_id_and_exclusion_across_default_pages(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        customer_assignments()
        source, _ = add_source(client)
        # One Indonesian self-purchase plus imported sources across the 50-row boundary.
        known_internal = {source["source_id"]}
        for desired, expected_pages in [(49, [49]), (50, [50]), (51, [50, 1]), (101, [50, 50, 1])]:
            content = mixed_book(desired - 1)
            preview = checked(upload(client, content, scope="TRACKING", limit=50))
            preview_rows = [*preview["items"]]
            for offset in range(50, preview["filtered_total"], 50):
                page = checked(upload(client, content, scope="TRACKING", offset=offset, limit=50))
                assert page["preview_token"] == preview["preview_token"]
                preview_rows.extend(page["items"])
            assert len({entry["row_key"] for entry in preview_rows}) == len(preview_rows)
            failures = {entry["row_key"]: " ".join(entry["errors"]) for entry in preview_rows if entry["action"] == "BLOCKED"}
            assert set(failures) == {"未回物料:2", "未回物料:3", f"未回物料:{desired + 2}", f"未回物料:{desired + 3}"}
            assert "#REF!" in failures["未回物料:2"] and "#VALUE!" in failures[f"未回物料:{desired + 3}"]
            assert "重复" in failures["未回物料:3"] and "重复" in failures[f"未回物料:{desired + 2}"]
            returned, = (entry for entry in preview_rows if entry["action"] == "EXCLUDED")
            assert returned["row_key"] == "退货记录 11-6:2" and returned["facts"]["return_quantity"] == "7"
            assert "原退料" in returned["exclusion"]
            evidence = {entry["facts"]["source_line_id"]: entry for entry in preview_rows
                if entry["sheet"] == "未回物料" and entry["action"] not in {"BLOCKED", "EXCLUDED"}}
            assert evidence["EX-000"]["facts"]["customer_name"] == "甲方客户"
            assert evidence["EX-000"]["facts"]["supplier_reply_date"] == "2026-12-17"
            assert evidence["EX-000"]["facts"]["supplier_reply_note"] == "先交 20 码"
            assert evidence["EX-001"]["facts"]["supplier_reply_date"] is None
            assert evidence["EX-001"]["facts"].get("customer_name") == (None if desired == 49 else "乙方客户")
            choices = json.dumps({evidence["EX-001"]["row_key"]: "乙方客户"})
            if desired == 49:
                customer_assignments(version=2)
                assert commit(client, content, preview, scope="TRACKING", customer_choices=choices).status_code == 409
                preview = checked(upload(client, content, scope="TRACKING"))
            checked(commit(client, content, preview, scope="TRACKING", customer_choices=choices))
            batches = [stored(client, status="PENDING", view="OUTSTANDING", offset=offset, limit=50)["items"]
                       for offset in range(0, desired, 50)]
            assert [len(batch) for batch in batches] == expected_pages
            projected = [entry for batch in batches for entry in batch]
            grouped_pages = [stored(client, status="PENDING", view="OUTSTANDING", group_by="MATERIAL", offset=offset, limit=50)["groups"]
                             for offset in range(0, desired, 50)]
            assert [len(batch) for batch in grouped_pages] == expected_pages
            assert {group["material_code"] for batch in grouped_pages for group in batch} == {
                entry["facts"]["material_code"] for entry in projected}
            identities = {entry["id"] for entry in projected}
            assert len(identities) == desired and known_internal <= identities
            known_internal = identities
            assert {(entry["facts"].get("source_category"), entry["facts"]["source_line_id"]) for entry in projected} == {
                (None, f"EX-{i:03d}") for i in range(desired - 2)} | {(None, source["source_id"]), ("SUPPLEMENT", "EX-000")}
            assert next(x for x in projected if x["facts"]["source_line_id"] == "EX-001")["facts"]["customer_name"] == "乙方客户"
        assert [line["id"] for line in stored(client, status="PENDING", view="OUTSTANDING", usage="INDONESIA")["items"]] == [source["source_id"]]


def test_local_and_customer_intake_freeze_source_and_quota_without_rewriting_stock(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        source, body = add_source(client)
        assert checked(client.post(BASE + "/lines/manual", json=body)) == source
        checked(client.post(BASE + "/lines/manual", json={**body, "quantity": "24"}), 409)
        conflicting = checked(upload(client, book([row(采购明细ID=source["source_id"])])))["items"]
        assert [item["action"] for item in conflicting] == ["BLOCKED"]
        line, = stored(client, purchase_id=source["source_id"])["items"]
        posted = checked(receive(client, line, request(line, delivery_reference="M2-SELF-DN",
            material_category="THREAD", delivery_quantity="10", batches=[dict(quantity="10", location="线位", dye_lot="")])))
        assert (posted["quantity"], posted["amount"], posted["currency"]) == ("10", "85.00", "CNY")
        assert posted["order_basis"]["occupied_quantity"] == "10"
        assert posted["order_basis"]["order_currency"] == "CNY"
        stock, = [x for x in workspace(client)["stock"] if x["receipt_stock_key"] == posted["id"]]
        assert (stock["quantity"], stock["source_type"], stock["usage"], stock["receipt_record_id"]) == ("10", "LOCAL", "INDONESIA", posted["id"])
        assert history(client, purchase_id=line["id"])["items"][0]["id"] == posted["id"]
        customer, _ = add_source(client, source_type="CUSTOMER", usage="LOCAL_FACTORY", supplier="原客户",
            material_code="M2-CUSTOMER", material_category="ACCESSORY", unit="千克", unit_price="90", quantity="6", document_no="原交接-M2")
        ownership, = stored(client, purchase_id=customer["source_id"])["items"]
        gift = checked(receive(client, ownership, request(ownership, delivery_reference="原交接-M2", note=posted["id"],
            material_category="ACCESSORY", delivery_quantity="6", batches=[dict(quantity="6", location="辅料位", dye_lot="")])))
        assert (gift["amount"], gift["unit_price"], gift["memo_unit_price"], gift["memo_currency"]) == ("0.00", "0", "90", "CNY")
        assert gift["order_basis"]["occupied_quantity"] == "0"
        assert gift["customer_name"] == "原客户" and gift["source_line_id"] == customer["source_id"]
        original, = history(client, receipt_id=posted["id"])["items"]
        assert original["id"] == posted["id"]
        purchase = book([row(订单号="CAP-1", 采购明细ID="CAP-1", 订单数量=1100, 交货明细="", 入库数量=0)])
        checked(commit(client, purchase, checked(upload(client, purchase))))
        purchase_line, = stored(client, located_order_no="CAP-1")["items"]
        first = checked(receive(client, purchase_line, request(purchase_line, delivery_reference="CAP-1-FIRST", delivery_quantity="800",
            unit_price="8", price_unit="码", currency="CNY", batches=[dict(quantity="800", location="A01", dye_lot="CAP-L1")])))
        purchase_line, = stored(client, located_order_no="CAP-1")["items"]
        second = checked(receive(client, purchase_line, request(purchase_line, delivery_reference="CAP-1-SECOND", delivery_quantity="320",
            difference_reason="多送20码", batches=[dict(quantity="320", location="A01", dye_lot="CAP-L2")])))
        assert (second["quantity"], second["order_basis"]["occupied_before"], second["order_basis"]["occupied_quantity"],
                second["order_basis"]["outside_quota_quantity"]) == ("320", "800", "300", "20")
        lowered = book([row(订单号="CAP-1", 采购明细ID="CAP-1", 订单数量=700, 交货明细="", 入库数量=0)])
        checked(commit(client, lowered, checked(upload(client, lowered))))
        after, = stored(client, located_order_no="CAP-1")["items"]
        assert after["reduced_below_quota"] and after["receipt_quantity_conflict"] and after["quota_occupied_quantity"] == "1100"
        paid = next(item for item in history(client, purchase_id=purchase_line["id"])["items"] if item["id"] == first["id"])
        assert paid["order_basis"]["ordered_quantity"] == "1100" and paid["amount"] == "6400.00"


def test_customer_link_preserves_the_original_delivery_price_as_a_memo_only(monkeypatch):
    from test_material_handover import BASE as HANDOVER, confirmed, issuer, receipt, workbook
    from test_material_handover_procurement import linked_part, send
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _, supplier_headers = issuer(client)
        upload_data = workbook(headers=["物料编码", "物料名称", "数量", "单位", "缸号", "单价", "计价单位", "币种"],
            rows=[["01-01-00001", "测试布料", "20", "码", "LOT-M2", "12", "码", "HKD"]])
        first = confirmed(client, supplier_headers, upload_data, source="M2-GIFT-RETRO")
        posted, _ = send(client, first, [receipt("L1", "8")])
        operation_id, = posted["posted_receipt_ids"]
        gift, _ = add_source(client, source_type="CUSTOMER", supplier="测试供应商", material_code="01-01-00001",
            material_name="测试布料", material_category="FABRIC", unit="码", quantity="20", unit_price="",
            document_no="M2-GIFT-RETRO", usage="LOCAL_FACTORY")
        link_path = f"{HANDOVER}/receipts/{operation_id}"
        review = checked(client.get(link_path + "/purchase-review", params=FACTORY))
        source, = review["sources"]
        assert source["id"] == gift["source_id"]
        checked(client.post(link_path + "/purchase-link", json=dict(**FACTORY, request_id=str(uuid4()),
            expected_revision=review["expected_revision"], operation_ids=review["operation_ids"],
            purchase_source_id=source["id"], expected_source_revision=source["revision"],
            expected_receipt_count=source["receipt_count"])))
        receipt_row, = history(client, purchase_id=gift["source_id"])["items"]
        assert (receipt_row["id"], receipt_row["quantity"], receipt_row["amount"], receipt_row["memo_unit_price"],
                receipt_row["memo_currency"]) == (operation_id, "8", "0.00", "12", "HKD")
        assert receipt_row["order_basis"]["occupied_quantity"] == "0"
        stock, = [item for item in workspace(client)["stock"] if item["id"] == operation_id]
        assert stock["pricing"]["unit_price"] == "0" and stock["quantity"] == "8"
        from app.services.warehouse_operations import projection
        with importlib.import_module("app.db").SessionLocal() as db:
            historical, _ = projection(db, "fabric", through="2026-07-31")
            assert not historical[operation_id]["pricing"].get("unit_price")  # HKD quote only
            assert historical[operation_id]["source_type"] == "PURCHASE"
        direct_data = workbook(headers=["物料编码", "物料名称", "数量", "单位", "缸号", "单价", "计价单位", "币种"],
            rows=[["01-01-00001", "测试布料", "20", "码", "LOT-M2-2", "12", "码", "HKD"]],
            title="送货单 单号：M2-GIFT-DIRECT 2026-07-18")
        second = confirmed(client, supplier_headers, direct_data, source="M2-GIFT-DIRECT")
        further, _ = send(client, second, [linked_part(client, second, "1")])
        next_id, = further["posted_receipt_ids"]
        new_row = next(row for row in history(client, purchase_id=gift["source_id"])["items"] if row["id"] == next_id)
        assert new_row["currency"] == "CNY"
        assert (new_row["quantity"], new_row["amount"], new_row["memo_unit_price"], new_row["memo_currency"]) == ("1", "0.00", "12", "HKD")
        monthly = checked(client.get("/api/warehouse-operations/fabric/monthly", params={**FACTORY, "month": "2026-07"}))
        month_by_id = {item["id"]: item for item in monthly["details"]}
        assert (month_by_id[next_id]["unit_price"], month_by_id[next_id]["amount"]) == ("0", "0.00")
        assert (month_by_id[operation_id]["unit_price"], month_by_id[operation_id]["amount"]) == ("", "")
