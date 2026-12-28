"""Register cutoff evidence for unresolved original vouchers without stock or cost effects."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid4
from pydantic import BaseModel, ConfigDict, Field
from fastapi import HTTPException
from app.services import warehouse_operations as wh
from app.services.semi_inventory_setup import InventoryWriter, idempotent, source_key
from app.services.semi_inventory_ledger import prevent_locked, locked_months

KINDS = {'PROCESS_OUT', 'REWORK_OUT', 'PACK_WAIT', 'UNSETTLED_FEE'}
EVENTS = {'UNFINISHED_OPENING', 'UNFINISHED_VOID'}


class Save(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    cutoff: date
    kind: Literal['PROCESS_OUT', 'REWORK_OUT', 'PACK_WAIT', 'UNSETTLED_FEE']
    source_no: str = Field(min_length=1, max_length=128)
    source_line: str = Field(min_length=1, max_length=128)
    source_date: date
    original_id: str = Field(default='', max_length=64)
    unit: str = Field(min_length=1, max_length=32)
    quantity: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=1, max_length=1000)


class Void(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    evidence_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=1000)


PERMITTED = {
    'PROCESS_OUT': {'TASK', 'PROCESS_SEND'},
    'REWORK_OUT': {'REWORK_SEND'},
    'PACK_WAIT': {'PACK_SEND'},
    'UNSETTLED_FEE': {'TASK', 'PROCESS_RETURN'},
}


def linked_review(body, orig, entries):
    notes = []
    if not orig:
        return ['未关联可核原业务，仅登记原清册线索']
    if orig['kind'] not in PERMITTED[body['kind']]:
        notes.append('原凭证业务种类不匹配')
    if orig.get('reversed'):
        notes.append('原凭证已冲销')
    if orig.get('closed'):
        notes.append('原凭证已结案')
    if orig['kind'] == 'PROCESS_SEND':
        parent = entries.get(orig['data'].get('task_id'), {})
        if parent.get('closed'):
            notes.append('所属加工任务已结案，原发只保留已结投入差，不是待核在外')
        if parent.get('reversed'):
            notes.append('所属加工任务已冲销')
    if orig['business_date'] != body['source_date']:
        notes.append('来源日期与原凭证日期不同')
    if orig['business_date'] > body['cutoff']:
        notes.append('原凭证晚于截止日')
    source = orig['data']
    unit = source.get('unit', '')
    from app.services.semi_handoffs import balance

    if body['kind'] != 'UNSETTLED_FEE':
        if unit != body['unit']:
            notes.append('原单位与清册单位不同')
        if orig['kind'] == 'PROCESS_SEND':
            pending = balance(orig, 'consumed_quantity', 'raw_returned_quantity')
        elif orig['kind'] == 'PACK_SEND':
            pending = balance(orig, 'received_quantity', 'returned_quantity')
        elif orig['kind'] in {'TASK', 'REWORK_SEND'}:
            pending = balance(orig, 'received_quantity')
        else:
            pending = None
        if pending is not None:
            if pending <= 0:
                notes.append('当前原凭证已无待办余量')
            elif wh.decimal(body['quantity']) != pending:
                notes.append('当前业务余量与清册数量不同')
    else:
        notes.append('未结费用仅记录来源，未经计价核定')
    return notes


def records(entries):
    rows = {}
    for row in entries.values():
        if row['kind'] == 'UNFINISHED_OPENING':
            result = row['data']['result']
            rows[result['evidence_id']] = dict(result)
        elif row['kind'] == 'UNFINISHED_VOID':
            result = row['data']['result']
            if result['evidence_id'] in rows:
                rows[result['evidence_id']].update(
                    status='VOID', void_reason=result['reason'], void_at=result['at']
                )
    for result in rows.values():
        if result.get('status') == 'PENDING_VERIFY':
            orig = entries.get(result.get('original_id')) if result.get('original_id') else None
            notes = linked_review(result, orig, entries)
            result['current_verification'] = 'MISMATCH' if notes else 'SOURCE_MATCH'
            result['current_verification_notes'] = notes
    return list(reversed(list(rows.values())))


FEE_RESTRICTED = '费用依据仅限核价及复核人员查看'


def can_view_fee(permissions):
    return bool(
        permissions and permissions.get('read') and (permissions.get('master') or permissions.get('correct'))
    )


def visible_clue(row, permissions):
    if row['kind'] != 'UNSETTLED_FEE' or can_view_fee(permissions):
        return row
    return dict(row, quantity='', unit='', reason=FEE_RESTRICTED, void_reason='', fee_restricted=True)


def view(db, permissions):
    _, entries = wh.projection(db, 'semi')
    kinds = set().union(*PERMITTED.values())
    options = [
        dict(
            id=r['id'],
            kind=r['kind'],
            reversed=bool(r.get('reversed')),
            closed=bool(r.get('closed')),
            business_date=r['business_date'],
            data={
                key: r['data'].get(key, '')
                for key in ('source_no', 'source_line', 'item_code', 'quantity', 'unit')
            },
        )
        for r in entries.values()
        if r['kind'] in kinds
    ]
    from app.services.semi_inventory_setup import opening_cutoff_state
    from app.services.semi_master import catalog

    can_edit = permissions.get('correct')
    units = (
        [
            {key: r[key] for key in ('id', 'kind', 'code', 'name', 'status', 'revision')}
            for r in catalog(db)
            if r['kind'] == 'UNIT' and r['status'] == 'ACTIVE'
        ]
        if can_edit
        else []
    )
    return {
        'rows': [visible_clue(r, permissions) for r in records(entries)],
        'original_options': options if can_edit else [],
        'unit_options': units,
        'locked_months': sorted(locked_months(entries.values())),
        'cutoff_state': opening_cutoff_state(entries),
    }


def perform(db, actor, payload, void=False):
    kind = 'UNFINISHED_VOID' if void else 'UNFINISHED_OPENING'
    body = payload.model_dump(mode='json')
    signature = wh.digest([kind, actor.id, body])
    try:
        writer = InventoryWriter(db, actor)
        old = idempotent(db, payload.request_id, signature, kind)
        if old is not None:
            return old
        stock, entries = wh.projection(db, 'semi')
        history = records(entries)
        if void:
            target = next(
                (
                    r
                    for r in history
                    if r['evidence_id'] == payload.evidence_id and r['status'] == 'PENDING_VERIFY'
                ),
                None,
            )
            if not target:
                raise HTTPException(409, '原未完清册记录不存在或已作废')
            prevent_locked(locked_months(entries.values()), target['cutoff'])
            result = {
                'evidence_id': target['evidence_id'],
                'source_no': target['source_no'],
                'status': 'VOID',
                'reason': payload.reason,
                'at': writer.now.isoformat(),
            }
            day = target['cutoff']
        else:
            day = payload.cutoff.isoformat()
            if payload.source_date > payload.cutoff or payload.cutoff > writer.now.date():
                raise HTTPException(422, '来源日期、截止日须按已发生凭证填写')
            prevent_locked(locked_months(entries.values()), day)
            if any(
                r['status'] == 'PENDING_VERIFY'
                and r['kind'] == payload.kind
                and source_key(r) == source_key(body)
                for r in history
            ):
                raise HTTPException(409, '同一未完清册来源行已登记，请核对原件')
            orig = entries.get(payload.original_id) if payload.original_id else None
            if payload.original_id:
                if not orig or orig['kind'] not in PERMITTED[payload.kind] or orig['business_date'] > day:
                    raise HTTPException(422, '关联原凭证不适用于此未完清册或晚于截止日')
                if any(
                    r['status'] == 'PENDING_VERIFY'
                    and r.get('original_id') == payload.original_id
                    and r['kind'] == payload.kind
                    for r in history
                ):
                    raise HTTPException(409, '同一原业务凭证已有未完清册，不得更换显示号重复登记')
            qty = wh.text(wh.quantity(payload.quantity, '原清册待核数量'))
            result = {
                **body,
                'evidence_id': 'UC-' + uuid4().hex[:20],
                'quantity': qty,
                'status': 'PENDING_VERIFY',
                'actor_name': actor.display_name,
                'at': writer.now.isoformat(),
                'original_kind': orig['kind'] if orig else '',
                'inventory_impact': '0',
                'cost_impact': '0',
            }
            result.pop('request_id', None)
            notes = linked_review(result, orig, entries)
            result.update(verification='MISMATCH' if notes else 'SOURCE_MATCH', verification_notes=notes)
        writer.append(
            stock,
            entries,
            kind,
            {'result': result, 'reason': payload.reason},
            day,
            payload.request_id,
            signature,
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
