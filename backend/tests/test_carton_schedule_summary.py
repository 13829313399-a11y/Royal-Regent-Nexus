"""Independent expected physical sources for the effective weekly schedule."""
from decimal import Decimal
from datetime import date
from io import BytesIO
from urllib.parse import unquote
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.carton_dashboard import Context, weekly_attention
from app.services.carton_schedule_location import resolve_location
from app.services.carton_schedule_summary import EffectiveSchedule, ScheduleSummaryFilters, classified, item_group, page


TODAY = date(2026, 12, 7)
FACTORY = "huaxing"


@pytest.mark.parametrize("factory", ["huakang-a", "huakang-b", "huadeng", "huaxing"])
def test_four_site_placement_evidence_keeps_queue_review_and_order_links(factory):
    from app.services.carton_schedule_summary import Item, Source
    from app.services.carton_schedule_summary_export import export_values

    source = Source(batch("demo", [], factory=factory), row(1))
    marked = Item(source, "ORDERED", "人工已下单", [], False, marked=True)
    assert marked.response()["label"] == "线下已订"
    assert marked.response()["orders"] == []
    assert export_values(marked)[13:15] == ("线下已订", "")
    orders = [{"order_no": "TEST-001", "status": "PENDING_SUPPLIER"}]
    issued = Item(source, "ORDERED", "已下单", orders, False)
    assert issued.response()["orders"] == orders
    assert export_values(issued)[13:15] == ("系统已下单", "TEST-001")
    assert issued.response()["queue"] == "ORDERED" and not issued.response()["can_order"]
    for label in ("退单历史", "已走货", "排期有新变动待核"):
        assert Item(source, "ORDERED", label, orders, False).display_label == label
    for status in ("DRAFT", "CONFIRMED", "CANCELLED"):
        pending = Item(source, "ATTENTION", "待核对并确认下单", [{**orders[0], "status": status}], False)
        assert pending.display_label == pending.label
    other = Source(batch("other", [], factory="huakang-c"), row(1))
    assert Item(other, "ORDERED", "已下单", orders, False).display_label == "已下单"


def row(index, customer="C1", *, physical=None, **fields):
    source = dict(template="unified-item", schedule_customer_code=customer, schedule_customer_name=f"客户{customer}",
                  contract_no=f"CT-{index}", item_no="I-1", source_reference=f"SO-{index}", order_type="正单",
                  schedule_section="PENDING", quantity=100, carton_rule="10",
                  source_sheet="ITEM", source_row=physical if physical is not None else index + 4,
                  customer_due_date="2027-01-20")
    return source | fields


def batch(name, rows, *, factory=FACTORY, rejected=False, day=None, timestamp=None, fingerprint=None, owner="C1"):
    return SimpleNamespace(id=name, status="REJECTED" if rejected else "CONFIRMED",
                           original_filename=name + ".xlsx", factory_id=factory, created_at="2026-12-07T08:00:00",
                           data=dict(rows=rows, schedule_customer={"customer_code": owner},
                                     schedule_coverage={"as_of_date": day},
                                     business_source={"received_at": timestamp, "semantic_sha256": fingerprint}))


def effective(*batches, factory=FACTORY):
    entries = [(b, index) for index, b in enumerate(batches, 1) if b.factory_id == factory]
    read = SimpleNamespace(ordered_entries=list(reversed(entries)), projection=lambda b: b.data, versions={})
    return EffectiveSchedule(read)


def context(*orders):
    customers = [dict(customer_code=f"C{i}", customer_name=f"客户C{i}", status="ACTIVE", factory_id=FACTORY)
                 for i in range(1, 8)]
    return Context(FACTORY, orders, customers, {}, {}, TODAY)


def coords(rows):
    return {(r["batch_id"], r["source_sheet"], r["source_row"]) for r in rows}


def location_read(*batches):
    for entry in batches:
        if not hasattr(entry, "import_type"):
            entry.import_type = "WEEKLY_SCHEDULE"
    return SimpleNamespace(
        ordered_entries=list(reversed(list(zip(batches, range(1, len(batches) + 1))))),
        batch={entry.id: entry for entry in batches}.get, projection=lambda entry: entry.data,
        references=SimpleNamespace(row_reasons=lambda *args: ()), versions={},
    )


def test_history_location_reaches_exact_versioned_third_page_and_never_guesses_a_new_source():
    first = batch("old", [row(120, customer_due_date="2027-02-01")])
    current = batch("current", [row(i) for i in range(1, 103)] + [
        row(120, physical=81, source_sheet="新版", customer_due_date="2027-02-01"),
    ])
    revoked = batch("revoked", [row(120)], rejected=True)
    read = location_read(first, current, revoked)
    ctx = context()
    result = resolve_location(read, ctx, first.id, "ITEM", 124)
    assert result["status"] == "SUPERSEDED"
    target = result["location"]
    assert target["requested"] == {"batch_id": "old", "source_sheet": "ITEM", "source_row": 124}
    assert target["target"] == {"batch_id": "current", "source_sheet": "新版", "source_row": 81}
    assert (target["page"], target["offset"]) == (3, 100)
    items = page(read.effective_summary, ctx, queue=target["queue"], offset=target["offset"],
                 expected_version=target["version"], refs=read.references)["items"]
    assert ("current", "新版", 81) in coords(items)
    assert resolve_location(read, ctx, current.id, "新版", 81)["status"] == "CURRENT"
    assert resolve_location(read, ctx, current.id, "ITEM", 150) == {"status": "MISSING"}
    assert resolve_location(read, ctx, revoked.id, "ITEM", 124) == {"status": "WITHDRAWN"}
    with pytest.raises(HTTPException, match="没有该历史批次"):
        resolve_location(read, ctx, "different-factory", "ITEM", 124)

    uncertain = batch("ambiguous", [row(120, physical=101), row(120, physical=102)])
    conflict = location_read(first, current, uncertain)
    assert resolve_location(conflict, ctx, first.id, "ITEM", 124) == {"status": "AMBIGUOUS"}
    duplicate = batch("duplicate-coordinate", [row(119, physical=19), row(120, physical=19)])
    assert resolve_location(location_read(duplicate), ctx, duplicate.id, "ITEM", 19) == {"status": "AMBIGUOUS"}


