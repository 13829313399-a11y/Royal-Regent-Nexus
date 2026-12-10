from io import BytesIO

import pytest
from openpyxl import load_workbook
from openpyxl.drawing.image import Image
from PIL import Image as Bitmap

from app.services.internal_quote_import import parse_internal_quote_workbook
from app.services.internal_quote_templates import build_internal_quote_import_template
from test_internal_quote_alternatives import fork
from test_internal_quote_api import ALL_SECTION_CODES, create_payload, login, logout, make_client
from test_internal_quote_series_export import image_bytes


def workbook(include_blue=True, extra=None):
    content, _ = build_internal_quote_import_template("painting", series_painting=True)
    book = load_workbook(BytesIO(content))
    sheet = book.active
    for row, code, name, count in [(5, "001", "红款", 2), (21, "002", "蓝款", 5)][:2 if include_blue else 1]:
        for cell, value in {f"B{row}": code, f"F{row}": name, f"C{row+2}": "外壳", f"F{row+2}": count,
                            f"G{row+2}": 0.15, f"W{row+2}": 0.02}.items():
            sheet[cell] = value
        sheet.add_image(Image(BytesIO(image_bytes())), f"A{row+2}")
    for cell, value in (extra or {}).items():
        sheet[cell] = value
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("extra,error", [({"F8": 2, "G8": 1}, "名称或位置"), ({"C8": "尾", "W8": 0.05}, "工序数量"),
                                           ({"C8": "尾", "F8": 2}, "单价")])
def test_incomplete_selected_rows_never_disappear(extra, error):
    with pytest.raises(ValueError, match=error):
        parse_internal_quote_workbook(workbook(extra=extra), "painting", painting_style_row=5)
    other = parse_internal_quote_workbook(workbook(extra=extra), "painting", painting_style_row=21)
    assert other.row_count == 1


@pytest.mark.parametrize("value", ["1+2", "数量3", "=1+2"])
def test_malformed_input_and_uncached_formula_cannot_be_used_as_a_price(value):
    with pytest.raises(ValueError, match="第 7 行夹模数量"):
        parse_internal_quote_workbook(workbook(extra={"D7": value, "E7": 1}), "painting", painting_style_row=5)


def test_overlong_grouped_workbook_is_not_silently_truncated():
    with pytest.raises(ValueError, match="2000"):
        parse_internal_quote_workbook(workbook(extra={"C2001": "尾部", "D2001": 1, "E2001": 2}), "painting")


def test_renamed_sheet_with_damaged_markers_never_merges_as_legacy():
    book = load_workbook(BytesIO(workbook(extra={"D5": "产品名", "D21": "产品名", "D37": "产品名"})))
    book.active.title = "喷油01"
    stream = BytesIO()
    book.save(stream)
    with pytest.raises(ValueError, match="款号、款名"):
        parse_internal_quote_workbook(stream.getvalue(), "painting")


def test_single_populated_block_skips_blank_styles_and_keeps_leading_zeroes():
    result = parse_internal_quote_workbook(workbook(False), "painting")
    assert result.painting_style_row == 5 and result.painting_options[0]["code"] == "001"
    assert result.row_count == 1 and [i.source_row for i in result.embedded_images] == [7]


