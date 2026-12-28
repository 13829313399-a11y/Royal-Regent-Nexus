"""Semi-only approvals for explicit exceptions. Requests and refusals never change stock."""

from copy import deepcopy
from decimal import Decimal, ROUND_DOWN
from collections import defaultdict
from app.services.semi_paper import voucher_key
from uuid import uuid5
from typing import Literal
from fastapi import HTTPException
from pydantic import Field
from app.services import warehouse_operations as wh, semi_receipt_flow as flow
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services.semi_inventory_ledger import locked_months, prevent_locked

REQUEST = 'F3_REVIEW_REQUEST'
DECISION = 'F3_REVIEW_DECISION'
EXECUTION = 'F3_REVIEW_EXECUTION'
KINDS = {
    'BORROW',
    'TASK',
    'TASK_CLOSE',
    'REQUEST_CLOSE',
    'REWORK_CLOSE',
    'CORRECTION',
    'REWORK_DISPOSAL',
    'REALLOCATE',
    'SUPPLEMENT',
}
PROCESS_CORRECTIONS = {
    'TASK',
    'PROCESS_SEND',
    'PROCESS_RETURN',
    'PROCESS_ARRIVAL',
    'TASK_CLOSE',
    'REWORK_SEND',
    'REWORK_RETURN',
    'REWORK_CLOSE',
    'PROCESS_LATE_RETURN',
}


class Request(flow.Model):
    factory_id: Literal['huakang-c'] = 'huakang-c'
    kind: Literal[
        'BORROW',
        'TASK',
        'TASK_CLOSE',
        'REQUEST_CLOSE',
        'REWORK_CLOSE',
        'CORRECTION',
        'REWORK_DISPOSAL',
        'REALLOCATE',
        'SUPPLEMENT',
    ]
    command: WarehouseDocumentRequest


class Execute(flow.Command):
    original_id: str


class Decision(flow.Command):
    original_id: str
    approve: bool
    reason: str = Field(min_length=1, max_length=1000)


def fingerprint(stock, entries, body, kind):
    refs = {body.get(k) for k in ('original_id', 'batch_id', 'task_id', 'release_id')}
    refs.update(r.get('send_id') for r in body.get('processing_allocations', []))
    refs.discard('')
    refs.discard(None)
    if kind in {
        'REQUEST_CLOSE',
        'TASK_CLOSE',
        'CORRECTION',
        'REWORK_CLOSE',
        'REALLOCATE',
        'SUPPLEMENT',
    } and body.get('original_id'):
        from app.services.semi_handoffs import dependent_history

        root = entries.get(body['original_id'])
        if root:
            refs.update(
                r['id']
                for r in dependent_history(entries, root)
                if r['kind'] not in {REQUEST, DECISION, EXECUTION}
            )
    return wh.digest([{k: stock.get(k)} for k in sorted(refs)] + [{k: entries.get(k)} for k in sorted(refs)])


