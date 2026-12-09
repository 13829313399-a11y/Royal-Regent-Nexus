import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.customer_price_settings import router
from app.db import get_db
from app.models.auth import AuthAuditLog
from app.models.customer_price_settings import CustomerPriceSettings, CustomerPriceSettingsSnapshot
from app.schemas.customer_price_settings import CustomerPriceSettingsUpdate
from app.services import customer_price_settings as service
from app.services.auth import AuthContext, AuthGrantContext, AuthOverrideContext, AuthProfileContext, get_current_user


PERMISSIONS = frozenset({"customer_price:settings_read", "customer_price:settings_manage", "customer_price:import_internal_quote"})


def test_retired_edu_markup_is_removed_only_from_current_settings():
    historical = service._default("huaxing", "edu").model_dump()
    historical["rates"]["small_order_multiplier"] = 1.03
    historical["rate_definitions"]["small_order_multiplier"] = {"label": "3K 报客倍率", "kind": "multiplier"}
    row = CustomerPriceSettings(settings_json=json.dumps(historical))
    current = service._out(row, merge_current_defaults=True)
    assert "small_order_multiplier" not in current.rates
    assert "small_order_multiplier" not in current.rate_definitions
    assert service._out(row).rates["small_order_multiplier"] == 1.03


def user(permissions=PERMISSIONS, factory="huaxing", department="sales-business"):
    return AuthContext(
        id="sales-user", username="sales", display_name="业务人员", roles=("sales",), role_codes=("sales",),
        permissions=permissions, factory_scopes=(factory,), department_scopes=(department,),
        profile=AuthProfileContext(primary_factory_id=factory, primary_department=department),
        grants=(AuthGrantContext("sales-role", "Sales", factory, department, permissions),),
    )


def create_tables(engine):
    for model in (AuthAuditLog, CustomerPriceSettings, CustomerPriceSettingsSnapshot):
        model.__table__.create(engine)


@pytest.fixture
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    create_tables(engine)
    app = FastAPI()
    app.include_router(router)
    context = {"user": user()}
    def db():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_current_user] = lambda: context["user"]
    with TestClient(app) as client:
        yield client, context, engine
    engine.dispose()


URL = "/api/customer-price/settings?factory_id=huaxing&customer_id=buzzbee"
SNAPSHOTS = "/api/customer-price/settings/snapshots?factory_id=huaxing&customer_id=buzzbee"


def payload(client):
    result = client.get(URL).json()
    return {key: result[key] for key in ("revision", "materials", "rates", "texts")}


def test_defaults_read_only_and_all_customer_definitions(api):
    client, context, engine = api
    result = client.get(URL)
    assert result.status_code == 200
    data = result.json()
    assert data["revision"] == 0
    assert data["rates"]["injection_multiplier"] == 1
    assert data["rate_definitions"]["po_rate"]["kind"] == "rate"
    assert next(x["price"] for x in data["materials"] if x["material"] == "C-ABS镜片") == 23.1
    with Session(engine) as db:
        assert db.scalars(select(CustomerPriceSettings)).all() == []
    for customer, definition in service.DEFINITIONS.items():
        context["user"] = user(factory=definition["factoryId"])
        assert client.get(f'/api/customer-price/settings?factory_id={definition["factoryId"]}&customer_id={customer}').status_code == 200


def test_huaxing_360_profile_is_independent_and_snapshot_is_frozen(api):
    client, context, _ = api
    url = URL.replace("buzzbee", "three-sixty-huaxing")
    snapshots = SNAPSHOTS.replace("buzzbee", "three-sixty-huaxing")
    before = client.get(url).json()
    assert before["rates"]["scrap_include_labor"] == 1
    assert next(row["price"] for row in before["materials"] if row["material"] == "PP") == 1.55
    assert before["rates"]["testing_allocation_qty"] == 100000
    frozen = client.post(snapshots, json={"revision": 0}).json()
    body = {key: before[key] for key in ("revision", "materials", "rates", "texts")}
    body["rates"]["hkd_usd"] = 8
    assert client.put(url, json=body).status_code == 200
    saved = client.get("/api/customer-price/settings/snapshots/" + frozen["snapshot_id"]).json()
    assert saved["rates"]["hkd_usd"] == 7.8
    context["user"] = user(factory="huakang-a")
    assert client.get(url).status_code == 403
    assert client.get(url.replace("huaxing&", "huakang-a&")).status_code == 404
    legacy = client.get("/api/customer-price/settings?factory_id=huakang-a&customer_id=three-sixty").json()
    assert legacy["rates"]["hkd_usd"] == 7.8
    assert "scrap_include_labor" not in legacy["rates"]


