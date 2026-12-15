"""Turn realistic shipping emails and their attachments into reviewable fields and items."""
import copy
import hashlib
import math
import re
from datetime import datetime
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .documents import (
    IMAGE_SUFFIXES, ImageText, ShippingImageReadError, read_docx_text, read_image_ocr_text, read_pdf_ocr_text,
    read_pdf_tables, read_pdf_text, read_xls_rows, read_xlsx_rows,
)
from .email import read_eml
from .fields import PARSER_VERSION, _contract_tails, explicit_destination_country, extract_fields

PACKING_SUFFIXES = {'.xlsx', '.xlsm', '.xls', '.pdf', '.docx'}
_UPLOAD_ONLY_SUFFIXES = IMAGE_SUFFIXES | {'.txt'}
_MAX_TEXT_BYTES = 1_000_000
_BRAND_NAMES = ('ZURU', 'BUZZBEE', 'PLAYMATES', 'MOOSE', 'SPIN MASTER', 'HASBRO', 'MATTEL', 'TOMY', 'BUKI', 'DICKIE', 'SIMBA')
_HEADER_ALIASES = {
    'product_code': ('货号', 'item', 'item no', 'itemno', 'item #', 'product code', 'sku', '款号', '产品编号'),
    'product_name': ('品名', 'description', '产品名称', '货名', 'name'),
    'contract_no': ('合同号', '合同', 'contract', 'contract no', 'po#', 'po no'),
    'booking_no': ('cfs so no', 'cfs so', 'so no', '订仓号', '订舱号', 'booking no', 'booking'),
    'client': ('client', '客户', '客戶', '洋行', 'trading house'),
    'customer_po': ('客户po', 'customer po', 'po', 'po no', 'po#', '订单号'),
    'quantity': ('数量', 'qty', 'quantity', '订单数量', 'order qty'),
    'cartons': ('箱', '箱数', 'cartons', 'ctns', '件数', 'no of carton'),
    'boards': ('卡板', 'pallet', 'pallets'),
    'cbm': ('cbm', '体积', 'volume'),
    'gross_weight': ('毛重', 'gross weight', 'g.w', 'gw'),
    'net_weight': ('净重', 'net weight', 'n.w', 'nw'),
    'factory': ('廠名', '厂名', 'factory'),
    'closing': ('closing', '截仓', '截倉', '截关'),
}


_CONTRACT_IN_FILENAME = re.compile(r"(?<![A-Z0-9])([A-Z]{2,12}-\d{4,})(?=[-_.]|$)", re.I)
_REPLY_DIVIDER = re.compile(
    r'^[ \t]*(?:-{2,}[ \t]*(?:original message|forwarded message|原始邮件|转发邮件)[ \t]*-*|'
    r'On .+ wrote:|在.+写道[:：])[ \t]*\r?$', re.I | re.M,
)


def _contract_from_filename(filename: str) -> str:
    match = _CONTRACT_IN_FILENAME.search(Path(filename).stem)
    return match.group(1) if match else ''


