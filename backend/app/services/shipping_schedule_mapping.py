"""Read-only sheet inspection and explicit mappings for shipping schedules."""
from __future__ import annotations

import io
import re
import unicodedata
from pathlib import Path

import openpyxl
import xlrd
from fastapi import HTTPException
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.services import shipping_schedule_file as reader
from app.services.shipping_schedule import INNER_PACK_FIELDS

MAX_HEADER = 200
MAX_COLUMNS = 256
EXTRA_ALIASES = {
    'contract': ('正单合同号', 'ZURU PO NO#'), 'code': ('产品货号', 'ITEM#'),
    'name': ('货品名称',), 'so': ('订单编号',), 'po': ('客PO', '第三方客户PO NO#', '箱唛'),
    'order_date': ('来单日期', '入单日期', '香港接单日期'), 'quantity': ('PO数量', '订单数量', 'PO数量(只)'),
    'cartons': ('总箱数',), 'coefficient': ('外箱装箱数', '外箱装箱数量(只)'),
    'country': ('走货国家',), 'inspection_date': ('计划验货期',),
    'requested_ship_date': ('走货期', 'CRD'), 'date': ('走货日期',),
    'inner_pack': tuple(INNER_PACK_FIELDS), 'declare_code': ('出货申报货号', '报关货号', '申报货号'),
    'remark': ('订单备注',), 'shipping_note': ('出货备注', '出货要求'), 'inspection_result': ('验货结果',),
}
FIELDS = reader.ALIASES.keys() | EXTRA_ALIASES.keys()
PO_ITEM_COLUMNS = {
    'contract': 'PO号', 'code': 'ITEM#', 'name': '中文名',
    'customer': '第三方客户名称', 'po': '客户PO号',
    'quantity': 'PO数量(PCS)', 'coefficient': '外箱装箱数量(PCS)',
}
WEEKLY_360_COLUMNS = {'contract': '360合同号', 'code': '產品編號', 'po': 'WMPO号'}


