"""Zero receipts distinguish free goods from unresolved prices without blocking stock."""
from decimal import Decimal
from test_molding_sample_api import make_client, login_as
from test_carton_price_corrections_integrated import INTERNAL as PRICES, command as price_command
from test_carton_procurement_api import _freeze_carton_time
from test_carton_transaction_guards_api import BASE, order, confirm, ledger
from test_carton_direct_receipt_api import payload


def test_zero_price_declarations_post_once_and_keep_monthly_meaning(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        row = order(client)
        body = payload(row)
        body['acceptance_date'] = '2026-08-05'
        for line, kind in zip(body['lines'], ['FREE', 'PENDING']):
            line.update(unit_price='0', zero_price_kind=kind)
        for value in ['-1', '2']:
            body['lines'][0]['unit_price'] = value
            assert client.post(BASE + '/receipts', json=body).status_code == 422
            assert ledger(client) == []
        body['lines'][0]['unit_price'] = '0'
        response = client.post(BASE + '/receipts', json=body)
        assert response.status_code == 201, response.text
        receipt = response.json()
        assert receipt['status'] == 'POSTED'
        assert [line['zero_price_kind'] for line in receipt['lines']] == ['FREE', 'PENDING']
        assert client.post(BASE + '/receipts', json=body).json() == receipt
        assert len(ledger(client)) == 2
        from app.db import SessionLocal
        from app.services.carton_supplier_settlement import sources
        with SessionLocal() as db:
            rows, *_ = sources(db, 'huaxing', row['supplier_id'], '2026-08', 'CNY')
            by_id = {item['source_key']: item for item in rows}
            free = by_id['RECEIPT:' + receipt['lines'][0]['id']]
            pending = by_id['RECEIPT:' + receipt['lines'][1]['id']]
            assert Decimal(free['unit_price']) == 0 and Decimal(free['amount']) == 0
            assert not free['issues']
            assert pending['unit_price'] is None and pending['amount'] is None
            assert '入库单价待核实' in pending['issues']
        movements = ledger(client)
        free_movement = next(m for m in movements if m['source_line_id'] == receipt['lines'][0]['id'])
        pending_movement = next(m for m in movements if m['source_line_id'] == receipt['lines'][1]['id'])
        assert Decimal(free_movement['cost_amount']) == 0
        assert pending_movement['cost_amount'] is None
        assert receipt['lines'][0]['pending_cost_movement_id'] is None
        assert receipt['lines'][1]['pending_cost_movement_id'] == pending_movement['id']
        legacy = client.post(BASE + f"/inventory/movements/{pending_movement['id']}/price-confirmation", json={
            'factory_id': 'huaxing', 'unit_price': '2.5', 'reason': '供应商报价核实'})
        assert legacy.status_code == 409, legacy.text
        price_url = PRICES + f"/{receipt['lines'][1]['id']}"
        current = client.get(price_url, params={'factory_id': 'huaxing'})
        assert current.status_code == 200, current.text
        def propose(detail):
            return client.post(price_url + '/actions', json=price_command(detail, 'PROPOSE',
                proposed_unit_price='2.5', reason='核实原收料单价'))
        assert propose(current.json()).status_code == 403
        login_as(client, 'carton_supervisor')
        from app.models.carton_procurement import CartonInventoryMovement
        with SessionLocal.begin() as db:
            db.get(CartonInventoryMovement, pending_movement['id']).document_no = 'OTHER-ORIGINAL-NOTE'
        mismatched = client.get(price_url, params={'factory_id': 'huaxing'})
        assert mismatched.status_code == 200, mismatched.text
        rejected = propose(mismatched.json())
        assert rejected.status_code == 409, rejected.text
        with SessionLocal.begin() as db:
            db.get(CartonInventoryMovement, pending_movement['id']).document_no = receipt['delivery_note_no']
        current = client.get(price_url, params={'factory_id': 'huaxing'})
        assert current.status_code == 200, current.text
        saved = propose(current.json())
        assert saved.status_code == 200, saved.text
        assert saved.json()['status'] == 'APPLIED'
        assert Decimal(saved.json()['current_cost_unit_price']) == Decimal('2.5')
        assert Decimal(saved.json()['current_unit_price']) == Decimal('2.5')
        detail = client.get(BASE + f"/receipts/{receipt['id']}", params={'factory_id': 'huaxing'})
        assert detail.status_code == 200, detail.text
        assert all(line['pending_cost_movement_id'] is None for line in detail.json()['lines'])
        from app.services.carton_settlement_collaboration import build
        with SessionLocal() as db:
            rows, fingerprint, *_ = sources(db, 'huaxing', row['supplier_id'], '2026-08', 'CNY')
            assert all(item['unit_price'] is not None for item in rows)
            settlement = build(db, 'huaxing', row['supplier_id'], '2026-08', 'CNY', rows, fingerprint)
            pending_key = 'RECEIPT:' + receipt['lines'][1]['id']
            supplier_line = next(item for item in settlement['lines'] if item['source_key'] == pending_key)
            assert Decimal(supplier_line['unit_price']) == Decimal('2.5')
            assert Decimal(supplier_line['amount']) == Decimal(supplier_line['quantity']) * Decimal('2.5')
            original = db.get(CartonInventoryMovement, pending_movement['id'])
            assert original.unit_price == 0 and original.document_no == receipt['delivery_note_no']


def test_unclassified_zero_and_legacy_drafts_default_to_pending(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'warehouse_keeper')
        _freeze_carton_time(monkeypatch)
        row = order(client)
        body = payload(row)
        body['post_immediately'] = False
        body['lines'][1]['unit_price'] = '0'
        saved = client.post(BASE + '/receipts', json=body)
        assert saved.status_code == 201, saved.text
        posted = confirm(client, saved.json())
        assert posted.status_code == 200, posted.text
        assert posted.json()['lines'][1]['zero_price_kind'] == 'PENDING'
        assert len(ledger(client)) == 2


def test_ad_hoc_gift_has_explicit_zero_payable(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'warehouse_keeper')
        row = order(client)
        body = payload(row)
        body['lines'] = [{'source_type': 'AD_HOC', 'customer_code': row['customer_code'],
            'item_no': 'GIFT', 'packaging_type': '外箱', 'paper_quality': 'A33',
            'specification': '30*20*15', 'delivered_quantity': '2', 'received_quantity': '2',
            'unit_price': '0', 'zero_price_kind': 'FREE'}]
        response = client.post(BASE + '/receipts', json=body)
        assert response.status_code == 422 and not ledger(client)
        from test_carton_special_requests import setup, extra_note, accept_extra, ok
        place = setup(client)
        gift = extra_note(client, quantity="2")
        ok(accept_extra(client, gift, place))
        from app.db import SessionLocal
        from app.models.carton_price_review import CartonPriceReview
        from app.services.carton_price_review import free_contract
        from sqlalchemy import select
        with SessionLocal() as db:
            review = db.scalars(select(CartonPriceReview)).one()
            assert free_contract(db, review) and review.original_unit_price == 0
        assert len(ledger(client)) == 1
