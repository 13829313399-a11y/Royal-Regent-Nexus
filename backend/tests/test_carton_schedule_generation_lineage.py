"""Generated ITEM identity evidence is tested through actual parser, sync and purchase routes."""
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from uuid import uuid4
import asyncio

import pytest
from openpyxl import load_workbook

from test_molding_sample_api import make_client, login_as
from test_carton_item_schedule import workbook, source_row, _prepare_schedule_customer
from test_carton_procurement_api import _order_payload

BASE = "/api/carton-procurement"
FACTORY = "huaxing"
SHEET = "子弹枪ITEM表"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")
    monkeypatch.setenv("COLLABORATION_ENABLED", "false")


def prepare(client, monkeypatch, tmp_path):
    _prepare_schedule_customer(client)
    login_as(client, "admin")
    from app.services import carton_procurement as core, customer_order_jobs, carton_file_jobs
    # The real worker still runs under the normal job lock. A lock scoped to
    # this test's own isolated database avoids contention with other test jobs.
    monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path / "order-job.lock")
    monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
    monkeypatch.setattr(core, "business_now", lambda: datetime(2026, 8, 5, 12))
    monkeypatch.setattr(core, "business_today", lambda: "2026-08-05")


def sync(filename, content, kind, **proof):
    from app.db import SessionLocal
    from app.models.auth import AuthUser
    from app.services.auth import build_auth_context
    from app.services.customer_order_carton_schedule import synchronize
    from sqlalchemy import select
    with SessionLocal() as db:
        actor = build_auth_context(db, db.scalar(select(AuthUser).where(AuthUser.username == "admin")))
        # Real parser, factory transaction and sales authorization. Only the
        # final workbook is a synthetic fixture, not a real production PO.
        return asyncio.run(synchronize(db, actor, FACTORY, "dickie", "Dickie",
            filename, content, kind, refresh_actor=lambda: actor, **proof))


def export_receipt(before, after, *, factory=FACTORY, customer="dickie"):
    from app.db import SessionLocal
    from app.models.customer_order import CustomerOrderExportAudit
    # Historical export audit fixture from exact test-workbook bytes, for the
    # existing evidence format. Actual generation/retry tested independently.
    with SessionLocal() as db:
        db.add(CustomerOrderExportAudit(id=uuid4().hex, factory_id=factory, customer_code=customer,
            preview_fingerprint="c" * 64,
            created_at="2026-08-05 12:00:00",
            source_schedule_sha256=sha256(before).hexdigest(), output_sha256=sha256(after).hexdigest()))
        db.commit()


def detail(client, batch_id):
    response = client.get(BASE + f"/imports/{batch_id}", params={"factory_id": FACTORY})
    assert response.status_code == 200, response.text
    return response.json()


def sheet_row(*, order_type="正单", so="S12345", po="P-4", qty=1200):
    row = source_row(kind=order_type, contract="12345", item="00731", qty=qty)
    row[2:5] = [so, po, "Dickie"]
    return row


def source(batch, row_num):
    return dict(batch_id=batch["id"], source_sheet=SHEET, source_row=row_num)


def purchase(client, batch, row_num):
    row, = [r for r in batch["parse_summary"]["rows"] if r["source_row"] == row_num]
    data = {**_order_payload(), "request_id": uuid4().hex,
            "customer_code": row["schedule_customer_code"], "contract_no": row["contract_no"],
            "item_no": row["item_no"], "customer_po": row["customer_po"],
            "product_order_quantity": row["quantity"],
            "customer_due_date": row["customer_due_date"], "product_name": row["product_name"],
            "lines": [{**_order_payload()["lines"][0], "usage_quantity": "6"}],
            "schedule_source": source(batch, row_num)}
    return client.post(BASE + "/orders", json=data)


def summary(client, queue="ALL"):
    response = client.get(BASE + "/schedule-summary", params={"factory_id": FACTORY, "queue": queue})
    assert response.status_code == 200, response.text
    return response.json()


def orders(client):
    response = client.get(BASE + "/orders", params={"factory_id": FACTORY})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_same_item_damaged_lot_cannot_create_two_orders_but_sibling_can(monkeypatch, tmp_path):
    with make_client(monkeypatch) as client:
        prepare(client, monkeypatch, tmp_path)
        a = sheet_row()
        sibling = sheet_row(so="REF2", po="P-5", qty=600)
        original = workbook([a, sibling])
        first = detail(client, sync("first.xlsx", original, "UPLOADED")["batch_id"])
        damaged = [*a]
        damaged[2] = ""
        generated = workbook([damaged, sibling])
        export_receipt(original, generated)
        second = detail(client, sync("generated.xlsx", generated, "GENERATED")["batch_id"])
        # Start with actual API, not just a classification/button. Both
        # physical coordinates for this lost SO must refuse a new purchase.
        old_response = purchase(client, first, 4)
        new_response = purchase(client, second, 4)
        print("damaged original/new purchase routes", old_response.status_code, new_response.status_code)
        assert (old_response.status_code, new_response.status_code) == (409, 409)
        assert orders(client) == []
        accepted = purchase(client, second, 5)
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["customer_po"] == "P-5"
        assert float(accepted.json()["product_order_quantity"]) == 600
        assert len(orders(client)) == 1


