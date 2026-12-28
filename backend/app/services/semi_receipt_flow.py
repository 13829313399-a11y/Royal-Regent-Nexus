"""F2 semi-only deliveries, plan changes and attribution; immutable ledger events."""

from copy import deepcopy
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4, uuid5
from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from app.core.time import business_now
from app.schemas.warehouse_operations import SemiReceiptPack
from app.models.warehouse_operations import WarehouseOperation
from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import warehouse_operations as wh, semi_handoffs as h
from app.services.semi_paper import matches_handover, same_paper_party, voucher_key
from app.services.semi_inventory_ledger import prevent_locked, locked_months

ZERO = Decimal(0)
KINDS = {
    'F2_PLAN_CHANGE',
    'F2_DELIVERY',
    'F2_SPLIT',
    'F2_ATTRIBUTION',
    'F2_ATTRIBUTION_REQUEST',
    'F2_ATTRIBUTION_DECISION',
    'F2_REWORK_LINK',
    'F2_OUTSIDE_ATTRIBUTION',
}


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Command(Model):
    factory_id: Literal['huakang-c'] = 'huakang-c'
    request_id: UUID
    expected_revision: int = Field(ge=0)
    business_date: date
    confirmed: bool = False


class DeliveryRow(Model):
    line: str = Field(min_length=1, max_length=128)
    item_code: str = Field(min_length=1, max_length=128)
    item_name: str = Field(min_length=1, max_length=255)
    process_state: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=32)
    part: str = Field(default='', max_length=128)
    production_no: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    auto_line: bool = Field(default=False, exclude_if=lambda v: not v)
    customer_ref: str = Field(default='', max_length=128)
    price_ref: str = Field(default='', max_length=128)
    reported_quantity: str = Field(min_length=1, max_length=32)
    actual_quantity: str = Field(min_length=1, max_length=32)
    receipt_packs: list[SemiReceiptPack] = Field(
        default_factory=list, max_length=100, exclude_if=lambda v: not v
    )
    confirmed_pack_difference: bool = Field(default=False, exclude_if=lambda v: not v)
    location_id: str = Field(min_length=1, max_length=64)
    lot: str = Field(default='', max_length=128)
    origin: Literal['PRODUCTION', 'PURCHASE', 'OUTSIDE', 'INTERNAL', 'OTHER', 'UNKNOWN']
    receipt_class: Literal['NORMAL', 'REWORK'] = 'NORMAL'
    original_id: str = Field(default='', max_length=64)
    supplement_of: str = Field(default='', max_length=64)
    release_id: str = Field(default='', max_length=64)
    still_defective: bool = False
    difference_reason: str = Field(default='', max_length=1000)


class Delivery(Command):
    replace_receipt_id: str = Field(default='', max_length=64, exclude_if=lambda v: not v)
    source_table_month: str = Field(
        default='', pattern=r'^$|^[0-9]{4}-(0[1-9]|1[0-2])$', exclude_if=lambda v: not v
    )
    paper: str = Field(min_length=1, max_length=128)
    sender: str = Field(min_length=1, max_length=255)
    source_department: str = Field(default='', max_length=128)
    rows: list[DeliveryRow] = Field(min_length=1, max_length=100)


class PlanChange(Command):
    release_id: str
    quantity: str
    evidence: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class Allocation(Model):
    release_id: str
    quantity: str


class Attribution(Command):
    original_id: str
    allocations: list[Allocation] = Field(min_length=1, max_length=100)
    evidence: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class OutsideCheck(Model):
    business_date: date
    original_id: str = Field(min_length=1, max_length=64)
    target_task_id: str = Field(min_length=1, max_length=64)


class OutsideAttribution(Command):
    replace_statement_id: str = Field(default='', max_length=64, exclude_if=lambda v: not v)
    supplier_total: str = Field(default='', max_length=32, exclude_if=lambda v: not v)
    original_id: str
    target_task_id: str
    evidence: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class Decision(Command):
    unsettled_unpaid: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    finance_basis: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    original_id: str
    approve: bool
    reason: str = Field(min_length=1, max_length=1000)


class ReworkLink(Command):
    original_id: str
    send_id: str
    reason: str = Field(min_length=1, max_length=1000)


def read_request(db, actor, p, kind):
    sig = wh.digest([kind, str(actor.id), p.model_dump(mode='json')])
    old = db.scalar(
        select(WarehouseOperation).where(
            WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'semi',
            WarehouseOperation.request_id == str(p.request_id),
        )
    )
    if old:
        if old.kind != kind or old.request_hash != sig:
            raise HTTPException(409, '请求号已用于不同内容或人员')
        result = wh.entry_data(old)
        db.rollback()
        return sig, result
    if p.expected_revision != wh.ledger_sequence(db, 'semi'):
        raise HTTPException(409, '账本已变化，请重新读取原单')
    if not p.confirmed or p.business_date > business_now().date():
        raise HTTPException(422, '请核对实际日期并确认')
    return sig, None


def append(db, actor, kind, day, request_id, sig, data, stock, entries):
    seq = wh.ledger_sequence(db, 'semi') + 1
    id = 'SF-' + uuid4().hex[:20]
    now = business_now().isoformat()
    entry = dict(
        id=id,
        kind=kind,
        sequence=seq,
        business_date=day,
        data=deepcopy(data),
        actor_name=actor.display_name,
        occurred_at=now,
    )
    wh.apply_entry(stock, entries, entry, 'semi')
    db.add(
        WarehouseOperation(
            id=id,
            kind=kind,
            factory_id=wh.FACTORY,
            warehouse='semi',
            sequence=seq,
            request_id=str(request_id),
            request_hash=sig,
            business_date=day,
            payload_json=wh.dump(entry['data']),
            actor_id=actor.id,
            actor_name=actor.display_name,
            occurred_at=now,
        )
    )
    db.flush()
    return entry


def begin(db, actor, p, kind):
    wh.ensure_schema(db, 'semi')
    wh.lock_warehouse(db, 'semi')
    sig, old = read_request(db, actor, p, kind)
    if old:
        return sig, old, None, None
    stock, entries = wh.projection(db, 'semi')
    if kind == 'F2_DELIVERY':
        from app.services.semi_period_policy import guard

        guard(entries, {'kind': 'RECEIPT', 'business_date': p.business_date.isoformat(), 'data': {}})
    else:
        prevent_locked(locked_months(entries.values()), p.business_date.isoformat())
    return sig, None, stock, entries


def labels(row):
    return {
        k: row['data'].get(k, '')
        for k in (
            'source_no',
            'source_line',
            'item_code',
            'item_name',
            'process_state',
            'unit',
            'production_no',
            'counterparty',
        )
    }


