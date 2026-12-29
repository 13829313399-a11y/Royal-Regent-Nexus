"""Generate reviewable workbooks from readable inputs, without inventing orders.

Native customer parsers/writers remain the preferred path. Recognition/layout
failures preserve the uploaded workbook and expose extracted rows and source
evidence on separate sheets. Request controls and actual read failures stay hard.
"""
from contextvars import ContextVar
from copy import deepcopy
from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import posixpath
import re
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from lxml import etree as ET

from .customer_order_buzzbee import CustomerOrderWorkbookError, _decrypt_schedule, _encrypt_schedule, schedule_max_mb
from .customer_order_manual import PREVIEW_VALUE_FIELDS, decorate_manual_resolution_policy, coerce_manual_value, apply_overrides_to_preview
from .order_workbook_compat import _xml, MAIN, DOC_REL, MAX_EXPANDED_BYTES, unreadable_workbook

_ADVISORY = ContextVar('customer_order_advisory_generation', default=False)
VERSION = 'readable-input-generation-v1'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
EVIDENCE_CHARS = 200000
EVIDENCE_ROWS = 6000
NOTICE = '文件可读取，可继续生成。已识别内容保留；未能自动写入的内容及来源另列待核对页，缺失字段保持空白。'


def advisory_generation():
    return _ADVISORY.get()


class UnreadableOrderInput(CustomerOrderWorkbookError):
    pass


def _text(value):
    return '' if value is None else str(value)


def _evidence_adder(rows):
    chars = 0
    truncated = False
    def add(location, value):
        nonlocal chars, truncated
        value = _text(value)
        if not value:
            return
        if len(rows) >= EVIDENCE_ROWS or chars + len(value) > EVIDENCE_CHARS:
            if not truncated:
                rows.append(('摘录说明', '原文较多，此页仅列有限摘录；完整内容请核对上传原件。'))
                truncated = True
            return
        chars += len(value)
        rows.append((_text(location), value))
    return add


def _xlsx_parts(content):
    """Check the real worksheet XML, independent of customer labels/styles."""
    plain, encrypted = _decrypt_schedule(content) if not content.startswith(b'PK') else (content, False)
    with ZipFile(BytesIO(plain)) as archive:
        infos = archive.infolist()
        if len(infos) != len({i.filename for i in infos}) or any(i.flag_bits & 1 for i in infos):
            raise ValueError('Excel 文件包包含重复或加密成员')
        if sum(i.file_size for i in infos) > MAX_EXPANDED_BYTES:
            raise ValueError('Excel 解压后超过 200MB 限制')
        book = _xml(archive.read('xl/workbook.xml'))
        rels = _xml(archive.read('xl/_rels/workbook.xml.rels'))
        _xml(archive.read('[Content_Types].xml'))
        targets = {r.get('Id'): r for r in rels}
        sheets = []
        for sheet in book.findall('{%s}sheets/{%s}sheet' % (MAIN, MAIN)):
            rel = targets.get(sheet.get('{%s}id' % DOC_REL))
            if rel is None or rel.get('TargetMode') == 'External':
                raise ValueError('Excel 工作表关联无法读取')
            target = rel.get('Target', '')
            target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join('xl', target))
            if not target.startswith('xl/') or target not in archive.namelist():
                raise ValueError('Excel 工作表内容缺失')
            # Chartsheets have no cells but are still valid readable members.
            root = _xml(archive.read(target))
            sheets.append((sheet.get('name', ''), root))
        if not sheets:
            raise ValueError('Excel 没有可读取的工作表')
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            shared = [''.join(n.itertext()) for n in _xml(archive.read('xl/sharedStrings.xml'))]
    return plain, encrypted, sheets, shared


