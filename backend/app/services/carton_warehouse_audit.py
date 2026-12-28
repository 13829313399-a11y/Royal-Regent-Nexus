"""Warehouse exceptions and the carton operation log."""
from __future__ import annotations

from app.services.carton_sites import CARTON_SITES
import json

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, defer

from app.models.carton_procurement import CartonAuditEvent, CartonException, CartonImportBatch, CartonOrder
from app.schemas.carton_procurement import CartonAuditEventOut, CartonExceptionOut, CartonExceptionUpdate
from app.services.auth import AuthContext
from app.services.carton_import_batches import _visible_exception, trial_schedule_ids, import_batch_out
from app.services.carton_procurement_shared import require_carton_factory
from app.services.carton_schedule_inspection import PLACED_DATE_EXCEPTION_TITLE


def list_exceptions(
    db: Session,
    factory_id: str,
    *,
    status_filter: str = "",
    search: str = "",
    limit: int = 100,
    offset: int = 0,
) -> tuple[int, list[CartonException]]:
    query = select(CartonException).where(CartonException.factory_id == factory_id, _visible_exception(trial_schedule_ids(db, factory_id)))
    if factory_id in CARTON_SITES and status_filter in {"", "OPEN", "IN_PROGRESS"}:
        from app.services.carton_schedule_inspection import quiet_exception_ids
        quiet = quiet_exception_ids(db, factory_id)
        if quiet:
            query = query.where(CartonException.id.not_in(quiet))
    if status_filter:
        query = query.where(CartonException.status == status_filter)
    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                CartonException.exception_no.ilike(pattern),
                CartonException.customer_name.ilike(pattern),
                CartonException.contract_no.ilike(pattern),
                CartonException.item_no.ilike(pattern),
                CartonException.title.ilike(pattern),
                CartonException.description.ilike(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(CartonException.created_at.desc()).limit(limit).offset(offset)
        ).all()
    )
    return int(total), rows


def update_exception(
    db: Session,
    exception_id: str,
    payload: CartonExceptionUpdate,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonException:
    from app.services.carton_procurement import _audit, _lock_receipt_factory, now_text

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    exception = db.get(CartonException, exception_id)
    if exception is None or exception.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="异常记录不存在")
    if (factory_id in CARTON_SITES and exception.source_type == "WEEKLY_SCHEDULE"
            and exception.category == "SCHEDULE_DATE_MISMATCH"):
        from app.services.carton_schedule_inspection import quiet_exception_ids
        if quiet_exception_ids(db, factory_id, exception):
            raise HTTPException(409, "此排期差异已归入历史，请刷新后查看")
    if (exception.source_type == "WEEKLY_SCHEDULE" and exception.category == "MISSING_ORDER"
            and exception.source_id in trial_schedule_ids(db, factory_id)):
        raise HTTPException(409, "该试用排期仅供历史核对，不能继续处理或重新打开提醒")
    if exception.category == "STOCKTAKE_REVIEW":
        from app.services.carton_stocktake_policy import require
        require(user, "carton_procurement:order_adjust", factory_id)
        if payload.status in {"RESOLVED", "CLOSED"} and not payload.resolution_note.strip():
            raise HTTPException(422, "请填写盘点抽查或复核结论，不能直接清除差异标记")
    if exception.source_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
        batch = db.get(CartonImportBatch, exception.source_id)
        if batch is not None and batch.factory_id == factory_id and batch.status == "REJECTED":
            raise HTTPException(409, "来源导入批次已整批撤销，异常不能继续处理或重新打开")
    if exception.source_type == "ORDER":
        source_order = db.get(CartonOrder, exception.source_id)
        if source_order is not None and source_order.factory_id == factory_id and source_order.deleted_at:
            raise HTTPException(409, "来源订单已从台账删除，历史异常不能重新打开")
    if exception.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="异常记录已更新，请刷新后重试")
    if exception.status == "CLOSED" and payload.status != "OPEN":
        raise HTTPException(status_code=409, detail="已关闭异常只能重新打开")
    timestamp = now_text()
    exception.status = payload.status
    if payload.owner_department:
        exception.owner_department = payload.owner_department
    exception.resolution_note = payload.resolution_note
    exception.revision += 1
    exception.updated_by = user.id
    exception.updated_by_name = user.display_name
    exception.updated_at = timestamp
    if payload.status in {"RESOLVED", "CLOSED"}:
        if exception.source_type == "WEEKLY_SCHEDULE" and batch is not None:
            from app.services.carton_dashboard import SourceIndex
            from app.services.carton_schedule_decisions import record_review
            source = SourceIndex(import_batch_out(batch).parse_summary.get("rows", [])).find(
                CartonExceptionOut.model_validate(exception).model_dump())
            if source:
                derived_date = exception.category == "SCHEDULE_DATE_MISMATCH" and exception.title == PLACED_DATE_EXCEPTION_TITLE
                record_review(db, user, factory_id, batch.id, source.get("source_sheet"), source.get("source_row"),
                              strict=False, from_date_exception=derived_date)
        exception.resolved_by = user.id
        exception.resolved_by_name = user.display_name
        exception.resolved_at = timestamp
    else:
        exception.resolved_by = ""
        exception.resolved_by_name = ""
        exception.resolved_at = ""
    _audit(
        db,
        user,
        factory_id,
        "EXCEPTION_STATUS_UPDATED",
        "carton_exception",
        exception.id,
        {"status": payload.status, "resolution_note": payload.resolution_note},
    )
    db.flush()
    if commit:
        db.commit()
        db.refresh(exception)
    return exception


