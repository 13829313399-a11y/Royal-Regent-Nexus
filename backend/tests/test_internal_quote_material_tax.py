from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from app.services.internal_quote import _rr2_cost_summary
from app.services.internal_quote_calculator import CalculationInputError, calculate_section
from app.services.internal_quote_excel import _build_summary_sheet
from app.services.internal_quote_workbook_view import WorkbookValues, serialize_workbook
from test_internal_quote_factory_tax_rules import make_quote, sales_payload
from test_internal_quote_summary import SNAPSHOT as BASE_SNAPSHOT, rows_by_key, section

SNAPSHOT = {**BASE_SNAPSHOT, "fx": {**BASE_SNAPSHOT["fx"], "rmb_usd": "6.63"}}


def material(name, category, price, tax=None, **extra):
    return {
        "item": name, "category": category, "quantity": 1, "unit_price_hkd": str(price),
        "unit_price_source_currency": "HKD",
        **({"tax_rate_percent": tax} if tax is not None else {}), **extra,
    }


def quote_materials(mode, engineering, packaging, snapshot=SNAPSHOT):
    payload = {
        **sales_payload(mode), "packaging_materials": packaging,
        "cartons": [{"item": "外箱", "length_in": 8, "width_in": 6, "height_in": 5, "qty_per_carton": 12}],
        "paper_price_factor": "2.75", "color_box_size_in": {"length": 7.25, "width": 5.25, "height": 4},
    }
    sections = []
    context = {}
    for department, data, keys in (
        ("engineering", {"materials": engineering}, ("hardware_hkd", "auxiliary_hkd")),
        ("sales", payload, ("packaging_material_hkd", "carton_hkd")),
    ):
        calc = calculate_section(department, data, snapshot, "TAX")
        assert calc["status"] == "valid", calc.get("warnings")
        sections.append(section(department, data, calc["totals"], calc["line_breakdown"]))
        context.update({key: Decimal(calc["totals"][key]) for key in keys})
    context["factory_price_hkd"] = sum(context.values())
    factory = "huakang-b" if mode == "component" else "huaxing"
    summary = _rr2_cost_summary(sections, context, snapshot, factory_id=factory)
    book = Workbook()
    _build_summary_sheet(book, make_quote(factory), sections, snapshot, summary, context)
    stream = BytesIO()
    book.save(stream)
    book.close()
    return summary, load_workbook(stream)


def evaluate(book):
    sheet = book["报价明细"]
    values = WorkbookValues(book)
    header = next(cell.row for cell in sheet["C"] if cell.value == "人民币外购件成本")
    return sheet, header, lambda addr: values.cell(sheet.title, addr)


@pytest.mark.parametrize("mode", ["ordinary", "detached", "component"])
def test_paper_and_untaxed_blister_keep_their_entered_points(mode):
    paper = material("拷贝纸", "auxiliary", ".017", "3.00", auxiliary_category="其他外购",
                     pricing_component_id="part", markup_override="1.15" if mode == "detached" else "")
    summary, book = quote_materials(mode, [paper], [material("透明吸塑罩", "blister", "1.16", "")])
    try:
        sheet, header, value = evaluate(book)
        taxes = rows_by_key(summary["t4"])
        assert rows_by_key(summary["t1"])["suction"]["value"] == "1.1600"
        assert taxes["suction6"]["amount_hkd"] == taxes["tax13b"]["amount_hkd"] == "0.0000"
        assert taxes["purchase_tax_3"]["amount_hkd"] == "0.0170"
        assert taxes["purchase_tax_3"]["rate_percent"] == "2.9100"
        assert summary["totals"]["total_deduction_hkd"] == "0.0005"
        for label, expected in (("拷贝纸", "¥3%"), ("透明吸塑罩", None)):
            rows = [c.row for c in sheet["C"] if str(c.value).startswith(label)]
            assert rows and all(sheet[f"A{r}"].value == expected for r in rows)
        assert sheet[f"G{header}"].value == "含税3%"
        assert value(f"G{header + 1}") == pytest.approx(.0291)
        assert value(f"J{header + 3}") == 0
        assert value(f"O{header + 3}") == pytest.approx(.017 * .0291)
        sheets, errors = serialize_workbook(book)
        assert not errors
        preview = {c["address"]: c["text"] for row in sheets[0]["rows"] for c in row["cells"]}
        assert preview[f"G{header + 1}"] == "2.91%"
        assert preview[f"O{header + 3}"] == "0.0005"
        assert value(f"P{header + 3}") == pytest.approx(float(summary["totals"]["after_deduction_cost_hkd"]), abs=.0001)
        assert value(f"D{header - 2}") == pytest.approx(float(summary["totals"]["after_deduction_profit_hkd"]), abs=.0001)
        assert value(f"E{header - 5}") == pytest.approx(float(rows_by_key(summary["t2"])["code_after"]["value"]), abs=.0001)
    finally:
        book.close()


