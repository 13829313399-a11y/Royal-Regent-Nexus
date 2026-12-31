"""Factory-scoped ZURU native/converted PO adapter for the common schedule.

Native weekly schedules are reference material, never a second order source.
Keep this adapter separate from the legacy original-format classifier.
"""
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re

from openpyxl.utils import column_index_from_string, get_column_letter

from .zuru_original import SourceBook, iso_date, key, numeric, text

INPUT_TEMPLATE = 'HUAXING_ZURU_PO_V2'
UNSUPPORTED = r'CANCEL(?:LED|ED|LATION)?|DO\s+NOT\s+SHIP|\bMPO\b|\bRFQ\b|取消|撤销'
SPECIAL_PACK = r'\bMIX(?:ED)?\b|\bPALLET\b|\bDISPLAY\b|\bPDQ\b|混装|卡板|展示架'
CRITICAL = {'CRD', 'LINE', 'SKU', 'SKU-SPEC', 'NAME', 'QTYPCS', 'DELIVERYDATE', 'OUTER',
            'INNER', 'PRICEUSD', 'TOTALUSD', 'PRICECNY', 'TOTALCNY', 'TOTALCTNS', 'CUSTOMERPO'}


def _advisory():
    from .customer_order_generation import advisory_generation
    return advisory_generation()


def _finding(warnings, message):
    if not _advisory():
        raise ValueError(message)
    warnings.append(message + '；已识别原值保留待核对。')


def _date(value, epoch):
    raw = text(value)
    # ZURU's converted files use ISO dates, Excel serials or explicit MM-DD-YYYY.
    match = re.fullmatch(r'(\d{1,2})[-/\s](\d{1,2})[-/\s](20\d{2})', raw)
    if match:
        return date(int(match[3]), int(match[1]), int(match[2])).isoformat()
    match = re.fullmatch(r'(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})', raw)
    if match:
        return date(*(int(v) for v in match.groups())).isoformat()
    return iso_date(raw, epoch)


def _merge_cells(target, extra, columns, *, continuation=False, prefix=False, known_customer_pos=()):
    """Only one physically adjacent logical detail; never forward-fill a PO."""
    descriptive = {columns.get('NAME'), columns.get('SHIPTYPE')}
    for col, value in extra.items():
        old = target.get(col)
        if not text(old):
            target[col] = value
        elif key(old) == key(value):
            continue
        elif continuation and col in descriptive:
            target[col] = f'{text(value)}\n{text(old)}' if prefix else f'{text(old)}\n{text(value)}'
        elif (prefix and col == columns.get('CUSTOMERPO')
              and key(f'{value}{old}') in known_customer_pos):
            # A wrapped textual PO (e.g. order + destination) is joined only
            # when the complete exact value is independently printed in this PO.
            target[col] = f'{text(value)} {text(old)}'
        else:
            raise ValueError('跨页明细的字段相互冲突，请核对转换后的 Excel，不能沿用上一行')


