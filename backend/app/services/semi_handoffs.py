"""Semi-finished warehouse handoffs projected from the append-only ledger."""

import copy
from decimal import Decimal

from fastapi import HTTPException

from app.services import semi_stock_controls as stock_controls


NORMAL = 'NORMAL'
DEFECT = 'DEFECT_PENDING'
CLOSURES = {
    'REQUEST_CLOSE': 'REQUEST',
    'REWORK_CLOSE': 'REWORK_SEND',
    'TASK_CLOSE': 'TASK',
    'PACK_CLOSE': 'PACK_SEND',
}
NEW_KINDS = (
    {'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN', 'RELEASE_LINK', 'PROCESS_ARRIVAL'}
    | (CLOSURES.keys() - {'REQUEST_CLOSE'})
    | stock_controls.KINDS
)
CREATES_BATCH = {'DEFECT_RETURN', 'REWORK_RETURN', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN'}
CORRECTABLE = (
    CREATES_BATCH | {'REWORK_SEND', 'PACK_RECEIVE', 'TASK', 'PROCESS_ARRIVAL', 'REQUEST'} | CLOSURES.keys()
)
REFERENCES = (
    'batch_id',
    'original_id',
    'task_id',
    'rework_root_id',
    'arrival_id',
    'supplement_of',
    'pack_sign_id',
    'pack_return_notice_id',
)


def reference_ids(row):
    # A fenced, unexecuted request records the complete original content only
    # for request identity. It is not an actual send, arrival, receipt or dependency.
    if row['kind'] in {'COMMAND_ABANDONED', 'F3_REVIEW_REQUEST', 'F3_REVIEW_DECISION', 'F3_REVIEW_EXECUTION'}:
        return set()
    return {row['data'].get(key) for key in REFERENCES} | {
        line.get('send_id') for line in row['data'].get('processing_allocations', [])
    }


def balance(row, *used, total='quantity'):
    from app.services import warehouse_operations as wh

    initial = row['data'][total] if total == 'quantity' else row.get(total, '0')
    return wh.decimal(initial) - sum(wh.decimal(row.get(field, '0')) for field in used)


def adjust(row, field, amount):
    from app.services import warehouse_operations as wh

    row[field] = wh.text(wh.decimal(row.get(field, '0')) + amount)


def bucket(batch):
    return batch.get('batch_bucket', NORMAL)


def batch_references(stock, entries, *, document_parts=None):
    """Reference the original receipt, including after moves. Do not change stock or count tokens."""
    from app.services.semi_master import norm

    sources = {b['source_document']: b for b in stock.values() if b.get('source_document')}
    products, references = {}, {}
    for key, entry in entries.items():
        data = entry['data']
        if entry['kind'] == 'MASTER_PRODUCT':
            for product in data.get('records', []):
                products[norm(product['code']), norm(product['name'])] = product
            continue
        if key not in sources and document_parts is None:
            continue
        # Resolve the product as the document was posted. A later catalog entry
        # must never add a part to an older paper, even after a transfer.
        snapshot = entry.get('batch_snapshot') or {}
        batch = sources.get(key) or snapshot or data
        code = norm(batch.get('item_code'))
        # Only use catalog information available at the time of receipt.
        # A subsequently registered product must not change an old ticket.
        product = products.get((code, norm(batch.get('item_name'))), {})
        release = entries.get(data.get('release_id'), {}).get('data', {})
        if not code or norm(release.get('item_code')) != code:
            release = {}
        part = data.get('part') or release.get('part')
        if snapshot.get('source_document'):
            part = part or references.get(snapshot['source_document'], {}).get('part')
        else:
            part = part or product.get('part')
        if document_parts is not None and part and code:
            document_parts[key] = part
        if key not in sources:
            continue
        fields = {
            'line': data.get('source_line'),
            'part': part,
            'label_code': data.get('label_code') or release.get('label_code'),
            'automatic': data.get('receipt_line_kind') == 'SYSTEM_SEQUENCE',
        }
        references[key] = {k: v for k, v in fields.items() if v}
    return references


def rework_receipt(batch, entries):
    receipt = entries.get(batch.get('original_batch_id'))
    if (
        bucket(batch) == NORMAL
        and receipt
        and not receipt.get('reversed')
        and (receipt['kind'] in {'RECEIPT', 'PROCESS_RETURN'} and batch['source_document'] == receipt['id'])
    ):
        return receipt
    return None


def rework_available(batch, entries):
    from app.services import warehouse_operations as wh

    stock = wh.decimal(batch['quantity'])
    if bucket(batch) == DEFECT:
        return stock
    receipt = rework_receipt(batch, entries)
    return min(stock, balance(receipt, 'receipt_reworked_quantity')) if receipt else Decimal(0)


def related_on_or_before(entry, original):
    if entry['business_date'] < original['business_date']:
        raise HTTPException(422, '业务日期不能早于所关联的原单日期')


def require_open(original):
    if original.get('closed'):
        raise HTTPException(409, '原单已结案，恢复追收后方可继续办理')


def transfer_or_outbound(batch, kind):
    from app.services import warehouse_operations as wh

    if kind in wh.OUTBOUND and bucket(batch) == DEFECT:
        raise HTTPException(409, '待处理不良批次只能调仓或送修，或由主管办理不良处置')


def validate_payload(warehouse, payload):
    kind = payload.kind
    if warehouse != 'semi' and (kind in NEW_KINDS or payload.business_note or payload.batch_bucket):
        raise HTTPException(422, '不良与返修业务仅适用于半成品仓')
    if payload.processing_close_scope is not None and (warehouse != 'semi' or kind != 'TASK_CLOSE'):
        raise HTTPException(422, '仅半成品加工结案可选择只结产出差')
    if payload.batch_bucket is not None and kind != 'REWORK_RETURN':
        raise HTTPException(422, '仅返修回仓可选择入库结果')
    if payload.business_note and kind != 'DEFECT_RETURN':
        raise HTTPException(422, '业务归属备注仅用于不良退回登记')


def release_identity(original, release):
    related_on_or_before(original, release)
    keys = (
        ('item_code', 'unit', 'process_state')
        if original['kind'] in {'RECEIPT', 'OPENING'}
        else ('item_code', 'unit')
    )
    if any(original['data'].get(key) != release['data'].get(key) for key in keys):
        raise HTTPException(422, '产品、单位或实收加工状态与放产明细不符')
    if original['kind'] == 'OPENING':
        source, order = original['data'], release['data']
        if (
            not source.get('production_no')
            or not source.get('part')
            or any(source.get(k) != order.get(k) for k in ('production_no', 'part'))
        ):
            raise HTTPException(422, '期初原表必须明确同一生产单与部位，不能用补挂改写未知或不同归属')
        if source.get('label_code') and source['label_code'] != order.get('label_code'):
            raise HTTPException(422, '期初原表布标与放产明细不符，请保留原账核对')


def associate_release(stock, entries, entry):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'RECEIPT', 'DEFECT_RETURN', 'OPENING'})
    if original['data'].get('release_id') or (
        original['kind'] == 'DEFECT_RETURN' and original['data'].get('original_id')
    ):
        raise HTTPException(409, '仅未关联的独立入库、不良退回或有明确归属的期初原批可补挂放产')
    release = wh.original_for(entries, data.get('release_id'), {'SEMI_RELEASE'})
    related_on_or_before(entry, original)
    release_identity(original, release)
    if original['kind'] == 'OPENING':
        wh.required(data, 'reason')
    identity = {
        'release_id': release['id'],
        'production_no': release['data']['production_no'],
        'release_link_date': entry['business_date'],
        'release_link_id': entry['id'],
    }
    lineage = {original['id'], *data.get('linked_task_ids', []), *data.get('linked_repair_ids', [])}
    for row in entries.values():
        if row['id'] not in lineage and not any(row['data'].get(key) in lineage for key in REFERENCES):
            continue
        lineage.add(row['id'])
        row['data'].update(identity)
        if row.get('batch_snapshot'):
            row['batch_snapshot'].update(identity)
        if row['id'] in stock:
            stock[row['id']].update(identity)
    for key in ('item_code', 'item_name', 'unit', 'process_state', 'counterparty'):
        data[key] = original['data'][key]
    data.update(identity)


