"""Read-only supplier Excel comparison: exact paper identity, never amount matching."""

from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
from zipfile import ZipFile
import base64
from hmac import compare_digest
from fastapi import HTTPException
from openpyxl import load_workbook
from app.services import warehouse_operations as wh, semi_fees as fee
from app.services.semi_fee_statements import amount, scope_rows
from app.services.semi_master import catalog

MAX_FILE = 256 * 1024
HEADERS = ('厂区', '加工方编码', '委外单号', '原点收凭证', '原行', '业务日期', '厂方报账金额')
STATUS = {
    'MATCHED': '相符',
    'DIFFERENCE': '金额差异',
    'UNPRICED': '待核价',
    'DISPUTED': '原争议暂挂',
    'MISSING': '厂方未报',
    'DUPLICATE': '厂方原表重复',
    'AMBIGUOUS': '系统同号多行，不能猜匹配',
    'WRONG_FACTORY': '非本厂区',
    'WRONG_PROCESSOR': '非所选加工方',
    'OUT_OF_PERIOD': '不在实际截止范围',
    'INACTIVE': '原行已经确认或冲销',
    'UNKNOWN': '未匹配原单/凭证/行号/日期',
    'INVALID': '原表资料或金额无效',
}


def fail(message):
    raise HTTPException(422, message)


def text(cell):
    if cell.data_type in ('f', 'e'):
        raise ValueError('公式或错误单元格须由厂方提供明确原值')
    v = cell.value
    if v is None:
        return ''
    if isinstance(v, bool):
        raise ValueError('标识不能为布尔值')
    fmt = getattr(cell, 'number_format', '')
    if isinstance(v, (int, float)) and fmt and fmt.strip('0') == '':
        if int(v) != v:
            raise ValueError('标识不能为小数')
        return str(int(v)).zfill(len(fmt))
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def raw_text(cell):
    try:
        return text(cell)
    except ValueError:
        return str(cell.value or '')


def raw_amount(cell):
    if cell.data_type in ('f', 'e') or isinstance(cell.value, bool) or cell.value is None:
        raise ValueError('须填明确金额，空白或公式不作原报数')
    try:
        return amount(str(cell.value).strip())
    except HTTPException:
        raise ValueError('金额无效，须明确人民币分') from None


def read_sheet(content, filename):
    if not filename.lower().endswith('.xlsx') or not content or len(content) > MAX_FILE:
        fail('只接受不超过256 KiB的 .xlsx 厂方明细文件')
    try:
        with ZipFile(BytesIO(content)) as z:
            if len(z.infolist()) > 128 or sum(i.file_size for i in z.infolist()) > 8 * 1024 * 1024:
                fail('Excel展开过大')
        wb = load_workbook(BytesIO(content), read_only=False, data_only=False, keep_links=False)
        if len(wb.worksheets) != 1:
            fail('请提供单张厂方账单工作表（不可忽略其他页）')
        ws = wb.worksheets[0]
        if ws.max_row is None or ws.max_column is None or ws.max_row > 1003 or ws.max_column > 7:
            fail('最多1000笔、7列，不忽略附加行列')
        first = next(ws.iter_rows(min_row=1, max_row=1, max_col=7))
        second = next(ws.iter_rows(min_row=2, max_row=2, max_col=7))
        third = next(ws.iter_rows(min_row=3, max_row=3, max_col=7))
        if (
            text(first[0]) != '账单号'
            or text(second[0]) != '厂方总计'
            or any(c.value is not None for c in (*first[2:], *second[2:]))
            or tuple(text(c) for c in third) != HEADERS
        ):
            fail('请按账单模板：第1行账单号，第2行厂方总计，第3行7项原始明细表头')
        number = text(first[1])
        total = raw_amount(second[1])
        if not number or len(number) > 128:
            fail('原账单号不能为空且不超过128字符')
        rows = []
        for n, cells in enumerate(ws.iter_rows(min_row=4, max_col=7), 4):
            if all(c.value is None for c in cells):
                continue
            values = [raw_text(c) for c in cells]
            err = ''
            try:
                fields = [text(c) for c in cells[:5]]
                day = cells[5].value
                if cells[5].data_type in ('f', 'e'):
                    raise ValueError('业务日期无效')
                day = (
                    (day.date() if isinstance(day, datetime) else day).isoformat()
                    if isinstance(day, date)
                    else text(cells[5])
                )
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError('业务日期须YYYY-MM-DD')
                if not all(fields[:4]) or any(len(s) > 128 for s in fields):
                    raise ValueError('厂区、加工方、委外单、原凭证须明确')
                value = raw_amount(cells[6])
            except (ValueError, OverflowError) as e:
                fields = values[:5]
                day = values[5]
                err = str(e) or '标识或业务日期无效'
                try:
                    value = raw_amount(cells[6])
                except ValueError:
                    value = None
            rows.append(
                dict(
                    row=n,
                    factory=fields[0],
                    processor_code=fields[1],
                    task_no=fields[2],
                    source_no=fields[3],
                    source_line=fields[4],
                    business_date=day,
                    supplier_amount=value,
                    original=values,
                    error=err,
                )
            )
        if not rows:
            fail('厂方账单无明细')
        return number, total, ws.title, rows
    except HTTPException:
        raise
    except Exception:
        fail('无法读取厂方 Excel 或原表总计/表头无效，未写入核对记录')
    finally:
        if 'wb' in locals():
            wb.close()


