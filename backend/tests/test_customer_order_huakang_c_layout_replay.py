from copy import deepcopy
from io import BytesIO

from openpyxl import load_workbook
import pytest
from sqlalchemy import func, select

from app.api.customer_order import _export_mapped_customer_schedule
from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerVersion
from app.services import customer_order_ledger as ledger
from app.services.customer_order_huakang_c import get_huakang_c_customer_mapping
from app.services.customer_order_unified import TARGET_TEMPLATE
from test_customer_order_ledger import db, engine
from test_customer_order_disney_new_formats import make_pdf
from test_customer_order_huaxing_unified import data, template


def _previews(customer):
    spec = get_huakang_c_customer_mapping(customer)
    native = {
        "factory_id": "huakang-c",
        "customer_code": customer,
        "rows": [{
            "id": "huakang-c-order-1",
            "reference_no": "000013",
            "contract_no": "000013",
            "po_no": "006021",
            "product_no": "000041-02",
            "quantity": "100",
            "unit_price_hkd": "4.65",
            "source_po_file_name": "original.pdf",
            "target_template": TARGET_TEMPLATE,
        }],
    }
    readable = deepcopy(native)
    readable["rows"][0].update(
        id="pending-0-test-huakang-c-order-1", reference_no="", date_code="",
        product_version="", shipping_item="", edu_reservation_row="", target_template=spec.target_template,
    )
    return readable, native


def _save(db, preview, *, content=b"original", controls=None):
    result = ledger.import_preview(
        db, preview=preview,
        files=[("original.pdf", content, "formal"), ("排期.xlsx", b"schedule", "schedule")],
        source_kind="formal", actor="业务验收", reason="核对订单", controls=controls or {},
    )
    db.commit()
    return result


@pytest.mark.parametrize("customer", ["index", "jazwares", "strottman"])
@pytest.mark.parametrize("first_is_readable", [True, False])
def test_switching_layout_reuses_the_same_linked_po(db, customer, first_is_readable):
    readable, native = _previews(customer)
    first, second = (readable, native) if first_is_readable else (native, readable)
    initial = _save(db, first)
    assert initial["created_count"] == 1
    before = initial["items"][0]
    for order in (second, first, second):
        replay = _save(db, order)
        assert replay["created_count"] == 0
        assert replay["items"][0]["id"] == before["id"]
        assert replay["items"][0]["data"] == before["data"]
    assert db.scalar(select(func.count()).select_from(OrderLedgerLine)) == 1
    assert db.scalar(select(func.count()).select_from(OrderLedgerVersion)) == 1


@pytest.mark.parametrize("difference", ["source", "price", "quantity", "full_sku", "manual", "existing_date_code"])
def test_layout_replay_does_not_hide_a_material_difference(db, difference):
    readable, native = _previews("index")
    content, controls = b"original", {}
    if difference == "source":
        content = b"another PO with the same name"
    elif difference == "price":
        native["rows"][0]["unit_price_hkd"] = "4.70"
    elif difference == "quantity":
        native["rows"][0]["quantity"] = "110"
    elif difference == "full_sku":
        native["rows"][0]["product_no"] = "000041-03"
    elif difference == "manual":
        controls["manual_overrides"] = [{"row_id": "huakang-c-order-1", "field": "date_code"}]
    elif difference == "existing_date_code":
        readable["rows"][0]["date_code"] = "B01"
    initial = _save(db, readable)
    result = _save(db, native, content=content, controls=controls)
    assert result["created_count"] == 1
    assert result["items"][0]["id"] != initial["items"][0]["id"]
    assert db.scalar(select(func.count()).select_from(OrderLedgerLine)) == 2


def test_unified_download_writes_recognized_prices_only_to_new_summary_rows():
    workbook = template("index")
    for sheet in workbook:
        for row in range(4, sheet.max_row + 1):
            if sheet.cell(row, 1).value == "取消单":
                sheet.cell(row, 1).value = None
        sheet["A8"] = "取消单"
    workbook["ITEM表"]["E4"], workbook["ITEM表"]["H4"] = "OLD", "OTHER"
    for name in ("接单表", "正单评审表"):
        workbook[name]["D4"], workbook[name]["G4"], workbook[name]["N4"] = "OLD", "OTHER", 123
    po = make_pdf("""INDEX PROMOTIONS
Purchase Order No. PO-INDEX-1
Date 7/1/2026
Ex-Factory 8/1/2026
Qty Units Description Unit Price TOTAL
1234 Product Header
480 pcs. - INDEX Toy $2.00 $960.00
48 pcs/carton
SubTotal""")
    output, _, preview = _export_mapped_customer_schedule(
        customer_code="index", factory_id="huakang-c", received_date="2026-07-01",
        po_files=[("original.pdf", po)], schedule_file_name="排期.xlsx", schedule_content=data(workbook),
    )
    assert preview["target_template"] == TARGET_TEMPLATE
    result = load_workbook(BytesIO(output))
    assert result["ITEM表"]["H5"].value == "1234"
    for name in ("接单表", "正单评审表"):
        sheet = result[name]
        assert sheet["N4"].value == 123
        assert sheet["N5"].value == 15.5
        assert sheet["O5"].value == 7440
        assert sheet["P5"].value is None
