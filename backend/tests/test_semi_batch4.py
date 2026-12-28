"""Semi month-end reports, native totals and the independent period lock."""

from collections import defaultdict
from decimal import Decimal
import importlib
from io import BytesIO
import re
from uuid import uuid4

from openpyxl import load_workbook

from semi_test_client import login_as
from test_semi_batch3 import (
    action,
    checked,
    content,
    create_count,
    create_count_on,
    lines,
    opening_row,
    template,
    upload,
)
from test_semi_release_import import upload as release_upload, workbook
from test_semi_rework_and_closures import submit
from test_warehouse_operations import payload, post, workspace
from semi_test_client import make_client


URL = '/api/warehouse-operations/semi/closing'
FACTORY = dict(factory_id='huakang-c')
MONTH = '2026-08'
DAY = '2026-08-04'
FIELDS = ('item_code', 'item_name', 'process_state', 'warehouse', 'unit', 'batch_bucket')


def read(client, view, status_code=200, **params):
    return checked(client.get(f'{URL}/{view}', params={**FACTORY, 'month': MONTH, **params}), status_code)


def export(client, view, status=200, **params):
    response = client.get(f'{URL}/{view}/export', params={**FACTORY, 'month': MONTH, **params})
    assert response.status_code == status, response.text
    return load_workbook(BytesIO(response.content)) if status == 200 else response.json()


def add_opening(client, rows, **fields):
    data = content(template(client), rows)
    defaults = {'cutoff_date': '2026-08-01', **fields}
    preview = upload(client, 'preview', data, **defaults)
    return upload(
        client, 'import', data, token=preview['token'], request_id=str(uuid4()), confirmed='true', **defaults
    )


def period(client, operation, status=200, **fields):
    body = {**FACTORY, 'month': MONTH, 'request_id': str(uuid4()), **fields}
    if operation == 'lock' and body['month'] == MONTH and status != 403:
        versions = getattr(client, '_semi_lock_test_versions', {})
        if body['request_id'] not in versions:
            versions[body['request_id']] = read(client, 'records')['verification_version']
            client._semi_lock_test_versions = versions
        body.setdefault('expected_version', versions[body['request_id']])
    if operation == 'unlock' and status != 403:
        selected = next((p for p in read(client, 'records')['periods'] if p['month'] == body['month']), None)
        body.setdefault(
            'expected_lock_version', (selected or {}).get('last_event', {}).get('lock_version', '')
        )
        if status == 200:
            body.update(
                financial_status='UNSETTLED', confirmed_unsettled=True, financial_reference='虚构财务未结凭证'
            )
    return checked(client.post(f'{URL}/{operation}', json=body), status)


def assert_public(value):
    assert not re.search(r'(?:SF|SL|SM|SI)-[\w-]+|\+08:00', str(value))


def formula_value(book, formula):
    result = re.fullmatch(r"=SUM\('([^']+)'!([A-Z]+)([0-9]+):\2([0-9]+)\)", formula)
    assert result, formula
    sheet, column, first, last = result.groups()
    return sum(
        (Decimal(str(book[sheet][f'{column}{row}'].value or 0)) for row in range(int(first), int(last) + 1)),
        Decimal(0),
    )