def _details(rows, start, columns):
    """Join a split SKU-SPEC tail or a pre-line fragment with one adjacent line."""
    result, pending, total = [], None, None
    known_customer_pos = {key(c.get(columns.get('CUSTOMERPO'))) for n, c, _ in rows if n > start}
    relevant = {v for k, v in columns.items() if k in CRITICAL | {'INDIVIDUALBARCODE', 'SHIPTYPE'}}
    for n, cells, _ in rows:
        if n <= start:
            continue
        if any(key(v) in {'TOTAL', 'TOTALS'} for v in cells.values()):
            if total is not None or pending:
                raise ValueError('总计重复或跨页行没有归属，不能输出部分订单')
            total = cells
            continue
        if total is not None:
            # Contractual footer prose may occupy former detail columns.
            if (key(cells.get(columns['LINE'])).isdigit() and text(cells.get(columns['QTYPCS']))) or (
                (re.fullmatch(r'\d+[A-Z0-9-]*', key(cells.get(columns['SKU'])))
                 or re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9.]+)+', key(cells.get(columns['SKU-SPEC']))))
                and text(cells.get(columns['QTYPCS']))
            ):
                raise ValueError('总计后仍有订单明细，不能输出部分订单')
            continue
        values = {c: v for c, v in cells.items() if c in relevant}
        # WPS can anchor the same merged Name cell one column left on page 2.
        # Only the adjacent, unlabelled column is accepted; no other field moves.
        name_col = columns['NAME']
        left = get_column_letter(column_index_from_string(name_col) - 1)
        if not text(values.get(name_col)) and left not in columns.values() and re.search(r'[A-Za-z]', text(cells.get(left))):
            values[name_col] = cells[left]
        line = key(values.get(columns['LINE']))
        if (not line and result and not key(result[-1][1].get(columns['SKU-SPEC']))
                and not text(values.get(columns['QTYPCS']))):
            _merge_cells(result[-1][1], values, columns, continuation=True)
            result[-1][0].append(n)
            continue
        if line or text(values.get(columns['SKU'])) or text(values.get(columns['QTYPCS'])):
            if not line.isdigit() or int(line) <= 0:
                raise ValueError(f'第{n}行缺少可靠的原单 Line，不能自行编号')
            if pending:
                fragment = pending[1]
                barcode_col = columns.get('INDIVIDUALBARCODE')
                barcode = key(fragment.get(barcode_col))
                previous = result[-1][1] if result else {}
                previous_barcode = key(previous.get(barcode_col))
                # A bare PO between rows has no proven owner. A page-leading
                # name/barcode fragment is accepted only when the preceding
                # complete row demonstrably has a different barcode, and the
                # next row has no competing barcode or identity.
                if not (text(fragment.get(columns['NAME'])) and barcode
                        and previous_barcode and barcode != previous_barcode
                        and key(values.get(barcode_col)) in {'', barcode}
                        and (not text(fragment.get(columns.get('CUSTOMERPO')))
                             or text(previous.get(columns.get('CUSTOMERPO'))))):
                    raise ValueError(f'第{pending[0]}行跨页片段归属不明确，请核对后合并到正确明细行')
                _merge_cells(values, pending[1], columns, continuation=True, prefix=True, known_customer_pos=known_customer_pos)
                source_rows = [pending[0], n]
                pending = None
            else:
                source_rows = [n]
            result.append((source_rows, values))
        elif values:
            # Units sub-header is not a detail. Never consume arbitrary data.
            if all(key(v) in {'PCS', 'SIZE(CM)', 'CBM'} for v in values.values()):
                continue
            if result and not key(result[-1][1].get(columns['SKU-SPEC'])):
                _merge_cells(result[-1][1], values, columns, continuation=True)
                result[-1][0].append(n)
            elif pending is None:
                pending = (n, values)
            else:
                raise ValueError(f'第{n}行存在多个无行号片段，不能猜测第三方PO归属')
    if pending or (total is None and not _advisory()):
        raise ValueError('PO 缺少总计或跨页片段没有明确归属')
    return result, total or {}


