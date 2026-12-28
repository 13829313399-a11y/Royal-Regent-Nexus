"""Read-only schedule layouts for the ledger. A summary is never an extra order."""
from dataclasses import dataclass
from io import BytesIO
import re
from unicodedata import normalize
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
import openpyxl
from openpyxl.cell import WriteOnlyCell

from .customer_order_buzzbee import _decrypt_schedule, schedule_max_mb
from .order_workbook_bounds import worksheet_value_width


def limit_mb(factory, customer):
    return schedule_max_mb(factory, customer, default=45)


def _xls(content):
    """Keep the BIFF cell types, displayed identifiers, visibility and original row numbers."""
    import xlrd

    book = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True,
                              ragged_rows=True)
    output = openpyxl.Workbook(write_only=True)
    try:
        if book.nsheets > 150:
            raise HTTPException(400, "排期工作表过多，请拆分上传")
        for index in range(book.nsheets):
            sheet = book.sheet_by_index(index)
            if sheet.visibility:
                continue
            target = output.create_sheet(sheet.name)
            for r in range(sheet.nrows):
                row = []
                for cell in sheet.row(r):
                    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        row.append(None)
                        continue
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = xlrd.error_text_from_code.get(value, '#VALUE!')
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
                        if re.fullmatch('0{2,}', fmt) and float(value).is_integer():
                            value = str(int(value)).zfill(len(fmt))
                    dest = WriteOnlyCell(target, value)
                    if cell.ctype == xlrd.XL_CELL_TEXT:
                        dest.data_type = 's'
                    background = book.xf_list[cell.xf_index].background
                    if background.fill_pattern == 1:
                        rgb = book.colour_map.get(background.pattern_colour_index)
                        if rgb:
                            dest.fill = openpyxl.styles.PatternFill(patternType='solid', fgColor='%02X%02X%02X' % rgb)
                    row.append(dest)
                target.append(row)
            book.unload_sheet(index)
        stream = BytesIO()
        output.save(stream)
        return stream.getvalue()
    finally:
        book.release_resources()


def _zuru_wps_sort_ranges(content, archive):
    """Normalize WPS whole-row sort metadata in memory. No cell data is rewritten."""
    replacements = {}
    for path in archive.namelist():
        if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', path):
            continue
        raw = archive.read(path)
        fixed, count = re.subn(rb'(<sortState\b[^>]*?\bref=")(\d+):(\d+)"', rb'\g<1>A\2:XFD\3"', raw)
        if count:
            replacements[path] = fixed
    if not replacements:
        return content
    stream = BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as result:
        for path in archive.namelist():
            result.writestr(path, replacements[path] if path in replacements else archive.read(path))
    return stream.getvalue()


def readable_book(content, factory, customer):
    limit = limit_mb(factory, customer)
    if not content or len(content) > limit * 1024**2:
        raise HTTPException(400, f"排期为空或超过 {limit} MB 限制")
    try:
        if not content.startswith(b'PK'):
            import xlrd
            try:
                content = _xls(content)
            except xlrd.XLRDError:
                content, _ = _decrypt_schedule(content)
                if not content.startswith(b'PK'):
                    content = _xls(content)
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if (len(entries) > 5000 or len(entries) != len(set(archive.namelist()))
                    or sum(i.file_size for i in entries) > 150 * 1024**2):
                raise HTTPException(400, "排期解压后过大或文件包异常，请整理后上传")
            if customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
                return _zuru_wps_sort_ranges(content, archive)
        return content
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "无法读取排期，请核对 Excel 文件和已配置的打开密码") from exc


def key(value):
    return re.sub(r'[\s.:#（）()]+', '', normalize('NFKC', str(value or '')).casefold())


def aliases(**names):
    return {key(label): field for field, group in names.items() for label in group.split('|')}


