"""Business-day limits for new fabric postings. The stored ledger stays in registration order."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException


STOCK_CREATION = {'RECEIPT', 'OPENING', 'TRANSFER', 'RETURN', 'SUPPLIER_REPLACEMENT'}
POSTINGS = STOCK_CREATION | {'ISSUE', 'SUPPLIER_RETURN', 'SUB_REWORK', 'CORRECTION'}
QUOTAS = {'ISSUE': 'request', 'SUPPLIER_RETURN': 'supplier', 'RETURN': 'return', 'SUPPLIER_REPLACEMENT': 'replacement'}
USED = {'request': 'issued_quantity', 'return': 'returned_quantity', 'replacement': 'replaced_quantity',
        'rework': 'receipt_reworked_quantity'}
LABEL = {'stock': '批次结余', 'request': '领料申请剩余额度', 'supplier': '原入库行可退量',
         'return': '原出库可退量', 'replacement': '原退货待补量'}


def affected(entry, stock, entries):
    kind, body = entry['kind'], entry['data']
    original = body.get('original_id')
    if kind == 'CORRECTION':
        if original in entries:
            return affected(entries[original], stock, entries)
        receipt = body.get('procurement_original_receipt_id') or (original or '').removeprefix('FR-')
        return {('stock', b['id']) for b in stock.values() if b.get('receipt_origin', {}).get('id') == receipt
                and b.get('original_batch_id') == b['id']}
    keys = set()
    if kind in STOCK_CREATION:
        keys.add(('stock', entry['id']))
    if kind in {'ISSUE', 'TRANSFER', 'SUPPLIER_RETURN', 'SUB_REWORK', 'STOCKTAKE'}:
        keys.add(('stock', body['batch_id']))
    if kind == 'SUB_REWORK':
        keys.add(('rework', stock[body['batch_id']]['original_batch_id']))
    if original and kind in QUOTAS:
        keys.add((QUOTAS[kind], original))
    return keys


def remaining(key, stock, entries):
    category, identifier = key
    if category == 'stock':
        return Decimal(stock.get(identifier, {}).get('quantity', '0'))
    if category == 'supplier':
        root = stock[identifier]
        return Decimal(root['inbound_quantity']) - Decimal(root.get('receipt_line_returned_quantity', '0'))
    original = entries[identifier]
    return Decimal(original['data']['quantity']) - Decimal(original.get(USED[category], '0'))


class DailyLimits:
    def __init__(self, day, today):
        self.day = day
        self.today = today
        self.counts = {}
        self.prior_quality = {}
        self.later = defaultdict(lambda: defaultdict(Decimal))

    def before(self, entry, stock, entries):
        date = entry['business_date']
        if entry['kind'] == 'STOCKTAKE':
            batch = entry['data']['batch_id']
            self.counts[batch] = max(date, self.counts.get(batch, ''))
        if date <= self.day:
            return {}
        if entry['kind'] == 'QUALITY':
            batch = stock[entry['data']['batch_id']]
            self.prior_quality.setdefault(batch['id'], batch['quality_status'])
        return {key: remaining(key, stock, entries) for key in affected(entry, stock, entries)}

    def after(self, day, before, stock, entries):
        for key, previous in before.items():
            change = remaining(key, stock, entries) - previous
            if change:
                self.later[key][day] += change

    def minimum(self, key, stock, entries):
        balance = lowest = remaining(key, stock, entries)
        # Undo later days as whole days, retaining today's and every intervening closing balance.
        for day, change in sorted(self.later.get(key, {}).items(), reverse=True):
            balance -= change
            lowest = min(lowest, balance)
        return lowest

    def date_error(self, batch, entries):
        count = self.counts.get(batch['id'], '')
        if self.day < count or self.day == count < self.today:
            return f'该批次最近已确认盘点日为 {count}，不能事后补录到该盘点日或更早日期'
        # A transferred roll still displays the original receipt date on its label.
        start = entries.get(batch['id'], {}).get('business_date', batch['received_on'])
        if self.day < start:
            return f'业务日期不能早于该批次实际起账日（入库、期初或调入日 {start}）'
        return ''

    def restricted_on_day(self, batch):
        return self.prior_quality.get(batch['id'], batch['quality_status']) in {'HOLD', 'REJECTED'}

    def validate(self, entry, stock, entries):
        kind = entry['kind']
        if kind in {'ISSUE', 'TRANSFER'}:
            source = stock[entry['data']['batch_id']]
            if self.restricted_on_day(source) and source['quality_status'] not in {'HOLD', 'REJECTED'}:
                raise HTTPException(409, '该批次在所选业务日仍有质量限制，请核对质检放行日期')
        for category, identifier in sorted(affected(entry, stock, entries)):
            if category == 'stock':
                message = self.date_error(stock[identifier], entries)
                if message:
                    raise HTTPException(409, message)
            if category == 'rework':
                # A reversal may repair older over-cap history a voucher at a time.
                if kind != 'CORRECTION' and self.minimum((category, identifier), stock, entries) < 0:
                    raise HTTPException(409, '所选业务日或后续日期的原回仓可退厂额度不足。盘盈不计入可退厂上限。')
                continue
            if self.minimum((category, identifier), stock, entries) < 0:
                raise HTTPException(409, f'所选业务日或后续日期的{LABEL[category]}不足，请核对日期和数量')
        # Returns create a new roll but also reference the counted issue batch.
        movement = entries.get(entry['data'].get('original_id'), {}) if kind == 'CORRECTION' else entry
        if movement.get('kind') == 'RETURN':
            issue = entries[movement['data']['original_id']]
            message = self.date_error(issue['batch_snapshot'], entries)
            if message:
                raise HTTPException(409, message)
