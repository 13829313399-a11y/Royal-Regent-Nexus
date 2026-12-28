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
            if db.get_bind().dialect.name == "sqlite":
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
            from app.services.carton_schedule_huakang_b import ARCHIVE_KIND
            assert record.kind == ARCHIVE_KIND
            # Only SQLite could persist this legacy 25-character value.
            # PostgreSQL must exercise withdrawal with the actual stored kind.
            if db.get_bind().dialect.name == "sqlite":
                record.kind = "carton-huakang-b-original"
                db.commit()
        assert (archived["row_count"], archived["history_count"]) == (0, 1)
        from test_carton_schedule_final_closure import preview_request
        preview, payload = preview_request(client, {"id": archived["batch_id"], **FACTORY})
        assert not preview["blockers"]
        assert client.post(f"{BASE}/imports/{archived['batch_id']}/undo", json=payload).status_code == 200


def test_hkb_history_only_allows_own_unsynced_uploads(monkeypatch, tmp_path):
    from uuid import uuid4
    import test_molding_sample_api as auth
    from test_carton_schedule_final_closure import audit_link, missing_rows, persist, preview_request
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    for actor, role in (("b-keeper", "position_warehouse_keeper"), ("b-chief", "position_warehouse_supervisor")):
        monkeypatch.setitem(auth.TEST_USER_SPECS, actor, (actor, "同名员工", role, "huakang-b", "pmc-warehouse"))

    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch

        def create(n, owner="b-chief", kind=""):
            return persist(client, missing_rows(n), kind=kind, factory="huakang-b", owner=owner)

        def history():
            response = client.get(BASE + "/imports", params={**FACTORY, "summary_only": True,
                                  "import_types": "WEEKLY_SCHEDULE,INSPECTION_SCHEDULE"})
            assert response.status_code == 200, response.text
            return {x["id"]: x for x in response.json()["items"]}

        def undo(item, payload):
            return client.post(f"{BASE}/imports/{item['id']}/undo", json=payload)

        login_as(client, "b-keeper")
        keeper = create(6, "b-keeper")
        _, keeper_payload = preview_request(client, keeper)
        login_as(client, "b-chief")
        own, adopted, direct, final = create(7), create(8), create(9, kind="UPLOADED"), create(10, kind="GENERATED")
        bad, legacy = create(11, kind="invalid"), create(14)
        inspect, other_inspect = create(12), create(13, "b-keeper")
        with SessionLocal() as db:
            db.get(CartonImportBatch, legacy["id"]).import_profile = '{"source_system":"CUSTOMER_ORDER_CENTER"}'
            for entry in (inspect, other_inspect):
                db.get(CartonImportBatch, entry["id"]).import_type = "INSPECTION_SCHEDULE"
            db.commit()
        assert client.get(f"{BASE}/imports/{keeper['id']}/undo-preview", params=FACTORY).status_code == 403
        assert undo(keeper, keeper_payload).status_code == 403
        _, old_payload = preview_request(client, adopted)
        audit_link(adopted, "BUSINESS_SCHEDULE_SYNCED", adopted["id"], {"source_kind": "UPLOADED"})
        listing = history()
        assert listing[own["id"]]["schedule_withdraw"]["blockers"] == []
        for entry, access in ((keeper, "OTHER"), (direct, "BUSINESS"), (final, "BUSINESS"),
                              (adopted, "BUSINESS"), (legacy, "BUSINESS"), (bad, "UNKNOWN"), (other_inspect, "OTHER")):
            result = listing[entry["id"]]
            assert result["parse_summary"]["history_access"] == access
            assert result["schedule_withdraw"] is None
            if entry != other_inspect:
                assert client.get(f"{BASE}/imports/{entry['id']}/undo-preview", params=FACTORY).status_code == 403
            assert undo(entry, {**old_payload, "request_id": uuid4().hex}).status_code == 403
        assert undo(adopted, old_payload).status_code == 403
        for entry in (own, inspect):
            assert listing[entry["id"]]["parse_summary"]["history_access"] == "OWN"
        assert undo(inspect, {**FACTORY, "reason": "撤销本人补传查货表"}).status_code == 200
        _, payload = preview_request(client, own)
        from dataclasses import replace
        from app.services import carton_special_requests
        from app.services.auth import AuthOverrideContext
        original_lock = carton_special_requests.locked_actor

        def denied_after_lock(*args):
            actor = original_lock(*args)
            denied = AuthOverrideContext("block", "carton_procurement:read", "deny", "huakang-b", "*")
            return replace(actor, overrides=(*actor.overrides, denied))

        with monkeypatch.context() as locked:
            locked.setattr(carton_special_requests, "locked_actor", denied_after_lock)
            assert undo(own, payload).status_code == 403
        assert history()[own["id"]]["status"] != "REJECTED"
        saved = undo(own, payload)
        with monkeypatch.context() as locked:
            locked.setattr(carton_special_requests, "locked_actor", denied_after_lock)
            assert undo(own, payload).status_code == 403
        assert saved.status_code == 200 and saved.json()["status"] == "REJECTED"
        assert undo(own, payload).json() == saved.json()
        login_as(client, "b-keeper")
        _, current = preview_request(client, keeper)
        assert undo(keeper, current).status_code == 200
        after = history()
        for entry in (adopted, direct, final, legacy, bad, other_inspect):
            assert after[entry["id"]]["status"] != "REJECTED"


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
        for contract in ("NEW-STORE", "B"):
            batch = next(x for x in summary(client)["items"] if x["contract_no"] == contract)
            assert client.get(f"{BASE}/imports/{batch['batch_id']}/undo-preview", params=FACTORY).status_code == 403
            entry = client.get(BASE + "/imports", params={**FACTORY, "summary_only": True,
                               "import_type": "WEEKLY_SCHEDULE"}).json()["items"]
            assert next(x for x in entry if x["id"] == batch["batch_id"])["parse_summary"]["history_access"] == "BUSINESS"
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