def test_history_location_preserves_folded_evidence_and_unbound_history():
    old = batch("old", [row(10, contract_no="")])
    main = batch("current", [row(10, contract_no="", physical=22)])
    unbound = batch("unbound", [row(17, customer="")], owner="")
    inspection = batch("inspection", [row(9)])
    inspection.import_type = "INSPECTION_SCHEDULE"
    read = location_read(old, main, unbound)
    read.batch = {entry.id: entry for entry in (old, main, unbound, inspection)}.get
    ctx = context()
    result = resolve_location(read, ctx, old.id, "ITEM", 14)
    assert result["status"] == "FOLDED"
    assert result["location"]["target"] == {"batch_id": "current", "source_sheet": "ITEM", "source_row": 22}
    assert resolve_location(read, ctx, unbound.id, "ITEM", 21) == {"status": "UNBOUND"}
    assert resolve_location(read, ctx, inspection.id, "ITEM", 13) == {"status": "NOT_WEEKLY"}
    example = batch("template", [row(11, contract_no="CTR-2608-001", note="模拟数据:正单")])
    assert resolve_location(location_read(example), ctx, example.id, "ITEM", 15) == {"status": "NO_CURRENT"}


def complete(index):
    return dict(id=f"P-{index}", order_no=f"P-{index}", customer_code="C1", status="COMPLETED",
                factory_id=FACTORY, contract_no=f"CT-{index}", item_no="I-1",
                customer_po=f"SO-{index}", product_order_quantity=100)


def test_supplier_shortcut_requires_one_unissued_order_and_an_uncontested_current_demand():
    pending = {**complete(1), "status": "CONFIRMED"}

    def offered(*orders, **fields):
        items = page(effective(batch("current", [row(1, **fields)])), context(*orders), queue="ALL")["items"]
        return items[0]["supplier_send_candidate"]

    assert offered(pending)
    assert not offered()
    assert not offered(complete(1))
    assert not offered({**pending, "status": "PENDING_SUPPLIER"})
    assert not offered(pending, {**pending, "id": "P-2", "order_no": "P-2"})
    assert not offered(pending, schedule_section="CANCELLED")
    assert not offered(pending, schedule_section="SHIPPED")
    assert not offered(pending, customer_po="CONFLICT", source_reference="ANOTHER-SO")


def test_large_snapshot_survives_dirty_four_row_update_with_seven_customers():
    large = batch("large", [row(i) for i in range(1, 1201)])
    other = [batch(f"customer-{i}", [row(1, f"C{i}", physical=4)], owner=f"C{i}") for i in range(2, 8)]
    four = batch("four", [row(1, physical=5, order_type=""), row(2, physical=6, contract_no=""),
                         row(3, physical=7), row(3, physical=8)])
    result = effective(large, *other, four)
    current = classified(result, context())
    assert {item.customer_label for item in current} == {f"客户C{i}" for i in range(1, 8)}
    expected = {("large", "ITEM", i + 4) for i in range(1, 1201)}
    expected |= {(f"customer-{i}", "ITEM", 4) for i in range(2, 8)}
    expected |= {("four", "ITEM", i) for i in range(5, 9)}
    assert coords([item.response() for item in current]) == expected
    assert coords([item.response() for item in current if item.queue == "DATA_ISSUE"]) == {("four", "ITEM", 5)}
    problems = page(result, context(), queue="FUTURE", filters=ScheduleSummaryFilters(change_type="PROBLEM"))
    assert coords(problems["items"]) == {("four", "ITEM", i) for i in range(6, 9)}
    assert not any(item["can_order"] for item in problems["items"])
    assert page(result, context(), customer_code="missing")["counts"] == {"ALL": 0, "ATTENTION": 0, "FUTURE": 0, "ORDERED": 0}
    for index in (1, 3):
        with pytest.raises(HTTPException, match="冲突"):
            result.guard(row(index), "large")
    corrected = batch("corrected", [row(3, quantity=114, schedule_change="REVIEW_REQUIRED")])
    fixed_items = classified(effective(large, *other, four, corrected), context())
    fixed = next(item for item in fixed_items if item.source.batch.id == "corrected")
    assert fixed.can_order and fixed.queue == "FUTURE"
    assert fixed.source.difference[0]["after"] == "114"
    assert {item.source.row["source_row"] for item in fixed_items if item.source.batch.id == "four"} == {5, 6}


