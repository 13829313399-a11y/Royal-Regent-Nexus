"""Huakang ZURU Sample PO workbooks. A sample is never a priced production PO."""
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256

from openpyxl.utils import column_index_from_string

from .zuru_original import iso_date, key, numeric, text


def sample_number(value):
    return bool(re.fullmatch(r'ZMPO\d{6,10}', key(value)))


def schedule_number(value):
    """Recognize legacy hand-typed ZMP0 and local split suffixes only in reference books."""
    match = re.fullmatch(r'ZMP[O0](\d{6,10})(?:-\d{1,3})?', key(value))
    return 'ZMPO' + match[1] if match else ''


def explicit_reference(contract, reference):
    """A split suffix on a handwritten contract is not an independent line number."""
    po = schedule_number(contract)
    ref = key(reference)
    return ref if po and re.fullmatch(po + r'-\d+', ref) and key(contract) != ref else ''


def _field(rows, label, *, left=False):
    values = []
    for n, cells, formulas in rows:
        ordered = sorted(cells, key=column_index_from_string)
        for i, c in enumerate(ordered):
            if (left and c != 'A') or key(cells[c]).rstrip(':：') != label:
                continue
            if i + 1 < len(ordered):
                adjacent = ordered[i+1]
                if adjacent in formulas:
                    raise ValueError(f'样板单第{n}行 {label} 含公式，请核对原值')
                value = text(cells[adjacent])
                if not value.endswith((':', '：', '#')):
                    values.append(value)
    if len(set(values)) > 1:
        raise ValueError(f'样板单 {label} 有多个值，请核对原件')
    return next(iter(values), '')


def _quantity(raw):
    # Only an explicitly stated PCS total can convert a set or display unit.
    value = key(raw).replace('（', '(').replace('）', ')')
    count = r'(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)'
    m = re.fullmatch(fr'({count})(?:\.0+)?(?:PCS?|个|件)?', value)
    if not m:
        m = re.fullmatch(fr'{count}(?:个满PDQ|套散件)\(+(?:即|共|合计)({count})PCS?\)+', value)
    if m:
        return numeric(m[1], '样板数量', positive=True, integer=True), 'PCS'
    for suffix in ('个空PDQ', '套散件'):
        m = re.fullmatch(fr'({count}){suffix}', value)
        if m:
            return numeric(m[1], '样板数量', positive=True, integer=True), suffix
    raise ValueError('数量或单位不明确')