def justplay(*, suffix=" CB0", hidden=False, duplicate=False):
    book = Workbook()
    book.active.title = "接单汇总"
    book.active.append(["参考汇总", 999999])
    book.create_sheet("车衣部").sheet_state = "hidden"
    headers = ["订单\n编号", "客名", "客PO", "来单\n日期", "合同", "货号", "子货号", "报关货号",
               "产品名称", "版本", "数量", "装箱数", "国家", "日期码", "行Q期", "截数期", "货价(HK$)",
               "产值\n(万)", "箱数", "箱唛", "订单备注", "出货日期", "接单类型", "发票号"]
    for title, kind in (("华康B", "正单"), ("华康B已验货", "正单"), ("取消单", "取消单"), ("问单", "问单")):
        sheet = book.create_sheet(title)
        sheet.append(["Justplay"])
        sheet.append(["汇总"])
        sheet.append(headers + (["客PO"] if duplicate else []))
        sheet.append(["汇总", None, None, None, None, "001", None, None, "合计", None, 120])
        values = ["SO-A" if title == "华康B" else title, "Alpha", "00003", "2026-11-11", "A", "ROOT",
                  "ROOT" + suffix, "01", "货品", "AC", 60, 3, "中国", "3136HK01", "2026-12-24", "2026-12-18",
                  26.832, 0.160992, 20, "箱唛原文", "=1+1", "2027-01-01", kind, "发票号不作生产备注"]
        sheet.append(values)
        sheet["U5"].data_type = "s"
        if title == "华康B":
            if hidden:
                sheet.sheet_state = "hidden"
            sheet.append(["SO-B", "Beta", "", *values[3:14], "2026-12-16", *values[15:]])
            sheet["U6"].data_type = "s"
            sheet.append(["SO-C", "Alpha", *values[2:22], "备料单"])
            sheet["U7"].data_type = "s"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_justplay_requires_official_sheet_and_exact_headers():
    from app.services.carton_procurement_imports import parse_carton_file
    from app.services.huakang_b_heyuan_export import export_heyuan
    for source in (justplay(hidden=True), justplay(duplicate=True)):
        with pytest.raises(HTTPException, match="华康B"):
            parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", source, "huakang-b")
        with pytest.raises(HTTPException, match="华康B"):
            export_heyuan(source, "test.xlsx")
    with pytest.raises(HTTPException, match="华康 B"):
        parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", justplay(), "huakang-a")
    with pytest.raises(HTTPException, match="文件已有 ITEM 表"):
        export_heyuan(workbook([row("Alpha", "A")]), "统一表.xlsx")


