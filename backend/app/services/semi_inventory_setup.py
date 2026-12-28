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
from app.services.semi_inventory_ledger import COUNT_META, META, PERIOD_META, locked_months, prevent_locked
from app.services.semi_paper import voucher_key
from app.services.semi_release_import import clean_filename, display, normalized


MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
HEADERS = {
    'source_line': '来源行号',
    'item_code': '产品编码',
    'item_name': '产品名称',
    'process_state': '加工状态',
    'unit': '原单位',
    'warehouse': '仓库',
    'bin_code': '仓位',
    'lot': '批号',
    'quantity': '期初数量',
    'batch_bucket': '库存类型',
    'production_no': '生产单号',
    'part': '部位',
    'label_code': '布标日期码',
    'counterparty': '来源单位',
    'reason': '备注',
}
TEXT_KEYS = {'source_line', 'item_code', 'bin_code', 'lot', 'production_no', 'label_code'}
REQUIRED = tuple(list(HEADERS)[:9])
BUCKETS = {'': 'NORMAL', '正常库存': 'NORMAL', '待处理不良': 'DEFECT_PENDING'}
PHYSICAL = ('item_code', 'process_state', 'unit', 'location_id', 'lot', 'batch_bucket')
MAX_LENGTH = {
    'item_name': 255,
    'counterparty': 255,
    'reason': 1000,
    'unit': 32,
    'process_state': 64,
    'warehouse': 64,
    'bin_code': 64,
}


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
    for line in (
        '每行一个实物批次，只导入还没有登记的历史实物。请保留第一行表头。',
        '全表禁止公式。来源行号、编码、批号、生产单号和布标日期码请按文本填写，保留前导零。',
        '库存类型留空按正常库存，也可填写“待处理不良”。',
        '期初数量必须为正数，最多六位小数。请按原单位登记，不同单位不自动换算。',
        '在网页填写实际库存截止日和原始库存清单编号。同一份清单重复上传时沿用原编号。',
    ):
        guide.append([line])
    reference = book.create_sheet('参考资料')
    reference.append(['仓库', '仓位编码', '仓位名称', '加工状态', '计量单位'])
    places = [
        (r['warehouse'], r['code'], r['label'])
        for r in warehouse_locations.catalog(db, 'semi')
        if r['status'] == 'ACTIVE'
    ]
    catalog = [r for r in semi_master.catalog(db) if r['status'] == 'ACTIVE']
    states = [r['name'] for r in catalog if r['kind'] == 'PROCESS_STATE']
    units = [r['name'] for r in catalog if r['kind'] == 'UNIT']
    for index in range(max(len(places), len(states), len(units))):
        reference.append(
            [
                *(places[index] if index < len(places) else ('', '', '')),
                states[index] if index < len(states) else '',
                units[index] if index < len(units) else '',
            ]
        )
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
            if headings[: len(HEADERS)] != tuple(HEADERS.values()) or any(headings[len(HEADERS) :]):
                raise HTTPException(422, '期初库存表头或顺序有变化，请使用下载的标准模板')
            result = []
            for index, row in enumerate(rows, 2):
                if not any(value is not None and value != '' for value in row):
                    continue
                if len(result) >= MAX_ROWS:
                    raise HTTPException(422, '每次最多导入 1,000 条期初明细')
                if any(value is not None and value != '' for value in row[len(HEADERS) :]):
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
    return tuple(
        normalized(semi_handoffs.bucket(row) if key == 'batch_bucket' else row.get(key, ''))
        for key in PHYSICAL
    )


def source_key(row):
    return voucher_key(row['source_no']), voucher_key(row['source_line'])


def opening_cutoff_state(entries):
    """Only actual confirmed opening facts establish a cutoff, never draft/void clues."""
    dates = set()
    for e in entries.values():
        if e['kind'] == 'OPENING':
            dates.add(e['business_date'])
        elif e['kind'] == 'OPENING_IMPORT' and e['data'].get('result', {}).get('new_count', 0) > 0:
            dates.add(e['data']['result']['business_date'])
        elif e['kind'] == 'F3_CARRY_DECISION' and e['data'].get('result', {}).get('status') == 'POSTED':
            dates.add(e['data']['result']['cutoff'])
    ordered = sorted(dates)
    return {
        'status': 'CONFLICT' if len(ordered) > 1 else 'FIXED' if ordered else 'UNSET',
        'cutoff': ordered[0] if len(ordered) == 1 else '',
        'dates': ordered,
    }


