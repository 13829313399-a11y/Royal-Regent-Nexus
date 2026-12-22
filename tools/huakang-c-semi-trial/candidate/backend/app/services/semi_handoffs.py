"""Semi-finished warehouse handoffs projected from the append-only ledger."""
import copy
from decimal import Decimal

from fastapi import HTTPException

from app.services import warehouse_operations as wh
from app.services import semi_stock_controls as stock_controls


NORMAL = 'NORMAL'
DEFECT = 'DEFECT_PENDING'
CLOSURES = {'REWORK_CLOSE': 'REWORK_SEND', 'TASK_CLOSE': 'TASK', 'PACK_CLOSE': 'PACK_SEND'}
NEW_KINDS = {'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN', 'RELEASE_LINK','PROCESS_ARRIVAL'} | CLOSURES.keys() | stock_controls.KINDS
CREATES_BATCH = {'DEFECT_RETURN', 'REWORK_RETURN', 'PROCESS_RETURN'}
CORRECTABLE = CREATES_BATCH | {'REWORK_SEND', 'PACK_RECEIVE', 'TASK','PROCESS_ARRIVAL','REQUEST'} | CLOSURES.keys()
REFERENCES = ('batch_id', 'original_id', 'task_id', 'rework_root_id','arrival_id')

def reference_ids(row):
    # A fenced, unexecuted request records the complete original content only
    # for request identity. It is not an actual send, arrival, receipt or dependency.
    if row['kind']=='COMMAND_ABANDONED':return set()
    return {row['data'].get(key) for key in REFERENCES} | {line.get('send_id') for line in row['data'].get('processing_allocations', [])}


def balance(row, *used, total='quantity'):
    initial = row['data'][total] if total == 'quantity' else row.get(total, '0')
    return wh.decimal(initial) - sum(wh.decimal(row.get(field, '0')) for field in used)


def adjust(row, field, amount):
    row[field] = wh.text(wh.decimal(row.get(field, '0')) + amount)


def bucket(batch):
    return batch.get('batch_bucket', NORMAL)


def rework_receipt(batch, entries):
    receipt = entries.get(batch.get('original_batch_id'))
    if bucket(batch) == NORMAL and receipt and not receipt.get('reversed') and (
        receipt['kind'] in {'RECEIPT', 'PROCESS_RETURN'} and batch['source_document'] == receipt['id']
    ):
        return receipt
    return None


def rework_available(batch, entries):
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
    if kind in wh.OUTBOUND and bucket(batch) == DEFECT:
        raise HTTPException(409, '待处理不良批次只能调仓或送修，或由主管办理不良处置')


def validate_payload(warehouse, payload):
    kind = payload.kind
    if warehouse != 'semi' and (kind in NEW_KINDS or payload.business_note or payload.batch_bucket):
        raise HTTPException(422, '不良与返修业务仅适用于半成品仓')
    if payload.batch_bucket is not None and kind != 'REWORK_RETURN':
        raise HTTPException(422, '仅返修回仓可选择入库结果')
    if payload.business_note and kind != 'DEFECT_RETURN':
        raise HTTPException(422, '业务归属备注仅用于不良退回登记')


def release_identity(original, release):
    related_on_or_before(original, release)
    keys = ('item_code', 'unit', 'process_state') if original['kind'] == 'RECEIPT' else ('item_code', 'unit')
    if any(original['data'].get(key) != release['data'].get(key) for key in keys):
        raise HTTPException(422, '产品、单位或实收加工状态与放产明细不符')