def test_formal_rows_use_earliest_date_and_keep_unconfirmed_types_in_source_evidence():
    ctx = context()
    book = batch("near-far", [
        row(1, order_type="正式PO", customer_due_date="2027-01-20", inspection_window="2026-12-20"),
        row(2, order_type="加单", customer_due_date="2026-12-21", quantity=0),
        row(3, order_type="改单", customer_due_date="待定"),
        row(4, order_type="样板", customer_due_date="2026-12-08"),
        row(5, order_type="", customer_due_date="2026-12-08"),
        row(6, order_type="正单", customer_due_date="2026-12-20", contract_no="", reference=""),
    ])
    read = location_read(book)
    projection = effective(book)
    overview = page(projection, ctx)
    assert overview["counts"] == {"ATTENTION": 3, "FUTURE": 1, "ORDERED": 0, "ALL": 4}
    views = {item["source_row"]: item for item in overview["items"]}
    assert (views[5]["queue"], views[6]["queue"], views[7]["queue"], views[10]["queue"]) == (
        "ATTENTION", "FUTURE", "ATTENTION", "ATTENTION",
    )
    assert views[7]["label"] == "交期待确认"
    assert not views[6]["can_order"] and not views[10]["can_order"]
    assert (views[6]["label"], views[10]["label"]) == ("缺少有效订单数量", "缺少订单身份")
    assert resolve_location(read, ctx, book.id, "ITEM", 8) == {"status": "SOURCE_ONLY"}
    assert resolve_location(read, ctx, book.id, "ITEM", 9) == {"status": "SOURCE_ONLY"}
    ctx.schedule_queue = classified(projection, ctx)
    assert weekly_attention(ctx, "", "") == 3


def test_seven_uploads_clear_old_evidence_and_restore_after_rejection():
    first = batch("first", [row(1)], day="2026-12-02", timestamp="2026-12-07T07:00:00Z", fingerprint="first-file")
    newest = batch("newest-declared", [row(1, quantity=150)], day="2026-12-04", timestamp="2026-12-07T07:30:00Z")
    undated = batch("normal-arrival", [row(1, quantity=160)])
    old_date = batch("old-date", [row(1, quantity=80)], day="2026-12-03")
    old_sync = batch("old-sync", [row(1, quantity=33)], timestamp="2026-12-07T00:10:00-07:00")
    replay = batch("replayed", [row(1)], timestamp="2026-12-07T09:00:00Z", fingerprint="first-file")
    foreign = batch("other-factory", [row(1, quantity=15)], factory="huakang-a")
    error = batch("user-mistake", [row(1, quantity=70)])
    trail = (first, newest, undated, old_date, old_sync, replay, foreign, error)
    current = page(effective(*trail), context(), queue="FUTURE")
    assert coords(current["items"]) == {("user-mistake", "ITEM", 5)}
    error.status = "REJECTED"
    restored = page(effective(*trail), context(), queue="FUTURE")
    assert coords(restored["items"]) == {("normal-arrival", "ITEM", 5)}
    assert restored["items"][0]["changes"] == [{"field": "数量", "before": "150", "after": "160"}]
    assert current["version"] != restored["version"]


def test_terminal_blank_type_and_after_completion_changes():
    original = batch("initial", [row(i) for i in range(1, 8)])
    current = batch("explicit", [
        row(1, quantity=125), row(2, order_type=None, schedule_section="CANCELLED", quantity=None),
        row(3, order_type=None, schedule_section="SHIPPED"), row(4, order_type=None, schedule_section="SHIPPED"),
        row(5, order_type=None, schedule_section="CANCELLED", quantity=None),
        row(7, order_type=None, schedule_section="SHIPPED", quantity=130),
    ])
    next_shipped = batch("amended-terminal", [row(4, order_type="", schedule_section="SHIPPED", quantity=130)])
    ctx = context(complete(1), complete(2), complete(6), complete(7))
    schedule = effective(original, current, next_shipped)
    result = page(schedule, ctx)
    assert coords(result["items"]) == {("explicit", "ITEM", i) for i in (5, 6, 7, 9, 11)} | {
        ("amended-terminal", "ITEM", 8), ("initial", "ITEM", 10)}
    attention = {("explicit", "ITEM", 5), ("explicit", "ITEM", 6), ("amended-terminal", "ITEM", 8), ("explicit", "ITEM", 11)}
    assert coords(page(schedule, ctx, queue="ATTENTION")["items"]) == attention
    assert weekly_attention(SimpleNamespace(schedule_queue=classified(schedule, ctx)), "", "") == len(attention)


@pytest.mark.parametrize("count", (4, 5, 6, 13))
def test_each_queue_is_disjoint_and_page_version_cannot_mix_generations(count):
    rows = [row(i, customer_due_date="2026-12-09" if i % 3 else "2027-02-28",
                schedule_section="SHIPPED" if i % 3 == 1 else "PENDING") for i in range(1, count + 1)]
    start = batch("base", rows)
    schedule = effective(start)
    expected = {("base", "ITEM", i + 4) for i in range(1, count + 1)}
    ctx = context()

    def browse(queue):
        seen = set()
        first = page(schedule, ctx, queue=queue, limit=5)
        total = first["counts"][queue]
        for offset in range(0, total, 5):
            current = page(schedule, ctx, queue=queue, limit=5, offset=offset, expected_version=first["version"])
            new = coords(current["items"])
            assert len(new) == len(current["items"]) and new.isdisjoint(seen)
            seen |= new
        assert len(seen) == total
        return seen, first["version"]

    all_rows, version = browse("ALL")
    attention, future, history = (browse(queue)[0] for queue in ("ATTENTION", "FUTURE", "ORDERED"))
    assert all_rows == expected == attention | future | history
    assert attention.isdisjoint(future) and attention.isdisjoint(history) and future.isdisjoint(history)
    assert coords(page(schedule, ctx, queue="ATTENTION")["items"]) == {
        ("base", "ITEM", i + 4) for i in range(1, count + 1) if i % 3 == 2}
    with pytest.raises(HTTPException, match="刷新"):
        page(effective(start, batch("update", [row(1, quantity=111)])), ctx,
             offset=5, limit=5, expected_version=version)



