"""Import a factory schedule workbook into shipping tasks."""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import openpyxl
import xlrd
from fastapi import HTTPException
from lxml import etree
from openpyxl.utils.cell import range_boundaries
from openpyxl.utils.datetime import CALENDAR_MAC_1904
from openpyxl.xml.constants import SHEET_MAIN_NS
from sqlalchemy import select

from app.models.shipping_mail import ShippingTask
from app.services.transaction_lock import lock_transaction


EXCEL_ERRORS = {'#NULL!', '#DIV/0!', '#VALUE!', '#REF!', '#NAME?', '#NUM!', '#N/A', '#GETTING_DATA'}


def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    text = str(value).strip()
    return '' if text in EXCEL_ERRORS else text


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _pack(value) -> float | None:
    return _number(_text(value).rsplit('/', 1)[-1])


def _day(value, datemode: int) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value)
    if not text:
        return ''
    if re.fullmatch(r'\d{5}(\.0)?', text):
        try:
            return xlrd.xldate.xldate_as_datetime(float(text), datemode).date().isoformat()
        except (ValueError, OverflowError):
            return ''
    match = re.fullmatch(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日|[T ]\d{1,2}:\d{2}(?::\d{2})?)?', text)
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return ''


@dataclass
class ScheduleSheet:
    name: str
    datemode: int
    rows: list[list] = field(default_factory=list)
    merges: list[tuple[int, int, int]] = field(default_factory=list)
    identifiers: dict[tuple[int, int], str] = field(default_factory=dict)

    def add_row(self, values, formats):
        index = len(self.rows)
        self.rows.append(values)
        for col, (value, style) in enumerate(zip(values, formats)):
            if type(value) in (int, float) and style and re.fullmatch(r'0{2,}', style):
                if math.isfinite(value) and value >= 0 and int(value) == value:
                    self.identifiers[index, col] = str(int(value)).zfill(len(style))


class FormattedIdentifier(str):
    """Keep the older import's raw spelling available for matching this cell only."""

    def __new__(cls, display: str, original: str):
        value = super().__new__(cls, display)
        value.original = original
        return value


def _schedule_sheets(sheets, name):
    selected = [sheet for sheet in sheets if '接单表' in name(sheet)]
    return selected or sheets[:1]


def _xlsx_merges(sheet) -> list[tuple[int, int, int]]:
    tag = f'{{{SHEET_MAIN_NS}}}mergeCell'
    merges = []
    # Read merge metadata while keeping cell values on the streaming reader.
    with sheet._get_source() as stream:
        for _, node in etree.iterparse(stream, events=('end',), resolve_entities=False, no_network=True):
            if node.tag == tag:
                min_col, min_row, max_col, max_row = range_boundaries(node.attrib['ref'])
                if min_col == max_col and min_row < max_row:
                    merges.append((min_row - 1, max_row, min_col - 1))
            node.clear()
            parent = node.getparent()
            while parent is not None and node.getprevious() is not None:
                del parent[0]
    return merges


def _rows_from_xlsx(raw: bytes) -> list[ScheduleSheet]:
    workbook = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    try:
        visible = [sheet for sheet in workbook.worksheets if sheet.sheet_state == 'visible']
        result = []
        for sheet in _schedule_sheets(visible, lambda item: item.title):
            source = ScheduleSheet(sheet.title, int(workbook.epoch == CALENDAR_MAC_1904), merges=_xlsx_merges(sheet))
            sheet.reset_dimensions()  # WPS may store a smaller range than the data actually occupies.
            for row in sheet.iter_rows():
                source.add_row([cell.value for cell in row], (cell.number_format for cell in row))
            result.append(source)
        return result
    finally:
        workbook.close()


def _rows_from_xls(raw: bytes) -> list[ScheduleSheet]:
    workbook = xlrd.open_workbook(file_contents=raw, formatting_info=True)
    try:
        def cell_value(cell):
            if cell.ctype == xlrd.XL_CELL_ERROR:
                return None
            if cell.ctype == xlrd.XL_CELL_DATE:
                if cell.value <= 0:
                    return None
                timestamp = xlrd.xldate.xldate_as_datetime(cell.value, workbook.datemode)
                return timestamp.time() if cell.value < 1 else timestamp
            return cell.value

        formats = [workbook.format_map[style.format_key].format_str for style in workbook.xf_list]
        visible = [sheet for sheet in workbook.sheets() if sheet.visibility == 0]
        result = []
        for sheet in _schedule_sheets(visible, lambda item: item.name):
            merges = [(top, bottom, left) for top, bottom, left, right in sheet.merged_cells if left + 1 == right and top + 1 < bottom]
            source = ScheduleSheet(sheet.name, workbook.datemode, merges=merges)
            for row in sheet.get_rows():
                source.add_row([cell_value(cell) for cell in row], (formats[cell.xf_index] for cell in row))
            result.append(source)
        return result
    finally:
        workbook.release_resources()


