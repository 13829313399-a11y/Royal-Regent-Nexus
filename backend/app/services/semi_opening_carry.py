"""Verified cutoff balances. Never manufacture historical movement or payment."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID, uuid4, uuid5
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.services import warehouse_operations as wh, warehouse_locations, semi_master
from app.services.semi_inventory_setup import (
    InventoryWriter,
    idempotent,
    opening_cutoff_state,
    opening_cutoff_error,
    opening_physical_history,
    physical_key,
    source_key,
    opening_product,
)
from app.services.semi_inventory_ledger import locked_months, prevent_locked


class Fact(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source_no: str = Field(min_length=1, max_length=128)
    source_line: str = Field(min_length=1, max_length=128)
    source_date: date
    item_code: str = ''
    item_name: str = ''
    process_state: str = ''
    unit: str = ''
    lot: str = ''
    quantity: str = ''
    consumed: str = '0'
    returned: str = '0'


class Draft(Fact):
    factory_id: Literal['huakang-c']
    request_id: UUID
    id: str = ''
    expected_revision: int = 0
    cutoff: date
    kind: Literal['STOCK', 'DEFECT', 'PROCESS', 'REWORK', 'PACK', 'FEE']
    production_no: str = ''
    part: str = ''
    location_id: str = ''
    partner_id: str = ''
    counterparty: str = ''
    received: str = '0'
    issued: str = '0'
    defective: str = '0'
    due_date: date | None = None
    inputs: list[Fact] = Field(default_factory=list, max_length=100)
    fee_status: Literal['UNCONFIRMED', 'FINANCE_PENDING', 'SETTLED'] = 'FINANCE_PENDING'
    fee_amount: str = ''
    task_id: str = ''
    evidence: str = Field(default='', max_length=2000)


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    id: str
    expected_revision: int
    approve: bool
    reason: str = Field(min_length=1, max_length=2000)


def rows(entries):
    result = {}
    for e in entries.values():
        if e['kind'] in {'F3_CARRY_DRAFT', 'F3_CARRY_DECISION'}:
            r = e['data']['result']
            result[r['id']] = r
    return result


FEE_EVIDENCE_RESTRICTED = '费用依据仅原经办及有权人员可核对'


def can_view_fee_evidence(record, viewer_id, permissions):
    """A stock query or ordinary master maintenance does not grant access to fee notes."""
    return bool(
        permissions
        and permissions.get('read')
        and (
            permissions.get('master')
            or permissions.get('correct')
            or permissions.get('operate')
            and viewer_id
            and viewer_id == record.get('owner_id')
        )
    )


def visible_record(record, viewer_id, permissions):
    if record.get('kind') != 'FEE' or can_view_fee_evidence(record, viewer_id, permissions):
        return record
    public = dict(record, fee_amount='', evidence=FEE_EVIDENCE_RESTRICTED)
    if record.get('decision_reason'):
        public['decision_reason'] = FEE_EVIDENCE_RESTRICTED
    return public


def view(db):
    stock, entries = wh.projection(db, 'semi')
    history = rows(entries)
    state = opening_cutoff_state(entries)
    months = locked_months(entries.values())
    pending = [r for r in history.values() if r['status'] == 'DRAFT']
    issues = {}
    if pending:
        # Reuse the posting checks to explain incomplete drafts before approval.
        # Recheck with the current state under the writer lock on every decision.
        resources = approval_resources(db, stock, entries)
        for r in pending:
            try:
                prevent_locked(months, r['cutoff'])
                problem = opening_cutoff_error(state, r['cutoff'])
                if problem:
                    raise HTTPException(409, problem)
                prepare(db, r, stock, entries, resources)
            except HTTPException as exc:
                issues[r['id']] = exc.detail
    return {
        'cutoff_state': state,
        'rows': list(reversed(list(history.values()))),
        'approval_issues': issues,
        'locked_months': sorted(months),
        'tasks': [
            {
                'id': e['id'],
                'source_no': e['data'].get('source_no'),
                'item': e['data'].get('item_name'),
                'unit': e['data'].get('unit'),
                'source_line': e['data'].get('source_line'),
                'partner': e['data'].get('counterparty'),
            }
            for e in entries.values()
            if e['kind'] == 'TASK' and e['data'].get('opening_carry') and not e.get('reversed')
        ],
    }


def q(v, name, zero=True):
    return wh.quantity(v, name, allow_zero=zero)


def fail(msg):
    raise HTTPException(422, msg)


def source_keys(d):
    return [source_key(d), *[source_key(x) for x in d.get('inputs', [])]]


def validate_source(body, history, entries):
    k = source_keys(body)
    if len(set(k)) != len(k):
        fail('同一来源凭证行不能重复用于期初承接')
    for r in history.values():
        if r['id'] != body.get('id') and r['status'] != 'REJECTED' and set(k) & set(source_keys(r)):
            raise HTTPException(409, '来源凭证行已登记，请查期初原单')
    for e in entries.values():
        d = e['data']
        if d.get('source_no') and d.get('source_line') and source_key(d) in k:
            raise HTTPException(409, '已有同来源业务凭证，不能重放历史')
    error = opening_cutoff_error(opening_cutoff_state(entries), body['cutoff'])
    if error:
        raise HTTPException(409, error)


def apply(stock, entries, e):
    d = e['data']
    kind = e['kind']
    if not d.get('opening_carry') or kind not in {'TASK', 'PROCESS_SEND', 'REWORK_SEND', 'PACK_SEND'}:
        return False
    if kind == 'TASK':
        e.update(received_quantity=d['opening_received'], opening_issued=d['opening_issued'])
    else:
        snap = {
            **{
                k: d.get(k, '')
                for k in (
                    'item_code',
                    'item_name',
                    'unit',
                    'process_state',
                    'material_category',
                    'lot',
                    'roll_no',
                    'counterparty',
                    'production_no',
                    'part',
                    'location',
                    'location_id',
                    'release_id',
                )
            },
            'id': e['id'],
            'quantity': d['quantity'],
            'quality_status': 'PENDING_INSPECTION',
            'batch_bucket': 'DEFECT_PENDING' if kind == 'REWORK_SEND' else 'NORMAL',
            'received_on': e['business_date'],
            'last_business_date': e['business_date'],
        }
        e['batch_snapshot'] = snap
        if kind == 'PROCESS_SEND':
            e.update(
                consumed_quantity=d['opening_consumed'],
                raw_returned_quantity=d['opening_returned'],
                returned_quantity='0',
            )
        elif kind == 'REWORK_SEND':
            e.update(
                received_quantity=wh.text(
                    wh.decimal(d['opening_received']) + wh.decimal(d['opening_defective'])
                ),
                closed_quantity='0',
            )
        else:
            e.update(
                received_quantity=d['opening_received'],
                returned_quantity=d['opening_returned'],
                defect_returned_quantity=d['opening_defective'],
                closed_quantity='0',
            )
    entries[e['id']] = e
    return True


def approval_resources(db, stock, entries):
    locations = {r['id']: r for r in warehouse_locations.catalog(db, 'semi') if r['status'] == 'ACTIVE'}
    first_seen = {}
    for batch in stock.values():
        key = physical_key(batch)
        first_seen[key] = min(first_seen.get(key, '9999-12-31'), batch.get('received_on', ''))
    return (
        semi_master.CatalogIndex(semi_master.catalog(db)),
        locations,
        opening_physical_history(entries),
        first_seen,
    )


def prepare(db, body, stock, entries, resources=None):
    if not body['evidence']:
        fail('缺少来源核对依据，只能保留待核草稿')
    kind = body['kind']
    cutoff = body['cutoff']
    records, locations, confirmed, first_seen = resources or approval_resources(db, stock, entries)
    if body['source_date'] > cutoff:
        fail('原凭证日期不能晚于截止日')

    def facts(f):
        if f['source_date'] > cutoff:
            fail('原凭证日期不能晚于开账截止')
        for field, label in (
            ('item_code', '产品编码'),
            ('item_name', '产品名称'),
            ('unit', '原单位'),
            ('process_state', '加工状态'),
            ('lot', '原批号'),
        ):
            if not f.get(field):
                fail('请先补齐' + label)
        unit = semi_master.unit_match(f['unit'], records)
        if not unit:
            fail('请选择已建档的原计量单位')
        errors = []
        product = opening_product(f, records, errors)
        if errors:
            fail('、'.join(errors))
        if product and product.get('unit_code') and product['unit_code'] != unit['code']:
            fail('原单位与产品档案不一致，请核对产品编码和单位')
        f = {**f, 'unit': semi_master.canonical_unit(f['unit'], records)}
        if product:
            f.update(item_code=product['code'], item_name=product['name'])
        return {
            k: f.get(k, '')
            for k in ('source_no', 'source_line', 'item_code', 'item_name', 'unit', 'process_state', 'lot')
        } | {'carry_source_date': f['source_date'], 'quantity': wh.text(q(f['quantity'], '来源数量', False))}

    common = {
        'opening_carry': True,
        'opening_record_id': body['id'],
        'opening_evidence': body['evidence'],
        'source_system': 'OPENING_CARRY',
        'source_version': 'cutoff',
        'production_no': body['production_no'],
        'part': body['part'],
        'reason': body['evidence'],
        'material_category': 'FABRIC',
        'roll_no': '',
        'allocations': [],
        'location': '',
        'location_id': '',
        'batch_id': '',
        'release_id': '',
    }
    if kind == 'FEE':
        target = entries.get(body['task_id'], {})
        if (
            target.get('kind') != 'TASK'
            or not target['data'].get('opening_carry')
            or target['business_date'] != cutoff
        ):
            fail('须关联同一截止的已核加工原单')
        if target.get('reversed'):
            fail('原单已失效')
        status = body['fee_status']
        amount = body['fee_amount']
        if amount:
            from app.services.semi_fees import cash

            try:
                free = wh.decimal(amount) == 0
            except (ValueError, InvalidOperation):
                fail('请填写准确的原报总额')
            amount = format(Decimal(cash(amount, free=free)).quantize(Decimal('.01')), 'f')
        if status == 'UNCONFIRMED' and amount == '':
            fail('未核价请明确财务待核，不能默认零')
        return [
            (
                'F3_OPEN_FEE',
                {
                    **common,
                    'source_no': body['source_no'],
                    'source_line': body['source_line'],
                    'carry_source_date': body['source_date'],
                    'task_id': body['task_id'],
                    'fee_status': status,
                    'amount': amount if amount != '' else None,
                    'quantity': wh.text(q(body['quantity'], '原费用对应数量', False)),
                },
            )
        ]
    data = {**common, **facts(body)}
    if kind in {'STOCK', 'DEFECT'}:
        location = locations.get(body['location_id'])
        if not location:
            fail('实物须选择启用仓位')
        data.update(
            location=location['label'],
            location_id=location['id'],
            location_snapshot=location,
            batch_bucket='NORMAL' if kind == 'STOCK' else 'DEFECT_PENDING',
            label_code='',
            counterparty=body['counterparty'],
        )
        key = physical_key(data)
        if key in confirmed or first_seen.get(key, '9999-12-31') <= cutoff:
            raise HTTPException(409, '实物批次已有库存或已确认期初原证，不得重复开账')
        return [('OPENING', data)]
    received, returned, defective, issued = (
        q(body['received'], '历史累计'),
        q(body['returned'], '历史退回'),
        q(body['defective'], '历史不良'),
        q(body['issued'], '历史已领'),
    )
    total = wh.decimal(data['quantity'])
    if kind == 'PROCESS':
        partner = next(
            (
                r
                for r in records
                if r['id'] == body['partner_id']
                and r['kind'] == 'PARTNER'
                and r.get('partner_type') == 'EXTERNAL_PROCESSOR'
            ),
            None,
        )
        if not partner or not body['production_no'] or not body['inputs']:
            fail('加工须有真实加工方、生产归属和原发投入来源')
        if received > total or issued > received:
            fail('累计点收、已领和计划数量不符')
        data.update(
            task_origin='EXTERNAL',
            semi_processor_id=partner['id'],
            processor_snapshot={k: partner[k] for k in ('id', 'code', 'name')},
            counterparty=partner['name'],
            purpose='期初原单承接',
            due_date=body['due_date'],
            opening_received=wh.text(received),
            opening_issued=wh.text(issued),
        )
        plans = {}
        sends = []
        for f in body['inputs']:
            # The part on the output order does not identify the raw input.
            raw = {**common, **facts(f), 'part': '', 'counterparty': partner['name']}
            sent = wh.decimal(raw['quantity'])
            used = q(f['consumed'], '历史耗用')
            ret = q(f['returned'], '历史余料退回')
            if used + ret > sent:
                fail('原发耗用及退回超过实发')
            raw.update(opening_consumed=wh.text(used), opening_returned=wh.text(ret))
            key = (raw['item_code'], raw['process_state'], raw['unit'])
            if key not in plans:
                plans[key] = {
                    k: raw[k] for k in ('item_code', 'item_name', 'process_state', 'unit', 'quantity')
                }
            else:
                plans[key]['quantity'] = wh.text(wh.decimal(plans[key]['quantity']) + sent)
            sends.append(('PROCESS_SEND', raw))
        data['planned_inputs'] = list(plans.values())
        return [('TASK', data), *sends]
    if not body['counterparty']:
        fail('请输入可核对的原交接实际对方')
    data.update(
        counterparty=body['counterparty'],
        opening_received=wh.text(received),
        opening_defective=wh.text(defective),
        opening_returned=wh.text(returned),
        due_date=body['due_date'],
    )
    if kind == 'REWORK':
        if received + defective > total or returned:
            fail('返修累计良回及不良回须在原送修量内')
        return [('REWORK_SEND', data)]
    if received + returned > total or defective > received:
        fail('包装已签、未签退回、签后不良超原发')
    return [('PACK_SEND', data)]


def perform(db, actor, payload, decision=False):
    kind = 'F3_CARRY_DECISION' if decision else 'F3_CARRY_DRAFT'
    body = payload.model_dump(mode='json')
    signature = wh.digest([kind, actor.id, body])
    try:
        writer = InventoryWriter(db, actor)
        retry = idempotent(db, payload.request_id, signature, kind)
        if retry is not None:
            return retry
        stock, entries = wh.projection(db, 'semi')
        history = rows(entries)
        old = history.get(payload.id)
        if (payload.id and not old) or payload.expected_revision != (old['revision'] if old else 0):
            raise HTTPException(409, '原开账记录已变化，请重开核对')
        if decision:
            if not old or old['status'] != 'DRAFT':
                raise HTTPException(409, '只有待复核草稿可处理')
            result = {
                **old,
                'status': 'POSTED' if payload.approve else 'REJECTED',
                'decision_reason': payload.reason,
                'reviewer': actor.display_name,
                'reviewed_at': writer.now.isoformat(),
                'revision': old['revision'] + 1,
            }
            day = old['cutoff']
            prevent_locked(locked_months(entries.values()), day)
            if payload.approve:
                validate_source(old, history, entries)
                prepared = prepare(db, old, stock, entries)
                refs = []
                task_id = ''
                for index, (k, data) in enumerate(prepared):
                    if k == 'PROCESS_SEND':
                        data['task_id'] = task_id
                    writer.append(
                        stock, entries, k, data, day, uuid5(payload.request_id, str(index)), signature
                    )
                    ref = next(reversed(entries))
                    refs.append(ref)
                    if k == 'TASK':
                        task_id = ref
                result['original_ids'] = refs
        else:
            if old and (old['status'] != 'DRAFT' or old['owner_id'] != actor.id):
                raise HTTPException(409, '仅原经办人可修改待复核草稿')
            if payload.source_date > payload.cutoff or payload.cutoff > writer.now.date():
                fail('按已发生来源及实际截止填写')
            day = body['cutoff']
            prevent_locked(locked_months(entries.values()), day)
            result = {
                **body,
                'id': payload.id or 'OC-' + uuid4().hex[:22],
                'status': 'DRAFT',
                'revision': payload.expected_revision + 1,
                'owner_id': actor.id,
                'owner': actor.display_name,
                'saved_at': writer.now.isoformat(),
            }
            result.pop('request_id', None)
            validate_source(result, history, entries)
        writer.append(
            stock,
            entries,
            kind,
            {'result': result, 'reason': getattr(payload, 'reason', '') or result.get('evidence', '')},
            day,
            payload.request_id,
            signature,
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
