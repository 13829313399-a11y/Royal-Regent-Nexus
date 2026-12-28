"""Partial returns against warehouse issues. Never a supplier credit or a new purchase."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.carton_positions import CartonPositionEntry
from app.models.carton_procurement import CartonInventoryMovement
from app.schemas.carton_procurement import CartonWorkshopReturnRequest
from app.services import carton_positions as positions
from app.services.auth import AuthContext
from app.services.carton_inventory_valuation import cost_key, load_valuation
from app.services.carton_ledger_time import ordered_ledger_rows
from app.services.carton_procurement_shared import require_carton_factory


def is_issue(row):
    return (row.source_type == "MANUAL" and row.movement_type == "OUTBOUND"
            and row.issue_kind == "USAGE" and row.quantity < 0
            and (bool(row.workshop_id) or row.reason.strip() == "生产领用")
            and row.reason.strip() not in {"客户要货", "补货"})


def active_returns(rows, reversed_ids):
    totals = defaultdict(Decimal)
    for row in rows:
        if row.source_type == "WORKSHOP_RETURN" and row.id not in reversed_ids:
            totals[row.source_id] += row.quantity
    return totals


def returned_quantity(db, original):
    rows = ordered_ledger_rows(db, original.factory_id)
    reversed_ids = {m.reversal_of_movement_id for m in rows if m.reversal_of_movement_id}
    if original.id in reversed_ids:
        raise HTTPException(409, "原领用已冲销，请刷新库存流水")
    return active_returns(rows, reversed_ids)[original.id]


def return_to_stock(db: Session, movement_id: str, payload: CartonWorkshopReturnRequest, user: AuthContext):
    from app.services.carton_inventory_movements import (
        _inventory_balance_for_key, _inventory_request, _movement_key, _movement_out, _record_inventory_request,
    )
    from app.services.carton_procurement import _audit, _ensure_period_open, now_text, uuid4

    from app.services.carton_sites import CARTON_SITES

    factory = require_carton_factory(payload.factory_id)
    if factory not in CARTON_SITES:
        raise HTTPException(403, "本厂未开放纸箱领用退回")
    # Reuse the factory inventory lock, durable request receipt and normal period checks.
    event_id, fingerprint, replay = _inventory_request(db, payload, user, f"workshop-return:{movement_id}")
    if replay is not None:
        db.commit()
        return replay[0]
    original = db.get(CartonInventoryMovement, movement_id)
    if original is None or original.factory_id != factory:
        raise HTTPException(404, "原领用流水不存在")
    if not is_issue(original):
        raise HTTPException(409, "仅可从车间领用出库原记录办理退回")
    remaining = -original.quantity - returned_quantity(db, original)
    if remaining != payload.expected_remaining:
        raise HTTPException(409, "可退数量已变化，请刷新库存流水后重新核对")
    if payload.quantity > remaining:
        raise HTTPException(409, f"退回数量超过原单可退数量 {remaining} {original.unit}")
    timestamp = now_text()
    _ensure_period_open(db, factory, original.customer_code, timestamp)
    positions.seed_unallocated(db, factory)
    parts = list(db.scalars(select(CartonPositionEntry).where(
        CartonPositionEntry.factory_id == factory, CartonPositionEntry.movement_id == original.id)))
    if len(parts) != 1 or parts[0].quantity != original.quantity:
        raise HTTPException(409, "无法确定原领用仓位，请先核对分仓明细")
    key = _movement_key(original)
    current = _inventory_balance_for_key(db, factory, key)
    identifier = uuid4().hex
    # Positive signed OUTBOUND offsets usage on the return date in every net-outflow ledger.
    row = CartonInventoryMovement(
        id=f"CIM-{identifier}", factory_id=factory, order_line_id=original.order_line_id,
        customer_code=original.customer_code, customer_name=original.customer_name,
        contract_no=original.contract_no, item_no=original.item_no, packaging_type=original.packaging_type,
        paper_quality=original.paper_quality, specification=original.specification,
        movement_type="OUTBOUND", quantity=payload.quantity, unit=original.unit,
        unit_price=original.unit_price, currency=original.currency, document_no=f"TL-{identifier[:16].upper()}",
        source_type="WORKSHOP_RETURN", source_id=original.id, source_line_id=f"CIM-{identifier}",
        issue_kind=original.issue_kind, workshop_id=original.workshop_id, workshop_name=original.workshop_name,
        reason=payload.reason, actor_user_id=user.id, actor_name=user.display_name, occurred_at=timestamp,
    )
    positions.post(db, row, location_id=parts[0].location_id)
    event = _audit(db, user, factory, "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", row.id, {
        "movement_type": row.movement_type, "source_type": row.source_type, "original_id": original.id,
        "original_document": original.document_no, "document_no": row.document_no, "quantity": row.quantity,
        "remaining": remaining - row.quantity, "reason": row.reason, "location_id": parts[0].location_id,
    })
    result = _movement_out(row, current + row.quantity)
    _record_inventory_request(event, event_id, fingerprint, [result])
    db.flush()
    valuation = load_valuation(db, factory)
    if any(cost_key(bad) == cost_key(row) for bad, _ in valuation.errors):
        raise HTTPException(409, "退回后库存金额无法对平，请核对原领用成本")
    db.commit()
    return result
