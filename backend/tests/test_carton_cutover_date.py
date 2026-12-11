"""The confirmed Dongkang opening fixes a factory date across books and currencies."""
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from carton_test_data import _customer
from test_carton_opening_preview import HEADERS, workbook as stock_workbook
from test_carton_opening_preview_api import ROW_OPTIONS, upload as upload_stock
from test_carton_opening_purchases import BASE as PURCHASE, workbook as purchase_template, upload as upload_purchase
from test_carton_supplier_payables import BASE, VENDOR, bilateral, clock
from test_carton_supplier_portal import setup_portal, supplier_login
from test_molding_sample_api import login_as, make_client


def purchase_file(template, cutoff):
    book = load_workbook(BytesIO(template))
    book.active["A2"] = cutoff
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def hkd_action(client, action, *, external=False, **fields):
    route = VENDOR if external else BASE
    account = client.get(route + "/workspace", params={"factory_id": "huaxing", "currency": "HKD"})
    assert account.status_code == 200
    current = account.json()
    return client.post(route + "/actions", json=dict(
        factory_id="huaxing", supplier_id=current["supplier_id"], currency="HKD", action=action,
        expected_revision=current["revision"], source_fingerprint=current["source_fingerprint"],
        request_id=uuid4().hex, reason="核实港币原数期初", **fields))


def hkd_opening(client, day):
    return hkd_action(client, "PROPOSE_OPENING", cutoff_date=day, amount="0", direction="PAYABLE",
                      document_no="OPEN-HKD")


def test_confirmed_opening_fixes_all_three_books_only_in_its_factory(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        assert client.get(PURCHASE + "/template", params={"factory_id": "huaxing"}).status_code == 401
        setup_portal(client)  # Leaves a real supplier-only identity signed in.
        assert client.get(PURCHASE + "/template", params={"factory_id": "huaxing"}).status_code == 403
        assert upload_purchase(client, b"unused").status_code == 403
        assert upload_purchase(client, b"unused", "a" * 64).status_code == 403
        wrong_supplier = client.get(VENDOR + "/workspace", params={"factory_id": "huaxing", "supplier_id": "other"})
        assert wrong_supplier.status_code == 404
        clock(monkeypatch)
        # HKD has supplier consent but no final internal confirmation when CNY first becomes effective.
        login_as(client, "carton_supervisor")
        proposed = hkd_opening(client, "2026-08-01")
        assert proposed.status_code == 200
        pending = proposed.json()["changed_record_id"]
        supplier_login(client)
        reviewed = hkd_action(client, "REVIEW_OPENING", external=True, target_id=pending, decision="CONFIRMED")
        assert reviewed.status_code == 200
        opened, _ = bilateral(client, "OPENING", cutoff_date="2026-07-01", direction="PAYABLE",
                              amount="0", document_no="OPEN-CNY")
        assert opened["opening"]["active"]["cutoff_date"] == "2026-07-01"

        login_as(client, "carton_supervisor")
        confirmed_late = hkd_action(client, "CONFIRM_OPENING", target_id=pending)
        assert confirmed_late.status_code == 409 and "2026-07-01" in confirmed_late.text
        for day, expected in [("2026-08-01", 409), ("2026-07-01", 200)]:
            proposed = hkd_opening(client, day)
            assert proposed.status_code == expected

        login_as(client, "admin")
        template = purchase_template(client)
        _customer(client, "DICKIE", factory="huadeng")
        july = purchase_file(template, "2026-07-01")
        august = purchase_file(template, "2026-08-01")
        rejected = upload_purchase(client, august)
        assert rejected.status_code == 409 and "2026-07-01" in rejected.json()["detail"]
        for factory, content in [("huaxing", july), ("huadeng", august)]:
            preview = upload_purchase(client, content, factory=factory)
            assert preview.status_code == 200 and not preview.json()["errors"], preview.text
            confirmed = upload_purchase(client, content, preview.json()["fingerprint"], factory)
            assert confirmed.status_code == 200 and confirmed.json()["imported_count"] == 1, confirmed.text

        _customer(client, "迪奇")
        location = client.post("/api/carton-procurement/inventory/locations", json={
            "factory_id": "huaxing", "warehouse": "A", "bin_code": "CUT-01"})
        assert location.status_code == 201
        stock = stock_workbook([["PO-CUT", "I-CUT", "A33外箱", 3, 4, 5, "CUT-01", 8, 2, "2026-06-15"]],
                               HEADERS + ["原入库时间"])
        wrong = {**ROW_OPTIONS, "cutover_date": "2026-08-01"}
        checked = upload_stock(client, stock, options=wrong)
        assert checked.status_code == 200 and any("2026-07-01" in msg for msg in checked.json()["errors"])
        refused = upload_stock(client, stock, preview=False, options=wrong, token=checked.json()["source_fingerprint"])
        assert refused.status_code in {409, 422} and "2026-07-01" in refused.text
        correct = {**ROW_OPTIONS, "cutover_date": "2026-07-01"}
        checked = upload_stock(client, stock, options=correct)
        assert checked.status_code == 200 and checked.json()["errors"] == [], checked.text
        saved = upload_stock(client, stock, options=correct, token=checked.json()["source_fingerprint"], preview=False)
        assert saved.status_code == 201 and saved.json()["imported_count"] == 1, saved.text
