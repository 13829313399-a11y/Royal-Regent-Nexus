"""Voluntary in-system disputes, independently signed snapshots and safe source comparisons."""
from decimal import Decimal

from test_carton_bilateral_monthly import EXTERNAL, INTERNAL, actions, signed_excel
from test_carton_monthly_settlement_read_only import BASE, SUPPLIER, read_month
from test_carton_monthly_snapshots import QUERY, command
from test_carton_price_corrections_integrated import (
    actors, finish, ok, order, raw_snapshot, receive, submit_price,
)


def test_disputed_sources_match_both_ledgers_and_freeze_at_next_first_signature(actors):
    warehouse, supplier = actors.supervisor, actors.supplier
    a = receive(actors, quantity="10", price="4.60", vendor_price="4.60")
    actors.line_id = next(line["id"] for line in order(actors)["lines"] if line["id"] != actors.line_id)
    b = receive(actors, quantity="2", price="3", vendor_price="3")
    before = raw_snapshot()
    old = read_month(warehouse, BASE, QUERY)
    assert old["dispute_history"] == [] and old["totals"]["net"] == "52.00"
    ok(warehouse.post(INTERNAL + "submit", json=command(old)))
    work = read_month(supplier, SUPPLIER, QUERY)
    keys = ["RECEIPT:" + src["line_id"] for src in (a, b)]
    cmd = command(work) | {"reason": "两行请查原价，第一批约定单价4.50元", "source_keys": keys}
    first = ok(supplier.post(EXTERNAL + "dispute", json=cmd))
    assert ok(supplier.post(EXTERNAL + "dispute", json=cmd | {"source_keys": keys[::-1]})) == first
    assert supplier.post(EXTERNAL + "dispute", json=cmd | {"source_keys": keys[:1]}).status_code == 409
    work = read_month(warehouse, BASE, QUERY)
    assert work["status"] == "DISPUTED" and not work["confirmed_versions"]
    assert raw_snapshot() == before
    record, = work["dispute_history"]
    assert (record["party"], record["reason"], record["version"]) == ("SUPPLIER", cmd["reason"], 1)
    assert record["at"] and record["next_version"] is None and not record["changed"]
    assert record["net"] == record["next_net"] == "52.00"
    assert len(record["lines"]) == 2 and {line["source_key"] for line in record["lines"]} == set(keys)
    for line in record["lines"]:
        assert set(line) == {"source_key", "kind", "item_no", "document_no", "specification", "unit",
                             "packaging_type", "quantity", "unit_price", "amount", "after"}
        assert set(line["after"]) == {"quantity", "unit_price", "amount"}
    # Only prices change. 10 x 4.50 + 2 x 3.00 = 51.00; no new shipment or stock movement.
    stale = command(work)
    submit_price(actors, a, "4.50")
    finish(actors, a)
    assert warehouse.post(INTERNAL + "submit", json=stale).status_code == 409
    live = read_month(supplier, SUPPLIER, QUERY)
    assert live["status"] == "STALE" and live["current_submission"]["status"] == "DISPUTED"
    pending, = live["dispute_history"]
    assert pending["next_net"] == "51.00" and pending["changed"] and pending["next_version"] is None
    checked = {row["source_key"]: row for row in pending["lines"]}
    assert Decimal(checked[keys[0]]["unit_price"]) == Decimal("4.60")
    assert Decimal(checked[keys[0]]["after"]["unit_price"]) == Decimal("4.50")
    assert checked[keys[0]]["amount"] == "46.00" and checked[keys[0]]["after"]["amount"] == "45.00"
    assert checked[keys[1]]["amount"] == checked[keys[1]]["after"]["amount"] == "6.00"
    new = command(live) | {"review_note": "已核对价格凭证"}
    result = ok(supplier.post(EXTERNAL + "submit", json=new))
    assert result["version"] == 2 and result["status"] == "SUBMITTED"
    assert ok(supplier.post(EXTERNAL + "submit", json=new)) == result
    assert supplier.post(EXTERNAL + "submit", json=new | {"review_note": "其他核对"}).status_code == 409
    ready = read_month(warehouse, BASE, QUERY)
    assert ready["dispute_history"] == [pending | {"next_version": 2, "review_note": new["review_note"]}]
    assert not ready["confirmed_versions"]
    ok(warehouse.post(INTERNAL + "confirm", json=command(ready)))
    signed = read_month(supplier, SUPPLIER, QUERY)
    assert signed["confirmed_versions"] == [2] and signed["dispute_history"] == ready["dispute_history"]
    assert signed["totals"]["net"] == "51.00"
    signed_excel(supplier, EXTERNAL, 2, Decimal("51.00"))
    # A new correction on the same line must not change the V1 -> V2 comparison.
    submit_price(actors, a, "4.40")
    finish(actors, a)
    later = read_month(supplier, SUPPLIER, QUERY)
    assert later["totals"]["net"] == "50.00" and later["dispute_history"] == signed["dispute_history"]


