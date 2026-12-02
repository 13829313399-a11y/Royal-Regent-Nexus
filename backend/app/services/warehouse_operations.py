"""Warehouse document posting, without importing historical balances or valuing stock.

All writes share the existing fabric factory lock. Views replay immutable documents
over immutable original fabric receipts; transfer/return lots retain their lineage.
"""
import copy
import json
from decimal import Decimal, localcontext
from uuid import uuid4, uuid5
from fastapi import HTTPException
from sqlalchemy import inspect, select
from app.core.time import business_now
from app.models.warehouse_operations import WarehouseOperation
from app.models.fabric_receiving import FabricStockBatch, FabricInventoryMovement, FabricReceipt
from app.services import fabric_procurement as procurement
from app.services.fabric_procurement_parser import dump, digest
from app.services.fabric_receiving import quantity
from app.services import warehouse_locations as locations

FACTORY = 'huakang-c'
REVISION = '20261009_0152'
OUTBOUND = {'ISSUE', 'PROCESS_SEND', 'PACK_SEND'}
MANUAL_RECEIPT_KIND = 'FABRIC_MANUAL_RECEIPT'
MANUAL_PURCHASE_LINK_KIND = 'FABRIC_PURCHASE_LINK'
INTERNAL_RECORDS = {'MASTER_LOCATION', 'COMMAND_ABANDONED', 'FABRIC_ISSUE_GROUP',
                    'SUB_PROCESSOR', 'SUB_ORDER', 'SUB_ACTION',
                    MANUAL_RECEIPT_KIND, MANUAL_PURCHASE_LINK_KIND}


def ensure_schema(db):
    procurement.ensure_schema(db)
    if WarehouseOperation.__tablename__ not in inspect(db.get_bind()).get_table_names():
        raise HTTPException(503, f'仓库收发数据库尚未升级，请备份后执行迁移 {REVISION}')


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
    return {'id': row.id, 'kind': row.kind, 'sequence': row.sequence, 'business_date': row.business_date,
            'data': json.loads(row.payload_json), 'actor_name': row.actor_name, 'occurred_at': row.occurred_at}


def operation_entries(db, warehouse):
    from app.services.material_handover_procurement import purchase_attributions
    links = purchase_attributions(db) if warehouse == 'fabric' else {}
    for row in documents(db, warehouse):
        entry = entry_data(row)
        if row.id in links:
            entry['data'].setdefault('procurement_receipt', links[row.id])
        yield entry


def initial_stock(db, warehouse):
    stock = {}
    if warehouse != 'fabric':
        return stock
    from app.services.fabric_receiving import ensure_schema as receiving_schema
    receiving_schema(db)
    rows = db.execute(select(FabricStockBatch, FabricInventoryMovement, FabricReceipt).join(FabricInventoryMovement,
        (FabricInventoryMovement.batch_id == FabricStockBatch.id) & (FabricInventoryMovement.factory_id == FACTORY)
        & (FabricInventoryMovement.kind == 'RECEIPT')).join(FabricReceipt, FabricReceipt.id == FabricStockBatch.receipt_id)
        .where(FabricStockBatch.factory_id == FACTORY, FabricReceipt.factory_id == FACTORY))
    for batch, movement, receipt in rows:
        facts = json.loads(receipt.source_json)
        evidence = json.loads(receipt.payload_json)
        saved_location = evidence.get('batch_locations', {}).get(batch.id, {})
        stock[batch.id] = {'id': batch.id, 'item_code': facts.get('material_code', ''), 'item_name': facts.get('material_name', ''),
            'unit': receipt.unit, 'process_state': '', 'material_category': batch.material_category, 'location': batch.location,
            'location_id': saved_location.get('id', ''), 'location_snapshot': saved_location,
            'inbound_quantity': movement.quantity, 'outbound_quantity': '0', 'transfer_quantity': '0',
            'lot': batch.dye_lot, 'roll_no': batch.roll_no, 'quantity': movement.quantity, 'quality_status': batch.quality_status,
            'source_no': receipt.delivery_reference, 'source_document': receipt.id, 'production_no': facts.get('production_no', ''),
            'received_on': receipt.receipt_date, 'counterparty': facts.get('supplier', ''), 'original_batch_id': batch.id,
            'actor_name': receipt.actor_name, 'occurred_at': receipt.occurred_at}
        stock[batch.id]['procurement_receipt'] = {'source_line_id': receipt.source_line_id, 'source_facts': facts}
        stock[batch.id]['receipt_origin'] = dict(id=receipt.id, source_line_id=receipt.source_line_id,
            receipt_date=receipt.receipt_date, quantity=receipt.quantity,
            delivery_reference=evidence.get('delivery_reference', receipt.delivery_reference),
            pricing={key: evidence[key] for key in ('unit_price', 'price_unit', 'currency', 'amount', 'price_basis') if key in evidence})
        stock[batch.id]['source_no'] = evidence.get('delivery_reference', receipt.delivery_reference)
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
        row.update(opening_quantity='0', adjustment_quantity='0')
    if base and entry['kind'] == 'TRANSFER':
        for key in ('source_no', 'source_document', 'received_on'):
            row[key] = base[key]
    row.setdefault('original_batch_id', entry['id'])
    if not base and data.get('procurement_receipt'):
        row['procurement_receipt'] = copy.deepcopy(data['procurement_receipt'])
    if not base and data.get('release_id'):
        row['release_id'] = data['release_id']
    stock[entry['id']] = row


