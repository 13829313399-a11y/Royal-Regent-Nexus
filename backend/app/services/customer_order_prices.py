"""Exact, auditable PO-price supplementation. No FX or quantity-unit conversion."""
from contextvars import ContextVar
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from openpyxl import load_workbook
from sqlalchemy import select, inspect
from app.models.customer_order_prices import CustomerPOPriceReference

ACTIVE_REFERENCE = ContextVar('customer_po_price_reference', default=None)
HEADERS = ['产品编号', '客户PO单价', '币种', '计价单位', '客名（可选）', 'PO号（可选）', '生效日期（可选）', '失效日期（可选）', '备注（可选）']
CONTRACT_HEADER = '正式合同号（可选）'
PRICE_FIELDS = ('unit_price_hkd', 'unit_price_usd', 'unit_price_cny')
MAX_BYTES = 5 * 1024 * 1024
TEMPLATE = Path(__file__).parent / 'templates' / 'customer_po_prices.xlsx'


def text(value):
    return '' if value is None else str(value).strip()


def number(value):
    try:
        result = Decimal(text(value))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def parse_template(content):
    if not content or len(content) > MAX_BYTES:
        raise ValueError('单价模板不能为空或超过 5MB')
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 30 * 1024 * 1024:
                raise ValueError('单价模板解压后超过 30MB')
        wb = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, KeyError) as exc:
        raise ValueError('无法读取单价模板，请上传 XLSX 文件') from exc
    try:
        if 'PO单价' not in wb.sheetnames:
            raise ValueError('缺少“PO单价”工作表，请使用下载的模板')
        ws = wb['PO单价']
        if (ws.max_row or 0) > 5010 or (ws.max_column or 0) > 20:
            raise ValueError('单价模板最多 5000 条，请删除多余行列后再导入')
        header = None
        entries = []
        for row_number, row in enumerate(ws.iter_rows(), 1):
            if row_number > 5010 or len(row) > 20:
                raise ValueError('单价模板最多 5000 条，请删除多余行列后再导入')
            values = [cell.value for cell in row]
            if header is None:
                if all(h in values for h in HEADERS):
                    if values.count(CONTRACT_HEADER) > 1:
                        raise ValueError('“正式合同号”表头重复，请保留一列')
                    header = [values.index(h) for h in HEADERS]
                    header.append(values.index(CONTRACT_HEADER) if CONTRACT_HEADER in values else None)
                continue
            cells = [row[i] if i is not None and i < len(row) else None for i in header]
            values = [c.value if c is not None else None for c in cells]
            if not any(v is not None for v in values):
                continue
            n = row_number
            if any(c is not None and c.data_type == 'f' for c in cells):
                raise ValueError(f'第 {n} 行包含公式，请粘贴为值后导入')
            code, price, currency, unit, customer, po, start, end, note, contract = values
            if not isinstance(code, str) or not code.strip():
                raise ValueError(f'第 {n} 行产品编号必须为文本，避免丢失前导零')
            price_value = number(price)
            if price_value is None or price_value < 0 or price_value > Decimal('999999999') or price_value.as_tuple().exponent < -8:
                raise ValueError(f'第 {n} 行单价须为非负数字，最多 8 位小数')
            currency = text(currency).upper()
            if currency not in {'USD', 'HKD', 'CNY'} or text(unit) != '订单单位':
                raise ValueError(f'第 {n} 行请选择 USD/HKD/CNY，计价单位填“订单单位”（每 1 个订单数量单位）')
            if po is not None and not isinstance(po, str):
                raise ValueError(f'第 {n} 行 PO号必须为文本')
            if contract is not None and not isinstance(contract, str):
                raise ValueError(f'第 {n} 行正式合同号必须为文本')
            def day(value):
                if not text(value): return ''
                if isinstance(value, datetime): return value.date().isoformat()
                try: return date.fromisoformat(text(value)).isoformat()
                except ValueError as exc: raise ValueError(f'第 {n} 行日期应为 YYYY-MM-DD') from exc
            start, end = day(start), day(end)
            if start and end and start > end:
                raise ValueError(f'第 {n} 行失效日期早于生效日期')
            if any(len(text(v)) > 255 for v in (code, customer, po, note, contract)):
                raise ValueError(f'第 {n} 行文字超过 255 字')
            entries.append(dict(product_no=text(code), price=str(price_value), currency=currency, unit='订单单位',
                customer_name=text(customer), po_no=text(po), start=start, end=end, note=text(note),
                contract_no=text(contract), row=n))
            if len(entries) > 5000:
                raise ValueError('单价模板最多 5000 条，请删除多余行后再导入')
        if not entries:
            raise ValueError('模板没有填写单价；现有参照未更改')
        return entries
    finally:
        wb.close()


