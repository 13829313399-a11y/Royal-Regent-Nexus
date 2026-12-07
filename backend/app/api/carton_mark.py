from urllib.parse import quote as url_quote

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.schemas.carton_mark import (
    CartonMarkAutoCheckResponse,
    CartonMarkBatchCheckResponse,
    CartonMarkCustomerCreateRequest,
    CartonMarkCustomerOptionOut,
    CartonMarkCustomerOut,
    CartonMarkCustomerUpdateRequest,
    CartonMarkDocumentCheckResponse,
    CartonMarkTemplateManualReleaseRequest,
    CartonMarkTemplateOut,
    CartonMarkManualReviewRequest,
    CartonMarkAssetOut,
    CartonMarkAssociations,
    CartonMarkAssetBindingRequest,
    CartonMarkAssetOrderOut,
    CartonMarkPhotoGroupRequest,
    CartonMarkPhotoGroupMembers,
    CartonMarkAssetUploadResult,
    CartonMarkAssetClassification,
    CartonMarkAssetUploadOptions,
    CartonMarkCustomerRecognitionRequest,
    CartonMarkCustomerRecognitionOut,
    CartonMarkCustomerInitializationCandidate,
    CartonMarkCustomerInitializationRequest,
    CartonMarkCustomerInitializationOut,
)
from app.services.auth import AuthContext, ensure_permission, get_current_user
from app.services.carton_mark import (
    CartonMarkDocumentConfigurationError,
    CartonMarkDocumentError,
    MAX_DOCUMENT_FILE_BYTES,
    build_carton_mark_auto_check,
    build_carton_mark_batch_auto_check,
    build_carton_mark_document_check,
)
from app.services.carton_mark_library import (
    CARTON_MARK_READ_DEPARTMENTS,
    CARTON_MARK_WRITE_DEPARTMENTS,
    archive_carton_mark_template,
    create_carton_mark_template,
    ensure_carton_mark_scope,
    get_authorized_carton_mark_document,
    get_carton_mark_document_recheck_source,
    get_carton_mark_template,
    list_carton_mark_customer_options,
    list_carton_mark_templates,
    manually_release_carton_mark_template,
    update_carton_mark_document_check_result,
)
from app.services.carton_mark_customers import (
    create_carton_mark_customer,
    delete_carton_mark_customer,
    list_carton_mark_customers,
    update_carton_mark_customer,
)
from app.services import carton_mark_assets as assets
from app.services import carton_mark_asset_workflow as asset_workflow
from app.services import carton_mark_customer_matching as customer_matching
from app.services import carton_mark_manual_review as manual_review

router = APIRouter()
from app.schemas.carton_mark import CartonMarkAssetSharing, CartonMarkBindingConfirmation
from app.services import carton_mark_sharing as sharing
from app.schemas.carton_mark import CartonScheduleMarksOut

# v1a backend only. v1b will reuse one upload window for these endpoints.
from app.schemas import carton_asset_quick as quick_schema
from app.services import carton_asset_quick as quick_assets, carton_asset_access as asset_access