def parse_po(name, content, *, factory_id='huaxing'):
    suffix = Path(name).suffix.lower()
    if suffix not in {'.xlsx', '.pdf'}:
        raise ValueError(f'{name}：请上传 ZURU 原生 PDF 或转换并核对后的 .xlsx 订单')
    if re.search(UNSUPPORTED, Path(name).stem, re.I):
        raise ValueError(f'{name}：取消/MPO/RFQ 文件不能作为普通正单导入')
    if suffix == '.pdf':
        from .customer_order_zuru_pdf import PdfSourceBook
        book = PdfSourceBook(content, name)
    else:
        book = SourceBook(content, name)
    try:
        populated = [(s, list(book.rows(s, max_rows=2000))) for s in book.sheets]
        populated = [(s, rows) for s, rows in populated if rows]
        if len(populated) != 1:
            raise ValueError('请拆分为一份 PO、一个有效工作表')
        sheet, rows = populated[0]
        if suffix == '.xlsx' and key(sheet) == 'SAMPLEPO':
            from .zuru_samples import parse_sample
            if sheet in book.hidden_sheets or any(re.search(UNSUPPORTED, text(v), re.I)
                    for n, cells, _ in rows if n <= 12 for v in cells.values()):
                raise ValueError('隐藏、取消或非样板订单不可导入')
            return parse_sample(sheet, rows, book.epoch, content)
        if any(f for _, _, f in rows):
            raise ValueError('PO 含公式，请提供已核对的数值副本')
        if any(re.fullmatch(r'#(?:REF!|VALUE!|DIV/0!|NAME\?|N/A|NUM!|NULL!)', text(v))
               for _, cells, _ in rows for v in cells.values()):
            raise ValueError('PO 含 Excel 错误值，请核对原件')
        if any(re.search(UNSUPPORTED, text(v), re.I) for n, cells, _ in rows if n <= 4 for v in cells.values()):
            raise ValueError('标题为取消/MPO/RFQ 等未支持类型')
        if not any('ZURU' in key(v) for n, cells, _ in rows if n <= 12 for v in cells.values()):
            raise ValueError('未识别 ZURU 标识')

        def labelled(labels):
            matches = []
            for n, cells, _ in rows:
                if n > 12 or 'SKU-SPEC' in {key(v) for v in cells.values()}:
                    continue
                ordered = sorted(cells, key=column_index_from_string)
                for i, col in enumerate(ordered[:-1]):
                    if key(cells[col]).rstrip(':：') in labels:
                        matches.append(text(cells[ordered[i + 1]]))
            if len({key(v) for v in matches}) > 1:
                raise ValueError('PO 基本信息有冲突，不能任取一处')
            return matches[0] if matches else ''

        po = key(labelled({'ZURUINCPO#', 'ZURUPO#', 'PONUMBER', 'PO#'}))
        if not re.fullmatch(r'\d{8,14}', po):
            raise ValueError('未识别真实 PO 号，不能用文件名代替')
        po_date = _date(labelled({'DATE', 'PODATE'}), book.epoch)
        contract_crd = labelled({'CRD'})
        shipment = labelled({'SHIPMENTDATE', 'SHIPDATE'})
        headers = []
        for n, cells, _ in rows:
            labels = [key(v) for v in cells.values()]
            if {'SKU-SPEC', 'QTYPCS'} <= set(labels):
                if any(labels.count(label) > 1 for label in CRITICAL):
                    raise ValueError('关键表头重复，不能猜测字段所在列')
                headers.append((n, {key(v): c for c, v in cells.items()}))
        if len(headers) != 1:
            raise ValueError('未找到唯一的 SKU-SPEC / QTY PCS 明细表头')
        start, columns = headers[0]
        if not {'LINE', 'SKU', 'SKU-SPEC', 'NAME', 'QTYPCS'} <= columns.keys():
            raise ValueError('PO 明细缺少已确认字段，不能猜测列位置')
        currencies = {c for c in ('USD', 'CNY') if {'PRICE' + c, 'TOTAL' + c} & columns.keys()}
        if len(currencies) > 1:
            raise ValueError('PO 单价与金额包含多种币种，不能混用或自动换汇')
        currency = next(iter(currencies), 'USD')
        price_field, amount_field = 'PRICE' + currency, 'TOTAL' + currency
        raw_lines, total = _details(rows, start, columns)
        display = None
        if factory_id == 'huaxing' and suffix == '.pdf' and currency == 'USD':
            from .zuru_display import display_line
            display = display_line(raw_lines, columns, total)
            if display:
                raw_lines = [([n for numbers, _ in raw_lines for n in numbers], raw_lines[0][1])]
        lines, seen = [], set()
        special_title = any(re.search(SPECIAL_PACK, text(v), re.I) for n, cells, _ in rows if n <= 4 for v in cells.values())
        for source_rows, cells in raw_lines:
            def get(field):
                return cells.get(columns.get(field))
            line = key(get('LINE'))
            if line in seen:
                raise ValueError(f'原单 Line {line} 重复，不能合并或重新编号')
            seen.add(line)
            sku, spec = key(get('SKU')), key(get('SKU-SPEC'))
            if not sku or not re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9.]+)+', spec) or not spec.startswith(sku + '-'):
                raise ValueError(f'Line {line} SKU 与完整 SKU-SPEC 缺失或不一致')
            qty = numeric(get('QTYPCS'), '数量', integer=True, positive=True)
            outer = numeric(get('OUTER'), '外箱装箱数', integer=True, positive=True, optional=True)
            special_pack = bool(special_title or re.search(SPECIAL_PACK, text(get('NAME')), re.I))
            boxes = numeric(get('TOTALCTNS'), '箱数', integer=not special_pack, optional=True)
            warnings = list(getattr(book, 'source_warnings', []))
            if special_pack and not display:
                warnings.append('混装／卡板／展示架：按原单 PCS 数量及完整货号录入，保留原箱数、单价和金额，不拆分子件或换算包装单位；请核对口径')
            for field, label in [(price_field, currency + '单价'), (amount_field, currency + '金额')]:
                if not text(get(field)):
                    warnings.append(f'{label}未提供，留空；可先录入后补填')
            if outer is None and boxes and qty % boxes == 0 and not special_pack:
                outer = qty // boxes
                warnings.append('转换表未提供明确 Outer，装箱数由数量÷总箱数核对得出，请复核')
            if outer is not None and boxes is not None and qty != outer * boxes:
                if not special_pack:
                    _finding(warnings, f'Line {line} 数量与外箱装箱数×箱数不符，须核对混装口径')
                warnings.append('原单数量与装箱数×箱数不一致，分别保留原值，不自动重算箱数')
            price = numeric(get(price_field), currency + '单价', optional=True)
            amount = numeric(get(amount_field), currency + '金额', optional=True)
            if price is not None and amount is not None:
                delta = abs(Decimal(str(price)) * qty - Decimal(str(amount)))
                if delta > Decimal('.011'):
                    printed = key(get(price_field)).replace(',', '')
                    digits = len(printed.partition('.')[2])
                    tolerance = Decimal(qty) * Decimal(10) ** -digits / 2 + Decimal('.005')
                    if not 4 <= digits <= 6 or delta > tolerance:
                        if not special_pack:
                            _finding(warnings, f'Line {line} 数量×单价与金额不符')
                        warnings.append(f'原金额与 PCS数量×单价不一致，保留原{currency}单价和原金额；不自动换算')
                    else:
                        warnings.append(f'原单显示单价有舍入差，保留原{currency}单价和原金额，请复核；不自动换算HKD')
            barcode_columns = [c for c, v in next(c for n, c, _ in rows if n == start).items() if key(v) == 'INDIVIDUALBARCODE']
            barcode = key(cells.get(barcode_columns[0])) if len(barcode_columns) == 1 else ''
            if len(barcode_columns) > 1:
                warnings.append('转换表条码表头重复，条码留空，请复核原件')
            crd = get('CRD') or contract_crd or get('DELIVERYDATE') or shipment
            lines.append(dict(line=line, spec=spec, sku=sku, qty=qty, outer=outer, boxes=boxes,
                inner=numeric(get('INNER'), '内箱装箱数', integer=True, optional=True),
                name=text(get('NAME')), delivery=_date(crd, book.epoch) if text(crd) else '',
                price=price, amount=amount, customer_po=' '.join(text(get('CUSTOMERPO')).split()), barcode=barcode,
                warnings=warnings, source_rows=source_rows, special_pack=special_pack))
        document_warnings = []
        try:
            total_qty = numeric(total.get(columns['QTYPCS']), 'PO总数量', integer=True, positive=True)
        except ValueError as exc:
            _finding(document_warnings, 'PO 总数量无法核对：' + str(exc))
            total_qty = None
        if not lines:
            raise ValueError('PO 未识别到产品明细')
        if total_qty is not None and sum(r['qty'] for r in lines) != total_qty:
            _finding(document_warnings, '明细数量与 PO 总计不一致，可能存在未识别明细')
        for field, source, label in [('amount', amount_field, '金额'), ('boxes', 'TOTALCTNS', '箱数')]:
            try:
                declared = numeric(total.get(columns.get(source)), f'PO总{label}', optional=True)
            except ValueError as exc:
                _finding(document_warnings, str(exc))
                declared = None
            if declared is not None and (any(r[field] is None for r in lines) or
                abs(sum(Decimal(str(r[field])) for r in lines) - Decimal(str(declared))) > Decimal('.011')):
                _finding(document_warnings, f'明细{label}与总计不一致')
        # Compare printed totals in displays before converting the billed line to pieces.
        if display:
            lines[0].update(display)
        for line in lines:
            line['warnings'].extend(document_warnings)
        return dict(po=po, po_date=po_date, currency=currency, customer=labelled({'CUSTOMERNAME'}),
            country=labelled({'DESTINATIONCOUNTRY'}), lines=lines, sheet=sheet,
            source_notes=getattr(book, 'source_notes', ''), merchandiser=getattr(book, 'merchandiser', ''),
            legacy_merchandiser=getattr(book, 'legacy_merchandiser', None),
            source_digest=sha256(content).hexdigest(),
            content_identity=getattr(book, 'content_identity', sha256(content).hexdigest()),
            revision_history=getattr(book, 'revision_history', None),
            page_rows=getattr(book, 'page_rows', {}))
    except ValueError as exc:
        raise ValueError(f'{name}：{exc}') from exc
    finally:
        book.close()


