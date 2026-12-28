"""Issue and publish a purchase version, including opening balances and subsequent changes."""
from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonOrder, CartonOrderLine, CartonPurchaseOrderIssue,
)
from app.schemas.carton_procurement import (
    CartonOrderBulkSubmitRequest, CartonOrderSubmitRequest, CartonPurchaseOrderContextOut,
    CartonPurchaseOrderIssueOut,
)
from app.services import carton_master as master_data
from app.services.auth import AuthContext
from app.services.carton_order_entry import _order_lines, _require_order_complete, get_order_by_no
from app.services.carton_procurement_shared import quantity, require_carton_factory
from app.services.carton_purchase_batches import new_purchase_batch, purchase_batch_out
from app.services.carton_quantity import rule_data


def _purchase_order_issue_out(issue: CartonPurchaseOrderIssue) -> CartonPurchaseOrderIssueOut:
    return CartonPurchaseOrderIssueOut(
        purchase_order_batch=purchase_batch_out(issue),
        is_replenishment=bool(_purchase_order_snapshot(issue).get("replenishment")),
        is_cancellation=bool(_purchase_order_snapshot(issue).get("cancellation")),
        id=issue.id,
        factory_id=issue.factory_id,
        order_no=issue.order_no,
        document_no=issue.document_no,
        document_type=issue.document_type,
        issue_sequence=issue.issue_sequence,
        source_order_revision=issue.source_order_revision,
        before_product_quantity=issue.before_product_quantity,
        after_product_quantity=issue.after_product_quantity,
        product_quantity_delta=issue.product_quantity_delta,
        generated_by=issue.generated_by,
        generated_by_name=issue.generated_by_name,
        generated_at=issue.generated_at,
    )


def _purchase_order_issues(db: Session, order_id: str) -> list[CartonPurchaseOrderIssue]:
    return list(
        db.scalars(
            select(CartonPurchaseOrderIssue)
            .where(CartonPurchaseOrderIssue.order_id == order_id)
            .order_by(CartonPurchaseOrderIssue.issue_sequence.desc())
        ).all()
    )


def _purchase_order_snapshot(issue: CartonPurchaseOrderIssue | None) -> dict[str, object]:
    if issue is None:
        return {}
    try:
        snapshot = json.loads(issue.snapshot_json or "{}")
    except (TypeError, ValueError):
        return {}
    return snapshot if isinstance(snapshot, dict) else {}


