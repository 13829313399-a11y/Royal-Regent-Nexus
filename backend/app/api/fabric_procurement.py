from pathlib import PurePath
from typing import Literal
from uuid import UUID
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy.orm import Session
import json

from app.db import get_db
from app.services.auth import AuthContext, can, get_current_user
from app.services import fabric_procurement as service
from app.services import fabric_procurement_tracking as tracking
from app.services import fabric_receiving as receiving
from app.services import fabric_authorization
from app.services.fabric_procurement_parser import MAX_FILE_BYTES, parse_workbook, parse_source_feed
from app.schemas.fabric_procurement import SourcePreviewRequest, SourceApplyRequest, ReviewChangesRequest, WithdrawImportRequest
from app.schemas.fabric_receiving import ReceiptRollCheckRequest, ReceiveManualRequest, ReceiveSourceRequest, ReceiveSourcesRequest, ReverseReceiptRequest
from app.schemas.fabric_master import ResolveChaseRequest
from app.services.fabric_sources import SourceInput, create_source

router = APIRouter(prefix="/api/fabric-warehouse/procurement", tags=["fabric-warehouse"])


def authorize(db, actor, factory_id, action):
    service.require_factory(factory_id)
    permissions = ["fabric_warehouse:read"] + ([f"fabric_warehouse:{action}"] if action in {"import", "receive"} else [])
    if not all(can(actor, permission, factory_id, "pmc-warehouse") for permission in permissions):
        raise HTTPException(403, "无华康 C 布料仓当前操作权限，请核对仓库身份与授权")


def can_receive_pending_purchase(actor, factory_id):
    return all(can(actor, permission, factory_id, 'pmc-warehouse') for permission in
               ('fabric_warehouse:receive', 'fabric_operations:read', 'fabric_operations:operate'))


def read_source(file):
    content = file.file.read(MAX_FILE_BYTES + 1)
    filename = PurePath((file.filename or "采购来源.xlsx").replace("\\", "/")).name
    if len(filename) > 255:
        raise HTTPException(422, "文件名过长")
    return filename, content


@router.post("/imports/preview")
def preview_import(factory_id: str = Form(...), scope: Literal["PENDING", "RETURNED", "ALL", "TRACKING"] = Form("TRACKING"),
                         offset: int = Form(0, ge=0), limit: int = Form(100, ge=1, le=200),
                         action: Literal["ALL", "NEW", "UPDATE", "UNCHANGED", "BLOCKED", "EXCLUDED"] = Form("ALL"), file: UploadFile = File(...),
                         db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "import")
    filename, content = read_source(file)
    parsed = parse_workbook(filename, content, scope)
    return service.preview(db, parsed, actor.id, offset=offset, limit=limit, action=action)


@router.post("/imports/apply")
def apply_import(factory_id: str = Form(...), scope: Literal["PENDING", "RETURNED", "ALL", "TRACKING"] = Form("TRACKING"),
                       preview_token: str = Form(..., min_length=64, max_length=64), request_id: UUID = Form(...),
                       confirmed: bool = Form(False), acknowledge_excluded: bool = Form(False), file: UploadFile = File(...),
                       customer_choices: str = Form("{}", max_length=1_000_000),
                       db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "import")
    filename, content = read_source(file)
    try:
        choices = json.loads(customer_choices)
    except ValueError as exc:
        raise HTTPException(422, "客户核对内容无效，请重新预览") from exc
    if not isinstance(choices, dict) or any(len(k) > 140 or not isinstance(v, str) or not v or len(v) > 255 for k, v in choices.items()):
        raise HTTPException(422, "客户核对内容无效，请重新预览")
    return service.apply(db, parse_workbook(filename, content, scope), actor, filename, str(request_id), preview_token,
                         confirmed=confirmed, acknowledge_excluded=acknowledge_excluded, customer_choices=choices)


@router.post("/lines/manual")
def add_manual_source(payload: SourceInput, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "receive")
    return create_source(db, actor, payload)


