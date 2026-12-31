from typing import Literal
from base64 import b64encode
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pydantic import TypeAdapter, ValidationError
from urllib.parse import quote

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from app.services.customer_order_jobs import run_order_job, order_job_request

from app.api import customer_order as mapping
from app.api import indonesia_shipping as shipping
from app.db import get_db
from app.models.customer_order_ledger import OrderLedgerLine as Line, OrderLedgerSource as Source, OrderLedgerDispatch as Dispatch, OrderLedgerShipment as Shipment
from app.schemas.customer_order import CustomerOrderImportPreviewOut
from app.schemas.customer_order_ledger import RevisionIn, AmendIn, DispatchIn, ReasonIn, RestoreIn, ShipmentIn, HistorySelection, HistoryOpeningIn, CartonChangeConfirmIn
from app.services.auth import AuthContext, get_current_user, now_text
from app.services.business_authz import (
    canonical_permission_for_departments, ensure_permission_for_departments, has_permission_for_departments,
)
from app.services import customer_order_ledger as ledger
from app.services import customer_order_history as history
from app.services.customer_order_history_export import export_history_heyuan
from app.services import customer_order_schedule as schedule
from app.services import customer_order_queries as queries
from app.services.customer_order_360_workbook import organize_workbook
from app.services.customer_order_generation import normalize_ledger_source_amounts, preview_ledger_only
from app.services.customer_order_unified import apply_manual_order_fields, _recalculate_preview_row
from app.services.customer_order_zuru_native import read_uploads

router = APIRouter(prefix="/api/customer-order-ledger", tags=["customer-order-ledger"], dependencies=[Depends(order_job_request)])
FACTORIES = {"huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-c", "huakang-d"}


def valid_factory(factory_id: str) -> str:
    if factory_id not in FACTORIES:
        raise HTTPException(400, "请明确选择有效厂区")
    return factory_id


def authorize(db, user, factory_id, permission="read", recipient=None):
    valid_factory(factory_id)
    departments = ledger.RECIPIENTS[recipient] if recipient else ("sales-business",)
    ensure_permission_for_departments(db, user, "customer_order:" + permission, factory_id, departments)


def transaction(db, operation):
    try:
        result = operation()
        db.commit()
        return result
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        # Constraint / concurrent retry failures are recoverable, never a partially saved batch.
        raise HTTPException(409, "订单正在被其他操作更新或存在重复记录，请刷新核对后重试") from exc
    except Exception:
        db.rollback()
        raise


def _can_read_jp_enquiries(user, factory_id):
    # Only the new JP projection requires an explicit sales department grant
    # even when legacy factory-level checks still apply to existing orders.
    return factory_id == "huakang-b" and canonical_permission_for_departments(
        user, "customer_order:read", factory_id, ("sales-business",))


def _can_export_b(user, factory_id):
    return (not user.force_password_change and _can_read_jp_enquiries(user, factory_id)
            and canonical_permission_for_departments(user, "customer_order:export", factory_id, ("sales-business",)))


def _can_export_ledger(user, factory_id):
    return factory_id in FACTORIES - {'huakang-b'} and not user.force_password_change and all(
        canonical_permission_for_departments(user, "customer_order:" + action, factory_id, ("sales-business",))
        for action in ("read", "export"))


