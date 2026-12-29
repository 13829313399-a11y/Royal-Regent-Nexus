"""Explicit historical cutover; deliberately independent of all PO mapping engines."""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import openpyxl
from fastapi import HTTPException
from sqlalchemy import select

from app.models.customer_order_ledger import OrderLedgerLine as Line, OrderLedgerIdentity as Identity
from app.models.customer_order_ledger import OrderLedgerSource as Source, OrderLedgerLineSource as LineSource
from app.services import customer_order_ledger as ledger
from app.services import customer_order_regional as regional
from app.services.huakang_a_order_legacy import unified_schedule as huakang_a
from app.services.auth import now_text
from app.services.customer_order_history_layout import layouts, limit_mb, readable_book
from app.services.customer_order_top_area import year_cancellation
from app.services.huaxing_order_legacy.edu_schedule import full_edu_item

MAX_ROWS = 20000
MARKERS = {
    "取消": "cancelled", "取消单": "cancelled", "已取消": "cancelled", "取消订单": "cancelled",
    "已走货订单": "shipped", "已走货": "shipped", "已出货": "shipped", "已出货订单": "shipped",
    "已验货（走货另行确认）": "unknown", "已走货订单（待另行确认）": "unknown",
    "已验货(走货另行确认)": "unknown", "已走货订单(待另行确认)": "unknown",
    "已验货未走货": "unshipped", "已验货未走货订单": "unshipped",
    "状态待核对": "unknown", "未走货订单": "unshipped", "未走货": "unshipped", "在排订单": "unshipped",
    "备料单": "stock", "备料": "stock", "预备单": "unshipped",
    # Date-based placement is not evidence of a shipment or an opening shipped balance.
    "已完成（按验货日期）": "unshipped",
}


def text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def key(value):
    return re.sub(r"\s+", "", text(value)).replace("：", ":").casefold()


def cell_text(cell, cached):
    value = cached.value if cell.data_type == "f" else cell.value
    result = text(value)
    # Preserve numeric identifiers explicitly displayed with leading zeroes.
    if isinstance(value, (int, float)) and re.fullmatch(r"0+", cell.number_format or ""):
        result = result.zfill(len(cell.number_format))
    return result


def _source_item_comments(workbook, sheet):
    """Read explicit old-export SKU evidence while keeping worksheet rows streamed."""
    from openpyxl.packaging.relationship import get_dependents, get_rels_path
    from openpyxl.comments.comment_sheet import CommentSheet
    from openpyxl.xml.functions import fromstring
    archive = workbook._archive
    rels_path = get_rels_path(sheet._worksheet_path)
    if rels_path not in archive.namelist():
        return {}
    comments = {}
    for relation in get_dependents(archive, rels_path):
        if relation.Type.endswith('/comments') and relation.TargetMode != 'External':
            parsed = CommentSheet.from_tree(fromstring(archive.read(relation.Target)))
            for coordinate, comment in parsed.comments:
                if comment.text.startswith('原始产品型号：'):
                    comments[coordinate] = comment.text.split('：',1)[1].strip()
    return comments


def validate_filename(filename):
    if Path(filename).suffix.lower() not in {'.xlsx', '.xlsm', '.xls'} or Path(filename).name.startswith(('._', '~$')):
        raise HTTPException(400, '请选择 Excel 排期原件（.xlsx、.xlsm 或 .xls）')


PRICE_FIELDS = ('unit_price_hkd', 'unit_price_usd', 'unit_price_cny', 'amount_hkd', 'amount_usd')
STOCK = {'ma', 'mo', 'mo/ma', 'ma单', 'mo单', '板单', '样板单', '备料单', '备料', '库存', '已入系统', '欠mo', 'po订单'}
PLACEHOLDERS = {'-', '/', 'n/a', 'tba', 'tbd', '待定'}


def _day(raw, epoch):
    if re.fullmatch(r'\d{5}(?:\.0+)?', raw):
        parsed = openpyxl.utils.datetime.from_excel(int(float(raw)), epoch)
        if not isinstance(parsed, datetime):
            raise ValueError('日期序号无效')
        return parsed.date().isoformat()
    value = raw.replace('/', '-').replace('年', '-').replace('月', '-').replace('日', '')
    if re.fullmatch(r'\d{4}-\d{1,2}-\d{1,2}', value):
        return datetime.strptime(value, '%Y-%m-%d').date().isoformat()
    return datetime.fromisoformat(value).date().isoformat()


def _maxx_dates(data, issues, epoch):
    received = data.get('received_date', '')
    if re.fullmatch(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}正单', received):
        data['received_date'] = received[:-2]
    shipment = data.get('requested_ship_date', '')
    parts = shipment.splitlines()
    if len(parts) < 2 or not all(re.fullmatch(r'第[一二三四五六七八九十\d]+水[：:]\s*\d{4}/\d{1,2}/\d{1,2}', v)
                                 for v in parts):
        return
    try:
        days = [_day(re.split('[：:]', v)[1].strip(), epoch) for v in parts]
        if days != sorted(set(days)) or (received and _day(data['received_date'], epoch) > days[0]):
            return
    except ValueError:
        return
    data['note'] = '\n'.join(filter(None, (data.get('note'), shipment)))
    data['requested_ship_date'] = ''
    issues.append('原表分批出货，按总量保留一行，请核对各批交期和数量')


