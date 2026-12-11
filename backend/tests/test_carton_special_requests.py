"""Synthetic API coverage for typed special sources and the ordinary stock bridge."""
from contextlib import closing
from io import BytesIO
from uuid import uuid4
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from test_molding_sample_api import make_client, login_as
from test_carton_supplier_portal import setup_portal, supplier_login

BASE = "/api/carton-special-requests"
SUP = "/api/carton-supplier/special-requests"
FACTORY = "huaxing"


@pytest.fixture(autouse=True)
def isolated_database_directory(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)


def command(row=None, **extra):
    return {"factory_id": FACTORY, "request_id": uuid4().hex, "expected_revision": row["revision"] if row else 0, **extra}


def create_body(kind="SAMPLE"):
    return command(kind=kind, title="测试样板纸箱", requester_name="需求员工", purpose="确认装箱与箱唛", required_date="2026-10-20",
        lines=[{"packaging_type": "外箱", "paper_quality": "A33+B", "specification": "20*10*8", "dimension_unit": "cm", "quantity": "100", "unit": "个", "mark_mode": "NONE"}])


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def setup(client):
    setup_portal(client)
    login_as(client, "admin")
    place = ok(client.post("/api/carton-procurement/inventory/locations", json={"factory_id": FACTORY, "warehouse": "测试仓", "bin_code": "SP"}), 201)
    return place


def accept(client, row):
    supplier_login(client)
    ok(client.post("/api/carton-supplier/changes/respond", json={"factory_id": row["factory_id"],
        "source_kind": "SPECIAL", "source_id": row["current_version_id"], "expected_revision": row["revision"],
        "action": "ACCEPT", "promised_date": row["required_date"], "request_id": uuid4().hex}))
    return ok(client.get(SUP + f"/{row['id']}", params={"factory_id": row["factory_id"]}))


def created(client, *, accept_order=True, kind="SAMPLE"):
    login_as(client, "admin")
    row = ok(client.post(BASE, json=create_body(kind)), 201)
    row = ok(client.post(BASE + f"/{row['id']}/send", json=command(row)))
    if accept_order:
        accept(client, row)
        login_as(client, "admin")
        row = ok(client.get(BASE + f"/{row['id']}", params={"factory_id": row["factory_id"]}))
    return row


def quote(client, row, kind="CHARGEABLE", price="2"):
    supplier_login(client)
    return ok(client.post(SUP + f"/{row['id']}/quote", json=command(row, version_id=row["current_version_id"],
        pricing_kind=kind, promised_date="2026-10-20", lines=[{"line_id": line["id"], "unit_price": "0" if kind == "FREE" else price} for line in row["lines"]])))


def approve(client, row):
    login_as(client, "admin")
    return ok(client.post(BASE + f"/{row['id']}/approve", json=command(row, quote_version_id=row["quote_version_id"])))


def ship(client, row, quantity="100", price=None):
    supplier_login(client)
    if row.get("supplier_confirmation", {}).get("status") not in {"ACCEPTED", "SUPPLIER_ORIGIN"}:
        row = accept(client, row)
    return ok(client.post(SUP + f"/{row['id']}/ship", json=command(row, version_id=row["current_version_id"],
        delivery_note_no="DN-SP-" + uuid4().hex[:12], delivery_date="2026-10-18",
        lines=[{"line_id": row["lines"][0]["id"], "quantity": quantity, "unit_price": price if price is not None else "0" if row["pricing_kind"] == "FREE" else "2", "free_confirmed": True}])))


def receive_body(row, place, quantity="61", rejected="0"):
    effective = Decimal(quantity) - Decimal(rejected)
    return command(row, acceptance_date="2026-10-18", lines=[{"shipment_line_id": row["shipments"][0]["lines"][0]["id"],
        "received_quantity": quantity, "rejected_quantity": rejected,
        "location_allocations": [{"location_id": place["id"], "quantity": str(effective)}] if effective else []}])


def receive(client, row, place, quantity="61", rejected="0"):
    login_as(client, "admin")
    payload = receive_body(row, place, quantity, rejected)
    return ok(client.post(BASE + f"/{row['id']}/shipments/{row['shipments'][0]['id']}/receive", json=payload)), payload


