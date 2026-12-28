"""Single-row warehouse correction requests use append-only carton audit events."""
import json
from decimal import Decimal
from copy import deepcopy
from datetime import date
from math import ceil
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from app.models.carton_procurement import CartonAuditEvent
from app.services.carton_sites import CARTON_SITES

EVENT = "SCHEDULE_LINE_CORRECTION"


def pending_changes(db, factory):
    if factory not in CARTON_SITES:
        return {}
    pending = {}
    for entity, raw in db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json).where(
            CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == EVENT
            ).order_by(CartonAuditEvent.sequence)):
        data = json.loads(raw)
        if data["action"] == "REQUEST":
            pending[entity] = data
        else:
            pending.pop(entity, None)
    return pending


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: str
    batch_id: str = Field(min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=255)
    source_row: int = Field(ge=1)
    action: Literal["REQUEST", "APPROVE", "REJECT", "WITHDRAW"]
    request_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=2, max_length=300)
    quantity: int | None = Field(None, gt=0, le=999999999)
    carton_rule: str | None = Field(None, max_length=32, pattern=r"^[1-9][0-9]{0,6}(/[1-9][0-9]{0,6})?$")
    inspection_window: date | None = None
    customer_due_date: date | None = None
    cancel: bool = False


def build_change(row, payload):
    from app.services.carton_schedule_quantity_matching import packing
    values = payload.model_dump(mode="json", exclude_none=True, include={
        "quantity", "carton_rule", "inspection_window", "customer_due_date"})
    if payload.cancel:
        if values:
            raise HTTPException(422, "撤掉误录需求时请勿同时修改数量和日期")
        return {"schedule_section": "CANCELLED", "quantity": 0}
    if "carton_rule" in values:
        rule = packing(values["carton_rule"])
        if not rule or rule[1] <= 0:
            raise HTTPException(422, "请核对每箱装数")
    if not any(str(row.get(k)) != str(v) for k, v in values.items()):
        raise HTTPException(422, "请填写需要更正的内容")
    return values


def publish(db, user, factory, source, data, detail, day):
    from app.services.carton_import_batches import create_import_batch
    from app.services.carton_schedule_quantity_matching import packing
    row = deepcopy(source.row)
    for key in ("order_id", "order_no", "order_status", "matched_order_id", "match_basis",
                "procurement_state", "quantity_difference", "schedule_batch_id", "manual_ordered",
                "schedule_change", "schedule_identity", "schedule_identity_aliases", "schedule_identity_duplicate",
                "match_status", "suggestion", "ledger_link"):
        row.pop(key, None)
    row.update(detail["changes"])
    for field in ("inspection_window", "customer_due_date"):
        if field in detail["changes"]:
            row["source_" + field] = row[field]
    rule = packing(row.get("carton_rule"))
    row["carton_count"] = str(ceil(Decimal(str(row["quantity"])) / rule[1])) if rule and rule[1] and row["quantity"] else ""
    parsed = {k: deepcopy(data[k]) for k in ("engine", "field_mappings", "huakang_b_format") if k in data}
    parsed.update(rows=[row], warnings=[], warehouse_correction={
        "batch_id": source.batch.id, "request_id": detail["request_id"]})
    profile = dict(customer_code=row["schedule_customer_code"])
    if day:
        profile.update(scope_mode="INCREMENTAL", as_of_date=day)
    body = json.dumps(parsed, ensure_ascii=False, sort_keys=True, default=str).encode()
    batch = create_import_batch(db, factory, "WEEKLY_SCHEDULE",
        SimpleNamespace(filename="仓库单行纠错 · " + detail["request_id"][:12] + ".json",
                        content_type="application/json"), body, user, profile, parsed_source=parsed,
        multi_customer_slice=True, authorize_import=lambda *_: user)
    return batch.id


