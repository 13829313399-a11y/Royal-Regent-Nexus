"""Fabric review commands run the original warehouse transaction under the approval lock."""
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.models.warehouse_operations import WarehouseOperation
from app.schemas.fabric_approvals import PriceChange, ReviewedPurchaseLink, StatusChange
from app.schemas.fabric_inventory_setup import CountAction
from app.schemas.fabric_receiving import ReceiptMetadataRequest, ReverseReceiptRequest
from app.schemas.fabric_subcontract import Action
from app.schemas.material_handover import ReceiptPurchaseLinkInput
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import fabric_authorization as access, fabric_roll_issues as rolls
from app.services import fabric_inventory_setup as counts, fabric_receipt_corrections as receipts
from app.services import fabric_receipt_metadata as metadata, fabric_stock_policy as policies
from app.services import fabric_subcontract as subcontract, warehouse_operations as wh
from app.services.transaction_lock import lock_transaction


GENERIC = 'FABRIC_REVIEW'
TYPES = ('ROLL_ISSUE', 'CORRECTION', 'STOCKTAKE', 'SUBCONTRACT_LOSS', 'VALUATION', 'STATUS')
SCHEMAS = {'MOVEMENT': WarehouseDocumentRequest, 'RECEIPT': ReverseReceiptRequest, 'SUBCONTRACT': Action,
           'COUNT': CountAction, 'METADATA': ReceiptMetadataRequest, 'PRICE': PriceChange, 'STATUS': StatusChange,
           'PURCHASE_LINK': ReviewedPurchaseLink}
CATEGORY = {'MOVEMENT': 'CORRECTION', 'RECEIPT': 'CORRECTION', 'SUBCONTRACT': 'CORRECTION',
            'COUNT': 'STOCKTAKE', 'METADATA': 'VALUATION', 'PRICE': 'VALUATION', 'STATUS': 'STATUS', 'PURCHASE_LINK': 'VALUATION'}


def lock_for(db, source):
    if source in ('MOVEMENT', 'RECEIPT', 'SUBCONTRACT', 'STATUS'):
        lock_transaction(db, 'cutting-master', wh.FACTORY)
    return wh.procurement.lock_factory(db)


def validate_command(source, target, supplied):
    try:
        command = SCHEMAS[source].model_validate(supplied)
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_url=False, include_context=False, include_input=False)) from None
    if (source == 'MOVEMENT' and (command.kind != 'CORRECTION' or command.original_id != target)
            or source == 'SUBCONTRACT' and command.kind != 'VOID'
            or source == 'COUNT' and command.action != 'POST'
            or source == 'METADATA' and target != (command.batch_id or command.receipt_id)):
        raise HTTPException(422, '请选择该原单适用的审批动作')
    if source not in ('COUNT', 'PURCHASE_LINK') and not command.reason:
        raise HTTPException(422, '请填写办理原因')
    return command


def execute(db, actor, state, source, target, command, stock, entries, approval_id=''):
    if source in ('PRICE', 'STATUS'):
        if command.expected_revision != rolls.revision(entries):
            raise HTTPException(409, '库存已变化，请重新核对批次资料')
        facts = policies.event_facts(db, stock, target, command, entries)
        from app.services import fabric_periods
        candidate = dict(kind=policies.KIND, data=facts, business_date=command.business_date.isoformat())
        facts['accounting_month'] = fabric_periods.assign(fabric_periods.load(db), candidate, stock, entries, writing=True)
        facts['approval_id'] = approval_id
        return rolls.append(db, actor, state, entries, policies.KIND, command.request_id,
                            wh.digest([actor.id, target, command.model_dump(mode='json')]), facts,
                            business_date=command.business_date)
    if source == 'MOVEMENT':
        return wh.post(db, actor, 'fabric', command, _state=state, _commit=False, _rollback=False)
    if source == 'RECEIPT':
        return receipts.reverse(db, actor, target, command, state=state)
    if source == 'SUBCONTRACT':
        return subcontract.execute(db, actor, command, target, state=state)
    if source == 'COUNT':
        return counts.act_count(db, actor, target, command, state=state, approval_id=approval_id)
    if source == 'PURCHASE_LINK':
        from app.services.material_handover_purchase_review import link_purchase
        payload = ReceiptPurchaseLinkInput.model_validate(command.model_dump(exclude={'review_reason'}))
        return link_purchase(db, actor, target, payload, state=state)
    return metadata.correct(db, actor, command, state=state)


