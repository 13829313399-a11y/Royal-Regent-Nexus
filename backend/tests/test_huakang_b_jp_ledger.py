"""Enquiry ledger is read-only and has no production/shipment side effects."""
from dataclasses import replace
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql
from app.api.customer_order_ledger import router
from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.models.customer_order_ledger import OrderLedgerLine as Line
from app.services.huakang_b_jp import ledger
from app.models.huakang_b_jp import JPExport
from app.services import business_authz
from app.services.auth import AuthOverrideContext, get_current_user
from test_huakang_b_jp import db, engine, client, install, body, mail, user
from test_huakang_b_jp_reminders import generate

URL = "/api/customer-order-ledger/lines"
SCOPE = dict(factory_id="huakang-b", jp_enquiries="include")


def test_enquiries_incomplete_and_historical_retries(client, db):
    client.test_app.include_router(router)
    original = mail(body().replace('<p>S/D 12/31/2026</p>', ''))
    generate(client, original)
    generate(client, original)
    response = client.get(URL, params=SCOPE)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == 1
    row, = result["items"]
    assert row['status'] == 'enquiry' and row['reference_no'] == '0117978388'
    assert row['product_no'] == '67053' and row['quantity'] == '648'
    assert row['data']['requested_ship_date'] == row['data']['unit_price_hkd'] == ''
    assert 'source_hash' not in row['data'] and 'inputs' not in row['data']
    assert client.get(URL, params={'factory_id': 'huakang-b'}).json()['total'] == 0
    assert client.get(URL, params={**SCOPE, 'factory_id':'huaxing'}).status_code in (400,403)
    install(db)
    saved, _, _ = generate(client, original)
    result = client.get(URL, params=SCOPE).json()
    assert result['total'] == 1 and result['items'][0]['data']['unit_price_hkd']
    number = result['items'][0]['data']['order_number']
    assert number.endswith(f"-{saved['first_number']:04d}")
    for q in ['0117978388', '67053', number, 'wm', 'jp']:
        result = client.get(URL, params={**SCOPE, 'q':q}).json()
        assert result['total'] == 1, q
    assert db.scalar(select(func.count()).select_from(Line)) == 0


def test_paging_multiple_rows_and_filters(client, db):
    client.test_app.include_router(router)
    raw = body().replace('</table>', '<tr><td>67054-000-2B-003-WB0</td><td>20</td><td>000123</td></tr></table>')
    generate(client, mail(raw))
    first, second = [client.get(URL, params={**SCOPE, 'page_size':1, 'page':p}).json() for p in (1,2)]
    assert first['total'] == second['total'] == 2
    assert [x['items'][0]['quantity'] for x in (first,second)] == ['648','20']
    assert client.get(URL, params={**SCOPE, 'q':'000123', 'jp_enquiries':'only'}).json()['total'] == 1
    assert client.get(URL, params={**SCOPE, 'q':'%'}).json()['total'] == 0
    assert client.get(URL, params={**SCOPE, 'view':'shipped'}).status_code == 400
    assert client.get(URL + '/' + first['items'][0]['id'], params=SCOPE).status_code == 404


def test_enquiry_postgres_json_and_ordinality():
    sql = str(ledger._enquiries('postgresql', '0127-1001').compile(dialect=postgresql.dialect()))
    assert 'json_array_elements' in sql and 'WITH ORDINALITY' in sql and 'lpad' in sql


def test_partial_history_mixed_with_formal_rows_and_no_false_merges(client, db):
    client.test_app.include_router(router)
    # An old snapshot may have missing cells, including quantity and customer.
    common = dict(id='same-source-row', source_hash='same-mail', long_code='ABC', qty='16')
    db.add(JPExport(id='old', factory_id='huakang-b', request_hash='old', actor='u',
                    first_number=0, last_number=0, created_at='2026-10-12T11:11:12',
                    data={'rows': [{}, {'qty': 0}, dict(common, customer_po='001'),
                                   dict(common, customer_po='002')]}, content=b''))
    db.add(Line(id='formal', factory_id='huakang-b', customer_code='jp', customer_name='JP',
                identity_key='k', reference_no='001', product_no='ABC', quantity=16,
                data={}, created_at='2026-10-12 15:11:10', updated_at='2026-10-12 15:11:10'))
    db.commit()
    result = client.get(URL, params=SCOPE).json()
    assert result['total'] == 5
    formal, blank, zero, first, second = result['items']
    assert formal['id'] == 'formal' and formal['remaining_quantity'] == '16'
    assert blank['customer_name'] == blank['quantity'] == blank['reference_no'] == blank['product_no'] == ''
    assert zero['quantity'] == '0'
    assert [first['reference_no'], second['reference_no']] == ['001', '002']
    assert client.get(URL, params={**SCOPE, 'q': '001'}).json()['total'] == 2
    assert client.get(URL, params={**SCOPE, 'jp_enquiries': 'only'}).json()['total'] == 4
    assert client.get(URL, params={'factory_id':'huakang-b', 'view':'unshipped'}).json()['total'] == 1
    for other in [user(['read'], factory='huaxing'), user(['write'], factory='huakang-b'),
                  user(['read'], department='warehouse', factory='huakang-b')]:
        client.test_app.dependency_overrides[get_current_user] = lambda: other
        assert client.get(URL, params=SCOPE).status_code == 403


