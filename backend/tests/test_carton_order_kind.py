"""Cutover contracts exercised through the internal and supplier HTTP routes."""
from uuid import uuid4
from sqlalchemy import select
import pytest

from test_molding_sample_api import make_client, login_as, ensure_test_user
from test_carton_supplier_portal import setup_portal, supplier_login, grant_supplier_permissions
from test_carton_procurement_api import _order_payload

BASE = "/api/carton-procurement/orders"
FACTORY = "huaxing"


def draft(kind="SAMPLE"):
    line = dict(packaging_type="外箱", paper_quality="K=K", specification="10*20*30", dimension_unit="cm",
                required_quantity=4, unit="个")
    return dict(factory_id=FACTORY, request_id=uuid4().hex, order_kind=kind, quantity_basis="EXPLICIT",
                order_date="2026-11-24", due_date="2026-12-10", lines=[line, dict(line, packaging_type="内箱")])


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_three_kinds_share_main_lines_and_atomic_promises(monkeypatch):
    with make_client(monkeypatch) as client:
        from datetime import datetime, timezone, timedelta
        from app.services import carton_procurement as core
        monkeypatch.setattr(core, "business_now", lambda: datetime(2026, 12, 8, 12, tzinfo=timezone(timedelta(hours=8))))
        setup_portal(client)
        login_as(client, "admin")
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonSupplier
        with SessionLocal() as db:
            db.add(CartonSupplier(id="other-vendor", factory_id=FACTORY, supplier_code="HISTORIC-VENDOR",
                supplier_name="历史供应商", status="ACTIVE", created_at="2026-01-01", updated_at="2026-01-01"))
            db.commit()
        wrong_vendor = client.post(BASE, json=dict(draft(), supplier_id="other-vendor"))
        assert wrong_vendor.status_code == 422 and "东康" in wrong_vendor.text
        docs = []
        for kind in ("SAMPLE", "WORKSHOP_MISC"):
            body = dict(draft(kind), product_order_quantity=None, customer_due_date=None,
                        customer_code="", customer_name="", contract_no="", item_no="")
            for i, paper in enumerate(body["lines"], 1):
                paper["item_no"] = f"{kind}-{i}"
            row = ok(client.post(BASE, json=body), 201)
            assert row["product_order_quantity"] is None and row["customer_due_date"] is None
            assert row["order_kind"] == kind and row["order_no"].startswith("SP-")
            assert [line["item_no"] for line in row["lines"]] == [f"{kind}-1", f"{kind}-2"]
            assert row["supplier_id"] != "other-vendor"
            assert not row["customer_code"] and not row["contract_no"] and row["product_order_quantity"] is None
            assert ok(client.post(BASE, json=body), 201)["id"] == row["id"]
            row = ok(client.post(f"{BASE}/{row['order_no']}/submit-supplier",
                                 json=dict(factory_id=FACTORY, expected_revision=row["revision"])))
            issued = client.post(f"{BASE}/{row['order_no']}/purchase-order-issues.xlsx",
                                 json=dict(factory_id=FACTORY, expected_revision=row["revision"]))
            assert issued.status_code == 200, issued.text
            from io import BytesIO
            from openpyxl import load_workbook
            sheet = load_workbook(BytesIO(issued.content), read_only=True).active
            assert sheet["F5"].value == ("样板单" if kind == "SAMPLE" else "杂单")
            assert sheet["J5"].value == sheet["F6"].value == sheet["J6"].value == "未填写"
            assert sheet["K9"].value == "纸品子货号"
            assert [sheet[f"K{n}"].value for n in (10, 11)] == [f"{kind}-1", f"{kind}-2"]
            current = client.get(f"{BASE}/{row['order_no']}/purchase-order.xlsx", params=dict(factory_id=FACTORY))
            assert current.status_code == 200, current.text
            purchase = load_workbook(BytesIO(current.content), read_only=True).active
            assert [purchase[f"I{n}"].value for n in (10, 11)] == [sheet["F5"].value] * 2
            assert [purchase[f"J{n}"].value for n in (10, 11)] == [f"{kind}-1", f"{kind}-2"]
            assert client.get(f"{BASE}/{row['order_no']}/splits", params=dict(factory_id=FACTORY)).status_code == 404
            docs.append(row)
        regular = ok(client.get(BASE, params=dict(factory_id=FACTORY)))["items"]
        assert regular and all(row["order_kind"] == "REGULAR" and row["order_no"].startswith("CT") for row in regular)
        mixed = ok(client.get(BASE, params=dict(factory_id=FACTORY, order_kind="ALL")))["items"]
        assert {r["order_kind"] for r in mixed} == {"REGULAR", "SAMPLE", "WORKSHOP_MISC"}
        for kind in ("SAMPLE", "WORKSHOP_MISC"):
            items = ok(client.get("/api/carton-unified-orders", params=dict(factory_id=FACTORY, kind=kind)))["items"]
            assert len(items) == 1 and items[0]["order"]["order_kind"] == kind
        from app.db import SessionLocal
        from app.models.carton_special_requests import SpecialRequest, UnifiedDelivery
        from app.models.carton_procurement import CartonPurchaseOrderIssue
        from app.models.carton_supplier_portal import SupplierCommitment
        supplier_login(client)
        shipments = []
        for doc in docs:
            with SessionLocal() as db:
                issue = db.scalar(select(CartonPurchaseOrderIssue.id).where(CartonPurchaseOrderIssue.order_id == doc["id"]))
            papers = [dict(order_line_id=p["id"], issue_id=issue, expected_revision=0, promised_date="2026-12-08") for p in doc["lines"]]
            url = "/api/carton-supplier/commitments/batch"
            assert client.put(url, json=dict(factory_id=FACTORY, lines=papers[:1])).status_code == 422
            assert client.put(url, json=dict(factory_id=FACTORY, lines=[papers[0], dict(papers[1], promised_date="2026-12-09")])).status_code == 422
            with SessionLocal() as db:
                assert not db.get(SupplierCommitment, papers[0]["order_line_id"])
            ok(client.put(url, json=dict(factory_id=FACTORY, lines=papers)))
            shipments.extend(dict(order_line_id=p["order_line_id"], issue_id=issue, quantity=1, unit_price=2) for p in papers)
        from test_carton_special_delivery_import import file_for
        original = file_for([(dict(doc, request_no=doc["order_no"]), "P2-ERP", 1, 2) for doc in docs])
        preview = ok(client.post("/api/carton-supplier/shipments/import-preview", files=original))
        bad = file_for([(dict(docs[0], request_no=docs[0]["order_no"], item_no="WRONG-ITEM"), "P2-WRONG", 1, 2)])
        rejected = ok(client.post("/api/carton-supplier/shipments/import-preview", files=bad))["groups"][0]["rows"][0]
        assert rejected["requires_source_correction"] and rejected["status"] == "BLOCKED"
        entries = preview["groups"][0]["rows"]
        assert {entry["order_line_id"] for entry in entries} == {doc["lines"][0]["id"] for doc in docs}
        assert all(entry["status"] == "READY" for entry in entries)
        extra = dict(packaging_type="内箱", paper_quality="K=K", specification="10*20*30", dimension_unit="cm",
                     quantity=1, unit="个", unit_price=2, purpose="额外送货")
        body = dict(factory_id=FACTORY, request_id=uuid4().hex, delivery_note_no="P2-MIX",
                    delivery_date="2026-12-08", formal_lines=shipments, extra_lines=[extra])
        group = ok(client.post("/api/carton-supplier/unified-deliveries", json=body), 201)
        assert group["id"].startswith("FORMAL:") and len(group["lines"]) == 5
        assert ok(client.post("/api/carton-supplier/unified-deliveries", json=body), 201)["id"] == group["id"]
        documents = ok(client.get("/api/carton-supplier/documents", params=dict(factory_id=FACTORY)))
        delivery = next(doc for doc in documents if doc["document_no"] == "P2-MIX")
        typed_items = {line["item_no"] for line in delivery["lines"] if line["order_kind"] in {"SAMPLE", "MISC"}}
        assert typed_items == {"SAMPLE-1","SAMPLE-2","WORKSHOP_MISC-1","WORKSHOP_MISC-2"}
        assert {line["order_kind"] for line in delivery["lines"]} == {"SAMPLE", "MISC", "UNKNOWN"}
        assert {doc["document_no"] for doc in documents if doc["kind"] == "PURCHASE"} >= {
            row["document_no"] for row in preview["groups"][0]["rows"]}
        for purchase in (doc for doc in documents if doc["kind"] == "PURCHASE"
                         and any(order["order_kind"] in {"SAMPLE", "MISC"} for order in doc["orders"])):
            selection = dict(documents=[dict(factory_id=FACTORY, kind="PURCHASE", id=purchase["id"])])
            generic = client.post("/api/carton-supplier/documents/export.xlsx", json=selection)
            assert generic.status_code == 200 and generic.content.startswith(b"PK")
            rows = list(load_workbook(BytesIO(generic.content), read_only=True)["采购单"].values)
            headers = rows[0]
            assert headers[8] == "货号" and headers[14:18] == ("变更前", "本次变化", "变更后", "单位")
            source = next(row for row in docs if row["order_no"] == purchase["orders"][0]["order_no"])
            kind = source["order_kind"]
            expected = [f"{kind}-1", f"{kind}-2"]
            assert [line["item_no"] for line in purchase["lines"]] == expected
            assert [r[8] for r in rows[1:]] == expected
            assert [r[headers.index("纸品子货号")] for r in rows[1:]] == expected
            assert {r[headers.index("订单类型")] for r in rows[1:]} == {"样板单" if kind == "SAMPLE" else "杂单"}
            assert all(r[14:17] == (0, 4, 4) for r in rows[1:])
            formal_erp = client.post("/api/carton-supplier/documents/order-import.xlsx", json=selection)
            assert formal_erp.status_code == 422 and "正单导入模板" in formal_erp.text
        login_as(client, "warehouse_keeper")
        from test_carton_supplier_portal import receive_payload
        receipt = receive_payload(client, group["formal"])
        for line, source in zip(receipt["lines"], group["formal"]["lines"]):
            line.update(received_quantity=1, difference_reason="", unit_price=2)
            line["location_allocations"][0]["quantity"] = 1
            if source["id"].endswith("U001"):
                line.update(no_order_decision="SAMPLE", sample_purpose="打样", unit="个")
        body = dict(factory_id=FACTORY, request_id=uuid4().hex, acceptance_date="2026-12-08",
                    formal=dict(expected_revision=receipt["expected_revision"], lines=receipt["lines"]))
        posted = ok(client.post("/api/carton-unified-deliveries/" + group["id"] + "/receive", json=body))
        assert posted["receipts"]
        balances = ok(client.get("/api/carton-procurement/inventory/balances", params=dict(factory_id=FACTORY)))
        assert typed_items <= {balance["item_no"] for balance in balances}
        assert {"SAMPLE", "WORKSHOP_MISC"} <= {kind for balance in balances for kind in balance["business_kinds"]}
        with SessionLocal() as db:
            assert not db.scalar(select(SpecialRequest.id)) and not db.scalar(select(UnifiedDelivery.id))