def test_series_upload_once_choose_confirm_reload_and_reselect(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "paint_series_owner", "sales_customer_owner", "sales-business")
        payload = create_payload(suffix="PAINT-SERIES", participating_sections=ALL_SECTION_CODES)
        payload.update(quote_type="series", products=[{"product_name": name, "qty": 1000} for name in ("红产品", "蓝产品")])
        created = client.post("/api/internal-quotes", json=payload)
        assert created.status_code == 201, created.text
        bases = ["/api/internal-quotes/" + item["quote_id"] for item in client.get(
            f"/api/internal-quotes/{created.json()['id']}/batch-products").json()]
        first, second = bases
        def painting(base):
            return next(s for s in client.get(base).json()["sections"] if s["department"] == "painting")
        def choose(base, source, style, **overrides):
            section = painting(base)
            return client.post(base + f"/painting-sources/{source}/preview", json={
                "revision": section["revision"], "draft_payload": section["payload"], "style_row": style, **overrides})
        def confirm(base, preview):
            return client.post(base + "/imports/" + preview["batch_id"] + "/confirm", json={"revision": preview["target_revision"]})
        downloaded = client.get(first + "/imports/painting/template?series_template=true")
        assert load_workbook(BytesIO(downloaded.content)).active["A5"].value == "款号"
        upload = client.post(first + "/imports/painting/preview", files={"file": ("系列.xlsx", workbook())})
        assert upload.status_code == 201, upload.text
        catalog = upload.json()
        assert [o["code"] for o in catalog["painting_options"]] == ["001", "002"]
        assert not catalog["payload_fragment"]["rows"] and not catalog["embedded_images"]
        assert confirm(first, catalog).status_code == 400
        assert choose(first, catalog["batch_id"], 37).status_code == 400
        assert choose(second, catalog["batch_id"], 21).status_code == 404
        def apply(base, source, style, expected_row, cost):
            selected = choose(base, source, style)
            assert selected.status_code == 200, selected.text
            preview = selected.json()
            assert [i["source_row"] for i in preview["embedded_images"]] == [expected_row]
            saved = confirm(base, preview)
            assert saved.status_code == 200, saved.text
            section = painting(base)
            assert len(section["payload"]["rows"]) == 1
            row = section["payload"]["rows"][0]
            assert row["source_row"] == expected_row and row["image_attachment_ids"]
            assert row["source_painting_style"] == ("001 · 红款" if style == 5 else "002 · 蓝款")
            assert section["calculation"]["totals"]["total_hkd"] == cost
            assert confirm(base, preview).status_code == 409
            return preview
        red = apply(first, catalog["batch_id"], 5, 7, "0.3000")
        choices = client.get(second + "/painting-sources").json()
        assert [s["batch_id"] for s in choices] == [red["batch_id"]]
        apply(second, red["batch_id"], 21, 23, "0.7500")
        assert painting(first)["calculation"]["totals"]["total_hkd"] == "0.3000"
        apply(first, red["batch_id"], 21, 23, "0.7500")
        assert len(client.get(first + "/painting-sources").json()) == 1
        alternative = fork(client, client.get(second).json())
        variant_base = "/api/internal-quotes/" + alternative["id"]
        assert client.get(variant_base + "/painting-sources").json()
        apply(variant_base, red["batch_id"], 5, 7, "0.3000")
        assert painting(second)["calculation"]["totals"]["total_hkd"] == "0.7500"
        stale = choose(first, red["batch_id"], 5, revision=1)
        assert stale.status_code == 409
        replaced = client.post(first + "/imports/painting/preview",
                               data={"replace_attachment_id": next(a["id"] for a in client.get(first + "/attachments").json()
                                                                      if a["file_name"] == "系列.xlsx")},
                               files={"file": ("修订.xlsx", workbook(extra={"G7": 0.2}))})
        assert replaced.status_code == 201, replaced.text
        original = replaced.json()
        replacement = client.post(first + "/painting-sources/" + original["batch_id"] + "/preview",
                                  json={"revision": original["target_revision"], "style_row": 5})
        assert replacement.status_code == 200, replacement.text
        assert confirm(first, original).status_code == 409
        assert replacement.json()["diff_summary"]["replaced_file_name"] == "系列.xlsx"
        saved = confirm(first, replacement.json())
        assert saved.status_code == 200, saved.text
        assert painting(first)["calculation"]["totals"]["total_hkd"] == "0.4000"
        independent = client.post("/api/internal-quotes", json=create_payload(suffix="OTHER", participating_sections=ALL_SECTION_CODES))
        other = "/api/internal-quotes/" + independent.json()["id"]
        assert client.get(other + "/painting-sources").json() == []
        assert choose(other, red["batch_id"], 21).status_code == 404
        logout(client)
        login(client, "paint_forbidden", "molding_clerk", "molding")
        assert client.get(first + "/painting-sources").status_code == 403
        assert client.post(first + "/painting-sources/" + red["batch_id"] + "/preview", json={"revision": 1}).status_code == 403
        logout(client)
        login(client, "paint_other_factory", "sales_customer_owner", "sales-business", "huakang-b")
        assert client.get(first + "/painting-sources").status_code == 403


