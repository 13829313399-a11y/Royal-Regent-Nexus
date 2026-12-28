"""Import a factory schedule workbook into shipping tasks."""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import unicodedata
from bisect import bisect_left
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
from app.services.shipping_code_mapping import huaxing_schedule_sizes
from app.services.shipping_factories import owner_key
from app.services.shipping_schedule import INNER_PACK_FIELDS, accepts_schedule_contract, inner_pack
from app.services.transaction_lock import lock_transaction


EXCEL_ERRORS = {'#NULL!', '#DIV/0!', '#VALUE!', '#REF!', '#NAME?', '#NUM!', '#N/A', '#GETTING_DATA'}
OLE_HEADER = bytes.fromhex('D0 CF 11 E0 A1 B1 1A E1')


def _open_schedule_bytes(raw: bytes, suffix: str, password: str) -> bytes:
    if not raw.startswith(OLE_HEADER):
        return raw

    import msoffcrypto
    from msoffcrypto.exceptions import InvalidKeyError

    try:
        workbook = msoffcrypto.OfficeFile(io.BytesIO(raw))
        encrypted = workbook.is_encrypted()
    except Exception:
        # Some ordinary BIFF files cannot be probed by the encryption reader.
        return raw
    if not encrypted:
        return raw
    if not password:
        raise HTTPException(422, {'code': 'PASSWORD_REQUIRED', 'message': '排期表已加密，请输入打开密码。'})
    if len(password) > 255:
        raise HTTPException(422, {'code': 'INVALID_PASSWORD', 'message': '打开密码过长，请重新输入。'})

    try:
        output = io.BytesIO()
        if suffix == '.xls':
            workbook.load_key(password=password)
            workbook.decrypt(output)
        else:
            workbook.load_key(password=password, verify_password=True)
            workbook.decrypt(output, verify_integrity=True)
        return output.getvalue()
    except InvalidKeyError:
        raise HTTPException(422, {'code': 'INVALID_PASSWORD', 'message': '打开密码不正确，请重新输入。'}) from None
    except Exception:
        raise HTTPException(422, '无法解密此排期表，请检查文件及加密格式。') from None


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
    mini_ball: bool = False
    # Zero-based worksheet positions, even when blank rows are not materialized.
    source_rows: list[int] = field(default_factory=list)

    def add_row(self, values, formats, *, source_row: int | None = None):
        index = len(self.rows)
        self.rows.append(values)
        self.source_rows.append(index if source_row is None else source_row)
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


HUAKANG_A_RBC_SHEETS = ('92120', '92121', '92167', '92157', '92158', '92159')
HUAKANG_A_MINI_BALL_SHEETS = ('77902', '77903')
HUAKANG_A_HS_SHEET = '2026年HS客排期表'
HUAKANG_A_DICKIE_SHEET = '迪奇排期'
HUAKANG_A_FILENAME_CUSTOMERS = {
    'ZURU': r'ZURU',
    'Green Toys': r'Green[\s_-]*Toys',
    'HeadStart': r'Head[\s_-]*Start',
    '360': r'Three[\s_-]*Sixty',
}


def _huakang_a_filename_customer(filename: str) -> str:
    stem = Path(unicodedata.normalize('NFKC', filename).replace('\\', '/')).stem
    matches = {}
    if re.search(r'迪奇\s*(?:客|排货|排期)', stem):
        matches['迪奇'] = '迪奇'
    for name, pattern in HUAKANG_A_FILENAME_CUSTOMERS.items():
        # Mask the entire alias so "Green Toys客" cannot also yield "Toys".
        stem, count = re.subn(rf'(?<![a-z0-9])(?:{pattern})(?![a-z0-9])', '@', stem, flags=re.I)
        if count:
            matches[name.upper()] = name

    # HS and 360 outside a customer position can be customs codes or quantities.
    labels = re.findall(
        r'(?:^|年|华康\s*A|客户|[和、+&@])[\s_:-]*(HS|360)(?=[\s_-]*(?:客|(?:生产|统一|周|总)?排期|[和、+&@]|$))',
        stem, re.I,
    )
    # Other short names need an explicit customer label or the year's customer slot.
    labels += re.findall(r'(?<![a-z0-9])([a-z]{2,30})\s*客(?:户)?(?=[\s_-]|生产|统一|排期|$)', stem, re.I)
    labels += re.findall(r'^\d{4}年[\s_-]*([a-z]{2,30})[\s_-]*(?=RBC\d|#\d|(?:生产|统一)?排期)', stem, re.I)
    for label in labels:
        if label.upper() == 'HS':
            label = 'HeadStart'
        if label.upper() not in {'RBC', 'PO', 'SKU', 'SO', 'OEM', 'SCHEDULE'}:
            matches.setdefault(label.upper(), label)
    return next(iter(matches.values())) if len(matches) == 1 else ''


def _compact_title(value: str) -> str:
    return ''.join(value.split()).upper()


