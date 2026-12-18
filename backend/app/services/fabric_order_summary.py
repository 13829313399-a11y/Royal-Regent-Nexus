"""Read recorded fabric order balances from the same immutable stock evidence."""
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select
from app.models.fabric_receiving import FabricReceipt
from app.services import warehouse_operations as operations
from app.services.fabric_procurement_parser import digest

FIELDS = ('opening', 'inbound', 'outbound', 'adjustment', 'balance')
SEARCH_FIELDS = ('order_no', 'production_no', 'style_no', 'supplier', 'item_code', 'item_name', 'unit',
                 'id', 'date', 'quantity', 'source_no', 'original_id', 'recipient', 'location', 'actor_name',
                 'reason', 'label', 'subcontract_order_id', 'subcontract_source_no', 'processor_name')


def batch_terms(batch):
    return tuple(batch.get(field, '') for field in ('id', 'lot', 'roll_no', 'location', 'location_label',
                 'warehouse_name', 'source_document', 'source_no', 'style_no', 'customer_name',
                 'counterparty', 'material_detail', 'received_on'))


def matches_event(row, term):
    return (any(term in (row.get(field) or '').casefold() for field in SEARCH_FIELDS)
            or any(term in value.casefold() for value in row.get('_terms', ()) if value))


def identity(batch, fallback_id=''):
    link = batch.get('procurement_receipt', {})
    facts = link.get('source_facts', {})
    source = link.get('source_line_id', '')
    root = batch.get('order_root_batch_id') or batch.get('original_batch_id') or fallback_id
    code, unit = batch.get('item_code', ''), batch.get('unit', '')
    return dict(key=digest([source or 'unlinked:' + root, code, unit]), source_line_id=source,
        order_no=facts.get('order_no', ''), production_no=facts.get('production_no', batch.get('production_no', '')),
        style_no=facts.get('style_no', ''), supplier=facts.get('supplier', batch.get('counterparty', '')),
        item_code=code, item_name=batch.get('item_name', ''), unit=unit, linked=bool(source))


