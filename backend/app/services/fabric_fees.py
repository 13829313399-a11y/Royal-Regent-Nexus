"""Immutable tax-inclusive quotes and per-output charges derived from posted subcontract vouchers."""

from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from uuid import uuid4

from fastapi import HTTPException

from app.services import fabric_periods

QUOTE = 'SUB_QUOTE'
PRICE = 'SUB_PRICE'
ZERO = Decimal(0)
CENT = Decimal('0.01')


def require(ok, message, status=422):
    if not ok:
        raise HTTPException(status, message)


def money(amount):
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def scope(quote):
    return tuple(quote[k] for k in ('processor_id', 'process', 'item_code', 'specification', 'unit'))


def quotes(entries):
    return [row['data'] for row in entries.values() if row['kind'] == QUOTE]


def save_quote(payload, actor, now, entries, catalog):
    processor = next((e['data'] for e in reversed(list(entries.values()))
                      if e['kind'] == 'SUB_PROCESSOR' and e['data']['id'] == payload.processor_id), None)
    require(processor and processor['active'] and payload.process in processor['processes']
            and payload.process in ('捆条', '贴合'), '请选择启用的加工厂及其适用的捆条或贴合工艺')
    require(payload.item_code or payload.specification, '请填写适用料号或规格')
    if payload.item_code:
        material = next((r for r in catalog.values() if r['item_code'] == payload.item_code), None)
        require(material, '请核对物料资料中的适用料号')
        require(payload.unit in ('匹', material['unit']), '计价单位须与产物一致，按匹计费请选择匹')
    if payload.process == '捆条':
        require(payload.unit in ('码', '匹'), '捆条按码或匹计费')
    item = payload.model_dump(mode='json', exclude={'request_id', 'factory_id', 'expected_revision'})
    require(not any(scope(old) == scope(item) and old['effective_date'] == item['effective_date']
                    for old in quotes(entries)), '同厂同工艺、料号、规格和单位已有同日生效报价，请核对原报价', 409)
    return dict(item, id='JQ-' + uuid4().hex[:16], actor=actor.display_name, recorded_at=now.isoformat())


def applicable(rows, order, output):
    latest = {}
    for quote in rows:
        if (quote['processor_id'] != order['processor']['id'] or quote['process'] != order['process']
                or quote['effective_date'] > order['business_date']
                or quote['unit'] not in ('匹', output['unit'])
                or (quote['item_code'] and quote['item_code'] != output['item_code'])
                or (quote['specification'] and quote['specification'] != output['specification'])):
            continue
        key = scope(quote)
        if key not in latest or latest[key]['effective_date'] < quote['effective_date']:
            latest[key] = quote
    return list(latest.values())


def select_price(form, order, output, rows, actor, now, day):
    options = applicable(rows, order, output)
    if form.quote_id:
        options = [row for row in options if row['id'] == form.quote_id]
        require(options, '所选报价与下单日、加工厂、工艺、料号、规格或单位不符，请重新核对', 409)
    if not options:
        require(form.override_price is None and not form.price_reason and not form.billing_quantity,
                '请先登记适用报价，暂无报价可保留待核价')
        return None
    require(len(options) == 1, '有多条适用报价，请按原单选择一条')
    quote = options[0]
    if form.override_price is not None:
        require(form.price_reason, '本单临时调价请填写原因')
    else:
        require(not form.price_reason, '请填写本单临时调价后的单价')
    require((quote['unit'] == '匹') == bool(form.billing_quantity), '仅按匹计价时须填写预计计费匹数')
    return dict(quote_id=quote['id'], unit=quote['unit'], unit_price=form.override_price if form.override_price is not None else quote['unit_price'],
                original_price=quote['unit_price'], minimum=quote['minimum'], basis=quote['basis'],
                effective_date=quote['effective_date'], price_reason=form.price_reason, business_date=day,
                billing_quantity=form.billing_quantity, actor=actor.display_name, recorded_at=now.isoformat())


def priced_output(output, pricing):
    estimate = None
    if pricing:
        quantity = pricing['billing_quantity'] or output['planned']
        with localcontext() as ctx:
            ctx.prec = 60
            estimate = str(money(max(Decimal(quantity) * Decimal(pricing['unit_price']), Decimal(pricing['minimum']))))
    return {**output, 'pricing': pricing, 'estimated_amount': estimate}