def _mini_ball_header(value) -> str:
    # The ITEM# heading on 77902 adds (货号), and the quantity headings add (只).
    label = _compact_title(unicodedata.normalize('NFKC', _text(value)))
    return re.sub(r'\((?:货号|只)\)$', '', label)


def _schedule_sheets(workbook_sheets, name, visible, header_rows, *, factory_id: str, filename: str):
    """Select worksheets and identify the ZURU layout, if any."""
    sheets = [sheet for sheet in workbook_sheets if visible(sheet)]
    if factory_id == 'huakang-a':
        # Check all tab names, including hidden tabs, before any generic header scan.
        stem = _compact_title(Path(filename.replace('\\', '/')).stem)
        titles = [_compact_title(name(sheet)) for sheet in workbook_sheets]
        required = ''
        if 'HS客排期表' in stem:
            required = HUAKANG_A_HS_SHEET
        elif re.search(r'迪奇客?排[货期]', stem):
            required = HUAKANG_A_DICKIE_SHEET
        elif ('ZURU' in stem and ('迷你球' in stem or re.search(r'(?<!\d)7790[23](?!\d)', stem))) or any(
            _compact_title(name(sheet)).startswith(HUAKANG_A_MINI_BALL_SHEETS)
            and any(_mini_ball_header(cell) == 'ZURUPONO#' for row in header_rows(sheet) for cell in row)
            for sheet in workbook_sheets
        ):
            active = [s for s in sheets if name(s).strip() in HUAKANG_A_MINI_BALL_SHEETS]
            if not active or len({name(s).strip() for s in active}) != len(active):
                raise HTTPException(422, '请核对华康 A 迷你球排期的可见工作表「77902」「77903」，请勿重名。')
            return active, 'mini_ball'
        elif any('HS客排期表' in title for title in titles):
            required = HUAKANG_A_HS_SHEET
        elif any(HUAKANG_A_DICKIE_SHEET in title or title == '迪奇已验货' for title in titles):
            required = HUAKANG_A_DICKIE_SHEET
        if required:
            active = [sheet for sheet in sheets if _compact_title(name(sheet)) == required]
            if len(active) != 1:
                raise HTTPException(422, f'华康 A 排期需有且仅有一个可见的「{required}」工作表。')
            return active, None

    def has_zuru_header(sheet):
        return any(_zuru_columns(row) for row in header_rows(sheet))

    def current_orders(candidates):
        if factory_id != 'huaxing' or not any(name(sheet).strip() == '尺码' for sheet in sheets):
            return candidates
        # Apply exclusions *after* selecting the original first sheet. Removing
        # 尺码 up front could promote an unrelated archive to the order source.
        return [sheet for sheet in candidates if not re.search(
            r'^尺码$|已完成|已验货|取消|作废|历史|归档|备份|货价表|(?:包装|生产)ma扣数表',
            re.sub(r'\s+', '', name(sheet)), re.I,
        )]

    selected = [sheet for sheet in sheets if '接单表' in name(sheet)]
    if factory_id == 'huakang-a':
        # The RBC tabs take precedence over any other order sheets in this workbook.
        active = [
            sheet for sheet in sheets
            if name(sheet).strip() in HUAKANG_A_RBC_SHEETS and has_zuru_header(sheet)
        ]
        if active:
            return active, 'rbc'

        # An archive-only RBC workbook may have a summary with ordinary order
        # headers. Don't import it through the generic first-sheet fallback.
        if any(has_zuru_header(sheet) for sheet in sheets if name(sheet).strip() not in HUAKANG_A_RBC_SHEETS):
            return [], 'rbc'
        return [
            sheet for sheet in (selected or sheets[:1])
            if not re.search(r'已完成|已验货|取消订单|货价表|(?:包装|生产)ma扣数表', re.sub(r'\s+', '', name(sheet)), re.I)
        ], None

    if selected:
        return current_orders(selected), None
    active = []
    recognized_zuru = False
    for sheet in sheets:
        title = name(sheet).strip()
        if re.fullmatch(r'\d{5}(?:排期|已完成|已验货)?|取消订单', title) and has_zuru_header(sheet):
            recognized_zuru = True
            if re.fullmatch(r'\d{5}(?:排期)?', title):
                active.append(sheet)
    return (active, 'rbc') if recognized_zuru else (current_orders(sheets[:1]), None)


ZURU_COLUMNS = {
    'contract': '正单合同号',
    'code': '产品货号',
    'quantity': 'PO数量',
    'po': '第三方客户PONO#',
    'country': '走货国家',
    'order_date': '来单日期',
    'date': '走货日期',
    'requested_ship_date': 'CRD',
    'coefficient': '外箱装箱数',
    'cartons': '总箱数',
}
ZURU_HEADER_SCAN_COLUMNS = 96
MINI_BALL_COLUMNS = {
    'contract': 'ZURU PO NO#', 'po': '第三方客户 PO NO#', 'code': 'ITEM#',
    'name': '货品名称', 'quantity': 'PO数量', 'cartons': '总箱数',
    'coefficient': '外箱装箱数量', 'customer': '第三方客户名称', 'country': '走货国家',
    'order_date': '香港接单日期', 'requested_ship_date': 'CRD', 'inspection_date': '计划验货期',
    'remark': '备注',
}