def borrow_windows(stock, entries, *, day=None, exclude=None):
    """Consolidate the receiving order across paper lines, users and supplying orders.

    The trial B02 amount applies to 个 alone. Other units keep their own evidence
    and individual decisions. Returns do not create new demand. Withdrawn issues
    cease counting on their reversal date, never on earlier business dates.
    """
    groups, demand = {}, defaultdict(Decimal)
    used, held = defaultdict(Decimal), defaultdict(Decimal)
    reversed_on = {
        r['data'].get('original_id'): r['business_date']
        for r in entries.values()
        if r['kind'] == 'CORRECTION' and not r.get('reversed')
    }
    for row in entries.values():
        d = row['data']
        if row['kind'] != 'REQUEST' or not d.get('production_no') or row.get('reversed'):
            continue
        key = tuple(
            voucher_key(d.get(k))
            for k in ('production_no', 'item_code', 'item_name', 'process_state', 'unit', 'part')
        )
        groups[row['id']] = key
        if not day or row['business_date'] <= day:
            demand[key] += wh.decimal(row['issued_quantity'] if row.get('closed') else d['quantity'])
    if not groups:
        return {}
    for row in entries.values():
        d = row['data']
        group = groups.get(d.get('original_id'))
        if not group or row['id'] == exclude:
            continue
        if row['kind'] == 'ISSUE' and d.get('borrow_approved'):
            if not row.get('reversed') or (day and reversed_on.get(row['id'], '') > day):
                used[group] += wh.decimal(d['quantity'])
        elif (
            row['kind'] == REQUEST
            and d.get('review_kind') == 'BORROW'
            and (d['status'] == 'PENDING' or is_outstanding_issue(d))
            and not is_stale(stock, entries, d)
        ):
            held[group] += wh.decimal(d['quantity'])
    windows = {}
    for identifier, key in groups.items():
        info = dict(demand=wh.text(demand[key]), issued=wh.text(used[key]), reserved=wh.text(held[key]))
        if entries[identifier]['data']['unit'] == '个':
            limit = (
                min(Decimal(50), demand[key] * Decimal('0.05'))
                .quantize(Decimal('0.000001'), rounding=ROUND_DOWN)
                .normalize()
            )
            available = max(Decimal(0), limit - used[key] - held[key])
            info.update(limit=wh.text(limit), remaining=wh.text(available))
        windows[identifier] = info
    return windows


