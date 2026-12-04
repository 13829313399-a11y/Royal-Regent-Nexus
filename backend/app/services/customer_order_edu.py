"""EDU preview controls shared by direct export and ledger import."""
from __future__ import annotations

import re

from app.services.huaxing_order_legacy.edu_schedule import full_edu_item, parse_date, previous_workday, normalize_date
from app.services.huaxing_order_legacy.edu_grouped_export import eligible_reservations, po_reservations, reservation_balance, _po_sources, is_reservation_row
from app.services.huaxing_order_legacy.edu_schedule import cell_edu_item, normalize_edu_po, _edu_case_pack


def allocate_references(workbook, rows):
    from app.services.customer_order_huaxing_unified import edu_identity
    maximum = 0
    child_maximum = {}
    for name, column in (('ITEM表', 5), ('接单表', 4), ('正单评审表', 4), ('PO订单', 2)):
        if name not in workbook.sheetnames:
            continue
        for (r, c), cell in workbook[name]._cells.items():
            if c != column or cell.data_type == 'f':
                continue
            match = re.fullmatch(r'EDUHX(\d+)(?:-\d+)?', str(cell.value or '').strip(), re.I)
            if match:
                maximum = max(maximum, int(match[1]))
                base, _, child = str(cell.value).strip().upper().partition('-')
                child_maximum[base] = max(child_maximum.get(base, 0), int(child or 0))
    from app.services.customer_order_unified import _number
    occupied = {str(workbook['ITEM表'].cell(r, 5).value or '').upper()
                for r in range(4, workbook['ITEM表'].max_row + 1)
                if not is_reservation_row(workbook['ITEM表'], r) and workbook['ITEM表'].cell(r, 8).value}
    available = []
    if 'PO订单' in workbook.sheetnames:
        sheet = workbook['PO订单']
        for r in range(2, sheet.max_row + 1):
            ref = str(sheet.cell(r, 2).value or '').strip().upper()
            if ref not in occupied and re.fullmatch(r'EDUHX\d+(?:-\d+)?', ref):
                available.append((ref, full_edu_item(cell_edu_item(sheet.cell(r, 3))).upper(),
                                  _number(sheet.cell(r, 5).value), parse_date(normalize_date(sheet.cell(r, 1).value))))
    assigned, claimed = {}, set()
    for row in rows:
        key = edu_identity(row.get('contract_no'), row.get('po_no'), row.get('product_no'))
        if key not in assigned:
            stock = po_reservations(workbook, row)
            if len(stock) == 1 and reservation_balance(stock[0]['quantity']) is not None:
                base = stock[0]['reference_no'].upper()
                if re.fullmatch(r'EDUHX\d+', base):
                    child_maximum[base] = child_maximum.get(base, 0) + 1
                    assigned[key] = f'{base}-{child_maximum[base]}'
                    row['reference_no'] = assigned[key]
                    row.setdefault('lineage', {})['reference_no'] = '沿用同 PO 的原备料编号并续编子号'
                    continue
            source_date = parse_date(normalize_date(row.get('source_order_date')))
            candidates = [ref for ref, product, quantity, stamp in available
                          if ref not in claimed and product == full_edu_item(row.get('product_no'), row.get('source_product_no')).upper()
                          and quantity is not None and quantity == _number(row.get('quantity'))
                          and source_date is not None and stamp == source_date]
            if len(candidates) == 1:
                assigned[key] = candidates[0]
                row.setdefault('lineage', {})['reference_no'] = 'PO订单：完整货号、原来单日期和数量唯一匹配，沿用现有备料编号'
            else:
                maximum += 1
                assigned[key] = f'EDUHX{maximum:05d}'
            claimed.add(assigned[key])
        row['reference_no'] = assigned[key]


def _editable(row, code, field, message):
    from app.services.customer_order_manual import MANUAL_EDITABLE_FIELDS
    meta = MANUAL_EDITABLE_FIELDS[field]
    return dict(severity='warning', code=code, field=field, message=message,
                can_skip=True, skip_key=f"{row['id']}|{code}|{field}", skip_label='',
                can_edit=True, edit_field=field, edit_label=meta['label'],
                edit_input_type=meta['input_type'])


def _link_reservation(workbook, row):
    from app.services.customer_order_unified import _number
    reference = str(row.get('reference_no') or '')
    candidates = eligible_reservations(workbook, row)
    po_matches = po_reservations(workbook, row)
    matches = po_matches or [c for c in candidates if c['reference_no'].upper() == reference.upper()
                                     and c['product_no'].upper() == row['product_no'].upper()]
    sources = _po_sources(workbook, reference, row['product_no'])
    reason = ''
    if len(matches) > 1:
        reason = '当前 PO 和货号匹配到多条绿色备料' if po_matches else '同编号和完整货号存在多条绿色备料'
    elif po_matches and reservation_balance(po_matches[0]['quantity']) is None:
        reason = '原 PO 备料余额无法可靠读取'
    elif not matches and len(sources) > 1:
        reason = 'PO订单存在多条同编号和完整货号的记录'
    elif not matches and sources and _number(workbook['PO订单'].cell(sources[0], 5).value) is None:
        reason = 'PO订单备料数量为公式或无法读取的数值'
    row['edu_reservation_row'] = str(matches[0]['row']) if len(matches) == 1 and not reason else ''
    row.pop('_edu_display_pack', None)
    if row['edu_reservation_row'] and not row.get('_edu_pack_overridden') and not row.get('_edu_source_case_pack'):
        pack = workbook['ITEM表'].cell(matches[0]['row'], 12).value
        number = _edu_case_pack(pack)
        if number:
            from app.services.customer_order_unified import _number_text
            row['units_per_carton'] = _number_text(number)
            quantity = _number(row.get('quantity'))
            row['carton_count'] = _number_text(quantity / _number(number)) if quantity is not None else ''
            if isinstance(pack, str) and '/' in pack:
                row['_edu_display_pack'] = pack
            row.setdefault('lineage', {})['units_per_carton'] = '同 PO 对应备料行的装箱数'
    row['_edu_skip_reservation'] = bool(reason)
    row['issues'] = [i for i in row['issues'] if i.get('code') != 'edu_reservation_link']
    row['issues'].append(dict(severity='warning', code='edu_reservation_link', field='reservation_link',
        message=(f'{reason}；本次可生成订单，但未自动建立或扣减备料，请在排期中核对。' if reason else
                 f"已关联原备料 {matches[0]['reference_no']}（PO {normalize_edu_po(matches[0]['po'])}）；扣减本次数量，不重复新建备料。" if matches else
                 f'已自动关联本次备料 {reference}；未匹配到已有 PO 备料，按当前编号建立对应绿色备料行，再扣本次数量。'),
        can_skip=False, skip_key='', skip_label=''))


