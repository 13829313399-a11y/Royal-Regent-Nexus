"""Processor reconciliation from actual vouchers and closing balances by original unit."""

import calendar
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services import fabric_subcontract as sub, warehouse_operations as wh

NUMBERS = ('opening_outside', 'opening_uncounted', 'sent', 'raw_returned', 'delivered', 'received', 'reworked',
           'loss_closed', 'raw_loss', 'rework_loss', 'outside', 'uncounted', 'outstanding')
HEADINGS = ('加工厂编号', '加工厂', '类别', '物料编号', '物料名称', '原单位',
            '期初在厂', '期初待点收', '原料实发', '原料退回', '加工厂送达', '实收回仓', '退厂返工',
            '损耗结案', '原料损耗', '未修回损耗', '期末在厂欠料', '期末待点收', '期末总欠')
ZERO = Decimal(0)


def period(month, start, end):
    if month:
        if start or end or not re.fullmatch(r'[0-9]{4}-(?:0[1-9]|1[0-2])', month):
            raise HTTPException(422, '请选择一个月份，或填写起止业务日期')
        try:
            first = date.fromisoformat(month + '-01')
        except ValueError:
            raise HTTPException(422, '月份无效') from None
        return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])
    if not start or not end or start > end:
        raise HTTPException(422, '请选择起止业务日期，结束日期须在开始日期之后或同日')
    return start, end


def closing(order, events, output, through):
    if through < order['business_date']:
        return ZERO, ZERO, ZERO
    rows = [row for row in events if row['business_date'] <= through]
    voided = {row['target_id'] for row in rows if row['kind'] == 'VOID'}
    active = [row for row in rows if row['id'] not in voided]
    if any(row['kind'] == 'CLOSE' for row in active):
        return ZERO, ZERO, ZERO
    amounts, returned = defaultdict(Decimal), defaultdict(Decimal)
    for row in active:
        if (row.get('output_id') or row['target_id']) == output['id'] and row['kind'] in {'DELIVER', 'RECEIVE', 'REWORK'}:
            amounts[row['kind']] += Decimal(row['quantity'])
        elif row['kind'] == 'RAW_RETURN':
            returned[row['target_id']] += Decimal(row['quantity'])
    received = amounts['RECEIVE'] - amounts['REWORK']
    delivered = amounts['DELIVER'] - amounts['REWORK']
    possible = any(row['kind'] in {'DELIVER', 'REWORK'} or
                   (row['kind'] == 'SEND' and Decimal(row['quantity']) > returned[row['id']])
                   for row in active)
    planned = Decimal(output['planned'])
    return (max(ZERO, planned - delivered) if possible else ZERO,
            max(ZERO, delivered - received), max(ZERO, planned - received))