def test_wrong_source_rejected_and_offline_resolution_needs_no_reason_or_price_change(actors):
    admin, vendor = actors.supervisor, actors.supplier
    receive(actors, quantity="3")
    other = receive(actors, quantity="2", day="2026-10-01")
    old = read_month(vendor, SUPPLIER, QUERY)
    assert old["totals"]["net"] == "6.00"
    first = command(old)
    assert vendor.post(EXTERNAL + "submit", json=first | {"review_note": "不能提前回复"}).status_code == 422
    ok(vendor.post(EXTERNAL + "submit", json=first))
    second = read_month(admin, BASE, QUERY)
    key = second["lines"][0]["source_key"]
    body = command(second) | {"reason": "请核对送货时间"}
    for keys in ([key, key], ["RECEIPT:" + other["line_id"]], ["unknown"], [key, "unknown"], [""], ["x" * 257]):
        assert admin.post(INTERNAL + "dispute", json=body | {"source_keys": keys}).status_code == 422
    assert admin.post(INTERNAL + "confirm", json=body | {"source_keys": [key]}).status_code == 422
    assert admin.post(INTERNAL + "dispute", json=body | {"review_note": "不适用"}).status_code == 422
    assert actors.warehouse.post(INTERNAL + "dispute", json=body | {"source_keys": [key]}).status_code == 403
    assert read_month(vendor, SUPPLIER, QUERY)["dispute_history"] == []
    # An omitted list and an empty list are the same whole-month dispute, even on retries.
    result = ok(admin.post(INTERNAL + "dispute", json=body))
    assert ok(admin.post(INTERNAL + "dispute", json=body | {"source_keys": [], "review_note": ""})) == result
    disputed = read_month(vendor, SUPPLIER, QUERY)
    record, = disputed["dispute_history"]
    assert record["party"] == "INTERNAL" and record["lines"] == []
    assert read_month(vendor, SUPPLIER, QUERY | {"period": "2026-10"})["dispute_history"] == []
    assert read_month(vendor, SUPPLIER, QUERY | {"currency": "USD"})["dispute_history"] == []
    assert read_month(vendor, SUPPLIER, QUERY | {"factory_id": "huakang-c"})["dispute_history"] == []
    # WeChat resolved the concern. No amount edit or mandatory note for either party.
    assert actions(disputed) == {"submit"}
    ok(vendor.post(EXTERNAL + "submit", json=command(disputed)))
    ready = read_month(admin, BASE, QUERY)
    ok(admin.post(INTERNAL + "dispute", json=command(ready) | {"source_keys": [key], "reason": "再查这一笔数量"}))
    again = read_month(vendor, SUPPLIER, QUERY)
    assert [r["version"] for r in again["dispute_history"]] == [2, 1]
    assert again["dispute_history"][1] == record | {"next_version": 2}
    ok(admin.post(INTERNAL + "submit", json=command(again)))
    ok(vendor.post(EXTERNAL + "confirm", json=command(read_month(vendor, SUPPLIER, QUERY))))
    done = read_month(admin, BASE, QUERY)
    assert done["confirmed_versions"] == [3] and done["totals"]["net"] == "6.00"
    assert all(not r["changed"] and not r["review_note"] for r in done["dispute_history"])


def test_removed_source_never_falls_back_to_matching_document_number_or_leaks_internal_fields():
    from app.services import carton_monthly_settlement as monthly

    def event(kind, **detail):
        return dict(type=kind, at="2026-12-01", actor="测试", detail=detail)

    line = dict(source_key="RETURN:A", unit_price="3.00", document_no="RT-1", quantity="-2", amount="-6.00",
                reason="internal-only", reference={"id": "private"}, customer_key="secret")
    basis = dict(supplier_lines=[line], lines=[line], totals={"net": "-6.00"}, source_fingerprint="a")
    other = dict(line, source_key="RETURN:B")
    replacement = dict(basis, supplier_lines=[other], lines=[other], source_fingerprint="b")
    state = monthly.derive_state([
        event(monthly.SUBMIT_EVENT, version=1, snapshot=basis, fingerprint="a"),
        event(monthly.DISPUTE_EVENT, version=1, command={"source_keys": ["RETURN:A"]}, reason="请核实退货行"),
        event(monthly.SUPPLIER_FIRST, version=2, snapshot=replacement, fingerprint="b"),
    ])
    record, = state["dispute_history"]
    original, = record["lines"]
    assert record["changed"] and record["net"] == record["next_net"] == "-6.00"
    assert original["after"] is None and original["source_key"] == "RETURN:A"
    assert "reason" not in original and "reference" not in original and "customer_key" not in original
    assert not state["confirmed_versions"]

    legacy = monthly.derive_state([
        event(monthly.SUBMIT_EVENT, totals={"net": "6.00"}),
        event(monthly.DISPUTE_EVENT, reason="旧版整月异议"),
        event(monthly.SUBMIT_EVENT, totals={"net": "5.00"}),
    ])
    old, = legacy["dispute_history"]
    assert old["version"] == 0 and old["lines"] == [] and old["net"] == "6.00"
    assert old["next_version"] is None and old["next_net"] is None
