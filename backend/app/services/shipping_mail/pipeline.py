"""Turn realistic shipping emails and their attachments into reviewable fields and items."""
import copy
import hashlib
import math
import re
import unicodedata
from datetime import datetime
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.services.shipping_schedule import resolve_planned_ship_date

from .booking_profiles import booking_profile, is_vendor_booking
from .regional_forms import FORMS, depot_document
from .documents import (
    IMAGE_SUFFIXES, ImageText, ShippingImageReadError, read_docx_text, read_image_ocr_text, read_pdf_ocr_text,
    read_pdf_tables, read_pdf_text, read_xls_rows, read_xlsx_rows,
)
from .email import read_eml
from .fields import (
    PARSER_VERSION, FieldExtraction, _KNOWN_BRAND_RE, _contract_tails, explicit_destination_country,
    explicit_origin_port, extract_fields, labelled_booking, transport_company,
)
from .mail_rows import normalize_mail_rows

PACKING_SUFFIXES = {'.xlsx', '.xlsm', '.xls', '.pdf', '.docx'}
_UPLOAD_ONLY_SUFFIXES = IMAGE_SUFFIXES | {'.txt'}
_MAX_TEXT_BYTES = 1_000_000
_HEADER_ALIASES = {
    'product_code': ('货号', 'item', 'item no', 'itemno', 'item #', 'product code', 'sku', '款号', '产品编号'),
    'product_name': ('品名', 'description', '产品名称', '货名', 'name'),
    'contract_no': ('合同号', '合同', 'contract', 'contract no', 'po#', 'po no'),
    'booking_no': ('cfs so no', 'cfs so', 'so no', '订仓号', '订舱号', 'booking no', 'booking'),
    'client': ('client', '客户', '客戶', '客户名称', 'customer'),
    'trading_house': ('洋行', '洋行名称', 'trading house'),
    'brand': ('品牌', '品牌名称', 'brand', 'brand name'),
    'country': ('目的国', '目的国家', '国家', '出口国家', 'country', 'destination country'),
    'customer_po': ('客户po', 'customer po', 'po', 'po no', 'po#', '订单号'),
    'quantity': ('数量', 'qty', 'quantity', '订单数量', 'order qty'),
    'cartons': ('箱', '箱数', 'cartons', 'ctns', '件数', 'no of carton'),
    'boards': ('卡板', 'pallet', 'pallets'),
    'cbm': ('cbm', '体积', 'volume'),
    'gross_weight': ('毛重', 'gross weight', 'g.w', 'gw'),
    'net_weight': ('净重', 'net weight', 'n.w', 'nw'),
    'factory': ('廠名', '厂名', '所属工厂', '实际工厂', '工厂名称', '工厂', 'factory', 'vendor', 'manufacturer'),
    'closing': ('closing', '截仓', '截倉', '截关'),
}


_CONTRACT_IN_FILENAME = re.compile(r"(?<![A-Z0-9])([A-Z]{2,12}-\d{4,})(?=[-_.]|$)", re.I)
_REPLY_DIVIDER = re.compile(
    r'^[ \t]*(?:-{2,}[ \t]*(?:original message|forwarded message|原始邮件|转发邮件)[ \t]*-*|'
    r'(?:From|发件人|寄件者|寄件人)[ \t]*[:：][^\r\n]*\r?\n(?:[ \t]*\r?\n)*'
    r'[ \t]*(?:Sent|Date|发送时间|傳送時間|寄件日期|日期)[ \t]*[:：][^\r\n]*'
    r'(?=(?:\r?\n[^\r\n]*){0,6}\r?\n[ \t]*(?:Subject|主题|主旨)[ \t]*[:：])|'
    r'On .+ wrote:|在.+写道[:：])[ \t]*\r?$', re.I | re.M,
)


def _contract_from_filename(filename: str) -> str:
    match = _CONTRACT_IN_FILENAME.search(Path(filename).stem)
    return match.group(1) if match else ''


_LOCATION_LABELS = {'terminal_address': '码头地址', 'empty_pickup': '提空柜地点'}


