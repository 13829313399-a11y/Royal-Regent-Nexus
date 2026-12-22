from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form, Query
from datetime import date
from urllib.parse import quote, urlsplit
from uuid import UUID
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, can, get_current_user
from app.schemas.warehouse_operations import FabricStockIssue, WarehouseDocumentRequest, WarehouseLocationSave, WarehouseBulkIssue
from app.services import warehouse_locations
from app.services import warehouse_operations as service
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
    service.procurement.require_factory(factory_id)
    family = 'fabric_operations' if warehouse == 'fabric' else 'semi_operations'
    result = {action: can(actor, f'{family}:{action}', factory_id, 'pmc-warehouse')
              for action in ('read', 'operate', 'quality', 'correct', 'master')}
    if warehouse == 'fabric':
        result['approve_issue'] = fabric_roll_issues.can_approve(actor)
        result['correct'] = fabric_authorization.can_correct(actor)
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
    if warehouse == 'fabric' and (include_cutting_returns or correction_id):
        with service.read_snapshot(db) as reader:
            data = service.workspace(reader, warehouse, include_cutting_returns=include_cutting_returns,
                                     include_order_progress=include_order_progress, correction_id=correction_id)
        if correction_id:
            response.headers['Cache-Control'] = 'no-store'
        return {**data, 'permissions': permissions}
    return {**service.workspace(db, warehouse, include_cutting_returns=include_cutting_returns,
                                include_order_progress=include_order_progress), 'permissions': permissions}


@router.post('/{warehouse}/documents')
def post(warehouse: Warehouse, payload: WarehouseDocumentRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    action = 'quality' if payload.kind == 'QUALITY' else 'correct' if payload.kind in {'CORRECTION', 'LOCATION_BIND'} else 'operate'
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
    permissions = capabilities(actor, 'semi', payload.factory_id)
    if not permissions['read'] or not permissions['master']:
        raise HTTPException(403, '无半成品仓基础资料维护权限')
    return warehouse_locations.save_semi(db, actor, payload)
