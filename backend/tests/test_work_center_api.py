"""Isolated API regressions; never connects to the workstation business DB."""
import importlib
from urllib.parse import quote
from test_auth_api import make_client, ADMIN_TEST_PASSWORD
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, func, text
import pytest


def actor(uid="user-admin", factory="huakang-a", department="engineering", permissions=()):
    auth = importlib.import_module("app.services.auth")
    grant = auth.AuthGrantContext(role_id="custom-duty", role_name="同名职位", role_code="custom-duty", factory_id=factory,
                                  department=department, permissions=frozenset(permissions), read_permissions=frozenset(permissions))
    return auth.AuthContext(id=uid, username=uid, display_name="测试成员", roles=("同名职位",), role_codes=("custom-duty",),
        permissions=frozenset(permissions), factory_scopes=(factory,), department_scopes=(department,), grants=(grant,),
        identity={"identity_mode": "v2", "employment_epoch": 1, "active_assignments_summary": [{"factory_id": factory, "department_code": department}]})


def services():
    return importlib.import_module("app.db"), importlib.import_module("app.services.work_center.service")


def new_quote(model, ident, **kw):
    values = dict(id=ident, factory_id="huakang-a", workshop_code="A", workshop_name="A车间", quote_no=ident,
        product_name="隔离测试产品", customer="测试", qty=100, version_label="V1", status="filling", created_by="user-admin",
        created_by_name="测试", created_at="2026-09-01 10:00:00", updated_at="2026-09-01 10:00:00")
    return model(**(values | kw))


