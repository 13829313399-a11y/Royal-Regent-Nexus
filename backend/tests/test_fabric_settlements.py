from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook, load_workbook

from fabric_paper_fixtures import paper_requirements
from test_fabric_approvals import login, role
from test_fabric_master_chase import master
from test_fabric_subcontract import ROOT, FACTORY, DAY
from test_molding_sample_api import login_as
from test_warehouse_operations import payload, post
from warehouse_location_fixtures import make_client


def fixture(client):
    login_as(client, 'admin')

    def workspace():
        resp = client.get(ROOT, params={'factory_id': FACTORY})
        assert resp.status_code == 200, resp.text
        return resp.json()

    def command(path, status=200, **data):
        body = dict(factory_id=FACTORY, request_id=str(uuid4()), expected_revision=workspace()['revision'], **data)
        resp = client.post(ROOT + path, json=body)
        assert resp.status_code == status, resp.text
        if status == 200:
            assert client.post(ROOT + path, json=body).json() == resp.json()
        return resp.json()

    batch = post(client, payload(client, 'RECEIPT', quantity='110'))
    material = client.post('/api/fabric-warehouse/master', json=master(
        code='ACC-1', name='蓝色捆条', data={'category': 'ACCESSORY', 'unit': '码'})).json()
    processor = command('/processors', code='P-1', name='测试加工厂', processes=['捆条'], cutoff_day=26)
    command('/quotes', processor_id=processor['id'], process='捆条', item_code='ACC-1', unit='码',
            unit_price='0.70', minimum='35', effective_date=DAY, basis='模拟报价')
    plan = paper_requirements(client, [dict(id=batch['id'], quantity='100')])
    order = command('/orders', process='捆条', processor_id=processor['id'], business_date=DAY, due_date=DAY,
                    inputs=[], requirements=plan, outputs=[dict(id=material['id'], revision=1, quantity='100',
                    article_no='A-1')], source_no='ENG-1', fee_version=1)
    path = '/orders/' + order['id'] + '/actions'
    command(path, kind='SEND', target_id=batch['id'], quantity='100', business_date=DAY, voucher='S1')
    return command, workspace, processor['id'], order, batch['id'], path


def xlsx(*rows):
    output = BytesIO()
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(output)
    return output.getvalue()


def test_immutable_processor_statement_and_late_compensation(monkeypatch):
    with make_client(monkeypatch) as client:
        command, workspace, processor, order, batch, path = fixture(client)
        endpoint = ROOT + '/settlements'
        params = dict(factory_id=FACTORY, processor_id=processor)

        def view(**args):
            result = client.get(endpoint, params={**params, **args})
            assert result.status_code == 200, result.text
            return result.json()

        def confirm_body(view):
            return dict(**params, through=view['through'], preview_hash=view['preview_hash'],
                        expected_revision=view['revision'], evidence='已核对纸单', confirmed_amount=view['payable'],
                        request_id=str(uuid4()))

        output = order['outputs'][0]['id']
        command(path, kind='DELIVER_AND_RECEIVE', target_id=output, quantity='100', received_quantity='100',
                business_date=DAY, voucher='JL-1', location_id='fabric-辅料位')
        bill = view(through='2026-07-25')
        assert (bill['start'], bill['suggested'], bill['payable']) == ('2026-06-27', '2026-07-26', '70.00')
        data = confirm_body(bill)
        role('bill-keeper', 'keeper')
        role('bill-lead', 'supervisor')
        role('bill-manager', 'manager', 'huakang-b')
        role('other-lead', 'supervisor', 'huakang-b')
        # A system administrator without a warehouse appointment cannot sign either.
        assert client.post(endpoint, json=data).status_code == 403
        login(client, 'bill-keeper')
        assert client.post(endpoint, json=data).status_code == 403
        assert workspace()['can_operate'] and not workspace()['can_confirm_settlement']
        assert view(through=data['through']) == bill
        assert client.get(endpoint + '/export', params={**params, 'through': data['through']}).status_code == 200
        compared = client.post(endpoint + '/compare', params={**params, 'through': data['through']},
                               files={'file': ('账单.xlsx', xlsx(['月总额'], [70]))})
        assert compared.status_code == 200 and not compared.json()['checks'][0]['issues']
        login(client, 'other-lead')
        assert client.post(endpoint, json=data).status_code == 403
        login(client, 'bill-lead')
        assert workspace()['can_confirm_settlement']
        assert client.post(endpoint, json={**data, 'confirmed_amount': '75'}).status_code == 409
        assert client.get(endpoint, params={**params, 'factory_id': 'huaxing'}).status_code in (403, 404, 422)
        from app.services.auth import AuthOverrideContext, get_current_user, build_auth_context
        from app.models.auth import AuthUser
        from app.db import SessionLocal
        with SessionLocal() as db:
            lead = build_auth_context(db, db.get(AuthUser, 'user-bill-lead'))
            keeper = build_auth_context(db, db.get(AuthUser, 'user-bill-keeper'))
        for actor, code, effect in ((lead, 'operate', 'deny'), (lead, 'close_month', 'deny'),
                                    (keeper, 'close_month', 'allow')):
            override = AuthOverrideContext('bill-test', 'fabric_operations:' + code, effect, FACTORY, 'pmc-warehouse')
            with monkeypatch.context() as restricted:
                restricted.setitem(client.app.dependency_overrides, get_current_user,
                                   lambda: replace(actor, overrides=(override,)))
                assert not workspace()['can_confirm_settlement']
                assert client.post(endpoint, json=data).status_code == 403
                assert view(through=data['through']) == bill
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda body: client.post(endpoint, json=body),
                                      [data, {**data, 'request_id': str(uuid4())}]))
        assert sorted(r.status_code for r in responses) == [200, 409]
        saved = next(r for r in responses if r.status_code == 200)
        assert client.post(endpoint, content=saved.request.content, headers={'Content-Type': 'application/json'}).json() == saved.json()
        info = dict(order_id=order['id'], output_id=output, business_date='2026-07-21', voucher='赔-1',
                    handling='DEDUCTION', responsibility='PROCESSOR', reason='损坏', disposition='双方协商',
                    compensation='MONEY', deduction='5')
        incident = command('/incidents', **info)
        command('/incidents', 409, **info)
        new = view()
        assert new['start'] == '2026-07-26' and new['payable'] == '-5.00' and new['lines'][0]['carried']
        assert new['history'] == [saved.json()]
        report = client.get(endpoint + '/export', params={**params, 'statement_id': saved.json()['id']})
        book = load_workbook(BytesIO(report.content))
        assert book['应付明细']['I2'].value == 70 and book['对账确认']['D2'].value == 70
        login(client, 'bill-manager')
        assert workspace()['can_confirm_settlement']
        signed = client.post(endpoint, json=confirm_body(new))
        assert signed.status_code == 200 and signed.json()['actor'] == 'bill-manager'
        command('/incidents/void', incident_id=incident['id'], reason='双方撤回')
        from app.core.time import business_now
        today = business_now().date().isoformat()
        if view()['through'] < today:
            assert view()['lines'] == []
        next_bill = view(through=today)
        assert next_bill['lines'][0]['business_date'] == today
        assert next_bill['payable'] == '5.00' and len(next_bill['lines']) == 1
        assert next_bill['lines'][0]['kind'] == 'REVERSAL'
        assert len(workspace()['stock']) == 2


