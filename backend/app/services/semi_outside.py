"""External processing uses the actual semi warehouse ledger, not a second stock system."""

from decimal import Decimal
from fastapi import HTTPException
from app.services import warehouse_operations as wh
from app.services.semi_paper import (
    guard_stock_paper,
    party_identity,
    same_line,
    same_paper_party,
    voucher_key,
)

ZERO = Decimal(0)


def is_external(task):
    return task.get('data', {}).get('task_origin') == 'EXTERNAL'


def input_key(row):
    return (row.get('item_code', ''), row.get('process_state', ''), row.get('unit', ''))


def task_for(entries, id):
    task = wh.original_for(entries, id, {'TASK'})
    if not is_external(task):
        raise HTTPException(422, '请选择有明确外发原单的加工任务')
    if task.get('closed'):
        raise HTTPException(409, '外发任务已结案，请先恢复追收')
    return task


def same_paper(row, data):
    source = row['data']
    return bool(
        data.get('source_no')
        and source.get('source_no') == data['source_no']
        and (
            not data.get('source_line')
            or not source.get('source_line')
            or source['source_line'] == data['source_line']
        )
    )


RECEIVING_KINDS = {'RECEIPT', 'REWORK_RETURN', 'PROCESS_ARRIVAL', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN'}


def paper_party(row, entries):
    # Returns inherit their actual counterparty from the order. The editable
    # request may have no party yet, or an unrelated name that posting replaces.
    data, kind = row['data'], row['kind']
    original = entries.get(data.get('original_id'), {}).get('data', {})
    if kind in {'PROCESS_LATE_RETURN', 'REWORK_RETURN'}:
        data = original or data
    elif kind in {'PROCESS_ARRIVAL', 'PROCESS_RETURN'}:
        task_id = (original.get('task_id') if kind == 'PROCESS_RETURN' else '') or data.get('task_id')
        data = entries.get(task_id, {}).get('data') or original or data
    return data.get('counterparty', ''), data.get('processor_snapshot')


def same_party(row, party, entries, party_rows, snapshot):
    name, prior = paper_party(row, entries)
    return same_paper_party(name, party, party_rows, prior, snapshot)


def paper_conflicts(
    entries, entry, *, kinds, party, party_rows, snapshot=None, full_delivery=False, include_internal=False
):
    from app.services.semi_handoffs import reversal_events

    from app.services.semi_paper import cleared_deliveries

    cleared = cleared_deliveries(entries) if 'F2_DELIVERY' in kinds else {}
    result = []
    for row in entries.values():
        if row['id'] in cleared and cleared[row['id']] <= entry['business_date']:
            continue
        if row['kind'] not in kinds:
            continue
        if not include_internal and row['kind'] == 'PROCESS_RETURN' and not row['data'].get('arrival_id'):
            continue
        if full_delivery:
            if voucher_key(row['data'].get('source_no')) != voucher_key(entry['data'].get('source_no')):
                continue
        elif not same_line(row['data'], entry['data']):
            continue
        if not same_party(row, party, entries, party_rows, snapshot):
            continue
        revs = reversal_events(entries, row) if row.get('reversed') else []
        if (
            row.get('reversed')
            and row['business_date'] <= entry['business_date']
            and revs
            and all(r['business_date'] <= entry['business_date'] for r in revs)
        ):
            continue
        result.extend([row, *[rev for rev in revs if rev['business_date'] > entry['business_date']]])
    return result


def check_other_receipts(entries, entry, party_rows):
    from app.services.semi_handoffs import dependency_conflict

    kind, data = entry['kind'], entry['data']
    if not voucher_key(data.get('source_no')) or data.get('receipt_group_id'):
        # The grouped command checks its envelope once, before posting its rows.
        return
    party, snapshot = paper_party(entry, entries)
    if not party:
        return
    scope = dict(party=party, snapshot=snapshot, party_rows=party_rows)
    if paper_conflicts(entries, entry, kinds={'F2_DELIVERY'}, full_delivery=True, **scope):
        raise HTTPException(409, '同趟纸单已入库，请从原收货核对，不得从其他入口重复登记')
    # An arrival and its own first point count may share a paper. A repair or
    # post-closure receipt must still be a distinct handover, in either order.
    kinds = (
        RECEIVING_KINDS
        if kind in {'PROCESS_LATE_RETURN', 'REWORK_RETURN'}
        else {'REWORK_RETURN', 'PROCESS_LATE_RETURN'}
    )
    duplicates = paper_conflicts(entries, entry, kinds=kinds, include_internal=True, **scope)
    if duplicates:
        dependency_conflict('同一交接方的该凭证行已办理，请核对原回仓记录', duplicates, entries)


def same_material_source(task, batch):
    source = task['data']
    if (source.get('release_id') or '') != (batch.get('release_id') or ''):
        return False
    if source.get('release_id'):
        return True
    # An independent plan must not become permission to take stock assigned
    # to a different order. Empty order identities match only each other.
    return (source.get('production_no') or '') == (batch.get('production_no') or '')


def protect_zero_points(entries, target, send_ids, day):
    """Preserve the earlier clearance that made later zero-consumption points valid."""
    from app.services.semi_handoffs import dependency_conflict, reversal_events

    if not send_ids:
        return
    conflicts = []
    for r in entries.values():
        if r['kind'] != 'PROCESS_RETURN' or r['sequence'] <= target['sequence']:
            continue
        reversals = [v for v in reversal_events(entries, r) if v['business_date'] > day]
        if r.get('reversed') and not reversals:
            continue
        if any(
            line['send_id'] in send_ids
            and wh.decimal(line['consumed_quantity']) == 0
            and wh.decimal(line['output_quantity']) > 0
            for line in r['data'].get('processing_allocations', [])
        ):
            conflicts.extend([r, *reversals])
    if conflicts:
        dependency_conflict('原核销量有后续零耗点收依赖，请先处理原补回凭证', conflicts, entries)


def validate_new(db, warehouse, entries, stock, entry, *, proposal=False):
    """New writes only; old tasks remain unclassified and old postings replay."""
    kind, data = entry['kind'], entry['data']
    flags = any(
        data.get(k)
        for k in (
            'task_origin',
            'semi_processor_id',
            'planned_inputs',
            'arrival_id',
            'processing_allocations',
        )
    )
    if warehouse != 'semi':
        if flags or kind == 'PROCESS_ARRIVAL':
            raise HTTPException(422, '外发原单只适用于半成品仓')
        return
    allowed = {
        'REWORK_SEND': {'semi_processor_id'},
        'PROCESS_REALLOCATE': {'processing_allocations'},
        'TASK': {'task_origin', 'semi_processor_id', 'planned_inputs'},
        'PROCESS_RETURN': {'arrival_id', 'processing_allocations'},
    }
    if any(
        data.get(k)
        for k in {
            'task_origin',
            'semi_processor_id',
            'planned_inputs',
            'arrival_id',
            'processing_allocations',
        }
        - allowed.get(kind, set())
    ):
        raise HTTPException(422, '本业务不接受该外发原单字段')
    from app.services.semi_master import catalog

    party_rows = (
        [r for r in catalog(db) if r['kind'] == 'PARTNER']
        if kind in RECEIVING_KINDS | {'TASK', 'REWORK_SEND', 'DEFECT_RETURN'}
        else []
    )
    guard_stock_paper(entries, entry, party_rows)
    if kind in RECEIVING_KINDS:
        check_other_receipts(entries, entry, party_rows)
    if kind == 'REWORK_SEND':
        from app.services.semi_repair_fees import capture_repairer

        capture_repairer(data, party_rows)
    elif kind == 'TASK':
        if data.get('task_origin') == 'EXTERNAL':
            wh.required(data, 'source_no', 'source_line', 'semi_processor_id', 'purpose')
            if data.get('source_system') != 'MANUAL':
                wh.required(data, 'source_version', 'release_id')
            elif not data.get('release_id'):
                # No inferred release. The direct route requires correction rights,
                # the proposal path inserts this metadata only at approval time.
                wh.required(data, 'reason')
                reviewed = data.get('review_kind') == 'TASK' and data.get('review_request_id')
                if not proposal and not reviewed and not data.get('confirmed'):
                    raise HTTPException(422, '未关联放产，请主管核对加工方、产出及原料计划后批准')
                data['independent_plan'] = True
            if not data.get('due_date'):
                raise HTTPException(422, '外发原单须填预计回期')
            if data['due_date'] < entry['business_date']:
                raise HTTPException(422, '交期不能早于原单日期')
            party = next(
                (
                    r
                    for r in party_rows
                    if r['id'] == data['semi_processor_id']
                    and r['kind'] == 'PARTNER'
                    and r['status'] == 'ACTIVE'
                    and r.get('partner_type') == 'EXTERNAL_PROCESSOR'
                ),
                None,
            )
            if not party:
                raise HTTPException(422, '请选择已启用的外发加工方资料')
            if data.get('counterparty') and data['counterparty'] != party['name']:
                raise HTTPException(422, '加工方与原单身份不符')
            data['counterparty'] = party['name']
            if not data.get('planned_inputs'):
                raise HTTPException(422, '外发原单须列明计划投入')
            keys = set()
            for line in data['planned_inputs']:
                k = input_key(line)
                if k in keys:
                    raise HTTPException(422, '相同料号、状态和单位的原料明细请合为一行')
                keys.add(k)
                line['quantity'] = wh.text(wh.quantity(line['quantity'], '计划投入'))
            data['processor_snapshot'] = {'id': party['id'], 'code': party['code'], 'name': party['name']}
        else:
            if data.get('planned_inputs'):
                raise HTTPException(422, '内部任务无外发计划投入资料')
            parties = [r for r in party_rows if r['status'] == 'ACTIVE']
            if data.get('semi_processor_id'):
                party = next(
                    (
                        r
                        for r in parties
                        if r['id'] == data['semi_processor_id']
                        and r.get('partner_type') == 'INTERNAL_WORKSHOP'
                    ),
                    None,
                )
                if not party or data.get('counterparty') not in ('', party['name']):
                    raise HTTPException(422, '内部任务须选择有效内部加工方身份')
                data['counterparty'] = party['name']
                data['processor_snapshot'] = {'id': party['id'], 'code': party['code'], 'name': party['name']}
            else:
                known_ids, _ = party_identity(data.get('counterparty'), party_rows)
                known = [r for r in party_rows if r['id'] in known_ids]
                if any(r.get('partner_type') == 'EXTERNAL_PROCESSOR' for r in known):
                    raise HTTPException(422, '同名加工方含外发身份，须选择明确身份，外发须办理外发原单')
                if data.get('task_origin') == 'INTERNAL':
                    raise HTTPException(422, '内部任务须选择有效内部加工方身份')
    elif kind == 'PROCESS_SEND':
        task = entries.get(data.get('task_id'), {})
        if is_external(task):
            batch = wh.batch_for(stock, data['batch_id'])
            if not same_material_source(task, batch):
                if task['data'].get('release_id') or batch.get('release_id'):
                    raise HTTPException(422, '该批原料与委外方案的放产明细不一致，请核对原放产行')
                raise HTTPException(422, '该批原料的生产单归属与委外方案不一致')
            key = input_key(batch)
            limit = next(
                (
                    wh.decimal(material_line['quantity'])
                    for material_line in task['data']['planned_inputs']
                    if input_key(material_line) == key
                ),
                None,
            )
            if limit is None:
                raise HTTPException(422, '该批原料、工序或单位不在外发原单计划中')
            from app.services.semi_handoffs import reversal_events, active_at, dependency_conflict

            sends = [
                row
                for row in entries.values()
                if row['kind'] == 'PROCESS_SEND'
                and row['data'].get('task_id') == task['id']
                and input_key(row['data']) == key
            ]
            days = {
                entry['business_date'],
                *(r['business_date'] for r in sends if r['business_date'] >= entry['business_date']),
                *(
                    rev['business_date']
                    for r in sends
                    for rev in reversal_events(entries, r)
                    if rev['business_date'] >= entry['business_date']
                ),
            }
            amount = wh.quantity(data['quantity'], '本次发出')
            for day in sorted(days):
                active = [r for r in sends if active_at(entries, r, day)]
                approved = sum(
                    (
                        wh.decimal(r['data']['quantity'])
                        for r in active
                        if r['data'].get('supplement_approved') and r['data'].get('review_request_id')
                    ),
                    ZERO,
                )
                current = (
                    amount
                    if data.get('supplement_approved')
                    and data.get('review_request_id')
                    and data.get('review_kind') == 'SUPPLEMENT'
                    else ZERO
                )
                if (
                    sum((wh.decimal(r['data']['quantity']) for r in active), ZERO) + amount
                    > limit + approved + current
                ):
                    if active:
                        dependency_conflict(f'{day}累计实际发出将超过原单计划投入，请核对', active, entries)
                    raise HTTPException(409, '累计实际发出超过原单计划投入，请核对')
    elif kind == 'PROCESS_ARRIVAL':
        task = task_for(entries, data['task_id'])
        wh.required(data, 'source_no', 'source_line')
        from app.services.semi_handoffs import (
            require_no_future_related,
            dependent_history,
            dependency_conflict,
        )

        require_no_future_related(
            dependent_history(entries, task),
            entry['business_date'],
            '到厂登记日期早于已办交接或冲销',
            entries,
        )
        sends = [
            r
            for r in entries.values()
            if r['kind'] == 'PROCESS_SEND'
            and not r.get('reversed')
            and r['data'].get('task_id') == task['id']
        ]
        if not sends:
            raise HTTPException(409, '原单尚未实际发料，不得登记送达')

        duplicate = paper_conflicts(
            entries,
            entry,
            kinds={'PROCESS_ARRIVAL', 'PROCESS_RETURN', 'RECEIPT'},
            party=task['data']['counterparty'],
            party_rows=party_rows,
            snapshot=task['data'].get('processor_snapshot'),
        )
        if duplicate:
            dependency_conflict('该到厂送达凭证已登记，请查原单及点收记录', duplicate, entries)
        # F2: arrival is actual physical delivery evidence, not a plan quota.
        # Existing source, date, actual-send and duplicate guards stay intact.
        wh.quantity(data['quantity'], '到厂数量')
    elif kind == 'PROCESS_RETURN':
        send = entries.get(data.get('original_id'), {})
        task = entries.get(send.get('data', {}).get('task_id') or data.get('task_id'), {})
        if is_external(task):
            if str(data.get('consumed_quantity') or '').strip():
                raise HTTPException(422, '外发点收只接受各原发分摊核销量，不接受单头核销量')
            if not data.get('arrival_id') or not data.get('processing_allocations'):
                raise HTTPException(422, '外发须沿原到厂凭证点收并填写各原发核销量，不能另作普通回货')
            arrival = wh.original_for(entries, data['arrival_id'], {'PROCESS_ARRIVAL'})
            if arrival['data']['task_id'] != task['id']:
                raise HTTPException(422, '到厂凭证与外发任务不符')
            wh.required(data, 'source_no', 'source_line')
            from app.services.semi_handoffs import (
                require_no_future_related,
                dependent_history,
                dependency_conflict,
            )

            require_no_future_related(
                dependent_history(entries, task),
                entry['business_date'],
                '点收日期早于后续业务或冲销',
                entries,
            )
            # Only the matching arrival can share a paper line with this count.
            matches = paper_conflicts(
                entries,
                entry,
                kinds={'PROCESS_RETURN', 'PROCESS_ARRIVAL', 'RECEIPT'},
                party=task['data']['counterparty'],
                party_rows=party_rows,
                snapshot=task['data'].get('processor_snapshot'),
            )
            used = [row for row in matches if row['id'] != arrival['id']]
            if used:
                dependency_conflict('该到厂点收凭证行已办理', used, entries)
        elif data.get('arrival_id') or data.get('processing_allocations'):
            raise HTTPException(422, '只有外发原单可使用到厂点收及多发分摊')
    elif kind == 'RECEIPT':
        # A known external delivery/point voucher must never be registered
        # again through ordinary first receiving.
        from app.services.semi_handoffs import dependency_conflict

        duplicates = paper_conflicts(
            entries,
            entry,
            kinds={'PROCESS_ARRIVAL', 'PROCESS_RETURN'},
            party=data.get('counterparty', ''),
            party_rows=party_rows,
        )
        if duplicates:
            dependency_conflict('该外发凭证已在委外点收路径登记，不得重复首收入库', duplicates, entries)
    elif kind == 'CORRECTION':
        from app.services.semi_handoffs import dependency_conflict, reversal_events

        target = entries.get(data.get('original_id'), {})
        if target.get('kind') == 'PROCESS_ARRIVAL' or (
            target.get('kind') == 'PROCESS_RETURN' and target['data'].get('arrival_id')
        ):
            from app.services.semi_handoffs import related_on_or_before

            wh.required(data, 'reason')
            related_on_or_before(entry, target)
        if target.get('kind') == 'PROCESS_SEND':
            task = entries.get(target['data'].get('task_id'), {})
            if is_external(task):
                other_sends = [
                    r
                    for r in entries.values()
                    if r['kind'] == 'PROCESS_SEND'
                    and r['id'] != target['id']
                    and not r.get('reversed')
                    and r['data'].get('task_id') == task['id']
                    and r['business_date'] <= entry['business_date']
                ]
                if not other_sends:
                    pending = [
                        r
                        for r in entries.values()
                        if r['kind'] == 'PROCESS_ARRIVAL'
                        and r['data'].get('task_id') == task['id']
                        and (
                            not r.get('reversed')
                            or any(
                                v['business_date'] > entry['business_date']
                                for v in reversal_events(entries, r)
                            )
                        )
                    ]
                    if pending:
                        dependency_conflict('原发出支撑到厂凭证，请先处理到厂及点收', pending, entries)
        if target.get('kind') == 'PROCESS_RETURN' and target['data'].get('arrival_id'):
            send_ids = {
                material_line['send_id']
                for material_line in target['data']['processing_allocations']
                if wh.decimal(material_line['consumed_quantity']) > 0
            }
            protect_zero_points(entries, target, send_ids, entry['business_date'])
            # Do not silently reallocate a later frozen capped fee after reversal.
            if wh.decimal(target['data'].get('fee_billable_quantity', target['data']['quantity'])) > 0:
                later_cap = [
                    r
                    for r in entries.values()
                    if r['kind'] == 'PROCESS_RETURN'
                    and not r.get('reversed')
                    and r['sequence'] > target['sequence']
                    and r['data'].get('task_id') == target['data'].get('task_id')
                    and 'fee_billable_quantity' in r['data']
                    and wh.decimal(r['data']['fee_billable_quantity']) < wh.decimal(r['data']['quantity'])
                ]
                if later_cap:
                    dependency_conflict(
                        '后续超交点收已保留计价额度，请先按原凭证倒序核对冲销，不自动改旧金额',
                        later_cap,
                        entries,
                    )
    elif flags and kind != 'PROCESS_REALLOCATE':
        raise HTTPException(422, '本业务不接受外发原单字段')


def arrive(stock, entries, entry):
    data = entry['data']
    task = task_for(entries, data['task_id'])
    wh.describe_item(data, task['data'], warehouse='semi')
    data['counterparty'] = task['data']['counterparty']
    data['quantity'] = wh.text(wh.quantity(data['quantity'], '到厂数量'))
    entry['received_quantity'] = '0'
    if task['data'].get('release_id'):
        data['release_id'] = task['data']['release_id']


def point(stock, entries, entry, amount):
    from app.services import semi_handoffs as h

    data = entry['data']
    arrival = wh.original_for(entries, data['arrival_id'], {'PROCESS_ARRIVAL'})
    task = task_for(entries, arrival['data']['task_id'])
    h.related_on_or_before(entry, arrival)
    if amount > h.balance(arrival, 'received_quantity'):
        raise HTTPException(409, '本次点收超过到厂待点量')
    # Point-in can exceed plan, never the registered actual arrival balance.
    if not getattr(entries, 'replaying', False):
        prior = sum(
            (
                wh.decimal(r['data'].get('fee_billable_quantity', r['data']['quantity']))
                for r in entries.values()
                if r['kind'] == 'PROCESS_RETURN'
                and not r.get('reversed')
                and r['data'].get('task_id') == task['id']
                and r['data'].get('arrival_id')
            ),
            ZERO,
        )
        data['fee_billable_quantity'] = wh.text(
            min(
                amount,
                max(
                    ZERO,
                    wh.decimal(task['data']['quantity'])
                    - prior
                    - wh.decimal(task['data'].get('opening_received', '0')),
                ),
            )
        )
    allocations = data['processing_allocations']
    seen = set()
    sum_output = ZERO
    for line in allocations:
        send = wh.original_for(entries, line['send_id'], {'PROCESS_SEND'})
        if line['send_id'] in seen or send['data']['task_id'] != task['id']:
            raise HTTPException(422, '原发重复或与外发任务不符')
        seen.add(send['id'])
        h.related_on_or_before(entry, send)
        consumed = wh.quantity(line['consumed_quantity'], '本发核销量', allow_zero=True)
        output = wh.quantity(line['output_quantity'], '产出分配量', allow_zero=True)
        if not consumed and not output:
            raise HTTPException(422, '空分配行请移除')
        if consumed > h.balance(send, 'consumed_quantity', 'raw_returned_quantity'):
            raise HTTPException(409, '本次核销量超过该笔发出未核销数量')
        if (
            not consumed
            and output
            and (
                h.balance(send, 'consumed_quantity', 'raw_returned_quantity') > 0
                or wh.decimal(send.get('consumed_quantity', '0')) <= 0
            )
        ):
            raise HTTPException(409, '该笔原发无有效耗用核清依据，不能零耗补回')
        line.update(
            consumed_quantity=wh.text(consumed),
            output_quantity=wh.text(output),
            unit=send['data']['unit'],
            item_code=send['data']['item_code'],
            source_no=send['data'].get('source_no', ''),
            source_line=send['data'].get('source_line', ''),
        )
        sum_output += output
    if sum_output != amount:
        raise HTTPException(422, '各原发分配产出量合计必须等于本次实际点收量')
    for line in allocations:
        send = entries[line['send_id']]
        h.adjust(send, 'consumed_quantity', wh.decimal(line['consumed_quantity']))
        h.adjust(send, 'returned_quantity', wh.decimal(line['output_quantity']))
    h.adjust(arrival, 'received_quantity', amount)
    h.adjust(task, 'received_quantity', amount)
    output = {
        **task['data'],
        **{
            k: data.get(k, '')
            for k in ('location', 'lot', 'roll_no', 'source_no', 'location_id', 'location_snapshot')
        },
    }
    wh.new_batch(stock, entry, output, amount)
    wh.describe_item(data, stock[entry['id']], warehouse='semi')
    data['counterparty'] = task['data']['counterparty']
    data['task_id'] = task['id']
    # Keep first original link for compatibility, with complete allocations alongside it.
    data['original_id'] = allocations[0]['send_id']
    data['arrival_source_no'] = arrival['data']['source_no']
    data['arrival_source_line'] = arrival['data']['source_line']


def reverse_point(stock, entries, entry, target):
    from app.services import semi_handoffs as h

    source = target['data']
    data = entry['data']
    arrival = entries[source['arrival_id']]
    task = task_for(entries, arrival['data']['task_id'])
    h.related_on_or_before(entry, target)
    h.validate_correction(entries, entry, target)
    amount = wh.decimal(source['quantity'])
    batch = stock[target['id']]
    if wh.decimal(batch['quantity']) != amount:
        raise HTTPException(409, '原点收批量已变化，须先处理下游单据')
    for line in source['processing_allocations']:
        send = entries[line['send_id']]
        h.adjust(send, 'consumed_quantity', -wh.decimal(line['consumed_quantity']))
        h.adjust(send, 'returned_quantity', -wh.decimal(line['output_quantity']))
    h.adjust(arrival, 'received_quantity', -amount)
    h.adjust(task, 'received_quantity', -amount)
    batch.update(quantity='0', inbound_quantity='0')
    wh.describe_item(data, source, warehouse='semi')
    data.update(
        quantity=source['quantity'], counterparty=source['counterparty'], reversed_kind='PROCESS_RETURN'
    )
    target['reversed'] = True