PRIVATE_AUDIT_ENTITIES = ("carton_material_folder", "carton_material_default", "carton_material_request",
                          "carton_print_split", "huakang_b_schedule", "carton_sales_upload", "carton_handoff_monitor")


def audit_query_options(db, factory_id):
    from app.services.carton_query import AUDIT_LABELS
    events = list(db.scalars(select(CartonAuditEvent.event_type).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.entity_type.notin_(PRIVATE_AUDIT_ENTITIES)).distinct()))
    actors = db.execute(select(CartonAuditEvent.actor_user_id, CartonAuditEvent.actor_name).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.entity_type.notin_(PRIVATE_AUDIT_ENTITIES)).distinct()).all()
    names = dict(actors)
    return dict(event_types={code: AUDIT_LABELS.get(code, "其他纸箱操作") for code in sorted(events)},
                actors=[{"id": key, "name": value or key} for key, value in sorted(names.items(), key=lambda pair: pair[1] or pair[0])])


def list_audit_events(
    db: Session,
    factory_id: str,
    *,
    search: str = "",
    event_type: str = "",
    actor_user_id: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 100,
    offset: int = 0,
    sort: str = "DESC",
    summary_only: bool = False,
) -> tuple[int, list[CartonAuditEventOut]]:
    from app.services.carton_query import AUDIT_LABELS, date_bounds, literal_pattern
    first, after = date_bounds(date_from, date_to)
    query = select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type.notin_(PRIVATE_AUDIT_ENTITIES))
    if event_type:
        query = query.where(CartonAuditEvent.event_type == event_type)
    if actor_user_id:
        query = query.where(CartonAuditEvent.actor_user_id == actor_user_id)
    if first:
        query = query.where(CartonAuditEvent.created_at >= first)
    if after:
        query = query.where(CartonAuditEvent.created_at < after)
    if search:
        pattern = literal_pattern(search)
        query = query.where(
            or_(
                CartonAuditEvent.event_type.ilike(pattern, escape="!"),
                CartonAuditEvent.entity_type.ilike(pattern, escape="!"),
                CartonAuditEvent.entity_id.ilike(pattern, escape="!"),
                CartonAuditEvent.actor_name.ilike(pattern, escape="!"),
                CartonAuditEvent.detail_json.ilike(pattern, escape="!"),
                CartonAuditEvent.event_type.in_([key for key, label in AUDIT_LABELS.items() if search.casefold() in label.casefold()]),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if summary_only:
        query = query.options(defer(CartonAuditEvent.detail_json, raiseload=True))
    rows = list(
        db.scalars(
            query.order_by(CartonAuditEvent.sequence.asc() if sort == "ASC" else CartonAuditEvent.sequence.desc()).limit(limit).offset(offset)
        ).all()
    )
    items: list[CartonAuditEventOut] = []
    for row in rows:
        try:
            detail = {} if summary_only else json.loads(row.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            detail = {"message": "历史操作详情无法解析"}
        if row.entity_type == "carton_monthly_settlement" and isinstance(detail, dict):
            detail = {key: detail[key] for key in ("version", "reason", "fingerprint", "totals") if key in detail}
        if row.id.startswith(("CAE-REQ-", "CAE-OCR-")) and isinstance(detail, dict):
            detail.pop("request", None)  # Transport retry evidence is not a business log field.
        items.append(
            CartonAuditEventOut(
                sequence=row.sequence,
                id=row.id,
                factory_id=row.factory_id,
                event_type=row.event_type,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                detail=detail if isinstance(detail, dict) else {"value": detail},
                detail_loaded=not summary_only,
                actor_user_id=row.actor_user_id,
                actor_name=row.actor_name,
                created_at=row.created_at,
            )
        )
    return int(total), items


def get_audit_event(db: Session, factory_id: str, event_id: str) -> CartonAuditEventOut:
    row = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.id == event_id))
    if row is None or row.entity_type in PRIVATE_AUDIT_ENTITIES:
        raise HTTPException(404, "操作记录不存在")
    try:
        detail = json.loads(row.detail_json or "{}")
    except (TypeError, json.JSONDecodeError):
        detail = {"message": "历史操作详情无法解析"}
    if row.id.startswith(("CAE-REQ-", "CAE-OCR-")) and isinstance(detail, dict):
        detail.pop("request", None)
    return CartonAuditEventOut(sequence=row.sequence, id=row.id, factory_id=row.factory_id,
        event_type=row.event_type, entity_type=row.entity_type, entity_id=row.entity_id,
        detail=detail if isinstance(detail, dict) else {"value": detail}, actor_user_id=row.actor_user_id,
        actor_name=row.actor_name, created_at=row.created_at)