def test_export_distinguishes_item_header_from_sheet_name():
    from app.services.huakang_b_heyuan_export import export_heyuan
    book = Workbook()
    sheet = book.active
    sheet.title = "item表"
    sheet.append(["统一排期"])
    sheet.append(["合同基本信息"])
    sheet.append(HEADERS)
    sheet.append(["在排订单"])
    data = BytesIO()
    book.save(data)
    with pytest.raises(HTTPException, match="文件已有 ITEM 表"):
        export_heyuan(data.getvalue(), "小写.xlsx")

    other = Workbook()
    other.active.title = "ITEM表"
    other.active.append(["其他格式"])
    data = BytesIO()
    other.save(data)
    with pytest.raises(HTTPException, match="需有唯一可见"):
        export_heyuan(data.getvalue(), "同名.xlsx")


def test_justplay_conversion_is_read_only_and_intake_is_per_customer(monkeypatch, tmp_path):
    from openpyxl import load_workbook
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setitem(auth.TEST_USER_SPECS, "jp-sales", ("jp", "业务", "position_sales_business", "huakang-b", "sales-business"))
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch
        from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerSource
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "AA", "Alpha")
        customer(client, "BB", "Beta")
        login_as(client, "jp-sales")
        source = justplay()
        files = {"file": ("外部系统.xlsx", source)}
        url = B + "/export-heyuan"
        assert client.post(url, params={"factory_id": "huaxing"}, files=files).status_code == 404
        response = client.post(url, params=FACTORY, files=files)
        assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
        book = load_workbook(BytesIO(response.content))
        assert book.sheetnames[:3] == ["接单表", "正单评审表", "ITEM表"]
        assert len(book.sheetnames) == 8
        for title in book.sheetnames[:2]:
            sheet = book[title]
            assert sheet["N5"].value == 26.832 and sheet["O5"].value == 1609.92
            assert sheet["P5"].data_type == "f" and sheet["T5"].data_type == "s"
            assert sheet["T5"].value == "=1+1" and sheet["AA5"].value == 5
        sheet = book["ITEM表"]
        assert sheet["E5"].value == "SO-A" and sheet["F5"].value == "00003" and sheet["F6"].value is None
        assert sheet["H5"].value == "ROOT" and sheet["AF5"].value == "ROOT CB0"
        assert sheet["AM5"].value is None and sheet["AS5"].value == 5
        assert book["原始_华康B"]["X4"].data_type == "s"
        # A row moved from the inspected section cannot become an active order.
        from app.services.carton_procurement_imports import parse_carton_file
        sheet["AR5"] = "华康B已验货"
        moved = BytesIO()
        book.save(moved)
        with pytest.raises(HTTPException, match="分区不符"):
            parse_carton_file("WEEKLY_SCHEDULE", "跨区排序.xlsx", moved.getvalue(), "huakang-b")
        job, preview = start(client, source, "business")
        assert preview["order_count"] == 2 and preview["active_count"] == 3 and preview["history_count"] == 0
        assert preview["mapping"][0]["source_rows"] == [5, 7]
        assert len(preview["source_warnings"]) == 2
        with SessionLocal() as db:
            assert not any(db.query(model).count() for model in (OrderLedgerLine, CartonImportBatch, OrderLedgerSource))
        assert confirm(client, job, preview)["preview"]["ledger"]["created"] == 2
        assert confirm(client, *start(client, source, "business"))["preview"]["ledger"]["unchanged"] == 2
        changed = load_workbook(BytesIO(source))
        changed["华康B"]["Q5"] = "=1+1"  # missing formula cache cannot erase the prior price
        missing = BytesIO()
        changed.save(missing)
        blocked = start(client, missing.getvalue(), "business", day="2026-12-04")
        assert "港币单价" in confirm(client, *blocked, expected=409)["detail"]
        roundtrip = start(client, response.content, "business")
        assert roundtrip[1]["history_count"] == 1
        assert confirm(client, *roundtrip)["preview"]["ledger"]["unchanged"] == 2
        with SessionLocal() as db:
            rows = db.query(OrderLedgerLine).order_by(OrderLedgerLine.customer_code).all()
            assert [(r.customer_code, r.reference_no, r.product_no) for r in rows] == [
                ("AA", "SO-A", "ROOT CB0"), ("BB", "SO-B", "ROOT CB0")]
            data = rows[0].data
            assert data["unit_price_hkd"] == "26.832" and data["amount_hkd"] == "1609.920000"
            assert data["line_q"] == "2026-12-24" and data["requested_ship_date"] == "2026-12-18"
            assert "华康B 第 5 行" in data["lineage"]["source"] and not rows[0].shipped_quantity
            assert db.query(OrderLedgerSource).filter_by(sha256=preview["archive_key"]).one().content == source
            for batch in db.query(CartonImportBatch):
                assert "business_details" not in batch.parse_summary_json and "unit_price_hkd" not in batch.parse_summary_json


