"""Independent expected schedule rows and safe weekly withdrawal contracts."""
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from test_carton_schedule_summary import batch, context, effective, row
from test_molding_sample_api import make_client, login_as

BASE = "/api/carton-procurement"
FACTORY = "huaxing"
REASON = "确认仅撤回错误上传批次"


def preview_request(client, item, *, reason=REASON):
    factory = item.get("factory_id", FACTORY)
    response = client.get(f"{BASE}/imports/{item['id']}/undo-preview", params={"factory_id": factory})
    assert response.status_code == 200, response.text
    preview = response.json()
    return preview, dict(factory_id=factory, reason=reason, confirmed=True,
                         preview_fingerprint=preview.get("preview_fingerprint", "blocked"),
                         request_id=uuid4().hex)


def seed_legacy_rejection(item):
    # Read-path compatibility tests need previously withdrawn batches with
    # references. This is a historical fixture, never an authorized new undo.
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonImportBatch

    with SessionLocal() as db:
        source = db.get(CartonImportBatch, item["id"])
        assert source is not None
        source.status = "REJECTED"
        db.commit()


def persist(client, rows, *, kind="UPLOADED", factory=FACTORY, owner="user-admin", **metadata):
    import json
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonImportBatch
    from app.services import carton_procurement as core
    from app.services.auth import build_auth_context
    from app.models.auth import AuthUser

    identifier = uuid4().hex
    stamp = "2026-12-08T10:00:00"
    with SessionLocal() as db:
        admin = db.get(AuthUser, "user-admin")
        actor = build_auth_context(db, admin)
        data = {"rows": rows, "engine": "unified-item-header-mapping", "row_count": len(rows),
                "schedule_customer": {"customer_code": "C1", "customer_name": "C1"}}
        if kind:
            data["business_source"] = dict(system="CUSTOMER_ORDER_CENTER", source_kind=kind, received_at=stamp)
        batch_model = CartonImportBatch(id=identifier, factory_id=factory, import_type="WEEKLY_SCHEDULE",
            original_filename=identifier + ".xlsx", source_sha256=identifier, status="REQUIRES_REVIEW",
            imported_by=owner, imported_by_name=admin.display_name, created_at=stamp,
            parse_summary_json=json.dumps({**data, **metadata}, ensure_ascii=False))
        db.add(batch_model)
        core._audit(db, actor, factory, "IMPORT_BATCH_CREATED", "carton_import_batch", identifier, {})
        db.commit()
    return dict(id=identifier, factory_id=factory)


def audit_link(item, event_type, entity, data, *, entity_type="schedule-fixture"):
    from app.db import SessionLocal
    from app.models.auth import AuthUser
    from app.services import carton_procurement as core
    from app.services.auth import build_auth_context

    with SessionLocal() as db:
        actor = build_auth_context(db, db.get(AuthUser, "user-admin"))
        core._audit(db, actor, item["factory_id"], event_type, entity_type, entity, data)
        db.commit()


def missing_rows(*physical):
    return [row(1, physical=n, contract_no="") for n in physical]


def test_fold_six_batches_and_slot_two_with_exact_independent_members():
    from app.services.carton_dashboard import weekly_attention
    from app.services.carton_schedule_references import References
    from app.services.carton_schedule_summary import displayed, folded_members, page
    from app.services.carton_schedule_summary_export import schedule_workbook

    batches = [batch("old", missing_rows(7, 8))] + [batch(f"batch-{i}", missing_rows(7)) for i in range(1, 6)]
    projection = effective(*batches)
    ctx = context()
    refs = References()
    snapshot = page(projection, ctx, refs=refs, limit=1)
    assert snapshot["counts"] == {"ATTENTION": 0, "FUTURE": 2, "ORDERED": 0, "ALL": 2}
    pages = snapshot["items"] + page(projection, ctx, refs=refs, limit=1, offset=1, expected_version=snapshot["version"])["items"]
    assert [(r["batch_id"], r["source_row"], r["folded_old_batches"]) for r in pages] == [
        ("old", 8, 0), ("batch-5", 7, 5),
    ]
    members = folded_members(projection, ctx, refs, "batch-5", "ITEM", 7, snapshot["version"])
    assert [item["batch_id"] for item in members] == ["batch-4", "batch-3", "batch-2", "batch-1", "old"]
    ctx.schedule_queue = displayed(projection, ctx, refs)
    assert weekly_attention(ctx, "", "") == 0
    book = load_workbook(BytesIO(schedule_workbook(projection, ctx, refs=refs,
                                                   expected_version=snapshot["version"]).getvalue()))
    assert {sheet: book[sheet].max_row for sheet in book.sheetnames} == {"全厂总表": 3, "折叠成员证据": 7, "客户C1": 3}
    batches[-1].status = "REJECTED"
    restored = page(effective(*batches), ctx, refs=refs)
    assert restored["items"][-1]["batch_id"] == "batch-4"
    assert restored["items"][-1]["folded_old_batches"] == 4
    with pytest.raises(HTTPException, match="已变化"):
        page(effective(*batches), ctx, refs=refs, offset=1, expected_version=snapshot["version"])


