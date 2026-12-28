"""Schedule and delivery file jobs, imports and batch withdrawal."""
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission, _read_carton_upload
from app.db import get_db
from app.schemas.carton_procurement import (
    CartonImportBatchListOut,
    CartonImportBatchOut,
    CartonImportBatchUndoRequest,
)
from app.services import carton_file_jobs as file_jobs
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import (
    create_import_batch,
    delete_unmatched_delivery_import,
    get_import_batch,
    get_latest_import_batch,
    list_import_batches,
)


router = APIRouter()


def _isolated_import(db, factory, kind, file, user, profile=None):
    content = _read_carton_upload(file, kind)
    db.rollback()  # Release the read-only authorization connection before CPU work.
    parsed = file_jobs.run_file_job("parse", kind, file.filename or "", content, factory)
    # Permission is checked again after a possibly long file operation.
    from app.services.auth import build_auth_context, get_authenticated_user
    user = build_auth_context(db, get_authenticated_user(db, user))
    _ensure_permission(db, user, "carton_procurement:import", factory)
    return create_import_batch(db, factory, kind, file, content, user,
        import_profile=profile, parsed_source=parsed)


@router.post("/file-jobs/imports", status_code=202)
def start_import_job(
    factory_id: str,
    import_type: Literal["WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE", "DELIVERY_NOTE"],
    file: UploadFile = File(...), customer_code: str = Form(default="", max_length=64),
    scope_mode: str = Form(default="UNDECLARED", max_length=16), as_of_date: str = Form(default="", max_length=10),
    coverage_start: str = Form(default="", max_length=10), coverage_end: str = Form(default="", max_length=10),
    full_scope_confirmed: bool = Form(default=False),
    advance_days: int = Query(default=3, ge=0, le=30),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_procurement import get_active_customer
        customer_code = get_active_customer(db, factory_id, customer_code).customer_code
    content = _read_carton_upload(file, import_type)
    profile = {"customer_code": customer_code} if import_type == "WEEKLY_SCHEDULE" else {"advance_days": advance_days} if import_type == "INSPECTION_SCHEDULE" else {}
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_coverage import normalize_scope
        profile = normalize_scope(dict(profile, scope_mode=scope_mode, as_of_date=as_of_date,
            coverage_start=coverage_start, coverage_end=coverage_end, full_scope_confirmed=full_scope_confirmed))
    metadata = {"filename": file.filename, "content_type": file.content_type, "profile": profile}
    db.rollback()
    return file_jobs.start_job(current_user.id, factory_id, "parse",
        (import_type, file.filename or "", content, factory_id), metadata)


@router.get("/file-jobs/{job_id}")
def read_file_job(job_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return file_jobs.job_status(file_jobs.get_job(job_id, current_user.id, factory_id))


@router.post("/file-jobs/{job_id}/complete", response_model=CartonImportBatchOut)
def complete_import_job(job_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    job = file_jobs.get_job(job_id, current_user.id, factory_id)
    if job.operation != "parse" or job.metadata.get("huakang_b_origin"):
        raise HTTPException(422, "此任务不是导入任务")
    with file_jobs.result(job) as (parsed, args):
        if job.batch_id:
            from app.services.carton_schedule_coverage import completed_batch
            return completed_batch(db, current_user, factory_id, job.batch_id)
        kind, filename, content = args[:3]
        upload = SimpleNamespace(filename=filename, content_type=job.metadata["content_type"])
        batch = create_import_batch(db, factory_id, kind, upload, content, current_user,
            import_profile=job.metadata["profile"], parsed_source=parsed)
        job.batch_id, job.status = batch.id, "COMPLETED"
        return batch


@router.post("/receipt-imports", response_model=CartonImportBatchOut, status_code=201)
def post_receipt_import(
    factory_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    return _isolated_import(db, factory_id, "DELIVERY_NOTE", file, current_user)


@router.post("/weekly-imports", response_model=CartonImportBatchOut, status_code=201)
def post_weekly_import(
    factory_id: str,
    customer_code: str = Form(..., min_length=1, max_length=64),
    file: UploadFile = File(...),
    scope_mode: str = Form(default="UNDECLARED", max_length=16), as_of_date: str = Form(default="", max_length=10),
    coverage_start: str = Form(default="", max_length=10), coverage_end: str = Form(default="", max_length=10),
    full_scope_confirmed: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    from app.services.carton_schedule_coverage import normalize_scope
    profile = normalize_scope(dict(customer_code=customer_code, scope_mode=scope_mode, as_of_date=as_of_date,
        coverage_start=coverage_start, coverage_end=coverage_end, full_scope_confirmed=full_scope_confirmed))
    return _isolated_import(db, factory_id, "WEEKLY_SCHEDULE", file, current_user, profile)


@router.post("/inspection-imports", response_model=CartonImportBatchOut, status_code=201)
def post_inspection_import(
    factory_id: str,
    advance_days: int = Query(default=3, ge=0, le=30),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    return _isolated_import(db, factory_id, "INSPECTION_SCHEDULE", file, current_user, {"advance_days": advance_days})


@router.get("/receipt-imports/latest", response_model=CartonImportBatchOut | None)
def get_latest_receipt_import(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return get_latest_import_batch(db, factory_id, "DELIVERY_NOTE")


@router.delete("/receipt-imports/{batch_id}", status_code=204)
def remove_unmatched_receipt_import(
    batch_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:import", factory_id)
    delete_unmatched_delivery_import(db, factory_id, batch_id, current_user)


@router.get("/imports", response_model=CartonImportBatchListOut)
def get_imports(
    factory_id: str,
    import_type: str = Query(default="", max_length=32),
    import_types: str = Query(default="", max_length=96),
    status: str = Query(default="", max_length=16),
    date_from: str = Query(default="", max_length=10),
    date_to: str = Query(default="", max_length=10),
    summary_only: bool = False,
    search: str = Query(default="", max_length=128),
    customer_code: str = Query(default="", max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    total, items = list_import_batches(
        db,
        factory_id,
        import_type=import_type.strip(),
        import_types=import_types.strip(),
        status=status.strip(),
        date_from=date_from.strip(),
        date_to=date_to.strip(),
        summary_only=summary_only,
        history_actor_id=current_user.id,
        search=search.strip(),
        customer_code=customer_code.strip(),
        limit=limit,
        offset=offset,
    )
    if summary_only and ("WEEKLY_SCHEDULE" in import_types.split(",") or import_type == "WEEKLY_SCHEDULE"):
        from app.services.carton_schedule_withdraw import history

        eligibility = history(db, current_user, factory_id, items)
        items = [item.model_copy(update={"schedule_withdraw": eligibility.get(item.id)}) for item in items]
    if summary_only:
        from app.services.carton_schedule_received import permissions
        permitted = permissions(db, current_user, factory_id, items)
        for item in items:
            item.parse_summary.pop("received_candidate", None)
            if item.id in permitted:
                item.parse_summary["synced_download"] = True
    if summary_only and factory_id == "huakang-b":
        from app.services.carton_jp_downloads import modes

        pending = {}
        downloads = modes(db, current_user, items, pending=pending)
        for item in items:
            if item.id in downloads:
                item.parse_summary["archive_download"] = downloads[item.id]
                if item.id in pending and downloads[item.id] != "ORIGINAL":
                    item.parse_summary["download_scope_pending"] = True
    return CartonImportBatchListOut(
        factory_id=factory_id,
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )


@router.get("/imports/{batch_id}/undo-preview")
def get_import_undo_preview(
    batch_id: str, factory_id: str, db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_schedule_withdraw import build_preview

    factory = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    result, _ = build_preview(db, current_user, factory, batch_id)
    return result


@router.post("/imports/{batch_id}/undo", response_model=CartonImportBatchOut)
def post_import_undo(
    batch_id: str,
    payload: CartonImportBatchUndoRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import undo_schedule_import
    _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return undo_schedule_import(db, batch_id, payload, current_user)


@router.get("/import-customers")
def get_import_customers(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import import_customer_options

    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return import_customer_options(db, factory_id)


@router.get("/imports/{batch_id}", response_model=CartonImportBatchOut)
def get_import_preview(
    batch_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return get_import_batch(db, factory_id, batch_id)


@router.get("/imports/{batch_id}/exception-history")
def get_import_exception_history(batch_id: str, factory_id: str, limit: int = Query(50, ge=1, le=100),
                                 offset: int = Query(0, ge=0), db: Session = Depends(get_db),
                                 user: AuthContext = Depends(get_current_user)):
    from sqlalchemy import func, select
    from app.models.carton_procurement import CartonException, CartonImportBatch
    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    batch = db.get(CartonImportBatch, batch_id)
    if not batch or batch.factory_id != factory or batch.import_type not in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
        raise HTTPException(404, "未找到本厂排期批次")
    query = select(CartonException).where(CartonException.factory_id == factory,
        CartonException.source_id == batch_id, CartonException.source_type == batch.import_type)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(CartonException.created_at.desc(), CartonException.id).offset(offset).limit(limit))
    return {"total": total, "items": [
        {field: getattr(row, field) for field in ("id", "exception_no", "title", "description", "created_at",
            "resolution_note", "resolved_by_name", "resolved_at")}
        for row in rows
    ]}
