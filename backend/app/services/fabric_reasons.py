"""华康 C 布料仓常用原因。配置及使用事实独立于库存投影。"""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.core.time import business_now
from app.models.fabric_master import FabricReasonUse, FabricReasonVersion
from app.services.fabric_authorization import FACTORY

# Stable page identifiers are shared by the choices endpoint and the posting services.
# Retired actions are not selectable. Configuring this list cannot open a posting path.
PAGES = {
    'single': ('超收', '单笔入库'), 'batch': ('超收', '批量入库'),
    'roll': ('超发', '逐卷发料'), 'return': ('车间退料', '收发记录 · 车间退料'),
    'count': ('盘点差异', '库存盘点 · 实盘差异'), 'receipt_void': ('更正与冲销', '入库冲销'),
    'void': ('更正与冲销', '单据冲销'), 'sub_void': ('更正与冲销', '委外更正'),
    'pending': ('采购待核对', '无单手动入库'),
    'raw': ('原料退回', '委外 · 原料退回'), 'rework': ('退厂返工', '委外 · 退厂返工'),
    'close': ('损耗或少回', '委外 · 手动结单'),
}
CATEGORIES = ['供应商问题', '数量差异', '生产损耗', '仓储管理', '单据更正', '采购跟进']
PRESETS = [
    (0, 'rework', '尺寸不符'), (0, 'rework', '色差'), (0, 'rework', '做工不符'),
    (1, 'single batch', '整卷送货'), (1, 'single batch', '实测数量差异'),
    (2, 'roll', '整卷发料'), (2, 'roll', '补足损耗'), (2, 'return', '生产余料退回'),
    (0, 'return', '来料不符'), (3, 'count', '实物短少'), (3, 'count', '实物盘盈'),
    (1, 'count', '计量差异'), (4, 'receipt_void void sub_void', '数量登记有误'),
    (4, 'receipt_void void sub_void', '批次选择有误'), (4, 'receipt_void void sub_void', '重复登记'),
    (5, 'pending', '采购单尚未导入'), (5, 'pending', '采购明细待确认'),
    (2, 'raw', '加工余料退回'), (0, 'raw', '原料不符'),
    (2, 'close', '加工损耗'), (2, 'close', '余料不足回仓'),
]


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: str
    request_id: UUID
    revision: int = Field(ge=0, strict=True)
    id: int | None = Field(None, ge=0, strict=True)
    name: str = Field(min_length=1, max_length=14)
    on: StrictBool


class ReasonCommand(Command):
    name: str = Field(min_length=1, max_length=24)
    category_id: int = Field(ge=0, strict=True)
    pages: list[str] = Field(min_length=1, max_length=len(PAGES))
    sort: int = Field(ge=1, le=9999, strict=True)


def ensure_schema(db):
    if db.info.get('fabric_reasons_ready') is db.get_transaction() and db.in_transaction():
        return
    inspector = inspect(db.connection())
    if not all(inspector.has_table(model.__tablename__) for model in (FabricReasonVersion, FabricReasonUse)):
        raise HTTPException(503, '布料仓原因资料尚未升级，请先备份并执行迁移 20261217_fabric_reasons。')
    db.info['fabric_reasons_ready'] = db.get_transaction()


def catalog(db):
    ensure_schema(db)
    last = db.scalar(select(FabricReasonVersion).where(FabricReasonVersion.factory_id == FACTORY)
                     .order_by(FabricReasonVersion.revision.desc()).limit(1))
    if last:
        return json.loads(last.catalog_json)
    return builtins_v1()


def builtins_v1():
    # Version zero is referenced by approvals created before the first edit.
    return dict(revision=0, categories=[dict(id=i, name=name, on=True) for i, name in enumerate(CATEGORIES)],
                reasons=[dict(id=i, name=name, category_id=c, pages=keys.split(), sort=i*10,
                              on=True, origin='系统预设') for i, (c, keys, name) in enumerate(PRESETS, 1)])


