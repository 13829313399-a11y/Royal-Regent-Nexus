"""A separate unit column names one unit; a paper specification may contain dimensions or scores."""
import pytest

from app.services.carton_opening_purchases import paper


def opening_paper(packaging_type, specification, dimension_unit):
    return paper(dict(packaging_type=packaging_type, paper_quality="A33", item_no="0010",
                      specification=specification, dimension_unit=dimension_unit, unit="张", currency="CNY",
                      ordered_quantity="8", received_quantity="2", unit_price="1"))[0]


@pytest.mark.parametrize(("kind", "specification", "unit", "saved_unit", "saved_spec"), [
    ("外箱", "20 × 16 × 10 mm", "MM", "mm", "20*16*10 mm"),
    ("平卡", "20 × 16", "英寸", "in", "20 × 16"),
    ("压线卡", "刀线 4+5+4，沿短边压线", "厘米", "cm", "刀线 4+5+4，沿短边压线"),
])
def test_opening_preserves_original_paper_and_single_declared_unit(kind, specification, unit, saved_unit, saved_spec):
    row = opening_paper(kind, specification, unit)
    assert (row.dimension_unit, row.specification) == (saved_unit, saved_spec)


@pytest.mark.parametrize(("unit", "specification"), [
    ("cm/mm", "20*16*10"),
    ("待核cm", "20*16*10"),
    ("mm", "20*16*10 cm"),
])
def test_opening_refuses_ambiguous_or_conflicting_units(unit, specification):
    with pytest.raises(ValueError, match="尺寸单位"):
        opening_paper("外箱", specification, unit)