def parse_shipping_email(raw: bytes, filename: str = 'message.eml', *, received_at: str = '', factory_id: str = '') -> dict:
    message = read_eml(raw)
    contact = received_at or message.received_at
    body = f'{message.subject}\n{message.body_text}'
    current_body = re.sub(r'^[ \t]*>[^\r\n]*', '', _REPLY_DIVIDER.split(body, maxsplit=1)[0], flags=re.M)
    extraction = extract_fields(body, received_at=contact)
    fields = extraction.fields
    quoted_country = ''
    if current_body != body:
        unmarked_body = re.sub(r'^[ \t]*(?:>[ \t]*)+', '', body, flags=re.M)
        quoted_country = fields.get('destination_country') or explicit_destination_country(unmarked_body)
        fields['destination_country'] = extract_fields(current_body, received_at=contact).fields['destination_country']
    if not fields.get('brand'):
        subject_upper = message.subject.upper()
        for brand in _BRAND_NAMES:
            if brand in subject_upper:
                fields['brand'] = brand
                break
    warnings = list(extraction.warnings)
    trace = list(extraction.trace)
    items: list[dict] = []
    attachments: list[dict] = []
    booking_fields: dict = {}
    def parse_one(attachment):
        return _parse_attachment(attachment.filename, attachment.data, factory_id=factory_id)

    workers = min(4, len(message.attachments)) or 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        parsed_attachments = list(pool.map(parse_one, message.attachments))

    for attachment, parsed in zip(message.attachments, parsed_attachments):
        attachments.append(parsed)
        warnings.extend(parsed['warnings'])
        items.extend(parsed['items'])
        if parsed.get('kind') == 'booking':
            for key, value in (parsed.get('fields') or {}).items():
                if value:
                    booking_fields[key] = value
        # 正文里的最新指令优先，附件只补正文缺失的字段。
        for key, value in (parsed.get('fields') or {}).items():
            if value and not fields.get(key):
                fields[key] = value
    if booking_fields:
        fields.update(booking_fields)
        fields['table_name'] = f"{fields.get('terminal') or fields.get('port') or '待定码头'}SO排期表"
        # Explicit country corrections in the message apply even with a booking PDF.
        if country := explicit_destination_country(current_body):
            fields['destination_country'] = country
    if not fields.get('destination_country'):
        fields['destination_country'] = quoted_country
    if fields.get('so_number'):
        warnings = [w for w in warnings if 'SO/BN' not in w]
    if fields.get('si_deadline'):
        warnings = [w for w in warnings if 'SI 截止' not in w]
    if fields.get('cutoff_date'):
        warnings = [w for w in warnings if '截关' not in w]
    if items and not fields.get('cargo_source'):
        fields['cargo_source'] = 'attachment'
    warnings = _dedupe(warnings)
    return {
        'filename': filename,
        'fingerprint': message.fingerprint,
        'subject': message.subject,
        'sender': message.sender,
        'received_at': contact,
        'fields': fields,
        'items': items,
        'attachments': attachments,
        'warnings': warnings,
        'rule_trace': trace,
        'parser_version': PARSER_VERSION,
    }


def parse_shipping_document(data: bytes, filename: str, *, factory_id: str = '') -> dict:
    """Parse one attachment on its own, for direct upload or preview."""
    parsed = _parse_attachment(filename, data, direct_upload=True, factory_id=factory_id)
    return {
        'filename': filename,
        'fields': parsed.get('fields') or {},
        'items': parsed['items'],
        'warnings': parsed['warnings'],
        'kind': parsed['kind'],
        'status': parsed['status'],
        **({key: parsed[key] for key in ('text', 'layout', 'review_only') if key in parsed} if parsed['kind'] == 'image' else {}),
        'parser_version': PARSER_VERSION,
    }


_ATTACHMENT_CACHE: dict[tuple[str, str, bool, bool], dict] = {}
_ATTACHMENT_CACHE_LOCK = threading.Lock()


def _parse_attachment(filename: str, data: bytes, *, direct_upload: bool = False, factory_id: str = '') -> dict:
    suffix = Path(filename).suffix.lower()
    upload_only = direct_upload and suffix in _UPLOAD_ONLY_SUFFIXES
    explicit_contract = factory_id == 'huakang-a'
    key = (filename, hashlib.sha256(data).hexdigest(), upload_only, explicit_contract)
    with _ATTACHMENT_CACHE_LOCK:
        cached = _ATTACHMENT_CACHE.get(key)
    if cached is not None:
        return copy.deepcopy(cached)
    if upload_only:
        result = _parse_uploaded_media(filename, data, suffix, explicit_contract=explicit_contract)
    else:
        result = _parse_attachment_uncached(filename, data, explicit_contract=explicit_contract)
    if result['kind'] == 'image' and result['status'] == 'needs_ocr':
        return result  # An OCR engine error can be retried with the same file.
    with _ATTACHMENT_CACHE_LOCK:
        if len(_ATTACHMENT_CACHE) >= 128:
            _ATTACHMENT_CACHE.clear()
        _ATTACHMENT_CACHE[key] = result
    return copy.deepcopy(result)


