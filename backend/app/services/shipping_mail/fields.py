"""Deterministic shipping-field rules with an auditable rule trace."""
import re
from dataclasses import dataclass, field

from app.services.shipping_schedule import parse_schedule_date, resolve_planned_ship_date

from .booking_profiles import (
    MSC_SHIPMENT_ID, booking_deadlines, booking_profile, carrier_supplement, is_vendor_booking, maersk_equipment,
    shipper_names, vendor_columns,
)
from .carrier_forms import additional_booking_numbers, carrier_form, form_booking_numbers
from .mail_rows import has_value, normalize_mail_rows
from .regional_forms import FORMS, regional_fields, regional_numbers

PORTS = {
    'DACHAN BAY': '大铲湾',
    'YANTIAN': '盐田', 'YICT': '盐田', 'CNYTN': '盐田', '盐田': '盐田',
    'SHEKOU': '蛇口', 'CNSHE': '蛇口', 'CNSHK': '蛇口', 'CNSKU': '蛇口', '蛇口': '蛇口',
    'NANSHA': '南沙', 'CNNSA': '南沙', '南沙': '南沙',
    'HUANGPU': '黄埔', 'CNHUA': '黄埔', '黄埔': '黄埔',
    'CHIWAN': '赤湾', 'CNCWN': '赤湾', '赤湾': '赤湾',
    'SHANGHAI': '上海', 'CNSHA': '上海', 'NINGBO': '宁波', 'CNNGB': '宁波',
    'QINGDAO': '青岛', 'CNTAO': '青岛', 'XIAMEN': '厦门', 'CNXMN': '厦门',
}
COUNTRY_HINTS = (
    (('UNITED STATES', 'U.S.A', 'USA', 'US', 'TEXAS', 'CALIFORNIA', 'HOUSTON', 'LOS ANGELES', 'LONG BEACH', 'CINCINNATI', 'USLAX', 'USLGB', 'USHOU', 'USNYC', 'USSAV', 'USSEA', 'USOAK'), '美国'),
    (('CANADA', 'TORONTO', 'VANCOUVER', 'CAVAN', 'CATOR', 'CAMTR'), '加拿大'),
    (('FRANCE', 'LE HAVRE', 'MARSEILLE', 'FRLEH', 'FRMRS'), '法国'),
    (('UNITED KINGDOM', 'UK', 'ENGLAND', 'LONDON', 'FELIXSTOWE', 'SOUTHAMPTON', 'GBFXT', 'GBSOU', 'GBLGP'), '英国'),
    (('GERMANY', 'HAMBURG', 'BREMERHAVEN', 'DEHAM', 'DEBRV', '汉堡', '德国'), '德国'),
    (('NETHERLANDS', 'ROTTERDAM', 'NLRTM'), '荷兰'),
    (('DENMARK', 'AARHUS', 'COPENHAGEN', 'DKAAR', 'DKCPH'), '丹麦'),
    (('AUSTRALIA', 'SYDNEY', 'MELBOURNE', 'BRISBANE', 'AUSYD', 'AUMEL', 'AUBNE'), '澳大利亚'),
    (('INDONESIA', 'JAKARTA', 'SURABAYA', 'IDJKT', 'IDSUB'), '印度尼西亚'),
    (('PHILIPPINES', 'MANILA', 'PHMNL'), '菲律宾'),
    (('VIETNAM', 'HO CHI MINH', 'HAI PHONG', 'VNSGN', 'VNHPH'), '越南'),
    (('MALAYSIA', 'PORT KLANG', 'PENANG', 'MYPKG'), '马来西亚'),
    (('SINGAPORE', 'SGSIN'), '新加坡'),
    (('THAILAND', 'BANGKOK', 'LAEM CHABANG', 'THLCH', 'THBKK'), '泰国'),
    (('SOUTH KOREA', 'KOREA', 'BUSAN', 'KRPUS'), '韩国'),
    (('TAIWAN', 'KAOHSIUNG', 'KEELUNG', 'TWKHH', 'TWKEL'), '中国台湾'),
    (('UNITED ARAB EMIRATES', 'UAE', 'DUBAI', 'JEBEL ALI', 'AEJEA'), '阿联酋'),
    (('SAUDI ARABIA', 'JEDDAH', 'RIYADH', 'SAJED'), '沙特阿拉伯'),
    (('MEXICO', 'MANZANILLO', 'VERACRUZ', 'MXZLO', 'MXVER'), '墨西哥'),
    (('BRAZIL', 'SANTOS', 'BRSSZ'), '巴西'),
    (('CHILE', 'SAN ANTONIO', 'CLSAN'), '智利'),
    (('SOUTH AFRICA', 'DURBAN', 'CAPE TOWN', 'ZADUR', 'ZACPT'), '南非'),
    (('JAPAN', 'TOKYO', 'OSAKA', 'YOKOHAMA', 'JPTYO', 'JPOSA', 'JPYOK'), '日本'),
    (('BELGIUM', 'ANTWERP', 'BEANR'), '比利时'),
    (('SPAIN', 'BARCELONA', 'VALENCIA', 'ESBCN', 'ESVLC'), '西班牙'),
    (('ITALY', 'GENOA', 'LA SPEZIA', 'ITGOA', 'ITSPE'), '意大利'),
    (('POLAND', 'GDANSK', 'GDYNIA', 'PLGDN', 'PLGDY'), '波兰'),
    (('SWEDEN', 'GOTHENBURG', 'SEGOT'), '瑞典'),
    (('ARGENTINA',), '阿根廷'),
    (('NORWAY',), '挪威'),
    (('FINLAND',), '芬兰'),
    (('PORTUGAL',), '葡萄牙'),
    (('IRELAND',), '爱尔兰'),
    (('AUSTRIA',), '奥地利'),
    (('SWITZERLAND',), '瑞士'),
    (('GREECE',), '希腊'),
    (('TURKEY', 'TÜRKİYE', 'TURKIYE'), '土耳其'),
    (('RUSSIA',), '俄罗斯'),
    (('UKRAINE',), '乌克兰'),
    (('INDIA',), '印度'),
    (('NEW ZEALAND',), '新西兰'),
    (('ISRAEL',), '以色列'),
    (('EGYPT',), '埃及'),
)
_DEST_UNLOCODES = {
    'DEHAM': '德国', 'DEBRV': '德国', 'DEWVN': '德国',
    'NLRTM': '荷兰', 'NLAMS': '荷兰',
    'GBFXT': '英国', 'GBSOU': '英国', 'GBLGP': '英国', 'GBLON': '英国', 'GBLIV': '英国',
    'USLAX': '美国', 'USLGB': '美国', 'USHOU': '美国', 'USNYC': '美国', 'USSAV': '美国',
    'USSEA': '美国', 'USOAK': '美国', 'USCHS': '美国', 'USORF': '美国', 'USMIA': '美国', 'USTIW': '美国',
    'USBAL': '美国', 'RUVVO': '俄罗斯', 'RUVOS': '俄罗斯',
    'FRLEH': '法国', 'FRMRS': '法国', 'FRFOS': '法国', 'FRDKK': '法国',
    'DKAAR': '丹麦', 'DKCPH': '丹麦',
    'AUSYD': '澳大利亚', 'AUMEL': '澳大利亚', 'AUBNE': '澳大利亚', 'AUFRE': '澳大利亚',
    'CAVAN': '加拿大', 'CATOR': '加拿大', 'CAMTR': '加拿大', 'CAPRR': '加拿大',
    'AEJEA': '阿联酋', 'AEDXB': '阿联酋',
    'PHMNL': '菲律宾', 'IDJKT': '印度尼西亚', 'IDSUB': '印度尼西亚',
    'MYPKG': '马来西亚', 'MYPEN': '马来西亚', 'MYTPP': '马来西亚',
    'SGSIN': '新加坡', 'THLCH': '泰国', 'THBKK': '泰国',
    'KRPUS': '韩国', 'KRINC': '韩国',
    'JPTYO': '日本', 'JPOSA': '日本', 'JPYOK': '日本', 'JPUKB': '日本', 'JPNGO': '日本',
    'VNSGN': '越南', 'VNHPH': '越南',
    'MXZLO': '墨西哥', 'MXVER': '墨西哥', 'MXLZC': '墨西哥',
    'BRSSZ': '巴西', 'CLSAN': '智利', 'CLVAP': '智利',
    'ZADUR': '南非', 'ZACPT': '南非',
    'TWKHH': '中国台湾', 'TWKEL': '中国台湾',
    'SAJED': '沙特阿拉伯', 'SADMM': '沙特阿拉伯',
    'BEANR': '比利时', 'BEZEE': '比利时',
    'ESBCN': '西班牙', 'ESVLC': '西班牙', 'ESALG': '西班牙',
    'ITGOA': '意大利', 'ITSPE': '意大利', 'ITTRS': '意大利',
    'PLGDN': '波兰', 'PLGDY': '波兰',
    'SEGOT': '瑞典',
}
_EMAIL_ADDRESS = re.compile(r'[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}', re.I)
_DEST_UNLOCODE_ALT = '|'.join(sorted(_DEST_UNLOCODES))
_UNLOCODE_DEST_PATTERN = re.compile(
    rf'(?:\b([A-Z][A-Z .\'-]{{2,30}})\s*\(\s*({_DEST_UNLOCODE_ALT})\s*\)|\b({_DEST_UNLOCODE_ALT})\s*(?:\(\s*([A-Z][A-Z .\'-]{{2,30}})\s*\)|([A-Z][A-Z ]{{2,30}}))?)',
)
_UNLOCODE_ORIGIN_PATTERN = re.compile(
    r'\b(CN[A-Z]{3})\s*(?:\(\s*([A-Z][A-Z .\'-]{2,30})\s*\)|([A-Z][A-Z ]{2,30}))?',
)

