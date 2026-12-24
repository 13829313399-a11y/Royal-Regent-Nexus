"""Regional booking confirmations and separate depot documents.

Require issuer and form evidence. Some PDFs store all labels before all data,
so identifiers are checked against the full text but values use visual rows.
"""
import re
from datetime import datetime


# Each tuple contains a form marker and the associated identifier pattern.
FORMS = {
    'CULines': (r'CHINA UNITED LINES LTD|CULINES INTERNATIONAL SHIPPING AGENCY',
                r'Booking No *: *(CUL[A-Z0-9-]+)'),
    'KCN': (r'Vessel CY Closing */ *截重时间', r'\b(KCN[A-Z]+\d{6,})\b'),
    'NEWNEW': (r'www\.newnewship\.com|订舱确认书\s*BOOKING CONFIRMATION',
                r'提单号 *B/L No\. *[:：] *(NNL[A-Z0-9-]+)'),
    'T.S. LINES': (r'SHANGHAI T\.S\.SHIPPING AGENCY|www\.tslines\.com',
                   r'BOOKING NO\. *: *(\d+BK\d+)'),
    'FESCO': (r'FESCO LINES HONG KONG LTD', r'\b(YTV[A-Z0-9]*\d[A-Z0-9]*) +(?:20|40|45)[A-Z]{2}\b'),
    'PIL': (r'^From *: *PIL\b', r'Booking No *: *([A-Z0-9-]*\d[A-Z0-9-]*)'),
    'PERCHERON LLC': (r'placing your booking with PERCHERON LLC',
                      r'Booking No\. +Issue Date\s+([A-Z0-9-]+)(?= +\d{4}-)'),
    # In PDF text order the ship and customer reference precede the bill.
    # Visual rows put the bill immediately next to the B/L label.
    'MOHILL LINE': (r'Booking Confirmation\b[\s\S]*?MOHILL LINE',
                    r'B/L NUMBER[ :：]*(?:\s*Loading Port\s+Discharging Port\s+Place of Delivery\s+'
                    r'CY Cut off time\s+SI Cut off time\s+Container Count:\s+船名航次\s+[^\n]+\n\S+\s+)?'
                    r'(VSL[A-Z]+\d{4,}(?:-\d+)?)\b'),
    'SINOKOR': (r'SINOKOR MERCHANT MARINE[\s\S]*?Booking Notice\s+BOOKING NO\.',
                r'(?:BOOKING NO\. *:? *|P\.I\.C Information\s+)(SNKO[A-Z0-9-]+)\b'),
    'Interasia': (r'AFR Carrier Code: *(?:AFR Carrier Code: *)?12AT\b', r'Book No(?:Book No)?\s+([A-Z0-9]{6,})\b'),
    'Feeder Release': (r'INTENDED VESSL */VOYAGE:', r'BKG NO: *(TST[A-Z0-9]+)'),
}
LAYOUTS = {'KCN', 'MOHILL LINE', 'FESCO', 'SINOKOR'}


def regional_numbers(text: str) -> dict[str, list[str]]:
    found = {}
    for name, (mark, pattern) in FORMS.items():
        if re.search(mark, text, re.I | re.M):
            numbers = [v for v in re.findall(pattern + r'(?![A-Z0-9-])', text, re.I | re.M) if re.search(r'\d', v)]
            if numbers:
                found[name] = list(dict.fromkeys(n.upper() for n in numbers))
    return found


def _value(source: str, pattern: str) -> str:
    match = re.search(pattern, source, re.I | re.M)
    return ' '.join(match[1].split()) if match else ''


def _stamp(source: str, label: str) -> str:
    value = _value(source, label + r'[ :：]*(\d{4}[-/]\d\d[-/]\d\d +\d{1,2}:?\d\d|\d{1,2}[ -][A-Z]{3}[-, ]+\d{4} +\d\d?:\d\d)')
    for fmt in ('%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M', '%Y-%m-%d %H%M', '%d %b, %Y %H:%M', '%d-%b-%Y %H:%M'):
        try:
            return datetime.strptime(value, fmt).isoformat(timespec='minutes')
        except ValueError:
            continue
    return ''


def _equipment(source: str, pattern: str) -> str:
    match = re.search(pattern, source, re.I | re.M)
    return f"{match['qty']}*{match['size'].upper()}" if match else ''