def inspect(stock, entries, kind, p, *, review_id=None):
    b = wh.request_body(p)
    day = b['business_date']
    prevent_locked(locked_months(entries.values()), day)
    if not p.reason:
        raise HTTPException(422, '请填申请依据与原因')
    expect = {
        'BORROW': 'ISSUE',
        'REWORK_DISPOSAL': 'DEFECT_SCRAP',
        'REALLOCATE': 'PROCESS_REALLOCATE',
        'SUPPLEMENT': 'PROCESS_SEND',
    }.get(kind, kind)
    if p.kind != expect:
        raise HTTPException(422, '申请动作与原单不符')
    source = entries.get(p.original_id, {})
    if kind == 'BORROW':
        a = wh.original_for(entries, p.original_id, {'REQUEST'})
        batch = wh.batch_for(stock, p.batch_id)
        if a.get('closed'):
            raise HTTPException(409, '原领料申请已关闭，不能继续申请借用')
        if day < max(a['business_date'], a.get('reopened_on', ''), batch.get('last_business_date', '')):
            raise HTTPException(422, '借用日期不能早于申请、重开或来源批最近变动')
        if not batch.get('location_id'):
            raise HTTPException(409, '先核实来源仓位，再申请借用')
        if (
            not a['data'].get('production_no')
            or not batch.get('production_no')
            or voucher_key(a['data']['production_no']) == voucher_key(batch['production_no'])
            or not wh.same_semi_spec(batch, a['data'])
            or p.counterparty != a['data']['counterparty']
        ):
            raise HTTPException(422, '借用必须是有明确不同生产单、同产品名称编码状态单位、原领用方')
        q = wh.quantity(p.quantity, '本次申请实发')
        if q > wh.decimal(a['data']['quantity']) - wh.decimal(
            a.get('issued_quantity', '0')
        ) or q > wh.decimal(
            batch['available_quantity'] if 'available_quantity' in batch else batch['quantity']
        ):
            raise HTTPException(409, '本次借用超过实际可用或申请余量')
        if (
            batch.get('quality_status') in {'HOLD', 'REJECTED'}
            or batch.get('batch_bucket') == 'DEFECT_PENDING'
        ):
            raise HTTPException(409, '质量受限批次不允许借用')
        window = borrow_windows(stock, entries, day=day, exclude=review_id)[a['id']]
        if 'remaining' in window and q > wh.decimal(window['remaining']):
            raise HTTPException(
                409,
                f'同生产单同料累计借用上限 {window["limit"]} 个，'
                f'已发 {window["issued"]} 个，待审或待发 {window["reserved"]} 个，本次最多 {window["remaining"]} 个',
            )
        return dict(
            original_id=a['id'],
            borrow_window=window,
            source_no=a['data']['source_no'],
            source_line=a['data']['source_line'],
            source_order=batch['production_no'],
            target_order=a['data']['production_no'],
            item_code=batch['item_code'],
            item_name=batch['item_name'],
            unit=batch['unit'],
            quantity=p.quantity,
            counterparty=p.counterparty,
            batch_id=batch['id'],
        )
    if kind == 'REWORK_DISPOSAL':
        from app.services.semi_handoffs import DEFECT, bucket

        batch = wh.batch_for(stock, p.batch_id)
        original = entries.get(p.batch_id)
        if not original or original.get('reversed'):
            raise HTTPException(409, '原不良批已失效')
        if bucket(batch) != DEFECT:
            raise HTTPException(409, '仅可申请处置原待处理不良批次')
        if not batch.get('location_id'):
            raise HTTPException(409, '请先核实原批仓位')
        if wh.quantity(p.quantity, '申请报废数量') > wh.decimal(batch['quantity']):
            raise HTTPException(409, '申请报废超过原不良批现存数量')
        if day < batch.get('last_business_date', original['business_date']):
            raise HTTPException(409, '申请日期不能早于原批最新变动')
        return dict(
            original_id=original['id'],
            source_no=original['data'].get('source_no', ''),
            source_line=original['data'].get('source_line', ''),
            quantity=p.quantity,
            unit=batch['unit'],
            item_name=batch['item_name'],
            item_code=batch['item_code'],
            counterparty=batch.get('counterparty', ''),
            batch_id=batch['id'],
        )
    if kind == 'SUPPLEMENT':
        t = wh.original_for(entries, p.task_id, {'TASK'})
        batch = wh.batch_for(stock, p.batch_id)
        from app.services.semi_outside import same_material_source, is_external, input_key

        if day < max(t['business_date'], batch.get('last_business_date', '')):
            raise HTTPException(422, '补料日期不能早于委外原单或来源批最近变动')
        if not batch.get('location_id'):
            raise HTTPException(409, '先核实来源仓位，再申请补料')
        if (
            not is_external(t)
            or t.get('closed')
            or not same_material_source(t, batch)
            or p.counterparty != t['data']['counterparty']
            or not any(input_key(r) == input_key(batch) for r in t['data'].get('planned_inputs', []))
        ):
            raise HTTPException(422, '补料须沿有效委外原单及原计划同料，不改变计划产出')
        if (
            wh.quantity(p.quantity, '批准补料量') > wh.decimal(batch['quantity'])
            or batch.get('quality_status') in {'HOLD', 'REJECTED'}
            or batch.get('batch_bucket') == 'DEFECT_PENDING'
        ):
            raise HTTPException(409, '补料超过实物可用或质量受限')
        return dict(
            original_id=t['id'],
            source_no=t['data']['source_no'],
            source_line=t['data']['source_line'],
            quantity=p.quantity,
            unit=batch['unit'],
            item_name=batch['item_name'],
            item_code=batch['item_code'],
            counterparty=t['data']['counterparty'],
            batch_id=batch['id'],
        )
    if kind == 'REQUEST_CLOSE':
        from app.services.semi_handoffs import request_close_facts

        return request_close_facts(entries, b, day)
    if kind == 'CORRECTION':
        from app.services.semi_handoffs import guard_linked_repair

        guard_linked_repair(entries, source)
        if source.get('kind') not in PROCESS_CORRECTIONS:
            raise HTTPException(422, '本审批只适用于原加工/返修凭证')
    if (
        kind == 'TASK_CLOSE'
        and source.get('kind') != 'TASK'
        or kind == 'REWORK_CLOSE'
        and source.get('kind') != 'REWORK_SEND'
    ):
        raise HTTPException(422, '必须选择有效原单')
    if kind in {'TASK_CLOSE', 'REWORK_CLOSE', 'CORRECTION'}:
        if source.get('reversed') or not source:
            raise HTTPException(409, '原单已失效')
        prevent_locked(locked_months(entries.values()), source['business_date'])
    if kind == 'CORRECTION':
        from app.services.semi_corrections import review_facts

        return review_facts(source)
    if kind == 'REALLOCATE':
        from app.services.semi_allocation_review import prepare

        v = prepare(stock, entries, {'data': b, 'business_date': day})
        return {
            k: v[k]
            for k in (
                'original_id',
                'source_no',
                'source_line',
                'quantity',
                'unit',
                'item_code',
                'item_name',
                'before_allocations',
                'after_allocations',
            )
        }
    if kind == 'TASK':
        wh.required(b, 'source_no', 'source_line', 'item_code', 'item_name', 'unit', 'counterparty')
        wh.quantity(p.quantity, '计划产出')
        if p.task_origin == 'EXTERNAL' and not b.get('release_id'):
            if b.get('source_system') != 'MANUAL' or not p.due_date or not p.planned_inputs:
                raise HTTPException(422, '独立委外方案须列明实际原料、产出和要求回期')
        # Manual warehouse proposals are not a formal engineering authorization.
    if kind == 'TASK_CLOSE' and not p.confirmed:
        raise HTTPException(422, '请明确核对结差范围')
    if kind == 'TASK_CLOSE' and p.processing_close_scope == 'OUTPUT_ONLY' and not p.due_date:
        raise HTTPException(422, '请填写继续追收余料预计归还日')
    if kind in {'TASK_CLOSE', 'REWORK_CLOSE'}:
        from app.services.semi_handoffs import preview_shortage

        close_facts = preview_shortage(entries, b)
        facts = source['data']
        return dict(
            original_id=source['id'],
            source_no=facts.get('source_no', ''),
            source_line=facts.get('source_line', ''),
            item_code=facts.get('item_code', ''),
            item_name=facts.get('item_name', ''),
            unit=facts['unit'],
            counterparty=facts.get('counterparty', ''),
            quantity=close_facts['shortage'],
            close_scope=p.processing_close_scope or ('ALL' if kind == 'TASK_CLOSE' else ''),
            close_facts=close_facts,
        )
    return dict(
        original_id=p.original_id or p.batch_id or p.release_id,
        source_no=source.get('data', {}).get('source_no') or p.source_no,
        source_line=source.get('data', {}).get('source_line') or p.source_line,
        quantity=p.quantity or source.get('data', {}).get('quantity', ''),
        item_code=p.item_code or source.get('data', {}).get('item_code', ''),
        item_name=p.item_name or source.get('data', {}).get('item_name', ''),
        unit=p.unit or source.get('data', {}).get('unit', ''),
        counterparty=p.counterparty or source.get('data', {}).get('counterparty', ''),
        close_scope=p.processing_close_scope,
    )


