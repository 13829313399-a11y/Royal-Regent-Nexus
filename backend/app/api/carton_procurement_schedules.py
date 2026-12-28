"""Current schedule, historical evidence and row actions."""
from typing import Literal
from urllib.parse import quote as url_quote

from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission, view_reader
from app.db import get_db
from app.services.carton_schedule_correction import Correction, act as correct_schedule_line
from app.schemas.carton_procurement import (
    CartonImportBatchOut,
    CartonOrderOut,
    CartonScheduleBulkReviewRequest,
    CartonScheduleOrderMarkBulkRequest,
    CartonScheduleOrderMarkRequest,
    CartonScheduleOrderSource,
    CartonScheduleReviewActionRequest,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import (
    get_import_batch,
    schedule_order_state,
    set_schedule_order_mark,
    set_schedule_order_marks,
)
from app.services.carton_schedule_summary import ScheduleSummaryFilters


router = APIRouter()


class DistinctConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: str
    batch_id: str = Field(min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=255)
    source_row: int = Field(ge=1)
    token: str = Field(pattern="^[a-f0-9]{64}$")
    reason: str = Field(min_length=2, max_length=300)


@router.post("/schedule-summary/distinct")
def distinct_orders(payload: DistinctConfirmation, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_supplements import confirm_distinct
    _ensure_permission(db, user, "carton_procurement:import", payload.factory_id)
    return confirm_distinct(db, user, payload)


@router.post("/schedule-corrections")
def correct_line(payload: Correction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:import", payload.factory_id)
    return correct_schedule_line(db, user, payload)


@router.get("/schedule-orders")
def get_schedule_orders(factory_id: str, offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=500),
                        db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_read import schedule_read
    factory_id = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory_id):
        return schedule_orders_projection(db, factory_id, offset=offset, limit=limit)


@router.get("/schedule-summary/revision")
def get_view_revision(factory_id: str, response: Response, db: Session = Depends(view_reader),
                      user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_view import revision

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    response.headers["Cache-Control"] = "private, no-store"
    return {"revision": revision(db, factory, user)}


@router.get("/schedule-summary")
def get_schedule_summary(factory_id: str, db: Session = Depends(view_reader), user: AuthContext = Depends(get_current_user),
                         filters: ScheduleSummaryFilters = Depends(),
                         *, customer_code: str = "", search: str = Query("", max_length=200),
                         queue: Literal["ALL", "ATTENTION", "DATA_ISSUE", "FUTURE", "ORDERED"] = "ALL",
                         offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         expected_version: str = Query("", max_length=64), watch_updates: bool = False):
    from app.services.carton_schedule_view import schedule_page
    from app.services.carton_schedule_correction import for_viewer

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    result = schedule_page(db, factory, viewer=user if watch_updates else None,
                         customer_code=customer_code, search=search, queue=queue,
                         offset=offset, limit=limit, expected_version=expected_version, filters=filters)
    return for_viewer(db, factory, user, result)


def _handoff_factory(db, user, factory_id, response):
    from app.api.customer_order_ledger import authorize
    from app.services.carton_sites import CARTON_SITES

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    if factory not in CARTON_SITES:
        raise HTTPException(404, "当前厂区未开通收件核对")
    authorize(db, user, factory)
    response.headers["Cache-Control"] = "private, no-store"
    return factory


@router.get("/schedule-summary/handoff-status")
def get_handoff_status(factory_id: str, response: Response, db: Session = Depends(view_reader),
                       user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_monitor import last_check

    factory = _handoff_factory(db, user, factory_id, response)
    return last_check(db, factory)


@router.get("/schedule-summary/handoff-check")
def get_handoff_check(factory_id: str, response: Response, db: Session = Depends(view_reader),
                      user: AuthContext = Depends(get_current_user), *, search: str = Query("", max_length=200),
                      status: Literal["ALL", "ISSUES", "OK", "MISSING", "WAREHOUSE", "CHECK", "HISTORY"] = "ISSUES",
                      offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    from app.services.carton_schedule_handoff import handoff_check

    factory = _handoff_factory(db, user, factory_id, response)
    return handoff_check(db, factory, search=search, status=status, offset=offset, limit=limit)


@router.get("/schedule-summary/export")
def export_schedule_summary(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user),
                            expected_version: str = Query("", max_length=64)):
    from app.services.carton_dashboard import read_context
    from app.services.carton_procurement_export import FACTORY_NAMES, XLSX_MEDIA_TYPE
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read
    from app.services.carton_schedule_summary_export import schedule_workbook

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory) as read:
        context, _ = read_context(db, factory)
        effective, refs = for_read(read), read.references
    workbook = schedule_workbook(effective, context, refs=refs, expected_version=expected_version)
    name = FACTORY_NAMES[factory].removesuffix("厂").strip()
    file_name = f"{name}_全厂最新有效排期_{context.today.isoformat()}.xlsx"
    return StreamingResponse(workbook, media_type=XLSX_MEDIA_TYPE, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}",
        "Cache-Control": "private, no-store",
    })


@router.get("/schedule-summary/received")
async def download_received(request: Request, factory_id: str, batch_id: str = Query(min_length=1, max_length=96),
                            db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_received import receipt, workbook
    from app.services.customer_order_carton_schedule import parse_business_schedule, run_order_job

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    name, body, _, _ = receipt(db, user, factory, batch_id)
    parsed = await run_order_job(parse_business_schedule, name, body, factory, db=db)
    # The file worker releases the transaction. Recheck the batch and assignment.
    actor = get_current_user(request, db)
    if actor.id != user.id:
        raise HTTPException(403, "当前账号已变化，请重新进入核对历史")
    _ensure_permission(db, actor, "carton_procurement:read", factory)
    _, current, rows, customer = receipt(db, actor, factory, batch_id)
    if body != current:
        raise HTTPException(409, "本批原件已变化，请刷新重试")
    content = workbook(parsed, rows)
    filename = f"{customer}-同步排期-{batch_id}.xlsx"
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename, safe='')}",
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/schedule-summary/original")
def download_schedule_original(factory_id: str, customer_code: str = Query(min_length=1, max_length=64),
                               db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_customer_assignment import ensure_customer_operation
    from app.services.carton_schedule_original import latest_original
    from app.services.carton_schedule_read import schedule_read

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    customer = customer_code.strip().upper()
    ensure_customer_operation(db, user, factory, customer)
    with schedule_read(db, factory) as read:
        filename, content = latest_original(read, customer)
    return Response(content=content, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename, safe='')}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/schedule-summary/item-group")
