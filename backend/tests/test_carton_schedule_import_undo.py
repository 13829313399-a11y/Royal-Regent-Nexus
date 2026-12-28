from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json

import pytest

from test_molding_sample_api import make_client, login_as
from carton_test_data import BASE, _customer, _orders
from test_carton_procurement_api import _create_order, _freeze_carton_time, _workbook_bytes


def weekly_undo_body(client, batch, reason):
    from test_carton_schedule_final_closure import preview_request

    login_as(client, "warehouse_schedule_supervisor")
    preview, body = preview_request(client, batch, reason=reason)
    assert not preview["blockers"], preview
    return body


def audits(client):
    return client.get(f"{BASE}/audit-events", params={"factory_id": "huaxing"}).json()["items"]


def schedule(client, kind="weekly"):
    content = _workbook_bytes(
        ["Reference", "PO.NO", "客名/国家", "产品编号", "产品名称", "数量", "装箱", "验货期（请提前准备好货物）"],
        [[f"MISSING-{i}", f"PO-{i}", "Dickie", f"ITEM-{i}", "排期产品", 1200, "1/60", "8月15日-8月18日"] for i in (1, 2)],
    )
    kwargs = {"params": {"factory_id": "huaxing"}, "files": {"file": ("schedule.xlsx", content)}}
    if kind == "weekly":
        customers = client.get(f"{BASE}/customers", params={"factory_id": "huaxing"}).json()["items"]
        if not any(row["customer_code"] == "DICKIE" for row in customers):
            _customer(client, "Dickie")
        kwargs["data"] = {"customer_code": "DICKIE"}
        # Use the same authorized uploader throughout the withdrawal lifecycle.
        from test_molding_sample_api import ensure_test_user
        from app.db import SessionLocal
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        ensure_test_user("warehouse_schedule_supervisor")
        existing = next((c for c in customers if c["customer_code"] == "DICKIE"), None)
        if existing:
            with SessionLocal() as db:
                db.add(CartonCustomerAssignment(customer_id=existing["id"],
                       user_id="user-warehouse-schedule-supervisor", factory_id="huaxing"))
                db.commit()
    if kind == "weekly":
        login_as(client, "warehouse_schedule_supervisor")
    response = client.post(f"{BASE}/{kind}-imports", **kwargs)
    if kind == "weekly":
        login_as(client, "admin")
    assert response.status_code == 201, response.text
    return response.json(), kwargs


