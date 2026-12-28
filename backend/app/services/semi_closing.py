"""Huakang C quantity reconciliation and period evidence from one ledger snapshot."""

from collections import defaultdict
from base64 import b64encode, b64decode
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import re

from fastapi import HTTPException

from app.core.time import business_now
from app.services import (
    semi_handoffs,
    semi_inventory_ledger as ledger,
    warehouse_locations,
    warehouse_operations as ops,
)
from app.services.semi_inventory_setup import InventoryWriter, counts, idempotent


ZERO = Decimal(0)
DIMENSIONS = ('item_code', 'item_name', 'process_state', 'warehouse', 'unit', 'batch_bucket')
BUCKET_NAMES = {'NORMAL': '正常库存', 'DEFECT_PENDING': '待处理不良'}
MONTHLY_FIELDS = ('opening', 'opening_import', 'inbound', 'outbound', 'adjustment', 'closing')
IN_FIELDS = (
    'sent',
    'consumed',
    'returned',
    'pending',
    'settled_difference',
    'month_sent',
    'month_consumed',
    'month_returned',
)
RW_FIELDS = (
    'sent',
    'returned_normal',
    'returned_defect',
    'short',
    'pending',
    'month_sent',
    'month_returned_normal',
    'month_returned_defect',
    'month_short',
)
BASIS = '数量按原单位核对。加工费另在加工费用与应付核对中按实际点收处理，不混入数量账。'


def bounds(month):
    try:
        year, number = map(int, month.split('-'))
        first = date(year, number, 1)
        if first.strftime('%Y-%m') != month:
            raise ValueError
        end = date(year + (number == 12), number % 12 + 1, 1)
        return first.isoformat(), end.isoformat()
    except (ValueError, AttributeError):
        raise HTTPException(422, '请选择有效的核对月份') from None


def public(value):
    text = re.sub(
        r'\b(?:(?:SF|FB)-(?:[0-9a-f]{20}|[0-9a-f]{22})|(?:SM|SL|SI)-(?:[0-9a-f]{22}|[0-9a-f]{32}))\b',
        '',
        str(value or ''),
        flags=re.I,
    )
    text = re.sub(r'\b(?:NORMAL|DEFECT_PENDING|LOCKED|UNLOCKED|OPEN|CLOSED)\b', '', text)
    return text.replace('+08:00', '').strip()


def warehouse(batch, places):
    place = (batch.get('location_snapshot') or {}).get('warehouse') or places.get(batch.get('location_id'))
    return place or '仓位待核实'


def stock_key(batch, places):
    return (
        batch['item_code'],
        batch['item_name'],
        batch['process_state'],
        warehouse(batch, places),
        batch['unit'],
        semi_handoffs.bucket(batch),
    )


@dataclass(frozen=True)
class StockChange:
    identifier: str
    day: str
    kind: str
    key: tuple
    amount: Decimal
    event_id: str = ''
    accounting_period: str = ''


@dataclass
class Snapshot:
    stock: dict
    entries: dict
    changes: list
    places: dict


def stock_value(batch, places):
    return (stock_key(batch, places), ops.decimal(batch['quantity'])) if batch else (None, ZERO)


def snapshot(db, *, before=None):
    ops.ensure_schema(db, 'semi')
    catalog = warehouse_locations.catalog(db, 'semi')
    places = {record['id']: record['warehouse'] for record in catalog}
    stock, entries, changes = {}, ops.SemiProjectionEntries(), []
    entries.replaying = True
    for entry in ops.operation_entries(
        db,
        'semi',
        through=(date.fromisoformat(before) - timedelta(days=1)).isoformat() if before else None,
        omit_release_import_meta=bool(before),
    ):
        if before and entry['business_date'] >= before:
            continue
        if entry['kind'] in {
            'SEMI_RELEASE',
            'SEMI_RELEASE_CHANGE',
            'F2_PLAN_CHANGE',
            'F2_SPLIT',
            'F2_ATTRIBUTION',
            'F2_ATTRIBUTION_REQUEST',
            'F2_ATTRIBUTION_DECISION',
            'F2_DELIVERY',
            'F2_REWORK_LINK',
            'F2_OUTSIDE_ATTRIBUTION',
        }:
            ops.apply_entry(stock, entries, entry, 'semi')
            continue
        body = entry['data']
        target = entries.get(body.get('original_id')) if entry['kind'] == 'CORRECTION' else None
        source = target or entry
        touched = {source['id'], source['data'].get('batch_id')} - {None, ''}
        previous = {key: stock_value(stock.get(key), places) for key in touched}
        ops.apply_entry(stock, entries, entry, 'semi')
        reason = source['kind'] if source['kind'] == 'OPENING' else entry['kind']
        for identifier, (old_key, old_qty) in previous.items():
            new_key, new_qty = stock_value(stock.get(identifier), places)
            if old_key == new_key:
                shifts = [(new_key, new_qty - old_qty)]
            else:
                shifts = [(old_key, -old_qty), (new_key, new_qty)]
            changes.extend(
                StockChange(
                    identifier,
                    entry['business_date'],
                    reason,
                    key,
                    quantity,
                    entry['id'],
                    entry['data'].get('semi_accounting_period') or entry['business_date'][:7],
                )
                for key, quantity in shifts
                if key is not None and quantity
            )
    entries.replaying = False
    return Snapshot(stock, entries, changes, places)


