import json
from urllib.parse import quote as url_quote
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.schemas.internal_quote import (
    InternalQuoteEngineeringExportRequest,
    InternalQuoteArchiveRequest,
    InternalQuoteArtifactConsumeRequest,
    InternalQuoteArtifactHandoffOut,
    InternalQuoteAttachmentOut,
    InternalQuoteAttachmentContentPreviewOut,
    InternalQuoteBatchCopyRequest,
    InternalQuoteBatchPricingRequest,
    InternalQuoteBatchProductOut,
    InternalQuoteSeriesRowOut,
    InternalQuoteBusinessOwnerOut,
    InternalQuoteWorkflowMode,
    InternalQuoteCloneRequest,
    InternalQuoteCostPreviewOut,
    InternalQuoteCostPreviewRequest,
    InternalQuoteCreateRequest,
    InternalQuoteCustomerCreateRequest,
    InternalQuoteCustomerOut,
    InternalQuoteCustomerUpdateRequest,
    InternalQuoteDashboardOut,
    InternalQuoteHeaderUpdateRequest,
    InternalQuoteExportFileOut,
    InternalQuoteImportConfirmOut,
    InternalQuoteImportConfirmRequest,
    InternalQuotePaintingSourcePreview,
    InternalQuoteImportPreviewOut,
    InternalQuoteFinalReleaseOut,
    InternalQuoteFinalReviewOut,
    InternalQuoteFinalReviewRequest,
    InternalQuoteOut,
    InternalQuotePageOut,
    InternalQuoteParticipationRemoveRequest,
    InternalQuoteParticipationUpdateRequest,
    InternalQuotePricingBaselineOut,
    InternalQuotePricingBaselineUpdateRequest,
    InternalQuoteReasonRequest,
    InternalQuoteReferenceFxUpdateRequest,
    InternalQuoteReferenceMaterialsUpdateRequest,
    InternalQuoteReferenceSetOut,
    InternalQuoteReferenceSyncRequest,
    InternalQuoteRevisionOut,
    InternalQuoteReviewRequest,
    InternalQuoteRevisionRequest,
    InternalQuoteSectionOut,
    InternalQuoteSectionPreviewOut,
    InternalQuoteSectionPreviewRequest,
    InternalQuoteSectionSaveRequest,
    InternalQuoteTimelineOut,
    InternalQuoteVersionCandidateOut,
    InternalQuoteVersionComparisonOut,
    InternalQuoteWholeProductSaveOut,
    InternalQuoteWholeProductSaveRequest,
)
from app.services.auth import ALLOWED_FACTORY_IDS, AuthContext, get_current_user
from app.schemas.internal_quote_alternatives import AlternativeCopyRequest, AlternativeSelectionRequest, AlternativeArchiveRequest, AlternativeSyncRequest
from app.services.internal_quote_packaging_copy import PackagingCopyRequest, preview_packaging_copy, apply_packaging_copy
from app.services.internal_quote_sync import sync_options, preview_sync, apply_sync
from app.schemas.internal_quote_alternatives import SeriesExportRequest, AlternativeExportRequest, AlternativeGroupCopyRequest
from app.services.internal_quote_alternative_groups import copy_alternative_group, get_alternative_group
from app.services.internal_quote_alternative_export import export_alternatives
from app.services.internal_quote_series_export import export_series
from app.services.internal_quote_document_clone import DocumentCloneRequest, clone_document
from app.schemas.internal_quote_alternatives import DirectIssueRequest, DocumentFreezeRequest
from app.services.internal_quote_freeze import get_freeze_options, set_document_frozen
from app.services.internal_quote_alternatives import (
    list_alternatives, copy_alternative, select_alternative, archive_alternative, report_alternative, issue_alternative,
)
from app.services.internal_quote_series_overview import series_overview
from app.services.internal_quote import (
    add_quote_participation,
    archive_quote,
    restore_quote,
    clone_quote,
    copy_batch_baseline_to_product,
    update_batch_pricing,
    create_quote,
    delete_quote,
    ensure_quote_read,
    ensure_quote_read_access,
    get_quote_detail,
    get_quote_dashboard,
    get_quote_reference_set,
    get_quote_summary,
    get_quote_timeline,
    list_quotes,
    list_quotes_page,
    list_quote_batch_products,
    list_business_owners,
    list_section_revisions,
    preview_quote_costs,
    preview_section_cost,
    recalculate_quote_formula,
    remove_quote_participation,
    reopen_section,
    request_section_na,
    review_section,
    save_section,
    save_whole_product_sections,
    submit_section,
    sync_quote_reference_set,
    update_quote_reference_fx,
    update_quote_reference_materials,
    update_quote_header,
    withdraw_section_submission,
)
from app.services.internal_quote_calculator import FORMULA_VERSION, SECTION_INPUT_CONTRACTS
from app.services.internal_quote_baseline import get_pricing_baseline, update_pricing_baseline
from app.services.internal_quote_customers import (
    create_customer,
    delete_customer,
    list_customers,
    update_customer,
)
from app.services.internal_quote_templates import XLS_CONTENT_TYPE, XLSX_CONTENT_TYPE, build_internal_quote_download_template
from app.services.internal_quote_template_library import build_template_bundle, template_catalog
from app.services.internal_quote_artifacts import (
    confirm_import_batch,
    create_controlled_export,
    create_engineering_workbook_export,
    get_engineering_export_options,
    create_import_preview,
    list_painting_sources,
    preview_painting_source,
    get_attachment_download,
    get_attachment_content_preview,
    get_attachment_preview,
    get_export_download,
    list_attachments,
    list_export_files,
    list_import_batches,
    delete_import_attachment,
    delete_supporting_attachment,
    upload_attachment,
    upload_product_image,
)
from app.services.internal_quote_release import (
    compare_quote_versions,
    consume_customer_price_artifact,
    get_customer_price_artifact_download,
    list_customer_price_artifacts,
    list_final_reviews,
    list_version_candidates,
    review_final_release,
    submit_final_release,
    withdraw_whole_quote_submission,
)


