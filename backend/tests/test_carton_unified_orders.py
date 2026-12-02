"""Combined pagination and authorization use existing real domain rows."""
from uuid import uuid4
import pytest
from test_molding_sample_api import make_client, login_as, ensure_test_user
from test_carton_supplier_portal import setup_portal, grant_supplier_permissions, supplier_login
from test_carton_special_requests import command, create_body, ok, BASE, FACTORY

from test_carton_order_kind import draft

ENDPOINT = '/api/carton-unified-orders'
MAIN = '/api/carton-procurement/orders'


@pytest.fixture(autouse=True)
def isolated_directory(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    # The synthetic native API fixture needs its own admin; workstation .env
    # may correctly disable default accounts for the running business service.
    monkeypatch.setenv('SEED_DEFAULT_ACCOUNTS', 'true')


def test_combined_page_filters_before_pagination_and_preserves_purchase_projection(monkeypatch):
    with make_client(monkeypatch) as client:
        purchase = setup_portal(client)
        login_as(client, 'admin')
        seed = ok(client.post(MAIN, json=draft()), 201)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder
        with SessionLocal() as db:
            original = db.get(CartonOrder, seed['id'])
            for index in range(55):
                data = {column.name: getattr(original, column.name) for column in CartonOrder.__table__.columns}
                data.update(id='TEST-' + uuid4().hex, order_no=f'SP-{index:03}',
                            due_date=f'2050-10-{index % 28 + 1:02}', product_name=f'needle-{index}')
                db.add(CartonOrder(**data))
            db.commit()
        first = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'limit': 50, 'sort': 'DUE_ASC'}))
        second = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'limit': 50, 'offset': 50, 'sort': 'DUE_ASC'}))
        assert first['total'] == second['total'] == 57
        assert len(first['items']) == 50 and len(second['items']) == 7
        all_items = first['items'] + second['items']
        identities = [item.get('order', item.get('special'))['id'] for item in all_items]
        assert len(set(identities)) == 57
        regular = [item['order'] for item in all_items if item['kind'] == 'PURCHASE']
        assert len(regular) == 1 and regular[0]['order_no'] == purchase['order_no'] and regular[0]['lines']
        filtered = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'SAMPLE', 'search': 'SP-054', 'limit': 1}))
        assert filtered['total'] == 1 and filtered['items'][0]['order']['order_no'] == 'SP-054'
        assert ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'PURCHASE'}))['total'] == 1
        assert ok(client.get(ENDPOINT, params={'factory_id': 'huakang-a'}))['total'] == 0
        submitted = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'status_filter': 'DRAFT', 'limit': 1}))
        assert submitted['total'] == 56 and submitted['items'][0]['kind'] == 'SAMPLE'
        for regular_state in ('CONFIRMED', 'PENDING_SUPPLIER'):
            exact = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'status_filter': regular_state}))
            assert all(item['kind'] == 'PURCHASE' for item in exact['items'])
        with SessionLocal() as db:
            db.get(CartonOrder, seed['id']).status = 'PENDING_SUPPLIER'
            db.commit()
        sent = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'SAMPLE', 'status_filter': 'PENDING_SUPPLIER'}))
        assert sent['total'] == 1 and sent['items'][0]['order']['id'] == seed['id']
        assert ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'WORKSHOP_MISC', 'status_filter': 'PENDING_SUPPLIER'}))['total'] == 0
        from unittest.mock import patch
        from app.services import carton_special_requests
        with patch.object(carton_special_requests, "detail", wraps=carton_special_requests.detail) as details:
            page = ok(client.get(ENDPOINT, params={"factory_id": FACTORY, "kind": "SAMPLE", "limit": 1,
                                                   "collaboration_filter": "NOT_ISSUED"}))
            assert page["total"] >= 55 and len(page["items"]) == 1 and details.call_count == 0
            board = ok(client.get("/api/carton-procurement/dashboard/workspace", params={"factory_id": FACTORY}))
            assert board["pending_order_count"] == 57 and details.call_count == 0
        unlocked = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'status_filter': 'UNLOCKED', 'limit': 1, 'offset': 54}))
        assert unlocked['total'] == 55 and unlocked['items'][0]['order']['status'] == 'DRAFT'
        locked = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'status_filter': 'LOCKED'}))
        assert locked['total'] == 2
        assert {entry['kind'] for entry in locked['items']} == {'PURCHASE', 'SAMPLE'}


