"""Read-only fabric dashboard totals and independently versioned budget settings."""
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import inspect, or_, select

from app.core.time import business_now
from app.models.fabric_receiving import FabricReceipt, FabricReceiptBudget
from app.services import fabric_periods, fabric_subcontract, warehouse_operations as wh
from app.services.fabric_procurement_parser import digest, number
from app.services.fabric_receipt_corrections import reversal_rows
from app.services.fabric_receipt_pricing import line_shares
from app.services.fabric_receipt_history import handover_post_key, pending_purchase_count
from app.services.transaction_lock import lock_transaction

CURRENCIES = ('CNY', 'HKD', 'USD', 'EUR')
CENT = Decimal('0.01')


class BudgetSave(BaseModel):
    factory_id: str
    month: str = Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    amount: str = Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,2})?$')
    currency: Literal['CNY', 'HKD', 'USD']
    expected_revision: int = Field(ge=0)
    request_id: UUID


def budget_ready(db):
    return inspect(db.connection()).has_table(FabricReceiptBudget.__tablename__)


def latest_budget(db, month):
    return db.scalar(select(FabricReceiptBudget).where(
        FabricReceiptBudget.factory_id == wh.FACTORY, FabricReceiptBudget.month == month
    ).order_by(FabricReceiptBudget.revision.desc()).limit(1))


def budget_data(row):
    return dict(month=row.month, amount=row.amount, currency=row.currency, revision=row.revision,
                actor_name=row.actor_name, occurred_at=row.occurred_at)


def save_budget(db, actor, payload):
    amount = Decimal(payload.amount)
    if amount <= 0:
        raise HTTPException(422, '预算金额须大于零')
    if not budget_ready(db):
        raise HTTPException(503, '入库预算功能待升级数据库')
    request_id = str(payload.request_id)
    signature = digest([actor.id, payload.model_dump(mode='json')])
    lock_transaction(db, 'fabric-receipt-budget', wh.FACTORY)
    try:
        wh.procurement.lock_factory(db)
        periods = fabric_periods.load(db)
        periods.guard(payload.month)
        if payload.month in periods.settings:
            raise HTTPException(409, '请在月结参数中维护这期入库预算')
        previous = db.get(FabricReceiptBudget, request_id)
        if previous:
            if previous.request_hash != signature:
                raise HTTPException(409, '此预算保存请求已用于其他内容，请核对当前预算')
            result = budget_data(previous)
            db.rollback()
            return result
        now = business_now()
        if payload.month != now.date().isoformat()[:7]:
            raise HTTPException(409, '业务月份已变化，请刷新本月预算')
        current = latest_budget(db, payload.month)
        revision = current.revision if current else 0
        if payload.expected_revision != revision:
            raise HTTPException(409, '本月预算已更新，请核对新预算后再保存')
        row = FabricReceiptBudget(request_id=request_id, factory_id=wh.FACTORY,
            month=payload.month, revision=revision + 1, amount=format(amount, '.2f'),
            currency=payload.currency, request_hash=signature, actor_id=actor.id,
            actor_name=actor.display_name, occurred_at=now.isoformat())
        db.add(row)
        result = budget_data(row)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def price_key(unit, evidence):
    # Only receipt pricing evidence qualifies. Scan snapshots retain the
    # supplier's reference price, without a confirmed intake amount.
    if not evidence.get('price_basis') or evidence.get('amount') in ('', None):
        return unit, '', '', ''
    return unit, evidence.get('unit_price', ''), evidence.get('price_unit', ''), evidence.get('currency', '')