def same_item(batch, data):
    return all(batch.get(key, '') == data.get(key, '') for key in ('item_code', 'unit', 'process_state'))


def describe_item(data, batch):
    for key in ('item_code', 'item_name', 'unit', 'process_state', 'material_category', 'lot', 'roll_no'):
        data[key] = batch.get(key, '')
    if batch.get('release_id'):
        data.update(release_id=batch['release_id'], production_no=batch['production_no'])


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
    if kind in {'RECEIPT', 'RETURN', 'TRANSFER', 'PROCESS_RETURN', 'LOCATION_BIND'}:
        target = locations.resolve(db, warehouse, body.get('location_id', ''))
        if warehouse == 'fabric' and kind != 'LOCATION_BIND':
            identity = body
            if kind == 'TRANSFER':
                identity = batch_for(stock, body['batch_id'])
            elif kind == 'RETURN':
                identity = original_for(entries, body['original_id'], {'ISSUE', 'PACK_SEND'})['batch_snapshot']
            locations.validate_category(target, identity.get('material_category', ''))
        body['location_id'], body['location'], body['location_snapshot'] = target['id'], target['label'], target
    if kind in OUTBOUND | {'TRANSFER', 'LOCATION_BIND'}:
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
    if body['kind'] not in {'RETURN', 'TRANSFER'}:
        for record in current:
            known = (record.kind == 'MATERIAL' and record.code == identity.get('item_code')) or (
                record.kind == 'UNIT' and identity.get('unit') in (record.code, record.name))
            if known and record.status == 'INACTIVE':
                raise HTTPException(422, '所选物料或单位已停用，请核对基础资料')


