"""Dated, append-only status, ownership and price changes for fabric stock."""
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import func, inspect, select

from app.core.time import business_now
from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
from app.models.cutting_ops import CuttingOrder
from app.services import fabric_customer_inventory as values, warehouse_operations as wh
from app.services.fabric_import_customers import key
from app.services.fabric_subcontract_attribution import text
from app.schemas.fabric_approvals import PriceChange

KIND = 'FABRIC_STOCK_POLICY'
COMMON = '共用'
STATUS_LABELS = {'NORMAL': '正常', 'COMMON': COMMON, 'UNASSIGNED': '无单', 'STALE': '呆滞', 'IMPAIRMENT': '报减值'}
REASONS = {'FINISHED_REMAINDER': '完工尾料', 'ORDER_CANCELLED': '业务已通知取消', 'GENERAL_RESERVE': '原通用备料',
           'URGENT_BORROWING': '急单借调', 'OTHER': '其它经核实原因'}


def shared(value):
    return ''.join(key(value).split()) == COMMON


def release_number(batch):
    facts = batch.get('procurement_receipt', {}).get('source_facts', {})
    return facts.get('release_no') or batch.get('production_no') or next(iter(batch.get('subcontract_attribution', {}).get('original_release_nos', [])), '')


def inventory_status(batch):
    return batch.get('inventory_status') or ('COMMON' if shared(batch.get('customer_name'))
        else 'NORMAL' if release_number(batch) else 'UNASSIGNED')


def production_state(db, number):
    if not number:
        return {'state': 'UNASSIGNED', 'release_no': ''}
    state = {'state': 'UNKNOWN', 'release_no': number}
    if not inspect(db.connection()).has_table(OrderLedgerDispatch.__tablename__):
        return state
    query = select(OrderLedgerDispatch, OrderLedgerLine).join(OrderLedgerLine, OrderLedgerLine.id == OrderLedgerDispatch.line_id
        ).where(OrderLedgerDispatch.factory_id == wh.FACTORY, OrderLedgerLine.factory_id == wh.FACTORY,
                OrderLedgerDispatch.recipient == 'cutting',
                func.lower(func.trim(OrderLedgerDispatch.snapshot['customer_release_no'].as_string())) == key(number)
        ).order_by(OrderLedgerDispatch.version.desc())
    matches = {}
    for dispatch, line in db.execute(query):
        matches.setdefault(line.id, (dispatch, line))
    if len(matches) != 1:
        return state
    dispatch, line = next(iter(matches.values()))
    state.update(line_id=line.id, line_version=line.version, dispatch_id=dispatch.id)
    if line.status == 'cancelled':
        return {**state, 'state': 'CANCELLED'}
    if inspect(db.connection()).has_table(CuttingOrder.__tablename__):
        current = db.get(CuttingOrder, line.id)
        if current and current.dispatch_id == dispatch.id:
            from app.services.cutting_reporting import view
            progress = view(db, line.id)['summary']
            if progress['order_sets'] and progress['remaining'] is not None and progress['remaining'] <= 0:
                return {**state, 'state': 'FINISHED'}
    return {**state, 'state': 'IN_PRODUCTION'}


def production_evidence(db, batch, entries):
    releases, visited = {}, set()
    incomplete = False

    def collect(part):
        nonlocal incomplete
        if part['id'] in visited:
            return
        visited.add(part['id'])
        if number := release_number(part):
            releases[number] = None
        attribution = part.get('subcontract_attribution') or {}
        for number in attribution.get('original_release_nos', []):
            releases[number] = None
        links = attribution.get('sources') or part.get('subcontract_source_ids', [])
        if part.get('subcontract_order_id') and not links and not release_number(part):
            incomplete = True
        for key in links:
            origin = entries.get(key, {}).get('batch_snapshot')
            if origin:
                collect(origin)
            else:
                incomplete = True

    collect(batch)
    states = [production_state(db, number) for number in releases]
    if incomplete:
        states.append({'state': 'UNKNOWN', 'release_no': ''})
    for status in ('IN_PRODUCTION', 'UNKNOWN', 'FINISHED', 'CANCELLED'):
        if any(item['state'] == status for item in states):
            return {'state': status, 'release_no': '、'.join(releases), 'releases': states}
    return {'state': 'UNASSIGNED', 'release_no': '', 'releases': []}