def month_values(view, month):
    first, limit = bounds(month)
    rows = defaultdict(lambda: defaultdict(Decimal))
    closing = defaultdict(Decimal)
    for change in view.changes:
        accounting = change.accounting_period or change.day[:7]
        if change.day >= limit or accounting > month:
            continue
        amount, kind = change.amount, change.kind
        balance = rows[change.key]
        closing[change.key] += amount
        if accounting < month:
            balance['opening'] += amount
        elif kind == 'OPENING':
            balance['opening'] += amount
            balance['opening_import'] += amount
        elif kind == 'STOCKTAKE':
            balance['adjustment'] += amount
        else:
            balance['inbound' if amount > 0 else 'outbound'] += abs(amount)
    for key, balance in rows.items():
        balance['closing'] = closing[key]
    anomalies = {
        key
        for key, v in rows.items()
        if v['closing'] < 0 or v['opening'] + v['inbound'] - v['outbound'] + v['adjustment'] != v['closing']
    }
    if not any(change.day >= limit for change in view.changes):
        real = defaultdict(Decimal)
        for batch in view.stock.values():
            key, quantity = stock_value(batch, view.places)
            real[key] += quantity
        # Physical stock already includes late receipts/issues assigned to the
        # next accounting period. Remove that explicit bridge, not the real stock.
        bridge = defaultdict(Decimal)
        for change in view.changes:
            if (change.accounting_period or change.day[:7]) > month:
                bridge[change.key] += change.amount
        anomalies.update(
            key
            for key in real.keys() | closing.keys() | bridge.keys()
            if real[key] - bridge[key] != closing[key]
        )
    return rows, anomalies


def display_amounts(values, fields):
    return {field: ops.text((values.get(field, ZERO) or ZERO).normalize()) for field in fields}


def options(values):
    return sorted({public(value) for value in values if public(value)})


def report_version(view, report, *, sequence=None):
    if sequence is None:
        sequence = max((entry['sequence'] for entry in view.entries.values()), default=0)
    return ops.digest([sequence, report])


def unresolved_conflicts(view):
    # A reverted original is not an active duplicate. The underlying original
    # events and their correction remain visible in movement/log evidence.
    return [
        x
        for x in getattr(view.entries, 'source_conflicts', [])
        if not (
            view.entries.get(x.get('first_id'), {}).get('reversed')
            or view.entries.get(x.get('second_id'), {}).get('reversed')
        )
    ]


def monthly(view, month, *, warehouse='', process_state='', batch_bucket='', unit='', search=''):
    values, anomalies = month_values(view, month)
    candidates = [key for key, balances in values.items() if any(balances.values())]
    term = search.casefold().strip()
    rows = []
    totals = defaultdict(lambda: defaultdict(Decimal))
    first, limit = bounds(month)
    source_details = defaultdict(list)
    deferred_movements = []
    from app.services.semi_period_policy import rule_for

    active_rule = rule_for(view.entries, first)
    for change in view.changes:
        if change.day >= limit:
            continue
        event = view.entries.get(change.event_id, {})
        if not event:
            continue
        accounting = change.accounting_period or change.day[:7]
        detail = dict(
            day=change.day,
            period='本月发生'
            if accounting == month
            else '期初来源'
            if accounting < month
            else '已实物变动，归下期',
            kind=change.kind,
            record_kind=event['kind'],
            record_sequence=event['sequence'],
            voucher=public(voucher(event, '库存凭证')) or f'库存凭证-{change.day}-{event["sequence"]}',
            amount=ops.text(change.amount),
            unit=change.key[-2],
            calendar_month=change.day[:7],
            accounting_period=accounting,
            source_table_month=event['data'].get('semi_source_table_month', ''),
            recorded_at=public(event.get('occurred_at', '')),
            cutoff_day=event['data'].get('semi_cutoff_day', 0),
            direction=event['data'].get('semi_accounting_direction', 'NATURAL'),
        )
        # A handwritten request and the movement generated from it have different
        # identifiers. Keep both so the paper line is visible on new signed copies.
        parent = view.entries.get(event['data'].get('original_id'))
        if (
            parent
            and parent['data'].get('source_no')
            and parent['kind'] not in ops.INTERNAL_RECORDS | ledger.META
        ):
            paper = public(voucher(parent, '原凭证'))
            if paper and paper != detail['voucher']:
                detail['original_voucher'] = paper
        if accounting > month:
            deferred_movements.append({**detail, **dict(zip(DIMENSIONS, change.key))})
        else:
            source_details[change.key].append(detail)
    for key in sorted(candidates):
        identity = dict(zip(DIMENSIONS, key))
        bucket = identity['batch_bucket']
        labels = {
            field: (str(value).strip() if field == 'item_code' else public(value))
            for field, value in identity.items()
            if field != 'batch_bucket'
        }
        if (
            (warehouse and warehouse != labels['warehouse'])
            or (process_state and process_state != labels['process_state'])
            or (batch_bucket and bucket != batch_bucket)
            or (unit and unit != labels['unit'])
            or (term and term not in ' '.join(labels.values()).casefold())
        ):
            continue
        balances = values[key]
        rows.append(
            {
                **labels,
                'batch_bucket': bucket,
                'bucket_name': BUCKET_NAMES[bucket],
                **display_amounts(balances, MONTHLY_FIELDS),
                'balanced': key not in anomalies,
                'source_details': source_details[key],
            }
        )
        for field in MONTHLY_FIELDS:
            totals[(bucket, labels['unit'])][field] += balances[field]
    conflicts = unresolved_conflicts(view)
    report = dict(
        month=month,
        rows=rows,
        anomaly_count=len(anomalies) + len(conflicts),
        source_conflicts=conflicts,
        basis=BASIS + (' 本期存在历史重复来源，保留原始记录，须核对后方可锁账。' if conflicts else ''),
        accounting_basis={
            'receipt_day': active_rule['receipt_day'],
            'issue_day': active_rule['issue_day'],
            'effective_month': active_rule['effective_month'],
        },
        deferred_movements=[
            d
            for d in deferred_movements
            if (not warehouse or public(d['warehouse']) == warehouse)
            and (not process_state or public(d['process_state']) == process_state)
            and (not batch_bucket or d['batch_bucket'] == batch_bucket)
            and (not unit or public(d['unit']) == unit)
            and (not term or term in ' '.join(str(d[k]) for k in DIMENSIONS).casefold())
        ],
        options={
            'warehouses': options(k[3] for k in candidates),
            'process_states': options(k[2] for k in candidates),
            'units': options(k[4] for k in candidates),
        },
        totals=[
            dict(
                batch_bucket=bucket,
                bucket_name=BUCKET_NAMES[bucket],
                unit=unit,
                **display_amounts(amounts, MONTHLY_FIELDS),
            )
            for (bucket, unit), amounts in sorted(totals.items())
        ],
    )
    report['basis'] += ' 收发按各自生效截账规则归核算期，真实业务日期不变；内部转移成对、盘点按实际自然月。'
    return {**report, 'version': report_version(view, report)}