class Column(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    index: int = Field(ge=1, le=MAX_COLUMNS)
    label: str = Field(max_length=500)


class Mapping(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sheet: str = Field(min_length=1, max_length=128)
    header_row: int = Field(ge=1, le=MAX_HEADER)
    columns: dict[str, Column] = Field(min_length=1, max_length=len(FIELDS))

    @classmethod
    def parse(cls, raw: str, factory_id: str) -> dict[str, Mapping]:
        try:
            decoded = TypeAdapter(cls | list[cls]).validate_json(raw)
        except ValidationError:
            raise HTTPException(422, '映射格式不正确，请重新选择工作表和表头。') from None
        rules = decoded if isinstance(decoded, list) else [decoded]
        selected = {rule.sheet: rule for rule in rules}
        if not selected or len(selected) != len(rules):
            raise HTTPException(422, '请至少选择一张工作表，工作表不能重复。')
        for rule in rules:
            keys = rule.columns.keys()
            if keys - FIELDS:
                raise HTTPException(422, f'「{rule.sheet}」映射中有不支持的排期字段。')
            if 'code' not in keys or not ('contract' in keys or ('so' in keys and factory_id != 'huakang-a')):
                raise HTTPException(422, f'「{rule.sheet}」请选择备案号和合同号。其他厂区也可用销售订单号代替合同号。')
        return selected

    def resolve(self, sheet: reader.ScheduleSheet) -> dict[str, int]:
        if self.sheet != sheet.name or self.header_row > len(sheet.rows):
            raise HTTPException(422, '工作表或表头行不存在，请重新预览。')
        header = sheet.rows[self.header_row - 1]
        for col in self.columns.values():
            if col.index > len(header) or reader._text(header[col.index - 1]) != col.label or not col.label:
                raise HTTPException(409, f'{get_column_letter(col.index)} 列表头有变化，请重新核对映射。')
        return {field: col.index - 1 for field, col in self.columns.items()}


def _template(header, title, kind, factory_id):
    # Preserve template-specific priorities (e.g. the item number beats SKU).
    sheet = reader.ScheduleSheet(title, 0, rows=[header], mini_ball=kind == 'mini_ball')
    if factory_id == 'huakang-a' and (kind == 'rbc' or reader._zuru_columns(header)):
        if title.strip() not in reader.HUAKANG_A_RBC_SHEETS or not reader._zuru_columns(header):
            raise HTTPException(422, f'请核对「{title}」的 RBC 排期页及必要表头。')
    return reader._schedule_columns(sheet, factory_id, None)


def _layout_columns(header, existing):
    # Match complete signatures only. Keep original labels for mapping validation.
    positions = {}
    for index, label in enumerate(header):
        key = reader._compact_title(unicodedata.normalize('NFKC', label))
        positions.setdefault(key, []).append(index)
    found = {field: positions[key][0] for field, key in PO_ITEM_COLUMNS.items()
             if len(positions.get(key, ())) == 1}
    if {'contract', 'code', 'name'} <= found.keys():
        return found
    if existing.keys() & WEEKLY_360_COLUMNS.keys():
        return {}
    if all(len(positions.get(key, ())) == 1 for key in WEEKLY_360_COLUMNS.values()):
        return {field: positions[key][0] for field, key in WEEKLY_360_COLUMNS.items()}
    return {}


def _suggest(header, title, kind, factory_id):
    known = _template(header, title, kind, factory_id)
    result = known[1] if known else reader._header_map(header)
    positions = {}
    for i, label in enumerate(header):
        positions.setdefault(reader._normalize(label), i)
    for field, labels in EXTRA_ALIASES.items():
        if field not in result:
            for name in labels:
                if reader._normalize(name) in positions:
                    result[field] = positions[reader._normalize(name)]
                    break
    if not kind and 'contract' not in result:
        result.update(_layout_columns(header, result))
    if result.get('date') == result.get('requested_ship_date'):
        result.pop('date', None)
        for label in ('出货日期', '走货日期', '计划出货日', 'etd'):
            if label in positions:
                result['date'] = positions[label]
                break
    return {key: index + 1 for key, index in result.items()}


def available_sheets(sheets, name, visible, header_rows, factory_id, filename):
    """Explicit selection never opens a hidden, archived or disallowed template sheet."""
    allowed = None
    kind = None
    if factory_id == 'huakang-a':
        # A manual header can be below the 15-row scan used by automatic import.
        selected, kind = reader._schedule_sheets(
            sheets, name, visible, lambda s: header_rows(s, MAX_HEADER), factory_id=factory_id, filename=filename,
        )
        restricted = {reader.HUAKANG_A_HS_SHEET, reader.HUAKANG_A_DICKIE_SHEET}
        if kind or any(reader._compact_title(name(s)) in restricted for s in selected):
            allowed = {name(s) for s in selected}
    result = []
    for sheet in sheets:
        if not visible(sheet):
            continue
        title = name(sheet)
        reason = ''
        if allowed is not None and title not in allowed:
            reason = '非指定排期页'
        elif re.search(r'^尺码$|已完成|已验货|取消|作废|历史|归档|备份|货价表|(?:包装|生产)MA扣数表', reader._compact_title(title)):
            reason = '非在排页'
        result.append((sheet, reason))
    return result, kind


def choose_sheet(sheets, name, visible, header_rows, *, factory_id, filename, mapping):
    if mapping is None:
        return reader._schedule_sheets(sheets, name, visible, header_rows, factory_id=factory_id, filename=filename)
    options, kind = available_sheets(sheets, name, visible, header_rows, factory_id, filename)
    selected = [s for s, reason in options if not reason and name(s) in mapping]
    missing = mapping.keys() - {name(s) for s in selected}
    if missing or len(selected) != len(mapping):
        raise HTTPException(422, f'工作表「{"、".join(sorted(missing))}」不存在、重复、已隐藏或不属于可导入的排期页，请重新选择。')
    if factory_id == 'huakang-a':
        for sheet in selected:
            rule = mapping[name(sheet)]
            # Required headings may be beyond the last column the user chose to import.
            rows = list(header_rows(sheet, rule.header_row))
            if len(rows) < rule.header_row:
                raise HTTPException(422, f'「{rule.sheet}」表头行不存在。')
            header = rows[-1]
            known = _template(header, rule.sheet, kind, factory_id)
            if known and (kind or reader._zuru_columns(header) or reader._compact_title(rule.sheet) in
                          (reader.HUAKANG_A_HS_SHEET, reader.HUAKANG_A_DICKIE_SHEET)):
                for field in ('code', 'contract'):
                    if rule.columns[field].index != known[1][field] + 1:
                        raise HTTPException(422, f'「{rule.sheet}」请按专用排期表头选择合同号和备案号。')
    return selected, kind


def _inspect(sheets, name, visible, rows, factory_id, filename, sheet_name, header_row, headers):
    options, kind = available_sheets(sheets, name, visible, rows, factory_id, filename)
    candidates = [s for s, reason in options if not reason and (not sheet_name or name(s) == sheet_name)]
    if not candidates:
        raise HTTPException(422, '未找到可用的排期工作表，请检查工作表名称和可见状态。')
    previews = []
    best_score = -1
    selected = None
    for sheet in candidates:
        title = name(sheet)
        start = headers.get(title, header_row)
        score, preview = _sheet_preview(title, list(rows(sheet, start + 8 if start else 38)), start, kind, factory_id)
        previews.append(preview)
        if score > best_score:
            best_score, selected = score, preview
    if selected is None:
        raise HTTPException(422, '该表头行没有数据，请重新选择。')
    # The initial scan already reads all allowed headers. Reuse it when switching tabs.
    return {'sheets': [{'name': name(s), 'reason': reason} for s, reason in options],
            **selected, 'others': [p for p in previews if p is not selected]}


def _sheet_preview(title, sample, header_row, kind, factory_id):
    best = (-1, max(header_row - 1, 0), [], {}, '')
    for index, values in enumerate(sample[:30] if not header_row else sample):
        if header_row and index + 1 != header_row:
            continue
        header = [reader._text(value)[:500] for value in values]
        while header and not header[-1]:
            header.pop()
        issue = ''
        try:
            suggestions = _suggest(header, title, kind, factory_id) if header else {}
        except HTTPException as error:
            issue, suggestions = error.detail, {}
        score = len(suggestions) + 10 * ('code' in suggestions) + 10 * ('contract' in suggestions)
        if score > best[0] or (issue and score == best[0] and len(header) > len(best[2])):
            best = score, index, header, suggestions, issue
    score, index, header, suggestions, issue = best
    sample = sample[index + 1:index + 9]
    columns = []
    for col, label in enumerate(header):
        if not label:
            continue
        example = next((reader._text(r[col]) for r in sample if col < len(r) and reader._text(r[col])), '')
        columns.append({'index': col + 1, 'letter': get_column_letter(col + 1),
                        'label': label, 'sample': example[:120]})
    return score, {'sheet': title, 'header_row': index + 1, 'columns': columns, 'suggestions': suggestions,
                   'issue': issue}


def inspect_schedule(user, factory_id, filename, raw, *, password='', sheet='', header_row=0, header_rows=''):
    from app.services.shipping_mail_service import authorize
    authorize(user, factory_id, 'write')
    try:
        headers = TypeAdapter(dict[str, int]).validate_json(header_rows, strict=True) if header_rows else {}
    except ValidationError:
        raise HTTPException(422, '工作表表头设置无效。') from None
    if any(not 1 <= row <= MAX_HEADER for row in headers.values()):
        raise HTTPException(422, f'表头行需为 1 至 {MAX_HEADER} 的整数。')
    suffix = Path(filename).suffix.lower()
    if suffix not in ('.xls', '.xlsx', '.xlsm'):
        raise HTTPException(422, '请上传 Excel 排期表（.xlsx / .xlsm / .xls）')
    raw = reader._open_schedule_bytes(raw, suffix, password)
    try:
        if suffix == '.xls':
            workbook = xlrd.open_workbook(file_contents=raw, on_demand=True)
            try:
                def rows(s, count):
                    for i in range(min(s.nrows, count)):
                        yield [reader._xls_value(cell, workbook.datemode) for cell in s.row(i)[:MAX_COLUMNS]]
                return _inspect(workbook.sheets(), lambda s: s.name, lambda s: s.visibility == 0,
                                rows, factory_id, filename, sheet, header_row, headers)
            finally:
                workbook.release_resources()
        workbook = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True, keep_links=False)
        try:
            return _inspect(workbook.worksheets, lambda s: s.title, lambda s: s.sheet_state == 'visible',
                            lambda s, n: s.iter_rows(max_col=MAX_COLUMNS, max_row=n, values_only=True),
                            factory_id, filename, sheet, header_row, headers)
        finally:
            workbook.close()
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(422, f'Excel 读取失败：{type(error).__name__}') from error
