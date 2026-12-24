"""Recognize issuer-specific booking layouts, without using vessel names as carriers."""
import re
from datetime import datetime

from .regional_forms import LAYOUTS, regional_numbers

# Both the document type and issuer evidence must be present. A vessel, an
# isolated booking prefix, an agency contact or a tracking link is insufficient.
_PROFILES = (
    # The Hong Kong form omits SHIPPING. Require its letterhead next to
    # the title, not just a reference to the local office in the contacts.
    ('Hapag-Lloyd', r'Booking Confirmation(?: Update)?\b',
     r'^HAPAG-LLOYD \(CHINA\) SHIPPING LTD\b|^Booking Confirmation(?: Update)?(?: *\(\d+\))?\s+'
     r'(?:Hapag-Lloyd\s+)?HAPAG-LLOYD *\(CHINA\) *LTD\b'),
    ('ONE', r'Booking Receipt Notice', r'^From *: *Ocean Network Express\b'),
    ('MSC', r'^BOOKING NOTE\b', r'^MEDITERRANEAN SHIPPING COMPANY S\.A\.'),
    ('OOCL', r'^BOOKING ACKNOWLEDGEMENT\b', r'^USA CARRIER CODE *: *OOLU\b'),
    ('OOCL', r'^BOOKING ACKNOWLEDGEMENT\b', r'\bINTENDED FCL CONTAINER DELIVERY CUT-OFF\b[\s\S]*?(?:My OOCL Center|我的OOCL中心|indemnify OOCL\b)'),
    ('Yang Ming', r'^Shipping Order\b', r'\bYang *Ming Marine Transport|运编号 *[:：] *[A-Z0-9]+YMJA\b|阳明深圳'),
    ('WAN HAI', r'\bBook No\b', r'萬海航運指定代理|万海航运指定代理'),
    ('PANDA EXPRESS LINE', r'\bBooking Confirmation +盐田订舱确认单', r'^Panda MBL */ *提单号'),
    ('EVERGREEN LINE', r'BOOKING\s+CONFIRMATION\b', r'^CARRIER *(?:\([^\n)]*\))? *[:：] *EVERGREEN LINE\b'),
    ('CMA CGM', r'Booking Confirmation\b', r'^CMA CGM *\(CHINA\) SHIPPING CO\. *LTD\b'),
    ('CMA CGM', r'Booking Confirmation\b', r'^CMA CGM SHENZHEN\s+达飞轮船'),
    ('ZIM', r'^BOOKING CONFIRMATION\b', r'\bZIM INTEGRATED SHIPPING SERVICES\b|www\.zim\.com/help/booking-confirmation-clauses\b'),
    ('Maersk A/S', r'\bBOOKING (?:AMENDMENT|CONFIRMATION)\b', r'\bbooking with Maersk A/S,? as Carrier\b'),
)
_LAYOUT_PROFILES = {'ONE': 1, 'MSC': 2, 'ZIM': 1, 'CMA CGM': 2, 'Yang Ming': 1, 'WAN HAI': 1,
                    'EVERGREEN LINE': 2, 'PANDA EXPRESS LINE': 1}


def booking_profile(text: str) -> str:
    header = re.sub(r'[ \t]+', ' ', text[:5000].replace('\r', '')).replace('\n ', '\n').strip()
    for name, title, issuer in _PROFILES:
        if not re.search(title, header, re.I | re.M):
            continue
        if re.search(issuer, text if name == 'ZIM' else header, re.I | re.M):
            if name == 'Yang Ming' and not re.search(r'Vessel/Voyage\(大船|S/O\.NO\.', header, re.I):
                continue
            if name == 'WAN HAI' and not re.search(r'SCAC CODE *: *WHLC\b|航名/航次', header, re.I):
                continue
            if name == 'ZIM' and not re.search(r'\bZIM[A-Z]{2,6}\d{6,}', header, re.I):
                continue
            return name
    return next(iter(regional_numbers(header)), '')


def booking_layout_pages(text: str) -> int:
    profile = booking_profile(text)
    return 1 if profile in LAYOUTS else _LAYOUT_PROFILES.get(profile, 0)


