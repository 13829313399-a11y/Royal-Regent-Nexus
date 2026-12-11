"""Read the original allocations and immutable archived replacement records.

Shared material balances never prove request ownership. Only explicit original
receipt allocations minus every later debit are a conservative reusable source.
No transfer-in, reversal or unrelated inbound recreates that proof.
"""
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement, CartonReceiptLine, CartonClosing
from app.models.carton_special_requests import SpecialShipment
from app.services import carton_special_requests as special

EVENT = "SPECIAL_STOCK_ACTION"
LINK_EVENT = "SPECIAL_RECEIPT_REPLENISHMENT_LINKED"
ORIGIN = "REPLENISHMENT"


def actions(db, factory):
    return [json.loads(event.detail_json) for event in db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == EVENT).order_by(CartonAuditEvent.sequence))]


def replacement(db, row):
    if row.origin != ORIGIN:
        return None
    return next((data for data in actions(db, row.factory_id) if data.get("child_request_id") == row.id), None)


def undo_blockers(db, row, data, *, inputs=None):
    if not data:
        return ["原补单的不可变库存来源记录缺失，请核实"]
    result = []
    if row.status == "CANCELLED": result.append("补单已撤销")
    has_shipment = row.id in inputs["shipped"] if inputs is not None else db.scalar(select(SpecialShipment.id)
        .where(SpecialShipment.request_id == row.id).limit(1))
    if has_shipment:
        result.append("补单已有送货历史，须沿原送货及收料流程核实，不可撤销原出库")
    debit_ids = [part["debit_movement_id"] for part in data["allocations"]]
    reversed_debit = any(identifier in inputs["reversed"] for identifier in debit_ids) if inputs is not None else any(
        db.scalar(select(CartonInventoryMovement.id).where(CartonInventoryMovement.reversal_of_movement_id == identifier))
        for identifier in debit_ids)
    if reversed_debit:
        result.append("原补单出库已存在冲销记录")
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    observed_at = inputs["observed_at"] if inputs is not None else special.core.now_text()
    try:
        ensure_evidence_open(db, row.factory_id, row.supplier_id, row.created_at[:10], observed_at[:10],
            blocked_periods=inputs["blocked_periods"][row.supplier_id] if inputs is not None else None)
    except HTTPException as error:
        result.append(str(error.detail))
    from app.services.carton_ledger_time import ledger_time
    for identifier in debit_ids:
        movement = inputs["movements"].get(identifier) if inputs is not None else db.get(CartonInventoryMovement, identifier)
        if not movement:
            result.append("补单原出库记录缺失")
            continue
        period = min(ledger_time(at).strftime("%Y-%m") for at in (movement.occurred_at, observed_at))
        locked = inputs["latest_closing"].get(movement.customer_code, "") >= period if inputs is not None else db.scalar(
            select(CartonClosing.id).where(CartonClosing.factory_id == row.factory_id, CartonClosing.customer_code == movement.customer_code,
                CartonClosing.period >= period, CartonClosing.status == "LOCKED").limit(1))
        if locked:
            result.append("原补单出库或当前库存月份已锁账，请先由主管解锁重核")
    return result


def replacement_out(db, row, *, user=None, external=False, inputs=None):
    data = inputs["actions"].get(row.id) if inputs is not None else replacement(db, row)
    if not data:
        return None
    blockers = [*undo_blockers(db, row, data, inputs=inputs), "历史单据只可追溯"]
    return {"parent_request_id": data["parent_request_id"], "parent_request_no": data["parent_request_no"],
        "responsibility": data["responsibility"], "can_undo": False, "blockers": blockers}


def receipt_dependency_guard(db, receipt):
    line_ids = set(db.scalars(select(CartonReceiptLine.id).where(CartonReceiptLine.receipt_id == receipt.id)))
    reversed_ids = set(db.scalars(select(CartonInventoryMovement.reversal_of_movement_id).where(
        CartonInventoryMovement.factory_id == receipt.factory_id, CartonInventoryMovement.reversal_of_movement_id.is_not(None))))
    if any(part["receipt_line_id"] in line_ids and part["debit_movement_id"] not in reversed_ids
            for data in actions(db, receipt.factory_id) for part in data["allocations"]):
        raise HTTPException(409, "原收料已用于有来源的退货或补单，须先核实并撤销关联操作，不能直接冲销原入库")