def test_series_preview_and_atomic_allocation(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "series_allocation", "sales_customer_owner", "sales-business")
        payload = create_payload(suffix="ALLOCATE", participating_sections=ALL_SECTION_CODES)
        payload.update(quote_type="series", products=[{"product_name": name, "qty": 1000} for name in ("甲", "乙")])
        quote = client.post("/api/internal-quotes", json=payload).json()
        host = "/api/internal-quotes/" + quote["id"]
        first, second = [p["quote_id"] for p in client.get(host + "/batch-products").json()]

        def section(quote_id):
            data = client.get("/api/internal-quotes/" + quote_id).json()
            return next(s for s in data["sections"] if s["department"] == "painting")

        def preview():
            response = client.post(host + "/imports/painting/preview", files={"file": ("整份喷油.xlsx", workbook())})
            assert response.status_code == 201, response.text
            return response.json()

        def confirm(catalog, choices):
            return client.post(host + "/imports/" + catalog["batch_id"] + "/confirm", json={
                "revision": catalog["target_revision"], "painting_allocations": choices})

        catalog = preview()
        assert {t["quote_id"] for t in catalog["painting_targets"]} == {first, second}
        assert catalog["row_count"] == 2
        assert [(s["code"], s["total_hkd"], s["image_count"]) for s in catalog["painting_options"]] == [
            ("001", "0.3000", 1), ("002", "0.7500", 1)]
        original = {key: section(key)["revision"] for key in (first, second)}
        selection = {first: {"style_row": 21}, second: {"style_row": 5}}
        assert confirm(catalog, {first: selection[first], "foreign": selection[second]}).status_code == 400
        assert confirm(catalog, {first: None, second: None}).status_code == 400
        # The first target has already taken the normal import path when the second fails.
        invalid = {**selection, second: {**selection[second], "component_assignments": {"rows:0": "invalid"}}}
        assert confirm(catalog, invalid).status_code == 400
        assert {key: section(key)["revision"] for key in original} == original
        assert not client.get(host + "/attachments").json()
        another_preview = preview()
        saved = confirm(catalog, selection)
        assert saved.status_code == 200, saved.text
        assert saved.json()["batch"]["confirm_mode"] == "series_allocate"
        for key, label, total in [(first, "002 · 蓝款", "0.7500"), (second, "001 · 红款", "0.3000")]:
            current = section(key)
            assert current["revision"] == original[key] + 1
            row, = current["payload"]["rows"]
            assert (row["source_painting_style"], current["calculation"]["totals"]["total_hkd"]) == (label, total)
            assert row["image_attachment_ids"]
        assert confirm(catalog, selection).status_code == 409
        assert confirm(another_preview, selection).status_code == 409
        redo = preview()
        assert confirm(redo, {first: None, second: {"style_row": 21}}).status_code == 200
        assert section(first)["revision"] == original[first] + 1
        assert section(second)["calculation"]["totals"]["total_hkd"] == "0.7500"

        # A sibling updated after preview aborts the whole allocation even if the host is unchanged.
        stale = preview()
        fresh = preview()
        assert confirm(fresh, {first: None, second: {"style_row": 5}}).status_code == 200
        assert confirm(stale, selection).status_code == 409
        assert section(first)["revision"] == original[first] + 1