def _attachment_source(attachments: list[dict], booking: str, warnings: list[str], key: str, label: str) -> dict:
    matching, unnumbered = [], []
    for attachment in attachments:
        fields = attachment.get('fields') or {}
        if not fields.get(key):
            continue
        if not fields.get('so_number'):
            unnumbered.append(fields)
        elif fields['so_number'].casefold() == booking.casefold():
            matching.append(fields)
    candidates = matching or unnumbered
    if key in ('terminal', 'brand'):
        candidates = [row for row in candidates if row.get(f'{key}_source') == 'label'] or candidates
    values = {row[key] for row in candidates}
    if len(values) == 1:
        return candidates[0]
    if values:
        warnings.append(f'附件中有不同的{label}，请核对后填写。')
    return {}


def _attachment_value(attachments: list[dict], booking: str, warnings: list[str], key: str, label: str) -> str:
    return _attachment_source(attachments, booking, warnings, key, label).get(key, '')


def _merge_terminal_locations(fields, current, attachments, warnings):
    """Supplement this booking only. Never choose a disputed depot by attachment order."""
    booking = str(fields.get('so_number') or '').casefold()
    matching, unnamed = [], []
    for attachment in attachments:
        row = attachment.get('fields') or {}
        if row.get('port') and row['port'] != fields.get('port'):
            continue
        if row.get('terminal_source') == 'label' and row.get('terminal') != fields.get('terminal'):
            continue
        if row.get('so_number'):
            if row['so_number'].casefold() == booking:
                matching.append(row)
        elif row.get('terminal') and row.get('terminal') == fields.get('terminal'):
            unnamed.append(row)
    for key, label in _LOCATION_LABELS.items():
        conflict = key + '_conflict'
        rows = [current] if current.get(key) or current.get(conflict) else matching or unnamed
        values = {row[key] for row in rows if row.get(key)}
        if len(values) > 1 or any(row.get(conflict) for row in rows):
            fields[conflict] = '1'
            if len(values) > 1:
                warnings.append(f'附件中有不同的{label}，请核对后填写。')
        elif values:
            fields[key] = values.pop()


def _supplement_from_subject(current: FieldExtraction, subject: str, note: str, contact: str) -> None:
    """The subject may supply missing information, never supersede this reply."""
    fields = current.fields
    if not subject or fields.get('ambiguous_booking'):
        return
    heading = extract_fields(subject, received_at=contact)
    title = heading.fields
    if title.get('ambiguous_booking'):
        current.warnings.append('邮件主题含多个订舱号，已忽略主题，请分票核对。')
        return
    old, new = title.get('so_number'), fields.get('so_number')
    if old and new and old.casefold() != new.casefold():
        # A separately labelled container S/O is not an amendment to the booking.
        if new == fields.get('container_so') and re.search(r'柜\s*S\s*/\s*[O0]', note, re.I) and not re.search(
            r'订[舱仓](?:编|单)?号|\b(?:Booking|BKG)\s*(?:No\.?|Number)', note, re.I,
        ):
            fields.update(so_number=old, booking_no=old)
        else:
            current.warnings.append('邮件主题与正文的订舱号不同，已忽略旧主题，请核对本次订舱号。')
            return
    # Keep associated values together (e.g. a different voyage must not be
    # attached to the vessel in this reply).
    supplied = {}
    if title.get('ship_date') and not any(fields.get(key) for key in ('ship_date', 'planned_ship_date')):
        supplied['ship_date'] = title['ship_date']
    for group in (
        ('so_number', 'booking_no'), ('container_so',), ('contract_no', 'contract_tails'),
        ('po_no',), ('brand', 'brand_source'), ('vessel_name', 'voyage_no'), ('container_type',),
        ('transport_company',), ('shipper',), ('port', 'from_port', 'terminal', 'terminal_source'),
        ('destination_country', 'destination', 'to_port'), ('cutoff_date',), ('si_deadline',),
    ):
        if not any(fields.get(key) for key in group):
            supplied.update({key: title[key] for key in group if title.get(key)})
    if supplied:
        fields.update(supplied)
        if not fields.get('maersk_etd') and any(key in supplied for key in ('ship_date', 'cutoff_date', 'si_deadline')):
            planned = resolve_planned_ship_date(
                ship_date=fields.get('ship_date'),
                cutoff_date=fields.get('cutoff_date'), si_deadline=fields.get('si_deadline'), received_at=contact,
            )
            if planned:
                fields['planned_ship_date'] = planned.isoformat()
        current.trace.append({'rule_id': 'SHIP-SUBJECT-001', 'result': supplied})


