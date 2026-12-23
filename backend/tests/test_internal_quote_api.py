import importlib
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote as url_quote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient


TEST_TMP_DIR = Path(__file__).resolve().parents[1] / ".pytest-tmp"
BACKEND_DIR = Path(__file__).resolve().parents[1]
ADMIN_TEST_PASSWORD = "AdminSeed123!"
ALL_SECTION_CODES = [
    "engineering",
    "molding",
    "assembly",
    "painting",
    "electronic",
    "slush",
    "sewing",
    "hair",
    "sales",
]
DEFAULT_FREIGHT_ROUTES = [
    {"route_key": "hk40", "route_name": "HK 40 柜", "capacity_key": "cap_40", "freight_hkd": "8000", "lifting_hkd": "0"},
    {"route_key": "hk20", "route_name": "HK 20 柜", "capacity_key": "cap_20", "freight_hkd": "7100", "lifting_hkd": "0"},
    {"route_key": "yt40", "route_name": "YT 40 柜", "capacity_key": "cap_40", "freight_hkd": "7200", "lifting_hkd": "0"},
    {"route_key": "yt20", "route_name": "YT 20 柜", "capacity_key": "cap_20", "freight_hkd": "6000", "lifting_hkd": "0"},
    {"route_key": "hk10t", "route_name": "HK 10 吨车", "capacity_key": "cap_10t", "freight_hkd": "14900", "lifting_hkd": "0"},
    {"route_key": "yt10t", "route_name": "YT 10 吨车", "capacity_key": "cap_10t", "freight_hkd": "11500", "lifting_hkd": "0"},
    {"route_key": "hk5t", "route_name": "HK 5 吨车", "capacity_key": "cap_5t", "freight_hkd": "12500", "lifting_hkd": "0"},
    {"route_key": "yt5t", "route_name": "YT 5 吨车", "capacity_key": "cap_5t", "freight_hkd": "11000", "lifting_hkd": "0"},
]

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def make_client(monkeypatch) -> TestClient:
    TEST_TMP_DIR.mkdir(exist_ok=True)
    database_url = f"sqlite:///{TEST_TMP_DIR / f'internal_quote_{uuid4().hex}.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", ADMIN_TEST_PASSWORD)

    for module_name in list(sys.modules):
        if module_name == "app" or module_name.startswith("app."):
            del sys.modules[module_name]

    main = importlib.import_module("app.main")
    return TestClient(main.app)


def ensure_user(username: str, role_id: str, department: str, factory_id: str = "huaxing") -> None:
    db_module = importlib.import_module("app.db")
    auth_models = importlib.import_module("app.models.auth")
    auth_service = importlib.import_module("app.services.auth")
    user_id = f"user-{username}"
    with db_module.SessionLocal() as db:
        if db.get(auth_models.AuthUser, user_id) is None:
            salt, password_hash = auth_service.make_password_hash("123456")
            db.add(
                auth_models.AuthUser(
                    id=user_id,
                    username=username,
                    display_name=username,
                    password_salt=salt,
                    password_hash=password_hash,
                    status="active",
                    force_password_change=0,
                    created_at=auth_service.now_text(),
                    updated_at=auth_service.now_text(),
                )
            )
        binding_id = f"{user_id}:{role_id}:{factory_id}:{department}"
        if db.get(auth_models.AuthUserRole, binding_id) is None:
            db.add(
                auth_models.AuthUserRole(
                    id=binding_id,
                    user_id=user_id,
                    role_id=role_id,
                    factory_id=factory_id,
                    department=department,
                )
            )
        db.commit()


def grant_user_permission(
    username: str,
    permission_code: str,
    department: str,
    factory_id: str = "huaxing",
) -> None:
    db_module = importlib.import_module("app.db")
    auth_models = importlib.import_module("app.models.auth")
    auth_service = importlib.import_module("app.services.auth")
    with db_module.SessionLocal() as db:
        permission = db.query(auth_models.AuthPermission).filter_by(code=permission_code).one()
        timestamp = auth_service.now_text()
        db.add(
            auth_models.AuthUserPermissionOverride(
                id=f"override-{username}-{permission_code.replace(':', '-')}",
                user_id=f"user-{username}",
                permission_id=permission.id,
                effect="allow",
                factory_id=factory_id,
                department=department,
                status="active",
                valid_from=timestamp,
                valid_until="",
                reason="测试个人授权",
                source_type="manual",
                created_by_user_id="user-admin",
                approved_by_user_id="user-admin",
                created_at=timestamp,
                updated_at=timestamp,
            )
        )
        db.commit()


def login(
    client: TestClient,
    username: str,
    role_id: str,
    department: str,
    factory_id: str = "huaxing",
) -> dict:
    ensure_user(username, role_id, department, factory_id)
    response = client.post("/api/auth/login", json={"username": username, "password": "123456"})
    assert response.status_code == 200
    return response.json()


def logout(client: TestClient) -> None:
    response = client.post("/api/auth/logout")
    assert response.status_code == 204


def create_payload(
    *,
    initiator_department: str = "sales-business",
    suffix: str = "001",
    participating_sections: list[str] | None = None,
) -> dict:
    # Creation now validates its reviewer against active accounts. This shared
    # fixture can be reused by tests that change the quote's factory.
    ensure_user("iq_default_reviewer", "sales_customer_supervisor", "sales-business", "*")
    payload = {
        "factory_id": "huaxing",
        "workshop_code": "huaxing-workshop",
        "workshop_name": "华兴",
        "quote_no": f"IQ-TEST-{suffix}",
        "product_name": "内部报价测试产品",
        "customer": "测试客户",
        "qty": 5000,
        "version_label": "V1",
        "initiator_department": initiator_department,
        "business_owner_id": "user-iq_default_reviewer",
        "business_owner_name": "iq_default_reviewer",
        "target_customer_price": "USD 3.50",
        "target_date": "2026-08-01",
        "remark": "P1 回归",
        "workflow_mode": "section_review",
    }
    if participating_sections is not None:
        payload["participating_sections"] = participating_sections
    return payload


def test_mapped_import_template_download_requires_quote_access_and_returns_xlsx(monkeypatch):
    with make_client(monkeypatch) as client:
        anonymous = client.get("/api/internal-quotes/quote-missing/imports/mold/template")
        assert anonymous.status_code == 401

        login(client, "iq_template_download", "sales_customer_owner", "sales-business")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="TEMPLATE", participating_sections=ALL_SECTION_CODES),
        )
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]

        response = client.get(f"/api/internal-quotes/{quote_id}/imports/molding/template")
        assert response.status_code == 200, response.text
        assert response.content.startswith(b"PK")
        assert response.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert response.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")
        assert response.headers["content-disposition"].endswith("-2026.07.xlsx")

        fixed_templates = {
            "mold": "展兴模具--工模报价表.xlsx",
            "assembly": "装工.xlsx",
            "hardware": "五金1.xlsx",
            "painting": "喷油报价单.xlsx",
            "electronic": "电子报价单.xlsx",
            "sewing": "车缝报价单.xlsx",
            "hair": "车发部报价单.xls",
        }
        for import_type, file_name in fixed_templates.items():
            fixed_response = client.get(
                f"/api/internal-quotes/{quote_id}/imports/{import_type}/template"
            )
            assert fixed_response.status_code == 200, fixed_response.text
            assert fixed_response.headers["content-type"] == (
                "application/vnd.ms-excel" if import_type == "hair"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            assert fixed_response.content == (
                BACKEND_DIR
                / "app"
                / "data"
                / "internal_quote_import_templates"
                / "blank"
                / file_name
            ).read_bytes()
            assert fixed_response.headers["content-disposition"] == (
                f"attachment; filename*=UTF-8''{url_quote(file_name)}"
            )

        invalid = client.get(f"/api/internal-quotes/{quote_id}/imports/unknown/template")
        assert invalid.status_code == 400


def test_sales_create_keeps_all_section_slots_but_only_mandatory_departments_participate(monkeypatch):
    with make_client(monkeypatch) as client:
        anonymous = client.get("/api/internal-quotes?factory_id=huaxing")
        assert anonymous.status_code == 401

        profile = login(client, "iq_sales_create", "sales_customer_owner", "sales-business")
        assert "internal_quote:create" in profile["permissions"]
        missing_target = create_payload(suffix="NO-TARGET")
        missing_target["target_customer_price"] = "   "
        rejected = client.post("/api/internal-quotes", json=missing_target)
        assert rejected.status_code == 422

        response = client.post("/api/internal-quotes", json=create_payload())
        assert response.status_code == 201, response.text
        quote = response.json()
        assert quote["status"] == "drafting"
        assert quote["initiator_department"] == "sales-business"
        assert quote["business_owner_name"] == "iq_default_reviewer"
        assert quote["target_customer_price"] == "USD 3.50"
        assert len(quote["sections"]) == 9
        assert [section["department"] for section in quote["sections"]] == [
            "engineering",
            "molding",
            "assembly",
            "painting",
            "electronic",
            "slush",
            "sewing",
            "hair",
            "sales",
        ]
        assert all(section["status"] == "draft" and section["revision"] == 1 for section in quote["sections"])
        assert {
            section["department"] for section in quote["sections"] if section["is_required"]
        } == {"sales", "engineering", "assembly"}

        quote_id = quote["id"]
        assert client.get(f"/api/internal-quotes/{quote_id}").status_code == 200
        assert client.get(f"/api/internal-quotes/{quote_id}").status_code == 200
        timeline = client.get(f"/api/internal-quotes/{quote_id}/timeline")
        assert timeline.status_code == 200
        assert len(timeline.json()["view_records"]) == 1
        assert timeline.json()["business_events"][0]["action"] == "create"

        listed = client.get("/api/internal-quotes?factory_id=huaxing&keyword=TEST-001")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [quote_id]
        assert listed.json()[0]["sections"] == []


def test_quote_header_can_only_change_before_section_work_starts(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_header_editor", "sales_customer_owner", "sales-business")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="HEADER-EDIT"),
        )
        assert created.status_code == 201, created.text
        quote = created.json()

        updated = client.patch(
            f"/api/internal-quotes/{quote['id']}",
            json={"revision": quote["header_revision"], "product_name": "填写前修正产品名"},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["product_name"] == "填写前修正产品名"
        assert updated.json()["header_revision"] == quote["header_revision"] + 1

        saved = client.put(
            f"/api/internal-quotes/{quote['id']}/sections/sales",
            json={"revision": 1, "payload": {"currency": "HKD", "confirmed": True}},
        )
        assert saved.status_code == 200, saved.text
        blocked = client.patch(
            f"/api/internal-quotes/{quote['id']}",
            json={"revision": updated.json()["header_revision"], "qty": 2000},
        )
        assert blocked.status_code == 409
        assert "协作填写前" in blocked.json()["detail"]


def test_quote_delete_allows_creator_or_local_sales_supervisor_and_protects_released_records(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_delete_creator", "sales_customer_owner", "sales-business")
        creator_quote = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="DELETE-CREATOR"),
        )
        assert creator_quote.status_code == 201, creator_quote.text
        creator_quote_id = creator_quote.json()["id"]

        stale = client.delete(
            f"/api/internal-quotes/{creator_quote_id}",
            params={"revision": 2},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["current_revision"] == 1

        forbidden_quote = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="DELETE-SUPERVISOR"),
        )
        assert forbidden_quote.status_code == 201, forbidden_quote.text
        forbidden_quote_id = forbidden_quote.json()["id"]

        logout(client)
        login(client, "iq_delete_other_owner", "sales_customer_owner", "sales-business")
        forbidden = client.delete(
            f"/api/internal-quotes/{forbidden_quote_id}",
            params={"revision": 1},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["detail"] == "仅建单人或本厂区业务主管可删除内部报价"

        logout(client)
        login(client, "iq_delete_supervisor", "sales_customer_supervisor", "sales-business")
        supervisor_deleted = client.delete(
            f"/api/internal-quotes/{forbidden_quote_id}",
            params={"revision": 1},
        )
        assert supervisor_deleted.status_code == 204, supervisor_deleted.text
        assert client.get(f"/api/internal-quotes/{forbidden_quote_id}").status_code == 404

        logout(client)
        login(client, "iq_delete_creator", "sales_customer_owner", "sales-business")
        creator_deleted = client.delete(
            f"/api/internal-quotes/{creator_quote_id}",
            params={"revision": 1},
        )
        assert creator_deleted.status_code == 204, creator_deleted.text

        protected_quote = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="DELETE-PROTECTED"),
        )
        assert protected_quote.status_code == 201, protected_quote.text
        protected_quote_id = protected_quote.json()["id"]
        db_module = importlib.import_module("app.db")
        quote_models = importlib.import_module("app.models.internal_quote")
        auth_models = importlib.import_module("app.models.auth")
        with db_module.SessionLocal() as db:
            record = db.get(quote_models.InternalQuote, protected_quote_id)
            record.status = "released"
            record.final_release_status = "approved"
            db.commit()

        protected = client.delete(
            f"/api/internal-quotes/{protected_quote_id}",
            params={"revision": 1},
        )
        assert protected.status_code == 409
        assert "请使用归档保留审计记录" in protected.json()["detail"]

        with db_module.SessionLocal() as db:
            assert db.get(quote_models.InternalQuote, creator_quote_id) is None
            assert db.query(quote_models.InternalQuoteSection).filter_by(quote_id=creator_quote_id).count() == 0
            deletion_audits = db.query(auth_models.AuthAuditLog).filter_by(
                action="internal_quote_deleted"
            ).all()
            assert len(deletion_audits) == 2
            assert any("DELETE-CREATOR" in item.detail for item in deletion_audits)
            assert any("DELETE-SUPERVISOR" in item.detail for item in deletion_audits)


