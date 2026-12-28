import importlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from openpyxl import load_workbook

import test_molding_sample_api
from test_fabric_customer_inventory import REPORT, customer_book
from test_fabric_procurement import stored
from test_fabric_procurement_tracking import save
from test_fabric_receiving import receive, request
from test_raw_material_api import create_fixed_position_user, login_fixed_position_user
from test_warehouse_operations import BASE, workspace
from warehouse_location_fixtures import make_client

SPOOLS = BASE + '/fabric/spools'
PARAMS = {'factory_id': 'huakang-c'}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    with make_client(monkeypatch) as active:
        test_molding_sample_api.login_as(active, 'admin')
        service = importlib.import_module('app.services.fabric_spools')
        monkeypatch.setattr(service, 'business_now', lambda: datetime.fromisoformat('2026-08-01T14:00:00+08:00'))
        yield active


def result(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def body(**changes):
    return dict(factory_id='huakang-c', request_id=str(uuid4()), business_date='2026-07-20',
                party_type='SUPPLIER', party_name='0007 线厂', direction='LEND', quantity=12, note='') | changes


def test_spool_balance_excel_and_main_stock_are_independent(client):
    save(client, customer_book('线筒隔离客户'))
    line, = stored(client)['items']
    control = request(line, delivery_reference='SPOOL-CONTROL', receipt_date='2026-07-18', delivery_quantity='12',
                      batches=[dict(quantity='12', location='A01', dye_lot='SPOOL-CONTROL', roll_no='0007')],
                      unit_price='2.50', currency='CNY', price_unit='码')
    assert result(receive(client, line, control))['amount'] == '30.00'

    def stock_reports():
        monthly = result(client.get(BASE + '/fabric/monthly', params={**PARAMS, 'month': '2026-07'}))
        customer = result(client.get(REPORT, params=PARAMS))
        return workspace(client), workspace(client, 'semi'), customer, monthly

    before = stock_reports()
    assert before[0]['stock'][0]['quantity'] == '12'
    assert before[2]['groups'][0]['amount'] == '30.00'
    assert before[3]['totals'][0]['net_received'] == '12'

    sent = body(note='交接凭据 001')
    issued = result(client.post(SPOOLS, json=sent))
    returned = result(client.post(SPOOLS, json=body(direction='RETURN', quantity=4, party_name='０００７　线厂',
        business_date='2026-07-21', note='=SUM(1,1)')))
    assert result(client.post(SPOOLS, json=sent)) == issued
    assert issued['actor_name'] == returned['actor_name'] and issued['actor_name']
    assert issued['party_key'] == returned['party_key']
    result(client.post(SPOOLS, json={**sent, 'quantity': 13}), 409)
    result(client.post(SPOOLS, json=body(party_type='WORKSHOP', direction='RETURN', quantity=1)), 409)
    state = result(client.get(SPOOLS, params=PARAMS))
    assert state['revision'] == 2 and state['outstanding'] == 8
    party, = state['parties']
    assert (party['party_name'], party['lent'], party['returned'], party['outstanding']) == ('0007 线厂', 12, 4, 8)
    assert [(entry['lent'], entry['returned'], entry['outstanding']) for entry in state['entries']] == [(0, 4, 8), (12, 0, 12)]
    assert stock_reports() == before

    result(client.get(SPOOLS + '/export', params={**PARAMS, 'revision': 1}), 409)
    exported = client.get(SPOOLS + '/export', params={**PARAMS, 'revision': 2})
    assert exported.status_code == 200, exported.text
    workbook = load_workbook(BytesIO(exported.content), data_only=False)
    assert workbook.sheetnames == ['往来余额', '借还明细']
    assert [cell.value for cell in workbook['往来余额'][2]] == ['供应商', '0007 线厂', 12, 4, 8]
    date, kind, name, lent, restored, balance, person, note = workbook['借还明细'][2]
    assert (date.value, kind.value, person.value) == ('2026-07-21', '供应商', returned['actor_name'])
    assert name.value == '０００７ 线厂'
    assert [cell.value for cell in (lent, restored, balance)] == [0, 4, 8]
    assert all(cell.data_type == 'n' for cell in (lent, restored, balance))
    assert note.value == '=SUM(1,1)' and note.data_type == 's'


def test_historical_deficits_and_concurrent_returns_are_atomic(client):
    # The second return would exceed the July 20 borrowing even after the new return's own date balances.
    result(client.post(SPOOLS, json=body()))
    result(client.post(SPOOLS, json=body(direction='RETURN', quantity=4, business_date='2026-07-22')))
    result(client.post(SPOOLS, json=body(party_type='WORKSHOP', quantity=6)))
    for changes in (dict(quantity=1.5), dict(quantity='7'), dict(quantity=True), dict(quantity=0),
                    dict(quantity=-1), dict(business_date='2026-07-31T00:00:00'), dict(business_date='2026-08-02')):
        result(client.post(SPOOLS, json=body(**changes)), 422)
    assert '2026-07-22' in result(client.post(SPOOLS, json=body(direction='RETURN', quantity=9, business_date='2026-07-21')), 409)['detail']
    assert '仅欠 0 筒' in result(client.post(SPOOLS, json=body(direction='RETURN', quantity=1, business_date='2026-07-19')), 409)['detail']

    barrier = Barrier(2)

    def submit(command):
        barrier.wait(timeout=10)
        return client.post(SPOOLS, json=command)

    commands = [body(direction='RETURN', quantity=5, business_date='2026-07-23') for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, commands))
    assert sorted(response.status_code for response in responses) == [200, 409]
    stored_ledger = result(client.get(SPOOLS, params=PARAMS))
    assert stored_ledger['revision'] == len(stored_ledger['entries']) == 4
    assert {party['party_type']: party['outstanding'] for party in stored_ledger['parties']} == {'SUPPLIER': 3, 'WORKSHOP': 6}

    duplicate = body(direction='RETURN', quantity=1, business_date='2026-07-23')
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(submit, [duplicate, duplicate])
    assert result(first) == result(second)
    updated = result(client.get(SPOOLS, params=PARAMS))
    assert updated['revision'] == len(updated['entries']) == 5 and updated['outstanding'] == 8