def test_chargeable_split_acceptance_replay_reversal_and_one_payable_source(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, INTERNAL, EXTERNAL
    with make_client(monkeypatch) as client:
        place = setup(client)
        order = issued_sample(client)
        source = native_dispatch(order)
        source['formal_lines'][0]['quantity'] = '100'
        original = ok(client.post(EXTERNAL, json=source), 201)
        login_as(client, 'admin')
        path = INTERNAL + '/' + original['id'] + '/receive'
        first = native_acceptance(original, place, '61')
        partial = ok(client.post(path, json=first))
        assert ok(client.post(path, json=first)) == partial
        assert client.post(path, json=dict(first, acceptance_date='2026-10-17')).status_code == 409
        finished = ok(client.post(path, json=native_acceptance(partial, place, '39')))
        assert finished['status'] == 'RECEIVED'
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder, CartonReceipt
        from app.services.carton_supplier_settlement import sources
        from app.services.carton_settlement_collaboration import build
        with SessionLocal() as db:
            master = db.get(CartonOrder, order['id'])
            rows, signature, _, _ = sources(db, FACTORY, master.supplier_id, '2026-10', 'CNY')
            assert len({row['source_key'] for row in rows}) == 2
            assert {row['order_kind'] for row in rows} == {'SAMPLE'}
            assert {row['order_no'] for row in rows} == {master.order_no}
            assert {row['document_no'] for row in rows} == {source['delivery_note_no']}
            assert sorted(Decimal(row['amount']) for row in rows) == [Decimal(78), Decimal(122)]
            evidence = build(db, FACTORY, master.supplier_id, '2026-10', 'CNY', rows, signature)
            assert sorted(Decimal(row['supplier_delivery']['original_quantity']) for row in evidence['sources']) == [100, 100]
            posted = db.get(CartonReceipt, next(row['receipt_id'] for row in rows if Decimal(row['quantity']) == 61))
            identifier, revision = posted.id, posted.revision
        ok(client.post('/api/carton-procurement/receipts/' + identifier + '/reverse', json=dict(
            factory_id=FACTORY, expected_revision=revision, reason='测试冲销更正')))
        current = ok(client.get(INTERNAL + '/' + original['id'], params=dict(factory_id=FACTORY)))
        assert current['requires_correction'] and Decimal(current['lines'][0]['receivable_quantity']) == 61
        assert ok(client.post(path, json=first)) == partial


def test_optional_title_and_purpose_and_delivery_price_validation(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, EXTERNAL
    with make_client(monkeypatch) as client:
        setup(client)
        row = issued_sample(client)
        assert row['contract_no'] == '' and row['item_no'] == ''
        payload = native_dispatch(row)
        line = payload['formal_lines'][0]
        line.pop('unit_price')
        assert client.post(EXTERNAL, json=payload).status_code == 422
        line['unit_price'] = '0'
        assert client.post(EXTERNAL, json=payload).status_code == 422
        line['free_confirmed'] = True
        received = ok(client.post(EXTERNAL, json=payload), 201)
        assert received['lines'][0]['free_confirmed'] and received['lines'][0]['business_kind'] == 'SAMPLE'
        assert ok(client.post(EXTERNAL, json=payload), 201) == received


def test_each_delivery_freezes_its_own_price_without_quotation(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, INTERNAL, EXTERNAL
    with make_client(monkeypatch) as client:
        place = setup(client)
        master = issued_sample(client)
        originals = []
        for quantity, price in [('40', '1.5'), ('60', '2.25')]:
            body = native_dispatch(master)
            body['formal_lines'][0].update(quantity=quantity, unit_price=price)
            original = ok(client.post(EXTERNAL, json=body), 201)
            assert Decimal(original['lines'][0]['delivery_unit_price']) == Decimal(price)
            originals.append((original, quantity, price))
        login_as(client, 'admin')
        for original, quantity, price in originals:
            form = native_acceptance(original, place, quantity)
            form['formal']['lines'][0]['unit_price'] = price
            ok(client.post(INTERNAL + '/' + original['id'] + '/receive', json=form))
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder
        from app.services.carton_supplier_settlement import sources
        with SessionLocal() as db:
            order = db.get(CartonOrder, master['id'])
            assert order.status == 'COMPLETED'
            rows = sources(db, FACTORY, order.supplier_id, '2026-10', 'CNY')[0]
            assert sorted(Decimal(item['amount']) for item in rows) == [Decimal(60), Decimal(135)]
            assert {item['document_no'] for item in rows} == {group['delivery_note_no'] for group, _, _ in originals}


def extra_note(client, *, quantity="10", price="0", factory=FACTORY):
    from test_carton_unified_deliveries import EXTERNAL
    supplier_login(client)
    payload = command(factory_id=factory, delivery_note_no="EXTRA-" + uuid4().hex[:12], delivery_date="2026-10-18",
        extra_lines=[dict(create_body()["lines"][0], quantity=quantity, unit_price=price,
                          purpose="供应商无单来货", free_confirmed=Decimal(price) == 0)])
    return ok(client.post(EXTERNAL, json=payload), 201)


def accept_extra(client, group, place, *, decision="GIFT", rejected="0", customer=""):
    from test_carton_unified_deliveries import INTERNAL
    login_as(client, "admin")
    paper = group["lines"][0]
    quantity = Decimal(paper["quantity"])
    effective = quantity - Decimal(rejected)
    line = dict(shipment_line_id=paper["id"], received_quantity=str(quantity), rejected_quantity=rejected,
        unit_price="0", no_order_decision=decision, customer_code=customer, sample_purpose="实物按来源核实",
        zero_price_kind="FREE", price_action="FREE", price_reason="确认供应商免费",
        difference_reason="供应商送错全部拒收" if not effective else "",
        location_allocations=[dict(location_id=place["id"], quantity=str(effective))] if effective else [])
    return client.post(INTERNAL + "/" + group["id"] + "/receive", json=command(factory_id=group["factory_id"], acceptance_date="2026-10-18",
        formal=dict(expected_revision=group["formal"]["revision"], lines=[line])))


def test_supplier_gift_rejects_a_charge_at_delivery(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        group = extra_note(client, price='1')
        response = accept_extra(client, group, place)
        assert response.status_code == 422 and "收费" in response.text
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt
        from sqlalchemy import select, func
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonReceipt)) == 0


def test_partial_multiline_delivery_does_not_make_unpriced_lines_free(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, EXTERNAL
    with make_client(monkeypatch) as client:
        setup(client)
        row = issued_sample(client, paper_count=2)
        payload = native_dispatch(row)
        first, second = payload["formal_lines"]
        ok(client.post(EXTERNAL, json=dict(payload, formal_lines=[first])), 201)
        second.pop('unit_price')
        later = dict(payload, delivery_note_no='SP-UNPRICED-LINE', request_id=uuid4().hex, formal_lines=[second])
        response = client.post(EXTERNAL, json=later)
        assert response.status_code == 422 and '单价' in response.text
        second.update(unit_price='0', free_confirmed=True)
        sent = ok(client.post(EXTERNAL, json=later), 201)
        assert sent['lines'][0]['free_confirmed'] and Decimal(sent['lines'][0]['delivery_unit_price']) == 0


def test_free_gift_no_customer_zero_payable_and_rejecting_all_posts_no_stock(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        rejected = extra_note(client)
        ok(accept_extra(client, rejected, place, decision='WRONG_DELIVERY', rejected='10'))
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonSupplier, CartonInventoryMovement
        from app.models.carton_special_requests import SpecialRequest
        from app.services.carton_supplier_settlement import sources
        from sqlalchemy import select, func
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonInventoryMovement)) == 0
        gift = extra_note(client, quantity='100')
        ok(accept_extra(client, gift, place))
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(SpecialRequest)) == 0
            vendor = db.scalar(select(CartonSupplier).where(CartonSupplier.supplier_code=='HEYUAN-DONGKANG',
                CartonSupplier.factory_id == FACTORY))
            values = sources(db, FACTORY, vendor.id, '2026-10', 'CNY')[0]
            assert len(values) == 1 and Decimal(values[0]['amount']) == 0 and not values[0]['issues']


@pytest.mark.parametrize("managed", [False, True])
def test_material_change_keeps_old_delivery_price_and_allows_original_receipt(monkeypatch, managed):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, EXTERNAL, INTERNAL
    from app.models.carton_supplier_portal import SupplierShipmentLine
    from app.models.carton_procurement import CartonPurchaseOrderIssue
    from sqlalchemy import select
    from test_carton_asset_quick import upload as quick_upload, enable
    with make_client(monkeypatch) as client:
        place = setup(client)
        main = issued_sample(client)
        note = ok(client.post(EXTERNAL, json=native_dispatch(main)), 201)
        from app.db import SessionLocal
        with SessionLocal() as db:
            frozen = db.get(CartonPurchaseOrderIssue, main["issue_id"]).snapshot_json
            original = db.scalar(select(SupplierShipmentLine.snapshot_json).where(SupplierShipmentLine.order_line_id == main["lines"][0]["id"]))
        login_as(client, "admin")
        if managed:
            enable(monkeypatch)
            asset = ok(quick_upload(client, owner_department="pmc-warehouse", text="收料后的箱唛变更"))
            assert asset["owner_department"] == "pmc-warehouse"
        else:
            from test_carton_mark_sharing import upload
            asset = upload(client)["asset"]
        assert asset["workflow"]["status"] == "PENDING"
        received = ok(client.post(INTERNAL + "/" + note["id"] + "/receive", json=native_acceptance(note, place, "10")))
        from app.models.carton_procurement import CartonReceiptLine
        with SessionLocal() as db:
            assert db.scalars(select(CartonReceiptLine.unit_price).where(CartonReceiptLine.receipt_id ==
                received["receipts"][0]["receipt_id"])).one() == 2
            assert db.get(CartonPurchaseOrderIssue, main["issue_id"]).snapshot_json == frozen
            assert db.scalar(select(SupplierShipmentLine.snapshot_json).where(
                SupplierShipmentLine.order_line_id == main["lines"][0]["id"])) == original


def test_public_ad_hoc_and_forged_special_source_cannot_create_payable(monkeypatch):
    with make_client(monkeypatch) as client:
        setup(client)
        payload = {"factory_id": FACTORY, "delivery_note_no": "UNKNOWN", "delivery_date": "2026-10-18", "acceptance_date": "2026-10-18",
            "lines": [{"source_type": "AD_HOC", "special_source_line_id": "forged", "packaging_type": "外箱", "paper_quality": "A33+B",
            "specification": "10*10*10", "delivered_quantity": "1", "received_quantity": "1", "unit_price": "1"}]}
        response = client.post("/api/carton-procurement/receipts", json=payload)
        assert response.status_code == 422 and "历史特殊单只供查证" in response.text
        from sqlalchemy import func, select
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonReceipt)) == 0