def test_justplay_series_persists_each_products_components_and_keeps_updates_independent(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_jp_series", "sales_customer_owner", "sales-business", "huakang-b")
        request = create_payload(suffix="JP-SERIES-COMPONENTS")
        definitions = [["主体", "镜子", "梳子"], ["主体", "发夹"], ["主体"]]
        request.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                       customer="JustPlay", quote_type="series", products=[
                           {"product_name": f"款式 {index + 1}", "qty": 1000 * (index + 1), "pricing_components": names}
                           for index, names in enumerate(definitions)
                       ])
        created = client.post("/api/internal-quotes", json=request)
        assert created.status_code == 201, created.text
        root_id = created.json()["id"]
        products = client.get(f"/api/internal-quotes/{root_id}/batch-products").json()
        assert len(products) == 3
        for index, product in enumerate(products):
            quote_id = product["quote_id"]
            detail = client.get(f"/api/internal-quotes/{quote_id}").json()
            sales = next(item for item in detail["sections"] if item["department"] == "sales")
            assert [item["name"] for item in sales["payload"]["pricing_components"]] == definitions[index]
            assert sales["payload"]["pricing_mode"] == "component"
            saved = client.put(f"/api/internal-quotes/{quote_id}/sections/sales", json={
                "revision": sales["revision"],
                "payload": {**sales["payload"], "testing_fee_enabled": False, "freight_calc": {"enabled": False}},
            })
            assert saved.status_code == 200, saved.text
            summary = client.get(f"/api/internal-quotes/{quote_id}/summary").json()
            assert [row["name"] for row in summary["rr2_cost_summary"]["shipping_pricing"]["pricing_groups"]] == definitions[index]
        second_id = products[1]["quote_id"]
        second = client.get(f"/api/internal-quotes/{second_id}").json()
        sales = next(item for item in second["sections"] if item["department"] == "sales")
        sales["payload"]["pricing_components"][1]["name"] = "B款专用发夹"
        changed = client.put(f"/api/internal-quotes/{second_id}/sections/sales", json={"revision": sales["revision"], "payload": sales["payload"]})
        assert changed.status_code == 200, changed.text
        for index in (0, 2):
            detail = client.get(f"/api/internal-quotes/{products[index]['quote_id']}").json()
            sales = next(item for item in detail["sections"] if item["department"] == "sales")
            assert [item["name"] for item in sales["payload"]["pricing_components"]] == definitions[index]


def test_justplay_append_and_component_pricing_survive_both_save_paths(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "jp_component_owner", "sales_customer_owner", "sales-business", "huakang-b")
        request = create_payload(suffix="JP-APPEND")
        request.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                       customer="Just Play", workflow_mode="direct_output", qty=26008, pricing_components=["主体", "配件1"])
        created = client.post("/api/internal-quotes", json=request)
        assert created.status_code == 201, created.text
        base = "/api/internal-quotes/" + created.json()["id"]

        def sales():
            return next(s for s in client.get(base).json()["sections"] if s["department"] == "sales")

        def save(section, rows):
            return client.put(base + "/sections/sales", json={
                "revision": section["revision"], "payload": {**section["payload"], "pricing_components": rows}})

        initial = sales()
        original = initial["payload"]["pricing_components"]
        extra = {"id": "component-03", "name": "配件2"}
        for invalid in [{"name": " 配件1 "}, {"name": " "}, {"name": "长" * 65}, {"id": "component-02"},
                        {"id": "sales-packaging"}]:
            assert save(initial, [*original, {**extra, **invalid}]).status_code == 400
        assert save(initial, [*reversed(original), extra]).status_code == 409
        assert save(initial, [*original, *[{"id": f"component-{i:02}", "name": f"件{i}"} for i in range(3, 52)]]).status_code == 400
        assert sales()["revision"] == initial["revision"]
        added = save(initial, [*original, extra])
        assert added.status_code == 200, added.text
        assert save(initial, [*original, extra]).status_code == 409
        section = sales()
        assert section["payload"] == {**initial["payload"], "pricing_components": [*original, extra]}
        rows = [{**row, "markup_x": value} for row, value in zip([*original, extra], [1.16, 1.16, 1.06])]
        section["payload"]["shipping"] = {
            "markup_x": 1.16, "packaging_markup_x": 1.16, "selected_markup_moq": 10000,
            "markup_tiers": [{"moq": moq, "markup_x": 1.16 if moq == 10000 else 1.20} for moq in (3000, 5000, 10000)],
        }
        sidebar = save(section, rows)
        assert sidebar.status_code == 200, sidebar.text
        saved = sales()
        updated = client.put(base + "/sections/save-all", json={"sections": [{
            "section_code": "sales", "revision": saved["revision"], "payload": saved["payload"]}]})
        assert updated.status_code == 200, updated.text
        assert sales()["payload"]["pricing_components"] == rows
        pricing = client.get(base + "/summary").json()["rr2_cost_summary"]["shipping_pricing"]
        assert [float(row["markup"]) for row in pricing["pricing_groups"]] == [1.16, 1.16, 1.06]
        assert float(pricing["global_pricing"]["markup"]) == float(pricing["markup"]) == 1.16
        assert [float(row["markup"]) for row in pricing["markup_tiers"]] == [1.20, 1.20, 1.16]
        latest = sales()
        logout(client)
        login(client, "jp_component_other", "sales_customer_owner", "sales-business", "huaxing")
        assert save(latest, [*rows, {"id": "component-04", "name": "配件3"}]).status_code == 403


def test_justplay_rejects_lost_or_replaced_components_in_preview_and_both_saves(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "jp-stable", "sales_customer_owner", "sales-business", "huakang-b")
        request = create_payload(suffix="JP-STABLE")
        request.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", customer="Just Play",
                       workflow_mode="direct_output", pricing_components=["主体", "配件"])
        quote = client.post("/api/internal-quotes", json=request).json()
        path = "/api/internal-quotes/" + quote["id"]
        initial = next(s for s in quote["sections"] if s["department"] == "sales")
        main, part = initial["payload"]["pricing_components"]
        main["markup_x"], part["markup_x"] = 1.2, 1.16
        payload = initial["payload"]
        payload["shipping"] = {"packaging_markup_x": 1.15}
        saved = client.put(path + "/sections/sales", json={"revision": initial["revision"], "payload": payload})
        assert saved.status_code == 200, saved.text
        revision = saved.json()["revision"]
        before = client.get(path).json()
        for changed in [
            {}, {**payload, "pricing_mode": "standard"}, {**payload, "pricing_components": None},
            {**payload, "pricing_components": [main]}, {**payload, "pricing_components": [main, main]},
            {**payload, "pricing_components": [part, main]}, {**payload, "shipping": {}},
            *[{**payload, "pricing_components": [main, {**part, **patch}]} for patch in (
                {"id": "component-05"}, {"name": " 主体 "}, {"name": " "}, {"name": "长" * 65},
                {"markup_x": None}, {"markup_x": "NaN"}, {"markup_x": -1}, {"markup_x": 10},
            )],
        ]:
            draft = {"revision": revision, "payload": changed}
            row = {"section_code": "sales", **draft}
            preview = client.post(path + "/cost-preview", json={"drafts": [row]})
            assert preview.status_code in {400, 409}, preview.text
            assert client.put(path + "/sections/sales", json=draft).status_code == preview.status_code
            assert client.put(path + "/sections/save-all", json={"sections": [row]}).status_code == preview.status_code
        # Engineering is applied before Sales. Losing the accessory must roll both back.
        engineering = next(s for s in before["sections"] if s["department"] == "engineering")
        failed = client.put(path + "/sections/save-all", json={"sections": [
            {"section_code": "engineering", "revision": engineering["revision"], "payload": {"materials": [
                {"item": "配件五金", "category": "hardware", "quantity": 1, "unit_price_hkd": 98,
                 "pricing_component_id": part["id"]},
            ]}},
            {"section_code": "sales", "revision": revision, "payload": {**payload, "pricing_components": [main]}},
        ]})
        assert failed.status_code == 409 and "原报价分项" in failed.json()["detail"]
        after = client.get(path).json()
        assert after["header_revision"] == before["header_revision"]
        assert after["sections"] == before["sections"]
        assert next(s for s in after["sections"] if s["department"] == "sales")["payload"] == payload


