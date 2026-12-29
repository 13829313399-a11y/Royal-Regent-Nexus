"""Huaxing September unified schedules; legacy PO engines remain input-only."""
from __future__ import annotations

from collections import Counter
import re

from .order_workbook_font import BUZZBEE_NEW_ROW_COLOR

CUSTOMERS = {'seasons', 'zuru', 'buzzbee', 'dickie', 'caixing', 'edu', '360', 'yinhui', 'disney', 'maxx', 'shushupapa', 'barter'}
TARGET_TEMPLATE = 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2'
BUZZBEE_SHEETS = ('ITEM表-子弹枪', 'ITEM表-水枪', 'ITEM表-套装', 'ITEM表-公仔')
DICKIE_EXTRA = '恐龙蛋口水车Iteam表'
ADVISORY_CUSTOMERS = {'dickie', 'seasons', 'maxx', 'shushupapa', 'barter'}
DUPLICATE_CODES = {'duplicate_reference', 'existing_order_line', 'duplicate_batch_order_line', 'duplicate_existing_order'}
DUPLICATE_MARKS = DUPLICATE_CODES | {'duplicate_order_warning'}


def apply_advisory_policy(rows):
    """Business-approved Huaxing warnings; identity and quantity conflicts stay hard."""
    from app.services.customer_order_unified import _refresh_status, _text, _number, _issue
    for row in rows:
        if _number(row.get('quantity')) is None or _number(row.get('quantity')) <= 0:
            if not any(i.get('field') == 'quantity' and i.get('severity') == 'blocked' for i in row.get('issues', [])):
                row.setdefault('issues', []).append(_issue('blocked', 'missing_quantity', 'quantity', '缺少有效订单数量，请核对原单'))
        for field, label in (('date_code', '日期码'), ('units_per_carton', '装箱数')):
            if not _text(row.get(field)) and not any(i.get('field') == field for i in row.get('issues', [])):
                issue = _issue('warning', 'missing_' + field, field, f'{label}暂缺，可补录；留空仍可导出')
                issue.update(can_edit=True, can_skip=True, edit_field=field, edit_label=label,
                             edit_input_type='text' if field == 'date_code' else 'number')
                row.setdefault('issues', []).append(issue)
        for issue in row.get('issues', []):
            if issue.get('code') in DUPLICATE_CODES:
                issue.update(code='duplicate_order_warning', severity='warning', can_skip=False,
                             skip_key='', skip_label='')
                issue['message'] = issue['message'].rstrip('；。') + '；导出新行以红色字体标记，请核对重复订单'
            elif issue.get('code') in {'past_ship_date', 'past_inspection_date', 'missing_po_unit_prices'}:
                from app.services.customer_order_manual import MANUAL_EDITABLE_FIELDS
                issue.update(severity='warning', can_skip=True)
                field = issue.get('edit_field') or issue.get('field')
                if field in MANUAL_EDITABLE_FIELDS:
                    meta = MANUAL_EDITABLE_FIELDS[field]
                    issue.update(can_edit=True, edit_field=field, edit_label=meta['label'], edit_input_type=meta['input_type'])
            elif issue.get('severity') == 'blocked':
                issue.update(requires_source_correction=True, can_skip=False, can_edit=False)
        _refresh_status(row)


def _extension_column(sheet, header, *, after=19):
    from copy import copy
    from app.services.customer_order_unified import _normalized_header
    matches = [c.column for c in sheet[3] if _normalized_header(c.value) == header]
    if len(matches) > 1:
        from app.services.customer_order_unified import CustomerOrderUnifiedError
        raise CustomerOrderUnifiedError(f'{sheet.title} 的“{header}”列重复，请先核对表头')
    if matches:
        return matches[0]
    column = max(after, sheet.max_column) + 1
    target, source = sheet.cell(3, column), sheet.cell(3, after)
    target._style = copy(source._style)
    target.value = header
    from openpyxl.utils import get_column_letter
    sheet.column_dimensions[get_column_letter(column)].width = 30 if header == 'PO单价明细' else 22
    return column


def _mark_generated_row(sheet, number, *, duplicate=False, blue=False, blue_color='FF0000FF', last_column=None):
    if not duplicate and not blue:
        return
    from copy import copy
    from openpyxl.styles import Font
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.utils import get_column_letter
    color = 'FFFF0000' if duplicate else blue_color
    last_column = last_column or sheet.max_column
    for column in range(1, last_column + 1):
        cell = sheet.cell(number, column)
        font = copy(cell.font)
        font.color = color
        cell.font = font
    # Only the generated row bypasses legacy duplicate rules (some use wrong
    # columns or #REF!). Historical conditional formatting is left intact.
    for rules in sheet.conditional_formatting._cf_rules.values():
        for rule in rules:
            rule.priority += 1
    rule = FormulaRule(formula=['TRUE'], font=Font(color=color), stopIfTrue=True)
    rule.priority = 1
    sheet.conditional_formatting.add(f'A{number}:{get_column_letter(last_column)}{number}', rule)