@pytest.mark.parametrize("mode", ["ordinary", "detached", "component"])
def test_mixed_points_group_across_departments_without_changing_cost(mode):
    eng = [
        material("同名", "auxiliary", 4, 0, auxiliary_category="其他外购", pricing_component_id="part"),
        material("同名", "auxiliary", 5, 3, auxiliary_category="其他外购", pricing_component_id="part",
                 markup_override="1.11" if mode == "detached" else ""),
        material("镀件", "auxiliary", 7, "", auxiliary_category="电镀", pricing_component_id="part"),
        material("电池", "auxiliary", 8, 1, auxiliary_category="电池", pricing_component_id="part"),
        {"item": "螺丝", "category": "hardware", "quantity": 1, "unit_price_rmb": ".85",
         "tax_rate_percent": 3, "pricing_component_id": "part"},
    ]
    sales = [material("内卡", "color_box_inner_card", 10, 6),
             material("吸塑甲", "blister", 20, 13), material("吸塑乙", "blister", 30),
             material("拷贝纸", "other_purchase", 95, 3)]
    summary, book = quote_materials(mode, eng, sales)
    try:
        sheet, header, value = evaluate(book)
        taxes = rows_by_key(summary["t4"])
        assert {key: Decimal(taxes[key]["amount_hkd"]) for key in
                ("tax1", "purchase_tax_3", "suction6", "tax13b")} == {
                    "tax1": 8, "purchase_tax_3": 100, "suction6": 10, "tax13b": 21}
        assert rows_by_key(summary["t1"])["suction"]["value"] == "50.0000"
        assert summary["totals"]["total_deduction_hkd"] == "6.0042"
        assert value(f"O{header + 3}") == pytest.approx(6.0042)
        assert value(f"C{header + 1}") == pytest.approx(float(summary["totals"]["rmb_purchase_cost_hkd"]), abs=.0001)
        assert value(f"D{header + 1}") == pytest.approx(21)
        assert value(f"F{header + 3}") == pytest.approx(8 * .0099)
        assert value(f"J{header + 3}") == pytest.approx(10 * .06)
        assert not any(c.value == "吸塑类4%" for row in sheet for c in row)
    finally:
        book.close()


def test_additional_decimal_tax_points_and_frozen_rate_override():
    snapshot = {**SNAPSHOT, "tax_rates": {**SNAPSHOT["tax_rates"], "blister": ".04"}}
    summary, book = quote_materials("ordinary", [material("纸", "auxiliary", 100, 3)], [
        material("包材", "other_purchase", 100, 6), material("衬纸", "other_purchase", 100, ".5"),
        material("胶片", "blister", 100, 9)], snapshot)
    try:
        sheet, header, value = evaluate(book)
        assert any(c.value == "¥0.5%" for c in sheet["A"])
        assert summary["totals"]["total_deduction_hkd"] == "15.6700"
        assert value(f"O{header + 3}") == pytest.approx(15.67)
    finally:
        book.close()