def test_api_refuses_dirty_source_then_restores_and_cites_withdrawn_order_origin(monkeypatch):
    from test_carton_item_schedule import _prepare_schedule_customer, source_row
    from test_carton_procurement_api import _order_payload
    from test_carton_schedule_demand_review import source, upload
    from test_molding_sample_api import login_as, make_client

    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        base = "/api/carton-procurement"
        params = {"factory_id": "huaxing"}
        values = source_row(contract="ISOLATED-SOURCE")
        values[3] = "PO-SUMMARY"
        good = upload(client, "summary-good.xlsx", [values])
        dirty = values.copy()
        dirty[0] = ""
        bad = upload(client, "summary-dirty.xlsx", [dirty])

        def api_page():
            result = client.get(base + "/schedule-summary", params=params)
            assert result.status_code == 200, result.text
            return result.json()

        from test_carton_schedule_final_closure import seed_legacy_rejection

        result = api_page()
        assert coords(result["items"]) == {(good["id"], "子弹枪ITEM表", 4)}
        assert result["counts"] == {"ALL": 1, "ATTENTION": 0, "FUTURE": 0, "ORDERED": 1}
        raw = client.get(base + "/schedule-summary/location", params=params | source(bad))
        assert raw.status_code == 200 and raw.json()["status"] == "SOURCE_ONLY"
        dashboard = client.get(base + "/dashboard/workspace", params=params)
        assert dashboard.status_code == 200, dashboard.text
        assert dashboard.json()["weekly_attention_count"] == result["counts"]["ATTENTION"]

        body = _order_payload() | dict(contract_no=values[1], item_no=values[5], customer_po=values[3],
                                      product_order_quantity=360, schedule_source=source(good))
        assert client.post(base + "/orders", json=body).status_code == 409
        result = client.post(base + "/schedule-order-marks", json=params | source(good) | {"marked": True})
        assert result.status_code == 409
        seed_legacy_rejection(bad)
        assert coords(api_page()["items"]) == {(good["id"], "子弹枪ITEM表", 4)}
        created = client.post(base + "/orders", json=body)
        assert created.status_code == 201, created.text
        order_no = created.json()["order_no"]
        assert api_page()["items"][0]["orders"] == [{"status": created.json()["status"], "order_no": order_no}]

        def history():
            result = client.get(base + f"/orders/{order_no}/schedule-changes", params=params)
            assert result.status_code == 200, result.text
            return result.json()["items"]

        assert coords(history()) == {(good["id"], "子弹枪ITEM表", 4)}
        seed_legacy_rejection(good)
        assert api_page()["items"] == []
        assert coords(history()) == {(good["id"], "子弹枪ITEM表", 4)}
        origin = client.get(base + f"/imports/{good['id']}", params=params)
        assert origin.status_code == 200 and origin.json()["status"] == "REJECTED"



def test_item_parser_preserves_po_only_and_missing_type_column_as_evidence():
    from io import BytesIO
    from openpyxl import load_workbook
    from test_carton_item_schedule import source_row, workbook
    from app.services.carton_procurement_imports import _parse_weekly

    po_only = ["", "", "", "PO-ONLY", "", "", "", None, None, None, None]
    xlsx = load_workbook(BytesIO(workbook([source_row(), po_only])))
    xlsx["子弹枪ITEM表"].delete_cols(1)
    content = BytesIO()
    xlsx.save(content)
    parsed = _parse_weekly("short.xlsx", content.getvalue())
    assert [(row.get("source_row"), row.get("customer_po")) for row in parsed["rows"]] == [
        (4, "0989551378"), (5, "PO-ONLY"),
    ]
    assert all(row["match_status"] == "REVIEW_REQUIRED" for row in parsed["rows"])

def test_date_ranges_match_any_valid_token_and_sort_by_first_matching_token():
    schedule = effective(batch("mixed-dates", [
        row(1, inspection_window="2026-12-10 / 2026-12-22", customer_due_date="2027-01-18"),
        row(2, inspection_window="2026-12-18"),
        row(3, inspection_window="2026-12-16", source_inspection_window="2026-12-21 / 2026-02-30"),
        row(4, inspection_window="TBD"),
    ]))
    query = dict(date_field="INSPECTION", date_from=date(2026, 12, 17), date_to=date(2026, 12, 22))
    ascend = ScheduleSummaryFilters(**query, sort="DUE_ASC")
    descend = ScheduleSummaryFilters(**query, sort="DUE_DESC")
    first = page(schedule, context(), filters=ascend, limit=2)
    second = page(schedule, context(), filters=ascend, offset=2, limit=2, expected_version=first["version"])
    assert [item["contract_no"] for item in first["items"] + second["items"]] == ["CT-2", "CT-3", "CT-1"]
    assert sum(first["counts"][key] for key in ("ATTENTION", "FUTURE", "ORDERED")) == first["counts"]["ALL"] == 3
    assert [item["contract_no"] for item in page(schedule, context(), filters=descend)["items"]] == ["CT-1", "CT-3", "CT-2"]
    for sort, expected in (("DUE_ASC", ["CT-1", "CT-3", "CT-2", "CT-4"]),
                           ("DUE_DESC", ["CT-2", "CT-3", "CT-1", "CT-4"])):
        result = page(schedule, context(), filters=ScheduleSummaryFilters(date_field="INSPECTION", sort=sort))
        assert [item["contract_no"] for item in result["items"]] == expected