def _repair_dickie_duplicate_rules(workbook):
    """Correct only the supplied SO/item duplicate rules, preserving other styles."""
    def legacy_pattern(ref, item):
        return re.compile(
            rf'AND\((?:\${ref}\d+|#REF!)<>"",(?:\${item}\d+|#REF!)<>"",'
            rf'COUNTIFS\(\${ref}\$\d+:\${ref}\$\d+,(?:\${ref}\d+|#REF!),'
            rf'\${item}\$\d+:\${item}\$\d+,(?:\${item}\d+|#REF!)\)>1\)')
    def guarded(ref, item, row, end):
        return (f'AND(LEFT(UPPER(TRIM(${ref}{row})),2)="SC",${item}{row}<>"",'
                f'ISERROR(SEARCH("MO",$B{row})),ISERROR(SEARCH("备料",$B{row})),'
                f'COUNTIFS(${ref}$4:${ref}${end},${ref}{row},'
                f'${item}$4:${item}${end},${item}{row},'
                f'$B$4:$B${end},"<>*MO*",$B$4:$B${end},"<>*备料*")>1)')
    # Recognize our own exact formula shape on re-export, not arbitrary rules.
    for name in ('接单表', '正单评审表', 'ITEM表', DICKIE_EXTRA):
        if name not in workbook.sheetnames:
            continue
        sheet = workbook[name]
        ref_col, item_col = ('D', 'G') if name in ('接单表', '正单评审表') else ('E', 'H')
        patterns = [legacy_pattern('E', 'H')]
        if name in ('接单表', '正单评审表'):
            patterns.append(legacy_pattern('D', 'G'))
        def row_shape(formula):
            return re.sub(r'(\$?[A-Z]{1,3}\$?)\d+', r'\1#', formula)
        shape = row_shape(guarded(ref_col, item_col, 4, 100))
        for key, rules in sheet.conditional_formatting._cf_rules.items():
            start = min(cell_range.min_row for cell_range in key.sqref.ranges)
            end = max(sheet.max_row, start)
            for rule in rules:
                if rule.type != 'expression' or len(rule.formula or []) != 1:
                    continue
                formula = rule.formula[0]
                own_shape = row_shape(formula)
                if any(pattern.fullmatch(formula) for pattern in patterns) or own_shape == shape:
                    rule.formula = [guarded(ref_col, item_col, start, end)]


def enabled(factory_id, customer_code):
    return (factory_id == 'huaxing' and customer_code in CUSTOMERS) or (
        factory_id == 'huakang-d' and customer_code == 'disney'
    )


def target_template(factory_id):
    return 'HEYUAN_BUSINESS_UNIFIED_HUAKANG_D_DISNEY_V1' if factory_id == 'huakang-d' else TARGET_TEMPLATE


def item_sheets(workbook, customer_code):
    if customer_code == 'buzzbee' and any(name in workbook.sheetnames for name in BUZZBEE_SHEETS):
        return list(BUZZBEE_SHEETS)
    return ['ITEM表'] + ([DICKIE_EXTRA] if customer_code == 'dickie' and DICKIE_EXTRA in workbook.sheetnames else [])


def outer_pack(value):
    from app.services.customer_order_unified import _text, _number, _number_text
    text = _text(value)
    if re.fullmatch(r'\d+\s*/\s*\d+', text):
        text = text.rsplit('/', 1)[1]
    number = _number(text)
    return _number_text(number) if number is not None and number > 0 else ''


def extra_columns(sheet):
    from app.services.customer_order_unified import _normalized_header
    result = {}
    for field, header in (('remarks', '备注'), ('contact', '联系人'), ('pdq', 'PDQ'), ('caixing_mix_no', 'MIX编号')):
        columns = [cell.column for cell in sheet[3] if cell.column > (19 if sheet.title in {'接单表','正单评审表'} else 28) and _normalized_header(cell.value) == header]
        if len(columns) == 1:
            result[field] = columns[0]
    return result


def edu_order_key(contract, po):
    from app.services.customer_order_unified import _key, _text
    from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_po
    return _key(contract), _key(normalize_edu_po(po))


def edu_identity(contract, po, product):
    from app.services.customer_order_unified import _key
    order = edu_order_key(contract, po)
    return (*order, _key(product)) if any(order) else ('', '', '')


def edu_history_matches(row, history):
    contract, po = edu_order_key(row.get('contract_no'), row.get('po_no'))
    if not contract and not po:
        return []
    # A complete composite contract must match completely. Legacy single-part
    # contracts may reconcile to a unique composite, never to a sibling suffix.
    return [h for h in history if edu_order_key(h.contract_no, h.po_no)[1] == po and
            (edu_order_key(h.contract_no, h.po_no)[0] == contract or
             contract and '/' not in contract and contract in
             {edu_order_key(part, '')[0] for part in h.contract_no.split('/')})]


def allocate_edu_references(records, next_number):
    assigned = {}
    for record in records:
        order = edu_identity(record.get('contract_no'), record.get('customer_po'), record.get('item_no'))
        if record.get('huaxing_po'):
            continue
        if order not in assigned:
            assigned[order] = f'EDUHX{next_number:05d}'
            next_number += 1
        record['huaxing_po'] = assigned[order]


def _barter_prior_prices(workbook):
    """Keep unambiguous HKD prices for comparison only, never as a price source."""
    from app.services.customer_order_unified import _normalized_header, _text, _number
    if '接单表' not in workbook:
        return {}
    sheet = workbook['接单表']
    if _normalized_header(sheet['N3'].value) not in {'单价HK', '单价HKD'}:
        return {}
    found = {}
    for n in range(4, sheet.max_row + 1):
        contract, so, po, sku, price = (_text(sheet.cell(n, col).value) for col in (3, 4, 5, 7, 14))
        key = (contract, so or contract, po, sku)
        if key in found or _number(price) is None or _number(price) <= 0:
            found[key] = {}
        elif contract and sku and not any(val.startswith('=') for val in key):
            found[key] = dict(barter_price=price, barter_row=str(n))
    return found


