from decimal import Decimal as D
from uuid import uuid4

from test_carton_price_corrections_integrated import (
    BASE, FACTORY, act, actors, detail, goods, ok, order, outbound, positions,
    raw_snapshot, receive, settle,
)
from test_carton_return_date_corrections import command as correct_date, current_state
from test_carton_settlement_collaboration import review, save


def lock_november(client):
    closing = ok(client.post(BASE + "/closings/generate", json={"factory_id": FACTORY, "period": "2026-11"}))[0]
    for status in ("PENDING", "CONFIRMED", "LOCKED"):
        closing = ok(client.post(BASE + f"/closings/{closing['id']}/status", json={
            "factory_id": FACTORY, "expected_revision": closing["revision"], "status": status,
        }))
    assert closing["status"] == "LOCKED"
    return closing


def unlock(client, closing, reason):
    return ok(client.post(BASE + f"/closings/{closing['id']}/unlock", json={
        "factory_id": FACTORY, "expected_revision": closing["revision"], "reason": reason,
    }))


def test_first_return_and_corrected_actual_date_respect_the_same_locked_cost_month(actors):
    source = receive(actors, quantity="8", day="2026-11-29")
    actors.clock["day"] = "2026-12-02"
    scope = {"factory_id": FACTORY}
    client = actors.supervisor
    item = {"order_line_id": actors.line_id, "location_id": source["location_id"], "quantity": "1"}
    fields = {**scope, "return_date": "2026-11-30", "reason": "核实供应商实际交接日期"}
    issue = {**fields, "request_id": uuid4().hex, "document_no": "RET-CROSSED", "issue_kind": "RETURN"}
    single = {**issue, **item, "movement_type": "OUTBOUND"}
    earlier = ok(actors.warehouse.post(BASE + "/inventory/movements", json={**single, "request_id": uuid4().hex}), 201)
    closing = lock_november(client)

    # An open December posting can still return stock actually handed over in December.
    open_return = outbound(actors, 1, kind="RETURN")
    november = goods(actors, "2026-11")["source_fingerprint"]
    before = raw_snapshot()
    orders_url = BASE + f"/orders/{actors.order_no}"
    stocked = ok(client.get(orders_url + "/return-stock", params=scope))
    attempts = [
        actors.warehouse.post(BASE + "/inventory/movements", json=single),
        actors.warehouse.post(BASE + "/inventory/movements/bulk", json={**issue, "items": [item]}),
        client.post(orders_url + "/return-stock", json={
            **fields, "request_id": uuid4().hex, "expected_revision": stocked["revision"],
            "source_fingerprint": stocked["source_fingerprint"], "lines": [item],
        }),
        client.post(orders_url + "/return", json={**fields, "expected_revision": order(actors)["revision"]}),
        client.post(BASE + f"/inventory/movements/{open_return['id']}/return-date/corrections",
                    json=correct_date(current_state(open_return["id"]), "2026-11-30")),
        client.post(BASE + f"/inventory/movements/{earlier['id']}/reverse",
                    json={**scope, "reason": "与实物交接单核对后冲销"}),
    ]
    for response in attempts:
        assert response.status_code == 409, response.text
        assert all(word in response.json()["detail"] for word in ("2026-11", "库存成本月结", "主管", "解锁"))
    assert raw_snapshot() == before
    assert goods(actors, "2026-11")["source_fingerprint"] == november
    unlock(client, closing, "核对十一月实退交接凭证")
    posted = ok(actors.warehouse.post(BASE + "/inventory/movements", json=single), 201)
    assert posted["return_date"] == "2026-11-30" and posted["occurred_at"].startswith("2026-12-02")
    assert goods(actors, "2026-11")["source_fingerprint"] != november


def test_manual_first_payable_at_recorded_cost_after_cross_month_return_allows_supplier_signoff(actors):
    day = "2026-11-29"
    first = receive(actors, quantity="8", price="3", vendor_price="3", day=day)
    agreed, _ = act(actors, first, "PROPOSE", client=actors.supervisor, proposed_unit_price="3.50")
    assert agreed["status"] == "APPLIED"
    manual = ok(actors.warehouse.post("/api/carton-unified-deliveries/warehouse-receive", json={
        "factory_id": FACTORY, "request_id": uuid4().hex, "delivery_note_no": "MANUAL-B",
        "delivery_date": day, "acceptance_date": day, "order_revisions": {actors.order_no: order(actors)["revision"]},
        "formal_lines": [{"order_line_id": actors.line_id, "delivered_quantity": "4", "received_quantity": "4",
                          "unit_price": "2", "location_allocations": [{"location_id": first["location_id"], "quantity": "4"}]}],
    }))
    second = {"line_id": manual["receipts"][0]["lines"][0]["id"]}
    initial = detail(actors, second)
    assert initial["current_unit_price"] is None and D(initial["current_cost_unit_price"]) == 2

    actors.clock["day"] = "2026-12-02"
    returned = outbound(actors, 2, kind="RETURN")
    december = goods(actors, "2026-12")
    assert any(row["source_key"] == "RETURN:" + returned["id"] for row in december["sources"])
    draft = save(actors.supervisor, goods(actors, "2026-11"))
    assert review(actors.supplier, draft).status_code == 409
    stock = positions(actors)
    assert sum(D(row["balance"]) for row in stock) == 10
    assert sum(D(row["cost_amount"]) for row in stock) == 30
    original = raw_snapshot()
    blocked, _ = act(actors, second, "PROPOSE", client=actors.supervisor, proposed_unit_price="3", expected=409)
    assert "跨月" in blocked["detail"]
    closing = lock_november(actors.supervisor)
    locked, _ = act(actors, second, "PROPOSE", client=actors.supervisor, proposed_unit_price="2", expected=409)
    assert "2026-11" in locked["detail"] and "解锁" in locked["detail"]
    unlock(actors.supervisor, closing, "核实十一月手工收料原始单价")
    accepted, _ = act(actors, second, "PROPOSE", client=actors.supervisor, proposed_unit_price="2")
    version = accepted["versions"][-1]
    assert version["status"] == "APPLIED" and version["previous_payable_price"] is None
    assert D(version["previous_cost_price"]) == D(version["proposed_unit_price"]) == 2
    summary = accepted["impact"]["summary"]
    assert all(D(summary[key]) == 0 for key in ("source_cost_difference", "inbound_cost_difference",
               "outbound_cost_difference", "other_cost_difference", "ending_cost_difference", "bridge_difference"))
    assert raw_snapshot() == original and positions(actors) == stock
    assert goods(actors, "2026-12")["source_fingerprint"] == december["source_fingerprint"]
    bill = settle(actors, "2026-11", document=draft)
    assert bill["status"] == "CONFIRMED" and bill["result"]["supplier_review"]["decision"] == "CONFIRMED"
    assert D(bill["result"]["net_amount"]) == 36
    amount_by_source = {row["source_key"]: D(row["amount"]) for row in bill["sources"]}
    assert amount_by_source == {"RECEIPT:" + first["line_id"]: 28, "RECEIPT:" + second["line_id"]: 8}
