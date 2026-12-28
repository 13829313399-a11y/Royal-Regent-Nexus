"""Approved reallocation of effective input consumption; never creates another output batch."""

from copy import deepcopy
from decimal import Decimal
from fastapi import HTTPException
from app.services import warehouse_operations as wh, semi_handoffs as h
from app.services.semi_inventory_ledger import locked_months, prevent_locked
from app.services.semi_period_policy import period
from app.services.semi_outside import protect_zero_points

KIND = 'PROCESS_REALLOCATE'


def prepare(stock, entries, entry):
    d = entry['data']
    point = wh.original_for(entries, d['original_id'], {'PROCESS_RETURN'})
    if not point['data'].get('arrival_id'):
        raise HTTPException(422, '只允许沿有真实到厂及多发分摊的委外点收核对')
    task = entries[point['data']['task_id']]
    h.related_on_or_before(entry, point)
    if task.get('closed'):
        raise HTTPException(409, '原任务已结案，须先合法恢复追收')
    prevent_locked(locked_months(entries.values()), period(point) + '-01', entry['business_date'])
    batch = stock.get(point['id'], {})
    if (
        not batch
        or wh.decimal(batch['quantity']) != wh.decimal(point['data']['quantity'])
        or batch.get('counted_date')
        or any(
            r for r in h.direct_dependencies(entries, point) if not r.get('reversed') and r['kind'] != KIND
        )
    ):
        raise HTTPException(409, '产物已有领用、盘点或下游影响，不可直接重分摊')
    from app.services.semi_fees import projected

    if any(r['id'] == point['id'] and r['confirmed'] for r in projected(entries)):
        raise HTTPException(409, '原费用已确认，先核对整张原账单')
    before = deepcopy(point['data']['processing_allocations'])
    old = {r['send_id']: r for r in before}
    new = {r['send_id']: r for r in d['processing_allocations']}
    if len(new) != len(d['processing_allocations']) or set(old) != set(new):
        raise HTTPException(422, '必须保留本次全部原发明细及固定产出分配，不新增或删除原发')
    sends = [wh.original_for(entries, k, {'PROCESS_SEND'}) for k in old]

    def identity(r):
        b = r.get('batch_snapshot') or r['data']
        return tuple(
            b.get(k, '')
            for k in (
                'item_code',
                'item_name',
                'unit',
                'process_state',
                'production_no',
                'release_id',
                'part',
                'customer_ref',
                'price_ref',
            )
        )

    if len({identity(r) for r in sends}) != 1:
        raise HTTPException(422, '只有同料、同规格名称、状态、单位与归属可调整投入分摊')
    total = Decimal(0)
    updated = []
    reduced = set()
    for r in sends:
        k = r['id']
        q = wh.quantity(new[k]['consumed_quantity'], '调整后投入', allow_zero=True)
        if wh.decimal(new[k]['output_quantity']) != wh.decimal(old[k]['output_quantity']):
            raise HTTPException(422, '只调整原料分摊，产物分配不变')
        if q < wh.decimal(old[k]['consumed_quantity']):
            if not q:
                if wh.decimal(old[k]['output_quantity']):
                    raise HTTPException(409, '原点收仍有分配产出，不能把已用原料改为零耗')
                raise HTTPException(422, '本次须保留原发，不能将原发投入和分配产出同时改为零')
            reduced.add(k)
        if q > h.balance(r, 'consumed_quantity', 'raw_returned_quantity') + wh.decimal(
            old[k]['consumed_quantity']
        ):
            raise HTTPException(409, '重分摊超过原发有效余额')
        total += q
        updated.append({**old[k], 'consumed_quantity': wh.text(q)})
    if total != sum((wh.decimal(r['consumed_quantity']) for r in before), Decimal(0)):
        raise HTTPException(422, '原料总耗用必须守恒，不能变更产出')
    protect_zero_points(entries, point, reduced, entry['business_date'])
    if updated == before:
        raise HTTPException(409, '分摊未变化')
    return {
        **d,
        'task_id': task['id'],
        'quantity': point['data']['quantity'],
        'unit': point['data']['unit'],
        'item_code': point['data']['item_code'],
        'item_name': point['data']['item_name'],
        'source_no': point['data']['source_no'],
        'source_line': point['data']['source_line'],
        'before_allocations': before,
        'after_allocations': updated,
    }


def apply(stock, entries, entry):
    if entry['kind'] != KIND:
        return False
    d = entry['data']
    point = entries[d['original_id']]
    if 'before_allocations' not in d:
        d.update(prepare(stock, entries, entry))
    for b, a in zip(d['before_allocations'], d['after_allocations']):
        if b['send_id'] != a['send_id']:
            raise HTTPException(409, '原发标识不符')
        h.adjust(
            entries[b['send_id']],
            'consumed_quantity',
            wh.decimal(a['consumed_quantity']) - wh.decimal(b['consumed_quantity']),
        )
    point['data']['processing_allocations'] = deepcopy(d['after_allocations'])
    point['data']['allocation_review_id'] = entry['id']
    entries[entry['id']] = entry
    return True