HS_COLUMNS = {
    'contract': '正单合同号', 'code': '产品货号', 'name': '产品名称',
    'quantity': 'PO数量', 'cartons': '总箱数', 'coefficient': '外箱装箱数',
    'customer': '客户', 'po': '第三方客户PONO#', 'country': '走货国家',
    'order_date': '入单日期', 'inspection_date': '验货日期',
    'requested_ship_date': '走货期', 'date': '走货日期', 'cbm': 'CBM', 'remark': '备注',
}
DICKIE_COLUMNS = {
    **HS_COLUMNS,
    'customer': '客名', 'trading_house': '客户名称', 'order_date': '来单日期',
    'quantity': '订单数量', 'inspection_result': '验货结果',
}


def _template_columns(row: list, labels: dict[str, str]) -> dict[str, int]:
    positions = {_normalize(value): index for index, value in reversed(list(enumerate(row)))}
    return {name: positions[_normalize(label)] for name, label in labels.items() if _normalize(label) in positions}


def _zuru_columns(row: list) -> dict[str, int]:
    fields = _template_columns(row, ZURU_COLUMNS)
    return fields if {'contract', 'code', 'quantity', 'requested_ship_date'} <= fields.keys() else {}


def _xlsx_layout(sheet) -> tuple[list[tuple[int, int, int]], int | None]:
    ns = f'{{{SHEET_MAIN_NS}}}'
    row_tag, merge_tag = ns + 'row', ns + 'mergeCell'
    value_tags = (ns + 'v', ns + 'is')
    merges = []
    last_row: int | None = 0
    # The merge scan already visits the entire XML. Use it to exclude trailing
    # style-only rows. With data_only=True, cells need a value or inline string.
    with sheet._get_source() as stream:
        for _, node in etree.iterparse(stream, events=('end',), tag=(row_tag, merge_tag),
                                       resolve_entities=False, no_network=True):
            if node.tag == merge_tag:
                min_col, min_row, max_col, max_row = range_boundaries(node.attrib['ref'])
                if min_col == max_col and min_row < max_row:
                    merges.append((min_row - 1, max_row, min_col - 1))
            elif next(node.iterdescendants(*value_tags), None) is not None:
                # Row numbers are optional. Leave the reader unbounded if uncertain.
                number = node.get('r', '')
                last_row = int(number) if number.isdecimal() else None
            node.clear()
            parent = node.getparent()
            while parent is not None and node.getprevious() is not None:
                del parent[0]
    return merges, last_row


def _rows_from_xlsx(raw: bytes, *, factory_id: str, filename: str, mapping=None) -> tuple[list[ScheduleSheet], list[dict] | None]:
    from app.services.shipping_schedule_mapping import MAX_COLUMNS, choose_sheet
    workbook = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True, keep_links=False)
    try:
        # A mapped import must see the same template markers as its preview.
        scan_columns = MAX_COLUMNS if mapping else ZURU_HEADER_SCAN_COLUMNS
        selected, zuru = choose_sheet(
            workbook.worksheets, lambda item: item.title, lambda item: item.sheet_state == 'visible',
            lambda item, count=15: item.iter_rows(max_row=count, max_col=scan_columns, values_only=True),
            factory_id=factory_id, filename=filename, mapping=mapping,
        )
        result = []
        for sheet in selected:
            merges, last_row = _xlsx_layout(sheet)
            source = ScheduleSheet(sheet.title, int(workbook.epoch == CALENDAR_MAC_1904),
                                   merges=merges, mini_ball=zuru == 'mini_ball')
            result.append(source)
            if last_row == 0:
                continue
            sheet.reset_dimensions()  # WPS may store a smaller range than the data actually occupies.
            limit = max(col.index for col in mapping[sheet.title].columns.values()) if mapping else (ZURU_HEADER_SCAN_COLUMNS if zuru else None)
            # Keep header positions exact. A formatted cell near Excel's last row
            # can otherwise turn a short schedule into a million blank records.
            header_limit = mapping[sheet.title].header_row if mapping else 15
            blank = None
            for index, row in enumerate(sheet.iter_rows(max_col=limit, max_row=last_row)):
                # The streaming reader reuses one empty tuple for gaps.
                if index >= header_limit and (row is blank or not any(cell.value is not None for cell in row)):
                    blank = row
                    continue
                source.add_row([cell.value for cell in row], (cell.number_format for cell in row), source_row=index)
        sizes = huaxing_schedule_sizes(workbook, filename) if factory_id == 'huaxing' and not mapping else None
        return result, sizes
    finally:
        workbook.close()


