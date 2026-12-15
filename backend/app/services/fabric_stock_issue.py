"""Atomic quantity-based issuing from the Huakang C fabric stock ledger."""
import json
from uuid import uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import fabric_issue_matching, warehouse_operations as wh
from app.services.cutting_materials import before_warehouse_lock


def issue_document(payload, index, identifier):
    item = payload.items[index]
    return WarehouseDocumentRequest(
        factory_id=payload.factory_id, request_id=identifier, expected_revision=payload.expected_revision + index,
        kind='ISSUE', business_date=payload.business_date, original_id=payload.original_id, batch_id=item.batch_id,
        source_no=payload.source_no, source_line=str(index + 1), counterparty=payload.counterparty,
        purpose=payload.purpose, issue_destination=payload.issue_destination, reason=payload.reason,
        quantity=item.quantity, allocations=item.allocations,
    )


def row_errors(status, errors):
    raise HTTPException(status, {'message': '整单未出库，请核对标记批次。', 'rows': errors})


def validate_batches(db, payload):
    stock, entries = wh.projection(db, 'fabric')
    locations = {row['id'] for row in wh.locations.catalog(db, 'fabric')}
    changed, invalid = {}, {}
    first = stock.get(payload.items[0].batch_id)
    allocating = any(item.allocations for item in payload.items)
    for item in payload.items:
        batch = stock.get(item.batch_id)
        if (not batch or batch.get('location_id') not in locations or batch['quality_status'] in {'HOLD', 'REJECTED'}
                or wh.decimal(batch['quantity']) <= 0):
            changed[item.batch_id] = '该批次当前不可发，请核对仓位、质量状态或库存余额。'
            continue
        current = wh.decimal(batch['quantity'])
        if current != wh.decimal(item.expected_available) or batch.get('location_id') != item.expected_location_id:
            changed[item.batch_id] = f"该批次库存或仓位已变化，当前可发 {batch['quantity']} {batch['unit']}。请重新核对。"
            continue
        if (not batch.get('item_code') or not batch.get('unit') or first and
                (not wh.same_item(batch, first) or batch['material_category'] != first['material_category'])):
            invalid[item.batch_id] = '请选择物料编码、原单位、分类和加工状态相同的批次。'
            continue
        try:
            amount = wh.quantity(item.quantity, '本批实发')
        except HTTPException as error:
            invalid[item.batch_id] = error.detail
            continue
        if amount > current:
            invalid[item.batch_id] = f"本批实发不得超过可发量 {batch['quantity']} {batch['unit']}。"
        elif allocating and not item.allocations:
            invalid[item.batch_id] = '填写放产单分配时，请为本批填写对应的实发分配。'
    if changed:
        row_errors(409, changed)
    revision = max((entry['sequence'] for entry in entries.values()), default=0)
    if payload.expected_revision != revision:
        raise HTTPException(409, '收发记录已变化，已保留本次填写，请核对最新库存与领料申请。')
    if invalid:
        row_errors(422, invalid)
    return stock, entries


def save(db, actor, payload, *, recover=False, can_operate=False):
    wh.ensure_schema(db)
    ids = [payload.request_id, *(uuid5(payload.request_id, f'stock-issue:{i}') for i in range(1, len(payload.items)))]
    signature = wh.digest(['fabric-stock-issue', actor.id, payload.model_dump(mode='json')])
    try:
        if payload.issue_review:
            if payload.original_id:
                raise HTTPException(422, '已从原申请办理，无需再次关联。')
            state = fabric_issue_matching.lock(db, payload.issue_review)
        else:
            before_warehouse_lock(db, 'fabric', issue_document(payload, 0, ids[0]))
            state = wh.procurement.lock_factory(db)
        query = select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id.in_(list(map(str, ids))))
        existing = {row.request_id: row for row in db.scalars(query)}
        if existing:
            original = existing.get(str(payload.request_id))
            abandoned = len(existing) == 1 and original and original.kind == 'COMMAND_ABANDONED'
            if (not (abandoned or len(existing) == len(ids)) or any(
                    json.loads(row.payload_json).get('stock_issue_hash') != signature for row in existing.values())):
                raise HTTPException(409, '请求编号已用于其他内容或操作者，请核对原单。')
            if recover:
                result = {'state': 'abandoned' if abandoned else 'committed'}
            elif abandoned:
                raise HTTPException(409, '原操作已停止，请核对库存后用新请求提交。')
            else:
                result = {'documents': [wh.entry_data(existing[str(identifier)]) for identifier in ids]}
            db.rollback()
            return result

        metadata = {'stock_issue_hash': signature, 'bulk_request_id': str(payload.request_id)}
        if recover:
            if not can_operate:
                raise HTTPException(403, '无布料仓停止未登记操作的权限。')
            revision = db.scalar(select(func.max(WarehouseOperation.sequence)).where(
                WarehouseOperation.factory_id == wh.FACTORY, WarehouseOperation.warehouse == 'fabric')) or 0
            now = business_now()
            db.add(WarehouseOperation(id='WF-' + uuid4().hex[:20], factory_id=wh.FACTORY, warehouse='fabric',
                sequence=revision + 1, request_id=str(payload.request_id), request_hash=signature, kind='COMMAND_ABANDONED',
                business_date=now.date().isoformat(), payload_json=wh.dump(metadata), actor_id=actor.id,
                actor_name=actor.display_name, occurred_at=now.isoformat()))
            state.revision += 1
            db.commit()
            return {'state': 'abandoned'}

        if len({item.batch_id for item in payload.items}) != len(payload.items):
            raise HTTPException(422, '同一出库批次只允许填写一次。')
        stock, entries = validate_batches(db, payload)
        plan = fabric_issue_matching.prepare(db, actor, payload, stock, entries)
        result = []
        for index, identifier in enumerate(ids):
            command = issue_document(payload, index, identifier)
            try:
                saved = wh.post(db, actor, 'fabric', command, _state=state, _commit=False, _rollback=False,
                                _metadata={**metadata, **plan.metadata.get(index, {})})
            except HTTPException as error:
                if error.status_code in (404, 409, 422) and isinstance(error.detail, str):
                    row_errors(error.status_code, {command.batch_id: error.detail})
                raise
            result.append(saved)
        plan.finish(db, actor, payload, result)
        db.commit()
        return {'documents': result}
    except Exception:
        db.rollback()
        raise