def test_submit_permission_is_scoped_to_own_requests_and_notifications_recheck_access(monkeypatch):
    from test_carton_order_kind import draft, BASE as ORDERS
    from test_molding_sample_api import ensure_test_user
    from test_carton_supplier_portal import grant_supplier_permissions, revoke_supplier_permission
    with make_client(monkeypatch) as client:
        setup(client)
        for name in ("engineer", "engineer_peer"):
            ensure_test_user(name)
            grant_supplier_permissions("user-" + name.replace("_","-"), permissions=("carton_procurement:special_request_submit",))
        login_as(client, "engineer")
        row = ok(client.post(ORDERS, json=draft()), 201)
        url = ORDERS + "/" + row["order_no"] + "/submit-supplier"
        payload = {"factory_id": FACTORY, "expected_revision": row["revision"]}
        assert client.post(url, json=payload).status_code == 403
        ledger = "/api/carton-unified-orders"
        scope = dict(factory_id=FACTORY, kind="SAMPLE")
        assert ok(client.get(ledger, params=scope))["total"] == 1
        login_as(client, "engineer_peer")
        assert ok(client.get(ledger, params=scope))["total"] == 0
        login_as(client, "admin")
        ok(client.post(url, json=payload))
        login_as(client, "engineer")
        assert ok(client.get(ledger, params=scope))["total"] == 0
        supplier_login(client)
        assert any(t["order_id"] == row["id"] for t in ok(client.get("/api/carton-supplier/changes",
            params={"factory_id": FACTORY}))["items"])
        revoke_supplier_permission()
        assert client.get("/api/carton-supplier/changes", params={"factory_id": FACTORY}).status_code == 403