def _culines(s):
    return dict(
        vessel=_value(s, r'Trunk Vessel *: *(.+?) +ETA/ETD'),
        booking_reference=_value(s, r'Booking Ref\. No\. *: *(\S+)'),
        bill_of_lading=_value(s, r'B/L No\. *: *(\S+)'),
        contract_no=_value(s, r'Rate Agreement No *: *(\S+)'),
        shipper=_value(s, r'^Shipper *: *(.+?) +Shipping Order No *:'),
        from_port=_value(s, r'Port of Loading *: *([^\n]+)'),
        to_port=_value(s, r'Port of Discharging *: *(.+?) +ETA *:'),
        terminal=_value(s, r'Full Return CY *: *(.+?) +Full Return Date'),
        container_type=', '.join(f'{n}*{size}GP' for size, n in re.findall(r"(20|40)'DRY ST\.-(\d+)", s)),
        cutoff_date=_stamp(s, 'Port Cargo Cut-off'), si_deadline=_stamp(s, 'Doc Cut-off'),
        customs_deadline=_stamp(s, 'Customs Cut-off'),
        vgm_deadline=_stamp(s, 'VGM Cut-off'),
    )


def _kcn(s):
    size = re.search(r"^(20|40|45)['’](HQ|GP|HC) +(\d+)\b", s, re.M)
    return dict(
        vessel=_value(s, r'船名& *航次 +([^\n]+)'), from_port=_value(s, r'起运港 +([^,\n]+)'),
        to_port=_value(s, r'卸货港 +([^\n]+)'),
        container_type=f'{size[3]}*{size[1]}{size[2]}' if size else '',
        cutoff_date=_stamp(s, '截重时间'), si_deadline=_stamp(s, '截单时间'),
        vgm_deadline=_stamp(s, '截VGM时间'),
    )


def _newnew(s):
    fields = dict(
        terminal=_value(s, r'送箱地址[:：] *([^\n]+)'),
        container_type=_equipment(s, r'^(?P<qty>\d+)\*(?P<size>\d\d[A-Z]{2});'),
        cutoff_date=_stamp(s, r'CY-CUTOFF\)') or _value(s, r'CY-CUTOFF\) *: *(\d{4}-\d\d-\d\d)\b'),
        si_deadline=_stamp(s, r'SI-CUT\)'), vgm_deadline=_stamp(s, r'VGM Deadline\)'),
    )
    route = re.search(r'^([A-Z ]+),CHINA +([A-Z ,]+?) +CY-CY +(.+?) +\d{4}-', s, re.M)
    if route:
        fields.update(from_port=route[1], to_port=route[2], vessel=route[3])
    return fields


def _ts_lines(s):
    return dict(
        release_reference=_value(s, r'RELEASE ORDER NO\.: *(\S+)'),
        bill_of_lading=_value(s, r'UNBL NO\.: *(\S+)'),
        from_port=_value(s, r'PORT OF LOADING: *([^\n]+)'),
        to_port=_value(s, r'PORT OF DISCHARGE: *([^\n]+)'),
        vessel=_value(s, r'^1 +\S+ +(.+? +\d+[A-Z]) +'),
        shipper=_value(s, r'^SHIPPER: *(.+?(?:\n[^\n]+)?)\nPHONE:'),
        terminal='赤湾集装箱码头' if 'RETURN INTO: CHIWAN CONTAINER TERMINAL' in s else '',
        container_type=_equipment(s, r'CONT\.QTY/TYPE: *(?P<qty>\d+)x(?P<size>\d\d[A-Z]{2})'),
        cutoff_date=_stamp(s, 'CLOSING DATE'),
    )


def _fesco(s):
    return dict(
        vessel=_value(s, r'船名/航次: *(.+?) +Issue Date').split('/')[0].replace('--', ' '),
        from_port=_value(s, r'POL 装货港: *[^/\n]+/ *([A-Z]{5})'),
        to_port=_value(s, r'Destination目的地: *(\S+)'),
        terminal='盐田国际集装箱码头' if 'CNYTN' in s and '交重﹕国际集装箱码头' in s else '',
        container_type=_value(s, r'\bYTV[A-Z0-9]+ +(\d\d[A-Z]{2})\b'),
        cutoff_date=_stamp(s, 'CY Closing截关日期'), si_deadline=_stamp(s, 'Instruction提单截单时间'),
        vgm_deadline=_stamp(s, 'VGM Cut-off'),
    )


