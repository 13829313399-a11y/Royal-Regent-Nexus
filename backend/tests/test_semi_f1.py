from uuid import uuid4
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_rework_and_closures import submit
from test_warehouse_operations import workspace, payload

BASE = '/api/warehouse-operations/semi'


def test_f1_order_batch_mismatch_and_atomicity(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        r1 = submit(c, 'RECEIPT', item_code='00017', production_no='SC-01', quantity='10')
        r2 = submit(c, 'RECEIPT', item_code='00018', production_no='SC-01', quantity='8')
        wrong = submit(c, 'RECEIPT', item_code='00018', production_no='SC-02', quantity='9')
        unknown = submit(c, 'RECEIPT', item_code='00018', production_no='', quantity='9')
        a = submit(c, 'REQUEST', item_code='00017', production_no='SC-01', quantity='6')
        b = submit(c, 'REQUEST', item_code='00018', production_no='SC-01', quantity='3')
        before = workspace(c, 'semi')

        def body(batch, q='2'):
            return {
                'factory_id': 'huakang-c',
                'request_id': str(uuid4()),
                'expected_revision': before['revision'],
                'business_date': '2026-07-18',
                'counterparty': '车间一',
                'reason': '虚构配套',
                'items': [
                    {'original_id': a['id'], 'batch_id': r1['id'], 'quantity': '4', 'counterparty': '车间一'},
                    {
                        'original_id': b['id'],
                        'batch_id': batch['id'],
                        'quantity': q,
                        'counterparty': '车间一',
                    },
                ],
            }

        for invalid in (wrong, unknown):
            resp = c.post(BASE + '/issues/bulk', json=body(invalid))
            assert resp.status_code == 422, resp.text
            after = workspace(c, 'semi')
            assert before['stock'] == after['stock'] and before['revision'] == after['revision']
            resp = c.post(
                BASE + '/documents',
                json=payload(c, 'ISSUE', 'semi', batch_id=invalid['id'], original_id=b['id'], quantity='1'),
            )
            assert resp.status_code == 422, resp.text
            assert workspace(c, 'semi')['revision'] == before['revision']
        assert c.post(BASE + '/issues/bulk', json=body(r2, '4')).status_code == 409
        assert workspace(c, 'semi')['revision'] == before['revision']
        p = body(r2)
        response = c.post(BASE + '/issues/bulk', json=p)
        assert response.status_code == 200, response.text
        assert c.post(BASE + '/issues/bulk', json=p).json() == response.json()
        i1, i2 = response.json()['documents']
        submit(c, 'RETURN', 409, original_id=i2['id'], quantity='3')
        submit(c, 'RETURN', original_id=i2['id'], quantity='1')
        submit(c, 'RETURN', 409, original_id=i2['id'], quantity='2')
        docs = {r['id']: r for r in workspace(c, 'semi')['documents']}
        assert docs[a['id']]['issued_quantity'] == '4' and docs[b['id']]['issued_quantity'] == '2'


def test_f1_quantity_correction_after_fee_actions(monkeypatch):
    from test_semi_r4_fees import partner, order, arrive, point, command, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, f = order(c, p, 'F1-FEE-DATE')
        a = arrive(c, t, '7', 'F1-ARR')
        r = point(c, t, f, a, '7', '12', 'F1-POINT')
        command(c, 'PRICE', target_id=r['id'], amount='3', day='2026-08-07')
        command(c, 'CONFIRM', target_id=r['id'], day='2026-08-08')
        command(c, 'UNCONFIRM', target_id=r['id'], day='2026-08-09')
        before = workspace(c, 'semi')
        for day in ['2026-08-06', '2026-08-08']:
            resp = submit(
                c, 'CORRECTION', 409, original_id=r['id'], source_no='F1-BAD-' + day, business_date=day
            )
            assert '日期早于关联费用' in resp['detail']
            assert workspace(c, 'semi')['stock'] == before['stock']
        submit(c, 'CORRECTION', original_id=r['id'], source_no='F1-OK', business_date='2026-08-10')
        assert view(c)['known_signed_amount'] == '0.00'


def test_f1_movement_export_actual_refs_destinations_and_reversal(monkeypatch):
    from openpyxl import load_workbook
    from io import BytesIO

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        r1 = submit(c, 'RECEIPT', item_code='00017', production_no='F1-V', quantity='10', source_no='RAW-A')
        r2 = submit(c, 'RECEIPT', item_code='00018', production_no='F1-V', quantity='8', source_no='RAW-B')
        a = submit(
            c,
            'REQUEST',
            item_code='00017',
            production_no='F1-V',
            quantity='6',
            source_no='REQ-A',
            source_line='001',
        )
        b = submit(
            c,
            'REQUEST',
            item_code='00018',
            production_no='F1-V',
            quantity='3',
            source_no='REQ-B',
            source_line='002',
        )
        request = {
            'factory_id': 'huakang-c',
            'request_id': str(uuid4()),
            'expected_revision': workspace(c, 'semi')['revision'],
            'business_date': '2026-07-18',
            'counterparty': '车间一',
            'reason': 'F1 原组',
            'items': [
                {'original_id': a['id'], 'batch_id': r1['id'], 'quantity': '4', 'counterparty': '车间一'},
                {'original_id': b['id'], 'batch_id': r2['id'], 'quantity': '2', 'counterparty': '车间一'},
            ],
        }
        res = c.post(BASE + '/issues/bulk', json=request)
        assert res.status_code == 200, res.text
        i1, i2 = res.json()['documents']
        move = submit(c, 'TRANSFER', batch_id=r2['id'], quantity='1', location='A02', source_no='MV')
        correction = submit(c, 'CORRECTION', original_id=move['id'], source_no='MV-REV')
        pack = submit(
            c, 'PACK_SEND', batch_id=r1['id'], quantity='2', counterparty='包装一组', source_no='PACK'
        )
        from semi_packaging_fixture import source_submit

        submit(
            c, 'PACK_RECEIVE', 403, original_id=pack['id'], quantity='1', responsible_person='仓管禁止代签'
        )
        source_submit(c, 'PACK_RECEIVE', original_id=pack['id'], quantity='2', responsible_person='包装签收')
        bad = submit(c, 'DEFECT_RETURN', original_id=pack['id'], quantity='1', source_no='DEFECT')
        repair = submit(
            c, 'REWORK_SEND', batch_id=bad['id'], quantity='1', counterparty='模拟承修方', source_no='REPAIR'
        )
        raw = submit(c, 'RECEIPT', quantity='5', source_no='PROCESS-RAW')
        task = submit(c, 'TASK', quantity='3', counterparty='模拟加工方', source_no='PROCESS-TASK')
        process = submit(
            c,
            'PROCESS_SEND',
            task_id=task['id'],
            batch_id=raw['id'],
            quantity='5',
            counterparty='模拟加工方',
            source_no='PROCESS',
        )
        res = c.get(
            BASE + '/documents/export',
            params={'factory_id': 'huakang-c', 'version': workspace(c, 'semi')['revision']},
        )
        assert res.status_code == 200, res.text
        rows = list(load_workbook(BytesIO(res.content)).active.values)
        data = {r[20]: r for r in rows[1:]}
        for issue, application in ((i1, a), (i2, b)):
            line = data[issue['id']]
            assert (line[3], line[4]) == (None, None)  # no external paper invented
            assert line[16:21] == (
                application['data']['source_no'],
                application['data']['source_line'],
                application['id'],
                request['request_id'],
                issue['id'],
            )
            assert line[2] == '领料出库' and line[15] == '车间一'
        for action, party in ((pack, '包装一组'), (repair, '模拟承修方'), (process, '模拟加工方')):
            line = data[action['id']]
            assert line[11] and line[12] is None and line[15] == party
        x, y = data[move['id']], data[correction['id']]
        assert x[10] == y[10] == 0 and x[9] == 1 and y[9] == -1
        assert x[11:13] == y[11:13][::-1] and x[24:26] == y[24:26] == (1, 1)


def test_f1_inactive_master_blocks_new_vouchers_not_existing_stock(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        F = {'factory_id': 'huakang-c'}

        def save(kind, code, name, **extra):
            body = {
                **F,
                'request_id': str(uuid4()),
                'kind': kind,
                'code': code,
                'name': name,
                'expected_revision': 0,
                **extra,
            }
            res = c.post(BASE + '/master', json=body)
            assert res.status_code == 200, res.text
            return res.json()

        product = save('PRODUCT', 'F1-PR', '虚构停用产品')
        unit = save('UNIT', 'F1-UNIT', '虚构单位')
        state = save('PROCESS_STATE', 'F1-STATE', '虚构工序')
        partner = save('PARTNER', 'F1-EXT', '虚构加工方', partner_type='EXTERNAL_PROCESSOR')
        stock = submit(c, 'RECEIPT', item_code=product['code'], item_name=product['name'], quantity='5')
        for record in (product, unit, state, partner):
            save(
                record['kind'],
                record['code'],
                record['name'],
                id=record['id'],
                expected_revision=record['revision'],
                status='INACTIVE',
                **({'partner_type': record['partner_type']} if record['kind'] == 'PARTNER' else {}),
            )
        for kw in (
            dict(item_code=product['code']),
            dict(unit=unit['name']),
            dict(process_state=state['name']),
            dict(counterparty=partner['name']),
        ):
            assert '已停用' in submit(c, 'RECEIPT', 422, **kw)['detail']
        # Location inactive blocks inbound only, not old stock issue.
        place = next(x for x in workspace(c, 'semi')['locations'] if x['code'] == 'A02')
        res = c.post(
            BASE + '/locations',
            json={
                **F,
                'request_id': str(uuid4()),
                'id': place['id'],
                'warehouse': place['warehouse'],
                'code': place['code'],
                'expected_revision': place['revision'],
                'status': 'INACTIVE',
            },
        )
        assert res.status_code == 200, res.text
        submit(c, 'RECEIPT', 422, location='A02')
        submit(c, 'ISSUE', batch_id=stock['id'], quantity='2')
        assert next(x for x in workspace(c, 'semi')['stock'] if x['id'] == stock['id'])['quantity'] == '3'
        login_as(c, 'keeper')
        assert (
            c.post(
                BASE + '/master',
                json={
                    **F,
                    'request_id': str(uuid4()),
                    'kind': 'PRODUCT',
                    'code': 'CLERK-MASTER',
                    'name': '仓管获准基础资料',
                    'expected_revision': 0,
                },
            ).status_code
            == 200
        )
        assert c.get(BASE + '/master', params=F).json()['can_manage'] is True
        login_as(c, 'readonly')
        assert (
            c.post(
                BASE + '/master',
                json={
                    **F,
                    'request_id': str(uuid4()),
                    'kind': 'PRODUCT',
                    'code': 'NOAUTH',
                    'name': '禁止',
                    'expected_revision': 0,
                },
            ).status_code
            == 403
        )
        assert c.get(BASE + '/master', params=F).json()['can_manage'] is False
        login_as(c, 'other')
        assert c.get(BASE + '/documents', params={**F, 'view': 'activity'}).status_code == 403