def _maxx_summary_rows(summaries, warnings):
    # Only for an empty ITEM sheet. Do not infer extra orders from an unmatched summary.
    result = []
    for (role, identity), matches in summaries.items():
        if role != 'order':
            continue
        reviews = summaries.get(('review', identity), [])
        if len(matches) != 1 or len(reviews) != 1:
            continue
        order, review = matches[0], reviews[0]
        data = order['data']
        if (any(s['invalid'] or s['status_conflict'] or s['section'] not in ('unknown', 'unshipped')
                for s in (order, review)) or data != review['data']
                or not all(data.get(k) for k in ('po_no', 'contract_no', 'received_date', 'requested_ship_date'))
                or key(data.get('customer_name')) != 'maxx' or key(data.get('order_type')) in STOCK
                or key(data['reference_no']) in STOCK or data.get('conversion_hold')
                or '模拟' in data.get('note', '') or data['reference_no'] == 'SO-HY-260801'
                or max(map(len, identity)) > 255):
            continue
        try:
            qty = ledger.decimal_text(ledger.number(data.get('quantity')))
        except HTTPException:
            continue
        sheet, n = order['sheet'], order['row']
        source = f"{sheet}第 {n} 行、{review['sheet']}第 {review['row']} 行"
        data = dict(data, quantity=qty, lineage={f: source for f in data if data[f]},
                    history_fields=order['original'])
        result.append(dict(id=ledger.digest([sheet, n]), sheet=sheet, row=n, section='unknown',
                           layout='heyuan', data=data, existing=False, blocked=False,
                           issues=[f'ITEM 无明细，{source}一致，请确认正式订单和走货状态'],
                           **{k: data[k] for k in ('reference_no', 'product_no', 'quantity',
                                                   'requested_ship_date', 'customer_name')}))
    if summaries:
        warnings.append(f'ITEM 无订单，接单表与正单评审表唯一一致的明细共 {len(result)} 行，其他汇总请回原表核对。')
    return result


def _dates(data, issues, epoch):
    invalid = False
    for field, label in [('received_date', '接单日期'), ('requested_ship_date', '交期'), ('inspection_date', '验货日期')]:
        value = data.get(field, '')
        if not value:
            if field == 'requested_ship_date':
                issues.append('交期为空，发送前请补齐')
            continue
        try:
            data[field] = _day(value, epoch)
        except ValueError:
            issues.append(f'{label}不是明确日期，请在原表核对')
            if field == 'requested_ship_date':
                invalid = True
            data[field] = ''
    if data.get('requested_ship_date') and data.get('received_date') and data['requested_ship_date'] < data['received_date']:
        issues.append('交期早于接单日期，请核对原表年份和日期')
        invalid = True
    return invalid


def _order_key(data):
    return (data['reference_no'].casefold(), data['product_no'].casefold())


def _cross_check(row, matches, role):
    data, issues = row['data'], row['issues']
    title = '正单评审表' if role == 'review' else '接单表'
    if len(matches) != 1:
        if role == 'review':
            issues.append('正单评审表存在多个同号同货号行，请核对交付批次' if matches else '正单评审表未找到唯一对应行，请核对订单范围')
        return
    match = matches[0]
    other = match['data']
    location = f"{match['sheet']}第 {match['row']} 行"
    if role == 'review':
        data['history_review'] = {k: match[k] for k in ('sheet', 'row', 'section')}
        data['history_review']['quantity'] = other.get('quantity', '')
    if match['status_conflict'] or (match['section'] != row['section'] and (
            'unknown' not in {match['section'], row['section']} or match['section'] in {'shipped', 'cancelled', 'stock'})):
        issues.append(f'{location}与 ITEM 分区或状态不一致，请核对状态和期初走货')
        row['blocked'] = True
    try:
        if ledger.number(other.get('quantity')) != ledger.number(row['quantity']):
            row['blocked'] = True
            issues.append(f'{title}与 ITEM 数量不一致，须先在原表核对')
    except HTTPException:
        issues.append(f'{title}数量无法核对，请核对原表')
        return
    if (data.get('end_customer_po') and other.get('po_no') == data.get('contract_no')
            and other.get('contract_no') == data.get('contract_no')):
        other = {**other, 'po_no': data.get('po_no')}
    differences = [label for k, label in (('contract_no', '合同'), ('po_no', '客 PO'), ('customer_name', '客名'),
                       ('units_per_carton', '装箱'), ('received_date', '接单日期'), ('requested_ship_date', '交期'))
                       if key(data.get(k)) and key(other.get(k)) and key(data[k]) != key(other[k])]
    if differences:
        issues.append(f"{location}与 ITEM 的{'、'.join(differences)}不一致，未引用汇总价格")
        if any(k in differences for k in ('合同', '客 PO', '接单日期', '交期')):
            row['blocked'] = True
        return
    if role == 'order' and not row['blocked'] and not match['invalid']:
        if any(data.get(field) and other.get(field) and Decimal(data[field]) != Decimal(other[field])
               for field in PRICE_FIELDS[:3]):
            row['blocked'] = True
            issues.append(f'{location}与 ITEM 单价不一致，请核对原表')
            return
        for field in PRICE_FIELDS:
            if not data.get(field) and other.get(field):
                data[field] = other[field]
                data['lineage'][field] = location


