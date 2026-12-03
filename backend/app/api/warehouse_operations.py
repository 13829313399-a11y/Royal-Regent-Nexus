from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from datetime import date
from uuid import UUID
from fastapi.responses import Response
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, can, get_current_user
from app.schemas.warehouse_operations import WarehouseDocumentRequest, WarehouseLocationSave, WarehouseBulkIssue
from app.services import warehouse_locations
from app.services import warehouse_operations as service
from app.core.time import business_now
from app.schemas.fabric_inventory_setup import CountCreate, CountAction
from app.schemas.fabric_receiving import ReceiptMetadataRequest
from app.services import fabric_inventory_setup as setup
from app.services import fabric_legacy_stock
from app.services import fabric_subcontract
from app.schemas import fabric_subcontract as subcontract_forms

router = APIRouter(prefix='/api/warehouse-operations', tags=['warehouse-operations'])
Warehouse = Literal['fabric', 'semi']


from app.schemas.fabric_issue_groups import GroupSave, GroupPreview, GroupIssue, GroupRecovery
from app.services import fabric_issue_groups


def group_access(actor, factory_id):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions['operate']:
        raise HTTPException(403, '无布料仓配套发料权限')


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
    return {action: can(actor, f'{family}:{action}', factory_id, 'pmc-warehouse')
            for action in ('read', 'operate', 'quality', 'correct', 'master')}


def setup_access(actor, factory_id, action='read'):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions[action]:
        raise HTTPException(403, '无布料仓本项权限；期初和盘点入账需要库存更正权限')
    return permissions


def receipt_metadata_access(actor, factory_id):
    permissions = capabilities(actor, 'fabric', factory_id)
    if not permissions['read'] or not permissions['correct']:
        raise HTTPException(403, '更正入库标识需要当前布料仓更正权限')


@router.get('/fabric/receipt-metadata')
def receipt_metadata(factory_id: str, receipt_id: str | None = Query(None, max_length=64),
                     batch_id: str | None = Query(None, max_length=64),
                     db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    receipt_metadata_access(actor, factory_id)
    from app.services.fabric_receipt_metadata import preview
    with service.read_snapshot(db) as reader:
        return preview(reader, receipt_id, batch_id)


@router.post('/fabric/receipt-metadata')
def correct_receipt_metadata(payload: ReceiptMetadataRequest, db: Session = Depends(get_db),
                             actor: AuthContext = Depends(get_current_user)):
    receipt_metadata_access(actor, payload.factory_id)
    from app.services.fabric_receipt_metadata import correct
    return correct(db, actor, payload)


def processor_access(actor, factory_id):
    return all(can(actor, 'fabric_warehouse:' + action, factory_id, 'pmc-warehouse') for action in ('read', 'import'))


@router.get('/fabric/subcontract')
def subcontract_workspace(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms = setup_access(actor, factory_id)
    return {**fabric_subcontract.workspace(db), 'can_operate': perms['operate'], 'can_correct': perms['correct'],
            'can_manage': processor_access(actor, factory_id)}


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


@router.post('/fabric/subcontract/orders')
def subcontract_order(payload: subcontract_forms.Order, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'operate')
    return fabric_subcontract.execute(db, actor, payload)


@router.post('/fabric/subcontract/orders/{order_id}/actions')
def subcontract_action(order_id: str, payload: subcontract_forms.Action, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'correct' if payload.kind == 'VOID' else 'operate')
    return fabric_subcontract.execute(db, actor, payload, order_id)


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


@router.post('/fabric/inventory-setup/counts/{identifier}')
def act_count(identifier: str, payload: CountAction, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    setup_access(actor, payload.factory_id, 'correct' if payload.action == 'POST' else 'operate')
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
def pending_requests(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    if not capabilities(actor, 'fabric', factory_id)['read']:
        raise HTTPException(403, '无当前仓库收发查询权限')
    from app.services.fabric_pending_requests import summary
    from fastapi.responses import JSONResponse
    return JSONResponse(summary(db), headers={'Cache-Control': 'no-store'})


@router.get('/{warehouse}')
def workspace(warehouse: Warehouse, factory_id: str, include_cutting_returns: bool = False, include_order_progress: bool = False,
              db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, factory_id)
    if not permissions['read']:
        raise HTTPException(403, '无当前仓库收发查询权限')
    if warehouse == 'fabric' and include_cutting_returns:
        with service.read_snapshot(db) as reader:
            data = service.workspace(reader, warehouse, include_cutting_returns=True,
                                     include_order_progress=include_order_progress)
        return {**data, 'permissions': permissions}
    return {**service.workspace(db, warehouse, include_cutting_returns=include_cutting_returns,
                                include_order_progress=include_order_progress), 'permissions': permissions}


@router.post('/{warehouse}/documents')
def post(warehouse: Warehouse, payload: WarehouseDocumentRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    action = 'quality' if payload.kind == 'QUALITY' else 'correct' if payload.kind in {'CORRECTION', 'LOCATION_BIND'} else 'operate'
    if not permissions['read'] or not permissions[action]:
        raise HTTPException(403, '无当前仓库本项操作权限')
    return service.post(db, actor, warehouse, payload)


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
