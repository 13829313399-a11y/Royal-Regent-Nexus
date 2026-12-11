"""Read the two workbench templates and append checked rows to the journal."""
from contextlib import closing
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
import re
from struct import unpack_from
from uuid import uuid4
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
import xlrd

from app.core.time import business_today
from app.services import qc_inspection_sheet as journal, qc_photo_assets, qc_workflow as wf
from app.services.qc_inspection_print import HEADERS as LEGACY_HEADERS
from app.services.qc_inspection_results import workbench_result
from app.services.qc_inspection_schedule_excel import ORDER_FIELDS
from app.services.qc_intake_photos import read_photos

MAX_BYTES = 35 * 1024 * 1024
MAX_ROWS = 500
DESK_SHEET = '客户验货排期'
LEGACY_SHEET = '各客验货排期 (2)'
DESK_HEADERS = ('验货日期', *LEGACY_HEADERS[1:12], '验货结果', '抽查数量', '验货问题', '备注', '照片', '检验人员')
DESK_FIELDS = ('dateFrom', *ORDER_FIELDS, 'result', 'sampleQuantity', 'inspectionProblem', 'remark', 'photos', 'inspector')
LEGACY_FIELDS = ('dateFrom', *ORDER_FIELDS, 'completion', 'remark')
MANUAL_FIELDS = {'dateFrom', 'dateTo', *ORDER_FIELDS, 'remark'}
CELL_ERROR = object()


def clean_fields(raw, manual=False):
    fields = {}
    for key, value in raw.items():
        if value is None:
            value = ''
        elif type(value) in (int, float):
            value = str(int(value)) if value == int(value) else str(value)
        limit = 20000 if key in {'remark', 'inspectionProblem'} else 255 if key == 'inspector' else 300
        fields[key] = wf.text(value, limit)
        if key == 'agency' and not manual and wf.template_inspection_method(value) == 'external':
            fields[key] = value
        if any(ord(c) < 32 and c not in '\n\r\t' for c in fields[key]):
            raise HTTPException(422, '文字包含无效字符')
    if not fields.get('customer') or not fields.get('productNo'):
        raise HTTPException(422, '请填写客户及货号')
    start = wf.day(fields.get('dateFrom'), True)
    end = wf.day(fields.get('dateTo') or start, True)
    if end < start:
        raise HTTPException(422, '结束日期不能早于开始日期')
    fields.update(dateFrom=start, dateTo=end)
    for key, label in (('quantity', '数量'), ('cartonCount', '箱数'), ('sampleQuantity', '抽查数量')):
        if key in fields:
            try:
                fields[key] = wf.number(fields[key], positive=manual and key == 'quantity',
                                        optional=not (manual and key == 'quantity')) or ''
            except HTTPException as error:
                raise HTTPException(422, f'{label}：{error.detail}') from error
    if manual and fields.get('agency') not in wf.METHODS.values():
        raise HTTPException(422, '机构请选择行验或客验')
    if workbench_result(fields.get('result', '')) not in ('', *journal.RESULTS):
        raise HTTPException(422, '验货结果不在系统支持范围内')
    if fields.get('photos'):
        raise HTTPException(422, '请把图片嵌入照片列，或导入后在验货台上传')
    return fields


def dates(value, year=None, span=None):
    if isinstance(value, date):
        if isinstance(value, datetime):
            value = value.date()
        return value.isoformat(), value.isoformat()
    value = str(value or '').strip()
    full = r'(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?'
    match = re.fullmatch(fr'{full}(?:\s*(?:至|~|～|—|–|-)\s*{full})?', value)
    if match:
        a, b, c, x, y, z = match.groups()
        start = date(int(a), int(b), int(c)).isoformat()
        end = date(int(x), int(y), int(z)).isoformat() if x else start
        return start, end
    match = re.fullmatch(r'(\d{1,2})月(\d{1,2})日(?:\s*[-至~～—–]\s*(?:(\d{1,2})月)?(\d{1,2})日)?', value)
    if match:
        a, b, x, y = match.groups()
        month, day, last_month, last_day = int(a), int(b), int(x or a), int(y or b)
        candidates = []
        for origin in (range(span[0].year, span[1].year + 1) if span else [year] if year else []):
            try:
                start = date(origin, month, day)
                end = date(origin + (last_month < month), last_month, last_day)
            except ValueError:
                continue
            if not span or span[0] <= start <= end <= span[1]:
                candidates.append((start.isoformat(), end.isoformat()))
        if len(candidates) == 1:
            return candidates[0]
    raise ValueError('请填写完整的验货日期，或核对模板日期栏中的年份')


