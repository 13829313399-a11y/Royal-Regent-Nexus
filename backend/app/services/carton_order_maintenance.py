"""Maintain orders before receipt: drafts, delivery dates, supplements and deletion."""
from __future__ import annotations

import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonException, CartonInventoryMovement, CartonOrder, CartonOrderLine, CartonReceiptLine,
)
from app.models.carton_supplier_portal import SupplierAttachment, SupplierCommitment, SupplierShipmentLine
from app.schemas.carton_procurement import (
    CartonExceptionOut, CartonOrderBulkDeleteRequest, CartonOrderCancelRequest,
    CartonOrderDatesRequest, CartonOrderRushRequest, CartonOrderUpdate,
    derive_carton_plan_due_date,
)
from app.services import carton_master as master_data
from app.services.auth import AuthContext, can
from app.services.carton_order_entry import (
    _input_required, _merge_paper_weights, _order_lines, _validate_customer_po_identity,
    ensure_draft_editor, get_order_by_no,
)
from app.services.carton_procurement_customers import get_active_customer, order_supplier
from app.services.carton_procurement_shared import (
    CARTON_DEPARTMENTS, normalize_currency, require_carton_factory,
)
from app.services.carton_purchase_batches import purchase_batch_out
from app.services.carton_purchase_documents import _purchase_order_pending_change, _purchase_order_snapshot
from app.services.carton_quantity import rule_json


def _guard_no_supplier_transit(db: Session, order: CartonOrder) -> None:
    from app.services.carton_order_split import guard_order_change
    guard_order_change(db, order)
    from app.services.carton_supplier_portal import outstanding
    ids = [line.id for line in _order_lines(db, order.id)]
    if any(quantity > 0 for quantity in outstanding(db, ids).values()):
        raise HTTPException(409, "订单有供应商在途发货，请先由仓库核实收到或确认整单未收到并退回，再办理减单或取消")


def _order_has_business_activity(db: Session, order: CartonOrder) -> bool:
    from app.services.carton_order_split import live_plans
    if live_plans(db, order.factory_id, order.id):
        return True
    line_ids = [line.id for line in _order_lines(db, order.id)]
    if not line_ids:
        return False
    from app.services.carton_opening_purchases import opening_lines
    if order.status in {"PARTIALLY_RECEIVED", "COMPLETED"} and any(
            Decimal(entry["received"]) > 0 for entry in opening_lines(db, line_ids).values()):
        return True
    receipt_line_count = db.scalar(
        select(func.count(CartonReceiptLine.id)).where(
            CartonReceiptLine.order_line_id.in_(line_ids)
        )
    ) or 0
    if receipt_line_count:
        return True
    movement_count = db.scalar(
        select(func.count(CartonInventoryMovement.id)).where(
            CartonInventoryMovement.order_line_id.in_(line_ids)
        )
    ) or 0
    return bool(movement_count)


def _order_has_supplier_evidence(db: Session, order: CartonOrder) -> bool:
    line_ids = [line.id for line in _order_lines(db, order.id)]
    return bool(db.scalar(select(SupplierShipmentLine.id).where(SupplierShipmentLine.order_line_id.in_(line_ids)).limit(1))
        or db.scalar(select(SupplierCommitment.order_line_id).where(SupplierCommitment.order_line_id.in_(line_ids)).limit(1))
        or db.scalar(select(SupplierAttachment.id).where(SupplierAttachment.order_id == order.id).limit(1)))