@pytest.mark.parametrize("origin", ["warehouse", "business"])
def test_justplay_changed_subitem_is_not_new_demand(monkeypatch, tmp_path, origin):
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        from app.db import SessionLocal
        from app.models.customer_order_ledger import OrderLedgerLine
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "AA", "Alpha")
        customer(client, "BB", "Beta")
        before = workbook([row("Alpha", "A", suffix="")])
        confirm(client, *start(client, before, origin))
        for _ in range(2):
            job, preview = start(client, justplay(), "business", day="2026-12-10")
            assert preview["order_count"] == 1 and len(preview["held_items"]) == 1
            assert "华康B 第 5 行" in preview["held_items"][0]
            confirm(client, job, preview)
        with SessionLocal() as db:
            old = {line.product_no for line in db.query(OrderLedgerLine).filter_by(customer_code="AA")}
            assert old == ({"ROOT"} if origin == "business" else set())
            assert db.query(OrderLedgerLine).count() == 1 + len(old)
        assert len(start(client, justplay(), "warehouse", day="2026-12-10")[1]["held_items"]) == 1

        legacy = list(row("Alpha", "M", suffix="-M"))
        legacy[3] = ""
        confirm(client, *start(client, workbook([legacy]), origin, day="2026-12-11"))
        legacy[3] = "SO-LATER"
        upgraded = start(client, workbook([legacy]), "business", day="2026-12-12")
        assert "核对原 SO" in upgraded[1]["held_items"][0]
        assert not confirm(client, *upgraded)["batches"]
        dropped = list(row("Alpha", "A", suffix=""))
        dropped[3] = ""
        reverse = start(client, workbook([dropped]), "business", day="2026-12-13")
        assert "核对原 SO" in reverse[1]["held_items"][0]
        assert not confirm(client, *reverse)["batches"]
        new = list(row("Beta", "NEW"))
        mixed = workbook([new, [*new[:3], "", *new[4:]], [*new[:3], "SO-SECOND", *new[4:]]])
        combined = start(client, mixed, "business", day="2026-12-14")
        assert combined[1]["order_count"] == 2 and "本行缺 SO" in combined[1]["held_items"][0]
        assert confirm(client, *combined)["preview"]["ledger"]["created"] == 2


def test_justplay_preserves_formatted_ids_and_rejects_error_cells():
    from openpyxl import load_workbook
    from app.services.carton_procurement_imports import parse_carton_file
    from app.services.huakang_b_heyuan_export import export_heyuan
    book = load_workbook(BytesIO(justplay()))
    cell = book["华康B"]["C5"]
    cell.value, cell.number_format = 3, "00000"
    book["华康B"]["D5"] = 45567
    source = BytesIO()
    book.save(source)
    def parse():
        return parse_carton_file("WEEKLY_SCHEDULE", "report.xlsx", source.getvalue(), "huakang-b")

    assert parse()["rows"][0]["customer_po"] == "00003"
    assert parse()["business_details"][5]["received_date"] == "2024-10-02"
    out = load_workbook(BytesIO(export_heyuan(source.getvalue(), "report.xlsx")))
    assert out["ITEM表"]["F5"].value == out["原始_华康B"]["F4"].value == "00003"
    cell.value = "#REF!"
    source = BytesIO()
    book.save(source)
    with pytest.raises(HTTPException, match="第 5 行客PO"):
        parse()
    cell.value = "00003"
    book["华康B"]["Q5"] = -1
    source = BytesIO()
    book.save(source)
    with pytest.raises(HTTPException, match="货价或产值为负数"):
        parse()