def price_order(order, payload, entries, actor, now):
    rows = quotes(entries)
    counts = Counter(line.id for line in payload.outputs)
    for i, (form, output) in enumerate(zip(payload.outputs, order['outputs'], strict=True)):
        output.update(material_id=form.id, article_no=form.article_no, specification=form.specification)
        if counts[form.id] > 1:
            output['id'] = 'WP-' + uuid4().hex[:16]
        pricing = select_price(form, order, output, rows, actor, now, order['business_date'])
        order['outputs'][i] = priced_output(output, pricing)
    order.update(fee_version=1, trace_attribution=True)
    return order


def apply_prices(order, entries):
    if not order.get('fee_version'):
        return order
    additions = {e['data']['output_id']: e['data'] for e in entries.values()
                 if e['kind'] == PRICE and e['data']['order_id'] == order['id']}
    if not additions:
        return order
    return {**order, 'outputs': [priced_output(line, additions[line['id']]['pricing'])
                                 if line['id'] in additions else line for line in order['outputs']]}


def supplement(db, order_id, payload, entries, actor, now):
    order = next((e['data'] for e in entries.values() if e['kind'] == 'SUB_ORDER' and e['data']['id'] == order_id), None)
    require(order and order.get('fee_version'), '请选择本仓有待核价明细的委外单', 404)
    day = payload.business_date.isoformat()
    require(day >= order['business_date'], '核价日期不能早于下单日期')
    output = next((line for line in apply_prices(order, entries)['outputs'] if line['id'] == payload.output_id), None)
    require(output and not output['pricing'], '该明细不属于本单或已锁价，不能重复核价', 409)
    pricing = select_price(payload, order, output, quotes(entries), actor, now, day)
    require(pricing, '请先补录适用原下单日期的报价')
    expected = set()
    if pricing['unit'] == '匹':
        active = active_actions(entries, order_id)
        for key, row in active.items():
            if row['kind'] == 'RECEIVE' and row['output_id'] == output['id']:
                repair = active.get(row.get('rework_id'))
                if not repair or not free_repair(repair, pricing):
                    expected.add(key)
    require(set(payload.receipt_quantities) == expected, '请按本行有效的收费点收凭证逐笔填写实际计费匹数')
    return dict(order_id=order_id, output_id=output['id'], business_date=day, pricing=pricing,
                receipt_quantities=payload.receipt_quantities, accounting_month=fabric_periods.intake(db, day))


def record_repair(payload, output, facts):
    if 'pricing' not in output:
        require(not payload.responsibility and payload.rework_unit_price is None and not payload.fee_reason,
                '历史委外单不补记返工费')
        return
    require(payload.responsibility, '请选择退修责任方')
    base = output['pricing']
    default = '0' if payload.responsibility == 'PROCESSOR' else base['unit_price'] if base else None
    price = payload.rework_unit_price
    if payload.responsibility == 'SHARED':
        require(price is not None and payload.fee_reason, '双方责任请明确约定返工单价和协商依据')
    if price is not None and (default is None or Decimal(price) != Decimal(default)):
        require(payload.fee_reason, '返工计费有调整，请填写协商依据')
    facts.update(responsibility=payload.responsibility, rework_unit_price=price if price is not None else default,
                 fee_reason=payload.fee_reason)


def free_repair(repair, pricing):
    price = repair.get('rework_unit_price')
    return Decimal(price if price is not None else pricing['unit_price']) == 0


def record_quantity(payload, output, facts, events):
    pricing = output.get('pricing')
    by_roll = pricing and pricing['unit'] == '匹'
    repair = events.get(payload.rework_id)
    if by_roll and (not repair or not free_repair(repair, pricing)):
        require(payload.billing_quantity, '请填写本次实际计费匹数')
    if payload.billing_quantity:
        require(by_roll, '只有按匹报价的点收才填写实际计费匹数')
        facts['billing_quantity'] = payload.billing_quantity
    if 'pricing' in output and not repair:
        original = sum((Decimal(row['quantity']) for row in events.values()
                        if row['kind'] == 'RECEIVE' and row['output_id'] == output['id']
                        and not row.get('rework_id')), ZERO)
        require(original + Decimal(facts['quantity']) <= Decimal(output['planned']),
                '本次含回修产物，请选择原退修凭证，避免重复计算加工费', 409)