def is_vendor_booking(text: str) -> bool:
    header = ' '.join(text.lower().split())
    return all(label in header for label in (
        'powered by infor nexus', 'vendor booking request ref number',
        'lsp reference number', 'carrier booking number',
    ))


def vendor_columns(layout: str) -> dict[str, str]:
    """Infor Nexus centers values under left-aligned headings. Keep empty cells empty."""
    columns = (
        ('Shipper Name', 'Shipper Address'),
        ('LSP Reference Number', 'Place of Delivery'),
        ('placeofReceipt', 'Estimated Cargo Ready Date'),
        ('Status', 'Carrier Booking Number', 'BL / Waybill #'),
        ('Method/Mode', 'Shipment Load Type', 'Vessel'),
        ('Voyage Number', 'Incoterm', 'Freight Pay Method'),
        ('Dispatch Date', 'Arrival Date', 'Entry Date'),
    )
    lines = [line for line in layout.splitlines() if line.strip()]
    headings = {' '.join(labels) for labels in columns}
    cells = {}
    for header, values in zip(lines, lines[1:]):
        if ' '.join(values.split()) in headings:
            continue
        for labels in columns:
            if ' '.join(header.split()) != ' '.join(labels):
                continue
            starts = [header.find(label) for label in labels]
            if min(starts) < 0:
                continue
            for key, start, end in zip(labels, starts, starts[1:] + [len(values)]):
                cells[key] = ' '.join(values[start:end].split())
    return cells


def _date_time(value: str) -> str:
    for fmt in ('%d%b%y %H:%M', '%d-%b-%Y %H:%M', '%d %b %Y %H:%M', '%d/%m/%Y %H:%M',
                '%Y/%m/%d %H:%M', '%b %d, %Y %H:%M'):
        try:
            return datetime.strptime(value, fmt).isoformat(timespec='minutes')
        except ValueError:
            continue
    return ''


def _label_time(text: str, pattern: str) -> str:
    match = re.search(pattern + r'[ \t:：]*(\d{1,2}(?:[ -]?[a-z]{3}[ -]?|/\d{2}/)\d{2,4}[ \t]+\d\d?:\d\d)\b', text, re.I)
    return _date_time(match[1]) if match else ''


def _hapag_time(text: str, label: str) -> str:
    location = r'\s+(?:[A-Z ]+\s+)?\(?[A-Z]{5}\)?\s*'
    rows = re.sub(r'(\d{2}-[A-Za-z]{3}-\d{4})\s*\n(\d\d:\d\d)', r'\1 \2', text)
    return _label_time(rows, label + location)


def _zim_times(layout: str) -> tuple[str, str]:
    # In the Shenzhen PDF the four Chinese labels are outlines. Read only
    # the known two-column block between the unit reference and VGM.
    stamp = r'(\d{2}/\d{2}/\d{4} \d\d:\d\d)'
    block = re.search(
        rf'^ZIM[A-Z]+\d+/\w+ [^\n]*\n{stamp}\n{stamp} {stamp}\n:?{stamp}\nVGM Closing Date:',
        layout, re.M | re.I,
    )
    if not block:
        return '', ''
    si, opening, cargo, release = (_date_time(value) for value in block.groups())
    if si and opening and opening <= cargo <= release and si <= cargo:
        return cargo, si
    return '', ''


def _oocl_deadline_block(text: str) -> list[str]:
    # This version emits all four labels before all four timestamps.
    block = re.search(r'INTENDED FCL CONTAINER DELIVERY CUT-OFF\s+INTENDED VGM CUT-OFF\s+'
                      r'INTENDED SHIPPING INSTRUCTION CUT-OFF\s+CUSTOMS RELEASE VOUCHER SUBMISSION CUTOFF'
                      r'[\s)]*(([0-9]{1,2} [A-Za-z]{3} \d{4} \d\d:\d\d[ :\r\n]*){4})', text)
    return [_date_time(s) for s in re.findall(r'\d{1,2} [A-Za-z]{3} \d{4} \d\d:\d\d', block[1])] if block else []


