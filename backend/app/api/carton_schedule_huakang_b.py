"""Shared Huakang B schedule upload endpoints for business and warehouse."""

from hashlib import sha256
from io import BytesIO
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _read_carton_upload
from app.db import get_db
from app.models.carton_procurement import CartonAuditEvent
from app.models.customer_order_ledger import OrderLedgerSource
from app.services import carton_file_jobs as jobs, carton_schedule_huakang_b as service
from app.services.auth import AuthContext, get_current_user
from app.services.carton_schedule_coverage import normalize_scope

router = APIRouter(prefix="/huakang-b-schedule")


class Mapping(BaseModel):
    as_of_date: str | None = Field(default=None, max_length=10)
    overrides: dict[str, str] = Field(default_factory=dict, max_length=500)


class Confirm(Mapping):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def _version(origin, day, *, require_date=False):
    if origin == "business" and not day and not require_date:
        return ""
    return normalize_scope({"scope_mode": "INCREMENTAL", "as_of_date": day})["as_of_date"]


def _review_date(job, payload, *, confirming=False):
    # The same uploaded bytes may be open in several tabs. Never mutate job metadata.
    origin = job.metadata["huakang_b_origin"]
    day = job.metadata["as_of_date"]
    if origin == "business" and payload.as_of_date is not None:
        day = payload.as_of_date
    return _version(origin, day, require_date=confirming)