def test_spool_endpoints_enforce_read_operate_and_factory(client, monkeypatch):
    assert client.get(SPOOLS, params={'factory_id': 'huakang-b'}).status_code == 422
    assert client.post(SPOOLS, json=body(factory_id='huakang-b')).status_code == 422
    create_fixed_position_user('spool_keeper', 'position_warehouse_keeper', 'pmc-warehouse', factory_id='huakang-c')
    create_fixed_position_user('spool_other', 'position_warehouse_keeper', 'pmc-warehouse', factory_id='huakang-b')
    login_fixed_position_user(client, 'spool_keeper')
    assert result(client.get(SPOOLS, params=PARAMS))['can_operate'] is True
    assert result(client.post(SPOOLS, json=body()))['actor_name'] == 'spool_keeper'

    api = importlib.import_module('app.api.fabric_spools')
    can = api.can
    with monkeypatch.context() as scoped:
        scoped.setattr(api, 'can', lambda actor, permission, *args: permission == 'fabric_operations:read' and can(actor, permission, *args))
        assert result(client.get(SPOOLS, params=PARAMS))['can_operate'] is False
        assert client.get(SPOOLS + '/export', params=PARAMS).status_code == 200
        result(client.post(SPOOLS, json=body()), 403)
    login_fixed_position_user(client, 'spool_other')
    result(client.get(SPOOLS, params=PARAMS), 403)
    result(client.get(SPOOLS + '/export', params=PARAMS), 403)
    result(client.post(SPOOLS, json=body()), 403)