def match_release(source, target, strict=False):
    a, b = source['data'], target['data']
    if any(a.get(k) != b.get(k) for k in ('item_code', 'unit', 'process_state')):
        raise HTTPException(422, '产品、原单位或工序不符，不得更正实物')
    if a.get('item_name') != b.get('item_name'):
        raise HTTPException(422, '产品名称规格不同，不能按同一实物关联')
    if a.get('part') and a['part'] != b.get('part'):
        raise HTTPException(422, '部位不符')
    if strict:
        paper_order = a.get('receipt_order_ref') or a.get('production_no')
        if paper_order and paper_order != b.get('production_no'):
            raise HTTPException(422, '凭证生产单号与目标不符，须主管核对原件')
        # Explicit evidence required. Unknown is not inferred from a contract or name.
        for x, y in [
            ('part', 'part'),
            ('customer_ref', 'semi_customer'),
            ('price_ref', 'semi_price_reference'),
        ]:
            if not a.get(x) or a[x] != b.get(y):
                raise HTTPException(422, '客户、部位及计价依据须明确相符；缺项先核对')
    # A mismatch is never admitted by the strict direct path. For supervisor
    # requests it is evidence to compare, not an implicit permission to change rates.


def send_identity(entries, row):
    data = row['data']
    batch = row.get('batch_snapshot', {})
    release = entries.get(data.get('release_id') or batch.get('release_id'), {}).get('data', {})
    source = entries.get(batch.get('source_document'), {}).get('data', {})
    return {
        k: (release.get(k) or source.get(k) or data.get(k) or batch.get(k) or '')
        for k in ('production_no', 'part', 'item_name')
    }


def rework_matches(entries, v, sender, parties, *, auto=False):
    rows = []
    for r in entries.values():
        if (
            r['kind'] != 'REWORK_SEND'
            or r.get('reversed')
            or r.get('closed')
            or not matches_handover(
                r['data'].get('counterparty'), sender, parties, r['data'].get('processor_snapshot')
            )
            or h.balance(r, 'received_quantity', 'closed_quantity') <= 0
        ):
            continue
        if any(r['data'].get(k) != getattr(v, k) for k in ('item_code', 'process_state', 'unit')):
            continue
        identity = send_identity(entries, r)
        if any(getattr(v, k, '') and identity[k] and getattr(v, k) != identity[k] for k in identity):
            continue
        if auto and any(
            not getattr(v, k, '') or not identity[k] or getattr(v, k) != identity[k] for k in identity
        ):
            continue
        rows.append(r)
    return rows


def auto_send(entries, v, sender, parties):
    # Quantity is a limit, not an identifying key.
    matches = rework_matches(entries, v, sender, parties, auto=True)
    return matches[0]['id'] if len(matches) == 1 else ''


def _guard_supplement(entries, root, day, cumulative):
    # Today's pending quantity can include stock restored by a later reversal.
    # Check every effective day affected by this backdated receipt, including
    # all rows against this same short delivery in the current transaction.
    cap = max(ZERO, -wh.decimal(root['data'].get('delivery_difference', '0')))
    changes = {day: cumulative}
    prior = {
        r['id']: r
        for r in entries.values()
        if r['kind'] == 'RECEIPT' and r['data'].get('supplement_of') == root['id']
    }
    for row in prior.values():
        when = row['business_date']
        changes[when] = changes.get(when, ZERO) + wh.decimal(row['data']['quantity'])
    for event in entries.values():
        if event['kind'] != 'CORRECTION' or event['data'].get('original_id') not in prior:
            continue
        original = prior[event['data']['original_id']]
        when = event['business_date']
        changes[when] = changes.get(when, ZERO) - wh.decimal(original['data']['quantity'])
    used = ZERO
    for when in sorted(changes):
        used += changes[when]
        if when >= day and used > cap:
            raise HTTPException(
                409,
                f'{when} 累计实际补送超过原差量 {wh.text(cap)} {root["data"]["unit"]}，请核对补送和冲销日期',
            )


def delivery_history(entries):
    from app.services.semi_paper import delivery_groups

    # Keep the original event and lines intact. The current rows are only for
    # the same-paper check in the receipt dialog; the audit log retains every post.
    return [
        {
            **entries[root],
            'reversed_on': group['reversed_on'],
            'reissue_options': group['options'],
            'current_lines': list(group['lines'].values()),
        }
        for root, group in delivery_groups(entries).items()
    ]


def _reissue_target(entries, conflicts, p, day):
    """A new row number or a coincidentally equal quantity never proves a correction."""
    from app.services.semi_paper import delivery_groups

    if not p.replace_receipt_id:
        if conflicts:
            raise HTTPException(409, '同一交接方纸单已登记，请沿原凭证补差或更正，不得另编明细重复收货')
        return None
    if len(p.rows) != 1:
        raise HTTPException(409, '本次只重办已冲销的原行，同趟其他行保留不动')
    candidate = p.rows[0]
    targets = [
        r for r in conflicts if r['kind'] == 'F2_DELIVERY' and not r['data'].get('replaces_delivery_id')
    ]
    if len(targets) != 1:
        raise HTTPException(409, '交接方或原纸单已变化，请重新核对')
    root = targets[0]
    group = delivery_groups(entries)[root['id']]
    if any(
        r['id'] not in group['events']
        and r['id'] not in group['documents']
        and not (r['kind'] == 'CORRECTION' and r['data'].get('original_id') in group['documents'])
        for r in conflicts
    ):
        raise HTTPException(409, '同号凭证还涉及其他收货，请先核对原单')
    option = next((o for o in group['options'] if o['id'] == p.replace_receipt_id), None)
    if not option or option['line'] != candidate.line:
        raise HTTPException(409, '请选同一纸单上已冲销、尚未重办的原行')
    if option['reversed_on'] > day:
        raise HTTPException(409, '重办日期不能早于该行冲销日 ' + option['reversed_on'])
    old = entries[option['id']]['data']
    prior_class = 'REWORK' if old.get('receipt_class', '').startswith('REWORK') else 'NORMAL'
    # A repair return gets its release from the dispatch. Passing that
    # release as a new production receipt would count the goods twice.
    expected_release = candidate.release_id
    if prior_class == 'REWORK' and candidate.original_id:
        send = entries.get(candidate.original_id, {})
        expected_release = send.get('data', {}).get('release_id') or ''
    if (
        not old.get('receipt_group_id')
        or prior_class != candidate.receipt_class
        or (old.get('original_id') or '') != candidate.original_id
        or voucher_key(old.get('receipt_order_ref') or old.get('production_no'))
        != voucher_key(candidate.production_no)
        or candidate.auto_line != (old.get('receipt_line_kind') == 'SYSTEM_SEQUENCE')
        or (old.get('release_id') or '') != expected_release
        or (old.get('supplement_of') or '') != candidate.supplement_of
        or (old.get('receipt_origin') or 'UNKNOWN') != candidate.origin
        or any(
            voucher_key(old.get(k)) != voucher_key(getattr(candidate, k))
            for k in ('item_code', 'item_name', 'process_state', 'unit', 'part')
        )
    ):
        raise HTTPException(409, '重办须沿用原行产品、部位、工序、单位和来源，请核对原纸单')
    return root['id']