@pytest.mark.parametrize("change", [
    lambda p: p["rates"].update(scrap_include_labor=0.5),
    lambda p: p["texts"].update(material_aliases="ABS GP22=NO SUCH MATERIAL"),
    lambda p: p["texts"].update(material_aliases="ABS GP22=ABS;ABS GP22=PP"),
    lambda p: p["rates"].update(testing_allocation_qty=0),
    lambda p: p["rates"].update(tooling_allocation_qty=1.5),
    lambda p: p["materials"][0].update(currency="HKD"),
])
def test_huaxing_360_rejects_ambiguous_business_settings(api, change):
    client, _, _ = api
    url = URL.replace("buzzbee", "three-sixty-huaxing")
    data = client.get(url).json()
    body = {key: data[key] for key in ("revision", "materials", "rates", "texts")}
    change(body)
    assert client.put(url, json=body).status_code == 422


def test_huaxing_caixing_follower_only_edits_conversion_and_markup(api):
    client, context, _ = api
    url = URL.replace("buzzbee", "caixing")
    context["user"] = user(PERMISSIONS - {"customer_price:settings_manage"})
    data = client.get(url).json()
    body = {key: data[key] for key in ("revision", "materials", "rates", "texts")}
    assert body["rates"]["plush_markup_rate"] == body["rates"]["plastic_markup_rate"] == 0.16
    frozen = client.post(SNAPSHOTS.replace("buzzbee", "caixing"), json={"revision": 0}).json()
    body["rates"].update(plush_markup_rate=0.18, plastic_markup_rate=0.15, machine_utilization_factor=0.95)
    response = client.put(url, json=body)
    assert response.status_code == 200
    assert response.json()["rates"] == body["rates"]
    assert client.get("/api/customer-price/settings/snapshots/" + frozen["snapshot_id"]).json() == frozen
    assert client.put(url, json=body).status_code == 409
    body["revision"] = 1
    body["rates"]["machine_hours_per_day"] = 12
    assert client.put(url, json=body).status_code == 403
    body["rates"]["machine_hours_per_day"] = 24
    body["rates"]["machine_utilization_factor"] = 0
    assert client.put(url, json=body).status_code == 422


def test_huaxing_360_follower_only_updates_material_prices_and_allocations(api):
    client, context, _ = api
    url = URL.replace("buzzbee", "three-sixty-huaxing")
    context["user"] = user(PERMISSIONS - {"customer_price:settings_manage"})
    data = client.get(url).json()
    body = {key: data[key] for key in ("revision", "materials", "rates", "texts")}
    frozen = client.post(SNAPSHOTS.replace("buzzbee", "three-sixty-huaxing"), json={"revision": 0}).json()
    body["materials"][0]["price"] = 2.5
    body["rates"]["testing_allocation_qty"] = 120000
    response = client.put(url, json=body)
    assert response.status_code == 200
    assert response.json()["revision"] == 1
    assert response.json()["rates"]["testing_allocation_qty"] == 120000
    assert client.get("/api/customer-price/settings/snapshots/" + frozen["snapshot_id"]).json() == frozen
    # Stale follower requests cannot overwrite a later maintained version.
    assert client.put(url, json=body).status_code == 409
    body["revision"] = 1
    body["rates"]["markup_rate"] = 0.5
    assert client.put(url, json=body).status_code == 403
    body["rates"]["markup_rate"] = data["rates"]["markup_rate"]
    body["texts"]["comments"] = "Changed terms"
    assert client.put(url, json=body).status_code == 403
    # Existing customers retain supervisor-only full maintenance.
    assert client.put(URL, json=payload(client)).status_code == 403


