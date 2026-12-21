"""Frozen raw allocations and proportional ownership of a physical laminate receipt."""

from collections import defaultdict
from decimal import Decimal, ROUND_DOWN, localcontext

from fastapi import HTTPException

ZERO = Decimal(0)
MICRO = Decimal('0.000001')
COST_PRECISION = Decimal('0.000000000000000001')
VALID_CURRENCIES = {'CNY', 'HKD', 'USD', 'EUR'}


def decimal(value):
    return Decimal(value or '0')


def text(value):
    return format(value, 'f')


def split_quantity(quantity, weights):
    """Split to warehouse precision and award the last microunits by remainder."""
    with localcontext() as ctx:
        ctx.prec = 60
        denominator = sum(weights, ZERO)
        if not denominator:
            return [ZERO for _ in weights]
        ideal = [quantity * weight / denominator for weight in weights]
        parts = [value.quantize(MICRO, rounding=ROUND_DOWN) for value in ideal]
        residue = int((quantity - sum(parts, ZERO)) / MICRO)
        ranked = sorted(range(len(parts)), key=lambda index: ideal[index] - parts[index], reverse=True)
        for index in ranked[:residue]:
            parts[index] += MICRO
        return parts


def multiply(amount, quantity, basis):
    with localcontext() as ctx:
        ctx.prec = 60
        return decimal(amount) * quantity / basis


def share_portion(attribution, quantity):
    """Take a proportion of the remaining owners, with a deterministic quantity remainder."""
    basis = decimal(attribution['quantity'])
    shares = attribution['shares']
    if quantity == basis:
        return shares
    parts = split_quantity(quantity, [decimal(share['quantity']) for share in shares])
    with localcontext() as ctx:
        ctx.prec = 60
        result = []
        for share, take in zip(shares, parts, strict=True):
            if not take:
                continue
            moved = {**share, 'quantity': text(take)}
            for key in ('amounts', 'processing_units'):
                if key in share:
                    moved[key] = {source: text(multiply(amount, take, decimal(share['quantity'])).quantize(
                        COST_PRECISION, rounding=ROUND_DOWN)) for source, amount in share[key].items()}
            result.append(moved)
        return result


def portion(attribution, quantity):
    return {**attribution, 'quantity': text(quantity), 'shares': share_portion(attribution, quantity)}


def zero_cost(attribution):
    return {**attribution, 'shares': [{**{k: v for k, v in share.items() if k != 'processing_units'},
                                      'amounts': {code: '0' for code in share['amounts']}, 'unpriced': False}
                                      for share in attribution['shares']]}


def share_owner(part):
    return part.get('inventory_owner', part['customer_name'])


def share_identity(part):
    return part['customer_name'], share_owner(part)


def share_start(part):
    return {**{k: v for k, v in part.items() if k != 'processing_units'},
            'quantity': '0', 'amounts': {}, 'unpriced': False}


def change_balance(attribution, change, sign):
    shares = {share_identity(part): {**part, 'amounts': dict(part['amounts'])} for part in attribution['shares']}
    with localcontext() as ctx:
        ctx.prec = 60
        for part in change['shares']:
            owner = shares.setdefault(share_identity(part), share_start(part))
            owner['quantity'] = text(decimal(owner['quantity']) + sign * decimal(part['quantity']))
            owner['unpriced'] |= part['unpriced']
            for field in ('amounts', 'processing_units'):
                if field in part:
                    owner[field] = dict(owner.get(field, {}))
                    for key, amount in part[field].items():
                        owner[field][key] = text(decimal(owner[field].get(key)) + sign * decimal(amount))
            if decimal(owner['quantity']) < 0 or any(decimal(amount) < 0
                    for field in ('amounts', 'processing_units') for amount in owner.get(field, {}).values()):
                raise HTTPException(409, '原批次客户分摊或原币金额余额不足，请核对业务日和原单')
        quantity = decimal(attribution['quantity']) + sign * decimal(change['quantity'])
    return {**attribution, 'quantity': text(quantity),
            'shares': [part for part in shares.values() if decimal(part['quantity'])]}


def available_part(initial, events, contribution, day, quantity):
    """Reserve an exact slice that remains available through later returns and corrections."""
    changes = defaultdict(list)
    by_id = {row['id']: row for row in events}
    for row in events:
        void = row['kind'] == 'VOID'
        recorded = contribution(by_id.get(row['target_id'], row) if void else row)
        if recorded:
            changes[row['business_date']].append((recorded, 1 if void else -1))

    remaining = initial
    snapshots = []
    for when, actions in sorted(changes.items()):
        if when > day:
            snapshots.append(remaining)
        for recorded, sign in actions:
            remaining = change_balance(remaining, recorded, sign)
    snapshots.append(remaining)
    if quantity > decimal(remaining['quantity']):
        raise HTTPException(409, '原批次可用分摊数量不足，请核对原单')
    moved = portion(remaining, quantity)
    for balance in snapshots:
        change_balance(balance, moved, -1)
    return moved