def select_versions(parsed_files):
    """Only evidenced revision ancestry replaces a source; ambiguity is advisory."""
    selected, notes = [], []
    for filename, parsed in parsed_files:
        keep = True
        replaced = []
        for index, (old_name, old) in enumerate(selected):
            if old['po'] != parsed['po']:
                continue
            if old['source_digest'] == parsed['source_digest']:
                notes.append(f"PO {parsed['po']}：{filename} 与 {old_name} 内容相同，仅保留一份。")
                keep = False
                break
            left, right = old['revision_history'], parsed['revision_history']
            if left is not None and right is not None and left != right:
                if len(right) > len(left) and right[:len(left)] == left:
                    replaced.append(index)
                    notes.append(f"PO {parsed['po']}：依据原单修订记录 {right[-1][0]} / {right[-1][1]} 使用 {filename}，替代 {old_name}。")
                    continue
                if len(left) > len(right) and left[:len(right)] == right:
                    notes.append(f"PO {parsed['po']}：依据原单修订记录 {left[-1][0]} / {left[-1][1]} 保留 {old_name}，忽略旧版 {filename}。")
                    keep = False
                    break
            notes.append(f"PO {parsed['po']}：{old_name} / {filename} 同版本或修订关系不明确，均保留原始明细，请留意差异。")
        if keep:
            selected = [entry for i, entry in enumerate(selected) if i not in replaced]
            selected.append((filename, parsed))
    return selected, notes


