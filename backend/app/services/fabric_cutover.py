"""One preview, one reconciled workbook and one atomic live-account cutover."""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import PurePath

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.models.warehouse_operations import WarehouseOperation
from app.services import fabric_inventory_setup as setup, fabric_periods as periods, warehouse_operations as wh
from app.services.fabric_cutover_posting import MASTER_TYPES, Posting, number, require
from app.services.fabric_cutover_workbook import (
    CHECK_KINDS, CHECKLIST, IN_TRANSIT, LOCATION, MANIFEST, MATERIAL, OPENING, PROCESSOR, SUBCONTRACT, SUPPLIER, UNIT, read,
)
from app.services.fabric_procurement_parser import digest, dump

ORDER = (UNIT, SUPPLIER, PROCESSOR, MATERIAL, LOCATION, OPENING, IN_TRANSIT, SUBCONTRACT, CHECKLIST)
OPERATIONS_ROOT = '/modules/pmc-warehouse/fabric-warehouse'
FACTORY_QUERY = '?factory=huakang-c'


def link(path, **query):
    from urllib.parse import urlencode

    return f'{OPERATIONS_ROOT}/{path}{FACTORY_QUERY}&{urlencode(query)}'


def target_link(row, import_id):
    if row.sheet == OPENING:
        return link('inventory', view='opening', opening=import_id)
    if row.sheet == IN_TRANSIT:
        return link('receipts', view='pending', purchase_id=row.result['target'])
    if row.sheet == SUBCONTRACT:
        return link('inventory', view='subcontract', subcontract_id=row.result['target'])
    if row.sheet in (UNIT, SUPPLIER, MATERIAL, LOCATION, PROCESSOR):
        views = {UNIT: 'units', SUPPLIER: 'suppliers', MATERIAL: 'items', LOCATION: 'locations', PROCESSOR: 'processors'}
        return link('master', view=views[row.sheet])
    return row.result.get('href', '')


def actual_checklist(entries, cutoff):
    from app.services import fabric_month_close, fabric_roll_issues as rolls

    result = {kind: {} for kind in CHECK_KINDS}
    for row in fabric_month_close.pending_replacements(entries, cutoff.isoformat(), ''):
        result['已退待补'][row['id']] = dict(quantity=row['pending'], voucher=row['source_no'],
            href=link('inventory', view='movements', record=row['id']))
    for key, issue in entries.items():
        if issue['kind'] != 'ISSUE' or issue.get('reversed'):
            continue
        request = entries.get(issue['data'].get('original_id'), {}).get('data', {})
        cutting = request.get('cutting_request')
        if not cutting:
            continue
        balance = wh.decimal(issue['data']['quantity']) - wh.decimal(issue.get('cutting_received_quantity'))
        if balance > 0:
            result['裁床已发未签'][key] = dict(quantity=wh.text(balance), voucher=issue['data'].get('source_no', ''),
                href=link('inventory', view='movements', record=key))
    decisions = {entry['data'].get('approval_id') for entry in entries.values() if entry['kind'] == rolls.DECISION}
    for key, entry in entries.items():
        if entry['kind'] == rolls.APPROVAL and key not in decisions:
            result['待审业务'][key] = dict(quantity='1', voucher=key,
                href=link('overview', application=key, view='pending', fabric_approval_mode='review'))
    return result


def reconcile_checklist(row, known, seen, posting):
    fields = row.values
    kind, identity, resolution = (fields[name] for name in ('kind', 'reference', 'resolution'))
    require(kind in CHECK_KINDS, '事项须填写已退待补、裁床已发未签或待审业务')
    require(fields['voucher'] and identity, '请填写原凭证并提供结清凭据或系统原单 ID')
    quantity = number(fields['quantity'], '未办数量', zero=True)
    if resolution == '期初承接':
        require(quantity > 0 and kind != '待审业务', '期初承接须有正数余额。待审业务须关联现行审批或在旧账完成。')
        target = posting.followup(row, quantity)
        return dict(action='VERIFIED', target=target, href=link('inventory', view='movements', record=target))
    if resolution == '旧账已清':
        require(quantity == 0 and bool(fields['remark']), '旧账已清须填零及结清核对备注')
        require(identity not in known[kind] and not any(
            item['voucher'] == fields['voucher'] for item in known[kind].values()), '系统仍有未办余额，不能按旧账已清处理')
        return dict(action='VERIFIED')
    require(resolution == '系统接续', '接续方式须填写系统接续或旧账已清')
    original = known[kind].get(identity)
    require(original is not None and (kind, identity) not in seen, '原单不在切账未办清单，或已在本工作簿核对')
    require(quantity == Decimal(original['quantity']), '未办数量与系统原单不符')
    require(fields['voucher'] in {identity, original['voucher']}, '原凭证号与当前系统单不符')
    seen.add((kind, identity))
    return dict(action='VERIFIED', target=identity, href=original['href'])


