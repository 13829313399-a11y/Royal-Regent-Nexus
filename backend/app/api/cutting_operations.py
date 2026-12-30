from typing import Annotated, Literal
from datetime import UTC, datetime
from hashlib import sha256
from fastapi import APIRouter, Depends, Query, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.config import settings
from app.db import get_db
from app.models.cutting_ops import CuttingMaster, CuttingRevision, CuttingOrder, CuttingOrderRevision
from app.services.auth import AuthContext, get_current_user
from app.services import cutting_ops as c, cutting_schemas as s
from app.services import cutting_direct_requests as direct_requests
from app.services import cutting_orders as orders, cutting_coverage as coverage
from app.services import cutting_planning as planning, cutting_planning_schemas as ps
from app.services import cutting_report_batches as report_batches
from app.services import cutting_reporting as reporting, cutting_reporting_schemas as rs
from app.services import cutting_usage as usage, cutting_usage_schemas as us
from app.services import cutting_periods as periods, cutting_period_guards as period_guards, cutting_period_schemas as pcs
from app.services import cutting_settlement as settlement, cutting_settlement_schemas as ss
from app.services import cutting_payments as payments, cutting_payment_schemas as pay
from app.services import cutting_exports as exports
from app.services import cutting_cutover as cutover
from app.services import cutting_workspace as workspace
from app.services import cutting_schedule_import as schedule_import
from app.services import cutting_bom_import as bom_import
from app.services import cutting_kingdee_import as kingdee
from app.services.cutting_export_gate import gate as export_gate
from app.services.permission_codes import CUTTING_OPS_PERMISSION_CODES
from app.services import cutting_receipts as receipts
from app.services.cutting_reporting_schemas import Recipient


class CuttingRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()
        async def handler(request: Request):
            # Reject repeated scope parameters rather than picking the last one.
            if len(request.query_params.getlist('factory_id')) > 1:
                return JSONResponse({'detail': '厂区参数不能重复'}, status_code=422)
            try:
                return await original(request)
            except ValidationError as error:
                return JSONResponse({'detail': [{'loc': list(e['loc']), 'msg': e['msg']} for e in error.errors()]}, status_code=422)
        return handler


router = APIRouter(prefix='/api/cutting-operations', tags=['cutting-operations'], route_class=CuttingRoute)
Db = Annotated[Session, Depends(get_db)]
User = Annotated[AuthContext, Depends(get_current_user)]


def ready(db):
    c.require(settings.cutting_ops_enabled, '裁床基础资料尚未启用', 503)
    c.require(c.schema_ready(db.connection()), '裁床基础资料需先完成显式数据库迁移', 503)


@router.get('/access')
def access(db: Db, user: User, factory_id: str = ''):
    from app.services.cutting_purchase_links import source_access
    c.authorize(user, factory_id)
    enabled = settings.cutting_ops_enabled
    migrated = c.schema_ready(db.connection()) if enabled else False
    return dict(enabled=enabled, schema_ready=migrated, orders_schema_ready=orders.schema_ready(db.connection()) if enabled else False,
                reporting_schema_ready=reporting.schema_ready(db.connection()) if enabled else False,
                usage_schema_ready=usage.schema_ready(db.connection()) if enabled else False,
                periods_schema_ready=period_guards.schema_ready(db.connection()) if enabled else False,
                settlements_schema_ready=settlement.schema_ready(db.connection()) if enabled else False,
                payments_schema_ready=payments.schema_ready(db.connection()) if enabled else False,
                can_link_purchase=enabled and c.allowed(user, 'eta_write') and source_access(user),
                can_read_purchase=enabled and source_access(user),
                permissions=[code.split(':')[1] for code in
                CUTTING_OPS_PERMISSION_CODES if c.allowed(user, code.split(':')[1])])


@router.post('/cutover/preview')
def cutover_preview(body: cutover.Selection, db: Db, user: User):
    for permission in cutover.PERMISSIONS[body.scope]:
        c.authorize(user, body.factory_id, permission)
    orders_ready(db)
    return JSONResponse(cutover.preview(db, body), headers={'Cache-Control': 'no-store'})


@router.post('/exports/preview')
def export_preview(body: exports.Selection, db: Db, user: User):
    c.authorize(user, body.factory_id, exports.PERMISSIONS[body.kind])
    orders_ready(db)
    report = exports.capture(db, body, release_transaction=True)
    db.rollback()  # Captured plain data; hashing/serialization need no business lock.
    return JSONResponse(dict(token=periods.digest(report), title=exports.TITLES[body.kind], metadata=report['metadata'],
                sheets=[dict(name=s['name'], rows=len(s['rows'])) for s in report['sheets']], delivery=report['delivery']),
                headers={'Cache-Control': 'no-store'})


@router.post('/exports/download')
def export_download(body: exports.Selection, request: Request, db: Db, user: User):
    permission = exports.PERMISSIONS[body.kind]
    c.authorize(user, body.factory_id, permission)
    # Authentication may have opened a transaction. Release it before queuing;
    # after admission, authenticate again rather than trusting the queued user.
    db.rollback()
    with export_gate.slot():
        current = get_current_user(request, db)
        c.require(current.id == user.id, '登录身份已变化，请重新导出', 403)
        c.authorize(current, body.factory_id, permission)
        return generate_export(body, request, db, current, permission)


