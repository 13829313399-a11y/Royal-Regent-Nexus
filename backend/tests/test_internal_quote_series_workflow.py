"""Series workflows on the temporary API database."""
from copy import deepcopy
from importlib import import_module
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from test_internal_quote_api import create_payload, login, logout, make_client
from test_internal_quote_alternatives import fill, freeze_versions, fork
from test_internal_quote_document_clone import clone_body
from test_internal_quote_series_export import request_body

ROOT = "/api/internal-quotes"


def product(client, key):
    return client.get(f"{ROOT}/{key}").json()


def sales(quote):
    return next(s for s in quote["sections"] if s["department"] == "sales")


def save_freight(client, quote, amount):
    section = sales(quote)
    saved = client.put(f"{ROOT}/{quote['id']}/sections/sales", json={
        "revision": section["revision"], "payload": {**section["payload"],
        "indonesia_freight_hkd": amount, "indonesia_freight_confirmed": True}})
    assert saved.status_code == 200, saved.text
    return product(client, quote["id"])


def pair(client, jp=False, extra=False, quote_type="series"):
    fields = ["engineering", "assembly", "sales"]
    payload = create_payload(suffix="REGIONAL", participating_sections=fields)
    payload.update(workflow_mode="direct_output", quote_type=quote_type, products=[
        {"product_name": "小熊", "qty": 3000, "region_code": "mainland", "participating_sections": fields},
        {"product_name": "小熊", "qty": 18000, "region_code": "indonesia", "target_customer_price": "USD 1,200.00",
         "participating_sections": fields + (["painting"] if extra else [])},
    ])
    if quote_type == "multi_region":
        for item in payload["products"]:
            item.pop("participating_sections")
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
        ready[1] = save_freight(client, ready[1], 0)
        result = client.post(base + "/series-export", json=request_body(ready))
        assert result.status_code == 200, result.text[:240]
        book = load_workbook(BytesIO(result.content))
        try:
            assert book.sheetnames[:2] == ["小熊-国内", "小熊-印尼"]
            for sheet, region in zip(book.worksheets, ("国内价", "印尼价")):
                assert region in sheet["A7"].value and "原方案" in sheet["A7"].value
                assert "输出日期" in sheet["A7"].value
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
        fresh[1] = save_freight(client, fresh[1], 0)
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
        # Attachment replacement requires a saved, valid source department.
        a = fill(client, a)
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


@pytest.mark.parametrize("jp", [False, True])
def test_clone_keeps_targets_and_requires_region_for_extra_products(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "regional-clone", "admin", "*", "*")
        a, b = pair(client, jp)
        endpoint = f"{ROOT}/{a['id']}/clone-document"
        body = clone_body([a, b])
        body["target_customer_price"] = a["target_customer_price"]
        extra = dict(product_name="新增款", qty=3000, pricing_components=["主体", "配件"] if jp else [])
        body["products"].append(extra)
        assert client.post(endpoint, json=body).status_code == 422
        extra["region_code"] = "indonesia"
        result = client.post(endpoint, json=body)
        assert result.status_code == 201, result.text
        rows = client.get(f"{ROOT}/{result.json()['id']}/batch-products").json()
        copies = [product(client, row["quote_id"]) for row in rows]
        assert [q["target_customer_price"] for q in copies] == [
            a["target_customer_price"], b["target_customer_price"], a["target_customer_price"]]
        assert [q["region_code"] for q in copies] == ["mainland", "indonesia", "indonesia"]
        added = fill(client, copies[2])
        denied = client.post(f"{ROOT}/{added['id']}/direct-issue", json={"revision": added["header_revision"]})
        assert denied.status_code == 409 and "印尼运费" in denied.text
        body["quote_no"] = "OVERRIDE"
        for row in body["products"]:
            row["target_customer_price"] = "USD 0.65"
        changed = client.post(endpoint, json=body)
        assert changed.status_code == 201, changed.text
        assert all(row["target_text"] == "USD 0.65" for row in client.get(
            f"{ROOT}/{changed.json()['id']}/series-overview").json())
        assert product(client, b["id"])["target_customer_price"] == b["target_customer_price"]


@pytest.mark.parametrize("jp", [False, True])
def test_unknown_freight_requires_output_confirmation_and_cannot_freeze(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "freight-gate", "admin", "*", "*")
        a, b = [fill(client, row) for row in pair(client, jp)]
        base = f"{ROOT}/{a['id']}"
        options = client.get(base + "/freeze-options").json()["products"]
        assert options[1]["options"][0]["pending_freight"]
        freeze = dict(frozen=True, reason="确认报价", products=[
            dict(quote_id=q["id"], revision=q["header_revision"], family_revision=row["family_revision"],
                 confirm_zero_freight=True) for q, row in zip([a, b], options)])
        denied = client.post(base + "/freeze", json=freeze)
        assert denied.status_code == 409 and "印尼运费" in denied.text
        denied = client.post(base + "/series-export", json=request_body([a, b]))
        assert denied.status_code == 409 and "印尼运费" in denied.text
        assert product(client, a["id"])["header_revision"] == a["header_revision"]
        issue = f"{ROOT}/{b['id']}/direct-issue"
        assert client.post(issue, json={"revision": b["header_revision"]}).status_code == 409
        confirmed = client.post(issue, json={"revision": b["header_revision"], "confirm_zero_freight": True})
        assert confirmed.status_code == 200, confirmed.text
        b = product(client, b["id"])
        assert b["final_submission_manifest"]["confirmed_zero_freight_at_output"] is True
        assert client.get(base + "/freeze-options").json()["products"][1]["options"][0]["pending_freight"]
        b = save_freight(client, b, 0)
        assert all(q["final_release_status"] == "issued" for q in freeze_versions(client, [a, b]))