def associate_release(stock, entries, entry):
    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'RECEIPT', 'DEFECT_RETURN'})
    if original['data'].get('release_id') or (original['kind'] == 'DEFECT_RETURN' and original['data'].get('original_id')):
        raise HTTPException(409, '仅未关联的独立入库或不良退回可补挂放产')
    release = wh.original_for(entries, data.get('release_id'), {'SEMI_RELEASE'})
    related_on_or_before(entry, original)
    release_identity(original, release)
    identity = {'release_id': release['id'], 'production_no': release['data']['production_no'], 'release_link_date':entry['business_date'], 'release_link_id':entry['id']}
    lineage = {original['id'], *data.get('linked_task_ids', [])}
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
    data = entry['data']
    if data['original_id']:
        original = wh.original_for(entries, data['original_id'], {'PACK_SEND'})
        related_on_or_before(entry, original)
        if amount > balance(original, 'defect_returned_quantity', total='received_quantity'):
            raise HTTPException(409, '本次不良退回超过原包装已签收可退数量')
        lot = data['lot']
        wh.describe_item(data, original['batch_snapshot'])
        data.update(counterparty=original['data']['counterparty'], lot=lot or data['lot'])
        adjust(original, 'defect_returned_quantity', amount)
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
    wh.describe_item(data, batch)
    data.update(location=batch['location'], location_id=batch['location_id'])
    adjust(batch, 'quantity', -amount)
    adjust(batch, 'rework_quantity', amount)
    batch['last_business_date'] = max(batch['last_business_date'], entry['business_date'])


def receive_rework(stock, entries, entry, amount):
    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'REWORK_SEND'})
    related_on_or_before(entry, original)
    require_open(original)
    if amount > balance(original, 'received_quantity', 'closed_quantity'):
        raise HTTPException(409, '本次返修回仓超过原送修待回数量')
    lot = data['lot']
    wh.describe_item(data, original['batch_snapshot'])
    data.update(counterparty=original['data']['counterparty'], lot=lot or data['lot'])
    adjust(original, 'received_quantity', amount)
    wh.new_batch(stock, entry, data, amount)
    stock[entry['id']]['batch_bucket'] = data.get('batch_bucket', NORMAL)


def receive_pack(entries, entry, amount):
    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PACK_SEND'})
    related_on_or_before(entry, original)
    require_open(original)
    wh.required(data, 'responsible_person')
    if amount > balance(original, 'received_quantity', 'returned_quantity', 'closed_quantity'):
        raise HTTPException(409, '累计包装实收加退回不能超过原实发量')
    entry['batch_snapshot'] = copy.deepcopy(original['batch_snapshot'])
    wh.describe_item(data, original['batch_snapshot'])
    data['counterparty'] = original['data']['counterparty']
    adjust(original, 'received_quantity', amount)


def receive_process(stock, entries, entry, amount):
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
    for row, field, value in ((original, 'consumed_quantity', consumed), (original, 'returned_quantity', amount),
                              (task, 'received_quantity', amount)):
        adjust(row, field, value)
    output = {**task['data'], **{key: data[key] for key in ('location', 'lot', 'roll_no', 'source_no')},
              'location_id': data.get('location_id', ''), 'location_snapshot': data.get('location_snapshot', {})}
    snapshot = original['batch_snapshot']
    if snapshot.get('release_id'):
        output.update(release_id=snapshot['release_id'], production_no=snapshot['production_no'])
    wh.new_batch(stock, entry, output, amount)
    entry['batch_snapshot'] = copy.deepcopy(snapshot)
    wh.describe_item(data, stock[entry['id']])
    data.update(consumed_unit=snapshot['unit'], counterparty=original['data']['counterparty'])


def return_process_input(stock, entries, entry, amount):
    data = entry['data']
    original = wh.original_for(entries, data['original_id'], {'PROCESS_SEND'})
    task = wh.original_for(entries, original['data']['task_id'], {'TASK'})
    related_on_or_before(entry, original)
    require_open(task)
    if amount > balance(original, 'consumed_quantity', 'raw_returned_quantity'):
        raise HTTPException(409, '原物料退回超过本轮未核销投入数量')
    snapshot = original['batch_snapshot']
    entry['batch_snapshot'] = copy.deepcopy(snapshot)
    wh.describe_item(data, snapshot)
    data['counterparty'] = original['data']['counterparty']
    adjust(original, 'raw_returned_quantity', amount)
    wh.new_batch(stock, entry, data, amount, snapshot)


