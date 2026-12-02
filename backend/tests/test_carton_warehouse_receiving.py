from copy import deepcopy
from uuid import uuid4
from decimal import Decimal
from sqlalchemy import select, func
from test_molding_sample_api import make_client, login_as, ensure_test_user
from test_carton_special_requests import setup, created, create_body, command, ok, BASE, FACTORY, isolated_database_directory


def batch(client, place, *, regular_only=False):
    from app.db import SessionLocal
    from app.models.carton_master import CartonMasterRecord
    with SessionLocal() as db:
        db.add(CartonMasterRecord(id='batch-workshop', factory_id=FACTORY, kind='WORKSHOP', identity='batch-workshop', code='混合验收车间', data_json='{}', status='ACTIVE'))
        db.commit()
    orders = '/api/carton-procurement/orders'
    def create_kind(kind):
        body = dict(factory_id=FACTORY, order_kind=kind, quantity_basis='EXPLICIT',
            workshop_id='batch-workshop' if kind == 'WORKSHOP_MISC' else '', order_date='2026-10-15',
            due_date='2026-10-20', lines=[dict(packaging_type='外箱', paper_quality='A33+B', specification='20*10*8',
                dimension_unit='cm', required_quantity=100, unit='个')])
        row = ok(client.post(orders, json=body), 201)
        return ok(client.post(f"{orders}/{row['order_no']}/submit-supplier", json=dict(factory_id=FACTORY, expected_revision=row['revision'])))
    order = ok(client.get(orders, params={'factory_id': FACTORY}))['items'][0]
    sample, misc = (None, None) if regular_only else (create_kind('SAMPLE'), create_kind('WORKSHOP_MISC'))
    documents = [order] if regular_only else [order, sample, misc]
    payload = command(delivery_note_no='WB-' + uuid4().hex[:16], delivery_date='2026-10-18', acceptance_date='2026-10-18',
        order_revisions={row['order_no']: row['revision'] for row in documents},
        formal_lines=[dict(source_type='FORMAL_ORDER', order_line_id=row['lines'][0]['id'], delivered_quantity='10',
            received_quantity='10', unit_price='1' if row is order else None,
            location_allocations=[dict(location_id=place['id'], quantity='10')]) for row in documents])
    return payload, sample, misc


