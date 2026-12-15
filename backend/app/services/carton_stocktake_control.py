"""Paper warehouse count custody, business date and per-position cutoff evidence."""
import json
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select

from app.models.auth import AuthUser
from app.models.carton_procurement import CartonAuditEvent
from app.services import carton_positions as positions, carton_stocktake_policy as policy
from app.services.auth import build_auth_context
from app.services.auth_read_inputs import AuthReadInputs
from app.services.carton_ledger_time import ledger_time
from app.services.internal_members import is_internal


def eligible(context, factory):
    return is_internal(context) and policy.allowed(context, "carton_procurement:inventory_write", factory)


def candidates(db, factory):
    users = list(db.scalars(select(AuthUser).where(AuthUser.status == "active")
                            .order_by(AuthUser.display_name, AuthUser.id)))
    result = []
    for start in range(0, len(users), 100):
        batch = users[start:start + 100]
        inputs = AuthReadInputs(db, [row.id for row in batch])
        result.extend(dict(id=row.id, name=row.display_name, username=row.username) for row in batch
                      if eligible(build_auth_context(db, row, read_inputs=inputs), factory))
    return result


def transfer(db, doc, user, owner, target):
    policy.require(user, "carton_procurement:order_adjust", doc.factory_id)
    if doc.status != "DRAFT":
        raise HTTPException(409, "只能交接草稿盘点单")
    if target == owner["assignee_id"]:
        raise HTTPException(409, "该人员已在负责本单")
    if target == user.id:
        name = user.display_name
    else:
        row = db.get(AuthUser, target) if target else None
        if not row or row.status != "active" or not eligible(build_auth_context(db, row), doc.factory_id):
            raise HTTPException(422, "请选择本厂有盘点权限的在岗人员")
        name = row.display_name
    return dict(previous_id=owner["assignee_id"], previous_name=owner["assignee_name"],
                assignee_id=target, assignee_name=name)


def metadata(db, factory, documents):
    """Derive the latest handoff and saved date from existing immutable count events."""
    result = {doc.id: dict(assignee_id=doc.created_by, assignee_name=doc.created_by_name, posting_date="")
              for doc in documents}
    if not result:
        return result
    for identifier, detail_json in db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json)
            .where(CartonAuditEvent.factory_id == factory, CartonAuditEvent.entity_type == "carton_stocktake",
                   CartonAuditEvent.entity_id.in_(result)).order_by(CartonAuditEvent.sequence)):
        values = json.loads(detail_json)
        for key in result[identifier]:
            if key in values:
                result[identifier][key] = values[key]
    return result


def day(value):
    return ledger_time(value).date().isoformat()


def posting_time(requested, earliest, now):
    today = day(now)
    if requested > today or requested < earliest:
        raise HTTPException(409, f"入账日期不得早于建单或最近业务日 {earliest}，也不能晚于今天，请核对日期")
    # Past business days close after the last movement. Approval time remains the actual time.
    return now if requested == today else f"{date.fromisoformat(requested)}T23:59:59.999999+08:00"


def cutoffs(db, doc, lines, canonical, rows, locations, quantities):
    """Position entries are append-only, including a reversal or a move out and back."""
    earliest = max([day(doc.created_at)] + [day(row.occurred_at) for row in rows])
    latest, reversals = {}, {}
    keys = set(canonical.values())
    for entry, movement, _, base in positions._position_snapshot(db, doc.factory_id):
        key = positions.position_key(base, entry.location_id)
        if key not in keys:
            continue
        latest[key] = entry.id
        earliest = max(earliest, day(entry.occurred_at))
        if movement and (movement.reversal_of_movement_id or movement.source_type == "REVERSAL"):
            reversals[key] = entry.id
    state = {}
    for line in lines:
        saved = json.loads(line.snapshot_json)
        key = canonical[line.inventory_key]
        revision = saved.get("position_revision", 0) or 0
        shortage = bool((doc.status == "SUBMITTED" or saved.get("fixed_count"))
                        and line.difference is not None and quantities[line.inventory_key] + line.difference < 0)
        invalid = (shortage or line.location_revision != locations.get(line.inventory_key, ("", 0))[1]
                   or reversals.get(key, 0) > revision)
        state[line.id] = dict(current_revision=latest.get(key, 0), changed=revision != latest.get(key, 0),
                              needs_return=invalid, shortage=shortage)
    return earliest, state