def freeze_send(entry):
    batch, body = entry['batch_snapshot'], entry['data']
    quantity = body['quantity']
    moved = body.get('moved_segments') or {'priced_quantity': quantity, 'free_quantity': '0'}
    price = batch.get('valuation_override') or batch.get('receipt_origin', {}).get('pricing') or batch.get('pricing') or {}
    source = {key: batch.get(key, '') for key in ('id', 'original_batch_id', 'item_code', 'item_name', 'unit',
                                                   'lot', 'roll_no', 'customer_name', 'source_document')}
    inherited = batch.get('subcontract_attribution') or {}
    purchase = batch.get('procurement_receipt', {}).get('source_facts') or {}
    release = purchase.get('release_no') or batch.get('production_no')
    source['original_release_nos'] = list(dict.fromkeys([*inherited.get('original_release_nos', []), *([release] if release else [])]))
    source.update(quantity=quantity, **moved, unit_price=price.get('unit_price') or '',
                  price_unit=price.get('price_unit') or '', currency=price.get('currency') or '',
                  stock_issue_id=entry['id'])
    if attribution := body.get('moved_subcontract_attribution'):
        source['previous_shares'] = attribution['shares']
    if batch.get('shared_ownership'):
        source['shared_ownership'] = True
    if history := batch.get('stock_policy_history'):
        source['stock_policy_history'] = history
    return source


def raw_event_delta(row, send_id, entries):
    if row['kind'] in {'RAW_RETURN', 'CUTOVER_RAW_RETURN'} and row['target_id'] == send_id:
        quantity = decimal(row['quantity'])
        moved = entries[row['stock_id']]['data'].get('moved_segments') or {}
        priced = decimal(moved.get('priced_quantity', row['quantity']))
        return quantity, priced, quantity - priced
    if row['kind'] == 'RECEIVE':
        amounts = [item for item in row.get('allocations', []) if item['send_id'] == send_id]
        return tuple(sum((decimal(item[key]) for item in amounts), ZERO)
                     for key in ('quantity', 'priced_quantity', 'free_quantity'))
    return ZERO, ZERO, ZERO


def raw_capacity(view, send, entries, day):
    source = send.get('raw_source') or freeze_send(entries[send['stock_id']])
    opening = [decimal(source[key]) for key in ('quantity', 'priced_quantity', 'free_quantity')]
    events = {event['id']: event for event in view['events']}
    changes = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for row in events.values():
        void = row['kind'] == 'VOID'
        original = events.get(row['target_id'], row) if void else row
        delta = raw_event_delta(original, send['id'], entries)
        if any(delta):
            for index, amount in enumerate(delta):
                changes[row['business_date']][index] += amount if void else -amount
    # Include the active balance and every later business day's closing balance.
    limits = opening[:]
    for date in sorted(changes):
        opening = [value + change for value, change in zip(opening, changes[date], strict=True)]
        limits = [min(anchor, value) for anchor, value in zip(limits, opening, strict=True)] if date > day else opening[:]
    if day < send['business_date']:
        limits = [ZERO, ZERO, ZERO]
    return source, limits


def add_amounts(destination, amounts):
    for currency, amount in amounts.items():
        destination[currency] = text(decimal(destination.get(currency)) + decimal(amount))


def has_price(source):
    return bool(source.get('unit_price') and source.get('currency') in VALID_CURRENCIES
                and source.get('price_unit') == source['unit'])


