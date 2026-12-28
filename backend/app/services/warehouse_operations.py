"""Warehouse document posting, without importing historical balances or valuing stock.

Each warehouse serializes its writes. Views replay immutable documents
over immutable original fabric receipts; transfer/return lots retain their lineage.
"""
import copy
import json
from bisect import insort
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal, localcontext
from uuid import uuid4, uuid5
from fastapi import HTTPException
from sqlalchemy import func, inspect, select
from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.models.fabric_receiving import FabricStockBatch, FabricInventoryMovement, FabricReceipt
from app.services import fabric_procurement as procurement
from app.services.fabric_procurement_parser import dump, digest
from app.services.fabric_receiving import quantity
from app.services import warehouse_locations as locations
from app.services import fabric_periods, fabric_rolls, fabric_subcontract_attribution as ownership
from app.services.fabric_daily_limits import DailyLimits, POSTINGS
from app.services import semi_daily_limits, semi_handoffs
from app.services import semi_inventory_ledger, semi_stock_controls
from app.services.transaction_lock import lock_transaction

FACTORY = 'huakang-c'
REVISION = '20261009_0152'
OUTBOUND = {'ISSUE', 'PROCESS_SEND', 'PACK_SEND'}
STOCK_DEBITS = OUTBOUND | {'TRANSFER', 'SUPPLIER_RETURN', 'SUB_REWORK'}
DEBIT_COUNTER = {'TRANSFER': 'transfer_quantity', 'SUPPLIER_RETURN': 'supplier_returned_quantity',
                 'SUB_REWORK': 'rework_quantity'}
REWORK_LIMIT_ERROR = '所选批次可退厂数量不足，请核对原回仓实收和批次结余。盘盈不计入可退厂上限。'
MANUAL_RECEIPT_KIND = 'FABRIC_MANUAL_RECEIPT'
MANUAL_PURCHASE_LINK_KIND = 'FABRIC_PURCHASE_LINK'
RECEIPT_METADATA_KIND = 'FABRIC_RECEIPT_METADATA'
INTERNAL_RECORDS = {'MASTER_LOCATION', 'COMMAND_ABANDONED', 'FABRIC_ISSUE_GROUP',
                    'SUB_PROCESSOR', 'SUB_ORDER', 'SUB_ACTION', 'SUB_CUTOVER_RAW',
                    'SUB_QUOTE', 'SUB_PRICE', 'SUB_SETTLEMENT', 'SUB_DAMAGE', 'SUB_DAMAGE_VOID',
                    MANUAL_RECEIPT_KIND, MANUAL_PURCHASE_LINK_KIND, RECEIPT_METADATA_KIND,
                    'FABRIC_ISSUE_APPROVAL', 'FABRIC_ISSUE_DECISION'}
INTERNAL_RECORDS.update({'MASTER_LOCATION_BATCH', 'MASTER_PROCESS_STATE', 'MASTER_PRODUCT', 'MASTER_PARTNER', 'MASTER_UNIT', 'SEMI_RELEASE_IMPORT'})
INTERNAL_RECORDS.update({'SEMI_FEE_QUOTE','SEMI_FEE_VOID_QUOTE','SEMI_FEE_DAMAGE_REPORT','SEMI_FEE_DAMAGE_REVIEW','SEMI_FEE_SNAPSHOT','SEMI_FEE_PRICE','SEMI_FEE_CONFIRM','SEMI_FEE_UNCONFIRM','SEMI_FEE_DEDUCTION','SEMI_FEE_VOID_DEDUCTION','SEMI_FEE_FREE_REWORK','SEMI_FEE_CHECK','SEMI_FEE_DISPUTE','SEMI_FEE_RESOLVE_DISPUTE','SEMI_FEE_REASSIGN_PRICE','SEMI_FEE_STATEMENT_CHECK','SEMI_FEE_STATEMENT_CONFIRM','SEMI_FEE_STATEMENT_REVOKE'})
RELEASE_METADATA = ('source_department', 'contract_no', 'style_no', 'processor_name','semi_customer','semi_price_reference')


def ensure_schema(db, warehouse='fabric'):
    if warehouse == 'fabric':
        procurement.ensure_schema(db)
    if WarehouseOperation.__tablename__ not in inspect(db.connection()).get_table_names():
        raise HTTPException(503, f'仓库收发数据库尚未升级，请备份后执行迁移 {REVISION}')


def lock_warehouse(db, warehouse):
    if warehouse == 'semi':
        lock_transaction(db, 'semi-warehouse', FACTORY)
        return None
    return procurement.lock_factory(db)


def business_revision(warehouse, entries):
    return max((entry['sequence'] for entry in entries
                if warehouse != 'semi' or entry['kind']=='PERIOD_CUTOFF' or entry['kind'] not in INTERNAL_RECORDS | semi_inventory_ledger.META), default=0)


def ledger_sequence(db, warehouse):
    return db.scalar(select(func.max(WarehouseOperation.sequence)).where(
        WarehouseOperation.factory_id == FACTORY, WarehouseOperation.warehouse == warehouse)) or 0


def required(body, *fields):
    labels = {'source_no': '来源单号或手工凭证号', 'source_line': '来源明细编号', 'item_code': '物料 / 产品编码',
              'item_name': '物料 / 产品名称', 'unit': '单位', 'location': '仓位', 'counterparty': '往来单位 / 领用方',
              'reason': '依据或原因', 'process_state': '加工状态', 'lot': '缸号', 'responsible_person': '确认人', 'purpose': '用途 / 工序',
              'production_no': '生产单号', 'part': '部位'}
    for field in fields:
        if not str(body.get(field) or '').strip():
            raise HTTPException(422, f'请填写{labels.get(field, field)}')


def decimal(value):
    return Decimal(str(value))


def text(value):
    return format(value, 'f')


def documents(db, warehouse):
    return list(db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
        WarehouseOperation.warehouse == warehouse).order_by(WarehouseOperation.sequence)))


def entry_data(row):
    result = {'id': row.id, 'kind': row.kind, 'sequence': row.sequence, 'business_date': row.business_date,
            'data': json.loads(row.payload_json), 'actor_name': row.actor_name, 'occurred_at': row.occurred_at}
    if row.warehouse == 'fabric':
        result['accounting_month'] = result['data'].get('accounting_month', row.business_date[:7])
    return result


def operation_entries(db, warehouse, *, through=None, omit_release_import_meta=False):
    if warehouse == 'semi':
        # Projection needs immutable ledger fields only. Avoid ORM identity-map
        # hydration and large request metadata on each workspace/read replay.
        q = select(WarehouseOperation.id, WarehouseOperation.kind, WarehouseOperation.sequence,
                   WarehouseOperation.business_date, WarehouseOperation.payload_json,
                   WarehouseOperation.actor_name, WarehouseOperation.occurred_at).where(
                       WarehouseOperation.factory_id == FACTORY, WarehouseOperation.warehouse == warehouse)
        if through is not None:
            q=q.where(WarehouseOperation.business_date<=through)
        if omit_release_import_meta:
            q=q.where(WarehouseOperation.kind!='SEMI_RELEASE_IMPORT')
        for row in db.execute(q.order_by(WarehouseOperation.sequence)):
            yield {'id':row.id,'kind':row.kind,'sequence':row.sequence,'business_date':row.business_date,
                   'data':json.loads(row.payload_json),'actor_name':row.actor_name,'occurred_at':row.occurred_at}
        return
    from app.services.material_handover_procurement import apply_purchase_attribution, purchase_attributions
    links = purchase_attributions(db) if warehouse == 'fabric' else {}
    active_links = purchase_attributions(db, through=through) if links and through else links
    rows = documents(db, warehouse)
    repair_sources = {}
    if warehouse == 'fabric':
        actions = {row.id: json.loads(row.payload_json) for row in rows if row.kind == 'SUB_ACTION'}
        repair_sources = {body['stock_id']: actions.get(body['rework_id'], {}).get('stock_id')
                          for body in actions.values() if body.get('stock_id') and body.get('rework_id')}
    for row in rows:
        entry = entry_data(row)
        if repair := repair_sources.get(row.id):
            entry['data'].setdefault('subcontract_rework_source_id', repair)
        if links:
            apply_purchase_attribution(entry, links, active_for_date=entry['id'] in active_links)
        yield entry


def initial_stock(db, warehouse, *, through=None, periods=None, receipt_packages=None):
    stock = {}
    if warehouse != 'fabric':
        return stock
    from app.services.fabric_receiving import ensure_schema as receiving_schema
    receiving_schema(db)
    periods = periods or fabric_periods.load(db)
    query = (select(FabricStockBatch, FabricInventoryMovement, FabricReceipt).join(FabricInventoryMovement,
        (FabricInventoryMovement.batch_id == FabricStockBatch.id) & (FabricInventoryMovement.factory_id == FACTORY)
        & (FabricInventoryMovement.kind == 'RECEIPT')).join(FabricReceipt, FabricReceipt.id == FabricStockBatch.receipt_id)
        .where(FabricStockBatch.factory_id == FACTORY, FabricReceipt.factory_id == FACTORY))
    if through is not None:
        query = query.where(FabricReceipt.receipt_date <= through)
    rows = db.execute(query)
    receipt_evidence = {}
    for batch, movement, receipt in rows:
        if receipt.id not in receipt_evidence:
            evidence = json.loads(receipt.payload_json)
            if receipt_packages is not None and evidence.get('packaging'):
                receipt_packages[receipt.id] = evidence['packaging']
            receipt_evidence[receipt.id] = (json.loads(receipt.source_json), evidence,
                {item['batch_id']: item for item in evidence.get('receipt_lines', ()) if item.get('batch_id')})
        facts, evidence, allocation = receipt_evidence[receipt.id]
        from app.services.fabric_sources import source_traits
        saved_location = evidence.get('batch_locations', {}).get(batch.id, {})
        stock[batch.id] = {'id': batch.id, 'item_code': facts.get('material_code', ''), 'item_name': facts.get('material_name', ''),
            'unit': receipt.unit, 'process_state': '', 'material_category': batch.material_category, 'location': batch.location,
            'location_id': saved_location.get('id', ''), 'location_snapshot': saved_location,
            'inbound_quantity': movement.quantity, 'outbound_quantity': '0', 'transfer_quantity': '0',
            'lot': batch.dye_lot, 'roll_no': batch.roll_no, 'quantity': movement.quantity, 'quality_status': batch.quality_status,
            'source_no': receipt.delivery_reference, 'source_document': receipt.id, 'production_no': facts.get('production_no', ''),
            'received_on': receipt.receipt_date, 'accounting_month': periods.date_month(receipt.receipt_date, 'RECEIPT'), 'counterparty': facts.get('supplier', ''), 'original_batch_id': batch.id,
            'actor_name': receipt.actor_name, 'occurred_at': receipt.occurred_at, 'receipt_note': evidence.get('note', ''),
            'receipt_stock_key': receipt.id, 'receipt_record_id': receipt.id, **source_traits(facts)}
        stock[batch.id]['procurement_receipt'] = {'source_line_id': receipt.source_line_id, 'source_facts': facts}
        stock[batch.id]['customer_name'] = evidence.get('customer_name', facts.get('customer_name', ''))
        stock[batch.id]['receipt_origin'] = dict(id=receipt.id, source_line_id=receipt.source_line_id,
            receipt_date=receipt.receipt_date, quantity=receipt.quantity,
            delivery_reference=evidence.get('delivery_reference', receipt.delivery_reference),
            pricing={key: evidence[key] for key in ('unit_price', 'price_unit', 'currency', 'amount', 'price_basis', 'memo_unit_price', 'memo_price_unit', 'memo_currency') if key in evidence})
        stock[batch.id]['source_no'] = evidence.get('delivery_reference', receipt.delivery_reference)
        if evidence.get('spool_rule'):
            stock[batch.id]['spool_rule'] = evidence['spool_rule']
        if roll := allocation.get(batch.id):
            if group_id := roll.get('packaging_group_id'):
                stock[batch.id]['packaging_group_id'] = group_id
            if roll.get('valuation_segments'):
                stock[batch.id]['valuation_segments'] = dict(roll['valuation_segments'])
            if roll.get('physical_roll'):
                stock[batch.id]['physical_roll'] = True
    return stock


def batch_for(stock, key):
    if key not in stock:
        raise HTTPException(404, '所选批次不存在于当前仓库')
    return stock[key]


def original_for(entries, key, kinds):
    item = entries.get(key)
    if not item or item['kind'] not in kinds or item.get('reversed'):
        raise HTTPException(409, '原单不存在、已更正或不适用于本次业务')
    return item


