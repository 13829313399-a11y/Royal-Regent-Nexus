"""Freeze over-issue proposals on the existing append-only warehouse ledger."""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.auth import AuthUser
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import cutting_materials, fabric_rolls
from app.services import warehouse_operations as wh
from app.services.auth import build_auth_context, can
from app.services.fabric_authorization import can_operate, can_review as can_approve

APPROVAL = 'FABRIC_ISSUE_APPROVAL'
DECISION = 'FABRIC_ISSUE_DECISION'
DEPARTMENT = 'pmc-warehouse'
FROZEN_BATCH_FIELDS = ('item_code', 'unit', 'quantity', 'quality_status', 'location_id', 'location', 'lot', 'roll_no',
                       'original_batch_id', 'received_on', 'last_business_date', 'valuation_segments', 'physical_roll')


def current_actor(db, actor_id):
    user = db.get(AuthUser, actor_id, populate_existing=True)
    return build_auth_context(db, user) if user else None


def lock_requests(db, request_ids):
    linked = [cutting_materials.linked(db, rid) for rid in set(request_ids) if rid]
    lines = sorted({row['data']['cutting_request']['line_id'] for row in linked if row})
    if lines:
        cutting_materials.lock_transaction(db, 'cutting-master', wh.FACTORY)
        for line_id in lines:
            db.scalar(select(cutting_materials.orders.OrderLedgerLine).where(
                cutting_materials.orders.OrderLedgerLine.id == line_id,
                cutting_materials.orders.OrderLedgerLine.factory_id == wh.FACTORY)
                .with_for_update().execution_options(populate_existing=True))
    return wh.procurement.lock_factory(db)


def revision(entries):
    return max((row['sequence'] for row in entries.values()), default=0)


def by_request(db, request_id):
    return db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id == str(request_id)))


def append(db, actor, state, entries, kind, request_id, signature, data, identifier=None, *, business_date=None):
    if kind == APPROVAL:
        from app.services.fabric_reasons import catalog
        data = {**data, 'reason_revision': catalog(db)['revision']}
    now = business_now()
    row = WarehouseOperation(id=identifier or 'FA-' + uuid4().hex[:20],
        factory_id=wh.FACTORY, warehouse='fabric', sequence=revision(entries) + 1,
        request_id=str(request_id), request_hash=signature, kind=kind,
        business_date=(business_date or now.date()).isoformat(), payload_json=wh.dump(data),
        actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat())
    db.add(row)
    state.revision += 1
    db.flush()
    return wh.entry_data(row)


def decision_for(entries, identifier):
    return next((row for row in entries.values()
                 if row['kind'] == DECISION and row['data']['approval_id'] == identifier), None)


def prior_decision(db, entries, identifier, actor):
    decision = decision_for(entries, identifier)
    if decision:
        reviewer_id = decision['data'].get('reviewer_id') or db.get(WarehouseOperation, decision['id']).actor_id
        if reviewer_id != actor.id:
            status = '批准' if decision['data']['status'] == 'APPROVED' else '办理'
            raise HTTPException(409, f'这条申请已由 {decision["actor_name"]} {status}，请刷新查看原审批单')
    return decision


def approval_index(entries):
    decisions = {entry['data']['approval_id']: entry for entry in entries.values() if entry['kind'] == DECISION}
    result = {}
    for entry in entries.values():
        if entry['kind'] != APPROVAL:
            continue
        body = entry['data']
        if body.get('approval_type', 'ROLL_ISSUE') != 'ROLL_ISSUE':
            continue
        decision = decisions.get(entry['id'])
        fields = ('roll_no', 'lot', 'location', 'unit')
        picks = [{**item, **{field: body['snapshot']['batches'][item['batch_id']][field] for field in fields}}
                 for item in body['picks']]
        result[entry['id']] = dict(id=entry['id'], status=decision['data']['status'] if decision else 'PENDING',
            request_ids=body['request_ids'], business_date=body['command']['business_date'], reason=body['command']['reason'],
            submitted_by=entry['actor_name'], submitted_at=entry['occurred_at'],
            items=picks, excesses=list(body['excesses'].values()),
            documents=(decision['data'].get('document_ids') or decision['data'].get('effect_ids', [])) if decision else [],
            decision_note=decision['data'].get('reason', '') if decision else '',
            decided_by=decision['actor_name'] if decision else '', decided_at=decision['occurred_at'] if decision else '')
    return result