def test_atomic_mixed_note_sources_retry_history_and_original_group_correction(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, sample, misc = batch(client, place)
        path = '/api/carton-unified-deliveries/warehouse-receive'
        ensure_test_user('warehouse_keeper')
        login_as(client, 'warehouse_keeper')
        result = ok(client.post(path, json=payload))
        assert len(result['receipts']) == 1 and len(result['receipts'][0]['lines']) == 3
        assert all(row['status'] == 'POSTED' for row in result['receipts'])
        assert ok(client.post(path, json=payload)) == result
        changed = deepcopy(payload); changed['formal_lines'][0]['unit_price'] = '2'
        assert client.post(path, json=changed).status_code == 409
        from app.db import SessionLocal
        from app.models.carton_special_requests import UnifiedDelivery
        from app.models.carton_procurement import CartonInventoryMovement
        from app.models.carton_price_review import CartonPriceReview
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(UnifiedDelivery)) == 0
            assert db.scalar(select(func.sum(CartonInventoryMovement.quantity)).where(CartonInventoryMovement.movement_type == 'INBOUND')) == Decimal(30)
            reviews = list(db.scalars(select(CartonPriceReview)))
            assert len(reviews) == 3 and all(row.original_unit_price is None and row.status != 'CONFIRMED' for row in reviews)
        history = ok(client.get('/api/carton-procurement/receipt-history', params={'factory_id': FACTORY, 'business_kind': 'SAMPLE', 'search': sample['order_no']}))
        assert history['total'] == 1 and set(history['items'][0]['business_kinds']) == {'PURCHASE', 'SAMPLE', 'WORKSHOP_MISC'}
        assert history['items'][0]['delivery_id'] == result['delivery_id']
        balances = ok(client.get('/api/carton-procurement/inventory/balances', params={'factory_id': FACTORY}))
        assert {kind for row in balances for kind in row['business_kinds']} == {'SAMPLE', 'WORKSHOP_MISC', 'PURCHASE'}
        positions = ok(client.get('/api/carton-procurement/inventory/positions', params={'factory_id': FACTORY}))
        assert {row['lines'][0]['id'] for row in (sample, misc)} <= {row['order_line_id'] for row in positions}
        settlement = ok(client.get('/api/carton-procurement/supplier-settlements/workspace', params={'factory_id': FACTORY, 'period': '2026-10'}))
        assert {f"RECEIPT:{line['id']}" for line in result['receipts'][0]['lines']} <= {row['source_key'] for row in settlement['sources']}
        duplicate = deepcopy(payload); duplicate['request_id'] = uuid4().hex
        assert client.post(path, json=duplicate).status_code == 409
        receipt = result['receipts'][0]
        login_as(client, 'admin')
        ok(client.post(f"/api/carton-procurement/receipts/{receipt['id']}/reverse", json={'factory_id': FACTORY, 'expected_revision': receipt['revision'], 'reason': '更正原单验收记录'}))
        group = ok(client.get('/api/carton-unified-deliveries/' + result['delivery_id'], params={'factory_id': FACTORY}))
        assert group['requires_correction']
        original = group['formal']
        correction = command(acceptance_date='2026-10-18', formal=dict(expected_revision=original['revision'],
            new_delivery_confirmation=True, correction_reason='按原送货单更正', lines=[
                dict(shipment_line_id=line['id'], received_quantity='10', unit_price='0', price_action='PENDING', price_reason='等待东康核价',
                     location_allocations=[dict(location_id=place['id'], quantity='10')]) for line in original['lines']]))
        updated = ok(client.post('/api/carton-unified-deliveries/' + group['id'] + '/receive', json=correction))
        assert not updated['requires_correction']
        login_as(client, 'warehouse_keeper')
        assert ok(client.post(path, json=payload)) == result
        from app.models.auth import AuthUser, AuthPermission, AuthUserPermissionOverride
        with SessionLocal() as db:
            actor = db.scalar(select(AuthUser).where(AuthUser.username == 'warehouse_keeper'))
            permission = db.scalar(select(AuthPermission).where(AuthPermission.code == 'carton_procurement:receipt_write'))
            db.add(AuthUserPermissionOverride(id='deny-replay-receipt', user_id=actor.id, permission_id=permission.id,
                effect='deny', factory_id=FACTORY, department='*', status='active', reason='测试重放前撤销收料权限'))
            db.commit()
        assert client.post(path, json=payload).status_code == 403
        from test_carton_supplier_portal import supplier_login
        supplier_login(client)
        assert client.post(path, json=payload).status_code == 403


