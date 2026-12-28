"""Read-only comparison. An uploaded statement can never create a receipt or a fee."""
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from app.services.fabric_subcontract import require

FIELDS = {'订单号': 'order_id', '货号': 'article_no', '物料编码': 'item_code', '送货单号': 'voucher',
          '计费数量': 'quantity', '计价单位': 'unit', '含税单价': 'unit_price', '最低消费': 'minimum', '金额': 'amount'}
INPUT_FIELDS = {**FIELDS, 'FKB 全号': 'fkb_no', '追溯编号': 'id', '费用项目': 'kind'}
ALIASES = {'委外单号': '订单号', '委外订单号': '订单号', '单价': '含税单价', '单位': '计价单位',
           '数量': '计费数量', '本月送货数': '计费数量', '请款金额': '金额', '应付金额': '金额', '月总额': '金额',
           '物料编号': '物料编码', '送货单': '送货单号'}
NAMES = {'NORMAL': '正常加工', 'MINIMUM': '最低消费补差', 'REWORK': '返工', 'REMAKE': '重做',
         'DEDUCTION': '赔偿扣款', 'REVERSAL': '原单冲回'}


def export(view):
    book = Workbook()
    sheet = book.active
    sheet.title = '应付明细'
    sheet.freeze_panes = 'B2'
    sheet.append([*FIELDS, '费用项目', '业务日期', '实收数量', '实收单位', '追溯编号', '跨期', '依据', 'FKB 全号', '工程单号'])
    for row in view['lines']:
        sheet.append([*(row.get(k) for k in FIELDS.values()), NAMES[row['kind']], row['business_date'],
                      row.get('physical_quantity'), row.get('physical_unit'), row['id'],
                      '转入' if row.get('carried') else '', row.get('reason'), row.get('fkb_no'), row.get('source_no')])
    sheet.auto_filter.ref = sheet.dimensions
    cover = book.create_sheet('对账确认')
    cover.append(['加工厂', '起始日', '截止日', '应付人民币', '确认单号', '确认人', '对账依据'])
    cover.append([view['processor_name'], view['start'], view['through'], view['payable'] or '待核',
                  view.get('id', '未确认'), view.get('actor'), view.get('evidence')])
    for tab in book:
        for column in tab.columns:
            head = column[0]
            tab.column_dimensions[head.column_letter].width = min(48, max(15, max(len(str(c.value or '')) for c in column) + 5))
            head.fill = PatternFill('solid', fgColor='174B57')
            head.font = Font(bold=True, color='FFFFFF')
            for cell in column[1:]:
                if cell.value is not None and head.value in {'金额', '含税单价', '最低消费', '计费数量', '实收数量', '应付人民币'}:
                    if cell.value != '待核' and len(str(cell.value).replace('.', '')) <= 15:
                        cell.value = Decimal(cell.value)
                elif cell.value is not None:
                    cell.data_type = 's'
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def rows_of(content):
    require(0 < len(content) <= 5_000_000, '请选择 5 MB 以内的 xlsx 账单')
    try:
        with ZipFile(BytesIO(content)) as archive:
            require(len(archive.infolist()) <= 300 and sum(i.file_size for i in archive.infolist()) <= 30_000_000,
                    '表格内容过大，请按账期拆分')
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            sheet = book.worksheets[0]
            require((sheet.max_column or 0) <= 64 and (sheet.max_row or 0) <= 5100, '账单范围过大，请精简首表')
            sheet.reset_dimensions()
            mapping, result = {}, []
            for index, row in enumerate(sheet.iter_rows(), 1):
                require(index <= 5100 and len(row) <= 64, '账单范围过大，请精简首表')
                cells = ['' if c.value is None else str(c.value).strip() for c in row]
                if not any(cells):
                    continue
                if not mapping:
                    headers = [ALIASES.get(v, v) for v in cells]
                    if '金额' not in headers:
                        continue
                    for i, key in enumerate(headers):
                        if key in INPUT_FIELDS:
                            require(INPUT_FIELDS[key] not in mapping, '表头重复，请仅保留一组对账列')
                            mapping[INPUT_FIELDS[key]] = i
                    continue
                fields = {k: cells[i] for k, i in mapping.items() if i < len(cells) and cells[i]}
                require(fields.get('amount'), f'第 {index} 行缺金额，请先核对表头或空行')
                require(all(row[i].data_type not in {'f', 'e'} for i in mapping.values() if i < len(row)),
                        f'第 {index} 行请使用已确认的数值，不能直接核对公式或错误值')
                for key in ('amount', 'quantity', 'unit_price', 'minimum'):
                    if key in fields:
                        try:
                            value = Decimal(fields[key])
                            if not value.is_finite() or abs(value.adjusted()) > 24 or len(fields[key]) > 32:
                                raise InvalidOperation
                        except InvalidOperation:
                            raise HTTPException(422, f'请核对第 {index} 行的数量或金额')
                result.append((index, fields))
            require(result and len(result) <= 5000, '请在首表提供金额列及 1 至 5000 笔数据')
            return result
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, '账单无法读取，请用标准 xlsx 表格') from exc