def _purchase_order_pending_change(
    order: CartonOrder,
    lines: list[CartonOrderLine],
    latest_issue: CartonPurchaseOrderIssue | None,
) -> tuple[str, Decimal, int, dict[str, object]]:
    order_kind = getattr(order, "order_kind", "REGULAR")
    previous = _purchase_order_snapshot(latest_issue)
    cancelled = order.status == "CANCELLED"
    before_product_quantity = quantity(Decimal(str(previous.get("after_product_quantity") or 0)))
    before_due_date = str(previous.get("after_due_date", ""))
    previous_lines = {
        str(item.get("id", "")): item
        for item in previous.get("lines", [])
        if isinstance(item, dict)
    }
    effective_product_quantity = Decimal(0) if cancelled and order.product_order_quantity is not None else order.product_order_quantity
    product_delta = quantity(effective_product_quantity - before_product_quantity) if effective_product_quantity is not None else Decimal(0)
    line_snapshots: list[dict[str, object]] = []
    for line in lines:
        previous_line = previous_lines.get(line.id, {})
        before_required = quantity(
            Decimal(str(previous_line.get("after_required_quantity", 0)))
        )
        after_required = Decimal(0) if cancelled else quantity(line.required_quantity)
        line_snapshots.append(
            {
                "id": line.id,
                "line_no": line.line_no,
                **({"item_no": line.item_no} if order_kind != "REGULAR" else {}),
                "packaging_type": line.packaging_type,
                "paper_quality": line.paper_quality,
                "specification": line.specification,
                "dimension_unit": line.dimension_unit,
                "usage_quantity": str(line.usage_quantity) if line.usage_quantity is not None else None,
                "quantity_rule": rule_data(line),
                "net_weight_kg": str(line.net_weight_kg) if line.net_weight_kg is not None else None,
                "gross_weight_kg": str(line.gross_weight_kg) if line.gross_weight_kg is not None else None,
                "unit": line.unit,
                "unit_price": str(line.unit_price),
                "currency": line.currency,
                "price_source": line.price_source,
                "note": line.note,
                "process_note": line.process_note,
                "before_required_quantity": str(before_required),
                "after_required_quantity": str(after_required),
                "required_quantity_delta": str(quantity(after_required - before_required)),
            }
        )

    changed_line_count = sum(
        Decimal(str(item["required_quantity_delta"])) != 0 for item in line_snapshots
    )
    due_date_changed = bool(before_due_date and before_due_date != order.due_date)
    customer_date_changed = bool(latest_issue and previous.get("order", {}).get("customer_due_date") != order.customer_due_date)
    paper_delta = sum((Decimal(item["required_quantity_delta"]) for item in line_snapshots), Decimal(0))
    if cancelled:
        pending_type = "REDUCE" if latest_issue and not previous.get("cancellation") else "NONE"
    elif latest_issue is None:
        pending_type = "INITIAL"
    elif product_delta > 0 or paper_delta > 0:
        pending_type = "APPEND"
    elif product_delta < 0 or paper_delta < 0:
        pending_type = "REDUCE"
    elif changed_line_count or due_date_changed or customer_date_changed:
        pending_type = "ADJUSTMENT"
    else:
        pending_type = "NONE"

    snapshot: dict[str, object] = {
        "supplier_document_after_acceptance": True,
        "cancellation": cancelled,
        "order": {
            "id": order.id,
            "factory_id": order.factory_id,
            "order_no": order.order_no,
            **({"order_kind": order_kind} if order_kind != "REGULAR" else {}),
            "customer_code": order.customer_code,
            "customer_name": order.customer_name,
            "supplier_id": order.supplier_id,
            "supplier_name": order.supplier_name_snapshot,
            "contract_no": order.contract_no,
            "customer_po": order.customer_po,
            "item_no": order.item_no,
            "product_name": order.product_name,
            "net_weight_kg": str(order.net_weight_kg) if order.net_weight_kg is not None else None,
            "gross_weight_kg": str(order.gross_weight_kg) if order.gross_weight_kg is not None else None,
            "order_date": order.order_date,
            "customer_due_date": order.customer_due_date,
            "safety_lead_days": order.safety_lead_days,
            "due_date": order.due_date,
            "status": order.status,
            "note": order.note,
            "revision": order.revision,
        },
        "before_product_quantity": str(before_product_quantity) if order.quantity_basis == "CALCULATED" or previous.get("after_product_quantity") is not None else None,
        "after_product_quantity": str(quantity(effective_product_quantity)) if effective_product_quantity is not None else None,
        "quantity_basis": order.quantity_basis,
        "product_quantity_delta": str(product_delta) if order.quantity_basis == "CALCULATED" else None,
        "before_due_date": before_due_date,
        "after_due_date": order.due_date,
        "lines": line_snapshots,
    }
    return pending_type, product_delta, changed_line_count, snapshot