def receive_defect(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    if data['original_id']:
        original = wh.original_for(entries, data['original_id'], {'PACK_SEND'})
        related_on_or_before(entry, original)
        if amount > balance(original, 'defect_returned_quantity', total='received_quantity'):
            raise HTTPException(409, '本次不良退回超过原包装已签收可退数量')
        lot = data['lot']
        wh.describe_item(data, original['batch_snapshot'], warehouse='semi')
        data.update(counterparty=original['data']['counterparty'], lot=lot or data['lot'])
        adjust(original, 'defect_returned_quantity', amount)
        pack_notice_actual(entries, data, amount)
    else:
        wh.required(data, 'source_no', 'counterparty', 'item_code', 'item_name', 'unit', 'process_state')
        if not data['lot']:
            raise HTTPException(422, '请填写批号')
        if data.get('release_id'):
            release = wh.original_for(entries, data['release_id'], {'SEMI_RELEASE'})
            release_identity(entry, release)
            data['production_no'] = release['data']['production_no']
    wh.new_batch(stock, entry, data, amount)
    stock[entry['id']]['batch_bucket'] = DEFECT


def send_rework(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    batch = wh.batch_for(stock, data['batch_id'])
    related_on_or_before(entry, entries[batch['id']])
    wh.required(data, 'counterparty')
    if amount > rework_available(batch, entries):
        raise HTTPException(409, '本次送修超过批次结余或原点收可退量，请核对数量')
    if data.get('due_date') and data['due_date'] < entry['business_date']:
        raise HTTPException(422, '预计回期不能早于送修日期')
    receipt = rework_receipt(batch, entries)
    if receipt:
        data['rework_root_id'] = receipt['id']
        adjust(receipt, 'receipt_reworked_quantity', amount)
    entry['batch_snapshot'] = copy.deepcopy(batch)
    wh.describe_item(data, batch, warehouse='semi')
    data.update(location=batch['location'], location_id=batch['location_id'])
    adjust(batch, 'quantity', -amount)
    adjust(batch, 'rework_quantity', amount)
    batch['last_business_date'] = max(batch['last_business_date'], entry['business_date'])


def receive_rework(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'REWORK_SEND'})
    related_on_or_before(entry, original)
    require_open(original)
    if amount > balance(original, 'received_quantity', 'closed_quantity'):
        raise HTTPException(409, '本次返修回仓超过原送修待回数量')
    lot = data['lot']
    wh.describe_item(data, original['batch_snapshot'], warehouse='semi')
    data.update(counterparty=original['data']['counterparty'], lot=lot or data['lot'])
    adjust(original, 'received_quantity', amount)
    wh.new_batch(stock, entry, data, amount)
    stock[entry['id']]['batch_bucket'] = data.get('batch_bucket', NORMAL)


def pack_notice(entries, entry):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PACK_SEND'})
    related_on_or_before(entry, original)
    require_open(original)
    wh.required(data, 'responsible_person')
    amount = wh.quantity(data['quantity'], '提出退料数量')
    cls = data.get('pack_return_class')
    if cls not in {'UNSIGNED', 'DEFECT'}:
        raise HTTPException(422, '请明确未签退料或签后不良')
    available = (
        balance(original, 'defect_returned_quantity', total='received_quantity')
        if cls == 'DEFECT'
        else balance(original, 'received_quantity', 'returned_quantity', 'closed_quantity')
    )
    previous = sum(
        (
            wh.decimal(n['data']['quantity']) - wh.decimal(n.get('actual_returned', '0'))
            for n in entries.values()
            if n['kind'] == 'PACK_RETURN_NOTICE'
            and n['data']['original_id'] == original['id']
            and n['data']['pack_return_class'] == cls
        ),
        Decimal(0),
    )
    if amount + previous > available:
        raise HTTPException(409, '提出退料超过原交接可退数量')
    wh.describe_item(data, original['batch_snapshot'], warehouse='semi')
    data['counterparty'] = original['data']['counterparty']
    entry['actual_returned'] = '0'
    entry['batch_snapshot'] = copy.deepcopy(original['batch_snapshot'])
    entries[entry['id']] = entry


def pack_notice_actual(entries, data, amount):
    if data.get('pack_return_notice_id'):
        notice = entries[data['pack_return_notice_id']]
        adjust(notice, 'actual_returned', amount)


def receive_pack(entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PACK_SEND'})
    related_on_or_before(entry, original)
    require_open(original)
    wh.required(data, 'responsible_person')
    if amount > balance(original, 'received_quantity', 'returned_quantity', 'closed_quantity'):
        raise HTTPException(409, '累计包装实收加退回不能超过原实发量')
    entry['batch_snapshot'] = copy.deepcopy(original['batch_snapshot'])
    wh.describe_item(data, original['batch_snapshot'], warehouse='semi')
    data['counterparty'] = original['data']['counterparty']
    adjust(original, 'received_quantity', amount)


def late_process_return(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    d = entry['data']
    task = wh.original_for(entries, d['original_id'], {'TASK'})
    related_on_or_before(entry, task)
    if not task.get('closed'):
        raise HTTPException(409, '原加工单未结案，请走正常原单点收')
    if amount > max(Decimal(0), balance(task, 'received_quantity')):
        raise HTTPException(409, '补回超过原已结的产出差')
    wh.required(d, 'source_no', 'source_line', 'reason', 'location')
    closure = next(
        (
            r
            for r in reversed(list(entries.values()))
            if r['kind'] == 'TASK_CLOSE' and not r.get('reversed') and r['data']['original_id'] == task['id']
        ),
        None,
    )
    if not closure:
        raise HTTPException(409, '缺少原结差依据')
    related_on_or_before(entry, closure)
    from app.services.semi_outside import same_paper

    if any(
        r['kind'] in {'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'RECEIPT', 'PROCESS_ARRIVAL'}
        and r['data'].get('counterparty') == task['data']['counterparty']
        and same_paper(r, d)
        and not r.get('reversed')
        for r in entries.values()
    ):
        raise HTTPException(409, '该实际补回纸单已登记，不重复入库')
    source = {
        **task['data'],
        **{k: d.get(k, '') for k in ('location', 'location_id', 'location_snapshot', 'lot', 'source_no')},
    }
    wh.new_batch(stock, entry, source, amount)
    wh.describe_item(d, stock[entry['id']], warehouse='semi')
    d.update(
        task_id=task['id'],
        counterparty=task['data']['counterparty'],
        close_id=closure['id'],
        fee_billable_quantity='0',
    )
    from app.services.semi_late_review import initial

    d.update(initial(entries, task['id']))
    adjust(task, 'received_quantity', amount)


def receive_process(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PROCESS_SEND'})
    task = wh.original_for(entries, original['data']['task_id'], {'TASK'})
    related_on_or_before(entry, original)
    require_open(task)
    consumed = wh.quantity(data['consumed_quantity'], '本轮核销发出数量', allow_zero=True)
    if consumed == 0:
        if balance(original, 'consumed_quantity', 'raw_returned_quantity') > 0:
            raise HTTPException(409, '原发出仍有投入待核销，请填写实际核销量')
        if amount > max(Decimal(0), balance(task, 'received_quantity')):
            raise HTTPException(409, '原投入已核清，本次只可补回任务尚欠产出数量')
    if consumed > balance(original, 'consumed_quantity', 'raw_returned_quantity'):
        raise HTTPException(409, '本轮累计核销量超过原发出量')
    data['consumed_quantity'] = wh.text(consumed)
    for row, field, value in (
        (original, 'consumed_quantity', consumed),
        (original, 'returned_quantity', amount),
        (task, 'received_quantity', amount),
    ):
        adjust(row, field, value)
    output = {
        **task['data'],
        **{key: data[key] for key in ('location', 'lot', 'roll_no', 'source_no')},
        'location_id': data.get('location_id', ''),
        'location_snapshot': data.get('location_snapshot', {}),
    }
    snapshot = original['batch_snapshot']
    if snapshot.get('release_id'):
        output.update(release_id=snapshot['release_id'], production_no=snapshot['production_no'])
    wh.new_batch(stock, entry, output, amount)
    entry['batch_snapshot'] = copy.deepcopy(snapshot)
    wh.describe_item(data, stock[entry['id']], warehouse='semi')
    data.update(consumed_unit=snapshot['unit'], counterparty=original['data']['counterparty'])


def return_process_input(stock, entries, entry, amount):
    from app.services import warehouse_operations as wh

    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PROCESS_SEND'})
    task = wh.original_for(entries, original['data']['task_id'], {'TASK'})
    related_on_or_before(entry, original)
    if not task.get('output_only_closed'):
        require_open(task)
    if amount > balance(original, 'consumed_quantity', 'raw_returned_quantity'):
        raise HTTPException(409, '原物料退回超过本轮未核销投入数量')
    snapshot = original['batch_snapshot']
    entry['batch_snapshot'] = copy.deepcopy(snapshot)
    wh.describe_item(data, snapshot, warehouse='semi')
    data['counterparty'] = original['data']['counterparty']
    adjust(original, 'raw_returned_quantity', amount)
    wh.new_batch(stock, entry, data, amount, snapshot)


def processing_input_followups(entries):
    # Index positive balances once per read, without adding unlike units.
    return {
        row['data'].get('task_id')
        for row in entries.values()
        if row['kind'] == 'PROCESS_SEND'
        and not row.get('reversed')
        and balance(row, 'consumed_quantity', 'raw_returned_quantity') > 0
    }


def annotate_processing(row, entries, input_followups):
    if row['kind'] in ('REWORK_RETURN', 'RECEIPT'):
        from app.services.semi_repair_fees import annotate

        annotate(row, entries)
    # Expose independent task quantities; never add unlike units.
    from app.services import warehouse_operations as wh

    if row['kind'] == 'PROCESS_SEND':
        task = entries.get(row['data'].get('task_id'))
        if not task:
            return
        gap = max(Decimal(0), balance(row, 'consumed_quantity', 'raw_returned_quantity'))
        row['task_origin'] = task['data'].get('task_origin')
        closed = bool(task.get('closed'))
        input_closed = closed and not task.get('output_only_closed')
        if input_closed:
            row['handoff_closed'] = True
        if task.get('output_only_closed'):
            row['output_only_closed'] = True
        row['input_pending_quantity'] = wh.text(Decimal(0) if input_closed else gap)
        row['input_settled_difference'] = wh.text(gap if input_closed else Decimal(0))
        output = max(Decimal(0), balance(task, 'received_quantity'))
        row['task_pending_output_quantity'] = wh.text(Decimal(0) if closed else output)
        row['task_settled_output_difference'] = wh.text(output if closed else Decimal(0))
    elif row['kind'] == 'TASK':
        output = max(Decimal(0), balance(row, 'received_quantity'))
        closed = bool(row.get('closed'))
        row['pending_output_quantity'] = wh.text(Decimal(0) if closed else output)
        row['settled_output_difference'] = wh.text(output if closed else Decimal(0))
        if row.get('output_only_closed'):
            row['input_followup_pending'] = row['id'] in input_followups


def check_repair_link_quantity(entries, send, receipt):
    # The physical return already exists. Its day, not the day the clerk finds the
    # paperwork, determines how much of the dispatch may be matched retroactively.
    from app.services import warehouse_operations as wh

    day = receipt['business_date']
    allowance = balance(send, 'received_quantity', 'closed_quantity')
    requested = wh.decimal(receipt['data']['quantity'])
    later = {}
    for event in entries.values():
        if event['business_date'] <= day:
            continue
        correction = event['kind'] == 'CORRECTION'
        row = entries.get(event['data'].get('original_id')) if correction else event
        if (
            not row
            or row['kind'] not in {'REWORK_CLOSE', 'REWORK_RETURN'}
            or row['data'].get('original_id') != send['id']
        ):
            continue
        delta = wh.decimal(row['data']['quantity']) * (-1 if correction else 1)
        date = event['business_date']
        later[date] = later.get(date, Decimal(0)) + delta
    # Other linked receipts never reverse independently. Add them back on
    # their own receipt days when reconstructing older, still open balances.
    for ref in send.get('linked_rework_receipts', []):
        row = entries[ref]
        date = row['business_date']
        if date > day:
            later[date] = later.get(date, Decimal(0)) + wh.decimal(row['data']['quantity'])
    for date in sorted(later, reverse=True):
        allowance += later[date]
        if allowance < requested:
            raise HTTPException(409, '原回仓日或后续日期的在修待回量不足，不能补关联')


def guard_linked_repair(entries, send):
    if send.get('kind') == 'REWORK_SEND' and send.get('linked_rework_receipts'):
        related = [entries[ref] for ref in send['linked_rework_receipts']]
        dependency_conflict('送修已有补关联回仓，不能单独冲销送修', related, entries)


def dependent_history(entries, root):
    # Include reversed events AND their correction rows; the current projection
    # is not a valid earlier business-day snapshot when these occur later.
    lineage = {root['id']}
    related = []
    for row in entries.values():
        if row['id'] not in lineage and bool(reference_ids(row) & lineage):
            lineage.add(row['id'])
            related.append(row)
    # A later match can connect a receipt registered before the dispatch.
    # Only use these extra edges for command checks and new assignments. Never
    # invalidate a historical replay by adding unrelated correction constraints.
    if any(entries[key].get('linked_rework_receipts') for key in lineage if key in entries):
        while True:
            before = len(lineage)
            for row in entries.values():
                if row['id'] in lineage:
                    continue
                if row.get('rework_send_id') in lineage or reference_ids(row) & lineage:
                    lineage.add(row['id'])
                    related.append(row)
            if len(lineage) == before:
                break
    return related


def dependency_conflict(message, rows, entries=None):
    def item(row):
        body = row['data']
        original = (entries or {}).get(body.get('original_id')) if row['kind'] == 'CORRECTION' else None
        if original:
            original_label = (
                original['data'].get('source_no')
                or f'业务凭证-{original["business_date"]}-{original["sequence"]}'
            )
            label = f'冲销原凭证 {original_label}'
        else:
            label = body.get('source_no') or f'业务凭证-{row["business_date"]}-{row["sequence"]}'
        return dict(id=row['id'], kind=row['kind'], voucher=label, date=row['business_date'])

    related = [item(row) for row in rows]
    caption = '、'.join(f'{line["voucher"]}（{line["date"]}）' for line in related)
    raise HTTPException(409, {'message': f'{message}：{caption}', 'related': related})


def require_no_future_related(rows, day, message, entries=None):
    conflicts = [row for row in rows if row['business_date'] > day]
    if conflicts:
        dependency_conflict(message, conflicts, entries)


def reversal_events(entries, row):
    return [
        event
        for event in entries.values()
        if event['kind'] == 'CORRECTION' and event['data'].get('original_id') == row['id']
    ]


def active_at(entries, row, day):
    return row['business_date'] <= day and not any(
        event['business_date'] <= day for event in reversal_events(entries, row)
    )


def _check_release_spec(data, release):
    # Independent defects can be returned after another processing step.
    # Product specification and a known part still identify the original item.
    if data.get('item_name') != release.get('item_name'):
        raise HTTPException(422, '产品名称规格与放产明细不符，请核对原凭证')
    if data.get('part') and data['part'] != release.get('part'):
        raise HTTPException(422, '部位与放产明细不符，请核对原凭证')


def validate_new_handoff_post(entries, entry):
    # Guard new commands, not historical replay. B0 accepted sequences remain
    # readable, and are surfaced as historical inconsistencies, not rewritten.
    from app.services import warehouse_operations as wh

    kind, data = entry['kind'], entry['data']
    if kind == 'DEFECT_RETURN' and not data.get('original_id') and data.get('release_id'):
        release = wh.original_for(entries, data['release_id'], {'SEMI_RELEASE'})
        _check_release_spec(data, release['data'])
    if kind == 'CORRECTION':
        guard_linked_repair(entries, entries.get(data.get('original_id'), {}))
    if kind in CLOSURES:
        if kind == 'REQUEST_CLOSE':
            request_close_facts(entries, data, entry['business_date'])
        if kind == 'TASK_CLOSE' and data.get('due_date') and data['due_date'] < entry['business_date']:
            raise HTTPException(422, '预计余料归还日不能早于结差日')
        if kind == 'TASK_CLOSE' and data.get('confirmed') is not True:
            raise HTTPException(422, '请明确确认整单非零差异结案')
        source = wh.original_for(entries, data['original_id'], {CLOSURES[kind]})
        if (
            kind == 'TASK_CLOSE'
            and source['data'].get('task_origin') == 'EXTERNAL'
            and balance(source, 'received_quantity') > 0
        ):
            open_input = any(
                row['kind'] == 'PROCESS_SEND'
                and not row.get('reversed')
                and row['data'].get('task_id') == source['id']
                and balance(row, 'consumed_quantity', 'raw_returned_quantity') > 0
                for row in direct_dependencies(entries, source)
            )
            if open_input and data.get('processing_close_scope') not in ('OUTPUT_ONLY', 'ALL'):
                raise HTTPException(422, '投入和产出都有未结差异，须明确选择结差范围')
        require_no_future_related(
            dependent_history(entries, source),
            entry['business_date'],
            '结案日期早于关联业务或冲销日期，请核对原凭证',
            entries,
        )
    elif kind == 'RELEASE_LINK':
        original = wh.original_for(entries, data['original_id'], {'RECEIPT', 'DEFECT_RETURN', 'OPENING'})
        release = wh.original_for(entries, data['release_id'], {'SEMI_RELEASE'})
        # Old ordinary receipts can also have downstream movements and locked
        # periods. Only the attribution flow checks these before changing a link.
        if original['kind'] == 'RECEIPT' or original['data'].get('receipt_group_id'):
            raise HTTPException(409, '请从入库记录核对原收货归属，已有领用或改挂需主管审批')
        from app.services.semi_inventory_ledger import locked_months, prevent_locked
        from app.services.semi_period_policy import period

        production = release['data']['production_no']
        source_lineage = {original['id']}
        source_lineage.update(
            row['id'] for row in dependent_history(entries, original) if not row.get('reversed')
        )
        task_ids = {
            row['data'].get('task_id')
            for row in entries.values()
            if row['kind'] == 'PROCESS_SEND' and row['id'] in source_lineage and not row.get('reversed')
        }
        accepted = []
        # A link rewrites the projected ownership of all dependent movements.
        # New physical receipts in an open period remain independent of this check.
        prevent_locked(
            locked_months(entries.values()),
            period(release),
            *(period(entries[ref]) for ref in source_lineage if ref in entries),
        )
        for ref in source_lineage:
            related = entries.get(ref)
            if (
                related
                and related['data'].get('production_no')
                and related['data']['production_no'] != production
            ):
                dependency_conflict('原单已经登记不同生产单归属，不能覆盖，请核对原凭证', [related], entries)
        _check_release_spec(original['data'], release['data'])
        for task_id in sorted(k for k in task_ids if k):
            task = wh.original_for(entries, task_id, {'TASK'})
            sends = [
                row
                for row in entries.values()
                if row['kind'] == 'PROCESS_SEND'
                and not row.get('reversed')
                and row['data'].get('task_id') == task_id
            ]
            conflicts = [row for row in sends if row['id'] not in source_lineage]
            if task['data'].get('release_id') not in ('', None, release['id']) or (
                task['data'].get('production_no') and task['data']['production_no'] != production
            ):
                conflicts.append(task)
            if conflicts:
                dependency_conflict(
                    '加工任务存在其他原料来源，不能自动补挂放产，请先核对原单', conflicts, entries
                )
            accepted.append(task_id)
        data['linked_task_ids'] = accepted
        linked = [ref for ref in source_lineage if entries[ref].get('rework_send_id')]
        if linked:
            data['linked_repair_ids'] = sorted(linked)
    elif kind == 'PROCESS_RETURN':
        if data.get('arrival_id'):
            return
        source = wh.original_for(entries, data['original_id'], {'PROCESS_SEND'})
        from app.services.semi_paper import voucher_key

        paper, line = (data.get('source_no') or '').strip(), (data.get('source_line') or '').strip()
        if paper:
            for row in entries.values():
                if row['kind'] != kind or voucher_key(row['data'].get('source_no')) != voucher_key(paper):
                    continue
                other_send = entries.get(row['data'].get('original_id'), {})
                if other_send.get('data', {}).get('task_id') != source['data']['task_id']:
                    continue
                existing_line = (row['data'].get('source_line') or '').strip()
                if not line or not existing_line or voucher_key(line) == voucher_key(existing_line):
                    # A future reversal cannot authorize replay into the time
                    # before that reversal; same-date reversal/re-entry uses
                    # the recorded sequence and remains allowed.
                    if (
                        row.get('reversed')
                        and not active_at(entries, row, entry['business_date'])
                        and row['business_date'] <= entry['business_date']
                    ):
                        continue
                    reason = (
                        '来源行号缺失，不能区分是否重复；请核实原交接凭证并补识别'
                        if not line or not existing_line
                        else '同一加工任务的该回货来源行已登记'
                    )
                    dependency_conflict(
                        f'{reason}：{paper} / {existing_line or "未登记行号"}',
                        [
                            row,
                            *[
                                event
                                for event in reversal_events(entries, row)
                                if event['business_date'] > entry['business_date']
                            ],
                        ],
                        entries,
                    )

        if wh.quantity(data['consumed_quantity'], '本轮核销发出数量', allow_zero=True) != 0:
            return
        if not paper or not line:
            raise HTTPException(422, '零核销补回须填写本次回货凭证及原始明细行号')
        task = wh.original_for(entries, source['data']['task_id'], {'TASK'})
        require_no_future_related(
            dependent_history(entries, task),
            entry['business_date'],
            '零核销补回不能引用后续收发或冲销',
            entries,
        )
        qualified = [
            row
            for row in direct_dependencies(entries, source)
            if row['kind'] == 'PROCESS_RETURN'
            and row['data'].get('original_id') == source['id']
            and not row.get('reversed')
            and row['business_date'] <= entry['business_date']
            and wh.decimal(row['data'].get('consumed_quantity') or '0') > 0
        ]
        if not qualified or wh.decimal(source.get('consumed_quantity') or '0') <= 0:
            raise HTTPException(409, '该笔发出没有已生效的实际耗用凭证，不能零核销补回')


def zero_output_for_send(row, send_id):
    from app.services import warehouse_operations as wh

    data = row['data']
    if data.get('arrival_id'):
        return any(
            line.get('send_id') == send_id
            and not wh.decimal(line.get('consumed_quantity') or '0')
            and wh.decimal(line.get('output_quantity') or '0') > 0
            for line in data.get('processing_allocations', [])
        )
    return (
        data.get('original_id') == send_id
        and not wh.decimal(data.get('consumed_quantity') or '0')
        and wh.decimal(data.get('quantity') or '0') > 0
    )


def validate_new_processing_correction(entries, entry):
    # New writes only: imported historical bad sequences must remain readable.
    from app.services import warehouse_operations as wh

    target = entries.get(entry['data'].get('original_id'), {})
    kind = target.get('kind')
    send = target if kind == 'PROCESS_SEND' else entries.get(target.get('data', {}).get('original_id'), {})
    if kind not in {'PROCESS_SEND', 'PROCESS_RETURN', 'RETURN'} or send.get('kind') != 'PROCESS_SEND':
        return
    task = wh.original_for(entries, send['data']['task_id'], {'TASK'})
    # Only an input return is independent of an output-only settlement.
    # Dates, effective supplements, stock dependencies and the original
    # return batch still have to pass the existing guards.
    if kind != 'RETURN' or not task.get('output_only_closed'):
        require_open(task)
    if kind in {'PROCESS_RETURN', 'RETURN'}:
        # Any later effective zero-consumption supplement relied on the input
        # exhaustion of this same dispatch. Remove supplements before changing
        # its positive consumption or raw-return evidence.
        relies = kind == 'RETURN' or wh.decimal(target['data'].get('consumed_quantity') or '0') > 0
        later = [
            row
            for row in direct_dependencies(entries, send)
            if row['kind'] == 'PROCESS_RETURN'
            and row['sequence'] > target['sequence']
            and (
                not row.get('reversed')
                or any(
                    event['business_date'] > entry['business_date'] for event in reversal_events(entries, row)
                )
            )
            and zero_output_for_send(row, send['id'])
        ]
        if relies and later:
            conflicts = later + [
                event
                for row in later
                for event in reversal_events(entries, row)
                if event['business_date'] > entry['business_date']
            ]
            dependency_conflict('原耗用或退料有后续零核销补回依赖，请先处理补回凭证', conflicts, entries)
    closures = {
        row['id']
        for row in entries.values()
        if row['kind'] == 'TASK_CLOSE' and row['data'].get('original_id') == task['id']
    }
    if any(
        row['kind'] == 'CORRECTION'
        and row['data'].get('original_id') in closures
        and row['business_date'] > entry['business_date']
        for row in entries.values()
    ):
        raise HTTPException(409, '更正日期不能早于关联加工任务恢复追收日期')


def direct_dependencies(entries, original):
    return (
        row
        for row in entries.values()
        if row['sequence'] > original['sequence'] and original['id'] in reference_ids(row)
    )


def validate_correction(entries, entry, target):
    for row in direct_dependencies(entries, target):
        if not row.get('reversed'):
            dependency_conflict('原单已有后续质检、收发或交接，请先处理关联单据', [row])
        if any(
            c['kind'] == 'CORRECTION'
            and c['data']['original_id'] == row['id']
            and c['business_date'] > entry['business_date']
            for c in entries.values()
        ):
            raise HTTPException(409, '更正日期不能早于关联单据的冲销日期')


def request_close_facts(entries, data, day):
    from app.services import warehouse_operations as wh

    source = wh.original_for(entries, data['original_id'], {'REQUEST'})
    if source['data'].get('cutting_request') or source['data'].get('opening_carry'):
        raise HTTPException(422, '仅可关闭本仓自行登记的领料申请')
    if source.get('closed'):
        raise HTTPException(409, '该申请的未发余量已经关闭')
    if source['business_date'] > day:
        raise HTTPException(422, '关闭日期不能早于原申请日期')
    require_no_future_related(
        dependent_history(entries, source), day, '关闭日期不能早于原申请的发料或更正日期', entries
    )
    wh.required(data, 'reason')
    amount = balance(source, 'issued_quantity')
    if amount <= 0:
        raise HTTPException(409, '该申请已发完，没有可关闭的余量')
    if data.get('confirmed') is not True or wh.quantity(data.get('quantity'), '关闭余量') != amount:
        raise HTTPException(409, '请核准本次关闭的全部未发余量，已发数量和库存不变')
    original = source['data']
    return dict(
        original_id=source['id'],
        quantity=wh.text(amount),
        issued_quantity=source['issued_quantity'],
        requested_quantity=original['quantity'],
        **{
            k: original.get(k, '')
            for k in (
                'source_no',
                'source_line',
                'item_code',
                'item_name',
                'unit',
                'counterparty',
                'production_no',
                'process_state',
            )
        },
    )


def pending_task_inputs(original, dependencies):
    from app.services import warehouse_operations as wh

    differences = []
    for row in dependencies:
        if row['kind'] != 'PROCESS_SEND' or row['data'].get('task_id') != original['id']:
            continue
        gap = max(Decimal(0), balance(row, 'consumed_quantity', 'raw_returned_quantity'))
        if gap:
            differences.append(
                dict(
                    send_id=row['id'],
                    source_no=row['data'].get('source_no', ''),
                    source_line=row['data'].get('source_line', ''),
                    item_code=row['data'].get('item_code', ''),
                    unit=row['data']['unit'],
                    process_state=row['data']['process_state'],
                    quantity=wh.text(gap),
                )
            )
    return differences


def preview_shortage(entries, body):
    # Exercise the actual posting rules on a private copy of the affected
    # original. Preview never mutates the original or writes a closure.
    original = entries[body['original_id']]
    simulated = {**entries, original['id']: {**original, 'data': dict(original['data'])}}
    data = dict(body)
    entry = {'kind': body['kind'], 'business_date': body['business_date'], 'data': data}
    validate_new_handoff_post(simulated, entry)
    close(simulated, entry)
    inputs = []
    if body['kind'] == 'TASK_CLOSE':
        inputs = pending_task_inputs(
            original, (r for r in direct_dependencies(entries, original) if not r.get('reversed'))
        )
        for item in inputs:
            item.pop('send_id')
    return dict(
        planned=original['data']['quantity'],
        received=original.get('received_quantity') or '0',
        shortage=data['quantity'],
        inputs=inputs,
        due_date=body.get('due_date') or '',
    )


def close(entries, entry):
    from app.services import warehouse_operations as wh

    data, kind = entry['data'], entry['kind']
    original = wh.original_for(entries, data['original_id'], {CLOSURES[kind]})
    related_on_or_before(entry, original)
    require_open(original)
    wh.required(data, 'reason')
    dependencies = [row for row in direct_dependencies(entries, original) if not row.get('reversed')]
    if kind == 'TASK_CLOSE':
        dependencies += [
            row
            for source in dependencies
            for row in direct_dependencies(entries, source)
            if not row.get('reversed')
        ]
        if any(
            row['kind'] == 'PROCESS_ARRIVAL' and balance(row, 'received_quantity') > 0 for row in dependencies
        ):
            raise HTTPException(409, '外发到厂仍有待点收量，请先处理实际到厂凭证')
    if any(row['business_date'] > entry['business_date'] for row in dependencies):
        raise HTTPException(409, '结案日期不能早于已登记的相关收发日期')
    if kind == 'REQUEST_CLOSE':
        data.update(request_close_facts(entries, data, entry['business_date']))
        original.update(
            closed=True, closed_quantity=data['quantity'], close_reason=data['reason'], close_id=entry['id']
        )
        return
    charged = ('received_quantity', 'returned_quantity') if kind == 'PACK_CLOSE' else ('received_quantity',)
    amount = max(Decimal(0), balance(original, *charged))
    output_only = kind == 'TASK_CLOSE' and data.get('processing_close_scope') == 'OUTPUT_ONLY'
    if output_only and not amount:
        raise HTTPException(409, '原任务没有待结产出差，投入仍按原发追收')
    if not amount and kind != 'TASK_CLOSE':
        raise HTTPException(409, '原单没有待处理余量')
    # The explicit whole-task close settles nonzero differences only. It does
    # not consume inventory or assert the physical whereabouts of input.
    if kind == 'TASK_CLOSE':
        differences = [] if output_only else pending_task_inputs(original, dependencies)
        data['settled_input_differences'] = differences
        data['settled_output_difference'] = wh.text(amount)
        data['task_close_voucher'] = (
            original['data'].get('source_no')
            or f'加工任务-{original["business_date"]}-{original["sequence"]}'
        )
    original.update(closed=True, closed_quantity=wh.text(amount))
    if output_only:
        original['output_only_closed'] = True
        if data.get('due_date'):
            original['input_due_date'] = data['due_date']
    wh.describe_item(data, original['data'], warehouse='semi')
    data.update(quantity=wh.text(amount), counterparty=original['data']['counterparty'])


def correction(stock, entries, entry, target):
    from app.services import warehouse_operations as wh

    data, kind = entry['data'], target['kind']
    related_on_or_before(entry, target)
    wh.required(data, 'reason')
    validate_correction(entries, entry, target)
    source = target['data']
    amount = wh.decimal(source['quantity'])
    original = entries.get(source.get('original_id'))
    wh.describe_item(data, source, warehouse='semi')
    data.update(quantity=wh.text(amount), counterparty=source['counterparty'], reversed_kind=kind)
    if kind in CREATES_BATCH | {'RETURN'}:
        batch = stock[target['id']]
        if wh.decimal(batch['quantity']) != amount:
            raise HTTPException(409, '原批次数量已变化，不能直接冲销')
        batch.update(quantity='0', inbound_quantity='0')
    if kind in {'PACK_RECEIVE', 'REWORK_RETURN', 'PROCESS_RETURN', 'RETURN'}:
        closure_owner = (
            entries[original['data']['task_id']] if kind in {'PROCESS_RETURN', 'RETURN'} else original
        )
        if kind != 'RETURN' or not closure_owner.get('output_only_closed'):
            require_open(closure_owner)
        field = {'PROCESS_RETURN': 'returned_quantity', 'RETURN': 'raw_returned_quantity'}.get(
            kind, 'received_quantity'
        )
        adjust(original, field, -amount)
        if kind == 'PROCESS_RETURN':
            adjust(original, 'consumed_quantity', -wh.decimal(source['consumed_quantity']))
            adjust(closure_owner, 'received_quantity', -amount)
    if kind == 'PROCESS_LATE_RETURN':
        if source.get('late_review_status') in {'PENDING', 'FINANCE_PENDING', 'REVIEWED'}:
            raise HTTPException(
                409, '本补回涉及已确认费用或赔偿，禁止仓库直接冲销，请沿原单核对财务及更正依据'
            )
        adjust(original, 'received_quantity', -amount)
    if kind == 'DEFECT_RETURN' and original:
        adjust(original, 'defect_returned_quantity', -amount)
        pack_notice_actual(entries, source, -amount)
    if kind == 'REWORK_SEND':
        batch = wh.batch_for(stock, source['batch_id'])
        adjust(batch, 'quantity', amount)
        adjust(batch, 'rework_quantity', -amount)
        batch['last_business_date'] = max(batch['last_business_date'], entry['business_date'])
        receipt = entries.get(source.get('rework_root_id'))
        if receipt:
            adjust(receipt, 'receipt_reworked_quantity', -amount)
    if kind in CLOSURES:
        if kind == 'REQUEST_CLOSE':
            original['reopened_on'] = entry['business_date']
            original.pop('close_id', None)
            original.pop('close_reason', None)
        original.update(closed=False, closed_quantity='0')
        original.pop('output_only_closed', None)
        original.pop('input_due_date', None)
    target['reversed'] = True


def apply(stock, entries, entry):
    """Handle semi-only events and leave shared fabric events on their existing path."""
    from app.services import warehouse_operations as wh

    if stock_controls.apply(stock, entries, entry):
        return True
    data, kind = entry['data'], entry['kind']
    original = entries.get(data.get('original_id'), {})
    raw_return = original['kind'] == 'PROCESS_SEND' if original else False
    from app.services import semi_outside

    if kind == 'CORRECTION':
        raw_correction = (
            original.get('kind') == 'RETURN'
            and entries.get(original['data'].get('original_id'), {}).get('kind') == 'PROCESS_SEND'
        )
        if original.get('kind') not in CORRECTABLE and not raw_correction:
            return False
        target = wh.original_for(entries, data['original_id'], CORRECTABLE | {'RETURN'})
        if target['kind'] == 'PROCESS_RETURN' and target['data'].get('arrival_id'):
            semi_outside.reverse_point(stock, entries, entry, target)
        elif target['kind'] == 'PROCESS_ARRIVAL':
            validate_correction(entries, entry, target)
            if wh.decimal(target.get('received_quantity', '0')):
                raise HTTPException(409, '到厂凭证已有实际点收，请先冲销点收')
            wh.describe_item(data, target['data'], warehouse='semi')
            data.update(quantity=target['data']['quantity'], reversed_kind='PROCESS_ARRIVAL')
            target['reversed'] = True
        else:
            correction(stock, entries, entry, target)
    elif kind == 'PACK_RETURN_NOTICE':
        pack_notice(entries, entry)
        return True
    elif kind == 'PROCESS_ARRIVAL':
        semi_outside.arrive(stock, entries, entry)
    elif kind in CLOSURES:
        close(entries, entry)
    elif kind == 'RELEASE_LINK':
        associate_release(stock, entries, entry)
    elif kind in CREATES_BATCH | {'REWORK_SEND', 'PACK_RECEIVE'} or (kind == 'RETURN' and raw_return):
        amount = wh.quantity(data['quantity'], '本次数量')
        data['quantity'] = wh.text(amount)
        if kind in CREATES_BATCH or kind == 'RETURN':
            wh.required(data, 'location')
        if kind == 'DEFECT_RETURN':
            receive_defect(stock, entries, entry, amount)
        elif kind == 'REWORK_SEND':
            send_rework(stock, entries, entry, amount)
        elif kind == 'REWORK_RETURN':
            receive_rework(stock, entries, entry, amount)
        elif kind == 'PACK_RECEIVE':
            receive_pack(entries, entry, amount)
        elif kind == 'PROCESS_LATE_RETURN':
            late_process_return(stock, entries, entry, amount)
        elif kind == 'PROCESS_RETURN':
            if data.get('arrival_id'):
                semi_outside.point(stock, entries, entry, amount)
            else:
                receive_process(stock, entries, entry, amount)
        else:
            return_process_input(stock, entries, entry, amount)
    else:
        return False
    entries[entry['id']] = entry
    return True
