"""Reopen receipts, correct deliveries and attach a formal order to a source line."""
import json
from decimal import Decimal
from unicodedata import normalize
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonReceipt,
    CartonReceiptLine,
)
from app.models.carton_supplier_portal import (
    SupplierShipment,
    SupplierShipmentLine,
    SupplierShipmentUnmatchedLine,
)
from app.schemas.carton_supplier_portal import SampleReceiptLink, ShipmentLineLink, ShipmentStatusChange
from app.services.auth import authorization_decision
from app.services import carton_supplier_notifications as shipment_notifications
from app.services import carton_supplier_receipt_link as receipt_link
from app.services.carton_procurement_imports import _dimension_identity, _dongkang_identity
from app.services.carton_material_identity import (
    carton_dimension_tokens, dimension_identity, dimension_unit, material_conflicts, scored_card_axes,
)
from app.services.carton_procurement import (
    CARTON_DEPARTMENTS,
    _audit,
    _lock_receipt_factory,
    _pending_received_by_line,
    _purchase_order_pending_change,
    _refresh_order_statuses,
    fulfilled_by_line,
    get_order_lines,
    now_text,
    paper_item_no,
    require_carton_factory,
)

from app.services.carton_supplier_access import (
    OPEN_STATES,
    _dimension_unit,
    _sample_link_id,
    fingerprint,
    internal_permission,
)
from app.services.carton_supplier_delivery_status import (
    _closed_source_linkable,
    _shipment_sources,
    blocked_replacement_lines,
    ensure_shipment_customers,
    outstanding,
    shipment_out,
)
from app.services.carton_supplier_orders import executable, latest_issue


def change_non_arrival(db, user, shipment_id, payload: ShipmentStatusChange, *, reopen=False):
    factory = require_carton_factory(payload.factory_id)
    from app.services.carton_special_requests import locked_actor
    user = locked_actor(db, user, factory)
    for permission in ("carton_procurement:read", "carton_procurement:receipt_write", "carton_procurement:inventory_write"):
        if not any(authorization_decision(user, permission, factory, department)[0] for department in CARTON_DEPARTMENTS):
            raise HTTPException(403, "没有当前厂区的供应商收料更正权限")
    row = db.scalar(select(SupplierShipment).where(SupplierShipment.id == shipment_id,
                                                 SupplierShipment.factory_id == payload.factory_id))
    if not row:
        raise HTTPException(404, "未找到此厂区的发货单")
    ensure_shipment_customers(db, user, row)
    event_type = "SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED" if reopen else "SUPPLIER_SHIPMENT_DEFERRED"
    digest = fingerprint(payload)
    events = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == payload.factory_id,
        CartonAuditEvent.entity_type == "supplier_shipment", CartonAuditEvent.entity_id == row.id,
        CartonAuditEvent.event_type.in_({"SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED", "SUPPLIER_SHIPMENT_DEFERRED"}))).all()
    for event in events:
        saved = json.loads(event.detail_json)
        if event.actor_user_id == user.id and saved.get("request_id") == payload.request_id:
            if event.event_type != event_type or saved.get("request_fingerprint") != digest:
                raise HTTPException(409, "此操作标识已用于其他内容")
            return shipment_out(db, row, internal=True)
    if reopen:
        from app.services.carton_delivery_reopening import legacy_non_arrival
        return legacy_non_arrival(db, user, row, payload)
    from app.services.carton_source_links import ensure_native_shipment_writable
    ensure_native_shipment_writable(db, row)
    if row.revision != payload.expected_revision:
        raise HTTPException(409, "发货单版本已变更，请刷新")
    if receipt_link.link_only(row):
        raise HTTPException(409, "已关联收料的单据请沿原收料更正流程办理")
    if row.status != "SENT":
        raise HTTPException(409, "当前送货单状态不允许此操作")
    row.revision += 1
    _audit(db, user, payload.factory_id, event_type, "supplier_shipment", row.id,
           {"reason": payload.reason, "request_id": payload.request_id, "request_fingerprint": digest,
            "revision": row.revision})
    db.commit()
    return shipment_out(db, row, internal=True)