def register_placed_order_baseline(db: Session, order: CartonOrder, user: AuthContext, *, cutoff: str):
    from app.services.carton_order_maintenance import _order_has_business_activity
    from app.services.carton_procurement import _audit, _purchase_order_issues, now_text, uuid4

    if _purchase_order_issues(db, order.id):
        return
    expected_status = "DRAFT" if order.order_kind != "REGULAR" else "CONFIRMED"
    if order.status != expected_status or _order_has_business_activity(db, order):
        raise HTTPException(409, "仅未收料的在途期初采购单可以登记切前下单依据")
    if not db.scalar(select(CartonAuditEvent.id).where(
        CartonAuditEvent.factory_id == order.factory_id,
        CartonAuditEvent.entity_id == order.id,
        CartonAuditEvent.event_type == "OPENING_PURCHASE_IMPORTED",
    ).limit(1)):
        raise HTTPException(409, "订单没有在途期初来源，请走正常下单流程")
    previous_status = order.status
    order.status = "PENDING_SUPPLIER"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _, _, _, snapshot = _purchase_order_pending_change(order, _order_lines(db, order.id), None)
    snapshot["opening_cutoff"] = cutoff
    db.add(CartonPurchaseOrderIssue(
        id=f"CPOI-{uuid4().hex}", factory_id=order.factory_id, order_id=order.id,
        order_no=order.order_no, document_no=order.order_no,
        document_type="LEGACY_BASELINE", issue_sequence=0, source_order_revision=order.revision,
        before_product_quantity=order.product_order_quantity, after_product_quantity=order.product_order_quantity,
        product_quantity_delta=Decimal(0) if order.product_order_quantity is not None else None,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        generated_by=user.id, generated_by_name=user.display_name, generated_at=now_text(),
    ))
    _audit(db, user, order.factory_id, "OPENING_PURCHASE_CARRIED", "carton_order", order.id,
           {"order_no": order.order_no, "previous_status": previous_status, "status": order.status,
            "reason": "切账前采购已下单，承接待收数量，不重复生成采购单"})
    db.flush()


def purchase_order_context(
    db: Session,
    order: CartonOrder,
) -> CartonPurchaseOrderContextOut:
    from app.services.carton_procurement import _purchase_order_issues

    issues = _purchase_order_issues(db, order.id)
    ordinary_issues = [issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")]
    latest_issue = ordinary_issues[0] if ordinary_issues else None
    lines = _order_lines(db, order.id)
    pending_type, product_delta, changed_line_count, _ = _purchase_order_pending_change(
        order, lines, latest_issue
    )
    eligible_status = order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"} or (
        order.status == "CANCELLED" and latest_issue is not None)
    visible_issues = [issue for issue in issues if issue.document_type != "LEGACY_BASELINE"]
    return CartonPurchaseOrderContextOut(
        factory_id=order.factory_id,
        order_no=order.order_no,
        order_revision=order.revision,
        pending_type=pending_type,
        pending_product_quantity=product_delta if order.quantity_basis == "CALCULATED" else None,
        pending_line_count=changed_line_count,
        can_generate=eligible_status and pending_type != "NONE",
        latest_document_no=visible_issues[0].document_no if visible_issues else "",
        historical_baseline=any(issue.document_type == "LEGACY_BASELINE" for issue in issues),
        issues=[_purchase_order_issue_out(issue) for issue in visible_issues],
    )