def test_submitter_only_own_unlocked_sample_and_misc(monkeypatch):
    with make_client(monkeypatch) as client:
        for name in ("engineer", "engineer_peer"):
            ensure_test_user(name)
            grant_supplier_permissions("user-" + name.replace("_", "-"),
                                       permissions=("carton_procurement:special_request_submit",))
        login_as(client, "engineer")
        assert client.post(BASE, json=_order_payload()).status_code == 403
        body = draft()
        assert client.post(BASE, json=dict(body, created_by="user-engineer-peer")).status_code == 422
        row = ok(client.post(BASE, json=body), 201)
        patch = dict(body, expected_revision=row["revision"], reason="补充订单资料", note="第一次修改")
        ok(client.patch(BASE + "/" + row["order_no"], json=patch))
        login_as(client, "engineer_peer")
        assert client.patch(BASE + "/" + row["order_no"], json=patch).status_code == 403
        assert ok(client.get("/api/carton-unified-orders", params=dict(factory_id=FACTORY)))["total"] == 0
        login_as(client, "admin")
        result = client.post(BASE + "/" + row["order_no"] + "/submit-supplier",
                             json=dict(factory_id=FACTORY, expected_revision=row["revision"]+1))
        assert result.status_code == 200, result.text
        login_as(client, "engineer")
        assert ok(client.get("/api/carton-unified-orders", params=dict(factory_id=FACTORY)))["total"] == 0
        assert client.post(BASE, json=body).status_code == 403