def report(db, processor_id, start, end):
    wh.ensure_schema(db)
    stock, entries = wh.projection(db, 'fabric', through=end.isoformat())
    records = sub.group_order_records(entries, stock)
    beginning = (start - timedelta(days=1)).isoformat() if start > date.min else ''
    orders = sub.indexed(entries, sub.ORDER, 'id')
    if processor_id and processor_id not in sub.indexed(entries, sub.PROCESSOR, 'id') and not any(
            order['processor']['id'] == processor_id for order in orders.values()):
        # An enabled processor may have been registered after the requested cutoff.
        if processor_id not in {p['id'] for p in sub.processor_catalog(db)['processors']}:
            raise HTTPException(404, '找不到选定加工厂')
    details = []
    for order in orders.values():
        processor = order['processor']
        if processor_id and processor['id'] != processor_id:
            continue
        rows = sub.order_events(order['id'], entries, records[order['id']])
        by_id = {row['id']: row for row in rows}
        if not rows:
            continue
        bins = {}

        def line(kind, material):
            key = kind, material['item_code'], material['unit']
            if key not in bins:
                bins[key] = dict(processor_id=processor['id'], processor_code=processor['code'], processor=processor['name'],
                                 order_id=order['id'], kind=kind, **{field: material[field] for field in
                                 ('item_code', 'item_name', 'unit')}, **dict.fromkeys(NUMBERS, ZERO))
            return bins[key]

        for output in order['outputs']:
            row = line('产物', output)
            row['opening_outside'], row['opening_uncounted'], _ = closing(order, rows, output, beginning)
            row['outside'], row['uncounted'], row['outstanding'] = closing(order, rows, output, end.isoformat())
        outputs = {item['id']: item for item in order['outputs']}
        effects = {'DELIVER': 'delivered', 'RECEIVE': 'received', 'REWORK': 'reworked'}
        for event in rows:
            if not start.isoformat() <= event['business_date'] <= end.isoformat():
                continue
            correction = event['kind'] == 'VOID'
            source = by_id[event['target_id']] if correction else event
            kind = source['kind']
            if source.get('cutover'):
                continue
            sign = -1 if correction else 1
            if kind in {'SEND', 'RAW_RETURN', 'CUTOVER_RAW_RETURN'}:
                send = source if kind == 'SEND' else by_id[source['target_id']]
                target = line('原料', send['batch'])
                target['sent' if kind == 'SEND' else 'raw_returned'] += sign * Decimal(source['quantity'])
            elif kind in effects:
                output = outputs[source.get('output_id') or source['target_id']]
                line('产物', output)[effects[kind]] += sign * Decimal(source['quantity'])
            elif kind == 'CLOSE':
                for shortage in source['shortfalls']:
                    line('产物', outputs[shortage['output_id']])['loss_closed'] += sign * Decimal(shortage['quantity'])
                for loss in source.get('raw_loss', ()):
                    line('原料', loss)['raw_loss'] += sign * Decimal(loss['quantity'])
                for loss in source.get('rework_loss', ()):
                    rework = by_id[loss['rework_id']]
                    line('产物', outputs[rework['output_id']])['rework_loss'] += sign * Decimal(loss['quantity'])
        details.extend(row for row in bins.values() if any(row[key] for key in NUMBERS))
    details.sort(key=lambda row: (row['processor_code'], row['kind'], row['item_code'], row['unit'], row['order_id']))
    summary = {}
    for detail in details:
        key = tuple(detail[field] for field in ('processor_id', 'kind', 'item_code', 'unit'))
        row = summary.setdefault(key, {**detail, **dict.fromkeys(NUMBERS, ZERO)})
        for field in NUMBERS:
            row[field] += detail[field]
    return list(summary.values()), details


def export(db, processor_id, start, end):
    summary, details = report(db, processor_id, start, end)
    workbook = Workbook()
    workbook.remove(workbook.active)
    labels = ('processor_code', 'processor', 'kind', 'item_code', 'item_name', 'unit')
    for name, rows, exact in (('加工厂汇总', summary, False), ('原委外单明细', details, True)):
        sheet = workbook.create_sheet(name)
        sheet.append([f'加工厂收发数量 · {start:%Y-%m-%d} 至 {end:%Y-%m-%d}'])
        sheet.append(list(HEADINGS[:2]) + (['原委外单'] if exact else []) + list(HEADINGS[2:]))
        fields = (*labels[:2], *(['order_id'] if exact else []), *labels[2:])
        for record in rows:
            sheet.append([record[field] for field in (*fields, *NUMBERS)])
            for cell in sheet[sheet.max_row][:len(fields)]:
                cell.data_type = 's'
                cell.number_format = '@'
            for cell in sheet[sheet.max_row][len(fields):]:
                cell.number_format = '#,##0.######'
        for cell in sheet[2]:
            cell.fill = PatternFill('solid', fgColor='163A4A')
            cell.font = Font(bold=True, color='FFFFFF')
        for index in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(index)].width = 19 if index <= len(fields) else 15
        sheet.freeze_panes = 'A3'
        sheet.auto_filter.ref = f'A2:{get_column_letter(sheet.max_column)}{sheet.max_row}'
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
