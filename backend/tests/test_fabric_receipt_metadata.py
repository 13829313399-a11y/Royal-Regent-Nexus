"""Verify identifier edits at the real receipt and stock entry points."""
import importlib
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from sqlalchemy import select

from test_fabric_manual_receipts import manual_body, registered, supplier_record
from test_fabric_procurement import stored
from test_fabric_receipt_corrections import original, reverse
from test_fabric_receipt_history import handover_detail, history
from test_fabric_receiving import receive, request
from test_material_handover import FACTORY, client, confirmed, issuer, receipt, workbook
from test_material_handover_procurement import send
from test_warehouse_operations import payload, post, workspace


PATH = '/api/warehouse-operations/fabric/receipt-metadata'
PARAMS = {'factory_id': FACTORY}


def preview(client, **target):
    response = client.get(PATH, params={**PARAMS, **target})
    assert response.status_code == 200, response.text
    return response.json()


def command(target, revision, **changes):
    return {**PARAMS, **target, 'request_id': str(uuid4()), 'expected_revision': revision,
            'reason': '按实物标签和原送货联核对', **changes}


def correct(client, status=200, **body):
    response = client.post(PATH, json=body)
    assert response.status_code == status, response.text
    return response.json()


def roll(batch, dye_lot, roll_no=''):
    return dict(batch_id=batch, dye_lot=dye_lot, roll_no=roll_no)


def immutable_rows():
    database = importlib.import_module('app.db')
    receiving = importlib.import_module('app.models.fabric_receiving')
    model = importlib.import_module('app.models.warehouse_operations').WarehouseOperation
    with database.SessionLocal() as db:
        tables = [receiving.FabricReceipt, receiving.FabricStockBatch, receiving.FabricInventoryMovement, model]
        result = {}
        for table in tables:
            query = select(table.__table__).order_by(table.id)
            if table is model:
                query = query.where(~model.kind.in_(('FABRIC_RECEIPT_METADATA', 'FABRIC_ISSUE_APPROVAL', 'FABRIC_ISSUE_DECISION')))
            result[table.__tablename__] = db.execute(query).all()
        return result


def test_purchase_correction_projects_to_transferred_and_issued_stock_and_monthly(client):
    source, received, old_request, _ = original(client, note='原备注',
        batches=[dict(quantity='9', location='A01', dye_lot='OLD', roll_no='01')])
    root = received['batches'][0]['id']
    child = post(client, payload(client, 'TRANSFER', batch_id=root, quantity='4', location='A02',
        business_date='2026-09-18'))['id']
    issue = post(client, payload(client, 'ISSUE', batch_id=child, quantity='4', source_no='CUT-PAPER-1',
        business_date='2026-09-19'))
    month = '/api/warehouse-operations/fabric/monthly'
    facts = {**PARAMS, 'month': '2026-09'}
    before = client.get(month, params=facts).json()
    rows_before = immutable_rows()

    target = {'receipt_id': received['id']}
    initial = preview(client, **target)
    body = command(target, initial['revision'], delivery_reference='DN-NEW', note='更正后的收料备注',
                   batches=[roll(root, 'L-NEW', 'R-NEW')])
    event = correct(client, **body)
    assert correct(client, **body) == event
    correct(client, 409, **{**body, 'reason': '不同内容不能沿用请求号'})
    assert len(event['changes']) == 4
    assert event['actor_name'] and event['occurred_at'] and event['reason'] == body['reason']

    active = history(client, search='DN-NEW')['items'][0]
    assert active['id'] == received['id'] and active['note'] == body['note']
    assert active['amount'] == received['amount'] == '45.00'
    assert active['batches'][0]['roll_no'] == 'R-NEW' and active['metadata_history'] == [event]
    assert active['receipt_lines'][0]['dye_lot'] == 'L-NEW'
    assert immutable_rows() == rows_before
    assert receive(client, source, old_request).json()['id'] == received['id']
    state = workspace(client)
    stocks = {row['id']: row for row in state['stock']}
    for identifier, expected in [(root, '5'), (child, '0')]:
        assert stocks[identifier]['quantity'] == expected
        assert (stocks[identifier]['lot'], stocks[identifier]['roll_no'], stocks[identifier]['source_no']) == ('L-NEW', 'R-NEW', 'DN-NEW')
    movement = next(row for row in state['documents'] if row['id'] == issue['id'])
    assert movement['data']['source_no'] == 'CUT-PAPER-1'
    assert (movement['data']['lot'], movement['data']['receipt_reference']) == ('L-NEW', 'DN-NEW')
    after = client.get(month, params=facts).json()
    assert before['totals'] == after['totals']
    assert client.get(month, params={**facts, 'search': 'R-NEW'}).json()['details']
    inbound = next(row for row in after['details'] if row['id'] == received['id'])
    assert (inbound['source_no'], inbound['lot'], inbound['roll_no'], inbound['receipt_note']) == (
        'DN-NEW', 'L-NEW', 'R-NEW', '更正后的收料备注')

    # The quick action targets even a depleted transfer child without rebooking inventory.
    child_target = {'batch_id': child}
    latest = preview(client, **child_target)
    assert latest['batches'][0]['batch_id'] == root
    quick = correct(client, **command(child_target, latest['revision'], batches=[roll(root, 'L-Q', '09')]))
    assert quick['changes'][0]['before'] == 'L-NEW'
    assert {r['lot'] for r in workspace(client)['stock']} == {'L-Q'}
    assert immutable_rows() == rows_before