def issues_review(entries):
    items = {}
    for entry in entries.values():
        policy = entry['data'].get('fabric_over_issue')
        if entry['kind'] == 'ISSUE' and policy:
            key = (entry['data'].get('bulk_request_id'), policy['original_id'])
            item = items.setdefault(key, {**policy, 'documents': [], 'date': entry['business_date'],
                                          'reason': entry['data']['reason'], 'actor_name': entry['actor_name']})
            item['documents'].append(dict(id=entry['id'], reversed=bool(entry.get('reversed'))))
    return list(items.values())[::-1]


def pending_for(entries, original_id, approval_id=''):
    for item in approval_index(entries).values():
        if item['status'] == 'PENDING' and original_id in item['request_ids'] and item['id'] != approval_id:
            raise HTTPException(409, '该领料申请已有待审批的拟发卷，尚未发料。请先查看原申请')


def frozen_plan(stock, entries, command, picks, approval_id=''):
    totals, partial = defaultdict(Decimal), defaultdict(Decimal)
    batch_snapshot, request_snapshot = {}, {}
    batch_use = Counter(item['batch_id'] for item in picks)
    root_use = Counter(row['original_batch_id'] for row in stock.values()
                       if fabric_rolls.is_roll(row) and Decimal(row['quantity']) > 0)
    planned_left = {}
    for item in picks:
        batch = wh.batch_for(stock, item['batch_id'])
        qty = wh.quantity(item['quantity'], '实际发料数量')
        mode, original_id = item.get('mode'), item.get('original_id') or ''
        if mode and not fabric_rolls.is_roll(batch):
            raise HTTPException(422, '仅有缸号和独立卷码的布料可选整卷或散剪')
        available = planned_left.get(batch['id'], Decimal(batch['quantity']))
        if qty > available:
            raise HTTPException(409, '累计拟发超过所在仓位的卷料余量，请重选')
        if mode == 'WHOLE' and (qty != available or batch_use[batch['id']] != 1):
            raise HTTPException(409, '整卷发料须一次领完该卷当前实物数量，且本单只能选择一次')
        if mode == 'CUT' and qty >= available:
            raise HTTPException(422, '散剪须留有余卷，全部发出请选择整卷')
        planned_left[batch['id']] = available - qty
        batch_snapshot[batch['id']] = {key: batch.get(key) for key in FROZEN_BATCH_FIELDS}
        if attribution := batch.get('subcontract_attribution'):
            batch_snapshot[batch['id']]['subcontract_attribution'] = attribution
        if not original_id:
            continue
        request = wh.original_for(entries, original_id, {'REQUEST'})
        if not fabric_rolls.same_material(batch, request['data']):
            raise HTTPException(422, '所选卷与申请的物料、分类、单位或加工状态不一致')
        if original_id not in request_snapshot:
            pending_for(entries, original_id, approval_id)
            request_snapshot[original_id] = dict(issued_quantity=request['issued_quantity'],
                quantity=request['data']['quantity'], accepted_plan_version=request.get('accepted_plan_version'),
                closed=bool(request.get('closed')))
        if mode != 'WHOLE' or not batch.get('physical_roll') or root_use[batch['original_batch_id']] != 1:
            partial[original_id] += qty
        totals[original_id] += qty

    excesses = {}
    for rid, selected in totals.items():
        request = request_snapshot[rid]
        original, issued = Decimal(request['quantity']), Decimal(request['issued_quantity'])
        remaining = original - issued
        if request['closed'] or remaining <= 0:
            raise HTTPException(409, '申请已发齐、已超发或已关闭，不能继续出库')
        if selected <= remaining:
            continue
        if partial[rid] > remaining or partial[rid] == selected:
            raise HTTPException(409, '只有整卷造成的尾差可以超发，请减少散剪数量或重选')
        if any(row['kind'] == 'ISSUE' and row['data'].get('original_id') == rid and not row.get('reversed')
               and row['business_date'] > command['business_date'] for row in entries.values()):
            raise HTTPException(409, '申请有更晚日期的实发，整卷超发不能倒填到该笔之前')
        if not command['reason']:
            raise HTTPException(422, '整卷超发须填写原因')
        extra = selected - remaining
        excesses[rid] = dict(original_id=rid, requested_quantity=wh.text(original),
            previously_issued=wh.text(issued), planned_quantity=wh.text(selected), extra_quantity=wh.text(extra),
            percentage=format(100 * extra / original, '.6f').rstrip('0').rstrip('.'),
            review_required=extra * 10 > original)
    policy_fields = ('customer_name', 'inventory_status', 'valuation_override', 'shared_ownership', 'pricing', 'receipt_origin')
    policy = {identifier: wh.digest([stock[identifier].get(key) for key in policy_fields]) for identifier in batch_snapshot}
    return dict(batches=batch_snapshot, requests=request_snapshot, excesses=excesses, batch_policy=policy)