def collect(receipts, entries, stock):
    events = []
    orders = {}
    receipt_terms = defaultdict(list)
    for batch in stock.values():
        receipt_id = batch.get('receipt_origin', {}).get('id')
        if receipt_id and batch['id'] == batch.get('original_batch_id'):
            receipt_terms[receipt_id].extend(batch_terms(batch))
    for entry in entries.values():
        body = entry['data']
        if entry['kind'] == 'SUB_ORDER':
            orders[body['id']] = (body['processor']['name'], body.get('source_no', ''))
        elif entry['kind'] == 'SUB_ACTION' and body.get('kind') == 'SOURCE' and body['order_id'] in orders:
            orders[body['order_id']] = (orders[body['order_id']][0], body['voucher'])

    def add(entry, batch, mode, value, label, moved='0'):
        body = entry['data']
        info = identity(batch, entry['id'])
        origin = entries.get(batch.get('original_batch_id', batch.get('id')), {})
        subcontract = origin['data'].get('subcontract_order_id', '') if origin.get('kind') == 'RECEIPT' else ''
        processor, source = orders.get(subcontract, ('', ''))
        if subcontract and not processor:
            processor = origin['data'].get('counterparty', '')
        info.update(subcontract_order_id=subcontract, subcontract_source_no=source, processor_name=processor)
        if subcontract and entry.get('kind') == 'RECEIPT':
            label = '委外回仓'
        q = Decimal(value)
        change = -q if mode == 'OUTBOUND' else q
        # A reversal points back to the actual movement, not another receipt with the same paper number.
        if receipt_id := batch.get('receipt_record_id'):
            info['receipt_record_id'] = receipt_id
            if batch.get('packaging_group_id') or batch.get('has_packaging'):
                info['packaging_receipt_id'] = receipt_id
                if receipt_id in reversed_purchases or origin.get('reversed'):
                    info['packaging_reversed'] = True
                if group_id := batch.get('packaging_group_id'):
                    info['packaging_group_id'] = group_id
        if batch.get('id') in stock:
            info['stock_batch_id'] = batch['id']
        movement = entries.get(body.get('original_id')) if entry['kind'] == 'CORRECTION' else entry
        if movement and movement['kind'] == 'ISSUE':
            info['issue_id'] = movement['id']
        events.append(dict(**info, id=entry['id'], date=entry['business_date'], mode=mode, label=label,
            quantity=operations.text(q), stock_change=operations.text(change), moved_quantity=moved,
            source_no=body.get('source_no') or entry['id'], original_id=body.get('original_id', ''),
            recipient=body.get('counterparty', '') if mode != 'INBOUND' else '',
            location=body.get('location') or batch.get('location', ''),
            channel='SCAN' if body.get('handover_document_id') else 'MANUAL',
            actor_name=entry.get('actor_name', ''), reason=body.get('reason', ''), sequence=entry.get('sequence', 0),
            _terms=(*batch_terms(batch), *receipt_terms.get(entry['id'], ()),
                    *(body.get(field, '') for field in ('batch_id', 'source_line', 'production_no', 'purpose',
                      'handover_document_id', 'manual_receipt_id', 'previous_location', 'responsible_person',
                      'subcontract_receipt_id', 'subcontract_order_id')),
                    *(a.get('production_no', '') for a in body.get('allocations', [])))))

    def returned(entry, batch, source, reverse=False):
        quantity = Decimal(source['quantity'])
        issue = entries[source['original_id']]['data']
        if issue.get('cutover_carry'):
            # The return creates the first local batch. Keep the old paper number searchable.
            return_id = entry['data']['original_id'] if reverse else entry['id']
            batch = dict(stock[return_id], source_document=batch.get('source_document', ''))
        if issue.get('subcontract_stage') == 'SEND':
            add(entry, batch, 'OUTBOUND', quantity if reverse else -quantity,
                '委外原料退回冲销' if reverse else '委外原料退回')
        else:
            add(entry, batch, 'ADJUSTMENT', -quantity if reverse else quantity, '退料冲销' if reverse else '车间退料')

    packaged_purchase_ids = set()
    reversed_purchases = {row['data']['procurement_original_receipt_id'] for row in entries.values()
                          if row['kind'] == 'CORRECTION' and row['data'].get('procurement_original_receipt_id')}
    # Original receipt headers are counted once even if stored in multiple rolls/bins.
    for receipt in receipts:
        facts, payload = json.loads(receipt.source_json), json.loads(receipt.payload_json)
        if payload.get('packaging'):
            packaged_purchase_ids.add(receipt.id)
        batch = dict(item_code=facts.get('material_code', ''), item_name=facts.get('material_name', ''), unit=receipt.unit,
            procurement_receipt=dict(source_line_id=receipt.source_line_id, source_facts=facts),
            receipt_record_id=receipt.id, has_packaging=receipt.id in packaged_purchase_ids)
        add(dict(id=receipt.id, business_date=receipt.receipt_date, actor_name=receipt.actor_name,
            kind='RECEIPT', reversed=receipt.id in reversed_purchases,
            data=dict(source_no=payload.get('delivery_reference', receipt.delivery_reference))), batch, 'INBOUND', receipt.quantity, '采购实收入库')
    for entry in entries.values():
        body, kind = entry['data'], entry['kind']
        # Opening stock is already net of the old supplier returns and unsigned cutting issues.
        if body.get('cutover_carry') and kind in ('SUPPLIER_RETURN', 'ISSUE'):
            continue
        if kind == 'OPENING':
            add(entry, stock[entry['id']], 'ADJUSTMENT', body['quantity'], '期初库存建立')
        elif kind == 'STOCKTAKE':
            add(entry, entry['batch_snapshot'], 'ADJUSTMENT', body['quantity'], '库存盘点差异')
        elif kind == 'RECEIPT':
            add(entry, stock[entry['id']], 'INBOUND', body['quantity'], '送货单入库' if body.get('handover_document_id') else '手动入库')
        elif kind == 'ISSUE':
            label = '扫码出库' if body.get('handover_document_id') else '手动出库'
            add(entry, entry['batch_snapshot'], 'OUTBOUND', body['quantity'],
                '委外原料实发' if body.get('subcontract_stage') == 'SEND' else label)
        elif kind == 'SUB_REWORK':
            add(entry, entry['batch_snapshot'], 'INBOUND', -Decimal(body['quantity']), '委外退厂返工')
        elif kind == 'SUPPLIER_REPLACEMENT':
            add(entry, stock[entry['id']], 'INBOUND', body['quantity'], '供应商补回')
        elif kind == 'SUPPLIER_RETURN':
            add(entry, entry['batch_snapshot'], 'INBOUND', str(-Decimal(body['quantity'])), '退给供应商')
        elif kind == 'RETURN':
            returned(entry, entry['batch_snapshot'], body)
        elif kind == 'TRANSFER':
            add(entry, entry['batch_snapshot'], 'ADJUSTMENT', '0', '调仓（总库存不变）', body['quantity'])
        elif kind == 'CORRECTION':
            if body.get('procurement_original_receipt_id'):
                original = next(row for row in receipts if row.id == body['procurement_original_receipt_id'])
                facts = json.loads(original.source_json)
                batch = dict(item_code=facts.get('material_code', ''), item_name=facts.get('material_name', ''), unit=original.unit,
                    procurement_receipt=dict(source_line_id=original.source_line_id, source_facts=facts),
                    receipt_record_id=original.id, has_packaging=original.id in packaged_purchase_ids)
                add(entry, batch, 'INBOUND', str(-Decimal(body['quantity'])), '整单入库冲销')
            else:
                original = entries.get(body.get('original_id'))
                if not original:
                    continue
                batch = original.get('batch_snapshot') or stock.get(original['id'])
                if original['kind'] in ('RECEIPT', 'ISSUE'):
                    mode = 'INBOUND' if original['kind'] == 'RECEIPT' else 'OUTBOUND'
                    event_entry = {**entry, 'data': {**body, 'handover_document_id': original['data'].get('handover_document_id', '')}}
                    add(event_entry, batch, mode, str(-Decimal(original['data']['quantity'])), '整单入库冲销' if mode == 'INBOUND' else '整单出库冲销')
                elif original['kind'] == 'SUPPLIER_REPLACEMENT':
                    add(entry, batch, 'INBOUND', str(-Decimal(body['quantity'])), '供应商补回冲销')
                elif original['kind'] == 'SUPPLIER_RETURN':
                    add(entry, batch, 'INBOUND', original['data']['quantity'], '供应商退料冲销')
                elif original['kind'] == 'SUB_REWORK':
                    add(entry, batch, 'INBOUND', original['data']['quantity'], '委外退厂返工冲销')
                elif original['kind'] == 'RETURN':
                    returned(entry, batch, original['data'], reverse=True)
                elif original['kind'] == 'TRANSFER':
                    add(entry, batch, 'ADJUSTMENT', '0', '调仓冲销（总库存不变）', original['data']['quantity'])
    return events


