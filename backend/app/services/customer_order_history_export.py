"""Convert only the uploaded customer's recognised schedule. Never open a ledger session."""
from collections import Counter
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl.utils import get_column_letter

from . import customer_order_history as history
from .customer_order_unified import ITEM_HEADERS, ORDER_HEADERS, _normalized_header
from .customer_order_yinhui_unified import ITEM_FIELDS, ORDER_FIELDS

SECTIONS = {'unshipped': '未走货订单', 'unknown': '状态待核对', 'stock': '备料单',
            'cancelled': '取消单', 'shipped': '已走货订单'}
POSITIONS = ('来源工作表', '原表行号', '来源产品组')
ITEM_EXTRA = ('单价HK', '金额HK', '单价USD', '总金额USD', '订单单价RMB', '国家', '条码', 'mix编号',
              '系统货号', '原始产品型号', *POSITIONS, '原表待核对原因', '资料提醒')
EXTRA_FIELDS = ('unit_price_hkd', 'amount_hkd', 'unit_price_usd', 'amount_usd', 'unit_price_cny',
                'country', 'barcode', 'caixing_mix_no', 'system_product_no', 'source_product_no')
NUMERIC = {'quantity', 'units_per_carton', 'carton_count', *history.PRICE_FIELDS}
DATES = {'received_date', 'inspection_date', 'requested_ship_date'}
NAVY, TEAL, PALE, AMBER = '183656', '16665F', 'ECF6F4', 'FFF1CD'


def _excel_value(field, value):
    if not value:
        return None
    if field in DATES:
        return date.fromisoformat(value)
    # Keep more precise values as text instead of rounding identifiers or prices in Excel.
    if field in NUMERIC and re.fullmatch(r'-?\d+(?:\.\d+)?', value) and len(value.replace('.', '')) <= 15:
        return Decimal(value)
    return value


class _Table:
    """Use Excel shared strings so long customer notes are stored only once."""

    def __init__(self, book, name):
        self.sheet = book.add_worksheet(name)
        self.row = 0
        self.styles = {color: book.add_format({
            'font_name': 'Microsoft YaHei', 'font_size': 10, 'bold': True, 'valign': 'vcenter',
            'font_color': 'FFFFFF' if color in (NAVY, TEAL) else NAVY, 'bg_color': color, 'text_wrap': True,
        }) for color in (NAVY, TEAL, AMBER, PALE)}

    def append(self, values, fill=None):
        style = self.styles.get(fill)
        for col, value in enumerate(values):
            if value is None or value == '':
                continue
            # Use explicit strings, even for array formulas, URLs, Excel errors and zero-padded identifiers.
            if isinstance(value, str):
                result = self.sheet.write_string(self.row, col, value, style)
            else:
                result = self.sheet.write(self.row, col, value, style)
            if result != 0:
                raise HTTPException(422, '明细超出 Excel 单元格范围，请核对原排期后重试')
        self.row += 1


def _sheet(book, name, title, headers, note):
    table = _Table(book, name)
    sheet = table.sheet
    sheet.freeze_panes(3, 2)
    sheet.set_tab_color(TEAL if name == 'ITEM表' else NAVY)
    sheet.set_default_row(20)
    for i, header in enumerate(headers):
        width = 32 if header in {'产品中文名称', '产品英文名称', '备注', '来源工作表'} else 19
        if header in {'原表待核对原因', '资料提醒'}:
            width = 58
        sheet.set_column(i, i, width)
    sheet.merge_range('A1:H1', title + ' ｜ ' + name, table.styles[NAVY])
    sheet.merge_range('A2:M2', note, table.styles[PALE])
    for n, height in enumerate((30, 24, 34)):
        sheet.set_row(n, height)
    table.row = 2
    table.append(headers, TEAL)
    return table


