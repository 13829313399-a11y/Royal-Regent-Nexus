"""Keep ITEM formula results readable by the non-calculating warehouse reader.

openpyxl writes the formula but clears its <v>. Never copy a result just by
row number: generated schedules may insert, move, correct or cancel rows.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from math import ceil, isfinite
import operator
import posixpath
import re
from zipfile import ZipFile

from lxml import etree as ET
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.utils.cell import range_boundaries
from openpyxl.utils.datetime import to_excel

from .order_workbook_compat import DOC_REL, MAIN, NS, _xml

# The headers can move between customer templates. Do not populate unrelated
# financial, approval or production formulas, even on a recognised ITEM sheet.
FIELDS = {'合同号', 'contractno', 'soreference', 'po', '客户po', '产品编号', '出货货号',
          '订单类型', '生产单号', '数量', '數量', '装箱', '箱数', '验货日期', '客要求走货期',
          '备注', '拆单来源', '客名', '产品中文名称'}
REF = re.compile(r"(?:(?:'((?:[^']|'')+)'|([^' !]+))!)?(\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6}(?::\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6})?)")
PURE = {'IF', 'IFERROR', 'IFNA', 'LEN', 'AND', 'OR', 'ABS', 'ROUND', 'ROUNDUP', 'ROUNDDOWN',
        'CEILING', 'INT', 'SUM', 'MIN', 'MAX', 'INDEX', 'MATCH', 'VLOOKUP', 'COUNTIF',
        'SUMIF', 'TEXT', 'LEFT', 'RIGHT', 'MID', 'TRIM', 'CONCATENATE', 'DATE'}
OPS = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv}


def _targets(workbook):
    for sheet in workbook.worksheets:
        if 'item' not in sheet.title.casefold():
            continue
        headers = defaultdict(set)
        for (row, col), cell in sheet._cells.items():
            if row <= 20 and re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', str(cell.value).lower()) in FIELDS:
                headers[row].add(col)
        if headers:
            header = max(headers, key=lambda r: len(headers[r]))
            for (row, col), cell in sheet._cells.items():
                if row > header and col in headers[header] and cell.data_type == 'f' and isinstance(cell.value, str):
                    yield sheet, cell


def _references(sheet, ref):
    match = REF.fullmatch(ref)
    if not match:
        raise ValueError  # Includes external links, names and whole columns.
    name = match[1].replace("''", "'") if match[1] else match[2] or sheet.title
    target = sheet.parent[name]
    if not hasattr(target, '_cells'):
        raise ValueError
    left, top, right, bottom = range_boundaries(match[3])
    if not (left <= right <= 16384 and top <= bottom <= 1048576) or (right - left + 1)*(bottom - top + 1) > 256:
        raise ValueError
    for row in range(top, bottom + 1):
        for col in range(left, right + 1):
            yield target, (row, col)


def _sumif_pairs(sheet, tokens):
    """SUMIF expands the sum range from its top left to the criteria shape."""
    if (len(tokens) >= 5 and tokens[1].subtype == 'RANGE' and tokens[2].value == ','
            and tokens[3].type == 'OPERAND' and tokens[4].value == ')'):
        # Two-argument SUMIF sums the explicit criteria range itself.
        return
    if (len(tokens) < 7 or tokens[1].subtype != 'RANGE' or tokens[2].value != ','
            or tokens[3].type != 'OPERAND' or tokens[4].value != ','
            or tokens[5].subtype != 'RANGE' or tokens[6].value != ')'):
        raise ValueError
    criteria = list(_references(sheet, tokens[1].value))
    top, left = criteria[0][1]
    target, (start_row, start_col) = next(_references(sheet, tokens[5].value))
    for ws, (row, col) in criteria:
        address = start_row + row - top, start_col + col - left
        if address[0] > 1048576 or address[1] > 16384:
            raise ValueError
        yield (ws, (row, col)), (target, address)


def _inputs(sheet, cell):
    """Bounded proof of unchanged formula, location and transitive inputs."""
    values, active = {}, set()

    def visit(ws, point):
        key = ws.title, point
        if key in active or len(active) > 12 or len(values) >= 256:
            raise ValueError
        if key in values:
            return
        current = ws._cells.get(point)
        if current is None or current.value is None:
            values[key] = None
            return
        values[key] = current.data_type, current.value, current.number_format
        if current.data_type != 'f':
            return
        if not isinstance(current.value, str) or len(current.value) > 1024:
            raise ValueError
        active.add(key)
        tokens = [t for t in Tokenizer(current.value).items if t.type != 'WHITE-SPACE']
        for index, token in enumerate(tokens):
            if token.type == 'FUNC' and token.subtype == 'OPEN':
                name = token.value[:-1].upper()
                if name not in PURE:
                    raise ValueError
                if name == 'SUMIF':
                    for _, (target, address) in _sumif_pairs(ws, tokens[index:]):
                        visit(target, address)
            if token.type == 'OPERAND' and token.subtype == 'RANGE':
                for target, address in _references(ws, token.value):
                    visit(target, address)
        active.remove(key)

    visit(sheet, (cell.row, cell.column))
    return values


def original_results(workbook, content):
    """Read existing scalar caches only from the current upload, before edits."""
    targets = defaultdict(dict)
    for sheet, cell in _targets(workbook):
        targets[sheet.title][cell.coordinate] = cell
    if not targets:
        return {}
    if not content.startswith(b'PK'):
        from .customer_order_buzzbee import _decrypt_schedule
        content, _ = _decrypt_schedule(content)
    saved = {}
    # Bound retained snapshots across the entire upload, including overlapping
    # lookup ranges. Direct links and arithmetic don't need a snapshot at all.
    remaining = 200_000
    with ZipFile(BytesIO(content)) as archive:
        workbook_xml = _xml(archive.read('xl/workbook.xml'))
        paths = {r.get('Id'): r.get('Target') for r in _xml(archive.read('xl/_rels/workbook.xml.rels'))
                 if r.get('TargetMode') != 'External' and r.get('Type', '').endswith('/worksheet')}
        for tab in workbook_xml.findall('m:sheets/m:sheet', NS):
            title = tab.get('name')
            part = paths.get(tab.get(f'{{{DOC_REL}}}id'))
            if title not in targets or not part:
                continue
            path = posixpath.normpath(posixpath.join('xl', part)).lstrip('/')
            if path not in archive.namelist():
                continue
            with archive.open(path) as stream:
                for _, row in ET.iterparse(stream, tag=f'{{{MAIN}}}row', resolve_entities=False, no_network=True):
                    for node in row.findall('m:c', NS):
                        cell = targets[title].get(node.get('r'))
                        if cell is None or node.find('m:f', NS) is None:
                            continue
                        raw, kind = node.findtext('m:v', None, NS), node.get('t', 'n')
                        if not raw or kind not in ('str', 'n'):
                            continue
                        # Keep the original cell object as the warning target even
                        # if a writer later moves it. Never rely on its old address.
                        saved[cell] = None
                        if remaining < 0:
                            continue
                        try:
                            _value(workbook[title], cell)
                        except (KeyError, ValueError, TokenizerError, IndexError):
                            pass
                        except ArithmeticError:
                            continue
                        else:
                            continue
                        try:
                            if kind == 'n' and not isfinite(float(raw)):
                                continue
                            inputs = _inputs(workbook[title], cell)
                        except (ValueError, KeyError, TokenizerError, IndexError, OverflowError):
                            continue
                        remaining -= len(inputs)
                        if remaining >= 0:
                            saved[cell] = cell.coordinate, inputs, (kind, raw)
                    row.clear()
    return saved


def _value(sheet, cell, depth=0, seen=None):
    """Exact links and simple numeric operations use the new workbook values."""
    if cell is None or cell.value is None or depth > 10 or cell.data_type in ('e', 'b'):
        raise ValueError
    value = cell.value
    if cell.data_type != 'f':
        return to_excel(value, sheet.parent.epoch) if isinstance(value, date) else value
    if not isinstance(value, str) or len(value) > 180:
        raise ValueError
    if seen is None:
        seen = {}
    if cell in seen:
        if seen[cell] is None:
            raise ValueError
        return seen[cell]
    if len(seen) >= 64:
        raise ValueError
    seen[cell] = None
    tokens = [t for t in Tokenizer(value).items if t.type != 'WHITE-SPACE']

    def operand(token):
        if token.type == 'OPERAND' and token.subtype == 'NUMBER':
            return float(token.value)
        if token.type == 'OPERAND' and token.subtype == 'RANGE':
            (ws, point), = _references(sheet, token.value)
            return _value(ws, ws._cells.get(point), depth + 1, seen)
        raise ValueError

    if len(tokens) == 1:
        seen[cell] = operand(tokens[0])
        return seen[cell]
    if (len(tokens) == 5 and tokens[0].value.upper() == 'TEXT(' and tokens[2].value == ','
            and re.fullmatch('"0{1,64}"', tokens[3].value) and tokens[4].value == ')'):
        # Only unambiguous non-negative integer identifiers within Excel precision.
        number = operand(tokens[1])
        if isinstance(number, float) and number.is_integer():
            number = int(number)
        if not re.fullmatch('[0-9]{1,15}', str(number)):
            raise ValueError
        seen[cell] = str(int(number)).zfill(len(tokens[3].value) - 2)
        return seen[cell]
    if (len(tokens) == 7 and tokens[0].value.upper() == 'SUMIF(' and tokens[4].value == ','
            and re.fullmatch(r'"[A-Za-z\u4e00-\u9fff]+"', tokens[3].value)):
        # Exact text criteria only. Never approximate Excel wildcard/operator rules.
        criterion = tokens[3].value[1:-1].lower()
        total = 0
        for (ws, key), (target, address) in _sumif_pairs(sheet, tokens):
            test = ws._cells.get(key)
            if test is None or test.value is None:
                continue
            flag = _value(ws, test, depth + 1, seen)
            if not isinstance(flag, str) or not re.fullmatch(r'[\x00-\x7f\u4e00-\u9fff]*', flag):
                raise ValueError
            if flag.lower() == criterion:
                source = target._cells.get(address)
                if source is None or source.value is None:
                    continue
                amount = _value(target, source, depth + 1, seen)
                if type(amount) not in (float, int) or not isfinite(amount):
                    raise ValueError
                total += amount
        seen[cell] = total
        return total
    ceiling = (len(tokens) == 7 and tokens[0].value.upper() == 'CEILING('
               and [t.value for t in tokens[4:]] == [',', '1', ')'])
    if ceiling:
        tokens = tokens[1:4]
    if len(tokens) != 3 or tokens[1].value not in OPS:
        raise ValueError
    left, right = operand(tokens[0]), operand(tokens[2])
    if not all(type(n) in (int, float, Decimal) for n in (left, right)):
        raise ValueError
    number = OPS[tokens[1].value](float(left), float(right))
    if ceiling and number < 0:
        raise ValueError
    seen[cell] = ceil(number) if ceiling else number
    return seen[cell]


def _result(sheet, cell, previous):
    try:
        value = _value(sheet, cell)
    except ArithmeticError:
        return None
    except (ValueError, KeyError, IndexError, TokenizerError):
        if previous and previous[0] == cell.coordinate:
            if all(_signature(sheet.parent, key) == before for key, before in previous[1].items()):
                return previous[2]
        return None
    if isinstance(value, str):
        return 'str', value
    if isinstance(value, (int, float, Decimal)) and isfinite(value):
        return 'n', str(value)
    return None


def save_schedule(workbook, saved, warnings=None):
    stream = BytesIO()
    workbook.save(stream)
    results = defaultdict(dict)
    unresolved = []
    for sheet, cell in _targets(workbook):
        result = _result(sheet, cell, saved.get(cell))
        if result is not None:
            results[sheet.path.lstrip('/')][cell.coordinate] = result
        elif cell in saved:
            unresolved.append(f'{sheet.title}!{cell.coordinate}')
    if unresolved and warnings is not None:
        warnings.append(f'排期中有 {len(unresolved)} 处公式结果需在 Excel 重新计算后核对，'
                        f'纸箱仓可能读到空值。请核对 {"、".join(unresolved[:5])} 等位置。')
    if not results:
        return stream.getvalue()
    output = BytesIO()
    with ZipFile(stream) as source, ZipFile(output, 'w') as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename in results:
                cells = results[info.filename]
                root = _xml(data)
                for node in root.iter(f'{{{MAIN}}}c'):
                    entry = cells.get(node.get('r'))
                    cached = node.find('m:v', NS)
                    if entry and cached is not None and node.find('m:f', NS) is not None:
                        node.set('t', entry[0])
                        cached.text = entry[1]
                data = ET.tostring(root, encoding='UTF-8')
            target.writestr(info, data)
    return output.getvalue()


def _signature(workbook, key):
    title, point = key
    if title not in workbook.sheetnames:
        return False
    cell = workbook[title]._cells.get(point)
    if cell is None or cell.value is None:
        return None
    return cell.data_type, cell.value, cell.number_format