def cell_value(value, number_format):
    # Preserve zero-padded codes displayed by Excel.
    if type(value) in (int, float) and re.fullmatch(r'0+', number_format or '') and value >= 0 and int(value) == value:
        return str(int(value)).zfill(len(number_format))
    return value


def header_matches(values, headers):
    return tuple(str(v or '').strip() for v in values) == headers


def read_xls(content):
    book = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True)
    try:
        for index, name in enumerate(book.sheet_names()):
            sheet = book.sheet_by_index(index)
            if sheet.nrows > 2 and header_matches(sheet.row_values(2, 0, len(LEGACY_HEADERS)), LEGACY_HEADERS):
                if sheet.nrows > 5000:
                    raise ValueError()
                ensure_no_legacy_pictures(book, index)
                yield name, legacy_rows(book, sheet), {}
            book.unload_sheet(index)
    finally:
        book.release_resources()


def ensure_no_legacy_pictures(book, index):
    # xlrd reads cell values but skips pictures. The legacy sheet has
    # no photo column; never silently import its records without evidence.
    pos = book._sh_abs_posn[index]
    depth = 0
    while pos + 4 <= len(book.mem):
        tag, size = unpack_from('<HH', book.mem, pos)
        pos += 4
        if tag in (0x0009, 0x0209, 0x0409, 0x0809):  # BOF, including embedded chart substreams
            depth += 1
        if tag == 0x000A:  # worksheet EOF
            depth -= 1
            if depth <= 0:
                break
        if tag == 0x007F or (tag == 0x005D and size >= 6 and
                book.mem[pos:pos + 6] == b'\x15\x00\x12\x00\x08\x00'):  # IMDATA or picture OBJ
            raise HTTPException(422, '旧 XLS 排期表含有图片，请使用客户验货排期 XLSX 模板，将照片放在对应行的 Q 列')
        pos += size


def legacy_rows(book, sheet):
    rows = []
    for n in range(sheet.nrows):
        values = []
        for i, cell in enumerate(sheet.row(n)[:len(LEGACY_HEADERS)]):
            value = cell.value
            if cell.ctype == xlrd.XL_CELL_DATE:
                value = xlrd.xldate_as_datetime(value, book.datemode)
            elif cell.ctype == xlrd.XL_CELL_ERROR:
                value = CELL_ERROR
            elif i in (2, 4, 11) and cell.ctype == xlrd.XL_CELL_NUMBER:
                fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
                value = cell_value(value, fmt)
            values.append(value)
        rows.append(values)
    return rows


def read_xlsx(content, today):
    with ZipFile(BytesIO(content)) as archive:
        members = archive.infolist()
        if (len(members) > 2000 or sum(item.file_size for item in members) > 80 * 1024 * 1024
                or len(set(archive.namelist())) != len(members) or any(item.flag_bits & 1 for item in members)
                or any(name.startswith('xl/vbaProject') for name in archive.namelist())):
            raise ValueError()
    book = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    try:
        for sheet in book.worksheets:
            header = next(sheet.iter_rows(min_row=6, max_row=6, max_col=len(DESK_HEADERS), values_only=True), ())
            if header_matches(header, DESK_HEADERS):
                rows, photos = desk_rows(content, sheet, today)
                yield sheet.title, rows, photos
    finally:
        book.close()