def test_remake_sends_are_limited_and_do_not_rewrite_requirements(monkeypatch):
    with make_client(monkeypatch) as client:
        command, workspace, processor, order, batch, path = fixture(client)
        output = order['outputs'][0]['id']
        case = command('/incidents', order_id=order['id'], output_id=output, business_date=DAY, voucher='坏-1',
                       reason='破损', responsibility='SHARED', handling='REMAKE', quantity='10', supplier='US',
                       supplies=[{'material_id': order['requirements'][0]['id'], 'quantity': '10'}],
                       disposition='加工厂留样', compensation='BOTH', deduction='50', replacement='另补一卷', extra='100')
        assert Decimal(workspace()['stock'][0]['available']) == 10
        send = dict(kind='SEND', target_id=batch, business_date=DAY, remake_id=case['id'])
        command(path, quantity='4', voucher='补1', **send)
        command(path, 409, quantity='7', voucher='补2', **send)
        command(path, quantity='6', voucher='补2', **send)
        current = workspace()['orders'][0]
        assert Decimal(current['inputs'][0]['net_sent']) == 110
        assert Decimal(current['requirements'][0]['net_sent']) == Decimal(current['outputs'][0]['planned']) == 100
        command('/incidents/void', 409, incident_id=case['id'], reason='已补发')
        assert not workspace()['stock']


def test_bill_import_scopes_and_minimum_quantity():
    from app.services.fabric_statement_excel import compare
    normal = dict(id='a', order_id='FKB1', output_id='A', voucher='S1', item_code='01', article_no='A',
                  kind='NORMAL', amount='27.30', quantity='39', unit='码', unit_price='0.7', minimum='35')
    bill = dict(lines=[normal, dict(normal, id='m', amount='7.70', kind='MINIMUM', quantity='0')],
                preview_hash='test')
    monthly = compare(bill, xlsx(['月总额'], [35]))
    assert monthly['checks'][0]['scope'] == '月总额' and not monthly['checks'][0]['issues']
    summary = compare(bill, xlsx(['订单号', '金额'], ['FKB1', 35], ['FKB1', 35]))
    assert not summary['checks'][0]['issues'] and '疑似重复行' in summary['checks'][1]['issues']
    low = compare(bill, xlsx(['送货单号', '物料编码', '数量', '单价', '请款金额'], ['S1', '01', 1, 35, 35]))
    assert '低消' in low['checks'][0]['issues'][0] and normal['quantity'] == '39'
    assert compare(bill, xlsx(['订单号', '金额'], ['FKB2', 35]))['missing'] == ['a', 'm']
