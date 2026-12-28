"""A JP archive is a whole file, never a view of one customer's selected rows."""
import json
from hashlib import sha256
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

import test_molding_sample_api as auth
from test_carton_schedule_huakang_b import (
    B, BASE, FACTORY, confirm, customer, jp_report, login_as, make_client, row, start, workbook,
)


def test_jp_download_is_scoped_to_business_receipt_and_current_assignment(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    for actor in ("owner", "helper", "other", "cross"):
        factory = "huakang-a" if actor == "cross" else "huakang-b"
        monkeypatch.setitem(auth.TEST_USER_SPECS, actor, (actor, actor, "position_warehouse_keeper",
                                                        factory, "pmc-warehouse"))
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.carton_customer_assignment import CartonCustomerAssignment, CartonCustomerOwner
        from app.models.carton_procurement import CartonCustomer, CartonImportBatch, CartonAuditEvent
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "JP", "JP")
        customer(client, "BB", "Beta")
        source = jp_report()
        result = confirm(client, *start(client, source, "business"))
        batch = result["batches"][0]["batch_id"]
        params = {**FACTORY, "digest": sha256(source).hexdigest(), "batch_id": batch}
        for name in ("owner", "helper", "other", "cross"):
            auth.ensure_test_user(name)
        with SessionLocal() as db:
            jp = db.scalar(select(CartonCustomer).filter_by(customer_code="JP", **FACTORY)).id
            for who in ("owner", "helper"):
                db.add(CartonCustomerAssignment(customer_id=jp, user_id=who, **FACTORY))
            db.add(CartonCustomerOwner(customer_id=jp, user_id="owner", **FACTORY))
            db.commit()

        def history():
            response = client.get(BASE + "/imports", params={**FACTORY, "summary_only": True,
                                  "import_types": "WEEKLY_SCHEDULE,INSPECTION_SCHEDULE"})
            assert response.status_code == 200, response.text
            return {x["id"]: x["parse_summary"].get("archive_download") for x in response.json()["items"]}

        def download(url="original", **override):
            return client.get(B + "/" + url, params={**params, **override})

        login_as(client, "owner")
        original = download()
        assert original.status_code == 200, original.text[:150] if original.status_code != 200 else ""
        assert original.content == source
        assert history()[batch] == "JP"

        for _ in range(2):
            login_as(client, "admin")
            repeated = confirm(client, *start(client, source, "warehouse"))["batches"]
            assert len(repeated) == 1 and repeated[0]["batch_id"] == batch and repeated[0]["duplicate"]
            login_as(client, "owner")
            assert history()[batch] == "JP"
            assert download().content == source
        assert client.get(B + "/original", params={**FACTORY, "digest": params["digest"]}).content == source
        assert download(batch_id="not-this-batch").status_code == 403
        assert download(digest="a" * 64).status_code == 403
        assert download(factory_id="huakang-a").status_code in (403, 404)
        assert client.get(f"{BASE}/imports/{batch}/undo-preview", params=FACTORY).status_code == 403
        login_as(client, "helper")
        with SessionLocal() as db:
            before = (db.query(CartonImportBatch).count(), db.query(CartonAuditEvent).count())
        assert download().content == source
        unified = download("archive-heyuan")
        assert unified.status_code == 200, unified.text[:100] if unified.status_code != 200 else ""
        assert unified.headers["cache-control"] == "private, no-store"
        book = load_workbook(BytesIO(unified.content), read_only=True)
        assert {"ITEM表", "接单表", "正单评审表"} <= set(book.sheetnames)
        assert any("SO-A" in r and "00003" in r and "ROOT" in r for r in book["ITEM表"].values)
        book.close()
        with SessionLocal() as db:
            assert (db.query(CartonImportBatch).count(), db.query(CartonAuditEvent).count()) == before
        for name in ("other", "cross"):
            login_as(client, name)
            if name == "other":
                assert history()[batch] is None
            for action in ("original", "archive-heyuan"):
                assert download(action).status_code == 403
        login_as(client, "admin")
        multi = workbook([row("JP", "A1"), row("Beta", "B1")])
        mixed = confirm(client, *start(client, multi, "business", "2026-12-04"))
        mixed_params = dict(digest=sha256(multi).hexdigest(),
                            batch_id=next(b["batch_id"] for b in mixed["batches"] if b["customer_code"] == "JP"))
        assert download(**mixed_params).content == multi
        assert download("archive-heyuan", **mixed_params).status_code == 403
        login_as(client, "owner")
        assert history()[mixed_params["batch_id"]] is None
        for action in ("original", "archive-heyuan"):
            assert download(action, **mixed_params).status_code == 403
        login_as(client, "admin")
        same = workbook([row("JP", "UNIFIED-1")])
        single = confirm(client, *start(client, same, "business", "2026-12-05"))
        again = confirm(client, *start(client, same, "warehouse", "2026-12-05"))["batches"][0]
        assert again["duplicate"] and again["batch_id"] == single["batches"][0]["batch_id"]
        unified_params = dict(digest=sha256(same).hexdigest(), batch_id=single["batches"][0]["batch_id"])
        login_as(client, "owner")
        assert history()[unified_params["batch_id"]] == "UNIFIED"
        assert download(**unified_params).content == same
        assert download("archive-heyuan", **unified_params).status_code == 403
        for n, name in enumerate(("接单表", "正单评审表"), 6):
            login_as(client, "admin")
            mixed_book = load_workbook(BytesIO(workbook([row("JP", f"SUMMARY-{n}")])))
            sheet = mixed_book.create_sheet(name)
            sheet.append(["合同号", "产品编号", "客户名称", "单价HK"])
            sheet.append(["B001", "123", "Beta", 42.15])
            if n == 7:
                sheet.sheet_state = "hidden"
            data = BytesIO()
            mixed_book.save(data)
            raw = data.getvalue()
            receipt = confirm(client, *start(client, raw, "business", f"2026-12-{n:02}"))
            ref = dict(digest=sha256(raw).hexdigest(), batch_id=receipt["batches"][0]["batch_id"])
            assert download(**ref).content == raw
            login_as(client, "owner")
            assert history()[ref["batch_id"]] is None
            assert download(**ref).status_code == download("archive-heyuan", **ref).status_code == 403
        # The old receipt recorded only ITEM. Re-evaluate the exact archived bytes.
        with SessionLocal() as db:
            event = db.scalar(select(CartonAuditEvent).filter_by(event_type="HUAKANG_B_SCHEDULE_IMPORTED",
                              entity_id=ref["digest"], **FACTORY))
            detail = json.loads(event.detail_json)
            assert detail.pop("workbook_scope") == "review"
            event.detail_json = json.dumps(detail)
            db.commit()
        page = client.get(BASE + "/imports", params={**FACTORY, "summary_only": True,
                          "import_types": "WEEKLY_SCHEDULE"}).json()["items"]
        assert [b["id"] for b in page if b["parse_summary"].get("download_scope_pending")] == [ref["batch_id"]]
        assert download(**ref).status_code == 403
        assert download().content == source
        # Simulate a long conversion while the manager revokes delegation.
        def revoke_during_export(operation, *args):
            assert operation == "huakang_b_export"
            with SessionLocal() as db:
                db.query(CartonCustomerAssignment).filter_by(customer_id=jp).delete()
                db.query(CartonCustomerOwner).filter_by(customer_id=jp).delete()
                db.commit()
            return b"must not reach client"

        monkeypatch.setattr(carton_file_jobs, "run_file_job", revoke_during_export)
        denied = download("archive-heyuan")
        assert denied.status_code == 403 and b"must not reach client" not in denied.content
        assert history()[batch] is None
        assert download().status_code == download("archive-heyuan").status_code == 403


