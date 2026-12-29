"""Parse a standalone shipping-code mapping workbook."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from pathlib import Path

import openpyxl
import xlrd
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.services.shipping_sheet_numbers import CUBIC_FEET_PER_CBM


REGISTRATION_ROOT = Path(__file__).resolve().parents[1] / 'data' / 'shipping_code_mappings'


def registration_rows(factory_id: str, year: int):
    path = REGISTRATION_ROOT / factory_id / f'{year}.json'
    # Annual registers predate source markers. Bind each row at the trusted directory
    # boundary, without rewriting the files or relabelling a conflicting row.
    rows = json.loads(path.read_bytes()) if path.is_file() else []
    local = []
    for row in rows:
        if row.get('sourceFactoryId') not in (None, factory_id):
            continue
        row['sourceFactoryId'] = factory_id
        local.append(row)
    return JSONResponse(local, headers={'Cache-Control': 'private, no-store'})


def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    return str(value).strip()


def _display_identifier(value, number_format):
    if isinstance(value, (float, int)) and not isinstance(value, bool) and float(value).is_integer():
        mask = (number_format or '').split(';', 1)[0]
        if re.fullmatch(r'0{2,}', mask):
            return str(int(value)).zfill(len(mask))
    return value


def _number(value) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _day(value) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value)
    if re.fullmatch(r'\d{5}(\.0)?', text):
        try:
            return xlrd.xldate.xldate_as_datetime(float(text), 0).date().isoformat()
        except (ValueError, OverflowError):
            pass
    match = re.search(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', text)
    if match:
        return f'{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}'
    return text[:10]


ALIASES = {
    'date': ('日期', '客出单日期', 'date'),
    'contract': ('合同号', '合同', 'contractno', 'contract'),
    'filingCode': ('工厂备案货号', '备案货号', '备案号', 'filingCode'),
    'code': ('货号', '产品编号', 'item', 'itemno', 'sku'),
    'name': ('货名', '产品中文名称', '产品名称', '品名', 'description'),
    'quantity': ('数量', '數量', 'qty', 'quantity'),
    'cartons': ('箱数', 'ctns', 'cartons'),
    'perCarton': ('每箱个数', '装箱', '装箱数', 'coefficient'),
    'category': ('玩具类别', '类别', 'category'),
    'note': ('备注', '备注（柜单）', 'remark'),
    'grossEach': ('每箱毛重', 'KG/箱（毛重）', 'KG/箱(毛重)', 'grossPerCarton'),
    'netEach': ('每箱净重', 'KG/箱（净重）', 'KG/箱(净重)', 'netPerCarton'),
    'gross': ('毛重', 'gross'),
    'net': ('净重', 'net'),
    'volume': ('CBM', 'cbm'),
    'country': ('国家', '国家标准', 'country'),
    'customer': ('客户', 'customer'),
    'transport': ('运输公司', '运输', 'transport'),
    'mode': ('柜型/T车', '柜型/车', 'mode'),
    'trip': ('车次', 'trip'),
    'containerType': ('柜型', 'containerType'),
    'plate': ('车牌号', '车牌', 'plate'),
    'containerNo': ('柜号', 'containerNo'),
    'sealNo': ('封条号', 'sealNo'),
    'port': ('港口', '出港口', 'port'),
    'po': ('箱唛/P/O', '箱唛', 'PO', 'po'),
}


def _norm(value) -> str:
    return re.sub(r'[\s:：/\\_\-.#]', '', _text(value).lower())


def _header_map(row: list) -> dict[str, int]:
    normalized = [_norm(cell) for cell in row]
    result: dict[str, int] = {}
    for field, aliases in ALIASES.items():
        for index, header in enumerate(normalized):
            if any(header == _norm(alias) for alias in aliases):
                result[field] = index
                break
    if 'filingCode' in result:
        result['code'] = result['filingCode']
    return result


def _carton_size_columns(header: tuple, subhead: tuple):
    columns = _header_map(header)
    if 'code' not in columns:
        return None

    labels = [_norm(cell) for cell in header]
    dimensions = [_norm(cell) for cell in subhead]
    inch_group = next((i for i, label in enumerate(labels)
                       if label.startswith('做箱size') and ('inch' in label or '英寸' in label)), None)
    cm_group = next((i for i, label in enumerate(labels) if label.startswith('外箱') and 'cm' in label), None)
    if inch_group is None or cm_group is None or inch_group >= cm_group:
        return None

    inch_start = next((i for i in range(inch_group, min(inch_group + 3, cm_group - 2))
                       if dimensions[i:i + 3] in (['l', 'w', 'h'], ['长', 'w', 'h'])), None)
    if inch_start is None or dimensions[cm_group:cm_group + 3] not in (['长', '宽', '高'], ['l', 'w', 'h']):
        return None
    return columns, inch_start, cm_group


def _carton_size_identifier(value: str) -> tuple[str, str]:
    value = re.sub(r'^20\d{2}年\s*[-—–]\s*', '', value)
    match = re.fullmatch(r'([A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*(?:\s*/\s*[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*)*)'
                         r'(?:(?:\s+|(?=[\u4e00-\u9fff（(])).*)?', value)
    if not match or not any(char.isdigit() for char in match[1]):
        return '', ''
    code = re.sub(r'\s*/\s*', '/', match[1])
    return code, value[match.end(1):].strip()


def _positive(value) -> bool:
    number = _number(value)
    return not isinstance(value, bool) and number is not None and isfinite(number) and number > 0


def _size_row(size_id, code, customer, centimeters, volume, cuft, *, name='', inches=('', '', ''),
              per_carton='-', cartons='-', gross='-', net='-') -> dict:
    raw_length, raw_width, raw_height = map(_text, inches)
    length, width, height = map(_text, centimeters)
    return {
        'sizeSpecId': size_id, 'code': code, 'name': name or '-', 'perCarton': per_carton,
        'category': '-', 'note': '-', 'gross': gross, 'net': net, 'source': '尺码表', 'customer': customer,
        'date': '', 'contractNo': '', 'quantity': '-', 'cartons': cartons, 'country': '-',
        'transport': '-', 'containerMode': '-', 'trip': '-', 'containerType': '-', 'plate': '-',
        'containerNo': '-', 'sealNo': '-', 'port': '-', 'mode': '-', 'po': '-',
        'rawLength': raw_length, 'rawWidth': raw_width, 'rawHeight': raw_height,
        'cartonLength': length, 'cartonWidth': width, 'cartonHeight': height,
        'volume': _text(volume) if _positive(volume) else '-', 'cuft': _text(cuft) if _positive(cuft) else '-',
        'status': '已同步', 'tone': 'blue',
    }


def _huaxing_schedule_customer(filename: str) -> str:
    basename = Path(filename.replace('\\', '/')).stem
    match = re.search(r'(?:^|年|[\s_-])(银辉|迪士尼)\s*排期', basename)
    if match:
        return match[1]
    # The customer slot in "2026-客户排期2026-7-25" is optional. A file
    # without that naming convention can still supply a complete size sheet.
    match = re.match(r'^(?:华兴[\s_-]*)?20\d{2}(?:年[\s_-]*|[\s_-]+)(.{1,60}?)(?:生产|周)?排期', basename)
    customer = match[1].strip(' _-') if match else ''
    if (customer in ('华兴', '工厂', '生产', '总', '周', '统一')
            or re.match(r'^\d{1,2}[.月/\s_-]+\d{1,2}', customer)
            or not re.search(r'[a-zA-Z\u4e00-\u9fff]', customer)):
        return '-'
    return customer


def _size_values(sheet, *, start=1, end=None, code_col=None):
    """Stream only size-sheet columns, preserving the filing code's display format."""
    if isinstance(sheet, xlrd.sheet.Sheet):
        for index in range(start - 1, min(sheet.nrows, end or sheet.nrows)):
            cells = sheet.row_slice(index, 0, 128)
            values = [c.value if c.ctype in (xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT) else None for c in cells]
            if code_col is not None and code_col < len(cells):
                fmt = sheet.book.format_map.get(sheet.book.xf_list[cells[code_col].xf_index].format_key)
                values[code_col] = _display_identifier(values[code_col], fmt.format_str if fmt else '')
            yield values
        return
    for cells in sheet.iter_rows(min_row=start, max_row=end, max_col=128):
        values = [None if c.data_type in ('b', 'd', 'e') else c.value for c in cells]
        if code_col is not None:
            values[code_col] = _display_identifier(values[code_col], cells[code_col].number_format)
        yield values