def create_rows(po_files, received_date, history, *, factory_id='huaxing'):
    from .zuru_workshops import TEMPLATES, other_workshop
    if factory_id not in TEMPLATES:
        raise ValueError('ZURU 不属于当前厂区')
    input_template = TEMPLATES[factory_id]
    from .customer_order_zuru_pdf import CartonLabel
    from . import zuru_samples
    parsed_files, notes = [], []
    for filename, content in po_files:
        try:
            parsed = parse_po(filename, content, factory_id=factory_id)
        except CartonLabel:
            if factory_id in ('huaxing', 'huadeng') or len(po_files) == 1:
                raise
            notes.append(f'{filename} 为箱唛标签，仅供核对，不生成订单。')
            continue
        if parsed.get('sample') and factory_id in ('huaxing', 'huadeng'):
            raise ValueError('样板单不属于当前厂区，请选择华康 A 或 D')
        parsed_files.append((filename, parsed))
    if not parsed_files:
        raise ValueError('箱唛标签不作为订单导入')
    selected, version_notes = select_versions(parsed_files)
    version_notes.extend(notes)
    from collections import Counter
    sample_versions = Counter(p['po'] for _, p in selected if p.get('sample'))
    rows = []
    for filename, parsed in selected:
        for line in parsed['lines']:
            other = other_workshop(factory_id, line['spec'])
            if other:
                version_notes.append(f"{parsed['po']}-{line['line']} / {line['spec']} 属于华康{other}，本次未录入，请在对应车间导入原 PO。")
                continue
            currency = parsed.get('currency', 'USD')
            locations = parsed.get('page_rows', {})
            location = ' / '.join(locations.get(n, f'第{n}行') for n in line['source_rows'])
            label = '样板明细顺序' if parsed.get('sample') else 'Line'
            source = f"{filename} · {parsed['sheet']} · {location} · {label} {line['line']}"
            row = dict(id=f'{factory_id}-zuru-{len(rows) + 1}', row_role='detail',
                _zuru_customer=True, received_date=received_date, order_type='正单',
                _zuru_source_sha256=parsed['source_digest'], _zuru_base_sku=line['sku'],
                _zuru_legacy_merchandiser=parsed.get('legacy_merchandiser'),
                _zuru_source_merchandiser=parsed.get('merchandiser', ''),
                source_order_date=parsed['po_date'], inner_pack=line.get('inner'),
                source_notes=parsed.get('source_notes', ''), merchandiser=parsed.get('merchandiser', ''),
                production_no='', contract_no=parsed['po'], reference_no=f"{parsed['po']}-{line['line']}",
                po_no=line['customer_po'], customer_name=parsed['customer'] or 'ZURU', country=parsed['country'],
                product_no=line['spec'], product_name_en=line['name'], product_name_zh='',
                quantity=str(line['qty']), units_per_carton=str(line['outer']) if line['outer'] else '',
                carton_count=str(line['boxes']) if line['boxes'] is not None else '', standard='', packaging='',
                _zuru_special_pack=line.get('special_pack', False), _zuru_currency=currency,
                _zuru_source_boxes=str(line['boxes']) if line['boxes'] is not None else '',
                _zuru_source_outer=str(line['outer']) if line['outer'] is not None else '',
                requested_ship_date=line['delivery'], line_q='', customer_q='',
                unit_price_usd=str(line['price']) if currency == 'USD' and line['price'] is not None else '',
                amount_usd=str(line['amount']) if currency == 'USD' and line['amount'] is not None else '',
                _zuru_source_quantity=str(line['qty']), _zuru_source_price=str(line['price']) if line['price'] is not None else '',
                unit_price_hkd='', amount_hkd='', barcode=line['barcode'],
                input_template=input_template, source_po_file_name=filename,
                lineage={'source': source, 'contract_no': f'{source} · ZURU PO#',
                    'reference_no': f'{source} · PO# + 原单Line；不自行续号',
                    'product_no': f'{source} · 完整SKU-SPEC；基础SKU {line["sku"]}仅作来源',
                    'po_no': f'{source} · 本行Customer PO；不继承上一行',
                    'po_date': f"{source} · 原单日期 {parsed['po_date']}",
                    'unit_price_' + currency.lower(): f'{source} · Price {currency}（不自动换汇）',
                    'amount_' + currency.lower(): f'{source} · Total {currency}原金额'}, issues=[])
            if line.get('display_note'):
                note = line['display_note']
                row.update(source_notes=(note + '\n' + row['source_notes']).strip(),
                           _zuru_display_price_usd=line['display_price'], _zuru_display_count=line['display_count'])
                for field in ('quantity', 'units_per_carton', 'unit_price_usd'):
                    row['lineage'][field] = f'{source} · {note}'
            if parsed.get('sample'):
                from . import zuru_workshops as workshops
                zuru_samples.describe(row, line, source)
                if workshops.family(line['spec']) not in workshops.A | workshops.A_RELATED | workshops.D:
                    row['_zuru_hold'] = '样板货号不在当前车间清单，请先核对归属'
                if sample_versions[parsed['po']] > 1:
                    row['_zuru_hold'] = '同样板单有不同文件，请核对版本后只提交一份'
                if row.get('_zuru_hold'):
                    row['issues'].append(dict(code='zuru_sample_hold', severity='warning', field='row',
                        message=row['_zuru_hold'] + '，本次不入账。', can_skip=False, skip_key='', skip_label=''))
            if currency == 'CNY':
                row['unit_price_cny'] = str(line['price']) if line['price'] is not None else ''
                row['amount_cny'] = str(line['amount']) if line['amount'] is not None else ''
                row['issues'].append(dict(severity='warning', code='zuru_cny_source', field='row',
                    message=f"原单人民币（CNY）单价：{row['unit_price_cny'] or '未提供'}；金额：{row['amount_cny'] or '未提供'}。单独保留在人民币价格明细，美元及港币列不换算。",
                    can_skip=False, skip_key='', skip_label=''))
            for i, message in enumerate(line['warnings']):
                code = 'source_partial_recognition' if '该页' in message else f'zuru_source_review_{i}'
                row['issues'].append(dict(severity='warning', code=code,
                    field='row', message=message, can_skip=False, skip_key='', skip_label=''))
            if factory_id == 'huaxing':
                row['_huaxing_customer'] = 'zuru'
            rows.append(row)
    if not rows:
        raise ValueError('此批 ZURU 货号不属于当前厂区，请切换至对应车间。')
    if any(p.get('sample') for _, p in selected):
        version_notes.append('ZMPO 样板单按原始明细顺序生成 10、20 等参考尾号后分车间。同款不同要求分行保留。原单未报价时留空。')
    return rows, version_notes + ['ZURU 正单按 PO 号、原单 Line 和完整 SKU-SPEC 识别。MA 和库存不作为新单。',
                  '原周排期仅作映射参考；本次上传目标为统一ITEM表、接单表、正单评审表。USD、CNY与HKD分开，不自动换汇。'
                  if history is not None else '按原单币种保存 USD、CNY 或 HKD；不自动换汇。'], input_template