COMMON = aliases(
    received_date="客出单日期|接单日期|来单日期|入单日期|出单日期|来单期|接单期",
    order_type="订单类型", production_no="生产单号|放产单号",
    contract_no="Contract No.|合同号|合同编号|正单合同号|主合同号|合同|S/C NO",
    reference_no="SO#/Reference|SO号|Reference|SO/Reference No.|SO",
    po_no="P/O#:|PO|PO号|客户PO|客PO号|PO.NO|第三方客户 PO NO#|订单号|客PO NO.",
    customer_name="客名|客户|客户名称|客名/国家|客名/國家|第三方客户名称",
    product_no="产品编号|產品編號|产品货号|货号|ITEM NO.|ITEM#(货号)",
    product_name_zh="产品中文名称|产品名称|產品名稱|货名|名称|中文名",
    product_name_en="产品英文名称|英文名称|英文品名",
    quantity="數量|数量|PO数量|订单数量|PO数量(pcs)|PO数量(只)|数量（蛋）",
    units_per_carton="装箱|装箱数|外箱装箱数|外装箱|外箱总装箱数|外箱装箱数量(pcs)|外箱装箱数量(只)",
    carton_count="箱数|总箱数", standard="国家标准|规格", manual="说明书", label="贴纸",
    customer_label="外箱贴纸", carton_mark="箱唛", fabric_label="布标规格|布标格",
    packaging="包装", date_code="日期码", inspection_date="验货日期|验货期|客验货期|计划验货期|ZURU验货日期",
    requested_ship_date="客要求走货期|客户要求走货期|交期|交货期|走货期|出货期|走货期FCD|PO走货期|PO走货期CRD|CRD|Shipment|ZURU订单走货日期|客PO期",
    note="备注|備註", country="国家|走货国家|走货国家/规格", barcode="条码",
    printing_requirement="印刷要求", contact="联系人|跟单", caixing_mix_no="mix编号",
    unit_price_hkd="单价HK|单价HK$|单价HKD|单价港币|单价/港币|原单价港币|订单单价HKD|PO单价HK$",
    unit_price_usd="单价USD|单价US$|单价US|订单单价USD|单价美金|单价/美金|原单价美金",
    unit_price_cny="订单单价RMB|单价RMB", amount_usd="总金额USD|金额USD|货价总金额US$|总货价美金|总货价/美金|订单金额USD",
    amount_hkd="金额HK|总金额HK|总价港币|总价HK$|货价总金额HK$|总金额HK$|金额HK$|金额HKD|总金额HKD|总货价港币|总货价/港币|订单金额HKD",
    status_label="订单状态|走货状态|走货情况", split_source="拆单来源", end_customer_po="客PO",
)
IDENTIFIERS = {'reference_no', 'contract_no', 'po_no'}
CORE = {'quantity', 'product_no'}
# Explicit source tabs and distinguishing headers. Similar filenames or the
# presence of an ITEM column in a material/price list never select a profile.
@dataclass(frozen=True)
class Profile:
    tabs: str
    required: str
    extra: dict
    multiple: bool = False
    fixed: object = None


FACTORY_A = Profile(r'360客排期表', '正单合同号|产品货号|PO数量', {})
FACTORY_C = {
    'index': Profile('生产排期|建文客排期表', '合同（采购单，MA）|订单数量',
                     aliases(contract_no='合同（采购单，MA）')),
    'jazwares': Profile(r'生产排期(?:\(2\))?', '客PO号|小货号|订单数量', aliases(product_no='小货号', shipping_so='SO')),
    'maxx': Profile('排期|maxx放产表', '客PO号|大货号|订单数量', aliases(product_no='大货号')),
    'strottman': Profile(r'\d{4}正单|strottman放产表', 'PO/NO|大货号|订单数量',
                         aliases(contract_no='PO/NO', product_no='大货号')),
    'jp': Profile('总表', '合同号|放产单号|货号|交货期', {}),
}
DENG = {
    'casdon': Profile(r'\d{4}年未验货订单|casdon排货表-总', '合同号|客PO|货号|PO走货期', aliases(po_no='客PO')),
    'jakks': Profile(r'(?:\d{2,4}-?)?jakks排货表.*', '合同号|客户PO|货号|PO走货期', {}),
    'simba': Profile(r'\d{4}年排货表', '合同号|客户PO|货号|PO走货期', aliases(shipping_so='SO号')),
    'goliath': Profile(r'排货表\d{4}年', '合同号|客户PO|货号|PO走货期CRD', {}),
    'spin': Profile(r'\d{4}年未验货订单', '合同号|货号/SI|PO走货期',
                    aliases(product_no='货号/SI', po_no='客PO')),
}
XING = {
    'maxx': Profile('kfc公仔接单表|接单表', 'P.O.NO.|ITEM NO.|每款总数量',
                    aliases(reference_no='P.O.NO.', contract_no='S.C.NO.', quantity='每款总数量')),
    'shushupapa': Profile('接单表', '采购订单NO.|ITEM NO.|华兴产品数量',
                          aliases(reference_no='采购订单NO.', quantity='华兴产品数量')),
    'barter': Profile('iteam表|item表', '正单合同号S/C NO|产品货号', aliases(contract_no='正单合同号S/C NO')),
    'edu': Profile('iteam表|item表', '华兴PO|客人PO|产品编号',
                   aliases(reference_no='华兴PO', po_no='客人PO', production_no='SO.NO')),
    'dickie': Profile(r'.*itea?m表', '主合同号|Reference|PO.NO', {}, True),
    '360': Profile('iteam表|item表', '360生产单号|360合同号|PO数量',
                   aliases(reference_no='360生产单号', contract_no='360合同号', po_no='WM PO号', source_po='PO号')),
    'yinhui': Profile('iteam表|item表', 'SO|银辉合同号|PO数量', aliases(po_no='银辉合同号')),
    'disney': Profile('item表|iteam表', 'PO号|產品編號|PO数量|走货期', {}),
    'seasons': Profile(r'.*item表?', 'O/C NO|PO.NO|產品編號',
                       aliases(reference_no='O/C NO', production_no='预备单号（OQF NO）'), True),
    'caixing': Profile('item表', 'S/C NO|PO.NO', {}),
    'buzzbee': Profile(r'(?:子弹枪|水枪|套装|公仔)?item表', '预备单号（OQF NO）|PO.NO|客人PO',
                       aliases(contract_no='PO.NO', po_no='客人PO', product_name_zh='中文名称',
                               product_name_en='产品名称', production_no='预备单号（OQF NO）',
                               system_status='系统', line_q='行验', customer_q='客验'), True),
}


