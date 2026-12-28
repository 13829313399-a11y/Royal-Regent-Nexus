"""One immutable business receipt, projected to the fields used by the carton warehouse."""
from hashlib import sha256
from io import BytesIO
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonCustomer, CartonImportBatch
from app.models.customer_order_ledger import OrderLedgerSource
from app.services.carton_business_customers import source_code
from app.services.carton_customer_assignment import assigned_codes
from app.services.carton_schedule_coverage import customer_of
from app.services.carton_schedule_original import KIND, scoped_source
from app.services.carton_sites import CARTON_SITES
from app.services.carton_special_requests import allowed

FIELDS = (("source_sheet", "原工作表"), ("source_row", "原行号"), ("schedule_section", "分区"),
          ("order_type", "订单类型"), ("contract_no", "合同号"), ("source_reference", "SO"),
          ("customer_po", "客户 PO"), ("item_no", "产品编号"), ("shipping_item_no", "出货货号"),
          ("quantity", "数量"), ("carton_rule", "装箱"), ("inspection_window", "验货日期"),
          ("customer_due_date", "客户交期"))
SECTIONS = {"PENDING": "待下单", "SHIPPED": "已走货", "CANCELLED": "已取消"}


def permissions(db, user, factory, batches):
    if factory not in CARTON_SITES or not all(allowed(user, factory, op) for op in ("read", "import")):
        return set()
    candidates = [b for b in batches if b.factory_id == factory and b.import_type == "WEEKLY_SCHEDULE"
                  and b.status != "REJECTED" and b.source_sha256 and b.parse_summary.get("received_candidate")
                  and b.parse_summary.get("history_access") == "BUSINESS"
                  and not b.parse_summary.get("huakang_b_archive")]
    if not candidates:
        return set()
    codes = {customer_of(b.parse_summary) for b in candidates} - {""}
    if not allowed(user, factory, "order_adjust"):
        codes &= assigned_codes(db, user, factory)
    originals = set(db.execute(select(OrderLedgerSource.customer_code, OrderLedgerSource.sha256)
        .join(CartonCustomer, (CartonCustomer.factory_id == factory)
              & (CartonCustomer.customer_code == OrderLedgerSource.customer_code))
        .where(OrderLedgerSource.factory_id == factory, OrderLedgerSource.kind == KIND,
               CartonCustomer.status == "ACTIVE", OrderLedgerSource.customer_code.in_(codes),
               OrderLedgerSource.sha256.in_([b.source_sha256 for b in candidates]))).all())
    return {b.id for b in candidates if (customer_of(b.parse_summary), b.source_sha256) in originals}


def receipt(db, user, factory, batch_id):
    from app.services.carton_import_batches import import_batch_out
    batch = db.scalar(select(CartonImportBatch).where(
        CartonImportBatch.factory_id == factory, CartonImportBatch.id == batch_id,
        CartonImportBatch.import_type == "WEEKLY_SCHEDULE", CartonImportBatch.status != "REJECTED"))
    if not batch:
        raise HTTPException(404, "该同步批次不可用")
    item = import_batch_out(batch, summary_only=True, history_actor_id=user.id)
    if batch_id not in permissions(db, user, factory, [item]):
        raise HTTPException(403, "该批次没有可供本人下载的业务同步排期")
    data = json.loads(batch.parse_summary_json)
    code = customer_of(data)
    owner = db.scalar(select(CartonCustomer.id).where(CartonCustomer.factory_id == factory,
                                                       CartonCustomer.customer_code == code))
    expected = data["business_source"].get("customer_code")
    if not expected or source_code(db, factory, owner) != expected:
        raise HTTPException(409, "排期客户归属待核对")
    original = db.scalar(scoped_source(factory, code, batch.source_sha256).where(OrderLedgerSource.kind == KIND))
    if not original or not original.content or sha256(original.content).hexdigest() != batch.source_sha256:
        raise HTTPException(409, "本批归档文件与收件记录不符，请联系主管核对")
    rows = data.get("rows", [])
    if not rows or len(rows) != data.get("row_count") or any(r.get("schedule_customer_code") != code for r in rows):
        raise HTTPException(409, "本批排期行数或客户归属不符，请联系主管核对")
    return batch.original_filename, original.content, rows, code


def verify_intake(db, factory, customer, batch_id, expected, digest):
    """Check the saved rows inside the import transaction, before success is reported."""
    if factory not in CARTON_SITES:
        return
    db.flush()
    batch = db.scalar(select(CartonImportBatch).where(CartonImportBatch.id == batch_id,
        CartonImportBatch.factory_id == factory, CartonImportBatch.import_type == "WEEKLY_SCHEDULE",
        CartonImportBatch.status != "REJECTED"))
    data = json.loads(batch.parse_summary_json) if batch else {}
    rows = data.get("rows", [])
    if (not rows or customer_of(data) != customer or len(rows) != data.get("row_count")
            or any(r.get("schedule_customer_code") != customer for r in rows)
            or evidence(rows) != expected):
        raise HTTPException(409, "业务原表与仓库收件不一致，请核对本批排期和客户，暂未确认同步")
    archived = db.scalar(scoped_source(factory, customer, digest).where(OrderLedgerSource.kind == KIND))
    if not archived or not archived.content or sha256(archived.content).hexdigest() != digest:
        raise HTTPException(409, "本批排期归档与业务文件不符，暂未确认同步")


def evidence(rows):
    return [tuple(str(r.get("source_item_no", r.get(k)) if k == "item_no" else r.get(k))
                  for k in [*(field for field, _ in FIELDS), "source_inspection_window", "source_customer_due_date"])
            for r in rows]


def workbook(parsed, stored):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.utils import get_column_letter

    rows = parsed.get("rows", [])
    if evidence(rows) != evidence(stored):
        raise HTTPException(409, "本批业务原表与仓库收件明细不符，已停止下载，请联系主管核对")
    book = Workbook(write_only=True)
    sheet = book.create_sheet("同步排期")
    sheet.freeze_panes = "C2"
    for i, width in enumerate((24, 10, 13, 15, 20, 22, 22, 20, 20, 12, 13, 20, 20), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    sheet.append([name for _, name in FIELDS])
    for row in rows:
        cells = []
        for key, _ in FIELDS:
            value = row.get(key)
            if key == "schedule_section":
                value = SECTIONS.get(value, value)
            elif key in ("inspection_window", "customer_due_date"):
                value = value or row.get("source_" + key)
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    sheet.auto_filter.ref = f"A1:M{len(rows) + 1}"
    result = BytesIO()
    book.save(result)
    return result.getvalue()
