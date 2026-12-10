from io import BytesIO

from openpyxl import Workbook, load_workbook
import pytest

from app.services.internal_quote_caixing_sewing import append_sewing_sheet, download_template
from app.services.internal_quote_import import parse_internal_quote_workbook
from test_internal_quote_api import create_payload, login, make_client


def example(template):
    book = load_workbook(BytesIO(template))
    sheet = book.active
    sheet.title = "跟样办做"
    sheet["B5"], sheet["D5"] = "58430", "测试"
    sheet["B8"], sheet["C8"] = "Cloak", "斗篷"
    sheet["B9"], sheet["C9"] = "Suede", "鹿皮绒"
    sheet["F9"], sheet["G9"], sheet["H9"] = 2.35, "Yd", 12.2
    sheet["B10"], sheet["C10"] = "Button", "扣子"
    sheet["F10"], sheet["G10"], sheet["H10"] = 6, "Pc", 0
    sheet["F25"], sheet["G25"], sheet["H25"] = 1, "Pc", 27
    other = book.copy_worksheet(sheet)
    other.title = "建议做法"
    other["H25"] = 20
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_caixing_sewing_preview_requires_one_server_plan_and_round_trips(monkeypatch):
    with make_client(monkeypatch) as client:
        login(client, "caixing-sewing", "admin", "*", "*")
        payload = {**create_payload(participating_sections=["sales", "assembly", "sewing"]), "customer": "彩星",
                   "quote_no": "58430", "workflow_mode": "direct_output"}
        created = client.post("/api/internal-quotes", json=payload)
        assert created.status_code == 201, created.text
        root = f"/api/internal-quotes/{created.json()['id']}/imports"
        template = client.get(root + "/sewing/template")
        assert template.status_code == 200
        data = example(template.content)
        pre = client.post(root + "/sewing/preview", files={"file": ("原报价.xlsx", data)})
        assert pre.status_code == 201, pre.text
        preview = pre.json()
        assert [opt["sheet_name"] for opt in preview["sewing_options"]] == ["跟样办做", "建议做法"]
        assert "sewing_plans" not in preview and preview["payload_fragment"] == {}
        url = f"{root}/{preview['batch_id']}/confirm"
        request = {"revision": preview["target_revision"]}
        assert client.post(url, json=request).status_code == 422
        assert client.post(url, json={**request, "sewing_sheet": "无效"}).status_code == 422
        response = client.post(url, json={**request, "sewing_sheet": "建议做法"})
        assert response.status_code == 200, response.text
        section = response.json()["section"]
        assert response.json()["batch"]["sheet_name"] == "建议做法"
        group, = section["payload"]["groups"]
        assert group["caixing_plan"] == "建议做法"
        assert group["materials"][0]["caixing_unit"] == "Yd"
        assert len(group["materials"]) == 3
        calculation = section["calculation"]
        assert float(calculation["totals"]["clothes_hkd"]) == pytest.approx(2.35 * 12.2 * 1.02 + 20)
        assert float(calculation["totals"]["labor_hkd"]) == 20
        book = Workbook()
        append_sewing_sheet(book, "58430", "测试", calculation)
        target = book["彩星车缝报价"]
        assert target["B3"].value == "建议做法"
        assert target["H11"].value == 20 and target["I11"].value == 0
        assert target["H10"].value == 0
        assert target["J9"].value.startswith("=IF(")
        output = BytesIO()
        book.save(output)
        again = parse_internal_quote_workbook(output.getvalue(), "sewing", factory_id="huaxing", caixing_sewing=True)
        assert again.sewing_plans[0]["total_hkd"] == preview["sewing_options"][1]["total_hkd"]


def test_other_customers_and_factories_do_not_use_dedicated_mapping():
    source = example(download_template())
    for options in ({"factory_id": "huaxing"}, {"factory_id": "huakang", "caixing_sewing": True}):
        with pytest.raises(ValueError):
            parse_internal_quote_workbook(source, "sewing", **options)


def test_original_bilingual_sheet_uses_inner_sku_preserves_zero_and_ignores_subtotal():
    book = Workbook()
    sheet = book.active
    sheet.title = "58730跟样办"
    for ref, value in {"B6": "Description", "D6": "MOQ", "F6": "Toy", "G5": "U/M", "H6": "(HK$)",
                       "A8": 1, "B8": "58430 example", "A9": 2, "B9": "Hat", "C9": "帽子",
                       "A10": 3, "B10": "Fabric", "F10": .005, "G10": "Yd", "H10": 20, "I10": .02,
                       "A11": 4, "B11": "Sewing Labor", "F11": 1, "G11": "Pc", "H11": 4,
                       "I12": "TOTAL", "J12": 999}.items():
        sheet[ref] = value
    output = BytesIO()
    book.save(output)
    preview = parse_internal_quote_workbook(output.getvalue(), "sewing", factory_id="huaxing", caixing_sewing=True)
    assert preview.row_count == 2
    assert "58430" in preview.warnings[0]
    assert preview.sewing_plans[0]["total_hkd"] == "4.1020"


@pytest.mark.parametrize("over_limit", [False, True])
def test_legacy_xls_sewing_reads_integer_references_and_only_visible_complete_plans(over_limit):
    import xlwt
    from app.services.internal_quote_import import MAX_WORKBOOK_ROWS

    workbook = xlwt.Workbook()
    for visible in (True, False):
        sheet = workbook.add_sheet("方案" if visible else "废案")
        sheet.visibility = 0 if visible else 1
        for r, c, value in [(6, 2, "Description"), (6, 4, "MOQ"), (6, 6, "Toy"), (5, 7, "U/M"),
                            (6, 8, "(HK$)"), (9, 1, 2), (9, 2, "Hat"), (10, 1, 3), (10, 2, "Cotton"),
                            (10, 6, .25), (10, 7, "Yd"), (10, 8, 8), (10, 9, .02)]:
            sheet.write(r - 1, c - 1, value)
        if over_limit:
            sheet.write(MAX_WORKBOOK_ROWS, 0, 4)
    stream = BytesIO()
    workbook.save(stream)
    options = {"factory_id": "huaxing", "caixing_sewing": True}
    if over_limit:
        with pytest.raises(ValueError, match="超过"):
            parse_internal_quote_workbook(stream.getvalue(), "sewing", **options)
    else:
        result = parse_internal_quote_workbook(stream.getvalue(), "sewing", **options)
        assert [(plan["sheet_name"], plan["total_hkd"]) for plan in result.sewing_plans] == [("方案", "2.0400")]
