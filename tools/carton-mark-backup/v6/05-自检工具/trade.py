"""只读两种已核字段结构。提取、交叉核对，不执行来稿程序，不向磁盘写入。"""
import hashlib
import io
import re
import struct
import zipfile
from pathlib import Path

import olefile
import openpyxl
import xlrd


TJ_LOGO = '5dc87be4d375f9918bf7d45d14020c6ec4eba30d0bc105cd0b65cfbbe03d4987'
TJ_GUIDE = '39b0c2b05587bfaeba01d9595ed9d2ffca4c266e71ebbdf3e119912073afe978'
ZU_LOGO = '3a36c4caac9001f96f2eb0d18c1fe6b743c1e3a97ba223d23523caf1c93f3b84'
ZU_GUIDE = '7055aecd635eba8e11d96c3bda1077c54855ddb801a4568279f5d9468db0456f'
# 仅对有明确反证的这一份旧原表、这一单阻断，不从旧单取任何印字。
CONFLICT = ('aa5034b26e40ab3cdf17766757e284b2fc8a41f6eef398a8c36416ce93e92aac', '5e730455bbc870a7bf7d3ba8ca411a2026a9cd61522125cd74e12d37f7289cd1')
CONFLICT_NOTE = '此原表和历史稿中有不一致，先查有效版本，请提供核定后的整单。'
TEMPLATE = 'FORMAT B 模板'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def code(value, label):
    check(type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*', value)
          and value.upper() not in {'TBD', 'N/A', 'UNKNOWN', 'NULL', 'NONE'}
          and not value.upper().startswith(('DEMO-', 'EXAMPLE-')), '请核实' + label + '，不得使用示例或占位。')
    return value


def _tj_text(cell):
    value = cell.value
    label = cell.parent.title + '!' + cell.coordinate
    if value is None:
        return ''
    if type(value) is int:
        fmt = cell.number_format
        check(0 <= value < 10**15 and (fmt in ('General', '@') or re.fullmatch(r'0{1,32}', fmt)),
              label + ' 数值过长或显示格式不明，先查原表。')
        return str(value).zfill(len(fmt) if fmt.startswith('0') else 1)
    check(type(value) is str and cell.data_type == 's', label + ' 并非普通文字或整数，先查公式与显示值。')
    return value.strip()


def _tj_count(cell):
    text = _tj_text(cell)
    check(re.fullmatch('[1-9][0-9]*', text), cell.parent.title + '!' + cell.coordinate + ' 应为正整数，请核分配和尾箱。')
    return int(text)


