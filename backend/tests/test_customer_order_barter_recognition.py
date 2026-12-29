"""Synthetic Barter contract text preserves the observed OCR error shapes."""
from PIL import Image
import pytest

from app.services.huaxing_order_legacy import multi_po_parser as parser


@pytest.mark.parametrize("source,expected", [
    ("PLEASE APPLY DATE CODE WM88111RR-1026 TO BOTH ON PRODUCT", "WM88111RR-1026"),
    ("PLEASE APPLY DATE CODE WM8B111 RR–1O26TO BOTH ON PRODUCT", "WM88111RR-1026"),
    ("DATE CODE: RR-1 O 2 6 TO BOTH ON PRODUCT", "WM88111RR-1026"),
    ("DATE C0DE RR-1026", "WM88111RR-1026"),
    ("PLEASE APPLY DATE CODE WM88111RR-!?26TO BOTH ON PRODUCT", ""),
    ("PLEASE APPLY DATE CODE WM88111RR-/o 26 TO BOTH ON PRODUCT", ""),
    ("PLEASE APPLY DATE CODE WM88111RR-;0 2.4 TO BOTH ON PRODUCT", ""),
    ("DATE CODE WM88111RR-026 TO BOTH ON PRODUCT", ""),
    ("DATE CODE WM88111RR-10260 TO BOTH ON PRODUCT", ""),
    ("DATE CODE WM87111RR-1026 TO BOTH ON PRODUCT", ""),
    ("DATE CODE WM88111RR-1026\nDATE CODE WM88111RR-1126", ""),
])
def test_date_code_uses_only_unique_explicit_digits(source, expected):
    assert parser._barter_date_code(source, "88111") == expected


@pytest.mark.parametrize("product_line,cartons,quantity,amount", [
    ("88111 - SAMPLE TOY 100 PCS _12.3450/PCS - 1,234.50 一", 20, 100, 1234.5),
    ("88111 7 SAMPLE TOY 150 PCS 12.3450/PCS - 1,851.75", 30, 150, 1851.75),
    ("88111 SAMPLE TOY 200 PCS (12.3450/PCS, 2,469.00", 40, 200, 2469.0),
    ("88111 - SAMPLE TOY 250 PCS 12.3450/PCS _ 3,086.25", 50, 250, 3086.25),
])
def test_printed_financial_fields_survive_scan_markings(product_line, cartons, quantity, amount):
    line, warnings = parser._parse_barter_page(
        f"""PURCHASE CONTRACT CONTRACT #: TNT/F90701
DELIVERY :OCT 12, 2026
CUSTOMER :WAL-MART USA (0100000001)
{product_line}
({cartons} CTN)
5 PC PER MASTER
PLEASE APPLY DATE CODE WM88111RR-!?26TO BOTH ON PRODUCT & PACKAGING.
""",
        page_number=1, expected_contract=None, ocr_used=True,
    )
    assert line["quantity"] == quantity
    assert line["unit_price"] == 12.345
    assert line["amount"] == amount
    assert line["date_code"] == ""
    assert not warnings


@pytest.mark.parametrize("item_code", ["87292", "88292", "087292"])
def test_barter_uses_printed_item_even_when_description_is_shared(item_code):
    line, _ = parser._parse_barter_page(
        f"{item_code} AF QUICK DRAW 500 PCS 16.4000/PCS 8,200.00\n(100 CTN)\n5 PC PER MASTER",
        page_number=1, expected_contract=None, ocr_used=True,
    )
    assert line["item_code"] == item_code
    assert line["product_name_zh"] == "绿色发声枪"
    assert (line["quantity"], line["unit_price"], line["amount"]) == (500, 16.4, 8200)


def test_barter_does_not_guess_an_item_from_the_description_without_a_product_row():
    line, warnings = parser._parse_barter_page(
        "AF QUICK DRAW", page_number=1, expected_contract=None, ocr_used=True,
    )
    assert line["item_code"] == ""
    assert any("原单货号未能确认" in warning for warning in warnings)


@pytest.mark.parametrize('units,price,amount,cartons,pack,expected', [
    ('5,560', '16.4580', '91,506.48', 4142, '5', 5560),
    ('6,610', '16,4580', '+ 108, 787.38', 1822, '5', 6610),
    ('4,310', '16.4580', '一 80,808.78', 982, '&', 4910),
    ('5,560', '16.4580', '63,270.28', 4142, '5', None),
])
def test_scanned_cartons_cannot_invent_quantity_or_price(units, price, amount, cartons, pack, expected):
    line, warnings = parser._parse_barter_page(
        f"88111 SAMPLE {units} PCS {price}/PCS {amount}\n({cartons} CTN)\n{pack} PC PER MASTER",
        page_number=2, expected_contract=None, ocr_used=True)
    assert warnings and line['quantity'] == expected
    assert line['unit_price'] == (16.458 if expected else None)
    assert line['amount'] == (round(expected * 16.458, 2) if expected else None)


def test_barter_scan_needs_independent_readings_and_valid_upc():
    sample = '38292 PRODUCT 100 PCS 16.4580/PCS 1,645.80\nUPC: 0-22499-88292-9\nDATE CODE WM88292RR-0526'
    def sku(text, scanned=True):
        return parser._parse_barter_page(text, page_number=1, expected_contract=None,
                                         ocr_used=scanned)[0]['item_code']
    assert sku(sample) == '88292'
    assert sku(sample, False) == '38292'
    assert sku(sample.replace('-9\n', '-3\n')) == '38292'
    assert sku(sample.replace('WM88292', 'WM87292')) == '38292'
    assert sku(sample.replace('38292', '038292')) == '038292'


def test_barter_no_header_leakage_between_pages():
    from app.services.huaxing_order_legacy.multi_schedule import _line_values
    row = _line_values(dict(client='barter', po_number='TNT/F12345', customer_po='0001234567',
                            ship_date='2026-11-24'), dict(source_page=2))
    assert not row['po_number'] and not row['customer_po'] and not row['ship_date']


HEADER = """PURCHASE CONTRACT CONTRACT #: TNT/F90701
DELIVERY :OCT 12, 2026
CUSTOMER :WAL-MART USA (0100000001)
"""


@pytest.mark.parametrize("dense,expected_calls", [
    (HEADER, 1),
    (HEADER.replace("90701", "9O701"), 2),
    (HEADER.replace("0100000001", "O100000001"), 2),
    (HEADER.replace("0100000001", "0980000009"), 2),
    (HEADER.replace("OCT 12, 2026", "OCF 12, 2026"), 2),
    (HEADER + "CUSTOMER :WAL-MART USA (0100000002)", 2),
    ("MAXX PURCHASE ORDER 90701", 2),
])
def test_complete_barter_header_avoids_redundant_ocr_only_when_unambiguous(dense, expected_calls):
    calls = []

    class Engine:
        @staticmethod
        def image_to_string(image, **kwargs):
            calls.append(kwargs)
            return dense if len(calls) == 1 else "sparse fallback"

    with Image.new("RGB", (100, 100), "white") as image:
        result = parser._ocr_contract_page(Engine, image, "eng")
    assert len(calls) == expected_calls
    expected = dense if expected_calls == 1 else dense + "\nsparse fallback"
    assert result == expected
    assert calls[0]["timeout"] == 30
    if expected_calls == 2:
        assert calls[1]["timeout"] == 15