def stock_fields(stock, identifier):
    batch = stock[identifier]
    return {**{key: batch.get(key, '') for key in ('id', 'item_code', 'item_name', 'quantity', 'unit', 'customer_name',
                                                  'production_no', 'location', 'lot', 'roll_no', 'quality_status')},
            'inventory_status': policies.inventory_status(batch), 'valuation': policies.valuation_for(stock, batch)}


def impact(before, after, entries, updated, source, target, outcome):
    fields = ('quantity', 'location_id', 'lot', 'roll_no', 'customer_name', 'valuation_override',
              'subcontract_attribution', 'inventory_status', 'shared_ownership', 'last_business_date', 'pricing',
              'valuation_segments', 'receipt_origin')
    scope = {key for key in before.keys() & after.keys() if any(before[key].get(field) != after[key].get(field) for field in fields)}
    if source in ('PRICE', 'STATUS'):
        scope.add(target)
    changes = [{'before': stock_fields(before, key), 'after': stock_fields(after, key)} for key in sorted(scope)]
    if source == 'PURCHASE_LINK':
        for change in changes:
            identifier = change['before']['id']
            batch = before[identifier]
            origin = before[batch.get('order_root_batch_id') or batch['original_batch_id']]
            stored_price = origin.get('receipt_origin', {}).get('pricing') or origin.get('pricing', {})
            history = batch.get('stock_policy_history', [])
            change['before']['frozen_price'] = bool(batch.get('valuation_override') or stored_price.get('price_basis')
                or any(event.get('shared_ownership') for event in history))
    data = outcome.get('data', {})
    dependencies = []
    if source == 'COUNT':
        dependencies = [{'batch_id': row['batch_id'], 'book': row['snapshot']['quantity'], 'actual': row['actual'],
                         'difference': row['difference'], 'reason': row['reason']} for row in outcome['lines']]
    elif source == 'METADATA':
        dependencies = outcome.get('changes', [])
    elif source in ('MOVEMENT', 'RECEIPT'):
        original = entries.get(data.get('original_id', ''), {})
        dependencies = [{key: original.get('data', {}).get(key, '') for key in
                         ('source_no', 'batch_id', 'original_id', 'item_name', 'quantity', 'unit')}]
    elif source == 'SUBCONTRACT':
        dependencies = [dict(record_id=outcome.get('target_id'), stage=outcome.get('kind'), quantity=outcome.get('quantity'),
                             unit=outcome.get('unit'))]
    elif source == 'PURCHASE_LINK':
        dependencies = [{'source_no': outcome['purchase_order_no'], 'quantity': outcome['quantity'], 'unit': outcome['unit']}]
        protected = {row.get('order_root_batch_id') or row['original_batch_id'] for row in before.values() if any(
            event.get('shared_ownership') or event['action'] == 'PRICE' for event in row.get('stock_policy_history', []))}
        for identifier in outcome['operation_ids']:
            original = entries.get(identifier, {}).get('data', {})
            linked = updated.get(identifier, {}).get('data', {})
            fields = ('customer_name', 'amount', 'unit_price', 'currency', 'price_unit', 'price_basis')
            old = {field: original.get(field) for field in fields}
            new = {field: linked.get(field) for field in fields}
            if old != new:
                dependencies.append(dict(batch_id=identifier, before=old, after=new, frozen_scope=identifier in protected))
    return dict(changes=changes, dependencies=dependencies, accounting=data.get('account_entries', []),
                production=data.get('production'), authorizer=data.get('approval_authorizer', ''),
                authorization_basis=data.get('approval_basis', ''))