def test_protected_slot_never_slides_and_changes_version():
    from app.services.carton_schedule_references import References
    from app.services.carton_schedule_summary import page

    projection = effective(batch("old", missing_rows(7, 8)), batch("new", missing_rows(7)))
    refs = References()
    original = page(projection, context(), refs=refs)
    refs.points[("old", "ITEM", 7)].add("历史撤标")
    locked = page(projection, context(), refs=refs)
    assert locked["counts"]["ALL"] == 3
    assert locked["version"] != original["version"]
    assert all(r["folded_old_batches"] == 0 for r in locked["items"])


def test_fold_protects_inferred_purchase_association_on_incomplete_old_rows():
    from test_carton_schedule_summary import complete
    from app.services.carton_schedule_references import References
    from app.services.carton_schedule_summary import page

    incomplete = row(1, physical=7, contract_no="", source_reference="", customer_po="OLD-PO")
    old_order = {**complete(1), "contract_no": "", "customer_po": "OLD-PO"}
    projection = effective(batch("old", [incomplete]), batch("new", [incomplete]))
    assert page(projection, context(), refs=References())["counts"]["ALL"] == 1
    assert context(old_order).matching(incomplete) == [old_order]
    assert page(projection, context(old_order), refs=References())["counts"]["ALL"] == 2


@pytest.mark.parametrize("field,second", [("quantity", "100"), ("source_customer_due_date", ""), ("note", "不同备注")])
def test_fold_keeps_type_and_field_presence(field, second):
    from app.services.carton_schedule_references import References
    from app.services.carton_schedule_summary import page

    original = missing_rows(7)[0]
    other = {**original, field: second}
    result = page(effective(batch("old", [original]), batch("new", [other])), context(), refs=References())
    assert result["counts"]["ALL"] == 2


def test_fold_keeps_blank_date_column_and_unrecognized_date_column_distinct():
    from openpyxl import Workbook
    from test_carton_item_schedule import HEADERS, source_row
    from app.services.carton_procurement_imports import _parse_weekly
    from app.services.carton_schedule_references import References
    from app.services.carton_schedule_summary import page

    def parsed_batch(name, omit_due_header):
        book = Workbook()
        book.active.title = "ITEM"
        values = source_row(contract="")
        values[-1] = None
        book.active.append(HEADERS[:-1] if omit_due_header else HEADERS)
        book.active.append(values[:-1] if omit_due_header else values)
        stream = BytesIO()
        book.save(stream)
        parsed = _parse_weekly(name + ".xlsx", stream.getvalue())
        rows = [dict(row, schedule_customer_code="C1") for row in parsed.pop("rows")]
        assert rows[0]["source_customer_due_date"] == rows[0]["customer_due_date"] == ""
        result = batch(name, rows)
        result.data.update(parsed)
        return result

    projection = effective(parsed_batch("old-header-absent", True), parsed_batch("new-header-empty", False))
    result = page(projection, context(), refs=References())
    assert result["counts"]["ALL"] == 2
    assert {item["field_capability"]["customer_due_date"] for item in result["items"]} == {"COLUMN_NOT_FOUND", "EMPTY"}