def _parsed_text_document(filename: str, text: str, kind: str = 'text_document') -> dict:
    extraction = extract_fields(text)
    return {
        'filename': filename, 'kind': kind, 'status': 'parsed', 'text': text,
        'fields': extraction.fields, 'items': [], 'warnings': extraction.warnings,
    }


def _parse_cfs_image(filename: str, document: ImageText, *, explicit_contract: bool) -> dict | None:
    if not (re.search(r'\bCFS[ \t]+S\s*/?\s*O\b', document.text, re.I)
            and re.search(r'\bITEM\s*(?:#|NO\b)|货号', document.text, re.I)
            and re.search(r'\bCBM\b', document.text, re.I)):
        return None
    result = {
        'filename': filename, 'kind': 'image', 'layout': 'cfs_packing_list', 'status': 'parsed',
        'text': document.text, 'items': [], 'fields': {}, 'warnings': [], 'review_only': True,
    }
    required = {'booking_no', 'customer_po', 'product_code', 'cartons', 'gross_weight', 'cbm'}
    for index, row in enumerate(document.rows):
        headers = [re.sub(r'\s+', ' ', cell.lower().replace('s/o', 'so')).strip() for cell in row]
        mapping = _column_map(headers, explicit_contract=explicit_contract)
        if required <= mapping.keys() and headers[mapping['booking_no']].startswith('cfs so'):
            break
    else:
        result['warnings'].append(f'{filename} 的表格线或表头不完整，请上传包含完整表头和表格线的截图。')
        return result

    for line_number, row in enumerate(document.rows[index + 1:], start=1):
        if not any(row) or any(cell.lower() in {'total', '合计', '小计'} for cell in row):
            continue
        item = _row_item(row, mapping, filename, explicit_contract=explicit_contract)
        if (not item or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{4,}', item['booking_no'], re.I)
                or any(
                    row[mapping[key]] and (item[key] is None or not math.isfinite(item[key]) or item[key] < 0)
                    for key in ('cartons', 'boards', 'gross_weight', 'cbm') if key in mapping
                )):
            result['warnings'].append(f'{filename} 第 {line_number} 行订舱号、货号或数值无法确认，请核对原图。')
            continue
        result['items'].append(item)

    bookings = {item['booking_no'] for item in result['items']}
    if len(bookings) > 1:
        result['warnings'].append('图片含多个订舱号，请核对明细后按订舱号分别导入出货单。')
    elif not bookings and not result['warnings']:
        result['warnings'].append(f'{filename} 未识别到可用的表格明细。')
    if len(bookings) == 1 and not result['warnings']:
        booking = next(iter(bookings))
        result['fields'] = {'so_number': booking, 'booking_no': booking, 'cargo_source': 'attachment'}
        purchase_orders = {item['customer_po'] for item in result['items'] if item['customer_po']}
        if len(purchase_orders) == 1:
            po = next(iter(purchase_orders))
            result['fields']['po_no'] = po
            if not explicit_contract:
                result['fields']['contract_no'] = po
        if explicit_contract:
            contracts = {item['contract_no'] for item in result['items']}
            if len(contracts) == 1 and '' not in contracts:
                result['fields']['contract_no'] = next(iter(contracts))
        result['review_only'] = False
    return result