def event_view(view, month):
    first, limit = bounds(month)
    events = [
        row
        for row in view.entries.values()
        if row['business_date'] < limit and row['kind'] not in ops.INTERNAL_RECORDS | ledger.META
    ]
    reversed_ids = {row['data']['original_id'] for row in events if row['kind'] == 'CORRECTION'}
    for row in events:
        target = view.entries.get(row['data'].get('original_id')) if row['kind'] == 'CORRECTION' else None
        if target or row['kind'] != 'CORRECTION':
            yield (
                target or row,
                Decimal(-1 if target else 1),
                row['business_date'] >= first and not (target or row)['data'].get('opening_carry'),
                reversed_ids,
            )


def voucher(entry, prefix):
    source = str(entry['data'].get('source_no') or '').strip()
    line = str(entry['data'].get('source_line') or '').strip()
    return (
        ' / '.join(filter(None, (source, line)))
        if source
        else f'{prefix}-{entry["business_date"]}-{entry["sequence"]}'
    )


def party_item(entry):
    body = entry['data']
    return {
        key: (
            str(body.get(key) or '').strip()
            if key in {'production_no', 'item_code'}
            else public(body.get(key))
        )
        for key in (
            'counterparty',
            'production_no',
            'item_code',
            'item_name',
            'unit',
            'process_state',
            'purpose',
        )
    }


def amount(row, field='quantity'):
    return ops.decimal(row['data'].get(field) or '0')


def add(values, metric, value, in_month):
    values[metric] += value
    if in_month:
        values['month_' + metric] += value