def saved_imports(entries):
    return [entry['data']['cutover'] for entry in entries.values()
            if entry['kind'] == 'OPENING_IMPORT' and entry['data'].get('cutover')]


def details(db, identifier):
    record = db.scalar(select(WarehouseOperation).where(WarehouseOperation.id == identifier, WarehouseOperation.factory_id == wh.FACTORY,
                                                       WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind == 'OPENING_IMPORT'))
    body = json.loads(record.payload_json).get('cutover') if record else None
    if not body:
        raise HTTPException(404, '找不到活账切账批次')
    return body


def paginate(payload, page, size, action='ALL'):
    rows = payload.get('rows', [])
    if action != 'ALL':
        rows = [row for row in rows if row['action'] == action]
    return {**payload, 'rows': rows[(page - 1) * size: page * size], 'visible_total': len(rows)}


def reconcile(db, actor, state, cutoff, source_no, filename, records, signature, request_id, token, confirmations, commit):
    setup.check_date(cutoff)
    require(bool(source_no.strip()), '请填写切账批次编号')
    current = periods.load(db)
    periods.require_ready(current)
    current.guard(cutoff.isoformat()[:7])
    if commit:
        require(set(confirmations) == set(CHECK_KINDS), '请逐项确认切账防漏清单')
    stock, entries = wh.projection(db, 'fabric', periods=current)
    before = saved_imports(entries)
    previous_ids = {item['source_id'] for batch in before for item in batch['rows'] if item['source_id']}
    reserved = any(batch['source_no'] == source_no for batch in before)
    require(not reserved, '该切账批次已经入账，请核对原批次')
    _, as_of = wh.projection(db, 'fabric', through=cutoff.isoformat(), periods=current)
    known = actual_checklist(as_of, cutoff)
    header = setup.append(db, actor, stock, entries, 'OPENING_IMPORT', {}, cutoff, request_id, signature)
    posting = Posting(db, actor, state, stock, entries, cutoff, source_no, header.id)
    stage = {**{name: posting.master for name in MASTER_TYPES}, PROCESSOR: posting.processor,
             OPENING: posting.opening, IN_TRANSIT: posting.in_transit}
    seen = set()
    previous_rows = Counter((row.sheet, row.values.get('code', '').casefold()) for row in records
                            if row.sheet in (*MASTER_TYPES, PROCESSOR) and row.values)
    for sheet in ORDER:
        groups = defaultdict(list)
        for row in (item for item in records if item.sheet == sheet and item.values):
            primary = row.values.get('code', '').casefold()
            identity = row.values['source_id']
            if identity in previous_ids:
                row.errors.append('来源 ID 已在其他切账批次记账')
            if previous_rows[sheet, primary] > 1:
                row.errors.append('同类资料编码重复')
            if row.errors:
                continue
            try:
                if sheet == CHECKLIST:
                    row.result = reconcile_checklist(row, known, seen, posting)
                elif sheet == SUBCONTRACT:
                    groups[row.values['voucher'].casefold()].append(posting.subcontract_part(row))
                else:
                    row.result = stage[sheet](row)
            except HTTPException as error:
                if error.status_code >= 500:
                    raise
                row.errors.append(str(error.detail))
            except ValidationError as error:
                row.errors.extend(f"{'.'.join(str(key) for key in issue['loc'])}：{issue['msg']}" for issue in error.errors())
        for voucher, parts in groups.items():
            try:
                siblings = [item for item in records if item.sheet == SUBCONTRACT and item.values
                            and item.values['voucher'].casefold() == voucher]
                require(not any(item.errors for item in siblings), '同一张委外单还有其他来源行待修正')
                result = posting.subcontract(parts)
                for part in parts:
                    part['row'].result = result
            except HTTPException as error:
                if error.status_code >= 500:
                    raise
                for part in parts:
                    part['row'].errors.append(str(error.detail))
    rows = [row.public() for row in records if row.sheet != MANIFEST or row.errors]
    for row in rows:
        if not commit:
            row['target'] = ''
    missing = [dict(kind=kind, reference=identity, **details) for kind, items in known.items()
               for identity, details in items.items() if (kind, identity) not in seen]
    issues = sum(bool(row['errors']) for row in rows) + len(missing)
    totals = Counter(row['action'] for row in rows)
    counts = {sheet: dict(rows=sum(row['sheet'] == sheet for row in rows),
                          errors=sum(row['sheet'] == sheet and row['action'] == 'ERROR' for row in rows)) for sheet in ORDER}
    payload = dict(source_no=source_no, filename=filename, cutoff=cutoff.isoformat(), counts=counts, totals=dict(totals),
                   error_count=issues, token=token, rows=rows, missing=missing)
    if not commit:
        return payload
    if issues:
        raise HTTPException(422, '请修正工作簿全部错误并核对三类未办凭证，本次未导入任何活账')
    for original, persistent in zip((row for row in records if row.sheet != MANIFEST or row.errors), rows, strict=True):
        if original.result:
            persistent['href'] = target_link(original, header.id)
    if posting.purchase_import:
        pending = counts[IN_TRANSIT]['rows']
        batch = posting.purchase_import
        batch.result_json = dump(dict(id=batch.id, kind='CUTOVER_SOURCE', scope='PENDING', source_name=batch.source_name,
            occurred_at=batch.occurred_at, actor_name=actor.display_name, sequence=state.revision + 1,
            counts=dict(total=pending, new=pending, pending=pending, returned=0, updated=0, unchanged=0, blocked=0, warnings=0),
            stock_posted=False))
    payload.update(id=header.id, actor_name=actor.display_name, occurred_at=header.occurred_at, confirmations=list(CHECK_KINDS))
    opening_totals = defaultdict(Decimal)
    for row in posting.openings:
        opening_totals[row['unit']] += Decimal(row['quantity'])
    header.payload_json = dump({'cutover': payload, 'result': dict(id=header.id, business_date=cutoff.isoformat(),
        source_no=source_no, filename=filename, actor_name=actor.display_name, posted_count=len(posting.openings), skipped_count=0,
        rows=posting.openings, batch_ids=[row['target'] for row in posting.openings],
        totals={unit: wh.text(quantity) for unit, quantity in opening_totals.items()})})
    state.revision += 1
    db.commit()
    return payload


