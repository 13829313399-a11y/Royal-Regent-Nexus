"""Business-day limits for new fabric postings. The stored ledger stays in registration order."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException
from app.services.fabric_rolls import segment_credit_remaining


STOCK_CREATION = {'RECEIPT', 'OPENING', 'TRANSFER', 'RETURN', 'SUPPLIER_REPLACEMENT'}
POSTINGS = STOCK_CREATION | {'ISSUE', 'SUPPLIER_RETURN', 'SUB_REWORK', 'CORRECTION'}
QUOTAS = {'ISSUE': 'request', 'SUPPLIER_RETURN': 'supplier', 'RETURN': 'return', 'SUPPLIER_REPLACEMENT': 'replacement'}
USED = {'request': 'issued_quantity', 'return': 'returned_quantity', 'replacement': 'replaced_quantity',
        'rework': 'receipt_reworked_quantity'}
LABEL = {'stock': '批次结余', 'request': '领料申请剩余额度', 'supplier': '原入库行可退量',
         'return': '原出库可退量', 'replacement': '原退货待补量',
         'credit_priced_quantity': '原单计价段可退补量', 'credit_free_quantity': '原单免费段可退补量',
         'priced_quantity': '卷料计价段结余', 'free_quantity': '卷料免费段结余'}


def with_segments(keys):
    return keys | {(segment, identifier) for category, identifier in keys if category == 'stock'
                   for segment in ('priced_quantity', 'free_quantity')}


def ownership_balance(category, identifier, stock, entries):
    if category == 'stock':
        return stock.get(identifier, {}).get('subcontract_attribution', {})
    return entries.get(identifier, {}).get('returnable_subcontract_attribution', {}) if category == 'return' else {}


def ownership_keys(keys, body, stock, entries):
    frozen = (body.get('moved_subcontract_attribution'), body.get('subcontract_attribution'),
              body.get('restored_subcontract_attribution'))
    return {('ownership', identifier, category, owner['customer_name'], field)
            for category, identifier in keys if category in ('stock', 'return')
            for attribution in (*frozen, ownership_balance(category, identifier, stock, entries)) if attribution
            for owner in attribution['shares']
            for field in ('quantity', *owner['amounts'])}


def affected(entry, stock, entries):
    kind, body = entry['kind'], entry['data']
    original = body.get('original_id')
    if body.get('cutover_carry'):
        return {('request', original)} if kind == 'ISSUE' else set()
    if kind == 'CORRECTION':
        if original in entries:
            return affected(entries[original], stock, entries)
        receipt = body.get('procurement_original_receipt_id') or (original or '').removeprefix('FR-')
        return with_segments({('stock', b['id']) for b in stock.values() if b.get('receipt_origin', {}).get('id') == receipt
                              and b.get('original_batch_id') == b['id']})
    keys = set()
    if kind in STOCK_CREATION:
        keys.add(('stock', entry['id']))
    if kind in {'ISSUE', 'TRANSFER', 'SUPPLIER_RETURN', 'SUB_REWORK', 'STOCKTAKE'}:
        keys.add(('stock', body['batch_id']))
    if kind == 'SUB_REWORK':
        from app.services.warehouse_operations import subcontract_rework_roots
        keys.update(('rework', key) for key in subcontract_rework_roots(stock[body['batch_id']], entries))
    if original and kind in QUOTAS:
        keys.add((QUOTAS[kind], original))
        if kind in {'RETURN', 'SUPPLIER_REPLACEMENT'} and entries.get(original, {}).get('data', {}).get('moved_segments'):
            keys.update({('credit_priced_quantity', original), ('credit_free_quantity', original)})
    return with_segments(keys) | ownership_keys(keys, body, stock, entries)


def remaining(key, stock, entries):
    category, identifier, *dimensions = key
    if category == 'ownership':
        side, customer, field = dimensions
        owner = next((part for part in ownership_balance(side, identifier, stock, entries).get('shares', [])
                      if part['customer_name'] == customer), {})
        return Decimal(owner.get('quantity', '0') if field == 'quantity' else owner.get('amounts', {}).get(field, '0'))
    if category == 'stock':
        return Decimal(stock.get(identifier, {}).get('quantity', '0'))
    if category in ('priced_quantity', 'free_quantity'):
        return Decimal(stock.get(identifier, {}).get('valuation_segments', {}).get(category, '0'))
    if category.startswith('credit_'):
        return Decimal(segment_credit_remaining(entries[identifier])[category.removeprefix('credit_')])
    if category == 'supplier':
        root = stock[identifier]
        return Decimal(root['opening_quantity'] if root.get('cutover') and root.get('inventory_origin') == 'OPENING'
                       else root['inbound_quantity']) - Decimal(root.get('receipt_line_returned_quantity', '0'))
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
        for key in sorted(affected(entry, stock, entries)):
            category, identifier = key[:2]
            if category == 'ownership':
                if self.minimum(key, stock, entries) < 0:
                    raise HTTPException(409, '所选业务日或后续日期的原批次客户分摊或原币余额不足')
                continue
            if category == 'stock':
                message = self.date_error(stock[identifier], entries)
                if message:
                    raise HTTPException(409, message)
            if category == 'rework':
                # A reversal may repair older over-cap history a voucher at a time.
                if kind != 'CORRECTION' and self.minimum((category, identifier), stock, entries) < 0:
                    raise HTTPException(409, '所选业务日或后续日期的原回仓可退厂额度不足。盘盈不计入可退厂上限。')
                continue
            lower_bound = Decimal(0)
            if category == 'request':
                if kind == 'CORRECTION':
                    continue  # Reversing an issue can only restore request allowance.
                policy = entry['data'].get('fabric_over_issue')
                if policy and policy['original_id'] == identifier:
                    lower_bound = -Decimal(policy['extra_quantity'])
            if self.minimum((category, identifier), stock, entries) < lower_bound:
                raise HTTPException(409, f'所选业务日或后续日期的{LABEL[category]}不足，请核对日期和数量')
        # Returns create a new roll but also reference the counted issue batch.
        movement = entries.get(entry['data'].get('original_id'), {}) if kind == 'CORRECTION' else entry
        if movement.get('kind') == 'RETURN':
            issue = entries[movement['data']['original_id']]
            message = self.date_error(issue['batch_snapshot'], entries)
            if message:
                raise HTTPException(409, message)