def test_display_metadata_preserves_original_unknown_pages_and_distinguishes_absence():
    from app.services.carton_schedule_display_evidence import field_capability, present_batch

    warnings = ["以下工作表未按 ITEM 识别：正单评审表、接单表、外发待办；本次只导入 ITEM 表，请核对这些表是否还有业务明细。", "其他掉列告警"]
    data = dict(engine="unified-item-header-mapping", field_mappings=[dict(sheet="ITEM", fields={"quantity": "数量", "order_type": "订单类型"})],
        coverage_parse={"unrecognized_sheets": ["正单评审表", "接单表", "外发待办"]}, warnings=warnings)
    view = present_batch(data)
    assert view["coverage_parse"]["unrecognized_sheets"] == ["外发待办"]
    assert view["sheet_warning_count"] == 1
    assert any("外发待办" in warning and "正单评审表" not in warning for warning in view["warnings"])
    assert data["coverage_parse"]["unrecognized_sheets"] == ["正单评审表", "接单表", "外发待办"]
    assert data["warnings"] == warnings
    assert present_batch({**data, "engine": "excel-header-mapping"})["sheet_warning_count"] == 3
    assert field_capability({"engine": "excel-header-mapping"}, {"source_sheet": "旧表"})["order_type"] == "NOT_COLLECTED"
    assert field_capability(data, {"source_sheet": "ITEM", "order_type": ""})["order_type"] == "EMPTY"
    assert field_capability(data, {"source_sheet": "ITEM", "source_customer_due_date": ""})["customer_due_date"] == "COLUMN_NOT_FOUND"


def test_weekly_preview_confirmation_replay_and_resurfacing(monkeypatch):
    with make_client(monkeypatch) as client:
        old = persist(client, missing_rows(7))
        current = persist(client, missing_rows(7))
        login_as(client, "warehouse_schedule_supervisor")
        preview, payload = preview_request(client, current)
        assert preview["blockers"] == []
        assert preview["unique_count"] == 0
        assert preview["resurfaced_count"] == preview["replacement_count"] == 1
        assert preview["resurfaced_rows"][0]["batch_id"] == old["id"]
        assert preview["net_difference"] == 0
        path = f"{BASE}/imports/{current['id']}/undo"
        assert client.post(path, json={**payload, "confirmed": False}).status_code == 422
        assert client.post(path, json={**payload, "preview_fingerprint": "wrong"}).status_code == 409
        receipt = client.post(path, json=payload)
        assert receipt.status_code == 200, receipt.text
        assert receipt.json()["status"] == "REJECTED"
        assert client.post(path, json=payload).json() == receipt.json()
        assert client.post(path, json={**payload, "reason": "原因改了不能重复使用"}).status_code == 409
        result = client.get(f"{BASE}/schedule-summary", params={"factory_id": FACTORY})
        assert result.status_code == 200, result.text
        assert result.json()["items"][0]["batch_id"] == old["id"]


@pytest.mark.parametrize("mode", ["order", "mark", "approval", "asset", "supplier_asset", "generated", "material", "old_anchor"])
def test_history_reference_types_lock_without_relying_on_live_order_state(monkeypatch, mode):
    with make_client(monkeypatch) as client:
        item = persist(client, missing_rows(7))
        coord = dict(batch_id=item["id"], source_sheet="ITEM", source_row=7)
        cases = {
            "order": ("SCHEDULE_ORDER_LINKED", "formerly-deleted", {**coord, "order_id": "deleted-order"}),
            "mark": ("SCHEDULE_ORDER_MARK_CHANGED", "unmarked", {**coord, "marked": False}),
            "approval": ("SCHEDULE_CHANGE_REVIEWED", "reviewed", {"schedule_snapshot": coord}),
            "asset": ("CARTON_ASSET_TARGETS_V1", "box-asset", {"targets": [dict(kind="SCHEDULE", id=item["id"], sheet="ITEM", row=7)]}),
            "supplier_asset": ("CARTON_ASSET_SUPPLIER_TARGETS", "shared-asset", {"targets": [dict(kind="SCHEDULE", id=item["id"], sheet="ITEM", row=7)]}),
            "generated": ("BUSINESS_SCHEDULE_SYNCED", item["id"], {"source_kind": "GENERATED"}),
            "material": ("CARTON_MATERIAL_CHANGED", "materials", {"action": "MAP_ORDER", "state": {"assignments": {
                "owner": [{"target": {"kind": "SCHEDULE", "id": item["id"], "sheet": "ITEM", "row": 7}}]}}}),
            "old_anchor": ("SCHEDULE_ORDER_ANCHORED", "unresolved-old-purchase", {"schedule_snapshot": {}}),
        }
        audit_link(item, *cases[mode])
        login_as(client, "warehouse_schedule_supervisor")
        preview, payload = preview_request(client, item)
        assert preview["blockers"] and "preview_fingerprint" not in preview
        assert client.post(f"{BASE}/imports/{item['id']}/undo", json=payload).status_code == 409