@pytest.mark.parametrize("action", ["read", "write"])
def test_justplay_honors_explicit_denials_in_legacy_mode(action, monkeypatch):
    from dataclasses import replace
    from app.core.config import settings
    from app.services.auth import AuthOverrideContext
    from app.services.carton_schedule_huakang_b import authorize_business
    from test_customer_order_ledger import user
    monkeypatch.setattr(settings, "authz_mode", "legacy")
    permission = "customer_order:" + action
    actor = user([action], factory="huakang-b")
    authorize_business(None, actor, "huakang-b", permission)
    denied = replace(actor, overrides=(AuthOverrideContext("blocked", permission, "deny", "huakang-b", "sales-business"),))
    with pytest.raises(HTTPException) as error:
        authorize_business(None, denied, "huakang-b", permission)
    assert error.value.status_code == 403


def test_business_one_upload_export_date_revision_and_permissions(monkeypatch, tmp_path):
    from openpyxl import load_workbook
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setitem(auth.TEST_USER_SPECS, "jp-sales", ("jp", "业务", "position_sales_business", "huakang-b", "sales-business"))
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs as jobs
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch
        from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerSource
        monkeypatch.setattr(jobs, "LOCK_ROOT", tmp_path)
        monkeypatch.setattr(jobs, "_jobs", {})
        login_as(client, "admin")
        customer(client, "AA", "Alpha")
        customer(client, "BB", "Beta")
        source = justplay()
        files = {"file": ("fixture.xlsx", source)}
        assert client.post(B + "/jobs", params={**FACTORY, "origin": "warehouse"}, files=files).status_code == 422
        wh, _ = start(client, source)
        assert client.post(f"{B}/jobs/{wh}/export-heyuan", params=FACTORY).status_code == 404
        login_as(client, "jp-sales")
        identifier, undated = start(client, source, "business", day="")
        base = f"{B}/jobs/{identifier}"
        assert undated["as_of_date"] == "" and undated["order_count"] == 2
        confirm(client, identifier, undated, expected=422)
        output = client.post(base + "/export-heyuan", params=FACTORY)
        assert output.status_code == 200 and output.headers["cache-control"] == "private, no-store"
        book = load_workbook(BytesIO(output.content))
        assert book["ITEM表"]["E5"].value == "SO-A"
        assert book["映射说明"]["C2"].value == "fixture.xlsx"
        assert client.post(base + "/export-heyuan", params={"factory_id": "huaxing"}).status_code == 404
        login_as(client, "admin")
        assert client.post(base + "/export-heyuan", params=FACTORY).status_code == 404
        login_as(client, "jp-sales")
        assert client.post(base + "/mapping", params=FACTORY, json={"as_of_date": "2026-02-30"}).status_code == 422
        dated = {"as_of_date": "2026-12-15"}
        check = client.post(base + "/mapping", params=FACTORY, json=dated).json()
        assert check["as_of_date"] == dated["as_of_date"] and check["fingerprint"] != undated["fingerprint"]
        assert client.get(base, params=FACTORY).json()["preview"]["as_of_date"] == ""
        stale = {**dated, "fingerprint": undated["fingerprint"]}
        assert client.post(base + "/confirm", params=FACTORY, json=stale).status_code == 409
        with SessionLocal() as db:
            assert not any(db.query(model).count() for model in (OrderLedgerLine, OrderLedgerSource, CartonImportBatch))
        body = {**dated, "fingerprint": check["fingerprint"]}
        saved = client.post(base + "/confirm", params=FACTORY, json=body)
        assert saved.status_code == 200, saved.text
        assert saved.json()["preview"]["ledger"]["created"] == 2
        assert len(saved.json()["batches"]) == 2
        unified, _ = start(client, output.content, "business", day="2026-12-15")
        assert client.post(f"{B}/jobs/{unified}/export-heyuan", params=FACTORY).status_code == 422

        # Independent auto-previews must not share a lease, even for identical bytes.
        assert client.post(base + "/release", params=FACTORY).status_code == 404
        def begin_temporary():
            r = client.post(B + "/jobs", params={**FACTORY, "origin": "business"},
                            data={"temporary": "true"}, files=files)
            assert r.status_code == 202, r.text
            url = B + "/jobs/" + r.json()["id"]
            for _ in range(100):
                state = client.get(url, params=FACTORY).json()
                if state.get("preview"):
                    return url
                sleep(.05)
            pytest.fail("temporary preview not ready")

        first = begin_temporary()
        second = begin_temporary()
        assert first != second
        login_as(client, "admin")
        assert client.post(first + "/release", params=FACTORY).status_code == 404
        login_as(client, "jp-sales")
        assert client.post(first + "/release", params=FACTORY).status_code == 204
        assert client.get(first, params=FACTORY).status_code == 410
        assert client.get(second, params=FACTORY).json()["preview"]["active_count"] == 3
        assert client.post(second + "/release", params=FACTORY).status_code == 204


