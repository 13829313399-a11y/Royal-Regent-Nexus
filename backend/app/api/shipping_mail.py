"""Shipping management endpoints: mail preview/import, manual entry and task state."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from urllib.parse import quote, urlsplit

from app.core.config import settings
from app.db import get_db
from app.services import file_open
from app.services import shipping_mail_service as service
from app.services import shipping_mail_account_service as accounts
from app.services import shipping_loading
from app.services import shipping_shipments, shipping_links, shipping_link_trace, shipping_factories
from app.services import shipping_guides
from app.services import shipping_clipboard
from app.services.shipping_exports import browser_filename
from app.services import shipping_zuru
from app.services import shipping_truck
from app.services import shipping_bulk_truck
from app.services import shipping_supplement
from app.services import shipping_supplement_sources
from app.services import shipping_customs
from app.services import shipping_schedule_import
from app.services import shipping_schedule_file
from app.services import shipping_schedule_history, shipping_schedule_mapping
from app.services import shipping_code_mapping
from app.services import shipping_autogen
from app.services import shipping_pallets
from app.services import shipping_product_history
from app.services import shipping_w217
from app.services import shipping_workbook_import
from app.services.auth import AuthContext, get_current_user
from app.services.shipping_sheet_layout import normalize_extra_remarks, normalize_inner_packs
from app.services.shipping_sheet_numbers import normalize_shipment_volume
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingTask

router = APIRouter(prefix='/api/shipping', tags=['shipping'])
Db = Annotated[Session, Depends(get_db)]
User = Annotated[AuthContext, Depends(get_current_user)]

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_FILES = 20


class ConfirmRequest(BaseModel):
    factory_id: str
    item_ids: list[str] = Field(min_length=1)
    fields: dict = Field(default_factory=dict)
    modules: list[str] | None = None


class PackingScheduleRequest(BaseModel):
    factory_id: str
    item_id: str


class ManualTaskRequest(BaseModel):
    factory_id: str
    fields: dict
    items: list[dict] = Field(default_factory=list)
    warehouse_trips: list[dict] | None = None
    received_at: str = ''


class StatusRequest(BaseModel):
    factory_id: str
    status: str


class RematchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    item_id: str = Field(default='', max_length=64)
    schedule_id: str = Field(default='', max_length=64)
    revision: str = Field(default='', max_length=64)


class LinkIssueSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=64)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')


class DismissLinkIssuesRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    items: list[LinkIssueSelection] = Field(min_length=1)


class ConfirmShipmentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    module: str = Field(min_length=1, max_length=32)
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')


class ShipmentReference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=64)
    module: str = Field(min_length=1, max_length=32)
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')


class ShipmentRemovalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    items: list[ShipmentReference] = Field(min_length=1)


class ShipmentMatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    customer: str = Field(min_length=1, max_length=500)
    contract: str = Field(min_length=1, max_length=500)
    filingCode: str = Field(min_length=1, max_length=500)
    description: str = Field(min_length=1, max_length=4000)
    source: ShipmentReference | None = None


class MailSyncRequest(BaseModel):
    factory_id: str
    since_days: int = 8
    limit: int = 50
    include_synced: bool = False
    request_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')


class MailAccountRequest(BaseModel):
    factory_id: str
    host: str
    port: int = 993
    username: str
    password: str = ''
    use_ssl: bool = True
    folder: str = Field(default='INBOX', max_length=120, pattern=r'^[^\x00-\x1f\x7f]*$')
    enabled: bool = True


class MailTestRequest(BaseModel):
    factory_id: str
    password: str = ''


class LoadingDraftRequest(BaseModel):
    factory_id: str
    task_id: str


class CabinetDraftRequest(LoadingDraftRequest):
    variant: Literal['dk', 'w217', 'hq'] = 'dk'


class SupplementPurchaseOrdersRequest(BaseModel):
    factory_id: str
    pairs: list[tuple[str, str]]


class ScopedExportRequest(BaseModel):
    factory_id: str
    # Older clients and blank manual sheets may not have a source. Persistent
    # references are always checked separately against their owning records.
    sourceFactoryId: str = ''
    # A raw historical detail has id/task_id rather than the editor's
    # sheetId/taskId. Do not drop these when an older client reuses it.
    id: str = Field(default='', exclude=True)
    task_id: str = Field(default='', exclude=True)

    def check_source_factory(self, db, *, target_id: str = '') -> None:
        if self.sourceFactoryId and self.sourceFactoryId != self.factory_id:
            raise HTTPException(409, '草稿来源厂区与当前厂区不一致，请重新选择本厂资料')
        if self.id and target_id and self.id != target_id:
            raise HTTPException(409, '原单据已变更，请重新选择')
        if self.id and not target_id:
            shipping_loading.export_source_task(db, self.factory_id, self.id.strip())
        if self.task_id:
            ref = self.task_id.strip().removeprefix('legacy:')
            shipping_loading.export_source_task(db, self.factory_id, ref)


class LoadingExportRequest(ScopedExportRequest):
    taskId: str = ''
    header: dict
    lines: list[dict] = Field(default_factory=list)
    variant: str = 'dk'
    sheetId: str = ''
    cabinetNumberOverride: str = ''


class W217ExportRequest(shipping_w217.W217Draft, ScopedExportRequest):
    pass


class ShippingExportRenameRequest(BaseModel):
    filename: str


class GeneratedDocRequest(ScopedExportRequest):
    taskId: str = ''
    header: dict
    lines: list[dict] = Field(default_factory=list)


class ShippingCopyRequest(BaseModel):
    factory_id: str
    kind: Literal['loading', 'truck']
    ids: list[str] = Field(min_length=1, max_length=100)


@router.get('/guide')
def download_shipping_guide(user: User, factory_id: str, browser_download: bool = False):
    service.authorize(user, factory_id, 'read')
    path, filename = shipping_guides.resolve(factory_id)
    if browser_download:
        filename = browser_filename(factory_id, filename)
    return FileResponse(path, filename=filename, headers={'Cache-Control': 'no-store'})


@router.post('/guide')
def import_shipping_guide(user: User, factory_id: str, file: Annotated[UploadFile, File()]):
    service.authorize(user, factory_id, 'write')
    return {'filename': shipping_guides.publish(factory_id, file.filename or '', _read(file))}


@router.post('/guide/open')
def open_shipping_guide(request: Request, user: User, factory_id: str):
    service.authorize(user, factory_id, 'write')
    local_hosts = {'localhost', '127.0.0.1', '::1'}
    if (not request.client or request.client.host not in local_hosts or request.url.hostname not in local_hosts
            or urlsplit(request.headers.get('origin', str(request.base_url))).hostname not in local_hosts):
        raise HTTPException(400, '请在运行船务服务的电脑上打开指南进行编辑。')
    path, filename = shipping_guides.resolve(factory_id)
    copy = shipping_guides.open_edit_copy(factory_id, path)
    return {'filename': filename, 'edit_path': str(copy)}


@router.post('/mail/preview')
def preview_mail(
    db: Db, user: User,
    factory_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
):
    raw = _read(file)
    return service.preview(factory_id, file.filename or 'upload.bin', raw, user, db)


@router.post('/mail/batches')
def create_batch(
    db: Db, user: User,
    factory_id: Annotated[str, Form()],
    files: Annotated[list[UploadFile], File()],
    duplicate_confirmation: Annotated[str, Form(max_length=64)] = '',
):
    if len(files) > MAX_FILES:
        raise HTTPException(422, f'一次最多上传 {MAX_FILES} 封邮件')
    payload = [(file.filename or f'mail-{index}.eml', _read(file)) for index, file in enumerate(files)]
    return service.create_batch(db, user, factory_id, payload, duplicate_confirmation=duplicate_confirmation)


@router.get('/mail/carriers')
def mail_carriers(db: Db, user: User, factory_id: str = Query(...)):
    return {'factory_id': factory_id, 'carriers': service.list_mail_carriers(db, user, factory_id)}


@router.get('/mail/so-candidates')
def mail_so_candidates(db: Db, user: User, factory_id: str = Query(...)):
    return {'sourceFactoryId': factory_id, 'rows': service.list_mail_so_candidates(db, user, factory_id)}


@router.get('/mail/so-candidates/{item_id}')
def mail_so_candidate_detail(
    db: Db, user: User, item_id: str, factory_id: str = Query(...),
    batch_id: str = Query(...), so_number: str = Query(...), contract_no: str = Query(''),
):
    return service.mail_so_candidate_detail(db, user, factory_id, item_id, batch_id, so_number, contract_no)


@router.get('/mail/batches')
def list_batches(db: Db, user: User, factory_id: str = Query(...), synced_summary: bool = False):
    if synced_summary:
        return {'synced_items': service.list_synced_mail_summaries(db, user, factory_id)}
    return {'batches': service.list_batches(db, user, factory_id)}


@router.get('/mail/batches/{batch_id}')
def batch_detail(db: Db, user: User, batch_id: str, factory_id: str = Query(...)):
    return service.batch_detail(db, user, batch_id, factory_id)


@router.post('/mail/batches/{batch_id}/confirm')
def confirm_batch(db: Db, user: User, batch_id: str, body: ConfirmRequest):
    return service.confirm_batch(db, user, batch_id, body.factory_id, body.item_ids, body.fields, body.modules)


@router.post('/mail/batches/{batch_id}/packing-schedule')
def import_packing_schedule(db: Db, user: User, batch_id: str, body: PackingScheduleRequest):
    return service.import_packing_schedule(db, user, batch_id, body.factory_id, body.item_id)


@router.delete('/mail/batches/{batch_id}')
def delete_mail_batch(db: Db, user: User, batch_id: str, factory_id: str = Query(...)):
    return service.delete_batch(db, user, batch_id, factory_id)


@router.get('/mail/account')
def mail_account(db: Db, user: User, factory_id: str = Query(...)):
    service.authorize(user, factory_id, 'read')
    return {'account': accounts.account_payload(accounts.get_account(db, factory_id))}


@router.put('/mail/account')
def save_mail_account(db: Db, user: User, body: MailAccountRequest):
    return {'account': accounts.save_account(db, user, body.model_dump())}


@router.post('/mail/account/test')
def test_mail_account(db: Db, user: User, body: MailTestRequest):
    return accounts.test_account(db, user, body.factory_id, body.password)


@router.post('/mail/account/sync')
def sync_mail_account(db: Db, user: User, body: MailSyncRequest):
    service.authorize(user, body.factory_id, 'import')
    return {'run': accounts.sync_account(
        db, body.factory_id, trigger='manual',
        since_days=body.since_days, limit=body.limit, include_synced=body.include_synced, request_id=body.request_id,
    )}


@router.get('/mail/account/runs')
def mail_account_runs(db: Db, user: User, factory_id: str = Query(...)):
    return {'runs': accounts.list_runs(db, user, factory_id)}


@router.get('/mail/bill-candidates')
def bill_mail_candidates(db: Db, user: User, factory_id: str = Query(...)):
    return service.list_bill_mail_candidates(db, user, factory_id)


@router.post('/loading-sheets/draft')
def loading_draft(db: Db, user: User, body: CabinetDraftRequest):
    return {**shipping_loading.draft(db, user, body.factory_id, body.task_id, variant=body.variant), 'sourceFactoryId': body.factory_id}


@router.get('/loading-sheets/schedule-lines')
def loading_schedule_lines(db: Db, user: User, factory_id: str = Query(...), q: str = Query(...)):
    return shipping_loading.schedule_lines(db, user, factory_id, q)


@router.get('/loading-sheets/product-search')
def loading_sheet_product_search(db: Db, user: User, factory_id: str = Query(...), q: str = Query(...)):
    return shipping_loading.search_products(db, user, factory_id, q)


@router.get('/loading-sheets/brands')
def loading_sheet_brands(db: Db, user: User, factory_id: str = Query(...)):
    return {'brands': shipping_autogen.list_saved_brands(db, user, factory_id)}


@router.get('/loading-sheets/next-number')
def loading_next_number(db: Db, user: User, factory_id: str = Query(...)):
    service.authorize(user, factory_id, 'read')
    return {'number': shipping_loading.next_number(db, factory_id)}


def _export_response(filename: str, content: bytes, media_type: str) -> Response:
    headers = {'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"}
    return Response(content=content, media_type=media_type, headers=headers)


@router.post('/exports/copy')
def copy_shipping_documents(request: Request, db: Db, user: User, body: ShippingCopyRequest):
    service.authorize(user, body.factory_id, 'read')
    local = {'localhost', '127.0.0.1', '::1'}
    origin = urlsplit(request.headers.get('origin', ''))
    if (not request.client or request.client.host not in local or request.url.hostname not in local
            or origin.scheme not in {'http', 'https'} or origin.hostname not in local
            or request.headers.get('forwarded')
            or any(host.strip() not in local for host in request.headers.get('x-forwarded-for', '127.0.0.1').split(','))):
        raise HTTPException(400, '请在运行船务服务的 Windows 电脑上复制，或使用下载。')

    ids = list(dict.fromkeys(body.ids))
    download = shipping_loading.download_sheet
    if body.kind == 'truck':
        found = db.scalars(select(ShippingGeneratedDoc.id).where(
            ShippingGeneratedDoc.factory_id == body.factory_id,
            ShippingGeneratedDoc.module == 'truck_export',
            ShippingGeneratedDoc.id.in_(ids),
        )).all()
        if len(found) != len(ids):
            raise HTTPException(404, '车单或散货单不存在，请刷新列表。')
        download = shipping_autogen.download
    count = shipping_clipboard.copy_workbooks(download(db, user, body.factory_id, doc_id) for doc_id in ids)
    return {'copied': count}


@router.post('/loading-sheets/export')
def loading_export(db: Db, user: User, body: LoadingExportRequest, generate_only: bool = False):
    service.authorize(user, body.factory_id, 'import')
    body.check_source_factory(db)
    filename, content, number = shipping_loading.export_sheet(db, user, body.factory_id, body.model_dump())
    if generate_only:
        return {'filename': filename, 'number': number if body.variant.lower() == 'dk' else ''}
    media = (
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        if filename.lower().endswith('.xlsx')
        else 'application/vnd.ms-excel'
    )
    response = _export_response(filename, content, media)
    if body.variant.lower() == 'dk':
        response.headers['X-Cabinet-Number'] = number
    return response


@router.get('/loading-sheets/w217/draft')
def w217_draft(db: Db, user: User, factory_id: str = Query(...)):
    return {**shipping_w217.latest_draft(db, user, factory_id).model_dump(), 'sourceFactoryId': factory_id}


@router.post('/loading-sheets/w217/import')
def w217_import(user: User, factory_id: Annotated[str, Form()], file: Annotated[UploadFile, File()]):
    shipping_w217.authorize_factory(user, factory_id, 'import')
    return {**shipping_w217.parse_workbook(_read(file)).model_dump(), 'sourceFactoryId': factory_id}


@router.post('/loading-sheets/import-workbook')
def import_workbook(
    user: User, factory_id: Annotated[str, Form()], kind: Annotated[Literal['dk', 'truck', 'w217'], Form()],
    file: Annotated[UploadFile, File()],
):
    if kind == 'w217':
        shipping_w217.authorize_factory(user, factory_id, 'import')
        draft = shipping_w217.parse_workbook(_read(file), restore_export=True).model_dump()
    else:
        service.authorize(user, factory_id, 'import')
        draft = shipping_workbook_import.read_shipment_workbook(_read(file), kind)
    return {'kind': kind, 'draft': {**draft, 'sourceFactoryId': factory_id}}


@router.post('/loading-sheets/w217/export')
def w217_export(db: Db, user: User, body: W217ExportRequest):
    shipping_w217.authorize_factory(user, body.factory_id, 'import')
    body.check_source_factory(db)
    filename, content = shipping_w217.save_export(db, user, body.factory_id, body)
    return _export_response(filename, content, shipping_w217.MEDIA_TYPE)


class W217ExportSelection(BaseModel):
    ids: list[str] = Field(min_length=1)


class W217ExportException(BaseModel):
    reason: str = Field(max_length=120)


@router.get('/loading-sheets/w217/exports')
def w217_exports(db: Db, user: User, factory_id: str = Query(...)):
    return {'records': shipping_w217.list_exports(db, user, factory_id)}


@router.post('/loading-sheets/w217/exports/bulk-delete')
def w217_exports_delete(db: Db, user: User, body: W217ExportSelection, factory_id: str = Query(...)):
    return shipping_w217.delete_exports(db, user, factory_id, body.ids)


@router.get('/loading-sheets/w217/exports/{export_id}/download')
def w217_export_download(db: Db, user: User, export_id: str, factory_id: str = Query(...), browser_download: bool = False):
    filename, content = shipping_w217.download_export(db, user, factory_id, export_id)
    if browser_download:
        filename = browser_filename(factory_id, filename)
    return _export_response(filename, content, shipping_w217.MEDIA_TYPE)


@router.get('/loading-sheets/w217/exports/{export_id}/draft')
def w217_export_draft(db: Db, user: User, export_id: str, factory_id: str = Query(...)):
    return {**shipping_w217.export_draft(db, user, factory_id, export_id).model_dump(), 'sourceFactoryId': factory_id}


@router.post('/loading-sheets/w217/exports/{export_id}/open')
def w217_export_open(db: Db, user: User, export_id: str, factory_id: str = Query(...)):
    return shipping_w217.open_export(db, user, factory_id, export_id)


@router.post('/loading-sheets/w217/exports/{export_id}/preview')
def w217_export_preview(db: Db, user: User, export_id: str, factory_id: str = Query(...)):
    return shipping_w217.preview_export(db, user, factory_id, export_id)


@router.patch('/loading-sheets/w217/exports/{export_id}/exception')
def w217_export_exception(db: Db, user: User, export_id: str, body: W217ExportException, factory_id: str = Query(...)):
    return shipping_w217.set_export_exception(db, user, factory_id, export_id, body.reason)


@router.patch('/loading-sheets/w217/exports/{export_id}/filename')
def w217_export_rename(db: Db, user: User, export_id: str, body: ShippingExportRenameRequest, factory_id: str = Query(...)):
    return shipping_w217.rename_export(db, user, factory_id, export_id, body.filename)


@router.get('/customs-docs')
def customs_docs(db: Db, user: User, factory_id: str = Query(...)):
    return shipping_customs.list_docs(db, user, factory_id)


@router.post('/customs-docs/read')
def customs_docs_read(db: Db, user: User, body: MailTestRequest):
    return shipping_customs.mark_read(db, user, body.factory_id)


@router.post('/customs-docs/{doc_id}/save')
def customs_doc_save(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_customs.save_doc(db, user, factory_id, doc_id)


@router.delete('/customs-docs/{doc_id}')
def customs_doc_delete(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_customs.delete_doc(db, user, factory_id, doc_id)


@router.post('/customs-docs/{doc_id}/open')
def customs_doc_open(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_customs.open_doc(db, user, factory_id, doc_id)


@router.post('/customs-docs/{doc_id}/preview')
def customs_workbook_preview(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_customs.preview_workbook(db, user, factory_id, doc_id)


@router.get('/customs-docs/{doc_id}/preview')
def customs_pdf_preview(db: Db, user: User, doc_id: str, factory_id: str = Query(...), browser_download: bool = False):
    filename, content = shipping_customs.get_content(db, user, factory_id, doc_id)
    if browser_download:
        filename = browser_filename(factory_id, filename)
    if not filename.lower().endswith('.pdf') or not content.startswith(b'%PDF-'):
        raise HTTPException(422, '无法预览此 PDF，请下载原文件')
    return Response(content, media_type='application/pdf', headers={
        'Content-Disposition': f"inline; filename*=UTF-8''{quote(filename, safe='')}",
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
    })


@router.get('/customs-docs/{doc_id}/download')
def customs_doc_download(db: Db, user: User, doc_id: str, factory_id: str = Query(...), browser_download: bool = False):
    filename, content = shipping_customs.get_content(db, user, factory_id, doc_id)
    if browser_download:
        filename = browser_filename(factory_id, filename)
    return Response(
        content=content,
        media_type='application/octet-stream',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post('/loading-sheets/supplement/draft')
def supplement_draft(db: Db, user: User, body: LoadingDraftRequest):
    return {**shipping_supplement.draft_supplement(db, user, body.factory_id, body.task_id), 'sourceFactoryId': body.factory_id}


@router.post('/loading-sheets/supplement/purchase-orders')
def supplement_purchase_orders(db: Db, user: User, body: SupplementPurchaseOrdersRequest):
    return {'purchase_orders': service.schedule_purchase_orders(db, user, body.factory_id, body.pairs)}


@router.get('/loading-sheets/supplement/truck-sources')
def supplement_truck_sources(db: Db, user: User, factory_id: str = Query(...)):
    return {'records': shipping_supplement_sources.list_truck_sources(db, user, factory_id)}


@router.get('/loading-sheets/supplement/truck-sources/{export_id}')
def supplement_from_truck(db: Db, user: User, export_id: str, factory_id: str = Query(...)):
    return {**shipping_supplement_sources.draft_from_truck(db, user, factory_id, export_id), 'sourceFactoryId': factory_id}


def _resolve_export_filename(db, factory_id: str, task_id: str, header: dict, lines: list, ext: str, fallback: str) -> str:
    return (
        shipping_autogen.filing_code_filename(
            header, lines, ext, db=db, factory_id=factory_id, task_id=task_id,
        )
        or fallback
    )


@router.post('/loading-sheets/supplement/export')
def supplement_export(db: Db, user: User, body: LoadingExportRequest):
    service.authorize(user, body.factory_id, 'write')
    body.check_source_factory(db)
    content = shipping_supplement.render_supplement_xlsx(body.model_dump())
    name = f"{body.header.get('to') or 'PLAYMATE'}补料单.xlsx"
    name = shipping_autogen.record_export(
        db, user, body.factory_id, body.taskId, 'supplement', name, body.header, body.lines,
    )
    return _export_response(
        name, content, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )


@router.post('/loading-sheets/bulk-truck/draft')
def bulk_truck_draft(db: Db, user: User, body: LoadingDraftRequest):
    return {**shipping_bulk_truck.draft_bulk(db, user, body.factory_id, body.task_id), 'sourceFactoryId': body.factory_id}


@router.post('/loading-sheets/bulk-truck/export')
def bulk_truck_export(db: Db, user: User, body: LoadingExportRequest, generate_only: bool = False):
    service.authorize(user, body.factory_id, 'write')
    body.check_source_factory(db)
    lines = [normalize_shipment_volume(line) for line in body.lines]
    normalize_extra_remarks(body.header, lines)
    normalize_inner_packs(lines, 'tradingHouse')
    created_at = shipping_autogen.generation_time()
    header = shipping_bulk_truck.new_sheet_header(body.factory_id, body.header, created_at=created_at)
    content = shipping_bulk_truck.render_bulk_xlsx({'factory_id': body.factory_id, 'header': header, 'lines': lines})
    extension = shipping_bulk_truck.bulk_workbook_extension(content)
    filename = shipping_autogen.record_export(
        db, user, body.factory_id, body.taskId, 'truck_export',
        f"{header.get('tableName') or '散货车货表'}{extension}", header, lines, created_at=created_at,
    )
    if generate_only:
        return {'filename': filename}
    media = 'application/vnd.ms-excel' if extension == '.xls' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return _export_response(filename, content, media)


@router.post('/loading-sheets/truck/draft')
def truck_draft(db: Db, user: User, body: LoadingDraftRequest):
    return {**shipping_truck.draft_truck(db, user, body.factory_id, body.task_id), 'sourceFactoryId': body.factory_id}


@router.post('/loading-sheets/truck/export')
def truck_export(db: Db, user: User, body: LoadingExportRequest):
    service.authorize(user, body.factory_id, 'write')
    body.check_source_factory(db)
    header = shipping_truck.sheet_header(body.factory_id, body.header)
    content = shipping_truck.render_truck_xls({**body.model_dump(), 'header': header})
    filename = shipping_autogen.record_export(
        db, user, body.factory_id, body.taskId, 'truck_export',
        f"{header.get('tableName') or '客上车'}.xls", header, body.lines,
    )
    return _export_response(filename, content, 'application/vnd.ms-excel')


@router.post('/loading-sheets/zuru/draft')
def zuru_draft(db: Db, user: User, body: LoadingDraftRequest):
    return {**shipping_zuru.draft_zuru(db, user, body.factory_id, body.task_id), 'sourceFactoryId': body.factory_id}


@router.post('/loading-sheets/zuru/export')
def zuru_export(db: Db, user: User, body: GeneratedDocRequest):
    service.authorize(user, body.factory_id, 'write')
    body.check_source_factory(db)
    filename = _resolve_export_filename(
        db, body.factory_id, body.taskId, body.header, body.lines, '.xlsx',
        shipping_loading.sheet_xlsx_filename(body.header),
    )
    content = shipping_zuru.render_zuru_xlsx(body.model_dump())
    shipping_autogen.record_export(db, user, body.factory_id, body.taskId, 'so_zuru', filename, body.header, body.lines)
    return _export_response(
        filename, content, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )


@router.get('/factory-mappings')
def factory_mappings(db: Db, user: User, factory_id: str = Query(...)):
    return shipping_factories.list_mappings(db, user, factory_id)


@router.post('/factory-mappings')
def change_factory_mapping(db: Db, user: User, body: shipping_factories.Change):
    return shipping_factories.change(db, user, body)


@router.get('/factory-mappings/{mapping_id}/history')
def mapping_history(db: Db, user: User, mapping_id: str, factory_id: str = Query(...)):
    return shipping_factories.history(db, user, factory_id, mapping_id)


@router.get('/links/issues')
def link_issues(db: Db, user: User, factory_id: str = Query(...)):
    return shipping_link_trace.issues(db, user, factory_id)


@router.post('/links/issues/dismiss')
def dismiss_link_issues(db: Db, user: User, body: DismissLinkIssuesRequest):
    return shipping_link_trace.dismiss_issues(db, user, body.factory_id, body.items)


@router.get('/links/{kind}/{record_id}')
def link_trace(db: Db, user: User, kind: Literal['mail', 'schedule', 'shipment'], record_id: str,
               factory_id: str = Query(...), module: str = '', revision: str = ''):
    return shipping_link_trace.trace(db, user, factory_id, kind, record_id, module, revision)


@router.post('/links/rematch')
def rematch_links(db: Db, user: User, body: RematchRequest):
    return shipping_links.rematch(db, user, body.factory_id, body.item_id, body.schedule_id, body.revision)


@router.get('/shipments')
def shipments(db: Db, user: User, factory_id: str = Query(...)):
    return {'shipments': shipping_shipments.list_shipments(db, user, factory_id)}


@router.post('/shipments/matching-lines')
def matching_shipment_lines(db: Db, user: User, body: ShipmentMatchRequest):
    return {'matches': shipping_shipments.matching_lines(
        db, user, body.factory_id, body.customer, body.contract, body.filingCode, body.description,
        body.source.model_dump() if body.source else None,
    )}


@router.post('/shipments/remove')
def remove_shipments(db: Db, user: User, body: ShipmentRemovalRequest):
    return shipping_shipments.exclude_shipments(db, user, body.factory_id, [item.model_dump() for item in body.items])


@router.get('/shipments/{sheet_id}/lines')
def shipment_lines(db: Db, user: User, sheet_id: str, factory_id: str = Query(...),
                   revision: str | None = None, module: str | None = None):
    return {'lines': shipping_shipments.shipment_lines(db, user, factory_id, sheet_id, revision, module)}


@router.post('/shipments/{sheet_id}/confirm')
def confirm_shipment(db: Db, user: User, sheet_id: str, body: ConfirmShipmentRequest):
    return shipping_shipments.confirm_shipment(db, user, body.factory_id, sheet_id, body.module, body.revision)


@router.get('/loading-sheets')
def loading_sheets(db: Db, user: User, factory_id: str = Query(...), variant: str = Query('')):
    return {'sheets': shipping_loading.list_sheets(db, user, factory_id, variant=variant or None)}


@router.get('/loading-sheets/{sheet_id}')
def loading_sheet_detail(db: Db, user: User, sheet_id: str, factory_id: str = Query(...)):
    return shipping_loading.get_sheet(db, user, factory_id, sheet_id)


@router.get('/loading-sheets/{sheet_id}/download')
def loading_sheet_download(db: Db, user: User, sheet_id: str, factory_id: str = Query(...), browser_download: bool = False):
    filename, content = shipping_loading.download_sheet(db, user, factory_id, sheet_id)
    if browser_download:
        filename = browser_filename(factory_id, filename, shipment=True)
    media_type = (
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        if filename.lower().endswith('.xlsx')
        else 'application/vnd.ms-excel'
    )
    return _export_response(filename, content, media_type)


@router.post('/loading-sheets/{sheet_id}/open')
def loading_sheet_open(db: Db, user: User, sheet_id: str, factory_id: str = Query(...)):
    return shipping_loading.open_sheet(db, user, factory_id, sheet_id)


@router.post('/loading-sheets/{sheet_id}/preview')
def loading_sheet_preview(db: Db, user: User, sheet_id: str, factory_id: str = Query(...)):
    return shipping_loading.preview_sheet(db, user, factory_id, sheet_id)


@router.patch('/loading-sheets/{sheet_id}/header')
def loading_sheet_header_update(db: Db, user: User, sheet_id: str, body: dict, factory_id: str = Query(...)):
    return shipping_loading.update_sheet_header(db, user, factory_id, sheet_id, body)


@router.patch('/loading-sheets/{sheet_id}/filename')
def loading_sheet_rename(db: Db, user: User, sheet_id: str, body: ShippingExportRenameRequest, factory_id: str = Query(...)):
    return shipping_loading.rename_sheet(db, user, factory_id, sheet_id, body.filename)


@router.delete('/loading-sheets/{sheet_id}')
def loading_sheet_delete(db: Db, user: User, sheet_id: str, factory_id: str = Query(...), revision: str | None = None):
    return shipping_loading.delete_sheet(db, user, factory_id, sheet_id, revision=revision)


@router.post('/product-history/import')
def import_product_history(
    db: Db, user: User,
    factory_id: Annotated[str, Form()],
    customer: Annotated[str, Form()],
    files: Annotated[list[UploadFile], File()],
):
    if len(files) > MAX_FILES:
        raise HTTPException(422, f'一次最多上传 {MAX_FILES} 个文件')
    payload = [(file.filename or f'file-{index}.xlsx', _read(file)) for index, file in enumerate(files)]
    return shipping_product_history.import_files(db, user, factory_id, customer, payload)


@router.get('/product-history')
def product_history(db: Db, user: User, factory_id: str = Query(...), customer: str = Query('')):
    return {'records': shipping_product_history.list_records(db, user, factory_id, customer)}


class GenerateDocsRequest(BaseModel):
    factory_id: str
    task_id: str
    modules: list[str] = Field(default_factory=list)




@router.post('/generated-docs/generate')
def generated_docs_generate(db: Db, user: User, body: GenerateDocsRequest):
    service.authorize(user, body.factory_id, 'write')
    mapping = {
        'so': {'so_dk'},
        'truck': {'truck_buzzbee', 'truck_bulk'},
        'supplement': {'supplement'},
    }
    selected: set[str] = set()
    for module in body.modules:
        selected.update(mapping.get(module, set()))
    if not selected:
        return {'docs': []}
    return {'docs': shipping_autogen.generate_for_task(db, user, body.factory_id, body.task_id, selected)}


@router.get('/generated-docs')
def generated_docs(db: Db, user: User, factory_id: str = Query(...), module: str = Query(''),
                   include_task_id: str = Query('')):
    return {'docs': shipping_autogen.list_docs(db, user, factory_id, module, include_task_id=include_task_id)}


@router.post('/generated-docs/{doc_id}/save')
def generated_doc_save(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_autogen.save_doc(db, user, factory_id, doc_id)


@router.patch('/generated-docs/{doc_id}/header')
def generated_doc_header_update(db: Db, user: User, doc_id: str, body: dict, factory_id: str = Query(...)):
    return shipping_autogen.update_doc_header(db, user, factory_id, doc_id, body)


@router.delete('/generated-docs/{doc_id}')
def generated_doc_delete(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_autogen.delete_doc(db, user, factory_id, doc_id)


@router.post('/generated-docs/{doc_id}/open')
def generated_doc_open(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_autogen.open_doc(db, user, factory_id, doc_id)


@router.post('/generated-docs/{doc_id}/preview')
def generated_doc_preview(db: Db, user: User, doc_id: str, factory_id: str = Query(...)):
    return shipping_autogen.preview_doc(db, user, factory_id, doc_id)


@router.get('/generated-docs/{doc_id}')
def generated_doc_detail(db: Db, user: User, doc_id: str, factory_id: str = Query(...), mail_source: bool = False):
    return shipping_autogen.get_doc(db, user, factory_id, doc_id, mail_source=mail_source)


@router.patch('/generated-docs/{doc_id}')
def generated_doc_update(db: Db, user: User, doc_id: str, body: GeneratedDocRequest):
    service.authorize(user, body.factory_id, 'write')
    body.check_source_factory(db, target_id=doc_id)
    if body.taskId:
        shipping_loading.export_source_task(db, body.factory_id, body.taskId.strip().removeprefix('legacy:'))
    return shipping_autogen.update_doc(db, user, body.factory_id, doc_id, body.header, body.lines)


@router.get('/generated-docs/{doc_id}/download')
def generated_doc_download(db: Db, user: User, doc_id: str, factory_id: str = Query(...), browser_download: bool = False):
    filename, content = shipping_autogen.download(db, user, factory_id, doc_id, browser_download=browser_download)
    media = 'application/vnd.ms-excel' if filename.endswith('.xls') else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return _export_response(filename, content, media)


@router.post('/schedule-import')
def schedule_import(db: Db, user: User, factory_id: str = Query(...), history: bool = Query(False)):
    service.authorize(user, factory_id, 'write')
    return shipping_schedule_import.import_factory_schedule(db, factory_id, include_history=history)


@router.get('/code-mappings/registration')
def code_mapping_registration(user: User, factory_id: str, year: Annotated[int, Query(ge=2000, le=9999)]):
    service.authorize(user, factory_id, 'read')
    return shipping_code_mapping.registration_rows(factory_id, year)


@router.post('/code-mappings/export')
def code_mapping_export(db: Db, user: User, body: dict):
    factory_id = str(body.get('factory_id') or '')
    service.authorize(user, factory_id, 'write')
    rows = body.get('rows') if isinstance(body.get('rows'), list) else []
    if any(not isinstance(row, dict) for row in rows):
        raise HTTPException(422, '请核对货号映射明细')
    if any(item.get('sourceFactoryId') and item['sourceFactoryId'] != factory_id for item in [body, *rows]):
        raise HTTPException(409, '货号映射来源厂区不一致，请切换到原厂区导出')
    # Older rows may only have a document id. Check all ids in batches against this site's records.
    sources = list({str(row['sourceDocId']) for row in rows if row.get('sourceDocId')})
    for offset in range(0, len(sources), 500):
        batch = sources[offset:offset + 500]
        owned = db.scalars(select(ShippingGeneratedDoc.id).where(
            ShippingGeneratedDoc.factory_id == factory_id, ShippingGeneratedDoc.id.in_(batch),
        )).all()
        if len(owned) != len(batch):
            raise HTTPException(409, '货号映射的来源单据在本厂区不存在，请刷新后重试')
    filename, content = shipping_code_mapping.export_rows(factory_id, rows, str(body.get('date') or ''))
    return _export_response(filename, content, 'text/csv')


@router.post('/code-mappings/import')
async def code_mapping_import(
    user: User,
    factory_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
):
    service.authorize(user, factory_id, 'write')
    raw = await file.read()
    rows = shipping_code_mapping.parse_code_mapping_workbook(raw, file.filename or 'mapping.xlsx', factory_id=factory_id)
    for row in rows:
        row['sourceFactoryId'] = factory_id
    return {'filename': file.filename or 'mapping.xlsx', 'rows': rows, 'count': len(rows)}


@router.post('/schedule-import/preview')
def schedule_file_preview(
    user: User, factory_id: Annotated[str, Form()], file: Annotated[UploadFile, File()],
    password: Annotated[str, Form()] = '', sheet: Annotated[str, Form(max_length=128)] = '',
    header_row: Annotated[int, Form(ge=0, le=shipping_schedule_mapping.MAX_HEADER)] = 0,
    header_rows: Annotated[str, Form(max_length=50000)] = '',
):
    service.authorize(user, factory_id, 'write')
    return shipping_schedule_mapping.inspect_schedule(
        user, factory_id, file.filename or 'schedule.xlsx', _read(file),
        password=password, sheet=sheet, header_row=header_row, header_rows=header_rows,
    )


@router.get('/schedule-import/history')
def schedule_file_history(db: Db, user: User, factory_id: str = Query(...)):
    return shipping_schedule_history.list_imports(db, user, factory_id)


class ScheduleFileDeletion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    factory_id: str
    batch_id: str = Field(min_length=1, max_length=64)
    tokens: list[Annotated[str, Field(max_length=80)]] = Field(min_length=1, max_length=100000)


@router.post('/schedule-import/delete-rows')
def schedule_file_delete(db: Db, user: User, body: ScheduleFileDeletion):
    return shipping_schedule_history.delete_import_rows(db, user, **body.model_dump())


@router.post('/schedule-import/mapped')
def schedule_mapped_import(
    db: Db, user: User, factory_id: Annotated[str, Form()], file: Annotated[UploadFile, File()],
    mapping: Annotated[str, Form(min_length=1, max_length=900000)],
    password: Annotated[str, Form()] = '',
):
    service.authorize(user, factory_id, 'write')
    return shipping_schedule_file.import_schedule_workbook(
        db, user, factory_id, file.filename or 'schedule.xlsx', _read(file), password=password, mapping=mapping,
    )


@router.post('/schedule-import/file')
def schedule_file_import(
    db: Db, user: User,
    factory_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    password: Annotated[str, Form()] = '',
):
    service.authorize(user, factory_id, 'write')
    result = shipping_schedule_file.import_schedule_workbook(
        db, user, factory_id, file.filename or 'schedule.xlsx', _read(file), password=password,
    )
    for row in result.get('size_mappings', []):
        row['sourceFactoryId'] = factory_id
    return result


@router.get('/schedule/rows')
def schedule_rows(
    db: Db, user: User, factory_id: str = Query(...),
    contract_no: str | None = Query(None), product_code: str | None = Query(None),
):
    service.authorize(user, factory_id, 'read')
    return service.schedule_rows(db, user, factory_id, contract_no=contract_no, product_code=product_code)


class MailScheduleQuery(BaseModel):
    factory_id: str
    contract_no: str = ''
    bookings: list[str] = Field(default_factory=list)
    purchase_orders: list[str] = Field(default_factory=list)
    product_codes: list[str] = Field(default_factory=list)
    truck: bool = False


@router.post('/schedule/mail-candidates')
def mail_schedule_candidates(db: Db, user: User, body: MailScheduleQuery):
    return service.mail_schedule_candidates(db, user, **body.model_dump())


@router.get('/schedule-import/status')
def schedule_import_status(db: Db, user: User, factory_id: str = Query(...)):
    service.authorize(user, factory_id, 'read')
    rows = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source == 'schedule',
    )).all()
    if factory_id == 'huakang-a':
        return {'tasks': len({row['task_id'] for row in service.expand_schedule_rows(rows)})}
    return {'tasks': len(rows)}


@router.post('/tasks')
def create_task(db: Db, user: User, body: ManualTaskRequest):
    return service.create_manual_task(db, user, body.model_dump())


@router.get('/tasks')
def list_tasks(db: Db, user: User, factory_id: str = Query(...), status: str = Query(''), q: str = Query('')):
    return {'tasks': service.list_tasks(db, user, factory_id, status or None, q)}


@router.post('/tasks/{task_id}/status')
def update_status(db: Db, user: User, task_id: str, body: StatusRequest):
    return service.update_task_status(db, user, task_id, body.factory_id, body.status)


class ManualPalletRecordRequest(BaseModel):
    factory_id: str
    ship_date: str
    customer: str
    container_no: str = ''
    container_type: str = '40HQ'
    so_no: str = ''
    contract_no: str = ''
    filing_codes: str = ''
    spec: str = '标准木卡板 (1200×1000)'
    cartons: float = 0
    pallets: float = 0
    unit_price: float | None = None
    is_container: bool | None = None
    remark: str = ''
    record_type: str = 'manual'
    origin_factory_id: str = ''


class PalletBatchDeleteItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    factory_id: str = Field(alias='factoryId')
    origin_factory_id: str = Field(default='', alias='originFactoryId')
    record_type: str = Field(alias='recordType')


class PalletGroupUpdateItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    factory_id: str = Field(alias='factoryId')
    origin_factory_id: str = Field(default='', alias='originFactoryId')
    record_type: str = Field(alias='recordType')


class PalletGroupUpdateRequest(BaseModel):
    items: list[PalletGroupUpdateItem] = Field(min_length=1)
    factory_id: str
    customer: str
    spec: str
    container_count: int = 0
    total_pallets: float = 0
    unit_price: float = 0
    estimated_cost: float | None = None
    cost_overridden: bool = False


class PalletBatchDeleteRequest(BaseModel):
    items: list[PalletBatchDeleteItem] = Field(min_length=1)


class PalletRestoreExcludedRequest(BaseModel):
    factory_id: str = 'all'


@router.get('/pallet-stats')
def pallet_stats(
    db: Db,
    user: User,
    factory_id: str = Query('all'),
    year: str = Query(''),
    month: str = Query(''),
    customer: str = Query(''),
    unit_price: float | None = Query(None),
    q: str = Query(''),
):
    return shipping_pallets.build_pallet_stats(
        db,
        user,
        factory_id=factory_id,
        year=year,
        month=month,
        customer=customer,
        unit_price=unit_price,
        q=q,
    )


@router.get('/pallet-stats/export')
def pallet_stats_export(
    db: Db,
    user: User,
    factory_id: str = Query('all'),
    year: str = Query(''),
    month: str = Query(''),
    customer: str = Query(''),
    unit_price: float | None = Query(None),
    q: str = Query(''),
):
    filename, content = shipping_pallets.export_pallet_reconciliation_xlsx(
        db,
        user,
        factory_id=factory_id,
        year=year,
        month=month,
        customer=customer,
        unit_price=unit_price,
        q=q,
    )
    return _export_response(
        filename,
        content,
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )


@router.post('/pallet-stats/records')
def create_pallet_record(db: Db, user: User, body: ManualPalletRecordRequest):
    return shipping_pallets.create_manual_pallet_record(db, user, body.model_dump())


@router.post('/pallet-stats/records/batch-delete')
def batch_delete_pallet_records(db: Db, user: User, body: PalletBatchDeleteRequest):
    return shipping_pallets.batch_delete_pallet_records(
        db,
        user,
        [item.model_dump() for item in body.items],
    )


@router.put('/pallet-stats/records/{record_id}')
def update_pallet_record(db: Db, user: User, record_id: str, body: ManualPalletRecordRequest):
    return shipping_pallets.update_manual_pallet_record(db, user, record_id, body.model_dump())


@router.put('/pallet-stats/groups')
def update_pallet_group(db: Db, user: User, body: PalletGroupUpdateRequest):
    return shipping_pallets.update_pallet_group(db, user, body.model_dump())


@router.post('/pallet-stats/restore-excluded')
def restore_excluded_pallet_records(db: Db, user: User, body: PalletRestoreExcludedRequest):
    return shipping_pallets.restore_excluded_pallet_records(db, user, body.factory_id)


def _read(file: UploadFile) -> bytes:
    raw = file.file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(413, f'{file.filename} 超过 20 MB，请拆分后再上传')
    if not raw:
        raise HTTPException(422, f'{file.filename} 是空文件')
    return raw