def summarize(events, date_from='', date_to='', search='', supplier=''):
    for value in (date_from, date_to):
        if value:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError()
            except ValueError:
                raise HTTPException(422, '请填写有效的开始和结束日期')
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, '结束日期不能早于开始日期')
    if len(search) > 128 or len(supplier) > 255:
        raise HTTPException(422, '查询条件过长')
    groups = defaultdict(list)
    for event in events:
        groups[event['key']].append(event)
    suppliers = sorted({event['supplier'] for event in events if event['supplier']})
    rows, details, totals = [], [], {}
    term = search.strip().casefold()
    for key, history in groups.items():
        # Search selects the identity first; every earlier event remains in its balance.
        if supplier and not any(row['supplier'] == supplier for row in history):
            continue
        if term and not any(matches_event(row, term) for row in history):
            continue
        included = [row for row in history if not date_to or row['date'] <= date_to]
        if not included:
            continue
        before = [row for row in included if date_from and row['date'] < date_from]
        period = [row for row in included if not date_from or row['date'] >= date_from]
        quantities = dict(opening=sum((Decimal(row['stock_change']) for row in before), Decimal(0)),
            inbound=sum((Decimal(row['quantity']) for row in period if row['mode'] == 'INBOUND'), Decimal(0)),
            outbound=sum((Decimal(row['quantity']) for row in period if row['mode'] == 'OUTBOUND'), Decimal(0)),
            adjustment=sum((Decimal(row['quantity']) for row in period if row['mode'] == 'ADJUSTMENT'), Decimal(0)))
        quantities['balance'] = quantities['opening'] + quantities['inbound'] - quantities['outbound'] + quantities['adjustment']
        info = {field: history[0][field] for field in ('key', 'source_line_id', 'order_no', 'production_no', 'style_no', 'supplier', 'item_code', 'item_name', 'unit', 'linked')}
        info.update({field: history[0].get(field, '') for field in ('subcontract_order_id', 'subcontract_source_no', 'processor_name')})
        rows.append({**info, **{field: operations.text(value) for field, value in quantities.items()}, 'document_count': len(period)})
        details.extend({k: v for k, v in row.items() if k != '_terms'} for row in period)
        unit_totals = totals.setdefault(info['unit'], {field: Decimal(0) for field in FIELDS})
        for field in FIELDS:
            unit_totals[field] += quantities[field]
    return dict(date_from=date_from, date_to=date_to, search=search, supplier=supplier, suppliers=suppliers,
        rows=sorted(rows, key=lambda row: (row['order_no'], row['production_no'], row['item_code'], row['unit'], row['key'])),
        details=sorted(details, key=lambda row: (row['date'], row['sequence'], row['id']), reverse=True),
        totals=[dict(unit=unit, **{field: operations.text(value) for field, value in values.items()}) for unit, values in sorted(totals.items())],
        basis='记录期初为开始日期前的全部已记结余；期间建立的期初库存及盘点差异列入调整，不增加采购实收。调仓调整量为零，另列移动数量。尚未计价。')


def report(db, date_from='', date_to='', search='', supplier=''):
    operations.ensure_schema(db)
    stock, entries = operations.projection(db, 'fabric')
    receipts = list(db.scalars(select(FabricReceipt).where(FabricReceipt.factory_id == operations.FACTORY)))
    result = summarize(collect(receipts, entries, stock), date_from, date_to, search, supplier)
    result['version'] = digest(result)
    return result