@router.get("/lines")
def lines(factory_id: str, status: Literal["PENDING", "RETURNED", "ALL"] = "PENDING", search: str = Query("", max_length=128),
          view: Literal["OUTSTANDING", "NOT_ARRIVED", "PARTIAL", "ARRIVAL_REVIEW", "CHANGED", "OVERDUE", "DUE_TODAY", "AWAITING_DATE", "QUANTITY_REVIEW"] | None = None,
          offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
          supplier: str = Query("", max_length=255), unit: str = Query("", max_length=32),
          source_category: Literal["", "PURCHASE", "SUPPLEMENT"] = "", category: Literal["", "FABRIC", "ACCESSORY", "THREAD", "UNCLASSIFIED"] = "",
          source_type: Literal["", "PURCHASE", "LOCAL", "CUSTOMER"] = "", usage: Literal["", "LOCAL_FACTORY", "INDONESIA"] = "",
          promise_from: date | None = None, promise_to: date | None = None,
          order_no: str = Query("", max_length=128), production_no: str = Query("", max_length=128), material_code: str = Query("", max_length=128), style_no: str = Query("", max_length=128),
          purchase_id: str = Query("", max_length=64), located_order_no: str = Query("", max_length=128),
          import_batch: str = Query("", max_length=64), quantity_review: Literal["", "REVIEW", "KNOWN"] = "",
          group_by: Literal["", "MATERIAL"] = "", group_key: str = Query("", max_length=64),
          sort: Literal["UPDATED", "OVERDUE", "PROMISE", "ORDER", "SUPPLIER", "QUANTITY_ASC", "QUANTITY_DESC"] = "UPDATED",
          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "read")
    filters = {"supplier": supplier, "unit": unit, "source_category": source_category, "category": category, "source_type": source_type, "usage": usage,
        "promise_from": promise_from.isoformat() if promise_from else None, "promise_to": promise_to.isoformat() if promise_to else None,
        "order_no": order_no, "production_no": production_no, "material_code": material_code, "style_no": style_no, "import_batch": import_batch, "quantity_review": quantity_review, "group_key": group_key,
        "purchase_id": purchase_id, "located_order_no": located_order_no}
    return {**service.list_lines(db, status, search, offset, limit, view, filters, sort, group_by),
            'can_receive': receiving.schema_ready(db) and can(actor, 'fabric_warehouse:receive', factory_id, 'pmc-warehouse'),
            'can_receive_pending_purchase': can_receive_pending_purchase(actor, factory_id)}


@router.get("/lines/{line_id}")
def detail(line_id: str, factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "read")
    receiver = can(actor, "fabric_warehouse:receive", factory_id, "pmc-warehouse")
    data = service.line_detail(db, line_id, include_delivery=can(actor, 'fabric_operations:read', factory_id, 'pmc-warehouse'),
                               include_intake_price=receiver)
    return {**data, "can_review": can(actor, "fabric_warehouse:import", factory_id, "pmc-warehouse"),
            "can_receive": receiving.schema_ready(db) and data["active"] and not data["receipt_identity_review_required"] and not data["receipt_quantity_conflict"] and (data["master_material"] or {}).get("status") != "INACTIVE" and receiver}


@router.post("/lines/{line_id}/resolve-chase")
def resolve_chase(line_id: str, payload: ResolveChaseRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "import")
    return receiving.resolve_chase(db, actor, line_id, payload)


@router.post("/lines/{line_id}/receive")
def receive_source(line_id: str, payload: ReceiveSourceRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "receive")
    return receiving.receive(db, actor, line_id, payload)


@router.post("/receipts/batch")
def receive_sources(payload: ReceiveSourcesRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "receive")
    return receiving.receive_many(db, actor, payload)


@router.post('/receipts/roll-check')
def check_receipt_rolls(payload: ReceiptRollCheckRequest, db: Session = Depends(get_db),
                        actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, 'receive')
    if any(not item.source_line_id for item in payload.origins) and not can_receive_pending_purchase(actor, payload.factory_id):
        raise HTTPException(403, '无手录收料权限')
    from app.services.fabric_receipt_roll_check import preview
    receiving.ensure_schema(db)
    return preview(db, payload)


def authorize_manual_receipt(db, actor, factory_id):
    authorize(db, actor, factory_id, 'receive')
    if not can_receive_pending_purchase(actor, factory_id):
        raise HTTPException(403, '采购待核对入库需要布料仓收发登记权限')