@pytest.mark.parametrize("mode", ["legacy", "shadow", "enforce"])
def test_enquiries_require_sales_read_even_in_compatibility_modes(client, db, monkeypatch, mode):
    client.test_app.include_router(router)
    generate(client, mail())
    monkeypatch.setattr(business_authz.settings, "authz_mode", mode)
    reader = user(["read"], factory="huakang-b")
    client.test_app.dependency_overrides[get_current_user] = lambda: reader
    assert client.get(URL, params=SCOPE).json()["total"] == 1
    denied = replace(reader, overrides=(AuthOverrideContext(
        "deny", "customer_order:read", "deny", "huakang-b", "sales-business"),))
    for other in (denied, user(["read"], department="warehouse", factory="huakang-b")):
        client.test_app.dependency_overrides[get_current_user] = lambda: other
        assert client.get(URL, params={**SCOPE, "jp_enquiries": "only"}).status_code == 403
        response = client.get(URL, params=SCOPE)
        assert response.status_code == 403 or (response.status_code == 200 and response.json()["total"] == 0)
        caps = client.get(URL.removesuffix("lines") + "capabilities", params={"factory_id": "huakang-b"})
        assert not caps.json()["jp_enquiries"]


def receipt(db, number, *, stage="正单", origin="business", digest="report", event_id="receipt"):
    for table in (CartonAuditEvent.__table__, CartonImportBatch.__table__):
        table.create(db.connection(), checkfirst=True)
    batch_id = 'batch-' + digest
    if not db.get(CartonImportBatch, batch_id):
        db.add(CartonImportBatch(id=batch_id, factory_id="huakang-b", original_filename="test.xlsx",
            source_sha256=digest, imported_by="u", created_at="2026-12-15", import_type="WEEKLY_SCHEDULE",
            parse_summary_json=json.dumps({"rows": [{"source_reference": number, "order_type": stage}]})))
    data = dict(origin=origin, jp_customer="Just Play", ledger={"created": 1}, as_of_date="2026-12-15",
                batches=[dict(customer_code="JP-account", batch_id=batch_id)])
    db.add(CartonAuditEvent(id=event_id, factory_id="huakang-b", event_type="HUAKANG_B_SCHEDULE_IMPORTED",
        entity_type="huakang_b_schedule", entity_id=digest, detail_json=json.dumps(data),
        created_at="2026-12-15", actor_user_id="u"))
    db.commit()


def formal(number, key="formal", *, code="JP-account", factory="huakang-b", digest="report"):
    return Line(id=key, factory_id=factory, customer_code=code, customer_name="Just Play",
                identity_key=key, reference_no=number, product_no="SKU-" + key, quantity=720,
                data=dict(import_controls={"huakang_b_archive": digest}, source_kind="formal",
                          item_sheet_name="华康B", po_no="NEW", unit_price_hkd="88"),
                created_at="2026-12-15 09:10:11", updated_at="2026-12-15 09:10:11")