def create_purchase_order_issue(
    db: Session,
    order: CartonOrder,
    expected_revision: int,
    user: AuthContext,
    *,
    commit: bool = True,
    already_locked: bool = False,
    reuse_initial: bool = False,
    purchase_batch: dict | None = None,
    issue_id: str | None = None,
    print_split_id: str | None = None,
) -> CartonPurchaseOrderIssue:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, _purchase_order_issues, ensure_customer_operation, now_text,
        uuid4,
    )

    if not already_locked:
        _lock_receipt_factory(db, order.factory_id)
    from app.services.carton_print_split import held
    print_hold = held(db, order)
    if print_hold and print_hold["id"] != print_split_id:
        raise HTTPException(409, "印刷拆单待回应，暂不能发布其他采购变更")
    ensure_customer_operation(db, user, order.factory_id, order.customer_code)
    if order.revision != expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    issues = _purchase_order_issues(db, order.id)
    ordinary_issues = [issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")]
    latest_issue = ordinary_issues[0] if ordinary_issues else None
    if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"} and not (
        order.status == "CANCELLED" and latest_issue is not None):
        raise HTTPException(status_code=409, detail="只有已确认并锁定的订单可以生成供应商采购单")

    from app.services.carton_material_correction import guard_issue
    guard_issue(db, order)

    # Issued historical snapshots keep their original unit evidence. New order
    # confirmation validates units before entering this existing issue workflow.
    _require_order_complete(db, order, require_dimensions=False, allow_zero=bool(print_split_id and order.status == "CANCELLED"))
    pending_type, product_delta, _, snapshot = _purchase_order_pending_change(
        order, _order_lines(db, order.id), latest_issue
    )
    source_event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == order.factory_id,
        CartonAuditEvent.entity_type == "carton_order", CartonAuditEvent.entity_id == order.id,
        CartonAuditEvent.event_type.in_(["ORDER_APPENDED", "ORDER_REDUCED", "ORDER_DATES_CHANGED", "ORDER_CANCELLED", "ORDER_RETURNED"]))
        .order_by(CartonAuditEvent.sequence.desc()).limit(1))
    if source_event:
        source_detail = json.loads(source_event.detail_json)
        if source_detail.get("revision") == order.revision:
            snapshot["change_reason"] = str(source_detail.get("reason") or "")
    if pending_type == "NONE":
        if (reuse_initial and latest_issue and latest_issue.document_type == "INITIAL"
                and latest_issue.source_order_revision == order.revision):
            return latest_issue
        raise HTTPException(status_code=409, detail="当前订单没有尚未生成采购单的数量或交期变化")

    next_issue_sequence = max((issue.issue_sequence for issue in issues), default=0) + 1
    type_sequence = 1 + sum(issue.document_type == pending_type and not _purchase_order_snapshot(issue).get("replenishment") for issue in issues)
    if pending_type == "INITIAL":
        document_no = f"{order.order_no}-P00"
    else:
        prefix = {"APPEND": "A", "REDUCE": "R", "ADJUSTMENT": "C"}[pending_type]
        document_no = f"{order.order_no}-{prefix}{type_sequence:02d}"
    if purchase_batch is not None:
        if (pending_type != "INITIAL" or order.factory_id != purchase_batch["factory_id"]
                or order.supplier_id != purchase_batch["supplier_id"]
                or issue_id not in purchase_batch["issue_ids"]):
            raise HTTPException(status_code=409, detail="合并采购单的订单范围已变化，请刷新后重试")
        snapshot["purchase_batch"] = purchase_batch
    before_quantity = quantity(Decimal(str(snapshot["before_product_quantity"]))) if snapshot["before_product_quantity"] is not None else None
    after_quantity = quantity(Decimal(str(snapshot["after_product_quantity"]))) if snapshot["after_product_quantity"] is not None else None
    timestamp = purchase_batch["generated_at"] if purchase_batch else now_text()
    issue = CartonPurchaseOrderIssue(
        id=issue_id or f"CPOI-{uuid4().hex}",
        factory_id=order.factory_id,
        order_id=order.id,
        order_no=order.order_no,
        document_no=document_no,
        document_type=pending_type,
        issue_sequence=next_issue_sequence,
        source_order_revision=order.revision,
        before_product_quantity=before_quantity,
        after_product_quantity=after_quantity,
        product_quantity_delta=product_delta if order.quantity_basis == "CALCULATED" else None,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        generated_by=user.id,
        generated_by_name=user.display_name,
        generated_at=timestamp,
    )
    db.add(issue)
    _audit(
        db,
        user,
        order.factory_id,
        "PURCHASE_ORDER_ISSUED",
        "carton_purchase_order_issue",
        issue.id,
        {
            "order_no": order.order_no,
            "document_no": document_no,
            "document_type": pending_type,
            "cancellation": order.status == "CANCELLED",
            "source_order_revision": order.revision,
            "before_product_quantity": before_quantity,
            "after_product_quantity": after_quantity,
            "product_quantity_delta": product_delta,
            "line_deltas": {
                str(item["id"]): item["required_quantity_delta"]
                for item in snapshot["lines"]
                if isinstance(item, dict)
            },
        },
    )
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="采购单已由其他操作生成，请刷新后查看记录") from exc
    if commit:
        db.refresh(issue)
    return issue


