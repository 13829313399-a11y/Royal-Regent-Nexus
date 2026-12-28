"""Adversarial weekly-schedule projections using synthetic records only."""

from collections import Counter
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.services.carton_schedule_references import References
from app.services.carton_schedule_summary import classified, page
from app.services.carton_schedule_summary_export import QUEUE_NAMES, schedule_workbook
from app.services.carton_schedule_tracking import demand_snapshot, identity
from test_carton_schedule_summary import batch, complete, context, coords, effective, row


def test_amend_cancel_reopen_and_ignore_an_older_upload_after_reopen():
    initial = batch("initial", [row(1)], day="2026-12-01")
    amended = batch("amended", [row(1, quantity=138, customer_due_date="2027-01-21")], day="2026-12-02")
    cancelled = batch("cancelled", [row(1, schedule_section="CANCELLED", quantity=0)], day="2026-12-03")
    reopened = batch("reopened", [row(1, quantity=138, customer_due_date="2027-01-21")], day="2026-12-04")
    late_old = batch("late-old", [row(1, schedule_section="CANCELLED", quantity=0)], day="2026-12-03")
    ctx = context(complete(1))
    before = page(effective(initial), ctx)["items"][0]
    change = page(effective(initial, amended), ctx)["items"][0]
    cancelled_view = page(effective(initial, amended, cancelled), ctx)["items"][0]
    current = effective(initial, amended, cancelled, reopened, late_old)
    restored = page(current, ctx)["items"][0]
    assert (before["queue"], change["queue"], cancelled_view["label"], restored["queue"]) == (
        "ORDERED", "ATTENTION", "退单待核对", "ATTENTION",
    )
    assert {field["field"] for field in change["changes"]} == {"数量", "客户交期"}
    assert restored["batch_id"] == "reopened"
    assert restored["previous_source"]["batch_id"] == "cancelled"
    assert {"field": "排期分区", "before": "退单", "after": "待下单"} in restored["changes"]
    assert restored["orders"][0]["order_no"] == "P-1"
    assert not restored["can_order"]
    with pytest.raises(HTTPException, match="已更新"):
        current.guard(cancelled.data["rows"][0], "cancelled")


def test_shipped_reentry_rejects_duplicate_batch_then_uses_corrected_source():
    shipped = batch("shipped", [row(1, schedule_section="SHIPPED")])
    duplicates = batch("duplicate-return", [row(1, physical=6), row(1, physical=9)])
    clean = batch("corrected-return", [row(1, physical=16)])
    ctx = context(complete(1))
    conflict = effective(shipped, duplicates)
    overview = page(conflict, ctx)
    assert overview["counts"] == dict(ALL=3, ATTENTION=0, FUTURE=2, ORDERED=1)
    assert coords(page(conflict, ctx, queue="FUTURE")["items"]) == {
        ("duplicate-return", "ITEM", 6), ("duplicate-return", "ITEM", 9),
    }
    with pytest.raises(HTTPException, match="冲突"):
        conflict.guard(shipped.data["rows"][0], "shipped")
    current = page(effective(shipped, duplicates, clean), ctx)
    assert current["counts"] == dict(ALL=1, ATTENTION=1, FUTURE=0, ORDERED=0)
    restored = current["items"][0]
    assert restored["previous_source"]["batch_id"] == "shipped"
    assert {"field": "排期分区", "before": "已走货", "after": "待下单"} in restored["changes"]
    assert not restored["can_order"]


@pytest.mark.parametrize("parent_quantity", [170, 200, 240], ids=["short", "equal", "surplus"])
@pytest.mark.parametrize("stock", [None, (7, 2, 5), (14, 14, 0)], ids=["not-received", "partial", "exhausted"])
def test_one_mother_note_does_not_close_two_child_orders(parent_quantity, stock):
    parent = complete(1) | dict(contract_no="RL-910-1", product_order_quantity=parent_quantity)
    children = batch("children", [
        row(1, contract_no="RL-910-1", quantity=60),
        row(2, contract_no="RL-910-2", quantity=60, note="拆单： ＲＬ－９１０－１"),
        row(3, contract_no="RL-910-3", quantity=80, split_source="RL-910-1"),
    ])
    ctx = context(parent)
    ledgers = [] if stock is None else [
        dict(packaging_type="外箱", unit="个", inbound=str(stock[0]), outbound=str(stock[1]),
             opening="0", balance=str(stock[2])),
    ]
    ctx.mother_stock = lambda parents: {parent["id"]: ledgers}
    result = page(effective(children), ctx)
    assert result["counts"] == dict(ALL=3, ATTENTION=0, FUTURE=2, ORDERED=1)
    for child in (item for item in result["items"] if item["queue"] != "ORDERED"):
        assert child["can_order"] and child["batch_orderable"]
        assert child["orders"] == []
        assert child["mother_hint"]["product_order_quantity"] == str(parent_quantity)
        assert child["mother_hint"]["stock"] == ledgers