ALIASES = {
    'contract': ('合同号', '合同', 'contractno', 'contract'),
    'so': ('so', 'so#', 'so号', '订单号', '销售订单号', 'reference', 'so#/reference', 'so/reference'),
    'customer': ('客名', '客户', '客户名称', 'customer'),
    'code': ('产品编号', '货号', '备案货号', '备案号', '工厂备案货号', 'item', 'itemno', 'sku'),
    'name': ('产品名称', '产品中文名称', '品名', '货名', 'description'),
    'quantity': ('数量', '數量', 'qty', 'quantity'),
    'cartons': ('箱数', 'ctns', 'cartons'),
    'coefficient': ('装箱数', '装箱', 'coefficient', '每箱个数'),
    'gross': ('毛重', 'gross', 'grossweight'),
    'net': ('净重', 'net', 'netweight'),
    'cbm': ('cbm', '体积'),
    'date': ('出货日期', '计划出货日', 'scheduledate', 'etd', '走货期'),
    'order_date': ('客出单日期', '订单日期', 'orderdate'),
    'inspection_date': ('验货日期', 'inspectiondate'),
    'requested_ship_date': ('客要求走货期', '客户要求走货期', '要求走货期', 'requestedshipdate'),
    'port': ('出货港口', '出港口', '港口', '起运港', 'port'),
    'country': ('目的国家', '国家', 'country'),
    'standard': ('国家标准', 'standard'),
    'remark': ('备注', 'remark', 'remarks'),
    'po': ('po#', 'po', '客户po', '箱唛 / PO', 'pono'),
    'brand': ('品牌', 'brand'),
}


def _normalize(value) -> str:
    return re.sub(r'[\s:：/\\_\-.#]', '', _text(value).lower())


def _header_map(row: list) -> dict[str, int]:
    normalized = [_normalize(cell) for cell in row]
    result: dict[str, int] = {}
    for field, aliases in ALIASES.items():
        for index, header in enumerate(normalized):
            if any(header == _normalize(alias) for alias in aliases):
                result[field] = index
                break
    return result


def _group_key(factory_id: str, customer: str, reference: str, ship_date: str, port: str) -> str:
    raw = f'{factory_id}|file|{customer}|{reference}|{ship_date}|{port}'
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:32]


def _line_key(item: dict) -> tuple[str, str, str]:
    return (_text(item.get('contract_no')), _text(item.get('product_code')), _text(item.get('customer_po')))


def _task_items(task: ShippingTask) -> list[dict]:
    return [item for item in json.loads(task.items_json or '[]') if isinstance(item, dict)]


def _matching_task(candidates: list[ShippingTask], items: list[dict]) -> ShippingTask | None:
    keys = {_line_key(item) for item in items}
    matches = [task for task in candidates if any(_line_key(item) in keys for item in _task_items(task))]
    return matches[0] if len(matches) == 1 else None


def _assign_compatible_rows(candidates: list[list[int]]) -> dict[int, int]:
    """Match partial rows one-to-one without displacing a compatible split."""
    assigned: dict[int, int] = {}
    owners: dict[int, int] = {}
    for first in sorted(range(len(candidates)), key=lambda index: len(candidates[index])):
        frontier = deque([first])
        previous: dict[int, int] = {}
        while frontier:
            row = frontier.popleft()
            for slot in candidates[row]:
                if slot in previous:
                    continue
                previous[slot] = row
                if slot in owners:
                    frontier.append(owners[slot])
                    continue
                while slot is not None:
                    row = previous[slot]
                    old_slot = assigned.get(row)
                    assigned[row] = slot
                    owners[slot] = row
                    slot = old_slot
                frontier.clear()
                break
    return assigned


