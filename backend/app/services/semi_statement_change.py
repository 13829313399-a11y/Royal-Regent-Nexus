"""Correct a confirmed supplier statement before payment, in the attribution transaction."""

from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from app.schemas.semi_fees import FeeCommand, StatementLine
from app.services import semi_fee_statements as statements
from app.services import semi_fees as fees
from app.services import warehouse_operations as wh
from app.services.semi_inventory_ledger import locked_months, prevent_locked


def _conflict():
    return HTTPException(409, '原账单的范围、明细或确认状态已变化，请到加工厂账单复核整张原单')


def _money(value: Decimal) -> str:
    return format(value, '.2f')


def describe(entries, projected, original, new_amount, day):
    """Derive every figure from the current confirmed version, never a client amount."""
    statement_id = original.get('statement_check_id')
    confirmation_id = original.get('statement_confirm_id')
    checks, confirmed, revoked = statements.event_info(entries)
    check = checks.get(statement_id)
    confirmation = confirmed.get(statement_id)
    if not check or not confirmation or confirmation['id'] != confirmation_id or confirmation_id in revoked:
        raise HTTPException(409, '请先核实有效的整张对账单和付款状态，不能单独更改已确认费用')
    bill = fees.result(check)
    accepted = fees.result(confirmation)
    rows = bill['lines']
    by_id = {row['id']: row for row in projected}
    ids = {row['id'] for row in rows}
    payable = set(accepted['target_ids'])
    party = bill['processor_id']
    if (
        original['id'] not in payable
        or len(ids) != len(rows)
        or party != original['processor_id']
        or {row['id'] for row in rows if row['status'] in statements.PAYABLE_STATUSES} != payable
    ):
        raise _conflict()
    # The new version must cover exactly the same bill. Neither absorb later
    # deliveries nor undo a separate settlement of a previously disputed item.
    open_items = statements.scope_rows(entries, party, bill['date_from'], bill['date_to'])
    if {row['id'] for row in open_items} != ids - payable:
        raise _conflict()
    if day < max(confirmation['business_date'], statements.latest(entries, ids)):
        raise HTTPException(409, '更正日期不能早于原确认或后续费用核对')
    locks = locked_months(entries.values())
    prevent_locked(locks, day, check['business_date'], confirmation['business_date'])
    held_excess = resolved_excess = Decimal(0)
    for line in rows:
        current = by_id.get(line['id'])
        if not current:
            raise _conflict()
        # Resolving an overclaim does not undo the agreed portion. Preserve
        # the original supplier figures on each unaffected statement line.
        partial = line['status'] == 'EXCESS_DISPUTED'
        resolved = partial and not current.get('disputed')
        if (
            partial
            and not resolved
            and (
                current.get('held_excess') != line.get('held_excess')
                or current.get('agreed_amount') != line.get('agreed_amount')
                or current.get('dispute_reason') != line.get('reason')
            )
        ):
            raise _conflict()
        if line['id'] != original['id']:
            if resolved or line['status'] == 'EXCESS_RESOLVED':
                resolved_excess += Decimal(line.get('held_excess') or line['resolved_excess'])
            elif partial:
                held_excess += Decimal(line['held_excess'])
        if (
            current['reversed']
            or current['processor_id'] != party
            or current.get('statement_check_id') != statement_id
            or current.get('statement_confirm_id') != (confirmation_id if line['id'] in payable else '')
            or current.get('supplier_amount') != line['supplier_amount']
            or (not resolved and bool(current.get('disputed')) != line['disputed'])
            or any(line.get(k) != v for k, v in statements.fact(current).items())
        ):
            raise _conflict()
        prevent_locked(locks, current['business_date'])
    before = Decimal(accepted['confirmed_amount'])
    previous = Decimal(original['amount'])
    if before != sum(Decimal(by_id[key]['amount']) for key in payable):
        raise _conflict()
    difference = Decimal(new_amount) - previous
    supplied = Decimal(bill['supplier_total']) - Decimal(original['supplier_amount']) + Decimal(new_amount)
    if abs(supplied) > Decimal('1000000000'):
        raise HTTPException(409, '改后整张账单金额超出核对范围，请先核实实际账单')
    return {
        'statement_id': statement_id,
        'paper': bill['source_no'],
        'version': bill.get('statement_version', 1),
        'date_from': bill['date_from'],
        'date_to': bill['date_to'],
        'before': _money(before),
        'after': _money(before + difference),
        'unchanged': _money(before - previous),
        'count': len(rows),
        'held': len(ids - payable),
        **({'held_excess': _money(held_excess)} if held_excess else {}),
        **({'resolved_excess': _money(resolved_excess)} if resolved_excess else {}),
        'supplier_total': _money(supplied),
    }


