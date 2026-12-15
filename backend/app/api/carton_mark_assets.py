"""Carton-mark asset library and order bindings."""

from urllib.parse import quote as url_quote
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from fastapi import Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from app.db import get_db
from app.schemas.carton_mark import (
    CartonMarkAssetBindingRequest,
    CartonMarkAssetClassification,
    CartonMarkAssetOrderOut,
    CartonMarkAssetOut,
    CartonMarkAssetUploadOptions,
    CartonMarkAssetUploadResult,
    CartonMarkAssociations,
    CartonMarkPhotoGroupMembers,
    CartonMarkPhotoGroupRequest,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_mark import CartonMarkDocumentConfigurationError, CartonMarkDocumentError
from app.services import carton_mark_assets as assets
from app.services import carton_mark_asset_workflow as asset_workflow
from app.schemas.carton_mark import CartonMarkAssetSharing, CartonMarkBindingConfirmation
from app.services import carton_mark_sharing as sharing
from app.schemas.carton_mark import CartonScheduleMarksOut
from app.services import carton_asset_access as asset_access
from app.api.carton_mark_common import _asset_scope, _read_document_upload, _upload_database_error
from fastapi import APIRouter

router = APIRouter()


@router.get("/api/carton-mark/assets", response_model=list[CartonMarkAssetOut])
def get_assets(factory_id: str, order_id: str | None = None, asset_ids: str = Query('',max_length=10000),
               db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id)
    identifiers=set(asset_ids.split(',')) if asset_ids else set()
    if len(identifiers)>100:raise HTTPException(422,'一次最多读取100份关联原件')
    values=assets.list_assets(db,factory,order_id)
    if identifiers:values=[value for value in values if value.id in identifiers]
    return sharing.filter_internal(db,user,values,target_read=bool(order_id or identifiers))


class ScheduleMarkCoordinate(BaseModel):
    source_sheet: str = Field(max_length=255)
    source_row: int = Field(ge=0)


class ScheduleMarkPage(BaseModel):
    coordinates: list[ScheduleMarkCoordinate] = Field(max_length=100)


@router.post('/api/carton-mark/assets/schedule/read', response_model=CartonScheduleMarksOut)
def schedule_asset_page(factory_id: str, batch_id: str, selection: ScheduleMarkPage,
                        db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    coordinates = {(value.source_sheet, value.source_row) for value in selection.coordinates}
    return _schedule_assets(db, user, factory_id, batch_id, coordinates)


@router.get('/api/carton-mark/assets/schedule', response_model=CartonScheduleMarksOut)
def schedule_assets(factory_id: str, batch_id: str,
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return _schedule_assets(db, user, factory_id, batch_id)


def _schedule_assets(db, user, factory_id, batch_id, coordinates=None):
    from app.services.auth import has_permission_in_scope, ensure_permission_in_scope
    from app.services.carton_schedule_marks import workspace
    factory = _asset_scope(db, user, factory_id)
    if not any(has_permission_in_scope(user, 'carton_procurement:read', factory, dep)
               for dep in ('carton', 'pmc-warehouse')):
        ensure_permission_in_scope(db, user, 'carton_procurement:read', factory, 'pmc-warehouse')
    return workspace(db, user, factory, batch_id, coordinates=coordinates)


@router.get('/api/carton-mark/assets/share-recipients')
def share_recipients(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return sharing.recipients(db, _asset_scope(db, user, factory_id, True))


@router.get('/api/carton-mark/assets/binding-targets')
def binding_targets(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return sharing.binding_targets(db, user, _asset_scope(db, user, factory_id, True))


@router.put('/api/carton-mark/assets/{asset_id}/sharing', response_model=CartonMarkAssetOut)
def change_sharing(asset_id: str, factory_id: str, payload: CartonMarkAssetSharing,
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return sharing.change(db, user, _asset_scope(db, user, factory_id, True), asset_id, payload)


@router.post('/api/carton-mark/assets/{asset_id}/bindings/{binding_id}/confirm', response_model=CartonMarkAssetOut)
def confirm_binding(asset_id: str, binding_id: str, factory_id: str, payload: CartonMarkBindingConfirmation,
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return sharing.confirm(db, user, _asset_scope(db, user, factory_id, True), asset_id, binding_id, payload)


@router.put('/api/carton-mark/assets/{asset_id}/associations', response_model=CartonMarkAssetOut)
def associate_asset(asset_id: str, factory_id: str, payload: CartonMarkAssociations,
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_mark_associations import save
    return save(db, user, _asset_scope(db, user, factory_id, True), asset_id, payload)


@router.post("/api/carton-mark/assets/batch", response_model=list[CartonMarkAssetUploadResult])
async def upload_assets(factory_id: str = Form(...), files: list[UploadFile] = File(...),
                        options_json: str = Form(default=''),
                        db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    # Older open pages may still submit a multipart batch. Refuse it before any
    # write so an abandoned response cannot conceal a partially committed batch.
    if len(files) != 1:
        raise HTTPException(409, "请刷新页面后上传，系统会逐件保存并显示每件结果")
    try:
        options = TypeAdapter(list[CartonMarkAssetUploadOptions]).validate_json(options_json) if options_json else [CartonMarkAssetUploadOptions()]
    except ValidationError as exc:
        raise HTTPException(422, "资料分类或版本参数不正确") from exc
    if len(options) != 1:
        raise HTTPException(422, "请为本件文件选择资料分类")
    file = files[0]
    file_name = file.filename or ""
    try:
        content = await _read_document_upload(file, "箱唛文件")
        result = await run_in_threadpool(_store_mark_file, db, user, factory_id, file_name, content, options[0])
        return [result]
    except (HTTPException, CartonMarkDocumentError, CartonMarkDocumentConfigurationError) as exc:
        db.rollback()
        if isinstance(exc, HTTPException) and exc.status_code in {401, 403}:
            raise
        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        return [CartonMarkAssetUploadResult(file_name=file_name, status="failed", message=message)]


def _store_mark_file(db, user, factory_id, file_name, content, options):
    from app.models.carton_procurement import CartonOrder
    from app.services.carton_schedule_marks import known_schedule_contracts

    factory = _asset_scope(db, user, factory_id, True)
    known = set(db.scalars(select(CartonOrder.contract_no).where(CartonOrder.factory_id == factory,
        CartonOrder.deleted_at.is_(None), CartonOrder.status != "CANCELLED", CartonOrder.contract_no != "").distinct()))
    known.update(known_schedule_contracts(db, factory, user))
    db.rollback()
    recognition = assets.recognize_asset(file_name, content, known)
    try:
        asset, status = assets.save_asset(db, user, factory, content, recognition, options)
    except OperationalError as exc:
        _upload_database_error(db, exc)
    return CartonMarkAssetUploadResult(file_name=file_name, status=status, asset=asset)


@router.get("/api/carton-mark/assets/uploads/{request_id}", response_model=CartonMarkAssetUploadResult)
def mark_upload_result(request_id: str, factory_id: str, db: Session = Depends(get_db),
                       user: AuthContext = Depends(get_current_user)):
    from app.services.carton_mark_associations import upload_receipt

    factory = _asset_scope(db, user, factory_id)
    result = upload_receipt(db, user, factory, "UPLOAD", request_id)
    if not result:
        raise HTTPException(404, "暂未查到本件保存结果")
    asset = assets.active_asset(db, factory, result["asset_id"])
    sharing.ensure_asset_access(db, user, asset)
    return CartonMarkAssetUploadResult(file_name=asset.file_name, status="created",
        asset=assets.asset_out(asset, assets.available_orders(db, factory)))


@router.put('/api/carton-mark/assets/{asset_id}/classification', response_model=CartonMarkAssetOut)
def classify_asset(asset_id: str, factory_id: str, payload: CartonMarkAssetClassification,
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = asset_access.internal_scope(user,factory_id,'confirm') if asset_access.enabled() and payload.status=='READY' else _asset_scope(db,user,factory_id,True)
    return asset_workflow.classify(db, user, factory, asset_id, payload)


@router.get('/api/carton-mark/assets/{asset_id}/classification-history')
def asset_classification_history(asset_id: str, factory_id: str,
                                 db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id)
    sharing.ensure_asset_access(db, user, assets.active_asset(db, factory, asset_id))
    return asset_workflow.history(db, factory, asset_id)


@router.get("/api/carton-mark/assets/binding-orders", response_model=list[CartonMarkAssetOrderOut])
def asset_binding_orders(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id)
    _asset_scope(db, user, factory_id, True)
    return assets.binding_orders(db, factory, user)


@router.post("/api/carton-mark/assets/photo-groups", response_model=list[CartonMarkAssetOut])
def create_photo_group(payload: CartonMarkPhotoGroupRequest, factory_id: str,
                       db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id, True)
    _asset_scope(db, user, factory_id)
    return assets.change_photo_group(db, user, factory, payload)


@router.put("/api/carton-mark/assets/photo-groups/{group_id}/binding", response_model=list[CartonMarkAssetOut])
def bind_photo_group(group_id: str, payload: CartonMarkPhotoGroupRequest, factory_id: str,
                     db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id, True)
    _asset_scope(db, user, factory_id)
    return assets.change_photo_group(db, user, factory, payload, group_id=group_id)


@router.post("/api/carton-mark/assets/photo-groups/{group_id}/ungroup", response_model=list[CartonMarkAssetOut])
def ungroup_photos(group_id: str, payload: CartonMarkPhotoGroupMembers, factory_id: str,
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id, True)
    _asset_scope(db, user, factory_id)
    return assets.change_photo_group(db, user, factory, payload, group_id=group_id, ungroup=True)


@router.put("/api/carton-mark/assets/{asset_id}/binding", response_model=CartonMarkAssetOut)
def bind_asset(asset_id: str, payload: CartonMarkAssetBindingRequest, factory_id: str,
               db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id, True)
    return assets.change_binding(db, user, factory, asset_id, payload)


@router.get("/api/carton-mark/assets/{asset_id}/document")
def download_asset(asset_id: str, factory_id: str, preview: bool = False,
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id)
    asset = assets.active_asset(db, factory, asset_id)
    sharing.ensure_asset_access(db, user, asset)
    from app.services.carton_asset_context import legacy_origin_access
    legacy_origin_access(db, user, asset)
    disposition = "inline" if preview and asset.kind in {"pdf", "image", "text"} else "attachment"
    return Response(content=asset.content, media_type=asset.content_type, headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{url_quote(asset.file_name, safe='')}",
        "X-Content-SHA256": asset.sha256, "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})


@router.delete("/api/carton-mark/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: str, factory_id: str, revision: int = Query(..., ge=1),
                 db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    factory = _asset_scope(db, user, factory_id, True)
    assets.archive_asset(db, user, factory, asset_id, revision)