def _merge_items(current: list[dict], incoming: list[dict]) -> list[dict]:
    existing = defaultdict(list)
    incoming_groups = defaultdict(list)
    for item in current:
        existing[_line_key(item)].append(item)
    for index, item in enumerate(incoming):
        incoming_groups[_line_key(item)].append((index, item))
    additions = []
    for key, items in incoming_groups.items():
        old_rows = existing[key]
        fields = [{field: value for field, value in item.items() if value not in (None, '')} for _, item in items]
        candidates = [
            [i for i, row in enumerate(old_rows) if all(row.get(field) == value for field, value in values.items())]
            for values in fields
        ]
        assigned = _assign_compatible_rows(candidates)
        for position, ((index, item), values) in enumerate(zip(items, fields)):
            if position in assigned:
                continue
            if len(old_rows) == len(items) == 1:
                old_rows[0].update(values)
            else:
                additions.append((index, item))
    current.extend(item for _, item in sorted(additions))
    return current


def _matches_legacy_group(task: ShippingTask, items: list[dict], *, allow_new_items: bool = False) -> bool:
    saved = _task_items(task)
    if not saved or (not allow_new_items and {_line_key(item) for item in saved} != {_line_key(item) for item in items}):
        return False
    candidates = [
        [i for i, item in enumerate(items) if all(item.get(field) == value for field, value in row.items() if value not in (None, ''))]
        for row in saved
    ]
    return len(_assign_compatible_rows(candidates)) == len(saved)


def _restore_saved_identifiers(current: list[dict], incoming: list[dict], legacy: list[dict]) -> None:
    fields = ('contract_no', 'product_code', 'customer_po', 'sales_order_no')
    choices = defaultdict(list)
    canonical = {_line_key(item) for item in incoming}
    for index, (item, original) in enumerate(zip(incoming, legacy)):
        key = _line_key(original)
        if original != item and (key == _line_key(item) or key not in canonical):
            choices[key].append((index, original))
    if not choices:
        return

    def agrees(saved: dict, source: dict) -> bool:
        return all(source.get(key) == value for key, value in saved.items() if value not in (None, ''))

    saved_by_key = defaultdict(list)
    for index, saved in enumerate(current):
        saved_by_key[_line_key(saved)].append(index)
    exact = _assign_compatible_rows([
        [index for index in saved_by_key[_line_key(item)] if agrees(item, current[index])]
        for item in incoming
    ])
    occupied = set(exact.values())
    candidates = []
    for index, saved in enumerate(current):
        options = [position for position, original in choices[_line_key(saved)]
                   if index not in occupied and position not in exact and agrees(saved, original)]
        targets = {tuple(incoming[position][key] for key in fields) for position in options}
        candidates.append(options if len(targets) == 1 else [])
    for saved, position in _assign_compatible_rows(candidates).items():
        current[saved].update((key, incoming[position][key]) for key in fields)


def _restore_worksheet_fields(sheet: ScheduleSheet, header: int, columns: dict[str, int]) -> None:
    identifier_columns = {columns[name] for name in ('code', 'contract', 'so', 'po') if name in columns}
    for (row, col), display in sheet.identifiers.items():
        if row > header and col in identifier_columns:
            original = _text(sheet.rows[row][col])
            if display != original:
                sheet.rows[row][col] = FormattedIdentifier(display, original)

    shared_columns = {columns[name] for name in (
        'code', 'contract', 'so', 'po', 'customer', 'date', 'requested_ship_date', 'order_date', 'inspection_date',
        'port', 'country', 'standard', 'brand',
    ) if name in columns}
    business_columns = {columns[name] for name in (
        'code', 'contract', 'so', 'po', 'name', 'quantity', 'cartons', 'coefficient', 'gross', 'net', 'cbm',
    ) if name in columns}
    occupied = [any(col < len(row) and _text(row[col]) for col in business_columns) for row in sheet.rows] if sheet.merges else []
    for start, end, col in sheet.merges:
        if not header < start < len(sheet.rows) or col not in shared_columns:
            continue
        anchor = sheet.rows[start]
        if col >= len(anchor) or not _text(anchor[col]):
            continue
        for index in range(start + 1, min(end, len(sheet.rows))):
            if not occupied[index]:
                continue
            row = sheet.rows[index]
            if col >= len(row):
                row.extend([None] * (col + 1 - len(row)))
            if not _text(row[col]):
                row[col] = anchor[col]