def jp_report(*, changed=False, mixed=False, restored=False):
    from openpyxl import load_workbook
    book = load_workbook(BytesIO(justplay(suffix="")))
    for name, heading in (("华康B", "接单未完成报表"), ("问单", "问单排货报表"),
                          ("取消单", "接单取消单报表"), ("华康B已验货", "2026年接单已验货排货报表")):
        tab = book[name]
        tab["E1"] = "华康B车间JP客" + heading
        tab["Y3"] = "备注"
    main = book["华康B"]
    main["Y5"] = "换纸箱，成品库存转单"
    main["B6"], main["E6"] = "WM", "B"
    if mixed:
        book["问单"]["E1"] = "另一客户"
    for so in ("DONE", "CANCEL", "SPLIT"):
        vals = [cell.value for cell in main[5]]
        vals[0] = vals[4] = so
        if changed and so == "SPLIT":
            continue
        if changed and so in {"DONE", "CANCEL"}:
            target = book["取消单" if so == "CANCEL" else "华康B已验货"]
            if so == "CANCEL":
                vals[22] = "取消单"
            target.append(vals)
        else:
            main.append(vals)
    if changed:
        main["G5"], main["J5"], main["L5"], main["T5"] = "ROOT CB0", "密封盒", 12, 5
        main["J6"] = "新版"
    if restored:
        main["I5"] = "恢复"
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def test_jp_file_identification_and_commercial_alignment():
    from openpyxl import load_workbook
    from app.services.carton_procurement_imports import parse_carton_file
    from app.services.huakang_b_heyuan_export import export_heyuan
    def parse(source):
        return parse_carton_file("WEEKLY_SCHEDULE", "test.xlsx", source, "huakang-b")
    with pytest.raises(HTTPException, match="客户标题"):
        parse(jp_report(mixed=True))
    damaged = load_workbook(BytesIO(jp_report()))
    damaged["华康B"]["E1"] = "另一客户"
    stream = BytesIO()
    damaged.save(stream)
    with pytest.raises(HTTPException, match="客户标题"):
        parse(stream.getvalue())
    data = jp_report(changed=True)
    original = parse(data)
    output = export_heyuan(data, "source.xlsx")
    mapped = parse(output)
    assert original["jp_complete"] and mapped["jp_complete"]
    assert original["section_counts"] == mapped["section_counts"]
    assert len(original["huakang_b_history"]) == 2
    from decimal import Decimal
    def commercial_fields(info):
        return [dict(values, amount_hkd=Decimal(values["amount_hkd"])) for values in info["business_details"].values()]
    assert commercial_fields(original) == commercial_fields(mapped)
    assert "换纸箱" in original["rows"][0]["note"] == mapped["rows"][0]["note"]
    legacy = load_workbook(BytesIO(output))
    legacy["ITEM表"]["AD5"] = "订单备注"
    past = BytesIO()
    legacy.save(past)
    assert "换纸箱" in parse(past.getvalue())["rows"][0]["note"]
    broken = load_workbook(BytesIO(output))
    broken["接单表"]["D5"] = "SO-OTHER"
    stream = BytesIO()
    broken.save(stream)
    with pytest.raises(HTTPException, match="不一致"):
        parse(stream.getvalue())


