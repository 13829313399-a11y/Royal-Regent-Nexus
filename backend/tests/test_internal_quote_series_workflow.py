"""Series workflows on the temporary API database."""
from copy import deepcopy
from importlib import import_module
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from test_internal_quote_api import create_payload, login, logout, make_client
from test_internal_quote_alternatives import fill, freeze_versions
from test_internal_quote_series_export import request_body

ROOT = "/api/internal-quotes"


def product(client, key):
    return client.get(f"{ROOT}/{key}").json()


def sales(quote):
    return next(s for s in quote["sections"] if s["department"] == "sales")


def pair(client, jp=False, extra=False):
    fields = ["engineering", "assembly", "sales"]
    payload = create_payload(suffix="REGIONAL", participating_sections=fields)
    payload.update(workflow_mode="direct_output", quote_type="series", products=[
        {"product_name": "小熊", "qty": 3000, "region_code": "mainland", "participating_sections": fields},
        {"product_name": "小熊", "qty": 18000, "region_code": "indonesia", "target_customer_price": "USD 1,200.00",
         "participating_sections": fields + (["painting"] if extra else [])},
    ])
    if jp:
        payload.update(factory_id="huakang-b", workshop_code="huakang-b-workshop",
                       workshop_name="华康B", customer="JustPlay", pricing_components=["主体", "配件"])
    result = client.post(ROOT, json=payload)
    assert result.status_code == 201, result.text
    return [product(client, key) for key in result.json()["created_product_ids"]]


def test_region_validation_and_independent_target_export(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "regions", "admin", "*", "*")
        data = create_payload(suffix="BAD-REGION")
        data.update(workflow_mode="direct_output", quote_type="multi_region")
        for codes in [("", ""), ("indonesia", "indonesia"), ("mainland", "")]:
            data["products"] = [{"product_name": "熊", "qty": 1000, "region_code": code} for code in codes]
            assert client.post(ROOT, json=data).status_code == 422
        data["products"][1].update(product_name="产品名—印尼价", region_code="indonesia")
        assert client.post(ROOT, json=data).status_code == 422
        a, b = pair(client)
        assert a["target_customer_price"] == "USD 3.50" and b["target_customer_price"] == "USD 1,200.00"
        base = ROOT + "/" + a["id"]
        assert "region_code" in client.get(base + "/batch-products").json()[1]["different_header_fields"]
        ready = [fill(client, row) for row in (a, b)]
        result = client.post(base + "/series-export", json=request_body(ready))
        assert result.status_code == 200, result.text[:240]
        book = load_workbook(BytesIO(result.content))
        try:
            assert book.sheetnames[:2] == ["小熊-国内", "小熊-印尼"]
        finally:
            book.close()


@pytest.mark.parametrize("jp", [False, True])
def test_copy_preserves_target_and_header_edits_recalculate_only_when_needed(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "series-copy", "admin", "*", "*")
        a, b = pair(client, jp, extra=True)
        a = fill(client, a)
        endpoint = f"{ROOT}/{a['id']}/batch-products/{b['id']}/copy-baseline"
        url = ROOT + "/" + b["id"]
        paint = client.put(url + "/sections/painting", json={"revision": 1, "payload": {
            "quote_mode": "quick", "quick_quote": {"spray_labor_hkd": 2, "paint_hkd": 3}}})
        assert paint.status_code == 200
        rev = product(client, b["id"])["header_revision"]
        assert client.post(endpoint, json={"revision": rev, "baseline_revision": 1}).status_code == 409
        copied = client.post(endpoint, json={"revision": rev})
        assert copied.status_code == 200, copied.text
        row = copied.json()
        assert row["qty"] == 18000 and row["target_customer_price"] == "USD 1,200.00"
        painting = next(s for s in row["sections"] if s["department"] == "painting")
        assert painting["is_required"] and painting["payload"] == paint.json()["payload"]
        assert sales(row)["payload"]["packaging_materials"]
        edit = client.patch(url, json={"revision": row["header_revision"], "remark": "备注", "target_customer_price": "USD 12"})
        assert edit.status_code == 200, edit.text
        assert sales(edit.json())["revision"] == sales(row)["revision"]
        assert client.patch(url, json={"revision": row["header_revision"], "remark": "过期"}).status_code == 409
        changed = client.patch(url, json={"revision": edit.json()["header_revision"], "qty": 20000, "region_code": "mainland"})
        assert changed.status_code == 200, changed.text
        assert sales(changed.json())["revision"] == sales(row)["revision"] + 1
        assert changed.json()["final_release_status"] != "rejected"
        qty_only = client.post(endpoint, json={"revision": changed.json()["header_revision"], "copy_quantity": True})
        assert qty_only.status_code == 200, qty_only.text
        retained = next(s for s in qty_only.json()["sections"] if s["department"] == "painting")
        assert retained["payload"] == painting["payload"] and retained["revision"] == painting["revision"] + 2
        custom = client.post(endpoint, json={"revision": qty_only.json()["header_revision"], "copy_quantity": True,
                                            "copy_departments": True, "copy_target_price": True})
        assert custom.status_code == 200, custom.text
        assert custom.json()["qty"] == 3000 and custom.json()["target_customer_price"] == "USD 3.50"
        assert not next(s for s in custom.json()["sections"] if s["department"] == "painting")["is_required"]


