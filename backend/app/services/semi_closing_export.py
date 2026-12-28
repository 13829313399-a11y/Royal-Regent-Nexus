"""Native Excel exports of the same filtered monthly snapshot served to the page."""

from collections import defaultdict
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


MONTHLY_METRICS = dict(
    opening='期初', inbound='本期入库', outbound='本期出库', adjustment='盘点调整', closing='期末'
)
TASK_METRICS = dict(
    sent='累计发出',
    consumed='累计核销投入',
    returned='累计原物料退回',
    pending='待核销投入',
    settled_difference='已结投入差',
    planned='计划产出',
    received='累计回货',
    extra='累计超收',
    pending_output='待回产出',
    settled_output_difference='已结产出差',
    arrived_pending='到厂待点收',
    month_sent='本月发出',
    month_consumed='本月核销投入',
    month_returned='本月原物料退回',
    month_received='本月回货',
)
REWORK_METRICS = dict(
    sent='累计送修',
    returned_normal='累计修好回仓',
    returned_defect='累计仍不良回仓',
    short='累计结案少回',
    pending='在修待回',
    month_sent='本月送修',
    month_returned_normal='本月修好回仓',
    month_returned_defect='本月仍不良回仓',
    month_short='本月结案少回',
)


def sheet(book, name, columns):
    current = book.create_sheet(name)
    current.append(columns)
    current.freeze_panes = 'C2'
    for cell in current[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='11675D')
        cell.alignment = Alignment(wrap_text=True, vertical='center')
        current.column_dimensions[cell.column_letter].width = max(14, len(cell.value) * 2 + 5)
    current.row_dimensions[1].height = 27
    return current