def delivery(db, actor, p):
    try:
        sig, old, stock, entries = begin(db, actor, p, 'F2_DELIVERY')
        if old:
            return old
        from app.services.semi_master import catalog, canonical_unit

        units = catalog(db)
        paper_units = [r.unit for r in p.rows]
        for row in p.rows:
            row.unit = canonical_unit(row.unit, units)
        day = p.business_date.isoformat()
        line_keys = [voucher_key(r.line) for r in p.rows]
        from app.services.semi_outside import RECEIVING_KINDS, paper_conflicts

        parties = [m for m in units if m['kind'] == 'PARTNER']
        conflicts = paper_conflicts(
            entries,
            {'data': {'source_no': p.paper}, 'business_date': day},
            kinds=RECEIVING_KINDS | {'F2_DELIVERY'},
            party=p.sender,
            party_rows=parties,
            full_delivery=True,
            include_internal=True,
        )
        replacement = _reissue_target(entries, conflicts, p, day)
        if not all(line_keys) or len(set(line_keys)) != len(line_keys):
            raise HTTPException(422, '同趟交接明细行号不能重复')
        ids = []
        details = []
        supplements, repairs, selected_sends = {}, {}, []
        # First precheck all rows before writing. The transaction is still all-or-none.
        for v in p.rows:
            actual = wh.quantity(v.actual_quantity, '实点数量')
            reported = wh.quantity(v.reported_quantity, '纸单原报数', allow_zero=True)
            if actual != reported and not v.difference_reason:
                raise HTTPException(422, '实点与原报有差，请填写核对依据')
            if v.receipt_class == 'NORMAL' and v.origin in ('OUTSIDE', 'INTERNAL', 'UNKNOWN'):
                matching = [
                    r
                    for r in entries.values()
                    if r['kind'] == 'TASK'
                    and not r.get('reversed')
                    and not r.get('closed')
                    and same_paper_party(
                        r['data'].get('counterparty'), p.sender, parties, r['data'].get('processor_snapshot')
                    )
                    and all(r['data'].get(k) == getattr(v, k) for k in ('item_code', 'process_state', 'unit'))
                    and any(
                        x['kind'] == 'PROCESS_SEND'
                        and not x.get('reversed')
                        and x['data'].get('task_id') == r['id']
                        for x in entries.values()
                    )
                ]
                if v.original_id or matching:
                    raise HTTPException(
                        409, '已有可能匹配的本仓加工原发，请先沿04原任务及到厂点收核对，不得重复首收'
                    )
            if v.supplement_of:
                source = wh.original_for(entries, v.supplement_of, {'RECEIPT'})
                d = source['data']
                if (
                    v.receipt_class != 'NORMAL'
                    or d.get('receipt_class') != 'NORMAL'
                    or not matches_handover(d.get('counterparty'), p.sender, parties)
                    or any(d.get(k) != getattr(v, k) for k in ('item_code', 'unit', 'process_state'))
                ):
                    raise HTTPException(422, '实际补送与原交接产品、单位、工序或交接方不符')
                if d.get('receipt_origin') and v.origin != d['receipt_origin']:
                    raise HTTPException(422, '补送来源与原收货不符')
                for name in ('item_name', 'part', 'customer_ref', 'price_ref', 'production_no'):
                    original = d.get(name) or ''
                    if getattr(v, name) and getattr(v, name) != original:
                        raise HTTPException(422, '补送须沿用原品名规格、部位、客户、计价依据和生产单号')
                    setattr(v, name, original)
                if v.release_id and d.get('release_id') != v.release_id:
                    raise HTTPException(422, '实际补送须沿原收货归属，不得另挂')
                h.related_on_or_before({'business_date': day}, source)
                # Original shortage is read-only; current-day actual supplement does not rewrite a locked original month.
                supplements[source['id']] = supplements.get(source['id'], ZERO) + actual
                _guard_supplement(entries, source, day, supplements[source['id']])
            if v.receipt_class == 'NORMAL' and (v.original_id or v.still_defective):
                raise HTTPException(422, '正常货不得选择返修结果或原送修')
            if v.release_id:
                if v.origin != 'PRODUCTION':
                    raise HTTPException(422, '非生产来源不能以放产补挂代替真实原单')
                rel = wh.original_for(entries, v.release_id, {'SEMI_RELEASE'})
                if v.receipt_class != 'NORMAL':
                    raise HTTPException(422, '返修沿送修原单，不重复首收放产')
                match_release({'data': v.model_dump()}, rel)
                if (rel['data'].get('semi_customer') and v.customer_ref != rel['data']['semi_customer']) or (
                    rel['data'].get('semi_price_reference')
                    and v.price_ref != rel['data']['semi_price_reference']
                ):
                    raise HTTPException(422, '已选放产原单的客户或计价依据不符，请核对')
            ref = ''
            if v.receipt_class == 'REWORK':
                matches = rework_matches(entries, v, p.sender, parties)
                if v.original_id and not any(r['id'] == v.original_id for r in matches):
                    raise HTTPException(422, '原送修与凭证产品、单位、状态、送修方或有效待回不符')
                # A replacement keeps the original dispatch (including an
                # unmatched return). A later dispatch is not its evidence.
                ref = v.original_id or ('' if replacement else auto_send(entries, v, p.sender, parties))
                if ref:
                    repairs[ref] = repairs.get(ref, ZERO) + actual
                    if repairs[ref] > h.balance(entries[ref], 'received_quantity', 'closed_quantity'):
                        raise HTTPException(409, '同趟合计实点超过原送修待回，请逐行核对')
            # Match against the original view the operator reviewed, never against
            # a shrinking set of still-open orders as earlier rows are posted.
            selected_sends.append(ref)
        group_key = str(p.request_id)
        for i, v in enumerate(p.rows):
            # Read fresh transaction projection after previous rows, never reuse stale quota.
            stock, entries = wh.projection(db, 'semi')
            actual = wh.quantity(v.actual_quantity, '实点数量')
            reported = wh.quantity(v.reported_quantity, '纸单原报数', allow_zero=True)
            supplement = entries.get(v.supplement_of, {})
            if supplement:
                prior = sum(
                    (
                        wh.decimal(x['data']['quantity'])
                        for x in entries.values()
                        if x['kind'] == 'RECEIPT'
                        and not x.get('reversed')
                        and x['data'].get('supplement_of') == v.supplement_of
                    ),
                    ZERO,
                )
                if actual > max(
                    ZERO, -wh.decimal(supplement['data'].get('delivery_difference', '0')) - prior
                ):
                    raise HTTPException(409, '累计实际补送超过原差量')
            release_id = v.release_id or supplement.get('data', {}).get('release_id', '')
            matches = rework_matches(entries, v, p.sender, parties) if v.receipt_class == 'REWORK' else []
            ref = selected_sends[i]
            kind = 'REWORK_RETURN' if ref and v.receipt_class == 'REWORK' else 'RECEIPT'
            if ref and (
                not any(r['id'] == ref for r in matches)
                or actual > h.balance(entries[ref], 'received_quantity', 'closed_quantity')
            ):
                raise HTTPException(409, '实点超过有效原送修待回或身份不符')
            classification = (
                'REWORK'
                if kind == 'REWORK_RETURN'
                else 'REWORK_UNLINKED'
                if v.receipt_class == 'REWORK'
                else 'NORMAL'
            )
            payload = WarehouseDocumentRequest(
                factory_id=wh.FACTORY,
                request_id=uuid5(p.request_id, f'line-{i}'),
                expected_revision=wh.business_revision('semi', entries.values()),
                kind=kind,
                business_date=p.business_date,
                source_no=p.paper,
                source_line=v.line,
                item_code=v.item_code,
                item_name=v.item_name,
                process_state=v.process_state,
                unit=v.unit,
                quantity=wh.text(actual),
                counterparty=p.sender,
                location_id=v.location_id,
                lot=v.lot,
                receipt_packs=v.receipt_packs,
                confirmed_pack_difference=v.confirmed_pack_difference,
                original_id=ref,
                release_id=release_id,
                production_no=v.production_no,
                reason=v.difference_reason,
                batch_bucket='DEFECT_PENDING' if kind == 'REWORK_RETURN' and v.still_defective else None,
            )
            metadata = {
                'receipt_group_id': group_key,
                'receipt_origin': v.origin,
                'receipt_class': classification,
                'reported_quantity': wh.text(reported),
                'delivery_difference': wh.text(actual - reported),
                'source_department': p.source_department,
                'part': v.part,
                'receipt_order_ref': v.production_no,
                'receipt_line_kind': 'SYSTEM_SEQUENCE' if v.auto_line else 'SUPPLIED',
                'customer_ref': v.customer_ref,
                'price_ref': v.price_ref,
                'supplement_of': v.supplement_of,
            }
            if replacement:
                metadata['replace_receipt_id'] = p.replace_receipt_id
            if paper_units[i] != v.unit:
                metadata['paper_unit'] = paper_units[i]
            if classification == 'REWORK_UNLINKED' and v.still_defective:
                metadata['batch_bucket'] = 'DEFECT_PENDING'
            if p.source_table_month:
                metadata['semi_source_table_month'] = p.source_table_month
            res = wh.post(db, actor, 'semi', payload, _commit=False, _metadata=metadata)
            ids.append(res['id'])
            details.append(
                dict(
                    id=res['id'],
                    line=v.line,
                    reported=wh.text(reported),
                    actual=wh.text(actual),
                    unit=v.unit,
                    line_kind='SYSTEM_SEQUENCE' if v.auto_line else 'SUPPLIED',
                    difference=wh.text(actual - reported),
                    kind=classification,
                )
            )
        stock, entries = wh.projection(db, 'semi')
        res = append(
            db,
            actor,
            'F2_DELIVERY',
            day,
            p.request_id,
            sig,
            dict(
                source_no=p.paper,
                counterparty=p.sender,
                source_department=p.source_department,
                source_table_month=p.source_table_month,
                document_ids=ids,
                lines=details,
                **(
                    dict(replaces_delivery_id=replacement, replace_receipt_id=p.replace_receipt_id)
                    if replacement
                    else {}
                ),
            ),
            stock,
            entries,
        )
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def plan_change(db, actor, p):
    try:
        sig, old, stock, entries = begin(db, actor, p, 'F2_PLAN_CHANGE')
        if old:
            return old
        day = p.business_date.isoformat()
        row = wh.original_for(entries, p.release_id, {'SEMI_RELEASE'})
        h.related_on_or_before({'business_date': day}, row)
        prevent_locked(locked_months(entries.values()), row['business_date'])
        new = wh.quantity(p.quantity, '新计划', allow_zero=True)
        # The upstream department has already approved the change. A warehouse
        # operator records the evidence; original receipts and orders stay valid.
        if new == wh.decimal(row['data']['quantity']):
            raise HTTPException(409, '计划数量未变，无需重复登记')
        res = append(
            db,
            actor,
            'F2_PLAN_CHANGE',
            day,
            p.request_id,
            sig,
            {
                **labels(row),
                'original_id': row['id'],
                'quantity': wh.text(new),
                'before_quantity': row['data']['quantity'],
                'evidence': p.evidence,
                'reason': p.reason,
            },
            stock,
            entries,
        )
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def _source_lineage_digest(stock, entries, src):
    """Only physical or assignment changes to this receipt can invalidate its review."""
    related = [
        r
        for r in h.dependent_history(entries, src)
        if r['kind'] not in {'F2_ATTRIBUTION_REQUEST', 'F2_ATTRIBUTION_DECISION'}
    ]
    return wh.digest(
        [
            (
                r['id'],
                r.get('reversed', False),
                r['data'].get('release_id', ''),
                r['data'].get('production_no', ''),
                stock.get(r['id'], {}).get('quantity', ''),
                stock.get(r['id'], {}).get('counted_date', ''),
            )
            for r in [src, *related]
        ]
    )


