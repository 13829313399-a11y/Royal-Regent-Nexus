"""Recover field boundaries in short booking instructions and pasted mail tables."""
import re

# A separator alone is not a field boundary: company names and routes contain
# commas, slashes and spaces. Require a known next label and its delimiter.
_LABEL = re.compile(
    r'(?:订[舱仓](?:编|单)?号|柜[ \t]*S[ \t]*/[ \t]*[O0]|提单号|合同(?:编)?号|合约号|客户PO|箱唛|订单号|'
    r'运输公司|承运(?:人|商|公司)|船公司|船名(?:[ \t]*/?[ \t]*航次)?|航次(?:号)?|柜型|箱型|'
    r'发货商|发货人|托运人|收货人|收货商|客户(?:名称)?|品牌(?:名称)?|洋行|工厂(?:名称)?|'
    r'出港口|起运港|装货港|装港|(?:挂靠)?码头|码头地址|还重柜点|提空[柜箱](?:地点|地址|点)?|目的港|卸货港|目的国家?|出口国家|'
    r'(?:出货|走货|出运|提货|交仓)(?:日期|时间|日)?|'
    r'(?:截关|截重?柜|截补料|截单|交柜截止|到货截止|补料截止|开船|开仓|截VGM)(?:时间|日期)?|'
    r'(?:Carrier +)?(?:Booking|BKG|S/?O|B/L|Contract|P\.?O\.?|Voy(?:age)?)(?: +(?:No\.?|Number))?|'
    r'Service Contract(?: No\.?)?|Shipping Order(?: No\.?)?|S/C|'
    r'(?:(?:Ocean|Pre|Post) +)?Carrier(?: +Name)?|Shipping Line|Transport(?:ation)? Company|'
    r'Shipper|Consignee|Forwarder|Customer|Brand(?: Name)?|'
    r'(?:Vessel|VSL)(?: Name| */ *Voy(?:age)?)?|Container Type|'
    r'POL|POD|Port of (?:Loading|Discharge)|(?:(?:Loading|Discharge|Destination) )?Terminal|Destination(?: Country)?|'
    r'(?:CY|S/?I|VGM|Cargo|Doc) *(?:Cut[- ]?off|Closing)|ETD|ETA)',
    re.I,
)
_INLINE = re.compile(r'(?:^|(?<=[ \t,，;；|]))(' + _LABEL.pattern + r')[ \t]*[:：=]', re.I)
_EMPTY = {'-', '—', '/', 'N/A', 'NONE', 'TBD', 'TBA', '待定', '未定', '待确认', '无'}


def _label(value: str) -> str:
    name = value.rstrip(':：').strip()
    return name if _LABEL.fullmatch(name) else ''


def _row(label: str, value: str) -> str:
    # Preserve an empty cell as an explicit blank. Several PDF labels allow
    # a value on the next line, which would otherwise consume the next cell.
    return f'{label}: {value or "-"}'


def normalize_mail_rows(text: str) -> str:
    """Turn unambiguous label/value cells into one field per line."""
    lines = text.replace('\xa0', ' ').splitlines()
    result = []
    headers: list[str] = []
    for line in lines:
        if '\t' in line or '|' in line:
            cells = [value.strip() for value in re.split(r'\t' if '\t' in line else r'\|', line)]
            labels = [_label(value) for value in cells]
            if len(cells) > 1 and all(labels):
                headers = labels
                continue
            if headers and len(headers) == len(cells) and not any(labels):
                result.extend(_row(label, value) for label, value in zip(headers, cells))
                continue
            if len(cells) % 2 == 0 and all(labels[::2]):
                result.extend(_row(label, value) for label, value in zip(labels[::2], cells[1::2]))
                headers = []
                continue
        headers = []
        matches = list(_INLINE.finditer(line))
        if len(matches) < 2 or line.lstrip().startswith('>'):
            result.append(line)
            continue
        start = 0
        for tag in matches[1:]:
            result.append(line[start:tag.start()].rstrip(' \t,，;；|'))
            start = tag.start(1)
        result.append(line[start:])
    return '\n'.join(result)


def has_value(value: str) -> bool:
    return bool(value.strip()) and value.strip().upper() not in _EMPTY