def annotate_processing(row, entries):
    # Expose independent task quantities; never add unlike units.
    if row['kind'] == 'PROCESS_SEND':
        task = entries.get(row['data'].get('task_id'))
        if not task:
            return
        gap = max(Decimal(0), balance(row, 'consumed_quantity', 'raw_returned_quantity'))
        row['task_origin'] = task['data'].get('task_origin')
        closed = bool(task.get('closed'))
        if closed:
            row['handoff_closed'] = True
        row['input_pending_quantity'] = wh.text(Decimal(0) if closed else gap)
        row['input_settled_difference'] = wh.text(gap if closed else Decimal(0))
        output = max(Decimal(0), balance(task, 'received_quantity'))
        row['task_pending_output_quantity'] = wh.text(Decimal(0) if closed else output)
        row['task_settled_output_difference'] = wh.text(output if closed else Decimal(0))
    elif row['kind'] == 'TASK':
        output = max(Decimal(0), balance(row, 'received_quantity'))
        closed = bool(row.get('closed'))
        row['pending_output_quantity'] = wh.text(Decimal(0) if closed else output)
        row['settled_output_difference'] = wh.text(output if closed else Decimal(0))


def dependent_history(entries, root):
    # Include reversed events AND their correction rows; the current projection
    # is not a valid earlier business-day snapshot when these occur later.
    lineage = {root['id']}
    related = []
    for row in entries.values():
        if row['id'] not in lineage and bool(reference_ids(row) & lineage):
            lineage.add(row['id'])
            related.append(row)
    return related


def dependency_conflict(message, rows, entries=None):
    def item(row):
        body=row['data']
        original=(entries or {}).get(body.get('original_id')) if row['kind']=='CORRECTION' else None
        if original:
            original_label=original['data'].get('source_no') or f"业务凭证-{original['business_date']}-{original['sequence']}"
            label=f"冲销原凭证 {original_label}"
        else:
            label=body.get('source_no') or f"业务凭证-{row['business_date']}-{row['sequence']}" 
        return dict(id=row['id'],kind=row['kind'],voucher=label,date=row['business_date'])
    related=[item(row) for row in rows]
    caption='、'.join(f"{line['voucher']}（{line['date']}）" for line in related)
    raise HTTPException(409, {'message':f'{message}：{caption}','related':related})


def require_no_future_related(rows, day, message, entries=None):
    conflicts = [row for row in rows if row['business_date'] > day]
    if conflicts:dependency_conflict(message,conflicts,entries)


def reversal_events(entries, row):
    return [event for event in entries.values() if event['kind']=='CORRECTION' and event['data'].get('original_id')==row['id']]


def active_at(entries,row,day):
    return row['business_date'] <= day and not any(event['business_date'] <= day for event in reversal_events(entries,row))