def work_activity(view, month):
    tasks, rework, packs = {}, {}, {}
    input_amounts = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    produced = defaultdict(lambda: defaultdict(Decimal))
    repair_amounts = defaultdict(lambda: defaultdict(Decimal))
    arrival_amounts = defaultdict(Decimal)
    pack_amounts = defaultdict(Decimal)
    task_active, repair_active, task_closed, repair_closed, pack_closed = set(), set(), set(), set(), set()
    task_reversed, repair_reversed, input_active = set(), set(), set()
    task_closures = {}
    for source, sign, in_month, reversed_ids in event_view(view, month):
        kind, data, key = source['kind'], source['data'], source['id']
        value = sign * amount(source)
        original = view.entries.get(data.get('original_id'), {})
        if kind == 'TASK':
            tasks[key] = source
            if data.get('opening_carry'):
                add(produced[key], 'received', ops.decimal(data['opening_received']) * sign, False)
            if key in reversed_ids:
                task_reversed.add(key)
            if in_month:
                task_active.add(key)
        if kind == 'REWORK_SEND':
            rework[key] = source
            if key in reversed_ids:
                repair_reversed.add(key)
            add(repair_amounts[key], 'sent', value, in_month)
            if data.get('opening_carry'):
                add(repair_amounts[key], 'returned_normal', ops.decimal(data['opening_received']), False)
                add(repair_amounts[key], 'returned_defect', ops.decimal(data['opening_defective']), False)
            if in_month:
                repair_active.add(key)
        if kind == 'PACK_SEND' and sign > 0 and key not in reversed_ids:
            packs[key] = source
            if data.get('opening_carry'):
                pack_amounts[key] += ops.decimal(data['opening_received']) + ops.decimal(
                    data['opening_returned']
                )
        if kind == 'PROCESS_ARRIVAL':
            arrival_amounts[data['task_id']] += value
            if in_month:
                task_active.add(data['task_id'])
        if kind == 'PROCESS_LATE_RETURN':
            task = data['task_id']
            add(produced[task], 'received', value, in_month)
            if in_month:
                task_active.add(task)
        elif kind == 'PROCESS_RETURN' and data.get('arrival_id'):
            task = data['task_id']
            for line in data['processing_allocations']:
                send = view.entries[line['send_id']]
                snapshot = send.get('batch_snapshot') or send['data']
                group = (
                    snapshot.get('item_code', ''),
                    snapshot.get('item_name', ''),
                    snapshot.get('process_state', ''),
                    snapshot.get('unit', ''),
                )
                add(
                    input_amounts[task][group],
                    'consumed',
                    sign * ops.decimal(line['consumed_quantity']),
                    in_month,
                )
                if in_month:
                    input_active.add((task, group))
            add(produced[task], 'received', sign * amount(source), in_month)
            if in_month:
                task_active.add(task)
        elif kind in {'PROCESS_SEND', 'PROCESS_RETURN'} or (
            kind == 'RETURN' and original.get('kind') == 'PROCESS_SEND'
        ):
            send = source if kind == 'PROCESS_SEND' else original
            task = send['data']['task_id']
            snapshot = send.get('batch_snapshot') or send['data']
            group = (
                snapshot.get('item_code', ''),
                snapshot.get('item_name', ''),
                snapshot.get('process_state', ''),
                snapshot.get('unit', ''),
            )
            values = input_amounts[task][group]
            if kind == 'PROCESS_RETURN':
                value, metric = sign * amount(source, 'consumed_quantity'), 'consumed'
                add(produced[task], 'received', sign * amount(source), in_month)
            else:
                metric = 'sent' if kind == 'PROCESS_SEND' else 'returned'
            add(values, metric, value, in_month)
            if kind == 'PROCESS_SEND' and data.get('opening_carry'):
                add(values, 'consumed', ops.decimal(data['opening_consumed']), False)
                add(values, 'returned', ops.decimal(data['opening_returned']), False)
            if in_month:
                task_active.add(task)
                input_active.add((task, group))
        if kind == 'TASK_CLOSE':
            if sign > 0 and key not in reversed_ids:
                task_closed.add(original['id'])
                task_closures[original['id']] = data
            if in_month:
                task_active.add(original['id'])
        if kind == 'RECEIPT' and source.get('rework_send_id'):
            # One physical receipt, later matched. The link carries no new units.
            original = view.entries[source['rework_send_id']]
            kind = 'REWORK_RETURN'
        if kind in {'REWORK_RETURN', 'REWORK_CLOSE'}:
            metric = (
                'short'
                if kind == 'REWORK_CLOSE'
                else (
                    'returned_defect' if semi_handoffs.bucket(data) == 'DEFECT_PENDING' else 'returned_normal'
                )
            )
            add(repair_amounts[original['id']], metric, value, in_month)
            if in_month:
                repair_active.add(original['id'])
            if kind == 'REWORK_CLOSE' and sign > 0 and key not in reversed_ids:
                repair_closed.add(original['id'])
        if (kind == 'PACK_RECEIVE' or kind == 'RETURN') and original.get('kind') == 'PACK_SEND':
            pack_amounts[original['id']] += value
        if kind == 'PACK_CLOSE' and sign > 0 and key not in reversed_ids:
            pack_closed.add(original['id'])
    open_packs = sum(
        key not in pack_closed and amount(entry) > pack_amounts[key] for key, entry in packs.items()
    )

    from app.services.semi_period_policy import period as policy_period

    task_details, repair_details = defaultdict(list), defaultdict(list)
    first, limit = bounds(month)
    for event in view.entries.values():
        if event['business_date'] >= limit or event['kind'] in ops.INTERNAL_RECORDS | ledger.META:
            continue
        original = (
            view.entries.get(event['data'].get('original_id')) if event['kind'] == 'CORRECTION' else event
        )
        if not original:
            continue
        kind, body = original['kind'], original['data']
        parent = view.entries.get(body.get('original_id'), {})
        task_id = (
            original['id']
            if kind == 'TASK'
            else body.get('task_id')
            or (parent.get('id') if parent.get('kind') == 'TASK' else parent.get('data', {}).get('task_id'))
        )
        repair_id = (
            original['id']
            if kind == 'REWORK_SEND'
            else parent.get('id')
            if parent.get('kind') == 'REWORK_SEND'
            else None
        )
        detail = dict(
            day=event['business_date'],
            period='截止承接原单（非本期收发）'
            if body.get('opening_carry')
            else '本月发生'
            if event['business_date'] >= first
            else '前期来源',
            kind=event['kind'],
            record_kind=event['kind'],
            record_sequence=event['sequence'],
            voucher=public(voucher(event, '原凭证'))
            or f'原凭证-{event["business_date"]}-{event["sequence"]}',
            original_voucher=public(voucher(original, '原凭证')) if event is not original else '',
            recorded_at=public(event.get('occurred_at', '')),
            accounting_period=policy_period(event),
            source_table_month=event['data'].get('semi_source_table_month', ''),
            amount=ops.text(amount(original) * (-1 if event is not original else 1)),
            unit=public(body.get('unit')),
        )
        if kind == 'RECEIPT' and original.get('rework_send_id'):
            repair_id = original['rework_send_id']
            detail.update(
                kind='REWORK_RETURN', original_voucher=public(voucher(view.entries[repair_id], '送修'))
            )
        if task_id:
            task_details[task_id].append(detail)
        if repair_id:
            repair_details[repair_id].append(detail)
    task_rows = []
    open_tasks = 0
    for key, entry in tasks.items():
        target = produced[key]
        planned = ZERO if key in task_reversed else amount(entry)
        target['planned'] = planned
        target['extra'] = max(ZERO, target['received'] - planned)
        inputs = []
        closed = key in task_closed
        output_only = closed and task_closures[key].get('processing_close_scope') == 'OUTPUT_ONLY'
        input_closed = closed and not output_only
        for (item_code, item_name, state, unit), values in sorted(input_amounts[key].items()):
            gap = max(ZERO, values['sent'] - values['consumed'] - values['returned'])
            values['pending'] = ZERO if input_closed else gap
            values['settled_difference'] = gap if input_closed else ZERO
            if any(values.values()) or (key, (item_code, item_name, state, unit)) in input_active:
                inputs.append(
                    dict(
                        item_code=item_code,
                        item_name=public(item_name),
                        process_state=public(state),
                        unit=public(unit),
                        **display_amounts(values, IN_FIELDS),
                    )
                )
        pending_inputs = any(ops.decimal(row['pending']) > 0 for row in inputs)
        output_gap = max(ZERO, planned - target['received'])
        target['pending_output'] = ZERO if closed else output_gap
        target['arrived_pending'] = max(
            ZERO,
            arrival_amounts[key]
            - target['received']
            + ops.decimal(entry['data'].get('opening_received', '0')),
        )
        target['settled_output_difference'] = output_gap if closed else ZERO
        pending_output = output_gap > 0
        if pending_inputs or (
            not closed and pending_output and any(ops.decimal(row['sent']) > 0 for row in inputs)
        ):
            open_tasks += 1
        if key in task_active or pending_inputs or (not closed and pending_output):
            task_rows.append(
                {
                    **party_item(entry),
                    'voucher': voucher(entry, '加工任务'),
                    'inputs': inputs,
                    'source_details': task_details[key],
                    'task_origin': entry['data'].get('task_origin'),
                    'processor_code': (entry['data'].get('processor_snapshot') or {}).get('code', ''),
                    **display_amounts(
                        target,
                        (
                            'planned',
                            'received',
                            'month_received',
                            'extra',
                            'pending_output',
                            'settled_output_difference',
                            'arrived_pending',
                        ),
                    ),
                    'closure_basis': (
                        '当时仅结产出差；当前投入仍待核'
                        if pending_inputs
                        else '当时仅结产出差；当前投入已核清'
                    )
                    if output_only
                    else (
                        '明确整单确认'
                        if task_closures.get(key, {}).get('confirmed') is True
                        and 'settled_input_differences' in task_closures.get(key, {})
                        else '历史结案未留明确确认，数量为账面重算'
                    )
                    if closed
                    else '',
                    'status': 'CLOSED'
                    if key in task_reversed or (closed and not (output_only and pending_inputs))
                    else 'OPEN',
                    'status_name': '已冲销'
                    if key in task_reversed
                    else '产出已结差 · 投入仍待核'
                    if output_only and pending_inputs
                    else '已结案'
                    if closed
                    else '到厂待点'
                    if not pending_output and target['arrived_pending'] > ZERO
                    else ('产出已收齐 · 投入待核' if pending_inputs else '产出已收齐')
                    if planned > ZERO and target['received'] == planned
                    else '进行中',
                }
            )

    repair_rows = []
    for key, entry in rework.items():
        totals = repair_amounts[key]
        totals['pending'] = (
            totals['sent'] - totals['returned_normal'] - totals['returned_defect'] - totals['short']
        )
        closed = key in repair_closed
        if key in repair_active or totals['pending'] > 0:
            repair_rows.append(
                {
                    **party_item(entry),
                    'voucher': voucher(entry, '送修'),
                    'source_details': repair_details[key],
                    **display_amounts(totals, RW_FIELDS),
                    'status': 'CLOSED' if closed or not totals['pending'] else 'OPEN',
                    'status_name': '已冲销'
                    if key in repair_reversed
                    else '已结案'
                    if closed
                    else '在修'
                    if totals['pending']
                    else '已回齐',
                }
            )
    return task_rows, repair_rows, open_tasks, open_packs


