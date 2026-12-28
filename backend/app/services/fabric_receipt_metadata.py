"""Corrections to displayed receipt identifiers, recorded independently of stock postings."""
import json
from collections import defaultdict
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import inspect, select

from app.core.time import business_now
from app.models.fabric_receiving import FabricReceipt
from app.models.warehouse_operations import WarehouseOperation
from app.services import fabric_procurement as procurement
from app.services import warehouse_operations as wh


def events(db):
    if not inspect(db.connection()).has_table(WarehouseOperation.__tablename__):
        return []
    rows = db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
        WarehouseOperation.warehouse == 'fabric', WarehouseOperation.kind == wh.RECEIPT_METADATA_KIND)
        .order_by(WarehouseOperation.sequence))
    return [wh.entry_data(row) for row in rows]


def history_item(event, changes=None):
    return {key: event[key] for key in ('id', 'actor_name', 'occurred_at')} | {
        'reason': event['data']['reason'], 'changes': event['data']['changes'] if changes is None else changes}


class ReceiptMetadata:
    """Apply the same display overlays to original and grouped receiving views."""
    def __init__(self, corrections):
        self.headers = defaultdict(dict)
        self.batches = defaultdict(dict)
        self.history = defaultdict(list)
        for event in corrections:
            data = event['data']
            for identifier in data['receipt_ids']:
                self.history[identifier].append(history_item(event))
            for change in data['changes']:
                if batch_id := change.get('batch_id'):
                    self.batches[batch_id][change['field']] = change['after']
                else:
                    for identifier in data['receipt_ids']:
                        self.headers[identifier][change['field']] = change['after']
                    if change['field'] == 'customer_name':
                        for root_id in data['root_ids']:
                            self.batches[root_id]['customer_name'] = change['after']

    def batch(self, batch, identifier=None):
        return {**batch, **self.batches.get(identifier or batch.get('id'), {})}

    def receipt(self, record):
        identifier = record['id']
        if identifier not in self.history:
            return record
        result = {**record, **self.headers.get(identifier, {}), 'metadata_history': self.history[identifier][::-1]}
        if 'customer_name' in self.batches.get(identifier, {}):
            result['customer_name'] = self.batches[identifier]['customer_name']
        if 'batches' in result:
            result['batches'] = [self.batch(batch) for batch in result['batches']]
        if result.get('receipt_lines'):
            result['receipt_lines'] = [self.batch(line, line.get('batch_id')) for line in result['receipt_lines']]
        return result


def apply_metadata(stock, entries, event):
    """Apply at the ledger position so later receipts validate against current identifiers."""
    data = event['data']
    header = {change['field']: change['after'] for change in data['changes'] if not change.get('batch_id')}
    batches = defaultdict(dict)
    for change in data['changes']:
        if batch_id := change.get('batch_id'):
            key = 'lot' if change['field'] == 'dye_lot' else change['field']
            batches[batch_id][key] = change['after']
    receipt_ids, batch_ids = set(data['receipt_ids']), set(data['root_ids'])
    for identifier in receipt_ids:
        row = entries.get(identifier)
        if not row:
            continue
        body = row['data']
        if row['kind'] == wh.MANUAL_RECEIPT_KIND:
            body.update(header)
        elif row['kind'] == 'RECEIPT':
            if 'delivery_reference' in header:
                body['source_no'] = header['delivery_reference']
            if 'note' in header:
                body['reason'] = header['note']
            if 'customer_name' in header and identifier in batch_ids:
                body['customer_name'] = header['customer_name']
            body.update(batches.get(identifier, {}))

    for batch in stock.values():
        root_id = batch['original_batch_id']
        if root_id not in batch_ids:
            continue
        changes = [change for change in data['changes'] if change.get('batch_id') in (None, root_id)]
        updates = batches.get(root_id, {})
        if 'customer_name' in updates:
            changes = [change for change in changes if change['field'] != 'customer_name' or change.get('batch_id')]
        if batch.get('shared_ownership'):
            changes = [change for change in changes if change['field'] != 'customer_name']
            updates = {key: value for key, value in updates.items() if key != 'customer_name'}
        elif 'customer_name' in header:
            batch['customer_name'] = header['customer_name']
        if not changes:
            continue
        batch.update(updates)
        if any(change['field'] == 'customer_name' for change in changes):
            batch['valuation_accounting_month'] = event.get('accounting_month') or data.get('accounting_month') or event['business_date'][:7]
        if 'note' in header:
            batch['receipt_note'] = header['note']
        if 'delivery_reference' in header:
            if batch['source_document'] in receipt_ids:
                batch['source_no'] = header['delivery_reference']
            if batch.get('receipt_origin'):
                batch['receipt_origin']['delivery_reference'] = header['delivery_reference']
        batch.setdefault('metadata_history', []).insert(0, history_item(event, changes))


