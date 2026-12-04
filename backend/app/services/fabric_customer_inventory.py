"""Customer attribution and valuation from frozen fabric warehouse stock facts."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from io import BytesIO
import json

from sqlalchemy import select

from app.models.fabric_procurement import FabricProcurementLine
from app.models.fabric_receiving import FabricReceipt
from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh
from app.services.fabric_procurement_parser import number


UNASSIGNED = '未注明客户'
CURRENCIES = {'CNY', 'HKD', 'USD', 'EUR'}
QUANTITIES = ('quantity', 'unpriced_quantity', 'conversion_quantity')
STATUS = {'VALUED': '已核价', 'UNPRICED': '待核价', 'CONVERSION': '待换算'}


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


def stock_row(batch, root, catalog):
    origin = root.get('receipt_origin', {})
    pricing = origin.get('pricing') or root.get('pricing', {})
    price, unit = number(pricing.get('unit_price')), batch['unit']
    price_unit = pricing.get('price_unit') or ''
    currency = pricing.get('currency') or ''
    quantity = Decimal(batch['quantity'])
    amount = None
    if price is None or price < 0:
        status = 'UNPRICED'
        price = None
    elif price_unit != unit:
        status = 'CONVERSION'
    elif currency not in CURRENCIES:
        status = 'UNPRICED'
    else:
        status = 'VALUED'
        amount = (quantity * price).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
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
        price_basis=pricing.get('price_basis') or pricing.get('price_note') or ('原入库凭据单价' if price is not None else ''),
        receipt_date=root['received_on'], warehouse=place.get('warehouse') or '', location=location,
        location_key=batch.get('location_id') or 'legacy:' + location)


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
        rows = [stock_row(batch, stock[batch.get('order_root_batch_id') or batch['original_batch_id']], catalog)
                for batch in stock.values() if Decimal(batch['quantity']) > 0]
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
            groups.append(dict(customer_name=name, currency=code, batch_count=len(group), amount=total_amount(group), units=by_unit(group),
                items=[dict(item_code=item, item_name=parts[0]['item_name'], unit=unit, **sums(parts),
                            amount=total_amount(parts), batches=parts) for (item, unit), parts in items.items()]))
        places = {row['location_key']: dict(key=row['location_key'], label=row['location'], warehouse=row['warehouse']) for row in rows}
        return dict(filters=filters, version=wh.digest([filters, picked]), groups=groups, batch_count=len(picked), units=by_unit(picked),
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