@pytest.mark.parametrize("kind", ["weekly", "inspection"])
def test_schedule_undo_keeps_audit_retires_all_results_and_exceptions_once(monkeypatch, kind):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        _create_order(client)
        login_as(client, "admin")
        original_orders = _orders(client)
        batch, upload = schedule(client, kind)
        exceptions = client.get(f"{BASE}/exceptions", params={"factory_id": "huaxing"}).json()["items"]
        assert len(exceptions) == 2
        body = {"factory_id": "huaxing", "reason": "错误排期整批撤销"}
        if kind == "inspection":
            changed = client.patch(f"{BASE}/exceptions/{exceptions[0]['id']}", json={
                "factory_id": "huaxing", "expected_revision": exceptions[0]["revision"], "status": "IN_PROGRESS",
            })
            assert changed.status_code == 200
        else:
            body = weekly_undo_body(client, batch, body["reason"])
        path = f"{BASE}/imports/{batch['id']}/undo"
        assert client.post(path, json={**body, "factory_id": "huadeng"}).status_code == (403 if kind == "weekly" else 404)
        assert client.post(path, json={**body, "reason": "  x  "}).status_code == 422
        assert client.post(path, json={**body, "row_id": "1"}).status_code == 422
        response = client.post(path, json=body)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "REJECTED"
        assert response.json()["parse_summary"] == batch["parse_summary"]
        assert client.post(path, json=body).status_code == (200 if kind == "weekly" else 409)
        assert client.get(f"{BASE}/exceptions", params={"factory_id": "huaxing"}).json()["total"] == 0
        assert client.get(f"{BASE}/imports/{batch['id']}", params={"factory_id": "huaxing"}).json()["status"] == "REJECTED"
        login_as(client, "admin")
        assert _orders(client) == original_orders
        assert client.get(f"{BASE}/inventory/movements", params={"factory_id": "huaxing"}).json()["items"] == []
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonException
        with SessionLocal() as db:
            for original in exceptions:
                saved = db.get(CartonException, original["id"])
                assert saved.status == "CLOSED"
                assert "整批撤销" in saved.resolution_note
                assert client.patch(f"{BASE}/exceptions/{saved.id}", json={
                    "factory_id": "huaxing", "expected_revision": saved.revision, "status": "OPEN",
                }).status_code == 409
        undo_events = [event for event in audits(client) if event["event_type"] == "SCHEDULE_IMPORT_UNDONE"]
        assert len(undo_events) == 1
        event = undo_events[0]
        assert event["actor_user_id"] and event["detail"]["batch_id"] == batch["id"]
        assert event["detail"]["row_count"] == event["detail"]["exception_count"] == 2
        assert event["detail"]["filename"] == "schedule.xlsx"
        assert event["detail"]["reason"] == body["reason"]
        assert len(event["detail"]["exceptions"]) == 2
        if kind == "weekly":
            from app.models.carton_procurement import CartonImportBatch
            with SessionLocal() as db:
                assert event["detail"]["batch"]["parse_summary"] == json.loads(db.get(CartonImportBatch, batch["id"]).parse_summary_json)
        else:
            assert event["detail"]["batch"]["parse_summary"] == batch["parse_summary"]
        if kind == "weekly":
            login_as(client, "warehouse_schedule_supervisor")
        reimport = client.post(f"{BASE}/{kind}-imports", **upload)
        login_as(client, "admin")
        assert reimport.status_code == 201, reimport.text
        replacement = reimport.json()
        assert replacement["id"] != batch["id"] and replacement["duplicate"] is False
        assert replacement["status"] == "REQUIRES_REVIEW"
        assert replacement["source_sha256"] == batch["source_sha256"]
        assert json.loads(replacement["import_profile"])["reimport_of"] == batch["id"]
        assert replacement["parse_summary"]["reimported_from_batch_id"] == batch["id"]
        assert replacement["parse_summary"]["row_count"] == 2
        assert client.get(f"{BASE}/imports/{batch['id']}", params={"factory_id": "huaxing"}).json() == response.json()
        fresh_exceptions = client.get(f"{BASE}/exceptions", params={"factory_id": "huaxing"}).json()["items"]
        assert len(fresh_exceptions) == 2
        assert {item["source_id"] for item in fresh_exceptions} == {replacement["id"]}
        assert not {item["id"] for item in exceptions} & {item["id"] for item in fresh_exceptions}
        repeat = client.post(f"{BASE}/{kind}-imports", **{**upload, "files": {"file": ("renamed.xlsx", upload["files"]["file"][1])}})
        assert repeat.status_code == 201 and repeat.json()["duplicate"] is True
        assert repeat.json()["id"] == replacement["id"]
        assert client.get(f"{BASE}/exceptions", params={"factory_id": "huaxing"}).json()["items"] == fresh_exceptions
        created_events = [entry for entry in audits(client) if entry["event_type"] == "IMPORT_BATCH_CREATED"]
        assert len(created_events) == 2
        assert next(entry for entry in created_events if entry["entity_id"] == replacement["id"])["detail"]["reimported_from_batch_id"] == batch["id"]
        replacement_body = weekly_undo_body(client, replacement, body["reason"]) if kind == "weekly" else body
        assert client.post(f"{BASE}/imports/{replacement['id']}/undo", json=replacement_body).status_code == 200
        login_as(client, "admin")
        if kind == "weekly":
            login_as(client, "warehouse_schedule_supervisor")
        third = client.post(f"{BASE}/{kind}-imports", **upload).json()
        login_as(client, "admin")
        assert third["id"] not in {batch["id"], replacement["id"]}
        assert third["parse_summary"]["reimported_from_batch_id"] == replacement["id"]
        assert client.post(f"{BASE}/{kind}-imports", **upload).json()["id"] == third["id"]
        assert _orders(client) == original_orders
        assert client.get(f"{BASE}/inventory/movements", params={"factory_id": "huaxing"}).json()["items"] == []
        if kind == "weekly":
            assert client.post(f"{BASE}/imports/{third['id']}/undo",
                               json=weekly_undo_body(client, third, body["reason"])).status_code == 200
            login_as(client, "admin")
            from test_carton_exception_bulk import create_exceptions
            delivery_rows = create_exceptions(client)
            response = client.post(f"{BASE}/imports/{delivery_rows[0]['source_id']}/undo", json=body)
            assert response.status_code == 409


@pytest.mark.parametrize("kind", ["weekly", "inspection"])
def test_concurrent_schedule_reimports_share_one_new_batch(monkeypatch, kind):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        batch, upload = schedule(client, kind)
        body = {"factory_id": "huaxing", "reason": "撤销后重新导入"}
        if kind == "weekly":
            body = weekly_undo_body(client, batch, body["reason"])
        assert client.post(f"{BASE}/imports/{batch['id']}/undo", json=body).status_code == 200
        from app.services import carton_procurement as service
        from app.services import identity_policy
        # Weekly imports acquire IAM before the factory lock. Synchronize
        # before that first exclusive lock, never while one thread holds IAM
        # and waits for another thread which cannot acquire it.
        lock_owner = identity_policy if kind == "weekly" else service
        lock_name = "lock_mutation" if kind == "weekly" else "lock_transaction"
        original_lock = getattr(lock_owner, lock_name)
        barrier = Barrier(2)

        def synchronized_lock(*args, **kwargs):
            barrier.wait(timeout=10)
            return original_lock(*args, **kwargs)

        monkeypatch.setattr(lock_owner, lock_name, synchronized_lock)
        from io import BytesIO
        from fastapi import UploadFile
        from app.db import SessionLocal
        from app.services.auth import AuthContext
        actor = AuthContext("user-admin", "admin", "Admin", (), (), frozenset(), ("huaxing",), ("carton",))

        def reimport(_):
            # Exercise separate request transactions concurrently; the async
            # TestClient endpoint otherwise serializes this synchronous parser.
            with SessionLocal() as db:
                return service.create_import_batch(
                    db, "huaxing", batch["import_type"], UploadFile(filename="schedule.xlsx", file=BytesIO(upload["files"]["file"][1])),
                    upload["files"]["file"][1], actor,
                    json.loads(batch["import_profile"]),
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(reimport, (1, 2)))
        monkeypatch.setattr(lock_owner, lock_name, original_lock)
        assert len({response.id for response in responses}) == 1
        assert sorted(response.duplicate for response in responses) == [False, True]
        assert all(response.parse_summary["reimported_from_batch_id"] == batch["id"] for response in responses)
        assert len([event for event in audits(client) if event["event_type"] == "IMPORT_BATCH_CREATED"]) == 2
        assert client.get(f"{BASE}/exceptions", params={"factory_id": "huaxing"}).json()["total"] == 2