def _identity_fields(data, factory, customer, native):
    for field in ('po_no', 'contract_no', 'reference_no', 'product_no'):
        if key(data.get(field)) in PLACEHOLDERS:
            data[field] = ''
    if native and customer == 'maxx' and factory == 'huaxing':
        data['po_no'] = data.get('reference_no', '')
    if native and customer == 'yinhui':
        data['po_no'] = re.sub(r'^PO\s*', '', data.get('po_no', ''), flags=re.I)
        data['reference_no'] = re.sub(r'^SO\s*', '', data.get('reference_no', ''), flags=re.I)
    if native and customer == 'seasons' and not data.get('reference_no'):
        data['reference_no'] = data.get('production_no', '')
    if native and customer == 'zuru':
        contract, sku = data.get('contract_no', ''), data.get('reference_no', '')
        if factory in ('huakang-a', 'huakang-d'):
            from .zuru_workshops import contract_line
            from .zuru_samples import schedule_number
            data['contract_no'] = contract = contract_line(contract, sku)
            if schedule_number(contract) and not data.get('order_type'):
                data.update(order_type='样板单', document_kind='sample')
        data['source_sku'] = sku
        if contract and sku.isdigit() and len(sku) < 5:
            data['reference_no'] = f'{contract}-{sku}'
        elif not contract or not re.fullmatch(re.escape(contract) + r'-\d+', sku):
            data['reference_no'] = contract
    contract, reference, po = (data.get(k, '') for k in ('contract_no', 'reference_no', 'po_no'))
    if native and factory == 'huakang-a' and customer == '360':
        reference = contract
    elif huakang_a.enabled(factory, customer):
        reference = huakang_a.history_reference(customer, contract, reference, po)
    elif regional.enabled(factory, customer):
        reference = regional.history_reference(factory, customer, contract, reference, po)
    elif not reference:
        reference = (contract or po) if native else (po or contract)
    data['reference_no'] = reference


def _is_reservation(cells, fields):
    from .huaxing_order_legacy.edu_grouped_export import _green
    return all(f in fields and cells[fields.index(f)].value is not None and _green(cells[fields.index(f)])
               for f in ('reference_no', 'product_no', 'quantity'))


def _native_reserve(factory, customer, data, fields, raw):
    """Read explicit material labels before reference_no falls back to the QF number."""
    if (factory, customer) == ('huaxing', 'seasons'):
        if (fields.count('production_no') == fields.count('reference_no') == fields.count('po_no') == 1
                and not any(key(v) and key(v) not in PLACEHOLDERS for k, v in zip(fields, raw)
                            if k in ('reference_no', 'po_no', 'contract_no'))
                and re.fullmatch(r'QF\d+(?:-\d+)?', data.get('production_no', ''), re.I)):
            return 'QF预备单'
    if (factory, customer) == ('huadeng', 'simba'):
        if any(re.match(r'^(?:新产品|样板)?MO单(?:$|[，,。；;：:\s])', v, re.I)
               for k, v in zip(fields, raw) if k == 'material_note'):
            return 'MO单'
    return ''


def _empty_carton_divisor(fields, cells, caches, n):
    # A bare K/L formula on a Yinhui ITEM can have a missing pack size.
    # Never suppress a literal error, a bad quantity or a cross-row formula.
    return (tuple(fields[10:13]) == ('quantity', 'units_per_carton', 'carton_count')
            and cells[11].value is None and cells[12].data_type == 'f'
            and cells[12].value == f'=K{n}/L{n}'
            and caches[12].data_type == 'e' and caches[12].value == '#DIV/0!')


def row_limit_for(customer):
    return 50000 if customer == 'zuru' else MAX_ROWS