def zuru_profiles():
    from .customer_order_zuru_native import ALIASES
    mapping = {key(label): ('received_date' if field == 'source_order_date' else field)
               for field, labels in ALIASES.items() for label in labels}
    mapping.update(aliases(po_no='小PO号', system_product_no='系统货号', shipping_so='SO'))
    return [Profile(r'.+', signature, mapping, True) for signature in (
        'PO号|货号|接单期', '正单合同号|产品货号|CRD', 'ZURU PO NO#|SKU|CRD')]


EXCLUDE = re.compile(r'隐藏|模板|模版|备份|副本|参考|样本|示例|价格表|货价表|历史|归档|作废|说明|汇总|统计|已完成|已完货|完成订单|包材|(?:^|[^a-z])ma(?:$|[^a-z])|取消|已走货|已出货|已验货|已打票|已开票|贴纸|库存|半成品|备料|车缝ma|包装ma|待核对|待补资料|^原始|^原表')
B_HEADERS = {key(label) for label in ('子货号', '包装版本（原表）', '验货状态', '走货状态', '取消单余数', '来源工作表', '原表行号')}
CRITICAL = CORE | IDENTIFIERS | {'requested_ship_date', 'received_date'}


def profiles(factory, customer):
    if (factory, customer) == ('huakang-d', 'zuru'):
        from .zuru_workshops import PLAN_HEADERS
        plan = {key(label): ('received_date' if field == 'source_order_date' else field)
                for field, label in PLAN_HEADERS.items()}
        return [Profile('正单', 'PO/NO|大货号|订单数量|截数期|明细/行号', plan, True), *zuru_profiles()]
    if customer == 'zuru' and factory in {'huaxing', 'huakang-a'}:
        return zuru_profiles()
    if factory == 'huakang-a':
        if customer == '360':
            return [FACTORY_A]
        if customer in {'headstart', 'green-toys'}:
            from .huakang_a_order_legacy.green_toys_headstart import _LAYOUTS
            spec = _LAYOUTS[customer]
            return [Profile(re.escape(key(spec.sheet_names[0])), '', {}, fixed=spec)]
    if factory == 'huakang-d' and customer == 'disney':
        return [XING['disney']]
    if factory in {'huakang-c', 'huakang-d'}:
        if customer == 'seasons':
            return [XING['seasons'], Profile('手掌|吊鬼|衣服|面具', '客单号|小货号|订单数量',
                            aliases(reference_no='客单号', product_no='小货号', shipping_so='SO'), True)]
        result = [FACTORY_C[customer]] if customer in FACTORY_C else []
        if customer == 'index':
            result.append(Profile('生产排期|建文客排期表', '客PO号|小货号|订单数量', aliases(product_no='小货号', shipping_so='SO')))
        if customer == 'strottman':
            result.append(Profile('strottman放产表', '放产日期|放产单号|合同号|货号|数量|货期',
                                  aliases(requested_ship_date='货期', release_date='放产日期')))
        if customer in {'index', 'strottman'}:
            result.append(Profile('建文客排期表', FACTORY_A.required, {}))
        return result
    if factory == 'huadeng' and customer == 'casdon':
        return [DENG[customer], Profile('casdon排货表-总', '合同号|客户PO|货号|PO走货期', {})]
    if factory == 'huadeng' and customer == 'spin':
        return [DENG[customer], Profile(r'\d{4}年未验货订单', '合同号|客PO|货号|外箱|PO走货期',
                                       aliases(po_no='客PO', units_per_carton='外箱'))]
    options = XING if factory == 'huaxing' else DENG if factory == 'huadeng' else {}
    return [options[customer]] if customer in options else []