def run_effect(db, actor, state, source, target, command, before, entries, approval_id=''):
    outcome = execute(db, actor, state, source, target, command, before, entries, approval_id)
    db.flush()
    after, updated = wh.projection(db, 'fabric')
    made = [key for key in updated if key not in entries]
    if source == 'PURCHASE_LINK' and not made and before != after:
        from app.models.material_handover import HandoverEvent
        from app.services.material_handover_procurement import PURCHASE_LINK_KIND
        linked = db.scalar(select(HandoverEvent.id).where(HandoverEvent.factory_id == wh.FACTORY,
            HandoverEvent.kind == PURCHASE_LINK_KIND, HandoverEvent.request_id == str(command.request_id)))
        if linked:
            made = [linked]
    return outcome, impact(before, after, entries, updated, source, target, outcome), updated, made


def direct_audit(db, actor, state, entries, request_id, signature, body, outcome, effects, *, identifier=None, **decision):
    proposal = rolls.append(db, actor, state, entries, rolls.APPROVAL, uuid5(UUID(str(request_id)), 'direct-review'),
                            signature, {**body, 'direct': True, 'submitted_actor_id': actor.id}, identifier)
    entries[proposal['id']] = proposal
    mark_decision(db, actor, state, entries, proposal['id'], request_id, 'APPROVED',
                  body.get('reason', ''), outcome=outcome, effect_ids=effects, **decision)
    return proposal['id']


def mark_decision(db, actor, state, entries, approval_id, request_id, status, reason, **facts):
    row = rolls.append(db, actor, state, entries, rolls.DECISION, uuid5(UUID(str(request_id)), 'fabric-review-decision'),
                       wh.digest([approval_id, status, actor.id, reason, facts]),
                       {**facts, 'approval_id': approval_id, 'status': status, 'reason': reason, 'reviewer_id': actor.id})
    entries[row['id']] = row
    return row


def pending_same(entries, source, target):
    decided = {row['data']['approval_id'] for row in entries.values() if row['kind'] == rolls.DECISION}
    return any(row['kind'] == rolls.APPROVAL and row['id'] not in decided
               and row['data'].get('approval_type') == GENERIC
               and (row['data']['source'], row['data']['target_id']) == (source, target) for row in entries.values())


def purchase_value_changes(details):
    changed = set()
    for change in (*details['changes'], *details['dependencies']):
        old, new = change.get('before'), change.get('after')
        if not old or not new:
            continue
        if policies.shared(new['customer_name']) and not policies.shared(old['customer_name']):
            raise HTTPException(422, '已有库存须先从库存详情办理转共用，再补关联采购')
        if old['customer_name'] and old['customer_name'] != new['customer_name']:
            changed.add('客户归属')
        if old.get('frozen_price') and old['valuation'] != new['valuation']:
            changed.add('库存计价（含计价量和免费量）')
        if old.get('price_basis') or change.get('frozen_scope'):
            for key, label in (('amount', '金额'), ('unit_price', '单价'), ('currency', '币种'), ('price_unit', '计价单位')):
                if old[key] != new[key]:
                    changed.add(label)
    return sorted(changed)


def purchase_changes_existing_value(details):
    return bool(purchase_value_changes(details))


def preview_purchase_link(db, actor, target, command):
    # Use the same provisional projection as submission, without an approval or a commit.
    try:
        wh.ensure_schema(db)
        state = lock_for(db, 'PURCHASE_LINK')
        if not access.can_operate(actor):
            raise HTTPException(403, '无布料仓提审或直接过账权限')
        before, entries = wh.projection(db, 'fabric')
        if pending_same(entries, 'PURCHASE_LINK', target):
            raise HTTPException(409, '原单已有待审申请，请从审批记录核对')
        trial = command.model_copy(update={'request_id': uuid4()})
        _, details, _, _ = run_effect(db, actor, state, 'PURCHASE_LINK', target, trial, before, entries)
        changes = purchase_value_changes(details)
        return dict(needs_review=bool(changes) and not access.can_correct(actor), changes=changes)
    finally:
        db.rollback()