def _size_label(value) -> str:
    return re.sub(r'[()（）]', '', _norm(value)).replace('厘米', 'cm')


def _outer_cm_column(groups: list, labels: list) -> int | None:
    for i in range(len(labels) - 2):
        axes = labels[i:i + 3]
        if axes in (['外箱长cm', '外箱宽cm', '外箱高cm'], ['外箱lcm', '外箱wcm', '外箱hcm']):
            return i
        if _size_label(groups[i]) in ('外箱sizecm', '外箱尺寸cm', '外箱cm', '外箱规格cm'):
            if axes in (['l', 'w', 'h'], ['长', '宽', '高'], ['lcm', 'wcm', 'hcm'], ['长cm', '宽cm', '高cm']):
                return i
    return None


def huaxing_schedule_sizes(book, filename: str) -> list[dict] | None:
    """Use the same visible 尺码 sheet for both shipping upload endpoints."""
    legacy = isinstance(book, xlrd.book.Book)
    if legacy:
        sheet = next((s for s in book.sheets() if s.visibility == 0 and s.name.strip() == '尺码'), None)
    else:
        sheet = next((s for s in book.worksheets if s.sheet_state == 'visible' and s.title.strip() == '尺码'), None)
    if sheet is None:
        return None
    if not legacy:
        sheet.reset_dimensions()
    sizes = _huaxing_schedule_sizes(sheet, _huaxing_schedule_customer(filename))
    if sizes is None and not legacy:
        return _parse_carton_size_sheets([sheet])
    return sizes