def test_awaiting_acceptance_groups_pending_and_partial_from_current_issue(monkeypatch):
    with make_client(monkeypatch) as client:
        order = setup_portal(client)
        portal = ok(client.get('/api/carton-supplier/workspace', params={'factory_id': FACTORY}))['orders'][0]
        params = {'factory_id': FACTORY, 'collaboration_filter': 'AWAITING_ACCEPTANCE'}
        for accepted, status in enumerate(('PENDING', 'PARTIAL', 'ACCEPTED')):
            if accepted:
                supplier_login(client)
                line = portal['lines'][accepted - 1]
                ok(client.put(f"/api/carton-supplier/papers/{line['id']}/commitment",
                    json={'factory_id': FACTORY, 'issue_id': portal['issue_id'], 'expected_revision': 0, 'promised_date': '2026-09-23'}))
            login_as(client, 'admin')
            filtered = ok(client.get(ENDPOINT, params=params))
            if status == 'ACCEPTED':
                assert filtered['total'] == 0
                filtered = ok(client.get(ENDPOINT, params={**params, 'collaboration_filter': 'ACCEPTED'}))
            assert filtered['total'] == 1
            assert filtered['items'][0]['order']['order_no'] == order['order_no']
            assert filtered['items'][0]['order']['supplier_acceptance']['status'] == status


def test_applicant_only_never_reads_purchase_or_other_employees_requests(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        ok(client.post(MAIN, json=draft()), 201)
        ensure_test_user('engineer')
        grant_supplier_permissions('user-engineer', permissions=('carton_procurement:special_request_submit',))
        login_as(client, 'engineer')
        own = ok(client.post(MAIN, json=draft()), 201)
        page = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'responsibility_scope': 'ALL'}))
        assert page['can_create'] is True and page['total'] == 1
        assert page['items'][0]['order']['id'] == own['id']
        assert ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'PURCHASE'}))['total'] == 0
        grant_supplier_permissions('user-engineer', permissions=('carton_procurement:receipt_write', 'carton_procurement:inventory_write'))
        login_as(client, 'engineer')
        receiving = ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'responsibility_scope': 'ALL'}))
        assert receiving['total'] == 2 and {row['kind'] for row in receiving['items']} == {'SAMPLE'}
        assert ok(client.get(ENDPOINT, params={'factory_id': FACTORY, 'kind': 'PURCHASE'}))['total'] == 0
        supplier_login(client)
        assert client.get(ENDPOINT, params={'factory_id': FACTORY}).status_code == 403