def _tj_centers(t, cache):
    expected = {
        'B1': 'FORMAT B Shipping Mark',
        'A3': '箱唛四面要印GROUPX LOGO（黑色色带，GROUPX logo是镂空的），居中，新LOGO图片如右所示：',
        'A4': 'LOGO尺寸可以根据实际的箱子大小和箱唛内容适当调整,无需印刷边框',
        'E6': 'Main Mark正唛1+Side mark侧唛1',
        'A7': '5个DC对应的每个DC地址箱唛都不一样，以下每个DC黄色部分请按sheet1的箱唛资料分别填入对应的内容和数量'
    }
    labels = {
        'C0': 'From:', 'C1': 'PO#:', 'E1': '填入Customer PO NO.', 'C2': 'Dept:',
        'C4': 'Vendor style', 'E4': 'Size / Size Ratio', 'F4': 'Color', 'H4': 'Total Units',
        'C5': '填入item no.', 'H5': ('填入Case Pack', '填入装箱率'),
        'C7': 'Store Ready:', 'F7': 'Carton #:', 'G7': 'of', 'H7': '填入对应DC总箱数',
        'C8': 'Preticketed:', 'F8': 'Country of Origin:'
    }
    centers, locations, variable = {}, {}, set()
    for r in (11, 26, 41, 56, 71):
        def at(col, offset=0):
            key = col + str(r + offset)
            variable.add(key)
            return _tj_text(t[key])

        for key, value in labels.items():
            expected[key[0] + str(r + int(key[1]))] = value
        dc = at('A')
        check(re.fullmatch('DC#[0-9]{3}', dc), f'请核对 {TEMPLATE}!A{r} 的配送中心编号。')
        dc = dc.replace('#', '')
        check(dc not in centers, f'{TEMPLATE} 中 {dc} 有多个地址区段。')
        recipient = at('H')
        check(recipient == 'To:Format B Distribution Center #' + dc[2:], f'{dc} 收件名称与区段不符。')
        address = at('H', 1).splitlines()
        check(len(address) == 3 and all(s == s.strip() and s.isascii() and s.isprintable() and s for s in address),
              f'{dc} 的地址并非完整三行英文，请按本单重新排。')
        ticket_key = 'E' + str(r + 8)
        if t[ticket_key].data_type == 'f':
            variable.add(ticket_key)
            check(r != 11 and t[ticket_key].value == '=E19' and cache[ticket_key].value == t['E19'].value,
                  ticket_key + ' 的 Preticketed 公式或缓存不符，先核对。')
            ticket = _tj_text(t['E19'])
        else:
            ticket = at('E', 8)
        center = dict(sender=at('D'), prefix=at('D', 1), dept=at('D', 2), to=[recipient, *address],
                      ready=at('E', 7), ticket=ticket, country=at('H', 8))
        check(re.fullmatch('[0-9]+-', center['prefix']) and center['sender'] and center['dept'] and center['country']
              and center['ready'] in ('YES', 'NO') and ticket in ('YES', 'NO'), dc + ' 前缀、发件人、部门或印字异常。')
        centers[dc] = center
        locations[dc] = f'A{r}:H{r+8}'
    for key, want in expected.items():
        check(_tj_text(t[key]) in (want if isinstance(want, tuple) else (want,)),
              f'{TEMPLATE}!{key} 要求或印字已变，请按原表重核。')
    for row in t:
        for c in row:
            check(c.value is None or c.coordinate in expected or c.coordinate in variable,
                  f'{TEMPLATE}!{c.coordinate} 有新增内容，需按本单另核。')
    check(len({v['prefix'] for v in centers.values()}) == len(centers), '多个配送中心共用前缀，请核对有无错仓。')
    check(len({tuple(v['to'][1:]) for v in centers.values()}) == len(centers), '多个中心地址相同，请核实。')
    return centers, locations