def refresh_edited_history(preview, original, history, overrides=()):
    """Recheck inherited values after a SKU or terminal-customer correction."""
    from .customer_order_unified import _key, _text, _unique_history_value
    from .zuru_original import key
    for row in preview['rows']:
        identity = (_text(row.get('product_no')), _text(row.get('customer_name')))
        if identity == original[row['id']]:
            continue
        explicit = {o['field'] for o in overrides if o['row_id'] == row['id']}
        for field in ('product_name_zh', 'product_name_en', 'units_per_carton', 'standard', 'packaging', 'unit_price_hkd'):
            lineage = str(row.get('lineage', {}).get(field, ''))
            if field in explicit or not ('历史' in lineage or '当前' in lineage and '排期' in lineage):
                continue  # Preserve source PO values and explicit manual corrections.
            candidates = [h for h in history if key(h.product_no) == key(row.get('product_no'))]
            if field in {'units_per_carton', 'standard', 'packaging'}:
                candidates = [h for h in candidates if _key(h.customer_name) == _key(row.get('customer_name'))]
            if field == 'unit_price_hkd':
                candidates = []  # Never substitute historical HKD for the source USD.
            row[field] = _unique_history_value(candidates, row.get('product_no'), field, row.get('customer_name', ''))
            if field == 'units_per_carton':
                row['carton_count'] = ''  # Recalculate only when the replacement pack is reliable.
            row['lineage'][field] = '人工更正货号或终端客户后重新核对最新排期唯一历史值'


