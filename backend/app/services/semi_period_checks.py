"""Live derived checklist, with append-only non-count responsibility assignments (not a second business order)."""

from copy import deepcopy
from fastapi import HTTPException
from sqlalchemy import select
from app.models.warehouse_operations import WarehouseOperation
from app.services import (
    semi_closing as c,
    semi_inventory_setup as inv,
    warehouse_operations as ops,
    semi_fees,
)
from app.services.identity_policy import fresh_actor
from app.services.auth import can
from app.services.semi_handoffs import balance, processing_input_followups
from app.services.semi_period_policy import not_due, period


def checks(db, full, historical, report, actor):
    month = report['month']
    hist = historical or full
    _, end = c.bounds(month)
    current = deepcopy(inv.counts(full.entries))
    inv.resolve_legacy_owners(db, full.entries, list(current.values()))
    owner_cache = {}
    out = {}

    def assignee(doc):
        return capable_owner(db, doc.get('owner_id'), ('read', 'operate'), owner_cache)

    def add(
        id,
        level,
        title,
        reason,
        action,
        *,
        doc=None,
        refs=(),
        owner=None,
        search='',
        destination='',
        origin_month=None,
        required_role='operate',
    ):
        owner_id, name, username = owner or (
            '',
            '有权主管'
            if action
            in ('确认过账或退回', '沿原单追加复核结论', '有权人员核对费用；数量可先锁', '查看原补回及复核')
            else '主管待分配',
            '',
        )
        origin_month = origin_month or month
        out[id] = {
            'id': id,
            'level': level,
            'title': title,
            'reason': reason,
            'action': action,
            'assignee_id': owner_id,
            'assignee': name,
            'assignee_username': username,
            'count_no': doc['count_no'] if doc else '',
            'refs': [
                {
                    'id': e['id'],
                    'kind': e['kind'],
                    'day': e['business_date'],
                    'sequence': e['sequence'],
                    'voucher': e['data'].get('source_no') or e['id'],
                }
                for e in refs
                if e
            ],
            'search': search,
            'destination': destination,
            'origin_month': origin_month,
            'required_role': required_role,
            'assignable': not bool(doc) and not id.startswith('CUTOFF:'),
            'assignment_state': 'AUTO' if owner_id else 'UNASSIGNED',
        }

    for d in report['unfinished_counts']:
        doc = current.get(d['count_no'])
        owner = assignee(doc) if doc and d['status'] == 'DRAFT' and not d['historical_mismatch'] else None
        origin = d.get('blocking_month') or month
        prefix = f'前期 {origin} · ' if origin < month else ''
        add(
            'COUNT:' + d['count_no'],
            'REQUIRED',
            d['count_no'],
            (
                f'原月 {origin} 仍待核；当前 {d["latest_date"]} {dict(DRAFT="待盘点", PENDING="待主管确认", POSTED="已过账", CANCELLED="已取消").get(d["latest_status"], d["latest_status"])}，禁止重复办理'
            )
            if d['historical_mismatch']
            else prefix + '实盘待主管确认'
            if d['status'] == 'PENDING'
            else prefix + '草稿未完成（未实盘可由主管明确延期）',
            '核查原月归属'
            if d['historical_mismatch']
            else '确认过账或退回'
            if d['status'] == 'PENDING'
            else '续填或由主管明确延期',
            origin_month=origin,
            doc=doc,
            owner=owner,
        )
    for d in report['pending_reviews']:
        doc = current.get(d['count_no'])
        add(
            'REVIEW:' + d['count_no'],
            'FOLLOWUP',
            d['count_no'],
            '已过账差因待复核，不影响数量月结',
            '沿原单追加复核结论',
            doc=doc,
        )
    if report['archive_status'] == 'LIVE':
        if not_due(full.entries, month, c.business_now().date().isoformat()):
            add(
                'CUTOFF:' + month,
                'REQUIRED',
                '尚未到收发截账日',
                '可提前检查，待两类截账日到后才可锁量',
                '到期重新检查',
            )
        values, anomalies = c.month_values(hist, month)
        for k in sorted(anomalies):
            item = dict(zip(c.DIMENSIONS, k))
            related = [hist.entries.get(x.event_id) for x in hist.changes if x.key == k and x.day < end]
            add(
                'BAL:' + ops.digest(k),
                'REQUIRED',
                item['item_code'] + ' · ' + item['warehouse'],
                '收发存数量勾稽异常，按原单位核查凭证',
                '打开月报明细',
                refs=related[-20:],
                search=item['item_code'],
                destination='monthly',
            )
        for conflict in c.unresolved_conflicts(hist):
            refs = [hist.entries.get(conflict.get(k)) for k in ('first_id', 'second_id')]
            key = 'SOURCE:' + ops.digest(
                [conflict.get('first_id'), conflict.get('second_id'), conflict.get('reason', '')]
            )
            add(
                key,
                'REQUIRED',
                '原来源 ' + conflict.get('source_no', '') + ' / ' + conflict.get('source_line', ''),
                conflict.get('reason') or '历史来源明细重复；必须核实两份原凭证',
                '核对原凭证',
                refs=refs,
                destination='activity',
                origin_month=max((period(e) for e in refs if e), default=month),
            )
    # A draft is a clue, never a posted opening. Keep it visible even if quantities are signed.
    from app.services.semi_opening_carry import rows as carry_rows

    for draft in carry_rows(full.entries).values():
        if draft['status'] != 'DRAFT' or draft['cutoff'][:7] != month:
            continue
        add(
            'CARRY:' + draft['id'],
            'FOLLOWUP',
            '期初 ' + draft['source_no'] + ' / ' + draft['source_line'],
            ('缺少原证，未入账' if not draft.get('evidence') else '待主管复核，未入账')
            + '。锁账后需先按原期更正流程办理。',
            '核对期初原单',
            search=draft['id'],
            destination='opening',
            required_role='correct',
        )
        out['CARRY:' + draft['id']].update(assignable=False, assignee='有权主管')
    # Follow-up is live and clears after actual resolution, never confirmation of a historical signed row.
    input_tasks = processing_input_followups(full.entries)
    for e in full.entries.values():
        if e['business_date'] >= end or e.get('reversed'):
            continue
        kind = e['kind']
        b = e['data']
        if (
            kind == 'PACK_SEND'
            and not e.get('closed')
            and balance(e, 'received_quantity', 'returned_quantity', 'closed_quantity') > 0
        ):
            add(
                'PACK:' + e['id'],
                'FOLLOWUP',
                c.voucher(e, '包装发出'),
                f'尚待签或实退 {balance(e, "received_quantity", "returned_quantity", "closed_quantity")} {b.get("unit", "")}；包装岗位签收，仓库仅跟进原纸单及实际退回',
                '办理原交接',
                refs=[e],
                origin_month=period(e),
            )
        if kind == 'TASK':
            open_inputs = e['id'] in input_tasks and (not e.get('closed') or e.get('output_only_closed'))
            if open_inputs or not e.get('closed') and balance(e, 'received_quantity') > 0:
                add(
                    'TASK:' + e['id'],
                    'FOLLOWUP',
                    c.voucher(e, '加工任务'),
                    (
                        '余料预计归还 '
                        + e['input_due_date']
                        + ('（已到期）' if e['input_due_date'] <= c.business_now().date().isoformat() else '')
                        + '；'
                        if e.get('input_due_date') and open_inputs
                        else ''
                    )
                    + '加工投入或产出仍待跟进',
                    '办理原加工任务',
                    refs=[e],
                    origin_month=period(e),
                )
        if kind == 'PROCESS_LATE_RETURN' and b.get('fee_review_pending'):
            add(
                'LATE:' + e['id'],
                'FOLLOWUP',
                c.voucher(e, '结案后补回'),
                (
                    '主管已复核并留待财务；仓库不能结清资金事项'
                    if b.get('late_review_status') == 'FINANCE_PENDING'
                    else '实际补回已入库；原赔偿及应付款不自动调整，待主管核对'
                ),
                '查看原补回及复核',
                refs=[e, full.entries.get(b['task_id'])],
                origin_month=period(e),
                required_role='correct',
            )
        if (
            kind == 'REWORK_SEND'
            and not e.get('closed')
            and balance(e, 'received_quantity', 'closed_quantity') > 0
        ):
            add(
                'REPAIR:' + e['id'],
                'FOLLOWUP',
                c.voucher(e, '送修'),
                '返修待回，可继续跟进',
                '办理原返修',
                refs=[e],
                origin_month=period(e),
            )
    for id, b in full.stock.items():
        e = full.entries.get(id)
        if (
            e
            and e['business_date'] < end
            and b.get('batch_bucket') == 'DEFECT_PENDING'
            and ops.decimal(b['quantity']) > 0
        ):
            add(
                'DEFECT:' + id,
                'FOLLOWUP',
                b['item_code'] + ' · ' + b['item_name'],
                '不良实物尚待处理，可继续跟进',
                '核对原不良批',
                refs=[e],
                destination='defect',
                origin_month=period(e),
            )
    from app.services import semi_damage

    for incident in semi_damage.incidents(full.entries):
        if incident['status'] == 'PENDING' and incident['business_date'] < end:
            add(
                'DAMAGE:' + incident['id'],
                'FOLLOWUP',
                incident['task_no'] + ' / ' + incident['source_no'],
                '损坏待协商，数量可先锁',
                '主管核实赔偿去向',
                refs=[full.entries.get(incident['task_id'])],
                destination='damage',
                origin_month=incident['business_date'][:7],
                required_role='correct',
            )
    for r in semi_fees.projected(full.entries):
        if (
            r['business_date'][:7] != month
            or r['reversed']
            or r['kind'] in ('REVERSAL', 'DEDUCTION_REVERSAL')
            or (r['confirmed'] and not r['disputed'])
        ):
            continue
        if r['amount'] is None or r['disputed']:
            add(
                'FEE:' + r['id'],
                'FOLLOWUP',
                r['task_no'] + ' / ' + r['source_no'],
                '费用待核价（不是零）'
                if r['amount'] is None
                else '多报差额仍在暂挂，原额已确认'
                if r.get('held_excess') and r['confirmed']
                else '加工费用争议暂挂',
                '有权人员核对费用；数量可先锁',
                refs=[full.entries.get(r['task_id'])],
                destination='fees',
                origin_month=r['business_date'][:7],
                required_role='master' if r['amount'] is None else 'correct',
            )
    # A defer is an effective assignment, not a blocker in the former month.
    deferred = []
    for d in current.values():
        for event in d.get('deferrals', []):
            if month in (event['from_month'], event['to_month']):
                deferred.append(
                    {
                        **event,
                        'count_no': d['count_no'],
                        'latest_date': d['business_date'],
                        'latest_status': d['status'],
                    }
                )
    apply_assignments(db, full.entries, list(out.values()), owner_cache)
    required = sum(x['level'] == 'REQUIRED' for x in out.values())
    return {
        'checks': list(out.values()),
        'deferred_counts': deferred,
        'ready_to_lock': report['archive_status'] == 'LIVE'
        and required == 0
        and not report['metrics']['drafts']
        and not report['metrics']['anomalies'],
        'check_version': report['verification_version'],
    }