def _tj(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        check(len(names) == len(set(names)) and sum(p.file_size for p in z.infolist()) <= 32 * 1024**2,
              '工作簿结构异常或已超出此五仓模板的读取范围。')
        check(not any(n.lower().startswith(('xl/vba', 'xl/externallinks/', 'xl/embeddings/')) for n in names),
              '工作簿含宏、外链或嵌入附件，需单独核查。')
    book = openpyxl.load_workbook(io.BytesIO(raw), keep_links=False)
    check(book.sheetnames in (['Sheet1', 'Marshalls 模板', TEMPLATE], ['Sheet1', TEMPLATE]),
          '仅识别 Sheet1 与 FORMAT B 模板，另可含原版 Marshalls 模板。')
    cache = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, keep_links=False)
    s, t = book['Sheet1'], book[TEMPLATE]
    check(s.max_column == 14 and s.max_row <= 10000 and t.max_row <= 80 and t.max_column <= 10,
          '数据区或地址模板结构已变，请查是否增加了货号、配送中心或说明。')
    for ws in (s, t):
        check(ws.sheet_state == 'visible' and not any(d.hidden for d in ws.row_dimensions.values())
              and not any(d.hidden for d in ws.column_dimensions.values()), ws.title + ' 有隐藏内容，需核实范围。')
        check(not any(c.comment or c.hyperlink for row in ws for c in row), ws.title + ' 有批注或链接，先核实是否影响印字。')
    check(not s._images and len(t._images) == 2 and {sha(img._data()) for img in t._images} == {TJ_LOGO, TJ_GUIDE},
          'FORMAT B 的原标识或位置示例有变化，先查实际图形与印法。')
    centers, locations = _tj_centers(t, cache[TEMPLATE])
    heads = ['PO NO.', 'Customer PO NO.', 'Factory', 'ITEM NO.', 'QTY', 'Case Pack', 'TOTAL CARTON', 'Cargo Ready Date']
    rows, seen, other = [], set(), set()
    dc_cols = {}
    for row in s:
        r = row[0].row
        if all(c.value is None for c in row):
            continue
        if row[9].value == '每个DC的总箱数' and sum(c.value is not None for c in row) == 1:
            dc_cols = {}
            continue
        if row[1].value == 'PO NO.':
            check(row[0].value is None and [_tj_text(c) for c in row[1:9]] == heads, f'Sheet1 第{r}行表头有变。')
            dc_cols = {}
            for c in row[9:]:
                label = _tj_text(c)
                check(re.fullmatch('DC#[0-9]{3}', label) and label.replace('#', '') not in dc_cols,
                      f'Sheet1!{c.coordinate} 的 DC 编号重复或无效。')
                dc_cols[label.replace('#', '')] = c.column
            continue
        brand = _tj_text(row[0])
        check(brand in ('Marshalls', 'FORMAT B') and dc_cols, f'Sheet1 第{r}行缺少明确的客户或表头。')
        order = code(_tj_text(row[1]), 'Sheet1!B' + str(r))
        check(re.fullmatch('[0-9]{10}', order), f'Sheet1!B{r} 非本版十位采购单号。')
        if brand == 'Marshalls':
            check(set(dc_cols).isdisjoint(centers), f'Sheet1 第{r}行客户和 DC 表头不符。')
            other.add(order)
            continue
        check(set(dc_cols) == set(centers), f'Sheet1 第{r}行与 FORMAT B 模板的 DC 编号未一一匹配。')
        item = code(_tj_text(row[4]), 'Sheet1!E' + str(r))
        po = code(_tj_text(row[2]), 'Sheet1!C' + str(r))
        check((order, item) not in seen, f'{order} 货号 {item} 重复，请确认是否分版。')
        seen.add((order, item))
        units, pack, cartons = [_tj_count(c) for c in row[5:8]]
        allocations, cells = {}, {}
        for dc, column in dc_cols.items():
            c = row[column-1]
            if c.value is None or _tj_text(c) == '0':
                continue
            allocations[dc] = _tj_count(c)
            cells[dc] = c.coordinate
        check(sum(allocations.values()) == cartons and cartons * pack == units,
              f'Sheet1 第{r}行分仓、总箱、装量和件数不符，先查尾箱或更正。')
        rows.append(dict(order=order, item=item, customer_po=po, factory=_tj_text(row[3]), row=r, cells=cells,
                         total_units=units, pack=pack, total_cartons=cartons, allocations=allocations))
    orders = list(dict.fromkeys(j['order'] for j in rows))
    check(orders and other.isdisjoint(orders), '未找到 FORMAT B 订单或与其他客户共用单号，先核实范围。')
    notes = ['仅列 FORMAT B，其他客户不在此版范围。按采购单号取齐全部货号，再按 DC 编号取区段。']
    if (sha(raw), CONFLICT[1]) == CONFLICT:
        notes.append(CONFLICT_NOTE)
    return dict(customer='FORMATB', orders=orders, rows=rows, centers=centers, locations=locations, notes=notes)


def _zu_art(raw):
    with olefile.OleFileIO(io.BytesIO(raw)) as ole:
        check(all(len(p) == 1 and p[0] in ('Workbook', '\x05SummaryInformation', '\x05DocumentSummaryInformation')
                  for p in ole.listdir()), '工作簿含其他流或附件，请先核查。')
        stream = ole.openstream('Workbook').read()
    chunks, pos, inside, objects = [], 0, False, 0
    while pos + 4 <= len(stream):
        typ, n = struct.unpack_from('<HH', stream, pos)
        if typ == n == 0:
            break
        rec = stream[pos+4:pos+4+n]
        check(len(rec) == n, '原件记录损坏。')
        if typ == 6:  # BIFF8 单格公式。仅接收已核模板的 D22 = D9，并另核显示值。
            check(len(rec) == 27 and struct.unpack_from('<HH', rec) == (21, 3)
                  and rec[20:] == bytes.fromhex('050044080003c0'), '出现未核实的公式，先查实际引用。')
        if typ == 0x5D:
            objects += 1
        inside = typ == 0xEB or (inside and typ == 0x3C)
        if inside:
            chunks.append(rec)
        pos += 4 + n
    payload = b''.join(chunks)
    digests = []
    for marker in re.finditer(b'\x89PNG\r\n\x1a\n', payload):
        end = payload.find(b'IEND\xaeB\x60\x82', marker.start())
        check(end >= 0, '原件图形不完整。')
        digests.append(sha(payload[marker.start():end+8]))
    check(objects == 3 and sorted(digests) == sorted([ZU_LOGO, ZU_GUIDE]),
          'FORMATC 标识或位置示意有变化，请先核实图形。')