def get_schedule_summary_item_group(
    factory_id: str, customer_code: str, item_no: str, has_inner_box: bool,
    filters: ScheduleSummaryFilters = Depends(),
    search: str = Query("", max_length=200), queue: Literal["ALL", "ATTENTION", "DATA_ISSUE", "FUTURE", "ORDERED"] = "ALL",
    expected_version: str = Query("", max_length=64), db: Session = Depends(get_db),
    user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_dashboard import read_context
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read, item_group

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory) as read:
        context, _ = read_context(db, factory)
        return item_group(for_read(read), context, customer_code=customer_code, item_no=item_no,
                          has_inner_box=has_inner_box, queue=queue, search=search,
                          expected_version=expected_version, filters=filters, refs=read.references)


@router.get("/schedule-summary/folded-members")
def get_schedule_folded_members(factory_id: str, batch_id: str, source_sheet: str,
                                source_row: int = Query(ge=1), expected_version: str = Query(min_length=1, max_length=64),
                                db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_dashboard import read_context
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import folded_members, for_read

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory) as read:
        context, _ = read_context(db, factory)
        return folded_members(for_read(read), context, read.references, batch_id, source_sheet, source_row, expected_version)


@router.get("/schedule-summary/location")
def get_schedule_summary_location(factory_id: str, batch_id: str, source_sheet: str,
                                  source_row: int = Query(ge=1), db: Session = Depends(view_reader),
                                  user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_view import schedule_location

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return schedule_location(db, factory, batch_id, source_sheet, source_row)


@router.get("/schedule-history/{batch_id}", response_model=CartonImportBatchOut)
def get_schedule_history(batch_id: str, factory_id: str, db: Session = Depends(get_db),
                         user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_display_evidence import batch_alerts, field_capability, field_notes, summary_list
    from app.services.carton_schedule_read import schedule_read

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory) as read:
        batch = read.batch(batch_id)
        if not batch or batch.import_type not in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
            raise HTTPException(404, "本厂没有该历史排期批次")
        original = read.summary(batch)
        if not isinstance(original, dict):
            original = {"warnings": ["原批次解析记录无法读取"]}
        # Keep generated field hints separate from the imported values.
        row_evidence = [dict(field_notes=field_notes(field_capability(original, row))) if isinstance(row, dict) else {}
                        for row in summary_list(original, "rows")]
        return CartonImportBatchOut.model_validate(batch).model_copy(
            update={"parse_summary": {**original, "row_evidence": row_evidence,
                                     "display_warnings": batch_alerts(original)["warnings"]}}
        )


@router.get("/schedule-summary/submitted-order", response_model=CartonOrderOut | None)
def get_submitted_schedule_order(factory_id: str, request_id: str = Query(min_length=16, max_length=96),
                                 db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import submitted_schedule_order

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return submitted_schedule_order(db, factory, request_id, user)


@router.get("/schedule-summary/source")
def get_schedule_summary_source(factory_id: str, batch_id: str, source_sheet: str, source_row: int,
                                db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import order_sources

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory) as read:
        return order_sources(read, [(batch_id, source_sheet, source_row)])[0]


@router.post("/schedule-summary/sources")
def get_schedule_summary_sources(factory_id: str, sources: list[CartonScheduleOrderSource],
                                 db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import order_sources

    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    if not 1 <= len(sources) <= 100:
        raise HTTPException(422, "请选择 1 至 100 条业务排期")
    with schedule_read(db, factory) as read:
        return order_sources(read, [(s.batch_id, s.source_sheet, s.source_row) for s in sources])


@router.get("/schedule-evidence")
def get_schedule_evidence(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user),
                          *, batch_id: str = ""):
    from app.services.carton_schedule_read import schedule_read
    factory_id = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    with schedule_read(db, factory_id) as read:
        page_size = 500
        page = schedule_orders_projection(db, factory_id, offset=0, limit=page_size)
        orders = page["items"]
        for offset in range(page_size, page["total"], page_size):
            orders.extend(schedule_orders_projection(db, factory_id, offset=offset, limit=page_size, total=page["total"])["items"])
        result = {"orders": orders, "marks": read.order_state}
        if batch_id:
            result["batch"] = get_import_batch(db, factory_id, batch_id)
        return result


def schedule_orders_projection(db, factory_id, *, offset, limit, total=None):
    from sqlalchemy import select, func
    from app.models.carton_procurement import CartonOrder
    query = select(CartonOrder).where(CartonOrder.factory_id == factory_id, CartonOrder.order_kind == "REGULAR", CartonOrder.deleted_at.is_(None))
    if total is None:
        total = db.scalar(select(func.count()).select_from(query.subquery()))
    orders = list(db.scalars(query.order_by(CartonOrder.id).offset(offset).limit(limit)))
    fields = ("id", "factory_id", "order_no", "customer_code", "customer_name", "contract_no", "item_no",
              "customer_po", "status", "product_order_quantity", "product_name", "customer_due_date")
    identifiers = {order.id for order in orders}
    splits = {}
    from app.services.carton_schedule_read import current_read
    read = current_read(db, factory_id)
    for plan in read.order_plans:
        if plan["order_id"] in identifiers:
            splits.setdefault(plan["order_id"], []).append(plan)
    from app.services.carton_order_split_trace import schedule_split_sources
    quantity_matches = read.quantity_matches
    split_sources = schedule_split_sources(db, orders)
    return {"items": [{**{key: getattr(order, key) for key in fields},
                       "split_records": splits.get(order.id, []),
                       "schedule_quantity_matches": quantity_matches.get(order.id, []),
                       "schedule_split_source": split_sources.get(order.id)} for order in orders], "total": total}


@router.get("/schedule-order-marks")
def get_schedule_order_marks(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id):
        return schedule_order_state(db, factory_id, decisions=True)


@router.post("/schedule-change-review")
def review_schedule_change(payload: CartonScheduleReviewActionRequest, db: Session = Depends(get_db),
                           current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_schedule_decisions import record_review
    factory = _ensure_permission(db, current_user, "carton_procurement:import", payload.factory_id)
    if payload.expected_fingerprint:
        from app.services.carton_special_requests import locked_actor
        current_user = locked_actor(db, current_user, factory)
        _ensure_permission(db, current_user, "carton_procurement:import", factory)
    else:
        _lock_receipt_factory(db, factory)
    record_review(db, current_user, factory, payload.batch_id, payload.source_sheet, payload.source_row,
                  inspection_action=payload.inspection_action, expected_fingerprint=payload.expected_fingerprint,
                  reason=payload.reason)
    db.commit()
    return {"reviewed": True}


@router.post("/schedule-change-review/bulk")
def review_schedule_changes(payload: CartonScheduleBulkReviewRequest, db: Session = Depends(get_db),
                            current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_decisions import record_bulk_reviews
    from app.services.carton_special_requests import locked_actor
    factory = _ensure_permission(db, current_user, "carton_procurement:import", payload.factory_id)
    current_user = locked_actor(db, current_user, factory)
    _ensure_permission(db, current_user, "carton_procurement:import", factory)
    return record_bulk_reviews(db, current_user, factory, payload.rows)


@router.post("/schedule-order-marks")
def post_schedule_order_mark(
    payload: CartonScheduleOrderMarkRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:import", payload.factory_id)
    return set_schedule_order_mark(
        db, factory_id, payload.batch_id, payload.source_sheet,
        payload.source_row, payload.marked, current_user,
        reason=payload.reason,
    )


@router.post("/schedule-order-marks/bulk")
def post_schedule_order_marks_bulk(
    payload: CartonScheduleOrderMarkBulkRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:import", payload.factory_id)
    if payload.batch_id is None or payload.current_only:
        from app.services.carton_procurement import set_effective_schedule_order_marks
        from app.services.carton_special_requests import locked_actor

        actor = locked_actor(db, current_user, factory_id)
        _ensure_permission(db, actor, "carton_procurement:import", factory_id)
        return set_effective_schedule_order_marks(
            db, factory_id, [(payload.batch_id or row.batch_id, row.source_sheet, row.source_row) for row in payload.rows],
            payload.marked, actor, reason=payload.reason, same_batch_review=payload.batch_id is not None,
        )
    return set_schedule_order_marks(
        db, factory_id, payload.batch_id,
        [(row.source_sheet, row.source_row) for row in payload.rows],
        payload.marked, current_user,
        reason=payload.reason, bulk_registration=True,
    )