def reconciliation(view, month, *, counterparty='', status='', search=''):
    tasks, repairs, _, _ = work_activity(view, month)
    parties = options(row['counterparty'] for row in tasks + repairs)
    term = search.casefold().strip()

    def keep(row):
        return (
            (not counterparty or row['counterparty'] == counterparty)
            and (not status or row['status'] == status)
            and (
                not term
                or term
                in ' '.join(
                    [
                        *(
                            row[k]
                            for k in (
                                'voucher',
                                'production_no',
                                'item_name',
                                'item_code',
                                'counterparty',
                                'purpose',
                            )
                        ),
                        *(
                            str(line.get(k, ''))
                            for line in row.get('inputs', [])
                            for k in ('item_code', 'item_name', 'process_state', 'unit')
                        ),
                    ]
                ).casefold()
            )
        )

    report = dict(
        month=month,
        tasks=sorted(filter(keep, tasks), key=lambda row: (row['counterparty'], row['voucher'])),
        reworks=sorted(filter(keep, repairs), key=lambda row: (row['counterparty'], row['voucher'])),
        counterparties=parties,
        source_conflicts=unresolved_conflicts(view),
        basis=BASIS + (' 本期存在历史重复来源，按原账保留，须核对。' if unresolved_conflicts(view) else ''),
    )
    return {**report, 'version': report_version(view, report)}


