import importlib
import sys
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image


TEST_TMP_DIR = Path(__file__).resolve().parents[1] / ".pytest-tmp"
BACKEND_DIR = Path(__file__).resolve().parents[1]
ADMIN_TEST_PASSWORD = "AdminSeed123!"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def make_client(monkeypatch, authz_mode: str = "enforce"):
    TEST_TMP_DIR.mkdir(exist_ok=True)
    database_url = f"sqlite:///{TEST_TMP_DIR / f'system_auth_{uuid4().hex}.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", ADMIN_TEST_PASSWORD)
    monkeypatch.setenv("SEED_DEFAULT_ACCOUNTS", "true")
    monkeypatch.setenv("AUTHZ_MODE", authz_mode)
    monkeypatch.setenv("AUTHZ_WRITES_ENABLED", "true" if authz_mode == "enforce" else "false")
    # This suite verifies the legacy registration adapter. Never inherit the
    # daily development database's V2 enrollment switches from backend/.env.
    monkeypatch.setenv("IAM_IDENTITY_WRITES_ENABLED", "false")
    monkeypatch.setenv("IAM_IDENTITY_SCHEDULING_ENABLED", "false")
    monkeypatch.setenv("IAM_POSITION_WORKBENCH_ENABLED", "false")

    for module_name in list(sys.modules):
        if module_name == "app" or module_name.startswith("app."):
            del sys.modules[module_name]

    main = importlib.import_module("app.main")
    return TestClient(main.app)


def register_payload(username: str = "zhangsan"):
    return {
        "username": username,
        "display_name": "张三",
        "password": "Strong123",
        "confirm_password": "Strong123",
        "phone": "13800000000",
        "email": "",
        "factory_id": "huaxing",
        "department": "engineering",
        "position": "工程师",
    }


def make_avatar_png() -> bytes:
    image = Image.new("RGB", (64, 64), color=(13, 148, 136))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def login(client: TestClient, username: str, password: str = "123456"):
    ensure_test_user(username)
    if username == "admin" and password == "123456":
        password = ADMIN_TEST_PASSWORD
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def logout(client: TestClient):
    client.post("/api/auth/logout")


TEST_USER_SPECS = {
    "engineer": ("user-engineer", "华兴工程师", "engineer", "huaxing", "engineering"),
}


def ensure_test_user(username: str) -> None:
    if username == "admin" or username not in TEST_USER_SPECS:
        return

    user_id, display_name, role_id, factory_id, department = TEST_USER_SPECS[username]
    db_module = importlib.import_module("app.db")
    auth_models = importlib.import_module("app.models.auth")
    auth_service = importlib.import_module("app.services.auth")
    with db_module.SessionLocal() as db:
        user = db.get(auth_models.AuthUser, user_id)
        if user is None:
            salt, password_hash = auth_service.make_password_hash("123456")
            db.add(
                auth_models.AuthUser(
                    id=user_id,
                    username=username,
                    display_name=display_name,
                    password_salt=salt,
                    password_hash=password_hash,
                    status="active",
                    force_password_change=0,
                    created_at=auth_service.now_text(),
                    updated_at=auth_service.now_text(),
                )
            )
        else:
            user.username = username
            user.display_name = display_name
            user.status = "active"
            user.updated_at = auth_service.now_text()

        user_role_id = f"{user_id}:{role_id}:{factory_id}:{department}"
        if db.get(auth_models.AuthUserRole, user_role_id) is None:
            db.add(
                auth_models.AuthUserRole(
                    id=user_role_id,
                    user_id=user_id,
                    role_id=role_id,
                    factory_id=factory_id,
                    department=department,
                )
            )
        db.commit()