def generate_export(body, request, db, user, permission):
    orders_ready(db)
    report, source_revision = exports.capture(db, body, release_transaction=True, with_revision=True)
    c.require(body.token and body.token == periods.digest(report), '报表依据或当前有效状态已变化，请重新预览导出')
    report.update(token=body.token, captured_at=exports.business_now().isoformat())
    db.rollback()  # XLSX generation holds no cutting/warehouse write lock.
    content, extension = exports.package_isolated(report, user)
    db.expire_all()
    current = get_current_user(request, db)
    c.require(current.id == user.id, '登录身份已变化，请重新导出', 403)
    c.authorize(current, body.factory_id, permission)
    orders_ready(db)
    # Recheck after generation: do not download a newly reopened or changed live report unnoticed.
    c.require(exports.source_revision(db, body) == source_revision, '生成期间报表依据发生变化，请重新预览导出')
    db.rollback()
    filename = f'cutting-{body.kind}-{body.month}-{body.token[:12]}.{extension}'
    return Response(content, media_type='application/zip' if extension == 'zip' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': f'attachment; filename="{filename}"', 'Cache-Control': 'no-store',
                 'X-Content-Type-Options': 'nosniff', 'X-Cutting-Report-Token': body.token})


@router.get('/masters')
def masters(db: Db, user: User, factory_id: str = '', kind: s.Kind = 'material',
            page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), q: str = Query('', max_length=80)):
    c.authorize(user, factory_id)
    ready(db)
    query = select(CuttingMaster).where(CuttingMaster.factory_id == factory_id, CuttingMaster.kind == kind)
    if q.strip():
        matches = [CuttingRevision.data[field].as_string().contains(q.strip(), autoescape=True) for field in ('name', 'item_no', 'style', 'color')]
        revisions = select(CuttingRevision.master_id).where(CuttingRevision.master_id == CuttingMaster.id, *[matches[0] | matches[1] | matches[2] | matches[3]]).exists()
        query = query.where(CuttingMaster.code.contains(q.strip(), autoescape=True) | revisions)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(CuttingMaster.code).offset((page-1)*page_size).limit(page_size))
    return dict(data=[c.view(db, item) for item in rows], total=total, page=page, page_size=page_size)


@router.get('/workspace/masters')
def workspace_masters(db: Db, user: User, factory_id: str = ''):
    c.authorize(user, factory_id)
    ready(db)
    return workspace.master_summary(db)


@router.get('/workspace/planning')
def workspace_planning(db: Db, user: User, factory_id: str = '', q: str = Query('', max_length=80),
                       status: s.WorkflowStatusFilter | None = None, bucket: Literal['', 'scheduled', 'unscheduled'] = '',
                       page: int = Query(1, ge=1), include_stock: bool = True,
                       plan_status: Annotated[str | None, Query(pattern='^(unplanned|partial|published|pending_actual|review)$')] = None):
    c.authorize(user, factory_id)
    orders_ready(db)
    result = workspace.scheduling(db, q, status, bucket, page, plan_status)
    if include_stock:
        coverage.include(db, user, result['data'])
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/workspace/tasks')
def workspace_tasks(db: Db, user: User, day: ps.BusinessDate, factory_id: str = '', q: str = Query('', max_length=80),
                    execution: Literal['', 'internal', 'outsourced'] = '',
                    scope: Literal['daily', 'reported', 'unreported', 'acceptance', 'abnormal', 'history', 'advance', 'orders', 'production_orders', 'handover'] = 'daily', page: int = Query(1, ge=1)):
    c.authorize(user, factory_id)
    orders_ready(db)
    result = workspace.task_board(db, day, q, execution, scope, page)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/workspace/inventory')
def workspace_inventory(db: Db, user: User, factory_id: str = '', q: str = Query('', max_length=80),
                        execution: Literal['', 'internal', 'outsourced'] = '', page: int = Query(1, ge=1),
                        view: Literal['issues', 'orders', 'stock', 'order-balances'] = 'issues', day: ps.BusinessDate | None = None,
                        material: str | None = Query(None, pattern=r'^[0-9a-f]{64}$'),
                        line_id: str | None = Query(None, min_length=1, max_length=200),
                        positive_only: bool = False):
    c.authorize(user, factory_id)
    orders_ready(db)
    result = workspace.inventory(db, q, execution, page, view, day=day, material=material, line_id=line_id,
                                 positive_only=positive_only)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/workspace/costs')
def workspace_costs(db: Db, user: User, factory_id: str = '', q: str = Query('', max_length=80), page: int = Query(1, ge=1)):
    c.authorize(user, factory_id, 'cost_read')
    orders_ready(db)
    result = workspace.cost_overview(db, q, page)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/workspace/activity')
def workspace_activity(db: Db, user: User, factory_id: str = '', q: str = Query('', max_length=80),
                       source: Literal['', 'master', 'order', 'production', 'material', 'warehouse', 'period', 'settlement', 'payment'] = '',
                       page: int = Query(1, ge=1), expected_token: str = Query('', max_length=64),
                       order_q: str = Query('', max_length=80), month: pcs.Month | None = None):
    c.authorize(user, factory_id)
    ready(db)
    return JSONResponse(workspace.activity(db, user, source, q, page, expected_token, order_q, month or ''), headers={'Cache-Control': 'no-store'})


@router.get('/workspace/months/{month}')
def workspace_month(month: pcs.Month, db: Db, user: User, factory_id: str = ''):
    c.authorize(user, factory_id)
    orders_ready(db)
    return JSONResponse(workspace.monthly(db, user, month), headers={'Cache-Control': 'no-store'})


@router.get('/settlements/{month}')
def settlement_read(month: pcs.Month, db: Db, user: User, factory_id: str = '', document_id: str | None = None, event_id: str | None = None):
    c.authorize(user, factory_id, 'settlement_read')
    orders_ready(db)
    result = settlement.read(db, month, document_id, event_id)
    if document_id and c.allowed(user, 'payment_read'):
        result['payment_dependencies'] = payments.blockers(db, document_id)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/settlements/{month}/basis')