def _xls_value(cell, datemode):
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return None
    if cell.ctype == xlrd.XL_CELL_DATE:
        if cell.value <= 0:
            return None
        timestamp = xlrd.xldate.xldate_as_datetime(cell.value, datemode)
        return timestamp.time() if cell.value < 1 else timestamp
    return cell.value


def _rows_from_xls(raw: bytes, *, factory_id: str, filename: str, mapping=None) -> tuple[list[ScheduleSheet], list[dict] | None]:
    from app.services.shipping_schedule_mapping import choose_sheet
    workbook = xlrd.open_workbook(file_contents=raw, formatting_info=True)
    try:
        formats = [workbook.format_map[style.format_key].format_str for style in workbook.xf_list]
        result = []
        selected, zuru = choose_sheet(
            workbook.sheets(), lambda item: item.name, lambda item: item.visibility == 0,
            lambda item, count=15: (item.row_values(index) for index in range(min(item.nrows, count))),
            factory_id=factory_id, filename=filename, mapping=mapping,
        )
        for sheet in selected:
            merges = [(top, bottom, left) for top, bottom, left, right in sheet.merged_cells if left + 1 == right and top + 1 < bottom]
            source = ScheduleSheet(sheet.name, workbook.datemode, merges=merges, mini_ball=zuru == 'mini_ball')
            for row in sheet.get_rows():
                source.add_row([_xls_value(cell, workbook.datemode) for cell in row], (formats[cell.xf_index] for cell in row))
            result.append(source)
        sizes = huaxing_schedule_sizes(workbook, filename) if factory_id == 'huaxing' and not mapping else None
        return result, sizes
    finally:
        workbook.release_resources()


