"""Explicit unified-schedule field rules for Huadeng and Huakang D."""
from datetime import date, timedelta
from decimal import Decimal
import re

from openpyxl.utils.datetime import to_excel


CUSTOMERS = {
    'huakang-c': {'jakks'},
    'huadeng': {'casdon', 'jakks', 'simba', 'spin', 'goliath'},
    'huakang-d': {'index', 'jazwares', 'maxx', 'strottman', 'ubtech', 'seasons'},
}
TARGET_TEMPLATE = 'HEYUAN_BUSINESS_UNIFIED_REGIONAL_V3'
CASDON_HEADERS = {
    'country': '走货国家', 'container_type': '柜型/车型', 'brand': '品牌',
    'end_customer_po': '客PO', 'remarks': '备注',
}


def is_jakks(factory_id, customer_code):
    return customer_code == 'jakks' and factory_id in {'huadeng', 'huakang-c'}


def uses_huadeng_layout(factory_id, customer_code):
    return (factory_id == 'huadeng' and enabled(factory_id, customer_code)) or is_jakks(factory_id, customer_code)


def enabled(factory_id, customer_code):
    return customer_code in CUSTOMERS.get(factory_id, set())


def extra_columns(sheet, factory_id, customer_code):
    from app.services.customer_order_unified import _normalized_header
    headers = CASDON_HEADERS if (factory_id, customer_code) == ('huadeng', 'casdon') else {}
    if (factory_id, customer_code) == ('huadeng', 'goliath'):
        headers = {'remarks': '备注'}
    columns = {}
    for field, label in headers.items():
        matches = [c.column for c in sheet[3] if c.column > 28 and _normalized_header(c.value) == _normalized_header(label)]
        if len(matches) == 1:
            columns[field] = matches[0]
    return columns


def history_reference(factory_id, customer_code, contract, reference, po):
    if factory_id == 'huakang-d':
        return reference or po or contract
    return reference or contract or po


def history_number(cell, workbook, customer_code, *, pack=False):
    from app.services.customer_order_unified import _text
    if isinstance(cell.value, date):
        # Excel dates in numeric columns are serials with the wrong cell format.
        return _text(to_excel(cell.value, workbook.epoch))
    value = _text(cell.value)
    if customer_code == 'simba' and pack and re.fullmatch(r'\d+\s*/\s*\d+', value):
        return value.split('/')[-1].strip()
    return value