def parse_shipping_email(raw: bytes, filename: str = 'message.eml', *, received_at: str = '', factory_id: str = '') -> dict:
    message = read_eml(raw)
    contact = received_at or message.received_at
    body = message.body_text
    parts = _REPLY_DIVIDER.split(body, maxsplit=1)
    current_body = re.sub(r'^[ \t]*>[^\r\n]*', '', parts[0], flags=re.M)
    has_quotes = current_body != body

    def parse_one(attachment):
        return _parse_attachment(attachment.filename, attachment.data, factory_id=factory_id)

    workers = min(4, len(message.attachments)) or 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        attachments = list(pool.map(parse_one, message.attachments))

    original_attachments = attachments
    # Keep the last occurrence so duplicate names cannot change which ticket
    # wins. Keep indexes aligned with message.attachments until after hashing.
    repeated = set()
    delivery_files = set()
    for idx in reversed(range(len(attachments))):
        parsed = attachments[idx]
        if parsed['kind'] != 'delivery_order' or not parsed.get('items'):
            continue
        identity = (parsed['fields'].get('so_number'), hashlib.sha256(message.attachments[idx].data).digest())
        if identity in delivery_files:
            repeated.add(idx)
        delivery_files.add(identity)
    if repeated:
        attachments = [a for i, a in enumerate(attachments) if i not in repeated]

    current = extract_fields(current_body, received_at=contact)
    body_ship_date = current.fields.get('ship_date')
    _supplement_from_subject(current, message.subject, current_body, contact)
    current_booking = current.fields.get('so_number', '')
    # A formatted confirmation in the body may have no generic Booking No. label.
    separate_depot = any(a['kind'] == 'depot_document' for a in attachments) and bool(
        len(attachments) > 1 or current_booking or has_quotes or current.fields.get('booking_format')
        or current.fields.get('ambiguous_booking') or labelled_booking(message.subject)
    )
    if separate_depot:
        attachments = [a for a in attachments if a['kind'] != 'depot_document']

    # Keep an unconfirmed vendor request separate from another attachment's booking.
    vendors = [a['fields'] for a in attachments if (a.get('fields') or {}).get('booking_format') == 'Vendor Booking']
    references = {v['logistics_reference'].casefold() for v in vendors if v.get('logistics_reference')}
    pending_vendor = [v for v in vendors if not v.get('so_number')]

    # Keep the last numbered booking as before. An independent warehouse or
    # truck order may supply the reference only in the absence of a booking.
    numbers = [(a['kind'], a['fields']['so_number']) for a in attachments if (a.get('fields') or {}).get('so_number')]
    selected = next((number for kind, number in reversed(numbers) if kind == 'booking'),
                    numbers[-1][1] if numbers else '')
    # Compare tickets before discarding a mislabeled LSP number, so its
    # accompanying brand and routing cannot override a different booking.
    mismatch = bool(selected and current_booking and current_booking.casefold() != selected.casefold())
    separate_vendor = pending_vendor and (
        len(pending_vendor) > 1 or selected or current.fields.get('ambiguous_booking')
        or (current_booking and current_booking.casefold() not in references)
        or any(row.get('booking_no') for a in attachments for row in a['items'])
    )
    if separate_vendor:
        attachments = [a for a in attachments if a.get('fields') not in pending_vendor]
        if current_booking.casefold() in references:
            current = extract_fields('', received_at=contact)
            body_ship_date = ''
    if references:
        for key in ('so_number', 'booking_no', 'container_so'):
            if current.fields.get(key, '').casefold() in references:
                current.fields[key] = ''
            for entry in current.trace:
                if entry['result'].get(key, '').casefold() in references:
                    entry['result'].pop(key)
    current_fields = current.fields.copy()
    current_booking = current_fields.get('so_number')
    quoted_country = ''
    if mismatch:
        # Start with a clean set of fields, including PO, dates and route.
        extraction = extract_fields('', received_at=contact)
    elif has_quotes and not selected and not pending_vendor and not current_fields.get('ambiguous_booking'):
        # Forwarded-only notices may carry the only usable booking details.
        has_instruction = any(current_fields.get(key) for key in (
            'so_number', 'contract_no', 'po_no', 'vessel_name', 'voyage_no', 'container_type',
            'transport_company', 'shipper', 'terminal', 'cutoff_date', 'si_deadline', 'ship_date', 'brand_source',
        ))
        extraction = current if has_instruction else extract_fields(body, received_at=contact)
        quoted = '\n'.join(re.findall(r'^[ \t]*>[^\r\n]*', parts[0], re.M) + parts[1:])
        quoted = re.sub(r'^[ \t]*(?:>[ \t]*)+', '', quoted, flags=re.M)
        prior = extract_fields(quoted, received_at=contact).fields
        prior_number = prior.get('so_number')
        if not prior_number or (current_booking and prior_number.casefold() == current_booking.casefold()) or not has_instruction:
            quoted_country = prior.get('destination_country', '')
        extraction.fields['destination_country'] = current_fields.get('destination_country', '')
    else:
        extraction = current
    fields = extraction.fields
    scoped_fields = ('transport_company', 'booking_issuer', 'terminal', 'terminal_source', 'port', 'from_port',
                     'terminal_address', 'empty_pickup', 'terminal_address_conflict', 'empty_pickup_conflict',
                     'factory_name', 'factory_ambiguous', 'trading_house', 'shipper', 'brand', 'brand_source', 'container_so')
    for key in scoped_fields:
        fields.pop(key, None)
    warnings = list(extraction.warnings)
    if separate_depot:
        warnings.append('放箱或提箱附件仅供核对，未将其箱量、编号和有效期合并到其他单据。')
    if repeated:
        warnings.append(f'同一邮件内有 {len(repeated)} 份重复入仓通知，已保留附件，货物明细仅计一次。')
    if separate_vendor:
        warnings.append('另有未确认订舱号的 Vendor Booking，未合并其资料，请分票核对。')
    if len({number.casefold() for _, number in numbers}) > 1:
        warnings.append(f'附件含多个订舱号，当前显示 {selected}，请分票核对。')
    if mismatch:
        warnings.append('正文与附件的订舱号不同，已忽略正文中的运输公司、出港口和其他订舱资料，请核对。')
        current_fields = {}
    current_transport = current_fields.get('transport_company', '')
    trace = [entry for entry in extraction.trace if entry['rule_id'] != 'SHIP-TERM-001']
    items: list[dict] = []
    booking_fields: dict = {}
    # Brand references and bill numbers are not booking labels. Keep the
    # packing-only grouping workflow when no booking was actually specified.
    row_booking = selected
    if not row_booking and current_booking:
        labelled = labelled_booking(normalize_mail_rows(current_body)) or labelled_booking(message.subject)
        if labelled.casefold() == current_booking.casefold() or current_fields.get('booking_format') in FORMS:
            row_booking = current_booking
    for parsed in attachments:
        values = parsed.get('fields') or {}
        number = values.get('so_number')
        if number and selected and number.casefold() != selected.casefold():
            continue
        warnings.extend(parsed['warnings'])
        for row in parsed['items']:
            row_no = str(row.get('booking_no') or '').strip()
            if row_booking and row_no and row_no.casefold() != row_booking.casefold():
                warnings.append('明细含其他订舱号，仅带入当前订舱号的货物，请分票核对。')
                continue
            items.append(row)
        authoritative = parsed['kind'] in ('booking', 'delivery_order', 'truck_requisition')
        for key, value in values.items():
            if key in scoped_fields:
                continue
            if authoritative and (number or not selected) and value:
                booking_fields[key] = value
            if value and not fields.get(key):
                fields[key] = value
    if booking_fields:
        if not mismatch and body_ship_date and booking_fields.get('ship_date') not in (None, '', body_ship_date):
            warnings.append('本次正文与附件的出货日不同，已采用正文日期，请核对。')
            booking_fields['ship_date'] = body_ship_date
        fields.update(booking_fields)
        if (fields.get('booking_format') == 'Delivery Order'
                and len({i.get('contract_no') for i in items if i.get('contract_no')}) > 1):
            fields.update(contract_no='', contract_tails=[])
        if not mismatch and not current_fields.get('ambiguous_booking') and (
            country := explicit_destination_country(normalize_mail_rows(current_body))
        ):
            fields['destination_country'] = country
    if fields.get('ship_date'):
        fields['planned_ship_date'] = fields['ship_date']
    booking = fields.get('so_number', '')
    # An explicit brand column outranks a brand token in the subject or signature.
    brand_source = current_fields
    if not current_fields.get('brand_source'):
        attached_brand = _attachment_source(attachments, booking, warnings, 'brand', '品牌')
        if attached_brand.get('brand_source') or not current_fields.get('brand'):
            brand_source = attached_brand
    if brand_source.get('brand'):
        fields['brand'] = brand_source['brand']
        if brand_source.get('brand_source'):
            fields['brand_source'] = brand_source['brand_source']
    for key, label in (('shipper', '发货商'), ('container_so', '柜 S/O')):
        if value := current_fields.get(key) or _attachment_value(attachments, booking, warnings, key, label):
            fields[key] = value
    if house := current_fields.get('trading_house') or _attachment_value(attachments, booking, warnings, 'trading_house', '洋行'):
        fields['trading_house'] = house
    if current_fields.get('factory_name'):
        fields['factory_name'] = current_fields['factory_name']
    elif current_fields.get('factory_ambiguous') or _attachment_value(attachments, booking, warnings, 'factory_ambiguous', '工厂名称'):
        fields['factory_ambiguous'] = '1'
    else:
        previous_warnings = len(warnings)
        if name := _attachment_value(attachments, booking, warnings, 'factory_name', '工厂名称'):
            fields['factory_name'] = name
        elif len(warnings) > previous_warnings:
            fields['factory_ambiguous'] = '1'
    if carrier := current_transport or _attachment_value(attachments, booking, warnings, 'transport_company', '运输公司'):
        fields['transport_company'] = carrier
        trace.append({'rule_id': 'SHIP-TRANSPORT-001', 'result': {'transport_company': carrier}})
    issuer = current_fields.get('booking_issuer') or _attachment_value(attachments, booking, warnings, 'booking_issuer', '签发单位')
    if issuer:
        fields['booking_issuer'] = issuer
    origin = current_fields.get('from_port') or ''
    port = current_fields.get('port') or ''
    if not origin:
        attached = _attachment_value(attachments, booking, warnings, 'port', '出港口')
        port = attached or (port if not attachments else '')
    fields.update(port=port, from_port=origin or port)
    trace.append({'rule_id': 'SHIP-MAIL-PORT-001', 'result': {'port': port}})
    source = current_fields
    if attachments and current_fields.get('terminal_source') != 'label':
        source = _attachment_source(attachments, booking, warnings, 'terminal', '码头')
        if origin and source.get('port') and source['port'] != port:
            warnings.append('正文出港口与附件码头所在港口不同，已忽略附件码头，请核对。')
            source = {}
    terminal = source.get('terminal', '')
    if source.get('terminal_source'):
        fields['terminal_source'] = source['terminal_source']
    fields['terminal'] = terminal
    _merge_terminal_locations(fields, current_fields, attachments, warnings)
    fields['table_name'] = f"{terminal or port or '待定码头'}SO排期表"
    trace.append({'rule_id': 'SHIP-TERM-001', 'result': {'terminal': terminal, 'table_name': fields['table_name']}})
    if not fields.get('destination_country'):
        fields['destination_country'] = quoted_country
    if fields.get('so_number'):
        warnings = [w for w in warnings if 'SO/BN' not in w]
    if fields.get('si_deadline'):
        warnings = [w for w in warnings if 'SI 截止' not in w]
    if fields.get('cutoff_date'):
        warnings = [w for w in warnings if '截关' not in w]
    if fields.get('booking_format') == 'Delivery Order':
        warnings = [w for w in warnings if w not in ('未识别到 SI 截止时间，需人工补充', '未识别到截关时间，需人工补充')]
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
        'attachments': original_attachments,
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
_DELIVERY_NUMBER = re.compile(
    r'(?:Delivery[ \t]+order[ \t]+No\.?(?:[ \t]*送货单号)?|送货单号)\s*[:：]?\s*([A-Z0-9-]+)', re.I,
)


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
    text = text.replace('\xa0', ' ')
    numbers = {n.upper() for n in _DELIVERY_NUMBER.findall(text)}
    if len(numbers) > 1 or (numbers and (booking_profile(text) or is_vendor_booking(text) or labelled_booking(text))):
        return {
            'filename': filename, 'kind': 'delivery_order', 'status': 'parsed',
            'fields': {'ambiguous_booking': '1'}, 'items': [], 'text': text,
            'warnings': ['同一文件含不同送货单号或同时含入仓通知和订舱单，已跳过混合资料，请分票核对。'],
        }
    tables = read_pdf_tables(data)
    items = _delivery_order_items(tables, explicit_contract=explicit_contract)
    customer = ''
    match = re.search(r'Customer\s+([^\n]+)', text, re.I)
    if match:
        customer = re.sub(r'\s+', ' ', match.group(1)).strip()
    do_no = next(iter(numbers), '')
    contracts = list(dict.fromkeys(row.get('contract_no') for row in items if row.get('contract_no')))
    contract = contracts[0] if len(contracts) == 1 else ''
    sender = re.search(r'^Factory Name[ \t]+(.+?)[ \t]+Port of Destination', text, re.I | re.M)
    known_brand = _KNOWN_BRAND_RE.search(customer)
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
        'brand': known_brand[1].upper() if known_brand else '',
        'booking_format': 'Delivery Order',
        'delivery_date': delivery_date,
        'planned_ship_date': delivery_date,
        'ship_date': delivery_date,
        'shipment_mode': 'warehouse',
        'cargo_source': 'attachment',
        'terminal': warehouse,
        'to_port': '东莞' if warehouse or '东莞' in text else '',
        'destination_country': '中国' if ('东莞' in text or '中国' in text) else '',
        'container_type': container_type,
    }
    if re.search(r'\bSimba +Dickie +Toys\b', customer, re.I):
        fields.update(brand='SIMBA', brand_source='booking_form')
    detail = re.search(r'^Customer[ \t]+(.+?)[ \t]+Our +reference +no\.?[ \t]*[:：]?[ \t]*([^\r\n]*)',
                       text, re.I | re.M)
    if detail:
        fields['delivery_customer'] = ' '.join(detail[1].split())
        fields['delivery_reference'] = detail[2].strip()
    if sender:
        fields['shipper'] = fields['factory_name'] = sender[1].strip()
    if carrier := transport_company(text):
        fields['transport_company'] = carrier
    if origin := explicit_origin_port(text):
        fields.update(port=origin, from_port=origin)
    warnings = [] if items else ['未识别到入仓单商品明细，请人工确认表格格式']
    if len(contracts) > 1:
        warnings.append('入仓单有多个合同号，请按货物明细核对。')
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
                'factory': vendor,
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
    if carrier := transport_company(text):
        fields['transport_company'] = carrier
    if origin := explicit_origin_port(text):
        fields.update(port=origin, from_port=origin)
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
        profile = booking_profile(document.text)
        if depot := depot_document(document.text, filename):
            if profile or labelled_booking(document.text) or is_vendor_booking(document.text):
                depot = {'ambiguous_booking': '1'}
                notice = '同一文件含放箱或提箱资料及订舱单，已跳过混合资料，请分票核对。'
            else:
                notice = '放箱或提箱资料仅供核对，请提供正式订舱单。放箱有效期不作截柜时间。'
                if depot.get('reference_source') == 'filename':
                    notice += '放箱号取自文件名，请核对原件。'
            return {'filename': filename, 'kind': 'depot_document', 'status': 'parsed',
                    'fields': depot, 'items': [], 'warnings': [notice], 'text': document.text}
        # A Yang Ming shipping order may have a MILK RUN appendix with a
        # Carrier SO# column. It is not a standalone truck requisition.
        if profile != 'Yang Ming' and _TRUCK_REQUISITION.search(document.text):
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
        tables = []
        if profile in ('Yang Ming', 'WAN HAI'):
            try:
                tables = read_pdf_tables(data)
            except Exception:  # Row text is still usable even when table boundaries are missing.
                pass
        extraction = extract_fields(document.text, layout=document.layout, tables=tables)
        if re.search(r'^\s*SI\s*[:：]\s*[A-Za-z]{3}\s*\d{1,2}\s*[(（]\d{4}[)）]', document.text, re.I | re.M):
            extraction.warnings.append('另有 SI 时间批注，当前显示印刷栏时间，请核对批注后再制单。')
        if not extraction.fields.get('contract_no') and not extraction.fields.get('booking_format'):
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