def settlement_basis(month: pcs.Month, db: Db, user: User, factory_id: str = '', document_id: str | None = None):
    c.authorize(user, factory_id, 'settlement_read')
    orders_ready(db)
    result = settlement.basis(db, month, document_id)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/settlement-preview')
def settlement_preview(body: ss.Save, db: Db, user: User):
    c.authorize(user, body.factory_id, 'settlement_read')
    orders_ready(db)
    result = settlement.preview(db, body)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/settlements/{action}')
def settlement_write(action: ss.Action, body: dict, db: Db, user: User):
    permission = 'settlement_price' if action == 'price' else 'settlement_prepare' if action in {'save', 'submit'} else 'settlement_reopen' if action == 'reopen' else 'settlement_confirm'
    c.authorize(user, body.get('factory_id', ''), 'settlement_read')
    c.authorize(user, body.get('factory_id', ''), permission)
    orders_ready(db)
    parsed = ss.parse(action, body)
    return c.command(db, user, parsed, 'settlement-'+action, lambda: settlement.execute(db, user, parsed, action))


@router.post('/settlement-operations/recover')
def settlement_recover(body: ss.Recover, db: Db, user: User):
    identity = s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作回执需先完成迁移', 503)
    try:
        parsed = ss.parse(body.action, body.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, 'settlement-'+body.action, invalid_payload=body.command)
    return orders.recover_operation(db, user, parsed, 'settlement-'+body.action)


@router.get('/payments/{month}')
def payment_read(month: pcs.Month, db: Db, user: User, factory_id: str = '', document_id: str | None = None, event_id: str | None = None):
    c.authorize(user, factory_id, 'payment_read')
    orders_ready(db)
    result = payments.read(db, month, document_id, event_id)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/payment-basis')
def payment_basis(db: Db, user: User, factory_id: str = '', document_id: str | None = None):
    c.authorize(user, factory_id, 'payment_read')
    orders_ready(db)
    result = payments.basis(db, document_id)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/payment-preview')
def payment_preview(body: pay.Save, db: Db, user: User):
    c.authorize(user, body.factory_id, 'payment_read')
    orders_ready(db)
    result = payments.preview(db, body)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/payments/{action}')
def payment_write(action: pay.Action, body: dict, db: Db, user: User):
    c.authorize(user, body.get('factory_id', ''), 'payment_read')
    permission = 'payment_prepare' if action in {'save', 'submit'} else 'payment_reverse' if action == 'reverse' else 'payment_confirm'
    c.authorize(user, body.get('factory_id', ''), permission)
    orders_ready(db)
    parsed = pay.parse(action, body)
    return c.payment_command(db, user, parsed, 'payment-'+action, lambda: payments.execute(db, user, parsed, action))


@router.post('/payment-operations/recover')
def payment_recover(body: pay.Recover, db: Db, user: User):
    identity = s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '付款操作回执需先完成迁移', 503)
    try:
        parsed = pay.parse(body.action, body.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, 'payment-'+body.action, invalid_payload=body.command)
    return orders.recover_operation(db, user, parsed, 'payment-'+body.action)


@router.get('/periods/{month}')
def period_read(month: pcs.Month, db: Db, user: User, factory_id: str = '', event_id: str | None = None):
    c.authorize(user, factory_id, 'cost_read')
    orders_ready(db)
    result = periods.read(db, month, event_id, release_read_lock=True)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/periods/{month}/basis')
def period_basis(month: pcs.Month, db: Db, user: User, factory_id: str = ''):
    c.authorize(user, factory_id, 'cost_read')
    orders_ready(db)
    result = periods.prepare(db, month, release_read_lock=True)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/periods/{action}')
def period_write(action: Literal['save', 'submit', 'return', 'lock', 'reopen'], body: dict, db: Db, user: User):
    permission = 'period_prepare' if action in {'save', 'submit'} else 'period_reopen' if action == 'reopen' else 'period_lock'
    c.authorize(user, body.get('factory_id', ''), permission)
    c.authorize(user, body.get('factory_id', ''), 'cost_read')
    orders_ready(db)
    parsed = (pcs.PeriodSave if action == 'save' else pcs.PeriodDecision).model_validate(body)
    return c.command(db, user, parsed, 'period-'+action, lambda: periods.execute(db, user, parsed, action))


@router.post('/period-operations/recover')
def period_recover(body: pcs.RecoverPeriod, db: Db, user: User):
    identity = s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作回执需先完成迁移', 503)
    try:
        parsed = (pcs.PeriodSave if body.action == 'save' else pcs.PeriodDecision).model_validate(body.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, 'period-'+body.action, invalid_payload=body.command)
    return orders.recover_operation(db, user, parsed, 'period-'+body.action)


@router.get('/masters/{entity_id}/versions')
def versions(entity_id: str, db: Db, user: User, factory_id: str = '', page: int = Query(1, ge=1),
             focus_version: int | None = Query(None, ge=1)):
    c.authorize(user, factory_id)
    ready(db)
    item = c.master(db, entity_id)
    if focus_version is not None:
        c.require(focus_version <= item.version, '指定资料版本不存在', 404)
        # Revisions are immutable and contiguous; resolve against the same head
        # used to read this page, rather than a previously fetched client count.
        page = (item.version - focus_version) // 50 + 1
    numbers = db.scalars(select(CuttingRevision.version).where(CuttingRevision.master_id == item.id,
                         CuttingRevision.version <= item.version)
                         .order_by(CuttingRevision.version.desc()).offset((page-1)*50).limit(50))
    return dict(data=[c.view(db, item, version) for version in numbers], total=item.version, page=page, page_size=50)