def parse_workbook(content: bytes, *, factory='', customer='', recover_edu_items=False, include_layout=False, export_info=None):
    plain = readable_book(content, factory, customer)
    row_limit = row_limit_for(customer)
    try:
        formulas = openpyxl.load_workbook(BytesIO(plain), read_only=True, data_only=False, keep_links=False)
        values = openpyxl.load_workbook(BytesIO(plain), read_only=True, data_only=True, keep_links=False)
    except Exception as exc:
        raise HTTPException(400, '无法读取排期，请核对 Excel 工作簿') from exc
    rows, warnings = [], []
    summaries = defaultdict(list)
    try:
        plans, ignored = layouts(formulas, factory, customer, row_limit)
        from .customer_order_history_links import ExportLinks
        links = ExportLinks(formulas, plans, customer) if factory and customer else None
        if export_info is not None:
            from . import customer_order_huaxing_unified as huaxing
            custom_reader = huaxing.enabled(factory, customer)
            item_tabs = huaxing.item_sheets(formulas, customer) if custom_reader else ['ITEM表']
            # read_unified_history uses column A boundaries for both of these sheets.
            required_markers = set() if custom_reader else {'ITEM表', '接单表'}
            export_info.update(plans=plans, sheets=formulas.sheetnames, plain=plain, item_tabs=item_tabs,
                               missing_markers=required_markers)
        if ignored:
            warnings.append('未作为订单明细读取的工作表：' + '、'.join(ignored))
        for plan in plans:
            sheet = formulas[plan.title]
            headers, fields = plan.headers, plan.fields
            counts = Counter(f for f in fields if f)
            source_items = _source_item_comments(formulas, sheet) if recover_edu_items or customer == 'edu' else {}
            # The unscoped materials consumer historically reads new demand
            # from unpartitioned ITEM sheets. Ledger imports require confirmation.
            section = 'unknown' if factory or customer else 'unshipped'
            found_markers = False
            before_marker = []
            bounds = dict(min_row=plan.header + 1, max_row=plan.rows, max_col=len(fields))
            pairs = zip(sheet.iter_rows(**bounds), values[plan.title].iter_rows(**bounds))
            for r, (cells, caches) in enumerate(pairs, plan.header + 1):
                raw = [cell_text(c, v) for c, v in zip(cells, caches)]
                resolved = links.fill(plan.title, r, cells, caches, raw, text) if links else set()
                data = {f: raw[i] for i, f in enumerate(fields) if f and counts[f] == 1}
                if export_info is not None and raw and raw[0] == '取消单' and cells[0].data_type != 'f':
                    export_info['missing_markers'].discard(plan.title)
                # Several WPS versions keep the section marker in B or C.
                marker = next((i for i, v in enumerate(raw[:3]) if key(v) in MARKERS), None)
                banner = MARKERS[key(raw[marker])] if marker is not None else None
                if (factory, customer) == ('huadeng', 'simba') and not plan.native and cells[0].data_type != 'f':
                    if year_cancellation(raw[0]):
                        marker, banner = 0, 'cancelled'
                    elif re.fullmatch(r'\d{2,4}年\d{1,2}月\d{1,2}日后已扣完的MO单', raw[0], re.I):
                        marker, banner = 0, 'stock'
                if customer == 'buzzbee' and re.fullmatch('已走货(?:子弹枪|水枪|套装|公仔)', key(raw[0])):
                    marker, banner = 0, 'shipped'
                if banner and not any(raw[i] for i, f in enumerate(fields) if i != marker and f in
                                      ('reference_no', 'po_no', 'product_no', 'contract_no', 'quantity')):
                    if (export_info is not None and (factory, customer) == ('huadeng', 'simba')
                            and not plan.native and marker == 0 and year_cancellation(raw[0])
                            and cells[0].data_type != 'f' and not any(c.value not in (None, '')
                                for i, c in enumerate(cells) if fields[i] in
                                ('reference_no', 'po_no', 'product_no', 'contract_no', 'quantity'))):
                        export_info['missing_markers'].discard(plan.title)
                    # 接单表 often keeps all accepted orders, shipped or not,
                    # above its cancellation divider. Only explicit statuses
                    # in this summary can contradict the ITEM shipment section.
                    if (not found_markers and banner in {'cancelled', 'shipped', 'unshipped'}
                            and not plan.native and plan.role != 'order'):
                        for entry in before_marker:
                            entry['section'] = 'unshipped'
                    section = banner
                    found_markers = True
                    continue
                if plan.group and not data.get('product_no') and not data.get('quantity'):
                    continue
                if not data.get('conversion_hold') and not any(data.get(f) for f in ('reference_no', 'po_no', 'contract_no', 'product_no')):
                    # A preformatted formula-only tail is not an order. Keep rows with
                    # actual quantity and uncalculated identity formulas for review.
                    if not (data.get('quantity') and any(c.data_type == 'f' and fields[i] in
                            ('reference_no', 'po_no', 'contract_no', 'product_no') for i, c in enumerate(cells))):
                        continue
                if key(data.get('product_no')) in {'产品编号', '產品編號', '合计', '小计', '货号'}:
                    continue
                if key(data.get('quantity')) in {'qty', 'quantity'} and key(data.get('contract_no')) == 'purchaseorderno':
                    continue
                if data.get('order_type') in {'混装组头', '正单汇总'}:
                    continue
                if (plan.native and (factory, customer) == ('huakang-d', 'seasons')
                        and not any(data.get(k) for k in ('product_no', 'quantity', 'reference_no', 'po_no'))
                        and data.get('production_no') == '黄色=新接放产订单'
                        and data.get('contract_no') == '红色=未放产订单'):
                    continue
                reserve = _native_reserve(factory, customer, data, fields, raw) if plan.native else ''
                if source_items and data.get('product_no'):
                    source_item = source_items.get(cells[fields.index('product_no')].coordinate)
                    if source_item and full_edu_item(data['product_no'], source_item) != data['product_no']:
                        data['source_product_no'] = source_item
                _identity_fields(data, factory, customer, plan.native)
                issues = []
                if reserve:
                    data['order_type'] = data.get('order_type') or reserve
                    if data.get('material_note'):
                        data['note'] = '\n'.join(filter(None, (data.get('note'), data['material_note'])))
                empty_pack = ((factory, customer, plan.role) == ('huaxing', 'yinhui', 'item')
                              and not plan.native and _empty_carton_divisor(fields, cells, caches, r))
                if empty_pack:
                    data['carton_count'] = ''
                    issues.append('装箱数为空，箱数公式除零，箱数留空待补。原值保留在原表明细')
                if (factory, customer) == ('huaxing', 'maxx'):
                    _maxx_dates(data, issues, formulas.epoch)
                blocked = _dates(data, issues, formulas.epoch) or empty_pack
                if plan.title == 'ITEM待补资料' and customer == 'buzzbee':
                    issues.append('货号分类待补，保留订单明细，不自动扣库存')
                    data['note'] = '；'.join(filter(None, (data.get('note'), '货号分类待补，未扣库存')))
                for field in PRICE_FIELDS:
                    if counts[field] > 1:
                        prices = {raw[i] for i, name in enumerate(fields) if name == field and raw[i]}
                        if len(prices) > 1:
                            issues.append('同币种单价或金额列重复且数值不同，请核对原表')
                            blocked = True
                        elif prices:
                            data[field] = next(iter(prices))
                    price = data.get(field)
                    if not price:
                        continue
                    try:
                        value = Decimal(price)
                        if not value.is_finite() or value < 0:
                            raise InvalidOperation
                    except InvalidOperation:
                        data[field] = ''
                        issues.append('单价或金额无法核实，保留原值待核对')
                missing_cache = [headers[i] for i, c in enumerate(cells)
                                 if i not in resolved and c.data_type == 'f' and caches[i].value is None and headers[i] and fields[i]]
                if any(c.data_type == 'f' and caches[i].value is None and headers[i] and not fields[i]
                       for i, c in enumerate(cells)):
                    issues.append('附加列有未计算的公式，保留原文件供核对')
                errors = any(c.data_type == 'e' or v.data_type == 'e'
                             for i, (c, v) in enumerate(zip(cells, caches)) if not (empty_pack and i == 12))
                explicit = {MARKERS[key(raw[i])] for i, field in enumerate(fields)
                            if field in {'status_label', 'order_type'} and key(raw[i]) in MARKERS}
                status = next(iter(explicit)) if len(explicit) == 1 else None
                conflict = len(explicit) > 1 or (status is not None and found_markers and section != status)
                if plan.role != 'item':
                    if data['reference_no'] and data.get('product_no'):
                        summary = dict(data=data, row=r, section=status or section, status_conflict=conflict,
                                       sheet=plan.title, invalid=bool(missing_cache or errors or blocked))
                        if not status and not found_markers:
                            before_marker.append(summary)
                        if (factory, customer, plan.role) == ('huaxing', 'maxx', 'order'):
                            summary['original'] = [{'column': c.column_letter, 'header': headers[i], 'value': raw[i]}
                                                   for i, c in enumerate(cells) if headers[i] and raw[i]]
                        summaries[plan.role, _order_key(data)].append(summary)
                    continue
                if data.get('conversion_hold'):
                    issues.append('原排期仍需核对，不能直接迁入：' + data['conversion_hold'][:500])
                    blocked = True
                reservation = customer == 'edu' and _is_reservation(cells, fields)
                order_type = key(data.get('order_type'))
                sample = False
                if customer == 'zuru' and factory in ('huakang-a', 'huakang-d') and order_type == '样板单':
                    from .zuru_samples import schedule_number
                    sample = bool(schedule_number(data.get('contract_no')))
                stock = bool(reserve) or reservation or (order_type in STOCK and not sample) or key(data['reference_no']) in STOCK
                if (factory, customer) == ('huaxing', 'seasons'):
                    stock |= key(data.get('order_type')) in {'qf预备单', '预备单'}
                if (factory, customer) == ('huaxing', '360') and key(data.get('note')) == '备料单':
                    stock = True
                if plan.native and customer == 'buzzbee':
                    stock |= any(key(data.get(k)) in STOCK for k in ('system_status', 'line_q', 'customer_q'))
                if plan.native and customer == 'strottman' and key(plan.title) == 'strottman放产表':
                    issues.append('放产通知可能包含代工、打单记录，请核对正单排期，不能按放产数量直接入账')
                    blocked = True
                if stock or section == 'stock':
                    issues.append('备料、库存或分组行，不作为正式订单迁入')
                    blocked = True
                if '模拟' in data.get('note', '') or data['reference_no'] == 'SO-HY-260801':
                    issues.append('模拟/示例行，不迁入')
                    blocked = True
                if not data['reference_no'] or not data.get('product_no'):
                    issues.append('缺少订单参考号或产品编号，可能是库存/分组行')
                    blocked = True
                if any(len(data.get(f, '')) > 255 for f in ('reference_no', 'product_no')):
                    issues.append('订单编号过长，请核对')
                    blocked = True
                if (plan.native and (factory, customer) == ('huakang-c', 'maxx')
                        and data.get('quantity') == '0' and data.get('production_no')
                        and fields.count('quantity') == 1 and cells[fields.index('quantity')].data_type == 'f'
                        and re.fullmatch(r'=([1-9]\d*)-\1', str(cells[fields.index('quantity')].value))):
                    issues.append('放产单原表已全额扣至零，保留记录，不恢复订单数量或推定走货')
                    blocked = True
                elif (stock or section == 'stock') and data.get('quantity') == '0':
                    issues.append('备料余额为零，保留原行')
                else:
                    try:
                        data['quantity'] = ledger.decimal_text(ledger.number(data.get('quantity')))
                    except HTTPException:
                        issues.append('数量缺失、非正数或精度异常，请在原表核对')
                        blocked = True
                if missing_cache:
                    issues.append('公式缺少已计算值，请用 Excel 重算并保存：' + '、'.join(missing_cache[:8]))
                    blocked = True
                if errors:
                    issues.append('存在 Excel 错误值，请先核对原表')
                    blocked = True
                if status == 'stock':
                    blocked = True
                    issues.append('原表状态为备料，不能作为正式订单迁入')
                if conflict:
                    issues.append('原表分区和订单状态不一致，请核对')
                    blocked = True
                if stock:
                    status = 'stock'
                if customer == 'casdon' and data.get('end_customer_po'):
                    source_po = data['end_customer_po']
                    if key(source_po) not in PLACEHOLDERS:
                        old = data.get('po_no')
                        if old and old != data.get('contract_no') and key(old) != key(source_po):
                            issues.append('P/O 与客 PO 列不同，请核对实际客 PO')
                            blocked = True
                        else:
                            data['po_no'] = source_po
                source = f'历史排期 · {plan.title} · 第 {r} 行'
                data['lineage'] = {f: source for f in data if data[f]}
                data['history_fields'] = [{'column': c.column_letter, 'header': headers[i], 'value': raw[i]}
                                          for i, c in enumerate(cells) if headers[i] and raw[i]]
                position = [plan.title, r]
                if plan.group:
                    data['history_group'] = plan.group
                    position.append(plan.group)
                rows.append({'id': ledger.digest(position), 'sheet': plan.title, 'row': r,
                             'section': status or section, 'layout': 'native' if plan.native else 'heyuan',
                             **{f: data.get(f, '') for f in ('reference_no', 'product_no', 'quantity', 'requested_ship_date', 'customer_name')},
                             'data': data, 'issues': issues, 'blocked': blocked, 'existing': False})
                if not status and not found_markers:
                    before_marker.append(rows[-1])
                if len(rows) > row_limit:
                    raise HTTPException(400, f'明细超过 {row_limit} 行，请分批上传')
            if plan.role == 'item' and not found_markers:
                warnings.append(f'{plan.title} 未找到明确的取消/已走货分区，状态须逐单核对')
        roles = {s.role for s in plans}
        for row in rows:
            if not row['product_no'] or not row['reference_no']:
                continue
            for role in ('review', 'order'):
                if role in roles:
                    _cross_check(row, summaries[role, _order_key(row['data'])], role)
        if (not rows and not ignored and (factory, customer) == ('huaxing', 'maxx')
                and 'item' in roles and not any(key(t) == 'kfc公仔接单表' for t in formulas.sheetnames)):
            rows = _maxx_summary_rows(summaries, warnings)
            if export_info is not None:
                export_info['empty_item'] = True
        if not rows:
            warnings.append('已识别表头，未发现订单明细，请核对原表。')
        warnings.insert(0, '请核对订单状态和期初已走货量。确认迁入不会生成出货单或自动向下游发送。')
        result = rows, list(dict.fromkeys(warnings))
        if include_layout:
            return (*result, 'native' if plans[0].native else 'heyuan')
        return result
    finally:
        formulas.close()
        values.close()


