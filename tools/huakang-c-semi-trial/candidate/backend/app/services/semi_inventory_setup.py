"""Opening imports and batch stocktakes for Huakang C semi-finished stock."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
import re
from uuid import uuid4, uuid5
from xml.etree.ElementTree import iterparse
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services import semi_handoffs, semi_master, warehouse_locations, warehouse_operations as ops
from app.services.semi_inventory_ledger import COUNT_META, META, locked_months, prevent_locked
from app.services.semi_release_import import clean_filename, display, normalized


MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
HEADERS = {
    'source_line': '来源行号', 'item_code': '产品编码', 'item_name': '产品名称', 'process_state': '加工状态',
    'unit': '原单位', 'warehouse': '仓库', 'bin_code': '仓位', 'lot': '批号', 'quantity': '期初数量',
    'batch_bucket': '库存类型', 'production_no': '生产单号', 'part': '部位', 'label_code': '布标日期码',
    'counterparty': '来源单位', 'reason': '备注',
}
TEXT_KEYS = {'source_line', 'item_code', 'bin_code', 'lot', 'production_no', 'label_code'}
REQUIRED = tuple(list(HEADERS)[:9])
BUCKETS = {'': 'NORMAL', '正常库存': 'NORMAL', '待处理不良': 'DEFECT_PENDING'}
PHYSICAL = ('item_code', 'process_state', 'unit', 'location_id', 'lot', 'batch_bucket')
MAX_LENGTH = {'item_name': 255, 'counterparty': 255, 'reason': 1000, 'unit': 32, 'process_state': 64,
              'warehouse': 64, 'bin_code': 64}


def template(db):
    book = Workbook()
    sheet = book.active
    sheet.title = '期初库存'
    sheet.append(list(HEADERS.values()))
    sheet.freeze_panes = 'C2'
    for column, heading in enumerate(sheet[1], 1):
        heading.font = Font(color='FFFFFF', bold=True)
        heading.fill = PatternFill('solid', fgColor='0F766E')
        sheet.column_dimensions[get_column_letter(column)].width = 24
        for row in range(2, MAX_ROWS + 2):
            sheet.cell(row, column).number_format = '@'
    guide = book.create_sheet('填写说明')
    guide.column_dimensions['A'].width = 100
    for line in ('每行一个实物批次，只导入还没有登记的历史实物。请保留第一行表头。',
                 '全表禁止公式。来源行号、编码、批号、生产单号和布标日期码请按文本填写，保留前导零。',
                 '库存类型留空按正常库存，也可填写“待处理不良”。',
                 '期初数量必须为正数，最多六位小数。请按原单位登记，不同单位不自动换算。',
                 '在网页填写实际库存截止日和原始库存清单编号。同一份清单重复上传时沿用原编号。'):
        guide.append([line])
    reference = book.create_sheet('参考资料')
    reference.append(['仓库', '仓位编码', '仓位名称', '加工状态', '计量单位'])
    places = [(r['warehouse'], r['code'], r['label']) for r in warehouse_locations.catalog(db, 'semi') if r['status'] == 'ACTIVE']
    catalog = [r for r in semi_master.catalog(db) if r['status'] == 'ACTIVE']
    states = [r['name'] for r in catalog if r['kind'] == 'PROCESS_STATE']
    units = [r['name'] for r in catalog if r['kind'] == 'UNIT']
    for index in range(max(len(places), len(states), len(units))):
        reference.append([*(places[index] if index < len(places) else ('', '', '')),
                          states[index] if index < len(states) else '', units[index] if index < len(units) else ''])
    for cells in reference.iter_cols():
        reference.column_dimensions[cells[0].column_letter].width = 24
        for cell in cells[1:]:
            cell.number_format = '@'
            if cell.value is not None:
                cell.data_type = 's'
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def parse(filename, content):
    if not filename.lower().endswith('.xlsx') or not content or len(content) > MAX_BYTES:
        raise HTTPException(422, '请选择不超过 2 MiB 的 .xlsx 文件')
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(info.file_size for info in archive.infolist()) > 32 * 1024 * 1024:
                raise HTTPException(422, '工作簿展开后过大，请仅保留期初导入所需内容')
            for name in archive.namelist():
                if name.startswith('xl/worksheets/') and name.endswith('.xml'):
                    with archive.open(name) as sheet_file:
                        for _, cell in iterparse(sheet_file, events=('end',)):
                            if cell.tag.endswith('}f'):
                                raise HTTPException(422, '模板中有公式，请将公式粘贴为实值后重新预览')
                            cell.clear()
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            if '期初库存' not in book.sheetnames:
                raise HTTPException(422, '请使用标准模板并保留“期初库存”工作表')
            sheet = book['期初库存']
            if (sheet.max_row or 0) > 20000 or (sheet.max_column or 0) > 100:
                raise HTTPException(422, '期初模板范围过大，请清理空白区域并保留标准表头')
            rows = sheet.iter_rows(values_only=True)
            headings = tuple(next(rows, ()))
            if headings[:len(HEADERS)] != tuple(HEADERS.values()) or any(headings[len(HEADERS):]):
                raise HTTPException(422, '期初库存表头或顺序有变化，请使用下载的标准模板')
            result = []
            for index, row in enumerate(rows, 2):
                if not any(value is not None and value != '' for value in row):
                    continue
                if len(result) >= MAX_ROWS:
                    raise HTTPException(422, '每次最多导入 1,000 条期初明细')
                if any(value is not None and value != '' for value in row[len(HEADERS):]):
                    raise HTTPException(422, f'第 {index} 行包含模板以外的单元格，请移除后重新预览')
                result.append((index, dict(zip(HEADERS, row))))
            return result
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, '无法读取期初库存模板，请检查文件是否完整、未加密') from exc


def physical_key(row):
    return tuple(normalized(semi_handoffs.bucket(row) if key == 'batch_bucket' else row.get(key, '')) for key in PHYSICAL)


def source_key(row):
    return normalized(row['source_no']), normalized(row['source_line'])


def fingerprint(row):
    return ops.digest({key: row.get(key, '') for key in (
        *(key for key in HEADERS if key not in {'warehouse', 'bin_code'}), 'source_no', 'business_date', 'location_id')})


def check_date(value):
    if value > business_now().date():
        raise HTTPException(422, '库存日期不能晚于北京时间今天')


def exact_quantity(value, label, *, allow_zero=False):
    if not re.fullmatch(r'\d+(?:\.\d{1,6})?', value):
        raise HTTPException(422, f'{label}请填写数字，最多六位小数')
    return ops.text(ops.quantity(value, label, allow_zero=allow_zero).normalize())


def check_catalog(row, catalog, errors):
    for field, kind in [('process_state', 'PROCESS_STATE'), ('unit', 'UNIT')]:
        matches = [r for r in catalog if r['kind'] == kind and normalized(row[field]) in
                   (normalized(r['code']), normalized(r['name']))]
        if len(matches) > 1:
            errors.append(f'{HEADERS[field]}有多条同名资料，请在基础资料核对')
        elif matches:
            record = matches[0]
            if record['status'] != 'ACTIVE':
                errors.append(f'所填{HEADERS[field]}已停用')
            row[field] = record['name']
    product = next((r for r in catalog if r['kind'] == 'PRODUCT' and
                    normalized(r['code']) == normalized(row['item_code'])), None)
    if product:
        if product['status'] != 'ACTIVE':
            errors.append('所填产品已停用')
        if normalized(product['name']) != normalized(row['item_name']):
            errors.append('产品名称与基础资料不一致')
        row.update(item_code=product['code'], item_name=product['name'])
        unit = next((r for r in catalog if r['kind'] == 'UNIT' and r['code'] == product.get('unit_code')), None)
        if unit and (unit['status'] != 'ACTIVE' or normalized(unit['name']) != normalized(row['unit'])):
            errors.append('原单位与产品已维护的启用单位不一致')


def make_preview(db, actor, filename, content_hash, parsed, cutoff, source_no, stock, entries):
    check_date(cutoff)
    source_no = source_no.strip()
    if not source_no:
        raise HTTPException(422, '请填写原始库存清单编号')
    catalog = semi_master.catalog(db)
    places = {(normalized(r['warehouse']), normalized(r['code'])): r for r in warehouse_locations.catalog(db, 'semi')}
    previous = {source_key(e['data']): e['data'] for e in entries.values() if e['kind'] == 'OPENING'}
    recorded = {physical_key(batch) for batch in stock.values()}
    source_rows, physical_rows, rows = {}, {}, []
    for index, raw in parsed:
        row = {key: display(raw.get(key)) for key in HEADERS}
        if isinstance(raw.get('quantity'), float):
            row['quantity'] = format(Decimal(str(raw['quantity'])), 'f')
        errors = [f'{HEADERS[key]}请按文本格式填写' for key in TEXT_KEYS
                  if raw.get(key) is not None and not isinstance(raw[key], str)]
        for key, value in row.items():
            if key in REQUIRED and not value:
                errors.append(f'请填写{HEADERS[key]}')
            if len(value) > MAX_LENGTH.get(key, 128):
                errors.append(f'{HEADERS[key]}内容太长')
        row.update(source_no=source_no, business_date=cutoff.isoformat())
        kind = row['batch_bucket']
        if kind not in BUCKETS:
            errors.append('库存类型请填写“正常库存”或“待处理不良”')
        row['batch_bucket'] = BUCKETS.get(kind, '')
        try:
            row['quantity'] = exact_quantity(row['quantity'], '期初数量')
        except HTTPException as exc:
            errors.append(exc.detail)
        place = places.get((normalized(row['warehouse']), normalized(row['bin_code'])))
        if not place or place['status'] != 'ACTIVE':
            errors.append('仓库和仓位必须对应半成品仓已启用的正式仓位')
        else:
            row.update(location=place['label'], location_id=place['id'], location_snapshot=place)
        check_catalog(row, catalog, errors)
        result = {'row_number': index, 'data': row, 'action': 'NEW', 'errors': errors}
        rows.append(result)
        source = source_key(row)
        physical = physical_key(row)
        for known, key, label, complete in ((source_rows, source, '来源行号', row['source_line']),
                                            (physical_rows, physical, '实物批次', all(physical))):
            if complete:
                if key in known:
                    message = f'同一文件内{label}重复，请核对'
                    known[key]['errors'].append(message)
                    errors.append(message)
                else:
                    known[key] = result
        old = previous.get(source)
        if not errors:
            if old:
                if fingerprint(row) == fingerprint(old):
                    result['action'] = 'SKIP'
                else:
                    errors.append('同一来源行已登记不同内容，请通过库存盘点核对差异')
            elif physical in recorded:
                errors.append('该实物批次已有库存记录，请通过库存盘点核对，不能重复导入期初')
    for row in rows:
        if row['errors']:
            row['action'] = 'ERROR'
    token = ops.digest(['semi-opening', str(actor.id), filename, content_hash, source_no, cutoff.isoformat(),
                        ops.ledger_sequence(db, 'semi'), rows])
    return dict(filename=filename, rows=rows, token=token, source_no=source_no, business_date=cutoff.isoformat(),
                new_count=sum(r['action'] == 'NEW' for r in rows), skip_count=sum(r['action'] == 'SKIP' for r in rows),
                error_count=sum(r['action'] == 'ERROR' for r in rows))


def preview(db, actor, name, content, cutoff, source_no):
    filename = clean_filename(name)
    parsed = parse(filename, content)
    with ops.read_snapshot(db) as reader:
        ops.ensure_schema(reader, 'semi')
        stock, entries = ops.projection(reader, 'semi')
        return make_preview(reader, actor, filename, sha256(content).hexdigest(), parsed, cutoff, source_no, stock, entries)


def idempotent(db, request_id, signature, kind):
    row = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == ops.FACTORY,
        WarehouseOperation.warehouse == 'semi', WarehouseOperation.request_id == str(request_id)))
    if row:
        if row.kind != kind or row.request_hash != signature:
            raise HTTPException(409, '该请求编号已用于其他内容，请核对原单')
        result = json.loads(row.payload_json)['result']
        db.rollback()
        return result
    return None


class InventoryWriter:
    def __init__(self, db, actor):
        ops.ensure_schema(db, 'semi')
        ops.lock_warehouse(db, 'semi')
        self.db, self.actor = db, actor
        self.sequence = ops.ledger_sequence(db, 'semi')
        self.now = business_now()

    def append(self, stock, entries, kind, body, day, request_id, signature):
        self.sequence += 1
        identifier = ('SI-' if kind in META else 'SF-') + uuid4().hex[:22]
        at = self.now.isoformat()
        entry = dict(id=identifier, kind=kind, business_date=day, data=body, sequence=self.sequence,
                     actor_name=self.actor.display_name, occurred_at=at)
        ops.apply_entry(stock, entries, entry, 'semi')
        self.db.add(WarehouseOperation(id=identifier, factory_id=ops.FACTORY, warehouse='semi', sequence=self.sequence,
            request_id=str(request_id), request_hash=signature, kind=kind, business_date=day,
            payload_json=ops.dump(body), actor_id=self.actor.id, actor_name=self.actor.display_name, occurred_at=at))


def apply_opening(db, actor, name, content, cutoff, source_no, request_id, token, confirmed):
    filename = clean_filename(name)
    content_hash = sha256(content).hexdigest()
    signature = ops.digest(['semi-opening-import', str(actor.id), filename, content_hash, cutoff.isoformat(),
                            source_no.strip(), token, confirmed])
    parsed = parse(filename, content)
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, request_id, signature, 'OPENING_IMPORT')
        if prior is not None:
            return prior
        stock, entries = ops.projection(db, 'semi')
        prevent_locked(locked_months(entries.values()), cutoff.isoformat())
        review = make_preview(db, actor, filename, content_hash, parsed, cutoff, source_no, stock, entries)
        if not compare_digest(token, review['token']):
            raise HTTPException(409, '文件、日期或仓库记录已变化，请重新预览')
        if not confirmed or review['error_count'] or not review['rows']:
            raise HTTPException(422, '请修正全部报错并完成预览核对，再确认整批入账')
        for row in review['rows']:
            if row['action'] == 'NEW':
                body = {**row['data'], 'allocations': [], 'source_system': 'OPENING', 'roll_no': '',
                        'material_category': 'FABRIC', 'import_source': {'filename': filename, 'sheet': '期初库存',
                            'row_number': row['row_number'], 'file_sha256': content_hash}}
                writer.append(stock, entries, 'OPENING', body, cutoff.isoformat(),
                              uuid5(request_id, f"opening-{row['row_number']}"), signature)
        result = {key: review[key] for key in ('source_no', 'business_date', 'filename', 'new_count', 'skip_count')}
        result.update(batch_no=f'QC-{writer.now:%Y%m%d}-{writer.sequence + 1:02d}', imported_at=writer.now.isoformat(),
                      actor_name=actor.display_name, file_sha256=content_hash, sheet='期初库存',
                      rows=[dict(row_number=r['row_number'], source_line=r['data']['source_line'], action=r['action'])
                            for r in review['rows']])
        writer.append(stock, entries, 'OPENING_IMPORT', {'result': result}, cutoff.isoformat(), request_id, signature)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def counts(entries):
    return {row['data']['result']['count_no']: row['data']['result']
            for row in entries.values() if row['kind'] in COUNT_META}


def count_tokens(stock, entries, selected):
    """One digest per selected batch. A movement followed by a reversal still changes it."""
    events = {identifier: [] for identifier in selected}
    touched = {}
    for entry in entries.values():
        if entry['kind'] in ops.INTERNAL_RECORDS or entry['kind'] in META:
            continue
        body = entry['data']
        direct = {entry['id'], body.get('batch_id')}
        if entry['kind'] in {'CORRECTION', 'RELEASE_LINK', 'RETURN'}:
            direct.update(touched.get(body.get('original_id'), ()))
        touched[entry['id']] = direct
        for identifier in events.keys() & direct:
            events[identifier].append(entry['sequence'])
    return {identifier: ops.digest([stock.get(identifier), events[identifier]]) for identifier in events}


def changed_batches(document, current_tokens):
    return [line['batch_id'] for line in document['lines']
            if current_tokens[line['batch_id']] != document['batch_tokens'][line['batch_id']]]


def eligible(stock, entries, places):
    return {identifier: {**batch, 'warehouse_name': places[batch['location_id']]['warehouse'],
                         'location_label': places[batch['location_id']]['label'],
                         'batch_bucket': semi_handoffs.bucket(batch)}
            for identifier, batch in stock.items() if batch.get('location_id') in places
            and not entries[identifier].get('reversed')}


def count_lines(stock, entries, places, ids):
    if len(set(ids)) != len(ids):
        raise HTTPException(422, '同一批次只能选择一次')
    rows = eligible(stock, entries, places)
    if any(identifier not in rows for identifier in ids):
        raise HTTPException(409, '所选批次已冲销或未核实正式仓位，请重新选择')
    return [dict(batch_id=identifier, snapshot=rows[identifier], actual='', reason='') for identifier in ids]


def workspace(db):
    ops.ensure_schema(db, 'semi')
    stock, entries = ops.projection(db, 'semi')
    documents = list(counts(entries).values())
    open_ids = {line['batch_id'] for doc in documents if doc['status'] == 'DRAFT' for line in doc['lines']}
    tokens = count_tokens(stock, entries, open_ids)
    places = {r['id']: r for r in warehouse_locations.catalog(db, 'semi')}
    result = [dict(count_view(doc), changed_batch_ids=changed_batches(doc, tokens) if doc['status'] == 'DRAFT' else [])
              for doc in reversed(documents)]
    return dict(openings=[row['data']['result'] for row in reversed(list(entries.values())) if row['kind'] == 'OPENING_IMPORT'],
                counts=result, batches=list(eligible(stock, entries, places).values()))


def count_view(document):
    return {key: value for key, value in document.items() if key != 'batch_tokens'}


def record_count(db, writer, stock, entries, document, action, day, reason, request_id, signature):
    document['events'].append(dict(action=action, actor_name=writer.actor.display_name, at=writer.now.isoformat(), reason=reason))
    writer.append(stock, entries, 'STOCKTAKE_' + action, {'result': document}, day, request_id, signature)
    db.commit()
    return count_view(document)


def create_count(db, actor, payload):
    event = 'STOCKTAKE_DRAFT'
    signature = ops.digest([event, str(actor.id), payload.model_dump(mode='json')])
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, payload.request_id, signature, event)
        if prior is not None:
            return count_view(prior)
        stock, entries = ops.projection(db, 'semi')
        places = {r['id']: r for r in warehouse_locations.catalog(db, 'semi')}
        day = writer.now.date().isoformat()
        prevent_locked(locked_months(entries.values()), day)
        prefix = f'PD-{writer.now:%Y%m%d}-'
        number = 1 + max((int(key.rsplit('-', 1)[1]) for key in counts(entries) if key.startswith(prefix)), default=0)
        document = dict(count_no=f'{prefix}{number:02d}', business_date=day, status='DRAFT', revision=1,
                        created_at=writer.now.isoformat(), actor_name=actor.display_name, reason=payload.reason,
                        count_scope='BATCHES_V1', lines=count_lines(stock, entries, places, payload.batch_ids),
                        batch_tokens=count_tokens(stock, entries, payload.batch_ids), events=[])
        return record_count(db, writer, stock, entries, document, 'DRAFT', day, payload.reason, payload.request_id, signature)
    except Exception:
        db.rollback()
        raise


def save_lines(document, submitted, *, posting):
    by_id = {line.batch_id: line for line in submitted}
    lines = document['lines']
    if len(by_id) != len(submitted) or by_id.keys() != {line['batch_id'] for line in lines}:
        raise HTTPException(422, '实盘明细与原盘点单不一致，请核对所选批次')
    for line in lines:
        supplied = by_id[line['batch_id']]
        value = exact_quantity(supplied.actual, '实盘数量', allow_zero=True) if supplied.actual else ''
        if posting and value == '':
            raise HTTPException(422, '请填写每个批次的实盘数量，实盘为零须明确填写 0')
        line.update(actual=value, reason=supplied.reason)


def post_count(writer, stock, entries, document, day, payload, signature):
    if not payload.confirmed:
        raise HTTPException(422, '请确认实盘数量、盘点日期和差异原因')
    ids = [line['batch_id'] for line in document['lines']]
    changed = changed_batches(document, count_tokens(stock, entries, ids))
    if changed:
        raise HTTPException(409, f'有 {len(changed)} 个所选批次账面已变化，请更新账面并重盘')
    for index, line in enumerate(document['lines'], 1):
        batch = stock[line['batch_id']]
        difference = ops.decimal(line['actual']) - ops.decimal(batch['quantity'])
        if difference and not line['reason']:
            raise HTTPException(422, f'第 {index} 行有盘盈或盘亏，请填写差异原因')
        body = dict(batch_id=batch['id'], quantity=ops.text(difference), book_quantity=batch['quantity'],
                    actual_quantity=line['actual'], source_no=document['count_no'], source_line=str(index),
                    reason=line['reason'], allocations=[], batch_bucket=semi_handoffs.bucket(batch),
                    quality_status=batch['quality_status'])
        writer.append(stock, entries, 'STOCKTAKE', body, day, uuid5(payload.request_id, f'count-{index}'), signature)
        line['difference'] = body['quantity']
    document.update(status='POSTED', posted_on=day)


def act_count(db, actor, identifier, payload):
    event = 'STOCKTAKE_' + payload.action
    signature = ops.digest([event, identifier, str(actor.id), payload.model_dump(mode='json')])
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, payload.request_id, signature, event)
        if prior is not None:
            return count_view(prior)
        stock, entries = ops.projection(db, 'semi')
        document = deepcopy(counts(entries).get(identifier))
        if not document:
            raise HTTPException(404, '未找到本仓盘点单')
        if document['status'] != 'DRAFT' or document['revision'] != payload.expected_revision:
            raise HTTPException(409, '盘点单已变化或办理完成，请重新打开')
        check_date(payload.business_date)
        day = payload.business_date.isoformat()
        prevent_locked(locked_months(entries.values()), day)
        if payload.action == 'REFRESH':
            ids = [line['batch_id'] for line in document['lines']]
            places = {r['id']: r for r in warehouse_locations.catalog(db, 'semi')}
            document.update(lines=count_lines(stock, entries, places, ids), batch_tokens=count_tokens(stock, entries, ids))
        elif payload.action == 'CANCEL':
            if not payload.reason:
                raise HTTPException(422, '请填写取消原因')
            document['status'] = 'CANCELLED'
        else:
            save_lines(document, payload.lines, posting=payload.action == 'POST')
            if payload.action == 'POST':
                post_count(writer, stock, entries, document, day, payload, signature)
        document.update(revision=document['revision'] + 1, business_date=day)
        return record_count(db, writer, stock, entries, document, payload.action, day, payload.reason, payload.request_id, signature)
    except Exception:
        db.rollback()
        raise