def _read_source(name, content, *, schedule=False):
    evidence = []
    add = _evidence_adder(evidence)
    suffix = Path(name).suffix.lower()
    if not content:
        raise UnreadableOrderInput(f'{name}：文件为空，无法读取')
    plain, encrypted = content, False
    try:
        if suffix in {'.xlsx', '.xlsm'}:
            try:
                plain, encrypted, sheets, shared = _xlsx_parts(content)
            except CustomerOrderWorkbookError as exc:
                if '密码' in str(exc):
                    raise UnreadableOrderInput(f'{name} 无法用已配置的密码打开，请核对密码，或用 WPS 或 Excel 另存为未加密的 .xlsx 再上传。') from exc
                raise UnreadableOrderInput(unreadable_workbook(name, content)) from exc
            except (BadZipFile, KeyError, ET.XMLSyntaxError) as exc:
                raise UnreadableOrderInput(unreadable_workbook(name, content)) from exc
            for title, root in sheets:
                for cell in root.iter('{%s}c' % MAIN):
                    value = cell.find('{%s}v' % MAIN)
                    text = value.text if value is not None else ''
                    if cell.get('t') == 's' and text:
                        text = shared[int(text)]
                    elif cell.get('t') == 'inlineStr':
                        node = cell.find('{%s}is' % MAIN)
                        text = ''.join(node.itertext()) if node is not None else ''
                    formula = cell.find('{%s}f' % MAIN)
                    if formula is not None:
                        text = '=' + (formula.text or '') + (f'（缓存值：{text}）' if text else '')
                    if not schedule:
                        add(f'{title}!{cell.get("r", "")}', text)
        elif suffix == '.xls':
            import xlrd
            try:
                book = xlrd.open_workbook(file_contents=content, on_demand=True)
            except xlrd.XLRDError as exc:
                if 'encrypted' in str(exc).lower():
                    raise UnreadableOrderInput(f'{name} 是加密的旧版 XLS，请先用 WPS 或 Excel 打开，另存为未加密的 .xlsx 再上传。') from exc
                raise UnreadableOrderInput(unreadable_workbook(name, content)) from exc
            converted = None
            if schedule:
                import openpyxl
                converted = openpyxl.Workbook()
                converted.remove(converted.active)
            try:
                if not book.nsheets:
                    raise ValueError('Excel 没有工作表')
                for sheet in book.sheets():
                    target = converted.create_sheet(sheet.name) if converted is not None else None
                    for r in range(sheet.nrows):
                        if target is not None:
                            for c, cell in enumerate(sheet.row(r)):
                                if cell.ctype == xlrd.XL_CELL_EMPTY:
                                    continue
                                value = xlrd.xldate_as_datetime(cell.value, book.datemode) if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                                destination = target.cell(r+1, c+1, value)
                                if isinstance(value, str):
                                    destination.data_type = 's'
                        if not schedule:
                            for c, value in enumerate(sheet.row_values(r)):
                                add(f'{sheet.name}!R{r+1}C{c+1}', value)
            finally:
                book.release_resources()
            if converted is not None:
                stream = BytesIO()
                converted.save(stream)
                plain = stream.getvalue()
        elif suffix == '.pdf':
            import pdfplumber
            with pdfplumber.open(BytesIO(content)) as book:
                if not book.pages:
                    raise ValueError('PDF 没有页面')
                for i, page in enumerate(book.pages, 1):
                    text = page.extract_text() or ''
                    if text:
                        for line, value in enumerate(text.splitlines(), 1):
                            add(f'第{i}页 / 第{line}行', value)
                    else:
                        add(f'第{i}页', '该页可打开，但未提取到文字；请核对原件图像。')
        elif suffix in {'.png', '.jpg', '.jpeg'}:
            from PIL import Image
            with Image.open(BytesIO(content)) as image:
                image.verify()
            add('图片', '图片可打开，未确认的字段请核对原图。')
        elif suffix in {'.html', '.htm', '.txt', '.eml'}:
            text = None
            for encoding in ('utf-8-sig', 'gb18030'):
                try:
                    text = content.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None or '\x00' in text:
                raise ValueError('文本编码无法读取')
            if suffix in {'.html', '.htm'}:
                from lxml.html import fromstring
                text = fromstring(text).text_content()
            for i, line in enumerate(text.splitlines(), 1):
                add(f'第{i}行', line)
        else:
            raise ValueError('不支持读取此文件类型')
    except UnreadableOrderInput:
        raise
    except Exception as exc:
        raise UnreadableOrderInput(f'{name}：文件无法读取：{exc}') from exc
    return {'name': name, 'plain': plain, 'encrypted': encrypted, 'evidence': evidence,
            'converted_xls': schedule and suffix == '.xls',
            'sha256': sha256(content).hexdigest()}