def post(db, actor, source, target, command, *, submit, conditional_link=False, auto_count=False):
    wh.ensure_schema(db)
    approved_command = command.model_dump(mode='json')
    if approved_command.get('impairment_unit_price') is None:
        approved_command.pop('impairment_unit_price', None)
    signature = wh.digest([GENERIC, actor.id, source, target, approved_command, submit])
    if auto_count:
        if source != 'COUNT' or not submit or command.action != 'POST':
            raise HTTPException(422, '请选择盘点提交')
        signature = wh.digest(['AUTO_COUNT', signature])
    try:
        state = lock_for(db, source)
        if not (access.can_operate(actor) if submit or conditional_link else access.can_correct(actor)):
            raise HTTPException(403, '无布料仓提审或直接过账权限')
        before, entries = wh.projection(db, 'fabric')
        key = command.request_id if submit else uuid5(command.request_id, 'direct-review')
        if old := rolls.by_request(db, key):
            if old.kind != rolls.APPROVAL or old.request_hash != signature:
                raise HTTPException(409, '请求编号已用于其他操作，请核对原申请')
            decision = rolls.decision_for(entries, old.id)
            result = {'approval_id': old.id, 'status': decision['data']['status'] if decision else 'PENDING'}
            db.rollback()
            return result if submit else decision['data']['outcome']
        if pending_same(entries, source, target):
            raise HTTPException(409, '原单已有待审申请，请从审批记录核对')
        reason = ((getattr(command, 'review_reason', '') or command.difference_reason or '核对原实收并补关联采购') if source == 'PURCHASE_LINK'
                  else command.reason or '核对盘点实物差异')
        body = dict(approval_type=GENERIC, category=CATEGORY[source], source=source, target_id=target, reason=reason,
                    submitted_actor_id=actor.id, command=approved_command)
        if source == 'PURCHASE_LINK':
            from app.services.fabric_manual_receipts import receipt_group
            body['origin_receipt_id'] = receipt_group(db, target) or target
        if submit:
            trial = db.begin_nested()
            test_command = command
            if auto_count:
                test_command = command.model_copy(update={'request_id': uuid5(command.request_id, 'auto-count-effect')})
            effect, details, updated, made = run_effect(db, actor, state, source, target, test_command, before, entries)
            if source == 'PURCHASE_LINK':
                purchase_changes_existing_value(details)
            if source == 'COUNT':
                assessment = effect['assessment']
                body.update(fixed_count=True, assessment=assessment)
                if auto_count and not assessment['triggers']:
                    trial.commit()
                    row = rolls.append(db, actor, state, updated, rolls.APPROVAL, command.request_id, signature,
                                       {**body, 'direct': True, 'impact': details})
                    updated[row['id']] = row
                    mark_decision(db, actor, state, updated, row['id'], command.request_id, 'APPROVED',
                                  '盘点直接入账', outcome=effect, effect_ids=made)
                    db.commit()
                    return {'approval_id': row['id'], 'status': 'APPROVED'}
            trial.rollback()
            row = rolls.append(db, actor, state, entries, rolls.APPROVAL, command.request_id, signature, {**body, 'impact': details})
            db.commit()
            return {'approval_id': row['id'], 'status': 'PENDING'}
        identifier = 'FA-' + uuid5(command.request_id, 'direct-fabric').hex[:20]
        effect, details, updated, made = run_effect(db, actor, state, source, target, command, before, entries, identifier)
        if source == 'COUNT' and effect['assessment']['triggers']:
            raise HTTPException(409, '盘差须送审，请从盘点原单确认提交')
        link_changes_value = source == 'PURCHASE_LINK' and purchase_changes_existing_value(details)
        needs_audit = not conditional_link or link_changes_value
        if needs_audit and not access.can_correct(actor):
            raise HTTPException(403, '原入库客户或计价将变化，请提交补关联审批')
        if made and needs_audit:
            direct_audit(db, actor, state, updated, command.request_id, signature, {**body, 'impact': details}, effect, made,
                         identifier=identifier)
        db.commit()
        return effect
    except Exception:
        db.rollback()
        raise


