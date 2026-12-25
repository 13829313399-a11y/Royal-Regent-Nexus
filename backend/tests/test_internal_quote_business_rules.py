"""Direct-output business rules across entry points, using the isolated API fixture."""
from copy import deepcopy
from importlib import import_module
from io import BytesIO

import pytest
from openpyxl import load_workbook

from test_internal_quote_api import create_payload, login, make_client
from test_internal_quote_series_workflow import (
    ROOT, fill, pair, product, request_body, sales, save_freight,
)


def ok(response):
    assert response.status_code in (200, 201), response.text[:500]
    return response.json()


def draft(row, **changes):
    return {"section_code": row["department"], "revision": row["revision"], "payload": {**row["payload"], **changes}}


def current(client, quote):
    return product(client, quote["id"])


def copy_from(client, source, target, **options):
    return client.post(f"{ROOT}/{target['id']}/batch-products/{target['id']}/copy-baseline", json={
        "revision": target["header_revision"], "baseline_quote_id": source["id"],
        "baseline_revision": source["header_revision"], **options,
    })


@pytest.mark.parametrize("jp", [False, True])
def test_unfilled_department_cannot_replace_saved_data_or_files(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "rules-copy", "admin", "*", "*")
        a, b = pair(client, jp)
        b = save_freight(client, fill(client, b), 1.77)
        sections = {s["department"]: s for s in b["sections"]}
        ok(client.put(f"{ROOT}/{a['id']}/sections/save-all", json={"sections": [
            dict(draft(sections[code]), revision=1) for code in ("engineering", "assembly")
        ]}))
        a = current(client, a)
        assert sales(a)["payload"] and not sales(a)["filled_at"]
        model = import_module("app.models.internal_quote").InternalQuoteAttachment
        session = import_module("app.db").SessionLocal
        with session() as db:
            db.add(model(id="saved-carton", quote_id=b["id"], factory_id=b["factory_id"],
                         department="sales", file_name="carton.xlsx", content=b"fixture", sha256="a" * 64))
            db.commit()
        for options in ({}, {"copy_costs": False, "copy_engineering_assembly": False}, {"copy_departments": True}):
            rejected = copy_from(client, a, b, **options)
            assert rejected.status_code == 409 and "业务部" in rejected.text
            after = current(client, b)
            assert after["sections"] == b["sections"]
            assert after["header_revision"] == b["header_revision"]
            assert after["reference_snapshot_id"] == b["reference_snapshot_id"]
        if not jp:
            saved = ok(client.put(f"{ROOT}/{a['id']}/sections/sales", json={
                "revision": sales(a)["revision"], "payload": {"additional_tax_hkd": 2},
            }))
            assert saved["calculation_status"] == "valid"
            a = current(client, a)
            rejected = copy_from(client, a, b)
            assert rejected.status_code == 409 and "无可复制内容" in rejected.text
            assert current(client, b)["sections"] == b["sections"]
        with session() as db:
            assert db.get(model, "saved-carton").content == b"fixture"
        partial = ok(copy_from(client, a, b, copy_sales=False))
        assert sales(partial) == sales(b)


@pytest.mark.parametrize("jp", [False, True])
def test_copy_reprices_against_target_and_never_moves_fx(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "rules-rates", "admin", "*", "*")
        a, b = [fill(client, q) for q in pair(client, jp)]
        b = save_freight(client, b, 1.77)
        base = ROOT + "/" + b["id"]
        ok(client.put(base + "/batch-pricing", json={
            "targets": request_body([b])["products"], "fx": {"rmb_hkd": "0.99", "hkd_usd": "7.10"},
        }))
        b = current(client, b)
        expected = ok(client.get(base + "/summary"))["authoritative_factory_quote_hkd"]
        assert expected is not None
        for options in ({}, {"copy_costs": False}):
            copied = ok(copy_from(client, a, b, **options))
            assert copied["reference_snapshot_id"] == b["reference_snapshot_id"]
            assert sales(copied)["payload"]["indonesia_freight_hkd"] == 1.77
            assert ok(client.get(base + "/summary"))["authoritative_factory_quote_hkd"] == expected
            assert ok(client.get(base + "/output-layout?compact=true"))["quote_price_hkd"] == expected
            b = copied