def write_row(target, values):
    target.append(values)
    for cell in target[target.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = 's'
            cell.number_format = '@'
        elif isinstance(cell.value, Decimal):
            cell.number_format = '0.######'
    return target.max_row


def values(row, fields):
    return [Decimal(row[key]) if key in row else None for key in fields]


def formula(target, row, column, source, source_column, first, last):
    label = get_column_letter(source_column)
    cell = target.cell(row, column, f"=SUM('{source.title}'!{label}{first}:{label}{last})")
    cell.number_format = '0.######'


def finish(book, reports):
    for report in reports:
        report.auto_filter.ref = report.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def monthly(report):
    book = Workbook()
    book.remove(book.active)
    lines = sheet(
        book,
        '收发存月报',
        [
            '月份',
            '产品编码',
            '产品名称',
            '加工状态',
            '仓库',
            '库存类型',
            '原单位',
            *MONTHLY_METRICS.values(),
            '核对状态',
        ],
    )
    totals = sheet(book, '按原单位汇总', ['库存类型', '原单位', *MONTHLY_METRICS.values()])
    counts = defaultdict(list)
    for row in sorted(
        report['rows'], key=lambda item: (item['bucket_name'], item['unit'], item['item_code'])
    ):
        index = write_row(
            lines,
            [
                report['month'],
                row['item_code'],
                row['item_name'],
                row['process_state'],
                row['warehouse'],
                row['bucket_name'],
                row['unit'],
                *values(row, MONTHLY_METRICS),
                '平账' if row['balanced'] else '待核对',
            ],
        )
        counts[(row['bucket_name'], row['unit'])].append(index)
    for (bucket, unit), indices in counts.items():
        dest = write_row(totals, [bucket, unit])
        for offset in range(len(MONTHLY_METRICS)):
            formula(totals, dest, offset + 3, lines, offset + 8, indices[0], indices[-1])
    write_row(totals, ['说明', report['basis']])
    if report.get('archive_version'):
        write_row(totals, ['签版原件', report['month'], report['archive_version']])
    if 'accounting_basis' in report:
        source = sheet(
            book,
            '归期原始明细',
            [
                '核对月份',
                '产品编码',
                '仓库',
                '加工状态',
                '原单位',
                '凭证',
                '业务动作',
                '实际业务日',
                '登记时间',
                '自然月',
                '原表月份（有据）',
                '系统核算期',
                '归期说明',
                '方向',
                '截账日',
                '数量变化',
                '原凭证序号',
                '关联原单',
            ],
        )
        for row in report['rows']:
            for d in row.get('source_details', []):
                write_row(
                    source,
                    [
                        report['month'],
                        row['item_code'],
                        row['warehouse'],
                        row['process_state'],
                        d['unit'],
                        d['voucher'],
                        d['kind'],
                        d['day'],
                        d.get('recorded_at', ''),
                        d.get('calendar_month', ''),
                        d.get('source_table_month') or '未记录',
                        d.get('accounting_period'),
                        d['period'],
                        d.get('direction'),
                        d.get('cutoff_day') or '自然月',
                        Decimal(d['amount']),
                        d.get('record_sequence'),
                        d.get('original_voucher', ''),
                    ],
                )
        for d in report.get('deferred_movements', []):
            write_row(
                source,
                [
                    report['month'],
                    d['item_code'],
                    d['warehouse'],
                    d['process_state'],
                    d['unit'],
                    d['voucher'],
                    d['kind'],
                    d['day'],
                    d.get('recorded_at', ''),
                    d.get('calendar_month', ''),
                    d.get('source_table_month') or '未记录',
                    d.get('accounting_period'),
                    d['period'],
                    d.get('direction'),
                    d.get('cutoff_day') or '自然月',
                    Decimal(d['amount']),
                    d.get('record_sequence'),
                    d.get('original_voucher', ''),
                ],
            )
        return finish(book, [lines, source])
    return finish(book, [lines])


def reconciliation(report):
    book = Workbook()
    book.remove(book.active)
    tasks = sheet(
        book,
        '加工交接对账',
        [
            '月份',
            '数量分类',
            '加工方',
            '加工任务凭证号',
            '生产单号',
            '产品编码',
            '产品名称',
            '工序',
            '加工状态',
            '原单位',
            *TASK_METRICS.values(),
            '状态',
            '任务来源类型',
            '加工方稳定编码',
        ],
    )
    repairs = sheet(
        book,
        '返修交接对账',
        [
            '月份',
            '承修方',
            '送修凭证号',
            '生产单号',
            '产品编码',
            '产品名称',
            '加工状态',
            '原单位',
            *REWORK_METRICS.values(),
            '状态',
        ],
    )
    totals = sheet(book, '按原单位汇总', ['数量分类', '原单位', '数量项目', '合计'])
    task_rows = []
    for row in report['tasks']:
        task_rows.append(('加工产出', row['unit'], row, row))
        task_rows.extend(('加工投入', group['unit'], row, group) for group in row['inputs'])
    groups = defaultdict(list)
    for group, unit, task, facts in sorted(task_rows, key=lambda row: (row[0], row[1], row[2]['voucher'])):
        index = write_row(
            tasks,
            [
                report['month'],
                group,
                task['counterparty'],
                task['voucher'],
                task['production_no'],
                facts.get('item_code', '原签未记录原料码' if group == '加工投入' else task['item_code']),
                facts.get('item_name', '原签未记录原料名称' if group == '加工投入' else task['item_name']),
                task['purpose'],
                facts['process_state'],
                unit,
                *values(facts, TASK_METRICS),
                ' · '.join(filter(None, (task['status_name'], task.get('closure_basis', '')))),
                {'EXTERNAL': '外发原单', 'INTERNAL': '内部加工'}.get(task.get('task_origin'), '历史未分类'),
                task.get('processor_code', ''),
            ],
        )
        groups[(group, unit)].append(index)
    for (group, unit), indices in groups.items():
        allowed = (
            {
                'planned',
                'received',
                'extra',
                'month_received',
                'pending_output',
                'settled_output_difference',
                'arrived_pending',
            }
            if group == '加工产出'
            else (
                set(TASK_METRICS)
                - {
                    'planned',
                    'received',
                    'extra',
                    'month_received',
                    'pending_output',
                    'settled_output_difference',
                    'arrived_pending',
                }
            )
        )
        for offset, (field, label) in enumerate(TASK_METRICS.items()):
            if field in allowed:
                index = write_row(totals, [group, unit, label])
                formula(totals, index, 4, tasks, offset + 11, indices[0], indices[-1])
    groups.clear()
    for row in sorted(report['reworks'], key=lambda item: (item['unit'], item['voucher'])):
        index = write_row(
            repairs,
            [
                report['month'],
                row['counterparty'],
                row['voucher'],
                row['production_no'],
                row['item_code'],
                row['item_name'],
                row['process_state'],
                row['unit'],
                *values(row, REWORK_METRICS),
                row['status_name'],
            ],
        )
        groups[row['unit']].append(index)
    for unit, indices in groups.items():
        for offset, label in enumerate(REWORK_METRICS.values()):
            index = write_row(totals, ['返修', unit, label])
            formula(totals, index, 4, repairs, offset + 9, indices[0], indices[-1])
    write_row(totals, ['说明', report['basis']])
    if report.get('archive_version'):
        write_row(totals, ['签版原件', report['month'], report['archive_version']])
    return finish(book, [tasks, repairs])
