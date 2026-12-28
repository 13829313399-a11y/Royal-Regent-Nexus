from contextlib import closing
import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook

from app.services.internal_quote_excel import _build_summary_sheet
from app.services.internal_quote_workbook_view import WorkbookValues, serialize_workbook
from test_internal_quote_excel_formula_links import _find_row, _section


ROUTES = [
    {"route_key": "yt40", "name": "YT 40 柜", "freight_hkd": 0.07},
    {"route_key": "yt20", "name": "YT 20 柜", "freight_hkd": 0.16},
    {"route_key": "yt5t", "name": "YT 5 吨车", "freight_hkd": 0.18},
]


def edu_workbook(factory="huaxing", customer="EDU", *, routes=None, molds=True):
    quote = SimpleNamespace(factory_id=factory, customer=customer, product_name="注塑件测试",
                            quote_no="EDU-TEST", remark="")
    # The displayed two-place subtotals correspond to more precise source values.
    sections = [_section("sales", payload={"testing_fee_enabled": False})]
    if molds:
        sections.append(_section("molding", calculation={"line_breakdown": [
            {"kind": "injection", "item": "锁匙", "material": "EVA", "material_cost_hkd": 1.04,
             "molding_cost_hkd": 0.639},
        ]}))
    summary = {
        "shipping_pricing": {
            "markup_tiers": [{"moq": moq, "markup": 1.2} for moq in (3000, 5000, 7000, 10000)],
            "active_markup_moq": 5000, "misc_ratio": 0.03, "lifting_enabled": False,
            "rows": [{"name": "出厂价"}, *(ROUTES if routes is None else routes)],
        },
        "t1": [{"key": "material", "value": 1.04}, {"key": "blow", "value": 0.50}],
        "t3": [{"key": "injection_labor", "value": 0.639}],
    }
    book = Workbook()
    _build_summary_sheet(book, quote, sections, {"fx": {"rmb_hkd": 0.84, "hkd_usd": 7.78}},
                         summary, {"molding_hkd": 2.179})
    return book


def yellow(cell):
    return cell.fill.patternType == "solid" and cell.fill.fgColor.rgb[-6:] == "FFFF00"


@pytest.mark.parametrize("factory,customer,edu", [
    ("huaxing", "EDU", True), ("huaxing", " edu-Science ", True),
    ("huakang-b", "EDU", False), ("huaxing", "EDU Kids", False),
])
def test_molding_cost_and_route_highlights_survive_export(factory, customer, edu):
    # Mix legacy labels and renamed keyed routes, reorder them and include a non-YT option.
    routes = [ROUTES[2], {"name": "YT20柜", "freight_hkd": 0.16},
              {"route_key": "hk40", "name": "HK 40 柜", "freight_hkd": 0.13},
              {**ROUTES[0], "name": "盐田大柜"}]
    book = edu_workbook(factory, customer, routes=routes)
    buf = BytesIO()
    book.save(buf)
    book.close()
    with closing(load_workbook(buf)) as book:
        sheet = book["报价明细"]
        values = WorkbookValues(book)
        total = _find_row(sheet, 3, "模具合计")
        for category, column, raw in (("料价", "K", 1.04), ("啤工", "J", 0.639)):
            detail = sheet.cell(_find_row(sheet, 2, category), 4)
            assert values.cell(sheet.title, f"{column}{total}") == pytest.approx(raw)
            assert detail.value == f"={column}{total}" + ("*1.05" if edu else "")
            assert yellow(detail) == edu
            summary = sheet.cell(_find_row(sheet, 5, category) + 1, 5)
            assert values.cell(sheet.title, summary.coordinate) == pytest.approx(raw * (1.05 if edu else 1))
        blow = sheet.cell(_find_row(sheet, 2, "吹气"), 4)
        assert blow.value == 0.5 and not yellow(blow)
        expected_base = (1.04 + 0.639) * (1.05 if edu else 1) + 0.5
        for moq, chosen in ((3, "E"), (5, "F"), (7, None), (10, "H")):
            quote_row = _find_row(sheet, 2, f"报价（MOQ{moq}K）")
            for col in "DEFGH":
                for row in range(quote_row - 2, quote_row + 2):
                    assert yellow(sheet[f"{col}{row}"]) == (edu and col == chosen)
            assert values.cell(sheet.title, f"D{quote_row}") == pytest.approx(expected_base * 1.2 / .97)
            assert values.cell(sheet.title, f"E{quote_row+1}") == pytest.approx((expected_base+.18) * 1.2 / .97 / 7.78)
        sheets, errors = serialize_workbook(book)
        assert not errors
        cells = {cell["address"]: cell for row in sheets[0]["rows"] for cell in row["cells"]}
        labor = cells[f"D{_find_row(sheet, 2, '啤工')}"]
        assert labor["text"] == ("0.671" if edu else "0.639")
        assert (labor["style"]["backgroundColor"] == "#FFFF00") == edu