def map_huadeng(row, record, customer_code):
    from app.services.customer_order_unified import _text
    row['_regional_customer'] = customer_code
    # Legacy preview strings are not national standards or product packaging.
    row['standard'] = _text(record.get('national_standard'))
    row['packaging'] = _text(record.get('product_packaging'))
    if customer_code == 'casdon':
        row['remarks'] = _text(record.get('remarks'))
        row['_casdon_original_sku'] = bool(record.get('_casdon_original_sku'))
        row['end_customer_po'] = _text(record.get('po_no'))
        row['_casdon_source_customer_po'] = _text(record.get('_casdon_source_customer_po'))
        row['po_no'] = _text(record.get('contract_no'))
        row['reference_no'] = _text(record.get('contract_no'))
    elif customer_code == 'jakks':
        row['order_type'] = row.get('order_type') or '正单'
        if record.get('document_kind') == 'cancellation':
            row['document_kind'] = 'cancellation'
            row['order_type'] = '取消单'
            row['cancellation_evidence'] = _text(record.get('cancellation_evidence'))
        if record.get('document_kind') == 'supplementary_contract':
            row['_jakks_supplementary'] = True
            row.setdefault('issues', []).append({
                'severity': 'warning', 'code': 'supplementary_contract', 'field': 'order_type',
                'message': '补充合同（箱唛资料）先行排产；未提供的价格保持空白，正式 PO 到齐后核对，避免重复排单。',
                'can_skip': False,
            })
        row['packaging'] = _text(record.get('product_packaging'))
        for field, label in (('standard', 'PRODUCT MEETS'), ('packaging', 'NOTES')):
            if row.get(field):
                row.setdefault('lineage', {})[field] = f"{record.get('source_file', '')} · PO {label}"
        row['unit_price_usd'] = _text(record.get('unit_price_usd'))
        row['amount_usd'] = _text(record.get('total_usd'))
        row['confirmation_no'] = _text(record.get('confirmation_no'))
        row['source_line_no'] = _text(record.get('source_line_no'))
        row['reference_no'] = row['confirmation_no'] or _text(record.get('contract_no'))
        if row['confirmation_no'] and row['source_line_no']:
            row['reference_no'] += '-' + row['source_line_no']
            row.setdefault('lineage', {})['source_line_no'] = f"PO Line#: {record.get('source_line_no_raw') or row['source_line_no']}"
        row['_missing_confirmation'] = not _text(record.get('confirmation_no'))
        unit = _text(record.get('unit')).upper()
        if unit and unit not in {'PC', 'PCS', 'PCE', 'EA', 'EACH', '件', '个'}:
            row.setdefault('issues', []).append({
                'severity': 'blocked', 'code': 'unsupported_quantity_unit', 'field': 'quantity',
                'message': f'此单数量单位为 {unit}，不能按成品件数写入；请核对是否为 Jakks 客户 PO。',
                'can_skip': False,
            })
    elif customer_code == 'simba':
        contract, line = _text(record.get('contract_no')), _text(record.get('contract_line'))
        row['reference_no'] = f'{contract}/{line}' if contract and line and '/' not in contract else contract
    elif customer_code in {'spin', 'spin-master'}:
        row['reference_no'] = _text(record.get('unified_reference'))
        row['product_no'] = _text(record.get('material_group'))
    else:
        row['reference_no'] = _text(record.get('contract_no') or record.get('po_no'))
    aliases = {
        'carton_mark': ('carton_mark', 'shipping_mark'),
        'customer_label': ('customer_label',), 'date_code': ('date_code',),
        'container_type': ('container_type',), 'brand': ('brand',),
    }
    for field, sources in aliases.items():
        for source in sources:
            if record.get(source) not in (None, ''):
                row[field] = _text(record[source])
                break
    row.setdefault('lineage', {})['reference_no'] = f'华登 {customer_code} PO · 订单识别号'
    if customer_code in {'jakks', 'goliath'}:
        row['_huadeng_source_currency'] = 'USD'
    if '_source_currency' in record:
        currency = record['_source_currency']
        row['_huadeng_source_currency'] = currency
        row['price_basis'] = 'incomplete'  # Never substitute a historical price for this PO.
        for field in ('unit_price_usd','amount_usd','unit_price_hkd','amount_hkd'):
            row[field] = ''
        if currency == 'BOTH':
            prices = record['_source_prices']
            row['_huadeng_original_amounts'] = {suffix:prices.get('total_'+suffix) for suffix in ('usd','hkd')}
            for suffix in ('usd','hkd'):
                row['unit_price_'+suffix] = _text(prices.get('unit_price_'+suffix))
                row['amount_'+suffix] = _text(prices.get('total_'+suffix))
            row.setdefault('issues', []).append(dict(severity='warning',code='dual_source_prices',field='currency',
                message='原单同时提供美元及港币价格，分别保留原值；请核对两种原价，不用汇率覆盖。',can_skip=False))
        elif currency in {'USD', 'HKD'}:
            suffix = currency.lower()
            row['_huadeng_original_amounts'] = {suffix:record.get('_source_amount')}
            row['unit_price_'+suffix] = _text(record.get('_source_unit_price'))
            row['amount_'+suffix] = _text(record.get('_source_amount'))
            row['lineage']['unit_price_'+suffix] = f'原单{currency}单价；保留原始计价精度'
            if not row['unit_price_'+suffix]:
                row.setdefault('issues', []).append(dict(severity='warning',code='source_unit_price_missing',field='unit_price_'+suffix,
                    message='未识别到原单每件单价或计价基数；单价留空，已识别的原单金额保留，可后补。',can_skip=False))
        else:
            row.setdefault('issues', []).append(dict(severity='warning',code='source_currency_unsupported',field='currency',
                message=f'原单币种为{currency}，原单单价{record.get("_source_unit_price")}、金额{record.get("_source_amount")}；未当作美元或港币写入，请人工换算。',can_skip=False))
    if customer_code == 'goliath':
        for field in ('unit_price_usd','amount_usd','barcode','po_order_date','remarks'):
            row[field] = _text(record.get(field))
            row['lineage'][field] = f"{record.get('source_file')} · {record.get('source_sheet')} · {field}"
        row['unit_price_hkd'] = ''  # Converted after reading this workbook's P1.
        if not row['unit_price_usd']:
            row['price_basis'] = 'incomplete'  # A blank source price is not a historical-price lookup.
        row['lineage']['unit_price_hkd'] = '美元原价 × 当前接单表P1汇率'
        row['customer_q'] = _text(record.get('customer_inspection_date'))
        recalculate_dates(row, {'requested_ship_date'})
    return row


def recalculate_dates(row, fields):
    """Keep customer-specific derived dates consistent with explicit corrections."""
    from app.services.huadeng_order_legacy import casdon_schedule
    customer = row.get('_regional_customer')
    if customer not in {'casdon', 'goliath'}:
        return
    fields = set(fields)
    if not fields & {'requested_ship_date', 'line_q', 'customer_q', 'product_no'}:
        return
    ship = casdon_schedule.parse_date(row.get('requested_ship_date'))
    lineage = row.setdefault('lineage', {})
    if customer == 'casdon':
        if 'requested_ship_date' in fields and not fields & {'line_q', 'customer_q'}:
            inspection = casdon_schedule._previous_weekday(ship - timedelta(days=7)) if ship else None
            row['line_q'] = row['customer_q'] = inspection.date().isoformat() if inspection else ''
            lineage['line_q'] = 'Casdon · 按补录走货期提前7天，周末前移至周五'
        else:
            field = 'line_q' if 'line_q' in fields else 'customer_q'
            inspection = casdon_schedule.parse_date(row.get(field) if field in fields else row.get('customer_q') or row.get('line_q'))
            if fields & {'line_q', 'customer_q'}:
                row['line_q'] = row['customer_q'] = inspection.date().isoformat() if inspection else ''
        if 'date_code' not in fields:
            row['date_code'] = casdon_schedule._date_code(row.get('product_no'), inspection)
            lineage['date_code'] = 'Casdon · 货号前3位 + ROY + 验货期前两周的年周码'
    elif 'requested_ship_date' in fields and 'date_code' not in fields:
        code_date = casdon_schedule._previous_weekday(ship - timedelta(days=10)) if ship else None
        row['date_code'] = f'RR{code_date.timetuple().tm_yday:03d}{code_date.year % 10}' if code_date else ''
        lineage['date_code'] = 'Goliath Ai 方案 · 走货期前10天，周末前移至周五；节假日待复核'
        if code_date and not any(i.get('code') == 'holiday_calendar_review' for i in row.get('issues', [])):
            row.setdefault('issues', []).append({'severity':'warning','code':'holiday_calendar_review','field':'date_code','message':'日期码已按走货期前10天并避开周末计算，节假日待复核。','can_skip':False})