def reopen_reversed_shipment(db, receipt, user, reason):
    """Reopen the original vendor evidence atomically with the receipt reversal."""
    from app.services import carton_shipment_receiving as receiving
    shipment = receiving.owner(db, receipt.factory_id, receipt.id)
    if not shipment:
        return
    shipment.status = "SENT"
    shipment.receipt_id = receipt.id
    shipment.revision += 1
    _audit(db, user, receipt.factory_id, "SUPPLIER_SHIPMENT_RECEIPT_REVERSED", "supplier_shipment", shipment.id,
        {"receipt_id": receipt.id, "delivery_note_no": shipment.delivery_note_no, "reason": reason,
         "acceptance": json.loads(shipment.acceptance_json or "{}")})
    notification = shipment_notifications.create_notification(db, shipment)
    notification.status = "unread"
    notification.title = f"供应商送货单 {shipment.delivery_note_no[:100]} 收料已冲销，待更正"
    notification.message = "请沿原送货单重新核实数量、价格及仓位；旧验收记录已保留。"
    notification.read_at = notification.handled_at = ""
    notification.created_at = now_text()


def link_shipment_line(db, user, shipment_id, line_id, payload: ShipmentLineLink):
    internal_permission(user, payload.factory_id, "carton_procurement:read", "carton_procurement:receipt_write", "carton_procurement:inventory_write")
    _lock_receipt_factory(db, payload.factory_id)
    shipment = db.scalar(select(SupplierShipment).where(SupplierShipment.id == shipment_id,
        SupplierShipment.factory_id == payload.factory_id))
    source = db.get(SupplierShipmentUnmatchedLine, line_id)
    if not shipment or not source or source.shipment_id != shipment.id or source.factory_id != payload.factory_id:
        raise HTTPException(404, "未找到本厂区的无单送货明细")
    ensure_shipment_customers(db, user, shipment)
    event_id = f"CAE-SHIP-LINK-{source.id}"
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous:
        if previous.actor_user_id == user.id and json.loads(previous.detail_json).get("fingerprint") == fingerprint(payload):
            return shipment_out(db, shipment, internal=True)
        raise HTTPException(409, "此无单明细已经关联，不可重复或更换目标")
    prior_receipt = db.get(CartonReceipt, shipment.receipt_id) if shipment.receipt_id else None
    correction = bool(prior_receipt and prior_receipt.status == "REVERSED")
    from app.services import carton_shipment_receiving as receiving
    history, _, receipt_progress = receiving.progress(db, shipment, [source])
    closed_source = _closed_source_linkable(shipment, source, history, receipt_progress)
    if (shipment.status != "SENT" and not correction and not closed_source) or shipment.revision != payload.expected_revision or receipt_progress[source.id]["received_quantity"] > 0:
        raise HTTPException(409, "送货单状态或版本已变化，仅待验收、收料已冲销或有完整零到货关闭证据的无单行可关联")
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    from app.services.carton_supplier_settlement import _posting_date
    ensure_evidence_open(db, payload.factory_id, shipment.supplier_id, shipment.delivery_date,
        *(batch["acceptance"].get("acceptance_date") or (batch["receipt"].acceptance_date
            if batch["receipt"] and batch["receipt"].acceptance_date else _posting_date(batch["confirmed_at"]))
            for batch in receiving.batches(db, shipment)))
    target = db.get(CartonOrderLine, payload.order_line_id)
    order = db.get(CartonOrder, target.order_id) if target else None
    if order is not None:
        from app.services.carton_customer_assignment import ensure_receipt_customer
        ensure_receipt_customer(db, user, payload.factory_id, order.customer_code)
    if not target or target.factory_id != payload.factory_id or not order or order.factory_id != payload.factory_id or order.supplier_id != shipment.supplier_id:
        raise HTTPException(404, "目标纸品不属于此厂区与供应商")
    from app.services.carton_procurement import get_active_customer
    customer = get_active_customer(db, payload.factory_id, payload.customer_code)
    if customer.customer_code != order.customer_code:
        raise HTTPException(422, "所选客户与正式订单客户不一致")
    if order.revision != payload.expected_order_revision:
        raise HTTPException(409, "正式订单版本已变化，请刷新后重新核对")
    issue = executable(db, order, latest_issue(db, order).id if latest_issue(db, order) else "")
    snapshot = json.loads(source.snapshot_json)
    target_material = {key: getattr(target, key) for key in ("packaging_type", "paper_quality", "specification", "dimension_unit")}
    if not snapshot.get("contract_no") or _dongkang_identity(snapshot["contract_no"]) != _dongkang_identity(order.contract_no) or _dongkang_identity(snapshot["item_no"]) != _dongkang_identity(order.item_no):
        raise HTTPException(422, "合同号或货号与正式订单不一致")
    if not all(snapshot.get(key) not in (None, "", "待复核", "纸箱") for key in ("packaging_type", "paper_quality", "specification")) or not (
        dimension_identity(snapshot["specification"])
        or (snapshot["packaging_type"] == "压线卡" and scored_card_axes(snapshot["specification"]))
    ) or material_conflicts(snapshot, target_material, dongkang_delivery=True):
        raise HTTPException(422, "纸品类型、纸质、规格或尺寸单位与正式订单不一致")
    if target.id in blocked_replacement_lines(db, payload.factory_id, [target.id]):
        raise HTTPException(409, "此纸品存在补单待核对，请按补单流程收货")
    formal, _ = _shipment_sources(db, shipment)
    if any(line.order_line_id == target.id for line in formal):
        raise HTTPException(409, "本送货单已有此纸品明细，不可重复关联")
    available = target.required_quantity - fulfilled_by_line(db, [target.id]).get(target.id, 0) - outstanding(db, [target.id]).get(target.id, 0) - _pending_received_by_line(db, [target.id]).get(target.id, 0)
    if source.quantity > available:
        raise HTTPException(409, "本次送货数量超过正式订单未收且未在途需求")
    linked_snapshot = {"order_no": order.order_no, "contract_no": order.contract_no, "customer_po": order.customer_po,
        "item_no": paper_item_no(order, target), "customer_name": order.customer_name, "child_no": f"{order.order_no}/{target.line_no:02d}",
        **{key: str(getattr(target, key)) for key in ("packaging_type", "paper_quality", "specification", "dimension_unit", "unit", "unit_price", "currency")},
        **{key: str(getattr(target, key)) if getattr(target, key) is not None else None
            for key in ("net_weight_kg", "gross_weight_kg")},
        "delivery_unit_price": snapshot.get("unit_price"), "source_file": snapshot.get("source_file") or {},
        "original_unmatched_line_id": source.id, "original_source_material": snapshot}
    db.add(SupplierShipmentLine(id=f"{source.id}-L", shipment_id=shipment.id, factory_id=payload.factory_id,
        order_line_id=target.id, issue_id=issue.id, quantity=source.quantity,
        snapshot_json=json.dumps(linked_snapshot, ensure_ascii=False)))
    shipment.revision += 1
    event = _audit(db, user, payload.factory_id, "SUPPLIER_SHIPMENT_LINE_LINKED", "supplier_shipment", shipment.id,
        {"source_line_id": source.id, "source_snapshot": snapshot, "order_line_id": target.id, "issue_id": issue.id,
         "customer_code": customer.customer_code, "order_revision": order.revision, "reason": payload.reason,
         "fingerprint": fingerprint(payload)})
    event.id = event_id
    db.commit()
    return shipment_out(db, shipment, internal=True)