def test_reversal_cannot_overreceive_after_replacement_and_history_units_stay_stable(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, EXTERNAL, INTERNAL
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client)
        first = native_dispatch(row)
        first["formal_lines"][0]["quantity"] = "100"
        note = ok(client.post(EXTERNAL, json=first), 201)
        login_as(client, "admin")
        body = native_acceptance(note, place, "100")
        body["formal"]["lines"][0].update(rejected_quantity="20", location_allocations=[dict(location_id=place["id"], quantity="80")])
        posted = ok(client.post(INTERNAL + "/" + note["id"] + "/receive", json=body))
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt, CartonReceiptLine
        from sqlalchemy import select
        with SessionLocal() as db:
            receipt = db.get(CartonReceipt, posted["receipts"][0]["receipt_id"])
            rid, rev = receipt.id, receipt.revision
            original_line = db.scalars(select(CartonReceiptLine).where(CartonReceiptLine.receipt_id == rid)).one()
            assert original_line.effective_quantity == 80 and original_line.unit == "个"
        supplier_login(client)
        additional = native_dispatch(row)
        additional["formal_lines"][0]["quantity"] = "21"
        assert client.post(EXTERNAL, json=additional).status_code == 409
        additional["formal_lines"][0]["quantity"] = "20"
        later = ok(client.post(EXTERNAL, json=additional), 201)
        login_as(client, "admin")
        ok(client.post(f"/api/carton-procurement/receipts/{rid}/reverse", json=dict(factory_id=FACTORY,
            expected_revision=rev, reason="测试补送后原单冲销")))
        refreshed = ok(client.get(INTERNAL + "/" + note["id"], params=dict(factory_id=FACTORY)))
        assert refreshed["requires_correction"]
        corrected = native_acceptance(refreshed, place, "101")
        corrected["formal"].update(new_delivery_confirmation=True, correction_reason="核实原送货单")
        assert client.post(INTERNAL + "/" + note["id"] + "/receive", json=corrected).status_code in (409, 422)
        assert later["lines"][0]["unit"] == "个"