def _check_issue_orders(entries, deps, order):
    for issue in deps:
        if issue['kind'] != 'ISSUE':
            continue
        line = issue['data']
        request = entries.get(line.get('original_id'))
        if not request or request['kind'] != 'REQUEST':
            continue
        requested = request['data'].get('production_no') or ''
        if line.get('borrow_approved') and line.get('review_request_id'):
            same = order == line.get('borrow_source_order') and requested == line.get('borrow_target_order')
        else:
            same = order == requested
        if not same:
            h.dependency_conflict(
                '更正后将与原领料申请或已批借料归属冲突，请先核对原发料',
                [request, issue],
                entries,
            )


def attribution_check(stock, entries, p, strict):
    src = wh.original_for(entries, p.original_id, {'RECEIPT', 'F2_SPLIT'})
    if src.get('attribution_split'):
        raise HTTPException(409, '原凭证已分配至多张放产，请沿各分配批次核对，不能整单重复补挂')
    if src['data'].get('receipt_class') == 'REWORK_LINKED':
        raise HTTPException(409, '回仓已关联原送修，不能作为首次收货改挂其他放产单')
    if src['data'].get('receipt_origin') not in (None, '', 'PRODUCTION', 'UNKNOWN'):
        raise HTTPException(409, '该收货保留实际非生产来源，原接口未接时只能待核真实原单')
    if src['data'].get('receipt_class') == 'REWORK_UNLINKED':
        raise HTTPException(422, '未匹配返修先核对原送修')
    day = p.business_date.isoformat()
    h.related_on_or_before({'business_date': day}, src)
    locks = locked_months(entries.values())
    prevent_locked(locks, src['business_date'], day)
    alloc = p.allocations
    if len({x.release_id for x in alloc}) != len(alloc):
        raise HTTPException(422, '同一放产明细请合并')
    original_qty = wh.decimal(src['data']['quantity'])
    if len(alloc) == 1 and src['data'].get('release_id') == alloc[0].release_id:
        raise HTTPException(409, '原归属未变化，无需重办')
    if sum((wh.quantity(x.quantity, '归属数量') for x in alloc), ZERO) != original_qty:
        raise HTTPException(422, '归属分配须与原实收量完全相符')
    price_changes = []
    for a in alloc:
        target = wh.original_for(entries, a.release_id, {'SEMI_RELEASE'})
        prevent_locked(locks, target['business_date'])
        h.related_on_or_before(src, target)
        match_release(src, target, strict)
    deps = [
        r
        for r in h.dependent_history(entries, src)
        if r['kind'] not in {'F2_ATTRIBUTION_REQUEST', 'F2_ATTRIBUTION_DECISION', 'F2_ATTRIBUTION'}
        and not r.get('reversed')
    ]
    h.require_no_future_related(deps, day, '更正日期早于后续原单', entries)
    if strict and (
        src['data'].get('release_id') or deps or wh.decimal(stock[src['id']]['quantity']) != original_qty
    ):
        raise HTTPException(409, '已关联或已有下游，须由原记录发起主管审批')
    if len(alloc) > 1 and (
        deps or src['data'].get('release_id') or wh.decimal(stock[src['id']]['quantity']) != original_qty
    ):
        raise HTTPException(409, '已经历下游的原单不能拆分归属，先核对原凭证')
    if stock[src['id']].get('counted_date'):
        raise HTTPException(409, '已盘点原批需另核历史，不改既有盘点单')
    if len(alloc) == 1:
        _check_issue_orders(entries, deps, entries[alloc[0].release_id]['data'].get('production_no') or '')
    lineage = {src['id'], *[r['id'] for r in deps]}
    tasks = {r['data'].get('task_id') for r in deps if r['kind'] == 'PROCESS_SEND'}
    for task_id in tasks:
        task = entries[task_id]
        prevent_locked(locks, task['business_date'])
        if task.get('closed') or any(
            r['kind'] == 'PROCESS_SEND'
            and r['data'].get('task_id') == task_id
            and not r.get('reversed')
            and r['id'] not in lineage
            for r in entries.values()
        ):
            raise HTTPException(409, '存在结案或混合加工来源，须独立核对')
        from app.services.semi_fees import projected

        if any(r['task_id'] == task_id and r['confirmed'] for r in projected(entries)):
            raise HTTPException(409, '原委外应付已确认，先整张撤销再核对归属（不改原价）')
        lineage.add(task_id)
    if any(
        stock.get(ref, {}).get('counted_date') or entries.get(ref, {}).get('kind') == 'STOCKTAKE'
        for ref in lineage
    ):
        raise HTTPException(409, '原单关联已过账盘点，保留历史待独立核对')
    for rid in lineage:
        if rid in entries:
            prevent_locked(locks, entries[rid]['business_date'])
    # Production allocation is never authority to change a processor fee.
    return src, lineage, price_changes