def test_summary_filters_and_group_counts_are_global_before_pagination():
    older = batch("older", [row(1), row(2, carton_rule="6/12"), row(3, order_type=""),
                            row(4, schedule_section="SHIPPED"), row(8, "C2")])
    newer = batch("newer", [row(5, item_no="Ｉ－１", order_type="加单"), row(6, order_type="改单", carton_rule="6/12")])
    schedule = effective(older, newer)
    ctx = context()
    for criteria, expected in (
        ({"order_type": "FORMAL"}, {1, 2, 4, 8}),
        ({"order_type": "ADDITION", "order_status": "UNPLACED", "schedule_section": "PENDING"}, {5}),
        ({"order_type": "REVISION"}, {6}),
        ({"order_type": "MISSING", "order_status": "REVIEW", "change_type": "PROBLEM"}, set()),
        ({"schedule_section": "SHIPPED"}, {4}),
        ({"schedule_section": "CANCELLED", "change_type": "CANCELLED"}, set()),
    ):
        result = page(schedule, ctx, filters=ScheduleSummaryFilters(**criteria))
        assert {int(item["contract_no"].split("-")[-1]) for item in result["items"]} == expected
        assert sum(result["counts"][kind] for kind in ("ATTENTION", "FUTURE", "ORDERED")) == result["counts"]["ALL"] == len(expected)
    setup = dict(customer_code="C1", item_no="i-1", has_inner_box=False)
    first = page(schedule, ctx, search="CT-1", limit=1)
    assert first["items"][0]["same_item_batch_count"] == 2
    picked = item_group(schedule, ctx, **setup, search="CT-1", expected_version=first["version"])
    assert coords(picked["rows"]) == {("older", "ITEM", 5), ("newer", "ITEM", 9)}
    assert {item["contract_no"] for item in picked["rows"] if item["inside_filters"]} == {"CT-1"}
    assert picked["excluded"]["装箱结构不同需单独办理"] == 2
    assert sum(picked["excluded"].values()) == 3
    with pytest.raises(HTTPException) as outdated:
        item_group(effective(older, newer, batch("late", [row(1, quantity=112)])), ctx, **setup,
                   expected_version=picked["version"])
    assert outdated.value.status_code == 409


def test_review_classifier_uses_live_anomalies_and_retains_recovered_batch_sources():
    schedule = effective(batch("initial", [
        row(1, match_status="AMBIGUOUS"),
        row(2, schedule_change="REVIEW_REQUIRED", carton_rule="０ ／ ２４"),
        row(3, schedule_change="NEW"),
        row(4, customer_due_date="2027-01-20", manual_ordered=True),
    ]))
    ctx = context()
    problem = page(schedule, ctx, filters=ScheduleSummaryFilters(order_status="REVIEW", change_type="PROBLEM"))
    assert [item["contract_no"] for item in problem["items"]] == ["CT-1"]
    new = page(schedule, ctx, filters=ScheduleSummaryFilters(change_type="NEW"))
    assert [item["contract_no"] for item in new["items"]] == ["CT-3"]
    picked = item_group(schedule, ctx, customer_code="C1", item_no="I-1", has_inner_box=False)
    assert "CT-2" in {item["contract_no"] for item in picked["rows"]}


def test_change_and_order_filters_follow_live_marks_and_cancellation():
    schedule = effective(
        batch("first", [row(1), row(2), row(3)]),
        batch("changes", [row(1, quantity=124), row(2, schedule_section="CANCELLED")]),
    )
    ctx = context()
    for key, item in schedule.good.items():
        if item.row["contract_no"] in {"CT-2", "CT-3"}:
            item.row["schedule_identity"] = key
            ctx.marks[key] = {"marked": True}
    for criteria, expected in (
        (dict(order_status="ORDERED"), {"CT-3"}),
        (dict(change_type="MODIFIED", date_from=date(2027, 1, 20), date_to=date(2027, 1, 20)), {"CT-1"}),
        (dict(change_type="CANCELLED", order_status="REVIEW", schedule_section="CANCELLED"), {"CT-2"}),
    ):
        counts = page(schedule, ctx, filters=ScheduleSummaryFilters(**criteria))
        assert {item["contract_no"] for item in counts["items"]} == expected
        assert sum(counts["counts"][kind] for kind in ("ATTENTION", "FUTURE", "ORDERED")) == counts["counts"]["ALL"]


def test_version_changes_when_a_shipped_mark_changes_without_changing_its_queue():
    shipped = effective(batch("first", [row(1, schedule_section="SHIPPED")]))
    key, source = next(iter(shipped.good.items()))
    source.row["schedule_identity"] = key
    ctx = context()
    marked_ctx = context()
    marked_ctx.marks[key] = {"marked": True}
    before = page(shipped, marked_ctx)
    after = page(shipped, ctx)
    marked_row, = before["items"]
    unmarked_row, = after["items"]
    assert marked_row["queue"] == unmarked_row["queue"] == "ORDERED"
    assert marked_row["manual_ordered"] is True
    assert unmarked_row["manual_ordered"] is False
    assert {**marked_row, "manual_ordered": False} == unmarked_row
    assert before["version"] != after["version"]
    with pytest.raises(HTTPException) as outdated:
        page(shipped, ctx, expected_version=before["version"], offset=1,
             filters=ScheduleSummaryFilters(order_status="ORDERED"))
    assert outdated.value.status_code == 409