def project_movements(stock, entries):
    """Show current identifiers on earlier movement views while preserving their recorded vouchers."""
    def corrected_batch(batch_id):
        batch = stock.get(batch_id, {})
        return batch if batch.get('metadata_history') else None

    for entry in entries.values():
        body, snapshot = entry['data'], entry.get('batch_snapshot')
        batch = corrected_batch((snapshot or {}).get('id') or body.get('batch_id'))
        if entry['kind'] == 'RECEIPT':
            batch = corrected_batch(entry['id'])
        if not batch:
            continue
        if snapshot:
            snapshot.update(lot=batch['lot'], roll_no=batch['roll_no'])
            if 'customer_name' in batch:
                snapshot['customer_name'] = batch['customer_name']
        body.update(lot=batch['lot'], roll_no=batch['roll_no'])
        if 'receipt_note' in batch:
            body['receipt_note'] = batch['receipt_note']
        root = stock.get(batch['original_batch_id'], batch)
        body['receipt_reference'] = root['source_no']


def scope(db, stock, entries, receipt_id, batch_id):
    from app.services.fabric_receipt_corrections import reversal_rows
    from app.services.fabric_receipt_history import handover_post_key
    from app.services.material_handover_receipts import returned_rolls

    if bool(receipt_id) == bool(batch_id):
        raise HTTPException(422, '请选择一笔入库单或一个批次')
    origins = defaultdict(list)
    customer_only = False
    returned, source_facts = [], {}
    for batch in stock.values():
        if batch.get('receipt_origin') and batch['id'] == batch['original_batch_id']:
            origins[batch['receipt_origin']['id']].append(batch['id'])
    if batch_id:
        batch = wh.batch_for(stock, batch_id)
        root_id = batch['original_batch_id']
        root = stock[root_id]
        root_entry = entries.get(root_id, {})
        receipt_id = (root.get('receipt_origin') or {}).get('id') or root_entry.get('data', {}).get('manual_receipt_id') or root_id
        customer_only = (batch['material_category'] != 'FABRIC' or root_entry.get('kind') in {'OPENING', 'SUPPLIER_REPLACEMENT'}
                         or bool(root_entry.get('data', {}).get('subcontract_order_id')))
        if entries.get(batch_id, {}).get('reversed'):
            raise HTTPException(409, '所选批次已冲销，不能更正')

    original = db.scalar(select(FabricReceipt).where(FabricReceipt.factory_id == wh.FACTORY, FabricReceipt.id == receipt_id))
    indexes = ReceiptMetadata(row for row in entries.values() if row['kind'] == wh.RECEIPT_METADATA_KIND)
    if original:
        if receipt_id in reversal_rows(db):
            raise HTTPException(409, '原入库单已冲销，不能更正')
        from app.services.fabric_receipt_corrections import display_reference
        raw = json.loads(original.payload_json)
        returned = returned_rolls(raw)
        source_facts = json.loads(original.source_json)
        body = indexes.receipt({'id': receipt_id, 'delivery_reference': display_reference(original), 'note': raw.get('note', ''),
                                'customer_name': raw.get('customer_name', source_facts.get('customer_name', ''))})
        ids, roots = [receipt_id], origins[receipt_id]
        purchase_id, reference_locked = original.source_line_id, False
        category = raw.get('material_category')
        supplier_id = ((raw.get('master_references') or {}).get('supplier') or {}).get('id', '')
    else:
        anchor = entries.get(receipt_id)
        supported = {'RECEIPT', wh.MANUAL_RECEIPT_KIND} | ({'OPENING', 'SUPPLIER_REPLACEMENT'} if batch_id else set())
        if not anchor or anchor['kind'] not in supported:
            raise HTTPException(404, '找不到可更正的原入库单或批次')
        data = anchor['data']
        reference_locked = bool(data.get('handover_document_id') or data.get('subcontract_order_id'))
        customer_only = customer_only or bool(data.get('subcontract_order_id'))
        if anchor['kind'] == wh.MANUAL_RECEIPT_KIND:
            roots = data['operation_ids']
            returned = returned_rolls(data)
            source_facts = data['facts']
            ids = [receipt_id, *roots]
            purchase = next((entries[key]['data']['procurement_receipt'] for key in roots
                             if entries[key]['data'].get('procurement_receipt')), None)
            body = {**data}
            if purchase and 'customer_name' not in indexes.headers.get(receipt_id, {}):
                body['customer_name'] = (purchase.get('source_facts', {}).get('customer_name') or '').strip()
        else:
            key = handover_post_key(anchor)
            roots = [receipt_id]
            if reference_locked and all(key):
                roots = [row['id'] for row in entries.values() if row['kind'] == 'RECEIPT'
                    and handover_post_key(row) == key and row['data']['unit'] == data['unit']]
            ids = roots
            body = {'delivery_reference': data['source_no'], 'note': data.get('reason', ''), 'customer_name': data.get('customer_name', '')}
        purchase_id = next((link['source_line_id'] for key in roots
            if (link := entries[key]['data'].get('procurement_receipt')) and link.get('source_line_id')), '')
        category = data.get('material_category')
        supplier_id = data.get('supplier_id') or data.get('receipt_supplier_id', '')

    active = [key for key in roots if not entries.get(key, {}).get('reversed')]
    if roots and not active:
        raise HTTPException(409, '原入库单已冲销，不能更正')
    if batch_id and root_id not in active:
        raise HTTPException(409, '原入库批次已冲销，不能更正')
    return dict(receipt_id=receipt_id, receipt_ids=ids, root_ids=active, batch_id=batch_id,
                delivery_reference=body.get('delivery_reference', ''), note=body.get('note', ''),
                customer_name=(stock[root_id].get('customer_name', '') if batch_id else body.get('customer_name', '')),
                customer_only=customer_only,
                customer_locked=any(stock[key].get('subcontract_attribution') or stock[key].get('shared_ownership') for key in active),
                reference_locked=reference_locked, purchase_id=purchase_id, category=category, supplier_id=supplier_id,
                returned_rolls=returned, source_facts=source_facts, history=indexes.history.get(receipt_id, [])[::-1])


