"""Business dates, monthly cutoffs, source dependencies and transaction fences."""
import json
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import inspect, select

from app.core.time import business_now
from app.models.fabric_periods import FabricPeriodEvent
from app.models.fabric_receiving import FabricReceipt
from app.services import fabric_month_archives
from app.services.fabric_procurement import FACTORY, lock_factory
from app.services.fabric_procurement_parser import digest, dump

MONTH = r'^20[0-9]{2}-(0[1-9]|1[0-2])$'
INBOUND = {'RECEIPT', 'RETURN', 'SUPPLIER_REPLACEMENT', 'FABRIC_MANUAL_RECEIPT', 'SUB_PRICE'}
OUTBOUND = {'ISSUE', 'SUPPLIER_RETURN', 'SUB_REWORK'}
TRACKED = INBOUND | OUTBOUND | {
    'TRANSFER', 'OPENING', 'OPENING_IMPORT', 'STOCKTAKE', 'FABRIC_STOCK_POLICY',
    'FABRIC_RECEIPT_METADATA', 'FABRIC_PURCHASE_LINK', 'CORRECTION', 'SUB_ACTION', 'LOCATION_BIND',
}
REPORT_RATES = {'HKD': 'hkd_to_cny', 'USD': 'usd_to_cny'}
DEFAULTS = dict(inbound_day=28, outbound_day=28, hkd_to_cny=None, usd_to_cny=None, budget_amount=None, budget_currency='CNY')


class ReviewPosition(BaseModel):
    # Diagnostics only. Never used as an authority for locking or request replay.
    sequence: int = Field(ge=0)
    receipt_at: str = Field(max_length=40)
    receipt_ids: list[str]


class LockReviewQuery(BaseModel):
    factory_id: str
    month: str = Field(pattern=MONTH)
    position: ReviewPosition | None = None


class PeriodCommand(BaseModel):
    factory_id: str
    month: str = Field(pattern=MONTH)
    expected_revision: int = Field(ge=0)
    request_id: UUID
    reason: str = Field(default='', max_length=500)
    review_token: str = Field(default='', max_length=64)


class Parameters(PeriodCommand):
    inbound_day: int = Field(ge=1, le=31)
    outbound_day: int = Field(ge=1, le=31)
    hkd_to_cny: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=6)
    usd_to_cny: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=6)
    budget_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    budget_currency: Literal['CNY', 'HKD', 'USD'] = 'CNY'
    preview_token: str = Field(default='', max_length=64)


def next_month(month):
    year, m = map(int, month.split('-'))
    return f'{year + (m == 12):04d}-{m % 12 + 1:02d}'


def ready(db):
    return inspect(db.connection()).has_table(FabricPeriodEvent.__tablename__)


class Periods:
    def __init__(self, events=(), *, available=True):
        self.available = available
        self.settings = {}
        self.revisions = {}
        self.locked = set()
        self.history = {}
        for event in events:
            month = event.month
            data = json.loads(event.payload_json)
            self.revisions[month] = event.revision
            self.history.setdefault(month, []).append({
                'revision': event.revision, 'action': event.action, 'actor_name': event.actor_name,
                'occurred_at': event.occurred_at, 'reason': data.get('reason', ''),
                'settings': data.get('settings'), 'affected': data.get('affected', []),
            })
            if event.action == 'SETTINGS':
                self.settings[month] = data['settings']
            elif event.action == 'LOCK':
                self.history[month][-1]['has_archive'] = bool(data.get('archive_sha256'))
                self.locked.add(month)
            else:
                self.locked.discard(month)
        self.latest_lock = max(self.locked, default='')

    def view(self, month):
        return {**DEFAULTS, **self.settings.get(month, {}), 'month': month, 'revision': self.revisions.get(month, 0),
                'locked': month in self.locked, 'latest_lock': self.latest_lock, 'available': self.available}

    def date_month(self, day, kind):
        month = day[:7]
        if kind in {'OPENING', 'OPENING_IMPORT'}:
            return month
        if kind not in TRACKED:
            return month
        settings = self.settings.get(month, DEFAULTS)
        cutoff = settings['inbound_day' if kind in INBOUND else 'outbound_day']
        return next_month(month) if int(day[8:10]) > cutoff else month

    def guard(self, *months):
        first = min(filter(None, months), default='')
        if first and first <= self.latest_lock:
            if first in self.locked:
                raise HTTPException(409, f'{first} 已锁月，请由主管填因解锁后办理')
            raise HTTPException(409, f'改账会改写已锁月 {self.latest_lock} 的期初余额，请由主管填因解锁后办理')


