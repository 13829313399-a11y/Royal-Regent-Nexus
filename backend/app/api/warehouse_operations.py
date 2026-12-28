from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form, Query
from datetime import date
from urllib.parse import quote, urlsplit
from uuid import UUID
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, authorization_decision, can, get_current_user
from app.schemas.warehouse_operations import FabricStockIssue, WarehouseDocumentRequest, WarehouseLocationSave, WarehouseBulkIssue
from app.schemas.semi_master import SemiCatalogCommand, SemiLocationBatch, SemiMasterSave
from app.schemas.semi_inventory_setup import SemiCountAction, SemiCountCreate
from app.schemas.semi_closing import PeriodLock, PeriodUnlock, PeriodCutoff, PeriodAssignment
from app.services import warehouse_locations
from app.services import warehouse_operations as service
from app.services import semi_master
from app.services import semi_unfinished
from app.schemas.semi_fees import FeeCommand, TaskEstimate
from app.services import semi_fees
from app.services import semi_receipt_flow as f2
from app.services import semi_flow_reviews as f3reviews
from app.services import semi_processing_group as f3processing
from app.services import semi_late_review as f3late
from app.services import semi_opening_carry
from app.services import semi_stock_controls
from app.services import semi_closing, semi_closing_export, semi_inventory_setup, semi_queries, semi_release_import, semi_period_policy
from app.core.time import business_now
from app.schemas.fabric_inventory_setup import CountCreate, CountAction
from app.schemas.fabric_receiving import ReceiptMetadataRequest
from app.services import fabric_inventory_setup as setup
from app.services import fabric_legacy_stock
from app.services import fabric_dashboard, fabric_periods
from app.services import fabric_subcontract
from app.schemas import fabric_subcontract as subcontract_forms
from app.schemas import fabric_roll_issues as roll_issue_forms
from app.schemas import fabric_approvals as review_forms
from app.services import fabric_approvals, fabric_stock_policy
from app.services import fabric_roll_issues
from app.services import fabric_authorization
from app.api.fabric_spools import router as fabric_spool_router
from app.api.fabric_settlements import router as fabric_settlement_router
from app.api.fabric_cutover import router as fabric_cutover_router

router = APIRouter(prefix='/api/warehouse-operations', tags=['warehouse-operations'])
router.include_router(fabric_spool_router)
router.include_router(fabric_settlement_router)
router.include_router(fabric_cutover_router)
Warehouse = Literal['fabric', 'semi']


from app.schemas.fabric_issue_groups import GroupSave, GroupPreview, GroupIssue, GroupRecovery
from app.services import fabric_issue_groups


def group_access(actor, factory_id):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions['operate']:
        raise HTTPException(403, '无布料仓配套发料权限')


@router.post('/fabric/roll-issues')
def post_roll_issue(payload: roll_issue_forms.RollIssue, db: Session = Depends(get_db),
                    actor: AuthContext = Depends(get_current_user)):
    service.procurement.require_factory(payload.factory_id)
    if not fabric_roll_issues.can_operate(actor):
        raise HTTPException(403, '无布料仓选卷发料权限')
    return fabric_roll_issues.post(db, actor, payload)


@router.post('/fabric/issue-approvals/{identifier}')
def decide_roll_issue(identifier: str, payload: roll_issue_forms.Decision, db: Session = Depends(get_db),
                      actor: AuthContext = Depends(get_current_user)):
    service.procurement.require_factory(payload.factory_id)
    if not fabric_roll_issues.can_approve(actor):
        raise HTTPException(403, '无布料仓整卷超发审批权限')
    return fabric_roll_issues.decide(db, actor, identifier, payload)