@pytest.mark.parametrize("permission", ["customer_price:settings_manage", "customer_price:import_internal_quote"])
@pytest.mark.parametrize("customer", ["three-sixty-huaxing", "caixing"])
def test_huaxing_follower_maintenance_respects_explicit_denies(api, permission, customer):
    client, context, _ = api
    url = URL.replace("buzzbee", customer)
    data = client.get(url).json()
    body = {key: data[key] for key in ("revision", "materials", "rates", "texts")}
    if customer == "caixing":
        body["rates"]["plush_markup_rate"] = 0.2
    else:
        body["materials"][0]["price"] += 0.1
    follower = user(PERMISSIONS - {"customer_price:settings_manage"})
    context["user"] = replace(follower, overrides=(AuthOverrideContext(
        id="deny", permission_code=permission, effect="deny", factory_id="huaxing", department="sales-business",
    ),))
    assert client.put(url, json=body).status_code == 403
    context["user"] = user(frozenset({"customer_price:settings_read"}))
    assert client.put(url, json=body).status_code == 403
    context["user"] = user(PERMISSIONS - {"customer_price:settings_manage"}, factory="huakang-a")
    assert client.put(url, json=body).status_code == 403


@pytest.mark.parametrize("department", ["engineering", "production", "management"])
def test_non_sales_cannot_read_even_with_granted_permissions(api, department):
    client, context, _ = api
    context["user"] = user(PERMISSIONS | {"internal_quote:baseline_manage"}, department=department)
    assert client.get(URL).status_code == 403
    assert client.post(SNAPSHOTS, json={"revision": 0}).status_code == 403


def test_permission_factory_and_explicit_deny_boundaries(api):
    client, context, _ = api
    body = payload(client)
    context["user"] = user(frozenset({"customer_price:read", "internal_quote:baseline_manage"}))
    assert client.get(URL).status_code == 403
    context["user"] = user(frozenset({"customer_price:settings_read"}))
    assert client.get(URL).status_code == 200
    assert client.put(URL, json=body).status_code == 403
    assert client.post(SNAPSHOTS, json={"revision": 0}).status_code == 403
    context["user"] = user(factory="huakang-a")
    assert client.get(URL).status_code == 403
    context["user"] = replace(user(), overrides=(AuthOverrideContext(
        "deny", "customer_price:settings_read", "deny", "huaxing", "sales-business"),))
    assert client.get(URL).status_code == 403
    context["user"] = user()
    assert client.get(URL.replace("buzzbee", "three-sixty")).status_code == 404


def test_pricing_read_does_not_inherit_cross_factory_read_and_admin_denies_apply(api):
    client, context, _ = api
    original = user(factory="huakang-a")
    grant = replace(original.grants[0], role_id="position_sales_supervisor", unrestricted_department=True,
                    scope_mode="cross_factory_read", read_permissions=frozenset({"customer_price:settings_read"}))
    context["user"] = replace(original, grants=(grant,))
    assert client.get(URL).status_code == 403
    admin = replace(user(department="management"), grants=(AuthGrantContext(
        "admin", "Admin", "*", "*", frozenset(), role_code="admin"),))
    context["user"] = admin
    assert client.get(URL).status_code == 200
    context["user"] = replace(admin, overrides=(AuthOverrideContext(
        "deny", "customer_price:settings_read", "deny", "huaxing", "sales-business"),))
    assert client.get(URL).status_code == 403


def test_only_sales_positions_receive_settings_permissions():
    from app.services.system_positions import SYSTEM_POSITION_DEFINITIONS
    read_roles = {row.role_id for row in SYSTEM_POSITION_DEFINITIONS if "customer_price:settings_read" in row.permission_codes}
    manage_roles = {row.role_id for row in SYSTEM_POSITION_DEFINITIONS if "customer_price:settings_manage" in row.permission_codes}
    assert read_roles == {"position_sales_business", "position_sales_supervisor", "position_sales_manager"}
    assert manage_roles == {"position_sales_supervisor", "position_sales_manager"}