def receipt_impact(stock, entries, receipt_id):
    from app.services import semi_attribution_impact

    return semi_attribution_impact.ordinary(stock, entries, receipt_id)


def attribution(db, actor, p):
    try:
        kind = 'F2_ATTRIBUTION_REQUEST'
        sig, old, stock, entries = begin(db, actor, p, kind)
        if old:
            return old
        day = p.business_date.isoformat()
        src, lineage, price_changes = attribution_check(stock, entries, p, False)
        if any(
            r['kind'] == 'F2_ATTRIBUTION_REQUEST'
            and r['data']['original_id'] == src['id']
            and r['data'].get('status') == 'PENDING'
            for r in entries.values()
        ):
            raise HTTPException(409, '原单已有待主管审批')
        direct = (
            not src['data'].get('release_id')
            and len(lineage) == 1
            and not stock[src['id']].get('counted_date')
            and wh.decimal(stock[src['id']]['quantity']) == wh.decimal(src['data']['quantity'])
            and not price_changes
        )
        if direct:
            try:
                attribution_check(stock, entries, p, True)
            except HTTPException:
                direct = False
        body = {
            **labels(src),
            'original_id': src['id'],
            'allocations': [x.model_dump() for x in p.allocations],
            'before_release_id': src['data'].get('release_id', ''),
            'before_production_no': src['data'].get('production_no', ''),
            'lineage_digest': _source_lineage_digest(stock, entries, src),
            'ordinary_impact': receipt_impact(stock, entries, src['id']),
            'evidence': p.evidence,
            'reason': p.reason,
            'fee_change_targets': [x['target_id'] for x in price_changes],
            'fee_change_digest': wh.digest(price_changes),
            'fee_quote_refs': sorted({x['quote_id'] for x in price_changes}),
            'status': 'APPROVED' if direct else 'PENDING',
        }
        if direct:
            execute_attribution(db, actor, p, stock, entries, day, src, lineage)
        res = append(db, actor, kind, day, p.request_id, sig, body, stock, entries)
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def execute_attribution(db, actor, p, stock, entries, day, src, lineage):
    if len(p.allocations) == 1:
        rel = entries[p.allocations[0].release_id]
        body = {
            **labels(src),
            'original_id': src['id'],
            'release_id': rel['id'],
            'quantity': p.allocations[0].quantity,
            'lineage': sorted(lineage),
            'reason': p.reason,
            'evidence': p.evidence,
            'before_release_id': src['data'].get('release_id', ''),
            'before_customer_ref': src['data'].get('customer_ref', ''),
            'before_price_ref': src['data'].get('price_ref', ''),
            'after_customer_ref': rel['data'].get('semi_customer', ''),
            'after_price_ref': rel['data'].get('semi_price_reference', ''),
            'after_production_no': rel['data']['production_no'],
        }
        append(db, actor, 'F2_ATTRIBUTION', day, uuid4(), wh.digest(body), body, stock, entries)
    else:
        for x in p.allocations:
            rel = entries[x.release_id]
            body = {
                **labels(src),
                'original_id': src['id'],
                'release_id': rel['id'],
                'quantity': wh.text(wh.quantity(x.quantity, '分配量')),
                'reason': p.reason,
                'evidence': p.evidence,
                'after_production_no': rel['data']['production_no'],
                'part': rel['data'].get('part', ''),
                'customer_ref': rel['data'].get('semi_customer', ''),
                'price_ref': rel['data'].get('semi_price_reference', ''),
                'receipt_origin': src['data'].get('receipt_origin', ''),
                'source_receipt_id': src['id'],
            }
            append(db, actor, 'F2_SPLIT', day, uuid4(), wh.digest(body), body, stock, entries)


def outside_check(db, p: OutsideCheck):
    # Read-only and limited to the two eligible source documents. The receipt
    # flow, activity log and master catalog keep their own visibility rules.
    wh.ensure_schema(db, 'semi')
    if p.business_date > business_now().date():
        raise HTTPException(422, '实际办理日期不能晚于今天')
    stock, entries = wh.projection(db, 'semi')
    prevent_locked(locked_months(entries.values()), p.business_date.isoformat())
    change = outside_review(stock, entries, p)
    return {
        key: change[key]
        for key in (
            'original_id',
            'target_task_id',
            'source_no',
            'source_line',
            'quantity',
            'unit',
            'before_rate',
            'rate',
            'before_amount',
            'new_amount',
            'billable_quantity',
            'impact',
            'replacement',
        )
        if key in change
    } | dict(revision=wh.ledger_sequence(db, 'semi'), business_date=p.business_date.isoformat())


