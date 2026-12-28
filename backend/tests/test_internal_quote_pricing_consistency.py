"""Compare actual Excel formulas with the saved per-product pricing rules."""
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from app.services.internal_quote import _rr2_cost_summary
from app.services.internal_quote_alternative_export import _prices
from app.services.internal_quote_calculator import calculate_section
from app.services.internal_quote_excel import _build_summary_sheet, _pricing_entry_category
from app.services.internal_quote_history import HistorySource, _shared
from app.services.internal_quote_workbook_view import WorkbookValues
from test_internal_quote_excel_formula_links import _section, _find_row


def export(sales, groups, freight=0):
    snapshot = {"fx": {"rmb_hkd": ".85", "hkd_usd": "7.8"}}
    assembly = {"labor_base_hkd": 285, "groups": [
        {"production_qty": 100, "teams": 1, "total_persons": 1, "processes": [], **g} for g in groups
    ]}
    calc = calculate_section("assembly", assembly, snapshot, "TEST")
    assert calc["status"] == "valid"
    effective = Decimal(str(freight))
    context = {"indonesia_freight_hkd": effective,
               "assembly_hkd": Decimal(calc["totals"]["assembly_hkd"]),
               "packing_labor_hkd": Decimal(calc["totals"]["packaging_hkd"]),
               "factory_price_hkd": Decimal(calc["totals"]["total_hkd"]) + effective}
    sales = {"testing_fee_enabled": False, "freight_calc": {"enabled": False}, **sales}
    sections = [_section("sales", payload=sales), _section("assembly", payload=assembly, calculation=calc)]
    for section in sections:
        section.is_required = True
    customer = "JustPlay" if sales.get("pricing_mode") == "component" else "普通客"
    quote = SimpleNamespace(factory_id="huakang-b", product_name="测试", quote_no="IQ-TEST", customer=customer,
                            region_code="indonesia" if freight else "mainland", remark="")
    summary = _rr2_cost_summary(sections, context, snapshot, 5000, quote.factory_id, customer)
    book = Workbook()
    _build_summary_sheet(book, quote, sections, snapshot, summary, context, [])
    return book, summary["shipping_pricing"]


def test_history_uses_saved_classification_for_legacy_component_groups():
    groups = [{"name": "Backpack", "pricing_component_id": "b", "production_qty": 100, "total_persons": 1}]
    assembly = {"groups": groups}
    calc = calculate_section("assembly", assembly, {}, "TEST")
    assert calc["group_summaries"][0]["category"] == "assembly"
    source = HistorySource(SimpleNamespace(factory_id="huakang-b", customer="JustPlay"), [
        SimpleNamespace(department="assembly", is_required=True, payload_json=json.dumps(assembly),
                        calculation_json=json.dumps(calc)),
        SimpleNamespace(department="sales", is_required=True, payload_json='{"pricing_components":[{"id":"a"},{"id":"b"}]}'),
    ], [])
    assert "assembly" in source.component_sections("b")
    assert source.payloads["assembly"]["groups"][0]["category"] == "assembly"


@pytest.mark.parametrize("name", ["背包", "Backpack", "Doll 2-Pack", "包装机", "印尼运费", "附加税"])
@pytest.mark.parametrize("freight,tax", [(0, 0), (3.25, 0), (3.25, 1.57), (0, 1.57)])
def test_component_costs_follow_categories_and_direct_costs_are_counted_once(name, freight, tax):
    item = {"name": name, "category": "assembly", "pricing_component_id": "b"}
    packing = {"name": "通用工序", "category": "packaging"}
    assert not _shared("assembly", item) and _shared("assembly", packing)
    assert _pricing_entry_category({"label": name, "section": "assembly", "category": "assembly"}) == "装配工"
    assert _shared("assembly", {"name": "旧包装"})
    book, pricing = export({
        "pricing_mode": "component",
        "pricing_components": [{"id": "a", "name": "主体", "markup_x": 1.10},
                               {"id": "b", "name": "背包", "markup_x": 1.50}],
        "shipping": {"markup_x": 1.10, "packaging_markup_x": 1.20, "misc_ratio": 0},
        "additional_tax_hkd": tax,
    }, [item, packing], freight)
    try:
        assert pricing["pricing_groups"][1]["quoted_hkd"] == "4.2750"
        assert float(pricing["global_pricing"]["pricing_base_hkd"]) == pytest.approx(2.85 + tax)
        sheet = book["报价明细"]
        values = WorkbookValues(book)
        for label, amount in [("印尼运费", freight), ("附加税", tax)]:
            rows = [r for r in sheet if r[1].value == label]
            assert len(rows) == int(bool(amount))
            if amount:
                assert rows[0][0].value in ("", None)
                assert rows[0][3].value == amount
        assert not any(row[2].value == "主体未分配成本" for row in sheet)
        expected = 2.85 * 1.50 + freight * 1.10 + (2.85 + tax) * 1.20
        price_row = _find_row(sheet, 3, "按出厂货价核")
        assert values.cell(sheet.title, f"D{price_row}") == pytest.approx(expected)
        assert _prices(book)[0][1] == pytest.approx(expected)
        cost_row = _find_row(sheet, 14, "不含人工成本") + 1
        assert values.cell(sheet.title, f"N{cost_row}") == pytest.approx(freight + tax)
    finally:
        book.close()


@pytest.mark.parametrize("override", [1.35, 1.20])
@pytest.mark.parametrize("hidden", [(), (3000,), (10000,), (3000, 10000)])
def test_detached_rate_is_fixed_for_every_enabled_moq(override, hidden):
    tiers = [(3000, 1.30), (5000, 1.20), (10000, 1.10)]
    book, _ = export({"shipping": {"selected_markup_moq": 5000, "misc_ratio": .02, "markup_tiers": [
        {"moq": moq, "markup_x": rate, "include_in_output": moq not in hidden} for moq, rate in tiers
    ]}}, [{"name": "主体", "category": "assembly"},
          {"name": "配件", "category": "assembly", "total_persons": 2, "markup_override": override}])
    try:
        prices = _prices(book)
        assert [row[0] for row in prices] == [moq for moq, _ in tiers if moq not in hidden]
        for moq, amount, _, _ in prices:
            assert amount == pytest.approx((2.85 * dict(tiers)[moq] + 5.70 * override) / .98)
        sheet = book["报价明细"]
        row = _find_row(sheet, 3, "按出厂货价核")
        values = WorkbookValues(book)
        assert values.cell(sheet.title, f"D{row}") == pytest.approx((2.85 * 1.20 + 5.70 * override) / .98)
        labor = [values.cell(sheet.title, f"D{r[1].row}") for r in sheet if r[1].value == "装配工"]
        assert labor == pytest.approx([2.85, 0, 5.70])
    finally:
        book.close()


def test_ordinary_detached_labor_cannot_change_freight_or_tax_totals():
    book, _ = export({
        "shipping": {"markup_x": 1.2, "misc_ratio": 0},
        "additional_tax_hkd": 1.57,
    }, [{"name": "印尼运费", "category": "assembly", "markup_override": 1.35},
        {"name": "附加税", "category": "assembly", "markup_override": 1.45}], freight=3.25)
    try:
        sheet = book["报价明细"]
        values = WorkbookValues(book)
        cost_row = _find_row(sheet, 14, "不含人工成本") + 1
        assert values.cell(sheet.title, f"N{cost_row}") == pytest.approx(3.25 + 1.57)
        for _, amount, _, _ in _prices(book):
            assert amount == pytest.approx((3.25 + 1.57) * 1.20 + 2.85 * (1.35 + 1.45))
    finally:
        book.close()