ASSIGN = 'PERIOD_CHECK_ASSIGN'


def capable_owner(db, uid, permissions, cache):
    if not uid:
        return None
    key = (uid, tuple(permissions))
    if key not in cache:
        try:
            a = fresh_actor(db, uid)
            cache[key] = (
                (str(a.id), a.display_name, a.username)
                if all(can(a, 'semi_operations:' + p, ops.FACTORY, 'pmc-warehouse') for p in permissions)
                else None
            )
        except HTTPException:
            cache[key] = None
    return cache[key]


def apply_assignments(db, entries, items, cache):
    manual = {}
    for e in entries.values():
        if e['kind'] == ASSIGN:
            d = e['data']['result']
            manual[(d['origin_month'], d['check_id'])] = d
    # Immutable creator IDs, not names guessed from labels; one bounded query per 500 refs.
    ids = list({r['id'] for x in items if x['assignable'] for r in x['refs']})
    origins = {}
    for i in range(0, len(ids), 500):
        q = select(WarehouseOperation.id, WarehouseOperation.actor_id).where(
            WarehouseOperation.factory_id == ops.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.id.in_(ids[i : i + 500]),
        )
        origins.update({r.id: str(r.actor_id) for r in db.execute(q)})
    for x in items:
        if not x['assignable']:
            continue
        required = ('read', x['required_role'])
        previous = manual.get((x['origin_month'], x['id']))
        if previous:
            target = capable_owner(db, previous['assignee_id'], required, cache)
            x['assignment_state'] = 'MANUAL' if target else 'REVOKED'
            x['assignment_reason'] = previous['reason']
        else:
            people = {origins.get(r['id']) for r in x['refs']}
            target = (
                capable_owner(db, next(iter(people)), required, cache)
                if len(people) == 1 and None not in people
                else None
            )
            x['assignment_state'] = 'AUTO' if target else 'UNASSIGNED'
        if target:
            x.update(assignee_id=target[0], assignee=target[1], assignee_username=target[2])
        elif previous:
            x.update(assignee_id='', assignee='原经办权限失效，主管重新分配', assignee_username='')