def _huaxing_schedule_sizes(sheet, customer: str) -> list[dict] | None:
    head = list(_size_values(sheet, end=32))
    for header_row, fields in enumerate(head, 1):
        labels = [_size_label(field) for field in fields]
        groups = head[header_row - 2] if header_row > 1 else [None] * len(fields)
        cm = _outer_cm_column(groups, labels)
        if cm is None:
            continue
        # Vertically merged headings have a value only on the upper row.
        labels = [label or _size_label(groups[i]) for i, label in enumerate(labels)]
        if '货号' in labels and '装箱数' in labels:
            break
    else:
        return None

    code_col, count_col = labels.index('货号'), labels.index('装箱数')
    columns = {label: i for i, label in enumerate(labels) if label in (
        '中文名称', '产品名称', '产品英文描述', '客户', '客户名称', '毛重kg', '净重kg', 'cbm', 'cbft', 'cuft',
    )}
    title = (sheet.name if isinstance(sheet, xlrd.sheet.Sheet) else sheet.title).strip()
    result = {}
    for row in _size_values(sheet, start=header_row + 1, code_col=code_col):
        code = _text(row[code_col])
        if not code or code.lower() in ('合计', '小计', '总计', 'total', '-', '—'):
            continue
        count = row[count_col]
        centimeters = row[cm:cm + 3]
        if not _positive(count) or not float(count).is_integer() or not all(map(_positive, centimeters)):
            continue
        cartons = str(int(float(count)))
        values = {key: row[i] for key, i in columns.items()}
        name = _text(values.get('中文名称')) or _text(values.get('产品名称')) or _text(values.get('产品英文描述'))
        client = customer if customer != '-' else _text(values.get('客户')) or _text(values.get('客户名称')) or '-'
        gross, net = (_text(float(values[k])) if _positive(values.get(k)) else '-' for k in ('毛重kg', '净重kg'))
        volume = values.get('cbm')
        if not _positive(volume):
            length, width, height = map(float, centimeters)
            volume = round(length * width * height / 1_000_000, 12)
        cuft = values.get('cbft', values.get('cuft'))
        # Disney's original imports predate customer detection. Keep their
        # saved edits and deletion keys, while separating new customers.
        identity_customer = '-' if client == '迪士尼' else client
        identity = ['huaxing', title, identity_customer, code, cartons, *map(float, centimeters), gross, net]
        size_id = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        # Finished outer inches aren't the pre-allowance inputs used by the
        # mapping template. Let the existing cm-only conversion derive those.
        result.setdefault(size_id, _size_row(size_id, code, client, centimeters, volume, cuft,
                                             name=name, cartons=cartons, gross=gross, net=net))
    return list(result.values())


def _mapping_template_country_column(header, inch_start, cm_start) -> int | None:
    # Match only the two downloaded layouts. In the older A:S template P is
    # a display-only source, never the authority for the importing factory.
    labels = [_size_label(value) for value in header]
    if not (inch_start == 4 and cm_start == 10
            and labels[:2] == ['备案货号', '箱数'] and labels[2] in ('数量', '每箱个数')
            and labels[3] == '产品名称' and labels[7:10] == ['cuft', '每箱毛重kg', '每箱净重kg']
            and labels[13:15] == ['cbm体积', '玩具类别']):
        return None
    country_col = 16 if labels[15:16] == ['来源'] else 15
    return country_col if labels[country_col:country_col + 3] == ['国家', '客户', '备注'] else None