def _po_inputs(customer_code, args):
    from .customer_order_unified import _validate_po_batch, _factory_allowed
    if not _factory_allowed(customer_code, args['factory_id']):
        raise CustomerOrderWorkbookError('客户不属于当前厂区')
    try:
        date.fromisoformat(args['received_date'])
    except ValueError as exc:
        raise CustomerOrderWorkbookError('来单日期必须是 YYYY-MM-DD') from exc
    files = args.get('po_files') or [(args.get('po_file_name', ''), args.get('po_content', b''))]
    _validate_po_batch(files)
    source = [_read_source(name, data) for name, data in files]
    return files, source


def _inputs(customer_code, args):
    files, source = _po_inputs(customer_code, args)
    schedule_files = [(args['schedule_file_name'], args['schedule_content'])]
    if customer_code == 'zuru':
        from .customer_order_zuru_native import unpack_references
        try:
            schedule_files = unpack_references(*schedule_files[0])
        except Exception as exc:
            raise UnreadableOrderInput(f'排期文件无法读取：{exc}') from exc
    max_mb = schedule_max_mb(args['factory_id'], customer_code)
    for name, data in schedule_files:
        if not data or len(data) > max_mb * 1024**2:
            raise UnreadableOrderInput(f'{name}：排期为空或超过 {max_mb}MB 限制')
    schedules = [_read_source(name, data, schedule=True) for name, data in schedule_files]
    return files, source, schedules


def _recoverable(exc):
    """Only expected recognition/layout errors; never hide software failures."""
    if not isinstance(exc, ValueError) or isinstance(exc, UnreadableOrderInput):
        return False
    cause = exc
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, (KeyError, TypeError, AttributeError, MemoryError, OSError)):
            return False
        message = str(cause)
        if re.search(r'超过\s*\d+\s*(?:MB|MiB|页|行|列)|超出范围|限额|外部声明|外部实体|已失效|已经变化|不属于当前厂区', message, re.I):
            return False
        cause = cause.__cause__
    return True


def _invoke(function, args):
    token = _ADVISORY.set(True)
    from .customer_order_prices import ACTIVE_REFERENCE
    args = dict(args)
    price_token = ACTIVE_REFERENCE.set(args.pop('po_price_reference', None))
    try:
        return function(**args)
    finally:
        ACTIVE_REFERENCE.reset(price_token)
        _ADVISORY.reset(token)


def _native_args(args):
    return {k: v for k, v in args.items() if k not in {'manual_overrides', 'skipped_issue_keys', 'reconciliation_target'}}


def _review_copy_name(schedule_file_name):
    stem = re.sub(r'[\\/:*?"<>|]', '_', Path(schedule_file_name).stem)
    return f'{stem}_识别结果待核对.xlsx'


def _base_preview(customer_code, args, files):
    from .customer_order_unified import _combined_hash
    names = [name for name, _ in files]
    hashes = [sha256(content).hexdigest() for _, content in files]
    return {'preview_schema_version': VERSION, 'customer_code': customer_code, 'factory_id': args['factory_id'],
        'po_file_name': names[0] if len(names) == 1 else f'{len(names)}个文件', 'po_file_names': names,
        'po_file_count': len(names), 'source_po_sha256': _combined_hash(names, hashes),
        'source_po_sha256s': hashes, 'schedule_file_name': args['schedule_file_name'],
        'source_schedule_sha256': sha256(args['schedule_content']).hexdigest(),
        'input_template': 'READABLE_SOURCE_PENDING_MAPPING', 'target_template': 'READABLE_SCHEDULE_REVIEW_COPY',
        'output_file_name': _review_copy_name(args['schedule_file_name']), 'rows': [], 'warnings': [], '_generation_fallback': True}