def map_huakang_d(row, order, line, customer_code):
    from app.services.customer_order_unified import _text, _number
    row['_regional_customer'] = customer_code
    row['reference_no'] = _text(order.get('po_number')) or _text(order.get('contract_no'))
    row['standard'] = _text(line.get('national_standard') or order.get('national_standard'))
    row['packaging'] = _text(line.get('packaging') or order.get('packaging'))
    if _number(row.get('units_per_carton')) in (None, 0):
        row['units_per_carton'] = ''
        row['carton_count'] = ''
    row.setdefault('lineage', {})['reference_no'] = '华康D PO · Purchase Order Number'
    return row


def reconcile_product(row, history, factory_id, customer_code):
    from app.services.customer_order_unified import _key, _text
    if is_jakks(factory_id, customer_code) and row.get('_missing_confirmation') and _key(row.get('contract_no')) and _key(row.get('product_no')):
        references = {h.reference_no for h in history if _key(h.contract_no) == _key(row.get('contract_no')) and _key(h.product_no) == _key(row.get('product_no')) and h.reference_no}
        if len(references) == 1:
            row['reference_no'] = references.pop()
            row.setdefault('lineage', {})['reference_no'] = 'ITEM表 · 同合同同货号唯一历史确认号'
    if (factory_id, customer_code) != ('huadeng', 'casdon'):
        return
    if row.get('_casdon_original_sku'):
        return
    product = _text(row.get('product_no'))
    # Customer-specific article suffixes are only reusable with matching version.
    def parts(value):
        match = re.fullmatch(r'([^(.（]+)(?:\.[^(（]+)?[（(]([^）)]+)[）)]', value)
        return (_key(match[1]), _key(match[2])) if match else None
    wanted = parts(product)
    if not wanted:
        return
    candidates = [h for h in history if parts(h.product_no) == wanted]
    same_po = [h for h in candidates if _key(h.reference_no) == _key(row.get('reference_no'))]
    same_customer = [h for h in candidates if _key(h.customer_name) == _key(row.get('customer_name'))]
    products = {h.product_no for h in same_po or same_customer}
    if len(products) == 1:
        row['product_no'] = products.pop()


def enrich(row, history, factory_id, customer_code):
    from app.services.customer_order_unified import _key, _text
    if (factory_id, customer_code) == ('huadeng', 'casdon'):
        for field in ('country', 'brand'):
            if _text(row.get(field)):
                continue
            values = {h.extras[field] for h in history if _key(h.product_no) == _key(row.get('product_no')) and h.extras.get(field)}
            if len(values) == 1:
                row[field] = values.pop()
                row.setdefault('lineage', {})[field] = f"ITEM表 · 货号 {row.get('product_no')} 唯一历史值"
    row['target_template'] = TARGET_TEMPLATE


def write_extras(sheet, row_number, row, factory_id, customer_code):
    for field, column in extra_columns(sheet, factory_id, customer_code).items():
        value = row.get(field)
        sheet.cell(row_number, column).value = value if value not in (None, '') else None


def write_summary_prices(sheet, row_number, row):
    """Write recognized prices only to newly allocated summary rows."""
    from app.services.customer_order_unified import _number, _excel_value
    for price_column, amount_column, currency in ((14, 15, 'hkd'), (16, 17, 'usd')):
        price = _number(row.get('unit_price_' + currency))
        amount = _number(row.get('amount_' + currency))
        sheet.cell(row_number, price_column).value = _excel_value(price)
        if amount is not None:
            sheet.cell(row_number, amount_column).value = _excel_value(amount)
        elif price is not None:
            from openpyxl.utils import get_column_letter
            col = get_column_letter(price_column)
            sheet.cell(row_number, amount_column).value = f'=IF(OR(J{row_number}="",{col}{row_number}=""),"",J{row_number}*{col}{row_number})'
        else:
            sheet.cell(row_number, amount_column).value = None
        sheet.cell(row_number, price_column).number_format = '0.00####'
        sheet.cell(row_number, amount_column).number_format = '#,##0.00'
