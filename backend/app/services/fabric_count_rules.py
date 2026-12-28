"""Huakang C count rules. Use the same quantities and cost segments as the ledger."""
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select

from app.models.auth import AuthUser
from app.services import fabric_authorization as access, fabric_roll_issues as rolls
from app.services import fabric_customer_inventory as values, warehouse_operations as ops


def assess(stock, lines):
    amount = Decimal(0)
    reasons = set()
    different = False
    for line in lines:
        batch = stock[line['batch_id']]
        book = Decimal(line['snapshot']['quantity'])
        delta = abs(Decimal(line['actual']) - book)
        if not delta:
            continue
        different = True
        if not line['reason']:
            raise HTTPException(422, '盘盈或盘亏须逐行填写差异原因')
        if not book:
            reasons.add('零账面盘盈')
        elif delta >= book * Decimal('0.05'):
            reasons.add('单批差异达到 5%')
        root = stock[batch.get('order_root_batch_id') or batch['original_batch_id']]
        pricing = values.cost_basis(batch, root)
        status, price, _, _, currency, _ = values.cost_position(
            pricing, batch['unit'], book, batch.get('valuation_segments'))
        if batch.get('subcontract_attribution'):
            reasons.add('委外成本分摊须复核')
        elif status != 'VALUED' or price is None:
            reasons.add('成本缺失或计价单位不符')
        elif currency != 'CNY':
            reasons.add('非人民币计价或币种未确定')
        else:
            # Paid stock is consumed before free stock. A gain on a mixed roll
            # follows the free segment, matching apply_inventory_entry.
            segments = batch.get('valuation_segments')
            if segments:
                if Decimal(line['actual']) < book:
                    delta = min(delta, Decimal(segments['priced_quantity']))
                elif Decimal(segments['free_quantity']):
                    delta = Decimal(0)
            amount += delta * price
    if amount >= 500:
        reasons.add('差异绝对金额合计达到 500 元')
    return dict(amount_cny=ops.text(amount), triggers=sorted(reasons), has_difference=different)


def handover(db, actor, document, username):
    if not access.can_correct(actor):
        raise HTTPException(403, '仅主管可接管或转交盘点草稿')
    user = db.scalar(select(AuthUser).where(AuthUser.username == username, AuthUser.status == 'active'))
    target = rolls.current_actor(db, user.id) if user else None
    if not target or not access.can_operate(target):
        raise HTTPException(422, '请填写有效且有本仓操作权限的账号')
    if target.id == document.get('owner_id', document['created_by']):
        raise HTTPException(422, '该账号已负责本单')
    old = document.get('owner_name', document['actor_name'])
    document.update(owner_id=target.id, owner_name=target.display_name)
    return f"{old} → {target.display_name}（{target.username}）"


def count_proposals(entries):
    decisions = {e['data']['approval_id']: e for e in entries.values() if e['kind'] == rolls.DECISION}
    return {e['data']['target_id']: (e, decisions.get(e['id'])) for e in entries.values()
            if e['kind'] == rolls.APPROVAL and e['data'].get('source') == 'COUNT'}


def apply_submission(document, proposal, decision):
    if not proposal or proposal['data'].get('direct') or any(
            e.get('approval_id') == proposal['id'] for e in document['events']):
        return
    data = proposal['data']
    command = data['command']
    document['approval_id'] = proposal['id']
    document['events'].append(dict(action='SUBMIT', approval_id=proposal['id'], actor_name=proposal['actor_name'],
                                   at=proposal['occurred_at'], reason=''))
    if decision:
        result = decision['data']
        document['events'].append(dict(action=result['status'], actor_name=decision['actor_name'],
                                       at=decision['occurred_at'], reason=str(result.get('reason') or '')))
        if result['status'] != 'APPROVED':
            document['return_note'] = str(result.get('reason') or '')
    if document['status'] != 'DRAFT' or command['expected_revision'] != document['revision']:
        return
    document['submitted_date'] = command['business_date']
    document['assessment'] = data.get('assessment')
    if not decision:
        document.pop('return_note', None)
        document['status'] = 'PENDING'
    supplied = {row['batch_id']: row for row in command['lines']}
    for line in document['lines']:
        row = supplied[line['batch_id']]
        line.update(actual=row['actual'], reason=row['reason'])


def ordinary_movements(document, stock, entries, approval_id, changed):
    """Permit only explained intervening issues and ordinary returns to separate stock."""
    approval = entries.get(approval_id)
    if not approval or not approval['data'].get('fixed_count') or document.get('count_scope') != 'BATCHES_V1':
        return False
    selected = set(changed)
    expected = {line['batch_id']: Decimal(line['snapshot']['quantity']) for line in document['lines']}
    touched = set()
    for e in entries.values():
        if e['sequence'] <= approval['sequence'] or e['kind'] == 'COMMAND_ABANDONED':
            continue
        body = e['data']
        key = body.get('batch_id')
        if e['kind'] in ('RETURN', 'CORRECTION'):
            key = entries.get(body.get('original_id'), {}).get('data', {}).get('batch_id') or key
        if key not in selected:
            continue
        if e['kind'] == 'ISSUE' and not e.get('reversed'):
            expected[key] -= Decimal(body['quantity'])
        elif e['kind'] != 'RETURN' or e.get('reversed'):
            return False
        touched.add(key)
    if touched != selected:
        return False
    variable = {'quantity', 'last_business_date', 'outbound_quantity', 'valuation_segments'}
    for line in document['lines']:
        key = line['batch_id']
        if key not in selected:
            continue
        old, new = line['snapshot'], stock.get(key, {})
        if not new or Decimal(new['quantity']) != expected[key]:
            return False
        if any(old.get(k) != new.get(k) for k in (old.keys() | new.keys()) - variable):
            return False
    return True