def test_purchase_duplicate_correction_and_reuse_of_vacated_immutable_reference(client):
    _, first, _, _ = original(client, delivery_reference='PO-DN-1')
    second_source = stored(client)['items'][0]
    second = receive(client, second_source, request(second_source, delivery_reference='PO-DN-2',
        expected_receipt_count=1)).json()
    target = {'receipt_id': first['id']}
    first_state = preview(client, **target)
    correct(client, 409, **command(target, first_state['revision'], delivery_reference='ｐｏ－ｄｎ－２'))
    correct(client, 422, **command(target, first_state['revision'], delivery_reference='PO-DN-1'))
    correct(client, **command(target, first_state['revision'], delivery_reference='PO-DN-CORRECTED'))
    source = stored(client)['items'][0]
    reused = receive(client, source, request(source, delivery_reference='PO-DN-1',
        expected_receipt_count=2, difference_reason='核对后再收一卷'))
    assert reused.status_code == 200, reused.text
    assert reused.json()['delivery_reference'] == 'PO-DN-1'
    assert second['id'] != reused.json()['id']
    blocked = receive(client, source, request(source, delivery_reference='PO-DN-CORRECTED', expected_receipt_count=3))
    assert blocked.status_code == 409


def test_permission_concurrency_lot_validation_and_reversed_receipt(client, monkeypatch):
    _, received, _, _ = original(client, batches=[
        dict(quantity='3', location='A01', dye_lot='A', roll_no='1'),
        dict(quantity='4', location='A01', dye_lot='B', roll_no='2')])
    root = received['batches'][0]['id']
    target = {'receipt_id': received['id']}
    initial = preview(client, **target)
    rev = initial['revision']
    correct(client, 422, **command(target, rev, batches=[roll(root, 'B', '2')]))
    correct(client, 422, **command(target, rev, batches=[roll(root, '  ', '2')]))
    correct(client, 422, **command(target, rev, note='新值', reason='  '))
    choices = [command(target, rev, note=f'更正备注 {number}') for number in (1, 2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda body: client.post(PATH, json=body).status_code, choices))
    assert sorted(results) == [200, 409]
    from app.services import fabric_authorization
    with monkeypatch.context() as scope:
        scope.setattr(fabric_authorization, 'can_correct', lambda actor: False)
        assert client.get(PATH, params={**PARAMS, **target}).status_code == 200
        correct(client, 403, **choices[0])
    assert reverse(client, received)[0].status_code == 200
    assert client.get(PATH, params={**PARAMS, **target}).status_code == 409
    correct(client, 409, **command(target, workspace(client)['revision'], note='冲销后不可改'))
    assert client.get(PATH, params={**PARAMS, 'batch_id': root}).status_code == 409


def test_handover_number_is_fixed_and_batch_changes_show_in_posting_detail(client):
    _, headers = issuer(client)
    doc = confirmed(client, headers, workbook())
    line = doc['data']['lines'][0]['id']
    latest, _ = send(client, doc, [dict(receipt(line, '3'), roll_no='ORIGINAL')])
    anchor = latest['movements'][0]['operation_id']
    target = {'receipt_id': anchor}
    state = preview(client, **target)
    assert state['reference_locked']
    correct(client, 422, **command(target, state['revision'], delivery_reference='NOT-ALLOWED'))
    frozen = immutable_rows()
    event = correct(client, **command(target, state['revision'], note='扫码复核',
        batches=[roll(anchor, 'NEW-LOT', 'NEW-ROLL')]))
    assert immutable_rows() == frozen
    row = history(client, search=anchor)['items'][0]
    assert row['delivery_reference'] == state['delivery_reference'] and row['note'] == '扫码复核'
    assert row['metadata_history'] == [event]
    assert handover_detail(client, anchor).json()['batches'][0]['roll_no'] == 'NEW-ROLL'