def _is_complete(info, filename, factory, customer):
    if Path(filename).suffix.lower() != '.xlsx':
        return False
    plans = info['plans']
    names = {p.title for p in plans if not p.native}
    if info['missing_markers'] or not {'接单表', '正单评审表', *info['item_tabs']} <= names:
        return False
    # A short ITEM-like extract is readable but does not contain the unified columns.
    for plan in plans:
        size = 28 if plan.role == 'item' else 19
        if customer == 'jakks' and plan.title == '正单评审表' and plan.header == 4:
            size = len(ORDER_HEADERS)
        required = (ITEM_HEADERS if plan.role == 'item' else ORDER_HEADERS)[:size]
        headers = list(map(_normalized_header, plan.headers))
        expected = list(map(_normalized_header, required))
        if (factory, customer) == ('huaxing', 'yinhui'):
            # Silverlit keeps two additional date columns and omits the order type on 接单表.
            if plan.role == 'order':
                expected.remove('订单类型')
            if not set(expected).issubset(headers):
                return False
        elif headers[:size] != expected:
            return False
        fourth_row = ((customer == 'jakks' and plan.title in ('ITEM表', '正单评审表'))
                      or (customer == 'shushupapa' and plan.title == '正单评审表'))
        if plan.header != 3 and not (fourth_row and plan.header == 4):
            return False
    with ZipFile(BytesIO(info['plain'])) as package:
        return not any(n.lower().endswith('vbaproject.bin') for n in package.namelist())


def _guide(book, filename, factory, customer, title, info, rows):
    sheet = _Table(book, '映射说明')
    sheet.sheet.freeze_panes(2, 0)
    for col, width in enumerate((36, 25, 95)):
        sheet.sheet.set_column(col, col, width)
    sheet.sheet.set_default_row(26)
    sheet.append(['河源统一排期 · 转换来源', factory, customer], NAVY)
    sheet.append([title, len(rows), filename], PALE)
    sheet.append(['分区', '明细条数', '三张业务表是同一批记录，请勿重复相加。'], TEAL)
    sections = Counter(row['section'] for row in rows)
    for section, label in SECTIONS.items():
        sheet.append([label, sections[section]])
    held = [r for r in rows if r['blocked'] and r['section'] != 'stock']
    sheet.append(['原表待核对（不含备料）', len(held),
                    f"涉及 {len({(r['sheet'], r['row']) for r in held})} 个原表行。请按 ITEM 表末列提示核对原件。"], AMBER)
    sheet.append(['工作表', '取数条数', '取数规则'], TEAL)
    counts = Counter(row['sheet'] for row in rows)
    detail = {plan.title for plan in info['plans'] if plan.role == 'item'}
    for name in info['sheets']:
        sheet.append([name, counts[name], '按客户配置读取明细' if name in detail or counts[name] else '未作为订单明细，保留在原文件'])
    sheet.append(['单价与金额', None, '按原币分别列示。缺失字段留空，不推算汇率或金额。'])
    sheet.append(['台账', None, '仅转换文件。导入时仍需在台账预览核对已有订单、归属与走货数量。'])


