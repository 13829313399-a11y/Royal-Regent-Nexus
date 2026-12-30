"""ZURU original weekly references → copy-ready new orders; never edit a source book."""

from app.services.customer_order_ai import reviewed as ai_reviewed
from copy import copy
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZipFile, ZIP_STORED, ZipInfo

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter

from . import zuru_samples, zuru_workshops as workshops
from .order_workbook_compat import unreadable_workbook
from .zuru_workshops import family
from .zuru_original import SourceBook, key, text, iso_date, xml_bytes, NS, XML

MAX_FILES = 10
MAX_FILE_BYTES = 35 * 1024**2
MAX_BYTES = 100 * 1024**2  # aggregate references; each XLSX remains bounded
BUNDLE_MARKER = 'zuru-references-v1.json'
SCHEMA = 'zuru-original-summary-v1'
SUMMARY = [
    ('source_order_date', '接单期'), ('customer_name', '第三方客户名称'), ('country', '走货国家'),
    ('contract_no', 'PO号'), ('po_no', '客PO'), ('reference_no', 'SKU'),
    ('product_no', '货号#'), ('product_name_zh', '中文名'), ('quantity', 'PO数量(pcs)'),
    ('inner_pack', '内箱装箱数量(pcs)'), ('units_per_carton', '外箱装箱数量(pcs)'),
    ('carton_count', '总箱数'), ('requested_ship_date', 'ZURU订单走货日期'),
    ('inspection_date', 'ZURU验货日期'), ('source_notes', '备注'), ('merchandiser', 'ZURU跟单员'),
    ('unit_price_usd', '单价USD'), ('amount_usd', '金额USD'),
]
ALIASES = {
    'source_order_date': ['香港接单日期', '来单日期', '接单期'],
    'customer_name': ['第三方客户名称', '客户名称'],
    'country': ['走货国家', '走货国家/规格'],
    'contract_no': ['ZURU PO NO#', '正单合同号', 'PO号'],
    'po_no': ['第三方客户 PO NO#', '客PO', '客户PO号'],
    'reference_no': ['SKU', '序号'], 'product_no': ['ITEM#(货号)', 'ITEM#', '产品货号', '货号#', '货号'],
    'product_name_zh': ['货品名称', '产品名称', '中文名', '货号名称'],
    'quantity': ['PO数量(只)', 'PO数量', 'PO数量(pcs)'],
    'inner_pack': ['内箱装箱数量(只)', '内箱装箱数量(pcs)', '内箱装箱数'],
    'units_per_carton': ['外箱装箱数量(只)', '外箱装箱数量(pcs)', '外箱装箱数'],
    'carton_count': ['总箱数'], 'requested_ship_date': ['CRD', 'ZURU订单走货日期'],
    'inspection_date': ['计划验货期', '验货日期', 'ZURU验货日期'],
    'source_notes': ['备注'], 'merchandiser': ['ZURU跟单组员', 'ZURU 跟单'],
    'unit_price_usd': ['单价USD'], 'amount_usd': ['金额USD'],
}
NUMBERS = {'quantity', 'inner_pack', 'units_per_carton', 'carton_count', 'unit_price_usd', 'amount_usd'}
DATES = {'source_order_date', 'requested_ship_date', 'inspection_date'}


