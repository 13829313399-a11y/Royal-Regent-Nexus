"""Read-only rehearsal of a single reversal against a disposable projection."""

from uuid import uuid4

from fastapi import HTTPException

from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import semi_daily_limits, semi_handoffs, semi_outside, semi_stock_controls
from app.services import warehouse_operations as wh
from app.services.semi_flow_reviews import PROCESS_CORRECTIONS


CORRECTABLE = (
    {
        'RECEIPT',
        'ISSUE',
        'RETURN',
        'TRANSFER',
        'PACK_SEND',
        'SEMI_RELEASE',
        'REQUEST',
        'REQUEST_CLOSE',
        'DEFECT_RETURN',
        'OPENING',
    }
    | semi_stock_controls.KINDS
    | PROCESS_CORRECTIONS
)


def review_facts(row):
    """The original rather than editable draft fields determines the quantity being reversed."""
    facts = row['data']
    batch = row.get('batch_snapshot') or {}
    return dict(
        original_id=row['id'],
        original_kind=row['kind'],
        **{
            key: facts.get(key) or batch.get(key, '')
            for key in (
                'source_no',
                'source_line',
                'item_code',
                'item_name',
                'unit',
                'counterparty',
            )
        },
        quantity=facts.get('quantity', ''),
    )


def _simulate(db, payload, stock, entries, daily):
    # Only in-memory entry and balance dictionaries are changed. Never call
    # post(), acquire write locks or add an event on the preview path.
    body = wh.request_body(payload)
    day = body['business_date']
    if payload.business_date > wh.business_now().date():
        raise HTTPException(422, '实际业务日期不能晚于今天')
    original = entries[body['original_id']]
    if original['data'].get('opening_carry'):
        raise HTTPException(409, '截止承接原凭证不可直接冲销历史，请按后续实际业务办理')
    if original.get('reversed'):
        raise HTTPException(409, '原单已冲销，请查原冲销记录')
    entry = dict(
        id='CHECK',
        kind='CORRECTION',
        data=body,
        business_date=day,
        sequence=max((r['sequence'] for r in entries.values()), default=0) + 1,
        actor_name='',
        occurred_at='',
    )
    wh.validate_correction_date(body, entries)
    semi_outside.validate_new(db, 'semi', entries, stock, entry)
    wh.validate_semi_links(stock, entries, entry)
    wh.validate_current_master(db, 'semi', body, stock, entries)
    daily.validate_outbound(entry, stock)
    daily.validate_task_on_day(entry, entries)
    wh.apply_entry(stock, entries, entry, 'semi')
    daily.validate(entry, stock, entries)


def check_application(db, payload):
    # The caller has locked this ledger for the application. Never mutate its
    # snapshot or fingerprint. The supervisor still revalidates at approval.
    daily = semi_daily_limits.SemiDailyLimits(payload.business_date.isoformat())
    stock, entries = wh.projection(db, 'semi', daily)
    _simulate(db, payload, stock, entries, daily)


def _references(target, entries, detail, day):
    ids = {r['id'] for r in detail.get('related', [])} if isinstance(detail, dict) else set()
    source = target['data']
    for dep in semi_handoffs.direct_dependencies(entries, target):
        if not dep.get('reversed') or target['kind'] == 'OPENING':
            ids.add(dep['id'])
        else:
            ids.update(
                r['id'] for r in semi_handoffs.reversal_events(entries, dep) if r['business_date'] > day
            )
    if target['kind'] == 'SEMI_RELEASE':
        ids.update(
            r['id']
            for r in entries.values()
            if r['data'].get('release_id') == target['id']
            and r['kind'] != 'CORRECTION'
            and not r.get('reversed')
        )
    if source.get('release_link_id'):
        ids.add(source['release_link_id'])
    parent = source.get('original_id') or source.get('task_id')
    if parent and entries.get(parent, {}).get('closed'):
        ids.update(
            r['id']
            for r in entries.values()
            if r['kind'] in semi_handoffs.CLOSURES
            and r['data'].get('original_id') == parent
            and not r.get('reversed')
        )
    if source.get('batch_id'):
        ids.update(
            r['id']
            for r in entries.values()
            if r['kind'] == 'STOCKTAKE'
            and r['data'].get('batch_id') == source['batch_id']
            and r['sequence'] > target['sequence']
        )
    return [
        dict(
            id=row['id'],
            kind=row['kind'],
            date=row['business_date'],
            voucher=row['data'].get('source_no') or row['data'].get('task_close_voucher') or '',
            line=row['data'].get('source_line', ''),
            quantity=row['data'].get('quantity', ''),
            unit=row['data'].get('unit', ''),
        )
        for row in reversed(list(entries.values()))
        if row['id'] in ids and row['kind'] not in wh.INTERNAL_RECORDS and row['kind'] != 'COMMAND_ABANDONED'
    ]


def preview(db, original_id, business_date, permissions):
    wh.ensure_schema(db, 'semi')
    day = business_date.isoformat()
    daily = semi_daily_limits.SemiDailyLimits(day)
    stock, entries = wh.projection(db, 'semi', daily)
    target = entries.get(original_id)
    if not target or target['kind'] not in CORRECTABLE:
        raise HTTPException(404, '未找到可核对的半成品仓原单')
    if not permissions['correct'] and not (permissions['operate'] and target['kind'] in PROCESS_CORRECTIONS):
        raise HTTPException(403, '该类凭证需要主管核对')
    version = wh.business_revision('semi', entries.values())
    result = dict(
        original_id=original_id,
        business_date=day,
        revision=version,
        requires_review=not permissions['correct'],
        related=[],
        changes=[],
        message='',
    )
    payload = WarehouseDocumentRequest(
        factory_id=wh.FACTORY,
        request_id=uuid4(),
        expected_revision=version,
        kind='CORRECTION',
        business_date=business_date,
        original_id=original_id,
        reason='只读核对冲销条件',
        confirmed=True,
    )
    before = {key: row['quantity'] for key, row in stock.items()}
    try:
        _simulate(db, payload, stock, entries, daily)
    except HTTPException as exc:
        if exc.status_code not in (409, 422):
            raise
        detail = exc.detail
        info = detail['message'].split('：', 1)[0] if isinstance(detail, dict) else str(detail)
        return {
            **result,
            'allowed': False,
            'message': info,
            'related': _references(target, entries, detail, day),
        }
    result['changes'] = [
        dict(
            location=row.get('location', ''),
            item_code=row['item_code'],
            unit=row['unit'],
            from_quantity=before[key],
            to_quantity=row['quantity'],
        )
        for key, row in stock.items()
        if key in before and wh.decimal(before[key]) != wh.decimal(row['quantity'])
    ]
    return {**result, 'allowed': True}