def login(client):
    response = client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_TEST_PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def snapshot_page(client, **params):
    response = client.get("/api/work-center/snapshot", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def all_pages(fetch, **params):
    items, cursor = [], None
    for _ in range(30):
        page = fetch(**params, **({"cursor": cursor} if cursor else {}))
        items.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            assert len({item["id"] for item in items}) == len(items)
            return items
    pytest.fail("游标未在预期页数内结束")


def applicant(db, models, uid, factory="huakang-a"):
    # A real pending person, not an application attached to the global admin.
    db.add(models.AuthUser(id=uid, username=uid, display_name="测试申请人", status="pending",
        password_salt="test-only", password_hash="test-only"))
    db.flush()
    db.add(models.EmployeeProfile(user_id=uid, primary_factory_id=factory, primary_department="engineering",
        confirmation_status="pending"))
    db.flush()
    return uid


def test_identity_is_info_and_personal_read_does_not_write_old_notification(monkeypatch):
    with make_client(monkeypatch) as client:
        user_id = login(client)
        dbm = importlib.import_module("app.db")
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.add(auth.SystemNotification(id="identity-test", type="identity_changed", target_user_id=user_id,
                                           title="任职更新", message="工程部任职已生效", created_at="2026-09-28 10:00:00"))
            db.commit()
        response = client.get("/api/work-center/snapshot?view=info")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["summary"]["actionable_total"] == 0
        assert data["summary"]["info_unread_total"] == 1
        item = data["items"][0]
        assert item["actions"][0]["mode"] == "refresh_identity"
        assert item["updated_at"] == "2026-09-28T02:00:00+00:00"
        assert item["latest_activity"] == {"summary": "工程部任职已生效", "actor_name": None,
                                          "occurred_at": item["updated_at"], "kind": "status"}
        response = client.patch(f'/api/work-center/entries/{quote(item["id"], safe="")}/user-state',
                                json={"observed_content_version": item["content_version"]})
        assert response.status_code == 200, response.text
        assert client.get("/api/work-center/snapshot?view=info").json()["summary"]["info_unread_total"] == 0
        with dbm.SessionLocal() as db:
            assert db.get(auth.SystemNotification, "identity-test").status == "unread"
            compatibility = importlib.import_module("app.services.work_center.compatibility")
            user = importlib.import_module("app.services.auth").build_auth_context(db, db.get(auth.AuthUser, user_id))
            assert compatibility.system_out(db, user, [db.get(auth.SystemNotification, "identity-test")])[0].status == "read"


def test_source_registration_survives_legacy_handled_and_snooze(monkeypatch):
    with make_client(monkeypatch) as client:
        user_id = login(client)
        dbm = importlib.import_module("app.db")
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.add(auth.AuthRegistrationRequest(id="old-request", user_id=user_id, username="pending-test", display_name="测试",
                   factory_id="huakang-a", department="engineering", status="pending", submitted_at="2025-01-01 08:00:00"))
            db.add(auth.SystemNotification(id="old-message", type="user_registration", status="handled"))
            db.commit()
        response = client.get("/api/work-center/snapshot")
        assert response.status_code == 200, response.text
        item = response.json()["items"][0]
        url = f'/api/work-center/entries/{quote(item["id"], safe="")}/user-state'
        response = client.patch(url, json={"state_version": 0, "snoozed_until": "2099-01-01T00:00:00Z"})
        assert response.status_code == 200, response.text
        summary = client.get("/api/work-center/snapshot").json()["summary"]
        assert summary["actionable_total"] == 1
        assert summary["snoozed_total"] == 1
        assert summary["focus_total"] == 0
        assert sum(summary[key] for key in ("overdue_active_total", "assigned_focus_total", "team_focus_total", "snoozed_total")) == 1
        assert client.patch(url, json={"state_version": 1, "archived": True}).status_code == 409
        assert client.patch(url, json={"lifecycle": "resolved"}).status_code == 422
        with dbm.SessionLocal() as db:
            db.get(auth.AuthRegistrationRequest, "old-request").status = "approved"
            db.commit()
        assert client.get("/api/work-center/snapshot").json()["summary"]["actionable_total"] == 0
        assert len(client.get("/api/work-center/snapshot?view=history").json()["items"]) == 1


def test_personal_versions_epoch_permission_and_batch(monkeypatch):
    from test_internal_quote_api import ensure_user
    with make_client(monkeypatch) as client:
        uid = login(client)
        ensure_user("peer", "admin", "engineering", "huakang-a")
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        schema = importlib.import_module("app.schemas.work_center")
        with dbm.SessionLocal() as db:
            pending_uid = applicant(db, auth, "state-test-applicant")
            db.add(auth.AuthRegistrationRequest(id="r", user_id=pending_uid, username="pending", factory_id="huakang-a", department="engineering", submitted_at="2024-01-01 00:00:00"))
            db.commit()
            a = actor(uid, permissions=("system:user_manage",))
            b = actor("user-peer", permissions=("system:user_manage",))
            item = svc.snapshot(db, a)["items"][0]
            svc.patch_state(db, a, item["id"], schema.UserStatePatch(observed_content_version=1)); db.commit()
            assert svc.detail(db, a, item["id"])["personal"]["read_state"] == "read"
            assert svc.detail(db, b, item["id"])["personal"]["read_state"] == "unread"
            assert svc.snapshot(db, actor(uid))["summary"]["actionable_total"] == 0
            assert svc.snapshot(db, actor(uid))["facets"] == {"factories": [], "modules": []}
            with pytest.raises(Exception) as error: svc.detail(db, actor(uid), item["id"])
            assert error.value.status_code == 404
            svc.patch_state(db, a, item["id"], schema.UserStatePatch(observed_content_version=0)); db.commit()
            assert svc.detail(db, a, item["id"])["personal"]["read_state"] == "read"
            with pytest.raises(Exception) as error:
                svc.patch_state(db, a, item["id"], schema.UserStatePatch(pinned=True, state_version=0))
            assert error.value.status_code == 409
            db.rollback()
            wc = importlib.import_module("app.models.work_center")
            projected = db.get(wc.WorkCenterEntry, item["id"])
            projected.content_version = 4; projected.attention_version = 2; db.commit()
            svc.patch_state(db, a, item["id"], schema.UserStatePatch(observed_content_version=3)); db.commit()
            assert svc.detail(db, a, item["id"])["personal"]["read_state"] == "unread"
            profile = db.get(auth.EmployeeProfile, uid); profile.employment_epoch += 1; db.commit()
            assert svc.detail(db, a, item["id"])["personal"]["read_state"] == "unread"
        response = client.post("/api/work-center/user-state/batch", json={"items": [{"id": item["id"], "observed_content_version": 1}, {"id": "missing", "observed_content_version": 1}]})
        assert response.status_code == 200, response.text
        assert [r["status"] for r in response.json()["results"]] == ["ok", "error"]
        response = client.post("/api/work-center/user-state/batch", json={"items": [
            {"id": item["id"], "observed_content_version": 999},
            {"id": item["id"], "observed_content_version": 4}]})
        assert [r["status"] for r in response.json()["results"]] == ["error", "ok"]
        assert response.json()["results"][1]["entry"]["personal"]["read_state"] == "read"
        initial = client.get("/api/work-center/preferences").json()
        assert client.patch("/api/work-center/preferences", json={"sound_enabled": True, "version": initial["version"]}).status_code == 200
        assert client.patch("/api/work-center/preferences", json={"sound_enabled": False, "version": initial["version"]}).status_code == 409


def test_molding_dispatch_and_cycle_withdrawal(monkeypatch):
    with make_client(monkeypatch):
        dbm, svc = services()
        models = importlib.import_module("app.models.molding_sample")
        permissions = ("molding_sample:production_read", "molding_sample:production_start", "molding_sample:production_fillback")
        a = actor(factory="huakang-a", department="production", permissions=permissions)
        b = actor(factory="huakang-b", department="production", permissions=permissions)
        with dbm.SessionLocal() as db:
            order = models.MoldingSampleOrder(id="C-to-A", factory_id="huakang-c", production_factory_id="huakang-a",
                product_name="跨厂测试", client_name="测试客户", date="2026-09-01", status="待生产", created_at="2026-09-01 12:00:00")
            db.add(order); db.commit()
            initial = svc.snapshot(db, a)
            old = initial["items"][0]
            assert old["stage_code"] == "production_start"
            assert {"label": "产品名称", "value": "跨厂测试"} in old["details"]
            assert svc.snapshot(db, a, q="测试客户")["query"]["filtered_total"] == 1
            assert svc.snapshot(db, b, q="测试客户")["query"]["filtered_total"] == 0
            assert {f["id"] for f in initial["facets"]["factories"]} == {"huakang-c", "huakang-a"}
            for facet in initial["facets"]["factories"]:
                filtered = svc.snapshot(db, a, factory_scope=facet["id"], module="molding", q="跨厂测试", limit=1)
                assert filtered["query"]["filtered_total"] == facet["count"] == 1
            assert svc.snapshot(db, b)["facets"]["factories"] == []
            assert old["source_factory"]["id"] == "huakang-c"
            assert old["execution_factory"]["id"] == "huakang-a"
            assert svc.snapshot(db, b)["summary"]["actionable_total"] == 0
            order.production_factory_id = "huakang-b"; order.production_assignment_version += 1; db.commit()
            assert svc.snapshot(db, a)["summary"]["actionable_total"] == 0
            assert svc.snapshot(db, b)["summary"]["actionable_total"] == 1
            with pytest.raises(Exception) as error: svc.detail(db, a, old["id"])
            assert error.value.status_code == 404
            first = svc.snapshot(db, b)["items"][0]["id"]
            db.add(models.MoldingSampleNotification(id="legacy-completion", order_id=order.id, factory_id="huakang-b",
                target_module="production_molding_sample_task", target_role="production", event_type="生产完成回传"))
            for n, (before, after) in enumerate((("待生产", "生产中"), ("生产中", "已完成"), ("已完成", "生产中"))):
                order.status = after
                db.add(models.MoldingSampleAuditLog(id=f"m-audit-{n}", order_id=order.id, action="正式流转", from_status=before,
                    to_status=after, actor_user_id="user-admin", actor_name="测试", created_at=f"2026-09-28 10:0{n}:00"))
                db.commit()
            current = svc.snapshot(db, b)["items"][0]
            assert current["id"] != first and current["stage_label"] == "填写啤办结果"
            assert svc.snapshot(db, b)["summary"]["actionable_total"] == 1
            history = svc.snapshot(db, b, view="history")["items"]
            assert next(item for item in history if ":legacy_history:" in item["id"])["lifecycle"] == "superseded"


def test_quote_batch_reviewer_version_and_v2_nonroot(monkeypatch):
    with make_client(monkeypatch):
        dbm, svc = services()
        model = importlib.import_module("app.models.internal_quote")
        formula = importlib.import_module("app.services.internal_quote_calculator").FORMULA_VERSION
        reviewer = actor(department="sales-business", permissions=("internal_quote:read", "internal_quote:sales_review", "internal_quote:final_submit"))
        # The actual business identity rule must be satisfied in addition to a display name.
        from dataclasses import replace
        reviewer = replace(reviewer, grants=(replace(reviewer.grants[0], role_id="position_sales_quote_reviewer", role_code="position_sales_quote_reviewer"),))
        with dbm.SessionLocal() as db:
            for pos in (1, 2):
                q = new_quote(model.InternalQuote, f"v3-{pos}", module_version="v3", batch_id="B", batch_position=pos,
                    business_owner_id=reviewer.id, created_by="other", status="final_reviewing", final_release_status="pending",
                    final_submission_revision=1, formula_version=formula, final_submission_manifest_json=json.dumps({"header_revision": 1, "section_revisions": {"engineering": 1}}))
                db.add(q)
                db.add(model.InternalQuoteSection(id=f"s{pos}", quote_id=q.id, department="engineering", department_name="工程",
                    status="pending_review", is_required=True, revision=1, calculation_status="valid", dependency_status="current", calculation_formula_version=formula))
            db.add(new_quote(model.InternalQuote, "v2-nonroot", batch_position=2, status="ready_for_final_review"))
            db.add(new_quote(model.InternalQuote, "v4", module_version="v4", status="final_reviewing", final_release_status="pending"))
            db.commit()
            data = svc.snapshot(db, reviewer)
            assert {i["reference_label"] for i in data["items"]} == {"v3-1", "v2-nonroot"}
            assert svc.snapshot(db, actor("other", department="sales-business", permissions=("internal_quote:read", "internal_quote:sales_review")))["summary"]["actionable_total"] == 0
            db.get(model.InternalQuoteSection, "s2").revision = 2; db.commit()
            data = svc.snapshot(db, reviewer)
            assert data["summary"]["actionable_total"] == 1
            assert data["health"]["status"] == "partial"
            assert data["health"]["issues"] == [{"module": "internal_quote", "reason": "source_inconsistent", "count": 1}]
            verification = svc.snapshot(db, reviewer, view="verification")
            assert verification["query"]["filtered_total"] == 1
            assert verification["facets"]["modules"] == [{"id": "internal_quote", "label": "内部报价", "count": 1}]
            factory = verification["facets"]["factories"][0]
            assert svc.snapshot(db, reviewer, view="verification", factory_scope=factory["id"])["query"]["filtered_total"] == factory["count"]
            assert svc.snapshot(db, reviewer, view="verification", q="not-present")["facets"] == {"factories": [], "modules": []}
            item = verification["items"][0]
            assert item["reference_label"] == "v3-1" and not item["can_act_now"]
            assert item["verification_state"] == "unverified"
            assert "整批产品" in item["unavailable_reason"]
            assert item["actions"][0]["label"] == "查看源单据"
            assert svc.snapshot(db, actor(), view="verification")["items"] == []
            assert svc.snapshot(db, reviewer, view="verification", factory_scope="huakang-b")["items"] == []
            assert svc.snapshot(db, reviewer, view="verification", module="molding")["items"] == []
            assert svc.snapshot(db, reviewer, view="verification", q="not-present")["items"] == []
            db.get(model.InternalQuote, "v3-1").formula_version = "rr2-2026-v7"; db.commit()
            item = svc.snapshot(db, reviewer, view="verification")["items"][0]
            assert "旧版计算公式" in item["unavailable_reason"]
            assert item["details"] == [{"label": "单据公式版本", "value": "rr2-2026-v7"}, {"label": "当前公式版本", "value": formula}]
            for pos in (1, 2):
                q = db.get(model.InternalQuote, f"v3-{pos}"); q.status = "rejected"; q.final_release_status = "rejected"
                section = db.get(model.InternalQuoteSection, f"s{pos}")
                section.status = "rejected"; section.filled_at = "2026-09-01 10:00:00"; section.payload_json = '{"valid":true}'
            db.commit()
            editor = actor(permissions=("internal_quote:read", "internal_quote:engineering_edit"))
            assert svc.snapshot(db, editor)["summary"]["actionable_total"] == 2
            assert svc.snapshot(db, reviewer, view="verification")["items"] == []


def test_reconcile_twice_snapshot_read_only_savepoint_events_cursor(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        wc = importlib.import_module("app.models.work_center")
        rec = importlib.import_module("app.services.work_center.reconciliation")
        with dbm.SessionLocal() as db:
            # Bulk SQL represents historical data written before hooks existed.
            pending_uid = applicant(db, auth, "history-test-applicant")
            for i in range(7):
                db.execute(auth.AuthRegistrationRequest.__table__.insert().values(id=f"historical-{i}", user_id=pending_uid, username=f"u{i}",
                    factory_id="huakang-a", department="engineering", status="pending", submitted_at="2025-01-01 12:00:00"))
            db.commit()
            dry = rec.reconcile(db)
            assert dry["current_by_module"]["account_requests"] == 7
            assert db.scalar(select(func.count()).select_from(wc.WorkCenterEntry)) == 0
            first = rec.reconcile(db, apply=True); db.commit()
            second = rec.reconcile(db, apply=True); db.commit()
            assert first["projection"]["created"] == 7
            assert second["projection"] == {"created": 0, "updated": 0, "unchanged": 7}
            assert db.scalar(select(func.count()).select_from(wc.WorkCenterEvent)) == 7
            projection = importlib.import_module("app.services.work_center.projection")
            registry = importlib.import_module("app.services.work_center.registry")
            source = registry.current_query(db, None)
            repeated = db.execute(select(source).where(source.c.entity_id == "historical-0")).mappings().all()
            for _ in range(100): projection.materialize(db, repeated, legacy=True)
            db.commit()
            assert db.scalar(select(func.count()).select_from(wc.WorkCenterEvent)) == 7
            db.add(auth.AuthRegistrationRequest(id="outer", user_id=pending_uid, username="outer", factory_id="huakang-a", department="engineering"))
            db.flush()
            with db.begin_nested() as nested: nested.rollback()
            db.commit()
            assert db.get(wc.WorkCenterEntry, "account_requests:outer:registration:1")
            user = actor(uid, permissions=("system:user_manage",))
            ids, cursor = [], None
            while True:
                page = svc.snapshot(db, user, limit=3, cursor=cursor)
                ids.extend(i["id"] for i in page["items"])
                cursor = page["next_cursor"]
                if not cursor: break
            assert len(ids) == len(set(ids)) == 8
            entry_id = "account_requests:historical-0:registration:1"
            for i in range(8): db.add(wc.WorkCenterEvent(id=f"event-{i}", entry_id=entry_id, source_event_key=f"test-{i}",
                occurred_at=datetime(2090, 1, 1, tzinfo=timezone.utc), event_kind="test", safe_summary="相同时间事件"))
            db.commit()
            events1 = svc.events(db, user, entry_id, limit=5)
            events2 = svc.events(db, user, entry_id, events1["next_cursor"], limit=5)
            assert len({i["id"] for i in events1["items"] + events2["items"]}) == 9
            assert not db.new and not db.dirty
        assert client.get("/api/work-center/snapshot?cursor=not-json").status_code == 409
        page = client.get("/api/work-center/snapshot?limit=3").json()
        assert client.get("/api/work-center/snapshot", params={"cursor": page["next_cursor"], "q": "changed"}).status_code == 409


def test_password_reset_approved_waiting_not_actionable(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.add(auth.AuthPasswordResetRequest(id="reset", user_id=uid, username="test", factory_id="huakang-a", department="engineering",
                reviewer_user_id=uid, status="approved", approved_at="2026-09-28 10:00:00", expires_at="2099-01-01 00:00:00", issue_count=1))
            db.commit()
        data = client.get("/api/work-center/snapshot?view=waiting").json()
        assert data["summary"]["actionable_total"] == 0
        assert data["summary"]["waiting_total"] == 1
        assert data["items"][0]["can_act_now"] is False
        entry = data["items"][0]
        assert entry["updated_at"] == "2026-09-28T02:00:00+00:00"
        assert entry["latest_activity"]["actor_name"] == "系统管理员"
        assert "原浏览器" in entry["latest_activity"]["summary"]
        assert client.patch(f'/api/work-center/entries/{quote(entry["id"], safe="")}/user-state', json={"following": False, "state_version": 0}).status_code == 200
        assert client.get("/api/work-center/snapshot?view=waiting").json()["summary"]["waiting_total"] == 0
        with dbm.SessionLocal() as db:
            db.get(auth.AuthPasswordResetRequest, "reset").expires_at = "2020-01-01 00:00:00"; db.commit()
        assert client.get("/api/work-center/snapshot?view=waiting").json()["summary"]["waiting_total"] == 0


def test_snapshot_is_one_read_transaction_during_concurrent_completion(monkeypatch):
    from sqlalchemy import event
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        with dbm.engine.connect() as conn: conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        with dbm.SessionLocal() as db:
            db.add(auth.AuthRegistrationRequest(id="concurrent", user_id=uid, username="test", factory_id="huakang-a", department="engineering"))
            db.commit()
        completed = False
        materialized_statements = []
        def complete_after_summary(conn, cursor, statement, params, context, many):
            if "snapshot_authorized AS MATERIALIZED" in statement:
                materialized_statements.append(statement)
            nonlocal completed
            if not completed and " AS actionable_total" in statement:
                completed = True
                with dbm.engine.begin() as writer:
                    writer.execute(auth.AuthRegistrationRequest.__table__.update().where(auth.AuthRegistrationRequest.id == "concurrent").values(status="approved"))
        event.listen(dbm.engine, "after_cursor_execute", complete_after_summary)
        try:
            data = client.get("/api/work-center/snapshot").json()
            assert completed and data["summary"]["actionable_total"] == data["query"]["filtered_total"] == len(data["items"]) == 1
            assert len(materialized_statements) == 1
        finally:
            event.remove(dbm.engine, "after_cursor_execute", complete_after_summary)
        assert client.get("/api/work-center/snapshot").json()["summary"]["actionable_total"] == 0
        # A late old notification cannot reopen the completed source obligation.
        with dbm.SessionLocal() as db:
            db.add(auth.SystemNotification(id="late-old", type="user_registration", target_factory_id="huakang-a",
                payload_json=json.dumps({"registration_request_id": "concurrent"}), created_at="2025-01-01 12:00:00"))
            db.commit()
        assert client.get("/api/work-center/snapshot").json()["summary"]["actionable_total"] == 0


def test_reset_scope_includes_functional_organization_and_full_target_scope(monkeypatch):
    with make_client(monkeypatch):
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        system = importlib.import_module("app.services.system")
        manager = actor(factory="group-management", department="engineering", permissions=("system:user_manage",))
        with dbm.SessionLocal() as db:
            db.add(auth.AuthPasswordResetRequest(id="group-reset", user_id="user-admin", username="admin",
                factory_id="group-management", department="engineering", status="pending", claim_token_hash="qa"))
            db.commit()
            monkeypatch.setattr(system, "target_users_scopes", lambda db, targets: {"user-admin": {("group-management", "engineering")}})
            assert svc.snapshot(db, manager)["summary"]["actionable_total"] == 1
            db.get(auth.AuthPasswordResetRequest, "group-reset").status = "completed"; db.commit()
            assert len(svc.snapshot(db, manager, view="history")["items"]) == 1
            monkeypatch.setattr(system, "target_users_scopes", lambda db, targets: {"user-admin": {("group-management", "engineering"), ("huakang-a", "engineering")}})
            assert svc.snapshot(db, manager, view="history")["items"] == []


def test_partial_adapter_failure_and_invalid_old_source_are_not_clean_zero(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.add(auth.SystemNotification(id="bad-quote", type="internal_quote", target_factory_id="huakang-a", payload_json='{"quote_id":"missing"}'))
            db.add(auth.AuthRegistrationRequest(id="still-pending", user_id=uid, username="test", factory_id="huakang-a", department="engineering"))
            db.commit()
        data = client.get("/api/work-center/snapshot").json()
        assert data["health"]["status"] == "partial"
        assert data["summary"]["verification_required_total"] == 1
        assert data["summary"]["actionable_total"] == 1
        assert data["health"]["issues"] == [{"module": "internal_quote", "reason": "source_missing", "count": 1}]
        assert data["health"]["unavailable_sources"] == []
        # Simulate an unavailable adapter table in this disposable DB only.
        with dbm.engine.begin() as conn: conn.execute(text("DROP TABLE carton_supplier_shipments"))
        response = client.get("/api/work-center/snapshot")
        assert response.status_code == 200, response.text
        assert response.json()["health"]["status"] == "partial"
        assert "carton_supplier" in response.json()["health"]["unavailable_sources"]
        assert response.json()["summary"]["actionable_total"] == 1


def test_account_preview_uses_applicant_details_and_search_preserves_scope(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            for ident, factory, name in (("registration-visible", "huakang-a", "张三"), ("registration-hidden", "huakang-b", "李四")):
                pending_uid = applicant(db, auth, f"applicant-{factory}", factory)
                db.add(auth.AuthRegistrationRequest(id=ident, user_id=pending_uid, username=f"account-{factory}", display_name=name,
                    factory_id=factory, department="engineering", position="工程技术员", phone="13800000000", email="staff@example.test",
                    submitted_at="2026-09-29 09:30:00"))
            db.commit()
            viewer = actor(uid, permissions=("system:user_manage",))
            entry_id = "account_requests:registration-visible:registration:1"
            data = svc.snapshot(db, viewer, q="张三", selected_id=entry_id)
            assert data["query"]["filtered_total"] == 1
            item = data["items"][0]
            assert item["reference_label"] == "张三（account-huakang-a）"
            assert "工程技术员" in item["summary"]
            fields = {field["label"]: field["value"] for field in item["details"]}
            assert fields == {"申请人": "张三", "登录账号": "account-huakang-a", "申请岗位": "工程技术员", "联系电话": "13800000000",
                              "联系邮箱": "staff@example.test", "申请时间": "2026-09-29T01:30:00+00:00"}
            assert data["selected_entry_state"]["details"] == item["details"]
            assert svc.detail(db, viewer, entry_id)["details"] == item["details"]
            assert svc.snapshot(db, viewer, q="工程技术员")["query"]["filtered_total"] == 1
            assert svc.snapshot(db, viewer, q="account-huakang-a")["query"]["filtered_total"] == 1
            assert svc.snapshot(db, viewer, q="registration-visible")["query"]["filtered_total"] == 1
            hidden = svc.snapshot(db, viewer, q="李四", selected_id="account_requests:registration-hidden:registration:1")
            assert hidden["items"] == []
            assert hidden["selected_entry_state"] == {"id": "account_requests:registration-hidden:registration:1", "state": "unavailable"}
            assert svc.snapshot(db, actor(uid))["items"] == []
        # Old persisted evidence may still contain only the opaque ID. History
        # is enriched from the authorized source without requiring a migration.
        with dbm.SessionLocal() as db:
            db.get(auth.AuthRegistrationRequest, "registration-visible").status = "approved"
            db.commit()
            history = svc.snapshot(db, viewer, view="history")["items"][0]
            assert history["reference_label"] == "张三（account-huakang-a）"
            assert history["details"] == item["details"]


def test_password_preview_has_contact_and_reason_but_no_secrets(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, _ = services()
        auth = importlib.import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.add(auth.AuthPasswordResetRequest(id="password-reset-preview", user_id=uid, username="admin", display_name="系统管理员",
                factory_id="*", department="system", contact="办公室分机 123", note="忘记登录密码，需要恢复访问。",
                claim_token_hash="never-return-this-claim", request_ip="secret-ip", user_agent="secret-agent", submitted_at="2026-09-29 10:00:00"))
            db.commit()
        response = client.get("/api/work-center/snapshot", params={"q": "恢复访问"})
        assert response.status_code == 200, response.text
        item = response.json()["items"][0]
        assert item["reference_label"] == "系统管理员（admin）"
        assert item["source_factory"]["label"] == "全集团"
        assert item["department_label"] == "系统管理"
        fields = {field["label"]: field["value"] for field in item["details"]}
        assert fields["联系方式"] == "办公室分机 123"
        assert fields["申请说明"] == "忘记登录密码，需要恢复访问。"
        detail = client.get(f'/api/work-center/entries/{quote(item["id"], safe="")}')
        assert detail.status_code == 200
        assert detail.json()["details"] == item["details"]
        for value in ("never-return-this-claim", "claim_token_hash", "secret-ip", "secret-agent"):
            assert value not in response.text and value not in detail.text


def test_position_facts_keep_personal_decision_and_priority(monkeypatch):
    with make_client(monkeypatch, IAM_POSITION_WORKBENCH_ENABLED="true", IAM_IDENTITY_WRITES_ENABLED="true",
                     AUTHZ_WRITES_ENABLED="true", AUTHZ_MODE="enforce") as client:
        login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        models = importlib.import_module("app.models.position_review")
        position = models.PositionReview
        with dbm.SessionLocal() as db:
            uid = applicant(db, auth, "qa-position")
            db.get(auth.AuthUser, uid).status = "active"
            profile = db.get(auth.EmployeeProfile, uid)
            db.add(position(id="p", user_id=uid, initiator_user_id=uid, origin="employee",
                employment_epoch=profile.employment_epoch, created_at="2025-01-01 09:00:00",
                updated_at="2025-01-01 09:00:00", last_submitted_at="2025-01-01 09:00:00",
                declared_snapshot_json=json.dumps({"org_unit_id": "huakang-a", "department_code": "engineering", "position": "工程主管"}),
                base_official_snapshot_json=json.dumps({"position": "工程员"})))
            db.commit()
        snap = client.get("/api/work-center/snapshot", params={"module": "position_reviews", "q": "工程主管"}).json()
        pending, = snap["items"]
        assert pending["summary"] == "申报岗位：工程主管（原：工程员）"
        assert pending["priority"] == "high" and "等待超过 3 天" in pending["priority_reasons"]
        assert pending["latest_activity"]["summary"] == "员工自报：工程员 → 工程主管"
        assert pending["latest_activity"]["actor_name"] == "测试申请人"
        assert {"label": "发起方式", "value": "员工自报"} in pending["details"]
        assert snap["facets"]["modules"] == [{"id": "position_reviews", "label": "岗位核对", "count": 1}]
        with dbm.SessionLocal() as db:
            review = db.get(position, "p")
            review.status, review.review_comment, review.revision = "returned", "请补充任职日期", 2
            review.updated_at = "2026-12-08T07:30:00Z"
            db.add(models.PositionReviewEvent(id="position-returned", review_id="p", revision=2, actor_id="user-admin",
                event_type="returned", after_json="{}", comment=review.review_comment, created_at=review.updated_at))
            db.commit()
            result, = svc.snapshot(db, actor(uid), view="info")["items"]
            assert result["summary"] == "请补充任职日期" and result["priority"] == "normal"
            assert {"label": "核对意见", "value": "请补充任职日期"} in result["details"]
            assert result["updated_at"] == "2026-12-08T07:30:00+00:00"
            assert result["latest_activity"] == {"summary": "退回了岗位核对：请补充任职日期", "actor_name": "系统管理员",
                                                 "occurred_at": result["updated_at"], "kind": "status"}
            assert svc.events(db, actor(uid), result["id"])["items"][0]["actor_name"] == "系统管理员"
            assert not svc.snapshot(db, actor("another-person"), view="info")["items"]
            with pytest.raises(Exception) as error:
                svc.events(db, actor("another-person"), result["id"])
            assert error.value.status_code == 404


def test_shipment_facts_and_supplier_search_are_factory_scoped(monkeypatch):
    with make_client(monkeypatch):
        dbm, svc = services()
        supplier = importlib.import_module("app.models.carton_procurement").CartonSupplier
        portal = importlib.import_module("app.models.carton_supplier_portal")
        date = "2026-09-20"
        with dbm.SessionLocal() as db:
            for factory, name in (("huakang-a", "甲方纸业"), ("huakang-b", "乙方纸业")):
                db.add(supplier(id=factory, supplier_code=factory, factory_id=factory, supplier_name=name,
                                created_at=date, updated_at=date))
                db.flush()
                db.add(portal.SupplierShipment(id=factory, factory_id=factory, supplier_id=factory, delivery_note_no=factory,
                    delivery_date=date, request_id=factory, fingerprint="test", created_by="warehouse", created_at=date))
                db.flush()
                db.add(portal.SupplierShipmentUnmatchedLine(id=factory, shipment_id=factory, factory_id=factory,
                    source_sheet="送货", source_row=1, quantity=3, snapshot_json="{}"))
            db.commit()
            reader = actor(department="pmc-warehouse", permissions=("carton_procurement:read",
                           "carton_procurement:receipt_write", "carton_procurement:inventory_write"))
            snap = svc.snapshot(db, reader, q="甲方纸业")
            item, = snap["items"]
            assert "甲方纸业" in item["summary"] and "含 1 项无单明细" in item["summary"]
            assert {"label": "明细项数", "value": "1"} in item["details"]
            assert snap["facets"]["factories"][0]["count"] == 1
            assert svc.snapshot(db, reader, q="乙方纸业")["facets"] == {"factories": [], "modules": []}


def test_shipment_latest_activity_joins_receipt_and_deduplicates_reversal(monkeypatch):
    with make_client(monkeypatch):
        dbm, svc = services()
        models = importlib.import_module("app.models.carton_procurement")
        portal = importlib.import_module("app.models.carton_supplier_portal")
        reader = actor(department="pmc-warehouse", permissions=("carton_procurement:read",
                       "carton_procurement:receipt_write", "carton_procurement:inventory_write"))
        with dbm.SessionLocal() as db:
            db.add(models.CartonSupplier(id="qa-carton", supplier_code="qa-carton", factory_id="huakang-a", supplier_name="甲方纸业",
                        created_at="2026-12-01", updated_at="2026-12-01"))
            db.flush()
            db.add(models.CartonReceipt(id="receipt-a", factory_id="huakang-a", receipt_no="receipt-a", delivery_note_no="note-a",
                        delivery_date="2026-12-01", supplier_id="qa-carton", supplier_name_snapshot="甲方纸业", status="REVERSED",
                        created_by="user-admin", created_at="2026-12-01", updated_at="2026-12-02"))
            db.flush()
            db.add(portal.SupplierShipment(id="shipment-a", factory_id="huakang-a", supplier_id="qa-carton", delivery_note_no="note-a",
                delivery_date="2026-12-01", request_id="ship-a", fingerprint="test", created_by="warehouse",
                created_at="2026-12-01T01:00:00Z", receipt_id="receipt-a"))
            for identifier, factory, entity_type, entity_id, event_type, when, actor_name, detail in (
                ("receipt-reversal", "huakang-a", "carton_receipt", "receipt-a", "RECEIPT_REVERSED", "2026-12-02T02:00:00Z", "仓管甲", {}),
                ("ship-reversal", "huakang-a", "supplier_shipment", "shipment-a", "SUPPLIER_SHIPMENT_RECEIPT_REVERSED",
                 "2026-12-02T10:00:00+08:00", "仓管甲", {"receipt_id": "receipt-a", "reason": "数量核对有误"}),
                ("cross-factory", "huakang-b", "supplier_shipment", "shipment-a", "SUPPLIER_SHIPMENT_RECEIVED", "2026-12-09T09:00:00Z", "禁止泄漏", {}),
                ("other-entity", "huakang-a", "carton_order", "shipment-a", "SUPPLIER_SHIPMENT_RECEIVED", "2026-12-09T09:00:00Z", "禁止泄漏", {}),
            ):
                db.add(models.CartonAuditEvent(id=identifier, factory_id=factory, entity_type=entity_type, entity_id=entity_id,
                    event_type=event_type, actor_user_id="user-admin", actor_name=actor_name, created_at=when, detail_json=json.dumps(detail)))
            db.commit()
            item, = svc.snapshot(db, reader, view="activity", module="carton_supplier")["items"]
            assert item["updated_at"] == "2026-12-02T02:00:00+00:00"
            assert item["latest_activity"] == {"summary": "验收已冲销，等待更正：数量核对有误", "actor_name": "仓管甲",
                                              "occurred_at": item["updated_at"], "kind": "status"}
            history = svc.events(db, reader, item["id"])["items"]
            assert [row["id"] for row in history] == ["shipment_audit:ship-reversal", "shipment_created:shipment-a"]
            assert history[-1]["summary"] == "供应商送货单已发出"


def test_identity_approval_reads_only_changes_linked_to_this_recipient(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, _ = services()
        auth = importlib.import_module("app.models.auth")
        registry = importlib.import_module("app.services.work_center.registry")
        workspace = importlib.import_module("app.services.iam_workspace")
        calls = []

        def changes(projection, *, change_ids):
            calls.append((set(change_ids), projection.user_ids))
            return [{"source_id": "identity-linked", "state": "actionable"}]

        monkeypatch.setattr(workspace.Projection, "changes", changes)
        reader = actor(uid, permissions=("system:user_manage",))
        with dbm.SessionLocal() as db:
            db.add_all([
                auth.AuthAccessRequest(id="identity-linked", target_user_id=uid,
                                       request_type="identity:transfer", lifecycle_state="pending_approval"),
                auth.AuthAccessRequest(id="identity-unrelated", target_user_id=uid,
                                       request_type="identity:transfer", lifecycle_state="pending_approval"),
                auth.SystemNotification(id="approval-other", type="identity_change_submitted", target_user_id="someone-else",
                                        payload_json=json.dumps({"change_id": "identity-unrelated"})),
            ])
            db.commit()
            assert len(list(registry.identity_queries(db, reader))) == 1
            assert not calls
            db.add(auth.SystemNotification(id="approval-this", type="identity_change_submitted", target_user_id=uid,
                                           payload_json=json.dumps({"change_id": "identity-linked"})))
            db.commit()
            branches = list(registry.identity_queries(db, reader))
            assert len(branches) == 2 and calls == [({"identity-linked"}, {uid})]
            assert db.execute(branches[1]).mappings().one()["entity_id"] == "approval-this"


def test_activity_view_includes_recent_closures_and_respects_all_filters(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        auth = importlib.import_module("app.models.auth")
        wc = importlib.import_module("app.models.work_center")
        clock = datetime(2026, 12, 10, 4, tzinfo=timezone.utc)
        monkeypatch.setattr(svc, "now", lambda: clock)
        with dbm.SessionLocal() as db:
            a = applicant(db, auth, "activity-a")
            b = applicant(db, auth, "activity-b", "huakang-b")
            for name, user_id, factory, updated in (
                ("recent", a, "huakang-a", clock - timedelta(hours=24)),
                ("closure-edge", a, "huakang-a", clock - timedelta(days=20)),
                ("closure-old", a, "huakang-a", clock - timedelta(days=21)),
                ("old-active", b, "huakang-b", clock - timedelta(days=53)),
            ):
                db.add(auth.AuthRegistrationRequest(id=name, user_id=user_id, username=f"activity-{name}",
                    factory_id=factory, department="engineering", submitted_at="2026-09-01 10:00:00", updated_at=updated.isoformat()))
            db.add(auth.AuthPasswordResetRequest(id="activity-reset", user_id=uid, username="activity-reset", status="approved",
                reviewer_user_id=uid, approved_at="2026-12-10T03:00:00Z", expires_at="2099-01-01 00:00:00", issue_count=1,
                factory_id="huakang-a", department="engineering"))
            for name, target in (("visible", uid), ("archived", uid), ("someone-else", a)):
                db.add(auth.SystemNotification(id=name, type="identity_changed", target_user_id=target,
                    title="任职更新", message=f"任职知会 {name}", created_at="2026-12-10T02:00:00Z"))
            db.commit()
            for name, age in (("closure-edge", timedelta(days=14)), ("closure-old", timedelta(days=14, seconds=1))):
                db.get(auth.AuthRegistrationRequest, name).status = "approved"
                db.commit()
                entry = db.get(wc.WorkCenterEntry, f"account_requests:{name}:registration:1")
                entry.resolved_at = clock - age
            db.add(wc.WorkCenterUserState(user_id=uid, employment_epoch=1, entry_id="identity:archived:identity_changed:1", archived_at=clock))
            db.add(wc.WorkCenterUserState(user_id=uid, employment_epoch=1, entry_id="identity:visible:identity_changed:1", read_version=1))
            db.commit()

        def fetch(**params):
            return snapshot_page(client, view="activity", **params)

        page = fetch(limit=2)
        assert {key: page["summary"][key] for key in ("actionable_total", "waiting_total", "info_total", "info_unread_total",
                "history_recent_total", "recent_activity_total")} == {
            "actionable_total": 2, "waiting_total": 1, "info_total": 1, "info_unread_total": 0,
            "history_recent_total": 1, "recent_activity_total": 3,
        }
        assert page["query"]["filtered_total"] == 5
        assert {facet["id"]: facet["count"] for facet in page["facets"]["modules"]} == {"account_requests": 4, "identity": 1}
        assert [item["id"].split(":")[1] for item in all_pages(fetch, limit=2)] == [
            "activity-reset", "visible", "recent", "closure-edge", "old-active"]
        scoped = fetch(factory_scope="huakang-a", module="account_requests")
        assert scoped["query"]["filtered_total"] == 3 and scoped["summary"] == page["summary"]
        assert {facet["id"]: facet["count"] for facet in scoped["facets"]["factories"]} == {"huakang-a": 3, "huakang-b": 1}
        assert fetch(q="activity-recent", due="none", unread_only=True)["query"]["filtered_total"] == 1
        assert fetch(module="identity", unread_only=True)["items"] == []
        assert fetch(due="none")["query"]["filtered_total"] == 4
        assert fetch(due="overdue")["items"] == []
        assert {item["id"].split(":")[1] for item in snapshot_page(client, view="history")["items"]} == {
            "archived", "closure-old", "closure-edge"}


def test_snapshot_sort_handles_deadlines_snooze_and_ties_across_pages(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        models = importlib.import_module("app.models.internal_quote")
        api = importlib.import_module("app.api.work_center")
        user = actor(uid, permissions=("internal_quote:read", "internal_quote:engineering_edit"))
        monkeypatch.setattr(api, "get_current_user", lambda request, db: user)
        clock = datetime(2026, 12, 10, 4, tzinfo=timezone.utc)
        monkeypatch.setattr(svc, "now", lambda: clock)
        with dbm.SessionLocal() as db:
            for name, due, opened, updated in (
                ("overdue-first", "2026-12-08", "2026-12-05", "2026-12-09"),
                ("overdue-second", "2026-12-09", "2026-12-02", "2026-12-08"),
                ("due-today", "2026-12-10", "2026-11-10", "2026-12-07"),
                ("fresh-a", "", "2026-11-01", "2026-12-10T10:00:00+08:00"),
                ("fresh-z", "", "2026-11-01", "2026-12-10T02:00:00Z"),
                ("future", "2026-12-11", "2026-11-02", "2026-12-06"),
                ("old", "", "2026-10-18", ""),
                ("snoozed", "2026-12-07", "2026-11-01", "2026-12-10 11:00:00"),
            ):
                db.add(new_quote(models.InternalQuote, name, module_version="v2", target_date=due, created_at=opened, updated_at=updated))
                db.add(models.InternalQuoteSection(id=f"section-{name}", quote_id=name, department="engineering", department_name="工程部", status="draft"))
            db.commit()
        first = snapshot_page(client, limit=20)
        snoozed = next(item for item in first["items"] if item["reference_label"] == "snoozed")
        url = f'/api/work-center/entries/{quote(snoozed["id"], safe="")}/user-state'
        assert client.patch(url, json={"state_version": 0, "snoozed_until": (clock + timedelta(hours=1)).isoformat()}).status_code == 200

        def fetch(**params):
            return snapshot_page(client, **params)

        labels = lambda items: [item["reference_label"] for item in items]
        smart = ["overdue-first", "overdue-second", "due-today", "fresh-a", "fresh-z", "future", "old", "snoozed"]
        latest = ["snoozed", "fresh-z", "fresh-a", "overdue-first", "overdue-second", "due-today", "future", "old"]
        oldest = ["snoozed", "overdue-first", "overdue-second", "due-today", "future", "old", "fresh-a", "fresh-z"]
        assert labels(fetch()["items"]) == smart
        assert labels(all_pages(fetch, sort="smart", limit=2)) == smart
        assert labels(all_pages(fetch, sort="latest", limit=2)) == latest
        assert labels(all_pages(fetch, sort="oldest", limit=2)) == oldest
        assert labels(all_pages(fetch, view="activity", sort="oldest", limit=2)) == latest
        for old_sort, new_sort in (("smart", "latest"), ("latest", "smart")):
            cursor = fetch(sort=old_sort, limit=2)["next_cursor"]
            assert client.get("/api/work-center/snapshot", params={"sort": new_sort, "cursor": cursor}).status_code == 409
        assert client.get("/api/work-center/snapshot", params={"sort": "newest"}).status_code == 422
        first = fetch(sort="smart", limit=2)
        clock += timedelta(days=1)
        rest = fetch(sort="smart", limit=20, cursor=first["next_cursor"])
        assert labels(first["items"] + rest["items"]) == smart
        assert rest["summary"]["snoozed_total"] == 0


def test_molding_activity_with_source_timeline_and_unauthorized_event_request(monkeypatch):
    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        models = importlib.import_module("app.models.molding_sample")
        wc = importlib.import_module("app.models.work_center")
        api = importlib.import_module("app.api.work_center")
        permissions = ("molding_sample:read", "molding_sample:edit_draft")
        viewer = actor(uid, permissions=permissions)
        monkeypatch.setattr(api, "get_current_user", lambda request, db: viewer)
        with dbm.SessionLocal() as db:
            db.add(models.MoldingSampleOrder(id="m-activity", factory_id="huakang-a", product_name="活动啤办单",
                date="2026-12-01", status="已驳回", created_at="2026-12-01T01:00:00Z", updated_at="2026-12-03T01:00:00.123456Z"))
            db.add(models.MoldingSampleProblem(id="m-problem", factory_id="huakang-a", order_id="m-activity", description="飞边",
                reported_by="啤机甲", created_at="2026-12-02 08:00:00"))
            for identifier, when, before, after, action, reason in (
                ("audit-submit", "2026-12-02T01:00:00Z", "草稿", "待审核", "提交审核", ""),
                ("audit-problem", "2026-12-02 11:00:00", "生产中", "生产中", "生产问题处理", "飞边 -> 待处理"),
                ("audit-reject", "2026-12-03T01:00:00.123456Z", "待审核", "已驳回", "审核驳回", "请补胶料规格"),
            ):
                db.add(models.MoldingSampleAuditLog(id=identifier, order_id="m-activity", action=action, actor_name="工程主管",
                    from_status=before, to_status=after, created_at=when, reason=reason))
            db.commit()
            entry_id = db.scalar(select(wc.WorkCenterEntry.id).where(wc.WorkCenterEntry.evidence["stage"].as_string() == "rework"))
            db.add(wc.WorkCenterEvent(id="wc-extra", entry_id=entry_id, source_event_key="qa-event",
                    occurred_at=datetime(2026, 12, 3, 1, 0, 0, 123456, tzinfo=timezone.utc), event_kind="status", safe_summary="源单据需要补充资料"))
            db.commit()
            assert svc.snapshot(db, viewer, module="molding")["query"]["filtered_total"] == 2

        data = snapshot_page(client, module="molding")
        rework = next(item for item in data["items"] if item["stage_code"] == "rework")
        problem = next(item for item in data["items"] if item["stage_code"].startswith("problem:"))
        assert rework["updated_at"] == "2026-12-03T01:00:00.123456+00:00"
        assert rework["latest_activity"] == {"summary": "工程主管 将状态从「待审核」变更为「已驳回」：请补胶料规格",
            "actor_name": "工程主管", "occurred_at": rework["updated_at"], "kind": "status"}
        assert rework["stage_label"] == rework["title"] and rework["why_me"]
        assert problem["updated_at"] == "2026-12-02T03:00:00+00:00"
        assert problem["latest_activity"]["summary"] == "将生产问题标记为待处理"
        url = f'/api/work-center/entries/{quote(rework["id"], safe="")}/events'

        def fetch(**params):
            response = client.get(url, params=params)
            assert response.status_code == 200, response.text
            return response.json()

        timeline = all_pages(fetch, limit=1)
        assert [item["id"] for item in timeline] == ["wc-extra", "molding_audit:audit-reject", "molding_audit:audit-problem", "molding_audit:audit-submit"]
        assert timeline[0]["occurred_at"] == timeline[1]["occurred_at"] == rework["updated_at"]
        assert timeline[1]["actor_name"] == "工程主管" and "请补胶料规格" in timeline[1]["summary"]
        viewer = actor(uid, "huakang-b", permissions=permissions)
        assert client.get(url).status_code == 404
        hidden = snapshot_page(client, view="activity", module="molding", selected_id=rework["id"])
        assert hidden["items"] == [] and hidden["selected_entry_state"] == {"id": rework["id"], "state": "unavailable"}


def test_quote_activity_uses_section_times_and_only_enriches_authorized_page(monkeypatch):
    from sqlalchemy import event

    with make_client(monkeypatch) as client:
        uid = login(client)
        dbm, svc = services()
        models = importlib.import_module("app.models.internal_quote")
        auth = importlib.import_module("app.models.auth")
        reader = actor(uid, permissions=("internal_quote:read", "internal_quote:engineering_edit", "internal_quote:timeline_read"))
        with dbm.SessionLocal() as db:
            for name, factory in (("quote-public", "huakang-a"), ("quote-older", "huakang-a"), ("quote-hidden", "huakang-b")):
                db.add(new_quote(models.InternalQuote, name, factory_id=factory, module_version="v2", updated_at="2026-12-01T02:00:00Z"))
                filled = "2026-12-03T07:00:00+08:00" if name == "quote-public" else "2026-12-01 11:00:00"
                db.add(models.InternalQuoteSection(id=f"section-{name}", quote_id=name, department="engineering", department_name="工程部", status="rejected",
                    filled_at=filled, filled_by="工程甲", updated_at="2026-12-02T12:00:00Z",
                    reviewed_at="2026-12-03T01:00:00Z" if name == "quote-public" else "", reviewed_by="部门审核甲", review_comment="补齐模具明细"))
                db.add(models.InternalQuoteAuditLog(id=f"audit-{name}", quote_id=name, factory_id=factory, department="engineering", actor_id=uid,
                    actor_name="审核甲" if name != "quote-hidden" else "其他厂人员", action="reject", created_at="2026-12-03T01:00:00Z",
                    reason="补齐模具明细", detail="不在工作台响应中暴露的原始审计字段"))
            db.add_all([
                auth.SystemNotification(id="quote-notice", target_user_id=uid, type="internal_quote", target_factory_id="huakang-a",
                    title="报价审核结果", message="整批报价已通过", created_at="2026-12-04T01:00:00Z",
                    payload_json=json.dumps({"quote_id": "quote-public", "event": "whole_quote_approved"})),
                auth.SystemNotification(id="quote-broadcast", target_permission="customer_price:import_internal_quote", type="internal_quote",
                    target_factory_id="huakang-a", target_department="sales-business", title="报价成果可导入", message="限业务部读取的正文",
                    created_at="2026-12-04T01:00:00Z", payload_json=json.dumps({"quote_id": "quote-public", "event": "customer_price_artifact_available"})),
            ])
            db.commit()

            queries = []

            def capture(conn, cursor, statement, parameters, context, executemany):
                if "AS business_events" in statement:
                    queries.append(parameters)

            event.listen(dbm.engine, "before_cursor_execute", capture)
            try:
                snap = svc.snapshot(db, reader, view="todo", sort="latest", limit=1)
            finally:
                event.remove(dbm.engine, "before_cursor_execute", capture)
            item, = snap["items"]
            assert snap["query"]["filtered_total"] == 2
            assert item["reference_label"] == "quote-public" and item["updated_at"] == "2026-12-02T23:00:00+00:00"
            department = importlib.import_module("app.services.internal_quote").SECTION_NAMES["engineering"]
            assert item["latest_activity"] == {"summary": f"审核甲 驳回了{department}报价：补齐模具明细", "actor_name": "审核甲",
                "occurred_at": "2026-12-03T01:00:00+00:00", "kind": "status"}
            assert len(queries) == 1
            params = queries[0].values() if isinstance(queries[0], dict) else queries[0]
            assert "quote-public" in params and "quote-older" not in params and "quote-hidden" not in params
            timeline = svc.events(db, reader, item["id"])["items"]
            assert len([row for row in timeline if "补齐模具明细" in row["summary"]]) == 1
            assert all("原始审计字段" not in row["summary"] for row in timeline)
            notices = svc.snapshot(db, reader, view="info")["items"]
            notice = next(item for item in notices if item["title"] == "报价审核结果")
            broadcast = next(item for item in notices if item["title"] == "报价成果可导入")
            assert broadcast["latest_activity"]["summary"] == "报价成果可导入"
            assert notice["latest_activity"]["summary"] == "整批报价已通过"
            assert notice["updated_at"] == "2026-12-04T01:00:00+00:00"
            no_timeline = actor(uid, permissions=("internal_quote:read", "internal_quote:engineering_edit"))
            fallback = svc.detail(db, no_timeline, item["id"])["latest_activity"]
            assert fallback["actor_name"] == "部门审核甲" and "补齐模具明细" in fallback["summary"]
            assert all(not row["id"].startswith("quote_audit:") for row in svc.events(db, no_timeline, item["id"])["items"])