def compare(view, content):
    rows = rows_of(content)
    matched, checks, seen = set(), [], set()
    identifiers = ('order_id', 'fkb_no', 'article_no', 'item_code', 'voucher')
    key_names = {'order_id':'内部订单号','fkb_no':'FKB 全号','article_no':'货号','item_code':'物料编码','voucher':'送货凭证'}
    kinds = {**{key:key for key in NAMES}, **{label:key for key,label in NAMES.items()}}
    trace_index = {}
    indexes = {field:{} for field in identifiers}
    for row in view['lines']:
        trace_index.setdefault(row['id'], []).append(row)
        for field in identifiers:
            if row.get(field):
                indexes[field].setdefault(row[field], []).append(row)

    # With otherwise identical identifying fields an aggregate can appear once.
    # Multiple differently valued rows require positive proof of which charge
    # they identify; amount alone cannot resolve the pairing.
    def identity(fields):
        return tuple((key, fields[key]) for key in identifiers if key in fields)

    from collections import defaultdict
    untyped = defaultdict(set)
    for _, fields in rows:
        if not fields.get('id') and not fields.get('kind'):
            untyped[identity(fields)].add(Decimal(fields['amount']))

    for index, fields in rows:
        keys = dict(identity(fields))
        trace = fields.get('id')
        project = fields.get('kind')
        kind = kinds.get(project)
        explicit = bool(trace or project)
        detail = explicit or any(key in keys for key in ('article_no', 'item_code', 'voucher'))
        scope = '明细' if detail else '订单合计' if keys else '月总额'
        issues = []
        if trace:
            pool = trace_index.get(trace, [])
            if len(pool) != 1:
                issues.append('追溯编号不存在或不唯一，请人工核对')
        else:
            anchored = [indexes[key].get(value, []) for key, value in keys.items()
                        if key in ('order_id', 'fkb_no', 'voucher')]
            if anchored:
                pool = min(anchored, key=len)
                if not pool and any(anchored) and len(keys) > 1:
                    issues.append('单号或送货凭证相互冲突，请人工核对')
            elif len(rows) == 1 and scope == '月总额':
                pool = view['lines']
            else:
                pool = []
                issues.append('单号或送货依据不足，请人工核对')
            if keys and not (keys.get('order_id') or keys.get('fkb_no') or (keys.get('voucher') and keys.get('item_code'))):
                issues.append('缺少订单号、FKB 全号或送货凭证与物料的组合，请人工核对')
        if project and kind is None:
            issues.append('费用项目未识别，请人工核对')
        candidates = [r for r in pool if all(r.get(k) == v for k,v in keys.items())]
        if pool and not candidates and keys:
            issues.append('原单标识冲突：'+ '、'.join(key_names[k] for k in keys) +'，请人工核对')
        if kind:
            filtered = [r for r in candidates if r['kind'] == kind]
            if candidates and not filtered:
                issues.append('费用项目与原记录冲突，请人工核对')
            candidates = filtered
        signature = tuple(sorted(fields.items()))
        if signature in seen:
            issues.append('疑似重复行')
        seen.add(signature)
        if any(r['id'] in matched for r in candidates):
            issues.append('重复配对，请核对汇总行')
        if not candidates and not issues:
            issues.append('本期未找到对应费用，请核对送货与点收日期')
        if explicit and len(candidates) > 1:
            issues.append('多笔费用仍同号，请提供原追溯编号或人工核对')
        if keys.get('fkb_no') and not keys.get('order_id') and len({r['order_id'] for r in candidates}) > 1:
            issues.append('FKB 全号对应多张内部单，请人工核对')
        if detail and len({(r['order_id'], r['output_id']) for r in candidates}) > 1:
            issues.append('存在不同订单或货号，请人工拆分')
        if not explicit and len(candidates) > 1 and len(untyped[identity(fields)]) > 1:
            issues.append('同一单据分列多笔金额，缺少费用项目或追溯编号，请人工核对')
        total = None
        if candidates and not issues:
            if any(r['amount'] is None for r in candidates):
                issues.append('含有待核费用')
            else:
                total = sum((Decimal(r['amount']) for r in candidates), Decimal(0))
                if total != Decimal(fields['amount']):
                    issues.append('金额不符')
            charges = candidates if explicit else [r for r in candidates if r['kind'] != 'MINIMUM']
            if not explicit and 'quantity' in fields and any(r['kind'] == 'MINIMUM' for r in candidates) and Decimal(fields['quantity']) == 1:
                issues.append('可能按一次低消列账，请核对实物数量')
            else:
                if 'quantity' in fields and (len({r['unit'] for r in charges}) != 1 or
                        sum((Decimal(r['quantity'] or '0') for r in charges), Decimal(0)) != Decimal(fields['quantity'])):
                    issues.append('计费数量不符')
                for column in ('unit_price', 'minimum'):
                    if column in fields and any(r.get(column) is None or Decimal(r[column]) != Decimal(fields[column]) for r in charges):
                        issues.append('单价不符' if column == 'unit_price' else '最低消费不符')
                if 'unit' in fields and any(r['unit'] != fields['unit'] for r in charges):
                    issues.append('单位不符')
            matched.update(r['id'] for r in candidates)
        checks.append(dict(row=index, scope=scope, supplier=fields, system=None if total is None else str(total), issues=issues))
    return dict(preview_hash=view['preview_hash'], checks=checks,
                missing=[r['id'] for r in view['lines'] if r['id'] not in matched])