def blocks_lock(document, month):
    # Locking a later month also freezes preceding stock. An explicit deferral
    # changes the effective date of the original draft, so its old period clears.
    return document['status'] in {'DRAFT', 'PENDING'} and document['business_date'][:7] <= month


def indicators(view, month):
    _, limit = bounds(month)
    _, _, tasks, packs = work_activity(view, month)
    open_counts = [d for d in counts(view.entries).values() if blocks_lock(d, month)]
    balances = defaultdict(Decimal)
    for change in view.changes:
        if change.day < limit and change.key[-1] == 'DEFECT_PENDING':
            balances[change.identifier] += change.amount
    return dict(
        open_tasks=tasks,
        pending_pack=packs,
        defect_batches=sum(amount > 0 for amount in balances.values()),
        documents=sum(
            (row['data'].get('semi_accounting_period') or row['business_date'][:7]) == month
            and row['kind'] not in ops.INTERNAL_RECORDS | ledger.META
            for row in view.entries.values()
        ),
        drafts=sum(row['business_date'].startswith(month) for row in open_counts),
        prior_drafts=sum(row['business_date'][:7] < month for row in open_counts),
        anomalies=len(month_values(view, month)[1]) + len(unresolved_conflicts(view)),
    )


LEGACY_BASIS = BASIS + ' 历史锁账无签时快照，以下为当前可核对的重算结果，不是历史原件。'


def latest_lock(view, month):
    latest = None
    for row in view.entries.values():
        if row['kind'] in ledger.PERIOD_META and row['data']['result']['month'] == month:
            latest = row if row['kind'] == 'PERIOD_LOCK' else None
    return latest


def verification_version(view, month):
    # Any posting between review and lock requires a fresh review. Acquire the
    # warehouse transaction lock before comparing this token on save.
    return report_version(view, {'month': month, 'metrics': indicators(view, month)})


def freeze_archive(view, month, metrics, archive_id):
    from app.services import semi_closing_export as exports

    result = {'archive_version': archive_id, 'metrics': deepcopy(metrics)}
    for name, builder in [('monthly', monthly), ('reconciliation', reconciliation)]:
        report = builder(view, month)
        report.update(
            archive_status='ARCHIVED', archive_version=archive_id, basis=report['basis'] + ' 锁账签时原件。'
        )
        report.pop('version')
        report['version'] = ops.digest([archive_id, name, report])
        result[name] = report
        # Store actual emitted workbook bytes; a later read is not recompilation.
        result[name + '_xlsx'] = b64encode(getattr(exports, name)(report)).decode('ascii')
    return result