def validate_new_handoff_post(entries, entry):
    # Guard new commands, not historical replay. B0 accepted sequences remain
    # readable, and are surfaced as historical inconsistencies, not rewritten.
    kind, data = entry['kind'], entry['data']
    if kind in CLOSURES:
        if kind == 'TASK_CLOSE' and data.get('confirmed') is not True:
            raise HTTPException(422, '请明确确认整单非零差异结案')
        source = wh.original_for(entries, data['original_id'], {CLOSURES[kind]})
        require_no_future_related(dependent_history(entries, source), entry['business_date'],
                                  '结案日期早于关联业务或冲销日期，请核对原凭证',entries)
    elif kind == 'RELEASE_LINK':
        original=wh.original_for(entries,data['original_id'],{'RECEIPT','DEFECT_RETURN'})
        release=wh.original_for(entries,data['release_id'],{'SEMI_RELEASE'})
        production=release['data']['production_no']
        source_lineage={original['id']}
        source_lineage.update(row['id'] for row in dependent_history(entries,original) if not row.get('reversed'))
        task_ids={row['data'].get('task_id') for row in entries.values()
                  if row['kind']=='PROCESS_SEND' and row['id'] in source_lineage and not row.get('reversed')}
        accepted=[]
        for ref in source_lineage:
            related=entries.get(ref)
            if related and related['data'].get('production_no') and related['data']['production_no']!=production:
                dependency_conflict('原单已经登记不同生产单归属，不能覆盖，请核对原凭证',[related],entries)
        for task_id in sorted(k for k in task_ids if k):
            task=wh.original_for(entries,task_id,{'TASK'})
            sends=[row for row in entries.values() if row['kind']=='PROCESS_SEND' and not row.get('reversed') and row['data'].get('task_id')==task_id]
            conflicts=[row for row in sends if row['id'] not in source_lineage]
            if task['data'].get('release_id') not in ('',None,release['id']) or (task['data'].get('production_no') and task['data']['production_no']!=production):conflicts.append(task)
            if conflicts:dependency_conflict('加工任务存在其他原料来源，不能自动补挂放产，请先核对原单',conflicts,entries)
            accepted.append(task_id)
        data['linked_task_ids']=accepted
    elif kind == 'PROCESS_RETURN':
        if data.get('arrival_id'):return
        source = wh.original_for(entries, data['original_id'], {'PROCESS_SEND'})
        paper, line = (data.get('source_no') or '').strip(), (data.get('source_line') or '').strip()
        if paper:
            for row in entries.values():
                if row['kind'] != kind or (row['data'].get('source_no') or '').strip() != paper:
                    continue
                other_send = entries.get(row['data'].get('original_id'), {})
                if other_send.get('data', {}).get('task_id') != source['data']['task_id']:
                    continue
                existing_line = (row['data'].get('source_line') or '').strip()
                if not line or not existing_line or line == existing_line:
                    # A future reversal cannot authorize replay into the time
                    # before that reversal; same-date reversal/re-entry uses
                    # the recorded sequence and remains allowed.
                    if row.get('reversed') and not active_at(entries,row,entry['business_date']) and row['business_date'] <= entry['business_date']:
                        continue
                    reason = '来源行号缺失，不能区分是否重复；请核实原交接凭证并补识别' if not line or not existing_line else '同一加工任务的该回货来源行已登记'
                    dependency_conflict(f"{reason}：{paper} / {existing_line or '未登记行号'}",[row,*[event for event in reversal_events(entries,row) if event['business_date']>entry['business_date']]],entries)

        if wh.quantity(data['consumed_quantity'], '本轮核销发出数量', allow_zero=True) != 0:
            return
        if not paper or not line:
            raise HTTPException(422, '零核销补回须填写本次回货凭证及原始明细行号')
        task = wh.original_for(entries, source['data']['task_id'], {'TASK'})
        require_no_future_related(dependent_history(entries, task), entry['business_date'],
                                  '零核销补回不能引用后续收发或冲销',entries)
        qualified = [row for row in direct_dependencies(entries, source)
                     if row['kind'] == 'PROCESS_RETURN' and row['data'].get('original_id') == source['id']
                     and not row.get('reversed') and row['business_date'] <= entry['business_date']
                     and wh.decimal(row['data'].get('consumed_quantity') or '0') > 0]
        if not qualified or wh.decimal(source.get('consumed_quantity') or '0') <= 0:
            raise HTTPException(409, '该笔发出没有已生效的实际耗用凭证，不能零核销补回')


def zero_output_for_send(row,send_id):
    data=row['data']
    if data.get('arrival_id'):
        return any(line.get('send_id')==send_id and not wh.decimal(line.get('consumed_quantity') or '0')
                   and wh.decimal(line.get('output_quantity') or '0')>0 for line in data.get('processing_allocations',[]))
    return (data.get('original_id')==send_id and not wh.decimal(data.get('consumed_quantity') or '0')
            and wh.decimal(data.get('quantity') or '0')>0)