def parse_sample(sheet, rows, epoch, content):
    """Read the two Y&F variants and the older Num / QTY PCS layout."""
    headers = []
    for n, cells, _ in rows:
        labels = {k: key(v) for k, v in cells.items()}
        if (labels.get('B'), labels.get('C')) in {('ZURUNUM', 'REF.NUM'), ('NUM', 'DESCRIPTION')}:
            headers.append((n, labels))
    if len(headers) != 1:
        raise ValueError('样板单缺少唯一货号及说明表头')
    start, labels = headers[0]
    modern = labels['B'] == 'ZURUNUM'
    qty_column = 'G' if modern else 'F'
    if labels.get(qty_column) != ('QTY/SET' if modern else 'QTY'):
        raise ValueError('样板单数量表头无法核对')
    meta = [r for r in rows if r[0] < start]
    titles = {key(v) for n, cells, _ in meta if n < 5 for v in cells.values()}
    if not {'ZURUINC', 'PURCHASEORDER'} <= titles:
        raise ValueError('样板单缺少 ZURU INC 或 PURCHASE ORDER 标识')
    po = key(_field(meta, 'ZURUTOYSORDER#', left=True))
    if not sample_number(po):
        raise ValueError('样板单缺少有效的 ZMPO 订单号')
    issued = iso_date(_field(meta, 'DATE', left=True), epoch)
    ship = _field(meta, 'SHIPMENTDATE')
    delivery = iso_date(ship, epoch) if ship else ''
    price_cols = [c for c, v in labels.items() if v == 'UNITPRICE']
    total_cols = [c for c, v in labels.items() if v == 'TOTAL']
    if len(price_cols) != 1 or len(total_cols) != 1:
        raise ValueError('样板单单价或金额表头无法核对')
    price_col, total_col = price_cols[0], total_cols[0]
    units = next((cells for n, cells, _ in rows if n == start + 1), {})
    if not modern and key(units.get('F')) != 'PCS':
        raise ValueError('样板单缺少 PCS 数量单位')
    lines = []
    footer = False
    for n, cells, formulas in rows:
        if n <= start + 1:
            continue
        if key(cells.get('A')).startswith(('备注', 'CUSTOMERITEM#', 'ZURUITEM#')) or any(
                key(v).rstrip(':：') == 'TOTAL' for v in cells.values()):
            footer = True
        spec = key(cells.get('B'))
        if footer:
            if re.fullmatch(r'[A-Z]*\d+[A-Z0-9-]*-S\d+[\w.-]*', spec):
                raise ValueError(f'样板单第{n}行位于页脚后，请核对明细')
            continue
        if formulas or any(key(v) in {'#REF!', '#N/A', '#VALUE!', '#DIV/0!'} for v in cells.values()):
            raise ValueError(f'样板单第{n}行明细含公式或错误值，请核对原件')
        if not re.fullmatch(r'[A-Z]*\d+[A-Z0-9-]*-S\d+(?:-[A-Z0-9.]+)*', spec):
            raise ValueError(f'样板单第{n}行完整货号不明确')
        # Some templates have the QTY/Set title in G but the values in F.
        # G then contains the packing instructions. Never extract a count from a remark.
        column = 'F' if text(cells.get('F')) else qty_column
        raw = text(cells.get(column))
        try:
            qty, unit = _quantity(raw)
        except ValueError as exc:
            raise ValueError(f'样板单第{n}行 {raw} 数量或单位待核对') from exc
        if modern and column == 'F' and text(cells.get('G')):
            try:
                _quantity(cells['G'])
            except ValueError:
                pass
            else:
                raise ValueError(f'样板单第{n}行有两个可能的数量')
        remark = ' '.join(text(cells.get(c)) for c in ('G', 'H', 'I')
                          if c not in (column, price_col, total_col) and text(cells.get(c)))
        name = ' '.join(text(cells.get(c)) for c in ('C','D','E') if text(cells.get(c)))
        for c in (price_col, total_col):
            if text(cells.get(c)) and key(units.get(c)) not in {'USD', 'US$'}:
                raise ValueError(f'样板单第{n}行价格币种不明确')
        price = numeric(cells.get(price_col), '样板美元单价', optional=True)
        amount = numeric(cells.get(total_col), '样板美元金额', optional=True)
        price_hold = ''
        if price is not None or amount is not None:
            if unit != 'PCS' or re.search(r'PDQ|套', key(raw)):
                price_hold = '样板报价单位与件数口径待核对'
            elif price is not None and amount is not None:
                expected = (Decimal(str(price)) * qty).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                if expected != Decimal(str(amount)):
                    price_hold = f'样板数量乘单价为 {expected} 美元，与原金额 {amount} 不一致'
        # The workshop's ZMPO references use 10, 20, 30 in original order,
        # assigned before splitting factories. Retain the real cell separately.
        lines.append(dict(line=str(10 * (len(lines)+1)), spec=spec, sku=spec.split('-')[0],
                          qty=qty, raw_qty=raw, unit=unit, qty_cell=f'{column}{n}', outer=None,
                          boxes=None, name=name, delivery=delivery, price=price, amount=amount,
                          customer_po=_field(meta, 'CUSTOMERPO#', left=True), barcode='',
                          warnings=[], source_rows=[n], special_pack=True, remark=remark, price_hold=price_hold))
    if not lines:
        raise ValueError('样板单无可识别的货号明细')
    return dict(sample=True, po=po, po_date=issued, currency='USD',
                customer=_field(meta, 'CUSTOMERNAME', left=True), country='', lines=lines,
                sheet=sheet, merchandiser=_field(meta, 'FROM', left=True),
                source_digest=sha256(content).hexdigest(), revision_history=None)