def opening_cutoff_error(state, day):
    if state['status'] == 'CONFLICT':
        return (
            '历史已确认期初存在不同截止日（'
            + '、'.join(state['dates'])
            + '），待核原证；不能新增期初，不影响正常业务'
        )
    if state['cutoff'] and state['cutoff'] != day:
        return f'本仓期初已统一截止 {state["cutoff"]}，不能采用 {day}；请按原截止核对'
    return ''


def opening_physical_history(entries):
    # Include original posted identity, even after subsequent transfer, depletion or reversal.
    return {physical_key(e['data']) for e in entries.values() if e['kind'] == 'OPENING'}


def carry_pending_sources(entries):
    latest = {}
    for e in entries.values():
        if e['kind'] in {'F3_CARRY_DRAFT', 'F3_CARRY_DECISION'}:
            r = e['data']['result']
            latest[r['id']] = r
    return {
        source_key(line)
        for r in latest.values()
        if r['status'] == 'DRAFT'
        for line in [r, *r.get('inputs', [])]
    }


def fingerprint(row):
    return ops.digest(
        {
            key: row.get(key, '')
            for key in (
                *(key for key in HEADERS if key not in {'warehouse', 'bin_code'}),
                'source_no',
                'business_date',
                'location_id',
            )
        }
    )


def check_date(value):
    if value > business_now().date():
        raise HTTPException(422, '库存日期不能晚于北京时间今天')


def exact_quantity(value, label, *, allow_zero=False):
    if not re.fullmatch(r'\d+(?:\.\d{1,6})?', value):
        raise HTTPException(422, f'{label}请填写数字，最多六位小数')
    return ops.text(ops.quantity(value, label, allow_zero=allow_zero).normalize())


def opening_product(row, catalog, errors):
    matches = semi_master.catalog_matches(catalog, 'PRODUCT', row['item_code'])
    if len(matches) > 1:
        errors.append('产品编码对应多份资料，请先核对档案')
        return None
    if not matches:
        return None  # An unregistered historic item can be documented from its original paper.
    product = matches[0]
    if normalized(product['name']) != normalized(row['item_name']):
        errors.append('产品名称与基础资料不一致')
    if issue := semi_master.part_issue(row, product):
        errors.append(issue)
    return product


def check_catalog(row, catalog, errors):
    for field, kind in [('process_state', 'PROCESS_STATE'), ('unit', 'UNIT')]:
        matches = semi_master.catalog_matches(catalog, kind, row[field])
        if len(matches) > 1:
            errors.append(f'{HEADERS[field]}有多条同名资料，请在基础资料核对')
        elif matches:
            record = matches[0]
            if record['status'] != 'ACTIVE':
                errors.append(f'所填{HEADERS[field]}已停用')
            row[field] = record.get('ledger_name', record['name']) if kind == 'UNIT' else record['name']
    product = opening_product(row, catalog, errors)
    if product:
        if product['status'] != 'ACTIVE':
            errors.append('所填产品已停用')
        row.update(item_code=product['code'], item_name=product['name'])
        unit = (
            catalog.units.get(product.get('unit_code'))
            if isinstance(catalog, semi_master.CatalogIndex)
            else next(
                (r for r in catalog if r['kind'] == 'UNIT' and r['code'] == product.get('unit_code')), None
            )
        )
        if unit and (
            unit['status'] != 'ACTIVE'
            or normalized(unit.get('ledger_name', unit['name'])) != normalized(row['unit'])
        ):
            errors.append('原单位与产品已维护的启用单位不一致')