def _parse_uploaded_media(filename: str, data: bytes, suffix: str, *, explicit_contract: bool) -> dict:
    if suffix in IMAGE_SUFFIXES:
        empty = {'filename': filename, 'kind': 'image', 'fields': {}, 'items': []}
        try:
            document = read_image_ocr_text(data)
        except ShippingImageReadError as error:
            return {**empty, 'status': 'failed', 'warnings': [f'{filename}：{error}']}
        except Exception:  # noqa: BLE001 - report per-file OCR failure without losing other previews
            return {**empty, 'status': 'needs_ocr', 'warnings': [f'{filename} 的图片识别失败，请重试或改用原文档。']}
        if not document.text:
            return {**empty, 'status': 'needs_ocr', 'warnings': [f'{filename} 未识别到文字，请换一张更清晰的图片。']}
        return _parse_cfs_image(filename, document, explicit_contract=explicit_contract) or _parsed_text_document(
            filename, document.text, kind='image',
        )

    try:
        if len(data) > _MAX_TEXT_BYTES:
            raise ValueError('文本超过 1 MB，请分段复制')
        text = data.decode('utf-8-sig').strip()
        if not text:
            raise ValueError('未读取到文字')
    except UnicodeDecodeError:
        warning = f'{filename} 无法按 UTF-8 读取，请直接复制文档文字后粘贴。'
    except ValueError as error:
        warning = f'{filename}：{error}'
    else:
        return _parsed_text_document(filename, text)
    return {'filename': filename, 'kind': 'text_document', 'status': 'failed', 'fields': {}, 'items': [], 'warnings': [warning]}


_DELIVERY_ORDER = re.compile(r'Delivery\s+order|送货单号|入仓通知', re.I)


def _delivery_date(text: str) -> str:
    match = re.search(r'Delivery\s+Date\s*[:：]\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})', text, re.I)
    if not match:
        return ''
    try:
        return datetime.strptime(match.group(1), '%d %B %Y').date().isoformat()
    except ValueError:
        try:
            return datetime.strptime(match.group(1), '%d %b %Y').date().isoformat()
        except ValueError:
            return ''


def _delivery_order_items(tables: list[list[list]], *, explicit_contract: bool) -> list[dict]:
    for table in tables:
        header_index = None
        for index, row in enumerate(table):
            headers = [str(cell or '').strip().lower() for cell in row]
            if 'item no.' in headers and 'qty' in headers:
                header_index = index
                break
        if header_index is None:
            continue
        header = [str(cell or '').strip().lower() for cell in table[header_index]]
        def column(name: str, fallback: int) -> int:
            for i, cell in enumerate(header):
                if cell == name:
                    return i
            return fallback
        col_no = column('no', 0)
        col_contract = column('s/c number', 1)
        if explicit_contract:
            col_contract = next((i for i, label in enumerate(header) if _is_contract_header(label)), None)
        col_item = column('item no.', 3)
        col_qty = column('qty', 4)
        col_ctns = column('ctns', 5)
        col_cbm = column('cbm', 6)
        col_po = column('po number', 7)
        col_material = column('cust. material', 8)
        col_remark = column('remark', 9)
        items = []
        for row in table[header_index + 1:]:
            if not row or not str(row[col_no] or '').strip():
                continue
            item = str(row[col_item] or '').strip() if col_item < len(row) else ''
            if not item:
                continue
            def value(index: int) -> str:
                return str(row[index] or '').strip() if index < len(row) else ''
            def number(index: int):
                try:
                    return float(value(index)) if value(index) else None
                except ValueError:
                    return None
            items.append({
                'product_code': item,
                'product_name': '',
                'quantity': number(col_qty),
                'cartons': number(col_ctns),
                'cbm': number(col_cbm),
                'contract_no': value(col_contract) if col_contract is not None else '',
                'customer_po': value(col_po),
                'remark': ' '.join(part for part in (value(col_material), value(col_remark)) if part),
            })
        if items:
            return items
    return []