def test_fully_returned_roll_cannot_be_duplicated_by_renaming_manual_or_purchase_receipts(client):
    from test_fabric_procurement_tracking import save
    from test_fabric_receipt_duplicate_rolls import returned_roll
    from test_material_handover_procurement import source_book

    save(client, source_book())
    source, = stored(client)['items']
    issuer(client)
    data = manual_body(client, supplier_record(client), batches=returned_roll(source)['batches'])
    first = registered(client, data)
    second = registered(client, {**data, 'request_id': str(uuid4()), 'delivery_reference': 'SECOND'})
    target = {'receipt_id': second['id']}
    revision = preview(client, **target)['revision']
    blocked = correct(client, 409, **command(target, revision, delivery_reference='doc-001'))
    assert '已退回供应商 10 码' in blocked['detail']
    assert preview(client, **target)['delivery_reference'] == 'SECOND'
    correct(client, **command(target, revision, delivery_reference='MOVED'))
    assert history(client, search='DOC-001')['total'] == 1
    assert history(client, search='MOVED')['total'] == 1
    assert first['quantity'] == second['quantity'] == '0'
    for mixed in (False, True):
        source, = stored(client)['items']
        draft = returned_roll(source, reference='MIX' if mixed else 'THIRD')
        if mixed:
            draft['delivery_quantity'] = '17'
            draft['batches'].append(dict(quantity='7', location='A02', location_id='fabric-A02', dye_lot='0001', roll_no='A2'))
        posted = receive(client, source, draft)
        assert posted.status_code == 200, posted.text
        target = {'receipt_id': posted.json()['id']}
        current = preview(client, **target)
        assert bool(current['batches']) == mixed
        blocked = correct(client, 409, **command(target, current['revision'], delivery_reference='DOC-001'))
        assert 'A1' in blocked['detail']
        assert preview(client, **target)['delivery_reference'] == draft['delivery_reference']
    assert history(client, search='DOC-001')['total'] == 1
    assert sum(int(row['quantity']) for row in workspace(client)['stock']) == 7


def test_manual_and_zero_stock_receipts_support_header_edits(client):
    _, _ = issuer(client)
    data = manual_body(client, supplier_record(client))
    manual = registered(client, data)
    target = {'receipt_id': manual['id']}
    latest = preview(client, **target)
    assert len(latest['batches']) == 2
    correct(client, **command(target, latest['revision'], delivery_reference='MANUAL-NEW', note='新核对备注'))
    assert history(client, search='MANUAL-NEW')['items'][0]['note'] == '新核对备注'
    duplicate = client.post('/api/fabric-warehouse/procurement/receipts/manual',
        json={**data, 'request_id': str(uuid4()), 'delivery_reference': 'MANUAL-NEW'})
    assert duplicate.status_code == 409
    zero = registered(client, {**data, 'request_id': str(uuid4()), 'delivery_reference': 'ZERO',
        'batches': [{**data['batches'][0], 'quantity': '0', 'counted_quantity': '10', 'rejected_quantity': '10'}]})
    assert zero['quantity'] == '0' and not zero['batches']
    target = {'receipt_id': zero['id']}
    assert preview(client, **target)['batches'] == []
    correct(client, **command(target, workspace(client)['revision'], delivery_reference='ZERO-NEW', note='当场退回'))
    assert history(client, search='ZERO-NEW')['items'][0]['quantity'] == '0'
    assert len(workspace(client)['stock']) == 2


def test_accessory_rejects_lot_patch_but_allows_note_and_keeps_semi_unchanged(client):
    new = post(client, payload(client, 'RECEIPT', material_category='ACCESSORY', lot='', location='辅料位'))
    semi = workspace(client, 'semi')
    target = {'receipt_id': new['id']}
    state = preview(client, **target)
    assert state['batches'] == []
    correct(client, 422, **command(target, state['revision'], batches=[roll(new['id'], 'LOT-1')]))
    correct(client, **command(target, state['revision'], note='辅料纸单备注'))
    assert workspace(client, 'semi') == semi
