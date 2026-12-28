"""Rows and table cells on bilingual carrier forms, separate from boilerplate."""
import re
from datetime import datetime


_FORM_IDS = {
    'Yang Ming': r'\bS/O\.?NO\.? *[:：]? *([A-Z0-9-]{6,})\b',
    'WAN HAI': r'\bBook No\.? *:? *([A-Z0-9-]{6,})\b',
    'PANDA EXPRESS LINE': r'Booking No\.? */ *订舱号 *[(（]打单用[)）] *[:：]? *([A-Z0-9-]{5,})\b',
    'EVERGREEN LINE': r'BOOKING NUMBER\([^)\n]*\) *: *([A-Z0-9-]{5,})',
    'ZIM': r'(?:Shipping Order No\.: *\[[A-Z]{5}\]-|\[[A-Z]{5}\]-(?=ZIM[A-Z0-9]+ *Shipping Order No\.))'
           r'(ZIM[A-Z]{2,6}\d{6,})',
    'MSC': r'^[ \t]*(\d{3}[A-Z]{2}\d{8,}[A-Z0-9]*)[ \t]*\r?$',
}


def form_booking_numbers(profile: str, text: str, layout: str) -> list[str]:
    # The PDF layout contains just the first page on some forms. Also check
    # subsequent pages before applying any appendix or equipment table.
    if profile not in _FORM_IDS:
        return []
    matches = re.findall(_FORM_IDS[profile], layout + '\n' + text, re.I | re.M)
    if profile == 'WAN HAI':
        matches.extend(re.findall(r'^([A-Z0-9-]{6,})出口碼頭', text, re.I | re.M))
    return list(dict.fromkeys(n.upper() for n in matches if re.search(r'\d', n)))


def additional_booking_numbers(text: str, layout: str, profile: str) -> set[str]:
    """Check appended forms even when their letterhead falls outside the first page."""
    issuers = {
        'MSC': r'^MEDITERRANEAN SHIPPING COMPANY S\.A\.',
        'ZIM': r'\bZIM INTEGRATED SHIPPING SERVICES\b|www\.zim\.com/help/booking-confirmation-clauses\b',
        'Yang Ming': r'^Shipping Order\s*$',
        'WAN HAI': r'萬海航運指定代理|万海航运指定代理',
        'PANDA EXPRESS LINE': r'^Panda MBL */ *提单号',
        'EVERGREEN LINE': r'^CARRIER *(?:\([^\n)]*\))? *[:：] *EVERGREEN LINE\b',
    }
    numbers = set()
    for name, issuer in issuers.items():
        if name != profile and re.search(issuer, text, re.I | re.M):
            numbers.update(form_booking_numbers(name, text, layout))
    # Shipping Order No. is a carrier booking on this form. A standalone
    # container S/O elsewhere can legitimately differ from a booking number.
    if re.search(r'^CMA CGM *(?:\(CHINA\) SHIPPING CO\. *LTD\b|SHENZHEN\s+达飞轮船)', text, re.I | re.M):
        numbers.update(re.findall(r'Shipping Order No\.?: *([A-Z0-9-]*\d[A-Z0-9-]*)\b', text, re.I))
    if re.search(r'HAPAG-LLOYD .*SHIPPING LTD', text, re.I):
        numbers.update(re.findall(r'^Our Reference: *(\d{7,10})\b', text, re.M | re.I))
    return numbers


def _match(source: str, pattern: str) -> str:
    match = re.search(pattern, source, re.I | re.M)
    return ' '.join(match[1].split()) if match else ''


def _time(value: str) -> str:
    # Some Evergreen printouts use 24-hour times with a redundant PM.
    value = re.sub(r' ((?:1[3-9]|2[0-3]):\d\d) PM$', r' \1', value)
    for fmt in ('%Y.%m.%d %H:%M', '%Y%m%d %H:%M', '%Y/%m/%d %I:%M %p', '%Y/%m/%d %H:%M',
                '%Y-%m-%d %H:%M'):
        try:
            return datetime.strptime(value, fmt).isoformat(timespec='minutes')
        except ValueError:
            continue
    return ''