def test_gift_cannot_be_repriced_and_same_second_files_stay_independent_evidence(monkeypatch):
    from test_carton_asset_quick import enable, upload
    from app.services import carton_procurement as core
    from app.models.carton_price_review import CartonPriceReview
    from app.services.carton_price_review import free_contract
    from sqlalchemy import select
    with make_client(monkeypatch) as client:
        place = setup(client)
        gift = extra_note(client)
        ok(accept_extra(client, gift, place))
        enable(monkeypatch)
        monkeypatch.setattr(core, "now_text", lambda: "2026-10-19T10:00:00+08:00")
        files = [upload(client, owner_department="pmc-warehouse", text=txt).json()
                 for txt in ("第一份独立赠送说明", "第二份独立赠送说明")]
        assert len({f["id"] for f in files}) == len({f["sha256"] for f in files}) == 2
        assert all(f["workflow"]["status"] == "PENDING" for f in files)
        from app.db import SessionLocal
        with SessionLocal() as db:
            review = db.scalars(select(CartonPriceReview)).one()
            assert free_contract(db, review) and review.original_unit_price == 0
        supplier_login(client)
        assert client.post(SUP + "/gifts", json=create_body("SUPPLIER_GIFT")).status_code == 405


def test_concurrent_identical_receiving_replays_one_stock_and_price_source(monkeypatch):
    from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, EXTERNAL, INTERNAL
    from app.models.carton_procurement import CartonReceipt, CartonInventoryMovement
    from app.models.carton_price_review import CartonPriceReview
    from sqlalchemy import func, select
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client)
        note = ok(client.post(EXTERNAL, json=native_dispatch(row)), 201)
        login_as(client, "admin")
        payload = native_acceptance(note, place, "10")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: client.post(INTERNAL + "/" + note["id"] + "/receive", json=payload), range(2)))
        assert ok(results[0]) == ok(results[1])
        from app.db import SessionLocal
        with SessionLocal() as db:
            for model in (CartonReceipt, CartonInventoryMovement, CartonPriceReview):
                assert db.scalar(select(func.count()).select_from(model)) == 1