@pytest.mark.parametrize("jp", [False, True])
def test_batch_pricing_atomic_selection_permissions_and_fx(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "price-manager", "admin", "*", "*")
        rows = [fill(client, row) for row in pair(client, jp)]
        url = f"{ROOT}/{rows[0]['id']}/batch-pricing"
        data = {"targets": request_body(rows)["products"], "markup": 1.35, "misc_ratio": .04,
                "qty_per_carton": 24, "fx": {"rmb_hkd": "0.86", "hkd_usd": "7.75"}}
        if jp:
            data["packaging_markup"] = 1.18
        original = sales(rows[0])
        single = f"{ROOT}/{rows[0]['id']}/sections/sales"
        for invalid in (116, 1.167):
            edited = deepcopy(original["payload"])
            if jp:
                edited["pricing_components"][0]["markup_x"] = invalid
            else:
                edited["shipping"]["markup_tiers"][0]["markup_x"] = invalid
            rejected = client.put(single, json={"revision": original["revision"], "payload": edited})
            assert rejected.status_code == 400 and "倍率" in rejected.text
        assert sales(product(client, rows[0]["id"]))["revision"] == original["revision"]
        assert client.put(url, json={**data, "markup": 116}).status_code == 422
        assert client.put(url, json={**data, "markup": 1.167}).status_code == 422
        stale = [{**target} for target in data["targets"]]
        stale[1]["revision"] -= 1
        assert client.put(url, json={**data, "targets": stale}).status_code == 409
        assert product(client, rows[0]["id"])["header_revision"] == rows[0]["header_revision"]
        service = import_module("app.services.internal_quote")
        save = service._save_section_in_transaction

        def fail_last(db, quote, *args):
            if quote.id == rows[1]["id"]:
                raise service.HTTPException(409, "模拟第二款保存失败")
            return save(db, quote, *args)

        with monkeypatch.context() as isolated:
            isolated.setattr(service, "_save_section_in_transaction", fail_last)
            aborted = client.put(url, json=data)
            assert aborted.status_code == 409 and "第二款保存失败" in aborted.text
        before = product(client, rows[0]["id"])
        assert before["header_revision"] == rows[0]["header_revision"]
        assert before["reference_snapshot_id"] == rows[0]["reference_snapshot_id"]
        assert sales(before)["payload"] == sales(rows[0])["payload"]
        applied = client.put(url, json=data)
        assert applied.status_code == 200, applied.text
        assert client.put(url, json=data).status_code == 409
        for row in rows:
            current = product(client, row["id"])
            payload = sales(current)["payload"]
            assert payload["cartons"][0]["qty_per_carton"] == 24
            assert payload["shipping"]["markup_tiers"][0]["markup_x"] == 1.35
            assert payload["shipping"]["misc_ratio"] == .04
            assert current["reference_snapshot_id"] != row["reference_snapshot_id"]
            if jp:
                assert payload["pricing_components"][0]["markup_x"] == 1.35
                assert payload["shipping"]["packaging_markup_x"] == 1.18
            assert current["target_customer_price"] == row["target_customer_price"]
        fresh = [product(client, row["id"]) for row in rows]
        freeze_versions(client, fresh)
        updated = [product(client, row["id"]) for row in rows]
        frozen = {**data, "targets": request_body(updated)["products"]}
        assert client.put(url, json=frozen).status_code == 409
        assert client.patch(ROOT + "/" + updated[0]["id"], json={
            "revision": updated[0]["header_revision"], "remark": "冻结禁止修改"}).status_code == 409
        logout(client)
        login(client, "wrong-factory", "sales_customer_owner", "sales-business", "huakang-d")
        assert client.put(url, json=data).status_code == 403


