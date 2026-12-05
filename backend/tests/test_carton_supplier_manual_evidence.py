"""Supplier originals provide one side of the receipt-line price agreement."""
import json
from io import BytesIO
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from test_molding_sample_api import make_client, login_as
from test_carton_special_requests import setup, command, ok, isolated_database_directory
from test_carton_unified_deliveries import issued_sample
from test_carton_supplier_portal import supplier_login, setup_portal, accept_all, _dongkang_delivery_file
from test_carton_supplier_receipt_link import manual_receipt, late_note, link_body, evidence


def workbook_for(group, price=3, quantity_change=0):
    workbook = Workbook(); sheet = workbook.active
    sheet.append(["送货单号", "日期", "客户", "客户单号", "客户料号", "纸品类型", "纸质", "规格", "数量", "单价"])
    for index, line in enumerate(group["lines"]):
        contract = line["order_no"] if line.get("business_kind") in {"SAMPLE", "MISC"} else line.get("contract_no", "")
        sheet.append([group["delivery_note_no"], group["delivery_date"], "华兴", contract,
            line.get("item_no", ""), line["packaging_type"], line["paper_quality"], line["specification"],
            float(line["quantity"]) + (quantity_change if index == 0 else 0), price])
    output = BytesIO(); workbook.save(output)
    return output.getvalue()


def import_note(client, content, *, confirm=True):
    path = "/api/carton-supplier/shipments/"
    preview = ok(client.post(path + "import-preview", files={"file": ("late.xlsx", content)}))
    group = preview["groups"][0]
    if not confirm: return group
    assert group["receipt_link_ready"], group
    data = {"sha256": preview["sha256"], "selections": json.dumps([dict(factory_id="huaxing",
        delivery_note_no=group["delivery_note_no"], registration_mode="EXISTING_RECEIPT")])}
    return client.post(path + "import-confirm", files={"file": ("late.xlsx", content)}, data=data)


@pytest.mark.parametrize("kind,price", [("SAMPLE", 2), ("SAMPLE", 3), ("WORKSHOP_MISC", 3), ("SAMPLE", 0), ("WORKSHOP_MISC", None)])
def test_special_manual_original_requires_matching_warehouse_evidence_without_second_receipt(monkeypatch, kind, price):
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client, kind)
        login_as(client, "admin")
        response = client.post("/api/carton-unified-deliveries/warehouse-receive", json=command(
            delivery_note_no="LATE-SPECIAL", delivery_date="2026-10-18", acceptance_date="2026-10-18",
            order_revisions={row['order_no']: row['revision']}, formal_lines=[dict(source_type='FORMAL_ORDER',
                order_line_id=row['lines'][0]['id'], delivered_quantity='10', received_quantity='10', unit_price='2',
                location_allocations=[{'location_id': place['id'], 'quantity': '10'}])]))
        received = ok(response)
        group = ok(client.get('/api/carton-unified-deliveries/' + received['delivery_id'], params={'factory_id': 'huaxing'}))
        before = evidence()
        supplier_login(client)
        mismatch = import_note(client, workbook_for(group, quantity_change=1), confirm=False)
        assert not mismatch['receipt_link_ready'] and not mismatch['ready']
        from app.db import SessionLocal
        from app.models.carton_supplier_settlement import CartonSupplierSettlement
        from app.models.carton_procurement import CartonReceipt
        with SessionLocal() as db:
            receipt = db.get(CartonReceipt, received['receipts'][0]['id'])
            db.add(CartonSupplierSettlement(id='TEST-LOCK', factory_id='huaxing', supplier_id=receipt.supplier_id,
                period='2026-10', currency='CNY', version=1, revision=1, status='CONFIRMED', source_fingerprint='0'*64,
                created_at='2026-11-01', updated_at='2026-11-01', created_by='user-admin'))
            db.commit()
        content = workbook_for(group, price=price)
        assert not import_note(client, content, confirm=False)['receipt_link_ready']
        with SessionLocal() as db:
            db.get(CartonSupplierSettlement, 'TEST-LOCK').status = 'DRAFT'; db.commit()
        assert import_note(client, content).status_code == 200
        assert import_note(client, content).status_code == 200
        assert import_note(client, workbook_for(group, price=4)).status_code == 409
        after = evidence()
        assert after[:2] == before[:2]
        from app.db import SessionLocal
        from app.models.carton_price_review import CartonPriceReview
        from app.services import carton_price_correction as flow
        from app.services.carton_supplier_manual_evidence import PRICE_EVIDENCE
        from app.models.carton_procurement import CartonAuditEvent
        with SessionLocal() as db:
            review = db.scalar(select(CartonPriceReview))
            recorded = list(db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.event_type == PRICE_EVIDENCE)))
            assert len(recorded) == int(bool(price))
            assert review.original_unit_price is None
            row = flow.source(db, 'huaxing', review.receipt_line_id)
            assert row['cost'] == Decimal(2)
            if price == 2:
                assert row['state']['proposal']['status'] == 'SUPPLIER_CONFIRMED'
                assert review.status != 'CONFIRMED' and row['payable'] is None  # reopened reconciliation needs supervisor review
            else:
                assert review.status != 'CONFIRMED' and row['payable'] is None
            if price:
                assert Decimal(row['evidence']['supplier_unit_price']) == price