def test_jp_number_joins_once_and_keeps_the_original_read_only(client, db, monkeypatch):
    client.test_app.include_router(router)
    install(db)
    saved, book, _ = generate(client, mail())
    number = book.active["A2"].value
    original, = client.get(URL, params=SCOPE).json()["items"]
    assert original["data"]["order_number"] == number
    old = db.get(JPExport, saved["id"]).content
    receipt(db, number, stage="确认单", digest="pre", event_id="before")
    pending, = client.get(URL, params=SCOPE).json()["items"]
    assert pending["status"] == "enquiry" and pending["jp_schedule"]["stage"] == "确认单"
    receipt(db, number)
    receipt(db, number, event_id="retry")
    db.add(formal(number))
    db.commit()
    for term in ("", number, "NEW", original["data"]["po_no"], original["data"]["long_code"]):
        result = client.get(URL, params={**SCOPE, "q": term, "page_size": 1}).json()
        assert result["total"] == 1
        item, = result["items"]
        assert item["id"] == "formal" and item["jp_converted"] and item["quantity"] == "720"
        assert item["data"]["unit_price_hkd"] == "88"
    assert client.get(URL, params={**SCOPE, "jp_enquiries": "only"}).json()["total"] == 0
    detail = client.get(URL + "/formal", params=SCOPE).json()
    assert detail["jp_enquiry"]["data"] == original["data"]
    assert detail["jp_enquiry"]["quantity"] == "648"
    assert "jp_enquiry" not in detail["line"]["data"]
    assert db.get(JPExport, saved["id"]).content == old
    assert db.scalar(select(func.count()).select_from(Line)) == 1
    monkeypatch.setattr(business_authz.settings, "authz_mode", "legacy")
    other = user(["read"], factory="huakang-b", department="warehouse")
    client.test_app.dependency_overrides[get_current_user] = lambda: other
    response = client.get(URL + "/formal", params=SCOPE)
    assert response.status_code == 403 or (response.status_code == 200 and "jp_enquiry" not in response.json())


def test_same_number_outside_confirmed_jp_scope_or_with_multiple_products(client, db):
    client.test_app.include_router(router)
    install(db)
    _, book, _ = generate(client, mail())
    number = book.active["A2"].value
    receipt(db, number, origin="warehouse", digest="stock", event_id="warehouse")
    receipt(db, number)
    fallback = formal(number, "po-only")
    fallback.data.update(item_sheet_name="ITEM表", id="ITEM-12", po_no="０１２６－２１６１５")
    batch = db.get(CartonImportBatch, "batch-report")
    batch.parse_summary_json = json.dumps({"rows": [
        dict(source_sheet="ITEM表", source_row=12, source_reference="", order_type="正单", schedule_section="PENDING"),
        dict(source_sheet="ITEM表", source_row=13, source_reference=number, order_type="正单", schedule_section="PENDING"),
    ]})
    db.add_all([formal(number, "stock", digest="stock"), formal(number, "other", code="other"),
                formal(number, "other-factory", factory="huaxing"), fallback])
    db.commit()
    assert client.get(URL, params=SCOPE).json()["total"] == 4
    assert client.get(URL, params={**SCOPE, "jp_enquiries": "only"}).json()["total"] == 1
    db.add_all([formal(number, "first"), formal(number, "second")])
    db.commit()
    assert client.get(URL, params=SCOPE).json()["total"] == 6
    # A filter should not turn an ambiguous number into a unique match.
    row, = client.get(URL, params={**SCOPE, "q": "0117978388"}).json()["items"]
    assert row["jp_conflict"] and row["status"] == "enquiry"
    assert "jp_enquiry" not in client.get(URL + "/first", params=SCOPE).json()


def test_unified_item_uses_original_so_when_po_and_contract_are_identical(client, db):
    client.test_app.include_router(router)
    install(db)
    _, book, _ = generate(client, mail())
    number = book.active["A2"].value
    receipt(db, number)
    line = formal(number)
    line.data.update(item_sheet_name="ITEM表", id="ITEM-9", po_no=number, contract_no=number)
    db.add(line)
    batch = db.get(CartonImportBatch, "batch-report")
    batch.parse_summary_json = json.dumps({"rows": [
        dict(source_sheet="ITEM表", source_row=9, source_reference=number, order_type="正单", schedule_section="PENDING")
    ]})
    db.commit()
    item, = client.get(URL, params=SCOPE).json()["items"]
    assert item["jp_converted"] and item["id"] == "formal"
    assert client.get(URL + "/formal", params=SCOPE).json()["jp_enquiry"]["reference_no"] == number


def test_unnumbered_enquiry_does_not_match_on_po_even_if_it_looks_like_an_so(client, db):
    client.test_app.include_router(router)
    number = "0126-21615"
    generate(client, mail(body(po=number)))
    receipt(db, number)
    db.add(formal(number))
    db.commit()
    result = client.get(URL, params={**SCOPE, "q": number}).json()
    assert result["total"] == 2
    assert all("jp_converted" not in item for item in result["items"])