@router.get('/fabric/rolls/{batch_id}')
def roll_history(batch_id: str, factory_id: str, db: Session = Depends(get_db),
                 actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无布料仓查卷权限')
    from app.services.fabric_rolls import batch_history
    with service.read_snapshot(db) as reader:
        return batch_history(reader, batch_id)


@router.post('/fabric/issue-groups')
def save_issue_group(payload: GroupSave, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    group_access(actor, payload.factory_id)
    return fabric_issue_groups.save(db, actor, payload)


@router.post('/fabric/issue-groups/preview')
def preview_issue_group(payload: GroupPreview, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    group_access(actor, payload.factory_id)
    from fastapi.responses import JSONResponse
    with service.read_snapshot(db) as reader:
        plan = fabric_issue_groups.preview(reader, actor, payload)
    return JSONResponse(plan, headers={'Cache-Control': 'no-store'})


@router.post('/fabric/issue-groups/issue')
def post_issue_group(payload: GroupIssue, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    group_access(actor, payload.factory_id)
    return fabric_issue_groups.post(db, actor, payload)


@router.post('/fabric/issue-groups/recover')
def recover_issue_group(payload: GroupRecovery, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', payload.body.factory_id)['read']:
        raise HTTPException(403, '无布料仓查询权限')
    return fabric_issue_groups.recover(db, actor, payload)


def capabilities(actor, warehouse, factory_id):
    if warehouse == 'semi' and factory_id != service.FACTORY:
        raise HTTPException(422, '半成品仓目前仅适用于华康 C，请明确选择厂区')
    service.procurement.require_factory(factory_id)
    family = 'fabric_operations' if warehouse == 'fabric' else 'semi_operations'
    result = {action: can(actor, f'{family}:{action}', factory_id, 'pmc-warehouse')
              for action in ('read', 'operate', 'quality', 'correct', 'master')}
    if warehouse == 'fabric':
        result['approve_issue'] = fabric_roll_issues.can_approve(actor)
        result['correct'] = fabric_authorization.can_correct(actor)
    else:
        # Ordinary operators may maintain the catalog without pricing rights.
        # Only an absent grant permits that fallback, never a scoped denial or disabled permission.
        maintain = result['master']
        if result['read'] and result['operate'] and not maintain:
            _, source, _, _ = authorization_decision(actor, 'semi_operations:master', factory_id, 'pmc-warehouse')
            maintain = source == 'default'
        result['manage_master'] = result['read'] and maintain
    return result


def setup_access(actor, factory_id, action='read'):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions[action]:
        raise HTTPException(403, '无布料仓本项权限，期初入账及盘点复核需要库存更正权限')
    return permissions


@router.get('/fabric/dashboard-summary')
def dashboard_summary(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user),
                      include_queue: bool = False):
    permissions = setup_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        # setup_access already enforces fabric_operations:read. History also requires purchase access.
        result = fabric_dashboard.read(reader, fabric_authorization.can_close_month(actor), include_queue=include_queue,
            include_receipt_history=can(actor, 'fabric_warehouse:read', factory_id, 'pmc-warehouse'))
        if permissions['operate'] or fabric_authorization.can_review(actor):
            entry = fabric_approvals.board(reader, actor, 'summary')
            result['approval_entry'] = {key: entry[key] for key in ('can_review', 'can_submit', 'pending')}
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/fabric/receipt-budget')
def save_receipt_budget(payload: fabric_dashboard.BudgetSave, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, 'fabric', payload.factory_id)
    if not permissions['read'] or not fabric_authorization.can_close_month(actor):
        raise HTTPException(403, '维护入库预算需要布料仓月结控制权限')
    return fabric_dashboard.save_budget(db, actor, payload)


def receipt_metadata_access(actor, factory_id):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions['correct']:
        raise HTTPException(403, '更正入库标识需要当前布料仓更正权限')


@router.get('/fabric/receipt-metadata')
def receipt_metadata(factory_id: str, receipt_id: str | None = Query(None, max_length=64),
                     batch_id: str | None = Query(None, max_length=64),
                     db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id, 'operate')
    from app.services.fabric_receipt_metadata import preview
    with service.read_snapshot(db) as reader:
        return preview(reader, receipt_id, batch_id)


@router.post('/fabric/receipt-metadata')
def correct_receipt_metadata(payload: ReceiptMetadataRequest, db: Session = Depends(get_db),
                             actor: AuthContext = Depends(get_current_user)):
    receipt_metadata_access(actor, payload.factory_id)
    return fabric_approvals.post(db, actor, 'METADATA', payload.batch_id or payload.receipt_id, payload, submit=False)


@router.get('/fabric/approvals')
def fabric_approval_list(factory_id: str, mode: Literal['review', 'mine', 'audit'] = 'mine',
                         db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id, 'operate' if mode == 'mine' else 'read')
    if mode == 'review' and not fabric_authorization.can_review(actor):
        raise HTTPException(403, '无本仓审批权限')
    with service.read_snapshot(db) as reader:
        return fabric_approvals.board(reader, actor, mode)


@router.post('/fabric/approvals')
def request_fabric_approval(payload: review_forms.Proposal, db: Session = Depends(get_db),
                            actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate' if payload.mode == 'SUBMIT' else 'correct')
    command = fabric_approvals.validate_command(payload.source, payload.target_id, payload.command)
    return fabric_approvals.post(db, actor, payload.source, payload.target_id, command, submit=payload.mode == 'SUBMIT')


@router.post('/fabric/approvals/{identifier}/decision')
def decide_fabric_approval(identifier: str, payload: roll_issue_forms.Decision, db: Session = Depends(get_db),
                           actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id)
    if not fabric_authorization.can_review(actor):
        raise HTTPException(403, '无本仓审批权限')
    return fabric_approvals.decide(db, actor, identifier, payload)


@router.get('/fabric/stock-policy/{batch_id}')
def stock_policy(batch_id: str, factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = setup_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        stock, entries = service.projection(reader, 'fabric')
        return {**fabric_stock_policy.details(reader, stock, batch_id, entries), 'revision': fabric_roll_issues.revision(entries),
                'can_operate': permissions['operate'], 'can_correct': permissions['correct']}


def month_control_access(actor, factory_id):
    setup_access(actor, factory_id)
    if not fabric_authorization.can_close_month(actor):
        raise HTTPException(403, '无布料仓月结控制权限')


@router.post('/fabric/monthly/lock-review')
def month_lock_review(payload: fabric_periods.LockReviewQuery, db: Session = Depends(get_db),
                      actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_month_close import read
    month_control_access(actor, payload.factory_id)
    with service.read_snapshot(db) as reader:
        snapshot = read(reader, payload.month, can_manage=True, since=payload.position)
        review = snapshot.get('lock_review')
        vouchers = review.pop('vouchers', []) if review else []
        return JSONResponse(dict(period=snapshot['period'], review=review, vouchers=vouchers,
                                 pricing_gaps=snapshot['pricing_gaps'],
                                 future=payload.month > business_now().date().isoformat()[:7]),
                            headers={'Cache-Control': 'no-store'})


@router.post('/fabric/monthly/cutoff-preview')
def month_cutoff_preview(payload: fabric_periods.Parameters, db: Session = Depends(get_db),
                         actor: AuthContext = Depends(get_current_user)):
    month_control_access(actor, payload.factory_id)
    with service.read_snapshot(db) as reader:
        from app.services.fabric_month_close import with_link
        preview = fabric_periods.preview(reader, payload)
        return {**preview, 'affected': [with_link(row) for row in preview['affected']]}


@router.post('/fabric/monthly/cutoff')
def month_cutoff(payload: fabric_periods.Parameters, db: Session = Depends(get_db),
                 actor: AuthContext = Depends(get_current_user)):
    month_control_access(actor, payload.factory_id)
    return fabric_periods.write(db, actor, payload, 'SETTINGS')


@router.get('/fabric/receipt-accounting-month')
def receipt_accounting_month(factory_id: str, day: date, db: Session = Depends(get_db),
                             actor: AuthContext = Depends(get_current_user)):
    if not (capabilities(actor, 'fabric', factory_id)['read']
            or can(actor, 'fabric_warehouse:read', factory_id, 'pmc-warehouse')):
        raise HTTPException(403, '无布料仓收料查询权限')
    periods = fabric_periods.load(db)
    return dict(accounting_month=periods.date_month(day.isoformat(), 'RECEIPT'))


@router.get('/fabric/month-close')
def month_close(factory_id: str, month: str = Query(pattern=fabric_periods.MONTH),
                view: Literal['summary', 'customer', 'status', 'supplier', 'pending', 'history'] = 'summary',
                customer: str | None = Query(None, max_length=128), currency: str | None = Query(None, max_length=8),
                supplier: str = Query('', max_length=128), from_date: date | None = None, to_date: date | None = None,
                page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
                db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_month_close import read
    setup_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        result = read(reader, month, view=view, customer=customer, currency=currency, supplier=supplier, start=from_date,
                      end=to_date, page=page, size=size, can_manage=fabric_authorization.can_close_month(actor))
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/fabric/month-close/export')
def month_close_export(request: Request, factory_id: str, month: str = Query(pattern=fabric_periods.MONTH),
                       supplier: str = Query('', max_length=128), from_date: date | None = None,
                       to_date: date | None = None, include_pending: bool = False,
                       db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_month_close import export_pack, read
    setup_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        data = read(reader, month, supplier=supplier, start=from_date, end=to_date, export=True)
    # A local frontend proxy can forward the API Host rather than the browser host.
    origin = str(request.base_url).rstrip('/')
    try:
        referrer = urlsplit(request.headers.get('referer', ''))
        if referrer.scheme in {'http', 'https'} and referrer.hostname and not referrer.username:
            origin = f'{referrer.scheme}://{referrer.netloc}'
    except ValueError:
        pass
    filename = quote(f'布料仓 {month} 月底交账表.zip')
    return Response(export_pack(data, origin, include_pending), media_type='application/zip',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{filename}", 'Cache-Control': 'no-store'})


@router.get('/fabric/month-close/archive')
def month_close_archive(factory_id: str, month: str = Query(pattern=fabric_periods.MONTH),
                        revision: int = Query(ge=1, le=2147483647), db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_month_archives import download
    setup_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        content = download(reader, month, revision)
    filename = quote(f'布料仓 {month} 锁月原版 v{revision}.zip')
    return Response(content, media_type='application/zip',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{filename}", 'Cache-Control': 'no-store'})


@router.get('/fabric/monthly/requests/{request_id}')
def month_request_status(request_id: UUID, factory_id: str, db: Session = Depends(get_db),
                         actor: AuthContext = Depends(get_current_user)):
    month_control_access(actor, factory_id)
    return JSONResponse({'committed': fabric_periods.request_committed(db, actor, request_id)},
                        headers={'Cache-Control': 'no-store'})


@router.post('/fabric/monthly/{action}')
def month_control(action: Literal['lock', 'unlock'], payload: fabric_periods.PeriodCommand,
                  db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    month_control_access(actor, payload.factory_id)
    return fabric_periods.write(db, actor, payload, action.upper())


@router.delete('/fabric/documents/{identifier}')
def deny_delete_fabric_document(identifier: str, actor: AuthContext = Depends(get_current_user)):
    raise HTTPException(403, '仓库原始凭证永久保留，请从原单办理整笔冲销')


def processor_access(actor, factory_id):
    service.procurement.require_factory(factory_id)
    return fabric_authorization.can_manage(actor)


@router.get('/fabric/subcontract')
def subcontract_workspace(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms = setup_access(actor, factory_id)
    return {**fabric_subcontract.workspace(db), 'can_operate': perms['operate'], 'can_correct': perms['correct'],
            'can_confirm_settlement': fabric_authorization.can_confirm_settlement(actor),
            'can_manage': processor_access(actor, factory_id), 'can_approve_loss': fabric_roll_issues.can_approve(actor)}


@router.post('/fabric/subcontract/processors')
def subcontract_processor(payload: subcontract_forms.Processor, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    service.procurement.require_factory(payload.factory_id)
    if not processor_access(actor, payload.factory_id):
        raise HTTPException(403, '无布料仓加工厂资料维护权限')
    return fabric_subcontract.execute(db, actor, payload)


@router.get('/fabric/subcontract/processors')
def subcontract_processor_catalog(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    service.procurement.require_factory(factory_id)
    if not can(actor, 'fabric_warehouse:read', factory_id, 'pmc-warehouse'):
        raise HTTPException(403, '无布料仓基础资料查询权限')
    return {**fabric_subcontract.processor_catalog(db), 'can_manage': processor_access(actor, factory_id)}


@router.post('/fabric/subcontract/quotes')
def subcontract_quote(payload: subcontract_forms.Quote, db: Session = Depends(get_db),
                      actor: AuthContext = Depends(get_current_user)):
    if not processor_access(actor, payload.factory_id):
        raise HTTPException(403, '无布料仓加工厂报价维护权限')
    return fabric_subcontract.execute(db, actor, payload)


@router.post('/fabric/subcontract/orders/preview')
def subcontract_preview(payload: subcontract_forms.Order, db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    with service.read_snapshot(db) as reader:
        return fabric_subcontract.preview_order(reader, actor, payload)


@router.post('/fabric/subcontract/orders/{order_id}/price')
def subcontract_supplement(order_id: str, payload: subcontract_forms.SupplementPrice,
                           db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    return fabric_subcontract.execute(db, actor, payload, order_id)


@router.post('/fabric/subcontract/orders')
def subcontract_order(payload: subcontract_forms.Order, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    return fabric_subcontract.execute(db, actor, payload)


@router.post('/fabric/subcontract/orders/{order_id}/actions')
def subcontract_action(order_id: str, payload: subcontract_forms.Action, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'correct' if payload.kind == 'VOID' else 'operate')
    if payload.kind == 'VOID':
        return fabric_approvals.post(db, actor, 'SUBCONTRACT', order_id, payload, submit=False)
    return fabric_subcontract.execute(db, actor, payload, order_id)


@router.post('/fabric/subcontract/orders/{order_id}/loss-approvals/{approval_id}')
def subcontract_loss_decision(order_id: str, approval_id: str, payload: roll_issue_forms.Decision,
                              db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    if not fabric_roll_issues.can_approve(actor):
        raise HTTPException(403, '无布料仓损耗结案审批权限')
    return fabric_subcontract.approve_loss(db, actor, order_id, approval_id, payload)


@router.get('/fabric/subcontract/export')
def subcontract_export(factory_id: str, processor_id: str = Query('', max_length=64),
                       month: str = Query('', max_length=7), date_from: date | None = None, date_to: date | None = None,
                       db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id)
    from app.services import fabric_subcontract_report as report
    start, end = report.period(month, date_from, date_to)
    with service.read_snapshot(db) as reader:
        content = report.export(reader, processor_id, start, end)
    filename = quote(f'加工厂收发数量汇总表-{start}-{end}.xlsx')
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':f"attachment; filename*=UTF-8''{filename}", 'Cache-Control':'no-store'})


@router.post('/fabric/legacy-stock/preview')
def legacy_stock_preview(factory_id: str = Form(...), file: UploadFile = File(...),
                         db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无布料仓收发查询权限，无法预检旧库存表')
    from fastapi.responses import JSONResponse
    return JSONResponse(fabric_legacy_stock.preview(db, file.filename or '', file.file.read(fabric_legacy_stock.MAX_BYTES + 1)),
                        headers={'Cache-Control': 'no-store'})


@router.get('/fabric/inventory-setup')
def inventory_setup(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = setup_access(actor, factory_id)
    from fastapi.responses import JSONResponse
    return JSONResponse({**setup.workspace(db), 'permissions':permissions}, headers={'Cache-Control':'no-store'})


@router.get('/fabric/inventory-setup/template')
def opening_template(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id)
    service.ensure_schema(db)
    return Response(setup.template(db), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition':'attachment; filename="fabric-opening-inventory.xlsx"','Cache-Control':'no-store'})


@router.post('/fabric/inventory-setup/preview')
def opening_preview(factory_id: str = Form(...), cutoff: date = Form(...), source_no: str = Form(..., max_length=128), file: UploadFile = File(...),
                    db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id, 'correct')
    return setup.opening_preview(db, actor, file.filename or '', file.file.read(setup.MAX_BYTES+1), cutoff, source_no)


@router.post('/fabric/inventory-setup/import')
def opening_import(factory_id: str = Form(...), cutoff: date = Form(...), source_no: str = Form(..., max_length=128), file: UploadFile = File(...),
                   request_id: UUID = Form(...), token: str = Form(..., min_length=64, max_length=64), confirmed: bool = Form(False),
                   db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, factory_id, 'correct')
    return setup.apply_opening(db, actor, file.filename or '', file.file.read(setup.MAX_BYTES+1), cutoff, source_no, request_id, token, confirmed)


@router.post('/fabric/inventory-setup/counts')
def create_count(payload: CountCreate, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    return setup.create_count(db, actor, payload)


@router.post('/fabric/inventory-setup/counts/{identifier}/submit')
def submit_count(identifier: str, payload: CountAction, db: Session = Depends(get_db),
                 actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    return fabric_approvals.post(db, actor, 'COUNT', identifier, payload, submit=True, auto_count=True)


@router.post('/fabric/inventory-setup/counts/{identifier}')
def act_count(identifier: str, payload: CountAction, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'correct' if payload.action in {'POST', 'REVIEW', 'HANDOVER'} else 'operate')
    if payload.action == 'POST':
        return fabric_approvals.post(db, actor, 'COUNT', identifier, payload, submit=False)
    return setup.act_count(db, actor, identifier, payload)


def quantity_monthly(db, actor, factory_id, month, direction, channel, party_key, search='', unit='', date_order='DESC',
                     *, source=''):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无布料仓月度数量查询权限')
    from app.services.fabric_quantity_monthly import report
    with service.read_snapshot(db) as reader:
        return report(reader, month, direction, channel, party_key, search, unit, date_order, source=source,
                      include_purchase_price=can(actor, 'fabric_warehouse:read', factory_id, 'pmc-warehouse'))


@router.get('/fabric/monthly')
def monthly(factory_id: str, month: str, direction: str = '', channel: str = '', party_key: str = '',
            search: str = '', unit: str = '', date_order: str = 'DESC', source: str = '',
            db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from fastapi.responses import JSONResponse
    result = quantity_monthly(db, actor, factory_id, month, direction, channel, party_key, search, unit, date_order,
                              source=source)
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/fabric/monthly/export')
def export_monthly(factory_id: str, month: str, direction: str = '', channel: str = '', party_key: str = '',
                   search: str = '', unit: str = '', date_order: str = 'DESC', source: str = '',
                   version: str = '', db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_quantity_monthly import export_xlsx
    result = quantity_monthly(db, actor, factory_id, month, direction, channel, party_key, search, unit, date_order,
                              source=source)
    if version and version != result['version']:
        raise HTTPException(409, '收发记录已变化，请刷新月度汇总后再导出')
    return Response(export_xlsx(result), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Cache-Control': 'no-store', 'Content-Disposition': f'attachment; filename="fabric-{month}-quantities.xlsx"'})


@router.get('/fabric/customer-names')
def fabric_customer_names(factory_id: str, search: str = Query('', max_length=255),
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read'] and not can(actor, 'fabric_warehouse:receive', factory_id, 'pmc-warehouse'):
        raise HTTPException(403, '无布料仓客户名称查询权限')
    from app.services.fabric_customer_inventory import suggestions
    with service.read_snapshot(db) as reader:
        return {'items': suggestions(reader, search)}


@router.get('/fabric/customer-inventory')
def fabric_customer_inventory(factory_id: str, through: date | None = None, customer: str | None = Query(None, max_length=255),
                              search: str = Query('', max_length=255), warehouse: str = Query('', max_length=128),
                              location_key: str = Query('', max_length=260), currency: str | None = Query(None, max_length=16),
                              export: bool = False, version: str = Query('', max_length=64),
                              db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无布料仓客户库存查询权限')
    if through and through > business_now().date():
        raise HTTPException(422, '库存截止日期不能晚于今天')
    from fastapi.responses import JSONResponse
    from app.services.fabric_customer_inventory import export_xlsx, report
    with service.read_snapshot(db) as reader:
        result = report(reader, through=through.isoformat() if through else None, customer=customer,
                        search=search, warehouse=warehouse, location_key=location_key, currency=currency)
    headers = {'Cache-Control': 'no-store'}
    if not export:
        return JSONResponse(result, headers=headers)
    if version and version != result['version']:
        raise HTTPException(409, '客户库存已变化，请刷新后重新导出')
    headers['Content-Disposition'] = 'attachment; filename="fabric-customer-inventory.xlsx"'
    return Response(export_xlsx(result), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers=headers)


@router.get('/fabric/order-summary')
def order_summary(factory_id: str, date_from: str = '', date_to: str = '', search: str = '', supplier: str = '',
                  db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read'] or not can(actor, 'fabric_warehouse:read', factory_id, 'pmc-warehouse'):
        raise HTTPException(403, '无布料仓订单收发查询权限')
    from fastapi.responses import JSONResponse
    from app.services.fabric_order_summary import report
    with service.read_snapshot(db) as reader:
        result = report(reader, date_from, date_to, search, supplier)
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/fabric/return-limit')
def return_limit(factory_id: str, issue_id: str, day: date,
                 db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无布料仓收发查询权限')
    with service.read_snapshot(db) as reader:
        service.ensure_schema(reader)
        _, entries = service.projection(reader, 'fabric')
        limit = service.warehouse_return_limits(reader, entries, day, issue_id).get(issue_id)
    if limit is None:
        raise HTTPException(404, '原裁床发料单不存在或已冲销')
    return limit


@router.get('/fabric/pending-requests')
def pending_requests(factory_id: str, source: Literal['ALL', 'REQUEST', 'HANDOVER'] = 'ALL',
                     page: int = Query(1, ge=1), db: Session = Depends(get_db),
                     actor: AuthContext = Depends(get_current_user), include_queue: bool = False):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无当前仓库收发查询权限')
    from app.services.fabric_pending_requests import summary
    with service.read_snapshot(db) as reader:
        return JSONResponse(summary(reader, source, page, include_queue=include_queue), headers={'Cache-Control': 'no-store'})


@router.get('/{warehouse}')
def workspace(warehouse: Warehouse, factory_id: str, response: Response, include_cutting_returns: bool = False, include_order_progress: bool = False,
              correction_id: str | None = Query(default=None, min_length=1, max_length=64),
              db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, factory_id)
    if not permissions['read']:
        raise HTTPException(403, '无当前仓库收发查询权限')
    if correction_id and (warehouse != 'fabric' or not permissions['operate']):
        raise HTTPException(403, '无布料仓冲销核对权限')
    if warehouse == 'semi' or include_cutting_returns or correction_id:
        with service.read_snapshot(db) as reader:
            data = service.workspace(reader, warehouse, include_cutting_returns=include_cutting_returns,
                                     include_order_progress=include_order_progress, correction_id=correction_id,
                                     semi_permissions=permissions if warehouse == 'semi' else None)
            if warehouse == 'semi':
                data['master_records'] = semi_master.catalog(reader)
        if warehouse == 'semi':
            if not (permissions['master'] or permissions['correct']):
                for row in data['documents']:
                    _f2_hide_prices(row)
            return JSONResponse({**data, 'permissions': permissions}, headers={'Cache-Control': 'no-store'})
        if correction_id:
            response.headers['Cache-Control'] = 'no-store'
        return {**data, 'permissions': permissions}
    return {**service.workspace(db, warehouse, include_cutting_returns=include_cutting_returns,
                                include_order_progress=include_order_progress), 'permissions': permissions}


@router.post('/{warehouse}/documents')
def post(warehouse: Warehouse, payload: WarehouseDocumentRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    correction_kinds = {'CORRECTION', 'LOCATION_BIND'} | semi_stock_controls.KINDS
    if warehouse == 'semi':
        correction_kinds = correction_kinds | {'TASK_CLOSE','REWORK_CLOSE','REQUEST_CLOSE','TASK'}
    action = 'quality' if payload.kind == 'QUALITY' else 'correct' if payload.kind in correction_kinds else 'operate'
    if not permissions['read'] or not permissions[action]:
        raise HTTPException(403, '无当前仓库本项操作权限')
    if warehouse == 'fabric' and payload.kind == 'CORRECTION':
        return fabric_approvals.post(db, actor, 'MOVEMENT', payload.original_id, payload, submit=False)
    return service.post(db, actor, warehouse, payload)


@router.post('/fabric/issues/by-batch')
def fabric_issue_batches(payload: FabricStockIssue, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, 'fabric', payload.factory_id)
    if not permissions['read'] or not permissions['operate']:
        raise HTTPException(403, '无当前仓库出库权限')
    from app.services import fabric_stock_issue
    return fabric_stock_issue.save(db, actor, payload)


@router.post('/fabric/issues/by-batch/recover')
def recover_fabric_issue_batches(payload: FabricStockIssue, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, 'fabric', payload.factory_id)
    if not permissions['read']:
        raise HTTPException(403, '无当前仓库查询权限')
    from app.services import fabric_stock_issue
    return fabric_stock_issue.save(db, actor, payload, recover=True, can_operate=permissions['operate'])


@router.post('/{warehouse}/issues/bulk')
def bulk_issue(warehouse: Warehouse, payload: WarehouseBulkIssue, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    if not permissions['read'] or not permissions['operate']:
        raise HTTPException(403, '无当前仓库出库权限')
    return service.bulk_issue(db, actor, warehouse, payload)


@router.post('/{warehouse}/documents/recover')
def recover(warehouse: Warehouse, payload: WarehouseDocumentRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    # Recovery cannot post stock. Read access plus the original actor/content hash
    # lets a user resolve their uncertain command after write permission is revoked.
    if not permissions['read']:
        raise HTTPException(403, '无当前仓库查询权限')
    return service.recover(db, actor, warehouse, payload)


@router.post('/semi/locations')
def save_location(payload: WarehouseLocationSave, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return warehouse_locations.save_semi(db, actor, payload)


def semi_master_access(actor, factory_id, *, write=False):
    permissions = capabilities(actor, 'semi', factory_id)
    if not permissions['read'] or (write and not permissions['manage_master']):
        raise HTTPException(403, '无半成品仓基础资料' + ('维护' if write else '查询') + '权限')
    return permissions['manage_master']


@router.get('/semi/master')
def list_semi_master(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    can_manage = semi_master_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        records,places=semi_master.catalog_impact(reader,semi_master.catalog(reader),warehouse_locations.catalog(reader,'semi'))
        return {'records':records,'locations':places,'can_manage':can_manage}


@router.get('/semi/master/unit-name')
def semi_unit_name(name: str = Query(..., min_length=1, max_length=32),
                   unit_id: str = Query(..., min_length=1, max_length=64),
                   factory_id: str = Query(...),
                   db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, factory_id, write=True)
    with service.read_snapshot(db) as reader:
        records = [r for r in semi_master.catalog(reader) if r['kind'] == 'UNIT']
        original = next((r for r in records if r['id'] == unit_id), None)
        if not original:
            raise HTTPException(404, '未找到原计量单位，请刷新')
        if any(semi_master.norm(name) in semi_master.unit_names(r) for r in records if r['id'] != unit_id):
            return {'issue': '已有单位使用这个名称、旧称或编码，请在原资料维护。'}
        return {'issue': '' if semi_master.can_correct_unit(original, name) else
                '此名称无法核实为同一计量单位。更正错字或同义名称时请保留计量含义，换算请另建单位。'}


@router.post('/semi/master')
def save_semi_master(payload: SemiMasterSave, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return semi_master.save(db, actor, payload)


@router.post('/semi/master/process-states/presets')
def seed_semi_process_states(payload: SemiCatalogCommand, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return semi_master.create_presets(db, actor, payload)


@router.post('/semi/locations/bulk/preview')
def preview_semi_locations(payload: SemiLocationBatch, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    with service.read_snapshot(db) as reader:
        return warehouse_locations.semi_location_plan(reader, payload)


@router.post('/semi/locations/bulk')
def save_semi_locations(payload: SemiLocationBatch, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return warehouse_locations.save_semi_batch(db, actor, payload)


def semi_access(actor, factory_id, *, write=False):
    perms = capabilities(actor, 'semi', factory_id)
    if not perms['read'] or (write and not perms['operate']):
        raise HTTPException(403, '无半成品仓收发' + ('操作' if write else '查询') + '权限')
    return perms


@router.get('/semi/correction-check')
def semi_correction_check(factory_id: str, business_date: date, original_id: str = Query(..., min_length=1, max_length=64),
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services import semi_corrections
    perms = semi_access(actor, factory_id)
    if not (perms['correct'] or perms['operate']):
        raise HTTPException(403, '当前账号没有冲销或申请冲销权限')
    with service.read_snapshot(db) as reader:
        return semi_corrections.preview(reader, original_id, business_date, perms)


@router.get('/semi/documents')
def semi_documents(factory_id: str, view: Literal['activity', 'movements'] = 'activity',
                   kind: str = Query('', max_length=32), actor: str = Query('', max_length=128),
                   state: Literal['', 'ACTIVE', 'REVERSED'] = '', date_from: date | None = None,
                   date_to: date | None = None, search: str = Query('', max_length=128),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), focus: bool = False,
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    perms = semi_access(user, factory_id)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, '开始日期不能晚于结束日期')
    with service.read_snapshot(db) as reader:
        result = semi_queries.page(reader, view, kind, actor, state, str(date_from or ''), str(date_to or ''),
                                   search, page, page_size, focus=focus, viewer_id=user.id, permissions=perms)
    if not (perms['master'] or perms['correct']):
        for r in result['rows']+result['related']:
            _f2_hide_prices(r)
    return {**result, 'permissions': perms}


@router.get('/semi/document-reference')
def semi_document_reference(factory_id: str, sequence: int = Query(..., ge=1),
                            kind: str = Query(..., max_length=32), day: date = Query(...),
                            db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.models.warehouse_operations import WarehouseOperation
    semi_access(actor, factory_id)
    if kind not in semi_queries.MOVEMENTS | {'TASK', 'TASK_CLOSE', 'PROCESS_ARRIVAL', 'SEMI_RELEASE'}:
        raise HTTPException(404, '原凭证不可查看')
    with service.read_snapshot(db) as reader:
        row = reader.scalar(select(WarehouseOperation).where(
            WarehouseOperation.factory_id == factory_id, WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.sequence == sequence, WarehouseOperation.kind == kind,
            WarehouseOperation.business_date == day.isoformat()))
        if not row:
            raise HTTPException(404, '原凭证不可查看')
        return JSONResponse({'id': row.id}, headers={'Cache-Control':'no-store'})


@router.get('/semi/documents/export')
def semi_movement_export(factory_id:str, kind:str=Query('',max_length=32), actor:str=Query('',max_length=128),
                         state:Literal['','ACTIVE','REVERSED']='', date_from:date|None=None,date_to:date|None=None,
                         search:str=Query('',max_length=128),version:int=Query(...,ge=0),
                         db:Session=Depends(get_db),user:AuthContext=Depends(get_current_user)):
    semi_access(user,factory_id)
    if date_from and date_to and date_from>date_to:
        raise HTTPException(422,'开始日期不能晚于结束日期')
    from io import BytesIO
    from decimal import Decimal
    from openpyxl import Workbook
    with service.read_snapshot(db) as reader:
        report=semi_queries.page(reader,'movements',kind,actor,state,str(date_from or ''),str(date_to or ''),search,1,None)
    if report['revision']!=version:
        raise HTTPException(409,'收发记录已变化，请刷新后导出')
    wb=Workbook()
    ws=wb.active
    ws.title='收发记录'
    labels={'RECEIPT':'入库','ISSUE':'领料出库','RETURN':'退料入库','TRANSFER':'调仓','CORRECTION':'冲销','PROCESS_SEND':'加工发出',
            'PROCESS_RETURN':'加工回货','PROCESS_LATE_RETURN':'结案后补回（不追加费用）','PACK_SEND':'包装发出','PACK_RECEIVE':'包装签收','DEFECT_RETURN':'不良退回',
            'REWORK_SEND':'送修发出','REWORK_RETURN':'返修回仓','DEFECT_TO_NORMAL':'不良转正常','DEFECT_SCRAP':'不良核损',
            'OPENING':'期初库存','STOCKTAKE':'盘点调整'}
    # Keep the actual paper reference distinct from system identifiers; never fabricate a voucher.
    refs={r['id']:r for r in report['related']+report['rows']}
    ws.append(['业务日','登记时间','原业务','来源凭证','来源行','产品编码','产品名称','加工状态','原单位','动作量','库存影响','转出 / 原仓位','转入 / 入库仓位','冲销状态','经办人','对方 / 去向','原申请或原业务凭证','原行号','原单系统标识','配套组标识','本行系统标识','登记序','原批来源凭证','生产单号','转出量','转入量','前道原报量','本次实点差','收货来源','收货分类','来单部门','同趟标识','原申请来单部门','部位','原表月份（有据）','自然月','系统核算期','生效截账日'])
    approval=[]
    pack_notes=[]
    for row in report['rows']:
        d=row['data']
        reverse=row['kind']=='CORRECTION'
        original=refs.get(d.get('original_id'),{}) if reverse else row
        data=original.get('data') or d
        snap=original.get('batch_snapshot') or row.get('batch_snapshot') or {}
        action=data.get('kind') if reverse and original else d.get('reversed_kind') if reverse else row['kind']
        action=action or d.get('reversed_kind') or row['kind']
        q=Decimal(d.get('quantity') or '0')
        direction=-1 if reverse else 1
        if action in ('TRANSFER','PACK_RECEIVE','DEFECT_TO_NORMAL'):
            effect=Decimal(0)
        elif action in ('RECEIPT','PROCESS_RETURN','PROCESS_LATE_RETURN','RETURN','DEFECT_RETURN','REWORK_RETURN','OPENING'):
            effect=q*direction
        elif action in ('ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP'):
            effect=-q*direction
        elif action=='STOCKTAKE':
            effect=q*direction
        else:
            effect=None
        outgoing=action in ('ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP','TRANSFER','DEFECT_TO_NORMAL')
        incoming=action in ('RECEIPT','PROCESS_RETURN','PROCESS_LATE_RETURN','RETURN','DEFECT_RETURN','REWORK_RETURN','OPENING','TRANSFER','DEFECT_TO_NORMAL')
        src=(snap.get('location_label') or snap.get('location') or data.get('location','')) if outgoing else ''
        dest=data.get('location','') if incoming else ''
        # A stocktake is an adjustment at the counted batch's original bin, not a transfer.
        if action=='STOCKTAKE':
            src=snap.get('location_label') or snap.get('location') or data.get('location','')
        if reverse:
            src,dest=dest,src
        associated=refs.get(data.get('original_id') or data.get('task_id') or (data.get('batch_id') if action=='DEFECT_SCRAP' else ''),{})
        assocdata=associated.get('data',{})
        paper=data.get('source_no','')
        line=data.get('source_line','')
        if reverse:
            assocdata=data
            associated=original
            paper=d.get('source_no','')
            line=d.get('source_line','')
        ws.append([row['business_date'],row['occurred_at'],('冲销 / ' if reverse else '')+labels.get(action,action),
            paper,line,d.get('item_code') or data.get('item_code') or snap.get('item_code',''),d.get('item_name') or snap.get('item_name',''),
            d.get('process_state') or snap.get('process_state',''),d.get('unit') or snap.get('unit',''),q*direction,effect,src,dest,
            '已冲销' if row.get('reversed') else '反向冲销' if reverse else '有效',row['actor_name'],
            ('' if action=='STOCKTAKE' else data.get('counterparty','')),assocdata.get('source_no',''),assocdata.get('source_line',''),
            associated.get('id') or data.get('original_id') or data.get('task_id',''),data.get('bulk_request_id',''),row['id'],row['sequence'],
            snap.get('source_no',''),data.get('production_no') or snap.get('production_no',''),
            q if action=='TRANSFER' else None,q if action=='TRANSFER' else None,
            None if data.get('reported_quantity') is None else Decimal(data['reported_quantity']),None if data.get('delivery_difference') is None else Decimal(data['delivery_difference']),
            {'PRODUCTION':'生产','PURCHASE':'采购','OUTSIDE':'委外','INTERNAL':'内部加工','OTHER':'其他','UNKNOWN':'待核对'}.get(data.get('receipt_origin'),'') ,
            {'NORMAL':'正常首收','REWORK':'返修回仓','REWORK_UNLINKED':'待关联返修','REWORK_LINKED':'返修已补关联'}.get(data.get('receipt_class'),''),data.get('source_department',''),data.get('receipt_group_id',''),data.get('requesting_department',''),
            original.get('semi_part') or data.get('part',''),d.get('semi_source_table_month') or '未记录',row['business_date'][:7],d.get('semi_accounting_period') or row['business_date'][:7],d.get('semi_cutoff_day') or '自然月'])
        for pack in data.get('receipt_packs',[]):
            pack_notes.append([paper,line,row['id'],{'BOX':'箱','CARTON':'纸箱','CRATE':'胶箱','BAG':'袋','LOOSE':'散数'}[pack['kind']],Decimal(pack['count']),Decimal(pack['per_pack']),Decimal(pack['total']),d.get('unit') or data.get('unit'),Decimal(data['quantity']),'包装差已核实' if data.get('pack_difference_confirmed') else '相符','冲销' if reverse else '原登记'])
        if data.get('review_request_id'):
            approval.append([row['id'],data['review_request_id'],associated.get('id') or data.get('original_id') or data.get('task_id') or data.get('batch_id','')])
        for c in ws[ws.max_row]:
            if isinstance(c.value,str):
                c.data_type='s'
    ws.freeze_panes='A2'
    ws.auto_filter.ref=ws.dimensions
    if pack_notes:
        packed=wb.create_sheet('箱袋实点明细')
        packed.append(['来源凭证','原行','系统标识','装法','包装个数','每包装数量','小计','原单位','实际点收','核对','动作'])
        for pack in pack_notes:
            packed.append(pack)
            for cell in packed[packed.max_row]:
                if isinstance(cell.value,str):
                    cell.data_type='s'
        packed.freeze_panes='A2'
    if approval:
        trail=wb.create_sheet('原审批追溯')
        trail.append(['本行系统标识','原审批标识','原业务系统标识'])
        for a in approval:
            trail.append(a)
            for cell in trail[trail.max_row]:
                cell.data_type='s'
        trail.freeze_panes='A2'
        trail.auto_filter.ref=trail.dimensions
    f=BytesIO()
    wb.save(f)
    return Response(f.getvalue(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="semi-movements.xlsx"'})

@router.get('/semi/release-imports/template')
def semi_release_template(factory_id: str, actor: AuthContext = Depends(get_current_user)):
    semi_access(actor, factory_id)
    return Response(semi_release_import.template(),
                    media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="semi-release-template.xlsx"'})


def semi_release_defaults(source_no: str = Form('', max_length=128), business_date: str = Form('', max_length=32),
                          process_state: str = Form('', max_length=64), unit: str = Form('', max_length=32),
                          sheet: str = Form('', max_length=128), header_row: str = Form('', max_length=8), start_col: str = Form('', max_length=8)):
    return semi_release_import.Defaults(source_no.strip(), business_date.strip(), process_state.strip(), unit.strip(), sheet, header_row, start_col)


@router.post('/semi/release-imports/preview')
def preview_semi_releases(factory_id: str = Form(...), file: UploadFile = File(...),
                          defaults: semi_release_import.Defaults = Depends(semi_release_defaults),
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_access(actor, factory_id, write=True)
    return semi_release_import.preview(db, actor, file.filename, file.file.read(semi_release_import.MAX_BYTES + 1), defaults)


@router.post('/semi/release-imports/apply')
def confirm_semi_releases(factory_id: str = Form(...), file: UploadFile = File(...),
                          request_id: UUID = Form(...), token: str = Form(..., min_length=64, max_length=64),
                          confirmed: bool = Form(False), phase: str = Form('NEW'), selected_row: int = Form(0), evidence: str = Form('', max_length=255),
                          defaults: semi_release_import.Defaults = Depends(semi_release_defaults),
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_access(actor, factory_id, write=True)
    return semi_release_import.apply_import(db, actor, file.filename, file.file.read(semi_release_import.MAX_BYTES + 1),
                                            defaults, request_id, token, confirmed, phase, selected_row, evidence)


@router.get('/semi/release-imports')
def semi_release_history(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms = semi_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        return {'batches': semi_release_import.history(reader), 'can_operate': perms['operate'],
                'catalog': semi_master.catalog(reader) if perms['operate'] else []}


def semi_inventory_access(actor, factory_id, permission='read'):
    perms = semi_access(actor, factory_id)
    if not perms[permission]:
        raise HTTPException(403, '无半成品仓本项库存操作权限')
    return perms


@router.get('/semi/inventory-setup')
def semi_inventory_workspace(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user),
                             section: Literal['opening','counts'] | None = None):
    perms = semi_inventory_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        return {**semi_inventory_setup.workspace(reader, actor, section), 'permissions': perms}


@router.get('/semi/inventory-setup/assignees')
def semi_count_assignees(factory_id: str, q: str = Query('', max_length=128),
                         db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor,factory_id,'correct')
    with service.read_snapshot(db) as reader:
        return {'assignees':semi_inventory_setup.count_assignees(reader,actor,q)}


@router.get('/semi/inventory-setup/template')
def semi_opening_template(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        content = semi_inventory_setup.template(reader)
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="semi-opening-template.xlsx"'})


@router.post('/semi/inventory-setup/preview')
def preview_semi_opening(factory_id: str = Form(...), file: UploadFile = File(...), cutoff_date: date = Form(...),
                         source_no: str = Form(..., max_length=128), db: Session = Depends(get_db),
                         actor: AuthContext = Depends(get_current_user)):
    perms=semi_access(actor,factory_id)
    if not (perms['operate'] or perms['correct']):
        raise HTTPException(403,'无期初核实权限')
    return semi_inventory_setup.preview(db, actor, file.filename, file.file.read(semi_inventory_setup.MAX_BYTES + 1),
                                        cutoff_date, source_no)


@router.post('/semi/inventory-setup/import')
def import_semi_opening(factory_id: str = Form(...), file: UploadFile = File(...), cutoff_date: date = Form(...),
                        source_no: str = Form(..., max_length=128), token: str = Form(..., min_length=64, max_length=64),
                        request_id: UUID = Form(...), confirmed: bool = Form(False), db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor, factory_id, 'correct')
    return semi_inventory_setup.apply_opening(db, actor, file.filename, file.file.read(semi_inventory_setup.MAX_BYTES + 1),
                                              cutoff_date, source_no, request_id, token, confirmed)


@router.get('/semi/inventory-setup/unfinished')
def semi_unfinished_view(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms=semi_inventory_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        return {**semi_unfinished.view(reader,perms),'permissions':perms}


@router.post('/semi/inventory-setup/unfinished')
def semi_unfinished_save(payload: semi_unfinished.Save, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'correct')
    return semi_unfinished.perform(db,actor,payload)


@router.post('/semi/inventory-setup/unfinished/void')
def semi_unfinished_void(payload: semi_unfinished.Void, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'correct')
    return semi_unfinished.perform(db,actor,payload,void=True)


@router.post('/semi/inventory-setup/counts')
def create_semi_count(payload: SemiCountCreate, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor, payload.factory_id, 'operate')
    return semi_inventory_setup.create_count(db, actor, payload)


@router.post('/semi/inventory-setup/counts/{identifier}')
def act_semi_count(identifier: str, payload: SemiCountAction, db: Session = Depends(get_db),
                   actor: AuthContext = Depends(get_current_user)):
    perms=semi_inventory_access(actor, payload.factory_id, 'correct' if payload.action in {'POST','HANDOVER','RETURN','REVIEW','DEFER'} else 'operate')
    return semi_inventory_setup.act_count(db, actor, identifier, payload, can_operate=perms['operate'], can_correct=perms['correct'])


class SemiClosingRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                raise HTTPException(422, '月结请求未通过校验，请核对月份、筛选条件或提交内容') from exc

        return handle


closing_router = APIRouter(prefix='/semi/closing', route_class=SemiClosingRoute)


def semi_monthly_filters(warehouse: str = Query('', max_length=128), process_state: str = Query('', max_length=64),
                         batch_bucket: Literal['', 'NORMAL', 'DEFECT_PENDING'] = '',
                         unit: str = Query('', max_length=32), search: str = Query('', max_length=128)):
    return dict(warehouse=warehouse, process_state=process_state, batch_bucket=batch_bucket, unit=unit, search=search)


def semi_reconciliation_filters(counterparty: str = Query('', max_length=255),
                                status: Literal['', 'OPEN', 'CLOSED'] = '', search: str = Query('', max_length=128)):
    return dict(counterparty=counterparty, status=status, search=search)


def read_semi_report(db, actor, factory_id, month, builder, *, for_export=False, archive_version=None, **filters):
    semi_access(actor, factory_id)
    semi_closing.bounds(month)
    with service.read_snapshot(db) as reader:
        archive_view=semi_closing.archive_snapshot(reader)
        selected_lock=semi_closing.latest_lock(archive_view,month)
        archived=bool(archive_version or (selected_lock and selected_lock['data'].get('archive')))
        historical=None if archived else semi_closing.snapshot(reader,before=semi_closing.bounds(month)[1])
        full=archive_view if archived else historical
        report, original = semi_closing.report_for(full, month, builder, archive_version=archive_version,
             historical_view=historical,archive_view=archive_view,version_sequence=service.ledger_sequence(reader,'semi'),**filters)
        return (report, original) if for_export else report


def closing_workbook(report, version, render, stem, original=None):
    if version is not None and version != report['version']:
        raise HTTPException(409, '仓库账本已变化，请刷新核对后再导出')
    suffix = '-recomputed' if report.get('archive_status') == 'LEGACY_NO_SNAPSHOT' else ''
    return Response(original if original is not None else render(report), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="semi-{stem}-{report["month"]}{suffix}.xlsx"'})


@closing_router.get('/monthly')
def semi_monthly(factory_id: str, month: str, archive_version: str | None = Query(None, max_length=64), filters: dict = Depends(semi_monthly_filters),
                 db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    return read_semi_report(db, actor, factory_id, month, semi_closing.monthly, archive_version=archive_version, **filters)


@closing_router.get('/monthly/export')
def export_semi_monthly(factory_id: str, month: str, version: str | None = Query(None, max_length=64), archive_version: str | None = Query(None, max_length=64),
                        filters: dict = Depends(semi_monthly_filters), db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    report, original = read_semi_report(db, actor, factory_id, month, semi_closing.monthly, for_export=True, archive_version=archive_version, **filters)
    return closing_workbook(report, version, semi_closing_export.monthly, 'monthly', original)


@closing_router.get('/reconciliation')
def semi_reconciliation(factory_id: str, month: str, archive_version: str | None = Query(None, max_length=64), filters: dict = Depends(semi_reconciliation_filters),
                        db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    return read_semi_report(db, actor, factory_id, month, semi_closing.reconciliation, archive_version=archive_version, **filters)


@closing_router.get('/reconciliation/export')
def export_semi_reconciliation(factory_id: str, month: str, version: str | None = Query(None, max_length=64), archive_version: str | None = Query(None, max_length=64),
                               filters: dict = Depends(semi_reconciliation_filters), db: Session = Depends(get_db),
                               actor: AuthContext = Depends(get_current_user)):
    report, original = read_semi_report(db, actor, factory_id, month, semi_closing.reconciliation, for_export=True, archive_version=archive_version, **filters)
    return closing_workbook(report, version, semi_closing_export.reconciliation, 'processing', original)


@closing_router.get('/records')
def semi_period_records(factory_id: str, month: str | None = None, db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    perms = semi_access(actor, factory_id)
    selected = business_now().date().isoformat()[:7] if month is None else month
    with service.read_snapshot(db) as reader:
        full=semi_closing.snapshot(reader)
        selected_lock=semi_closing.latest_lock(full,selected)
        cutoff=semi_closing.bounds(selected)[1]
        historical=None
        if not selected_lock and any(row['business_date']>=cutoff and row['kind'] not in service.INTERNAL_RECORDS|semi_closing.ledger.PERIOD_META for row in full.entries.values()):
            historical=semi_closing.snapshot(reader,before=cutoff)
        report=semi_closing.records(full, selected,historical)
        from app.services.semi_period_checks import checks
        from app.services.semi_period_policy import rules,rule_for,early_lock,cutoff_window,natural_end
        today=business_now().date().isoformat()
        return {**report,**checks(reader,full,historical,report,actor),
                'first_cutoff_month':cutoff_window(full.entries,today),
                'natural_end':natural_end(selected),
                'early_lock_required':not selected_lock and early_lock(full.entries,selected,today),
                'cutoff_rules':rules(full.entries),'active_cutoff':rule_for(full.entries,selected+'-01'),'policy_revision':service.ledger_sequence(reader,'semi'),'financial_integration':'UNCONNECTED','permissions': perms}


@closing_router.get('/todos')
def semi_period_todos(factory_id:str,month:str,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,factory_id)
    from app.services.semi_period_checks import dashboard
    with service.read_snapshot(db) as reader:
        return dashboard(reader,month,actor)

@closing_router.get('/assignees')
def semi_period_assignees(factory_id:str,month:str,check_id:str,q:str=Query('', max_length=128),db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,factory_id,'correct')
    from app.services.semi_period_checks import targets
    with service.read_snapshot(db) as reader:
        return {'assignees':targets(reader,month,check_id,q,actor)}

@closing_router.post('/assign')
def semi_period_assign(payload:PeriodAssignment,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'correct')
    from app.services.semi_period_checks import assign
    return assign(db,actor,payload)

@closing_router.post('/cutoffs')
def save_semi_cutoffs(payload:PeriodCutoff,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'correct')
    from app.services.semi_period_policy import save_rule
    return save_rule(db,actor,payload)


@closing_router.post('/lock')
def lock_semi_period(payload: PeriodLock, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor, payload.factory_id, 'correct')
    return semi_closing.perform_period(db, actor, payload, lock=True)


@closing_router.post('/unlock')
def unlock_semi_period(payload: PeriodUnlock, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_inventory_access(actor, payload.factory_id, 'correct')
    return semi_closing.perform_period(db, actor, payload, lock=False)


router.include_router(closing_router)

# R4 fee scope: keep separate from quantity read/write, no default warehouse payment right.

def semi_fee_permissions(actor,factory_id):
    p=capabilities(actor,'semi',factory_id)
    return {'read':p['read'] and (p['master'] or p['correct']), 'compare':p['read'] and (p['operate'] or p['correct']),
            'maintain':p['read'] and p['master'],'confirm':p['read'] and p['correct']}

@router.post('/semi/fees/task-estimate')
def semi_task_estimate(payload: TaskEstimate, db: Session = Depends(get_db),
                       actor: AuthContext = Depends(get_current_user)):
    if not semi_fee_permissions(actor, payload.factory_id)['compare']:
        raise HTTPException(403, '无加工费用核对权限')
    with service.read_snapshot(db) as reader:
        estimate = semi_fees.task_estimate(reader, payload)
    return JSONResponse(estimate, headers={'Cache-Control': 'no-store'})


@router.get('/semi/fees/quotes')
def semi_price_list(factory_id: str, processor_id: str = '', db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not semi_fee_permissions(actor, factory_id)['read']:
        raise HTTPException(403, '无加工报价查看权限')
    with service.read_snapshot(db) as reader:
        return JSONResponse(semi_fees.quote_view(reader, processor_id), headers={'Cache-Control': 'no-store'})


@router.get('/semi/fees')
def semi_fee_view(factory_id: str, processor_id: str='', date_from: str='', date_to: str='', month: str='', archive_version: str='', task_id: str='',
                  db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:
        raise HTTPException(403,'无加工费用查看权限')
    with service.read_snapshot(db) as reader:
        report,_=semi_fees.signed_view(reader,month,archive_version or None,processor_id) if month else (None,None)
        if month and task_id:
            raise HTTPException(422,'签版按月份及加工厂查询；原单明细在签版中核对')
        if archive_version and not month:
            raise HTTPException(422,'签版查询必须明确月份')
        if report is None:
            if month:
                first,limit=semi_closing.bounds(month)
                from datetime import timedelta
                date_from,date_to=first,(date.fromisoformat(limit)-timedelta(days=1)).isoformat()
            report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id,actor_id=actor.id)
        return JSONResponse({**report,'permissions':p},headers={'Cache-Control':'no-store'})

@router.get('/semi/fees/supplier-template')
def semi_supplier_template(factory_id:str,actor:AuthContext=Depends(get_current_user)):
    from app.services import semi_supplier_bill
    if not semi_fee_permissions(actor,factory_id)['compare']:
        raise HTTPException(403,'无加工费用核对权限')
    return Response(semi_supplier_bill.template(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="supplier-template.xlsx"','Cache-Control':'no-store'})

@router.get('/semi/fees/supplier-original')
def semi_supplier_original(factory_id:str,statement_id:str,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    import base64
    p=semi_fee_permissions(actor,factory_id)
    if not (p['read'] or p['compare']):
        raise HTTPException(403,'无加工费用原表权限')
    with service.read_snapshot(db) as reader:
        _,entries=service.projection(reader,'semi')
        e=entries.get(statement_id)
        evidence=semi_fees.result(e).get('supplier_import') if e and e['kind']=='SEMI_FEE_STATEMENT_CHECK' else None
        if not evidence or not evidence.get('content_base64'):
            raise HTTPException(404,'该核对版本没有厂方Excel原件')
        content=base64.b64decode(evidence['content_base64'],validate=True)
    return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="supplier-original.xlsx"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

@router.post('/semi/fees/supplier-preview')
def semi_supplier_preview(factory_id:str=Form(...),processor_id:str=Form(...),date_from:str=Form(...),date_to:str=Form(...),
                          revision:int=Form(...),file:UploadFile=File(...),db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    from app.services import semi_supplier_bill
    if not semi_fee_permissions(actor,factory_id)['compare']:
        raise HTTPException(403,'无加工费用核对权限')
    content=file.file.read(semi_supplier_bill.MAX_FILE+1)
    with service.read_snapshot(db) as reader:
        _,entries=service.projection(reader,'semi')
        result=semi_supplier_bill.preview(reader,actor,entries,processor_id,date_from,date_to,revision,file.filename or '',content)
    return JSONResponse(result,headers={'Cache-Control':'no-store'})

@router.post('/semi/fees')
def semi_fee_command(payload: FeeCommand, db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,payload.factory_id)
    if payload.action in ('CONFIRM','UNCONFIRM','VOID_DEDUCTION','RESOLVE_DISPUTE','STATEMENT_CONFIRM','STATEMENT_REVOKE','DAMAGE_REVIEW'):
        role = 'confirm'
    elif payload.action in ('CHECK','DISPUTE','STATEMENT_CHECK','DAMAGE_REPORT'):
        role = 'compare'
    else:
        role = 'maintain'
    if payload.action == 'DEDUCTION' and not p['confirm']:
        raise HTTPException(403, '抵扣须由有权主管核实')
    if not p[role]:
        raise HTTPException(403,'无加工费用本项权限')
    return semi_fees.command(db,actor,payload)

@router.get('/semi/fees/export')
def semi_fee_export(factory_id: str, processor_id: str='', date_from: str='', date_to: str='', month: str='', archive_version: str='', task_id: str='',
                    version: int=Query(...,ge=0), db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:
        raise HTTPException(403,'无加工费用下载权限')
    with service.read_snapshot(db) as reader:
        report,original=semi_fees.signed_view(reader,month,archive_version or None,processor_id) if month else (None,None)
        if month and task_id:
            raise HTTPException(422,'签版按月份及加工厂查询；原单明细在签版中核对')
        if archive_version and not month:
            raise HTTPException(422,'签版下载必须明确月份')
        if report is None:
            if month:
                first,limit=semi_closing.bounds(month)
                from datetime import timedelta
                date_from,date_to=first,(date.fromisoformat(limit)-timedelta(days=1)).isoformat()
            report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id,actor_id=actor.id)
    if report.get('archive_status')=='LEGACY_NO_SNAPSHOT':
        raise HTTPException(409,'该旧锁无加工费用签时原件，不能重算冒充')
    if report['revision']!=version:
        raise HTTPException(409,'费用数据已变化，请刷新后下载')
    return Response(original or semi_fees.workbook(report),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="semi-fees.xlsx"','Cache-Control':'no-store'})

# F2 semi-only entry points. Every write stays in the existing warehouse transaction.

def _f2_hide_prices(row):
    if row.get('kind') in ('F2_ATTRIBUTION_REQUEST','F2_OUTSIDE_ATTRIBUTION'):
        for k in ('before_rate','before_amount','rate','new_amount','quote_id','replacement','outside_digest','fee_change_digest','fee_quote_refs'):
            row.get('data',{}).pop(k,None)
    return row

@router.get('/semi/receipt-flow')
def f2_view(factory_id:str,receipt_id:str='',db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    perms=semi_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        stock,entries=service.projection(reader,'semi')
        # Receipt commands protect the full journal. The inventory workspace
        # exposes only the version that affects physical stock and open documents.
        return {'revision':service.ledger_sequence(reader,'semi'),
                'business_revision':service.business_revision('semi',entries.values()),'permissions':perms,
                'posting_window':semi_period_policy.posting_window(entries),
                'deliveries':f2.delivery_history(entries),
                **({'ordinary_impact':f2.receipt_impact(stock,entries,receipt_id)} if receipt_id else {}),
                'requests':[r if perms['master'] or perms['correct'] else _f2_hide_prices(r) for r in f2.requests_for_review(reader, actor, entries, stock)]}

@router.post('/semi/receipt-flow/delivery')
def f2_delivery(p:f2.Delivery,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    return f2.delivery(db,actor,p)

@router.post('/semi/receipt-flow/plan')
def f2_plan(p:f2.PlanChange,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor, p.factory_id, write=True)
    return f2.plan_change(db, actor, p)

@router.post('/semi/receipt-flow/attribution')
def f2_attribution(p:f2.Attribution,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    result = f2.attribution(db,actor,p)
    return {**result, 'data': {k:v for k,v in result['data'].items() if k!='lineage_digest'}}

@router.get('/semi/receipt-flow/outside-check')
def f2_outside_check(factory_id: str, business_date: date,
                     original_id: str = Query(..., min_length=1, max_length=64),
                     target_task_id: str = Query(..., min_length=1, max_length=64),
                     db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    # An operator can check the effect of the existing prices for this one
    # reallocation. No quote editing or statement confirmation is granted.
    semi_access(actor, factory_id, write=True)
    with service.read_snapshot(db) as reader:
        return f2.outside_check(reader, f2.OutsideCheck(
            original_id=original_id, target_task_id=target_task_id, business_date=business_date,
        ))


@router.post('/semi/receipt-flow/outside-attribution')
def f2_outside_attribution(p:f2.OutsideAttribution,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    perms=semi_access(actor,p.factory_id,write=True)
    r=f2.outside_attribution(db,actor,p)
    return r if perms['master'] or perms['correct'] else _f2_hide_prices(r)

@router.post('/semi/receipt-flow/decision')
def f2_decision(p:f2.Decision,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    perms=semi_inventory_access(actor,p.factory_id,'correct')
    return f2.decision(db,actor,p,perms['master'])

@router.post('/semi/receipt-flow/rework-link')
def f2_rework_link(p:f2.ReworkLink,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    return f2.rework_link(db,actor,p)

# Warehouse reconciliation reads live scoped fee rows only. No quote-maintenance or historical signed
# report permissions are implicitly granted to receiving/issuing roles.
@router.get('/semi/fees/check')
def f2_fee_check(factory_id:str,processor_id:str='',date_from:str='',date_to:str='',task_id:str='',db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['compare']:
        raise HTTPException(403,'无加工费用核对权限')
    with service.read_snapshot(db) as reader:
        report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id,actor_id=actor.id)
    report['quotes']=[]
    report['events']=[e for e in report['events'] if e['kind'] not in ('SEMI_FEE_QUOTE','SEMI_FEE_VOID_QUOTE')]
    return JSONResponse({**report,'permissions':{**p,'maintain':False}},headers={'Cache-Control':'no-store'})

@router.get('/semi/fees/check/export')
def f2_fee_check_export(factory_id:str,processor_id:str='',date_from:str='',date_to:str='',task_id:str='',version:int=Query(...,ge=0),db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['compare']:
        raise HTTPException(403,'无加工费用核对权限')
    with service.read_snapshot(db) as reader:
        report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id,actor_id=actor.id)
    if report['revision']!=version:
        raise HTTPException(409,'费用数据已变化，请刷新后下载')
    return Response(semi_fees.workbook(report),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="semi-fees-check.xlsx"','Cache-Control':'no-store'})

@router.get('/semi/stock-value')
def f2_stock_value(factory_id:str,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:
        raise HTTPException(403,'无库存参考价值查看权限')
    with service.read_snapshot(db) as reader:
        return semi_fees.inventory_value_report(reader)

@router.get('/semi/stock-value/export')
def f2_stock_value_export(factory_id:str,version:int=Query(...,ge=0),db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:
        raise HTTPException(403,'无库存参考价值下载权限')
    with service.read_snapshot(db) as reader:
        report=semi_fees.inventory_value_report(reader)
    if report['revision']!=version:
        raise HTTPException(409,'库存版本已变化，请刷新')
    return Response(semi_fees.inventory_value_workbook(report),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="semi-stock-value.xlsx"','Cache-Control':'no-store'})

# F3 exception requests are same-factory semi only; no grant to other modules.

@router.get('/semi/flow-reviews')
def f3_review_list(factory_id:str,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    perms=semi_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        result=f3reviews.view(reader)
    if not perms['correct']:
        result['requests']=[r for r in result['requests'] if r['data']['requester_id']==actor.id]
    return result

@router.post('/semi/flow-reviews/request')
def f3_review_request(p:f3reviews.Request,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    return f3reviews.request(db,actor,p)

@router.post('/semi/flow-reviews/decision')
def f3_review_decision(p:f3reviews.Decision,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,p.factory_id,'correct')
    return f3reviews.decide(db,actor,p)

@router.post('/semi/flow-reviews/execute')
def f3_review_execute(p:f3reviews.Execute,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    return f3reviews.execute(db,actor,p)

@router.post('/semi/processing-group')
def f3_processing_group(p:f3processing.Group,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_access(actor,p.factory_id,write=True)
    return f3processing.post(db,actor,p)

# Late-receipt follow-up: same factory, read-only status and supervisor append-only review.
@router.get('/semi/late-review/{receipt_id}')
def f3_late_read(receipt_id:str,factory_id:str,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    perms=semi_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        return {**f3late.read(reader,receipt_id),'can_review':perms['correct']}

@router.post('/semi/late-review')
def f3_late_review(p:f3late.Review,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,p.factory_id,'correct')
    return f3late.review(db,actor,p)


@router.get('/semi/inventory-setup/carry')
def semi_carry_view(factory_id:str, db:Session=Depends(get_db), actor:AuthContext=Depends(get_current_user)):
    perms=semi_inventory_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        report=semi_opening_carry.view(reader)
        records = [semi_opening_carry.visible_record(row, actor.id, perms) for row in report['rows']]
        return {**report, 'rows': records, 'permissions': perms}

@router.post('/semi/inventory-setup/carry')
def semi_carry_save(payload:semi_opening_carry.Draft,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'operate')
    return semi_opening_carry.perform(db,actor,payload)

@router.post('/semi/inventory-setup/carry/decision')
def semi_carry_decision(payload:semi_opening_carry.Decision,db:Session=Depends(get_db),actor:AuthContext=Depends(get_current_user)):
    semi_inventory_access(actor,payload.factory_id,'correct')
    return semi_opening_carry.perform(db,actor,payload,True)