def test_confirmed_mother_allocation_covers_only_the_correct_child_and_packing():
    targets = [
        dict(contract_no="RL-910-2", customer_po="SO-2", product_quantity=60,
             lines=[dict(packaging_type="外箱", unit="箱", pending_quantity="6", stock=[])]),
        dict(contract_no="RL-910-3", customer_po="SO-3", product_quantity=80,
             lines=[dict(packaging_type="外箱", unit="箱", pending_quantity="7", stock=[])]),
    ]
    parent = complete(1) | dict(product_order_quantity=200, split_records=[
        dict(item_no="I-1", status="ACTIVE", targets=targets),
    ])
    current = effective(batch("allocations", [
        row(2, contract_no="RL-910-2", quantity=60),
        row(3, contract_no="RL-910-3", quantity=80),
        row(2, contract_no="RL-910-2", physical=12, source_reference="SO-OTHER", quantity=60),
    ]))
    items = {item["source_reference"]: item for item in page(current, context(parent))["items"]}
    assert (items["SO-2"]["queue"], items["SO-2"]["label"]) == ("ORDERED", "母单已覆盖，无需再下")
    assert (items["SO-3"]["queue"], items["SO-3"]["label"]) == ("ATTENTION", "系统拆单记录待核对")
    assert not items["SO-2"]["can_order"] and not items["SO-3"]["can_order"]
    assert items["SO-OTHER"]["can_order"]

    dated = batch("dated-child", [
        row(2, contract_no="RL-910-2", quantity=60, customer_due_date="2027-01-15"),
    ], day="2026-12-01")
    undated = batch("undated-child", [
        row(2, contract_no="RL-910-2", quantity=60, customer_due_date="待定"),
    ], day="2026-12-02")
    child = page(effective(dated, undated), context(parent))["items"][0]
    assert (child["queue"], child["label"], child["date_lost"]) == (
        "ORDERED", "母单已覆盖，无需再下", False,
    )


@pytest.mark.parametrize("reason", ["cancelled", "duplicate-order", "duplicate-reference", "bad-reference"])
def test_mother_hint_does_not_guess_ambiguous_or_cancelled_parent(reason):
    parent = complete(1) | dict(contract_no="RL-910-1")
    others, note = (), "RL-910-1 拆单"
    if reason == "cancelled":
        parent["status"] = "CANCELLED"
    if reason == "duplicate-order":
        others = (parent | dict(id="P-SECOND", order_no="P-SECOND"),)
    if reason == "duplicate-reference":
        others = (parent | dict(id="P-OTHER", contract_no="RL-900-1"),)
        note += " 或 RL-900-1"
    if reason == "bad-reference":
        note = "从母合同 RL/910/1 拆单，原编号待确认"
    result = page(effective(batch("uncertain", [row(2, contract_no="RL-910-2", note=note)])),
                  context(parent, *others))["items"][0]
    assert result["mother_hint"] is None and result["orders"] == []
    assert result["note"] == note and result["can_order"]


def test_long_multiline_pause_split_and_date_change_all_survive_projection_and_export():
    parent = complete(1) | dict(contract_no="RL-910-1", product_order_quantity=220)
    original = batch("first", [row(2, contract_no="RL-910-2", customer_due_date="2027-01-15")])
    note = "客户通知暂停，RL-910-1 拆单\n" + "\n".join(f"第{i}箱核对外箱唛头和标签" for i in range(250))
    changed = batch("amended", [row(2, contract_no="RL-910-2", note=note, customer_due_date="2027-02-05")])
    ctx = context(parent)
    current = effective(original, changed)
    changed_view = page(current, ctx)["items"][0]
    assert changed_view["can_order"] and changed_view["batch_orderable"] and changed_view["paused"]
    assert (changed_view["queue"], changed_view["label"]) == ("FUTURE", "排期有新变动待核")
    assert changed_view["changes"] == [{"field": "客户交期", "before": "2027-01-15", "after": "2027-02-05"}]
    assert changed_view["mother_hint"]["order_no"] == "P-1" and changed_view["note"] == note
    exported = load_workbook(BytesIO(schedule_workbook(current, ctx).getvalue()))
    details = exported["全厂总表"]["N2"].value
    assert note in details and "暂停 · 下单前核实" in details and "先核实母单 RL-910-1" in details


