"""Append-only catalog events for the Huakang C semi-finished warehouse."""
import json
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services.fabric_procurement_parser import digest, dump
from app.services.warehouse_operations import FACTORY, ensure_schema, ledger_sequence, lock_warehouse


FIELDS = {'PROCESS_STATE': ('position',), 'PRODUCT': ('style_no', 'part', 'unit_code'),
          'PARTNER': ('partner_type', 'contact', 'phone'), 'UNIT': ()}
EVENTS = tuple(f'MASTER_{kind}' for kind in FIELDS)
PARTNER_LABELS = {'EXTERNAL_PROCESSOR': '外发加工厂', 'INTERNAL_WORKSHOP': '内部车间',
                  'PACKAGING': '包装部门', 'SOURCE_DEPT': '来单部门'}
PRESETS = (('GX-01', '裁片回仓'), ('GX-02', '车缝完成'), ('GX-03', '充棉完成'),
           ('GX-04', '手工完成'), ('GX-05', '待包装'), ('GX-06', '返修件'))


def catalog(db):
    ensure_schema(db, 'semi')
    current = {}
    statement = select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.kind.in_(EVENTS)).order_by(WarehouseOperation.sequence)
    for row in db.scalars(statement):
        for record in json.loads(row.payload_json)['records']:
            current[record['id']] = record
    return sorted(current.values(), key=lambda item: (item['kind'], item.get('position', 0), item['code'].casefold()))


def prepare_event(db, actor, payload, kind):
    ensure_schema(db, 'semi')
    lock_warehouse(db, 'semi')
    signature = digest([kind, actor.id, payload.model_dump(mode='json')])
    previous = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.request_id == str(payload.request_id)))
    if not previous:
        return signature, None
    if previous.request_hash != signature or previous.kind != kind:
        raise HTTPException(409, '该请求已用于其他资料或内容，请核对原操作')
    result = json.loads(previous.payload_json)['result']
    db.rollback()
    return signature, result


def append_event(db, actor, payload, kind, signature, evidence, result):
    latest = ledger_sequence(db, 'semi')
    now = business_now()
    db.add(WarehouseOperation(id='SM-' + uuid4().hex, factory_id=FACTORY, warehouse='semi', sequence=latest + 1,
        request_id=str(payload.request_id), request_hash=signature, kind=kind,
        business_date=now.date().isoformat(), payload_json=dump({**evidence, 'result': result}),
        actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat()))
    db.commit()
    return result


def create_record(kind, code, name, status='ACTIVE', **fields):
    return dict(id='SM-' + uuid4().hex, kind=kind, code=code, name=name, status=status, revision=1, **fields)


def save(db, actor, payload):
    kind = payload.kind
    event = f'MASTER_{kind}'
    signature, retry = prepare_event(db, actor, payload, event)
    if retry is not None:
        return retry
    records = catalog(db)
    old = next((item for item in records if item['id'] == payload.id and item['kind'] == kind), None)
    if (payload.id and not old) or payload.expected_revision != (old['revision'] if old else 0):
        raise HTTPException(409, '该条资料已变化，请刷新后修改')
    if old and old['code'] != payload.code:
        raise HTTPException(422, '已建资料的编码不能修改')
    if any(item['kind'] == kind and item['id'] != payload.id and item['code'].casefold() == payload.code.casefold()
           for item in records):
        raise HTTPException(409, '该类型下已存在相同编码，请在原资料维护')
    if kind in {'UNIT', 'PROCESS_STATE'}:
        maximum = 32 if kind == 'UNIT' else 64
        if len(payload.name) > maximum:
            raise HTTPException(422, f'名称不能超过 {maximum} 字')
        if old and old['name'] != payload.name:
            raise HTTPException(422, '该名称用于区分库存。请停用原资料后另建所需名称')
        if any(item['kind'] == kind and item['id'] != payload.id and item['name'].casefold() == payload.name.casefold()
               for item in records):
            raise HTTPException(409, '该类型下已存在相同名称，请在原资料维护')
    fields = {field: getattr(payload, field) for field in FIELDS[kind]}
    if kind == 'PARTNER':
        if not payload.partner_type:
            raise HTTPException(422, '请选择往来单位类型')
        fields['partner_type_label'] = PARTNER_LABELS[payload.partner_type]
    if kind == 'PRODUCT' and payload.unit_code and (not old or payload.unit_code != old.get('unit_code')):
        if not any(item['kind'] == 'UNIT' and item['code'] == payload.unit_code and item['status'] == 'ACTIVE' for item in records):
            raise HTTPException(422, '请选择已启用的默认单位')
    record = create_record(kind, payload.code, payload.name, payload.status, **fields)
    if old:
        record.update(id=old['id'], revision=old['revision'] + 1)
    return append_event(db, actor, payload, event, signature, {'records': [record], 'before': old}, record)


def create_presets(db, actor, payload):
    event = 'MASTER_PROCESS_STATE'
    signature, retry = prepare_event(db, actor, payload, event)
    if retry is not None:
        return retry
    records = [item for item in catalog(db) if item['kind'] == 'PROCESS_STATE']
    names = {item['name'] for item in records}
    codes = {item['code'].casefold() for item in records}
    additions = []
    for order, (code, name) in enumerate(PRESETS, 1):
        if name in names:
            continue
        if code.casefold() in codes:
            raise HTTPException(409, f'预置编码 {code} 已用于其他加工状态，请在现有资料核对')
        additions.append(create_record('PROCESS_STATE', code, name, position=order * 10))
    result = {'records': additions, 'skipped': len(PRESETS) - len(additions)}
    return append_event(db, actor, payload, event, signature, {'records': additions}, result)