def write_issues(db, actor, state, command, picks, snapshot, entries, signature, group=None, approval_id='', issue_plan=None):
    root = UUID(command['request_id'])
    start = revision(entries)
    documents = []
    for index, item in enumerate(picks):
        request = entries.get(item.get('original_id', ''), {}).get('data', {})
        destination = command.get('destination')
        if destination == 'INDONESIA' and request.get('cutting_request'):
            raise HTTPException(422, '这笔裁床申请须发往原领用方。印尼领用请从库存发料')
        counterparty = request.get('counterparty') or command.get('counterparty') or ''
        if not counterparty:
            raise HTTPException(422, '请填写领用对象')
        identifier = root if index == 0 and not approval_id else uuid5(root, f'roll-issue:{index}')
        child = WarehouseDocumentRequest(factory_id=wh.FACTORY, request_id=identifier,
            expected_revision=start + index, kind='ISSUE', business_date=command['business_date'],
            original_id=item.get('original_id', ''), batch_id=item['batch_id'], quantity=item['quantity'],
            counterparty=counterparty, source_no=command.get('source_no', ''),
            production_no=request.get('production_no') or (group or {}).get('order_no') or '',
            purpose='发印尼' if destination == 'INDONESIA' else request.get('purpose', ''), reason=command['reason'])
        metadata = dict(bulk_request_id=str(root), bulk_hash=signature)
        if issue_plan:
            metadata.update(issue_plan.metadata.get(index, {}))
        if group:
            metadata.update(issue_group=group, issue_plan_token=command['token'])
        if item.get('mode'):
            metadata['roll_issue_mode'] = item['mode']
        if destination:
            metadata['issue_destination'] = destination
        if approval_id:
            metadata['issue_approval_id'] = approval_id
        if policy := snapshot['excesses'].get(item.get('original_id', '')):
            metadata['fabric_over_issue'] = {**policy, 'approval_id': approval_id, 'approved_by': actor.display_name
                                            if policy['review_required'] else ''}
        documents.append(wh.post(db, actor, 'fabric', child, _state=state, _commit=False,
                                 _metadata=metadata, _rollback=False))
    return documents


def prior_result(db, old, signature):
    if old.kind == APPROVAL:
        if old.request_hash != signature:
            raise HTTPException(409, '请求编号已用于其他发料内容')
        _, entries = wh.projection(db, 'fabric')
        approval = approval_index(entries)[old.id]
        return dict(documents=[wh.entry_data(db.get(WarehouseOperation, key)) for key in approval['documents']], approval=approval)
    if old.kind != 'ISSUE' or json.loads(old.payload_json).get('bulk_hash') != signature:
        raise HTTPException(409, '请求编号已用于其他发料内容')
    _, entries = wh.projection(db, 'fabric')
    return {'documents': [wh.entry_data(db.get(WarehouseOperation, entry['id'])) for entry in entries.values()
                          if entry['kind'] == 'ISSUE' and entry['data'].get('bulk_request_id') == old.request_id
                          and entry['data'].get('bulk_hash') == signature]}


def execute_locked(db, actor, state, payload, signature, stock, entries, group=None):
    command = payload.model_dump(mode='json', exclude={'items'})
    if revision(entries) != payload.expected_revision:
        raise HTTPException(409, '库存或领料关系已变化，请刷新后重新核对选卷')
    picks = [item.model_dump(mode='json') for item in payload.items]
    snapshot = frozen_plan(stock, entries, command, picks)
    issue_plan = None
    if not group:
        if not any(p.get('original_id') for p in picks):
            from app.services import fabric_issue_matching
            issue_plan = fabric_issue_matching.prepare(db, actor, payload, stock, entries)
        elif payload.issue_review:
            raise HTTPException(422, '原申请发料无需再次关联。')
    needs_review = any(item['review_required'] for item in snapshot['excesses'].values())
    if needs_review:
        actor = current_actor(db, actor.id)
        if not actor or not can_operate(actor):
            raise HTTPException(403, '布料仓发料权限已变化，请重新核对')
    if command.get('approval_action') == 'SUBMIT':
        if not needs_review:
            raise HTTPException(422, '只有超过原申请总量 10% 的整卷尾差需要提审')
        approval_id = 'FA-' + uuid4().hex[:20]
        trial = db.begin_nested()
        try:
            write_issues(db, actor, state, command, picks, snapshot, entries, signature, group, approval_id)
        finally:
            trial.rollback()
        evidence = dict(command=command, picks=picks, snapshot=snapshot, excesses=snapshot['excesses'],
                        group=group, request_ids=list(snapshot['requests']), submitted_actor_id=actor.id)
        entry = append(db, actor, state, entries, APPROVAL, payload.request_id, signature, evidence, approval_id)
        result = dict(documents=[], approval=approval_index({entry['id']: entry})[entry['id']])
    else:
        if needs_review and not can_approve(actor):
            raise HTTPException(409, '累计整卷超发超过原申请总量 10%，请提交主管，尚未发料')
        result = {'documents': write_issues(db, actor, state, command, picks, snapshot, entries, signature, group,
                                            issue_plan=issue_plan)}
        if issue_plan:
            issue_plan.finish(db, actor, payload, result['documents'])
        if needs_review:
            from app.services.fabric_approvals import direct_audit
            _, updated = wh.projection(db, 'fabric')
            evidence = dict(approval_type='ROLL_ISSUE', command=command, picks=picks, snapshot=snapshot,
                            excesses=snapshot['excesses'], group=group, request_ids=list(snapshot['requests']),
                            reason=command['reason'])
            direct_audit(db, actor, state, updated, payload.request_id, signature, evidence,
                         result, [doc['id'] for doc in result['documents']])
    db.commit()
    return result