@pytest.mark.parametrize("jp", [False, True])
def test_region_locked_for_alternative_and_same_selection_for_freeze(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "region-versions", "admin", "*", "*")
        a, b = [fill(client, row) for row in pair(client, jp, quote_type="multi_region")]
        b = save_freight(client, b, 0)
        alt = save_freight(client, fork(client, b), 5)
        assert alt["quote_type"] == "multi_region"
        base = f"{ROOT}/{a['id']}"
        for q in [b, alt]:
            denied = client.patch(f"{ROOT}/{q['id']}", json={"revision": q["header_revision"], "region_code": "mainland"})
            assert denied.status_code == 409
        for anchor, second in [(a, b), (alt, alt)]:
            ids = [a["id"], second["id"]]
            rows = client.get(f"{ROOT}/{anchor['id']}/series-overview").json()
            assert [r["quote_id"] for r in rows] == ids
            options = client.get(base + "/freeze-options", params={"working_quote_id": anchor["id"]}).json()
            assert [r["current_quote_id"] for r in options["products"]] == ids
            preview = client.get(f"{ROOT}/{second['id']}/series-overview?only_current=true").json()
            assert preview == [rows[1]]
        # Simulate a legacy alternative that lost its region before this fix.
        with import_module("app.db").SessionLocal() as db:
            legacy = db.get(import_module("app.models.internal_quote").InternalQuote, alt["id"])
            legacy.quote_type, legacy.region_code = "single", "mainland"
            db.commit()
        assert product(client, alt["id"])["quote_type"] == "multi_region"
        products = client.get(f"{ROOT}/{alt['id']}/batch-products").json()
        assert products[1]["quote_id"] == alt["id"] and products[1]["output_state"] == "pending"
        family = client.get(f"{ROOT}/{alt['id']}/alternatives").json()
        rejected = client.post(f"{ROOT}/{alt['id']}/alternatives", json={
            "revision": alt["header_revision"], "family_revision": family["revision"],
            "kind": "version", "change_note": "不能继承旧版错误地区"})
        assert rejected.status_code == 409 and "地区" in rejected.text
        denied = client.post(base + "/series-export", json=request_body([a, alt]))
        assert denied.status_code == 409 and "地区" in denied.text
        denied = client.post(base + "/clone-document", json=clone_body([a, alt]))
        assert denied.status_code == 409 and "地区" in denied.text
        options = client.get(base + "/freeze-options").json()["products"]
        denied = client.post(base + "/freeze", json={"frozen": True, "reason": "双地区", "products": [
            dict(quote_id=q["id"], revision=q["header_revision"], family_revision=row["family_revision"])
            for q, row in zip([a, alt], options)]})
        assert denied.status_code == 409 and "地区" in denied.text
        assert client.post(base + "/series-export", json=request_body([a, b])).status_code == 200


def test_series_customer_requires_fresh_whole_document_and_rolls_back(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "series-owner", "admin", "*", "*")
        a, b = [fill(client, row) for row in pair(client)]
        url = ROOT + "/" + a["id"]
        a = product(client, a["id"])
        body = dict(revision=a["header_revision"], customer="新客户", remark="只改本款")
        assert client.patch(url, json=body).status_code == 409
        body["series_customer_revision"] = a["series_customer_revision"]
        alt = fork(client, b)
        assert client.patch(url, json=body).status_code == 409
        a = product(client, a["id"])
        body.update(series_customer_revision=a["series_customer_revision"], revision=a["header_revision"])
        service = import_module("app.services.internal_quote")
        apply = service._apply_header_edit

        def fail_on_sibling(db, row, *args):
            if row.id == b["id"]:
                raise service.HTTPException(409, "无法重算")
            return apply(db, row, *args)

        with monkeypatch.context() as isolated:
            isolated.setattr(service, "_apply_header_edit", fail_on_sibling)
            error = client.patch(url, json=body)
            assert error.status_code == 409 and "无法重算" in error.text
        assert product(client, a["id"])["header_revision"] == a["header_revision"]
        changed = client.patch(url, json=body)
        assert changed.status_code == 200, changed.text
        for old in (a, b, alt):
            new = product(client, old["id"])
            assert new["customer"] == "新客户"
            assert new["remark"] == ("只改本款" if old == a else old["remark"])
            assert new["target_customer_price"] == old["target_customer_price"]
            assert sales(new)["revision"] > sales(old)["revision"]


