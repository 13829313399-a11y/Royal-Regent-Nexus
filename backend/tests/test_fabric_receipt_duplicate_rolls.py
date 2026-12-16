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
