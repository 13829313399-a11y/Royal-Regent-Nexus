"""Carry outstanding paper demand into a month opening without posting old receipts."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import json

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.models.carton_procurement import CartonAuditEvent, CartonOrder
from app.models.carton_master import CartonMasterRecord
from app.schemas.carton_procurement import CartonOrderCreate, CartonOrderLineCreate
from app.services import carton_procurement as core
from app.services.carton_customer_assignment import ensure_customer_operation
from app.services.carton_material_identity import dimension_unit, normalize_order_specification
from app.services.carton_opening_purchase_file import FIELDS
from app.services.carton_order_import import customer_for, digest
from app.services.carton_supplier_portal import fixed_supplier


ORDER_KINDS = {"": "REGULAR", "正单": "REGULAR", "样板": "SAMPLE", "样板单": "SAMPLE", "杂单": "WORKSHOP_MISC", "车间杂单": "WORKSHOP_MISC"}
LINE_EVENT = "OPENING_PURCHASE_LINE"
BATCH_EVENT = "OPENING_PURCHASES_IMPORTED"


def number(row, field, places):
    try:
        value = Decimal(row[field])
        if not value.is_finite() or value < 0 or value >= Decimal(10) ** (18 - places) or value != value.quantize(Decimal(1).scaleb(-places)):
            raise ValueError
        return value
    except (ValueError, InvalidOperation):
        raise ValueError(f"{FIELDS[field]}须填写非负数，最多 {places} 位小数") from None


def paper(row):
    required = ("packaging_type", "paper_quality", "specification", "dimension_unit", "unit", "currency")
    for field in required:
        if not row[field]:
            raise ValueError(f"缺少{FIELDS[field]}")
    ordered = number(row, "ordered_quantity", 4)
    received = number(row, "received_quantity", 4)
    if ordered == 0 or received > ordered:
        raise ValueError("原订数量须大于零，切前已收不能超过原订数量")
    declared = dimension_unit(row["dimension_unit"], standalone=True)
    embedded = dimension_unit(row["specification"])
    if not declared or (embedded and embedded != declared):
        raise ValueError("尺寸单位须为厘米、毫米或英寸，并与规格一致")
    line = CartonOrderLineCreate(
        packaging_type=row["packaging_type"], paper_quality=row["paper_quality"],
        specification=normalize_order_specification(row["specification"], row["packaging_type"]),
        dimension_unit="in" if declared == "inch" else declared, unit=row["unit"], required_quantity=ordered,
        unit_price=number(row, "unit_price", 6), currency=core.normalize_currency(row["currency"]),
        price_source="opening_purchase", item_no=row["item_no"] or None,
    )
    return line, received


def prepare_order(db, user, factory, supplier, rows):
    first = rows[0]
    kind = ORDER_KINDS.get(first["kind"])
    if not kind:
        raise ValueError("订单类型请填写正单、样板或杂单")
    header = ["order_no", "kind", "customer", "contract_no", "customer_po", "order_date", "due_date", "product_quantity", "requester", "workshop"]
    if kind == "REGULAR":
        header.append("item_no")
    if any(row[f] != first[f] for row in rows for f in header):
        raise ValueError("同一张原采购单的订单主资料不一致")
    order_no = first["order_no"]
    if not order_no or len(order_no) > 64 or any(c in order_no for c in "/\\") or any(ord(c) < 32 for c in order_no):
        raise ValueError("原采购单号为空、超长或包含不能定位原单的字符")
    customer = customer_for(db, factory, first["customer"]) if first["customer"] else None
    code = customer.customer_code if customer else ""
    ensure_customer_operation(db, user, factory, code)
    workshop = ""
    if first["workshop"]:
        workshop = db.scalar(select(CartonMasterRecord.id).where(CartonMasterRecord.kind == "WORKSHOP",
            CartonMasterRecord.factory_id == factory, CartonMasterRecord.code == first["workshop"],
            CartonMasterRecord.status == "ACTIVE"))
        if not workshop:
            raise ValueError("领用车间须填写本厂已启用的名称")
    if kind == "REGULAR":
        if not customer or not first["contract_no"] or not first["item_no"]:
            raise ValueError("正单须填写客户、合同号和货号")
        core.master_data.validate_order(db, factory, code, first["contract_no"], first["item_no"], customer_po=first["customer_po"])
        core._validate_customer_po_identity(db, factory, code, first["contract_no"], first["item_no"], first["customer_po"])
    items = []
    amounts = []
    seen = set()
    source_lines = set()
    for row in rows:
        try:
            line, received = paper(row)
        except ValueError as exc:
            raise ValueError(f"第 {row['row_number']} 行：{exc}") from exc
        source_line = row["source_line"]
        signature = (line.model_dump_json(), received, source_line)
        if signature in seen or (source_line and source_line in source_lines):
            raise ValueError(f"第 {row['row_number']} 行重复，请核对原单纸品行号")
        seen.add(signature)
        source_lines.add(source_line)
        items.append(line)
        amounts.append(received)
    if not any(line.required_quantity > received for line, received in zip(items, amounts, strict=True)):
        raise ValueError("原单全部纸品已收齐，不属于在途采购期初")
    if first["order_date"] > first["cutoff"]:
        raise ValueError("切账时原采购单尚未下单，请核对原下单日期")
    payload = CartonOrderCreate(factory_id=factory, order_kind=kind, supplier_id=supplier.id,
        customer_code=code, customer_name=customer.customer_name if customer else "", customer_po=first["customer_po"],
        contract_no=first["contract_no"], item_no=first["item_no"], quantity_basis="EXPLICIT",
        product_order_quantity=first["product_quantity"] or None, order_date=first["order_date"],
        due_date=first["due_date"], plan_date_manual=True, lines=items,
        requester_name=first["requester"], workshop_id=workshop)
    return payload, amounts


def run(db, user, factory, rows, file_hash, expected=None):
    supplier = fixed_supplier(db, factory)
    cutoffs = {row["cutoff"] for row in rows}
    try:
        cutoff = date.fromisoformat(rows[0]["cutoff"])
        if len(cutoffs) != 1 or cutoff.isoformat() != rows[0]["cutoff"] or cutoff.day != 1 or cutoff > core.business_now().date():
            raise ValueError
    except ValueError:
        raise HTTPException(422, "整批须填写同一已到达的月首切账日") from None
    from app.services.carton_cutover_date import check
    check(db, factory, cutoff.isoformat())
    groups = defaultdict(list)
    for row in rows:
        groups[row["order_no"].casefold()].append(row)
    batch_id = digest([factory, file_hash])
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_id == batch_id, CartonAuditEvent.event_type == BATCH_EVENT))
    result = dict(rows=[], errors=[], warnings=[], fingerprint="", cutoff_date=cutoff.isoformat(), order_count=len(groups), imported_count=0)
    if previous:
        sources = json.loads(previous.detail_json)
        for customer in sources["customers"]:
            ensure_customer_operation(db, user, factory, customer)
        result["fingerprint"] = sources["fingerprint"]
        if expected is not None and expected != result["fingerprint"]:
            raise HTTPException(409, "此确认指纹与已承接的文件不符，请重新预览")
        result["warnings"].append("这份在途期初已导入，可回台账核对原采购单。")
        return result
    prepared = []
    for group in groups.values():
        first = group[0]
        try:
            payload, amounts = prepare_order(db, user, factory, supplier, group)
            if db.scalar(select(CartonOrder.id).where(CartonOrder.factory_id == factory,
                    func.lower(CartonOrder.order_no) == first["order_no"].lower())):
                raise ValueError("同厂原采购单号已存在，请核对原单")
        except (ValueError, HTTPException) as exc:
            if isinstance(exc, HTTPException) and exc.status_code == 403:
                raise
            message = exc.detail if isinstance(exc, HTTPException) else exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            result["errors"].append(f"第 {first['row_number']} 行原单 {first['order_no']}：{message}")
            continue
        prepared.append((first["order_no"], payload, amounts))
        for line, received in zip(payload.lines, amounts, strict=True):
            result["rows"].append(dict(order_no=first["order_no"], customer_code=payload.customer_code,
                contract_no=payload.contract_no, item_no=line.item_no or payload.item_no, packaging_type=line.packaging_type,
                paper_quality=line.paper_quality, specification=line.specification, dimension_unit=line.dimension_unit,
                ordered_quantity=str(line.required_quantity), received_quantity=str(received),
                remaining_quantity=str(line.required_quantity - received), unit=line.unit,
                unit_price=str(line.unit_price), currency=line.currency, due_date=payload.due_date))
    result["fingerprint"] = digest([batch_id, supplier.id, [
        (order_no, body.model_dump(mode="json"), amounts) for order_no, body, amounts in prepared]])
    if expected is None:
        return result
    if result["errors"]:
        raise HTTPException(409, "；".join(result["errors"]))
    if result["fingerprint"] != expected:
        raise HTTPException(409, "文件、厂区或原单映射已变化，请重新预览")
    try:
        for order_no, payload, amounts in prepared:
            order = core.create_order(db, payload, user, order_no=order_no, commit=False, audit_event="OPENING_PURCHASE_IMPORTED")
            core.register_placed_order_baseline(db, order, user, cutoff=cutoff.isoformat())
            for line, received, source in zip(core._order_lines(db, order.id), amounts, groups[order_no.casefold()], strict=True):
                core._audit(db, user, factory, LINE_EVENT, "carton_order_line", line.id,
                    {"cutoff_date": cutoff.isoformat(), "received": str(received), "source_hash": file_hash,
                     "original_line": source["source_line"], "sheet_row": source["row_number"]})
            if any(amounts):
                order.status = "PARTIALLY_RECEIVED"
        core._audit(db, user, factory, BATCH_EVENT, "carton_opening_purchases", batch_id,
            {"cutoff_date": cutoff.isoformat(), "customers": sorted({body.customer_code for _, body, _ in prepared}),
             "order_count": len(prepared), "file_sha256": file_hash, "fingerprint": result["fingerprint"]})
        db.commit()
    except Exception:
        db.rollback()
        raise
    result["imported_count"] = len(prepared)
    return result


def opening_lines(db, ids):
    if not ids:
        return {}
    entries = db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json).where(
        CartonAuditEvent.entity_type == "carton_order_line", CartonAuditEvent.event_type == LINE_EVENT,
        CartonAuditEvent.entity_id.in_(ids)))
    return {key: json.loads(detail) for key, detail in entries}


def check_receipt_date(db, line_ids, acceptance_date):
    if acceptance_date and any(entry["cutoff_date"] > acceptance_date for entry in opening_lines(db, line_ids).values()):
        raise HTTPException(409, "切账前已收数量已随期初承接，请核对本次实际验收日期")
