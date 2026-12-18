"""Price choices for one delivery line. Resolve again under the posting lock."""
from decimal import Decimal

from fastapi import HTTPException

from app.services.fabric_receipt_pricing import evidence, purchase_price_reference, valid_receipt_price


PRICE_BASES = {
    'PRIOR': '沿同一采购版本前批确认单价和币种',
    'PURCHASE': '按本次采购版本的单价和币种入库',
    'DELIVERY': '仓管确认原送货单价和币种入库',
    'MANUAL': '仓管手填本次入库单价和币种',
}


def price_options(line, facts=None, context=None, revision=None):
    candidates = []
    if facts:
        prior = (context or {}).get('confirmed_prices', {}).get(revision)
        candidates.extend([('PRIOR', prior), ('PURCHASE', purchase_price_reference(facts))])
    candidates.append(('DELIVERY', dict(unit_price=line.unit_price, price_unit=line.price_unit, currency=line.currency)))
    return [dict(source=source, **price) for source, candidate in candidates
            if (price := valid_receipt_price(candidate, line.unit))]


def confirmed_pricing(amount, line, choice, options):
    if not choice and not options:
        return {'awaiting_purchase_price': True}
    selected = choice.model_dump() if choice else options[0]
    source = selected['source']
    if source != 'MANUAL':
        original = next((p for p in options if p['source'] == source), None)
        if not original or any(original[k] != selected[k] for k in ('currency', 'price_unit')) or (
                Decimal(original['unit_price']) != Decimal(selected['unit_price'])):
            raise HTTPException(409, '所选入库价格与原单不符，请刷新后核对单价、币种和计价单位')
        selected = original
    return {**evidence(amount, line.unit, selected), 'receipt_price_source': source, 'price_basis': PRICE_BASES[source]}