@router.post('/masters')
def create(body: s.Save, db: Db, user: User):
    c.authorize(user, body.factory_id, 'bom_write' if body.kind == 'bom' else 'master_write')
    ready(db)
    return c.command(db, user, body, 'create', lambda: c.save(db, user, body))


@router.put('/masters/{entity_id}')
def update(entity_id: str, body: s.Save, db: Db, user: User):
    c.authorize(user, body.factory_id, 'bom_write' if body.kind == 'bom' else 'master_write')
    ready(db)
    return c.command(db, user, body, 'update:' + entity_id, lambda: c.save(db, user, body, entity_id))


@router.post('/masters/{entity_id}/state')
def change_state(entity_id: str, body: s.StateChange, db: Db, user: User):
    c.authorize(user, body.factory_id, 'bom_publish' if body.status == 'published' else 'master_write')
    ready(db)
    return c.command(db, user, body, 'state:' + entity_id, lambda: c.state(db, user, body, entity_id))


def bom_import_ready(db, user, factory_id):
    c.authorize(user, factory_id, 'bom_write')
    ready(db)


@router.post('/kingdee-import/preview')
def kingdee_preview(db: Db, user: User, factory_id: str = Form(...), bom_file: UploadFile = File(...),
                    selection: str | None = Form(None, max_length=800000)):
    bom_import_ready(db, user, factory_id)
    content = bom_file.file.read(bom_import.MAX_BYTES + 1)
    name = bom_import.filename(bom_file.filename)
    result = kingdee.preview(db, user, content, name, kingdee.parse(content, name), selection)
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/kingdee-import/confirm')
def kingdee_confirm(db: Db, user: User, factory_id: str = Form(...), operation_id: str = Form(...),
                    expected_version: int = Form(...), reason: str = Form(...), fingerprint: str = Form(...),
                    file_sha256: str = Form(...), create_materials: bool = Form(...), bom_file: UploadFile = File(...),
                    selection: str | None = Form(None, max_length=800000)):
    bom_import_ready(db, user, factory_id)
    content = bom_file.file.read(bom_import.MAX_BYTES + 1)
    name = bom_import.filename(bom_file.filename)
    body = kingdee.Confirm(factory_id=factory_id, operation_id=operation_id, expected_version=expected_version,
        reason=reason, fingerprint=fingerprint, file_sha256=file_sha256, file_name=name, create_materials=create_materials, selection=selection)
    c.require(sha256(content).hexdigest() == body.file_sha256, '上传文件已变化，请重新预览')
    styles = kingdee.parse(content, name)
    try:
        result = c.command(db, user, body, kingdee.ACTION, lambda: kingdee.confirm(db, user, body, content, styles))
    except IntegrityError as exc:
        raise HTTPException(409, '物料或 BOM 已变化，请重新预览') from exc
    return JSONResponse(kingdee.public_result(result), headers={'Cache-Control': 'no-store'})