def test_legacy_totals_and_absent_route():
    book = edu_workbook(molds=False, routes=[ROUTES[0]])
    try:
        sheet = book.active
        assert sheet.cell(_find_row(sheet, 2, "料价"), 4).value == "=1.04*1.05"
        assert sheet.cell(_find_row(sheet, 2, "啤工"), 4).value == "=0.639*1.05"
        assert not yellow(sheet.cell(_find_row(sheet, 2, "报价（MOQ3K）"), 5))
        assert yellow(sheet.cell(_find_row(sheet, 2, "报价（MOQ10K）"), 5))
    finally:
        book.close()


def test_edu_preview_and_download_use_the_same_price(monkeypatch, tmp_path):
    from test_internal_quote_api import create_payload, login, make_client
    from test_internal_quote_alternatives import fill
    from test_internal_quote_p2_api import MOLDING_PAYLOAD

    with make_client(monkeypatch) as client:
        login(client, "edu-output-test", "admin", "*", "*")
        payload = create_payload(suffix="EDU", participating_sections=["engineering", "molding", "sales", "assembly"])
        created = client.post("/api/internal-quotes", json={
            **payload, "customer": "EDU", "product_name": "华兴 EDU 测试产品", "workflow_mode": "direct_output",
        })
        assert created.status_code == 201, created.text
        quote = fill(client, created.json())
        root = f"/api/internal-quotes/{quote['id']}"
        incomplete = client.get(root + "/output-layout").json()
        assert incomplete["quote_price_hkd"] is None
        assert "EDU 缺少 3K、10K" in str(incomplete["warnings"])
        blocked = client.post(root + "/direct-issue", json={"revision": quote["header_revision"]})
        assert blocked.status_code == 409 and "EDU 缺少" in blocked.text
        sections = {s["department"]: s for s in quote["sections"]}
        sales = sections["sales"]["payload"]
        sales["shipping"]["markup_tiers"] = [
            {"moq": n, "markup_x": rate, "include_in_output": n == 5000}
            for n, rate in ((3000, 1.25), (5000, 1.20), (10000, 1.15))
        ]
        sales["freight_calc"] = {"enabled": True, "freight_enabled": True, "lifting_enabled": False,
                                 "selected_route_keys": ["yt40", "yt20", "yt5t"]}
        saved = client.put(root + "/sections/save-all", json={"sections": [
            {"section_code": code, "revision": sections[code]["revision"], "payload": data}
            for code, data in (("sales", sales), ("molding", MOLDING_PAYLOAD))
        ]})
        assert saved.status_code == 200, saved.text
        layout = client.get(root + "/output-layout").json()
        assert layout["formula_errors"] == []
        assert layout["quote_price_hkd"] is not None, layout["warnings"]
        current = client.get(root).json()
        issued = client.post(root + "/direct-issue", json={"revision": current["header_revision"]})
        assert issued.status_code == 200, issued.text
        download = client.get(root + f"/exports/{issued.json()['id']}/download")
        assert download.status_code == 200
        path = tmp_path / "华兴EDU内部报价测试.xlsx"
        path.write_bytes(download.content)
        with closing(load_workbook(path)) as book:
            sheet = book["报价明细"]
            mapping = json.loads("".join(
                row[10] for row in book["结构化数据"].values if row[0] == "customer_mapping"
            ))
            assert mapping["version"] == "edu-v1"
            assert set(mapping["offer_cells"]) == {"3000", "5000", "10000"}
            values = WorkbookValues(book)
            for tier_refs in mapping["offer_cells"].values():
                ref, = tier_refs
                assert mapping["amount_cells"][ref] == pytest.approx(values.cell(sheet.title, ref))
            resin_ref = f"D{_find_row(sheet, 2, '料价')}"
            assert mapping["amount_cells"][resin_ref] == pytest.approx(values.cell(sheet.title, resin_ref))
            row = _find_row(sheet, 2, "报价（MOQ5K）")
            ref, = mapping["offer_cells"]["5000"]
            price = values.cell(sheet.title, ref)
            summary_price = sheet.cell(_find_row(sheet, 4, "货价") + 1, 4)
            assert summary_price.value == f"={ref}"
            summary_freight = sheet.cell(_find_row(sheet, 11, "运费") + 1, 11)
            freight_row = _find_row(sheet, 2, "运费")
            assert summary_freight.value == f"=F{freight_row}"
            assert float(layout["quote_price_hkd"]) == pytest.approx(price, abs=.00005)
            summary = client.get(root + "/summary").json()
            assert float(summary["authoritative_factory_quote_hkd"]) == pytest.approx(price, abs=.00005)
            assert yellow(sheet[f"F{row}"])
            shipping = summary["rr2_cost_summary"]["shipping_pricing"]
            assert [o["moq"] for o in shipping["edu_offers"]] == [3000, 5000, 10000]
            assert all(tier["include_in_output"] for tier in shipping["markup_tiers"])
            assert [tier["is_active"] for tier in shipping["markup_tiers"]] == [False, True, False]
            start = _find_row(sheet, 2, "EDU 三档")
            for i, offer in enumerate(shipping["edu_offers"], 1):
                address, = mapping["offer_cells"][str(offer["moq"])]
                assert float(offer["quote_hkd"]) == pytest.approx(mapping["amount_cells"][address], abs=.0001)
                assert sheet[f"G{start+i}"].value == f"=ROUND({address},2)"
                assert sheet[f"E{start+i}"].value == f"={address[0]}{freight_row}"
                assert mapping["amount_cells"][f"{address[0]}{freight_row}"] == pytest.approx(float(offer["freight_hkd"]))
                assert sheet[f"F{start+i}"].value == 0
                assert values.cell(sheet.title, f"H{start+i}") == pytest.approx(
                    values.cell(sheet.title, f"G{start+i}") - values.cell(sheet.title, f"G{start+3}"))
            assert sheet[f"I{start+2}"].value == "本单采用"
            view = {cell["address"]: cell for row in layout["sheets"][0]["rows"] for cell in row["cells"]}
            for label, column in (("MOQ3K", "G"), ("MOQ5K", "F"), ("MOQ10K", "E")):
                row = _find_row(sheet, 2, f"报价（{label}）")
                for r in range(row - 2, row + 2):
                    assert yellow(sheet[f"{column}{r}"])
                    assert view[f"{column}{r}"]["style"]["backgroundColor"] == "#FFFF00"

        # Series names can collide or contain quotes. Formula links must use the
        # final sheet names, even when a frozen package is missing one offer.
        from app.services.internal_quote_series_export import combine_series_workbooks
        with closing(load_workbook(BytesIO(download.content))) as legacy:
            structured = legacy["结构化数据"]
            part = next(row[10] for row in structured if row[0].value == "customer_mapping")
            legacy_map = json.loads(part.value)
            del legacy_map["offer_cells"]["10000"]
            part.value = json.dumps(legacy_map)
            buf = BytesIO()
            legacy.save(buf)
        series = combine_series_workbooks([("盒'装", download.content), ("盒'装", buf.getvalue())], edu=True)
        with closing(load_workbook(BytesIO(series))) as book:
            comp = book.active
            assert comp.title == "EDU三档对比"
            assert "'盒''装'!" in comp["J4"].value and "'盒''装-2'!" in comp["J7"].value
            assert comp["J9"].value == "原表待核" and comp["K7"].value == "—"
            assert WorkbookValues(book).cell(comp.title, "J4") > 0

        # A second package has different packing, another adopted tier and lifting.
        from test_internal_quote_alternatives import fork
        from test_internal_quote_alternative_export import body
        first = client.get(root).json()
        second = fork(client, first, name="开窗盒 / 八件")
        second_root = f"/api/internal-quotes/{second['id']}"
        section = next(s for s in second["sections"] if s["department"] == "sales")
        data = section["payload"]
        data["cartons"][0]["qty_per_carton"] = 8
        data["cartons"][0]["markup_override"] = 1.08
        data["packaging_materials"][0]["markup_override"] = 1.10
        data["freight_calc"]["lifting_enabled"] = True
        data["shipping"]["selected_markup_moq"] = 3000
        for tier in data["shipping"]["markup_tiers"]:
            tier["include_in_output"] = tier["moq"] == 3000
        saved = client.put(second_root + "/sections/sales", json={
            "revision": section["revision"], "payload": data, "reason": "另一包装"})
        assert saved.status_code == 200, saved.text
        second = client.get(second_root).json()
        response = client.post(root + "/alternatives-export", json=body([first, second]))
        assert response.status_code == 200, response.text[:600]
        assert client.get(root + f"/exports/{issued.json()['id']}/download").content == download.content
        second_record = client.get(second_root + "/exports").json()[0]
        second_file = client.get(second_root + f"/exports/{second_record['id']}/download")
        assert second_file.status_code == 200
        (tmp_path / "EDU-8pcs.xlsx").write_bytes(second_file.content)
        (tmp_path / "EDU-compare.xlsx").write_bytes(response.content)
        second_summary = client.get(second_root + "/summary").json()["rr2_cost_summary"]["shipping_pricing"]
        with closing(load_workbook(BytesIO(response.content))) as combined:
            comparison = combined.active
            assert comparison.title == "EDU三档对比" and comparison.max_row == 9
            assert combined.worksheets[1].title == "方案汇总"
            values = WorkbookValues(combined)
            for start, qty, detail in ((4, 12, combined.worksheets[2]), (7, 8, combined.worksheets[3])):
                assert values.cell(comparison.title, f"B{start}") == qty
                assert values.cell(comparison.title, f"C{start}") > 0
                for offset, (moq, col) in enumerate(((3, "G"), (5, "F"), (10, "E"))):
                    n = start + offset
                    r = _find_row(detail, 2, f"报价（MOQ{moq}K）")
                    assert comparison[f"J{n}"].value == f"=ROUND('{detail.title}'!${col}${r},2)"
                    assert comparison[f"K{n}"].value.count(f"'{detail.title}'!") == 2
                    assert f"'{detail.title}'!$E$" in comparison[f"K{n}"].value
                    assert values.cell(comparison.title, f"H{n}") > 0
                    assert values.cell(comparison.title, f"J{n}") == pytest.approx(
                        values.cell(detail.title, f"{col}{r}"), abs=.005)
                assert values.cell(comparison.title, f"K{start+2}") == 0
            assert values.cell(comparison.title, "K4") != values.cell(comparison.title, "K7")
            assert comparison["I4"].value == 0 and comparison["I7"].data_type == "f"
            detail = combined.worksheets[3]
            split_map = json.loads("".join(row[10] for row in combined["2-结构化数据"].values
                                            if row[0] == "customer_mapping"))
            for offer in second_summary["edu_offers"]:
                ref, = split_map["offer_cells"][str(offer["moq"])]
                assert float(offer["quote_hkd"]) == pytest.approx(split_map["amount_cells"][ref], abs=.0001)
            costs = [cell.row for cell in detail["C"] if cell.value == "成本"]
            assert len(costs) == 3
            for row in costs[1:]:
                for ref in (f"D{row - 1}", f"D{row}"):
                    assert split_map["amount_cells"][ref] == pytest.approx(values.cell(detail.title, ref))
            assert detail.cell(_find_row(detail, 11, "运费") + 1, 11).value == f"=G{_find_row(detail, 2, '运费')}"
            assert detail.cell(_find_row(detail, 12, "吊柜费") + 1, 12).value == f"=G{_find_row(detail, 2, '吊柜费')}"


def test_edu_incomplete_drafts_name_missing_routes_and_keep_explicit_switches():
    from app.services.internal_quote import _edu_output_problem
    sales = SimpleNamespace(payload_json=json.dumps({"freight_calc": {"freight_enabled": False}}),
                            calculation_json=json.dumps({"totals": {"freight_options": ROUTES[:2]}}))
    assert "启用运费" in _edu_output_problem(sales, 5000)
    sales.payload_json = "{}"
    assert "3K 缺少唯一盐田路线" in _edu_output_problem(sales, 5000)
    sales.calculation_json = json.dumps({"totals": {"freight_options": [*ROUTES, ROUTES[1]]}})
    assert "5K 缺少唯一盐田路线" in _edu_output_problem(sales, 5000)
    sales.calculation_json = json.dumps({"totals": {"freight_options": ROUTES}})
    assert not _edu_output_problem(sales, 5000)
    sales.payload_json = json.dumps({"shipping": {
        "markup_tiers": [{"moq": n, "markup_x": 1.2} for n in (3000, 5000, 7000, 10000)],
        "selected_markup_moq": 7000,
    }})
    assert "本单采用档" in _edu_output_problem(sales, 5000)