_SI_LABELS = (
    re.compile(r'\bSI\s*(?:CUT(?:[- ]*OFF)?|CLOSING|DEADLINE)', re.I),
    re.compile(r'S\s*[/\\.]\s*I\s*(?:CUT|CLOSING|DEADLINE)', re.I),
    re.compile(r'截\s*补\s*料\s*(?:时间|日期)?|截单(?:时间|日期)?|补料截止(?:时间|日期)?', re.I),
    re.compile(r'SI\s*截\s*止', re.I),
    re.compile(r'Shipping\s+instruction\s+closing', re.I),
    re.compile(r'SI\s+General\s+Cut-?\s*off', re.I),
    re.compile(r'INTENDED\s+SHIPPING\s+INSTRUCTION\s+CUT-?\s*OFF', re.I),
    re.compile(r'截止单证|提单补料[^\n]{0,40}截数时间', re.I),
    re.compile(r'Doc\s+Cut-?\s*off', re.I),
)
_CY_LABELS = (
    re.compile(r'CY\s*CUT(?:[- ]*OFF)?', re.I),
    re.compile(r'CY\s*CLOSING', re.I),
    re.compile(r'(?:截\s*(?:关|重?柜)|(?:交柜|到货|还重柜)截止)(?:时间|日期)?', re.I),
    re.compile(r'CY\s*截', re.I),
    re.compile(r'FCL\s+delivery\s+date', re.I),
    re.compile(r'Cargo\s+Cut-?\s*off', re.I),
    re.compile(r'INTENDED\s+FCL\s+CONTAINER\s+DELIVERY\s+CUT-?\s*OFF', re.I),
    re.compile(r'交重截数时间', re.I),
    re.compile(r'Port\s+Cut-?\s*off\s+Date/Time', re.I),
)
_SO_PATTERNS = (
    re.compile(r'Bill\s+of\s+Lading\s*(?:No\.?|Number|#)\s*[:：]?\s*([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'\bB\s*/\s*L\s*(?:No\.?|Number|#)\s*[:：]?\s*([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'\bS\s*/\s*O\s*(?:No\.?|Number|#)?\s*[:：#]?\s*([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'Shipping\s+Order\s*(?:No\.?|Number|#)\s*[:：#]?\s*([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'Carrier\s+Booking\s*(?:No\.?|Number|Ref\.?)?\s*[:：#.]*\s*(?:\n\s*)?([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'\bBN\b\s*[:：#]?\s*([A-Z]{0,4}\d{5,})', re.I),
    re.compile(r'\bROSS\b\s*[:：#]?\s*(\d{7,})', re.I),
    re.compile(r'Booking\s*(?:Ref(?:erence)?|Confirmation|No\.?|Number|#|ID)\s*[:：#.]*\s*(?!Booking\b)([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'BKG\s*(?:Ref\.?|No\.?|#)\s*[:：#.]*\s*([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'\bSO\s*(?:No\.?|Number|#|:|：)\s*[:：#]?\s*(?!SO\b)([A-Z0-9][A-Z0-9-]{4,})', re.I),
    re.compile(r'(?:订\s*[舱仓]\s*(?:编|单|号)?\s*号|提\s*单\s*号|落\s*货\s*纸\s*号|关\s*单\s*号|送\s*货\s*单\s*号)\s*[:：\s]*([A-Z0-9][A-Z0-9-]{4,})', re.I),
)
_CONTAINER = re.compile(r'(\d+)\s*[*xX×]\s*(20|40|42|45)\s*(HQ|GP|HC|ST|OT|FR|RF)', re.I)
_TYPE_CONTAINER = re.compile(
    r'(?:柜型|箱型|\bType)\s*[:：]\s*(?:(\d+)\s*[*x×]\s*)?(20|40|42|45)\s*[\x27’]?\s*(HQ|GP|HC|ST|OT|FR|RF)\b', re.I,
)
_VESSEL = (
    re.compile(r'(?:Ocean|Mother|Main|1st|Feeder)?\s*Vessel\s*(?:Name)?\s*[:：]\s*([^\n]{2,60})', re.I),
    re.compile(r'船\s*名\s*[:：]\s*([^\n]{2,60})'),
)
_DESTINATION = (
    re.compile(r'^\s*To\s*[:：]\s*([^\n]{3,80})', re.I | re.M),
    re.compile(r'Destination\s*[:：]\s*([^\n]{3,80})', re.I),
    re.compile(r'(?:Discharge\s+Port|Deliver\s+to|Delivery\s+Place)\s*[:：]\s*([^\n]{3,80})', re.I),
    re.compile(r'目的港\s*[:：\s]*([^\n]{2,60})'),
)
_DESTINATION_COUNTRY = re.compile(
    r'(?:出口国家|目的国家?|目的地国家|收货国家|Destination\s+Country|Country\s+of\s+Destination|'
    r'Ship[- ]to\s+Country)\s*[:：|][ \t]*(?:\r?\n[ \t]*)?([^|\r\n]{1,64})',
    re.I,
)
_BRAND = (
    re.compile(r'Brand(?:[ \t]+Name)?[ \t]*[:：][ \t]*([^\r\n]{2,40})', re.I),
    re.compile(r'品[ \t]*牌(?:名称)?[ \t]*[:： \t][ \t]*([^\r\n]{2,40})'),
)
_KNOWN_BRAND_RE = re.compile(
    r'\b(ZURU|BUZZBEE|PLAYMATES|MOOSE|SPIN\s+MASTER|HASBRO|MATTEL|TOMY|BUKI|DICKIE|SIMBA|ROSS)\b',
    re.I,
)
_CUSTOMER = (
    re.compile(r'Customer\s*[:：]\s*([^\n]{2,60})', re.I),
    re.compile(r'客户(?:名称)?\s*[:：]\s*([^\n]{2,40})'),
)
_TRANSPORT = (
    re.compile(r'(?:运输公司|船公司|拖车公司|车队|车行|运输行|物流公司|承运人|承运商|承运公司|'
               r'\b(?:Shipping\s+Line|Trucker|Haulier|Transport(?:ation)?\s+Company|Trucking\s+Company))'
               r'[ \t]*[:：][ \t]*(?:\r?\n[ \t]*)?([^\r\n|；;]{2,100})', re.I),
    re.compile(r'(?<![\w-])(?<!Pre )(?<!Post )(?:Ocean\s+)?Carrier(?:\s+Name)?[ \t]*[:：][ \t]*'
               r'(?:\r?\n[ \t]*)?([^\r\n|；;]{2,100})', re.I),
    re.compile(r'\bbooking\s+with\s+([^\r\n,，]{2,100}?)\s*[,，]\s*as\s+(?:the\s+)?Carrier\b', re.I),
)
_NEXT_TRANSPORT_FIELD = re.compile(
    r'\s+(?:(?:Booking|Contract|Voyage|Vessel|Service|Contact|Port|From|To|Tel|Phone|Email|S/?O|B/?L)'
    r'(?:\s+(?:No\.?|Number|Name|Mode|of Loading))?|订舱号|船名|航次|合同号|出港口|联系人|电话)\s*[:：]', re.I,
)
_COSCO_SOUTH_CHINA = r'COSCO[ \t]+SHIPPING[ \t]+Lines[ \t]+South[-– \t]+China[ \t]+Co\.?,?[ \t]*Ltd\.?'
_COSCO_BOOKING_ISSUER = re.compile(
    r'(?:Booking[ \t]+Confirmation(?:\s*订舱确认书)?|订舱确认书)\s+'
    rf'FROM[ \t]*[:：]\s*({_COSCO_SOUTH_CHINA})[ \t]*\r?$', re.I | re.M,
)
_HMM_BOOKING_ACK = re.compile(
    r'\bThank\s+you\s+for\s+(?:placing\s+your\s+)?booking\s+with\s+HMM'
    r'(?=[ \t]*(?:[,，]|[.!。！](?=\s|$)|\r?$))', re.I | re.M,
)


def transport_company(text: str) -> str:
    """Only accept a named carrier or an explicitly assigned transport company."""
    for pattern in _TRANSPORT:
        for match in pattern.finditer(text):
            name = _NEXT_TRANSPORT_FIELD.split(match[1], maxsplit=1)[0].strip(' \t,，')
            if (name and not re.search(r'[:：]', name) and re.search(r'[a-zA-Z\u4e00-\u9fff]', name)
                    and has_value(name)):
                return name
    # HMM names itself in the acknowledgement, even when a partner operates the vessel.
    return 'HMM' if _HMM_BOOKING_ACK.search(text) else ''


_CONTRACT = (
    re.compile(r'Service\s+Contract\s*(?:No\.?|Number|#)?\s*[:：]\s*(?:\n\s*)?([A-Z0-9][A-Z0-9/\-]{2,40})', re.I),
    re.compile(r'Quotation\s*/\s*Contract\s*No\.?\s*[:：]?\s*[\s\S]{0,240}?\b(\d{8,})\b', re.I),
    re.compile(r'Contract\s*(?:No\.?|Number|#|(?=[:：]))\s*[:：.#]?\s*(?:\n\s*)?([A-Z0-9][A-Z0-9/\-]{2,40})', re.I),
    re.compile(r'(?:合\s*同\s*(?:编)?\s*号|合\s*约\s*(?:号)?)\s*[:：\s]*([A-Z0-9][A-Z0-9/\-]{2,60})', re.I),
)
_HAPAG_CONTRACT = re.compile(
    r'Quotation[ \t]*/[ \t]*Contract[ \t]+No\.?[ \t]*[:：]?[ \t]*(?:\r?\n[ \t]*)?'
    r'([A-Z0-9][A-Z0-9/-]{3,40})[ \t]*\r?$', re.I | re.M,
)
_ZIM_REFERENCE = re.compile(r'Other +Reference *2 *: *([A-Z0-9][A-Z0-9\-/]{3,40})\b', re.I)
_ZIM_REFERENCE_REVERSED = re.compile(r'^[ \t]*([A-Z0-9][A-Z0-9\-/]{3,40})[ \t]*Other +Reference *2 *:', re.I | re.M)
_PO_PATTERNS = (
    re.compile(r'(?:Customer\s+)?P\.?\s*/?\s*O\.?\s*(?:No\.?|Number|#)\s*[:：#.]?\s*([A-Z0-9][A-Z0-9/\-]{2,40})', re.I),
    re.compile(r'Purchase\s+Order\s*(?:No\.?|Number|#)?\s*[:：#.]?\s*([A-Z0-9][A-Z0-9/\-]{2,40})', re.I),
    re.compile(r'(?:客户\s*PO|箱\s*唛|订\s*单\s*号|\bP\.?O\.?(?=\s*[:：]))\s*[:：#]?\s*([A-Z0-9][A-Z0-9/\-]{2,40})', re.I),
)
_WAREHOUSE = (
    re.compile(r'入\s*[盐蛇]?\s*港?\s*(\d{1,3})\s*号仓'),
    re.compile(r'仓库号\s*[:：]?\s*(\d{1,3})'),
    re.compile(r'\b(\d{1,3})\s*号仓'),
)
_BOOKING_VESSEL = re.compile(r'([A-Z][A-Z]+(?:\s+[A-Z][A-Z]+){1,3})\s+(\d{2}-[A-Z]{3}-\d{4})')
_BOOKING_TYPES = re.compile(r'(\d+)\s*[*xX×]\s*(20|40|42|45)\s*\'?\s*(HQ|GP|HC|ST|OT|FR|RF)', re.I)
_BOOKING_VOYAGE = re.compile(r'Voy\.?\s*No\.?\s*[:：]\s*([A-Z0-9]+)', re.I)
_MAERSK_CONTRACT = re.compile(r'Service\s+Contract\s*[:：]?\s*[\s\S]{0,200}?\b(\d{8,})\b', re.I)
_MAERSK_VESSEL = re.compile(r'\bMVS\s+([A-Z][A-Z ]{3,40}?)\s+(\d{3}[A-Z])\b')
_MAERSK_CONTAINER = re.compile(r'^\s*(\d{1,2})\s+(DRY|GP|HQ|HC|RF|OT|FR)\s*$', re.M)
_MAERSK_FROM = re.compile(r'^From:\s*\n([^\n]+)', re.M)
_MAERSK_TO = re.compile(r'^To:\s*\n([^\n]+)', re.M)
_MAERSK_FROM_VALUE = re.compile(r'(?<![A-Za-z])From:\s*([^\n]+)', re.I)
_MAERSK_TABLE_ETD = re.compile(r'\b\d{3}[A-Z]?\s+(20\d{2}-\d{2}-\d{2})\b')
_MAERSK_TO_VALUE = re.compile(r'(?<![A-Za-z])To:\s*([^\n]+)', re.I)
_MAERSK_VESSEL_NAME = re.compile(r'VesselName-([A-Za-z][A-Za-z ]+?)-[A-Z0-9]+')
_MAERSK_TABLE_VESSEL = re.compile(r'([A-Z][A-Z ]{3,40})\([A-Z]{2}\)\s+(\d{3}[A-Z])')
_MAERSK_ETD = re.compile(r'^\s*(\d{4}-\d{2}-\d{2})\b')
_BOOKING_DATE = (
    re.compile(r'(?:Booking|Booked)\s*Date\s*[:：]\s*([^\n]{4,30})', re.I),
    re.compile(r'订\s*(?:舱|仓)\s*日\s*期\s*[:：\s]*([^\n]{4,30})', re.I),
)
_VOYAGE = (
    re.compile(r'(?:Voyage|Voy\.?|VOY)\s*(?:No\.?)?\s*[:：#]\s*(?:\n\s*)?([A-Z0-9][A-Z0-9\-]{1,20})', re.I),
    re.compile(r'(?:Voyage|Voy\.?)\s+No\.?\s+([A-Z0-9][A-Z0-9\-]{1,20})', re.I),
    re.compile(r'航\s*次\s*(?:号)?\s*[:：]\s*(?:\n\s*)?([A-Z0-9][A-Z0-9\-]{1,20})', re.I),
)
_LOADING_TERMINAL_LABEL = r'装[货运]?港[ \t]*[（(][ \t]*挂靠码头[ \t]*[）)]'
_TERMINAL_NOTICE = re.compile(r'^[^\r\n]*码头[ \t]*(?:政策|单票申请|批复)[^\r\n]*', re.M)
_TERMINAL_VALUE = r'[ \t]*(?:\r?\n[ \t]*)?(?![:：=\s])([^|;；\r\n]{2,80})'
_TERMINAL_ADDRESS = r'(?:装港码头地址|码头地址|还重柜地址|还重码头地址|Loading Terminal Address|Full Return CY Address)'
_EMPTY_PICKUP = r'(?:提空柜(?:地点|地址|点)?|提空箱(?:地点|地址|点)?|Empty (?:Container )?Pick[- ]?up (?:Location|Depot|CY))'
_TERMINAL = (
    re.compile(rf'{_LOADING_TERMINAL_LABEL}[ \t]*[:：=]?{_TERMINAL_VALUE}'),
    re.compile(rf'(?:^|[ \t|;；])(?:挂靠码头|还重柜点|还重码头|码[ \t]*头|(?:Loading[ \t]+)?Terminal)[ \t]*[:：=]{_TERMINAL_VALUE}', re.I | re.M),
)
_ROUTE = re.compile(r'\bFROM\s+([A-Z][A-Z .]{2,24}?)\s+TO\s+([A-Z][A-Z .]{2,24})', re.I)
_FROM_LINE = (
    re.compile(r'^\s*From\s*[:：]\s*([^\n]{2,60})', re.I | re.M),
    re.compile(r'起\s*运\s*港\s*[:：\s]*([^\n]{2,40})'),
)
_TO_LINE = (
    re.compile(r'^\s*To\s*[:：]\s*([^\n]{2,60})', re.I | re.M),
    re.compile(r'目\s*的\s*港\s*[:：\s]*([^\n]{2,40})'),
)
_TERMINAL_CODES = {
    'YICT': '盐田国际码头',
    'NSCT': '南沙海港码头',
    'GOCT': '南沙港务码头',
    'SCT': '蛇口集装箱码头',
    'CCT': '赤湾集装箱码头',
}

_ONE_VESSEL = re.compile(r'Vessel\s+Voy\s*age\s+Di\s*r\s*[:：]\s*([A-Z][A-Z .]{2,35}?)\s+(\d{3}[A-Z])', re.I)
_ONE_LOADING = re.compile(r'P\s*o\s*rt\s+of\s+L\s*oading\s*[:：]\s*([^\n]+)', re.I)
_ONE_DISCHARGE = re.compile(r'P\s*o\s*rt\s+of\s+D\s*is\s*ch\s*ar\s*ge\s*[:：]\s*([^\n]+)', re.I)
_ONE_RATE_LABEL = r'(?:Rate\s+Agreement|Service\s+Contract)\s+No\.?[ \t]*[:：][ \t]*'
_ONE_RATE = re.compile(
    _ONE_RATE_LABEL + r'(?!Port\s+Cargo|Doc\s+Cut|VGM\s+Cut|\d{1,2}[A-Z]{3}\d{2,4}\b)'
    r'([A-Z0-9][A-Z0-9/-]{3,39}?)(?=Port\s+Cargo\s+Cut[ -]?off|\s|$)', re.I,
)
_ONE_TERMINAL = re.compile(r'Termin\s*al\s*[:：]\s*(YICT|SCT|CCT|NSCT|GOCT)\b', re.I)

_HMM_VESSEL = re.compile(r'1st\s+Vessel/Voyage\s*[:：]\s*([A-Z][A-Z0-9 .-]{2,35}?)\s+(\d{3,4}[A-Z]?)(?=\s*\(|\s|$)', re.I)
_AMENDMENT_VESSEL = re.compile(
    r'Vessel\s*/\s*Voyage\s*[:：]\s*([A-Z][A-Z0-9 .-]{2,35}?)\s*[/／]?\s*'
    r'([A-Z0-9]{2,12}\d[A-Z0-9]{0,6}(?:-[A-Z0-9]{1,10})?)\b', re.I,
)
_ZIM_CONTAINER = re.compile(r'(\d+)\s*[xX×]\s*(HQ|GP|HC|ST|OT|FR|RF|DRY)[\s\'-]*(\d{2})', re.I)
_ZIM_VESSEL = re.compile(r'Vessel\s+Code\s*[:：]\s*([A-Z][A-Z0-9 .-]{2,30}?)\s+(\d{2,3}[A-Z]?)\s*Vessel/Voyage', re.I)

PARSER_VERSION = '2026-12-25.p23'

_COMMON_CONTRACT = (
    re.compile(r'RATE\s+AGREEMENT\s+REFERENCE\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})', re.I),
    re.compile(r'Rate\s+Agreement\s+No\.?\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})', re.I),
    re.compile(r'Contract\s+No\s*\(SQ/SC\)\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})', re.I),
    re.compile(r'\bS/C\s*(?:No\.?)?\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})', re.I),
    re.compile(r'服务合同号\s*/\s*运价协议号\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})'),
    re.compile(r'Service\s+Contract\s+no\.?\s*[\\\s]*VIP\s+Code\s*[:：]\s*([A-Z0-9][A-Z0-9\-/]{3,40})', re.I),
)
_COMMON_LOADING = (
    re.compile(
        rf'(?:{_LOADING_TERMINAL_LABEL}|出港口|出货港口|出口港|起运港|装货港|装运港|装港|'
        r'\bPort\s+of\s+Load(?:ing)?\b|\bLoading\s+Port\b|\bPOL\b)'
        r'(?:[ \t]*[:：=][ \t]*(?:\r?\n[ \t]*)?|[ \t]*\r?\n[ \t]*|[ \t]+)'
        r'([^|;；，\r\n]+)', re.I,
    ),
    re.compile(r'(?:出港口|出货港口|出口港|起运港|装货港|装运港|装港)(?:改为|改到|为|是)([^|;；，\r\n]+)'),
)
_COMMON_DISCHARGE = (
    re.compile(r'Port\s+of\s+Discharg\w*\s*[:：=]\s*([^\n]+)', re.I),
    re.compile(r'Port\s+of\s+Discharg\w*\s*[:：]?\s*\n\s*([^\n]+)', re.I),
    re.compile(r'\bPOD\s*[:：=]\s*([^\n]+)', re.I),
    re.compile(r'\bPOD\s+((?:[A-Z]{5}\b[^\n]{0,40}|[A-Z][A-Z\s,()-]{2,40}))', re.I),
    re.compile(r'卸货港\s*[:：]\s*([^\n;]+)'),
    re.compile(r'卸港\s*[:：]\s*([^\n/]+)'),
    re.compile(r'PORT\s+OF\s+DISCHARGE\s*[:：=]\s*([^\n]+)', re.I),
    re.compile(r'Place\s+of\s+Delivery\s*[:：=]\s*([^\n]+)', re.I),
    re.compile(r'Final\s+Destination\s*[:：=]\s*([^\n]+)', re.I),
)
_COMMON_VESSEL = (
    re.compile(r'(?:1st\s+|INTENDED\s+|Ocean\s+|Mother\s+|Main\s+)?(?:Vessel|VSL)\s*/\s*(?:Voyage|VOY)\s*[:：]\s*([^\n]+)', re.I),
    re.compile(r'(?:1st\s+|INTENDED\s+|Ocean\s+|Mother\s+|Main\s+)?(?:Vessel|VSL)\s*/\s*(?:Voyage|VOY)\s*[:：]?\s*\n\s*([^\n]+)', re.I),
    re.compile(r'船\s*名\s*/?\s*航\s*次\s*[:：]\s*([^\n]+)'),
    re.compile(r'船\s*名\s*/?\s*航\s*次\s*[:：]?\s*\n\s*([^\n]+)'),
    re.compile(r'Vessel\s+Voyage(?:\s+Dir)?\s*[:：]\s*([^\n]+)', re.I),
)
_COMMON_CONTAINER = (
    re.compile(r'(\d+)\s*[*xX×]\s*(20|40|42|45)\s*[\x27’]?\s*(HIGH\s+CUBE|HI-?\s*CUBE|HC|HQ|DRY\s+VAN|DRY|GP|ST|OT|FR|RF)', re.I),
    re.compile(r'(\d+)\s*[*xX×]\s*(HC|HQ|GP|ST|OT|FR|RF)\s*[\'-]?\s*(20|40|42|45)', re.I),
    re.compile(r'(\d{2})\s*\'\s*(HIGH\s+CUBE|HI-?\s*CUBE|DRY\s+VAN|DRY)', re.I),
    re.compile(r'Equipment\s+Size\s*[:：]\s*4H\b(?:[ \t]+Equipment Qty\s*[:：]\s*(\d+))?', re.I),
)


@dataclass
class FieldExtraction:
    fields: dict = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _apply_zim_booking(text: str, result: FieldExtraction) -> None:
    fields = result.fields
    vessel = _ZIM_VESSEL.search(text)
    if vessel:
        fields['vessel_name'] = _clean(vessel.group(1))
        fields['voyage_no'] = vessel.group(2)
    # PDF text runs can put the other reference before its label.
    other_ref = _ZIM_REFERENCE.search(text) or _ZIM_REFERENCE_REVERSED.search(text)
    if other_ref:
        fields['other_reference_2'] = other_ref[1]
    discharge = re.search(r'^Port of Discharge *: *([^\r\n]+)', text, re.I | re.M)
    delivery = re.search(r'^Final Destination *: *([^\r\n]+)', text, re.I | re.M)
    if discharge and delivery and discharge[1].strip() != delivery[1].strip():
        fields.update(to_port=discharge[1].strip(), destination=delivery[1].strip())
    if not fields.get('customer'):
        fwd = re.search(r'^\s*([^\n]{3,60}?)\s*Client\s*/\s*Forwarder\s*:', text, re.I | re.M)
        if fwd:
            fields['customer'] = _clean(fwd.group(1))


def _apply_hmm_booking(text: str, result: FieldExtraction) -> None:
    vessel = _HMM_VESSEL.search(text)
    if vessel:
        result.fields['vessel_name'] = _clean(vessel.group(1))
        result.fields['voyage_no'] = vessel.group(2)
    if result.fields.get('port') == '盐田' and 'YANTIAN' in text.upper():
        result.fields['terminal'] = '盐田国际码头'
        result.fields['from_port'] = result.fields.get('from_port') or '盐田'


def _apply_msc_booking(text: str, result: FieldExtraction) -> None:
    fields = result.fields
    bkg = re.search(r'^\s*(\d{3}[A-Z]{2}\d{8,}[A-Z0-9]*)\s*$', text, re.M)
    if bkg:
        fields['booking_no'] = bkg.group(1)
        fields['so_number'] = bkg.group(1)
        fields['container_so'] = fields.get('container_so') or bkg.group(1)

    vsl = re.search(r'^\s*([A-Z][A-Z0-9 .-]{2,35}?)\s*/\s*([A-Z0-9]{2,12}\d[A-Z0-9]{0,6})\s*$', text, re.M)
    if vsl and (_is_invalid_vessel(fields.get('vessel_name', '')) or not fields.get('voyage_no')):
        cand = _clean(vsl.group(1))
        if not _is_invalid_vessel(cand):
            fields['vessel_name'] = cand
            fields['voyage_no'] = vsl.group(2)

    if not fields.get('contract_no') or _is_invalid_identifier(fields.get('contract_no', '')):
        sc = re.search(r'\b(\d{5,}-\d{4,}-[A-Z0-9]{2,})\b', text)
        if sc:
            fields['contract_no'] = sc.group(1)
            fields['contract_tails'] = _contract_tails(sc.group(1))

    if fields.get('port') == '盐田' and ('YANTIAN' in text.upper() or 'YICT' in text.upper()):
        fields['from_port'] = fields.get('from_port') or '盐田'
        fields['terminal'] = '盐田国际码头'

    dest = re.search(r'^\s*([A-Z][A-Z .\'-]+;[A-Z][A-Z .\'-]+)\s*$', text, re.M)
    if dest:
        fields['destination'] = dest.group(1)
        fields['to_port'] = dest.group(1)
        fields['destination_country'] = _country(dest.group(1)) or fields.get('destination_country', '')

    cnt_tbl = re.search(r"40'\s*DRY\s*VAN\s+40'\s*HIGH\s*CUBE\s*\n\s*(\d+)\s+(\d+)", text, re.I)
    if cnt_tbl:
        fields['container_type'] = f'{cnt_tbl.group(1)}*40GP, {cnt_tbl.group(2)}*40HQ'

    if not fields.get('customer') or fields.get('customer') in ('服务部', '客服'):
        for line in text.splitlines():
            cand = line.strip()
            if (
                cand
                and 'MEDITERRANEAN SHIPPING' not in cand.upper()
                and re.fullmatch(r"[A-Z0-9][A-Z0-9 &.,'-]{3,50}(?:LTD|LIMITED|INC|GMBH|LLC|CORP|A/S)", cand)
            ):
                fields['customer'] = cand
                break

    etd = re.search(r'(\d{2}-[A-Za-z]{3}-20\d{2})', text)
    if etd and not fields.get('planned_ship_date'):
        parsed = parse_schedule_date(etd.group(1), 2026)
        if parsed:
            fields['planned_ship_date'] = parsed.isoformat()


def _apply_one_booking(text: str, result: FieldExtraction, raw: str = '') -> None:
    fields = result.fields
    # The embedded font can split the labels differently on every notice.
    for label in ('Vessel Voyage Dir', 'Port of Loading', 'Port of Discharge', 'Terminal'):
        pattern = r'\b' + r'[ \t]*'.join(label.replace(' ', '')) + r'(?=[ \t]*:)'
        text = re.sub(pattern, label, text, flags=re.I)
    vessel = _ONE_VESSEL.search(text)
    if vessel:
        fields['vessel_name'] = _clean(vessel.group(1))
        fields['voyage_no'] = vessel.group(2)
    loading = _ONE_LOADING.search(text)
    if loading:
        value = _clean(loading.group(1)).split(',')[0].strip()
        fields['from_port'] = '盐田' if 'YANTIAN' in value.upper() else value
        fields['port'] = fields['from_port']
    discharge = _ONE_DISCHARGE.search(text) or _ONE_DISCHARGE.search(raw)
    if discharge:
        raw_destination = _clean(discharge.group(1))
        value = raw_destination.split(',')[0].strip()
        fields['to_port'] = value
        fields['destination'] = value
        fields['destination_country'] = destination_country_from_value(raw_destination)
    rate = _ONE_RATE.search(text) or _ONE_RATE.search(raw)
    if rate or re.search(_ONE_RATE_LABEL, raw, re.I):
        fields['contract_no'] = rate[1] if rate else ''
        fields['contract_tails'] = _contract_tails(fields['contract_no'])
    terminal = _ONE_TERMINAL.search(text)
    if terminal:
        code = terminal.group(1).upper()
        fields['terminal'] = _TERMINAL_CODES.get(code, code)


# Some Maersk amendments split "B\nooking No\n.:" into three PDF runs.
# This label must still participate in mixed-document checks.
_BOOKING_ID = re.compile(
    r'(?:\b(?:B\s*ooking|BKG)\s*(?:No(?:\s*\.)?|Number)|订[仓舱](?:编|单)?号)'
    r'(?:\s*[:：#]\s*|\s+)([A-Z0-9-]{5,})', re.I,
)
_CONTAINER_SO_ID = re.compile(
    r'(?:柜\s*S\s*/\s*[O0]|\bS\s*/\s*O|Shipping Order)(?:\s*(?:No\.?|Number))?'
    r'(?:\s*[:：#]\s*|\s+)([A-Z0-9-]{5,})', re.I,
)


_SO_LINE_ID = re.compile(r'\bSO\s*(?:No\.?|Number|#|:|：)\s*[:：#]?\s*([A-Z0-9-]{5,})', re.I)


def labelled_booking(text: str) -> str:
    return _first_id_group(text, (_BOOKING_ID, _CONTAINER_SO_ID, _SO_LINE_ID))


def _multiple_bookings(text: str, carrier_numbers: set[str]) -> bool:
    # Booking No. and SO No. can label the same column in different rows.
    # A separately labelled container S/O can have its own number.
    for group in ((_BOOKING_ID, _SO_LINE_ID), (_CONTAINER_SO_ID,)):
        numbers = {m[1].casefold() for pattern in group for m in pattern.finditer(text)
                   if not _is_invalid_identifier(m[1])}
        if _BOOKING_ID in group:
            numbers.update(n.casefold() for n in carrier_numbers)
        if len(numbers) > 1:
            return True
    return False


_NON_BRAND_LINE = re.compile(
    r'^[ \t]*(?:(?:1st |Ocean |Intended )?(?:Vessel|VSL)(?: Name| */ *Voy(?:age)?)?|'
    r'Customer|Consignee|Forwarder|Carrier|From|To|船名(?:/?航次)?|收货[商人]|客户(?:名称)?|'
    r'运输公司|船公司|承运人|货代|货物描述|Commodity(?: Description)?)[ \t]*[:：]',
    re.I | re.M,
)


_BRAND_BY_FORM = {
    'HMM': (r'\bN/Cust *: *SMYTHS TOYS\b', 'SMYTHS TOYS'),
    'WAN HAI': (r'^(?:托運人|托运人) +JAKKS PACIFIC\b', 'JAKKS PACIFIC'),
    'Yang Ming': (r'^Remark +SPC\d+ *: *TARGET STORE\b', 'TARGET STORE'),
    'Maersk A/S': (r'^Price Owner *: *AMAZON(?:\.| +)COM SERVICES\b', 'AMAZON'),
    'ZIM': (r'^Consignee *: *AMAZON(?:\.| +)COM SERVICES\b', 'AMAZON'),
}


def _brand_party(text: str, profile: str) -> str:
    """Keep the printed legal name as evidence, distinct from the brand."""
    if profile == 'ZIM':
        pattern = r'^Consignee *: *(WALMART INC\.?) *$'
    elif profile == 'CMA CGM':
        pattern = (r'Deciding Party *: *(WALMART INC\.?|KMART AUSTRALIA(?: LIMI?TED)?)'
                   r' *(?=SCAC Code:|$)')
    else:
        return ''
    matches = {v.upper() for v in re.findall(pattern, text.replace('\r', ''), re.I | re.M)}
    return matches.pop() if len(matches) == 1 else ''


def _read_brand(text: str, profile: str) -> tuple[str, str]:
    value = _first_group(text, _BRAND)
    if has_value(value) and not re.search(r'[:：]', value):
        return value, 'label'
    if re.search(r'(?:\bBrand(?: Name)?|品牌(?:名称)?)\s*[:：]', text, re.I):
        return '', ''
    if profile in _BRAND_BY_FORM:
        pattern, name = _BRAND_BY_FORM[profile]
        if re.search(pattern, text, re.I | re.M):
            return name, 'booking_form'
    if party := _brand_party(text, profile):
        return party.split()[0], 'booking_form'
    # The known HMM and Maersk forms use Shipper and Price Owner as brand
    # evidence. Generic routing, customer and signature lines are unreliable.
    candidates = set()
    for raw in text.splitlines():
        if not _KNOWN_BRAND_RE.search(raw):
            continue
        if _NON_BRAND_LINE.match(raw) or '@' in raw:
            continue
        if not profile and re.match(r'^\s*(?:Shipper|发货人|发货商|托运人|Booked by Party)\s*[:：]', raw, re.I):
            continue
        candidates.update(m[1].upper() for m in _KNOWN_BRAND_RE.finditer(raw))
    return (candidates.pop(), '') if len(candidates) == 1 else ('', '')


def _vendor_booking(text: str, layout: str) -> FieldExtraction:
    cells = vendor_columns(layout)
    reference = cells.get('LSP Reference Number', '')
    if not re.fullmatch(r'[A-Z0-9-]{4,64}', reference, re.I):
        match = re.search(r'LSP Reference Number Place of Delivery\s+(SBK\d+)\b', text, re.I)
        reference = match[1] if match else ''
    number = cells.get('Carrier Booking Number', '')
    if not re.fullmatch(r'(?=.*\d)[A-Z0-9-]{5,64}', number, re.I) or number.casefold() == reference.casefold():
        number = ''
    port = PORTS.get(cells.get('placeofReceipt', '').upper(), '')
    destination = cells.get('Arrival Date', '').lstrip('/ ')
    fields = {
        'booking_format': 'Vendor Booking', 'parser_version': PARSER_VERSION,
        'logistics_reference': reference, 'so_number': number, 'booking_no': number, 'container_so': number,
        'shipper': cells.get('Shipper Name', '').replace('，', ','),
        'port': port, 'from_port': port, 'terminal': '', 'table_name': f"{port or '待定码头'}SO排期表",
        'destination': destination, 'destination_country': destination_country_from_value(destination),
        'contract_no': '', 'contract_tails': [], 'brand': '', 'transport_company': '',
        'cutoff_date': '', 'si_deadline': '', 'vessel_name': '', 'voyage_no': '',
    }
    for key, column in [('vessel_name', 'Vessel'), ('voyage_no', 'Voyage Number')]:
        value = cells.get(column, '')
        if has_value(value) and value.upper() not in ('TBD', 'TBA'):
            fields[key] = value
    if match := re.search(r'^Equipment Type Count\nHigh Cube (20|40) foot (\d+)$', text, re.M | re.I):
        fields.update(container_type=f'{match[2]}*{match[1]}HC', shipment_mode='container')
    if summary := re.search(r'^PO # Item Quantity Package Count[^\n]*\n((?:[\d-]+ \d+ [^\n]+(?:\n|$))+)', text, re.M):
        pos = list(dict.fromkeys(row.split()[0] for row in summary[1].splitlines()))
        fields.update(po_numbers=pos, po_no=' / '.join(pos))
    result = FieldExtraction(fields=fields)
    if reference:
        result.warnings.append(f'物流参考号 {reference}，仅供核对。')
    if not number:
        result.warnings.append('承运人订舱号未确定，请补填正式订舱号和柜 S/O。备货日和预计到港日不作截止日期。')
    result.trace.append(_trace('SHIP-VENDOR-001', fields.copy()))
    return result


def _bilingual_booking(profile: str, source: str, tables: list, received_at: str, booking: str) -> FieldExtraction:
    result = FieldExtraction()
    if profile in FORMS:
        fields = regional_fields(profile, source, result.warnings, booking)
    else:
        fields = carrier_form(profile, source, tables, result.warnings, booking)
    port = PORTS.get(fields.get('from_port', '').upper(), '')
    destination = fields.get('destination') or fields.get('to_port', '')
    brand, brand_source = _read_brand(source, profile)
    if fields.get('brand') and brand_source != 'label':
        brand, brand_source = fields['brand'], 'booking_form'
    if brand_source:
        fields['brand_source'] = brand_source
    terminal = fields.get('terminal', '')
    if terminal:
        fields['terminal_source'] = 'label'
    elif profile == 'PANDA EXPRESS LINE' and port:
        terminal = port + '码头'
        fields['terminal_source'] = 'receipt'
    contract = fields.get('contract_no', '')
    fields.update(
        booking_format=profile, transport_company=fields.get('transport_company', transport_company(source) or profile),
        parser_version=PARSER_VERSION,
        so_number=booking, booking_no=booking, container_so=_first_id_group(source, (_CONTAINER_SO_ID,)) or booking,
        contract_no=contract, contract_tails=_contract_tails(contract),
        port=port, from_port=port, destination=destination,
        destination_country=destination_country_from_value(destination) or destination_country_from_value(fields.get('to_port', '')),
        brand=brand, terminal=terminal, table_name=f"{terminal or port or '待定码头'}SO排期表", shipment_mode='container',
    )
    planned = resolve_planned_ship_date(cutoff_date=fields['cutoff_date'], si_deadline=fields.get('si_deadline'),
                                        received_at=received_at)
    fields['planned_ship_date'] = planned.isoformat() if planned else ''
    if not booking:
        result.warnings.append('未识别到 SO/BN 订舱号，需人工确认')
    if not fields['cutoff_date']:
        result.warnings.append('未识别到截关时间，需人工补充')
    if not fields.get('si_deadline'):
        result.warnings.append('未识别到 SI 截止时间，需人工补充')
    _terminal_locations(source, fields, result.warnings)
    result.fields = fields
    result.trace.append(_trace('SHIP-CARRIER-FORM-001', fields.copy()))
    return result


def extract_fields(text: str, *, received_at: str = '', layout: str = '', tables: list | None = None) -> FieldExtraction:
    if is_vendor_booking(text):
        return _vendor_booking(text, layout)
    result = FieldExtraction()
    profile = booking_profile(text)
    if _HMM_BOOKING_ACK.search(text):
        profile = 'HMM'
    if _COSCO_BOOKING_ISSUER.search(text):
        profile = 'COSCO SHIPPING Lines'
    if profile:
        result.fields['booking_format'] = profile
        result.trace.append(_trace('SHIP-FORMAT-001', {'booking_format': profile}))
    else:
        text = normalize_mail_rows(text)
    form_ids = form_booking_numbers(profile, text, layout)
    regional = regional_numbers(text)
    if profile in regional:
        form_ids = regional[profile]
    if profile == 'Hapag-Lloyd' and not form_ids:
        form_ids = re.findall(r'^Our Reference: *(\d{7,10})\b', text, re.M | re.I)
    all_ids = set(form_ids)
    all_ids.update(n for ids in regional.values() for n in ids)
    if profile:
        all_ids.update(additional_booking_numbers(text, layout, profile))
    if _multiple_bookings(text, all_ids):
        result.warnings.append('正文或表格含多个订舱号，已跳过混合资料，请按订舱号分票核对。')
        result.fields['ambiguous_booking'] = '1'
        text = layout = ''
        profile = ''
        form_ids = []
    if profile == 'WAN HAI' and layout and (reverse := re.search(r'^([A-Z0-9 .-]+/ *[A-Z0-9-]+)航名/航次', text, re.M)):
        layout += '\n航名/航次 ' + reverse[1]
    if text and (profile in FORMS or profile in ('Yang Ming', 'WAN HAI', 'EVERGREEN LINE', 'PANDA EXPRESS LINE')):
        return _bilingual_booking(profile, layout or text, tables or [], received_at, form_ids[0] if form_ids else '')
    shippers = shipper_names(layout or text)
    if len(shippers) == 1:
        result.fields['shipper'] = next(iter(shippers))
    elif shippers:
        result.warnings.append('有多个发货商，请核对后填写。')
    # A booking party, carrier, vessel or signature is not a factory. Keep explicit labels only.
    owners = {m.strip() for m in re.findall(
        r'(?im)^[ \t]*(?:实际工厂|所属工厂|生产工厂|厂名|工厂(?:名称)?|贸易抬头|factory(?: name)?|'
        r'manufacturer|vendor|trading title)[ \t]*[:：][ \t]*([^\r\n]{1,200})$', text.replace('\r', '')
    ) if has_value(m)}
    # The explicit factory can differ from the shipper named on a carrier booking.
    if not owners:
        owners = shippers.copy()
    if len(owners) == 1:
        result.fields['factory_name'] = owners.pop()
    elif owners:
        result.fields['factory_ambiguous'] = '1'
        result.warnings.append('邮件列有多个工厂或贸易抬头，请逐行核对工厂归属。')
    houses = {m.strip() for m in re.findall(
        r'(?im)^[ \t]*(?:洋行(?:名称)?|trading house)[ \t]*[:：][ \t]*([^\r\n]{1,200})$', text.replace('\r', '')
    ) if has_value(m)}
    if len(houses) == 1:
        result.fields['trading_house'] = houses.pop()
    year = _year_hint(text, received_at)
    so = _first_id_group(text, (_BOOKING_ID,))
    if not so and form_ids:
        so = form_ids[0]
    # An unrecognised variant of a bill-only form must not bypass its
    # label and identifier checks via the generic B/L fallback.
    unverified_bill = not profile and re.search(r'MOHILL LINE|www\.newnewship\.com', text, re.I)
    if not so and profile != 'ONE' and not unverified_bill:
        so = _first_id_group(text, _SO_PATTERNS)
    container_so = _first_id_group(text, (_CONTAINER_SO_ID,))
    if container_so:
        result.fields['container_so'] = container_so
        so = so or container_so
    result.fields['so_number'] = so
    result.fields['booking_no'] = so
    result.trace.append(_trace('SHIP-SO-001', {'so_number': so, 'booking_no': so}))
    if not so:
        result.warnings.append('未识别到 SO/BN 订舱号，需人工确认')

    container = _CONTAINER.search(text)
    container_type = f'{container.group(1)}*{container.group(2)}{container.group(3).upper()}' if container else ''
    if not container_type:
        type_container = _TYPE_CONTAINER.search(text)
        if type_container:
            count = type_container.group(1) or '1'
            container_type = f'{count}*{type_container.group(2)}{type_container.group(3).upper()}'
    if not container_type:
        zim = _ZIM_CONTAINER.search(text)
        if zim:
            kind = 'GP' if zim.group(2).upper() == 'DRY' else zim.group(2).upper()
            container_type = f'{zim.group(1)}*{zim.group(3)}{kind}'
    result.fields['container_type'] = container_type
    result.trace.append(_trace('SHIP-CT-001', {'container_type': container_type}))

    vessel_raw_initial = _first_vessel_group(text, _VESSEL)
    vessel_name, vessel_voyage = _parse_vessel_voyage(vessel_raw_initial) if vessel_raw_initial else ('', '')
    if _is_invalid_vessel(vessel_name):
        vessel_name = ''
    result.fields['vessel_name'] = vessel_name
    result.trace.append(_trace('SHIP-VESSEL-001', {'vessel_name': vessel_name}))

    si, si_candidates = _deadline(text, _SI_LABELS, year)
    deadlines = booking_deadlines(profile, text, layout)
    if deadlines is not None:
        si = deadlines[1]
        si_candidates = [si] if si else []
    result.fields['si_deadline'] = si
    result.trace.append(_trace('SHIP-SI-001', {'si_deadline': si, 'candidates': si_candidates}))
    if not si:
        result.warnings.append('未识别到 SI 截止时间，需人工补充')
    elif len(si_candidates) > 1:
        result.warnings.append(f'识别到多个 SI 截止时间（{("、".join(si_candidates))}），已采用最早时间，请人工确认')

    cutoff, cutoff_candidates = _deadline(text, _CY_LABELS, year)
    if deadlines is not None:
        cutoff = deadlines[0]
        cutoff_candidates = [cutoff] if cutoff else []
    result.fields['cutoff_date'] = cutoff
    result.trace.append(_trace('SHIP-CY-001', {'cutoff_date': cutoff}))
    if not cutoff:
        result.warnings.append('未识别到截关时间，需人工补充')
    elif len(cutoff_candidates) > 1:
        result.warnings.append(f'识别到多个截关时间（{("、".join(cutoff_candidates))}），已采用最早时间，请人工确认')

    origin_text = _without_destinations(text)
    loading = explicit_origin_port(text)
    port = loading or _port(origin_text)
    result.fields['port'] = port

    warehouse_no = _first_group(text, _WAREHOUSE)
    result.fields['warehouse_no'] = warehouse_no
    result.trace.append(_trace('SHIP-WH-001', {'warehouse_no': warehouse_no}))

    destination = _first_port_group(text, _DESTINATION)
    explicit_country = explicit_destination_country(text)
    result.fields['destination'] = destination
    result.fields['destination_country'] = explicit_country or destination_country_from_value(destination)
    result.trace.append(_trace('SHIP-DEST-001', {
        'destination': destination, 'destination_country': result.fields['destination_country'],
    }))

    brand, brand_source = _read_brand(text, profile)
    if not brand and profile == 'CMA CGM' and layout:
        brand, brand_source = _read_brand(layout, profile)
    if party := _brand_party(layout or text, profile) or _brand_party(text, profile):
        result.fields['brand_party'] = party
    if brand_source:
        result.fields['brand_source'] = brand_source
    customer = _first_group(text, _CUSTOMER)
    if customer:
        customer = re.split(r'(?:^|\s+)Commodity\s+Description\s*[:：]', customer, maxsplit=1, flags=re.I)[0].strip()
    result.fields['brand'] = brand
    result.fields['customer'] = customer
    result.trace.append(_trace('SHIP-CUST-001', {'customer': customer}))

    if profile == 'Hapag-Lloyd' and re.search(r'Quotation\s*/\s*Contract', text, re.I):
        # Never scan ahead into Customer Reference when the contract cell is empty.
        contract = _first_id_group(text, (_HAPAG_CONTRACT,))
    else:
        contract = _first_id_group(text, _CONTRACT)
    result.fields['contract_no'] = contract
    result.fields['contract_tails'] = _contract_tails(contract)
    # A carrier reference may itself start with "PONO". Leave real PO labels searchable.
    po_text = text
    for label in (MSC_SHIPMENT_ID, _ZIM_REFERENCE, _ZIM_REFERENCE_REVERSED):
        po_text = label.sub(' ', po_text)
    if profile == 'MSC' and layout:
        # Text runs can repeat Shipment ID on separate lines far from its label.
        # Only suppress the standalone value verified against the rendered row.
        for reference in set(MSC_SHIPMENT_ID.findall(layout)):
            po_text = re.sub(rf'^[ \t]*{re.escape(reference)}[ \t]*\r?$', '', po_text, flags=re.I | re.M)
    po_no = _first_id_group(po_text, _PO_PATTERNS)
    if profile == 'ZIM' and (order := re.search(r'P\.O\. NO\.: *(\d+)PO TYPE:', po_text, re.I)):
        po_no = order[1]
    if po_no:
        result.fields['po_no'] = po_no
    transport = transport_company(text) or profile
    # The FROM line on a COSCO confirmation identifies the issuing office, not a port.
    if issuer := _COSCO_BOOKING_ISSUER.search(text):
        result.fields['booking_issuer'] = issuer[1]
        transport = transport or 'COSCO SHIPPING Lines'
    if transport:
        result.fields['transport_company'] = transport
    result.trace.append(_trace('SHIP-CON-001', {
        'contract_no': contract, 'contract_tails': result.fields['contract_tails'], 'po_no': po_no,
    }))

    route = _ROUTE.search(text)
    from_port = _clean(route.group(1)) if route and not _is_invalid_port(route.group(1)) else _clean(_first_port_group(text, _FROM_LINE))
    to_port = _clean(route.group(2)) if route and not _is_invalid_port(route.group(2)) else _clean(_first_port_group(text, _TO_LINE))
    result.fields['from_port'] = from_port
    result.fields['to_port'] = to_port or destination
    if not result.fields['destination_country']:
        result.fields['destination_country'] = destination_country_from_value(result.fields['to_port'])
    result.trace.append(_trace('SHIP-ROUTE-001', {
        'from_port': from_port, 'to_port': result.fields['to_port'],
        'destination_country': result.fields['destination_country'],
    }))

    voyage = _first_id_group(text, _VOYAGE) or vessel_voyage
    result.fields['voyage_no'] = voyage
    amendment_vessel = _AMENDMENT_VESSEL.search(text)
    if amendment_vessel:
        cand_name = _clean(amendment_vessel.group(1))
        if not _is_invalid_vessel(cand_name):
            result.fields['vessel_name'] = cand_name
            result.fields['voyage_no'] = amendment_vessel.group(2)
    result.trace.append(_trace('SHIP-VOY-001', {'voyage_no': result.fields['voyage_no']}))

    booking_date_raw = _first_group(text, _BOOKING_DATE)
    booking_date = parse_schedule_date(booking_date_raw, year) if booking_date_raw else None
    result.fields['booking_date'] = booking_date.isoformat() if booking_date else ''
    result.trace.append(_trace('SHIP-BDATE-001', {'booking_date': result.fields['booking_date']}))

    if re.search(r'Booking\s+Confirmation|HAPAG-LLOYD|CMA\s*CGM', text, re.I):
        _apply_booking_confirmation(text, result, year)
        if profile == 'Hapag-Lloyd':
            # The plain-text layout puts the vessel above the internal DP voyage.
            route = re.search(r'^([A-Z][A-Z0-9 .-]{1,45})\s*\nDP Voyage: *\d+\s+Voy\. No: *([A-Z0-9-]+)', text, re.M)
            if route:
                result.fields.update(vessel_name=route[1].strip(), voyage_no=route[2])
            if re.search(r'Export terminal delivery(?: address)?\s+YANTIAN INTERNATIONAL CONTAINER', text, re.I):
                result.fields['terminal'] = '盐田国际集装箱码头'
        if deadlines is not None:
            result.fields['cutoff_date'], result.fields['si_deadline'] = deadlines
        port = result.fields.get('port') or port
        cutoff = result.fields.get('cutoff_date') or cutoff
        si = result.fields.get('si_deadline') or si
        container_type = result.fields.get('container_type') or container_type
    if profile in ('', 'Maersk A/S') and re.search(r'\bMAERSK\b|BOOKING\s+AMENDMENT', text, re.I):
        _apply_maersk_booking(text, result, year)
        if profile == 'Maersk A/S' and (equipment := maersk_equipment(text)):
            result.fields['container_type'] = equipment
        port = result.fields.get('port') or port
        cutoff = result.fields.get('cutoff_date') or cutoff
        si = result.fields.get('si_deadline') or si
        container_type = result.fields.get('container_type') or container_type
    _apply_common_labels(text, result)
    port = loading or result.fields.get('port') or port
    cutoff = result.fields.get('cutoff_date') or cutoff
    si = result.fields.get('si_deadline') or si
    container_type = result.fields.get('container_type') or container_type

    # Both manual confirmation and mailbox sync read ship_date. Do not
    # promote a calculated fallback or a vessel ETD into an instruction.
    explicit_ship_date = parse_schedule_date(_ship_date_text(text), year)
    if explicit_ship_date:
        result.fields['ship_date'] = explicit_ship_date.isoformat()
    planned = resolve_planned_ship_date(
        ship_date=result.fields.get('ship_date'),
        cutoff_date=cutoff,
        si_deadline=si,
        received_at=received_at,
    )
    result.fields['planned_ship_date'] = planned.isoformat() if planned else ''
    if result.fields.get('maersk_etd') and not explicit_ship_date:
        try:
            from datetime import date as _date
            result.fields['planned_ship_date'] = _date.fromisoformat(result.fields['maersk_etd']).isoformat()
        except ValueError:
            pass
    result.trace.append(_trace('SHIP-DATE-001', {'planned_ship_date': result.fields['planned_ship_date']}))
    if re.search(r'Booking\s+Receipt\s+Notice|Vessel\s+Voy\s*age', text, re.I):
        _apply_one_booking(layout or text, result, text if profile == 'ONE' else '')
    if profile == 'ZIM' or (not profile and re.search(r'Vessel\s+Code\s*:|Shipping\s+Order\s+No\.', text, re.I)):
        _apply_zim_booking(text, result)
    if re.search(r'1st\s+Vessel/Voyage|Booking\s+Notice', text, re.I):
        _apply_hmm_booking(text, result)
    if profile == 'MSC' or (not profile and re.search(r'MEDITERRANEAN\s+SHIPPING\s+COMPANY|\bMSC\b', text, re.I)):
        _apply_msc_booking(text, result)

    if profile == 'Maersk A/S' and result.fields.get('maersk_etd') and result.fields.get('cutoff_date'):
        if result.fields['cutoff_date'][:10] > result.fields['maersk_etd']:
            result.warnings.append('马士基截重柜时间晚于运输计划开船日，请在制单前核对最新船期和截止时间。')
    if profile:
        extra = carrier_supplement(profile, text, layout, result.fields['booking_date'])
        # A single detail page cannot replace the MSC cover's equipment totals.
        if profile == 'MSC' and '*' in (result.fields.get('container_type') or ''):
            extra.pop('container_type', None)
        if result.fields.get('brand_source') == 'label':
            extra.pop('brand', None)
            extra.pop('brand_source', None)
        result.fields.update(extra)
        container_type = result.fields.get('container_type') or container_type
        if extra.get('contract_no'):
            result.fields['contract_tails'] = _contract_tails(extra['contract_no'])
        if profile == 'Hapag-Lloyd' and extra.get('customer_reference', '').upper().startswith('AMZ-') and not brand:
            result.warnings.append(f"客户参考号 {extra['customer_reference']} 已保留，品牌请核对。")
        if profile == 'MSC' and 'BOP2QR:' in layout:
            result.warnings.append('MSC 原件使用特殊字体，柜量及截柜、补料、VGM 时间请核对原件。')
        if result.fields.get('contract_no', '').upper() in extra.get('po_numbers', ()):
            result.fields.update(contract_no='', contract_tails=[])
        if deadline := extra.get('customer_si_vgm_deadline'):
            result.warnings.append(f"客户批注要求在 {deadline.replace('T', ' ')} 前提交 SI 和 VGM，请提前处理。")
        elif profile == 'CMA CGM' and re.search(r'SI *& *VGM *[:：]', text, re.I):
            result.warnings.append('另有 SI 和 VGM 时间批注，请核对原件。')
        if profile == 'CMA CGM' and extra.get('po_numbers') and not result.fields.get('contract_no'):
            result.warnings.append(f"已保留 {len(extra['po_numbers'])} 个 PO，请在「核对箱唛」查看，合同号待核对。")
        if extra:
            result.trace.append(_trace('SHIP-BOOKING-EXTRA-001', extra))
    if profile == 'ZIM' and port and not _explicit_terminal(origin_text):
        result.warnings.append('订舱单仅列装货港，具体码头和图示截止时间请对照原件核实。')
    if profile == 'OOCL' and port == '盐田' and '盐田国际集装箱码头' in text:
        result.fields['terminal'] = '盐田国际集装箱码头'
    if profile and result.fields.get('so_number') and not result.fields.get('container_so'):
        result.fields['container_so'] = result.fields['so_number']

    # Carrier layouts can mention several terminals and the discharge port on the same page.
    if loading:
        result.fields.update(from_port=loading, port=loading)
    elif origin := result.fields.get('from_port'):
        result.fields['port'] = normalize_origin_port(origin)

    mode = 'warehouse' if re.search(r'交仓|入仓|散货收货站|\bCFS\b', text, re.I) else ('container' if container_type else 'unknown')
    result.fields['shipment_mode'] = mode
    result.trace.append(_trace('SHIP-MODE-001', {'shipment_mode': mode}))
    result.fields['parser_version'] = PARSER_VERSION
    for key in ('port', 'from_port'):
        value = str(result.fields.get(key) or '').strip()
        if _is_invalid_port(value) or 'FLAG:' in value.upper() or '码头' in value or re.match(r'^[A-Z]{4}\d', value):
            result.fields[key] = ''
    for key in ('to_port', 'destination'):
        value = str(result.fields.get(key) or '').strip()
        if _is_invalid_port(value):
            result.fields[key] = ''
    result.trace.append(_trace('SHIP-PORT-001', {'port': result.fields['port']}))
    terminal = _explicit_terminal(origin_text)
    if terminal:
        result.fields['terminal_source'] = 'label'
    else:
        terminal = result.fields.get('terminal') or _terminal(origin_text, result.fields['port'])
    result.fields['terminal'] = terminal
    _terminal_locations(text, result.fields, result.warnings)
    result.fields['table_name'] = f'{terminal or result.fields["port"] or "待定码头"}SO排期表'
    result.trace.append(_trace('SHIP-TERM-001', {'terminal': terminal, 'table_name': result.fields['table_name']}))
    result.fields['destination_country'] = (
        explicit_country
        or destination_country_from_value(result.fields['destination'])
        or destination_country_from_value(result.fields['to_port'])
        or result.fields.get('destination_country')
    )
    return result


def _apply_booking_confirmation(text: str, result: FieldExtraction, year: int) -> None:
    """Override fields with the structured layout of carrier booking confirmations."""
    fields = result.fields
    contract = _first_id_group(text, (_CONTRACT[0],))
    if contract:
        fields['contract_no'] = contract
        fields['contract_tails'] = _contract_tails(contract)

    for vessel_match in _BOOKING_VESSEL.finditer(text):
        cand_vessel = _clean(vessel_match.group(1))
        if _is_invalid_vessel(cand_vessel):
            continue
        fields['vessel_name'] = cand_vessel
        parsed = parse_schedule_date(vessel_match.group(2), year)
        if parsed and not (fields.get('booking_format') == 'CMA CGM' and fields.get('booking_date')):
            fields['booking_date'] = parsed.isoformat()
        break

    voyage = _first_id_group(text, (_BOOKING_VOYAGE,))
    if voyage:
        fields['voyage_no'] = voyage

    container_types: list[str] = []
    for count, size, kind in _BOOKING_TYPES.findall(text):
        value = f'{count}*{size}{kind.upper()}'
        if value not in container_types:
            container_types.append(value)
    if container_types:
        fields['container_type'] = ', '.join(container_types)

    from_match = _UNLOCODE_ORIGIN_PATTERN.search(_without_destinations(text))
    if from_match:
        fields['from_port'] = normalize_origin_port(from_match.group(0))
        fields['port'] = fields['from_port']
    destination_text = re.sub(
        r'^[ \t]*(?:From|Port of Loading|Loading Port|POL|装货港|起运港)[ \t]*[:：=]'
        r'[ \t]*(?:\r?\n[ \t]*)?[^\r\n]*',
        '', text, flags=re.I | re.M,
    )
    to_match = _UNLOCODE_DEST_PATTERN.search(destination_text)
    if to_match:
        raw_to = _clean(to_match.group(0)).split(' DP ')[0].strip()
        # Hapag's narrow "To" column can wrap a port name. Only complete
        # the fragment when the route table repeats the very same code/name.
        if fields.get('booking_format') == 'Hapag-Lloyd' and to_match[3]:
            full = re.search(rf'^{re.escape(raw_to)} [A-Z][A-Z .-]{{1,28}}(?=,|$)', destination_text, re.M)
            if full:
                raw_to = _clean(full[0])
        fields['to_port'] = raw_to
        fields['destination'] = raw_to
        fields['destination_country'] = destination_country_from_value(raw_to)


    result.trace.append(_trace('SHIP-BOOKING-001', {
        'vessel_name': fields.get('vessel_name'), 'voyage_no': fields.get('voyage_no'),
        'container_type': fields.get('container_type'), 'contract_no': fields.get('contract_no'),
        'from_port': fields.get('from_port'), 'to_port': fields.get('to_port'),
        'cutoff_date': fields.get('cutoff_date'), 'si_deadline': fields.get('si_deadline'),
    }))


def _clean_port(value: str) -> str:
    text = re.split(r'\s+/\s+|\s+(?:ETA|ETD|TML|Facility|Terminal|Port\s+Cut-?|Port\s+Cargo|SI\s+Cut)\b|[,;]', _clean(value), maxsplit=1, flags=re.I)[0]
    return text.strip(' .:-')


def explicit_origin_port(text: str) -> str:
    """Read a labelled loading port, stopping before the next field of a flattened row."""
    raw = _first_group(text, _COMMON_LOADING)
    if _TERMINAL_NOTICE.match(raw):
        return ''
    raw = re.split(
        r'\s*(?:\b(?:POD|Port\s+of\s+Discharge|Discharge\s+Port|Place\s+of\s+Delivery|Destination)\b|'
        r'目的港|卸货港|卸港|卸货码头|卸船码头|收货地|'
        r'订舱号|船名|航次|运输公司|柜型|截关|[。])', raw, maxsplit=1, flags=re.I,
    )[0]
    value = _clean_port(raw)
    if _is_invalid_port(value) or len(value) > 64 or ':' in value or '：' in value:
        return ''
    return normalize_origin_port(value)


def _parse_vessel_voyage(raw: str) -> tuple[str, str]:
    text = re.sub(r'\([^)]*\)', '', _clean(raw))
    text = re.split(r'\s+(?:ETD|ETA|ETB|Vessel\s+Code)\b', text, maxsplit=1, flags=re.I)[0].strip()
    if '/' in text:
        left, right = text.rsplit('/', 1)
        right_clean = re.sub(r'^V\.?\s*', '', right.strip(), flags=re.I)
        if re.fullmatch(r'(?=[A-Z0-9\-]*\d)[A-Z0-9\-]{2,14}', right_clean, re.I):
            return _clean(left), _clean(right_clean)
    v_match = re.search(r'\bV\.?\s*([A-Z0-9\-]*\d[A-Z0-9\-]{1,12})\s*$', text, re.I)
    if v_match:
        return _clean(text[:v_match.start()]), _clean(v_match.group(1))
    tokens = text.split()
    for index in range(len(tokens) - 1, 0, -1):
        if re.fullmatch(r'(?=[A-Z0-9\-]*\d)[A-Z0-9\-]{2,14}', tokens[index], re.I):
            return ' '.join(tokens[:index]), tokens[index]
    return text, ''


def _apply_common_labels(text: str, result: FieldExtraction) -> None:
    """Fill fields from labels shared by HMM / MSC / OOCL / COSCO / ZIM layouts."""
    fields = result.fields

    contract = _first_id_group(text, _COMMON_CONTRACT)
    if contract and (not fields.get('contract_no') or _is_invalid_identifier(fields['contract_no'])):
        fields['contract_no'] = contract
        fields['contract_tails'] = _contract_tails(contract)

    discharge = _clean_port(_first_port_group(text, _COMMON_DISCHARGE))
    if discharge and (not fields.get('to_port') or _is_invalid_port(fields.get('to_port') or '')):
        fields['to_port'] = discharge
        fields['destination'] = discharge
        fields['destination_country'] = destination_country_from_value(discharge)

    vessel_raw = _first_vessel_group(text, _COMMON_VESSEL)
    if vessel_raw and (not fields.get('vessel_name') or _is_invalid_vessel(fields.get('vessel_name') or '')):
        name, voyage = _parse_vessel_voyage(vessel_raw)
        if name and not _is_invalid_vessel(name):
            fields['vessel_name'] = name
        if voyage and not fields.get('voyage_no'):
            fields['voyage_no'] = voyage

    explicit_candidates: list[tuple[str, str, str]] = []
    for match in _COMMON_CONTAINER[0].finditer(text):
        explicit_candidates.append((match.group(1), match.group(2), match.group(3)))
    for match in _COMMON_CONTAINER[1].finditer(text):
        explicit_candidates.append((match.group(1), match.group(3), match.group(2)))
    fallback_candidates: list[tuple[str, str, str]] = []
    for match in _COMMON_CONTAINER[2].finditer(text):
        fallback_candidates.append(('1', match.group(1), match.group(2)))
    if size := _COMMON_CONTAINER[3].search(text):
        fallback_candidates.append((size[1] or '1', '40', 'HQ'))

    candidates = explicit_candidates or (fallback_candidates if not fields.get('container_type') else [])
    if candidates and ',' not in str(fields.get('container_type') or ''):
        formatted: list[str] = []
        for count, size, kind in candidates:
            upper_kind = kind.upper()
            if 'HIGH' in upper_kind or 'HI-' in upper_kind:
                normalized = 'HQ'
            elif 'DRY' in upper_kind:
                normalized = 'GP'
            else:
                normalized = upper_kind
            entry = f'{count}*{size}{normalized}'
            if entry not in formatted:
                formatted.append(entry)
        if formatted:
            fields['container_type'] = ', '.join(formatted)

    result.trace.append(_trace('SHIP-LABELS-001', {
        'contract_no': fields.get('contract_no'), 'from_port': fields.get('from_port'),
        'to_port': fields.get('to_port'), 'vessel_name': fields.get('vessel_name'),
        'voyage_no': fields.get('voyage_no'), 'container_type': fields.get('container_type'),
    }))


def _apply_maersk_booking(text: str, result: FieldExtraction, year: int) -> None:
    """Override fields for Maersk booking amendments / scanned booking PDFs."""
    fields = result.fields
    contract = _first_group(text, (_MAERSK_CONTRACT,))
    if contract and contract != fields.get('so_number'):
        fields['contract_no'] = contract
        fields['contract_tails'] = _contract_tails(contract)

    vessel = _MAERSK_VESSEL.search(text)
    if vessel:
        fields['vessel_name'] = _clean(vessel.group(1))
        fields['voyage_no'] = vessel.group(2)
        etd = _MAERSK_ETD.search(text[vessel.end():vessel.end() + 240])
        if etd:
            fields['maersk_etd'] = etd.group(1)

    container = _MAERSK_CONTAINER.search(text)
    if container:
        kind = 'GP' if container.group(2).upper() == 'DRY' else container.group(2).upper()
        fields['container_type'] = f'1*{container.group(1)}{kind}'

    origin_match = _MAERSK_FROM.search(text)
    if origin_match and not _is_invalid_port(origin_match.group(1)):
        origin = _clean(origin_match.group(1))
        fields['from_port'] = normalize_origin_port(origin)
        fields['port'] = fields['from_port']
    destination_match = _MAERSK_TO.search(text)
    if destination_match and not _is_invalid_port(destination_match.group(1)):
        destination = _clean(destination_match.group(1))
        fields['to_port'] = destination
        fields['destination'] = destination
        fields['destination_country'] = destination_country_from_value(destination)

    if not fields.get('vessel_name'):
        table_vessel = _MAERSK_TABLE_VESSEL.search(text)
        if table_vessel:
            fields['vessel_name'] = re.sub(r'^MVS\s+', '', _clean(table_vessel.group(1)), flags=re.I)
            fields['voyage_no'] = table_vessel.group(2)
        else:
            named_vessel = _MAERSK_VESSEL_NAME.search(text)
            if named_vessel:
                fields['vessel_name'] = _clean(named_vessel.group(1))

    from_value = _first_port_group(text, (_MAERSK_FROM_VALUE,))
    if from_value:
        origin = _clean(from_value).split(',')[0].strip()
        fields['from_port'] = normalize_origin_port(origin)
        fields['port'] = fields['from_port']
    to_value = _first_port_group(text, (_MAERSK_TO_VALUE,))
    if to_value:
        destination = _clean(to_value).split(',')[0].strip()
        fields['to_port'] = destination
        fields['destination'] = destination
        fields['destination_country'] = destination_country_from_value(to_value)
    if not fields.get('container_type'):
        sizes = []
        for size in re.findall(r'\b(20|40)\s+DRY\b', text, re.I):
            value = f'1*{size}GP'
            if value not in sizes:
                sizes.append(value)
        if sizes:
            fields['container_type'] = ', '.join(sizes)
    if not fields.get('maersk_etd'):
        etd = _MAERSK_TABLE_ETD.search(text)
        if etd:
            fields['maersk_etd'] = etd.group(1)
    if 'YANTIAN' in text.upper():
        fields['terminal'] = '盐田国际码头'

    result.trace.append(_trace('SHIP-MAERSK-001', {
        'so_number': fields.get('so_number'), 'contract_no': fields.get('contract_no'),
        'vessel_name': fields.get('vessel_name'), 'voyage_no': fields.get('voyage_no'),
        'container_type': fields.get('container_type'), 'from_port': fields.get('from_port'),
        'to_port': fields.get('to_port'), 'destination_country': fields.get('destination_country'),
        'maersk_etd': fields.get('maersk_etd'),
    }))


_NEXT_DATE_FIELD = re.compile(
    r'\b(?:VGM|SI|CY|Cargo|Doc|INTENDED|ETD|ETA|ETB|Shipping Instruction|Booking Date|'
    r'FCL delivery|Gate Open|Port Cut|Vessel|Voyage|Contract|Container)\b|'
    r'(?<![(（])(?:截止单证|截止放行|截补料|截单|截重?柜|截关|截放行|开仓|开舱|进仓|入仓|出货|船期|'
    r'交柜截止|到货截止|开船|补料截止|提单补料|截VGM|S/I|订舱|订仓|合同号|船名|航次|柜型|柜号|箱型|订单号|预计开船)',
    re.I,
)


def _deadline(text: str, labels, year: int) -> tuple[str, list[str]]:
    candidates: list[str] = []
    for label in labels:
        for match in label.finditer(text):
            # Allow the value on the next line, but never borrow a date or
            # a clock from a neighbouring field when this one is blank.
            tail = text[match.end():match.end() + 160].lstrip(' \t:：')
            if tail.startswith(('\r', '\n')):
                tail = tail.lstrip('\r\n \t')
                # Only an unlabelled date can continue a blank label.
                if not re.match(r'(?:\d|[A-Z]{3,9}[ ,.-]+\d|星期[一二三四五六日天])', tail, re.I):
                    continue
            window = tail.partition('\n')[0]
            window = _NEXT_DATE_FIELD.split(window, maxsplit=1)[0]
            parsed = parse_schedule_date(window, year)
            if parsed is None:
                from datetime import date as _date
                fallback = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', window)
                if fallback:
                    try:
                        parsed = _date(int(fallback.group(3)), int(fallback.group(2)), int(fallback.group(1)))
                    except ValueError:
                        parsed = None
            if parsed is None:
                from datetime import date as _date
                months = {name: index for index, name in enumerate(
                    ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), start=1)}
                compact = re.search(r'(\d{1,2})\s*([A-Za-z]{3})\s*(\d{2})\b', window)
                if compact and compact.group(2).lower() in months:
                    try:
                        parsed = _date(2000 + int(compact.group(3)), months[compact.group(2).lower()], int(compact.group(1)))
                    except ValueError:
                        parsed = None
            if parsed is None:
                continue
            clock = re.search(r'(\d{1,2})\s*[:：]\s*(\d{2})', window[:80])
            hour, minute = (int(clock.group(1)), int(clock.group(2))) if clock else (0, 0)
            if hour > 23 or minute > 59:
                continue
            value = f'{parsed.isoformat()}T{hour:02d}:{minute:02d}'
            if value not in candidates:
                candidates.append(value)
    return (min(candidates) if candidates else ''), candidates


def _without_destinations(text: str) -> str:
    """Discharge fields and policy notices can also contain loading port codes."""
    return re.sub(
        r'(?:\b(?:POD|To|Destination|Port of Discharge|Discharge (?:Port|Terminal)|Place of Delivery)\b|'
        rf'{_EMPTY_PICKUP}|{_TERMINAL_ADDRESS}|卸货港|卸港|卸货码头|卸船码头|收货地|目的港|目的地)[ \t]*[:：=]?[ \t]*(?:\r?\n)?[^\r\n]*',
        '', _TERMINAL_NOTICE.sub('', text or ''), flags=re.I,
    )


def _port(origin_text: str) -> str:
    upper = origin_text.upper()
    for token, name in PORTS.items():
        if token.upper() in upper:
            return name
    return ''


def normalize_origin_port(value: str) -> str:
    cleaned = _clean(value)
    upper = cleaned.upper()
    for token, name in PORTS.items():
        if token.upper() in upper:
            return name
    if upper in _TERMINAL_CODES:
        return _TERMINAL_CODES[upper][:2]
    return cleaned


_INVALID_PORT_LABELS = {
    '卸货港', '装货港', '目的地', '第一中转港', '收货地', '发货人', '收货人',
    '船名/航次', '柜型/数量', '订舱号', '提单号', '码头', '起运港', '目的港',
}


def _is_invalid_port(value: str) -> bool:
    text = (value or '').strip()
    if not text or text.upper() in {'TBD', 'TBC', 'TBA', 'N/A', '待定', '待确认', '待通知', '未定', '无', '-', '—'}:
        return True
    if text in _INVALID_PORT_LABELS or any(lbl in text for lbl in ('卸货港', '装货港', '目的地', '第一中转港', '收货地', '755 25180000')):
        return True
    if '@' in text or _EMAIL_ADDRESS.search(text) or re.search(r'\b(?:Ltd\.?|Forwarder)$|有限公司$', text, re.I):
        return True
    if re.match(r'^(?:mailto|https?):', text, re.I):
        return True
    return False


def _terminal_locations(text: str, fields: dict, warnings: list[str]) -> None:
    """Keep the full-return location and the empty pickup separate from the POL."""
    for key, label, pattern in (
        ('terminal_address', '码头地址', _TERMINAL_ADDRESS), ('empty_pickup', '提空柜地点', _EMPTY_PICKUP),
    ):
        values = set()
        for match in re.finditer(rf'(?:^|[ \t|;；，,]){pattern}[ \t]*[:：=][ \t]*([^\r\n|;；]+)', text, re.I | re.M):
            value = re.split(rf'(?:{_EMPTY_PICKUP}|{_TERMINAL_ADDRESS}|截关|目的港|卸货港|订舱号|船名|航次|ETA|ETD|POD)\s*[:：=]',
                             match[1], maxsplit=1, flags=re.I)[0].strip(' ,，。')
            if not has_value(value) or _is_invalid_port(value) or re.fullmatch(r'[\d ./年月日\-]+', value):
                continue
            if re.fullmatch(r'[\w（）()· ,，./\-]{2,120}', value):
                values.add(value)
        if len(values) == 1:
            fields[key] = values.pop()
        elif values:
            fields[key + '_conflict'] = '1'
            warnings.append(f'有多个{label}，请核对后填写。')


def terminal_detail(fields: dict, port: str) -> str:
    """A display option for a single booking. Never change the short loading port."""
    if fields.get('origin_port_edited') or fields.get('booking_format') == 'Delivery Order':
        return ''
    name = str(fields.get('terminal') or '').replace('\u200b', '').strip()
    address = str(fields.get('terminal_address') or '').strip()
    pickup = str(fields.get('empty_pickup') or '').strip()
    mct = re.fullmatch(r'MCT\s*[（(]\s*海星港口\s*[）)]', name, re.I)
    shekou = bool(mct or name == '妈湾集装箱码头')
    if shekou and port != '蛇口':
        return ''
    if not shekou and (fields.get('terminal_source') != 'label' or _is_invalid_port(name) or name == f'{port}码头'):
        name = ''
    if name and (known := _port(name)) and known != port:
        return ''
    use_default = port == '蛇口' and not address and not fields.get('terminal_address_conflict')
    if mct:
        name = 'MCT（海星港口）'
        if use_default:
            address = '位于深圳蛇口'
    elif name == '妈湾集装箱码头' and use_default:
        address = '深圳市前海深港合作区临海大道'
    if not (name or address or pickup):
        return ''
    details = name or port
    if address and address not in details:
        details += '，' + address
    if pickup:
        details += ' 提空柜：' + pickup
    return details if details != port else ''


def _first_port_group(text: str, patterns) -> str:
    for pattern in patterns:
        for match in pattern.finditer(text):
            candidate = re.sub(r'\s+', ' ', match.group(1)).strip()
            if candidate and not _is_invalid_port(candidate):
                return candidate
    return ''


def _country(text: str) -> str:
    upper = (text or '').upper()
    for hints, name in COUNTRY_HINTS:
        for hint in hints:
            if any('\u4e00' <= ch <= '\u9fff' for ch in hint):
                if hint in upper:
                    return name
            elif re.search(rf'\b{re.escape(hint)}\b', upper):
                return name
    return ''


def _country_from_unlocode(text: str) -> str:
    upper = (text or '').upper()
    for match in re.finditer(r'\b([A-Z]{5})\b', upper):
        country = _DEST_UNLOCODES.get(match.group(1))
        if country:
            return country
    return ''


def destination_country_from_value(value: str) -> str:
    """Resolve a country only from a destination field, never a sender or origin address."""
    if re.search(r'\b(?:NEW YORK,\s*NY|MOBILE,\s*AL|USTIW)\b', value, re.I):
        return '美国'
    if re.search(r'\bHUNGARY\b', value, re.I):
        return '匈牙利'
    country = _country(value) or _country_from_unlocode(value)
    if country:
        return country
    if any(name in value for name in ('中国台湾', '台湾')):
        return '中国台湾'
    if '中国' in value or '东莞' in value or any(port in value for port in PORTS.values()):
        return '中国'
    if re.search(r'\b(?:CHINA|DONGGUAN|CN[A-Z]{3})\b', value, re.I):
        return '中国'
    if any(re.search(rf'\b{port}\b', value, re.I) for port in PORTS if port.isascii()):
        return '中国'
    return next((name for _, name in COUNTRY_HINTS if name in value), '')


def explicit_destination_country(text: str) -> str:
    for match in _DESTINATION_COUNTRY.finditer(text):
        line_start = text.rfind('\n', 0, match.start()) + 1
        if text[line_start:match.start()].lstrip().startswith('>'):
            continue
        value = _clean(re.split(r'[ \t]{2,}(?=[^:：\r\n]{2,35}[:：])', match.group(1), maxsplit=1)[0])
        if re.search(r'[:：]', value):
            continue  # A blank country field sometimes wraps onto a different labeled field.
        country = destination_country_from_value(value)
        if country:
            return country
    return ''


def _ship_date_text(text: str) -> str:
    match = re.search(
        r'(?:出货|走货|出运|提货|交仓)(?:日期|时间|日)?[ \t]*[:：][ \t]*(?:\r?\n[ \t]*)?'
        r'((?:20\d{2}[/年.-])?\d{1,2}[/月.-]\d{1,2}(?:/20\d{2})?)(?!\d)',
        text,
    )
    return match.group(1) if match else ''


_INVALID_ID_WORDS = {
    'SHIPPER', 'CONSIGNEE', 'NOTIFY', 'BOOKING', 'CONTRACT', 'VESSEL', 'VOYAGE',
    'PORT', 'TERMINAL', 'REMARKS', 'REMARK', 'CARRIER', 'FORWARDER', 'CUSTOMER',
    'DESCRIPTION', 'COMMODITY', 'QUANTITY', 'WEIGHT', 'VOLUME', 'PACKAGE',
    'NUMBER', 'REFERENCE', 'CONFIRMATION', 'NONE', 'N/A', 'TBD', 'EMAIL',
    'DATE', 'TIME', 'TYPE', 'SIZE', 'CODE', 'NAME', 'DIR', 'NO', 'REF',
    'PARTY', 'ADDRESS', 'CONTACT', 'PHONE', 'FAX', 'LOADING', 'DISCHARGE',
}


def _is_invalid_identifier(value: str) -> bool:
    text = (value or '').strip()
    if not text or len(text) < 2:
        return True
    if '@' in text:
        return True
    if text.upper() in _INVALID_ID_WORDS:
        return True
    if not re.search(r'\d', text):
        return True
    return False


def _is_invalid_vessel(value: str) -> bool:
    text = (value or '').strip()
    if not text or len(text) < 2:
        return True
    if not has_value(text) or text.startswith(('/', ':', '：', '-', '|')) or re.match(
        r'^(?:航次|船名|品牌|合同号|承运人|Voyage|Voy|Carrier|Brand|Contract)\s*[:：]', text, re.I,
    ):
        return True
    upper = text.upper()
    if upper in _INVALID_ID_WORDS or any(tok in upper for tok in ('CNYTN', 'YANTIAN', 'DEHAM', 'HAMBURG', 'CLOSING', 'CUT OFF', 'CUT-OFF', 'SHIPPER', 'CONSIGNEE', 'BOOKING')):
        return True
    if any(lbl in text for lbl in ('柜型', '数量', '发货人', '收货地', '装货港', '卸货港', '订舱号')):
        return True
    if re.fullmatch(r'[\s/:：\-_航次船名名称编号]+', text):
        return True
    return False


def _first_id_group(text: str, patterns) -> str:
    for pattern in patterns:
        for match in pattern.finditer(text):
            candidate = re.sub(r'\s+', ' ', match.group(1)).strip(' .:-/,;')
            candidate = re.sub(r'(?<=\d)Page$', '', candidate, flags=re.I)
            if candidate and not _is_invalid_identifier(candidate):
                return candidate
    return ''


def _first_vessel_group(text: str, patterns) -> str:
    for pattern in patterns:
        for match in pattern.finditer(text):
            candidate = re.sub(r'\s+', ' ', match.group(1)).strip()
            if candidate and not _is_invalid_vessel(candidate):
                return candidate
    return ''


def _first_group(text: str, patterns) -> str:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return re.sub(r'\s+', ' ', match.group(1)).strip()
    return ''


def _clean(value: str) -> str:
    return re.sub(r'\s+', ' ', value or '').strip(' .:-')


def _contract_tails(contract: str) -> list[str]:
    """合同号后四位数列：CT-100/200/300 → ['100', '200', '300']；长合同号取末四位。"""
    if not contract:
        return []
    tails: list[str] = []
    for token in re.split(r'[/,\s]+', contract):
        digits = re.sub(r'\D', '', token)
        if not digits:
            continue
        tail = digits[-4:]
        if tail not in tails:
            tails.append(tail)
    return tails


def _explicit_terminal(origin_text: str) -> str:
    """Prefer the named loading facility over remarks, terminal codes and inferred ports."""
    line = _first_group(origin_text, _TERMINAL)
    # PDF text can concatenate the Chinese terminal, English port name and ETA.
    if name := re.match(r'([\u4e00-\u9fffA-Za-z0-9·（）() -]{1,40}?码头)', line):
        return name[1]
    value = re.split(r'(?:^|\s+)(?:ETA|ETD|Vessel|Voyage|船名|航次|订舱号)\b', line, maxsplit=1, flags=re.I)[0]
    if not has_value(value) or not re.search(r'[A-Za-z0-9\u4e00-\u9fff]', value) or re.search(r'[:：]', value):
        return ''
    return _TERMINAL_CODES.get(value.upper(), value[:40])


def _terminal(origin_text: str, port: str) -> str:
    upper = origin_text.upper()
    for code, name in _TERMINAL_CODES.items():
        if re.search(rf'\b{code}\b', upper):
            return name
    return f'{port}码头' if port else ''


def _year_hint(text: str, received_at: str) -> int:
    from datetime import date

    match = re.search(r'20\d{2}', received_at or '')
    if match:
        return int(match.group(0))
    match = re.search(r'\b(20\d{2})\b', text or '')
    return int(match.group(1)) if match else date.today().year


def _trace(rule_id: str, result: dict) -> dict:
    return {'rule_id': rule_id, 'result': result}