def active(data):
    return sorted((r for r in data['reasons'] if r['on'] and data['categories'][r['category_id']]['on']),
                  key=lambda r: (r['sort'], -r['id']))


def choices(db):
    items = active(catalog(db))
    return {key: [r['name'] for r in items if key in r['pages']] for key in PAGES}


def update(data, cmd):
    reason = isinstance(cmd, ReasonCommand)
    items = data['reasons'] if reason else data['categories']
    if data['revision'] != cmd.revision:
        raise HTTPException(409, '原因资料已被修改，请刷新后核对。')
    item = next((r for r in items if r['id'] == cmd.id), None)
    if item is None and cmd.id is not None:
        raise HTTPException(404, '资料已不存在，请重新读取。')
    if re.search(r'[\r\n,，；;]', cmd.name):
        raise HTTPException(422, '名称不能包含换行、逗号或分号。')
    remaining = [r for r in items if r is not item]
    if reason:
        if len(set(cmd.pages)) != len(cmd.pages) or not set(cmd.pages) <= PAGES.keys():
            raise HTTPException(422, '请选择有效且不重复的业务界面。')
        cats = data['categories']
        if cmd.category_id >= len(cats) or (not cats[cmd.category_id]['on'] and
                (cmd.on or not item or item['category_id'] != cmd.category_id)):
            raise HTTPException(422, '请选择已启用的原因分类。')
        for r in remaining:
            if r['name'].casefold() == cmd.name.casefold() and (
                r['category_id'] == cmd.category_id or (cmd.on and r['on'] and set(cmd.pages).intersection(r['pages']))
            ):
                raise HTTPException(422, '同一分类或可用界面已有同名原因，请核对。')
    else:
        if any(c['name'].casefold() == cmd.name.casefold() for c in remaining):
            raise HTTPException(422, '已有同名分类。')
        if not cmd.on and any(r['category_id'] == cmd.id and r['on'] for r in data['reasons']):
            raise HTTPException(409, '请先停用或移走这个分类中启用的原因。')
    if item is None:
        item = dict(id=len(items) + int(reason))
        if reason:
            item['origin'] = '本厂自建'
        items.append(item)
    item.update(name=cmd.name, on=cmd.on)
    if reason:
        item.update(category_id=cmd.category_id, pages=cmd.pages, sort=cmd.sort)
    data['revision'] += 1
    return item['id']


def save(db, actor, cmd):
    from app.services.fabric_procurement import lock_factory
    ensure_schema(db)
    # Serialize catalog edits with postings so each transaction sees one stable list.
    lock_factory(db)
    signature = hashlib.sha256(cmd.model_dump_json().encode()).hexdigest()

    def replay():
        row = db.scalar(select(FabricReasonVersion).where(
            FabricReasonVersion.factory_id == FACTORY, FabricReasonVersion.request_id == str(cmd.request_id)))
        if row:
            if row.actor_id != str(actor.id) or row.request_hash != signature:
                raise HTTPException(409, '此请求编号已用于其他操作。')
            return json.loads(row.catalog_json)

    prior = replay()
    if prior:
        return prior
    data = catalog(db)
    data['saved_id'] = update(data, cmd)
    db.add(FabricReasonVersion(factory_id=FACTORY, revision=data['revision'], request_id=str(cmd.request_id),
                               request_hash=signature, actor_id=str(actor.id), actor_name=actor.display_name,
                               occurred_at=business_now().isoformat(), catalog_json=json.dumps(data, ensure_ascii=False)))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        prior = replay()
        if prior:
            return prior
        raise HTTPException(409, '原因资料已被修改，请刷新后核对。') from None
    return data


@contextmanager
def submitted_catalog(db, proposal):
    # A review may be days after submission. Keep the lookup local to its actual effect.
    # Proposals created before this feature have no reliable classification.
    previous = db.info.get('submitted_reasons')
    db.info['submitted_reasons'] = (proposal.get('reason_revision'),)
    try:
        yield
    finally:
        if previous is None:
            db.info.pop('submitted_reasons', None)
        else:
            db.info['submitted_reasons'] = previous


