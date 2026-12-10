"""Customer-scoped PO prices: authenticated download and atomic versioned import."""
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, get_current_user, now_text
from app.services.business_authz import has_permission_for_departments
from app.services.customer_order_ledger import actor_name
from app.api.customer_order import _ensure_customer_factory, _ensure_customer_order_permission
from app.models.customer_order_prices import CustomerPOPriceReference
from app.services import customer_order_prices as prices
from app.services.customer_order_jobs import run_order_job, order_job_request

router = APIRouter(prefix='/api/customer-order-prices', tags=['customer-order-prices'], dependencies=[Depends(order_job_request)])


def guard(db, user, factory_id, customer_code, action='read'):
    _ensure_customer_factory(customer_code, factory_id)
    _ensure_customer_order_permission(db, user, 'customer_order:' + action, factory_id)


def ready(db):
    if 'customer_po_price_references' not in inspect(db.connection()).get_table_names():
        raise HTTPException(503, '客户 PO 单价功能尚未更新数据库，请联系管理员执行迁移 20261208_po_prices')


def receipt(current):
    return dict(revision=current.revision, file_name=current.file_name, count=len(current.entries), updated_at=current.created_at) if current else dict(revision=0, file_name='', count=0, updated_at='')


@router.get('/{customer_code}')
def status(customer_code: str, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    guard(db, user, factory_id, customer_code)
    ready(db)
    return {**receipt(prices.latest(db, factory_id, customer_code)), 'can_write': has_permission_for_departments(user, 'customer_order:write', factory_id, ('sales-business',))}


@router.get('/{customer_code}/template')
def template(customer_code: str, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    guard(db, user, factory_id, customer_code)
    return download(prices.TEMPLATE.read_bytes(), '客户PO单价填写模板.xlsx')


def download(content, name):
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(name), 'Cache-Control': 'no-store'})


@router.get('/{customer_code}/current')
def original(customer_code: str, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    guard(db, user, factory_id, customer_code)
    ready(db)
    current = prices.latest(db, factory_id, customer_code)
    if not current: raise HTTPException(404, '尚未导入客户 PO 单价')
    return download(current.content, current.file_name)


@router.post('/{customer_code}')
async def upload(customer_code: str, request: Request, factory_id: str = Form(...), expected_revision: int = Form(..., ge=0),
    file: UploadFile = File(...), db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    if request.headers.get('X-Customer-PO-Prices') != '1': raise HTTPException(403, '请从客户订单中心导入单价')
    guard(db, user, factory_id, customer_code, 'write')
    guard(db, user, factory_id, customer_code)
    ready(db)
    name = Path((file.filename or '').replace('\\', '/')).name
    if not name.lower().endswith('.xlsx'): raise HTTPException(400, '请上传填写后的 XLSX 单价模板')
    content = await file.read(prices.MAX_BYTES + 1)
    entries = await run_order_job(prices.parse_po_price_reference, content, db=db)
    user = get_current_user(request, db)
    guard(db, user, factory_id, customer_code, 'write')
    guard(db, user, factory_id, customer_code)
    current = prices.latest(db, factory_id, customer_code)
    if (current.revision if current else 0) != expected_revision:
        raise HTTPException(409, '单价参照已被其他人更新，请刷新并下载当前表核对后重试')
    saved = CustomerPOPriceReference(factory_id=factory_id, customer_code=customer_code, revision=expected_revision+1,
        file_name=name[:255], sha256=sha256(content).hexdigest(), actor=actor_name(user), created_at=now_text(), entries=entries, content=content)
    db.add(saved)
    result = receipt(saved)
    try: db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '单价参照已更新，请刷新后重试') from exc
    return result