def read_history(workbook, customer_code):
    if customer_code == 'yinhui':
        from .customer_order_yinhui_unified import read_history as read_yinhui
        return read_yinhui(workbook)
    from app.services.customer_order_unified import UnifiedHistoryRow, _text
    from app.services.customer_order_regional import history_number
    prior_prices = _barter_prior_prices(workbook) if customer_code == 'barter' else {}
    fields = {1: 'received_date', 2: 'order_type', 3: 'production_no', 4: 'contract_no',
              5: 'reference_no', 6: 'po_no', 7: 'customer_name', 8: 'product_no',
              9: 'product_name_zh', 10: 'product_name_en', 14: 'standard', 20: 'packaging',
              21: 'date_code', 26: 'requested_ship_date'}
    result = []
    for name in item_sheets(workbook, customer_code):
        sheet = workbook[name]
        extras = extra_columns(sheet)
        for r in range(4, sheet.max_row + 1):
            values = {field: _text(sheet.cell(r, col).value) if sheet.cell(r, col).data_type != 'f' else '' for col, field in fields.items()}
            remarks = _text(sheet.cell(r, extras['remarks']).value) if 'remarks' in extras else ''
            reference = values['reference_no'] or values['contract_no'] or values['po_no']
            if _text(sheet.cell(r, 2).value) == '混装组头':
                continue
            if not values['product_no'] or values['product_no'] == '产品编号' or '模拟数据' in remarks:
                continue
            values['reference_no'] = reference
            if customer_code == 'edu':
                from app.services.huaxing_order_legacy.edu_schedule import cell_edu_item
                from app.services.huaxing_order_legacy.edu_grouped_export import is_reservation_row
                values['product_no'] = cell_edu_item(sheet.cell(r, 8))
                if is_reservation_row(sheet, r):
                    # Reservations enrich product fields, but are not customer orders.
                    values.update(reference_no='', contract_no='', po_no='')
            values['quantity'] = history_number(sheet.cell(r, 11), workbook, customer_code)
            if customer_code == 'seasons' and sheet.cell(r, 11).data_type == 'f':
                from .customer_order_seasons_layout import component_quantity
                qty = component_quantity(sheet, r)
                if qty is not None:
                    values['quantity'] = str(qty)
            values['units_per_carton'] = outer_pack(history_number(sheet.cell(r, 12), workbook, customer_code, pack=True))
            extra = {field: _text(sheet.cell(r, col).value) for field, col in extras.items() if sheet.cell(r, col).data_type != 'f'}
            if prior_prices:
                extra.update(prior_prices.get((values['contract_no'], reference, values['po_no'], values['product_no']), {}))
            result.append(UnifiedHistoryRow(row=r, source_sheet=name, **values, extras=extra))
    return result


def map_record(row, record, customer_code):
    from app.services.customer_order_unified import _text
    get = lambda field: _text(record.get(field))
    if customer_code == 'edu':
        from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_po
        row.update(reference_no=get('huaxing_po'), production_no=get('so_no'),
                   contract_no=get('contract_no'), po_no=normalize_edu_po(get('customer_po')),
                   standard=get('standards') or get('country'),
                   source_product_no=get('source_item_no') or get('item_no'),
                   source_order_date=get('order_date'), source_ship_date=get('source_ship_date'))
        row['_edu_source_case_pack'] = get('source_case_pack') or get('case_pack')
        if row['po_no'] != get('customer_po'):
            row.setdefault('lineage', {})['po_no'] = '原单 PO 栏：' + get('customer_po')
        if get('source_ship_date') and get('source_ship_date') != get('ship_date'):
            row.setdefault('lineage', {})['requested_ship_date'] = f"原单货期 {get('source_ship_date')}；周末提前至周五 {get('ship_date')}"
        if record.get('source_pdf'):
            from .customer_order_unified import _issue
            row['_edu_pdf'] = True
            if record.get('source_identity_pending'):
                row.setdefault('issues', []).append(_issue('warning', 'ambiguous_edu_batch', 'contract_no',
                    '本批 PDF 与 Excel 的合同/客户关系未能唯一确定，保留待补明细，不猜合同或扣备料。'))
            row.setdefault('lineage', {})['pdf_detail'] = get('source_text')
            row['lineage']['pdf_currency'] = get('source_currency') or '原单未识别币种'
            row['lineage']['pdf_so'] = get('so_no') or '原单未识别 SO；不以 SO 代填合同'
            if get('source_currency') != 'HKD' or record.get('unit_price') is None:
                row['price_basis'] = 'incomplete'
            for notice in record.get('source_notices', []):
                row.setdefault('issues', []).append(_issue('warning', 'edu_pdf_review', 'row', notice))
    elif customer_code == '360':
        row.update(reference_no=get('production_no'), contract_no='',
                   po_no=get('unified_customer_po') or get('customer_po') or get('po_no'), product_no=get('item_full') or row.get('product_no', ''),
                   packaging=get('packaging'), standard=get('standard'))
    elif customer_code == 'yinhui':
        so, po = get('so_no'), get('contract_no')
        row.update(reference_no=re.sub(r'^SO\s*', '', so, flags=re.I), contract_no='',
                   po_no=re.sub(r'^PO\s*', '', po, flags=re.I), packaging=get('packaging'), standard=get('standard'),
                   unit_price_usd=get('unit_price_usd'))
        from .customer_order_unified import _issue
        for flag in record.get('source_review_flags', []):
            issue = _issue(flag['severity'], flag['code'], flag['field'], flag['text'])
            issue.update(can_edit=True, edit_field='units_per_carton', edit_label='装箱数', edit_input_type='number')
            if flag['code'] == 'case_pack_source_conflict':
                issue['skip_label'] = '已对照原单核对并确认装箱数'
            row.setdefault('issues', []).append(issue)
    elif customer_code == 'disney':
        row.update(reference_no=get('po_number'), contract_no='', standard=get('standard'),
                   unit_price_usd=get('unit_price_usd'), amount_usd=get('amount_usd'))
        row.setdefault('lineage', {})['unit_price_usd'] = '客户 PO 原单美元单价；独立于人工港币出厂价'
        row['_disney_source_sha256'] = get('_disney_source_sha256')
        row['_disney_source_prices'] = {field: row.get(field) for field in
            ('unit_price_usd', 'amount_usd', 'unit_price_hkd', 'amount_hkd')}
        from .customer_order_unified import _number, _number_text
        quantity, price = _number(row.get('quantity')), _number(row.get('unit_price_hkd'))
        if quantity is not None and price is not None:
            row['_disney_source_prices']['amount_hkd'] = _number_text(quantity * price, 2)
    elif customer_code == 'seasons':
        row.update(reference_no=get('oc_no') or get('oqf_no'), production_no=get('oqf_no'),
                   order_type=get('document_type'), _seasons_qf=get('oqf_no'),
                   _seasons_explicit_qf=bool(record.get('_explicit_qf')),
                   _seasons_conflicting_qf=bool(record.get('_conflicting_qf')),
                   _seasons_source_difference=bool(record.get('_advisory_source_difference')),
                   product_name_en=get('english_name'))
        row['_seasons_source_sha256'] = get('_source_sha256')
        row['_seasons_no_battery'] = bool(record.get('_seasons_no_battery'))
        row['_seasons_legacy_fields'] = dict(record.get('_legacy_product_fields') or {})
        row['_seasons_legacy_fields']['product_name_zh'] = row['_seasons_legacy_fields'].get('product_name_en', '')
        row['_seasons_source_fields'] = {key: row.get(key) for key in row['_seasons_legacy_fields']}
        if get('document_type') == 'QF预备单':
            for key in ('reference_no', 'po_no', 'production_no'):
                row['_seasons_legacy_fields'][key] = get('_legacy_oqf_no')
                row['_seasons_source_fields'][key] = row.get(key)
        if record.get('unit_price') is None:
            row.update(unit_price_hkd='', amount_hkd='')
    elif customer_code in {'maxx', 'shushupapa', 'barter'}:
        row.update(reference_no=get('po_number'), packaging=get('color_box'), standard=get('standard'),
                   units_per_carton=outer_pack(get('outer_pack')))
        if customer_code in {'shushupapa', 'barter'}:
            row['po_no'] = get('customer_po')
        if customer_code == 'barter':
            row['_barter_source_date_code'] = get('date_code')
            row['_barter_pack_conflict'] = any('箱规' in s for s in record.get('source_warnings', ()))
    if customer_code in {'360', 'yinhui'} and get('product_name') and not re.search(r'[\u3400-\u9fff]', get('product_name')):
        row['product_name_en'] = get('product_name')
        row['product_name_zh'] = ''
    for field in ('remarks', 'contact', 'pdq'):
        if get(field):
            row[field] = get(field)
    if get('battery'):
        row['remarks'] = '\n'.join(filter(None, [row.get('remarks'), '电池：' + get('battery')]))
    if get('box_mark'):
        row['carton_mark'] = get('box_mark')
    return row