def _package_text(value):
    text = _text(value)
    package = re.fullmatch(r'(?:0\s*/\s*)?(\d+(?:\.\d+)?)', text)
    return f'{package[1]} 个' if package and _positive(package[1]) else text or '-'


def _mapping_template_row(values, title, country_col):
    code = _text(values[0])
    if not code or code.lower() in ('合计', '小计', '总计', 'total', '-', '—', '备案货号'):
        return None
    # A filing code is sufficient, just as in the manual editor. Never split
    # a code at a space or require digits when the name has its own column.
    cartons, package, name = _text(values[1]) or '-', _package_text(values[2]), _text(values[3])
    category = _text(values[14]) or '-'
    country, customer, note = (_text(value) or '-' for value in values[country_col:country_col + 3])
    gross, net = (_text(value) or '-' for value in values[8:10])
    inches = [value if _positive(value) else None for value in values[4:7]]
    centimeters = []
    # WPS/Excel need not save cached formula results. Reproduce only the
    # template's known conversions and keep explicit outer dimensions.
    for raw, saved, allowance in zip(inches, values[10:13], (0.25, 0.25, 0.5)):
        cm = saved if _positive(saved) else None
        if cm is None and raw is not None:
            cm = round((float(raw) + allowance) * 2.54, 12)
        centimeters.append(cm)
    volume, cuft = values[13], values[7]
    if not _positive(volume) and all(map(_positive, centimeters)):
        length, width, height = map(float, centimeters)
        volume = length * width * height / 1_000_000
    if not _positive(cuft) and _positive(volume):
        cuft = float(volume) * CUBIC_FEET_PER_CBM

    # Spreadsheet engines serialize the same cached float at different precisions.
    dimensions = [round(float(v), 12) if _positive(v) else None for v in (*inches, *centimeters, volume, cuft)]
    identity = ['mapping', title, code, name, customer, cartons, package, gross, net, category, country, *dimensions]
    key = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    row = _size_row(key, code, customer, centimeters, volume, cuft, name=name, inches=inches,
                    cartons=cartons, per_carton=package, gross=gross, net=net)
    row.update(category=category, country=country, note=note)
    # Older versions treated this particular template as a generic size sheet.
    old_code, old_name = _carton_size_identifier(code)
    if old_code and all(map(_positive, inches)):
        old = [title, old_code, old_name, package, *inches, *centimeters]
        row['legacySizeSpecId'] = sha256(json.dumps(old, default=str, ensure_ascii=False).encode()).hexdigest()
    return row


def _parse_carton_size_sheets(sheets) -> list[dict] | None:
    result = {}
    recognized = False
    for sheet in sheets:
        legacy = isinstance(sheet, xlrd.sheet.Sheet)
        visible = sheet.visibility == 0 if legacy else sheet.sheet_state == 'visible'
        if not visible:
            continue
        head = (list(_size_values(sheet, end=16)) if legacy else
                list(sheet.iter_rows(max_row=16, max_col=min(sheet.max_column or 48, 48), values_only=True)))
        for header_row, (header, subhead) in enumerate(zip(head, head[1:]), 1):
            layout = _carton_size_columns(header, subhead)
            if layout is not None:
                break
        else:
            continue

        columns, inch_start, cm_start = layout
        country_col = _mapping_template_country_column(header, inch_start, cm_start)
        if country_col is not None:
            recognized = True
            title = sheet.name if legacy else sheet.title
            for values in _size_values(sheet, start=header_row + 2, code_col=0):
                row = _mapping_template_row(values, title, country_col)
                if row:
                    result.setdefault(row['sizeSpecId'], row)
            continue
        if legacy:
            continue
        recognized = True
        last_column = max(len(header), cm_start + 3)
        cuft_col = next((i for i, value in enumerate(header) if _norm(value) == 'cuft'), None)
        for cells in sheet.iter_rows(min_row=header_row + 2, max_col=last_column):
            code_cell = cells[columns['code']]
            code, name = _carton_size_identifier(_text(_display_identifier(code_cell.value, code_cell.number_format)))
            if not code:
                continue
            inches = tuple(cell.value for cell in cells[inch_start:inch_start + 3])
            centimeters = tuple(cell.value for cell in cells[cm_start:cm_start + 3])
            if not all(_positive(value) for value in (*inches, *centimeters)):
                continue

            package_column = columns.get('perCarton', columns.get('quantity'))
            per_carton = _package_text(cells[package_column].value) if package_column is not None else '-'
            volume = cells[columns['volume']].value if 'volume' in columns else None
            cuft = cells[cuft_col].value if cuft_col is not None else None
            size_id = sha256(json.dumps([sheet.title, code, name, per_carton, *inches, *centimeters],
                                        default=str, ensure_ascii=False).encode()).hexdigest()
            result.setdefault(size_id, _size_row(size_id, code, sheet.title, centimeters, volume, cuft,
                                                 name=name, inches=inches, per_carton=per_carton))
    return list(result.values()) if recognized else None


