from io import BytesIO
from time import sleep

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from test_molding_sample_api import login_as, make_client
from test_carton_procurement_api import _order_payload

BASE = "/api/carton-procurement"
B = BASE + "/huakang-b-schedule"
FACTORY = {"factory_id": "huakang-b"}
HEADERS = ("客出单日期", "订单类型", "Contract No.", "SO#/Reference", "P/O#:", "客名", "产品编号",
           "數量", "装箱", "验货日期", "客要求走货期", "子货号", "包装版本（原表）", "验货状态",
           "走货状态", "取消单余数", "来源工作表", "原表行号")


def row(name, contract, *, kind="正单", quantity=60, suffix="-X", cancel_balance=None):
    return ("2026-12-03", kind, contract, "SO-" + contract, "PO-" + contract, name, "ROOT",
            quantity, 6, "2026-12-03T00:00:00+00:00", "2026-12-10T00:00:00+00:00",
            "ROOT" + suffix, "X", "", "", (quantity if cancel_balance is None else cancel_balance) if kind == "取消单" else "", "测试源", 12)


def workbook(active, *, inspected=(), cancelled=(), extra=None, last_row=None):
    book = Workbook()
    sheet = book.active
    sheet.title = "ITEM表"
    sheet.append(["统一排期"])
    sheet.append(["合同基本信息"])
    sheet.append(HEADERS)
    sheet.append(["在排订单"])
    for values in active:
        sheet.append(values)
    sheet.append(["已验货（走货另行确认）"])
    for values in inspected:
        sheet.append(values)
    sheet.append(["取消单"])
    for values in cancelled:
        sheet.append(values)
    sheet.append(["已走货订单（待另行确认）"])
    if last_row:
        sheet.cell(last_row, 1, "已走货订单（待另行确认）")
    app = book.create_sheet("原始_华康B已验货")
    app.append(["追溯附页"])
    if extra:
        book.create_sheet(extra).append(["Unknown"])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def start(client, source, origin="warehouse", day="2026-12-03"):
    started = client.post(B + "/jobs", params={**FACTORY, "origin": origin},
                          data={"as_of_date": day}, files={"file": ("fixture.xlsx", source)})
    assert started.status_code == 202, started.text
    identifier = started.json()["id"]
    for _ in range(100):
        found = client.get(B + "/jobs/" + identifier, params=FACTORY)
        assert found.status_code == 200, found.text
        if found.json()["status"] != "PROCESSING":
            assert found.json()["status"] == "READY", found.text
            return identifier, found.json()["preview"]
        sleep(.05)
    pytest.fail("schedule preview worker did not finish")


def confirm(client, identifier, preview, expected=200, overrides=None):
    response = client.post(B + "/jobs/" + identifier + "/confirm", params=FACTORY,
                           json={"fingerprint": preview["fingerprint"], "overrides": overrides or {}})
    assert response.status_code == expected, response.text
    return response.json()


def customer(client, code, name):
    response = client.post(BASE + "/customers", json={**FACTORY, "customer_code": code, "customer_name": name})
    assert response.status_code == 201, response.text
    return response.json()


def summary(client, **search):
    response = client.get(BASE + "/schedule-summary", params={**FACTORY, **search})
    assert response.status_code == 200, response.text
    result = response.json()
    counts = result["counts"]
    assert counts["ALL"] == counts["ATTENTION"] + counts["FUTURE"] + counts["ORDERED"]
    return result


def test_huakang_b_archive_kind_fits_postgresql():
    from app.models.customer_order_ledger import OrderLedgerSource
    from app.services.carton_schedule_huakang_b import ARCHIVE_KIND

    assert len(ARCHIVE_KIND) <= OrderLedgerSource.kind.type.length


def test_huakang_b_bounds_dates_and_exact_sheet_allowlist():
    from app.services.carton_procurement_imports import parse_carton_file

    source = workbook([row("Alpha", "A")], inspected=[row("Alpha", str(i)) for i in range(5100)],
                      cancelled=[row("Alpha", "C", kind="取消单")])
    result = parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", source, "huakang-b")
    active, cancelled = result["rows"]
    assert active["inspection_window"] == "2026-12-03"
    assert active["source_inspection_window"].endswith("+00:00")
    assert active["item_no"] == "ROOT-X" and active["source_item_no"] == "ROOT"
    assert (cancelled["order_type"], cancelled["cancel_balance"]) == ("取消单", "60")
    assert len(result["huakang_b_history"]) == 5100
    assert result["huakang_b_history"][0]["source_row"] == 7
    with pytest.raises(HTTPException, match="仅可用于华康 B"):
        parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", source, "huakang-a")
    with pytest.raises(HTTPException, match="8000"):
        parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", workbook([row("Alpha", "A")], last_row=8001), "huakang-b")
    with pytest.raises(HTTPException, match="5000"):
        parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", workbook([row("Alpha", str(i)) for i in range(5001)]), "huakang-b")
    with pytest.raises(HTTPException, match="原始_陌生"):
        parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", workbook([row("Alpha", "A")], extra="原始_陌生"), "huakang-b")