def test_separate_worksheets_keep_same_row_numbers_distinct():
    book = load_workbook(BytesIO(workbook(False)))
    red = book.active
    blue = book.copy_worksheet(red)
    red.title, blue.title = "红页", "蓝页"
    blue["B5"], blue["F5"], blue["F7"] = "002", "蓝款", 5
    blue.add_image(Image(BytesIO(image_bytes())), "A7")
    stream = BytesIO()
    book.save(stream)
    catalog = parse_internal_quote_workbook(stream.getvalue(), "painting", include_painting_styles=True)
    opts = catalog.painting_options
    assert len(opts) == 2 and opts[0]["row"] != opts[1]["row"]
    assert [o["source_row"] for o in opts] == [5, 5]
    assert [(s.sheet_name, s.payload_fragment["rows"][0]["source_row"], len(s.embedded_images))
            for s in catalog.painting_styles] == [("红页", 7, 1), ("蓝页", 7, 1)]
    blue_style = parse_internal_quote_workbook(stream.getvalue(), "painting", painting_style_row=opts[1]["row"])
    assert blue_style.sheet_name == "蓝页" and blue_style.row_count == 1

def test_legacy_tabs_skip_empty_spare_and_keep_filled_invalid_tab_visible():
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for title in ("红款", "蓝款", "备用"):
        sheet = book.create_sheet(title)
        sheet.append(["名称", "位置", "散枪", "散枪单价"])
        if title != "备用":
            sheet.append([title, "外壳", 1, 0.2])
        else:
            sheet.append(["合计", None, 0, 0])
            sheet.append(["签名"])
    def read_catalog():
        stream = BytesIO()
        book.save(stream)
        return parse_internal_quote_workbook(stream.getvalue(), "painting", include_painting_styles=True)
    result = read_catalog()
    assert [style.sheet_name for style in result.painting_styles] == ["红款", "蓝款"]
    book["备用"].append(["填错的款", None, None, None])
    with pytest.raises(ValueError, match="备用"):
        read_catalog()


def test_justplay_series_confirms_product_and_component_together(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "series_component", "sales_customer_owner", "sales-business", "huakang-b")
        payload = create_payload(suffix="SERIES-JP", participating_sections=ALL_SECTION_CODES)
        payload.update(factory_id="huakang-b", workshop_code="huakang-b-workshop", customer="JustPlay",
                       quote_type="series", pricing_components=["主体", "电话"],
                       products=[{"product_name": "甲", "qty": 500}, {"product_name": "乙", "qty": 500,
                                                                  "pricing_components": ["主体", "镜子"]}])
        created = client.post("/api/internal-quotes", json=payload)
        assert created.status_code == 201, created.text
        host = "/api/internal-quotes/" + created.json()["id"]
        book = load_workbook(BytesIO(workbook(extra={"C8": "跳过行", "F8": 1, "G8": 0.2})))
        skipped_image = BytesIO()
        Bitmap.new("RGB", (8, 8), "red").save(skipped_image, format="PNG")
        skipped_image.seek(0)
        book.active.add_image(Image(skipped_image), "A8")
        stream = BytesIO()
        book.save(stream)
        upload = client.post(host + "/imports/painting/preview", files={"file": ("喷油.xlsx", stream.getvalue())})
        assert upload.status_code == 201, upload.text
        catalog = upload.json()
        choices = {}
        for target, style in zip(catalog["painting_targets"], [21, 5], strict=True):
            choices[target["quote_id"]] = {"style_row": style, "component_assignments": {"rows:0": target["components"][1]["id"]}}
            if style == 5:
                choices[target["quote_id"]]["component_assignments"]["rows:1"] = "__skip__"
        assert len(choices) == 2
        response = client.post(host + "/imports/" + catalog["batch_id"] + "/confirm", json={
            "revision": catalog["target_revision"], "painting_allocations": choices})
        assert response.status_code == 200, response.text
        for target in catalog["painting_targets"]:
            detail = client.get("/api/internal-quotes/" + target["quote_id"]).json()
            section = next(s for s in detail["sections"] if s["department"] == "painting")
            row, = section["payload"]["rows"]
            attachments = client.get("/api/internal-quotes/" + target["quote_id"] + "/attachments").json()
            assert len([a for a in attachments if a["content_type"].startswith("image/")]) == 1
            assert row["pricing_component_id"] == target["components"][1]["id"] and row["image_attachment_ids"]
