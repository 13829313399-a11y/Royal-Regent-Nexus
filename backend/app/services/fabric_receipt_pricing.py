"""Receipt amount evidence; no inventory valuation or payment approval."""
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fastapi import HTTPException

PRICE_FIELDS = ('unit_price', 'price_unit', 'currency')


def excel_reference_price(value):
    """Remove a binary serialization tail only at an otherwise valid six-decimal price."""
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,12}\.\d{7,40}', value):
        return value
    price = Decimal(value)
    rounded = Decimal(format(price, '.15g')).normalize()
    # Excel carries 15 significant digits. Keep genuine sub-micro prices and
    # higher-precision quotes for review rather than rounding them to fit.
    if rounded.as_tuple().exponent < -6 or abs(price - rounded) > Decimal('1e-9'):
        return value
    return format(rounded, 'f')


def purchase_price_reference(facts):
    """Old tracking rows without an explicit currency used CNY."""
    unit = facts.get('unit')
    if not unit:
        return None
    price = facts.get('unit_price')
    return dict(unit_price=None if price in (None, '') else excel_reference_price(str(price)), price_unit=unit, currency=facts.get('currency') or 'CNY')


def purchase_receipt_default(facts, context, revision):
    """Use only this revision's confirmed price or its own valid purchase price."""
    if (facts.get('source_type') or 'PURCHASE') != 'PURCHASE':
        return None
    prior = (context or {}).get('confirmed_prices', {}).get(revision)
    for candidate, from_prior in ((prior, True), (purchase_price_reference(facts), False)):
        valid = valid_receipt_price(candidate, facts.get('unit'))
        if valid:
            return dict(**valid, from_prior=from_prior)
    return None


def valid_receipt_price(candidate, unit):
    if not candidate or not unit or candidate.get('price_unit') != unit:
        return None
    currency = candidate.get('currency')
    if currency != 'CNY':
        return None
    price = candidate.get('unit_price')
    if price in ('', None):
        return None
    raw = str(price).strip()
    if '.' in raw:
        raw = raw.rstrip('0').rstrip('.')
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,6})?', raw):
        return None
    return dict(unit_price=raw, price_unit=unit, currency=currency)


def omit_empty_prices(body):
    # New optional defaults must not change exact retries of old stock requests.
    for item in body.get('items', [body]):
        for field in PRICE_FIELDS:
            if not item.get(field):
                item.pop(field, None)
    return body


def line_shares(amounts):
    """Allocate each extra cent where the cumulative line amount rounds up, in posting order."""
    with localcontext() as context:
        context.prec = 56
        running = posted = Decimal(0)
        shares = []
        for amount in amounts:
            running += amount
            rounded = running.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            shares.append(rounded - posted)
            posted = rounded
        return shares


def allocate_line_prices(parts):
    """The parts of a single receipt line share a price. Only paid quantities count."""
    if len(parts) < 2:
        return
    shares = line_shares(Decimal(qty) * Decimal(price['unit_price']) for price, qty in parts)
    for (price, _), share in zip(parts, shares, strict=True):
        price['amount'] = format(share, '.2f')


def evidence(total, unit, body):
    price = body.get('unit_price', '').strip()
    price_unit = body.get('price_unit', '').strip()
    currency = body.get('currency', '')
    if not price:
        return {**{k: body[k] for k in PRICE_FIELDS if body.get(k)}, 'amount': ''} if price_unit or currency else {}
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,6})?', price) or Decimal(price) >= Decimal('1e12'):
        raise HTTPException(422, '入库单价须为非负数字，小于一万亿且最多六位小数')
    if not currency:
        raise HTTPException(422, '填写入库单价时请选择币种')
    if price_unit != unit:
        raise HTTPException(422, '入库单价必须按本次实收单位填写，不能自动换算计价单位')
    with localcontext() as context:
        context.prec = 50
        amount = (Decimal(total) * Decimal(price)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return dict(unit_price=price, price_unit=price_unit, currency=currency, amount=format(amount, '.2f'),
                price_basis='本次入库录入；实收总量乘单价，整单四舍五入至两位小数')