def test_warehouse_employee_may_only_withdraw_own_local_import(monkeypatch):
    import test_molding_sample_api as support

    username = "schedule_warehouse_keeper"
    employee = "user-schedule-warehouse-keeper"
    monkeypatch.setitem(support.TEST_USER_SPECS, username,
                        (employee, "排期仓管员工", "position_warehouse_keeper", FACTORY, "pmc-warehouse"))
    with make_client(monkeypatch) as client:
        login_as(client, username)
        own = persist(client, missing_rows(7), owner=employee)
        other = persist(client, missing_rows(8))
        cross = persist(client, missing_rows(9), factory="huadeng", owner=employee)
        official = persist(client, missing_rows(10), owner=employee, kind="GENERATED")
        history = client.get(f"{BASE}/imports", params={"factory_id": FACTORY, "import_type": "WEEKLY_SCHEDULE",
                              "summary_only": True})
        assert history.status_code == 200, history.text
        eligibility = {item["id"]: item["schedule_withdraw"] for item in history.json()["items"]}
        assert eligibility[own["id"]]["blockers"] == []
        assert eligibility[other["id"]] is None
        for batch in (other, cross):
            assert client.get(f"{BASE}/imports/{batch['id']}/undo-preview",
                              params={"factory_id": batch["factory_id"]}).status_code == 403
        assert "正式定稿批次" in preview_request(client, official)[0]["blockers"]
        _, payload = preview_request(client, own)
        assert client.post(f"{BASE}/imports/{other['id']}/undo", json=payload).status_code == 403
        saved = client.post(f"{BASE}/imports/{own['id']}/undo", json=payload)
        assert saved.status_code == 200 and saved.json()["status"] == "REJECTED"


def test_weekly_supervisor_scope_and_automatic_vs_worked_exception(monkeypatch):
    from app.services.auth import AuthContext, AuthGrantContext, AuthOverrideContext
    from app.services.permission_codes import CARTON_SCHEDULE_WITHDRAW as permission
    from app.services.carton_schedule_withdraw import allowed

    def actor(role, factory="huaxing", scope="own_factory", ceiling=None, override=()):
        grant = AuthGrantContext(role, role, factory, "pmc-warehouse", frozenset({permission}),
                                 scope_mode=scope, unrestricted_department=True, factory_ceiling=ceiling)
        return AuthContext("test", "test", "test", (), (), frozenset({permission}), (factory,),
                           ("pmc-warehouse",), grants=(grant,), overrides=override)

    from app.services.system_positions import CROSS_FACTORY_OPERATE_SCOPE
    supervisor = actor("position_warehouse_supervisor")
    assert allowed(supervisor, "huaxing") and not allowed(supervisor, "huadeng")
    manager = actor("position_warehouse_manager", scope=CROSS_FACTORY_OPERATE_SCOPE, ceiling=("huaxing", "huadeng"))
    assert allowed(manager, "huadeng") and not allowed(manager, "huakang-a")
    deny = AuthOverrideContext("o", permission, "deny", "huaxing", "warehouse")
    assert not allowed(actor("position_warehouse_supervisor", override=(deny,)), "huaxing")
    for role in ("position_warehouse_keeper", "position_carton_manager", "position_carton_supervisor",
                 "position_general_manager", "admin", "finance", "procurement"):
        assert not allowed(actor(role, scope=CROSS_FACTORY_OPERATE_SCOPE), "huaxing"), role

    with make_client(monkeypatch) as client:
        clean = persist(client, missing_rows(7))
        manual = persist(client, missing_rows(7))
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonException, CartonImportBatch
        from app.services import carton_procurement as core
        from app.services.auth import build_auth_context
        from sqlalchemy import select

        with SessionLocal() as db:
            admin = build_auth_context(db, db.get(AuthUser, "user-admin"))
            for target in (clean, manual):
                core._create_import_exceptions(db, db.get(CartonImportBatch, target["id"]),
                    {"rows":[{**missing_rows(7)[0], "match_status":"MISSING_ORDER"}]}, admin)
            db.commit()
            touched = db.scalar(select(CartonException).where(CartonException.source_id == manual["id"]))
            touched.revision += 1
            core._audit(db, admin, FACTORY, "EXCEPTION_STATUS_UPDATED", "carton_exception", touched.id, {})
            db.commit()

        login_as(client, "warehouse_schedule_supervisor")
        locked, _ = preview_request(client, manual)
        assert "存在人工办理或证据不明的异常" in locked["blockers"]
        cards = client.get(f"{BASE}/schedule-summary", params={"factory_id": FACTORY}).json()
        assert cards["counts"]["ALL"] == 2
        status, payload = preview_request(client, clean)
        assert status["automatic_exceptions"] == 1
        result = client.post(f"{BASE}/imports/{clean['id']}/undo", json=payload)
        assert result.status_code == 200, result.text
        with SessionLocal() as db:
            closed = db.scalar(select(CartonException).where(CartonException.source_id == clean["id"]))
            assert closed.status == "CLOSED"


