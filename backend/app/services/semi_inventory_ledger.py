"""Replay physical opening/count rows and guard writes against a batch count cutoff."""

from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy import select

from app.services import semi_handoffs
from app.models.warehouse_operations import WarehouseOperation


COUNT_META = frozenset(
    {
        'STOCKTAKE_DRAFT',
        'STOCKTAKE_SAVE',
        'STOCKTAKE_REFRESH',
        'STOCKTAKE_POST',
        'STOCKTAKE_CANCEL',
        'STOCKTAKE_SUBMIT',
        'STOCKTAKE_HANDOVER',
        'STOCKTAKE_RETURN',
        'STOCKTAKE_REVIEW',
        'STOCKTAKE_DEFER',
    }
)
PERIOD_META = frozenset({'PERIOD_LOCK', 'PERIOD_UNLOCK'})
META = (
    COUNT_META
    | PERIOD_META
    | {
        'OPENING_IMPORT',
        'UNFINISHED_OPENING',
        'UNFINISHED_VOID',
        'PERIOD_CUTOFF',
        'PERIOD_CHECK_ASSIGN',
        'F3_REVIEW_REQUEST',
        'F3_REVIEW_DECISION',
        'F3_REVIEW_EXECUTION',
        'F3_PROCESS_GROUP',
        'F3_LATE_REVIEW',
        'F3_CARRY_DRAFT',
        'F3_CARRY_DECISION',
        'F3_OPEN_FEE',
    }
)


def locked_months(entries):
    last = {
        entry['data']['result']['month']: entry['kind'] for entry in entries if entry['kind'] in PERIOD_META
    }
    return {month for month, kind in last.items() if kind == 'PERIOD_LOCK'}


def read_locked_months(db):
    from app.services import warehouse_operations as ops

    statement = select(WarehouseOperation).where(
        WarehouseOperation.factory_id == ops.FACTORY,
        WarehouseOperation.warehouse == 'semi',
        WarehouseOperation.kind.in_(PERIOD_META),
    )
    return locked_months(
        ops.entry_data(row) for row in db.scalars(statement.order_by(WarehouseOperation.sequence))
    )


def prevent_locked(months, *dates):
    for day in dates:
        month = day[:7]
        # A prior-month write changes the opening/closing of every later closed
        # period, even when the written month itself was never locked.
        protected = min((locked for locked in months if month <= locked), default=None)
        if protected:
            raise HTTPException(
                409, f'{protected} 已完成月结锁账，不能补录或冲销影响该月原账的单据；如需调整请由主管留痕解锁'
            )


def cutoff_guard(entry, stock, entries):
    target = entries.get(entry['data'].get('original_id')) if entry['kind'] == 'CORRECTION' else None
    source = target or entry
    from app.services.semi_period_policy import guard

    guard(entries, entry, target)
    identifiers = {source['id'], source['data'].get('batch_id')}
    # A link or return can operate against the physical source even with no batch field.
    if source['kind'] in {
        'RETURN',
        'RELEASE_LINK',
        'PROCESS_RETURN',
        'PACK_RECEIVE',
        'PACK_CLOSE',
        'DEFECT_RETURN',
        'REWORK_RETURN',
        'REWORK_CLOSE',
    }:
        original = entries.get(source['data'].get('original_id'), {})
        identifiers.update((original.get('id'), original.get('data', {}).get('batch_id')))
    for identifier in identifiers:
        counted = stock.get(identifier, {}).get('counted_date')
        if counted and min(source['business_date'], entry['business_date']) < counted:
            raise HTTPException(409, f'该批次已于 {counted} 盘点，不能补录盘点日前业务或冲销盘点日前单据')


def apply(stock, entries, entry):
    from app.services import warehouse_operations as ops

    body, kind, identifier = entry['data'], entry['kind'], entry['id']
    if kind in META:
        entries[identifier] = entry
        return True
    if kind == 'OPENING':
        ops.new_batch(stock, entry, body, ops.quantity(body['quantity'], '期初数量'))
        stock[identifier].update(
            opening_quantity=body['quantity'],
            inbound_quantity='0',
            adjustment_quantity='0',
            inventory_origin='OPENING',
            batch_bucket=body['batch_bucket'],
            part=body['part'],
            label_code=body['label_code'],
        )
    elif kind == 'STOCKTAKE':
        batch = ops.batch_for(stock, body['batch_id'])
        if entry['business_date'] < batch['last_business_date']:
            raise HTTPException(409, '盘点日期早于该批次最近一次操作，请核对截止日期')
        entry['batch_snapshot'] = deepcopy(batch)
        ops.describe_item(body, batch, warehouse='semi')
        body.update(
            location=batch['location'],
            location_id=batch['location_id'],
            counterparty=batch['counterparty'],
            production_no=batch['production_no'],
        )
        change = ops.decimal(body['quantity'])
        if ops.decimal(batch['quantity']) + change < 0:
            raise HTTPException(409, '盘点调整不能使库存为负数')
        semi_handoffs.adjust(batch, 'quantity', change)
        semi_handoffs.adjust(batch, 'adjustment_quantity', change)
        batch.update(counted_date=entry['business_date'], last_business_date=entry['business_date'])
    elif kind == 'CORRECTION':
        target = entries.get(body.get('original_id'), {})
        if target.get('kind') == 'STOCKTAKE':
            raise HTTPException(409, '盘点过账不能直接冲销，如需调整请新开盘点单')
        if target.get('kind') != 'OPENING':
            return False
        target = ops.original_for(entries, target['id'], {'OPENING'})
        ops.required(body, 'reason')
        semi_handoffs.related_on_or_before(entry, target)
        if any(semi_handoffs.direct_dependencies(entries, target)):
            raise HTTPException(409, '期初批次已有后续操作或盘点，不能冲销，请通过盘点核对')
        batch = stock[target['id']]
        entry['batch_snapshot'] = deepcopy(batch)
        ops.describe_item(body, batch, warehouse='semi')
        body.update(
            quantity=target['data']['quantity'],
            reversed_kind='OPENING',
            location=batch['location'],
            counterparty=batch['counterparty'],
        )
        batch.update(quantity='0', opening_quantity='0', last_business_date=entry['business_date'])
        target['reversed'] = True
    else:
        return False
    entries[identifier] = entry
    return True