def apply_entry(stock, entries, entry, warehouse):
    """Validate and apply a document to an isolated projection, before writing any row."""
    data, kind, identifier = entry['data'], entry['kind'], entry['id']
    from app.services.cutting_materials import projection_event
    if projection_event(stock, entries, entry): return
    if warehouse == 'fabric' and (kind in {'OPENING', 'STOCKTAKE', 'OPENING_IMPORT'} or kind.startswith('STOCKTAKE_')):
        from app.services.fabric_inventory_setup import apply_inventory_entry
        apply_inventory_entry(stock, entries, entry)
        return
    if warehouse == 'fabric' and kind == 'CORRECTION' and data.get('original_id', '').startswith('FR-'):
        from app.services.fabric_receipt_corrections import apply_original_reversal
        apply_original_reversal(stock, entries, entry)
        return
    if kind in INTERNAL_RECORDS:
        entries[identifier] = entry
        return
    if kind == 'LOCATION_BIND':
        batch = batch_for(stock, data['batch_id'])
        entry['batch_snapshot'] = copy.deepcopy(batch)
        describe_item(data, batch)
        data['previous_location'] = batch['location']
        batch.update(location_id=data['location_id'], location=data['location'], location_snapshot=data['location_snapshot'])
        entries[identifier] = entry
        return
    q = quantity(data['quantity'], '本次数量') if kind not in {'QUALITY', 'CORRECTION'} else Decimal(0)
    if kind not in {'QUALITY', 'CORRECTION'}:
        data['quantity'] = text(q)
    for allocation in data.get('allocations', []):
        allocation['quantity'] = text(quantity(allocation['quantity'], '分配数量'))
    if kind in OUTBOUND | {'TRANSFER', 'QUALITY'}:
        batch = batch_for(stock, data['batch_id'])
        if entry['business_date'] < batch.get('last_business_date', batch['received_on']):
            raise HTTPException(409, '业务日期早于该批次最近一次操作，请核对实际日期及补录依据')
    if kind in {'RECEIPT', 'REQUEST', 'TASK', 'SEMI_RELEASE'}:
        if kind == 'SEMI_RELEASE':
            required(data, 'production_no', 'part')
        else:
            required(data, 'counterparty')
        if kind in {'RECEIPT', 'TASK'} and data.get('release_id'):
            apply_semi_release_identity(data, entries, entry)
        required(data, 'source_no', 'item_code', 'item_name', 'unit', 'source_line')
        if warehouse == 'semi':
            required(data, 'process_state')
        for old in entries.values():
            old_data = old['data']
            if old['kind'] == kind and all(data.get(k, '') == old_data.get(k, '') for k in ('source_system', 'source_no', 'source_line')):
                if not old.get('reversed'):
                    raise HTTPException(409, '该来源明细已登记，请查看原单；版本变化不能重复记账')
                data['replaces_id'] = old['id']
        if kind == 'RECEIPT':
            required(data, 'location')
            if warehouse == 'fabric' and data['material_category'] == 'FABRIC':
                required(data, 'lot')
            new_batch(stock, entry, data, q)
        elif kind == 'TASK':
            if warehouse != 'semi':
                raise HTTPException(422, '布料仓不建立半成品加工任务')
            required(data, 'purpose')
            entry.update(received_quantity='0')
        elif kind == 'REQUEST':
            entry.update(issued_quantity='0')
    elif kind == 'QUALITY':
        batch = batch_for(stock, data['batch_id'])
        if entry['business_date'] < batch['received_on']:
            raise HTTPException(422, '质检日期不能早于该批次收货日期')
        required(data, 'responsible_person')
        if data['quality_status'] == batch['quality_status']:
            raise HTTPException(409, '该批次已是所选质量状态')
        entry['previous_quality'] = batch['quality_status']
        describe_item(data, batch)
        entry['batch_snapshot'] = copy.deepcopy(batch)
        batch['quality_status'] = data['quality_status']
        batch['last_business_date'] = entry['business_date']
    elif kind in OUTBOUND or kind == 'TRANSFER':
        batch = batch_for(stock, data['batch_id'])
        if entry['business_date'] < batch['received_on']:
            raise HTTPException(422, '发出或移库日期不能早于该批次收货日期')
        if q > decimal(batch['quantity']):
            raise HTTPException(409, '本次数量超过当前批次结余，请刷新后核对')
        if kind != 'TRANSFER' and batch['quality_status'] in {'REJECTED', 'HOLD'}:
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
                if entry['business_date'] < request['business_date']:
                    raise HTTPException(422, '发料日期不能早于申请日期')
                if not same_item(batch, request['data']) or data['counterparty'] != request['data']['counterparty']:
                    raise HTTPException(422, '批次物料、单位、加工状态或领用方与申请不符')
                if decimal(request['issued_quantity']) + q > decimal(request['data']['quantity']):
                    raise HTTPException(409, '累计实发不能超过申请量')
            allocation_total = sum((quantity(a['quantity'], '分配数量') for a in data['allocations']), Decimal(0))
            if data['allocations'] and allocation_total != q:
                raise HTTPException(422, '分配数量合计须等于本次实发，分配不重复扣库存')
            if request:
                request['issued_quantity'] = text(decimal(request['issued_quantity']) + q)
        if kind == 'PROCESS_SEND':
            if warehouse != 'semi':
                raise HTTPException(422, '加工交接只适用于半成品仓')
            task = original_for(entries, data['task_id'], {'TASK'})
            if entry['business_date'] < task['business_date']:
                raise HTTPException(422, '加工发出日期不能早于任务日期')
            if data['counterparty'] != task['data']['counterparty']:
                raise HTTPException(422, '加工方与任务不符')
            if task['data'].get('release_id') != batch.get('release_id'):
                raise HTTPException(422, '批次与加工任务所关联的放产明细不一致')
            entry.update(consumed_quantity='0', returned_quantity='0')
        if kind == 'PACK_SEND':
            if warehouse != 'semi':
                raise HTTPException(422, '包装交接只适用于半成品仓')
            entry.update(received_quantity='0')
        entry['batch_snapshot'] = copy.deepcopy(batch)
        describe_item(data, batch)
        entry['returned_quantity'] = '0'
        flow = 'transfer_quantity' if kind == 'TRANSFER' else 'outbound_quantity'
        batch[flow] = text(decimal(batch.get(flow, '0')) + (-q if kind == 'TRANSFER' else q))
        batch['quantity'] = text(decimal(batch['quantity']) - q)
        batch['last_business_date'] = entry['business_date']
    elif kind in {'RETURN', 'PROCESS_RETURN', 'PACK_RECEIVE'}:
        allowed = {'ISSUE', 'PACK_SEND'} if kind == 'RETURN' else {'PROCESS_SEND'} if kind == 'PROCESS_RETURN' else {'PACK_SEND'}
        original = original_for(entries, data['original_id'], allowed)
        output_lot, output_roll = data['lot'], data['roll_no']
        entry['batch_snapshot'] = copy.deepcopy(original['batch_snapshot'])
        describe_item(data, original['batch_snapshot'])
        data['counterparty'] = original['data']['counterparty']
        if entry['business_date'] < original['business_date']:
            raise HTTPException(422, '回货或回执日期不能早于原发出日期')
        if kind == 'PACK_RECEIVE':
            required(data, 'responsible_person')
            used = decimal(original['received_quantity']) + decimal(original['returned_quantity'])
            if used + q > decimal(original['data']['quantity']):
                raise HTTPException(409, '累计包装实收加退回不能超过原实发量')
            original['received_quantity'] = text(decimal(original['received_quantity']) + q)
        elif kind == 'RETURN':
            required(data, 'location')
            used = decimal(original['returned_quantity'])
            if original['kind'] == 'PACK_SEND':
                used += decimal(original['received_quantity'])
            if used + q > decimal(original['data']['quantity']):
                raise HTTPException(409, '累计退回不能超过原实发可退数量')
            original['returned_quantity'] = text(decimal(original['returned_quantity']) + q)
            new_batch(stock, entry, data, q, original['batch_snapshot'])
        else:
            required(data, 'location')
            task = original_for(entries, original['data']['task_id'], {'TASK'})
            consumed = quantity(data['consumed_quantity'], '本轮核销发出数量')
            data['consumed_quantity'] = text(consumed)
            if decimal(original['consumed_quantity']) + consumed > decimal(original['data']['quantity']):
                raise HTTPException(409, '本轮累计核销量超过原发出量')
            if decimal(task['received_quantity']) + q > decimal(task['data']['quantity']):
                raise HTTPException(409, '累计回货超过任务计划产出，请先核对任务')
            original['consumed_quantity'] = text(decimal(original['consumed_quantity']) + consumed)
            original['returned_quantity'] = text(decimal(original['returned_quantity']) + q)
            task['received_quantity'] = text(decimal(task['received_quantity']) + q)
            output = {**task['data'], 'location_id': data.get('location_id', ''), 'location_snapshot': data.get('location_snapshot', {}), 'location': data['location'], 'lot': output_lot, 'roll_no': output_roll, 'source_no': data['source_no']}
            if data.get('release_id'):
                output.update(release_id=data['release_id'], production_no=data['production_no'])
            new_batch(stock, entry, output, q)
            describe_item(data, stock[identifier])
            data['consumed_unit'] = original['batch_snapshot']['unit']
    elif kind == 'CORRECTION':
        required(data, 'reason')
        target = original_for(entries, data['original_id'], {'RECEIPT', 'ISSUE', 'RETURN', 'TRANSFER', 'PROCESS_SEND', 'PACK_SEND', 'SEMI_RELEASE', 'TASK'})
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
            entries[identifier] = entry
            return
        affected = {target['id'], target['data'].get('batch_id')}
        for later in entries.values():
            if later['kind'] in {'CUTTING_RECEIPT', 'RETURN'} and later.get('reversed'):
                continue
            if later['sequence'] > target['sequence'] and later['kind'] == 'STOCKTAKE' and later['data'].get('batch_id') in affected:
                raise HTTPException(409, '该批次已确认盘点，不能直接冲销盘点前的原单；请核对后重新盘点')
            if later['sequence'] > target['sequence'] and any(later['data'].get(key) == target['id'] for key in ('batch_id', 'original_id', 'task_id')):
                raise HTTPException(409, '原单已有后续质检、收发或交接，不能直接冲销')
        tq = decimal(target['data']['quantity'])
        describe_item(data, target.get('batch_snapshot') or batch_for(stock, target['id']))
        data['quantity'] = text(tq)
        data['reversed_kind'] = target['kind']
        data['counterparty'] = target['data']['counterparty']
        if target['kind'] in {'RECEIPT', 'TRANSFER', 'RETURN'}:
            if decimal(batch_for(stock, target['id'])['quantity']) != tq:
                raise HTTPException(409, '原批次数量已变化，不能直接冲销')
            stock[target['id']]['quantity'] = '0'
            flow = 'transfer_quantity' if target['kind'] == 'TRANSFER' else 'inbound_quantity'
            stock[target['id']][flow] = '0'
        if target['kind'] == 'RETURN':
            issue = entries[target['data']['original_id']]
            issue['returned_quantity'] = text(decimal(issue['returned_quantity']) - tq)
        if target['kind'] not in {'RECEIPT', 'RETURN'}:
            batch = batch_for(stock, target['data']['batch_id'])
            if entry['business_date'] < batch.get('last_business_date', batch['received_on']):
                raise HTTPException(409, '更正日期早于该批次最近一次操作')
            flow = 'transfer_quantity' if target['kind'] == 'TRANSFER' else 'outbound_quantity'
            batch[flow] = text(decimal(batch.get(flow, '0')) + (tq if target['kind'] == 'TRANSFER' else -tq))
            batch['quantity'] = text(decimal(batch['quantity']) + tq)
            batch['last_business_date'] = entry['business_date']
        if target['kind'] == 'ISSUE' and target['data']['original_id']:
            request = entries[target['data']['original_id']]
            request['issued_quantity'] = text(decimal(request['issued_quantity']) - tq)
        target['reversed'] = True
    else:
        raise HTTPException(422, '不支持的仓库业务')
    entries[identifier] = entry