def desk_rows(content, sheet, today):
    if (sheet.max_row or 0) > 5000 or (sheet.max_column or 0) > 100:
        raise ValueError()
    sheet.reset_dimensions()  # Some editors save a smaller range than the actual data.
    rows = []
    cell_ids = {}
    error_rows = set()
    expired = set()
    year, span = None, None
    for n, cells in enumerate(sheet.iter_rows(max_col=len(DESK_HEADERS)), 1):
        if n > 5000:
            raise ValueError()
        values = []
        if n == 3:
            year, span = desk_year(cells[0].value)
        if n > 6 and cells[0].value is not None:
            try:
                start, end = dates(cells[0].value, year, span)
            except (ValueError, OverflowError) as error:
                raise HTTPException(422, f'第 {n} 行：{error}') from error
            if start <= end < today:
                expired.add(n)
                rows.append([cells[0].value])
                continue
        for i, cell in enumerate(cells):
            value = cell.value
            if cell.data_type == 'f' and i == 8 and value == f'=G{n}/H{n}':
                quantity, pack = cells[6].value, cells[7].value
                if all(c.value in (None, '') for j, c in enumerate(cells) if j != i):
                    values.append(None)
                    continue
                if type(quantity) in (int, float) and type(pack) in (int, float) and pack > 0:
                    value = quantity / pack
                    if abs(round(value, 4) - value) < 1e-10:
                        value = round(value, 4)
            if i == 16 and cell.data_type == 'f' and isinstance(value, str):
                ref = re.fullmatch(r'\s*=(?:_xlfn\.)?DISPIMG\(\s*"([^"\r\n]{1,200})"\s*[,;]\s*1\s*\)\s*', value, re.I)
                if ref:
                    cell_ids[n] = ref[1]
                    values.append(None)
                    continue
            if i == 16 and cell.data_type == 'e' and value == '#VALUE!':
                error_rows.add(n)  # Excel stores a local in-cell photo as #VALUE! + value metadata.
                values.append(None)
                continue
            if i == 16 and cell.data_type in ('e', 'f'):
                raise HTTPException(422, f'Q{n} 的单元格图片无法读取，请改为浮动图片后导入')
            if cell.data_type == 'e' or (cell.data_type == 'f' and type(value) not in (int, float)):
                raise HTTPException(422, f'第 {n} 行含公式或错误值，请填写实际数值')
            if i in (2, 4, 11):
                value = cell_value(value, cell.number_format)
            values.append(value)
        rows.append(values)
    if expired and all(n in expired or not any(v is not None and str(v).strip() for v in row)
                       for n, row in enumerate(rows[6:], 7)):
        return rows, {}
    with ZipFile(BytesIO(content)) as archive:
        photos = read_photos(archive, sheet._worksheet_path, cell_ids, error_rows, expired)
    return rows, photos


def parse(content, *, factory=None, today=None):
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(422, '请选择 35 MB 以内的 Excel 文件')
    legacy = content.startswith(bytes.fromhex('d0cf11e0a1b11ae1'))
    today = today or business_today()
    sheet_names, result = [], []
    skipped = 0
    matched = False
    try:
        with closing(read_xls(content) if legacy else read_xlsx(content, today)) as sheets:
            for name, rows, photos in sheets:
                matched = True
                try:
                    items, past = parse_rows(rows, photos, legacy, today)
                except HTTPException as exc:
                    raise HTTPException(exc.status_code, f'「{name}」：{exc.detail}') from exc
                skipped += past
                if items:
                    sheet_names.append(name.strip())
                    for item in items:
                        item['sheet'] = name
                    result.extend(items)
                if len(result) > MAX_ROWS:
                    raise HTTPException(422, f'读到 {len(result)} 条验货记录，每次最多导入 {MAX_ROWS} 条，请分批导入')
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(422, '无法读取工作簿，请使用完整的 XLS 或 XLSX 模板文件') from error
    if not matched:
        raise HTTPException(422, '没有找到验货排期表头，请保留原模板的列名和顺序，工作表名称不限')
    if not result:
        if skipped:
            raise HTTPException(422, f'{skipped} 条排期均已结束，没有今天（{today}）或以后的验货记录')
        raise HTTPException(422, f'没有读到验货记录，请从第 {4 if legacy else 7} 行填写验货日期、客户和货号，保存后再选择文件')
    return '、'.join(sheet_names), result