def make_preview(db, actor, filename, content_hash, parsed, cutoff, source_no, stock, entries):
    check_date(cutoff)
    source_no = source_no.strip()
    if not source_no:
        raise HTTPException(422, '请填写原始库存清单编号')
    catalog = semi_master.CatalogIndex(semi_master.catalog(db))
    places = {}
    for place in warehouse_locations.catalog(db, 'semi'):
        places.setdefault((voucher_key(place['warehouse']), voucher_key(place['code'])), []).append(place)
    previous = {source_key(e['data']): e['data'] for e in entries.values() if e['kind'] == 'OPENING'}
    recorded = {physical_key(batch) for batch in stock.values()} | opening_physical_history(entries)
    cutoff_state = opening_cutoff_state(entries)
    cutoff_error = opening_cutoff_error(cutoff_state, cutoff.isoformat())
    pending_sources = carry_pending_sources(entries)
    other_sources = {
        source_key(e['data'])
        for e in entries.values()
        if e['kind'] != 'OPENING' and e['data'].get('source_no') and e['data'].get('source_line')
    }
    source_rows, physical_rows, rows = {}, {}, []
    for index, raw in parsed:
        row = {key: display(raw.get(key)) for key in HEADERS}
        if isinstance(raw.get('quantity'), float):
            row['quantity'] = format(Decimal(str(raw['quantity'])), 'f')
        errors = [
            f'{HEADERS[key]}请按文本格式填写'
            for key in TEXT_KEYS
            if raw.get(key) is not None and not isinstance(raw[key], str)
        ]
        if cutoff_error:
            errors.append(cutoff_error)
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
        candidates = places.get((voucher_key(row['warehouse']), voucher_key(row['bin_code'])), [])
        exact = [r for r in candidates if (r['warehouse'], r['code']) == (row['warehouse'], row['bin_code'])]
        matched = exact or candidates
        place = matched[0] if len(matched) == 1 else None
        if len(matched) > 1:
            errors.append('仓库和仓位对应多份资料，请按原仓库及原仓位编码核对')
        elif not place or place['status'] != 'ACTIVE':
            errors.append('仓库和仓位必须对应半成品仓已启用的正式仓位')
        else:
            row.update(location=place['label'], location_id=place['id'], location_snapshot=place)
        check_catalog(row, catalog, errors)
        result = {'row_number': index, 'data': row, 'action': 'NEW', 'errors': errors}
        rows.append(result)
        source = source_key(row)
        physical = physical_key(row)
        for known, key, label, complete in (
            (source_rows, source, '来源行号', row['source_line']),
            (physical_rows, physical, '实物批次', all(physical)),
        ):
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
                if not old.get('opening_carry') and fingerprint(row) == fingerprint(old):
                    result['action'] = 'SKIP'
                else:
                    errors.append('同一来源行已登记不同内容，请通过库存盘点核对差异')
            elif source in other_sources or source in pending_sources:
                errors.append('同一来源行已有原业务或待复核开账记录，请查原单，不得更换入口重复登记')
            elif physical in recorded:
                errors.append('该实物批次已有库存记录，请通过库存盘点核对，不能重复导入期初')
    for row in rows:
        if row['errors']:
            row['action'] = 'ERROR'
    token = ops.digest(
        [
            'semi-opening',
            str(actor.id),
            filename,
            content_hash,
            source_no,
            cutoff.isoformat(),
            ops.ledger_sequence(db, 'semi'),
            rows,
        ]
    )
    return dict(
        filename=filename,
        rows=rows,
        token=token,
        source_no=source_no,
        business_date=cutoff.isoformat(),
        cutoff_state=cutoff_state,
        new_count=sum(r['action'] == 'NEW' for r in rows),
        skip_count=sum(r['action'] == 'SKIP' for r in rows),
        error_count=sum(r['action'] == 'ERROR' for r in rows),
    )


def preview(db, actor, name, content, cutoff, source_no):
    filename = clean_filename(name)
    parsed = parse(filename, content)
    with ops.read_snapshot(db) as reader:
        ops.ensure_schema(reader, 'semi')
        stock, entries = ops.projection(reader, 'semi')
        return make_preview(
            reader, actor, filename, sha256(content).hexdigest(), parsed, cutoff, source_no, stock, entries
        )