def _explicit_line(factory, customer, contract, reference):
    if not contract:
        return False
    prefix = re.escape(contract)
    if (factory, customer) == ('huaxing', '360'):
        return bool(re.fullmatch(r'rl-' + prefix + r'-\d+-\d+', reference))
    return bool(customer == 'zuru' and re.fullmatch(prefix + r'-\d+', reference))


def _collides(factory, customer, reference, contract, po, other):
    other_ref, other_contract, other_po = other
    if contract and other_contract and contract != other_contract and po == other_po and reference != other_ref:
        return False
    if (contract == other_contract and reference != other_ref and _explicit_line(factory, customer, contract, reference)
            and _explicit_line(factory, customer, contract, other_ref)):
        return False
    return True


def preview(db, content, filename, factory, customer, customer_name, *, workbook=None, customer_names=None):
    validate_filename(filename)
    rows, warnings, *layout = workbook if workbook is not None else parse_workbook(
        content, factory=factory, customer=customer, include_layout=True)
    validate_rows(rows, factory, customer, customer_names, db=db)
    return {"layout": layout[0] if layout else (rows[0]['layout'] if rows else None), "factory_id": factory, "customer_code": customer, "customer_name": customer_name,
            "file_name": filename, "fingerprint": ledger.digest(["history-v2", factory, customer, ledger.sha256(content).hexdigest()]),
            "rows": rows, "warnings": warnings,
            "summary": {"total": len(rows), "blocked": sum(r["blocked"] for r in rows), "existing": sum(r["existing"] for r in rows)}}


