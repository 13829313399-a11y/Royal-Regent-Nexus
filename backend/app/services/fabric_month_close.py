"""Month-end views and workbook suite from the warehouse's original vouchers."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlencode
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ERROR_CODES
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select

from app.models.fabric_receiving import FabricReceipt

from app.services import fabric_month_journal as books
from app.services import fabric_periods, fabric_quantity_monthly as quantities
from app.services.fabric_procurement_parser import digest
from app.services.warehouse_operations import ensure_schema, text

FOLDER = '/modules/pmc-warehouse/fabric-warehouse/'
DETAIL_FIELDS = ('date', 'accounting_month', 'name', 'customer', 'currency', 'quantity', 'unit', 'amount', 'loss_amount', 'reference_amount', 'source_no')
DETAIL_LABELS = ('实际收发日期', '归属账期', '业务', '客户', '原币', '数量', '单位', '记账金额', '其中委外损耗', '备注参考价值', '依据')
SUMMARY_LABELS = ('客户', '原币', '上月结存', '本月净入库', '本月出库', '本月调整', '本月结存', '恒等校验', '分位尾差',
                  *(f'{code} {label}' for code in fabric_periods.REPORT_RATES
                    for label in ('上月结存', '本月净入库', '本月出库', '本月调整', '本月结存', '折算尾差')))


def dates(month, start=None, end=None):
    year, number = map(int, month.split('-'))
    start = start or date(year, number, 1)
    end = end or date(year, number, monthrange(year, number)[1])
    if end < start:
        raise HTTPException(422, '供应商明细截止日期不能早于开始日期')
    return start.isoformat(), end.isoformat()


def link(target, identifier, kind=''):
    if target == 'RECEIPT':
        path, query = 'receipts', dict(view='history', receipt=identifier)
    elif target == 'SUBCONTRACT':
        path, query = 'inventory', dict(view='subcontract', subcontract_id=identifier)
    elif target == 'SETUP':
        path, query = 'inventory', (dict(view='stocktake', count=identifier) if kind == 'STOCKTAKE'
                                      else dict(view='opening', opening=identifier))
    elif target == 'ACTIVITY':
        path, query = 'activity', dict(view='all', event=identifier)
    else:
        path, query = 'inventory', dict(view='movements', record=identifier)
    return FOLDER + path + '?' + urlencode({'factory': 'huakang-c', **query})


def with_link(row):
    href = link(row['target'], row['target_id'], row.get('kind', ''))
    if row['target'] == 'SUBCONTRACT':
        href += '&' + urlencode({'subcontract_record': row['id']})
    return {**row, 'href': href}


def pending_replacements(entries, end, supplier):
    reversed_ids = {entry['data'].get('original_id') for entry in entries.values()
                    if entry['kind'] == 'CORRECTION' and entry['business_date'] <= end}
    replaced = {}
    for entry in entries.values():
        if entry['kind'] != 'SUPPLIER_REPLACEMENT' or entry['id'] in reversed_ids or entry['business_date'] > end:
            continue
        body = entry['data']
        key = body['original_id']
        replaced[key] = replaced.get(key, Decimal(0)) + Decimal(body['quantity'])
    result = []
    for entry in entries.values():
        body = entry['data']
        if (entry['kind'] != 'SUPPLIER_RETURN' or entry['id'] in reversed_ids or entry['business_date'] > end
                or body.get('supplier_return_policy') == 'NO_REPLACEMENT'
                or (supplier and body['counterparty'] != supplier)):
            continue
        quantity = Decimal(body['quantity'])
        received = replaced.get(entry['id'], Decimal(0))
        if received < quantity:
            result.append(with_link(dict(id=entry['id'], date=entry['business_date'], accounting_month=entry['accounting_month'],
                name=body.get('counterparty', ''), item_code=body['item_code'], item_name=body['item_name'],
                quantity=text(quantity), replaced=text(received), pending=text(quantity-received), unit=body['unit'],
                source_no=body.get('source_no', ''), **fabric_periods.voucher_link(entry))))
    return sorted(result, key=lambda row: (row['date'], row['id']), reverse=True)


def supplier_rows(db, month, period, projection, start, end):
    _, entries = projection
    report = quantities.report(db, month, direction='IN', business_range=(start, end), periods=period,
                               projection=projection, details_only=True)
    rows = []
    for row in report['details']:
        if (row['kind'] not in {'RECEIPT', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT'}
                or row['subcontract_stage'] or row['source_type'] == 'CUSTOMER'):
            continue
        entry = entries.get(row['id'])
        voucher = (fabric_periods.voucher_link(entry) if entry else dict(target='RECEIPT', target_id=row['id']))
        label = books.LABELS[row['kind']]
        if row['correction']:
            label = '冲销 · ' + label
        rows.append(with_link({**row, **voucher, 'kind_label': label, 'party_name': row['recorded_party']}))
    return rows


def offset_page(rows, page, size):
    return dict(total=len(rows), records=rows[(page - 1) * size:page * size])


def receipt_changes(db, entries, changed):
    """Use the same corrected delivery number as receiving history, never the internal repost key."""
    if not changed:
        return []
    from app.services.fabric_receipt_corrections import display_reference
    from app.services.fabric_receipt_metadata import ReceiptMetadata
    headers = ReceiptMetadata(row for row in entries.values() if row['kind'] == 'FABRIC_RECEIPT_METADATA').headers
    ids = list(changed)
    result = []
    for start in range(0, len(ids), 500):
        for receipt in db.execute(select(FabricReceipt.id, FabricReceipt.delivery_reference, FabricReceipt.payload_json)
                                  .where(FabricReceipt.factory_id == fabric_periods.FACTORY,
                                         FabricReceipt.id.in_(ids[start:start + 500]))):
            day, booked = changed[receipt.id]
            reference = headers.get(receipt.id, {}).get('delivery_reference', display_reference(receipt))
            result.append(with_link(dict(id=receipt.id, kind='RECEIPT', date=day, accounting_month=booked,
                                         source_no=reference, original_id='', target='RECEIPT', target_id=receipt.id)))
    return result


def operation_changes(entries, changed):
    """One link per business voucher. All ledger rows still participate in the lock token."""
    counts = set()
    for entry in changed:
        body, kind = entry['data'], entry['kind']
        if kind == 'RECEIPT' and body.get('manual_receipt_id') in entries:
            continue
        if kind == 'OPENING' and body.get('import_id') in entries:
            continue
        if kind == 'SUB_ACTION' and body.get('stock_id') in entries:
            continue
        if kind == 'STOCKTAKE' and body.get('stocktake_id'):
            if body['stocktake_id'] in counts:
                continue
            counts.add(body['stocktake_id'])
        # A metadata correction can refer to an opening, replacement, or subcontract batch.
        anchor = entries.get(body.get('receipt_id'), entry) if kind == 'FABRIC_RECEIPT_METADATA' else entry
        target = with_link(dict(id=anchor['id'], kind=anchor['kind'], **fabric_periods.voucher_link(anchor)))
        yield dict(id=entry['id'], kind=kind, date=entry['business_date'], accounting_month=entry['accounting_month'],
                   source_no=body.get('source_no') or body.get('delivery_reference') or body.get('voucher') or '',
                   original_id=body.get('original_id') or '', href=target['href'])


def lock_review(db, periods, current, stock, entries, summary, warehouse, gaps, *, since=None):
    """Bind the full period and its opening history, independently of tab, filter and page."""
    month = current['month']
    # Purchase receipts and warehouse movements are separate append-only ledgers.
    # Include identities even for unpriced, zero-value or mutually offsetting postings.
    receipts = []
    # Warehouse movements have a sequence. Procurement receipts are appended under
    # the same factory lock but can share a timestamp and have backdated business dates.
    changed_receipts, changed_operations = {}, []
    previous_ids = set(since.receipt_ids) if since else set()
    receipt_at, receipt_ids = '', []
    for identifier, day, signature, timestamp in db.execute(select(
            FabricReceipt.id, FabricReceipt.receipt_date, FabricReceipt.request_hash,
            FabricReceipt.occurred_at
    ).where(FabricReceipt.factory_id == fabric_periods.FACTORY, FabricReceipt.receipt_date < fabric_periods.next_month(month))):
        if timestamp > receipt_at:
            receipt_at, receipt_ids = timestamp, []
        if timestamp == receipt_at:
            receipt_ids.append(identifier)
        booked = periods.date_month(day, 'RECEIPT')
        if booked <= month:
            receipts.append((identifier, booked, signature))
            if since and (timestamp > since.receipt_at or
                          (timestamp == since.receipt_at and identifier not in previous_ids)):
                changed_receipts[identifier] = (day, booked)
    operations = []
    inbound = sum(booked == month for _, booked, _ in receipts)
    outbound = 0
    for entry in entries.values():
        kind = entry['kind']
        if kind not in fabric_periods.TRACKED:
            continue
        booked = entry['accounting_month']
        if booked > month:
            # A later reversal, repricing or correction can also affect an earlier original.
            if not fabric_periods.changes_origin(entry) or not any(m <= month for m in fabric_periods.links(entry, stock, entries)):
                continue
        operations.append((entry['id'], entry['sequence'], kind, booked))
        if since and entry['sequence'] > since.sequence:
            changed_operations.append(entry)
        if booked == month:
            inbound += kind == 'RECEIPT'
            outbound += kind == 'ISSUE'
    # Compact replay can omit a customer whose postings net to zero in every column.
    balances = [row for row in summary if any(Decimal(row[key]) for key in books.TOTAL_FIELDS)]
    token = digest(['fabric-month-lock-v2', fabric_periods.FACTORY, current, sorted(receipts), sorted(operations), balances, gaps])
    position = dict(sequence=max((row['sequence'] for row in entries.values()), default=0),
                    receipt_at=receipt_at, receipt_ids=sorted(receipt_ids))
    review = dict(token=token, inbound=inbound, outbound=outbound, position=position,
                  closing_cents={row['currency']: str(int(Decimal(row['closing']) * 100)) for row in warehouse})
    if since:
        review['vouchers'] = receipt_changes(db, entries, changed_receipts)
        review['vouchers'].extend(operation_changes(entries, changed_operations))
    return review


def read(db, month, *, view='summary', customer=None, currency=None, supplier='', start=None, end=None,
         page=1, size=50, can_manage=False, export=False, since=None):
    ensure_schema(db)
    begin, finish = dates(month, start, end)
    periods = fabric_periods.load(db)
    current = periods.view(month)
    from app.services.fabric_dashboard import budget_ready, latest_budget
    if (not export or can_manage) and month not in periods.settings and (periods.available or budget_ready(db)) and (old := latest_budget(db, month)):
        current.update(budget_amount=old.amount, budget_currency=old.currency)
    data = dict(period=current, from_date=begin, to_date=finish, can_manage=can_manage and periods.available)
    from app.services import warehouse_operations as wh
    reviewing = data['can_manage'] and not current['locked']
    if view == 'history':
        data['history'] = [{**item, 'affected': [with_link(row) for row in item['affected']]}
                           for item in reversed(periods.history.get(month, []))]
        if not reviewing:
            data['version'] = digest(data)
            return data
    if view in {'supplier', 'pending'} and not export and not reviewing:
        stock, entries = wh.projection(db, 'fabric', periods=periods)
        result = None
    else:
        result, stock, entries = books.journal(db, month, periods, compact=view not in {'customer', 'status'} and not export)
    if view == 'summary' or export or reviewing:
        summary, warehouse = books.totals_for(result.rows, month, current)
        if not export or reviewing:
            data['pricing_gaps'] = result.pricing_gaps()
        if reviewing:
            data['lock_review'] = lock_review(db, periods, current, stock, entries, summary, warehouse,
                                              data['pricing_gaps'], since=since)
        if view == 'summary' or export:
            data.update(summary=summary, warehouse=warehouse, source_count=result.visited)
    if view == 'customer' or export:
        grouped = [with_link({**row, 'field': 'opening' if row['accounting_month'] < month else row['field'],
                    'amount': text(books.cent(-row['amount'] if row['accounting_month'] < month and row['field'] == 'outbound' else row['amount']))})
                   for row in result.rows if (customer is None or row['customer'] == customer)
                   and (currency is None or row['currency'] == currency)]
        grouped.sort(key=lambda row: (row['date'], row['id']), reverse=True)
        data['details'] = grouped if export else offset_page(grouped, page, size)
    if view == 'status' or export:
        statuses = [with_link(row) for row in reversed(result.status)]
        data['status'] = statuses if export else offset_page(statuses, page, size)
    if view in {'supplier', 'pending'} or export:
        data['selected_supplier'] = supplier
        rows = supplier_rows(db, month, periods, (stock, entries), begin, finish)
        due = pending_replacements(entries, finish, '')
        data['suppliers'] = sorted({row['party_name'] for row in rows} | {row['name'] for row in due})
        if supplier:
            rows = [row for row in rows if row['party_name'] == supplier]
            due = [row for row in due if row['name'] == supplier]
        if view == 'supplier' or export:
            data['supplier'] = rows if export else offset_page(rows, page, size)
        if view == 'pending' or export:
            data['pending'] = due if export else offset_page(due, page, size)
    data['version'] = digest([current, begin, finish, data.get('summary'), data.get('warehouse')])
    return data


def sheet(book, title, headers, rows, *, numeric=(), origin=''):
    page = book.create_sheet(title)
    page.freeze_panes = 'C2'
    from openpyxl.utils import get_column_letter
    for key in range(1, len(headers) + 1):
        page.column_dimensions[get_column_letter(key)].width = 22
    header_cells = []
    for name in headers:
        cell = WriteOnlyCell(page, value=name)
        cell.font = Font(color='FFFFFF', bold=True)
        cell.fill = PatternFill('solid', fgColor='20544A')
        header_cells.append(cell)
    page.append(header_cells)
    length = 1
    for values, url in rows:
        cells = []
        for index, value in enumerate(values):
            if index in numeric and value not in (None, ''):
                cell = WriteOnlyCell(page, value=value)
                cell.data_type = 'n'
                cell.number_format = '#,##0.00####'
                cells.append(cell)
            elif isinstance(value, str) and (value.startswith('=') or value in ERROR_CODES):
                cell = WriteOnlyCell(page, value=value)
                cell.data_type = 's'
                cells.append(cell)
            else:
                cells.append(value)
        if url and not origin:
            # A portable reference, never a local file link or an untrusted request host.
            cells.append(url)
        elif url:
            cell = WriteOnlyCell(page, value='打开原凭证')
            cell.hyperlink = origin + url
            cell.style = 'Hyperlink'
            cells.append(cell)
        page.append(cells)
        length += 1
    page.auto_filter.ref = f'A1:{get_column_letter(len(headers))}{length}'
    return page


def xlsx(book):
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def columns(rows, *keys, return_to=''):
    return (([row.get(key, '') for key in keys], add_return(row['href'], return_to)) for row in rows)


def add_return(href, return_to):
    return href + '&' + urlencode({'month_return': return_to}) if return_to else href


def export_pack(data, origin, include_pending):
    month = data['period']['month']
    base = FOLDER + 'closing?'
    main = {'factory': 'huakang-c', 'view': 'records', 'month': month}
    detail_return = base + urlencode({**main, 'close_tab': 'customer'})
    status_return = base + urlencode({**main, 'close_tab': 'status'})
    supplier_filter = {'from_date': data['from_date'], 'to_date': data['to_date'], 'supplier': data.get('selected_supplier', '')}
    supplier_return = base + urlencode({**main, **supplier_filter, 'close_tab': 'supplier'})
    pending_return = base + urlencode({**main, **supplier_filter, 'close_tab': 'pending'})
    output = BytesIO()
    customers, status, supplier = (Workbook(write_only=True) for _ in range(3))
    summary = [
        ([row['customer'], row['currency'], *(row[field] for field in books.TOTAL_FIELDS), row['check'], row['rounding'],
          *(row.get('translations', {}).get(code, {}).get(field, '') for code in fabric_periods.REPORT_RATES
            for field in (*books.TOTAL_FIELDS, 'rounding'))], '')
        for row in [*data['warehouse'], *data['summary']]
    ]
    sheet(customers, '客户金额', SUMMARY_LABELS, summary, numeric=range(2, len(SUMMARY_LABELS)))
    sheet(customers, '凭证明细', [*DETAIL_LABELS, '原凭证'], columns(data['details'], *DETAIL_FIELDS, return_to=detail_return),
          numeric=(5, 7, 8, 9), origin=origin)
    settings = data['period']
    fields = ['账期', '入库截账日', '出库截账日', '每港币折人民币', '每美元折人民币', '状态']
    values = [month, str(settings['inbound_day']), str(settings['outbound_day']), settings['hkd_to_cny'],
              settings['usd_to_cny'], '已锁月' if settings['locked'] else '未锁月']
    if 'locked_at' in settings:
        fields.extend(['锁月版本', '锁月时间', '锁月人'])
        values.extend([settings['revision'], settings['locked_at'], settings['locked_by']])
    sheet(customers, '账期参数', fields, [(values, '')], numeric=(1, 2, 3, 4))
    status_rows = (([row['date'], row['accounting_month'], row['item_code'], row['item_name'], row['status'],
                     row['original_customer'], row['customer'], row['production_no'], row['quantity'], row['unit'],
                     amount.get('currency', ''), amount.get('amount', ''), row['reason']], add_return(row['href'], status_return))
                   for row in data['status'] for amount in (row['amount_rows'] or [{}]))
    sheet(status, '库存状态更新', ('日期', '归属账期', '物料编码', '物料', '状态', '原客户', '当前客户', '原放产单', '数量', '单位',
          '币种', '估值金额', '依据', '原凭证'), status_rows, numeric=(8, 11), origin=origin)
    sheet(supplier, '供应商数量明细', ('实际收发日期', '归属账期', '供应商', '业务', '物料编码', '物料', '数量', '单位',
          '来源依据', '原凭证'),
          columns(data['supplier'], 'date', 'accounting_month', 'party_name', 'kind_label', 'item_code', 'item_name',
                  'quantity', 'unit', 'source_no', return_to=supplier_return), numeric=(6,), origin=origin)
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as pack:
        pack.writestr(f'{month} 按客户人民币港币美元库存金额表.xlsx', xlsx(customers))
        pack.writestr(f'{month} 本月无单呆滞报减值更新清单.xlsx', xlsx(status))
        pack.writestr(f'{data["from_date"]} 至 {data["to_date"]} 供应商入库退货换货补回数量明细表.xlsx', xlsx(supplier))
        if include_pending:
            outstanding = Workbook(write_only=True)
            sheet(outstanding, '供应商待补明细', ('实际退货日期', '归属账期', '供应商', '物料编码', '物料', '已退', '已补',
                  '待补', '单位', '依据', '原凭证'),
                  columns(data['pending'], 'date', 'accounting_month', 'name', 'item_code', 'item_name', 'quantity',
                          'replaced', 'pending', 'unit', 'source_no', return_to=pending_return), numeric=(5, 6, 7), origin=origin)
            pack.writestr(f'{data["to_date"]} 供应商待补明细.xlsx', xlsx(outstanding))
    return output.getvalue()