def pending_rows(entries):
    return [r for r in entries.values() if r['kind'] == REQUEST]


def request(db, actor, p: Request):
    c = p.command
    sig = wh.digest([REQUEST, actor.id, p.model_dump(mode='json')])
    try:
        wh.ensure_schema(db, 'semi')
        wh.lock_warehouse(db, 'semi')
        from app.models.warehouse_operations import WarehouseOperation
        from sqlalchemy import select

        prior = db.scalar(
            select(WarehouseOperation).where(
                WarehouseOperation.factory_id == wh.FACTORY,
                WarehouseOperation.warehouse == 'semi',
                WarehouseOperation.request_id == str(c.request_id),
            )
        )
        if prior:
            if prior.kind != REQUEST or prior.request_hash != sig:
                raise HTTPException(409, '原申请请求号已用于不同内容或经办人')
            r = wh.entry_data(prior)
            db.rollback()
            return r
        stock, entries = wh.projection(db, 'semi')
        if c.expected_revision != wh.business_revision('semi', entries.values()):
            raise HTTPException(409, '原业务已变化，重新核对')
        if c.business_date > wh.business_now().date():
            raise HTTPException(422, '业务日不能在未来')
        summary = inspect(stock, entries, p.kind, c)
        b = wh.request_body(c)
        if p.kind == 'CORRECTION':
            from app.services.semi_corrections import check_application

            check_application(db, c)
        if p.kind == 'TASK':
            from app.services import semi_outside

            # Validate the proposal now. Authorization and stock are still
            # evaluated on the actual approved command in wh.post.
            proposal = deepcopy(b)
            semi_outside.validate_new(
                db,
                'semi',
                entries,
                stock,
                {
                    'kind': 'TASK',
                    'business_date': b['business_date'],
                    'data': proposal,
                },
                proposal=True,
            )
            wh.validate_current_master(db, 'semi', proposal, stock, entries)
        if p.kind in {'BORROW', 'SUPPLEMENT', 'REWORK_DISPOSAL'}:
            batch = stock[c.batch_id]
            original_batch = entries.get(batch.get('source_document'), {}).get('data', {})
            summary.update(
                source_batch_no=batch.get('source_no', ''),
                batch_lot=batch.get('lot', ''),
                batch_line=original_batch.get('source_line', ''),
                batch_auto_line=original_batch.get('receipt_line_kind') == 'SYSTEM_SEQUENCE',
                batch_process=batch.get('process_state', ''),
                batch_location=batch.get('location_label') or batch.get('location', ''),
                batch_balance=batch['quantity'],
            )
        key = wh.digest(
            [p.kind, {k: v for k, v in b.items() if k not in ('request_id', 'expected_revision')}]
        )
        if p.kind == 'REQUEST_CLOSE' and any(
            r['data']['status'] == 'PENDING'
            and r['data']['review_kind'] == p.kind
            and r['data']['original_id'] == c.original_id
            for r in pending_rows(entries)
        ):
            raise HTTPException(409, '该领料申请已有待审批的关闭申请')
        if any(r['data']['key'] == key and r['data']['status'] == 'PENDING' for r in pending_rows(entries)):
            raise HTTPException(409, '已有同内容待审申请，请去单据更正查看')
        data = {
            **summary,
            'review_kind': p.kind,
            'status': 'PENDING',
            'reason': c.reason,
            'requester_id': actor.id,
            'requester': actor.display_name,
            'command': b,
            'key': key,
            'fingerprint': fingerprint(stock, entries, b, p.kind),
        }
        r = flow.append(db, actor, REQUEST, b['business_date'], c.request_id, sig, data, stock, entries)
        db.commit()
        return r
    except Exception:
        db.rollback()
        raise