def report_for_month(db, month, full=None):
    full = full or c.snapshot(db)
    _, end = c.bounds(month)
    historical = None
    if not c.latest_lock(full, month) and any(
        e['business_date'] >= end and e['kind'] not in ops.INTERNAL_RECORDS | c.ledger.PERIOD_META
        for e in full.entries.values()
    ):
        historical = c.snapshot(db, before=end)
    return full, historical, c.records(full, month, historical)


def find_item(db, month, check_id, actor):
    full, historical, report = report_for_month(db, month)
    result = checks(db, full, historical, report, actor)
    item = next((x for x in result['checks'] if x['id'] == check_id and x['origin_month'] == month), None)
    if not item or not item['assignable']:
        raise HTTPException(409, '该原期待办已处理、范围不符或不能另行派单')
    return full, report, item


def targets(db, month, check_id, query, actor):
    _, _, item = find_item(db, month, check_id, actor)
    from app.services.semi_assignees import choices

    return choices(db, actor, query, item['required_role'])


def assign(db, actor, p):
    sig = ops.digest([ASSIGN, str(actor.id), p.model_dump(mode='json')])
    try:
        writer = inv.InventoryWriter(db, actor)
        prior = inv.idempotent(db, p.request_id, sig, ASSIGN)
        if prior is not None:
            return prior
        full, report, item = find_item(db, p.month, p.check_id, actor)
        if report['verification_version'] != p.expected_version:
            raise HTTPException(409, '原月账本已变化，请重新检查后交办')
        target = capable_owner(db, p.target_id, ('read', item['required_role']), {})
        if not target:
            raise HTTPException(403, '接收人当前没有办理该原单所需本厂权限')
        if target[0] == item['assignee_id']:
            raise HTTPException(409, '当前已由该账号负责，不重复派单')
        body = dict(
            check_id=p.check_id,
            origin_month=p.month,
            source_no=item['title'],
            before_id=item['assignee_id'],
            assignee_id=target[0],
            assignee=target[1],
            assignee_username=target[2],
            reason=p.reason,
            assigned_by=actor.display_name,
            assigned_at=writer.now.isoformat(),
            refs=item['refs'],
            destination=item['destination'],
            search=item['search'],
        )
        writer.append(
            full.stock,
            full.entries,
            ASSIGN,
            {'result': body},
            writer.now.date().isoformat(),
            p.request_id,
            sig,
        )
        db.commit()
        return body
    except Exception:
        db.rollback()
        raise