def test_cross_batch_marks_check_every_row_and_commit_once(monkeypatch, tmp_path):
    import test_molding_sample_api
    from sqlalchemy import func, select
    from test_carton_item_schedule import _prepare_schedule_customer, source_row
    from test_carton_schedule_demand_review import source, upload
    from test_molding_sample_api import login_as, make_client

    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        first = source_row(contract="MIXED-A")
        first[3] = "PO-MARK-A"
        second = source_row(contract="MIXED-B")
        second[3] = "PO-MARK-B"
        first_batch = upload(client, "marks-a.xlsx", [first])
        second_batch = upload(client, "marks-b.xlsx", [second])

        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent

        def marked_events():
            with SessionLocal() as db:
                return db.scalar(select(func.count()).select_from(CartonAuditEvent)
                                 .where(CartonAuditEvent.event_type == "SCHEDULE_ORDER_MARK_CHANGED"))

        base = "/api/carton-procurement"
        params = {"factory_id": FACTORY}
        first_summary = client.get(base + "/schedule-summary", params=params)
        assert first_summary.status_code == 200, first_summary.text
        row_data = first_summary.json()["items"]
        assert len(row_data) == 2 and {r["same_item_batch_count"] for r in row_data} == {2}
        group_args = params | {"customer_code": row_data[0]["customer_code"], "item_no": row_data[0]["item_no"],
                               "has_inner_box": "false", "expected_version": first_summary.json()["version"]}
        group = client.get(base + "/schedule-summary/item-group", params=group_args)
        assert group.status_code == 200, group.text
        assert {r["batch_id"] for r in group.json()["rows"]} == {first_batch["id"], second_batch["id"]}

        newer = second.copy()
        newer[7] = 500
        newest_batch = upload(client, "marks-b-newer.xlsx", [newer])
        assert client.get(base + "/schedule-summary/item-group", params=group_args).status_code == 409
        payload = {**params, "marked": True, "rows": [source(first_batch), source(second_batch)]}
        before = marked_events()
        denied = client.post(base + "/schedule-order-marks/bulk", json=payload)
        assert denied.status_code == 409, denied.text
        assert marked_events() == before

        payload["rows"][1] = source(newest_batch)
        accepted = client.post(base + "/schedule-order-marks/bulk", json=payload)
        assert accepted.status_code == 200 and accepted.json()["changed_count"] == 2, accepted.text
        assert marked_events() == before + 2
        assert client.post(base + "/schedule-order-marks/bulk", json=payload).status_code == 409
        assert marked_events() == before + 2


def test_workbook_retains_safe_text_and_separates_customer_codes():
    from openpyxl import load_workbook
    from app.services.carton_schedule_summary_export import schedule_workbook

    ctx = context()
    prefix = "客户超长名称" * 7
    ctx.customers[0]["customer_name"] = prefix + "/:*?[甲]"
    ctx.customers[1]["customer_name"] = prefix + "\\:*?[乙]"
    ctx.customers[2]["customer_name"] = "全厂总表"
    effective_schedule = effective(batch("valid", [
        row(1, contract_no="=1+1", item_no="+123", customer_po="-045", product_name="@item"),
        row(2, "C2", quantity=88, customer_po="000123"),
        row(3, "C3", schedule_section="SHIPPED"),
        row(4, "", schedule_customer_name="", customer_name=""),
    ]), batch("withdrawn", [row(99)], rejected=True))
    book = load_workbook(schedule_workbook(effective_schedule, ctx))
    assert book.sheetnames[0] == "全厂总表"
    assert book.sheetnames[-1] == "未绑定客户"
    assert len(book.sheetnames) == len({title.casefold() for title in book.sheetnames}) == 5
    assert "全厂总表 (2)" in book.sheetnames
    assert all(len(title.encode("utf-16-le")) <= 62 and not any(c in title for c in set(r"\/*?:[]"))
               for title in book.sheetnames)
    assert any(title.endswith("(2)") and title.startswith("客户超长名称") for title in book.sheetnames)
    total = book.worksheets[0]
    assert total.freeze_panes == "A2" and total.auto_filter.ref == "A1:V5"
    formula_row = next(cells for cells in total.iter_rows(min_row=2) if cells[4].value == "=1+1")
    for column, value in ((4, "=1+1"), (5, "+123"), (7, "-045"), (6, "@item")):
        assert formula_row[column].value == value and formula_row[column].data_type == "s"
    assert any(values[7] == "000123" and values[9] == 88 for values in total.values)
    header, *records = list(total.values)
    assert {values[header.index("来源批次 ID")] for values in records} == {"valid"}


def test_schedule_summary_export_matches_all_pages_and_checks_factory_permissions(monkeypatch, tmp_path):
    from openpyxl import load_workbook
    import test_molding_sample_api
    from test_carton_item_schedule import _prepare_schedule_customer, source_row
    from test_carton_schedule_demand_review import upload
    from test_molding_sample_api import grant_permission_override, login_as, make_client

    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        seed = source_row(contract="EXPORT-KEEP")
        latest = source_row(contract="EXPORT-NEW")
        rejected = source_row(contract="EXPORT-UNDO")
        first = upload(client, "kept.xlsx", [seed])
        second = upload(client, "second.xlsx", [latest])
        withdrawn = upload(client, "undone.xlsx", [rejected])
        base = "/api/carton-procurement"
        from test_carton_schedule_final_closure import seed_legacy_rejection
        seed_legacy_rejection(withdrawn)

        grant_permission_override("carton_warehouse", "carton_procurement:read",
                                  factory_id=FACTORY, department="pmc-warehouse")
        login_as(client, "carton_warehouse")
        params = {"factory_id": FACTORY, "queue": "ALL", "limit": 1}
        before = client.get(base + "/schedule-summary", params=params)
        assert before.status_code == 200, before.text
        first_page = before.json()
        after = client.get(base + "/schedule-summary", params=params | {
            "offset": 1, "expected_version": first_page["version"],
        })
        assert after.status_code == 200, after.text
        summary_rows = first_page["items"] + after.json()["items"]

        result = client.get(base + "/schedule-summary/export", params=params | {"search": "NONEXISTENT"})
        assert result.status_code == 200, result.text[:300]
        assert result.headers["cache-control"] == "private, no-store"
        assert "华兴_全厂最新有效排期_" in unquote(result.headers["content-disposition"])
        book = load_workbook(BytesIO(result.content))
        assert book.sheetnames == ["全厂总表", "折叠成员证据", first_page["items"][0]["customer_name"]]
        whole = list(book.worksheets[0].values)[1:]
        assert list(book["折叠成员证据"].values)[1:] == []
        assert list(book[first_page["items"][0]["customer_name"]].values)[1:] == whole
        assert len(whole) == first_page["counts"]["ALL"] == 2
        assert [(r[18], r[16], r[17]) for r in whole] == [
            (r["batch_id"], r["source_sheet"], r["source_row"]) for r in summary_rows
        ]
        assert {r[18] for r in whole} == {first["id"], second["id"]}
        forbidden = client.get(base + "/schedule-summary/export", params={"factory_id": "huakang-a"})
        assert forbidden.status_code == 403, forbidden.text