def refresh_cartons(row):
    """Keep printed cartons when present; mixed units cannot be derived as PCS/Outer."""
    from .customer_order_unified import _number, _number_text
    qty, outer = _number(row.get('quantity')), _number(row.get('units_per_carton'))
    unchanged = qty == _number(row.get('_zuru_source_quantity')) and outer == _number(row.get('_zuru_source_outer'))
    source = row.get('_zuru_source_boxes', '')
    if unchanged and source != '':
        row['carton_count'] = _number_text(_number(source))
    elif row.get('_zuru_special_pack'):
        row['carton_count'] = ''
    else:
        row['carton_count'] = _number_text(qty / outer) if qty is not None and outer is not None and outer > 0 else ''


def finish_row(row):
    from .customer_order_unified import _number, _number_text
    if row.get('_zuru_special_pack') or row.get('target_template') == 'LEDGER_ONLY':
        refresh_cartons(row)
    currency = row.get('_zuru_currency', 'USD')
    price_field, amount_field = 'unit_price_' + currency.lower(), 'amount_' + currency.lower()
    qty, price = _number(row.get('quantity')), _number(row.get(price_field))
    if row.get('po_price_source') and row.get('_po_price_applied'):
        # The template explicitly prices one order quantity unit, including special packs.
        if amount_field in row.get('_po_price_original_amounts', {}):
            row[amount_field] = row['_po_price_original_amounts'][amount_field]
        else:
            row[amount_field] = _number_text(qty * price, 2) if qty is not None and price is not None else ''
            row.setdefault('lineage', {})[amount_field] = row['po_price_source'] + ' · 数量×单价'
        refresh_cny_notice(row)
        return
    if qty != _number(row.get('_zuru_source_quantity')) or price != _number(row.get('_zuru_source_price')):
        if row.get('_zuru_special_pack') or currency == 'CNY':
            row[amount_field] = ''
            row.setdefault('lineage', {})[amount_field] = '数量或单价更正后原金额留空，请核对原单口径及舍入差'
        else:
            row[amount_field] = _number_text(qty * price, 2) if qty is not None and price is not None else ''
            row.setdefault('lineage', {})[amount_field] = '人工更正后的数量×USD单价；原单金额保留在原始PO'
    refresh_cny_notice(row)