def _parse_schedule_sheet(sheet: ScheduleSheet, factory_id: str, groups: dict, skipped: list[dict]) -> tuple[int, int] | None:
    rows, datemode = sheet.rows, sheet.datemode
    for header_row, row in enumerate(rows[:15]):
        columns = _header_map(row)
        if 'code' in columns and ('contract' in columns or 'so' in columns):
            break
    else:
        return None
    _restore_worksheet_fields(sheet, header_row, columns)

    def cell(row: list, field: str):
        index = columns.get(field)
        return row[index] if index is not None and index < len(row) else None

    def value(row: list, field: str) -> str:
        return _text(cell(row, field))

    def previous_identifier(row: list, field: str) -> str:
        raw = cell(row, field)
        return raw.original if isinstance(raw, FormattedIdentifier) else _text(raw)

    imported = undated_rows = 0
    code_headers = {_normalize(alias) for alias in ALIASES['code']}
    reference_headers = {_normalize(alias) for field in ('contract', 'so') for alias in ALIASES[field]}
    totals_labels = {'合计', '小计', '总计', '合計', '小計', '總計', 'total', 'subtotal', 'grandtotal'}
    legacy_date_headers = {_normalize(alias) for alias in ('客要求走货期', '要求走货期', *ALIASES['date'])}
    legacy_date_column = next((i for i, title in enumerate(rows[header_row]) if _normalize(title) in legacy_date_headers), None)
    for number, row in enumerate(rows[header_row + 1:], start=header_row + 2):
        code = value(row, 'code')
        contract = value(row, 'contract')
        so = value(row, 'so')
        name = value(row, 'name')
        po = value(row, 'po')
        if any(_normalize(text) in totals_labels for text in (code, contract, so, name)):
            continue
        if _normalize(code) in code_headers and _normalize(so or contract) in reference_headers:
            continue
        if not code or not (contract or so):
            measures = ('quantity', 'cartons', 'coefficient', 'gross', 'net', 'cbm')
            if code or contract or so or po or (name and any(_number(cell(row, field)) is not None for field in measures)):
                skipped.append({'sheet': sheet.name, 'row': number})
            continue
        requested_date = _day(cell(row, 'requested_ship_date'), datemode)
        ship_date = _day(cell(row, 'date'), datemode) or requested_date
        customer = value(row, 'customer')
        reference = so or contract
        port = value(row, 'port')
        key = _group_key(factory_id, customer, reference, ship_date, port)
        group = groups.setdefault(key, {
            'customer': customer, 'reference': reference, 'ship_date': ship_date, 'port': port,
            'country': value(row, 'country'), 'items': [], 'legacy_keys': set(),
            'identifier_keys': set(), 'legacy_items': [],
        })
        legacy_day = ''
        if legacy_date_column is not None and legacy_date_column < len(row):
            legacy_day = _day(row[legacy_date_column], datemode)
            if legacy_day and legacy_day != ship_date:
                group['legacy_keys'].add(_group_key(factory_id, customer, reference, legacy_day, port))
        item = {
            'product_code': code,
            'product_name': name,
            'quantity': _number(cell(row, 'quantity')),
            'cartons': _number(cell(row, 'cartons')),
            'coefficient': _pack(cell(row, 'coefficient')),
            'gross_weight': _number(cell(row, 'gross')),
            'net_weight': _number(cell(row, 'net')),
            'cbm': _number(cell(row, 'cbm')),
            'contract_no': contract,
            'customer_po': po,
            'country': value(row, 'country'),
            'standard': value(row, 'standard'),
            'order_date': _day(cell(row, 'order_date'), datemode),
            'inspection_date': _day(cell(row, 'inspection_date'), datemode) or value(row, 'inspection_date'),
            'requested_ship_date': requested_date or ship_date,
            'sales_order_no': so or contract,
            'remark': value(row, 'remark'),
            'brand': value(row, 'brand'),
            'origin_port': port,
        }
        group['items'].append(item)
        old_contract = previous_identifier(row, 'contract')
        old_reference = previous_identifier(row, 'so') or old_contract
        original_item = {
            **item, 'contract_no': old_contract, 'product_code': previous_identifier(row, 'code'),
            'customer_po': previous_identifier(row, 'po'), 'sales_order_no': old_reference,
        }
        group['legacy_items'].append(original_item)
        if old_reference != reference:
            group['identifier_keys'].add(_group_key(factory_id, customer, old_reference, ship_date, port))
        if original_item != item and legacy_day and legacy_day != ship_date:
            group['identifier_keys'].add(_group_key(factory_id, customer, old_reference, legacy_day, port))
        imported += 1
        undated_rows += not ship_date
    return imported, undated_rows