ALIASES = {
    'contract': ('合同号', '合同', 'contractno', 'contract'),
    'so': ('so', 'so#', 'so号', '订单号', '销售订单号', 'reference', 'so#/reference', 'so/reference'),
    'customer': ('客名', '客户', '客户名称', 'customer'),
    'trading_house': ('洋行', '洋行名称', 'tradinghouse'),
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
    'country': ('目的国', '目的国家', '出口国家', '国家', 'country', 'destinationcountry'),
    'factory': ('实际工厂', '所属工厂', '工厂名称', '厂名', '工厂', 'factory', 'vendor'),
    'standard': ('国家标准', 'standard'),
    'remark': ('备注', 'remark', 'remarks'),
    'po': ('po#', 'po', '客户po', '箱唛 / PO', 'pono'),
    'brand': ('品牌', '品牌名称', 'brand'),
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


def _assign_compatible_rows(candidates: list[list[int]], *, preferred: set[int] | None = None) -> dict[int, int]:
    """Match partial rows one-to-one without displacing a compatible split."""
    assigned: dict[int, int] = {}
    owners: dict[int, int] = {}
    priority = preferred or set()
    for first in sorted(range(len(candidates)), key=lambda index: (len(candidates[index]), index not in priority)):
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


def _certain_split_slots(candidates: list[list[int]], assigned: dict[int, int]) -> set[int]:
    """Only update splits that every valid assignment of a partial file covers."""
    covered = set(assigned.values())
    alternatives = defaultdict(list)
    for position, slot in assigned.items():
        for other in candidates[position]:
            if other != slot:
                alternatives[other].append(slot)
    # Any split that can move into a free slot may itself be omitted.
    free = list(alternatives.keys() - covered)
    while free:
        for slot in alternatives[free.pop()]:
            if slot in covered:
                covered.remove(slot)
                free.append(slot)
    return covered


def _merge_items(current: list[dict], incoming: list[dict], *, file_customer: str | None = None, identity=None,
                 sources: list[dict] | None = None) -> list[dict]:
    # First align existing splits by their worksheet evidence. Legacy rows may lack the factory column.
    evidence_columns = {'factory', 'factory_name', 'customer', 'client', 'trading_house', 'brand', 'country'}

    def owner(item):
        return identity(item) if identity else _normalize(item.get('factory') or item.get('factory_name'))

    def consistent(row, values):
        # A change to the inner-carton reference must not create another cargo split.
        return all(row.get(field) == value or field in ('factory', 'factory_name', 'inner_pack')
                   or (field in evidence_columns and row.get(field) in (None, ''))
                   for field, value in values.items())

    existing = defaultdict(list)
    incoming_groups = defaultdict(list)
    for item in current:
        existing[_line_key(item)].append(item)
    for index, item in enumerate(incoming):
        incoming_groups[_line_key(item)].append((index, item))
    additions = []
    for key, items in incoming_groups.items():
        old_rows = existing[key]
        old_ids = list(map(owner, old_rows))
        new_ids = [owner(item) for _, item in items]
        fields = [{field: value for field, value in item.items() if value not in (None, '')} for _, item in items]
        # Several sheets can describe identical splits, with evidence (e.g. brand)
        # mapped on just some of them. Reserve exact replays before filling gaps.
        old_fields = [{k: v for k, v in item.items() if v not in (None, '')
                       and k not in ('_schedule_file', 'schedule_file_customer')} for item in old_rows]
        candidates = [
            sorted(
                (i for i, row in enumerate(old_rows)
                 if (not new_id or not old_ids[i] or new_id == old_ids[i]) and consistent(row, values)),
                key=lambda i: (old_ids[i] != new_id, old_fields[i] != values,
                               'inner_pack' in values and old_rows[i].get('inner_pack') != values['inner_pack']),
            )
            for values, new_id in zip(fields, new_ids)
        ]
        # Among equally constrained splits reserve exact inner-pack matches before
        # an empty cell or a correction can take the same saved row.
        exact_pack = {
            pos for pos, slots in enumerate(candidates) if 'inner_pack' in fields[pos]
            and any(old_rows[i].get('inner_pack') == fields[pos]['inner_pack'] for i in slots)
        }
        assigned = _assign_compatible_rows(candidates, preferred=exact_pack)
        # Allow a quantity correction only for a unique split of this factory. Never reuse a matched slot.
        free = set(range(len(old_rows))) - set(assigned.values())
        corrections = {}
        for position, new_id in enumerate(new_ids):
            if position in assigned:
                continue
            if new_id and new_ids.count(new_id) == old_ids.count(new_id) == 1:
                slot = old_ids.index(new_id)
            elif len(items) == len(old_rows) == 1 and (not new_id or not old_ids[0]):
                slot = 0
            else:
                continue
            if slot in free:
                corrections[position] = slot
                free.remove(slot)
        partial = len(assigned) < len(old_rows) and (
            file_customer is not None or any('inner_pack' in values for values in fields)
        )
        covered = _certain_split_slots(candidates, assigned) if partial else None
        for position, ((index, item), values) in enumerate(zip(items, fields)):
            previous = None
            if position in assigned:
                certain = covered is None or assigned[position] in covered
                if file_customer is not None and not certain:
                    continue
                target = old_rows[assigned[position]]
                previous = target.copy()
                if certain and 'inner_pack' in values:
                    target['inner_pack'] = values['inner_pack']
                for column in evidence_columns:
                    if values.get(column) and not target.get(column):
                        target[column] = values[column]
            elif position in corrections:
                target = old_rows[corrections[position]]
                previous = target.copy()
                # A correction from a different template can replace the original
                # HS cell. Its language variants only belong to that original name.
                if values.get('product_name') and values['product_name'] != target.get('product_name'):
                    target.pop('schedule_product_names', None)
                target.update(values)
            else:
                target = item
                additions.append((index, item))
            # Apply only to the matched line, after matching the original worksheet fields.
            if file_customer:
                target['schedule_file_customer'] = file_customer
            elif file_customer == '':
                target.pop('schedule_file_customer', None)
            if sources and previous != target:
                target['_schedule_file'] = sources[index]
    current.extend(item for _, item in sorted(additions))
    return current


def _agrees_with_sheet(saved: dict, source: dict) -> bool:
    return all(source.get(key) == value for key, value in saved.items()
               if key not in ('schedule_file_customer', 'inner_pack', '_schedule_file') and value not in (None, ''))


def _matches_legacy_group(task: ShippingTask, items: list[dict], *, allow_new_items: bool = False) -> bool:
    saved = _task_items(task)
    if not saved or (not allow_new_items and {_line_key(item) for item in saved} != {_line_key(item) for item in items}):
        return False
    candidates = [
        [i for i, item in enumerate(items) if _agrees_with_sheet(row, item)]
        for row in saved
    ]
    return len(_assign_compatible_rows(candidates)) == len(saved)


def _restore_saved_identifiers(current: list[dict], incoming: list[dict], legacy: list[dict], sources: list[dict]) -> None:
    fields = ('contract_no', 'product_code', 'customer_po', 'sales_order_no')
    choices = defaultdict(list)
    canonical = {_line_key(item) for item in incoming}
    for index, (item, original) in enumerate(zip(incoming, legacy)):
        key = _line_key(original)
        if original != item and (key == _line_key(item) or key not in canonical):
            choices[key].append((index, original))
    if not choices:
        return

    saved_by_key = defaultdict(list)
    for index, saved in enumerate(current):
        saved_by_key[_line_key(saved)].append(index)
    exact = _assign_compatible_rows([
        [index for index in saved_by_key[_line_key(item)] if _agrees_with_sheet(item, current[index])]
        for item in incoming
    ])
    occupied = set(exact.values())
    candidates = []
    for index, saved in enumerate(current):
        options = [position for position, original in choices[_line_key(saved)]
                   if index not in occupied and position not in exact and _agrees_with_sheet(saved, original)]
        targets = {tuple(incoming[position][key] for key in fields) for position in options}
        candidates.append(options if len(targets) == 1 else [])
    for saved, position in _assign_compatible_rows(candidates).items():
        current[saved].update((key, incoming[position][key]) for key in fields)
        current[saved]['_schedule_file'] = sources[position]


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
    for top, bottom, col in sheet.merges:
        if top <= header or col not in shared_columns:
            continue
        start = bisect_left(sheet.source_rows, top)
        if start == len(sheet.rows) or sheet.source_rows[start] != top:
            continue
        anchor = sheet.rows[start]
        if col >= len(anchor) or not _text(anchor[col]):
            continue
        end = bisect_left(sheet.source_rows, bottom, lo=start + 1)
        for index in range(start + 1, end):
            if not occupied[index]:
                continue
            row = sheet.rows[index]
            if col >= len(row):
                row.extend([None] * (col + 1 - len(row)))
            if not _text(row[col]):
                row[col] = anchor[col]


def _hs_product_names(name: str) -> dict[str, str]:
    """Split the HS product cell for display only. Keep model numbers and assortment details intact."""
    han = re.search(r'[\u3400-\u9fff]', name)
    if not han:
        return {'en': name}
    first, *rest = [line.strip() for line in name.splitlines() if line.strip()]
    other = ' '.join(rest)
    if other and re.search(r'[a-zA-Z]', first) and not re.search(r'[\u3400-\u9fff]', first):
        return {'zh': other, 'en': first}
    if other and re.search(r'[a-zA-Z]', other) and not re.search(r'[\u3400-\u9fff]', other):
        return {'zh': first, 'en': other}

    prefix = name[:han.start()]
    if not re.search(r'[a-zA-Z]', prefix):
        return {'zh': name}
    # The Chinese part can begin with a size (4寸 / 13 寸) or a repeated
    # brand (BFF ... NEW-BFF惊喜手提包). Wave and year numbers stay in English.
    start = han.start()
    size = re.search(r'\d+(?:\.\d+)?\s*$', prefix) if name[start] in '寸吋' else None
    brand = re.match(r'[A-Za-z]+', name)
    if size:
        start = size.start()
    elif brand and prefix.endswith(brand.group()) and prefix[:-brand.end()].endswith((' ', '-')):
        start -= brand.end()
    english = name[:start].rstrip()
    chinese = name[start:].strip()
    if (english.endswith('（') and chinese.endswith('）')) or (english.endswith('(') and chinese.endswith(')')):
        english, chinese = english[:-1].rstrip(), chinese[:-1].rstrip()
    return {'zh': chinese, 'en': english.rstrip(' -/')}


def _schedule_columns(sheet: ScheduleSheet, factory_id: str, mapping):
    if mapping is not None:
        return mapping.header_row - 1, mapping.resolve(sheet)
    rows = sheet.rows
    title = _compact_title(sheet.name) if factory_id == 'huakang-a' else ''
    hs = title == HUAKANG_A_HS_SHEET
    dickie = title == HUAKANG_A_DICKIE_SHEET
    template = HS_COLUMNS if hs else DICKIE_COLUMNS if dickie else None
    for header_row, row in enumerate(rows[:15]):
        if sheet.mini_ball:
            columns = _template_columns([_mini_ball_header(c) for c in row], MINI_BALL_COLUMNS)
            if {'contract', 'po', 'code', 'quantity', 'cartons', 'requested_ship_date'} <= columns.keys():
                break
            continue
        if template:
            columns = _template_columns(row, template)
            if {'contract', 'code', 'name', 'quantity', 'cartons'} <= columns.keys():
                if dickie and 'requested_ship_date' not in columns:
                    continue
                break
            continue
        columns = _header_map(row)
        zuru = _zuru_columns(row)
        if zuru:
            # A generic worksheet may reveal more columns than the bounded header scan.
            if factory_id == 'huakang-a' and sheet.name.strip() not in HUAKANG_A_RBC_SHEETS:
                return None
            columns.update(zuru)
        if 'code' in columns and ('contract' in columns or 'so' in columns):
            break
    else:
        if sheet.mini_ball:
            raise HTTPException(422, f'请核对「{sheet.name}」的 ZURU PO NO#、第三方客户 PO NO#、ITEM#、PO数量、总箱数和 CRD 表头。')
        if template:
            labels = '订单数量、走货期' if dickie else 'PO数量'
            raise HTTPException(422, f'请核对「{title}」的正单合同号、产品货号、产品名称、{labels}和总箱数表头。')
        return None
    # Optional for every template. It must never be used to identify a schedule.
    pack_titles = {_normalize(label) for label in INNER_PACK_FIELDS}
    for index, label in enumerate(rows[header_row]):
        if _normalize(unicodedata.normalize('NFKC', _text(label))) in pack_titles:
            columns['inner_pack'] = index
            break
    return header_row, columns


def _parse_schedule_sheet(sheet: ScheduleSheet, factory_id: str, groups: dict, skipped: list[dict], mapping=None) -> tuple[int, int] | None:
    resolved = _schedule_columns(sheet, factory_id, mapping)
    if resolved is None:
        return None
    header_row, columns = resolved
    rows, datemode = sheet.rows, sheet.datemode
    title = _compact_title(sheet.name) if factory_id == 'huakang-a' else ''
    hs, dickie = title == HUAKANG_A_HS_SHEET, title == HUAKANG_A_DICKIE_SHEET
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
    code_headers = {_normalize(alias) for alias in (*ALIASES['code'], ZURU_COLUMNS['code'])}
    reference_headers = {_normalize(alias) for field in ('contract', 'so') for alias in ALIASES[field]}
    reference_headers.add(_normalize(ZURU_COLUMNS['contract']))
    if mapping:
        code_headers.add(_normalize(mapping.columns['code'].label))
        reference_headers.update(_normalize(mapping.columns[key].label) for key in ('contract', 'so') if key in columns)
    totals_labels = {'合计', '小计', '总计', '合計', '小計', '總計', 'total', 'subtotal', 'grandtotal'}
    legacy_date_headers = {_normalize(alias) for alias in ('客要求走货期', '要求走货期', *ALIASES['date'])}
    legacy_date_column = None if mapping else next((i for i, title in enumerate(rows[header_row]) if _normalize(title) in legacy_date_headers), None)
    dickie_history = False
    for index in range(header_row + 1, len(rows)):
        row = rows[index]
        number = sheet.source_rows[index] + 1
        if dickie and any(_normalize(c).startswith('以下为验货合格订单') for c in row[:3]):
            dickie_history = True
            continue
        code = value(row, 'code')
        contract = value(row, 'contract')
        so = value(row, 'so')
        name = value(row, 'name')
        po = value(row, 'po')
        if any(_normalize(text) in totals_labels for text in (code, contract, so, name)):
            continue
        if sheet.mini_ball and _mini_ball_header(contract) == 'ZURUPONO#':
            continue
        if _normalize(code) in code_headers and _normalize(so or contract) in reference_headers:
            continue
        # Slashes inside identifiers and in the third-party PO are valid.
        missing_code = not code or ((hs or sheet.mini_ball) and code in ('/', '／'))
        if missing_code or not (contract or so) or not accepts_schedule_contract(factory_id, contract):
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
            'identifier_keys': set(), 'legacy_items': [], 'locations': [],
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
            **({'factory': value(row, 'factory')} if value(row, 'factory') else {}),
            'standard': value(row, 'standard'),
            'order_date': _day(cell(row, 'order_date'), datemode),
            'inspection_date': _day(cell(row, 'inspection_date'), datemode) or value(row, 'inspection_date'),
            'requested_ship_date': requested_date or ship_date,
            'sales_order_no': so or contract,
            'remark': value(row, 'remark'),
            'brand': value(row, 'brand'),
            'origin_port': port,
        }
        if count := inner_pack({'inner_pack': cell(row, 'inner_pack')}):
            item['inner_pack'] = count
        if hs and name:
            item['schedule_product_names'] = _hs_product_names(name)
        if value(row, 'trading_house'):
            item['trading_house'] = value(row, 'trading_house')
        for field in ('declare_code', 'shipping_note'):
            if value(row, field):
                item[field] = value(row, field)
        if dickie:
            # These are sections inside the selected worksheet, not task status transitions.
            mo = any(_compact_title(value(row, field)) == 'MO' for field in ('inspection_date', 'requested_ship_date'))
            passed = _compact_title(value(row, 'inspection_result')) in ('PASS', '合格', '验货合格')
            item['dickie_section'] = 'MO' if mo else '验货合格区' if dickie_history or passed else '在排'
        group['items'].append(item)
        group['locations'].append({'sheet': sheet.name, 'row': number})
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