def raw_take(view, send, entries, day, quantity, output_qty):
    source, (balance, priced, free) = raw_capacity(view, send, entries, day)
    paid = min(priced, quantity)
    unpaid = quantity - paid
    if min(paid, unpaid) < 0 or quantity > balance or unpaid > free:
        raise HTTPException(409, '原发料在所选业务日的未分摊数量或计价段不足，请按原发料重选')
    if source.get('previous_shares'):
        previous = {'quantity': source['quantity'], 'shares': source['previous_shares'], 'sources': [send['stock_id']]}

        def used(row):
            if row['kind'] == 'RAW_RETURN' and row['target_id'] == send['id']:
                return entries[row['stock_id']]['data'].get('moved_subcontract_attribution')
            return next((item.get('input_attribution') for item in row.get('allocations', [])
                         if item['send_id'] == send['id']), None)

        input_attribution = available_part(previous, view['events'], used, day, quantity)
        parts = input_attribution['shares']
        output_parts = split_quantity(output_qty, [decimal(part['quantity']) for part in parts])
        shares = [{**part, 'quantity': text(output_count),
                   **({'inventory_owner': '共用'} if source.get('shared_ownership') else {})}
                  for part, output_count in zip(parts, output_parts, strict=True)]
    else:
        input_attribution = None
        exact_price = has_price(source)
        currency = source.get('currency')
        # A documented free portion remains zero even if the paid portion lacks a price.
        amounts = {currency: text(paid * decimal(source['unit_price']))} if exact_price else {}
        original_customer = source.get('customer_name', '')
        if source.get('shared_ownership'):
            transfer = next((event for event in source.get('stock_policy_history', [])
                             if event.get('account_entries') or event.get('cutover')), {})
            original_customer = transfer.get('original_customer', original_customer)
        share = dict(customer_name=original_customer, quantity=text(output_qty),
                     amounts=amounts, unpriced=bool(paid and not exact_price))
        if source.get('shared_ownership'):
            share['inventory_owner'] = '共用'
        shares = [share]
    return dict(send_id=send['id'], stock_issue_id=send['stock_id'], batch_id=source['id'],
                root_batch_id=source['original_batch_id'], source_document=source['source_document'],
                item_code=source['item_code'], item_name=source['item_name'], lot=source['lot'], roll_no=source['roll_no'],
                customer_name=source['customer_name'], unit=source['unit'], quantity=text(quantity), output_quantity=text(output_qty),
                priced_quantity=text(paid), free_quantity=text(unpaid), unit_price=source['unit_price'],
                price_unit=source['price_unit'], currency=source['currency'], shares=shares,
                **({'input_attribution': input_attribution} if input_attribution else {}))


def merge_shares(parts, total, links):
    groups = {}
    for part in parts:
        share = groups.setdefault(share_identity(part), share_start(part))
        share['quantity'] = text(decimal(share['quantity']) + decimal(part['quantity']))
        share['unpriced'] |= part['unpriced']
        add_amounts(share['amounts'], part['amounts'])
        if part.get('processing_units'):
            add_amounts(share.setdefault('processing_units', {}), part['processing_units'])
    if any(decimal(share['quantity']) <= 0 for share in groups.values()):
        raise HTTPException(422, '每个投入客户均须有成品分摊数量。同一客户的多层原料可合计分摊')
    result = dict(quantity=text(total), shares=list(groups.values()), sources=links)
    if groups and all(share_owner(share) == '共用' for share in groups.values()):
        result['owner_override'] = '共用'
    return result


def rework_available(view, rework, day):
    balance = decimal(rework['quantity'])
    changes = defaultdict(Decimal)
    events = {row['id']: row for row in view['events']}
    for row in events.values():
        void = row['kind'] == 'VOID'
        original = events.get(row['target_id'], row) if void else row
        if original.get('rework_id') == rework['id']:
            changes[row['business_date']] += decimal(original['quantity']) * (1 if void else -1)
    lowest = balance
    for date in sorted(changes):
        balance += changes[date]
        lowest = balance if date <= day else min(lowest, balance)
    return max(ZERO, lowest) if rework['business_date'] <= day else ZERO


def rework_part(view, rework, quantity, day):
    return available_part(rework['attribution'], view['events'], lambda row: row.get('attribution')
                          if row.get('rework_id') == rework['id'] else None, day, quantity)


def eligible_sends(events, entries, day):
    active = [row for row in events if not row['voided']]

    def position(row):
        return row['business_date'], entries[row['id']]['sequence']

    # Old receipts lack frozen usage. Only subsequent raw sends have known available inputs.
    cutoff = max((position(row) for row in active
                  if row['kind'] == 'RECEIVE' and not row.get('attribution') and not row.get('rework_id')),
                 default=('', 0))
    return [row for row in active if row['kind'] == 'SEND' and row['business_date'] <= day and position(row) > cutoff]


