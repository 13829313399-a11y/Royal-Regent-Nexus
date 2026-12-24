"""Real API, sales and engineering users and saved Excel files for each direct-output sales journey."""
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.services.internal_quote_workbook_view import WorkbookValues
import test_internal_quote_api as api
from test_internal_quote_alternatives import department_inputs
from test_internal_quote_business_rules import current, draft, ok
from test_internal_quote_document_clone import clone_body
from test_internal_quote_manual_freeze import edit_sales, freeze, issue
from test_internal_quote_series_workflow import ROOT, product, request_body, sales

CN, ID = "mainland", "indonesia"
# Independent regression baselines for department_inputs(), MOQ 5000, markup 1.20,
# HKD/USD 7.8 and HKD 2 per piece in Indonesia. Never derive these from the API.
PRICES = {
    ("ordinary", CN): ("2.8423", "3.5162", "0.4508"),
    ("ordinary", ID): ("4.8423", "5.9905", "0.7680"),
    ("justplay", CN): ("2.5740", "3.1843", "0.4082"),
    ("justplay", ID): ("4.5740", "5.6586", "0.7255"),
}


def endpoint(quote):
    return f"{ROOT}/{quote['id']}"


def sales_login(client, factory):
    api.login(client, "matrix-sales", "sales_customer_owner", "sales-business", factory)


def create_order(client, customer, kind, regions):
    data = api.create_payload(suffix="JOURNEY", participating_sections=["engineering", "assembly", "sales"])
    if customer == "justplay":
        data.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                    customer="JustPlay", pricing_components=["主体", "配件"])
    names = ["小熊", "小熊" if kind == "multi_region" else "小兔"]
    data.update(workflow_mode="direct_output", quote_type=kind, target_customer_price="USD 0.50",
                products=[dict(product_name=names[i], qty=5000, region_code=region)
                          for i, region in enumerate(regions)])
    sales_login(client, data["factory_id"])
    result = ok(client.post(ROOT, json=data))
    rows = [product(client, key) for key in result["created_product_ids"]]
    assert tuple(q["region_code"] for q in rows) == regions
    assert all(q["quote_type"] == kind and q["customer"] == data["customer"] for q in rows)
    return rows


def hand_off(client, rows):
    factory = rows[0]["factory_id"]
    inputs = department_inputs()
    api.logout(client)
    api.login(client, "matrix-engineer", "engineer", "engineering", factory)
    for code in ("engineering", "assembly"):
        for q in rows:
            url = endpoint(q)
            section = next(s for s in current(client, q)["sections"] if s["department"] == code)
            result = ok(client.put(url + "/sections/" + code, json={
                "revision": section["revision"], "payload": inputs[code],
            }))
            assert result["calculation_status"] == "valid"
    latest = current(client, rows[0])
    assert client.post(endpoint(latest) + "/direct-issue", json={"revision": latest["header_revision"]}).status_code == 403
    api.logout(client)
    sales_login(client, factory)


def price_and_save(client, q, customer):
    q = current(client, q)
    url = endpoint(q)
    data = department_inputs()["sales"]
    if customer == "justplay":
        data.update(pricing_mode="component", pricing_components=sales(q)["payload"]["pricing_components"],
                    color_box_size_in={"length": 6, "width": 4, "height": 3})
    if q["region_code"] == ID:
        pending = ok(client.post(url + "/cost-preview", json={"drafts": [draft(sales(q), **data)]}))
        assert not pending["pricing_complete"] and pending["authoritative_factory_quote_hkd"] is None
        data.update(indonesia_freight_hkd=2, indonesia_freight_confirmed=True)
    line = draft(sales(q), **data)
    preview = ok(client.post(url + "/cost-preview", json={"drafts": [line]}))
    assert preview["pricing_complete"]
    assert current(client, q)["sections"] == q["sections"]
    saved = ok(client.put(url + "/sections/save-all", json={"sections": [line]}))["quote"]
    loaded = current(client, q)
    assert loaded["readiness"]["state"] == "ready"
    assert sales(saved) == sales(loaded)
    expected = PRICES[customer, q["region_code"]][1]
    assert preview["authoritative_factory_quote_hkd"] == expected
    assert ok(client.get(url + "/summary"))["authoritative_factory_quote_hkd"] == expected
    assert ok(client.get(url + "/output-layout?compact=true"))["quote_price_hkd"] == expected
    assert client.post(url + "/direct-issue", json={"revision": q["header_revision"]}).status_code == 409
    assert ok(client.get(url + "/exports")) == []
    return loaded


def copy_and_remove(client, rows):
    url = endpoint(rows[0])
    cloned = ok(client.post(url + "/clone-document", json=clone_body(rows)))
    members = ok(client.get(endpoint(cloned) + "/batch-products"))
    copies = [product(client, item["quote_id"]) for item in members]
    for src, dest in zip(rows, copies, strict=True):
        assert src["id"] != dest["id"] and src["reference_snapshot_id"] != dest["reference_snapshot_id"]
        for field in ("product_name", "customer", "qty", "quote_type", "region_code", "target_customer_price"):
            assert src[field] == dest[field]
    original = current(client, rows[0])
    result = client.delete(url, params={"revision": original["header_revision"],
                                        "batch_revision": original["delete_batch_revision"]})
    assert result.status_code == 204, result.text
    for q in rows:
        assert client.get(endpoint(q)).status_code == 404
    for q in copies:
        assert current(client, q)["sections"] == q["sections"]
    return copies


