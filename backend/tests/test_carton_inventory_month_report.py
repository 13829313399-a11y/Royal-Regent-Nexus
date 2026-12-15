from decimal import Decimal as D

from sqlalchemy import select

from app.services.carton_inventory_closing import inventory_month_report
from test_carton_inventory_valuation import (
    Audit, CartonClosing, CartonClosingGenerateRequest, USER, db, generate_closings, movement, seed,
)


def test_month_report_preserves_snapshot_and_separates_units_currency_and_factory(db):
    seed(db, [
        movement("opening", "10", "2", at="2026-08-31T15:59:59Z"),
        movement("receive", "10", "4"),
        movement("issue", "-5", "99"),
        movement("loss", "-1", "99", movement_type="ADJUSTMENT"),
        movement("sheets", "2", "8", unit="张"),
        movement("unknown", "3", "0", currency="HKD"),
        movement("other", "1", "5", customer_code="", customer_name=""),
        movement("next", "50", "1", at="2026-09-30T16:00:00Z"),
        movement("foreign", "90", "9", factory_id="huadeng"),
    ])
    def read():
        return {(row["customer_code"], row["currency"]): row
                for row in inventory_month_report(db, "huaxing", "2026-09")}

    report = read()
    assert not db.scalar(select(CartonClosing))
    assert set(report) == {("TEST", "CNY"), ("TEST", "HKD"), ("", "CNY")}
    assert report["TEST", "HKD"]["ending_amount"] is None
    assert D(report["", "CNY"]["ending_amount"]) == 5
    cny = report["TEST", "CNY"]
    assert D(cny["ending_amount"]) == 58  # 14 × 3 + 2 × 8
    units = {row["unit"]: row for row in cny["quantities_by_unit"]}
    assert [D(units["个"][field + "_quantity"]) for field in
            ("opening", "inbound", "outbound", "adjustment", "ending")] == [10, 10, 5, -1, 14]
    assert D(units["张"]["ending_quantity"]) == 2
    closings = generate_closings(db, CartonClosingGenerateRequest(factory_id="huaxing", period="2026-09"), USER)
    target = next(row for row in closings if row.customer_code == "TEST" and row.currency == "CNY")
    assert target.ending_amount == D(cny["ending_amount"])
    target.status, target.confirmed_by, target.confirmed_at = "CONFIRMED", "keeper", "2026-10-01"
    db.commit()
    before = list(db.execute(select(CartonClosing.__table__)))
    events = list(db.scalars(select(Audit.id)))
    assert read() == report
    assert not (db.dirty or db.new or db.deleted)
    assert list(db.execute(select(CartonClosing.__table__))) == before
    assert list(db.scalars(select(Audit.id))) == events


def test_month_report_requires_scoped_read_and_valid_period(monkeypatch):
    from test_molding_sample_api import login_as, make_client

    path = "/api/carton-procurement/closings/live"
    params = {"factory_id": "huaxing", "period": "2026-09"}
    with make_client(monkeypatch) as client:
        assert client.get(path, params=params).status_code == 401
        login_as(client, "warehouse_keeper")
        assert client.get(path, params=params).json() == []
        assert client.get(path, params={**params, "period": "2026-13"}).status_code == 422
        assert client.get(path, params={**params, "factory_id": "huadeng"}).status_code == 403