def test_huakang_b_preview_scopes_customer_batches_and_protects_original(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "AA", "Alpha")
        customer(client, "BB", "Beta")
        original = workbook([row("Alpha", "LIVE"), row("Beta", "BETA", suffix="-Y"),
                             row("Beta", "SAMPLE", kind="备料单"), row("Alpha", "ASK", kind="确认单"),
                             row("Unknown", "UNMAPPED"), row("Alias", "AMBIG")])
        job, plan = start(client, original)
        assert (plan["customer_count"], plan["unresolved_count"]) == (2, 2)
        assert summary(client)["counts"]["ALL"] == 0
        customer(client, "AL1", "Alias")
        customer(client, "ALIAS", "Other alias target")
        confirm(client, job, plan, expected=409)
        jobs, plan = start(client, original, "business")
        assert {entry["state"] for entry in plan["mapping"]} == {"MAPPED", "AMBIGUOUS", "UNMATCHED"}
        result = confirm(client, jobs, plan)
        assert {batch["customer_code"] for batch in result["batches"]} == {"AA", "BB"}
        assert all(batch["duplicate"] for batch in confirm(client, jobs, plan)["batches"])
        confirm(client, *start(client, original, day="2026-12-04"), expected=409)
        assert client.get(B + "/original", params={**FACTORY, "digest": plan["archive_key"]}).content == original
        records = client.get(B + "/evidence", params={**FACTORY, "origin": "business"}).json()
        assert records[0]["unresolved_count"] == 2
        from sqlalchemy import select
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent
        from app.models.customer_order_ledger import OrderLedgerSource
        from app.services.carton_schedule_huakang_b import ARCHIVE_EVENT, ARCHIVE_KIND
        with SessionLocal() as db:
            archive = db.scalar(select(OrderLedgerSource).where(OrderLedgerSource.kind == ARCHIVE_KIND))
            private_event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.event_type == ARCHIVE_EVENT))
        assert client.get(f"/api/customer-order-ledger/sources/{archive.id}", params=FACTORY).status_code == 404
        assert client.get(f"{BASE}/audit-events/{private_event.id}", params=FACTORY).status_code == 404
        assert client.get(B + "/original", params={"factory_id": "huakang-a", "digest": plan["archive_key"]}).status_code == 404
        # Simulate a pre-fix SQLite archive. Replays must reuse it and preserve its access boundary.
        with SessionLocal() as db:
            db.get(OrderLedgerSource, archive.id).kind = "carton-huakang-b-original"
            db.commit()
        assert client.get(f"/api/customer-order-ledger/sources/{archive.id}", params=FACTORY).status_code == 404
        assert client.get(B + "/original", params={**FACTORY, "digest": plan["archive_key"]}).content == original
        assert all(batch["duplicate"] for batch in confirm(client, jobs, plan)["batches"])
        with SessionLocal() as db:
            assert db.scalars(select(OrderLedgerSource.id).where(
                OrderLedgerSource.sha256 == plan["archive_key"])).all() == [archive.id]
        out = summary(client, search="ROOT")
        assert {(row["contract_no"], row["item_no"]) for row in out["items"]} == {("LIVE", "ROOT-X"), ("BETA", "ROOT-Y")}
        assert client.get(BASE + "/schedule-coverage/workspace", params=FACTORY).status_code == 404
        assert client.get(BASE + "/schedule-coverage/missing/old", params=FACTORY).status_code == 404
        assert confirm(client, *start(client, workbook([row("Beta", "CURRENT")]), day="2026-12-04"))["batches"]
        stale_file = workbook([row("Alpha", "NO-PARTIAL"), row("Beta", "STALE")])
        stale_job, stale_plan = start(client, stale_file)
        confirm(client, stale_job, stale_plan, expected=409)
        assert summary(client, search="NO-PARTIAL")["counts"]["ALL"] == 0
        assert client.get(B + "/original", params={**FACTORY, "digest": stale_plan["archive_key"]}).status_code == 404
        just_unmatched = workbook([row("Still unassigned", "NO-CUSTOMER")])
        assert confirm(client, *start(client, just_unmatched))["batches"] == []
        confirm(client, *start(client, just_unmatched, day="2026-12-04"), expected=409)
        manual_job, manual_plan = start(client, workbook([row("Review by name", "MANUAL")]), day="2026-12-04")
        assert manual_plan["customer_count"] == 0
        selected = {"Review by name": "AA"}
        path = B + "/jobs/" + manual_job + "/mapping"
        assert client.post(path, params=FACTORY, json={"overrides": {"Review by name": "INVALID"}}).status_code == 422
        remapped = client.post(path, params=FACTORY, json={"overrides": selected})
        assert remapped.status_code == 200, remapped.text
        assert confirm(client, manual_job, remapped.json(), overrides=selected)["batches"][0]["customer_code"] == "AA"
        assert summary(client, search="MANUAL")["items"][0]["customer_code"] == "AA"
        login_as(client, "warehouse_schedule_supervisor")
        assert client.get(B + "/jobs/" + jobs, params=FACTORY).status_code == 404


