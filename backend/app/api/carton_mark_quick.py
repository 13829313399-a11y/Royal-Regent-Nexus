"""Quick-original upload, reads and explicit association operations."""

from urllib.parse import quote as url_quote
from pydantic import ValidationError
from fastapi import Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from app.db import get_db
from app.services.auth import AuthContext, get_current_user
from app.services.carton_mark import CartonMarkDocumentConfigurationError, CartonMarkDocumentError
from app.services import carton_mark_assets as assets
from app.schemas import carton_asset_quick as quick_schema
from app.services import carton_asset_access as asset_access, carton_asset_quick as quick_assets
from app.api.carton_mark_common import _asset_scope, _upload_database_error
from fastapi import APIRouter

router = APIRouter()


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
    target_scope: quick_schema.AssociationTargetScope = 'ALL', asset_id: str = Query('',max_length=96),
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
    if target_scope == 'OPENING_PURCHASES':
        from app.services import carton_mark_cutover

        rows = carton_mark_cutover.available(db, user, factory_id, retained, supplier=supplier, department=department)
        return dict(items=rows, total=len(rows))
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