def _score_shape(spec):
    axes = scored_card_axes(spec)
    if axes:
        return axes
    plain = carton_dimension_tokens(spec)
    if plain and len(plain[0]) == 2 and all(Decimal(n) > 0 for n in plain[0]):
        return tuple((Decimal(n),) for n in plain[0])
    return None


def _sample_material_matches(sample, target):
    if sample.unit != target.unit:
        return False
    if "压线卡" in (sample.packaging_type.strip(), target.packaging_type.strip()):
        # The receipt stores the unit with the original specification. Never
        # reduce a fold pattern to its total length or its first three numbers.
        source_spec = normalize("NFKC", sample.specification)
        target_spec = normalize("NFKC", target.specification)
        shape = _score_shape(source_spec)
        declared = dimension_unit(target.dimension_unit, standalone=True)
        embedded = dimension_unit(target_spec)
        if (target.dimension_unit and not declared) or (declared and embedded and declared != embedded):
            return False
        return (sample.packaging_type.strip() == target.packaging_type.strip()
                and sample.paper_quality.strip().casefold() == target.paper_quality.strip().casefold()
                and shape is not None and shape == _score_shape(target_spec)
                and (dimension_unit(source_spec) or "cm") == (declared or embedded or "cm"))
    return (_dongkang_identity(sample.packaging_type) == _dongkang_identity(target.packaging_type)
            and _dongkang_identity(sample.paper_quality) == _dongkang_identity(target.paper_quality)
            and bool(_dimension_identity(sample.specification))
            and _dimension_identity(sample.specification) == _dimension_identity(target.specification)
            and (_dimension_unit(sample.specification) or "cm")
                == (_dimension_unit(target.dimension_unit) or _dimension_unit(target.specification) or "cm"))


