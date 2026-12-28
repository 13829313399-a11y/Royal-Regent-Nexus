"""Stock-ledger multi-batch issues use the same stock and request rules as a single issue."""
from uuid import uuid4

from test_material_handover import client
from test_warehouse_operations import payload, post, workspace

BASE = '/api/warehouse-operations/fabric/issues/by-batch'
DAY = '2026-09-16'


def receipt(client, lot, qty, *, roll='', item='MULTI-QA'):
    return post(client, payload(client, 'RECEIPT', quantity=qty, business_date=DAY,
        item_code=item, item_name='QA fabric', lot=lot, roll_no=roll))


def request(client, qty='10'):
    return post(client, payload(client, 'REQUEST', quantity=qty, business_date=DAY,
        item_code='MULTI-QA', item_name='QA fabric', counterparty='QA department'))


def command(client, a, b, *, second='3', original=''):
    return dict(factory_id='huakang-c', request_id=str(uuid4()), expected_revision=workspace(client)['revision'],
                business_date=DAY, source_no='QA-stock-issue', original_id=original, counterparty='QA department',
                purpose='QA use', reason='QA note', items=[
        dict(batch_id=a['id'], quantity='5', expected_available='12', expected_location_id='fabric-A01'),
        dict(batch_id=b['id'], quantity=second, expected_available='8', expected_location_id='fabric-A01'),
    ])


def balances(client, *rows):
    lots = {row['id']: row['quantity'] for row in workspace(client)['stock']}
    return [lots.get(row['id'], '0') for row in rows]


def test_stock_ledger_issues_two_batches_atomically_and_replays_once(client):
    a, b = receipt(client, '001', '12', roll='0001'), receipt(client, '002', '8')
    req = request(client)
    attempt = command(client, a, b, second='9', original=req['id'])
    rejected = client.post(BASE, json=attempt)
    assert rejected.status_code == 422, rejected.text
    assert b['id'] in rejected.json()['detail']['rows']
    assert balances(client, a, b) == ['12', '8']
    attempt['items'][1]['quantity'] = '3'
    saved = client.post(BASE, json=attempt)
    assert saved.status_code == 200, saved.text
    assert client.post(BASE, json=attempt).json() == saved.json()
    assert balances(client, a, b) == ['7', '5']
    documents = saved.json()['documents']
    assert [(r['data']['batch_id'], r['data']['quantity'], r['data']['original_id']) for r in documents] == [
        (a['id'], '5', req['id']), (b['id'], '3', req['id'])]
    assert all(r['data']['purpose'] == 'QA use' and r['data']['reason'] == 'QA note' for r in documents)
    history = client.get(f"/api/warehouse-operations/fabric/rolls/{a['id']}", params={'factory_id': 'huakang-c'})
    assert history.status_code == 200, history.text
    roll_issue, = [row for row in history.json()['movements'] if row['kind'] == 'ISSUE']
    assert roll_issue['id'] == documents[0]['id']
    assert roll_issue['flow'] == {
        'original_roll_id': a['id'], 'batch_id': a['id'], 'roll_no': '0001', 'lot': '001',
        'before_quantity': '12', 'moved_quantity': '5', 'remaining_quantity': '7',
        'remainder_batch_id': a['id'], 'destination': 'QA department', 'document_id': documents[0]['id'],
    }
    assert documents[1]['data']['roll_no'] == ''
    related = next(row for row in workspace(client)['documents'] if row['id'] == req['id'])
    assert related['issued_quantity'] == '8'
    assert client.post(BASE + '/recover', json=attempt).json() == {'state': 'committed'}


def test_stock_ledger_identifies_changed_row_and_fences_unknown_request(client):
    a, b = receipt(client, '001', '12'), receipt(client, '002', '8')
    attempt = command(client, a, b)
    post(client, payload(client, 'ISSUE', business_date=DAY, batch_id=b['id'], quantity='1'))
    stale = client.post(BASE, json=attempt)
    assert stale.status_code == 409, stale.text
    assert set(stale.json()['detail']['rows']) == {b['id']}
    assert balances(client, a, b) == ['12', '7']
    assert client.post(BASE + '/recover', json=attempt).json() == {'state': 'abandoned'}
    assert client.post(BASE, json=attempt).status_code == 409
    assert balances(client, a, b) == ['12', '7']


def test_stock_ledger_rejects_a_second_material_and_over_request_total(client):
    a, b = receipt(client, '001', '12'), receipt(client, '002', '8', item='OTHER-QA')
    mixed = client.post(BASE, json=command(client, a, b))
    assert mixed.status_code == 422, mixed.text
    assert balances(client, a, b) == ['12', '8']
    c = receipt(client, '003', '8')
    req = request(client, qty='6')
    exceeded = client.post(BASE, json=command(client, a, c, original=req['id']))
    assert exceeded.status_code == 409, exceeded.text
    assert c['id'] in exceeded.json()['detail']['rows']
    assert balances(client, a, c) == ['12', '8']