def test_justplay_packaging_parameters_round_trip_and_preview_without_saving(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_jp_packaging", "sales_customer_owner", "sales-business", "huakang-b")
        request = create_payload(suffix="JP-PACKAGING")
        request.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                       customer="JustPlay", pricing_components=["主体"])
        created = client.post("/api/internal-quotes", json=request)
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]
        sales = next(item for item in created.json()["sections"] if item["department"] == "sales")
        parameters = {"adhesive_extra_hkd": 0, "cartons_per_pallet": 40, "paper_pallet_extra_hkd": .07,
                      "pallet_length_mm": 1300, "pallet_width_mm": 1200, "pallet_height_mm": 1400}
        payload = {
            **sales["payload"],
            "justplay_packaging": parameters,
            "color_box_size_in": {"length": 23, "width": 10, "height": 14.5},
            "testing_fee_enabled": False,
            "freight_calc": {"enabled": False},
            "cartons": [{"item": "主纸箱", "length_in": 23.75, "width_in": 10.75, "height_in": 15.5, "qty_per_carton": 2}],
            "shipping": {"markup_x": 1.15, "packaging_markup_x": 1.25, "misc_ratio": .03},
        }
        saved = client.put(f"/api/internal-quotes/{quote_id}/sections/sales",
                           json={"revision": sales["revision"], "payload": payload})
        assert saved.status_code == 200, saved.text
        assert saved.json()["payload"]["justplay_packaging"] == parameters
        assert saved.json()["calculation"]["totals"]["packaging_material_hkd"] == "0.5834"
        revision = saved.json()["revision"]
        preview = client.post(f"/api/internal-quotes/{quote_id}/sections/sales/preview", json={
            "revision": revision,
            "payload": {**payload, "justplay_packaging": {**parameters, "adhesive_extra_hkd": .12}},
        })
        assert preview.status_code == 200, preview.text
        assert preview.json()["calculation"]["totals"]["packaging_material_hkd"] == "0.6834"
        resized = client.post(f"/api/internal-quotes/{quote_id}/cost-preview", json={"drafts": [{
            "section_code": "sales", "revision": revision,
            "payload": {**payload, "justplay_packaging": {**parameters, "pallet_length_mm": 650}},
        }]})
        assert resized.status_code == 200, resized.text
        resized_pallet = next(r for r in resized.json()["calculations"]["sales"]["line_breakdown"] if r.get("formula_code") == "paper_pallet")
        assert resized_pallet["cartons_per_pallet"] == "12.0000"
        assert resized_pallet["amount_hkd"] == "0.8917"
        carton_preview = client.post(f"/api/internal-quotes/{quote_id}/sections/sales/preview", json={
            "revision": revision,
            "payload": {**payload, "color_box_size_in": {"length": 17.25, "width": 11.25, "height": 9},
                        "cartons": [{**payload["cartons"][0], "length_in": 99, "width_in": 99, "height_in": 99}]},
        })
        assert carton_preview.status_code == 200, carton_preview.text
        assert carton_preview.json()["calculation"]["totals"]["packaging_material_hkd"] == "0.4983"
        assert carton_preview.json()["calculation"]["totals"]["carton_hkd"] == "2.0240"
        detail = client.get(f"/api/internal-quotes/{quote_id}").json()
        reloaded = next(item for item in detail["sections"] if item["department"] == "sales")
        assert reloaded["payload"]["justplay_packaging"] == parameters
        assert reloaded["revision"] == revision
        assert reloaded["calculation"]["totals"]["packaging_material_hkd"] == "0.5834"
        invalid = client.put(f"/api/internal-quotes/{quote_id}/sections/sales", json={
            "revision": revision,
            "payload": {**payload, "color_box_size_in": {"length": 23, "width": 50, "height": 14.5}},
        })
        assert invalid.status_code == 200, invalid.text
        assert invalid.json()["calculation_status"] == "blocked"
        assert any("超出纸托板可装范围" in w["message"] and w["severity"] == "blocking"
                   for w in invalid.json()["calculation"]["warnings"])
        after_invalid = client.get(f"/api/internal-quotes/{quote_id}").json()
        draft = next(item for item in after_invalid["sections"] if item["department"] == "sales")
        assert draft["revision"] == revision + 1
        assert draft["payload"]["color_box_size_in"]["width"] == 50
        assert draft["calculation_status"] == "blocked"
        assert any(b["section_code"] == "sales" for b in after_invalid["readiness"]["blockers"])


def test_justplay_pdq_dimensions_and_counts_persist_and_preview_without_mutating_saved_quote(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_jp_pdq", "sales_customer_owner", "sales-business", "huakang-b")
        request = create_payload(suffix="JP-PDQ")
        request.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                       customer="JustPlay", pricing_components=["主体"])
        created = client.post("/api/internal-quotes", json=request)
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]
        sales = next(item for item in created.json()["sections"] if item["department"] == "sales")
        payload = {**sales["payload"], "testing_fee_enabled": False, "freight_calc": {"enabled": False},
                   "product_size_in": {"length": 8.625, "width": 3.75, "height": 2.25},
                   "justplay_carton": {"dimension_source": "product", "length_count": 2, "width_count": 3, "height_count": 4},
                   "pdq_size_in": {"length": 0, "width": 0, "height": 0}, "pdq_size_unit": "cm",
                   "cartons": [{"item": "主纸箱", "length_in": 99, "width_in": 99, "height_in": 99, "qty_per_carton": 24}]}
        saved = client.put(f"/api/internal-quotes/{quote_id}/sections/sales", json={"revision": sales["revision"], "payload": payload})
        assert saved.status_code == 200, saved.text
        assert saved.json()["calculation"]["totals"]["carton_hkd"] == "0.1687"
        revision = saved.json()["revision"]
        pdq_payload = {**payload, "pdq_size_in": {"length": 10, "width": 5, "height": 4}}
        preview = client.post(f"/api/internal-quotes/{quote_id}/sections/sales/preview", json={"revision": revision, "payload": pdq_payload})
        assert preview.status_code == 200, preview.text
        assert preview.json()["calculation"]["totals"]["carton_hkd"] == "0.0498"
        detail = client.get(f"/api/internal-quotes/{quote_id}").json()
        reloaded = next(item for item in detail["sections"] if item["department"] == "sales")
        assert reloaded["revision"] == revision
        assert reloaded["payload"]["justplay_carton"] == payload["justplay_carton"]
        assert reloaded["payload"]["pdq_size_in"] == payload["pdq_size_in"]
        invalid = client.put(f"/api/internal-quotes/{quote_id}/sections/sales", json={"revision": revision, "payload": {**pdq_payload, "pdq_size_in": {"length": 10}}})
        assert invalid.status_code == 200, invalid.text
        assert invalid.json()["revision"] == revision + 1
        assert invalid.json()["calculation_status"] == "blocked"
        assert any("PDQ" in w["message"] and w["severity"] == "blocking"
                   for w in invalid.json()["calculation"]["warnings"])
        blocked = client.get(f"/api/internal-quotes/{quote_id}").json()
        assert any(b["section_code"] == "sales" for b in blocked["readiness"]["blockers"])
        saved_pdq = client.put(f"/api/internal-quotes/{quote_id}/sections/sales", json={"revision": invalid.json()["revision"], "payload": pdq_payload})
        assert saved_pdq.status_code == 200, saved_pdq.text
        final = client.get(f"/api/internal-quotes/{quote_id}").json()
        final_sales = next(item for item in final["sections"] if item["department"] == "sales")
        assert final_sales["payload"]["pdq_size_in"] == pdq_payload["pdq_size_in"]
        assert final_sales["payload"]["pdq_size_unit"] == "cm"
        assert final_sales["calculation"] == preview.json()["calculation"]


def test_preview_without_summary_permission_only_returns_the_edited_section(monkeypatch):
    with make_client(monkeypatch) as client:
        db_module = importlib.import_module("app.db")
        auth = importlib.import_module("app.models.auth")
        with db_module.SessionLocal() as db:
            permission = db.query(auth.AuthPermission).filter_by(code="internal_quote:summary_read").one()
            db.query(auth.AuthRolePermission).filter_by(role_id="sales_customer_owner", permission_id=permission.id).delete()
            db.commit()
        login(client, "section-only", "sales_customer_owner", "sales-business")
        quote = client.post("/api/internal-quotes", json=create_payload(suffix="SECTION-ONLY")).json()
        base = "/api/internal-quotes/" + quote["id"]
        assert client.get(base + "/summary").status_code == 403
        assert client.get(base).json()["summary_visible"] is False
        draft = {"revision": 1, "payload": {"scenarios": [
            {"capacity_cuft": 100, "carton_cuft": 5, "qty_per_carton": 2, "freight_cost_hkd": 120},
        ], "testing_fee_enabled": True, "testing_fee_total_usd": 25, "testing_fee_moqs": [500]}}
        for path, data in [
            ("/sections/sales/preview", draft),
            ("/cost-preview", {"drafts": [{"section_code": "sales", **draft}]}),
        ]:
            response = client.post(base + path, json=data)
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["summary_visible"] is False and body["pricing_complete"] is False
            assert not body["rr2_cost_summary"] and not body["components_hkd"] and not body["incomplete_sections"]
            assert all(body[key] is None for key in ("saved_factory_price_hkd", "preview_factory_price_hkd",
                                                      "delta_hkd", "authoritative_factory_quote_hkd"))
            calculations = body.get("calculations") or {"sales": body["calculation"]}
            assert list(calculations) == ["sales"]
            sales = calculations["sales"]
            assert sales["totals"]["testing_fee_total_usd"] == "25.0000"
            assert not {"factory_price_hkd", "base_factory_price_hkd", "scenarios",
                        "shipping_floor_hkd", "after_tax_cost_hkd"}.intersection(sales["totals"])
            assert "dependencies" not in sales
            assert all(line["kind"] != "shipping_scenario" for line in sales["line_breakdown"])
        saved = client.put(base + "/sections/sales", json=draft)
        assert saved.status_code == 200, saved.text
        updated = {**draft, "section_code": "sales", "revision": saved.json()["revision"]}
        whole = client.put(base + "/sections/save-all", json={"sections": [updated]})
        assert whole.status_code == 200, whole.text
        detail = client.get(base).json()
        revisions = client.get(base + "/sections/sales/revisions").json()
        for section in [saved.json(), *whole.json()["sections"], *revisions,
                        *whole.json()["quote"]["sections"], *detail["sections"]]:
            totals = section["calculation"].get("totals", {})
            assert "factory_price_hkd" not in totals and "scenarios" not in totals
        logout(client)
        login(client, "summary-owner", "admin", "*", "*")
        authorized = client.get(base).json()
        assert authorized["summary_visible"]
        sales = next(s for s in authorized["sections"] if s["department"] == "sales")
        assert sales["calculation"]["totals"]["scenarios"]