def outside_review(stock, entries, p):
    from app.services import semi_attribution_impact
    from app.services import semi_fees, semi_outside

    point = wh.original_for(entries, p.original_id, {'PROCESS_RETURN'})
    d = point['data']
    old = semi_outside.task_for(entries, d.get('task_id'))
    target = semi_outside.task_for(entries, p.target_task_id)
    if not d.get('arrival_id') or old['id'] == target['id']:
        raise HTTPException(422, '须选择另一有效原委外明细及原实际点收')
    a, b = old['data'], target['data']
    if (
        any(
            a.get(k) != b.get(k)
            for k in ('item_code', 'item_name', 'unit', 'process_state', 'purpose', 'release_id')
        )
        or a['processor_snapshot']['id'] != b['processor_snapshot']['id']
    ):
        raise HTTPException(409, '目标加工方、实物规格、工序、原单位或放产归属与真实原凭证不符，不能自动改挂')
    if not semi_outside.same_material_source(target, a):
        raise HTTPException(409, '两张独立委外单的生产归属不同，请核对原料和生产单')
    day = p.business_date.isoformat()
    locks = locked_months(entries.values())
    arrival = wh.original_for(entries, d['arrival_id'], {'PROCESS_ARRIVAL'})
    sends = {material_line['send_id'] for material_line in d['processing_allocations']}
    # This correction moves the actual whole physical dispatch/arrival chain, not a detached price.
    links = {
        r['id']
        for r in entries.values()
        if r['kind'] == 'PROCESS_SEND' and not r.get('reversed') and r['data'].get('task_id') == old['id']
    }
    arrivals = {
        r['id']
        for r in entries.values()
        if r['kind'] == 'PROCESS_ARRIVAL' and not r.get('reversed') and r['data'].get('task_id') == old['id']
    }
    points = {
        r['id']
        for r in entries.values()
        if r['kind'] == 'PROCESS_RETURN' and not r.get('reversed') and r['data'].get('task_id') == old['id']
    }
    if links != sends or arrivals != {arrival['id']} or points != {point['id']}:
        raise HTTPException(409, '原任务存在其他实发/到厂/点收，须独立分配核实；不自动搬移混合链')
    if any(
        r['kind'] == 'RETURN' and not r.get('reversed') and r['data'].get('original_id') in sends
        for r in entries.values()
    ):
        raise HTTPException(409, '已退原料的混合委外链须另核，不能自动转挂')
    if any(
        r['kind'] in ('PROCESS_SEND', 'PROCESS_ARRIVAL', 'PROCESS_RETURN')
        and not r.get('reversed')
        and r['data'].get('task_id') == target['id']
        for r in entries.values()
    ):
        raise HTTPException(409, '目标委外已有交接，请先独立核对原料与待回，不能重叠挂接')
    for sendid in sends:
        h.related_on_or_before(entries[sendid], target)
        send = entries[sendid]
        lim = next(
            (
                wh.decimal(material_line['quantity'])
                for material_line in b.get('planned_inputs', [])
                if semi_outside.input_key(material_line) == semi_outside.input_key(send['data'])
            ),
            ZERO,
        )
        used = sum(
            (
                wh.decimal(entries[x]['data']['quantity'])
                for x in sends
                if semi_outside.input_key(entries[x]['data']) == semi_outside.input_key(send['data'])
            ),
            ZERO,
        )
        if used > lim:
            raise HTTPException(409, '真实原料发出量超过目标计划投入')
    dependencies = h.dependent_history(entries, point)
    if any(
        r['kind']
        not in {
            'ISSUE',
            'RETURN',
            'TRANSFER',
            'F2_ATTRIBUTION_REQUEST',
            'F2_ATTRIBUTION_DECISION',
            'F2_OUTSIDE_ATTRIBUTION',
        }
        and not r.get('reversed')
        for r in dependencies
    ):
        raise HTTPException(409, '已有加工、返修、盘点或其他复杂下游，须独立核对')
    scope_ids = {
        old['id'],
        target['id'],
        point['id'],
        arrival['id'],
        *sends,
        *[r['id'] for r in dependencies],
    }
    for ref in scope_ids:
        if ref in entries:
            prevent_locked(locks, entries[ref]['business_date'])
            h.related_on_or_before({'business_date': day}, entries[ref])
        if stock.get(ref, {}).get('counted_date'):
            raise HTTPException(409, '原实物已盘点，不改既有历史')
    fees = semi_fees.projected(entries)
    prior = next((r for r in fees if r['id'] == point['id']), None)
    if (
        not prior
        or prior['amount'] is None
        or any(
            r['id'] != point['id']
            and r['task_id'] in (old['id'], target['id'])
            and (r['confirmed'] or r['kind'] in ('REWORK', 'DEDUCTION'))
            and not r['reversed']
            for r in fees
        )
    ):
        raise HTTPException(409, '原委外费用待核或仍有其他确认、返修或赔偿关联，请先核对原单费用')
    if prior.get('disputed'):
        raise HTTPException(409, '这笔加工费正在暂挂，请先核实争议结果，不能通过改挂取消暂挂')
    # The original quantity and the ORIGINAL frozen target task quote must be known.
    snap = next(
        (
            semi_fees.result(r)
            for r in entries.values()
            if r['kind'] == 'SEMI_FEE_SNAPSHOT' and semi_fees.result(r)['fee_task_id'] == target['id']
        ),
        None,
    )
    if not snap or snap.get('rate') is None or not snap.get('quote_id'):
        raise HTTPException(409, '目标委外原开单报价待核，禁止自动变价')
    billable = min(wh.decimal(d['quantity']), wh.decimal(b['quantity']))
    if day < max(
        [
            prior['price_date'],
            *[
                r['business_date']
                for r in semi_fees.active_fee_rows(entries)
                if semi_fees.result(r).get('target_id') == point['id']
                or point['id'] in semi_fees.result(r).get('target_ids', [])
            ],
        ]
    ):
        raise HTTPException(409, '更正日早于原费用动作')
    review = dict(
        original_id=point['id'],
        before_task_id=old['id'],
        target_task_id=target['id'],
        before_task_no=a['source_no'],
        target_task_no=b['source_no'],
        arrival_id=arrival['id'],
        send_ids=sorted(sends),
        quantity=d['quantity'],
        before_rate=prior['rate'],
        before_amount=prior['amount'],
        rate=snap['rate'],
        quote_id=snap['quote_id'],
        billable_quantity=wh.text(billable),
        new_amount=semi_attribution_impact.external_amount(billable, snap['rate']),
        unit=d['unit'],
        source_no=d['source_no'],
        source_line=d['source_line'],
    )

    review['impact'] = semi_attribution_impact.describe(stock, entries, review)
    if prior['confirmed']:
        from app.services import semi_statement_change

        review['replacement'] = semi_statement_change.describe(
            entries, fees, prior, review['new_amount'], day
        )
    return review


