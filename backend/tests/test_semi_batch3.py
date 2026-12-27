"""Semi-finished opening imports and scoped stocktakes through the actual API."""

import importlib
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from semi_test_client import login_as
from test_semi_rework_and_closures import release, snapshot, submit
from test_warehouse_operations import workspace
from semi_test_client import make_client


URL = '/api/warehouse-operations/semi/inventory-setup'
FACTORY = {'factory_id': 'huakang-c'}
OPENING_DATE = '2026-07-19'
COUNT_DAY = '2026-07-22'


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def template(client):
    response = client.get(URL + '/template', params=FACTORY)
    assert response.status_code == 200, response.text
    return load_workbook(BytesIO(response.content))


def opening_row(
    line='0001', code='0007', name='测试车衣', location='A01', lot='0042', quantity='10', bucket=''
):
    return [
        line,
        code,
        name,
        '车缝完成',
        '件',
        '半成品一仓',
        location,
        lot,
        quantity,
        bucket,
        'P-01',
        '头',
        '008',
    ]


def content(book, rows):
    for index, row in enumerate(rows, 2):
        for column, value in enumerate(row, 1):
            book['期初库存'].cell(index, column, value)
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def upload(client, action, data, status=200, **fields):
    return checked(
        client.post(
            URL + '/' + action,
            files={'file': ('期初库存.xlsx', data)},
            data={**FACTORY, 'cutoff_date': OPENING_DATE, 'source_no': 'QC-001', **fields},
        ),
        status,
    )


def confirm(client, data, preview, status=200, **overrides):
    return upload(
        client,
        'import',
        data,
        status,
        token=preview['token'],
        confirmed='true',
        **{'request_id': str(uuid4()), **overrides},
    )


def inventory(client):
    return checked(client.get(URL, params=FACTORY))


def create_count(client, *batch_ids, status=200):
    return checked(
        client.post(URL + '/counts', json={**FACTORY, 'batch_ids': batch_ids, 'request_id': str(uuid4())}),
        status,
    )


def create_count_on(client, day, *batch_ids, status=200):
    # Virtual historic scenario: creation occurs on its actual date rather
    # than manufacturing a draft in today's month and backdating it.
    from unittest.mock import patch
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services import semi_inventory_setup as service

    moment = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    with patch.object(service, 'business_now', lambda: moment):
        return create_count(client, *batch_ids, status=status)


def action(client, document, kind, status=200, *, lines=None, **extra):
    return checked(
        client.post(
            URL + '/counts/' + document['count_no'],
            json={
                **FACTORY,
                'request_id': str(uuid4()),
                'expected_revision': document['revision'],
                'confirmed': True,
                'action': kind,
                'business_date': COUNT_DAY,
                'lines': lines or [],
                **extra,
            },
        ),
        status,
    )


def lines(doc, quantities):
    return [
        dict(batch_id=row['batch_id'], actual=amount, reason='复核差异')
        for row, amount in zip(doc['lines'], quantities)
    ]