def batch_state(batch):
    return dict(batch_id=batch['id'], location=batch['location'], dye_lot=batch['lot'], roll_no=batch['roll_no'])


def preview(db, receipt_id, batch_id):
    wh.ensure_schema(db)
    stock, entries = wh.projection(db, 'fabric')
    target = scope(db, stock, entries, receipt_id, batch_id)
    editable = target['root_ids'] if target['category'] == 'FABRIC' and not target['customer_only'] else []
    if batch_id and not target['customer_only']:
        editable = [stock[batch_id]['original_batch_id']]
    return {key: target[key] for key in ('receipt_id', 'batch_id', 'delivery_reference', 'note', 'customer_name', 'reference_locked',
                                         'customer_locked', 'customer_only', 'history')} | {
        'revision': max((entry['sequence'] for entry in entries.values()), default=0), 'batches': [batch_state(stock[key]) for key in editable]}


def guard_reference(db, target, reference, entries):
    from app.services.fabric_receipt_corrections import reversal_rows, same_reference_receipts
    from app.services.material_handover_procurement import reference_key

    source_id = target['purchase_id']
    corrected_ids = set(target['receipt_ids'])
    if source_id:
        reversed_receipts = reversal_rows(db)
        if any(row.id not in corrected_ids and row.id not in reversed_receipts
               for row in same_reference_receipts(db, reference, source_id)):
            raise HTTPException(409, '该采购来源已有同号的未冲销入库，请核对送货单号')
    for entry in entries.values():
        if entry['id'] in corrected_ids or entry.get('reversed') or entry['kind'] != 'RECEIPT':
            continue
        body = entry['data']
        link = body.get('procurement_receipt') or {}
        if ((source_id and link.get('source_line_id') == source_id)
            or (not source_id and not body.get('handover_document_id') and any(
                all(body.get(field) == entries[key]['data'].get(field) for field in ('counterparty', 'item_code', 'unit'))
                for key in target['root_ids'] if key in entries))):
            if reference_key(body.get('source_no', '')) == reference_key(reference):
                raise HTTPException(409, '同来源已有同号的未冲销入库，请核对送货单号')