def outside_attribution(db, actor, p):
    try:
        sig, prior, stock, entries = begin(db, actor, p, 'F2_ATTRIBUTION_REQUEST')
        if prior:
            return prior
        from app.services import semi_statement_change

        review = outside_review(stock, entries, p)
        semi_statement_change.validate_request(review, p)
        if any(
            r['kind'] == 'F2_ATTRIBUTION_REQUEST'
            and r['data'].get('original_id') == p.original_id
            and r['data'].get('status') == 'PENDING'
            for r in entries.values()
        ):
            raise HTTPException(409, '已有待审批原单')
        body = {
            **review,
            'scope': 'OUTSIDE',
            'outside_digest': wh.digest(review),
            'allocations': [],
            'evidence': p.evidence,
            'reason': p.reason,
            'status': 'PENDING',
        }
        res = append(
            db,
            actor,
            'F2_ATTRIBUTION_REQUEST',
            p.business_date.isoformat(),
            p.request_id,
            sig,
            body,
            stock,
            entries,
        )
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def _own_requests(actor):
    return select(WarehouseOperation.id).where(
        WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'semi',
        WarehouseOperation.kind == 'F2_ATTRIBUTION_REQUEST',
        WarehouseOperation.actor_id == actor.id,
    )


def _outside_review_state(stock, entries, data, day):
    check = OutsideCheck(
        business_date=day, original_id=data['original_id'], target_task_id=data['target_task_id']
    )
    review = outside_review(stock, entries, check)
    # Applications from before the impact snapshot retain their original
    # document and price checks. New ones also bind all downstream quantities.
    previous = review if 'impact' in data else {k: v for k, v in review.items() if k != 'impact'}
    return review, wh.digest(previous) != data['outside_digest']


def _current_status(stock, entries, row):
    data = row['data']
    if data.get('status') != 'PENDING':
        return {}
    if data.get('scope') != 'OUTSIDE':
        original = entries.get(data['original_id'])
        stale = not original or data.get('lineage_digest') != _source_lineage_digest(stock, entries, original)
        if stale or not data.get('ordinary_impact'):
            current = receipt_impact(stock, entries, data['original_id'])
            result = {'stale': True} if stale else {}
            previous = data.get('ordinary_impact')
            if current and not previous:
                # Existing requests lack a frozen impact. Only show live facts, labelled as such.
                result['live_impact'] = current
            if current and previous and any(previous.get(k) != current[k] for k in ('issued', 'on_hand')):
                result['current_quantities'] = {k: current[k] for k in ('issued', 'on_hand')}
            return result
        return {}
    try:
        review, stale = _outside_review_state(stock, entries, data, business_now().date())
    except HTTPException as exc:
        if exc.status_code not in (404, 409, 422):
            raise
        return {'stale': True}
    if not stale:
        return {}
    previous, current = data.get('impact', {}), review['impact']
    # Only pass the two physical quantities. Never expose the price or a
    # linkage digest through the common application/history response.
    keys = ('issued', 'on_hand')
    if previous and any(previous.get(k) != current[k] for k in keys):
        return {'stale': True, 'current_quantities': {k: current[k] for k in keys}}
    return {'stale': True}


def requests_for_review(db, actor, entries, stock):
    # The requester can see the reason for this decision even after resubmission.
    # The login and underlying principal identifier stay on the server.
    mine = set(db.scalars(_own_requests(actor)))
    results = {
        row['data']['original_id']: {
            'actor_name': row['actor_name'],
            'business_date': row['business_date'],
            'occurred_at': row['occurred_at'],
            'reason': row['data']['reason'],
        }
        for row in entries.values()
        if row['kind'] == 'F2_ATTRIBUTION_DECISION'
    }
    return [
        {
            **row,
            'data': {k: v for k, v in row['data'].items() if k != 'lineage_digest'},
            'mine': row['id'] in mine,
            **_current_status(stock, entries, row),
            'decision': results.get(row['id']),
        }
        for row in entries.values()
        if row['kind'] == 'F2_ATTRIBUTION_REQUEST'
    ]


def decision(db, actor, p, can_price=False):
    try:
        sig, old, stock, entries = begin(db, actor, p, 'F2_ATTRIBUTION_DECISION')
        if old:
            return old
        request = wh.original_for(entries, p.original_id, {'F2_ATTRIBUTION_REQUEST'})
        if request['data']['status'] != 'PENDING':
            raise HTTPException(409, '原申请已办理')
        if p.approve and db.scalar(_own_requests(actor).where(WarehouseOperation.id == request['id'])):
            raise HTTPException(403, '不能批准本人申请，请交由其他有权主管核对')
        day = p.business_date.isoformat()
        h.related_on_or_before({'business_date': day}, request)
        d = request['data']
        if (p.unsettled_unpaid or p.finance_basis) and (not p.approve or d.get('scope') != 'OUTSIDE'):
            raise HTTPException(422, '仅可在核准整张委外账单更正时提供财务核实依据')
        if p.approve and d.get('scope') == 'OUTSIDE':
            if not can_price:
                raise HTTPException(403, '委外金额影响更正须主管且有原费用核价权限')
            review, stale = _outside_review_state(stock, entries, d, p.business_date)
            if stale:
                raise HTTPException(409, '委外单、价格、领用或结余已变化，请驳回后重新核对')
            from app.services import semi_statement_change

            semi_statement_change.revoke(db, actor, entries, request, p)
            body = {**review, 'request_id': request['id'], 'reason': p.reason, 'evidence': d['evidence']}
            append(db, actor, 'F2_OUTSIDE_ATTRIBUTION', day, uuid4(), wh.digest(body), body, stock, entries)
            from app.services import semi_fees

            val = dict(
                target_id=d['original_id'],
                fee_task_id=d['target_task_id'],
                quote_id=review['quote_id'],
                before_rate=review['before_rate'],
                before_amount=review['before_amount'],
                amount=review['rate'],
                free=Decimal(review['rate']) == 0,
                reason=p.reason,
                business_date=day,
                attribution_request_id=request['id'],
            )
            price = semi_fees.append(db, actor, 'SEMI_FEE_REASSIGN_PRICE', day, uuid4(), wh.digest(val), val)
            entries[price['id']] = price
            semi_statement_change.reconfirm(db, actor, entries, request, p, review)
        elif p.approve:
            if _current_status(stock, entries, request).get('stale'):
                raise HTTPException(409, '原收货的归属、结余或下游单据已变化，请驳回后重新核对')
            change = Attribution(
                factory_id=wh.FACTORY,
                request_id=p.request_id,
                expected_revision=p.expected_revision,
                business_date=p.business_date,
                confirmed=True,
                original_id=d['original_id'],
                allocations=d['allocations'],
                evidence=d['evidence'],
                reason=d['reason'],
            )
            src, lineage, price_changes = attribution_check(stock, entries, change, False)
            if src['data'].get('release_id', '') != d['before_release_id']:
                raise HTTPException(409, '原归属已变化，请重新申请')
            if (
                [x['target_id'] for x in price_changes] != d.get('fee_change_targets', [])
                or sorted({x['quote_id'] for x in price_changes}) != d.get('fee_quote_refs', [])
                or wh.digest(price_changes) != d.get('fee_change_digest', wh.digest([]))
            ):
                raise HTTPException(409, '待对账明细或报价依据已变化，请重新申请')
            if price_changes:
                raise HTTPException(409, '生产归属不允许改委外价格；须另按真实委外原单调整')
            execute_attribution(db, actor, change, stock, entries, day, src, lineage)
            from app.services import semi_fees

            for value in price_changes:
                value = {
                    **value,
                    'reason': p.reason,
                    'business_date': day,
                    'attribution_request_id': request['id'],
                }
                semi_fees.append(db, actor, 'SEMI_FEE_REASSIGN_PRICE', day, uuid4(), wh.digest(value), value)
                db.flush()
        res = append(
            db,
            actor,
            'F2_ATTRIBUTION_DECISION',
            day,
            p.request_id,
            sig,
            {
                **labels(request),
                'original_id': request['id'],
                'status': 'APPROVED' if p.approve else 'REJECTED',
                'reason': p.reason,
            },
            stock,
            entries,
        )
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def rework_link(db, actor, p):
    try:
        sig, old, stock, entries = begin(db, actor, p, 'F2_REWORK_LINK')
        if old:
            return old
        from app.services.semi_master import catalog

        parties = [m for m in catalog(db) if m['kind'] == 'PARTNER']
        src = wh.original_for(entries, p.original_id, {'RECEIPT'})
        send = wh.original_for(entries, p.send_id, {'REWORK_SEND'})
        if src['data'].get('receipt_class') != 'REWORK_UNLINKED':
            raise HTTPException(409, '仅未匹配返修可补关联')
        if (
            h.dependent_history(entries, src)
            or not send
            or send.get('closed')
            or not matches_handover(
                send['data'].get('counterparty'),
                src['data'].get('counterparty'),
                parties,
                send['data'].get('processor_snapshot'),
            )
            or any(src['data'].get(k) != send['data'].get(k) for k in ('item_code', 'unit', 'process_state'))
        ):
            raise HTTPException(409, '原送修不符或收货已有下游，请核对')
        identity = send_identity(entries, send)
        if (
            any(
                src['data'].get(k) and identity[k] and src['data'][k] != identity[k]
                for k in ('production_no', 'part', 'item_name')
            )
            or src['data'].get('receipt_order_ref')
            and identity['production_no']
            and src['data']['receipt_order_ref'] != identity['production_no']
        ):
            raise HTTPException(409, '待关联凭证的生产单、部位或规格与原送修不符')
        if wh.decimal(src['data']['quantity']) > h.balance(send, 'received_quantity', 'closed_quantity'):
            raise HTTPException(409, '超过原送修待回')
        day = p.business_date.isoformat()
        prevent_locked(locked_months(entries.values()), src['business_date'], send['business_date'])
        h.related_on_or_before({'business_date': day}, src)
        h.related_on_or_before(src, send)
        from app.services.semi_period_policy import period

        prevent_locked(locked_months(entries.values()), period(src) + '-01', period(send) + '-01')
        h.check_repair_link_quantity(entries, send, src)
        res = append(
            db,
            actor,
            'F2_REWORK_LINK',
            day,
            p.request_id,
            sig,
            {
                **labels(src),
                'original_id': src['id'],
                'send_id': send['id'],
                'quantity': src['data']['quantity'],
                'reason': p.reason,
            },
            stock,
            entries,
        )
        db.commit()
        return res
    except Exception:
        db.rollback()
        raise