def validate_new_processing_correction(entries, entry):
    # New writes only: imported historical bad sequences must remain readable.
    target = entries.get(entry['data'].get('original_id'), {})
    kind = target.get('kind')
    send = target if kind == 'PROCESS_SEND' else entries.get(target.get('data', {}).get('original_id'), {})
    if kind not in {'PROCESS_SEND', 'PROCESS_RETURN', 'RETURN'} or send.get('kind') != 'PROCESS_SEND':
        return
    task = wh.original_for(entries, send['data']['task_id'], {'TASK'})
    require_open(task)
    if kind in {'PROCESS_RETURN', 'RETURN'}:
        # Any later effective zero-consumption supplement relied on the input
        # exhaustion of this same dispatch. Remove supplements before changing
        # its positive consumption or raw-return evidence.
        relies = (kind == 'RETURN' or wh.decimal(target['data'].get('consumed_quantity') or '0') > 0)
        later = [row for row in direct_dependencies(entries, send) if row['kind'] == 'PROCESS_RETURN'
                 and row['sequence'] > target['sequence'] and
                 (not row.get('reversed') or any(event['business_date']>entry['business_date'] for event in reversal_events(entries,row)))
                 and zero_output_for_send(row,send['id'])]
        if relies and later:
            conflicts=later + [event for row in later for event in reversal_events(entries,row) if event['business_date']>entry['business_date']]
            dependency_conflict('原耗用或退料有后续零核销补回依赖，请先处理补回凭证',conflicts,entries)
    closures = {row['id'] for row in entries.values() if row['kind'] == 'TASK_CLOSE'
                and row['data'].get('original_id') == task['id']}
    if any(row['kind'] == 'CORRECTION' and row['data'].get('original_id') in closures
           and row['business_date'] > entry['business_date'] for row in entries.values()):
        raise HTTPException(409, '更正日期不能早于关联加工任务恢复追收日期')


def direct_dependencies(entries, original):
    return (row for row in entries.values() if row['sequence'] > original['sequence']
            and original['id'] in reference_ids(row))


def validate_correction(entries, entry, target):
    for row in direct_dependencies(entries, target):
        if not row.get('reversed'):
            dependency_conflict('原单已有后续质检、收发或交接，请先处理关联单据',[row])
        if any(c['kind'] == 'CORRECTION' and c['data']['original_id'] == row['id']
               and c['business_date'] > entry['business_date'] for c in entries.values()):
            raise HTTPException(409, '更正日期不能早于关联单据的冲销日期')


def close(entries, entry):
    data, kind = entry['data'], entry['kind']
    original = wh.original_for(entries, data['original_id'], {CLOSURES[kind]})
    related_on_or_before(entry, original)
    require_open(original)
    wh.required(data, 'reason')
    dependencies = [row for row in direct_dependencies(entries, original) if not row.get('reversed')]
    if kind == 'TASK_CLOSE':
        dependencies += [row for source in dependencies for row in direct_dependencies(entries, source) if not row.get('reversed')]
        if any(row['kind']=='PROCESS_ARRIVAL' and balance(row,'received_quantity')>0 for row in dependencies):
            raise HTTPException(409,'外发到厂仍有待点收量，请先处理实际到厂凭证')
    if any(row['business_date'] > entry['business_date'] for row in dependencies):
        raise HTTPException(409, '结案日期不能早于已登记的相关收发日期')
    charged = ('received_quantity', 'returned_quantity') if kind == 'PACK_CLOSE' else ('received_quantity',)
    amount = max(Decimal(0), balance(original, *charged))
    if not amount and kind != 'TASK_CLOSE':
        raise HTTPException(409, '原单没有待处理余量')
    # The explicit whole-task close settles nonzero differences only. It does
    # not consume inventory or assert the physical whereabouts of input.
    if kind == 'TASK_CLOSE':
        differences = []
        for row in dependencies:
            if row['kind'] != 'PROCESS_SEND' or row['data'].get('task_id') != original['id']:
                continue
            gap = max(Decimal(0), balance(row, 'consumed_quantity', 'raw_returned_quantity'))
            if gap:
                differences.append(dict(send_id=row['id'], source_no=row['data'].get('source_no',''), source_line=row['data'].get('source_line',''),
                                        item_code=row['data'].get('item_code',''), unit=row['data']['unit'], process_state=row['data']['process_state'],
                                        quantity=wh.text(gap)))
        data['settled_input_differences'] = differences
        data['settled_output_difference'] = wh.text(amount)
        data['task_close_voucher'] = original['data'].get('source_no') or f"加工任务-{original['business_date']}-{original['sequence']}"
    original.update(closed=True, closed_quantity=wh.text(amount))
    wh.describe_item(data, original['data'])
    data.update(quantity=wh.text(amount), counterparty=original['data']['counterparty'])