def test_repeated_generated_missing_type_only_retires_exact_transitive_copy(monkeypatch, tmp_path):
    with make_client(monkeypatch) as client:
        prepare(client, monkeypatch, tmp_path)
        original = workbook([sheet_row(order_type="")])
        first = sync("A.xlsx", original, "UPLOADED")["batch_id"]
        blank = sheet_row(order_type="", so="", qty=None)
        copy = workbook([blank])
        export_receipt(original, copy)
        second = sync("B.xlsx", copy, "GENERATED")["batch_id"]
        another = sheet_row(so="N-01", po="NEW", qty=300)
        another[1] = "NEW"
        generated = workbook([blank, another])
        export_receipt(copy, generated)
        third = sync("D.xlsx", generated, "GENERATED")["batch_id"]
        # Correct using the ordinary warehouse upload (and thus exercisable
        # actual withdrawal), while retaining all business-synced source files.
        corrected = client.post(BASE + "/weekly-imports", params={"factory_id": FACTORY},
            data={"customer_code": "DICKIE"}, files={"file": ("fixed.xlsx", workbook([sheet_row()]))})
        assert corrected.status_code == 201, corrected.text
        fourth = corrected.json()["id"]
        issues = summary(client, "DATA_ISSUE")["items"]
        print("unresolved after corrected source", [(i["batch_id"], i["source_row"], i["contract_no"]) for i in issues])
        assert not issues
        assert {r["batch_id"] for r in summary(client)["items"] if r["can_order"]} == {third, fourth}
        for batch_id in (first, second, third):
            assert detail(client, batch_id)["parse_summary"]["rows"]
        assert not orders(client)
        # Withdrawal keeps the raw original issue; generated business batches
        # remain protected against warehouse withdrawal.
        login_as(client, "warehouse_schedule_supervisor")
        for batch_id in (second, third):
            preview_response = client.get(BASE + f"/imports/{batch_id}/undo-preview", params={"factory_id": FACTORY})
            assert preview_response.status_code == 200, preview_response.text
            assert preview_response.json()["blockers"]
        from test_carton_schedule_final_closure import preview_request
        preview, payload = preview_request(client, {"id": fourth})
        assert preview["blockers"] == [], preview
        withdrawn = client.post(BASE + f"/imports/{fourth}/undo", json=payload)
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "REJECTED"
        issues = summary(client, "DATA_ISSUE")["items"]
        assert third in {i["batch_id"] for i in issues}
        login_as(client, "admin")
        # A later *independent* blank-SO issue occupying the raw fallback key
        # must not disappear when the original SO is corrected again.
        independent_row = sheet_row(order_type="", so="", qty=510)
        independent = sync("independent.xlsx", workbook([independent_row]), "UPLOADED")["batch_id"]
        next_fixed = sheet_row(qty=1250)
        next_corrected = client.post(BASE + "/weekly-imports", params={"factory_id": FACTORY},
            data={"customer_code": "DICKIE"}, files={"file": ("fixed-again.xlsx", workbook([next_fixed]))})
        assert next_corrected.status_code == 201, next_corrected.text
        remaining = summary(client, "DATA_ISSUE")["items"]
        assert {i["batch_id"] for i in remaining} == {independent}
        exported = client.get(BASE + "/schedule-summary/export", params={"factory_id": FACTORY})
        assert exported.status_code == 200, exported.text
        book = load_workbook(BytesIO(exported.content), data_only=True)
        assert independent in {cell for r in book["原表核对"].values for cell in r if isinstance(cell, str)}
        book.close()
        assert not orders(client)


def renamed(content, title):
    book = load_workbook(BytesIO(content))
    book.properties.title = title
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


