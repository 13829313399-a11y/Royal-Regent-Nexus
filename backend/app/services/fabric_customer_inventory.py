"""Customer attribution and valuation from frozen fabric warehouse stock facts."""
from collections import defaultdict
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, localcontext
from io import BytesIO
import json

from sqlalchemy import select

from app.models.fabric_procurement import FabricProcurementLine
from app.models.fabric_receiving import FabricReceipt
from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh
from app.services.fabric_procurement_parser import number
from app.services.fabric_receipt_pricing import line_shares


UNASSIGNED = '未注明客户'
CURRENCIES = {'CNY', 'HKD', 'USD', 'EUR'}
QUANTITIES = ('quantity', 'unpriced_quantity', 'conversion_quantity')
STATUS = {'VALUED': '已核价', 'UNPRICED': '待核价', 'CONVERSION': '待换算'}
CENT = Decimal('0.01')


def suggestions(db, search=''):
    wh.ensure_schema(db)
    names = set()
    for model in (FabricProcurementLine, FabricReceipt, WarehouseOperation):
        query = select(model.payload_json).where(model.factory_id == wh.FACTORY)
        if model is WarehouseOperation:
            query = query.where(model.warehouse == 'fabric', model.kind.in_(
                ('RECEIPT', 'OPENING', wh.MANUAL_RECEIPT_KIND, wh.RECEIPT_METADATA_KIND, 'SUB_ORDER')))
        for payload in db.scalars(query.where(model.payload_json.contains('"customer_name"'))):
            facts = json.loads(payload)
            if facts.get('customer_name'):
                names.add(facts['customer_name'])
            for change in facts.get('changes', ()) if model is WarehouseOperation else ():
                if change['field'] == 'customer_name' and change['after']:
                    names.add(change['after'])
    needle = search.strip().casefold()
    return sorted((name for name in names if needle in name.casefold()), key=str.casefold)[:60]


def cost_basis(batch, root):
    if cost := batch.get('processing_cost'):
        return dict(unit_price=cost['unit_price'], price_unit=batch['unit'], currency=cost['currency'],
                    price_basis='委外实际原料与加工费')
    return batch.get('valuation_override') or root.get('receipt_origin', {}).get('pricing') or root.get('pricing', {})


def cost_position(pricing, unit, quantity, segments):
    price = number(pricing.get('unit_price'))
    price_unit = pricing.get('price_unit') or ''
    currency = pricing.get('currency') or ''
    priced_quantity = Decimal(segments['priced_quantity']) if segments else quantity
    if (segments and not priced_quantity) or price == 0:
        return 'VALUED', Decimal(0), Decimal('0.00'), priced_quantity, currency, price_unit
    if price is None or price < 0:
        return 'UNPRICED', None, None, priced_quantity, currency, price_unit
    if price_unit != unit:
        return 'CONVERSION', price, None, priced_quantity, currency, price_unit
    if currency not in CURRENCIES:
        return 'UNPRICED', price, None, priced_quantity, currency, price_unit
    return 'VALUED', price, priced_quantity * price, priced_quantity, currency, price_unit


def valuation_group(batch):
    attribution = batch.get('subcontract_attribution') or {}
    return attribution.get('valuation_origin') or batch.get('receipt_stock_key') or batch['original_batch_id']


def stock_row(batch, root, catalog, *, exact=False):
    origin = root.get('receipt_origin', {})
    pricing, unit = cost_basis(batch, root), batch['unit']
    quantity = Decimal(batch['quantity'])
    segments = batch.get('valuation_segments')
    status, price, amount, priced_quantity, currency, price_unit = cost_position(pricing, unit, quantity, segments)
    if amount is not None and not exact:
        amount = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    snapshot = batch.get('location_snapshot') or {}
    place = catalog.get(batch.get('location_id')) or snapshot
    location = place.get('label') or batch['location']
    return dict(id=batch['id'], original_batch_id=batch['original_batch_id'], item_code=batch['item_code'], item_name=batch['item_name'],
        customer_name=batch.get('customer_name', ''), unit=unit, currency=currency, quantity=batch['quantity'],
        unit_price=wh.text(price) if price is not None else None, price_unit=price_unit,
        amount=wh.text(amount) if amount is not None else None, status=status,
        unpriced_quantity=batch['quantity'] if status == 'UNPRICED' else '0',
        conversion_quantity=batch['quantity'] if status == 'CONVERSION' else '0',
        source_no=origin.get('delivery_reference') or root['source_no'], source_document=root['source_document'],
        priced_quantity=wh.text(priced_quantity), free_quantity=wh.text(quantity - priced_quantity),
        memo_unit_price=pricing.get('memo_unit_price') or (pricing.get('unit_price', '') if segments and priced_quantity < quantity else ''),
        memo_currency=pricing.get('memo_currency') or pricing.get('currency', ''), memo_price_unit=pricing.get('memo_price_unit') or pricing.get('price_unit', ''),
        accounting_month=batch.get('accounting_month') or root['received_on'][:7],
        price_basis=pricing.get('price_basis') or pricing.get('price_note') or ('原入库凭据单价' if price is not None else ''),
        receipt_date=root['received_on'], warehouse=place.get('warehouse') or '', location=location,
        location_key=batch.get('location_id') or 'legacy:' + location)