def _existing_rows(db, factory, customer):
    existing = set(db.scalars(select(Identity.identity_key).where(
        Identity.factory_id == factory, Identity.customer_code == customer)))
    stored = defaultdict(set)
    current = {}
    columns = [Line.identity_key, Line.reference_no, Line.product_no, Line.data['contract_no'].as_string(),
               Line.data['po_no'].as_string(), Line.quantity, Line.data['requested_ship_date'].as_string()]
    if customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
        from .zuru_workshops import legacy_reference
        columns.extend([Line.data['source_sku'].as_string(), Line.data['history_migration']['sheet'].as_string()])
    for identity, reference, product, contract, po, quantity, requested, *migration in db.execute(
            select(*columns).where(Line.factory_id == factory, Line.customer_code == customer)):
        existing.add(identity)
        if migration and migration[1]:
            legacy = legacy_reference(contract, reference, migration[0])
            if legacy:
                existing.add(ledger.identity_for(dict(reference_no=legacy, product_no=product), customer))
        current[identity] = (contract, po, ledger.decimal_text(quantity) if quantity else '', requested)
        for value in (reference, contract, po):
            if value:
                stored[key(product), key(value)].add((key(reference), key(contract), key(po)))
    return existing, stored, current


def validate_rows(rows, factory, customer, customer_names, *, db=None):
    """Use the same in-file checks for conversion, with ledger matching only for previews."""
    identities = defaultdict(list)
    aliases = defaultdict(dict)
    names = {key(label): code for code, label in (customer_names or {}).items()}
    names.update({key(code): code for code in (customer_names or {})})
    if customer_names:
        names['spinmaster'] = 'spin'
    existing, stored, current = _existing_rows(db, factory, customer) if db is not None else (set(), {}, {})
    if (factory, customer) == ('huaxing', 'maxx'):
        from .customer_order_maxx_scope import conflicts
        orders = [row for row in rows if row['section'] != 'stock']
        for row, reason in zip(orders, conflicts([r['data'] for r in orders], db)):
            if reason:
                row['blocked'] = True
                row['issues'].append(reason)
    plan_lines = set()
    sample_refs = defaultdict(set)
    if customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
        from .zuru_samples import explicit_reference, schedule_number
        for (sku, field), records in stored.items():
            for ref, contract, _po in records:
                number = schedule_number(contract)
                if number and field == contract:
                    sample_refs[sku, number].add(explicit_reference(contract, ref))
    if (factory, customer) == ('huakang-d', 'zuru'):
        from .zuru_workshops import plan_identity, short_plan_sku
        for (sku, _), records in stored.items():
            for ref, contract, _po in records:
                link = plan_identity(ref, contract, sku)
                if link:
                    plan_lines.add(link)
    versions = defaultdict(set)
    if (factory, customer) == ('huaxing', 'seasons'):
        for (sku, ref), records in stored.items():
            match = re.fullmatch(r'([a-z]+\d+)(?:-\d{1,2}|混装)', sku)
            if match:
                versions[match[1], ref].update(records)
    for row in rows:
        data = row['data']
        if customer == 'zuru' and factory in ('huakang-a', 'huakang-d'):
            from .zuru_workshops import other_workshop
            other = other_workshop(factory, row['product_no'], row['sheet'])
            if other:
                row['blocked'] = True
                row['issues'].append(f'该货号属于华康{other}，请在对应车间核对')
        name = names.get(key(row.get('customer_name')))
        if customer_names and name and name != customer:
            row['blocked'] = True
            row['issues'].append('原表客名对应其他已配置客户，请核对所选客户')
        product, reference = key(row['product_no']), key(row['reference_no'])
        contract, po = key(data.get('contract_no')), key(data.get('po_no'))
        if customer not in {'edu', 'caixing'} and product and (contract or po or reference) and row['section'] != 'stock':
            for field in {contract, po, reference} - {''}:
                aliases[product, field].setdefault((reference, contract, po), []).append(row)
        try:
            identity = ledger.identity_for(row["data"], customer)
            row["identity"] = identity
            identities[identity].append(row)
            if db is None:
                continue
            matched = ledger.resolve_existing_line(db, factory, customer, row["data"], identity) if customer == "edu" else None
            if (matched is not None if customer == "edu" else identity in existing):
                row["existing"] = True
                prior = current.get(identity)
                if prior and any(key(v) and key(data.get(k)) and key(v) != key(data[k])
                                 for v, k in zip(prior, ('contract_no', 'po_no', 'quantity', 'requested_ship_date'))):
                    row['changed'] = True
                    row['issues'].append('已有订单的合同、客 PO、数量或交期有变化，请核对改单')
                row["issues"].append("台账已有此订单，保留原记录。如需补齐 PO 请使用关联已有订单")
            elif (sample_refs and (old_refs := sample_refs.get((product, schedule_number(contract))))
                  and ('' in old_refs or not explicit_reference(contract, reference)
                       or explicit_reference(contract, reference) in old_refs)):
                row['existing'] = True
                row['issues'].append('台账已有同样板单号和完整货号的历史记录，保留原订单，请核对手工分行。')
            elif (plan_lines and row['sheet'] == '正单' and short_plan_sku(product)
                  and plan_identity(reference, contract, product) in plan_lines):
                row['existing'] = True
                row['issues'].append('台账已有相同 PO 行号及大货号，保留完整货号和原订单，请核对排期差异')
            elif (factory, customer) == ('huaxing', 'seasons') and data.get('order_type') == '正式PO':
                # The signed SKU stays in the ledger. A QF schedule can carry
                # its version suffix. Protect the signed line on a re-upload.
                base = re.sub(r'(?<=[0-9])(?:-\d{1,2}|混装)$', '', product)
                candidates = (stored if base != product else versions).get((base, reference), ())
                if (re.fullmatch('[a-z]+[0-9]+', base) and contract and po
                        and (reference, contract, po) in candidates):
                    row['existing'] = True
                    row['issues'].append('台账已有同合同、SO 和客 PO 的关联货号，请核对排期版本，保留原订单')
            elif (factory, customer) == ('huadeng', 'spin') and contract and '/' in reference:
                prefix = reference.split('/')[0]
                alternate = prefix if product == reference else reference if product == prefix else ''
                if alternate and (reference, contract, po) in stored.get((alternate, reference), ()):
                    row['existing'] = True
                    row['issues'].append('台账已有相同合同明细与完整 SO 的货号，保留原订单')
            if not row['existing'] and customer not in {'edu', 'caixing'}:
                related = set()
                for field in ('contract_no', 'po_no', 'reference_no'):
                    value = key(data.get(field))
                    if value:
                        related.update(stored.get((product, value), ()))
                if customer == 'jakks':
                    related.update(stored.get((product, reference.rsplit('-', 1)[0]), ()))
                if any(_collides(factory, customer, reference, contract, po, other) for other in related):
                    row['blocked'] = True
                    row['issues'].append('台账有同货号且合同、客 PO 或旧 SO 相同的记录，请核对后关联，避免重复入账')
        except HTTPException as exc:
            row["blocked"] = True
            row["issues"].append(exc.detail)
    for group in aliases.values():
        if len(group) < 2:
            continue
        # An explicit line under a common contract is not a duplicate.
        # Count by contract and reference without comparing every pair.
        by_contract = defaultdict(list)
        ref_counts, po_counts = Counter(), Counter()
        for ref, contract, po in group:
            by_contract[contract].append(ref)
            ref_counts[ref] += 1
            po_counts[po] += 1
        split = {contract for contract, refs in by_contract.items()
                 if len(set(refs)) == len(refs) and all(_explicit_line(factory, customer, contract, r) for r in refs)}
        for (ref, contract, po), entries in group.items():
            # Cross-contract aliases are safe only for a single common PO
            # with independent, nonempty contracts and distinct references.
            ambiguous = len(by_contract[contract]) > 1 and contract not in split
            if not ambiguous and len(by_contract) > 1:
                ambiguous = (not contract or '' in by_contract or ref_counts[ref] > 1
                             or po_counts[po] < len(group))
            if ambiguous:
                for item in entries:
                    if not item.get('alias_conflict'):
                        item['alias_conflict'] = True
                        item['blocked'] = True
                        item['issues'].append('同一货号和合同或客 PO 对应多个参考号，请核对订单行号后再迁入')
    for group in identities.values():
        if len(group) > 1:
            for row in group:
                row["blocked"] = True
                row["issues"].append("文件中同订单、同货号重复，可能有多批交付；请先整理，不能直接相加或覆盖")