def _packing_label(value) -> str:
    text = unicodedata.normalize('NFKC', str(value or '')).lower()
    return re.sub(r'[\s()._:：\[\]^]', '', text)


# These are additional columns on a recognized packing sheet, not evidence that
# an arbitrary workbook or an OCR table is a packing list.
_PACKING_LABELS = {
    'trading_house': (*_HEADER_ALIASES['trading_house'], '客名/洋行', '洋行/客名', 'trading company'),
    'brand': _HEADER_ALIASES['brand'],
    'country': (*_HEADER_ALIASES['country'], '目的地国家', 'country of destination'),
    'declare_code': ('申报货号', '出货申报货号', '报关货号', 'declare code', 'declaration code', 'declared item no'),
    'product_name': ('货物名称', '产品名称', '品名', '货名', 'product name', 'item description', 'description'),
    'product_name_zh': ('中文名称', '中文品名', '产品中文名称', '品名中文', '货物名称中文', 'chinese name'),
    'product_name_en': ('英文名称', '英文品名', '产品英文名称', '品名英文', '货物名称英文', 'english name'),
}
_PACKING_TEXT = {_packing_label(label): field for field, labels in _PACKING_LABELS.items() for label in labels}
_DIMENSIONS = ('carton_length', 'carton_width', 'carton_height')
_PACKING_NUMBERS = (
    'coefficient', 'inner_pack', *_DIMENSIONS,
    'gross_per_carton', 'net_per_carton', 'carton_volume', 'cbm_per_carton',
)
_PER_CARTON = re.compile(r'(?:单箱|每外?箱|(?:/|per)(?:外?箱|cartons?|ctns?))')