def test_repeat_cannot_create_or_restore_an_unconfirmed_download(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setitem(auth.TEST_USER_SPECS, "keeper", ("keeper", "keeper", "position_warehouse_keeper",
                                                        "huakang-b", "pmc-warehouse"))
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        from app.models.carton_procurement import CartonAuditEvent, CartonCustomer, CartonImportBatch
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "JP", "JP")
        auth.ensure_test_user("keeper")
        source = jp_report()
        digest = sha256(source).hexdigest()
        batch = confirm(client, *start(client, source, "warehouse"))["batches"][0]["batch_id"]
        with SessionLocal() as db:
            jp = db.scalar(select(CartonCustomer).filter_by(customer_code="JP", **FACTORY))
            db.add(CartonCustomerAssignment(customer_id=jp.id, user_id="keeper", **FACTORY))
            db.commit()

        def check(visible):
            login_as(client, "keeper")
            result = client.get(BASE + "/imports", params={**FACTORY, "summary_only": True,
                                "import_types": "WEEKLY_SCHEDULE"})
            assert result.status_code == 200
            grants = {x["id"]: x["parse_summary"].get("archive_download") for x in result.json()["items"]}
            assert grants.get(batch) == ("JP" if visible else None)
            params = dict(**FACTORY, digest=digest, batch_id=batch)
            response = client.get(B + "/original", params=params)
            if visible:
                assert response.status_code == 200 and response.content == source
            else:
                assert response.status_code == 403
                assert client.get(B + "/archive-heyuan", params=params).status_code == 403

        check(False)
        login_as(client, "admin")
        promoted = confirm(client, *start(client, source, "business"))["batches"][0]
        assert promoted["batch_id"] == batch and promoted["duplicate"]
        check(True)
        repeated = confirm(client, *start(client, source, "warehouse"))["batches"][0]
        assert repeated["batch_id"] == batch and repeated["duplicate"]
        check(True)
        # Change only the most recent test receipt, keeping the valid promotion.
        with SessionLocal() as db:
            events = list(db.scalars(select(CartonAuditEvent).filter_by(**FACTORY, entity_id=digest,
                          event_type="HUAKANG_B_SCHEDULE_IMPORTED").order_by(CartonAuditEvent.sequence)))
            assert [json.loads(e.detail_json)["origin"] for e in events] == ["warehouse", "business", "warehouse"]
            sequence = events[-1].sequence
            original = json.loads(events[-1].detail_json)

        def replace(raw):
            with SessionLocal() as db:
                db.get(CartonAuditEvent, sequence).detail_json = raw
                db.commit()

        for fields in (dict(as_of_date="2026-12-04"), dict(workbook_scope="review"),
                       dict(customer_count=2), dict(archive_key="a" * 64), dict(origin="unknown"),
                       dict(batches=[dict(original["batches"][0], batch_id="different")]),
                       dict(batches=[dict(original["batches"][0], duplicate=False)]),
                       dict(origin="business", ledger={}, unresolved_count=1)):
            replace(json.dumps({**original, **fields}))
            check(False)
        replace("{")
        check(False)
        replace(json.dumps(original))
        with SessionLocal() as db:
            db.get(CartonImportBatch, batch).status = "REJECTED"
            db.commit()
        check(False)


def test_unverified_hidden_sheet_is_not_released():
    from fastapi import HTTPException
    import pytest
    from app.services.carton_jp_downloads import check_jp_sheets

    book = load_workbook(BytesIO(jp_report()))
    book.create_sheet("Jakks").sheet_state = "hidden"
    out = BytesIO()
    book.save(out)
    with pytest.raises(HTTPException) as err:
        check_jp_sheets(out.getvalue())
    assert err.value.status_code == 403
