"""Enquiry ledger is read-only and has no production/shipment side effects."""
from dataclasses import replace

import pytest
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql
from app.api.customer_order_ledger import router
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