def link_sample_receipt(db, user, receipt_line_id: str, payload: SampleReceiptLink):
    """Reconcile a posted sample to a later formal line without posting stock or payable again."""
    internal_permission(user, payload.factory_id, "carton_procurement:order_adjust")
    _lock_receipt_factory(db, payload.factory_id)
    sample = db.get(CartonReceiptLine, receipt_line_id)
    if not sample or sample.factory_id != payload.factory_id or sample.source_type != "AD_HOC":
        raise HTTPException(404, "未找到此厂区的无单收料明细")
    receipt = db.get(CartonReceipt, sample.receipt_id)
    if not receipt or receipt.status != "POSTED" or sample.effective_quantity <= 0:
        raise HTTPException(409, "仅可关联仍有效且已入库的无单收料")
    from app.services.carton_shipment_receiving import owner
    shipment = owner(db, payload.factory_id, receipt.id)
    if not shipment:
        raise HTTPException(409, "此收料不属于供应商导入的送货单")
    if db.scalar(select(CartonAuditEvent.id).where(CartonAuditEvent.id == _sample_link_id(sample.id))):
        raise HTTPException(409, "此无单收料已经关联正式订单，不可再次关联")
    target = db.get(CartonOrderLine, payload.order_line_id)
    if not target or target.factory_id != payload.factory_id:
        raise HTTPException(404, "未找到此厂区的正式订单纸品")
    order = db.get(CartonOrder, target.order_id)
    if not order or order.factory_id != payload.factory_id or order.supplier_id != receipt.supplier_id:
        raise HTTPException(404, "目标订单不属于此厂区与供应商")
    if order.status not in OPEN_STATES or order.revision != payload.expected_order_revision:
        raise HTTPException(409, "目标订单状态或版本已变化，请刷新后重新核对")
    issue = latest_issue(db, order)
    if issue is None or _purchase_order_pending_change(order, get_order_lines(db, order.id), issue)[0] != "NONE":
        raise HTTPException(409, "目标正式订单的当前采购单尚未生成，请先生成再关联")
    matching = (sample.customer_code == order.customer_code
        and _dongkang_identity(sample.item_no) == _dongkang_identity(order.item_no)
        and _sample_material_matches(sample, target))
    if not matching:
        raise HTTPException(422, "客户、货号、纸品类型、材质、规格或单位与目标正式订单不一致")
    used = fulfilled_by_line(db, [target.id]).get(target.id, Decimal(0))
    in_transit = outstanding(db, [target.id]).get(target.id, Decimal(0))
    pending = _pending_received_by_line(db, [target.id]).get(target.id, Decimal(0))
    if sample.effective_quantity > target.required_quantity - used - in_transit - pending:
        raise HTTPException(409, "关联数量超过目标订单未收且未在途的需求，须先核对已发货记录")
    event = _audit(db, user, payload.factory_id, "SUPPLIER_SAMPLE_LINKED", "carton_order_line", target.id,
        {"sample_receipt_line_id": sample.id, "receipt_id": receipt.id,
         "delivery_note_no": receipt.delivery_note_no, "order_no": order.order_no,
         "quantity": str(sample.effective_quantity), "reason": payload.reason})
    event.id = _sample_link_id(sample.id)
    db.flush()
    _refresh_order_statuses(db, {order.id}, user)
    db.commit()
    return {"receipt_line_id": sample.id, "order_line_id": target.id,
            "order_no": order.order_no, "quantity": str(sample.effective_quantity)}