def prepare_row(row, history, customer_code, available_sheets, factory_id='huaxing'):
    from app.services.customer_order_unified import _key, _text, _issue
    row['_huaxing_customer'] = customer_code
    if customer_code == 'seasons' and factory_id == 'huaxing' and not re.search(r'[\u3400-\u9fff]', row.get('product_name_zh', '')):
        row['product_name_zh'] = ''
    if customer_code == 'edu':
        from app.services.huaxing_order_legacy.edu_schedule import full_edu_item
        row['product_no'] = full_edu_item(row.get('product_no'), row.get('source_product_no'))
    if customer_code == 'caixing':
        row['reference_no'], row['contract_no'] = row.get('contract_no', ''), ''
    if customer_code == 'dickie':
        row['production_no'], row['contract_no'] = row.get('contract_no', ''), ''
    product_key = _key
    if row.get('_zuru_customer'):
        from .zuru_original import key as product_key
    matches = [h for h in history if product_key(h.product_no) == product_key(row.get('product_no'))]
    if customer_code in {'barter', 'maxx', 'shushupapa'} and not _text(row.get('date_code')):
        same_order = [h for h in matches if h.reference_no and _key(h.reference_no) == _key(row.get('reference_no'))]
        codes = {h.date_code for h in same_order if h.date_code}
        if len(codes) == 1:
            row['date_code'] = next(iter(codes))
            row.setdefault('lineage', {})['date_code'] = '当前排期同合同/同产品唯一日期码；原单未可靠识别'
            row['issues'] = [i for i in row.get('issues', []) if i.get('code') != 'missing_date_code']
    if customer_code == 'buzzbee' and not matches:
        # Latest BuzzBee item suffixes describe schedule variants, not PO line numbers.
        base = _key(row.get('product_no'))
        candidates = [h for h in history if _key(h.product_no.split('-', 1)[0]) == base]
        same_order = [h for h in candidates if h.reference_no and _key(h.reference_no) == _key(row.get('contract_no'))]
        same_customer = [h for h in candidates if _key(h.customer_name) and _key(h.customer_name) == _key(row.get('customer_name'))]
        evidence = same_order or same_customer
        if not evidence and candidates:
            row.setdefault('issues', []).append(_issue('blocked', 'ambiguous_product_variant', 'product_no',
                '基础货号带排期版本后缀，但没有同订单或同客户依据，请核对完整货号'))
        candidates = evidence or candidates
        products = {h.product_no for h in candidates}
        if len(products) == 1 and evidence:
            original = row['product_no']
            row['product_no'] = next(iter(products))
            row.setdefault('lineage', {})['product_no'] = f'PO {original} → 最新排期唯一订单/客户货号 {row["product_no"]}'
            matches = candidates
        elif candidates:
            matches = candidates
        if len(products) > 1 and evidence:
            row.setdefault('issues', []).append(_issue('blocked', 'ambiguous_product_variant', 'product_no',
                '相同基础货号在排期有多个版本，无法根据订单或客户唯一确定'))
    if customer_code == '360':
        full_item = _text(row.get('product_no'))
        if re.fullmatch(r'\d+\.\d+', full_item):
            base_item = full_item.split('.', 1)[0]
            base_matches = [h for h in history if _key(h.product_no) == _key(base_item)]
            if base_matches:
                row['product_no'] = base_item
                matches = base_matches
        reference = _text(row.get('reference_no'))
        same_release = [h for h in matches if re.fullmatch(re.escape(reference) + r'(?:-\d+)?', h.reference_no)]
        po_values = {h.po_no for h in same_release if _key(row.get('po_no')) and _key(h.po_no).endswith(_key(row['po_no']))}
        if len(po_values) == 1:
            row['po_no'] = next(iter(po_values))
        refs = {h.reference_no for h in same_release}
        if len(refs) == 1:
            row['reference_no'] = next(iter(refs))
        elif len(refs) > 1:
            row.setdefault('issues', []).append(_issue('blocked', 'existing_split_release', 'row',
                '该 Release 在最新排期已拆成多个子单，请核对拆单数量后录入'))
    if customer_code == 'edu':
        from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_item
        base_matches = [h for h in history if _key(normalize_edu_item(h.product_no)) == _key(normalize_edu_item(row.get('product_no')))]
        packs = {outer_pack(h.units_per_carton) for h in base_matches if outer_pack(h.units_per_carton)}
        if not outer_pack(row.get('units_per_carton')) and len(packs) == 1:
            row['units_per_carton'] = next(iter(packs))
            row.setdefault('lineage', {})['units_per_carton'] = '当前排期同基础货号唯一装箱数；完整货号仍独立识别'
        short_orders = edu_history_matches(row, [h for h in base_matches if h not in matches and h.product_no == normalize_edu_item(h.product_no)])
        if short_orders and not edu_history_matches(row, matches):
            row.setdefault('issues', []).append(_issue('warning', 'ambiguous_edu_history', 'product_no', '历史订单只有短货号，无法确认完整款式；本次另存待补资料，不重复扣备料。'))
            row['_edu_identity_pending'] = True
        if not any(edu_order_key(row.get('contract_no'), row.get('po_no'))):
            row.setdefault('issues', []).append(_issue('blocked', 'edu_missing_business_identity', 'contract_no',
                'EDU 缺少客户合同号或客户 PO；自动分配的 EDUHX 编号不能替代客户订单身份'))
        if (row.get('_edu_pdf') and not row.get('contract_no') and row.get('po_no') and
                not any(issue.get('code') == 'ambiguous_edu_batch' for issue in row.get('issues', []))):
            same_po = [h for h in matches if edu_order_key('', h.po_no)[1] == edu_order_key('', row['po_no'])[1]]
            identities = {(h.contract_no, h.reference_no) for h in same_po}
            customer_matches = all(not h.customer_name or not row.get('customer_name') or
                                   _key(h.customer_name) == _key(row['customer_name']) for h in same_po)
            if len(identities) == 1 and customer_matches:
                row['contract_no'] = same_po[0].contract_no
                row.setdefault('lineage', {})['contract_no'] = 'PDF未列合同；沿用当前排期同PO、同货号的唯一订单合同'
            elif same_po:
                row.setdefault('issues', []).append(_issue('warning', 'ambiguous_edu_history', 'contract_no',
                    'PDF未列合同，同PO与货号存在不同历史订单/客户；本次保留待补明细，不猜合同或扣备料。'))
        same_order = edu_history_matches(row, matches)
        refs = {h.reference_no for h in same_order}
        contracts = {h.contract_no for h in same_order}
        if len(refs) == 1 and len(contracts) == 1:
            row['reference_no'] = next(iter(refs))
            row['contract_no'] = next(iter(contracts))
            packs = {outer_pack(h.units_per_carton) for h in same_order if outer_pack(h.units_per_carton)}
            if not outer_pack(row.get('units_per_carton')) and len(packs) == 1:
                row['units_per_carton'] = next(iter(packs))
                row.setdefault('lineage', {})['units_per_carton'] = '当前排期同客户合同/PO与货号的唯一装箱数'
        elif same_order:
            row.setdefault('issues', []).append(_issue('blocked', 'ambiguous_edu_history', 'contract_no',
                '客户合同/PO 与产品对应多个历史编号，必须核对完整订单身份'))
    lanes = {h.source_sheet for h in matches}
    if len(available_sheets) == 1:
        lane = available_sheets[0]
    elif len(lanes) == 1:
        lane = next(iter(lanes))
    else:
        lane = ''
        row.setdefault('issues', []).append(_issue('blocked', 'unmapped_item_sheet', 'item_sheet_name',
            '货号无法唯一匹配最新排期的 ITEM 分类页，请核对分类后再录入'))
        if customer_code == 'buzzbee' and factory_id == 'huaxing' and set(available_sheets) == set(BUZZBEE_SHEETS):
            row['issues'][-1].update(can_edit=True, edit_field='buzzbee_item_lane',
                edit_label='ITEM 分类（子弹枪、水枪、套装、公仔）', edit_input_type='text')
    row['item_sheet_name'] = lane
    row['units_per_carton'] = outer_pack(row.get('units_per_carton'))
    factory_name = '华康D' if factory_id == 'huakang-d' else '华兴'
    row.setdefault('lineage', {})['mapping_rule'] = f'{factory_name}最新统一排期：按实际 ITEM 分类页及公共字段写入，摘要关联对应明细行。'
    for field in (() if row.get('_zuru_customer') else ('contact', 'pdq')):
        values = {h.extras[field] for h in matches if h.source_sheet == lane and h.extras.get(field)}
        if not _text(row.get(field)) and len(values) == 1:
            row[field] = next(iter(values))