def test_huakang_b_changes_and_cancellation_leave_purchase_facts(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "AA", "Alpha")
        first = workbook([row("Alpha", "CANCEL"), row("Alpha", "CHANGE"), row("Alpha", "DONE"), row("Alpha", "DUP")])
        result = confirm(client, *start(client, first))
        batch = result["batches"][0]["batch_id"]
        for contract, number in (("CANCEL", 5), ("CHANGE", 6)):
            payload = {**_order_payload(), **FACTORY, "customer_name": "Alpha", "customer_code": "AA",
                       "contract_no": contract, "item_no": "ROOT-X", "customer_po": "PO-" + contract,
                       "product_order_quantity": "60", "customer_due_date": "2026-12-10",
                       "schedule_source": {"batch_id": batch, "source_sheet": "ITEM表", "source_row": number}}
            created = client.post(BASE + "/orders", json=payload)
            assert created.status_code == 201, created.text
            order = created.json()
            released = client.post(f"{BASE}/orders/{order['order_no']}/submit-supplier",
                                   json={**FACTORY, "expected_revision": order["revision"]})
            assert released.status_code == 200, released.text
        duplicates = workbook([row("Alpha", "DUP", quantity=61), row("Alpha", "DUP", quantity=62)])
        confirm(client, *start(client, duplicates))
        changed = workbook([row("Alpha", "CHANGE", quantity=72)], inspected=[row("Alpha", "DONE"), row("Alpha", "DUP")],
                           cancelled=[row("Alpha", "CANCEL", kind="取消单"), row("Alpha", "UNPROVEN", kind="取消单")])
        confirm(client, *start(client, changed))
        shown = summary(client)["items"]
        assert any(entry["contract_no"] == "DUP" and "重号" in entry["label"] for entry in shown)
        rows = {row["contract_no"]: row for row in shown if row["contract_no"] != "DUP"}
        assert set(rows) == {"CANCEL", "CHANGE"}
        assert rows["CANCEL"]["label"] == "退单待核对"
        assert not rows["CANCEL"]["can_order"]
        assert rows["CHANGE"]["queue"] == "ATTENTION"
        assert any(field["field"] == "数量" for field in rows["CHANGE"]["changes"])
        dashboard = client.get(BASE + "/dashboard/workspace", params=FACTORY)
        assert dashboard.status_code == 200, dashboard.text
        assert '"DONE"' not in dashboard.text
        for entry in rows.values():
            payload = {**FACTORY, **{field: entry[field] for field in ("batch_id", "source_sheet", "source_row")},
                       "expected_fingerprint": entry["review_fingerprint"]}
            unversioned = {**payload, "expected_fingerprint": None}
            assert client.post(BASE + "/schedule-change-review", json=unversioned).status_code == 409
            response = client.post(BASE + "/schedule-change-review", json=payload)
            assert response.status_code == 200, response.text
        final = {row["contract_no"]: row for row in summary(client)["items"]}
        assert final["CANCEL"]["queue"] == final["CHANGE"]["queue"] == "ORDERED"
        balance_only = workbook([], cancelled=[row("Alpha", "CANCEL", kind="取消单", cancel_balance=20)])
        confirm(client, *start(client, balance_only))
        again = next(row for row in summary(client)["items"] if row["contract_no"] == "CANCEL")
        assert again["queue"] == "ATTENTION"
        assert {"field": "取消单余数", "before": "60", "after": "20"} in again["changes"]

        supervisor = "test_huakang_b_warehouse_supervisor"
        monkeypatch.setitem(test_molding_sample_api.TEST_USER_SPECS, supervisor,
                            ("test-hkb-supervisor", "华康 B 测试主管", "position_warehouse_supervisor", "huakang-b", "pmc-warehouse"))
        login_as(client, supervisor)
        history_only = workbook([], inspected=[row("Alpha", "DONE")])
        historic_job, historic_plan = start(client, history_only)
        archived = confirm(client, historic_job, historic_plan)["batches"][0]
        from sqlalchemy import select
        from app.db import SessionLocal
        from app.models.customer_order_ledger import OrderLedgerSource
        with SessionLocal() as db:
            record = db.scalars(select(OrderLedgerSource).where(
                OrderLedgerSource.sha256 == historic_plan["archive_key"])).one()
            record.kind = "carton-huakang-b-original"
            db.commit()
        assert (archived["row_count"], archived["history_count"]) == (0, 1)
        from test_carton_schedule_final_closure import preview_request
        preview, payload = preview_request(client, {"id": archived["batch_id"], **FACTORY})
        assert not preview["blockers"]
        assert client.post(f"{BASE}/imports/{archived['batch_id']}/undo", json=payload).status_code == 200


