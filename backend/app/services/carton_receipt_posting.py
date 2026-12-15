"""Create, confirm and reverse warehouse receipts in their original transaction."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonImportBatch, CartonInventoryMovement, CartonOrder, CartonOrderLine,
    CartonReceipt, CartonReceiptLine, CartonSupplier,
)
from app.models.carton_supplier_portal import SupplierShipment
from app.schemas.carton_procurement import (
    CartonLocationAllocation, CartonReceiptConfirmRequest, CartonReceiptCreate,
    CartonReceiptLineOut, CartonReceiptOut, CartonReceiptReverseRequest,
)
from app.services import carton_positions as positions
from app.services.auth import AuthContext
from app.services.carton_customer_assignment import (
    can_receive_all_customers, customer_predicate, ensure_receipt_customer,
    unrestricted as unrestricted_customer,
)
from app.services.carton_dimensions import dimension_unit_for_display, specification_unit
from app.services.carton_inventory_valuation import cost_key, load_valuation
from app.services.carton_order_entry import _order_lines, _require_receipt_material
from app.services.carton_order_ledger import _pending_received_by_line
from app.services.carton_procurement_customers import get_active_customer, get_active_supplier
from app.services.carton_procurement_imports import DELIVERY_IMPORT_PARSER_VERSION
from app.services.carton_procurement_shared import (
    CARTON_DEFAULT_SUPPLIER_CODE, _new_number, normalize_currency, paper_item_no, quantity,
    require_carton_factory,
)
from app.services.carton_replenishment import fulfilled_by_line


def _ensure_receipt_capacity(
    db: Session,
    order_lines: dict[str, CartonOrderLine],
    additional: dict[str, Decimal],
) -> None:
    # Call only under the factory lock. Pending documents reserve effective quantities;
    # at confirmation the current document is already included in pending, not added twice.
    line_ids = list(order_lines)
    posted = fulfilled_by_line(db, line_ids)
    pending = _pending_received_by_line(db, line_ids)
    for line_id, line in order_lines.items():
        received = posted.get(line_id, Decimal(0))
        reserved = pending.get(line_id, Decimal(0))
        incoming = additional.get(line_id, Decimal(0))
        if received + reserved + incoming > line.required_quantity:
            order = db.get(CartonOrder, line.order_id)
            label = f"{order.contract_no} / {order.item_no}" if order else "订单"
            raise HTTPException(status_code=409, detail=(
                f"{label} · {line.packaging_type} {line.paper_quality}：累计收料超过订单需求。"
                f"需求 {line.required_quantity}，已入库 {received}，待确认 {reserved}，"
                f"本次新增 {incoming} {line.unit}。请先核对或作废多余的待确认收料单。"
            ))


def _unordered_specification(specification: str, dimension_unit: str) -> str:
    # The unit belongs to the immutable standalone material identity. Never
    # reinterpret existing unmarked stock or duplicate a suffix on re-entry.
    raw = specification.strip()
    stated_unit, base = specification_unit(raw)
    if stated_unit and stated_unit != dimension_unit:
        raise HTTPException(status_code=422, detail="规格中的尺寸单位与所选单位不一致，请核对")
    if specification_unit(base)[0] or re.search(r"\d\s*(?:\[[A-Za-z]+\]|[A-Za-z]{1,12})$", base):
        raise HTTPException(status_code=422, detail="无落单规格只支持cm或in尺寸单位")
    if not base:
        raise HTTPException(status_code=422, detail="无落单入库必须填写有效规格")
    raw = base
    base = re.sub(r"\s*[×xX*]\s*", " × ", raw)
    result = f"{base} [{dimension_unit}]"
    if len(result) > 255:
        raise HTTPException(status_code=422, detail="无落单规格含尺寸单位后不能超过255字")
    return result


def create_receipt(db: Session, payload: CartonReceiptCreate, user: AuthContext) -> CartonReceipt:
    from app.services.carton_procurement import _lock_receipt_factory, ensure_receipt_operation

    if not payload.post_immediately:
        return _create_receipt(db, payload, user)
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    scope = json.dumps([factory_id, user.id, payload.request_id], separators=(",", ":"))
    event_id = f"CAE-RCP-{hashlib.sha256(scope.encode()).hexdigest()}"
    fingerprint_payload = payload.model_dump(mode="json", exclude={"request_id"})
    if fingerprint_payload.get("legacy_correction_receipt_id") is None:
        fingerprint_payload.pop("legacy_correction_receipt_id", None)
    for paper in fingerprint_payload.get("lines", []):
        if not paper.get("supplier_extra_line_id"):
            paper.pop("supplier_extra_line_id", None)
        if not paper.get("special_source_line_id"):
            paper.pop("special_source_line_id", None)
    fingerprint = hashlib.sha256(json.dumps(fingerprint_payload,
        sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous is not None:
        if json.loads(previous.detail_json).get("request", {}).get("fingerprint") != fingerprint:
            raise HTTPException(status_code=409, detail="本次提交标识已用于不同的收料内容，请核对原入库结果")
        receipt = db.get(CartonReceipt, previous.entity_id)
        ensure_receipt_operation(db, user, factory_id, _receipt_lines(db, receipt.id))
        return receipt
    try:
        receipt = _create_receipt(db, payload, user, commit=False)
        confirm_receipt(db, receipt.id, CartonReceiptConfirmRequest(
            factory_id=factory_id, expected_revision=receipt.revision, split_confirmation=payload.split_confirmation), user, commit=False)
        event = db.scalar(select(CartonAuditEvent).where(
            CartonAuditEvent.entity_id == receipt.id, CartonAuditEvent.event_type == "RECEIPT_CONFIRMED"))
        event.id = event_id
        detail = json.loads(event.detail_json)
        detail["request"] = {"fingerprint": fingerprint}
        event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)
        db.commit()
        db.refresh(receipt)
        return receipt
    except Exception:
        db.rollback()
        raise


def _ensure_delivery_import_evidence(db, factory_id, batch_id):
    if batch_id:
        batch = db.get(CartonImportBatch, batch_id)
        if not batch or batch.factory_id != factory_id or batch.import_type != "DELIVERY_NOTE" or batch.status == "REJECTED":
            raise HTTPException(422, "送货导入批次不存在、已撤回或不属于当前厂区")
        try:
            summary = json.loads(batch.parse_summary_json or "{}")
        except (TypeError, json.JSONDecodeError):
            summary = {}
        if summary.get("parser_version") != DELIVERY_IMPORT_PARSER_VERSION:
            raise HTTPException(409, "历史送货预览未经过完整物料校验，请重新导入原文件后复核")


def _create_receipt(db: Session, payload: CartonReceiptCreate, user: AuthContext, *, commit: bool = True, supplier_shipment_id: str | None = None, corrects_receipt_id: str | None = None, shipment_batch_key: str | None = None, supplier_classified_customers: dict[str, str] | None = None) -> CartonReceipt:
    from app.services.carton_procurement import _audit, _lock_receipt_factory, now_text, uuid4

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    from app.services.carton_print_split import guard_receipts
    guard_receipts(db, factory_id, [line.order_line_id for line in payload.lines if line.order_line_id])
    receipt_locations = positions.selected_locations(db, factory_id, (
        part.location_id for line in payload.lines for part in line.location_allocations))
    classified_customers = supplier_classified_customers or {}
    if classified_customers and (not supplier_shipment_id or not set(classified_customers).issubset({"__SAMPLE__", "__WORKSHOP_MISC__", "__SUPPLIER_GIFT__"})):
        raise HTTPException(422, "无单分类须沿原供应商送货单核实")
    legacy_correction = None
    if payload.legacy_correction_receipt_id:
        from app.services.carton_special_requests import validate_legacy_correction
        legacy_correction = validate_legacy_correction(db, user, payload)
    extra_ids = {line.supplier_extra_line_id for line in payload.lines if line.supplier_extra_line_id}
    if extra_ids:
        if not supplier_shipment_id:
            raise HTTPException(422, "额外行必须沿原供应商送货单验收")
        from app.models.carton_supplier_portal import SupplierShipmentUnmatchedLine
        valid = set(db.scalars(select(SupplierShipmentUnmatchedLine.id).where(
            SupplierShipmentUnmatchedLine.shipment_id == supplier_shipment_id,
            SupplierShipmentUnmatchedLine.id.in_(extra_ids))))
        if valid != extra_ids or any(line.order_line_id for line in payload.lines if line.supplier_extra_line_id):
            raise HTTPException(422, "额外行归属与原供应商送货单不一致")
    if any(line.special_source_line_id for line in payload.lines):
        raise HTTPException(422, "历史特殊单只供查证，不能作为新收料来源")
    if any(line.source_type == "AD_HOC" for line in payload.lines) and not supplier_shipment_id and not corrects_receipt_id and not legacy_correction:
        raise HTTPException(422, "无来源到货须先异常核实并关联有效需求，不可直接按样板或赠送入库")
    if any(line.unordered_receipt for line in payload.lines) and not corrects_receipt_id and not legacy_correction:
        raise HTTPException(422, "无来源到货须先异常核实并关联有效需求，不可新建无落单应付")
    has_unordered = any(line.unordered_receipt for line in payload.lines)
    supplier_id = payload.supplier_id
    if has_unordered and not supplier_id:
        supplier_id = db.scalar(select(CartonSupplier.id).where(
            CartonSupplier.factory_id == factory_id,
            CartonSupplier.supplier_code == CARTON_DEFAULT_SUPPLIER_CODE,
            CartonSupplier.status == "ACTIVE"))
        if not supplier_id:
            raise HTTPException(status_code=409, detail="当前厂区尚未配置有效固定纸箱供应商")
    supplier = get_active_supplier(db, factory_id, supplier_id)
    if has_unordered and supplier.supplier_code != CARTON_DEFAULT_SUPPLIER_CODE:
        raise HTTPException(status_code=422, detail="无落单入库只能使用当前厂区固定纸箱供应商")
    _ensure_delivery_import_evidence(db, factory_id, payload.import_batch_id)
    from app.services.carton_supplier_settlement import date_check, ensure_open
    if payload.acceptance_date:
        date_check(payload.acceptance_date)
        ensure_open(db, factory_id, supplier.id, payload.acceptance_date[:7])
    formal_inputs = [line for line in payload.lines if line.source_type == "FORMAL_ORDER"]
    line_ids = [line.order_line_id for line in formal_inputs if line.order_line_id]
    from app.services.carton_opening_purchases import check_receipt_date
    check_receipt_date(db, line_ids, payload.acceptance_date)
    from app.services.carton_material_correction import guard_lines
    guard_lines(db, factory_id, line_ids)
    registered_shipment = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == factory_id,
        SupplierShipment.supplier_id == supplier.id, SupplierShipment.delivery_note_no == payload.delivery_note_no))
    from app.models.carton_special_requests import SpecialShipment
    # One coordinated original note can legitimately contain both formal and
    # special children. Only its exact immutable formal link permits this path.
    from app.models.carton_special_requests import UnifiedDelivery
    from app.services.carton_source_links import delivery_children
    unified_note = db.scalar(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory_id,
        UnifiedDelivery.supplier_id == supplier.id, UnifiedDelivery.delivery_note_no == payload.delivery_note_no))
    unified_formal = bool(unified_note and supplier_shipment_id and
        delivery_children(db, unified_note).get("formal_id") == supplier_shipment_id)
    if db.scalar(select(SpecialShipment.id).where(SpecialShipment.factory_id == factory_id,
        SpecialShipment.supplier_id == supplier.id, SpecialShipment.delivery_note_no == payload.delivery_note_no)) and not unified_formal:
        raise HTTPException(409, "该送货单号已有历史收料来源，请查证原单，避免重复入库")
    if registered_shipment and (registered_shipment.id != supplier_shipment_id or registered_shipment.status != "SENT"):
        raise HTTPException(409, "此送货单已由供应商登记，请从供应商协同管理核实实际收到，不可重复人工登记")
    if supplier_shipment_id and (not registered_shipment or registered_shipment.id != supplier_shipment_id):
        raise HTTPException(409, "供应商发货关联与送货单不一致")
    receipt_note_no = payload.delivery_note_no
    if legacy_correction:
        receipt_note_no = f"{legacy_correction.delivery_note_no[:90]}#LC-{uuid4().hex[:16]}"
    if shipment_batch_key:
        import hashlib
        if not registered_shipment or registered_shipment.id != supplier_shipment_id:
            raise HTTPException(409, "分次入库必须关联原供应商送货单")
        receipt_note_no = f"{payload.delivery_note_no[:96]}#B-{hashlib.sha256(shipment_batch_key.encode()).hexdigest()[:16]}"
    if corrects_receipt_id:
        previous = db.get(CartonReceipt, corrects_receipt_id)
        if not registered_shipment or registered_shipment.receipt_id != corrects_receipt_id or not previous or previous.factory_id != factory_id or previous.supplier_id != supplier.id or previous.status != "REVERSED":
            raise HTTPException(409, "更正必须关联本送货单已冲销的上一张收料")
        # Keep vendor note unique and unchanged; internal receipt revisions get a distinct evidence number.
        receipt_note_no = f"{payload.delivery_note_no[:96]}#C-{previous.id[-12:]}"
    if not supplier_shipment_id:
        from app.services.carton_supplier_portal import outstanding
        if any(quantity > 0 for quantity in outstanding(db, line_ids).values()):
            raise HTTPException(409, "本次纸品已有供应商在途发货，请先在供应商协同管理核实，避免重复入库")
    if len(line_ids) != len(set(line_ids)):
        raise HTTPException(status_code=422, detail="同一张收料单不能重复填写同一订单明细")
    order_lines = list(db.scalars(
        select(CartonOrderLine).where(
            CartonOrderLine.factory_id == factory_id,
            CartonOrderLine.id.in_(line_ids),
        )
    ).all()) if line_ids else []
    by_id = {line.id: line for line in order_lines}
    if len(by_id) != len(line_ids):
        raise HTTPException(status_code=422, detail="存在不属于当前厂区或不存在的纸箱订单明细")
    orders = {
        order.id: order
        for order in db.scalars(
            select(CartonOrder).where(CartonOrder.id.in_({line.order_id for line in order_lines}))
        ).all()
    }
    for order in orders.values():
        ensure_receipt_customer(db, user, factory_id, order.customer_code)
    for line in payload.lines:
        if line.source_type != "FORMAL_ORDER":
            ensure_receipt_customer(db, user, factory_id, line.customer_code)
    ineligible_orders = [
        order.order_no
        for order in orders.values()
        if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}
    ]
    if any(order.supplier_id != supplier.id for order in orders.values()):
        raise HTTPException(status_code=422, detail="收料供应商必须与关联订单的供应商一致，请分供应商登记")
    if ineligible_orders:
        raise HTTPException(
            status_code=409,
            detail=f"订单 {', '.join(sorted(ineligible_orders))} 必须先确认并锁定，且保持待收料状态，才能登记收料",
        )
    from app.services.carton_material_correction import latest_approved
    for input_line in formal_inputs:
        line = by_id[input_line.order_line_id]
        correction = latest_approved(db, factory_id, line.id)
        if correction and input_line.material_correction_id != correction['id']:
            raise HTTPException(409, '纸品资料已经双方确认更正，请关闭旧收料草稿，刷新订单后重新核实入库')
        _require_receipt_material(line)
    _ensure_receipt_capacity(db, by_id, {
        line.order_line_id: quantity(line.received_quantity - line.damaged_quantity
                                     - line.rejected_quantity - line.unusable_quantity)
        for line in formal_inputs
    })
    ad_hoc_customers = {
        customer_code: get_active_customer(db, factory_id, customer_code)
        for customer_code in {
            line.customer_code
            for line in payload.lines
            if line.source_type == "AD_HOC" and not line.unordered_receipt and line.customer_code not in classified_customers
        }
    }

    receipt_id = f"CTR-{uuid4().hex}"
    timestamp = now_text()
    receipt = CartonReceipt(
        id=receipt_id,
        factory_id=factory_id,
        receipt_no=_new_number("RC"),
        delivery_note_no=receipt_note_no,
        delivery_date=payload.delivery_date,
        acceptance_date=payload.acceptance_date,
        supplier_id=supplier.id,
        supplier_name_snapshot=supplier.supplier_name,
        import_batch_id=payload.import_batch_id,
        status="PENDING_CONFIRMATION",
        note=payload.note,
        revision=1,
        created_by=user.id,
        created_by_name=user.display_name,
        confirmed_by="",
        confirmed_by_name="",
        created_at=timestamp,
        updated_at=timestamp,
        confirmed_at="",
    )
    db.add(receipt)
    for index, input_line in enumerate(payload.lines, start=1):
        replacement_link = None
        effective = quantity(
            input_line.received_quantity
            - input_line.damaged_quantity
            - input_line.rejected_quantity
            - input_line.unusable_quantity
        )
        if input_line.source_type == "FORMAL_ORDER":
            if input_line.order_line_id is None:
                raise HTTPException(status_code=422, detail="正式订单收料必须关联订单明细")
            order_line = by_id[input_line.order_line_id]
            order = orders[order_line.order_id]
            from app.services.carton_replenishment_receipts import select_link
            replacement_link = select_link(db, factory_id, order_line, effective, input_line.replenishment_issue_id)
            from app.services.carton_material_correction import receipt_specification
            snapshot = {
                "order_line_id": order_line.id,
                "customer_code": order.customer_code,
                "customer_name": order.customer_name,
                "contract_no": order.contract_no,
                "item_no": paper_item_no(order, order_line),
                "packaging_type": order_line.packaging_type,
                "paper_quality": order_line.paper_quality,
                "specification": receipt_specification(db, order_line),
                "unit": order_line.unit,
                "unit_price": (
                    input_line.unit_price
                    if input_line.unit_price is not None
                    else order_line.unit_price
                ),
                "currency": order_line.currency,
            }
        else:
            customer = ad_hoc_customers.get(input_line.customer_code) if not input_line.unordered_receipt else None
            snapshot = {
                "order_line_id": None,
                "customer_code": "__UNORDERED__" if input_line.unordered_receipt else input_line.customer_code if input_line.customer_code in classified_customers else customer.customer_code,
                "customer_name": "无落单入库" if input_line.unordered_receipt else classified_customers[input_line.customer_code] if input_line.customer_code in classified_customers else customer.customer_name,
                "contract_no": input_line.contract_no if input_line.unordered_receipt or input_line.supplier_extra_line_id else (input_line.contract_no or payload.delivery_note_no),
                "item_no": input_line.item_no,
                "packaging_type": input_line.packaging_type,
                "paper_quality": input_line.paper_quality,
                "specification": _unordered_specification(input_line.specification, input_line.dimension_unit) if input_line.unordered_receipt else input_line.specification,
                "unit": input_line.unit,
                "unit_price": input_line.unit_price or Decimal(0),
                "currency": normalize_currency(input_line.currency),
            }
        if replacement_link:
            if replacement_link["responsibility"] == "SUPPLIER":
                snapshot["unit_price"] = Decimal(replacement_link["inventory_unit_price"])
            else:
                replacement_link["settlement_unit_price"] = str(snapshot["unit_price"])
            replacement_link["inventory_unit_price"] = str(snapshot["unit_price"])
        receipt_line_id = f"CRL-{uuid4().hex}"
        db.add(
            CartonReceiptLine(
                id=receipt_line_id,
                factory_id=factory_id,
                receipt_id=receipt_id,
                line_no=index,
                source_type=input_line.source_type,
                order_line_id=snapshot["order_line_id"],
                customer_code=snapshot["customer_code"],
                customer_name=snapshot["customer_name"],
                contract_no=snapshot["contract_no"],
                item_no=snapshot["item_no"],
                packaging_type=snapshot["packaging_type"],
                paper_quality=snapshot["paper_quality"],
                specification=snapshot["specification"],
                delivered_quantity=input_line.delivered_quantity,
                received_quantity=input_line.received_quantity,
                damaged_quantity=input_line.damaged_quantity,
                rejected_quantity=input_line.rejected_quantity,
                unusable_quantity=input_line.unusable_quantity,
                effective_quantity=effective,
                unit=snapshot["unit"],
                unit_price=snapshot["unit_price"],
                currency=snapshot["currency"],
                location=input_line.location,
                location_allocations_json=json.dumps(positions.validate_allocations(db, factory_id,
                    [a.model_dump(mode="json") for a in input_line.location_allocations], effective, locations=receipt_locations)),
                feedback_note=input_line.feedback_note,
            )
        )
        if snapshot["unit_price"] == 0 and (not replacement_link or replacement_link.get("responsibility") != "SUPPLIER"):
            from app.services.carton_receipt_pricing import EVENT as ZERO_PRICE_EVENT
            _audit(db, user, factory_id, ZERO_PRICE_EVENT, "carton_receipt_line", receipt_line_id,
                   {"receipt_id": receipt_id, "zero_price_kind": input_line.zero_price_kind or "PENDING"})
        if replacement_link:
            from app.services.carton_replenishment_receipts import EVENT as REPLENISHMENT_LINK_EVENT
            _audit(db, user, factory_id, REPLENISHMENT_LINK_EVENT, "carton_receipt_line", receipt_line_id,
                   {**replacement_link, "receipt_id": receipt_id, "order_line_id": input_line.order_line_id})
        elif input_line.source_type == "FORMAL_ORDER":
            from app.services.carton_replenishment_receipts import NORMAL_EVENT
            _audit(db, user, factory_id, NORMAL_EVENT, "carton_receipt_line", receipt_line_id,
                   {"receipt_id": receipt_id, "order_line_id": input_line.order_line_id, "quantity": str(effective)})
    _audit(
        db,
        user,
        factory_id,
        "RECEIPT_DRAFT_CREATED",
        "carton_receipt",
        receipt_id,
        {
            "delivery_note_no": payload.delivery_note_no,
            "line_count": len(payload.lines),
            "formal_order_line_count": len(formal_inputs),
            "ad_hoc_line_count": len(payload.lines) - len(formal_inputs),
            "inventory_posted": False,
        },
    )
    if legacy_correction:
        _audit(db, user, factory_id, "LEGACY_RECEIPT_REENTERED", "carton_receipt", legacy_correction.id,
            {"replacement_receipt_id": receipt_id, "original_receipt_id": legacy_correction.id})
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该供应商送货单号已经登记") from exc
    db.refresh(receipt)
    return receipt


def _receipt_lines(db: Session, receipt_id: str) -> list[CartonReceiptLine]:
    return list(
        db.scalars(
            select(CartonReceiptLine)
            .where(CartonReceiptLine.receipt_id == receipt_id)
            .order_by(CartonReceiptLine.line_no)
        ).all()
    )


def receipt_out(db: Session, receipt: CartonReceipt) -> CartonReceiptOut:
    from app.services.carton_source_links import receipt_sources
    from app.services.carton_replenishment_receipts import receipt_links, public_link
    links = receipt_links(db, receipt.factory_id)
    receipt_lines = _receipt_lines(db, receipt.id)
    order_line_ids = [line.order_line_id for line in receipt_lines if line.order_line_id]
    order_lines = {line.id: line for line in db.scalars(select(CartonOrderLine).where(
        CartonOrderLine.factory_id == receipt.factory_id, CartonOrderLine.id.in_(order_line_ids))).all()} if order_line_ids else {}
    from app.services.carton_receipt_pricing import declarations
    zero_prices = declarations(db, receipt.factory_id, receipt.id)
    from app.services.carton_price_correction import COST_EVENT
    unpriced_lines = [line.id for line in receipt_lines
                      if line.unit_price == 0 and line.effective_quantity > 0 and zero_prices.get(line.id) != "FREE"]
    pending_costs = {}
    if receipt.status == "POSTED" and unpriced_lines:
        priced = select(CartonAuditEvent.entity_id).where(CartonAuditEvent.factory_id == receipt.factory_id,
            CartonAuditEvent.entity_type == "carton_inventory_movement",
            CartonAuditEvent.event_type.in_(["INVENTORY_PRICE_CONFIRMED", COST_EVENT]))
        pending_costs = dict(db.execute(select(CartonInventoryMovement.source_line_id, CartonInventoryMovement.id).where(
            CartonInventoryMovement.factory_id == receipt.factory_id, CartonInventoryMovement.source_id == receipt.id,
            CartonInventoryMovement.source_type == "RECEIPT", CartonInventoryMovement.movement_type == "INBOUND",
            CartonInventoryMovement.source_line_id.in_(unpriced_lines), CartonInventoryMovement.unit_price == 0,
            CartonInventoryMovement.id.not_in(priced))).all())
    from app.models.carton_special_requests import SpecialReceiptLink, SpecialShipmentLine, SpecialShipment
    special_source = db.execute(select(SpecialShipment.request_id, SpecialShipment.id).join(SpecialShipmentLine,
        SpecialShipmentLine.shipment_id == SpecialShipment.id).join(SpecialReceiptLink,
        SpecialReceiptLink.shipment_line_id == SpecialShipmentLine.id).where(
            SpecialReceiptLink.receipt_line_id.in_([line.id for line in receipt_lines]))).first()
    return CartonReceiptOut(
        **receipt_sources(db, receipt, receipt_lines),
        special_request_id=special_source[0] if special_source else None,
        special_shipment_id=special_source[1] if special_source else None,
        id=receipt.id,
        factory_id=receipt.factory_id,
        receipt_no=receipt.receipt_no,
        delivery_note_no=receipt.delivery_note_no,
        delivery_date=receipt.delivery_date,
        acceptance_date=receipt.acceptance_date,
        supplier_id=receipt.supplier_id,
        supplier_name=receipt.supplier_name_snapshot,
        import_batch_id=receipt.import_batch_id,
        status=receipt.status,
        note=receipt.note,
        revision=receipt.revision,
        created_by=receipt.created_by,
        created_by_name=receipt.created_by_name,
        confirmed_by=receipt.confirmed_by,
        confirmed_by_name=receipt.confirmed_by_name,
        created_at=receipt.created_at,
        updated_at=receipt.updated_at,
        confirmed_at=receipt.confirmed_at,
        lines=[CartonReceiptLineOut.model_validate(line).model_copy(update={**public_link(links.get(line.id)),
            "zero_price_kind": zero_prices.get(line.id, "PENDING" if line.unit_price == 0 else None),
            "pending_cost_movement_id": pending_costs.get(line.id), "unordered_receipt": line.customer_code == "__UNORDERED__",
            "dimension_unit": dimension_unit_for_display(getattr(order_lines.get(line.order_line_id), "dimension_unit", None), line.specification),
            "location_allocations": [CartonLocationAllocation.model_validate(a) for a in json.loads(line.location_allocations_json or "[]")]}) for line in receipt_lines],
    )


def list_receipts(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    limit: int = 50,
    offset: int = 0,
    user: AuthContext | None = None,
    receipt_id: str = "",
    status_filter: str = "",
    date_field: str = "DELIVERY",
    date_from: str = "",
    date_to: str = "",
    sort: str = "DESC",
    business_kind: str = "",
) -> tuple[int, list[CartonReceipt]]:
    query = select(CartonReceipt).where(CartonReceipt.factory_id == factory_id)
    if business_kind:
        from app.models.carton_special_requests import SpecialReceiptLink, SpecialShipmentLine, SpecialShipment, SpecialRequest
        linked = select(CartonReceiptLine.receipt_id).join(SpecialReceiptLink,
            SpecialReceiptLink.receipt_line_id == CartonReceiptLine.id).join(SpecialShipmentLine,
            SpecialShipmentLine.id == SpecialReceiptLink.shipment_line_id).join(SpecialShipment,
            SpecialShipment.id == SpecialShipmentLine.shipment_id).join(SpecialRequest,
            SpecialRequest.id == SpecialShipment.request_id).where(CartonReceiptLine.factory_id == factory_id,
                SpecialReceiptLink.factory_id == factory_id, SpecialRequest.factory_id == factory_id)
        native = select(CartonReceiptLine.receipt_id).join(CartonOrderLine,
            CartonOrderLine.id == CartonReceiptLine.order_line_id).join(CartonOrder,
            CartonOrder.id == CartonOrderLine.order_id).where(CartonReceiptLine.factory_id == factory_id,
            CartonOrder.factory_id == factory_id)
        if business_kind == 'PURCHASE':
            query = query.where(CartonReceipt.id.in_(native.where(CartonOrder.order_kind == 'REGULAR')))
        else:
            from app.models.carton_price_review import CartonPriceReview
            from app.services.carton_source_links import extra_classifications
            extras = db.execute(select(CartonReceiptLine.id, CartonReceiptLine.receipt_id, CartonPriceReview.shipment_id,
                CartonPriceReview.shipment_line_id).join(CartonPriceReview, CartonPriceReview.receipt_line_id == CartonReceiptLine.id)
                .where(CartonReceiptLine.factory_id == factory_id, CartonReceiptLine.order_line_id.is_(None),
                       CartonPriceReview.factory_id == factory_id, CartonPriceReview.source_kind == 'REGULAR')).all()
            classifications = extra_classifications(db, factory_id, {row.shipment_id for row in extras})
            if business_kind == 'LEGACY':
                archived_lines = select(SpecialReceiptLink.receipt_line_id).where(SpecialReceiptLink.factory_id == factory_id)
                classified_lines = [row.id for row in extras if (row.receipt_id, row.shipment_line_id) in classifications]
                unclassified = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id,
                    CartonReceiptLine.order_line_id.is_(None), CartonReceiptLine.id.not_in(archived_lines),
                    CartonReceiptLine.id.not_in(classified_lines))
                query = query.where(CartonReceipt.id.in_(unclassified))
            else:
                extra_ids = {row.receipt_id for row in extras if classifications.get((row.receipt_id, row.shipment_line_id)) == business_kind}
                query = query.where(or_(CartonReceipt.id.in_(native.where(CartonOrder.order_kind == business_kind)),
                    CartonReceipt.id.in_(linked.where(SpecialRequest.kind == business_kind)), CartonReceipt.id.in_(extra_ids)))
    if receipt_id:
        query = query.where(CartonReceipt.id == receipt_id)
    if status_filter:
        query = query.where(CartonReceipt.status == status_filter)
    from app.services.carton_query import date_bounds
    date_bounds(date_from, date_to)  # Reject invalid/inverted date ranges consistently.
    selected_date = CartonReceipt.acceptance_date if date_field == "ACCEPTANCE" else CartonReceipt.delivery_date
    if date_from:
        query = query.where(selected_date >= date_from)
    if date_to:
        query = query.where(selected_date <= date_to)
    if user is not None and not can_receive_all_customers(user, factory_id):
        hidden = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id,
            ~customer_predicate(user, factory_id, CartonReceiptLine.customer_code)) if not unrestricted_customer(user, factory_id) else None
        if hidden is not None:
            query = query.where(CartonReceipt.id.not_in(hidden))
    if customer_code or search:
        line_query = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id)
        if customer_code:
            line_query = line_query.where(CartonReceiptLine.customer_code == customer_code)
            query = query.where(CartonReceipt.id.in_(line_query))
        if search:
            from app.services.carton_query import literal_pattern
            pattern = literal_pattern(search)
            line_query = line_query.where(
                or_(
                    CartonReceiptLine.customer_name.ilike(pattern, escape="!"),
                    CartonReceiptLine.contract_no.ilike(pattern, escape="!"),
                    CartonReceiptLine.item_no.ilike(pattern, escape="!"),
                    CartonReceiptLine.packaging_type.ilike(pattern, escape="!"),
                    CartonReceiptLine.paper_quality.ilike(pattern, escape="!"),
                    CartonReceiptLine.specification.ilike(pattern, escape="!"),
                    CartonReceiptLine.feedback_note.ilike(pattern, escape="!"),
                )
            )
        if search:
            numbered_orders = select(CartonReceiptLine.receipt_id).join(CartonOrderLine,
                CartonOrderLine.id == CartonReceiptLine.order_line_id).join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id
                ).where(CartonReceiptLine.factory_id == factory_id, CartonOrder.factory_id == factory_id,
                        CartonOrder.order_no.ilike(pattern, escape="!"))
            query = query.where(
                or_(
                    CartonReceipt.id.in_(line_query), CartonReceipt.id.in_(numbered_orders),
                    CartonReceipt.receipt_no.ilike(pattern, escape="!"),
                    CartonReceipt.delivery_note_no.ilike(pattern, escape="!"),
                    CartonReceipt.note.ilike(pattern, escape="!"),
                )
            )
        else:
            query = query.where(CartonReceipt.id.in_(line_query))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(selected_date.is_(None), selected_date.asc() if sort == "ASC" else selected_date.desc(), CartonReceipt.created_at.desc(), CartonReceipt.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return int(total), rows


def _refresh_order_statuses(db: Session, order_ids: set[str], user: AuthContext) -> None:
    from app.services.carton_procurement import now_text

    if not order_ids:
        return
    orders = list(db.scalars(select(CartonOrder).where(CartonOrder.id.in_(order_ids), CartonOrder.status != "CANCELLED")))
    by_order = {}
    for line in db.scalars(select(CartonOrderLine).where(CartonOrderLine.order_id.in_([order.id for order in orders]))):
        by_order.setdefault(line.order_id, []).append(line)
    received = fulfilled_by_line(db, [line.id for lines in by_order.values() for line in lines])
    for order in orders:
        lines = by_order.get(order.id, [])
        total_received = sum((received.get(line.id, Decimal(0)) for line in lines), Decimal(0))
        complete = bool(lines) and all(received.get(line.id, Decimal(0)) >= line.required_quantity for line in lines)
        new_status = "COMPLETED" if complete else "PARTIALLY_RECEIVED" if total_received > 0 else order.status
        if new_status != order.status:
            order.status = new_status
            order.revision += 1
            order.updated_by = user.id
            order.updated_by_name = user.display_name
            order.updated_at = now_text()


def confirm_receipt(
    db: Session,
    receipt_id: str,
    payload: CartonReceiptConfirmRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonReceipt:
    from app.services.carton_procurement import (
        _audit, _ensure_period_open, _lock_receipt_factory, ensure_receipt_operation, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    receipt = db.get(CartonReceipt, receipt_id)
    if receipt is None or receipt.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="收料单不存在")
    if receipt.status == "POSTED":
        return receipt
    if receipt.status != "PENDING_CONFIRMATION":
        raise HTTPException(status_code=409, detail="当前收料单状态不能确认")
    if receipt.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="收料单已被其他人更新，请刷新后重试")
    _ensure_delivery_import_evidence(db, factory_id, receipt.import_batch_id)
    from app.services.carton_supplier_settlement import date_check, ensure_open
    if receipt.acceptance_date:
        date_check(receipt.acceptance_date)
    ensure_open(db, factory_id, receipt.supplier_id, (receipt.acceptance_date or now_text()[:10])[:7])
    lines = _receipt_lines(db, receipt.id)
    ensure_receipt_operation(db, user, factory_id, lines)
    if not lines:
        raise HTTPException(status_code=409, detail="收料单没有可确认的明细")
    from app.services.carton_replenishment_receipts import receipt_links, select_link, EVENT
    replacement_links = receipt_links(db, factory_id)
    # Validate the whole receipt before posting any line, including legacy drafts.
    if any(line.effective_quantity > 0 and (line.unit_price is None or not line.unit_price.is_finite() or line.unit_price < 0) for line in lines):
        raise HTTPException(422, "入库单价须为有效的非负数，暂未定价请填 0")
    from app.services.carton_receipt_pricing import declarations
    zero_prices = declarations(db, factory_id, receipt.id)
    timestamp = now_text()
    formal_lines = [line for line in lines if line.source_type == "FORMAL_ORDER"]
    order_line_ids = [line.order_line_id for line in formal_lines if line.order_line_id]
    from app.services import carton_order_split as splits
    split_preview = splits.validate_receipt_confirmation(db, factory_id,
        [{"order_line_id": line.order_line_id, "effective_quantity": line.effective_quantity} for line in formal_lines], payload.split_confirmation)
    if len(order_line_ids) != len(formal_lines):
        raise HTTPException(status_code=409, detail="正式收料明细缺少订单关联，请联系管理员修复数据")
    order_lines = {
        line.id: line
        for line in db.scalars(
            select(CartonOrderLine).where(
                CartonOrderLine.factory_id == factory_id,
                CartonOrderLine.id.in_(order_line_ids),
            )
        ).all()
    } if order_line_ids else {}
    if len(order_lines) != len(order_line_ids):
        raise HTTPException(status_code=409, detail="收料单关联的订单明细已不存在")
    receipt_orders = {
        order.id: order
        for order in db.scalars(
            select(CartonOrder).where(CartonOrder.id.in_({line.order_id for line in order_lines.values()}))
        ).all()
    }
    ineligible_orders = [
        order.order_no
        for order in receipt_orders.values()
        if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}
    ]
    if any(order.supplier_id != receipt.supplier_id for order in receipt_orders.values()):
        raise HTTPException(status_code=409, detail="原收料供应商与关联订单不一致，请先更正收料单")
    if ineligible_orders:
        raise HTTPException(
            status_code=409,
            detail=f"订单 {', '.join(sorted(ineligible_orders))} 当前未处于已确认锁定的待收料状态，不能确认入库",
        )
    from app.services.carton_material_correction import guard_lines
    guard_lines(db, factory_id, order_lines.keys())
    for order_line in order_lines.values():
        _require_receipt_material(order_line)
    _ensure_receipt_capacity(db, order_lines, {})
    for line in formal_lines:
        existing = replacement_links.get(line.id)
        checked = select_link(db, factory_id, order_lines[line.order_line_id], line.effective_quantity,
                              existing["replenishment_issue_id"] if existing else None, exclude_receipt=receipt.id)
        if checked and not existing:
            # Legacy unlinked drafts must be reviewed again; never silently change their payable basis.
            raise HTTPException(409, "收料草稿未关联补单，请作废后按具体补单重新登记")
    order_ids: set[str] = set()
    movements, free_prices = [], []
    checked_customers = set()
    for line in lines:
        if line.customer_code not in checked_customers:
            _ensure_period_open(db, factory_id, line.customer_code, timestamp)
            checked_customers.add(line.customer_code)
        if line.source_type == "FORMAL_ORDER":
            order_line = order_lines[line.order_line_id]
            order_ids.add(order_line.order_id)
        if line.effective_quantity <= 0:
            continue
        movement = CartonInventoryMovement(
                id=f"CIM-{uuid4().hex}",
                factory_id=factory_id,
                order_line_id=line.order_line_id,
                customer_code=line.customer_code,
                customer_name=line.customer_name,
                contract_no=line.contract_no,
                item_no=line.item_no,
                packaging_type=line.packaging_type,
                paper_quality=line.paper_quality,
                specification=line.specification,
                movement_type="INBOUND",
                quantity=line.effective_quantity,
                unit=line.unit,
                unit_price=line.unit_price,
                currency=line.currency,
                location=line.location,
                document_no=receipt.delivery_note_no,
                source_type="RECEIPT",
                source_id=receipt.id,
                source_line_id=line.id,
                reversal_of_movement_id=None,
                reason=(
                    "非正式/打板收料经人工确认后入库"
                    if line.source_type == "AD_HOC"
                    else "正式订单收料经人工确认后入库"
                ),
                actor_user_id=user.id,
                actor_name=user.display_name,
                occurred_at=timestamp,
            )
        movements.append((movement, json.loads(line.location_allocations_json or "[]"), line.location))
        if line.unit_price == 0 and (zero_prices.get(line.id) == "FREE" or replacement_links.get(line.id, {}).get("responsibility") == "SUPPLIER"):
            free_prices.append((movement.id, zero_prices.get(line.id) == "FREE"))
    positions.post_receipts(db, factory_id, movements)
    for movement_id, free in free_prices:
        _audit(db, user, factory_id, "INVENTORY_PRICE_CONFIRMED", "carton_inventory_movement", movement_id,
               {"unit_price": "0", "reason": "免费赠送，确认零应付" if free else "供应商责任免费换补，原出库库存成本为零", "zero_price_confirmed": True})
    receipt.status = "POSTED"
    receipt.revision += 1
    receipt.confirmed_by = user.id
    receipt.confirmed_by_name = user.display_name
    receipt.confirmed_at = timestamp
    receipt.updated_at = timestamp
    if receipt.import_batch_id:
        import_batch = db.get(CartonImportBatch, receipt.import_batch_id)
        if import_batch is not None and import_batch.factory_id == factory_id:
            import_batch.status = "CONFIRMED"
    db.flush()
    _refresh_order_statuses(db, order_ids, user)
    _audit(
        db,
        user,
        factory_id,
        "RECEIPT_CONFIRMED",
        "carton_receipt",
        receipt.id,
        {
            "delivery_note_no": receipt.delivery_note_no,
            "movement_count": sum(1 for line in lines if line.effective_quantity > 0),
            "formal_order_line_count": len(formal_lines),
            "ad_hoc_line_count": len(lines) - len(formal_lines),
            "included_in_month_end": True,
        },
    )
    db.flush()
    splits.allocate_receipt(db, receipt, formal_lines, split_preview, user)
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该收料单已确认或库存流水已生成") from exc
    db.refresh(receipt)
    return receipt


def reverse_receipt(
    db: Session, receipt_id: str, payload: CartonReceiptReverseRequest, user: AuthContext,
) -> CartonReceipt:
    from app.services.carton_inventory_movements import _inventory_balance_for_key, _movement_key
    from app.services.carton_procurement import (
        _audit, _ensure_period_open, _lock_receipt_factory, ensure_receipt_operation, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    receipt = db.get(CartonReceipt, receipt_id)
    if receipt is None or receipt.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="收料单不存在")
    if receipt.revision != payload.expected_revision or receipt.status not in {"PENDING_CONFIRMATION", "POSTED"}:
        raise HTTPException(status_code=409, detail="收料单状态或版本已变化，请刷新后重试")
    from app.services.carton_supplier_settlement import receipt_guard
    receipt_guard(db, receipt)
    from app.services.carton_special_stock import receipt_dependency_guard
    receipt_dependency_guard(db, receipt)
    previous_status = receipt.status
    lines = _receipt_lines(db, receipt.id)
    ensure_receipt_operation(db, user, factory_id, lines)
    if previous_status == "PENDING_CONFIRMATION" and len(payload.reason) < 4:
        raise HTTPException(status_code=422, detail="作废待确认收料单须填写至少 4 个字的原因")
    timestamp = now_text()
    reversals = []
    if previous_status == "POSTED":
        from app.services.carton_order_split import guard_order_change
        for line in lines:
            paper = db.get(CartonOrderLine, line.order_line_id) if line.order_line_id else None
            if paper:
                guard_order_change(db, db.get(CartonOrder, paper.order_id))
        movements = list(db.scalars(select(CartonInventoryMovement).where(
            CartonInventoryMovement.factory_id == factory_id,
            CartonInventoryMovement.source_type == "RECEIPT",
            CartonInventoryMovement.source_id == receipt.id,
            CartonInventoryMovement.movement_type == "INBOUND",
        )))
        expected = {line.id: line for line in lines if line.effective_quantity > 0}
        if len(movements) != len(expected) or {row.source_line_id for row in movements} != set(expected):
            raise HTTPException(status_code=409, detail="原收料明细与入库流水不一致，请先核对数据")
        balances = {}
        for original in movements:
            if original.quantity != expected[original.source_line_id].effective_quantity:
                raise HTTPException(status_code=409, detail="原收料数量与入库流水不一致，请先核对数据")
            _ensure_period_open(db, factory_id, original.customer_code, original.occurred_at)
            _ensure_period_open(db, factory_id, original.customer_code, timestamp)
            if db.scalar(select(CartonInventoryMovement.id).where(
                CartonInventoryMovement.reversal_of_movement_id == original.id,
            )):
                raise HTTPException(status_code=409, detail="原入库流水已冲销，请刷新后重试")
            key = _movement_key(original)
            if key not in balances:
                balances[key] = _inventory_balance_for_key(db, factory_id, key)
            balances[key] -= original.quantity
            if balances[key] < 0:
                raise HTTPException(status_code=409, detail="冲销后库存不足，请先核对后续出库；本次整单未作任何更改")
            reversal_id = f"CIM-{uuid4().hex}"
            snapshot = {name: getattr(original, name) for name in (
                "factory_id", "order_line_id", "customer_code", "customer_name", "contract_no",
                "item_no", "packaging_type", "paper_quality", "specification", "unit", "unit_price", "currency", "location",
            )}
            reversal = CartonInventoryMovement(
                **snapshot, id=reversal_id, movement_type="REVERSAL", quantity=-original.quantity,
                document_no=f"REV-{receipt.receipt_no}", source_type="REVERSAL", source_id=original.id,
                source_line_id=reversal_id, reversal_of_movement_id=original.id, reason=payload.reason,
                actor_user_id=user.id, actor_name=user.display_name, occurred_at=timestamp,
            )
            reversal.workshop_id = original.workshop_id
            reversal.workshop_name = original.workshop_name
            reversal.issue_kind = original.issue_kind
            positions.post(db, reversal, reverse=original)
            reversals.append(reversal)
            _audit(db, user, factory_id, "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement", original.id,
                   {"reversal_id": reversal_id, "receipt_id": receipt.id, "reason": payload.reason})
    # The original header/lines and confirmed timestamps remain available as evidence.
    receipt.status = "REVERSED"
    receipt.revision += 1
    receipt.updated_at = timestamp
    db.flush()
    order_line_ids = [line.order_line_id for line in lines if line.order_line_id]
    sample_ids = {line.id for line in lines if line.source_type == "AD_HOC"}
    if sample_ids:
        order_line_ids.extend(event.entity_id for event in db.scalars(select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_SAMPLE_LINKED",
            CartonAuditEvent.entity_type == "carton_order_line")).all()
            if json.loads(event.detail_json).get("sample_receipt_line_id") in sample_ids)
    order_ids = set(db.scalars(select(CartonOrderLine.order_id).where(
        CartonOrderLine.factory_id == factory_id, CartonOrderLine.id.in_(order_line_ids),
    )))
    if previous_status == "POSTED":
        for order_id in order_ids:
            order = db.get(CartonOrder, order_id)
            if order and order.status in {"COMPLETED", "PARTIALLY_RECEIVED", "PENDING_SUPPLIER"}:
                before_revision = order.revision
                order_lines = _order_lines(db, order.id)
                received = fulfilled_by_line(db, [line.id for line in order_lines])
                if not any(received.values()):
                    order.status = "PENDING_SUPPLIER"
                else:
                    _refresh_order_statuses(db, {order.id}, user)
                if order.revision == before_revision:
                    order.revision += 1
                order.updated_by, order.updated_by_name, order.updated_at = user.id, user.display_name, timestamp
        valuation = load_valuation(db, factory_id)
        affected = {cost_key(row) for row in reversals}
        if any(cost_key(row) in affected for row, _ in valuation.errors):
            raise HTTPException(status_code=409, detail="冲销后库存金额无法对平，请先核对后续出库；本次整单未作任何更改")
    _audit(db, user, factory_id, "RECEIPT_REVERSED", "carton_receipt", receipt.id, {
        "receipt_no": receipt.receipt_no, "delivery_note_no": receipt.delivery_note_no,
        "previous_status": previous_status, "reason": payload.reason,
        "reversal_ids": [row.id for row in reversals], "order_ids": sorted(order_ids),
    })
    from app.services.carton_supplier_portal import reopen_reversed_shipment
    reopen_reversed_shipment(db, receipt, user, payload.reason)
    from app.services.carton_special_requests import receipt_reversed
    receipt_reversed(db, receipt, user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="收料单已被处理，请刷新后重试") from exc
    db.refresh(receipt)
    return receipt
