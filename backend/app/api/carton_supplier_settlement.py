from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.db import get_db
from app.api.carton_procurement_access import _ensure_permission
from app.services.auth import AuthContext, get_current_user
from app.schemas.carton_supplier_settlement import SettlementSave, SettlementAction, AcceptanceDateUpdate, ReturnDateUpdate, ReturnDateCorrection, MonthlySettlementAction, MonthlySnapshotAction
from app.services import carton_supplier_settlement as service
from app.services import carton_monthly_settlement as monthly

router = APIRouter(prefix="/api/carton-procurement", tags=["carton-supplier-settlement"])


@router.get("/monthly-settlements/export.xlsx")
def monthly_export(factory_id: str, period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), currency: str = "CNY",
                   scope: Literal["LIVE", "CONFIRMED", "FILTERED"] = "LIVE", version: int | None = Query(None, ge=1),
                   customer_key: str = "", search: str = "", db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_monthly_export import export
    monthly.require_monthly_read(db, user, factory_id)
    db.close()
    return export(factory_id, period, currency, scope, version, customer_key, search, external=False)


@router.get("/monthly-settlements/workspace")
def monthly_workspace(factory_id: str, period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                      currency: str = "CNY", db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    monthly.require_monthly_read(db, user, factory_id)
    from app.services.carton_price_correction import can_role
    authorized = monthly.can_submit(user, factory_id) and monthly.can_reopen(user, factory_id)
    can_review_prices = can_role(db, user, factory_id, "propose") or can_role(db, user, factory_id, "final")
    db.close()
    data = monthly.public_workspace(monthly.read_workspace(factory_id, period, currency), external=False,
                                    authorized=authorized, actor_id=user.id)
    return dict(data, can_review_prices=can_review_prices,
                can_reopen=data["can_reopen"] and monthly.can_reopen(user, factory_id))


@router.post("/monthly-settlements/submit", dependencies=[Depends(monthly.whole_month_request)])
def monthly_submit(payload: MonthlySnapshotAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return monthly.snapshot_action(db, user, payload, monthly.SUBMIT_EVENT)


@router.post("/monthly-settlements/confirm", dependencies=[Depends(monthly.whole_month_request)])
def monthly_internal_confirm(payload: MonthlySnapshotAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return monthly.snapshot_action(db, user, payload, monthly.INTERNAL_CONFIRM)


@router.post("/monthly-settlements/dispute", dependencies=[Depends(monthly.whole_month_request)])
def monthly_internal_dispute(payload: MonthlySnapshotAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return monthly.snapshot_action(db, user, payload, monthly.INTERNAL_DISPUTE)


@router.post("/monthly-settlements/reopen", dependencies=[Depends(monthly.whole_month_request)])
def monthly_reopen(payload: MonthlySnapshotAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return monthly.snapshot_action(db, user, payload, monthly.REOPEN_EVENT)


@router.post("/monthly-settlements/lock")
def monthly_lock(payload: MonthlySettlementAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    raise HTTPException(410, "新月结锁定已停用；本月对账仅供核对，请按原月结流程办理")


@router.post("/monthly-settlements/unlock")
def monthly_unlock(payload: MonthlySettlementAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    raise HTTPException(410, "新月结锁定已停用；本月对账仅供核对，请按原月结流程办理")


@router.get("/supplier-settlements/workspace")
def workspace(factory_id: str, period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
              supplier_id: str | None = None, currency: str = "CNY",
              db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return service.workspace(db, factory_id, supplier_id, period, currency)


@router.post("/supplier-settlements")
def save(payload: SettlementSave, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:closing_manage", payload.factory_id)
    return service.save(db, payload, user)


@router.post("/supplier-settlements/{identifier}/confirm")
def confirm(identifier: str, payload: SettlementAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:closing_manage", payload.factory_id)
    _ensure_permission(db, user, "carton_procurement:order_adjust", payload.factory_id)
    return service.act(db, identifier, payload, user)


@router.post("/supplier-settlements/{identifier}/reopen")
def reopen(identifier: str, payload: SettlementAction, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:closing_manage", payload.factory_id)
    _ensure_permission(db, user, "carton_procurement:order_adjust", payload.factory_id)
    return service.act(db, identifier, payload, user, reopen=True)


@router.post("/receipts/{identifier}/acceptance-date")
def acceptance_date(identifier: str, payload: AcceptanceDateUpdate, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:closing_manage", payload.factory_id)
    return service.set_acceptance_date(db, identifier, payload, user)


@router.post("/inventory/movements/{identifier}/return-date")
def return_date(identifier: str, payload: ReturnDateUpdate, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    for permission in ("closing_manage", "order_adjust"):
        _ensure_permission(db, user, f"carton_procurement:{permission}", payload.factory_id)
    return service.set_return_date(db, identifier, payload, user)


@router.post("/inventory/movements/{identifier}/return-date/corrections")
def correct_return_date(identifier: str, payload: ReturnDateCorrection, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    for permission in ("closing_manage", "order_adjust"):
        _ensure_permission(db, user, f"carton_procurement:{permission}", payload.factory_id)
    from app.services.carton_return_dates import correct
    return correct(db, identifier, payload, user)