def _retry_rows(function, customer_code, args, files):
    rows, warnings = [], []
    for index, (name, data) in enumerate(files):
        retry = dict(args)
        if 'po_files' in retry:
            retry['po_files'] = [(name, data)]
        else:
            retry.update(po_file_name=name, po_content=data)
        try:
            parsed = _invoke(function, retry)['rows']
        except ValueError as exc:
            if not _recoverable(exc):
                raise
            # A readable but unfamiliar schedule need not discard known PO rows.
            from .customer_order_unified import _create_customer_rows
            token = _ADVISORY.set(True)
            try:
                parsed, notes, _ = _create_customer_rows(customer_code, args['factory_id'], [(name, data)], args['received_date'], [])
                warnings.extend(notes)
            except ValueError as parse_exc:
                if not _recoverable(parse_exc):
                    raise
                warnings.append(f'{name}：{parse_exc}')
                parsed = []
            finally:
                _ADVISORY.reset(token)
        for row in parsed:
            row = deepcopy(row)
            original = str(row.get('id', len(rows)))
            row['id'] = f'pending-{index}-{sha256(data).hexdigest()[:12]}-{original}'
            row['source_po_file_name'] = name
            for issue in row.get('issues', []):
                issue['skip_key'] = ''
            # Per-file generated references have not been reconciled as a batch.
            row.setdefault('issues', []).append({'severity': 'warning', 'code': 'pending_batch_mapping', 'field': 'row',
                'message': '本行按原单提取，排期定位及自动编号待核对；列入识别结果页，不自动扣数。',
                'can_skip': True, 'skip_key': '', 'skip_label': ''})
            from .customer_order_manual import PREVIEW_VALUE_FIELDS
            for field in PREVIEW_VALUE_FIELDS | {'country', 'received_date', 'customer_country', 'input_template',
                    'target_template', 'item_sheet_name', 'packaging', 'line_q', 'customer_q'}:
                row.setdefault(field, '')
            row.setdefault('lineage', {})
            rows.append(row)
    return rows, warnings


def _finish_preview(preview, source):
    if VERSION not in preview['preview_schema_version']:
        preview['preview_schema_version'] += '-' + VERSION
    covered = {row.get('source_po_file_name') for row in preview.get('rows', [])}
    missing = [s['name'] for s in source if s['name'] not in covered]
    partial = {row.get('source_po_file_name') for row in preview.get('rows', [])
               if any(i.get('code') == 'source_partial_recognition' for i in row.get('issues', []))}
    by_name = {}
    for item in source:
        by_name.setdefault(item['name'], set()).add(item['sha256'])
    ambiguous = {name for name, hashes in by_name.items() if len(hashes) > 1}
    if ambiguous:
        partial |= ambiguous
        preview.setdefault('warnings', []).append('同名文件内容不同，无法仅按文件名确认逐份识别覆盖；原文和各自哈希已列入待核对页：' + '、'.join(sorted(ambiguous)))
    pending = bool(preview.get('_generation_fallback') or missing or partial)
    preview['_generation_sources'] = list(dict.fromkeys(missing + list(partial)))
    if missing:
        preview.setdefault('warnings', []).append('以下文件未形成订单明细，原文另列待核对页：' + '、'.join(missing))
    if pending:
        preview.setdefault('warnings', []).append(NOTICE)
    preview['warnings'] = list(dict.fromkeys(preview.get('warnings', [])))
    preview['generation_notice'] = {'mode': 'pending' if pending else 'standard',
        'unrecognized_file_count': len(set(missing) | partial), 'message': NOTICE if pending else ''}
    return decorate_manual_resolution_policy(preview)


def preview_readable(function, *, customer_code, **args):
    files, source, _ = _inputs(customer_code, args)
    return _preview_prepared(function, customer_code, args, files, source)