@router.post('/api/carton-mark/assets/quick')
async def quick_upload(request: Request, factory_id: str, metadata: str = Form(...), file: UploadFile | None = File(None),
    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    try: body=quick_schema.Upload.model_validate_json(metadata)
    except ValidationError as exc: raise HTTPException(422,'快速资料参数不正确') from exc
    asset_access.writes()
    department,_=asset_access.owner(db,user,factory_id,body.owner_department,supplier=body.owner_department=='supplier')
    db.rollback()
    content=await file.read(20*1024*1024+1) if file else None
    try:
        known_contracts = ()
        if file and content and not body.text and len(content) <= 20 * 1024 * 1024:
            known_contracts = await run_in_threadpool(quick_assets.upload_contracts, db, user, factory_id, department, body.target_scope)
        prepared=await run_in_threadpool(quick_assets.prepare,body,file.filename if file else None,content,known_contracts)
    except CartonMarkDocumentConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CartonMarkDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await run_in_threadpool(_save_quick_upload, db, user, factory_id, body, prepared, request)


def _save_quick_upload(db, user, factory, body, prepared, request):
    try:
        return quick_assets.save(db, user, factory, body, prepared, lambda: get_current_user(request, db))
    except OperationalError as exc:
        _upload_database_error(db, exc)


def _upload_database_error(db, exc):
    db.rollback()
    if any(word in str(exc.orig).lower() for word in ("locked", "busy")):
        raise HTTPException(429, "其他操作正在保存，请稍后重试本件") from exc
    raise exc


@router.get('/api/carton-mark/assets/quick/uploads/{request_id}')
def quick_upload_result(request_id: str, factory_id: str,
                        db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_mark_associations import upload_receipt

    result = upload_receipt(db, user, factory_id, 'QUICK_UPLOAD', request_id)
    if not result:
        raise HTTPException(404, "暂未查到本件保存结果")
    asset = assets.active_asset(db, factory_id, result["asset_id"])
    supplier = quick_assets.supplier_for(db, user, factory_id, asset.owner_department)
    return quick_assets.output(db, user, asset, supplier=supplier)


@router.get('/api/carton-mark/assets/quick/candidates')
def quick_candidates(factory_id: str, contract_number: str = Query('',max_length=128), owner_department: str | None = None,
    target_scope: quick_schema.TargetScope = 'ALL', asset_id: str = Query('',max_length=96),
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    from app.services import carton_asset_targets
    department,_=asset_access.owner(db,user,factory_id,owner_department,supplier=owner_department=='supplier')
    supplier=quick_assets.supplier_for(db,user,factory_id,department)
    retained=None
    if asset_id:
        from app.models.carton_mark import CartonMarkAsset
        retained=db.get(CartonMarkAsset,asset_id)
        if not retained:raise HTTPException(404,'资料不存在')
        asset_access.ensure(db,user,retained,write=True,supplier=supplier,view_factory=factory_id,collaborate=True,collaboration_action='associate')
    if target_scope == 'WAREHOUSE':
        asset_access.require_warehouse_targets(user, factory_id, department=department, supplier=supplier, asset=retained)
    rows=carton_asset_targets.candidates(db,user,factory_id,contract_number,supplier=supplier,scope=target_scope,retain=retained)
    if supplier:rows=[{k:v for k,v in row.items() if k not in {'customer_code','identity','revision','supplier_id'}} for row in rows]
    return dict(items=rows,total=len(rows))


def _source_read_scope(db, user, factory):
    if any(asset_access.allowed(user, factory, department) for department in asset_access.DEPARTMENTS):
        return asset_access.internal_scope(user, factory)
    return _asset_scope(db, user, factory)


def _document_context(context: str | None = Query(None, max_length=2048)):
    if context is None:
        return None
    from pydantic import ValidationError
    try:
        return quick_schema.DocumentContext.model_validate_json(context)
    except ValidationError as exc:
        raise HTTPException(422, '箱唛资料来源无效') from exc


@router.get('/api/carton-mark/assets/quick')
def quick_list(factory_id: str,owner_department: str | None = None,history: bool = False, source_picker: bool = False, context=Depends(_document_context),
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    if context is not None:
        from app.services.carton_asset_context import listing
        if owner_department != 'supplier':
            _source_read_scope(db, user, factory_id)
        return listing(db, user, factory_id, context, quick_assets.supplier_for(db, user, factory_id, owner_department))
    if source_picker:
        from app.services.carton_asset_context import picker
        if owner_department != 'supplier':
            _source_read_scope(db, user, factory_id)
        return picker(db, user, factory_id, quick_assets.supplier_for(db, user, factory_id, owner_department))
    return quick_assets.listing(db,user,factory_id,owner_department,history=history)


def _quick_source(db,user,factory,identifier,supplier_view):
    from app.models.carton_mark import CartonMarkAsset
    asset=db.get(CartonMarkAsset,identifier)
    if not asset:raise HTTPException(404,'资料不存在')
    supplier=quick_assets.supplier_for(db,user,factory,'supplier') if supplier_view else None
    if supplier_view and asset.factory_id!=factory:raise HTTPException(404,'资料不属于当前厂区')
    if not supplier_view and asset.factory_id == factory:
        supplier = asset_access.external_actor(db, user, asset)
    asset_access.ensure(db,user,asset,supplier=supplier,view_factory=factory)
    if not supplier and not asset_access.managed(asset):
        _source_read_scope(db, user, factory)
    from app.services.carton_asset_context import legacy_origin_access
    legacy_origin_access(db, user, asset, supplier)
    return asset,supplier


@router.get('/api/carton-mark/assets/quick/{identifier}')
def quick_detail(identifier: str,factory_id: str,supplier_view: bool = False, context=Depends(_document_context),
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    if context is not None:
        from app.services.carton_asset_context import listing
        supplier = quick_assets.supplier_for(db, user, factory_id, 'supplier') if supplier_view else None
        if not supplier:
            _source_read_scope(db, user, factory_id)
        asset = listing(db, user, factory_id, context, supplier, identifier=identifier)
        return dict(quick_assets.output(db, user, asset, supplier=supplier, view_factory=factory_id), targets=[])
    asset,supplier=_quick_source(db,user,factory_id,identifier,supplier_view)
    return quick_assets.output(db,user,asset,supplier=supplier,view_factory=factory_id)


@router.get('/api/carton-mark/assets/quick/{identifier}/document')
def quick_document(identifier: str,factory_id: str,supplier_view: bool = False,preview: bool = False, context=Depends(_document_context),
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    if context is not None:
        from app.services.carton_asset_context import listing
        supplier = quick_assets.supplier_for(db, user, factory_id, 'supplier') if supplier_view else None
        if not supplier:
            _source_read_scope(db, user, factory_id)
        asset = listing(db, user, factory_id, context, supplier, identifier=identifier)
    else:
        asset,_=_quick_source(db,user,factory_id,identifier,supplier_view)
    disposition='inline' if preview and asset.kind in {'text','pdf','image'} else 'attachment'
    return Response(asset.content,media_type=asset.content_type,headers={
        'Content-Disposition':disposition+"; filename*=UTF-8''"+url_quote(asset.file_name,safe=''),
        'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store','X-Content-SHA256':asset.sha256,
        'Content-Security-Policy':"sandbox; default-src 'none'"})


@router.get('/api/carton-mark/assets/quick/{identifier}/attachment')
def scoped_attachment(identifier: str, factory_id: str, supplier_view: bool = False, preview: bool = False,
                      context=Depends(_document_context), db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services import carton_asset_context as documents, carton_special_requests, carton_supplier_portal
    if context is None or context.source == 'SCHEDULE':
        raise HTTPException(422, '请指定历史附件所属订单')
    vendor = quick_assets.supplier_for(db, user, factory_id, 'supplier') if supplier_view else None
    origin = documents.source(db, user, factory_id, context, vendor)
    if not any(row['id'] == identifier for row in origin['attachments']):
        raise HTTPException(404, '未找到本单附件')
    if context.source == 'ARCHIVE':
        file = carton_special_requests.download(db, user, factory_id, context.id, identifier, external=supplier_view)
    else:
        file = carton_supplier_portal.attachment_download(db, user, factory_id, identifier, internal=not supplier_view)
    disposition = 'inline' if preview and file.media_type in {'image/png', 'image/jpeg', 'application/pdf'} else 'attachment'
    return Response(file.content, media_type=file.media_type, headers={
        'Content-Disposition': disposition + "; filename*=UTF-8''" + url_quote(file.filename, safe=''),
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "sandbox; default-src 'none'", 'X-Content-SHA256': file.sha256})


@router.post('/api/carton-mark/assets/quick/{identifier}/associations')
def quick_associate(request: Request,identifier: str,body: quick_schema.Associate,factory_id: str,
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    return quick_assets.associate(db,user,factory_id,identifier,body,lambda:get_current_user(request,db))


@router.post('/api/carton-mark/assets/quick/{identifier}/classification')
def quick_classify(request: Request,identifier: str,body: quick_schema.Classify,factory_id: str,
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    return quick_assets.classify(db,user,factory_id,identifier,body,lambda:get_current_user(request,db))


@router.post('/api/carton-mark/assets/quick/{identifier}/sharing')
def quick_sharing(request: Request,identifier: str,body: quick_schema.Sharing,factory_id: str,
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    return quick_assets.share(db,user,factory_id,identifier,body,lambda:get_current_user(request,db))


@router.post('/api/carton-mark/assets/quick/{identifier}/audience')
def quick_audience(request: Request,identifier: str,body: quick_schema.Audience,factory_id: str,
    db: Session = Depends(get_db),user: AuthContext = Depends(get_current_user)):
    return quick_assets.audience(db,user,factory_id,identifier,body,lambda:get_current_user(request,db))


def _asset_scope(db, user, factory, write=False):
    from app.services import carton_asset_access as ownership
    if ownership.enabled():return ownership.internal_scope(user,factory,'manage' if write else 'read')
    return ensure_carton_mark_scope(db, user,
        "carton_mark:template_upload" if write else "carton_mark:read", factory,
        CARTON_MARK_WRITE_DEPARTMENTS if write else CARTON_MARK_READ_DEPARTMENTS)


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


async def _template_source(db, user, factory, upload, asset_id, kind):
    if upload is not None and asset_id:
        raise HTTPException(422, "原文件与仓库资料只能选择一种来源")
    if asset_id:
        _asset_scope(db, user, factory)
        asset = assets.active_asset(db, factory, asset_id)
        sharing.ensure_asset_access(db, user, asset)
        if asset.kind != kind:
            raise HTTPException(422, "仓库资料的文件类型不符")
        return asset.file_name, asset.content
    if upload is None:
        raise HTTPException(422, "请选择 Excel 与 PDF 原文件或仓库资料")
    return upload.filename or "", await _read_document_upload(upload, "箱唛文件")


async def _read_document_upload(upload: UploadFile, label: str) -> bytes:
    if upload.size is not None and upload.size > MAX_DOCUMENT_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"{label}不能超过 20 MB")
    content = await upload.read(MAX_DOCUMENT_FILE_BYTES + 1)
    if len(content) > MAX_DOCUMENT_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"{label}不能超过 20 MB")
    if not content:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    return content


@router.post(
    "/api/carton-mark/document-content-check",
    response_model=CartonMarkDocumentCheckResponse,
)
async def check_carton_mark_document_content(
    excel_contract: UploadFile = File(...),
    print_pdf: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_permission(db, current_user, "carton_mark:template_upload")
    excel_bytes = await _read_document_upload(excel_contract, "客户 Excel")
    pdf_bytes = await _read_document_upload(print_pdf, "打印 PDF")
    try:
        return await run_in_threadpool(
            build_carton_mark_document_check,
            excel_file_name=excel_contract.filename or "",
            excel_bytes=excel_bytes,
            pdf_file_name=print_pdf.filename or "",
            pdf_bytes=pdf_bytes,
        )
    except CartonMarkDocumentConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CartonMarkDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/api/carton-mark/templates",
    response_model=CartonMarkTemplateOut,
    status_code=201,
)
async def create_persisted_carton_mark_template(
    factory_id: str = Form(...),
    customer_name: str = Form(...),
    po: str = Form(""),
    item: str = Form(...),
    contract_number: str = Form(...),
    excel_contract: UploadFile | None = File(None),
    print_pdf: UploadFile | None = File(None),
    excel_asset_id: str | None = Form(None),
    pdf_asset_id: str | None = Form(None),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:template_upload",
        factory_id,
        CARTON_MARK_WRITE_DEPARTMENTS,
    )
    excel_name, excel_bytes = await _template_source(db, current_user, factory_id, excel_contract, excel_asset_id, "excel")
    pdf_name, pdf_bytes = await _template_source(db, current_user, factory_id, print_pdf, pdf_asset_id, "pdf")
    try:
        check_result = await run_in_threadpool(
            build_carton_mark_document_check,
            excel_file_name=excel_name,
            excel_bytes=excel_bytes,
            pdf_file_name=pdf_name,
            pdf_bytes=pdf_bytes,
        )
    except CartonMarkDocumentConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CartonMarkDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return create_carton_mark_template(
        db,
        current_user,
        factory_id=factory_id,
        customer_name=customer_name,
        po=po,
        item=item,
        contract_number=contract_number,
        excel_file_name=excel_name,
        excel_bytes=excel_bytes,
        pdf_file_name=pdf_name,
        pdf_bytes=pdf_bytes,
        check_result=check_result,
    )


@router.get(
    "/api/carton-mark/customer-options",
    response_model=list[CartonMarkCustomerOptionOut],
)
def get_carton_mark_customer_options(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return list_carton_mark_customer_options(db, factory_id)


@router.get(
    "/api/carton-mark/customers",
    response_model=list[CartonMarkCustomerOut],
)
def get_carton_mark_customers(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return list_carton_mark_customers(db, factory_id=factory_id)


@router.post("/api/carton-mark/customer-recognition", response_model=CartonMarkCustomerRecognitionOut)
def recognize_carton_mark_customer(
    payload: CartonMarkCustomerRecognitionRequest,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.recognize_customer(db, current_user, factory_id, payload)


@router.get("/api/carton-mark/customers/initialization-candidates", response_model=list[CartonMarkCustomerInitializationCandidate])
def get_carton_mark_customer_initialization_candidates(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.initialization_candidates(db, current_user, factory_id)


@router.post("/api/carton-mark/customers/initialize", response_model=CartonMarkCustomerInitializationOut)
def initialize_carton_mark_customers(
    payload: CartonMarkCustomerInitializationRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.initialize_customers(db, current_user, factory_id, payload, request)


@router.post(
    "/api/carton-mark/customers",
    response_model=CartonMarkCustomerOut,
    status_code=status.HTTP_201_CREATED,
)
def post_carton_mark_customer(
    payload: CartonMarkCustomerCreateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        payload=payload,
        request=request,
    )


@router.put(
    "/api/carton-mark/customers/{customer_id}",
    response_model=CartonMarkCustomerOut,
)
def put_carton_mark_customer(
    customer_id: str,
    payload: CartonMarkCustomerUpdateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        customer_id=customer_id,
        payload=payload,
        request=request,
    )


@router.delete(
    "/api/carton-mark/customers/{customer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_carton_mark_customer(
    customer_id: str,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    revision: int = Query(ge=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        customer_id=customer_id,
        revision=revision,
        request=request,
    )
    return None


@router.post("/api/carton-mark/manual-reviews", response_model=CartonMarkTemplateOut, status_code=201)
async def submit_manual_review(payload: CartonMarkManualReviewRequest, request: Request,
                               db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return await manual_review.create_review(request, db, user, payload)


@router.get("/api/carton-mark/templates/{template_id}/sources/{asset_id}")
def review_original(template_id: str, asset_id: str, factory_id: str,
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    manual_review.scope(user, factory_id, "carton_mark:read")
    record = get_carton_mark_template(db, factory_id, template_id)
    document = manual_review.original_source(db, factory_id, record.check_result.source_assets, asset_id)
    return Response(document.content, media_type=document.content_type, headers={
        "Content-Disposition": "inline; filename*=UTF-8''" + url_quote(document.file_name, safe=""),
        "X-Content-SHA256": document.sha256, "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})


@router.get("/api/carton-mark/templates", response_model=list[CartonMarkTemplateOut])
def get_persisted_carton_mark_templates(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return list_carton_mark_templates(db, factory_id)


@router.get(
    "/api/carton-mark/templates/{template_id}",
    response_model=CartonMarkTemplateOut,
)
def get_persisted_carton_mark_template(
    template_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return get_carton_mark_template(db, factory_id, template_id)


@router.post(
    "/api/carton-mark/templates/{template_id}/recheck",
    response_model=CartonMarkTemplateOut,
)
async def recheck_persisted_carton_mark_template(
    template_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:template_upload",
        factory_id,
        CARTON_MARK_WRITE_DEPARTMENTS,
    )
    source = get_carton_mark_document_recheck_source(db, factory_id, template_id)
    try:
        check_result = await run_in_threadpool(
            build_carton_mark_document_check,
            excel_file_name=source.excel_file_name,
            excel_bytes=source.excel_bytes,
            pdf_file_name=source.pdf_file_name,
            pdf_bytes=source.pdf_bytes,
        )
    except CartonMarkDocumentConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CartonMarkDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return update_carton_mark_document_check_result(
        db,
        current_user,
        factory_id=factory_id,
        template_id=template_id,
        check_result=check_result,
    )


@router.post(
    "/api/carton-mark/templates/{template_id}/manual-release",
    response_model=CartonMarkTemplateOut,
)
def manually_release_persisted_carton_mark_template(
    template_id: str,
    payload: CartonMarkTemplateManualReleaseRequest,
    request: Request,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, factory_id)
    current_user = get_current_user(request, db)
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:template_release",
        factory_id,
        CARTON_MARK_WRITE_DEPARTMENTS,
    )
    return manually_release_carton_mark_template(
        db,
        current_user,
        factory_id=factory_id,
        template_id=template_id,
        reason=payload.reason,
        confirmed_checks=payload.confirmed_checks,
    )


@router.get("/api/carton-mark/templates/{template_id}/documents/{kind}")
def download_persisted_carton_mark_document(
    template_id: str,
    kind: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    document = get_authorized_carton_mark_document(
        db,
        current_user,
        factory_id=factory_id,
        template_id=template_id,
        kind=kind,
    )
    encoded_name = url_quote(document.file_name)
    return Response(
        content=document.content,
        media_type=document.content_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="carton-mark-document"; '
                f"filename*=UTF-8''{encoded_name}"
            ),
            "Content-Length": str(document.size_bytes),
            "ETag": f'"{document.sha256}"',
            "X-Content-SHA256": document.sha256,
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/api/carton-mark/templates/{template_id}", status_code=204)
def delete_persisted_carton_mark_template(
    template_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:template_upload",
        factory_id,
        CARTON_MARK_WRITE_DEPARTMENTS,
    )
    archive_carton_mark_template(
        db,
        current_user,
        factory_id=factory_id,
        template_id=template_id,
    )
    return Response(status_code=204)


@router.post("/api/carton-mark/auto-check", response_model=CartonMarkAutoCheckResponse)
async def auto_check_carton_mark(
    customer_name: str = Form(""),
    po: str = Form(""),
    item: str = Form(""),
    pdf_template: UploadFile = File(...),
    front_photo: UploadFile = File(...),
    side_photo: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_permission(db, current_user, "carton_mark:photo_upload")

    pdf_bytes = await pdf_template.read()
    front_image_bytes = await front_photo.read()
    side_image_bytes = await side_photo.read()

    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="PDF 模板不能为空。")
    if not front_image_bytes:
        raise HTTPException(status_code=400, detail="正唛图片不能为空。")
    if not side_image_bytes:
        raise HTTPException(status_code=400, detail="侧唛图片不能为空。")

    return build_carton_mark_auto_check(
        pdf_bytes=pdf_bytes,
        front_image_bytes=front_image_bytes,
        side_image_bytes=side_image_bytes,
        customer_name=customer_name,
        po=po,
        item=item,
    )


@router.post("/api/carton-mark/batch-auto-check", response_model=CartonMarkBatchCheckResponse)
async def batch_auto_check_carton_mark(
    customer_name: str = Form(""),
    po: str = Form(""),
    item: str = Form(""),
    pdf_template: UploadFile = File(...),
    front_photos: list[UploadFile] = File(default=[]),
    side_photos: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_permission(db, current_user, "carton_mark:photo_upload")

    pdf_bytes = await pdf_template.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="PDF 模板不能为空。")
    if not front_photos and not side_photos:
        raise HTTPException(status_code=400, detail="请至少上传一张正唛或侧唛图片。")

    async def read_images(files: list[UploadFile], side_label: str) -> list[tuple[str, bytes]]:
        images: list[tuple[str, bytes]] = []
        for index, photo in enumerate(files):
            image_bytes = await photo.read()
            if not image_bytes:
                raise HTTPException(status_code=400, detail=f"{side_label}第 {index + 1} 张图片为空。")
            images.append((photo.filename or f"{side_label}-{index + 1}", image_bytes))
        return images

    front_images = await read_images(front_photos, "正唛")
    side_images = await read_images(side_photos, "侧唛")
    return build_carton_mark_batch_auto_check(
        pdf_bytes=pdf_bytes,
        front_images=front_images,
        side_images=side_images,
        customer_name=customer_name,
        po=po,
        item=item,
    )


# Shared order-material workflow, with its own Sales/Warehouse/Supplier scope.
from app.api.carton_materials import router as materials_router
router.include_router(materials_router)
