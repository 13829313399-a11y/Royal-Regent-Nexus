from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from datetime import date
from uuid import UUID
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, can, get_current_user
from app.schemas.warehouse_operations import WarehouseDocumentRequest, WarehouseLocationSave, WarehouseBulkIssue
from app.schemas.semi_master import SemiCatalogCommand, SemiLocationBatch, SemiMasterSave
from app.schemas.semi_inventory_setup import SemiCountAction, SemiCountCreate
from app.schemas.semi_closing import PeriodLock, PeriodUnlock
from app.services import warehouse_locations
from app.services import warehouse_operations as service
from app.services import semi_master
from app.services import semi_stock_controls
from app.services import semi_closing, semi_closing_export, semi_inventory_setup, semi_queries, semi_release_import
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
    if warehouse == 'semi' and factory_id != service.FACTORY:
        raise HTTPException(422, '半成品仓目前仅适用于华康 C，请明确选择厂区')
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
    if warehouse == 'semi' or include_cutting_returns:
        with service.read_snapshot(db) as reader:
            data = service.workspace(reader, warehouse, include_cutting_returns=include_cutting_returns,
                                     include_order_progress=include_order_progress)
            if warehouse == 'semi':
                data['master_records'] = semi_master.catalog(reader)
    else:
        data = service.workspace(db, warehouse, include_order_progress=include_order_progress)
    if warehouse == 'semi':
        # Payload is a ledger projection of JSON scalar fields; no duplicate
        # FastAPI recursive encoding for the legacy full response.
        return JSONResponse({**data,'permissions':permissions},headers={'Cache-Control':'no-store'})
    return {**data, 'permissions': permissions}


