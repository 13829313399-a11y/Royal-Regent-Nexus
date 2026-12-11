"""All three opening books for one factory refer to the same month-start stocktake."""
import json
from sqlalchemy import select
from sqlalchemy.orm import aliased
from fastapi import HTTPException

from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement
from app.services.carton_opening_evidence import CUTOVER_ID_PREFIX


def check(db, factory, day):
    if not day:
        return
    dates = set()
    for raw in db.scalars(select(CartonAuditEvent.detail_json).where(CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.event_type == "OPENING_PURCHASES_IMPORTED")):
        dates.add(json.loads(raw)["cutoff_date"])

    # An entirely reversed stock opening no longer fixes a cutover date.
    reversal = aliased(CartonInventoryMovement)
    stock_dates = select(CartonInventoryMovement.occurred_at).distinct().where(
        CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.source_type == "HISTORY_INVENTORY",
        CartonInventoryMovement.id.startswith(CUTOVER_ID_PREFIX),
        ~select(reversal.id).where(reversal.factory_id == factory,
            reversal.reversal_of_movement_id == CartonInventoryMovement.id).exists())
    dates.update(timestamp[:10] for timestamp in db.scalars(stock_dates))

    proposals = {}
    actions = select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == "SUPPLIER_PAYABLES_ACTION"
    ).order_by(CartonAuditEvent.sequence)
    for account, raw in db.execute(actions):
        event = json.loads(raw)
        if event["action"] == "PROPOSE_OPENING":
            proposals[account] = event["data"]["cutoff_date"]
        elif event["action"] == "CONFIRM_OPENING" and account in proposals:
            dates.add(proposals[account])
    if dates - {day}:
        raise HTTPException(409, "本厂已生效的期初日期为 " + "、".join(sorted(dates)) + "，请使用同一月首切账日")