def _parse_ledger_po_rows(customer_code, factory_id, files, received_date):
    from .customer_order_unified import _create_customer_rows
    try:
        return _create_customer_rows(customer_code, factory_id, files, received_date, None)
    except ValueError as error:
        if not _recoverable(error):
            raise
        warnings = [str(error)]
    rows, input_template, recognized_files = [], '', []
    if len(files) > 1:
        for index, (name, data) in enumerate(files):
            try:
                recognized, notes, input_template = _create_customer_rows(
                    customer_code, factory_id, [(name, data)], received_date, None)
            except ValueError as error:
                if not _recoverable(error):
                    raise
                warnings.append(f'{name}：{error}')
                continue
            for row in recognized:
                row['id'] = f'ledger-{index}-{row["id"]}'
                for issue in row.get('issues', []):
                    issue['skip_key'] = ''
            if recognized:
                recognized_files.append((name, data))
            rows.extend(recognized)
            warnings.extend(notes)
    if len(recognized_files) > 1:
        try:
            reconciled, notes, input_template = _create_customer_rows(
                customer_code, factory_id, recognized_files, received_date, None)
            return reconciled, warnings + notes, input_template
        except ValueError as error:
            if not _recoverable(error):
                raise
            warnings.append(f'已识别原单的批量归并待核对：{error}')
    return rows, warnings, input_template or 'READABLE_SOURCE_PENDING_MAPPING'


def normalize_ledger_source_amounts(preview):
    if preview['factory_id'] == 'huadeng' and preview['customer_code'] in {'jakks', 'goliath', 'casdon', 'spin', 'simba'}:
        from .customer_order_huadeng_usd import apply_preview
        apply_preview(None, preview['rows'])


def preview_ledger_only(*, customer_code, factory_id, received_date, po_files, po_price_reference):
    from .customer_order_unified import (
        _customer_name, _enrich_row, _mark_batch_duplicates, _recalculate_preview_row, huaxing,
    )
    from .customer_order_prices import ACTIVE_REFERENCE, apply_reference

    args = dict(factory_id=factory_id, received_date=received_date, po_files=po_files,
                schedule_file_name='', schedule_content=b'')
    files, source = _po_inputs(customer_code, args)
    token = _ADVISORY.set(True)
    price_token = ACTIVE_REFERENCE.set(po_price_reference)
    try:
        rows, warnings, input_template = _parse_ledger_po_rows(customer_code, factory_id, files, received_date)
        covered = {row.get('source_po_file_name') for row in rows}
        missing = sorted({item['name'] for item in source} - covered)
        if missing:
            warnings.append('以下文件没有单独形成可保存明细，请核对版本、重复文件及识别提示：' + '、'.join(missing))
        customer_name = _customer_name(customer_code, factory_id)
        for row in rows:
            if row.get('row_role') != 'parent':
                if (factory_id, customer_code) == ('huaxing', 'seasons') and not re.search(
                        r'[㐀-鿿]', row.get('product_name_zh', '')):
                    row['product_name_zh'] = ''
                _enrich_row(row, [], customer_name)
            row['target_template'] = 'LEDGER_ONLY'
            if row.get('row_role') != 'parent':
                _recalculate_preview_row(row)
        _mark_batch_duplicates(rows)
        if factory_id == 'huaxing' and customer_code in huaxing.ADVISORY_CUSTOMERS:
            huaxing.apply_advisory_policy([row for row in rows if row.get('row_role') != 'parent'])
        preview = _base_preview(customer_code, args, files)
        preview.update(input_template=input_template, target_template='LEDGER_ONLY', output_file_name='',
                       source_schedule_sha256='', rows=rows, warnings=list(dict.fromkeys(warnings)))
        preview.pop('_generation_fallback')
        apply_reference(preview)
        normalize_ledger_source_amounts(preview)
        decorate_manual_resolution_policy(preview)
        for row in rows:
            editable = PREVIEW_VALUE_FIELDS - {'edu_reservation_row'}
            if row.get('_schedule_price_fields') or customer_code in {'shushupapa', 'disney', 'zuru'} or factory_id == 'huadeng':
                editable |= {'unit_price_usd'}
            if customer_code == 'disney':
                editable |= {'factory_unit_price_hkd'}
            if customer_code == 'dickie':
                editable |= {'po_unit_prices'}
            for issue in row['issues']:
                if issue['can_edit'] and issue['edit_field'] not in editable:
                    issue.update(can_edit=False, requires_source_correction=True)
        return preview
    finally:
        ACTIVE_REFERENCE.reset(price_token)
        _ADVISORY.reset(token)


