"""Track semi-finished business-day balances while replaying in registration order."""

from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException
from app.services import semi_handoffs as handoffs
from app.services import semi_stock_controls as controls
from app.services import semi_inventory_ledger as inventory


CREATES_BATCH = {'RECEIPT', 'TRANSFER', 'RETURN', 'DEFECT_TO_NORMAL', 'OPENING'} | handoffs.CREATES_BATCH
DEBITS_BATCH = {
    'ISSUE',
    'TRANSFER',
    'PROCESS_SEND',
    'PACK_SEND',
    'REWORK_SEND',
    'STOCKTAKE',
} | controls.DEFECT_KINDS
POSTINGS = (
    CREATES_BATCH
    | DEBITS_BATCH
    | {'PACK_RECEIVE', 'CORRECTION'}
    | handoffs.CLOSURES.keys()
    | controls.HOLD_KINDS
)
QUOTA_FIELDS = {
    'request': ('issued_quantity',),
    'issue': ('returned_quantity',),
    'processing': ('consumed_quantity', 'raw_returned_quantity'),
    'packaging': ('received_quantity', 'returned_quantity', 'closed_quantity'),
    'defect': ('defect_returned_quantity',),
    'rework': ('received_quantity', 'closed_quantity'),
    'receipt': ('receipt_reworked_quantity',),
    'arrival': ('received_quantity',),
}
LABELS = {
    'stock': '批次结余',
    'request': '领料申请剩余额度',
    'issue': '原领用单可退量',
    'processing': '本轮投入可核销量',
    'packaging': '原包装发出可签收及退回量',
    'defect': '包装已签收可退不良量',
    'rework': '原送修待回量',
    'receipt': '原点收可退量',
    'arrival': '到厂待点收量',
}


def affected(entry, stock, entries):
    kind, body = entry['kind'], entry['data']
    original = body.get('original_id')
    if kind == 'CORRECTION':
        target = entries.get(original)
        return affected(target, stock, entries) if target else set()
    keys = set()
    if kind in CREATES_BATCH:
        keys.add(('stock', entry['id']))
    if kind in DEBITS_BATCH:
        keys.add(('stock', body['batch_id']))
    if kind == 'ISSUE' and original:
        keys.add(('request', original))
    if kind == 'RETURN' and original in entries:
        category = {'ISSUE': 'issue', 'PROCESS_SEND': 'processing', 'PACK_SEND': 'packaging'}[
            entries[original]['kind']
        ]
        keys.add((category, original))
    if kind in {'PACK_RECEIVE', 'PACK_CLOSE'} and original:
        keys.add(('packaging', original))
    if kind in {'PACK_RECEIVE', 'DEFECT_RETURN'} and original:
        keys.add(('defect', original))
    if kind in {'REWORK_RETURN', 'REWORK_CLOSE'} and original:
        keys.add(('rework', original))
    if kind == 'REWORK_SEND' and body['batch_id'] in stock:
        receipt = handoffs.rework_receipt(stock[body['batch_id']], entries)
        if receipt:
            keys.add(('receipt', receipt['id']))
    if kind == 'PROCESS_RETURN' and original in entries:
        if body.get('arrival_id'):
            keys.add(('arrival', body['arrival_id']))
            keys.update(('processing', line['send_id']) for line in body['processing_allocations'])
        else:
            keys.add(('processing', original))
    return keys


def remaining(key, stock, entries):
    category, identifier = key
    if category == 'stock':
        return Decimal(stock.get(identifier, {}).get('quantity', '0'))
    return handoffs.balance(
        entries[identifier],
        *QUOTA_FIELDS[category],
        total='received_quantity' if category == 'defect' else 'quantity',
    )


class SemiDailyLimits:
    def __init__(self, day):
        self.day = day
        self.later = defaultdict(lambda: defaultdict(Decimal))
        self.prior_quality = {}
        self.task_closure_delta = defaultdict(int)
        self.input_task_closure_delta = defaultdict(int)

    def before(self, entry, stock, entries):
        if entry['kind'] == 'F2_REWORK_LINK':
            # A late link consumes the dispatch quota on the day of physical
            # receipt. The receipt itself has already moved the inventory.
            source = entries[entry['data']['original_id']]
            if source['business_date'] > self.day:
                key = ('rework', entry['data']['send_id'])
                self.later[key][source['business_date']] -= Decimal(source['data']['quantity'])
            return {}
        if entry['business_date'] <= self.day:
            return {}
        batch_id = controls.affected_quality(entry, entries)
        if batch_id:
            batch = stock[batch_id]
            self.prior_quality.setdefault(batch['id'], batch['quality_status'])
        return {key: remaining(key, stock, entries) for key in affected(entry, stock, entries)}

    def after(self, date, before, stock, entries):
        for key, previous in before.items():
            self.later[key][date] += remaining(key, stock, entries) - previous

    def record_later_task_closure(self, entry, entries):
        if entry['business_date'] <= self.day:
            return
        target = entries.get(entry['data'].get('original_id')) if entry['kind'] == 'CORRECTION' else entry
        if target and target['kind'] == 'TASK_CLOSE':
            delta = -1 if entry['kind'] == 'CORRECTION' else 1
            task_id = target['data']['original_id']
            self.task_closure_delta[task_id] += delta
            if target['data'].get('processing_close_scope') != 'OUTPUT_ONLY':
                self.input_task_closure_delta[task_id] += delta

    def validate_task_on_day(self, entry, entries):
        kind, data = entry['kind'], entry['data']
        source = entries.get(data.get('original_id'), {})
        if kind == 'PROCESS_SEND':
            task_id = data.get('task_id')
        elif kind in {'RETURN', 'PROCESS_RETURN'} and source.get('kind') == 'PROCESS_SEND':
            task_id = source['data']['task_id']
        else:
            return
        task = entries.get(task_id, {})
        input_return = kind == 'RETURN'
        current = int(bool(task.get('closed') and not (input_return and task.get('output_only_closed'))))
        delta = self.input_task_closure_delta if input_return else self.task_closure_delta
        if current - delta[task_id] > 0:
            raise HTTPException(409, '所选业务日加工任务已结案，请核对实际日期')

    def validate_outbound(self, entry, stock):
        if entry['kind'] not in {'ISSUE', 'PROCESS_SEND', 'PACK_SEND', 'TRANSFER'}:
            return
        # Current restriction is still checked by the regular posting projection.
        identifier = entry['data']['batch_id']
        previous = self.prior_quality.get(identifier)
        restricted = {'HOLD', 'REJECTED'}
        # A transfer may move a held batch in place if the new batch carries the hold.
        carries_hold = (
            entry['kind'] == 'TRANSFER' and stock.get(identifier, {}).get('quality_status') in restricted
        )
        if previous in restricted and not carries_hold:
            raise HTTPException(409, '所选业务日该批次仍有质量限制，请核对质检放行日期')

    def validate(self, entry, stock, entries):
        inventory.cutoff_guard(entry, stock, entries)
        for key in sorted(affected(entry, stock, entries)):
            category, identifier = key
            if category == 'stock':
                start = entries[identifier]['business_date']
                if self.day < start:
                    raise HTTPException(409, f'业务日期不能早于该批次起账日 {start}')
            balance = remaining(key, stock, entries)
            lowest = balance
            for _, change in sorted(self.later[key].items(), reverse=True):
                balance -= change
                lowest = min(lowest, balance)
            if lowest < 0:
                raise HTTPException(409, f'所选业务日或后续日期的{LABELS[category]}不足，请核对日期和数量')