def _parse_delivery_order(filename: str, data: bytes, text: str, *, explicit_contract: bool) -> dict:
    tables = read_pdf_tables(data)
    items = _delivery_order_items(tables, explicit_contract=explicit_contract)
    customer = ''
    match = re.search(r'Customer\s+([^\n]+)', text, re.I)
    if match:
        customer = re.sub(r'\s+', ' ', match.group(1)).strip()
    do_no = ''
    match = re.search(r'Delivery\s+order\s+No\.?\s*[:：]?\s*([A-Z0-9-]+)', text, re.I)
    if match:
        do_no = match.group(1).strip()
    if not do_no:
        match = re.search(r'送货单号\s*([A-Z0-9-]+)', text)
        if match:
            do_no = match.group(1).strip()
    contract = items[0].get('contract_no') if items else ''
    delivery_date = _delivery_date(text)
    warehouse = ''
    warehouse_match = re.search(r'Factory\s+Name\s*[：:]\s*([^\n]+)', text, re.I)
    if warehouse_match:
        warehouse = re.sub(r'\s+', ' ', warehouse_match.group(1)).strip()
    container_type = '散货' if re.search(r'本仓自行做柜|入仓', text) else ''
    fields = {
        'so_number': do_no,
        'booking_no': do_no,
        'contract_no': contract or '',
        'contract_tails': _contract_tails(contract or ''),
        'customer': customer,
        'brand': customer,
        'planned_ship_date': delivery_date,
        'ship_date': delivery_date,
        'shipment_mode': 'warehouse',
        'cargo_source': 'attachment',
        'terminal': warehouse,
        'to_port': '东莞' if warehouse or '东莞' in text else '',
        'destination_country': '中国' if ('东莞' in text or '中国' in text) else '',
        'container_type': container_type,
    }
    warnings = [] if items else ['未识别到入仓单商品明细，请人工确认表格格式']
    return {
        'filename': filename,
        'kind': 'delivery_order',
        'status': 'parsed',
        'fields': fields,
        'items': items,
        'warnings': warnings,
        'text': text,
    }


_TRUCK_REQUISITION = re.compile(r'TRUCK\s+REQUISITION|carrier\s+s/?o', re.I)


def _truck_requisition_items(tables: list[list[list]]) -> list[dict]:
    for table in tables:
        header_index = None
        for index, row in enumerate(table):
            headers = [str(cell or '').strip().lower() for cell in row]
            if 'vendor' in headers and 'ctns' in headers and 'pcs' in headers:
                header_index = index
                break
        if header_index is None:
            continue
        header = [str(cell or '').strip().lower() for cell in table[header_index]]

        def column(name: str, fallback: int) -> int:
            for i, cell in enumerate(header):
                if cell == name:
                    return i
            return fallback
        col_contract = column('sales order number', 0)
        col_item = column('item no.', 3)
        col_vendor = column('vendor', 5)
        col_ctns = column('ctns', 6)
        col_pcs = column('pcs', 7)
        col_cbm = column('cbm', 8)
        col_kgs = column('kgs', 10)
        items = []
        for row in table[header_index + 1:]:
            if not row or str(row[0] or '').strip().lower() == 'total:':
                continue
            vendor = str(row[col_vendor] or '').strip() if col_vendor < len(row) else ''
            if not vendor:
                continue
            def value(index: int) -> str:
                return str(row[index] or '').strip() if index < len(row) else ''
            def number(index: int):
                text = value(index).split('\n')[0].strip().replace(',', '')
                try:
                    return float(text) if text else None
                except ValueError:
                    return None
            cbm = number(col_cbm)
            if cbm is None and col_cbm + 1 < len(row):
                cbm = number(col_cbm + 1)
            items.append({
                'product_code': value(col_item),
                'product_name': vendor,
                'quantity': number(col_pcs),
                'cartons': number(col_ctns),
                'cbm': cbm,
                'gross_weight': number(col_kgs),
                'contract_no': value(col_contract),
                'customer_po': '',
                'remark': '',
            })
        if items:
            return items
    return []