def test_manager_cannot_reuse_request_id_in_another_authorized_factory(monkeypatch):
    with make_client(monkeypatch) as client:
        local = persist(client, missing_rows(7))
        remote = persist(client, missing_rows(7), factory="huadeng")
        login_as(client, "warehouse_schedule_manager")
        _, original = preview_request(client, local)
        _, other = preview_request(client, remote)
        result = client.post(f"{BASE}/imports/{local['id']}/undo", json=original)
        assert result.status_code == 200, result.text
        reused = client.post(f"{BASE}/imports/{remote['id']}/undo", json={**other, "request_id": original["request_id"]})
        assert reused.status_code == 409 and "用于其他退回内容" in reused.text
        assert client.post(f"{BASE}/imports/{remote['id']}/undo", json=other).status_code == 200


@pytest.mark.parametrize("metadata,reason", [
    ({"business_source": "malformed-legacy"}, "业务同步来源无法核实"),
    ({"schedule_coverage": "malformed-legacy"}, "范围核实证据无法读取"),
    ({"schedule_coverage": False}, "范围核实证据无法读取"),
    ({"schedule_coverage": {"missing_rows": 42}}, "范围核实证据无法读取"),
    ({"business_source": {"system": "CUSTOMER_ORDER_CENTER", "source_kind": "UPLOADED",
                          "semantic_sha256": ["malformed-legacy"]}}, "业务同步来源无法核实"),
])
def test_malformed_sync_source_is_visible_and_hard_locked(monkeypatch, metadata, reason):
    with make_client(monkeypatch) as client:
        persist(client, missing_rows(7))
        item = persist(client, missing_rows(7), **metadata)
        login_as(client, "warehouse_schedule_supervisor")
        page = client.get(f"{BASE}/schedule-summary", params={"factory_id": FACTORY})
        assert page.status_code == 200, page.text
        assert page.json()["counts"]["ALL"] == 2
        preview, payload = preview_request(client, item)
        assert reason in preview["blockers"]
        assert client.post(f"{BASE}/imports/{item['id']}/undo", json=payload).status_code == 409
        history = client.get(f"{BASE}/imports", params={"factory_id": FACTORY, "import_types": "WEEKLY_SCHEDULE",
                                                        "summary_only": True, "limit": 20})
        assert history.status_code == 200, history.text
        found = next(batch for batch in history.json()["items"] if batch["id"] == item["id"])
        assert reason in found["schedule_withdraw"]["blockers"]


def test_cancelled_manual_purchase_keeps_preexisting_schedule_locked(monkeypatch):
    from test_carton_procurement_api import _ensure_dickie_customer, _order_payload

    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        order_body = _order_payload()
        evidence = row(1, customer="DICKIE", contract_no=order_body["contract_no"],
                       item_no=order_body["item_no"], source_reference="", customer_po=order_body.get("customer_po", ""))
        item = persist(client, [evidence], schedule_customer={"customer_code":"DICKIE", "customer_name":"Dickie"})
        created = client.post(f"{BASE}/orders", json=order_body)
        assert created.status_code == 201, created.text
        order = created.json()
        assert order["status"] == "CONFIRMED"
        cancelled = client.post(f"{BASE}/orders/{order['order_no']}/cancel", json={
            "factory_id": FACTORY, "expected_revision": order["revision"], "reason": "测试取消未下发的采购单",
        })
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED", cancelled.text
        login_as(client, "warehouse_schedule_supervisor")
        preview, payload = preview_request(client, item)
        assert "已取消或软删采购单留痕" in preview["blockers"]
        assert client.post(f"{BASE}/imports/{item['id']}/undo", json=payload).status_code == 409