@pytest.mark.parametrize("late_proof", [False, True])
def test_accepted_file_alias_proves_the_same_generated_row_without_new_batch(monkeypatch, tmp_path, late_proof):
    with make_client(monkeypatch) as client:
        prepare(client, monkeypatch, tmp_path)
        a = sheet_row()
        sibling = sheet_row(so="REF2", po="P-5", qty=600)
        original = workbook([a, sibling])
        first = sync("original.xlsx", original, "UPLOADED")["batch_id"]
        if late_proof:
            damaged = workbook([sheet_row(so=""), sibling])
            second = sync("legacy-generated.xlsx", damaged, "GENERATED")["batch_id"]
            duplicate = renamed(damaged, "later authentic generation")
            assert sha256(duplicate).digest() != sha256(damaged).digest()
            result = sync("late-proof.xlsx", duplicate, "GENERATED",
                          source_schedule_sha256=sha256(original).hexdigest(), generation_action="LEDGER_SAVE")
            assert result["duplicate"] and result["batch_id"] == second
        else:
            alias = renamed(original, "same rows accepted with different document title")
            assert sha256(alias).digest() != sha256(original).digest()
            result = sync("renamed.xlsx", alias, "UPLOADED")
            assert result["duplicate"] and result["batch_id"] == first
            damaged = workbook([sheet_row(so=""), sibling])
            second = sync("generated.xlsx", damaged, "GENERATED",
                          source_schedule_sha256=sha256(alias).hexdigest(), generation_action="LEDGER_SAVE")["batch_id"]
        old = detail(client, first)
        new = detail(client, second)
        assert purchase(client, old, 4).status_code == 409
        assert purchase(client, new, 4).status_code == 409
        assert orders(client) == []
        from app.db import SessionLocal
        from app.services.carton_schedule_read import schedule_read
        with SessionLocal() as db, schedule_read(db, FACTORY) as read:
            new_rows = next(rows for identifier, rows in read.matching_rows if identifier == second)
            assert {r["source_row"] for r in new_rows} == {5}, new_rows
        accepted = purchase(client, new, 5)
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["customer_po"] == "P-5" and float(accepted.json()["product_order_quantity"]) == 600
        assert len(orders(client)) == 1


# The direct evidence rule is exercised without file-worker overhead for many
# adversarial coordinate shapes, independently of the true API tests above.
from test_carton_schedule_export_fold import ctx, receipt, audited, versions
from test_carton_schedule_summary import batch as dummy_batch, row as dummy_row
from app.services.carton_schedule_summary import classified


@pytest.mark.parametrize("both_lost", [False, True])
def test_two_sos_with_same_po_keep_coordinate_specific_identity(ctx, both_lost):
    old, generated = versions(quantity=100, order_type="正单", carton_count="10", customer_po="P-SAME")
    old.data["rows"][0].update(order_type="正单", source_reference="SO-FIRST", customer_po="P-SAME")
    old.data["rows"].append(dummy_row(1, physical=10, source_reference="SO-SECOND", customer_po="P-SAME", quantity=60))
    sibling = dict(old.data["rows"][1])
    if both_lost:
        sibling["source_reference"] = ""
    generated.data["rows"].append(sibling)
    receipt(ctx)
    effective = audited(ctx, old, generated)
    allowed = [(i.source.batch.id, i.source.row["source_row"]) for i in classified(effective, ctx) if i.can_order]
    assert allowed == ([] if both_lost else [(generated.id, 10)])
    from fastapi import HTTPException
    for source in (old, generated):
        with pytest.raises(HTTPException):
            effective.resolve(source.id, "ITEM", 9)
    if both_lost:
        for source in (old, generated):
            with pytest.raises(HTTPException):
                effective.resolve(source.id, "ITEM", 10)
    else:
        assert effective.resolve(generated.id, "ITEM", 10)["row"]["source_reference"] == "SO-SECOND"


def test_lost_untracked_row_and_intact_same_original_key_cannot_clear_conflict(ctx):
    old, generated = versions(quantity=100, order_type="", carton_count="10", customer_po="P-1")
    old.data["rows"][0].update(order_type="正单", source_reference="SO-ONE", customer_po="P-1")
    generated.data["rows"].append(dummy_row(1, physical=10, source_reference="SO-ONE", customer_po="P-1"))
    receipt(ctx)
    effective = audited(ctx, old, generated)
    assert not any(i.can_order for i in classified(effective, ctx))


def test_generated_file_with_repeated_old_so_is_not_fresh_purchase(ctx):
    old, generated = versions(quantity=100, order_type="正单", carton_count="10", customer_po="P-1")
    old.data["rows"][0].update(order_type="正单", source_reference="SO-ONE", customer_po="P-1")
    old.data["rows"].append(dict(old.data["rows"][0], source_row=10))
    receipt(ctx)
    effective = audited(ctx, old, generated)
    assert not any(i.can_order for i in classified(effective, ctx))


def test_reordered_same_item_without_exact_coordinate_evidence_remains_independent(ctx):
    old, generated = versions(quantity=100, order_type="正单", carton_count="10", customer_po="P-1")
    old.data["rows"][0].update(order_type="正单", source_reference="SO-ONE", customer_po="P-1")
    generated.data["rows"][0]["source_row"] = 11
    receipt(ctx)
    effective = audited(ctx, old, generated)
    assert sum(i.can_order for i in classified(effective, ctx)) == 2