def test_section_live_preview_uses_authoritative_calculator_without_persisting(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_live_preview_engineer", "engineer", "engineering")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(initiator_department="engineering", suffix="LIVE-PREVIEW"),
        )
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]
        saved_payload = {
            "materials": [
                {
                    "item": "五金件",
                    "category": "hardware",
                    "quantity": "2",
                    "unit_price_rmb": "8.4",
                }
            ],
            "molds": [],
            "production_mold_fees": [],
        }
        saved = client.put(
            f"/api/internal-quotes/{quote_id}/sections/engineering",
            json={"revision": 1, "payload": saved_payload},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["revision"] == 2
        assert saved.json()["calculation"]["totals"]["hardware_hkd"] == "20.0000"

        before_summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
        assert before_summary.status_code == 200, before_summary.text
        assert before_summary.json()["factory_price_hkd"] == "20.0000"

        preview_payload = {
            **saved_payload,
            "materials": [{**saved_payload["materials"][0], "loss_rate": "1.02"}],
        }
        preview = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/preview",
            json={"revision": 2, "payload": preview_payload},
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["calculation_status"] == "valid"
        assert preview.json()["saved_factory_price_hkd"] == "20.0000"
        assert preview.json()["preview_factory_price_hkd"] == "20.4000"
        assert preview.json()["delta_hkd"] == "0.4000"
        assert preview.json()["components_hkd"]["hardware_hkd"] == "20.4000"
        assert preview.json()["calculation"]["line_breakdown"][0]["loss_rate"] == "1.0200"

        # A live preview must not create a revision, audit event, or saved amount.
        section = client.get(f"/api/internal-quotes/{quote_id}").json()["sections"]
        engineering = next(item for item in section if item["department"] == "engineering")
        assert engineering["revision"] == 2
        assert engineering["payload"] == saved_payload
        revisions = client.get(
            f"/api/internal-quotes/{quote_id}/sections/engineering/revisions"
        )
        assert [item["revision"] for item in revisions.json()] == [2, 1]
        after_summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
        assert after_summary.json()["factory_price_hkd"] == "20.0000"

        stale = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/preview",
            json={"revision": 1, "payload": preview_payload},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["current_revision"] == 2


def test_sales_markup_selection_and_misc_ratio_survive_save_detail_and_summary_reload(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_sales_pricing_persistence", "sales_customer_owner", "sales-business")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="SALES-PRICING-PERSIST"),
        )
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]
        payload = {
            "paper_price_factor": 2.75,
            "testing_fee_total_usd": 1250,
            "testing_fee_moqs": [5000, 10000],
            "packaging_materials": [],
            "product_size_in": {"length": 0, "width": 0, "height": 0},
            "color_box_size_unit": "inch",
            "color_box_size_in": {"length": 0, "width": 0, "height": 0},
            "cartons": [],
            "freight_calc": {"enabled": False},
            "shipping": {
                "markup_x": 1.25,
                "markup_tiers": [
                    {"moq": 3000, "markup_x": 1.25},
                    {"moq": 5000, "markup_x": 1.20},
                    {"moq": 10000, "markup_x": 1.15},
                ],
                "selected_markup_moq": 3000,
                "misc_ratio": 0.035,
            },
        }

        saved = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": payload, "reason": "保存人工选档和杂项"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["payload"]["shipping"]["misc_ratio"] == 0.035
        assert saved.json()["payload"]["shipping"]["selected_markup_moq"] == 3000
        assert saved.json()["payload"]["testing_fee_total_usd"] == 1250
        assert saved.json()["payload"]["testing_fee_moqs"] == [5000, 10000]
        assert saved.json()["calculation"]["totals"]["testing_fee_moqs"] == ["5000.0000", "10000.0000"]
        assert saved.json()["calculation"]["totals"]["testing_fee_tiers"] == [
            {"moq": "5000.0000", "unit_price_usd": "0.2500"},
            {"moq": "10000.0000", "unit_price_usd": "0.1250"},
        ]
        assert saved.json()["calculation"]["totals"]["testing_fee_unit_usd"] == "0.2500"

        detail = client.get(f"/api/internal-quotes/{quote_id}")
        assert detail.status_code == 200, detail.text
        sales = next(item for item in detail.json()["sections"] if item["department"] == "sales")
        assert sales["payload"]["shipping"]["misc_ratio"] == 0.035
        assert sales["payload"]["shipping"]["selected_markup_moq"] == 3000
        assert sales["payload"]["testing_fee_total_usd"] == 1250
        assert sales["payload"]["testing_fee_moqs"] == [5000, 10000]
        assert sales["calculation"]["totals"]["testing_fee_moqs"] == ["5000.0000", "10000.0000"]
        assert sales["calculation"]["totals"]["testing_fee_unit_usd"] == "0.2500"

        summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
        assert summary.status_code == 200, summary.text
        pricing = summary.json()["rr2_cost_summary"]["shipping_pricing"]
        assert pricing["misc_ratio"] == "0.0350"
        assert pricing["settlement"] == "0.9650"
        assert pricing["active_markup_moq"] == "3000.0000"
        assert pricing["markup"] == "1.2500"
        assert [item["is_active"] for item in pricing["markup_tiers"]] == [True, False, False]