def test_cancelled_preparation_retires_only_its_prior_conflict_and_keeps_other_conflicts():
    old = batch("old", [row(1), row(1, physical=7), row(2), row(2, physical=8)])
    new = batch("new", [row(1, order_type="备料单", schedule_section="CANCELLED", quantity=0),
                        row(3, order_type="取消单", schedule_section="CANCELLED", quantity=20)])
    projection = effective(old, new)
    ctx = context()
    result = page(projection, ctx)
    assert result["counts"] == {"ATTENTION": 0, "FUTURE": 2, "ORDERED": 0, "ALL": 2}
    assert coords(result["items"]) == {("old", "ITEM", 6), ("old", "ITEM", 8)}
    assert {item.label for item in classified(projection, ctx) if item.queue == "DATA_ISSUE"} == {
        "非正单退单记录", "取消数量待核",
    }


def test_examples_leave_live_counts_and_unidentified_shipped_rows_keep_source():
    sample = row(1, contract_no="CTR-2608-001", item_no="", note="模拟数据：首单", physical=4)
    old = batch("old", [sample], factory="huakang-a")
    current = batch("current", [row(1, contract_no="CTR-2608-003", note="模拟数据：正单", physical=4),
                                row(2, contract_no="", schedule_section="SHIPPED", schedule_customer_name="Green Toys"),
                                row(3, contract_no="", note="客户要求核对模拟数据")], factory="huakang-a")
    schedule = effective(old, current, factory="huakang-a")
    result = page(schedule, context())
    assert result["counts"] == {"ATTENTION": 0, "FUTURE": 1, "ORDERED": 1, "ALL": 2}
    assert all(not entry["contract_no"].startswith("CTR-2608-") for entry in result["items"] if entry["contract_no"])
    assert len(old.data["rows"]) == 1 and len(current.data["rows"]) == 3
    assert next(r for r in result["items"] if r["queue"] == "ORDERED")["source_row"] == 6



def test_only_sufficient_confirmed_split_suppresses_child_reorder():
    order = complete(1)
    target = {"contract_no": "CT-2", "customer_po": "SO-2", "product_quantity": 80,
              "lines": [{"packaging_type": "普通箱", "unit": "个", "pending_quantity": "8", "stock": []}]}
    plan = {"item_no": "I-1", "status": "ACTIVE", "targets": [target]}
    order["split_records"] = [plan]
    schedule = effective(batch("older", [row(2, quantity=70)]), batch("children", [
        row(2, quantity=80, customer_due_date="2026-12-10"),
        row(3, quantity=80, customer_due_date="2026-12-10", note="CT-1拆单"),
        row(2, physical=22, source_reference="SO-NEW", customer_po="", quantity=80, customer_due_date="2026-12-10"),
    ]))
    def projected():
        return {entry["source_reference"]: entry for entry in page(schedule, context(order))["items"]}
    assert projected()["SO-2"]["label"] == "母单已覆盖，无需再下"
    assert not projected()["SO-2"]["can_order"]
    assert projected()["SO-3"]["can_order"]
    assert projected()["SO-NEW"]["can_order"]
    target["product_quantity"] = 79
    assert projected()["SO-2"]["queue"] == "ATTENTION"
    target["product_quantity"] = 80
    target["lines"][0]["pending_quantity"] = "7"
    assert projected()["SO-2"]["queue"] == "ATTENTION"
    target["lines"][0]["pending_quantity"] = "8"
    plan["status"] = "PENDING_WAREHOUSE"
    target["product_quantity"] = 80
    assert projected()["SO-2"]["queue"] == "ATTENTION"


def test_split_note_is_a_hint_and_raw_note_is_visible_without_locking():
    order = complete(1) | {"contract_no": "RL-100-1", "product_order_quantity": Decimal("7000")}
    schedule = effective(batch("earlier", [
        row(2, contract_no="RL-100-2", note="RL-100-1拆单"),
    ]), batch("current", [
        row(2, contract_no="RL-100-2", note="拆单，客通知暂停", customer_due_date="2026-12-10"),
        row(3, contract_no="RL-100-3", note="RL-100-2拆单", customer_due_date="2026-12-10"),
    ]))
    items = {entry["contract_no"]: entry for entry in page(schedule, context(order))["items"]}
    for entry in items.values():
        assert entry["mother_hint"]["contract_no"] == "RL-100-1"
        assert entry["mother_hint"]["product_order_quantity"] == "7000"
        assert entry["queue"] == "ATTENTION"
        assert entry["can_order"]
    assert items["RL-100-2"]["note"] == "拆单，客通知暂停"
    assert items["RL-100-2"]["paused"]



