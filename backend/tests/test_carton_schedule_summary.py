"""Independent expected physical sources for the effective weekly schedule."""
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.carton_dashboard import Context, weekly_attention
from app.services.carton_schedule_summary import EffectiveSchedule, classified, page


TODAY = date(2026, 12, 7)
FACTORY = "huaxing"


def row(index, customer="C1", *, physical=None, **fields):
    source = dict(template="unified-item", schedule_customer_code=customer, schedule_customer_name=f"客户{customer}",
                  contract_no=f"CT-{index}", item_no="I-1", source_reference=f"SO-{index}", order_type="正单",
                  schedule_section="PENDING", quantity=100, carton_rule="10",
                  source_sheet="ITEM", source_row=physical if physical is not None else index + 4,
                  customer_due_date="2027-01-20")
    return source | fields


def batch(name, rows, *, factory=FACTORY, rejected=False, day=None, timestamp=None, fingerprint=None, owner="C1"):
    return SimpleNamespace(id=name, status="REJECTED" if rejected else "CONFIRMED",
                           original_filename=name + ".xlsx", factory_id=factory,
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


def complete(index):
    return dict(id=f"P-{index}", order_no=f"P-{index}", customer_code="C1", status="COMPLETED",
                factory_id=FACTORY, contract_no=f"CT-{index}", item_no="I-1",
                customer_po=f"SO-{index}", product_order_quantity=100)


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
    assert coords(page(result, context(), queue="ATTENTION")["items"]) == {("four", "ITEM", i) for i in range(5, 9)}
    assert page(result, context(), customer_code="missing")["counts"] == {"ALL": 0, "ATTENTION": 0, "FUTURE": 0, "ORDERED": 0}
    for index in (1, 3):
        with pytest.raises(HTTPException, match="冲突"):
            result.guard(row(index), "large")
    corrected = batch("corrected", [row(3, quantity=114, schedule_change="REVIEW_REQUIRED")])
    fixed_items = classified(effective(large, *other, four, corrected), context())
    fixed = next(item for item in fixed_items if item.source.batch.id == "corrected")
    assert fixed.can_order and fixed.queue == "ATTENTION"
    assert fixed.source.difference[0]["after"] == "114"
    assert {item.source.row["source_row"] for item in fixed_items if item.source.batch.id == "four"} == {5, 6}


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
    current = page(effective(*trail), context(), queue="ATTENTION")
    assert coords(current["items"]) == {("user-mistake", "ITEM", 5)}
    error.status = "REJECTED"
    restored = page(effective(*trail), context(), queue="ATTENTION")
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

        def withdraw(batch):
            result = client.post(base + f"/imports/{batch['id']}/undo",
                                 json=params | {"reason": "测试撤销错误文件"})
            assert result.status_code == 200, result.text

        result = api_page()
        assert coords(result["items"]) == {(good["id"], "子弹枪ITEM表", 4), (bad["id"], "子弹枪ITEM表", 4)}
        assert result["counts"] == {"ALL": 2, "ATTENTION": 1, "FUTURE": 0, "ORDERED": 1}
        dashboard = client.get(base + "/dashboard/workspace", params=params)
        assert dashboard.status_code == 200, dashboard.text
        assert dashboard.json()["weekly_attention_count"] == result["counts"]["ATTENTION"]

        body = _order_payload() | dict(contract_no=values[1], item_no=values[5], customer_po=values[3],
                                      product_order_quantity=360, schedule_source=source(good))
        assert client.post(base + "/orders", json=body).status_code == 409
        result = client.post(base + "/schedule-order-marks", json=params | source(good) | {"marked": True})
        assert result.status_code == 409
        withdraw(bad)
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
        withdraw(good)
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