def validate_request(review, request):
    replacement = review.get('replacement')
    if not replacement:
        if request.replace_statement_id or request.supplier_total:
            raise HTTPException(409, '原账单状态已变化，请重新核对')
        return
    if (
        replacement['statement_id'] != request.replace_statement_id
        or not request.supplier_total
        or statements.amount(request.supplier_total) != replacement['supplier_total']
    ):
        raise HTTPException(409, '已确认应付，须按当前整张账单与加工厂核对更正后总额')


def _apply(db, actor, entries, request, decision, action, **fields):
    # Use exactly the same scope, lock, price, supplier sum and dispute rules
    # as the statement desk. The caller owns the transaction and commits once.
    version = fields.pop('statement_version', None)
    settled = fields.pop('settled_overclaims', {})
    check = FeeCommand(
        factory_id=wh.FACTORY,
        request_id=uuid4(),
        expected_revision=wh.ledger_sequence(db, 'semi'),
        action=action,
        business_date=decision.business_date,
        reason=decision.reason,
        **fields,
    )
    day = decision.business_date.isoformat()
    data = statements.prepare(entries, check, day)
    # No public request may mark a difference resolved. Only the previously
    # confirmed, unchanged line and its existing resolution qualify here.
    if settled:
        by_id = {line['id']: line for line in data['lines']}
        for identifier, excess in settled.items():
            line = by_id.get(identifier)
            if (
                not line
                or line['status'] != 'DIFFERENCE'
                or Decimal(excess) <= 0
                or Decimal(line['supplier_amount']) - Decimal(line['amount']) != Decimal(excess)
            ):
                raise _conflict()
            line.update(status='EXCESS_RESOLVED', resolved_excess=excess)
    data['attribution_request_id'] = request['id']
    if version:
        data.update(
            statement_version=version, replaces_statement_id=request['data']['replacement']['statement_id']
        )
    row = fees.append(db, actor, 'SEMI_FEE_' + action, day, check.request_id, wh.digest(data), data)
    entries[row['id']] = row
    return row


def revoke(db, actor, entries, request, decision):
    replacement = request['data'].get('replacement')
    if not replacement:
        if decision.unsettled_unpaid or decision.finance_basis:
            raise HTTPException(409, '本申请没有已确认账单，不能附带撤销应付')
        return
    if not decision.unsettled_unpaid or not decision.finance_basis:
        raise HTTPException(422, '请向财务核实原单未付款、未结账，记录核实依据后再办理')
    confirmation = statements.event_info(entries)[1][replacement['statement_id']]
    _apply(
        db,
        actor,
        entries,
        request,
        decision,
        'STATEMENT_REVOKE',
        target_id=confirmation['id'],
        unsettled_unpaid=True,
        source_no=decision.finance_basis,
    )


def reconfirm(db, actor, entries, request, decision, review):
    replacement = review.get('replacement')
    if not replacement:
        return
    original = fees.result(entries[replacement['statement_id']])
    current = {r['id']: r for r in fees.projected(entries)}
    lines = []
    settled = {}
    for row in original['lines']:
        identifier = row['id']
        changed = identifier == review['original_id']
        if identifier not in current:
            raise _conflict()
        closed = not changed and (
            row['status'] == 'EXCESS_RESOLVED'
            or (row['status'] == 'EXCESS_DISPUTED' and not current[identifier]['disputed'])
        )
        if closed:
            settled[identifier] = row.get('resolved_excess') or row['held_excess']
        lines.append(
            StatementLine(
                id=identifier,
                disputed=bool(row['disputed'] and not changed and not closed),
                reason=row['reason'] if not changed else '',
                supplier_amount=review['new_amount'] if changed else row['supplier_amount'],
                agreed_amount=row.get('agreed_amount') if not changed and not closed else None,
            )
        )
    version = replacement['version'] + 1
    checked = _apply(
        db,
        actor,
        entries,
        request,
        decision,
        'STATEMENT_CHECK',
        processor_id=original['processor_id'],
        source_no=original['source_no'],
        date_from=original['date_from'],
        date_to=original['date_to'],
        supplier_total=replacement['supplier_total'],
        statement_lines=lines,
        settled_overclaims=settled,
        statement_version=version,
    )
    confirmed = _apply(
        db,
        actor,
        entries,
        request,
        decision,
        'STATEMENT_CONFIRM',
        target_id=checked['id'],
        statement_version=version,
    )
    result = fees.result(confirmed)
    accepted = {r['id'] for r in original['lines'] if r['status'] in statements.PAYABLE_STATUSES}
    if set(result['target_ids']) != accepted or result['confirmed_amount'] != replacement['after']:
        raise _conflict()
