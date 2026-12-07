"""Warehouse batch decisions, through the Huakang A import, order and review endpoints."""
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi import HTTPException

from test_carton_inspection_review import FACTORY, ROOT, ok
from test_carton_item_schedule import source_row, workbook
from test_carton_procurement_api import _order_payload
from test_carton_schedule_quantity_matching_acceptance import isolated_client, manual_order
from test_molding_sample_api import login_as


def prepare(client):
    login_as(client, "admin")
    ok(client.post(f"{ROOT}/customers", json=dict(FACTORY, customer_code="DICKIE", customer_name="Dickie")))


def upload(client, rows, name):
    return ok(client.post(f"{ROOT}/weekly-imports", params=FACTORY, data={"customer_code": "DICKIE"},
                          files={"file": (name + ".xlsx", workbook(rows))}))


def source(batch, number):
    return dict(batch_id=batch["id"], source_sheet="子弹枪ITEM表", source_row=number)


def state(client):
    return ok(client.get(f"{ROOT}/schedule-order-marks", params=FACTORY))


def place(client, batch, row, number):
    doc = dict(_order_payload(), **FACTORY, contract_no=row[1], item_no=row[5], customer_po=row[3],
               product_order_quantity=row[7], due_date="2026-09-08", plan_date_manual=True,
               schedule_source=source(batch, number))
    order = ok(client.post(f"{ROOT}/orders", json=doc))
    return ok(client.post(f"{ROOT}/orders/{order['order_no']}/submit-supplier",
                          json=dict(FACTORY, expected_revision=order["revision"])))


