"""Overlap a single and batch purchase against the same effective schedule."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from test_carton_schedule_batch import BASE, URL, isolated, orders, setup
from test_carton_schedule_coverage_integrated import order_body
from test_molding_sample_api import make_client


def test_single_and_batch_contend_for_the_same_source_without_partial_orders(monkeypatch):
    with make_client(monkeypatch) as client:
        batch, bulk = setup(client, monkeypatch)
        single = order_body(batch, "53607")
        single.update(
            order_date="2026-11-04", due_date="2026-11-20",
            lines=[{**bulk["lines"][0], "usage_quantity": "6"}],
        )
        competing = {"single": (BASE + "/orders", single), "batch": (URL, bulk)}
        ready = Barrier(2, timeout=15)

        def submit(name):
            ready.wait()
            path, payload = competing[name]
            response = client.post(path, json=payload)
            return name, response

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = dict(workers.map(submit, competing))

        assert sorted(result.status_code for result in responses.values()) == [201, 409], {
            name: response.text for name, response in responses.items()
        }
        winning_batch = responses["batch"].status_code == 201
        expected_contracts = {"53607", "53608"} if winning_batch else {"53607"}
        records = orders(client)
        assert len(records) == len(expected_contracts)
        assert {record["contract_no"] for record in records} == expected_contracts

        from sqlalchemy import func, select
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement, CartonPurchaseOrderIssue

        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonAuditEvent).where(
                CartonAuditEvent.event_type == "SCHEDULE_ORDER_LINKED",
            )) == len(expected_contracts)
            assert db.scalar(select(func.count()).select_from(CartonPurchaseOrderIssue)) == 0
            assert db.scalar(select(func.count()).select_from(CartonInventoryMovement)) == 0
