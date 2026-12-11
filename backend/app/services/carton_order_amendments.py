"""Cancel, increase, reduce or return an existing purchase order."""
from __future__ import annotations

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonException, CartonInventoryMovement, CartonOrder, CartonReceipt, CartonReceiptLine,
)
from app.schemas.carton_procurement import (
    CartonOrderAppendRequest, CartonOrderBulkCancelRequest, CartonOrderCancelRequest,
    CartonOrderReduceRequest, CartonOrderReturnRequest, derive_carton_plan_due_date,
)
from app.services import carton_positions as positions
from app.services.auth import AuthContext, can
from app.services.carton_order_entry import (
    _apply_manual_targets, _explicit_targets, _order_lines, get_order_by_no,
)
from app.services.carton_order_maintenance import _guard_no_supplier_transit, _order_has_business_activity
from app.services.carton_procurement_shared import (
    CARTON_DEPARTMENTS, _new_number, paper_item_no, quantity, require_carton_factory,
)
from app.services.carton_purchase_documents import _purchase_order_pending_change, _purchase_order_snapshot
from app.services.carton_quantity import requirements as paper_requirements
from app.services.carton_replenishment import fulfilled_by_line, protected_by_line


def cancel_order(
    db: Session,
    order_no: str,
    payload: CartonOrderCancelRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"DRAFT", "CONFIRMED", "PENDING_SUPPLIER"}:
        raise HTTPException(status_code=409, detail="已有收料的订单请按退单流程处理；已结束订单不能重复取消")
    if _order_has_business_activity(db, order):
        raise HTTPException(status_code=409, detail="订单已有收料或库存流水，不能取消")

    previous_status = order.status
    order.status = "CANCELLED"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_CANCELLED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "previous_status": previous_status,
            "revision": order.revision,
        },
    )
    _issue_order_cancellation(db, order, user)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def append_order(
    db: Session,
    order_no: str,
    payload: CartonOrderAppendRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, _purchase_order_issues, create_purchase_order_issue,
        ensure_customer_operation, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {
        "DRAFT",
        "CONFIRMED",
        "PENDING_SUPPLIER",
        "PARTIALLY_RECEIVED",
        "COMPLETED",
    }:
        raise HTTPException(status_code=409, detail="当前订单状态不能追加")
    if payload.customer_due_date and order.quantity_basis == "CALCULATED":
        try:
            target_due_date = derive_carton_plan_due_date(
                order.order_date,
                payload.customer_due_date,
                order.safety_lead_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        target_customer_due_date = payload.customer_due_date
    else:
        if order.quantity_basis == "CALCULATED" and order.customer_due_date is not None and payload.due_date and payload.due_date != order.due_date:
            raise HTTPException(
                status_code=422,
                detail="已有客户交期的订单必须通过客户交期自动计算计划交期",
            )
        target_customer_due_date = payload.customer_due_date or order.customer_due_date
        target_due_date = payload.due_date or order.due_date
    if target_due_date < order.order_date:
        raise HTTPException(status_code=422, detail="计划交期不能早于下单日期")

    previous_status = order.status
    before_quantity = quantity(order.product_order_quantity) if order.product_order_quantity is not None else None
    before_customer_due_date = order.customer_due_date
    before_due_date = order.due_date
    lines = _order_lines(db, order.id)
    before_required = {line.id: quantity(line.required_quantity) for line in lines}
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        if payload.additional_quantity is not None:
            raise HTTPException(422, "直接填写需求的订单请逐纸品追加，不能以产品数量换算")
        target = _explicit_targets(order, lines, payload.line_quantities, append=True)
        after_quantity = before_quantity
        if order.quantity_basis == "CALCULATED":
            _apply_manual_targets(lines, target, after_quantity)
        for line in lines:
            line.required_quantity = target[line.id]
    else:
        if payload.additional_quantity is None or payload.line_quantities:
            raise HTTPException(422, "按装箱数计算的订单必须填写产品追加数量")
        after_quantity = quantity(before_quantity + payload.additional_quantity)
        for line, demand in zip(lines, paper_requirements(after_quantity, lines)):
            line.required_quantity = quantity(demand)
    order.product_order_quantity = after_quantity
    if previous_status == "COMPLETED":
        received = fulfilled_by_line(db, [line.id for line in lines])
        order.status = "COMPLETED" if all(
            received.get(line.id, Decimal(0)) >= line.required_quantity for line in lines
        ) else "PARTIALLY_RECEIVED"
    order.customer_due_date = target_customer_due_date
    order.due_date = target_due_date
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_APPENDED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "additional_quantity": payload.additional_quantity,
            "quantity_basis": order.quantity_basis,
            "line_labels": {line.id: {"packaging_type": line.packaging_type, "paper_quality": line.paper_quality, "specification": line.specification, "unit": line.unit} for line in lines},
            "before_quantity": before_quantity,
            "after_quantity": after_quantity,
            "before_customer_due_date": before_customer_due_date,
            "after_customer_due_date": order.customer_due_date,
            "safety_lead_days": order.safety_lead_days,
            "before_due_date": before_due_date,
            "after_due_date": order.due_date,
            "before_required": before_required,
            "after_required": {line.id: quantity(line.required_quantity) for line in lines},
            "previous_status": previous_status,
            "status": order.status,
            "revision": order.revision,
        },
    )
    timestamp = now_text()
    db.add(
        CartonException(
            id=f"CEX-{uuid4().hex}",
            factory_id=factory_id,
            exception_no=_new_number("EX"),
            source_type="ORDER",
            source_id=order.id,
            category="ORDER_APPENDED",
            severity="MEDIUM",
            customer_code=order.customer_code,
            customer_name=order.customer_name,
            contract_no=order.contract_no,
            item_no=order.item_no,
            title=f"追加订单 {order.order_no} 待仓库复核",
            description=(
                (f"纸品需求由 {before_required} 调整至 {target}；" if order.quantity_basis == "EXPLICIT" else f"产品订单数量由 {before_quantity} 追加 {payload.additional_quantity} 至 {after_quantity}；") +
                f"原因：{payload.reason}"
            ),
            owner_department="纸箱仓",
            status="OPEN",
            resolution_note="",
            revision=1,
            created_by=user.id,
            created_by_name=user.display_name,
            updated_by=user.id,
            updated_by_name=user.display_name,
            created_at=timestamp,
            updated_at=timestamp,
            resolved_by="",
            resolved_by_name="",
            resolved_at="",
        )
    )
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    if commit:
        db.commit()
        db.refresh(order)
    else:
        db.flush()
    return order