def test_bulk_mixed_reviews_explicit_choices_and_rollback(monkeypatch, tmp_path):
    with isolated_client(monkeypatch, tmp_path) as client:
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder, CartonPurchaseOrderIssue, CartonAuditEvent
        from app.services import carton_procurement as core
        from sqlalchemy import select

        prepare(client)
        rows = [source_row(contract="B-" + str(i), qty=q) for i, q in enumerate([7000, 360, 420])]
        base = upload(client, rows, "placed")
        orders = [place(client, base, row, i) for i, row in enumerate(rows, 4)]
        rows[0][7] = 4920
        rows[0][8] = 12
        rows[1][9] = rows[2][9] = "2026-09-05"
        changed = upload(client, rows, "changed")
        rows[0][6] = "同需求再次导入"
        latest = upload(client, rows, "repeated")
        keys = [row["schedule_identity"] for row in latest["parse_summary"]["rows"]]

        def decisions():
            values = state(client)
            return [values[k]["decision"] for k in keys]

        states = decisions()
        assert states[0]["review_fields"] == [
            {"field": "数量", "before": "7000", "after": "4920"},
            {"field": "装箱", "before": "6", "after": "12"}]
        for decision in states[1:]:
            assert decision["review_fields"] == [{"field": "验货日期", "before": "2026-09-10", "after": "2026-09-05"}]
        assert all(d["change_batch_id"] == changed["id"] for d in states)
        entries = [dict(source(latest, n), expected_fingerprint=d["review_fingerprint"])
                   for n, d in enumerate(states, 4)]
        for entry, decision in zip(entries[1:], states[1:]):
            risk = decision["inspection_review"]
            entry["inspection_action"] = dict(order_no=risk["order_no"], expected_revision=risk["order_revision"],
                                              expected_fingerprint=risk["fingerprint"])
        entries[1]["inspection_action"].update(planned_arrival="2026-09-02", mark_rush=True)
        # The other supplier's plan explicitly stays at its current date.
        endpoint = f"{ROOT}/schedule-change-review/bulk"

        def submit(items):
            return client.post(endpoint, json=dict(FACTORY, rows=items))

        def stored():
            with SessionLocal() as db:
                return [(o.product_order_quantity, o.due_date, o.rush, o.revision)
                        for o in [db.get(CartonOrder, original["id"]) for original in orders]]

        def review_count():
            with SessionLocal() as db:
                return len(db.scalars(select(CartonAuditEvent.id).where(
                    CartonAuditEvent.event_type == "SCHEDULE_CHANGE_REVIEWED")).all())

        snapshot, audits = stored(), review_count()
        assert submit([entries[0], entries[0]]).status_code == 422
        assert submit([entries[0], dict(entries[1], batch_id=base["id"])]).status_code == 409
        assert submit([entries[0], dict(entries[1], inspection_action=None)]).status_code == 409
        assert submit([entries[0], dict(entries[1], inspection_action=entries[2]["inspection_action"])]).status_code == 409
        assert submit([entries[1], dict(entries[0], expected_fingerprint="0" * 64)]).status_code == 409
        assert client.post(endpoint, json={"factory_id": "huaxing", "rows": entries}).status_code == 422
        assert client.post(endpoint, json=dict(FACTORY, rows=entries[:1] * 101)).status_code == 422
        # Even if separate attributable sources resolve to one purchase, one
        # edit must not invalidate the evidence used for its second review.
        from app.services import carton_schedule_decisions as engine
        original_map = engine.decision_map
        def shared_purchase(read, marks):
            projected = original_map(read, marks)
            projected[keys[0]]["order_id"] = orders[1]["id"]
            return projected
        with monkeypatch.context() as patch:
            patch.setattr(engine, "decision_map", shared_purchase)
            conflict = submit(entries)
            assert conflict.status_code == 409 and "同一采购单" in conflict.text
        # Authorization must run for every source, before any group is acknowledged.
        calls = []
        def restrict_second(db, user, factory, customer_code):
            calls.append((factory, customer_code))
            if len(calls) == 2:
                raise HTTPException(403, "客户权限变化")
        with monkeypatch.context() as patch:
            patch.setattr(core, "ensure_customer_operation", restrict_second)
            assert submit(entries).status_code == 403
        assert calls == [("huakang-a", "DICKIE")] * 2

        # The first row's audit and the second row's supplier revision have
        # already been flushed when a later operation fails.
        def reject_rush(*args, **kwargs):
            raise HTTPException(409, "急单办理发生冲突")
        with monkeypatch.context() as patch:
            patch.setattr(core, "set_order_rush", reject_rush)
            assert submit(entries).status_code == 409
        assert stored() == snapshot and review_count() == audits and decisions() == states
        # A non-inspection row must also present its current purchase revision.
        with SessionLocal() as db:
            db.get(CartonOrder, orders[0]["id"]).revision += 1
            db.commit()
        assert submit(entries).status_code == 409 and review_count() == audits
        entries[0]["expected_fingerprint"] = decisions()[0]["review_fingerprint"]
        assert entries[0]["expected_fingerprint"] != states[0]["review_fingerprint"]
        assert ok(submit(entries)) == {"reviewed_count": 3}
        results = stored()
        assert results[0][:3] == (Decimal(7000), "2026-09-08", False)
        assert results[1][1:3] == ("2026-09-02", True) and results[2] == snapshot[2]
        assert review_count() == audits + 3 and all(not d["changes"] for d in decisions())
        assert submit(entries).status_code == 409 and review_count() == audits + 3
        with SessionLocal() as db:
            second_docs = db.scalars(select(CartonPurchaseOrderIssue.document_type).where(
                CartonPurchaseOrderIssue.order_id == orders[1]["id"]).order_by(CartonPurchaseOrderIssue.issue_sequence)).all()
            assert second_docs == ["INITIAL", "ADJUSTMENT"]
        rows[0][7] = 4600
        followup = upload(client, rows, "another-change")
        next_decision = decisions()[0]
        assert next_decision["review_fields"] == [{"field": "数量", "before": "4920", "after": "4600"}]
        next_item = dict(source(followup, 4), expected_fingerprint=next_decision["review_fingerprint"])
        gate = Barrier(2, timeout=15)
        def submit_simultaneously(_):
            gate.wait()
            return submit([next_item]).status_code
        with ThreadPoolExecutor(max_workers=2) as callers:
            assert sorted(callers.map(submit_simultaneously, range(2))) == [200, 409]
        assert review_count() == audits + 4 and stored()[0][0] == Decimal(7000)


