"""Synthetic orders only. No customer files or external connections."""
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException

from test_carton_schedule_summary import batch, row, effective, page, context
from test_carton_schedule_coverage_integrated import workbook, SHEET
from test_carton_procurement_api import _order_payload
from test_molding_sample_api import make_client, login_as

FACTORIES = ("huakang-a", "huakang-b", "huadeng", "huaxing")
BASE = "/api/carton-procurement"


def sales(name, *rows, factory="huaxing"):
    b = batch(name, list(rows), factory=factory)
    b.data["business_source"] = {"system": "CUSTOMER_ORDER_CENTER", "source_kind": "GENERATED"}
    return b


@pytest.mark.parametrize("factory", FACTORIES)
def test_replay_exact_suffix_collision_and_terminal(factory):
    def item(i, **attrs):
        return row(i, **{"order_type": "补充合同", **attrs})
    old = sales("first", item(1), item(2), item(3), item(4, order_type="正单", schedule_section="SHIPPED"),
                item(5, order_type="正单", schedule_section="CANCELLED"), factory=factory)
    new = sales("second", item(1, order_type="正式PO"), item(2, order_type="正单", source_reference="SO-2-1"),
                item(3, order_type="正式PO", quantity=120), item(4), item(5),
                item(6, order_type="已恢复订单"), factory=factory)
    summary = effective(old, new, factory=factory)
    assert len(summary.good) == 6
    assert summary.resolve("second", "ITEM", 5)["row"]["order_type"] == "正式PO"
    assert len(summary.reference_holds) == 2
    for origin, number in [("first", 5), ("first", 6), ("second", 6), ("second", 8), ("second", 9), ("second", 10)]:
        with pytest.raises(HTTPException):
            summary.resolve(origin, "ITEM", number)
    assert summary.resolve("second", "ITEM", 7)["row"]["quantity"] == 120
    assert next(s for s in summary.good.values() if s.row["source_row"] == 7).difference
    assert not any(r["can_order"] for r in page(summary, context(), search="CT-2")["items"])


def test_restoration_requires_sales_cancel_and_unique_reference():
    cancel = sales("cancel", row(1, schedule_section="CANCELLED", customer_po="PO-1"))
    restore = sales("restore", row(1, order_type="已恢复订单", customer_po="PO-1"))
    without_po = sales("no-po", row(1, order_type="已恢复订单"))
    with pytest.raises(HTTPException):
        effective(sales("cancel-no-po", row(1, schedule_section="CANCELLED")), without_po).resolve("no-po", "ITEM", 5)
    assert effective(cancel, restore).resolve("restore", "ITEM", 5)["row"]["order_type"] == "已恢复订单"
    for first in [sales("shipped", row(1, schedule_section="SHIPPED", customer_po="PO-1")),
                  sales("changed-po", row(1, schedule_section="CANCELLED", customer_po="PO-2")),
                  sales("other", row(1, schedule_section="CANCELLED", customer_po="PO-1", source_reference="DIFFERENT")),
                  batch("manual", [row(1, schedule_section="CANCELLED", customer_po="PO-1")])]:
        with pytest.raises(HTTPException):
            effective(first, restore).resolve("restore", "ITEM", 5)