def pack_references(files):
    if not 1 <= len(files) <= MAX_FILES or sum(len(b) for _, b in files) > MAX_BYTES:
        raise ValueError('ZURU 参照排期最多10份，合计不超过100MB')
    if any(not b or not n.lower().endswith('.xlsx') for n, b in files):
        raise ValueError('ZURU 参照排期必须是非空 XLSX 文件')
    if any(len(b) > MAX_FILE_BYTES for _, b in files):
        raise ValueError('每份 ZURU 参照排期不能超过35MB')
    if len(files) == 1:
        return files[0]
    output = BytesIO()
    entries = []
    with ZipFile(output, 'w', compression=ZIP_STORED) as archive:
        for i, (name, content) in enumerate(files):
            path = f'reference-{i:02d}.xlsx'
            archive.writestr(ZipInfo(path, (1980, 1, 1, 0, 0, 0)), content)
            entries.append({'path': path, 'name': name, 'sha256': sha256(content).hexdigest()})
        archive.writestr(ZipInfo(BUNDLE_MARKER, (1980, 1, 1, 0, 0, 0)),
                         json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    return 'ZURU多份参照排期.zip', output.getvalue()


def unpack_references(name, content):
    try:
        return _unpack_references(name, content)
    except BadZipFile as exc:
        raise ValueError(unreadable_workbook(name, content)) from exc


def _unpack_references(name, content):
    if len(content) > MAX_BYTES + 65536:
        raise ValueError('ZURU 参照排期合计超过100MB')
    with ZipFile(BytesIO(content)) as archive:
        if BUNDLE_MARKER not in archive.namelist():
            if not content or len(content) > MAX_FILE_BYTES:
                raise ValueError('每份 ZURU 参照排期必须非空且不能超过35MB')
            return [(name, content)]
        infos = archive.infolist()
        if len(infos) > MAX_FILES + 1 or len({i.filename for i in infos}) != len(infos) or any(i.flag_bits & 1 for i in infos):
            raise ValueError('ZURU 参照文件包无效')
        if sum(i.file_size for i in infos) > MAX_BYTES + 65536 or archive.getinfo(BUNDLE_MARKER).file_size > 32768:
            raise ValueError('ZURU 参照文件包过大')
        entries = json.loads(archive.read(BUNDLE_MARKER))
        if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FILES or len(infos) != len(entries) + 1:
            raise ValueError('ZURU 参照文件清单无效')
        files = []
        for i, entry in enumerate(entries):
            if entry.get('path') != f'reference-{i:02d}.xlsx' or not entry.get('name', '').lower().endswith('.xlsx'):
                raise ValueError('ZURU 参照文件路径无效')
            if not 0 < archive.getinfo(entry['path']).file_size <= MAX_FILE_BYTES:
                raise ValueError('每份 ZURU 参照排期必须非空且不能超过35MB')
            data = archive.read(entry['path'])
            if sha256(data).hexdigest() != entry['sha256']:
                raise ValueError('ZURU 参照文件校验失败')
            files.append((entry['name'], data))
        return files


async def read_uploads(customer, first, extra=(), *, factory_id=""):
    from fastapi import HTTPException
    from .customer_order_buzzbee import BUZZBEE_SCHEDULE_MAX_MB
    if extra and customer != 'zuru':
        raise HTTPException(400, '只有 ZURU 支持多份参照排期')
    buzzbee = (factory_id, customer) == ('huaxing', 'buzzbee')
    max_mb = BUZZBEE_SCHEDULE_MAX_MB if buzzbee else 35
    max_bytes = max_mb * 1024**2 if buzzbee else MAX_FILE_BYTES
    uploads = [first, *(extra or [])]
    if len(uploads) > MAX_FILES:
        raise HTTPException(400, 'ZURU 参照排期最多10份')
    files, total = [], 0
    for upload in uploads:
        name = (upload.filename or '').replace('\\', '/').rsplit('/', 1)[-1]
        if name.startswith(('~$', '._')):
            raise HTTPException(400, unreadable_workbook(name, b''))
        if not name.lower().endswith('.xlsx'):
            raise HTTPException(400, '客户排期只支持真实的 XLSX 文件')
        content = await upload.read(max_bytes + 1)
        total += len(content)
        if not content:
            raise HTTPException(400, f'{name}：客户排期为空，请重新选择文件')
        if len(content) > max_bytes:
            raise HTTPException(400, f'{name}：单份客户排期超过{max_mb}MB')
        if customer == 'zuru' and total > MAX_BYTES:
            raise HTTPException(400, 'ZURU 参照排期合计超过100MB，请缩小批次')
        files.append((name, content))
    return pack_references(files) if customer == 'zuru' else files[0]


def uses_original(name, content):
    files = unpack_references(name, content)
    if len(files) > 1:
        return True
    book = SourceBook(files[0][1], files[0][0])
    try:
        # Retain old immutable uniform imports/replays. New original weekly
        # schedules never go through the three-sheet validator.
        return not {'接单表', '正单评审表', 'ITEM表'} <= set(book.sheets)
    finally:
        book.close()


def _cancelled_record(values, fields):
    # Some WPS cancellation blocks drop their leading material column partway
    # through. Require an intact PO + PO-Line + full SKU-SPEC before shifting.
    if not {'reference_no', 'contract_no', 'product_no'} <= fields.keys():
        return None
    for delta in (0, -1):
        record = {name: values.get(get_column_letter(index), '') for name, column in fields.items()
                  if (index := column_index_from_string(column) + delta) > 0}
        if not {'reference_no', 'contract_no', 'product_no'} <= record.keys():
            continue
        contract = key(record['contract_no'])
        if (re.fullmatch(r'\d{8,14}', contract)
                and re.fullmatch(contract + r'-\d+', key(record['reference_no']))
                and re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9.]+)+', key(record['product_no']))):
            return record
    return None