def valuation_for(stock, batch):
    attribution = batch.get('subcontract_attribution')
    group = values.valuation_group(batch)
    rows = []
    for part in stock.values():
        if values.valuation_group(part) != group:
            continue
        if Decimal(part['quantity']) <= 0:
            continue
        root = stock[part.get('order_root_batch_id') or part['original_batch_id']]
        rows.extend(values.stock_rows(part, root, {}))
    values.round_attributed_amounts(rows)
    result = [{key: row[key] for key in ('customer_name', 'currency', 'quantity', 'unit_price', 'price_unit', 'amount', 'status')}
              for row in rows if row.get('batch_id', row['id']) == batch['id']]
    if result and not attribution and batch.get('valuation_segments'):
        result[0].update(batch['valuation_segments'])
    return result


def details(db, stock, batch_id, entries):
    batch = wh.batch_for(stock, batch_id)
    return dict(batch_id=batch_id, item_code=batch['item_code'], item_name=batch['item_name'], qty=batch['quantity'],
                unit=batch['unit'], status=inventory_status(batch), customer_name=batch.get('customer_name', ''),
                shared_ownership=shared(batch.get('customer_name')),
                production=production_evidence(db, batch, entries), valuation=valuation_for(stock, batch),
                location=batch.get('location', ''), lot=batch.get('lot', ''), roll_no=batch.get('roll_no', ''),
                history=batch.get('stock_policy_history', []))


def adjusted_pricing(batch, payload):
    if attribution := batch.get('subcontract_attribution'):
        shares = attribution['shares']
        from app.services.fabric_processing_cost import valued_shares
        valued = valued_shares(batch)
        currencies = {code for share in valued for code in share['amounts']}
        if currencies != {payload.currency} or any(share['unpriced'] for share in valued):
            raise HTTPException(422, '混币种或待核价的委外回仓须沿原实发及点收分别核价')
        credited = [share for share, value in zip(shares, valued, strict=True)
                    if Decimal(value['amounts'].get(payload.currency, '0')) > 0]
        if not credited:
            raise HTTPException(422, '免费回仓没有计价份额，不能追加货款')
        with localcontext() as ctx:
            ctx.prec = 60
            # An approved unit price replaces the full value, including past fees.
            updated = [{**{k: v for k, v in share.items() if k != 'processing_units'}, 'amounts': {payload.currency: text(
                Decimal(share['quantity']) * Decimal(payload.unit_price))}} if share in credited else share for share in shares]
        return {'subcontract_attribution': {**attribution, 'shares': updated}}
    return {'valuation_override': dict(unit_price=payload.unit_price, currency=payload.currency, price_unit=batch['unit'],
                                        price_basis='已审核批次调价')}