def receipt_totals(db, entries, day, *, periods=None):
    periods = periods or fabric_periods.load(db)
    month = day[:7]
    start = (date.fromisoformat(month + '-01') - timedelta(days=31)).isoformat()
    reversals = reversal_rows(db)
    reversed_month = {body['procurement_original_receipt_id']: entry['accounting_month']
                      for entry in entries.values() if (body := entry['data']).get('procurement_original_receipt_id')}
    vouchers = defaultdict(Decimal)
    query = select(FabricReceipt).where(
        FabricReceipt.factory_id == wh.FACTORY,
        or_(FabricReceipt.receipt_date.between(start, day), FabricReceipt.id.in_(reversals)),
    )
    for receipt in db.scalars(query):
        original_month = periods.date_month(receipt.receipt_date, 'RECEIPT')
        if (Decimal(receipt.quantity) > 0
                and json.loads(receipt.source_json).get('source_type') != 'CUSTOMER'):
            evidence = json.loads(receipt.payload_json)
            key = price_key(receipt.unit, evidence)
            priced_quantity = Decimal((evidence.get('valuation_segments') or {}).get('priced_quantity', receipt.quantity))
            if original_month == month and receipt.receipt_date <= day:
                vouchers[(receipt.id, key)] += priced_quantity
            if reversed_month.get(receipt.id) == month and reversals[receipt.id].business_date <= day:
                vouchers[(receipt.id, key)] -= priced_quantity
    # The current period can reverse just one bin of an earlier scanned line.
    # Carry its prior net billable quantity so the reversal releases the correct cents.
    opening = defaultdict(Decimal)
    for entry in entries.values():
        if entry['accounting_month'] > month or entry['business_date'] > day:
            continue
        sign = -1 if entry['kind'] == 'CORRECTION' else 1
        receipt = entries.get(entry['data'].get('original_id'), {}) if sign == -1 else entry
        if receipt.get('kind') != 'RECEIPT':
            continue
        body = receipt['data']
        linkage = body.get('procurement_receipt') or {}
        if not linkage.get('source_line_id') or (linkage.get('source_facts') or {}).get('source_type') == 'CUSTOMER':
            continue
        scan_key = handover_post_key(receipt)
        voucher = body.get('manual_receipt_id') or (scan_key if all(scan_key) else receipt['id'])
        price = price_key(body['unit'], body)
        priced_quantity = Decimal((body.get('valuation_segments') or {}).get('priced_quantity', body['quantity']))
        if entry['accounting_month'] < month:
            if voucher == scan_key:
                opening[voucher, price] += sign * priced_quantity
        elif priced_quantity:
            vouchers[voucher, price] += sign * priced_quantity

    priced, unpriced = defaultdict(Decimal), defaultdict(Decimal)
    unpriced_ids = set()
    with localcontext() as context:
        context.prec = 50
        for (voucher, (unit, raw_price, price_unit, currency)), quantity in vouchers.items():
            if not quantity:
                continue
            price = number(raw_price)
            if price is None or price < 0 or currency not in CURRENCIES or price_unit != unit:
                unpriced[unit] += quantity
                unpriced_ids.add(voucher)
            else:
                prior = opening.get((voucher, (unit, raw_price, price_unit, currency)), 0)
                priced[currency] += line_shares((prior * price, quantity * price))[-1]
    return dict(
        priced=[dict(currency=currency, amount=format(amount, '.2f')) for currency, amount in sorted(priced.items()) if amount],
        unpriced=[dict(unit=unit, quantity=wh.text(quantity)) for unit, quantity in sorted(unpriced.items())],
        unpriced_count=len(unpriced_ids),
    )


def budget_total(amounts, settings, currency):
    with localcontext() as context:
        context.prec = 56
        spent = amounts.get(currency, Decimal(0))
        if currency in fabric_periods.REPORT_RATES:
            rate = settings.get(fabric_periods.REPORT_RATES[currency])
            if not rate:
                return None
            return spent + (amounts.get('CNY', Decimal(0)) / Decimal(rate)).quantize(CENT, rounding=ROUND_HALF_UP)
        if currency == 'CNY':
            for code, field in fabric_periods.REPORT_RATES.items():
                if amounts.get(code) and settings.get(field):
                    spent += (amounts[code] * Decimal(settings[field])).quantize(CENT, rounding=ROUND_HALF_UP)
        return spent


def read(db, can_manage_budget, *, include_receipt_history=False, include_queue=False):
    day = business_now().date().isoformat()
    month = day[:7]
    wh.ensure_schema(db)
    periods = fabric_periods.load(db)
    stock, entries = wh.projection(db, 'fabric', periods=periods)
    ready = budget_ready(db)
    legacy = latest_budget(db, month) if ready and month not in periods.settings else None
    current = periods.view(month)
    budget = budget_data(legacy) if legacy else None
    if current['budget_amount']:
        last = next(event for event in reversed(periods.history[month]) if event['settings'])
        budget = dict(month=month, amount=format(Decimal(current['budget_amount']), '.2f'), currency=current['budget_currency'],
                      revision=current['revision'], actor_name=last['actor_name'], occurred_at=last['occurred_at'])
    receipts = receipt_totals(db, entries, day, periods=periods)
    amounts = {row['currency']: Decimal(row['amount']) for row in receipts['priced']}
    measured = budget_total(amounts, current, budget['currency']) if budget else None
    result = dict(month=month, budget=budget, budget_ready=periods.available or ready,
                  can_manage_budget=can_manage_budget and (periods.available or ready),
                  formal_period=periods.available, hkd_to_cny=current['hkd_to_cny'], usd_to_cny=current['usd_to_cny'],
                  budget_rate_missing=bool(budget and measured is None),
                  budget_spent=format(measured, '.2f') if measured is not None else None,
                  subcontract=fabric_subcontract.pending_summary(db, stock, entries, day, include_queue=include_queue),
                  receipts=receipts)
    if include_receipt_history:
        result['pending_purchase_count'] = pending_purchase_count(entries)
    return result