def idempotent(db, request_id, signature, kind):
    row = db.scalar(
        select(WarehouseOperation).where(
            WarehouseOperation.factory_id == ops.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.request_id == str(request_id),
        )
    )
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
        entry = dict(
            id=identifier,
            kind=kind,
            business_date=day,
            data=body,
            sequence=self.sequence,
            actor_name=self.actor.display_name,
            occurred_at=at,
        )
        ops.apply_entry(stock, entries, entry, 'semi')
        self.db.add(
            WarehouseOperation(
                id=identifier,
                factory_id=ops.FACTORY,
                warehouse='semi',
                sequence=self.sequence,
                request_id=str(request_id),
                request_hash=signature,
                kind=kind,
                business_date=day,
                payload_json=ops.dump(body),
                actor_id=self.actor.id,
                actor_name=self.actor.display_name,
                occurred_at=at,
            )
        )


def apply_opening(db, actor, name, content, cutoff, source_no, request_id, token, confirmed):
    filename = clean_filename(name)
    content_hash = sha256(content).hexdigest()
    signature = ops.digest(
        [
            'semi-opening-import',
            str(actor.id),
            filename,
            content_hash,
            cutoff.isoformat(),
            source_no.strip(),
            token,
            confirmed,
        ]
    )
    parsed = parse(filename, content)
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, request_id, signature, 'OPENING_IMPORT')
        if prior is not None:
            return prior
        stock, entries = ops.projection(db, 'semi')
        prevent_locked(locked_months(entries.values()), cutoff.isoformat())
        conflict = opening_cutoff_error(opening_cutoff_state(entries), cutoff.isoformat())
        if conflict:
            raise HTTPException(409, conflict)
        review = make_preview(db, actor, filename, content_hash, parsed, cutoff, source_no, stock, entries)
        if not compare_digest(token, review['token']):
            raise HTTPException(409, '文件、日期或仓库记录已变化，请重新预览')
        if not confirmed or review['error_count'] or not review['rows']:
            raise HTTPException(422, '请修正全部报错并完成预览核对，再确认整批入账')
        for row in review['rows']:
            if row['action'] == 'NEW':
                body = {
                    **row['data'],
                    'allocations': [],
                    'source_system': 'OPENING',
                    'roll_no': '',
                    'material_category': 'FABRIC',
                    'import_source': {
                        'filename': filename,
                        'sheet': '期初库存',
                        'row_number': row['row_number'],
                        'file_sha256': content_hash,
                    },
                }
                writer.append(
                    stock,
                    entries,
                    'OPENING',
                    body,
                    cutoff.isoformat(),
                    uuid5(request_id, f'opening-{row["row_number"]}'),
                    signature,
                )
        result = {
            key: review[key] for key in ('source_no', 'business_date', 'filename', 'new_count', 'skip_count')
        }
        # Older clients may confirm an all-skipped preview. Keep their zero result, without
        # creating a fictitious batch or advancing the ledger. A lost original response
        # has already been resolved by idempotent() before revalidating the preview.
        if not review['new_count']:
            db.rollback()
            return {
                **result,
                'batch_no': '',
                'imported_at': '',
                'actor_name': '',
                'sheet': '期初库存',
                'rows': [
                    dict(row_number=r['row_number'], source_line=r['data']['source_line'], action=r['action'])
                    for r in review['rows']
                ],
            }
        result.update(
            batch_no=f'QC-{writer.now:%Y%m%d}-{writer.sequence + 1:02d}',
            imported_at=writer.now.isoformat(),
            actor_name=actor.display_name,
            file_sha256=content_hash,
            sheet='期初库存',
            rows=[
                dict(row_number=r['row_number'], source_line=r['data']['source_line'], action=r['action'])
                for r in review['rows']
            ],
        )
        writer.append(
            stock, entries, 'OPENING_IMPORT', {'result': result}, cutoff.isoformat(), request_id, signature
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def counts(entries):
    return {
        row['data']['result']['count_no']: row['data']['result']
        for row in entries.values()
        if row['kind'] in COUNT_META
    }


def count_evidence(entries):
    """Any saved actual (including explicit zero) or submitted/post evidence is irreversible for deferral eligibility."""
    return {
        d['count_no']
        for row in entries.values()
        if row['kind'] in COUNT_META
        for d in [row['data']['result']]
        if d.get('ever_counted')
        or d.get('status') in ('PENDING', 'POSTED')
        or any(material_line.get('actual', '') != '' for material_line in d.get('lines', []))
    }


def next_month_day(day):
    d = date.fromisoformat(day)
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1).isoformat()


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
    return [
        line['batch_id']
        for line in document['lines']
        if current_tokens[line['batch_id']] != document['batch_tokens'][line['batch_id']]
    ]