@pytest.mark.parametrize("kind", ["REGULAR", "SAMPLE", "WORKSHOP_MISC"])
def test_cancel_unshipped_b_issue_returns_stock_once(monkeypatch, kind):
    from test_carton_replenishment_api import setup, body, replenish
    with make_client(monkeypatch) as client:
        if kind == "REGULAR":
            row, stock = setup(client, monkeypatch)
        else:
            from test_carton_special_requests import setup as prepare
            from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, INTERNAL, EXTERNAL
            place = prepare(client)
            typed = issued_sample(client, kind)
            dispatch = native_dispatch(typed)
            dispatch["formal_lines"][0]["quantity"] = "100"
            original = ok(client.post(EXTERNAL, json=dispatch), 201)
            login_as(client, "admin")
            ok(client.post(INTERNAL + "/" + original["id"] + "/receive", json=native_acceptance(original, place, "100")))
            selected = ok(client.post("/api/carton-unified-orders/selected", json=dict(factory_id=FACTORY,
                items=[dict(kind=kind, id=typed["order_no"])])))
            row = selected[0]["order"]
            stock = ok(client.get("/api/carton-procurement/inventory/positions", params=dict(factory_id=FACTORY)))
        response = replenish(client, row, body(row, stock, responsibility="SUPPLIER"))
        result = ok(response, 201)
        params = dict(factory_id=FACTORY, expected_revision=result["order"]["revision"],
                      request_id=uuid4().hex, reason="核实补单无须再送")
        issue_id = result["issue"]["id"]
        url = f"{BASE}/{row['order_no']}/replenishments/{issue_id}/undo"
        from fastapi import HTTPException
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent
        from app.models.auth import SystemNotification
        from app.services import carton_procurement, carton_supplier_evidence_guard
        def locked(*_):
            raise HTTPException(409, "月结已锁")
        for module, gate in ((carton_procurement, "_ensure_period_open"), (carton_supplier_evidence_guard, "ensure_evidence_open")):
            with monkeypatch.context() as m:
                m.setattr(module, gate, locked)
                assert client.post(url, json=params).status_code == 409
            with SessionLocal() as db:
                assert not db.scalar(select(CartonAuditEvent.id).where(CartonAuditEvent.entity_id == issue_id,
                                     CartonAuditEvent.event_type == "ORDER_REPLENISHMENT_CANCELLED"))
                assert db.get(SystemNotification, "carton-stop-" + issue_id) is None
        first = ok(client.post(url, json=params))
        assert ok(client.post(url, json=params))["movement_ids"] == first["movement_ids"]
        assert len(first["movement_ids"]) == 1
        assert client.post(url, json=dict(params, request_id=uuid4().hex)).status_code == 409
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder, CartonAuditEvent
        from app.models.auth import SystemNotification
        with SessionLocal() as db:
            assert db.get(CartonOrder, row["id"]).status == "COMPLETED"
            assert db.scalar(select(CartonAuditEvent.id).where(CartonAuditEvent.entity_id == issue_id,
                             CartonAuditEvent.event_type == "ORDER_REPLENISHMENT_CANCELLED"))
            assert db.get(SystemNotification, "carton-stop-" + issue_id)

