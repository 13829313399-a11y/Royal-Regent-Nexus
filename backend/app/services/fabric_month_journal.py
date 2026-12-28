"""Amount journal replay for the fabric month-end pack."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext

from app.services import fabric_customer_inventory as valuation
from app.services import fabric_periods, warehouse_operations as wh
from app.services.fabric_daily_limits import affected
from app.services.fabric_subcontract_attribution import share_owner
from app.services.fabric_processing_cost import valued_shares
from app.services.fabric_stock_policy import STATUS_LABELS

CENT = Decimal('0.01')
ZERO = Decimal(0)
TOTAL_FIELDS = ('opening', 'net_inbound', 'outbound', 'adjustment', 'closing')
FLOW = {
    'RECEIPT': 'net_inbound', 'RETURN': 'outbound', 'SUPPLIER_RETURN': 'net_inbound',
    'SUPPLIER_REPLACEMENT': 'net_inbound', 'ISSUE': 'outbound', 'SUB_REWORK': 'outbound',
    'TRANSFER': 'adjustment', 'OPENING': 'opening', 'STOCKTAKE': 'adjustment',
    'FABRIC_STOCK_POLICY': 'adjustment', 'FABRIC_RECEIPT_METADATA': 'adjustment',
}
LABELS = {
    'RECEIPT': '入库', 'RETURN': '车间退料', 'SUPPLIER_RETURN': '退给供应商',
    'SUPPLIER_REPLACEMENT': '换货补回（不另结货款）', 'ISSUE': '实发', 'TRANSFER': '调仓',
    'OPENING': '导入期初', 'STOCKTAKE': '盘点差异', 'FABRIC_STOCK_POLICY': '库存状态 / 调价',
    'FABRIC_RECEIPT_METADATA': '入库更正', 'SUB_REWORK': '委外退厂返工', 'SUB_ACTION': '委外损耗出库',
}


def cent(amount):
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def value(batch, stock):
    if not batch:
        return {}
    quantity = Decimal(batch['quantity'])
    if quantity <= 0:
        return {}
    origin = valuation.valuation_group(batch)
    if batch.get('subcontract_attribution'):
        amounts = defaultdict(Decimal)
        for share in valued_shares(batch):
            customer = '共用' if batch.get('shared_ownership') else share_owner(share) or valuation.UNASSIGNED
            for currency, amount in share['amounts'].items():
                amounts[origin, currency, customer] += Decimal(amount)
        return amounts
    root = stock[batch.get('order_root_batch_id') or batch['original_batch_id']]
    _, _, amount, _, currency, _ = valuation.cost_position(
        valuation.cost_basis(batch, root), batch['unit'], quantity, batch.get('valuation_segments'))
    return {(origin, currency, batch.get('customer_name') or valuation.UNASSIGNED): amount} if amount is not None and currency else {}


def pricing_gap(batch, stock):
    """Return just the portion of a batch still missing a usable stock cost."""
    if not batch or Decimal(batch['quantity']) <= 0:
        return ZERO, ''
    root = stock[batch.get('order_root_batch_id') or batch['original_batch_id']]
    if batch.get('source_type') == 'CUSTOMER' or root.get('source_type') == 'CUSTOMER':
        return ZERO, ''
    if batch.get('subcontract_attribution'):
        missing = sum((Decimal(part['quantity']) for part in valued_shares(batch) if part['unpriced']), ZERO)
        return missing, (batch.get('processing_cost') or {}).get('pending') or '委外成本待核价'
    status, _, _, chargeable, _, _ = valuation.cost_position(
        valuation.cost_basis(batch, root), batch['unit'], Decimal(batch['quantity']), batch.get('valuation_segments'))
    if status == 'VALUED':
        return ZERO, ''
    return chargeable, '计价单位待换算' if status == 'CONVERSION' else '单价或币种待核对'


def difference(after, before):
    return {key: after.get(key, ZERO) - before.get(key, ZERO) for key in after.keys() | before.keys()}


class Journal:
    def __init__(self, month, *, compact=False):
        self.month = month
        self.compact = compact
        self.rows = []
        self.movements = []
        self.positions = {}
        self.unit_positions = {}
        self.fee_movements = defaultdict(list)
        self.gap_positions = {}
        self.gap_balances = defaultdict(Decimal)
        self.gap_details = {}
        self.pools = defaultdict(dict)
        self.grouped = defaultdict(Decimal)
        self.status = []
        self.visited = 0

    def record_gap(self, identifier, batch, stock, booked):
        # Observe every posting in registration order but book only deltas through
        # the selected period. Next month's issue or price must not clear this month.
        missing, reason = pricing_gap(batch, stock)
        previous = self.gap_positions.get(identifier, ZERO)
        self.gap_positions[identifier] = missing
        if not booked or not (missing or previous):
            return
        self.gap_balances[identifier] += missing - previous
        if missing:
            self.gap_details[identifier] = dict(
                batch_id=identifier, item_code=batch['item_code'], item_name=batch['item_name'],
                lot=batch.get('lot', ''), roll_no=batch.get('roll_no', ''), location=batch.get('location', ''),
                unit=batch['unit'], source_no=batch.get('source_no', ''), reason=reason)

    def pricing_gaps(self):
        rows = []
        totals = defaultdict(Decimal)
        for identifier, quantity in sorted(self.gap_balances.items()):
            if quantity <= 0:
                continue
            detail = self.gap_details[identifier]
            rows.append(dict(detail, quantity=wh.text(quantity)))
            totals[detail['unit']] += quantity
        return dict(count=len(rows), rows=rows, totals=[dict(unit=unit, quantity=wh.text(q)) for unit, q in sorted(totals.items())])

    def changes(self, ids, stock, *, booked):
        changes = defaultdict(lambda: defaultdict(Decimal))
        for identifier in ids:
            batch = stock.get(identifier)
            self.record_gap(identifier, batch, stock, booked)
            previous = self.positions.get(identifier, {})
            current = value(batch, stock)
            self.positions[identifier] = current
            for (origin, currency, owner), delta in difference(current, previous).items():
                if delta:
                    changes[origin, currency][owner] += delta
        return changes

    def price_movements(self):
        # Warehouse replay follows registration order. Posting the captured raw
        # deltas by accounting period avoids spending cents from a later month.
        for entry, kind, field, changes, label, keep_zero, voucher in sorted(
                self.movements, key=lambda item: item[0]['accounting_month']):
            cents, raw = defaultdict(Decimal), defaultdict(Decimal)
            for (origin, currency), deltas in changes.items():
                pool = self.pools[origin, currency]
                before = valuation.allocate_cents(pool)
                for owner, delta in deltas.items():
                    pool[owner] = pool.get(owner, ZERO) + delta
                    if not pool[owner]:
                        del pool[owner]
                    raw[owner, currency] += delta
                after = valuation.allocate_cents(pool)
                for owner, delta in difference(after, before).items():
                    cents[owner, currency] += delta
            if field == 'outbound' or kind == 'SUPPLIER_RETURN':
                direct = {key: cent(amount) for key, amount in raw.items()}
                self.append(entry, kind, field, direct, note=label, keep_zero=keep_zero, voucher=voucher)
                self.append(entry, kind, 'adjustment', difference(cents, direct), note='分位尾差 · ' + label, voucher=voucher)
            else:
                self.append(entry, kind, field, cents, note=label, keep_zero=keep_zero, voucher=voucher)

    def append(self, entry, kind, field, deltas, *, voucher=None, note='', keep_zero=False):
        body = entry['data']
        for (customer, currency), amount in sorted(deltas.items()):
            if not amount and not keep_zero:
                continue
            signed = -amount if field == 'outbound' else amount
            if self.compact:
                if signed:
                    self.grouped[customer, currency, entry['accounting_month'], field] += signed
                continue
            self.rows.append(dict(
                id=entry['id'], date=entry['business_date'], accounting_month=entry['accounting_month'],
                kind=entry['kind'], name=note or LABELS[kind], field=field, customer=customer, currency=currency,
                amount=signed, reference_amount=body.get('month_reference_amount'), source_no=body.get('source_no') or entry['id'],
                item_code=body.get('item_code', ''), item_name=body.get('item_name', ''),
                quantity=body.get('quantity') or '0', unit=body.get('unit', ''),
                **(voucher or fabric_periods.voucher_link(entry)),
            ))

    def seed(self, stock):
        receipts = defaultdict(list)
        for batch in stock.values():
            receipts[batch['receipt_origin']['id']].append(batch)
        for identifier, parts in receipts.items():
            first = parts[0]
            origin = first['receipt_origin']
            booked = first['accounting_month'] <= self.month
            changes = self.changes([batch['id'] for batch in parts], stock, booked=booked)
            if not booked:
                continue
            self.visited += 1
            entry = dict(id=identifier, business_date=origin['receipt_date'], accounting_month=first['accounting_month'],
                         kind='RECEIPT', data={**first, 'quantity': origin['quantity']})
            self.movements.append((entry, 'RECEIPT', 'net_inbound', changes, LABELS['RECEIPT'], False,
                                   dict(target='RECEIPT', target_id=identifier)))

    def before(self, entry, stock, entries):
        if entry['accounting_month'] <= self.month:
            self.visited += 1
        kind = entry['kind']
        if entry['data'].get('cutover_carry'):
            return None
        original = entries.get(entry['data'].get('original_id')) if kind == 'CORRECTION' else None
        reason_kind = original['kind'] if kind == 'CORRECTION' and original else kind
        if reason_kind not in FLOW and kind != 'CORRECTION':
            return None
        if kind == 'FABRIC_RECEIPT_METADATA':
            roots = set(entry['data']['root_ids'])
            ids = {part['id'] for part in stock.values() if part['original_batch_id'] in roots}
        elif kind == 'FABRIC_STOCK_POLICY':
            ids = {entry['data']['batch_id']}
        else:
            ids = {key[1] for key in affected(entry, stock, entries) if key[0] == 'stock'}
        return ids, original

    def track_fee_units(self, entry, ids, stock, changes):
        # Capture physical fractions even for movements beyond the requested month.
        # Net transfers between bins before attaching them to a journal movement.
        deltas = defaultdict(Decimal)
        for identifier in ids:
            batch = stock.get(identifier) or {}
            current = defaultdict(Decimal)
            for part in batch.get('subcontract_attribution', {}).get('shares', ()):
                owner = '共用' if batch.get('shared_ownership') else share_owner(part) or valuation.UNASSIGNED
                for source, units in part.get('processing_units', {}).items():
                    current[source, valuation.valuation_group(batch), owner, part['customer_name']] += Decimal(units)
            for key, delta in difference(current, self.unit_positions.pop(identifier, {})).items():
                deltas[key] += delta
            if current:
                self.unit_positions[identifier] = current
        for (source, origin, owner, customer), delta in deltas.items():
            if delta:
                self.fee_movements[source].append((entry['accounting_month'], origin, owner, customer, delta, changes))

    def reprice_later(self, source, posting, previous, rate, offset):
        """A backdated fee is still on hand until the actual downstream movement."""
        later = defaultdict(Decimal)
        if not previous or not rate:
            return later
        raw = lambda row: {code: Decimal(value) for code, value in row.get('raw_delta', {}).items()}
        amounts = difference(raw(rate), raw(previous))
        amounts['CNY'] = amounts.get('CNY', ZERO) + rate['amount'] - previous['amount']
        for month, origin, owner, customer, units, changes in self.fee_movements[source]:
            if month <= posting['accounting_month']:
                continue
            later[customer] += units
            for currency, amount in amounts.items():
                if amount:
                    delta = amount * units / rate['quantity']
                    changes[origin, currency][owner] += delta
                    offset[origin, currency][owner] -= delta
        return later

    def processing(self, entry, changed, stock, reference, offset):
        # A value-only posting never changes the original receipt quantity.
        body = entry['data']
        receiving = body.get('kind') == 'RECEIVE'
        booked = reference['accounting_month'] <= self.month
        changes = self.changes(changed, stock, booked=booked)
        for key, owners in offset.items():
            for owner, delta in owners.items():
                changes[key][owner] += delta
        if booked:
            label = '委外加工费' if receiving else '委外费用调整'
            self.movements.append((reference, 'SUB_PRICE', 'net_inbound' if receiving else 'adjustment',
                                   changes, label, False, fabric_periods.voucher_link(entry)))

    def processing_expensed(self, entry, source, minimum, loss):
        if entry['accounting_month'] > self.month:
            return
        posting = {**entry, 'data': {**entry['data'], 'item_code':source['data']['item_code'],
            'item_name':source['data']['item_name'], 'source_no':source['data']['source_no'],
            'quantity':'0', 'unit':source['data']['unit']}}
        voucher = fabric_periods.voucher_link(entry)
        for amounts, field, incoming, outgoing in (
                (minimum, 'net_inbound', '已领用加工低消确认', '已领用加工低消转成本'),
                (loss, 'adjustment', '正常损耗成本重分摊', '正常损耗分摊到已领成本')):
            pools = defaultdict(lambda: defaultdict(Decimal))
            for (customer, currency), amount in amounts.items():
                pools[currency][customer or valuation.UNASSIGNED] += amount
            cents = {}
            for currency, owners in pools.items():
                sign = -1 if sum(owners.values(), ZERO) < 0 else 1
                for customer, amount in valuation.allocate_cents({key:sign*value for key,value in owners.items()}).items():
                    cents[customer, currency] = sign*amount
            # Recognize the delta in the current period, without rewriting an
            # old issue or increasing quantities. Inbound and expense offset.
            self.append(posting, 'SUB_PRICE', field, cents, note=incoming, voucher=voucher)
            self.append(posting, 'SUB_PRICE', 'outbound', {key:-amount for key, amount in cents.items()},
                        note=outgoing, voucher=voucher)

    def after(self, entry, stock, entries, observed):
        booked = entry['accounting_month'] <= self.month
        kind, body = entry['kind'], entry['data']
        if kind == 'SUB_ACTION':
            if booked and not self.compact:
                self.loss(entry, entries)
            return
        if observed is None:
            return
        ids, original = observed
        changes = self.changes(ids, stock, booked=booked)
        self.track_fee_units(entry, ids, stock, changes)
        if not booked:
            return
        event_kind = original['kind'] if original else ('RECEIPT' if kind == 'CORRECTION' else kind)
        field = FLOW.get(event_kind)
        if not field:
            return
        if event_kind == 'RECEIPT' and (original or entry)['data'].get('subcontract_order_id'):
            field = 'net_inbound' if (original or entry)['data'].get('subcontract_cutover_input') else 'outbound'
        if not self.compact and kind == 'FABRIC_STOCK_POLICY' and body.get('action') == 'STATUS' and entry['accounting_month'] == self.month:
            position = stock[body['batch_id']]
            after = defaultdict(Decimal)
            for (_, currency, customer), amount in value(position, stock).items():
                after[customer, currency] += amount
            self.status.append(dict(id=entry['id'], date=entry['business_date'], accounting_month=entry['accounting_month'],
                item_code=position['item_code'], item_name=position['item_name'], quantity=position['quantity'],
                unit=position['unit'], status=STATUS_LABELS.get(body['inventory_status'], body['inventory_status']),
                original_customer=' / '.join(body.get('original_customers') or [body.get('original_customer', '')]),
                customer=position.get('customer_name', ''), production_no=body.get('original_production_no', ''),
                amount_rows=[dict(customer=key[0], currency=key[1], amount=wh.text(cent(amount))) for key, amount in sorted(after.items())],
                reason=body.get('reason', ''), **fabric_periods.voucher_link(entry)))
        label = LABELS[event_kind]
        if (original or entry)['data'].get('subcontract_order_id'):
            label = {'RECEIPT': '切账在外物料回仓' if field == 'net_inbound' else '委外回仓（抵减净出库）',
                     'ISSUE': '委外原料实发', 'RETURN': '委外原料退回（抵减净出库）'}.get(event_kind, label)
        if kind == 'CORRECTION':
            label = '冲销 · ' + label
        if not self.compact:
            reference = memo_value(entry, original, stock)
            if reference is not None:
                entry['data']['month_reference_amount'] = reference
        if event_kind == 'RECEIPT' and (carry := (original or entry)['data'].get('subcontract_cutover_shares')):
            carried = defaultdict(Decimal)
            for share in carry:
                for currency, amount in share['amounts'].items():
                    carried[share_owner(share) or valuation.UNASSIGNED, currency] += Decimal(amount) * (-1 if original else 1)
            carry_changes = {}
            for (origin, currency), owners in changes.items():
                moved = {}
                for owner in owners:
                    amount = carried.pop((owner, currency), ZERO)
                    if amount:
                        owners[owner] -= amount
                        moved[owner] = amount
                if moved:
                    carry_changes[origin, currency] = moved
            if carry_changes:
                self.movements.append((entry, event_kind, 'net_inbound', carry_changes, '切账在外物料回仓', False, None))
        keep_zero = event_kind in {'RETURN', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT'}
        if event_kind == 'RECEIPT' and body.get('handover_line_id') and body.get('amount') == '0.00':
            keep_zero = True
        self.movements.append((entry, event_kind, field, changes, label, keep_zero, None))

    def loss(self, entry, entries):
        body = entry['data']
        target = entries.get(body.get('target_id'))
        detail = target['data'] if body['kind'] == 'VOID' and target else body
        if detail['kind'] != 'CLOSE':
            return
        # SEND/RECEIVE already adjust physical warehouse stock. The approved
        # loss identifies the unrecovered debit without charging it twice.
        for line in [*detail.get('raw_loss', ()), *detail.get('rework_loss', ())]:
            for share in line.get('shares', ()):
                for currency, amount in share['amounts'].items():
                    key = share_owner(share) or valuation.UNASSIGNED, currency
                    sign = -1 if body['kind'] == 'VOID' else 1
                    loss_entry = {**entry, 'data': {**body, 'source_no': body.get('voucher', ''), 'item_code': line.get('item_code', ''),
                        'item_name': line['item_name'], 'quantity': share['quantity'], 'unit': line['unit']}}
                    self.append(loss_entry, 'SUB_ACTION', 'outbound', {key: ZERO}, keep_zero=True,
                                note='委外损耗（已计入净出库）' if sign > 0 else '撤销损耗认定')
                    self.rows[-1]['loss_amount'] = wh.text(cent(sign * Decimal(amount)))


def memo_value(entry, original, stock):
    document = original or entry
    body = document['data']
    snapshot = document.get('batch_snapshot') or stock.get(document['id'])
    if not snapshot:
        return None
    root = stock.get(snapshot.get('order_root_batch_id') or snapshot['original_batch_id'], snapshot)
    pricing = valuation.cost_basis(snapshot, root)
    if document['kind'] == 'RETURN' and body.get('cutting_return_id'):
        pricing = body
        quantity = Decimal(body['quantity'])
    else:
        segments = body.get('moved_segments') or snapshot.get('valuation_segments') or {}
        quantity = Decimal(segments.get('free_quantity', '0'))
    price = valuation.number(pricing.get('memo_unit_price') or pricing.get('unit_price'))
    if quantity and price is not None and (pricing.get('memo_price_unit') or pricing.get('price_unit')) == snapshot['unit']:
        return wh.text(cent(quantity * price * (-1 if original else 1)))
    return None


def journal(db, month, periods, *, compact=False):
    with localcontext() as context:
        context.prec = 56
        result = Journal(month, compact=compact)
        stock = wh.initial_stock(db, 'fabric', periods=periods)
        result.seed(stock)
        stock, entries = wh.replay(db, 'fabric', stock, periods=periods, observer=result)
        result.price_movements()
        if compact:
            result.rows = [dict(customer=customer, currency=currency, accounting_month=month, field=field, amount=amount)
                           for (customer, currency, month, field), amount in result.grouped.items()]
    return result, stock, entries


def totals_for(rows, month, settings):
    # One rate is CNY per foreign unit. Never invert a rounded reciprocal.
    rates = {code: Decimal(settings[key]) for code, key in fabric_periods.REPORT_RATES.items() if settings.get(key)}
    with localcontext() as context:
        context.prec = 56
        return _totals(rows, month, rates)


def _totals(rows, month, rates):
    totals = {}
    for row in rows:
        if row['accounting_month'] > month or not row['amount']:
            continue
        key = row['customer'], row['currency']
        values = totals.setdefault(key, dict.fromkeys(TOTAL_FIELDS, ZERO))
        field = 'opening' if row['accounting_month'] < month else row['field']
        amount = row['amount']
        if row['accounting_month'] < month and row['field'] == 'outbound':
            amount = -amount
        values[field] += amount
    flat = []
    for (customer, currency), values in sorted(totals.items()):
        flat.append(dict(customer=customer, currency=currency, **statement(values, rates if currency == 'CNY' else {})))
    grouped = defaultdict(list)
    for row in flat:
        grouped[row['currency']].append(row)
    warehouse = []
    for currency, lines in sorted(grouped.items()):
        amounts = {field: sum((Decimal(row[field]) for row in lines), ZERO) for field in TOTAL_FIELDS}
        combined = statement(amounts, {})
        if currency == 'CNY' and rates:
            combined['translations'] = {
                code: {field: wh.text(sum(Decimal(row['translations'][code][field]) for row in lines))
                       for field in (*TOTAL_FIELDS, 'rounding')}
                for code in rates
            }
        warehouse.append(dict(customer='全仓', currency=currency, **combined))
    return flat, warehouse


def statement(raw, rates):
    opening, received, outbound, adjustment, _ = (raw[key] for key in TOTAL_FIELDS)
    closing = opening + received - outbound + adjustment
    values = [cent(value) for value in (opening, received, outbound, adjustment, closing)]
    tail = values[4] - values[0] - values[1] + values[2] - values[3]
    values[3] += tail
    result = {key: wh.text(amount) for key, amount in zip(TOTAL_FIELDS, values, strict=True)}
    result.update(check=wh.text(values[0] + values[1] - values[2] + values[3] - values[4]), rounding=wh.text(tail))
    for code, rate in rates.items():
        exchange = [cent(value / rate) for value in values]
        fx_tail = exchange[4] - exchange[0] - exchange[1] + exchange[2] - exchange[3]
        exchange[3] += fx_tail
        result.setdefault('translations', {})[code] = dict(
            zip((*TOTAL_FIELDS, 'rounding'), map(wh.text, [*exchange, fx_tail]), strict=True))
    return result