def reversed_count_ids(document, entries):
    return [
        line['batch_id'] for line in document['lines'] if entries.get(line['batch_id'], {}).get('reversed')
    ]


def eligible(stock, entries, places):
    references = semi_handoffs.batch_references(stock, entries)
    return {
        identifier: {
            **batch,
            'semi_origin': references.get(batch.get('source_document'), {}),
            'warehouse_name': places[batch['location_id']]['warehouse'],
            'location_label': places[batch['location_id']]['label'],
            'batch_bucket': semi_handoffs.bucket(batch),
        }
        for identifier, batch in stock.items()
        if batch.get('location_id') in places and not entries[identifier].get('reversed')
    }


def count_lines(stock, entries, places, ids):
    if len(set(ids)) != len(ids):
        raise HTTPException(422, '同一批次只能选择一次')
    rows = eligible(stock, entries, places)
    if any(identifier not in rows for identifier in ids):
        raise HTTPException(409, '所选批次已冲销或未核实正式仓位，请重新选择')
    return [dict(batch_id=identifier, snapshot=rows[identifier], actual='', reason='') for identifier in ids]


def resolve_legacy_owners(db, entries, documents):
    missing = {d['count_no']: d for d in documents if not d.get('owner_id')}
    if not missing:
        return
    # Use decoded original events we already projected; query only their immutable
    # actor columns, with bounded IN batches, not duplicate full snapshots.
    originals = {}
    for entry in entries.values():
        if entry['kind'] == 'STOCKTAKE_DRAFT':
            ref = entry['data'].get('result', {}).get('count_no')
            if ref in missing and ref not in originals:
                originals[ref] = entry['id']
    lookup = {identifier: missing[ref] for ref, identifier in originals.items()}
    ids = list(lookup)
    for start in range(0, len(ids), 500):
        statement = select(
            WarehouseOperation.id, WarehouseOperation.actor_id, WarehouseOperation.actor_name
        ).where(
            WarehouseOperation.factory_id == ops.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.kind == 'STOCKTAKE_DRAFT',
            WarehouseOperation.id.in_(ids[start : start + 500]),
        )
        for row in db.execute(statement):
            lookup[row.id].update(owner_id=str(row.actor_id), owner_name=row.actor_name)


def opening_summary(db, actor):
    # Admission and history for Excel need neither live inventory nor individual staff counts.
    statement = (
        select(
            WarehouseOperation.id,
            WarehouseOperation.kind,
            WarehouseOperation.business_date,
            WarehouseOperation.payload_json,
        )
        .where(
            WarehouseOperation.factory_id == ops.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.kind.in_(PERIOD_META | {'OPENING', 'OPENING_IMPORT', 'F3_CARRY_DECISION'}),
        )
        .order_by(WarehouseOperation.sequence)
    )
    entries = {
        row.id: {
            'kind': row.kind,
            'business_date': row.business_date,
            'data': json.loads(row.payload_json) if row.kind != 'OPENING' else {},
        }
        for row in db.execute(statement)
    }
    return dict(
        cutoff_state=opening_cutoff_state(entries),
        openings=[
            row['data']['result']
            for row in reversed(list(entries.values()))
            if row['kind'] == 'OPENING_IMPORT'
        ],
        counts=[],
        batches=[],
        actor_id=str(actor.id) if actor else '',
        assignees=[],
        locked_months=sorted(locked_months(entries.values())),
    )