def desk_year(title):
    year, span = None, None
    try:
        if isinstance(title, str):
            first, _, last = title.partition(' 至 ')
            start = date.fromisoformat(dates(first)[0])
            end = date.fromisoformat(dates(last, start.year)[1]) if last else start
        else:
            start, end = (date.fromisoformat(v) for v in dates(title))
        if start.year != end.year and start <= end and end.year - start.year <= 10:
            span = (start, end)
        year = start.year
    except ValueError:
        pass
    return year, span


def parse_rows(rows, photos, legacy, today):
    headers, keys = (LEGACY_HEADERS, LEGACY_FIELDS) if legacy else (DESK_HEADERS, DESK_FIELDS)
    header = 2 if legacy else 5
    year, span = (None, None) if legacy else desk_year(rows[2][0])
    if legacy and isinstance(rows[1][0], date):
        year = rows[1][0].year
    skipped = 0
    result = []
    for n, values in enumerate(rows[header + 1:], header + 2):
        if not any(v is not None and str(v).strip() for v in values):
            continue
        if legacy:
            if tuple(str(v or '').strip() for v in values) == headers:
                continue
            present = {i for i, value in enumerate(values) if value is not None and str(value).strip()}
            if present == {0} and isinstance(values[0], date):
                year = values[0].year
                continue
            is_total = values[5] == '总数量' and present <= {5, 6}
            is_ratio = present == {5, 6, 8, 10} and all(type(values[i]) in (int, float) for i in present)
            if is_total or is_ratio:
                continue
        try:
            start, end = dates(values[0], year, span)
            if start <= end < today:
                photos.pop(n, None)
                skipped += 1
                continue
            if CELL_ERROR in values:
                raise ValueError('含 Excel 错误值，请核对单元格')
            fields = clean_fields({**dict(zip(keys, values)), 'dateFrom': start, 'dateTo': end})
        except (ValueError, HTTPException, OverflowError) as error:
            message = error.detail if isinstance(error, HTTPException) else str(error)
            raise HTTPException(422, f'第 {n} 行：{message}') from error
        row_photos = photos.pop(n, [])
        row = {'line': n, 'fields': fields, 'photos': row_photos}
        result.append(row)
    if photos:
        raise HTTPException(422, f'第 {min(photos)} 行的照片没有对应验货记录')
    return result, skipped


def batch_record(conn, factory, batch):
    # A partially skipped file may have been saved starting after its first Excel row.
    prefix = 'desk:' + batch + ':'
    return conn.execute('SELECT base FROM entries WHERE factory=? AND source_key>=? AND source_key<? LIMIT 1',
                        (factory, prefix, prefix + '~')).fetchone()


def workbook(factory, actor, content, confirmed_digest=None):
    today = business_today()
    preview_day = today
    if confirmed_digest is not None:
        token = re.fullmatch(r'([a-f0-9]{64})\.([a-f0-9]{32})\.(\d{4}-\d{2}-\d{2})', confirmed_digest)
        if not token:
            raise HTTPException(409, '请重新选择文件并核对预览')
        checksum, request_id, preview_day = token.groups()
    digest = sha256(preview_day.encode() + b'\0' + content).hexdigest()
    if confirmed_digest is not None:
        if checksum != digest:
            raise HTTPException(409, '请重新选择文件并核对预览')
        if preview_day != today:
            prefix = 'desk:excel:' + request_id + ':'
            if journal.database_path().exists():
                with journal.store() as conn:
                    batch = conn.execute('SELECT base, count(*) AS saved FROM entries WHERE factory=? '
                                         'AND source_key>=? AND source_key<?', (factory, prefix, prefix + '~')).fetchone()
                    if batch['saved'] and json.loads(batch['base']).get('creationDigest') == digest:
                        return {'count': 0, 'existing': batch['saved']}
            raise HTTPException(409, '请重新选择文件并核对预览')
    name, rows = parse(content, factory=factory, today=today)
    if confirmed_digest is None:
        return {'digest': f'{digest}.{uuid4().hex}.{today}', 'sheet': name, 'count': len(rows), 'existing': 0,
                'rows': [{'sheet': row['sheet'], 'line': row['line'], **row['fields'], 'result': workbench_result(row['fields'].get('result', '')),
                          'inspectionMethod': wf.template_inspection_method(row['fields'].get('agency')),
                          'photos': len(row['photos']),
                          'duplicate': False} for row in rows]}
    # Each file selection starts a new batch, even for identical bytes.
    # Retrying the same confirmation reuses that batch.
    return append(factory, actor, 'excel:' + request_id, digest, rows)