@pytest.mark.parametrize("kind", ["SAMPLE", "WORKSHOP_MISC"])
def test_concurrent_first_acceptance_keeps_one_promise_and_replays_winner(monkeypatch, kind):
    from test_molding_sample_api import ensure_test_user
    from test_carton_supplier_portal import grant_supplier_permissions

    with make_client(monkeypatch) as client, closing(TestClient(client.app)) as peer:
        setup(client)
        from test_carton_unified_deliveries import issued_sample
        row = issued_sample(client, kind, paper_count=2, accepted=False)
        ensure_test_user("engineer_peer")
        grant_supplier_permissions("user-engineer-peer", permissions=("carton_supplier:read", "carton_supplier:approve"))
        login_as(peer, "engineer_peer")
        sessions = (client, peer)
        path = "/api/carton-supplier/changes/respond"
        base = dict(factory_id=FACTORY, source_kind="REGULAR", source_id=row["issue_id"],
                    expected_revision=row["revision"], action="ACCEPT")
        bodies = [{**base, "request_id": uuid4().hex, "promised_date": day}
                  for day in ("2026-10-25", "2026-10-28")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda session, body: session.post(path, json=body), sessions, bodies))
        assert sorted(response.status_code for response in responses) == [200, 409], [r.text for r in responses]
        winner = next(i for i, response in enumerate(responses) if response.status_code == 200)
        saved = responses[winner].json()
        assert ok(sessions[winner].post(path, json=bodies[winner])) == saved
        from app.db import SessionLocal
        from app.models.carton_supplier_portal import SupplierCommitment
        from sqlalchemy import select
        with SessionLocal() as db:
            commitments = list(db.scalars(select(SupplierCommitment).where(SupplierCommitment.issue_id == row['issue_id'])))
            assert len(commitments) == 2 and {record.promised_date for record in commitments} == {bodies[winner]['promised_date']}
            assert {record.revision for record in commitments} == {1}


def test_promise_update_compares_current_receipt_under_lock_and_replays_before_comparing(monkeypatch):
    from test_carton_unified_deliveries import issued_sample
    with make_client(monkeypatch) as client:
        setup(client)
        row = issued_sample(client, paper_count=2, accepted=False)
        path = "/api/carton-supplier/changes/respond"
        first = dict(factory_id=FACTORY, source_kind="REGULAR", source_id=row["issue_id"],
            expected_revision=row["revision"], action="ACCEPT", request_id=uuid4().hex, promised_date="2026-10-21")
        saved = ok(client.post(path, json=first))
        def change(revisions, day):
            return client.put("/api/carton-supplier/commitments/batch", json=dict(factory_id=FACTORY, lines=[
                dict(issue_id=row["issue_id"], order_line_id=line["id"], promised_date=day, expected_revision=revision)
                for line, revision in zip(row['lines'], revisions)]))
        assert change([1, 0], '2026-10-25').status_code == 409
        ok(change([1, 1], '2026-10-25'))
        assert change([1, 1], '2026-10-28').status_code == 409
        assert ok(client.post(path, json=first)) == saved
        current = next(order for order in ok(client.get('/api/carton-supplier/workspace',
            params=dict(factory_id=FACTORY)))['orders'] if order['id'] == row['id'])
        assert {line['promised_date'] for line in current['lines']} == {'2026-10-25'}
        assert {line['commitment_revision'] for line in current['lines']} == {2}


from test_carton_special_stock import db as archive_db


