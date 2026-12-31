"""Automatic handoff preserves warehouse demand and the source permission boundary."""
import asyncio
from io import BytesIO

import pytest
from openpyxl import Workbook

from test_molding_sample_api import make_client, login_as
from test_carton_item_schedule import workbook, source_row, _prepare_schedule_customer

URL = "/api/customer-orders/dickie/warehouse-schedule"
BASE = "/api/carton-procurement"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")


def warehouse_counts():
    from sqlalchemy import func, select
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch

    with SessionLocal() as db:
        batches = db.scalar(select(func.count()).select_from(CartonImportBatch))
        audits = dict(db.execute(select(CartonAuditEvent.event_type, func.count())
            .where(CartonAuditEvent.event_type.in_(("BUSINESS_SCHEDULE_SYNCED", "IMPORT_BATCH_CREATED")))
            .group_by(CartonAuditEvent.event_type)).all())
    return batches, audits


def retry_token(client, content, *, factory="huaxing", customer="dickie", filename="business.xlsx", received_at=None):
    """Issue a trusted proof for focused downstream tests that start with a finished workbook."""
    from types import SimpleNamespace
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models.auth import AuthSession
    from app.services.auth import SESSION_COOKIE_NAME, hash_session_token
    from app.services import customer_order_carton_schedule as handoff

    cookie = client.cookies[SESSION_COOKIE_NAME]
    with SessionLocal() as db:
        session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_session_token(cookie)))
        request = SimpleNamespace(state=SimpleNamespace(auth_session_id=session.id))
        actor = SimpleNamespace(id=session.user_id)
        return handoff._issue_retry_token(actor, request, {"factory_id": factory, "customer_code": customer},
            filename, content, received_at or handoff.order_request_started_at())


def upload(client, content, factory="huaxing", *, customer="dickie", token=None, received_at=None,
           filename="business.xlsx"):
    token = token or retry_token(client, content, factory=factory, customer=customer,
                                 filename=filename, received_at=received_at)
    return client.post(f"/api/customer-orders/{customer}/warehouse-schedule",
        data={"factory_id": factory, "retry_token": token}, files={"schedule_file": (filename, content)})