def _yang_ming(source: str, tables: list, warnings: list[str], booking: str) -> dict:
    fields = {
        'shipper': _match(source, r'^Shipper *: *([^\n]+)'),
        'from_port': _match(source, r'Port Of Loading: *([A-Z]{5})\b'),
        'to_port': _match(source, r'Final Discharge Port[^:\n]*: *([A-Z]{5})\b'),
        'destination': _match(source, r'Final Destination[^:\n]*: *([A-Z]{5})\b'),
        'cutoff_date': _time(_match(source, r'截关日: *(\d{4}\.\d\d\.\d\d \d\d:\d\d)')),
    }
    if ship := re.search(r'Vessel/Voyage\(大船\*?\): *([^\n]+?) +- +([A-Z0-9]+)\b', source, re.I):
        fields.update(vessel_name=ship[1].strip(), voyage_no=ship[2])
    if re.search(r'还重柜点 +YICT\b', source):
        fields['terminal'] = '盐田国际集装箱码头'
    elif terminal := _match(source, r'还重柜点 +(MCT *[（(]海星港口[）)])'):
        fields['terminal'] = terminal
    if size := re.search(r'Size\(\*\) Quantity\(\*\)[^\n]*\n(20|40|45)(DC|GP|HQ|HC) +(\d+)\b', source):
        fields['container_type'] = f"{size[3]}*{size[1]}{'GP' if size[2] == 'DC' else size[2]}"
    # VGM is the last of four times. A missing cell must not shift the manifest time into VGM.
    stamps = _match(source, r'VSL VGM Date[^\n]*\n([^\n]+)')
    times = re.findall(r'\d{4}\.\d\d\.\d\d \d\d:\d\d', stamps)
    if len(times) == 4:
        fields['vgm_deadline'] = _time(times[-1])
    if len(fields['shipper']) == 37 and re.search(r' [A-Z]$', fields['shipper']):
        warnings.append('阳明发货商名称在原件中被截短，请核对完整抬头。')
    cases, pos, refs = set(), [], []
    for table in tables:
        if not table:
            continue
        header = [' '.join((cell or '').split()) for cell in table[0]]
        if 'Cust PO Nbr' in header and 'Carrier SO#' in header:
            for row in table[1:]:
                cells = {key: ''.join((value or '').split()) for key, value in zip(header, row)}
                if not booking or cells.get('Carrier SO#') != booking:
                    continue
                if po := cells.get('Cust PO Nbr'):
                    pos.append(po)
                if ref := cells.get('3PL SO#'):
                    refs.append(ref)
        else:
            for row in table:
                for cell in row:
                    case = re.fullmatch(r'Contra(?:ct|ce)No\./CaseID:\s*([A-Z0-9/-]{3,40})', (cell or '').strip(), re.I)
                    if case and re.search(r'\d', case[1]):
                        cases.add(case[1])
    if len(cases) == 1:
        fields['contract_no'] = cases.pop()
    elif 'CaseID' in source:
        warnings.append('请核对阳明合同号栏，客户 PO 和 3PL SO 未填入合同号。')
    if pos:
        fields['po_numbers'] = list(dict.fromkeys(pos))
        fields['po_no'] = ' / '.join(fields['po_numbers'])
    if refs:
        fields['logistics_references'] = list(dict.fromkeys(refs))
    return fields