def projection(db, warehouse):
    stock, entries = initial_stock(db, warehouse), {}
    for entry in operation_entries(db, warehouse):
        apply_entry(stock, entries, entry, warehouse)
    return stock, entries


def lock_cutting_returns(db):
    from app.services.transaction_lock import lock_transaction
    lock_transaction(db, 'cutting-master', FACTORY)
    procurement.lock_factory(db)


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


def workspace(db, warehouse, *, include_cutting_returns=False, include_order_progress=False):
    ensure_schema(db)
    if warehouse == 'fabric' and include_cutting_returns:
        lock_cutting_returns(db)
    stock, entries = projection(db, warehouse)
    rows = list(entries.values())
    original_receipts = []
    if warehouse == 'fabric':
        for row in rows:
            if row['kind'] == 'RECEIPT':
                row['receipt_record_id'] = row['data'].get('manual_receipt_id') or row['id']
        if include_cutting_returns:
            limits = warehouse_return_limits(db, entries, business_now().date())
            for key, limit in limits.items():
                entries[key]['cutting_return_limit'] = limit
        from app.services.fabric_receipt_corrections import reversal_rows
        reversed_originals = reversal_rows(db)
        from app.schemas.warehouse_operations import WarehouseDocumentRequest
        for batch in initial_stock(db, warehouse).values():
            body = WarehouseDocumentRequest(factory_id=FACTORY, request_id='00000000-0000-0000-0000-000000000000', expected_revision=0,
                kind='RECEIPT', business_date=batch['received_on'], source_no=batch['source_no'], source_line=batch['id'],
                item_code=batch['item_code'], item_name=batch['item_name'], unit=batch['unit'], material_category=batch['material_category'],
                location=batch['location'], lot=batch['lot'], roll_no=batch['roll_no'], quantity=batch['quantity'], counterparty=batch['counterparty']).model_dump(mode='json')
            # A read projection must not manufacture new request identities.
            body['request_id'] = ''
            original_receipts.append({'id': batch['id'], 'kind': 'RECEIPT', 'sequence': 0, 'business_date': batch['received_on'],
                'data': body, 'actor_name': batch['actor_name'], 'occurred_at': batch['occurred_at'], 'read_only': True,
                'receipt_record_id': batch['receipt_origin']['id'],
                'reversed': batch['receipt_origin']['id'] in reversed_originals})
    catalog = locations.catalog(db, warehouse)
    by_id = {r['id']: r for r in catalog}
    for batch in stock.values():
        place = by_id.get(batch.get('location_id'))
        batch['location_verified'] = place is not None
        batch['location_status'] = place['status'] if place else 'UNVERIFIED'
        batch['warehouse_name'] = place['warehouse'] if place else ''
        batch['location_label'] = place['label'] if place else batch['location']
        batch['available_quantity'] = '0' if not place or batch['quality_status'] in {'REJECTED', 'HOLD'} else batch['quantity']
    from app.services.fabric_issue_groups import groups
    result = {'revision': max((row['sequence'] for row in rows), default=0), 'stock': list(stock.values()),
            'issue_groups': groups(entries) if warehouse == 'fabric' else [],
            'locations': catalog, 'documents': [row for row in rows[::-1] if row['kind'] not in INTERNAL_RECORDS | {'OPENING_IMPORT'} and not row['kind'].startswith('STOCKTAKE_')], 'original_receipts': original_receipts}
    if warehouse == 'semi' and include_order_progress:
        from app.services.semi_order_progress import order_progress
        result['order_progress'] = order_progress(stock, entries)
    return result