def filter_archive(report, name, filters):
    result = deepcopy(report)
    term = filters.get('search', '').casefold().strip()
    if name == 'monthly':

        def keep(row):
            return all(
                not filters.get(k) or row[k] == filters[k]
                for k in ('warehouse', 'process_state', 'batch_bucket', 'unit')
            ) and (not term or term in ' '.join(row[k] for k in DIMENSIONS if k != 'batch_bucket').casefold())

        result['rows'] = list(filter(keep, result['rows']))
        if 'deferred_movements' in result:
            result['deferred_movements'] = [d for d in result['deferred_movements'] if keep(d)]
        totals = defaultdict(lambda: defaultdict(Decimal))
        for row in result['rows']:
            for field in MONTHLY_FIELDS:
                totals[row['batch_bucket'], row['unit']][field] += ops.decimal(row[field])
        result['totals'] = [
            dict(
                batch_bucket=bucket,
                bucket_name=BUCKET_NAMES[bucket],
                unit=unit,
                **display_amounts(values, MONTHLY_FIELDS),
            )
            for (bucket, unit), values in sorted(totals.items())
        ]
    else:

        def keep(row):
            return (
                (not filters.get('counterparty') or row['counterparty'] == filters['counterparty'])
                and (not filters.get('status') or row['status'] == filters['status'])
                and (
                    not term
                    or term
                    in ' '.join(
                        [
                            *(
                                row[k]
                                for k in (
                                    'voucher',
                                    'production_no',
                                    'item_name',
                                    'item_code',
                                    'counterparty',
                                    'purpose',
                                )
                            ),
                            *(
                                str(line.get(k, ''))
                                for line in row.get('inputs', [])
                                for k in ('item_code', 'item_name', 'process_state', 'unit')
                            ),
                        ]
                    ).casefold()
                )
            )

        result['tasks'] = list(filter(keep, result['tasks']))
        result['reworks'] = list(filter(keep, result['reworks']))
    result.pop('version')
    result['version'] = ops.digest([result['archive_version'], name, result])
    return result


def archive_snapshot(db):
    from sqlalchemy import select
    from app.models.warehouse_operations import WarehouseOperation

    stmt = (
        select(WarehouseOperation)
        .where(
            WarehouseOperation.factory_id == ops.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.kind.in_(ledger.PERIOD_META),
        )
        .order_by(WarehouseOperation.sequence)
    )
    entries = {}
    for row in db.scalars(stmt):
        event = ops.entry_data(row)
        entries[event['id']] = event
    return Snapshot({}, entries, [], {})


def report_for(
    view,
    month,
    builder,
    *,
    archive_version=None,
    historical_view=None,
    archive_view=None,
    version_sequence=None,
    **filters,
):
    """Return data and optional original bytes from the same read snapshot."""
    archives = archive_view or view
    if archive_version:
        record = next(
            (
                row
                for row in archives.entries.values()
                if row['kind'] == 'PERIOD_LOCK'
                and row['data']['result']['month'] == month
                and (row['data'].get('archive') or {}).get('archive_version') == archive_version
            ),
            None,
        )
        if not record:
            raise HTTPException(404, '该月份不存在所选签认原件，不能以重算结果代替')
    else:
        record = latest_lock(archives, month)
    archive = record['data'].get('archive') if record else None
    name = builder.__name__
    if archive and name in archive:
        frozen = archive[name]
        active = latest_lock(archives, month)
        is_current = bool(
            active
            and (active['data'].get('archive') or {}).get('archive_version') == archive['archive_version']
        )
        if not any(str(value or '').strip() for value in filters.values()):
            return {**deepcopy(frozen), 'archive_current': is_current}, b64decode(archive[name + '_xlsx'])
        return {**filter_archive(frozen, name, filters), 'archive_current': is_current}, None
    effective = historical_view or view
    live = builder(effective, month, **filters)
    if historical_view is not None:
        live['basis'] += ' 按本期业务日还原；以后期间补挂的生产归属不改写本期身份，请到原业务查看后补关联。'
        live['version'] = report_version(
            view, {k: v for k, v in live.items() if k != 'version'}, sequence=version_sequence
        )

    live['archive_status'] = 'LEGACY_NO_SNAPSHOT' if record else 'LIVE'
    if record:
        live['basis'] = LEGACY_BASIS
        live.pop('version')
        live['version'] = report_version(view, live, sequence=version_sequence)
    return live, None


def period_history(view):
    return [
        {
            **row['data']['result'],
            **(
                {'lock_version': row['data']['result'].get('archive_version') or row['id']}
                if row['kind'] == 'PERIOD_LOCK'
                else {}
            ),
        }
        for row in view.entries.values()
        if row['kind'] in ledger.PERIOD_META
    ]


def records(view, month, historical_view=None):
    bounds(month)
    current = business_now().date().isoformat()[:7]
    history = period_history(view)
    months = {
        month,
        current,
        *(
            row['business_date'][:7]
            for row in view.entries.values()
            if row['kind'] not in ops.INTERNAL_RECORDS | ledger.META or row['kind'] in ledger.COUNT_META
        ),
    }
    latest = {entry['month']: entry for entry in history}
    months.update(latest)
    selected_lock = latest_lock(view, month)
    signed = selected_lock['data'].get('archive') if selected_lock else None
    current_counts = counts(view.entries)

    def unresolved(d):
        latest = current_counts.get(d['count_no'], d)
        return dict(
            count_no=d['count_no'],
            status=d['status'],
            blocking_month=d['business_date'][:7],
            latest_date=latest['business_date'],
            latest_status=latest['status'],
            historical_mismatch=(
                latest['business_date'][:7] != d['business_date'][:7] or latest['status'] != d['status']
            ),
        )

    return dict(
        month=month,
        current_month=current,
        unfinished_counts=[
            unresolved(d) for d in counts((historical_view or view).entries).values() if blocks_lock(d, month)
        ]
        if not selected_lock
        else [],
        pending_reviews=[
            dict(count_no=d['count_no'], status=d['status'])
            for d in current_counts.values()
            if d['status'] == 'POSTED' and d.get('review_pending') and d['business_date'].startswith(month)
        ],
        metrics=deepcopy(signed['metrics'])
        if signed
        else (
            deepcopy(selected_lock['data']['result'].get('metrics'))
            if selected_lock and selected_lock['data']['result'].get('metrics') is not None
            else indicators(historical_view or view, month)
        ),
        basis=BASIS if not selected_lock or signed else LEGACY_BASIS,
        verification_version=verification_version(view, month),
        archive_status='ARCHIVED' if signed else 'LEGACY_NO_SNAPSHOT' if selected_lock else 'LIVE',
        periods=[
            dict(month=key, locked=latest.get(key, {}).get('locked', False), last_event=latest.get(key))
            for key in sorted(months, reverse=True)
        ],
        history=list(reversed(history)),
    )