from app.services.internal_quote_output_layout import (
    OutputLayoutEdits, get_output_layout, get_output_source_sheets, preview_output_layout, save_output_layout,
)


router = APIRouter(prefix="/api/internal-quotes", tags=["internal-quotes"])


def require_template_read(factory_id: str = Query(min_length=1, max_length=64),
                          db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    if factory_id not in ALLOWED_FACTORY_IDS:
        raise HTTPException(status_code=422, detail="请选择有效厂区")
    ensure_quote_read(db, current_user, factory_id)


def template_file_response(content: bytes, name: str, media_type: str) -> Response:
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(name)}",
        "Cache-Control": "private, no-store",
    })


def import_template_response(import_type: str, *, series_painting: bool) -> Response:
    try:
        data, name = build_internal_quote_download_template(import_type, series_painting=series_painting)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return template_file_response(data, name, XLS_CONTENT_TYPE if name.endswith(".xls") else XLSX_CONTENT_TYPE)


@router.get("/templates", dependencies=[Depends(require_template_read)])
def list_downloadable_templates() -> list[dict[str, str]]:
    return template_catalog()


@router.get("/templates/bundle", dependencies=[Depends(require_template_read)])
def download_template_bundle():
    return template_file_response(build_template_bundle(), "内部报价模板.zip", "application/zip")


@router.get("/templates/{import_type}/download", dependencies=[Depends(require_template_read)])
def download_department_template(import_type: str):
    return import_template_response(import_type, series_painting=True)