def check_export_prices(book, sheet, position, customer, region, combined):
    # Read formulas from the downloaded file. The component layout retains
    # the original HKD price on its private worksheet even in a series export.
    values = WorkbookValues(book)
    _, expected_hkd, expected_usd = PRICES[customer, region]
    price_sheet = sheet
    if customer == "justplay":
        prefix = f"{position}-" if combined else ""
        price_sheet = book[prefix + "_报价明细计算"]
        total, = [row[3] for row in sheet if row[2].value == "产品价（含运费）（USD）："]
        assert total.number_format == "0.00" and total.data_type == "f"
        amount = Decimal(str(values.cell(sheet.title, total.coordinate)))
        cents = Decimal("0.01")
        assert amount.quantize(cents, ROUND_HALF_UP) == Decimal(expected_usd).quantize(cents, ROUND_HALF_UP)
    price, = [row[3] for row in price_sheet if row[1].value in ("报价（MOQ5K）", "报价合计")]
    assert price.data_type == "f"
    hkd = Decimal(str(values.cell(price_sheet.title, price.coordinate)))
    assert hkd.quantize(Decimal("0.0001"), ROUND_HALF_UP) == Decimal(expected_hkd)


def verify_book(content, rows, customer):
    book = load_workbook(BytesIO(content))
    try:
        for position, (sheet, q) in enumerate(zip(book.worksheets[:len(rows)], rows, strict=True), 1):
            check_export_prices(book, sheet, position, customer, q["region_code"], len(rows) > 1)
            title = sheet["A7"].value
            assert q["product_name"] in title
            assert ("印尼价" if q["region_code"] == ID else "国内价") in title
            if len(rows) > 1:
                assert "输出日期" in title and q["version_label"] in title and "原方案" in title
            freight = [r for r in sheet.iter_rows(values_only=True) if "印尼运费" in r]
            if q["region_code"] == ID:
                assert len(freight) == 1 and 2 in freight[0]
            else:
                assert not freight
        assert not any("#REF!" in str(c.value) for sheet in book for row in sheet for c in row)
    finally:
        book.close()


def export_and_freeze(client, rows, customer):
    url = endpoint(rows[0])
    overview = ok(client.get(url + "/series-overview"))
    for q, row in zip(rows, overview, strict=True):
        assert row["quote_id"] == q["id"] and not row["blockers"]
        assert (row["cost_hkd"], row["quote_hkd"], row["quote_usd"]) == PRICES[customer, q["region_code"]]
        assert Decimal(row["difference_usd"]) == Decimal(row["quote_usd"]) - Decimal("0.50")
        assert [p["kind"] for p in row["parts"]] == (["main", "accessory", "packaging"] if customer == "justplay" else [])
    if len(rows) > 1:
        for _ in range(2):
            response = client.post(url + "/series-export", json=request_body(rows))
            assert response.status_code == 200, response.text[:300]
            verify_book(response.content, rows, customer)
    else:
        assert issue(client, rows[0])["id"] == issue(client, rows[0])["id"]
    downloads = {}
    for q in rows:
        record, = ok(client.get(endpoint(q) + "/exports"))
        assert record["reference_snapshot_id"] == q["reference_snapshot_id"]
        path = endpoint(q) + "/exports/" + record["id"] + "/download"
        content = client.get(path).content
        assert sha256(content).hexdigest() == record["sha256"]
        verify_book(content, [q], customer)
        downloads[path] = content
    frozen = freeze(client, rows)
    assert {q["id"] for q in frozen if q["status"] == "exported"} == {q["id"] for q in rows}
    assert edit_sales(client, rows[-1], 9).status_code == 409
    for path, content in downloads.items():
        assert client.get(path).content == content


@pytest.mark.parametrize("customer", ["ordinary", "justplay"])
@pytest.mark.parametrize(("kind", "regions"), [
    pytest.param("single", (CN,), id="single-cn"),
    pytest.param("single", (ID,), id="single-id"),
    pytest.param("series", (CN, CN), id="series-cn"),
    pytest.param("series", (ID, ID), id="series-id"),
    pytest.param("series", (CN, ID), id="series-mixed"),
    pytest.param("multi_region", (CN, ID), id="same-item-both"),
])
def test_sales_journey(monkeypatch, tmp_path, customer, kind, regions):
    monkeypatch.setattr(api, "TEST_TMP_DIR", tmp_path)
    with api.make_client(monkeypatch) as client:
        rows = create_order(client, customer, kind, regions)
        hand_off(client, rows)
        saved = [price_and_save(client, q, customer) for q in rows]
        copies = copy_and_remove(client, saved)
        export_and_freeze(client, copies, customer)
