"""Semi-finished fee evidence in the existing append-only warehouse event store.
No quantity movement, payment or implicit minimum/loss/approval policy is created.
"""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4, uuid5, NAMESPACE_URL
from fastapi import HTTPException
from sqlalchemy import select
from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh
from app.services.semi_inventory_ledger import locked_months, prevent_locked
from app.services import semi_repair_fees, semi_damage
from app.services.semi_master import catalog

KINDS = {
    'SEMI_FEE_QUOTE',
    'SEMI_FEE_VOID_QUOTE',
    'SEMI_FEE_DAMAGE_REPORT',
    'SEMI_FEE_DAMAGE_REVIEW',
    'SEMI_FEE_SNAPSHOT',
    'SEMI_FEE_PRICE',
    'SEMI_FEE_CONFIRM',
    'SEMI_FEE_UNCONFIRM',
    'SEMI_FEE_DEDUCTION',
    'SEMI_FEE_VOID_DEDUCTION',
    'SEMI_FEE_FREE_REWORK',
    'SEMI_FEE_CHECK',
    'SEMI_FEE_DISPUTE',
    'SEMI_FEE_RESOLVE_DISPUTE',
    'SEMI_FEE_REASSIGN_PRICE',
    'SEMI_FEE_STATEMENT_CHECK',
    'SEMI_FEE_STATEMENT_CONFIRM',
    'SEMI_FEE_STATEMENT_REVOKE',
}
FEE_ACTIONS = {
    'QUOTE',
    'VOID_QUOTE',
    'DAMAGE_REPORT',
    'DAMAGE_REVIEW',
    'PRICE',
    'CONFIRM',
    'UNCONFIRM',
    'DEDUCTION',
    'VOID_DEDUCTION',
    'FREE_REWORK',
    'CHECK',
    'DISPUTE',
    'RESOLVE_DISPUTE',
    'STATEMENT_CHECK',
    'STATEMENT_CONFIRM',
    'STATEMENT_REVOKE',
}
ZERO = Decimal('0')