def test_indonesia_freight_only_applies_to_explicit_indonesia_quotes(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_region_specific_freight", "sales_customer_owner", "sales-business")

        multi_region_payload = create_payload(suffix="REGION-FREIGHT")
        multi_region_payload.update({
            "quote_type": "multi_region",
            "products": [
                {"product_name": "地区报价—大陆价", "qty": 5000, "region_code": "mainland"},
                {"product_name": "地区报价—印尼价", "qty": 5000, "region_code": "indonesia"},
            ],
        })
        created = client.post("/api/internal-quotes", json=multi_region_payload)
        assert created.status_code == 201, created.text
        batch_products = client.get(
            f"/api/internal-quotes/{created.json()['id']}/batch-products"
        )
        assert batch_products.status_code == 200, batch_products.text
        quote_ids_by_region = {
            item["region_code"]: item["quote_id"]
            for item in batch_products.json()
        }

        unspecified_payload = create_payload(suffix="REGION-FREIGHT-LEGACY")
        unspecified = client.post("/api/internal-quotes", json=unspecified_payload)
        assert unspecified.status_code == 201, unspecified.text
        quote_ids_by_region[""] = unspecified.json()["id"]

        sales_payload = {
            "indonesia_freight_hkd": "10",
            "additional_tax_hkd": "2",
            "freight_calc": {"enabled": False},
            "shipping": {"markup_x": "1", "misc_ratio": "0"},
        }
        expectations = {
            "mainland": ("0.0000", "0.0000", "2.0000"),
            "": ("0.0000", "0.0000", "2.0000"),
            "indonesia": ("10.0000", "10.0000", "12.0000"),
        }
        for region_code, quote_id in quote_ids_by_region.items():
            saved = client.put(
                f"/api/internal-quotes/{quote_id}/sections/sales",
                json={"revision": 1, "payload": sales_payload},
            )
            assert saved.status_code == 200, saved.text

            summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
            assert summary.status_code == 200, summary.text
            expected_factory_price, expected_freight, expected_total_cost = expectations[region_code]
            body = summary.json()
            rr2 = body["rr2_cost_summary"]
            assert body["factory_price_hkd"] == expected_factory_price
            assert rr2["indonesia_freight_hkd"] == expected_freight
            assert rr2["shipping_pricing"]["additional_tax_hkd"] == "2.0000"
            t3_rows = {row["key"]: row for row in rr2["t3"]}
            assert t3_rows["total_cost"]["value"] == expected_total_cost
            assert rr2["totals"]["rmb_purchase_cost_hkd"] == expected_total_cost


def test_factory_customers_are_readable_but_only_managed_by_local_sales_or_engineering_supervisor(monkeypatch):
    with make_client(monkeypatch) as client:
        owner_profile = login(
            client,
            "iq_customer_owner",
            "sales_customer_owner",
            "sales-business",
        )
        assert "internal_quote:customer_manage" not in owner_profile["permissions"]
        initial = client.get(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
        )
        assert initial.status_code == 200, initial.text
        assert initial.json() == []
        forbidden = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
            json={"name": "Owner Cannot Add"},
        )
        assert forbidden.status_code == 403

        logout(client)
        supervisor_profile = login(
            client,
            "iq_customer_supervisor",
            "sales_customer_supervisor",
            "sales-business",
        )
        assert "internal_quote:customer_manage" in supervisor_profile["permissions"]
        created = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
            json={"name": "Alpha Client"},
        )
        assert created.status_code == 201, created.text
        customer = created.json()
        assert customer["factory_id"] == "huaxing"
        assert customer["revision"] == 1

        duplicate = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
            json={"name": " alpha   client "},
        )
        assert duplicate.status_code == 409

        cross_factory = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huadeng"},
            json={"name": "Wrong Factory"},
        )
        assert cross_factory.status_code == 403

        stale = client.put(
            f"/api/internal-quotes/customers/{customer['id']}",
            json={"name": "Alpha Renamed", "revision": 2},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["current_revision"] == 1

        updated = client.put(
            f"/api/internal-quotes/customers/{customer['id']}",
            json={"name": "Alpha Renamed", "revision": 1},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["name"] == "Alpha Renamed"
        assert updated.json()["revision"] == 2

        quote_payload = create_payload(suffix="CUSTOMER-HISTORY")
        quote_payload["customer"] = "Alpha Renamed"
        quote = client.post("/api/internal-quotes", json=quote_payload)
        assert quote.status_code == 201, quote.text

        deleted = client.delete(
            f"/api/internal-quotes/customers/{customer['id']}",
            params={"revision": 2},
        )
        assert deleted.status_code == 204, deleted.text
        remaining = client.get(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
        )
        assert remaining.status_code == 200
        assert remaining.json() == []
        historical_quote = client.get(f"/api/internal-quotes/{quote.json()['id']}")
        assert historical_quote.status_code == 200
        assert historical_quote.json()["customer"] == "Alpha Renamed"

        logout(client)
        engineering_profile = login(
            client,
            "iq_customer_engineering_supervisor",
            "position_engineering_supervisor",
            "engineering",
        )
        assert "internal_quote:customer_manage" in engineering_profile["permissions"]
        engineering_created = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huaxing"},
            json={"name": "Engineering Client"},
        )
        assert engineering_created.status_code == 201, engineering_created.text
        engineering_customer = engineering_created.json()

        engineering_cross_factory = client.post(
            "/api/internal-quotes/customers",
            params={"factory_id": "huadeng"},
            json={"name": "Engineering Wrong Factory"},
        )
        assert engineering_cross_factory.status_code == 403

        engineering_updated = client.put(
            f"/api/internal-quotes/customers/{engineering_customer['id']}",
            json={"name": "Engineering Renamed", "revision": 1},
        )
        assert engineering_updated.status_code == 200, engineering_updated.text
        assert engineering_updated.json()["name"] == "Engineering Renamed"

        engineering_deleted = client.delete(
            f"/api/internal-quotes/customers/{engineering_customer['id']}",
            params={"revision": 2},
        )
        assert engineering_deleted.status_code == 204, engineering_deleted.text


def test_pricing_baseline_is_readable_by_sales_owner_and_only_managed_by_sales_supervisor(monkeypatch):
    with make_client(monkeypatch) as client:
        owner_profile = login(client, "iq_baseline_owner", "sales_customer_owner", "sales-business")
        assert "internal_quote:baseline_read" in owner_profile["permissions"]
        assert "internal_quote:baseline_manage" not in owner_profile["permissions"]

        initial = client.get(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
        )
        assert initial.status_code == 200, initial.text
        assert initial.json()["source_type"] == "custom"
        assert initial.json()["revision"] == 1
        assert initial.json()["updated_by_name"] == "系统导入"
        assert len(initial.json()["material_prices"]) == 18
        assert len(initial.json()["machine_prices"]) == 14
        assert initial.json()["material_prices"][0] == {
            "material": "ABS",
            "grade": "750SW",
            "price_hkd_lb": "8.50",
        }
        assert initial.json()["material_prices"][-1] == {
            "material": "PC料",
            "grade": "2605",
            "price_hkd_lb": "12.50",
        }
        assert initial.json()["machine_prices"][0] == {
            "machine_range": "4A-6A",
            "machine": "80T",
            "shift_price_hkd": "940",
        }
        assert initial.json()["machine_prices"][-1] == {
            "machine_range": "105A",
            "machine": "800T",
            "shift_price_hkd": "4500",
        }
        assert initial.json()["freight_routes"] == DEFAULT_FREIGHT_ROUTES

        forbidden = client.put(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
            json={
                "revision": 1,
                "workshop_name": "华兴",
                "material_prices": [{"material": "ABS", "grade": "750SW", "price_hkd_lb": "9.25"}],
                "machine_prices": [{"machine_range": "4A-6A", "machine": "80T", "shift_price_hkd": "999"}],
                "freight_routes": DEFAULT_FREIGHT_ROUTES,
            },
        )
        assert forbidden.status_code == 403

        logout(client)
        supervisor_profile = login(
            client,
            "iq_baseline_supervisor",
            "sales_customer_supervisor",
            "sales-business",
        )
        assert "internal_quote:baseline_read" in supervisor_profile["permissions"]
        assert "internal_quote:baseline_manage" in supervisor_profile["permissions"]

        saved = client.put(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
            json={
                "revision": 1,
                "workshop_name": "华兴",
                "material_prices": [{"material": "ABS", "grade": "750SW", "price_hkd_lb": "9.25"}],
                "machine_prices": [{"machine_range": "4A-6A", "machine": "80T", "shift_price_hkd": "999"}],
                "freight_routes": [
                    {**DEFAULT_FREIGHT_ROUTES[0], "route_name": "香港 40 柜", "freight_hkd": "8200", "lifting_hkd": "1300"},
                    *DEFAULT_FREIGHT_ROUTES[2:],
                    {"route_key": "hk8t", "route_name": "HK 8 吨车", "capacity_key": "8 吨车容量", "freight_hkd": "6500", "lifting_hkd": "1100"},
                ],
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["source_type"] == "custom"
        assert saved.json()["revision"] == 2
        assert saved.json()["updated_by_name"] == "iq_baseline_supervisor"
        saved_routes = saved.json()["freight_routes"]
        assert len(saved_routes) == 8
        assert saved_routes[0] == {
            "route_key": "hk40",
            "route_name": "香港 40 柜",
            "capacity_key": "cap_40",
            "freight_hkd": "8200",
            "lifting_hkd": "1300",
        }
        assert all(row["route_key"] != "hk20" for row in saved_routes)
        assert saved_routes[-1] == {
            "route_key": "hk8t",
            "route_name": "HK 8 吨车",
            "capacity_key": "8 吨车容量",
            "freight_hkd": "6500",
            "lifting_hkd": "1100",
        }

        db_module = importlib.import_module("app.db")
        baseline_service = importlib.import_module("app.services.internal_quote_baseline")
        with db_module.SessionLocal() as db:
            baseline_service.seed_internal_quote_pricing_baseline_defaults(db)
        preserved = client.get(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
        )
        assert preserved.status_code == 200, preserved.text
        assert preserved.json()["revision"] == 2
        assert preserved.json()["updated_by_name"] == "iq_baseline_supervisor"
        assert preserved.json()["material_prices"][0]["price_hkd_lb"] == "9.25"
        assert preserved.json()["freight_routes"] == saved_routes

        stale = client.put(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
            json={
                "revision": 1,
                "workshop_name": "华兴",
                "material_prices": [{"material": "ABS", "grade": "750SW", "price_hkd_lb": "10"}],
                "machine_prices": [{"machine_range": "4A-6A", "machine": "80T", "shift_price_hkd": "1000"}],
            },
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["current_revision"] == 2

        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="BASELINE-SNAPSHOT"),
        )
        assert created.status_code == 201, created.text
        snapshot = client.get(
            f"/api/internal-quotes/{created.json()['id']}/reference-snapshot"
        )
        assert snapshot.status_code == 200, snapshot.text
        assert snapshot.json()["snapshot"]["pricing_baseline_revision"] == 2
        assert snapshot.json()["snapshot"]["material_prices"]["ABS|750SW"] == "9.25"
        assert snapshot.json()["snapshot"]["machine_prices"][0]["shift_price_hkd"] == "999"
        assert snapshot.json()["snapshot"]["freight"]["routes"] == saved_routes

        logout(client)
        engineering_profile = login(
            client,
            "iq_baseline_engineering",
            "engineering_supervisor",
            "engineering",
        )
        assert "internal_quote:reference_manage" in engineering_profile["permissions"]
        denied_engineering = client.get(
            "/api/internal-quotes/pricing-baseline",
            params={"factory_id": "huaxing", "workshop_code": "huaxing-workshop"},
        )
        assert denied_engineering.status_code == 403


def test_pricing_baseline_freight_round_trip_zero_costs_and_invalid_rows(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_freight_round_trip", "sales_customer_supervisor", "sales-business")
        url = "/api/internal-quotes/pricing-baseline"
        params = {"factory_id": "huaxing", "workshop_code": "huaxing-workshop"}
        initial = client.get(url, params=params)
        assert initial.status_code == 200, initial.text
        baseline = initial.json()
        routes = [
            {**row, "freight_hkd": "4620.5", "lifting_hkd": "0"}
            for row in baseline["freight_routes"]
        ]
        routes.append({
            "route_key": "custom_zero", "route_name": "自提", "capacity_key": "自提车容量",
            "freight_hkd": "0", "lifting_hkd": "0",
        })
        payload = {
            "revision": baseline["revision"], "workshop_name": baseline["workshop_name"],
            "material_prices": baseline["material_prices"], "machine_prices": baseline["machine_prices"],
            "freight_routes": routes,
        }
        saved = client.put(url, params=params, json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()["freight_routes"] == routes
        assert saved.json()["revision"] == baseline["revision"] + 1
        reread = client.get(url, params=params)
        assert reread.status_code == 200, reread.text
        assert reread.json()["freight_routes"] == routes

        payload["revision"] = saved.json()["revision"]
        for field, value in [("freight_hkd", ""), ("lifting_hkd", ""), ("freight_hkd", "-1")]:
            invalid_routes = [*routes[:-1], {**routes[-1], field: value}]
            rejected = client.put(url, params=params, json={**payload, "freight_routes": invalid_routes})
            assert rejected.status_code == 422, rejected.text
        preserved = client.get(url, params=params)
        assert preserved.status_code == 200, preserved.text
        assert preserved.json()["revision"] == saved.json()["revision"]
        assert preserved.json()["freight_routes"] == routes


def test_create_validates_mandatory_sections_and_can_select_optional_departments(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_optional_create", "sales_customer_owner", "sales-business")
        missing_assembly = client.post(
            "/api/internal-quotes",
            json=create_payload(
                suffix="MISSING-ASSEMBLY",
                participating_sections=["sales", "engineering", "electronic"],
            ),
        )
        assert missing_assembly.status_code == 422

        created = client.post(
            "/api/internal-quotes",
            json=create_payload(
                suffix="OPTIONAL",
                participating_sections=["sales", "engineering", "electronic", "assembly"],
            ),
        )
        assert created.status_code == 201, created.text
        required = {
            section["department"] for section in created.json()["sections"] if section["is_required"]
        }
        assert required == {"sales", "engineering", "electronic", "assembly"}


def test_series_creates_each_products_sections_and_routes_its_tasks(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_series_sections", "admin", "*", "*")
        payload = create_payload(suffix="SERIES-DEPTS")
        baseline = ["molding", "sales", "assembly"]
        secondary = ["painting", "sales", "assembly"]
        payload.update(quote_type="series", products=[
            {"product_name": "A款", "qty": 100, "participating_sections": baseline},
            {"product_name": "B款", "qty": 200, "participating_sections": ["painting", "sales"]},
            {"product_name": "C款", "qty": 300},
        ])
        url = "/api/internal-quotes"
        assert client.post(url, json=payload).status_code == 422
        payload["products"][1]["participating_sections"] = secondary
        created = client.post(url, json=payload)
        assert created.status_code == 201, created.text
        batch = client.get(f"{url}/{created.json()['id']}/batch-products").json()
        assert created.json()["created_product_ids"] == [item["quote_id"] for item in batch]
        notifications = client.get("/api/system/notifications").json()
        for product, departments in zip(batch, [baseline, secondary, baseline], strict=True):
            quote_id = product["quote_id"]
            detail = client.get(f"{url}/{quote_id}").json()
            assert {s["department"] for s in detail["sections"] if s["is_required"]} == set(departments)
            tasks = [n["payload"] for n in notifications
                     if n["payload"].get("event") == "quote_created" and n["payload"].get("quote_id") == quote_id]
            assert {task["department"] for task in tasks} == set(departments)
            for task in tasks:
                assert task["route"].endswith(f"{quote_id}/collaboration?factory=huaxing&section={task['department']}")
        rejected = client.put(f"{url}/{batch[1]['quote_id']}/sections/molding", json={"revision": 1, "payload": {}})
        assert rejected.status_code == 409


def test_business_or_engineering_can_add_optional_participation_later(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_participation_admin", "admin", "*", "*")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="ADD-PARTICIPATION"),
        )
        assert created.status_code == 201, created.text
        quote = created.json()

        inactive_save = client.put(
            f"/api/internal-quotes/{quote['id']}/sections/electronic",
            json={"revision": 1, "payload": {"items": []}},
        )
        assert inactive_save.status_code == 409
        assert "未参与" in inactive_save.json()["detail"]

        added = client.post(
            f"/api/internal-quotes/{quote['id']}/participation",
            json={"revision": 1, "add_sections": ["electronic"]},
        )
        assert added.status_code == 200, added.text
        result = added.json()
        assert result["header_revision"] == 2
        electronic = next(
            section for section in result["sections"] if section["department"] == "electronic"
        )
        assert electronic["is_required"] is True
        assert electronic["status"] == "draft"
        assert electronic["revision"] == 2

        stale = client.post(
            f"/api/internal-quotes/{quote['id']}/participation",
            json={"revision": 1, "add_sections": ["painting"]},
        )
        assert stale.status_code == 409

        summary = client.get(f"/api/internal-quotes/{quote['id']}/summary")
        assert summary.status_code == 200
        assert summary.json()["required_sections"] == 4
        assert len(summary.json()["sections"]) == 4

        timeline = client.get(f"/api/internal-quotes/{quote['id']}/timeline")
        assert any(
            event["action"] == "participation_added"
            for event in timeline.json()["business_events"]
        )

        logout(client)
        engineering_profile = login(
            client,
            "iq_participation_engineering",
            "engineering_supervisor",
            "engineering",
        )
        assert "internal_quote:create" in engineering_profile["permissions"]
        removed = client.post(
            f"/api/internal-quotes/{quote['id']}/participation/remove",
            json={"revision": 2, "remove_sections": ["electronic"]},
        )
        assert removed.status_code == 200, removed.text
        removed_result = removed.json()
        assert removed_result["header_revision"] == 3
        electronic = next(
            section
            for section in removed_result["sections"]
            if section["department"] == "electronic"
        )
        assert electronic["is_required"] is False
        assert electronic["status"] == "draft"
        assert electronic["payload"] == {}
        assert electronic["calculation"] == {}
        assert electronic["revision"] == 3

        mandatory = client.post(
            f"/api/internal-quotes/{quote['id']}/participation/remove",
            json={"revision": 3, "remove_sections": ["sales"]},
        )
        assert mandatory.status_code == 422
        assert any(
            "不能移除" in item["msg"]
            for item in mandatory.json()["detail"]
        )

        removed_summary = client.get(f"/api/internal-quotes/{quote['id']}/summary")
        assert removed_summary.status_code == 200
        assert removed_summary.json()["required_sections"] == 3
        assert all(
            section["section_code"] != "electronic"
            for section in removed_summary.json()["sections"]
        )

        removed_timeline = client.get(f"/api/internal-quotes/{quote['id']}/timeline")
        assert any(
            event["action"] == "participation_removed"
            and "electronic" in event["detail"]
            for event in removed_timeline.json()["business_events"]
        )

        readded = client.post(
            f"/api/internal-quotes/{quote['id']}/participation",
            json={"revision": 3, "add_sections": ["electronic"]},
        )
        assert readded.status_code == 200, readded.text
        readded_electronic = next(
            section
            for section in readded.json()["sections"]
            if section["department"] == "electronic"
        )
        assert readded_electronic["is_required"] is True
        assert readded_electronic["revision"] == 4

        logout(client)
        login(client, "iq_participation_molding", "molding_clerk", "molding")
        forbidden = client.post(
            f"/api/internal-quotes/{quote['id']}/participation/remove",
            json={"revision": 4, "remove_sections": ["electronic"]},
        )
        assert forbidden.status_code == 403

        logout(client)
        sales_profile = login(
            client,
            "iq_participation_sales",
            "sales_customer_supervisor",
            "sales-business",
        )
        assert "internal_quote:create" in sales_profile["permissions"]
        removed_by_sales = client.post(
            f"/api/internal-quotes/{quote['id']}/participation/remove",
            json={"revision": 4, "remove_sections": ["electronic"]},
        )
        assert removed_by_sales.status_code == 200, removed_by_sales.text
        assert next(
            section
            for section in removed_by_sales.json()["sections"]
            if section["department"] == "electronic"
        )["is_required"] is False


def test_sales_section_state_machine_blocks_stale_revision_and_self_review(monkeypatch):
    with make_client(monkeypatch) as client:
        ensure_user("iq_sales_reviewer", "sales_customer_supervisor", "sales-business")
        login(client, "iq_sales_self", "sales_customer_supervisor", "sales-business")
        payload = create_payload(suffix="FLOW")
        payload.update(
            {
                "business_owner_id": "user-iq_sales_reviewer",
                "business_owner_name": "iq_sales_reviewer",
            }
        )
        created = client.post("/api/internal-quotes", json=payload).json()
        quote_id = created["id"]
        created_notification = next(
            item
            for item in client.get("/api/system/notifications").json()
            if item["payload"].get("quote_id") == quote_id
            and item["payload"].get("event") == "quote_created"
            and item["payload"].get("department") == "sales"
        )
        assert created_notification["payload"]["route"] == (
            f"/modules/sales-business/internal-quote-desk/{quote_id}/collaboration"
            "?factory=huaxing&section=sales"
        )
        direct_handle = client.patch(
            f"/api/system/notifications/{created_notification['id']}",
            json={"status": "handled"},
        )
        assert direct_handle.status_code == 409
        assert "对应业务" in direct_handle.json()["detail"]

        saved = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": {"currency": "HKD", "confirmed": True}},
        )
        assert saved.status_code == 200
        assert saved.json()["revision"] == 2

        stale = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": {"confirmed": False}},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["current_revision"] == 2

        submitted = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/submit",
            json={"revision": 2},
        )
        assert submitted.status_code == 200
        assert submitted.json()["status"] == "pending_review"
        assert submitted.json()["revision"] == 3
        notifications_after_submit = client.get("/api/system/notifications").json()
        assert next(
            item for item in notifications_after_submit if item["id"] == created_notification["id"]
        )["status"] == "handled"

        self_review = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/review",
            json={"revision": 3, "decision": "approve", "reason": ""},
        )
        assert self_review.status_code == 403

        logout(client)
        login(client, "iq_sales_other_reviewer", "sales_customer_supervisor", "sales-business")
        non_selected_review = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/review",
            json={"revision": 3, "decision": "approve", "reason": "非指定审核人"},
        )
        assert non_selected_review.status_code == 403
        assert "指定的业务审核负责人" in non_selected_review.json()["detail"]

        logout(client)
        login(client, "iq_sales_reviewer", "sales_customer_supervisor", "sales-business")
        review_notification = next(
            item
            for item in client.get("/api/system/notifications").json()
            if item["payload"].get("quote_id") == quote_id
            and item["payload"].get("event") == "section_submitted"
            and item["payload"].get("department") == "sales"
        )
        assert review_notification["payload"]["route"] == (
            f"/modules/sales-business/internal-quote-desk/{quote_id}/collaboration"
            "?factory=huaxing&section=sales"
        )
        assert review_notification["status"] == "unread"
        approved = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/review",
            json={"revision": 3, "decision": "approve", "reason": "复核通过"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"
        assert approved.json()["revision"] == 4
        notifications_after_review = client.get("/api/system/notifications").json()
        assert next(
            item for item in notifications_after_review if item["id"] == review_notification["id"]
        )["status"] == "handled"

        revisions = client.get(f"/api/internal-quotes/{quote_id}/sections/sales/revisions")
        assert revisions.status_code == 200
        assert [item["revision"] for item in revisions.json()] == [4, 3, 2, 1]

        summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
        assert summary.status_code == 200
        assert summary.json()["completed_sections"] == 1
        assert summary.json()["calculation_phase"] == "calculated"


def test_business_supervisor_can_self_review_an_owned_self_created_quote(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        profile = login(
            client,
            "iq_supervisor_self_review",
            "position_sales_supervisor",
            "sales-business",
        )
        assert "internal_quote:self_review" in profile["permissions"]
        payload = create_payload(suffix="SUPERVISOR-SELF")
        payload.update(
            {
                "business_owner_id": "user-iq_supervisor_self_review",
                "business_owner_name": "iq_supervisor_self_review",
            }
        )
        created = client.post("/api/internal-quotes", json=payload)
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]

        saved = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": {"currency": "HKD", "confirmed": True}},
        )
        assert saved.status_code == 200, saved.text
        submitted = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/submit",
            json={"revision": saved.json()["revision"]},
        )
        assert submitted.status_code == 200, submitted.text

        approved = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/review",
            json={
                "revision": submitted.json()["revision"],
                "decision": "approve",
                "reason": "业务主管本人报价自审",
            },
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert approved.json()["reviewed_by"] == "iq_supervisor_self_review"


def test_personal_self_review_permission_is_limited_to_own_created_quotes(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        username = "iq_independent_sales_self_review"
        ensure_user(username, "position_sales_business", "sales-business")
        grant_user_permission(
            username,
            "internal_quote:self_review",
            "sales-business",
        )
        profile = login(
            client,
            username,
            "position_sales_business",
            "sales-business",
        )
        assert "internal_quote:self_review" in profile["permissions"]

        owner_options = client.get(
            "/api/internal-quotes/business-owners?factory_id=huaxing"
        )
        assert owner_options.status_code == 200, owner_options.text
        assert f"user-{username}" in {item["id"] for item in owner_options.json()}

        def create_and_submit(suffix: str) -> tuple[str, int]:
            payload = create_payload(suffix=suffix)
            payload.update(
                {
                    "business_owner_id": f"user-{username}",
                    "business_owner_name": username,
                }
            )
            created = client.post("/api/internal-quotes", json=payload)
            assert created.status_code == 201, created.text
            quote_id = created.json()["id"]
            saved = client.put(
                f"/api/internal-quotes/{quote_id}/sections/sales",
                json={"revision": 1, "payload": {"currency": "HKD", "confirmed": True}},
            )
            assert saved.status_code == 200, saved.text
            submitted = client.post(
                f"/api/internal-quotes/{quote_id}/sections/sales/submit",
                json={"revision": saved.json()["revision"]},
            )
            assert submitted.status_code == 200, submitted.text
            return quote_id, submitted.json()["revision"]

        owned_quote_id, owned_revision = create_and_submit("PERSONAL-SELF")
        approved = client.post(
            f"/api/internal-quotes/{owned_quote_id}/sections/sales/review",
            json={
                "revision": owned_revision,
                "decision": "approve",
                "reason": "个人授权自审",
            },
        )
        assert approved.status_code == 200, approved.text

        foreign_quote_id, foreign_revision = create_and_submit("PERSONAL-FOREIGN")
        db_module = importlib.import_module("app.db")
        quote_models = importlib.import_module("app.models.internal_quote")
        with db_module.SessionLocal() as db:
            foreign_quote = db.get(quote_models.InternalQuote, foreign_quote_id)
            foreign_quote.created_by = "user-another-creator"
            foreign_quote.created_by_name = "其他建单人"
            db.commit()

        forbidden = client.post(
            f"/api/internal-quotes/{foreign_quote_id}/sections/sales/review",
            json={
                "revision": foreign_revision,
                "decision": "approve",
                "reason": "不应允许审核别人创建的报价",
            },
        )
        assert forbidden.status_code == 403, forbidden.text
        assert "仅适用于本人创建" in forbidden.json()["detail"]


def test_submitter_can_withdraw_before_review_and_duplicate_save_keeps_revision(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_sales_withdraw_owner", "sales_customer_supervisor", "sales-business")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="WITHDRAW"),
        ).json()
        quote_id = created["id"]
        initial_payload = {"currency": "HKD", "confirmed": True}

        saved = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": initial_payload},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["revision"] == 2

        duplicate = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 2, "payload": {"confirmed": True, "currency": "HKD"}},
        )
        assert duplicate.status_code == 200, duplicate.text
        assert duplicate.json()["revision"] == 2
        revisions_after_duplicate = client.get(
            f"/api/internal-quotes/{quote_id}/sections/sales/revisions"
        )
        assert [item["revision"] for item in revisions_after_duplicate.json()] == [2, 1]

        changed_payload = {**initial_payload, "remark": "修改后的内容"}
        changed = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 2, "payload": changed_payload},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["revision"] == 3

        submitted = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/submit",
            json={"revision": 3},
        )
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["status"] == "pending_review"
        assert submitted.json()["revision"] == 4
        assert submitted.json()["submitted_by_id"] == "user-iq_sales_withdraw_owner"

        logout(client)
        login(client, "iq_sales_withdraw_other", "sales_customer_supervisor", "sales-business")
        forbidden = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/withdraw",
            json={"revision": 4},
        )
        assert forbidden.status_code == 403
        assert "仅原提交人" in forbidden.json()["detail"]

        logout(client)
        login(client, "iq_sales_withdraw_owner", "sales_customer_supervisor", "sales-business")
        withdrawn = client.post(
            f"/api/internal-quotes/{quote_id}/sections/sales/withdraw",
            json={"revision": 4},
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "draft"
        assert withdrawn.json()["revision"] == 5
        assert withdrawn.json()["submitted_by_id"] == ""

        duplicate_after_withdraw = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 5, "payload": changed_payload},
        )
        assert duplicate_after_withdraw.status_code == 200, duplicate_after_withdraw.text
        assert duplicate_after_withdraw.json()["revision"] == 5

        timeline = client.get(f"/api/internal-quotes/{quote_id}/timeline")
        assert timeline.status_code == 200
        assert any(event["action"] == "withdraw" for event in timeline.json()["business_events"])