@pytest.mark.parametrize("kind", ["SAMPLE", "WORKSHOP_MISC"])
def test_special_follow_up_uses_current_supplier_response_and_dashboard_scope(monkeypatch, kind):
    # The restricted reader below receives their explicit factory permission through IAM overrides.
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, "admin")
        row = ok(client.post(MAIN, json=draft(kind)), 201)
        path = f"{MAIN}/{row['order_no']}"
        scoped = {"factory_id": FACTORY, "search": row["order_no"], "responsibility_scope": "OWN"}

        def count(state):
            return ok(client.get(ENDPOINT, params={**scoped, "kind": kind, "collaboration_filter": state}))["total"]

        def assert_follow_up(expected):
            board = ok(client.get("/api/carton-procurement/dashboard/workspace", params=scoped))
            ledger = ok(client.get(ENDPOINT, params={**scoped, "status_filter": "FOLLOW_UP"}))
            assert board["pending_order_count"] == ledger["total"] == expected

        assert count("NOT_ISSUED") == 1
        assert_follow_up(1)
        row = ok(client.post(path + "/submit-supplier", json=command(row)))
        assert count("AWAITING_ACCEPTANCE") == 1 and count("ACCEPTED") == 0
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonPurchaseOrderIssue
        from sqlalchemy import select
        with SessionLocal() as db:
            issue = db.scalar(select(CartonPurchaseOrderIssue.id).where(CartonPurchaseOrderIssue.order_id == row["id"]))
        supplier_login(client)
        ok(client.put("/api/carton-supplier/commitments/batch", json=dict(factory_id=FACTORY,
            lines=[dict(order_line_id=paper["id"], expected_revision=0, issue_id=issue, promised_date="2026-12-15")
                   for paper in row["lines"]])))
        login_as(client, "admin")
        assert count("AWAITING_ACCEPTANCE") == 0 and count("ACCEPTED") == count("LATE_PROMISE") == 1
        current = ok(client.post(ENDPOINT + "/selected", json=dict(factory_id=FACTORY,
            items=[dict(kind=kind, id=row["order_no"])])))[0]["order"]
        revised = ok(client.post(path + "/append", json=dict(factory_id=FACTORY, expected_revision=current["revision"],
            reason="采购调整需求数量", issue_to_supplier=True, line_quantities=[dict(order_line_id=line["id"], required_quantity=6) for line in current["lines"]])))
        assert revised["revision"] > current["revision"]
        assert count("AWAITING_ACCEPTANCE") == 1 and count("ACCEPTED") == count("LATE_PROMISE") == 0
        assert_follow_up(1)
        ensure_test_user("engineer")
        grant_supplier_permissions("user-engineer", permissions=("carton_procurement:read",))
        login_as(client, "engineer")
        scoped["responsibility_scope"] = "ALL"
        assert_follow_up(0)
        guessed_scope = ok(client.get(MAIN, params=dict(factory_id=FACTORY, order_kind=kind,
            responsibility_scope="ALL", receiving=True)))
        assert guessed_scope["total"] == 0
        internal = ok(client.get("/api/carton-supplier/internal/workspace", params=dict(factory_id=FACTORY, responsibility_scope="ALL")))
        assert row["order_no"] not in {order["order_no"] for order in internal["orders"]}


def test_legacy_wrong_version_never_exposes_another_special_orders_acceptance():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db import Base as ModelBase
    from app.models.carton_procurement import CartonSupplier, CartonAuditEvent
    from app.models.carton_special_requests import SpecialRequest, SpecialVersion, TABLES, UnifiedDelivery, archive_guard_statements
    from app.services.carton_supplier_changes import special_confirmations
    engine = create_engine("sqlite://")
    tables = [CartonSupplier.__table__, CartonAuditEvent.__table__, *TABLES, UnifiedDelivery.__table__]
    ModelBase.metadata.create_all(engine, tables=tables)
    with engine.begin() as conn:
        conn.execute(CartonSupplier.__table__.insert().values(id="vendor", factory_id=FACTORY, supplier_code="D",
            supplier_name="东康", created_at="2026-10-18", updated_at="2026-10-18"))
        for ident, kind in [("source", "SAMPLE"), ("other", "WORKSHOP_MISC")]:
            conn.execute(SpecialRequest.__table__.insert().values(id=ident, factory_id=FACTORY, supplier_id="vendor",
                request_no="SP-" + ident, kind=kind, title="纸品", requester_name="仓管", purpose="打样",
                required_date="2026-10-20", status="SENT", revision=2, current_version_id="version-source",
                created_by="buyer", created_at="2026-10-18", updated_at="2026-10-18"))
        conn.execute(SpecialVersion.__table__.insert().values(id="version-source", factory_id=FACTORY, request_id="source",
            revision=2, action="SEND", actor_id="buyer", actor_name="仓管", created_at="2026-10-18", snapshot_json="{}"))
        conn.execute(CartonAuditEvent.__table__.insert().values(id="accept", factory_id=FACTORY, entity_type="carton_supplier_change",
            entity_id="version-source", event_type="SUPPLIER_CHANGE_RESPONSE", actor_user_id="vendor", actor_name="东康",
            created_at="2026-10-18", detail_json='{"source_kind":"SPECIAL","status":"ACCEPTED","promised_date":"2026-10-20"}'))
        for statement in archive_guard_statements("sqlite"):
            conn.exec_driver_sql(statement)
    with Session(engine) as db:
        states = special_confirmations(db, FACTORY, [db.get(SpecialRequest, key) for key in ("source", "other")])
        assert states["source"]["status"] == "ACCEPTED" and states["source"]["acceptance_id"] == "accept"
        state = states["other"]
        assert state["status"] == "PENDING" and state["history"] == []
        assert not any(state[k] for k in ("promised_date", "acceptance_id", "responded_by", "version_id"))
    engine.dispose()