def new_batch(stock, entry, data, quantity_value, base=None, quality='PENDING_INSPECTION'):
    row = copy.deepcopy(base) if base else {key: data.get(key, '') for key in
        ('item_code', 'item_name', 'unit', 'process_state', 'material_category', 'lot', 'roll_no', 'counterparty', 'production_no', 'style_no', 'customer_name', 'material_detail')}
    row.update(id=entry['id'], quantity=text(quantity_value), quality_status=quality, location=data['location'],
        source_no=data['source_no'], source_document=entry['id'], received_on=entry['business_date'], last_business_date=entry['business_date'])
    row.update(location_id=data.get('location_id', ''), location_snapshot=data.get('location_snapshot', {}),
        inbound_quantity='0' if entry['kind'] == 'TRANSFER' else text(quantity_value), outbound_quantity='0',
        transfer_quantity=text(quantity_value) if entry['kind'] == 'TRANSFER' else '0')
    if base:
        row.pop('valuation_segments', None)
        row.pop('supplier_returned_quantity', None)  # Physical returns start at zero in the new bin.
        row.pop('receipt_line_returned_quantity', None)
        row.pop('rework_quantity', None)
        row.update(opening_quantity='0', adjustment_quantity='0')
    if base and entry['kind'] == 'TRANSFER':
        for key in ('source_no', 'source_document', 'received_on'):
            row[key] = base[key]
    if entry.get('accounting_month'):
        row['accounting_month'] = entry['accounting_month']
    if data.get('spool_rule'):
        row['spool_rule'] = data['spool_rule']
    row.setdefault('original_batch_id', entry['id'])
    if not base and data.get('procurement_receipt'):
        row['procurement_receipt'] = copy.deepcopy(data['procurement_receipt'])
        from app.services.fabric_sources import source_traits
        row.update(source_traits(data['procurement_receipt'].get('source_facts') or {}))
    if not base and entry['kind'] == 'RECEIPT' and (data.get('handover_document_id') or data.get('manual_receipt_id')):
        from app.services.fabric_sources import stock_receipt_key
        row['receipt_stock_key'] = stock_receipt_key(entry['id'], data)
        row['receipt_record_id'] = data.get('manual_receipt_id') or entry['id']
        if group_id := data.get('packaging_group_id'):
            row['packaging_group_id'] = group_id
    if not base and data.get('release_id'):
        row['release_id'] = data['release_id']
    if not base and data.get('valuation_segments'):
        row['valuation_segments'] = dict(data['valuation_segments'])
    if not base and data.get('subcontract_order_id'):
        row['subcontract_order_id'] = data['subcontract_order_id']
        if data.get('subcontract_attribution'):
            row['subcontract_attribution'] = copy.deepcopy(data['subcontract_attribution'])
            row['subcontract_attribution'].setdefault('valuation_origin', entry['id'])
            if data.get('processing_fee_version'):
                for share in row['subcontract_attribution']['shares']:
                    # Link quantities, not current prices. A later quote must
                    # follow the same fractions through moves and repairs.
                    share.setdefault('processing_units', {})[entry['id']] = share['quantity']
        if data.get('shared_ownership'):
            row['shared_ownership'] = True
        if data.get('stock_policy_history'):
            row['stock_policy_history'] = copy.deepcopy(data['stock_policy_history'])
        if data.get('subcontract_source_ids'):
            row['subcontract_source_ids'] = list(data['subcontract_source_ids'])
    if not base and data.get('physical_roll'):
        row['physical_roll'] = True
    stock[entry['id']] = row


def same_item(batch, data):
    return all(batch.get(key, '') == data.get(key, '') for key in ('item_code', 'unit', 'process_state'))


def same_semi_spec(batch, request):
    return (same_item(batch, request) and batch.get('item_name', '') == request.get('item_name', '')
            and (not request.get('part') or request['part'] == batch.get('part')))


def describe_item(data, batch, *, warehouse=None):
    for key in ('item_code', 'item_name', 'unit', 'process_state', 'material_category', 'lot', 'roll_no'):
        data[key] = batch.get(key, '')
    if batch.get('release_id'):
        data.update(release_id=batch['release_id'], production_no=batch['production_no'])
    elif warehouse == 'semi':
        # An opening balance or a paper receipt can identify its production
        # order before a digital release exists. Keep that identity on every
        # handoff, without attaching an inferred release or trusting form text.
        data['production_no'] = batch.get('production_no') or ''


def supplier_return_limit(batch, root, entries):
    """A stock gain cannot increase the amount returnable against a receipt line."""
    receipt = entries.get(root['id'])
    if receipt:
        allowed = (receipt['kind'] in {'RECEIPT', 'SUPPLIER_REPLACEMENT'} or root.get('cutting_return_id') == root['id']
                   or (receipt['kind'] == 'OPENING' and bool(receipt['data'].get('receipt_supplier_id'))))
        if not allowed or receipt.get('reversed') or receipt['data'].get('subcontract_order_id'):
            return Decimal(0)
    elif not root.get('receipt_origin'):
        return Decimal(0)
    if batch.get('original_batch_id') != root['id'] or not root.get('counterparty'):
        return Decimal(0)
    basis = root['opening_quantity'] if root.get('inventory_origin') == 'OPENING' else root['inbound_quantity']
    outstanding = decimal(basis) - decimal(root.get('receipt_line_returned_quantity', '0'))
    return max(Decimal(0), min(outstanding, decimal(batch['quantity'])))


def subcontract_receipt_root(batch, entries):
    """Keep the cutting return's zero-cost stock root separate from the repair receipt."""
    root = batch['original_batch_id']
    if batch.get('cutting_return_id') != root:
        return root
    returned = entries.get(root, {})
    issued = entries.get(returned.get('data', {}).get('original_id'), {})
    candidate = batch.get('order_root_batch_id')
    receipt = entries.get(candidate, {})
    if (returned.get('kind') == 'RETURN' and not returned.get('reversed')
            and issued.get('kind') == 'ISSUE' and not issued.get('reversed')
            and issued['data'].get('source_system') == 'CUTTING_P3A'
            and issued.get('batch_snapshot', {}).get('original_batch_id') == candidate
            and receipt.get('kind') == 'RECEIPT' and not receipt.get('reversed')
            and receipt['data'].get('subcontract_stage') == 'RECEIVE'):
        return candidate
    return root


def subcontract_rework_roots(batch, entries):
    # The same return can be split across bins. The total reworked may exceed
    # neither the measured cutting return nor the original receipt.
    return dict.fromkeys((subcontract_receipt_root(batch, entries), batch['original_batch_id']))


def subcontract_rework_limit(batch, entries):
    outstanding = [decimal(entries[key]['data']['quantity'])
                   - decimal(entries[key].get('receipt_reworked_quantity', '0'))
                   for key in subcontract_rework_roots(batch, entries)]
    return max(Decimal(0), min(decimal(batch['quantity']), *outstanding))


def apply_semi_release_identity(data, entries, entry):
    release = original_for(entries, data['release_id'], {'SEMI_RELEASE'})
    if entry['business_date'] < release['business_date']:
        raise HTTPException(422, '业务日期不能早于放产日期')
    fields = ('production_no',)
    if entry['kind'] == 'RECEIPT':
        fields += ('item_code', 'item_name', 'unit', 'process_state')
    for field in fields:
        value = release['data'][field]
        if data.get(field) and data[field] != value:
            raise HTTPException(422, '生产单、产品、单位或加工状态与所选放产明细不符')
        data[field] = value


def validate_current_master(db, warehouse, body, stock, entries):
    """Current master checks run only on new postings, never reinterpret history."""
    kind = body['kind']
    if kind == 'SUPPLIER_REPLACEMENT':
        if warehouse != 'fabric':
            raise HTTPException(422, '供应商补回仅适用于布料仓')
        original = original_for(entries, body['original_id'], {'SUPPLIER_RETURN'})
        body['material_category'] = original['data']['material_category']
        body['item_code'] = original['data']['item_code']
        body['unit'] = original['data']['unit']
        if body['batch_id']:
            raise HTTPException(422, '供应商补回应按实物登记新批次')
    if kind in {'RECEIPT', 'SUPPLIER_REPLACEMENT', 'RETURN', 'TRANSFER', 'PROCESS_RETURN','PROCESS_LATE_RETURN', 'LOCATION_BIND', 'DEFECT_RETURN', 'REWORK_RETURN', 'DEFECT_TO_NORMAL'}:
        target = locations.resolve(db, warehouse, body.get('location_id', ''))
        if warehouse == 'fabric' and kind != 'LOCATION_BIND':
            identity = body
            if kind == 'TRANSFER':
                identity = batch_for(stock, body['batch_id'])
            elif kind == 'RETURN':
                identity = original_for(entries, body['original_id'], {'ISSUE', 'PACK_SEND'})['batch_snapshot']
            locations.validate_category(target, identity.get('material_category', ''))
        body['location_id'], body['location'], body['location_snapshot'] = target['id'], target['label'], target
    if kind in STOCK_DEBITS | {'LOCATION_BIND', 'REWORK_SEND'} | semi_stock_controls.KINDS:
        batch = batch_for(stock, body['batch_id'])
        if kind == 'LOCATION_BIND':
            if batch.get('location_id'):
                raise HTTPException(409, '该批次已经关联正式仓位；实际移动请使用调仓')
            if not body.get('confirmed') or not body.get('reason'):
                raise HTTPException(422, '请核实实物所在仓位，确认并填写核对依据')
            if decimal(batch['quantity']) <= 0:
                raise HTTPException(409, '该批次已无结余，无需核实仓位')
        else:
            locations.resolve(db, warehouse, batch.get('location_id', ''), inbound=False)
    if warehouse == 'semi':
        # Stop *new* source documents using known inactive catalog records.
        # Existing stock and original vouchers stay readable and may be legally
        # issued/returned/corrected; the operational unit is never rewritten.
        if kind in {'RECEIPT', 'REQUEST', 'TASK', 'SEMI_RELEASE'} or (kind == 'DEFECT_RETURN' and not body.get('original_id')):
            from app.services.semi_master import validate_source
            validate_source(db, body, entries)
        return
    if warehouse != 'fabric' or kind in {'QUALITY', 'CORRECTION', 'LOCATION_BIND'}:
        return
    from app.services.fabric_master import records, material_info
    current = records(db)
    if kind == 'RECEIPT':
        material = material_info({'material_code': body.get('item_code', ''),
                                  'material_name': body.get('item_name', ''), 'unit': body.get('unit', '')}, current)
        if material['material_category'] and material['material_category'] != body.get('material_category'):
            raise HTTPException(422, '物料分类与已确认基础资料不同，请刷新并核对资料')
    if kind == 'RECEIPT' and not (body.get('handover_supplier_id') or body.get('receipt_supplier_id') or body.get('subcontract_order_id')):
        from app.services.fabric_supplier_identity import receipt_supplier
        receipt_supplier(db, body.get('counterparty', ''))
    identity = stock.get(body.get('batch_id')) or body
    if body['kind'] not in {'RETURN', 'TRANSFER', 'SUPPLIER_RETURN', 'SUB_REWORK'}:
        for record in current:
            known = (record.kind == 'MATERIAL' and record.code == identity.get('item_code')) or (
                record.kind == 'UNIT' and identity.get('unit') in (record.code, record.name))
            if known and record.status == 'INACTIVE':
                raise HTTPException(422, '所选物料或单位已停用，请核对基础资料')


SOURCE_KINDS = {'RECEIPT', 'REQUEST', 'TASK', 'SEMI_RELEASE'}


def source_key(entry):
    data = entry['data']
    return entry['kind'], data.get('source_system', ''), data.get('source_no', ''), data.get('source_line', '')


class SourceIndex:
    """Source identity at this point in this warehouse's replay, including corrected vouchers."""
    def __init__(self, rows=()):
        self.active = defaultdict(set)
        self.history = defaultdict(list)
        for row in rows:
            if row['kind'] in SOURCE_KINDS:
                self.add(row)

    def add(self, row):
        key = source_key(row)
        insort(self.history[key], (row['sequence'], row['id']))
        if not row.get('reversed'):
            self.active[key].add(row['id'])

    def rekey(self, row, previous):
        if previous != source_key(row):
            self.history[previous].remove((row['sequence'], row['id']))
            self.active[previous].discard(row['id'])
            self.add(row)

    def check(self, row):
        key = source_key(row)
        if self.active.get(key):
            raise HTTPException(409, '该来源明细已登记，请查看原单；版本变化不能重复记账')
        if prior := self.history.get(key):
            row['data']['replaces_id'] = prior[-1][1]


def correction_dependencies(target, entries, warehouse, cleared=()):
    """Preserve ledger order and the original per-kind rules for both preview and posting."""
    affected = {target['id'], target['data'].get('batch_id')}
    for later in entries.values():
        if later['id'] in cleared or later['sequence'] <= target['sequence']:
            continue
        if later['kind'] in {'CUTTING_RECEIPT', 'RETURN', 'SUPPLIER_REPLACEMENT'} and later.get('reversed'):
            continue
        data = later['data']
        if (warehouse == 'fabric' and later['kind'] == 'FABRIC_STOCK_POLICY' and data.get('batch_id') in affected
                and (data.get('shared_ownership') or data.get('action') == 'PRICE' or data.get('impairment'))):
            yield later, '原单后该批已有转共用或审定单价，请核对原凭证及受影响库存'
        elif later['kind'] == 'STOCKTAKE' and data.get('batch_id') in affected:
            yield later, '该批次已确认盘点，不能直接冲销盘点前的原单；请核对后重新盘点'
        elif any(data.get(key) == target['id'] for key in ('batch_id', 'original_id', 'task_id')):
            yield later, '原单已有后续质检、收发或交接，不能直接冲销'


