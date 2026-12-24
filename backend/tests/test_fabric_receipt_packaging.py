"""Warehouse receipt packaging is immutable evidence, independent of stock and price."""
from decimal import Decimal
from uuid import uuid4

from test_fabric_manual_receipts import manual_body, registered, supplier_record
from test_fabric_order_summary import report
from test_fabric_procurement import BASE, book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receipt_corrections import reverse
from test_fabric_receipt_history import history
from test_fabric_receiving import receive, request
from test_material_handover import client, issuer
from test_warehouse_operations import payload, post, workspace


def lot(place, roll, counted, quantity=None, rejected='0'):
    return dict(location=place, dye_lot='QA-LOT', roll_no=roll, counted_quantity=counted,
                quantity=quantity or counted, rejected_quantity=rejected)


def test_packaging_freezes_counted_roll_groups_and_links_original_after_transfer(client):
    save(client, book([row(采购明细ID='QA-PACK-PO', 订单数量=80, 入库数量=0, 交货明细='')]))
    source, = stored(client)['items']
    command = request(source, delivery_reference='QA-PACK-NOTE', delivery_note_date='2026-09-15',
        delivery_quantity='63', packaging={'standard_quantity': '20', 'note': '尾捆现场另扎'},
        batches=[lot('A01', 'R1', '10'), lot('A01', 'R2', '13', '11', '2'), lot('A02', 'R3', '40')])
    response = receive(client, source, command)
    assert response.status_code == 200, response.text
    original = response.json()
    assert receive(client, source, command).json() == original
    packaging = original['packaging']
    assert original['quantity'] == '61' and original['counted_quantity'] == '63'
    assert original['delivery_note_date'] == '2026-09-15' and original['receipt_date'] == '2026-09-16'
    assert packaging['standard_quantity'] == '20' and packaging['note'] == '尾捆现场另扎'
    a, b = packaging['groups']
    assert (a['location_id'], a['counted_quantity'], a['whole_bundle_count'], a['tail_quantity']) == ('fabric-A01', '23', '1', '3')
    assert (b['location_id'], b['counted_quantity'], b['whole_bundle_count']) == ('fabric-A02', '40', '2')
    assert 'tail_quantity' not in b
    stock = {row['roll_no']: row for row in workspace(client)['stock']}
    assert stock['R1']['packaging_group_id'] == stock['R2']['packaging_group_id'] == a['id']
    assert stock['R3']['packaging_group_id'] == b['id']
    assert [batch['bundle_standard'] for batch in stock.values()] == ['20'] * 3
    transfer = post(client, payload(client, 'TRANSFER', batch_id=stock['R2']['id'], quantity='3', location='B03', business_date='2026-09-17'))
    post(client, payload(client, 'ISSUE', batch_id=stock['R1']['id'], quantity='2', business_date='2026-09-17'))
    moved = next(row for row in workspace(client)['stock'] if row['id'] == transfer['id'])
    assert moved['location_id'] == 'fabric-B03'
    assert (moved['quantity'], moved['bundle_standard']) == ('3', '20')
    assert (moved['receipt_record_id'], moved['packaging_group_id']) == (original['id'], a['id'])
    recorded, = history(client, receipt_id=moved['receipt_record_id'])['items']
    assert recorded['packaging'] == packaging
    summary = report(client)
    arrival, = [row for row in summary['details'] if row['mode'] == 'INBOUND']
    assert (arrival['quantity'], arrival['packaging_receipt_id']) == ('61', original['id'])
    assert 'packaging_group_id' not in arrival
    assert Decimal(summary['rows'][0]['balance']) == 59
    issue, = [row for row in summary['details'] if row['mode'] == 'OUTBOUND']
    assert issue['issue_id'] == issue['id']
    assert (issue['stock_batch_id'], issue['packaging_receipt_id'], issue['packaging_group_id']) == (
        stock['R1']['id'], original['id'], a['id'])


def test_shared_paper_tracks_issue_and_reversal_to_each_receipt_without_reversing_packaging(client):
    save(client, book([row(采购明细ID=ref, 订单号=ref, 订单数量=80, 入库数量=0, 交货明细='')
                       for ref in ('SAME-A', 'SAME-B')]))
    expected = {}
    for source, standard, amount in zip(stored(client)['items'], ('20', '15'), ('23', '40')):
        roll = source['facts']['order_no']
        received = receive(client, source, request(source, delivery_reference='ONE-PAPER',
            delivery_quantity=amount, packaging={'standard_quantity': standard},
            batches=[lot('A01', roll, amount)])).json()
        expected[roll] = received['id'], standard, amount
    for batch in workspace(client)['stock']:
        receipt, standard, amount = expected[batch['roll_no']]
        assert (batch['receipt_record_id'], batch['bundle_standard'], batch['quantity']) == (receipt, standard, amount)
        issue = post(client, payload(client, 'ISSUE', batch_id=batch['id'], quantity='6', business_date='2026-09-17'))
        assert next(item['quantity'] for item in workspace(client)['stock'] if item['id'] == batch['id']) == str(int(amount) - 6)
        post(client, payload(client, 'CORRECTION', original_id=issue['id'], business_date='2026-09-17'))
        events = [event for event in report(client)['details'] if event.get('issue_id') == issue['id']]
        assert sorted(event['quantity'] for event in events) == ['-6', '6']
        for event in events:
            assert (event['stock_batch_id'], event['packaging_receipt_id'], event['packaging_group_id']) == (
                batch['id'], receipt, '1')
            assert not event.get('packaging_reversed')
    assert sorted(item['quantity'] for item in workspace(client)['stock']) == ['23', '40']