def read_proposal(db, identifier):
    row = db.get(WarehouseOperation, identifier)
    if not row or (row.kind, row.factory_id, row.warehouse) != (rolls.APPROVAL, wh.FACTORY, 'fabric'):
        raise HTTPException(404, '找不到本仓审批')
    return row, wh.entry_data(row)['data']


def decide(db, actor, identifier, payload):
    row, proposal = read_proposal(db, identifier)
    kind = proposal.get('approval_type', 'ROLL_ISSUE')
    if kind == 'ROLL_ISSUE':
        return rolls.decide(db, actor, identifier, payload)
    if kind == subcontract.LOSS_APPROVAL:
        return subcontract.approve_loss(db, actor, proposal['order_id'], identifier, payload)
    if kind != GENERIC:
        raise HTTPException(404, '找不到本仓审批')
    try:
        state = lock_for(db, proposal['source'])
        reviewer = rolls.current_actor(db, actor.id)
        if not reviewer or not access.can_correct(reviewer):
            raise HTTPException(403, '无本仓高危单据审批权限')
        before, entries = wh.projection(db, 'fabric')
        if decided := rolls.prior_decision(db, entries, identifier, reviewer):
            db.rollback()
            return {'approval_id': identifier, **decided['data']}
        if payload.decision == 'RETURN' and not payload.reason:
            raise HTTPException(422, '请填写退回原因')
        status, note, result, made = 'RETURNED', payload.reason, None, []
        if payload.decision == 'APPROVE':
            submitter = rolls.current_actor(db, proposal['submitted_actor_id'])
            if not submitter or not access.can_operate(submitter):
                status, note = 'INVALIDATED', '提审人的收发权限已变化，请重新提交'
            else:
                source, target = proposal['source'], proposal['target_id']
                frozen = proposal['command']
                expected = frozen['expected_revision'] if source in ('COUNT', 'PURCHASE_LINK') else rolls.revision(entries)
                command = validate_command(source, target, {**frozen, 'expected_revision': expected,
                    'request_id': uuid5(UUID(row.request_id), 'fabric-review-effect')})
                try:
                    from app.services.fabric_reasons import submitted_catalog
                    with db.begin_nested(), submitted_catalog(db, proposal):
                        effect, impact_now, updated, affected = run_effect(db, reviewer, state, source, target, command,
                                                                           before, entries, identifier)
                        if source == 'PURCHASE_LINK':
                            purchase_changes_existing_value(impact_now)
                        # A fixed count keeps the submitted difference. The count engine
                        # checks batch identity, intervening events, date and nonnegative stock.
                        if source == 'COUNT' and proposal.get('fixed_count'):
                            if impact_now['dependencies'] != proposal['impact']['dependencies']:
                                raise HTTPException(409, '盘点依据已变化，请重新核对')
                        elif impact_now != proposal['impact']:
                            raise HTTPException(409, '原批、金额或上下游状态已变化，请返回原单重新核对')
                    status, result, entries, made = 'APPROVED', effect, updated, affected
                except HTTPException as failure:
                    if failure.status_code not in (404, 409, 422):
                        raise
                    status, note = 'INVALIDATED', failure.detail
        posted = mark_decision(db, reviewer, state, entries, identifier, row.request_id, status, note,
                               effect_ids=made, outcome=result)
        if proposal['source'] == 'COUNT' and status != 'APPROVED':
            counts.restore_returned(db, reviewer, state, before, entries, identifier, posted, row.request_id)
        db.commit()
        return posted['data']
    except Exception:
        db.rollback()
        raise