def test_matching_supplier_original_without_any_financial_blockers_needs_supervisor(monkeypatch):
    from test_carton_price_corrections_integrated import command as price_command
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client, "SAMPLE")
        login_as(client, "warehouse_keeper")
        received = ok(client.post("/api/carton-unified-deliveries/warehouse-receive", json=command(
            delivery_note_no="NO-PRICE-AUTOPOST", delivery_date="2026-10-18", acceptance_date="2026-10-18",
            order_revisions={row["order_no"]: row["revision"]}, formal_lines=[dict(source_type="FORMAL_ORDER",
                order_line_id=row["lines"][0]["id"], delivered_quantity="10", received_quantity="10", unit_price="2",
                location_allocations=[dict(location_id=place["id"], quantity="10")])])))
        group = ok(client.get("/api/carton-unified-deliveries/" + received["delivery_id"], params={"factory_id": "huaxing"}))
        line = received["receipts"][0]["lines"][0]["id"]
        supplier_login(client)
        ok(import_note(client, workbook_for(group, price=2)))
        login_as(client, "carton_supervisor")
        url = "/api/carton-procurement/price-corrections/" + line
        pending = ok(client.get(url, params={"factory_id": "huaxing"}))
        assert pending["status"] == "SUPPLIER_CONFIRMED" and not pending["blockers"]
        assert pending["current_unit_price"] is None and Decimal(pending["current_cost_unit_price"]) == 2
        applied = ok(client.post(url + "/actions", json=price_command(pending, "FINAL_CONFIRM")))
        assert applied["status"] == "APPLIED" and Decimal(applied["current_unit_price"]) == 2
        assert applied["proposal"]["supplier_review"]["by"] != applied["proposal"]["applied_by"]


def test_legacy_link_adopts_supplier_price_and_preserves_stock(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client); order = accept_all(client)
        receipt = manual_receipt(client, order)
        before = evidence()
        shipment, _, _ = late_note(client, order, content=_dongkang_delivery_file(order, source_price=3))
        login_as(client, 'admin')
        result = client.post(f"/api/carton-supplier/internal/shipments/{shipment['id']}/link-receipt", json=link_body(shipment, receipt))
        assert result.status_code == 200, result.text
        after = evidence()
        assert after[:2] == before[:2]
        assert after[2] and all(row['unit_price'] is None for row in after[2])
        assert all(not row.get('supplier_price_update') for row in after[2])