def apply_entry(stock, entries, entry, warehouse, sources=None):
    """Validate and apply a document to an isolated projection, before writing any row."""
    data, kind, identifier = entry['data'], entry['kind'], entry['id']
    from app.services.cutting_materials import projection_event
    if not (warehouse == 'semi' and kind == 'REQUEST_CLOSE') and projection_event(stock, entries, entry):
        return
    if warehouse == 'fabric' and (kind in {'OPENING', 'STOCKTAKE', 'OPENING_IMPORT'} or kind.startswith('STOCKTAKE_')):
        from app.services.fabric_inventory_setup import apply_inventory_entry
        apply_inventory_entry(stock, entries, entry)
        return
    if warehouse == 'fabric' and kind == 'CORRECTION' and data.get('original_id', '').startswith('FR-'):
        from app.services.fabric_receipt_corrections import apply_original_reversal
        apply_original_reversal(stock, entries, entry)
        return
    if warehouse == 'fabric' and kind == RECEIPT_METADATA_KIND:
        from app.services.fabric_receipt_metadata import apply_metadata
        renamed = [(old, source_key(old)) for key in data['receipt_ids']
                   if sources is not None and (old := entries.get(key)) and old['kind'] == 'RECEIPT']
        apply_metadata(stock, entries, entry)
        for old, previous in renamed:
            sources.rekey(old, previous)
    if warehouse == 'fabric' and kind == 'FABRIC_STOCK_POLICY':
        from app.services.fabric_stock_policy import apply_entry as apply_stock_policy
        apply_stock_policy(stock, entries, entry)
        return
    if kind == 'SUB_CUTOVER_RAW':
        entry.update(batch_snapshot=data['batch_snapshot'], returned_quantity='0')
    if warehouse == 'fabric' and data.get('cutover_carry') and kind in {'ISSUE', 'SUPPLIER_RETURN'}:
        entry['batch_snapshot'] = data['batch_snapshot']
        if kind == 'ISSUE':
            request = original_for(entries, data['original_id'], {'REQUEST'})
            if request.get('closed') or not request['data'].get('cutting_request'):
                raise HTTPException(422, '切账实发须关联仍在办理的裁床申请')
            issued = decimal(request.get('issued_quantity')) + decimal(data['quantity'])
            if issued > decimal(request['data']['quantity']):
                raise HTTPException(409, '承接数量超过裁床申请未发余额')
            request['issued_quantity'] = text(issued)
            entry.update(cutting_received_quantity='0', returned_quantity='0')
        else:
            entry['replaced_quantity'] = '0'
        entries[identifier] = entry
        return
    if kind in INTERNAL_RECORDS:
        entries[identifier] = entry
        return
    if warehouse == 'semi':
        from app.services import semi_receipt_flow, semi_opening_carry
        if semi_opening_carry.apply(stock,entries,entry):
            return
        if semi_receipt_flow.apply(stock,entries,entry):
            return
        if kind=='SEMI_RELEASE_CHANGE':
            target=original_for(entries,data['original_id'],{'SEMI_RELEASE'})
            target['data']['quantity']=data['quantity']
            target['plan_changed']=True
            target['plan_change_id']=entry['id']
            entries[identifier]=entry
            return
        from app.services import semi_flow_reviews
        from app.services import semi_allocation_review, semi_late_review
        if semi_late_review.apply(entries,entry) or semi_allocation_review.apply(stock,entries,entry) or semi_flow_reviews.apply(stock,entries,entry) or semi_inventory_ledger.apply(stock, entries, entry) or semi_handoffs.apply(stock, entries, entry):
            return
    if kind == 'LOCATION_BIND':
        batch = batch_for(stock, data['batch_id'])
        entry['batch_snapshot'] = copy.deepcopy(batch)
        describe_item(data, batch, warehouse=warehouse)
        data['previous_location'] = batch['location']
        batch.update(location_id=data['location_id'], location=data['location'], location_snapshot=data['location_snapshot'])
        entries[identifier] = entry
        return
    q = quantity(data['quantity'], '本次数量') if kind not in {'QUALITY', 'CORRECTION'} else Decimal(0)
    if kind not in {'QUALITY', 'CORRECTION'}:
        data['quantity'] = text(q)
    for allocation in data.get('allocations', []):
        allocation['quantity'] = text(quantity(allocation['quantity'], '分配数量'))
    if kind == 'QUALITY':
        batch = batch_for(stock, data['batch_id'])
        if entry['business_date'] < batch.get('last_business_date', batch['received_on']):
            raise HTTPException(409, '业务日期早于该批次最近一次操作，请核对实际日期及补录依据')
    if kind in SOURCE_KINDS:
        if kind == 'SEMI_RELEASE':
            required(data, 'production_no', 'part')
        else:
            required(data, 'counterparty')
        if kind in {'RECEIPT', 'TASK'} and data.get('release_id'):
            apply_semi_release_identity(data, entries, entry)
        required(data, 'source_no', 'item_code', 'item_name', 'unit', 'source_line')
        if warehouse == 'semi':
            required(data, 'process_state')
        if warehouse == 'semi':
            from app.services.semi_paper import source_identity, distinct_receipt_parties
            candidates = entries.source_rows(kind, data) if isinstance(entries, SemiProjectionEntries) else entries.values()
            replaying = isinstance(entries, SemiProjectionEntries) and entries.replaying
            for old in candidates:
                old_data = old['data']
                if kind == 'RECEIPT' and distinct_receipt_parties(old_data, data):
                    continue
                # Replay keeps the exact source comparison used on historical postings.
                # New commands also check width, copied spaces and letter case.
                if old['kind'] == kind and (all(data.get(k, '') == old_data.get(k, '') for k in ('source_system', 'source_no', 'source_line'))
                                            if replaying else source_identity(data) == source_identity(old_data)):
                    if not old.get('reversed'):
                        if replaying:
                            # Historical conflict remains visible as both original
                            # postings. A new command still rejects the same source.
                            entries.source_conflicts.append({'source_no':data.get('source_no',''),'source_line':data.get('source_line',''),
                                 'first_date':old['business_date'],'second_date':entry['business_date'],'first_id':old['id'],'second_id':entry['id']})
                            continue
                        raise HTTPException(409, '该来源明细已登记，请查看原单；版本变化不能重复记账')
                    data['replaces_id'] = old['id']
        else:
            if sources is None:
                sources = SourceIndex(entries.values())
            sources.check(entry)
        if kind == 'RECEIPT':
            required(data, 'location')
            if warehouse == 'fabric' and data['material_category'] == 'FABRIC':
                required(data, 'lot')
            new_batch(stock, entry, data, q)
            if warehouse=='semi' and data.get('receipt_group_id'):
                stock[identifier].update({k:data[k] for k in ('receipt_class','receipt_group_id','reported_quantity','part','customer_ref','price_ref','batch_bucket') if k in data})
            if warehouse == 'fabric':
                stock[identifier]['receipt_note'] = data.get('reason', '')
                pricing = data if data.get('price_basis') or data.get('awaiting_purchase_price') else data.get('handover_line_snapshot') or data
                stock[identifier]['pricing'] = {key: pricing[key] for key in ('unit_price', 'price_unit', 'currency', 'price_basis', 'price_note', 'memo_unit_price', 'memo_price_unit', 'memo_currency') if pricing.get(key)}
        elif kind == 'TASK':
            if warehouse != 'semi':
                raise HTTPException(422, '布料仓不建立半成品加工任务')
            required(data, 'purpose')
            entry.update(received_quantity='0')
        elif kind == 'REQUEST':
            entry.update(issued_quantity='0')
    elif kind == 'SUPPLIER_REPLACEMENT':
        returned = original_for(entries, data['original_id'], {'SUPPLIER_RETURN'})
        if returned['data'].get('supplier_return_policy') == 'NO_REPLACEMENT':
            raise HTTPException(409, '这笔退货已选退货不补，不能登记供应商补回')
        if warehouse != 'fabric' or entry['business_date'] < returned['business_date']:
            raise HTTPException(422, '补回日期不能早于本仓退货日期')
        replaced = decimal(returned.get('replaced_quantity', '0')) + q
        if replaced > decimal(returned['data']['quantity']):
            raise HTTPException(409, '本次补回超过这笔退料尚待补回的数量')
        root_id = returned['data']['original_id']
        carried = returned['data'].get('cutover_carry')
        root = returned['batch_snapshot'] if carried else stock[root_id]
        for key in ('item_code', 'item_name', 'unit', 'material_category', 'counterparty', 'production_no', 'customer_name'):
            data[key] = root.get(key, '')
        at_return = returned.get('batch_snapshot', root)
        if at_return.get('shared_ownership') or root.get('shared_ownership'):
            data['customer_name'] = at_return['customer_name']
        required(data, 'location')
        if data['material_category'] == 'FABRIC':
            required(data, 'lot')
        receipt = returned['data'] if carried else entries.get(root_id, {}).get('data', {})
        data['receipt_supplier_id'] = receipt.get('handover_supplier_id') or receipt.get('receipt_supplier_id', '')
        data['source_no'] = data['source_no'] or returned['id']
        data['source_line'] = returned['id']
        origin = root if carried else stock[root.get('order_root_batch_id', root_id)]
        pricing = at_return.get('valuation_override') or origin.get('receipt_origin', {}).get('pricing') or origin.get('pricing', {})
        price_fields = ('unit_price', 'price_unit', 'currency', 'price_basis', 'price_note', 'memo_unit_price', 'memo_price_unit', 'memo_currency')
        frozen = data.setdefault('replacement_valuation', {'pricing': {key: pricing[key] for key in price_fields if key in pricing},
                                                          'customer_name': at_return.get('customer_name', '')})
        data.update(frozen['pricing'], customer_name=frozen['customer_name'])
        data['cutting_return_id'] = root.get('cutting_return_id', '')
        data['cutting_issue_id'] = root.get('cutting_issue_id', '')
        new_batch(stock, entry, data, q)
        batch = stock[identifier]
        for field in ('inventory_status', 'stock_policy_history', 'shared_ownership'):
            if field in at_return:
                batch[field] = copy.deepcopy(at_return[field])
        restored = fabric_rolls.returned_segments(returned, q, data.get('moved_segments'))
        if restored:
            data['moved_segments'] = restored
            batch['valuation_segments'] = dict(restored)
        batch['order_root_batch_id'] = identifier if carried else root.get('order_root_batch_id', root_id)
        # The replacement has its own return quota. Only its valuation comes from the original receipt.
        batch['valuation_override'] = frozen['pricing'].copy()
        batch['pricing'] = frozen['pricing'].copy()
        for field in ('cutting_return_id', 'cutting_issue_id'):
            if data[field]:
                batch[field] = data[field]
        if root.get('procurement_receipt'):
            batch['procurement_receipt'] = copy.deepcopy(root['procurement_receipt'])
            from app.services.fabric_sources import source_traits
            batch.update(source_traits(root['procurement_receipt'].get('source_facts') or {}))
        returned['replaced_quantity'] = text(replaced)
    elif kind == 'QUALITY':
        batch = batch_for(stock, data['batch_id'])
        if entry['business_date'] < batch['received_on']:
            raise HTTPException(422, '质检日期不能早于该批次收货日期')
        required(data, 'responsible_person')
        if data['quality_status'] == batch['quality_status']:
            raise HTTPException(409, '该批次已是所选质量状态')
        entry['previous_quality'] = batch['quality_status']
        describe_item(data, batch, warehouse=warehouse)
        entry['batch_snapshot'] = copy.deepcopy(batch)
        batch['quality_status'] = data['quality_status']
        batch['last_business_date'] = entry['business_date']
    elif kind in STOCK_DEBITS:
        batch = batch_for(stock, data['batch_id'])
        if warehouse == 'semi':
            semi_handoffs.transfer_or_outbound(batch, kind)
        if entry['business_date'] < batch['received_on']:
            raise HTTPException(409 if warehouse == 'fabric' else 422, '发出或移库日期不能早于该批次收货日期')
        if q > decimal(batch['quantity']):
            raise HTTPException(409, '本次数量超过当前批次结余，请刷新后核对')
        if kind == 'SUPPLIER_RETURN':
            if warehouse != 'fabric':
                raise HTTPException(422, '退给供应商仅适用于布料仓')
            root = batch_for(stock, data['original_id'])
            if q > supplier_return_limit(batch, root, entries):
                raise HTTPException(409, '超过该入库行当前可退数量，请刷新并核对批次')
            data.update(counterparty=root['counterparty'], source_no=root['source_no'], source_line=root['id'],
                        location=batch['location'], location_id=batch.get('location_id', ''))
            for field in ('cutting_return_id', 'cutting_issue_id'):
                if batch.get(field):
                    data[field] = batch[field]
            root['receipt_line_returned_quantity'] = text(decimal(root.get('receipt_line_returned_quantity', '0')) + q)
        if kind == 'SUB_REWORK':
            data.update(location=batch['location'], location_id=batch.get('location_id', ''))
            for key in subcontract_rework_roots(batch, entries):
                receipt = entries[key]
                receipt['receipt_reworked_quantity'] = text(decimal(receipt.get('receipt_reworked_quantity', '0')) + q)
        if kind in OUTBOUND and batch['quality_status'] in {'REJECTED', 'HOLD'}:
            if warehouse == 'semi' and batch.get('stock_hold_id'):
                raise HTTPException(409, '该批次已按通知暂停发料，请核对解除暂停的依据')
            raise HTTPException(409, '该批次有不合格或暂停记录，请交 QC 处理后再出库')
        required(data, 'counterparty' if kind != 'TRANSFER' else 'location')
        if kind == 'TRANSFER':
            if (data.get('location_id') and data['location_id'] == batch.get('location_id')) or (not data.get('location_id') and data['location'].casefold() == batch['location'].casefold()):
                raise HTTPException(422, '目标仓位须与来源仓位不同')
            new_batch(stock, entry, data, q, batch, batch['quality_status'])
        if kind == 'ISSUE':
            request = original_for(entries, data['original_id'], {'REQUEST'}) if data['original_id'] else None
            if request:
                if request.get('closed'):
                    raise HTTPException(409, '申请未发余量已关闭，不能继续出库')
                if warehouse == 'semi' and entry['business_date'] < request.get('reopened_on', ''):
                    raise HTTPException(409, '发料日期不能早于原申请重新开放日期')
                if entry['business_date'] < request['business_date']:
                    raise HTTPException(422, '发料日期不能早于申请日期')
                if not same_item(batch, request['data']) or data['counterparty'] != request['data']['counterparty']:
                    raise HTTPException(422, '批次物料、单位、加工状态或领用方与申请不符')
                if warehouse == 'semi' and (batch.get('production_no') or '') != (request['data'].get('production_no') or '') and not (data.get('borrow_approved') and data.get('review_request_id') and data.get('borrow_source_order')==batch.get('production_no') and data.get('borrow_target_order')==request['data'].get('production_no')):
                    if isinstance(entries, SemiProjectionEntries) and entries.replaying:
                        entries.source_conflicts.append({'source_no': request['data'].get('source_no',''), 'source_line': request['data'].get('source_line',''),
                            'first_date': batch['received_on'], 'second_date': entry['business_date'], 'first_id': batch['id'], 'second_id': entry['id'],
                            'reason': '历史实发批次与原申请生产单归属不同或未明，保留原账待核'})
                    else:
                        raise HTTPException(422, '批次与原申请生产单归属不同或未明；请核对原单，不允许默认跨单借料')
                extra = decimal(request['issued_quantity']) + q - decimal(request['data']['quantity'])
                if extra > 0:
                    if warehouse == 'semi':
                        original = request['data']
                        maximum = max(Decimal(0), decimal(original['quantity']) - decimal(request['issued_quantity']))
                        raise HTTPException(409, f"累计实发不能超过申请量：申请 {original.get('source_no') or '原号未明'} / {original.get('source_line') or '原行未明'} · {original.get('item_code', '')} {original.get('item_name', '')}，本行最多可发 {text(maximum)} {original.get('unit', '')}，本次填 {text(q)} {original.get('unit', '')}")
                    policy = data.get('fabric_over_issue') if warehouse == 'fabric' else None
                    if not policy or policy['original_id'] != request['id'] or extra > decimal(policy['extra_quantity']):
                        raise HTTPException(409, '累计实发不能超过申请量')
            allocation_total = sum((quantity(a['quantity'], '分配数量') for a in data['allocations']), Decimal(0))
            if data['allocations'] and allocation_total != q:
                raise HTTPException(422, '分配数量合计须等于本次实发，分配不重复扣库存')
            if request:
                if warehouse=='semi':
                    data['requesting_department']=request['data'].get('requesting_department','')
                request['issued_quantity'] = text(decimal(request['issued_quantity']) + q)
        if kind == 'PROCESS_SEND':
            if warehouse != 'semi':
                raise HTTPException(422, '加工交接只适用于半成品仓')
            task = original_for(entries, data['task_id'], {'TASK'})
            semi_handoffs.require_open(task)
            if entry['business_date'] < task['business_date']:
                raise HTTPException(422, '加工发出日期不能早于任务日期')
            if data['counterparty'] != task['data']['counterparty']:
                raise HTTPException(422, '加工方与任务不符')
            if (task['data'].get('release_id') or '') != (batch.get('release_id') or ''):
                if isinstance(entries,SemiProjectionEntries) and entries.replaying:
                    entries.source_conflicts.append({'source_no':data.get('source_no',''),'source_line':data.get('source_line',''),
                        'first_date':batch['received_on'],'second_date':entry['business_date'],'first_id':batch['id'],'second_id':entry['id'],
                        'reason':'历史发出与当日放产归属不一致'})
                else:
                    raise HTTPException(422, '批次与加工任务所关联的放产明细不一致')
            entry.update(consumed_quantity='0', returned_quantity='0')
        if kind == 'PACK_SEND':
            if warehouse != 'semi':
                raise HTTPException(422, '包装交接只适用于半成品仓')
            entry.update(received_quantity='0')
        entry['batch_snapshot'] = copy.deepcopy(batch)
        describe_item(data, batch, warehouse=warehouse)
        if warehouse == 'fabric':
            if kind == 'TRANSFER' and batch.get('physical_roll') and q < decimal(batch['quantity']):
                # Two positions after a partial transfer cannot both prove one whole roll.
                batch['physical_roll'] = False
                stock[identifier]['physical_roll'] = False
            moved = fabric_rolls.debit_segments(batch, q, data.get('moved_segments'))
            if moved:
                data['moved_segments'] = moved
                if kind == 'TRANSFER':
                    stock[identifier]['valuation_segments'] = dict(moved)
            if attribution := batch.get('subcontract_attribution'):
                attributed = data.get('moved_subcontract_attribution') or ownership.portion(attribution, q)
                data['moved_subcontract_attribution'] = attributed
                batch['subcontract_attribution'] = ownership.change_balance(attribution, attributed, -1)
                if kind == 'TRANSFER':
                    stock[identifier]['subcontract_attribution'] = attributed
                elif kind == 'ISSUE':
                    entry['returnable_subcontract_attribution'] = attributed
            fabric_rolls.trace_flow(batch, data, decimal(batch['quantity']), q, identifier)
            if kind == 'TRANSFER' and data.get('roll_flow'):
                data['roll_flow']['destination_batch_id'] = identifier
        entry['returned_quantity'] = '0'
        flow = DEBIT_COUNTER.get(kind, 'outbound_quantity')
        batch[flow] = text(decimal(batch.get(flow, '0')) + (-q if kind == 'TRANSFER' else q))
        batch['quantity'] = text(decimal(batch['quantity']) - q)
        batch['last_business_date'] = max(entry['business_date'], batch.get('last_business_date', batch['received_on']))
    elif kind == 'RETURN':
        original = original_for(entries, data['original_id'], {'ISSUE', 'PACK_SEND'})
        entry['batch_snapshot'] = copy.deepcopy(original['batch_snapshot'])
        describe_item(data, original['batch_snapshot'], warehouse=warehouse)
        data['counterparty'] = original['data']['counterparty']
        if entry['business_date'] < original['business_date']:
            raise HTTPException(422, '回货或回执日期不能早于原发出日期')
        required(data, 'location')
        used = decimal(original['returned_quantity'])
        if original['kind'] == 'PACK_SEND':
            semi_handoffs.require_open(original)
            used += decimal(original['received_quantity'])
            semi_handoffs.pack_notice_actual(entries,data,q)
        if used + q > decimal(original['data']['quantity']):
            raise HTTPException(409, '累计退回不能超过原实发可退数量')
        original['returned_quantity'] = text(decimal(original['returned_quantity']) + q)
        new_batch(stock, entry, data, q, original['batch_snapshot'])
        if warehouse == 'fabric':
            # A return records measured leftovers. It has no inspected whole-roll count.
            stock[identifier].pop('physical_roll', None)
            from app.services.cutting_materials import SOURCE
            if attribution := original.get('returnable_subcontract_attribution'):
                restored = data.get('moved_subcontract_attribution') or ownership.portion(attribution, q)
                data['moved_subcontract_attribution'] = restored
                original['returnable_subcontract_attribution'] = ownership.change_balance(attribution, restored, -1)
                stock[identifier]['subcontract_attribution'] = (
                    ownership.zero_cost(restored) if original['data'].get('source_system') == SOURCE else restored)
            returned = fabric_rolls.returned_segments(original, q, data.get('moved_segments'))
            if returned:
                data['moved_segments'] = returned
                # The return carries the exact issued segments as evidence. Cutting
                # leftovers have already charged production before returning.
                stock[identifier]['valuation_segments'] = (
                    fabric_rolls.segments(0, q) if original['data'].get('source_system') == SOURCE else dict(returned)
                )
            if original['data'].get('source_system') == SOURCE:
                returned_batch = stock[identifier]
                original_root = original['batch_snapshot'] if original['data'].get('cutover_carry') else stock[
                    returned_batch.get('order_root_batch_id') or returned_batch['original_batch_id']]
                pricing = original['batch_snapshot'].get('valuation_override') or original_root.get('receipt_origin', {}).get('pricing') or original_root.get('pricing', {})
                memo = {
                    'unit_price': '0', 'price_unit': data['unit'], 'currency': pricing.get('currency') or pricing.get('memo_currency', ''),
                    'price_basis': '裁床退料金额为 0，保留备注单价',
                    'memo_unit_price': pricing.get('memo_unit_price') or pricing.get('unit_price', ''),
                    'memo_price_unit': pricing.get('memo_price_unit') or pricing.get('price_unit', ''),
                    'memo_currency': pricing.get('memo_currency') or pricing.get('currency', ''),
                }
                data.update(memo, cutting_return_id=identifier, cutting_issue_id=original['id'])
                returned_batch.pop('receipt_origin', None)
                returned_batch.update(valuation_segments=fabric_rolls.segments(0, q),
                    valuation_override=memo, pricing=memo, cutting_return_id=identifier,
                    cutting_issue_id=original['id'], original_batch_id=identifier,
                    order_root_batch_id=identifier if original['data'].get('cutover_carry') else original_root['id'],
                    counterparty=original_root.get('counterparty', ''))
            if flow := original['data'].get('roll_flow'):
                data['roll_flow'] = {**flow, 'document_id': identifier, 'moved_quantity': text(q),
                                     'destination': data['location'], 'destination_batch_id': identifier}
            root = batch_for(stock, stock[identifier]['original_batch_id'])
            if not root.get('shared_ownership') and not stock[identifier].get('shared_ownership'):
                stock[identifier]['customer_name'] = root.get('customer_name', '')
            if root.get('metadata_history'):
                stock[identifier]['metadata_history'] = copy.deepcopy(root['metadata_history'])
    elif kind == 'CORRECTION':
        required(data, 'reason')
        target = original_for(entries, data['original_id'], STOCK_DEBITS | {'RECEIPT', 'RETURN', 'SUPPLIER_REPLACEMENT', 'SEMI_RELEASE', 'TASK'})
        if target['data'].get('cutover_carry'):
            raise HTTPException(409, '切账承接凭证须保留原始依据，请按实际核对后续办理凭证')
        if entry['business_date'] < target['business_date']:
            raise HTTPException(422, '更正日期不能早于原业务日期')
        if target['kind'] in {'SEMI_RELEASE', 'TASK'}:
            if target['kind'] == 'SEMI_RELEASE' and any(
                later['data'].get('release_id') == target['id'] and later['kind'] != 'CORRECTION' and not later.get('reversed')
                for later in entries.values()
            ):
                raise HTTPException(409, '放产明细已有有效收货或加工记录，请先核对关联单据')
            if target['kind'] == 'TASK' and (not target['data'].get('release_id') or any(
                later['kind'] == 'PROCESS_SEND' and later['data'].get('task_id') == target['id'] and not later.get('reversed')
                for later in entries.values()
            )):
                raise HTTPException(409, '仅可冲销已关联放产且无有效发出记录的加工任务')
            for key in ('item_code', 'item_name', 'unit', 'process_state', 'quantity', 'production_no', 'part', 'label_code'):
                data[key] = target['data'].get(key, '')
            data.update(release_id=target['data'].get('release_id') or target['id'], reversed_kind=target['kind'])
            target['reversed'] = True
            if sources is not None:
                sources.active[source_key(target)].discard(target['id'])
            entries[identifier] = entry
            return
        if warehouse == 'semi':
            semi_handoffs.validate_correction(entries, entry, target)
            if target['kind'] == 'ISSUE' and target['data'].get('original_id'):
                request = entries[target['data']['original_id']]
                if request.get('closed'):
                    raise HTTPException(409, '原申请已关闭未发余量，请先核对并撤销关闭凭证')
            if target['kind'] == 'RETURN' and entries[target['data']['original_id']]['kind'] == 'PACK_SEND':
                semi_handoffs.require_open(entries[target['data']['original_id']])
        else:
            cleared = set()
            if warehouse == 'fabric' and target['kind'] == 'RECEIPT':
                from app.services.fabric_receipt_corrections import check_receipt_dependencies
                cleared = check_receipt_dependencies(stock, entries, {target['id']}, entry['business_date'])
            for later, message in correction_dependencies(target, entries, warehouse, cleared):
                if warehouse == 'fabric' and target['kind'] != 'RECEIPT':
                    from app.services.fabric_movement_corrections import conflict_message
                    message = conflict_message(later, message)
                raise HTTPException(409, message)
        tq = decimal(target['data']['quantity'])
        describe_item(data, target.get('batch_snapshot') or batch_for(stock, target['id']), warehouse=warehouse)
        data['quantity'] = text(tq)
        data['reversed_kind'] = target['kind']
        if target['kind'] == 'SUPPLIER_RETURN':
            data['supplier_return_policy'] = target['data'].get('supplier_return_policy', 'SUPPLIER_FREE')
        data['counterparty'] = target['data']['counterparty']
        if target['kind'] in {'RECEIPT', 'TRANSFER', 'RETURN', 'SUPPLIER_REPLACEMENT'}:
            if decimal(batch_for(stock, target['id'])['quantity']) != tq:
                raise HTTPException(409, '原批次数量已变化，不能直接冲销')
            stock[target['id']]['quantity'] = '0'
            if 'valuation_segments' in stock[target['id']]:
                data['reversed_segments'] = stock[target['id']]['valuation_segments']
                stock[target['id']]['valuation_segments'] = fabric_rolls.segments(0, 0)
            batch = stock[target['id']]
            if attribution := batch.get('subcontract_attribution'):
                batch['subcontract_attribution'] = ownership.portion(attribution, Decimal(0))
            flow = 'transfer_quantity' if target['kind'] == 'TRANSFER' else 'inbound_quantity'
            stock[target['id']][flow] = '0'
        if target['kind'] == 'SUPPLIER_REPLACEMENT':
            returned = entries[target['data']['original_id']]
            returned['replaced_quantity'] = text(decimal(returned['replaced_quantity']) - tq)
            fabric_rolls.credit_segments(returned, target['data'].get('moved_segments'), -1)
        if target['kind'] == 'SUPPLIER_RETURN':
            root = stock[target['data']['original_id']]
            root['receipt_line_returned_quantity'] = text(decimal(root['receipt_line_returned_quantity']) - tq)
        if target['kind'] == 'RETURN':
            issue = entries[target['data']['original_id']]
            issue['returned_quantity'] = text(decimal(issue['returned_quantity']) - tq)
            if warehouse == 'fabric':
                fabric_rolls.credit_segments(issue, target['data'].get('moved_segments'), -1)
                if attributed := target['data'].get('moved_subcontract_attribution'):
                    issue['returnable_subcontract_attribution'] = ownership.change_balance(
                        issue['returnable_subcontract_attribution'], attributed, 1)
                    data['restored_subcontract_attribution'] = attributed
            if warehouse=='semi' and issue['kind']=='PACK_SEND':
                semi_handoffs.pack_notice_actual(entries,target['data'],-tq)
        if target['kind'] not in {'RECEIPT', 'RETURN', 'SUPPLIER_REPLACEMENT'}:
            batch = batch_for(stock, target['data']['batch_id'])
            flow = DEBIT_COUNTER.get(target['kind'], 'outbound_quantity')
            batch[flow] = text(decimal(batch.get(flow, '0')) + (tq if target['kind'] == 'TRANSFER' else -tq))
            batch['quantity'] = text(decimal(batch['quantity']) + tq)
            if warehouse == 'fabric' and target['data'].get('moved_segments'):
                restored = target['data']['moved_segments']
                fabric_rolls.restore_segments(batch, restored)
                data['restored_segments'] = restored
            if warehouse == 'fabric' and (attributed := target['data'].get('moved_subcontract_attribution')):
                batch['subcontract_attribution'] = ownership.change_balance(batch['subcontract_attribution'], attributed, 1)
                data['restored_subcontract_attribution'] = attributed
            if warehouse == 'fabric' and target['kind'] == 'TRANSFER' and target['batch_snapshot'].get('physical_roll'):
                batch['physical_roll'] = not any(
                    part['id'] != batch['id'] and part['original_batch_id'] == batch['original_batch_id']
                    and decimal(part['quantity']) > 0 for part in stock.values()
                )
            batch['last_business_date'] = max(entry['business_date'], batch.get('last_business_date', batch['received_on']))
            if target['kind'] == 'SUB_REWORK':
                for key in subcontract_rework_roots(batch, entries):
                    receipt = entries[key]
                    receipt['receipt_reworked_quantity'] = text(decimal(receipt['receipt_reworked_quantity']) - tq)
        if target['kind'] == 'ISSUE' and target['data']['original_id']:
            request = entries[target['data']['original_id']]
            request['issued_quantity'] = text(decimal(request['issued_quantity']) - tq)
        if warehouse == 'fabric' and target['data'].get('roll_flow'):
            data['roll_flow'] = {**target['data']['roll_flow'], 'document_id': identifier, 'reversal_of': target['id']}
        target['reversed'] = True
        if sources is not None and target['kind'] in SOURCE_KINDS:
            sources.active[source_key(target)].discard(target['id'])
    else:
        raise HTTPException(422, '不支持的仓库业务')
    entries[identifier] = entry
    if warehouse == 'fabric' and kind in SOURCE_KINDS:
        sources.add(entry)