def request_body(payload):
    body = payload.model_dump(mode='json')
    # Omit additive default fields to preserve the identity of older requests.
    for key in ('location_id', 'confirmed', 'release_id', 'part', 'label_code'):
        if not body.get(key):
            body.pop(key, None)
    return body


def validate_correction_date(body, entries):
    # New writes only: older accepted backdated corrections must remain replayable.
    if body['kind'] != 'CORRECTION':
        return
    dependencies = {e['id'] for e in entries.values() if e['kind'] in {'CUTTING_RECEIPT', 'RETURN'}
        and e.get('reversed') and e['data'].get('original_id') == body['original_id']}
    if any(e['kind'] in {'CUTTING_RECEIPT_VOID', 'CORRECTION'} and e['data'].get('original_id') in dependencies
           and e['business_date'] > body['business_date'] for e in entries.values()):
        raise HTTPException(409, '更正日期不能早于相关撤签或退料冲销日期')


def post(db, actor, warehouse, payload, *, _state=None, _commit=True, _metadata=None):
    ensure_schema(db)
    if warehouse != 'semi' and (payload.kind == 'SEMI_RELEASE' or payload.release_id or payload.part or payload.label_code):
        raise HTTPException(422, '放产明细登记和关联仅适用于半成品仓')
    if payload.release_id and payload.kind not in {'RECEIPT', 'TASK'}:
        raise HTTPException(422, '请从已关联的批次或原单办理加工和包装交接')
    if (payload.part or payload.label_code) and payload.kind != 'SEMI_RELEASE':
        raise HTTPException(422, '部位和布标在放产明细登记')
    if payload.source_system == 'FABRIC_SUBCONTRACT' and not (_metadata or {}).get('subcontract_order_id'):
        raise HTTPException(422, '请从原布料仓委外单办理')
    if warehouse == 'fabric' and payload.kind == 'CORRECTION' and payload.original_id.startswith('FR-'):
        from app.services.auth import can
        if not can(actor, 'fabric_warehouse:read', FACTORY, 'pmc-warehouse'):
            raise HTTPException(403, '冲销原采购实收需要采购来源查询权限')
    body = request_body(payload)
    signature = digest([warehouse, actor.id, body])
    try:
        if _state is None:
            from app.services.cutting_materials import before_warehouse_lock
            before_warehouse_lock(db, warehouse, payload)
        state = _state if _state is not None else procurement.lock_factory(db)
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            if old.request_hash != signature:
                raise HTTPException(409, '请求编号已用于其他内容或操作者，请核对原单')
            if old.kind == 'COMMAND_ABANDONED':
                raise HTTPException(409, '原操作已停止，不能再次执行；请核对后使用新请求')
            old_metadata = json.loads(old.payload_json)
            scoped_receipt_keys = ('handover_document_id', 'manual_receipt_id', 'manual_receipt_reversal_id')
            if any(old_metadata.get(k) or (_metadata or {}).get(k) for k in scoped_receipt_keys):
                if not _metadata or any(old_metadata.get(k) != _metadata.get(k) for k in scoped_receipt_keys) \
                        or any(old_metadata.get(k) != v for k, v in _metadata.items()):
                    raise HTTPException(409, '该请求属于其他入库办理入口，请从原单核对结果')
            if _metadata is None and json.loads(old.payload_json).get('bulk_request_id'):
                raise HTTPException(409, '该请求属于批量出库，请使用原批量请求核对')
            result = entry_data(old)
            if _commit:
                db.rollback()
            return result
        if payload.kind == 'QUALITY':
            raise HTTPException(409, '质检由 QC 模块负责，仓库不再登记质检结论')
        stock, entries = projection(db, warehouse)
        revision = max((entry['sequence'] for entry in entries.values()), default=0)
        if payload.expected_revision != revision:
            raise HTTPException(409, '收发记录已变化，请刷新并重新核对后保存')
        if payload.business_date > business_now().date():
            raise HTTPException(422, '实际业务日期不能晚于今天')
        if warehouse == 'fabric' and payload.kind == 'CORRECTION':
            original = entries.get(payload.original_id, {}).get('data', {})
            if original.get('subcontract_order_id') and original['subcontract_order_id'] != (_metadata or {}).get('subcontract_order_id'):
                raise HTTPException(422, '请从原布料仓委外单更正关联流水')
            if original.get('manual_receipt_id') and original['manual_receipt_id'] != (_metadata or {}).get('manual_receipt_reversal_id'):
                raise HTTPException(422, '同次登记的分仓入库须到入库记录一起冲销')
        identifier = ('FB-' if warehouse == 'fabric' else 'SF-') + uuid4().hex[:20]
        now = business_now().isoformat()
        entry = {'id': identifier, 'kind': payload.kind, 'sequence': revision + 1, 'business_date': body['business_date'],
                 'data': body, 'actor_name': actor.display_name, 'occurred_at': now}
        if _metadata:
            body.update(_metadata)
        from app.services.cutting_materials import guard_post
        guard_post(db, warehouse, body, _metadata, stock, entries)
        validate_correction_date(body, entries)
        if warehouse == 'fabric' and payload.kind == 'RECEIPT' and not (body.get('handover_document_id') or body.get('subcontract_order_id')):
            from app.services.material_handover_procurement import guard_manual_delivery
            guard_manual_delivery(db, body['source_no'], body['item_code'], body['unit'], body['counterparty'],
                operation=body, entries=entries)
        validate_current_master(db, warehouse, body, stock, entries)
        apply_entry(stock, entries, entry, warehouse)
        if warehouse == 'fabric' and payload.kind == 'CORRECTION':
            from app.services.material_handover_procurement import advance_corrected_source
            advance_corrected_source(db, body, entries)
        if warehouse == 'fabric':
            from app.services.cutting_usage import guard_warehouse_change
            guard_warehouse_change(db, entries, entry)
        # A linked handover keeps its frozen purchase receipt evidence on this same
        # stock operation; ordinary manual entries never invent purchase progress.
        row = WarehouseOperation(id=identifier, factory_id=FACTORY, warehouse=warehouse, sequence=revision + 1,
            request_id=str(payload.request_id), request_hash=signature, kind=payload.kind, business_date=body['business_date'],
            payload_json=dump(body), actor_id=actor.id, actor_name=actor.display_name, occurred_at=now)
        db.add(row)
        state.revision += 1
        db.flush()
        if _commit:
            db.commit()
        return entry_data(row)
    except Exception:
        db.rollback()
        raise