def booking_deadlines(profile: str, text: str, layout: str) -> tuple[str, str] | None:
    """Do not let a blank label consume the adjacent VGM, gate-open or ETD date."""
    if profile == 'ONE':
        source = layout or text
        cargo_source = source if re.search('Port Cargo Cut-off', source, re.I) else text
        cutoff = _label_time(cargo_source, r'Port Cargo Cut-off') or _label_time(source, r'Full Return CY Cut-off')
        if not cutoff:
            reverse = re.search(r'^(\d{2}[A-Z]{3}\d{2} \d\d:\d\d) (?:Rate Agreement|Service Contract) No\.?[^\n]*Port Cargo Cut[ -]?off', text, re.I | re.M)
            cutoff = _date_time(reverse[1]) if reverse else ''
        doc_source = source if re.search('Doc Cut-off', source, re.I) else text
        return cutoff, _label_time(doc_source, r'Doc Cut-off')
    if profile == 'MSC':
        source = layout or text
        # This embedded font has no Chinese Unicode map. The four labels
        # below are the text-layer equivalents of CY opening, CY, SI and VGM.
        if 'BOS(QR:' in source and 'BOP2QR:' in source and '(Shipping Instruction)' in source:
            return _label_time(source, r'(?m)^BOP2QR'), _label_time(source, r'\(Shipping Instruction\) P2QR')
        return _label_time(source, '交重截数时间'), _label_time(source, r'提单补料[^\n]{0,40}截数时间')
    if profile == 'ZIM':
        cargo, si = _zim_times(layout)
        return _label_time(text, '截重柜时间') or cargo, _label_time(text, '截补料时间') or si
    if profile == 'OOCL':
        if block := _oocl_deadline_block(text):
            return block[0], block[2]
        return (_label_time(text, 'INTENDED FCL CONTAINER DELIVERY CUT-OFF'),
                _label_time(text, 'INTENDED SHIPPING INSTRUCTION CUT-OFF'))
    if profile == 'CMA CGM':
        source = layout or text
        return (_label_time(source, r'Port Cut-off Date/Time:(?:Port Of Discharge:[^\n\d]{1,64})?'),
                _label_time(source, 'SI Cut-Off Date/Time'))
    if profile == 'Hapag-Lloyd':
        # OCR can put the label, location and time on three separate lines.
        return (_hapag_time(text, r'FCL delivery (?:date|cut-off)'),
                _hapag_time(text, 'Shipping instruction closing'))
    return None


MSC_SHIPMENT_ID = re.compile(r'\bShipment +ID *[:：#]? *([A-Z0-9-]*\d[A-Z0-9-]*)\b', re.I)


def _msc_rows(layout: str) -> dict:
    extra = {}
    if contract := re.search(r'Service Contract no\.? *[\\/] *VIP Code *: *([A-Z0-9/-]{4,40})\b', layout, re.I):
        extra['contract_no'] = contract[1]
    if shipper := re.search(r'^\*\+,: *(.+?) +PROFORMA ETA:', layout, re.M):
        extra['shipper'] = shipper[1]
    if dry := re.search(r"^(?:01/23|柜型/数量): *(20|40)['’] DRY VAN(?: *\(| *$)", layout, re.M):
        # A single size is printed but there is no stated count on this version.
        extra['container_type'] = dry[1] + 'GP'
    if route := re.search(r'^6\+5: *([^;\n]+);[^\n]+\n789: *([^/\n]+?) */ *SubLocation', layout, re.M):
        extra.update(to_port=route[1], destination=route[2])
    if bill := re.search(r'^(?:>\?\)|提单号): *(MEDU[A-Z0-9]+)\b', layout, re.M):
        extra['bill_of_lading'] = bill[1]
    if shipment := MSC_SHIPMENT_ID.search(layout):
        extra['shipment_id'] = shipment[1]
    if ship := re.search(r'^船名/航次: *([^\n/]+?) */ *([A-Z0-9-]*\d[A-Z0-9-]*)\b', layout, re.I | re.M):
        extra.update(vessel_name=ship[1].strip(), voyage_no=ship[2])
    if size := re.search(r'^(40|45)FT HIGH CUBE\s+(?:\(INCORRECT ISO CODE\)\s+)?(\d+)\s+Total +\2\b',
                         layout, re.M):
        extra['container_type'] = f'{size[2]}*{size[1]}HQ'
    if 'VGM (Verified Gross Mass)' in layout:
        if vgm := _label_time(layout, r'(?m)^1\) *(?:defgMN>B8PcQR|通过电子方式提交的截止时间)'):
            extra['vgm_deadline'] = vgm
    return extra