@router.post('/kingdee-import/recover')
def kingdee_recover(body: kingdee.Recover, db: Db, user: User):
    c.authorize(user, body.command.factory_id, 'bom_write')
    c.require(c.schema_ready(db.connection()), 'BOM 导入回执需先完成迁移', 503)
    result = orders.recover_operation(db, user, body.command, kingdee.ACTION)
    if result['state'] == 'committed':
        result['result'] = kingdee.public_result(result['result'])
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.get('/bom-import/template')
def bom_import_template(db: Db, user: User, factory_id: str = ''):
    bom_import_ready(db, user, factory_id)
    return Response(bom_import.template(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': 'attachment; filename="cutting-bom.xlsx"', 'Cache-Control': 'no-store'})


@router.post('/bom-import/preview')
def bom_import_preview(db: Db, user: User, factory_id: str = Form(...), bom_file: UploadFile = File(...)):
    bom_import_ready(db, user, factory_id)
    content = bom_file.file.read(bom_import.MAX_BYTES + 1)
    name = bom_import.filename(bom_file.filename)
    result = bom_import.preview(db, user, content, name, bom_import.parse(content, name))
    db.rollback()
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@router.post('/bom-import/confirm')
def bom_import_confirm(db: Db, user: User, factory_id: str = Form(...), operation_id: str = Form(...),
                       expected_version: int = Form(...), reason: str = Form(...), fingerprint: str = Form(...),
                       file_sha256: str = Form(...), bom_file: UploadFile = File(...)):
    bom_import_ready(db, user, factory_id)
    content = bom_file.file.read(bom_import.MAX_BYTES + 1)
    name = bom_import.filename(bom_file.filename)
    body = bom_import.Confirm(factory_id=factory_id, operation_id=operation_id, expected_version=expected_version,
                             reason=reason, fingerprint=fingerprint, file_sha256=file_sha256, file_name=name)
    c.require(sha256(content).hexdigest() == body.file_sha256, '上传文件已变化，请重新预览')
    parsed = bom_import.parse(content, name)
    try:
        return c.command(db, user, body, bom_import.ACTION, lambda: bom_import.confirm(db, user, body, content, parsed))
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'BOM 编码或版本已变化，请重新预览') from exc


@router.post('/bom-import/recover')
def bom_import_recover(body: bom_import.Recover, db: Db, user: User):
    c.authorize(user, body.command.factory_id, 'bom_write')
    c.require(c.schema_ready(db.connection()), 'BOM 导入回执需先完成迁移', 503)
    return orders.recover_operation(db, user, body.command, bom_import.ACTION)


def orders_ready(db):
    ready(db)
    c.require(orders.schema_ready(db.connection()), '裁床订单与交期需先完成显式数据库迁移', 503)


def schedule_import_ready(db, user, factory_id):
    c.authorize(user, factory_id, 'order_receive')
    orders_ready(db)


@router.get('/schedule-import/template')
def schedule_import_template(db: Db, user: User, factory_id: str = ''):
    schedule_import_ready(db, user, factory_id)
    return Response(schedule_import.template(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition':'attachment; filename="cutting-schedule.xlsx"', 'Cache-Control':'no-store'})


@router.post('/schedule-import/preview')
def schedule_import_preview(db: Db, user: User, factory_id: str = Form(...), schedule_file: UploadFile = File(...)):
    schedule_import_ready(db,user,factory_id)
    content=schedule_file.file.read(schedule_import.MAX_BYTES+1)
    result=schedule_import.preview(db,content,schedule_file.filename or '')
    db.rollback()
    return JSONResponse(result,headers={'Cache-Control':'no-store'})


@router.post('/schedule-import/confirm')
def schedule_import_confirm(db: Db, user: User, factory_id: str = Form(...), operation_id: str = Form(...),
    reason: str = Form(...), fingerprint: str = Form(...), file_sha256: str = Form(...),
    confirmed: bool = Form(...), schedule_file: UploadFile = File(...)):
    schedule_import_ready(db,user,factory_id)
    content=schedule_file.file.read(schedule_import.MAX_BYTES+1)
    name=schedule_import.filename(schedule_file.filename)
    body=schedule_import.Confirm(factory_id=factory_id,operation_id=operation_id,expected_version=0,
        reason=reason,fingerprint=fingerprint,file_sha256=file_sha256,file_name=name,confirmed=confirmed)
    c.require(sha256(content).hexdigest()==body.file_sha256,'上传文件已变化，请重新预览',409)
    parsed=schedule_import.parse(content,name)
    try:
        return c.command(db,user,body,schedule_import.ACTION,lambda:schedule_import.confirm(db,user,body,content,parsed))
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409,'订单来源发生约束冲突，本批未写入，请重新预览并核对原订单') from exc


@router.post('/schedule-import/recover')
def schedule_import_recover(body:schedule_import.Recover,db:Db,user:User):
    c.authorize(user,body.command.factory_id)
    c.require(c.schema_ready(db.connection()),'裁床操作回执需先完成迁移',503)
    return orders.recover_operation(db,user,body.command,schedule_import.ACTION)


@router.get('/orders')
def order_list(db: Db, user: User, factory_id: str = '', page: int = Query(1, ge=1), q: str = Query('', max_length=80),
               status: s.WorkflowStatusFilter | None = None, plan_status: Annotated[str | None, Query(pattern='^(unplanned|partial|published|pending_actual|review)$')] = None,
               report_status: Literal['all', 'reported', 'unreported', 'unfinished', 'in_progress',
                                      'awaiting_handover', 'completed'] | None = None,
               changes_only: bool = False, schedule_bucket: Literal['all', 'scheduled', 'unscheduled', 'partial'] | None = None):
    c.authorize(user, factory_id)
    orders_ready(db)
    if report_status:
        c.require(not (status or plan_status or schedule_bucket), '报产筛选不能与排期条件同时使用', 422)
        result = workspace.production_ledger(db, q, report_status, page, changes_only)
    elif schedule_bucket and not changes_only:
        result = workspace.scheduling(db, q, status, schedule_bucket, page, plan_status)
    else:
        result = orders.list_orders(db, page, q, status, plan_status, changes_only=changes_only)
    orders.include_note_comparisons(db, ((row['line_id'], row['current']) for row in result['data']))
    include_order_purchase_numbers(db, result['data'])
    coverage.include(db, user, result['data'])
    return result


def include_order_purchase_numbers(db, rows):
    from app.services.cutting_purchase_links import include_detail_numbers
    data_items = []
    for row in rows:
        data_items.append((row.get('current') or {}).get('data'))
        pending = row.get('pending_purchase') or {}
        data_items.extend((pending, pending.get('prior_purchase_reply')))
    include_detail_numbers(db, data_items)


@router.get('/orders/{line_id}/versions')
def order_versions(line_id: str, db: Db, user: User, factory_id: str = '', page: int = Query(1, ge=1)):
    c.authorize(user, factory_id)
    orders_ready(db)
    order = db.get(CuttingOrder, line_id)
    c.require(order is not None and order.factory_id == c.FACTORY, '裁床订单不存在', 404)
    numbers = db.scalars(select(CuttingOrderRevision.version).where(CuttingOrderRevision.line_id == line_id)
        .order_by(CuttingOrderRevision.version.desc()).offset((page-1)*50).limit(50))
    revisions = [orders.display_revision(orders.revision(db, order, v)) for v in numbers]
    orders.include_note_comparisons(db, ((line_id, row) for row in revisions))
    include_order_purchase_numbers(db, [{'current': row} for row in revisions])
    return dict(data=revisions, total=order.version, page=page, page_size=50)


@router.get('/orders/{line_id}')
def read_order(line_id: str, db: Db, user: User, factory_id: str = ''):
    c.authorize(user, factory_id)
    orders_ready(db)
    dispatch = orders.latest(db, line_id)
    c.require(dispatch is not None, '华康C裁床来源订单不存在', 404)
    result = orders.view(db, dispatch)
    orders.include_note_comparisons(db, [(line_id, result['current'])])
    include_order_purchase_numbers(db, [result])
    coverage.include(db, user, [result])
    return result


def current_purchase_data(db, line_id):
    orders_ready(db)
    dispatch = orders.latest(db, line_id)
    order = db.get(CuttingOrder, line_id)
    c.require(dispatch is not None and order is not None and order.factory_id == c.FACTORY, '裁床订单不存在', 404)
    c.require(dispatch.id == order.dispatch_id and dispatch.snapshot.get('status') == 'active',
              '订单已变更或取消，请核对当前来源版本', 409)
    return orders.revision(db, order)['data']


@router.get('/orders/{line_id}/purchase-candidates')
def order_purchase_candidates(line_id: str, db: Db, user: User, row: int = Query(ge=0, le=299),
                              reference: str = Query(min_length=1, max_length=128),
                              supplier: str = Query(min_length=1, max_length=255), factory_id: str = ''):
    from app.services.cutting_purchase_links import candidates, require_source_access
    c.authorize(user, factory_id, 'eta_write')
    require_source_access(user)
    return candidates(db, current_purchase_data(db, line_id), row, reference.strip(), supplier.strip())


@router.get('/orders/{line_id}/purchase-progress')
def order_purchase_progress(line_id: str, db: Db, user: User, factory_id: str = ''):
    from app.services.cutting_purchase_links import progress
    c.authorize(user, factory_id)
    data = current_purchase_data(db, line_id)
    c.require(not data.get('purchase_reconciliation_required'), '原需求待采购核对，请先处理版本变更', 409)
    return JSONResponse({**progress(db, line_id, data), 'read_at': datetime.now(UTC).isoformat()},
                        headers={'Cache-Control': 'no-store'})


def order_command(db, user, line_id, body, action, handler):
    c.authorize(user, body.factory_id, action)
    orders_ready(db)
    result = c.command(db, user, body, action + ':' + line_id, lambda: handler(db, user, line_id, body))
    if action in {'plan_write', 'plan_publish'}:
        # A historical successful receipt must not hide current rule/resource invalidation.
        # Keep the immutable receipt intact, but return the current order view after replay.
        db.expire_all()
        result = orders.view(db, orders.latest(db, line_id))
    if result.get('current'):
        result = {**result, 'current': dict(result['current'])}
        orders.include_note_comparisons(db, [(line_id, result['current'])])
    coverage.include(db, user, [result])
    return result


@router.post('/orders/{line_id}/receive')
def receive_order(line_id: str, body: s.ReceiveOrder, db: Db, user: User):
    return order_command(db, user, line_id, body, 'order_receive', orders.receive)


@router.post('/orders/{line_id}/bom')
def bind_order_bom(line_id: str, body: s.BindBom, db: Db, user: User):
    return order_command(db, user, line_id, body, 'bom_write', orders.bind_bom)


@router.post('/orders/{line_id}/requisition')
def submit_requisition(line_id: str, body: s.SubmitRequisition, db: Db, user: User):
    return order_command(db, user, line_id, body, 'requisition_submit', orders.submit)


@router.post('/orders/{line_id}/eta')
def eta_reply(line_id: str, body: s.ReplyEta, db: Db, user: User):
    return order_command(db, user, line_id, body, 'eta_write', orders.reply_eta)


@router.post('/orders/{line_id}/withdraw')
def withdraw_requisition(line_id: str, body: s.WithdrawRequisition, db: Db, user: User):
    return order_command(db, user, line_id, body, 'requisition_submit', orders.withdraw)


@router.post('/orders/{line_id}/reconcile')
def reconcile_requisition(line_id: str, body: s.ReconcileRequisition, db: Db, user: User):
    return order_command(db, user, line_id, body, 'requisition_reconcile', orders.reconcile)


@router.post('/orders/{line_id}/plan-supply')
def plan_supply(line_id: str, body: ps.SupplyPreview, db: Db, user: User):
    from app.services import cutting_plan_supply as supply, cutting_materials as materials
    c.authorize(user, body.factory_id, 'plan_write')
    orders_ready(db)
    _, data = orders.writable(db, line_id, body.expected_version)
    c.require(data.get('bom'), '请先关联 BOM')
    c.require(len({t.task_id for t in body.tasks}) == len(body.tasks), '执行任务编号不能重复', 422)
    tasks = body.tasks or [ps.SupplyTask(task_id='order', resource_id='order',
                                         target_sets=data['target_sets'], date_basis='actual')]
    return supply.calculate(data, line_id, materials.receipt_reader(db)(), tasks)


@router.post('/orders/{line_id}/plan')
def save_plan(line_id: str, body: ps.SavePlan, db: Db, user: User):
    return order_command(db, user, line_id, body, 'plan_write', planning.save)


@router.post('/orders/{line_id}/plan-publish')
def publish_plan(line_id: str, body: ps.PublishPlan, db: Db, user: User):
    return order_command(db, user, line_id, body, 'plan_publish', planning.publish)


@router.post('/orders/{line_id}/operations/recover')
def recover_order_operation(line_id: str, body: s.RecoverOperation, db: Db, user: User):
    contracts = {
        'receive': (s.ReceiveOrder, 'order_receive'), 'bom': (s.BindBom, 'bom_write'),
        'requisition': (s.SubmitRequisition, 'requisition_submit'), 'eta': (s.ReplyEta, 'eta_write'),
        'plan': (ps.SavePlan, 'plan_write'), 'plan-publish': (ps.PublishPlan, 'plan_publish'),
        'withdraw': (s.WithdrawRequisition, 'requisition_submit'), 'reconcile': (s.ReconcileRequisition, 'requisition_reconcile'),
    }
    model, permission = contracts[body.action]
    identity = s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作记录需先完成迁移', 503)
    try:
        original = model.model_validate(body.command)
    except ValidationError:
        # Even a lost validation response can be resolved. Fence this operation id under
        # the same lock; a delayed request cannot write after the editor is released.
        return orders.recover_operation(db, user, identity, permission + ':' + line_id, invalid_payload=body.command)
    # Read access plus ownership is enough to resolve/stop an own command after write revocation.
    # No source-state check here: stale/cancelled orders must still be recoverable.
    recovered = orders.recover_operation(db, user, original, permission + ':' + line_id)
    if recovered.get('result', {}).get('current'):
        result = recovered['result']
        result = {**result, 'current': dict(result['current'])}
        orders.include_note_comparisons(db, [(line_id, result['current'])])
        return {**recovered, 'result': result}
    return recovered


def receipt_access(db, user, factory_id, recipient):
    receipts.authorize(user, factory_id, recipient)
    orders_ready(db)
    c.require(reporting.schema_ready(db.connection()), '交接签收需先完成生产记录迁移', 503)


@router.get('/handovers/{recipient}/pending')
def pending_handovers(recipient: Recipient, db: Db, user: User, factory_id: str,
                      page: int = Query(1, ge=1, le=1000000), page_size: int = Query(30, ge=1, le=100)):
    receipt_access(db, user, factory_id, recipient)
    return receipts.inbox(db, recipient, page, page_size)


@router.post('/handovers/{recipient}/receive')
def receive_handover(recipient: Recipient, body: receipts.Confirm, db: Db, user: User):
    receipt_access(db, user, body.factory_id, recipient)
    return c.command(db, user, body, 'handover-receive:' + recipient,
                     lambda: receipts.confirm(db, user, recipient, body))


@router.get('/orders/{line_id}/reports')
def production_reports(line_id: str, db: Db, user: User, factory_id: str = '', as_of: ps.BusinessDate | None = None,
                       history_page: int | None = Query(None, ge=1), expected_version: int | None = Query(None, ge=1),
                       history_document_id: str = Query('', max_length=64),
                       history_task_id: str = Query('', max_length=200), corrections_only: bool = False):
    c.authorize(user, factory_id)
    orders_ready(db)
    c.require(reporting.schema_ready(db.connection()), '每日填数需先完成 0155 显式迁移', 503)
    value = reporting.view(db, line_id, as_of.isoformat() if as_of else None)
    if corrections_only:
        from app.services.cutting_history import corrections
        return corrections(value, history_page or 1, expected_version)
    if history_page is not None:
        from app.services.cutting_history import production
        if history_task_id and not history_document_id:
            docs = {d['document_id']: d for d in value['documents']}
            history_document_id = workspace.daily_document(docs, history_task_id, value['as_of']) or ''
        result = production(value, history_page, expected_version, history_document_id)
        if history_task_id:
            result['daily_document_id'] = history_document_id or None
        return result
    return value


def report_permission(db, line_id, body, action):
    if action == 'review': return 'report_review'
    if action in {'void', 'discard'}:
        document=reporting.documents(reporting.events(db, line_id)).get(body.document_id)
        c.require(document is not None, '原记录不存在', 404)
        entry=(document['posted'] or document['draft'] or document['history'][0])['data']['entry']
        kind=entry['kind']
    else: kind=body.entry.kind
    return {'handover': 'handover_write', 'return': 'return_write', 'accept': 'acceptance_write'}.get(kind, 'report_write')


@router.post('/orders/{line_id}/reports/{action}')
def production_command(line_id: str, action: Literal['save', 'post', 'void', 'review', 'discard'], body: dict, db: Db, user: User,
                       paged_history: bool = False, as_of: ps.BusinessDate | None = None):
    c.authorize(user, body.get('factory_id', ''))
    orders_ready(db)
    c.require(reporting.schema_ready(db.connection()), '每日填数需先完成 0155 显式迁移', 503)
    parsed=(rs.ReportCommand if action in {'save','post'} else rs.ReportDecision).model_validate(body)
    c.authorize(user, parsed.factory_id, report_permission(db, line_id, parsed, action))
    c.command(db, user, parsed, 'report-'+action+':'+line_id, lambda: reporting.apply(db, user, line_id, parsed, action))
    db.expire_all()
    value = reporting.view(db, line_id, as_of.isoformat() if as_of else None)
    if paged_history:
        from app.services.cutting_history import production
        return production(value, focus=parsed.document_id)
    return value


@router.post('/orders/{line_id}/report-operations/recover')
def recover_production(line_id: str, body: rs.RecoverReport, db: Db, user: User):
    identity=s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id','operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作记录需先完成迁移', 503)
    action='report-'+body.action+':'+line_id
    try:
        parsed=(rs.ReportCommand if body.action in {'save','post'} else rs.ReportDecision).model_validate(body.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, action, invalid_payload=body.command)
    return orders.recover_operation(db, user, parsed, action)


@router.post('/report-batches')
def post_report_batch(body: report_batches.Submit, db: Db, user: User):
    c.authorize(user, body.factory_id, 'handover_write' if body.kind == 'handover' else 'report_write')
    orders_ready(db)
    c.require(reporting.schema_ready(db.connection()), '每日填数需先完成 0155 显式迁移', 503)
    return c.command(db, user, body, report_batches.ACTION, lambda: report_batches.submit(db, user, body))


@router.post('/report-batches/recover')
def recover_report_batch(body: report_batches.Recover, db: Db, user: User):
    c.authorize(user, body.command.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作记录需先完成迁移', 503)
    return orders.recover_operation(db, user, body.command, report_batches.ACTION)


@router.post('/material-requests/preview')
def preview_order_materials(body: direct_requests.Selection, db: Db, user: User, factory_id: str = ''):
    c.authorize(user, factory_id, 'material_request')
    orders_ready(db)
    return direct_requests.prepare(db, body)[0]


@router.post('/material-requests/submit')
def request_order_materials(body: direct_requests.Submit, db: Db, user: User):
    c.authorize(user, body.factory_id, 'material_request')
    orders_ready(db)
    return c.command(db, user, body, 'order-materials', lambda: direct_requests.submit(db, user, body))


@router.post('/material-requests/recover')
def recover_order_materials(body: direct_requests.Submit, db: Db, user: User):
    c.authorize(user, body.factory_id)
    orders_ready(db)
    return orders.recover_operation(db, user, body, 'order-materials')


@router.get('/warehouse-materials')
def warehouse_materials(db: Db, user: User, factory_id: str = '', q: str = Query('', max_length=80), page: int = Query(1, ge=1)):
    from app.services import cutting_materials as materials
    c.authorize(user, factory_id)
    orders_ready(db)
    return materials.catalog(db, q, page)


@router.get('/orders/{line_id}/materials')
def order_materials(line_id: str, db: Db, user: User, factory_id: str = ''):
    from app.services import cutting_materials as materials
    c.authorize(user, factory_id)
    orders_ready(db)
    return dict(materials.read(db, line_id), receiver=materials.receiver(user))


@router.post('/orders/{line_id}/materials/{action}')
def material_command(line_id: str, action: Literal['request', 'receive', 'void', 'close', 'reuse'], body: dict, db: Db, user: User):
    from app.services import cutting_materials as materials, cutting_material_schemas as ms
    c.authorize(user, body.get('factory_id', ''), 'material_request' if action in {'request', 'close', 'reuse'} else 'material_receive')
    orders_ready(db)
    parsed = ms.command_model(action, body).model_validate(body)
    return c.command(db, user, parsed, 'material-'+action+':'+line_id, lambda: materials.execute(db, user, line_id, parsed, action))


@router.post('/orders/{line_id}/material-operations/recover')
def recover_material_operation(line_id: str, body: dict, db: Db, user: User):
    from app.services import cutting_material_schemas as ms
    parsed = ms.RecoverMaterial.model_validate(body)
    identity = s.OperationIdentity.model_validate({key: parsed.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作记录需先完成迁移', 503)
    action = 'material-'+parsed.action+':'+line_id
    model = ms.command_model(parsed.action, parsed.command)
    try:
        original = model.model_validate(parsed.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, action, invalid_payload=parsed.command)
    return orders.recover_operation(db, user, original, action)


@router.get('/orders/{line_id}/usage')
def material_usage(line_id: str, db: Db, user: User, factory_id: str = '', with_costs: bool = False):
    c.authorize(user, factory_id, 'cost_read' if with_costs else 'read')
    orders_ready(db)
    return usage.read(db, line_id, show_costs=with_costs)


@router.get('/orders/{line_id}/closing-preview')
def closing_preview(line_id: str, db: Db, user: User, month: str = Query(..., min_length=7, max_length=7),
                    factory_id: str = '', with_costs: bool = False,
                    history_page: int | None = Query(None, ge=1),
                    history_scope: Literal['all', 'opening', 'period'] = 'all',
                    expected_history_token: str | None = Query(None, max_length=64)):
    from app.services import cutting_closing
    c.authorize(user, factory_id, 'cost_read' if with_costs else 'read')
    orders_ready(db)
    value = cutting_closing.read(db, line_id, month, show_costs=with_costs)
    if history_page is not None:
        from app.services.cutting_history import closing
        return closing(value, history_page, history_scope, expected_history_token)
    return value


@router.get('/orders/{line_id}/usage-balance')
def usage_balance(line_id: str, db: Db, user: User, day: ps.BusinessDate, issue_id: str, factory_id: str = '', document_id: str = ''):
    c.authorize(user, factory_id)
    orders_ready(db)
    return usage.balance_preview(db, line_id, issue_id, day, document_id=document_id)


@router.post('/orders/{line_id}/usage/{action}')
def usage_command(line_id: str, action: Literal['post', 'void', 'review', 'price', 'correct', 'allocate'], body: dict, db: Db, user: User):
    c.authorize(user, body.get('factory_id', ''), 'allocation_confirm' if action == 'allocate' else 'cost_write' if action == 'price' else 'usage_review' if action == 'review' else 'usage_write')
    if action in {'price', 'allocate'}:
        c.authorize(user, body.get('factory_id', ''), 'cost_read')
    orders_ready(db)
    model = us.CostAllocation if action == 'allocate' else us.UsageCorrection if action == 'correct' else us.UsageCommand if action == 'post' else us.BatchCost if action == 'price' else us.UsageDecision
    parsed = model.model_validate(body)
    return c.command(db, user, parsed, 'usage-'+action+':'+line_id, lambda: usage.execute(db, user, line_id, parsed, action))


@router.post('/orders/{line_id}/usage-operations/recover')
def recover_usage(line_id: str, body: us.RecoverUsage, db: Db, user: User):
    identity = s.OperationIdentity.model_validate({key: body.command.get(key) for key in ('factory_id', 'operation_id')})
    c.authorize(user, identity.factory_id)
    c.require(c.schema_ready(db.connection()), '裁床操作记录需先完成迁移', 503)
    action = 'usage-'+body.action+':'+line_id
    model = us.CostAllocation if body.action == 'allocate' else us.UsageCorrection if body.action == 'correct' else us.UsageCommand if body.action == 'post' else us.BatchCost if body.action == 'price' else us.UsageDecision
    try:
        original = model.model_validate(body.command)
    except ValidationError:
        return orders.recover_operation(db, user, identity, action, invalid_payload=body.command)
    return orders.recover_operation(db, user, original, action)