def run(db, actor, content, filename, cutoff, source_no, request_id, *, expected_token='', confirmations=(),
        commit=False, page=1, size=50, action='ALL'):
    wh.ensure_schema(db)
    filename = PurePath(filename.replace(chr(92), '/')).name
    source_no = source_no.strip()
    key = sha256(content).hexdigest()
    signature = digest(['fabric-cutover-v1', actor.id, key, cutoff.isoformat(), source_no, expected_token, sorted(confirmations)])
    records = read(content, filename)
    try:
        state = wh.procurement.lock_factory(db)
        if commit:
            original = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
                WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id == str(request_id)))
            if original:
                if original.request_hash != signature or original.actor_id != actor.id:
                    raise HTTPException(409, '原请求号已用于其他操作')
                result = details(db, original.id)
                db.rollback()
                return paginate(result, page, size)
        current = periods.load(db)
        token = digest(['fabric-cutover-v1', actor.id, key, cutoff.isoformat(), source_no, state.revision,
                        current.view(cutoff.isoformat()[:7])])
        if commit and expected_token != token:
            raise HTTPException(409, '文件或仓库数据已变化，请重新预览核对')
        result = reconcile(db, actor, state, cutoff, source_no, filename, records, signature,
                           request_id, token, confirmations, commit)
        if not commit:
            db.rollback()
        return paginate(result, page, size, action)
    except Exception:
        db.rollback()
        raise


def history(db):
    rows = db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind == 'OPENING_IMPORT')
        .order_by(WarehouseOperation.sequence.desc()))
    return [{key: record[key] for key in ('id', 'cutoff', 'source_no', 'filename', 'actor_name', 'occurred_at', 'totals')}
            for row in rows if (record := json.loads(row.payload_json).get('cutover'))]


def request_status(db, actor, request_id):
    row = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind == 'OPENING_IMPORT',
        WarehouseOperation.actor_id == actor.id, WarehouseOperation.request_id == str(request_id)))
    record = json.loads(row.payload_json).get('cutover') if row else None
    return {'id': record['id'] if record else None}
