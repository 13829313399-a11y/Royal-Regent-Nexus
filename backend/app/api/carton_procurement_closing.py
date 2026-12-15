"""Inventory month-end closing and unlocking."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission
from app.db import get_db
from app.schemas.carton_procurement import (
    CartonClosingGenerateRequest,
    CartonClosingOut,
    CartonClosingStatusRequest,
    CartonClosingUnlockRequest,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_inventory_closing import inventory_month_report
from app.services.carton_procurement import (
    closing_out,
    closing_outputs,
    generate_closings,
    list_closings,
    unlock_closing,
    update_closing_status,
)


router = APIRouter()


@router.get("/closings", response_model=list[CartonClosingOut])
def get_closings(
    factory_id: str,
    period: str = Query(default="", max_length=7),
    customer_code: str = Query(default="", max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    rows = list_closings(
        db,
        factory_id,
        period=period.strip(),
        customer_code=customer_code.strip(),
    )
    return closing_outputs(db, rows)


@router.get("/closings/live")
def get_inventory_month_report(
    factory_id: str,
    period: str = Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_monthly_settlement import require_monthly_read

    require_monthly_read(db, current_user, factory_id)
    return inventory_month_report(db, factory_id, period)


@router.post("/closings/generate", response_model=list[CartonClosingOut])
def post_closing_generation(
    payload: CartonClosingGenerateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:closing_manage", payload.factory_id)
    return closing_outputs(db, generate_closings(db, payload, current_user))


@router.post("/closings/{closing_id}/status", response_model=CartonClosingOut)
def post_closing_status(
    closing_id: str,
    payload: CartonClosingStatusRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:closing_manage", payload.factory_id)
    if payload.status == "LOCKED":
        _ensure_permission(db, current_user, "carton_procurement:order_adjust", payload.factory_id)
    return closing_out(db, update_closing_status(db, closing_id, payload, current_user))


@router.post("/closings/{closing_id}/unlock", response_model=CartonClosingOut)
def post_closing_unlock(
    closing_id: str, payload: CartonClosingUnlockRequest,
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:closing_manage", payload.factory_id)
    _ensure_permission(db, current_user, "carton_procurement:order_adjust", payload.factory_id)
    return closing_out(db, unlock_closing(db, closing_id, payload, current_user))