def parse_po_price_reference(content):
    return parse_template(content)


def latest(db, factory_id, customer_code):
    return db.scalar(select(CustomerPOPriceReference).where(
        CustomerPOPriceReference.factory_id == factory_id,
        CustomerPOPriceReference.customer_code == customer_code,
    ).order_by(CustomerPOPriceReference.revision.desc()).limit(1))


def snapshot(db, factory_id, customer_code):
    # Rolling deployments must not break existing order generation before migration.
    current = latest(db, factory_id, customer_code) if 'customer_po_price_references' in inspect(db.connection()).get_table_names() else None
    return dict(factory_id=factory_id, customer_code=customer_code, revision=current.revision if current else 0,
        sha256=current.sha256 if current else '', file_name=current.file_name if current else '',
        entries=current.entries if current else [])


def apply_reference(preview, *, reset=False, overrides=()):
    catalog = ACTIVE_REFERENCE.get()
    if catalog is None:
        return
    if any(preview.get(k) != catalog[k] for k in ('factory_id', 'customer_code')):
        return
    preview['po_price_reference'] = {k: catalog[k] for k in ('revision', 'sha256', 'file_name')}
    date_value = text(preview.get('received_date'))
    separate_360 = (preview['factory_id'], preview['customer_code']) == ('huakang-a', '360')
    for row in preview.get('rows', []):
        edited = {o['field'] for o in overrides if o['row_id'] == row.get('id')}
        row['_po_price_manual_fields'] = sorted(set(row.get('_po_price_manual_fields', [])) | edited)
        edited = set(row['_po_price_manual_fields'])
        if (preview['customer_code'] == 'jp' or separate_360) and not row.get('_po_price_separate'):
            # The 360 schedule's USD formula converts factory HKD. Keep that
            # and JP factory prices separate from customer PO references.
            isolated = deepcopy(row)
            isolated['_po_price_separate'] = True
            factory_prices = ('unit_price_hkd', 'amount_hkd', 'unit_price', 'source_unit_price_hkd')
            if not separate_360:
                factory_prices += ('unit_price_usd', 'amount_usd', 'unit_price_cny', 'amount_cny')
            for field in factory_prices:
                isolated.pop(field, None)
            for field in ('_export_record', '_po_price_applied', '_po_price_history_fields', '_po_price_original_amounts', 'po_price_source', 'po_price_values'):
                isolated.pop(field, None)
            if separate_360:
                isolated['_po_price_manual_fields'] = sorted(edited - {'unit_price_hkd'})
                isolated['issues'] = [issue for issue in isolated.get('issues', []) if issue.get('code') not in {
                    'po_price_release_unmatched', 'po_price_ambiguous', 'po_price_source_amount_conflict',
                }]
            else:
                isolated['_po_price_manual_fields'] = []
            apply_reference({**preview, 'rows': [isolated]})
            source = isolated.get('po_price_source', '')
            if source or not separate_360:
                row['po_price_values'] = {f: text(isolated.get(f)) for f in (*PRICE_FIELDS, 'amount_hkd', 'amount_usd', 'amount_cny')}
                row['po_price_source'] = source + '；独立客户PO价格，原排期出厂价保留' if source else ''
            else:
                row.pop('po_price_values', None)
                row.pop('po_price_source', None)
            row['issues'] = isolated.get('issues', [])
            continue
        if row.get('price_details'):
            apply_detail_prices(row, catalog, reset=reset, edited=edited)
            continue
        previous = row.get('_po_price_applied')
        if reset:
            row['issues'] = [issue for issue in row.get('issues', []) if issue.get('code') not in {
                'po_price_ambiguous', 'po_price_po_unmatched', 'po_price_source_amount_conflict',
                'po_price_factor_unknown',
            }]
        if reset and previous:
            for field, value in previous.items():
                if field not in edited:
                    row[field] = ''
                    row.get('lineage', {}).pop(field, None)
                    record = row.get('_export_record')
                    if isinstance(record, dict) and field in record:
                        record[field] = None
            record = row.get('_export_record')
            if isinstance(record, dict):
                for field, value in row.pop('_po_price_record_original', {}).items():
                    if field not in edited: record[field] = value
            row.pop('_po_price_applied', None)
            row.pop('po_price_source', None)
        if row.get('row_role') == 'parent' or any(f in edited for f in PRICE_FIELDS):
            for field in edited & set(PRICE_FIELDS):
                row.setdefault('lineage', {})[field] = '业务人工更正（包括清空）；不再自动补价'
            continue
        if (row.get('_disney_currency_pending') or row.get('_shushupapa_unmapped_source_price')
                or (row.get('_zuru_customer') and row.get('document_kind') == 'sample')):
            continue
        if row.get('_regional_customer') == 'ubtech':
            # Its PO parser supplies a separate RMB field; normal HKD/USD fields
            # are factory prices and must never receive a customer PO reference.
            continue
        # Never overwrite a price, including a free-of-charge zero.
        history_fields = set(row.get('_po_price_history_fields', []))
        factory_fields = {'unit_price_hkd'} if preview['customer_code'] == 'disney' else set()
        if any(text(row.get(f)) for f in (*PRICE_FIELDS, 'unit_price', 'source_unit_price_hkd') if f not in history_fields | factory_fields):
            continue
        record = row.get('_export_record')
        if isinstance(record, dict) and any(record.get(f) is not None for f in ('raw_unit_price_hkd', *PRICE_FIELDS)):
            continue
        when = text(row.get('received_date')) or date_value
        if not when:
            continue
        matches = [e for e in catalog['entries'] if e['product_no'] == text(row.get('product_no'))
            and (not e['customer_name'] or e['customer_name'] == text(row.get('customer_name')))
            and (not e['po_no'] or e['po_no'] == text(row.get('po_no')))
            and (not e['start'] or e['start'] <= when) and (not e['end'] or when <= e['end'])]
        native_currency = row.get('_schedule_price_original_currency', row.get('_huadeng_source_currency'))
        currency = row.get('_zuru_currency') or native_currency or row.get('currency')
        if preview['customer_code'] == 'disney' or separate_360:
            currency = 'USD'
        if row.get('_edu_pdf'):
            currency = row.get('lineage', {}).get('pdf_currency') or 'UNKNOWN'
        if currency:
            matches = [e for e in matches if e['currency'] == currency]
        contract_numbers = {text(row.get('contract_no'))}
        if separate_360:
            # The same master order and item can split into releases at different prices.
            contract_numbers.add(text(row.get('customer_release_no')))
            scoped = [e for e in matches if e.get('contract_no') and e['contract_no'] in contract_numbers]
            if matches and not scoped:
                row.setdefault('issues', []).append(dict(code='po_price_release_unmatched', field='unit_price_usd',
                    severity='warning', message='360 补价须匹配本单完整 OH/RL 编号。客户单价留空，可继续生成。'))
            matches = scoped
        else:
            matches = [e for e in matches if not e.get('contract_no') or e['contract_no'] in contract_numbers]
            if preview['customer_code'] == 'disney':
                # A Disney item can be priced differently on different customer POs.
                scoped = [e for e in matches if e['po_no']]
                if matches and not scoped and not any(i.get('code') == 'po_price_po_unmatched' for i in row.get('issues', [])):
                    row.setdefault('issues', []).append(dict(code='po_price_po_unmatched', field='unit_price_usd',
                        severity='warning', message='迪士尼补价须匹配本单客户 PO 号。客户单价留空，可继续生成。'))
                matches = scoped
        if matches and history_fields:
            for name in history_fields:
                row[name] = ''
                row.get('lineage', {}).pop(name, None)
            row.pop('_po_price_history_fields', None)
            row.pop('_schedule_price_fields', None)
            original_currency = row.pop('_schedule_price_original_currency', None)
            if original_currency is not None:
                row['_huadeng_source_currency'] = original_currency
            row.pop('po_price_source', None)
            row['issues'] = [i for i in row.get('issues', []) if i.get('code') != 'casdon_schedule_price_used']
        prices = {(e['currency'], Decimal(e['price'])) for e in matches}
        if len(prices) > 1:
            message = 'PO 单价参照存在多个有效价格，单价留空；请核对参照，不影响生成。'
            if not any(i.get('code') == 'po_price_ambiguous' for i in row.get('issues', [])):
                row.setdefault('issues', []).append(dict(code='po_price_ambiguous',
                    field='unit_price_usd' if separate_360 else 'unit_price_hkd', severity='warning', message=message))
            continue
        if not matches:
            continue
        entry = next((e for e in matches if e.get('contract_no')), matches[0])
        field = 'unit_price_' + entry['currency'].lower()
        amount_field = 'amount_' + entry['currency'].lower()
        source = f"PO单价参照 · {catalog['file_name']} · PO单价!第{entry['row']}行 · 版本{catalog['revision']} · 原价{entry['price']} {entry['currency']}/订单单位"
        if entry.get('contract_no'):
            source += f" · 正式合同号 {entry['contract_no']}"
        price_value = Decimal(entry['price'])
        if field == 'unit_price_hkd' and isinstance(record, dict) and 'raw_unit_price_hkd' in record:
            factor = number(record.get('price_factor'))
            if factor is None or factor <= 0:
                row.setdefault('issues', []).append(dict(code='po_price_factor_unknown', field=field, severity='warning', message='单价参照已匹配，但原单折扣口径不明确，价格留空供核对。'))
                continue
            row['_po_price_record_original'] = {f:record.get(f) for f in ('raw_unit_price_hkd',field,amount_field)}
            record['raw_unit_price_hkd'] = price_value
            row['source_unit_price_hkd'] = str(price_value)
            price_value *= factor
            source += f' · 按原单系数{factor}计算净价'
        row[field] = str(price_value)
        applied = {field: row[field]}
        if field == 'unit_price_hkd' and isinstance(record, dict) and 'raw_unit_price_hkd' in record:
            applied['source_unit_price_hkd'] = row['source_unit_price_hkd']
        quantity = number(row.get('quantity'))
        if quantity is not None and not text(row.get(amount_field)):
            row[amount_field] = str((quantity * price_value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
            applied[amount_field] = row[amount_field]
        elif text(row.get(amount_field)):
            row.setdefault('_po_price_original_amounts', {})[amount_field] = row[amount_field]
            original_amount = number(row[amount_field])
            if quantity is not None and original_amount is not None and abs(quantity * price_value - original_amount) > Decimal('0.01'):
                row.setdefault('issues', []).append(dict(code='po_price_source_amount_conflict', field=amount_field, severity='warning', message='补入单价 × 数量与原单金额不同，原单金额已保留，请核对；不影响生成。'))
        row['_po_price_applied'] = applied
        row['po_price_source'] = source
        row['issues'] = [i for i in row.get('issues', []) if not (
            i.get('field') == field and ('missing' in i.get('code', '') or i.get('pending_information')))]
        for issue in row['issues']:
            if issue.get('code', '').startswith('zuru_source_review_') and any(issue.get('message', '').startswith(entry['currency'] + label + '未提供') for label in ('单价', '金额')):
                issue['message'] = f"原单{entry['currency']}价格资料缺失，已按单价参照补入；请核对价格来源。"
        for name in applied:
            row.setdefault('lineage', {})[name] = source
        # Some older adapters write from their explicit export record.
        record = row.get('_export_record')
        if isinstance(record, dict):
            for name, value in applied.items():
                if name in record: record[name] = Decimal(value)


def apply_detail_prices(row, catalog, *, reset, edited):
    """Dickie mixed POs retain source prices; supplement missing PO components only."""
    original = row.get('_po_price_detail_original')
    if reset and original:
        for field, value in original.items():
            if field not in edited: row[field] = deepcopy(value)
        row.pop('po_price_source', None)
        row.pop('_po_price_applied', None)
    elif original:
        return
    if edited & {'product_no', 'po_no', 'customer_name', 'quantity', 'po_unit_prices', *PRICE_FIELDS}:
        return
    details = deepcopy(row['price_details'])
    sources=[]
    when=text(row.get('received_date'))
    for detail in details:
        if text(detail.get('unit_price_hkd')): continue
        matches=[e for e in catalog['entries'] if e['product_no']==text(row.get('product_no'))
            and e['currency']=='HKD' and (not e['po_no'] or e['po_no']==text(detail.get('po_no')))
            and (not e['customer_name'] or e['customer_name']==text(row.get('customer_name')))
            and (not e.get('contract_no') or e['contract_no']==text(detail.get('contract_no') or row.get('contract_no')))
            and when and (not e['start'] or e['start']<=when) and (not e['end'] or when<=e['end'])]
        if len({Decimal(e['price']) for e in matches}) != 1: continue
        entry=matches[0];qty=number(detail.get('quantity'))
        if qty is None: continue
        detail['unit_price_hkd']=entry['price']
        if not text(detail.get('amount_hkd')):
            detail['amount_hkd']=str(qty*Decimal(entry['price']))
        sources.append(f"PO {detail['po_no']} ← {catalog['file_name']}!第{entry['row']}行 v{catalog['revision']}")
    if not sources: return
    fields=('price_details','price_basis','price_details_text','unit_price_hkd','amount_hkd','lineage')
    row['_po_price_detail_original'] = {f:deepcopy(row.get(f)) for f in fields}
    row['price_details']=details
    quantity=sum((number(d.get('quantity')) or Decimal(0) for d in details),Decimal(0))
    complete=quantity>0 and number(row.get('quantity'))==quantity and all(number(d.get('unit_price_hkd')) is not None and number(d.get('amount_hkd')) is not None for d in details)
    row['price_basis']='incomplete'
    if complete:
        amount=sum((Decimal(d['amount_hkd']) for d in details),Decimal(0))
        row['unit_price_hkd']=str(amount/quantity); row['amount_hkd']=str(amount)
        row['price_basis']='weighted' if len({Decimal(d['unit_price_hkd']) for d in details})>1 else 'single'
        row['issues']=[i for i in row.get('issues',[]) if i.get('code')!='missing_po_unit_prices']
    row['price_details_text']='\n'.join(f"PO {d['po_no']}：{d['quantity']} × {d.get('unit_price_hkd') or '待核对'} HKD = {d.get('amount_hkd') or '待核对'} HKD" for d in details)
    row['po_price_source']='；'.join(sources)+'；原单已有价格保持不变，汇总按各 PO 金额 / 数量计算'
    row.setdefault('lineage',{})['unit_price_hkd']=row['po_price_source']
    row['lineage']['amount_hkd']=row['po_price_source']


def supplement_sheets(preview):
    rows = [r for r in preview['rows'] if r.get('po_price_source')]
    if not rows: return []
    fields = ('po_no', 'product_no', 'quantity', 'unit_price_usd', 'amount_usd', 'unit_price_hkd', 'amount_hkd', 'unit_price_cny', 'amount_cny', 'po_price_source')
    headers = ['PO号', '产品编号', '数量', '单价USD', '金额USD', '单价HKD', '金额HKD', '单价CNY', '金额CNY', '价格来源（仅沿用排期已明确的汇率）']
    if (preview['factory_id'], preview['customer_code']) == ('huakang-a', '360'):
        fields = (*fields, 'contract_no')
        headers.append('正式合同号')
    detail = [[(r.get('po_price_values') or {}).get(f, r.get(f, '')) for f in fields] for r in rows]
    return [('PO单价补入明细', [headers, *detail])]


def restore_source_amounts(row):
    if not row.get('po_price_source'): return
    for field, value in row.get('_po_price_original_amounts', {}).items():
        if field not in row.get('_po_price_manual_fields', []): row[field] = value


def write_source_amounts(sheet, row_number, row):
    if not row.get('po_price_source'): return
    for field, col in (('amount_hkd', 15), ('amount_usd', 17)):
        if field in row.get('_po_price_original_amounts', {}):
            value = number(row.get(field))
            if value is not None: sheet.cell(row_number, col).value = float(value)