def prepare_controls(workbook, rows):
    from app.services.customer_order_huaxing_unified import edu_order_key
    from app.services.customer_order_unified import _refresh_status
    for row in rows:
        # Inconsistent source orders cannot use the optional-data confirmation path.
        for issue in row['issues']:
            if issue.get('code') in {'existing_quantity_conflict', 'edu_reference_collision',
                                     'ambiguous_edu_history', 'edu_missing_business_identity'}:
                issue.update(requires_source_correction=True, can_skip=False, can_edit=False)
        raw = row.get('source_product_no') or row.get('product_no', '')
        row.setdefault('lineage', {})['product_no'] = f'完整货号 {row["product_no"]}；保留完整货号查重，按 PO 和货号关联备料，原单货号 {raw}'
        repeated = [i for i in row['issues'] if i.get('code') in {'duplicate_existing_order', 'duplicate_batch_order_line'}]
        if repeated:
            for issue in repeated:
                issue['message'] += '；确认后沿用原订单，本次不新增、不再次扣备料。如需修改已录订单，请使用订单修订或修订原排期。'
                issue['skip_label'] = '确认沿用原订单，跳过本次重复行'
            row['_edu_existing_order'] = True
            # A repeated order keeps its existing data; optional missing-field
            # reminders must not expose edits that this path does not apply.
            for issue in row['issues']:
                issue.update(can_edit=False, edit_field='', edit_label='')
            _refresh_status(row)
            continue
        row['issues'].append(_editable(row, 'edu_reference', 'reference_no',
            f"生产单号：{row.get('reference_no') or '未填'}。可更正或复用；不同合同、PO或完整货号仍独立保留。"))
        row['_edu_auto_reservation'] = True
        _link_reservation(workbook, row)
        row['issues'].append(_editable(row, 'edu_case_pack', 'units_per_carton',
            f"装箱数：{row.get('units_per_carton') or '未识别，箱数暂空'}。可手工更正；原单 1/16 按 16，箱数=数量÷装箱数。"))
        _refresh_status(row)


def validate_controls(workbook, rows, overrides):
    from app.services.customer_order_unified import CustomerOrderUnifiedError, _number, _number_text
    explicit = {(o['row_id'], o['field']) for o in overrides}
    for row in rows:
        if row.get('_edu_existing_order'):
            if any(row_id == row['id'] for row_id, _ in explicit):
                raise CustomerOrderUnifiedError('EDU 重复单沿用原订单，不能通过重复导入修改字段；请修订已有订单或原排期')
            continue
        row['product_no'] = full_edu_item(row.get('product_no'), row.get('source_product_no'))
        row['_edu_pack_overridden'] = (row['id'], 'units_per_carton') in explicit
        for field in ('requested_ship_date', 'customer_q', 'line_q'):
            value = parse_date(row.get(field))
            if value:
                row[field] = previous_workday(value, days=0).isoformat()
        ship = parse_date(row.get('requested_ship_date'))
        if ship and (row['id'], 'requested_ship_date') in explicit and not any((row['id'], field) in explicit for field in ('customer_q', 'line_q')):
            row['customer_q'] = previous_workday(ship).isoformat()
            row['line_q'] = row['customer_q']
        pack = _number(row.get('units_per_carton'))
        if (row['id'], 'units_per_carton') in explicit and (pack is None or pack <= 0):
            raise CustomerOrderUnifiedError('EDU 装箱数必须大于 0')
        qty = _number(row.get('quantity'))
        row['carton_count'] = _number_text(qty / pack) if qty is not None and pack is not None and pack > 0 else ''
        candidates = eligible_reservations(workbook, row)
        if row.get('_edu_auto_reservation') and (row['id'], 'edu_reservation_row') not in explicit:
            _link_reservation(workbook, row)
        else:
            # Older clients may explicitly choose an original row. Never infer
            # that choice from a shared SKU prefix or the last row in the file.
            selected = str(row.get('edu_reservation_row') or '').strip()
            valid = selected.isdigit() and int(selected) in {c['row'] for c in candidates}
            row['edu_reservation_row'] = selected if valid else ''
            row['_edu_skip_reservation'] = not valid
            row['_edu_auto_reservation'] = False
