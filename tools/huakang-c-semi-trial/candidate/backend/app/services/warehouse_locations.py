"""Domain-scoped location identities; catalog changes never rewrite stock evidence."""
import json
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select
from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services import fabric_procurement as procurement
from app.services.fabric_procurement_parser import digest, dump


def catalog(db, warehouse):
    if warehouse == 'fabric':
        from app.services.fabric_master import records, is_deleted
        return [dict(id=r.id, warehouse=json.loads(r.data_json).get('warehouse', ''), code=r.code,
                     label=f"{json.loads(r.data_json).get('warehouse', '')}／{r.code}", status=r.status, revision=r.revision,
                     category=json.loads(r.data_json).get('category', ''))
                for r in records(db) if r.kind == 'LOCATION' and not is_deleted(r)]
    current = {}
    for row in db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == procurement.FACTORY,
            WarehouseOperation.warehouse == warehouse,
            WarehouseOperation.kind.in_(('MASTER_LOCATION', 'MASTER_LOCATION_BATCH'))).order_by(WarehouseOperation.sequence)):
        evidence = json.loads(row.payload_json)
        records = [evidence['location_record']] if row.kind == 'MASTER_LOCATION' else evidence['records']
        for record in records:
            current[record['id']] = record
    return list(current.values())


def validate_category(location, material_category):
    if not location.get('category'):
        raise HTTPException(422, '所选仓位尚未分类，请先在基础资料设置布料、辅料或线分区，通用仓位不能用于新入库或调入')
    if location['category'] != material_category:
        raise HTTPException(422, '所选仓位不属于该原料分区，请重新选择对应架位或区域')


def resolve(db, warehouse, identifier, *, inbound=True, material_category=None):
    location = next((r for r in catalog(db, warehouse) if r['id'] == identifier), None)
    if not location:
        raise HTTPException(422, '请先在本仓基础资料建立仓库和仓位，再选择有效仓位；不能填写未建档仓位')
    if inbound and location['status'] != 'ACTIVE':
        raise HTTPException(422, '目标仓位未启用，不能入库或调入')
    if inbound and warehouse == 'fabric' and material_category is not None:
        validate_category(location, material_category)
    return location


def save_semi(db, actor, payload):
    from app.services import warehouse_operations as operations
    operations.ensure_schema(db, 'semi')
    operations.lock_warehouse(db, 'semi')
    body = payload.model_dump(mode='json')
    signature = digest(['semi-location', actor.id, body])
    previous = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == procurement.FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.request_id == str(payload.request_id)))
    if previous:
        if previous.request_hash != signature:
            raise HTTPException(409, '该请求已用于其他资料或内容')
        result = json.loads(previous.payload_json)['location_record']; db.rollback(); return result
    places = catalog(db, 'semi')
    old = next((r for r in places if r['id'] == payload.id), None)
    if (payload.id and not old) or payload.expected_revision != (old['revision'] if old else 0):
        raise HTTPException(409, '仓位资料已变化，请刷新后修改')
    if old and (old['code'] != payload.code or old['warehouse'] != payload.warehouse):
        raise HTTPException(422, '仓位身份创建后不可改换仓库或编码；实物移动请使用调仓')
    if any(r['id'] != payload.id and (r['warehouse'].casefold(), r['code'].casefold()) ==
           (payload.warehouse.casefold(), payload.code.casefold()) for r in places):
        raise HTTPException(409, '该仓库中已存在相同仓位，请修改原资料')
    identifier = 'SL-' + uuid4().hex
    record = dict(id=old['id'] if old else identifier, warehouse=payload.warehouse, code=payload.code,
                  label=f'{payload.warehouse}／{payload.code}', status=payload.status, revision=payload.expected_revision + 1)
    now = business_now()
    db.add(WarehouseOperation(id=identifier, factory_id=procurement.FACTORY, warehouse='semi',
        sequence=operations.ledger_sequence(db, 'semi') + 1, request_id=str(payload.request_id), request_hash=signature,
        kind='MASTER_LOCATION', business_date=now.date().isoformat(), payload_json=dump({'location_record': record, 'before': old}),
        actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat()))
    db.commit()
    return record


def save_semi_batch(db, actor, payload):
    from app.services.carton_master_import import location_bins
    from app.services.semi_master import append_event, prepare_event

    event = 'MASTER_LOCATION_BATCH'
    signature, retry = prepare_event(db, actor, payload, event)
    if retry is not None:
        return retry
    if any(char in payload.warehouse for char in ',，、;；\r\n|'):
        raise HTTPException(422, '一次批量建档只填写一个仓库')
    try:
        codes = location_bins(payload.bins, 500)
    except ValueError as exc:
        raise HTTPException(422, str(exc).replace('1000', '500')) from exc
    if len(codes) != len(set(codes)):
        raise HTTPException(422, '本次列表或区间内有重复仓位，请核对')
    places = catalog(db, 'semi')
    existing = [row for row in places if row['warehouse'].casefold() == payload.warehouse.casefold()]
    warehouse = next((row['warehouse'] for row in existing if row['warehouse'] == payload.warehouse),
                     existing[0]['warehouse'] if existing else payload.warehouse)
    own = {row['code'].casefold() for row in existing}
    additions = []
    for code in codes:
        if code.casefold() in own:
            continue
        additions.append(dict(id='SL-' + uuid4().hex, warehouse=warehouse, code=code,
                              label=f'{warehouse}／{code}', status='ACTIVE', revision=1))
    result = {'created': len(additions), 'skipped': len(codes) - len(additions)}
    return append_event(db, actor, payload, event, signature, {'records': additions}, result)