def decide(db, actor, p: Decision):
    try:
        wh.ensure_schema(db, 'semi')
        state = wh.lock_warehouse(db, 'semi')
        sig, old = flow.read_request(db, actor, p, DECISION)
        if old:
            return old
        stock, entries = wh.projection(db, 'semi')
        r = entries.get(p.original_id, {})
        if r.get('kind') != REQUEST or r['data']['status'] != 'PENDING':
            raise HTTPException(409, '申请已处理或不存在')
        d = r['data']
        day = p.business_date.isoformat()
        if day < r['business_date']:
            raise HTTPException(422, '审批日期不能早于申请')
        result = ''
        if p.approve:
            if d['requester_id'] == actor.id:
                raise HTTPException(403, '不能批准本人申请，请交由其他有权主管核对')
            command = deepcopy(d['command'])
            if fingerprint(stock, entries, command, d['review_kind']) != d['fingerprint']:
                raise HTTPException(409, '原单或库存已变化，请驳回后重新申请')
            # Exact approved quantity/date/original; no change to source plan or
            # use of an invented standing allowance. Approval itself executes
            # only the already-confirmed physical action for this single request.
            c = WarehouseDocumentRequest(
                **{
                    **command,
                    'request_id': str(uuid5(p.request_id, 'execute')),
                    'expected_revision': wh.business_revision('semi', entries.values()),
                }
            )
            inspect(stock, entries, d['review_kind'], c, review_id=r['id'])
            metadata = {
                'review_request_id': r['id'],
                'review_requester': d['requester'],
                'review_reason': p.reason,
                'review_kind': d['review_kind'],
            }
            if d['review_kind'] == 'BORROW':
                metadata.update(
                    borrow_approved=True,
                    borrow_source_order=d['source_order'],
                    borrow_target_order=d['target_order'],
                )
            if d['review_kind'] not in {'BORROW', 'SUPPLEMENT'}:
                posted = wh.post(db, actor, 'semi', c, _state=state, _commit=False, _metadata=metadata)
                result = posted['id']
        stock, entries = wh.projection(db, 'semi')
        event = flow.append(
            db,
            actor,
            DECISION,
            day,
            p.request_id,
            sig,
            {
                'original_id': r['id'],
                'source_no': d.get('source_no'),
                'status': 'APPROVED' if p.approve else 'REJECTED',
                'reason': p.reason,
                'result_id': result,
                'review_kind': d['review_kind'],
            },
            stock,
            entries,
        )
        db.commit()
        return event
    except Exception:
        db.rollback()
        raise