def carrier_supplement(profile: str, text: str, layout: str, booking_date: str) -> dict:
    """Keep carrier VGM and a customer's separate handwritten instruction out of SI/CY."""
    extra = {}
    if profile == 'MSC':
        return _msc_rows(layout or text)
    if profile == 'OOCL':
        voyage = re.search(r'INTENDED VESSEL/VOYAGE *: *([^\n]+?) +(\d+(?:-\d+)?[A-Z]?) *\r?$', text, re.M | re.I)
        if voyage:
            extra.update(vessel_name=voyage[1].strip(), voyage_no=voyage[2])
        if discharge := re.search(r'PORT OF DISCHARGE *: *([^/\n]+?) +/', text, re.I):
            extra['to_port'] = discharge[1]
        if block := _oocl_deadline_block(text):
            extra['vgm_deadline'] = block[1]
            extra['customs_deadline'] = block[3]
        elif vgm := _label_time(text, 'INTENDED VGM CUT-OFF'):
            extra['vgm_deadline'] = vgm
        if final := re.search(r'^FINAL DESTINATION *: *([^\n]*United\s+States)\b', text, re.M | re.I):
            extra['destination'] = ' '.join(final[1].split())
    if profile == 'COSCO SHIPPING Lines':
        general = re.search(r"(?:BOOKING QTY SIZE/TYPE|总箱型/尺寸): *(\d+) *X *(20|40)' General Purpose Container", text, re.I)
        if general:
            extra['container_type'] = f'{general[1]}*{general[2]}GP'
        if route := re.search(r'交货地: *(Dublin[^\n]*?Republic of\s+Ireland)\b', text, re.I):
            extra['destination'] = ' '.join(route[1].split())
        if route := re.search(r'交货地: *([^\n]*?United\s+States)\b', text, re.I):
            extra['destination'] = ' '.join(route[1].split())
        if vgm := _label_time(text, r'VGM *截止时间'):
            extra['vgm_deadline'] = vgm
    if profile == 'ZIM':
        if vgm := _label_time(layout or text, 'VGM Closing Date'):
            extra['vgm_deadline'] = vgm
    if profile == 'Hapag-Lloyd':
        if vgm := _hapag_time(text, r'VGM cut[ -]off'):
            extra['vgm_deadline'] = vgm
        if route := re.search(r'\(CN[A-Z]{3}\)\s+([A-Z][A-Z ,.-]+)\n[^\n]+\n\(([A-Z]{5})\)\s+Vessel', text):
            extra.update(to_port=route[1].strip(), destination=route[2] + ' ' + route[1].strip())
        refs = set(re.findall(r'Customer[^\S\n]+Reference:[ \t]*([A-Z0-9][A-Z0-9./_-]*\d[A-Z0-9./_-]*)', text, re.I))
        if len(refs) == 1:
            extra['customer_reference'] = refs.pop()
        bills = set(re.findall(r'BL/SWB (?:\(No\)s|No\(s\))\.?:\s*(HLCU[A-Z0-9]{6,})\b', text, re.I))
        if len(bills) == 1:
            extra['bill_of_lading'] = bills.pop()
        cargo = re.search(r'Cargo Details Cargo: *PO NO\. *([\d.]*\d), *CASDON PO +(\d+)\b', text, re.I)
        if cargo:
            extra.update(po_numbers=[cargo[1], cargo[2]], po_no=f'{cargo[1]} / {cargo[2]}')
    if profile == 'HMM':
        if pod := re.search(r'Port of Discharging *: *(.+?) +TML *:', text, re.I):
            extra['to_port'] = pod[1]
        if vgm := re.search(r'VGM Cut-off +(\d{4}/\d\d/\d\d \d\d:\d\d)', text, re.I):
            extra['vgm_deadline'] = _date_time(vgm[1])
    if profile == 'Maersk A/S':
        if vgm := re.search(r'VGM Submission Deadline: *[A-Za-z]+, *([A-Za-z]{3} \d\d?, \d{4} \d\d:\d\d)', text, re.I):
            extra['vgm_deadline'] = _date_time(vgm[1])
    if profile == 'ONE':
        source = layout or text
        # The equipment cell may have several comma-separated sizes before
        # Block Stowage. Never treat the block number as another container.
        cell = re.search(r"EQ\s+Type/\s*Q'\s*ty\s*:\s*([^\n(,]+(?:,\s*[^\n(,]+)*)", source, re.I)
        if cell:
            sizes = re.findall(r"(20|40|45)'DRY\s*(HC)?\.?-(\d+)\b", cell[1], re.I)
            if sizes:
                extra['container_type'] = ', '.join(f"{qty}*{size}{'HQ' if high else 'GP'}"
                                                    for size, high, qty in sizes)
        if ref := re.search(r'BKG Ref\. No *: *([A-Z0-9-]*\d[A-Z0-9-]*)\b', source, re.I):
            extra['booking_reference'] = ref[1]
        vgm_source = source if re.search('VGM Cut-off', source, re.I) else text
        if vgm := _label_time(vgm_source, 'VGM Cut-off'):
            extra['vgm_deadline'] = vgm
        if bill := re.search(r'B *i *l *l +o *f +L *a *d *i *n *g *# *:\s*(ONEY[A-Z0-9]+)\b', source + '\n' + text, re.I):
            extra['bill_of_lading'] = bill[1]
        if date := re.search(r'BKG Date *: *(\d{2}[a-z]{3}\d{2})\b', source + '\n' + text, re.I):
            if stamp := _date_time(date[1] + ' 00:00'):
                extra['booking_date'] = stamp[:10]
    if profile != 'CMA CGM':
        return extra
    text = text.replace('\r', '')
    if bill := re.search(r'Vessel/Voyage:[^\n]+ B/L +([A-Z0-9-]*\d[A-Z0-9-]*)\b', layout or text, re.I):
        extra['bill_of_lading'] = bill[1]
    if vgm := _label_time(layout or text, 'VGM Cut-Off Date/Time'):
        extra['vgm_deadline'] = vgm
    pos = re.findall(r'^[ \t]*(POHK-\d{2}-\d+-\d+)[ \t]*$', text, re.I | re.M)
    if pos:
        extra['po_numbers'] = list(dict.fromkeys(po.upper() for po in pos))
        extra['po_no'] = ' / '.join(extra['po_numbers'])
    if pos and re.search(r'^[ \t]*FM *[:：] *JUST PLAY */ *KENT[ \t]*$', text, re.I | re.M):
        extra.update(brand='JUST PLAY', brand_source='fm')
    notes = re.findall(r'^[ \t]*SI *& *VGM *[:：] *(\d{1,2}/\d{1,2}) *\((\d{1,2}:\d\d)\) *(AM|PM)[ \t]*$', text, re.I | re.M)
    if len(notes) == 1 and booking_date:
        day, time, period = notes[0]
        try:
            issued = datetime.fromisoformat(booking_date)
            note = datetime.strptime(f'{issued.year}/{day} {time}{period}', '%Y/%m/%d %I:%M%p')
            if 0 <= (note - issued).days <= 90:
                extra['customer_si_vgm_deadline'] = note.isoformat(timespec='minutes')
        except ValueError:
            pass
    return extra


def maersk_equipment(text: str) -> str:
    # The final two numbers are feet and inches of height, not additional boxes.
    rows = re.findall(
        r'^[ \t]*(\d{1,3})[ \t\n]+(20|40)[ \t]+DRY[ \t\n]+([89])[ \t]*6\b',
        text.replace('\r', ''), re.I | re.M,
    )
    return ', '.join(f"{count}*{size}{'HQ' if height == '9' else 'GP'}" for count, size, height in rows)


def shipper_names(text: str) -> set[str]:
    names = set()
    for row in re.findall(r'^[ \t]*(?:发货人|发货商|托运人|shipper)[ \t]*[:：]([^\r\n]{1,240})', text, re.I | re.M):
        value = re.split(r'\s+(?:Forwarder|Consignee|Notify(?: Party)?|PROFORMA ETA|收货人|收货商|运输公司)\s*[:：]', row, flags=re.I)[0]
        value = ' '.join(value.split())
        if value and value.upper() not in {'-', '/', 'N/A', 'TBD', '待定', '无'}:
            names.add(value)
    return names