def dashboard(db, month, actor):
    """Discover unresolved older periods without needing staff to guess months.
    Candidate months come from real unfinished documents/conflicts and negative
    accounting balances, not one expensive replay per arbitrary calendar month.
    """
    full = c.snapshot(db)
    c.bounds(month)
    candidates = {month}
    latest = inv.counts(full.entries)
    from app.services.semi_opening_carry import rows as carry_rows

    candidates.update(d['cutoff'][:7] for d in carry_rows(full.entries).values() if d['status'] == 'DRAFT')
    for d in latest.values():
        if d['status'] in ('DRAFT', 'PENDING') or d.get('review_pending'):
            candidates.add(d['business_date'][:7])
    for e in full.entries.values():
        if e['kind'] == 'STOCKTAKE_DRAFT':
            old = e['data']['result']
            d = latest.get(old['count_no'], old)
            m = old['business_date'][:7]
            if d['business_date'][:7] != m and not any(x['from_month'] == m for x in d.get('deferrals', [])):
                candidates.add(m)
    for x in getattr(full.entries, 'source_conflicts', []):
        candidates.add(max(x.get('first_date', ''), x.get('second_date', ''))[:7])
    for r in semi_fees.projected(full.entries):
        if not r['reversed'] and (r['disputed'] or (not r['confirmed'] and r['amount'] is None)):
            candidates.add(r['business_date'][:7])
    from collections import defaultdict
    from decimal import Decimal

    shifts = defaultdict(lambda: defaultdict(Decimal))
    for ch in full.changes:
        shifts[ch.accounting_period or ch.day[:7]][ch.key] += ch.amount
    running = defaultdict(Decimal)
    for m, delta in sorted(shifts.items()):
        for k, n in delta.items():
            running[k] += n
        if any(v < 0 for v in running.values()):
            candidates.add(m)
    # Open handoffs already appear in the selected month's live set. Older
    # count/history and financial cases are additionally checked at their origin.
    merged = {}
    for m in sorted(x for x in candidates if x and x <= month):
        _, hist, report = report_for_month(db, m, full)
        for x in checks(db, full, hist, report, actor)['checks']:
            if x['origin_month'] > month:
                continue
            key = x['id']
            if key not in merged or x['origin_month'] < merged[key]['origin_month']:
                merged[key] = x
    supervisor = can(actor, 'semi_operations:correct', ops.FACTORY, 'pmc-warehouse')
    return {
        'month': month,
        'checks': [x for x in merged.values() if supervisor or x['assignee_id'] == str(actor.id)],
    }