def create_scoped_permission_manager(
    username: str = "factory-permission-admin",
    factory_id: str = "huaxing",
    department: str = "engineering",
) -> None:
    db_module = importlib.import_module("app.db")
    auth_models = importlib.import_module("app.models.auth")
    auth_service = importlib.import_module("app.services.auth")
    now = auth_service.now_text()
    user_id = f"user-{username}"
    with db_module.SessionLocal() as db:
        salt, password_hash = auth_service.make_password_hash("123456")
        db.add(
            auth_models.AuthUser(
                id=user_id,
                username=username,
                display_name=f"{factory_id}/{department} 权限管理员",
                password_salt=salt,
                password_hash=password_hash,
                status="active",
                force_password_change=0,
                created_at=now,
                updated_at=now,
            )
        )
        db.flush()
        binding_id = f"{user_id}:factory_permission_admin:{factory_id}:{department}"
        db.add(
            auth_models.AuthUserRole(
                id=binding_id,
                user_id=user_id,
                role_id="factory_permission_admin",
                factory_id=factory_id,
                department=department,
            )
        )
        db.flush()
        db.add(
            auth_models.AuthRoleBindingMetadata(
                user_role_id=binding_id,
                state="active",
                source_type="test",
                valid_from=now,
                valid_until="",
                reason="范围管理测试",
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            auth_models.EmployeeProfile(
                user_id=user_id,
                primary_factory_id=factory_id,
                primary_department=department,
                position="权限管理员",
                phone="",
                email="",
                confirmation_status="confirmed",
                source_registration_request_id="",
                created_at=now,
                updated_at=now,
            )
        )
        db.add(auth_models.AuthUserAuthorizationRevision(user_id=user_id, revision=1, updated_at=now))
        db.commit()


def test_registration_approval_notification_and_login_flow(monkeypatch):
    with make_client(monkeypatch) as client:
        payload = register_payload()
        payload["position"] = "工程部技术员"
        register_response = client.post("/api/auth/register", json=payload)

        assert register_response.status_code == 200
        receipt = register_response.json()
        assert receipt["status"] == "pending"
        assert receipt["message"] == "账号申请已提交，请等待管理员审批"
        assert receipt["request_id"]
        assert receipt["submitted_at"]

        pending_login_response = client.post(
            "/api/auth/login",
            json={"username": "zhangsan", "password": "Strong123"},
        )
        assert pending_login_response.status_code == 401
        assert pending_login_response.json()["detail"] == "账号申请正在审批中，请等待管理员开通"

        login(client, "admin")
        notifications_response = client.get("/api/system/notifications")
        assert notifications_response.status_code == 200
        notifications = notifications_response.json()
        assert len(notifications) == 1
        assert notifications[0]["type"] == "user_registration"
        assert notifications[0]["target_permission"] == "system:user_manage"
        assert notifications[0]["target_factory_id"] == "huaxing"
        assert notifications[0]["target_department"] == "engineering"
        assert notifications[0]["status"] == "unread"
        assert "张三" in notifications[0]["message"]

        requests_response = client.get("/api/system/registration-requests?status=pending")
        assert requests_response.status_code == 200
        requests = requests_response.json()
        assert len(requests) == 1
        assert requests[0]["username"] == "zhangsan"
        assert requests[0]["status"] == "pending"
        assert requests[0]["position"] == "工程部技术员"
        assert requests[0]["recommended_role_ids"] == ["position_engineering_engineer"]
        request_id = requests[0]["id"]

        blank_position_response = client.post(
            f"/api/system/registration-requests/{request_id}/approve",
            json={
                "role_assignments": [
                    {"role_id": "engineer", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "职位不能为空",
                "position": "   ",
            },
        )
        assert blank_position_response.status_code == 400
        assert blank_position_response.json()["detail"] == "请输入职位"
        assert client.get("/api/system/registration-requests?status=pending").json()[0]["position"] == "工程部技术员"

        long_position_response = client.post(
            f"/api/system/registration-requests/{request_id}/approve",
            json={
                "role_assignments": [
                    {"role_id": "engineer", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "职位长度校验",
                "position": "岗" * 129,
            },
        )
        assert long_position_response.status_code == 400
        assert long_position_response.json()["detail"] == "职位不能超过 128 个字符"

        approve_response = client.post(
            f"/api/system/registration-requests/{request_id}/approve",
            json={
                "role_assignments": [
                    {"role_id": "engineer", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "资料完整",
                "position": "高级工程技术员",
            },
        )
        assert approve_response.status_code == 200
        assert approve_response.json()["status"] == "approved"
        assert approve_response.json()["position"] == "高级工程技术员"

        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        with db_module.SessionLocal() as db:
            approval_audit = (
                db.query(auth_models.AuthAuditLog)
                .filter_by(action="registration_approved", username="zhangsan")
                .order_by(auth_models.AuthAuditLog.id.desc())
                .first()
            )
            assert approval_audit is not None
            assert "职位：工程部技术员 -> 高级工程技术员" in approval_audit.detail

        notifications_after_approval = client.get("/api/system/notifications").json()
        assert notifications_after_approval[0]["status"] == "handled"
        assert notifications_after_approval[0]["handled_at"]

        logout(client)
        approved_profile = login(client, "zhangsan", "Strong123")
        assert approved_profile["username"] == "zhangsan"
        assert approved_profile["profile"]["position"] == "高级工程技术员"
        assert "工程师" in approved_profile["roles"]
        assert "molding_sample:create" in approved_profile["permissions"]
        assert "molding_sample:production_read" in approved_profile["permissions"]
        assert "molding_sample:cross_factory_read" in approved_profile["permissions"]
        assert set(approved_profile["factory_scopes"]) == {"*", "huaxing"}

        login(client, "admin")
        approved_user = next(
            user
            for user in client.get("/api/system/users?status=active").json()
            if user["username"] == "zhangsan"
        )
        assert {
            (role["role_code"], role["factory_id"], role["department"])
            for role in approved_user["roles"]
        } == {
            ("engineer", "huaxing", "engineering"),
            ("molding_production_observer", "huaxing", "production"),
            ("group_molding_readonly", "*", "*"),
        }


def test_system_position_catalog_and_simplified_registration_approval(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "admin")

        catalog_response = client.get("/api/system/positions")
        assert catalog_response.status_code == 200, catalog_response.text
        catalog = catalog_response.json()
        assert len(catalog) == 37
        assert {
            item["code"]: item["name"] for item in catalog
            if item["position_department"] == "three-d-printing"
        } == {
            "position_3d_manager": "3D打印经理",
            "position_3d_supervisor": "3D打印主管",
            "position_3d_operator": "3D打印操作员",
        }
        assert all(item["is_system_position"] is True for item in catalog)
        assert all(item["code"] != "admin" for item in catalog)
        positions_by_department = {
            item["position_department_name"]: [
                candidate["name"]
                for candidate in catalog
                if candidate["position_department"] == item["position_department"]
            ]
            for item in catalog
        }
        assert {
            department_name: positions_by_department[department_name]
            for department_name in (
                "总务",
                "工程部",
                "业务部",
                "仓库",
                "船务部",
                "QA部",
                "QC部",
                "纸箱部",
            )
        } == {
            "总务": ["总经理"],
            "工程部": ["经理", "主管", "工程师"],
            "业务部": ["经理", "主管", "业务"],
            "船务部": ["船务管理员"],
            "仓库": ["经理", "主管", "仓管", "布料仓文员", "布料仓主管", "布料半成品仓文员", "布料半成品仓主管"],
            "QA部": ["经理", "主管", "文员"],
            "QC部": ["经理", "主管", "QC检验员"],
            "纸箱部": ["经理", "主管", "纸箱仓管", "外部纸箱仓管"],
        }
        assert [
            item["name"]
            for item in catalog
            if item["position_department"] == "production"
        ] == [
            "生产经理",
            "生产主管",
            "生产文员",
            "喷油经理",
            "喷油主管",
            "喷油文员",
            "啤机经理",
            "啤机主管",
            "啤机文员",
        ]
        assert {
            item["position_department_name"]
            for item in catalog
            if item["position_department"] == "production"
        } == {"生产部（啤喷装）"}

        client.post("/api/auth/logout")
        payload = register_payload("custom-engineering-title")
        payload["display_name"] = "填错姓名"
        payload["position"] = "工程部技术员"
        assert client.post("/api/auth/register", json=payload).status_code == 200

        login(client, "admin")
        registration = next(
            item
            for item in client.get("/api/system/registration-requests?status=pending").json()
            if item["username"] == "custom-engineering-title"
        )
        assert registration["recommended_role_ids"] == ["position_engineering_engineer"]

        corrected_profile = {
            "display_name": "张三",
            "phone": "13900000000",
            "email": "zhangsan@example.com",
            "factory_id": "huaxing",
            "department": "engineering",
            "position": "高级工程技术员",
        }
        for field, value in (
            ("display_name", "姓" * 129),
            ("phone", "1" * 65),
            ("email", f"{'a' * 117}@example.com"),
        ):
            invalid_profile = {**corrected_profile, field: value}
            invalid_response = client.post(
                f"/api/system/registration-requests/{registration['id']}/approve",
                json={
                    "system_position_role_id": "position_sales_business",
                    "profile": invalid_profile,
                },
            )
            assert invalid_response.status_code == 422, (field, invalid_response.text)

        approve_response = client.post(
            f"/api/system/registration-requests/{registration['id']}/approve",
            json={
                "system_position_role_id": "position_sales_business",
                "profile": corrected_profile,
                "review_comment": "资料部门保持工程部，权限归类到业务职位",
            },
        )
        assert approve_response.status_code == 200, approve_response.text
        assert approve_response.json()["display_name"] == "张三"
        assert approve_response.json()["position"] == "高级工程技术员"

        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        with db_module.SessionLocal() as db:
            user = db.get(auth_models.AuthUser, registration["user_id"])
            profile = db.get(auth_models.EmployeeProfile, registration["user_id"])
            active_bindings = []
            for binding in db.query(auth_models.AuthUserRole).filter_by(user_id=registration["user_id"]).all():
                metadata = db.get(auth_models.AuthRoleBindingMetadata, binding.id)
                if metadata is None or metadata.state == "active":
                    active_bindings.append((binding, metadata))
            assert user.display_name == "张三"
            assert profile.position == "高级工程技术员"
            assert profile.primary_department == "engineering"
            assert profile.phone == "13900000000"
            assert profile.email == "zhangsan@example.com"
            assert [
                (binding.role_id, binding.factory_id, binding.department)
                for binding, _ in active_bindings
            ] == [("position_sales_business", "huaxing", "sales-business")]
            assert active_bindings[0][1].source_type == "system_position"

        client.post("/api/auth/logout")
        approved_profile = login(client, "custom-engineering-title", "Strong123")
        assert approved_profile["profile"]["position"] == "高级工程技术员"
        assert approved_profile["roles"] == ["业务"]
        assert "customer_price:read" in approved_profile["permissions"]
        assert "molding_sample:create" not in approved_profile["permissions"]
        assert "molding_sample:cross_factory_read" not in approved_profile["permissions"]


def test_registration_decisions_use_a_postgresql_row_lock(monkeypatch):
    with make_client(monkeypatch):
        from sqlalchemy.dialects import postgresql

        system_service = importlib.import_module("app.services.system")
        statements = [
            system_service.registration_request_for_update_statement("registration-lock-test"),
            system_service.role_metadata_for_update_statement(["position_engineering_engineer"]),
            system_service.authorization_revision_for_update_statement("user-lock-test"),
        ]
        for statement in statements:
            compiled = str(statement.compile(dialect=postgresql.dialect()))
            assert "FOR UPDATE" in compiled


def test_registration_role_catalog_exposes_scope_guidance_and_rejects_wrong_scope(monkeypatch):
    with make_client(monkeypatch) as client:
        assert client.post("/api/auth/register", json=register_payload("wrong-role-scope")).status_code == 200
        login(client, "admin")

        roles = {role["code"]: role for role in client.get("/api/system/roles").json()}
        assert roles["engineer"]["applicable_departments"] == ["engineering"]
        assert roles["engineer"]["requires_global_factory"] is False
        assert "工程部" in roles["engineer"]["scope_guidance"]
        assert roles["group_molding_readonly"]["applicable_departments"] == ["*"]
        assert roles["group_molding_readonly"]["requires_global_factory"] is True

        request_id = next(
            item["id"]
            for item in client.get("/api/system/registration-requests?status=pending").json()
            if item["username"] == "wrong-role-scope"
        )
        response = client.post(
            f"/api/system/registration-requests/{request_id}/approve",
            json={
                "role_assignments": [
                    {"role_id": "molding_clerk", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "验证错误范围被拒绝",
            },
        )
        assert response.status_code == 400
        assert "当前范围不生效" in response.json()["detail"]
        assert client.get("/api/system/registration-requests?status=pending").json()[0]["status"] == "pending"


def test_registration_approval_flushes_role_before_binding_metadata(monkeypatch):
    with make_client(monkeypatch) as client:
        register_response = client.post(
            "/api/auth/register",
            json=register_payload("approval-postgres-fk-order"),
        )
        assert register_response.status_code == 200

        login(client, "admin")
        requests = client.get("/api/system/registration-requests?status=pending").json()
        request = next(item for item in requests if item["username"] == "approval-postgres-fk-order")

        from sqlalchemy.orm import Session as OrmSession

        original_flush = OrmSession.flush
        relevant_flushes: list[set[str]] = []

        def recording_flush(self, objects=None):
            pending_types = {type(item).__name__ for item in self.new}
            if pending_types & {"AuthUserRole", "AuthRoleBindingMetadata"}:
                relevant_flushes.append(pending_types)
            return original_flush(self, objects)

        monkeypatch.setattr(OrmSession, "flush", recording_flush)

        approve_response = client.post(
            f"/api/system/registration-requests/{request['id']}/approve",
            json={
                "role_assignments": [
                    {"role_id": "engineer", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "验证 PostgreSQL 外键写入顺序",
            },
        )

        assert approve_response.status_code == 200
        assert relevant_flushes
        assert "AuthUserRole" in relevant_flushes[0]
        assert "AuthRoleBindingMetadata" not in relevant_flushes[0]
        assert any(
            "AuthRoleBindingMetadata" in pending_types
            and "AuthUserRole" not in pending_types
            for pending_types in relevant_flushes[1:]
        )


def test_registration_approval_flush_remains_atomic_on_late_failure(monkeypatch):
    with make_client(monkeypatch) as client:
        username = "approval-flush-rollback"
        register_response = client.post(
            "/api/auth/register",
            json=register_payload(username),
        )
        assert register_response.status_code == 200

        login(client, "admin")
        requests = client.get("/api/system/registration-requests?status=pending").json()
        request = next(item for item in requests if item["username"] == username)
        request_id = request["id"]
        user_id = request["user_id"]

        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        with db_module.SessionLocal() as db:
            metadata_count_before = db.query(auth_models.AuthRoleBindingMetadata).count()
            profile = db.get(auth_models.EmployeeProfile, user_id)
            profile_before = (
                profile.position,
                profile.confirmation_status,
                profile.source_registration_request_id,
                profile.updated_at,
            )
            registration_position_before = db.get(
                auth_models.AuthRegistrationRequest,
                request_id,
            ).position
            revision_before = db.get(auth_models.AuthUserAuthorizationRevision, user_id).revision

        system_service = importlib.import_module("app.services.system")

        def fail_before_commit(*args, **kwargs):
            raise RuntimeError("injected late approval failure")

        monkeypatch.setattr(system_service, "add_auth_audit", fail_before_commit)

        with pytest.raises(RuntimeError, match="injected late approval failure"):
            client.post(
                f"/api/system/registration-requests/{request_id}/approve",
                json={
                    "role_assignments": [
                        {"role_id": "engineer", "factory_id": "huaxing", "department": "engineering"}
                    ],
                    "review_comment": "验证审批事务整体回滚",
                    "position": "高级工程技术员",
                },
            )

        with db_module.SessionLocal() as db:
            registration = db.get(auth_models.AuthRegistrationRequest, request_id)
            user = db.get(auth_models.AuthUser, user_id)

            assert registration.status == "pending"
            assert registration.reviewed_at == ""
            assert registration.position == registration_position_before
            assert user.status == "pending"
            assert db.query(auth_models.AuthUserRole).filter_by(user_id=user_id).count() == 0
            assert db.query(auth_models.AuthRoleBindingMetadata).count() == metadata_count_before
            assert db.query(auth_models.AuthAuthorizationEvent).filter_by(target_user_id=user_id).count() == 0
            profile = db.get(auth_models.EmployeeProfile, user_id)
            assert (
                profile.position,
                profile.confirmation_status,
                profile.source_registration_request_id,
                profile.updated_at,
            ) == profile_before
            assert db.get(auth_models.AuthUserAuthorizationRevision, user_id).revision == revision_before


def test_sales_business_supervisor_registration_recommends_quote_supervisor_role(monkeypatch):
    with make_client(monkeypatch) as client:
        payload = register_payload("sales-supervisor")
        payload.update({
            "display_name": "张赛英",
            "department": "sales-business",
            "position": "车间业务主管",
        })
        register_response = client.post("/api/auth/register", json=payload)
        assert register_response.status_code == 200

        login(client, "admin")
        roles_response = client.get("/api/system/roles")
        assert roles_response.status_code == 200
        sales_supervisor_role = next(
            role for role in roles_response.json() if role["id"] == "sales_customer_supervisor"
        )
        assert sales_supervisor_role["name"] == "车间业务主管"

        requests = client.get("/api/system/registration-requests?status=pending").json()
        request = next(item for item in requests if item["username"] == "sales-supervisor")
        assert request["recommended_role_ids"] == ["position_sales_supervisor"]

        approve_response = client.post(
            f"/api/system/registration-requests/{request['id']}/approve",
            json={
                "role_assignments": [
                    {"role_id": "sales_customer_supervisor", "factory_id": "huaxing", "department": "sales-business"}
                ],
                "review_comment": "车间业务主管账号",
            },
        )
        assert approve_response.status_code == 200

        logout(client)
        profile = login(client, "sales-supervisor", "Strong123")
        assert "车间业务主管" in profile["roles"]
        assert "customer_price:read" in profile["permissions"]
        assert "customer_price:export_customer_quote" in profile["permissions"]
        assert profile["department_scopes"] == ["sales-business"]


def test_manager_position_recommendations_stay_inside_registration_department_scope(monkeypatch):
    cases = [
        ("engineering-manager", "engineering", "工程经理", "position_engineering_manager"),
        ("warehouse-manager", "pmc-warehouse", "仓库经理", "position_warehouse_manager"),
        ("shipping-lead", "shipping", "船务主管", "position_shipping_admin"),
        ("production-manager", "production", "生产经理", "position_production_manager"),
        ("qa-manager", "qa", "品质经理", "position_qa_manager"),
        ("sales-manager", "sales-business", "销售经理", "position_sales_manager"),
    ]

    with make_client(monkeypatch) as client:
        for index, (username, department, position, _) in enumerate(cases):
            payload = register_payload(username)
            payload.update({"department": department, "position": position, "phone": f"1380000000{index}"})
            response = client.post("/api/auth/register", json=payload)
            assert response.status_code == 200, response.text

        login(client, "admin")
        roles = {role["id"]: role for role in client.get("/api/system/roles").json()}
        requests = {
            request["username"]: request
            for request in client.get("/api/system/registration-requests?status=pending").json()
        }

        for username, department, _, expected_role_id in cases:
            request = requests[username]
            assert request["recommended_role_ids"] == [expected_role_id]
            recommended_role = roles[expected_role_id]
            assert recommended_role["requires_global_factory"] is False
            assert (
                not recommended_role["applicable_departments"]
                or "*" in recommended_role["applicable_departments"]
                or department in recommended_role["applicable_departments"]
            )


def test_non_admin_cannot_use_system_user_management(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "engineer")

        assert client.get("/api/system/users").status_code == 403
        assert client.get("/api/system/registration-requests").status_code == 403
        assert client.get("/api/system/roles").status_code == 403


def test_user_list_includes_registration_contact_info(monkeypatch):
    with make_client(monkeypatch) as client:
        payload = register_payload("contact-user")
        payload["phone"] = "13811112222"
        payload["email"] = "contact@example.com"
        client.post("/api/auth/register", json=payload)

        login(client, "admin")
        response = client.get("/api/system/users")

        assert response.status_code == 200
        contact_user = next(user for user in response.json() if user["username"] == "contact-user")
        assert contact_user["phone"] == "13811112222"
        assert contact_user["email"] == "contact@example.com"


def test_system_user_list_uses_each_users_current_avatar(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "engineer")
        upload_response = client.post(
            "/api/auth/me/avatar",
            files={"file": ("engineer.png", make_avatar_png(), "image/png")},
        )
        assert upload_response.status_code == 200
        logout(client)

        login(client, "admin")
        users_response = client.get("/api/system/users")
        assert users_response.status_code == 200
        engineer = next(user for user in users_response.json() if user["username"] == "engineer")
        avatar_url = engineer["avatar_url"]
        assert avatar_url.startswith(f"/api/system/users/{engineer['id']}/avatar?v=")

        avatar_response = client.get(avatar_url)
        assert avatar_response.status_code == 200
        assert avatar_response.headers["content-type"] == "image/png"
        assert avatar_response.headers["cache-control"] == "private, no-store"
        assert avatar_response.content.startswith(b"\x89PNG")

        logout(client)
        login(client, "engineer")
        assert client.get(avatar_url).status_code == 403


def test_reject_suspend_restore_and_last_admin_guard(monkeypatch):
    with make_client(monkeypatch) as client:
        ensure_test_user("engineer")
        client.post("/api/auth/register", json=register_payload("lisi"))
        login(client, "admin")

        request_id = client.get("/api/system/registration-requests?status=pending").json()[0]["id"]
        reject_response = client.post(
            f"/api/system/registration-requests/{request_id}/reject",
            json={"review_comment": "资料不完整"},
        )
        assert reject_response.status_code == 200
        assert reject_response.json()["status"] == "rejected"

        logout(client)
        rejected_login = client.post("/api/auth/login", json={"username": "lisi", "password": "Strong123"})
        assert rejected_login.status_code == 401
        assert rejected_login.json()["detail"] == "账号申请未通过，原因：资料不完整"

        login(client, "admin")
        users = client.get("/api/system/users?status=active").json()
        engineer_user = next(user for user in users if user["username"] == "engineer")

        suspend_response = client.patch(
            f"/api/system/users/{engineer_user['id']}/status",
            json={"status": "suspended"},
        )
        assert suspend_response.status_code == 200
        assert suspend_response.json()["status"] == "suspended"

        logout(client)
        suspended_login = client.post("/api/auth/login", json={"username": "engineer", "password": "123456"})
        assert suspended_login.status_code == 401
        assert suspended_login.json()["detail"] == "账号已停用，请联系管理员"

        login(client, "admin")
        restore_response = client.patch(
            f"/api/system/users/{engineer_user['id']}/status",
            json={"status": "active"},
        )
        assert restore_response.status_code == 200
        assert restore_response.json()["status"] == "active"

        admin_user = next(user for user in client.get("/api/system/users?status=active").json() if user["username"] == "admin")
        last_admin_response = client.patch(
            f"/api/system/users/{admin_user['id']}/status",
            json={"status": "suspended"},
        )
        assert last_admin_response.status_code == 400
        assert last_admin_response.json()["detail"] == "不能停用最后一个集团超级管理员"


def test_scoped_manager_cannot_bypass_iam_with_registration_approval(monkeypatch):
    with make_client(monkeypatch) as client:
        huaxing = register_payload("scope-huaxing")
        huadeng = register_payload("scope-huadeng")
        huadeng["factory_id"] = "huadeng"
        huadeng["phone"] = "13900000000"
        high_risk = register_payload("scope-high-risk")
        high_risk["phone"] = "13700000000"
        assert client.post("/api/auth/register", json=huaxing).status_code == 200
        assert client.post("/api/auth/register", json=huadeng).status_code == 200
        assert client.post("/api/auth/register", json=high_risk).status_code == 200

        create_scoped_permission_manager()
        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        auth_service = importlib.import_module("app.services.auth")
        with db_module.SessionLocal() as db:
            db.add(auth_models.AuthRole(id="basic_reader", code="basic_reader", name="基础查看", description="普通权限测试"))
            db.flush()
            now = auth_service.now_text()
            db.add(
                auth_models.AuthRoleMetadata(
                    role_id="basic_reader",
                    version=1,
                    protected=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            read_permission = db.query(auth_models.AuthPermission).filter_by(code="molding_sample:read").one()
            db.add(
                auth_models.AuthRolePermission(
                    id=f"basic_reader:{read_permission.id}",
                    role_id="basic_reader",
                    permission_id=read_permission.id,
                )
            )
            db.commit()
        login(client, "admin")
        visible = client.get("/api/system/registration-requests?status=pending")
        assert visible.status_code == 200
        visible_by_username = {item["username"]: item for item in visible.json()}
        assert set(visible_by_username) == {"scope-huaxing", "scope-high-risk", "scope-huadeng"}
        login(client, "factory-permission-admin")
        assert client.get("/api/system/registration-requests?status=pending").status_code == 403

        approved = client.post(
            f"/api/system/registration-requests/{visible_by_username['scope-huaxing']['id']}/approve",
            json={
                "role_assignments": [
                    {"role_id": "basic_reader", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "本厂工程岗位资料核对完成",
            },
        )
        assert approved.status_code == 403, approved.text

        high_risk_response = client.post(
            f"/api/system/registration-requests/{visible_by_username['scope-high-risk']['id']}/approve",
            json={
                "role_assignments": [
                    {"role_id": "admin", "factory_id": "huaxing", "department": "engineering"}
                ],
                "review_comment": "尝试直接授予管理员",
            },
        )
        assert high_risk_response.status_code == 403
        assert "仅系统管理员" in high_risk_response.json()["detail"]

        with db_module.SessionLocal() as db:
            remote_request = db.query(auth_models.AuthRegistrationRequest).filter_by(username="scope-huadeng").one()
            remote_request_id = remote_request.id

        cross_scope_response = client.post(
            f"/api/system/registration-requests/{remote_request_id}/approve",
            json={
                "role_assignments": [
                    {"role_id": "engineer", "factory_id": "huadeng", "department": "engineering"}
                ],
                "review_comment": "尝试跨厂审批",
            },
        )
        assert cross_scope_response.status_code == 403


def test_rejected_registration_can_be_resubmitted_with_same_username(monkeypatch):
    with make_client(monkeypatch) as client:
        client.post("/api/auth/register", json=register_payload("resubmit-user"))
        login(client, "admin")

        first_request_id = client.get("/api/system/registration-requests?status=pending").json()[0]["id"]
        reject_response = client.post(
            f"/api/system/registration-requests/{first_request_id}/reject",
            json={"review_comment": "补充手机号"},
        )
        assert reject_response.status_code == 200
        assert reject_response.json()["status"] == "rejected"
        logout(client)

        resubmitted_payload = register_payload("resubmit-user")
        resubmitted_payload.update(
            {
                "display_name": "张三二次提交",
                "password": "NewStrong123",
                "confirm_password": "NewStrong123",
                "phone": "13900000000",
                "position": "高级工程师",
            }
        )
        resubmit_response = client.post("/api/auth/register", json=resubmitted_payload)
        assert resubmit_response.status_code == 200
        assert resubmit_response.json()["status"] == "pending"

        pending_login_response = client.post(
            "/api/auth/login",
            json={"username": "resubmit-user", "password": "NewStrong123"},
        )
        assert pending_login_response.status_code == 401
        assert pending_login_response.json()["detail"] == "账号申请正在审批中，请等待管理员开通"

        login(client, "admin")
        pending_requests = client.get("/api/system/registration-requests?status=pending").json()
        resubmitted_request = next(item for item in pending_requests if item["username"] == "resubmit-user")
        assert resubmitted_request["id"] != first_request_id
        assert resubmitted_request["display_name"] == "张三二次提交"
        assert resubmitted_request["phone"] == "13900000000"
        assert resubmitted_request["position"] == "高级工程师"

        rejected_requests = client.get("/api/system/registration-requests?status=rejected").json()
        assert any(item["id"] == first_request_id for item in rejected_requests)

        notifications = client.get("/api/system/notifications").json()
        assert any(
            notification["type"] == "user_registration"
            and notification["status"] == "unread"
            and notification["payload"]["registration_request_id"] == resubmitted_request["id"]
            for notification in notifications
        )


def test_system_notification_access_is_limited_to_targeted_accounts(monkeypatch):
    with make_client(monkeypatch) as client:
        client.post("/api/auth/register", json=register_payload("wangwu"))
        login(client, "admin")
        notification_id = client.get("/api/system/notifications").json()[0]["id"]
        logout(client)

        login(client, "engineer")
        update_response = client.patch(
            f"/api/system/notifications/{notification_id}",
            json={"status": "handled"},
        )
        assert update_response.status_code == 403


def test_system_notification_feed_supports_incremental_changes_without_changing_legacy_list(monkeypatch):
    with make_client(monkeypatch) as client:
        client.post("/api/auth/register", json=register_payload("incremental-system-notification"))
        login(client, "admin")

        legacy_response = client.get("/api/system/notifications")
        assert legacy_response.status_code == 200
        legacy_notifications = legacy_response.json()
        assert legacy_notifications

        future_response = client.get(
            "/api/system/notifications",
            params={"changed_after": "2099-01-01T00:00:00+08:00"},
        )
        assert future_response.status_code == 200
        assert future_response.json() == []

        historical_response = client.get(
            "/api/system/notifications",
            params={"changed_after": "2000-01-01T00:00:00+08:00"},
        )
        assert historical_response.status_code == 200
        assert [item["id"] for item in historical_response.json()] == [
            item["id"] for item in legacy_notifications
        ]

        invalid_response = client.get(
            "/api/system/notifications",
            params={"changed_after": "not-a-timestamp"},
        )
        assert invalid_response.status_code == 422


def test_handled_system_notification_cannot_be_downgraded_to_read(monkeypatch):
    with make_client(monkeypatch) as client:
        client.post("/api/auth/register", json=register_payload("terminal-system-notification"))
        login(client, "admin")
        notification = client.get("/api/system/notifications").json()[0]

        handled_response = client.patch(
            f"/api/system/notifications/{notification['id']}",
            json={"status": "handled"},
        )
        # A notification cannot complete the underlying registration workflow.
        assert handled_response.status_code == 409
        pending = client.get("/api/system/registration-requests?status=pending").json()
        assert len(pending) == 1
        assert client.post(f"/api/system/registration-requests/{pending[0]['id']}/reject",
            json={"review_comment": "核对后拒绝申请"}).status_code == 200
        handled_payload = next(n for n in client.get("/api/system/notifications").json() if n["id"] == notification["id"])
        assert handled_payload["status"] == "handled"
        assert handled_payload["handled_at"]

        read_response = client.patch(
            f"/api/system/notifications/{notification['id']}",
            json={"status": "read"},
        )
        assert read_response.status_code == 200
        assert read_response.json()["status"] == "handled"
        assert read_response.json()["handled_at"] == handled_payload["handled_at"]


def test_registration_notifications_are_admin_only_even_for_matching_department(monkeypatch):
    with make_client(monkeypatch) as client:
        huaxing_engineering = register_payload("registration-hx-engineering")
        huaxing_production = register_payload("registration-hx-production")
        huaxing_production["department"] = "production"
        huaxing_production["position"] = "生产文员"
        huaxing_production["phone"] = "13900000000"
        huadeng_engineering = register_payload("registration-hd-engineering")
        huadeng_engineering["factory_id"] = "huadeng"
        huadeng_engineering["phone"] = "13700000000"

        assert client.post("/api/auth/register", json=huaxing_engineering).status_code == 200
        assert client.post("/api/auth/register", json=huaxing_production).status_code == 200
        assert client.post("/api/auth/register", json=huadeng_engineering).status_code == 200

        login(client, "admin")
        notifications = {
            item["payload"]["registration_request_id"]: item
            for item in client.get("/api/system/notifications").json()
            if item["type"] == "user_registration"
        }
        requests = {
            item["username"]: item
            for item in client.get("/api/system/registration-requests?status=pending").json()
        }
        engineering_notification = notifications[requests["registration-hx-engineering"]["id"]]
        production_notification = notifications[requests["registration-hx-production"]["id"]]
        huadeng_notification = notifications[requests["registration-hd-engineering"]["id"]]
        assert engineering_notification["target_department"] == "engineering"
        assert production_notification["target_department"] == "production"
        assert huadeng_notification["target_factory_id"] == "huadeng"
        logout(client)

        create_scoped_permission_manager("notification-hx-engineering", "huaxing", "engineering")
        create_scoped_permission_manager("notification-hx-production", "huaxing", "production")
        create_scoped_permission_manager("notification-hd-engineering", "huadeng", "engineering")

        login(client, "notification-hx-engineering")
        visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert engineering_notification["id"] not in visible_ids
        assert client.patch(
            f"/api/system/notifications/{engineering_notification['id']}",
            json={"status": "read"},
        ).status_code == 403
        assert production_notification["id"] not in visible_ids
        assert huadeng_notification["id"] not in visible_ids
        assert client.patch(
            f"/api/system/notifications/{production_notification['id']}",
            json={"status": "read"},
        ).status_code == 403
        assert client.patch(
            f"/api/system/notifications/{huadeng_notification['id']}",
            json={"status": "handled"},
        ).status_code == 403


def test_registration_notification_department_scope_is_enforced_in_all_modes(
    monkeypatch,
    caplog,
):
    with make_client(monkeypatch, authz_mode="shadow") as client:
        payload = register_payload("shadow-production-registration")
        payload["department"] = "production"
        payload["position"] = "生产文员"
        assert client.post("/api/auth/register", json=payload).status_code == 200

        login(client, "admin")
        notification = next(
            item
            for item in client.get("/api/system/notifications").json()
            if item["type"] == "user_registration"
        )
        logout(client)

        create_scoped_permission_manager("shadow-hx-engineering", "huaxing", "engineering")
        login(client, "shadow-hx-engineering")
        with caplog.at_level("WARNING", logger="app.services.system"):
            visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert notification["id"] not in visible_ids

    with make_client(monkeypatch, authz_mode="legacy") as client:
        payload = register_payload("legacy-production-registration")
        payload["department"] = "production"
        payload["position"] = "生产文员"
        assert client.post("/api/auth/register", json=payload).status_code == 200

        login(client, "admin")
        notification = next(
            item
            for item in client.get("/api/system/notifications").json()
            if item["type"] == "user_registration"
        )
        logout(client)

        create_scoped_permission_manager("legacy-hx-engineering", "huaxing", "engineering")
        login(client, "legacy-hx-engineering")
        visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert notification["id"] not in visible_ids


def test_matching_and_unmatched_password_reset_notifications_are_admin_only(monkeypatch):
    with make_client(monkeypatch) as client:
        ensure_test_user("engineer")
        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        auth_service = importlib.import_module("app.services.auth")
        with db_module.SessionLocal() as db:
            now = auth_service.now_text()
            profile = db.get(auth_models.EmployeeProfile, "user-engineer")
            if profile is None:
                db.add(
                    auth_models.EmployeeProfile(
                        user_id="user-engineer",
                        primary_factory_id="huaxing",
                        primary_department="engineering",
                        position="工程师",
                        phone="",
                        email="",
                        confirmation_status="confirmed",
                        source_registration_request_id="",
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                profile.primary_factory_id = "huaxing"
                profile.primary_department = "engineering"
                profile.updated_at = now
            db.commit()

        matched_request_response = client.post(
            "/api/auth/password-reset-requests",
            json={
                "username": "engineer",
                "display_name": "华兴工程师",
                "contact": "13800000000",
                "note": "忘记密码",
            },
        )
        assert matched_request_response.status_code == 200
        unmatched_request_response = client.post(
            "/api/auth/password-reset-requests",
            json={
                "username": "unknown-reset-user",
                "display_name": "未知账号",
                "contact": "13900000000",
                "note": "账号无法匹配",
            },
        )
        assert unmatched_request_response.status_code == 200
        matched_request_id = matched_request_response.json()["request_id"]
        unmatched_request_id = unmatched_request_response.json()["request_id"]

        login(client, "admin")
        reset_notifications = [
            item
            for item in client.get("/api/system/notifications").json()
            if item["type"] == "password_reset"
        ]
        matched_notification = next(
            item
            for item in reset_notifications
            if item["payload"]["password_reset_request_id"] == matched_request_id
        )
        unmatched_notification = next(
            item
            for item in reset_notifications
            if item["payload"]["password_reset_request_id"] == unmatched_request_id
        )
        assert matched_notification["target_factory_id"] == "huaxing"
        assert matched_notification["target_department"] == "engineering"
        assert unmatched_notification["target_factory_id"] == "*"
        assert unmatched_notification["target_department"] == "system"
        logout(client)

        create_scoped_permission_manager("reset-hx-engineering", "huaxing", "engineering")
        create_scoped_permission_manager("reset-hx-production", "huaxing", "production")

        login(client, "reset-hx-engineering")
        visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert matched_notification["id"] not in visible_ids
        assert unmatched_notification["id"] not in visible_ids
        logout(client)

        login(client, "reset-hx-production")
        visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert matched_notification["id"] not in visible_ids
        assert unmatched_notification["id"] not in visible_ids
        assert client.patch(
            f"/api/system/notifications/{matched_notification['id']}",
            json={"status": "read"},
        ).status_code == 403
        assert client.patch(
            f"/api/system/notifications/{unmatched_notification['id']}",
            json={"status": "handled"},
        ).status_code == 403


def test_unmatched_password_reset_is_superadmin_only_even_in_legacy_mode(monkeypatch):
    with make_client(monkeypatch, authz_mode="legacy") as client:
        assert client.post(
            "/api/auth/password-reset-requests",
            json={
                "username": "unknown-legacy-reset-user",
                "display_name": "历史未知账号",
                "contact": "13900000001",
                "note": "验证灰度兼容",
            },
        ).status_code == 200

        login(client, "admin")
        notification = next(
            item
            for item in client.get("/api/system/notifications").json()
            if item["type"] == "password_reset"
        )
        logout(client)

        create_scoped_permission_manager("legacy-reset-manager", "huaxing", "engineering")
        login(client, "legacy-reset-manager")
        visible_ids = {item["id"] for item in client.get("/api/system/notifications").json()}
        assert notification["id"] not in visible_ids


def test_admin_can_approve_same_browser_password_reset_from_notification(monkeypatch):
    with make_client(monkeypatch) as client:
        ensure_test_user("engineer")

        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        auth_service = importlib.import_module("app.services.auth")
        with db_module.SessionLocal() as db:
            engineer = db.get(auth_models.AuthUser, "user-engineer")
            salt, password_hash = auth_service.make_password_hash("OldStrong123")
            engineer.password_salt = salt
            engineer.password_hash = password_hash
            engineer.force_password_change = 0
            db.commit()

        request_response = client.post(
            "/api/auth/password-reset-requests",
            json={
                "username": "engineer",
                "display_name": "华兴工程师",
                "contact": "13800000000",
                "note": "忘记密码",
            },
        )
        assert request_response.status_code == 200

        login(client, "admin")
        request_id = request_response.json()["request_id"]
        reset_response = client.post(
            f"/api/system/password-reset-requests/{request_id}/approve",
            json={
                "review_comment": "已电话核验员工身份",
                "identity_verified": True,
            },
        )
        assert reset_response.status_code == 200
        assert "temporary_password" not in reset_response.json()
        assert reset_response.json()["request"]["status"] == "approved"
        password_reset_notification = next(
            notification
            for notification in client.get("/api/system/notifications").json()
            if notification["payload"].get("password_reset_request_id") == request_id
        )

        handled_notification = next(
            notification
            for notification in client.get("/api/system/notifications").json()
            if notification["id"] == password_reset_notification["id"]
        )
        assert handled_notification["status"] == "handled"
        assert handled_notification["handled_at"]

        logout(client)
        old_password_login = client.post("/api/auth/login", json={"username": "engineer", "password": "OldStrong123"})
        assert old_password_login.status_code == 200
        logout(client)

        claim_status = client.get("/api/auth/password-reset-claim")
        assert claim_status.status_code == 200
        assert claim_status.json()["can_complete"] is True
        completed = client.post(
            "/api/auth/password-reset-claim/complete",
            json={
                "new_password": "NewStrong456!",
                "confirm_password": "NewStrong456!",
            },
        )
        assert completed.status_code == 200
        assert client.post(
            "/api/auth/login",
            json={"username": "engineer", "password": "OldStrong123"},
        ).status_code == 401
        new_password_login = client.post(
            "/api/auth/login",
            json={"username": "engineer", "password": "NewStrong456!"},
        )
        assert new_password_login.status_code == 200
        assert new_password_login.json()["force_password_change"] is False