def recover(db, actor, warehouse, payload):
    """Serialize with posting; either return its receipt or permanently fence its ID."""
    ensure_schema(db)
    body = request_body(payload)
    signature = digest([warehouse, actor.id, body])
    try:
        from app.services.cutting_materials import before_warehouse_lock, INTERNAL_KINDS, SOURCE
        if payload.source_system == 'FABRIC_SUBCONTRACT':
            raise HTTPException(422, '请从原布料仓委外单核对')
        if payload.kind in INTERNAL_KINDS or payload.source_system == SOURCE:
            raise HTTPException(422, '裁床专用操作请从裁床界面核对')
        before_warehouse_lock(db, warehouse, payload)
        state = procurement.lock_factory(db)
        old = db.scalar(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id == str(payload.request_id)))
        if old:
            if old.request_hash != signature or json.loads(old.payload_json).get('bulk_request_id'):
                raise HTTPException(409, '请求编号已用于其他内容或操作者，请核对原单')
            result = {'state': 'abandoned' if old.kind == 'COMMAND_ABANDONED' else 'committed'}
            db.rollback()
            return result
        revision = max((r.sequence for r in documents(db, warehouse)), default=0)
        db.add(WarehouseOperation(id='WF-'+uuid4().hex[:20], factory_id=FACTORY, warehouse=warehouse,
            sequence=revision+1, request_id=str(payload.request_id), request_hash=signature,
            kind='COMMAND_ABANDONED', business_date=business_now().date().isoformat(), payload_json=dump(body),
            actor_id=actor.id, actor_name=actor.display_name, occurred_at=business_now().isoformat()))
        state.revision += 1
        db.commit()
        return {'state': 'abandoned'}
    except Exception:
        db.rollback()
        raise


