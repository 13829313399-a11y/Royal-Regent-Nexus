"""A generated copy can lose cached formula results without creating a second demand."""
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.customer_order import CustomerOrderExportAudit
from app.services.carton_schedule_references import References
from app.services.carton_schedule_summary import classified, displayed, folded_members, page
from app.services.carton_schedule_summary_export import schedule_workbook
from test_carton_schedule_summary import FACTORY, batch, context, effective, row


@pytest.fixture
def ctx():
    engine = create_engine("sqlite://")
    CustomerOrderExportAudit.__table__.create(engine)
    with Session(engine) as db:
        current = context()
        current.db = db
        yield current
    engine.dispose()


def receipt(ctx, *, factory=FACTORY, code="example", digest="a" * 64, output="b" * 64):
    from uuid import uuid4
    ctx.db.add(CustomerOrderExportAudit(id=uuid4().hex, factory_id=factory, customer_code=code,
                                       preview_fingerprint="c" * 64, created_at="2026-12-07 08:00:00",
                                       source_schedule_sha256=digest, output_sha256=output))
    ctx.db.flush()


def versions(**changes):
    original = row(1, physical=9, source_reference="CT-1", order_type="", carton_count="10")
    copy = {**original, "source_reference": "", "quantity": None, "carton_count": "", **changes}
    upload, generated = batch("original", [original]), batch("export", [copy])
    for entry, kind, digest in ((upload, "UPLOADED", "a"), (generated, "GENERATED", "b")):
        entry.source_sha256 = digest * 64
        entry.data.update(engine="unified-item-header-mapping",
                          field_mappings=[dict(sheet="ITEM", fields={"order_type": "订单类型"})],
                          business_source=dict(system="CUSTOMER_ORDER_CENTER", customer_code="example", source_kind=kind))
    return upload, generated


@pytest.mark.parametrize("quantity", [None, 100])
def test_exact_export_fold_keeps_both_receipts_and_never_supplies_missing_values(ctx, quantity):
    receipt(ctx)
    original, generated = versions(quantity=quantity)
    schedule = effective(original, generated)
    refs = References()
    assert len(classified(schedule, ctx)) == len(schedule.conflicts) == 2
    item, = displayed(schedule, ctx, refs)
    assert item.source.batch is generated and item.folded[0].source.batch is original
    assert item.queue == "DATA_ISSUE" and "新版缺 SO" in item.label
    assert item.source.row["quantity"] == quantity and item.source.row["source_reference"] == ""
    assert not item.can_order and not item.manual_mark_action
    for entry in (original, generated):
        with pytest.raises(HTTPException) as exc:
            schedule.resolve(entry.id, "ITEM", 9)
        assert exc.value.status_code == 409
    result = page(schedule, ctx, refs=refs, queue="DATA_ISSUE")
    assert result["counts"]["ALL"] == 0 and result["source_count"] == 1
    assert [(r["batch_id"], r["folded_old_batches"]) for r in result["items"]] == [("export", 1)]
    version = result["version"]
    old, = folded_members(schedule, ctx, refs, generated.id, "ITEM", 9, version)
    assert (old["batch_id"], old["source_sheet"], old["source_row"]) == ("original", "ITEM", 9)
    book = load_workbook(BytesIO(schedule_workbook(schedule, ctx, refs=refs, expected_version=version).getvalue()))
    evidence = list(book["折叠成员证据"].values)
    assert [r[20] for r in evidence[1:]] == ["export", "original"]
    assert evidence[-1][10:12] == ("CT-1", 100)
    book.close()
    refs.points["original", "ITEM", 9].add("曾人工标记")
    assert len(displayed(schedule, ctx, refs)) == 2
    assert page(schedule, ctx, refs=refs)["version"] != version
    generated.status = "REJECTED"
    restored, = displayed(effective(original, generated), ctx, References())
    assert restored.source.batch is original and not restored.folded