def manual(factory, actor, body):
    if (set(body) != {'requestKey', 'row'} or not isinstance(body['row'], dict)
            or set(body['row']) != MANUAL_FIELDS or not isinstance(body['requestKey'], str)
            or not re.fullmatch(r'[\da-f-]{36}', body['requestKey'])):
        raise HTTPException(422, '手动录入字段不正确')
    fields = clean_fields(body['row'], manual=True)
    key = sha256((actor['id'] + ':' + body['requestKey']).encode()).hexdigest()
    digest = sha256(wf.dump(fields).encode()).hexdigest()
    return append(factory, actor, 'manual:' + key, digest, [{'line': 1, 'fields': fields, 'photos': []}])


def manual_order_changes(entry, patch):
    """Validate corrections against the same contract as manual creation."""
    if not entry['sourceKey'].startswith('desk:manual:'):
        raise HTTPException(409, '只有验货台手动录入的记录可以更正订单字段')
    fields = MANUAL_FIELDS - {'remark'}
    if not isinstance(patch, dict) or not patch or patch.keys() - fields:
        raise HTTPException(422, '手动录入更正字段不正确')
    clean = clean_fields({key: patch.get(key, entry.get(key, '')) for key in fields}, manual=True)
    return {key: value for key, value in clean.items() if entry.get(key) != value}


def append(factory, actor, batch, digest, rows):
    prefix = 'desk:' + batch + ':'
    is_excel = batch.startswith('excel:')
    action = 'template-import' if is_excel else 'manual-create'
    with journal.store(True) as conn:
        prior = batch_record(conn, factory, batch)
        if prior:
            if json.loads(prior['base']).get('creationDigest') != digest:
                raise HTTPException(409, '本次录入已保存，请重新打开新增窗口')
            return {'count': 0, 'existing': len(rows)}
        for row in rows:
            fields = row['fields']
            key = prefix + str(row['line'])
            if is_excel and row['sheet'] != rows[0]['sheet']:
                key += ':' + row['sheet']
            # A fresh import is a fresh entity even when its file and row number are identical.
            identity = uuid4().hex
            base = journal.base_fields(fields)
            base.update(creationDigest=digest, sourceResult=fields.get('result', ''), resultOverride=False)
            stamp = wf.now()
            conn.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,0,0,?)',
                          (identity, factory, key, wf.dump(base), workbench_result(fields.get('result', '')), fields['remark'], stamp))
            execution = journal.clean_review_execution({k: fields[k] for k in ('sampleQuantity', 'inspector') if k in fields})
            conn.execute('INSERT INTO entry_details(entry_id,flow_version,review_execution) VALUES(?,2,?)',
                         (identity, wf.dump(execution)))
            for n, (raw, meta) in enumerate(row['photos'], 1):
                photo_id = uuid4().hex
                name = f'Excel 照片 {n}.{meta["format"].lower()}'
                conn.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,0,?)',
                             (photo_id, identity, name, b'', meta['sha256'], f'excel:{n}', stamp))
                qc_photo_assets.save(conn, photo_id, raw, 'preview-only', details=meta)
            entry = journal.get(conn, factory, identity)
            journal.changed(conn, entry, action, actor)
    return {'count': len(rows), 'existing': 0}