def test_monthly_rolls_forward_every_pool_and_original_unit(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        receipt = submit(
            client,
            'RECEIPT',
            business_date='2026-07-30',
            item_code='0007',
            item_name='隔离车衣',
            source_no='本月前入库',
            quantity='20',
            lot='0009',
        )
        receipt2 = submit(
            client,
            'RECEIPT',
            business_date='2026-07-30',
            item_code='0008',
            item_name='隔离小件',
            source_no='本月前入库二',
            quantity='8',
            lot='0001',
            unit='套',
        )
        submit(client, 'ISSUE', business_date=DAY, batch_id=receipt['id'], quantity='3')
        issue = submit(client, 'ISSUE', business_date=DAY, batch_id=receipt['id'], quantity='1')
        submit(client, 'CORRECTION', original_id=issue['id'], business_date=DAY)
        transfer_place = checked(
            client.post(
                '/api/warehouse-operations/semi/locations',
                json={
                    **FACTORY,
                    'request_id': str(uuid4()),
                    'expected_revision': 0,
                    'warehouse': '半成品二仓',
                    'code': 'B-01',
                },
            )
        )
        submit(
            client,
            'TRANSFER',
            business_date=DAY,
            batch_id=receipt['id'],
            quantity='4',
            location_id=transfer_place['id'],
        )
        defect = submit(
            client,
            'DEFECT_RETURN',
            lot='0009',
            source_no='演练退回',
            item_code='0007',
            item_name='隔离车衣',
            quantity='7',
            business_date=DAY,
        )
        submit(
            client, 'DEFECT_TO_NORMAL', batch_id=defect['id'], quantity='2', location='A02', business_date=DAY
        )
        submit(client, 'DEFECT_SCRAP', batch_id=defect['id'], quantity='1', business_date=DAY)
        add_opening(
            client,
            [
                opening_row('0001', '0007', '隔离车衣', lot='0010', quantity='2.25'),
                opening_row('0002', '0007', '隔离车衣', lot='0011', quantity='3'),
            ],
        )
        rows = workspace(client, 'semi')['stock']
        extra = next(row for row in rows if row['lot'] == '0011')
        submit(client, 'CORRECTION', business_date=DAY, original_id=extra['id'])
        draft = create_count_on(client, DAY, receipt2['id'], defect['id'])
        action(client, draft, 'POST', business_date=DAY, lines=lines(draft, ['10', '3']))

        result = read(client, 'monthly')
        assert result['anomaly_count'] == 0
        current = defaultdict(Decimal)
        for row in workspace(client, 'semi')['stock']:
            key = (
                row['item_code'],
                row['item_name'],
                row['process_state'],
                row['warehouse_name'],
                row['unit'],
                row['batch_bucket'],
            )
            current[key] += Decimal(row['quantity'])
        assert {
            tuple(r[key] for key in FIELDS): Decimal(r['closing'])
            for r in result['rows']
            if Decimal(r['closing'])
        } == {key: qty for key, qty in current.items() if qty}
        for row in result['rows']:
            start, adds, debits, count, ending = map(
                Decimal, (row[k] for k in ('opening', 'inbound', 'outbound', 'adjustment', 'closing'))
            )
            assert row['balanced'] and start + adds - debits + count == ending
        separate = {r['batch_bucket']: r for r in result['totals'] if r['unit'] == '件'}
        assert separate['NORMAL']['opening_import'] == '2.25'
        assert (separate['NORMAL']['closing'], separate['DEFECT_PENDING']['closing']) == ('21.25', '3')
        assert read(client, 'monthly', warehouse='半成品二仓')['rows'][0]['closing'] == '4'
        report = export(client, 'monthly', version=result['version'])
        assert report.sheetnames == ['收发存月报', '按原单位汇总', '归期原始明细']
        detail = report['收发存月报']
        assert [c.value for c in detail[1]][:7] == [
            '月份',
            '产品编码',
            '产品名称',
            '加工状态',
            '仓库',
            '库存类型',
            '原单位',
        ]
        assert any(c.value == '0007' and c.number_format == '@' for c in detail['B'])
        for row in report['按原单位汇总'].iter_rows(min_row=2):
            if row[0].value == '说明':
                continue
            aggregate = next(
                t for t in result['totals'] if (t['bucket_name'], t['unit']) == (row[0].value, row[1].value)
            )
            formulas = [formula_value(report, cell.value) for cell in row[2:]]
            assert formulas == [
                Decimal(aggregate[k]) for k in ('opening', 'inbound', 'outbound', 'adjustment', 'closing')
            ]
        submit(client, 'REQUEST', business_date=DAY, source_no='变更导出版本')
        assert '刷新' in export(client, 'monthly', 409, version=result['version'])['detail']


def make_processing(client):
    raw = submit(
        client, 'RECEIPT', source_no='加工面料', unit='件', quantity='20', business_date='2026-07-29'
    )
    different = submit(
        client, 'RECEIPT', source_no='加工辅件', unit='袋', quantity='10', business_date='2026-07-29'
    )
    task = submit(
        client,
        'TASK',
        item_code='0021',
        unit='套',
        quantity='6',
        source_no='00042',
        source_line='001',
        business_date='2026-07-29',
    )
    first = submit(
        client,
        'PROCESS_SEND',
        task_id=task['id'],
        batch_id=raw['id'],
        quantity='10',
        business_date='2026-07-30',
    )
    submit(
        client, 'PROCESS_SEND', task_id=task['id'], batch_id=different['id'], quantity='3', business_date=DAY
    )
    submit(
        client,
        'PROCESS_RETURN',
        original_id=first['id'],
        quantity='7',
        consumed_quantity='4',
        business_date=DAY,
    )
    submit(client, 'RETURN', original_id=first['id'], quantity='2', business_date=DAY)
    return raw, task


def test_reconciliation_separates_input_output_and_repair_quantities(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        raw, task = make_processing(client)
        sent = submit(client, 'REWORK_SEND', batch_id=raw['id'], quantity='4', business_date=DAY)
        submit(
            client,
            'REWORK_RETURN',
            original_id=sent['id'],
            quantity='1',
            batch_bucket='DEFECT_PENDING',
            business_date=DAY,
        )
        submit(client, 'REWORK_RETURN', original_id=sent['id'], quantity='1', business_date=DAY)
        result = read(client, 'reconciliation')
        assert_public(result)
        task_line, repair = result['tasks'][0], result['reworks'][0]
        assert (
            task_line['voucher'],
            task_line['received'],
            task_line['extra'],
            task_line['month_received'],
        ) == ('00042 / 001', '7', '1', '7')
        inputs = {r['unit']: r for r in task_line['inputs']}
        assert [inputs['件'][key] for key in ('sent', 'consumed', 'returned', 'pending', 'month_sent')] == [
            '10',
            '4',
            '2',
            '4',
            '0',
        ]
        assert [inputs['袋'][key] for key in ('sent', 'pending', 'month_sent')] == ['3', '3', '3']
        assert [repair[key] for key in ('sent', 'returned_normal', 'returned_defect', 'pending')] == [
            '4',
            '1',
            '1',
            '2',
        ]
        grant = export(client, 'reconciliation', version=result['version'])
        assert grant.sheetnames == ['加工交接对账', '返修交接对账', '按原单位汇总']
        assert (
            grant['加工交接对账']['F2'].value == '0021' and grant['加工交接对账']['F2'].number_format == '@'
        )
        summaries = {}
        for family, unit, label, formula in grant['按原单位汇总'].iter_rows(min_row=2, values_only=True):
            if formula:
                summaries[(family, unit, label)] = formula_value(grant, formula)
        assert summaries[('加工投入', '件', '累计发出')] == 10
        assert summaries[('加工投入', '袋', '累计发出')] == 3
        assert summaries[('加工产出', '套', '累计回货')] == 7
        assert summaries[('返修', '件', '在修待回')] == 2
        for sheet in grant:
            assert_public(list(sheet.values))
        submit(client, 'TASK_CLOSE', confirmed=True, original_id=task['id'], business_date='2026-09-01')
        submit(client, 'REWORK_CLOSE', original_id=sent['id'], business_date='2026-09-01')
        assert read(client, 'reconciliation')['tasks'][0]['status_name'] == '进行中'
        later = read(client, 'reconciliation', month='2026-09', status='CLOSED')
        assert later['tasks'][0]['status_name'] == '已结案' and later['reworks'][0]['short'] == '2'
        export(client, 'reconciliation', 409, version=result['version'])


def test_period_lock_blocks_every_business_write_and_retains_permission_history(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        raw, _ = make_processing(client)
        submit(client, 'PACK_SEND', batch_id=raw['id'], quantity='1', business_date=DAY)
        submit(client, 'DEFECT_RETURN', source_no='独立不良', lot='0009', quantity='1', business_date=DAY)
        standalone = submit(client, 'RECEIPT', source_no='独立期初核对', lot='0008', business_date=DAY)
        draft = create_count_on(client, DAY, standalone['id'])
        draft = action(client, draft, 'SAVE', business_date=DAY, lines=lines(draft, ['2']))
        period(client, 'lock', 409, confirmed=True)
        action(client, draft, 'CANCEL', business_date=DAY, reason='纸面已核对')
        pending = create_count(client, standalone['id'])
        revision = workspace(client, 'semi')['revision']
        metrics = read(client, 'records')['metrics']
        assert all(metrics[key] > 0 for key in ('open_tasks', 'pending_pack', 'defect_batches', 'documents'))
        period(client, 'lock', 422, month='2090-01', confirmed=True)
        req = str(uuid4())
        event = period(client, 'lock', confirmed=True, request_id=req, note='已完成对数')
        assert period(client, 'lock', confirmed=True, request_id=req, note='已完成对数') == event
        assert workspace(client, 'semi')['revision'] == revision
        assert all('PERIOD' not in row['kind'] for row in workspace(client, 'semi')['documents'])
        period(client, 'lock', 409, confirmed=True)
        assert '锁账' in submit(client, 'RECEIPT', 409, business_date=DAY)['detail']
        bulk = client.post(
            '/api/warehouse-operations/semi/issues/bulk',
            json={
                **FACTORY,
                'request_id': str(uuid4()),
                'business_date': DAY,
                'counterparty': '演练车间',
                'expected_revision': revision,
                'items': [
                    {'batch_id': raw['id'], 'quantity': '1'},
                    {'batch_id': standalone['id'], 'quantity': '1'},
                ],
            },
        )
        assert '锁账' in checked(bulk, 409)['detail']
        assert workspace(client, 'semi')['revision'] == revision
        assert (
            '锁账'
            in submit(client, 'CORRECTION', 409, business_date='2026-09-02', original_id=standalone['id'])[
                'detail'
            ]
        )
        data = content(template(client), [opening_row(lot='锁账补录')])
        review = upload(client, 'preview', data, cutoff_date=DAY)
        assert (
            '锁账'
            in upload(
                client,
                'import',
                data,
                409,
                cutoff_date=DAY,
                token=review['token'],
                confirmed='true',
                request_id=str(uuid4()),
            )['detail']
        )
        assert (
            '锁账'
            in action(client, pending, 'POST', 409, business_date=DAY, lines=lines(pending, ['2']))['detail']
        )
        file = workbook(
            ['生产单号', '产品编码', '款式名', '部位', '布标', '放产数'],
            [['0002', '0005', '隔离计划', '身', '008', '7']],
        )
        review = release_upload(client, 'preview', file, business_date=DAY)
        assert (
            '锁账'
            in release_upload(
                client,
                'apply',
                file,
                status=409,
                business_date=DAY,
                token=review['token'],
                confirmed='true',
                request_id=str(uuid4()),
            )['detail']
        )
        post(client, payload(client, 'RECEIPT', 'fabric', business_date=DAY), 'fabric')
        assert '月结请求未通过校验' in period(client, 'unlock', 422, reason=' ')['detail']
        assert '月结请求未通过校验' in read(client, 'monthly', 422, batch_bucket='INVALID')['detail']
        period(client, 'unlock', reason='经财务核对需补录')
        submit(client, 'RECEIPT', source_no='解锁后登记', business_date=DAY)
        history = read(client, 'records')['history']
        assert [row['locked'] for row in history] == [False, True]
        assert history[0]['note'] == '经财务核对需补录'
        assert_public(history)

        api = importlib.import_module('app.api.warehouse_operations')
        for allowed in ({'read', 'operate'}, {'read'}, set()):
            monkeypatch.setattr(
                api, 'can', lambda actor, permission, *args: permission.split(':')[-1] in allowed
            )
            for view in ('monthly', 'reconciliation', 'records'):
                read(client, view, 200 if allowed else 403)
            for view in ('monthly', 'reconciliation'):
                export(client, view, 200 if allowed else 403)
            period(client, 'lock', 403, confirmed=True)
            period(client, 'unlock', 403, reason='测试')