def describe(row, line, source):
    raw, unit = line['raw_qty'], line['unit']
    note = f"样板单 · 原数量 {raw} · {line['remark']}".rstrip(' ·')
    row.update(order_type='样板单', document_kind='sample', source_notes=note,
               sample_quantity=raw, sample_unit=unit, sample_requirements=line['remark'])
    if line['price_hold']:
        row['_zuru_hold'] = line['price_hold']
    if unit != 'PCS':
        row['quantity'] = ''
        row['_zuru_hold'] = f'{raw} 未标明成品 PCS，按原单位列入样板明细，不计成品数量'
    row['lineage'].update(order_type='ZURU Sample PO · ZMPO 样板单',
                          reference_no=f'{source} · 样板单号 + 原单明细顺序（10、20…）',
                          quantity=f"{source} · {line['qty_cell']} 原文 {raw}",
                          requested_ship_date=f'{source} · Shipment Date')
    row['issues'].append(dict(code='zuru_sample_info', severity='warning', field='row',
                              message=note, can_skip=False, skip_key='', skip_label=''))


def history_matches(rows, history):
    """Allocate each old row at most once even for identical quantities."""
    from .zuru_workshops import plan_identity, short_plan_sku
    groups, old, plan = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in rows:
        if row.get('document_kind') == 'sample':
            row.pop('_zuru_match_hold', None)
            groups[key(row['contract_no']), key(row['product_no'])].append(row)
    if not groups:
        return {}
    for h in history:
        pair = schedule_number(h['contract_no']), key(h['product_no'])
        if pair in groups:
            old[pair].append(h)
        elif pair[0] and h.get('plan') and short_plan_sku(h['product_no']):
            link = plan_identity(h.get('reference_no'), h['contract_no'], h['product_no'])
            if link:
                plan[link].append(h)
    matches = {}
    for (po, sku), group in groups.items():
        pool = old[po, sku]
        loose = []
        for row in group:
            direct = [h for h in pool if explicit_reference(h['contract_no'], h.get('reference_no')) == key(row['reference_no'])]
            direct.extend(plan.get(plan_identity(row['reference_no'], po, sku), ()))
            if direct:
                matches[row['id']] = direct
            else:
                loose.append(row)
        # Do not allocate a line with an explicit ZMPO reference to another row.
        free = [h for h in pool if not explicit_reference(h['contract_no'], h.get('reference_no'))]
        if not free:
            continue
        for row in loose:
            qty = row['quantity'] or str(row['_zuru_source_quantity'])
            exact = [h for h in free if key(h.get('quantity')) == qty]
            if exact:
                matches[row['id']] = [exact[0]]
                free.remove(exact[0])
        pending = [r for r in loose if r['id'] not in matches]
        if len(pending) == len(free) == 1 and key(free[0]['contract_no']) == po:
            matches[pending[0]['id']] = free
        else:
            for row in pending:
                row['_zuru_match_hold'] = '同样板单、同货号的旧排期行无法逐一对应，请核对后处理'
    return matches


def write_sheet(wb, rows, write_value, head, border):
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    samples = [r for r in rows if r.get('document_kind') == 'sample']
    if not samples:
        return
    sheet = wb.create_sheet('样板单明细')
    sheet.freeze_panes = 'D2'
    headers = ['样板单号', '参考号', '完整货号', '原数量', '数量 PCS', '走货期', '样板要求', '处理结果', '原排期位置', '原单文件', '原单位置']
    for i, (label, width) in enumerate(zip(headers, [16, 19, 24, 24, 14, 16, 52, 42, 36, 46, 36]), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
        cell = sheet.cell(1, i, label)
        cell.fill = head
        cell.font = Font(bold=True, color='FFFFFF')
    for i, r in enumerate(samples, 2):
        status = (r.get('_zuru_hold') or r.get('_zuru_match_hold') or
                  ('已取消' if r['_zuru_cancelled'] else '已完成' if r['_zuru_completed'] else
                   '已有订单参考' if r['_zuru_existing'] else '可复制新单' if r['_zuru_targets'] else '汇总待定位'))
        values = [r['contract_no'], r['reference_no'], r['product_no'], r['sample_quantity'],
                  r['quantity'] if r['sample_unit'] == 'PCS' else '', r['requested_ship_date'],
                  r['sample_requirements'], status, r.get('_zuru_sample_sources', ''),
                  r['source_po_file_name'], r['lineage']['quantity'].split(' · ', 1)[-1]]
        for c, value in enumerate(values, 1):
            cell = sheet.cell(i, c)
            write_value(cell, value, {5: 'quantity', 6: 'requested_ship_date'}.get(c, 'text'))
            cell.alignment = Alignment(wrap_text=True, vertical='center')
            cell.border = border
        sheet.row_dimensions[i].height = 75
    sheet.auto_filter.ref = sheet.dimensions