def test_dirty_rows_keep_the_workbook_in_sync_with_the_three_visible_queues():
    factory = "huakang-a"
    refs = References()
    invalid = row(4, customer_due_date=None, source_customer_due_date="待定",
                  inspection_window=None, source_inspection_window="下月中", date_review_required=True)
    source = batch("mixed", [
        row(1, contract_no="CTR-2608-001", note="模拟数据：首单"),
        row(2, order_type="备料单", quantity=0),
        row(3, order_type="备料单", schedule_section="CANCELLED", quantity=0),
        invalid,
        row(5, contract_no="", schedule_customer_name="Green Toys", schedule_section="SHIPPED"),
        row(6, contract_no="", schedule_customer_name="Green Toys"),
        row(7, "C2"),
    ], factory=factory)
    duplicate_unidentified = batch("older-missing-contract", [
        row(6, contract_no="", schedule_customer_name="Green Toys"),
    ], factory=factory)
    current = effective(duplicate_unidentified, source, factory=factory)
    ctx = context()
    overview = page(current, ctx, refs=refs, limit=1)
    assert overview["counts"] == dict(ALL=4, ATTENTION=1, FUTURE=2, ORDERED=1)
    views = {item["source_row"]: item for item in page(current, ctx, refs=refs)["items"]}
    assert 6 not in views and 7 not in views
    assert views[8]["label"] == "交期待确认" and views[8]["can_order"] and not views[8]["batch_orderable"]
    assert views[8]["customer_due_date"] == "待定"
    assert views[9]["label"] == "原表已走货 · 缺少合同号"
    assert views[10]["label"] == "缺少订单身份" and views[10]["folded_old_batches"] == 1
    exported = load_workbook(BytesIO(schedule_workbook(current, ctx, refs=refs, expected_version=overview["version"]).getvalue()))
    total = list(exported["全厂总表"].values)[1:]
    assert exported.sheetnames == ["全厂总表", "折叠成员证据", "原表核对", "客户C1", "客户C2"]
    assert Counter(r[1] for r in total) == {QUEUE_NAMES[queue]: overview["counts"][queue] for queue in ("ATTENTION", "FUTURE", "ORDERED")}
    assert Counter(r[18] for r in total) == {"mixed": 4}
    assert {(r[17], r[18], r[13]) for r in list(exported["原表核对"].values)[1:]} == {
        (6, "mixed", "订单类型待核实"), (7, "mixed", "非正单退单记录"),
    }
    folded_rows = list(exported["折叠成员证据"].values)[1:]
    assert [(r[1], r[20]) for r in folded_rows] == [
        ("代表行", "mixed"), ("旧批次成员", "older-missing-contract"),
    ]
    assert next(r for r in total if r[17] == 8)[11:13] == ("下月中", "待定")
    all_sources = set()
    for offset in range(overview["counts"]["ALL"]):
        data = page(current, ctx, refs=refs, limit=1, offset=offset, expected_version=overview["version"])
        assert not all_sources.intersection(coords(data["items"]))
        all_sources.update(coords(data["items"]))
    assert all_sources == {(r[18], r[16], r[17]) for r in total}


def test_warehouse_manual_mark_stays_locked_on_quantity_amendment_and_cancellation():
    first_row = row(1)
    first_row["schedule_identity"] = key = identity(first_row)
    first = batch("marked", [first_row])
    quantity = batch("qty-after-mark", [first_row | dict(quantity=135)])
    cancelled = batch("cancel-after-mark", [first_row | dict(schedule_section="CANCELLED", quantity=0)])
    ctx = context()
    ctx.marks[key] = {"marked": True, "demand_snapshot": demand_snapshot(first_row)}
    for versions, expected in (
        ((first,), ("ORDERED", "线下已订")),
        ((first, quantity), ("ATTENTION", "排期有新变动待核")),
        ((first, quantity, cancelled), ("ATTENTION", "退单待核对")),
    ):
        result = page(effective(*versions), ctx)["items"][0]
        assert (result["queue"], result["label"]) == expected
        assert result["manual_ordered"] and not result["can_order"] and not result["batch_orderable"]


@pytest.mark.parametrize("order_type", ["备料单", "正单", "", "取消单"])
def test_nonzero_unplaced_cancellation_in_any_order_type_needs_quantity_review(order_type):
    value = row(1, order_type=order_type, quantity=40, schedule_section="CANCELLED")
    projection = effective(batch("preparation-cancel", [value]))
    ctx = context()
    result, = classified(projection, ctx)
    assert result.label == "取消数量待核"
    assert result.queue == ("ATTENTION" if order_type == "正单" else "DATA_ISSUE")
    assert bool(page(projection, ctx)["items"]) is (order_type == "正单")


