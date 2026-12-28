"""Inventory positions, stocktake, opening stock and movement."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission, _isolated_sheet_upload
from app.db import get_db
from app.schemas.carton_inventory_report import CartonInventoryReportOut
from app.schemas.carton_order_timeline import CartonOrderTimelineOut
from app.schemas.carton_positions import LocationCreate, PositionTransfer
from app.schemas.carton_procurement import (
    CartonHistoryInventoryImportOut,
    CartonInventoryBalanceOut,
    CartonInventoryBulkCreate,
    CartonInventoryFlowSummaryOut,
    CartonInventoryMovementCreate,
    CartonInventoryMovementListOut,
    CartonInventoryMovementOut,
    CartonInventoryPriceConfirmRequest,
    CartonInventoryRelocateRequest,
    CartonInventoryReversalRequest, CartonWorkshopReturnRequest,
)
from app.schemas.carton_stocktake import PostedStocktakeReview, StocktakeAction, StocktakeCreate, StocktakePolicyUpdate
from app.services import (
    carton_file_jobs as file_jobs,
    carton_opening_batches as opening_batches,
    carton_positions as position_service,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_inventory_report import inventory_report
from app.services.carton_order_timeline import order_timeline
from app.services.carton_procurement import (
    confirm_inventory_price,
    create_inventory_movement,
    create_inventory_movements_bulk,
    inventory_balances,
    list_inventory_flow_summary,
    list_movements,
    relocate_inventory,
    reverse_inventory_movement,
)
from app.services.carton_procurement_history_inventory import (
    import_history_inventory,
    preview_history_inventory,
)
from app.services.carton_stocktake import act_stocktake, create_stocktake, list_stocktakes, stocktake_detail


router = APIRouter()


@router.get("/inventory/movements", response_model=CartonInventoryMovementListOut)
def get_inventory_movements(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    search: str = Query(default="", max_length=128),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_inventory_money import annotate_movements
    _lock_receipt_factory(db, factory_id)
    total, items = list_movements(
        db,
        factory_id,
        customer_code=customer_code.strip(),
        search=search.strip(),
        limit=limit,
        offset=offset,
    )
    items = annotate_movements(db, factory_id, items)
    return CartonInventoryMovementListOut(
        factory_id=factory_id,
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )


@router.get("/inventory/movement-history")
def get_inventory_movement_history(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    customer_name: str = Query(default="", max_length=255),
    search: str = Query(default="", max_length=128),
    movement_type: Literal["", "INBOUND", "OUTBOUND", "ADJUSTMENT", "REVERSAL", "WORKSHOP_RETURN"] = "",
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_inventory_history import inventory_movement_history
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    _lock_receipt_factory(db, factory_id)
    return inventory_movement_history(db, factory_id, customer_code=customer_code.strip(),
        customer_name=customer_name.strip(), search=search.strip(), movement_type=movement_type, date_from=date_from, date_to=date_to,
        limit=limit, offset=offset)


@router.post(
    "/inventory/history-imports",
    response_model=CartonHistoryInventoryImportOut,
    status_code=201,
)
def post_history_inventory_import(
    factory_id: str,
    file: UploadFile = File(...),
    options: str | None = Form(default=None),
    expected_preview_fingerprint: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(
        db, current_user, "carton_procurement:inventory_write", factory_id
    )
    with _isolated_sheet_upload(db, file, factory_id, current_user, "carton_procurement:inventory_write") as (content, current_user):
        return import_history_inventory(db, factory_id, file.filename or "history-inventory.xlsx", content,
            current_user, options=options, expected_preview_fingerprint=expected_preview_fingerprint)


@router.post("/inventory/history-imports/preview")
def post_history_inventory_preview(
    factory_id: str,
    file: UploadFile = File(...),
    options: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id=_ensure_permission(db,current_user,"carton_procurement:inventory_write",factory_id)
    with _isolated_sheet_upload(db, file, factory_id, current_user, "carton_procurement:inventory_write") as (content, _):
        return preview_history_inventory(db,factory_id,file.filename or "history-inventory.xlsx",content,options=options)


@router.get("/inventory/history-imports/batches")
def opening_batches_list(factory_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                         db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _ensure_permission(db, user, "carton_procurement:inventory_write", factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, factory)
    return opening_batches.list_batches(db, factory, limit, offset)


@router.post("/inventory/history-imports/batches/{batch_id}/reversal-preview")
def opening_batch_reversal_preview(batch_id: str, factory_id: str, db: Session = Depends(get_db),
                                   user: AuthContext = Depends(get_current_user)):
    factory = _ensure_permission(db, user, "carton_procurement:inventory_write", factory_id)
    return opening_batches.preview_batch_reversal(db, factory, batch_id)


@router.post("/inventory/history-imports/batches/{batch_id}/reverse")
def opening_batch_reverse(batch_id: str, payload: opening_batches.OpeningBatchReversal,
                          db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.auth import build_auth_context, get_authenticated_user
    actor = build_auth_context(db, get_authenticated_user(db, user))
    _ensure_permission(db, actor, "carton_procurement:inventory_write", payload.factory_id)
    return opening_batches.reverse_batch(db, batch_id, payload, actor)


@router.get("/stocktakes")
def stocktakes_list(factory_id: str, limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0),
                    status: Literal["", "DRAFT", "SUBMITTED", "POSTED", "CANCELLED"] = "",
                    date_from: str = "", date_to: str = "", sort: Literal["ASC", "DESC"] = "DESC",
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return list_stocktakes(db, factory_id, limit, offset, status, date_from, date_to, sort)


@router.get("/stocktake-policy")
def stocktake_policy_get(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_stocktake_policy import policy
    _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return policy(db, factory_id)


@router.put("/stocktake-policy")
def stocktake_policy_put(payload: StocktakePolicyUpdate, request: Request,
                         db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_stocktake_policy import update_policy
    return update_policy(db, payload, user, refresh_user=lambda: get_current_user(request=request, db=db))


@router.get("/stocktake-assignees")
def stocktake_assignees(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_stocktake_control import candidates
    _ensure_permission(db, user, "carton_procurement:inventory_write", factory_id)
    _ensure_permission(db, user, "carton_procurement:order_adjust", factory_id)
    return candidates(db, factory_id)


@router.get("/stocktakes/{identifier}")
def stocktakes_detail(identifier: str, factory_id: str, db: Session = Depends(get_db),
                      user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:read", factory_id)
    return jsonable_encoder(stocktake_detail(db, factory_id, identifier), custom_encoder={Decimal: str})


@router.post("/stocktakes", status_code=201)
def stocktakes_create(payload: StocktakeCreate, db: Session = Depends(get_db),
                      user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:inventory_write", payload.factory_id)
    return jsonable_encoder(create_stocktake(db, payload, user), custom_encoder={Decimal: str})


@router.post("/stocktakes/{identifier}/actions")
def stocktakes_action(identifier: str, payload: StocktakeAction, request: Request, db: Session = Depends(get_db),
                      user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, "carton_procurement:inventory_write", payload.factory_id)
    if payload.action in ("APPROVE", "RETURN", "CANCEL", "TRANSFER"):
        doc = stocktake_detail(db, payload.factory_id, identifier)
        if payload.action != "CANCEL" or doc["assignee_id"] != user.id:
            _ensure_permission(db, user, "carton_procurement:order_adjust", payload.factory_id)
    return jsonable_encoder(act_stocktake(db, identifier, payload, user,
        refresh_user=lambda: get_current_user(request=request, db=db)), custom_encoder={Decimal: str})


@router.post("/stocktakes/{identifier}/review-posted")
def stocktakes_review_posted(identifier: str, payload: PostedStocktakeReview, request: Request,
                             db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_stocktake import review_posted_stocktake
    _ensure_permission(db, user, "carton_procurement:read", payload.factory_id)
    result = review_posted_stocktake(db, identifier, payload, user, lambda: get_current_user(request=request, db=db))
    return jsonable_encoder(result, custom_encoder={Decimal: str})


@router.get("/inventory/balances", response_model=list[CartonInventoryBalanceOut])
def get_inventory_balances(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_inventory_money import annotate_balances
    _lock_receipt_factory(db, factory_id)
    rows = annotate_balances(db, factory_id, inventory_balances(db, factory_id))
    return [row for row in rows if not customer_code.strip() or row.customer_code == customer_code.strip()]


@router.post("/inventory/issue-photo")
def post_inventory_issue_photo(
    request: Request,
    factory_id: str = Form(...),
    file: UploadFile = File(...),
    allow_server_vision: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_issue_photo import MAX_PHOTO_BYTES, PHOTO_EXTENSIONS

    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", factory_id)
    extension = Path(file.filename or "").suffix.lower()
    if extension not in PHOTO_EXTENSIONS:
        raise HTTPException(422, "请上传 JPG 或 PNG 领料单照片。")
    content = file.file.read(MAX_PHOTO_BYTES + 1)
    if not content:
        raise HTTPException(422, "请上传领料单照片。")
    if len(content) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "领料单照片不能超过 12 MB。")
    db.rollback()
    try:
        result = file_jobs.run_file_job("issue_photo", content, extension, allow_server_vision)
    except HTTPException as error:
        if error.status_code == 504:
            raise HTTPException(504, "识别照片用时太长，可手动输入合同或货号。") from error
        if error.status_code == 429:
            raise HTTPException(429, "识别服务正忙，可稍后重试，也可手动输入合同或货号。") from error
        raise
    user = get_current_user(request=request, db=db)
    _ensure_permission(db, user, "carton_procurement:read", factory_id)
    _ensure_permission(db, user, "carton_procurement:inventory_write", factory_id)
    return result


@router.get("/inventory/report", response_model=CartonInventoryReportOut)
def get_inventory_report(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    date_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    date_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    search: str = Query(default="", max_length=255),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return inventory_report(db, factory_id, customer_code=customer_code.strip(),
                            date_from=date_from.strip(), date_to=date_to.strip(), search=search.strip())


@router.get("/inventory/order-timeline", response_model=CartonOrderTimelineOut)
def get_order_timeline(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    date_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    date_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    search: str = Query(default="", max_length=255),
    order_id: str = Query(default="", max_length=96),
    inventory_key: str = Query(default="", max_length=2048),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return order_timeline(db, factory_id, customer_code=customer_code.strip(), date_from=date_from,
                          date_to=date_to, search=search.strip(), order_id=order_id.strip(),
                          inventory_key=inventory_key.strip(), user=current_user)


@router.get("/inventory/summary", response_model=list[CartonInventoryFlowSummaryOut])
def get_inventory_summary(
    factory_id: str,
    customer_code: str = Query(default="", max_length=64),
    date_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    date_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return list_inventory_flow_summary(
        db,
        factory_id,
        customer_code=customer_code.strip(),
        date_from=date_from.strip(),
        date_to=date_to.strip(),
    )


@router.post("/inventory/movements", response_model=CartonInventoryMovementOut, status_code=201)
def post_inventory_movement(
    payload: CartonInventoryMovementCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return create_inventory_movement(db, payload, current_user)


@router.post("/inventory/relocations", response_model=CartonInventoryBalanceOut)
def post_inventory_relocation(
    payload: CartonInventoryRelocateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return relocate_inventory(db, payload, current_user)


@router.post(
    "/inventory/movements/bulk",
    response_model=list[CartonInventoryMovementOut],
    status_code=201,
)
def post_inventory_movements_bulk(
    payload: CartonInventoryBulkCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return create_inventory_movements_bulk(db, payload, current_user)


@router.post("/inventory/movements/{movement_id}/workshop-return", response_model=CartonInventoryMovementOut, status_code=201)
def post_workshop_return(
    movement_id: str,
    payload: CartonWorkshopReturnRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_workshop_returns import return_to_stock

    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return return_to_stock(db, movement_id, payload, current_user)


@router.post(
    "/inventory/movements/{movement_id}/reverse",
    response_model=CartonInventoryMovementOut,
    status_code=201,
)
def post_inventory_reversal(
    movement_id: str,
    payload: CartonInventoryReversalRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return reverse_inventory_movement(db, movement_id, payload, current_user)


@router.post("/inventory/movements/{movement_id}/price-confirmation", status_code=204)
def post_inventory_price_confirmation(
    movement_id: str,
    payload: CartonInventoryPriceConfirmRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:closing_manage", payload.factory_id)
    confirm_inventory_price(db, movement_id, payload, current_user)


@router.get("/inventory/locations")
def get_carton_locations(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return position_service.locations(db, factory_id)


@router.post("/inventory/locations", status_code=201)
def post_carton_location(payload: LocationCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    from app.services.carton_master import require_manage
    from app.services.carton_procurement import _lock_receipt_factory, _audit
    _lock_receipt_factory(db, payload.factory_id)
    require_manage(db, current_user, payload.factory_id, payload.warehouse)
    row = position_service.create_location(db, payload.factory_id, payload.warehouse, payload.bin_code)
    _audit(db, current_user, payload.factory_id, "INVENTORY_LOCATION_CREATED", "carton_location", row.id, {**position_service.location_out(row), "reason": payload.reason})
    db.commit()
    return position_service.location_out(row)


@router.get("/inventory/positions", response_model=list[CartonInventoryBalanceOut])
def get_carton_positions(factory_id: str, customer_code: str = "", db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.carton_inventory_money import annotate_balances
    _lock_receipt_factory(db, factory_id)
    rows = annotate_balances(db, factory_id, position_service.position_balances(db, factory_id))
    return [row for row in rows if not customer_code.strip() or row.customer_code == customer_code.strip()]


@router.post("/inventory/transfers")
def post_carton_transfer(payload: PositionTransfer, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return position_service.transfer(db, payload, current_user)