FACTORY_LABEL = '华康 C'


def _factory_key(label):
    # Keep the supplier's original cells intact. Both approved names identify
    # the same factory for matching *and* duplicate detection.
    if wh.FACTORY == 'huakang-c' and label in (FACTORY_LABEL, '华康C'):
        return wh.FACTORY
    return label


def preview(db, actor, entries, processor, start, end, revision, filename, content):
    try:
        if not processor or date.fromisoformat(start) > date.fromisoformat(end):
            raise ValueError
    except ValueError:
        fail('必须选择单一加工方及合法起止日期')
    if revision != wh.ledger_sequence(db, 'semi'):
        raise HTTPException(409, '费用核对版本已变化，请刷新')
    party = next(
        (p for p in catalog(db) if p['id'] == processor and p.get('partner_type') == 'EXTERNAL_PROCESSOR'),
        None,
    )
    if not party:
        fail('请选择本厂有效加工方')
    filename = PurePath(filename.replace(chr(92), '/')).name[:160]
    number, total, sheet, rows = read_sheet(content, filename)
    all_lines = fee.projected(entries)
    current = scope_rows(entries, processor, start, end)

    def identity(r):
        return tuple(r[k] for k in ('task_no', 'source_no', 'source_line', 'business_date'))

    def raw_key(r):
        return (_factory_key(r['factory']), r['processor_code'], *identity(r))

    keys = Counter(raw_key(r) for r in rows)
    index = {}
    for r in all_lines:
        if r['processor_id'] == processor:
            index.setdefault(identity(r), []).append(r)
    current_ids = {r['id'] for r in current}
    used = set()

    def flag(row, status, reason=''):
        row.update(status=status, reason=reason or STATUS[status])

    for row in rows:
        if row['error']:
            flag(row, 'INVALID', row['error'])
            continue
        if _factory_key(row['factory']) != wh.FACTORY:
            flag(row, 'WRONG_FACTORY')
            continue
        if row['processor_code'] != party['code']:
            flag(row, 'WRONG_PROCESSOR')
            continue
        found = index.get(identity(row), [])
        # Manual bills and Excel must apply the same scope. Only an exact,
        # still-open agreed credit is eligible before the selected start.
        if not start <= row['business_date'] <= end and not any(r['id'] in current_ids for r in found):
            flag(row, 'OUT_OF_PERIOD')
            continue
        if keys[raw_key(row)] > 1:
            flag(row, 'DUPLICATE')
            continue
        if len(found) > 1:
            flag(row, 'AMBIGUOUS')
            continue
        if not found:
            flag(row, 'UNKNOWN')
            continue
        line = found[0]
        if line['id'] not in current_ids:
            flag(row, 'INACTIVE')
            continue
        if Decimal(row['supplier_amount']) < 0 and line['kind'] != 'DEDUCTION':
            flag(row, 'INVALID', '正常加工费不能为负')
            continue
        row.update(
            id=line['id'], system_amount=line['amount'], system_quantity=line['quantity'], unit=line['unit']
        )
        used.add(line['id'])
        flag(
            row,
            'DISPUTED'
            if line['disputed']
            else 'UNPRICED'
            if line['amount'] is None
            else 'MATCHED'
            if Decimal(row['supplier_amount']) == Decimal(line['amount'])
            else 'DIFFERENCE',
        )
    missing = [
        dict(
            id=r['id'],
            task_no=r['task_no'],
            source_no=r['source_no'],
            source_line=r['source_line'],
            business_date=r['business_date'],
            system_amount=r['amount'],
            status='MISSING',
            reason=STATUS['MISSING'],
        )
        for r in current
        if r['id'] not in used
    ]
    summed = sum(
        (Decimal(r['supplier_amount']) for r in rows if r['supplier_amount'] is not None), Decimal(0)
    )
    total_ok = all(r['supplier_amount'] is not None for r in rows) and summed == Decimal(total)
    unresolved = [r for r in rows if 'id' not in r]
    out = dict(
        filename=filename,
        sheet=sheet,
        sha256=sha256(content).hexdigest(),
        source_no=number,
        supplier_total=total,
        detail_total=format(summed, 'f'),
        total_ok=total_ok,
        rows=rows,
        missing=missing,
        unresolved_count=len(unresolved),
        unresolved_total=format(
            sum(
                (Decimal(r['supplier_amount']) for r in unresolved if r['supplier_amount'] is not None),
                Decimal(0),
            ),
            'f',
        ),
        can_save=bool(current) and total_ok and not unresolved,
        revision=revision,
        processor_id=processor,
        date_from=start,
        date_to=end,
    )
    return {**out, 'token': wh.digest(['SUPPLIER_BILL', str(actor.id), out])}