def workspace(db, actor=None, section=None):
    ops.ensure_schema(db, 'semi')
    if section == 'opening':
        return opening_summary(db, actor)
    stock, entries = ops.projection(db, 'semi')
    documents = list(counts(entries).values())
    resolve_legacy_owners(db, entries, documents)
    open_ids = {
        line['batch_id']
        for doc in documents
        if doc['status'] in {'DRAFT', 'PENDING'}
        for line in doc['lines']
    }
    tokens = count_tokens(stock, entries, open_ids)
    places = {r['id']: r for r in warehouse_locations.catalog(db, 'semi')}
    evidenced = count_evidence(entries)
    result = [
        dict(
            count_view(doc),
            ever_counted=doc['count_no'] in evidenced,
            reversed_batch_ids=reversed_count_ids(doc, entries)
            if doc['status'] in {'DRAFT', 'PENDING'}
            else [],
            changed_batch_ids=changed_batches(doc, tokens) if doc['status'] in {'DRAFT', 'PENDING'} else [],
        )
        for doc in reversed(documents)
    ]
    return dict(
        cutoff_state=opening_cutoff_state(entries),
        openings=[]
        if section == 'counts'
        else [
            row['data']['result']
            for row in reversed(list(entries.values()))
            if row['kind'] == 'OPENING_IMPORT'
        ],
        counts=result,
        batches=list(eligible(stock, entries, places).values()),
        actor_id=str(actor.id) if actor else '',
        assignees=[],
        locked_months=sorted(locked_months(entries.values())),
    )


def count_assignees(db, actor, query):
    from app.services.semi_assignees import choices

    return choices(db, actor, query, 'operate')


def count_view(document):
    return {key: value for key, value in document.items() if key != 'batch_tokens'}


def record_count(db, writer, stock, entries, document, action, day, reason, request_id, signature):
    document['events'].append(
        dict(
            action=action,
            actor_name=writer.actor.display_name,
            at=writer.now.isoformat(),
            reason=reason,
            actor_id=str(writer.actor.id),
            **({'removed_lines': document.pop('_removed_lines')} if '_removed_lines' in document else {}),
            before_status=document.pop('_before_status', ''),
            after_status=document['status'],
            before_owner=document.pop('_before_owner', ''),
            after_owner=document.get('owner_name', ''),
            before_owner_id=document.pop('_before_owner_id', ''),
            after_owner_id=document.get('owner_id', ''),
            before_owner_username=document.pop('_before_owner_username', ''),
            after_owner_username=document.get('owner_username', ''),
        )
    )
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
        for existing in counts(entries).values():
            if existing['status'] in {'DRAFT', 'PENDING'} and any(
                line['batch_id'] in payload.batch_ids for line in existing['lines']
            ):
                raise HTTPException(409, f'所选批次已有未完盘点单 {existing["count_no"]}，请打开原盘点单')
        prefix = f'PD-{writer.now:%Y%m%d}-'
        number = 1 + max(
            (int(key.rsplit('-', 1)[1]) for key in counts(entries) if key.startswith(prefix)), default=0
        )
        document = dict(
            count_no=f'{prefix}{number:02d}',
            business_date=day,
            status='DRAFT',
            revision=1,
            created_at=writer.now.isoformat(),
            actor_name=actor.display_name,
            owner_id=str(actor.id),
            owner_name=actor.display_name,
            owner_username=actor.username,
            reason=payload.reason,
            count_scope='BATCHES_V1',
            lines=count_lines(stock, entries, places, payload.batch_ids),
            batch_tokens=count_tokens(stock, entries, payload.batch_ids),
            events=[],
        )
        return record_count(
            db, writer, stock, entries, document, 'DRAFT', day, payload.reason, payload.request_id, signature
        )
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
        body = dict(
            batch_id=batch['id'],
            quantity=ops.text(difference),
            book_quantity=batch['quantity'],
            actual_quantity=line['actual'],
            source_no=document['count_no'],
            source_line=str(index),
            reason=line['reason'],
            allocations=[],
            batch_bucket=semi_handoffs.bucket(batch),
            quality_status=batch['quality_status'],
        )
        writer.append(
            stock, entries, 'STOCKTAKE', body, day, uuid5(payload.request_id, f'count-{index}'), signature
        )
        line['difference'] = body['quantity']
    document.update(status='POSTED', posted_on=day)