@dataclass
class Layout:
    title: str
    role: str
    header: int
    headers: list
    fields: list
    rows: int
    native: bool
    group: str = ''


def _groups(customer, profile, labels, fields):
    # One known ZURU format has two product blocks, each with its own USD columns.
    block = list(map(key, ('货号', '名称', 'PO数量(只)', '内箱装箱数量(只)', '外箱装箱数量(只)', '总箱数')))
    price = list(map(key, ('(公仔)单价USD', '(公仔)金额USD', '(浴巾)单价USD', '(浴巾)金额USD')))
    if (customer == 'zuru' and profile and labels[6:12] == labels[12:18] == block
            and labels[26:30] == price):
        for name, start, offset in [('公仔', 12, 26), ('浴巾', 6, 28)]:
            group = fields.copy()
            group[start:start + 6] = [None] * 6
            group[offset:offset + 2] = ['unit_price_usd', 'amount_usd']
            yield name, group
    else:
        yield '', fields


def _fixed_fields(spec, n, labels, fields):
    # Green Toys / HeadStart already define exact offsets in their PO writer.
    if n != spec.header_row:
        return []
    mapping = {spec.po_column: ('po_no', 'po|p/o|订单|单号'), spec.item_column: ('product_no', '货号|item|产品编号'),
               spec.quantity_column: ('quantity', '数量|qty|quantity')}
    if labels[spec.po_column - 1] == key('正单合同号'):
        mapping[spec.po_column] = ('contract_no', '正单合同号')
    for index, (field, pattern) in mapping.items():
        if not re.search(pattern, labels[index - 1]):
            return []
        fields[index - 1] = field
    return fields