class SemiProjectionEntries(dict):
    # Snapshot-local equality index; not a cache, no persisted data or
    # semantics change. Keep original row references so reversal flags and
    # chronological replaces_id behavior are exactly the same as full scan.
    INDEX_KINDS = {'RECEIPT','REQUEST','TASK','SEMI_RELEASE'}

    def __init__(self, *args, **kwargs):
        super().__init__()
        self._sources = {}
        self.replaying = False
        self.source_conflicts = []
        for key,value in dict(*args,**kwargs).items():
            self[key]=value

    @staticmethod
    def _key(kind, data):
        from app.services.semi_paper import source_identity
        return (kind, *source_identity(data))

    def __setitem__(self,key,row):
        super().__setitem__(key,row)
        if row['kind'] in self.INDEX_KINDS:
            self._sources.setdefault(self._key(row['kind'],row['data']),[]).append(row)

    def source_rows(self,kind,data):
        return self._sources.get(self._key(kind,data),())


def replay(db, warehouse, stock, daily=None, *, through=None, periods=None, observer=None, omit_release_import_meta=False):
    entries = SemiProjectionEntries() if warehouse == 'semi' else {}
    if isinstance(entries,SemiProjectionEntries):
        entries.replaying=True
    sources = SourceIndex() if warehouse == 'fabric' else None
    fees = None
    if warehouse == 'fabric':
        periods = periods or fabric_periods.load(db)
    for entry in operation_entries(db, warehouse, through=through, omit_release_import_meta=omit_release_import_meta):
        if through is not None and entry['business_date'] > through:
            continue
        if daily:
            before = daily.before(entry, stock, entries)
            if isinstance(daily, semi_daily_limits.SemiDailyLimits):
                daily.record_later_task_closure(entry, entries)
        if periods:
            fabric_periods.assign(periods, entry, stock, entries)
        observed = observer.before(entry, stock, entries) if observer else None
        apply_entry(stock, entries, entry, warehouse, sources)
        if warehouse == 'fabric' and entry['kind'] == 'SUB_ORDER' and entry['data'].get('fee_version') and fees is None:
            from app.services.fabric_processing_cost import ProcessingCosts
            fees = ProcessingCosts()
        if fees is not None:
            fees.post(entry, stock, entries, observer)
        if observer:
            observer.after(entry, stock, entries, observed)
        if daily and before:
            daily.after(entry['business_date'], before, stock, entries)
    if isinstance(entries,SemiProjectionEntries):
        entries.replaying=False
    if warehouse == 'fabric':
        from app.services.fabric_receipt_metadata import project_movements
        project_movements(stock, entries)
        if fees is not None:
            fees.finish(stock, entries, observer)
        fabric_rolls.verify_whole_labels(stock, entries)
    return stock, entries


