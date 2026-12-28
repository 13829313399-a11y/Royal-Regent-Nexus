"""Internal quantity reconciliation across all actual fabric receiving/issuing channels.

This is a read of immutable stock evidence, never a second stock posting or a
supplier portal ownership decision. Monthly quantities use the accounting period.
"""
import json
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.models.fabric_master import FabricMasterRecord
from app.models.fabric_receiving import FabricReceipt
from app.models.warehouse_operations import WarehouseOperation
from app.services import fabric_periods, warehouse_operations as operations
from app.services.cutting_materials import SOURCE as CUTTING_SOURCE
from app.services.material_handover_monthly import bounds
from app.services.fabric_procurement_parser import digest
from app.services.fabric_receipt_pricing import PRICE_FIELDS, excel_reference_price, purchase_price_reference
from app.services.fabric_supplier_identity import supplier_aliases

FIELDS = ('received', 'receipt_reversed', 'supplier_returned', 'net_received', 'issued', 'issue_reversed',
          'returned', 'net_issued', 'net_outbound', 'stock_change',
          'manual_received', 'scan_received', 'manual_outbound', 'scan_outbound',
          'subcontract_reworked', 'subcontract_raw_returned')
INBOUND = {'RECEIPT', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT', 'SUB_REWORK'}
REPORT_KINDS = INBOUND | {'ISSUE', 'RETURN'}
KINDS = {'RECEIPT': '供应商实收', 'ISSUE': '实际发料', 'RETURN': '车间退料', 'SUB_REWORK': '委外退厂返工',
         'SUPPLIER_RETURN': '退给供应商', 'SUPPLIER_REPLACEMENT': '供应商补回'}
SUBCONTRACT_LABELS = {'SEND': '委外原料实发', 'RECEIVE': '委外回仓', 'RAW_RETURN': '委外原料退回', 'REWORK': '委外退厂返工'}
CHANNELS = ('MANUAL', 'SCAN')
SOURCES = {'MANUAL': '手工登记', 'HANDOVER': '单据交接 / 扫码', 'CUTTING': '裁床领料实发'}
RETURN_POLICIES = {'SUPPLIER_FREE': '供应商责任 · 需免费补回', 'NO_REPLACEMENT': '退货不补 · 直接扣减对账'}


def _receipt_pricing_at_cutoff(db, entries, end):
    """Keep live receipts and label corrections while reading price evidence at month end."""
    later_pricing = {identifier for identifier, row in entries.items()
                     if row['kind'] == 'RECEIPT' and row['business_date'] <= end
                     and (row['data'].get('procurement_receipt') or {}).get('receipt_pricing')}
    if not later_pricing:
        return entries
    from app.services.material_handover_procurement import purchase_attributions
    later_pricing -= purchase_attributions(db, through=end).keys()
    if not later_pricing:
        return entries
    snapshots = dict(entries)
    fields = (*PRICE_FIELDS, 'amount', 'price_basis', 'price_note', 'memo_unit_price', 'memo_price_unit',
              'memo_currency', 'valuation_segments')
    query = select(WarehouseOperation.id, WarehouseOperation.payload_json).where(
        WarehouseOperation.factory_id == operations.FACTORY, WarehouseOperation.warehouse == 'fabric',
        WarehouseOperation.kind == 'RECEIPT', WarehouseOperation.id.in_(later_pricing))
    for identifier, raw in db.execute(query):
        row = entries[identifier]
        body = dict(row['data'])
        original = json.loads(raw)
        for field in fields:
            body.pop(field, None)
            if field in original:
                body[field] = original[field]
        body['procurement_receipt'] = {field: value for field, value in body['procurement_receipt'].items()
                                       if field not in {'receipt_pricing', 'order_basis', 'valuation_segments'}}
        snapshots[identifier] = {**row, 'data': body}
    return snapshots


def report(db, month, direction='', channel='', party_key='', search='', unit='', date_order='DESC', *,
           include_purchase_price=False, source='', business_range=None, periods=None, projection=None, details_only=False):
    if projection is None:
        operations.ensure_schema(db)
    start, end = business_range or bounds(month)
    ledger_start = start if business_range else (date.fromisoformat(start) - timedelta(days=31)).replace(day=1).isoformat()
    periods = periods or fabric_periods.load(db)
    if direction not in ('', 'IN', 'OUT') or channel not in ('', *CHANNELS) or source not in ('', *SOURCES):
        raise HTTPException(422, '收发方向或登记来源不正确')
    search = search.strip()
    if len(search) > 128 or len(unit) > 32 or date_order not in ('ASC', 'DESC'):
        raise HTTPException(422, '关键字、单位或排序条件不正确')
    stock, projected = projection if projection is not None else operations.projection(db, 'fabric', periods=periods)
    priced_entries = _receipt_pricing_at_cutoff(db, projected, end)
    entries = list(projected.values())
    from app.services.fabric_receipt_metadata import ReceiptMetadata
    metadata = ReceiptMetadata(row for row in entries if row['kind'] == operations.RECEIPT_METADATA_KIND)
    receipt_batches = {}
    for batch in stock.values():
        if batch['id'] == batch.get('original_batch_id') and batch.get('receipt_origin'):
            receipt_batches.setdefault(batch['receipt_origin']['id'], []).append(batch)
    # Only unambiguous, exact recorded names join internal supplier groups.
    # This does not bind old documents or grant an external token ownership.
    aliases = supplier_aliases(db)
    names = {}
    for master in db.scalars(select(FabricMasterRecord).where(
            FabricMasterRecord.factory_id == operations.FACTORY, FabricMasterRecord.kind == 'SUPPLIER')):
        names[master.id] = master.name
        aliases[master.name].add(master.id)
    for entry in entries:
        body = entry['data']
        if entry['kind'] == 'RECEIPT' and body.get('handover_supplier_id'):
            aliases[body['counterparty']].add(body['handover_supplier_id'])
            names.setdefault(body['handover_supplier_id'], body['counterparty'])

    events = []
    legacy_receipts = {}

    def receipt_root(body, kind):
        returned = body if kind == 'SUPPLIER_RETURN' else projected[body['original_id']]['data']
        if returned.get('cutover_carry'):
            return {}, returned
        batch = stock[returned['original_id']]
        # Replacement lots can themselves be returned. Replay retains their first receipt line.
        return stock[batch.get('order_root_batch_id', batch['id'])], returned

    def booked(identifier, when, kind='RECEIPT'):
        return projected.get(identifier, {}).get('accounting_month') or periods.date_month(when, kind)

    def in_scope(identifier, when):
        return start <= when <= end if business_range else booked(identifier, when) == month

    def event(identifier, when, body, kind, sign=1, original_id='', actor=''):
        if body.get('cutover_carry') or not in_scope(identifier, when) or (details_only and direction == 'IN' and kind not in INBOUND):
            return
        source_body = projected[body['original_id']]['data'] if kind == 'RETURN' else body
        stage = body.get('subcontract_stage', '')
        if kind == 'SUB_REWORK':
            source_body = projected[body['subcontract_receipt_id']]['data']
            stage = 'REWORK'
        elif kind == 'RETURN' and source_body.get('subcontract_stage') == 'SEND':
            # Older returns were booked against the same SEND stock voucher from the generic return form.
            stage = 'RAW_RETURN'
        policy = None
        if kind in ('SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT'):
            root, returned = receipt_root(body, kind)
            if not root:
                source_body = returned
            elif root['id'] in priced_entries:
                source_body = priced_entries[root['id']]['data']
            elif root['id'] in projected:
                source_body = projected[root['id']]['data']
            else:
                source_body = legacy_receipts[root['receipt_origin']['id']]
            policy = returned.get('supplier_return_policy', 'SUPPLIER_FREE')
        supplier = kind in INBOUND
        evidence = source_body if policy or stage in ('REWORK', 'RAW_RETURN') else body
        recorded_party = evidence.get('counterparty', '')
        supplier_id = (evidence.get('handover_supplier_id') or evidence.get('receipt_supplier_id', '')) if supplier else ''
        matched = aliases.get(recorded_party, set())
        processor_id = source_body.get('processor_id') if source_body.get('subcontract_stage') in {'SEND', 'RECEIVE', 'RAW_RETURN'} else None
        if supplier and not processor_id and not supplier_id and len(matched) == 1:
            supplier_id = next(iter(matched))
            basis = '单据名称唯一匹配（仅内部汇总）'
        else:
            basis = '供应商基础资料编号' if supplier_id else '原单往来名称'
        identity = ('supplier:' + supplier_id if supplier_id else 'supplier-name:' + recorded_party) if supplier else 'recipient:' + recorded_party
        if processor_id:
            identity = ('processor-in:' if supplier else 'processor-out:') + processor_id
            basis = '委外加工厂编号'
        document_id = source_body.get('handover_document_id', '')
        method = 'SCAN' if document_id else 'MANUAL'
        registration_source = 'HANDOVER' if document_id else 'MANUAL'
        if kind in ('ISSUE', 'RETURN') and source_body.get('source_system') == CUTTING_SOURCE:
            registration_source = 'CUTTING'
        label = '采购实收' if evidence.get('source_system') == 'PROCUREMENT_RECEIVING' else SOURCES[registration_source]
        if stage in SUBCONTRACT_LABELS:
            label = SUBCONTRACT_LABELS[stage]
        formal_price = evidence.get('price_basis') and evidence.get('amount') not in ('', None)
        prices = evidence if formal_price or evidence.get('awaiting_purchase_price') else (evidence.get('handover_line_snapshot') or {})
        price_note = evidence['price_basis'] if formal_price else (
            prices.get('price_note') or evidence.get('price_note') or evidence.get('price_basis', ''))
        events.append(dict(id=identifier, date=when, accounting_month=booked(identifier, when, kind),
            direction='IN' if supplier else 'OUT', kind=kind,
            correction=sign < 0, original_id=original_id, channel=method, channel_label=label,
            kind_label=SUBCONTRACT_LABELS.get(stage, KINDS[kind]), subcontract_stage=stage,
            subcontract_order_id=source_body.get('subcontract_order_id', ''),
            source_type=(evidence.get('procurement_receipt') or {}).get('source_facts', {}).get('source_type', ''),
            registration_source=registration_source,
            origin=evidence.get('source_system') or 'MANUAL', source_no=body.get('source_no') or original_id or identifier,
            source_line=body.get('source_line', ''), document_id=document_id,
            party_key=identity, party_name=names.get(supplier_id, recorded_party) if supplier else recorded_party,
            recorded_party=recorded_party, supplier_id=supplier_id, identity_basis=basis,
            item_code=body.get('item_code', ''), item_name=body.get('item_name', ''), unit=body.get('unit', ''),
            quantity=str(Decimal(body['quantity']) * (-sign if kind in ('SUPPLIER_RETURN', 'SUB_REWORK') else sign)), actor_name=actor,
            unit_price=prices.get('unit_price', evidence.get('unit_price', '')),
            price_unit=prices.get('price_unit', evidence.get('price_unit', '')),
            currency=prices.get('currency', evidence.get('currency', '')),
            price_note=price_note))
        if policy:
            events[-1]['supplier_return_policy'] = policy
        events[-1]['amount'] = body.get('amount', '')
        for field in ('lot', 'roll_no', 'receipt_note', 'receipt_reference'):
            events[-1][field] = body.get(field, '')
        if include_purchase_price and supplier:
            purchase = evidence.get('procurement_receipt') or {}
            reference = purchase_price_reference(purchase.get('source_facts') or {})
            if reference:
                events[-1]['purchase_price'] = reference

    correction_ids = {entry['data']['procurement_original_receipt_id'] for entry in entries
        if entry['kind'] == 'CORRECTION' and in_scope(entry['id'], entry['business_date'])
        and entry['data'].get('procurement_original_receipt_id')}
    evidence_ids = set(correction_ids)
    for entry in entries:
        if not in_scope(entry['id'], entry['business_date']):
            continue
        original = projected.get(entry['data'].get('original_id')) if entry['kind'] == 'CORRECTION' else entry
        if original and original['kind'] in ('SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT'):
            root, _ = receipt_root(original['data'], original['kind'])
            if root.get('receipt_origin'):
                evidence_ids.add(root['receipt_origin']['id'])
    receipt_scope = FabricReceipt.receipt_date.between(ledger_start, end)
    if evidence_ids:
        receipt_scope = or_(receipt_scope, FabricReceipt.id.in_(evidence_ids))
    # A receipt counts once. An older receipt may also provide evidence for this month's correction.
    for receipt in db.scalars(select(FabricReceipt).where(FabricReceipt.factory_id == operations.FACTORY, receipt_scope)):
        facts = json.loads(receipt.source_json)
        pricing = json.loads(receipt.payload_json)
        supplier_snapshot = (pricing.get('master_references') or {}).get('supplier') or {}
        inbound = dict(counterparty=facts.get('supplier', ''), receipt_supplier_id=supplier_snapshot.get('id', ''),
            procurement_receipt={'source_facts': facts},
            item_code=facts.get('material_code', ''), item_name=facts.get('material_name', ''),
            quantity=receipt.quantity, unit=receipt.unit,
            source_no=metadata.headers.get(receipt.id, {}).get('delivery_reference', pricing.get('delivery_reference', receipt.delivery_reference)),
            source_line=receipt.source_line_id, source_system='PROCUREMENT_RECEIVING',
            unit_price=pricing.get('unit_price', ''), price_unit=pricing.get('price_unit', ''),
            currency=pricing.get('currency', ''), amount=pricing.get('amount', ''),
            price_note=pricing.get('price_basis', ''),
            receipt_note=metadata.headers.get(receipt.id, {}).get('note', pricing.get('note', '')))
        for field in ('lot', 'roll_no'):
            inbound[field] = ' / '.join(dict.fromkeys(batch[field] for batch in receipt_batches.get(receipt.id, []) if batch[field]))
        if receipt.id in evidence_ids:
            legacy_receipts[receipt.id] = inbound
        if in_scope(receipt.id, receipt.receipt_date):
            event(receipt.id, receipt.receipt_date, inbound, 'RECEIPT', actor=receipt.actor_name)
    for entry in entries:
        kind, body = entry['kind'], entry['data']
        group = body.get('manual_receipt_id') if kind == 'RECEIPT' else body.get('manual_receipt_reversal_id') if kind == 'CORRECTION' else None
        if group:
            from app.services.fabric_manual_receipts import history_record
            header = projected[group]
            operation_ids = header['data']['operation_ids']
            first = operation_ids[0]
            original_id = body.get('original_id') if kind == 'CORRECTION' else entry['id']
            if original_id == first:
                receipt = history_record(header, priced_entries, {})
                original = priced_entries[first]['data']
                fields = ('quantity', 'amount', *PRICE_FIELDS, 'price_basis')
                whole = {**original, **{key: receipt.get(key, '') for key in fields}}
                for field in ('lot', 'roll_no'):
                    whole[field] = ' / '.join(dict.fromkeys(stock[key][field] for key in operation_ids if stock[key][field]))
                event(entry['id'] if kind == 'CORRECTION' else group, entry['business_date'], whole, 'RECEIPT',
                      -1 if kind == 'CORRECTION' else 1, original_id=group if kind == 'CORRECTION' else '', actor=entry['actor_name'])
            continue
        if kind in REPORT_KINDS:
            event(entry['id'], entry['business_date'], priced_entries[entry['id']]['data'], kind,
                  original_id=body.get('subcontract_receipt_id') if kind == 'SUB_REWORK' else body.get('original_id', ''),
                  actor=entry['actor_name'])
        elif kind == 'CORRECTION':
            procurement_receipt_id = body.get('procurement_original_receipt_id')
            if procurement_receipt_id:
                evidence = legacy_receipts.get(procurement_receipt_id, {})
                event(entry['id'], entry['business_date'], {**body,
                    'receipt_supplier_id': evidence.get('receipt_supplier_id', ''),
                    **{field: evidence.get(field, body.get(field, '')) for field in ('source_no', 'lot', 'roll_no', 'receipt_note')},
                    'procurement_receipt': evidence.get('procurement_receipt', {})}, 'RECEIPT', -1,
                    original_id=procurement_receipt_id, actor=entry['actor_name'])
                continue
            original = priced_entries.get(body['original_id'])
            if original and original['kind'] in REPORT_KINDS:
                event(entry['id'], entry['business_date'], original['data'], original['kind'], -1,
                      original_id=original['id'], actor=entry['actor_name'])
        # Requests, transfers, metadata and unused printed documents are not actual handovers.

    parties = {row['party_key']: dict(key=row['party_key'], name=row['party_name'], direction=row['direction'])
               for row in events if not direction or row['direction'] == direction}
    available_units = sorted({row['unit'] for row in events if not direction or row['direction'] == direction})
    search_fields = ('item_code', 'item_name', 'party_name', 'recorded_party', 'source_no', 'id', 'original_id',
                     'subcontract_order_id', 'kind_label', 'lot', 'roll_no', 'receipt_note', 'receipt_reference')
    details = [row for row in events if (not direction or row['direction'] == direction)
               and (not channel or row['channel'] == channel) and (not party_key or row['party_key'] == party_key)
               and (not source or row['registration_source'] == source)
               and (not unit or row['unit'] == unit)
               and (not search or any(search.casefold() in row[field].casefold() for field in search_fields))]
    if details_only:
        return {'details': sorted(details, key=lambda row: (row['date'], row['id']), reverse=date_order == 'DESC')}
    groups, units = {}, {}

    def add(total, row):
        quantity = Decimal(row['quantity'])
        if row['kind'] in INBOUND:
            if row['kind'] == 'SUB_REWORK':
                total['subcontract_reworked'] -= quantity
            elif row['kind'] == 'SUPPLIER_RETURN':
                total['supplier_returned'] -= quantity
            else:
                total['receipt_reversed' if row['correction'] else 'received'] += -quantity if row['correction'] else quantity
            total['net_received'] += quantity
            total[row['channel'].lower() + '_received'] += quantity
            total['stock_change'] += quantity
        elif row['kind'] == 'ISSUE':
            total['issue_reversed' if row['correction'] else 'issued'] += -quantity if row['correction'] else quantity
            total['net_issued'] += quantity
            total['net_outbound'] += quantity
            total[row['channel'].lower() + '_outbound'] += quantity
            total['stock_change'] -= quantity
        else:
            total['subcontract_raw_returned' if row['subcontract_stage'] == 'RAW_RETURN' else 'returned'] += quantity
            total['net_outbound'] -= quantity
            total[row['channel'].lower() + '_outbound'] -= quantity
            total['stock_change'] += quantity

    for row in details:
        key = (row['direction'], row['party_key'], row['item_code'], row['unit'])
        group = groups.setdefault(key, {**{k: row[k] for k in
            ('direction', 'party_key', 'party_name', 'item_code', 'item_name', 'unit')},
            **dict.fromkeys(FIELDS, Decimal(0)), 'document_ids': set()})
        add(group, row)
        group['document_ids'].add(row['original_id'] if row['correction'] else row['id'])
        total = units.setdefault(row['unit'], {'unit': row['unit'], **dict.fromkeys(FIELDS, Decimal(0))})
        add(total, row)
    summary = [{**{k: str(v) if isinstance(v, Decimal) else v for k, v in group.items() if k != 'document_ids'},
                'document_count': len(group['document_ids'])} for group in groups.values()]
    totals = [{k: str(v) if isinstance(v, Decimal) else v for k, v in group.items()} for group in units.values()]
    result = dict(month=month, direction=direction, channel=channel, source=source, party_key=party_key,
        search=search, unit=unit, date_order=date_order, units=available_units,
        parties=sorted(parties.values(), key=lambda r: (r['direction'], r['name'], r['key'])),
        details=sorted(details, key=lambda r: (r['date'], r['id']), reverse=date_order == 'DESC'),
        summary=sorted(summary, key=lambda r: (r['direction'], r['party_name'], r['item_code'], r['unit'])),
        totals=sorted(totals, key=lambda r: r['unit']), cutting_interface='PENDING', cutting_actuals_included=True, live=True,
        closed=month in periods.locked, amounts_calculated=False,
        basis=('按实际收发日期' if business_range else '按归属账期') + '、往来方、物料和原单位分别核对。委外退厂返工冲减加工厂净实收，普通委外原料退回冲减加工厂净发料，切账在外原料退回计入加工厂净实收。期初和盘点差异单列在库存台账。')
    result['version'] = digest(result)
    return result


def export_xlsx(result):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    pages = [
        ('收发数量汇总', result['summary'], [('direction', '方向'), ('party_name', '往来方'),
            ('item_code', '物料编码'), ('item_name', '名称'), ('unit', '单位'), ('document_count', '凭证数')]),
        ('收发原单明细', result['details'], [('date', '实际收发日期'), ('direction', '方向'), ('party_name', '归属方'),
            ('recorded_party', '原单往来方'), ('identity_basis', '分组依据'), ('channel_label', '登记来源'),
            ('origin', '来源'), ('source_no', '原单号'), ('source_line', '明细号'), ('id', '库存凭证'),
            ('original_id', '关联原凭证'), ('kind', '业务'), ('correction', '是否冲销'),
            ('item_code', '物料编码'), ('item_name', '名称'), ('quantity', '数量（按业务正负记载）'), ('unit', '单位'),
            ('unit_price', '参考单价'), ('price_unit', '计价单位'), ('currency', '币种'), ('amount', '原入库单金额'), ('price_note', '价格依据'),
            ('lot', '缸号'), ('roll_no', '卷号'), ('receipt_reference', '关联入库单号'), ('receipt_note', '收料备注')]),
    ]
    labels = dict(received='实收', receipt_reversed='收料冲销', supplier_returned='退给供应商', net_received='净实收', issued='实发',
        issue_reversed='发料冲销', returned='车间退料', net_issued='实发减冲销', net_outbound='净发料（扣除退料）',
        stock_change='本月收发净增减（不含期初、盘点）', manual_received='采购 / 手工净实收', scan_received='单据交接净实收',
        manual_outbound='直接出库及裁床领料净发料', scan_outbound='单据交接净发料',
        subcontract_reworked='委外退厂返工', subcontract_raw_returned='委外原料退回')
    origins = {'MANUAL': '手工登记', 'PROCUREMENT_RECEIVING': '采购收料', 'MATERIAL_HANDOVER': '单据交接',
               CUTTING_SOURCE: '裁床领料', 'FABRIC_SUBCONTRACT': '委外加工'}
    numeric = {*FIELDS, 'quantity', 'document_count'}
    identifiers = {'item_code', 'source_no', 'source_line', 'id', 'original_id', 'lot', 'roll_no', 'receipt_reference'}
    for title, rows, columns in pages:
        if title == '收发数量汇总':
            columns += [(field, labels[field]) for field in FIELDS]
            columns.append(('party_type', '往来方类型'))
        has_purchase_price = title == '收发原单明细' and any(row.get('purchase_price') for row in rows)
        sheet = book.create_sheet(title)
        sheet.append([result['month'], '已锁月' if result.get('closed') else '实时数量核对；参考价格不计算应付金额', result['version']])
        has_policy = title == '收发原单明细' and any(row.get('supplier_return_policy') for row in rows)
        has_period = title == '收发原单明细' and any('accounting_month' in row for row in rows)
        sheet.append([label for _, label in columns] + (['追货表采购参考单价'] if has_purchase_price else [])
                     + (['退货处理方式'] if has_policy else [])
                     + (['归属账期'] if has_period else [])
                     + (['净实收', '净发料'] if title == '收发原单明细' else []))
        for row_no, row in enumerate(rows, start=3):
            display = {**row, 'direction': {'IN': '收料', 'OUT': '发料'}[row['direction']],
                       'origin': origins.get(row.get('origin'), '其他来源'), 'kind': row.get('kind_label') or KINDS.get(row.get('kind'), '其他业务'),
                       'correction': '是' if row.get('correction') else '否',
                       'unit_price': excel_reference_price(row.get('unit_price', ''))}
            if title == '收发数量汇总':
                display['party_type'] = ('加工厂' if row.get('party_key', '').startswith('processor-')
                                         else '供应商' if row['direction'] == 'IN' else '领用方')
            values = [display.get(key, '') for key, _ in columns]
            if has_purchase_price:
                reference = row.get('purchase_price')
                label = ''
                if reference:
                    price = excel_reference_price(reference['unit_price'])
                    label = '待补价' if price is None else f"{price} 元／{reference['price_unit']}"
                values.append(label)
            if has_policy:
                values.append(RETURN_POLICIES.get(row.get('supplier_return_policy'), ''))
            if has_period:
                values.append(row.get('accounting_month', ''))
            if title == '收发原单明细':
                received = row['quantity'] if row['direction'] == 'IN' else '0'
                outbound = row['quantity'] if row['direction'] == 'OUT' else '0'
                if row['kind'] == 'RETURN':
                    outbound = str(-Decimal(outbound))
                values.extend([received, outbound])
            sheet.append(values)
            for index in range(1, len(values) + 1):
                cell = sheet.cell(row_no, index)
                key = columns[index - 1][0] if index <= len(columns) else None
                if key in numeric or (title == '收发原单明细' and index > len(values) - 2):
                    # Write the validated decimal text as an OOXML number.
                    # Passing Decimal to openpyxl would serialize via float.
                    cell.data_type = 'n'
                else:
                    cell.data_type = 's'
                    if key in identifiers:
                        cell.number_format = '@'
        sheet.freeze_panes = 'A3'
        sheet.auto_filter.ref = f'A2:{get_column_letter(sheet.max_column)}{sheet.max_row}'
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for index in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(index)].width = 22
    output = BytesIO()
    book.save(output)
    return output.getvalue()