def event_facts(db, stock, batch_id, payload, entries):
    batch = wh.batch_for(stock, batch_id)
    day = payload.business_date.isoformat()
    if day < batch.get('last_business_date', batch['received_on']) or payload.business_date > business_now().date():
        raise HTTPException(409, '业务日期须在批次最近操作与今天之间')
    if Decimal(batch['quantity']) <= 0:
        raise HTTPException(409, '批次没有在库余额，请核对原单')
    current = details(db, stock, batch_id, entries)
    data = dict(batch_id=batch_id, business_date=day, reason=payload.reason, original_customer=batch.get('customer_name', ''),
                original_production_no=current['production']['release_no'], approval_authorizer='', approval_basis='')
    if isinstance(payload, PriceChange):
        root = stock[batch.get('order_root_batch_id') or batch['original_batch_id']]
        if root.get('source_type') == 'CUSTOMER' or batch.get('source_type') == 'CUSTOMER':
            raise HTTPException(422, '客供物料始终按零价管理，参考价请核对原交接凭证')
        existing_currencies = {row['currency'] for row in current['valuation'] if row['currency']}
        if not existing_currencies and payload.currency != 'CNY':
            raise HTTPException(422, '待核价库存只可补录人民币单价')
        if existing_currencies and existing_currencies != {payload.currency}:
            raise HTTPException(422, '改单价须保留当前批次的原币')
        if batch.get('valuation_segments') and not Decimal(batch['valuation_segments']['priced_quantity']):
            raise HTTPException(422, '免费库存没有计价段，不能追加货款')
        data.update(action='PRICE', **adjusted_pricing(batch, payload))
    else:
        if payload.status == current['status'] and payload.impairment_unit_price is None:
            raise HTTPException(422, '当前已是所选库存状态')
        data.update(action='STATUS', inventory_status=payload.status)
        if payload.impairment_unit_price is not None:
            if payload.status != 'IMPAIRMENT':
                raise HTTPException(422, '减值单价仅适用于报减值状态')
            rows = current['valuation']
            currencies = {row['currency'] for row in rows if row['currency']}
            prices = [Decimal(row['unit_price']) for row in rows if row['unit_price'] is not None]
            desired = Decimal(payload.impairment_unit_price)
            if len(currencies) != 1 or not prices or len(prices) != len(rows) or any(desired >= price for price in prices):
                raise HTTPException(422, '减值须按同一原币计价，减值后单价须低于原单价')
            price_change = PriceChange(factory_id=payload.factory_id, business_date=payload.business_date,
                request_id=payload.request_id, expected_revision=payload.expected_revision, reason=payload.reason,
                unit_price=payload.impairment_unit_price, currency=next(iter(currencies)))
            data.update(impairment=True, **adjusted_pricing(batch, price_change))
        if payload.status == 'COMMON' and not current['shared_ownership']:
            if not payload.reason_code:
                raise HTTPException(422, '请选标准转共用原因并填写依据')
            special = current['production']['state'] in ('IN_PRODUCTION', 'UNKNOWN')
            if special and not (payload.authorizer and payload.authorization_basis):
                raise HTTPException(422, '原放产未完工或尚未核实，转共用须填写批准人及批准依据')
            data.update(reason_code=payload.reason_code, approval_authorizer=payload.authorizer,
                        approval_basis=payload.authorization_basis, production=current['production'],
                        shared_ownership=True, original_customers=list(dict.fromkeys(
                            row['customer_name'] for row in current['valuation'])))
            data['account_entries'] = [
                dict(direction=direction, customer_name=owner, currency=row['currency'], quantity=row['quantity'],
                     unit=batch['unit'], amount=row['amount'])
                for row in current['valuation']
                for direction, owner in (('TRANSFER_OUT', row['customer_name']), ('TRANSFER_IN', COMMON))]
    return data


def apply_entry(stock, entries, entry):
    body = entry['data']
    batch = wh.batch_for(stock, body['batch_id'])
    for field in ('valuation_override', 'subcontract_attribution', 'inventory_status'):
        if field in body:
            batch[field] = body[field]
    if body.get('action') == 'PRICE' or body.get('impairment'):
        batch['valuation_price_date'] = entry['business_date']
    if body.get('action') == 'PRICE' or body.get('impairment') or body.get('shared_ownership'):
        batch['valuation_accounting_month'] = entry.get('accounting_month') or body.get('accounting_month') or entry['business_date'][:7]
    if body.get('shared_ownership'):
        batch['customer_name'] = COMMON
        batch['shared_ownership'] = True
    batch['last_business_date'] = entry['business_date']
    batch.setdefault('stock_policy_history', []).append(
        {**{key: value for key, value in body.items() if key not in ('valuation_override', 'subcontract_attribution')},
         'id': entry['id'], 'approved_by': entry['actor_name']})
    entries[entry['id']] = entry