def act_count(db, actor, identifier, payload, *, can_operate=True, can_correct=False):
    event = 'STOCKTAKE_' + payload.action
    data = payload.model_dump(mode='json')
    # Existing F1 requests used the identical fields except these added defaults.
    if not data['target_id']:
        data.pop('target_id')
    if not data['review_pending']:
        data.pop('review_pending')
    if not data['remove_reversed_ids']:
        data.pop('remove_reversed_ids')
    elif payload.action != 'REFRESH':
        raise HTTPException(422, '仅更新账面时可确认移出已冲销批次')
    signature = ops.digest([event, identifier, str(actor.id), data])
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, payload.request_id, signature, event)
        if prior is not None:
            return count_view(prior)
        stock, entries = ops.projection(db, 'semi')
        document = deepcopy(counts(entries).get(identifier))
        if not document:
            raise HTTPException(404, '未找到本仓盘点单')
        if document['revision'] != payload.expected_revision:
            raise HTTPException(409, '盘点单已变化，请重新打开')
        status = document['status']
        action = payload.action
        # Legacy drafts lack an owner ID; resolve from immutable creation row, never from a display name.
        resolve_legacy_owners(db, entries, [document])
        owner = document.get('owner_id') == str(actor.id)
        check_date(payload.business_date)
        day = payload.business_date.isoformat()
        if (
            action in {'HANDOVER', 'RETURN', 'REVIEW', 'DEFER'} or action == 'POST' and status == 'PENDING'
        ) and day != document['business_date']:
            raise HTTPException(409, '原盘点单日期不可在本动作中更改，请退回核对')
        # A locked-month review is metadata-only, not a correction of stock or a signed archive.
        if action != 'REVIEW':
            prevent_locked(locked_months(entries.values()), document['business_date'], day)
        if action != 'DEFER' and day[:7] != document['business_date'][:7]:
            raise HTTPException(409, '禁止普通改日跨月；未实盘原单须由主管留因延期至下月')
        if action in {'DEFER', 'REVIEW'} and (payload.lines or payload.target_id or payload.review_pending):
            raise HTTPException(422, '延期或复核仅接受结论/原因，不允许夹带实盘、转交或调整值')
        document['_before_status'] = status
        document['_before_owner'] = document.get('owner_name', '')
        document['_before_owner_id'] = document.get('owner_id', '')
        document['_before_owner_username'] = document.get('owner_username', '')
        event_day = day
        if action == 'DEFER':
            if not can_correct:
                raise HTTPException(403, '仅主管可确认未实盘延期')
            if (
                status != 'DRAFT'
                or identifier in count_evidence(entries)
                or not payload.confirmed
                or not payload.reason
            ):
                raise HTTPException(409, '只可明确确认确实未实盘且从未填写实盘的草稿，填写延期理由')
            target = next_month_day(day)
            prevent_locked(locked_months(entries.values()), target)
            document.setdefault('deferrals', []).append(
                dict(
                    from_month=day[:7],
                    to_month=target[:7],
                    from_date=day,
                    to_date=target,
                    reason=payload.reason,
                    actor_id=str(actor.id),
                    actor_name=actor.display_name,
                    at=writer.now.isoformat(),
                )
            )
            # Effective assignment in the original period, actual recorded time retained separately.
            # New business dates remain actual once the deferred original is counted.
            day = target
        elif action == 'HANDOVER':
            if not can_correct:
                raise HTTPException(403, '仅主管可转交盘点')
            if status != 'DRAFT':
                raise HTTPException(409, '仅草稿可转交，待批须先退回')
            if not payload.reason or not payload.target_id:
                raise HTTPException(422, '请填写转交对象和原因')
            from app.services.identity_policy import fresh_actor
            from app.services.auth import can

            target = fresh_actor(db, payload.target_id)
            if not all(
                can(target, f'semi_operations:{p}', ops.FACTORY, 'pmc-warehouse') for p in ('read', 'operate')
            ):
                raise HTTPException(403, '接收人须有同厂半成品仓经办权限')
            if str(target.id) == document.get('owner_id'):
                raise HTTPException(422, '该账号已负责本单')
            document.update(
                owner_id=str(target.id), owner_name=target.display_name, owner_username=target.username
            )
        elif action == 'RETURN':
            if not can_correct:
                raise HTTPException(403, '仅主管可退回')
            if status != 'PENDING' or not payload.reason:
                raise HTTPException(409, '只可填写原因退回待批盘点')
            document['status'] = 'DRAFT'
        elif action == 'REVIEW':
            if not can_correct:
                raise HTTPException(403, '仅主管可复核')
            if status != 'POSTED' or not document.get('review_pending') or not payload.reason:
                raise HTTPException(409, '原单无待复核差异或未填写结论')
            document.update(review_pending=False, review_conclusion=payload.reason)
        elif action == 'POST':
            if not can_correct:
                raise HTTPException(403, '仅主管可确认过账')
            if status not in {'DRAFT', 'PENDING'} or status == 'DRAFT' and not owner:
                raise HTTPException(409, '请由负责人提交待批，或主管自盘自过')
            if status == 'DRAFT':
                save_lines(document, payload.lines, posting=True)
            elif payload.lines and [
                (material_line.batch_id, material_line.actual, material_line.reason)
                for material_line in payload.lines
            ] != [
                (material_line['batch_id'], material_line['actual'], material_line['reason'])
                for material_line in document['lines']
            ]:
                raise HTTPException(409, '待批单实盘不可改，请退回负责人')
            post_count(writer, stock, entries, document, day, payload, signature)
            document['review_pending'] = bool(
                payload.review_pending
                and any(ops.decimal(material_line['difference']) for material_line in document['lines'])
            )
        else:
            if not can_operate or not owner:
                raise HTTPException(403, '仅盘点负责人可办理草稿')
            if status != 'DRAFT':
                raise HTTPException(409, '待批须先退回，已结束不可修改')
            if action == 'REFRESH':
                if payload.lines:
                    save_lines(document, payload.lines, posting=False)
                # Check the exact set again at submission. A normal refresh must
                # never silently reduce the scope, even if another batch was just reversed.
                removed = set(reversed_count_ids(document, entries))
                if removed != set(payload.remove_reversed_ids) or len(payload.remove_reversed_ids) != len(
                    removed
                ):
                    raise HTTPException(409, '原批次冲销情况有变，请重新核对并明确移出已冲销批次')
                if removed:
                    if len(document['lines']) == len(removed):
                        raise HTTPException(409, '全部批次已冲销，请核对后取消原盘点单')
                    document['_removed_lines'] = [
                        material_line
                        for material_line in document['lines']
                        if material_line['batch_id'] in removed
                    ]
                    document['lines'] = [
                        material_line
                        for material_line in document['lines']
                        if material_line['batch_id'] not in removed
                    ]
                ids = [material_line['batch_id'] for material_line in document['lines']]
                tokens = count_tokens(stock, entries, ids)
                changed = set(changed_batches(document, tokens))
                places = {r['id']: r for r in warehouse_locations.catalog(db, 'semi')}
                fresh = {
                    material_line['batch_id']: material_line
                    for material_line in count_lines(stock, entries, places, ids)
                }
                document.update(
                    lines=[
                        fresh[material_line['batch_id']]
                        if material_line['batch_id'] in changed
                        else material_line
                        for material_line in document['lines']
                    ],
                    batch_tokens=tokens,
                )
            elif action == 'CANCEL':
                if not payload.reason:
                    raise HTTPException(422, '请填写取消原因')
                document['status'] = 'CANCELLED'
            else:
                save_lines(document, payload.lines, posting=action == 'SUBMIT')
                if action == 'SUBMIT':
                    if not payload.confirmed:
                        raise HTTPException(422, '请确认实盘')
                    if changed_batches(
                        document,
                        count_tokens(
                            stock, entries, [material_line['batch_id'] for material_line in document['lines']]
                        ),
                    ):
                        raise HTTPException(409, '账面已变化，请更新账面并重盘')
                    for material_line in document['lines']:
                        if (
                            ops.decimal(material_line['actual'])
                            != ops.decimal(material_line['snapshot']['quantity'])
                            and not material_line['reason']
                        ):
                            raise HTTPException(422, '盈亏须逐行填写差异原因')
                    document['status'] = 'PENDING'
        if any(
            material_line.get('actual', '') != ''
            for material_line in document['lines'] + document.get('_removed_lines', [])
        ) or status in {'PENDING', 'POSTED'}:
            document['ever_counted'] = True
        document.update(revision=document['revision'] + 1, business_date=day)
        return record_count(
            db,
            writer,
            stock,
            entries,
            document,
            action,
            event_day,
            payload.reason,
            payload.request_id,
            signature,
        )
    except Exception:
        db.rollback()
        raise
