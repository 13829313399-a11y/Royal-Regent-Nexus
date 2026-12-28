"""Processor statements are immutable deltas against previously confirmed fees."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.fabric_settlements import Incident, Settlement
from app.services import fabric_subcontract as sub, warehouse_operations as wh
from app.services.fabric_subcontract import require

STATEMENT, INCIDENT, CANCEL = 'SUB_SETTLEMENT', 'SUB_DAMAGE', 'SUB_DAMAGE_VOID'
ZERO = Decimal(0)


def cases(entries):
    cancelled = {e['data']['incident_id'] for e in entries.values() if e['kind'] == CANCEL}
    return [e['data'] for e in entries.values() if e['kind'] == INCIDENT and e['data']['id'] not in cancelled]


def supplement_remaining(case, view, material, day):
    """Check all later day-end balances too, including partial returns and reversals."""
    key = sub.material_key(material)
    limit = next((Decimal(r['quantity']) for r in case['supplies'] if r['material_id'] == material['id']), ZERO)
    sends = {r['id']: r for r in view['events'] if r.get('remake_id') == case['id']
             and r['kind'] == 'SEND' and sub.material_key(r['batch']) == key}
    deltas = {key: -Decimal(row['quantity']) for key, row in sends.items()}
    for row in view['events']:
        if row['kind'] in sub.RAW_RETURNS and row['target_id'] in sends:
            deltas[row['id']] = Decimal(row['quantity'])
    changes = {}
    for row in view['events']:
        value = -deltas.get(row['target_id'], ZERO) if row['kind'] == 'VOID' else deltas.get(row['id'], ZERO)
        when = max(day, row['business_date'])
        changes[when] = changes.get(when, ZERO) + value
    minimum = limit
    for when in sorted(changes):
        limit += changes[when]
        minimum = min(minimum, limit)
    return minimum


def check_supplement(entries, view, payload, batch, q, facts):
    case = next((d for d in cases(entries) if d['id'] == payload.remake_id and d['order_id'] == view['id']), None)
    day = payload.business_date.isoformat()
    require(case and case['supplier'] == 'US' and day >= case['business_date'], '请核对本单有效的我方补料凭证和日期', 409)
    line = next((r for r in view['requirements'] if sub.material_key(r) == sub.material_key(batch)), None)
    require(line and q <= supplement_remaining(case, view, line, day), '该批次不属于补料范围或超过本次补料余量', 409)
    require(any(r['id'] == case['output_id'] and Decimal(r['undelivered']) > 0 for r in view['outputs']),
            '该重做产物已送齐，不能继续补料', 409)
    facts['remake_id'] = case['id']


def add_case(payload, entries, stock):
    order = sub.indexed(entries, sub.ORDER, 'id').get(payload.order_id)
    require(order and order.get('fee_version') == 1, '请从启用加工费的委外单办理', 409)
    view = sub.detail(order, entries, stock, set(), sub.group_order_records(entries, stock)[order['id']])
    line = next((o for o in view['outputs'] if o['id'] == payload.output_id), None)
    require(line, '找不到原委外产物', 404)
    day = payload.business_date.isoformat()
    require(order['business_date'] <= day, '处理日期不能早于原委外单')
    previous = [d for d in cases(entries) if d['order_id'] == order['id'] and d['output_id'] == line['id']]
    require(not any(d['voucher'].casefold() == payload.voucher.casefold() for d in previous),
            '该产物已登记同一协商凭证，请核对原记录', 409)
    if payload.handling != 'DEDUCTION':
        require(not view['closure'], '结单后仅可登记赔偿，办理重做或损坏请先核对结单', 409)
        events = [r for r in view['events'] if not r['voided'] and r['business_date'] <= day]
        require(any(r['kind'] == 'SEND' for r in events), '原料尚未实发，不能登记在厂损坏', 409)
        if payload.rework_id:
            repair = next((r for r in events if r['kind'] == 'REWORK' and r['id'] == payload.rework_id
                           and r['output_id'] == line['id']), None)
            require(repair, '已入库损坏请先按本单原批次退厂，核对退厂日期和单号', 409)
            limit = Decimal(repair['remaining'])
        else:
            # Untouched finished goods that never entered the warehouse. Exclude open returns.
            awaiting = sum((Decimal(r['remaining']) for r in view['events'] if r['kind'] == 'REWORK'
                          and not r['voided'] and r['output_id'] == line['id']), ZERO)
            limit = Decimal(line['undelivered']) - awaiting
        used = sum((Decimal(d['quantity']) for d in previous
                    if d['rework_id'] == payload.rework_id and d['quantity']), ZERO)
        require(Decimal(payload.quantity) + used <= limit, '超出待交或原退厂凭证未处理数量，请核对损坏记录', 409)
    else:
        require(not payload.rework_id or any(r['id'] == payload.rework_id and r['kind'] == 'REWORK'
                and not r['voided'] and r['output_id'] == line['id'] and r['business_date'] <= day for r in view['events']),
                '赔偿关联的退修凭证无效', 409)
    require(all(any(r['id'] == part.material_id for r in order['requirements']) for part in payload.supplies),
            '只能按原工程用料补发')
    return dict(**payload.model_dump(mode='json', exclude={'request_id', 'factory_id', 'expected_revision'}),
                id='DM-' + uuid4().hex[:18], processor_id=order['processor']['id'], item_code=line['item_code'],
                article_no=line.get('article_no', ''), unit=line['unit'],
                fkb_no=order.get('fkb_no', ''), source_no=order['source_no'])


def incident_fees(entries):
    for case in cases(entries):
        for kind, value in [('DEDUCTION', -Decimal(case['deduction'])), ('REMAKE', Decimal(case['extra']))]:
            if not value:
                continue
            yield {**{k: case[k] for k in ('processor_id', 'order_id', 'output_id', 'item_code', 'article_no',
                                            'voucher', 'business_date', 'reason')},
                   'fkb_no': case.get('fkb_no', ''), 'source_no': case.get('source_no', ''),
                   'id': case['id'] + ':' + kind, 'kind': kind, 'quantity': '1', 'unit': '笔',
                   'unit_price': wh.text(value), 'minimum': '0', 'amount': wh.text(value)}


def next_cutoff(day, cutoff):
    end = date(day.year, day.month, min(cutoff or 31, monthrange(day.year, day.month)[1]))
    if end >= day:
        return end
    return next_cutoff(date(day.year, day.month, monthrange(day.year, day.month)[1]) + timedelta(days=1), cutoff)


def reversal_dates(entries):
    """Map source keys to the correction day without changing confirmed documents."""
    dates = {}
    for entry in entries.values():
        event = entry['data']
        day = entry['business_date']
        if entry['kind'] == CANCEL:
            for kind in ('DEDUCTION', 'REMAKE'):
                dates[f"{event['incident_id']}:{kind}"] = day
        elif entry['kind'] == sub.ACTION and event['kind'] == 'VOID':
            key = event['target_id']
            original = entries[key]['data']
            if original['kind'] == 'RECEIVE':
                dates[key] = day
                if not original.get('rework_id'):
                    dates[(original['order_id'], original['output_id'])] = day
            elif original['kind'] == 'CLOSE':
                dates[(original['order_id'], None)] = day
    return dates


def differences(lines, confirmed, through, corrections):
    """Reverse a voided source in the next statement, even when it was fully settled."""
    prior = {}
    for statement in confirmed:
        for row in statement['lines']:
            key = row['id']
            balance = prior.get(key, (None, ZERO))[1] + Decimal(row['amount'])
            prior[key] = row, balance
    for source in lines:
        if source['business_date'] > through:
            continue
        old_row, settled = prior.pop(source['id'], (None, ZERO))
        if source['amount'] is None:
            yield source
            continue
        delta = Decimal(source['amount']) - settled
        if delta or (old_row is None):
            yield {**source, 'amount': wh.text(delta), 'adjustment': bool(settled)}
    for row, balance in prior.values():
        if balance:
            day = corrections.get(row['id'])
            if row['kind'] == 'MINIMUM':
                day = max(corrections.get((row['order_id'], row['output_id']), ''),
                          corrections.get((row['order_id'], None), ''))
            yield {**row, 'business_date': day or row['business_date'],
                   'amount': wh.text(-balance), 'adjustment': True, 'kind': 'REVERSAL'}


def statement(entries, processor_id, through=None):
    from app.services.fabric_fees import fee_lines
    processor = sub.indexed(entries, sub.PROCESSOR, 'id').get(processor_id)
    require(processor, '加工厂不存在', 404)
    history = [row['data'] for row in entries.values() if row['kind'] == STATEMENT
               and row['data']['processor_id'] == processor_id]
    def fee_sources(events):
        return [row for row in [*fee_lines(events), *incident_fees(events)] if row['processor_id'] == processor_id]

    today = business_now().date()
    # A later void must not move the first period past an explicitly requested cutoff.
    effective = entries if through is None else {
        key: row for key, row in entries.items() if row['business_date'] <= through.isoformat()}
    if history:
        start = date.fromisoformat(history[-1]['through']) + timedelta(days=1)
    else:
        first = date.fromisoformat(min((r['business_date'] for r in fee_sources(effective)),
                                       default=min(through or today, today).isoformat()))
        end = next_cutoff(first, processor.get('cutoff_day'))
        before = end.replace(day=1) - timedelta(days=1)
        start = next_cutoff(before.replace(day=1), processor.get('cutoff_day')) + timedelta(days=1)
    suggested = next_cutoff(start, processor.get('cutoff_day'))
    through = through or suggested
    require(through >= start, '截止日不能早于本期起始日，请核对上次实际截止日', 409)
    # Cut the journal before resolving reversals, prices, minimum charges and rounding.
    cutoff = through.isoformat()
    effective = {key: row for key, row in effective.items() if row['business_date'] <= cutoff}
    rows = list(differences(fee_sources(effective), history, cutoff, reversal_dates(effective)))
    for row in rows:
        row['carried'] = row['business_date'] < start.isoformat()
    pending = [r for r in rows if r['amount'] is None]
    payable = sum((Decimal(r['amount']) for r in rows if r['amount'] is not None), ZERO)
    data = dict(processor_id=processor_id, processor_name=processor['name'], start=start.isoformat(),
                through=through.isoformat(), lines=rows, payable=None if pending else format(payable, '.2f'))
    return dict(**data, preview_hash=wh.digest(data), suggested=suggested.isoformat(),
                revision=max((e['sequence'] for e in entries.values()), default=0), history=history,
                confirmable=bool(rows) and not pending and through <= today)


def write(db, actor, payload):
    wh.ensure_schema(db)
    try:
        state = wh.procurement.lock_factory(db)
        kind = STATEMENT if isinstance(payload, Settlement) else INCIDENT if isinstance(payload, Incident) else CANCEL
        signature = wh.digest([kind, actor.id, payload.model_dump(mode='json')])
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            require(old.kind == kind and old.request_hash == signature, '请求号已使用，请核对原记录', 409)
            data = wh.entry_data(old)['data']
            db.rollback()
            return data
        stock, entries = wh.projection(db, 'fabric')
        revision = max((e['sequence'] for e in entries.values()), default=0)
        require(revision == payload.expected_revision, '仓库记录已变化，请刷新后再核对', 409)
        now = business_now()
        day = getattr(payload, 'business_date', now.date())
        require(day <= now.date(), '实际业务日期不能晚于今天')
        if kind == STATEMENT:
            view = statement(entries, payload.processor_id, payload.through)
            require(view['confirmable'] and view['preview_hash'] == payload.preview_hash,
                    '请核对截止日、待核价或待确认的费用，重新生成对账单', 409)
            require(Decimal(payload.confirmed_amount) == Decimal(view['payable']), '双方金额不一致，请从原单核实', 409)
            data = {k: view[k] for k in ('processor_id', 'processor_name', 'start', 'through', 'lines', 'payable')}
            data.update(id='DZ-' + uuid4().hex[:18], evidence=payload.evidence, actor=actor.display_name,
                        confirmed_at=now.isoformat())
        elif kind == INCIDENT:
            data = add_case(payload, entries, stock)
        else:
            case = next((d for d in cases(entries) if d['id'] == payload.incident_id), None)
            require(case, '该处理单已更正或不存在', 409)
            voids = {r['data']['target_id'] for r in entries.values() if r['kind'] == sub.ACTION and r['data']['kind'] == 'VOID'}
            require(not any(r['kind'] == sub.ACTION and r['data'].get('remake_id') == case['id'] and r['id'] not in voids
                            for r in entries.values()), '请先更正关联的补料实发凭证', 409)
            data = dict(incident_id=case['id'], order_id=case['order_id'], reason=payload.reason)
        sub.append_entry(db, actor, kind, data, day, now, revision + 1, payload.request_id, signature)
        state.revision += 1
        db.commit()
        return data
    except Exception:
        db.rollback()
        raise

def check_supplement_return_void(entries, view, parent_send, day, amount):
    case = next((d for d in cases(entries) if d['id'] == parent_send['remake_id']), None)
    line = next((r for r in view['requirements'] if sub.material_key(r) == sub.material_key(parent_send['batch'])), None)
    require(case and line and amount <= supplement_remaining(case, view, line, day),
            '该退料额度已用于补发，请先更正后续补发', 409)