def _pil(s):
    return dict(
        vessel=_value(s, r'Vessel Voyage Dir *: *(.+?) +ETD'),
        shipper=_value(s, r'^Shipper *: *\n([^\n]+(?:\n[^\n]+)?) +P/O No'),
        from_port=_value(s, r'Port of Loading *: *([^\n]+)'),
        to_port=_value(s, r'Port of Discharge *: *([^\n]+)'),
        terminal=_value(s, r'^Full Return CY *: *([^\n]+)'),
        contract_no=_value(s, r'Rate Agreement No\. *: *(\S+)'),
        bill_of_lading=_value(s, r'Bill of Lading # *: *(\S+)'),
        container_type=_equipment(s, r"EQ Type/Q'ty *: *(?P<size>\d\d[A-Z]{2})-(?P<qty>\d+)"),
        cutoff_date=_stamp(s, 'Port Cargo Cut-off'), si_deadline=_stamp(s, 'Doc Cut-off'),
        vgm_deadline=_stamp(s, 'VGM Cut-off'),
    )


def _percheron(s):
    return dict(
        from_port=_value(s, r'Port of Discharge Code\n[A-Z ]+? +(CN[A-Z]{3}) '),
        to_port=_value(s, r'Port of Discharge Code\n.+ +([A-Z]{5})$'),
        vessel=_value(s, r'Vessel Voy No\. Vessel Voy No\.\n(.+? +\d+[A-Z]) +'),
        container_type=_equipment(s, r'CONTAINERS DETAILS\n(?P<qty>\d+) x (?P<size>\d\d[A-Z]{2})'),
        cutoff_date=_stamp(s, 'Cargo cut off'), si_deadline=_stamp(s, 'Shipping instructions deadline'),
        vgm_deadline=_stamp(s, 'VGM deadline'),
    )


def _mohill(s):
    return dict(
        customer_reference=_value(s, r'客户编号: *(\S+)'),
        from_port=_value(s, r'^Loading Port +(\S+)'), to_port=_value(s, r'Discharging Port +(\S+)'),
        destination=_value(s, r'Place of Delivery +([^\n]+)'),
        vessel=_value(s, r'^(.+? V\.\w+) +[A-Z]+ +\d{4}-').replace(' V.', ' '),
        terminal=_value(s, r'\d{4}-\d\d-\d\d +(\S+) +[A-Z]{5}$'),
        container_type=_equipment(s.replace("'", ''), r'Container Count: *(?P<qty>\d+)X(?P<size>\d\d[A-Z]{2})'),
        cutoff_date=_stamp(s, 'CY Cut off time'), si_deadline=_stamp(s, 'SI Cut off time'),
    )


def _sinokor(s):
    count = re.search(r"CNTR Q'ty *: *(\d\d)(H|HC|HQ|GP)x(\d+)", s)
    original = _value(s, r'^ORG Shipper *: *([^\n]+)')
    return dict(
        shipper=_value(s, r'^Shipper *: *(.+?) +P\.I\.C'), original_shipper=original,
        brand='ZURU' if original.upper() == 'ZURU INC' else '',
        vessel=_value(s, r'^VSL / VYG *: *([^\n]+)').replace('//', ' '),
        from_port=_value(s, r'^Loading *: *([^,\n]+)'),
        to_port=_value(s, r'^Discharging *: *(.+?) +Discharging Wharf'),
        terminal=_value(s, r'Loading Wharf *: *([^\n]+)'),
        container_type=f"{count[3]}*{count[1]}{'HQ' if count[2] == 'H' else count[2]}" if count else '',
        cutoff_date=_stamp(s, 'CNTR Cut'), si_deadline=_stamp(s, r'D\.O\.C Cut'),
    )


def _interasia(s):
    vessel = re.search(r'Vessel NameVessel Name\n([A-Z0-9 .-]+(?:\n[A-Z])?)\n_', s)
    size = _value(s, r'Container Size\nContainer Size\n(\d\d)\b')
    height = _value(s, r'Container Height\nContainer Height\n(\d\d)\b')
    count = _value(s, r'Container Volume\nContainer Volume\n(\d+)\b')
    kind = {'86': 'GP', '96': 'HQ'}.get(height)
    return dict(
        vessel_name=vessel[1].replace('\n', '') if vessel else '',
        voyage_no=_value(s, r'VoyageVoyage\n(\w+)'),
        from_port=_value(s, r'POL: POL: *([^,\n]+)'), to_port=_value(s, r'POD: POD: *([^\n]+)'),
        terminal='蛇口码头' if '蛇口碼頭' in s.replace('⼝', '口') else '',
        container_type=f'{count}*{size}{kind}' if count and size and kind and '\nSD\n' in s else '',
        cutoff_date=_stamp(s, r'^Close Date: Close Date'), si_deadline=_stamp(s, 'SI Cut Off Date: SI Cut Off Date'),
    )