def execute(db, actor, p: Execute):
    try:
        wh.ensure_schema(db, 'semi')
        state = wh.lock_warehouse(db, 'semi')
        sig, old = flow.read_request(db, actor, p, EXECUTION)
        if old:
            return old
        stock, entries = wh.projection(db, 'semi')
        r = entries.get(p.original_id, {})
        if (
            r.get('kind') != REQUEST
            or r['data']['status'] != 'APPROVED'
            or r['data']['review_kind'] not in {'BORROW', 'SUPPLEMENT'}
            or r['data'].get('result_id')
        ):
            raise HTTPException(409, '原借用未批准、已执行或不存在')
        d = r['data']
        day = p.business_date.isoformat()
        command = deepcopy(d['command'])
        if day < entries[d['decision_id']]['business_date']:
            raise HTTPException(422, '实际发料日不能早于主管批准')
        if fingerprint(stock, entries, command, d['review_kind']) != d['fingerprint']:
            raise HTTPException(409, '原申请或库存已变化，请核实后重新审批')
        c = WarehouseDocumentRequest(
            **{
                **command,
                'business_date': day,
                'request_id': str(uuid5(p.request_id, 'actual-issue')),
                'expected_revision': wh.business_revision('semi', entries.values()),
            }
        )
        inspect(stock, entries, d['review_kind'], c, review_id=r['id'])
        metadata = {
            'review_request_id': r['id'],
            'review_requester': d['requester'],
            'review_kind': d['review_kind'],
            'review_decision_id': d['decision_id'],
        }
        if d['review_kind'] == 'BORROW':
            metadata.update(
                borrow_approved=True,
                borrow_source_order=d['source_order'],
                borrow_target_order=d['target_order'],
            )
        else:
            metadata['supplement_approved'] = True
        posted = wh.post(db, actor, 'semi', c, _state=state, _commit=False, _metadata=metadata)
        stock, entries = wh.projection(db, 'semi')
        event = flow.append(
            db,
            actor,
            EXECUTION,
            day,
            p.request_id,
            sig,
            {
                'original_id': r['id'],
                'source_no': d['source_no'],
                'status': 'EXECUTED',
                'result_id': posted['id'],
                'review_kind': d['review_kind'],
                'reason': '收到实发确认，按原批准数量一次扣减',
            },
            stock,
            entries,
        )
        db.commit()
        return event
    except Exception:
        db.rollback()
        raise


def apply(stock, entries, row):
    if row['kind'] == REQUEST:
        entries[row['id']] = row
        return True
    if row['kind'] in {DECISION, EXECUTION}:
        r = entries[row['data']['original_id']]
        r['data'].update(
            status=row['data']['status'],
            **({'decision_id': row['id']} if row['kind'] == DECISION else {'execution_id': row['id']}),
            result_id=row['data'].get('result_id', ''),
        )
        entries[row['id']] = row
        return True
    return False