def requested_changes(db, payload, target, stock, entries):
    from app.services.fabric_receiving import validate_receipt_roll
    from app.services.material_handover_procurement import reference_key

    changes = []
    if target['customer_only'] and (payload.delivery_reference is not None or payload.note is not None or payload.batches):
        raise HTTPException(422, '此批次只支持更正客户名称')
    if payload.customer_name is not None and payload.customer_name != target['customer_name']:
        from app.services.fabric_stock_policy import shared
        if shared(payload.customer_name):
            raise HTTPException(422, '转共用须从库存批次提交状态变更并留存原归属')
        if target['customer_locked']:
            raise HTTPException(409, '请从原委外单或原转共用审批核对客户归属')
        change = dict(field='customer_name', before=target['customer_name'], after=payload.customer_name)
        if payload.batch_id:
            change['batch_id'] = stock[payload.batch_id]['original_batch_id']
        changes.append(change)
        if not payload.batch_id:
            for key in target['root_ids']:
                before = stock[key].get('customer_name', '')
                if before != target['customer_name']:
                    changes.append(dict(field='customer_name', batch_id=key, before=before, after=payload.customer_name))
    for field in ('delivery_reference', 'note'):
        value = getattr(payload, field)
        if value is None or value == target[field]:
            continue
        if field == 'delivery_reference':
            if target['reference_locked']:
                raise HTTPException(422, '送货单或扫码入库的原送货单号不能更改')
            if not value:
                raise HTTPException(422, '请填写送货单号或收料依据')
            if target['category'] != 'FABRIC':
                guard_reference(db, target, value, entries)
        changes.append(dict(field=field, before=target[field], after=value))

    patches = {row.batch_id: row for row in payload.batches}
    roots = target['root_ids']
    if len(patches) != len(payload.batches) or not patches.keys() <= set(roots):
        raise HTTPException(422, '请核对所选批次，不可更正其他入库批次或已冲销批次')
    if payload.batch_id and patches and set(patches) != {stock[payload.batch_id]['original_batch_id']}:
        raise HTTPException(422, '批次快捷更正只适用于本批次的原入库卷')
    if patches and target['category'] != 'FABRIC':
        raise HTTPException(422, '辅料和线不可填写缸号、卷号')
    if patches:
        roll_keys = set()
        for key in roots:
            batch, patch = stock[key], patches.get(key)
            lot, roll = (patch.dye_lot, patch.roll_no) if patch else (batch['lot'], batch['roll_no'])
            if patch and not lot:
                raise HTTPException(422, '布料缸号不能为空')
            validate_receipt_roll(roll_keys, lot, roll, reference_key(batch['location']))
            if patch:
                for field, old, new in (('dye_lot', batch['lot'], lot), ('roll_no', batch['roll_no'], roll)):
                    if old != new:
                        changes.append(dict(field=field, batch_id=key, before=old, after=new))
    if not changes:
        raise HTTPException(422, '没有标识变化，无需更正')
    if target['category'] == 'FABRIC' and (roots or target['returned_rolls']):
        reference_changed = any(change['field'] == 'delivery_reference' for change in changes)
        edited_rolls = {change['batch_id'] for change in changes if change['field'] in {'dye_lot', 'roll_no'}}
        if reference_changed or edited_rolls:
            from app.services.fabric_receipt_corrections import PREFIX
            from app.services.fabric_receipt_roll_check import RollCheck, require_new_roll, roll_key

            reference = payload.delivery_reference if reference_changed else target['delivery_reference']
            affected = roots if reference_changed else [key for key in roots if key in edited_rolls]
            keys = [roll_key(patches[key].dye_lot, patches[key].roll_no) if key in patches
                    else roll_key(stock[key]['lot'], stock[key]['roll_no']) for key in affected]
            # A reference edit moves the entire receipt, including returns with no stock ID.
            if reference_changed:
                keys.extend(roll_key(part['lot'], part['roll_no']) for part in target['returned_rolls'])
            facts = target['source_facts']
            if roots:
                batch = stock[roots[0]]
                facts = {'material_code': batch['item_code'], 'supplier': batch['counterparty']}
            excluded = {*target['receipt_ids'], PREFIX + target['receipt_id']}
            conflicts, _, _ = RollCheck(db, reference, entries=entries).inspect(
                facts, keys, supplier_id=target['supplier_id'], excluded=excluded)
            require_new_roll(conflicts)
    return changes


