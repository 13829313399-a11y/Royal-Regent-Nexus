"""Prospective, semi-only receipt/issue accounting cutoffs; actual business dates remain immutable."""

from calendar import monthrange
from datetime import date
from fastapi import HTTPException
from app.services import warehouse_operations as ops

RULE_KIND = 'PERIOD_CUTOFF'
INBOUND = {'RECEIPT', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'RETURN', 'DEFECT_RETURN', 'REWORK_RETURN'}
OUTBOUND = {'ISSUE', 'PROCESS_SEND', 'PACK_SEND', 'REWORK_SEND', 'DEFECT_SCRAP'}
# Internal pool movement must remain paired even when receipt/issue cutoffs differ.
PHYSICAL = (
    INBOUND
    | OUTBOUND
    | {'TRANSFER', 'DEFECT_TO_NORMAL', 'STOCKTAKE', 'OPENING', 'PACK_RECEIVE', 'CORRECTION'}
)


def next_month(month):
    y, m = map(int, month.split('-'))
    return f'{y + (m == 12):04d}-{m % 12 + 1:02d}'


def rules(entries):
    return [dict(e['data']['result'], id=e['id']) for e in entries.values() if e['kind'] == RULE_KIND]


def rule_for(entries, day):
    matches = [r for r in rules(entries) if r['effective_month'] <= day[:7]]
    return (
        max(matches, key=lambda r: r['effective_month'])
        if matches
        else dict(id='', effective_month='', receipt_day=0, issue_day=0)
    )


def direction(kind):
    return (
        'RECEIPT'
        if kind in INBOUND | {'PROCESS_ARRIVAL'}
        else 'ISSUE'
        if kind in OUTBOUND | {'REQUEST', 'TASK'}
        else 'NATURAL'
    )


def classify(entries, day, kind, original=None):
    d = direction(kind)
    if kind == 'CORRECTION' and original:
        original_dir = original['data'].get('semi_accounting_direction') or direction(original['kind'])
        d = {'RECEIPT': 'ISSUE', 'ISSUE': 'RECEIPT'}.get(original_dir, 'NATURAL')
    day_value = date.fromisoformat(day)
    month = day[:7]
    rule = rule_for(entries, day)
    cutoff = rule['receipt_day'] if d == 'RECEIPT' else rule['issue_day'] if d == 'ISSUE' else 0
    effective_cutoff = min(cutoff, monthrange(day_value.year, day_value.month)[1]) if cutoff else 0
    period = next_month(month) if effective_cutoff and day_value.day > effective_cutoff else month
    return dict(
        semi_accounting_period=period,
        semi_accounting_direction=d,
        semi_accounting_rule=rule['id'],
        semi_cutoff_day=effective_cutoff,
        semi_calendar_month=month,
    )


def period(entry):
    # Legacy postings were natural-month records. Never reclassify them with
    # a newly installed rule; only new command metadata fixes assignment.
    return entry['data'].get('semi_accounting_period') or entry['business_date'][:7]


def guard(entries, entry, original=None):
    from app.services.semi_inventory_ledger import locked_months, prevent_locked

    assignment = classify(entries, entry['business_date'], entry['kind'], original)
    protected = [assignment['semi_accounting_period'] + '-01']
    if original:
        protected.append(period(original) + '-01')
    prevent_locked(locked_months(entries.values()), *protected)
    if entry['kind'] in PHYSICAL | {'PROCESS_ARRIVAL', 'REQUEST', 'TASK'}:
        entry['data'].update(assignment)
    return assignment


def natural_end(month):
    year, number = map(int, month.split('-'))
    return f'{month}-{monthrange(year, number)[1]:02d}'


def posting_window(entries):
    """First dates each direction can post, using the very same rules as guard."""
    from app.services.semi_inventory_ledger import locked_months

    month = max(locked_months(entries.values()), default='')
    if not month:
        return None
    last = natural_end(month)
    days = {}
    for kind in ('RECEIPT', 'ISSUE'):
        day = classify(entries, last, kind)['semi_cutoff_day']
        days[kind] = f'{month}-{day + 1:02d}' if day and day < int(last[-2:]) else next_month(month) + '-01'
    days['NATURAL'] = next_month(month) + '-01'
    return dict(
        through=month,
        starts=days,
        directions={
            kind: direction(kind)
            for kind in sorted(INBOUND | OUTBOUND | {'PROCESS_ARRIVAL', 'REQUEST', 'TASK'})
        },
    )


def early_lock(entries, month, today):
    rule = rule_for(entries, month + '-01')
    return (
        month == today[:7]
        and today < natural_end(month)
        and not rule['receipt_day']
        and not rule['issue_day']
    )


def cutoff_window(entries, today):
    # Exclude setup/audit-only rows. A posted movement fixes its actual day,
    # even after reversal or when its accounting month is different.
    from app.services.semi_inventory_ledger import locked_months

    latest = max(
        (
            e['business_date'][:7]
            for e in entries.values()
            if e['kind'] in PHYSICAL | {'PROCESS_ARRIVAL', 'REQUEST', 'TASK'}
        ),
        default='',
    )
    blocked = max(
        latest,
        max(locked_months(entries.values()), default=''),
        max((r['effective_month'] for r in rules(entries)), default=''),
    )
    return next_month(blocked) if blocked >= today[:7] else today[:7]


def not_due(entries, month, today):
    r = rule_for(entries, month + '-01')
    if month != today[:7] or not (r['receipt_day'] or r['issue_day']):
        return False
    y, m = map(int, month.split('-'))
    last = monthrange(y, m)[1]
    cutoff = max(min(r['receipt_day'] or last, last), min(r['issue_day'] or last, last))
    return int(today[-2:]) < cutoff


def save_rule(db, actor, p):
    from app.services.semi_inventory_setup import InventoryWriter, idempotent
    from app.services.semi_closing import bounds

    kind = RULE_KIND
    sig = ops.digest([kind, str(actor.id), p.model_dump(mode='json')])
    try:
        writer = InventoryWriter(db, actor)
        prior = idempotent(db, p.request_id, sig, kind)
        if prior is not None:
            return prior
        if p.expected_revision != ops.ledger_sequence(db, 'semi'):
            raise HTTPException(409, '核对或截账设置已变化，请刷新')
        month = p.effective_month
        bounds(month)
        day = writer.now.date().isoformat()
        if p.month != month:
            raise HTTPException(422, '核对月份与拟生效月份须一致')
        if month < day[:7]:
            raise HTTPException(409, '截账设置只能从尚未登记业务的当前或未来月份起生效')
        stock, entries = ops.projection(db, 'semi')
        first = cutoff_window(entries, day)
        if month < first:
            raise HTTPException(409, f'已有收发、锁账或截账规则，最早可从 {first} 起设置，不能覆盖原账')
        result = dict(
            effective_month=month,
            receipt_day=p.receipt_day,
            issue_day=p.issue_day,
            reason=p.reason,
            actor_name=actor.display_name,
            actor_id=str(actor.id),
            recorded_at=writer.now.isoformat(),
        )
        writer.append(stock, entries, kind, {'result': result}, day, p.request_id, sig)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