def item(row, decision):
    body = row['data']
    kind = body.get('approval_type', 'ROLL_ISSUE')
    outcome = decision['data'] if decision else {}
    records = outcome.get('effect_ids') or outcome.get('document_ids') or ([outcome['closure_id']] if outcome.get('closure_id') else [])
    if kind == 'ROLL_ISSUE':
        source, target, record = 'REQUEST', next(iter(body['request_ids']), row['id']), ''
        reason = body['command']['reason']
        deltas = [{**roll, 'after_quantity': wh.text(wh.decimal(roll['previously_issued']) + wh.decimal(roll['planned_quantity']))}
                  for roll in body['excesses'].values()]
        audit = {'requests': deltas, 'rolls': [
            {**body['snapshot']['batches'][pick['batch_id']], 'id': pick['batch_id'], 'picked': pick['quantity']}
            for pick in body['picks']]}
    elif kind == subcontract.LOSS_APPROVAL:
        source, target, record = 'SUBCONTRACT', body['order_id'], outcome.get('closure_id', '')
        reason = body['proposed']['reason']
        audit = {'shortfalls': body['proposed']['shortfalls'], 'raw_loss': body['proposed']['raw_loss'],
                 'rework_loss': body['proposed']['rework_loss']}
    else:
        source, target = body['source'], body['target_id']
        record = body['command'].get('target_id', '') if source == 'SUBCONTRACT' else ''
        if source == 'METADATA' and not body['command'].get('batch_id'):
            record = 'receipt'
        if source == 'PURCHASE_LINK':
            record = body.get('origin_receipt_id', target)
        reason, audit = body['reason'], body['impact']
    return dict(id=row['id'], factory_id=wh.FACTORY, status=outcome.get('status', 'PENDING'),
        category=body.get('category', kind), source=source, target_id=target, record_id=record,
        reason=reason, business_date=body['command'].get('business_date') or row['business_date'],
        submitted_at=row['occurred_at'], submitted_by=row['actor_name'], direct=bool(body.get('direct')),
        decided_by=decision['actor_name'] if decision else '', decided_at=decision['occurred_at'] if decision else '',
        decision_note=outcome.get('reason', ''), effect_ids=records, impact=audit)


def count_summary(body, note):
    lines = body['impact'].get('dependencies', [])
    differences = [line for line in lines if line.get('difference') and wh.decimal(line['difference'])]
    assessment = body.get('assessment') or {}
    summary = dict(note=note, line_count=len(lines), difference_count=len(differences),
                   amount_cny=assessment.get('amount_cny'), triggers=assessment.get('triggers', []))
    if differences:
        line = differences[0]
        batch = next((change['before'] for change in body['impact']['changes']
                      if change['before']['id'] == line['batch_id']), {})
        book, delta = wh.decimal(line['book']), wh.decimal(line['difference'])
        summary.update(book=line['book'], actual=line['actual'], difference=line['difference'],
                       unit=batch.get('unit', ''), item_name=batch.get('item_name', ''),
                       percent=wh.text(abs(delta) * 100 / book) if book else None)
    return summary


def board(db, actor, mode):
    wh.ensure_schema(db)
    query = select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind.in_((rolls.APPROVAL, rolls.DECISION))
    ).order_by(WarehouseOperation.sequence.desc())
    rows = [wh.entry_data(row) for row in db.scalars(query)]
    decisions = {row['data']['approval_id']: row for row in rows if row['kind'] == rolls.DECISION}
    opened = [row for row in rows if row['kind'] == rolls.APPROVAL]
    review = access.can_review(actor)
    own = access.can_operate(actor)
    pending = sum(row['id'] not in decisions for row in opened) if review else 0
    visible = [item(row, decisions.get(row['id'])) for row in opened if mode == 'review'
               or mode == 'audit' and decisions.get(row['id'], {}).get('data', {}).get('status') == 'APPROVED'
               or mode == 'mine' and row['data']['submitted_actor_id'] == actor.id]
    # The draft stores the original note, while the approval freezes the actuals and line reasons.
    count_ids = {item['target_id'] for item in visible if item['source'] == 'COUNT'}
    if count_ids:
        drafts = select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind == 'STOCKTAKE_DRAFT',
            WarehouseOperation.id.in_(count_ids))
        notes = {row.id: wh.entry_data(row)['data']['result'].get('reason', '') for row in db.scalars(drafts)}
        proposals = {row['id']: row['data'] for row in opened}
        for record in visible:
            if record['source'] == 'COUNT':
                record['count_summary'] = count_summary(proposals[record['id']], notes.get(record['target_id'], ''))
    return {'can_review': review, 'can_submit': own, 'pending': pending, 'items': visible}
