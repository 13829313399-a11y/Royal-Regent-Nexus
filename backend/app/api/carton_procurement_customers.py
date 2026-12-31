"""Carton customer responsibilities, master data and cutover guides."""
from io import BytesIO
from typing import Literal
from urllib.parse import quote as url_quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _can_carton_reader_action, _ensure_carton_reader_action, _ensure_permission
from app.db import get_db
from app.schemas.carton_customer_assignment import CartonCustomerAssignmentSave, CartonCustomerClaim
from app.schemas.carton_master import (
    LocationUpdate,
    MasterImportResult,
    MasterSave,
    WarehouseCreate,
    WarehouseDelete,
    WarehouseRename,
)
from app.schemas.carton_procurement import (
    CartonCustomerCreate,
    CartonCustomerListOut,
    CartonCustomerOut,
    CartonCustomerUpdate,
)
from app.services import (
    carton_file_jobs as file_jobs,
    carton_master as master_service,
    carton_master_import as master_import_service,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import create_customer, delete_customer, list_customers, update_customer


router = APIRouter()


@router.get("/customer-responsibilities")
def get_customer_responsibilities(factory_id: str, summary: bool = False, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services import carton_customer_assignment as responsibilities
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return responsibilities.workspace(db, current_user, factory_id, summary=summary)


@router.put("/customers/{customer_id}/responsibilities")
def put_customer_responsibilities(customer_id: str, payload: CartonCustomerAssignmentSave,
                                  db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services import carton_customer_assignment as responsibilities
    _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return responsibilities.save(db, current_user, customer_id, payload)


@router.post("/customers/{customer_id}/claim")
def claim_customer(customer_id: str, payload: CartonCustomerClaim,
                   db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services import carton_customer_assignment as responsibilities
    _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return responsibilities.claim(db, current_user, customer_id, payload)


@router.post("/customers/{customer_id}/release")
def release_customer(customer_id: str, payload: CartonCustomerClaim,
                     db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services import carton_customer_assignment as responsibilities
    _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return responsibilities.release(db, current_user, customer_id, payload)


@router.post("/customers/business-sync")
def sync_business_customers(factory_id: str, request: Request, db: Session = Depends(get_db),
                            current_user: AuthContext = Depends(get_current_user)):
    # Narrow derived-data operation: only server-owned names for this factory.
    # Free-form creation/edit/delete still requires customer_manage.
    from app.services.carton_special_requests import locked_actor
    from app.services.carton_business_customers import synchronization_needed, synchronize
    factory_id = _ensure_carton_reader_action(db, current_user, factory_id)
    if not synchronization_needed(db, factory_id):
        return {"factory_id": factory_id, "added": 0}
    locked_actor(db, current_user, factory_id)
    actor = get_current_user(request, db)
    _ensure_carton_reader_action(db, actor, factory_id)
    try:
        added = synchronize(db, factory_id, actor)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return {"factory_id": factory_id, "added": added}


@router.get("/customers", response_model=CartonCustomerListOut)
def get_customers(
    factory_id: str,
    include_inactive: bool = False,
    search: str = Query(default="", max_length=128),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    items = list_customers(
        db,
        factory_id,
        include_inactive=include_inactive,
        search=search.strip(),
    )
    return CartonCustomerListOut(factory_id=factory_id, total=len(items), items=items)


@router.post("/customers", response_model=CartonCustomerOut, status_code=201)
def post_customer(
    payload: CartonCustomerCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:customer_manage", payload.factory_id)
    return create_customer(db, payload, current_user)


@router.patch("/customers/{customer_id}", response_model=CartonCustomerOut)
def patch_customer(
    customer_id: str,
    payload: CartonCustomerUpdate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:customer_manage", payload.factory_id)
    return update_customer(db, customer_id, payload, current_user)


@router.delete("/customers/{customer_id}", status_code=204)
def remove_customer(
    customer_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:customer_manage", factory_id)
    delete_customer(db, factory_id, customer_id, current_user)


@router.get("/master-data/cutover/field-workbook")
def get_master_cutover_fields(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_cutover_master import field_workbook
    from app.services.carton_procurement import configured_dongkang_supplier
    factory = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    master_service.require_manage(db, current_user, factory)
    content = field_workbook(factory, configured_dongkang_supplier(db, factory))
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=carton-cutover-fields.xlsx",
                             "Cache-Control": "no-store"})


@router.get("/master-data/import/{kind}/template")
def get_master_import_template(kind: Literal["paper-options", "configurations", "locations"], factory_id: str,
                               db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    master_service.require_manage(db, current_user, factory_id)
    filename = {"paper-options": "纸品选项导入模板.xlsx", "configurations": "货号与包装导入模板.xlsx", "locations": "仓库仓位导入模板.xlsx"}[kind]
    return StreamingResponse(BytesIO(master_import_service.template(kind)),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename=master-template.xlsx; filename*=UTF-8''{url_quote(filename)}"})


@router.post("/master-data/import/{kind}/{action}", response_model=MasterImportResult)
def post_master_import(kind: Literal["paper-options", "configurations", "locations"], action: Literal["preview", "apply"],
                             factory_id: str = Form(...), file: UploadFile = File(...), preview_token: str = Form(""),
                             db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    master_service.require_manage(db, current_user, factory_id)
    content = file.file.read(master_import_service.MAX_BYTES + 1)
    if action == "apply" and not preview_token:
        raise HTTPException(422, "请先预览并确认导入")
    db.rollback()
    parsed = file_jobs.run_file_job("master_parse", content, file.filename or "", kind)
    from app.services.auth import build_auth_context, get_authenticated_user
    current_user = build_auth_context(db, get_authenticated_user(db, current_user))
    _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    return master_import_service.run(db, current_user, factory_id, kind, content, file.filename or "",
                                     expected=preview_token if action == "apply" else None, parsed=parsed)


@router.get("/master-data")
def get_master_data(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user), rules_only: bool = False):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    if rules_only:
        return {"records": master_service.schedule_rule_records(db, factory_id), "can_manage": False,
                "warehouses": [], "locations": [], "users": []}
    return master_service.workspace(db, factory_id, current_user, sync=_can_carton_reader_action(current_user, factory_id))


@router.post("/master-data", status_code=201)
def post_master_data(payload: MasterSave, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.save_record(db, current_user, payload)


@router.patch("/master-data/{record_id}")
def patch_master_data(record_id: str, payload: MasterSave, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.save_record(db, current_user, payload, record_id)


@router.patch("/inventory/locations/{location_id}")
def patch_master_location(location_id: str, payload: LocationUpdate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.update_location(db, current_user, location_id, payload)


@router.post("/inventory/warehouses", status_code=201)
def post_carton_warehouse(payload: WarehouseCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.save_warehouse(db, current_user, payload)


@router.patch("/inventory/warehouses")
def rename_carton_warehouse(payload: WarehouseRename, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.save_warehouse(db, current_user, payload, rename=True)


@router.post("/inventory/warehouses/delete")
def delete_carton_warehouse(payload: WarehouseDelete, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    payload.factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    return master_service.delete_warehouse(db, current_user, payload)