def _packing_measure(label: str) -> str:
    if re.fullmatch(r'(?:外箱)?装箱数(?:量)?(?:pcs|只|件|个)?', label):
        return 'coefficient'
    if re.fullmatch(r'(?:内装箱|内箱装箱)(?:数|数量)?(?:pcs|只|件|个)?|innerpack', label):
        return 'inner_pack'
    for field, axis in zip(_DIMENSIONS, ('长|长度|length|l', '宽|宽度|width|w', '高|高度|height|h')):
        if re.fullmatch(rf'(?:外箱|(?:outer)?carton|ctn)(?:{axis})(?:cm|厘米)', label):
            return field
    # Strip only explicit "per carton" markers. A plain CBM or weight is a
    # legacy total. New rates require a unit, and no inch or pound conversion.
    measure, each = _PER_CARTON.subn('', label)
    if each and measure and re.fullmatch(r'(?:数量|个数|件数|只数|装箱数|qty|quantity)?(?:pcs|pieces|只|件|个)?', measure):
        return 'coefficient'
    if not each:
        measure = re.sub(r'^(?:总|合计|total)', '', measure)
        if re.fullmatch(r'(?:数量|订单数量|po数量|qty|quantity|orderqty|poqty)(?:pcs|只|件|个)?', measure):
            return 'quantity'
        if re.fullmatch(r'(?:实箱数|箱数|箱|件数|cartons|ctns|noofcartons?)(?:ctns?)?', measure):
            return 'cartons'
    for kind, name in (('gross', r'(?:毛重|grossweight|gw)'), ('net', r'(?:净重|netweight|nw)')):
        if re.fullmatch(rf'(?:{name}(?:kgs?|公斤|千克)|(?:kgs?|公斤|千克){name})', measure):
            return kind + ('_per_carton' if each else '_weight')
        if not each and re.fullmatch(name, measure):
            return kind + '_weight'
    if re.fullmatch(r'(?:体积|volume|cbm)?(?:m3|cbm|立方米)', measure) or (not each and measure in ('volume', '体积')):
        return 'cbm_per_carton' if each else 'cbm'
    if each and re.fullmatch(r'(?:体积|volume)?(?:ft3|cuft|cft|立方英尺)', measure):
        return 'carton_volume'
    return ''