def test_business_intake_receipt_and_retry(monkeypatch, tmp_path):
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    for name, role, department in (("b-sales", "position_sales_business", "sales-business"),
                                   ("b-store", "position_carton_supervisor", "carton")):
        monkeypatch.setitem(auth.TEST_USER_SPECS, name, (name, name, role, "huakang-b", department))
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        aa = customer(client, "AA", "Alpha")
        customer(client, "BB", "Beta")
        login_as(client, "b-sales")
        base = "/api/customer-order-ledger"
        def lines():
            response = client.get(base + "/lines", params=FACTORY)
            assert response.status_code == 200
            return response.json()["items"]

        source = workbook([row("Alpha", "A"), row("简称", "B"), row("Alpha", "MAT", kind="备料单"),
                           row("Alpha", "QUERY", kind="问单"), row("Unknown", "UNBOUND")],
                          inspected=[row("Alpha", "INSPECTED")], cancelled=[row("Beta", "C", kind="取消单")])
        job, before = start(client, source, "business")
        assert before["order_count"] == 1
        mapping = {"简称": "BB"}
        review = client.post(B + "/jobs/" + job + "/mapping", params=FACTORY, json={"overrides": mapping}).json()
        assert review["order_count"] == 2 and review["unresolved_count"] == 1
        assert not lines()
        receipt = confirm(client, job, review, overrides=mapping)
        assert receipt["preview"]["ledger"] == {"created": 2, "updated": 0, "unchanged": 0}
        assert confirm(client, job, review, overrides=mapping)["preview"]["ledger"]["unchanged"] == 2
        assert {(item["customer_code"], item["product_no"], item["reference_no"]) for item in lines()} == {
            ("AA", "ROOT-X", "SO-A"), ("BB", "ROOT-X", "SO-B")}
        for item in lines():
            assert item["data"]["line_q"] == "2026-12-03"
            assert item["data"]["requested_ship_date"] == "2026-12-10"
        next_source = workbook([row("简称", "B", quantity=90)])
        next_job, plan = start(client, next_source, "business", day="2026-12-04")
        assert plan["mapping"][0]["remembered"] and plan["mapping"][0]["customer_code"] == "BB"
        assert confirm(client, next_job, plan)["preview"]["ledger"]["updated"] == 1
        found = client.get(base + "/schedule", params={**FACTORY, "customer_code": "BB"}).json()
        assert found["summary"]["order_count"] == 1 and found["summary"]["ordered_quantity"] == "90"
        assert client.get(B + "/jobs/" + job, params={"factory_id": "huakang-a"}).status_code in (403, 404)
        late = workbook([row("Alpha", "ROLLBACK"), row("Beta", "LATE")])
        confirm(client, *start(client, late, "business"), expected=409)
        assert len(lines()) == 2
        login_as(client, "b-store")
        assert client.get(B + "/jobs/" + next_job, params=FACTORY).status_code == 404
        assert summary(client, search="ROLLBACK")["counts"]["ALL"] == 0
        assert {(x["contract_no"], int(x["quantity"])) for x in summary(client)["items"]} == {("A", 60), ("B", 90)}
        only_store = workbook([row("Alpha", "NEW-STORE")])
        confirm(client, *start(client, only_store, day="2026-12-05"))
        login_as(client, "b-sales")
        assert len(lines()) == 2
        assert confirm(client, *start(client, only_store, "business", day="2026-12-05"))["batches"][0]["duplicate"]
        assert len(lines()) == 3
        login_as(client, "b-store")
        assert summary(client, search="NEW-STORE")["counts"]["ALL"] == 1
        monkeypatch.setitem(auth.TEST_USER_SPECS, "b-supervisor",
                            ("b-supervisor", "B 仓库主管", "position_warehouse_supervisor", "huakang-b", "pmc-warehouse"))
        login_as(client, "b-supervisor")
        from test_carton_schedule_final_closure import preview_request
        for contract in ("NEW-STORE", "B"):
            batch = next(x for x in summary(client)["items"] if x["contract_no"] == contract)
            info, _ = preview_request(client, {"id": batch["batch_id"], **FACTORY})
            assert any("正式定稿" in str(reason) for reason in info["blockers"])
        # A formerly learned name must not be trusted after a new master collision.
        login_as(client, "admin")
        path = BASE + "/customers/" + aa["id"]
        assert client.patch(path, json={**FACTORY, "customer_code": "AB", "expected_revision": aa["revision"]}).status_code == 409
        assert client.delete(path, params=FACTORY).status_code == 409
        customer(client, "CC", "简称")
        login_as(client, "b-sales")
        _, collision = start(client, next_source, "business", day="2026-12-04")
        assert collision["mapping"][0]["state"] == "AMBIGUOUS" and collision["order_count"] == 0
        assert collision["mapping"][0]["candidate_codes"] == ["BB", "CC"]
        full_width = list(row("Beta", "B", quantity=110))
        full_width[3] = "ＳＯ-B"
        full_width[11] = "ＲＯＯＴ-X"
        day = "2026-12-06"
        stale = start(client, workbook([row("Beta", "B", quantity=95)]), "business", day)
        change = confirm(client, *start(client, workbook([full_width]), "business", day))
        assert change["preview"]["ledger"]["updated"] == 1
        confirm(client, *stale, expected=409)
        assert len(lines()) == 3
        # A warehouse-first file must not become a partial business receipt.
        mixed = workbook([row("Alpha", "X"), row("AliasAA", "Y")])
        login_as(client, "b-store")
        key, _ = start(client, mixed, day=day)
        targets = {"AliasAA": "AA"}
        full = client.post(B + "/jobs/" + key + "/mapping", params=FACTORY, json={"overrides": targets}).json()
        confirm(client, key, full, overrides=targets)
        login_as(client, "b-sales")
        key, partial = start(client, mixed, "business", day)
        confirm(client, key, partial, expected=409)
        assert len(lines()) == 3
        full = client.post(B + "/jobs/" + key + "/mapping", params=FACTORY, json={"overrides": targets}).json()
        assert confirm(client, key, full, overrides=targets)["preview"]["ledger"]["created"] == 2
        assert len(lines()) == 5
        extra = workbook([row("Alpha", "S"), row("Later", "T")])
        key, partial = start(client, extra, "business", day)
        assert confirm(client, key, partial)["preview"]["ledger"]["created"] == 1
        targets = {"Later": "AA"}
        full = client.post(B + "/jobs/" + key + "/mapping", params=FACTORY, json={"overrides": targets}).json()
        assert "增量排期" in confirm(client, key, full, expected=409, overrides=targets)["detail"]
        supplement = workbook([row("Later", "T")])
        key, _ = start(client, supplement, "business", day)
        full = client.post(B + "/jobs/" + key + "/mapping", params=FACTORY, json={"overrides": targets}).json()
        assert confirm(client, key, full, overrides=targets)["preview"]["ledger"]["created"] == 1
        assert len(lines()) == 7
        # Fresh preview of a same-day older warehouse file cannot roll the
        # ledger back while reusing a warehouse batch that is no longer current.
        early = workbook([row("Alpha", "SAME", quantity=50)])
        later = workbook([row("Alpha", "SAME", quantity=110)])
        login_as(client, "b-store")
        confirm(client, *start(client, early, day=day))
        login_as(client, "b-sales")
        confirm(client, *start(client, later, "business", day))
        assert "更新的仓库批次" in confirm(client, *start(client, early, "business", day), expected=409)["detail"]
        assert [r["quantity"] for r in lines() if r["reference_no"] == "SO-SAME"] == ["110"]
        login_as(client, "b-store")
        assert [int(r["quantity"]) for r in summary(client, search="SAME")["items"]] == [110]