@router.get("/capabilities")
def capabilities(factory_id: str, recipient: Literal["pmc", "warehouse", "injection"] = "pmc",
                 db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    valid_factory(factory_id)
    from app.core.config import settings
    from app.services import cutting_orders
    result = {action: has_permission_for_departments(current_user, "customer_order:" + action, factory_id,
            ledger.RECIPIENTS[recipient] if action.startswith("inbox_") else ("sales-business",))
            for action in ("read", "write", "dispatch", "shipment_confirm", "inbox_read", "inbox_receive")}
    if factory_id == 'huakang-b':
        result['huakang_b_export'] = result['read'] and _can_export_b(current_user, factory_id)
        result['jp_enquiries'] = result['read'] and _can_read_jp_enquiries(current_user, factory_id)
    else:
        result['ledger_export'] = result['read'] and _can_export_ledger(current_user, factory_id)
    result['indonesia_schedule_import'] = result['read'] and not current_user.force_password_change and all(
        shipping.allowed(current_user, factory_id, bit) for bit in ("read", "schedules_read", "schedules_write"))
    result['cutting_dispatch_enabled'] = bool(factory_id == 'huakang-c' and result['dispatch'] and
        settings.cutting_ops_enabled and cutting_orders.schema_ready(db.connection()))
    from app.services.carton_business_changes import capable
    result['carton_change'] = capable(current_user, factory_id, recipient)
    return result


# The Huakang B master covers multiple customers. It has no single-customer
# order mapping and must never be confirmed under a synthetic ledger identity.
B_MASTER = "huakang-b-master"
B_MASTER_NAME = "华康 B 多客户统一排期（仅预览）"


@router.get("/history/customers")
def history_customers(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    if factory_id == "huakang-b":
        return {"items": [{"code": B_MASTER, "name": B_MASTER_NAME, "preview_only": True}]}
    return {"items": [{"code": code, "name": mapping.CUSTOMER_NAMES[code]}
                      for code, factories in mapping.CUSTOMER_FACTORY_OPTIONS.items() if factory_id in factories]}


def refresh_history_user(request, db):
    return get_current_user(request, db)


async def history_parse(db, user, factory, customer, upload, request, *, confirming=False):
    authorize(db, user, factory)
    master = factory == 'huakang-b' and customer == B_MASTER
    if not master:
        mapping._ensure_customer_factory(customer, factory)
    history.validate_filename(upload.filename or "")
    content = await upload.read(history.limit_mb(factory, customer) * 1024**2 + 1)
    workbook = await run_order_job(history.parse_workbook, content, factory=factory, customer=customer,
                                    include_layout=True, db=db)
    user = refresh_history_user(request, db)
    authorize(db, user, factory)
    if confirming:
        authorize(db, user, factory, "write")
        authorize(db, user, factory, "shipment_confirm")
    name = B_MASTER_NAME if master else mapping.CUSTOMER_NAMES[customer]
    parsed = history.preview(db, content, upload.filename or "", factory, customer, name, workbook=workbook,
                             customer_names=None if master else mapping.CUSTOMER_NAMES)
    if master:
        parsed["preview_only"] = True
        parsed["warnings"][0] = "多客户排期仅供核对，不会整表写入同一个客户的台账。"
    return content, parsed, user


@router.post("/huakang-b/export-heyuan")
async def export_b_ledger(request: Request, factory_id: str, customer_code: str = "",
                          view: Literal["all", "unshipped", "shipped", "cancelled", "needs_info", "enquiries"] = "all",
                          q: str = Query("", max_length=255), db: Session = Depends(get_db),
                          current_user: AuthContext = Depends(get_current_user)):
    from app.services.huakang_b_ledger_export import ledger_snapshot, export_ledger_heyuan

    def check(user):
        authorize(db, user, factory_id)
        authorize(db, user, factory_id, "export")
        if not _can_export_b(user, factory_id):
            raise HTTPException(403, "无华康 B 业务台账导出权限")

    check(current_user)
    groups = ledger_snapshot(db, customer_code=customer_code, view=view, q=q)
    result = await run_order_job(export_ledger_heyuan, groups, db=db)
    check(refresh_history_user(request, db))
    name = "华康B_订单数据台账_河源业务统一排期.xlsx"
    return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/export-heyuan")
async def export_factory_ledger(request: Request, factory_id: str, customer_code: str = "",
                          view: Literal["all", "unshipped", "shipped", "cancelled", "needs_info"] = "all",
                          q: str = Query("", max_length=255), db: Session = Depends(get_db),
                          current_user: AuthContext = Depends(get_current_user)):
    from app.services.customer_ledger_export import FACTORIES as labels, snapshot, export_factory_heyuan

    def check(user):
        authorize(db, user, factory_id)
        authorize(db, user, factory_id, "export")
        if not _can_export_ledger(user, factory_id):
            raise HTTPException(403, "无本厂业务台账导出权限")

    check(current_user)
    groups = snapshot(db, factory_id, customer_code, view, q)
    result = await run_order_job(export_factory_heyuan, factory_id, groups, db=db)
    check(refresh_history_user(request, db))
    name = labels[factory_id] + "_订单数据台账_河源业务统一排期.xlsx"
    return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/history/export-heyuan")
async def history_heyuan(request: Request, factory_id: str = Form(...), customer_code: str = Form(...),
                         schedule_file: UploadFile = File(...), db: Session = Depends(get_db),
                         current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    mapping._ensure_customer_factory(customer_code, factory_id)
    filename = (schedule_file.filename or "").replace("\\", "/").split("/")[-1]
    history.validate_filename(filename)
    content = await schedule_file.read(history.limit_mb(factory_id, customer_code) * 1024**2 + 1)
    result = await run_order_job(export_history_heyuan, content, filename, factory_id, customer_code,
                                 mapping.CUSTOMER_NAMES, db=db)
    authorize(db, refresh_history_user(request, db), factory_id)
    name = mapping.FACTORY_NAMES[factory_id] + "_" + mapping.CUSTOMER_NAMES[customer_code] + "_河源业务统一排期.xlsx"
    return Response(result, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
                             "Cache-Control": "no-store"})


@router.post("/history/preview")
async def history_preview(request: Request, factory_id: str = Form(...), customer_code: str = Form(...), schedule_file: UploadFile = File(...),
                          db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _, parsed, _ = await history_parse(db, current_user, factory_id, customer_code, schedule_file, request)
    return JSONResponse(parsed)


@router.post("/history/confirm")
async def history_confirm(request: Request, factory_id: str = Form(...), customer_code: str = Form(...), schedule_file: UploadFile = File(...),
                          fingerprint: str = Form(...), cutoff_date: date = Form(...), reason: str = Form(...),
                          selections: str = Form(...), confirmed: bool = Form(...),
                          db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "write")
    authorize(db, current_user, factory_id, "shipment_confirm")
    if customer_code == B_MASTER:
        raise HTTPException(400, "多客户排期仅供预览，请核对实际客户后分别入账")
    if not confirmed or not 4 <= len(reason.strip()) <= 500:
        raise HTTPException(400, "请确认所选订单的数量、状态及期初口径，并填写 4 至 500 字核对说明")
    if len(selections) > 150000:
        raise HTTPException(400, "单批最多选择 500 条订单")
    try:
        selected = TypeAdapter(list[HistorySelection]).validate_json(selections)
    except ValidationError as exc:
        raise HTTPException(400, "所选订单或期初走货数量格式不正确") from exc
    if not 1 <= len(selected) <= 500:
        raise HTTPException(400, "请选择 1 至 500 条订单")
    content, parsed, current_user = await history_parse(db, current_user, factory_id, customer_code, schedule_file,
                                                      request, confirming=True)
    return transaction(db, lambda: history.confirm(db, parsed=parsed, content=content, selections=selected,
        fingerprint=fingerprint, cutoff_date=cutoff_date, reason=reason.strip(), actor=ledger.actor_name(current_user)))


@router.post("/lines/{line_id}/history-opening")
def correct_history_opening(line_id: str, factory_id: str, body: HistoryOpeningIn,
                            db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "write")
    if db.scalar(select(Dispatch.id).where(Dispatch.line_id == line_id, Dispatch.factory_id == factory_id).limit(1)):
        authorize(db, current_user, factory_id, "dispatch")
    return mutate(db, current_user, factory_id, line_id, history.correct_opening, body, "shipment_confirm")


def schedule_customer_options(db, factory_id):
    options = {code: mapping.CUSTOMER_NAMES[code] for code, factories in mapping.CUSTOMER_FACTORY_OPTIONS.items()
               if factory_id in factories}
    for code, name in db.execute(select(Line.customer_code, Line.customer_name).where(Line.factory_id == factory_id).distinct()):
        options.setdefault(code, name or code)
    return [{"code": code, "name": options[code]} for code in sorted(options)]


@router.get("/schedule/customers")
def schedule_customers(factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    return {"factory_id": factory_id, "items": schedule_customer_options(db, factory_id)}


@router.get("/schedule")
def customer_schedule(factory_id: str, customer_code: str = Query(..., min_length=1, max_length=64),
                      q: str = Query("", max_length=255), date_from: date | None = None, date_to: date | None = None,
                      unshipped_page: int = Query(1, ge=1), shipped_page: int = Query(1, ge=1),
                      inspection_pending_page: int = Query(1, ge=1), completed_page: int = Query(1, ge=1),
                      cancelled_page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                      db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    names = {item["code"]: item["name"] for item in schedule_customer_options(db, factory_id)}
    if customer_code not in names:
        raise HTTPException(400, "请选择本厂区的客户")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(400, "交期开始日期不能晚于结束日期")
    return schedule.read_schedule(db, factory=factory_id, customer=customer_code, customer_name=names[customer_code],
        q=q, date_from=date_from, date_to=date_to,
        pages={"unshipped": unshipped_page, "shipped": shipped_page, "cancelled": cancelled_page,
               "inspection_pending": inspection_pending_page, "completed": completed_page}, page_size=page_size)


@router.post("/schedule/organize-360")
async def organize_360_schedule(factory_id: str, schedule_file: UploadFile = File(...),
                               db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    authorize(db, current_user, factory_id, "export")
    if factory_id != "huakang-a":
        raise HTTPException(400, "按验货日期整理仅适用于华康 A 的 360 排期")
    mapping._validate_upload(schedule_file, kind="客户排期", supported=(".xlsx",))
    name, content = await read_uploads("360", schedule_file)
    try:
        output, output_name, report, source_hash = await run_order_job(organize_workbook, name, content, db=db)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    as_of = report["as_of_date"]
    fingerprint = sha256(f"360-inspection-placement-v1|{source_hash}|{as_of}".encode()).hexdigest()
    audit = mapping._record_export_audit(db, current_user, preview={
        "factory_id": factory_id, "customer_code": "360", "schedule_file_name": name,
        "source_schedule_sha256": source_hash, "preview_schema_version": "360-inspection-placement-v1",
        "target_template": "HUAKANG_A_360_INSPECTION_PLACEMENT_V1",
    }, received_date=as_of, preview_fingerprint=fingerprint, actual_issue_keys=set(), manual_overrides=[],
       confirmation_reason=f"按已有验货日期整理排期，截至 {as_of}（上海日期）；走货记录保持不变。\n整理报告："
                           + json.dumps(report, ensure_ascii=False, separators=(",", ":")),
       output=output, file_name=output_name)
    warnings = report.get("warnings", [])
    # Keep the response header bounded; retain the full report in the audit.
    response_report = {"as_of_date": as_of, "sheets": report.get("sheets", {}),
                       "warning_count": len(warnings), "warnings": [str(w)[:100] for w in warnings[:3]]}
    return Response(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(output_name),
                             "X-Export-Audit-Id": audit.id, "Cache-Control": "no-store",
                             "X-Schedule-Organize-Report": quote(json.dumps(response_report, ensure_ascii=False, separators=(",", ":")), safe=""),
                             "X-Content-Type-Options": "nosniff"})


async def casdon_upload(db, current_user, factory_id, upload, *, exporting=False):
    authorize(db, current_user, factory_id)
    if factory_id != 'huadeng':
        raise HTTPException(400, '此工具仅用于华登 Casdon 统一排期')
    if exporting:
        authorize(db, current_user, factory_id, 'export')
    mapping._validate_upload(upload, kind='Casdon 排期', supported=('.xlsx',))
    return await read_uploads('casdon', upload)


@router.post('/schedule/casdon/preview')
async def casdon_preview(factory_id: str, schedule_file: UploadFile = File(...),
                         db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.customer_order_casdon import _casdon_preview
    name, content = await casdon_upload(db, current_user, factory_id, schedule_file)
    try:
        return await run_order_job(_casdon_preview, name, content, db=db)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/schedule/casdon/export')
async def casdon_export(factory_id: str, schedule_file: UploadFile = File(...),
                        fingerprint: str = Form(..., max_length=64), action: str = Form(..., max_length=16),
                        selections: str = Form('[]', max_length=5000), reason: str = Form('', max_length=500),
                        confirmed: bool = Form(False), db: Session = Depends(get_db),
                        current_user: AuthContext = Depends(get_current_user)):
    from app.services.customer_order_casdon import _casdon_export, fingerprint as source_fingerprint, VERSION
    name, content = await casdon_upload(db, current_user, factory_id, schedule_file, exporting=True)
    if action not in {'prepare', 'ship', 'restore'}:
        raise HTTPException(400, '不支持的整理操作')
    if action != 'prepare':
        authorize(db, current_user, factory_id, 'write')
        if not confirmed or len(reason.strip()) < 4:
            raise HTTPException(400, '请确认所选订单并填写至少4字的整理原因')
    if fingerprint != source_fingerprint(content):
        raise HTTPException(409, '源文件已变化，请重新预览')
    try:
        ids = json.loads(selections)
        output, output_name, report, source_hash = await run_order_job(
            _casdon_export, name, content, fingerprint, action, ids, db=db)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    audit = mapping._record_export_audit(db, current_user, preview={
        'factory_id': factory_id, 'customer_code': 'casdon', 'schedule_file_name': name,
        'source_schedule_sha256': source_hash, 'preview_schema_version': VERSION,
        'target_template': 'HUADENG_CASDON_WORKBOOK_V1',
    }, received_date=date.today().isoformat(), preview_fingerprint=fingerprint,
       actual_issue_keys=set(), manual_overrides=[],
       confirmation_reason=f'Casdon Excel 整理（不更改台账走货数量）：{reason.strip()}\n'
                           + json.dumps(report, ensure_ascii=False, separators=(',', ':')),
       output=output, file_name=output_name)
    warnings = report.get('warnings', [])
    summary = {'moved': len(report['moves']), 'warning_count': len(warnings), 'warnings': warnings[:3]}
    return Response(output, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(output_name),
                 'X-Export-Audit-Id': audit.id, 'Cache-Control': 'no-store',
                 'X-Casdon-Report': quote(json.dumps(summary, ensure_ascii=False), safe=''),
                 'X-Content-Type-Options': 'nosniff'})


@router.get("/lines")
def list_lines(factory_id: str, customer_code: str = "", view: Literal["all", "unshipped", "shipped", "cancelled", "needs_info"] = "all",
               jp_enquiries: Literal["exclude", "include", "only"] = "exclude",
               q: str = Query("", max_length=255), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    query = queries.statement(factory_id, customer_code=customer_code, view=view, q=q)
    if jp_enquiries != "exclude":
        from app.services.huakang_b_jp import ledger as jp
        if factory_id != jp.FACTORY or view != "all" or customer_code:
            raise HTTPException(400, "问单只在华康 B 订单台账的全部客户范围查询")
        allowed = _can_read_jp_enquiries(current_user, factory_id)
        if not allowed and jp_enquiries == "only":
            raise HTTPException(403, "无华康 B 业务问单读取权限")
        with_enquiries = allowed and inspect(db.connection()).has_table("jp_intake_exports")
        if not with_enquiries and jp_enquiries == "only":
            raise HTTPException(503, "华康 B 问单模块尚未初始化")
    else:
        with_enquiries = False
    if with_enquiries:
        total, items = jp.page(db, query, only=jp_enquiries == "only", q=q,
                               page_number=page, page_size=page_size)
    else:
        total, lines = queries.page(db, query, page_number=page, page_size=page_size)
        items = [ledger.line_out(db, item) for item in lines]
    customers = db.execute(select(Line.customer_code, Line.customer_name).where(Line.factory_id == factory_id).distinct()).all()
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "customers": [{"code": code, "name": name} for code, name in customers]}


@router.get("/lines/{line_id}")
def line_detail(line_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    line = ledger.get_line(db, factory_id, line_id)
    detail = ledger.detail(db, line)
    if _can_read_jp_enquiries(current_user, factory_id) and inspect(db.connection()).has_table("jp_intake_exports"):
        from app.services.huakang_b_jp import ledger as jp
        if original := jp.original_enquiry(db, line):
            detail["jp_enquiry"] = original
    return detail


@router.get("/sources/{source_id}")
def source_download(source_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    from app.services.carton_schedule_huakang_b import ARCHIVE_KINDS
    from app.services.carton_schedule_original import KIND as CARTON_WEEKLY_SOURCE
    source = db.scalar(select(Source).where(Source.id == source_id, Source.factory_id == factory_id,
                                            Source.kind.not_in((CARTON_WEEKLY_SOURCE, *ARCHIVE_KINDS))))
    if not source:
        raise HTTPException(404, "原件不存在")
    return Response(source.content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(source.file_name), "X-Content-Type-Options": "nosniff"})


def order_po_extensions(customer_code, factory_id):
    if customer_code == "buzzbee":
        return (".xls", ".xlsx")
    if customer_code in {"dickie", "caixing"}:
        return (".pdf",)
    return mapping._get_mapped_customer_spec(customer_code, factory_id).po_extensions


def ensure_ledger_only_supported(customer_code):
    if customer_code == "jp":
        raise HTTPException(400, "JP 请使用专用导入入口")


@router.post("/preview/{customer_code}", response_model=CustomerOrderImportPreviewOut)
async def preview_orders_without_schedule(customer_code: str, factory_id: str = Form(...), received_date: str = Form(...),
    po_files: list[UploadFile] = File(...),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    mapping._ensure_customer_factory(customer_code, factory_id)
    ensure_ledger_only_supported(customer_code)
    files = await mapping._read_po_uploads(po_files, supported=order_po_extensions(customer_code, factory_id))
    preview = await mapping.run_schedule_job(preview_ledger_only, db=db, runner=run_order_job,
        customer_code=customer_code, factory_id=factory_id, received_date=received_date, po_files=files)
    return mapping._finalize_preview(preview, received_date=received_date, current_user=current_user, factory_id=factory_id)


@router.post("/imports/{customer_code}")
async def import_orders(customer_code: str, request: Request, response: Response, factory_id: str = Form(...), received_date: str = Form(...),
    confirmed: bool = Form(...), skipped_issue_keys: str = Form("[]"), manual_overrides: str = Form("[]"),
    preview_fingerprint: str = Form(...), confirmation_reason: str = Form(""),
    schedule_item_choices: str = Form("{}", max_length=40000),
    source_kind: Literal["formal", "supplementary"] = Form("formal"),
    reconcile_line_id: str = Form(""), expected_revision: int | None = Form(None), reconciliation_reason: str = Form(""),
    po_files: list[UploadFile] = File(...), schedule_file: UploadFile | None = File(None),
    schedule_files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "write")
    authorize(db, current_user, factory_id, "read")
    factory_options = mapping._po_factory_options(customer_code, factory_id)
    if factory_options and schedule_file is None:
        raise HTTPException(400, "华康 C 的 ZURU 和 JAKKS 原生 PO 请与配套排期一同上传")
    reconcile_line = ledger.get_line(db, factory_id, reconcile_line_id) if reconcile_line_id else None
    if reconcile_line:
        if len(reconciliation_reason.strip()) < 4 or len(reconciliation_reason) > 500:
            raise HTTPException(400, "关联原因需要 4 至 500 个字")
        if db.scalar(select(Dispatch.id).where(Dispatch.line_id == reconcile_line.id).limit(1)):
            authorize(db, current_user, factory_id, "dispatch")
    if not confirmed:
        raise HTTPException(400, "请先核对预览并确认保存订单")
    keys = mapping._parse_skipped_issue_keys(skipped_issue_keys)
    overrides = mapping._parse_manual_overrides(manual_overrides)
    resolution_keys = keys | {item["issue_key"] for item in overrides}
    reason = mapping._prepare_export_confirmation(db, current_user, factory_id, resolution_keys, confirmation_reason)
    if schedule_file is None:
        ensure_ledger_only_supported(customer_code)
        if schedule_files:
            raise HTTPException(400, "附加排期需与主排期一并上传")
    else:
        mapping._validate_upload(schedule_file, kind="客户排期", supported=(".xlsx",))
    files = await mapping._read_po_uploads(po_files, supported=order_po_extensions(customer_code, factory_id))
    kwargs = dict(**factory_options, customer_code=customer_code, factory_id=factory_id, received_date=received_date, po_files=files)
    source_files = [(name, content, source_kind) for name, content in files]
    output = None
    try:
        if schedule_file is None:
            resolved = await mapping.run_schedule_job(preview_ledger_only, db=db, runner=run_order_job, **kwargs)
        else:
            schedule_name, schedule_content = await read_uploads(
                customer_code, schedule_file, schedule_files, factory_id=factory_id)
            source_files.append((schedule_name, schedule_content, "schedule"))
            kwargs.update(schedule_file_name=schedule_name, schedule_content=schedule_content)
            # The writer rebuilds the authoritative preview from these same files.
            special = customer_code in {"buzzbee", "dickie", "caixing"}
            export = mapping._export_special_batch_schedule if special else mapping._export_mapped_customer_schedule
            if reconcile_line:
                kwargs['reconciliation_target'] = {
                    'factory_id': reconcile_line.factory_id, 'customer_code': reconcile_line.customer_code,
                    'reference_no': reconcile_line.reference_no, 'product_no': reconcile_line.product_no,
                }
            output, file_name, resolved = await mapping.run_schedule_job(export, db=db, runner=run_order_job, **kwargs,
                skipped_issue_keys=resolution_keys, manual_overrides=overrides)
        preview = deepcopy(resolved)
        mapping._finalize_preview(preview, received_date=received_date, current_user=current_user, factory_id=factory_id)
        mapping._ensure_preview_fingerprint(preview, received_date, preview_fingerprint)
        actual_keys = mapping._actual_confirmed_issue_keys(preview, resolution_keys)
        mapping._actual_manual_overrides(preview, overrides)
        if schedule_file is None and overrides:
            from app.services.customer_order_prices import ACTIVE_REFERENCE, snapshot
            current = snapshot(db, factory_id, customer_code)
            if any(current[key] != preview["po_price_reference"][key] for key in ("revision", "sha256")):
                raise HTTPException(409, "客户 PO 单价参照已更新，请重新预览后再保存")
            token = ACTIVE_REFERENCE.set(current)
            try:
                apply_manual_order_fields(resolved, overrides)
                for row in resolved["rows"]:
                    _recalculate_preview_row(row)
                normalize_ledger_source_amounts(resolved)
            finally:
                ACTIVE_REFERENCE.reset(token)
    except (mapping.CustomerOrderWorkbookError, mapping.HuaxingCustomerOrderError,
            mapping.HuadengCustomerOrderError, mapping.HuakangACustomerOrderError, mapping.HuakangCCustomerOrderError) as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        item_choices = TypeAdapter(dict[str, str]).validate_json(schedule_item_choices)
    except ValidationError as exc:
        raise HTTPException(422, "ITEM 分类选择格式有误") from exc
    if item_choices and schedule_file is None:
        raise HTTPException(422, "请上传排期后再选择 ITEM 分类")
    if item_choices and (source_kind != "formal" or set(item_choices) - {r["id"] for r in resolved["rows"] if r.get("row_role") != "parent"}):
        raise HTTPException(422, "请选择当前正式 PO 的明细")
    resolved["customer_name"] = ("JAKKS" if (factory_id, customer_code) == ("huakang-c", "jakks")
                                 else mapping.CUSTOMER_NAMES.get(customer_code, customer_code))
    result = transaction(db, lambda: ledger.import_preview(db, preview=resolved,
        files=source_files,
        source_kind=source_kind, actor=ledger.actor_name(current_user), reason=reconciliation_reason.strip() if reconcile_line else reason,
        sync_buzzbee=output is not None and source_kind == "formal" and resolved.get("target_template") != "ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1",
        native_schedule=output,
        reconcile_line=reconcile_line, expected_revision=expected_revision,
        authorize_dispatch=lambda: authorize_locked_dispatch(db, current_user, factory_id),
        controls={"schedule_item_choices": item_choices, "preview_fingerprint": preview_fingerprint,
                  "confirmed_issue_keys": sorted(actual_keys), "manual_overrides": overrides, "reason": reason,
                  **({"ledger_only": True} if schedule_file is None else {})}))
    if result.get("schedule_sync") and any(r.get("document_kind") == "cancellation" or r.get("row_role") == "parent" for r in resolved["rows"]):
        result["schedule_sync"]["native_output_required"] = True

    result["warehouse_sync"] = (await mapping.sync_report(db, current_user, request, resolved, file_name, output, "GENERATED",
                                                           generation_action="LEDGER_SAVE")
                                if output is not None else None)
    if (result["warehouse_sync"] or {}).get("retry_token"):
        response.headers["Cache-Control"] = "private, no-store"
        result["warehouse_retry_file"] = {"file_name": file_name, "content_base64": b64encode(output).decode("ascii")}
    return result


def mutate(db, user, factory, line_id, action, body, permission, request=None):
    authorize(db, user, factory, permission)
    line = ledger.get_line(db, factory, line_id)
    def perform():
        from app.services import carton_ledger_corrections as cartons
        if action in (ledger.amend, ledger.cancel, ledger.restore):
            actor = cartons.lock_for_change(db, user, factory)
            current = get_current_user(request, db) if actor else user
            if current.id != user.id:
                raise HTTPException(403, "登录身份已变化，请重新核对订单")
            authorize(db, current, factory, permission)
            previous = cartons.snapshot(line)
            action(db, line, body, ledger.actor_name(current),
                   authorize_dispatch=lambda: authorize_locked_dispatch(db, current, factory))
            if actor:
                cartons.synchronize(db, actor, line, previous)
        else:
            action(db, line, body, ledger.actor_name(user))
        return ledger.line_out(db, line)
    return transaction(db, perform)


@router.post("/lines/{line_id}/amend")
def amend(request: Request, line_id: str, factory_id: str, body: AmendIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return mutate(db, current_user, factory_id, line_id, ledger.amend, body, "write", request)


def authorize_locked_dispatch(db, user, factory_id):
    # The shared denial helper commits its auth audit. Release/roll back the
    # business lock first, so a denied notification cannot partially commit it.
    if not has_permission_for_departments(user, "customer_order:dispatch", factory_id, ("sales-business",)):
        db.rollback()
    authorize(db, user, factory_id, "dispatch")


@router.post("/lines/{line_id}/cancel")
def cancel(request: Request, line_id: str, factory_id: str, body: ReasonIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return mutate(db, current_user, factory_id, line_id, ledger.cancel, body, "write", request)


@router.post("/lines/{line_id}/restore")
def restore(request: Request, line_id: str, factory_id: str, body: RestoreIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return mutate(db, current_user, factory_id, line_id, ledger.restore, body, "write", request)


class IndonesiaImportIn(RevisionIn):
    source: Literal["RRI", "RRM"]


def optional_schedule_number(value):
    try:
        numeric = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        return None
    return numeric if numeric.is_finite() and abs(numeric) < Decimal("1e18") else None


@router.post("/lines/{line_id}/indonesia-schedule")
async def import_indonesia_order(line_id: str, factory_id: str, body: IndonesiaImportIn, request: Request,
                                db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id)
    shipping.authorize_resource(current_user, factory_id, "api/schedules", "POST", "schedules_write")
    shipping.csrf_guard(request)
    line = ledger.get_line(db, factory_id, line_id)
    if line.status != "active" or line.revision != body.expected_revision:
        raise HTTPException(409, "订单已取消或已变更，请刷新订单详情后核对")
    if not line.quantity or line.quantity <= 0 or not line.data.get("received_date"):
        raise HTTPException(422, "请先补齐订单数量及接单日期")
    data = line.data
    row = dict(ledgerLineId=line.id, ledgerVersion=line.version, source=body.source,
               customer=line.customer_name, code=line.product_no, orderNo=line.reference_no,
               orderDate=data["received_date"], qty=line.quantity, importedBy=current_user.display_name,
               customerPO=data.get("po_no"), productName=data.get("product_name_zh") or data.get("product_name_en"),
               eta=data.get("requested_ship_date"), country=data.get("country"), cartons=optional_schedule_number(data.get("carton_count")),
               unitPrice=optional_schedule_number(data.get("unit_price_usd")), inspDate=data.get("planned_inspection_date"),
               version=data.get("product_version"), notes=data.get("note") or data.get("remark"))
    payload = dict(customer=line.customer_name, raw_rows=[row])
    db.rollback()
    client, response = await shipping.open_upstream(current_user, factory_id, "api/schedules/ledger-import", "POST",
        body=json.dumps(jsonable_encoder(payload), ensure_ascii=False, allow_nan=False).encode(), headers={"Content-Type": "application/json"})
    try:
        raw = await response.aread()
        if response.status_code != 200:
            message = "印尼排期服务未能导入订单"
            if response.status_code in (400, 409, 422):
                try:
                    message = json.loads(raw).get("error") or message
                except (ValueError, AttributeError):
                    pass
            raise HTTPException(response.status_code if 400 <= response.status_code < 600 else 502, message)
        return json.loads(raw)
    finally:
        await response.aclose()
        await client.aclose()


@router.post("/lines/{line_id}/dispatch")
def dispatch(line_id: str, factory_id: str, body: DispatchIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return mutate(db, current_user, factory_id, line_id, ledger.dispatch, body, "dispatch")


@router.post("/lines/{line_id}/shipments")
def ship(line_id: str, factory_id: str, body: ShipmentIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return mutate(db, current_user, factory_id, line_id, ledger.ship, body, "shipment_confirm")


@router.post("/shipments/{shipment_id}/reverse")
def reverse(shipment_id: str, factory_id: str, body: ReasonIn, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "shipment_confirm")
    shipment = db.scalar(select(Shipment).where(Shipment.id == shipment_id, Shipment.factory_id == factory_id))
    if not shipment:
        raise HTTPException(404, "走货记录不存在")
    line = ledger.get_line(db, factory_id, shipment.line_id)
    def perform():
        ledger.reverse_shipment(db, line, shipment, body, ledger.actor_name(current_user))
        return ledger.line_out(db, line)
    return transaction(db, perform)


@router.get("/inbox")
def inbox(factory_id: str, recipient: Literal["pmc", "warehouse", "injection"], page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
          db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "inbox_read", recipient)
    query = select(Dispatch).where(Dispatch.factory_id == factory_id, Dispatch.recipient == recipient)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Dispatch.created_at.desc(), Dispatch.id).offset((page - 1) * page_size).limit(page_size)).all()
    latest = dict(db.execute(select(Line.id, Line.version).where(Line.factory_id == factory_id, Line.id.in_([item.line_id for item in items]))).all())
    from app.services.carton_business_changes import capable, processing
    processed = processing(db, factory_id, list(latest)) if capable(current_user, factory_id, recipient) else {}
    def result(item):
        saved = processed.get((item.line_id, item.version))
        return ledger.dispatch_out(item) | {"latest_version": latest[item.line_id],
            "carton_processed": {key: saved[key] for key in ("processed_by", "processed_at")} if saved else None}
    return {"items": [result(item) for item in items], "total": total, "page": page, "page_size": page_size}


@router.post("/inbox/{dispatch_id}/receive")
def receive(dispatch_id: str, factory_id: str, recipient: Literal["pmc", "warehouse", "injection"],
            db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    authorize(db, current_user, factory_id, "inbox_receive", recipient)
    item = db.scalar(select(Dispatch).where(Dispatch.id == dispatch_id, Dispatch.factory_id == factory_id, Dispatch.recipient == recipient))
    if not item:
        raise HTTPException(404, "当前收件箱中没有此订单")
    def perform():
        db.execute(update(Dispatch).where(Dispatch.id == item.id, Dispatch.received_at == "").values(
            received_at=now_text(), received_by=ledger.actor_name(current_user)), execution_options={"synchronize_session": False})
        db.refresh(item)
        return ledger.dispatch_out(item) | {"latest_version": ledger.get_line(db, factory_id, item.line_id).version}
    return transaction(db, perform)


def carton_change_context(db, request, user, factory, recipient, dispatch_id):
    from app.services import carton_business_changes as changes
    from app.services.carton_special_requests import locked_actor
    valid_factory(factory)
    # Reject before taking mutable-domain locks, then recheck the fresh identity
    # and session under IAM/factory locks before touching business state.
    if not changes.capable(user, factory, recipient):
        raise HTTPException(403, "需要本厂收件箱签收及纸箱订单维护权限")
    locked_actor(db, user, factory)
    fresh_user = get_current_user(request, db)
    item, line = changes.context(db, fresh_user, factory, recipient, dispatch_id)
    return changes, fresh_user, item, line


@router.post("/inbox/{dispatch_id}/carton-change-preview")
def carton_change_preview(dispatch_id: str, factory_id: str, recipient: Literal["pmc", "warehouse", "injection"],
                          request: Request, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    try:
        changes, user, item, line = carton_change_context(db, request, current_user, factory_id, recipient, dispatch_id)
        return changes.preview(db, user, item, line)
    finally:
        db.rollback()


@router.post("/inbox/{dispatch_id}/carton-change-confirm")
def carton_change_confirm(dispatch_id: str, factory_id: str, recipient: Literal["pmc", "warehouse", "injection"],
                          body: CartonChangeConfirmIn, request: Request, db: Session = Depends(get_db),
                          current_user: AuthContext = Depends(get_current_user)):
    def perform():
        changes, user, item, line = carton_change_context(db, request, current_user, factory_id, recipient, dispatch_id)
        return changes.confirm(db, user, item, line, body)
    return transaction(db, perform)