@pytest.mark.parametrize("quantity", [0, 40])
def test_pending_preparation_should_hold_an_older_regular_order(quantity):
    formal = row(1, customer_due_date="2026-12-10")
    prepared = formal | dict(order_type="备料单", quantity=quantity)
    first = batch("regular", [formal], day="2026-12-01")
    changed = batch("prepared", [prepared], day="2026-12-03")
    late_upload = batch("late-older", [formal], day="2026-12-02")
    current = effective(first, changed, late_upload)
    found = page(current, context())["items"]
    assert all(item["batch_id"] != "prepared" for item in found)
    assert any(item.queue == "DATA_ISSUE" and item.source.batch.id == "prepared" for item in classified(current, context()))
    previous = next(item for item in found if item["batch_id"] == "regular")
    assert previous["label"] == "前版有效行 · 等待核实冲突"
    assert not previous["can_order"] and not previous["batch_orderable"]
    assert not any(item["batch_id"] == "late-older" for item in found)
    with pytest.raises(HTTPException, match="暂不能下单或标记"):
        current.guard(formal, "regular")
    corrected = batch("corrected", [formal], day="2026-12-04")
    restored = effective(first, changed, late_upload, corrected)
    assert page(restored, context())["items"][0]["can_order"]
    restored.guard(formal, "corrected")


def test_marked_order_losing_its_confirmed_delivery_date_needs_review():
    first_row = row(1, customer_due_date="2027-01-15", inspection_window="2027-01-10")
    first_row["schedule_identity"] = key = identity(first_row)
    modified = first_row | dict(customer_due_date=None, source_customer_due_date="下月中", date_review_required=True)
    ctx = context()
    ctx.marks[key] = {"marked": True, "demand_snapshot": demand_snapshot(first_row)}
    versions = effective(batch("marked", [first_row]), batch("unconfirmed-date", [modified]))
    result = page(versions, ctx)["items"][0]
    assert (result["queue"], result["label"]) == ("ATTENTION", "有效交期丢失待核")
    assert result["date_lost"] and not result["can_order"]
    assert result["changes"] == [{"field": "客户交期", "before": "2027-01-15", "after": "下月中"}]
    seeded_again = batch("reimport-unconfirmed-date", [modified])
    again = page(effective(batch("marked", [first_row]), batch("unconfirmed-date", [modified]), seeded_again), ctx)
    assert again["items"][0]["changes"] == result["changes"]
    blank = batch("empty", [modified | {"source_customer_due_date": ""}])
    assert not page(effective(batch("marked", [first_row]), blank), ctx)["items"][0]["date_lost"]

    inspection_only = first_row | dict(inspection_window=None, source_inspection_window="tbd", date_review_required=True)
    views = effective(batch("marked", [first_row]), batch("inspection-only", [inspection_only]))
    assert not page(views, ctx)["items"][0]["date_lost"]


@pytest.mark.parametrize("note", [
    ("客户通知暂停，RL-910-1 拆单\n" + "逐件核对纸箱样品版本，暂缓生产\n" * 3000)[:32760],
    "📦" * 16400 + "暂停，RL-910-1 拆单",
], ids=["multiline", "utf16"])
def test_excel_note_limit_should_not_drop_purchase_warnings(note):
    parent = complete(1) | dict(contract_no="RL-910-1")
    schedule = effective(batch("long-excel-note", [row(2, contract_no="RL-910-2", note=note)]))
    ctx = context(parent)
    exported = load_workbook(schedule_workbook(schedule, ctx, refs=References()))
    for name in ("全厂总表", "客户C1"):
        sheet = exported[name]
        details = sheet["N2"].value
        assert details.startswith("暂停 · 下单前核实\n先核实母单 RL-910-1（P-1）")
        assert "原表备注：" in details and "已截断" in details
        assert len(details.encode("utf-16-le")) <= 2 * 32767
        assert (sheet["E2"].value, sheet["J2"].value) == ("RL-910-2", 100)
    assert page(schedule, ctx)["items"][0]["note"] == note


def test_excel_exact_limit_keeps_original_note_and_warning_order():
    ctx = context()
    prefix = "暂停\n"
    first = effective(batch("sample", [row(1, note=prefix)]))
    label = page(first, ctx)["items"][0]["label"]
    template = f"{label}\n原表备注：{prefix}{{}}\n暂停 · 下单前核实"
    padding = "甲" * (32767 - len(template.format("")))
    schedule = effective(batch("exact-limit", [row(1, note=prefix + padding)]))
    exported = load_workbook(schedule_workbook(schedule, ctx))
    for name in ("全厂总表", "客户C1"):
        assert exported[name]["N2"].value == template.format(padding)