def test_mixed_manual_note_adopts_all_three_types_atomically(monkeypatch):
    import test_carton_warehouse_receiving as mixed
    with make_client(monkeypatch) as client:
        place = setup(client)
        payload, sample_order, misc_order = mixed.batch(client, place)
        received = ok(client.post('/api/carton-unified-deliveries/warehouse-receive', json=payload))
        group = ok(client.get('/api/carton-unified-deliveries/' + received['delivery_id'], params={'factory_id': 'huaxing'}))
        before = evidence()
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceiptLine
        with SessionLocal() as db:
            sample_id = db.scalar(select(CartonReceiptLine.id).where(CartonReceiptLine.order_line_id == sample_order['lines'][0]['id']))
            misc_id = db.scalar(select(CartonReceiptLine.id).where(CartonReceiptLine.order_line_id == misc_order['lines'][0]['id']))
        from test_carton_price_corrections_integrated import command as price_command
        base = '/api/carton-procurement/price-corrections/'
        detail = lambda identifier: ok(client.get(base+identifier, params={'factory_id':'huaxing'}))
        login_as(client, 'warehouse_keeper')
        proposal = price_command(detail(sample_id), 'PROPOSE', proposed_unit_price='4',
                                 document_no='原仓管人工提议', document_date='2026-10-18')
        first = ok(client.post(base+sample_id+'/actions', json=proposal))
        assert first['status'] == 'PENDING_APPROVAL'
        supplier_login(client)
        # Identical sample/misc paper specs do not permit exchanging order identities.
        sample = next(line for line in group['lines'] if line['business_kind'] == 'SAMPLE')
        misc = next(line for line in group['lines'] if line['business_kind'] == 'MISC')
        wrong = dict(group, lines=[dict(line, order_no=misc['order_no']) if line['id'] == sample['id'] else line
                                   for line in group['lines']])
        assert not import_note(client, workbook_for(wrong), confirm=False)['receipt_link_ready']
        content = workbook_for(group)
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        ready_to_upload = Barrier(2)
        def upload():
            ready_to_upload.wait(timeout=15)
            return import_note(client, content)
        with ThreadPoolExecutor(max_workers=2) as pool:
            submitted = [pool.submit(upload) for _ in range(2)]
            replies = [future.result() for future in submitted]
        assert all(reply.status_code == 200 for reply in replies), [reply.text for reply in replies]
        assert evidence()[:2] == before[:2]
        assert import_note(client, content).status_code == 200
        login_as(client, 'admin')
        conflict = detail(sample_id)
        assert conflict['status'] == 'STALE' and conflict['proposal']['id'] == first['proposal']['id']
        assert len(conflict['versions']) == 1 and Decimal(conflict['proposed_unit_price']) == 4
        assert conflict['current_cost_unit_price'] is None and conflict['current_unit_price'] is None
        from app.db import SessionLocal
        from app.models.carton_price_review import CartonPriceReview
        with SessionLocal() as db:
            from app.models.carton_procurement import CartonAuditEvent
            from app.services.carton_supplier_manual_evidence import PRICE_EVIDENCE
            recorded = list(db.scalars(select(CartonAuditEvent.entity_id).where(CartonAuditEvent.event_type == PRICE_EVIDENCE)))
            assert len(recorded) == len(set(recorded)) == 3
            reviews = list(db.scalars(select(CartonPriceReview)))
            assert len(reviews) == 3
            assert all(row.status != 'CONFIRMED' for row in reviews)
            from app.services import carton_price_correction as flow
            for review in reviews:
                row = flow.source(db, 'huaxing', review.receipt_line_id)
                assert row['payable'] is None
                assert Decimal(row['evidence']['supplier_unit_price']) == 3


        # Supplier-first agreement on a different receipt line uses only that line's evidence.
        ready = detail(misc_id)
        own = price_command(ready, 'PROPOSE', proposed_unit_price='3', document_no='车间原价核实',
                            document_date='2026-10-18')
        applied = ok(client.post(base+misc_id+'/actions',json=own))
        assert applied['status'] == 'APPLIED'
        assert Decimal(applied['current_cost_unit_price']) == Decimal(applied['current_unit_price']) == 3
        stale = detail(sample_id)
        assert stale['status'] == 'STALE'
        revised = price_command(stale, 'PROPOSE', proposed_unit_price='3', document_no='复核样板原件',
                                document_date='2026-10-18')
        aligned = ok(client.post(base+sample_id+'/actions', json=revised))
        assert aligned['status'] == 'APPLIED' and len(aligned['versions']) == 2
        assert Decimal(aligned['current_cost_unit_price']) == Decimal(aligned['current_unit_price']) == 3
        assert evidence()[:2] == before[:2]


def test_all_rejected_manual_original_still_protects_acceptance_month(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client)
        login_as(client, 'admin')
        received = ok(client.post('/api/carton-unified-deliveries/warehouse-receive', json=command(
            delivery_note_no='ALL-REJECTED', delivery_date='2026-09-30', acceptance_date='2026-10-01',
            order_revisions={row['order_no']: row['revision']}, formal_lines=[dict(source_type='FORMAL_ORDER',
                order_line_id=row['lines'][0]['id'], delivered_quantity='10', received_quantity='10', rejected_quantity='10',
                difference_reason='实到纸品不合格，本次全部拒收', unit_price='2', location_allocations=[])])))
        group = ok(client.get('/api/carton-unified-deliveries/' + received['delivery_id'], params={'factory_id': 'huaxing'}))
        from app.db import SessionLocal
        from app.models.carton_supplier_settlement import CartonSupplierSettlement
        from app.models.carton_procurement import CartonReceipt
        with SessionLocal() as db:
            receipt = db.get(CartonReceipt, received['receipts'][0]['id'])
            db.add(CartonSupplierSettlement(id='CLOSED-ACCEPTANCE', factory_id='huaxing', supplier_id=receipt.supplier_id,
                period='2026-10', currency='CNY', version=1, revision=1, status='CONFIRMED', source_fingerprint='0'*64,
                created_at='2026-11-01', updated_at='2026-11-01', created_by='user-admin'))
            db.commit()
        supplier_login(client)
        preview = import_note(client, workbook_for(group), confirm=False)
        assert not preview['receipt_link_ready'] and any('已确认' in issue for issue in preview['issues'])