def test_na_reopen_clone_and_cross_department_permissions(monkeypatch):
    with make_client(monkeypatch) as client:
        ensure_user("iq_business_owner_option", "sales_customer_supervisor", "sales-business")
        login(client, "iq_engineer_creator", "engineer", "engineering")
        owner_options = client.get(
            "/api/internal-quotes/business-owners?factory_id=huaxing"
        )
        assert owner_options.status_code == 200, owner_options.text
        assert any(
            item["id"] == "user-iq_business_owner_option"
            and item["display_name"] == "iq_business_owner_option"
            for item in owner_options.json()
        )
        payload = create_payload(initiator_department="engineering", suffix="ENG")
        payload.update(
            {
                "business_owner_id": "user-iq_business_owner_option",
                "business_owner_name": "iq_business_owner_option",
            }
        )
        created_response = client.post(
            "/api/internal-quotes",
            json=payload,
        )
        assert created_response.status_code == 201
        created = created_response.json()
        quote_id = created["id"]

        editable_sales = client.put(
            f"/api/internal-quotes/{quote_id}/sections/sales",
            json={"revision": 1, "payload": {"blocked": True}},
        )
        assert editable_sales.status_code == 200, editable_sales.text
        assert editable_sales.json()["revision"] == 2

        na_missing_reason = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/request-na",
            json={"revision": 1, "reason": ""},
        )
        assert na_missing_reason.status_code == 422

        na_request = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/request-na",
            json={"revision": 1, "reason": "本项目无工程段成本"},
        )
        assert na_request.status_code == 200
        assert na_request.json()["status"] == "na_pending"

        logout(client)
        login(client, "iq_engineering_reviewer", "engineering_supervisor", "engineering")
        na_approved = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/review",
            json={"revision": 2, "decision": "approve", "reason": "确认不适用"},
        )
        assert na_approved.status_code == 403

        logout(client)
        login(client, "iq_business_owner_option", "sales_customer_supervisor", "sales-business")
        na_approved = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/review",
            json={"revision": 2, "decision": "approve", "reason": "确认不适用"},
        )
        assert na_approved.status_code == 200
        assert na_approved.json()["status"] == "not_applicable"

        logout(client)
        login(client, "iq_engineer_creator", "engineer", "engineering")
        reopened = client.post(
            f"/api/internal-quotes/{quote_id}/sections/engineering/reopen",
            json={"revision": 3, "reason": "客户范围变化，恢复核价"},
        )
        assert reopened.status_code == 200
        assert reopened.json()["status"] == "draft"

        clone = client.post(
            f"/api/internal-quotes/{quote_id}/clone",
            json={
                "quote_no": "IQ-TEST-ENG-COPY",
                "version_label": "V2",
                "business_owner_id": "user-iq_business_owner_option",
                "business_owner_name": "iq_business_owner_option",
                "target_date": "2026-08-15",
            },
        )
        assert clone.status_code == 201, clone.text
        cloned = clone.json()
        assert cloned["cloned_from_quote_id"] == quote_id
        assert cloned["initiator_department"] == "engineering"
        assert cloned["target_customer_price"] == "USD 3.50"
        assert all(section["status"] == "draft" and section["revision"] == 1 for section in cloned["sections"])
        assert {
            section["department"] for section in cloned["sections"] if section["is_required"]
        } == {"sales", "engineering", "assembly"}

        wrong_factory = client.get("/api/internal-quotes?factory_id=huadeng")
        assert wrong_factory.status_code == 403