def test_jp_full_report_holds_old_demand_and_recovers(monkeypatch, tmp_path):
    import test_molding_sample_api as auth
    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        from app.services import carton_file_jobs
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch
        from app.models.customer_order_ledger import OrderLedgerLine
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "JP", "JP")
        customer(client, "BB", "Beta")
        job, first = start(client, jp_report(), "business")
        assert first["unresolved_count"] == 0 and first["order_count"] == 5
        assert {item["customer_code"] for item in first["mapping"]} == {"JP"}
        confirm(client, job, first, expected=422, overrides={"WM": "BB"})
        original = confirm(client, job, first)
        draft_payload = {**_order_payload(), **FACTORY, "customer_name": "JP", "customer_code": "JP",
                         "contract_no": "SPLIT", "item_no": "ROOT", "customer_po": "00003",
                         "product_order_quantity": "60", "customer_due_date": "2026-12-18",
                         "schedule_source": {"batch_id": original["batches"][0]["batch_id"],
                                             "source_sheet": "华康B", "source_row": 10}}
        created = client.post(BASE + "/orders", json=draft_payload)
        assert created.status_code == 201, created.text
        draft = created.json()
        second = start(client, jp_report(changed=True), "business", day="2026-12-15")
        info = second[1]["jp_changes"]
        assert info["inspected"] == 1 and info["cancelled"] == ["CANCEL"]
        assert len(info["holds"]) == 2 and "包装版本" in info["changed"][0]
        receipt = confirm(client, *second)
        assert receipt["preview"]["ledger"]["updated"] == 1
        retry = confirm(client, *second)
        assert retry["batches"][0]["duplicate"] and retry["preview"]["jp_changes"] == info
        shown = {item["contract_no"]: item for item in summary(client)["items"]}
        assert set(shown) == {"A", "B", "SPLIT"}
        assert all(not shown[k]["can_order"] for k in ("A", "SPLIT"))
        assert "货号或包装" in shown["A"]["label"]
        assert "拆单" in shown["SPLIT"]["label"]

        def dashboard(kind):
            from datetime import datetime
            from app.services import carton_procurement
            with monkeypatch.context() as clock:
                clock.setattr(carton_procurement, "business_now", lambda: datetime(2026, 12, 17, 12))
                page = client.get(BASE + "/dashboard/workspace", params={**FACTORY, "kind": kind})
            assert page.status_code == 200, page.text
            return page.json()

        current = dashboard("ACTIONABLE")
        deadlines = dashboard("TIMING")
        assert [item["contractNo"] for item in deadlines["items"]] == ["B"]
        assert deadlines["items"][0]["reminder"]["state"] == "OVERDUE"
        assert current["category_summary"]["missing"] == deadlines["total"] == 1
        holds = dashboard("SCHEDULE_HOLD")
        assert holds["total"] == 2 and holds["summary"]["missing"] == 0
        for contract, label in (("A", "货号或包装待核对"), ("SPLIT", "缺行待核对")):
            item, = [a for a in current["items"] if a["contractNo"] == contract]
            assert item in holds["items"] and item["kind"] == "SCHEDULE_HOLD"
            assert item["reminder"]["label"] == label and item["reminder"]["state"] == "REVIEW"
            assert not item["reminder"]["deadline"] and item["reminder"]["days"] is None
            assert item["suggestion"] == shown[contract]["label"]
            assert (item["batchId"], item["sourceRow"]["source_row"]) == (
                shown[contract]["batch_id"], shown[contract]["source_row"])
        assert not {"A", "SPLIT"}.intersection(a["contractNo"] for a in dashboard("MISSING_ORDER")["items"])
        rejected = client.post(f"{BASE}/orders/{draft['order_no']}/submit-supplier",
                               json={**FACTORY, "expected_revision": draft["revision"]})
        assert rejected.status_code == 409 and "暂停下单" in rejected.text
        payload = {**_order_payload(), **FACTORY, "customer_name": "JP", "customer_code": "JP",
                   "contract_no": "A", "item_no": "ROOT", "customer_po": "00003",
                   "schedule_source": {"batch_id": original["batches"][0]["batch_id"],
                                       "source_sheet": "华康B", "source_row": 5}}
        response = client.post(BASE + "/orders", json=payload)
        assert response.status_code == 409 and "货号或包装" in response.text
        with SessionLocal() as db:
            assert db.query(OrderLedgerLine).count() == 5
            assert all("unit_price_hkd" not in b.parse_summary_json for b in db.query(CartonImportBatch))
        again = start(client, jp_report(restored=True), "business", day="2026-12-16")
        assert len(again[1]["jp_changes"]["restored"]) == 2
        confirm(client, *again)
        shown = {item["contract_no"]: item for item in summary(client)["items"]}
        assert shown["A"]["can_order"] and "暂停" not in shown["SPLIT"]["label"]
        assert dashboard("SCHEDULE_HOLD")["total"] == 0
        assert {"A", "SPLIT"} <= {a["contractNo"] for a in dashboard("TIMING")["items"]}
        released = client.post(f"{BASE}/orders/{draft['order_no']}/submit-supplier",
                               json={**FACTORY, "expected_revision": draft["revision"]})
        assert released.status_code == 200, released.text