def order_deletion_block_reason(db: Session, order: CartonOrder, *, projection=None) -> str:
    from app.services.carton_procurement import _purchase_order_issues
    from app.services.carton_print_split import records
    if any(p["order_id"] == order.id or any(m["order_id"] == order.id for m in p["members"]) for p in records(db, order.factory_id)):
        return "已有拆单记录，须保留订单来源与变更依据，不能删除"
    if order.deleted_at:
        return "订单已删除"
    issues = projection["issues"] if projection is not None else _purchase_order_issues(db, order.id)
    ordinary = next((issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")), None)
    if order.status == "CANCELLED" and ordinary:
        from app.services.carton_supplier_portal import cancellation_notice
        notice = cancellation_notice(db, order, ordinary)
        if not notice or not notice["issued"] or not notice["acknowledged"]:
            return "请先由供应商确认收到当前停止通知，再归档删除；历史单缺取消版本时请先生成取消采购单"
    if order.status == "CANCELLED":
        return ""
    if any(purchase_batch_out(issue) for issue in (projection["issues"] if projection is not None else _purchase_order_issues(db, order.id))):
        return "已生成合并采购单，不能直接删除，请按减单或退单流程处理以保留整单历史"
    from app.services.carton_order_split import plans
    if (projection["plans"] if projection is not None else plans(db, order.factory_id, order.id)):
        return "已有拆单历史及归属记录，不能删除"
    if order.status in {"PARTIALLY_RECEIVED", "COMPLETED"} or (projection["business_activity"] if projection is not None else _order_has_business_activity(db, order)):
        return "已有收料或库存记录（含待确认、作废或已冲销），不能删除"
    if (projection["supplier_evidence"] if projection is not None else _order_has_supplier_evidence(db, order)):
        return "已有供应商接单、发货或附件记录，不能删除，请核实后按取消或退单流程处理"
    if ordinary:
        return "已发送供应商的订单须按取消或退单流程停止执行，取得供应商当前停止回执后才能归档删除"
    return ""


def delete_order(db: Session, order_no: str, payload: CartonOrderCancelRequest, user: AuthContext) -> None:
    if len(payload.reason.strip()) < 4:
        raise HTTPException(422, "删除原因至少需要四个字符")
    bulk_delete_orders(db, CartonOrderBulkDeleteRequest(
        factory_id=payload.factory_id, reason=payload.reason,
        items=[{"order_no": order_no, "expected_revision": payload.expected_revision}],
    ), user)


def _delete_order(db: Session, order: CartonOrder, reason: str, user: AuthContext, operation_id: str) -> None:
    from app.services.carton_order_ledger import order_out
    from app.services.carton_procurement import _audit, _purchase_order_issues, now_text

    snapshot = order_out(db, order).model_dump(mode="json")
    lines = _order_lines(db, order.id)
    # Preserve stored lineage fields too (master configuration, factory and parent IDs).
    snapshot.update({column.name: getattr(order, column.name) for column in order.__table__.columns})
    public_lines = {line["id"]: line for line in snapshot["lines"]}
    snapshot["lines"] = [{**public_lines[line.id], **{
        column.name: getattr(line, column.name) for column in line.__table__.columns
    }} for line in lines]
    issues = _purchase_order_issues(db, order.id)
    exceptions = list(db.scalars(select(CartonException).where(
        CartonException.factory_id == order.factory_id,
        CartonException.source_type == "ORDER",
        CartonException.source_id == order.id,
    )).all())
    _audit(db, user, order.factory_id, "ORDER_DELETED", "carton_order", order.id,
           {"order_no": order.order_no, "reason": reason, "order": snapshot, "operation_id": operation_id,
            "history_retained": order.status != "DRAFT",
            "exceptions": [CartonExceptionOut.model_validate(item).model_dump(mode="json") for item in exceptions],
            "purchase_issues": [{**{column.name: getattr(issue, column.name) for column in issue.__table__.columns},
                                 "snapshot": json.loads(issue.snapshot_json)} for issue in issues]})
    if order.status != "DRAFT":
        timestamp = now_text()
        order.deleted_at = timestamp
        order.revision += 1
        order.updated_at = timestamp
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        for exception in exceptions:
            if exception.status not in {"RESOLVED", "CLOSED"}:
                exception.status = "CLOSED"
                exception.resolution_note = f"订单从台账删除：{reason}"
                exception.revision += 1
                exception.updated_at = exception.resolved_at = timestamp
                exception.updated_by = exception.resolved_by = user.id
                exception.updated_by_name = exception.resolved_by_name = user.display_name
        return
    for exception in exceptions:
        db.delete(exception)
    for issue in issues:
        db.delete(issue)
    for line in lines:
        db.delete(line)
    db.flush()
    db.delete(order)


def bulk_delete_orders(db: Session, payload: CartonOrderBulkDeleteRequest, user: AuthContext, *, commit: bool = True) -> None:
    from app.services.carton_procurement import _lock_receipt_factory, ensure_customer_operation, uuid4

    delete_reason = (getattr(payload, "reason", "") or "").strip()
    if len(delete_reason) < 4:
        raise HTTPException(422, "删除原因至少需要四个字符")
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders = []
    # Validate the entire selection before writing any deletion or audit.
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        if order.revision != item.expected_revision:
            raise HTTPException(409, f"订单 {item.order_no} 已更新，请刷新后重试")
        reason = order_deletion_block_reason(db, order)
        if reason:
            raise HTTPException(409, f"订单 {item.order_no} 不可删除：{reason}")
        orders.append(order)
    operation_id = f"ODEL-{uuid4().hex}"
    for order in orders:
        _delete_order(db, order, delete_reason, user, operation_id)
    db.commit() if commit else db.flush()


def _order_line_signature(line: CartonOrderLine | object) -> tuple[str, ...]:
    return (
        str(line.packaging_type),
        str(line.paper_quality),
        str(line.specification),
        str(line.dimension_unit),
        str(Decimal(line.usage_quantity).normalize()) if line.usage_quantity is not None else "",
        str(line.unit),
        str(Decimal(line.unit_price).normalize()),
        normalize_currency(str(line.currency)),
        str(line.price_source),
        str(line.note),
        line.process_note or "",
        rule_json(line) or "",
        str(line.net_weight_kg.normalize()) if line.net_weight_kg is not None else "",
        str(line.gross_weight_kg.normalize()) if line.gross_weight_kg is not None else "",
    )


def set_order_rush(
    db: Session, order_no: str, payload: CartonOrderRushRequest, user: AuthContext, *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)

    def permitted(permission: str) -> bool:
        return any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS)

    if not permitted("order_write"):
        raise HTTPException(403, "标记急单需要当前厂区的订单维护权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.status == "CANCELLED":
        raise HTTPException(409, "已取消订单不能标记急单")
    reason = payload.reason.strip()
    if order.rush == payload.rush and (not payload.rush or order.rush_reason == reason):
        raise HTTPException(422, "急单标记没有发生变化")
    before = {"rush": order.rush, "rush_reason": order.rush_reason, "rush_at": order.rush_at}
    timestamp = now_text()
    order.rush = payload.rush
    order.rush_reason = reason if payload.rush else ""
    order.rush_at = timestamp if payload.rush else None
    order.rush_by = user.id if payload.rush else None
    order.rush_ack_at = None
    order.rush_ack_by = None
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = timestamp
    _audit(db, user, factory_id, "ORDER_RUSH_MARKED" if payload.rush else "ORDER_RUSH_CLEARED",
           "carton_order", order.id, {"order_no": order.order_no, "before": before,
           "rush": order.rush, "rush_reason": order.rush_reason, "rush_at": order.rush_at})
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def update_order_dates(
    db: Session, order_no: str, payload: CartonOrderDatesRequest, user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, _purchase_order_issues, create_purchase_order_issue,
        ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)

    def permitted(permission: str) -> bool:
        return any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS)

    if not permitted("order_write"):
        raise HTTPException(403, "调整交期需要当前厂区的订单维护权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"} and not (
        permitted("order_adjust") or permitted("inventory_write")
    ):
        raise HTTPException(403, "已锁定订单调整交期需要订单调整权限或库存操作权限")
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单已被其他人更新，请刷新后重试")
    if order.status not in {"CONFIRMED", "PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(409, "仅待下单、已确认锁定或部分到货的订单可以调整交期")
    target_customer_date = payload.customer_due_date or order.customer_due_date
    target_due_date = payload.due_date or order.due_date
    manual_plan = order.plan_date_manual if payload.plan_date_manual is None else payload.plan_date_manual
    if not manual_plan and order.quantity_basis == "CALCULATED" and target_customer_date is not None:
        try:
            target_due_date = derive_carton_plan_due_date(order.order_date, target_customer_date, order.safety_lead_days)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if target_due_date < order.order_date or (target_customer_date and target_customer_date < order.order_date):
        raise HTTPException(422, "交期不能早于下单日期")
    if (target_customer_date, target_due_date) == (order.customer_due_date, order.due_date):
        raise HTTPException(422, "交期没有发生变化")
    before = {"customer_due_date": order.customer_due_date, "due_date": order.due_date, "revision": order.revision}
    order.customer_due_date = target_customer_date
    order.plan_date_manual = manual_plan
    order.due_date = target_due_date
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(db, user, factory_id, "ORDER_DATES_CHANGED", "carton_order", order.id, {
        "order_no": order.order_no, "reason": payload.reason, "before": before,
        "customer_due_date": order.customer_due_date, "due_date": order.due_date,
        "safety_lead_days": order.safety_lead_days, "revision": order.revision,
    })
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def supplement_sent_order(db, user, order_no, payload):
    from app.services.carton_procurement import (
        _audit, _ensure_period_open, _lock_receipt_factory, ensure_customer_operation, now_text,
    )
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    factory = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory)
    order = get_order_by_no(db, factory, order_no)
    ensure_customer_operation(db, user, factory, order.customer_code)
    additions = {name: getattr(payload, name).strip() for name in ("customer_code", "contract_no", "item_no")
                 if getattr(payload, name).strip()}
    if order.order_kind == "REGULAR" or order.status != "PENDING_SUPPLIER" or any(getattr(order, key) for key in additions):
        raise HTTPException(409, "只可补录已锁定样板或杂单上尚未填写的资料")
    customer = None
    if "customer_code" in additions:
        customer = get_active_customer(db, factory, additions["customer_code"].upper())
        ensure_customer_operation(db, user, factory, customer.customer_code)
        additions["customer_code"] = customer.customer_code
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单版本已变化，请刷新核对")
    rows = _order_lines(db, order.id)
    if db.scalar(select(CartonReceiptLine.id).where(CartonReceiptLine.order_line_id.in_([row.id for row in rows])).limit(1)):
        raise HTTPException(409, "已有收料记录，请先按原单核实收料和库存归属")
    timestamp = now_text()
    for code in {order.customer_code, additions.get("customer_code", order.customer_code)}:
        for day in {order.order_date, timestamp[:10]}:
            _ensure_period_open(db, factory, code, day)
    ensure_evidence_open(db, factory, order.supplier_id, order.order_date, timestamp[:10])
    for field, value in additions.items():
        if any(getattr(row, field) and getattr(row, field) != value for row in rows):
            raise HTTPException(409, "纸品已有不同资料，请核对逐行来源")
    for field, value in additions.items():
        setattr(order, field, value)
        for row in rows:
            setattr(row, field, value)
    if customer:
        order.customer_name = customer.customer_name
    order.revision += 1
    order.updated_by, order.updated_by_name, order.updated_at = user.id, user.display_name, timestamp
    _audit(db, user, factory, "ORDER_INFO_SUPPLEMENTED", "carton_order", order.id,
           {"order_no": order.order_no, "supplemented": additions,
            "reason": payload.reason, "revision": order.revision})
    db.commit()
    return order


def update_order(
    db: Session,
    order_no: str,
    payload: CartonOrderUpdate,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_draft_editor(db, user, factory_id, order=order)
    if payload.order_kind != order.order_kind:
        raise HTTPException(422, "订单类型创建后不可修改")
    if order.customer_code and not payload.customer_code:
        raise HTTPException(422, "已确定的客户不得清空")
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="已取消订单不能修改")
    if order.status == "COMPLETED":
        raise HTTPException(status_code=409, detail="已完成订单不能修改；如有差异请通过库存调整处理")
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(
            status_code=409,
            detail="订单已确认并锁定，不能再修改；收料差异请通过收料或库存流水处理",
        )

    payload.customer_code = payload.customer_code.strip().upper()
    ensure_customer_operation(db, user, factory_id, payload.customer_code)
    if "customer_po" not in payload.model_fields_set:
        payload.customer_po = order.customer_po
    # Older callers omit weights; absence must not erase an existing snapshot.
    for field in ("net_weight_kg", "gross_weight_kg"):
        if field not in payload.model_fields_set:
            setattr(payload, field, getattr(order, field))
    from app.schemas.carton_weights import CartonPackingWeights
    try:
        CartonPackingWeights(net_weight_kg=payload.net_weight_kg, gross_weight_kg=payload.gross_weight_kg)
    except ValueError as exc:
        raise HTTPException(422, "每箱毛重不能小于净重") from exc
    existing_lines = _order_lines(db, order.id)
    payload.lines = _merge_paper_weights(payload.lines, existing_lines, preserve_positions=True)
    customer = (
        get_active_customer(db, factory_id, payload.customer_code)
        if payload.customer_code != order.customer_code
        else None
    )
    supplier = (
        order_supplier(db, factory_id, payload.supplier_id, order.order_kind)
        if payload.supplier_id and payload.supplier_id != order.supplier_id
        else None
    )
    target_customer_code = customer.customer_code if customer else order.customer_code
    target_customer_name = customer.customer_name if customer else order.customer_name
    target_supplier_id = supplier.id if supplier else order.supplier_id
    target_supplier_name = supplier.supplier_name if supplier else order.supplier_name_snapshot
    target_line_signatures = [
        (
            line.packaging_type,
            line.paper_quality,
            line.specification,
            line.dimension_unit,
            str(Decimal(line.usage_quantity).normalize()) if line.usage_quantity is not None else "",
            line.unit,
            str(Decimal(line.unit_price).normalize()),
            normalize_currency(line.currency),
            line.price_source,
            line.note,
            line.process_note or "",
            rule_json(line) or "",
            str(line.net_weight_kg.normalize()) if line.net_weight_kg is not None else "",
            str(line.gross_weight_kg.normalize()) if line.gross_weight_kg is not None else "",
        )
        for line in payload.lines
    ]
    metadata_changes = {
        name: getattr(payload, name).strip() for name in ("requester_name", "workshop_id")
        if name in payload.model_fields_set and getattr(payload, name).strip() != getattr(order, name)
    }
    if metadata_changes.get("workshop_id"):
        master_data.workshop_snapshot(db, factory_id, metadata_changes["workshop_id"])
    from app.services import carton_pack_completion as pack
    pack_draft = pack.enabled(factory_id) and order.order_kind=="REGULAR" and order.status in {"DRAFT","CONFIRMED"}
    pack_choice_changed = pack_draft and (payload.master_config_action is not None or payload.master_config_id!=order.master_config_id or payload.master_config_revision!=order.master_config_revision)
    structural_changed = bool(metadata_changes) or pack_choice_changed or any(
        (
            target_customer_code != order.customer_code,
            target_supplier_id != order.supplier_id,
            payload.contract_no != order.contract_no,
            payload.customer_po != order.customer_po,
            payload.item_no != order.item_no,
            payload.product_name != order.product_name,
            payload.net_weight_kg != order.net_weight_kg,
            payload.gross_weight_kg != order.gross_weight_kg,
            payload.product_order_quantity != order.product_order_quantity,
            payload.quantity_basis != order.quantity_basis,
            payload.quantity_basis == "EXPLICIT" and [line.required_quantity for line in payload.lines] != [line.required_quantity for line in existing_lines],
            payload.order_date != order.order_date,
            order.order_kind != "REGULAR" and any(
                new.item_no is not None and new.item_no != old.item_no
                for new, old in zip(payload.lines, existing_lines)
            ),
            target_line_signatures != [_order_line_signature(line) for line in existing_lines],
        )
    )
    target_customer_due_date = payload.customer_due_date if payload.customer_due_date is not None else order.customer_due_date
    manual_plan = order.plan_date_manual if payload.plan_date_manual is None else payload.plan_date_manual
    if manual_plan:
        target_due_date = payload.due_date
        if target_due_date < payload.order_date:
            raise HTTPException(status_code=422, detail="计划交期不能早于下单日期")
    elif target_customer_due_date and payload.quantity_basis == "CALCULATED":
        target_due_date = derive_carton_plan_due_date(payload.order_date, target_customer_due_date, order.safety_lead_days)
    else:
        target_due_date = payload.due_date
    # Existing orders retain their snapshot: changing a date/note must not reapply
    # newly introduced master rules or invalidate a previously selected configuration.
    if structural_changed and order.order_kind == "REGULAR":
        master_data.validate_order(db, factory_id, target_customer_code, payload.contract_no, payload.item_no, customer_po=payload.customer_po, config_id=payload.master_config_id, config_revision=payload.master_config_revision)
    decision=None
    if structural_changed and pack_draft:
        from app.services.carton_schedule_read import schedule_read
        with schedule_read(db, factory_id) as read:
            source = pack.linked_schedule(read, order.id)
        decision = pack.intent(db, user, factory_id, payload.item_no, payload.product_name, payload.lines,
                               payload.master_config_id, payload.master_config_revision, payload.master_config_action, source)
    if structural_changed and order.order_kind == "REGULAR":
        _validate_customer_po_identity(db, factory_id, target_customer_code, payload.contract_no, payload.item_no, payload.customer_po, order.id)
    schedule_changed = (
        target_customer_due_date != order.customer_due_date
        or target_due_date != order.due_date
        or payload.note != order.note
    )
    if not structural_changed and not schedule_changed:
        raise HTTPException(status_code=422, detail="订单内容没有发生变化")
    if structural_changed and _order_has_business_activity(db, order):
        raise HTTPException(
            status_code=409,
            detail="订单已有收料或库存流水，只能修改客户交期、自动计划交期和备注",
        )
    if target_supplier_id != order.supplier_id and _order_has_supplier_evidence(db, order):
        raise HTTPException(
            status_code=409,
            detail="订单已有供应商接单、送货或附件记录，不能改派供应商",
        )

    before = {
        "revision": order.revision,
        "customer_code": order.customer_code,
        "contract_no": order.contract_no,
        "customer_po": order.customer_po,
        "item_no": order.item_no,
        "product_order_quantity": order.product_order_quantity,
        "net_weight_kg": order.net_weight_kg,
        "gross_weight_kg": order.gross_weight_kg,
        "order_date": order.order_date,
        "customer_due_date": order.customer_due_date,
        "safety_lead_days": order.safety_lead_days,
        "due_date": order.due_date,
        "note": order.note,
        "lines": [_order_line_signature(line) for line in existing_lines],
        "quantity_basis": order.quantity_basis,
        "required_quantities": [str(line.required_quantity) for line in existing_lines],
    }
    if structural_changed:
        for name, value in metadata_changes.items():
            setattr(order, name, value)
        order.customer_code = target_customer_code
        order.customer_name = target_customer_name
        order.supplier_id = target_supplier_id
        order.supplier_name_snapshot = target_supplier_name
        order.customer_po = payload.customer_po
        order.contract_no = payload.contract_no
        order.item_no = payload.item_no
        order.product_name = payload.product_name
        order.net_weight_kg = payload.net_weight_kg
        order.gross_weight_kg = payload.gross_weight_kg
        order.quantity_basis = payload.quantity_basis
        order.product_order_quantity = payload.product_order_quantity
        order.order_date = payload.order_date
        for index, input_line in enumerate(payload.lines, start=1):
            required_quantity = _input_required(payload, input_line, allow_zero=(index <= len(existing_lines) and existing_lines[index - 1].required_quantity == 0))
            line = existing_lines[index - 1] if index <= len(existing_lines) else CartonOrderLine(
                id=f"CTL-{uuid4().hex}",
                factory_id=factory_id,
                order_id=order.id,
                line_no=index,
            )
            line.line_no = index
            line.customer_code = target_customer_code
            line.contract_no = payload.contract_no
            if order.order_kind == "REGULAR":
                line.item_no = payload.item_no
            elif input_line.item_no is not None:
                line.item_no = input_line.item_no
            elif payload.item_no or not line.item_no:
                line.item_no = payload.item_no
            line.packaging_type = input_line.packaging_type
            line.paper_quality = input_line.paper_quality
            line.specification = input_line.specification
            line.dimension_unit = input_line.dimension_unit
            line.usage_quantity = input_line.usage_quantity
            line.quantity_rule_json = rule_json(input_line)
            line.net_weight_kg = input_line.net_weight_kg
            line.gross_weight_kg = input_line.gross_weight_kg
            line.required_quantity = required_quantity
            line.unit = input_line.unit
            line.unit_price = input_line.unit_price
            line.currency = normalize_currency(input_line.currency)
            line.price_source = input_line.price_source
            line.note = input_line.note
            line.process_note = input_line.process_note or ""
            if index > len(existing_lines):
                db.add(line)
        for line in existing_lines[len(payload.lines):]:
            db.delete(line)

    order.customer_due_date = target_customer_due_date
    order.plan_date_manual = manual_plan
    if structural_changed:
        order.master_config_id = payload.master_config_id
        order.master_config_revision = payload.master_config_revision
    if decision is not None: pack.record_intent(db,user,order,decision)
    order.due_date = target_due_date
    order.note = payload.note
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_UPDATED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "structural_changed": structural_changed,
            "before": before,
            "after": {
                "revision": order.revision,
                "customer_code": order.customer_code,
                "contract_no": order.contract_no,
                "customer_po": order.customer_po,
                "item_no": order.item_no,
                "product_order_quantity": order.product_order_quantity,
                "net_weight_kg": order.net_weight_kg,
                "gross_weight_kg": order.gross_weight_kg,
                "quantity_basis": order.quantity_basis,
                "required_quantities": [str(line.required_quantity) for line in _order_lines(db, order.id)],
                "order_date": order.order_date,
                "customer_due_date": order.customer_due_date,
                "safety_lead_days": order.safety_lead_days,
                "due_date": order.due_date,
                "note": order.note,
                "lines": target_line_signatures,
            },
        },
    )
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        if commit:
            db.rollback()
        raise HTTPException(status_code=409, detail="订单修改与现有业务数据冲突，请刷新后重试") from exc
    db.refresh(order)
    return order