def post(db, actor, payload):
    wh.ensure_schema(db)
    signature = wh.digest(['fabric-roll-issue', actor.id, payload.model_dump(mode='json')])
    try:
        from app.services import fabric_issue_matching
        state = fabric_issue_matching.lock(db, payload.issue_review, (item.original_id for item in payload.items))
        old = by_request(db, payload.request_id)
        if old:
            result = prior_result(db, old, signature)
            db.rollback()
            return result
        stock, entries = wh.projection(db, 'fabric')
        return execute_locked(db, actor, state, payload, signature, stock, entries)
    except Exception:
        db.rollback()
        raise


def decide(db, actor, identifier, payload):
    wh.ensure_schema(db)
    try:
        row = db.get(WarehouseOperation, identifier)
        if not row or row.factory_id != wh.FACTORY or row.warehouse != 'fabric' or row.kind != APPROVAL:
            raise HTTPException(404, '找不到本仓超发审批单')
        original = json.loads(row.payload_json)
        if original.get('approval_type', 'ROLL_ISSUE') != 'ROLL_ISSUE':
            raise HTTPException(404, '找不到本仓超发审批单')
        state = lock_requests(db, original['request_ids'])
        reviewer = current_actor(db, actor.id)
        if not reviewer or not can_approve(reviewer):
            raise HTTPException(403, '无布料仓整卷超发审批权限')
        stock, entries = wh.projection(db, 'fabric')
        current = approval_index(entries)[identifier]
        if prior_decision(db, entries, identifier, reviewer):
            db.rollback()
            return current
        if payload.decision == 'RETURN' and not payload.reason:
            raise HTTPException(422, '请填写退回原因')
        documents = []
        status, reason = 'RETURNED', payload.reason
        if payload.decision == 'APPROVE':
            submitter = current_actor(db, original['submitted_actor_id'])
            if not submitter or not can_operate(submitter):
                reason = '提审人的仓库发料权限已变化，请由仓库重新提交'
            else:
                try:
                    from app.services.fabric_reasons import submitted_catalog
                    with db.begin_nested(), submitted_catalog(db, original):
                        snapshot = frozen_plan(stock, entries, original['command'], original['picks'], identifier)
                        if 'batch_policy' not in original['snapshot']:
                            snapshot.pop('batch_policy')
                            selected = set(original['snapshot']['batches'])
                            if any(event['sequence'] > row.sequence and event['kind'] == 'FABRIC_STOCK_POLICY'
                                   and event['data'].get('batch_id') in selected for event in entries.values()):
                                raise HTTPException(409, '拟发卷在提审后已有库存状态或估值调整，请返回原申请重选')
                        if snapshot != original['snapshot']:
                            raise HTTPException(409, '拟发卷或申请余量已变化，请返回原申请重选')
                        documents = write_issues(db, reviewer, state, original['command'], original['picks'],
                                                 snapshot, entries, row.request_hash, original.get('group'), identifier)
                    status = 'APPROVED'
                except HTTPException as failure:
                    if failure.status_code not in (404, 409, 422):
                        raise
                    reason = str(failure.detail)
        if documents:
            _, entries = wh.projection(db, 'fabric')
        decision = append(db, reviewer, state, entries, DECISION, uuid5(UUID(row.request_id), 'approval-decision'),
            wh.digest([identifier, status, reviewer.id, reason]),
            dict(approval_id=identifier, status=status, reason=reason, reviewer_id=reviewer.id,
                 document_ids=[doc['id'] for doc in documents]))
        entries[decision['id']] = decision
        result = approval_index(entries)[identifier]
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