def create_purchase_order_issues_batch(
    db: Session,
    payload: CartonOrderBulkSubmitRequest,
    user: AuthContext,
) -> list[CartonPurchaseOrderIssue]:
    from app.services.carton_procurement import (
        _lock_receipt_factory, _purchase_order_issues, create_purchase_order_issue,
        ensure_customer_operation,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    pending_orders: list[tuple[CartonOrder, int]] = []
    reusable_issues: dict[str, CartonPurchaseOrderIssue] = {}
    selected_order_nos: list[str] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        selected_order_nos.append(order.order_no)
        if order.revision != item.expected_revision:
            db.rollback()
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        issues = _purchase_order_issues(db, order.id)
        pending_type, _, _, _ = _purchase_order_pending_change(
            order,
            _order_lines(db, order.id),
            issues[0] if issues else None,
        )
        if (
            order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"}
            and pending_type != "NONE"
        ):
            pending_orders.append((order, item.expected_revision))
            continue
        latest_visible_issue = next(
            (issue for issue in issues if issue.document_type != "LEGACY_BASELINE"),
            None,
        )
        if latest_visible_issue is not None:
            reusable_issues[order.order_no] = latest_visible_issue

    if not pending_orders and not reusable_issues:
        raise HTTPException(status_code=409, detail="所选订单没有待生成变化或可重新下载的历史采购单")

    created_by_order: dict[str, CartonPurchaseOrderIssue] = {}
    try:
        for order, expected_revision in pending_orders:
            created_by_order[order.order_no] = create_purchase_order_issue(
                db,
                order,
                expected_revision,
                user,
                commit=False,
            )
        if created_by_order:
            db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="采购单批次与其他操作冲突，请刷新后重试") from exc
    for issue in created_by_order.values():
        db.refresh(issue)
    return [
        issue
        for order_no in selected_order_nos
        if (issue := created_by_order.get(order_no) or reusable_issues.get(order_no)) is not None
    ]


def get_purchase_order_issue(
    db: Session,
    factory_id: str,
    order: CartonOrder,
    issue_id: str,
) -> CartonPurchaseOrderIssue:
    issue = db.scalar(
        select(CartonPurchaseOrderIssue).where(
            CartonPurchaseOrderIssue.id == issue_id,
            CartonPurchaseOrderIssue.factory_id == factory_id,
            CartonPurchaseOrderIssue.order_id == order.id,
            CartonPurchaseOrderIssue.document_type != "LEGACY_BASELINE",
        )
    )
    if issue is None:
        raise HTTPException(status_code=404, detail="采购单记录不存在")
    return issue


def submit_order_to_supplier(
    db: Session,
    order_no: str,
    payload: CartonOrderSubmitRequest,
    user: AuthContext,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, create_purchase_order_issue, ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status == "PENDING_SUPPLIER":
        raise HTTPException(status_code=409, detail="订单已经确认并锁定")
    if order.status not in {"CONFIRMED", "DRAFT"}:
        raise HTTPException(status_code=409, detail="只有待下单且尚未确认锁定的订单可以确认")
    _require_order_complete(db, order)

    if order.order_kind == "REGULAR":
        master_data.validate_order(db, factory_id, order.customer_code, order.contract_no, order.item_no, customer_po=order.customer_po)
    from app.services import carton_pack_completion as pack
    from app.services.carton_schedule_decisions import submission_snapshots
    snapshots = submission_snapshots(db, factory_id, {order.id}) if order.order_kind == "REGULAR" else {}
    pack.confirm(db,user,order,_order_lines(db,order.id))
    previous_status = order.status
    order.status = "PENDING_SUPPLIER"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_SUBMITTED_SUPPLIER",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "previous_status": previous_status,
            "status": order.status,
            "supplier_id": order.supplier_id,
            "supplier_name": order.supplier_name_snapshot,
            "revision": order.revision,
            "schedule_snapshots": snapshots.get(order.id, []),
        },
    )
    if order.order_kind == "REGULAR":
        master_data.seed_first_number_formats(db, factory_id, order, user)
    create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    master_data.sync_history(db, factory_id)
    db.commit()
    db.refresh(order)
    return order