@router.get('/receipts/manual/requests/{request_id}')
def manual_receipt_result(request_id: UUID, factory_id: str, response: Response,
                          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize_manual_receipt(db, actor, factory_id)
    from app.services.fabric_manual_receipts import find_by_request
    from app.services.warehouse_operations import read_snapshot
    actor_id = actor.id
    response.headers['Cache-Control'] = 'private, no-store'
    with read_snapshot(db) as reader:
        return {'request_id': str(request_id), 'receipt': find_by_request(reader, actor_id, request_id)}


@router.post('/receipts/manual')
def receive_manual(payload: ReceiveManualRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize_manual_receipt(db, actor, payload.factory_id)
    from app.services.fabric_manual_receipts import receive
    return receive(db, actor, payload)


@router.get("/receipts")
def receipt_history(factory_id: str, search: str = Query("", max_length=128), offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                    supplier: str = Query("", max_length=256), category: Literal["", "FABRIC", "ACCESSORY", "THREAD"] = "",
                    receipt_from: date | None = None, receipt_to: date | None = None, state: Literal["", "ACTIVE", "REVERSED"] = "",
                    sort: Literal["RECEIPT_DESC", "RECEIPT_ASC", "RECORDED_DESC", "SUPPLIER"] = "RECEIPT_DESC",
                    unified: bool = False, channel: Literal['', 'PROCUREMENT', 'HANDOVER', 'MANUAL', 'MANUAL_ENTRY', 'SUBCONTRACT'] = '',
                    purchase_status: Literal['', 'PENDING'] = '', purchase_id: str = Query('', max_length=64), receipt_id: str = Query('', max_length=64),
                    db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "read")
    if receipt_from and receipt_to and receipt_from > receipt_to:
        raise HTTPException(422, "收货开始日期不能晚于结束日期")
    reader, extra = receiving.list_receipts, {}
    if unified or purchase_id or receipt_id:
        from app.services.fabric_receipt_history import list_receipts
        reader, extra = list_receipts, dict(include_operations=can(actor, 'fabric_operations:read', factory_id, 'pmc-warehouse'),
                                            channel=channel, purchase_status=purchase_status, purchase_id=purchase_id, receipt_id=receipt_id)
    from app.services.material_handover_purchase_review import can_link_purchase
    return {**reader(db, search, offset, limit, **extra, supplier=supplier, category=category,
        receipt_from=receipt_from.isoformat() if receipt_from else "", receipt_to=receipt_to.isoformat() if receipt_to else "", state=state, sort=sort),
        'can_link_purchase': (unified or bool(purchase_id or receipt_id)) and can_link_purchase(actor),
        'can_reverse': fabric_authorization.can_correct(actor), 'can_request_reverse': fabric_authorization.can_operate(actor)}


@router.get('/receipts/{receipt_id}/handover-detail')
def read_handover_receipt_detail(receipt_id: str, factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, 'read')
    if not can(actor, 'fabric_operations:read', factory_id, 'pmc-warehouse'):
        raise HTTPException(403, '查询送货单实收需要当前布料仓收发查询权限')
    from app.services.fabric_receipt_history import handover_receipt_detail
    return handover_receipt_detail(db, receipt_id)


def authorize_receipt_reversal(db, actor, factory_id):
    authorize(db, actor, factory_id, 'read')
    if not fabric_authorization.can_correct(actor):
        raise HTTPException(403, '冲销入库需要当前布料仓更正权限')


@router.get('/receipts/{receipt_id}/reversal-preview')
def reversal_preview(receipt_id: str, factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, 'read')
    if not fabric_authorization.can_operate(actor):
        raise HTTPException(403, '无布料仓核对冲销权限')
    from app.services.fabric_receipt_corrections import preview
    return preview(db, receipt_id)


@router.post('/receipts/{receipt_id}/reverse')
def reverse_receipt(receipt_id: str, payload: ReverseReceiptRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize_receipt_reversal(db, actor, payload.factory_id)
    from app.services.fabric_approvals import post
    return post(db, actor, 'RECEIPT', receipt_id, payload, submit=False)


@router.get("/stock")
def stock(factory_id: str, search: str = Query("", max_length=128), offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
          db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "read")
    return receiving.list_stock(db, search, offset, limit)


@router.get("/imports")
def imports(factory_id: str, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
            db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "read")
    service.ensure_schema(db)
    batches = tracking.batches(db)
    latest = next((batch.id for batch in batches if not json.loads(batch.result_json).get("withdrawal")), None)
    can_import = can(actor, "fabric_warehouse:import", factory_id, "pmc-warehouse")
    return {"items": [{**json.loads(batch.result_json), "can_withdraw": batch.id == latest and can_import}
                      for batch in batches[offset:offset + limit]], "offset": offset, "limit": limit, "can_import": can_import}


@router.get("/imports/{batch_id}/withdraw-preview")
def withdraw_preview(batch_id: str, factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, factory_id, "import")
    return tracking.withdrawal_preview(db, batch_id)


@router.post("/imports/{batch_id}/withdraw")
def withdraw_import(batch_id: str, payload: WithdrawImportRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "import")
    return tracking.withdraw(db, actor, batch_id, payload.preview_token, payload.reason, payload.confirmed)


@router.post("/lines/{line_id}/review-changes")
def review_changes(line_id: str, payload: ReviewChangesRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "import")
    return tracking.review_changes(db, actor, line_id, payload.expected_revision)


@router.post("/sources/preview")
def preview_source(payload: SourcePreviewRequest, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                   action: Literal["ALL", "NEW", "UPDATE", "UNCHANGED", "BLOCKED"] = "ALL",
                   db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "import")
    return service.preview(db, parse_source_feed(payload.feed), actor.id, offset=offset, limit=limit, action=action)


@router.post("/sources/apply")
def apply_source(payload: SourceApplyRequest, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    authorize(db, actor, payload.factory_id, "import")
    return service.apply(db, parse_source_feed(payload.feed), actor, "金蝶采购来源-" + payload.feed.snapshot_id,
                         str(payload.request_id), payload.preview_token, confirmed=payload.confirmed, acknowledge_excluded=payload.acknowledge_excluded)