@pytest.mark.parametrize("responded", [False, True])
def test_undone_replenishment_is_only_a_separate_stop_notice(monkeypatch, responded):
    from decimal import Decimal
    from carton_test_data import _orders
    from test_carton_p1_lifecycle import PORTAL, respond
    from test_carton_replenishment_api import setup, body, replenish, ledger

    with make_client(monkeypatch) as client:
        row, stock = setup(client, monkeypatch)
        first = ok(replenish(client, row, body(row, stock, "SUPPLIER", 1)), 201)
        second = ok(replenish(client, first["order"], body(first["order"], stock, "OWN", 2)), 201)
        b1, b2 = first["issue"]["id"], second["issue"]["id"]
        setup_portal(client)

        def tasks(internal=False):
            path = "/internal/changes" if internal else "/changes"
            data = ok(client.get(PORTAL + path, params={"factory_id": FACTORY}))
            return [t for t in data["items"] if t["source_kind"] == "REPLENISHMENT" and t["order_id"] == row["id"]]

        old = next(t for t in tasks() if t["source_id"] == b1)
        if responded:
            ok(respond(client, old, "READ"))
            ok(respond(client, old, "ACCEPT", promised_date="2026-08-05"))
            ok(respond(client, old, "DISPUTE", reason="核对补单"))

        login_as(client, "admin")
        current = next(o for o in _orders(client) if o["id"] == row["id"])
        url = f"{BASE}/{row['order_no']}/replenishments/{b1}/undo"
        params = dict(factory_id=FACTORY, expected_revision=current["revision"],
                      request_id=uuid4().hex, reason="无需再补")
        saved = ok(client.post(url, json=params))
        assert ok(client.post(url, json=params)) == saved
        before = ledger(client)
        internal = next(t for t in tasks(True) if t["is_cancellation"])
        assert internal["pending"] and not internal["can_respond"]

        supplier_login(client)
        entries = tasks()
        notification_id = "carton-stop-" + b1
        notifications = "/api/system/notifications"

        def system_notice():
            return next(n for n in ok(client.get(notifications)) if n["id"] == notification_id)

        assert system_notice()["status"] == "unread"
        if responded:
            ok(client.patch(f"{notifications}/{notification_id}", json={"status": "read"}))
            assert system_notice()["status"] == "read"
        assert client.patch(f"{notifications}/{notification_id}", json={"status": "handled"}).status_code == 409
        assert len(entries) == 2 and not any(t["source_id"] == b1 for t in entries)
        stop = next(t for t in entries if t["is_cancellation"])
        live = next(t for t in entries if t["source_id"] == b2)
        assert stop["source_id"] == internal["source_id"] and stop["replenishment_issue_id"] == b1
        assert stop["pending"] and stop["can_respond"] and not stop["read"]
        assert stop["action"] == "CANCEL" and stop["change_reason"] == "无需再补"
        assert not stop["promised_date"] and not stop["planned_date"] and stop["status"] == "PENDING"
        assert [(Decimal(p["before_quantity"]), Decimal(p["quantity"])) for p in stop["lines"]] == [(1, 0)]
        original, notice = stop["publication_history"]
        assert original["source_id"] == b1 and original["superseded"] and original["read"] == responded
        assert original["status"] == ("DISPUTED" if responded else "PENDING")
        assert notice["source_id"] == stop["source_id"] and not notice["superseded"]
        assert live["pending"] and not live["is_cancellation"]
        for stale in (old, {**old, "expected_revision": stop["expected_revision"]}, stop):
            assert respond(client, stale, "ACCEPT", promised_date="2026-08-05").status_code == 409
            assert respond(client, stale, "DISPUTE", reason="已撤").status_code == 409
        assert respond(client, old, "READ").status_code == 409
        assert respond(client, live, "ACK_CANCEL").status_code == 409
        assert ok(respond(client, stop, "READ"))["pending"]
        assert not system_notice()["handled_at"]
        key = uuid4().hex
        done = ok(respond(client, stop, "ACK_CANCEL", request_id=key))
        handled = system_notice()
        assert handled["status"] == "handled" and handled["handled_at"]
        assert handled["payload"]["issue_id"] == b1
        assert ok(respond(client, stop, "ACK_CANCEL", request_id=key)) == done
        assert respond(client, stop, "ACK_CANCEL").status_code == 409
        assert done["status"] == "CANCEL_ACKNOWLEDGED" and not done["pending"] and not done["can_respond"]
        assert done["publication_history"][0] == original
        assert [event["status"] for event in done["publication_history"][1]["response_history"]] == [
            "READ", "CANCEL_ACKNOWLEDGED"]
        supplier_login(client)
        assert system_notice() == handled
        assert ok(respond(client, live, "ACCEPT", promised_date="2026-08-05"))["status"] == "ACCEPTED"
        assert system_notice() == handled
        login_as(client, "admin")
        assert not any(t["pending"] for t in tasks(True))
        assert ledger(client) == before