def _write(rows, info, filename, factory, customer, title):
    try:
        from xlsxwriter import Workbook
    except ImportError as error:
        raise HTTPException(503, '统一表导出组件未安装，请联系管理员更新后端依赖 XlsxWriter') from error
    output = BytesIO()
    book = Workbook(output, {'default_date_format': 'yyyy-mm-dd',
                             'strings_to_formulas': False, 'strings_to_urls': False})
    note = '原币取自排期明细，可在 ITEM 表末列核对来源。状态不明的订单请逐笔核对走货情况。'
    summaries = [_sheet(book, name, title, (*ORDER_HEADERS, '订单单价RMB', *POSITIONS), note)
                 for name in ('接单表', '正单评审表')]
    item = _sheet(book, 'ITEM表', title, (*ITEM_HEADERS, *ITEM_EXTRA), note)
    sheets = [*summaries, item]
    # Copy only exact, unique operational fields. They do not define ledger identity or shipment status.
    passthrough = {'是否上系统': 'system_status', '放产日期': 'release_date', '抽板日期': 'sample_date',
                   '第三方公证行验货': 'third_party_inspection', '验货结果': 'inspection_result'}
    operational = {}
    for plan in info['plans']:
        labels = [history.key(h) for h in plan.headers]
        operational[plan.title] = {k: v for k, v in passthrough.items() if labels.count(k) == 1}
    for section, label in SECTIONS.items():
        group = [r for r in rows if r['section'] == section]
        if not group and section not in ('cancelled', 'shipped'):
            continue
        for sheet in sheets:
            sheet.append([label], AMBER)
        for row in group:
            data = row['data']
            origin = (row['sheet'], row['row'], data.get('history_group'))
            memo = data.get('note') or data.get('source_notes')
            if not memo:
                notes = [c['value'] for c in data['history_fields'] if history.key(c['header']) in ('备注', '備註')]
                memo = '\n'.join(dict.fromkeys(notes)) if sum(len(n) + 1 for n in notes) <= 32767 else '多列备注详见原表明细'
            message = '、'.join(row['issues'])
            values = {k: _excel_value(k, data.get(k)) for k in (*ITEM_FIELDS, *EXTRA_FIELDS)}
            columns = operational[row['sheet']]
            if columns:
                for cell in data['history_fields']:
                    field = columns.get(history.key(cell['header']))
                    if field and not values[field]:
                        values[field] = cell['value']
            if customer == 'casdon' and not values['po_no']:
                values['po_no'] = values['contract_no']
            summary = [values[k] for k in ORDER_FIELDS] + [memo, values['unit_price_cny'], *origin]
            for sheet in summaries:
                sheet.append(summary)
            item.append([*(values[k] for k in ITEM_FIELDS), None, memo,
                           *(values[k] for k in EXTRA_FIELDS), *origin,
                           message if row['blocked'] else None, message if not row['blocked'] else None])
    for sheet in sheets:
        width = len(ITEM_HEADERS) + len(ITEM_EXTRA) if sheet is item else len(ORDER_HEADERS) + 4
        sheet.sheet.autofilter(2, 0, sheet.row - 1, width - 1)

    # One cached source record per worksheet row even when ZURU has two independent product blocks.
    for i, name in enumerate(dict.fromkeys(r['sheet'] for r in rows), 1):
        plan = next(p for p in info['plans'] if p.title == name)
        used = [(get_column_letter(j), h) for j, h in enumerate(plan.headers, 1) if h]
        trace = _sheet(book, f'原表明细{i}', name, ['原表行号', *(f'{col} · {h}' for col, h in used)],
                       '对应原表列名和已读取的原始值，未计算的公式请回原件核对。同一行的多组产品只展示一次。')
        originals = {r['row']: r for r in rows if r['sheet'] == name}
        for n, row in sorted(originals.items()):
            fields = {c['column']: c['value'] for c in row['data']['history_fields']}
            trace.append([n, *(fields.get(col) for col, _ in used)])
    _guide(book, filename, factory, customer, title, info, rows)
    book.close()
    result = output.getvalue()
    with ZipFile(output) as package:
        if (len(result) > history.limit_mb(factory, customer) * 1024**2 or
                sum(p.file_size for p in package.infolist()) > 150 * 1024**2):
            raise HTTPException(422, '转换后文件超过统一表回读限制，请分批导出')
    return result


def export_history_heyuan(content, filename, factory, customer, customer_names):
    history.validate_filename(filename)
    info = {}
    rows, _ = history.parse_workbook(content, factory=factory, customer=customer, export_info=info)
    if not info.get('empty_item') and _is_complete(info, filename, factory, customer):
        # Preserve existing charts, styles, customer tabs, formulas and manual production data exactly.
        return info['plain']
    if not rows:
        raise HTTPException(400, '排期没有可转换的明细，请核对工作表和表头')
    history.validate_rows(rows, factory, customer, customer_names)
    sections = {'cancelled', 'shipped'} | {r['section'] for r in rows}
    if len(rows) + len(sections) + 3 > history.row_limit_for(customer):
        raise HTTPException(422, '转换后明细超过统一表回读行数限制，请分批导出')
    return _write(rows, info, filename, factory, customer, customer_names[customer] + ' · 河源业务统一排期')