def test_legacy_upload_missing_event_kind_requires_export_proof_and_preserves_all_locks(ctx):
    upload, generated = versions(split_source="")
    schedule = effective(upload, generated)
    refs = References()
    refs.batches[upload.id].add("历史同步来源无法核实")
    assert len(displayed(schedule, ctx, refs)) == 2
    receipt(ctx)
    assert len(displayed(schedule, ctx, refs)) == 1
    assert refs.row_reasons(upload.id, upload.data["rows"][0]) == {"历史同步来源无法核实"}
    refs.batches[upload.id].add("已被正式定稿复用")
    assert len(displayed(schedule, ctx, refs)) == 2


def test_receipt_must_be_unambiguous_same_factory_and_same_business_customer(ctx):
    schedule = effective(*versions())
    refs = References()
    receipt(ctx, factory="huadeng")
    receipt(ctx, code="other")
    assert len(displayed(schedule, ctx, refs)) == 2
    receipt(ctx)
    assert len(displayed(schedule, ctx, refs)) == 1
    receipt(ctx, digest="d" * 64)
    assert len(displayed(schedule, ctx, refs)) == 2


@pytest.mark.parametrize("changes", [
    dict(source_reference="SO-B"), dict(customer_po="P1"), dict(quantity=101), dict(carton_count="11"),
    dict(split_source="OTHER"),
    dict(source_sheet="New ITEM"), dict(source_row=12), dict(customer_due_date="2027-02-20"),
    dict(order_type="正单"), dict(manual_ordered=True), dict(order_id="linked"), dict(note="拆出"),
    dict(item_no="I-1A"), dict(schedule_customer_code="C2"), dict(schedule_section="SHIPPED"),
])
def test_keep_changed_or_protected_rows_separate(ctx, changes):
    receipt(ctx)
    assert len(displayed(effective(*versions(**changes)), ctx, References())) == 2


def test_never_fold_multiple_lots_or_assume_an_unrelated_so_matches(ctx):
    receipt(ctx)
    original, generated = versions()
    original.data["rows"].append(row(1, physical=10, source_reference="OTHER", order_type=""))
    assert len(displayed(effective(original, generated), ctx, References())) == 3
    original.data["rows"].pop()
    original.data["rows"][0]["source_reference"] = "OTHER"
    assert len(displayed(effective(original, generated), ctx, References())) == 2


def audited(ctx, *entries):
    from types import SimpleNamespace
    from app.services.carton_schedule_summary import EffectiveSchedule
    return EffectiveSchedule(SimpleNamespace(
        db=ctx.db, factory=ctx.factory, projection=lambda b: b.data, versions={},
        ordered_entries=list(reversed(list(zip(entries, range(1, len(entries) + 1)))))))


@pytest.mark.parametrize("po", ["", "P-11"])
@pytest.mark.parametrize("factory", ["huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-c", "huakang-d"])
def test_generated_item_lost_so_cannot_authorize_a_second_purchase(ctx, po, factory):
    from app.services.carton_dashboard import Context
    ctx = Context(factory, [], [dict(c, factory_id=factory) for c in ctx.customers], {}, {}, ctx.today, db=ctx.db)
    receipt(ctx, factory=factory)
    old, new = versions(quantity=100, order_type="正单", carton_count="10", customer_po=po)
    old.factory_id = new.factory_id = factory
    old.data["rows"][0].update(order_type="正单", source_reference="12345", customer_po=po)
    current = audited(ctx, old, new)
    items = classified(current, ctx)
    assert not any(i.can_order or i.manual_mark_action for i in items)
    assert any("SO" in i.label for i in items)
    for entry in (old, new):
        with pytest.raises(HTTPException) as exc:
            current.resolve(entry.id, "ITEM", 9)
        assert exc.value.status_code == 409
    corrected = batch("corrected", [dict(old.data["rows"][0], quantity=120)], factory=factory)
    item, = classified(audited(ctx, old, new, corrected), ctx)
    assert item.source.batch is corrected and item.can_order
    new.status = "REJECTED"
    restored, = classified(audited(ctx, old, new), ctx)
    assert restored.source.batch is old and restored.can_order