def test_previous_manual_purchase_revision_keeps_schedule_locked(monkeypatch):
    from test_carton_procurement_api import _ensure_dickie_customer, _order_payload

    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        body = _order_payload()
        item = persist(client, [row(1, customer="DICKIE", contract_no="HISTORICAL-CONTRACT",
                                     item_no=body["item_no"], source_reference="", customer_po="")],
                       schedule_customer={"customer_code":"DICKIE", "customer_name":"Dickie"})
        created = client.post(f"{BASE}/orders", json={**body, "status": "DRAFT"})
        assert created.status_code == 201, created.text
        order = created.json()
        for contract in ("HISTORICAL-CONTRACT", "REVISED-CONTRACT"):
            edited = client.patch(f"{BASE}/orders/{order['order_no']}", json={
                **body, "contract_no": contract, "expected_revision": order["revision"], "reason": "测试历史采购改号留痕",
            })
            assert edited.status_code == 200, edited.text
            order = edited.json()
        login_as(client, "warehouse_schedule_supervisor")
        preview, payload = preview_request(client, item)
        assert "采购单历史修订留痕" in preview["blockers"]
        assert client.post(f"{BASE}/imports/{item['id']}/undo", json=payload).status_code == 409


def test_fold_checks_coordinates_of_covered_original_rows():
    from types import SimpleNamespace
    from app.services.carton_schedule_references import References, _coverage_cases
    from app.services.carton_schedule_summary import page

    original = batch("coordinate-clash", [row(1, physical=7, contract_no=""), row(2, physical=7)])
    newer = batch("newer", [row(1, physical=7, contract_no=""), row(2, physical=8)])
    projection = effective(original, newer)
    refs = References()
    read = SimpleNamespace(ordered_entries=[(original, 1), (newer, 2)],
                           coverage_summary=lambda batch, **kwargs: batch.data)
    _coverage_cases(read, refs, set())
    assert page(projection, context(), refs=References())["counts"]["ALL"] == 2
    assert page(projection, context(), refs=refs)["counts"]["ALL"] == 3


@pytest.mark.parametrize("kind", ["order", "asset"])
def test_locked_submit_observes_concurrent_reference(monkeypatch, kind):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    with make_client(monkeypatch) as client:
        item = persist(client, missing_rows(7))
        login_as(client, "warehouse_schedule_supervisor")
        _, payload = preview_request(client, item)
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.services import carton_procurement as core, identity_policy
        from app.services.auth import build_auth_context

        waiting = Event()
        original = identity_policy.lock_mutation

        def observed_boundary(db):
            waiting.set()
            return original(db)

        with SessionLocal() as writer:
            original(writer)
            core._lock_receipt_factory(writer, FACTORY)
            admin = build_auth_context(writer, writer.get(AuthUser, "user-admin"))
            if kind == "order":
                event = "SCHEDULE_ORDER_LINKED"
                data = dict(batch_id=item["id"], source_sheet="ITEM", source_row=7, order_id="order")
            else:
                event = "CARTON_ASSET_TARGETS_V1"
                data = dict(targets=[dict(kind="SCHEDULE", id=item["id"], sheet="ITEM", row=7)])
            core._audit(writer, admin, FACTORY, event, "fixture", kind, data)
            monkeypatch.setattr(identity_policy, "lock_mutation", observed_boundary)
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(client.post, f"{BASE}/imports/{item['id']}/undo", json=payload)
                try:
                    assert waiting.wait(5)
                finally:
                    writer.commit()
                response = future.result(timeout=15)
        assert response.status_code == 409 and "禁止退回" in response.text


def test_independent_row_without_generated_replacement_needs_acknowledgement(monkeypatch):
    with make_client(monkeypatch) as client:
        independent = persist(client, missing_rows(25))
        login_as(client, "warehouse_schedule_supervisor")
        status, payload = preview_request(client, independent)
        assert status["unique_count"] == 1 and status["unique_rows"][0]["source_row"] == 25
        path = f"{BASE}/imports/{independent['id']}/undo"
        assert client.post(path, json={**payload, "confirmed": False}).status_code == 422
        assert client.post(path, json=payload).status_code == 200