def test_partial_copy_permissions_rollback_and_legacy_tier_shape(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "copy-check", "admin", "*", "*")
        a, b = [fill(client, row) for row in pair(client)]
        service = import_module("app.services.internal_quote")
        patch = service.InternalQuoteBatchPricingRequest(targets=request_body([a])["products"], markup="1.16")
        quote = SimpleNamespace(product_name="旧款", qty=5000)
        section = SimpleNamespace(filled_at="saved", payload_json='{"shipping":{"markup_tiers":null}}')
        result = service._batch_sales_payload(quote, section, patch)
        assert result["shipping"]["markup_tiers"][1]["markup_x"] == 1.16
        section.payload_json = '{"shipping":{"markup_tiers":[null]}}'
        with pytest.raises(service.HTTPException) as invalid:
            service._batch_sales_payload(quote, section, patch)
        assert invalid.value.status_code == 409

        endpoint = f"{ROOT}/{a['id']}/batch-products/{b['id']}/copy-baseline"
        options = {"revision": b["header_revision"], "baseline_revision": a["header_revision"]}
        assert client.post(endpoint, json={**options, "baseline_quote_id": b["id"]}).status_code == 409

        def fail(*args):
            raise service.CalculationInputError("测试纸材不匹配")

        with monkeypatch.context() as isolated:
            isolated.setattr(service, "_calculate_and_apply", fail)
            failed = client.post(endpoint, json={**options, "copy_costs": False, "copy_engineering_assembly": False})
            assert failed.status_code == 409 and "纸材不匹配" in failed.text
        assert product(client, b["id"])["header_revision"] == b["header_revision"]
        copied = client.post(endpoint, json={**options, "copy_sales": False})
        assert copied.status_code == 200, copied.text
        assert sales(copied.json())["revision"] == sales(b)["revision"]
        assert sales(copied.json())["payload"] == sales(b)["payload"]
        logout(client)
        login(client, "copy-engineer", "engineer", "engineering")
        options["revision"] = copied.json()["header_revision"]
        for field in ("copy_quantity", "copy_target_price"):
            assert client.post(endpoint, json={**options, field: True}).status_code == 403
        assert client.post(endpoint, json=options).status_code == 200


def test_copy_leaves_unselected_department_attachments_intact(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "copy-files", "admin", "*", "*")
        a, b = pair(client)
        model = import_module("app.models.internal_quote").InternalQuoteAttachment
        session = import_module("app.db").SessionLocal
        with session() as db:
            for row in (a, b):
                for code in ("painting", "sales"):
                    name = row["id"] + "-" + code
                    db.add(model(id=name, quote_id=row["id"], factory_id=row["factory_id"],
                                 department=code, file_name=name, content=b"fixture", sha256="a" * 64))
            db.commit()
        endpoint = f"{ROOT}/{a['id']}/batch-products/{b['id']}/copy-baseline"
        result = client.post(endpoint, json={"revision": b["header_revision"], "copy_costs": False})
        assert result.status_code == 200, result.text
        with session() as db:
            files = db.query(model).filter_by(quote_id=b["id"]).all()
            assert {x.file_name for x in files} == {b["id"] + "-painting", a["id"] + "-sales"}
