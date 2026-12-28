"""Display-only legacy dimensions and strict unit-marked unordered identity."""
import re

_UNIT_SUFFIX = re.compile(r"\s*(?:\[(cm|in|inch|inches|mm|ft|m)\]|(cm|inches|inch|in|mm|ft|m|英寸|英吋|厘米|公分|毫米|″|\"))$", re.IGNORECASE)
_ALIASES = {"inch": "in", "inches": "in", "英寸": "in", "英吋": "in", "″": "in", '"': "in", "厘米": "cm", "公分": "cm", "毫米": "mm"}


def specification_unit(specification: str | None) -> tuple[str | None, str]:
    text = (specification or "").strip()
    match = _UNIT_SUFFIX.search(text)
    if not match or (match.start() > 0 and match.group(0)[0].isalpha() and text[match.start() - 1].isalpha()):
        return None, text
    unit = (match.group(1) or match.group(2)).lower()
    return _ALIASES.get(unit, unit), text[:match.start()].strip()


def stock_line_units(db, factory, rows):
    """Read only the source line's recorded unit. Never invent a stock unit."""
    from sqlalchemy import select
    from app.models.carton_procurement import CartonOrder, CartonOrderLine

    ids = sorted({r.order_line_id for r in rows if r.order_line_id})
    units = {}
    for start in range(0, len(ids), 500):
        units.update(db.execute(select(CartonOrderLine.id, CartonOrderLine.dimension_unit)
            .join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id)
            .where(CartonOrder.factory_id == factory, CartonOrderLine.id.in_(ids[start:start + 500]))).all())
    return units


def dimension_unit_for_display(unit: str | None, specification: str | None) -> str:
    explicit = (unit or "").strip().lower()
    return _ALIASES.get(explicit, explicit) if explicit else (specification_unit(specification)[0] or "cm")


def specification_for_display(specification: str | None, unit: str | None) -> str:
    _, base = specification_unit(specification)
    display_unit = dimension_unit_for_display(unit, specification)
    return f"{base} {'inch' if display_unit == 'in' else display_unit}".strip()
