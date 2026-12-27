"""One append-only supplier bill, all in-scope rows visible; no payment access."""

from decimal import Decimal, InvalidOperation
from datetime import date
from fastapi import HTTPException
from app.services import semi_fees as fee
from app.services.semi_inventory_ledger import locked_months, prevent_locked

Z = Decimal(0)
PAYABLE_STATUSES = frozenset({'MATCHED', 'EXCESS_DISPUTED', 'EXCESS_RESOLVED'})


def amount(v):
    try:
        d = Decimal(v)
        if not d.is_finite() or d.as_tuple().exponent < -2 or abs(d) > Decimal('1000000000'):
            raise ValueError
        return format(d.quantize(Decimal('.01')), 'f')
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(422, '账单金额须是明确的人民币金额，空白表示未核对') from None


def scope_rows(entries, party, start, end):
    # A negotiated, still-uncollected credit is visible on the next applicable
    # processor bill; do not hide it merely by selecting a later start date.
    rows = fee.select_rows(fee.projected(entries), party, '', end)
    return [
        r
        for r in rows
        if (
            r['business_date'] >= start
            or r['kind'] == 'DEDUCTION'
            and r.get('deduction_disposition') == 'AGREED_UNCOLLECTED'
        )
        and not r['reversed']
        and r['kind'] not in ('REVERSAL', 'DEDUCTION_REVERSAL')
        and not r['confirmed']
    ]


def fact(r):
    return {
        k: r.get(k)
        for k in (
            'id',
            'task_id',
            'quantity',
            'billable_quantity',
            'amount',
            'rate',
            'quote_id',
            'price_date',
            'business_date',
            'processor_id',
            'kind',
        )
    }


def event_info(entries):
    checks = {}
    confirm = {}
    revoke = {}
    for r in fee.active_fee_rows(entries):
        if r['kind'] == 'SEMI_FEE_STATEMENT_CHECK':
            checks[r['id']] = r
        if r['kind'] == 'SEMI_FEE_STATEMENT_CONFIRM':
            confirm[fee.result(r)['statement_id']] = r
        if r['kind'] == 'SEMI_FEE_STATEMENT_REVOKE':
            revoke[fee.result(r)['confirmation_id']] = r
    return checks, confirm, revoke


def list_statements(entries, processor='', start='', end='', *, scope_ids=None):
    checks, confirms, revokes = event_info(entries)
    if scope_ids is None and (start or end):
        scope_ids = {
            r['id']
            for r in fee.projected(entries)
            if (not start or fee.fee_reporting_date(r) >= start)
            and (not end or fee.fee_reporting_date(r) <= end)
        }
    replacements = {
        fee.result(r)['replaces_statement_id']: key
        for key, r in checks.items()
        if fee.result(r).get('replaces_statement_id')
    }
    out = []
    for id, r in reversed(list(checks.items())):
        data = fee.result(r)
        confirm = confirms.get(id)
        revoked = revokes.get(confirm['id']) if confirm else None
        if processor and data['processor_id'] != processor:
            continue
        ids = {line['id'] for line in data['lines']}
        visible = ids if scope_ids is None else ids & scope_ids
        if not visible:
            continue
        partial = bool(visible != ids or start and data['date_from'] < start or end and data['date_to'] > end)
        accepted = set(fee.result(confirm)['target_ids']) if confirm and not revoked else set()
        scoped_total = sum(
            (
                Decimal(line['amount'])
                for line in data['lines']
                if line['id'] in visible and line['id'] in accepted
            ),
            Z,
        )
        if data.get('supplier_import'):
            from app.services.semi_supplier_bill import public

            data = {**data, 'supplier_import': public(data['supplier_import'])}
        out.append(
            {
                **data,
                'id': id,
                'business_date': r['business_date'],
                'actor_name': r['actor_name'],
                'status': 'REVOKED' if revoked else 'CONFIRMED' if confirm else 'CHECKED',
                'confirmation_id': confirm['id'] if confirm else '',
                'confirmed_amount': fee.result(confirm)['confirmed_amount'] if confirm else '',
                'partial_scope': partial,
                'scope_confirmed_amount': format(scoped_total, '.2f'),
                'scope_count': len(visible),
                'revoke_id': revoked['id'] if revoked else '',
                'replaced_by': replacements.get(id, ''),
            }
        )
    return out