def test_customer_identity_is_target_owned_through_export(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "rules-customer", "admin", "*", "*")
        data = create_payload(suffix="CX-RULES", participating_sections=["engineering", "assembly", "sales"])
        data.update(customer="彩星", workflow_mode="direct_output", quote_type="series", products=[
            dict(product_name=name, qty=5000, region_code="mainland") for name in ["白熊", "蓝鲸"]])
        ids = ok(client.post(ROOT, json=data))["created_product_ids"]
        for key, name, number in zip(ids, ["BEAR", "WHALE"], ["BE-01", "WH-02"]):
            row = sales(fill(client, product(client, key)))
            fields = {"caixing": {"item_number": number, "item_name": name, "product_type": "plastic", "quote_date": "2026-12-01"}}
            ok(client.put(f"{ROOT}/{key}/sections/sales", json={
                "revision": row["revision"], "payload": {**row["payload"], "customer_quote_fields": fields},
            }))
        a, b = [product(client, key) for key in ids]
        copied = ok(copy_from(client, a, b))
        assert sales(copied)["payload"]["customer_quote_fields"] == fields
        base = ROOT + "/" + b["id"]
        issued = ok(client.post(base + "/direct-issue", json={"revision": copied["header_revision"]}))
        book = load_workbook(BytesIO(client.get(base + "/exports/" + issued["id"] + "/download").content))
        try:
            raw = "".join(r[10] for r in book["结构化数据"].iter_rows(values_only=True)
                          if r[0] == "payload" and r[1] == "sales")
            assert "WH-02" in raw and "WHALE" in raw and "BE-01" not in raw
        finally:
            book.close()


@pytest.mark.parametrize("jp", [False, True])
def test_same_freight_gate_from_preview_through_output_and_freeze(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "rules-freight", "admin", "*", "*")
        a, b = [fill(client, q) for q in pair(client, jp)]
        base = ROOT + "/" + b["id"]
        assert b["readiness"]["blockers"][0]["state"] == "freight"
        assert b["readiness"]["ready_sections"] == 2
        assert ok(client.get(base + "/summary"))["authoritative_factory_quote_hkd"] is None
        assert ok(client.get(base + "/output-layout?compact=true"))["quote_price_hkd"] is None
        assert ok(client.get(base + "/series-overview?only_current=true"))[0]["blockers"] == b["readiness"]["blockers"]
        assert client.post(base + "/direct-issue", json={"revision": b["header_revision"]}).status_code == 409
        selection = request_body([a, b])
        selection["products"][0]["confirm_zero_freight"] = True
        assert client.post(base + "/series-export", json=selection).status_code == 409
        selection["products"][1]["confirm_zero_freight"] = True
        issued = client.post(base + "/series-export", json=selection)
        assert issued.status_code == 200, issued.text[:300]
        b = current(client, b)
        assert b["readiness"]["blockers"][0]["state"] == "freight"
        assert b["final_submission_manifest"]["confirmed_zero_freight_at_output"]
        assert ok(client.get(base + "/freeze-options"))["products"][1]["options"][0]["pending_freight"]
        for amount, confirmed in ((0, False), (0, True), (2, True)):
            change = draft(sales(b), indonesia_freight_hkd=amount, indonesia_freight_confirmed=confirmed)
            preview = ok(client.post(base + "/cost-preview", json={"drafts": [change]}))
            assert preview["pricing_complete"] is confirmed
            assert current(client, b)["sections"] == b["sections"]
            saved = ok(client.put(base + "/sections/save-all", json={"sections": [change]}))
            b = current(client, b)
            assert saved["quote"]["readiness"] == b["readiness"]
            summary = ok(client.get(base + "/summary"))
            layout = ok(client.get(base + "/output-layout?compact=true"))
            assert (summary["authoritative_factory_quote_hkd"] is not None) is confirmed
            assert summary["authoritative_factory_quote_hkd"] == preview["authoritative_factory_quote_hkd"] == layout["quote_price_hkd"]
        bad = deepcopy(sales(b)["payload"])
        bad["shipping"]["markup_x"] = 1.235
        change = draft(sales(b), **bad)
        assert client.post(base + "/cost-preview", json={"drafts": [change]}).status_code == 400
        assert client.put(base + "/sections/save-all", json={"sections": [change]}).status_code == 400
        assert current(client, b)["header_revision"] == b["header_revision"]