def test_promise_update_uses_legacy_quote_evidence_for_current_requirement(archive_db):
    from app.models.carton_special_requests import SpecialVersion, SpecialRequest
    from app.services.carton_supplier_changes import special_confirmation
    from test_carton_special_stock import source, NOW
    from sqlalchemy import update
    db = archive_db
    row = source(db)[0]
    # Pre-cutover quote evidence predating the explicit purchase-acceptance gate.
    requirement = dict(factory_id=FACTORY, request_id=row.id, revision=3, action="ADJUSTED",
                       actor_id="operator", actor_name="库管", created_at=NOW, snapshot_json="{}")
    db.execute(SpecialVersion.__table__.insert().values(id="older-demand", **requirement))
    db.execute(SpecialVersion.__table__.insert().values(id="agreed-quote", **dict(requirement, revision=4, action="QUOTE")))
    db.execute(update(SpecialRequest.__table__).where(SpecialRequest.id == row.id).values(
        current_version_id="older-demand", quote_version_id="agreed-quote", promised_date="2026-10-28"))
    db.commit()
    db.refresh(row)
    agreed = special_confirmation(db, row)
    assert agreed["status"] == "ACCEPTED" and agreed["acceptance_id"] == "agreed-quote"
    assert agreed["promised_date"] == "2026-10-28"


def test_legacy_manual_reentry_preserves_root_quantity_and_single_successor(monkeypatch):
    with make_client(monkeypatch) as client:
        place=setup(client)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt, CartonReceiptLine, CartonCustomer
        from app.services.carton_supplier_portal import fixed_supplier
        from sqlalchemy import select
        with SessionLocal() as db:
            vendor=fixed_supplier(db,FACTORY)
            customer=db.scalar(select(CartonCustomer).where(CartonCustomer.factory_id==FACTORY))
            doc=CartonReceipt(id="historical-manual",factory_id=FACTORY,receipt_no="OLD-RC",delivery_note_no="OLD-DN",delivery_date="2026-10-17",
                acceptance_date="2026-10-17",supplier_id=vendor.id,supplier_name_snapshot=vendor.supplier_name,status="REVERSED",note="historical source",
                revision=3,created_by="user-admin",created_by_name="admin",confirmed_by="user-admin",confirmed_by_name="admin",
                created_at="2026-10-17T10:00:00+08:00",updated_at="2026-10-18T10:00:00+08:00",confirmed_at="2026-10-17T10:00:00+08:00")
            db.add(doc);db.flush()
            db.add(CartonReceiptLine(id="historical-manual-line",factory_id=FACTORY,receipt_id=doc.id,line_no=1,order_line_id=None,source_type="AD_HOC",
                customer_code=customer.customer_code,customer_name=customer.customer_name,contract_no="OLD-SAMPLE",item_no="OLD-ITEM",packaging_type="外箱",
                paper_quality="A33+B",specification="10*10*10",delivered_quantity=Decimal(10),received_quantity=Decimal(10),effective_quantity=Decimal(10),
                damaged_quantity=Decimal(0),rejected_quantity=Decimal(0),unusable_quantity=Decimal(0),unit="个",unit_price=Decimal(1),currency="CNY",location="",feedback_note=""))
            db.commit()
            supplier_id=vendor.id; customer_code=customer.customer_code
        original={"factory_id":FACTORY,"request_id":uuid4().hex,"post_immediately":True,"legacy_correction_receipt_id":"historical-manual",
            "delivery_note_no":"OLD-DN","delivery_date":"2026-10-17","acceptance_date":"2026-10-17","supplier_id":supplier_id,
            "lines":[{"source_type":"AD_HOC","customer_code":customer_code,"contract_no":"OLD-SAMPLE","item_no":"OLD-ITEM", "packaging_type":"外箱",
                "paper_quality":"A33+B","specification":"10*10*10","dimension_unit":"cm","unit":"个","unit_price":"1", "delivered_quantity":"10",
                "received_quantity":"10","location_allocations":[{"location_id":place["id"],"quantity":"10"}]}]}
        forbidden={**original,"request_id":uuid4().hex,"lines":[{**original["lines"][0],"delivered_quantity":"1000000"}]}
        assert client.post("/api/carton-procurement/receipts",json=forbidden).status_code==422
        first=ok(client.post("/api/carton-procurement/receipts",json=original),201)
        assert ok(client.post("/api/carton-procurement/receipts",json=original),201)["id"]==first["id"]
        ok(client.post(f"/api/carton-procurement/receipts/{first['id']}/reverse",json={"factory_id":FACTORY,"expected_revision":first["revision"],"reason":"测试旧单更正链"}))
        assert client.post("/api/carton-procurement/receipts",json={**original,"request_id":uuid4().hex}).status_code==409
        second=ok(client.post("/api/carton-procurement/receipts",json={**original,"request_id":uuid4().hex,"legacy_correction_receipt_id":first["id"]}),201)
        assert second["id"]!=first["id"]
        assert client.post("/api/carton-procurement/receipts",json={**original,"request_id":uuid4().hex,"legacy_correction_receipt_id":first["id"]}).status_code==409