def stock_rows(batch, root, catalog):
    ordinary = stock_row(batch, root, catalog, exact=True)
    ordinary['_valuation_origin'] = valuation_group(batch)
    attribution = batch.get('subcontract_attribution')
    if not attribution:
        # A scanned split has its own operation as its receipt record and shares a line valuation key.
        if root.get('receipt_record_id') == root['id'] and root.get('receipt_stock_key') != root['id']:
            ordinary['_scan_line'] = True
        return [ordinary]
    rows = []
    from app.services.fabric_subcontract_attribution import share_owner
    from app.services.fabric_processing_cost import valued_shares
    for index, share in enumerate(valued_shares(batch)):
        amounts = sorted(share['amounts'].items()) or [('', None)]
        unit = batch['unit']
        for position, (currency, amount) in enumerate(amounts):
            qty = share['quantity'] if position == 0 else '0'
            basis = '委外实际原料与加工费' if batch.get('processing_cost') else '原实发计价成本分摊'
            note = basis if position == 0 else f'原币成本，数量归入 {amounts[0][0]} 组'
            valued = not share['unpriced']
            unit_price = (wh.text(Decimal(amount) / Decimal(qty))
                          if valued and amount is not None and len(amounts) == 1 else None)
            rows.append({**ordinary, 'id': f"{batch['id']}:{index}:{currency}", 'batch_id': batch['id'],
                         '_valuation_origin': attribution.get('valuation_origin', batch['original_batch_id']),
                         'customer_name': '共用' if batch.get('shared_ownership') else share_owner(share),
                         'currency': currency, 'quantity': qty,
                         'unit_price': unit_price, 'price_unit': unit, 'price_basis': note,
                         'amount': amount, 'status': 'VALUED' if valued else 'UNPRICED',
                         'unpriced_quantity': '0' if valued else qty, 'conversion_quantity': '0'})
    return rows


def allocate_cents(amounts, target=None):
    if not amounts:
        return {}
    if target is None:
        target = sum(amounts.values()).quantize(CENT, rounding=ROUND_HALF_UP)
    if len(amounts) == 1:
        return {next(iter(amounts)): target}
    assigned = {key: value.quantize(CENT, rounding=ROUND_DOWN) for key, value in amounts.items()}
    remainder = int((target - sum(assigned.values())) / CENT)
    ranked = sorted(assigned, key=lambda key: (assigned[key] - amounts[key], key))
    for key in ranked[:remainder]:
        assigned[key] += CENT
    return assigned


def round_attributed_amounts(rows):
    # Round the voucher or original attribution once. Allocate its cents to
    # customers, then bins, so physical splits and transfers preserve the total.
    pools = defaultdict(lambda: defaultdict(list))
    scan_lines = set()
    for row in rows:
        if row.pop('_scan_line', False):
            scan_lines.add(row.get('_valuation_origin'))
        origin = row.pop('_valuation_origin', None)
        if row['amount'] is not None and origin:
            pools[origin, row['currency']][row['customer_name'] or UNASSIGNED].append(row)
    for (origin, _), owners in pools.items():
        if origin in scan_lines and len(owners) == 1:
            items = next(iter(owners.values()))
            shares = line_shares(Decimal(row['amount']) for row in items)
            for row, share in zip(items, shares, strict=True):
                row['amount'] = wh.text(share)
            continue
        quotas = allocate_cents({owner: sum(Decimal(row['amount']) for row in items) for owner, items in owners.items()})
        for owner, items in owners.items():
            portions = allocate_cents({row['id']: Decimal(row['amount']) for row in items}, quotas[owner])
            for row in items:
                row['amount'] = wh.text(portions[row['id']])


def sums(rows):
    return {key: wh.text(sum((Decimal(row[key]) for row in rows), Decimal(0))) for key in QUANTITIES}


def total_amount(rows):
    prices = [Decimal(row['amount']) for row in rows if row['amount'] is not None]
    return wh.text(sum(prices, Decimal('0.00'))) if prices else None


def by_unit(rows):
    units = defaultdict(list)
    for row in rows:
        units[row['unit']].append(row)
    return [dict(unit=unit, **sums(unit_rows)) for unit, unit_rows in sorted(units.items())]