@pytest.mark.parametrize("change", [
    lambda p: p["rates"].update(hkd_usd=0),
    lambda p: p["rates"].update(po_rate=1.1),
    lambda p: p["rates"].update(detail_multiplier=-1),
    lambda p: p["rates"].update(detail_multiplier=True),
    lambda p: p["rates"].update(unknown=1),
    lambda p: p["rates"].pop("po_rate"),
    lambda p: p["texts"].update(unknown="secret"),
    lambda p: p["materials"].append(p["materials"][0]),
    lambda p: p["materials"][0].update(price=-1),
    lambda p: p["materials"][0].update(unit="g"),
    lambda p: p.update(final_total=123),
    lambda p: p.update(revision=True),
])
def test_malformed_settings_rejected(api, change):
    client, _, _ = api
    body = payload(client)
    change(body)
    assert client.put(URL, json=body).status_code == 422
    assert client.get(URL).json()["revision"] == 0


def test_nonfinite_rate_rejected(api):
    client, _, _ = api
    body = payload(client)
    body["rates"]["hkd_usd"] = float("inf")
    assert client.put(URL, content=json.dumps(body), headers={"Content-Type": "application/json"}).status_code == 422


def test_revision_conflicts_and_immutable_snapshots(api):
    client, context, engine = api
    default_snapshot = client.post(SNAPSHOTS, json={"revision": 0}).json()
    second = client.post(SNAPSHOTS, json={"revision": 0}).json()
    assert second["snapshot_id"] != default_snapshot["snapshot_id"]
    body = payload(client)
    body["rates"]["detail_multiplier"] = 1.23
    result = client.put(URL, json=body)
    assert result.status_code == 200
    assert result.json()["revision"] == 1
    assert client.put(URL, json=body).status_code == 409
    assert client.post(SNAPSHOTS, json={"revision": 0}).status_code == 409
    assert client.post(SNAPSHOTS, json={"revision": 1, "rates": {"detail_multiplier": 9}}).status_code == 422
    snapshot = client.post(SNAPSHOTS, json={"revision": 1}).json()
    assert snapshot["rates"]["detail_multiplier"] == 1.23
    path = "/api/customer-price/settings/snapshots/" + default_snapshot["snapshot_id"]
    assert client.get(path).json() == default_snapshot
    context["user"] = user(factory="huakang-a")
    assert client.get(path).status_code == 403
    with Session(engine) as db:
        audit = db.scalars(select(AuthAuditLog).where(AuthAuditLog.action == "customer_price_settings_updated")).all()
        assert len(audit) == 1
        assert json.loads(audit[0].detail)["revision"] == 1
        assert set(json.loads(audit[0].detail)) == {"factory_id", "customer_id", "previous_revision", "revision"}
        row = db.get(CustomerPriceSettingsSnapshot, snapshot["snapshot_id"])
        row.settings_json = "{}"
        with pytest.raises(ValueError, match="immutable"):
            db.commit()


def test_existing_caixing_settings_gain_new_editable_defaults_without_mutating_old_snapshots(api):
    client, context, engine = api
    url = URL.replace("buzzbee", "caixing")
    snapshots_url = SNAPSHOTS.replace("buzzbee", "caixing")
    old = service._default("huaxing", "caixing").model_dump()
    new_keys = {
        "material_price_uplift_rate", "tool_material_scrap_rate", "electronic_scrap_rate",
        "special_material_scrap_rate", "plush_scrap_rate", "fabric_material_scrap_rate",
        "fabric_labor_scrap_rate", "plush_special_markup_rate", "plush_electronic_markup_rate",
        "machine_hours_per_day", "machine_utilization_factor", "hkd_cny", "minimum_order_qty",
    }
    for key in new_keys:
        old["rates"].pop(key)
        old["rate_definitions"].pop(key)
    old["revision"] = 1
    with Session(engine) as db:
        db.add(CustomerPriceSettings(
            factory_id="huaxing", customer_id="caixing", revision=1,
            settings_json=json.dumps(old), updated_at="", updated_by="", updated_by_name="",
        ))
        db.add(CustomerPriceSettingsSnapshot(
            id="old-caixing-snapshot", factory_id="huaxing", customer_id="caixing",
            revision=1, settings_json=json.dumps(old), created_at="", created_by="sales-user",
        ))
        db.commit()
    current = client.get(url).json()
    assert new_keys <= current["rates"].keys()
    assert current["rates"]["plush_special_markup_rate"] == 0
    assert new_keys.isdisjoint(client.get("/api/customer-price/settings/snapshots/old-caixing-snapshot").json()["rates"])
    updated = client.put(url, json={key: current[key] for key in ("revision", "materials", "rates", "texts")})
    assert updated.status_code == 200
    snapshot = client.post(snapshots_url, json={"revision": 2}).json()
    assert snapshot["rates"]["tool_material_scrap_rate"] == 0.02