def bulk_issue(db, actor, warehouse, payload):
    from app.schemas.warehouse_operations import WarehouseDocumentRequest
    ensure_schema(db)
    try:
        state = procurement.lock_factory(db)
        signature = digest(['bulk-issue', warehouse, actor.id, payload.model_dump(mode='json')])
        ids = [str(payload.request_id)] + [str(uuid5(payload.request_id, f'issue-{i}')) for i in range(1, len(payload.items))]
        existing = list(db.scalars(select(WarehouseOperation).where(WarehouseOperation.factory_id == FACTORY,
            WarehouseOperation.warehouse == warehouse, WarehouseOperation.request_id.in_(ids))))
        if existing:
            if len(existing) != len(ids) or any(json.loads(r.payload_json).get('bulk_hash') != signature for r in existing):
                raise HTTPException(409, '请求编号已用于其他单据或内容，请核对原批量出库')
            result = [entry_data(r) for r in sorted(existing, key=lambda r: r.sequence)]
            db.rollback(); return {'documents': result}
        if len({item.batch_id for item in payload.items}) != len(payload.items):
            raise HTTPException(422, '同一批次不能重复勾选，请合并数量')
        result = []
        for index, item in enumerate(payload.items):
            request = WarehouseDocumentRequest(factory_id=FACTORY, request_id=ids[index],
                expected_revision=payload.expected_revision + index, kind='ISSUE', business_date=payload.business_date,
                batch_id=item.batch_id, quantity=item.quantity, counterparty=item.counterparty or payload.counterparty, reason=payload.reason)
            result.append(post(db, actor, warehouse, request, _state=state, _commit=False,
                _metadata={'bulk_request_id': str(payload.request_id), 'bulk_hash': signature}))
        db.commit()
        return {'documents': result}
    except Exception:
        db.rollback()
        raise