def write_extras(sheet, row_number, row):
    for field, column in extra_columns(sheet).items():
        sheet.cell(row_number, column).value = row.get(field) or None


def mark_barter_old_sku_replay(workbook, rows, history, po_files):
    """Keep a previously generated wrong-SKU row out of a second append."""
    from hashlib import sha256
    from .customer_order_unified import _issue, _number, _text

    recorded = {
        (_text(name), _text(digest))
        for sheet_name in workbook.sheetnames if re.fullmatch(r'生成说明(?:[2-9]|[1-9]\d+)?', sheet_name)
        for label, name, digest_label, digest in workbook[sheet_name].iter_rows(max_col=4, values_only=True)
        if label == '原文件' and digest_label == 'SHA256'
    }
    if not recorded:
        return
    hashes = {}
    for name, content in po_files:
        hashes.setdefault(name, set()).add(sha256(content).hexdigest())
    originals = {name for name, digests in hashes.items() if len(digests) == 1
                 and (name, next(iter(digests))) in recorded}
    for row in rows:
        reference, po = (_text(row.get(key)) for key in ('reference_no', 'po_no'))
        quantity = _number(row.get('quantity'))
        if (row.get('product_no'), row.get('product_name_en')) != ('87292', 'AF QUICK DRAW'):
            continue
        if row.get('source_po_file_name') not in originals or not reference or not po or quantity is None:
            continue
        if any(item.product_no == '88292' and item.reference_no == reference and item.po_no == po
               and _number(item.quantity) == quantity for item in history):
            row.setdefault('issues', []).append(_issue(
                'warning', 'barter_old_sku_replay', 'product_no',
                '排期已用同一原件生成过货号 88292；本次识别原单货号 87292，另列待核对，未重复追加。'))