def test_opening_template_dedup_and_atomicity(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        master = template(client)
        assert master.sheetnames == ['期初库存', '填写说明', '参考资料']
        assert [c.value for c in master['期初库存'][1]] == [
            '来源行号',
            '产品编码',
            '产品名称',
            '加工状态',
            '原单位',
            '仓库',
            '仓位',
            '批号',
            '期初数量',
            '库存类型',
            '生产单号',
            '部位',
            '布标日期码',
            '来源单位',
            '备注',
        ]
        assert all(c.number_format == '@' for c in master['期初库存'][1001])
        assert 'A01' in [row[1] for row in master['参考资料'].values]
        checked(
            client.post(
                '/api/warehouse-operations/semi/locations',
                json={
                    **FACTORY,
                    'request_id': str(uuid4()),
                    'expected_revision': 0,
                    'warehouse': '隔离验收',
                    'code': '=1+1',
                },
            )
        )
        ref = template(client)['参考资料']
        literal = next(row[1] for row in ref.iter_rows() if row[1].value == '=1+1')
        assert literal.data_type == 's' and literal.number_format == '@'
        formula = template(client)
        formula['填写说明']['Z1'] = '=1+5'
        assert '公式' in upload(client, 'preview', content(formula, [opening_row()]), 422)['detail']
        plan = release(client)
        start = workspace(client, 'semi')['revision']
        duplicate = content(
            template(client),
            [
                opening_row(),
                opening_row(),
                opening_row('0002', bucket='未知'),
                opening_row('0003', location='不存在'),
                opening_row('0004', code=41),
            ],
        )
        invalid = upload(client, 'preview', duplicate)
        assert invalid['error_count'] == 5
        confirm(client, duplicate, invalid, 422)
        assert workspace(client, 'semi')['revision'] == start

        rows = [opening_row(), opening_row('0002', bucket='待处理不良'), opening_row('0003', lot='0050')]
        valid = content(template(client), rows)
        preview = upload(client, 'preview', valid)
        request = str(uuid4())
        result = confirm(client, valid, preview, request_id=request)
        assert confirm(client, valid, preview, request_id=request) == result
        again = upload(client, 'preview', valid)
        assert again['skip_count'] == 3
        revision = workspace(client, 'semi')['revision']
        confirm(client, valid, again)
        assert workspace(client, 'semi')['revision'] == revision
        projected, docs, progress = snapshot(client)
        assert progress[plan['id']]['received'] == '0'
        assert {d['kind'] for d in docs.values()} == {'SEMI_RELEASE', 'OPENING'}
        normal, defect, spare = projected.values()
        assert normal['opening_quantity'] == '10' and normal['inbound_quantity'] == '0'
        assert normal['inventory_origin'] == 'OPENING' and normal['rework_available_quantity'] == '0'
        assert normal['item_code'] == '0007' and normal['lot'] == '0042'
        assert defect['batch_bucket'] == 'DEFECT_PENDING' and defect['available_quantity'] == '0'
        duplicate = upload(client, 'preview', valid, source_no='另一份清单')
        assert duplicate['error_count'] == 3 and '实物批次已有库存记录' in duplicate['rows'][0]['errors'][0]
        conflict = content(template(client), [opening_row(quantity='12')])
        assert '已登记不同内容' in upload(client, 'preview', conflict)['rows'][0]['errors'][0]

        submit(client, 'REWORK_SEND', batch_id=defect['id'], quantity='2', business_date=COUNT_DAY)
        submit(client, 'DEFECT_SCRAP', batch_id=defect['id'], quantity='1', business_date=COUNT_DAY)
        submit(client, 'CORRECTION', 409, original_id=defect['id'], business_date=COUNT_DAY)
        submit(client, 'CORRECTION', original_id=spare['id'], business_date=COUNT_DAY)
        assert snapshot(client)[0][spare['id']]['quantity'] == '0'
        create_count(client, spare['id'], status=409)


def test_selected_batches_and_count_cutoff(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        normal = submit(client, 'RECEIPT', lot='盘正常', quantity='10')
        held = submit(client, 'RECEIPT', lot='盘暂停', quantity='10')
        defect = submit(client, 'DEFECT_RETURN', lot='盘不良', quantity='10')
        outside = submit(client, 'RECEIPT', lot='不盘', quantity='10')
        hold = submit(client, 'STOCK_HOLD', batch_id=held['id'])
        revision = workspace(client, 'semi')['revision']
        draft = create_count_on(client, COUNT_DAY, normal['id'], held['id'], defect['id'])
        assert draft['count_no'].startswith('PD-') and draft['count_scope'] == 'BATCHES_V1'
        draft = action(client, draft, 'SAVE', lines=lines(draft, ['12', '', '']))
        assert workspace(client, 'semi')['revision'] == revision
        submit(client, 'ISSUE', batch_id=outside['id'], quantity='1')
        assert not inventory(client)['counts'][0]['changed_batch_ids']
        issue = submit(client, 'ISSUE', batch_id=normal['id'], quantity='1')
        assert inventory(client)['counts'][0]['changed_batch_ids'] == [normal['id']]
        action(client, draft, 'POST', 409, lines=lines(draft, ['12', '7', '10']))
        draft = action(client, draft, 'REFRESH')
        submit(client, 'RETURN', original_id=issue['id'], quantity='1', location='A02', lot='新退料批次')
        assert inventory(client)['counts'][0]['changed_batch_ids'] == [normal['id']]
        draft = action(client, draft, 'REFRESH')
        assert [r['actual'] for r in draft['lines']] == ['', '', '']
        assert draft['lines'][0]['snapshot']['quantity'] == '9'
        saved = action(client, draft, 'POST', lines=lines(draft, ['12', '7', '10']))
        assert saved['status'] == 'POSTED'
        assert [r['difference'] for r in saved['lines']] == ['3', '-3', '0']
        stock, docs, _ = snapshot(client)
        assert (
            stock[held['id']]['quality_status'] == 'HOLD' and stock[held['id']]['stock_hold_id'] == hold['id']
        )
        assert stock[defect['id']]['batch_bucket'] == 'DEFECT_PENDING'
        assert stock[normal['id']]['rework_available_quantity'] == '10'
        posted = [row for row in docs.values() if row['kind'] == 'STOCKTAKE']
        assert len(posted) == 3 and all(row['data']['source_no'] == saved['count_no'] for row in posted)
        for view in ['activity', 'movements']:
            page = checked(
                client.get(
                    '/api/warehouse-operations/semi/documents',
                    params={**FACTORY, 'kind': 'STOCKTAKE', 'view': view},
                )
            )
            assert page['total'] == 3 and 'STOCKTAKE_POST' not in str(page)
        submit(client, 'ISSUE', batch_id=normal['id'], quantity='2', business_date=COUNT_DAY)
        assert snapshot(client)[0][normal['id']]['quantity'] == '10'
        submit(client, 'REWORK_SEND', 409, batch_id=held['id'], quantity='1', business_date='2026-07-21')
        assert (
            '盘点日前'
            in submit(client, 'ISSUE', 409, batch_id=normal['id'], quantity='1', business_date='2026-07-21')[
                'detail'
            ]
        )
        assert (
            '盘点日前'
            in submit(client, 'CORRECTION', 409, original_id=issue['id'], business_date='2026-07-23')[
                'detail'
            ]
        )
        assert (
            '不能直接冲销'
            in submit(client, 'CORRECTION', 409, original_id=posted[0]['id'], business_date='2026-07-23')[
                'detail'
            ]
        )


def test_opening_master_and_role_boundaries(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        book = template(client)
        data = content(book, [opening_row()])
        setup = importlib.import_module('app.services.warehouse_operations')
        api = importlib.import_module('app.api.warehouse_operations')
        seen = []
        real_lock = setup.lock_transaction
        monkeypatch.setattr(
            setup,
            'lock_transaction',
            lambda db, name, factory: (seen.append((name, factory)), real_lock(db, name, factory))[1],
        )
        for kind, code, name in [
            ('PRODUCT', '0007', '测试车衣'),
            ('UNIT', 'EA', '件'),
            ('PROCESS_STATE', 'GX-02', '车缝完成'),
        ]:
            checked(
                client.post(
                    '/api/warehouse-operations/semi/master',
                    json={
                        **FACTORY,
                        'kind': kind,
                        'code': code,
                        'name': name,
                        'status': 'INACTIVE',
                        'expected_revision': 0,
                        'request_id': str(uuid4()),
                    },
                )
            )
        place = checked(client.get('/api/warehouse-operations/semi/master', params=FACTORY))['locations']
        where = next(r for r in place if r['code'] == 'A01')
        checked(
            client.post(
                '/api/warehouse-operations/semi/locations',
                json={
                    **FACTORY,
                    'request_id': str(uuid4()),
                    'id': where['id'],
                    'warehouse': where['warehouse'],
                    'code': where['code'],
                    'status': 'INACTIVE',
                    'expected_revision': 1,
                },
            )
        )
        preview = upload(client, 'preview', data)
        errors = ' '.join(preview['rows'][0]['errors'])
        assert all(
            label in errors for label in ('已启用的正式仓位', '产品已停用', '原单位已停用', '加工状态已停用')
        )
        # New approved contract: inactive references are unavailable for new
        # documents. Preserve the old preview assertions, assert the new block,
        # then use an independent active unit/state for the permission checks.
        submit(client, 'RECEIPT', 422, location='A02')
        receipt = submit(client, 'RECEIPT', location='A02', unit='片', process_state='待包装')
        draft = create_count(client, receipt['id'])
        assert set(seen) == {('semi-warehouse', 'huakang-c')}
        for role, grants in [('keeper', ('read', 'operate')), ('reader', ('read',)), ('cross', ())]:
            monkeypatch.setattr(
                api, 'can', lambda actor, permission, *args: permission.split(':')[-1] in grants
            )
            for path in ('', '/template'):
                assert client.get(URL + path, params=FACTORY).status_code == (403 if role == 'cross' else 200)
            # F3 opening: a working clerk may preview, but no physical write or supervisor approval.
            if role == 'keeper':
                checked_preview = upload(client, 'preview', data, 200)
                assert checked_preview['error_count'] == preview['error_count']
                assert checked_preview['rows'][0]['errors'] == preview['rows'][0]['errors']
            else:
                upload(client, 'preview', data, 403)
            confirm(client, data, preview, 403)
            action(client, draft, 'POST', 403)
            if role != 'keeper':
                create_count(client, receipt['id'], status=403)
                for kind in ('SAVE', 'REFRESH', 'CANCEL'):
                    action(client, draft, kind, 403)