def test_business_owner_options_only_include_users_with_sales_review_permission(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        ensure_user(
            "iq_fixed_sales_owner",
            "position_sales_supervisor",
            "sales-business",
        )
        ensure_user(
            "iq_revoked_fixed_sales_owner",
            "position_sales_supervisor",
            "sales-business",
        )
        ensure_user(
            "iq_sales_owner_without_review",
            "position_sales_business",
            "sales-business",
        )
        db_module = importlib.import_module("app.db")
        auth_models = importlib.import_module("app.models.auth")
        revoked_binding_id = (
            "user-iq_revoked_fixed_sales_owner:position_sales_supervisor:"
            "huaxing:sales-business"
        )
        with db_module.SessionLocal() as db:
            db.add(
                auth_models.AuthRoleBindingMetadata(
                    user_role_id=revoked_binding_id,
                    state="revoked",
                )
            )
            db.commit()
        login(
            client,
            "iq_general_manager_owner_check",
            "position_general_manager",
            "management",
        )

        owner_options = client.get(
            "/api/internal-quotes/business-owners?factory_id=huaxing"
        )
        assert owner_options.status_code == 200, owner_options.text
        owner_ids = {item["id"] for item in owner_options.json()}
        assert "user-iq_fixed_sales_owner" in owner_ids
        assert "user-iq_revoked_fixed_sales_owner" not in owner_ids
        assert "user-iq_sales_owner_without_review" not in owner_ids
        assert "user-iq_general_manager_owner_check" not in owner_ids


@pytest.mark.parametrize("authz_mode", ["legacy", "shadow", "enforce"])
@pytest.mark.parametrize(
    "role_id",
    [
        "position_sales_business",
        "position_sales_supervisor",
        "position_sales_manager",
    ],
)
def test_sales_position_can_read_cross_factory_but_only_operate_home_factory(
    monkeypatch,
    authz_mode,
    role_id,
):
    monkeypatch.setenv("AUTHZ_MODE", authz_mode)
    monkeypatch.setenv("AUTHZ_WRITES_ENABLED", "false")
    with make_client(monkeypatch) as client:
        login(
            client,
            "iq_general_manager_cross_factory",
            "position_general_manager",
            "management",
        )
        foreign_payload = create_payload(suffix="GM-CROSS")
        foreign_payload.update(
            {
                "factory_id": "huadeng",
                "workshop_code": "huadeng-workshop",
                "workshop_name": "华登",
            }
        )

        created = client.post("/api/internal-quotes", json=foreign_payload)
        assert created.status_code == 201, created.text
        quote = created.json()

        updated = client.patch(
            f"/api/internal-quotes/{quote['id']}",
            json={"revision": 1, "remark": "总经理跨厂维护"},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["remark"] == "总经理跨厂维护"

        db_module = importlib.import_module("app.db")
        quote_models = importlib.import_module("app.models.internal_quote")
        export_id = f"export-{role_id}-{authz_mode}"
        with db_module.SessionLocal() as db:
            db.add(
                quote_models.InternalQuoteExportFile(
                    id=export_id,
                    quote_id=quote["id"],
                    factory_id="huadeng",
                    file_name="foreign-history.xlsx",
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    size_bytes=4,
                    sha256="0" * 64,
                    section_revisions_json="{}",
                    status="current",
                    content=b"test",
                    template_version="internal-quote-p4-v2",
                    formula_version="v2",
                    reference_snapshot_id=quote["reference_snapshot_id"],
                    header_revision=2,
                    release_stage="p4_final_release",
                    export_manifest_json="{}",
                    exported_by="user-iq_general_manager_cross_factory",
                    exported_by_name="总经理",
                    exported_at="2026-07-18 00:00:00",
                    superseded_at="",
                )
            )
            db.commit()

        listed = client.get("/api/internal-quotes?factory_id=huadeng")
        assert listed.status_code == 200, listed.text
        assert quote["id"] in {item["id"] for item in listed.json()}

        logout(client)
        login(
            client,
            f"iq_cross_read_{role_id}_{authz_mode}",
            role_id,
            "sales-business",
        )

        foreign_list = client.get("/api/internal-quotes?factory_id=huadeng")
        assert foreign_list.status_code == 200, foreign_list.text
        assert quote["id"] in {item["id"] for item in foreign_list.json()}

        foreign_detail = client.get(f"/api/internal-quotes/{quote['id']}")
        assert foreign_detail.status_code == 200, foreign_detail.text

        foreign_timeline = client.get(f"/api/internal-quotes/{quote['id']}/timeline")
        foreign_reference = client.get(
            f"/api/internal-quotes/{quote['id']}/reference-snapshot"
        )
        foreign_summary = client.get(f"/api/internal-quotes/{quote['id']}/summary")
        assert foreign_timeline.status_code == 200, foreign_timeline.text
        assert foreign_reference.status_code == 200, foreign_reference.text
        assert foreign_summary.status_code == 200, foreign_summary.text

        forbidden_payload = dict(foreign_payload)
        forbidden_payload["quote_no"] = (
            f"IQ-TEST-CROSS-FACTORY-DENIED-{role_id}-{authz_mode}"
        )
        forbidden_create = client.post("/api/internal-quotes", json=forbidden_payload)
        assert forbidden_create.status_code == 403

        forbidden_update = client.patch(
            f"/api/internal-quotes/{quote['id']}",
            json={"revision": 2, "remark": "业务部不应跨厂维护"},
        )
        assert forbidden_update.status_code == 403

        forbidden_section_edit = client.put(
            f"/api/internal-quotes/{quote['id']}/sections/sales",
            json={"revision": 1, "payload": {"blocked": True}},
        )
        assert forbidden_section_edit.status_code == 403

        forbidden_clone = client.post(
            f"/api/internal-quotes/{quote['id']}/clone",
            json={
                "quote_no": f"IQ-TEST-FOREIGN-CLONE-{role_id}-{authz_mode}",
                "version_label": "V2",
                "business_owner_id": "owner-foreign-clone",
                "business_owner_name": "外厂复制负责人",
                "target_date": "2026-09-01",
            },
        )
        assert forbidden_clone.status_code == 403

        foreign_export_history = client.get(
            f"/api/internal-quotes/{quote['id']}/exports"
        )
        assert foreign_export_history.status_code == 200, foreign_export_history.text
        assert [item["id"] for item in foreign_export_history.json()] == [export_id]
        assert foreign_export_history.json()[0]["status"] == "current"
        with db_module.SessionLocal() as db:
            assert db.get(quote_models.InternalQuoteExportFile, export_id).status == "current"

        forbidden_export_download = client.get(
            f"/api/internal-quotes/{quote['id']}/exports/{export_id}/download"
        )
        assert forbidden_export_download.status_code == 403

        local_payload = create_payload(suffix=f"SALES-LOCAL-{role_id}-{authz_mode}")
        local_create = client.post("/api/internal-quotes", json=local_payload)
        assert local_create.status_code == 201, local_create.text

        wrong_department_payload = create_payload(
            initiator_department="engineering",
            suffix=f"SALES-AS-ENGINEERING-{role_id}-{authz_mode}",
        )
        wrong_department_create = client.post(
            "/api/internal-quotes",
            json=wrong_department_payload,
        )
        assert wrong_department_create.status_code == 403


def test_fixed_engineering_position_cannot_initiate_as_sales(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        login(
            client,
            "iq_fixed_engineering_initiator",
            "position_engineering_engineer",
            "engineering",
        )

        wrong_department = client.post(
            "/api/internal-quotes",
            json=create_payload(
                initiator_department="sales-business",
                suffix="ENGINEERING-AS-SALES",
            ),
        )
        assert wrong_department.status_code == 403

        own_department = client.post(
            "/api/internal-quotes",
            json=create_payload(
                initiator_department="engineering",
                suffix="ENGINEERING-LOCAL",
            ),
        )
        assert own_department.status_code == 201, own_department.text


def test_cross_factory_read_does_not_lazy_initialize_foreign_reference_data(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        login(
            client,
            "iq_general_manager_legacy_reference",
            "position_general_manager",
            "management",
        )
        foreign_payload = create_payload(suffix="LEGACY-REFERENCE")
        foreign_payload.update(
            {
                "factory_id": "huadeng",
                "workshop_code": "huadeng-workshop",
                "workshop_name": "华登",
            }
        )
        created = client.post("/api/internal-quotes", json=foreign_payload)
        assert created.status_code == 201, created.text
        quote_id = created.json()["id"]

        db_module = importlib.import_module("app.db")
        quote_models = importlib.import_module("app.models.internal_quote")
        with db_module.SessionLocal() as db:
            quote = db.get(quote_models.InternalQuote, quote_id)
            assert quote is not None
            references = db.query(quote_models.InternalQuoteReferenceSet).filter_by(
                quote_id=quote_id,
            ).all()
            assert references
            for reference in references:
                db.delete(reference)
            quote.reference_snapshot_id = ""
            quote.formula_version = ""
            db.commit()

        logout(client)
        login(
            client,
            "iq_sales_foreign_legacy_reference",
            "position_sales_business",
            "sales-business",
        )

        assert client.get(f"/api/internal-quotes/{quote_id}").status_code == 200
        reference = client.get(f"/api/internal-quotes/{quote_id}/reference-snapshot")
        summary = client.get(f"/api/internal-quotes/{quote_id}/summary")
        assert reference.status_code == 403
        assert summary.status_code == 403

        with db_module.SessionLocal() as db:
            quote = db.get(quote_models.InternalQuote, quote_id)
            assert quote is not None
            assert quote.reference_snapshot_id == ""
            assert quote.formula_version == ""
            assert db.query(quote_models.InternalQuoteReferenceSet).filter_by(
                quote_id=quote_id,
            ).count() == 0


def test_internal_quote_list_can_opt_in_to_section_progress(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_list_progress", "sales_customer_owner", "sales-business")
        created = client.post(
            "/api/internal-quotes",
            json=create_payload(suffix="LIST-PROGRESS"),
        ).json()

        compact = client.get("/api/internal-quotes?factory_id=huaxing")
        assert compact.status_code == 200
        assert compact.json()[0]["sections"] == []

        expanded = client.get(
            "/api/internal-quotes?factory_id=huaxing&include_sections=true"
        )
        assert expanded.status_code == 200
        row = next(item for item in expanded.json() if item["id"] == created["id"])
        assert len(row["sections"]) == 9
        assert all(section["revision"] == 1 for section in row["sections"])


def test_internal_quote_list_page_loads_only_ten_rows_and_reports_remaining_pages(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_list_page", "sales_customer_owner", "sales-business")
        created_ids: list[str] = []
        for index in range(12):
            payload = create_payload(suffix=f"PAGE-{index:02d}")
            payload["customer"] = "分页客户A" if index % 2 == 0 else "分页客户B"
            created = client.post("/api/internal-quotes", json=payload)
            assert created.status_code == 201, created.text
            created_ids.append(created.json()["id"])

        first = client.get(
            "/api/internal-quotes",
            params={"factory_id": "huaxing", "page": 1, "page_size": 10, "include_sections": True},
        )
        assert first.status_code == 200, first.text
        first_page = first.json()
        assert first_page["total"] == 12
        assert first_page["page"] == 1
        assert first_page["page_size"] == 10
        assert first_page["total_pages"] == 2
        assert len(first_page["items"]) == 10
        assert all(len(item["sections"]) == 9 for item in first_page["items"])
        assert first_page["customers"] == ["分页客户A", "分页客户B"]

        second = client.get(
            "/api/internal-quotes",
            params={"factory_id": "huaxing", "page": 2, "page_size": 10},
        )
        assert second.status_code == 200, second.text
        second_page = second.json()
        assert len(second_page["items"]) == 2
        assert not ({item["id"] for item in first_page["items"]} & {item["id"] for item in second_page["items"]})
        assert {item["id"] for item in first_page["items"] + second_page["items"]} == set(created_ids)

        filtered = client.get(
            "/api/internal-quotes",
            params={"factory_id": "huaxing", "page": 1, "page_size": 10, "customer": "分页客户A"},
        )
        assert filtered.status_code == 200, filtered.text
        assert filtered.json()["total"] == 6
        assert all(item["customer"] == "分页客户A" for item in filtered.json()["items"])


def test_internal_quote_dashboard_reports_period_status_customer_progress_and_speed(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_dashboard", "sales_customer_owner", "sales-business")
        definitions = [
            ("DASH-A-DONE", "客户A"),
            ("DASH-A-WIP", "客户A"),
            ("DASH-B-DONE", "客户B"),
            ("DASH-C-CANCEL", "客户C"),
            ("DASH-OLD", "历史客户"),
        ]
        quote_ids: dict[str, str] = {}
        for suffix, customer in definitions:
            payload = create_payload(suffix=suffix)
            payload["customer"] = customer
            created = client.post("/api/internal-quotes", json=payload)
            assert created.status_code == 201, created.text
            quote_ids[suffix] = created.json()["id"]

        db_module = importlib.import_module("app.db")
        quote_models = importlib.import_module("app.models.internal_quote")
        quote_service = importlib.import_module("app.services.internal_quote")
        week_start, week_end, _ = quote_service._dashboard_period_bounds("week")
        month_start, _, _ = quote_service._dashboard_period_bounds("month")
        year_start, _, _ = quote_service._dashboard_period_bounds("year")
        common_start = max(week_start, month_start, year_start)
        available_seconds = max(4.0, (week_end - common_start).total_seconds())
        speed_unit = min(3600.0, available_seconds / 4)
        current_time = week_end - timedelta(seconds=speed_unit * 2)

        with db_module.SessionLocal() as db:
            done_a = db.get(quote_models.InternalQuote, quote_ids["DASH-A-DONE"])
            active_a = db.get(quote_models.InternalQuote, quote_ids["DASH-A-WIP"])
            done_b = db.get(quote_models.InternalQuote, quote_ids["DASH-B-DONE"])
            canceled_c = db.get(quote_models.InternalQuote, quote_ids["DASH-C-CANCEL"])
            old_quote = db.get(quote_models.InternalQuote, quote_ids["DASH-OLD"])
            assert done_a and active_a and done_b and canceled_c and old_quote

            current_stamp = current_time.strftime("%Y-%m-%d %H:%M:%S")
            for quote in (done_a, active_a, done_b, canceled_c):
                quote.created_at = current_stamp
                quote.updated_at = current_stamp

            done_a.status = "fully_approved"
            done_a.final_release_status = "approved"
            done_a.final_reviewed_at = (current_time + timedelta(seconds=speed_unit)).strftime("%Y-%m-%d %H:%M:%S")
            done_a.updated_at = done_a.final_reviewed_at
            done_b.status = "exported"
            done_b.final_release_status = "approved"
            done_b.final_reviewed_at = (current_time + timedelta(seconds=speed_unit * 2)).strftime("%Y-%m-%d %H:%M:%S")
            done_b.updated_at = done_b.final_reviewed_at
            canceled_c.status = "archived"
            canceled_c.archived_at = current_stamp
            old_quote.status = "fully_approved"
            old_quote.created_at = (year_start - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
            old_quote.updated_at = old_quote.created_at
            old_quote.final_reviewed_at = old_quote.created_at

            required_sections = (
                db.query(quote_models.InternalQuoteSection)
                .filter(
                    quote_models.InternalQuoteSection.quote_id == active_a.id,
                    quote_models.InternalQuoteSection.is_required.is_(True),
                )
                .order_by(quote_models.InternalQuoteSection.department)
                .all()
            )
            assert len(required_sections) == 3
            required_sections[0].status = "approved"
            required_sections[0].filled_at = current_stamp
            required_sections[0].payload_json = '{"saved": true}'
            required_sections[0].calculation_status = "valid"
            required_sections[0].dependency_status = "current"
            required_sections[0].calculation_formula_version = quote_service.FORMULA_VERSION
            required_sections[0].calculation_reference_snapshot_id = active_a.reference_snapshot_id
            for quote in (done_a, done_b):
                db.add(quote_models.InternalQuoteExportFile(
                    id=f"dashboard-export-{quote.id}", quote_id=quote.id, factory_id="huaxing",
                    content=b"original", sha256=quote.id, release_stage="p4_final_approved",
                    exported_at=quote.final_reviewed_at,
                ))
            db.commit()

        for period in ("week", "month", "year"):
            response = client.get(
                "/api/internal-quotes/dashboard",
                params={"factory_id": "huaxing", "period": period},
            )
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["period"] == period
            assert data["totals"] == {"total": 4, "in_progress": 1, "completed": 2, "canceled": 1}
            assert {item["key"]: item["count"] for item in data["status_distribution"]} == {
                "in_progress": 1,
                "completed": 2,
                "canceled": 1,
            }
            assert data["customer_quote_counts"][0]["customer"] == "客户A"
            assert data["customer_quote_counts"][0]["count"] == 2
            assert data["progress_items"] == [
                {
                    "quote_id": quote_ids["DASH-A-WIP"],
                    "quote_no": "IQ-TEST-DASH-A-WIP",
                    "product_name": "内部报价测试产品",
                    "customer": "客户A",
                    "status": "drafting",
                    "approved_sections": 1,
                    "ready_sections": 1,
                    "required_sections": 3,
                    "percentage": 33.3,
                    "updated_at": current_stamp,
                }
            ]
            assert [item["customer"] for item in data["customer_speed"]] == ["客户A", "客户B"]
            assert data["customer_speed"][0]["average_hours"] < data["customer_speed"][1]["average_hours"]
            assert data["customer_speed"][0]["median_hours"] == data["customer_speed"][0]["average_hours"]
            assert data["pending_first_output"]["count"] == 2  # includes prior-year approved but never output
            assert data["first_output_missing_time_count"] == 0
            detail = client.get(f"/api/internal-quotes/{active_a.id}").json()
            assert detail["readiness"]["ready_sections"] == 1
            assert detail["readiness"]["required_sections"] == 3


def test_sales_supervisor_can_archive_and_archived_quote_is_locked(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "iq_archive_supervisor", "sales_customer_supervisor", "sales-business")
        quote = client.post("/api/internal-quotes", json=create_payload(suffix="ARCHIVE")).json()
        quote_notifications = [
            item
            for item in client.get("/api/system/notifications").json()
            if item["payload"].get("quote_id") == quote["id"]
        ]
        assert quote_notifications

        missing_reason = client.post(
            f"/api/internal-quotes/{quote['id']}/archive",
            json={"revision": 1, "reason": ""},
        )
        assert missing_reason.status_code == 422

        archived = client.post(
            f"/api/internal-quotes/{quote['id']}/archive",
            json={"revision": 1, "reason": "客户项目取消"},
        )
        assert archived.status_code == 200
        assert archived.json()["status"] == "archived"
        assert archived.json()["header_revision"] == 2
        archived_notifications = client.get("/api/system/notifications").json()
        assert all(
            next(item for item in archived_notifications if item["id"] == notification["id"])["status"]
            == "handled"
            for notification in quote_notifications
        )

        locked = client.put(
            f"/api/internal-quotes/{quote['id']}/sections/sales",
            json={"revision": 1, "payload": {"confirmed": True}},
        )
        assert locked.status_code == 409