def act(db, user, payload):
    from app.services import carton_procurement as core, carton_schedule_coverage as coverage
    from app.services.carton_import_batches import _history_access, _history_sources
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read, point
    from app.services.carton_schedule_withdraw import can_review_correction

    factory = payload.factory_id
    if factory not in CARTON_SITES:
        raise HTTPException(403, "当前厂区没有纸箱排期纠错权限")
    user = coverage.locked_import_actor(db, user, factory)
    with schedule_read(db, factory) as read:
        effective = for_read(read)
        source = effective.by_point.get((payload.batch_id, payload.source_sheet, payload.source_row))
        if not source:
            raise HTTPException(409, "排期已变更，请刷新核对最新来源")
        key, row = effective.key(source.row), source.row
        customer = effective.customer_code(row)
        coverage.authorize(db, user, factory, customer, write=True)
        raw = read.summary(source.batch)
        access = _history_access(source.batch, raw, user.id,
                                 _history_sources(db, factory, [source.batch.id]).get(source.batch.id))
        if access not in {"OWN", "OTHER", "CORRECTION"} or row.get("ledger_link") or key in effective.sales_keys:
            raise HTTPException(409, "业务排期或来源不明，请联系业务核对原单")
        current = effective.pending.get(key)
        if payload.action == "REQUEST":
            changes = build_change(row, payload)
            if current:
                if (current.get("client_id") == payload.request_id and current["actor"] == user.id
                        and current["changes"] == changes and current["reason"] == payload.reason):
                    return {"status": "REQUEST", "request_id": current["request_id"]}
                raise HTTPException(409, "已经有待审核的纠错申请")
            if (source.problem or effective.blocked(key) or effective.missing_hold(row, source.batch.id)
                    or row.get("schedule_section") != "PENDING" or row.get("template") != "unified-item"):
                raise HTTPException(409, "请先核实原行身份、状态和已有冲突")
            history = db.scalars(select(CartonAuditEvent.detail_json).where(
                CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == EVENT,
                CartonAuditEvent.entity_id == key, CartonAuditEvent.actor_user_id == user.id))
            if any(json.loads(raw_event).get("client_id") == payload.request_id for raw_event in history):
                raise HTTPException(409, "该次申请已处理，请刷新后再操作")
            detail = dict(action="REQUEST", request_id=uuid4().hex, client_id=payload.request_id, actor=user.id,
                          batch_id=source.batch.id, source_sheet=point(row)[0], source_row=point(row)[1],
                          customer_code=customer, contract_no=row.get("contract_no"), item_no=row.get("item_no"),
                          before={field: row.get(field) for field in changes}, reason=payload.reason, changes=changes)
        else:
            if not current or current["request_id"] != payload.request_id or current["batch_id"] != source.batch.id:
                raise HTTPException(409, "纠错申请已处理或排期已更新，请刷新")
            if payload.action == "WITHDRAW":
                if user.id != current["actor"]:
                    raise HTTPException(403, "仅申请人可撤回本次申请")
            elif not can_review_correction(user, factory):
                raise HTTPException(403, "需由本厂有权限的纸箱主管、仓库主管或经理审核")
            detail = dict(current, action=payload.action, review_reason=payload.reason,
                          reviewer=user.id, self_approved=payload.action == "APPROVE" and user.id == current["actor"])
            if payload.action == "APPROVE":
                if effective.blocked(key) or key in effective.jp_holds:
                    raise HTTPException(409, "原行已有冲突，请退回申请并重新核实")
                day = max((batch_data.get("schedule_coverage", {}).get("as_of_date") or ""
                           for batch, _ in read.ordered_entries if batch.status != "REJECTED"
                           and coverage.customer_of(batch_data := read.projection(batch)) == customer), default="")
    detail["operation"] = {"REQUEST": "申请纠错", "APPROVE": "确认更正", "REJECT": "退回申请",
                           "WITHDRAW": "撤回申请"}[payload.action]
    core._audit(db, user, factory, EVENT, "carton_schedule_identity", key, detail)
    db.flush()
    result = dict(status=payload.action, request_id=detail["request_id"])
    if payload.action == "APPROVE":
        result["batch_id"] = publish(db, user, factory, source, raw, detail, day)
    db.commit()
    return result


def for_viewer(db, factory, user, page):
    """Decorate a private response, never cache one user's approval capabilities."""
    if not any(row.get("correction") for row in page["items"]):
        return page
    from app.services.carton_schedule_withdraw import can_review_correction
    from app.services.carton_schedule_coverage import authorize
    pending = {(v["batch_id"], v["source_sheet"], v["source_row"]): v for v in pending_changes(db, factory).values()}
    result = []
    for row in page["items"]:
        request = pending.get((row["batch_id"], row["source_sheet"], row["source_row"]))
        if not row.get("correction") or not request or row["correction"]["request_id"] != request["request_id"]:
            result.append(row)
            continue
        try:
            authorize(db, user, factory, row["customer_code"], write=True)
        except HTTPException:
            result.append({**row, "correction": None})
            continue
        own = user.id == request["actor"]
        result.append({**row, "correction": dict(request_id=request["request_id"], changes=request["changes"],
                      reason=request["reason"], can_withdraw=own, can_review=can_review_correction(user, factory))})
    return {**page, "items": result}