def _plan_archive(book, sheet, fields):
    # Older headers survive above pasted rows. Only use the same book's 正单
    # columns when the actual row proves its own PO, line, major SKU and quantity.
    for number, values, _ in book.rows(sheet):
        record = {k: values.get(fields[k], '') for k in ('contract_no', 'reference_no', 'product_no', 'quantity')}
        record['contract_no'] = workshops.contract_line(record['contract_no'], record['reference_no'])
        if (workshops.plan_identity(record['reference_no'], record['contract_no'], record['product_no'])
                and workshops.positive_quantity(record['quantity'])):
            yield dict(record, sheet=sheet, source_row=number, plan=True,
                       cancelled='取消' in sheet, completed='已完成' in sheet)


def references(name, content, factory_id=''):
    files = unpack_references(name, content)
    layouts, history = [], []
    for file_index, (filename, data) in enumerate(files):
        book = SourceBook(data, filename)
        found = False
        try:
            plan_fields = None
            sheets = list(book.sheets)
            if factory_id == 'huakang-d':
                sheets.sort(key=lambda title: key(title) != '正单')
            for sheet in sheets:
                if plan_fields and re.fullmatch(r'(?:\d{4}年?)?(?:已完成|取消)(?:订单|单)?', key(sheet)):
                    history.extend(dict(r, file=filename) for r in _plan_archive(book, sheet, plan_fields))
                    continue
                header, fields, labels = 0, {}, {}
                records = []
                anchors = []
                plan = False
                cancelled = '取消' in sheet and factory_id in ('huakang-a', 'huakang-d', 'huadeng')
                for number, values, formulas in book.rows(sheet, ignore_empty_formula_tail=True):
                    if not header and number <= 20:
                        labels_by_name = {key(v): col for col, v in values.items()}
                        plan = factory_id == 'huakang-d' and {'PO/NO', '大货号', '订单数量', '截数期', '明细/行号'} <= labels_by_name.keys()
                        if plan:
                            mapping = {field: labels_by_name[label] for field, label in workshops.PLAN_HEADERS.items()
                                       if label in labels_by_name}
                        else:
                            mapping = {field: col for field, aliases in ALIASES.items() for col, v in values.items()
                                       if key(v) in {key(a) for a in aliases}}
                        if {'contract_no', 'product_no', 'quantity'} <= mapping.keys() and ('requested_ship_date' in mapping or 'reference_no' in mapping):
                            customer_column = mapping.get('customer_name')
                            contract_index = column_index_from_string(mapping['contract_no'])
                            if customer_column and column_index_from_string(customer_column) > contract_index:
                                # Some invoice sections repeat 客户名称 to the right
                                # of the order columns. Use the single matching
                                # primary header before the order contract.
                                primary = [col for col, value in values.items()
                                           if key(value) == key(values[customer_column])
                                           and column_index_from_string(col) < contract_index]
                                if len(primary) == 1:
                                    mapping['customer_name'] = primary[0]
                            header, fields = number, mapping
                            # WPS can leave a stray date at XFD1; only mapped
                            # headers beyond the supported range are a schema error.
                            labels = {column_index_from_string(c): v for c, v in values.items() if column_index_from_string(c) <= 256}
                            if any(column_index_from_string(c) > 256 for c in fields.values()):
                                raise ValueError(f'{filename}/{sheet}有效表头超过256列')
                        continue
                    if header and number > header:
                        record = {field: values.get(col, '') for field, col in fields.items()}
                        if factory_id in ('huakang-a', 'huakang-d'):
                            record['contract_no'] = workshops.contract_line(record['contract_no'], record.get('reference_no'))
                        if cancelled:
                            record = _cancelled_record(values, fields) or record
                        contract = key(record['contract_no'])
                        if not contract or not text(record['product_no']):
                            continue
                        numeric_po = re.fullmatch(r'\d{8,14}', contract)
                        sample = factory_id in ('huakang-a', 'huakang-d') and zuru_samples.schedule_number(contract)
                        if not numeric_po and not sample and factory_id != 'huakang-d':
                            continue
                        for field in DATES & record.keys():
                            if record[field]:
                                try:
                                    record[field] = iso_date(record[field], book.epoch)
                                except ValueError:
                                    pass
                        record.update(file=filename, sheet=sheet, source_row=number, plan=plan, cancelled=cancelled)
                        if numeric_po or sample:
                            record['completed'] = factory_id in ('huakang-a', 'huakang-d', 'huadeng') and '已完成' in sheet
                            records.append(record)
                            if numeric_po or workshops.manual_anchor(record):
                                anchors.append(record)
                        elif workshops.manual_anchor(record):
                            # D's existing manual orders affect row positions only.
                            anchors.append(record)
                if not header:
                    continue
                found = True
                history.extend(records)
                if plan:
                    if key(sheet) != '正单':
                        continue
                    plan_fields = fields
                if sheet in book.hidden_sheets or re.search(
                    r'已验货|^Sheet\d+$|备份|参考|副本|已完成|已走货|已出货|已完货|完成订单|已打票|已开票|取消|库存|贴纸|备料|半成品|包材|包装MA|车缝MA|(?:^|[^A-Z])MA(?:$|[^A-Z])',
                    sheet, re.I,
                ):
                    continue
                role = 'item' if re.search('ite[am]+m?|item', sheet, re.I) else 'orders'
                families = {family(r['product_no']) for r in records} - {''}
                if factory_id in ('huakang-a', 'huakang-d') or not records:
                    families.update(workshops.title_codes(sheet))
                if factory_id == 'huakang-d' and not plan and not families.intersection(workshops.FUGGLER):
                    continue
                if factory_id == 'huakang-a' and families.intersection(workshops.D) and not families.intersection(workshops.A):
                    continue
                widths = {}
                root = XML.fromstring(xml_bytes(book.archive, book.sheets[sheet]))
                for col in root.findall(f'{NS}cols/{NS}col'):
                    for c in range(max(1,int(col.get('min','1'))), min(max(labels),int(col.get('max','1'))) + 1):
                        widths[c] = min(80, max(5, float(col.get('width','16'))))
                layouts.append(dict(widths=widths, data_row=records[0]['source_row'] if records else header+1, file_index=file_index, name=filename, sheet=sheet, header=header,
                    fields=fields, labels=labels, role=role,
                    plan=plan, products={key(r['product_no']) for r in records},
                    families=sorted(families), records=anchors))
            if not found:
                raise ValueError(f'{filename}：未找到 ZURU 原排期的 PO、货号、数量及 CRD/SKU 表头')
        finally:
            book.close()
    return files, layouts, history