def test_generated_item_real_split_and_unrelated_receipt_stay_independent(ctx):
    old, new = versions(quantity=100, order_type="正单", carton_count="10")
    old.data["rows"][0].update(order_type="正单", source_reference="12345")
    receipt(ctx, code="another")
    receipt(ctx, factory="huadeng")
    assert sum(i.can_order for i in classified(audited(ctx, old, new), ctx)) == 2
    receipt(ctx)
    new.data["rows"][0]["source_reference"] = "67890"
    assert sum(i.can_order for i in classified(audited(ctx, old, new), ctx)) == 2


@pytest.mark.parametrize("previous,latest", [("", "补充合同"), ("补充合同", "")])
def test_type_correction_keeps_only_latest_issue_and_restores_on_rejection(ctx, previous, latest):
    old = batch("old", [row(1, order_type=previous)])
    new = batch("new", [row(1, order_type=latest)])
    for expected in (new, old):
        result = page(audited(ctx, old, new), ctx, refs=References(), queue="DATA_ISSUE")
        assert result["source_count"] == 1 and result["items"][0]["batch_id"] == expected.id
        assert not result["items"][0]["can_order"]
        new.status = "REJECTED"


def test_type_correction_retires_only_the_proven_damaged_copy(ctx):
    original, generated = versions()
    corrected = batch("fixed", [dict(original.data["rows"][0], order_type="正单")])
    assert len(classified(audited(ctx, original, generated, corrected), ctx)) == 2
    receipt(ctx)
    item, = classified(audited(ctx, original, generated, corrected), ctx)
    assert item.source.batch is corrected and item.can_order
    corrected.status = "REJECTED"
    issue, = displayed(audited(ctx, original, generated, corrected), ctx, References())
    assert issue.queue == "DATA_ISSUE" and issue.folded[0].source.batch is original


def test_another_generation_does_not_release_a_lost_so_or_hide_a_real_lot(ctx):
    receipt(ctx)
    receipt(ctx, digest="b" * 64, output="d" * 64)
    old, generated = versions(quantity=100, order_type="正单", carton_count="10")
    old.data["rows"][0].update(order_type="正单", source_reference="12345")
    latest = batch("again", [])
    latest.data = {**generated.data, "rows": [dict(generated.data["rows"][0], quantity=110), row(2)]}
    latest.source_sha256 = "d" * 64
    current = audited(ctx, old, generated, latest)
    result = page(current, ctx, refs=References())
    assert [i["contract_no"] for i in result["items"] if i["can_order"]] == ["CT-2"]
    assert current.resolve(latest.id, "ITEM", 6)["row"]["contract_no"] == "CT-2"
    for entry in (old, generated, latest):
        with pytest.raises(HTTPException):
            current.resolve(entry.id, "ITEM", 9)


def test_type_correction_does_not_remove_an_unrelated_later_conflict(ctx):
    receipt(ctx)
    original, generated = versions()
    independent = batch("later", [row(1, source_reference="", order_type="", quantity=510)])
    fixed = batch("fixed", [dict(original.data["rows"][0], order_type="正单")])
    items = classified(audited(ctx, original, generated, independent, fixed), ctx)
    assert {(i.source.batch.id, i.can_order) for i in items} == {("later", False), ("fixed", True)}


def test_older_type_correction_cannot_displace_a_newer_issue(ctx):
    current = batch("current", [row(1, order_type="补充合同")], day="2027-02-21")
    stale = batch("late", [row(1, order_type="")], day="2027-02-20")
    issue, = classified(audited(ctx, current, stale), ctx)
    assert issue.source.batch is current and not issue.can_order


def test_type_change_does_not_unfreeze_a_previous_purchase_demand(ctx):
    old = batch("old", [row(1)])
    missing = batch("missing", [row(1, order_type="")])
    update = batch("update", [row(1, order_type="补充合同")])
    schedule = audited(ctx, old, missing, update)
    items = displayed(schedule, ctx, References())
    assert {i.source.batch.id for i in items} == {"old", "update"}
    assert not any(i.can_order for i in items)
    with pytest.raises(HTTPException):
        schedule.resolve("old", "ITEM", 5)
    book = load_workbook(BytesIO(schedule_workbook(schedule, ctx, refs=References()).getvalue()))
    assert [r[18] for r in list(book["原表核对"].values)[1:]] == ["update"]
    book.close()
