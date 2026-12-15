"""Document verification, review and template release endpoints."""

from urllib.parse import quote as url_quote
from fastapi import Depends, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from app.db import get_db
from app.schemas.carton_mark import (
    CartonMarkDocumentCheckResponse,
    CartonMarkManualReviewRequest,
    CartonMarkTemplateManualReleaseRequest,
    CartonMarkTemplateOut,
)
from app.services.auth import AuthContext, ensure_permission, get_current_user
from app.services.carton_mark import (
    CartonMarkDocumentConfigurationError,
    CartonMarkDocumentError,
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
    list_carton_mark_templates,
    manually_release_carton_mark_template,
    update_carton_mark_document_check_result,
)
from app.services import carton_mark_assets as assets
from app.services import carton_mark_manual_review as manual_review
from app.services import carton_mark_sharing as sharing
from app.api.carton_mark_common import _asset_scope, _read_document_upload
from fastapi import APIRouter

router = APIRouter()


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