def _preview_prepared(function, customer_code, args, files, source):
    try:
        preview = _invoke(function, args)
    except ValueError as exc:
        if not _recoverable(exc):
            raise
        preview = _base_preview(customer_code, args, files)
        preview['warnings'].append('自动映射待核对：' + str(exc))
        preview['rows'], notes = _retry_rows(function, customer_code, args, files)
        preview['warnings'].extend(notes)
    from .customer_order_prices import ACTIVE_REFERENCE, apply_reference
    price_token = ACTIVE_REFERENCE.set(args.get('po_price_reference'))
    try:
        apply_reference(preview)
        return _finish_preview(preview, source)
    finally:
        ACTIVE_REFERENCE.reset(price_token)


def _validate_controls(preview, args):
    available = {i['skip_key'] for r in preview['rows'] for i in r['issues'] if i.get('skip_key')}
    if set(args.get('skipped_issue_keys') or []) - available:
        raise CustomerOrderWorkbookError('所选确认项已失效，请重新预览后再生成')
    editable = {(r['id'], i['skip_key']): i for r in preview['rows'] for i in r['issues'] if i.get('can_edit')}
    for control in args.get('manual_overrides') or []:
        issue = editable.get((control['row_id'], control['issue_key']))
        if issue is None or issue.get('edit_field') != control['field']:
            raise CustomerOrderWorkbookError('补录项已经变化，请重新预览')
        coerce_manual_value(control['field'], control['value'])