def test_four_factories_supplement_can_order_and_formal_po_cannot_repeat(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        from app.services import carton_procurement as core
        monkeypatch.setattr(core, "business_now", lambda: datetime(2026, 12, 21, 12))
        monkeypatch.setattr(core, "business_today", lambda: "2026-12-21")

        def ok(r):
            assert r.is_success, r.text[:480]
            return r.json()

        for factory in FACTORIES:
            scope = dict(factory_id=factory)
            cust = ok(client.post(BASE + "/customers", json=dict(scope, customer_code="DICKIE", customer_name="模拟纸箱客户")))
            ok(client.post(BASE + "/customers/" + cust["id"] + "/claim", json=dict(scope, expected_revision=cust["revision"])))

            def upload(kind, reference, qty=500, po="P-88", contract="MOCK-001", *, pack=2, due="2027-02-26"):
                cells = [kind, contract, reference, po, "模拟纸箱客户", "TEST-J", "模拟套装", qty, pack, None, due]
                data = [cells]
                if kind == "取消单":
                    cells[0] = ""
                    data = [["取消单"], cells]
                return ok(client.post(BASE + "/weekly-imports", params=scope, data=dict(customer_code="DICKIE"),
                                      files={"file": (kind + ".xlsx", workbook(data))}))

            def schedule():
                return ok(client.get(BASE + "/schedule-summary", params=scope))["items"]

            def purchase(b, po="P-88", contract="MOCK-001"):
                body = _order_payload()
                body.update(**scope, product_name="模拟套装", customer_name=cust["customer_name"],
                            contract_no=contract, item_no="TEST-J", customer_po=po,
                            product_order_quantity=500, request_id=uuid4().hex, order_date="2026-12-21",
                            customer_due_date="2027-02-26", due_date="2027-01-15",
                            schedule_source=dict(batch_id=b["id"], source_sheet=SHEET, source_row=2))
                body["lines"][0]["usage_quantity"] = "2"
                return client.post(BASE + "/orders", json=body)

            supplement = upload("补充合同", "S-123")
            first, = schedule()
            assert first["order_type"] == "补充合同" and first["can_order"], first
            created = ok(purchase(supplement))
            issued = ok(client.post(BASE + "/orders/" + created["order_no"] + "/submit-supplier",
                                    json=dict(scope, expected_revision=created["revision"])))
            formal = upload("正式PO", "S-123")
            current, = schedule()
            assert current["batch_id"] == formal["id"] and current["order_type"] == "正式PO"
            assert not current["can_order"] and [o["order_no"] for o in current["orders"]] == [issued["order_no"]]
            assert purchase(formal).status_code == 409
            assert purchase(supplement).status_code == 409
            changed = upload("正式PO", "S-123", 620)
            latest, = schedule()
            assert latest["quantity"] == 620 and not latest["can_order"] and latest["orders"]
            assert purchase(changed).status_code == 409
            updated = upload("正式PO", "S-123", 620, po="P-NEW")
            revised, = schedule()
            assert not revised["can_order"] and revised["orders"]
            assert purchase(updated, "P-NEW").status_code == 409
            offline = upload("补充合同", "S-OFFLINE", po="OFF-PO", contract="OFFLINE")
            mark = dict(scope, batch_id=offline["id"], source_sheet=SHEET, source_row=2, marked=True)
            ok(client.post(BASE + "/schedule-order-marks", json=mark))
            offline_po = upload("正式PO", "S-OFFLINE", po="OFF-PO", contract="OFFLINE")
            retained, = [item for item in schedule() if item["contract_no"] == "OFFLINE"]
            assert retained["manual_ordered"] and not retained["can_order"]
            assert purchase(offline_po, "OFF-PO", "OFFLINE").status_code == 409
            variant = upload("正式PO", "S-OFFLINE-1", po="OFF-PO", contract="OFFLINE")
            assert purchase(variant, "OFF-PO", "OFFLINE").status_code == 409
            assert client.post(BASE + "/schedule-order-marks", json=dict(mark, batch_id=variant["id"])).status_code == 409
            assert len(ok(client.get(BASE + "/orders", params=scope))["items"]) == 1
            from app.db import SessionLocal
            from app.models.customer_order_ledger import OrderLedgerLine
            with SessionLocal() as db:
                for name, state in [("S-123", "active"), ("NEW", "active"), ("OLD", "cancelled"), ("END", "active")]:
                    db.add(OrderLedgerLine(id=uuid4().hex, identity_key=uuid4().hex, factory_id=factory,
                        customer_code="dickie", customer_name="模拟纸箱客户", reference_no=name,
                        product_no="TEST-J", quantity=620, shipped_quantity=620 if name == "END" else 0, status=state,
                        created_at="2026-12-21", updated_at="2026-12-21",
                        data=dict(contract_no="MOCK-001" if name == "S-123" else factory, po_no="P-NEW",
                                  requested_ship_date="2027-02-26", price="PRIVATE")))
                db.commit()
            from app.core.time import business_now
            from app.services.carton_schedule_monitor import check_factory
            daily = BASE + "/schedule-summary/handoff-status"
            assert ok(client.get(daily, params=scope)) == {"status": "PENDING"}
            check_factory(SessionLocal, factory, business_now())
            today = client.get(daily, params=scope)
            assert today.headers["cache-control"] == "private, no-store"
            assert ok(today)["status"] == "SUCCESS" and "PRIVATE" not in today.text and "MOCK" not in today.text
            assert len(ok(client.get(BASE + "/orders", params=scope))["items"]) == 1
            path = BASE + "/schedule-summary/handoff-check"
            response = client.get(path, params=scope)
            result = ok(response)
            assert result["counts"] == today.json()["counts"]
            assert result["scanned"] == 2 and result["counts"]["WAREHOUSE"] == 1 and result["counts"]["MISSING"] == 1, result
            assert response.headers["cache-control"] == "private, no-store" and "PRIVATE" not in response.text
            filtered = ok(client.get(path, params=dict(scope, search="NEW", status="MISSING")))
            assert filtered["total"] == 1 and filtered["items"][0]["contract_no"] == factory

            def draft(contract):
                file = upload("补充合同", contract, po=contract, contract=contract)
                return ok(purchase(file, contract, contract))

            conflict, revised_po, clean = (draft(code) for code in ("X-SO", "X-PO", "X-OK"))
            cancelled = draft("X-CANCEL")
            changed_terms = []
            for code, delta in (("X-QTY", {"qty": 620}), ("X-PACK", {"pack": 5}), ("X-DATE", {"due": "2027-02-10"})):
                changed_terms.append(draft(code))
                upload("正式PO", code, po=code, contract=code, **delta)
            upload("取消单", "X-CANCEL", po="X-CANCEL", contract="X-CANCEL")
            upload("正式PO", "X-SO-1", po="X-SO", contract="X-SO")
            upload("正式PO", "X-PO", po="CHANGED", contract="X-PO")
            upload("正式PO", "X-OK", po="X-OK", contract="X-OK")

            def submit(d):
                return client.post(BASE + "/orders/" + d["order_no"] + "/submit-supplier",
                                   json=dict(scope, expected_revision=d["revision"]))

            for stale in (conflict, revised_po, cancelled, *changed_terms):
                combined = client.post(BASE + "/orders/bulk-submit-supplier", json=dict(scope, items=[
                    dict(order_no=d["order_no"], expected_revision=d["revision"]) for d in (clean, stale)]))
                assert combined.status_code == 409 and "草稿" in combined.text, combined.text[:180]
                denied_send = submit(stale)
                assert denied_send.status_code == 409 and "草稿" in denied_send.text, denied_send.text[:180]
            assert ok(submit(clean))["status"] == "PENDING_SUPPLIER"
            unissued = ok(purchase(upload("补充合同", "B00", po="", contract="BEFORE"), "", "BEFORE"))
            upload("正式PO", "B00", po="P-B00", contract="BEFORE")
            assert ok(submit(unissued))["status"] == "PENDING_SUPPLIER"
            # True supplementary order: the supplier already received it without a PO.
            pending = upload("补充合同", "B01", po="", contract="LATER")
            draft = ok(purchase(pending, "", "LATER"))
            ok(client.post(BASE + "/orders/" + draft["order_no"] + "/submit-supplier",
                           json=dict(scope, expected_revision=draft["revision"])))
            final = upload("正式PO", "B01", po="P-B01", contract="LATER")

            def later():
                return next(r for r in schedule() if r["contract_no"] == "LATER")

            linked = later()
            assert linked["customer_po"] == "P-B01" and not linked["can_order"]
            assert [o["order_no"] for o in linked["orders"]] == [draft["order_no"]]
            assert linked["queue"] == "ORDERED" and not linked["can_review"], linked
            assert purchase(final, "P-B01", "LATER").status_code == 409
            upload("正式PO", "B01", 625, po="P-B01", contract="LATER")
            assert later()["queue"] == "ATTENTION" and not later()["can_order"]
            upload("正式PO", "B01", 625, po="P-CHANGED", contract="LATER")
            assert later()["queue"] == "ATTENTION" and not later()["can_order"]
        from app.api import customer_order_ledger
        def denied(*args):
            raise HTTPException(403, "no sales access")
        monkeypatch.setattr(customer_order_ledger, "authorize", denied)
        assert client.get(path, params=scope).status_code == 403
        assert client.get(daily, params=scope).status_code == 403


def test_distinct_so_review_is_scoped_to_two_current_rows(monkeypatch, tmp_path):
    import test_molding_sample_api
    from test_carton_schedule_coverage_integrated import prepare, row as line
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        prepare(client, monkeypatch)
        login_as(client, "carton_supervisor")
        params = {"factory_id": "huaxing"}

        def post(rows):
            r = client.post(BASE + "/weekly-imports", params=params, data={"customer_code": "DICKIE"},
                            files={"file": ("rows.xlsx", workbook(rows))})
            assert r.status_code == 201, r.text[:240]

        def current():
            return client.get(BASE + "/schedule-summary", params=params).json()["items"]

        a = line("A")
        a[0], a[3] = "补充合同", ""
        post([a])
        a[0], a[3] = "正式PO", "PO-01"
        b = [*a]
        b[2:4] = ["SO-A-1", "PO-02"]
        post([b, a])
        first, second = current()
        assert not first["can_order"] and not second["can_order"]
        pair = first["distinct"]
        assert pair == second["distinct"] and len(pair["rows"]) == 2
        endpoint = BASE + "/schedule-summary/distinct"
        claim = {key: first[key] for key in ("factory_id", "batch_id", "source_sheet", "source_row")}
        claim.update(reason="已核对两份独立客户 PO", token=pair["token"])
        assert client.post(endpoint, json=dict(claim, factory_id="huadeng")).status_code == 403
        assert client.post(endpoint, json=claim).status_code == 200
        assert all(r["can_order"] and not r["distinct"] for r in current())
        preview = client.get(BASE + "/imports/" + first["batch_id"] + "/undo-preview", params=params)
        assert preview.status_code == 200, preview.text[:240]
        assert "已核实不同 SO 为独立需求" in preview.json()["blockers"]
        assert client.post(endpoint, json=claim).status_code == 409
        b[3] = "PO-01"
        post([b, a])
        assert all(not r["can_order"] and not r["distinct"] for r in current())

        # Old contract sharing one SO must keep the pair blocked regardless of row order.
        for case in ("OLD-FIRST", "OLD-LAST"):
            old = line(case)
            pair_a = ["补充合同", "NEW-" + case, old[2], "A-" + case, *old[4:]]
            pair_b = ["正单", "NEW-" + case, "B-" + case, "B-" + case, *old[4:]]
            post([old, pair_a, pair_b] if case == "OLD-FIRST" else [pair_b, pair_a, old])
            actual = [r for r in current() if r["contract_no"] == "NEW-" + case]
            assert len(actual) == 2 and all(not r["distinct"] and not r["can_order"] for r in actual)


def test_history_replays_type_only_rejections_without_changing_evidence():
    import copy
    from app.services.carton_schedule_read import _project
    from app.services.carton_schedule_supplements import intake_check
    old = sales("legacy", row(1, order_type="补充合同", schedule_change="NOT_TRACKED",
                              match_status="REVIEW_REQUIRED", suggestion="补充合同：待人工确认，不计入正单下单核对"),
                row(2, order_type=""), row(3, order_type="未知"), row(4, schedule_section="SHIPPED"))
    before = copy.deepcopy(old.data)
    projected = _project(old, old.data)
    assert old.data == before and projected["rows"][0]["schedule_change"] == "BASELINE"
    assert intake_check(old.data) == dict(total=4, pending=3, supplements=1, complete=1,
                                          issues={"缺订单类型": 1, "未知订单类型": 1})
    old.data = projected
    current = effective(old)
    assert current.resolve("legacy", "ITEM", 5)["row"]["order_type"] == "补充合同"
    issues = page(current, context(), queue="DATA_ISSUE")
    assert issues["data_issue_count"] == 2 and len(issues["items"]) == 2
    assert all(not item["can_order"] for item in issues["items"])
    assert issues["counts"]["ALL"] == 2
    assert page(current, context(), search="补充合同")["items"][0]["can_order"]
    for number in (6, 7):
        with pytest.raises(HTTPException):
            current.resolve("legacy", "ITEM", number)


def test_later_so_variant_still_held_after_formal_and_duplicate_supplement():
    first = sales("a", row(1, order_type="补充合同"))
    second = sales("b", row(1, order_type="正式PO", inspection_window="2027-01-01"))
    same = sales("c", row(1, order_type="补充合同"))
    assert effective(first, second, same).resolve("b", "ITEM", 5)
    last = sales("d", row(1, source_reference="SO-1-1"))
    assert len(effective(first, second, same, last).reference_holds) == 2


def test_receipt_index_uses_explicit_business_customer_and_separates_history():
    from types import SimpleNamespace
    from app.services.carton_schedule_handoff import compare
    current = sales("r", row(1, order_type="补充合同"), row(2, order_type=""),
                    row(3, schedule_section="CANCELLED"), row(4, quantity=200), row(5, source_reference="SO-5-1"))
    current.data["business_source"]["customer_code"] = "mock-sales"
    removed = batch("withdrawn", [row(6)], rejected=True)
    read = SimpleNamespace(ordered_entries=[(removed, 2), (current, 1)], projection=lambda b: b.data, versions={})
    lines = [dict(row(i), customer_code="mock-sales") for i in range(1, 7)]
    result = compare(read, lines)
    assert result["counts"] == dict(OK=1, HISTORY=1, CHECK=3, WAREHOUSE=0, MISSING=1)
    assert [r["contract_no"] for r in result["items"]] == ["CT-2", "CT-3", "CT-4", "CT-5", "CT-6"]
    assert "缺少订单类型" in result["items"][0]["reason"]
    assert "SO" in result["items"][3]["reason"]
    assert compare(read, lines, status="OK")["items"][0]["contract_no"] == "CT-1"
    assert compare(read, lines, status="ALL", offset=3, limit=1)["items"][0]["contract_no"] == "CT-4"


@pytest.mark.parametrize("factory", FACTORIES)
def test_anonymized_35_line_replay_and_14_missing_ledger_rows(factory):
    from types import SimpleNamespace
    from app.services.carton_schedule_handoff import compare
    from app.services.carton_schedule_read import _project
    from app.services.carton_schedule_summary import for_read as effective_from_read

    prior = sales("prior", *(row(i, source_reference=f"SO-{i}" + ("-1" if i >= 32 else ""),
                                  customer_po=f"P-{i}", inspection_window="2027-01-10") for i in range(28, 36)), factory=factory)
    incoming = sales("incoming", *(row(i, order_type="补充合同", customer_po=f"P-{i}",
                     schedule_change="NOT_TRACKED", match_status="REVIEW_REQUIRED",
                     suggestion="补充合同：待人工确认，不计入正单下单核对") for i in range(1, 36)), factory=factory)
    read = SimpleNamespace(ordered_entries=[(incoming, 2), (prior, 1)], projection=lambda b: _project(b, b.data), versions={})
    view = page(effective_from_read(read), context())
    assert len(view["items"]) == 39
    assert len([r for r in view["items"] if r["can_order"] and r["batch_id"] == "incoming"]) == 27
    assert len([r for r in view["items"] if r["can_order"] and r["batch_id"] == "prior"]) == 4
    assert len([r for r in view["items"] if not r["can_order"] and "SO 或 PO" in r["label"]]) == 8
    ledger = [dict(row(i), customer_code="C1", customer_po=f"P-{i}", order_type="补充合同" if i <= 35 else "")
              for i in range(1, 50)]
    result = compare(read, ledger)
    assert result["counts"] == dict(OK=31, CHECK=4, MISSING=14, HISTORY=0, WAREHOUSE=0)
    assert all(r["schedule_change"] == "NOT_TRACKED" for r in incoming.data["rows"])


def test_replaced_contract_number_with_same_so_cannot_be_bought_twice():
    first = sales("first", row(1, order_type="补充合同"))
    second = sales("second", row(1, order_type="正式PO", contract_no="NEW-NUMBER"))
    result = effective(first, second)
    for identifier in ("first", "second"):
        with pytest.raises(HTTPException, match="合同号不同"):
            result.resolve(identifier, "ITEM", 5)
    # The same SO on a different product/customer is not the same demand.
    other = sales("other", row(1, item_no="OTHER"), row(1, customer="C2", physical=6))
    assert not effective(first, other).reference_holds