def warning(row, code, message, field='row'):
    row['issues'].append(dict(severity='warning', code=code, field=field, message=message,
                              can_skip=False, skip_key='', skip_label=''))


def resolve(rows, layouts, history, edited=(), *, factory_id=''):
    seen = set()
    samples = zuru_samples.history_matches(rows, history)
    for row in rows:
        row['issues'] = [i for i in row['issues'] if not i['code'].startswith('zuru_reference_')]
        row['_zuru_targets'] = []
        product = key(row['product_no'])
        if workshops.other_workshop(factory_id, product):
            raise ValueError(f'{product} 不属于当前厂区，请在对应车间导入。')
        base = row.get('_zuru_base_sku')
        major = workshops.major(product)
        # Keep design variants (10049-B) even when the PO's base SKU is 10049.
        row['_zuru_major'] = base if major == product and base and product.startswith(base + '-') else major
        candidates = [h for h in history if key(h['product_no']) == product or
                      (h['plan'] and workshops.short_plan_sku(h['product_no'])
                       and workshops.major(h['product_no']) == row['_zuru_major'])]
        fields = edited.get(row['id'], ()) if isinstance(edited, dict) else edited
        if 'product_name_zh' not in fields:
            names = {text(h.get('product_name_zh')) for h in candidates
                     if key(h['product_no']) == product and text(h.get('product_name_zh'))}
            if factory_id in ('huaxing', 'huadeng') and len(names) > 1:
                # WPS wraps the same Chinese packing qualifier differently on
                # the order and ITEM sheets. Keep actual variant text distinct.
                names = {re.sub(r'\s+(?=（)', '', name) for name in names}
            row['product_name_zh'] = next(iter(names)) if len(names) == 1 else ''
            if factory_id == 'huadeng' and row['product_name_zh']:
                row.setdefault('lineage', {})['product_name_zh'] = 'ZURU 周排期 · 完整货号唯一历史值'
        same = [h for h in candidates if key(h['contract_no']) == key(row['contract_no'])
                and h.get('reference_no') and key(h['reference_no']) == key(row['reference_no'])]
        sample = row.get('document_kind') == 'sample'
        if sample:
            same = samples.get(row['id'], [])
            row['_zuru_sample_sources'] = '、'.join(f"{h['sheet']} 第{h['source_row']}行" for h in same)
            if not same and row.get('_zuru_hold'):
                alternate = [h for h in history if key(h['contract_no']) == key(row['contract_no'])
                             and key(h.get('quantity')) == key(row.get('quantity'))]
                if len(alternate) == 1:
                    other = alternate[0]
                    row['_zuru_sample_sources'] = f"{other['sheet']} 第{other['source_row']}行，货号 {other['product_no']}（仅供核对）"
                    warning(row, 'zuru_reference_sku', '同样板单号及数量，货号不同，不自动关联。' + row['_zuru_sample_sources'])
            for h in same:
                if key(h['contract_no']) != key(row['contract_no']):
                    warning(row, 'zuru_reference_spelling',
                            f"{h['sheet']} 第{h['source_row']}行原单号 {h['contract_no']}，按完整货号和数量核对，保留原表写法。")
            if row.get('_zuru_match_hold'):
                warning(row, 'zuru_reference_review', row['_zuru_match_hold'] + '，本次不入账。')
        row['_zuru_cancelled'] = any(h['cancelled'] for h in same)
        if row['_zuru_cancelled']:
            source = next(h for h in same if h['cancelled'])
            warning(row, 'zuru_reference_cancelled',
                    f"{source['file']}/{source['sheet']} 第{source['source_row']}行有相同取消记录。仅供核对，本次不新增到账，不更改历史状态。")
        row['_zuru_completed'] = bool(same) and all(h.get('completed') for h in same)
        if row['_zuru_completed']:
            source = same[0]
            warning(row, 'zuru_reference_completed',
                    f"{source['file']}/{source['sheet']} 第{source['source_row']}行有相同已完成记录。仅供核对，本次不新增到账，不更改历史状态。")
        if not same and not sample and any(key(h['contract_no']) == key(row['contract_no']) for h in candidates):
            warning(row, 'zuru_reference_candidate', '历史同PO同货号但未找到相同原行号；本行仍列入新单，请核对是否分批或已手工录入。')
        identity = (key(row['contract_no']), key(row['reference_no']), key(row['product_no']))
        row['_zuru_existing'] = bool(same) or identity in seen
        if row['_zuru_existing']:
            message = ('原排期已有样板明细，列入“已有订单参考”，不重复生成。' if sample else
                       '排期或本批已有同 PO / 原行号 / 货号，列入“已有订单参考”，不重复列入可复制新单页。')
            warning(row, 'zuru_reference_existing', message)
            for old in same:
                differences = []
                for field, label in [('quantity', '数量'), ('requested_ship_date', '货期'), ('po_no', '客PO')]:
                    if sample and (key(old.get(field)) in ('/', '-') or not text(row.get(field))):
                        continue
                    if text(old.get(field)) and key(old[field]) != key(row.get(field)):
                        if sample and field == 'quantity':
                            row['_zuru_match_hold'] = f"原排期数量 {old[field]} 与样板单 {row[field]} 不一致，保留旧记录，不新增"
                            warning(row, 'zuru_reference_review', row['_zuru_match_hold'])
                        differences.append(f'{label}：原表 {old[field]} → 本单 {row.get(field) or "空白"}')
                if differences:
                    warning(row, 'zuru_reference_difference', f'{old["file"]}/{old["sheet"]}第{old["source_row"]}行存在差异：' + '；'.join(differences) + '。请在原表人工修改。')

        seen.add(identity)
        matches = workshops.select_targets(layouts, product, factory_id)
        if row.get('_zuru_hold') or row.get('_zuru_match_hold'):
            matches = []
        for role in ('orders', 'item'):
            targets = [l for l in matches if l['role'] == role]
            # Copies of the same layout in multiple reference books are one target.
            unique = {}
            for l in targets:
                signature = tuple(sorted(l['labels'].items()))
                if factory_id in ('huakang-a', 'huakang-d'):
                    signature = (l['sheet'], signature)
                if factory_id == 'huakang-d':
                    # Different versions can have identical columns but different row anchors.
                    signature = (l['file_index'], signature)
                unique.setdefault(signature, l)
            if len(unique) == 1:
                target = next(iter(unique.values()))
                row['_zuru_targets'].append((target['file_index'], target['sheet']))
                if factory_id == 'huakang-d' and not row['_zuru_existing']:
                    boundary, hint, _ = workshops.position(target, row)
                    if boundary is None:
                        warning(row, 'zuru_reference_position', f"{target['name']}/{target['sheet']} · {hint}")
            elif len(unique) > 1:
                warning(row, 'zuru_reference_ambiguous_' + role, '同系列匹配多个原排期位置；明细保留在新单汇总，请自行选择复制位置。')
        if not row['_zuru_targets'] and not (row.get('_zuru_hold') or row.get('_zuru_match_hold') or row['_zuru_existing']):
            warning(row, 'zuru_reference_unmapped', '参照排期未找到唯一对应产品页；明细保留在新单汇总。')
        price_field, price_label = ('unit_price_cny', '人民币单价') if row.get('_zuru_currency') == 'CNY' else ('unit_price_usd', '美元单价')
        for field, label in [('requested_ship_date', '走货期'), ('product_name_zh', '中文品名'), (price_field, price_label)]:
            if not row.get(field) and not (sample and field == price_field):
                warning(row, 'zuru_reference_missing_' + field, f'{label}暂无可靠来源，留空，可直接生成后补填。', field)
        from .customer_order_zuru import refresh_cartons
        refresh_cartons(row)
        row['target_template'] = 'ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1'
        row['item_sheet_name'] = '新单数据'
        row['customer_country'] = ' / '.join(filter(None, [row['customer_name'], row['country']]))
        row['status'] = 'warning' if row['issues'] else 'valid'
        row['status_label'] = '有提醒' if row['issues'] else '可生成'