def _parse_truck_requisition(filename: str, data: bytes, text: str) -> dict:
    tables = read_pdf_tables(data)
    items = _truck_requisition_items(tables)
    booking = ''
    match = re.search(r'\b(JTT\d{6,})\b', text, re.I)
    if match:
        booking = match.group(1).upper()
    if not booking:
        match = re.search(r'Booking\s+No\.?\s*[:：]?\s*([A-Z0-9-]{6,})', text, re.I)
        if match:
            booking = match.group(1)
    ship_date = ''
    match = re.search(r'(20\d{2})[/-](\d{1,2})[/-](\d{1,2})', text)
    if match:
        ship_date = f'{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}'
    container = ''
    match = re.search(r'\b(20GP|40GP|40HQ|45HQ|20HQ|40NOR)\b', text, re.I)
    if match:
        container = match.group(1).upper()
    fields = {
        'so_number': booking,
        'booking_no': booking,
        'contract_no': '',
        'contract_tails': [],
        'planned_ship_date': ship_date,
        'ship_date': ship_date,
        'shipment_mode': 'truck',
        'cargo_source': 'attachment',
        'container_type': container or '散货',
    }
    warnings = []
    if not booking:
        warnings.append('未识别到 Booking No./订舱号，需人工确认')
    if not items:
        warnings.append('未识别到车辆 requisition 明细，请人工确认表格格式')
    warnings.append('该车辆 requisition 无合同号和货号，创建排期前需补充合同号')
    return {
        'filename': filename,
        'kind': 'truck_requisition',
        'status': 'parsed',
        'fields': fields,
        'items': items,
        'warnings': warnings,
        'text': text,
    }


def _parse_attachment_uncached(filename: str, data: bytes, *, explicit_contract: bool) -> dict:
    suffix = Path(filename).suffix.lower()
    empty = {'filename': filename, 'kind': 'unknown', 'status': 'ignored', 'fields': {}, 'items': [], 'warnings': []}
    if suffix not in PACKING_SUFFIXES:
        empty['warnings'] = [f'未解析附件类型：{filename}']
        return empty
    if suffix in ('.xlsx', '.xlsm', '.xls'):
        try:
            rows = read_xls_rows(data) if suffix == '.xls' else read_xlsx_rows(data)
        except Exception as error:  # noqa: BLE001 - 单个附件失败不能中断整封邮件
            return {**empty, 'status': 'failed', 'warnings': [f'Excel 附件读取失败：{filename}（{type(error).__name__}）']}
        items = _packing_items(rows, filename, explicit_contract=explicit_contract)
        warnings = [] if items else [f'已读取 {filename}，但未识别到货号/数量列，请人工确认表格格式']
        return {'filename': filename, 'kind': 'packing_list', 'status': 'parsed', 'fields': {}, 'items': items, 'warnings': warnings}
    if suffix == '.pdf':
        document = read_pdf_text(data)
        if _TRUCK_REQUISITION.search(document.text):
            result = _parse_truck_requisition(filename, data, document.text)
            if explicit_contract:
                # This form supplies a Sales Order Number, not a contract column.
                for item in result['items']:
                    item['sales_order_no'] = item['contract_no']
                    item['contract_no'] = ''
            return result
        if _DELIVERY_ORDER.search(document.text):
            return _parse_delivery_order(filename, data, document.text, explicit_contract=explicit_contract)
        if document.scanned:
            try:
                document = read_pdf_ocr_text(data)
            except Exception as error:  # noqa: BLE001
                return {
                    'filename': filename, 'kind': 'scanned_document', 'status': 'needs_ocr',
                    'fields': {}, 'items': [],
                    'warnings': [f'{filename} 是扫描件，OCR 失败（{type(error).__name__}），需人工录入'],
                }
            if not document.text:
                return {
                    'filename': filename, 'kind': 'scanned_document', 'status': 'needs_ocr',
                    'fields': {}, 'items': [],
                    'warnings': [f'{filename} 是扫描件，OCR 未识别到文字，需人工录入'],
                }
        extraction = extract_fields(document.text)
        if not extraction.fields.get('contract_no'):
            file_contract = _contract_from_filename(filename)
            if file_contract:
                extraction.fields['contract_no'] = file_contract
                extraction.fields['contract_tails'] = _contract_tails(file_contract)
        return {
            'filename': filename, 'kind': 'booking', 'status': 'parsed',
            'fields': extraction.fields, 'items': [], 'warnings': extraction.warnings,
            'text': document.text,
        }
    try:
        text = read_docx_text(data)
    except Exception as error:  # noqa: BLE001
        return {**empty, 'status': 'failed', 'warnings': [f'Word 附件读取失败：{filename}（{type(error).__name__}）']}
    return _parsed_text_document(filename, text)