def test_supplement_customer_rechecks_old_and_new_assignment(monkeypatch):
    from test_carton_procurement_api import _ensure_dickie_customer
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _ensure_dickie_customer(client)
        ensure_test_user("engineer")
        ensure_test_user("warehouse_keeper")
        grant_supplier_permissions("user-engineer", permissions=("carton_procurement:special_request_submit",))
        login_as(client, "engineer")
        body = draft()
        row = ok(client.post(BASE, json=body), 201)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonCustomer
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        from app.models.auth import AuthUser
        with SessionLocal() as db:
            cid = db.scalar(select(CartonCustomer.id).where(CartonCustomer.factory_id == FACTORY,
                                                          CartonCustomer.customer_code == "DICKIE"))
            owner = db.scalar(select(AuthUser.id).where(AuthUser.username == "warehouse_keeper"))
            db.merge(CartonCustomerAssignment(customer_id=cid, user_id=owner, factory_id=FACTORY))
            db.commit()
        patch = dict(body, customer_code="DICKIE", customer_name="Dickie", expected_revision=row["revision"], reason="补齐真实客户")
        assert client.patch(BASE + "/" + row["order_no"], json=patch).status_code == 403
        login_as(client, "warehouse_keeper")
        moved = ok(client.patch(BASE + "/" + row["order_no"], json=patch))
        assert moved["customer_code"] == "DICKIE"
        login_as(client, "engineer")
        assert client.patch(BASE + "/" + row["order_no"], json=dict(patch, expected_revision=moved["revision"])).status_code == 403
        assert ok(client.get("/api/carton-unified-orders", params=dict(factory_id=FACTORY, responsibility_scope="ALL")))["total"] == 0
        login_as(client, "warehouse_keeper")
        second = ok(client.post(BASE, json=draft("WORKSHOP_MISC")), 201)
        sent = ok(client.post(f"{BASE}/{second['order_no']}/submit-supplier",
                              json=dict(factory_id=FACTORY, expected_revision=second["revision"])))
        ok_issue = client.post(f"{BASE}/{sent['order_no']}/purchase-order-issues.xlsx",
                               json=dict(factory_id=FACTORY, expected_revision=sent["revision"]))
        assert ok_issue.status_code == 200
        from app.models.carton_procurement import CartonPurchaseOrderIssue
        with SessionLocal() as db:
            issue = db.scalar(select(CartonPurchaseOrderIssue).where(CartonPurchaseOrderIssue.order_id == sent["id"]))
            issue_id, before = issue.id, issue.snapshot_json
        after = ok(client.patch(f"{BASE}/{sent['order_no']}/supplement", json=dict(factory_id=FACTORY,
            expected_revision=sent["revision"], customer_code="DICKIE", contract_no="补录合同", item_no="补录货号", reason="补录实际打样客户")))
        assert after["contract_no"] == "补录合同" and after["item_no"] == "补录货号"
        assert after["customer_code"] == "DICKIE" and after["revision"] == sent["revision"] + 1
        with SessionLocal() as db:
            assert db.get(CartonPurchaseOrderIssue, issue_id).snapshot_json == before