@pytest.mark.parametrize("unified", [False, True])
def test_jp_report_converts_numbered_enquiry_once_on_business_confirmation(monkeypatch, tmp_path, unified):
    from openpyxl import load_workbook
    import test_molding_sample_api as auth

    monkeypatch.setattr(auth, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.huakang_b_jp import JPExport
        from app.services import carton_file_jobs
        monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
        login_as(client, "admin")
        customer(client, "JP", "JP")
        with SessionLocal() as db:
            JPExport.__table__.create(db.connection(), checkfirst=True)
            db.add(JPExport(id="historical", factory_id="huakang-b", actor="sales",
                first_number=9999, last_number=10000, request_hash="old", created_at="2026-11-12T01:02:03",
                content=b"original", data={"prefix": "0126", "rows": [
                    {"qty": "0"}, {"customer_po": "PO-OLD", "qty": "50", "item_t": "ROOT"}]}))
            db.commit()

        url = "/api/customer-order-ledger/lines"
        number = "0126-10000"

        def current():
            result = client.get(url, params={**FACTORY, "jp_enquiries": "include", "q": number}).json()
            assert result["total"] == 1
            return result["items"][0]

        book = load_workbook(BytesIO(jp_report()))
        book["华康B"]["A5"] = number
        book["华康B"]["C5"] = book["华康B"]["E5"] = number
        for day, stage in (("11", "确认单"), ("12", "正单")):
            book["华康B"]["W5"] = stage
            data = BytesIO()
            book.save(data)
            source = data.getvalue()
            if unified:
                from app.services.huakang_b_heyuan_export import export_heyuan
                source = export_heyuan(source, "original.xlsx")
            first = start(client, source, "business", "2026-12-" + day)
            assert current()["status"] == "enquiry"  # preview alone never converts
            confirm(client, *first)
            row = current()
            assert row["jp_schedule"]["stage"] == stage
            if stage == "确认单":
                assert row["status"] == "enquiry"
                continue
            assert row["jp_converted"] and row["quantity"] == "60"
            again = start(client, source, "business", "2026-12-" + day)
            counts = confirm(client, *again)["preview"]["ledger"]
            assert counts["created"] == counts["updated"] == 0
            assert current() == row
            detail = client.get(url + "/" + row["id"], params=FACTORY).json()
            assert len(detail["versions"]) == 1
            assert detail["jp_enquiry"]["data"]["po_no"] == "PO-OLD"
            assert detail["jp_enquiry"]["quantity"] == "50"
            pending = client.get(url, params={**FACTORY, "jp_enquiries": "only"}).json()
            assert [item["reference_no"] for item in pending["items"]] == ["0126-9999"]