def validate_edited_identities(preview, original, history, available_sheets, overrides=()):
    from app.services import customer_order_unified as unified
    for row in preview['rows']:
        current = tuple(unified._text(row.get(k)) for k in ('product_no', 'reference_no', 'contract_no', 'po_no'))
        if current == original[row['id']]:
            continue
        explicit = {o['field'] for o in overrides if o['row_id'] == row['id']}
        identity_key = unified._key
        if row.get('_zuru_customer'):
            from .zuru_original import key as identity_key
        if current[0] != original[row['id']][0]:
            for field in ('product_name_zh', 'product_name_en', 'units_per_carton', 'standard', 'packaging', 'unit_price_hkd'):
                lineage = str(row.get('lineage', {}).get(field, ''))
                if field not in explicit and ('历史' in lineage or '当前' in lineage and '排期' in lineage):
                    candidates = history
                    if row.get('_zuru_customer'):
                        candidates = [h for h in candidates if identity_key(h.product_no) == identity_key(row.get('product_no'))]
                        if field in {'units_per_carton', 'standard', 'packaging'}:
                            candidates = [h for h in candidates if unified._key(h.customer_name) == unified._key(row.get('customer_name'))]
                        if field == 'unit_price_hkd':
                            candidates = []
                    row[field] = unified._unique_history_value(candidates, row.get('product_no'), field, row.get('customer_name', ''))
                    row['lineage'][field] = '人工更正货号后重新核对最新排期唯一历史值'
        matches = [h for h in history if identity_key(h.product_no) == identity_key(row.get('product_no'))]
        lanes = {h.source_sheet for h in matches}
        if len(available_sheets) == 1:
            row['item_sheet_name'] = available_sheets[0]
        elif len(lanes) == 1:
            row['item_sheet_name'] = next(iter(lanes))
        else:
            row['item_sheet_name'] = ''
            row.setdefault('issues', []).append(unified._issue('warning', 'edited_category_unknown', 'product_no',
                '修改后的货号分类待补，本次写入 ITEM待补资料，不推测所属分类。'))
        same_order = [h for h in matches if h.reference_no and identity_key(h.reference_no) == identity_key(row.get('reference_no'))]
        batch_matches = [other for other in preview['rows'] if other is not row and
                         identity_key(other.get('product_no')) == identity_key(row.get('product_no')) and
                         identity_key(other.get('reference_no')) == identity_key(row.get('reference_no'))]
        if row.get('_huaxing_customer') == 'edu':
            if not any(edu_order_key(row.get('contract_no'), row.get('po_no'))):
                row.setdefault('issues', []).append(unified._issue('warning', 'edu_missing_business_identity', 'contract_no', '客户合同号或 PO 待补，保留原始明细。'))
            same_order = edu_history_matches(row, matches)
            identity = edu_identity(row.get('contract_no'), row.get('po_no'), row.get('product_no'))
            batch_matches = [other for other in preview['rows'] if other is not row and
                              edu_identity(other.get('contract_no'), other.get('po_no'), other.get('product_no')) == identity]
        if same_order or batch_matches:
            row.setdefault('issues', []).append(unified._issue('warning', 'edited_identity_overlap', 'reference_no',
                '修改后的订单身份存在重复或数量差异，本次明细独立保留，请留意。'))


def _write_maxx_usd_prices(workbook, order_row, review_row, row):
    from .customer_order_unified import _excel_value, _number

    order, review = workbook['接单表'], workbook['正单评审表']
    prices = {letter: _excel_value(_number(row.get(field))) for letter, field in (
        ('P', 'unit_price_usd'), ('Q', 'amount_usd')
    )}
    if all(value is None for value in prices.values()):
        return
    # New rows can inherit a USD formula based on the manual HKD column.
    # Keep USD sourced from the PO and keep HKD blank until its own price is supplied.
    for column, letter, number_format in ((16, 'P', '#,##0.00######'), (17, 'Q', '#,##0.00')):
        value = prices[letter]
        order.cell(order_row, column).value = value
        ref = f"'接单表'!{letter}{order_row}"
        review.cell(review_row, column).value = f'=IF(LEN({ref})=0,"",{ref})' if value is not None else None
        order.cell(order_row, column).number_format = number_format
        review.cell(review_row, column).number_format = number_format
    for sheet, index in ((order, order_row), (review, review_row)):
        sheet.cell(index, 15).value = f'=IF(OR(LEN(N{index})=0,LEN(J{index})=0),"",ROUND(N{index}*J{index},2))'


def _repair_shushupapa_summary_amounts(workbook, item, item_row, order_row, review_row, row):
    """Bind new detail amounts to their prices, never a copied subtotal row."""
    from app.services import customer_order_unified as unified

    order = workbook['接单表']
    review = workbook['正单评审表']
    for column, field in ((14, 'unit_price_hkd'), (16, 'unit_price_usd')):
        order.cell(order_row, column).value = unified._number(row.get(field))
        letter = 'N' if column == 14 else 'P'
        ref = f"'接单表'!{letter}{order_row}"
        review.cell(review_row, column).value = f'=IF(LEN({ref})=0,"",{ref})'

    # A generated ITEM row may inherit literal price/rate formulas from its
    # formatting donor. Use the same verified price as the paired order row.
    item_hkd_columns = {
        '单价HK$': 'N', '单价HKD': 'N', '港币单价': 'N',
        '总金额HK$': 'O', '总金额HKD': 'O', '港币金额': 'O',
    }
    for header in item[3][28:]:
        key = unified._normalized_header(header.value).upper()
        if key in item_hkd_columns:
            ref = f"'接单表'!{item_hkd_columns[key]}{order_row}"
            item.cell(item_row, header.column).value = f'=IF(LEN({ref})=0,"",{ref})'

    for sheet, number in ((order, order_row), (review, review_row)):
        for amount_column, price_column in ((15, 'N'), (17, 'P')):
            sheet.cell(number, amount_column).value = (
                f'=IF(OR(LEN($J{number})=0,LEN(${price_column}{number})=0),'
                f'"",ROUND($J{number}*${price_column}{number},2))'
            )
        for column in range(14, 18):
            sheet.cell(number, column).number_format = '#,##0.00'