def opening_number(value):
    if str(value).strip() in {"0", "0.0", "0.00", "0.000", "0.0000"}:
        return Decimal(0)
    return ledger.number(value)


def confirm(db, *, parsed, content, selections, fingerprint, cutoff_date, reason, actor):
    if parsed.get('preview_only'):
        raise HTTPException(400, '此排期仅供核对，不能确认入账')
    if fingerprint != parsed["fingerprint"]:
        raise HTTPException(409, "文件或厂区/客户已改变，请重新预览")
    if cutoff_date > datetime.now(ZoneInfo("Asia/Shanghai")).date():
        raise HTTPException(400, "历史期初截止日期不能晚于今天")
    rows = {r["id"]: r for r in parsed["rows"]}
    if len({s.id for s in selections}) != len(selections):
        raise HTTPException(400, "迁入明细不能重复选择")
    factory, customer = parsed["factory_id"], parsed["customer_code"]
    if (factory, customer) == ('huaxing', 'maxx'):
        from .customer_order_maxx_scope import check_posting
        check_posting(db, [rows[s.id]['data'] for s in selections if s.id in rows])
    file_hash = ledger.sha256(content).hexdigest()
    source = db.scalar(select(Source).where(Source.factory_id == factory, Source.customer_code == customer, Source.sha256 == file_hash, Source.kind == "schedule"))
    if source is None:
        source = Source(id=ledger.uid(), factory_id=factory, customer_code=customer, sha256=file_hash,
                        file_name=parsed["file_name"].replace("\\", "/").split("/")[-1][:255], kind="schedule", content=content)
        db.add(source)
        db.flush()
    created, existing_count, lines = 0, 0, []
    for selection in selections:
        row = rows.get(selection.id)
        if row is None or row["blocked"]:
            raise HTTPException(400, "所选明细不存在或仍有阻断异常，请重新核对")
        qty, opening = ledger.number(row["quantity"]), opening_number(selection.opening_shipped_quantity)
        if opening > qty:
            raise HTTPException(400, f"{row['reference_no']} 期初走货不能超过订单总量")
        record_key = ledger.digest([file_hash, row["id"], cutoff_date.isoformat(), selection.status, ledger.decimal_text(opening)])
        line = ledger.resolve_existing_line(db, factory, customer, row["data"], row["identity"])
        if line:
            if line.data.get("history_migration", {}).get("record_key") != record_key:
                raise HTTPException(409, f"{row['reference_no']} 已存在，历史迁入不能覆盖已有订单")
            if customer == "edu" and db.get(Identity, (factory, customer, row["identity"])) is None:
                db.add(Identity(factory_id=factory, customer_code=customer, identity_key=row["identity"], line_id=line.id))
            existing_count += 1
            lines.append(line)
            continue
        if row['existing']:
            raise HTTPException(409, '已有订单发生变化，请重新预览')
        baseline = {"record_key": record_key, "source_id": source.id, "sheet": row["sheet"], "row": row["row"],
                    "section": row["section"], "cutoff_date": cutoff_date.isoformat(), "opening_shipped_quantity": ledger.decimal_text(opening),
                    "original_opening_shipped_quantity": ledger.decimal_text(opening), "confirmed_status": selection.status,
                    "reason": reason, "actor": actor, "confirmed_at": now_text()}
        data = deepcopy(row["data"])
        data.update(source_kind="schedule", history_migration=baseline)
        line = Line(id=ledger.uid(), factory_id=factory, customer_code=customer, customer_name=parsed["customer_name"],
                    identity_key=row["identity"], reference_no=row["reference_no"], product_no=row["product_no"], quantity=qty,
                    shipped_quantity=opening, status=selection.status, version=1, revision=1, data=data, created_at=now_text(), updated_at=now_text())
        db.add(line)
        db.flush()
        db.add(Identity(factory_id=factory, customer_code=customer, identity_key=row["identity"], line_id=line.id))
        db.add(LineSource(line_id=line.id, source_id=source.id))
        ledger.record_version(db, line, "历史排期迁入：" + reason, actor)
        created += 1
        lines.append(line)
    db.flush()
    return {"items": [ledger.line_out(db, line) for line in lines], "created_count": created, "existing_count": existing_count}


def correct_opening(db, line, body, actor):
    baseline = deepcopy(line.data.get("history_migration"))
    if not baseline:
        raise HTTPException(400, "此订单没有历史期初记录")
    ledger.lock_line(db, line, body.expected_revision)
    old, new = opening_number(baseline["opening_shipped_quantity"]), opening_number(body.opening_shipped_quantity)
    total = line.shipped_quantity - old + new
    if line.quantity is None or total > line.quantity or total < 0:
        raise HTTPException(400, "更正后的期初加后续走货不能超过订单总量")
    baseline.update(opening_shipped_quantity=ledger.decimal_text(new), correction_reason=body.reason, corrected_by=actor, corrected_at=now_text())
    line.data = {**line.data, "history_migration": baseline}
    line.shipped_quantity = total
    line.version += 1
    ledger.record_version(db, line, "历史期初更正：" + body.reason, actor)
    ledger.publish(db, line, ledger._existing_recipients(db, line), actor, "历史期初更正：" + body.reason)
    db.flush()