@pytest.mark.parametrize("jp", [False, True])
def test_copy_preserves_additional_tax_unless_explicitly_selected(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "series-tax", "admin", "*", "*")
        a, b = [fill(client, row) for row in pair(client, jp)]
        batch = f"{ROOT}/{a['id']}/batch-products"
        endpoint = f"{batch}/{b['id']}/copy-baseline"
        saved = client.put(f"{ROOT}/{b['id']}/sections/sales", json={
            "revision": sales(b)["revision"], "payload": {**sales(b)["payload"], "additional_tax_hkd": 1.57}})
        assert saved.status_code == 200, saved.text
        assert [r["additional_tax_hkd"] for r in client.get(batch).json()] == ["0.0000", "1.5700"]
        body = dict(revision=product(client, b["id"])["header_revision"], baseline_revision=a["header_revision"])
        assert client.post(endpoint, json={**body, "copy_sales": False, "copy_additional_tax": True}).status_code == 400
        assert client.post(endpoint, json={"revision": body["revision"], "copy_additional_tax": True}).status_code == 409
        copied = client.post(endpoint, json=body)
        assert copied.status_code == 200, copied.text
        assert sales(copied.json())["payload"]["additional_tax_hkd"] == 1.57
        override = client.post(endpoint, json={**body, "revision": copied.json()["header_revision"],
                                               "copy_additional_tax": True})
        assert override.status_code == 200, override.text
        assert client.get(batch).json()[1]["additional_tax_hkd"] == "0.0000"
        logout(client)
        auth = import_module("app.models.auth")
        with import_module("app.db").SessionLocal() as db:
            permission = db.query(auth.AuthPermission).filter_by(code="internal_quote:summary_read").one()
            db.query(auth.AuthRolePermission).filter_by(role_id="sales_customer_owner", permission_id=permission.id).delete()
            db.commit()
        login(client, "tax-hidden", "sales_customer_owner", "sales-business", b["factory_id"])
        assert all(r["additional_tax_hkd"] is None for r in client.get(batch).json())
        denied = client.post(endpoint, json={**body, "revision": override.json()["header_revision"],
                                             "copy_additional_tax": True})
        assert denied.status_code == 403


@pytest.mark.parametrize("jp", [False, True])
def test_batch_output_states_and_same_day_regional_workbooks(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "series-output", "admin", "*", "*")
        a, b = pair(client, jp, quote_type="multi_region")

        def states():
            return [r["output_state"] for r in client.get(f"{ROOT}/{a['id']}/batch-products").json()]

        assert states() == ["pending", "pending"]
        a, b = fill(client, a), fill(client, b)
        assert states() == ["ready", "pending"]
        b = save_freight(client, b, 0)
        assert states() == ["ready", "ready"]
        downloads = {}
        for q, label in [(a, "国内价"), (b, "印尼价")]:
            base = f"{ROOT}/{q['id']}"
            result = client.post(base + "/direct-issue", json={"revision": q["header_revision"]})
            assert result.status_code == 200, result.text
            record = result.json()
            assert label in record["file_name"] and "_R1_" in record["file_name"]
            url = f"{base}/exports/{record['id']}/download"
            downloads[url] = client.get(url).content
            book = load_workbook(BytesIO(downloads[url]), read_only=True)
            try:
                assert label in book.worksheets[0]["A7"].value
            finally:
                book.close()
        assert states() == ["output", "output"]
        freeze_versions(client, [product(client, q["id"]) for q in (a, b)])
        assert states() == ["frozen", "frozen"]
        for url, data in downloads.items():
            assert client.get(url).content == data


def test_series_mixed_customer_repair_and_justplay_guard(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "series-repair", "admin", "*", "*")
        a, b = pair(client)
        base = f"{ROOT}/{a['id']}"
        with import_module("app.db").SessionLocal() as db:
            db.get(import_module("app.models.internal_quote").InternalQuote, b["id"]).customer = "旧客户"
            db.commit()
        a = product(client, a["id"])
        assert a["series_customer_mismatch"]
        assert all("客户不一致" in row["working_version_warning"] for row in client.get(base + "/batch-products").json())
        result = client.patch(base, json=dict(customer=a["customer"], revision=a["header_revision"],
                                              series_customer_revision=a["series_customer_revision"]))
        assert result.status_code == 200, result.text
        assert not result.json()["series_customer_mismatch"]
        assert product(client, b["id"])["customer"] == a["customer"]
        first, second = pair(client, jp=True)
        denied = client.patch(f"{ROOT}/{first['id']}", json=dict(customer="普通客", revision=first["header_revision"],
                              series_customer_revision=first["series_customer_revision"]))
        assert denied.status_code == 409 and "JustPlay" in denied.text
        assert product(client, second["id"])["customer"] == "JustPlay"