def active_actions(entries, order_id):
    actions = {row['id']: row['data'] for row in entries.values()
               if row['kind'] == 'SUB_ACTION' and row['data']['order_id'] == order_id}
    voided = {row['target_id'] for row in actions.values() if row['kind'] == 'VOID'}
    return {key: row for key, row in actions.items() if key not in voided and row['kind'] != 'VOID'}


def receipt_line(order, output, key, row, repair, addition, accumulated):
    pricing = output['pricing'] or {}
    unit = pricing.get('unit', output['unit'])
    price = pricing.get('unit_price')
    if repair and repair.get('rework_unit_price') is not None:
        price = repair['rework_unit_price']
    counted = row['quantity']
    if unit == '匹':
        counted = row.get('billing_quantity') or addition.get('receipt_quantities', {}).get(key)
        if not counted and repair and free_repair(repair, pricing):
            counted = '0'
    amount = None
    if price is not None and counted and (pricing or Decimal(price) == 0):
        # Difference of rounded cumulative charges keeps split receipts equal to the line total.
        group = row.get('rework_id', '')
        previous = accumulated[group]
        accumulated[group] += Decimal(counted) * Decimal(price)
        amount = str(money(accumulated[group]) - money(previous))
    return dict(id=key, order_id=order['id'], output_id=output['id'], processor_id=order['processor']['id'],
                receipt_id=row['stock_id'], voucher=row['voucher'], item_code=output['item_code'],
                article_no=output['article_no'], item_name=output['item_name'], source_no=order['source_no'], fkb_no=order.get('fkb_no', ''),
                business_date=row['business_date'], price_date=pricing.get('business_date'), currency='CNY',
                physical_quantity=row['quantity'], physical_unit=row['unit'], quantity=counted, unit=unit,
                unit_price=price, minimum='0' if repair else pricing.get('minimum'), amount=amount,
                kind='REWORK' if repair else 'NORMAL')


def output_lines(order, output, receipts, active, addition, closure):
    if not receipts:
        return []
    lines = []
    accumulated = defaultdict(Decimal)
    normal = []
    # Allocate fractional cents in business-date order, preserving posting order on ties.
    for key, row in sorted(receipts, key=lambda pair: pair[1]['business_date']):
        repair = active.get(row.get('rework_id'))
        line = receipt_line(order, output, key, row, repair, addition, accumulated)
        lines.append(line)
        if not repair:
            normal.append(line)
    if not normal or not output['pricing']:
        return lines
    received = sum((Decimal(line['physical_quantity']) for line in normal), ZERO)
    short = received < Decimal(output['planned'])
    if short and not closure:
        return lines
    difference = money(Decimal(output['pricing']['minimum'])) - money(accumulated[''])
    if difference > 0:
        # Keep the original quantities intact. A minimum charge is not another receipt.
        # For same-day receipts use the last posted one as the cost anchor.
        final = max(enumerate(normal), key=lambda pair: (pair[1]['business_date'], pair[0]))[1]
        day = closure['business_date'] if short else final['business_date']
        lines.append(dict(final, kind='MINIMUM', id=f"{order['id']}:{output['id']}:min",
                          business_date=day, quantity='0', physical_quantity='0', unit_price='0',
                          amount=str(difference)))
    return lines


def fee_lines(entries):
    """Current effective vouchers only. Pass the period replay prefix to get a historical view."""
    orders, groups = {}, defaultdict(dict)
    for row in entries.values():
        body = row['data']
        if row['kind'] == 'SUB_ORDER' and body.get('fee_version'):
            orders[body['id']] = body
        elif row['kind'] in ('SUB_PRICE', 'SUB_ACTION'):
            groups[body['order_id']][row['id']] = row

    lines = []
    with localcontext() as ctx:
        ctx.prec = 60
        for order_id, order in orders.items():
            events = groups[order_id]
            active = active_actions(events, order_id)
            additions = {e['data']['output_id']: e['data'] for e in events.values() if e['kind'] == PRICE}
            receipts = defaultdict(list)
            closure = None
            for key, action in active.items():
                if action['kind'] == 'RECEIVE':
                    receipts[action['output_id']].append((key, action))
                elif action['kind'] == 'CLOSE':
                    closure = action
            for output in apply_prices(order, events)['outputs']:
                output_id = output['id']
                lines.extend(output_lines(order, output, receipts[output_id], active,
                                          additions.get(output_id, {}), closure))
    return lines