def _customer_and_mode(mode: str) -> tuple[str, str]:
    text = _text(mode)
    if not text:
        return '-', '-'
    match = re.match(r'(.+?)(?:出)?(?:盐田|蛇口|香港|大铲湾|惠州|南沙|前海|虎门|赤湾|上海)', text)
    customer = '-'
    if match:
        customer = match.group(1).replace('出', '').strip() or '-'
    remainder = text[len(customer):].lstrip('出').strip() if customer != '-' else text
    return customer, remainder or text


def _port(mode: str) -> str:
    for port in ('大铲湾', '前海', '虎门', '南沙', '惠州', '香港', '蛇口', '盐田', '赤湾', '上海'):
        if port in _text(mode):
            return port
    return '-'


def export_rows(factory_id: str, rows: list[dict], label: str = '') -> tuple[str, bytes]:
    if label and not re.fullmatch(r'\d{4}(?:-\d{2}(?:-\d{2})?)?', label):
        raise HTTPException(422, '无效的导出日期')
    filename = f"货号映射_{factory_id}_{label or datetime.now().strftime('%Y-%m-%d')}.csv"
    headers = ['日期', '合同号', '备案货号', '货名', '数量', '类别', '毛重', '净重', 'CBM / 体积', 'CUFT', '客户', '港口', '来源', '状态', '备注']
    keys = ['date', 'contractNo', 'code', 'name', 'perCarton', 'category', 'gross', 'net', 'volume', 'cuft', 'customer', 'port', 'source', 'status', 'note']
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(key, '') for key in keys])
    content = output.getvalue().encode('utf-8-sig')
    return filename, content


def _huaxing_mapping_sizes(book, filename: str, selected: str) -> list[dict] | None:
    sizes = huaxing_schedule_sizes(book, filename)
    if sizes is not None:
        return sizes
    # Don't fall back to order lines when a size tab is hidden or malformed.
    # Explicitly named shipping registers remain separate valid sources.
    legacy = isinstance(book, xlrd.book.Book)
    names = book.sheet_names() if legacy else book.sheetnames
    has_tab = any(name.strip() == '尺码' for name in names)
    register = re.search(r'出货登记|出货表|货号映射|货号登记', selected)
    if (has_tab and not register) or ('排期' in filename and selected.strip() in ('接单表', '订单走货表')):
        other_sizes = None if legacy or has_tab else _parse_carton_size_sheets(book.worksheets)
        if other_sizes is not None:
            return other_sizes
        raise HTTPException(422, '请核对华兴排期的「尺码」页是否可见，并包含货号、装箱数和外箱厘米长宽高。')
    return None