def projection(db, warehouse, daily=None, *, through=None, periods=None):
    if warehouse == 'fabric':
        periods = periods or fabric_periods.load(db)
    return replay(db, warehouse, initial_stock(db, warehouse, through=through, periods=periods), daily,
                  through=through, periods=periods)


@contextmanager
def read_snapshot(db):
    """HTTP read boundary after authentication. No business writes precede this call."""
    from sqlalchemy.orm import Session
    # Authentication has already queried this request session. Release its transaction
    # before setting isolation, without holding a second pool slot while waiting.
    db.rollback()
    try:
        connection = db.connection()
        if connection.dialect.name == 'postgresql':
            connection.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        elif connection.dialect.name == 'sqlite':
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql('BEGIN')
        else:
            raise HTTPException(503, '仓库一致性查询仅支持 SQLite / PostgreSQL')
        # Bind even the schema inspectors to this connection and its snapshot.
        with Session(bind=connection, autoflush=False) as reader:
            yield reader
    finally:
        db.rollback()


def warehouse_return_limits(db, entries, day, issue_id=None):
    """Project how much a new warehouse return can deduct without changing count evidence."""
    issues = {}
    for row in ([entries.get(issue_id)] if issue_id else entries.values()):
        if not row or row['kind'] != 'ISSUE' or row.get('reversed'):
            continue
        request = entries.get(row['data'].get('original_id'))
        if request and request['kind'] == 'REQUEST' and request['data'].get('cutting_request'):
            issues[row['id']] = row
    if not issues:
        return {}
    if day > business_now().date():
        raise HTTPException(422, '实际业务日期不能晚于今天')
    from app.services import cutting_usage
    history = []
    if inspect(db.connection()).has_table(cutting_usage.TABLE.name):
        cutting_usage.ensure_schema(db)
        history = cutting_usage.events(db)
    positions = cutting_return_positions(issues, entries, cutting_usage.documents(history), history, day.isoformat())
    return {key: {'day': day.isoformat(), 'quantity': text(row['returnable']), 'reason': row['reason']}
            for key, row in positions.items()}


def cutting_return_positions(issues, entries, docs, history, day):
    """Use the same effective facts and future dependencies for both read views."""
    with localcontext() as precision:
        precision.prec = 60
        return _cutting_return_positions(issues, entries, docs, history, day)


def _cutting_return_positions(issues, entries, docs, history, day):
    ledger = {key: [] for key in issues}
    for row in entries.values():
        key = row['data'].get('original_id')
        if key in ledger and row['kind'] in {'CUTTING_RECEIPT', 'RETURN'} and not row.get('reversed'):
            ledger[key].append(row)
    usage = {key: [Decimal(0), Decimal(0)] for key in issues}
    later_usage = {event['data']['context']['issue_id'] for event in history
                   if event['action'] == 'void' and event['data']['entry']['day'] > day}
    for document in docs.values():
        if event := document['posted']:
            entry = event['data']['entry']
            key = entry['issue_id']
            if key in issues:
                if entry['day'] > day:
                    later_usage.add(key)
                else:
                    usage[key][0] += decimal(entry['consumed_quantity'])
                    usage[key][1] += decimal(entry['loss_quantity'])
    result = {}
    for key, issue in issues.items():
        consumed, loss = usage[key]
        received = returned = Decimal(0)
        future = []
        receipts = []
        for row in sorted(ledger[key], key=lambda item: (item['business_date'], item['sequence'])):
            quantity = decimal(row['data']['quantity'])
            incoming = row['kind'] == 'CUTTING_RECEIPT'
            if row['business_date'] > day:
                future.append(quantity if incoming else -quantity)
            elif incoming:
                received += quantity
                receipts.append(row)
            else:
                returned += quantity
        remaining = balance = received - returned - consumed - loss
        limit = remaining
        for quantity in future:
            balance += quantity
            limit = min(limit, balance)
        reason = ''
        if day < issue['business_date']:
            reason = '退料日期不能早于原发料日期。'
        elif key in later_usage:
            reason = '该日期之后有耗用或撤销记录，请核对退料日期及后续盘余依据。'
        elif limit <= 0:
            reason = '截至所选业务日期，扣除退仓、正常耗用和损耗后，没有可退的已签收余料。'
        result[key] = dict(received=received, returned=returned, consumed=consumed, loss=loss, remaining=remaining,
                           returnable=Decimal(0) if reason else limit, reason=reason, receipts=receipts)
    return result