def load(db):
    if not ready(db):
        return Periods(available=False)
    query = select(FabricPeriodEvent).where(FabricPeriodEvent.factory_id == FACTORY).order_by(
        FabricPeriodEvent.month, FabricPeriodEvent.revision)
    return Periods(db.scalars(query))


def links(entry, stock, entries):
    body, kind = entry['data'], entry['kind']
    batches = [body.get('batch_id'), *body.get('root_ids', ())]
    vouchers = []
    if kind in {'SUPPLIER_RETURN', 'RETURN', 'SUPPLIER_REPLACEMENT', 'CORRECTION'}:
        vouchers.append(body.get('original_id'))
    if kind in {'RECEIPT', 'RETURN', 'SUB_REWORK'}:
        batches.extend(body.get('subcontract_source_ids', ()))
        vouchers.extend((body.get('subcontract_receipt_id'), body.get('subcontract_issue_id'), body.get('subcontract_rework_source_id')))
        attribution = body.get('subcontract_attribution') or {}
        vouchers.extend(attribution.get('sources', ()))
    if kind == 'FABRIC_MANUAL_RECEIPT':
        vouchers.extend(body.get('operation_ids', ()))
    if kind == 'SUB_ACTION':
        vouchers.extend((body.get('stock_id'), body.get('target_id')))
        if body.get('kind') == 'CLOSE':
            vouchers.extend(row['id'] for row in entries.values()
                            if row['kind'] == 'SUB_ACTION' and row['data'].get('order_id') == body.get('order_id'))
    if kind == 'FABRIC_PURCHASE_LINK':
        vouchers.extend(body.get('operation_ids', ()))
    for key in dict.fromkeys([*batches, *vouchers]):
        if key in stock and stock[key].get('accounting_month'):
            yield stock[key]['accounting_month']
            if valuation_month := stock[key].get('valuation_accounting_month'):
                yield valuation_month
        if key in entries and entries[key].get('accounting_month'):
            yield entries[key]['accounting_month']
        elif key and key.startswith('FR-'):
            month = next((row['accounting_month'] for row in stock.values()
                          if row.get('receipt_origin', {}).get('id') == key[3:]), '')
            if month:
                yield month


def changes_origin(entry):
    kind, body = entry['kind'], entry['data']
    return (kind in {'CORRECTION', 'FABRIC_RECEIPT_METADATA', 'FABRIC_PURCHASE_LINK'}
            or kind == 'FABRIC_STOCK_POLICY' and (body.get('action') == 'PRICE' or bool(body.get('impairment')))
            or kind == 'SUB_ACTION' and body.get('kind') == 'VOID')