def perform_period(db, actor, payload, *, lock):
    month = payload.month
    bounds(month)
    kind = 'PERIOD_LOCK' if lock else 'PERIOD_UNLOCK'
    signature = ops.digest([kind, actor.id, payload.model_dump(mode='json')])
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, payload.request_id, signature, kind)
        if prior is not None:
            return prior
        today = writer.now.date().isoformat()
        if lock and month > today[:7]:
            raise HTTPException(422, '不能锁定未来月份')
        view = snapshot(db)
        existing = month in ledger.locked_months(view.entries.values())
        if existing == lock:
            raise HTTPException(409, '该月份已锁账' if lock else '该月份当前未锁账')
        historical = snapshot(db, before=bounds(month)[1]) if lock else None
        metrics = indicators(historical, month) if lock else None
        if lock and unresolved_conflicts(historical):
            raise HTTPException(409, '本期存在历史重复来源，请先核对两张原凭证，不允许锁账')
        if not lock:
            if (
                payload.financial_status != 'UNSETTLED'
                or not payload.confirmed_unsettled
                or not public(payload.reason)
                or payload.disposition != 'REOPEN'
            ):
                raise HTTPException(
                    409, '请核实原期未结、未付并写明核对依据与原因。未知、已结或已付不得由仓库重开。'
                )
            if any(m > month for m in ledger.locked_months(view.entries.values())):
                raise HTTPException(409, '后续期初已有锁定保护，不能只重开原月；请财务核对后续签版')
            selected = latest_lock(view, month)
            active_version = selected['data']['result'].get('archive_version') or selected['id']
            if payload.expected_lock_version != active_version:
                raise HTTPException(409, '原锁账签认已变化，请重新核对当前锁账记录再解锁')
        if lock:
            from app.services.semi_period_policy import not_due, early_lock

            if not_due(view.entries, month, today):
                raise HTTPException(409, '尚未达到本期两类收发截账日，可提前检查但不能确认锁量')
            if early_lock(view.entries, month, today) and not payload.confirmed_early:
                raise HTTPException(409, '自然月尚未结束。请确认提前锁账后本月无法继续登记收发。')
            if not payload.confirmed:
                raise HTTPException(422, '请勾选确认已核对本月账目')
            if metrics['drafts'] or metrics['prior_drafts']:
                raise HTTPException(409, '本月或前期仍有未完成的盘点草稿或待批单，请先处理原盘点单再确认月结')
            if metrics['anomalies']:
                raise HTTPException(409, '该月收发存存在勾稽异常，请核对后再确认月结')
            if not payload.expected_version or payload.expected_version != verification_version(view, month):
                raise HTTPException(409, '核对后仓库账本已变化或核对版本缺失，请刷新重新核对后再确认月结')
        result = dict(
            month=month,
            locked=lock,
            action='确认月结锁账' if lock else '留痕解锁',
            actor_name=public(actor.display_name),
            recorded_at=writer.now.strftime('%Y-%m-%d %H:%M'),
            note=public(payload.note if lock else payload.reason),
            metrics=metrics,
        )
        if lock:
            result.update(
                quantity_only=True,
                financial_status='UNKNOWN',
                early_lock=early_lock(view.entries, month, today),
            )
        if not lock:
            result.update(
                financial_status='UNSETTLED',
                financial_reference=payload.financial_reference,
                financial_basis='主管人工核对未结、未付，依据见解锁原因',
                disposition='REOPEN',
                original_lock_version=payload.expected_lock_version,
            )
        body = {'result': result, 'reason': payload.note if lock else payload.reason}
        if lock:
            body['archive'] = freeze_archive(historical, month, metrics, str(payload.request_id))
            from app.services import semi_fees

            body['archive']['semi_fees'] = semi_fees.freeze_archive(
                view.entries, month, str(payload.request_id), ops.ledger_sequence(db, 'semi')
            )
            result['archive_status'] = 'ARCHIVED'
            result['archive_version'] = body['archive']['archive_version']
            result['lock_version'] = result['archive_version']
        writer.append(view.stock, view.entries, kind, body, today, payload.request_id, signature)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