def _packing_items(rows: list[list], filename: str, *, explicit_contract: bool) -> list[dict]:
    for index, row in enumerate(rows[:40]):
        headers = [str(cell or '').strip().lower() for cell in row]
        mapping = _column_map(headers, explicit_contract=explicit_contract)
        if len(mapping) < 2 or 'product_code' not in mapping:
            continue
        items = []
        for values in rows[index + 1:]:
            item = _row_item(values, mapping, filename, explicit_contract=explicit_contract)
            if item:
                items.append(item)
        return items
    return []


def _is_contract_header(header: str) -> bool:
    compact = re.sub(r'\s+', '', header)
    return '合同号' in compact or compact in {
        '合同', 'contract', 'contractno', 'contractno.', 'contract#', 'contractnumber', 's/cnumber', 'zurupono#',
    }


def _column_map(headers: list[str], *, explicit_contract: bool) -> dict:
    mapping: dict[str, int] = {}
    for field, aliases in _HEADER_ALIASES.items():
        for position, header in enumerate(headers):
            if explicit_contract and field == 'contract_no':
                matches = _is_contract_header(header)
            elif explicit_contract and field == 'customer_po' and _is_contract_header(header):
                continue
            else:
                matches = any(header == alias or (len(alias) > 2 and alias in header) for alias in aliases)
            if matches:
                mapping[field] = position
                break
    return mapping


def _row_item(values, mapping: dict, filename: str, *, explicit_contract: bool) -> dict | None:
    def cell(field: str):
        index = mapping.get(field)
        return values[index] if index is not None and index < len(values) else None

    code = str(cell('product_code') or '').strip()
    if not code or code.lower() in {'合计', 'total', '小计'}:
        return None
    quantity = _number(cell('quantity'))
    cartons = _number(cell('cartons'))
    if quantity is None and cartons is None:
        return None
    contract = cell('contract_no')
    if not explicit_contract and not contract:
        contract = cell('customer_po')
    return {
        'product_code': code,
        'product_name': str(cell('product_name') or '').strip(),
        'contract_no': str(contract or '').strip(),
        'booking_no': str(cell('booking_no') or '').strip(),
        'client': str(cell('client') or '').strip(),
        'customer_po': str(cell('customer_po') or '').strip(),
        'quantity': quantity,
        'cartons': cartons,
        'boards': _number(cell('boards')),
        'cbm': _number(cell('cbm')),
        'gross_weight': _number(cell('gross_weight')),
        'net_weight': _number(cell('net_weight')),
        'factory': str(cell('factory') or '').strip(),
        'closing': str(cell('closing') or '').strip(),
        'source_file': filename,
    }


def _number(value) -> float | None:
    if value is None or value == '':
        return None
    try:
        return float(str(value).replace(',', '').strip())
    except ValueError:
        return None


def _dedupe(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def looks_like_email(filename: str) -> bool:
    return bool(re.search(r'\.eml$', filename, re.I))
