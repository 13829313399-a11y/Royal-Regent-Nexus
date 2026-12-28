"""The overview reads the selected versions and never repairs data on GET."""
import json
from decimal import Decimal
from importlib import import_module

import pytest
from test_internal_quote_alternative_groups import body, counts
from test_internal_quote_alternatives import fill, freeze_versions
from test_internal_quote_api import login, logout, make_client
from test_internal_quote_series_workflow import ROOT, pair, product, sales


def overview(client, quote):
    response = client.get(f"{ROOT}/{quote['id']}/series-overview")
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()


@pytest.mark.parametrize("jp", [False, True])
def test_overview_uses_each_saved_summary_and_the_real_frozen_prices(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "overview-admin", "admin", "*", "*")
        first, second = [fill(client, q) for q in pair(client, jp)]
        first_url = f"{ROOT}/{first['id']}"
        assert client.put(first_url + "/reference-snapshot/fx", json={
            "revision": first["header_revision"], "hkd_usd": "8", "rmb_hkd": "0.80",
        }).status_code == 200
        first = product(client, first["id"])
        changed = client.patch(first_url, json={"revision": first["header_revision"], "target_customer_price": "RMB 0.64"})
        assert changed.status_code == 200, changed.text
        first = changed.json()
        before = counts()
        rows = overview(client, second)
        assert counts() == before
        a, b = rows
        assert [r["quote_id"] for r in rows] == [first["id"], second["id"]]
        assert [r["region_code"] for r in rows] == ["mainland", "indonesia"]
        assert [r["qty"] for r in rows] == [3000, 18000]
        assert a["target_usd"] == "0.1000" and Decimal(a["difference_usd"]) > 0
        assert b["target_usd"] == "1200.0000" and b["quote_usd"] is None and b["parts"] == []
        assert [(i["section_code"], i["state"]) for i in b["blockers"]] == [("sales", "freight")]
        saved = sales(second)
        response = client.put(f"{ROOT}/{second['id']}/sections/sales", json={"revision": saved["revision"], "payload": {
            **saved["payload"], "indonesia_freight_confirmed": True, "indonesia_freight_hkd": 0}})
        assert response.status_code == 200, response.text
        second = product(client, second["id"])
        rows = overview(client, first)
        assert Decimal(rows[1]["difference_usd"]) < 0
        calculator = import_module("app.services.internal_quote_calculator")
        for row in rows:
            assert not row["blockers"]
            summary = client.get(f"{ROOT}/{row['quote_id']}/summary").json()
            pricing = summary["rr2_cost_summary"]["shipping_pricing"]
            assert row["cost_hkd"] == summary["factory_price_hkd"]
            assert row["quote_hkd"] == summary["authoritative_factory_quote_hkd"]
            assert row["markup"] == pricing["markup"]
            assert row["active_markup_moq"] == pricing["active_markup_moq"]
            assert Decimal(row["hkd_usd"]) == Decimal(pricing["hkd_usd"])
            if row["quote_id"] == first["id"]:
                assert Decimal(row["rmb_hkd"]) == Decimal("0.80")
            assert row["indonesia_freight_hkd"] == summary["rr2_cost_summary"]["indonesia_freight_hkd"]
            assert row["additional_tax_hkd"] == pricing["additional_tax_hkd"]
            assert row["quote_usd"] == calculator.decimal_text(
                Decimal(summary["authoritative_factory_quote_hkd"]) / Decimal(pricing["hkd_usd"]))
            assert "sections" not in row and "snapshot" not in row
            if jp:
                assert [p["kind"] for p in row["parts"]] == ["main", "accessory", "packaging"]
                for part, group in zip(row["parts"], [*pricing["pricing_groups"], pricing["global_pricing"]], strict=True):
                    assert part["cost_hkd"] == group["cost_hkd"] and part["markup"] == group["markup"]
            else:
                assert row["parts"] == []
        with import_module("app.db").SessionLocal() as db:
            model = import_module("app.models.internal_quote").InternalQuote
            original = db.get(model, first["id"]).target_customer_price
            db.get(model, first["id"]).target_customer_price = "USD " + "9" * 100
            db.commit()
            excessive = overview(client, first)[0]
            assert excessive["quote_usd"] == a["quote_usd"] and excessive["target_usd"] is None
            assert excessive["difference_usd"] is None
            db.get(model, first["id"]).target_customer_price = original
            db.commit()
        freeze_versions(client, [first, second])
        service = import_module("app.services.internal_quote")
        monkeypatch.setattr(service, "_rr2_cost_summary", lambda *a, **kw: pytest.fail("frozen version recalculated"))
        frozen = overview(client, second)
        for source, snapshot in zip(rows, frozen, strict=True):
            assert snapshot["frozen"] and not snapshot["blockers"]
            for key in ("cost_hkd", "quote_hkd", "quote_usd", "parts", "difference_usd",
                        "indonesia_freight_hkd", "additional_tax_hkd"):
                assert snapshot[key] == source[key]
        # One damaged frozen row must not hide the rest or be recalculated.
        with import_module("app.db").SessionLocal() as db:
            record = db.get(service.InternalQuote, first["id"])
            data = json.loads(record.final_submission_manifest_json)
            data["rr2_cost_summary"] = {"t1": [None], "shipping_pricing": None}
            record.final_submission_manifest_json = json.dumps(data)
            db.commit()
        damaged, unaffected = overview(client, second)
        assert damaged["blockers"][0]["state"] == "incomplete" and damaged["quote_usd"] is None
        assert unaffected == frozen[1]


