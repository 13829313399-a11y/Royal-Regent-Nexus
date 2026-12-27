"""Warehouse instructions and disposition of physically present semi-finished stock."""

from copy import deepcopy

from fastapi import HTTPException


HOLD_KINDS = {'STOCK_HOLD', 'STOCK_RELEASE'}
DEFECT_KINDS = {'DEFECT_TO_NORMAL', 'DEFECT_SCRAP'}
KINDS = HOLD_KINDS | DEFECT_KINDS
RESTRICTED = {'HOLD', 'REJECTED'}


def affected_quality(entry, entries):
    target = entries.get(entry['data']['original_id'], {}) if entry['kind'] == 'CORRECTION' else entry
    return target['data']['batch_id'] if target.get('kind') in HOLD_KINDS | {'QUALITY'} else None


def set_hold_snapshot(batch, source):
    for key in ('stock_hold_id', 'stock_hold_previous'):
        if key in source:
            batch[key] = source[key]
        else:
            batch.pop(key, None)
    batch['quality_status'] = source['quality_status']


def write_snapshot(entry, batch):
    from app.services import warehouse_operations as wh

    entry['batch_snapshot'] = deepcopy(batch)
    body = entry['data']
    wh.describe_item(body, batch, warehouse='semi')
    body.update(
        location=batch['location'],
        location_id=batch['location_id'],
        counterparty=batch['counterparty'],
        production_no=batch.get('production_no', ''),
    )


def apply(stock, entries, entry):
    from app.services import warehouse_operations as wh
    from app.services import semi_handoffs as handoffs

    body, kind = entry['data'], entry['kind']
    target = entries.get(body.get('original_id')) if kind == 'CORRECTION' else None
    if target and target['kind'] in KINDS:
        target = wh.original_for(entries, body['original_id'], KINDS)
        original_kind = target['kind']
        source = target['data']
        batch = wh.batch_for(stock, source['batch_id'])
        wh.required(body, 'reason')
        handoffs.related_on_or_before(entry, target)
        handoffs.validate_correction(entries, entry, target)
        write_snapshot(entry, batch)
        body.update(quantity=source['quantity'], reversed_kind=original_kind)
        if original_kind in HOLD_KINDS:
            if any(
                row['sequence'] > target['sequence']
                and not row.get('reversed')
                and row['data'].get('batch_id') == source['batch_id']
                and row['kind'] in KINDS | wh.STOCK_DEBITS | {'QUALITY', 'REWORK_SEND'}
                for row in entries.values()
            ):
                raise HTTPException(409, '该批次有后续发料管控或收发，请先核对关联记录')
            if entry['business_date'] < batch['last_business_date']:
                raise HTTPException(409, '冲销日期不能早于该批次最近一次操作')
            set_hold_snapshot(batch, target['batch_snapshot'])
            body['quality_status'] = batch['quality_status']
        else:
            amount = wh.decimal(source['quantity'])
            if original_kind == 'DEFECT_TO_NORMAL':
                created = stock[target['id']]
                if wh.decimal(created['quantity']) != amount:
                    raise HTTPException(409, '转回的批次数量已有变化，请先处理关联记录')
                created.update(quantity='0', inbound_quantity='0')
            handoffs.adjust(batch, 'quantity', amount)
            handoffs.adjust(batch, 'outbound_quantity', -amount)
        target['reversed'] = True
    elif kind in KINDS:
        batch = wh.batch_for(stock, body['batch_id'])
        wh.required(body, 'reason', 'batch_id')
        if wh.decimal(batch['quantity']) <= 0:
            raise HTTPException(409, '该批次已无结余')
        if entry['business_date'] < entries[batch['id']]['business_date']:
            raise HTTPException(409, '业务日期不能早于该批次起账日')
        if kind in HOLD_KINDS:
            if handoffs.bucket(batch) != handoffs.NORMAL:
                raise HTTPException(409, '待处理不良批次请办理不良处置或送修')
            if entry['business_date'] < batch['last_business_date']:
                raise HTTPException(409, '发料管控日期不能早于该批次最近一次操作')
            write_snapshot(entry, batch)
            body.update(quantity='0', original_id='')
            if kind == 'STOCK_HOLD':
                if batch['quality_status'] in RESTRICTED:
                    raise HTTPException(409, '该批次已有发料限制，请先核对现状')
                batch.update(
                    stock_hold_id=entry['id'],
                    stock_hold_previous=batch['quality_status'],
                    quality_status='HOLD',
                )
            else:
                if batch['quality_status'] != 'HOLD':
                    raise HTTPException(409, '只可解除已暂停的批次，请核对原通知')
                body['original_id'] = batch.get('stock_hold_id', '')
                previous = batch.get('stock_hold_previous', 'PENDING_INSPECTION')
                set_hold_snapshot(batch, {'quality_status': previous})
            body['quality_status'] = batch['quality_status']
        else:
            if handoffs.bucket(batch) != handoffs.DEFECT:
                raise HTTPException(409, '仅可处置待处理不良批次')
            amount = wh.quantity(body['quantity'], '本次处置数量')
            if amount > wh.decimal(batch['quantity']):
                raise HTTPException(409, '本次处置超过该批次待处理结余')
            location = {key: body[key] for key in ('location', 'location_id') if key in body}
            write_snapshot(entry, batch)
            body.update(quantity=wh.text(amount), original_id='')
            if kind == 'DEFECT_TO_NORMAL':
                body.update(location)
                wh.required(body, 'location')
                wh.new_batch(stock, entry, body, amount, quality='PENDING_INSPECTION')
                stock[entry['id']]['batch_bucket'] = handoffs.NORMAL
            handoffs.adjust(batch, 'quantity', -amount)
            handoffs.adjust(batch, 'outbound_quantity', amount)
    else:
        return False
    batch['last_business_date'] = max(batch['last_business_date'], entry['business_date'])
    entries[entry['id']] = entry
    return True