def latest(entries, ids):
    return max(
        [
            e['business_date']
            for e in fee.active_fee_rows(entries)
            if fee.result(e).get('target_id') in ids
            or set(fee.result(e).get('target_ids', [])) & ids
            or any(material_line['id'] in ids for material_line in fee.result(e).get('lines', []))
        ],
        default='',
    )


def guard_statement_dates(locks, rows, start):
    """Only a later, open bill may use a prior agreed and uncollected credit.

    No change to the underlying agreement or a signed bill.  Ordinary fee
    lines, corrections and revocations retain the original lock checks.
    """
    through = max(locks, default='')
    for row in rows:
        is_credit = (
            row['kind'] == 'DEDUCTION'
            and row.get('deduction_disposition') == 'AGREED_UNCOLLECTED'
            and not row['confirmed']
            and not row['reversed']
            and Decimal(row['amount']) < 0
            and row['business_date'] < start
            and start[:7] > through
        )
        if not is_credit:
            prevent_locked(locks, row['business_date'])


def prepare(entries, p, day):
    locks = locked_months(entries.values())
    prevent_locked(locks, day)
    checks, confirmed, revoked = event_info(entries)
    if p.action == 'STATEMENT_CHECK':
        if (
            not p.processor_id
            or not p.date_from
            or not p.date_to
            or not p.source_no
            or p.supplier_total == ''
        ):
            raise HTTPException(422, '须明确单一加工方、账单编号、起止业务日期及供应商总额')
        try:
            if date.fromisoformat(p.date_from) > date.fromisoformat(p.date_to) or p.date_to > day:
                raise ValueError
        except ValueError:
            raise HTTPException(422, '账单起止及实际截止日不合法')
        candidates = scope_rows(entries, p.processor_id, p.date_from, p.date_to)
        if not candidates:
            raise HTTPException(409, '该加工厂范围无尚未确认明细')
        supplied = {r.id: r for r in p.statement_lines}
        if len(supplied) != len(p.statement_lines) or set(supplied) != {r['id'] for r in candidates}:
            raise HTTPException(409, '账单必须列全本范围尚未确认的有效明细（争议/未核价亦须列出），请刷新')
        if day < max(latest(entries, set(supplied)), max(r.get('price_date', '') for r in candidates)):
            raise HTTPException(409, '日期早于原核对动作')
        guard_statement_dates(locks, candidates, p.date_from)
        rows = []
        for r in candidates:
            raw = supplied[r['id']]
            if r.get('disputed') and not raw.disputed:
                raise HTTPException(409, '原争议须由有权人员解除，整张核对不能绕过既有暂挂')
            if raw.disputed and not raw.reason:
                raise HTTPException(422, '请填写争议依据')
            value = amount(raw.supplier_amount) if raw.supplier_amount not in (None, '') else None
            if value is not None and Decimal(value) < 0 and r['kind'] != 'DEDUCTION':
                raise HTTPException(422, '供应商加工费不可为负数')
            agreed = amount(raw.agreed_amount) if raw.agreed_amount is not None else None
            if agreed is not None:
                if (
                    not raw.disputed
                    or not raw.reason
                    or r['kind'] != 'NORMAL'
                    or r['amount'] is None
                    or Decimal(agreed) != Decimal(r['amount'])
                    or Decimal(agreed) <= 0
                    or value is None
                    or Decimal(value) <= Decimal(agreed)
                ):
                    raise HTTPException(422, '仅普通加工费多报可凭依据认可原应核金额，只暂挂多报差额')
                if r.get('disputed') and (not r.get('held_excess') or r.get('supplier_amount') != value):
                    raise HTTPException(409, '已有争议不能通过重新填报缩小范围，请先核实原争议')
            status = (
                'EXCESS_DISPUTED'
                if agreed is not None
                else 'DISPUTED'
                if raw.disputed
                else 'UNPRICED'
                if r['amount'] is None
                else 'UNMATCHED'
                if value is None
                else 'MATCHED'
                if Decimal(value) == Decimal(r['amount'])
                else 'DIFFERENCE'
            )
            rows.append(
                {
                    **fact(r),
                    'source_no': r['source_no'],
                    'source_line': r['source_line'],
                    'task_no': r['task_no'],
                    'supplier_amount': value,
                    **(
                        dict(
                            agreed_amount=agreed, held_excess=format(Decimal(value) - Decimal(agreed), '.2f')
                        )
                        if agreed is not None
                        else {}
                    ),
                    'disputed': raw.disputed,
                    'reason': raw.reason,
                    'status': status,
                }
            )
        total = amount(p.supplier_total)
        if Decimal(total) != sum(
            (Decimal(r['supplier_amount']) for r in rows if r['supplier_amount'] is not None), Z
        ):
            raise HTTPException(422, '供应商账单总额必须等于逐行原报账之和（未报账不可默认为0）')
        # Same invoice/range may be rechecked only when previous check is invalid or whole prior confirmation was revoked.
        for id, e in checks.items():
            d = fee.result(e)
            old = confirmed.get(id)
            if (
                d['processor_id'] == p.processor_id
                and d['source_no'] == p.source_no
                and old
                and old['id'] not in revoked
            ):
                # A remaining dispute can be separately settled against the same paper, never confirm same row twice.
                if set(fee.result(old)['target_ids']) & set(supplied):
                    raise HTTPException(409, '该账单已有有效确认，请核对原版')
        return dict(
            reason=p.reason,
            business_date=day,
            processor_id=p.processor_id,
            date_from=p.date_from,
            date_to=p.date_to,
            source_no=p.source_no,
            supplier_total=total,
            lines=rows,
            target_ids=list(supplied),
            checked_revision=p.expected_revision,
        )
    if p.action == 'STATEMENT_CONFIRM':
        e = checks.get(p.target_id)
        if not e or p.target_id in confirmed:
            raise HTTPException(409, '无待确认完整账单或原单已处理')
        d = fee.result(e)
        candidates = scope_rows(entries, d['processor_id'], d['date_from'], d['date_to'])
        by = {r['id']: r for r in candidates}
        if set(by) != {r['id'] for r in d['lines']}:
            raise HTTPException(409, '原账单范围已有变化，请重新统一核对')
        if day < e['business_date'] or day < latest(entries, set(by)):
            raise HTTPException(409, '确认日期早于原账单或核对动作')
        guard_statement_dates(locks, candidates, d['date_from'])
        accepted = []
        for row in d['lines']:
            r = by[row['id']]
            if (
                fact(r) != {k: row[k] for k in fact(r)}
                or r['statement_check_id'] != e['id']
                or r.get('supplier_amount') != row['supplier_amount']
                or bool(r['disputed']) != row['disputed']
                or r.get('held_excess') != row.get('held_excess')
                or r.get('agreed_amount') != row.get('agreed_amount')
            ):
                raise HTTPException(409, '费用、原单或核对已变化，请重新形成整张账单')
            if row['status'] in PAYABLE_STATUSES:
                # The confirmed amount always comes from the original fee.
                # An excess claim never creates a new payable or a stock entry.
                accepted.append(r)
        if not accepted:
            raise HTTPException(409, '整张账单无已核对且相符的可确认行')
        return {
            **{k: d[k] for k in ('source_no', 'processor_id', 'date_from', 'date_to', 'supplier_total')},
            'reason': p.reason,
            'business_date': day,
            'statement_id': e['id'],
            'target_ids': [r['id'] for r in accepted],
            'confirmed_amount': format(sum((Decimal(r['amount']) for r in accepted), Z), 'f'),
            'lines': d['lines'],
        }
    if p.action == 'STATEMENT_REVOKE':
        match = next((e for e in confirmed.values() if e['id'] == p.target_id), None)
        if not match or match['id'] in revoked:
            raise HTTPException(409, '找不到有效整张确认版本')
        if not p.unsettled_unpaid or not p.source_no:
            raise HTTPException(422, '请先向财务核实未付款、未结账，并记录真实核实依据')
        d = fee.result(match)
        ids = set(d['target_ids'])
        lines = {r['id']: r for r in fee.projected(entries)}
        if day < match['business_date'] or day < latest(entries, ids):
            raise HTTPException(409, '撤销日期早于原确认或后续核对')
        if any(
            id not in lines or lines[id]['statement_confirm_id'] != match['id'] or lines[id]['reversed']
            for id in ids
        ):
            raise HTTPException(409, '原确认行已发生变化，请财务核对')
        prevent_locked(locks, *(lines[id]['business_date'] for id in ids))
        return dict(
            reason=p.reason,
            business_date=day,
            processor_id=d['processor_id'],
            confirmation_id=match['id'],
            statement_id=d['statement_id'],
            target_ids=d['target_ids'],
            source_no=p.source_no,
            unsettled_unpaid=True,
            previous_confirmed_amount=d['confirmed_amount'],
        )
    raise HTTPException(422, '未知账单操作')