def workspace(db, warehouse, *, include_cutting_returns=False, include_order_progress=False, correction_id=None,
              semi_permissions=None):
    ensure_schema(db, warehouse)
    receipt_packages = {}
    stock = initial_stock(db, warehouse, receipt_packages=receipt_packages)
    original_receipts = []
    if warehouse == 'fabric':
        from app.schemas.warehouse_operations import WarehouseDocumentRequest
        # Replay mutates batch quantities. Capture the original receipt lines first.
        for batch in stock.values():
            body = WarehouseDocumentRequest(factory_id=FACTORY, request_id='00000000-0000-0000-0000-000000000000', expected_revision=0,
                kind='RECEIPT', business_date=batch['received_on'], source_no=batch['source_no'], source_line=batch['id'],
                item_code=batch['item_code'], item_name=batch['item_name'], unit=batch['unit'], material_category=batch['material_category'],
                location=batch['location'], lot=batch['lot'], roll_no=batch['roll_no'], quantity=batch['quantity'], counterparty=batch['counterparty']).model_dump(mode='json')
            # A read projection must not manufacture new request identities.
            body['request_id'] = ''
            original_receipts.append({'id': batch['id'], 'kind': 'RECEIPT', 'sequence': 0, 'business_date': batch['received_on'],
                'data': body, 'actor_name': batch['actor_name'], 'occurred_at': batch['occurred_at'], 'read_only': True,
                'receipt_record_id': batch['receipt_origin']['id'], 'accounting_month': batch['accounting_month']})
    stock, entries = replay(db, warehouse, stock, omit_release_import_meta=warehouse=='semi')
    rows = list(entries.values())
    issue_count = None
    if warehouse == 'semi':
        if include_order_progress and semi_permissions and semi_permissions.get('operate'):
            from app.services.semi_flow_reviews import ready_to_issue, borrow_windows
            issue_count = ready_to_issue(stock,entries)
            borrow_view = borrow_windows(stock,entries)
        input_followups = semi_handoffs.processing_input_followups(entries)
        supplements = {}
        for row in rows:
            if row['kind']=='RECEIPT' and not row.get('reversed') and row['data'].get('supplement_of'):
                root=row['data']['supplement_of']
                supplements[root]=supplements.get(root,Decimal('0'))+decimal(row['data']['quantity'])
        for row in rows:
            semi_handoffs.annotate_processing(row, entries, input_followups)
            if row['kind']=='RECEIPT' and row['data'].get('delivery_difference') not in (None,'') and decimal(row['data']['delivery_difference'])<0:
                row['supplement_pending']=text(max(Decimal('0'),-decimal(row['data']['delivery_difference'])-supplements.get(row['id'],Decimal('0'))))
    if warehouse == 'fabric':
        for row in rows:
            if row['kind'] == MANUAL_RECEIPT_KIND and row['data'].get('packaging'):
                receipt_packages[row['id']] = row['data']['packaging']
            if row['kind'] == 'RECEIPT':
                row['receipt_record_id'] = row['data'].get('manual_receipt_id') or row['id']
        if include_cutting_returns:
            limits = warehouse_return_limits(db, entries, business_now().date())
            for key, limit in limits.items():
                entries[key]['cutting_return_limit'] = limit
        if original_receipts:
            from app.services.fabric_receipt_corrections import reversal_rows
            reversed_originals = reversal_rows(db)
            for receipt in original_receipts:
                receipt['reversed'] = receipt['receipt_record_id'] in reversed_originals
                batch = stock[receipt['id']]
                if batch.get('metadata_history'):
                    receipt['data'].update(source_no=batch['source_no'], lot=batch['lot'],
                                           roll_no=batch['roll_no'], reason=batch.get('receipt_note', ''))
    catalog = locations.catalog(db, warehouse)
    by_id = {r['id']: r for r in catalog}
    receipt_rows = {r['id']: r for r in [*rows, *original_receipts] if r['kind'] in {'RECEIPT', 'SUPPLIER_REPLACEMENT'}
                    or (r['kind'] == 'RETURN' and r['data'].get('cutting_return_id'))
                    or (r['kind'] == 'OPENING' and r['data'].get('receipt_supplier_id'))}
    for returned in rows:
        if returned['kind'] == 'SUPPLIER_RETURN' and not returned.get('reversed') and not returned['data'].get('cutover_carry'):
            receipt = receipt_rows[returned['data']['original_id']]
            if returned['data'].get('supplier_return_policy') == 'NO_REPLACEMENT':
                receipt['no_replacement_quantity'] = text(decimal(receipt.get('no_replacement_quantity', '0'))
                                                            + decimal(returned['data']['quantity']))
            for field, amount in [('supplier_returned_quantity', returned['data']['quantity']),
                                  ('replaced_quantity', returned.get('replaced_quantity', '0'))]:
                receipt[field] = text(decimal(receipt.get(field, '0')) + decimal(amount))
    # Join only after replay. The reference belongs to one receipt group, never to a delivery number.
    document_parts = {}
    semi_references = semi_handoffs.batch_references(stock, entries, document_parts=document_parts) if warehouse == 'semi' else {}
    standards = {(receipt_id, group['id'], pack['unit']): pack['standard_quantity']
                 for receipt_id, pack in receipt_packages.items() for group in pack['groups']}
    for batch in stock.values():
        place = by_id.get(batch.get('location_id'))
        root_id = batch.get('original_batch_id')
        if warehouse == 'fabric' and place and root_id in receipt_rows and not receipt_rows[root_id].get('reversed'):
            limit = supplier_return_limit(batch, stock[root_id], entries)
            if limit > 0:
                receipt_rows[root_id].setdefault('supplier_return_batches', []).append({
                    'id': batch['id'], 'location': place['label'], 'quantity': text(limit)})
        batch['location_verified'] = place is not None
        batch['location_status'] = place['status'] if place else 'UNVERIFIED'
        batch['warehouse_name'] = place['warehouse'] if place else ''
        batch['location_label'] = place['label'] if place else batch['location']
        batch['available_quantity'] = '0' if not place or batch['quality_status'] in {'REJECTED', 'HOLD'} else batch['quantity']
        if warehouse == 'fabric':
            from app.services.fabric_stock_policy import inventory_status
            batch['inventory_status'] = inventory_status(batch)
            root = receipt_rows.get(root_id) or entries.get(root_id, {})
            if batch.get('packaging_group_id') and root.get('reversed'):
                batch['packaging_reversed'] = True
            elif batch.get('packaging_group_id') and batch['material_category'] == 'FABRIC':
                standard = standards.get((batch.get('receipt_record_id'), batch['packaging_group_id'], batch['unit']))
                origin = root.get('data', {})
                if (origin.get('handover_document_id') and origin.get('unit') == batch['unit']
                        and origin.get('packaging_group_id') == batch['packaging_group_id']
                        and root['id'] == batch.get('receipt_record_id')):
                    standard = origin.get('handover_bundle_standard')
                if standard:
                    batch['bundle_standard'] = standard
            if (root.get('kind') in {'RECEIPT', 'OPENING', 'SUPPLIER_REPLACEMENT'} and not root.get('reversed')
                    and not entries.get(batch['id'], {}).get('reversed')):
                batch['metadata_editable'] = True
                batch['metadata_customer_only'] = (batch['material_category'] != 'FABRIC'
                    or root['kind'] != 'RECEIPT' or bool(root['data'].get('subcontract_order_id')))
        if warehouse == 'semi':
            if origin := semi_references.get(batch.get('source_document')):
                batch['semi_origin'] = origin
            batch['batch_bucket'] = semi_handoffs.bucket(batch)
            if batch['batch_bucket'] == semi_handoffs.DEFECT:
                batch['available_quantity'] = '0'
            batch['rework_available_quantity'] = text(semi_handoffs.rework_available(batch, entries)) if place else '0'
    from app.services.fabric_issue_groups import groups
    public_documents = [row for row in rows if row['kind'] not in INTERNAL_RECORDS | {'OPENING_IMPORT'}
                        and not row['kind'].startswith('STOCKTAKE_')
                        and (warehouse != 'semi' or row['kind'] not in semi_inventory_ledger.META)]
    if warehouse == 'fabric':
        public_documents.extend(subcontract_loss_documents(entries))
        public_documents.sort(key=lambda row: row['sequence'])
    result = {'revision': business_revision(warehouse, rows), 'stock': list(stock.values()),
            'issue_groups': groups(entries) if warehouse == 'fabric' else [],
            'locations': catalog, 'documents': public_documents[::-1], 'original_receipts': original_receipts}
    if warehouse == 'semi':
        from app.services.semi_period_policy import posting_window
        if document_parts:
            result['documents'] = [
                dict(row, semi_part=document_parts[row['id']]) if row['id'] in document_parts else row
                for row in result['documents']
            ]
        result['posting_window'] = posting_window(entries)
        result['source_conflicts'] = getattr(entries, 'source_conflicts', [])
        result['pending_request_closures'] = {
            row['data']['original_id']: row['id'] for row in rows
            if row['kind'] == 'F3_REVIEW_REQUEST' and row['data'].get('status') == 'PENDING'
            and row['data'].get('review_kind') == 'REQUEST_CLOSE'
        }
    if warehouse == 'semi' and include_order_progress:
        from app.services.semi_order_progress import order_progress
        result['order_progress'] = order_progress(stock, entries, document_parts=document_parts)
        if semi_permissions and semi_permissions.get('read'):
            from app.services.semi_dashboard import warehouse_summary
            result['semi_summary'] = warehouse_summary(stock, entries, semi_permissions)
            if issue_count is not None:
                result['semi_summary']['ready_to_issue'] = issue_count
                result['semi_borrow_windows'] = borrow_view
    if warehouse == 'fabric':
        from app.services.fabric_roll_issues import approval_index, issues_review
        if correction_id:
            from app.services.fabric_movement_corrections import preview
            target = entries.get(correction_id)
            dependencies = correction_dependencies(target, entries, warehouse) if target else ()
            result['correction_check'] = preview(correction_id, target, public_documents, dependencies)
        result['issue_approvals'] = list(approval_index(entries).values())[::-1]
        result['over_issue_review'] = issues_review(entries)
    return result


def subcontract_loss_documents(entries):
    """Classify approved write-offs from the original already-debited external stock."""
    actions = [row for row in entries.values() if row['kind'] == 'SUB_ACTION']
    reversed_ids = {row['data']['target_id'] for row in actions if row['data']['kind'] == 'VOID'}
    processors = {row['data']['id']: row['data']['processor']['name'] for row in entries.values() if row['kind'] == 'SUB_ORDER'}
    for row in actions:
        body = row['data']
        if body['kind'] != 'CLOSE' or not body.get('approved_by'):
            continue
        yield {**row, 'kind': 'SUB_LOSS', 'read_only': True, 'reversed': row['id'] in reversed_ids,
               'data': {'kind': 'SUB_LOSS', 'item_name': '委外损耗出库', 'source_no': body['order_id'],
                        'subcontract_order_id': body['order_id'], 'counterparty': processors[body['order_id']],
                        'reason': body['reason'], 'responsible_person': body['approved_by'],
                        'quantity': '', 'unit': '', 'allocations': [], 'subcontract_loss': {field: body.get(field, []) for field in
                                                                        ('shortfalls', 'raw_loss', 'rework_loss')}}}


def request_body(payload):
    body = payload.model_dump(mode='json')
    if body.get('supplier_return_policy') is not None:
        if payload.kind != 'SUPPLIER_RETURN':
            raise HTTPException(422, '退货处理方式仅适用于退给供应商')
        if body['supplier_return_policy'] == 'SUPPLIER_FREE':
            body.pop('supplier_return_policy')  # Same command identity as legacy free-replacement requests.
    # Omit additive default fields to preserve the identity of older requests.
    for key in ('location_id', 'confirmed', 'release_id', 'part', 'label_code', *RELEASE_METADATA):
        if not body.get(key):
            body.pop(key, None)
    return body