def export_advisory_rows(workbook, rows, message):
    """Preserve unclassifiable source rows without guessing a category or stock deduction."""
    if not rows:
        return
    from app.services import customer_order_unified as unified
    from app.services.huakang_a_order_legacy.unified_schedule import output_slots
    name = 'ITEM待补资料'
    if name not in workbook.sheetnames:
        sheet = workbook.create_sheet(name)
        for column, header in enumerate(unified.ITEM_HEADERS, 1):
            sheet.cell(3, column, header)
        sheet.cell(3, 29, '资料提醒')
        sheet.cell(5, 1, '取消单')
    slots = output_slots(workbook, len(rows), sheet_counts={name: len(rows), '接单表': len(rows), '正单评审表': len(rows)})
    for index, row in enumerate(rows):
        row.setdefault('issues', []).append(unified._issue('warning', 'unclassified_source', 'product_no', message))
        row['item_sheet_name'] = name
        number = slots[name][index]
        unified._write_item_row(workbook[name], number, row)
        workbook[name].cell(number, 29, message).data_type = 's'
        buzzbee = row.get('_huaxing_customer') == 'buzzbee'
        duplicate = any(i.get('code') in DUPLICATE_MARKS for i in row['issues'])
        if buzzbee:
            _mark_generated_row(workbook[name], number, duplicate=duplicate, blue=True, blue_color=BUZZBEE_NEW_ROW_COLOR)
        for summary in ('接单表', '正单评审表'):
            summary_sheet = workbook[summary]
            summary_row = slots[summary][index]
            unified._write_summary_row(summary_sheet, summary_row, row, item_row=number, item_sheet=workbook[name])
            if buzzbee:
                _mark_generated_row(summary_sheet, summary_row, duplicate=duplicate,
                                    blue=True, blue_color=BUZZBEE_NEW_ROW_COLOR)