@ai_reviewed
def preview(*, factory_id, received_date, po_files, schedule_file_name, schedule_content, _references=None, **kwargs):
    from .customer_order_zuru import create_rows, refresh_cny_notice
    from .customer_order_manual import decorate_manual_resolution_policy
    from .customer_order_unified import _combined_hash
    if factory_id not in workshops.TEMPLATES:
        raise ValueError('ZURU 不属于当前厂区')
    factory_label = {'huakang-a': '华康A', 'huakang-c': '华康C', 'huakang-d': '华康D', 'huaxing': '华兴', 'huadeng': '华登'}[factory_id]
    date.fromisoformat(received_date)
    _, layouts, history = _references or references(schedule_file_name, schedule_content, factory_id)
    rows, notes, input_template = create_rows(po_files, received_date, [], factory_id=factory_id)
    resolve(rows, layouts, history, factory_id=factory_id)
    names = [n for n, _ in po_files]
    hashes = [sha256(b).hexdigest() for _, b in po_files]
    result = dict(preview_schema_version=SCHEMA, factory_id=factory_id, customer_code='zuru',
        customer_name='ZURU', po_file_name=names[0] if len(names) == 1 else f'{len(names)}个文件',
        po_file_names=names, po_file_count=len(names), source_po_sha256s=hashes,
        source_po_sha256=_combined_hash(names, hashes), schedule_file_name=schedule_file_name,
        source_schedule_sha256=sha256(schedule_content).hexdigest(), input_template=input_template,
        target_template='ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1',
        output_file_name=f'{factory_label}_ZURU新单汇总_{received_date}.xlsx',
        rows=rows, warnings=[*notes[:-1], '多份原排期仅作查重及格式参照；生成独立新单汇总，原文件不修改。',
        '新单数据沿用原入总排期18列顺序；对应页按原排期列顺序提供可复制数值。',
        '验货期、生产进度、MA、港币价等没有本单可靠来源的字段留空，不继承历史订单状态。'],
        summary=dict(total=len(rows), valid=sum(not r['issues'] for r in rows), warning=sum(bool(r['issues']) for r in rows), blocked=0))
    if factory_id == 'huakang-d':
        result['warnings'].append('按合同 CRD 从早到晚排列。Fuggler 用 M 列，生产计划正单用 AM 列截数期，同日追加在已有单后。请对照“插入位置”从原表下方向上粘贴，同一位置整组粘贴。')
    elif factory_id == 'huakang-a':
        result['warnings'].append('请将各复制页的数据行粘贴到 WPS 同名原工作表的订单末尾。')
    if not layouts:
        result['warnings'].append('参照排期只有归档或隐藏的订单页。已读取历史供核对，新单仅列入汇总。')
    decorate_manual_resolution_policy(result)
    for row in rows:
        if 'unit_price_cny' in row.get('_po_price_applied', {}):
            refresh_cny_notice(row)
    return result