def test_counterfactual_replacement_respects_multiple_rows_per_identity():
    from app.services.carton_schedule_summary import classified
    from app.services.carton_schedule_withdraw import replacement_pairs

    identity = row(1, physical=7)
    removed = classified(effective(batch("removed", [identity, {**identity, "source_row": 8}])), context())
    old = classified(effective(batch("older", [identity])), context())
    pairs, unique = replacement_pairs(removed, old)
    assert [(a.source.row["source_row"], b.source.row["source_row"]) for a, b in pairs] == [(7, 7)]
    assert [a.source.row["source_row"] for a in unique] == [8]


@pytest.mark.parametrize("transition", ("SHIPPED", "CANCELLED", "PENDING", "INVALID_QUANTITY"))
def test_round2_manual_placement_review_keeps_mark_and_closes_pending_attention(monkeypatch, transition):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonAuditEvent
        from app.services import carton_procurement as core
        from app.services.auth import build_auth_context
        from app.services.carton_schedule_tracking import demand_snapshot, identity
        from sqlalchemy import select

        factory = "huakang-a"
        login_as(client, "admin")
        original = row(1)
        key = identity(original)
        original["schedule_identity"] = key
        marked = persist(client, [original], factory=factory)
        with SessionLocal() as db:
            actor = build_auth_context(db, db.get(AuthUser, "user-admin"))
            core._audit(db, actor, factory, "SCHEDULE_ORDER_MARK_CHANGED", "schedule_order_mark", key,
                        dict(batch_id=marked["id"], source_sheet="ITEM", source_row=5, marked=True,
                             demand_snapshot=demand_snapshot(original)))
            db.commit()
        params = dict(factory_id=factory, queue="ALL")
        if transition == "INVALID_QUANTITY":
            editable = persist(client, [{**original, "quantity": 110}], factory=factory)
            previous, = client.get(f"{BASE}/schedule-summary", params=params).json()["items"]
            assert previous["can_review"] and previous["review_fingerprint"]
            latest = persist(client, [{**original, "quantity": 0}], factory=factory)
            displayed = client.get(f"{BASE}/schedule-summary", params=params).json()["items"]
            invalid, = [r for r in displayed if r["batch_id"] == latest["id"]]
            retained, = [r for r in displayed if r["batch_id"] == editable["id"]]
            assert invalid["queue"] == "ATTENTION" and not invalid["can_review"] and not invalid["can_order"]
            assert not retained["can_review"]
            denied = client.post(f"{BASE}/schedule-change-review", json=dict(
                factory_id=factory, batch_id=editable["id"], source_sheet="ITEM", source_row=5,
                expected_fingerprint=previous["review_fingerprint"]))
            assert denied.status_code == 409
            with SessionLocal() as db:
                assert not db.scalar(select(CartonAuditEvent.id).where(
                    CartonAuditEvent.entity_id == key,
                    CartonAuditEvent.event_type == "SCHEDULE_CHANGE_REVIEWED"))
            return
        intermediate = {"quantity": 105} if transition == "PENDING" else {"schedule_section": transition}
        intermediate_batch = persist(client, [{**original, **intermediate}], factory=factory)
        current = {**original, "quantity": 110} if transition == "PENDING" else original
        latest = persist(client, [current], factory=factory)
        before = client.get(f"{BASE}/schedule-summary", params=params).json()["items"][0]
        assert before["queue"] == "ATTENTION"
        assert not before["can_order"] and before["orders"] == []
        assert before["can_review"] and before["manual_ordered"]
        if transition == "PENDING":
            assert before["changes"] == [{"field": "数量", "before": "100", "after": "110"}]
        else:
            assert before["changes"][0]["field"] == "排期分区"
        payload = dict(factory_id=factory, batch_id=latest["id"], source_sheet="ITEM", source_row=5,
                       expected_fingerprint=before["review_fingerprint"])
        assert client.post(f"{BASE}/schedule-change-review",
                           json={k: v for k, v in payload.items() if k != "expected_fingerprint"}).status_code == 409
        assert client.post(f"{BASE}/schedule-change-review",
                           json={**payload, "expected_fingerprint": "0"*64}).status_code == 409
        assert client.post(f"{BASE}/schedule-change-review", json=payload).status_code == 200
        assert client.post(f"{BASE}/schedule-change-review", json=payload).status_code == 200
        assert client.post(f"{BASE}/schedule-change-review", json={**payload, "inspection_action": {
            "order_no": "CT-TEST", "expected_revision": 1, "expected_fingerprint": "0"*64,
        }}).status_code == 409
        after = client.get(f"{BASE}/schedule-summary", params=params).json()["items"][0]
        assert after["queue"] == "ORDERED" and after["manual_ordered"] and not after["can_review"]
        with SessionLocal() as db:
            if transition != "PENDING":
                from app.services.carton_schedule_read import schedule_read

                with schedule_read(db, factory) as read:
                    prior = (intermediate_batch["id"], "ITEM", 5)
                    assert "人工标记变更核对的前版依据" in read.references.points[prior]
            actor = build_auth_context(db, db.get(AuthUser, "user-admin"))
            core._audit(db, actor, factory, "SCHEDULE_ORDER_MARK_CHANGED", "schedule_order_mark", key,
                        dict(batch_id=latest["id"], source_sheet="ITEM", source_row=5, marked=True,
                             demand_snapshot=demand_snapshot(current)))
            db.commit()
        assert client.post(f"{BASE}/schedule-change-review", json=payload).status_code == 409
        persist(client, [current], factory=factory)
        repeat = client.get(f"{BASE}/schedule-summary", params=params).json()["items"][0]
        assert repeat["queue"] == "ORDERED"
        with SessionLocal() as db:
            kinds = list(db.scalars(select(CartonAuditEvent.event_type).where(CartonAuditEvent.entity_id == key)))
            assert kinds.count("SCHEDULE_ORDER_MARK_CHANGED") == 2  # original and explicit new mark
            assert kinds.count("SCHEDULE_CHANGE_REVIEWED") == 1


