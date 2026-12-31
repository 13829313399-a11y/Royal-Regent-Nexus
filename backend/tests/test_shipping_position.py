"""Exercise shipping registration and the resulting server-side permissions on disposable databases."""
import json
from dataclasses import replace
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from test_iam_api import create_user, login, make_client
from test_molding_sample_api import cross_factory_order_payload, sample_order_payload
from test_position_reviews import commit
from test_shipping_mail_api import BOOKING_BODY, booking_email, upload
from test_system_user_management_api import make_client as legacy_client, register_payload


ROLE = "position_shipping_admin"
DEPARTMENT = "shipping"
PMC = "pmc-warehouse"
FACTORIES = {"huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-d"}
WORKBENCH = "/api/iam/position-workbench"


def test_system_management_is_admin_only_even_for_old_grants_and_manual_allows(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthPermission, AuthUser, AuthUserPermissionOverride
        from app.services.auth import build_auth_context, can, has_permission_in_scope
        from app.services.permission_codes import IAM_ADMIN_PERMISSIONS

        paths = [
            "/api/iam/permissions", "/api/iam/roles", "/api/iam/system-positions", "/api/iam/audit-events",
            "/api/iam/workspace/tasks", WORKBENCH + "/queue", "/api/system/people",
            "/api/system/users", "/api/system/registration-requests", "/api/system/password-reset-requests",
            "/api/system/organization-catalog", "/api/iam/users/user-admin/access",
        ]
        login(client, "admin")
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, (path, response.text[:160])
        with SessionLocal() as db:
            admin = build_auth_context(db, db.get(AuthUser, "user-admin"))
            for altered in ({"role_id": "custom"}, {"factory_ceiling": ("huaxing",)}, {"factory_id": "huaxing"}):
                limited = replace(admin, grants=tuple(replace(g, **altered) for g in admin.grants))
                assert not can(limited, "system:user_manage", "huaxing", "shipping")
            for code in ("system:permission_catalog_read", "system:audit_read"):
                db.add(AuthUserPermissionOverride(
                    id=f"admin-hold-{code}", user_id=admin.id, effect="deny",
                    permission_id=db.scalar(select(AuthPermission.id).where(AuthPermission.code == code)),
                    factory_id="*", department="*",
                ))
            db.commit()
        assert client.get("/api/system/people").status_code == 200
        for url in ("/api/iam/permissions", "/api/iam/roles", "/api/iam/system-positions", "/api/iam/audit-events"):
            assert client.get(url).status_code == 403, url

        for role in (ROLE, "factory_permission_admin", "department_permission_admin"):
            name = "old-" + role.split("_")[0]
            user_id = create_user(name, role, "huaxing", DEPARTMENT)
            with SessionLocal() as db:
                for code in IAM_ADMIN_PERMISSIONS:
                    db.add(AuthUserPermissionOverride(
                        id=f"{name}-{code}", user_id=user_id, effect="allow",
                        permission_id=db.scalar(select(AuthPermission.id).where(AuthPermission.code == code)),
                        factory_id="huaxing", department=DEPARTMENT,
                    ))
                db.commit()
                actor = build_auth_context(db, db.get(AuthUser, user_id))
            session = login(client, name)
            assert not (IAM_ADMIN_PERMISSIONS & set(session["permissions"]))
            assert not any(a["allowed"] and a["permission_code"] in IAM_ADMIN_PERMISSIONS
                           for a in session["effective_access"])
            for code in IAM_ADMIN_PERMISSIONS:
                assert not has_permission_in_scope(actor, code, "huaxing", DEPARTMENT)
            for path in paths:
                assert client.get(path).status_code == 403, (role, path)
            assert client.post(f"/api/iam/users/{user_id}/access/preview", json={}).status_code == 403
            for path in ("/api/auth/me", "/api/auth/me/position-profile", "/api/auth/me/position-reviews",
                         "/api/system/notifications"):
                assert client.get(path).status_code == 200, (role, path)
            if role != ROLE:
                profile = client.get("/api/auth/me/position-profile").json()
                assert any(p["role_id"] == role and "仅限系统管理员" in p["description"]
                           for p in profile["current_packages"])


def test_same_factory_business_cost_and_payroll_are_visible_without_any_write(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.services.auth import AuthOverrideContext, build_auth_context, can
        from app.services.spray_ops import authz as spray
        from app.services.uv_operations import authz as uv

        a = "huakang-a"
        b = "huakang-b"
        values = {"cost_value": 10, "payroll_amount": 25, "cost_margin": 2, "wages": [25], "qty": 100}
        for factory in (a, b, "huakang-d"):
            user_id = create_user("reader-" + factory, ROLE, factory, DEPARTMENT)
            with SessionLocal() as db:
                actor = build_auth_context(db, db.get(AuthUser, user_id))
            assert can(actor, "three_d_printing:read", a, "three-d-printing") == (factory == a)
            assert not can(actor, "three_d_printing:printer_control", factory, "three-d-printing")
            assert uv.project(values, actor) == (values if factory == a else {"qty": 100})
            for action in ("plan_write", "cost_write", "payroll_write", "close_period", "dispatch", "export"):
                assert not uv.allowed(actor, action)
            for action in ("read", "cost_read", "payroll_read"):
                assert spray.allowed(actor, factory, action) == (factory != "huakang-d")
                assert not spray.allowed(actor, b if factory == a else a, action)
            for action in ("settle", "cost_write", "payroll_write", "report", "stock_write", "export"):
                assert not spray.allowed(actor, factory, action)
            if factory == a:
                denied = replace(actor, overrides=(
                    AuthOverrideContext("hold", "uv_ops:payroll_read", "deny", a, "production"),
                ))
                assert uv.project(values, denied) == {"cost_value": 10, "qty": 100}


@pytest.mark.parametrize("department,title,expected", [
    (DEPARTMENT, "船务管理员", ROLE),
    (DEPARTMENT, "船务文员", ROLE),
    (DEPARTMENT, "PMC 船务经理", ROLE),
    (DEPARTMENT, "船 務 主管", ROLE),
    ("warehouse", "船 務 主管", ""),
    (PMC, "船务经理", ""),
    (PMC, "仓库经理", "position_warehouse_manager"),
    (PMC, "仓管员", "position_warehouse_keeper"),
    ("sales-business", "船务跟单员", "position_sales_business"),
])
def test_shipping_recommendation_is_department_and_position_specific(department, title, expected):
    from app.services.system_positions import recommend_system_position_role_id
    assert recommend_system_position_role_id(title, department, "huaxing") == expected


def test_shipping_department_only_exists_for_the_five_business_factories(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.services.permission_scope_policy import role_scope_policy, scope_is_applicable
        from app.services.system_positions import recommend_system_position_role_id
        from app.services.shipping_mail_service import SHIPPING_FACTORIES
        rows = client.get("/api/auth/organization-catalog").json()["organizations"]
        assert {o["id"] for o in rows if any(
            d["code"] == DEPARTMENT and d["name"] == "船务部" for d in o["departments"]
        )} == FACTORIES == set(SHIPPING_FACTORIES)
        policy = role_scope_policy(ROLE)
        for factory in FACTORIES:
            assert recommend_system_position_role_id("船务主管", DEPARTMENT, factory) == ROLE
            assert scope_is_applicable(policy, factory, DEPARTMENT)
            assert not scope_is_applicable(policy, factory, PMC)
            assert not scope_is_applicable(policy, factory, "*")
        for factory in ("huakang-c", "group", "group-management", "*", "other"):
            assert not recommend_system_position_role_id("船务主管", DEPARTMENT, factory)
            assert not scope_is_applicable(policy, factory, DEPARTMENT)
            response = client.post("/api/auth/register", json={
                **register_payload("invalid-ship"), "org_unit_id": factory, "factory_id": factory,
                "department": DEPARTMENT, "position": "船务主管",
            })
            assert response.status_code in {400, 422}, response.text


def test_legacy_approval_validates_department_even_without_org_unit_and_rolls_back(monkeypatch):
    with legacy_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthRegistrationRequest, AuthUser, AuthUserRole, EmployeeProfile

        payload = register(client)
        pending = client.get("/api/system/registration-requests?status=pending").json()
        item = next(r for r in pending if r["username"] == payload["username"])
        profile = {k: payload[k] for k in ("display_name", "phone", "email", "department", "position")}
        url = f"/api/system/registration-requests/{item['id']}/approve"
        # The employee's official department is independent of the selected permission package.
        rejected = client.post(url, json={
            "system_position_role_id": "position_warehouse_keeper",
            "profile": {**profile, "factory_id": "huakang-c"},
        })
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["code"] == "INVALID_ORG"
        with SessionLocal() as db:
            request = db.get(AuthRegistrationRequest, item["id"])
            assert request.status == "pending" and request.factory_id == "huaxing"
            assert db.get(AuthUser, request.user_id).status != "active"
            assert db.get(EmployeeProfile, request.user_id).primary_factory_id == "huaxing"
            assert db.scalar(select(AuthUserRole.id).where(AuthUserRole.user_id == request.user_id)) is None
        accepted = client.post(url, json={
            "system_position_role_id": ROLE, "profile": {**profile, "factory_id": "huakang-d"},
        })
        assert accepted.status_code == 200, accepted.text
        account = login(client, payload["username"], payload["password"])
        assert account["profile"]["primary_factory_id"] == "huakang-d"
        assert account["profile"]["primary_department"] == DEPARTMENT
        assert account["factory_scopes"] == ["huakang-d"]


def test_shipping_role_rechecks_business_scope_when_an_old_preview_is_committed(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUserRole
        from app.services.permission_scope_policy import ROLE_SCOPE_POLICIES, ScopePolicy

        user_id = create_user("historical-preview", "engineer", "huaxing", "engineering")
        login(client, "admin")
        url = f"/api/iam/users/{user_id}/access"

        def preview(factory_id, department):
            return client.post(url + "/preview", json={
                "base_revision": 1, "reason": "核对船务权限的业务范围",
                "role_bindings": [{"operation": "add", "role_id": ROLE,
                                   "factory_id": factory_id, "department": department}],
            })

        def apply(response):
            assert response.status_code == 200, response.text
            return client.post(url + "/commit", json={
                "preview_token": response.json()["preview_token"], "confirm_high_risk": True,
            })

        # Preview under the previous catalog, then commit against the new catalog.
        with monkeypatch.context() as old:
            old.setitem(ROLE_SCOPE_POLICIES, ROLE, ScopePolicy((PMC,)))
            pending = [preview(factory, PMC) for factory in ("huakang-c", "huaxing")]
        for stale in pending:
            rejected = apply(stale)
            assert rejected.status_code in (400, 409, 422), rejected.text
        with SessionLocal() as db:
            assert not db.scalar(select(AuthUserRole.id).where(
                AuthUserRole.user_id == user_id, AuthUserRole.role_id == ROLE))
        for factory, department in (("huakang-c", DEPARTMENT), ("*", DEPARTMENT), ("huadeng", PMC)):
            assert preview(factory, department).status_code == 400
        # The granted business factory is explicit and independent from the employee's home site.
        result = apply(preview("huadeng", DEPARTMENT))
        assert result.status_code == 200, result.text
        login(client, "historical-preview")
        assert client.get("/api/shipping/tasks?factory_id=huadeng").status_code == 200
        assert client.get("/api/shipping/tasks?factory_id=huaxing").status_code == 403


def test_legacy_pmc_binding_and_denial_survive_department_move(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUserRole
        user_id = create_user("former-pmc", ROLE, "huaxing", PMC)
        account = login(client, "former-pmc")
        assert account["department_scopes"] == [PMC]
        assert {"shipping:write", "spray_ops:payroll_read", "customer_order:read"} <= set(account["permissions"])
        assert "customer_order:write" not in account["permissions"]
        assert not any(code.startswith(("system:", "uv_ops:", "three_d_printing:")) for code in account["permissions"])
        assert client.get("/api/shipping/tasks?factory_id=huaxing").status_code == 200
        assert client.get("/api/shipping/tasks?factory_id=huadeng").status_code == 403
        deny_shipping(user_id, "huaxing", "read", department=PMC)
        assert client.get("/api/shipping/tasks?factory_id=huaxing").status_code == 403
        decisions = client.get("/api/auth/me").json()["effective_access"]
        assert any(d["permission_code"] == "shipping:read" and d["department"] == DEPARTMENT
                   and not d["allowed"] and d["source_type"] == "user_override" for d in decisions)
        with SessionLocal() as db:
            assert db.scalar(select(AuthUserRole.department).where(AuthUserRole.user_id == user_id)) == PMC


def register(client):
    payload = {**register_payload("shipping-clerk"), "department": DEPARTMENT,
               "org_unit_id": "huaxing", "position": "船务主管"}
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 200 and response.json()["status"] == "pending", response.text
    assert client.post("/api/auth/login", json={k: payload[k] for k in ("username", "password")}).status_code == 401
    login(client, "admin")
    return payload


def deny_shipping(user_id, factory_id, action, department=DEPARTMENT):
    from app.db import SessionLocal
    from app.models.auth import AuthPermission, AuthUserPermissionOverride
    with SessionLocal() as db:
        permission_id = db.scalar(select(AuthPermission.id).where(AuthPermission.code == f"shipping:{action}"))
        db.add(AuthUserPermissionOverride(id=f"deny-{factory_id}-{action}", user_id=user_id,
                                         permission_id=permission_id, effect="deny",
                                         factory_id=factory_id, department=department))
        db.commit()


def test_legacy_registration_shipping_read_boundaries_and_independent_cost_access(monkeypatch):
    with legacy_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthPermission, AuthUser, AuthUserPermissionOverride, AuthUserRole
        from app.models.molding_sample import MoldingSampleItem
        from app.services.auth import AuthOverrideContext, build_auth_context, can
        from app.services.business_authz import can_view_molding_cost, has_permission_for_departments

        payload = register(client)
        applications = client.get("/api/system/registration-requests?status=pending").json()
        item = next(r for r in applications if r["username"] == payload["username"])
        assert item["recommended_role_ids"] == [ROLE]
        approved = client.post(f"/api/system/registration-requests/{item['id']}/approve", json={
            "system_position_role_id": ROLE, "profile": {k: payload[k] for k in (
                "display_name", "phone", "email", "factory_id", "org_unit_id", "department", "position",
            )},
        })
        assert approved.status_code == 200, approved.text
        order_id = "BP-SHIPPING-TASK"
        assert client.post("/api/injection", json=sample_order_payload(order_id)).status_code == 201
        path = f"/api/injection/{order_id}"
        assert client.patch(path + "/status", json={"action": "主管通过"}).status_code == 200
        with SessionLocal() as db:
            part = db.scalar(select(MoldingSampleItem).where(MoldingSampleItem.order_id == order_id))
            part.quote_target_daily_qty = 4321
            part.actual_amount_hkd, part.injection_cost, part.injection_cost_hkd = 123.4, 234.5, 345.6
            part.exchange_rate_at_save = 1.1
            db.commit()
        assert client.get(path).json()["items"][0]["injection_cost"] == 234.5
        assert client.get(path).json()["items"][0]["quote_target_daily_qty"] == 4321
        account = login(client, payload["username"], payload["password"])
        assert account["profile"]["position"] == "船务主管"
        assert {g["role_id"] for g in account["grants"]} == {ROLE}
        assert account["department_scopes"] == [DEPARTMENT]
        assert client.get("/api/shipping/tasks?factory_id=huaxing").status_code == 200
        assert client.get("/api/shipping/tasks?factory_id=huadeng").status_code == 403
        assert client.get("/api/injection/production-tasks?production_factory_id=huadeng").status_code == 403
        tasks = client.get("/api/injection/production-tasks?production_factory_id=huaxing")
        assert tasks.status_code == 200 and len(tasks.json()) == 1, tasks.text
        for record in [tasks.json()[0], client.get(path).json(), client.get("/api/injection?factory_id=huaxing").json()[0]]:
            assert record["can_view_cost"] is True
            part = record["items"][0]
            assert part["mold_id"] == "M-001"
            assert part["quote_target_daily_qty"] == 4321 and part["injection_cost"] == 234.5
            assert part["actual_amount_hkd"] == 123.4 and part["injection_cost_hkd"] == 345.6
        for endpoint in ("/api/material-prices", "/api/internal-quotes",
                         "/api/customer-order-ledger/schedule?customer_code=edu", "/api/injection-total-costs"):
            base = endpoint + ("&" if "?" in endpoint else "?") + "factory_id="
            assert client.get(base + "huaxing").status_code == 200, endpoint
            assert client.get(base + "huadeng").status_code == 403, endpoint
        assert client.get("/api/material-prices").status_code == 403

        with SessionLocal() as db:
            user = build_auth_context(db, db.get(AuthUser, account["id"]))
        # A separate pre-existing local task entitlement retains its own cost policy.
        independent = replace(user.grants[0], role_id="position_qa_clerk",
                              permissions=frozenset({"molding_sample:production_read"}))
        assert can_view_molding_cost(replace(user, grants=(*user.grants, independent)), "huaxing")
        assert can_view_molding_cost(user, "huaxing")
        for code in ("internal_quote:read", "customer_price:read", "customer_order:read", "spray_ops:cost_read",
                     "spray_ops:payroll_read", "carton_procurement:read", "qc_inspection:factory_summary"):
            assert can(user, code, "huaxing") and not can(user, code, "huadeng")
        for code in ("molding_sample:production_start", "system:user_manage", "system:permission_catalog_read",
                     "customer_order:write", "internal_quote:export", "spray_ops:payroll_write", "spray_ops:settle",
                     "carton_procurement:order_write", "indonesia_shipping:shipments_write", "qc_inspection:group_summary"):
            assert not can(user, code, "huaxing")
        denied_cost = replace(user, overrides=(AuthOverrideContext("cost", "molding_sample:read", "deny", "huaxing", "engineering"),))
        assert not can_view_molding_cost(denied_cost, "huaxing")
        denial = AuthOverrideContext("deny", "shipping:write", "deny", "huaxing", DEPARTMENT)
        denied = replace(user, overrides=(denial,))
        assert not can(denied, "shipping:write", "huaxing", DEPARTMENT)
        assert can(denied, "shipping:read", "huaxing", DEPARTMENT)
        assert not can(user, "shipping:read", "huaxing", PMC)
        assert not can(user, "customer_order:inbox_read", "huaxing", DEPARTMENT)
        from app.core.config import settings
        for mode in ("legacy", "shadow", "enforce"):
            monkeypatch.setattr(settings, "authz_mode", mode)
            assert has_permission_for_departments(user, "customer_order:inbox_read", "huaxing", (PMC,))
            assert has_permission_for_departments(user, "customer_order:inbox_read", "huaxing", ("production",))
            assert not has_permission_for_departments(denied, "shipping:write", "huaxing", (DEPARTMENT,))
            assert can_view_molding_cost(user, "huaxing")

        # This separate export entitlement belongs to PMC even after shipping moves.
        # Its original read prerequisite must still be enforced.
        assert not can(user, "molding_sample:export", "huaxing")
        grants = [
            ("molding_sample:export", "huaxing", PMC),
            ("molding_sample:production_start", "huaxing", "production"),
            ("molding_sample:cross_factory_cost_read", "*", "*"),
        ]
        with SessionLocal() as db:
            for code, factory, department in grants:
                db.add(AuthUserPermissionOverride(
                    id=f"only-{code}", user_id=account["id"], effect="allow",
                    permission_id=db.scalar(select(AuthPermission.id).where(AuthPermission.code == code)),
                    factory_id=factory, department=department,
                ))
            db.commit()
            separate = build_auth_context(db, db.get(AuthUser, account["id"]))
            assert all(can(separate, code, factory, department) for code, factory, department in grants)
        exports = [
            path + "/export-excel", f"/api/injection/export-excel?order_ids={order_id}",
            "/api/injection/production-tasks/monthly-export?production_factory_id=huaxing&month=2026-07",
        ]
        for endpoint in exports:
            assert client.get(endpoint).status_code == 403, endpoint
        assert client.get("/api/material-prices?factory_id=huaxing").status_code == 200
        assert client.get(path).json()["can_view_cost"] is True
        assert client.patch(path + "/status", json={"action": "开始处理"}).status_code == 403
        with SessionLocal() as db:
            db.add(AuthUserRole(id="existing-reader", user_id=account["id"], role_id="position_molding_clerk",
                                factory_id="huaxing", department="production"))
            db.commit()
        original = client.get(path).json()["items"][0]
        assert original["quote_target_daily_qty"] == 4321 and original["injection_cost"] == 234.5
        for endpoint in exports:
            assert client.get(endpoint).status_code == 200, endpoint
        assert client.patch(path + "/status", json={"action": "开始处理"}).status_code == 200


def test_factory_carton_samples_and_misc_orders_are_readable_without_supplement_or_edit(monkeypatch):
    from test_carton_order_kind import BASE, draft
    with make_client(monkeypatch) as client:
        from sqlalchemy import func
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonAuditEvent, CartonCustomer
        from app.services import carton_business_customers, carton_master
        from app.services.auth import build_auth_context
        from app.services.carton_unified_order_actions import main_reference
        from app.schemas.carton_unified_orders import OrderRef
        from fastapi import HTTPException

        user_id = create_user("ship-carton", ROLE, "huaxing", DEPARTMENT)
        login(client, "admin")
        body = draft()
        sample = client.post(BASE, json=body)
        assert sample.status_code == 201, sample.text
        row = sample.json()
        number = row["order_no"]
        login(client, "ship-carton")
        params = {"factory_id": "huaxing", "responsibility_scope": "ALL"}
        assert client.get("/api/carton-unified-orders", params=params).json()["total"] == 1
        selected = client.post(BASE + "/selection", json={"factory_id": "huaxing", "order_nos": [number]})
        assert selected.status_code == 200 and selected.json()["items"][0]["order_no"] == number, selected.text
        assert client.get(BASE + "/" + number + "/schedule-changes", params=params).status_code == 200
        assert client.get(BASE, params={**params, "factory_id": "huadeng"}).status_code == 403
        assert client.post(BASE, json=draft("WORKSHOP_MISC")).status_code == 403
        assert client.patch(BASE + "/" + number, json={
            **body, "expected_revision": row["revision"], "reason": "尝试代改", "note": "无权",
        }).status_code == 403
        def shared_state():
            with SessionLocal() as db:
                return (
                    db.scalar(select(func.count()).select_from(CartonAuditEvent)),
                    db.scalar(select(func.count()).select_from(CartonCustomer)),
                    list(db.execute(select(carton_master.Record.id, carton_master.Record.revision)
                                    .order_by(carton_master.Record.id))),
                )

        root = "/api/carton-procurement"
        state = shared_state()
        history = Mock(wraps=carton_master.sync_history)
        sync = Mock(wraps=carton_business_customers.synchronize)
        monkeypatch.setattr(carton_master, "sync_history", history)
        monkeypatch.setattr(carton_business_customers, "synchronization_needed", lambda *_: True)
        monkeypatch.setattr(carton_business_customers, "synchronize", sync)
        assert client.get(root + "/master-data", params=params).status_code == 200
        assert client.post(root + "/customers/business-sync", params=params).status_code == 403
        assert client.post(root + "/promise-notices/ack", json={"factory_id": "huaxing", "key": "ship-ack"}).status_code == 403
        history.assert_not_called()
        sync.assert_not_called()
        assert shared_state() == state
        with SessionLocal() as db:
            user = build_auth_context(db, db.get(AuthUser, user_id))
            ref = OrderRef(kind="SAMPLE", id=number)
            assert main_reference(db, user, "huaxing", ref, view_only=True).revision == row["revision"]
            with pytest.raises(HTTPException) as exc:
                main_reference(db, user, "huaxing", ref)
            assert exc.value.status_code == 403
        login(client, "admin")
        assert client.get(root + "/master-data", params=params).status_code == 200
        history.assert_called_once()
        assert client.post(root + "/promise-notices/ack", json={"factory_id": "huaxing", "key": "admin-ack"}).status_code == 200
        assert shared_state()[0] > state[0]


def test_shipping_task_list_requires_the_executor_and_scheduling_is_read_only(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INJECTION_CENTER_ENABLED", "true")
    monkeypatch.setenv("INJECTION_CENTER_LOCAL_TRIAL", "false")
    with legacy_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUserRole

        login(client, "admin")
        order_id = "BP-SHIPPING-D-TO-A"
        order = cross_factory_order_payload(order_id, origin_factory_id="huakang-d", production_factory_id="huakang-a")
        assert client.post("/api/injection", json=order).status_code == 201
        path = f"/api/injection/{order_id}"
        assert client.patch(path + "/status", json={"action": "主管通过"}).status_code == 200
        create_user("shipping-d", ROLE, "huakang-d", DEPARTMENT)
        executor_id = create_user("shipping-a", ROLE, "huakang-a", DEPARTMENT)
        login(client, "shipping-d")
        for url in ("/api/injection", "/api/injection?factory_id=huakang-d"):
            orders = client.get(url)
            assert orders.status_code == 200 and [r["order"]["id"] for r in orders.json()] == [order_id]
        assert client.get(path).json()["can_view_cost"] is True
        queue = "/api/injection/production-tasks?production_factory_id=huakang-a"
        assert client.get(queue).status_code == 403
        login(client, "shipping-a")
        assert client.get(path).json()["can_view_cost"] is False
        assert [r["order"]["id"] for r in client.get(queue).json()] == [order_id]
        pilot = "/api/injection-center/huakang-a"
        assert client.get(pilot + "/board").status_code == 200
        assert client.get(pilot + "/catalog").status_code == 403
        assert client.get("/api/injection-center/huaxing/board").status_code == 403
        assert client.post(pilot + "/export", json={}).status_code == 403
        assert client.post(pilot + "/actions", json={}).status_code == 403
        with SessionLocal() as db:
            db.add(AuthUserRole(id="extra-molding-access", user_id=executor_id, role_id="position_molding_clerk",
                                factory_id="huakang-a", department="production"))
            db.commit()
        assert client.get(pilot + "/board").status_code == 200


def test_workbench_registration_pins_shipping_to_selected_factories_and_allows_full_workflow(monkeypatch):
    monkeypatch.setenv("SPRAY_OPS_ENABLED", "true")
    for flag in ("IAM_IDENTITY_WRITES_ENABLED", "IAM_POSITION_WORKBENCH_ENABLED", "IAM_ACCESS_STUDIO_WRITES_ENABLED"):
        monkeypatch.setenv(flag, "true")
    with make_client(monkeypatch) as client:
        payload = register(client)
        pending = client.get(f"{WORKBENCH}/queue").json()["items"]
        key = next(r["item_key"] for r in pending if r["user"]["username"] == payload["username"])
        url = f"{WORKBENCH}/items/{key}"
        detail = client.get(url).json()
        assert detail["recommended_role_ids"] == [ROLE]
        assert not detail["current_bindings"]
        packages = client.get(f"{WORKBENCH}/packages", params={"item_key": key}).json()["items"]
        package = next(p for p in packages if p["role_id"] == ROLE)
        assert package["assignable"] and package["department"] == DEPARTMENT
        factories = ["huaxing", "huadeng"]
        body = {
            "expected_source_revision": detail["source_revision"], "decision": "apply_package",
            "confirmed_profile": {k: detail["declaration"][k] for k in ("org_unit_id", "department_code", "position")},
            "independent_allow_decisions": [], "package_selections": [{
                "role_id": ROLE, "definition_hash": package["definition_hash"], "permission_department": DEPARTMENT,
                "factory_scope": {"kind": "selected", "factory_ids": factories},
            }],
        }
        selection = body["package_selections"][0]
        for invalid in [
            {"permission_department": PMC},
            {"factory_scope": {"kind": "selected", "factory_ids": ["huaxing", "huakang-c"]}},
            {"factory_scope": {"kind": "all_current"}},
        ]:
            rejected = client.post(url + "/preview", json={
                **body, "package_selections": [{**selection, **invalid}],
            })
            assert rejected.status_code in {400, 422}, rejected.text
        preview = client.post(url + "/preview", json=body)
        assert preview.status_code == 200, preview.text
        from app.services.system_positions import SHIPPING_ADMIN_PERMISSION_DEPARTMENTS, shipping_admin_departments
        approved_scopes = {code: targets for code, targets in SHIPPING_ADMIN_PERMISSION_DEPARTMENTS.items()
                           if shipping_admin_departments(code, "huaxing")}
        # An empty department represents a factory-only question in the IAM
        # matrix. The separate wildcard or unrelated departments must never match.
        assert {(r["factory_id"], r["permission_code"], r["department"])
                for r in preview.json()["permission_diffs"]["added"]} == {
            (factory, code, department) for factory in factories
            for code, targets in approved_scopes.items() for department in ("", *targets)
            if department or code != "injection_center:read"
        }
        assert not client.get(url).json()["current_bindings"]
        result, _ = commit(client, key, preview.json())
        assert result.status_code == 200, result.text
        account = login(client, payload["username"], payload["password"])
        assert account["identity"]["identity_mode"] == "v2"
        assert set(account["permissions"]) == set(approved_scopes)
        assert {(a["factory_id"], a["permission_code"], a["department"])
                for a in account["effective_access"] if a["allowed"]} == {
            (factory, code, target) for factory in factories for code, targets in approved_scopes.items() for target in targets
        }
        assert {(g["role_id"], g["factory_id"]) for g in account["grants"]} == {(ROLE, f) for f in factories}
        assert all(set(g["factory_ceiling"]) == set(factories) for g in account["grants"])
        task_ids = {}
        raw = booking_email()
        for factory in factories:
            params = {"factory_id": factory}
            for endpoint in ("/api/shipping/tasks", "/api/qc-inspections/orders", "/api/carton-mark/templates"):
                response = client.get(endpoint, params=params)
                assert response.status_code == 200, (endpoint, response.text)
            assert client.get("/api/customer-order-ledger/inbox", params={**params, "recipient": "pmc"}).status_code == 200
            spray = client.get("/api/spray-operations/access", params=params)
            assert spray.status_code == 200 and set(spray.json()["data"]["permissions"]) == {"read", "cost_read", "payroll_read"}, spray.text
            batch = upload(client, factory, "booking.eml", raw)
            if task_ids:
                # Approval for both sites still requires an explicit copy of a duplicate email.
                assert batch.status_code == 409, batch.text
                detail = batch.json()["detail"]
                assert detail["code"] == "shipping_duplicate_confirmation"
                assert not client.get("/api/shipping/tasks", params=params).json()["tasks"]
                batch = client.post("/api/shipping/mail/batches", data={
                    **params, "duplicate_confirmation": detail["confirmation"],
                }, files=[("files", ("booking.eml", raw, "message/rfc822"))])
            assert batch.status_code == 200, batch.text
            data = batch.json()
            confirmed = client.post(f"/api/shipping/mail/batches/{data['batch']['id']}/confirm", json={
                **params, "item_ids": [data["items"][0]["id"]], "modules": ["so"],
            })
            assert confirmed.status_code == 200, confirmed.text
            task = confirmed.json()["tasks"][0]
            assert task["id"] not in task_ids.values()
            task_ids[factory] = task["id"]
            written = client.post(f"/api/shipping/tasks/{task['id']}/status", json={**params, "status": "shipment"})
            assert written.status_code == 200, written.text
            assert client.get("/api/shipping/tasks", params=params).json()["tasks"][0]["status"] == "shipment"
        for factory, status in (("huakang-a", 403), ("huakang-c", 422), ("group-management", 422)):
            assert client.get("/api/shipping/tasks", params={"factory_id": factory}).status_code == status
            assert upload(client, factory, "booking.eml", booking_email()).status_code == status
        assert client.get("/api/customer-order-ledger/inbox?recipient=injection&factory_id=huaxing").status_code == 200
        assert client.post("/api/customer-order-ledger/inbox/item/receive?recipient=pmc&factory_id=huaxing").status_code == 403
        assert client.get("/api/qc-inspections/orders?factory_id=huakang-a").status_code == 403
        assert client.get("/api/material-prices?factory_id=huaxing").status_code == 200

        deny_shipping(account["id"], "huadeng", "write")
        decisions = client.get("/api/auth/me").json()["effective_access"]
        assert {(r["factory_id"], r["allowed"]) for r in decisions if r["permission_code"] == "shipping:write"} == {
            ("huaxing", True), ("huadeng", False)
        }
        for factory, status, state in (("huadeng", 403, "shipment"), ("huaxing", 200, "completed")):
            result = client.post(f"/api/shipping/tasks/{task_ids[factory]}/status",
                                 json={"factory_id": factory, "status": "completed"})
            assert result.status_code == status, result.text
            assert client.get("/api/shipping/tasks", params={"factory_id": factory}).json()["tasks"][0]["status"] == state


def test_manual_mail_sync_and_confirmation_respect_each_action_without_borrowing_admin(monkeypatch):
    with legacy_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.shipping_mail import ShippingMailBatch, ShippingMailItem
        from app.services import shipping_autogen, shipping_mail_account_service as mail

        user_id = create_user("shipping-mail", ROLE, "huaxing", DEPARTMENT)
        login(client, "shipping-mail")
        monkeypatch.setattr(mail, "encrypt_password", lambda _: "fake")
        monkeypatch.setattr(mail, "decrypt_password", lambda _: "fake")
        fetch = Mock(side_effect=[
            [(str(i), f"mail-{i}.eml", booking_email(BOOKING_BODY.replace("700149016", f"70014901{i}")))]
            for i in range(1, 5)
        ])
        generate = Mock(wraps=shipping_autogen.generate_for_task)
        monkeypatch.setattr(mail, "fetch_recent", fetch)
        monkeypatch.setattr(shipping_autogen, "generate_for_task", generate)
        params = {"factory_id": "huaxing"}
        account = "/api/shipping/mail/account"
        response = client.put(account, json={
            **params, "host": "imap.example.invalid", "port": 993, "username": "test@example.invalid",
            "password": "fake", "use_ssl": True, "folder": "INBOX", "enabled": True,
        })
        assert response.status_code == 200, response.text

        def sync():
            response = client.post(account + "/sync", json=params)
            assert response.status_code == 200, response.text
            run = response.json()["run"]
            assert run["status"] == "ok" and run["imported"] == 1, run
            return run

        assert sync()["confirmed"] == 1
        assert generate.call_count == 1 and generate.call_args.args[1].id == user_id
        with SessionLocal() as db:
            assert db.scalar(select(ShippingMailBatch.created_by)) == user_id
            trace = json.loads(db.scalar(select(ShippingMailItem.trace_json)))
            assert [step["result"]["actor"] for step in trace if step.get("rule_id") == "SHIP-LINK-001"] == [user_id]

        deny_shipping(user_id, "huaxing", "write")
        assert sync()["confirmed"] == 1
        assert generate.call_count == 1
        uploaded = upload(client, "huaxing", "one.eml", booking_email()).json()
        batch = f"/api/shipping/mail/batches/{uploaded['batch']['id']}"
        body = {**params, "item_ids": [uploaded["items"][0]["id"]]}
        assert client.post(batch + "/confirm", json={**body, "modules": ["so"]}).status_code == 403
        assert client.get(batch, params=params).json()["items"][0]["status"] == "pending"
        assert client.post(batch + "/confirm", json=body).status_code == 200
        assert generate.call_count == 1

        deny_shipping(user_id, "huaxing", "confirm")
        assert sync()["confirmed"] == 0
        assert len(client.get("/api/shipping/tasks", params=params).json()["tasks"]) == 3
        assert generate.call_count == 1
        deny_shipping(user_id, "huaxing", "import")
        assert client.post(account + "/sync", json=params).status_code == 403
        assert fetch.call_count == 3

        # The existing unattended worker does not run on the user's behalf.
        with SessionLocal() as db:
            run = mail.sync_account(db, "huaxing", trigger="weekly")
            assert run["confirmed"] == 1
            assert generate.call_count == 2 and generate.call_args.args[1].username == "admin"
