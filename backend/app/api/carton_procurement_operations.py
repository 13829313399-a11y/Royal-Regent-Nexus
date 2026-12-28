"""Warehouse dashboard, exceptions and audit trail."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission, view_reader
from app.db import get_db
from app.schemas.carton_procurement import (
    CartonAuditEventListOut,
    CartonAuditEventOut,
    CartonDashboardOut,
    CartonExceptionBulkUpdate,
    CartonExceptionListOut,
    CartonExceptionOut,
    CartonExceptionUpdate,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import (
    audit_query_options,
    dashboard,
    list_audit_events,
    list_exceptions,
    require_carton_factory,
    update_exception,
)


router = APIRouter()


@router.get("/dashboard", response_model=CartonDashboardOut)
def get_dashboard(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return dashboard(db, factory_id)


@router.get("/dashboard/workspace")
def get_dashboard_workspace(
    factory_id: str, watch_updates: bool = False,
    customer: str = Query("", max_length=128), search: str = Query("", max_length=128),
    responsibility_scope: Literal["OWN", "ALL"] = "OWN",
    status: Literal["OPEN", "ALL"] = "OPEN",
    kind: Literal["ALL", "ACTIONABLE", "TIMING", "REDUCTION", "SCHEDULE_HOLD", "MISSING_ORDER", "NEW_ORDER", "QUANTITY_INCREASE", "QUANTITY_DECREASE", "QUANTITY_REVIEW", "SCHEDULE_CANCELLED", "CANCELLED_AFTER_ORDER"] = "ALL",
    offset: int = Query(0, ge=0), limit: int = Query(8, ge=1, le=50),
    db: Session = Depends(view_reader), current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_schedule_view import workspace
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return workspace(db, factory_id, current_user, watch_updates=watch_updates, customer=customer,
                     search=search, responsibility_scope=responsibility_scope,
                     status=status, kind=kind, offset=offset, limit=limit)


@router.get("/dashboard/alert-context")
def get_dashboard_alert_context(
    factory_id: str, alert_id: str = Query(..., min_length=1, max_length=4096),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_dashboard import alert_context
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return alert_context(db, factory_id, alert_id)


@router.get("/stocktake-review-pending")
def get_stocktake_review_pending(factory_id: str, period: str = Query("", pattern=r"^(?:\d{4}-(?:0[1-9]|1[0-2]))?$"),
                                 db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_stocktake import pending_stocktake_reviews
    factory = _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return pending_stocktake_reviews(db, factory, period)


@router.get("/exceptions", response_model=CartonExceptionListOut)
def get_exceptions(
    factory_id: str,
    status_filter: str = Query(default="", max_length=24),
    search: str = Query(default="", max_length=128),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    total, items = list_exceptions(
        db,
        factory_id,
        status_filter=status_filter.strip(),
        search=search.strip(),
        limit=limit,
        offset=offset,
    )
    return CartonExceptionListOut(
        factory_id=factory_id,
        total=total,
        limit=limit,
        offset=offset,
        items=[CartonExceptionOut.model_validate(item) for item in items],
    )


@router.post("/exceptions/bulk-update", response_model=list[CartonExceptionOut])
def post_exceptions_bulk_update(
    payload: "CartonExceptionBulkUpdate",
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.identity_policy import lock_mutation
    from app.services.carton_stocktake_policy import require
    lock_mutation(db)
    _lock_receipt_factory(db, require_carton_factory(payload.factory_id))
    current_user = get_current_user(request=request, db=db)
    require(current_user, "carton_procurement:exception_manage", payload.factory_id)
    if len({item.id for item in payload.items}) != len(payload.items):
        raise HTTPException(422, "异常选择不能重复")
    rows = [update_exception(db, item.id, CartonExceptionUpdate(
        factory_id=payload.factory_id, expected_revision=item.expected_revision,
        status=payload.status, resolution_note=payload.resolution_note,
    ), current_user, commit=False) for item in payload.items]
    db.commit()
    return rows


@router.patch("/exceptions/{exception_id}", response_model=CartonExceptionOut)
def patch_exception(
    exception_id: str,
    payload: CartonExceptionUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.identity_policy import lock_mutation
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_stocktake_policy import require
    lock_mutation(db)
    _lock_receipt_factory(db, require_carton_factory(payload.factory_id))
    current_user = get_current_user(request=request, db=db)
    require(current_user, "carton_procurement:exception_manage", payload.factory_id)
    return update_exception(db, exception_id, payload, current_user)


@router.get("/audit-events", response_model=CartonAuditEventListOut)
def get_audit_events(
    factory_id: str,
    search: str = Query(default="", max_length=128),
    event_type: str = Query(default="", max_length=64),
    actor_user_id: str = Query(default="", max_length=64),
    date_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    date_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    sort: Literal["ASC", "DESC"] = "DESC",
    summary_only: bool = False,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    total, items = list_audit_events(
        db,
        factory_id,
        search=search.strip(),
        event_type=event_type.strip(),
        actor_user_id=actor_user_id.strip(),
        date_from=date_from.strip(),
        date_to=date_to.strip(),
        limit=limit,
        offset=offset,
        sort=sort,
        summary_only=summary_only,
    )
    return CartonAuditEventListOut(
        factory_id=factory_id,
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        **audit_query_options(db, factory_id),
    )


@router.get("/audit-events/{event_id}", response_model=CartonAuditEventOut)
def get_audit_detail(event_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import get_audit_event
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return get_audit_event(db, factory_id, event_id)