def rounded_amount(quantity: Decimal, rate: str) -> Decimal:
    # Round the cumulative total of a single order line before allocating cents.
    return (quantity * Decimal(rate)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def cash(v, *, rate=False, free=False):
    try:
        d = Decimal(str(v))
        if (
            not d.is_finite()
            or d < 0
            or d > Decimal('1000000000')
            or d.as_tuple().exponent < (-6 if rate else -2)
            or (d == ZERO and not free)
            or (d != ZERO and free)
        ):
            raise ValueError
    except (ValueError, InvalidOperation):
        raise HTTPException(422, '请填写准确人民币金额或明确选择免费；空价与零价不同') from None
    return format(d, 'f')


def result(e):
    return e['data']['result']


def public_result(data):
    if data.get('supplier_import'):
        from app.services.semi_supplier_bill import public

        return {**data, 'supplier_import': public(data['supplier_import'])}
    return data


def public_fee_event(event):
    if result(event).get('supplier_import'):
        return {**event, 'data': {**event['data'], 'result': public_result(result(event))}}
    return event


def active_fee_rows(entries):
    return [row for row in entries.values() if row['kind'] in KINDS]


def key(data):
    return tuple(
        data.get(field, '') for field in ('processor_id', 'item_code', 'process_state', 'unit', 'purpose')
    )


def append(db, actor, kind, day, request_id, signature, data, *, identifier=None):
    now = business_now().isoformat()
    row = WarehouseOperation(
        id=identifier or 'SF-' + uuid4().hex[:20],
        factory_id=wh.FACTORY,
        warehouse='semi',
        sequence=wh.ledger_sequence(db, 'semi') + 1,
        request_id=str(request_id),
        request_hash=signature,
        kind=kind,
        business_date=day,
        payload_json=wh.dump({'result': data}),
        actor_id=actor.id,
        actor_name=actor.display_name,
        occurred_at=now,
    )
    db.add(row)
    db.flush()
    return wh.entry_data(row)


def quote_status(events, locks):
    referenced = {
        result(event).get('quote_id')
        for event in events
        if event['kind'] in ('SEMI_FEE_SNAPSHOT', 'SEMI_FEE_REASSIGN_PRICE')
    }
    cancelled = {
        result(event)['target_id']: event for event in events if event['kind'] == 'SEMI_FEE_VOID_QUOTE'
    }
    status = {}
    locked_through = max(locks, default='')
    for event in events:
        if event['kind'] != 'SEMI_FEE_QUOTE':
            continue
        quote_id = event['id']
        void = cancelled.get(quote_id)
        status[quote_id] = {
            'referenced': quote_id in referenced,
            'locked': event['business_date'][:7] <= locked_through,
            'voided': bool(void),
            'void_reason': result(void)['reason'] if void else '',
            'void_actor': void['actor_name'] if void else '',
            'void_day': void['business_date'] if void else '',
        }
    return status


def _applicable_quotes(db, day, evidence):
    """Resolve the latest effective quote per process for one exact draft combination."""
    quotes = [
        wh.entry_data(row)
        for row in db.scalars(
            select(WarehouseOperation)
            .where(
                WarehouseOperation.factory_id == wh.FACTORY,
                WarehouseOperation.warehouse == 'semi',
                WarehouseOperation.kind.in_(['SEMI_FEE_QUOTE', 'SEMI_FEE_VOID_QUOTE']),
            )
            .order_by(WarehouseOperation.business_date, WarehouseOperation.sequence)
        )
    ]
    # Check all voids, including a later correction of an unused quote. A
    # backdated new order may never revive a typo. Frozen orders stay intact.
    cancelled = {result(q)['target_id'] for q in quotes if q['kind'] == 'SEMI_FEE_VOID_QUOTE'}
    result_by_purpose = {}
    base = key(evidence)[:-1]
    for row in quotes:
        if row['kind'] != 'SEMI_FEE_QUOTE' or row['id'] in cancelled or row['business_date'] > day:
            continue
        quote = result(row)
        if key(quote)[:-1] == base:
            result_by_purpose[quote['purpose']] = row
    return result_by_purpose


def task_estimate(db, request):
    """The working quote and planned fee are advisory. A real order always resolves its own price."""
    from app.services.semi_inventory_ledger import read_locked_months

    if request.business_date > business_now().date():
        raise HTTPException(422, '请按实际开单日期核价')
    day = request.business_date.isoformat()
    prevent_locked(read_locked_months(db), day)
    if not any(
        p['id'] == request.processor_id
        and p['status'] == 'ACTIVE'
        and p.get('partner_type') == 'EXTERNAL_PROCESSOR'
        for p in catalog(db)
    ):
        raise HTTPException(422, '请选择已启用的外发加工方')
    q = wh.quantity(request.quantity, '计划产出数量') if request.quantity else None
    options = _applicable_quotes(db, day, request.model_dump())
    matched = options.get(request.purpose)
    data = result(matched) if matched else {}
    rate = data.get('amount')
    total = None
    if q is not None and rate is not None:
        amount = rounded_amount(q, rate)
        if amount > ZERO or data.get('free'):
            total = format(amount, 'f')
    return dict(purposes=sorted(options), rate=rate, free=bool(data.get('free')), total=total)


def freeze_task(db, actor, entry):
    """Called in the same transaction as a newly created external task."""
    data = entry['data']
    if entry['kind'] != 'TASK' or data.get('task_origin') != 'EXTERNAL':
        return
    evidence = {
        'processor_id': data['processor_snapshot']['id'],
        'item_code': data['item_code'],
        'process_state': data['process_state'],
        'unit': data['unit'],
        'purpose': data['purpose'],
    }
    quote = _applicable_quotes(db, entry['business_date'], evidence).get(evidence['purpose'])
    frozen = {
        **evidence,
        'fee_task_id': entry['id'],
        'quote_id': quote['id'] if quote else '',
        'pricing_basis': 'ACTUAL_POINT_RECEIPT',
        'rate': result(quote)['amount'] if quote else None,
        'free': result(quote)['free'] if quote else False,
        'reason': result(quote)['reason'] if quote else '开单时无适用报价：待核价',
    }
    append(
        db,
        actor,
        'SEMI_FEE_SNAPSHOT',
        entry['business_date'],
        uuid5(NAMESPACE_URL, 'semi-fee-snapshot:' + entry['id']),
        wh.digest(frozen),
        frozen,
    )


def _allocate_order_cents(entries, lines, confirmed):
    """Allocate differences of rounded cumulative totals in posting order.

    Only normal effective billable quantities enter the running base. A late
    receipt cannot change an earlier allocation. Preserve signed and confirmed
    amounts from before cumulative allocation was introduced.
    """
    indexed = {r['id']: r for r in lines}
    frozen = {}
    archives = {}
    for event in entries.values():
        if event['kind'] == 'PERIOD_LOCK':
            archives[result(event)['month']] = event['data'].get('archive', {})
        elif event['kind'] == 'PERIOD_UNLOCK':
            archives.pop(result(event)['month'], None)
    for archive in archives.values():
        for fixed in archive.get('semi_fees', {}).get('report', {}).get('rows', []):
            if fixed['kind'] == 'NORMAL':
                frozen[fixed['id']] = fixed['amount']
    for confirmation in {e['id']: e for e in confirmed.values()}.values():
        for original in result(confirmation).get('lines', []):
            if confirmed.get(original['id']) is confirmation:
                frozen[original['id']] = original['amount']
    running = {}
    for identifier in entries:
        row = indexed.get(identifier)
        if not row or row['kind'] not in ('NORMAL', 'REVERSAL') or row['rate'] is None:
            continue
        source = indexed.get(row.get('original_id')) if row['kind'] == 'REVERSAL' else row
        if not source or source['kind'] != 'NORMAL':
            continue
        key = row['task_id'], Decimal(row['rate'])
        before = running.get(key, ZERO)
        qty = Decimal(row['billable_quantity'])
        running[key] = before + qty
        if row['kind'] == 'REVERSAL':
            row['amount'] = (
                None
                if source['amount'] is None
                else format(-Decimal(source['amount']) or Decimal('0.00'), 'f')
            )
        elif identifier in frozen:
            row['amount'] = frozen[identifier]
        elif identifier in confirmed:
            # Legacy direct confirmations do not contain a line snapshot.
            continue
        else:
            amount = rounded_amount(before + qty, row['rate']) - rounded_amount(before, row['rate'])
            if qty > ZERO and key[1] > ZERO and not amount:
                row.update(amount=None, price_basis='正单价累计取分后本次不足一分，金额待核，非免费')
            else:
                if row['amount'] is None:
                    row['price_basis'] = '按原单单价累计计费数量取分'
                row['amount'] = format(amount, 'f')


def projected(entries):
    fee = active_fee_rows(entries)
    snaps = {result(e)['fee_task_id']: result(e) for e in fee if e['kind'] == 'SEMI_FEE_SNAPSHOT'}
    prices = {
        result(e)['target_id']: result(e)
        for e in fee
        if e['kind'] in ('SEMI_FEE_PRICE', 'SEMI_FEE_FREE_REWORK', 'SEMI_FEE_REASSIGN_PRICE')
    }
    order_prices = {
        result(e)['fee_task_id']: (result(e), i)
        for i, e in enumerate(entries.values())
        if e['kind'] == 'SEMI_FEE_PRICE' and result(e).get('pricing_scope') == 'ORDER_LINE'
    }
    confirmed = {}
    void = {}
    checks = {}
    disputes = {}
    for e in fee:
        if e['kind'] == 'SEMI_FEE_CONFIRM':
            confirmed[result(e)['target_id']] = e
        elif e['kind'] == 'SEMI_FEE_UNCONFIRM':
            confirmed.pop(result(e)['target_id'], None)
        elif e['kind'] == 'SEMI_FEE_STATEMENT_CONFIRM':
            for id in result(e)['target_ids']:
                confirmed[id] = e
        elif e['kind'] == 'SEMI_FEE_STATEMENT_REVOKE':
            for id in result(e)['target_ids']:
                confirmed.pop(id, None)
        elif e['kind'] == 'SEMI_FEE_STATEMENT_CHECK':
            for line in result(e)['lines']:
                checks[line['id']] = {
                    'amount': line['supplier_amount'],
                    'source_no': result(e)['source_no'],
                    'statement_id': e['id'],
                }
                if line['disputed']:
                    disputes[line['id']] = {
                        'reason': line['reason'],
                        **(
                            {k: line[k] for k in ('agreed_amount', 'held_excess')}
                            if line.get('held_excess')
                            else {}
                        ),
                    }
                else:
                    disputes.pop(line['id'], None)
        elif e['kind'] == 'SEMI_FEE_REASSIGN_PRICE':
            checks.pop(result(e)['target_id'], None)
            disputes.pop(result(e)['target_id'], None)
        elif e['kind'] == 'SEMI_FEE_VOID_DEDUCTION':
            void[result(e)['target_id']] = e
        elif e['kind'] == 'SEMI_FEE_CHECK':
            checks[result(e)['target_id']] = result(e)
        elif e['kind'] == 'SEMI_FEE_DISPUTE':
            disputes[result(e)['target_id']] = result(e)
        elif e['kind'] == 'SEMI_FEE_RESOLVE_DISPUTE':
            disputes.pop(result(e)['target_id'], None)
    corrections = {e['data'].get('original_id'): e for e in entries.values() if e['kind'] == 'CORRECTION'}
    lines = []
    for position, e in enumerate(entries.values()):
        d = e['data']
        if e['kind'] == 'F3_OPEN_FEE':
            if d['fee_status'] == 'SETTLED':
                continue
            task = entries.get(d['task_id'], {})
            t = task.get('data', {})
            amount = d['amount'] if d['fee_status'] == 'UNCONFIRMED' else None
            lines.append(
                dict(
                    id=e['id'],
                    task_id=task.get('id', ''),
                    task_no=t.get('source_no', ''),
                    processor_id=t.get('processor_snapshot', {}).get('id', ''),
                    processor=t.get('counterparty', ''),
                    source_no=d['source_no'],
                    source_line=d['source_line'],
                    item_code=t.get('item_code', ''),
                    item_name=t.get('item_name', ''),
                    unit=t.get('unit', ''),
                    quantity=d['quantity'],
                    billable_quantity=d['quantity'],
                    inventory_value=None,
                    business_date=e['business_date'],
                    kind='OPENING_FEE',
                    pricing_basis='期初未结原报总额（非本期点收）'
                    if amount is not None
                    else '财务状态待核，不可确认',
                    quality_status='',
                    rate=None,
                    amount=amount,
                    fee_total_basis=True,
                    free=amount == '0',
                    quote_id='',
                    price_basis=d['opening_evidence'],
                    price_date=e['business_date'],
                    confirmed=e['id'] in confirmed,
                    reversed=False,
                    financial_pending=d['fee_status'] == 'FINANCE_PENDING',
                )
            )
            continue
        original = entries.get(d.get('original_id'), {})
        dispatch = semi_repair_fees.repair_dispatch(e, entries)
        is_rework = dispatch is not None
        if is_rework:
            task = semi_repair_fees.anchor(dispatch, entries)
            if not task:
                continue
        elif e['kind'] == 'PROCESS_RETURN' and d.get('arrival_id'):
            task = entries.get(d.get('task_id') or original.get('data', {}).get('task_id'), {})
        else:
            continue
        if not is_rework and task.get('data', {}).get('task_origin') != 'EXTERNAL':
            continue
        t = task['data']
        snap = snaps.get(task['id'], {})
        price = prices.get(e['id'], {})
        if not is_rework and not price and task['id'] in order_prices:
            # Only the explicitly priced original detail, never a similarly
            # named task, a prior reversal, or a separately priced repair.
            order_price, applied_at = order_prices[task['id']]
            if position > applied_at or e['id'] in order_price['target_ids']:
                price = order_price
        rate = price.get('amount') if is_rework else price.get('amount', snap.get('rate'))
        q = Decimal(d['quantity'])
        billable = q if is_rework else Decimal(d.get('fee_billable_quantity', d['quantity']))
        amount = (
            None
            if rate is None
            else format(
                rounded_amount(Decimal(1) if is_rework and price.get('total_amount') else billable, rate), 'f'
            )
        )
        tiny_rounding = rate is not None and Decimal(rate) > 0 and billable > ZERO and amount == '0.00'
        if tiny_rounding:
            amount = None
        row = dict(
            id=e['id'],
            task_id=task['id'],
            task_no=t.get('source_no', ''),
            processor_id=t.get('processor_snapshot', {}).get('id', ''),
            processor=t.get('counterparty', ''),
            source_no=d.get('source_no', ''),
            source_line=d.get('source_line', ''),
            item_code=t.get('item_code', ''),
            item_name=t.get('item_name', ''),
            unit=t.get('unit', ''),
            quantity=format(q, 'f'),
            billable_quantity=format(billable, 'f'),
            inventory_value=None if rate is None or is_rework else format(rounded_amount(q, rate), 'f'),
            business_date=e['business_date'],
            kind='REWORK' if is_rework else 'NORMAL',
            pricing_basis='明示免费返修'
            if is_rework and price.get('free')
            else (
                '独立返修总额，不重复原加工费'
                if price.get('total_amount')
                else '历史返修计价，不重复原加工费'
                if price
                else '返修费用待核，不重复计原加工费'
            )
            if is_rework
            else ('实际点收；超计划不追加应付' if billable < q else '按实际点收（待检不等于合格）'),
            quality_status=d.get('quality_status', 'PENDING_INSPECTION'),
            rate=rate,
            fee_total_basis=bool(is_rework and price.get('total_amount')),
            amount=amount,
            free=price.get('free', False) if is_rework else price.get('free', snap.get('free', False)),
            quote_id='' if is_rework else price.get('quote_id', snap.get('quote_id', '')),
            price_basis=(
                '正单价计算低于一分，金额口径待核，非免费'
                if tiny_rounding
                else price.get(
                    'reason',
                    '返修费用待核，须明确免费依据' if is_rework else snap.get('reason', '历史原单无价格快照'),
                )
            ),
            price_date=price.get('business_date', e['business_date']),
            confirmed=e['id'] in confirmed,
            reversed=bool(e.get('reversed')),
        )
        if dispatch:
            row.update(rework_send_id=dispatch['id'], anchor_kind=task['kind'])
        lines.append(row)
        # Keep both original and explicit reverse row. No "net zero" disappearance.
        if e['id'] in corrections:
            rev = corrections[e['id']]
            lines.append(
                {
                    **row,
                    'id': rev['id'],
                    'kind': 'REVERSAL',
                    'business_date': rev['business_date'],
                    'source_no': rev['data'].get('source_no') or row['source_no'],
                    'quantity': format((-q) or ZERO, 'f'),
                    'billable_quantity': format((-billable) or ZERO, 'f'),
                    'inventory_value': None
                    if row['inventory_value'] is None
                    else format(-Decimal(row['inventory_value']), 'f'),
                    'amount': None if amount is None else format((-Decimal(amount)) or Decimal('0.00'), 'f'),
                    'confirmed': False,
                    'reversed': False,
                    'original_id': e['id'],
                }
            )
    for e in fee:
        if e['kind'] != 'SEMI_FEE_DEDUCTION':
            continue
        d = result(e)
        task = entries.get(d['fee_task_id'], {})
        t = task.get('data', {})
        lines.append(
            dict(
                id=e['id'],
                task_id=task.get('id', ''),
                task_no=t.get('source_no', ''),
                processor_id=t.get('processor_snapshot', {}).get('id', ''),
                processor=t.get('counterparty', ''),
                source_no=d['source_no'],
                source_line='',
                item_code=t.get('item_code', ''),
                item_name=t.get('item_name', ''),
                unit=t.get('unit', ''),
                quantity='0',
                business_date=e['business_date'],
                kind='DEDUCTION',
                pricing_basis='已约定抵扣且未收款'
                if d.get('deduction_disposition') == 'AGREED_UNCOLLECTED'
                else '历史独立赔偿凭证',
                deduction_disposition=d.get('deduction_disposition'),
                quality_status='',
                rate=None,
                amount=format(-Decimal(d['amount']), 'f'),
                free=False,
                quote_id='',
                price_basis=d['reason'],
                price_date=e['business_date'],
                confirmed=e['id'] in confirmed,
                reversed=e['id'] in void,
            )
        )
        if e['id'] in void:
            rev = void[e['id']]
            lines.append(
                {
                    **lines[-1],
                    'id': rev['id'],
                    'kind': 'DEDUCTION_REVERSAL',
                    'business_date': rev['business_date'],
                    'amount': d['amount'],
                    'price_basis': result(rev)['reason'],
                    'confirmed': False,
                    'reversed': False,
                    'original_id': e['id'],
                }
            )
    _allocate_order_cents(entries, lines, confirmed)
    for line in lines:
        if line['kind'] == 'DEDUCTION' and line.get('deduction_disposition') == 'AGREED_UNCOLLECTED':
            settled = confirmed.get(line['id'])
            if settled and settled['kind'] == 'SEMI_FEE_STATEMENT_CONFIRM':
                statement = result(settled)
                # The source voucher keeps its actual agreement date. Attribute
                # this deduction to one processor statement cutoff, not both months.
                line.update(applied_credit=True, application_date=statement['date_to'])
        check = checks.get(line['id'], {})
        reported = check.get('amount')
        dispute = disputes.get(line['id'], {})
        if dispute.get('held_excess'):
            line.update(held_excess=dispute['held_excess'], agreed_amount=dispute['agreed_amount'])
        line.update(
            statement_check_id=check.get('statement_id', ''),
            statement_confirm_id=confirmed[line['id']]['id']
            if line['id'] in confirmed and confirmed[line['id']]['kind'] == 'SEMI_FEE_STATEMENT_CONFIRM'
            else '',
            supplier_amount=reported,
            supplier_difference=None
            if reported is None or line['amount'] is None
            else format(Decimal(reported) - Decimal(line['amount']), 'f'),
            disputed=line['id'] in disputes,
            dispute_reason=disputes.get(line['id'], {}).get('reason', ''),
        )
    return lines


def guard_quantity_correction(entries, entry):
    if entry['kind'] != 'CORRECTION':
        return
    target = entry['data'].get('original_id')
    if not target:
        return
    # Posting after an unconfirmation must not backdate a quantity reversal before
    # any related price/confirm/unconfirm/void document. Keep prior business dates.
    if any(
        r['status'] != 'CANCELLED' and target in (r['task_id'], r.get('repair_id'))
        for r in semi_damage.incidents(entries)
    ):
        raise HTTPException(409, '原单已有关联损坏记录，请先核对赔偿凭证')
    rows = projected(entries)
    related = {target} | {r['id'] for r in rows if r['task_id'] == target}
    latest = max(
        (
            e['business_date']
            for e in active_fee_rows(entries)
            if result(e).get('target_id') in related
            or result(e).get('fee_task_id') == target
            or set(result(e).get('target_ids', [])) & related
            or any(r['id'] in related for r in result(e).get('lines', []))
        ),
        default='',
    )
    # A point received after a whole-order price was entered can inherit
    # that price even when absent from the original price event's target_ids.
    latest = max(latest, next((r.get('price_date') or '' for r in rows if r['id'] == target), ''))
    if latest and entry['business_date'] < latest:
        raise HTTPException(409, '数量冲销日期早于关联费用核价、确认、撤销或作废日期，请按实际顺序办理')
    for row in rows:
        if row['task_id'] == target and row['kind'] == 'DEDUCTION' and not row['reversed']:
            raise HTTPException(409, '委外原单存在未作废的赔偿费用，请先核对原费用凭证')
        if row['id'] == target and row['kind'] == 'NORMAL' and row['rate'] is not None:
            same_order = [
                r
                for r in rows
                if r['task_id'] == row['task_id']
                and r['kind'] == 'NORMAL'
                and not r['reversed']
                and r['rate'] is not None
                and Decimal(r['rate']) == Decimal(row['rate'])
            ]
            # Removing a receipt must preserve every subsequent allocation, not
            # merely the final order total. Otherwise a cent can silently move
            # between two months or survive a second, later reversal.
            running = ZERO
            removed = False
            for fixed in sorted(same_order, key=lambda r: entries[r['id']]['sequence']):
                if fixed['id'] == target:
                    removed = True
                    continue
                quantity = Decimal(fixed['billable_quantity'])
                if removed:
                    expected = rounded_amount(running + quantity, row['rate']) - rounded_amount(
                        running, row['rate']
                    )
                    if expected != Decimal(fixed['amount'] or 0):
                        raise HTTPException(
                            409, '后续点收已分摊同单尾差，请沿原单倒序核对冲销，避免改动其他笔金额'
                        )
                running += quantity
        if row['id'] == target and row['confirmed']:
            if row['kind'] == 'REWORK':
                label = '免费返修' if row.get('free') else '返修回仓'
                raise HTTPException(
                    409, f'该{label}已随对账单确认，请先核对原对账单。若需撤销，由有权人员办理。'
                )
            raise HTTPException(409, '该实际点收已确认加工应付，请先由有权人员撤销确认，再沿原单冲销')


def summarize(lines):
    pending = sum(
        1
        for r in lines
        if r['amount'] is None and not r['reversed'] and r['kind'] in ('NORMAL', 'REWORK', 'OPENING_FEE')
    )
    total = sum((Decimal(r['amount']) for r in lines if r['amount'] is not None), ZERO)
    payable = sum(
        (
            Decimal(r['amount'])
            for r in lines
            if r['amount'] is not None and r['confirmed'] and not r['reversed']
        ),
        ZERO,
    )
    processing = sum(
        (
            Decimal(r['amount'])
            for r in lines
            if r['amount'] is not None and r['kind'] not in ('DEDUCTION', 'DEDUCTION_REVERSAL')
        ),
        ZERO,
    )
    deductions = sum(
        (
            Decimal(r['amount'])
            for r in lines
            if r['amount'] is not None and r['kind'] in ('DEDUCTION', 'DEDUCTION_REVERSAL')
        ),
        ZERO,
    )
    disputed = sum(
        (
            Decimal(r['amount'])
            for r in lines
            if r.get('disputed')
            and not r.get('held_excess')
            and not r['reversed']
            and r['amount'] is not None
        ),
        ZERO,
    )
    remaining = sum(
        (
            Decimal(r['amount'])
            for r in lines
            if not r['confirmed']
            and not r['reversed']
            and r['kind'] not in ('REVERSAL', 'DEDUCTION_REVERSAL')
            and r['amount'] is not None
        ),
        ZERO,
    )
    # A supplier overclaim is visible in disputes but outside the order amount.
    # Never subtract it from the valid portion, or add it to the payable.
    excess = sum(
        (Decimal(r['held_excess']) for r in lines if r.get('held_excess') and not r['reversed']), ZERO
    )
    # Remaining excludes separately presented disputed amounts; legacy inclusive field is retained for old clients.
    undisputed = remaining - disputed
    return dict(
        undisputed_unconfirmed=format(undisputed, 'f'),
        disputed_amount=format(disputed + excess, 'f'),
        excess_disputed_amount=format(excess, 'f'),
        remaining_unconfirmed=format(remaining, 'f'),
        pending_count=pending,
        known_signed_amount=format(total, 'f'),
        confirmed_payable=format(payable, 'f'),
        processing_amount=format(processing, 'f'),
        deduction_amount=format(deductions, 'f'),
    )


def fee_reporting_date(row):
    return row.get('application_date') or row['business_date']


def select_rows(lines, processor_id='', date_from='', date_to='', task_id=''):
    try:
        if date_from:
            date.fromisoformat(date_from)
        if date_to:
            date.fromisoformat(date_to)
        if date_from and date_to and date_from > date_to:
            raise ValueError
    except ValueError:
        raise HTTPException(422, '请选择有效且顺序正确的费用日期范围') from None
    return [
        r
        for r in lines
        if (not task_id or r['task_id'] == task_id)
        and (not processor_id or r['processor_id'] == processor_id)
        and (not date_from or fee_reporting_date(r) >= date_from)
        and (not date_to or fee_reporting_date(r) <= date_to)
    ]


def status_label(line):
    if line['kind'] in ('REVERSAL', 'DEDUCTION_REVERSAL'):
        return (
            '已冲销反向（原未核价，不计费）'
            if line['amount'] is None
            else '已冲销反向'
            if line['kind'] == 'REVERSAL'
            else '已作废反向'
        )
    if line['reversed']:
        return '原单已冲销（不计待核）' if line['amount'] is None else '原单已冲销 / 作废'
    if line.get('held_excess'):
        return '原额已确认，多报差额暂挂' if line['confirmed'] else '原额待确认，多报差额暂挂'
    if line.get('disputed'):
        return '争议暂挂'
    if line['amount'] is None:
        return '待财务核实' if line['kind'] == 'OPENING_FEE' else '待核价'
    if line['confirmed']:
        return '已确认应付（非付款凭证）'
    return '待确认'


FEE_KIND_LABELS = {
    'OPENING_FEE': '期初未结原报',
    'NORMAL': '实际点收加工费',
    'REWORK': '返修费用',
    'REVERSAL': '原点收/返修冲销',
    'DEDUCTION': '赔偿扣款',
    'DEDUCTION_REVERSAL': '赔偿作废反向',
}


def pricing_type_label(line):
    # Display-only classification. No price, amount or confirmation calculation changes.
    kind = line['kind']
    if kind == 'OPENING_FEE':
        return '期初待财务核实' if line['amount'] is None else '期初原报总额'
    if kind == 'DEDUCTION':
        return '独立赔偿扣款'
    if kind == 'DEDUCTION_REVERSAL':
        return '赔偿作废反向'
    if kind == 'REVERSAL' and line.get('free'):
        return '原免费费用冲销反向'
    if kind == 'REVERSAL':
        return (
            '返修总额'
            if line.get('fee_total_basis')
            else '原未核价'
            if line['rate'] is None
            else '原单位计价'
        ) + '冲销反向'
    if kind == 'REWORK' and line.get('free'):
        return '明确免费返修'
    if kind == 'REWORK':
        return (
            '本次返修总额'
            if line.get('fee_total_basis')
            else '返修费用待核'
            if line['amount'] is None
            else '历史返修单价'
        )
    return '待核单价' if line['rate'] is None else '原单位计价'


def workbook(report):
    from io import BytesIO
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = '加工费用明细'
    ws.append(
        [
            '业务日',
            '委外单',
            '加工方',
            '原凭证',
            '行号',
            '费用项目',
            '产出编码',
            '原单位',
            '实际量',
            '人民币单价',
            '人民币金额',
            '状态',
            '价格依据',
            '核价日期',
            '计费依据',
            '点收时质检状态',
            '计费量',
            '原实收按委外单价折算（元）',
            '供应商报账',
            '供应商报账差',
            '争议依据',
            '计价类型',
            '整账单核对标识',
            '整账单确认标识',
            '历史抵扣对账截止日',
            '差额暂挂时双方认可（元）',
            '仅挂多报差额（元）',
        ]
    )
    for line in report['rows']:
        values = [
            line['business_date'],
            line['task_no'],
            line['processor'],
            line['source_no'],
            line['source_line'],
            (
                '历史赔偿已抵扣'
                if line.get('applied_credit')
                else '历史赔偿待抵扣'
                if line.get('carry_credit')
                else FEE_KIND_LABELS.get(line['kind'], line['kind'])
            ),
            line['item_code'],
            line['unit'],
            Decimal(line['quantity']),
            None if line['rate'] is None or line.get('fee_total_basis') else Decimal(line['rate']),
            None if line['amount'] is None else Decimal(line['amount']),
            status_label(line),
            line['price_basis'],
            line['price_date'],
            line.get('pricing_basis', '历史依据未记录'),
            {
                'PENDING_INSPECTION': '待检（非合格）',
                'QUALIFIED': '合格',
                'HOLD': '暂停',
                'REJECTED': '不合格',
            }.get(line.get('quality_status'), line.get('quality_status', '')),
        ]
        values += [
            Decimal(line['billable_quantity']) if line.get('billable_quantity') is not None else None,
            Decimal(line['inventory_value']) if line.get('inventory_value') is not None else None,
            Decimal(line['supplier_amount']) if line.get('supplier_amount') is not None else None,
            Decimal(line['supplier_difference']) if line.get('supplier_difference') is not None else None,
            line.get('dispute_reason', ''),
            pricing_type_label(line),
            line.get('statement_check_id', ''),
            line.get('statement_confirm_id', ''),
        ]
        values.extend(
            [
                line.get('application_date', ''),
                Decimal(line['agreed_amount']) if line.get('agreed_amount') else None,
                Decimal(line['held_excess']) if line.get('held_excess') else None,
            ]
        )
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    meta = wb.create_sheet('核对依据')
    meta.append(['版本', report.get('archive_version') or '实时核对'])
    meta.append(['月份', report.get('month') or '自选范围'])
    meta.append(['实际日期起止', report.get('date_from', ''), report.get('date_to', '')])
    meta.append(['加工方标识', report.get('processor_id', '')])
    meta.append(['已计价净额', Decimal(report['known_signed_amount'])])
    finance_pending = sum(
        1
        for line in report['rows']
        if line['kind'] == 'OPENING_FEE' and line['amount'] is None and not line['reversed']
    )
    meta.append(['待核价笔数', max(0, report['pending_count'] - finance_pending)])
    meta.append(['待财务核实笔数', finance_pending])
    meta.append(['已确认应付', Decimal(report['confirmed_payable'])])
    meta.append(['加工费净额', Decimal(report.get('processing_amount', '0'))])
    meta.append(['赔偿扣款净额', Decimal(report.get('deduction_amount', '0'))])
    meta.append(['争议暂挂金额', Decimal(report.get('disputed_amount', '0'))])
    meta.append(
        [
            '尚未确认金额（不含暂挂）',
            Decimal(report.get('undisputed_unconfirmed', report.get('remaining_unconfirmed', '0'))),
        ]
    )
    meta.append(['未确认合计（含暂挂）', Decimal(report.get('remaining_unconfirmed', '0'))])
    if Decimal(report.get('excess_disputed_amount', '0')):
        meta.append(
            ['争议中仅挂多报差额（不计入应付及未确认合计）', Decimal(report['excess_disputed_amount'])]
        )
    for statement in report.get('statements', []):
        meta.append(
            [
                '账单',
                statement.get('source_no', ''),
                statement.get('date_from', ''),
                statement.get('date_to', ''),
                statement.get('status', ''),
                statement.get('id', ''),
                statement.get('confirmed_amount', ''),
            ]
        )
    imports = [s for s in report.get('statements', []) if s.get('supplier_import')]
    if imports:
        original = wb.create_sheet('厂方原报依据')
        original.append(
            [
                '核对版本',
                '原账单号',
                '文件',
                'SHA256',
                '原工作表',
                '原表行',
                '厂区',
                '加工方编码',
                '委外单号',
                '原点收凭证',
                '原行',
                '业务日期',
                '厂方报账金额',
                '预览结果',
                '厂方总计',
                '核对系统行',
            ]
        )
        for st in imports:
            evidence = st['supplier_import']
            for r in evidence['rows']:
                original.append(
                    [
                        st['id'],
                        st['source_no'],
                        evidence['filename'],
                        evidence['sha256'],
                        evidence['sheet'],
                        r['row'],
                        *r['original'],
                        r['status'],
                        evidence['supplier_total'],
                        r.get('id', ''),
                    ]
                )
                for c in original[original.max_row]:
                    if isinstance(c.value, str):
                        c.data_type = 's'
        original.freeze_panes = 'A2'
        original.auto_filter.ref = original.dimensions
    meta.append(['说明', '金额独立于数量账，未核价不按零计，不是付款凭证'])
    for row in meta.rows:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    from app.services import semi_fee_statements

    semi_fee_statements.export_versions(wb, report)
    semi_damage.export_sheet(wb, report.get('incidents', []))
    f = BytesIO()
    wb.save(f)
    return f.getvalue()


def freeze_archive(entries, month, archive_id, revision):
    from base64 import b64encode

    lines = [r for r in projected(entries) if fee_reporting_date(r).startswith(month)]
    from app.services import semi_fee_statements

    report = {
        'revision': revision,
        'archive_version': archive_id,
        'month': month,
        'archive_status': 'ARCHIVED',
        'rows': lines,
        'statements': semi_fee_statements.list_statements(
            entries, start=month + '-01', end=month + '-31', scope_ids={r['id'] for r in lines}
        ),
        **summarize(lines),
    }
    report['incidents'] = semi_damage.visible(entries, start=month + '-01', end=month + '-31', signed=True)
    return {'report': report, 'xlsx': b64encode(workbook(report)).decode('ascii')}


def signed_view(db, month, archive_version=None, processor_id=''):
    from base64 import b64decode
    from app.services import semi_closing

    semi_closing.bounds(month)
    view = semi_closing.archive_snapshot(db)
    active = semi_closing.latest_lock(view, month)
    if archive_version:
        event = next(
            (
                e
                for e in view.entries.values()
                if e['kind'] == 'PERIOD_LOCK'
                and result(e).get('month') == month
                and (e['data'].get('archive') or {}).get('archive_version') == archive_version
            ),
            None,
        )
        if not event:
            raise HTTPException(404, '找不到指定月份的费用签版')
    else:
        event = active
    if not event:
        return None, None
    frozen = (event['data'].get('archive') or {}).get('semi_fees')
    if not frozen:
        return {
            'archive_status': 'LEGACY_NO_SNAPSHOT',
            'archive_version': archive_version or result(event).get('archive_version', ''),
            'month': month,
            'revision': event['sequence'],
            'rows': [],
            'quotes': [],
            'tasks': [],
            'events': [],
            **summarize([]),
        }, None
    report = {
        **frozen['report'],
        'archive_current': bool(active and active['id'] == event['id']),
        'quotes': [],
        'tasks': [],
        'events': [],
    }
    if processor_id:
        lines = select_rows(report['rows'], processor_id)
        statements = [s for s in report.get('statements', []) if s.get('processor_id') == processor_id]
        incidents = [r for r in report.get('incidents', []) if r['processor_id'] == processor_id]
        return {
            **report,
            'rows': lines,
            'statements': statements,
            'processor_id': processor_id,
            'incidents': incidents,
            **summarize(lines),
        }, None
    return report, b64decode(frozen['xlsx'])


def _require_processor(requested, actual):
    # Legacy single-entity commands name only an immutable source document.
    # Whenever a processor is supplied it is part of the write contract.
    if requested and requested != actual:
        raise HTTPException(422, '所选加工厂与原凭证不一致，请返回原单核对')


def _processor_events(events, processor_id, tasks, lines):
    task_ids = {task['id'] for task in tasks}
    line_ids = {line['id'] for line in lines if line['processor_id'] == processor_id}

    def belongs(event):
        evidence = result(event)
        if evidence.get('processor_id'):
            return evidence['processor_id'] == processor_id
        if evidence.get('fee_task_id'):
            return evidence['fee_task_id'] in task_ids
        if evidence.get('target_id'):
            return evidence['target_id'] in line_ids
        targets = set(evidence.get('target_ids', []))
        return bool(targets) and targets <= line_ids

    return [event for event in events if belongs(event)]


def quote_view(db, processor_id=''):
    # The price list is independent of invoice lines, payments and disputes.
    events = list(wh.operation_entries(db, 'semi', omit_release_import_meta=True))
    locks = locked_months(events)
    states = quote_status(events, locks)
    quotes = [
        {**result(e), **states[e['id']], 'id': e['id'], 'effective_date': e['business_date']}
        for e in reversed(events)
        if e['kind'] == 'SEMI_FEE_QUOTE' and (not processor_id or result(e)['processor_id'] == processor_id)
    ]
    return {
        'revision': wh.ledger_sequence(db, 'semi'),
        'quotes': quotes,
        'locked_through': max(locks, default=''),
    }


def view(db, *, processor_id='', date_from='', date_to='', task_id='', actor_id=''):
    _, entries = wh.projection(db, 'semi')
    all_lines = projected(entries)
    lines = select_rows(all_lines, processor_id, date_from, date_to, task_id)
    from app.services import semi_fee_statements

    groups = {}
    for r in all_lines:
        if r['kind'] == 'NORMAL' and not r['reversed'] and r['rate'] is None:
            groups.setdefault(r['task_id'], []).append(r)
    last_actions = {}
    for event in active_fee_rows(entries):
        evidence = result(event)
        ids = set(evidence.get('target_ids') or [])
        ids.update(row['id'] for row in evidence.get('lines') or [])
        if evidence.get('target_id'):
            ids.add(evidence['target_id'])
        for key in ids:
            last_actions[key] = max(event['business_date'], last_actions.get(key, ''))
    for r in all_lines:
        r['latest_fee_date'] = max(r['business_date'], r.get('price_date', ''), last_actions.get(r['id'], ''))
    for group in groups.values():
        scope = dict(
            count=len(group),
            first=min(r['business_date'] for r in group),
            latest=max(r['latest_fee_date'] for r in group),
        )
        for r in group:
            r['price_scope'] = scope
    events = active_fee_rows(entries)
    locks = locked_months(entries.values())
    quote_states = quote_status(events, locks)
    repair_anchors = {row['task_id'] for row in all_lines if row.get('anchor_kind') == 'REWORK_SEND'}
    tasks = [
        {
            'id': e['id'],
            'kind': e['kind'],
            'source_no': e['data'].get('source_no', ''),
            'source_line': e['data'].get('source_line', ''),
            'processor': e['data'].get('counterparty', ''),
            'processor_id': (e['data'].get('processor_snapshot') or {}).get('id', ''),
            'business_date': e['business_date'],
            'item_code': e['data'].get('item_code', ''),
            'unit': e['data'].get('unit', ''),
            'reversed': bool(e.get('reversed')),
        }
        for e in entries.values()
        if (
            e['kind'] == 'TASK'
            and e['data'].get('task_origin') == 'EXTERNAL'
            or e['kind'] == 'REWORK_SEND'
            and e['id'] in repair_anchors
        )
        and (not task_id or e['id'] == task_id)
    ]
    if task_id:
        if not tasks:
            raise HTTPException(404, '找不到该厂区的委外原单')
        _require_processor(processor_id, tasks[0]['processor_id'])
        scoped = [row for row in all_lines if row['task_id'] == task_id]
        owned_ids = {row['id'] for row in scoped}
        snapped_quotes = {
            result(e).get('quote_id')
            for e in events
            if e['kind'] == 'SEMI_FEE_SNAPSHOT' and result(e).get('fee_task_id') == task_id
        }
        # Fee actions use either the task ID directly (deductions) or a fee row ID.
        # The task snapshot can reference its original quote; no other quote is in scope.
        events = [
            e
            for e in events
            if (e['kind'] == 'SEMI_FEE_QUOTE' and e['id'] in snapped_quotes)
            or (
                e['kind'] != 'SEMI_FEE_QUOTE'
                and (
                    result(e).get('fee_task_id') == task_id
                    or result(e).get('target_id') in owned_ids
                    or set(result(e).get('target_ids', [])) & owned_ids
                )
            )
        ]
        scoped_events = []
        for e in events:
            if e['kind'].startswith('SEMI_FEE_STATEMENT_'):
                d = result(e)
                targets = [x for x in d.get('target_ids', []) if x in owned_ids]
                d = {
                    k: v
                    for k, v in d.items()
                    if k
                    not in (
                        'target_ids',
                        'lines',
                        'supplier_total',
                        'confirmed_amount',
                        'previous_confirmed_amount',
                        'supplier_import',
                    )
                }
                d.update(
                    target_ids=targets,
                    scope_partial=True,
                    lines=[r for r in result(e).get('lines', []) if r['id'] in owned_ids],
                )
                if len(targets) == 1:
                    d['target_id'] = targets[0]
                scoped_events.append({**e, 'data': {'result': d}})
            else:
                scoped_events.append(e)
        events = scoped_events
    if processor_id:
        tasks = [task for task in tasks if task['processor_id'] == processor_id]
        events = _processor_events(events, processor_id, tasks, all_lines)
    if processor_id and date_from and date_to and not task_id:
        # Only the selected processor can carry an open agreement onto a
        # subsequent bill. Confirmed credits already have one reporting date.
        lines.extend(
            {**row, 'carry_credit': True}
            for row in all_lines
            if row['kind'] == 'DEDUCTION'
            and row.get('deduction_disposition') == 'AGREED_UNCOLLECTED'
            and row['business_date'] < date_from
            and row['processor_id'] == processor_id
            and not row['confirmed']
            and not row['reversed']
        )
    statements = (
        semi_fee_statements.list_statements(
            entries, processor_id, date_from, date_to, scope_ids={r['id'] for r in lines}
        )
        if not task_id
        else []
    )
    incidents = semi_damage.visible(entries, processor_id, task_id, date_from, date_to)
    if actor_id and incidents:
        own = set(
            db.scalars(
                select(WarehouseOperation.id).where(
                    WarehouseOperation.factory_id == wh.FACTORY,
                    WarehouseOperation.warehouse == 'semi',
                    WarehouseOperation.kind == semi_damage.REPORT,
                    WarehouseOperation.actor_id == actor_id,
                )
            )
        )
        for incident in incidents:
            incident['own_report'] = incident['id'] in own
    return {
        'revision': wh.ledger_sequence(db, 'semi'),
        'rows': lines,
        'date_from': date_from,
        'date_to': date_to,
        'processor_id': processor_id,
        'statements': statements,
        **summarize(lines),
        'quotes': [
            {**result(e), **quote_states[e['id']], 'id': e['id'], 'effective_date': e['business_date']}
            for e in events
            if e['kind'] == 'SEMI_FEE_QUOTE'
        ],
        'tasks': tasks,
        'incidents': incidents,
        'locked_through': max(locks, default=''),
        'events': [
            {
                'kind': e['kind'],
                'id': e['id'],
                'business_date': e['business_date'],
                'actor_name': e['actor_name'],
                'occurred_at': e['occurred_at'],
                'evidence': public_result(result(e)),
            }
            for e in events
            if e['kind'] != 'SEMI_FEE_SNAPSHOT'
        ],
    }


def command(db, actor, p):
    kind = 'SEMI_FEE_' + p.action
    payload = p.model_dump(mode='json')
    for item in payload.get('statement_lines') or ():
        if item.get('agreed_amount') is None:
            item.pop('agreed_amount', None)  # preserve old request hashes
    sig = wh.digest([kind, actor.id, payload])
    try:
        wh.ensure_schema(db, 'semi')
        wh.lock_warehouse(db, 'semi')
        prior = db.scalar(
            select(WarehouseOperation).where(
                WarehouseOperation.factory_id == wh.FACTORY,
                WarehouseOperation.warehouse == 'semi',
                WarehouseOperation.request_id == str(p.request_id),
            )
        )
        if prior:
            if prior.kind != kind or prior.request_hash != sig:
                raise HTTPException(409, '原费用请求内容或操作者已变化')
            response = public_fee_event(wh.entry_data(prior))
            db.rollback()
            return response
        if p.expected_revision != wh.ledger_sequence(db, 'semi'):
            raise HTTPException(409, '费用核对版本已变化，请刷新')
        day = p.business_date.isoformat()
        if p.action != 'QUOTE' and p.business_date > business_now().date():
            raise HTTPException(422, '实际业务日期不能晚于今天')
        _, entries = wh.projection(db, 'semi')
        data = {'reason': p.reason, 'business_date': day}
        if p.damage_outcome and p.action != 'DAMAGE_REVIEW' or p.repair_id and p.action != 'DAMAGE_REPORT':
            raise HTTPException(422, '赔偿去向或关联返修与办理类型不符')
        if p.supplier_import and p.action != 'STATEMENT_CHECK':
            raise HTTPException(422, '厂方原表只能用于整张核对')
        if p.action.startswith('STATEMENT_'):
            from app.services import semi_fee_statements

            if p.task_id:
                raise HTTPException(422, '整张账单须按加工厂核对，不能限定单张委外单')
            if p.action in ('STATEMENT_CONFIRM', 'STATEMENT_REVOKE') and p.processor_id:
                original = entries.get(p.target_id)
                expected = (
                    'SEMI_FEE_STATEMENT_CHECK'
                    if p.action == 'STATEMENT_CONFIRM'
                    else 'SEMI_FEE_STATEMENT_CONFIRM'
                )
                if original and original['kind'] == expected:
                    _require_processor(p.processor_id, result(original).get('processor_id'))
            data = semi_fee_statements.prepare(entries, p, day)
            if p.supplier_import:
                from app.services import semi_supplier_bill

                data['supplier_import'] = semi_supplier_bill.verify(db, actor, entries, p)
            event = append(db, actor, kind, day, p.request_id, sig, data)
            db.commit()
            return public_fee_event(event)
        if p.action == 'VOID_QUOTE':
            original = entries.get(p.target_id)
            if not original or original['kind'] != 'SEMI_FEE_QUOTE' or not p.processor_id:
                raise HTTPException(422, '请从原报价选择正确的加工厂和报价')
            _require_processor(p.processor_id, result(original)['processor_id'])
            locks = locked_months(entries.values())
            prevent_locked(locks, day, original['business_date'])
            state = quote_status(active_fee_rows(entries), locks)[original['id']]
            if state['voided']:
                raise HTTPException(409, '原报价已作废，不可重复办理')
            if state['referenced']:
                raise HTTPException(409, '原报价已被委外原单引用，不能作废。请另登记新生效日报价')
            data.update(
                processor_id=p.processor_id,
                target_id=original['id'],
                source_date=original['business_date'],
                item_code=result(original)['item_code'],
            )
        elif p.action == 'QUOTE':
            if not p.item_code or not p.process_state or not p.unit or not p.purpose:
                raise HTTPException(422, '报价必须明确产品、状态、原单位及工序')
            party = next(
                (
                    r
                    for r in catalog(db)
                    if r['id'] == p.processor_id
                    and r['status'] == 'ACTIVE'
                    and r.get('partner_type') == 'EXTERNAL_PROCESSOR'
                ),
                None,
            )
            if not party:
                raise HTTPException(422, '请选择已启用的外发加工方')
            prevent_locked(locked_months(entries.values()), day)
            data.update(
                processor_id=party['id'],
                processor=party['name'],
                item_code=p.item_code,
                process_state=p.process_state,
                unit=p.unit,
                purpose=p.purpose,
                amount=cash(p.amount, rate=True, free=p.free),
                free=p.free,
                pricing_basis='ACTUAL_POINT_RECEIPT',
            )
            events = active_fee_rows(entries)
            cancelled = {result(e)['target_id'] for e in events if e['kind'] == 'SEMI_FEE_VOID_QUOTE'}
            if any(
                e['kind'] == 'SEMI_FEE_QUOTE'
                and e['id'] not in cancelled
                and e['business_date'] == day
                and key(result(e)) == key(data)
                for e in events
            ):
                raise HTTPException(409, '同加工方、产品工序、单位和生效日已有报价，请勿重复登记')
        else:
            locks = locked_months(entries.values())
            prevent_locked(locks, day)
            if p.action in ('DEDUCTION', 'DAMAGE_REPORT', 'DAMAGE_REVIEW'):
                data.update(semi_damage.prepare(db, actor, entries, p, day))
            else:
                from app.services import semi_fee_statements

                lines = projected(entries)
                line = next((r for r in lines if r['id'] == p.target_id), None)
                if not line or line['reversed'] or line['kind'] in ('REVERSAL', 'DEDUCTION_REVERSAL'):
                    raise HTTPException(422, '原费用行不存在或已失效')
                _require_processor(p.processor_id, line['processor_id'])
                if p.task_id and p.task_id != line['task_id']:
                    raise HTTPException(422, '费用行不属于所选委外原单，请返回原单核对')
                prevent_locked(locks, line['business_date'])
                if day < line['business_date']:
                    raise HTTPException(422, '费用业务日不能早于原凭证')
                latest = max(
                    line['business_date'],
                    line['price_date'],
                    semi_fee_statements.latest(entries, {p.target_id}),
                )
                if day < latest:
                    raise HTTPException(409, '费用更正日期早于原核价/确认/撤销凭证，请按实际顺序办理')
                data.update(target_id=p.target_id)
                if p.action == 'PRICE':
                    if (
                        line['kind'] not in ('NORMAL', 'REWORK')
                        or line['rate'] is not None
                        or line['confirmed']
                    ):
                        raise HTTPException(409, '只允许对未核价有效点收补价，已计价更正口径待确认')
                    # No cross-period reposting policy assumed: supplement is explicitly booked against original in an unlocked period.
                    data.update(
                        amount=cash(p.amount, rate=line['kind'] != 'REWORK', free=p.free),
                        free=p.free,
                        total_amount=line['kind'] == 'REWORK',
                    )
                    if line['kind'] == 'NORMAL':
                        group = [
                            r
                            for r in lines
                            if r['task_id'] == line['task_id'] and r['kind'] == 'NORMAL' and not r['reversed']
                        ]
                        if any(
                            Decimal(r['rate']) != Decimal(data['amount']) or bool(r['free']) != p.free
                            for r in group
                            if r['rate'] is not None
                        ):
                            raise HTTPException(409, '同一委外明细已有不同核价，请核对原单，不能逐次另定价')
                        pending = [r for r in group if r['rate'] is None]
                        ids = [r['id'] for r in pending]
                        prevent_locked(locks, *(r['business_date'] for r in pending))
                        if any(r['confirmed'] for r in pending) or day < max(
                            *(r['business_date'] for r in pending),
                            semi_fee_statements.latest(entries, set(ids)),
                        ):
                            raise HTTPException(409, '同一委外明细有后续点收或核对，请核实日期与原单')
                        data.update(pricing_scope='ORDER_LINE', fee_task_id=line['task_id'], target_ids=ids)
                elif p.action == 'FREE_REWORK':
                    if line['kind'] != 'REWORK' or line['rate'] is not None or not p.free or p.amount != '0':
                        raise HTTPException(422, '仅有效未核价返修回仓可凭依据明确免费，不能默认零价')
                    data.update(amount='0', free=True)
                elif p.action == 'CONFIRM':
                    raise HTTPException(409, '逐行确认已停用，请在16完整加工方账单核对后一次确认')
                elif p.action == 'CHECK':
                    if line.get('held_excess'):
                        raise HTTPException(409, '该行只暂挂多报差额，请先核实原争议，不能覆盖原始报数')
                    if line['confirmed']:
                        raise HTTPException(409, '原应付已确认，请先按权限撤销后再核对')
                    try:
                        amount = Decimal(p.amount)
                        if (
                            not amount.is_finite()
                            or abs(amount) > Decimal('1000000000')
                            or amount.as_tuple().exponent < -2
                        ):
                            raise ValueError
                    except (ValueError, InvalidOperation):
                        raise HTTPException(422, '供应商报账须填写有效金额（与免费不同）')
                    if amount < 0 and line['kind'] != 'DEDUCTION':
                        raise HTTPException(422, '加工费用报账不能为负数')
                    data.update(amount=format(amount.quantize(Decimal('.01')), 'f'), source_no=p.source_no)
                    if not p.source_no:
                        raise HTTPException(422, '请填供应商报账依据')
                elif p.action == 'DISPUTE':
                    if line['confirmed'] or line.get('disputed'):
                        raise HTTPException(409, '已确认或已暂挂，请核对原凭证')
                elif p.action == 'RESOLVE_DISPUTE':
                    if not line.get('disputed'):
                        raise HTTPException(409, '该行未暂挂')
                elif p.action == 'UNCONFIRM':
                    if not p.unsettled_unpaid:
                        raise HTTPException(422, '须核实未结、未付且无锁期；已结已付由财务办理')
                    data['unsettled_unpaid'] = True
                    if not line['confirmed']:
                        raise HTTPException(409, '该费用未确认')
                    raise HTTPException(
                        409, '禁止撤销单行应付；有完整未付未结原账单才可整体撤销，历史缺账单请财务核对'
                    )
                elif p.action == 'VOID_DEDUCTION':
                    if line['kind'] != 'DEDUCTION' or line['confirmed']:
                        raise HTTPException(409, '仅未确认赔偿凭证可作废')
        event = append(db, actor, kind, day, p.request_id, sig, data)
        db.commit()
        return event
    except Exception:
        db.rollback()
        raise


def inventory_value_report(db):
    stock, entries = wh.projection(db, 'semi')
    known = {r['id']: r for r in projected(entries) if r['kind'] == 'NORMAL' and not r['reversed']}
    rows = []

    def original_point(ids):
        visited = set()
        while ids:
            ref = ids.pop()
            if not ref or ref in visited:
                continue
            visited.add(ref)
            if ref in known:
                return known[ref]
            e = entries.get(ref, {})
            d = e.get('data', {})
            if e.get('kind') == 'RECEIPT' and d.get('receipt_class') == 'REWORK_LINKED':
                link = entries.get(d.get('rework_link_id'), {}).get('data', {})
                ids.append(link.get('send_id'))
            elif e.get('kind') in (
                'REWORK_RETURN',
                'REWORK_SEND',
                'DEFECT_RETURN',
                'PACK_SEND',
                'RETURN',
                'ISSUE',
                'TRANSFER',
                'DEFECT_TO_NORMAL',
            ):
                ids.extend(
                    [
                        d.get('rework_root_id'),
                        d.get('original_id'),
                        d.get('batch_id'),
                        e.get('batch_snapshot', {}).get('original_batch_id'),
                    ]
                )
        return None

    for b in stock.values():
        f = original_point([b['id'], b.get('original_batch_id'), b.get('source_document')])
        if not f or Decimal(b['quantity']) <= 0:
            continue
        value = None if f['rate'] is None else format(rounded_amount(Decimal(b['quantity']), f['rate']), 'f')
        rows.append(
            dict(
                batch_id=b['id'],
                original_id=f['id'],
                task_id=f['task_id'],
                task_no=f['task_no'],
                source_no=f['source_no'],
                source_line=f['source_line'],
                item_code=b['item_code'],
                item_name=b['item_name'],
                unit=b['unit'],
                location=b['location'],
                quantity=b['quantity'],
                rate=f['rate'],
                inventory_value=value,
                price_basis=f['price_basis'],
                quote_id=f['quote_id'],
            )
        )
    return {
        'revision': wh.ledger_sequence(db, 'semi'),
        'rows': rows,
        'known_value': format(
            sum((Decimal(r['inventory_value']) for r in rows if r['inventory_value'] is not None), ZERO), 'f'
        ),
        'unknown_count': sum(r['inventory_value'] is None for r in rows),
    }


def inventory_value_workbook(report):
    from io import BytesIO
    from openpyxl import Workbook

    w = Workbook()
    s = w.active
    s.title = '委外产物现存原价参考'
    s.append(
        [
            '原委外单',
            '原点收凭证',
            '原行',
            '批次',
            '产品',
            '原单位',
            '仓位',
            '现存数量',
            '原明细单价',
            '原价参考价值',
            '核价依据',
            '原点收标识',
        ]
    )
    for r in report['rows']:
        s.append(
            [
                r['task_no'],
                r['source_no'],
                r['source_line'],
                r['batch_id'],
                r['item_code'] + ' ' + r['item_name'],
                r['unit'],
                r['location'],
                Decimal(r['quantity']),
                None if r['rate'] is None else Decimal(r['rate']),
                None if r['inventory_value'] is None else Decimal(r['inventory_value']),
                r['price_basis'],
                r['original_id'],
            ]
        )
        for c in s[s.max_row]:
            if isinstance(c.value, str):
                c.data_type = 's'
    s.freeze_panes = 'A2'
    s.auto_filter.ref = s.dimensions
    m = w.create_sheet('口径')
    m.append(['已核价在库参考金额', Decimal(report['known_value'])])
    m.append(['待核价批数', report['unknown_count']])
    m.append(['说明', '仅已知委外产物来源的当前实物，非正式总账估值或应付；待核价不计零。'])
    f = BytesIO()
    w.save(f)
    return f.getvalue()
