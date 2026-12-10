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
        sections = {s["department"]: s for s in quote["sections"]}
        sales = sections["sales"]["payload"]
        sales["shipping"]["markup_tiers"] = [{"moq": n, "markup_x": 1.2} for n in (3000, 5000, 10000)]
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
            view = {cell["address"]: cell for row in layout["sheets"][0]["rows"] for cell in row["cells"]}
            for label, column in (("MOQ3K", "G"), ("MOQ5K", "F"), ("MOQ10K", "E")):
                row = _find_row(sheet, 2, f"报价（{label}）")
                for r in range(row - 2, row + 2):
                    assert yellow(sheet[f"{column}{r}"])
                    assert view[f"{column}{r}"]["style"]["backgroundColor"] == "#FFFF00"