@router.get("/{quote_id}/output-layout")
def get_internal_quote_output_layout(quote_id: str, request: Request, response: Response, include_source_workbooks: bool = True, compact: bool = False, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return get_output_layout(db, quote_id, current_user, include_source_workbooks=include_source_workbooks,
                             compact=compact, request=request, response=response)


@router.get("/{quote_id}/output-layout/sources/{attachment_id}")
def get_internal_quote_output_source(quote_id: str, attachment_id: str, request: Request, response: Response,
                                     db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return get_output_source_sheets(db, quote_id, attachment_id, current_user, request, response)


@router.post("/{quote_id}/output-layout/preview")
def post_internal_quote_output_layout_preview(quote_id: str, payload: OutputLayoutEdits, include_source_workbooks: bool = True, compact: bool = False, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return preview_output_layout(db, quote_id, payload, current_user, include_source_workbooks=include_source_workbooks, compact=compact)


@router.put("/{quote_id}/output-layout", response_model=InternalQuoteWholeProductSaveOut)
def put_internal_quote_output_layout(quote_id: str, payload: OutputLayoutEdits, request: Request, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return save_output_layout(db, quote_id, payload, current_user, request)


@router.get("/{quote_id}/alternatives")
def get_alternatives(quote_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return list_alternatives(db, quote_id, current_user)


@router.get("/{quote_id}/alternative-sync/options")
def get_sync_options(quote_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return sync_options(db, quote_id, current_user)


@router.post("/{quote_id}/alternative-sync/preview")
def post_sync_preview(quote_id: str, payload: AlternativeSyncRequest,
                      db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return preview_sync(db, quote_id, payload, current_user)


@router.post("/{quote_id}/alternative-sync/apply")
def post_sync_apply(quote_id: str, payload: AlternativeSyncRequest, request: Request,
                    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return apply_sync(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/alternatives", response_model=InternalQuoteOut)
def post_alternative(quote_id: str, payload: AlternativeCopyRequest, request: Request,
                     db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return copy_alternative(db, quote_id, payload, current_user, request)


@router.get("/{quote_id}/alternative-group")
def read_alternative_group(quote_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return get_alternative_group(db, quote_id, current_user)


@router.post("/{quote_id}/alternative-groups")
def post_alternative_group(quote_id: str, payload: AlternativeGroupCopyRequest, request: Request,
                           db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return copy_alternative_group(db, quote_id, payload, current_user, request)


@router.patch("/{quote_id}/alternative-selection")
def patch_alternative_selection(quote_id: str, payload: AlternativeSelectionRequest, request: Request,
                                db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return select_alternative(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/alternative-archive")
def post_alternative_archive(quote_id: str, payload: AlternativeArchiveRequest, request: Request,
                             db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return archive_alternative(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/reported")
def post_alternative_reported(quote_id: str, payload: InternalQuoteRevisionRequest, request: Request,
                              db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return report_alternative(db, quote_id, payload, current_user, request)


@router.get("/{quote_id}/freeze-options")
def freeze_options(quote_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user),
                   working_quote_id: str = ""):
    return get_freeze_options(db, quote_id, user, working_quote_id=working_quote_id)


@router.post("/{quote_id}/freeze", response_model=list[InternalQuoteOut])
def freeze_document(quote_id: str, payload: DocumentFreezeRequest, request: Request,
                    db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return set_document_frozen(db, quote_id, payload, user, request)


@router.post("/{quote_id}/direct-issue", response_model=InternalQuoteExportFileOut)
def post_direct_issue(quote_id: str, payload: DirectIssueRequest, request: Request,
                      db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return issue_alternative(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/series-export")
def post_series_export(quote_id: str, payload: SeriesExportRequest, request: Request,
                       db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    content, file_name, sha256 = export_series(db, quote_id, payload, current_user, request)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}",
                             "X-Content-SHA256": sha256})


@router.post("/{quote_id}/alternatives-export")
def post_alternatives_export(quote_id: str, payload: AlternativeExportRequest, request: Request,
                             db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    content, file_name, sha256 = export_alternatives(db, quote_id, payload, current_user, request)
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}",
                             "X-Content-SHA256": sha256})
customer_price_artifact_router = APIRouter(
    prefix="/api/customer-price/internal-quote-artifacts",
    tags=["customer-price-internal-quote-artifacts"],
)


@router.get("", response_model=list[InternalQuoteOut] | InternalQuotePageOut)
def get_internal_quotes(
    factory_id: str = Query(min_length=1, max_length=64),
    status_filter: str = Query(default="", alias="status", max_length=32),
    keyword: str = Query(default="", max_length=128),
    customer: str = Query(default="", max_length=128),
    page: int | None = Query(default=None, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    include_sections: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    if page is not None:
        return list_quotes_page(
            db,
            current_user,
            factory_id,
            page=page,
            page_size=page_size,
            status=status_filter,
            keyword=keyword,
            customer=customer,
            include_sections=include_sections,
        )
    return list_quotes(
        db,
        current_user,
        factory_id,
        status=status_filter,
        keyword=keyword,
        include_sections=include_sections,
    )


@router.get("/history-products")
def get_history_products(
    factory_id: str = Query(min_length=1, max_length=64),
    workshop_code: str = Query(default="", max_length=64),
    keyword: str = Query(default="", max_length=128),
    customer: str = Query(default="", max_length=128),
    region_code: str = Query(default="", pattern="^(|mainland|indonesia)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=30),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.internal_quote_history import list_history_products
    return list_history_products(db, current_user, factory_id, keyword=keyword, customer=customer,
                                 region_code=region_code, page=page, page_size=page_size, workshop_code=workshop_code)


@router.get("/business-owners", response_model=list[InternalQuoteBusinessOwnerOut])
def get_internal_quote_business_owners(
    factory_id: str = Query(min_length=1, max_length=64),
    workflow_mode: InternalQuoteWorkflowMode = "section_review",
    quote_id: str | None = Query(default=None, min_length=1, max_length=96),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_business_owners(db, current_user, factory_id, workflow_mode=workflow_mode, quote_id=quote_id)


@router.get("/customers", response_model=list[InternalQuoteCustomerOut])
def get_internal_quote_customers(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_customers(db, factory_id, current_user)


@router.post(
    "/customers",
    response_model=InternalQuoteCustomerOut,
    status_code=status.HTTP_201_CREATED,
)
def post_internal_quote_customer(
    payload: InternalQuoteCustomerCreateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_customer(db, factory_id, payload, current_user, request)


@router.put("/customers/{customer_id}", response_model=InternalQuoteCustomerOut)
def put_internal_quote_customer(
    customer_id: str,
    payload: InternalQuoteCustomerUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_customer(db, customer_id, payload, current_user, request)


@router.delete("/customers/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_internal_quote_customer(
    customer_id: str,
    request: Request,
    revision: int = Query(ge=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_customer(db, customer_id, revision, current_user, request)
    return None


@router.get("/dashboard", response_model=InternalQuoteDashboardOut)
def get_internal_quote_dashboard(
    factory_id: str = Query(min_length=1, max_length=64),
    period: Literal["week", "month", "year"] = Query(default="month"),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_quote_dashboard(db, current_user, factory_id, period=period)


@router.post("", response_model=InternalQuoteOut, status_code=status.HTTP_201_CREATED)
def post_internal_quote(
    payload: InternalQuoteCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_quote(db, payload, current_user, request)


@router.get("/calculation-contracts", response_model=dict[str, object])
def get_internal_quote_calculation_contracts(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_quote_read(db, current_user, factory_id)
    return {"formula_version": FORMULA_VERSION, "sections": SECTION_INPUT_CONTRACTS}


@router.get("/pricing-baseline", response_model=InternalQuotePricingBaselineOut)
def get_internal_quote_pricing_baseline(
    factory_id: str = Query(min_length=1, max_length=64),
    workshop_code: str = Query(default="huaxing-workshop", min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_pricing_baseline(db, factory_id, workshop_code, current_user)


@router.put("/pricing-baseline", response_model=InternalQuotePricingBaselineOut)
def put_internal_quote_pricing_baseline(
    payload: InternalQuotePricingBaselineUpdateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    workshop_code: str = Query(default="huaxing-workshop", min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_pricing_baseline(
        db,
        factory_id,
        workshop_code,
        payload,
        current_user,
        request,
    )


@router.get("/{quote_id}", response_model=InternalQuoteOut)
def get_internal_quote(
    quote_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_quote_detail(db, quote_id, current_user, request)


@router.get("/{quote_id}/batch-products", response_model=list[InternalQuoteBatchProductOut])
def get_internal_quote_batch_products(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_quote_batch_products(db, quote_id, current_user)


@router.get("/{quote_id}/series-overview", response_model=list[InternalQuoteSeriesRowOut])
def get_internal_quote_series_overview(
    quote_id: str, response: Response, db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user), only_current: bool = False,
):
    response.headers["Cache-Control"] = "private, no-store"
    return series_overview(db, quote_id, current_user, only_current=only_current)


@router.put("/{quote_id}/batch-pricing")
def put_internal_quote_batch_pricing(
    quote_id: str, payload: InternalQuoteBatchPricingRequest, request: Request,
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    return update_batch_pricing(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/batch-products/{target_quote_id}/copy-baseline", response_model=InternalQuoteOut)
def post_internal_quote_batch_baseline_copy(
    quote_id: str,
    target_quote_id: str,
    payload: InternalQuoteBatchCopyRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return copy_batch_baseline_to_product(
        db,
        quote_id,
        target_quote_id,
        payload,
        current_user,
        request,
    )


@router.post("/{quote_id}/packaging-copy/preview")
def post_packaging_copy_preview(quote_id: str, payload: PackagingCopyRequest,
                                db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return preview_packaging_copy(db, quote_id, payload, current_user)


@router.post("/{quote_id}/packaging-copy/apply")
def post_packaging_copy_apply(quote_id: str, payload: PackagingCopyRequest, request: Request,
                              db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return apply_packaging_copy(db, quote_id, payload, current_user, request)


@router.delete("/{quote_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_internal_quote(
    quote_id: str,
    request: Request,
    revision: int = Query(ge=1),
    batch_revision: str = Query(default="", max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_quote(db, quote_id, revision, current_user, request, batch_revision=batch_revision)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{quote_id}", response_model=InternalQuoteOut)
def patch_internal_quote(
    quote_id: str,
    payload: InternalQuoteHeaderUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_quote_header(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/participation", response_model=InternalQuoteOut)
def post_internal_quote_participation(
    quote_id: str,
    payload: InternalQuoteParticipationUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return add_quote_participation(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/participation/remove", response_model=InternalQuoteOut)
def post_internal_quote_participation_remove(
    quote_id: str,
    payload: InternalQuoteParticipationRemoveRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return remove_quote_participation(db, quote_id, payload, current_user, request)


@router.get("/{quote_id}/reference-snapshot", response_model=InternalQuoteReferenceSetOut)
def get_internal_quote_reference_snapshot(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_quote_reference_set(db, quote_id, current_user)


@router.post("/{quote_id}/reference-snapshot/sync", response_model=InternalQuoteOut)
def post_internal_quote_reference_snapshot_sync(
    quote_id: str,
    payload: InternalQuoteReferenceSyncRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return sync_quote_reference_set(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/formula/recalculate", response_model=InternalQuoteOut)
def post_internal_quote_formula_recalculate(
    quote_id: str,
    payload: InternalQuoteReferenceSyncRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return recalculate_quote_formula(db, quote_id, payload, current_user, request)


@router.put("/{quote_id}/reference-snapshot/fx", response_model=InternalQuoteOut)
def put_internal_quote_reference_snapshot_fx(
    quote_id: str,
    payload: InternalQuoteReferenceFxUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_quote_reference_fx(db, quote_id, payload, current_user, request)


@router.put("/{quote_id}/reference-snapshot/materials", response_model=InternalQuoteOut)
def put_internal_quote_reference_snapshot_materials(
    quote_id: str,
    payload: InternalQuoteReferenceMaterialsUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_quote_reference_materials(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/clone-document", response_model=InternalQuoteOut, status_code=status.HTTP_201_CREATED)
def post_internal_quote_document_clone(quote_id: str, payload: DocumentCloneRequest, request: Request,
                                       db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return clone_document(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/clone", response_model=InternalQuoteOut, status_code=status.HTTP_201_CREATED)
def post_internal_quote_clone(
    quote_id: str,
    payload: InternalQuoteCloneRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return clone_quote(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/archive", response_model=InternalQuoteOut)
def post_internal_quote_archive(
    quote_id: str,
    payload: InternalQuoteArchiveRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return archive_quote(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/restore", response_model=InternalQuoteOut)
def post_internal_quote_restore(
    quote_id: str, payload: InternalQuoteArchiveRequest, request: Request,
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    return restore_quote(db, quote_id, payload, current_user, request)


@router.put("/{quote_id}/sections/save-all", response_model=InternalQuoteWholeProductSaveOut)
def put_internal_quote_sections_save_all(
    quote_id: str,
    payload: InternalQuoteWholeProductSaveRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return save_whole_product_sections(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/cost-preview", response_model=InternalQuoteCostPreviewOut)
def post_internal_quote_cost_preview(
    quote_id: str,
    payload: InternalQuoteCostPreviewRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return preview_quote_costs(db, quote_id, payload, current_user)


@router.put("/{quote_id}/sections/{section_code}", response_model=InternalQuoteSectionOut)
def put_internal_quote_section(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteSectionSaveRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return save_section(db, quote_id, section_code, payload, current_user, request)


@router.post(
    "/{quote_id}/sections/{section_code}/preview",
    response_model=InternalQuoteSectionPreviewOut,
)
def post_internal_quote_section_preview(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteSectionPreviewRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return preview_section_cost(db, quote_id, section_code, payload, current_user)


@router.post("/{quote_id}/sections/{section_code}/submit", response_model=InternalQuoteSectionOut)
def post_internal_quote_section_submit(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteRevisionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return submit_section(db, quote_id, section_code, payload.revision, current_user, request)


@router.post("/{quote_id}/sections/{section_code}/withdraw", response_model=InternalQuoteSectionOut)
def post_internal_quote_section_withdraw(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteRevisionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return withdraw_section_submission(
        db,
        quote_id,
        section_code,
        payload.revision,
        current_user,
        request,
    )


@router.post("/{quote_id}/sections/{section_code}/review", response_model=InternalQuoteSectionOut)
def post_internal_quote_section_review(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return review_section(db, quote_id, section_code, payload, current_user, request)


@router.post("/{quote_id}/sections/{section_code}/request-na", response_model=InternalQuoteSectionOut)
def post_internal_quote_section_request_na(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteReasonRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return request_section_na(db, quote_id, section_code, payload, current_user, request)


@router.post("/{quote_id}/sections/{section_code}/reopen", response_model=InternalQuoteSectionOut)
def post_internal_quote_section_reopen(
    quote_id: str,
    section_code: str,
    payload: InternalQuoteReasonRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return reopen_section(db, quote_id, section_code, payload, current_user, request)


@router.get(
    "/{quote_id}/sections/{section_code}/revisions",
    response_model=list[InternalQuoteRevisionOut],
)
def get_internal_quote_section_revisions(
    quote_id: str,
    section_code: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_section_revisions(db, quote_id, section_code, current_user)


@router.get("/{quote_id}/summary", response_model=dict[str, object])
def get_internal_quote_summary_route(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_quote_summary(db, quote_id, current_user)


@router.post("/{quote_id}/final-submit", response_model=InternalQuoteFinalReleaseOut)
def post_internal_quote_final_submit(
    quote_id: str,
    payload: InternalQuoteRevisionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return submit_final_release(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/final-withdraw", response_model=InternalQuoteFinalReleaseOut)
def post_internal_quote_final_withdraw(
    quote_id: str,
    payload: InternalQuoteReasonRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return withdraw_whole_quote_submission(db, quote_id, payload, current_user, request)


@router.post("/{quote_id}/final-review", response_model=InternalQuoteFinalReleaseOut)
def post_internal_quote_final_review(
    quote_id: str,
    payload: InternalQuoteFinalReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return review_final_release(db, quote_id, payload, current_user, request)


@router.get("/{quote_id}/final-reviews", response_model=list[InternalQuoteFinalReviewOut])
def get_internal_quote_final_reviews(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_final_reviews(db, quote_id, current_user)


@router.get(
    "/{quote_id}/version-candidates",
    response_model=list[InternalQuoteVersionCandidateOut],
)
def get_internal_quote_version_candidates(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_version_candidates(db, quote_id, current_user)


@router.get(
    "/{quote_id}/compare/{base_quote_id}",
    response_model=InternalQuoteVersionComparisonOut,
)
def get_internal_quote_version_comparison(
    quote_id: str,
    base_quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return compare_quote_versions(db, quote_id, base_quote_id, current_user)


@router.get("/{quote_id}/timeline", response_model=InternalQuoteTimelineOut)
def get_internal_quote_timeline_route(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_quote_timeline(db, quote_id, current_user)


@router.post(
    "/{quote_id}/imports/{import_type}/preview",
    response_model=InternalQuoteImportPreviewOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_internal_quote_import_preview(
    quote_id: str,
    import_type: str,
    request: Request,
    file: UploadFile = File(...),
    edu_companion: UploadFile | None = File(default=None),
    draft_payload: str | None = Form(default=None, max_length=2_000_000),
    draft_revision: int | None = Form(default=None, ge=1),
    replace_attachment_id: str | None = Form(default=None, max_length=100),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    draft = None
    if draft_payload is not None:
        try:
            draft = json.loads(draft_payload)
        except (ValueError, RecursionError) as error:
            raise HTTPException(400, "当前表单格式无效，请重新选择文件") from error
        if not isinstance(draft, dict) or draft_revision is None:
            raise HTTPException(400, "导入预览需要完整的表单与版本号")
    content = await file.read()
    return await run_in_threadpool(
        create_import_preview,
        db,
        quote_id,
        import_type,
        file.filename or "",
        content,
        current_user,
        request,
        draft_payload=draft,
        draft_revision=draft_revision,
        replace_attachment_id=replace_attachment_id,
        edu_companion=(edu_companion.filename or '', await edu_companion.read(10 * 1024 * 1024 + 1)) if edu_companion else None,
    )


@router.get("/{quote_id}/painting-sources")
def get_series_painting_sources(quote_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return list_painting_sources(db, quote_id, current_user)


@router.post("/{quote_id}/painting-sources/{source_id}/preview", response_model=InternalQuoteImportPreviewOut)
def preview_series_painting_source(quote_id: str, source_id: str, payload: InternalQuotePaintingSourcePreview,
                                   request: Request, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return preview_painting_source(db, quote_id, source_id, payload, current_user, request)


@router.get("/{quote_id}/imports/{import_type}/template")
def get_internal_quote_import_template(
    quote_id: str,
    import_type: str,
    series_template: bool = False,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_quote_read_access(db, current_user, quote_id)
    if import_type == "sewing":
        from app.models.internal_quote import InternalQuote
        from app.services.internal_quote import _caixing_customer
        from app.services.internal_quote_caixing_sewing import download_template
        quote = db.get(InternalQuote, quote_id)
        if quote and quote.factory_id == "huaxing" and _caixing_customer(quote):
            return template_file_response(download_template(), "彩星车缝报价单.xlsx", XLSX_CONTENT_TYPE)
    return import_template_response(import_type, series_painting=series_template)


@router.post(
    "/{quote_id}/imports/{batch_id}/confirm",
    response_model=InternalQuoteImportConfirmOut,
)
def post_internal_quote_import_confirm(
    quote_id: str,
    batch_id: str,
    payload: InternalQuoteImportConfirmRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return confirm_import_batch(db, quote_id, batch_id, payload, current_user, request)


@router.get("/{quote_id}/imports", response_model=list[InternalQuoteImportPreviewOut])
def get_internal_quote_imports(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_import_batches(db, quote_id, current_user)


@router.post(
    "/{quote_id}/attachments",
    response_model=InternalQuoteAttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_internal_quote_attachment(
    quote_id: str,
    request: Request,
    department: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    content = await file.read()
    return await run_in_threadpool(
        upload_attachment,
        db,
        quote_id,
        department,
        file.filename or "",
        content,
        current_user,
        request,
    )


@router.post(
    "/{quote_id}/product-image",
    response_model=InternalQuoteAttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def post_internal_quote_product_image(
    quote_id: str,
    request: Request,
    file: UploadFile = File(...),
    revision: int | None = Form(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    content = await file.read()
    return await run_in_threadpool(
        upload_product_image,
        db,
        quote_id,
        file.filename or "",
        content,
        current_user,
        request,
        revision=revision,
    )


@router.post("/{quote_id}/components/{component_id}/image", response_model=InternalQuoteAttachmentOut)
async def post_component_image(
    quote_id: str, component_id: str, request: Request,
    revision: int = Form(...), file: UploadFile = File(...),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    from app.services.internal_quote_artifacts import save_component_image
    return await run_in_threadpool(save_component_image, db, quote_id, component_id, revision, current_user,
                                file_name=file.filename or "", content=await file.read(), request=request)


@router.delete("/{quote_id}/components/{component_id}/image")
def delete_component_image(
    quote_id: str, component_id: str, request: Request, revision: int = Query(..., ge=1),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user),
):
    from app.services.internal_quote_artifacts import save_component_image
    return save_component_image(db, quote_id, component_id, revision, current_user, request=request)


@router.get("/{quote_id}/attachments", response_model=list[InternalQuoteAttachmentOut])
def get_internal_quote_attachments(
    quote_id: str,
    department: str = Query(default="", max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_attachments(db, quote_id, department, current_user)


@router.get("/{quote_id}/attachments/{attachment_id}/download")
def get_internal_quote_attachment_download(
    quote_id: str,
    attachment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    attachment = get_attachment_download(
        db,
        quote_id,
        attachment_id,
        current_user,
        request,
    )
    return Response(
        content=attachment.content,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(attachment.file_name)}",
            "X-Content-SHA256": attachment.sha256,
        },
    )


@router.get("/{quote_id}/attachments/{attachment_id}/preview")
def get_internal_quote_attachment_preview(
    quote_id: str,
    attachment_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    attachment = get_attachment_preview(db, quote_id, attachment_id, current_user)
    return Response(
        content=attachment.content,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{url_quote(attachment.file_name)}",
            "Cache-Control": "private, max-age=3600",
            "X-Content-SHA256": attachment.sha256,
        },
    )


@router.get(
    "/{quote_id}/attachments/{attachment_id}/content-preview",
    response_model=InternalQuoteAttachmentContentPreviewOut,
)
def get_internal_quote_attachment_content_preview(
    quote_id: str,
    attachment_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return get_attachment_content_preview(db, quote_id, attachment_id, current_user)


@router.delete(
    "/{quote_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_internal_quote_import_attachment(
    quote_id: str,
    attachment_id: str,
    request: Request,
    revision: int = Query(ge=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_import_attachment(
        db,
        quote_id,
        attachment_id,
        revision,
        current_user,
        request,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{quote_id}/attachments/{attachment_id}/supporting", status_code=204)
def delete_internal_quote_supporting_attachment(
    quote_id: str, attachment_id: str, request: Request,
    revision: int = Query(ge=1), db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_supporting_attachment(db, quote_id, attachment_id, revision, current_user, request)
    return Response(status_code=204)


@router.post(
    "/{quote_id}/exports",
    response_model=InternalQuoteExportFileOut,
    status_code=status.HTTP_201_CREATED,
)
def post_internal_quote_export(
    quote_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_controlled_export(db, quote_id, current_user, request)


@router.get("/{quote_id}/engineering-data/options")
def get_internal_quote_engineering_options(quote_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return get_engineering_export_options(db, quote_id, current_user)


@router.post("/{quote_id}/engineering-data/export")
def post_internal_quote_engineering_data_export(
    quote_id: str,
    request: Request,
    payload: InternalQuoteEngineeringExportRequest | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    download = create_engineering_workbook_export(
        db,
        quote_id,
        current_user,
        request,
        **(payload.model_dump() if payload else {}),
    )
    return Response(
        content=download.content,
        media_type=download.content_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{url_quote(download.file_name)}"
            ),
            "X-Content-SHA256": download.sha256,
            "X-Engineering-Template-Version": download.template_version,
        },
    )


@router.get("/{quote_id}/exports", response_model=list[InternalQuoteExportFileOut])
def get_internal_quote_exports(
    quote_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_export_files(db, quote_id, current_user)


@router.get("/{quote_id}/exports/{export_id}/download")
def get_internal_quote_export_download(
    quote_id: str,
    export_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    record = get_export_download(db, quote_id, export_id, current_user, request)
    return Response(
        content=record.content,
        media_type=record.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(record.file_name)}",
            "X-Content-SHA256": record.sha256,
            "X-Internal-Quote-Export-Status": record.status,
        },
    )


@customer_price_artifact_router.get("", response_model=list[InternalQuoteArtifactHandoffOut])
def get_customer_price_internal_quote_artifacts(
    factory_id: str = Query(min_length=1, max_length=64),
    status_filter: str = Query(default="available", alias="status", max_length=32),
    customer: str = Query(default="", max_length=128),
    keyword: str = Query(default="", max_length=128),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_customer_price_artifacts(
        db,
        factory_id,
        current_user,
        status=status_filter,
        customer=customer,
        keyword=keyword,
    )


@customer_price_artifact_router.post(
    "/{handoff_id}/consume",
    response_model=InternalQuoteArtifactHandoffOut,
)
def post_customer_price_internal_quote_artifact_consume(
    handoff_id: str,
    payload: InternalQuoteArtifactConsumeRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return consume_customer_price_artifact(
        db,
        handoff_id,
        payload,
        current_user,
        request,
    )


@customer_price_artifact_router.get("/{handoff_id}/download")
def get_customer_price_internal_quote_artifact_download(
    handoff_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _, record = get_customer_price_artifact_download(
        db,
        handoff_id,
        current_user,
        request,
    )
    return Response(
        content=record.content,
        media_type=record.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(record.file_name)}",
            "X-Content-SHA256": record.sha256,
            "X-Internal-Quote-Release-Stage": record.release_stage,
        },
    )