@router.post("/jobs", status_code=202)
def start(factory_id: str, origin: Literal["business", "warehouse"], file: UploadFile = File(...),
          as_of_date: str = Form("", max_length=10), temporary: bool = Form(False),
          db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    service.authorize(db, user, factory_id, origin)
    day = _version(origin, as_of_date)
    content = _read_carton_upload(file, "WEEKLY_SCHEDULE")
    metadata = dict(huakang_b_origin=origin, as_of_date=day, content_type=file.content_type)
    if origin == "business" and temporary:
        # Auto-previews belong to one dialog. Never release a second tab's deduplicated job.
        metadata["preview_instance"] = uuid4().hex
    db.rollback()
    return jobs.start_job(user.id, factory_id, "parse", ("WEEKLY_SCHEDULE", file.filename or "", content, factory_id), metadata)


def _job(db, user, factory, identifier):
    job = jobs.get_job(identifier, user.id, factory)
    origin = job.metadata.get("huakang_b_origin")
    if not origin:
        raise HTTPException(404, "华康 B 排期任务不存在")
    service.authorize(db, user, factory, origin)
    return job, origin


@router.get("/jobs/{identifier}")
def preview(identifier: str, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    job, origin = _job(db, user, factory_id, identifier)
    status = jobs.job_status(job)
    if status["status"] in {"READY", "COMPLETED"}:
        with jobs.result(job) as (parsed, args):
            status["preview"], _, _ = service.build_plan(db, user, origin, parsed, sha256(args[2]).hexdigest(), job.metadata["as_of_date"])
    return status


@router.post("/jobs/{identifier}/release", status_code=204)
def release(identifier: str, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    job, origin = _job(db, user, factory_id, identifier)
    if origin != "business" or not job.metadata.get("preview_instance"):
        raise HTTPException(404, "临时排期任务不存在")
    jobs.release_preview(job)


@router.post("/jobs/{identifier}/mapping")
def mapping(identifier: str, factory_id: str, payload: Mapping, db: Session = Depends(get_db),
            user: AuthContext = Depends(get_current_user)):
    job, origin = _job(db, user, factory_id, identifier)
    with jobs.result(job) as (parsed, args):
        result, _, _ = service.build_plan(db, user, origin, parsed, sha256(args[2]).hexdigest(),
                                         _review_date(job, payload), payload.overrides)
    return result


@router.post("/jobs/{identifier}/confirm")
def confirm(identifier: str, factory_id: str, payload: Confirm, request: Request, db: Session = Depends(get_db),
            user: AuthContext = Depends(get_current_user)):
    job, origin = _job(db, user, factory_id, identifier)
    with jobs.result(job) as (parsed, args):
        try:
            result = service.confirm(db, user, origin, args[1], args[2], parsed, _review_date(job, payload, confirming=True),
                                     payload.fingerprint, job.metadata["content_type"], refresh_actor=lambda: get_current_user(request, db), overrides=payload.overrides)
        except (IntegrityError, OperationalError) as exc:
            db.rollback()
            raise HTTPException(409, "订单或仓库排期正在更新，请重新预览。此次未部分保存。") from exc
        except BaseException:
            db.rollback()
            raise
        job.status = "COMPLETED"
        return result


@router.get("/evidence")
def evidence(factory_id: str, origin: Literal["business", "warehouse"], db: Session = Depends(get_db),
             user: AuthContext = Depends(get_current_user)):
    service.authorize(db, user, factory_id, origin)
    events = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.actor_user_id == user.id, CartonAuditEvent.event_type == service.ARCHIVE_EVENT,
    ).order_by(CartonAuditEvent.sequence.desc()).limit(20))
    receipts = []
    for event in events:
        detail = json.loads(event.detail_json)
        if detail.get("origin") != origin:
            continue
        detail.pop("fingerprint", None)
        receipts.append({**detail, "record_id": event.id})
    return receipts


@router.get("/original")
def original(request: Request, factory_id: str, digest: str = Query(pattern=r"^[a-f0-9]{64}$"),
             batch_id: str | None = Query(None, min_length=1, max_length=96),
             db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return _download_archive(request, db, user, factory_id, digest, batch_id, heyuan=False)


@router.get("/archive-heyuan")
def archived_heyuan(request: Request, factory_id: str, digest: str = Query(pattern=r"^[a-f0-9]{64}$"),
                    batch_id: str = Query(min_length=1, max_length=96),
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_jp_downloads import require_download

    response = _download_archive(request, db, user, factory_id, digest, batch_id, heyuan=True)
    # _export ends the read transaction before running the file worker.
    # Check the live session and assignment again before releasing any bytes.
    current = get_current_user(request, db)
    service.authorize(db, current, factory_id, "warehouse")
    require_download(db, current, digest, batch_id, heyuan=True)
    return response


def _download_archive(request, db, user, factory_id, digest, batch_id, *, heyuan):
    from urllib.parse import quote
    from app.services.carton_jp_downloads import check_jp_sheets, require_download

    service.authorize(db, user, factory_id, "warehouse")
    from app.services.carton_special_requests import allowed
    legacy = set()
    mode = require_download(db, user, digest, batch_id, heyuan=heyuan, legacy=legacy)
    source = db.scalar(select(OrderLedgerSource).where(OrderLedgerSource.factory_id == factory_id,
        OrderLedgerSource.customer_code == service.ARCHIVE_CUSTOMER, OrderLedgerSource.kind.in_(service.ARCHIVE_KINDS),
        OrderLedgerSource.sha256 == digest))
    if source is None or sha256(source.content).hexdigest() != digest:
        raise HTTPException(404, "华康 B 排期原件缺失或校验失败")
    if mode in ("JP", "UNIFIED") and (heyuan or not allowed(user, factory_id, "order_adjust")):
        check_jp_sheets(source.content, unified=mode == "UNIFIED")
    content, filename = source.content, source.file_name
    if legacy and (heyuan or not allowed(user, factory_id, "order_adjust")):
        from app.services.carton_schedule_tracking import normalized
        db.rollback()
        parsed = jobs.run_file_job("parse", "WEEKLY_SCHEDULE", filename, content, factory_id)
        names = {normalized(r["source_customer_name"]) for r in (*parsed["rows"], *parsed.get("huakang_b_history", []))}
        current = get_current_user(request, db)
        service.authorize(db, current, factory_id, "warehouse")
        if (parsed.get("workbook_scope") != "verified" or names != legacy
                or require_download(db, current, digest, batch_id, heyuan=heyuan) != mode):
            raise HTTPException(403, "请主管核对整份华康 B 排期原表的客户归属")
    if heyuan:
        return _export(db, filename, content)
    return StreamingResponse(BytesIO(content), media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename),
                 "Cache-Control": "private, no-store"})


@router.post("/export-heyuan")
def export_heyuan(factory_id: str, file: UploadFile = File(...), db: Session = Depends(get_db),
                  user: AuthContext = Depends(get_current_user)):
    service.authorize_business(db, user, factory_id, "customer_order:read")
    return _export(db, file.filename, _read_carton_upload(file, "WEEKLY_SCHEDULE"))


@router.post("/jobs/{identifier}/export-heyuan")
def export_from_preview(identifier: str, factory_id: str, db: Session = Depends(get_db),
                        user: AuthContext = Depends(get_current_user)):
    job, origin = _job(db, user, factory_id, identifier)
    if origin != "business":
        raise HTTPException(404, "华康 B 业务排期任务不存在")
    service.authorize_business(db, user, factory_id, "customer_order:read")
    with jobs.result(job) as (parsed, args):
        if parsed.get("engine") != "huakang-b-justplay":
            raise HTTPException(422, "已有统一排期，无需再次转换")
        filename, content = args[1:3]
    # Conversion runs outside the job lock so customer review can proceed.
    return _export(db, filename, content)


def _export(db, filename, content):
    from pathlib import Path
    from urllib.parse import quote

    filename = Path((filename or "").replace("\\", "/")).name
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(422, "请选择 Justplay 原始 .xlsx 排货报表")
    db.rollback()
    output = jobs.run_file_job("huakang_b_export", content, filename)
    return StreamingResponse(BytesIO(output), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("华康B_河源业务统一排期.xlsx"),
                 "Cache-Control": "private, no-store"})