def _wan_hai(source: str, tables: list, warnings: list[str]) -> dict:
    fields = {
        'shipper': _match(source, r'^(?:托運人|托运人) +([^\n]+)'),
        'from_port': _match(source, r'(?:出口碼頭|出口码头)[^\n]*\n([A-Z]{5})\b'),
        'to_port': _match(source, r'\bPOD +(.+?) +Bill No\.'),
        'cutoff_date': _time(_match(source, r'\bCLOSE DATE *:? *(\d{8} \d\d:\d\d)')),
        'si_deadline': _time(_match(source, r'\bS/I CUTOFF DATE *:? *(\d{8} \d\d:\d\d)')),
        'vgm_deadline': _time(_match(source, r'\bVGM CUT OFF DATE *:? *(\d{8} \d\d:\d\d)')),
    }
    if ship := re.search(r'航名/航次 +([^/\n]+)/ *([A-Z0-9-]+)\b', source):
        fields.update(vessel_name=ship[1].strip(), voyage_no=ship[2])
    # Empty equipment columns disappear from plain PDF text. Align by header.
    sizes = {'20': '20GP', '40': '40GP', 'HQ': '40HQ'}
    for table in tables:
        for header, row in zip(table, table[1:]):
            labels = [(cell or '').strip(" '’") for cell in header]
            if '開倉日期' not in labels or 'TYPE' not in labels or 'HQ' not in labels:
                continue
            if len(row) != len(header) or any(key == '45' and value for key, value in zip(labels, row)):
                warnings.append('万海柜量或 45 尺柜型需核对原件。')
                return fields
            counts = [f'{value}*{sizes[key]}' for key, value in zip(labels, row)
                      if key in sizes and re.fullmatch(r'[1-9]\d*', value or '')]
            if counts:
                fields['container_type'] = ', '.join(counts)
    if not fields.get('container_type'):
        warnings.append('万海柜量未能对齐柜型列，请核对原件。')
    if fields['from_port'] == 'CNSKU' and '使用鹽田國際碼頭' in source:
        warnings.append('万海出口码头栏为 CNSKU（蛇口），页脚另提及盐田，请核对具体码头。')
    return fields


def _panda(source: str, warnings: list[str]) -> dict:
    """For the Yantian feeder form use receipt for handoff and the main-line sailing for documents."""
    def timestamp(label: str) -> str:
        return _time(_match(source, rf'^{label} */ *[^0-9\n]*(\d{{4}}-\d\d-\d\d \d\d:\d\d)'))

    receipt = _match(source, r'^Place of Receipt */ *收货地 +([A-Z]{5})\b')
    fields = {
        'bill_of_lading': _match(source, r'^Panda MBL */ *提单号 +([A-Z0-9-]{6,})\b'),
        'shipper': _match(source, r'^Shipper */ *托运人 +([^\n]+)'),
        'place_of_receipt': receipt,
        'from_port': receipt,
        'loading_port': _match(source, r'^Port of Loading */ *装货港 +([A-Z]{5})\b'),
        'to_port': _match(source, r'^Port of Discharge */ *卸货港 +([A-Z]{5})\b'),
        'destination': _match(source, r'^Final Destination */ *目的地 +([A-Z]{5})\b'),
        'cutoff_date': timestamp('First Load Vessel CY Closing'),
        'si_deadline': timestamp('First Load Vessel SI Closing'),
        'vgm_deadline': timestamp('First Load Vessel VGM Closing'),
        'release_deadline': timestamp('First Load Vessel CV Closing'),
        'feeder_etd': timestamp('First Load Vessel ETD date'),
        'main_line_etd': timestamp('Port of Loading ETD date'),
    }
    for label, prefix in (('头程船', 'feeder_'), (r'班轮 *& *航次', '')):
        route = re.search(rf'/ *{label} +([^/\n]+?) */ *([A-Z0-9-]+) *$', source, re.M | re.I)
        if route:
            fields[prefix + 'vessel_name'] = route[1].strip()
            fields[prefix + 'voyage_no'] = route[2]
    if not fields.get('vessel_name'):
        warnings.append('PANDA 班轮船名航次未识别，请核对原件，头程船只作参考。')
    if fields.get('feeder_vessel_name'):
        warnings.append(f"头程 {fields['feeder_vessel_name']} / {fields['feeder_voyage_no']}，"
                        f"班轮装货港 {fields['loading_port'] or '待核对'}。头程船名航次需在报关前确认。")
    equipment = re.findall(r'^(\d+) +X +(20|40|45)(HC|HQ|GP|RF)\b', source, re.M | re.I)
    fields['container_type'] = ', '.join(f'{qty}*{size}{kind.upper()}' for qty, size, kind in equipment)
    return fields