def test_overview_never_leaks_across_scopes_or_guesses_missing_figures(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "overview-scope", "admin", "*", "*")
        a, b = pair(client, extra=True)
        url = f"{ROOT}/{a['id']}/series-overview"
        dbm = import_module("app.db")
        models = import_module("app.models.internal_quote")
        auth = import_module("app.models.auth")
        with dbm.SessionLocal() as db:
            db.get(models.InternalQuote, a["id"]).reference_snapshot_id = ""
            other = db.get(models.InternalQuote, b["id"])
            other.target_customer_price = "USD 1,2"
            reference = db.get(models.InternalQuoteReferenceSet, other.reference_snapshot_id)
            snapshot = json.loads(reference.snapshot_json)
            del snapshot["fx"]["rmb_hkd"]
            reference.snapshot_json = json.dumps(snapshot)
            db.commit()
            permission = db.query(auth.AuthPermission).filter_by(code="internal_quote:summary_read").one()
            db.query(auth.AuthRolePermission).filter_by(role_id="sales_customer_owner", permission_id=permission.id).delete()
            db.commit()
        rows = overview(client, a)
        assert all(r["quote_usd"] is None and r["cost_hkd"] is None and r["difference_usd"] is None for r in rows)
        assert any(i["state"] == "reference" for i in rows[0]["blockers"])
        assert rows[1]["target_usd"] is None
        assert any(i["state"] == "reference" for i in rows[1]["blockers"])
        assert {item["section_code"] for item in rows[1]["blockers"]} >= {"painting", "assembly", "engineering", "sales"}
        with dbm.SessionLocal() as db:
            assert db.get(models.InternalQuote, a["id"]).reference_snapshot_id == ""
        logout(client)
        login(client, "overview-section", "sales_customer_owner", "sales-business")
        assert client.get(f"{ROOT}/{b['id']}").json()["summary_visible"] is False
        hidden = client.get(f"{ROOT}/{b['id']}/batch-products")
        assert hidden.status_code == 200, hidden.text
        assert all(r["reference_fx"] is None and r["markup_followers"] is None
                   and r["packaging_follows_markup"] is None for r in hidden.json())
        assert client.get(url).status_code == 403
        logout(client)
        login(client, "overview-foreign", "sales_customer_supervisor", "sales-business", "huakang-a")
        assert client.get(url).status_code == 403


def test_overview_tracks_alternative_group_and_rejects_changed_versions(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "overview-group", "admin", "*", "*")
        quotes = [fill(client, q) for q in pair(client)]
        copies = client.post(f"{ROOT}/{quotes[0]['id']}/alternative-groups", json=body(client, quotes))
        assert copies.status_code == 200, copies.text
        selected = copies.json()["quotes"]
        assert [r["quote_id"] for r in overview(client, selected[1])] == [q["id"] for q in selected]
        service = import_module("app.services.internal_quote")
        original = service.get_quote_summary

        def concurrent_update(db, quote_id, *args, **kwargs):
            result = original(db, quote_id, *args, **kwargs)
            model = service.InternalQuote
            db.query(model).filter_by(id=quote_id).update({model.header_revision: model.header_revision + 1})
            return result

        monkeypatch.setattr(service, "get_quote_summary", concurrent_update)
        assert client.get(f"{ROOT}/{quotes[0]['id']}/series-overview").status_code == 409

        def concurrent_archive(db, quote_id, *args, **kwargs):
            result = original(db, quote_id, *args, **kwargs)
            model = service.InternalQuoteAlternative
            db.query(model).filter_by(quote_id=quote_id).update({model.archived: True})
            return result

        monkeypatch.setattr(service, "get_quote_summary", concurrent_archive)
        assert client.get(f"{ROOT}/{selected[0]['id']}/series-overview").status_code == 409