def refresh_cny_notice(row):
    for issue in row.get('issues', []):
        if issue['code'] == 'zuru_cny_source':
            price = row.get('unit_price_cny') or '未提供'
            amount = row.get('amount_cny') or '待核对'
            if 'unit_price_cny' in row.get('_po_price_applied', {}):
                amount_basis = '原单金额' if 'amount_cny' in row.get('_po_price_original_amounts', {}) else '计算金额'
                issue['message'] = (
                    f'人民币（CNY）单价 {price} 来自 PO 单价参照，{amount_basis} {amount}。'
                    '单独保留在人民币价格明细，美元及港币列不换算。'
                )
            else:
                issue['message'] = (
                    f'原单人民币（CNY）单价：{price}；金额：{amount}。'
                    '单独保留在人民币价格明细，美元及港币列不换算。'
                )


def write_cny_prices(workbook, rows):
    """Keep the fixed USD copy layout; CNY evidence lives in a labelled sheet."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from .customer_order_unified import _number, _excel_value
    rows = [r for r in rows if r.get('_zuru_currency') == 'CNY']
    if not rows:
        return
    # Never overwrite a user-maintained sheet with the same name.
    ws = workbook.create_sheet('ZURU人民币价格明细')
    fields = [('contract_no', 'PO号'), ('reference_no', 'PO号-原单Line'), ('product_no', '完整货号'),
              ('quantity', '数量PCS'), ('unit_price_cny', '单价CNY'), ('amount_cny', '金额CNY'),
              ('source_po_file_name', '来源文件')]
    ws.append([label for _, label in fields])
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='0B5360')
    for number, row in enumerate(rows, 2):
        for col, (field, _) in enumerate(fields, 1):
            cell = ws.cell(number, col)
            if field in {'quantity', 'unit_price_cny', 'amount_cny'}:
                cell.value = _excel_value(_number(row.get(field)))
                cell.number_format = '0.0000##' if field == 'unit_price_cny' else '0.00' if field == 'amount_cny' else '0'
            else:
                cell.value = row.get(field) or None
                if cell.value is not None: cell.data_type = 's'
            cell.alignment = Alignment(wrap_text=True, vertical='center')
    for col in range(1, 8): ws.column_dimensions[get_column_letter(col)].width = 28
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:G{len(rows)+1}'


def write_summary(sheet, number, row):
    """Common summary currency headers are established; no new price columns."""
    from .customer_order_unified import _number, _excel_value
    for column in range(3, 8):
        cell = sheet.cell(number, column)
        if isinstance(cell.value, str):
            cell.data_type = 's'
    # N:O are factory HKD prices, never filled from the PO's USD or history.
    for col in (14, 15):
        sheet.cell(number, col).value = None
    for col, field in ((16, 'unit_price_usd'), (17, 'amount_usd')):
        cell = sheet.cell(number, col)
        cell.value = _excel_value(_number(row.get(field)))
        cell.number_format = '0.0000##' if col == 16 else '0.00'
