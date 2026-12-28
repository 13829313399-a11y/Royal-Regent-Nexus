"""Append-only warehouse assessment for a financially sensitive late receipt.
No payment, fee, compensation, stock, or signed archive mutation.
"""

from typing import Literal
from pydantic import Field
from fastapi import HTTPException
from app.services import warehouse_operations as wh, semi_receipt_flow as flow

KIND = 'F3_LATE_REVIEW'


class Review(flow.Command):
    original_id: str
    outcome: Literal['REVIEWED', 'FINANCE_PENDING']
    evidence: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


def basis(entries, task_id):
    from app.services import semi_fees, semi_damage

    rows = [
        x
        for x in semi_fees.projected(entries)
        if x['task_id'] == task_id
        and not x['reversed']
        and x['kind'] not in {'REVERSAL', 'DEDUCTION_REVERSAL'}
    ]
    return {
        'confirmed': any(x['confirmed'] for x in rows),
        'deduction': any(x['kind'] == 'DEDUCTION' for x in rows),
        'other_compensation': any(
            r['task_id'] == task_id and r['status'] in ('DIRECT_PAYMENT', 'REPLACEMENT')
            for r in semi_damage.incidents(entries)
        ),
        'disputed': any(x['disputed'] for x in rows),
        'unconfirmed': any(not x['confirmed'] and x['kind'] != 'DEDUCTION' for x in rows),
        'unpriced': any(x['amount'] is None for x in rows),
    }


def initial(entries, task_id):
    b = basis(entries, task_id)
    pending = b['confirmed'] or b['deduction'] or b['other_compensation']
    return {
        'fee_review_pending': pending,
        'late_review_status': 'PENDING' if pending else 'NOT_REQUIRED',
        'late_review_basis': b,
    }


def target(entries, id):
    return wh.original_for(entries, id, {'PROCESS_LATE_RETURN'})


def read(db, id):
    _, entries = wh.projection(db, 'semi')
    r = entries.get(id)
    if not r or r['kind'] != 'PROCESS_LATE_RETURN':
        raise HTTPException(404, '原实际补回凭证不存在')
    d = r['data']
    return {
        'revision': wh.ledger_sequence(db, 'semi'),
        'receipt_id': id,
        'task_id': d['task_id'],
        'source_no': d['source_no'],
        'source_line': d.get('source_line', ''),
        'business_date': r['business_date'],
        'quantity': d['quantity'],
        'unit': d['unit'],
        'reversed': bool(r.get('reversed')),
        'status': d.get('late_review_status', 'NOT_REQUIRED'),
        'basis': d.get('late_review_basis', {}),
        'current_basis': basis(entries, d['task_id']),
        'review': d.get('late_review'),
    }


def review(db, actor, p):
    try:
        wh.ensure_schema(db, 'semi')
        wh.lock_warehouse(db, 'semi')
        sig, old = flow.read_request(db, actor, p, KIND)
        if old:
            return old
        stock, entries = wh.projection(db, 'semi')
        r = target(entries, p.original_id)
        d = r['data']
        day = p.business_date.isoformat()
        if day < r['business_date']:
            raise HTTPException(422, '复核日期不得早于实际补回')
        if d.get('late_review_status') != 'PENDING':
            raise HTTPException(409, '本补回无需复核、已复核或已交财务；不得重复结项')
        # No quantity or money mutation, even when original period is signed.
        # A finance handoff is durable and cannot be closed by a warehouse user.
        data = {
            'original_id': r['id'],
            'task_id': d['task_id'],
            'source_no': d['source_no'],
            'source_line': d.get('source_line', ''),
            'outcome': p.outcome,
            'evidence': p.evidence,
            'reason': p.reason,
            'before_status': 'PENDING',
            'current_basis': basis(entries, d['task_id']),
        }
        e = flow.append(db, actor, KIND, day, p.request_id, sig, data, stock, entries)
        db.commit()
        return e
    except Exception:
        db.rollback()
        raise


def apply(entries, row):
    if row['kind'] != KIND:
        return False
    d = row['data']
    r = target(entries, d['original_id'])
    r['data'].update(
        late_review_status=d['outcome'],
        fee_review_pending=d['outcome'] == 'FINANCE_PENDING',
        late_review={
            'id': row['id'],
            'outcome': d['outcome'],
            'evidence': d['evidence'],
            'reason': d['reason'],
            'actor': row['actor_name'],
            'day': row['business_date'],
            'occurred_at': row['occurred_at'],
        },
    )
    entries[row['id']] = row
    return True