def export_versions(book, report):
    """One line per supplier statement version. Superseded amounts are never payable."""
    bills = report.get('statements', [])
    if not bills:
        return
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    names = {row['processor_id']: row.get('processor') for row in report['rows']}
    sheet = book.create_sheet('账单版本')
    sheet.append(
        [
            '加工厂',
            '账单号',
            '版本',
            '状态',
            '起始日',
            '截止日',
            '厂方报账（元）',
            '核对时确认（元）',
            '本版有效应付（元）',
            '明细笔数',
            '核对日',
            '核对人',
            '核对依据',
            '本期有效应付（元）',
            '金额范围',
        ]
    )
    labels = {'CONFIRMED': '已确认', 'REVOKED': '已撤销', 'CHECKED': '已核对'}
    for bill in bills:
        amount = Decimal(bill['confirmed_amount']) if bill.get('confirmed_amount') else None
        status = '已被新版替代' if bill.get('replaced_by') else labels.get(bill['status'], '待核')
        payable = amount if bill['status'] == 'CONFIRMED' and not bill.get('replaced_by') else None
        # A repeat check of the same supplier paper can settle an independent
        # held portion. Only an explicit replacement forms a version series.
        version = (
            bill.get('statement_version', 1)
            if bill.get('replaces_statement_id') or bill.get('replaced_by')
            else None
        )
        sheet.append(
            [
                names.get(bill['processor_id']),
                bill['source_no'],
                version,
                status,
                bill['date_from'],
                bill['date_to'],
                Decimal(bill['supplier_total']),
                amount,
                payable,
                len(bill['lines']),
                bill['business_date'],
                bill.get('actor_name'),
                bill.get('reason'),
                Decimal(bill.get('scope_confirmed_amount') or payable or 0) if payable is not None else None,
                '跨期整单仅供核对，按本期金额汇总' if bill.get('partial_scope') else '完整账单',
            ]
        )
    sheet.freeze_panes = 'C2'
    sheet.auto_filter.ref = sheet.dimensions
    for index, width in enumerate((26, 24, 9, 19, 14, 14, 20, 22, 22, 12, 14, 18, 52, 24, 40), 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for row in sheet:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = 's'
            if cell.row == 1:
                cell.fill = PatternFill('solid', fgColor='116256')
                cell.font = Font(color='FFFFFF', bold=True)
            elif 7 <= cell.column <= 9 or cell.column == 14:
                cell.number_format = '#,##0.00;[Red]-#,##0.00;0.00'
            elif cell.column in (1, 2, 12, 13):
                cell.alignment = Alignment(wrap_text=True, vertical='top')