def test_caixing_moq_and_machine_time_are_validated(api):
    client, _, _ = api
    url = URL.replace("buzzbee", "caixing")
    data = client.get(url).json()
    body = {key: data[key] for key in ("revision", "materials", "rates", "texts")}
    body["rates"]["minimum_order_qty"] = 2500.5
    assert client.put(url, json=body).status_code == 422
    body["rates"]["minimum_order_qty"] = 3000
    body["rates"]["machine_hours_per_day"] = 0
    assert client.put(url, json=body).status_code == 422


@pytest.mark.parametrize("existing", [False, True])
def test_simultaneous_saves_have_one_winner(tmp_path, existing):
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 15})
    create_tables(engine)
    body = service._default("huaxing", "buzzbee").model_dump(include={"revision", "materials", "rates", "texts"})
    if existing:
        with Session(engine) as db:
            saved = service.update_settings(db, "huaxing", "buzzbee", CustomerPriceSettingsUpdate(**body), user())
            body["revision"] = saved.revision
    barrier = Barrier(2)
    def save(value):
        request = CustomerPriceSettingsUpdate(**body)
        request.rates["detail_multiplier"] = value
        with Session(engine) as db:
            barrier.wait()
            try:
                return service.update_settings(db, "huaxing", "buzzbee", request, user()).revision
            except HTTPException as exc:
                return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(save, [1.1, 1.2]))
    assert sorted(results) == [2 if existing else 1, 409]
    engine.dispose()


def test_migration_database_guards(tmp_path):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20260922_0118_customer_price_settings.py"
    spec = importlib.util.spec_from_file_location("pricing_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "20260917_0117"
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            module.upgrade()
            module.downgrade()
            module.upgrade()
        connection.execute(text("INSERT INTO customer_price_settings_snapshots VALUES ('s','huaxing','buzzbee',0,'{}','','u')"))
        for statement in ("UPDATE customer_price_settings_snapshots SET revision=1", "DELETE FROM customer_price_settings_snapshots"):
            with pytest.raises(DatabaseError, match="immutable"):
                connection.execute(text(statement))
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError, match="Cannot discard"):
                module.downgrade()
    engine.dispose()


def test_snapshot_and_update_race_preserves_the_selected_revision(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'snapshot-race.db'}", connect_args={"timeout": 15})
    create_tables(engine)
    body = service._default("huaxing", "buzzbee").model_dump(include={"revision", "materials", "rates", "texts"})
    with Session(engine) as db:
        service.update_settings(db, "huaxing", "buzzbee", CustomerPriceSettingsUpdate(**body), user())
    body["revision"] = 1
    body["rates"]["detail_multiplier"] = 2
    barrier = Barrier(2)
    def snapshot():
        with Session(engine) as db:
            barrier.wait()
            try:
                return service.create_snapshot(db, "huaxing", "buzzbee", 1, user())
            except HTTPException as exc:
                assert exc.status_code == 409
                return None
    def save():
        with Session(engine) as db:
            barrier.wait()
            return service.update_settings(db, "huaxing", "buzzbee", CustomerPriceSettingsUpdate(**body), user())
    with ThreadPoolExecutor(max_workers=2) as executor:
        snap_future, save_future = executor.submit(snapshot), executor.submit(save)
        snap, saved = snap_future.result(), save_future.result()
    assert saved.revision == 2
    if snap:
        assert snap.revision == 1
        assert snap.rates["detail_multiplier"] == 1.05
    engine.dispose()