def test_original_archive_is_exact_scoped_and_never_falls_back_to_a_previous_batch():
    from hashlib import sha256
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models.carton_procurement import CartonAuditEvent
    from app.models.customer_order_ledger import OrderLedgerSource
    from app.services.carton_schedule_original import archive, latest_original

    content = b"PK exact original with all tabs"
    digest = sha256(content).hexdigest()
    missing = batch("latest-no-bytes", [row(1)])
    missing.source_sha256 = "0" * 64
    saved = batch("archived", [row(1)])
    saved.source_sha256 = digest
    other_customer = batch("other-customer", [row(1, "C2")], owner="C2")
    other_customer.source_sha256 = digest
    read = SimpleNamespace(factory=FACTORY, ordered_entries=[(other_customer, 3), (missing, 2), (saved, 1)],
                           coverage_summary=lambda batch: batch.data)
    engine = create_engine("sqlite://")
    OrderLedgerSource.__table__.create(engine)
    CartonAuditEvent.__table__.create(engine)
    with Session(engine) as db:
        read.db = db
        archive(db, FACTORY, "C1", saved.original_filename, digest, content)
        db.flush()
        with pytest.raises(HTTPException, match="原件未留存"):
            latest_original(read, "C1")
        missing.status = "REJECTED"
        with pytest.raises(HTTPException, match="原件未留存"):
            latest_original(read, "C2")
        assert latest_original(read, "C1") == (saved.original_filename, content)
        db.query(OrderLedgerSource).one().content = b"different bytes"
        db.flush()
        with pytest.raises(HTTPException, match="原件未留存"):
            latest_original(read, "C1")


@pytest.mark.parametrize("index,quantity,due,ordered,inspection,days", [
    (7, 2272, "2027-02-16", "2027-01-21", "2027-02-09", -26),
    (8, 3228, "2027-02-28", "2027-01-29", "2027-02-21", -30),
])
def test_order_difference_is_independent_of_import_history(index, quantity, due, ordered, inspection, days):
    demand = row(index, quantity=quantity, customer_due_date=due, inspection_window=inspection)
    order = dict(complete(index), status="CONFIRMED", product_order_quantity=quantity, customer_due_date=ordered)
    ctx = context(order)
    first = batch("first", [demand])
    gap = batch("gap", [dict(demand, inspection_window=None)])
    restored = batch("restored", [demand])
    repeat = batch("repeat", [demand])
    for history in ((first,), (gap, restored), (first, gap, restored), (first, gap, restored, repeat)):
        result, = classified(effective(*history), ctx)
        assert result.label == "与排期有差异"
        assert not result.supplier_send_candidate and result.change_type != "MODIFIED"
        assert not result.changes and not result.after_order_change
        assert result.response()["order_differences"] == [
            dict(field="customer_due_date", schedule=due, order=ordered, delta=days, timing=[])]
    matched = context(dict(order, customer_due_date=due))
    clean, = classified(effective(first, gap, restored, repeat), matched)
    assert not clean.changes and not clean.order_differences and clean.supplier_send_candidate


def test_real_edit_after_gap_and_order_timing_are_independent():
    first = batch("first", [row(1, inspection_window="2027-01-01")])
    gap = batch("gap", [row(1, inspection_window="")])
    changed = batch("new", [row(1, inspection_window="2027-01-02", quantity=120)])
    latest = effective(first, gap, changed)
    pending = dict(complete(1), status="CONFIRMED")
    ctx = context(pending)
    ctx.draft_basis = lambda key, identifier: (2, gap.data["rows"][0])
    item, = classified(latest, ctx)
    assert item.after_order_change and not item.supplier_send_candidate
    assert item.order_differences[0]["delta"] == "-20"
    assert {"field": "验货日期", "before": "2027-01-01", "after": "2027-01-02"} in item.changes
    ctx.draft_basis = lambda key, identifier: (4, changed.data["rows"][0])
    later, = classified(latest, ctx)
    assert later.label == "与排期有差异" and not later.after_order_change
    repeated = effective(first, gap, changed, batch("again", changed.data["rows"]))
    unchanged, = classified(repeated, context())
    assert not unchanged.changes and not unchanged.source.previous_source
    ctx.draft_basis = lambda key, identifier: (2, gap.data["rows"][0])
    again, = classified(repeated, ctx)
    assert not again.changes and not again.supplier_send_candidate and again.after_order_change
    ambiguous, = classified(latest, context(pending, dict(pending, id="other")))
    assert not ambiguous.order_differences and not ambiguous.after_order_change


def test_identical_retry_preserves_unreviewed_inspection_change_but_not_an_aligned_edit():
    first = row(1, inspection_window="2027-01-01")
    latest = row(1, inspection_window="2027-01-02")
    gap = row(1, inspection_window=None)
    ctx = context(dict(complete(1), status="CONFIRMED"))
    ctx.draft_basis = lambda key, identifier: (1, first)
    versions = [batch("first", [first]), batch("new", [latest]), batch("repeat", [latest])]
    result, = classified(effective(*versions), ctx)
    assert not result.changes and not result.order_differences
    assert result.after_order_change and not result.supplier_send_candidate
    ctx.draft_basis = lambda key, identifier: (3, latest)
    aligned, = classified(effective(*versions[:2]), ctx)
    assert aligned.label == "待核对并确认下单" and aligned.supplier_send_candidate
    ctx.draft_basis = lambda key, identifier: (2, gap)
    restored, = classified(effective(versions[0], batch("blank", [gap]), batch("restored", [first])), ctx)
    assert not restored.after_order_change and not restored.supplier_send_candidate
    assert "排期资料待核对" in restored.label