def _zu(raw, stem):
    _zu_art(raw)
    book = xlrd.open_workbook(file_contents=raw, formatting_info=True)
    check(book.sheet_names() == ['Shipping mark'], '只读取单表 Shipping mark 的 FORMATC 来稿。')
    s = book.sheet_by_index(0)
    check(not s.visibility and not s.cell_note_map and not any(v.hidden for v in s.rowinfo_map.values())
          and not any(v.hidden for v in s.colinfo_map.values()), '含隐藏内容或批注，先核对。')
    check(32 <= s.nrows <= 60 and 5 <= s.ncols <= 20, 'Shipping mark 区域有变化，请先核对。')
    data = {}
    for r in range(s.nrows):
        for c in range(s.ncols):
            a = s.cell(r, c)
            if a.ctype in (xlrd.XL_CELL_BLANK, xlrd.XL_CELL_EMPTY):
                continue
            key = xlrd.cellname(r, c)
            if a.ctype == xlrd.XL_CELL_NUMBER and key in ('E12', 'E25'):
                fmt = book.format_map[book.xf_list[a.xf_index].format_key].format_str
                check(a.value.is_integer() and fmt in ('General', '0', '@'), key + ' 件数需核实。')
                data[key] = str(int(a.value))
            else:
                check(a.ctype == xlrd.XL_CELL_TEXT, key + ' 含待核的值或错误。')
                data[key] = a.value.strip()
    fixed = {'C1': 'shipping mark', 'D5': 'FRONT MARK:', 'D18': 'SIDE MARK:',
             'C32': 'Remark：Require suppliers to enlarge the GROUPX logo as big as possible'}
    for key, want in fixed.items():
        check(data.pop(key, '') == want, 'Shipping mark!' + key + ' 标题或要求变化，请重查。')
    def face(offset):
        def take(col, row):
            return data.pop(col + str(row + offset), '')
        check(take('D', 8) == 'FORMATC INC.', '正侧唛抬头不匹配。')
        result = {}
        for n, label, field in [(9, 'PO NUMBER:', 'customer_po'), (10, 'FORMATC ITEM NO.:', 'customer_item'),
                                (11, 'ITEM DESCRIPTION:', 'description'), (14, 'COUNTRY OF ORIGIN:', 'origin')]:
            line = take('D', n)
            value = line.removeprefix(label).strip()
            check(line.startswith(label) and value and value.isascii() and value.isprintable(),
                  f'Shipping mark!D{n+offset} 缺少完整英文内容。')
            result[field] = code(value, field) if field.startswith('customer_') else value
        quantity = take('D', 12) + ' ' + take('E', 12)
        cartons = take('D', 13) + ' ' + take('E', 13)
        pack = re.fullmatch(r'QUANTITY *: *(?:([1-9][0-9]*) *(?:PCS)?)? *', quantity)
        count = re.fullmatch(r'CTN QTY: */ *([1-9][0-9]*)? *CTNS *', cartons)
        check(pack and count, f'请核实第 {12+offset}、{13+offset} 行装量、空序号或总箱数。')
        result.update(pack=int(pack[1]) if pack[1] else None, total_cartons=int(count[1]) if count[1] else None)
        return result
    first = face(0)
    check(first == face(13), '正侧唛的客户、货号、印字或数量不同，不能按同文排。')
    check(not data, '原表另有内容，请查 ' + '、'.join(data))
    candidates = list(dict.fromkeys(re.findall(r'(?<![0-9])[0-9]{10}(?![0-9])', stem)))
    check(len(candidates) <= 1, '文件名有多个采购单号，须先分清范围。')
    first.update(order=candidates[0] if candidates else None, cells='D8:E14 / D21:E27')
    notes = ['采购单号仅按文件名提示，须按同单资料核实工厂货号、数量、正侧各两面及总件数。']
    if not first['pack'] or not first['total_cartons']:
        notes.append('客户表未给齐每箱件数和总箱数，先查同单补充，不能用历史成品回填。')
    return dict(customer='FORMATC', orders=candidates, rows=[first], notes=notes)