def test_manual_receipt_and_reversal_keep_one_packaging_snapshot_and_old_receipts_readable(client):
    issuer(client)
    command = manual_body(client, supplier_record(client), packaging={'standard_quantity': '20'},
        delivery_quantity='23', batches=[
            dict(lot('A01', 'M1', '10'), location_id='fabric-A01'),
            dict(lot('A01', 'M2', '13', '11', '2'), location_id='fabric-A01'),
        ])
    original = registered(client, command)
    assert registered(client, command) == original
    group, = original['packaging']['groups']
    assert (group['counted_quantity'], group['whole_bundle_count'], group['tail_quantity']) == ('23', '1', '3')
    assert {batch['bundle_standard'] for batch in workspace(client)['stock']} == {'20'}
    active = [row for row in report(client)['details'] if row['mode'] == 'INBOUND']
    assert sorted(row['quantity'] for row in active) == ['10', '11']
    assert {(row['packaging_receipt_id'], row['packaging_group_id']) for row in active} == {(original['id'], group['id'])}
    assert reverse(client, original)[0].status_code == 200
    corrected, = history(client, receipt_id=original['id'])['items']
    assert corrected['reversed'] and corrected['packaging'] == original['packaging']
    reversed_stock = [batch for batch in workspace(client)['stock'] if batch.get('receipt_record_id') == original['id']]
    assert len(reversed_stock) == 2 and all(batch['packaging_reversed'] and batch['quantity'] == '0'
                                             for batch in reversed_stock)
    changes = [row for row in report(client)['details'] if row['mode'] == 'INBOUND']
    assert len(changes) == 4 and all(row['packaging_reversed'] for row in changes)
    assert sum(Decimal(row['quantity']) for row in changes) == 0
    legacy = {k: value for k, value in command.items() if k != 'packaging'}
    legacy.update(request_id=str(uuid4()), delivery_reference='QA-PACK-LEGACY')
    posted = registered(client, legacy)
    assert 'packaging' not in posted and registered(client, legacy) == posted
    still_readable, = history(client, receipt_id=posted['id'])['items']
    assert 'packaging' not in still_readable


def test_batch_packaging_does_not_merge_sources_or_touch_accessory_receipts(client):
    save(client, book([
        row(采购明细ID='QA-BATCH-FABRIC', 订单数量=80, 入库数量=0, 交货明细=''),
        row(采购明细ID='QA-BATCH-OTHER', 物料编码='02-01-07913', 物料名称='QA 辅料', 基本单位='件', 订单数量=80, 入库数量=0, 交货明细=''),
    ]))
    sources = stored(client)['items']
    fabric = next(line for line in sources if line['facts']['unit'] == '码')
    accessory = next(line for line in sources if line['facts']['unit'] == '件')
    def item(line, category, batches, **more):
        return dict(source_line_id=line['id'], expected_source_revision=line['revision'], expected_receipt_count=0,
                    material_category=category, batches=batches, **more)
    command = dict(factory_id='huakang-c', request_id=str(uuid4()), confirmed=True, receipt_date='2026-09-16',
        delivery_reference='QA-PACK-BATCH', items=[
            item(fabric, 'FABRIC', [dict(lot('A01', 'B1', '40'), location_id='fabric-A01')],
                 delivery_quantity='40', packaging={'standard_quantity': '20'}),
            item(accessory, 'ACCESSORY', [dict(location='辅料位', location_id='fabric-辅料位', quantity='3')],
                 delivery_quantity='3', packaging={'standard_quantity': '20'}),
        ])
    response = client.post(BASE + '/receipts/batch', json=command)
    assert response.status_code == 422 and '只用于' in response.json()['detail']
    assert not workspace(client)['stock']
    command['items'][1].pop('packaging')
    result = client.post(BASE + '/receipts/batch', json=command)
    assert result.status_code == 200, result.text
    assert client.post(BASE + '/receipts/batch', json=command).json() == result.json()
    original, other = result.json()['receipts']
    group, = original['packaging']['groups']
    assert group['whole_bundle_count'] == '2' and 'tail_quantity' not in group
    assert 'packaging' not in other and other['quantity'] == '3'