def validate_semi_links(stock, entries, entry, trusted_packaging=False):
    """Use the same dependency checks in the preview and the actual posting."""
    from app.services import semi_packaging_boundary as packaging
    body = entry['data']
    kind = entry['kind']
    ref_ids={body.get('batch_id'),body.get('original_id'),body.get('task_id')}
    ref_ids.update(line.get('send_id') for line in body.get('processing_allocations',[]))
    conflicts=[]
    for ref in ref_ids:
        item=stock.get(ref) or (entries.get(ref) or {}).get('data',{})
        if item.get('release_link_date','')>entry['business_date']:
            linked=entries.get(item.get('release_link_id'))
            if linked:
                conflicts.append(linked)
    if conflicts:
        semi_handoffs.dependency_conflict('业务日期早于原批补挂放产日期，不能提前使用新归属',conflicts,entries)
    from app.services.semi_paper import distinct_receipt_parties
    if kind == 'ISSUE' and body.get('original_id'):
        request = original_for(entries, body['original_id'], {'REQUEST'})
        if not same_semi_spec(batch_for(stock, body['batch_id']), request['data']):
            raise HTTPException(422, '批次产品、名称规格、部位、单位或加工状态与原申请不符，请核对后选批')
    if kind in SemiProjectionEntries.INDEX_KINDS:
        for source in entries.source_rows(kind,body):
            if kind == 'RECEIPT' and distinct_receipt_parties(source['data'], body):
                continue
            if source.get('reversed'):
                future=[row for row in entries.values() if row['kind']=='CORRECTION'
                        and row['data'].get('original_id')==source['id'] and row['business_date']>entry['business_date']]
                if future:
                    semi_handoffs.dependency_conflict('同来源重办日期早于原单冲销日期，请改用真实日期',[source,*future],entries)
    packaging.check_entry(entries,entry,trusted_packaging)
    semi_inventory_ledger.cutoff_guard(entry, stock, entries)
    if kind == 'CORRECTION':
        original=entries.get(body.get('original_id'),{})
        if original.get('attribution_split') or original.get('data',{}).get('rework_link_id') or original.get('data',{}).get('release_link_id') and str(original.get('data',{}).get('release_link_id')) in entries and entries[str(original['data']['release_link_id'])]['kind']=='F2_ATTRIBUTION':
            raise HTTPException(409,'原单已有归属或返修补关联，请先核对原关联记录，不能直接冲销实物')
        semi_handoffs.validate_new_processing_correction(entries, entry)
        from app.services import semi_fees
        semi_fees.guard_quantity_correction(entries, entry)
    semi_handoffs.validate_new_handoff_post(entries, entry)


def validate_correction_date(body, entries):
    # New writes only: older accepted backdated corrections must remain replayable.
    if body['kind'] != 'CORRECTION':
        return
    dependencies = {e['id'] for e in entries.values() if e['kind'] in {'CUTTING_RECEIPT', 'RETURN', 'SUPPLIER_REPLACEMENT'}
        and e.get('reversed') and e['data'].get('original_id') == body['original_id']}
    if any(e['kind'] in {'CUTTING_RECEIPT_VOID', 'CORRECTION'} and e['data'].get('original_id') in dependencies
           and e['business_date'] > body['business_date'] for e in entries.values()):
        raise HTTPException(409, '更正日期不能早于相关撤签或退料冲销日期')


def validate_subcontract_stock(body, metadata, stock, entries):
    """Apply order ownership checks on new writes only, after the idempotency lookup."""
    kind = body['kind']
    if kind == 'SUB_REWORK':
        required(body, 'reason')
        batch = batch_for(stock, body['batch_id'])
        receipt_id = metadata['subcontract_receipt_id']
        receipt = original_for(entries, receipt_id, {'RECEIPT'})['data']
        if (subcontract_receipt_root(batch, entries) != receipt_id or receipt.get('subcontract_stage') != 'RECEIVE'
                or any(receipt.get(key) != metadata[key] for key in ('subcontract_order_id', 'processor_id'))):
            raise HTTPException(409, '返工批次须来自本委外单原加工厂的回仓凭证')
        if not any(e['kind'] == 'SUB_ACTION' and e['data'].get('kind') == 'RECEIVE'
                   and e['data'].get('stock_id') == receipt_id
                   and e['data'].get('order_id') == metadata['subcontract_order_id']
                   and e['data'].get('output_id') == metadata['subcontract_output_id'] for e in entries.values()):
            raise HTTPException(409, '返工产物与本委外单的原回仓明细不符')
        # Enforce the cap for new postings only. Older vouchers remain replayable.
        if quantity(body['quantity'], '本次数量') > subcontract_rework_limit(batch, entries):
            raise HTTPException(409, REWORK_LIMIT_ERROR)
        return
    if kind not in {'RETURN', 'CORRECTION'}:
        return
    source = entries.get(body['original_id'], {})
    if kind == 'CORRECTION':
        if source.get('kind') != 'RETURN':
            return
        source = entries.get(source['data']['original_id'], {})
    source_data = source.get('data', {})
    raw_send = source.get('kind') == 'ISSUE' and source_data.get('subcontract_stage') == 'SEND'
    if not raw_send and metadata.get('subcontract_stage') != 'RAW_RETURN':
        return
    stage = 'VOID' if kind == 'CORRECTION' else 'RAW_RETURN'
    if (not raw_send or body['source_system'] != 'FABRIC_SUBCONTRACT' or metadata.get('subcontract_stage') != stage
            or not source_data.get('subcontract_order_id') or not source_data.get('processor_id')
            or any(source_data[key] != metadata.get(key) for key in ('subcontract_order_id', 'processor_id'))):
        raise HTTPException(422, '请从原布料仓委外单办理原料退回或更正')


def post(db, actor, warehouse, payload, *, _state=None, _commit=True, _metadata=None, _rollback=True, _packaging_gate=None):
    ensure_schema(db, warehouse)
    semi_handoffs.validate_payload(warehouse, payload)
    from app.services import semi_packaging_boundary as packaging
    trusted_packaging = warehouse=='semi' and _packaging_gate is packaging._GATE
    if warehouse=='semi' and ((payload.kind in {'PACK_RECEIVE','PACK_CLOSE','PACK_RETURN_NOTICE'} or payload.source_system==packaging.SOURCE) and not trusted_packaging):
        raise HTTPException(403,'仓库不得代包装签收、撤签或结差；仅可跟进原纸单及实际退料')
    if warehouse!='semi' and payload.kind in {'PROCESS_LATE_RETURN','PROCESS_REALLOCATE'}:
        raise HTTPException(422,'仅适用于半成品仓')
    if payload.requesting_department and (warehouse!='semi' or payload.kind!='REQUEST'):
        raise HTTPException(422,'来单部门仅在半成品原领料申请记录')
    if warehouse!='semi' and (payload.pack_sign_id or payload.pack_return_notice_id or payload.pack_return_class or payload.kind=='PACK_RETURN_NOTICE'):
        raise HTTPException(422,'包装签次仅用于半成品仓')
    if payload.issue_destination and (warehouse != 'fabric' or payload.kind != 'ISSUE'):
        raise HTTPException(422, '发印尼去向仅适用于布料仓出库')
    if warehouse != 'fabric' and (payload.kind in {'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT', 'SUB_REWORK'}
                                  or payload.supplier_return_policy is not None):
        raise HTTPException(422, '供应商退补与委外返工仅适用于布料仓')
    if (warehouse != 'fabric' and 'customer_name' in payload.model_fields_set) or (payload.customer_name and payload.kind != 'RECEIPT'):
        raise HTTPException(422, '客户名称只在布料仓收料时登记')
    if warehouse!='semi' and 'semi_source_table_month' in payload.model_fields_set:
        raise HTTPException(422,'原表月份字段仅适用于半成品账')
    if warehouse != 'semi' and (payload.kind == 'SEMI_RELEASE' or payload.release_id or payload.part or payload.label_code):
        raise HTTPException(422, '放产明细登记和关联仅适用于半成品仓')
    if payload.release_id and payload.kind not in {'RECEIPT', 'TASK', 'DEFECT_RETURN', 'RELEASE_LINK'}:
        raise HTTPException(422, '请从已关联的批次或原单办理加工和包装交接')
    if payload.kind == 'DEFECT_RETURN' and payload.original_id and payload.release_id:
        raise HTTPException(422, '关联包装的退回沿用原单放产明细')
    if (payload.part or payload.label_code) and payload.kind != 'SEMI_RELEASE':
        raise HTTPException(422, '部位和布标在放产明细登记')
    if (warehouse != 'semi' or payload.kind != 'SEMI_RELEASE') and any(getattr(payload, key) for key in RELEASE_METADATA):
        raise HTTPException(422, '来单部门、合同号、款号和加工厂仅可在半成品放产明细登记')
    if payload.source_system == 'FABRIC_SUBCONTRACT' and not (_metadata or {}).get('subcontract_order_id'):
        raise HTTPException(422, '请从原布料仓委外单办理')
    if payload.kind == 'SUB_REWORK' and (
        warehouse != 'fabric' or payload.source_system != 'FABRIC_SUBCONTRACT'
        or (_metadata or {}).get('subcontract_stage') != 'REWORK'
        or not all((_metadata or {}).get(k) for k in ('subcontract_order_id', 'processor_id', 'subcontract_receipt_id', 'subcontract_output_id'))
    ):
        raise HTTPException(422, '请从原布料仓委外单办理产物返工')
    if warehouse == 'fabric' and payload.kind == 'CORRECTION' and payload.original_id.startswith('FR-'):
        from app.services.auth import can
        if not can(actor, 'fabric_warehouse:read', FACTORY, 'pmc-warehouse'):
            raise HTTPException(403, '冲销原采购实收需要采购来源查询权限')
    body = request_body(payload)
    signature = digest([warehouse, actor.id, body])
    direct = _state is None and warehouse == 'fabric' and payload.kind == 'ISSUE' and not payload.original_id
    if payload.issue_review and not direct:
        raise HTTPException(422, '关联选择仅用于布料仓直接出库')
    if direct:
        from app.services import fabric_issue_matching
    try:
        if direct and payload.issue_review:
            state = fabric_issue_matching.lock(db, payload.issue_review)
        elif _state is None:
            from app.services.cutting_materials import before_warehouse_lock
            before_warehouse_lock(db, warehouse, payload)
            state = lock_warehouse(db, warehouse)
        else:
            state = _state
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            if old.request_hash != signature:
                raise HTTPException(409, '请求编号已用于其他内容或操作者，请核对原单')
            if old.kind == 'COMMAND_ABANDONED':
                raise HTTPException(409, '原操作已停止，不能再次执行；请核对后使用新请求')
            old_metadata = json.loads(old.payload_json)
            if old_metadata.get('subcontract_order_id') or (_metadata or {}).get('subcontract_order_id'):
                if any(old_metadata.get(k) != (_metadata or {}).get(k) for k in
                       ('subcontract_order_id', 'subcontract_stage', 'processor_id', 'subcontract_receipt_id', 'subcontract_output_id')):
                    raise HTTPException(409, '该请求的委外单、加工厂或关联凭证已变化，请核对原单')
            scoped_receipt_keys = ('handover_document_id', 'manual_receipt_id', 'manual_receipt_reversal_id')
            reviewed = direct and payload.issue_review and old_metadata.get('issue_match_origin') == 'HANDOVER'
            if not reviewed and any(old_metadata.get(k) or (_metadata or {}).get(k) for k in scoped_receipt_keys):
                if not _metadata or any(old_metadata.get(k) != _metadata.get(k) for k in scoped_receipt_keys) \
                        or any(old_metadata.get(k) != v for k, v in _metadata.items()):
                    raise HTTPException(409, '该请求属于其他入库办理入口，请从原单核对结果')
            if warehouse=='semi' and old_metadata.get('receipt_group_id') and not (_metadata or {}).get('receipt_group_id'):
                raise HTTPException(409,'同趟原收货请沿原请求核对，不得从旧入口重办')
            if warehouse=='semi' and old_metadata.get('processing_group_id') and (not _metadata or _metadata.get('processing_group_id')!=old_metadata.get('processing_group_id')):
                raise HTTPException(409,'原凭证属于同趟加工点收，请沿组请求核对')
            if _metadata is None and json.loads(old.payload_json).get('bulk_request_id'):
                raise HTTPException(409, '该请求属于批量出库，请使用原批量请求核对')
            result = entry_data(old)
            if _commit:
                db.rollback()
            return result
        if payload.kind == 'QUALITY':
            raise HTTPException(409, '质检由 QC 模块负责，仓库不再登记质检结论')
        if warehouse == 'fabric' and payload.kind == 'RECEIPT' and payload.customer_name and _metadata is None:
            raise HTTPException(422, '客户名称由来源单据带出；入库后请使用标识更正')
        daily = DailyLimits(body['business_date'], business_now().date().isoformat()) if warehouse == 'fabric' and payload.kind in POSTINGS else None
        if warehouse == 'semi' and payload.kind in semi_daily_limits.POSTINGS:
            daily = semi_daily_limits.SemiDailyLimits(body['business_date'])
        stock, entries = projection(db, warehouse, daily)
        if body.get('receipt_packs') or body.get('confirmed_pack_difference'):
            if warehouse!='semi' or payload.kind not in {'RECEIPT','PROCESS_RETURN','PROCESS_LATE_RETURN','REWORK_RETURN','RETURN','DEFECT_RETURN'}:
                raise HTTPException(422,'仅半成品实际收货可登记箱袋明细')
            from app.services.semi_receipt_packs import normalize
            packs,difference=normalize(body.get('receipt_packs',[]),body['quantity'],body.get('confirmed_pack_difference',False))
            body.pop('receipt_packs',None)
            body.pop('confirmed_pack_difference',None)
            if packs:
                body.update(receipt_packs=packs,pack_difference_confirmed=difference)
        if warehouse=='semi' and payload.kind=='CORRECTION' and entries.get(body.get('original_id'),{}).get('data',{}).get('opening_carry'):
            raise HTTPException(409,'截止承接原凭证不可直接冲销历史；请按后续实际业务办理')
        if warehouse=='semi' and body.get('source_no') and body.get('source_line') and payload.kind!='CORRECTION':
            from app.services.semi_opening_carry import source_key
            if any(e['data'].get('opening_carry') and e['data'].get('source_no') and e['data'].get('source_line') and source_key(e['data'])==source_key(body) for e in entries.values()):
                raise HTTPException(409,'该来源已作为截止原单承接，不得重放历史凭证')
        revision = business_revision(warehouse, entries.values())
        if payload.expected_revision != revision:
            raise HTTPException(409, '收发记录已变化，请刷新并重新核对后保存')
        if payload.business_date > business_now().date():
            raise HTTPException(422, '实际业务日期不能晚于今天')
        if warehouse == 'fabric':
            validate_subcontract_stock(body, _metadata or {}, stock, entries)
        if warehouse == 'fabric' and payload.kind == 'CORRECTION':
            original = entries.get(payload.original_id, {}).get('data', {})
            if original.get('subcontract_order_id') and original['subcontract_order_id'] != (_metadata or {}).get('subcontract_order_id'):
                raise HTTPException(422, '请从原布料仓委外单更正关联流水')
            if original.get('manual_receipt_id') and original['manual_receipt_id'] != (_metadata or {}).get('manual_receipt_reversal_id'):
                raise HTTPException(422, '同次登记的分仓入库须到入库记录一起冲销')
        identifier = ('FB-' if warehouse == 'fabric' else 'SF-') + uuid4().hex[:20]
        now = business_now().isoformat()
        sequence = (ledger_sequence(db, warehouse) if warehouse == 'semi' else revision) + 1
        entry = {'id': identifier, 'kind': payload.kind, 'sequence': sequence, 'business_date': body['business_date'],
                 'data': body, 'actor_name': actor.display_name, 'occurred_at': now}
        plan = fabric_issue_matching.prepare(db, actor, payload, stock, entries) if direct else None
        if plan:
            body.pop('issue_review', None)  # The original request hash already covers the choice.
            body.update(plan.metadata.get(0, {}))
        if _metadata:
            body.update(_metadata)
        if warehouse == 'fabric' and payload.kind == 'ISSUE' and body['original_id']:
            from app.services.fabric_roll_issues import pending_for
            pending_for(entries, body['original_id'], body.get('issue_approval_id', ''))
        if warehouse == 'fabric' and payload.kind == 'RECEIPT':
            if fabric_rolls.is_roll(body):
                body['physical_roll'] = True
            valuation = fabric_rolls.frozen_segments(body['quantity'], (body.get('procurement_receipt') or {}).get('order_basis'))
            if valuation:
                body['valuation_segments'] = valuation
        if payload.kind == 'SUPPLIER_RETURN':
            body.setdefault('supplier_return_policy', 'SUPPLIER_FREE')
        from app.services.cutting_materials import guard_post, SOURCE
        paper_reference = body['source_no']
        if warehouse == 'semi' and body['kind'] == 'REQUEST_CLOSE':
            if body['source_system'] != 'MANUAL':
                raise HTTPException(422, '请从本仓原申请关闭未发余量')
        else:
            guard_post(db, warehouse, body, _metadata, stock, entries)
        if body.get('issue_destination') == 'INDONESIA':
            if body.get('source_system') == SOURCE:
                raise HTTPException(422, '裁床申请沿原领用方出库，发印尼请从库存办理')
            body['purpose'] = '发印尼'
        if warehouse == 'fabric' and payload.kind == 'ISSUE' and body['source_system'] == SOURCE and paper_reference:
            body['source_no'] = paper_reference
        validate_correction_date(body, entries)
        if warehouse=='semi' and payload.kind=='PROCESS_REALLOCATE':
            from app.services import semi_allocation_review
            if body.get('review_kind')!='REALLOCATE' or not body.get('review_request_id'):
                raise HTTPException(403,'原投入重分摊须经独立主管审批')
            body.update(semi_allocation_review.prepare(stock,entries,entry))
        from app.services import semi_outside
        semi_outside.validate_new(db, warehouse, entries, stock, entry)
        if warehouse == 'semi':
            validate_semi_links(stock, entries, entry, trusted_packaging)
        if warehouse == 'fabric' and payload.kind == 'RECEIPT' and not (body.get('handover_document_id') or body.get('subcontract_order_id')):
            from app.services.material_handover_procurement import guard_manual_delivery
            guard_manual_delivery(db, body['source_no'], body['item_code'], body['unit'], body['counterparty'],
                operation=body, entries=entries)
        validate_current_master(db, warehouse, body, stock, entries)
        if warehouse == 'fabric':
            periods = fabric_periods.load(db)
            original_months = ()
            if payload.kind == 'CORRECTION' and body.get('original_id', '').startswith('FR-'):
                original = db.get(FabricReceipt, body['original_id'][3:])
                if original and original.factory_id == FACTORY:
                    original_months = (periods.date_month(original.receipt_date, 'RECEIPT'),)
            body['accounting_month'] = fabric_periods.assign(periods, entry, stock, entries, writing=True,
                                                             original_months=original_months)
        if isinstance(daily, semi_daily_limits.SemiDailyLimits):
            daily.validate_outbound(entry, stock)
            daily.validate_task_on_day(entry, entries)
        apply_entry(stock, entries, entry, warehouse)
        if daily:
            daily.validate(entry, stock, entries)
        if warehouse == 'fabric' and payload.kind == 'CORRECTION':
            from app.services.material_handover_procurement import advance_corrected_source
            advance_corrected_source(db, body, entries)
        if warehouse == 'fabric':
            from app.services.cutting_usage import guard_warehouse_change
            guard_warehouse_change(db, entries, entry)
            from app.services import fabric_spool_flow
            fabric_spool_flow.warehouse(db, actor, entry, entries)
        # A linked handover keeps its frozen purchase receipt evidence on this same
        # stock operation; ordinary manual entries never invent purchase progress.
        row = WarehouseOperation(id=identifier, factory_id=FACTORY, warehouse=warehouse, sequence=sequence,
            request_id=str(payload.request_id), request_hash=signature, kind=payload.kind, business_date=body['business_date'],
            payload_json=dump(body), actor_id=actor.id, actor_name=actor.display_name, occurred_at=now)
        db.add(row)
        if warehouse == 'fabric' and body.get('reason') and not body.get('subcontract_order_id'):
            from app.services.fabric_reasons import record_operation
            record_operation(db, actor, entry, entries)
        if state is not None:
            state.revision += 1
        db.flush()
        if plan:
            plan.finish(db, actor, payload, [entry_data(row)])
        if warehouse == 'semi' and payload.kind == 'TASK' and body.get('task_origin') == 'EXTERNAL':
            from app.services import semi_fees
            semi_fees.freeze_task(db, actor, entry)
        if _commit:
            db.commit()
        return entry_data(row)
    except Exception:
        if _rollback:
            db.rollback()
        raise