def layouts(book, factory, customer, row_limit):
    if '台账来源' in book.sheetnames and factory:
        scope = next(book['台账来源'].iter_rows(max_row=1, max_col=3, values_only=True), ())
        if scope and scope[0] == '河源统一排期 · 订单台账' and scope[1:] != (factory, customer):
            raise HTTPException(400, '请按同一厂区、单个客户筛选导出台账后再上传')
    converted = False
    if '映射说明' in book.sheetnames:
        origin = next(book['映射说明'].iter_rows(max_row=1, max_col=3, values_only=True), ())
        converted = bool(origin and origin[0] == '河源统一排期 · 转换来源')
        if converted and factory and origin[1:] != (factory, customer):
            raise HTTPException(400, '该统一表由其他厂区或客户的原排期转换，请核对厂区和客户')
    options = profiles(factory, customer)
    unified, native, ignored = [], [], []
    unresolved, native_errors = [], []
    for sheet in book:
        name = re.sub(r'\s+', '', sheet.title).casefold()
        if name.startswith('原始_华康b') and factory and factory != 'huakang-b':
            raise HTTPException(400, '该原件含华康 B 多客户总表，请切换至华康 B 预览')
        pending = (factory, customer, name) == ('huaxing', 'buzzbee', 'item待补资料')
        if sheet.sheet_state != 'visible' or (EXCLUDE.search(name) and not pending):
            if re.search('itea?m', name):
                ignored.append(sheet.title)
            continue
        role = {'正单评审表': 'review', '正單評審表': 'review', '订单评审表': 'review',
                '接单表': 'order', '接單表': 'order', '订单接收表': 'order'}.get(name)
        item = bool(re.search('itea?m', name))
        specs = [s for s in options if re.fullmatch(s.tabs, name)]
        if not (role or item or specs):
            continue
        max_cols = 256 if specs else 200
        # Probe just the top rows first. In WPS the last styled column is often XFD.
        matched = False
        for n, cells in enumerate(sheet.iter_rows(max_row=20, max_col=max_cols, values_only=True), 1):
            labels = [key(c) for c in cells]
            if factory and factory != 'huakang-b' and B_HEADERS.issubset(labels):
                raise HTTPException(400, '该原件含华康 B 多客户总表，请切换至华康 B 预览')
            base = [COMMON.get(v) for v in labels]
            standard = (role or item) and CORE.issubset(base) and {'po_no', 'reference_no'}.issubset(base) and (
                key('SO#/Reference') in labels or key('SO号') in labels or key('合同号') in labels)
            profile = None
            if not standard:
                for spec in specs:
                    if spec.required and not all(key(v) in labels for v in spec.required.split('|')):
                        continue
                    fields = [spec.extra.get(v, COMMON.get(v)) for v in labels]
                    if spec.fixed:
                        fields = _fixed_fields(spec.fixed, n, labels, fields)
                    if CORE.issubset(fields) and IDENTIFIERS.intersection(fields):
                        profile, base = spec, fields
                        break
                if not profile:
                    continue
            try:
                height, width = worksheet_value_width(book, sheet, row_limit, 16384 if customer == "zuru" and profile else max_cols,
                    f"{sheet.title} 超过迁入范围限制，请整理后重试", values_only_bounds=True)
            except HTTPException as exc:
                if profile:
                    native_errors.append((sheet.title, exc.detail))
                    matched = True
                    break
                raise HTTPException(400, exc.detail) from exc
            if width > max_cols:
                ignored.append(f'{sheet.title} 第 {max_cols} 列以后的附加列')
            width = min(width, max_cols)
            if standard and item and not role:
                if converted and any(labels.count(k) != 1 for k in ('原表待核对原因', '来源工作表', '原表行号')):
                    raise HTTPException(400, '转换表的来源或待核对列缺失或重复，请重新导出完整统一表')
                if not converted and ('原表待核对原因' in labels or {'来源工作表', '原表行号', '来源产品组'}.issubset(labels)):
                    raise HTTPException(400, '转换表的映射说明缺失或已修改，请重新导出完整统一表')
            if converted and standard:
                extra = aliases(conversion_hold='原表待核对原因', history_group='来源产品组',
                                source_product_no='原始产品型号', system_product_no='系统货号')
                base = [extra.get(v, field) for v, field in zip(labels, base)]
            if not profile and base.count('date_code') > 1 and base[20] == 'date_code':
                # The unified template reserves U for the order date code.
                for j, field in enumerate(base):
                    if field == 'date_code' and j != 20:
                        base[j] = None
            for group, fields in _groups(customer, profile, labels, base):
                if any(fields.count(field) > 1 for field in CRITICAL):
                    message = f"{sheet.title} 第 {n} 行订单关键表头重复，请先核对"
                    if profile:
                        native_errors.append((sheet.title, message))
                        break
                    raise HTTPException(400, message)
                plan = Layout(sheet.title, 'item' if profile else role or 'item', n,
                              [str(v or '').strip() for v in cells[:width]], fields[:width],
                              height, bool(profile), group)
                (native if profile else unified).append(plan)
            matched = True
            break
        if not matched and (item or (customer == 'zuru' and specs and not role)):
            unresolved.append(sheet.title)
            ignored.append(sheet.title)
    if any(s.role == 'item' for s in unified):
        ignored.extend(title for title, _ in native_errors)
        ignored.extend(s.title for s in native)
        return unified, ignored
    if native_errors:
        raise HTTPException(400, native_errors[0][1])
    if native:
        if customer == 'zuru':
            detail = [s for s in native if '接单表' not in s.title and '总排期' not in s.title]
            if detail:
                ignored.extend(s.title for s in native if s not in detail)
                native = detail
            elif unresolved:
                raise HTTPException(400, '仅识别到 ZURU 总表，未能确认明细页：' + '、'.join(unresolved))
        if len(native) > 1 and not any(s.multiple for s in options):
            raise HTTPException(400, "匹配到多个客户排期明细页，请核对正式工作表后上传")
        return native, ignored
    raise HTTPException(400, "未找到匹配的河源统一 ITEM 明细或该客户已配置的专用排期，请核对厂区、客户和表头")