def _evergreen(source: str) -> dict:
    stamp = r' *[:：] *(\d{4}/\d\d/\d\d \d{1,2}:\d\d(?: [AP]M)?)'
    fields = {
        'shipper': _match(source, r'^SHIPPER *\(发货人\) *: *([^\n]+)'),
        'from_port': _match(source, r'PORT OF LOADING *\(装货港\): *([^,\n]+)'),
        'to_port': _match(source, r'PORT OF DISCHARGE *\(卸货港\): *([^,\n]+)'),
        'destination': _match(source, r'PLACE OF DELIVERY *\(交货地\): *([^\n]+)'),
        'cutoff_date': _time(_match(source, r'^截关时间' + stamp)),
        'si_deadline': _time(_match(source, r'^提单补料截止时间' + stamp)),
        'vgm_deadline': _time(_match(source, r'^VGM CUT OFF via EDI/WEB/APP' + stamp)),
        'terminal': _match(source, r'^重箱返还处 *[:：] *([^\n]+)').removesuffix('有限公司'),
    }
    contracts = set(re.findall(r'^协约号 *[:：] *([A-Z0-9/-]{4,})\b', source, re.M))
    if len(contracts) == 1:
        fields['contract_no'] = contracts.pop()
    if bill := _match(source, r'\*B/L NO\. *([A-Z0-9-]{5,})\b'):
        fields['bill_of_lading'] = bill
    pos = re.findall(r'P\.O\. NO\.?: *([0-9-]+) *PO TYPE:', source, re.I)
    if pos:
        fields['po_numbers'] = list(dict.fromkeys(pos))
        fields['po_no'] = ' / '.join(fields['po_numbers'])
    if manifest := _match(source, r'^舱单截止时间' + stamp):
        fields['manifest_deadline'] = _time(manifest)
    if ship := re.search(r'VESSEL/VOYAGE\([^)\n]*\): *([^\n]+?)(?: *[/／] *| +)([\dA-Z-]*\d[A-Z-]*) *$', source, re.M):
        fields.update(vessel_name=ship[1].strip(), voyage_no=ship[2])
    sizes = re.findall(r"^(\d+) */ *(20|40|45)' +(HI-CUBE|DRY|GP)\b", source, re.M)
    fields['container_type'] = ', '.join(f"{n}*{size}{'HQ' if kind == 'HI-CUBE' else 'GP'}" for n, size, kind in sizes)
    return fields


def carrier_form(profile: str, source: str, tables: list, warnings: list[str], booking: str) -> dict:
    source = source.replace('\r', '')
    if profile == 'Yang Ming':
        return _yang_ming(source, tables, warnings, booking)
    if profile == 'WAN HAI':
        return _wan_hai(source, tables, warnings)
    if profile == 'PANDA EXPRESS LINE':
        return _panda(source, warnings)
    if profile == 'EVERGREEN LINE':
        fields = _evergreen(source)
        if '协约号' in source and not fields.get('contract_no'):
            warnings.append('长荣协约号为空或存在多项，请核对合同号。')
        if fields.get('manifest_deadline') and not fields.get('si_deadline'):
            warnings.append(f"舱单截止 {fields['manifest_deadline'].replace('T', ' ')}，请另行核实提单补料时间。")
        if len(fields['shipper']) == 70:
            warnings.append('长荣发货商抬头可能被截短，请核对完整名称。')
        return fields
    raise ValueError('Unsupported booking layout')