def correct(db, actor, payload, *, state=None):
    wh.ensure_schema(db)
    signature = wh.digest([wh.RECEIPT_METADATA_KIND, actor.id, payload.model_dump(mode='json')])
    own_transaction = state is None
    try:
        factory = procurement.lock_factory(db) if own_transaction else state
        existing = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == wh.FACTORY,
            WarehouseOperation.warehouse == 'fabric', WarehouseOperation.request_id == str(payload.request_id)))
        if existing:
            if existing.kind != wh.RECEIPT_METADATA_KIND or existing.request_hash != signature:
                raise HTTPException(409, '请求编号已用于其他更正，请核对原操作')
            result = history_item(wh.entry_data(existing))
            if own_transaction:
                db.rollback()
            return result
        stock, entries = wh.projection(db, 'fabric')
        revision = max((entry['sequence'] for entry in entries.values()), default=0)
        if revision != payload.expected_revision:
            raise HTTPException(409, '入库或库存记录已变化，请重新打开更正并核对最新内容')
        target = scope(db, stock, entries, payload.receipt_id, payload.batch_id)
        changes = requested_changes(db, payload, target, stock, entries)
        now = business_now()
        data = {key: target[key] for key in ('receipt_id', 'receipt_ids', 'root_ids')}
        data.update(reason=payload.reason, changes=changes)
        from app.services import fabric_periods
        candidate = dict(kind=wh.RECEIPT_METADATA_KIND, data=data, business_date=now.date().isoformat())
        data['accounting_month'] = fabric_periods.assign(fabric_periods.load(db), candidate, stock, entries, writing=True)
        row = WarehouseOperation(id='FMETA-' + uuid4().hex, factory_id=wh.FACTORY, warehouse='fabric',
            sequence=revision + 1, kind=wh.RECEIPT_METADATA_KIND, request_id=str(payload.request_id),
            request_hash=signature, business_date=now.date().isoformat(), payload_json=wh.dump(data),
            actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat())
        db.add(row)
        factory.revision += 1
        db.flush()
        result = history_item(wh.entry_data(row))
        if own_transaction:
            db.commit()
        return result
    except Exception:
        if own_transaction:
            db.rollback()
        raise