def receive_attribution(view, payload, output, quantity, entries, day):
    events = {row['id']: row for row in view['events'] if not row['voided']}
    if payload.rework_id:
        rework = events.get(payload.rework_id)
        if (not rework or rework['kind'] != 'REWORK' or rework['output_id'] != output['id']
                or quantity > rework_available(view, rework, day)):
            raise HTTPException(409, '原退修凭证与产物不符或剩余回修量不足')
        attribution = rework.get('attribution')
        result = {'rework_id': rework['id']}
        if attribution:
            result['attribution'] = rework_part(view, rework, quantity, day)
            result['attribution'].setdefault('valuation_origin',
                entries[rework['stock_id']]['data']['subcontract_receipt_id'])
        return result

    if view['process'] != '贴合' and not view.get('fee_version'):
        if payload.allocations or payload.same_material_weighted:
            raise HTTPException(422, '该历史单不支持此回仓分摊方式')
        if any(row['kind'] == 'REWORK' and row['output_id'] == output['id'] and Decimal(row['remaining']) > 0
               and entries[row['stock_id']]['batch_snapshot'].get('stock_policy_history') for row in events.values()):
            original_received = sum((decimal(row['quantity']) for row in events.values() if row['kind'] == 'RECEIVE'
                and row['output_id'] == output['id'] and not row.get('rework_id')), ZERO)
            if original_received + quantity > decimal(output['planned']):
                raise HTTPException(422, '本次实收含已变更归属或估值的回修料，请选择原退修凭证')
        return {}

    sends = eligible_sends(view['events'], entries, day)
    if not sends and not payload.allocations:
        if view.get('trace_attribution'):
            raise HTTPException(409, '请先登记原料实发，再点收换号产物')
        return {}

    selections = [(item.send_id, decimal(item.quantity), decimal(item.output_quantity)) for item in payload.allocations]
    if payload.same_material_weighted:
        limits = [(send, raw_capacity(view, send, entries, day)[1][0]) for send in sends]
        sources = [(send, remaining) for send, remaining in limits if remaining > 0]
        identities = {(send['batch']['item_code'], send['batch']['unit'], send['batch']['material_category'])
                      for send, _ in sources}
        if (not view.get('fee_version') or len(identities) != 1 or not sources
                or sources[0][0]['batch']['unit'] != output['unit']
                or sum((remaining for _, remaining in sources), ZERO) < quantity):
            raise HTTPException(409, '只能对本单同料同单位且额度充足的原料加权；请改按原发料逐笔分摊')
        portions = split_quantity(quantity, [remaining for _, remaining in sources])
        selections = [(send['id'], take, take) for (send, _), take in zip(sources, portions, strict=True) if take]
    if not selections and len(sends) == 1 and sends[0]['unit'] == output['unit']:
        selections = [(sends[0]['id'], quantity, quantity)]
    if not selections:
        raise HTTPException(422, '请选择原发料并填写实际投入与成品分摊，回修请选择原退修凭证')
    by_id = {send['id']: send for send in sends}
    if any(key not in by_id for key, _, _ in selections):
        raise HTTPException(422, '分摊仅可选择本单有效、且在回仓日期前实发的原料')
    if sum((item[2] for item in selections), ZERO) != quantity:
        raise HTTPException(422, '成品分摊合计必须等于本次实收量')
    facts = [raw_take(view, by_id[key], entries, day, used, received) for key, used, received in selections]
    links = list(dict.fromkeys(item['stock_issue_id'] for item in facts))
    result = merge_shares((part for item in facts for part in item['shares']), quantity, links)
    original_releases = [number for key in links
                         for number in freeze_send(entries[key]).get('original_release_nos', [])]
    if original_releases:
        result['original_release_nos'] = list(dict.fromkeys(original_releases))
    history = {event['id']: event for key in links
               for event in entries[key]['batch_snapshot'].get('stock_policy_history', [])}
    if history:
        result['stock_policy_history'] = list(history.values())
    return {'allocations': facts, 'attribution': result,
            **({'allocation_basis': 'SAME_MATERIAL_WEIGHTED'} if payload.same_material_weighted else {})}


def loss_evidence(view, entries, day):
    raw = []
    if view.get('trace_attribution') or any(row.get('allocations') for row in view['events'] if not row['voided']):
        for send in eligible_sends(view['events'], entries, day):
            _, (balance, _, _) = raw_capacity(view, send, entries, day)
            if balance > 0:
                raw.append(raw_take(view, send, entries, day, balance, balance))
    rework = []
    for row in view['events']:
        if row['kind'] == 'REWORK' and not row['voided'] and (balance := rework_available(view, row, day)) > 0:
            evidence = dict(rework_id=row['id'], stock_id=row.get('stock_id', ''), item_name=row['item_name'],
                            output_id=row['output_id'], batch_id=row['target_id'], unit=row['unit'], quantity=text(balance))
            if attribution := row.get('attribution'):
                evidence['shares'] = rework_part(view, row, balance, day)['shares']
            rework.append(evidence)
    return raw, rework