def test_first_extra_shipment_cannot_open_a_factory_with_denied_edit(monkeypatch):
    from sqlalchemy import func, select
    from app.models.auth import AuthPermission, AuthUserPermissionOverride
    from app.models.carton_supplier_portal import SupplierShipment
    from test_carton_unified_deliveries import EXTERNAL

    with make_client(monkeypatch) as client:
        setup(client)
        from app.db import SessionLocal
        factory = "huakang-c"
        with SessionLocal() as db:
            permission = db.scalar(select(AuthPermission).where(AuthPermission.code == "carton_supplier:edit"))
            db.add(AuthUserPermissionOverride(id="deny-first-extra", user_id="supplier-test",
                permission_id=permission.id, effect="deny", factory_id=factory, department="*", status="active"))
            db.commit()
        supplier_login(client)
        payload = command(factory_id=factory, delivery_note_no="DENIED-FIRST-EXTRA", delivery_date="2026-10-18",
            extra_lines=[dict(create_body()["lines"][0], unit_price="0", purpose="已核无单来货", free_confirmed=True)])
        response = client.post(EXTERNAL, json=payload)
        assert response.status_code == 403, response.text
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(SupplierShipment)
                .where(SupplierShipment.factory_id == factory)) == 0


def test_gift_only_factory_supplier_month_end_and_confirmed_period_guards(monkeypatch):
    with make_client(monkeypatch) as client:
        setup(client)
        factory="huakang-b"
        login_as(client,"admin")
        place=ok(client.post("/api/carton-procurement/inventory/locations",json={"factory_id":factory,"warehouse":"赠送测试仓","bin_code":"GIFT"}),201)
        supplier_login(client)
        group = extra_note(client, factory=factory)
        assert factory in {entry["factory_id"] for entry in ok(client.get("/api/carton-supplier/memberships"))}
        received = ok(accept_extra(client, group, place))
        work=ok(client.get("/api/carton-procurement/supplier-settlements/workspace",params={"factory_id":factory,"period":"2026-10"}))
        collaboration=work["collaboration"]
        assert len(collaboration["sources"])==1 and Decimal(collaboration["lines"][0]["amount"])==0
        saved=ok(client.post("/api/carton-procurement/supplier-settlements",json={"origin":"COLLABORATION","factory_id":factory,
            "supplier_id":work["supplier_id"],"period":"2026-10","currency":"CNY","source_fingerprint":collaboration["source_fingerprint"],
            "statement_no":"GIFT-MONTH-001","same_price_basis":True,"tax_basis":"INCLUSIVE","lines":collaboration["lines"]}))
        from datetime import datetime
        from app.services import carton_procurement as core
        monkeypatch.setattr(core,"business_now",lambda:datetime(2026,11,5,12,0,0))
        supplier_login(client)
        supplier_view=ok(client.get("/api/carton-supplier/settlements/workspace",params={"factory_id":factory,"period":"2026-10"}))
        assert supplier_view["documents"][0]["id"]==saved["id"]
        reviewed=ok(client.post(f"/api/carton-supplier/settlements/{saved['id']}/review",json={"factory_id":factory,
            "expected_revision":saved["revision"],"decision":"CONFIRMED"}))
        login_as(client,"admin")
        closed=ok(client.post(f"/api/carton-procurement/supplier-settlements/{saved['id']}/confirm",json={"factory_id":factory,"expected_revision":reviewed["revision"]}))
        assert closed["status"]=="CONFIRMED" and Decimal(closed["result"]["net_amount"])==0
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt
        with SessionLocal() as db:
            receipt = db.get(CartonReceipt, received["receipts"][0]["receipt_id"])
            rid, rev = receipt.id, receipt.revision
        assert client.post(f"/api/carton-procurement/receipts/{rid}/reverse",json={"factory_id":factory,
            "expected_revision":rev,"reason":"已月结应阻止冲销"}).status_code==409