def recover(db, actor, warehouse, payload):
    """Serialize with posting; either return its receipt or permanently fence its ID."""
    ensure_schema(db, warehouse)
    body = request_body(payload)
    signature = digest([warehouse, actor.id, body])
    try:
        from app.services.cutting_materials import before_warehouse_lock, INTERNAL_KINDS, SOURCE
        if payload.source_system == 'FABRIC_SUBCONTRACT' or payload.kind == 'SUB_REWORK':
            raise HTTPException(422, '请从原布料仓委外单核对')
        if payload.kind in INTERNAL_KINDS or payload.source_system == SOURCE:
            raise HTTPException(422, '裁床专用操作请从裁床界面核对')
        before_warehouse_lock(db, warehouse, payload)
        state = lock_warehouse(db, warehouse)
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            if old.request_hash != signature or json.loads(old.payload_json).get('bulk_request_id'):
                raise HTTPException(409, '请求编号已用于其他内容或操作者，请核对原单')
            result = {'state': 'abandoned' if old.kind == 'COMMAND_ABANDONED' else 'committed'}
            db.rollback()
            return result
        if warehouse == 'fabric':
            from app.services.fabric_authorization import can_correct, can_operate
            permitted = can_correct(actor) if payload.kind in {'CORRECTION', 'LOCATION_BIND'} else can_operate(actor)
            if not permitted:
                raise HTTPException(403, '无布料仓停止未登记操作的权限')
        revision = ledger_sequence(db, warehouse)
        db.add(WarehouseOperation(id='WF-'+uuid4().hex[:20], factory_id=FACTORY, warehouse=warehouse,
            sequence=revision+1, request_id=str(payload.request_id), request_hash=signature,
            kind='COMMAND_ABANDONED', business_date=business_now().date().isoformat(), payload_json=dump(body),
            actor_id=actor.id, actor_name=actor.display_name, occurred_at=business_now().isoformat()))
        if state is not None:
            state.revision += 1
        db.commit()
        return {'state': 'abandoned'}
    except Exception:
        db.rollback()
        raise


def bulk_issue(db, actor, warehouse, payload):
    from app.schemas.warehouse_operations import WarehouseDocumentRequest
    if warehouse!='semi' and 'semi_source_table_month' in payload.model_fields_set:
        raise HTTPException(422,'原表月份字段仅适用于半成品账')
    ensure_schema(db, warehouse)
    try:
        from app.services import fabric_issue_matching
        if payload.issue_review and warehouse != 'fabric':
            raise HTTPException(422, '关联选择仅用于布料仓直接出库')
        state = fabric_issue_matching.lock(db, payload.issue_review) if warehouse == 'fabric' else lock_warehouse(db, warehouse)
        signature = digest(['bulk-issue', warehouse, actor.id, payload.model_dump(mode='json')])
        ids = [str(payload.request_id)] + [str(uuid5(payload.request_id, f'issue-{i}')) for i in range(1, len(payload.items))]
        existing = list(db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id.in_(ids))))
        if existing:
            if len(existing) != len(ids) or any(json.loads(r.payload_json).get('bulk_hash') != signature for r in existing):
                raise HTTPException(409, '请求编号已用于其他单据或内容，请核对原批量出库')
            result = [entry_data(r) for r in sorted(existing, key=lambda r: r.sequence)]
            db.rollback(); return {'documents': result}
        linked=any(item.original_id for item in payload.items)
        if linked:
            if warehouse!='semi' or not all(item.original_id for item in payload.items):
                raise HTTPException(422,'配套发料仅适用于半成品仓，每行须关联原申请')
            _,entries=projection(db,warehouse)
            requests=[original_for(entries,item.original_id,{'REQUEST'}) for item in payload.items]
            orders={r['data'].get('production_no') for r in requests}
            if len(orders)!=1 or not next(iter(orders)):
                raise HTTPException(422,'请选择同一有生产单号的领料申请，跨单配套待确认')
            if len({(i.original_id,i.batch_id) for i in payload.items})!=len(payload.items):
                raise HTTPException(422,'同申请同批次重复，请合并数量')
            for item,request in zip(payload.items,requests):
                if (item.counterparty or payload.counterparty)!=request['data']['counterparty']:
                    raise HTTPException(422,'配套实发领用方须沿原申请')
        elif len({item.batch_id for item in payload.items}) != len(payload.items):
            raise HTTPException(422, '同一批次不能重复勾选，请合并数量')
        plan = fabric_issue_matching.IssuePlan()
        if warehouse == 'fabric':
            stock, entries = projection(db, warehouse)
            if payload.expected_revision != max((entry['sequence'] for entry in entries.values()), default=0):
                raise HTTPException(409, '收发记录已变化，请刷新并重新核对后保存')
            plan = fabric_issue_matching.prepare(db, actor, payload, stock, entries)
        result = []
        revision = payload.expected_revision
        for index, item in enumerate(payload.items):
            request = WarehouseDocumentRequest(factory_id=FACTORY, request_id=ids[index],
                expected_revision=revision, kind='ISSUE', business_date=payload.business_date,
                batch_id=item.batch_id, original_id=item.original_id, quantity=item.quantity, counterparty=item.counterparty or payload.counterparty, reason=payload.reason,**({'semi_source_table_month':payload.semi_source_table_month} if payload.semi_source_table_month else {}))
            try:
                result.append(post(db, actor, warehouse, request, _state=state, _commit=False,
                    _metadata={'bulk_request_id': str(payload.request_id), 'bulk_hash': signature, **plan.metadata.get(index, {})}))
            except HTTPException as failure:
                if warehouse == 'semi' and linked and failure.status_code == 409 and str(failure.detail).startswith('累计实发不能超过申请量：'):
                    raise HTTPException(409, f'整批未发；{failure.detail}') from failure
                raise
            revision = result[-1]['sequence']
        if warehouse == 'fabric':
            plan.finish(db, actor, payload, result)
        db.commit()
        return {'documents': result}
    except Exception:
        db.rollback()
        raise