def review_record(row, entries):
    raw = row['data']
    data = {k: v for k, v in raw.items() if k not in ('key', 'command', 'fingerprint')}
    command = raw.get('command', {})
    if raw['review_kind'] == 'TASK':
        plan = {
            k: command.get(k)
            for k in (
                'task_origin',
                'semi_processor_id',
                'business_date',
                'due_date',
                'item_code',
                'item_name',
                'process_state',
                'unit',
                'quantity',
                'purpose',
                'planned_inputs',
                'production_no',
                'source_version',
                'release_id',
            )
        }
        release = entries.get(command.get('release_id'), {}).get('data', {})
        if release:
            plan.update(
                release_no=release.get('source_no'),
                release_line=release.get('source_line'),
                production_no=release.get('production_no') or plan['production_no'],
            )
        data['plan'] = plan
    if raw['review_kind'] == 'CORRECTION':
        # Legacy applications sometimes contained the entire draft (including
        # a stale quantity). Only the pinned original can determine the effect.
        from app.services.semi_corrections import review_facts

        original = entries.get(command.get('original_id'))
        if original:
            data.update(review_facts(original))
        else:
            data['stale'] = True
    decision = entries.get(raw.get('decision_id'))
    if decision:
        data['approval'] = dict(
            actor_name=decision['actor_name'],
            business_date=decision['business_date'],
            reason=decision['data'].get('reason', ''),
        )
    if raw['review_kind'] in {'TASK_CLOSE', 'REWORK_CLOSE'} and not raw.get('close_facts'):
        # Do not mistake a legacy application's original planned amount for
        # the amount being closed. Use the frozen closure or fresh pending source.
        outcome = entries.get(raw.get('result_id'))
        data['quantity'] = outcome['data']['quantity'] if outcome else ''
        if raw['status'] == 'PENDING' and command.get('original_id') in entries:
            from app.services.semi_handoffs import preview_shortage

            try:
                facts = preview_shortage(entries, command)
                data.update(close_facts=facts, quantity=facts['shortage'])
            except HTTPException:
                data['stale'] = True
    return {**row, 'data': data}


def is_outstanding_issue(data):
    return (
        data.get('status') == 'APPROVED'
        and data.get('review_kind') in ('BORROW', 'SUPPLEMENT')
        and not data.get('result_id')
    )


def is_stale(stock, entries, data):
    return fingerprint(stock, entries, data['command'], data['review_kind']) != data.get('fingerprint')


def ready_to_issue(stock, entries):
    # Evaluate before workspace presentation fields are added to batches.
    return sum(
        is_outstanding_issue(r['data']) and not is_stale(stock, entries, r['data'])
        for r in pending_rows(entries)
    )


def view(db):
    stock, entries = wh.projection(db, 'semi')
    requests = []
    windows = borrow_windows(stock, entries)
    for row in reversed(pending_rows(entries)):
        record = review_record(row, entries)
        data = row['data']
        if (data['status'] == 'PENDING' or is_outstanding_issue(data)) and is_stale(stock, entries, data):
            record['data']['stale'] = True
        if data.get('review_kind') == 'BORROW' and (
            data['status'] == 'PENDING' or is_outstanding_issue(data)
        ):
            window = windows.get(data['original_id'])
            if window:
                current = dict(window)
                if not record['data'].get('stale'):
                    reserved = wh.decimal(window['reserved']) - wh.decimal(data['quantity'])
                    current['reserved'] = wh.text(reserved)
                    if 'limit' in window:
                        available = wh.decimal(window['limit']) - wh.decimal(window['issued']) - reserved
                        current['remaining'] = wh.text(max(Decimal(0), available))
                record['data']['borrow_window'] = current
        requests.append(record)
    return {'revision': wh.ledger_sequence(db, 'semi'), 'requests': requests}