def test_reimport_identity_keeps_factory_customer_and_inspection_options_isolated(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        batch, upload = schedule(client)
        _customer(client, "Other")
        _customer(client, "Dickie", factory="huadeng")
        other_customer = client.post(f"{BASE}/weekly-imports", **{**upload, "data": {"customer_code": "OTHER"}}).json()
        other_factory = client.post(f"{BASE}/weekly-imports", **{**upload, "params": {"factory_id": "huadeng"}}).json()
        assert client.post(f"{BASE}/imports/{batch['id']}/undo",
                           json=weekly_undo_body(client, batch, "撤销当前客户排期")).status_code == 200
        login_as(client, "admin")
        replacement = client.post(f"{BASE}/weekly-imports", **upload).json()
        assert replacement["id"] != batch["id"]
        for kwargs, original in (({**upload, "data": {"customer_code": "OTHER"}}, other_customer),
                                 ({**upload, "params": {"factory_id": "huadeng"}}, other_factory)):
            repeat = client.post(f"{BASE}/weekly-imports", **kwargs)
            assert repeat.status_code == 201 and repeat.json()["duplicate"] is True
            assert repeat.json()["id"] == original["id"]
        inspection, inspection_upload = schedule(client, "inspection")
        different_options = {**inspection_upload, "params": {"factory_id": "huaxing", "advance_days": 5}}
        option_batch = client.post(f"{BASE}/inspection-imports", **different_options).json()
        assert option_batch["id"] != inspection["id"]
        assert client.post(f"{BASE}/imports/{inspection['id']}/undo", json={
            "factory_id": "huaxing", "reason": "撤销查货提醒批次",
        }).status_code == 200
        assert client.post(f"{BASE}/inspection-imports", **inspection_upload).json()["id"] != inspection["id"]
        assert client.post(f"{BASE}/inspection-imports", **different_options).json()["id"] == option_batch["id"]


@pytest.mark.parametrize("scope", ["missing", "foreign", "denied"])
def test_undo_requires_factory_scoped_write_permission(monkeypatch, scope):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        batch, _ = schedule(client)
        from app.services.auth import AuthContext, AuthGrantContext, AuthOverrideContext, get_current_user
        permissions = frozenset({"carton_procurement:order_write", "carton_procurement:import"})
        grants = () if scope == "missing" else (AuthGrantContext("role", "Role", "huadeng" if scope == "foreign" else "huaxing", "carton", permissions),)
        overrides = tuple(AuthOverrideContext(p, p, "deny", "huaxing", "carton") for p in permissions) if scope == "denied" else ()
        actor = AuthContext("operator", "operator", "Operator", (), (), permissions,
                            ("huaxing",), ("carton",), grants=grants, overrides=overrides)
        client.app.dependency_overrides[get_current_user] = lambda: actor
        assert client.post(f"{BASE}/imports/{batch['id']}/undo", json={"factory_id": "huaxing", "reason": "错误排期整批撤销"}).status_code == 403
        client.app.dependency_overrides.clear()
        assert not any(event["event_type"] == "SCHEDULE_IMPORT_UNDONE" for event in audits(client))


def test_concurrent_undo_executes_once(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        batch, _ = schedule(client)
        path = f"{BASE}/imports/{batch['id']}/undo"
        payload = weekly_undo_body(client, batch, "错误排期整批撤销")
        from app.services import carton_procurement as service
        entry = "undo_schedule_import"
        original = getattr(service, entry)
        barrier = Barrier(2)

        def concurrent_entry(*args, **kwargs):
            # Meet before either request acquires a transaction or factory lock.
            barrier.wait(timeout=10)
            return original(*args, **kwargs)

        monkeypatch.setattr(service, entry, concurrent_entry)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.post(path, json=payload), (1, 2)))
        assert sorted(response.status_code for response in responses) == [200, 200], [r.text for r in responses]