def evidence_catalog(db, submitted):
    if not submitted:
        return catalog(db)
    ensure_schema(db)
    revision, = submitted
    if revision == 0:
        return builtins_v1()
    row = db.get(FabricReasonVersion, revision)
    if not row or row.factory_id != FACTORY:
        raise HTTPException(503, '缺少提审时的常用原因版本，请核对原始记录。')
    return json.loads(row.catalog_json)


def record(db, page, document_id, day, actor, text, *, reference='', material='', quantity='', unit=''):
    """Only the first complete phrase is a primary reason. Never parse a substring or alter the original."""
    if not text or page not in PAGES:
        return
    primary = re.split(r'[,，;；\n]', text.strip(), maxsplit=1)[0].strip()
    if not primary or len(primary) > 24:
        return
    submitted = db.info.get('submitted_reasons')
    if submitted == (None,):
        return
    txn = db.get_transaction()
    cached = db.info.get('fabric_reason_lookup')
    if not cached or txn is None or txn is not cached[0] or submitted != cached[1]:
        data = evidence_catalog(db, submitted)
        index = {(key, r['name']): r for r in active(data) for key in r['pages']}
        db.info['fabric_reason_lookup'] = (db.get_transaction(), submitted, data, index)
    _, _, data, index = db.info['fabric_reason_lookup']
    item = index.get((page, primary))
    if not item:
        return
    group, label = PAGES[page]
    evidence = dict(name=primary, category=data['categories'][item['category_id']]['name'],
                    category_id=item['category_id'], biz=group, page=label, person=actor.display_name,
                    reference=reference, material=material, amount=quantity, unit=unit, reason=text)
    db.add(FabricReasonUse(document_id=document_id, factory_id=FACTORY, business_date=str(day),
                           reason_id=item['id'], revision=data['revision'],
                           evidence_json=json.dumps(evidence, ensure_ascii=False, default=str)))


def usage(db, month):
    rows = db.scalars(select(FabricReasonUse).where(
        FabricReasonUse.factory_id == FACTORY, FabricReasonUse.business_date.between(month+'-01', month+'-31')
    ).order_by(FabricReasonUse.business_date.desc(), FabricReasonUse.document_id))
    return [dict(id=row.reason_id, doc=row.document_id, date=row.business_date,
                 **json.loads(row.evidence_json)) for row in rows]


def record_operation(db, actor, entry, entries):
    body = entry['data']
    kind = entry['kind']
    original = body.get('original_id', '')
    previous = entries.get(original, {})
    if kind == 'CORRECTION':
        if body.get('manual_receipt_reversal_id') or original.startswith('FR-') or previous.get('kind') == 'RECEIPT':
            page = 'receipt_void'
        else:
            page = 'void'
    elif kind == 'RETURN':
        page = 'return'
    elif kind == 'ISSUE' and body.get('fabric_over_issue'):
        page = 'roll'
    else:
        return
    if group_id := body.get('manual_receipt_reversal_id'):
        # A split intake has one header reason. Its reversal has multiple internal stock postings.
        header = entries.get(group_id, {}).get('data')
        if not header:
            from app.services.fabric_manual_receipts import read_header
            header = read_header(db, group_id)['data']
        if original != header['operation_ids'][0]:
            return
        record(db, page, entry['id'], entry['business_date'], actor, body['reason'], reference=group_id,
               material=header['facts'].get('material_name', ''), quantity=header['quantity'], unit=header['unit'])
        return
    snapshot = entry.get('batch_snapshot') or previous.get('batch_snapshot') or body
    record(db, page, entry['id'], entry['business_date'], actor, body['reason'],
           reference=original or body.get('source_no', ''), material=snapshot.get('item_name', ''),
           quantity=body.get('quantity', ''), unit=snapshot.get('unit', ''))
