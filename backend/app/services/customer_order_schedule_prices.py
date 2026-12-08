"""Read only customer-approved, explicitly labelled prices from the uploaded schedule."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re
from unicodedata import normalize


@dataclass(frozen=True)
class PriceRule:
    suffix: str
    sheets: tuple[str, ...]
    match_pack: bool


SUMMARIES = ('接单表', '正单评审表')
RULES = {
    ('huaxing', 'barter'): PriceRule('hkd', SUMMARIES, True),
    ('huaxing', 'shushupapa'): PriceRule('usd', SUMMARIES, True),
    ('huaxing', 'buzzbee'): PriceRule('hkd', SUMMARIES, True),
    ('huakang-d', 'maxx'): PriceRule('hkd', SUMMARIES, False),
    ('huadeng', 'casdon'): PriceRule('hkd', ('接单表',), False),
}
KEY_FIELDS = {
    'product_no', 'customer_name', 'customer_country', 'country',
    'po_no', 'reference_no', 'contract_no', 'units_per_carton',
    'packaging', 'product_version',
}
PRICE_FIELDS = {'unit_price_hkd', 'unit_price_usd', 'unit_price_cny'}


@dataclass(frozen=True)
class SchedulePrice:
    price: Decimal
    po_no: str
    cell: str


def exact_key(value):
    from .customer_order_unified import _text

    return ''.join(normalize('NFKC', _text(value)).casefold().split())


def key_for(rule, customer, product, packaging):
    from .customer_order_huaxing_unified import outer_pack

    customer, product = exact_key(customer), exact_key(product)
    pack = outer_pack(packaging) if rule.match_pack else ''
    if customer and product and (pack or not rule.match_pack):
        return customer, product, pack
    return None


def read_schedule_prices(workbook, rule):
    from .customer_order_unified import _normalized_header, _number, _text

    index = defaultdict(list)
    column = 14 if rule.suffix == 'hkd' else 16
    headers = {'单价HK', '单价HKD', '单价HK$'} if rule.suffix == 'hkd' else {'单价USD', '单价US$'}
    for name in rule.sheets:
        sheet = workbook[name]
        order_area = True
        read = False
        for number, values in enumerate(sheet.iter_rows(min_row=3, max_col=column, values_only=True), 3):
            if not read:
                if number > 4:
                    break
                fields = tuple(_normalized_header(values[c]) for c in (4, 5, 6, 10))
                read = fields == ('P/O#:', '客名', '产品编号', '装箱') and _normalized_header(values[column - 1]) in headers
                continue
            marker = _text(values[0])
            if marker == '取消单':
                order_area = False
            elif marker == '已走货订单':
                order_area = True
            if not order_area or '取消' in _text(values[1]):
                continue
            if not any(_text(value) for value in values[2:5]):
                continue
            qty, price = _number(values[9]), _number(values[column - 1])
            if qty is None or qty <= 0 or price is None or price <= 0:
                continue
            key = key_for(rule, values[5], values[6], values[10])
            if key:
                letter = 'N' if column == 14 else 'P'
                index[key].append(SchedulePrice(price, exact_key(values[4]), f'{name}!{letter}{number}'))
    return index


def missing_source_price(row):
    from .customer_order_unified import _text

    if row.get('_shushupapa_unmapped_source_price') or _text(row.get('_shushupapa_source_amount_usd')):
        return False
    return not any(_text(row.get(field)) for field in PRICE_FIELDS | {
        'unit_price', 'source_unit_price_hkd', 'amount_hkd', 'amount_usd', 'amount_cny',
    })


def apply_schedule_price(row, index, rule, schedule_name, *, source_pack):
    from .customer_order_unified import _issue, _number, _number_text, _text

    if not missing_source_price(row) or row.get('document_kind') in {'cancellation', 'supplementary_contract'}:
        return
    order_type = exact_key(row.get('order_type'))
    if order_type not in {'', '正单', '正式po', '确定订单'} or any(
            issue.get('code') == 'order_type_unresolved' for issue in row.get('issues', [])):
        return
    currency = _text(row.get('_huadeng_source_currency')).upper()
    casdon_price = row.get('_regional_customer') == 'casdon'
    if currency not in ('', rule.suffix.upper()) and not (casdon_price and currency == 'USD'):
        return
    key = key_for(rule, row.get('customer_name'), row.get('product_no'), source_pack)
    matches = index.get(key, [])
    po_no = exact_key(row.get('end_customer_po') or row.get('po_no'))
    same_po = [candidate for candidate in matches if po_no and candidate.po_no == po_no]
    matches = same_po or matches
    price_field, amount_field = f'unit_price_{rule.suffix}', f'amount_{rule.suffix}'
    prices = {candidate.price for candidate in matches}
    if len(prices) != 1:
        if len(prices) > 1:
            row.setdefault('issues', []).append(_issue(
                'warning', 'schedule_price_conflict', price_field,
                '当前排期内相同取价条件有多个单价，本单价格留空供核对，仍可保存和生成。'))
        return
    source = matches[0]
    qty = _number(row.get('quantity'))
    row[price_field] = _number_text(source.price)
    row[amount_field] = (_number_text((qty * source.price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
                         if qty is not None else '')
    description = f'当前客户排期 · {schedule_name} · {source.cell} · {rule.suffix.upper()}'
    if same_po:
        description += ' · 同 PO'
    row.setdefault('lineage', {}).update({price_field: description, amount_field: '数量 × 当前排期单价'})
    row['po_price_source'] = description
    history_fields = {price_field, amount_field}
    if casdon_price:
        row['_schedule_price_original_currency'] = currency
        row['_huadeng_source_currency'] = 'HKD'
        history_fields.update(('unit_price_usd', 'amount_usd'))
    row['_po_price_history_fields'] = sorted(history_fields)
    row['_schedule_price_fields'] = sorted(history_fields)
    resolved_fields = {price_field, 'unit_price_usd'} if casdon_price else {price_field}
    row['issues'] = [
        issue for issue in row.get('issues', [])
        if not (issue.get('field') in resolved_fields and 'missing' in issue.get('code', ''))
    ]
    if casdon_price:
        row['issues'].append(_issue(
            'warning', 'casdon_schedule_price_used', price_field,
            '已采用当前排期的港币单价。若本单有特殊价格，可在这里更正。'))



def invalidate_edited_schedule_prices(row, edited):
    from .customer_order_unified import _issue

    schedule_fields = set(row.get('_schedule_price_fields', ()))
    if not schedule_fields:
        return
    if not edited & (KEY_FIELDS | PRICE_FIELDS):
        if 'quantity' in edited:
            from .customer_order_unified import _number, _number_text

            qty = _number(row.get('quantity'))
            for suffix in ('hkd', 'usd'):
                amount_field = 'amount_' + suffix
                if amount_field not in schedule_fields or amount_field in edited:
                    continue
                price = _number(row.get('unit_price_' + suffix))
                row[amount_field] = (_number_text((qty * price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
                                     if qty is not None and price is not None else '')
        return
    row.pop('_schedule_price_fields', None)
    row.pop('po_price_source', None)
    if '_schedule_price_original_currency' in row:
        currency = row.pop('_schedule_price_original_currency')
        row['_huadeng_source_currency'] = 'USD' if 'unit_price_usd' in edited else 'HKD' if 'unit_price_hkd' in edited else currency
    row['_po_price_history_fields'] = sorted(set(row.get('_po_price_history_fields', ())) - schedule_fields)
    lineage = row.setdefault('lineage', {})
    for field in schedule_fields - edited:
        row[field] = ''
        lineage.pop(field, None)
    for field in schedule_fields & edited & PRICE_FIELDS:
        lineage[field] = '业务人工更正'
    for issue in row.get('issues', []):
        if issue.get('code') == 'casdon_schedule_price_used':
            issue['message'] = ('已采用本单人工更正的价格。' if edited & PRICE_FIELDS else
                                '本单取价条件已更改，原排期参照价格已清空。')
    if not edited & PRICE_FIELDS:
        price = 'unit_price_hkd' if 'unit_price_hkd' in schedule_fields else 'unit_price_usd'
        row.setdefault('issues', []).append(_issue(
            'warning', 'schedule_price_identity_edited', price,
            '本单取价条件已更改，原排期参照价格已清空；可补价或继续生成。'))


def write_huaxing_summary_prices(workbook, order_row, review_row, row):
    from .customer_order_unified import _excel_value, _number

    # A spare row can contain another order's literal-price formula. Write only
    # the approved source price and quantity-based amount on these new rows.
    order, review = (workbook[name] for name in SUMMARIES)
    for price_col, amount_col, letter, suffix in ((14, 15, 'N', 'hkd'), (16, 17, 'P', 'usd')):
        price = _number(row.get('unit_price_' + suffix))
        amount = _number(row.get('amount_' + suffix))
        order.cell(order_row, price_col).value = _excel_value(price)
        reference = f"'接单表'!{letter}{order_row}"
        review.cell(review_row, price_col).value = f'=IF(LEN({reference})=0,"",{reference})' if price is not None else None
        for sheet, index in ((order, order_row), (review, review_row)):
            sheet.cell(index, amount_col).value = (
                f'=IF(OR(LEN(J{index})=0,LEN({letter}{index})=0),"",ROUND(J{index}*{letter}{index},2))'
                if price is not None and _number(row.get('quantity')) is not None else _excel_value(amount)
            )