def inspect(src: Path) -> dict:
    raw = src.read_bytes()
    try:
        ext = src.suffix.lower()
        check(ext in ('.xls', '.xlsx'), '仅适配 FORMATC .xls 和 FORMAT B .xlsx。')
        result = _tj(raw) if ext == '.xlsx' else _zu(raw, src.stem)
        return dict(result, sha256=sha(raw))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('无法按英文或分仓模板读取，请核实原件、格式、图片和工作表。') from exc


def jobs(src: Path, order: str, extra: dict) -> list[dict]:
    """调用前由上层核实适用性、图形、印次和本单补充。无确认时只用 inspect。"""
    doc = inspect(src)
    check(type(order) is str and re.fullmatch('[0-9]{10}', order) and type(extra) is dict,
          '请明确十位采购单号和同单依据。')
    check(not doc['orders'] or order in doc['orders'], '本表找不到指定订单，请核对单号、客户和范围。')
    check((doc['sha256'], sha(str(order).encode())) != CONFLICT, CONFLICT_NOTE)
    common = dict(customer=doc['customer'], id=order, sample_only=False, marks_checked=True,
                  wall=None, certificate='本单未要求', order_mm=None, outside_mm=None, order_source=None)
    source = src.name + ' SHA256 ' + doc['sha256'] + ' '
    if doc['customer'] == 'FORMATB':
        check(not extra, 'FORMAT B 按整单原表取值，不接收覆盖参数。')
        rows = [row for row in doc['rows'] if row['order'] == order]
        check(rows and len({r['factory'] for r in rows}) == 1 and rows[0]['factory']
              and len({r['customer_po'] for r in rows}) == 1, '订单中有不同工厂或客户 PO，请先核实范围。')
        result = []
        for row in rows:
            values = {k: row[k] for k in ('item', 'customer_po', 'pack', 'total_cartons', 'total_units', 'allocations')}
            centers = {k: dict(doc['centers'][k], to=list(doc['centers'][k]['to'])) for k in row['allocations']}
            links = ', '.join(f"{k} {c}/{doc['locations'][k]}" for k, c in row['cells'].items())
            origin = source + f"Sheet1 第{row['row']}行与 {TEMPLATE}，{links}"
            result.append(dict(common, **values, layout='front1-side1-logo2', logo_sha256=TJ_LOGO,
                               centers=centers, source=origin))
        return result

    keys = 'order item customer_po customer_item pack total_cartons total_units source layout'.split()
    check(set(extra) == set(keys), 'FORMATC 请先查同单工厂货号、客户 PO 和货号、每箱件数、总箱数、总件数及正侧印次依据。')
    row = doc['rows'][0]
    check(extra['order'] == order and extra['layout'] == 'front2-side2', '补充单号或正侧印次不符。')
    for key in ('customer_po', 'customer_item', 'pack', 'total_cartons'):
        check(row[key] is None or row[key] == extra[key], '同单补充与客户表不符，请核实 ' + key)
    check(all(type(extra[k]) is int and extra[k] > 0 for k in ('pack', 'total_cartons', 'total_units'))
          and extra['pack'] * extra['total_cartons'] == extra['total_units'], '每箱件数、总箱数与总件数不符，先查尾箱。')
    evidence = extra['source']
    check(type(evidence) is str and evidence.isprintable() and evidence.strip() == evidence and len(evidence) >= 5
          and not any(t in evidence for t in ('待核', '待确认', '参考稿', '历史稿', '未给', '下一步', '示例')),
          '请记录已核实的同单补充文件、版本或业务答复及位置。')
    code(extra['item'], '工厂货号')
    values = {k: extra[k] for k in keys if k not in ('order', 'source')}
    return [dict(common, **values, description=row['description'], origin=row['origin'], logo_sha256=ZU_LOGO,
                 source=source + 'Shipping mark!D8:E14、D21:E27、C32，' + evidence)]