def test_confirm_distinct_missing_item_demands_keeps_both_source_records(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        common = dict(contract_no="SEPARATE-TEST", item_no="", customer_po="PO-77")
        old = persist(client, [row(1, customer_due_date="2026-12-09", **common)], kind=None)
        new = persist(client, [row(1, customer_due_date="2027-01-26", order_type="改单", **common)], kind=None)
        query = dict(factory_id=FACTORY, search="SEPARATE-TEST")
        first = client.get(BASE + "/schedule-summary", params=query).json()
        [review] = first["items"]
        assert not review["can_order"] and len(review["possible_revisions"]) == 2
        payload = dict(source={key: review[key] for key in ("batch_id", "source_sheet", "source_row")},
                       expected_version=first["version"])
        url = BASE + "/schedule-summary/distinct-revisions"
        response = client.post(url, params=dict(factory_id=FACTORY), json=payload)
        assert response.status_code == 200, response.text
        final = client.get(BASE + "/schedule-summary", params=query).json()
        assert {item["batch_id"] for item in final["items"]} == {old["id"], new["id"]}
        assert all(not item["can_order"] and not item["possible_revisions"] for item in final["items"])
        assert client.post(url, params=dict(factory_id=FACTORY), json=payload).status_code == 409


def test_immutable_purchase_audits_prove_same_demand_with_missing_item(monkeypatch):
    from test_carton_procurement_api import _ensure_dickie_customer, _order_payload

    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        contract = "R3-PROVEN-SAME"
        created = client.post(BASE + "/orders", json={**_order_payload(), "contract_no": contract})
        assert created.status_code == 201, created.text
        order = created.json()
        common = dict(contract_no=contract, item_no="", customer_po="PO-77")
        old = persist(client, [row(1, "DICKIE", customer_due_date="2026-12-11", **common)], kind=None)
        new = persist(client, [row(1, "DICKIE", customer_due_date="2027-01-26", order_type="改单", **common)], kind=None)

        def snapshot(batch):
            return dict(batch_id=batch["id"], source_sheet="ITEM", source_row=5)

        audit_link(old, "SCHEDULE_ORDER_ANCHORED", order["id"],
                   {"schedule_snapshot": snapshot(old)}, entity_type="carton_order")
        audit_link(new, "ORDER_SUBMITTED_SUPPLIER", order["id"],
                   {"schedule_snapshots": [snapshot(new)]}, entity_type="carton_order")
        result = client.get(BASE + "/schedule-summary", params=dict(factory_id=FACTORY, search=contract))
        assert result.status_code == 200, result.text
        [current] = result.json()["items"]
        assert current["batch_id"] == new["id"] and current["folded_old_batches"] == 1
        assert current["orders"][0]["order_no"] == order["order_no"] and not current["can_order"]