@pytest.mark.parametrize("department,field,category", [
    ("engineering", "materials", "auxiliary"), ("sales", "packaging_materials", "blister"),
])
def test_reject_tax_points_above_100(department, field, category):
    with pytest.raises(CalculationInputError, match="税点不能大于 100%"):
        calculate_section(department, {field: [material("无效", category, 1, 101)]}, SNAPSHOT, "TAX")


@pytest.mark.parametrize("mode", ["ordinary", "detached", "component"])
def test_management_rounds_per_line_without_rounding_supplier_formulas(mode):
    eng = [{"item": f"辅料{i}", "category": "auxiliary", "auxiliary_category": "其他外购",
            "quantity": 1, "unit_price_rmb": "0.1", "tax_rate_percent": 13, "pricing_component_id": "part",
            "markup_override": "1.11" if mode == "detached" and i == 0 else ""} for i in range(40)]
    summary, book = quote_materials(mode, eng, [material("吸塑", "blister", 1)])
    try:
        sheet, header, value = evaluate(book)
        assert value(f"D{header + 1}") == pytest.approx(4.704)
        assert value(f"O{header + 3}") == pytest.approx(4.704 * .115)
        assert summary["totals"]["total_deduction_hkd"] == "0.5410"
        assert value(f"P{header + 3}") == pytest.approx(float(summary["totals"]["after_deduction_cost_hkd"]), abs=.0001)
        assert any(cell.value == "=0.1/$L$4" for cell in sheet["D"])
        sheets, errors = serialize_workbook(book)
        assert not errors
        assert len(sheets[0]["widths"]) == 18
    finally:
        book.close()


def test_small_frozen_rate_uses_percentage_points_once():
    snapshot = {**SNAPSHOT, "tax_rates": {"blister": ".0049"}}
    summary, book = quote_materials("ordinary", [material("纸", "auxiliary", 1)], [
        material("外购件", "other_purchase", 100, 6)], snapshot)
    try:
        _, header, value = evaluate(book)
        assert value(f"J{header + 1}") == pytest.approx(.0049)
        assert value(f"O{header + 3}") == pytest.approx(.49)
        assert summary["totals"]["total_deduction_hkd"] == "0.4900"
    finally:
        book.close()


def test_multiple_rates_and_detached_groups_fit_excel_formula_limit():
    eng = [material(f"物料{i}", "auxiliary", 1, i, markup_override="1.11") for i in range(1, 21)]
    summary, book = quote_materials("detached", eng, [material("吸塑", "blister", 1)])
    try:
        sheet, header, value = evaluate(book)
        assert max(len(c.value) for row in sheet for c in row if c.data_type == "f") < 8192
        assert value(f"O{header + 3}") == pytest.approx(float(summary["totals"]["total_deduction_hkd"]), abs=.00005)
    finally:
        book.close()


def test_issued_legacy_summary_keeps_its_original_category_basis():
    quote = make_quote("huaxing")
    quote.final_release_status = "issued"
    sales = section("sales", sales_payload("ordinary"), {}, [
        {"kind": "packaging_material", "category": "blister", "item": "旧吸塑",
         "amount_hkd": "10", "tax_rate_percent": "0"},
    ])
    summary = {
        "t1": [{"key": "suction", "value": "10"}],
        "t4": [{"key": "suction6", "label": "吸塑类6%", "rate_percent": "6", "amount_hkd": "10"}],
    }
    book = Workbook()
    try:
        _build_summary_sheet(book, quote, [sales], SNAPSHOT, summary, {"factory_price_hkd": 10})
        sheet, header, value = evaluate(book)
        row = next(c.row for c in sheet["C"] if str(c.value).startswith("旧吸塑"))
        assert sheet[f"A{row}"].value == "¥6%"
        assert value(f"J{header + 3}") == pytest.approx(.6)
    finally:
        book.close()
