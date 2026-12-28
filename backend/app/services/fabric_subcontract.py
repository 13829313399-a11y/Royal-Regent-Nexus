"""Fabric subcontract orders. Stock postings and their order vouchers commit together."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.fabric_subcontract import Action, Order, Processor, Quote, SupplementPrice
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import fabric_fees as fees, fabric_master, fabric_roll_issues as approvals, warehouse_operations as wh
from app.services import fabric_subcontract_attribution as allocation
from app.services.transaction_lock import lock_transaction

SOURCE = 'FABRIC_SUBCONTRACT'
PROCESSOR, ORDER, ACTION = 'SUB_PROCESSOR', 'SUB_ORDER', 'SUB_ACTION'
ENGINEERING = {'电绣', '丝印'}
ZERO = Decimal(0)
LOSS_APPROVAL = 'SUBCONTRACT_LOSS'
RAW_RETURNS = ('RAW_RETURN', 'CUTOVER_RAW_RETURN')


def require(condition, detail, status=422):
    if not condition:
        raise HTTPException(status, detail)


def materials(db):
    result = {}
    for row in fabric_master.records(db):
        if row.kind == 'MATERIAL' and row.status == 'ACTIVE':
            data = fabric_master.record_data(row)['data']
            if data.get('category') and data.get('unit'):
                result[row.id] = dict(id=row.id, item_code=row.code, item_name=row.name,
                                      material_category=data['category'], unit=data['unit'], revision=row.revision)
    return result


def indexed(entries, kind, key):
    return {e['data'][key]: e['data'] for e in entries.values() if e['kind'] == kind}


def batch_info(batch):
    return {k: batch.get(k, '') for k in ('id', 'item_code', 'item_name', 'unit', 'material_category',
                                           'location', 'location_id', 'lot', 'roll_no', 'customer_name')}


def usable(batch, places):
    return (batch.get('location_id') in places and batch['quality_status'] not in {'REJECTED', 'HOLD'}
            and Decimal(batch['quantity']) > 0)


def loss_index(entries):
    decisions = {row['data']['approval_id']: row for row in entries.values() if row['kind'] == approvals.DECISION}
    requests = {}
    for row in entries.values():
        body = row['data']
        if row['kind'] != approvals.APPROVAL or body.get('approval_type') != LOSS_APPROVAL:
            continue
        decision = decisions.get(row['id'])
        decided = decision['data'] if decision else {}
        requests[row['id']] = dict(id=row['id'], order_id=body['order_id'],
            status=decided.get('status', 'PENDING'), business_date=body['proposed']['business_date'],
            submitted_at=row['occurred_at'], submitted_by=row['actor_name'], reason=body['proposed']['reason'],
            shortfalls=body['proposed']['shortfalls'], raw_loss=body['proposed']['raw_loss'],
            rework_loss=body['proposed']['rework_loss'], decision_note=decided.get('reason', ''),
            closure_id=decided.get('closure_id', ''), decided_by=decision['actor_name'] if decision else '',
            decided_at=decision['occurred_at'] if decision else '')
    return requests


def has_loss(facts):
    return bool(facts['shortfalls'] or facts.get('raw_loss') or facts.get('rework_loss') or facts.get('normal_loss'))


def close_basis(entries, order_id):
    return [row['id'] for row in entries.values() if row['kind'] == ACTION and row['data']['order_id'] == order_id]


@dataclass
class OrderRecords:
    actions: list = field(default_factory=list)
    legacy_returns: list = field(default_factory=list)
    movements: list = field(default_factory=list)
    batches: list = field(default_factory=list)
    loss_requests: list = field(default_factory=list)


def group_order_records(entries, stock):
    groups = defaultdict(OrderRecords)
    sends, receipts = defaultdict(set), defaultdict(set)
    movements = []
    for entry in entries.values():
        body = entry['data']
        if entry['kind'] == ACTION:
            order_id = body['order_id']
            groups[order_id].actions.append(entry)
            if body['kind'] == 'SEND':
                sends[body['stock_id']].add(order_id)
            elif body['kind'] == 'RECEIVE':
                receipts[body['stock_id']].add(order_id)
        elif entry['kind'] in {'ISSUE', 'TRANSFER', 'RETURN', 'CORRECTION'}:
            movements.append(entry)
    for approval in loss_index(entries).values():
        groups[approval['order_id']].loss_requests.append(approval)

    # Stock postings can precede their order voucher. Resolve ownership after all vouchers are known.
    for entry in movements:
        target = entries.get(entry['data'].get('original_id'), {}) if entry['kind'] == 'CORRECTION' else entry
        body = target.get('data', {})
        if target.get('kind') == 'RETURN':
            for order_id in sends.get(body.get('original_id'), ()):
                groups[order_id].legacy_returns.append(entry)
            batch = stock.get(target['id'], {})
        else:
            batch = stock.get(body.get('batch_id'), {})
        if batch:
            for order_id in receipts.get(wh.subcontract_receipt_root(batch, entries), ()):
                groups[order_id].movements.append(entry)
    for batch in stock.values():
        for order_id in receipts.get(wh.subcontract_receipt_root(batch, entries), ()):
            groups[order_id].batches.append(batch)
    return groups


def order_events(order_id, entries, records):
    rows = {e['id']: dict(**e['data'], id=e['id'], actor=e['actor_name'], recorded_at=e['occurred_at'])
            for e in records.actions}
    sends = {r['stock_id']: r for r in rows.values() if r['kind'] == 'SEND'}
    linked = {r['stock_id'] for r in rows.values() if r.get('stock_id')}
    legacy = {}
    for e in records.legacy_returns:
        if e['id'] in linked:
            continue
        body = e['data']
        original = body.get('original_id')
        if e['kind'] == 'RETURN' and original in sends:
            kind, parent = 'RAW_RETURN', sends[original]
            legacy[e['id']] = parent
        elif e['kind'] == 'CORRECTION' and original in legacy:
            kind, parent = 'VOID', rows[original]
        else:
            continue
        rows[e['id']] = dict(id=e['id'], order_id=order_id, kind=kind, target_id=parent['id'],
            stock_id=e['id'], legacy=True, business_date=e['business_date'], quantity=parent['quantity'] if kind == 'VOID' else body['quantity'],
            unit=parent['unit'], item_name=parent['item_name'], actor=e['actor_name'], recorded_at=e['occurred_at'],
            voucher=body.get('source_no') or e['id'], location=body.get('location', ''), reason=body.get('reason', ''))
    return sorted(rows.values(), key=lambda row: entries[row['id']]['sequence'])


def active_events(rows, through):
    """Apply reversals only from their business date, including when backdating a receipt."""
    voided = {r['target_id'] for r in rows if r['kind'] == 'VOID' and r['business_date'] <= through}
    return [r for r in rows if r['business_date'] <= through and r['id'] not in voided]


def net_by_send(active):
    # order_events already joins historical direct stock returns and skips linked duplicates.
    returned = defaultdict(Decimal)
    for row in active:
        if row['kind'] in RAW_RETURNS:
            returned[row['target_id']] += Decimal(row['quantity'])
    return {r['id']: Decimal(r['quantity']) - returned[r['id']] for r in active if r['kind'] == 'SEND'}


def input_sources(active, net, entries):
    return {r['stock_id']: entries[r['stock_id']]['batch_snapshot'] for r in active
            if r['kind'] == 'SEND' and net[r['id']] > 0}


def input_customer(sources):
    owners = {batch.get('customer_name', '') for batch in sources.values()}
    return next(iter(owners)) if len(owners) == 1 else ''


def detail(order, entries, stock, places, records):
    rows = order_events(order['id'], entries, records)
    voided = {r['target_id'] for r in rows if r['kind'] == 'VOID'}
    active = [r for r in rows if r['id'] not in voided]
    net = net_by_send(active)
    closure = next((r for r in active if r['kind'] == 'CLOSE'), None)
    shortfalls = {line['output_id']: line['quantity'] for line in closure['shortfalls']} if closure else {}
    inputs = {r['id']: dict(r) for r in order['inputs']}
    for r in active:
        if r['kind'] == 'SELECT':
            inputs[r['batch']['id']] = {**r['batch'], 'planned': r['quantity']}
        elif order.get('requirements') and r['kind'] == 'SEND':
            # Batches are actuals. The immutable material plan lives on the order.
            inputs.setdefault(r['target_id'], {**r['batch'], 'planned': '0'})
    def total(kind, key, field='target_id'):
        return sum((Decimal(r['quantity']) for r in active if r['kind'] == kind and r.get(field) == key), ZERO)
    for line in inputs.values():
        line['customer_name'] = (stock.get(line['id'], line).get('customer_name') or '').strip()
        line['planned'] = wh.text(Decimal(line['planned']) + total('ADD_INPUT', line['id']))
        line['sent'] = wh.text(total('SEND', line['id']))
        net_sent = sum((net[r['id']] for r in active if r['kind'] == 'SEND' and r['target_id'] == line['id']), ZERO)
        line['returned'] = wh.text(Decimal(line['sent']) - net_sent)
        line['net_sent'] = wh.text(net_sent)
        if order.get('requirements'):
            line['planned'] = line['sent']
    if order.get('requirements'):
        totals = defaultdict(Decimal)
        for send in active:
            if send['kind'] == 'SEND' and not send.get('remake_id'):
                totals[material_key(inputs[send['target_id']])] += net[send['id']]
        order = {**order, 'requirements': [
            {**line, 'net_sent': wh.text(totals[material_key(line)])} for line in order['requirements']
        ]}
    receipts = {r['stock_id']: r['output_id'] for r in active if r['kind'] == 'RECEIVE'}
    linked_stock = {r['stock_id'] for r in rows if r.get('stock_id')}
    other_movements = []
    for entry in records.movements:
        kind, body = entry['kind'], entry['data']
        if entry['id'] in linked_stock:
            continue
        original = entries.get(body.get('original_id', ''), {})
        target = original if kind == 'CORRECTION' else entry
        target_body = target.get('data', {})
        batch = stock.get(target['id'] if target.get('kind') == 'RETURN' else target_body.get('batch_id', ''), {})
        other_movements.append(dict(id=entry['id'], kind=kind, business_date=entry['business_date'],
            actor=entry['actor_name'], voucher=body.get('source_no'), original_id=body.get('original_id', ''),
            item_name=batch['item_name'], unit=batch['unit'], quantity=target_body.get('quantity', ''),
            recipient=target_body.get('counterparty',''), destination=target_body.get('purpose',''),
            reversed=entry.get('reversed', False)))
    batches, rework_batches = [], []
    for batch in records.batches:
        receipt_root = wh.subcontract_receipt_root(batch, entries)
        output_id = receipts.get(receipt_root)
        if output_id is None or batch.get('location_id') not in places or Decimal(batch['quantity']) <= 0:
            continue
        row = {**batch_info(batch), 'output_id': output_id, 'available': batch['quantity'],
               'quality_status': batch['quality_status']}
        # The zero-cost defective return is eligible for repair, not normal order re-issue.
        if receipt_root == batch['original_batch_id'] and usable(batch, places):
            batches.append(row)
        limit = wh.subcontract_rework_limit(batch, entries)
        if limit > 0:
            rework_batches.append({**row, 'rework_limit': wh.text(limit)})
    outputs = []
    for line in order['outputs']:
        key = line['id']
        reworked = total('REWORK', key, 'output_id')
        received = total('RECEIVE', key, 'output_id') - reworked
        delivered = total('DELIVER', key) - reworked
        outputs.append({**line, 'received': wh.text(received), 'delivered': wh.text(delivered),
                        'reworked': wh.text(reworked),
                        'outstanding': '0' if closure else wh.text(Decimal(line['planned']) - received),
                        'undelivered': '0' if closure else wh.text(Decimal(line['planned']) - delivered),
                        'closed_shortfall': shortfalls.get(key, '0'),
                        'uncounted': wh.text(delivered - received),
                        'available': wh.text(sum((Decimal(b['available']) for b in batches if b['output_id'] == key), ZERO))})
    for row in rows:
        row['voided'] = row['id'] in voided
    allocatable = {row['id'] for row in allocation.eligible_sends(rows, entries, '9999-12-31')} if order.get('fee_version') or order['process'] == '贴合' else set()
    for row in rows:
        if row['kind'] == 'DELIVER':
            row['remaining'] = wh.text(Decimal(row['quantity']) - total('RECEIVE', row['id']))
        elif row['kind'] == 'SEND':
            unreturned = net.get(row['id'], ZERO)
            row['returnable'] = wh.text(unreturned)
            row['remaining'] = wh.text(max(ZERO, unreturned - total('SIGN', row['id'])))
            if row.get('cutover'):
                physical = Decimal(row['batch']['cutover_raw_outside']) - (Decimal(row['quantity']) - unreturned)
                row['returnable'] = wh.text(max(ZERO, min(unreturned, physical)))
                row['remaining'] = '0'
            if row['id'] in allocatable:
                source, (available, _, _) = allocation.raw_capacity({'events': rows}, row, entries, '9999-12-31')
                row['raw_source'] = source
                row['unallocated'] = wh.text(max(ZERO, available))
                if row.get('cutover') or order.get('fee_version'):
                    row['returnable'] = wh.text(min(Decimal(row['returnable']), max(ZERO, available)))
        elif row['kind'] == 'REWORK' and not row['voided']:
            row['remaining'] = wh.text(allocation.rework_available({'events': rows}, row, '9999-12-31'))
    source_no = next((r['voucher'] for r in reversed(rows) if r['kind'] == 'SOURCE'), order['source_no'])
    customer = input_customer(input_sources(active, net, entries))
    return {**order, 'source_no': source_no, 'customer_name': customer, 'inputs': list(inputs.values()), 'outputs': outputs, 'batches': batches, 'events': rows,
            'rework_batches': rework_batches, 'other_movements': other_movements, 'closure': closure,
            'loss_approvals': records.loss_requests}


def workspace(db):
    wh.ensure_schema(db)
    stock, entries = wh.projection(db, 'fabric')
    locations = wh.locations.catalog(db, 'fabric')
    places = {loc['id'] for loc in locations}
    orders = indexed(entries, ORDER, 'id')
    records = group_order_records(entries, stock)
    from app.services.fabric_settlements import cases
    charges, incidents, updates = defaultdict(list), defaultdict(list), defaultdict(dict)
    for line in fees.fee_lines(entries):
        charges[line['order_id']].append(line)
    for incident in cases(entries):
        incidents[incident['order_id']].append(incident)
    for row in entries.values():
        if row['kind'] == fees.PRICE:
            updates[row['data']['order_id']][row['id']] = row
    views = []
    for key, order in reversed(orders.items()):
        view = detail(fees.apply_prices(order, updates[key]), entries, stock, places, records[key])
        from app.services.fabric_processing_cost import order_costs
        views.append(dict(view, fee_lines=charges[key], incidents=incidents[key],
                          order_costs=order_costs(view, charges[key]) if order.get('fee_version') else []))
    return dict(revision=max((e['sequence'] for e in entries.values()), default=0),
                processors=list(indexed(entries, PROCESSOR, 'id').values()), materials=list(materials(db).values()),
                stock=[{**batch_info(b), 'available': b['quantity']} for b in stock.values() if usable(b, places)],
                locations=locations, quotes=fees.quotes(entries), orders=views)


def pending_summary(db, stock, entries, day, *, include_queue=False):
    places = {row['id'] for row in wh.locations.catalog(db, 'fabric')}
    records = group_order_records(entries, stock)
    pending = []

    def quantities(outputs, field):
        totals = defaultdict(Decimal)
        for line in outputs:
            quantity = Decimal(line[field])
            if quantity > 0:
                totals[line['unit']] += quantity
        return [dict(unit=unit, quantity=wh.text(quantity)) for unit, quantity in sorted(totals.items())]

    for order in indexed(entries, ORDER, 'id').values():
        current = detail(order, entries, stock, places, records[order['id']])
        if current['closure']:
            continue
        outputs = current['outputs']
        undelivered = quantities(outputs, 'undelivered')
        waiting = quantities(outputs, 'uncounted')
        sent = any(Decimal(line['net_sent']) > 0 for line in current['inputs'])
        outside = bool(undelivered and (sent or any(
            Decimal(line['delivered']) > 0 or Decimal(line['reworked']) > 0 for line in outputs)))
        pending.append(dict(id=order['id'], source_no=current['source_no'],
            processor=order['processor']['name'], process=order['process'], due_date=order['due_date'],
            outside=outside, late=outside and order['due_date'] < day, waiting=waiting,
            outstanding=quantities(outputs, 'outstanding'), undelivered=undelivered if outside else [],
            loss_pending=any(item['status'] == 'PENDING' for item in current['loss_approvals'])))
    pending.sort(key=lambda row: (not row['late'], not row['waiting'], row['due_date'], row['id']))
    return dict(total=len(pending), outside=sum(row['outside'] for row in pending),
                late=sum(row['late'] for row in pending), waiting=sum(bool(row['waiting']) for row in pending),
                items=pending if include_queue else pending[:3])


def processor_catalog(db):
    wh.ensure_schema(db)
    scope = (WarehouseOperation.factory_id == wh.FACTORY, WarehouseOperation.warehouse == 'fabric')
    revision = db.scalar(select(func.max(WarehouseOperation.sequence)).where(*scope)) or 0
    rows = db.scalars(select(WarehouseOperation).where(*scope, WarehouseOperation.kind.in_([PROCESSOR, fees.QUOTE]),
                      WarehouseOperation.sequence <= revision).order_by(WarehouseOperation.sequence))
    processors, quotes = {}, []
    for row in rows:
        value = wh.entry_data(row)['data']
        if row.kind == fees.QUOTE:
            quotes.append(value)
        else:
            processors[value['id']] = value
    return dict(revision=revision, processors=list(processors.values()), quotes=quotes, materials=list(materials(db).values()))


def save_processor(payload, entries):
    processors = indexed(entries, PROCESSOR, 'id')
    if payload.id:
        require(payload.id in processors, '找不到这家加工厂', 404)
        require(payload.code == processors[payload.id]['code'], '加工厂编号保存后不可更换')
    require(not any(p['id'] != payload.id and p['code'].casefold() == payload.code.casefold()
                    for p in processors.values()), '加工厂编号已存在', 409)
    return {**payload.model_dump(include={'code', 'name', 'processes', 'phone', 'contact', 'active'}),
            'cutoff_day': payload.cutoff_day if 'cutoff_day' in payload.model_fields_set
                          else processors.get(payload.id, {}).get('cutoff_day'),
            'id': payload.id or 'JG-' + uuid4().hex[:16]}


def material_key(row):
    return row['item_code'], row['unit'], row['material_category']


def open_order(db, payload, stock, entries, places, actor, now):
    require(payload.process not in ENGINEERING, '待工程系统带出指定加工厂，仓库不能自行选厂', 409)
    processor = indexed(entries, PROCESSOR, 'id').get(payload.processor_id)
    require(processor and processor['active'] and payload.process in processor['processes'], '请选用该工艺已启用的加工厂')
    require(payload.due_date >= payload.business_date, '交期不能早于开单日期')
    if payload.previous_order_id:
        require(payload.previous_order_id in indexed(entries, ORDER, 'id'), '前序委外单不属于本仓', 404)
    require(payload.source_no, '请填写工程单号，按工程单登记加工需求和用料')
    # Keep the old schema readable for exact retries, never open new batch-based plans.
    require(payload.requirements and not payload.inputs, '请按工程单登记用料和数量，发料时再选择库存卷')
    catalog = materials(db)
    for line in [*payload.requirements, *payload.outputs]:
        require(line.id in catalog and line.revision == catalog[line.id]['revision'],
                '物料资料已变化，请刷新并重新核对工程单上的料号、名称和单位', 409)
    requirements = []
    for line in payload.requirements or []:
        requirements.append({**catalog[line.id], 'planned': wh.text(wh.quantity(line.quantity, '工程用量'))})
    require(len({r['item_code'] for r in requirements}) == len(requirements), '请合并同料号工程用量')
    outputs = []
    for line in payload.outputs:
        outputs.append({**catalog[line.id], 'planned': wh.text(wh.quantity(line.quantity, '应回数量'))})
    if payload.process == '捆条':
        require(all(line['unit'] == '码' for line in outputs + requirements), '捆条原料和产物的主账单位须为码')
    order = dict(id='WW-' + uuid4().hex[:16].upper(), process=payload.process, processor=processor,
                warehouse='fabric', business_date=payload.business_date.isoformat(), due_date=payload.due_date.isoformat(),
                source_no=payload.source_no, customer_name='', previous_order_id=payload.previous_order_id, outputs=outputs,
                trace_attribution=payload.process == '贴合', inputs=[], requirements=requirements)
    if payload.fkb_no:
        order['fkb_no'] = payload.fkb_no
    # Idempotent retries return the persisted order in execute() before reaching here.
    # A client version flag cannot opt a new order out of fees or pending pricing.
    return fees.price_order(order, payload, entries, actor, now)


def preview_order(db, actor, payload):
    wh.ensure_schema(db)
    stock, entries = wh.projection(db, 'fabric')
    require(payload.expected_revision == max((e['sequence'] for e in entries.values()), default=0),
            '库存或报价已变化，请刷新核对后再试算', 409)
    now = business_now()
    require(payload.business_date <= now.date(), '实际业务日期不能晚于今天')
    order = open_order(db, payload, stock, entries, set(), actor, now)
    return {**order, 'id': '', 'preview': True}


def safe_allowance(rows, day, current, changes):
    """A backdated debit must fit every later daily closing balance, including corrections."""
    events = {r['id']: r for r in rows}
    later = defaultdict(Decimal)
    for r in rows:
        if r['business_date'] <= day:
            continue
        void = r['kind'] == 'VOID'
        original = events[r['target_id']] if void else r
        change = changes.get((original['kind'], original['target_id']))
        if change:
            later[r['business_date']] += (-change if void else change) * Decimal(original['quantity'])
    balance = lowest = Decimal(current)
    for date in sorted(later, reverse=True):
        balance -= later[date]
        lowest = min(lowest, balance)
    return lowest


def raw_allowance(view, line, day):
    if view.get('requirements'):
        key = material_key(line)
        plan = next((p for p in view['requirements'] if material_key(p) == key), None)
        require(plan, '该卷料号、分类或单位与工程用料不符', 409)
        # Include every roll and voided event for backdated checks across the material.
        supplements = {r['id'] for r in view['events'] if r.get('remake_id')}
        supplements.update([r['id'] for r in view['events'] if r['kind'] in RAW_RETURNS and r['target_id'] in supplements])
        rows = [r for r in view['events'] if r['id'] not in supplements and r['target_id'] not in supplements]
        sends = [r for r in rows if r['kind'] == 'SEND' and material_key(r['batch']) == key]
        changes = {('SEND', r['target_id']): -1 for r in sends}
        changes.update({('RAW_RETURN', r['id']): 1 for r in sends})
        return safe_allowance(rows, day, Decimal(plan['planned']) - Decimal(plan['net_sent']), changes)
    batch = line['id']
    changes = {('ADD_INPUT', batch): 1, ('SEND', batch): -1, ('SELECT', batch): 1}
    changes.update({('RAW_RETURN', send['id']): 1 for send in view['events']
                    if send['kind'] == 'SEND' and send['target_id'] == batch})
    return safe_allowance(view['events'], day, Decimal(line['planned']) - Decimal(line['net_sent']), changes)


def delivery_allowance(view, output, day):
    changes = {('DELIVER', output['id']): -1}
    changes.update({('REWORK', row['target_id']): 1 for row in view['events']
                    if row['kind'] == 'REWORK' and row['output_id'] == output['id']})
    return safe_allowance(view['events'], day, output['undelivered'], changes)


def record_action(db, actor, state, payload, order_id, stock, entries, places):
    order = indexed(entries, ORDER, 'id').get(order_id)
    require(order, '布料仓委外单不存在', 404)
    view = detail(fees.apply_prices(order, entries), entries, stock, places, group_order_records(entries, stock)[order_id])
    kind, target = payload.kind, payload.target_id
    require(kind in {'SELECT', 'ADD_INPUT', 'CLOSE'} or payload.voucher, '请填写原始凭证号')
    day = payload.business_date.isoformat()
    require(day >= order['business_date'], '业务日期不能早于委外单')
    facts = dict(order_id=order_id, kind=kind, target_id=target, business_date=day, voucher=payload.voucher or order_id)
    events = {r['id']: r for r in view['events'] if not r['voided']}
    parent = events.get(target)
    if view['closure']:
        require(kind in {'ISSUE', 'SOURCE'} or
                (kind == 'VOID' and parent and parent['kind'] in {'CLOSE', 'ISSUE'}),
                '委外单已结单，请核对原单；如需继续收发加工料，请先更正结单记录', 409)
    if parent:
        require(day >= parent['business_date'], '日期不能早于关联凭证')
    posted = None
    metadata = {'subcontract_order_id': order_id, 'subcontract_stage': kind, 'processor_id': order['processor']['id']}
    output = None
    inputs = {r['id']: r for r in view['inputs']}
    outputs = {r['id']: r for r in view['outputs']}
    supplier = order['processor']['name']
    if kind == 'CLOSE':
        require(target == order_id, '请从本张委外单结单')
        require(all(Decimal(line['uncounted']) == 0 for line in outputs.values()),
                '还有已到货的布待点收，请先核对到货和实收数量', 409)
        require(all(day >= r['business_date'] for r in view['events']), '结单日期不能早于本单已登记的业务日期')
        shortfalls = [dict(output_id=line['id'], item_name=line['item_name'], unit=line['unit'],
                          quantity=line['outstanding']) for line in outputs.values() if Decimal(line['outstanding']) > 0]
        raw_loss, rework_loss = allocation.loss_evidence(view, entries, day)
        loss = bool(shortfalls or raw_loss or rework_loss or payload.normal_loss)
        require(not loss or payload.reason, '请填写少回或余料损耗原因，再确认结单')
        require(not loss or any(event['kind'] in {'SEND', 'DELIVER'} for event in events.values()),
                '尚无原料实发或加工厂送达记录，不能登记委外损耗', 409)
        facts.update(shortfalls=shortfalls, raw_loss=raw_loss, rework_loss=rework_loss,
                     reason=payload.reason, item_name='', unit='', quantity='')
        check_period(db, facts, stock, entries)
        if payload.normal_loss:
            from app.services.fabric_normal_loss import allocate
            require(payload.reason, '正常损耗均摊请填写原凭证和原因')
            facts.update(normal_loss=True, raw_cost_adjustments=allocate(order, view, entries, facts['accounting_month']))
        return facts
    if kind == 'SOURCE':
        require(target == order_id and not view['source_no'], '该单已有来源依据，不能覆盖', 409)
        return {**facts, 'item_name':'', 'quantity':'', 'unit':''}
    if kind != 'VOID':
        q = wh.quantity(payload.quantity, '本次数量')
        facts['quantity'] = wh.text(q)
        if kind == 'RAW_RETURN':
            # A new posting stays effective from day onward. Even a later return may overlap it.
            void_dates = {r['target_id']: r['business_date'] for r in view['events'] if r['kind'] == 'VOID'}
            duplicate = any(
                r['kind'] in RAW_RETURNS and r['target_id'] == target and r['voucher'] == payload.voucher
                and (r['id'] not in void_dates or max(day, r['business_date']) < void_dates[r['id']])
                for r in view['events'])
        else:
            duplicate = any(r['kind'] == kind and r['target_id'] == target and r['voucher'] == payload.voucher
                            and (kind != 'RECEIVE' or (r.get('location_id',''), r.get('lot',''), r.get('roll_no','')) ==
                                 (payload.location_id, payload.lot, payload.roll_no)) for r in events.values())
        require(kind == 'ADD_INPUT' or not duplicate, '该明细与凭证已登记，请核对原流水；录错请先办理更正', 409)
    require(kind not in {'SELECT', 'ADD_INPUT'}, '开单后用料和数量已锁定，请按工程单发料', 409)
    if kind == 'SEND':
        require(any(Decimal(row['outstanding']) > 0 or Decimal(row['uncounted']) > 0
                    for row in outputs.values()), '加工产物已收齐，不能继续发料', 409)
        batch = stock.get(target)
        require(batch and usable(batch, places), '请选择有可用库存的原料批次', 409)
        line = batch_info(batch) if view.get('requirements') else inputs.get(target)
        require(line and material_key(line) == material_key(batch), '请选择本单指定的原料批次', 409)
        if payload.remake_id:
            from app.services.fabric_settlements import check_supplement
            check_supplement(entries, view, payload, batch, q, facts)
        else:
            require(q <= raw_allowance(view, line, day), '超过该原料在所选日期的计划待发量', 409)
        facts.update(unit=line['unit'], item_name=line['item_name'], destination=supplier, batch=line)
        posted = dict(kind='ISSUE', batch_id=target, counterparty=supplier, purpose='委外原料实发')
    elif kind == 'SIGN':
        require(parent and parent['kind'] == 'SEND' and not parent.get('cutover'), '请选本单本系统的有效实发凭证')
        # Output allocations limit raw returns, but do not reduce the amount sent for signing.
        available = safe_allowance(view['events'], day, Decimal(parent['remaining']),
                                   {('RAW_RETURN', target): -1, ('SIGN', target): -1})
        require(q <= available, '超过该笔实发在所选日期的待签收量', 409)
        facts.update(unit=parent['unit'], item_name=parent['item_name'])
    elif kind == 'RAW_RETURN':
        require(parent and parent['kind'] == 'SEND', '请选择本单有效的原料实发凭证')
        require(q <= Decimal(parent['returnable']), '超过该笔原料实发剩余可退数量', 409)
        facts.update(unit=parent['unit'], item_name=parent['item_name'], location_id=payload.location_id, reason=payload.reason)
        posted = dict(kind='RETURN', original_id=parent['stock_id'], location_id=payload.location_id,
                      lot=parent['batch']['lot'], roll_no=parent['batch']['roll_no'], reason=payload.reason)
        carried = entries[parent['stock_id']]['kind'] == 'SUB_CUTOVER_RAW'
        if carried:
            original = entries[parent['stock_id']]['batch_snapshot']
            # A carried return posts a new receipt, so the stock issue daily limit does not apply.
            physical = Decimal(original['cutover_raw_outside']) - Decimal(inputs[parent['target_id']]['returned'])
            available = safe_allowance(view['events'], day, physical, {(stage, target): -1 for stage in RAW_RETURNS})
            require(q <= available, '超过该笔切账原料在所选日期或后续日期的可退数量', 409)
            facts.update(kind='CUTOVER_RAW_RETURN', cutover_input=parent['target_id'])
            metadata.update(original.get('pricing') or {}, subcontract_cutover_input=True,
                            subcontract_source_ids=[parent['stock_id']])
            posted = dict(kind='RECEIPT', location_id=payload.location_id, lot=payload.lot,
                          roll_no=payload.roll_no, counterparty=supplier, reason=payload.reason,
                          purpose='切账在外原料退回', customer_name=original['customer_name'],
                          **{key: original[key] for key in ('item_code', 'item_name', 'unit', 'material_category')})
        if order['process'] == '贴合' or order.get('fee_version'):
            source = allocation.raw_take(view, parent, entries, day, q, q)
            if carried:
                metadata['valuation_segments'] = {key: source[key] for key in ('priced_quantity', 'free_quantity')}
            if entries[parent['stock_id']]['data'].get('moved_segments'):
                metadata['moved_segments'] = {key: source[key] for key in ('priced_quantity', 'free_quantity')}
            if source.get('input_attribution'):
                metadata['moved_subcontract_attribution'] = source['input_attribution']
    elif kind == 'DELIVER':
        output = outputs.get(target)
        require(output, '请选本单的计划产物')
        require(q <= delivery_allowance(view, output, day), '超过本单在所选日期尚未送达的产物数量', 409)
    elif kind == 'RECEIVE':
        require(parent and parent['kind'] == 'DELIVER', '请先选择加工厂送达批次')
        require(q <= Decimal(parent['remaining']), '超过该送达批次待点收数量', 409)
        output = outputs[parent['output_id']]
        customer = view['customer_name']
        received = allocation.receive_attribution(view, payload, output, q, entries, day)
        facts.update(received)
        fees.record_quantity(payload, output, facts, events)
        if order.get('fee_version'):
            metadata.update(processing_fee_version=1, subcontract_output_id=output['id'])
        slices = received.get('allocations', [])
        carried = [part for part in slices if entries[part['stock_issue_id']]['kind'] == 'SUB_CUTOVER_RAW']
        if carried and len(carried) == len(slices):
            metadata['subcontract_cutover_input'] = True
        elif carried:
            metadata['subcontract_cutover_shares'] = [share for part in carried for share in part['shares']]
        if received.get('rework_id'):
            metadata['subcontract_rework_source_id'] = events[received['rework_id']]['stock_id']
        if view['process'] != '贴合' and received.get('rework_id'):
            original = entries[events[received['rework_id']]['stock_id']]['batch_snapshot']
            customer = original.get('customer_name', '')
            for field in ('stock_policy_history', 'shared_ownership', 'subcontract_source_ids'):
                if field in original:
                    metadata[field] = original[field]
            price = original.get('valuation_override') or original.get('pricing', {})
            metadata.update({field: price[field] for field in ('unit_price', 'price_unit', 'currency', 'price_basis') if field in price})
        elif view['process'] != '贴合' and not order.get('fee_version'):
            active = active_events(view['events'], day)
            sent = input_sources(active, net_by_send(active), entries)
            customer = input_customer(sent)
            if sent:
                metadata['subcontract_source_ids'] = list(sent)
                history = {event['id']: event for part in sent.values() for event in part.get('stock_policy_history', [])}
                if history:
                    metadata['stock_policy_history'] = list(history.values())
                if customer == '共用':
                    metadata['shared_ownership'] = True
        if attribution := received.get('attribution'):
            shares = attribution['shares']
            customer = attribution.get('owner_override') or (allocation.share_owner(shares[0]) if len(shares) == 1 else '')
            metadata['subcontract_attribution'] = attribution
            if order.get('fee_version') and not received.get('rework_id'):
                metadata['subcontract_source_ids'] = attribution['sources']
            if history := attribution.get('stock_policy_history'):
                metadata['stock_policy_history'] = history
            if attribution.get('owner_override'):
                metadata['shared_ownership'] = True
            amounts = {}
            for share in shares:
                allocation.add_amounts(amounts, share['amounts'])
            if len(amounts) == 1 and not any(share['unpriced'] for share in shares):
                currency, amount = next(iter(amounts.items()))
                metadata.update(currency=currency, price_unit=output['unit'],
                                unit_price=wh.text(allocation.multiply(amount, Decimal(1), q)),
                                price_basis='按原实发计价成本结转')
        posted = dict(kind='RECEIPT', item_code=output['item_code'], item_name=output['item_name'], unit=output['unit'],
                      material_category=output['material_category'], location_id=payload.location_id, lot=payload.lot,
                      roll_no=payload.roll_no, counterparty=supplier, purpose='委外产物回仓', customer_name=customer)
        facts.update(location_id=payload.location_id, lot=payload.lot, roll_no=payload.roll_no, customer_name=customer)
    elif kind == 'REWORK':
        batch = next((b for b in view['rework_batches'] if b['id'] == target), None)
        require(batch and q <= Decimal(batch['rework_limit']), wh.REWORK_LIMIT_ERROR, 409)
        require(payload.reason, '请填写退修原因')
        output = outputs[batch['output_id']]
        metadata.update(subcontract_output_id=output['id'],
                        subcontract_receipt_id=wh.subcontract_receipt_root(stock[target], entries))
        facts.update(batch=batch, location=batch['location'], reason=payload.reason)
        fees.record_repair(payload, output, facts)
        posted = dict(kind='SUB_REWORK', batch_id=target, counterparty=supplier, reason=payload.reason,
                      purpose='委外退厂返工')
    elif kind == 'ISSUE':
        batch = next((b for b in view['batches'] if b['id'] == target), None)
        require(batch, '只能领用本委外单已回仓且可发的批次', 409)
        require(payload.recipient and payload.destination, '请填写领料部门和实际去向')
        output = outputs[batch['output_id']]
        facts.update(recipient=payload.recipient, destination=payload.destination, batch=batch)
        posted = dict(kind='ISSUE', batch_id=target, counterparty=payload.recipient, purpose=payload.destination)
    elif kind == 'VOID':
        require(parent and parent['kind'] not in {'VOID', 'SELECT', 'SOURCE'}, '请选本单可更正的有效凭证', 409)
        require(payload.reason, '请填写更正原因')
        require(not parent.get('cutover'), '切账承接凭证保留原始依据，请核对后续实际凭证', 409)
        require(not any(r['target_id'] == target and r['kind'] != 'VOID' for r in events.values()),
                '此凭证已有后续业务，请先核对并更正后续凭证', 409)
        require(not any(r.get('rework_id') == target or any(part['send_id'] == target for part in r.get('allocations', []))
                        for r in events.values()), '已有回仓分摊或回修关联，须先更正后续回仓', 409)
        if parent['kind'] in {'ADD_INPUT', *RAW_RETURNS, 'REWORK'}:
            amount = Decimal(parent['quantity'])
            require(payload.quantity is None or wh.quantity(payload.quantity, '更正数量') == amount, '仅支持整笔冲销')
            if parent['kind'] == 'REWORK':
                from app.services.fabric_settlements import cases
                require(not any(d.get('rework_id') == target for d in cases(entries)),
                        '已有损坏处理，请先更正关联记录', 409)
                require(amount <= delivery_allowance(view, outputs[parent['output_id']], day),
                        '返工恢复的待交数量已用于后续送货，请先核对后续送货记录', 409)
            elif parent['kind'] == 'RAW_RETURN' and events[parent['target_id']].get('remake_id'):
                from app.services.fabric_settlements import check_supplement_return_void
                check_supplement_return_void(entries, view, events[parent['target_id']], day, amount)
            elif parent['kind'] != 'CUTOVER_RAW_RETURN':
                batch_id = parent['target_id'] if parent['kind'] == 'ADD_INPUT' else events[parent['target_id']]['target_id']
                require(amount <= raw_allowance(view, inputs[batch_id], day),
                        '整笔冲销后净已发量将超过计划投入，请先核对后续实发', 409)
        facts.update(reason=payload.reason, quantity=parent['quantity'], unit=parent['unit'], item_name=parent['item_name'])
        if parent.get('stock_id'):
            posted = dict(kind='CORRECTION', original_id=parent['stock_id'], reason=payload.reason)
    if output:
        facts.update(output_id=output['id'], item_name=output['item_name'], unit=output['unit'])
    if payload.packaging and kind in {'SEND', 'RECEIVE'}:
        require(order['process'] == '捆条' and facts['unit'] == '码', '包装明细仅供按码收发的捆条交接')
        facts['packaging'] = [part.model_dump(mode='json') for part in payload.packaging]
    if posted:
        body = WarehouseDocumentRequest(factory_id=wh.FACTORY, request_id=uuid5(payload.request_id, 'stock'),
            expected_revision=payload.expected_revision, business_date=payload.business_date, source_system=SOURCE,
            source_no=payload.voucher, source_line=str(payload.request_id), quantity=facts['quantity'], **posted)
        recorded = wh.post(db, actor, 'fabric', body, _state=state, _commit=False, _metadata=metadata, _rollback=False)
        facts['stock_id'] = recorded['id']
        if kind == 'SEND' and (order['process'] == '贴合' or order.get('fee_version')):
            facts['raw_source'] = allocation.freeze_send({**recorded, 'batch_snapshot': stock[target]})
        if kind == 'REWORK' and recorded['data'].get('moved_subcontract_attribution'):
            facts['attribution'] = recorded['data']['moved_subcontract_attribution']
            if stock[target].get('shared_ownership'):
                facts['attribution'] = {**facts['attribution'], 'owner_override': '共用'}
            if history := stock[target].get('stock_policy_history'):
                facts['attribution'] = {**facts['attribution'], 'stock_policy_history': history}
        if kind in {'RECEIVE', 'RAW_RETURN'}:
            facts['location'] = recorded['data']['location']
    if kind == 'VOID':
        check_period(db, facts, stock, entries)
    return facts


def check_period(db, facts, stock, entries):
    from app.services import fabric_periods
    candidate = dict(kind=ACTION, data=facts, business_date=facts['business_date'])
    facts['accounting_month'] = fabric_periods.assign(fabric_periods.load(db), candidate, stock, entries, writing=True)


def append_entry(db, actor, kind, facts, day, now, sequence, request_id, signature):
    row = WarehouseOperation(id='WJ-' + uuid4().hex[:20], factory_id=wh.FACTORY, warehouse='fabric',
        sequence=sequence, kind=kind, business_date=day.isoformat(), request_id=str(request_id),
        request_hash=signature, payload_json=wh.dump(facts), actor_id=actor.id,
        actor_name=actor.display_name, occurred_at=now.isoformat())
    db.add(row)
    if kind == ACTION and facts.get('reason'):
        from app.services.fabric_reasons import record
        page = {'REWORK': 'rework', 'RAW_RETURN': 'raw', 'CUTOVER_RAW_RETURN': 'raw',
                'CLOSE': 'close', 'VOID': 'sub_void'}.get(facts['kind'])
        if page:
            record(db, page, row.id, row.business_date, actor, facts['reason'], reference=facts['order_id'],
                   material=facts.get('item_name', ''), quantity=facts.get('quantity', ''), unit=facts.get('unit', ''))
    return row


def submit_loss(db, actor, state, entries, payload, result, signature):
    body = dict(approval_type=LOSS_APPROVAL, order_id=result['order_id'], submitted_actor_id=actor.id,
                command=payload.model_dump(mode='json'), proposed=result, basis=close_basis(entries, result['order_id']))
    row = approvals.append(db, actor, state, entries, approvals.APPROVAL, payload.request_id, signature, body)
    entries[row['id']] = row
    return {**result, 'approval': loss_index(entries)[row['id']]}


def approve_loss(db, actor, order_id, approval_id, decision):
    wh.ensure_schema(db)
    try:
        state = wh.procurement.lock_factory(db)
        stock, entries = wh.projection(db, 'fabric')
        current = loss_index(entries).get(approval_id)
        require(current and current['order_id'] == order_id, '找不到本张委外单的损耗审批', 404)
        reviewer = approvals.current_actor(db, actor.id)
        require(reviewer and approvals.can_approve(reviewer), '无布料仓损耗结案审批权限', 403)
        if approvals.prior_decision(db, entries, approval_id, reviewer):
            db.rollback()
            return current
        proposed = entries[approval_id]['data']
        status, note, closure_id = 'RETURNED', decision.reason, ''
        if decision.decision == 'RETURN':
            require(note, '请填写退回原因')
        else:
            submitted = approvals.current_actor(db, proposed['submitted_actor_id'])
            if not submitted or not approvals.can_operate(submitted):
                note = '提审人的发料权限已变化，请由原单重新提交'
            elif close_basis(entries, order_id) != proposed['basis']:
                note = '原单收发、返工或欠料已变化，请从原委外单重新核对'
            else:
                command = Action(**{**proposed['command'], 'expected_revision': approvals.revision(entries),
                                    'approval_action': None})
                places = {p['id'] for p in wh.locations.catalog(db, 'fabric')}
                try:
                    facts = record_action(db, reviewer, state, command, order_id, stock, entries, places)
                    comparable = facts if 'accounting_month' in proposed['proposed'] else {key: value for key, value in facts.items() if key != 'accounting_month'}
                    require(comparable == proposed['proposed'] and has_loss(facts),
                            '拟结案尾差或来源已变化，请核对原委外单', 409)
                except HTTPException as error:
                    if error.status_code not in {409, 422}:
                        raise
                    note = str(error.detail)
                else:
                    original = db.get(WarehouseOperation, approval_id)
                    facts.update(approval_id=approval_id, approved_by=reviewer.display_name)
                    from app.services.fabric_reasons import submitted_catalog
                    with submitted_catalog(db, proposed):
                        row = append_entry(db, reviewer, ACTION, facts, command.business_date, business_now(),
                                           approvals.revision(entries) + 1, uuid5(UUID(original.request_id), 'loss-close'),
                                           original.request_hash)
                    db.flush()
                    state.revision += 1
                    entries[row.id] = wh.entry_data(row)
                    status, closure_id = 'APPROVED', row.id
        original = db.get(WarehouseOperation, approval_id)
        facts = dict(approval_id=approval_id, status=status, reason=note, closure_id=closure_id, reviewer_id=reviewer.id)
        row = approvals.append(db, reviewer, state, entries, approvals.DECISION,
                               uuid5(UUID(original.request_id), 'loss-decision'), wh.digest(facts), facts)
        entries[row['id']] = row
        result = loss_index(entries)[approval_id]
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def execute(db, actor, payload, order_id='', *, state=None):
    kind = {Processor: PROCESSOR, Order: ORDER, Quote: fees.QUOTE, SupplementPrice: fees.PRICE, Action: ACTION}[type(payload)]
    combined_receipt = kind == ACTION and payload.kind == 'DELIVER_AND_RECEIVE'
    command = payload.model_dump(mode='json')
    # Keep request hashes of older, single-stage actions stable across upgrades.
    if command.get('received_quantity') is None:
        command.pop('received_quantity', None)
    if kind == PROCESSOR and 'cutoff_day' in payload.model_fields_set:
        command['cutoff_day'] = payload.cutoff_day
    signature = wh.digest([kind, order_id, actor.id, command])
    wh.ensure_schema(db)
    own_transaction = state is None
    try:
        if own_transaction and isinstance(payload, Action) and payload.kind == 'VOID':
            lock_transaction(db, 'cutting-master', wh.FACTORY)
        if own_transaction:
            state = wh.procurement.lock_factory(db)
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            require(old.request_hash == signature, '请求编号已用于其他操作', 409)
            if old.kind == approvals.APPROVAL and kind == ACTION and payload.kind == 'CLOSE':
                _, entries = wh.projection(db, 'fabric')
                result = {**wh.entry_data(old)['data']['proposed'], 'approval': loss_index(entries)[old.id]}
            else:
                require(old.kind == kind, '请求编号已用于其他操作', 409)
                result = wh.entry_data(old)['data']
            if own_transaction:
                db.rollback()
            return result
        if kind in (ORDER, ACTION):
            require(not payload.customer_name, '委外回仓的客户名称由投入原料继承，不能手工填写')
        stock, entries = wh.projection(db, 'fabric')
        revision = max((e['sequence'] for e in entries.values()), default=0)
        require(revision == payload.expected_revision, '库存或委外单已变化，请刷新核对后再保存', 409)
        now = business_now()
        day = getattr(payload, 'business_date', now.date())
        require(day <= now.date(), '实际业务日期不能晚于今天')
        places = {p['id'] for p in wh.locations.catalog(db, 'fabric')}
        if kind == PROCESSOR:
            result = save_processor(payload, entries)
        elif kind == ORDER:
            result = open_order(db, payload, stock, entries, places, actor, now)
        elif kind == fees.QUOTE:
            result = fees.save_quote(payload, actor, now, entries, materials(db))
        elif kind == fees.PRICE:
            result = fees.supplement(db, order_id, payload, entries, actor, now)
        else:
            if combined_receipt:
                delivery = payload.model_copy(update={'kind': 'DELIVER', 'received_quantity': None})
                facts = record_action(db, actor, state, delivery, order_id, stock, entries, places)
                revision += 1
                row = append_entry(db, actor, ACTION, facts, day, now, revision, f'{payload.request_id}:delivery', signature)
                db.flush()
                entries[row.id] = wh.entry_data(row)
                payload = payload.model_copy(update={'kind': 'RECEIVE', 'target_id': row.id,
                    'quantity': payload.received_quantity, 'received_quantity': None, 'expected_revision': revision})
            result = record_action(db, actor, state, payload, order_id, stock, entries, places)
        direct_loss = None
        if kind == ACTION and payload.kind == 'CLOSE':
            require(not any(row['order_id'] == order_id and row['status'] == 'PENDING'
                            for row in loss_index(entries).values()),
                    '这张委外单已有待审批的损耗结案，请从原审批办理', 409)
            if has_loss(result):
                current = approvals.current_actor(db, actor.id)
                require(current and approvals.can_operate(current), '布料仓收发权限已变化', 403)
                if payload.approval_action == 'SUBMIT':
                    reply = submit_loss(db, current, state, entries, payload, result, signature)
                    db.commit()
                    return reply
                require(approvals.can_approve(current), '损耗或少回须由主管或经理批准，请先提交审批', 403)
                direct_loss = dict(approval_type=LOSS_APPROVAL, order_id=order_id, command=command,
                                   proposed=result.copy(), reason=result['reason'])
                result.update(approved_by=current.display_name, approval_id='FA-' + uuid5(payload.request_id, 'direct-loss').hex[:20])
            else:
                require(not payload.approval_action, '原单已对清，直接结单即可')
        if own_transaction and kind == ACTION and payload.kind == 'VOID':
            target = entries.get(payload.target_id, {}).get('data', {})
            if target.get('kind') == 'CLOSE' and has_loss(target):
                current = approvals.current_actor(db, actor.id)
                require(current and approvals.can_approve(current), '无损耗结案冲销权限', 403)
        row = append_entry(db, actor, kind, result, day, now, revision + (2 if result.get('stock_id') else 1),
                           payload.request_id, signature)
        # wh.post already advanced the shared factory revision for this combined command.
        if not combined_receipt:
            state.revision += 1
        if direct_loss:
            from app.services.fabric_approvals import direct_audit
            db.flush()
            entries[row.id] = wh.entry_data(row)
            direct_audit(db, current, state, entries, payload.request_id, signature, direct_loss, result, [row.id],
                         identifier=result['approval_id'], closure_id=row.id)
        if own_transaction:
            db.commit()
        return result
    except Exception:
        if own_transaction:
            db.rollback()
        raise