def apply(stock, entries, entry):
    d = entry['data']
    kind = entry['kind']
    id = entry['id']
    if kind not in KINDS:
        return False
    if kind == 'F2_PLAN_CHANGE':
        row = entries[d['original_id']]
        row['data']['quantity'] = d['quantity']
        row['plan_changed'] = True
        row['plan_change_id'] = id
    elif kind == 'F2_SPLIT':
        root = stock[d['original_id']]
        q = wh.decimal(d['quantity'])
        h.adjust(root, 'quantity', -q)
        h.adjust(root, 'inbound_quantity', -q)
        if wh.decimal(root['quantity']) < 0:
            raise HTTPException(409, '归属数量超过原库存')
        row = deepcopy(root)
        row.update(
            id=id,
            quantity=d['quantity'],
            release_id=d['release_id'],
            production_no=d['after_production_no'],
            original_batch_id=root['original_batch_id'],
            source_document=root['source_document'],
            inbound_quantity=d['quantity'],
            outbound_quantity='0',
            attribution_id=id,
        )
        stock[id] = row
        d['production_no'] = d['after_production_no']
        d['receipt_class'] = 'NORMAL'
        row.update({k: d[k] for k in ('part', 'customer_ref', 'price_ref') if k in d})
        entries[d['original_id']]['attribution_split'] = True
    elif kind == 'F2_ATTRIBUTION':
        rel = entries[d['release_id']]
        identity = dict(
            release_id=rel['id'],
            production_no=rel['data']['production_no'],
            release_link_date=entry['business_date'],
            release_link_id=id,
        )
        if rel['data'].get('semi_customer'):
            identity['customer_ref'] = rel['data']['semi_customer']
        if rel['data'].get('semi_price_reference'):
            identity['price_ref'] = rel['data']['semi_price_reference']
        for ref in d['lineage']:
            if ref in entries:
                entries[ref]['data'].update(identity)
                if entries[ref].get('batch_snapshot'):
                    entries[ref]['batch_snapshot'].update(identity)
            if ref in stock:
                stock[ref].update(identity)
    elif kind == 'F2_OUTSIDE_ATTRIBUTION':
        point = entries[d['original_id']]
        old = entries[d['before_task_id']]
        target = entries[d['target_task_id']]
        q = wh.decimal(d['quantity'])
        h.adjust(old, 'received_quantity', -q)
        h.adjust(target, 'received_quantity', q)
        for ref in [point['id'], d['arrival_id'], *d['send_ids']]:
            row = entries[ref]
            row['data'].update(task_id=target['id'], outside_attribution_id=id, original_task_id=old['id'])
        point['data']['fee_billable_quantity'] = d['billable_quantity']
        # Carry the corrected task to the existing physical stock including
        # any split across bins. Do not alter the original movement documents.
        for batch in stock.values():
            if batch.get('original_batch_id') == point['id'] or batch.get('id') == point['id']:
                batch.update(outside_attribution_id=id, original_task_id=old['id'], task_id=target['id'])
    elif kind == 'F2_ATTRIBUTION_DECISION':
        entries[d['original_id']]['data']['status'] = d['status']
    elif kind == 'F2_REWORK_LINK':
        src = entries[d['original_id']]
        send = entries[d['send_id']]
        h.adjust(send, 'received_quantity', wh.decimal(d['quantity']))
        src['data'].update(receipt_class='REWORK_LINKED', rework_link_id=id)
        src['rework_send_id'] = send['id']
        stock[src['id']]['receipt_class'] = 'REWORK_LINKED'
        send.setdefault('linked_rework_receipts', []).append(src['id'])
        if send['data'].get('production_no'):
            identity = {'production_no': send['data']['production_no']}
            if send['data'].get('release_id'):
                identity['release_id'] = send['data']['release_id']
            src['data'].update(identity)
            stock[src['id']].update(identity)
    entries[id] = entry
    return True