def _feeder(s):
    # This PDF renders the time labels as outlines. Interpret only this exact two-row layout.
    stamps = re.search(r'^\d{4} \d\d \d\d (\d{4}/\d\d/\d\d \d\d:\d\d):00\n'
                       r'(\d{4}/\d\d/\d\d \d\d:\d\d):00 VGM (\d{4} \d\d \d\d \d\d \d\d)$', s, re.M)
    fields = dict(
        transport_company='', vessel=_value(s, r'INTENDED VESSL */VOYAGE: *([^\n]+)'),
        from_port=_value(s, r'起运港： *(.+?)码头'), terminal=_value(s, r'还重码头： *(\S+)'),
        loading_port=_value(s, r'Port of loading: *([^\n]+)'), to_port=_value(s, r'最终目的港: *(\w+)'),
        container_type=_equipment(s, r'FCL QTY SIZE /TYPE: *(?P<qty>\d+)\*(?P<size>\d\d[A-Z]{2})'),
    )
    if stamps:
        vgm = stamps[3].split()
        fields.update(cutoff_date=_stamp(stamps[1], '^'), customs_deadline=_stamp(stamps[2], '^'),
                      vgm_deadline=_stamp('-'.join(vgm[:3]) + ' ' + ':'.join(vgm[3:]), '^'))
    return fields


_READERS = {
    'CULines': _culines, 'KCN': _kcn, 'NEWNEW': _newnew, 'T.S. LINES': _ts_lines, 'FESCO': _fesco,
    'PIL': _pil, 'PERCHERON LLC': _percheron, 'MOHILL LINE': _mohill, 'SINOKOR': _sinokor,
    'Interasia': _interasia, 'Feeder Release': _feeder,
}


def regional_fields(name, source, warnings, number):
    s = re.sub(r'[ \t\xa0]+', ' ', source.replace('\r', ''))
    s = re.sub(r' *\n[ \n]*', '\n', s).strip()
    fields = _READERS[name](s)
    raw = fields.pop('vessel', '')
    ship = re.fullmatch(r'(.+?) *(?: / *| +)([A-Z0-9-]*\d[A-Z0-9-]*)', raw)
    if ship:
        fields.update(vessel_name=ship[1].strip(), voyage_no=ship[2])
    if name in ('NEWNEW', 'MOHILL LINE'):
        fields.update(bill_of_lading=number, booking_number_source='bill_of_lading')
    if name == 'Feeder Release':
        warnings.append('放柜纸以交重码头为准，另列大船装货港。请核对图示截止时间、实际报关船名和承运人。')
    if name == 'NEWNEW' and len(fields.get('cutoff_date', '')) == 10:
        warnings.append('截港只列日期，具体时间和 VGM 截止待确认。')
    fields.setdefault('cutoff_date', '')
    return fields


def depot_document(text: str, filename: str) -> dict | None:
    """A release reference, the pickup window and the depot are not carrier booking fields."""
    s = re.sub(r'[ \t\xa0]+', ' ', text)
    if number := _value(s, r'放箱单NO[:：] *([A-Z0-9]+-REL\d{8,})'):
        fields = dict(
            booking_format='Container Release', logistics_reference=number,
            bill_of_lading=_value(s, r'^B *L NO *: *(\S+)'),
            pickup_depot=_value(s, r'[（(]([^()（）\n]*堆场)\)?\s*[\n(]'),
            pickup_validity=_value(s, r'(\d{4}-\d\d-\d\d-\d{4}-\d\d-\d\d)'),
            pickup_agent=_value(s, r'Raise Cabinet Agent +([^\n]+)'),
            container_type=_equipment(s.replace(' ', ''), r'箱量/箱型[:：](?P<qty>\d+)x(?P<size>\d\d[A-Z]{2})'),
        )
    elif 'Release point' in s and '堆场名称' in s and '提箱点' in s:
        fields = dict(
            booking_format='Depot Pickup', pickup_depot=_value(s, r'堆场名称 +([^\n]+)'),
            container_type=_equipment(s, r'^(?P<qty>\d+)\*(?P<size>\d\d[A-Z]{2})\b'),
            logistics_reference=_value(s, r'放箱号[:：] *([A-Z0-9-]+)'),
        )
        # The reference may be an image. Keep the filename hint separate from formal numbers.
        if not fields['logistics_reference'] and (hint := _value(filename, r'提箱单 *(TST[A-Z]+\d+)\b')):
            fields.update(logistics_reference=hint, reference_source='filename')
    else:
        return None
    return fields
