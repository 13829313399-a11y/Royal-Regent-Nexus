"""Carton warehouse dashboard and supplier promise notices."""
from __future__ import annotations

from app.services.carton_sites import CARTON_SITES
import json
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonClosing, CartonException, CartonInventoryMovement, CartonOrder,
    CartonOrderLine, CartonReceipt,
)
from app.schemas.carton_procurement import CartonDashboardOut
from app.services.carton_import_batches import _visible_exception, trial_schedule_ids
from app.services.carton_procurement_shared import quantity, require_carton_factory


def dashboard(db: Session, factory_id: str) -> CartonDashboardOut:
    open_order_count = db.scalar(
        select(func.count()).select_from(CartonOrder).where(
            CartonOrder.factory_id == factory_id,
            CartonOrder.status.not_in(("COMPLETED", "CANCELLED")),
        )
    ) or 0
    partial_order_count = db.scalar(
        select(func.count()).select_from(CartonOrder).where(
            CartonOrder.factory_id == factory_id,
            CartonOrder.status == "PARTIALLY_RECEIVED",
        )
    ) or 0
    pending_receipt_count = db.scalar(
        select(func.count()).select_from(CartonReceipt).where(
            CartonReceipt.factory_id == factory_id,
            CartonReceipt.status == "PENDING_CONFIRMATION",
        )
    ) or 0
    inventory_balance = db.scalar(
        select(func.coalesce(func.sum(CartonInventoryMovement.quantity), 0)).where(
            CartonInventoryMovement.factory_id == factory_id
        )
    ) or Decimal(0)
    unlocked_closing_count = db.scalar(
        select(func.count()).select_from(CartonClosing).where(
            CartonClosing.factory_id == factory_id,
            CartonClosing.status != "LOCKED",
        )
    ) or 0
    open_exception_count = db.scalar(
        select(func.count()).select_from(CartonException).where(
            CartonException.factory_id == factory_id,
            CartonException.status.in_(("OPEN", "IN_PROGRESS")),
            _visible_exception(trial_schedule_ids(db, factory_id)),
        )
    ) or 0
    if open_exception_count and factory_id in CARTON_SITES:
        from app.services.carton_schedule_inspection import quiet_exception_ids
        open_exception_count -= len(quiet_exception_ids(db, factory_id))
    return CartonDashboardOut(
        factory_id=factory_id,
        open_order_count=int(open_order_count),
        partial_order_count=int(partial_order_count),
        pending_receipt_count=int(pending_receipt_count),
        inventory_balance=quantity(inventory_balance),
        unlocked_closing_count=int(unlocked_closing_count),
        open_exception_count=int(open_exception_count),
    )


def supplier_promise_changes(db: Session, factory_id: str, limit: int | None = 20,
                             *, acknowledged: set[str] | None = None) -> list[dict]:
    """Supplier acceptance promise changes after the first commitment, newest first."""
    factory_id = require_carton_factory(factory_id)
    events = db.scalars(
        select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_PAPER_ACCEPTED",
        ).order_by(CartonAuditEvent.sequence.desc())
    )
    items: list[dict] = []
    lines, orders = {}, {}
    for event in events:
        if acknowledged is not None and f"CHANGE:{event.id}" in acknowledged:
            continue
        try:
            detail = json.loads(event.detail_json or "{}")
        except json.JSONDecodeError:
            continue
        previous = str(detail.get("previous_promised_date") or "")
        current = str(detail.get("promised_date") or "")
        if not detail.get("promise_updated") or not previous or not current or previous == current:
            continue
        line_id = str(detail.get("line_id") or "")
        if line_id not in lines:
            lines[line_id] = db.get(CartonOrderLine, line_id)
        if event.entity_id not in orders:
            orders[event.entity_id] = db.get(CartonOrder, event.entity_id)
        line, order = lines[line_id], orders[event.entity_id]
        if (line is None or order is None or line.factory_id != factory_id
                or order.factory_id != factory_id or line.order_id != order.id):
            continue
        items.append({
            "id": event.id, "order_id": order.id, "order_no": order.order_no,
            "customer_name": order.customer_name, "packaging_type": line.packaging_type,
            "line_no": line.line_no, "previous_promised_date": previous, "promised_date": current,
            "actor_name": event.actor_name, "created_at": event.created_at,
        })
        if limit is not None and len(items) >= limit:
            break
    return items


def promise_notice_acks(db: Session, factory_id: str) -> list[str]:
    factory_id = require_carton_factory(factory_id)
    return list(db.scalars(
        select(CartonAuditEvent.entity_id).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_PROMISE_ACKNOWLEDGED",
            CartonAuditEvent.entity_type == "carton_promise_notice",
        ).distinct()
    ))


def acknowledge_promise_notice(db: Session, user, payload) -> dict:
    from app.services.carton_procurement import _audit

    factory_id = require_carton_factory(payload.factory_id)
    _audit(db, user, factory_id, "SUPPLIER_PROMISE_ACKNOWLEDGED", "carton_promise_notice",
           payload.key, {"key": payload.key})
    db.commit()
    return {"key": payload.key}


def supplier_promise_notices(db: Session, factory_id: str, limit: int = 20, offset: int = 0) -> dict:
    """One inbox payload: promise-late orders, post-acceptance promise changes and acknowledgements."""
    from app.services.carton_procurement import (
        get_order_lines, list_orders, promise_notice_acks, supplier_promise_changes,
    )

    factory_id = require_carton_factory(factory_id)
    from app.services import carton_supplier_portal as portal
    acknowledged = promise_notice_acks(db, factory_id)
    acknowledged_keys = set(acknowledged)
    late = []
    _, orders = list_orders(db, factory_id, limit=None, offset=0, collaboration_filter="LATE_PROMISE")
    for order in orders:
        summary = portal.acceptance_summary(db, order, get_order_lines(db, order.id))
        differences = [item for item in summary.get("delivery_differences", [])
                       if int(item.get("difference_days") or 0) > 0]
        if not differences:
            continue
        worst = max(differences, key=lambda item: int(item["difference_days"]))
        key = f"LATE:{order.order_no}:{worst.get('promised_date', '')}"
        if key in acknowledged_keys:
            continue
        late.append({
            "order_no": order.order_no, "customer_name": order.customer_name,
            "packaging_type": worst.get("packaging_type", ""), "promised_date": worst.get("promised_date", ""),
            "difference_days": int(worst["difference_days"]),
            "key": key,
        })
    changes = [{**item, "key": f"CHANGE:{item['id']}"} for item in supplier_promise_changes(
        db, factory_id, None, acknowledged=acknowledged_keys)]
    from app.services.carton_replenishment_promises import notices as replacement_notices
    replacement_late, replacement_changes = replacement_notices(db, factory_id, acknowledged_keys)
    late.extend(replacement_late)
    changes.extend(replacement_changes)
    return {"late": late[offset:offset + limit], "changes": changes[offset:offset + limit],
            "acknowledged": acknowledged, "total": len(late) + len(changes),
            "late_total": len(late), "change_total": len(changes),
            "has_more": offset + limit < max(len(late), len(changes))}