@router.post('/{warehouse}/documents')
def post(warehouse: Warehouse, payload: WarehouseDocumentRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    permissions = capabilities(actor, warehouse, payload.factory_id)
    correction_kinds = {'CORRECTION', 'LOCATION_BIND'} | semi_stock_controls.KINDS
    action = 'quality' if payload.kind == 'QUALITY' else 'correct' if payload.kind in correction_kinds else 'operate'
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
    semi_master_access(actor, payload.factory_id, write=True)
    return warehouse_locations.save_semi(db, actor, payload)


def semi_master_access(actor, factory_id, *, write=False):
    permissions = capabilities(actor, 'semi', factory_id)
    if not permissions['read'] or (write and not permissions['master']):
        raise HTTPException(403, '无半成品仓基础资料' + ('维护' if write else '查询') + '权限')
    return permissions['master']


@router.get('/semi/master')
def list_semi_master(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    can_manage = semi_master_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        return {'records': semi_master.catalog(reader), 'locations': warehouse_locations.catalog(reader, 'semi'),
                'can_manage': can_manage}


@router.post('/semi/master')
def save_semi_master(payload: SemiMasterSave, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return semi_master.save(db, actor, payload)


@router.post('/semi/master/process-states/presets')
def seed_semi_process_states(payload: SemiCatalogCommand, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return semi_master.create_presets(db, actor, payload)


@router.post('/semi/locations/bulk')
def save_semi_locations(payload: SemiLocationBatch, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_master_access(actor, payload.factory_id, write=True)
    return warehouse_locations.save_semi_batch(db, actor, payload)


def semi_access(actor, factory_id, *, write=False):
    perms = capabilities(actor, 'semi', factory_id)
    if not perms['read'] or (write and not perms['operate']):
        raise HTTPException(403, '无半成品仓收发' + ('操作' if write else '查询') + '权限')
    return perms


@router.get('/semi/documents')
def semi_documents(factory_id: str, view: Literal['activity', 'movements'] = 'activity',
                   kind: str = Query('', max_length=32), actor: str = Query('', max_length=128),
                   state: Literal['', 'ACTIVE', 'REVERSED'] = '', date_from: date | None = None,
                   date_to: date | None = None, search: str = Query('', max_length=128),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100),
                   db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    perms = semi_access(user, factory_id)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, '开始日期不能晚于结束日期')
    with service.read_snapshot(db) as reader:
        result = semi_queries.page(reader, view, kind, actor, state, str(date_from or ''), str(date_to or ''),
                                   search, page, page_size)
    return {**result, 'permissions': perms}


@router.get('/semi/documents/export')
def semi_movement_export(factory_id:str, kind:str=Query('',max_length=32), actor:str=Query('',max_length=128),
                         state:Literal['','ACTIVE','REVERSED']='', date_from:date|None=None,date_to:date|None=None,
                         search:str=Query('',max_length=128),version:int=Query(...,ge=0),
                         db:Session=Depends(get_db),user:AuthContext=Depends(get_current_user)):
    semi_access(user,factory_id)
    if date_from and date_to and date_from>date_to:raise HTTPException(422,'开始日期不能晚于结束日期')
    from io import BytesIO
    from decimal import Decimal
    from openpyxl import Workbook
    with service.read_snapshot(db) as reader:
        report=semi_queries.page(reader,'movements',kind,actor,state,str(date_from or ''),str(date_to or ''),search,1,None)
    if report['revision']!=version:raise HTTPException(409,'收发记录已变化，请刷新后导出')
    wb=Workbook();ws=wb.active;ws.title='收发记录'
    labels={'RECEIPT':'入库','ISSUE':'领料出库','RETURN':'退料入库','TRANSFER':'调仓','CORRECTION':'冲销','PROCESS_SEND':'加工发出',
            'PROCESS_RETURN':'加工回货','PACK_SEND':'包装发出','PACK_RECEIVE':'包装签收','DEFECT_RETURN':'不良退回',
            'REWORK_SEND':'送修发出','REWORK_RETURN':'返修回仓','DEFECT_TO_NORMAL':'不良转正常','DEFECT_SCRAP':'不良核损',
            'OPENING':'期初库存','STOCKTAKE':'盘点调整'}
    # Keep the actual paper reference distinct from system identifiers; never fabricate a voucher.
    refs={r['id']:r for r in report['related']+report['rows']}
    ws.append(['业务日','登记时间','原业务','来源凭证','来源行','产品编码','产品名称','加工状态','原单位','动作量','库存影响','转出 / 原仓位','转入 / 入库仓位','冲销状态','经办人','对方 / 去向','原申请或原业务凭证','原行号','原单系统标识','配套组标识','本行系统标识','登记序','原批来源凭证','生产单号','转出量','转入量'])
    for row in report['rows']:
        d=row['data']; reverse=row['kind']=='CORRECTION'
        original=refs.get(d.get('original_id'),{}) if reverse else row
        data=original.get('data') or d; snap=original.get('batch_snapshot') or row.get('batch_snapshot') or {}
        action=data.get('kind') if reverse and original else d.get('reversed_kind') if reverse else row['kind']
        action=action or d.get('reversed_kind') or row['kind']
        q=Decimal(d.get('quantity') or '0');direction=-1 if reverse else 1
        if action in ('TRANSFER','PACK_RECEIVE','DEFECT_TO_NORMAL'):effect=Decimal(0)
        elif action in ('RECEIPT','PROCESS_RETURN','RETURN','DEFECT_RETURN','REWORK_RETURN','OPENING'):effect=q*direction
        elif action in ('ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP'):effect=-q*direction
        elif action=='STOCKTAKE':effect=q*direction
        else:effect=None
        outgoing=action in ('ISSUE','PROCESS_SEND','PACK_SEND','REWORK_SEND','DEFECT_SCRAP','TRANSFER','DEFECT_TO_NORMAL')
        incoming=action in ('RECEIPT','PROCESS_RETURN','RETURN','DEFECT_RETURN','REWORK_RETURN','OPENING','TRANSFER','DEFECT_TO_NORMAL')
        src=(snap.get('location_label') or snap.get('location') or data.get('location','')) if outgoing else ''
        dest=data.get('location','') if incoming else ''
        if reverse:src,dest=dest,src
        associated=refs.get(data.get('original_id') or data.get('task_id'),{})
        assocdata=associated.get('data',{})
        paper=data.get('source_no',''); line=data.get('source_line','')
        if reverse:
            assocdata=data; associated=original
            paper=d.get('source_no','');line=d.get('source_line','')
        ws.append([row['business_date'],row['occurred_at'],('冲销 / ' if reverse else '')+labels.get(action,action),
            paper,line,d.get('item_code') or data.get('item_code') or snap.get('item_code',''),d.get('item_name') or snap.get('item_name',''),
            d.get('process_state') or snap.get('process_state',''),d.get('unit') or snap.get('unit',''),q*direction,effect,src,dest,
            '已冲销' if row.get('reversed') else '反向冲销' if reverse else '有效',row['actor_name'],
            data.get('counterparty',''),assocdata.get('source_no',''),assocdata.get('source_line',''),
            associated.get('id') or data.get('original_id') or data.get('task_id',''),data.get('bulk_request_id',''),row['id'],row['sequence'],
            snap.get('source_no',''),data.get('production_no') or snap.get('production_no',''),
            q if action=='TRANSFER' else None,q if action=='TRANSFER' else None])
        for c in ws[ws.max_row]:
            if isinstance(c.value,str):c.data_type='s'
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    f=BytesIO();wb.save(f)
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
                          confirmed: bool = Form(False),
                          defaults: semi_release_import.Defaults = Depends(semi_release_defaults),
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    semi_access(actor, factory_id, write=True)
    return semi_release_import.apply_import(db, actor, file.filename, file.file.read(semi_release_import.MAX_BYTES + 1),
                                            defaults, request_id, token, confirmed)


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
def semi_inventory_workspace(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms = semi_inventory_access(actor, factory_id)
    with service.read_snapshot(db) as reader:
        return {**semi_inventory_setup.workspace(reader), 'permissions': perms}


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
    semi_inventory_access(actor, factory_id, 'correct')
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


from app.services import semi_unfinished

@router.get('/semi/inventory-setup/unfinished')
def semi_unfinished_view(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    perms=semi_inventory_access(actor,factory_id)
    with service.read_snapshot(db) as reader:
        return {**semi_unfinished.view(reader),'permissions':perms}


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
    semi_inventory_access(actor, payload.factory_id, 'correct' if payload.action == 'POST' else 'operate')
    return semi_inventory_setup.act_count(db, actor, identifier, payload)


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
        return {**semi_closing.records(full, selected,historical), 'permissions': perms}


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
from app.schemas.semi_fees import FeeCommand
from app.services import semi_fees

def semi_fee_permissions(actor,factory_id):
    p=capabilities(actor,'semi',factory_id)
    return {'read':p['read'] and (p['master'] or p['correct']),
            'maintain':p['read'] and p['master'],'confirm':p['read'] and p['correct']}

@router.get('/semi/fees')
def semi_fee_view(factory_id: str, processor_id: str='', date_from: str='', date_to: str='', month: str='', archive_version: str='', task_id: str='',
                  db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:raise HTTPException(403,'无加工费用查看权限')
    with service.read_snapshot(db) as reader:
        report,_=semi_fees.signed_view(reader,month,archive_version or None,processor_id) if month else (None,None)
        if month and task_id:raise HTTPException(422,'签版按月份及加工厂查询；原单明细在签版中核对')
        if archive_version and not month:raise HTTPException(422,'签版查询必须明确月份')
        if report is None:
            if month:
                first,limit=semi_closing.bounds(month)
                from datetime import timedelta
                date_from,date_to=first,(date.fromisoformat(limit)-timedelta(days=1)).isoformat()
            report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id)
        return JSONResponse({**report,'permissions':p},headers={'Cache-Control':'no-store'})

@router.post('/semi/fees')
def semi_fee_command(payload: FeeCommand, db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,payload.factory_id)
    role='confirm' if payload.action in ('CONFIRM','UNCONFIRM','VOID_DEDUCTION') else 'maintain'
    if not p[role]:raise HTTPException(403,'无加工费用本项权限')
    return semi_fees.command(db,actor,payload)

@router.get('/semi/fees/export')
def semi_fee_export(factory_id: str, processor_id: str='', date_from: str='', date_to: str='', month: str='', archive_version: str='', task_id: str='',
                    version: int=Query(...,ge=0), db: Session=Depends(get_db), actor: AuthContext=Depends(get_current_user)):
    p=semi_fee_permissions(actor,factory_id)
    if not p['read']:raise HTTPException(403,'无加工费用下载权限')
    with service.read_snapshot(db) as reader:
        report,original=semi_fees.signed_view(reader,month,archive_version or None,processor_id) if month else (None,None)
        if month and task_id:raise HTTPException(422,'签版按月份及加工厂查询；原单明细在签版中核对')
        if archive_version and not month:raise HTTPException(422,'签版下载必须明确月份')
        if report is None:
            if month:
                first,limit=semi_closing.bounds(month)
                from datetime import timedelta
                date_from,date_to=first,(date.fromisoformat(limit)-timedelta(days=1)).isoformat()
            report=semi_fees.view(reader,processor_id=processor_id,date_from=date_from,date_to=date_to,task_id=task_id)
    if report.get('archive_status')=='LEGACY_NO_SNAPSHOT':raise HTTPException(409,'该旧锁无加工费用签时原件，不能重算冒充')
    if report['revision']!=version:raise HTTPException(409,'费用数据已变化，请刷新后下载')
    return Response(original or semi_fees.workbook(report),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="semi-fees.xlsx"','Cache-Control':'no-store'})