def test_mixed_note_rolls_back_all_sources_when_last_bin_is_invalid(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, _, _ = batch(client, place)
        payload['formal_lines'][-1]['location_allocations'][0]['location_id'] = 'other-factory-bin'
        response = client.post('/api/carton-unified-deliveries/warehouse-receive', json=payload)
        assert response.status_code in (404, 409, 422), response.text
        from app.db import SessionLocal
        from app.models.carton_special_requests import UnifiedDelivery, SpecialShipment
        from app.models.carton_supplier_portal import SupplierShipment
        from app.models.carton_procurement import CartonInventoryMovement, CartonReceipt
        with SessionLocal() as db:
            for model in (UnifiedDelivery, SpecialShipment, SupplierShipment, CartonInventoryMovement, CartonReceipt):
                assert db.scalar(select(func.count()).select_from(model)) == 0, model


def test_manual_note_continues_distinct_papers_and_keeps_one_original(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, sample, misc = batch(client, place)
        endpoint = '/api/carton-unified-deliveries/warehouse-receive'
        orders = '/api/carton-procurement/orders'
        order = ok(client.get(orders, params={'factory_id': FACTORY}))['items'][0]
        # Warehouse can receive against locked demand while a newer purchase change is pending.
        order = ok(client.post(f"{orders}/{order['order_no']}/append", json={
            'factory_id': FACTORY, 'expected_revision': order['revision'], 'additional_quantity': '120',
            'issue_to_supplier': False}))
        first_payload = dict(payload, formal_lines=payload['formal_lines'][1:2], order_revisions={sample['order_no']: sample['revision']})
        first = ok(client.post(endpoint, json=first_payload))
        continued = dict(payload, request_id=uuid4().hex, formal_lines=payload['formal_lines'][::2],
            order_revisions={order['order_no']: order['revision'], misc['order_no']: misc['revision']})
        second = ok(client.post(endpoint, json=continued))
        assert second['delivery_id'] == first['delivery_id'] and len(second['receipts']) == 1
        assert ok(client.post(endpoint, json=continued)) == second
        current = ok(client.get(orders, params={'factory_id': FACTORY}))['items'][0]
        third = dict(payload, request_id=uuid4().hex, special_requests=[],
            order_revisions={current['order_no']: current['revision']},
            formal_lines=[dict(payload['formal_lines'][0], order_line_id=current['lines'][1]['id'])])
        assert client.post(endpoint, json=dict(third, delivery_date='2026-10-19')).status_code == 409
        result = ok(client.post(endpoint, json=third))
        assert result['delivery_id'] == first['delivery_id'] and len(result['receipts']) == 1
        assert result['receipts'][0]['original_delivery_note_no'] == payload['delivery_note_no']
        duplicate = client.post(endpoint, json=dict(third, request_id=uuid4().hex))
        assert duplicate.status_code == 409 and '所选纸品已在此送货单登记' in duplicate.json()['detail']
        group = ok(client.get('/api/carton-unified-deliveries/' + first['delivery_id'], params={'factory_id': FACTORY}))
        assert group['status'] == 'RECEIVED' and len(group['lines']) == 4 and len(group['receipts']) == 3
        assert {sample['order_no'], misc['order_no']} <= {line['order_no'] for line in group['formal']['lines']}
        assert not group['special']


def continued_legacy_note(client, warehouse_price):
    place = setup(client)
    payload, _, _ = batch(client, place, regular_only=True)
    order_url = '/api/carton-procurement/orders'
    order = ok(client.get(order_url, params={'factory_id': FACTORY}))['items'][0]
    payload['formal_lines'][0].update(unit_price=warehouse_price, zero_price_kind='PENDING' if warehouse_price == '0' else None)
    original = ok(client.post('/api/carton-procurement/receipts', json={
        **{key: payload[key] for key in ('factory_id', 'delivery_note_no', 'delivery_date', 'acceptance_date')},
        'supplier_id': order['supplier_id'], 'post_immediately': True, 'request_id': uuid4().hex,
        'lines': payload['formal_lines']}), 201)
    order = ok(client.get(order_url, params={'factory_id': FACTORY}))['items'][0]
    payload['order_revisions'][order['order_no']] = order['revision']
    payload['formal_lines'][0]['order_line_id'] = order['lines'][1]['id']
    payload['special_requests'] = []
    result = ok(client.post('/api/carton-unified-deliveries/warehouse-receive', json=payload))
    assert len(result['receipts']) == 1
    receipt = result['receipts'][0]
    assert receipt['id'] != original['id'] and receipt['original_delivery_note_no'] == original['delivery_note_no']
    group = ok(client.get('/api/carton-unified-deliveries/' + result['delivery_id'], params={'factory_id': FACTORY}))
    return original, receipt, group


def test_legacy_manual_note_continues_without_reposting_first_paper(monkeypatch):
    with make_client(monkeypatch) as client:
        original, receipt, group = continued_legacy_note(client, '1')
        assert group['status'] == 'RECEIVED'
        assert {batch['receipt_id'] for batch in group['receipts']} == {original['id'], receipt['id']}
        from test_carton_supplier_manual_evidence import import_note, workbook_for
        from test_carton_supplier_portal import supplier_login
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonInventoryMovement
        from app.services.carton_price_correction import source
        supplier_login(client)
        original_file = workbook_for(group)
        preview = import_note(client, original_file, confirm=False)
        assert preview['receipt_link_ready'], (preview['issues'], preview.get('rows'))
        ok(import_note(client, original_file))
        with SessionLocal() as db:
            movements = list(db.scalars(select(CartonInventoryMovement).where(CartonInventoryMovement.movement_type == 'INBOUND')))
            assert {row.source_id: row.quantity for row in movements} == {original['id']: Decimal(10), receipt['id']: Decimal(10)}
            for batch in (original, receipt):
                row = source(db, FACTORY, batch['lines'][0]['id'])
                assert row['cost'] == Decimal(1)
                assert Decimal(row['evidence']['supplier_unit_price']) == 3
                assert row['payable'] is None


def test_unreviewed_manual_receipt_uses_supplemental_original_for_first_price(monkeypatch):
    import csv
    from io import StringIO
    import pytest
    from fastapi import HTTPException
    from scripts.audit_carton_price_cutover import audit
    from test_carton_supplier_manual_evidence import workbook_for, import_note
    from test_carton_supplier_portal import supplier_login
    from test_carton_price_corrections_integrated import command as price_command

    with make_client(monkeypatch) as client:
        original, _, group = continued_legacy_note(client, '0')
        line_id = original['lines'][0]['id']
        from app.db import SessionLocal
        from app.services import carton_price_correction as pricing, carton_supplier_manual_evidence as evidence
        from app.services.identity_policy import fresh_actor
        with SessionLocal() as db:
            before = pricing.source(db, FACTORY, line_id)
            assert before['review'] is None and before['evidence'] is None
            old_fingerprint = before['source_fingerprint']

        supplier_login(client)
        original_file = workbook_for(group, price=3)
        ok(import_note(client, original_file))
        with SessionLocal() as db:
            current = pricing.source(db, FACTORY, line_id)
            assert current['review'] is None and current['evidence'] is not None
            assert current['source_fingerprint'] != old_fingerprint
            quote = current['evidence']
            assert Decimal(quote['supplier_unit_price']) == 3
            snapshot = StringIO()
            audit(db, snapshot, FACTORY)
            row = next(row for row in csv.DictReader(snapshot.getvalue().splitlines()) if row['收料行'] == line_id)
            assert Decimal(row['后补供应商报价']) == 3 and '在途提议' in row['分类']
            # Exercise the per-line conflict check separately from the whole-file duplicate guard.
            kind, shipment, paper = current['binding']
            actor = fresh_actor(db, quote['uploaded_by'])
            with pytest.raises(HTTPException) as conflict:
                evidence.adopt(db, actor, current['line'], supplier_id=original['supplier_id'], shipment_id=shipment,
                               shipment_line_id=paper, source_kind=kind, raw_price=4, evidence=quote['evidence'])
            assert conflict.value.status_code == 409
        assert import_note(client, workbook_for(group, price=4)).status_code == 409

        login_as(client, 'admin')
        url = '/api/carton-procurement/price-corrections/' + line_id
        current = ok(client.get(url, params={'factory_id': FACTORY}))
        assert current['supplier_evidence'] == quote and current['status'] == 'PENDING_WAREHOUSE'
        proposal = price_command(current, 'PROPOSE', proposed_unit_price='3', document_no='历史含价原单',
                                 document_date=original['acceptance_date'])
        applied = ok(client.post(url + '/actions', json=proposal))
        assert applied['status'] == 'APPLIED'
        assert Decimal(applied['current_cost_unit_price']) == Decimal(applied['current_unit_price']) == 3


def test_concurrent_retry_and_explicit_warehouse_zero_remain_one_unconfirmed_proposal(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, _, _ = batch(client, place)
        payload['formal_lines'][0].update(unit_price='0', zero_price_kind='FREE')
        path = '/api/carton-unified-deliveries/warehouse-receive'
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: client.post(path, json=payload), range(2)))
        assert ok(results[0]) == ok(results[1])
        formal_receipt = next(row for row in ok(results[0])['receipts'] if not row['special_request_id'])
        assert formal_receipt['lines'][0]['zero_price_kind'] == 'PENDING'
        from app.db import SessionLocal
        from app.models.carton_price_review import CartonPriceReview
        from app.models.carton_special_requests import UnifiedDelivery
        with SessionLocal() as db:
            row = db.scalar(select(CartonPriceReview).where(CartonPriceReview.source_kind == 'REGULAR'))
            assert row.original_unit_price is None and row.proposed_unit_price == 0 and row.status == 'PROPOSED'
            assert db.scalar(select(func.count()).select_from(UnifiedDelivery)) == 0


def test_pre_bridge_direct_and_unified_receipt_request_fingerprints_remain_replayable():
    import hashlib, json
    from types import SimpleNamespace
    from app.schemas.carton_supplier_portal import ShipmentReceive
    from app.schemas.carton_unified_deliveries import Receive
    from app.services import carton_supplier_portal as portal, carton_special_requests as special
    direct = ShipmentReceive.model_validate(command(expected_revision=1, acceptance_date='2026-10-18', lines=[dict(shipment_line_id='original-paper', received_quantity='1', unit_price='1')]))
    legacy = direct.model_dump(mode='json'); legacy['lines'][0].pop('replenishment_issue_id')
    # This historical request predates both source bridging and per-line short-close fields.
    legacy['lines'][0].pop('close_remaining')
    # The portal has other established compatibility omissions.
    normalized = json.loads(json.dumps(legacy))
    normalized.pop('new_delivery_confirmation')
    normalized.pop('remaining_action')
    for line in normalized['lines']:
        line.pop('workshop_id')
        line.pop('price_action'); line.pop('price_reason')
    expected = hashlib.sha256(json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert portal.fingerprint(direct) == expected
    root = Receive.model_validate(command(acceptance_date='2026-10-18', formal=direct.model_dump(mode='json', include={'expected_revision', 'lines'})))
    legacy = root.model_dump(mode='json'); legacy['formal']['lines'][0].pop('replenishment_issue_id')
    legacy['formal']['lines'][0].pop('close_remaining')
    digest = hashlib.sha256(special.pack(dict(action='UNIFIED_RECEIVE', id='old-group', payload=legacy, extra=None)).encode()).hexdigest()
    event = SimpleNamespace(detail_json=special.pack(dict(fingerprint=digest, response={'saved': True})))
    db = SimpleNamespace(scalar=lambda _: event)
    assert special.replay(db, SimpleNamespace(id='original-actor'), root, 'UNIFIED_RECEIVE', 'old-group')[1] == {'saved': True}


def test_free_replacement_keeps_original_stock_cost_and_no_extra_payable(monkeypatch):
    from test_carton_replenishment_api import setup as replacement_setup, body, replenish
    with make_client(monkeypatch) as client:
        order, stocks = replacement_setup(client, monkeypatch)
        updated = ok(replenish(client, order, body(order, stocks, 'SUPPLIER', 2)), 201)
        order, issue = updated['order'], updated['issue']
        place = next(row['location_id'] for row in stocks if row['order_line_id'] == order['lines'][0]['id'])
        payload = command(delivery_note_no='WB-REPLACEMENT', delivery_date='2026-08-05', acceptance_date='2026-08-05',
            order_revisions={order['order_no']: order['revision']}, formal_lines=[dict(source_type='FORMAL_ORDER',
                order_line_id=order['lines'][0]['id'], delivered_quantity='2', received_quantity='2', unit_price='0',
                zero_price_kind='FREE', replenishment_issue_id=issue['id'], location_allocations=[dict(location_id=place, quantity='2')])])
        result = ok(client.post('/api/carton-unified-deliveries/warehouse-receive', json=payload))
        line = result['receipts'][0]['lines'][0]
        assert line['replenishment_issue_id'] == issue['id'] and Decimal(line['unit_price']) == 2
        assert Decimal(line['settlement_unit_price']) == 0
        statement = ok(client.get('/api/carton-procurement/supplier-settlements/workspace', params={'factory_id': FACTORY, 'period': '2026-08'}))
        assert not any(row['source_key'] == 'RECEIPT:' + line['id'] for row in statement['sources'])
        receipt = result['receipts'][0]
        ok(client.post(f"/api/carton-procurement/receipts/{receipt['id']}/reverse", json=dict(factory_id=FACTORY, expected_revision=receipt['revision'], reason='按原补单核实更正')))
        group = ok(client.get('/api/carton-unified-deliveries/' + result['delivery_id'], params={'factory_id': FACTORY}))
        correction = command(acceptance_date='2026-08-05', formal=dict(expected_revision=group['formal']['revision'], correction_reason='按原批次更正补货', new_delivery_confirmation=True,
            lines=[dict(shipment_line_id=group['formal']['lines'][0]['id'], received_quantity='2', unit_price='0', price_action='PENDING', price_reason='原免费补单价格待核', location_allocations=[dict(location_id=place, quantity='2')])]))
        corrected = ok(client.post('/api/carton-unified-deliveries/' + group['id'] + '/receive', json=correction))
        active = next(row for row in corrected['receipts'] if row['status'] == 'POSTED')
        detail = ok(client.get('/api/carton-procurement/receipts/' + (active.get('id') or active['receipt_id']), params={'factory_id': FACTORY}))
        assert detail['lines'][0]['replenishment_issue_id'] == issue['id']
        assert Decimal(detail['lines'][0]['unit_price']) == 2 and Decimal(detail['lines'][0]['settlement_unit_price']) == 0


def test_all_rejected_superseded_receipt_keeps_original_delivery_link(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, _, _ = batch(client, place)
        payload['formal_lines'] = payload['formal_lines'][:1]
        order = ok(client.get('/api/carton-procurement/orders', params={'factory_id': FACTORY}))['items'][0]
        payload['order_revisions'] = {order['order_no']: order['revision']}
        payload['formal_lines'][0].update(rejected_quantity='10', location_allocations=[])
        result = ok(client.post('/api/carton-unified-deliveries/warehouse-receive', json=payload))
        receipt = result['receipts'][0]
        ok(client.post(f"/api/carton-procurement/receipts/{receipt['id']}/reverse", json={'factory_id': FACTORY, 'expected_revision': receipt['revision'], 'reason': '核实原批退回记录'}))
        group = ok(client.get('/api/carton-unified-deliveries/' + result['delivery_id'], params={'factory_id': FACTORY}))
        correction = command(acceptance_date='2026-10-18', formal=dict(expected_revision=group['formal']['revision'], correction_reason='按原单更正退回数量',
            new_delivery_confirmation=True, lines=[dict(shipment_line_id=group['formal']['lines'][0]['id'], received_quantity='10', unit_price='1',
                price_action='PROPOSE', price_reason='仓库记录待双方核实', location_allocations=[dict(location_id=place['id'], quantity='10')])]))
        ok(client.post('/api/carton-unified-deliveries/' + group['id'] + '/receive', json=correction))
        original = ok(client.get('/api/carton-procurement/receipts/' + receipt['id'], params={'factory_id': FACTORY}))
        assert original['delivery_id'] == result['delivery_id'] and original['status'] == 'REVERSED'
