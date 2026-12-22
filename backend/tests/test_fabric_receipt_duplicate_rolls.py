"""A delivery roll can post stock only once across purchase sources."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from test_fabric_procurement import BASE, book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receipt_corrections import quantities, reverse
from test_fabric_receiving import receive, request
from test_fabric_manual_receipts import INTAKE, manual_body, registered, supplier_record
from test_material_handover import client, FACTORY


PARAMS = {'factory_id': FACTORY}


def check_body(source, number, reference='QA-DN-7'):
    return {**PARAMS, 'delivery_reference': reference,
            'origins': [dict(source_line_id=source['id'], rolls=[dict(dye_lot='001', roll_no=number)])]}


def orders(client):
    save(client, book([row(订单号=f'QA-{order}', 采购明细ID=order, 入库数量=0, 交货明细='') for order in ('A', 'B')]))
    return sorted(stored(client)['items'], key=lambda line: line['facts']['order_no'])


def roll(source, number='0007', *, location='A01', day='2026-09-16'):
    return request(source, delivery_reference='QA-DN-7', receipt_date=day, delivery_quantity='7',
        batches=[dict(quantity='7', location=location, dye_lot='001', roll_no=number)])


def returned_roll(source, number='A1', *, reference='DN-ZERO-10', location='A01'):
    return request(source, delivery_reference=reference, receipt_date='2026-10-06', delivery_quantity='10',
        unit_price='5', price_unit='码', currency='CNY',
        batches=[dict(quantity='0', counted_quantity='10', damaged_quantity='2', rejected_quantity='5',
                      other_unusable_quantity='3', location=location, dye_lot='0001', roll_no=number)])


def test_reopened_fully_returned_roll_is_counted_once_and_new_delivery_can_post(client):
    save(client, book([row(采购明细ID='Z10', 订单数量=100, 入库数量=0, 交货明细='', 单价=5)]))
    line, = stored(client)['items']
    original = returned_roll(line)
    first = receive(client, line, original)
    assert first.status_code == 200, first.text
    assert first.json()['amount'] == '0.00' and not first.json()['stock_posted']
    assert receive(client, line, original).json() == first.json()
    assert receive(client, line, returned_roll(line)).status_code == 409
    current, = stored(client)['items']
    current = client.get(BASE + '/lines/' + current['id'], params=PARAMS).json()
    assert current['receipt_count'] == 1 and current['can_receive']
    attempt = receive(client, current, returned_roll(current))
    history = client.get(BASE + '/receipts', params={**PARAMS, 'unified': 'true', 'search': 'DN-ZERO-10'}).json()
    total_returned = sum(int(r['returned_to_supplier']) for r in history['items'])
    assert (attempt.status_code, history['total'], total_returned) == (409, 1, 10)
    assert '已退回供应商 10 码' in attempt.text and 'A1' in attempt.text and 'DN-ZERO-10' in attempt.text
    assert receive(client, current, returned_roll(current, 'ａ１', reference='dn-zero-10', location='A02')).status_code == 409
    query = check_body(current, 'A1', 'DN-ZERO-10')
    query['origins'][0]['rolls'][0]['dye_lot'] = '0001'
    result = client.post(BASE + '/receipts/roll-check', json=query)
    assert result.json()['duplicates'] == [attempt.json()['detail']]
    query['origins'][0]['rolls'][0]['roll_no'] = ''
    advisory = client.post(BASE + '/receipts/roll-check', json=query).json()
    assert not advisory['duplicates'] and any('收货差异' in msg for msg in advisory['warnings'])
    current, = stored(client)['items']
    assert current['warehouse_received_quantity'] == '0' and current['warehouse_outstanding_quantity'] == '100'
    assert quantities(client) == 0
    monthly = client.get('/api/warehouse-operations/fabric/monthly', params={**PARAMS, 'month': '2026-10'}).json()
    record, = monthly['details']
    assert (record['quantity'], record['amount']) == ('0', '0.00')
    resend = request(current, receipt_date='2026-10-07', delivery_reference='DN-ZERO-11', delivery_quantity='10',
        batches=[dict(quantity='10', location='A01', dye_lot='0001', roll_no='A1')])
    assert receive(client, current, resend).status_code == 200
    assert quantities(client) == 10
    line, = stored(client)['items']
    assert line['warehouse_outstanding_quantity'] == '90'
    assert receive(client, line, returned_roll(line, 'A2')).status_code == 200


def test_fully_returned_roll_checks_manual_purchase_and_mixed_receipts(client):
    from test_material_handover import issuer
    from test_material_handover_procurement import source_book

    save(client, source_book())
    purchase, = stored(client)['items']
    issuer(client)
    returned = returned_roll(purchase)
    draft = manual_body(client, supplier_record(client), batches=returned['batches'],
                        delivery_reference=returned['delivery_reference'])
    first = registered(client, draft)
    assert registered(client, draft) == first
    assert not first['stock_posted']
    assert client.post(INTAKE, json={**draft, 'request_id': str(uuid4())}).status_code == 409
    assert receive(client, purchase, returned).status_code == 409
    assert quantities(client) == 0
    mixed = returned_roll(purchase, 'A2')
    mixed['delivery_quantity'] = '17'
    mixed['batches'].append(dict(roll(purchase)['batches'][0], dye_lot='0001', roll_no='A3'))
    posted = receive(client, purchase, mixed)
    assert posted.status_code == 200, posted.text
    assert quantities(client) == 7
    for number in ('A2', 'A3'):
        repeat = {**draft, 'request_id': str(uuid4()), 'batches': [dict(draft['batches'][0], roll_no=number)]}
        blocked = client.post(INTAKE, json=repeat)
        assert blocked.status_code == 409 and number in blocked.text
    assert quantities(client) == 7


def test_batch_rejects_two_returns_for_the_same_roll_and_preserves_other_rolls(client):
    a, b = orders(client)
    form = returned_roll(a)
    items = [{key: value for key, value in returned_roll(line).items()
              if key in ('expected_source_revision', 'expected_receipt_count', 'material_category',
                         'delivery_quantity', 'batches')} | {'source_line_id': line['id']} for line in (a, b)]
    batch = {key: form[key] for key in ('factory_id', 'request_id', 'delivery_reference', 'receipt_date', 'confirmed')}
    batch['items'] = items
    url = BASE + '/receipts/batch'
    rejected = client.post(url, json=batch)
    assert rejected.status_code == 422 and '第 1 项' in rejected.text and '第 2 项' in rejected.text
    assert client.get(BASE + '/receipts', params=PARAMS).json()['total'] == 0
    items[1]['batches'][0]['roll_no'] = 'A2'
    first = client.post(url, json=batch)
    assert first.status_code == 200, first.text
    assert client.post(url, json=batch).json() == first.json()
    assert quantities(client) == 0
    for item in items:
        item['expected_receipt_count'] = 1
    items[0]['batches'][0]['roll_no'] = 'A3'
    again = client.post(url, json={**batch, 'request_id': str(uuid4())})
    assert again.status_code == 409 and 'A2' in again.text
    assert client.get(BASE + '/receipts', params=PARAMS).json()['total'] == 2


def test_two_keepers_cannot_race_the_same_returned_roll(client):
    sources = orders(client)
    rendezvous = Barrier(2)

    def post(source):
        rendezvous.wait(timeout=10)
        return receive(client, source, returned_roll(source)).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(post, sources)) == [200, 409]
    assert quantities(client) == 0
    history = client.get(BASE + '/receipts', params=PARAMS).json()
    assert history['total'] == 1 and history['items'][0]['returned_to_supplier'] == '10'


def test_same_roll_cannot_post_on_another_purchase_source(client):
    a, b = orders(client)
    first = receive(client, a, roll(a))
    assert first.status_code == 200, first.text
    check = client.post(BASE + '/receipts/roll-check', json=check_body(b, '0007'))
    assert check.status_code == 200, check.text
    message, = check.json()['duplicates']
    assert 'QA-A' in message and '0007' in message and '7 码' in message
    second = receive(client, b, roll(b, location='A02'))
    assert quantities(client) == 7, f'second={second.status_code}, current stock={quantities(client)}'
    assert second.status_code == 409 and 'QA-A' in second.text and '0007' in second.text
    receipts = client.get(BASE + '/receipts', params=PARAMS).json()
    assert receipts['total'] == 1
    assert receive(client, b, roll(b, '0008')).status_code == 200
    assert quantities(client) == 14
    assert receive(client, b, roll(stored(client, search='QA-B')['items'][0], '0009')).status_code == 200
    assert quantities(client) == 21
    current = {line['facts']['order_no']: line for line in stored(client)['items']}
    assert [current[name]['warehouse_received_quantity'] for name in ('QA-A', 'QA-B')] == ['7', '14']


def test_batch_duplicate_roll_names_both_drafts_and_rolls_back_before_edit_and_retry(client):
    a, b = orders(client)
    form = roll(a)
    items = [{key: value for key, value in roll(line).items()
              if key in ('expected_source_revision', 'expected_receipt_count', 'material_category',
                         'delivery_quantity', 'batches')} | {'source_line_id': line['id']} for line in (a, b)]
    batch = {key: form[key] for key in ('factory_id', 'request_id', 'delivery_reference', 'receipt_date', 'confirmed')}
    items[1]['delivery_quantity'] = '5'
    items[1]['batches'][0]['quantity'] = '5'
    saved = client.post(BASE + '/receipts/batch', json={**batch, 'items': items})
    assert saved.status_code == 422, saved.text
    message = saved.json()['detail']
    assert '第 1 项（QA-A）' in message and '第 2 项（QA-B）' in message and '0007' in message
    assert '整批尚未入库，请核对卷号后重试' in message and '已有入库记录' not in message
    assert quantities(client) == 0
    assert client.get(BASE + '/receipts', params=PARAMS).json()['total'] == 0
    assert [line['warehouse_received_quantity'] for line in stored(client)['items']] == ['0', '0']
    items[1]['batches'][0]['roll_no'] = '0008'
    command = {**batch, 'items': items}
    corrected = client.post(BASE + '/receipts/batch', json=command)
    assert corrected.status_code == 200, corrected.text
    receipts = corrected.json()['receipts']
    assert [(row['delivery_reference'], row['quantity']) for row in receipts] == [('QA-DN-7', '7'), ('QA-DN-7', '5')]
    assert client.post(BASE + '/receipts/batch', json=command).json() == corrected.json()
    assert quantities(client) == 12


def test_missing_roll_is_advisory(client):
    a, b = orders(client)
    assert receive(client, a, roll(a)).status_code == 200
    warning = client.post(BASE + '/receipts/roll-check', json=check_body(b, '')).json()
    assert warning['warnings'] and not warning['duplicates']
    assert receive(client, b, roll(b, '')).status_code == 200
    assert quantities(client) == 14


def test_manual_and_purchase_share_roll_identity_and_link_only_attributes(client):
    from test_material_handover import BASE as HANDOVER, issuer
    from test_material_handover_procurement import source_book

    save(client, source_book())
    purchase, = stored(client)['items']
    issuer(client)
    supplier = supplier_record(client)
    draft = manual_body(client, supplier)
    draft['batches'] = [dict(draft['batches'][1], dye_lot='001', roll_no='0007')]
    draft.update(delivery_reference='QA-DN-7', delivery_quantity='7')
    first = registered(client, draft)
    attempt = receive(client, purchase, roll(purchase))
    assert attempt.status_code == 409, attempt.text
    assert quantities(client) == 7
    next_draft = {**draft, 'request_id': str(uuid4()), 'batches': [dict(draft['batches'][0], roll_no='0008')]}
    second = registered(client, next_draft)
    assert quantities(client) == 14

    review_url = f"{HANDOVER}/receipts/{first['operation_id']}"
    review = client.get(review_url + '/purchase-review', params=PARAMS).json()
    choice, = review['sources']
    assert choice['source_type'] == 'PURCHASE'
    result = client.post(review_url + '/purchase-link', json={**PARAMS, 'request_id': str(uuid4()),
        'expected_revision': review['expected_revision'], 'operation_ids': review['operation_ids'],
        'purchase_source_id': choice['id'], 'expected_source_revision': choice['revision'],
        'expected_receipt_count': choice['receipt_count']})
    assert result.status_code == 200, result.text
    assert quantities(client) == 14
    assert client.post(INTAKE, json={**draft, 'request_id': str(uuid4())}).status_code == 409
    assert first['id'] != second['id']


def test_two_different_purchase_sources_cannot_race_same_roll(client):
    a, b = orders(client)
    rendezvous = Barrier(2)
    def post(source):
        rendezvous.wait(timeout=10)
        return receive(client, source, roll(source)).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(post, (a, b))) == [200, 409]
    assert quantities(client) == 7


def test_reversed_purchase_receipt_can_be_reentered_on_corrected_purchase(client):
    a, b = orders(client)
    first = receive(client, a, roll(a))
    assert first.status_code == 200, first.text
    reversal, _ = reverse(client, first.json())
    assert reversal.status_code == 200, reversal.text
    assert quantities(client) == 0
    refreshed = stored(client, search='QA-A')['items'][0]
    distinct = receive(client, refreshed, roll(refreshed, '0008'))
    assert distinct.status_code == 200, distinct.text
    assert not distinct.json().get('replaces_receipt_ids')
    assert quantities(client) == 7
    replacement = receive(client, b, roll(b, day='2026-10-10'))
    assert replacement.status_code == 200, replacement.text
    assert replacement.json()['replaces_receipt_ids'] == [first.json()['id']]
    assert quantities(client) == 14


def test_numberless_original_keeps_same_source_reversal_date_and_trace(client):
    a, _ = orders(client)
    original = receive(client, a, roll(a, ''))
    assert original.status_code == 200, original.text
    assert reverse(client, original.json())[0].status_code == 200
    a = stored(client, search='QA-A')['items'][0]
    zero = roll(a, '', day='2026-10-10')
    zero['batches'][0].update(quantity='0', rejected_quantity='7', counted_quantity='7')
    saved_zero = receive(client, a, zero)
    assert saved_zero.status_code == 200 and not saved_zero.json()['stock_posted'], saved_zero.text
    assert not saved_zero.json().get('replaces_receipt_ids')
    a = stored(client, search='QA-A')['items'][0]
    assert receive(client, a, roll(a, '')).status_code == 422
    assert quantities(client) == 0
    corrected = receive(client, a, roll(a, '', day='2026-10-10'))
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()['replaces_receipt_ids'] == [original.json()['id']]
    assert quantities(client) == 7


def test_numberless_manual_correction_keeps_its_reversal_date_guard(client):
    from test_material_handover import issuer

    issuer(client)
    draft = manual_body(client, supplier_record(client))
    draft['batches'] = [dict(draft['batches'][1], roll_no='')]
    draft['delivery_quantity'] = '7'
    original = registered(client, draft)
    assert reverse(client, original)[0].status_code == 200
    assert quantities(client) == 0
    assert client.post(INTAKE, json={**draft, 'request_id': str(uuid4())}).status_code == 409
    registered(client, {**draft, 'request_id': str(uuid4()), 'receipt_date': '2026-10-10'})
    assert quantities(client) == 7


def test_reference_correction_allows_another_roll_but_guards_creating_a_duplicate(client):
    from test_fabric_receipt_metadata import command, correct, preview

    a, b = orders(client)
    assert receive(client, a, roll(a)).status_code == 200
    other = receive(client, b, {**roll(b, '0008'), 'delivery_reference': 'QA-TYPO'})
    assert other.status_code == 200, other.text
    target = {'receipt_id': other.json()['id']}
    revision = preview(client, **target)['revision']
    correct(client, **command(target, revision, delivery_reference='QA-DN-7'))
    latest = preview(client, **target)
    batch = latest['batches'][0]
    correct(client, 409, **command(target, latest['revision'], batches=[{
        'batch_id': batch['batch_id'], 'dye_lot': '001', 'roll_no': '0007',
    }]))
    assert quantities(client) == 14
