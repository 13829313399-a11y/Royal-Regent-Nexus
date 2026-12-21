"""A single processing order through inventory, repairs and month-end value."""
from decimal import Decimal
from uuid import uuid4

from fabric_paper_fixtures import paper_requirements
from test_fabric_approvals import command, propose, success
from test_fabric_customer_inventory import report
from test_fabric_master_chase import master
from test_fabric_subcontract_m4 import DAY, FACTORY, ROOT, request
from test_molding_sample_api import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client


def monthly(client, month="2026-07"):
    return success(client.get(BASE + "/fabric/month-close", params=dict(factory_id=FACTORY, month=month)))


def in_stock(client, key):
    return next(row for row in workspace(client)["stock"] if row["id"] == key)


def transaction(client, process="捆条", quoted=True):
    login_as(client, "admin")
    raw = post(client, payload(client, "RECEIPT", quantity="1000"))
    success(propose(client, "PRICE", raw["id"], command(client, business_date=DAY, unit_price="5", currency="CNY"),
                    mode="DIRECT"))
    product = success(client.post("/api/fabric-warehouse/master", json=master(
        code="OUT-COST", name="成品", data={"category": "FABRIC", "unit": "码"})))
    processor = success(request(client, "/processors", code="JG-COST", name="测试加工厂", processes=[process]))
    quote = dict(processor_id=processor["id"], process=process, item_code="OUT-COST", unit="码",
                 unit_price="0.70", minimum="35", basis="含税试算", effective_date=DAY)
    if quoted:
        success(request(client, "/quotes", **quote))
    order = success(request(client, "/orders", fee_version=1, process=process, processor_id=processor["id"],
        business_date=DAY, due_date=DAY, source_no="FKB-COST", inputs=[],
        requirements=paper_requirements(client, [dict(id=raw["id"], quantity="1000")]),
        outputs=[dict(id=product["id"], revision=1, quantity="1000")]))
    path = "/orders/" + order["id"]

    def act(kind, target, quantity, day=DAY, **fields):
        voucher = uuid4().hex
        success(request(client, path + "/actions", kind=kind, target_id=target, quantity=quantity, voucher=voucher,
                        business_date=day, **fields))
        state, = success(client.get(ROOT, params={"factory_id": FACTORY}))["orders"]
        return next(row for row in reversed(state["events"]) if row["voucher"] == voucher)

    sent = act("SEND", raw["id"], "1000")
    arrival = act("DELIVER", product["id"], "1000")
    assert report(client, search="OUT-COST")["groups"] == []
    receipt = act("RECEIVE", arrival["id"], "1000", location_id="fabric-A01", lot="READY")
    assert request(client, path + "/actions", kind="RAW_RETURN", target_id=sent["id"], quantity="1",
                   business_date=DAY, location_id="fabric-A01", voucher="DUP").status_code == 409
    return act, path, receipt["stock_id"], product["id"], quote


def test_rework_keeps_original_charge_and_only_adds_payable_repair(monkeypatch):
    with make_client(monkeypatch) as client:
        act, _, batch, output, _ = transaction(client)
        cost = in_stock(client, batch)["processing_cost"]
        assert Decimal(cost["unit_price"]) == Decimal("5.7")
        assert cost["totals"] == {"CNY": "5700.00"}
        act("ISSUE", batch, "200", recipient="裁床", destination="工单")
        left = in_stock(client, batch)["processing_cost"]
        assert (left["raw"], left["fee"], left["totals"]) == ({"CNY": "4000.00"}, "560.00", {"CNY": "4560.00"})
        assert report(client, search="OUT-COST")["groups"][0]["amount"] == "4560.00"
        assert monthly(client)["warehouse"][0]["closing"] == "4560.00"
        for responsibility, extra in (("PROCESSOR", 0), ("US", 70)):
            repair = act("REWORK", batch, "100", responsibility=responsibility, reason="退修")
            assert monthly(client)["warehouse"][0]["closing"] == "3990.00"
            for qty in ("60", "40"):
                act("DELIVER_AND_RECEIVE", output, qty, received_quantity=qty, location_id="fabric-A01",
                    lot=uuid4().hex, rework_id=repair["id"])
            assert Decimal(report(client, search="OUT-COST")["groups"][0]["amount"]) == 4560 + extra
            assert Decimal(monthly(client)["warehouse"][0]["closing"]) == 4560 + extra
            state, = success(client.get(ROOT, params={"factory_id": FACTORY}))["orders"]
            assert sum(Decimal(row["amount"]) for row in state["fee_lines"]) == 700 + extra


def test_late_quote_follows_remaining_laminate_across_transfer_and_return(monkeypatch):
    with make_client(monkeypatch) as client:
        act, path, batch, output, quote = transaction(client, "贴合", quoted=False)
        removed = act("ISSUE", batch, "200", recipient="裁床", destination="工单")
        moved = post(client, payload(client, "TRANSFER", batch_id=batch, quantity="300", location="A02"))
        unknown = in_stock(client, moved["id"])["processing_cost"]
        assert unknown["pending"] and unknown["raw"] == {"CNY": "1500.00"}
        assert unknown["fee"] is None and unknown["unit_price"] is None
        previous = monthly(client)
        assert previous["pricing_gaps"]["count"] == 2
        assert previous["warehouse"][0]["closing"] == "4000.00"
        success(request(client, "/quotes", **quote))
        success(request(client, path + "/price", output_id=output, business_date="2026-08-01"))
        assert monthly(client)["pricing_gaps"] == previous["pricing_gaps"]
        assert monthly(client)["warehouse"] == previous["warehouse"]
        assert monthly(client, "2026-08")["warehouse"][0]["closing"] == "4560.00"
        assert in_stock(client, moved["id"])["processing_cost"]["totals"] == {"CNY": "1710.00"}
        assert report(client, search="OUT-COST", through="2026-07-31")["groups"][0]["amount"] == "4000.00"
        post(client, payload(client, "RETURN", original_id=removed["stock_id"], quantity="100", business_date="2026-08-02"))
        assert report(client, search="OUT-COST")["groups"][0]["amount"] == "5130.00"
        assert monthly(client, "2026-08")["warehouse"][0]["closing"] == "5130.00"