def assign(periods, entry, stock, entries, *, writing=False, original_months=()):
    kind, day = entry['kind'], entry['business_date']
    source_months = list(links(entry, stock, entries)) if kind in TRACKED else []
    effective_kind = kind
    if kind == 'CORRECTION':
        original = entry['data'].get('original_id', '')
        effective_kind = entries.get(original, {}).get('kind') or ('RECEIPT' if original.startswith('FR-') else kind)
    month = max(periods.date_month(day, effective_kind), *source_months) if source_months else periods.date_month(day, effective_kind)
    if writing and kind in TRACKED:
        # Corrections may change historical evidence as well as the new posting.
        changed_origins = source_months if changes_origin(entry) else ()
        periods.guard(month, *changed_origins, *original_months)
        if kind in OUTBOUND | {'TRANSFER'}:
            batch = stock.get(entry['data'].get('batch_id'), {})
            if day < batch.get('valuation_price_date', ''):
                raise HTTPException(409, '实际日期早于该批次最近一次调价，请先核对调价日期及原凭证')
    entry['accounting_month'] = month
    return month


def intake(db, day):
    periods = load(db)
    month = periods.date_month(day, 'RECEIPT')
    periods.guard(month)
    return month


def settings_for(command):
    return {key: command.model_dump(mode='json')[key] for key in DEFAULTS}


def changed_vouchers(db, periods, command):
    from app.services import warehouse_operations as wh

    modified = Periods()
    modified.settings = {**periods.settings, command.month: settings_for(command)}
    old, new = periods.view(command.month), modified.view(command.month)
    if all(old[key] == new[key] for key in ('inbound_day', 'outbound_day')):
        return []
    changed = []
    _, entries = wh.projection(db, 'fabric', periods=periods)
    _, other_entries = wh.projection(db, 'fabric', periods=modified)
    for identifier, date in db.execute(select(FabricReceipt.id, FabricReceipt.receipt_date).where(
            FabricReceipt.factory_id == FACTORY, FabricReceipt.receipt_date.startswith(command.month))):
        start = periods.date_month(date, 'RECEIPT')
        end = modified.date_month(date, 'RECEIPT')
        if start != end:
            changed.append(dict(id=identifier, kind='RECEIPT', date=date, before=start, after=end,
                                target='RECEIPT', target_id=identifier))
    for identifier, entry in entries.items():
        if entry['kind'] not in TRACKED or entry['data'].get('manual_receipt_id'):
            continue
        start, end = entry['accounting_month'], other_entries[identifier]['accounting_month']
        if start != end:
            changed.append(dict(id=identifier, kind=entry['kind'], date=entry['business_date'],
                                before=start, after=end, **voucher_link(entry)))
    return sorted(changed, key=lambda row: (row['date'], row['id']))


def voucher_link(entry):
    body, kind = entry['data'], entry['kind']
    if kind in {'SUB_ACTION', 'SUB_PRICE'} or body.get('subcontract_order_id'):
        return dict(target='SUBCONTRACT', target_id=body.get('order_id') or body['subcontract_order_id'])
    if kind in {'FABRIC_MANUAL_RECEIPT', 'RECEIPT'}:
        return dict(target='RECEIPT', target_id=body.get('manual_receipt_id') or entry['id'])
    if kind in {'OPENING', 'OPENING_IMPORT', 'STOCKTAKE'}:
        return dict(target='SETUP', target_id=body.get('stocktake_id') or body.get('import_id') or entry['id'])
    if kind == 'FABRIC_STOCK_POLICY':
        return dict(target='ACTIVITY', target_id=entry['id'])
    if kind in {'FABRIC_RECEIPT_METADATA', 'FABRIC_PURCHASE_LINK'}:
        identifier = body.get('receipt_id') or body.get('manual_receipt_id') or next(iter(body.get('operation_ids', ())), entry['id'])
        return dict(target='RECEIPT', target_id=identifier)
    return dict(target='OPERATIONS', target_id=entry['id'])


def preview(db, command, *, periods=None):
    periods = periods or load(db)
    require_ready(periods)
    check_revision(periods, command)
    affected = changed_vouchers(db, periods, command)
    blocked = ''
    try:
        periods.guard(command.month, *(min(row['before'], row['after']) for row in affected))
    except HTTPException as error:
        blocked = error.detail
    return dict(token=digest([command.month, command.expected_revision, settings_for(command), affected]),
                affected=affected, blocked=blocked)