def _packing_columns(headers: list[str], below: list, *, explicit_contract: bool) -> dict:
    # Protect the old substring matcher from e.g. "Brand Name", "Qty/CTN"
    # or "Gross Weight / CTN (lb)" shadowing the real name, quantity or total.
    remaining = headers.copy()
    columns: dict[str, list[int]] = {}
    for index, header in enumerate(headers):
        if not header:
            continue
        label = _packing_label(header)
        if re.fullmatch(r'(?:外箱(?:尺寸|size)|cartondimensions)(?:cm|厘米)', label):
            axes = [_packing_label(cell) for cell in below[index:index + 3]]
            if axes in (['长', '宽', '高'], ['l', 'w', 'h']) and not any(headers[index + 1:index + 3]):
                for offset, field in enumerate(_DIMENSIONS):
                    columns.setdefault(field, []).append(index + offset)
            continue
        field = _PACKING_TEXT.get(label) or _packing_measure(label)
        if field:
            columns.setdefault(field, []).append(index)
            remaining[index] = ''
        elif _PER_CARTON.search(label) or re.search(r'每板|/pallet|perpallet', label):
            remaining[index] = ''
    mapping = _column_map(remaining, explicit_contract=explicit_contract)
    for field in ('gross_weight', 'net_weight', 'cbm'):
        mapping.pop(field, None)
    for field, positions in columns.items():
        if len(positions) == 1:
            mapping[field] = positions[0]
    return mapping