def import_schedule_workbook(db, user, factory_id: str, filename: str, raw: bytes) -> dict:
    from app.services.shipping_mail_service import authorize  # local import avoids a cycle
    authorize(user, factory_id, 'write')
    suffix = Path(filename).suffix.lower()
    if suffix not in ('.xlsx', '.xlsm', '.xls'):
        raise HTTPException(422, '请上传 Excel 排期表（.xlsx / .xlsm / .xls）')
    try:
        sheets = _rows_from_xls(raw) if suffix == '.xls' else _rows_from_xlsx(raw)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(422, f'Excel 读取失败：{type(error).__name__}') from error

    groups: dict[str, dict] = {}
    imported = undated_rows = 0
    skipped: list[dict] = []
    unrecognized_sheets = []
    for sheet in sheets:
        counts = _parse_schedule_sheet(sheet, factory_id, groups, skipped)
        if counts is None:
            unrecognized_sheets.append(sheet.name)
        else:
            imported += counts[0]
            undated_rows += counts[1]
    if not sheets or len(unrecognized_sheets) == len(sheets):
        raise HTTPException(422, '未找到货号/合同号表头，请使用工厂排期模板')
    if not groups:
        location = f'（{skipped[0]["sheet"]} 第 {skipped[0]["row"]} 行）' if skipped else ''
        raise HTTPException(422, f'未读取到有效排期行，请核对货号与合同号或 SO{location}')

    lock_transaction(db, 'shipping-schedule-file', factory_id)
    current_tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id,
        ShippingTask.source == 'schedule',
        ShippingTask.id.startswith('task-file-'),
    ).with_for_update()).all()
    by_group_key = {task.source_group_key: task for task in current_tasks}
    used_ids = {task.id for task in current_tasks}
    by_context = defaultdict(list)
    for task in current_tasks:
        by_context[task.customer, task.so_number, task.planned_ship_date, task.port].append(task)

    created = updated = 0
    task_ids = []
    alias_claims = Counter(alias for group in groups.values() for alias in group['legacy_keys'] | group['identifier_keys'])
    now = datetime.now().isoformat(timespec='seconds')
    for key, group in groups.items():
        task = by_group_key.get(key)
        if task is None:
            context = (group['customer'], group['reference'], group['ship_date'], group['port'])
            task = _matching_task(by_context[context], group['items'])
        if task is None and len(group['legacy_keys']) == 1:
            legacy_key = next(iter(group['legacy_keys']))
            legacy = by_group_key.get(legacy_key)
            if (
                legacy and not legacy.mail_item_id and legacy.status in ('waiting', 'review')
                and legacy_key not in groups and alias_claims[legacy_key] == 1
                and _matches_legacy_group(legacy, group['items'])
            ):
                task = legacy
                task.source_group_key = key
                task.planned_ship_date = group['ship_date']
        if task is None and group['identifier_keys']:
            compatible = [
                older for alias in group['identifier_keys']
                if alias not in groups and alias_claims[alias] == 1
                and (older := by_group_key.get(alias)) is not None
                and not older.mail_item_id and older.status in ('waiting', 'review')
                and _matches_legacy_group(older, group['legacy_items'], allow_new_items=True)
            ]
            if len(compatible) == 1:
                task = compatible[0]
                task.source_group_key = key
                task.so_number = group['reference'][:64]
                task.planned_ship_date = group['ship_date']
        if task is None:
            task_id = f'task-file-{key}'
            if task_id in used_ids:
                task_id = f'{task_id}-{uuid4().hex[:16]}'
            task = ShippingTask(
                id=task_id, factory_id=factory_id, mail_item_id=None,
                source_group_key=key, source='schedule',
                so_number=group['reference'][:64], customer=group['customer'][:200],
                container_type='', port=group['port'][:64], destination_country=group['country'][:64],
                shipment_mode='container', status='review', planned_ship_date=group['ship_date'],
                si_deadline='', cutoff_date='', items_json='[]', warnings_json='[]',
                created_at=now, updated_at=now,
            )
            db.add(task)
            created += 1
        else:
            updated += 1
        saved = _task_items(task)
        if not task.mail_item_id and task.status in ('waiting', 'review'):
            _restore_saved_identifiers(saved, group['items'], group['legacy_items'])
        task.items_json = json.dumps(_merge_items(saved, group['items']), ensure_ascii=False)
        task.updated_at = now
        task_ids.append(task.id)
    db.commit()
    result = {
        'filename': filename, 'rows': imported, 'groups': len(groups),
        'created': created, 'updated': updated, 'undated_rows': undated_rows,
        'task_ids': task_ids,
    }
    if skipped:
        result.update(skipped_rows=len(skipped), skipped_locations=skipped[:10])
    if unrecognized_sheets:
        result['unrecognized_sheets'] = unrecognized_sheets
    return result