def write_value(cell, value, field):
    if value is None or value == '':
        return
    if field in NUMBERS:
        try:
            number = Decimal(str(value))
            if number.is_finite():
                cell.value = float(number)
                cell.number_format = '0.########' if field in {'unit_price_usd', 'amount_usd'} else '0.########'
        except InvalidOperation:
            pass
    elif field in DATES:
        cell.value = date.fromisoformat(str(value)[:10])
        cell.number_format = 'yyyy-mm-dd'
    else:
        cell.value = str(value)
        cell.data_type = 's'  # No formula interpretation of PO supplied text.
        cell.number_format = '@'


def export(*, manual_overrides=None, skipped_issue_keys=None, **args):
    from .customer_order_manual import apply_overrides_to_preview, coerce_manual_value
    from .customer_order_zuru import finish_row
    refs = references(args['schedule_file_name'], args['schedule_content'], args['factory_id'])
    result = preview(**args, _references=refs)
    for override in manual_overrides or []:
        coerce_manual_value(override['field'], override['value'])
    apply_overrides_to_preview(result, manual_overrides or [])
    for override in manual_overrides or []:
        if override['field'] == 'unit_price_usd':
            for row in result['rows']:
                if row['id'] == override['row_id']: row['unit_price_usd'] = override['value']
    applied_issues = {r['id']: list(r['issues']) for r in result['rows']}
    files, layouts, history = refs
    edited = {}
    for o in manual_overrides or []:
        edited.setdefault(o['row_id'], set()).add(o['field'])
    resolve(result['rows'], layouts, history, edited, factory_id=args['factory_id'])
    for row in result['rows']:
        submitted = {o['issue_key'] for o in manual_overrides or [] if o['row_id'] == row['id']}
        current_keys = {i.get('skip_key') for i in row['issues']}
        row['issues'].extend(i for i in applied_issues[row['id']] if i.get('skip_key') in submitted and i.get('skip_key') not in current_keys)
        finish_row(row)
    wb = Workbook(); wb.remove(wb.active)
    blue = Font(name='宋体', size=11, color='0000FF')
    head = PatternFill('solid', fgColor='0B5360')
    border = Border(*(Side(style='thin', color='BDD7D4') for _ in range(4)))
    def standard_sheet(name, rows):
        ws = wb.create_sheet(name); ws.freeze_panes = 'A2'
        for c, (field, label) in enumerate(SUMMARY, 1):
            cell = ws.cell(1, c, label); cell.font = Font(name='宋体', size=11, bold=True, color='FFFFFF'); cell.fill = head
            cell.alignment = Alignment(wrap_text=True, vertical='center')
            ws.column_dimensions[get_column_letter(c)].width = 40 if field == 'source_notes' else 22 if field in {'customer_name','product_no','reference_no'} else 16
        for n, row in enumerate(rows, 2):
            for c, (field, _) in enumerate(SUMMARY, 1):
                cell = ws.cell(n, c); write_value(cell, row.get(field), field); cell.font = blue; cell.border = border
                cell.alignment = Alignment(vertical='center', wrap_text=True)
            ws.row_dimensions[n].height = 40
        ws.auto_filter.ref = f'A1:R{max(1,len(rows)+1)}'
    new = [r for r in result['rows'] if not r['_zuru_existing']
           and not r.get('_zuru_hold') and not r.get('_zuru_match_hold')]
    is_d = args['factory_id'] == 'huakang-d'
    if is_d:
        new.sort(key=lambda r: workshops.crd(r) or '9999-12-31')
    standard_sheet('新单数据', new)
    placements = []
    existing = [r for r in result['rows'] if r['_zuru_existing']]
    if existing: standard_sheet('已有订单参考', existing)
    zuru_samples.write_sheet(wb, result['rows'], write_value, head, border)
    source_books = {}
    try:
        for layout in layouts:
            rows = [r for r in new if (layout['file_index'], layout['sheet']) in r['_zuru_targets']]
            if not rows: continue
            idx = layout['file_index']
            if idx not in source_books: source_books[idx] = load_workbook(BytesIO(files[idx][1]), read_only=True)
            source = source_books[idx][layout['sheet']]
            title = re.sub(r'[\[\]:*?/\\]', '_', layout['sheet']).strip()[:26] + '_新单'
            if title in wb.sheetnames: title = title[:27] + f'_{idx+1}'
            ws = wb.create_sheet(title); ws.freeze_panes = 'A2'
            max_col = max(layout['labels'])
            header_cells = next(source.iter_rows(min_row=layout['header'], max_row=layout['header'], max_col=max_col))
            sample_cells = next(source.iter_rows(min_row=layout['data_row'], max_row=layout['data_row'], max_col=max_col), None)
            for c in range(1, max_col + 1):
                old = header_cells[c-1]; cell = ws.cell(1, c)
                if c in layout['labels']: cell.value = layout['labels'][c]; cell.data_type='s'
                if old.font is not None:
                    cell.font = copy(old.font)
                    cell.fill = copy(old.fill)
                    cell.border = copy(old.border)
                    cell.alignment = copy(old.alignment)
                ws.column_dimensions[get_column_letter(c)].width = layout['widths'].get(c, 16)
            for n, row in enumerate(rows, 2):
                for c in range(1,max_col+1):
                    cell = ws.cell(n, c)
                    old = sample_cells[c-1] if sample_cells else None
                    new_font = copy(old.font if old and old.font else blue)
                    new_font.color = '0000FF'
                    cell.font = new_font
                    cell.border = copy(old.border if old and old.border else border)
                    cell.alignment = copy(old.alignment if old and old.alignment else Alignment(vertical='center'))
                    cell.number_format = old.number_format if old and old.number_format else 'General'
                for field,col in layout['fields'].items():
                    value = row['_zuru_major'] if layout['plan'] and field == 'product_no' else row.get(field)
                    write_value(ws[f'{col}{n}'], value, field)
                if is_d:
                    _, hint, anchor = workshops.position(layout, row)
                    placements.append([layout['name'], layout['sheet'], ws.title, n, row['reference_no'],
                                       row['product_no'], workshops.crd(row), hint, anchor])
                ws.row_dimensions[n].height=40
        if is_d:
            for n, row in enumerate(new, 2):
                if not row['_zuru_targets']:
                    placements.append(['', '', '新单数据', n, row['reference_no'], row['product_no'],
                                       workshops.crd(row), '未匹配唯一工作表，请人工核对', ''])
            guide = wb.create_sheet('插入位置', 1)
            guide.freeze_panes = 'D2'
            guide.append(['原排期文件', '原工作表', '复制页', '复制行', 'PO 及原行号', '完整货号', '合同 CRD',
                          '原表位置（从下往上插入，同位置整组粘贴）', '原表定位依据'])
            for c, width in enumerate([42, 26, 32, 10, 22, 28, 16, 46, 48], 1):
                guide.column_dimensions[get_column_letter(c)].width = width
            for i, values in enumerate(sorted(placements, key=lambda p: p[6] or '9999-12-31'), 2):
                for c, value in enumerate(values, 1):
                    write_value(guide.cell(i, c), value, 'requested_ship_date' if c == 7 else 'text')
            for line in guide:
                for cell in line:
                    if cell.row == 1:
                        cell.font = Font(bold=True, color='FFFFFF')
                        cell.fill = head
                    cell.border = border
                    cell.alignment = Alignment(vertical='center', wrap_text=True)
                guide.row_dimensions[line[0].row].height = 44
            guide.auto_filter.ref = guide.dimensions
        from .customer_order_zuru import write_cny_prices
        write_cny_prices(wb, result['rows'])
        notes=wb.create_sheet('复制说明')
        for line in ['先在“新单数据”查看全部新单；按对应“_新单”页复制数据行（不含表头），粘贴值到原排期。',
            '已有订单及本批重复列入“已有订单参考”，不重复加入新单；差异请在原表人工处理。',
            '原格式页保留列顺序，后续人工进度/验货/MA/港币价留空；美元单价金额在新单数据页；人民币价格单独列在ZURU人民币价格明细，不填入美元列。',
            '可复制页均为数值或文本，不带依赖其他工作簿行号的公式。',
            '原表有发票单价、包材差价等公式时，只粘贴要录入的订单字段。请在原工作簿按实际走货方式及原表规则续填公式。',
            *result['warnings']]: notes.append([line])
        for r in result['rows']:
            for issue in r['issues']: notes.append([r['reference_no']+' / '+r['product_no']+'：'+issue['message']])
        notes.column_dimensions['A'].width=100
        for row in notes:
            row[0].data_type='s'; row[0].alignment=Alignment(wrap_text=True,vertical='center')
        result['summary']['new_rows']=len(new)
        stream=BytesIO(); wb.save(stream)
        return stream.getvalue(), result['output_file_name'], result
    finally:
        for book in source_books.values(): book.close()
        wb.close()