def correction(stock, entries, entry, target):
    data, kind = entry['data'], target['kind']
    related_on_or_before(entry, target)
    wh.required(data, 'reason')
    validate_correction(entries, entry, target)
    source = target['data']
    amount = wh.decimal(source['quantity'])
    original = entries.get(source.get('original_id'))
    wh.describe_item(data, source)
    data.update(quantity=wh.text(amount), counterparty=source['counterparty'], reversed_kind=kind)
    if kind in CREATES_BATCH | {'RETURN'}:
        batch = stock[target['id']]
        if wh.decimal(batch['quantity']) != amount:
            raise HTTPException(409, '原批次数量已变化，不能直接冲销')
        batch.update(quantity='0', inbound_quantity='0')
    if kind in {'PACK_RECEIVE', 'REWORK_RETURN', 'PROCESS_RETURN', 'RETURN'}:
        closure_owner = entries[original['data']['task_id']] if kind in {'PROCESS_RETURN', 'RETURN'} else original
        require_open(closure_owner)
        field = {'PROCESS_RETURN': 'returned_quantity', 'RETURN': 'raw_returned_quantity'}.get(kind, 'received_quantity')
        adjust(original, field, -amount)
        if kind == 'PROCESS_RETURN':
            adjust(original, 'consumed_quantity', -wh.decimal(source['consumed_quantity']))
            adjust(closure_owner, 'received_quantity', -amount)
    if kind == 'DEFECT_RETURN' and original:
        adjust(original, 'defect_returned_quantity', -amount)
    if kind == 'REWORK_SEND':
        batch = wh.batch_for(stock, source['batch_id'])
        adjust(batch, 'quantity', amount)
        adjust(batch, 'rework_quantity', -amount)
        batch['last_business_date'] = max(batch['last_business_date'], entry['business_date'])
        receipt = entries.get(source.get('rework_root_id'))
        if receipt:
            adjust(receipt, 'receipt_reworked_quantity', -amount)
    if kind in CLOSURES:
        original.update(closed=False, closed_quantity='0')
    target['reversed'] = True


def apply(stock, entries, entry):
    """Handle semi-only events and leave shared fabric events on their existing path."""
    if stock_controls.apply(stock, entries, entry):
        return True
    data, kind = entry['data'], entry['kind']
    original = entries.get(data.get('original_id'), {})
    raw_return = original['kind'] == 'PROCESS_SEND' if original else False
    from app.services import semi_outside
    if kind == 'CORRECTION':
        raw_correction = original.get('kind') == 'RETURN' and entries.get(original['data'].get('original_id'), {}).get('kind') == 'PROCESS_SEND'
        if original.get('kind') not in CORRECTABLE and not raw_correction:
            return False
        target = wh.original_for(entries, data['original_id'], CORRECTABLE | {'RETURN'})
        if target['kind']=='PROCESS_RETURN' and target['data'].get('arrival_id'):
            semi_outside.reverse_point(stock,entries,entry,target)
        elif target['kind']=='PROCESS_ARRIVAL':
            validate_correction(entries,entry,target)
            if wh.decimal(target.get('received_quantity','0')):raise HTTPException(409,'到厂凭证已有实际点收，请先冲销点收')
            wh.describe_item(data,target['data']);data.update(quantity=target['data']['quantity'],reversed_kind='PROCESS_ARRIVAL');target['reversed']=True
        else:correction(stock, entries, entry, target)
    elif kind=='PROCESS_ARRIVAL':
        semi_outside.arrive(stock,entries,entry)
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
        elif kind == 'PROCESS_RETURN':
            if data.get('arrival_id'):semi_outside.point(stock,entries,entry,amount)
            else:receive_process(stock, entries, entry, amount)
        else:
            return_process_input(stock, entries, entry, amount)
    else:
        return False
    entries[entry['id']] = entry
    return True