def import_schedule_workbook(db, user, factory_id: str, filename: str, raw: bytes, *, password: str = '', mapping: str = '') -> dict:
    from app.services.shipping_mail_service import authorize  # local import avoids a cycle
    from app.services.shipping_schedule_mapping import Mapping
    authorize(user, factory_id, 'write')
    selection = Mapping.parse(mapping, factory_id) if mapping else None
    suffix = Path(filename).suffix.lower()
    if suffix not in ('.xlsx', '.xlsm', '.xls'):
        raise HTTPException(422, '请上传 Excel 排期表（.xlsx / .xlsm / .xls）')
    raw = _open_schedule_bytes(raw, suffix, password)
    try:
        read_sheets = _rows_from_xls if suffix == '.xls' else _rows_from_xlsx
        sheets, sizes = read_sheets(raw, factory_id=factory_id, filename=filename, mapping=selection)
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001
        raise HTTPException(422, f'Excel 读取失败：{type(error).__name__}') from error

    groups: dict[str, dict] = {}
    imported = undated_rows = 0
    skipped: list[dict] = []
    unrecognized_sheets = []
    for sheet in sheets:
        rule = selection[sheet.name] if selection else None
        try:
            counts = _parse_schedule_sheet(sheet, factory_id, groups, skipped, rule)
        except HTTPException as error:
            if not selection or len(selection) == 1:
                raise
            raise HTTPException(error.status_code, f'「{sheet.name}」{error.detail}') from error
        if selection and len(selection) > 1 and (not counts or not counts[0]):
            raise HTTPException(422, f'「{sheet.name}」未读取到有效排期行。请核对映射或取消勾选该表，整批尚未导入。')
        if counts is None:
            unrecognized_sheets.append(sheet.name)
        else:
            imported += counts[0]
            undated_rows += counts[1]

    result = {
        'filename': filename, 'rows': imported, 'groups': len(groups), 'undated_rows': undated_rows,
        'created': 0, 'updated': 0, 'task_ids': [],
    }
    if skipped:
        result.update(skipped_rows=len(skipped), skipped_locations=skipped[:10])
    if unrecognized_sheets:
        result['unrecognized_sheets'] = unrecognized_sheets
    if sizes is not None:
        result['size_mappings'] = sizes
    if sizes and not groups:
        # The browser can save valid sizes even when the order template is
        # unsupported. Never manufacture an order from a size row.
        return result
    if not sheets and factory_id == 'huakang-a':
        names = '、'.join(HUAKANG_A_RBC_SHEETS)
        raise HTTPException(422, f'未找到可导入的排期。华康 A 的 ZURU RBC 表只读取可见的在排工作表（{names}）。')
    if not sheets or len(unrecognized_sheets) == len(sheets):
        raise HTTPException(422, '未找到货号/合同号表头，请使用工厂排期模板')
    if not groups:
        location = f'（{skipped[0]["sheet"]} 第 {skipped[0]["row"]} 行）' if skipped else ''
        if factory_id == 'huakang-a':
            raise HTTPException(422, f'未读取到有效排期行，华康 A 需同时填写合同号和货号{location}')
        raise HTTPException(422, f'未读取到有效排期行，请核对货号与合同号或 SO{location}')

    # The original worksheet customer still identifies the task and its trading house.
    file_customer = _huakang_a_filename_customer(filename) if factory_id == 'huakang-a' and not selection else ''
    from app.services.shipping_links import reconcile_import
    from app.services.shipping_schedule_history import protected_references, protection_reason
    lock_transaction(db, 'shipping-mail-records', factory_id)
    lock_transaction(db, 'shipping-schedule-file', factory_id)
    current_tasks = db.scalars(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id,
        ShippingTask.source == 'schedule',
        ShippingTask.id.startswith('task-file-'),
    ).with_for_update()).all()
    by_group_key = {task.source_group_key: task for task in current_tasks}
    references = protected_references(db, factory_id) if selection else None
    protected_rows = 0
    identify = owner_key(db, factory_id)
    by_context = defaultdict(list)
    for task in current_tasks:
        by_context[task.customer, task.so_number, task.planned_ship_date, task.port].append(task)

    created = updated = 0
    task_ids = []
    alias_claims = Counter(alias for group in groups.values() for alias in group['legacy_keys'] | group['identifier_keys'])
    now = datetime.now().isoformat(timespec='seconds')
    batch = {'id': uuid4().hex, 'filename': Path(filename.replace('\\', '/')).name[:300], 'at': now}
    changed = 0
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
                if references and protection_reason(task, references):
                    protected_rows += len(group['items'])
                    continue
                task.source_group_key = key
                task.so_number = group['reference'][:64]
                task.planned_ship_date = group['ship_date']
        if task and references and protection_reason(task, references):
            protected_rows += len(group['items'])
            continue
        if task is None:
            # A deleted task's open editor or saved reference must never point to a later import.
            task_id = f'task-file-{uuid4().hex}'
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
        editable = not task.mail_item_id and task.status in ('waiting', 'review')
        sources = [{**batch, **location} for location in group['locations']]
        if editable:
            _restore_saved_identifiers(saved, group['items'], group['legacy_items'], sources)
        merged = _merge_items(saved, group['items'], file_customer=file_customer if editable and factory_id == 'huakang-a' else None,
                              identity=lambda line: identify(line, group['customer']),
                              sources=sources)
        changed += sum(item.get('_schedule_file', {}).get('id') == batch['id'] for item in merged)
        task.items_json = json.dumps(merged, ensure_ascii=False)
        task.updated_at = now
        task_ids.append(task.id)
    matched = reconcile_import(db, factory_id, user.id, task_ids) if task_ids else 0
    db.commit()
    if matched:
        result['matched'] = matched
    result.update(created=created, updated=updated, task_ids=task_ids)
    if selection:
        if protected_rows:
            result.update(protected_rows=protected_rows, rows=imported - protected_rows, groups=len(task_ids))
        result.update(sheet_count=len(selection), changed_rows=changed, batch_id=batch['id'] if changed else None)
    return result