def test_real_upload_retry_change_and_existing_purchase_are_preserved(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from test_carton_procurement_api import _order_payload, _submit_order
        created = client.post(BASE + "/orders", json=_order_payload())
        assert created.status_code == 201, created.text
        purchase = _submit_order(client, created.json())
        first = upload(client, workbook([source_row()]))
        assert first.status_code == 200, first.text
        assert not first.json()["duplicate"]
        # Reuse the exact uploaded bytes; Excel ZIP timestamps can differ.
        content = workbook([source_row(qty=400)])
        changed = upload(client, content)
        assert changed.status_code == 200, changed.text
        retry = upload(client, content)
        assert retry.status_code == 200 and retry.json()["duplicate"], retry.text
        assert retry.json()["batch_id"] == changed.json()["batch_id"]
        from app.services import carton_procurement as carton
        monkeypatch.setattr(carton, "business_today", lambda: "2026-10-29")
        next_day = upload(client, content)
        assert next_day.status_code == 200 and next_day.json()["batch_id"] == changed.json()["batch_id"]
        stale = upload(client, workbook([source_row()]))
        assert stale.status_code == 409, stale.text
        batch = client.get(BASE + f"/imports/{changed.json()['batch_id']}", params={"factory_id": "huaxing"}).json()
        assert batch["parse_summary"]["business_source"]["source_kind"] == "GENERATED"
        customer = next(row for row in client.get(BASE + "/customers", params={"factory_id": "huaxing"}).json()["items"]
                        if row["business_customer_code"] == "dickie")
        assert batch["parse_summary"]["schedule_customer"]["customer_code"] == customer["customer_code"]
        assert batch["parse_summary"]["rows"][0]["schedule_change"] not in {"NEW", "UNCHANGED"}
        orders = client.get(BASE + "/orders", params={"factory_id": "huaxing"}).json()
        assert orders["total"] == 1
        assert orders["items"][0]["id"] == purchase["id"]
        from app.services import customer_order_carton_schedule as handoff
        monkeypatch.setattr(handoff, "order_request_started_at", lambda: "2099-01-02T00:00:00.000000+00:00")
        later_duplicate = upload(client, content)
        assert later_duplicate.status_code == 200 and later_duplicate.json()["duplicate"]
        monkeypatch.setattr(handoff, "order_request_started_at", lambda: "2099-01-01T00:00:00.000000+00:00")
        older_slow_request = upload(client, workbook([source_row(qty=500)]))
        assert older_slow_request.status_code == 409, older_slow_request.text


def test_sales_only_permission_can_sync_without_procurement_write(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        profile = login_as(client, "huaxing_molding_a_sales")
        assert "carton_procurement:import" not in profile["permissions"]
        assert "customer_order:export" in profile["permissions"]
        response = upload(client, workbook([source_row()]))
        assert response.status_code == 200, response.text
        assert client.post(BASE + "/weekly-imports", params={"factory_id": "huaxing"},
            data={"customer_code": "DICKIE"}, files={"file": ("warehouse.xlsx", workbook([source_row()]))}).status_code == 403
        assert upload(client, workbook([source_row()]), factory="huakang-a").status_code in {400, 403}
        login_as(client, "warehouse_keeper")
        assert upload(client, workbook([source_row()])).status_code == 403


def test_only_exact_unique_name_is_reused_instead_of_a_conflicting_code(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonCustomer
        from sqlalchemy import select
        with SessionLocal() as db:
            db.scalar(select(CartonCustomer).where(CartonCustomer.factory_id == "huaxing", CartonCustomer.customer_code == "DICKIE")).customer_name = "Code owner"
            db.commit()
        other = client.post(BASE + "/customers", json=dict(factory_id="huaxing", customer_code="OTHER", customer_name="Dickie"))
        assert other.status_code == 201, other.text
        assert upload(client, workbook([source_row()])).status_code == 200
        rows = client.get(BASE + "/customers", params={"factory_id": "huaxing"}).json()["items"]
        business = next(row for row in rows if row["business_customer_code"] == "dickie")
        assert business["customer_code"] == "OTHER"


def test_revoked_original_session_after_parsing_writes_nothing(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from app.services import customer_order_carton_schedule as handoff
        real = handoff.run_order_job
        async def revoke(*args, **kwargs):
            parsed = await real(*args, **kwargs)
            from app.db import SessionLocal
            from app.models.auth import AuthSession
            from sqlalchemy import update
            with SessionLocal() as db:
                db.execute(update(AuthSession).values(status="revoked")); db.commit()
            return parsed
        monkeypatch.setattr(handoff, "run_order_job", revoke)
        assert upload(client, workbook([source_row()])).status_code == 401
        login_as(client, "admin")
        assert client.get(BASE + "/imports", params={"factory_id": "huaxing"}).json()["total"] == 0


def test_declared_coverage_remains_incremental_and_absence_does_not_cancel(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        assert client.post(BASE + "/customers/business-sync", params={"factory_id": "huaxing"}).status_code == 200
        business = next(row for row in client.get(BASE + "/customers", params={"factory_id": "huaxing"}).json()["items"]
                        if row["business_customer_code"] == "dickie")
        baseline = client.post(BASE + "/weekly-imports", params={"factory_id": "huaxing"},
            data=dict(customer_code=business["customer_code"], scope_mode="FULL", as_of_date="2026-07-01",
                coverage_start="2026-09-01", coverage_end="2026-09-30", full_scope_confirmed="true"),
            files={"file": ("full.xlsx", workbook([source_row(contract="A"), source_row(contract="B")]))})
        assert baseline.status_code == 201, baseline.text
        result = upload(client, workbook([source_row(contract="A")]))
        assert result.status_code == 200, result.text
        batch = client.get(BASE + f"/imports/{result.json()['batch_id']}", params={"factory_id": "huaxing"}).json()
        scope = batch["parse_summary"]["schedule_coverage"]
        assert scope["scope_mode"] == "INCREMENTAL" and not scope["missing_rows"]


def test_isolated_parser_supports_encrypted_output_and_rejects_invalid_sources():
    from app.services.customer_order_carton_schedule import parse_business_schedule
    from app.services.customer_order_buzzbee import _encrypt_schedule
    from app.services.customer_order_jobs import run_order_job
    parsed = asyncio.run(run_order_job(parse_business_schedule, "encrypted.xlsx", _encrypt_schedule(workbook([source_row()]))))
    assert parsed["rows"][0]["contract_no"] == "53135"
    stream = BytesIO(); book = Workbook(); book.save(stream)
    with pytest.raises(Exception):
        asyncio.run(run_order_job(parse_business_schedule, "empty.xlsx", stream.getvalue()))


def test_large_schedule_manual_background_retry_and_automatic_handoff(monkeypatch):
    from zipfile import ZipFile, ZIP_STORED
    from types import SimpleNamespace
    import json
    stream = BytesIO(workbook([source_row()]))
    # A real ZIP member keeps the workbook valid while exceeding the old 20 MiB limit.
    with ZipFile(stream, "a") as archive:
        archive.writestr("large-test-resource.bin", b"x" * (20 * 1024 * 1024), compress_type=ZIP_STORED)
    content = stream.getvalue()
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        client.post(BASE + "/customers/business-sync", params={"factory_id": "huaxing"}).raise_for_status()
        customer = next(r for r in client.get(BASE + "/customers", params={"factory_id": "huaxing"}).json()["items"]
                        if r["business_customer_code"] == "dickie")
        manual = client.post(BASE + "/weekly-imports", params={"factory_id": "huaxing"},
            data={"customer_code": customer["customer_code"]}, files={"file": ("large.xlsx", content)})
        assert manual.status_code == 201, manual.text
        assert manual.json()["source_size_bytes"] == len(content)
        retry = upload(client, content)
        assert retry.status_code == 200, retry.text
        again = upload(client, content)
        assert again.status_code == 200 and again.json()["duplicate"], again.text
        # Exercise the background-entry transport; completion uses the same persistence guard.
        from app.api import carton_procurement_imports as api
        captured = {}
        def start(owner, factory, operation, args, metadata):
            captured.update(kind=args[0], size=len(args[2]))
            return {"id": "test-job", "status": "PROCESSING"}
        monkeypatch.setattr(api.file_jobs, "start_job", start)
        job = client.post(BASE + "/file-jobs/imports", params={"factory_id": "huaxing", "import_type": "WEEKLY_SCHEDULE"},
            data={"customer_code": customer["customer_code"]}, files={"file": ("large.xlsx", content)})
        assert job.status_code == 202, job.text
        assert captured == {"kind": "WEEKLY_SCHEDULE", "size": len(content)}
        from app.db import SessionLocal
        from app.services import customer_order_carton_schedule as handoff
        from app.services import auth
        from app.models.auth import AuthUser
        from sqlalchemy import select
        from app.models.carton_procurement import CartonImportBatch
        with SessionLocal() as db:
            user = auth.build_auth_context(db, db.scalar(select(AuthUser).where(AuthUser.username == "admin")))
            monkeypatch.setattr(auth, "get_current_user", lambda request, session: user)
            result = asyncio.run(handoff.sync_report(db, user, SimpleNamespace(),
                {"factory_id": "huaxing", "customer_code": "dickie"}, "large.xlsx", content, "GENERATED"))
            assert result["status"] == "SUCCESS", result
            batch = db.get(CartonImportBatch, result["batch_id"])
            assert batch.source_size_bytes == len(content)
            assert json.loads(batch.parse_summary_json)["rows"][0]["contract_no"] == "53135"
        rejected = client.post(BASE + "/receipt-imports", params={"factory_id": "huaxing"},
            files={"file": ("large.xlsx", content)})
        assert rejected.status_code == 413 and "20 MB" in rejected.text
        different_bytes = upload(client, content + b"extra", token=retry_token(client, content))
        assert different_bytes.status_code == 422 and "正式定稿不一致" in different_bytes.text


def assert_generated_proof(client, *, batch_id, factory, source, output=None, action):
    """Read the durable warehouse receipt, not only the HTTP success flag."""
    import json
    from hashlib import sha256
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
    from app.models.customer_order_ledger import OrderLedgerSource

    with SessionLocal() as db:
        batch = db.get(CartonImportBatch, batch_id)
        summary = json.loads(batch.parse_summary_json)
        evidence = summary["business_source"]
        actual_digest = evidence.get("output_sha256")
        assert evidence["source_schedule_sha256"] == sha256(source).hexdigest()
        assert evidence["generation_action"] == action
        assert actual_digest == batch.source_sha256
        if output is not None:
            assert actual_digest == sha256(output).hexdigest()
        receipt = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.entity_id == batch_id, CartonAuditEvent.event_type == "IMPORT_BATCH_CREATED"))
        assert json.loads(receipt.detail_json)["business_source"] == evidence
        archived = db.scalar(select(OrderLedgerSource).where(OrderLedgerSource.factory_id == factory,
            OrderLedgerSource.customer_code == summary["schedule_customer"]["customer_code"],
            OrderLedgerSource.sha256 == actual_digest, OrderLedgerSource.kind == "carton-weekly-original"))
        assert archived and sha256(archived.content).hexdigest() == actual_digest
        return archived.content


def test_real_export_and_ledger_retry_publish_the_same_formal_version(monkeypatch, tmp_path):
    from urllib.parse import unquote
    import json
    from test_customer_order_goliath import european_po, po, template
    with make_client(monkeypatch) as client:
        from app.services import customer_order_jobs
        monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "order-job.lock")
        login_as(client, "admin")
        source = template()
        files = [("po_files", ("order.pdf", po())), ("schedule_file", ("schedule.xlsx", source))]
        data = dict(factory_id="huadeng", received_date="2026-09-07")
        before = warehouse_counts()
        preview = client.post("/api/customer-orders/goliath/preview-batch", data=data, files=files)
        assert preview.status_code == 200, preview.text
        result = preview.json()
        assert warehouse_counts() == before
        assert "warehouse_sync" not in result
        output = client.post("/api/customer-orders/goliath/export-batch", data={**data, "confirmed": "true",
            "preview_fingerprint": result["preview_fingerprint"]}, files=files)
        assert output.status_code == 200, output.text[:300] if output.status_code != 200 else ""
        sync = json.loads(unquote(output.headers["x-warehouse-sync"]))
        assert sync["status"] == "SUCCESS", sync
        assert_generated_proof(client, batch_id=sync["batch_id"], factory="huadeng", source=source,
                               output=output.content, action="EXPORT")
        latest = client.get(BASE + f"/imports/{sync['batch_id']}", params={"factory_id": "huadeng"}).json()
        assert any(row["contract_no"] == "T_10130-PHK26_00694" for row in latest["parse_summary"]["rows"])
        from app.services.customer_order_carton_schedule import parse_business_schedule
        assert all(row["contract_no"] != "T_10130-PHK26_00694" for row in parse_business_schedule("source.xlsx", source)["rows"])
        assert client.get(BASE + "/orders", params={"factory_id": "huadeng"}).json()["total"] == 0
        from app.db import Base, engine
        # Rehearse against isolated ledger tables, never upgrade the local business DB.
        Base.metadata.create_all(bind=engine, tables=[table for name, table in Base.metadata.tables.items() if name.startswith("order_ledger_")])
        from base64 import b64decode
        from hashlib import sha256
        from fastapi import HTTPException
        from sqlalchemy import func, select
        from app.db import SessionLocal
        from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerVersion
        from app.services import customer_order_carton_schedule as handoff

        payloads = []
        real_synchronize = handoff.synchronize

        async def fail_initial_save(*args, **kwargs):
            if not kwargs.get("retry"):
                payloads.append((sha256(args[6]).hexdigest(), kwargs["received_at"]))
                raise HTTPException(422, "隔离测试：需要人工重试")
            assert payloads == [(sha256(args[6]).hexdigest(), kwargs["received_at"])]
            return await real_synchronize(*args, **kwargs)

        monkeypatch.setattr(handoff, "synchronize", fail_initial_save)
        ledger_files = [("po_files", ("europe.pdf", european_po())), ("schedule_file", ("schedule.xlsx", source))]
        ledger_preview = client.post("/api/customer-orders/goliath/preview-batch", data=data, files=ledger_files)
        assert ledger_preview.status_code == 200, ledger_preview.text
        pre_save = warehouse_counts()
        saved = client.post("/api/customer-order-ledger/imports/goliath", data={**data, "confirmed": "true",
            "preview_fingerprint": ledger_preview.json()["preview_fingerprint"]}, files=ledger_files)
        assert saved.status_code == 200, saved.text
        save = saved.json()
        assert save["created_count"] == 1
        assert save["warehouse_sync"]["status"] == "ERROR"
        assert warehouse_counts() == pre_save
        retry_file = save["warehouse_retry_file"]
        content = b64decode(retry_file["content_base64"])
        token = save["warehouse_sync"]["retry_token"]
        # The receipt is signed over the original as well as generated bytes.
        from base64 import urlsafe_b64decode, urlsafe_b64encode
        proof, signature = token.split(".")
        claims = json.loads(urlsafe_b64decode(proof))
        assert claims["source_schedule_sha256"] == sha256(source).hexdigest()
        assert claims["sha256"] == claims["output_sha256"] == sha256(content).hexdigest()
        assert claims["generation_action"] == "LEDGER_SAVE"
        altered = {**claims, "source_schedule_sha256": "ab" * 32}
        forged = urlsafe_b64encode(json.dumps(altered).encode()).decode() + "." + signature
        assert upload(client, content, factory="huadeng", customer="goliath", token=forged).status_code == 403
        assert warehouse_counts() == pre_save
        assert saved.headers["cache-control"] == "private, no-store"
        retry = upload(client, content, factory="huadeng", customer="goliath", token=token,
            filename=retry_file["file_name"])
        assert retry.status_code == 200, retry.text
        assert not retry.json()["duplicate"]
        assert_generated_proof(client, batch_id=retry.json()["batch_id"], factory="huadeng", source=source,
                               output=content, action="LEDGER_SAVE")
        after = warehouse_counts()
        assert after[0] == pre_save[0] + 1
        page = client.get(BASE + "/schedule-summary", params={"factory_id": "huadeng"}).json()
        orders = {item["contract_no"]: (item["quantity"], item["batch_id"]) for item in page["items"]}
        assert orders["T_10130-PHK26_00694"] == (16000, sync["batch_id"])
        assert orders["T_10130-PEU25_00642"] == (30000, retry.json()["batch_id"])
        repeated = upload(client, content, factory="huadeng", customer="goliath", token=token)
        assert repeated.status_code == 200 and repeated.json()["duplicate"]
        assert warehouse_counts() == after
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(OrderLedgerLine)) == 1
            assert db.scalar(select(func.count()).select_from(OrderLedgerVersion)) == 1

def test_all_five_previews_leave_carton_batches_and_sync_events_unchanged(monkeypatch):
    from copy import deepcopy
    from test_customer_order_goliath import po, template

    with make_client(monkeypatch) as client:
        from app.api import customer_order as api
        login_as(client, "admin")
        # Use a populated, publishable worker result. Each endpoint still
        # goes through real authentication and the real warehouse handoff.
        preview = api._create_mapped_customer_preview(customer_code="goliath", factory_id="huadeng",
            received_date="2026-09-07", po_files=[("order.pdf", po())], schedule_file_name="source.xlsx",
            schedule_content=template())

        async def parsed_preview(_worker, *, db, customer_code, factory_id, **kwargs):
            return {**deepcopy(preview), "customer_code": customer_code, "factory_id": factory_id}

        monkeypatch.setattr(api, "run_schedule_job", parsed_preview)
        from sqlalchemy import select
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.services.auth import build_auth_context
        from app.services import customer_order_carton_schedule as handoff

        async def inline(fn, *args, **kwargs):
            return fn(*args)

        monkeypatch.setattr(handoff, "run_order_job", inline)
        source = workbook([source_row()])
        # Match a previously published workbook so old previews exercise both
        # append-only sync audit and new import-batch writes.
        with SessionLocal() as db:
            actor = build_auth_context(db, db.scalar(select(AuthUser).where(AuthUser.username == "admin")))
            asyncio.run(handoff.synchronize(db, actor, "huaxing", "buzzbee", api.CUSTOMER_NAMES["buzzbee"],
                "source.xlsx", source, "GENERATED", refresh_actor=lambda: actor))
        before = warehouse_counts()
        counts_after_each = []
        replies = []
        po_payloads = {"xlsx": template(), "pdf": po()}
        for customer, factory, route, field, suffix in (
            ("buzzbee", "huaxing", "preview", "po_file", "xlsx"),
            ("buzzbee", "huaxing", "preview-batch", "po_files", "xlsx"),
            ("dickie", "huaxing", "preview-batch", "po_files", "pdf"),
            ("caixing", "huaxing", "preview-batch", "po_files", "pdf"),
            ("goliath", "huadeng", "preview-batch", "po_files", "pdf"),
        ):
            result = client.post(f"/api/customer-orders/{customer}/{route}",
                data={"factory_id": factory, "received_date": "2026-09-07"},
                files=[(field, (f"po.{suffix}", po_payloads[suffix])),
                       ("schedule_file", ("source.xlsx", source))])
            assert result.status_code == 200, result.text
            assert result.json()["preview_fingerprint"]
            replies.append(result.json())
            counts_after_each.append(warehouse_counts())
        assert counts_after_each == [before] * 5
        assert all("warehouse_sync" not in reply for reply in replies)


def test_only_original_session_and_exact_formal_file_can_retry(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        content = workbook([source_row()])
        before = warehouse_counts()
        for kind in ("UPLOADED", "GENERATED"):
            legacy = client.post(URL, data={"factory_id": "huaxing", "source_kind": kind},
                files={"schedule_file": ("draft.xlsx", content)})
            assert legacy.status_code == 422
        token = retry_token(client, content)
        assert upload(client, content, token=token + "a").status_code == 403
        assert upload(client, content, token=token, customer="buzzbee").status_code == 403
        other_factory = retry_token(client, content, customer="360", factory="huaxing")
        assert upload(client, content, token=other_factory, customer="360", factory="huakang-a").status_code == 403
        assert upload(client, workbook([source_row(qty=99)]), token=token).status_code == 422
        login_as(client, "huaxing_molding_a_sales")
        assert upload(client, content, token=token).status_code == 403
        login_as(client, "admin")
        assert upload(client, content, token=token).status_code == 403
        assert warehouse_counts() == before


def test_delayed_first_retry_is_stale_and_small_formal_update_keeps_every_other_identity(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from app.services import customer_order_carton_schedule as handoff

        async def inline(fn, *args, **kwargs):
            return fn(*args)

        monkeypatch.setattr(handoff, "run_order_job", inline)
        start = "2026-09-07T08:00:00.000000+00:00"
        a_time = "2026-09-07T08:10:00.000000+00:00"
        b_time = "2026-09-07T08:20:00.000000+00:00"
        original = upload(client, workbook([source_row(contract="SHARED", qty=100),
            source_row(contract="OLD-DICKIE", qty=40)]), received_at=start)
        other = upload(client, workbook([source_row(contract="SHARED", qty=80),
            source_row(contract="OLD-BUZZBEE", qty=70)]), customer="buzzbee", received_at=start)
        assert original.status_code == other.status_code == 200, (original.text, other.text)
        old_version = workbook([source_row(contract="SHARED", qty=120)])
        delayed_token = retry_token(client, old_version, received_at=a_time)
        newer = upload(client, workbook([source_row(contract="SHARED", qty=150),
            source_row(contract="NEW-DICKIE", qty=20)]), received_at=b_time)
        assert newer.status_code == 200, newer.text
        before_retry = warehouse_counts()
        rejected = upload(client, old_version, token=delayed_token)
        assert rejected.status_code == 409 and "已有更新" in rejected.text
        assert warehouse_counts() == before_retry
        page = client.get(BASE + "/schedule-summary", params={"factory_id": "huaxing"}).json()
        assert len(page["items"]) == 5
        actual = {(item["contract_no"], item["batch_id"]): item["quantity"]
                  for item in page["items"]}
        assert actual == {
            ("SHARED", newer.json()["batch_id"]): 150,
            ("NEW-DICKIE", newer.json()["batch_id"]): 20,
            ("OLD-DICKIE", original.json()["batch_id"]): 40,
            ("SHARED", other.json()["batch_id"]): 80,
            ("OLD-BUZZBEE", other.json()["batch_id"]): 70,
        }


def test_withdrawn_upload_keeps_sync_watermark_and_allows_new_formal_retry(monkeypatch):
    from test_carton_schedule_final_closure import persist, preview_request
    from test_carton_schedule_summary import row

    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from app.services import customer_order_carton_schedule as handoff

        async def inline(fn, *args, **kwargs):
            return fn(*args)

        monkeypatch.setattr(handoff, "run_order_job", inline)
        accepted = "2026-09-07T08:20:00.000000+00:00"
        history = persist(client, [row(99, customer="DICKIE", contract_no="OLD-PREVIEW")],
            schedule_customer={"customer_code":"DICKIE", "customer_name":"Dickie"},
            business_source={"system":"CUSTOMER_ORDER_CENTER", "source_kind":"UPLOADED", "received_at":accepted})
        login_as(client, "warehouse_schedule_supervisor")
        preview, payload = preview_request(client, history)
        assert not preview["blockers"], preview
        result = client.post(f"{BASE}/imports/{history['id']}/undo", json=payload)
        assert result.status_code == 200, result.text
        login_as(client, "admin")
        delayed = workbook([source_row(contract="DELAYED-BEFORE-WITHDRAWAL", qty=20)])
        response = upload(client, delayed, received_at="2026-09-07T08:10:00.000000+00:00")
        assert response.status_code == 409 and "已有更新" in response.text
        formal = workbook([source_row(contract="CONFIRMED-AFTER-WITHDRAWAL", qty=40)])
        response = upload(client, formal, received_at="2026-09-07T08:30:00.000000+00:00")
        assert response.status_code == 200, response.text
        rows = client.get(BASE + "/schedule-summary", params={"factory_id":"huaxing"}).json()["items"]
        assert [item["contract_no"] for item in rows] == ["CONFIRMED-AFTER-WITHDRAWAL"]



def test_latest_original_bytes_follow_accepted_duplicate_and_remain_factory_scoped(monkeypatch, tmp_path):
    import json
    from hashlib import sha256
    from openpyxl import load_workbook
    from sqlalchemy import select

    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        from app.services import customer_order_jobs
        monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "order-job.lock")
        original = workbook([source_row()])
        retitled = load_workbook(BytesIO(original))
        retitled.properties.title = "不同文件摘要、同一排期明细"
        same_rows = BytesIO()
        retitled.save(same_rows)
        next_bytes = same_rows.getvalue()
        assert sha256(next_bytes).hexdigest() != sha256(original).hexdigest()
        first = upload(client, original, filename="first.xlsx")
        assert first.status_code == 200, first.text
        second = upload(client, next_bytes, filename="current.xlsx")
        assert second.status_code == 200 and second.json()["duplicate"], second.text
        assert second.json()["batch_id"] == first.json()["batch_id"]
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
        with SessionLocal() as db:
            batch = db.get(CartonImportBatch, first.json()["batch_id"])
            assert batch.source_sha256 == sha256(original).hexdigest()
            event = db.scalar(select(CartonAuditEvent).where(
                CartonAuditEvent.factory_id == "huaxing", CartonAuditEvent.entity_id == batch.id,
                CartonAuditEvent.event_type == "BUSINESS_SCHEDULE_SYNCED"
            ).order_by(CartonAuditEvent.sequence.desc()))
            accepted = json.loads(event.detail_json)
            assert accepted["output_sha256"] == sha256(next_bytes).hexdigest()
            assert accepted["business_customer_code"] == "dickie"
            assert accepted["semantic_sha256"] == json.loads(batch.parse_summary_json)["business_source"]["semantic_sha256"]
        params = {"factory_id": "huaxing", "customer_code": "DICKIE"}
        response = client.get(BASE + "/schedule-summary/original", params=params)
        assert response.status_code == 200, response.text
        assert response.content == next_bytes and "current.xlsx" in response.headers["content-disposition"]
        assert client.get(BASE + "/schedule-summary/original", params=dict(params, customer_code="OTHER")).status_code == 404
        login_as(client, "huaxing_molding_a_sales")
        assert client.get(BASE + "/schedule-summary/original", params=params).status_code == 403



def test_hidden_examples_stay_in_scoped_original(monkeypatch):
    from openpyxl import load_workbook
    from test_molding_sample_api import ensure_test_user

    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        book = load_workbook(BytesIO(workbook([source_row(contract="CTR-2608-001")])))
        book["子弹枪ITEM表"].cell(3, 12, "备注")
        book["子弹枪ITEM表"].cell(4, 12, "模拟数据：首单")
        file = BytesIO()
        book.save(file)
        assert upload(client, file.getvalue()).status_code == 200

        ensure_test_user("warehouse_keeper")
        ensure_test_user("carton_warehouse")
        factory = {"factory_id": "huaxing"}
        customer_scope = dict(factory, customer_code="DICKIE")
        from sqlalchemy import delete, select
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        from app.models.carton_procurement import CartonCustomer

        with SessionLocal() as db:
            customer = db.scalar(select(CartonCustomer).where(
                CartonCustomer.factory_id == "huaxing", CartonCustomer.customer_code == "DICKIE"))
            owner = db.scalar(select(AuthUser).where(AuthUser.username == "warehouse_keeper"))
            db.execute(delete(CartonCustomerAssignment).where(CartonCustomerAssignment.customer_id == customer.id))
            db.add(CartonCustomerAssignment(factory_id="huaxing", customer_id=customer.id, user_id=owner.id))
            db.commit()
        summary = BASE + "/schedule-summary"
        original = BASE + "/schedule-summary/original"
        login_as(client, "admin")
        assert client.get(summary, params=factory).json()["counts"]["ALL"] == 0
        assert client.get(original, params=customer_scope).content == file.getvalue()
        login_as(client, "carton_warehouse")
        assert client.get(summary, params=factory).status_code == 200
        assert client.get(original, params=customer_scope).status_code == 403
        login_as(client, "warehouse_keeper")
        assert client.get(original, params=customer_scope).content == file.getvalue()

def test_huadeng_history_and_ledger_are_independent_and_read_only(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import Base, SessionLocal, engine
        from app.models.customer_order_ledger import OrderLedgerLine as Line
        from app.api import customer_order_ledger
        from fastapi import HTTPException
        login_as(client, "admin")
        Base.metadata.create_all(bind=engine, tables=[Line.__table__])
        sheet = workbook([source_row(kind, contract) for kind, contract in [
            ("补充合同", "C1"), ("已恢复订单", "C2"), ("", "C3"), ("正单", "C4")]])
        received = upload(client, sheet, "huadeng", customer="goliath")
        assert received.status_code == 200, received.text
        with SessionLocal() as db:
            for code in ("C1", "C4", "C5"):
                db.add(Line(id=code, identity_key=code, factory_id="huadeng", customer_code="goliath",
                    customer_name="Goliath", reference_no=code, product_no="0040220-1", quantity=360,
                    data=dict(contract_no=code, reference_no="", requested_ship_date="2026-09-17", po_no="0989551378"),
                    created_at="2026-09-01", updated_at="2026-09-01"))
            db.commit()
        before = warehouse_counts()
        url = BASE + "/schedule-summary/handoff-check"
        params = dict(factory_id="huadeng", start="2026-09-17", end="2026-09-17")
        ledger = client.get(url, params=dict(params, status="ALL"))
        assert ledger.status_code == 200, ledger.text
        assert ledger.headers["cache-control"] == "private, no-store"
        assert all(row["source_reference"] == "" for row in ledger.json()["items"])
        assert {r["contract_no"]: r["status"] for r in ledger.json()["items"]} == {
            "C1": "CHECK", "C4": "OK", "C5": "MISSING"}
        def deny(*args):
            raise HTTPException(403, "denied")
        monkeypatch.setattr(customer_order_ledger, "authorize", deny)
        assert client.get(url, params=params).status_code == 403
        params["source"] = "WAREHOUSE"
        result = client.get(url, params=params).json()
        assert [r["contract_no"] for r in result["items"]] == ["C1", "C2", "C3"]
        assert result["items"][0]["source_row"] == 4
        assert client.get(url, params=dict(params, search="补充")).json()["total"] == 1
        assert client.get(url, params=dict(params, offset=1, limit=1)).json()["items"][0]["contract_no"] == "C2"
        assert client.get(url, params=dict(params, end="2026-09-16")).status_code == 422
        assert client.get(url, params=dict(params, factory_id="huaxing")).status_code == 404
        assert warehouse_counts() == before


@pytest.mark.parametrize("factory,status,revoked,attempts,expected", [
    ("huadeng", 503, False, 2, "SUCCESS"), ("huadeng", 409, False, 1, "ERROR"),
    ("huaxing", 503, False, 1, "ERROR"), ("huadeng", 503, True, 1, "ERROR"),
    ("huadeng", 502, False, 3, "ERROR")])
def test_only_huadeng_retries_same_authenticated_intent(monkeypatch, factory, status, revoked, attempts, expected):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.services import auth, customer_order_carton_schedule as service
    actor = SimpleNamespace(id="sales")
    request = SimpleNamespace(state=SimpleNamespace(auth_session_id="session"))
    sent = []
    def refresh(*args):
        if revoked:
            request.state.auth_session_id = "another"
        return actor
    async def deliver(*args, **kwargs):
        sent.append((args[6], kwargs["received_at"], kwargs["retry"]))
        if len(sent) == 1 or status == 502:
            raise HTTPException(status, "busy")
        assert kwargs["refresh_actor"]() is actor
        return {"duplicate": True}
    monkeypatch.setattr(service, "synchronize", deliver)
    monkeypatch.setattr(service, "authorize_sales", lambda *args: None)
    monkeypatch.setattr(auth, "get_current_user", refresh)
    answer = asyncio.run(service.sync_report(SimpleNamespace(rollback=lambda: None), actor, request,
        dict(factory_id=factory, customer_code="goliath"), "sheet.xlsx", b"abc", "UPLOADED"))
    assert answer["status"] == expected
    assert len(sent) == attempts
    assert sent == [(b"abc", sent[0][1], i > 0) for i in range(attempts)]


def test_indonesia_filter_keeps_ambiguous_bindings_and_other_factories_out():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models.customer_order_ledger import OrderLedgerLine as Line, OrderLedgerLineSource as Link, OrderLedgerSource as File
    from app.services.carton_schedule_handoff import indonesia_lines
    engine = create_engine("sqlite:///:memory:")
    for table in (Line, File, Link):
        table.__table__.create(engine)
    with Session(engine) as db:
        for n, factory in enumerate(["huadeng", "huadeng", "huaxing"]):
            key = str(n)
            db.add(Line(id=key, identity_key=key, factory_id=factory, customer_code="jakks", customer_name="Jakks",
                reference_no=key, product_no="123", data={}, created_at="2026", updated_at="2026"))
            db.add(File(id=key, factory_id=factory, customer_code="jakks", kind="schedule",
                        file_name="Indonesia.xlsx", sha256=key, content=b"sample"))
            db.add(Link(line_id=key, source_id=key))
        db.add(File(id="4", factory_id="huadeng", customer_code="jakks", kind="schedule",
                    file_name="local.xlsx", sha256="4", content=b"sample"))
        db.add(Link(line_id="1", source_id="4"))
        assert indonesia_lines(db, "huadeng") == {"0"}
    engine.dispose()


def test_generated_save_from_latest_semantic_alias_preserves_direct_source_proof(monkeypatch, tmp_path):
    """Only the document title changes; generate from that exact accepted alias."""
    import json
    from datetime import datetime
    from hashlib import sha256
    from openpyxl import load_workbook
    from zipfile import ZipFile
    from lxml import etree as ET
    from sqlalchemy import func, select
    from test_customer_order_goliath import po, template

    with make_client(monkeypatch) as client:
        # make_client reloads the app against this test's fresh database.
        from app.db import Base, SessionLocal, engine
        from app.models.auth import AuthUser
        from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
        from app.models.customer_order import CustomerOrderExportAudit
        from app.services.auth import build_auth_context
        from app.services import customer_order_carton_schedule as handoff, customer_order_jobs, carton_procurement as core
        monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "order-job.lock")
        monkeypatch.setattr(core, "business_today", lambda: "2026-09-01")
        monkeypatch.setattr(core, "business_now", lambda: datetime(2026, 9, 1, 12))
        login_as(client, "admin")
        Base.metadata.create_all(bind=engine,
            tables=[table for name, table in Base.metadata.tables.items() if name.startswith("order_ledger_")])
        book = load_workbook(BytesIO(template()))
        sheet = book["ITEM表"]
        sheet["B4"], sheet["E4"], sheet["F4"] = "正单", '=IF(SUM(K5:K6)>=0,"S-001","")', "PO-001"
        sheet["Y4"], sheet["Z4"] = "2026-09-05", "2026-09-10"
        # The old file has an Excel-cached result. The deliberately unsupported
        # nested IF depends on a row that the generator fills; it must not use
        # the stale value. This is an end-to-end proof independent of the new
        # safe subset (which supports only exact simple expressions).
        from test_customer_order_item_results import _with_excel_results
        original = _with_excel_results(book, {"E4": "S-001"})
        alternate_file = BytesIO()
        with ZipFile(BytesIO(original)) as raw, ZipFile(alternate_file, "w") as retitled:
            for member in raw.infolist():
                data = raw.read(member)
                if member.filename == "docProps/core.xml":
                    root = ET.fromstring(data)
                    namespace = "http://purl.org/dc/elements/1.1/"
                    node = root.find(f"{{{namespace}}}title")
                    if node is None:
                        node = ET.SubElement(root, f"{{{namespace}}}title")
                    node.text = "模拟排期：同一内容的另一个已接收文件"
                    data = ET.tostring(root, encoding="UTF-8")
                retitled.writestr(member, data)
        alternate = alternate_file.getvalue()
        assert load_workbook(BytesIO(alternate), data_only=True)["ITEM表"]["E4"].value == "S-001"
        original_sha = sha256(original).hexdigest()
        alias_sha = sha256(alternate).hexdigest()
        assert alias_sha != original_sha

        # UPLOADED is the existing internal source path (not an untrusted
        # HTTP flag). Exercise its real lock, parser and immutable receipts.
        with SessionLocal() as db:
            actor = build_auth_context(db, db.scalar(select(AuthUser).where(AuthUser.username == "admin")))
            def adopt(content):
                return asyncio.run(handoff.synchronize(db, actor, "huadeng", "goliath", "Goliath",
                    "source.xlsx", content, "UPLOADED", refresh_actor=lambda: actor))
            first, second = adopt(original), adopt(alternate)
            assert first["batch_id"] == second["batch_id"] and second["duplicate"]
            batch = db.get(CartonImportBatch, first["batch_id"])
            assert batch.source_sha256 == original_sha
            latest = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == "huadeng",
                CartonAuditEvent.entity_id == batch.id, CartonAuditEvent.event_type == "BUSINESS_SCHEDULE_SYNCED"
            ).order_by(CartonAuditEvent.sequence.desc()))
            accepted = json.loads(latest.detail_json)
            assert accepted["output_sha256"] == alias_sha

        # The old demand was genuinely orderable before the damaged generation.
        before = client.get(BASE + "/schedule-summary", params={"factory_id": "huadeng", "queue": "ALL"})
        assert before.status_code == 200, before.text
        old, = [item for item in before.json()["items"] if item["contract_no"] == "HIST"]
        assert old["can_order"], old
        files = [("po_files", ("order.pdf", po())), ("schedule_file", ("source.xlsx", alternate))]
        data = dict(factory_id="huadeng", received_date="2026-09-07")
        preview = client.post("/api/customer-orders/goliath/preview-batch", data=data, files=files)
        assert preview.status_code == 200, preview.text
        saved = client.post("/api/customer-order-ledger/imports/goliath",
            data={**data, "confirmed": "true", "preview_fingerprint": preview.json()["preview_fingerprint"]},
            files=files)
        assert saved.status_code == 200, saved.text
        response = saved.json()["warehouse_sync"]
        assert response["status"] == "SUCCESS", response
        assert response["batch_id"] != first["batch_id"]
        generated = assert_generated_proof(client, batch_id=response["batch_id"], factory="huadeng",
            source=alternate, action="LEDGER_SAVE")
        assert accepted["business_customer_code"] == "goliath"
        assert sha256(generated).hexdigest() not in {original_sha, alias_sha}
        values = load_workbook(BytesIO(generated), data_only=True)["ITEM表"]
        assert values["E4"].value is None
        assert values["K4"].value == 500
        parsed = handoff.parse_business_schedule("generated.xlsx", generated, "huadeng")
        historical, = [row for row in parsed["rows"] if row["contract_no"] == "HIST"]
        assert historical["quantity"] == 500 and not historical["source_reference"]
        visible = []
        for queue in ("ALL", "DATA_ISSUE"):
            summary = client.get(BASE + "/schedule-summary", params={"factory_id": "huadeng", "queue": queue})
            assert summary.status_code == 200, summary.text
            visible.extend(summary.json()["items"])
        # Both historical versions must be unorderable under the exact direct
        # receipt, including any row displayed only in the data-issue queue.
        old_rows = [row for row in visible if row["contract_no"] == "HIST"]
        assert old_rows and not any(row["can_order"] for row in old_rows), old_rows
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CustomerOrderExportAudit)) == 0