def bulk_submit_orders_to_supplier(
    db: Session,
    payload: CartonOrderBulkSubmitRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> list[CartonOrder]:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, create_purchase_order_issue, ensure_customer_operation, now_text,
    )

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders: list[CartonOrder] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        if order.status not in {"CONFIRMED", "DRAFT"}:
            continue
        _require_order_complete(db, order)
        if order.revision != item.expected_revision:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        orders.append(order)

    timestamp = now_text()
    by_supplier = defaultdict(list)
    for order in orders:
        if order.order_kind == "REGULAR":
            by_supplier[order.supplier_id].append(order)
    batches_by_order = {}
    for supplier_orders in by_supplier.values():
        if len(supplier_orders) > 1:
            batch = new_purchase_batch(supplier_orders, timestamp)
            for order, issue_id in zip(supplier_orders, batch["issue_ids"]):
                batches_by_order[order.id] = (batch, issue_id)
    from app.services.carton_schedule_decisions import submission_snapshots
    snapshots = submission_snapshots(db, factory_id, {o.id for o in orders if o.order_kind == "REGULAR"})
    from app.services import carton_pack_completion as pack
    batch_completions = {}
    batch_new = {}
    saved_packaging = {}
    for order in orders:
        if order.order_kind == "REGULAR":
            try:
                saved = pack.confirm(db, user, order, _order_lines(db, order.id),
                                     batch_completions=batch_completions, batch_new=batch_new)
            except pack.DuplicatePackaging as exc:
                raise HTTPException(409, exc.batch_detail(order.order_no, saved_packaging)) from exc
            if saved:
                record_id, action = saved
                saved_packaging[record_id] = (order.order_no, action)
            master_data.validate_order(db, factory_id, order.customer_code, order.contract_no, order.item_no, customer_po=order.customer_po)
        previous_status = order.status
        order.status = "PENDING_SUPPLIER"
        order.revision += 1
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        order.updated_at = timestamp
        _audit(
            db,
            user,
            factory_id,
            "ORDER_SUBMITTED_SUPPLIER",
            "carton_order",
            order.id,
            {
                "order_no": order.order_no,
                "previous_status": previous_status,
                "status": order.status,
                "supplier_id": order.supplier_id,
                "supplier_name": order.supplier_name_snapshot,
                "revision": order.revision,
                "bulk": True, "schedule_snapshots": snapshots.get(order.id, []),
            },
        )
        if order.order_kind == "REGULAR":
            master_data.seed_first_number_formats(db, factory_id, order, user)
        batch, issue_id = batches_by_order.get(order.id, (None, None))
        create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True,
                                    purchase_batch=batch, issue_id=issue_id)

    for supplier_orders in by_supplier.values():
        if len(supplier_orders) > 1:
            batch = batches_by_order[supplier_orders[0].id][0]
            _audit(db, user, factory_id, "PURCHASE_ORDER_BATCH_ISSUED", "carton_purchase_order_batch",
                   batch["id"], {"document_no": batch["document_no"], "issue_ids": batch["issue_ids"],
                                 "order_nos": [order.order_no for order in supplier_orders]})

    master_data.sync_history(db, factory_id)
    db.commit() if commit else db.flush()
    for order in orders:
        db.refresh(order)
    return orders
