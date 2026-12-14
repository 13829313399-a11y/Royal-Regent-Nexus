"""Factory-scoped quotation deduction rules, shared by summary and output."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

SEWING_TAX_FACTORIES = frozenset({"huakang-c", "huakang-d"})
NON_TAX_CATEGORIES = frozenset({"carton", "material", "imp_mat", "dom_mat", "slush", "slush3"})
SEWING_TAX_CATEGORIES = {"sewing_hair": "sewing_hair", "sewhair13": "sewing_hair",
                         "sewing_clothes": "sewing_clothes", "sewcloth13": "sewing_clothes"}


def purchase_tax_percent(line: dict[str, Any]) -> Decimal:
    """A missing or zero material tax point never inherits a category rate."""
    try:
        points = Decimal(str(line.get("tax_rate_percent") or 0))
    except InvalidOperation:
        return Decimal(0)
    return points if points.is_finite() and 0 < points <= 100 else Decimal(0)


def tax_point_text(points: Decimal) -> str:
    return format(points.normalize(), "f")


def purchase_deduction_rate(rates: dict[str, Any], points: Decimal) -> Decimal:
    """Frozen rates are fractions. Other tax-inclusive prices use p/(100+p)."""
    key = "blister" if points == 6 else f"tax_{tax_point_text(points)}_percent"
    value = rates.get(key)
    if value not in (None, ""):
        return Decimal(str(value))
    if points == 6:
        return Decimal("0.06")
    return (points / (100 + points)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def deduction_excluded(category: str, factory_id: str = "") -> bool:
    return category in NON_TAX_CATEGORIES or (
        category in SEWING_TAX_CATEGORIES and factory_id not in SEWING_TAX_FACTORIES)


def sewing_deduction_rate(snapshot: dict[str, Any], category: str, factory_id: str = "") -> Decimal | None:
    if factory_id not in SEWING_TAX_FACTORIES:
        return None
    rates = snapshot.get("tax_rates") or {}
    value = rates.get(SEWING_TAX_CATEGORIES[category], "0.115")
    return Decimal(str(value if value not in (None, "") else "0.115"))