def _packing_items(rows: list[list], filename: str, *, explicit_contract: bool) -> list[dict]:
    for index, row in enumerate(rows[:40]):
        headers = [str(cell or '').strip().lower() for cell in row]
        # Only an exact filing label identifies the SKU. A declaration code is a separate column.
        filing = [i for i, header in enumerate(headers) if header in ('备案号', '备案货号', '工厂备案货号')]
        if len(filing) > 1:
            continue
        if filing:
            headers[filing[0]] = '货号'
        mapping = _column_map(headers, explicit_contract=explicit_contract)
        if len(mapping) < 2 or 'product_code' not in mapping:
            continue
        mapping = _packing_columns(headers, rows[index + 1] if index + 1 < len(rows) else [],
                                   explicit_contract=explicit_contract)
        if filing:
            mapping['product_code'] = filing[0]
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
            elif field in ('client', 'trading_house', 'brand', 'country', 'factory'):
                matches = header in aliases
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
    item = {
        'product_code': code,
        'product_name': str(cell('product_name') or '').strip(),
        'contract_no': str(contract or '').strip(),
        'booking_no': str(cell('booking_no') or '').strip(),
        'client': str(cell('client') or '').strip(),
        **{field: str(cell(field)).strip() for field in ('trading_house', 'brand', 'country') if cell(field)},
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
    for field in ('declare_code', 'product_name_zh', 'product_name_en'):
        value = cell(field)
        if value is not None and str(value).strip():
            item[field] = str(value).strip()
    item['product_name'] = item['product_name'] or item.get('product_name_zh') or item.get('product_name_en', '')
    for field in _PACKING_NUMBERS:
        number = _number(cell(field))
        if number is not None and math.isfinite(number) and number >= 0:
            item[field] = number
    return item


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
