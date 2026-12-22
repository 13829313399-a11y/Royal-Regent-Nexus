"""Receipt history, posting and reversal."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission
from app.db import get_db
from app.schemas.carton_procurement import (
    CartonReceiptConfirmRequest,
    CartonReceiptCreate,
    CartonReceiptListOut,
    CartonReceiptOut,
    CartonReceiptReverseRequest,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import (
    confirm_receipt,
    create_receipt,
    list_receipts,
    receipt_out,
    reverse_receipt,
)


router = APIRouter()


@router.get("/receipts", response_model=CartonReceiptListOut)
def get_receipts(
    factory_id: str,
    responsibility_scope: Literal["OWN", "ALL"] = "OWN",
    customer_code: str = Query(default="", max_length=64),
    search: str = Query(default="", max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    total, items = list_receipts(
        db,
        factory_id,
        customer_code=customer_code.strip(),
        search=search.strip(),
        limit=limit,
        offset=offset, user=current_user if responsibility_scope == "OWN" else None,
    )
    return CartonReceiptListOut(
        factory_id=factory_id,
        total=total,
        limit=limit,
        offset=offset,
        items=[receipt_out(db, item) for item in items],
    )


@router.get("/receipt-history")
def get_receipt_history(factory_id: str, responsibility_scope: Literal["OWN", "ALL"] = "OWN",
    business_kind: Literal["", "PURCHASE", "SAMPLE", "WORKSHOP_MISC", "SUPPLIER_GIFT", "LEGACY"] = "",
    customer_code: str = Query(default="", max_length=64), search: str = Query(default="", max_length=128),
    status_filter: Literal["", "PENDING_CONFIRMATION", "POSTED", "REVERSED"] = "",
    date_field: Literal["ACCEPTANCE", "DELIVERY"] = "ACCEPTANCE", date_from: str = "", date_to: str = "",
    sort: Literal["ASC", "DESC"] = "DESC", limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import _receipt_lines
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    total, rows = list_receipts(db, factory_id, user=current_user if responsibility_scope == "OWN" else None,
        customer_code=customer_code.strip(), search=search.strip(), status_filter=status_filter, date_field=date_field,
        date_from=date_from, date_to=date_to, sort=sort, limit=limit, offset=offset, business_kind=business_kind)
    items = []
    for row in rows:
        lines = _receipt_lines(db, row.id)
        from app.services.carton_source_links import receipt_sources
        items.append(dict(**receipt_sources(db, row, lines), id=row.id, receipt_no=row.receipt_no, delivery_note_no=row.delivery_note_no,
            delivery_date=row.delivery_date, acceptance_date=row.acceptance_date, status=row.status,
            confirmed_at=row.confirmed_at, operator=row.confirmed_by_name or row.created_by_name,
            line_count=len(lines), customers="、".join(dict.fromkeys(line.customer_name for line in lines))[:160],
            contracts="、".join(dict.fromkeys(line.contract_no for line in lines if line.contract_no))[:160]))
    return dict(items=items, total=total, limit=limit, offset=offset)


@router.get("/receipts/{receipt_id}", response_model=CartonReceiptOut)
def get_receipt_detail(receipt_id: str, factory_id: str, responsibility_scope: Literal["OWN", "ALL"] = "OWN",
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    _, rows = list_receipts(db, factory_id, receipt_id=receipt_id, user=current_user if responsibility_scope == "OWN" else None)
    if not rows:
        raise HTTPException(404, "收料单不存在或不在当前客户范围")
    return receipt_out(db, rows[0])


@router.post("/receipts", response_model=CartonReceiptOut, status_code=201)
def post_receipt(
    payload: CartonReceiptCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:receipt_write", payload.factory_id)
    return receipt_out(db, create_receipt(db, payload, current_user))


@router.post("/receipts/{receipt_id}/confirm", response_model=CartonReceiptOut)
def post_receipt_confirmation(
    receipt_id: str,
    payload: CartonReceiptConfirmRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:receipt_write", payload.factory_id)
    return receipt_out(db, confirm_receipt(db, receipt_id, payload, current_user))


@router.post("/receipts/{receipt_id}/reverse", response_model=CartonReceiptOut)
def post_receipt_reversal(
    receipt_id: str, payload: CartonReceiptReverseRequest,
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:receipt_write", payload.factory_id)
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return receipt_out(db, reverse_receipt(db, receipt_id, payload, current_user))