def export_rows(workbook, rows):
    from app.services import customer_order_unified as unified
    if rows and all(row.get('_huaxing_customer') == 'seasons' for row in rows):
        from .customer_order_seasons_layout import export_rows as export_seasons
        return export_seasons(workbook, rows)
    if rows and all(row.get('_huaxing_customer') == 'yinhui' for row in rows):
        from .customer_order_yinhui_unified import export_rows as export_yinhui
        return export_yinhui(workbook, rows)
    if rows and all(row.get('_huaxing_customer') == 'edu' for row in rows):
        from app.services.huaxing_order_legacy.edu_grouped_export import export_rows as export_edu
        unresolved = [row for row in rows if not row.get('_edu_existing_order') and (row.get('_edu_identity_pending') or (row.get('_edu_pdf') and not row.get('contract_no') and
                      any(issue.get('code') in {'ambiguous_edu_history', 'ambiguous_edu_batch'} for issue in row.get('issues', []))))]
        if unresolved:
            resolved = [row for row in rows if row not in unresolved]
            if resolved:
                export_rows(workbook, resolved)
            return export_advisory_rows(workbook, unresolved, 'EDU 完整订单身份尚不明确；保留原始明细，未覆盖历史订单或扣备料。')
        try:
            return export_edu(workbook, rows)
        except unified.CustomerOrderUnifiedError as exc:
            # EDU validates source identities/reservations before touching cells.
            # Uncertain business facts may export, but never debit guessed stock.
            if not any(term in str(exc) for term in ('订单身份', '数量冲突', '内部编号', '一致正式单', '备料', '原收单日期')):
                raise
            return export_advisory_rows(workbook, [row for row in rows if not row.get('_edu_existing_order')],
                                        str(exc) + '；本次保留在 ITEM待补资料，未扣备料。')
    from app.services import customer_order_unified as unified
    from app.services.huakang_a_order_legacy.unified_schedule import output_slots
    unresolved = [row for row in rows if row.get('item_sheet_name') not in item_sheets(workbook, row['_huaxing_customer'])]
    if unresolved:
        resolved = [row for row in rows if row not in unresolved]
        if resolved:
            export_rows(workbook, resolved)
        export_advisory_rows(workbook, unresolved, '产品分类待补，保留原始明细；接单表及正单评审表关联本页。')
        return
    if any(row.get('_huaxing_customer') == 'caixing' for row in rows):
        from .customer_order_360_manual_column import ensure_manual_columns
        ensure_manual_columns(workbook, factory_id='huaxing', customer_code='caixing', label='MIX编号', aliases={'MIX编号'}, scopes=(('huaxing','caixing'),))
    buzzbee_column = None
    if any(row.get('_huaxing_customer') == 'buzzbee' for row in rows):
        from app.services.customer_order_buzzbee_color_box import prepare_review
        buzzbee_column = prepare_review(workbook)
    dickie = bool(rows) and all(row.get('_huaxing_customer') == 'dickie' for row in rows)
    grouped_handles = None
    if dickie:
        from app.services.customer_order_dickie_layout import allocate_rows
        grouped_handles = allocate_rows(workbook, rows)
        _repair_dickie_duplicate_rules(workbook)
    else:
        counts = Counter(row['item_sheet_name'] for row in rows)
        counts.update({'接单表': len(rows), '正单评审表': len(rows)})
        slots = output_slots(
            workbook, len(rows), sheet_counts=counts,
            top_order_area=any(row.get('_huaxing_customer') in {'shushupapa', 'buzzbee'} for row in rows),
        )
    used = Counter()
    dickie_columns = {}
    if any(row.get('_huaxing_customer') == 'dickie' for row in rows):
        for name in ('接单表', '正单评审表'):
            dickie_columns[name] = {header: _extension_column(workbook[name], header)
                for header in ('生产单号', 'PO单价明细', '单价口径')}
    for index, row in enumerate(rows):
        name = row['item_sheet_name']
        item_row = grouped_handles[index][name].row if grouped_handles is not None else slots[name][used[name]]
        used[name] += 1
        unified._write_item_row(workbook[name], item_row, row)
        write_extras(workbook[name], item_row, row)
        for summary in ('接单表', '正单评审表'):
            summary_row = grouped_handles[index][summary].row if grouped_handles is not None else slots[summary][index]
            unified._write_summary_row(workbook[summary], summary_row, row,
                                       item_row=item_row, item_sheet=workbook[name])
            if row.get('_zuru_customer'):
                from .customer_order_zuru import write_summary
                write_summary(workbook[summary], summary_row, row)
            if row.get('_huaxing_customer') == 'dickie':
                sheet, number = workbook[summary], summary_row
                cols = dickie_columns[summary]
                ref = f"'{name}'!C{item_row}"
                sheet.cell(number, cols['生产单号']).value = f'=IF(LEN({ref})=0,"",{ref})'
                sheet.cell(number, cols['PO单价明细']).value = row.get('price_details_text') or None
                sheet.cell(number, cols['单价口径']).value = '按PO数量加权均价' if row.get('price_basis') == 'weighted' else '原单单价'
                if row.get('price_details'):
                    from copy import copy
                    cell = sheet.cell(number, cols['PO单价明细'])
                    alignment = copy(cell.alignment)
                    alignment.wrapText = True
                    cell.alignment = alignment
                    sheet.cell(number, 14).value = unified._number(row.get('unit_price_hkd'))
                    sheet.cell(number, 14).number_format = '0.00#####'
                    sheet.cell(number, 15).value = unified._number(row.get('amount_hkd'))
                    sheet.cell(number, 15).number_format = '0.00'
                    unified._fit_generated_text(sheet, number)
        if row.get('_huaxing_customer') == 'buzzbee':
            from app.services.customer_order_buzzbee_color_box import write_new_row
            write_new_row(
                workbook, buzzbee_column, slots['正单评审表'][index], workbook[name], item_row,
                order_row=slots['接单表'][index], row=row,
            )
        if row.get('_huaxing_customer') == 'caixing':
            from .customer_order_caixing_unified import write_group_and_prices
            write_group_and_prices(workbook, row, item_row, slots['接单表'][index], slots['正单评审表'][index])
            for title in ('接单表','正单评审表'):
                column = extra_columns(workbook[title]).get('caixing_mix_no')
                if column: workbook[title].cell(slots[title][index],column).value = row.get('caixing_mix_no') or None
        if row.get('_huaxing_customer') in {'barter', 'buzzbee'}:
            from .customer_order_schedule_prices import write_huaxing_summary_prices
            write_huaxing_summary_prices(workbook, slots['接单表'][index], slots['正单评审表'][index], row)
        if row.get('_huaxing_customer') == 'maxx':
            _write_maxx_usd_prices(workbook, slots['接单表'][index], slots['正单评审表'][index], row)
        if row.get('_huaxing_customer') == 'shushupapa':
            _repair_shushupapa_summary_amounts(
                workbook, workbook[name], item_row, slots['接单表'][index], slots['正单评审表'][index], row,
            )
        if row.get('_huaxing_customer') == 'disney':
            # The supplied unified template's P column derives from manual N.
            # Write the customer's USD cost directly without filling factory N.
            order_no, review_no = slots['接单表'][index], slots['正单评审表'][index]
            factory_price = unified._number(row.get('factory_unit_price_hkd'))
            if factory_price is not None:
                workbook['接单表'].cell(order_no, 14).value = factory_price
                ref = f"'接单表'!N{order_no}"
                workbook['正单评审表'].cell(review_no, 14).value = f'=IF(LEN({ref})=0,"",{ref})'
                for title, number in (('接单表', order_no), ('正单评审表', review_no)):
                    workbook[title].cell(number, 15).value = f'=IF(OR(LEN(J{number})=0,LEN(N{number})=0),"",ROUND(J{number}*N{number},2))'
            workbook['接单表'].cell(order_no, 16).value = unified._number(row.get('unit_price_usd'))
            ref = f"'接单表'!P{order_no}"
            workbook['正单评审表'].cell(review_no, 16).value = f'=IF(LEN({ref})=0,"",{ref})'
            for title, number in (('接单表', order_no), ('正单评审表', review_no)):
                workbook[title].cell(number, 16).number_format = '#,##0.00#####'
                workbook[title].cell(number, 17).value = f'=IF(OR(LEN(J{number})=0,LEN(P{number})=0),"",ROUND(J{number}*P{number},2))'
                workbook[title].cell(number, 17).number_format = '#,##0.00'
        duplicate = any(i.get('code') in DUPLICATE_MARKS for i in row.get('issues', []))
        blue = row.get('_huaxing_customer') in {'dickie', 'buzzbee'}
        blue_color = BUZZBEE_NEW_ROW_COLOR if row.get('_huaxing_customer') == 'buzzbee' else 'FF0000FF'
        _mark_generated_row(workbook[name], item_row, duplicate=duplicate, blue=blue, blue_color=blue_color)
        for summary in ('接单表', '正单评审表'):
            summary_row = grouped_handles[index][summary].row if grouped_handles is not None else slots[summary][index]
            _mark_generated_row(workbook[summary], summary_row, duplicate=duplicate, blue=blue, blue_color=blue_color)
            from .customer_order_prices import write_source_amounts
            write_source_amounts(workbook[summary], summary_row, row)
        # Some supplied EDU reserved rows have a broken price lookup anchor.
        # New paired summary rows can reference their exact order counterpart;
        # the order sheet's manually maintained price remains authoritative.
        review_row = grouped_handles[index]['正单评审表'].row if grouped_handles is not None else slots['正单评审表'][index]
        order_row = grouped_handles[index]['接单表'].row if grouped_handles is not None else slots['接单表'][index]
        review_price = workbook['正单评审表'].cell(review_row, 14)
        if isinstance(review_price.value, str) and '#REF!' in review_price.value and '接单表!' in review_price.value:
            ref = f"'接单表'!N{order_row}"
            review_price.value = f'=IF(LEN({ref})=0,"",{ref})'