def reduce_order(
    db: Session,
    order_no: str,
    payload: CartonOrderReduceRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    from app.services.carton_order_ledger import _pending_received_by_line, _protected_product_quantity
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, _purchase_order_issues, create_purchase_order_issue,
        ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(status_code=409, detail="减单仅适用于已确认锁定或部分到货的订单")

    before_quantity = quantity(order.product_order_quantity) if order.product_order_quantity is not None else None
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        if payload.reduction_quantity is not None:
            raise HTTPException(422, "直接填写需求的订单请逐纸品减单，不能以产品数量换算")
        reduction_quantity = None
        after_quantity = before_quantity
    else:
        if payload.reduction_quantity is None or payload.line_quantities:
            raise HTTPException(422, "按装箱数计算的订单必须填写产品减单数量")
        reduction_quantity = quantity(payload.reduction_quantity)
        if reduction_quantity > before_quantity:
            raise HTTPException(status_code=422, detail="减单数量不能超过当前订单数量")
        after_quantity = quantity(before_quantity - reduction_quantity)
    lines = _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    posted_received = protected_by_line(db, line_ids)
    fulfilled = fulfilled_by_line(db, line_ids)
    pending_received = _pending_received_by_line(db, line_ids)
    # Pending replacements restore the protected baseline; they do not add original demand.
    pending_received = {key: max(Decimal(0), value - (posted_received.get(key, Decimal(0)) - fulfilled.get(key, Decimal(0)))) for key, value in pending_received.items()}
    protected_quantity = {
        line.id: quantity(
            posted_received.get(line.id, Decimal(0))
            + pending_received.get(line.id, Decimal(0))
        )
        for line in lines
    }
    protected_product_quantity = _protected_product_quantity(
        db,
        order,
        lines,
        posted_received,
        pending_received,
    )
    before_required = {line.id: quantity(line.required_quantity) for line in lines}
    full_return = after_quantity == 0
    after_required = _explicit_targets(order, lines, payload.line_quantities, append=False) if order.quantity_basis == "EXPLICIT" or payload.line_quantities else {
        line.id: quantity(demand) for line, demand in zip(lines,
            [Decimal(0)] * len(lines) if full_return else paper_requirements(after_quantity, lines))
    }
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        full_return = not any(after_required.values())
    protected_violations = [
        line
        for line in lines
        if after_required[line.id] < protected_quantity[line.id]
    ]
    if (protected_product_quantity is not None and after_quantity < protected_product_quantity) or protected_violations:
        details = "；".join(
            f"{line.packaging_type}调整后需求 {after_required[line.id]}，"
            f"已入库及待确认 {protected_quantity[line.id]}"
            for line in protected_violations
        )
        maximum_reduction = max(
            Decimal(0), quantity(before_quantity - protected_product_quantity)
        ) if protected_product_quantity is not None else "请按各纸品已入库及待确认数量核对"
        raise HTTPException(
            status_code=409,
            detail=(
                f"减单数量超过尚未入库的可退范围，当前最大可减 {maximum_reduction}"
                + (f"：{details}" if details else "")
            ),
        )
    if not full_return:
        if order.quantity_basis == "CALCULATED" and payload.line_quantities:
            _apply_manual_targets(lines, after_required, after_quantity)
        for line in lines:
            line.required_quantity = after_required[line.id]

    previous_status = order.status
    if full_return:
        # Cancelled orders retain their original contracted quantities as immutable
        # history. The zero operational balance is recorded in the audit event.
        order.status = "CANCELLED"
    else:
        order.product_order_quantity = after_quantity
        complete = bool(lines) and all(
            fulfilled.get(line.id, Decimal(0)) >= after_required[line.id]
            for line in lines
        )
        order.status = "COMPLETED" if complete else (
            "PARTIALLY_RECEIVED"
            if sum(posted_received.values(), Decimal(0)) > 0
            else "PENDING_SUPPLIER"
        )
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_REDUCED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "reduction_quantity": reduction_quantity,
            "quantity_basis": order.quantity_basis,
            "line_labels": {line.id: {"packaging_type": line.packaging_type, "paper_quality": line.paper_quality, "specification": line.specification, "unit": line.unit} for line in lines},
            "before_quantity": before_quantity,
            "after_quantity": after_quantity,
            "before_required": before_required,
            "after_required": after_required,
            "posted_received": posted_received,
            "pending_received": pending_received,
            "protected_quantity": protected_quantity,
            "protected_product_quantity": protected_product_quantity,
            "previous_status": previous_status,
            "status": order.status,
            "full_return": full_return,
            "revision": order.revision,
        },
    )
    if full_return:
        _issue_order_cancellation(db, order, user)
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def return_order(
    db: Session,
    order_no: str,
    payload: CartonOrderReturnRequest,
    user: AuthContext,
) -> CartonOrder:
    from app.services.carton_inventory_movements import _inventory_balance_for_key, _issue_cost_price
    from app.services.carton_procurement import (
        _audit, _ensure_period_open, _lock_receipt_factory, ensure_customer_operation, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    # A return posts inventory outbounds. Canonical policy (including explicit
    # denies) must protect this write even in legacy authorization rollout mode.
    for permission in ("order_write", "inventory_write"):
        if not any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS):
            raise HTTPException(403, "整单退货需要本厂订单与库存操作权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"PARTIALLY_RECEIVED", "COMPLETED"}:
        raise HTTPException(status_code=409, detail="退单仅用于已发生入库的订单；尚未收料的待下单或已锁定订单请按取消流程停止执行")

    from app.services.carton_supplier_settlement import ensure_open
    from app.services import carton_return_dates
    return_day = carton_return_dates.require_date(payload.return_date)
    lines = _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    pending_receipts = list(
        db.scalars(
            select(CartonReceipt)
            .join(CartonReceiptLine, CartonReceiptLine.receipt_id == CartonReceipt.id)
            .where(
                CartonReceipt.factory_id == factory_id,
                CartonReceipt.status == "PENDING_CONFIRMATION",
                CartonReceiptLine.order_line_id.in_(line_ids),
            )
            .distinct()
        ).all()
    ) if line_ids else []
    if pending_receipts:
        pending_receipt_ids = [receipt.id for receipt in pending_receipts]
        cross_order_line = db.scalar(
            select(CartonReceiptLine.id)
            .where(
                CartonReceiptLine.receipt_id.in_(pending_receipt_ids),
                or_(
                    CartonReceiptLine.order_line_id.is_(None),
                    CartonReceiptLine.order_line_id.not_in(line_ids),
                ),
            )
            .limit(1)
        )
        if cross_order_line:
            raise HTTPException(
                status_code=409,
                detail="该订单存在与其他订单或非正式收料共用的待确认收料单；请先确认该收料单后再退单",
            )
    timestamp = now_text()
    for receipt in pending_receipts:
        receipt.status = "REVERSED"
        receipt.revision += 1
        receipt.updated_at = timestamp

    returned_quantities: dict[str, Decimal] = {}
    movement_ids: list[str] = []
    checked_currencies: set[str] = set()
    for line in lines:
        current = _inventory_balance_for_key(db, factory_id, line.id)
        if current <= 0:
            continue
        _ensure_period_open(db, factory_id, order.customer_code, timestamp)
        movement_id = f"CIM-{uuid4().hex}"
        movement = CartonInventoryMovement(
            id=movement_id,
            factory_id=factory_id,
            order_line_id=line.id,
            customer_code=order.customer_code,
            customer_name=order.customer_name,
            contract_no=order.contract_no,
            item_no=paper_item_no(order, line),
            packaging_type=line.packaging_type,
            paper_quality=line.paper_quality,
            specification=line.specification,
            movement_type="OUTBOUND",
            quantity=quantity(-current),
            unit=line.unit,
            unit_price=line.unit_price,
            currency=line.currency,
            location="",
            document_no=f"RET-{order.order_no}",
            source_type="ORDER_RETURN",
            source_id=order.id,
            source_line_id=f"{order.id}:{line.id}:{order.revision + 1}",
            reversal_of_movement_id=None,
            reason=payload.reason,
            actor_user_id=user.id,
            actor_name=user.display_name,
            occurred_at=timestamp,
        )
        if movement.currency not in checked_currencies:
            carton_return_dates.ensure_date_months_open(db, movement, order.supplier_id, return_day)
            checked_currencies.add(movement.currency)
        movement.unit_price = _issue_cost_price(db, movement)
        movement.issue_kind = "RETURN"
        positions.seed_unallocated(db, factory_id)
        allocations = [{"location_id": row.location_id, "quantity": str(-row.balance)}
                       for row in positions.position_balances(db, factory_id)
                       if row.inventory_key == line.id and row.balance > 0]
        positions.post(db, movement, allocations=allocations)
        carton_return_dates.record(db, user, movement, return_day, reason=payload.reason)
        from app.services.carton_return_collaboration import open_return
        open_return(db, user, movement)
        returned_quantities[line.id] = quantity(current)
        movement_ids.append(movement_id)

    # Cancelling the order also preserves its original all-currency supplier guard.
    ensure_open(db, factory_id, order.supplier_id, return_day[:7])
    previous_status = order.status
    order.status = "CANCELLED"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = timestamp
    _audit(
        db,
        user,
        factory_id,
        "ORDER_RETURNED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "previous_status": previous_status,
            "voided_pending_receipt_count": len(pending_receipts),
            "returned_quantities": returned_quantities,
            "return_date": return_day,
            "movement_ids": movement_ids,
            "revision": order.revision,
        },
    )
    _issue_order_cancellation(db, order, user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="退单库存流水冲突，请刷新后重试") from exc
    db.refresh(order)
    return order