def report(db, *, through=None, customer=None, search='', warehouse='', location_key='', currency=None):
    wh.ensure_schema(db)
    stock, _ = wh.projection(db, 'fabric', through=through)
    # Historical reports retain the recorded bin names. Current totals use the same catalog as the ledger.
    catalog = {} if through else {place['id']: place for place in wh.locations.catalog(db, 'fabric')}
    with localcontext() as context:
        context.prec = 56
        rows = [row for batch in stock.values() if Decimal(batch['quantity']) > 0
                for row in stock_rows(batch, stock[batch.get('order_root_batch_id') or batch['original_batch_id']], catalog)]
        round_attributed_amounts(rows)
        rows.sort(key=lambda row: (row['customer_name'].casefold(), row['currency'], row['item_code'], row['unit'], row['location'], row['id']))
        filters = dict(through=through or '', customer=customer, search=search.strip(), warehouse=warehouse,
                       location_key=location_key, currency=currency)
        needle = search.strip().casefold()
        picked = [row for row in rows if (customer is None or customer == row['customer_name'])
                  and (currency is None or currency == row['currency']) and (not warehouse or warehouse == row['warehouse'])
                  and (not location_key or location_key == row['location_key'])
                  and (not needle or any(needle in row[key].casefold() for key in ('item_code', 'item_name')))]
        customers = defaultdict(list)
        for row in picked:
            customers[row['customer_name'], row['currency']].append(row)
        groups = []
        for (name, code), group in customers.items():
            items = defaultdict(list)
            for row in group:
                items[row['item_code'], row['unit']].append(row)
            groups.append(dict(customer_name=name, currency=code, batch_count=len({row.get('batch_id', row['id']) for row in group}),
                amount=total_amount(group), units=by_unit(group),
                items=[dict(item_code=item, item_name=parts[0]['item_name'], unit=unit, **sums(parts),
                            amount=total_amount(parts), batches=parts) for (item, unit), parts in items.items()]))
        places = {row['location_key']: dict(key=row['location_key'], label=row['location'], warehouse=row['warehouse']) for row in rows}
        return dict(filters=filters, version=wh.digest([filters, picked]), groups=groups,
            batch_count=len({row.get('batch_id', row['id']) for row in picked}), units=by_unit(picked),
            options=dict(customers=sorted({row['customer_name'] for row in rows}, key=str.casefold),
                currencies=sorted({row['currency'] for row in rows}), warehouses=sorted({row['warehouse'] for row in rows if row['warehouse']}),
                locations=sorted(places.values(), key=lambda place: (place['warehouse'], place['label'], place['key']))))


def export_xlsx(result):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary = workbook.active
    summary.title = '客户金额'
    items = workbook.create_sheet('客户物料')
    batches = workbook.create_sheet('在库批次')
    for sheet in workbook:
        sheet.append(['库存截止', result['filters']['through'] or '实时结余'])
    summary.append(['客户名称', '币种', '已核价库存金额', '在库批次数'])
    items.append(['客户名称', '币种', '物料编码', '物料名称', '库存单位', '结余数量', '缺价结余数量', '单位待换算数量', '已核价库存金额'])
    batches.append(['客户名称', '币种', '物料编码', '物料名称', '库存单位', '结余数量', '缺价结余数量', '单位待换算数量',
        '已核价库存金额', '价格状态', '库存批次', '仓库', '仓位', '原入库单号', '原入库凭证', '原入库日期', '原批次单价', '计价单位', '单价依据'])

    def cells(sheet, values, *, numeric=(), text_ids=()):
        row_no = sheet.max_row + 1
        for col, value in enumerate(values, 1):
            if value is None:
                continue
            cell = sheet.cell(row_no, col, value)
            if col in numeric:
                cell.data_type = 'f' if str(value).startswith('=') else 'n'
            else:
                cell.data_type = 's'
                if col in text_ids:
                    cell.number_format = '@'

    def sum_range(sheet, col, start, end):
        return f"=SUM('{sheet.title}'!{col}{start}:{col}{end})"

    for group in result['groups']:
        name, currency = group['customer_name'] or UNASSIGNED, group['currency'] or '币种未标明'
        first_item = items.max_row + 1
        for item in group['items']:
            first_batch = batches.max_row + 1
            for row in item['batches']:
                cells(batches, [name, currency, row['item_code'], row['item_name'], row['unit'], row['quantity'],
                    row['unpriced_quantity'], row['conversion_quantity'], row['amount'], STATUS[row['status']], row['id'],
                    row['warehouse'], row['location'], row['source_no'], row['source_document'], row['receipt_date'],
                    row['unit_price'], row['price_unit'], row['price_basis']], numeric=(6, 7, 8, 9, 17), text_ids=(3, 11, 14, 15))
            formulas = [sum_range(batches, col, first_batch, batches.max_row) for col in 'FGHI']
            if item['amount'] is None:
                formulas[-1] = None
            cells(items, [name, currency, item['item_code'], item['item_name'], item['unit'], *formulas],
                  numeric=(6, 7, 8, 9), text_ids=(3,))
        amount = sum_range(items, 'I', first_item, items.max_row) if group['amount'] is not None else None
        cells(summary, [name, currency, amount, group['batch_count']], numeric=(3, 4))

    for sheet, amount_column in ((summary, 3), (items, 9), (batches, 9)):
        sheet.freeze_panes = 'C3'
        sheet.auto_filter.ref = f'A2:{get_column_letter(sheet.max_column)}{sheet.max_row}'
        for cell in sheet[2]:
            cell.fill = PatternFill(fill_type='solid', fgColor='E5F4F0')
            cell.font = Font(bold=True, color='164E45')
            sheet.column_dimensions[cell.column_letter].width = 26 if cell.column in (1, 4) else 19
        for row in range(3, sheet.max_row + 1):
            sheet.cell(row, amount_column).number_format = '#,##0.00'
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
