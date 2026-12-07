import importlib

from test_internal_quote_api import create_payload, login, make_client
from test_internal_quote_alternatives import fill, fork


def sales(quote):
    return next(row for row in quote["sections"] if row["department"] == "sales")


def header(section):
    return section["payload"]["customer_quote_fields"]["caixing"]


def test_caixing_creation_and_editable_header_across_products_and_versions(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "caixing-header", "admin", "*", "*")
        service = importlib.import_module("app.services.internal_quote")
        monkeypatch.setattr(service, "business_today", lambda: "2026-12-07")
        payload = {**create_payload(), "customer": "彩星", "quote_no": "000721-A", "workflow_mode": "direct_output",
                   "quote_type": "series", "products": [{"product_name": "布偶", "qty": 100},
                                                        {"product_name": "布偶和帽子", "qty": 100}]}
        root = "/api/internal-quotes"
        created = client.post(root, json=payload)
        assert created.status_code == 201, created.text
        url = f"{root}/{created.json()['id']}"
        batch = client.get(url + "/batch-products").json()
        for i, product in enumerate(batch):
            quote = client.get(f"{root}/{product['quote_id']}").json()
            assert header(sales(quote)) == {
                "product_type": "plastic", "item_number": "000721-A",
                "item_name": payload["products"][i]["product_name"], "quote_date": "2026-12-07",
            }
        assert quote["quote_no"].endswith("-P02")

        quote = fill(client, created.json())
        section = sales(quote)
        edited = {"item_number": "00123B", "item_name": "Teddy Bear", "quote_date": "2026-12-01", "product_type": "plush"}
        result = client.put(url + "/sections/sales", json={"revision": section["revision"],
            "payload": {**section["payload"], "customer_quote_fields": {"caixing": edited}}})
        assert result.status_code == 200, result.text
        monkeypatch.setattr(service, "business_today", lambda: "2026-12-08")
        quote = client.get(url).json()
        assert header(sales(quote)) == edited
        assert header(sales(fork(client, quote))) == edited

        cloned = client.post(url + "/clone", json={"quote_no": "000722", "version_label": "V2",
            "business_owner_id": quote["business_owner_id"], "business_owner_name": quote["business_owner_name"],
            "target_date": "", "remark": ""})
        assert cloned.status_code == 201, cloned.text
        assert header(sales(cloned.json())) == {**edited, "item_number": "000722", "item_name": "布偶", "quote_date": "2026-12-08"}
        assert header(sales(client.get(url).json())) == edited