def test_bulk_registration_excludes_uncertain_formal_and_already_marked(monkeypatch, tmp_path):
    with isolated_client(monkeypatch, tmp_path) as client:
        prepare(client)
        rows = [source_row(contract="MARK-1"), source_row("加单", contract="MARK-2"),
                source_row(contract="MARK-FORMAL"), source_row(contract="0053135"),
                source_row(contract="MARK-LATER-CANDIDATES")]
        # Two PO-less orders have equal quantities and packing. Neither is an
        # attributable order for row 7, but their existence blocks bulk marking.
        manual_order(client, **FACTORY)
        manual_order(client, **FACTORY)
        base = upload(client, rows, "register")
        place(client, base, rows[2], 6)
        endpoint = f"{ROOT}/schedule-order-marks"
        keys = [r["schedule_identity"] for r in base["parse_summary"]["rows"]]

        def register(batch, *numbers):
            return client.post(endpoint + "/bulk", json=dict(FACTORY, batch_id=batch["id"], marked=True,
                rows=[dict(source_sheet="子弹枪ITEM表", source_row=n) for n in numbers]))

        def marked(key):
            return bool(state(client).get(key, {}).get("marked"))

        assert register(base, 4, 6).status_code == 409 and not marked(keys[0])
        assert register(base, 4, 7).status_code == 409 and not marked(keys[0])
        for n, key in ((6, keys[2]), (7, keys[3])):
            single = client.post(endpoint, json=dict(FACTORY, **source(base, n), marked=True))
            assert single.status_code == 409 and not marked(key)
        rows[0][6] = "新批次"
        latest = upload(client, rows, "repeated")
        assert register(base, 4).status_code == 409
        assert ok(register(latest, 4, 5, 8))["changed_count"] == 3
        multiple_unmark = dict(FACTORY, batch_id=latest["id"], marked=False,
                               rows=[dict(source_sheet="子弹枪ITEM表", source_row=n) for n in (4, 5)])
        assert client.post(endpoint + "/bulk", json=multiple_unmark).status_code == 422
        assert marked(keys[0]) and marked(keys[1])
        assert register(latest, 4).status_code == 409
        rows[0][7] = rows[4][7] = 720
        changed = upload(client, rows, "quantity")
        assert register(changed, 4).status_code == 409
        decision = state(client)[keys[0]]["decision"]
        assert decision["review_fields"] == [{"field": "数量", "before": "360", "after": "720"}]
        assert "review_fingerprint" not in decision
        forged = dict(source(changed, 4), expected_fingerprint="0" * 64)
        assert client.post(f"{ROOT}/schedule-change-review/bulk", json=dict(FACTORY, rows=[forged])).status_code == 409
        single = client.post(f"{ROOT}/schedule-change-review", json=dict(FACTORY, **source(changed, 4)))
        assert single.status_code == 409 and "重新确认" in single.text
        assert state(client)[keys[0]]["decision"]["changes"] == ["数量"]
        confirmed = dict(FACTORY, **source(changed, 4), marked=True, reason="外购供应商已确认增加数量")
        ok(client.post(endpoint, json=confirmed))
        assert not state(client)[keys[0]]["decision"]["changes"] and marked(keys[0])
        # When competing purchases appear after an external mark, the original
        # 360-piece basis must survive an attempted reconfirmation at 720.
        uncertain = dict(FACTORY, **source(changed, 8), marked=True, reason="复核外购")
        for _ in range(2):
            manual_order(client, **FACTORY, contract_no=rows[4][1], product_order_quantity=720)
        blocked = client.post(endpoint, json=uncertain)
        assert blocked.status_code == 409
        preserved = state(client)[keys[4]]
        assert preserved["marked"] and preserved["demand_snapshot"]["quantity"] == "360"
        assert preserved["decision"]["changes"] == ["数量"]
        ok(client.post(endpoint, json=dict(uncertain, marked=False)))
        assert not marked(keys[4])
        unmark = dict(FACTORY, **source(changed, 4), marked=False)
        ok(client.post(endpoint, json=unmark))
        assert not marked(keys[0]) and marked(keys[1])
        # A cancelled placed source can have the parser's generic REVIEW_REQUIRED
        # status without ambiguous candidates. Its supplier purchase stays intact.
        cancelled = upload(client, [rows[0], ["取消单"], rows[2], rows[1]], "cancelled")
        values = state(client)
        to_review = []
        for n, key in ((6, keys[2]), (7, keys[1])):
            decision = values[key]["decision"]
            assert decision["review_fields"] == [{"field": "退单", "before": "待下单", "after": "退单"}]
            to_review.append(dict(source(cancelled, n), expected_fingerprint=decision["review_fingerprint"]))
        ok(client.post(f"{ROOT}/schedule-change-review/bulk", json=dict(FACTORY, rows=to_review)))
        values = state(client)
        assert all(not values[k]["decision"]["changes"] for k in keys[1:3])
