"""Huakang ZURU ownership and placement. No writes to the reference workbooks."""
import re
from datetime import date

from .zuru_original import key

TEMPLATES = {
    'huaxing': 'HUAXING_ZURU_PO_V2',
    'huadeng': 'HUADENG_ZURU_PO_V2',
    'huakang-a': 'HUAKANG_A_ZURU_PO_V2',
    'huakang-c': 'HUAKANG_C_ZURU_PO_V2',
    'huakang-d': 'HUAKANG_D_ZURU_PO_V2',
}

# Workshop assignments are families, never substitutes for a full SKU-SPEC.
A = set('''17501 17502 17504 17508 17505 17507 9269 9531 9554 92120 92134 92130 MB190
           17503 7115 7169 71159 7170 7197 7185 77625 92121 92145 9549 9560 77903 77902
           9586 9587 92157 92158 92159 92167 9594 92150'''.split())
FUGGLER = set('15784 15790 15782 15786 15778 157165 157167 157115 157123 157122'.split())
PLAN = set('''10049 100551 10025 10097 100369 100374 100544 100373 100382 100372 10010
              10006 10092 10017 100496 100565 100567 MFD131 100501 100502 10045 10028
              100413 100560 MBQ10 MBQ20 MBQ21 MBQ22'''.split())
D = FUGGLER | PLAN
# Existing WPS rows in 77902 explicitly include 77923-S001.
A_RELATED = {'77923'}

PLAN_HEADERS = {
    'source_order_date': '接单日期', 'po_no': '客PO号', 'contract_no': 'PO/NO',
    'customer_name': '客名', 'product_no': '大货号', 'product_name_zh': '货名',
    'quantity': '订单数量', 'carton_count': '总箱数', 'requested_ship_date': '截数期',
    'country': '国家', 'units_per_carton': '装箱数', 'reference_no': '明细/行号',
    'merchandiser': '跟单员',
}


def family(value):
    match = re.match(r'^([A-Z]*[0-9]+)', key(value))
    return match[1] if match else ''


def other_workshop(factory, product, sheet=''):
    code = family(product)
    if sheet and code not in A | A_RELATED and code not in D:
        titles = title_codes(sheet)
        if factory == 'huakang-a' and titles & D and not titles & A:
            return 'D'
        if factory == 'huakang-d' and titles & A and not titles & D:
            return 'A'
    if factory == 'huakang-a' and code in D:
        return 'D'
    if factory == 'huakang-d' and code in A | A_RELATED:
        return 'A'
    return ''


def major(value):
    """H can carry pack notes after the major SKU, e.g. 10006BQ5(12个装)."""
    return re.split(r'[（(]|-(?:20\d{2}-)?S\d+(?:-|$)', key(value), maxsplit=1)[0]


def legacy_reference(contract, reference, source_sku):
    """Prior migrations kept 450…-1 as reference even when SKU held 450…-10."""
    if key(reference) == key(contract) and contract_line(contract, source_sku) != contract:
        return key(source_sku)
    return ''


def contract_line(contract, reference):
    """Verify an annotated contract against its independent PO-Line cell."""
    match = re.fullmatch(r'(\d{8,14})(?:[（(].+[）)]|-\d{1,3})', key(contract))
    if match and re.fullmatch(match[1] + r'-\d+', key(reference)):
        return match[1]
    return contract


def short_plan_sku(value):
    return family(value) in PLAN and not re.search(r'-S\d+', key(value))


def plan_identity(reference, contract, product):
    """Only join plan H and full SKU across formats via a verified BI PO-Line."""
    if (family(product) in PLAN and re.fullmatch(r'(?:\d{8,14}|ZMPO\d{6,10})', key(contract))
            and re.fullmatch(key(contract) + r'-\d+', key(reference))):
        return key(reference), major(product)
    return None


def title_codes(sheet):
    return set(re.findall(r'(?<![A-Z0-9])[A-Z]*\d{3,}(?!\d)', sheet.upper()))


def select_targets(layouts, product, factory):
    code = family(product)
    matches = [l for l in layouts if code in l['families']]
    if factory not in ('huakang-a', 'huakang-d'):
        return matches
    if factory == 'huakang-d' and code in PLAN:
        return [l for l in layouts if l['plan']]
    if code not in (D if factory == 'huakang-d' else A | A_RELATED):
        return []
    matches = [l for l in matches if not l['plan']]
    exact = [l for l in matches if key(product) in l['products']]
    if exact:
        return exact
    if code in A_RELATED:
        return []
    regular = [l for l in matches if '展示架' not in l['sheet']]
    named = [l for l in regular if code in title_codes(l['sheet'])]
    return named or regular


def crd(row):
    try:
        return date.fromisoformat(str(row.get('requested_ship_date', ''))).isoformat()
    except ValueError:
        return ''


def positive_quantity(value):
    return bool(re.fullmatch(r'0*[1-9]\d*(?:\.0+)?', key(value).replace(',', '')))


def manual_anchor(row):
    """D's manual contracts (e.g. ZMPO) also occupy a dated order row."""
    return family(row['product_no']) in D and bool(crd(row)) and positive_quantity(row['quantity'])


def position(layout, row):
    """Return the insertion boundary in *original* row coordinates and its anchor."""
    when = crd(row)
    if not when:
        return None, '合同 CRD 缺失，请核对后插入', ''
    records = layout['records']
    if layout['plan']:
        # The production plan restarts its date sequence for each major SKU.
        records = [r for r in records if major(r['product_no']) == row['_zuru_major']]
    if not records:
        return None, '原表没有可定位的同组订单，请确认起始位置', ''
    if any(not crd(r) for r in records):
        return None, '原表组内有日期缺失或无效，请核对后插入', ''
    before = [r for r in records if crd(r) <= when]
    after = [r for r in records if crd(r) > when]
    same = [r for r in before if crd(r) == when]
    if same:
        anchor = same[-1]
    elif before:
        anchor = before[-1]
    else:
        anchor = after[0]
    line = anchor['source_row']
    info = f"第{line}行 · {anchor.get('reference_no') or anchor['contract_no']} · {crd(anchor)}"
    if before and after and before[-1]['source_row'] > after[0]['source_row'] and not same:
        return None, '原表日期交错，请核对相邻订单后插入', info
    if before:
        hint = f'在原第{line}行后插入'
        if same:
            hint += '（同日末单后）'
        return line + 1, hint, info
    return line, f'在原第{line}行前插入', info