def verify(db, actor, entries, p):
    evidence = p.supplier_import
    try:
        content = base64.b64decode(evidence.content_base64, validate=True)
    except Exception:
        fail('原厂方文件无法解码，请重新上传')
    result = preview(
        db,
        actor,
        entries,
        p.processor_id,
        p.date_from,
        p.date_to,
        p.expected_revision,
        evidence.filename,
        content,
    )
    if not compare_digest(result['token'], evidence.token):
        raise HTTPException(409, '原预览身份、范围、文件或版本已变化，请重新预览')
    if not result['can_save']:
        raise HTTPException(409, '原表有异常未匹配/总额未核平，请向厂方核实后重传完整原表')
    if p.source_no != result['source_no'] or Decimal(amount(p.supplier_total)) != Decimal(
        result['supplier_total']
    ):
        fail('原表账单号或厂方总计与核对草稿不一致')
    expected = {r['id']: r['supplier_amount'] for r in result['rows']}
    for l in p.statement_lines:
        v = amount(l.supplier_amount) if l.supplier_amount not in (None, '') else None
        if v != expected.get(l.id):
            fail('原报账金额不得改写；请核实原表或取消导入再手工核对')
    result.pop('token')
    return {**result, 'content_base64': evidence.content_base64}


def public(evidence):
    return {k: v for k, v in evidence.items() if k != 'content_base64'}


def template():
    from openpyxl import Workbook

    w = Workbook()
    s = w.active
    s.title = '厂方原报'
    s.append(['账单号', ''])
    s.append(['厂方总计', None])
    s.append(HEADERS)
    from openpyxl.utils import get_column_letter

    for i in range(1, 8):
        s.column_dimensions[get_column_letter(i)].width = 22
        if i < 7:
            s.column_dimensions[get_column_letter(i)].number_format = '@'
    from openpyxl.comments import Comment

    for cell, note in (
        ('B1', '填写厂方原账单号。单号、凭证号和行号请保留前导零。'),
        ('B2', '填写原报总额，须与明细合计一致。请填明确金额，不使用公式。'),
        ('A3', '填写华康 C。'),
        ('B3', '按往来单位中该加工厂的编码填写。'),
        ('D3', '填写原点收单号。约定抵扣填抵扣凭证号，返修填回仓凭证号。'),
        ('E3', '与原凭证行号一致。抵扣无行号时留空。'),
        ('F3', '填写实际业务日期（年-月-日）。未扣的已约定赔偿保留原日期。'),
        ('G3', '原报金额精确到分，明确免费填 0，抵扣填负数。'),
    ):
        s[cell].comment = Comment(note, '半成品仓')
    s.column_dimensions['G'].number_format = '#,##0.00'
    s['B2'].number_format = '#,##0.00'
    s.freeze_panes = 'A4'
    f = BytesIO()
    w.save(f)
    return f.getvalue()