def require_ready(periods):
    if not periods.available:
        raise HTTPException(503, '月结数据库尚未升级，请先执行布料仓账期迁移')


def check_revision(periods, command):
    if periods.revisions.get(command.month, 0) != command.expected_revision:
        raise HTTPException(409, '月结参数或锁月状态已变更，请刷新后重新核对')


def request_committed(db, actor, request_id):
    if not ready(db):
        raise HTTPException(503, '月结数据库尚未升级，请先执行布料仓账期迁移')
    entry = db.get(FabricPeriodEvent, str(request_id))
    return bool(entry and entry.factory_id == FACTORY and entry.actor_id == actor.id)


def write(db, actor, command, action):
    payload = command.model_dump(mode='json')
    if not command.review_token:
        payload.pop('review_token')  # Preserve request hashes for pre-upgrade retries and settings.
    signature = digest([action, actor.id, payload])
    try:
        lock_factory(db)
        periods = load(db)
        require_ready(periods)
        existing = db.get(FabricPeriodEvent, str(command.request_id))
        if existing:
            if existing.request_hash != signature:
                raise HTTPException(409, '请求编号已用于其他月结操作')
            view = periods.view(command.month)
            db.rollback()
            return view
        check_revision(periods, command)
        data = {'reason': command.reason.strip()}
        occurred_at = business_now().isoformat()
        revision = command.expected_revision + 1
        archive = None
        if action == 'SETTINGS':
            result = preview(db, command, periods=periods)
            if result['blocked']:
                raise HTTPException(409, result['blocked'])
            if result['token'] != command.preview_token:
                raise HTTPException(409, '请重新预览受影响凭证后再确认')
            data.update(settings=settings_for(command), affected=result['affected'])
        elif action == 'UNLOCK':
            if not data['reason']:
                raise HTTPException(422, '请填写解锁原因')
            if command.month not in periods.locked:
                raise HTTPException(409, '该账期当前已解锁')
        elif command.month in periods.locked:
            raise HTTPException(409, '该账期已经锁定')
        elif command.month > business_now().date().isoformat()[:7]:
            raise HTTPException(422, '不能提前锁定未来账期')
        elif action == 'LOCK':
            # Recheck after the idempotency lookup, under the same factory lock as stock writes.
            from app.services.fabric_month_close import read
            snapshot = read(db, command.month, can_manage=True, export=True)
            review = snapshot['lock_review']
            if not command.review_token or command.review_token != review['token']:
                raise HTTPException(409, detail={
                    'code': 'FABRIC_MONTH_CHANGED',
                    'message': '月结数据已发生变化，请刷新并重新核对后再锁月。',
                    'review': {key: review[key] for key in ('inbound', 'outbound', 'closing_cents')},
                })
            gaps = snapshot['pricing_gaps']
            if gaps['count']:
                totals = '、'.join(row['quantity'] + row['unit'] for row in gaps['totals'])
                raise HTTPException(409, detail={
                    'code': 'FABRIC_MONTH_UNPRICED',
                    'message': f"本账期仍有 {gaps['count']} 批库存未核价，共 {totals}。请核价后再锁月。",
                })
            data['review_token'] = review['token']
            archive, data['archive_sha256'] = fabric_month_archives.build(
                db, snapshot, revision, occurred_at, actor.display_name,
            )
        db.add(FabricPeriodEvent(
            request_id=str(command.request_id), request_hash=signature, factory_id=FACTORY,
            month=command.month, revision=revision, action=action,
            payload_json=dump(data), actor_id=actor.id, actor_name=actor.display_name,
            occurred_at=occurred_at,
        ))
        db.flush()
        if archive is not None:
            fabric_month_archives.store(db, str(command.request_id), archive)
        view = load(db).view(command.month)
        db.commit()
        return view
    except Exception:
        db.rollback()
        raise