def parse_code_mapping_workbook(raw: bytes, filename: str, *, factory_id: str = '') -> list[dict]:
    suffix = filename.lower().rsplit('.', 1)[-1]
    try:
        if suffix == 'xls':
            book = xlrd.open_workbook(file_contents=raw, formatting_info=True)
            current_year = str(datetime.now().year)
            sheet = next((item for item in book.sheets() if current_year in item.name and '出货' in item.name), None)
            if sheet is None:
                sheet = next((item for item in book.sheets() if '货号' in item.name or '出货' in item.name), book.sheet_by_index(0))
            if factory_id == 'huaxing':
                sizes = _huaxing_mapping_sizes(book, filename, sheet.name)
                if sizes is not None:
                    return sizes
            rows = [sheet.row_values(r) for r in range(sheet.nrows)]

            def filing_value(r, c):
                cell = sheet.cell(r, c)
                fmt = book.format_map.get(book.xf_list[cell.xf_index].format_key)
                return _display_identifier(cell.value, fmt.format_str if fmt else '')

        elif suffix in ('xlsx', 'xlsm'):
            book = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True, keep_links=False)
            try:
                current_year = str(datetime.now().year)
                sheet = next((item for item in book.worksheets if current_year in item.title and '出货' in item.title), None)
                if sheet is None:
                    sheet = next((item for item in book.worksheets if '货号' in item.title or '出货' in item.title), book.worksheets[0])
                if factory_id == 'huaxing':
                    sizes = _huaxing_mapping_sizes(book, filename, sheet.title)
                    if sizes is not None:
                        return sizes
                rows = []
                code_column = None
                for cells in sheet.iter_rows():
                    if code_column is None and len(rows) == 15:
                        break
                    values = [cell.value for cell in cells]
                    if code_column is not None and code_column < len(cells):
                        cell = cells[code_column]
                        values[code_column] = _display_identifier(cell.value, cell.number_format)
                    elif code_column is None and len(rows) < 15:
                        header = _header_map(values)
                        if 'code' in header and ('contract' in header or 'date' in header):
                            code_column = header['code']
                    rows.append(values)
                if code_column is None:
                    carton_sizes = _parse_carton_size_sheets(book.worksheets)
                    if carton_sizes is not None:
                        return carton_sizes
            finally:
                book.close()
        else:
            raise HTTPException(422, '请上传 Excel 文件（.xlsx / .xls）')
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001
        raise HTTPException(422, f'Excel 读取失败：{type(error).__name__}') from error

    columns: dict[str, int] = {}
    start = -1
    for index, row in enumerate(rows[:15]):
        found = _header_map(row)
        if 'code' in found and ('contract' in found or 'date' in found):
            columns = found
            start = index
            break
    if start < 0:
        if suffix == 'xls':
            template = _parse_carton_size_sheets(book.sheets())
            if template is not None:
                return template
        raise HTTPException(422, '未找到货号/合同号表头')

    def value(row: list, field: str) -> str:
        index = columns.get(field)
        return _text(row[index]) if index is not None and index < len(row) else ''

    def num(row: list, field: str) -> float | None:
        index = columns.get(field)
        return _number(row[index]) if index is not None and index < len(row) else None

    def carton_weight(row: list, cartons: float | None, each_key: str, total_key: str) -> str:
        kg = num(row, each_key)
        if kg is None and cartons and cartons > 0:
            total = num(row, total_key)
            kg = total / cartons if total is not None else None
        return f'{kg:.3f}' if kg is not None else '-'

    result: list[dict] = []
    for r, row in enumerate(rows[start + 1:], start + 1):
        code = _text(filing_value(r, columns['code'])) if suffix == 'xls' else value(row, 'code')
        if not code:
            continue
        mode = value(row, 'mode')
        customer = value(row, 'customer') or _customer_and_mode(mode)[0]
        if customer == '-':
            customer = _customer_and_mode(mode)[0]
        quantity = num(row, 'quantity')
        cartons = num(row, 'cartons')
        per_carton = num(row, 'perCarton')
        if per_carton is None and quantity and cartons:
            per_carton = quantity / cartons
        result.append({
            'date': _day(value(row, 'date')),
            'contractNo': value(row, 'contract'),
            'code': code,
            'name': value(row, 'name') or '-',
            'quantity': str(int(quantity)) if quantity is not None and quantity.is_integer() else (str(quantity) if quantity is not None else '-'),
            'cartons': str(int(cartons)) if cartons is not None and cartons.is_integer() else (str(cartons) if cartons is not None else '-'),
            'perCarton': f'{round(per_carton, 2)} 个' if per_carton else '-',
            'category': value(row, 'category') or '塑胶',
            'note': value(row, 'note') or '-',
            'gross': carton_weight(row, cartons, 'grossEach', 'gross'),
            'net': carton_weight(row, cartons, 'netEach', 'net'),
            'volume': f'{num(row, "volume"):.3f}' if num(row, 'volume') is not None else '-',
            'source': '导入',
            'country': value(row, 'country') or '-',
            'customer': customer,
            'transport': value(row, 'transport') or '-',
            'containerMode': '柜' if '柜' in mode else ('T车' if '车' in mode else '-'),
            'trip': value(row, 'trip') or '-',
            'containerType': value(row, 'containerType') or '-',
            'plate': value(row, 'plate') or '-',
            'containerNo': value(row, 'containerNo') or '-',
            'sealNo': value(row, 'sealNo') or '-',
            'port': value(row, 'port') or _port(mode),
            'mode': _customer_and_mode(mode)[1] or mode or '-',
            'po': value(row, 'po') or '-',
            'status': '已同步',
            'tone': 'blue',
        })
    return result