def test_caixing_manual_tool_plan_cannot_replace_another_sku(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "rules-tool", "admin", "*", "*")
        data = create_payload(suffix="CX-TOOL", participating_sections=["molding", "assembly", "sales"])
        data.update(customer="彩星", workflow_mode="direct_output", quote_type="series", products=[
            dict(product_name=name, qty=5000, region_code="mainland") for name in ("白熊", "蓝鲸")])
        first, second = ok(client.post(ROOT, json=data))["created_product_ids"]
        row = dict(ref_no="1", process_type="IN", tool_no="T1", tooling_cost_hkd=0, description="白熊",
                   sku_no="BE-01", cavities=1, up=1, net_weight_g=40, material_code=1, material="ABS",
                   material_cost_hkd=0, material_price_hkd_lb=7.2, machine_size=14, cycle_time_seconds=30,
                   process_cost_hkd=0, machine_daily_hkd=1000)
        saved = ok(client.put(f"{ROOT}/{first}/sections/molding", json={
            "revision": 1, "payload": {"injection_lines": [], "blow_lines": [], "caixing_tool_plan_rows": [row]},
        }))
        assert saved["calculation_status"] == "valid"
        b = product(client, second)
        result = copy_from(client, product(client, first), b, copy_sales=False)
        assert result.status_code == 409 and "SKU" in result.text
        assert current(client, b)["sections"] == b["sections"]



@pytest.mark.parametrize("legacy_zero", [False, True])
def test_entering_zero_freight_on_output_table_confirms_only_on_save(monkeypatch, legacy_zero):
    with make_client(monkeypatch) as client:
        login(client, "rules-table", "admin", "*", "*")
        quote = fill(client, pair(client)[1])
        base = ROOT + "/" + quote["id"] + "/output-layout"
        if legacy_zero:
            change = draft(sales(quote), indonesia_freight_hkd=0, indonesia_freight_confirmed=False)
            ok(client.put(ROOT + "/" + quote["id"] + "/sections/save-all", json={"sections": [change]}))
            layout = ok(client.get(base + "?compact=true"))
            note_only = {"base_token": layout["base_token"], "edits": [
                {"field_id": "sales:indonesia_freight_hkd", "value": 0, "annotation": {"text": "待确认"}},
            ]}
            quote = ok(client.put(base, json=note_only))["quote"]
            assert sales(quote)["payload"]["indonesia_freight_confirmed"] is False
        # Current clients submit null for annotations on a blank field.
        layout = ok(client.get(base + "?compact=true"))
        note_only = {"base_token": layout["base_token"], "edits": [
            {"field_id": "sales:indonesia_freight_hkd", "value": None, "annotation": {"text": "待查运费"}},
        ]}
        previous = sales(quote)["payload"]
        quote = ok(client.put(base, json=note_only))["quote"]
        for key in ("indonesia_freight_hkd", "indonesia_freight_confirmed"):
            assert sales(quote)["payload"].get(key) == previous.get(key)
        layout = ok(client.get(base + "?compact=true"))
        assert layout["quote_price_hkd"] is None
        assert any(w["code"] == "freight_pending" and "暂估价" in w["message"] for w in layout["warnings"])
        field = next(f for group in layout["groups"] for f in group["fields"]
                     if f["id"] == "sales:indonesia_freight_hkd")
        assert field["value"] is None
        body = {"base_token": layout["base_token"], "edits": [
            {"field_id": "sales:indonesia_freight_hkd", "value": "0"},
        ]}
        if legacy_zero:
            body["edits"][0].update(freight_entered=True, annotation={"text": "已确认免运费"})
        preview = ok(client.post(base + "/preview?compact=true", json=body))
        assert preview["quote_price_hkd"] is not None
        assert current(client, quote)["sections"] == quote["sections"]
        saved = ok(client.put(base, json=body))["quote"]
        assert sales(saved)["payload"]["indonesia_freight_confirmed"] is True
        assert saved["readiness"]["state"] == "ready"
        assert ok(client.get(base + "?compact=true"))["quote_price_hkd"] == preview["quote_price_hkd"]