def _issue_order_cancellation(db: Session, order: CartonOrder, user: AuthContext) -> None:
    from app.services.carton_procurement import _purchase_order_issues, create_purchase_order_issue

    ordinary = [issue for issue in _purchase_order_issues(db, order.id)
                if not _purchase_order_snapshot(issue).get("replenishment")]
    if ordinary and not _purchase_order_snapshot(ordinary[0]).get("cancellation"):
        create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)


def bulk_cancel_orders(
    db: Session,
    payload: CartonOrderBulkCancelRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> list[CartonOrder]:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders: list[CartonOrder] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        _guard_no_supplier_transit(db, order)
        if order.revision != item.expected_revision:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        if order.status not in {"DRAFT", "CONFIRMED", "PENDING_SUPPLIER"}:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已收料或已结束，请按退单流程处理")
        if _order_has_business_activity(db, order):
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已有收料或库存流水，不能批量取消")
        orders.append(order)

    timestamp = now_text()
    for order in orders:
        previous_status = order.status
        order.status = "CANCELLED"
        order.revision += 1
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        order.updated_at = timestamp
        _audit(
            db,
            user,
            factory_id,
            "ORDER_CANCELLED",
            "carton_order",
            order.id,
            {
                "reason": payload.reason,
                "previous_status": previous_status,
                "revision": order.revision,
                "bulk": True,
            },
        )
        _issue_order_cancellation(db, order, user)
    db.commit() if commit else db.flush()
    for order in orders:
        db.refresh(order)
    return orders