def _sheet_xml(rows):
    root = ET.Element('{%s}worksheet' % MAIN, nsmap={None: MAIN})
    views = ET.SubElement(root, '{%s}sheetViews' % MAIN)
    view = ET.SubElement(views, '{%s}sheetView' % MAIN, workbookViewId='0')
    ET.SubElement(view, '{%s}pane' % MAIN, ySplit='1', topLeftCell='A2', activePane='bottomLeft', state='frozen')
    cols = ET.SubElement(root, '{%s}cols' % MAIN)
    ET.SubElement(cols, '{%s}col' % MAIN, min='1', max='2', width='26', customWidth='1')
    ET.SubElement(cols, '{%s}col' % MAIN, min='3', max='40', width='32', customWidth='1')
    data = ET.SubElement(root, '{%s}sheetData' % MAIN)
    from openpyxl.utils import get_column_letter
    for number, values in enumerate(rows, 1):
        row = ET.SubElement(data, '{%s}row' % MAIN, r=str(number))
        for column, value in enumerate(values, 1):
            cell = ET.SubElement(row, '{%s}c' % MAIN, r=f'{get_column_letter(column)}{number}', t='inlineStr')
            inline = ET.SubElement(cell, '{%s}is' % MAIN)
            text = ET.SubElement(inline, '{%s}t' % MAIN)
            text.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
            text.text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', _text(value))[:32767]
    return ET.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def _append_sheets(content, additions):
    """Append diagnostics without rewriting original sheet cells or formulas."""
    with ZipFile(BytesIO(content)) as archive:
        book = _xml(archive.read('xl/workbook.xml'))
        rels = _xml(archive.read('xl/_rels/workbook.xml.rels'))
        types = _xml(archive.read('[Content_Types].xml'))
        sheets = book.find('{%s}sheets' % MAIN)
        names = {s.get('name') for s in sheets}
        ids = {r.get('Id') for r in rels}
        sheet_id = max(int(s.get('sheetId', '0')) for s in sheets)
        patches = {}
        for title, rows in additions:
            stem = title
            serial = 1
            while title in names:
                serial += 1
                title = f'{stem}{serial}'
            names.add(title)
            sheet_id += 1
            rid = f'rIdGeneration{sheet_id}'
            while rid in ids:
                rid += 'x'
            ids.add(rid)
            path = f'xl/worksheets/generation{sheet_id}.xml'
            while path in archive.namelist() or path in patches:
                path = path.replace('.xml', 'x.xml')
            ET.SubElement(sheets, '{%s}sheet' % MAIN, name=title, sheetId=str(sheet_id), attrib={'{%s}id' % DOC_REL: rid})
            ET.SubElement(rels, '{%s}Relationship' % REL, Id=rid, Type=DOC_REL + '/worksheet', Target=path[3:])
            ET.SubElement(types, '{%s}Override' % CT, PartName='/' + path,
                ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
            patches[path] = _sheet_xml(rows)
        for name, root in [('xl/workbook.xml', book), ('xl/_rels/workbook.xml.rels', rels), ('[Content_Types].xml', types)]:
            patches[name] = ET.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
        output = BytesIO()
        with ZipFile(output, 'w', ZIP_DEFLATED) as result:
            for info in archive.infolist():
                result.writestr(info, patches.pop(info.filename, archive.read(info.filename)))
            for name, data in patches.items():
                result.writestr(name, data)
    return output.getvalue()


def _review_sheets(preview, source, *, fallback):
    info = [['项目', '内容'], ['生成方式', '保留原排期，识别结果另列待核对页' if fallback else '已按客户格式生成，问题另列供核对'],
            ['已识别明细数', len([r for r in preview['rows'] if r.get('row_role') != 'parent'])]]
    info += [['提醒', value] for value in preview.get('warnings', [])]
    for item in source:
        info.append(['原文件', item['name'], 'SHA256', item['sha256']])
    additions = [('生成说明', info)]
    from .customer_order_prices import supplement_sheets
    additions.extend(supplement_sheets(preview))
    retained = set(preview.get('_retained_ids', ()))
    if retained:
        info[1][1] = '仅追加确认的新单，原记录保留，未追加的行另列核对'
        additions.append(('未追加明细', [['来源文件', '合同号', 'SO/Reference', '客 PO', '产品编号', '数量', '交期', '原因']] +
                          [[r.get(k, '') for k in ('source_po_file_name', 'contract_no', 'reference_no', 'po_no',
                            'product_no', 'quantity', 'requested_ship_date')] + [r['issues'][-1]['message']]
                           for r in preview['rows'] if r['id'] in retained]))
    if fallback:
        fields = [('source_po_file_name', '来源文件'), ('po_no', 'PO号'), ('contract_no', '合同号'),
            ('reference_no', 'SO/Reference'), ('product_no', '产品编号'), ('product_name_zh', '中文品名'),
            ('product_name_en', '英文品名'), ('quantity', '数量'), ('units_per_carton', '装箱数'), ('carton_count', '箱数'),
            ('unit_price_hkd', '单价HKD'), ('amount_hkd', '金额HKD'), ('unit_price_usd', '单价USD'),
            ('amount_usd', '金额USD'), ('unit_price_cny', '单价CNY'), ('amount_cny', '金额CNY'),
            ('requested_ship_date', '要求交期'), ('customer_name', '客名'), ('standard', '国家标准'), ('packaging', '包装')]
        rows = [[label for _, label in fields] + ['资料提醒', '字段来源']]
        for row in preview['rows']:
            rows.append([row.get(key, '') for key, _ in fields] + ['；'.join(i['message'] for i in row.get('issues', [])),
                json.dumps(row.get('lineage', {}), ensure_ascii=False)])
        additions.append(('本次识别结果', rows))
        from .customer_order_manual import MANUAL_EDITABLE_FIELDS
        details = [['来源文件', '明细标识', '字段', '值', '字段来源']]
        for row in preview['rows']:
            for key, value in row.items():
                if key.startswith('_') or key in {'issues', 'lineage', 'ai_candidates'} or value is None:
                    continue
                label = MANUAL_EDITABLE_FIELDS.get(key, {}).get('label', key)
                rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                details.append([row.get('source_po_file_name', ''), row['id'], label, rendered, row.get('lineage', {}).get(key, '')])
        additions.append(('已识别字段明细', details))
    issues = [['来源文件', '产品编号', '字段', '提醒']]
    for row in preview['rows']:
        for issue in row.get('issues', []):
            issues.append([row.get('source_po_file_name', ''), row.get('product_no', ''), issue.get('field', ''), issue['message']])
    if len(issues) > 1:
        additions.append(('待核对资料', issues))
    raw = [['来源文件', '原文位置', '原文摘录（不作为订单事实自动写入）', '文件SHA256']]
    for item in source:
        if fallback or item['name'] in preview.get('_generation_sources', []):
            raw += [[item['name'], where, value, item['sha256']] for where, value in item['evidence']]
    if len(raw) > 1:
        additions.append(('待核对原文', raw))
    return additions


def export_readable(preview_function, export_function, *, customer_code, **args):
    from .customer_order_prices import ACTIVE_REFERENCE
    token = ACTIVE_REFERENCE.set(args.get('po_price_reference'))
    try:
        return _export_readable(preview_function, export_function, customer_code=customer_code, **args)
    finally:
        ACTIVE_REFERENCE.reset(token)


def _export_readable(preview_function, export_function, *, customer_code, **args):
    files, source, schedules = _inputs(customer_code, args)
    for control in args.get('manual_overrides') or []:
        coerce_manual_value(control['field'], control['value'])
    fallback = False
    try:
        # Native exporters already parse and validate the current preview once.
        # Do not repeat that work (or its numbering/AI side effects) on success.
        output, filename, result = _invoke(export_function, args)
        preview = _finish_preview(result, source)
    except ValueError as exc:
        if not _recoverable(exc):
            raise
        fallback = True
        preview = _preview_prepared(preview_function, customer_code, _native_args(args), files, source)
        _validate_controls(preview, args)
        preview['warnings'].append('排期自动写入待核对：' + str(exc))
    if fallback:
        apply_overrides_to_preview(preview, args.get('manual_overrides') or [])
        rows = {row['id']: row for row in preview['rows']}
        for control in args.get('manual_overrides') or []:
            row = rows[control['row_id']]
            row[control['field']] = control['value']
            row.setdefault('lineage', {})[control['field']] = '业务人工补录；待核对副本保留输入值'
        preview['_generation_fallback'] = True
        if any(s['converted_xls'] for s in schedules):
            preview['warnings'].append('旧版 XLS 排期已按可读取的单元格值另存 XLSX；旧公式、图形和格式请对照原件核对，原件未改动。')
        preview = _finish_preview(preview, source)
        # Several ZURU reference files cannot become one original workbook. Keep
        # the first reference intact and list every reference in the receipt.
        output = schedules[0]['plain']
        filename = _review_copy_name(args['schedule_file_name'])
    plain, encrypted = output, False
    if not output.startswith(b'PK'):
        # Plain BIFF XLS and encrypted OOXML both use an OLE container.
        # msoffcrypto's BIFF encryption probe fails on some valid short books;
        # identify a readable native XLS before trying OOXML decryption.
        import xlrd
        try:
            legacy_book = xlrd.open_workbook(file_contents=output, on_demand=True)
        except xlrd.XLRDError:
            plain, encrypted = _decrypt_schedule(output)
        else:
            legacy_book.release_resources()
    preserve_encryption = encrypted or schedules[0]['encrypted']
    if not plain.startswith(b'PK'):
        # Successful legacy XLS generation keeps its established format. A
        # pending result needs the readable XLSX review sheets instead.
        if not fallback and not preserve_encryption and preview['generation_notice']['mode'] == 'standard':
            preview['_schedule_encrypted'] = encrypted
            return output, filename, preview
        converted = _read_source('generated.xls', plain, schedule=True)
        plain = converted['plain']
        preview['warnings'].append('旧版 XLS 输出按可读取单元格值另存 XLSX；公式、图形和格式请对照原件核对。')
    if not filename.lower().endswith('.xlsx'):
        # The preview's predicted filename remains stable for source confirmation;
        # the actual download/audit filename describes the produced format.
        filename = Path(filename).stem + '_待核对.xlsx'
    additions = _review_sheets(preview, source, fallback=fallback)
    if len(schedules) > 1:
        additions[0][1].append(['排期参照', '以下排期均已读取；待核对副本保留第一份原表，其余原件请按名称核对。' if fallback else '本次读取的全部排期参照'])
        additions[0][1].extend([['排期原件', s['name'], 'SHA256', s['sha256']] for s in schedules])
    output = _append_sheets(plain, additions)
    preview['_schedule_encrypted'] = preserve_encryption
    if preserve_encryption:
        output = _encrypt_schedule(output)
    return output, filename, preview