@pytest.mark.parametrize("jp", [False, True])
def test_region_pair_uses_independent_departments_and_duplicate_confirmation(monkeypatch, jp):
    with make_client(monkeypatch) as client:
        login(client, "pair-edit", "admin", "*", "*")
        required = ["engineering", "assembly", "sales"]
        data = create_payload(suffix="REGION-DEPT", participating_sections=required)
        data.update(workflow_mode="direct_output", quote_type="multi_region", products=[
            dict(product_name="熊", qty=3000, region_code="mainland", participating_sections=required),
            dict(product_name="熊", qty=5500, region_code="indonesia", participating_sections=required + ["painting"],
                 target_customer_price="USD 0.77"),
        ])
        if jp:
            data.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", workshop_name="华康B",
                        customer="JustPlay", pricing_components=["主体", "耳朵"])
        ids = ok(client.post(ROOT, json=data))["created_product_ids"]
        a, b = [product(client, key) for key in ids]
        for quote, expected in ((a, False), (b, True)):
            painting = next(s for s in quote["sections"] if s["department"] == "painting")
            assert painting["is_required"] is expected
        assert b["target_customer_price"] == "USD 0.77" and b["qty"] == 5500
        data.update(quote_type="series", quote_no="DUPLICATE-REGION")
        data["products"].append(dict(data["products"][1], product_name=" 熊 "))
        response = client.post(ROOT, json=data)
        assert response.status_code == 422 and "同名" in response.text
        assert len(ok(client.post(ROOT, json={**data, "confirm_duplicate_regions": True}))["created_product_ids"]) == 3


def test_batch_edit_preview_distinguishes_followers_and_separate_markups(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "batch-followers", "admin", "*", "*")
        a, b = pair(client, True)
        url = ROOT + "/" + a["id"]
        initial = ok(client.get(url + "/batch-products"))
        assert all(s["state"] == "empty" for s in initial[0]["copy_sections"])
        a, b = [fill(client, q) for q in (a, b)]
        for index, q in enumerate((a, b)):
            section = sales(q)
            data = deepcopy(section["payload"])
            if index:
                data["pricing_components"][1]["markup_x"] = 1.21
                data["shipping"]["packaging_markup_x"] = 1.24
            else:
                data["pricing_components"][1].pop("markup_x", None)
                data["shipping"].pop("packaging_markup_x", None)
            ok(client.put(f"{ROOT}/{q['id']}/sections/sales", json={"revision": section["revision"], "payload": data}))
        left, right = ok(client.get(url + "/batch-products"))
        assert left["markup_followers"] == ["配件"] and left["packaging_follows_markup"] is True
        assert right["markup_followers"] == [] and right["packaging_follows_markup"] is False
        assert left["reference_fx"]["rmb_hkd"] and right["reference_fx"]["hkd_usd"]
        assert all(s["state"] == "ready" for s in left["copy_sections"])
        targets = request_body([current(client, q) for q in (a, b)])["products"]
        ok(client.put(url + "/batch-pricing", json={"targets": targets, "markup": 1.6}))
        for quote, accessory, packaging in ((a, "1.6000", "1.6000"), (b, "1.2100", "1.2400")):
            pricing = ok(client.get(f"{ROOT}/{quote['id']}/summary"))["rr2_cost_summary"]["shipping_pricing"]
            assert pricing["pricing_groups"][1]["markup"] == accessory
            assert pricing["global_pricing"]["markup"] == packaging
