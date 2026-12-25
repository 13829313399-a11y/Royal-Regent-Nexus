from __future__ import annotations

from copy import copy
import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.formula.translate import Translator
from openpyxl.formula.tokenizer import Tokenizer, TokenizerError
from openpyxl.drawing.image import Image as OpenpyxlImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.utils.units import pixels_to_EMU
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.worksheet.worksheet import Worksheet
from app.services.internal_quote_output_fields import SourceLabel, bind_source_label
from app.services.internal_quote_sewing import uses_sewing_quoted_price
from app.services.internal_quote_tax import deduction_excluded, purchase_tax_percent, tax_point_text
from PIL import Image as PillowImage, ImageOps

from app.models.internal_quote import (
    InternalQuote,
    InternalQuoteAttachment,
    InternalQuoteSection,
)
from app.schemas.internal_quote import SECTION_CODE_ORDER
from app.services.internal_quote_calculator import (
    DEFAULT_ASSEMBLY_LABOR_BASE_HKD,
    CalculationInputError,
    is_packaging_labor,
    resolve_justplay_carton_basis,
    resolve_justplay_packaging_inputs,
    resolve_sales_cartons,
)


P3_TEMPLATE_VERSION = "internal-quote-p3-v1"
P4_TEMPLATE_VERSION = "internal-quote-p4-v2"
WORKBOOK_LAYOUT_VERSION = "internal-quote-unified-desk-v50"
ENGINEERING_WORKBOOK_TEMPLATE_VERSION = "internal-quote-engineering-template-v2"
ENGINEERING_WORKBOOK_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "internal_quote_export_templates"
    / "工程资料模板.xlsx"
)
TEMPLATE_VERSION = P3_TEMPLATE_VERSION
STRUCTURED_DATA_SCHEMA_VERSION = "internal-quote-structured-data-v1"
STRUCTURED_DATA_CHUNK_SIZE = 30000
SECTION_ORDER = SECTION_CODE_ORDER
MOLDING_DETAIL_HEADERS = (
    "", "", "名称", "料型", "料重(G)", "料价(G)", "机型", "1出几套", "目标数", "啤工", "料金额",
)
from app.services.internal_quote_edu_bom import EDU_ROUTE_BY_MOQ, edu_route_key, is_edu
EDU_HIGHLIGHT = PatternFill("solid", fgColor="FFFF00")

NAVY = "17324D"
TEAL = "0F766E"
PALE_TEAL = "DFF4F1"
PALE_BLUE = "E8F1F8"
SLATE = "334155"
WHITE = "FFFFFF"
THIN = Side(style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

TEMPLATE_RED = "FF0000"
TEMPLATE_BLUE = "0000FF"
TEMPLATE_BLACK = "000000"
TEMPLATE_YELLOW = "FFF2CC"
TEMPLATE_ORANGE = "FCE4D6"
TEMPLATE_SKY = "DDEBF7"
TEMPLATE_GREEN = "E2F0D9"
TEMPLATE_GRAY = "E7E6E6"
TEMPLATE_THIN = Side(style="thin", color=TEMPLATE_BLACK)
TEMPLATE_MEDIUM = Side(style="medium", color=TEMPLATE_BLACK)
TEMPLATE_BORDER = Border(
    left=TEMPLATE_THIN,
    right=TEMPLATE_THIN,
    top=TEMPLATE_THIN,
    bottom=TEMPLATE_THIN,
)


def _json_object(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _safe_text(value: object) -> str:
    result = "" if value is None else str(value)
    if result.startswith(("=", "+", "-", "@")):
        return f"'{result}"
    return result


def _is_buzzbee_customer(value: object) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "", str(value or "").lower())
    return "buzzbee" in normalized


def _json_text(value: object) -> str:
    rendered = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return rendered[:32000]


def _canonical_json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _json_chunks(value: object) -> list[str]:
    rendered = _canonical_json_text(value)
    return [
        rendered[index:index + STRUCTURED_DATA_CHUNK_SIZE]
        for index in range(0, len(rendered), STRUCTURED_DATA_CHUNK_SIZE)
    ] or [""]


def _number(value: object) -> float | str:
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return ""


def _float_value(value: object, default: float = 0.0) -> float:
    parsed = _number(value)
    return parsed if isinstance(parsed, float) else default


def _dict_value(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list_of_dicts(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _section_payload(section: InternalQuoteSection | None) -> dict[str, Any]:
    payload = _json_object(section.payload_json) if section is not None else {}
    if section is not None and section.department == "electronic":
        from app.services.internal_quote_electronic import electronic_detail_payload
        payload = electronic_detail_payload(payload)
    if section is not None and section.department == "sales" and payload.get("pricing_mode") == "component":
        payload = {**payload, "cartons": resolve_sales_cartons(payload)}
    return payload


def _section_calculation(section: InternalQuoteSection | None) -> dict[str, Any]:
    return _json_object(section.calculation_json) if section is not None else {}


def _calculation_lines(section: InternalQuoteSection | None, kind: str | None = None) -> list[dict[str, Any]]:
    rows = _list_of_dicts(_section_calculation(section).get("line_breakdown", []))
    return [row for row in rows if row.get("kind") == kind] if kind else rows


def _molding_cost_lines(section: InternalQuoteSection | None) -> list[dict[str, Any]]:
    # Engineering quantity means mold sets, not finished-product usage. Only
    # the authoritative calculator supplies usage, loss and monetary inputs.
    if section is None or not getattr(section, "is_required", True) or getattr(section, "calculation_status", "valid") != "valid":
        return []
    if getattr(section, "status", "") == "not_applicable":
        return []
    return _calculation_lines(section, "injection")


def _rr2_values(summary: dict[str, Any], table: str) -> dict[str, float]:
    result: dict[str, float] = {}
    for row in _list_of_dicts(summary.get(table, [])):
        key = str(row.get("key") or "")
        if key:
            result[key] = _float_value(row.get("value"))
    return result


def _rr2_tax_rows(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("key")): row
        for row in _list_of_dicts(summary.get("t4", []))
        if row.get("key")
    }


def _material_label(raw_key: object) -> str:
    parts = [part.strip() for part in str(raw_key or "").split("|") if part.strip()]
    if not parts:
        return ""
    material = parts[0]
    grade = parts[1] if len(parts) > 1 else ""
    label = f"{grade}{material}" if grade else material
    return label if label.endswith("料") else f"{label}料"


def _reference_materials(snapshot: dict[str, Any]) -> list[tuple[str, float | str]]:
    source = snapshot.get("material_prices", {})
    rows: list[tuple[str, float | str]] = []
    if isinstance(source, dict):
        for key, value in source.items():
            if isinstance(value, dict):
                price = value.get("price_hkd_lb", value.get("price_hkd", value.get("price", "")))
                label = value.get("label") or _material_label(key)
            else:
                price = value
                label = _material_label(key)
            rows.append((_safe_text(label), _number(price)))
    elif isinstance(source, list):
        for value in _list_of_dicts(source):
            key = value.get("label") or f"{value.get('material', '')}|{value.get('grade', '')}"
            price = value.get("price_hkd_lb", value.get("price_hkd", value.get("price", "")))
            rows.append((_material_label(key), _number(price)))
    return rows


def _reference_machines(snapshot: dict[str, Any]) -> list[tuple[str, float | str]]:
    source = snapshot.get("machine_prices", [])
    rows: list[tuple[str, float | str]] = []
    if isinstance(source, dict):
        source = [{"machine_code": key, "shift_price_hkd": value} for key, value in source.items()]
    for value in _list_of_dicts(source):
        label = (
            value.get("machine_range")
            or value.get("range")
            or value.get("machine_name")
            or value.get("name")
            or value.get("machine_code")
            or value.get("code")
            or ""
        )
        price = value.get("shift_price_hkd", value.get("price_hkd", value.get("price", "")))
        rows.append((_safe_text(label), _number(price)))
    return rows


def _tax_rate(snapshot: dict[str, Any], key: str, default: float) -> float:
    return _float_value(_dict_value(snapshot.get("tax_rates", {})).get(key), default)


def _template_cell(
    sheet,
    row: int,
    column: int,
    value: object = None,
    *,
    bold: bool = False,
    color: str = TEMPLATE_BLACK,
    fill: str | None = None,
    horizontal: str = "center",
    vertical: str = "center",
    wrap_text: bool = True,
    size: int = 10,
    number_format: str | None = None,
    border: Border | None = TEMPLATE_BORDER,
    font_name: str = "宋体",
) -> None:
    cell = sheet.cell(row, column, value)
    bind_source_label(sheet, cell, value)
    cell.font = Font(name=font_name, size=size, bold=bold, color=color)
    cell.alignment = Alignment(
        horizontal=horizontal,
        vertical=vertical,
        wrap_text=wrap_text,
    )
    cell.border = border or Border()
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    if number_format:
        cell.number_format = number_format


def _percent_fraction(value: object) -> float:
    """Normalize persisted percent-points to an Excel percentage fraction."""

    numeric = _float_value(value)
    return numeric / 100 if abs(numeric) > 0.5 else numeric


def _template_style_range(
    sheet,
    min_row: int,
    max_row: int,
    min_column: int,
    max_column: int,
    *,
    fill: str | None = None,
    bold: bool = False,
    color: str = TEMPLATE_BLACK,
) -> None:
    for row in range(min_row, max_row + 1):
        for column in range(min_column, max_column + 1):
            _template_cell(
                sheet,
                row,
                column,
                sheet.cell(row, column).value,
                fill=fill,
                bold=bold,
                color=color,
            )


def _replace_border_sides(
    cell,
    *,
    left: Side | None = None,
    right: Side | None = None,
    top: Side | None = None,
    bottom: Side | None = None,
) -> None:
    current = cell.border
    cell.border = Border(
        left=current.left if left is None else left,
        right=current.right if right is None else right,
        top=current.top if top is None else top,
        bottom=current.bottom if bottom is None else bottom,
    )


def _apply_outline_border(
    sheet,
    min_row: int,
    max_row: int,
    min_column: int,
    max_column: int,
    side: Side,
) -> None:
    for column in range(min_column, max_column + 1):
        _replace_border_sides(sheet.cell(min_row, column), top=side)
        _replace_border_sides(sheet.cell(max_row, column), bottom=side)
    for row in range(min_row, max_row + 1):
        _replace_border_sides(sheet.cell(row, min_column), left=side)
        _replace_border_sides(sheet.cell(row, max_column), right=side)


def _apply_table_borders(
    sheet,
    min_row: int,
    max_row: int,
    min_column: int,
    max_column: int,
    *,
    outline: Side = TEMPLATE_MEDIUM,
) -> None:
    """Give every visible table cell a printable grid plus a clear outline."""

    if min_row > max_row or min_column > max_column:
        return
    for row in range(min_row, max_row + 1):
        for column in range(min_column, max_column + 1):
            sheet.cell(row, column).border = TEMPLATE_BORDER
    _apply_outline_border(
        sheet,
        min_row,
        max_row,
        min_column,
        max_column,
        outline,
    )


def _excel_column_pixels(width: float | None) -> int:
    """Approximate Excel column width in pixels using the OOXML convention."""

    value = 8.43 if width is None else max(float(width), 0.0)
    return int(value * 12) if value < 1 else int(value * 7 + 5)


def _excel_row_pixels(height: float | None) -> int:
    points = 15.0 if height is None else max(float(height), 0.0)
    return int(round(points * 96 / 72))


def _latest_product_image_attachment(
    attachments: list[InternalQuoteAttachment] | None,
    image_department: str = "product-image",
) -> InternalQuoteAttachment | None:
    candidates = [
        attachment
        for attachment in attachments or []
        if getattr(attachment, "department", "") == image_department
        and str(getattr(attachment, "content_type", "")).lower().startswith("image/")
        and bool(getattr(attachment, "content", b""))
    ]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda item: (
            str(getattr(item, "uploaded_at", "")),
            str(getattr(item, "id", "")),
        ),
    )


def _add_product_image_to_region(
    sheet,
    attachments: list[InternalQuoteAttachment] | None,
    *,
    min_row: int,
    max_row: int,
    min_column: int,
    max_column: int,
    image_department: str = "product-image",
) -> bool:
    """Fit the current product image into the blank block above carton data."""

    attachment = _latest_product_image_attachment(attachments, image_department)
    if attachment is None or min_row > max_row or min_column > max_column:
        return False

    region_width = sum(
        _excel_column_pixels(
            sheet.column_dimensions[get_column_letter(column)].width
        )
        for column in range(min_column, max_column + 1)
    )
    region_height = sum(
        _excel_row_pixels(sheet.row_dimensions[row].height)
        for row in range(min_row, max_row + 1)
    )
    padding = 8
    available_width = max(region_width - padding * 2, 1)
    available_height = max(region_height - padding * 2, 1)
    image_buffer = BytesIO()
    try:
        with PillowImage.open(BytesIO(attachment.content)) as source:
            normalized = ImageOps.exif_transpose(source)
            source_width, source_height = normalized.size
            if getattr(sheet.parent, "_quote_preview_images", False):
                # Two device pixels per display pixel also covers the table's 120% zoom.
                normalized.thumbnail((available_width * 2, available_height * 2))
            if normalized.mode not in {"RGB", "RGBA"}:
                normalized = normalized.convert("RGBA")
            normalized.save(image_buffer, format="PNG")
    except (OSError, ValueError):
        return False
    scale = min(
        available_width / source_width,
        available_height / source_height,
    )
    target_width = max(1, int(round(source_width * scale)))
    target_height = max(1, int(round(source_height * scale)))
    horizontal_offset = max((region_width - target_width) // 2, 0)
    vertical_offset = max((region_height - target_height) // 2, 0)

    image_buffer.seek(0)
    image = OpenpyxlImage(image_buffer)
    image.width = target_width
    image.height = target_height
    image.anchor = OneCellAnchor(
        _from=AnchorMarker(
            col=min_column - 1,
            colOff=pixels_to_EMU(horizontal_offset),
            row=min_row - 1,
            rowOff=pixels_to_EMU(vertical_offset),
        ),
        ext=XDRPositiveSize2D(
            cx=pixels_to_EMU(target_width),
            cy=pixels_to_EMU(target_height),
        ),
    )
    sheet.add_image(image)
    return True


def _positive_integer(value: object) -> int | None:
    numeric = _float_value(value)
    if numeric <= 0 or not numeric.is_integer():
        return None
    return int(numeric)


def _moq_label(value: object) -> str:
    moq = _positive_integer(value)
    if moq is None:
        return "MOQ"
    if moq % 1000 == 0:
        return f"MOQ{moq // 1000}K"
    return f"MOQ{moq:,}"


def _compact_number_label(value: object) -> str:
    numeric = _number(value)
    if not isinstance(numeric, float):
        return _safe_text(value)
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.4f}".rstrip("0").rstrip(".")


def _matched_reference_price_cell(
    candidates: list[tuple[str, float, str]],
    identifiers: Iterable[object],
    expected_price: object,
) -> str | None:
    normalized_identifiers = [
        re.sub(r"[^0-9A-Z\u3400-\u9FFF]", "", str(value or "").upper()).removesuffix("料")
        for value in identifiers
        if str(value or "").strip()
    ]
    expected = _float_value(expected_price)
    ranked: list[tuple[int, str]] = []
    for label, price, cell_reference in candidates:
        normalized_label = re.sub(
            r"[^0-9A-Z\u3400-\u9FFF]",
            "",
            label.upper(),
        ).removesuffix("料")
        score = sum(
            2
            for identifier in normalized_identifiers
            if identifier and identifier in normalized_label
        )
        if expected > 0 and abs(price - expected) <= max(0.000001, expected * 0.000001):
            score += 4
        if score:
            ranked.append((score, cell_reference))
    return max(ranked, default=(0, ""))[1] or None


def _molding_loss_weight_formula(line: dict[str, Any]) -> str | None:
    loss_rate = _float_value(line.get("loss_rate_percent"))
    loss_weight = _float_value(
        line.get("loss_weight_g", line.get("net_weight_g"))
    )
    net_weight = _float_value(line.get("net_weight_g"))
    if net_weight <= 0 and loss_weight > 0:
        divisor = 1 + loss_rate / 100
        net_weight = loss_weight / divisor if divisor > 0 else loss_weight
    if net_weight > 0:
        return (
            f"={format(net_weight, '.10g')}"
            f"*(1+{format(loss_rate, '.10g')}/100)"
        )
    return None


def _apply_molding_row_formulas(
    sheet: Worksheet,
    row_index: int,
    line: dict[str, Any],
    material_reference_cells: list[tuple[str, float, str]],
    machine_reference_cells: list[tuple[str, float, str]],
) -> None:
    weight_formula = _molding_loss_weight_formula(line)
    if weight_formula:
        sheet.cell(row_index, 5).value = weight_formula

    material_price_reference = _matched_reference_price_cell(
        material_reference_cells,
        (line.get("grade"), line.get("material"), line.get("material_type")),
        line.get("material_price_hkd_lb"),
    )
    material_price_hkd_lb = _float_value(line.get("material_price_hkd_lb"))
    material_price_hkd_g = _float_value(line.get("material_price_hkd_g"))
    material_cost_hkd = _float_value(line.get("material_cost_hkd"))
    if material_price_reference:
        sheet.cell(row_index, 6).value = f"={material_price_reference}/454"
    elif material_price_hkd_lb > 0:
        sheet.cell(row_index, 6).value = (
            f"={format(material_price_hkd_lb, '.10g')}/454"
        )
    elif material_price_hkd_g > 0:
        sheet.cell(row_index, 6).value = f"={format(material_price_hkd_g, '.10g')}"
    elif material_cost_hkd > 0 and weight_formula:
        sheet.cell(row_index, 6).value = (
            f"={format(material_cost_hkd, '.10g')}/E{row_index}"
        )
    sheet.cell(row_index, 6).number_format = "0.0000_ "

    machine_price_reference = _matched_reference_price_cell(
        machine_reference_cells,
        (line.get("machine_code"), line.get("machine_name")),
        line.get("machine_shift_price_hkd"),
    )
    machine_shift_price_hkd = _float_value(line.get("machine_shift_price_hkd"))
    sets = _float_value(line.get("sets", line.get("cavity")))
    target_output = _float_value(line.get("target_output"))
    molding_cost_hkd = _float_value(line.get("molding_cost_hkd"))
    if machine_price_reference:
        sheet.cell(row_index, 10).value = (
            f"={machine_price_reference}/I{row_index}/H{row_index}"
        )
    elif machine_shift_price_hkd > 0:
        sheet.cell(row_index, 10).value = (
            f"={format(machine_shift_price_hkd, '.10g')}"
            f"/I{row_index}/H{row_index}"
        )
    elif molding_cost_hkd > 0 and sets > 0 and target_output > 0:
        derived_shift_price = molding_cost_hkd * sets * target_output
        sheet.cell(row_index, 10).value = (
            f"={format(derived_shift_price, '.10g')}"
            f"/I{row_index}/H{row_index}"
        )
    elif molding_cost_hkd > 0:
        sheet.cell(row_index, 10).value = f"={format(molding_cost_hkd, '.10g')}"
    if line.get("labor_job_id") and line.get("labor_job_owner") is False:
        sheet.cell(row_index, 10).value = "=0"
    sheet.cell(row_index, 10).number_format = "0.0000_ "

    if sheet.cell(row_index, 6).value not in (None, ""):
        sheet.cell(row_index, 11).value = f"=E{row_index}*F{row_index}"
    elif material_cost_hkd > 0:
        sheet.cell(row_index, 11).value = f"={format(material_cost_hkd, '.10g')}"
    sheet.cell(row_index, 11).number_format = "0.000_ "

    # These two columns feed the finished-product cost, whereas the reference
    # prices and weight above remain per part. Match the calculator's quantity.
    quantity = _float_value(line.get("quantity"), 1.0)
    if quantity != 1:
        for column in (10, 11):
            cell = sheet.cell(row_index, column)
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.value = f"=({cell.value[1:]})*{format(quantity, '.10g')}"


def _purchase_source_lines(section: InternalQuoteSection | None) -> list[dict[str, Any]]:
    """Recover original supplier inputs without confusing derived currency prices.

    Saved calculations can predate source-price metadata. Pair the complete
    source sequence with calculated rows, never match duplicate item names alone.
    """
    code = getattr(section, "department", "")
    if section is None or getattr(section, "calculation_status", "valid") != "valid" or getattr(section, "is_required", True) is False:
        return []
    # Purchased materials use their saved inputs and do not depend on carton geometry.
    payload = _json_object(section.payload_json) if code == "sales" else _section_payload(section)
    kind, field = {
        "engineering": ("material", "materials"),
        "sales": ("packaging_material", "packaging_materials"),
        "electronic": ("electronic_component", "components"),
    }.get(code, ("", ""))
    if not kind:
        return []
    quick = code == "electronic" and payload.get("quote_mode") == "quick"
    sources: list[dict[str, Any]] = []

    def walk(rows, path, is_quick=False):
        for index, source in enumerate(rows or []):
            if not isinstance(source, dict):
                continue
            source_path = [*path, index]
            if code == "electronic" and not is_quick:
                walk(source.get("children"), [*source_path, "children"], is_quick)
            sources.append({**source, "_output_path": source_path})

    if code == "electronic" and "quote_groups" in payload:
        for index, group in enumerate(payload["quote_groups"]):
            group_key = "quick_quotes" if group.get("quote_mode") == "quick" else "components"
            walk(group.get(group_key), ["quote_groups", index, group_key], group_key == "quick_quotes")
    else:
        key = "quick_quotes" if quick else field
        walk(payload.get(key), [key], quick)
    lines = _calculation_lines(section, kind)
    paired = len(sources) == len(lines) and all(
        _plain_text(source.get("item")) == _plain_text(line.get("item"))
        for source, line in zip(sources, lines)
    )
    result = []
    next_formula_row = 2
    for index, line in enumerate(lines):
        entry = {**line, "section": code, "label": line.get("item", ""), "source_line_index": index,
                 "amount_hkd": line.get("amount_hkd", line.get("line_hkd", 0))}
        if code == "engineering" and line.get("resin_processing_formula"):
            entry["formula_sheet_row"] = next_formula_row
            next_formula_row += 1
        if paired:
            entry["source_path"] = sources[index]["_output_path"]
        if paired and "quote_groups" not in payload:
            source = sources[index]
            entry.update(specification=source.get("specification", source.get("spec", line.get("specification", ""))),
                         quantity=1 if quick else source.get("quantity", line.get("quantity")),
                         unit=source.get("unit", line.get("unit", "")))
            if code == "electronic" or line.get("category") == "hardware":
                currency = "RMB" if "unit_price_rmb" in source or line.get("category") == "hardware" else "HKD"
            else:
                currency = str(line.get("unit_price_source_currency") or source.get("unit_price_source_currency") or
                               ("RMB" if source.get("unit_price_rmb") not in (None, "") else "HKD")).upper()
            price = source.get(f"unit_price_{currency.lower()}")
            if price not in (None, ""):
                entry.update(source_unit_price=price, unit_price_source_currency=currency,
                             quantity=1 if quick else source.get("quantity", 0),
                             loss_rate=1 if code == "electronic" else source.get("loss_rate", 1))
        if entry.get("source_unit_price") is None:
            currency = str(entry.get("unit_price_source_currency") or "")
            price = entry.get(f"base_unit_price_{currency.lower()}")
            if currency in {"RMB", "HKD"} and price not in (None, ""):
                entry["source_unit_price"] = price
        result.append(entry)
    return result


def _purchase_pricing_entries(entries, sections) -> list[dict[str, Any]]:
    remaining = [line for section in sections for line in _purchase_source_lines(section)
                 if _float_value(line.get("amount_hkd")) > 0]
    result = []
    for entry in entries:
        match = next((line for line in remaining
                      if line.get("section") == entry.get("section")
                      and line.get("kind") == entry.get("kind")
                      and (not entry.get("electronic_quote_id") or line.get("electronic_quote_id") == entry.get("electronic_quote_id"))
                      and (not entry.get("pricing_component_id") or line.get("pricing_component_id") == entry.get("pricing_component_id"))
                      and (_plain_text(line.get("label")) or {"electronic": "电子", "engineering": "工程采购", "sales": "包装材料"}.get(line.get("section")))
                      == _plain_text(entry.get("label"))), None)
        if match is not None:
            remaining.remove(match)
            enriched = {**match, **entry}
            if (entry.get("kind") in {"material", "packaging_material"} and "tax_rate_percent" in entry
                    and _float_value(entry.get("formula_allocation_factor")) == 1):
                enriched["amount_hkd"] = match["amount_hkd"]
            if abs(_float_value(entry.get("amount_hkd")) - _float_value(match.get("amount_hkd"))) < 0.00005:
                # Four-decimal snapshot rounding is not a supplier surcharge.
                enriched["formula_allocation_factor"] = 1
            result.append(enriched)
        else:
            result.append(entry)
    return result


def _purchase_detail_label(entry: dict[str, Any], fallback: str = "") -> str:
    name = _plain_text(entry.get("label") or entry.get("item")) or fallback
    if entry.get("kind") not in {"material", "packaging_material", "electronic_component"}:
        result = _safe_text(name)
        return SourceLabel(result, entry["section"], entry["source_path"]) if entry.get("source_path") is not None and entry.get("section") else result
    specification = _plain_text(entry.get("specification") or entry.get("spec"))
    if specification and specification not in name:
        name = f"{specification} {name}".strip()
    quantity = entry.get("quantity")
    if quantity not in (None, ""):
        unit = _plain_text(entry.get("unit")) or "pcs"
        name += f"（{_compact_number_label(_float_value(quantity))}{unit}）"
    result = _safe_text(name)
    if entry.get("source_path") is not None and entry.get("section"):
        return SourceLabel(result, entry["section"], entry["source_path"])
    return result


def _buzzbee_unit_expression(row, inputs_sheet="", fx_sheet=""):
    return f"{inputs_sheet}$D${row}/454*{inputs_sheet}$E${row}+{inputs_sheet}$F${row}/{fx_sheet}$L$4"


def _pricing_entry_amount(entry: dict[str, Any]) -> object:
    if entry.get("quote_amount_adopted"):
        return _float_value(entry.get("amount_hkd"))
    if "formula_sheet_row" in entry:
        row = entry["formula_sheet_row"]
        ref = "'外购计价'!"
        formula = f"=({_buzzbee_unit_expression(row, inputs_sheet=ref)})*{ref}$G${row}*{ref}$H${row}"
        factor = _float_value(entry.get("formula_allocation_factor"), 1.0)
        return formula if factor == 1 else f"{formula}*{factor:.15g}"
    if entry.get("source_unit_price") not in (None, "") and entry.get("quantity") not in (None, ""):
        price = _float_value(entry["source_unit_price"])
        formula = f"={format(price, '.15g')}"
        if entry.get("unit_price_source_currency") == "RMB":
            formula += "/$L$4"
        for field in ("quantity", "loss_rate", "formula_allocation_factor"):
            factor = _float_value(entry.get(field), 1.0)
            if abs(factor - 1.0) >= 0.000000000001:
                formula += f"*{format(factor, '.15g')}"
        return price if formula == f"={format(price, '.15g')}" else formula
    if str(entry.get("section") or "") != "assembly":
        return _float_value(entry.get("amount_hkd"))
    if str(entry.get("kind") or "") not in {
        "assembly_process",
        "assembly_manual_total",
    }:
        return _float_value(entry.get("amount_hkd"))

    persons = _float_value(entry.get("persons", entry.get("total_persons")))
    teams = _float_value(entry.get("teams"), 1.0)
    production_qty = _float_value(entry.get("production_qty"))
    if persons <= 0 or teams <= 0 or production_qty <= 0:
        return _float_value(entry.get("amount_hkd"))

    formula = f"={_compact_number_label(persons)}*$M$4"
    if abs(teams - 1.0) >= 0.0000001:
        formula += f"*{_compact_number_label(teams)}"
    formula += f"/{_compact_number_label(production_qty)}"
    allocation_factor = _float_value(entry.get("formula_allocation_factor"), 1.0)
    if allocation_factor > 0 and abs(allocation_factor - 1.0) >= 0.0000001:
        formula += f"*{format(allocation_factor, '.10g')}"
    return formula


def _pricing_entry_category(entry: dict[str, Any]) -> str:
    section_code = str(entry.get("section") or "")
    kind = str(entry.get("kind") or "")
    category = str(entry.get("category") or "")
    auxiliary = str(entry.get("auxiliary_category") or "")
    label = _safe_text(entry.get("label"))
    if kind == "carton":
        return "纸箱"
    if section_code == "engineering":
        if category == "hardware":
            return "五金"
        if category == "packaging":
            return "包装材料"
        return auxiliary or "其他外购"
    if section_code == "electronic":
        return "电子"
    if section_code == "painting":
        if kind == "painting_quick_labor":
            return "喷油工"
        return "油漆" if "paint" in kind or "漆" in label else "喷油工"
    if section_code == "slush":
        return "搪胶"
    if section_code == "hair":
        return "车发"
    if section_code == "sewing":
        return "车发" if category == "hair" else "车衣"
    if section_code == "assembly":
        return "包装人工" if is_packaging_labor(category, label) else "装配工"
    if section_code == "sales":
        return {
            "blister": "吸塑",
            "color_box_inner_card": "彩盒/内卡",
            "leaflet_manual": "利宝/说明书",
        }.get(category, "包装材料")
    return label or "其他成本"


def _uses_line_tax(quote: InternalQuote, summary: dict[str, Any]) -> bool:
    # Issued snapshots from before line taxation retain their original basis.
    return getattr(quote, "final_release_status", "") != "issued" or summary.get("purchase_tax_basis") == "line"


def _pricing_entry_tax_tag(entry: dict[str, Any], *, line_tax: bool = True) -> str:
    if entry.get("kind") in {"justplay_fixed_packaging", "customer_supplied_material", "indonesia_freight"}:
        return ""
    category = _pricing_entry_category(entry)
    if line_tax and (
        (entry.get("section") == "engineering" and entry.get("kind") == "material" and category != "五金")
        or (entry.get("section") == "sales" and entry.get("kind") == "packaging_material")
    ):
        points = purchase_tax_percent(entry)
        return f"¥{tax_point_text(points)}%" if points else ""
    if category == "电镀":
        return "¥1%"
    if category == "搪胶":
        return ""
    if category == "吸塑":
        return "¥6%"
    if category in {"料价", "啤工", "喷油工", "装配工", "包装人工", "车衣", "车发", "纸箱"}:
        return ""
    return "¥13%"


def _pricing_entry_summary_category(entry: dict[str, Any]) -> str:
    """Return the stable category used by the original management summary.

    Detached multiplier and JustPlay component rows keep their item label in
    column C, while column B must remain one of the established summary
    categories so the visible ``SUMIF`` formulas can aggregate every segment.
    """

    category = _pricing_entry_category(entry)
    section_code = str(entry.get("section") or "")
    if category == "包装人工":
        return "装配工"
    if category == "包装材料":
        return "其他外购"
    if category == "利宝":
        return "利宝/说明书"
    if section_code == "engineering" and category not in {
        "纸箱",
        "五金",
        "吸塑",
        "彩盒/内卡",
        "电池",
        "利宝/说明书",
        "电镀",
        "其他外购",
    }:
        return "其他外购"
    return category


def _ordinary_department_summary_entries(entries: list[dict[str, Any]], *, keep_pricing_segments: bool = True) -> list[dict[str, Any]]:
    """Collapse supplier quotes, keeping independent pricing segments intact."""
    result: list[dict[str, Any]] = []
    grouped: dict[tuple, dict[str, Any]] = {}
    for entry in entries:
        section = entry.get("section")
        if section not in {"electronic", "sewing"}:
            result.append(entry)
            continue
        label = "电子" if section == "electronic" else _plain_text(entry.get("label")) or "车衣"
        markup = _float_value(entry.get("markup_override")) if keep_pricing_segments else None
        key = (section, label, entry.get("category"), entry.get("pricing_component_id"), markup)
        if section == "electronic":
            key = (section, label, entry.get("pricing_component_id"), markup)
        if key not in grouped:
            # Do not carry a single material's unit price or quantity into a
            # supplier/product total. Saved pricing amounts include overhead.
            grouped[key] = {"section": section, "kind": "department_summary", "label": label,
                            "category": entry.get("category", ""), "amount_hkd": 0.0}
            result.append(grouped[key])
        grouped[key]["amount_hkd"] += _float_value(entry.get("amount_hkd"))
    return result


def _assembly_group_detail_rows(
    section: InternalQuoteSection | None,
    expected_total: object,
) -> list[tuple[str, str, str, object]]:
    if section is None or section.calculation_status != "valid":
        return []
    summaries = _list_of_dicts(
        _section_calculation(section).get("group_summaries", [])
    )
    if not summaries:
        return []

    rows: list[tuple[str, str, str, object]] = []
    calculated_total = 0.0
    for index, summary in enumerate(summaries, start=1):
        category = str(summary.get("category") or "assembly").strip().lower()
        if category not in {"assembly", "packaging"}:
            return []
        amount = _float_value(summary.get("amount_hkd_pcs"))
        if amount < 0:
            return []
        calculated_total += amount

        raw_group = str(summary.get("group") or "").strip()
        prefix = "包装" if category == "packaging" else "组装"
        if not raw_group:
            group_label = f"{prefix}{index}"
        elif raw_group.startswith(prefix) or (
            category == "assembly" and raw_group.startswith("装配")
        ):
            group_label = raw_group
        else:
            group_label = f"{prefix}{raw_group}"
        description = (
            f"{group_label}（{_compact_number_label(summary.get('total_persons'))}人/"
            f"{_compact_number_label(summary.get('standard_work_hours'))}h/"
            f"{_compact_number_label(summary.get('production_qty'))}）"
        )
        persons = _float_value(summary.get("total_persons"))
        teams = _float_value(summary.get("teams"), 1.0)
        production_qty = _float_value(summary.get("production_qty"))
        if persons <= 0 or teams <= 0 or production_qty <= 0:
            return []
        formula = f"={_compact_number_label(persons)}*$M$4"
        if abs(teams - 1.0) >= 0.0000001:
            formula += f"*{_compact_number_label(teams)}"
        formula += f"/{_compact_number_label(production_qty)}"
        if summary.get("quote_amount_adopted"):
            formula = amount
        from app.services.internal_quote_output_fields import SourceLabel
        rows.append(("", "装配工", SourceLabel(description, "assembly", summary.get("source_path", ["groups", index - 1])), formula))

    expected = _float_value(expected_total)
    tolerance = max(0.001, 0.0001 * len(rows))
    return rows if abs(calculated_total - expected) <= tolerance else []


def _shipping_markup_tiers(
    shipping: dict[str, Any],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in _list_of_dicts(shipping.get("markup_tiers", [])):
        if source.get("include_in_output", True) is False:
            continue
        moq = _positive_integer(source.get("moq"))
        markup = _float_value(source.get("markup"), _float_value(source.get("markup_x")))
        if moq is None or markup <= 0:
            continue
        rows.append(
            {
                "moq": moq,
                "markup": markup,
                "is_active": bool(source.get("is_active")),
            }
        )
    if not rows:
        rows = [
            {
                "moq": _positive_integer(shipping.get("active_markup_moq")) or 10000,
                "markup": _float_value(shipping.get("markup"), 1.2),
                "is_active": True,
            }
        ]
    rows.sort(key=lambda row: int(row["moq"]))
    if not any(bool(row["is_active"]) for row in rows):
        active_moq = _positive_integer(shipping.get("active_markup_moq"))
        selected = next((row for row in rows if row["moq"] == active_moq), rows[-1])
        selected["is_active"] = True
    return rows


def _testing_fee_values(
    sales_section: InternalQuoteSection | None,
    sales_payload: dict[str, Any],
) -> tuple[float, list[dict[str, object]]]:
    if sales_payload.get("testing_fee_enabled", True) is False:
        return 0.0, []
    totals = _dict_value(_section_calculation(sales_section).get("totals", {}))
    total_usd = _float_value(
        totals.get(
            "testing_fee_total_usd",
            sales_payload.get("testing_fee_total_usd"),
        )
    )
    rows = _list_of_dicts(totals.get("testing_fee_tiers", []))
    if not rows:
        raw_moqs = sales_payload.get("testing_fee_moqs")
        if not isinstance(raw_moqs, list):
            legacy_moq = sales_payload.get("testing_fee_moq")
            raw_moqs = [] if legacy_moq in (None, "") else [legacy_moq]
        rows = [
            {
                "moq": value,
                "unit_price_usd": (
                    total_usd / moq
                    if (moq := _positive_integer(value)) is not None
                    else 0
                ),
            }
            for value in raw_moqs
        ]
    result: list[dict[str, object]] = []
    seen: set[int] = set()
    for source in rows:
        moq = _positive_integer(source.get("moq"))
        if moq is None or moq in seen:
            continue
        seen.add(moq)
        result.append(
            {
                "moq": moq,
                "unit_price_usd": _float_value(
                    source.get("unit_price_usd"),
                    total_usd / moq if total_usd else 0.0,
                ),
            }
        )
    result.sort(key=lambda row: int(row["moq"]))
    return total_usd, result


def _dimensions(value: object) -> tuple[float | str, float | str, float | str]:
    source = _dict_value(value)
    return (
        _number(source.get("length", source.get("length_cm", ""))),
        _number(source.get("width", source.get("width_cm", ""))),
        _number(source.get("height", source.get("height_cm", ""))),
    )


def _dimension_unit(value: object) -> str:
    return "cm" if str(value or "").strip().lower() == "cm" else "inch"


def _inch_value_for_unit(value: object, unit: str) -> float | str:
    parsed = _number(value)
    if not isinstance(parsed, float):
        return ""
    return round(parsed * 2.54, 4) if unit == "cm" else parsed


def _dimensions_for_unit(value: object, unit: str) -> tuple[float | str, float | str, float | str]:
    return tuple(_inch_value_for_unit(item, unit) for item in _dimensions(value))


def _plain_text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _positive_number(value: object, fallback: float = 0.0) -> float:
    parsed = _float_value(value, fallback)
    return parsed if parsed > 0 else fallback


def _split_engineering_mold_part_names(value: object) -> list[str]:
    source = _plain_text(value).replace("／", "/")
    if not source:
        return []
    tokens: list[str] = []
    token_start, bracket_depth = 0, 0
    for offset, character in enumerate(source):
        if character in "（(【[":
            bracket_depth += 1
        elif character in "）)】]":
            bracket_depth = max(0, bracket_depth - 1)
        elif character == "/" and bracket_depth == 0:
            token = source[token_start:offset].strip()
            if token:
                tokens.append(token)
            token_start = offset + 1
    if final_token := source[token_start:].strip():
        tokens.append(final_token)
    result: list[str] = []
    opposites = {"前": "后", "后": "前", "左": "右", "右": "左"}
    index = 0
    while index < len(tokens):
        part = tokens[index]
        left = re.fullmatch(r"(.*?)([前后左右])([^前后左右]*)", part)
        right = re.fullmatch(r"(.*?)([前后左右])([^前后左右]*)", tokens[index + 1]) if index + 1 < len(tokens) else None
        if (
            left and right and opposites[left[2]] == right[2]
            and (not left[1] or not right[1] or left[1] == right[1])
            and (not left[3] or not right[3] or left[3] == right[3])
            and not re.search(r"前后|左右", left[1] + right[1])
        ):
            prefix, suffix = left[1] or right[1], left[3] or right[3]
            result.extend((f"{prefix}{left[2]}{suffix}", f"{prefix}{right[2]}{suffix}"))
            index += 2
            continue
        pairs = re.findall(r"左右|前后", part)
        if len(pairs) == 1:
            pair = pairs[0]
            result.extend((part.replace(pair, pair[0], 1), part.replace(pair, pair[1], 1)))
        else:
            result.append(part)
        index += 1
    return result


def _engineering_mold_parts(mold: dict[str, Any]) -> list[dict[str, Any]]:
    saved_parts = _list_of_dicts(mold.get("parts", []))
    if saved_parts:
        return [
            {
                **part,
                "name": _plain_text(part.get("name") or part.get("item")),
                "color": _plain_text(part.get("color")),
                "process": _plain_text(part.get("process")),
                "process_unit_price_hkd": _positive_number(
                    part.get("process_unit_price_hkd")
                ),
                "unit_net_weight_g": _positive_number(
                    part.get("unit_net_weight_g", part.get("net_weight_g"))
                ),
                "output_count": _positive_number(part.get("output_count"), 0.0 if mold.get("molding_profile") == "huadeng_parts_v1" else 1.0),
                "quantity": _positive_number(part.get("quantity"), 0.0 if mold.get("molding_profile") == "huadeng_parts_v1" else 1.0),
            }
            for part in saved_parts
        ]
    source_name = mold.get("item") or mold.get("name") or mold.get("chinese_name")
    return [
        {
            "name": name,
            "color": "",
            "process": "",
            "process_unit_price_hkd": 0.0,
            "unit_net_weight_g": 0.0,
            "output_count": 1.0,
            "quantity": 1.0,
        }
        for name in _split_engineering_mold_part_names(source_name)
    ]


def _match_key(value: object) -> str:
    return re.sub(r"\s+", "", _plain_text(value)).casefold()


def _mold_material_label(
    mold: dict[str, Any],
    injection: dict[str, Any] | None,
) -> str:
    source = injection or {}
    material = _plain_text(source.get("material") or mold.get("material"))
    grade = _plain_text(source.get("grade") or mold.get("material_type"))
    if material and grade and _match_key(material) not in _match_key(grade):
        return f"{material}-{grade}"
    return grade or material


def _engineering_company_name(quote: InternalQuote) -> str:
    if _match_key(getattr(quote, "factory_id", "")) == "huaxing":
        return "华兴玩具制品(河源)有限公司"
    return (
        _plain_text(getattr(quote, "workshop_name", ""))
        or _plain_text(getattr(quote, "factory_id", ""))
        or "工程资料"
    )


def _merge_and_style(
    sheet,
    cell_range: str,
    value: object = None,
    *,
    bold: bool = False,
    color: str = TEMPLATE_BLACK,
    fill: str | None = None,
    horizontal: str = "center",
    size: int = 10,
) -> None:
    cells = sheet[cell_range]
    for row in cells:
        for cell in row:
            _template_cell(
                sheet,
                cell.row,
                cell.column,
                None,
                bold=bold,
                color=color,
                fill=fill,
                horizontal=horizontal,
                size=size,
            )
    sheet.merge_cells(cell_range)
    top_left = cells[0][0]
    top_left.value = value


def _merge_molding_labor_jobs(sheet, lines: list[dict[str, Any]], start_row: int) -> None:
    """Merge contiguous runs only: a transfer row must never be swallowed."""
    index = 0
    while index < len(lines):
        job = lines[index].get("labor_job_id")
        end = index + 1
        while job and end < len(lines) and lines[end].get("labor_job_id") == job:
            end += 1
        if job and end - index > 1:
            sheet.merge_cells(start_row=start_row + index, end_row=start_row + end - 1,
                              start_column=10, end_column=10)
        index = end


def _engineering_mold_groups(
    engineering_payload: dict[str, Any],
    molding_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    molds = _list_of_dicts(engineering_payload.get("molds", []))
    injections = _list_of_dicts(molding_payload.get("injection_lines", []))
    used_injections: set[int] = set()
    groups: list[dict[str, Any]] = []

    for mold_index, mold in enumerate(molds):
        mold_no_key = _match_key(mold.get("mold_no"))
        item_key = _match_key(
            mold.get("item") or mold.get("name") or mold.get("chinese_name")
        )
        matched: list[tuple[int, dict[str, Any]]] = []
        run_ids = {f"{mold.get('mold_id')}/edu/{run['id']}" for run in mold.get('edu_runs', [])}
        for injection_index, injection in enumerate(injections):
            if injection_index in used_injections:
                continue
            if mold.get("mold_id") and injection.get("engineering_mold_id"):
                if mold["mold_id"] == injection["engineering_mold_id"] or injection["engineering_mold_id"] in run_ids:
                    matched.append((injection_index, injection))
                    used_injections.add(injection_index)
                continue
            injection_mold_no = _match_key(injection.get("mold_no"))
            injection_item = _match_key(injection.get("item") or injection.get("name"))
            if (
                (mold_no_key and injection_mold_no == mold_no_key)
                or (
                    not mold_no_key
                    and item_key
                    and injection_item == item_key
                )
            ):
                matched.append((injection_index, injection))
                used_injections.add(injection_index)

        parts = _engineering_mold_parts(mold)
        if not parts:
            parts = [
                {
                    "name": _plain_text(
                        mold.get("item")
                        or mold.get("name")
                        or mold.get("chinese_name")
                    ),
                    "color": "",
                    "process": "",
                    "process_unit_price_hkd": 0.0,
                    "unit_net_weight_g": 0.0,
                    "output_count": 1.0,
                    "quantity": 1.0,
                }
            ]
        groups.append(
            {
                "mold": mold,
                "injections": [row for _, row in matched],
                "parts": parts,
                "fallback_mold_no": f"M{mold_index + 1:02d}",
            }
        )

    unmatched_groups: dict[str, list[dict[str, Any]]] = {}
    unmatched_order: list[str] = []
    for injection_index, injection in enumerate(injections):
        if injection_index in used_injections:
            continue
        group_key = _match_key(injection.get("mold_no")) or f"row-{injection_index}"
        if group_key not in unmatched_groups:
            unmatched_groups[group_key] = []
            unmatched_order.append(group_key)
        unmatched_groups[group_key].append(injection)

    for group_key in unmatched_order:
        group_injections = unmatched_groups[group_key]
        first = group_injections[0]
        parts: list[dict[str, Any]] = []
        for injection in group_injections:
            names = _split_engineering_mold_part_names(
                injection.get("item") or injection.get("name")
            ) or [""]
            for name in names:
                parts.append(
                    {
                        "name": name,
                        "color": _plain_text(injection.get("color")),
                        "process": "",
                        "process_unit_price_hkd": 0.0,
                        "unit_net_weight_g": 0.0,
                        "output_count": _positive_number(
                            injection.get("output_count"), 1.0
                        ),
                        "quantity": _positive_number(
                            injection.get("quantity"), 1.0
                        ),
                    }
                )
        groups.append(
            {
                "mold": {
                    "item": first.get("item", ""),
                    "mold_no": first.get("mold_no", ""),
                    "color": first.get("color", ""),
                    "material": first.get("material", ""),
                    "material_type": first.get("grade", ""),
                    "cavity": first.get("cavity", ""),
                    "quantity": first.get("sets", 1),
                    "net_weight_g": first.get("net_weight_g", 0),
                    "machine_code": first.get("machine_code", ""),
                    "target_output": first.get("target_output", 0),
                    "remark": first.get("remark", ""),
                },
                "injections": group_injections,
                "parts": parts,
                "fallback_mold_no": f"M{len(groups) + 1:02d}",
            }
        )
    return groups


def _matching_injection_for_part(
    part: dict[str, Any],
    injections: list[dict[str, Any]],
    part_index: int,
    *, strict: bool = False,
) -> dict[str, Any]:
    if part.get("part_id"):
        for injection in injections:
            if injection.get("engineering_part_id") == part["part_id"]:
                return injection
    if strict:
        return {}
    part_key = _match_key(part.get("name"))
    if part_key:
        for injection in injections:
            if _match_key(injection.get("item") or injection.get("name")) == part_key:
                return injection
    if not injections:
        return {}
    if len(injections) == 1:
        return injections[0]
    return injections[min(part_index, len(injections) - 1)]


def _format_dimension(value: object) -> str:
    parsed = _number(value)
    if not isinstance(parsed, float):
        return ""
    return f"{parsed:g}"


def _purchase_list_rows(
    engineering_payload: dict[str, Any],
    sales_payload: dict[str, Any],
    electronic_payload: dict[str, Any],
    electronic_selection: set[str] | None = None,
) -> list[tuple[object, ...]]:
    result: list[tuple[object, ...]] = []
    for material in _list_of_dicts(engineering_payload.get("materials", [])):
        category = _plain_text(material.get("category"))
        if category == "packaging":
            continue
        purpose = "工程五金" if category == "hardware" else "工程辅料"
        result.append(
            (
                material.get("item", ""),
                material.get("specification", material.get("spec", "")),
                material.get("material", ""),
                material.get("color", ""),
                _number(material.get("quantity", material.get("qty", ""))),
                material.get("supplier", ""),
                material.get("surface_treatment", ""),
                material.get("purpose") or purpose,
                "",
            )
        )

    for packaging in _list_of_dicts(sales_payload.get("packaging_materials", [])):
        result.append(
            (
                packaging.get("item", ""),
                packaging.get("specification", ""),
                packaging.get("material", ""),
                packaging.get("color", ""),
                _number(packaging.get("quantity", "")),
                packaging.get("supplier", ""),
                packaging.get("surface_treatment", ""),
                "业务包装材料",
                "",
            )
        )

    for carton in _list_of_dicts(sales_payload.get("cartons", [])):
        unit = _dimension_unit(carton.get("size_unit"))
        dimensions = tuple(
            _inch_value_for_unit(carton.get(key), unit)
            for key in ("length_in", "width_in", "height_in")
        )
        size = " × ".join(_format_dimension(value) for value in dimensions)
        qty_per_carton = _positive_number(carton.get("qty_per_carton"), 1.0)
        specification = f"{size} {unit}".strip()
        if qty_per_carton:
            specification = f"{specification}；装量 {qty_per_carton:g}".strip("；")
        result.append(
            (
                carton.get("item") or "纸箱",
                specification,
                carton.get("material", ""),
                carton.get("color", ""),
                round(1 / qty_per_carton, 6) if qty_per_carton else "",
                carton.get("supplier", ""),
                carton.get("surface_treatment", ""),
                "纸箱",
                "",
            )
        )

    quote_mode = _plain_text(electronic_payload.get("quote_mode"))
    if quote_mode == "quick":
        electronic_rows = [
            ("", row)
            for row in _list_of_dicts(electronic_payload.get("quick_quotes", []))
        ]
    else:
        electronic_rows = list(
            _walk_components(
                _list_of_dicts(electronic_payload.get("components", []))
            )
        )
    for index, (parent, component) in enumerate(electronic_rows):
        if electronic_selection is not None and str(index) not in electronic_selection:
            continue
        result.append(
            (
                component.get("item") or component.get("name") or parent,
                component.get("specification", component.get("spec", "")),
                component.get("material", ""),
                component.get("color", ""),
                _number(component.get("quantity", 1)),
                component.get("supplier", ""),
                component.get("surface_treatment", ""),
                "电子零件",
                "",
            )
        )
    return result


def engineering_electronic_options(section: InternalQuoteSection | None) -> list[dict[str, Any]]:
    rows = _purchase_list_rows({}, {}, _section_payload(section))
    return [{"id": str(index), "name": str(row[0]), "specification": str(row[1]),
             "quantity": row[4], "supplier": str(row[5])} for index, row in enumerate(rows)]


def _capture_template_row(sheet, row: int, end_column: int) -> tuple[list[Any], float | None]:
    return (
        [copy(sheet.cell(row, column)._style) for column in range(1, end_column + 1)],
        sheet.row_dimensions[row].height,
    )


def _apply_template_row(
    sheet,
    row: int,
    template: tuple[list[Any], float | None],
) -> None:
    styles, height = template
    for column, style in enumerate(styles, start=1):
        sheet.cell(row, column)._style = copy(style)
    sheet.row_dimensions[row].height = height


def _populate_engineering_mold_template(
    sheet,
    quote: InternalQuote,
    engineering_section: InternalQuoteSection | None,
    molding_section: InternalQuoteSection | None,
) -> None:
    engineering_payload = _section_payload(engineering_section)
    molding_payload = _section_payload(molding_section)
    groups = _engineering_mold_groups(engineering_payload, molding_payload)

    single_row_template = _capture_template_row(sheet, 17, 20)
    first_row_template = _capture_template_row(sheet, 12, 20)
    middle_row_template = _capture_template_row(sheet, 13, 20)
    last_row_template = _capture_template_row(sheet, 16, 20)
    two_first_template = _capture_template_row(sheet, 6, 20)
    two_last_template = _capture_template_row(sheet, 7, 20)

    for merged_range in list(sheet.merged_cells.ranges):
        if merged_range.min_row >= 6 and merged_range.max_row <= 28:
            sheet.unmerge_cells(str(merged_range))

    required_rows = max(
        1,
        sum(max(1, len(_list_of_dicts(group.get("parts")))) for group in groups),
    )
    capacity = 23
    if required_rows > capacity:
        sheet.insert_rows(29, required_rows - capacity)
        capacity = required_rows

    for row in range(6, 6 + capacity):
        for column in range(1, 21):
            sheet.cell(row, column).value = None

    sheet["A1"] = _engineering_company_name(quote)
    sheet["A3"] = f"客户名称：{_plain_text(getattr(quote, 'customer', ''))}"
    sheet["C3"] = f"产品编号：{_plain_text(getattr(quote, 'quote_no', ''))}"
    sheet["I3"] = f"产品名称：{_plain_text(getattr(quote, 'product_name', ''))}"
    sheet["M3"] = "文件编号："
    sheet["O3"] = ""
    sheet["R3"] = f"版本：{_plain_text(getattr(quote, 'version_label', ''))}"
    sheet["S3"] = f"修订：{getattr(quote, 'header_revision', '')}"

    row_index = 6
    applied_templates: dict[int, tuple[list[Any], float | None]] = {}
    for group in groups:
        mold = _dict_value(group.get("mold"))
        injections = _list_of_dicts(group.get("injections"))
        parts = _list_of_dicts(group.get("parts")) or [{}]
        group_start = row_index
        group_length = len(parts)
        huadeng_part = getattr(quote, "factory_id", "") == "huadeng" and mold.get("molding_profile") == "huadeng_parts_v1"
        for part_index, part in enumerate(parts):
            if group_length == 1:
                template = single_row_template
            elif group_length == 2:
                template = two_first_template if part_index == 0 else two_last_template
            elif part_index == 0:
                template = first_row_template
            elif part_index == group_length - 1:
                template = last_row_template
            else:
                template = middle_row_template
            if huadeng_part:
                # The sample continuation rows contain MergedCell styles. Their
                # newly visible cells need real body typography, while each
                # positional template still owns its border and row height.
                styles, height = template
                styles = [copy(style) for style in styles]
                for column in (3, 4, 5, 8, 12, 13, 14, 15, 16, 17):
                    styles[column - 1].fontId = single_row_template[0][column - 1].fontId
                    styles[column - 1].alignmentId = single_row_template[0][column - 1].alignmentId
                    styles[column - 1].numFmtId = single_row_template[0][column - 1].numFmtId
                template = (styles, height)
            _apply_template_row(sheet, row_index, template)
            applied_templates[row_index] = template

            injection = _matching_injection_for_part(part, injections, part_index, strict=huadeng_part)
            if mold.get("edu_runs"):
                run = next((r for r in mold["edu_runs"] if any(p.get("source_row") == part.get("source_row") for p in r.get("parts", []))), {})
                run_id = f"{mold.get('mold_id')}/edu/{run.get('id')}"
                injection = next((r for r in injections if r.get("engineering_mold_id") == run_id), run)
            if huadeng_part and not injection:
                injection = {"material": part.get("material", ""), "grade": part.get("material_type", ""),
                             "net_weight_g": part.get("unit_net_weight_g"), "sets": part.get("quantity"),
                             "cavity": part.get("output_count"), "machine_code": part.get("machine_code") or mold.get("machine_code"),
                             "target_output": part.get("target_output") or mold.get("target_output")}
            process_price = _positive_number(part.get("process_unit_price_hkd"))
            part_weight = _positive_number(part.get("unit_net_weight_g"))
            shot_weight = _positive_number(
                injection.get("net_weight_g")
                if injection
                else mold.get("net_weight_g")
            )
            output_count = _positive_number(
                part.get("output_count"),
                _positive_number(injection.get("output_count"), 1.0),
            )
            quantity = _positive_number(
                part.get("quantity"),
                _positive_number(injection.get("quantity"), 1.0),
            )
            if huadeng_part:
                output_count = _float_value(part.get("output_count"))
                quantity = _float_value(part.get("quantity"))
            values = (
                _plain_text(mold.get("mold_no") or group.get("fallback_mold_no")),
                _plain_text(part.get("name")),
                _plain_text(
                    part.get("color")
                    or injection.get("color")
                    or mold.get("color")
                ),
                "",
                "",
                _plain_text(part.get("process") or mold.get("process")),
                process_price or "",
                shot_weight or "",
                part_weight or "",
                output_count,
                quantity,
                _mold_material_label(part if huadeng_part else mold, injection),
                _float_value(part.get("quantity")) if huadeng_part else _positive_number(
                    injection.get("sets"),
                    _positive_number(mold.get("quantity"), 1.0),
                ),
                _plain_text(part.get("output_count")) if huadeng_part else _plain_text(injection.get("cavity") or mold.get("cavity")),
                _plain_text(
                    injection.get("machine_name")
                    or injection.get("machine_code")
                    or mold.get("machine_code")
                ),
                _positive_number(
                    injection.get("target_output"),
                    _positive_number(mold.get("target_output")),
                )
                or "",
                "",
                "",
                "",
                _plain_text(part.get("remark")) if huadeng_part else _plain_text(mold.get("remark") or injection.get("remark")),
            )
            for column, value in enumerate(values, start=1):
                sheet.cell(row_index, column).value = (
                    _safe_text(value) if isinstance(value, str) else value
                )
            row_index += 1

        group_end = row_index - 1
        if group_end > group_start:
            for column in ((1,) if huadeng_part else (1, 3, 4, 5, 8, 12, 13, 14, 15, 16, 17)):
                sheet.merge_cells(
                    start_row=group_start,
                    start_column=column,
                    end_row=group_end,
                    end_column=column,
                )

    if not groups:
        _apply_template_row(sheet, 6, single_row_template)
    else:
        # openpyxl reconstructs merged-cell borders and can replace the
        # template font/alignment on continuation cells. Reapply the captured
        # template rows after merging so every visible cell keeps the original
        # workbook's exact formatting.
        for row, template in applied_templates.items():
            _apply_template_row(sheet, row, template)


def _populate_engineering_purchase_template(
    sheet,
    quote: InternalQuote,
    engineering_section: InternalQuoteSection | None,
    sales_section: InternalQuoteSection | None,
    electronic_section: InternalQuoteSection | None,
    electronic_selection: set[str] | None = None,
) -> None:
    rows = _purchase_list_rows(
        _section_payload(engineering_section),
        _section_payload(sales_section),
        _section_payload(electronic_section),
        electronic_selection,
    )
    # Sample materials in the template carry row-specific fonts and heights.
    # Use the first detail row for every output row, including inserted rows.
    body_template = _capture_template_row(sheet, 6, 10)
    capacity = 22
    required_rows = max(1, len(rows))
    if required_rows > capacity:
        sheet.insert_rows(28, required_rows - capacity)
        capacity = required_rows

    for row in range(6, 6 + capacity):
        _apply_template_row(sheet, row, body_template)
        for column in range(1, 11):
            sheet.cell(row, column).value = None

    # Keep the two trailing blank template rows inside the expanded print area.
    sheet.print_area = f"A1:J{capacity + 7}"

    sheet["A1"] = _engineering_company_name(quote)
    sheet["A3"] = f"客户:    {_plain_text(getattr(quote, 'customer', ''))}"
    sheet["C3"] = f"产品货号：{_plain_text(getattr(quote, 'quote_no', ''))}"
    sheet["E3"] = f"产品名称： {_plain_text(getattr(quote, 'product_name', ''))}"
    sheet["G4"] = (
        "文件编号：             "
        f"版本:{_plain_text(getattr(quote, 'version_label', ''))}   "
        f"修订:{getattr(quote, 'header_revision', '')}"
    )

    for sequence, source in enumerate(rows, start=1):
        values = (sequence, *source)
        for column, value in enumerate(values, start=1):
            sheet.cell(sequence + 5, column).value = (
                _safe_text(value) if isinstance(value, str) else value
            )


def build_internal_quote_engineering_workbook(
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    electronic_selection: set[str] | None = None,
) -> bytes:
    if not ENGINEERING_WORKBOOK_TEMPLATE_PATH.is_file():
        raise FileNotFoundError(
            f"工程资料模板不存在：{ENGINEERING_WORKBOOK_TEMPLATE_PATH}"
        )
    workbook = load_workbook(
        ENGINEERING_WORKBOOK_TEMPLATE_PATH,
        data_only=False,
        read_only=False,
        keep_links=True,
    )
    try:
        by_code = {section.department: section for section in sections}
        mold_sheet = workbook["排摸表"]
        purchase_sheet = workbook["外购清单"]
        # Template photos belong to the reference product. Engineering part
        # images are explicitly optional, so never leak those stale images
        # into a newly generated quote workbook.
        for sheet in workbook.worksheets:
            sheet._images = []
            sheet._charts = []
        _populate_engineering_mold_template(
            mold_sheet,
            quote,
            by_code.get("engineering"),
            by_code.get("molding"),
        )
        _populate_engineering_purchase_template(
            purchase_sheet,
            quote,
            by_code.get("engineering"),
            by_code.get("sales"),
            by_code.get("electronic"),
            electronic_selection,
        )
        workbook.properties.creator = "Royal Regent Nexus"
        workbook.properties.title = f"{quote.quote_no} 工程资料"
        workbook.active = workbook.sheetnames.index("排摸表")
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        workbook.calculation.calcMode = "auto"
        buffer = BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


def _style_title(sheet, title: str, end_column: int) -> None:
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=end_column)
    cell = sheet.cell(1, 1, title)
    cell.font = Font(name="Microsoft YaHei", size=17, bold=True, color=WHITE)
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 30


def _header_row(sheet, row: int, headers: Iterable[str]) -> None:
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row, column, header)
        cell.font = Font(name="Microsoft YaHei", bold=True, color=SLATE)
        cell.fill = PatternFill("solid", fgColor=PALE_TEAL)
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _body_row(
    sheet,
    row: int,
    values: Iterable[object],
    *,
    amount_columns: set[int] | None = None,
    text_columns: set[int] | None = None,
) -> None:
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row, column, value)
        cell.font = Font(name="Microsoft YaHei", color=SLATE)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        if text_columns and column in text_columns:
            cell.data_type = "s"
        if amount_columns and column in amount_columns and isinstance(value, (int, float)):
            cell.number_format = "#,##0.0000"


def _finish_sheet(sheet, widths: tuple[int, ...]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A4"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25


def _carton_detail_label(index: int, count: int) -> str:
    if count == 1:
        return "纸箱"
    return "外纸箱" if index == 0 else "内纸箱" if index == 1 else f"内纸箱{index}"


def _write_transport_inputs(sheet, start_row, routes, sales_section, cuft_ref, quantity_ref,
                            *, freight_enabled, lifting_enabled):
    """Expose frozen route inputs and link per-piece fees to visible carton cells.

    Legacy summaries without matching source routes keep their saved prices;
    never infer whole-container fees from rounded per-piece amounts.
    """
    options = _list_of_dicts(_dict_value(_section_calculation(sales_section).get("totals", {})).get("freight_options", []))
    if not routes or len(options) != len(routes) or not cuft_ref or not quantity_ref or any(
        _plain_text(option.get("item")) != _plain_text(route.get("name") or route.get("item"))
        or option.get("has_lifting_fee") is not True
        or _float_value(option.get("capacity_cuft")) <= 0
        or (freight_enabled and option.get("freight_cost_hkd") in (None, ""))
        or (lifting_enabled and option.get("lifting_cost_hkd") in (None, ""))
        for option, route in zip(options, routes)
    ):
        return start_row, [{"freight_hkd": _number(route.get("freight_hkd", "")),
                            "lift_hkd": _number(route.get("lift_hkd", ""))} for route in routes]
    labels = ["柜/车容量（CUFT）", "装柜箱数"]
    if freight_enabled:
        labels.append("整柜/车运费（HKD）")
    if lifting_enabled:
        labels.append("整柜/车吊柜费（HKD）")
    for offset, label in enumerate(labels):
        _template_cell(sheet, start_row + offset, 3, label, horizontal="left", wrap_text=False, border=None)
        sheet.row_dimensions[start_row + offset].height = 15
    results = []
    for column, option in enumerate(options, start=5):
        letter = get_column_letter(column)
        _template_cell(sheet, start_row, column, _number(option["capacity_cuft"]), number_format="0.####" if _float_value(option["capacity_cuft"]) % 1 else "0", border=None)
        _template_cell(sheet, start_row + 1, column, f"=MAX(1,ROUND({letter}{start_row}/{cuft_ref},0))", number_format="0", border=None)
        values = {"freight_hkd": 0, "lift_hkd": 0}
        fee_row = start_row + 2
        for enabled, source_key, key in [(freight_enabled, "freight_cost_hkd", "freight_hkd"),
                                         (lifting_enabled, "lifting_cost_hkd", "lift_hkd")]:
            if enabled:
                _template_cell(sheet, fee_row, column, _number(option.get(source_key, 0)), number_format="0.00", border=None)
                values[key] = f"=ROUND({letter}{fee_row}/{letter}{start_row + 1}/({quantity_ref}),4)"
                fee_row += 1
        results.append(values)
    return start_row + len(labels), results


def _is_huaxing_edu(quote):
    return is_edu(getattr(quote, "factory_id", ""), getattr(quote, "customer", ""))


def _highlight_edu_route_prices(sheet, routes, first_column, pricing_by_moq):
    for column, route in enumerate(routes, first_column):
        key = edu_route_key(route)
        for moq, route_key in EDU_ROUTE_BY_MOQ.items():
            if key == route_key and moq in pricing_by_moq:
                tier = pricing_by_moq[moq]
                sheet._edu_offer_cells.setdefault(str(moq), []).append(sheet.cell(tier["quote_row"], column).coordinate)
                for row in ("markup_row", "settlement_row", "quote_row", "usd_row"):
                    sheet.cell(tier[row], column).fill = EDU_HIGHLIGHT


def _write_edu_offers(sheet, start, active, freight_row, lifting_row, route_header):
    """Link each offer to its own quantity row and freight column, even after reordering."""
    offers = getattr(sheet, "_edu_offer_cells", {})
    labels = ("EDU 三档", "盐田路线", "出厂价", "单件运费", "单件吊柜费", "货价 HKD", "较 10K 差额", "核价档")
    for col, label in enumerate(labels, 2):
        _template_cell(sheet, start, col, label, bold=True, color="FFFFFF", fill="0F766E")
    sheet.row_dimensions[start].height = 28
    base = offers.get("10000", [])
    for offset, moq in enumerate(EDU_ROUTE_BY_MOQ, 1):
        row = start + offset
        refs = offers.get(str(moq), [])
        values = [f"{moq // 1000}K"]
        if len(refs) == 1 and freight_row:
            price = sheet[refs[0]]
            col = price.column_letter
            values.extend([f"={col}{route_header}", f"=D{price.row}", f"={col}{freight_row}",
                           f"={col}{lifting_row}" if lifting_row else 0, f"=ROUND({price.coordinate},2)",
                           f"=ROUND(G{row}-G{start + 3},2)" if len(base) == 1 else "待核",
                           "本单采用" if moq == active else ""])
        else:
            values.extend(["待核对倍率与运输路线"] + ["—"] * 6)
        for col, value in enumerate(values, 2):
            _template_cell(sheet, row, col, value, bold=col == 7 or moq == active,
                           fill="CCFBF1" if moq == active else "F0FDFA",
                           number_format="0.0000" if col in (5, 6) else "0.00" if col in (4, 7, 8) else None)
        sheet.row_dimensions[row].height = 24
    return start + len(EDU_ROUTE_BY_MOQ)


def _carton_price_label(index: int, count: int) -> str:
    if count == 1:
        return "箱价："
    return "外箱价：" if index == 0 else "内箱价：" if index == 1 else f"内箱{index}价："


def _carton_quantity_reference(cell: str, index: int, count: int) -> str:
    """Read each packing quantity from the visible inner/outer packing cell."""
    if count <= 1:
        return cell
    if count == 2:
        return (
            f'VALUE(RIGHT({cell},LEN({cell})-FIND("/",{cell})))'
            if index == 0 else f'VALUE(LEFT({cell},FIND("/",{cell})-1))'
        )
    position = count - 1 if index == 0 else index - 1
    return f'VALUE(TRIM(MID(SUBSTITUTE({cell},"/",REPT(" ",32)),{position * 32 + 1},32)))'


def _applicable_tax_rows(summary: dict[str, Any], factory_id: str) -> dict[str, dict[str, Any]]:
    rows = {key: dict(row) for key, row in _rr2_tax_rows(summary).items()}
    for key in ("slush3", "sewhair13", "sewcloth13"):
        if deduction_excluded(key, factory_id):
            rows[key] = {**rows.get(key, {}), "label": "", "rate_percent": None, "deduction_hkd": None}
    return rows


_TAX_COLUMNS = (
    "tax1", "slush3", "sewhair13", "sewcloth13", "suction6", "freight9", "tax13b", "carton", "labor13",
)


def _write_tax_formulas(
    sheet: Worksheet,
    summary: dict[str, Any],
    taxes: dict[str, dict[str, Any]],
    first: int,
    detail_ranges: list[tuple[int, int]],
    line_tax: bool,
    outer_right_column: int,
) -> None:
    """Use each sheet's own visible detail ranges, including detached purchases."""
    second, third, header = first + 3, first + 6, first + 8
    rates, deductions = header + 1, header + 3
    line_basis = summary.get("purchase_tax_basis") == "line"
    first_detail = min(start for start, _ in detail_ranges)
    last_detail = max(end for _, end in detail_ranges)
    delta = get_column_letter(outer_right_column + 1)
    # Preserve source price formulas and commercial subtotals. Only the
    # management tables use the saved four-decimal amount of each purchase.
    if line_basis:
        sheet.column_dimensions[delta].hidden = True
        purchase_categories = {"五金", "马达", "吸塑", "彩盒/内卡", "电池", "利宝/说明书", "电镀", "其他外购"}
        for start, end in detail_ranges:
            for row in range(start, end + 1):
                if sheet.cell(row, 2).value in purchase_categories:
                    sheet[f"{delta}{row}"] = f"=ROUND(D{row},4)-D{row}"

    def rounding_delta(column: str, criterion: str) -> str:
        return (f"+SUMIF(${column}${first_detail}:${column}${last_detail},{criterion},"
                f"${delta}${first_detail}:${delta}${last_detail})")

    if line_basis:
        for row, columns in ((first, range(10, 15)), (second, range(6, 10))):
            for col in columns:
                if sheet.cell(row - 1, col).value in purchase_categories:
                    sheet.cell(row, col).value += rounding_delta("B", f"{get_column_letter(col)}{row - 1}")

    def tagged(points: str) -> str:
        expression = "+".join(
            f'SUMIF($A${start}:$A${end},"¥{points}%",$D${start}:$D${end})'
            for start, end in detail_ranges
        ) or "0"
        return expression + rounding_delta("A", f'"¥{points}%"') if line_basis else expression

    basis13 = tagged("13")
    if line_basis:
        # Electronic quotations retain their fixed 13% display, but only their
        # motor share enters the management deduction (the rest is settled separately).
        t1 = _rr2_values(summary, "t1")
        electronic = _float_value(t1.get("electronic"))
        if electronic:
            basis13 += f"-{electronic:.12g}"
        # Changing a tax point cannot change the purchase cost. Follow the
        # management total, excluding resin other than domestic, blow molding,
        # slush, blister, transport and customer-supplied custody charges.
        custody = _float_value(_dict_value(summary.get("shipping_pricing", {})).get("customer_supplied_hkd"))
        sheet[f"C{rates}"] = (
            f"=N{second}-SUM(E{first}:G{first},M{first},K{second}:L{second})"
            f"+{_float_value(t1.get('dom_mat')):.12g}-{custody:.12g}"
        )
        sheet[f"D{third - 1}"] = "减税后利润"
        sheet[f"D{third}"] = f"=D{first}-P{deductions}"
    else:
        sheet[f"C{rates}"] = f"=D{rates}+{tagged('1')}"
    sheet[f"D{rates}"] = f"={basis13}"

    bases = {
        "tax1": f"({tagged('1')})" if line_tax else f"H{second}",
        "sewhair13": str(_float_value(taxes.get("sewhair13", {}).get("amount_hkd"))),
        "sewcloth13": str(_float_value(taxes.get("sewcloth13", {}).get("amount_hkd"))),
        "suction6": f"({tagged('6')})" if line_tax else f"M{first}",
        "freight9": f"K{second}",
        "tax13b": f"D{rates}",
    }
    for column, key in enumerate(_TAX_COLUMNS, start=6):
        applicable = key in bases and taxes.get(key, {}).get("rate_percent") is not None
        sheet.cell(deductions, column).value = (
            f"={bases[key]}*{get_column_letter(column)}{rates}" if applicable else ""
        )

    # Reuse the two spare cells. G used to be reserved for non-refundable
    # slush. Keep a distinct 3% purchase group even if other rates coexist.
    extra = [(key.removeprefix("purchase_tax_"), row) for key, row in taxes.items()
             if key.startswith("purchase_tax_") and row.get("rate_percent") is not None]
    extra.sort(key=lambda pair: pair[0] != "3")
    for column, group in (("G", extra[:1]), ("E", extra[1:])):
        if not group:
            continue
        rate_cell = sheet[f"{column}{rates}"]
        if len(group) == 1:
            points, row = group[0]
            sheet[f"{column}{header}"] = row["label"]
            rate_cell.value = _float_value(row["rate_percent"]) / 100
            rate_cell.number_format = "0.00%"
            sheet[f"{column}{deductions}"] = f"=({tagged(points)})*{rate_cell.coordinate}"
        else:
            sheet[f"{column}{header}"] = "其他税点"
            rate_cell.value = "分项计算"
            rate_cell.comment = Comment("\n".join(
                f"{row['label']} 按 {_float_value(row['rate_percent']):g}% 减税" for _, row in group
            ), "内部报价")
            # Keep individual Excel formulas short for many rates and many
            # independent multiplier blocks.
            helper = get_column_letter(outer_right_column + 2)
            sheet.column_dimensions[helper].hidden = True
            for index, (points, row) in enumerate(group, start=1):
                sheet[f"{helper}{index}"] = f"=({tagged(points)})*{_float_value(row['rate_percent']) / 100:.12g}"
            sheet[f"{column}{deductions}"] = f"=SUM({helper}1:{helper}{len(group)})"
    start_column = "E" if len(extra) > 1 else "F"
    sheet[f"O{deductions}"] = f"=SUM({start_column}{deductions}:N{deductions})"
    sheet[f"P{deductions}"] = f"=N{third}-O{deductions}"
    if line_basis:
        # A small purchase such as HKD 0.017 at 2.91% must not display as 0.00.
        for column in range(5, 17):
            sheet.cell(deductions, column).number_format = "0.0000"
        sheet[f"D{third}"].number_format = "0.0000"


def quote_region_label(quote) -> str:
    if getattr(quote, "module_version", "") != "v4":
        return ""
    return {"mainland": "国内价", "indonesia": "印尼价"}.get(getattr(quote, "region_code", ""), "")


def _build_summary_sheet(
    workbook: Workbook,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    reference_snapshot: dict[str, Any],
    rr2_cost_summary: dict[str, Any],
    cost_context: dict[str, Any],
    attachments: list[InternalQuoteAttachment] | None = None,
    *,
    allow_incomplete: bool = False,
) -> None:
    """Render the current internal-quote template with dynamic detail anchors."""

    sheet = workbook.active
    sheet.title = "报价明细"
    sheet.sheet_view.showGridLines = True
    is_edu = _is_huaxing_edu(quote)
    by_code = {section.department: section for section in sections}
    sales_section = by_code.get("sales")
    carton_inputs_incomplete = False
    try:
        sales_payload = _section_payload(sales_section)
    except CalculationInputError:
        if not allow_incomplete:
            raise
        # The draft keeps its inputs and calculation warning. The workbook
        # preview must not use stored outer dimensions in place of derived ones.
        sales_payload = {**_json_object(sales_section.payload_json), "cartons": []}
        carton_inputs_incomplete = True
    shipping = _dict_value(rr2_cost_summary.get("shipping_pricing", {}))
    t1 = _rr2_values(rr2_cost_summary, "t1")
    t2 = _rr2_values(rr2_cost_summary, "t2")
    t3 = _rr2_values(rr2_cost_summary, "t3")
    t4 = _applicable_tax_rows(rr2_cost_summary, str(getattr(quote, "factory_id", "")))
    line_tax = _uses_line_tax(quote, rr2_cost_summary)
    markup_tiers = _shipping_markup_tiers(shipping)
    active_tier = next((row for row in markup_tiers if row.get("is_active")), markup_tiers[-1])
    testing_fee_total_usd, testing_fee_tiers = _testing_fee_values(
        sales_section,
        sales_payload,
    )
    testing_fee_enabled = sales_payload.get("testing_fee_enabled", True) is not False
    freight_output_enabled = shipping.get("freight_enabled", shipping.get("enabled", True)) is not False
    lifting_output_enabled = shipping.get("lifting_enabled", shipping.get("enabled", True)) is not False

    all_shipping_rows = _list_of_dicts(shipping.get("rows", []))
    if all_shipping_rows and str(all_shipping_rows[0].get("name") or "") == "出厂价":
        route_rows = all_shipping_rows[1:]
    else:
        route_rows = all_shipping_rows
    route_start_column = 5
    route_end_column = route_start_column + len(route_rows) - 1
    side_start_column = max(14, route_end_column + 2)
    side_end_column = side_start_column + 3
    outer_right_column = max(18, side_end_column)

    # A1:R6 — latest frozen materials/machines, tax references, carton factors
    # and exchange values.  The extra R column keeps HKD/USD and selected MOQ
    # visible and auditable without crowding the reference template's C:Q grid.
    materials = _reference_materials(reference_snapshot)[:18]
    material_prices = reference_snapshot.get("material_prices")
    material_keys = list(material_prices) if isinstance(material_prices, dict) else []
    sheet._quote_material_cells = {}
    machines = _reference_machines(reference_snapshot)[:10]
    material_reference_cells: list[tuple[str, float, str]] = []
    machine_reference_cells: list[tuple[str, float, str]] = []
    for row in range(1, 7):
        for column in range(3, outer_right_column + 1):
            _template_cell(
                sheet,
                row,
                column,
                "",
                color=TEMPLATE_RED if row % 2 == 1 else TEMPLATE_BLUE,
                size=10,
                wrap_text=False,
                border=None,
            )
        sheet.row_dimensions[row].height = 12.75 if row < 6 else 13.5

    for header_row, start_index, end_index, start_column in (
        (1, 0, 10, 4),
        (3, 10, 18, 4),
        (5, 0, 10, 4),
    ):
        source = machines if header_row == 5 else materials
        rows = source[start_index:end_index]
        sheet.cell(header_row, 3).value = "机型" if header_row == 5 else "料型"
        sheet.cell(header_row + 1, 3).value = "单价/元" if header_row == 5 else "单价/P"
        for offset, (label, price) in enumerate(rows, start=start_column):
            sheet.cell(header_row, offset).value = label
            sheet.cell(header_row + 1, offset).value = price
            sheet.cell(header_row + 1, offset).number_format = (
                "#,##0" if header_row == 5 else "0.0"
            )
            numeric_price = _float_value(price)
            reference = (
                _safe_text(label),
                numeric_price,
                f"{get_column_letter(offset)}${header_row + 1}",
            )
            if header_row == 5:
                machine_reference_cells.append(reference)
            else:
                material_reference_cells.append(reference)
                if material_keys:
                    key = material_keys[start_index + offset - start_column]
                    sheet._quote_material_cells[key] = sheet.cell(header_row + 1, offset).coordinate

    fx = _dict_value(reference_snapshot.get("fx", {}))
    sheet["L3"] = "汇率"
    sheet["L4"] = _float_value(fx.get("rmb_hkd"), 0.85)
    sheet["L4"].number_format = "0.00"
    sheet["M3"] = "人工"
    assembly_payload = _section_payload(by_code.get("assembly"))
    assembly_summaries = _list_of_dicts(
        _section_calculation(by_code.get("assembly")).get("group_summaries", [])
    )
    current_labor_base = (
        assembly_payload.get("labor_base_hkd")
        if assembly_payload.get("labor_base_hkd") not in (None, "")
        else assembly_summaries[0].get("labor_base_hkd")
        if assembly_summaries
        else None
    )
    sheet["M4"] = _float_value(
        current_labor_base,
        _float_value(reference_snapshot.get("assembly_labor_base_hkd"), DEFAULT_ASSEMBLY_LABOR_BASE_HKD),
    )
    sheet["M4"].number_format = "#,##0"
    top_tax_rows = (
        (
            1,
            (
                ("含税1%", _tax_rate(reference_snapshot, "tax_1_percent", 0.0099)),
                ("含税3%", _tax_rate(reference_snapshot, "tax_3_percent", 0.0291)) if "purchase_tax_3" in t4 else ("", ""),
                (t4.get("sewhair13", {}).get("label", ""), _percent_fraction(t4.get("sewhair13", {}).get("rate_percent")) if t4.get("sewhair13", {}).get("rate_percent") is not None else ""),
                (t4.get("sewcloth13", {}).get("label", ""), _percent_fraction(t4.get("sewcloth13", {}).get("rate_percent")) if t4.get("sewcloth13", {}).get("rate_percent") is not None else ""),
            ),
        ),
        (
            3,
            (
                ("含税6%" if line_tax else "吸塑类6%", _tax_rate(reference_snapshot, "blister", 0.06)),
                ("运费含税9%", _tax_rate(reference_snapshot, "freight_tax_9", 0.0826)),
                ("含税13%类", _tax_rate(reference_snapshot, "tax_13_percent", 0.115)),
                ("纸箱类", ""),
            ),
        ),
    )
    for header_row, rows in top_tax_rows:
        for column, (label, value) in enumerate(rows, start=14):
            sheet.cell(header_row, column).value = label
            sheet.cell(header_row + 1, column).value = value
            sheet.cell(header_row + 1, column).number_format = "0.00%"

    paper_factor = _float_value(
        sales_payload.get("paper_price_factor"),
        _float_value(reference_snapshot.get("paper_price_factor"), 2.7),
    )
    inner_paper_factor = _float_value(
        sales_payload.get("inner_paper_price_factor"),
        paper_factor,
    )
    flat_card_factor = _float_value(
        sales_payload.get("flat_card_price_factor"),
        paper_factor,
    )
    selected_paper = any(c.get("paper_material_key") or any(f.get("paper_material_key") for f in c.get("flat_cards", []) or []) for c in sales_payload.get("cartons", []) or [])
    for column, (label, value, number_format) in enumerate(
        (
            ("主箱默认系数" if selected_paper else "主纸箱系数", paper_factor, "0.00"),
            ("内箱默认系数" if selected_paper else "内纸箱系数", inner_paper_factor, "0.00"),
            ("平卡默认系数" if selected_paper else "平卡系数", flat_card_factor, "0.00"),
            ("杂项", _float_value(shipping.get("misc_ratio"), 0.02), "0.00%"),
        ),
        start=14,
    ):
        sheet.cell(5, column).value = label
        sheet.cell(6, column).value = value
        sheet.cell(6, column).number_format = number_format
    sheet["R3"] = "港币兑美元"
    sheet["R4"] = _float_value(shipping.get("hkd_usd"), _float_value(fx.get("hkd_usd"), 7.8))
    sheet["R4"].number_format = "0.00"
    sheet["R5"] = "本单MOQ"
    sheet["R6"] = int(active_tier["moq"])
    sheet["R6"].number_format = "#,##0"

    # A7:R7 — product quotation title.
    sheet.merge_cells(
        start_row=7,
        start_column=1,
        end_row=7,
        end_column=outer_right_column,
    )
    title = sheet.cell(7, 1)
    region = quote_region_label(quote)
    product = quote.product_name or quote.quote_no
    title.value = f"{product}（{region}）报价" if region else f"{product}报价"
    title.font = Font(name="宋体", size=14, bold=False, color=TEMPLATE_BLUE)
    title.alignment = Alignment(horizontal="center", vertical="center")
    title.border = Border(
        left=TEMPLATE_MEDIUM,
        right=TEMPLATE_MEDIUM,
        top=TEMPLATE_MEDIUM,
        bottom=TEMPLATE_MEDIUM,
    )
    sheet.row_dimensions[7].height = 27

    # A8:K — molding/injection detail.  At least six rows are kept so the
    # sparse-product sample remains easy to inspect and can be adjusted later.
    for column, header in enumerate(MOLDING_DETAIL_HEADERS, start=1):
        _template_cell(
            sheet,
            8,
            column,
            header,
            color=TEMPLATE_RED if column not in {1, 2} else TEMPLATE_BLACK,
            wrap_text=False,
        )
    mold_lines = _molding_cost_lines(by_code.get("molding"))
    mold_slots = max(6, len(mold_lines))
    mold_start_row = 9
    mold_end_row = mold_start_row + mold_slots - 1
    for index in range(mold_slots):
        row_index = mold_start_row + index
        line = mold_lines[index] if index < len(mold_lines) else {}
        values = (
            index + 1 if line else "",
            "",
            _safe_text(line.get("item") or line.get("chinese_name") or line.get("mold_no") or ""),
            _safe_text(line.get("material") or line.get("material_type") or ""),
            _number(line.get("loss_weight_g", line.get("net_weight_g", ""))),
            _number(line.get("material_price_hkd_g", "")),
            _safe_text(line.get("machine_code") or line.get("machine_name") or ""),
            _number(line.get("sets", line.get("cavity", ""))),
            _number(line.get("target_output", "")),
            _number(line.get("molding_cost_hkd", "")),
            _number(line.get("material_cost_hkd", "")),
        )
        for column, value in enumerate(values, start=1):
            _template_cell(
                sheet,
                row_index,
                column,
                value,
                horizontal="left" if column in {2, 3, 4} else "center",
                wrap_text=False,
                number_format=(
                    "0"
                    if column == 1 and value != ""
                    else "0.0000_ "
                    if column in {6, 10}
                    else "0.000_ "
                    if column == 11
                    else None
                ),
                font_name="Times New Roman" if column in {1, 5, 6, 8, 9, 10, 11} else "宋体",
            )
        if line:
            _apply_molding_row_formulas(
                sheet,
                row_index,
                line,
                material_reference_cells,
                machine_reference_cells,
            )
        sheet.row_dimensions[row_index].height = 15
    _merge_molding_labor_jobs(sheet, mold_lines, mold_start_row)
    mold_total_row = mold_end_row + 1
    for column in range(1, len(MOLDING_DETAIL_HEADERS) + 1):
        _template_cell(sheet, mold_total_row, column, "", color=TEMPLATE_RED, wrap_text=False)
    sheet.cell(mold_total_row, 3).value = "模具合计"
    sheet.cell(mold_total_row, 3).font = Font(
        name="宋体",
        size=10,
        bold=True,
        color=TEMPLATE_BLUE,
    )
    for column in (5, 10, 11):
        letter = get_column_letter(column)
        sheet.cell(mold_total_row, column).value = (
            f"=SUM({letter}{mold_start_row}:{letter}{mold_end_row})"
        )
        sheet.cell(mold_total_row, column).number_format = (
            "0.0000_ " if column == 10 else "0.000_ "
        )
    _apply_outline_border(sheet, 8, mold_total_row, 1, len(MOLDING_DETAIL_HEADERS), TEMPLATE_MEDIUM)

    # A:D — sorted authoritative cost detail.
    detail_rows: list[tuple[str, str, str, object]] = []

    def add_detail(tax_tag: str, category: str, description: str, amount: object) -> None:
        numeric = _float_value(amount)
        if abs(numeric) >= 0.0005:
            detail_rows.append((tax_tag, category, description, numeric))

    def add_formula_detail(
        tax_tag: str,
        category: str,
        description: str,
        formula: str,
    ) -> None:
        detail_rows.append((tax_tag, category, description, formula))

    sales_owns_materials = bool(sales_payload.get("packaging_materials")) or (
        sales_payload.get("pricing_mode") == "component"
        and (carton_inputs_incomplete or bool(sales_payload.get("cartons")))
    )
    purchase_entries = _purchase_pricing_entries(_list_of_dicts(shipping.get("pricing_entries", [])), sections)
    allocated_purchases = {(entry.get("section"), entry["source_line_index"]): entry
                           for entry in purchase_entries if "source_line_index" in entry}
    purchase_lines = [allocated_purchases.get((line.get("section"), line["source_line_index"]), line)
                      for section in sections for line in _purchase_source_lines(section)
                      if not (sales_owns_materials and line.get("section") == "engineering"
                              and line.get("category") == "packaging")]

    def ordinary_purchase_category(line):
        category = _pricing_entry_summary_category(line)
        if category == "五金" and re.search(r"马达|motor", f"{line.get('label', '')} {line.get('specification', '')}", re.IGNORECASE):
            return "马达"
        return category

    def add_purchase_details(tax_tag: str, category: str, amount: object) -> None:
        if line_tax and category not in {"五金", "马达"}:
            # An unallocated adjustment has no supplier tax point.
            tax_tag = ""
        matches = [line for line in purchase_lines
                   if ordinary_purchase_category(line) == category
                   and _float_value(line.get("amount_hkd")) > 0]
        if not matches:
            add_detail(tax_tag, category, category, amount)
            return
        for line in matches:
            detail_rows.append((_pricing_entry_tax_tag(line, line_tax=line_tax), category, _purchase_detail_label(line, category),
                                _pricing_entry_amount(line)))
        # Electronic department totals include supplier overhead/profit/tax.
        # Preserve those costs separately instead of disguising them as unit prices.
        remainder = _float_value(amount) - sum(_float_value(line.get("amount_hkd")) for line in matches)
        add_detail(tax_tag, category, f"{category}其他费用/调整", remainder)

    # The user-facing summary intentionally exposes one molding-material total
    # ("料价").  The tax summaries below are driven by the tax tags on these
    # authoritative detail rows instead of rebuilding categories a second time.
    molding_material_breakdown = _dict_value(
        rr2_cost_summary.get("molding_material_breakdown", {})
    )
    legacy_molding_material = (
        _float_value(t1.get("imp_mat")) + _float_value(t1.get("dom_mat"))
    )
    molding_material = _float_value(
        molding_material_breakdown.get("total_hkd"),
        _float_value(t1.get("material"), legacy_molding_material),
    )
    molding_labor = _float_value(rr2_cost_summary.get("raw_injection_labor_hkd"), t3.get("injection_labor", 0.0))
    molding_blow = t1.get("blow", 0.0)
    molding_adjustment = (
        _float_value(cost_context.get("molding_hkd"))
        - molding_material
        - molding_labor
        - molding_blow
    )
    painting_labor = t3.get("painting_labor", 0.0)
    paint_material = t3.get("paint_material", 0.0)
    painting_adjustment = (
        _float_value(cost_context.get("painting_hkd"))
        - painting_labor
        - paint_material
    )
    sewing_hair = t1.get("sewing_hair", 0.0)
    sewing_cloth = t1.get("sewing_cloth", 0.0)
    sewing_section = by_code.get("sewing")
    if sewing_section is not None:
        sewing_own_hair = (
            _float_value(_section_calculation(sewing_section).get("totals", {}).get("hair_hkd"))
            if sewing_section.calculation_status == "valid" and sewing_section.is_required
            else 0.0
        )
    else:
        # Summary-only callers have no department breakdown; remove the
        # standalone hair source before reconciling sewing's own subtotal.
        sewing_own_hair = sewing_hair - _float_value(cost_context.get("hair_hkd"))
    sewing_adjustment = (
        _float_value(cost_context.get("sewing_hkd"))
        - sewing_own_hair
        - sewing_cloth
    )
    color_box_amount = max(_float_value(t2.get("color_box")), 0.0)

    edu_molding_detail_indices = set()
    for category, column, base_amount in (("料价", "K", molding_material), ("啤工", "J", molding_labor)):
        if is_edu and (mold_lines or abs(base_amount) >= 0.0005):
            edu_molding_detail_indices.add(len(detail_rows))
            base = f"{column}{mold_total_row}" if mold_lines else str(base_amount)
            add_formula_detail("", category, category, f"={base}*1.05")
        elif mold_lines:
            add_formula_detail("", category, category, f"={column}{mold_total_row}")
        else:
            add_detail("", category, category, base_amount)
    add_detail("", "啤工", "注塑未分类成本", molding_adjustment)
    assembly_total = (
        _float_value(cost_context.get("assembly_hkd"))
        + _float_value(cost_context.get("packing_labor_hkd"))
    )
    assembly_group_rows = _assembly_group_detail_rows(
        by_code.get("assembly"),
        assembly_total,
    )
    if assembly_group_rows:
        detail_rows.extend(assembly_group_rows)
    else:
        add_detail("", "装配工", "装工", cost_context.get("assembly_hkd"))
        add_detail("", "装配工", "包装", cost_context.get("packing_labor_hkd"))
    add_detail("", "喷油工", "喷油人工", painting_labor)
    add_detail("", "喷油工", "喷油未分类成本", painting_adjustment)
    add_detail("¥13%", "油漆", "油漆", paint_material)
    add_detail("", "搪胶", "搪胶", cost_context.get("slush_hkd"))
    add_detail("", "吹气", "吹气", molding_blow)
    # Keep every summary category as an explicit detail-table category.  The
    # released workbook uses SUMIF against column B, so classifying sewing and
    # hair as generic purchases both hides their business meaning and breaks
    # the summary formulas.
    add_purchase_details("¥13%", "五金", t1.get("hardware"))
    electronic_motor = sum(_float_value(line.get("amount_hkd"))
                           for line in _purchase_source_lines(by_code.get("electronic"))
                           if re.search(r"马达|motor", f"{line.get('label', '')} {line.get('specification', '')}", re.IGNORECASE))
    electronic_total = cost_context.get("electronic_hkd", _float_value(t1.get("electronic")) + electronic_motor)
    add_detail("¥13%", "电子", "电子", electronic_total)
    add_purchase_details("¥13%", "马达", max(0.0, _float_value(t1.get("motor")) - electronic_motor))
    add_purchase_details("¥6%", "吸塑", t1.get("suction"))
    legacy_hair_entries = [entry for entry in purchase_entries
                           if entry.get("section") == "sewing" and entry.get("category") == "hair"]
    if legacy_hair_entries:
        # The allocated legacy-hair details carry sewing's rounding budget;
        # standalone hair remains untouched in the combined category amount.
        sewing_hair += sum(_float_value(entry.get("amount_hkd")) for entry in legacy_hair_entries) - sewing_own_hair
    add_detail("", "车发", "车发", sewing_hair)
    sewing_entries = _ordinary_department_summary_entries([
        entry for entry in purchase_entries if entry.get("section") == "sewing" and entry.get("category") != "hair"
    ], keep_pricing_segments=False)
    if sewing_entries:
        for entry in sewing_entries:
            add_detail("", "车衣", _plain_text(entry.get("label")), entry.get("amount_hkd"))
    else:
        add_detail("", "车衣", "车衣", sewing_cloth)
    add_detail("", "车衣", "车缝未分类成本", sewing_adjustment)
    add_purchase_details("¥13%", "电池", t2.get("battery"))
    add_purchase_details("¥13%", "利宝/说明书", t2.get("libao"))
    add_purchase_details("¥1%", "电镀", t2.get("plating"))
    add_purchase_details("¥13%", "其他外购", _float_value(t2.get("other_buy")) + _float_value(t1.get("glue_bag")))
    add_purchase_details("¥13%", "彩盒/内卡", color_box_amount)
    cartons = _list_of_dicts(sales_payload.get("cartons", []))
    carton_detail_offsets: dict[int, int] = {}
    paperboard_detail_offset = None
    carton_order = [*range(1, len(cartons)), 0] if cartons else []
    for index in carton_order:
        carton_detail_offsets[index] = len(detail_rows)
        add_formula_detail("", "纸箱", _carton_detail_label(index, len(cartons)), "=0")
    if len(cartons) > 1 and any(row.get("flat_cards") for row in cartons):
        paperboard_detail_offset = len(detail_rows)
        add_formula_detail("", "纸箱", "平卡", "=0")
    if not cartons:
        add_detail("", "纸箱", "纸箱", t2.get("carton", cost_context.get("carton_hkd")))

    detail_start_row = mold_total_row + 4
    detail_slots = max(1, len(detail_rows))
    detail_data_end_row = detail_start_row + detail_slots - 1
    for index in range(detail_slots):
        row_index = detail_start_row + index
        values = detail_rows[index] if index < len(detail_rows) else ("", "", "", "")
        for column, value in enumerate(values, start=1):
            _template_cell(
                sheet,
                row_index,
                column,
                value,
                horizontal="left" if column in {2, 3} else "center",
                wrap_text=False,
                size=11 if column in {2, 4} else 10,
                number_format="0.000" if column == 4 else None,
                border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None,
                font_name="Times New Roman" if column == 1 else "宋体",
            )
        if index in edu_molding_detail_indices:
            sheet.cell(row_index, 4).fill = EDU_HIGHLIGHT
        sheet.row_dimensions[row_index].height = 15

    # Adaptive right-side packaging/function/color-box/test blocks.  Short
    # details move these blocks upward; full details retain the reference's
    # seven-row visual offset.
    packaging_offset = min(7, max(0, len(detail_rows) - 8))
    packaging_start_row = detail_start_row + packaging_offset
    carton = cartons[0] if cartons else {}
    color_box_unit = _dimension_unit(sales_payload.get("color_box_size_unit"))
    justplay_basis = resolve_justplay_carton_basis(sales_payload) if sales_payload.get("pricing_mode") == "component" and cartons else None
    pdq_unit = _dimension_unit(sales_payload.get("pdq_size_unit"))
    dimension_columns = [side_start_column + offset for offset in range(1, 4)]
    dimension_letters = [get_column_letter(column) for column in dimension_columns]
    packaging_rows: list[list[object]] = []
    dimension_row_offsets: set[int] = set()
    carton_row_metadata: list[tuple[int, str]] = []
    flat_card_row_offsets: list[tuple[int, int]] = []

    for index, current_carton in enumerate(cartons or [{}]):
        carton_unit = _dimension_unit(current_carton.get("size_unit"))
        carton_dimensions = tuple(
            _inch_value_for_unit(current_carton.get(field, ""), carton_unit)
            for field in ("length_in", "width_in", "height_in")
        )
        row_offset = len(packaging_rows)
        dimension_row_offsets.add(row_offset)
        carton_row_metadata.append((row_offset, carton_unit))
        carton_label = "外箱" if index == 0 else "内箱" if index == 1 else f"内箱{index}"
        packaging_rows.append([f"{carton_label} ({carton_unit}):", *carton_dimensions])

    # Flat-card source dimensions are canonical inches in the quotation
    # payload.  Display them as centimetres here so the exported formula stays
    # auditable in the same shape as the business workbook (cm ÷ 2.54).
    for carton_index, current_carton in enumerate(cartons):
        for flat_index, flat_card in enumerate(
            _list_of_dicts(current_carton.get("flat_cards", [])),
            start=1,
        ):
            row_offset = len(packaging_rows)
            dimension_row_offsets.add(row_offset)
            flat_card_row_offsets.append((row_offset, carton_index))
            flat_name = _safe_text(flat_card.get("name")) or f"平卡{flat_index}"
            packaging_rows.append(
                [
                    f"{flat_name} (cm):",
                    _float_value(flat_card.get("length_in")) * 2.54,
                    _float_value(flat_card.get("width_in")) * 2.54,
                    _number(flat_card.get("quantity", 1)),
                ]
            )

    color_box_offset = len(packaging_rows)
    dimension_row_offsets.add(color_box_offset)
    packaging_rows.append(
        [
            f"彩盒尺寸 ({color_box_unit})",
            *_dimensions_for_unit(
                sales_payload.get("color_box_size_in")
                or sales_payload.get("color_box_size_cm"),
                color_box_unit,
            ),
        ]
    )
    pdq_offset = None
    pdq_dimensions = _dict_value(sales_payload.get("pdq_size_in"))
    if (justplay_basis and justplay_basis["source"] == "pdq") or (
        carton_inputs_incomplete and any(_float_value(pdq_dimensions.get(axis)) for axis in ("length", "width", "height"))
    ):
        pdq_offset = len(packaging_rows)
        dimension_row_offsets.add(pdq_offset)
        packaging_rows.append([f"PDQ 尺寸 ({pdq_unit})", *_dimensions_for_unit(pdq_dimensions, pdq_unit)])
    product_offset = len(packaging_rows)
    dimension_row_offsets.add(product_offset)
    packaging_rows.append(
        [
            "产品尺寸 (in)",
            *_dimensions(
                sales_payload.get("product_size_in")
                or sales_payload.get("product_size_cm")
            ),
        ]
    )

    counts_offset = None
    if justplay_basis and justplay_basis["source"] != "pdq":
        packaging_rows.append(["尺寸来源", "产品" if justplay_basis["source"] == "product" else "彩盒", "", ""])
        counts_offset = len(packaging_rows)
        dimension_row_offsets.add(counts_offset)
        packaging_rows.append(["方向个数", *[int(justplay_basis["counts"][axis]) for axis in ("length", "width", "height")]])

    cuft_offset = len(packaging_rows)
    packaging_rows.append(["CUFT:", "", "", ""])
    cbm_offset = len(packaging_rows)
    packaging_rows.append(["CBM:", f"={dimension_letters[0]}{packaging_start_row + cuft_offset}*0.028316846592", "", ""])
    paperboard_offset = len(packaging_rows)
    packaging_rows.append(["纸板价", "", "", ""])
    carton_price_offsets: list[int] = []
    for index in range(max(1, len(cartons))):
        carton_price_offsets.append(len(packaging_rows))
        packaging_rows.append([SourceLabel(_carton_price_label(index, max(1, len(cartons))), "sales", ["cartons", index]), "", "", ""])
    packing_qty_offset = len(packaging_rows)
    packing_qty: object = (
        "/".join(format(_float_value(cartons[index].get("qty_per_carton")), ".10g") for index in carton_order)
        if len(cartons) > 1 else _number(carton.get("qty_per_carton", ""))
    )
    packaging_rows.append(["装箱：", packing_qty, "PCS/1CTN", ""])
    total_offset = len(packaging_rows)
    packaging_rows.append(["合计", "", "", ""])

    def dimension_inputs(row_offset: int, unit: str) -> list[str]:
        absolute_row = packaging_start_row + row_offset
        return [
            f"{dimension_letters[index]}{absolute_row}"
            + ("/2.54" if unit == "cm" else "")
            for index in range(3)
        ]

    outer_inputs = dimension_inputs(*carton_row_metadata[0])
    if justplay_basis:
        source_offset, source_unit = (
            (pdq_offset, pdq_unit) if pdq_offset is not None else
            (product_offset, "inch") if justplay_basis["source"] == "product" else
            (color_box_offset, color_box_unit)
        )
        source_inputs = dimension_inputs(source_offset, source_unit)
        outer_unit = carton_row_metadata[0][1]
        for index, offset in enumerate(("0.75", "0.75", "1")):
            source_cell = f"{dimension_letters[index]}{packaging_start_row + source_offset}"
            count_ref = f"{dimension_letters[index]}{packaging_start_row + counts_offset}" if counts_offset is not None else None
            expression = f"({source_inputs[index]}" + (f"*{count_ref}" if count_ref else "") + f"+{offset})"
            if outer_unit == "cm":
                expression += "*2.54"
            packaging_rows[carton_row_metadata[0][0]][index + 1] = f"=IF({source_cell}>0,{expression},0)"
    packaging_rows[cuft_offset][1] = (
        f"={outer_inputs[0]}*{outer_inputs[1]}*{outer_inputs[2]}/1728"
    )

    packing_qty_reference = f"{dimension_letters[0]}{packaging_start_row + packing_qty_offset}"
    quantity_references = [
        _carton_quantity_reference(packing_qty_reference, index, len(cartons))
        for index in range(max(1, len(cartons)))
    ]
    from app.services.internal_quote_amount_adjustments import adjustment_catalog
    adopted = adjustment_catalog("sales", sales_payload, reference_snapshot)

    def adopted_box_formula(path, original_formula, quantity_reference):
        from decimal import Decimal
        item = adopted.get(tuple(path), {})
        if item.get("status") != "adopted":
            return original_formula
        amount = format(Decimal(item["amount_hkd"]), "f")
        return f"({amount}*{quantity_reference})" if item["mode"] == "per_piece" else amount

    from app.services.internal_quote_paper import paper_reference
    flat_card_formulas = []
    flat_indices = {}
    for row_offset, carton_index in flat_card_row_offsets:
        flat_index = flat_indices.get(carton_index, 0)
        flat_indices[carton_index] = flat_index + 1
        flat_source = cartons[carton_index].get("flat_cards", [])[flat_index]
        flat_factor_cell = format(paper_reference(flat_source, reference_snapshot, flat_card_factor, strict=False)[0], "f") if flat_source.get("paper_material_key") else "$P$6"
        expression = (f"{dimension_letters[0]}{packaging_start_row + row_offset}/2.54"
                      f"*{dimension_letters[1]}{packaging_start_row + row_offset}/2.54"
                      f"*{dimension_letters[2]}{packaging_start_row + row_offset}*{flat_factor_cell}/1000")
        expression = adopted_box_formula(["cartons", carton_index, "flat_cards", flat_index], expression, quantity_references[carton_index])
        flat_card_formulas.append(expression + (f"/{quantity_references[carton_index]}" if len(cartons) > 1 else ""))
    packaging_rows[paperboard_offset][1] = (
        "=" + "+".join(flat_card_formulas) if flat_card_formulas else "=0"
    )

    def carton_price_formula(row_offset: int, unit: str, factor_cell: str) -> str:
        inputs = dimension_inputs(row_offset, unit)
        return (
            f"({inputs[0]}+{inputs[1]}+2)"
            f"*({inputs[1]}+{inputs[2]}+1)*{factor_cell}*2/1000"
        )

    for index, (row_offset, unit) in enumerate(carton_row_metadata):
        carton_source = cartons[index] if index < len(cartons) else {}
        factor_cell = format(paper_reference(carton_source, reference_snapshot, paper_factor if index == 0 else inner_paper_factor, strict=False)[0], "f") if carton_source.get("paper_material_key") else ("$N$6" if index == 0 else "$O$6")
        formula = carton_price_formula(row_offset, unit, factor_cell)
        formula = adopted_box_formula(["cartons", index], formula, quantity_references[index])
        packaging_rows[carton_price_offsets[index]][1] = "=" + formula + (
            f"/{quantity_references[index]}" if len(cartons) > 1 else ""
        )
    paperboard_reference = f"{dimension_letters[0]}{packaging_start_row + paperboard_offset}"
    carton_price_references = [f"{dimension_letters[0]}{packaging_start_row + offset}" for offset in carton_price_offsets]
    packaging_rows[total_offset][1] = (
        f"=SUM({paperboard_reference}:{carton_price_references[-1]})" if len(cartons) > 1
        else f"=IFERROR(({carton_price_references[0]}+{paperboard_reference})/{packing_qty_reference},0)"
    )
    # Detail and management totals must follow the same visible formulas.
    for index, detail_offset in carton_detail_offsets.items():
        reference = carton_price_references[index] if len(cartons) > 1 else f"{dimension_letters[0]}{packaging_start_row + total_offset}"
        sheet.cell(detail_start_row + detail_offset, 4).value = f"={reference}"
        if not hasattr(sheet, "_quote_bindings"):
            sheet._quote_bindings = {}
        sheet._quote_bindings[f"D{detail_start_row + detail_offset}"] = (
            {"group": f"sales:cartons/{index}", "kind": "price"} if len(cartons) > 1 else
            {"groups": ["sales:" + "/".join(map(str, path)) for path in adopted], "kind": "source"})
    if paperboard_detail_offset is not None:
        sheet.cell(detail_start_row + paperboard_detail_offset, 4).value = f"={paperboard_reference}"

    if carton_inputs_incomplete:
        for offset in (cuft_offset, cbm_offset, paperboard_offset, *carton_price_offsets, total_offset):
            packaging_rows[offset][1] = ""

    for offset, values in enumerate(packaging_rows):
        row_index = packaging_start_row + offset
        for column, value in enumerate(values, start=side_start_column):
            _template_cell(
                sheet,
                row_index,
                column,
                value,
                color=TEMPLATE_BLUE if column == side_start_column and offset == total_offset else TEMPLATE_BLACK,
                horizontal=(
                    "left"
                    if column in {side_start_column, side_start_column + 1}
                    and offset not in dimension_row_offsets
                    else "center"
                ),
                wrap_text=False,
                size=(8 if justplay_basis and column == side_start_column and offset in dimension_row_offsets
                      else 11 if column in dimension_columns and offset in dimension_row_offsets else 10),
                number_format=(
                    "0.000000" if column == side_start_column + 1 and offset == cbm_offset else
                    "0.000_ "
                    if column == side_start_column + 1
                    and offset in {cuft_offset, paperboard_offset, *carton_price_offsets, total_offset}
                    else "@" if column == side_start_column + 1 and offset == packing_qty_offset and len(cartons) > 1
                    else None
                ),
                font_name="Times New Roman" if column in dimension_columns and offset in dimension_row_offsets else "宋体",
            )
    _apply_table_borders(
        sheet,
        packaging_start_row,
        packaging_start_row + len(packaging_rows) - 1,
        side_start_column,
        side_end_column,
    )

    function_start_row = packaging_start_row + len(packaging_rows) + 1
    function_end_row = function_start_row + 7
    _template_style_range(
        sheet,
        function_start_row,
        function_end_row,
        side_start_column,
        side_end_column,
    )
    sheet.merge_cells(
        start_row=function_start_row,
        start_column=side_start_column,
        end_row=function_end_row,
        end_column=side_end_column,
    )
    function_cell = sheet.cell(function_start_row, side_start_column)
    function_cell.value = f"功能介绍：{quote.remark or ''}"
    function_cell.font = Font(name="宋体", size=12, color=TEMPLATE_RED)
    function_cell.alignment = Alignment(
        horizontal="center",
        vertical="center",
        wrap_text=True,
    )
    _apply_table_borders(
        sheet,
        function_start_row,
        function_end_row,
        side_start_column,
        side_end_column,
    )

    # BuzzBee is the only customer whose internal workbook carries a separate
    # customer-facing color-box tier table. All other customers keep color-
    # box cost in the ordinary left-side "彩盒/内卡" detail row only.
    color_end_row = function_end_row
    if _is_buzzbee_customer(getattr(quote, "customer", "")):
        color_box = _dict_value(
            _dict_value(sales_payload.get("customer_quote_fields", {})).get("buzzbee", {})
        )
        color_tiers = _list_of_dicts(color_box.get("color_box_tiers", []))[:2]
        # Match the BuzzBee reference template: keep one completely blank row
        # between the function-introduction box and the quotation block.
        color_title_row = function_end_row + 2
        _template_style_range(
            sheet,
            color_title_row,
            color_title_row,
            side_start_column,
            side_start_column + 2,
        )
        sheet.merge_cells(
            start_row=color_title_row,
            start_column=side_start_column,
            end_row=color_title_row,
            end_column=side_start_column + 2,
        )
        _template_cell(
            sheet,
            color_title_row,
            side_start_column,
            "彩盒价格",
            wrap_text=False,
        )
        color_header_row = color_title_row + 1
        for column, label in enumerate(
            ("报客彩盒", "报客彩盒FSC", "MOQ数量"),
            start=side_start_column,
        ):
            _template_cell(sheet, color_header_row, column, label, wrap_text=False)
        for offset in range(2):
            row_index = color_header_row + 1 + offset
            tier = color_tiers[offset] if offset < len(color_tiers) else {}
            for column, value in enumerate(
                (
                    _number(tier.get("quote_price_hkd", "")),
                    _number(tier.get("fsc_price_hkd", "")),
                    _safe_text(tier.get("moq", "")),
                ),
                start=side_start_column,
            ):
                _template_cell(
                    sheet,
                    row_index,
                    column,
                    value,
                    color=TEMPLATE_RED,
                    wrap_text=False,
                    number_format=(
                        "0.00_);[Red]\\(0.00\\)"
                        if column in {side_start_column, side_start_column + 1}
                        else None
                    ),
                )
        color_end_row = color_header_row + 2
        _apply_table_borders(
            sheet,
            color_title_row,
            color_end_row,
            side_start_column,
            side_start_column + 2,
        )

    test_header_row = (
        color_end_row + 3
        if testing_fee_enabled and color_end_row > function_end_row
        else function_end_row + 2
        if testing_fee_enabled
        else None
    )
    testing_display_rows = (
        testing_fee_tiers or [
            {"moq": int(tier["moq"]), "unit_price_usd": 0.0}
            for tier in markup_tiers
        ]
        if testing_fee_enabled
        else []
    )
    if test_header_row is not None:
        _template_cell(
            sheet,
            test_header_row,
            side_start_column,
            "测试费用",
            wrap_text=False,
        )
        _template_cell(
            sheet,
            test_header_row,
            side_start_column + 1,
            testing_fee_total_usd,
            wrap_text=False,
            number_format='"US$"#,##0.00',
        )
        _template_cell(
            sheet,
            test_header_row,
            side_start_column + 2,
            "",
            wrap_text=False,
        )

    # Additional tax and Indonesia freight are direct costs.  They must remain
    # auditable as separate rows and must not be labelled as the percentage-
    # based miscellaneous charge calculated later from ``price * Q6``.  The
    # cost context has already applied the quote-region rule, so a mainland
    # quote reaches the exporter with an effective Indonesia freight of zero.
    direct_cost_rows = [
        ("附加税", _float_value(shipping.get("additional_tax_hkd"))),
        ("印尼运费", _float_value(cost_context.get("indonesia_freight_hkd"))),
    ]
    direct_cost_rows = [
        (label, amount)
        for label, amount in direct_cost_rows
        if amount > 0
    ]
    next_detail_row = detail_data_end_row + 1
    for label, amount in direct_cost_rows:
        for column, value in enumerate(("", label, label, amount), start=1):
            _template_cell(
                sheet,
                next_detail_row,
                column,
                value,
                horizontal="left" if column in {2, 3} else "center",
                wrap_text=False,
                number_format="0.000" if column == 4 else None,
                border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None,
            )
        next_detail_row += 1

    detail_formula_end_row = next_detail_row - 1
    freight_row: int | None = None
    lifting_row: int | None = None
    if route_rows and (freight_output_enabled or lifting_output_enabled):
        route_header_row = next_detail_row
        detail_formula_end_row = route_header_row
        for column, value in enumerate(("", "运输方案", "运输方案", ""), start=1):
            _template_cell(
                sheet,
                route_header_row,
                column,
                value,
                horizontal="left" if column in {2, 3} else "center",
                wrap_text=False,
                border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None,
            )
        for offset, route in enumerate(route_rows):
            _template_cell(
                sheet,
                route_header_row,
                route_start_column + offset,
                _safe_text(route.get("name") or route.get("item") or f"运输方案{offset + 1}"),
                wrap_text=False,
                border=None,
            )
        route_fee_rows: list[tuple[int, str, str]] = []
        next_route_fee_row, route_formulas = _write_transport_inputs(
            sheet, route_header_row + 1, route_rows, sales_section,
            f"${dimension_letters[0]}${packaging_start_row + cuft_offset}", quantity_references[0],
            freight_enabled=freight_output_enabled, lifting_enabled=lifting_output_enabled,
        )
        if freight_output_enabled:
            freight_row = next_route_fee_row
            route_fee_rows.append((freight_row, "运费", "freight_hkd"))
            next_route_fee_row += 1
        if lifting_output_enabled:
            lifting_row = next_route_fee_row
            route_fee_rows.append((lifting_row, "吊柜费", "lift_hkd"))
            next_route_fee_row += 1
        for row_index, label, value_key in route_fee_rows:
            _template_cell(
                sheet,
                row_index,
                2,
                label,
                horizontal="left",
                wrap_text=False,
                border=Border(left=TEMPLATE_MEDIUM),
            )
            _template_cell(
                sheet,
                row_index,
                3,
                label,
                horizontal="left",
                wrap_text=False,
                border=None,
            )
            _template_cell(sheet, row_index, 4, "", border=None)
            for offset, route in enumerate(route_rows):
                _template_cell(
                    sheet,
                    row_index,
                    route_start_column + offset,
                    route_formulas[offset][value_key],
                    wrap_text=False,
                    number_format="0.00",
                    border=None,
                )

    rendered_route_fee_rows = [row for row in (freight_row, lifting_row) if row is not None]
    subtotal_row = (max(rendered_route_fee_rows) + 1) if rendered_route_fee_rows else next_detail_row
    price_columns = [4, *range(route_start_column, route_end_column + 1)]
    for column in price_columns:
        _template_cell(
            sheet,
            subtotal_row,
            column,
            "",
            bold=True,
            wrap_text=False,
            number_format="0.00",
            border=Border(bottom=TEMPLATE_THIN),
        )
    sheet.cell(subtotal_row, 4).value = f"=SUM(D{detail_start_row}:D{detail_formula_end_row})"
    if rendered_route_fee_rows:
        for column in range(route_start_column, route_end_column + 1):
            letter = get_column_letter(column)
            route_fee_terms = "+".join(f"{letter}{row}" for row in rendered_route_fee_rows)
            sheet.cell(subtotal_row, column).value = f"=$D${subtotal_row}+{route_fee_terms}"

    pricing_rows: list[dict[str, int | float]] = []
    detached_detail_ranges: list[tuple[int, int]] = []
    pricing_groups = _list_of_dicts(shipping.get("pricing_groups", []))
    pricing_entries = purchase_entries
    split_pricing = shipping.get("pricing_mode") == "component" or len(pricing_groups) > 1
    standard_detail_split = (
        shipping.get("pricing_mode") == "standard" and len(pricing_groups) > 1
    )
    # Ordinary quotes with detached detail multipliers keep the original
    # subtotal row as the main-multiplier cost row.  This is the established
    # management-sheet flow: main cost/×/÷/quote first, followed by each
    # detached detail block, and then the original summary tables.
    pricing_start_row = subtotal_row if standard_detail_split else subtotal_row + 1
    if split_pricing:
        def detached_group_entries(
            index: int,
            group: dict[str, Any],
        ) -> list[dict[str, Any]]:
            if not standard_detail_split or index == 0:
                return []
            group_name = _safe_text(group.get("name"))
            group_markup = _float_value(group.get("markup"))
            return _ordinary_department_summary_entries([
                entry
                for entry in pricing_entries
                if _safe_text(entry.get("label")) == group_name
                and entry.get("markup_override") not in (None, "")
                and abs(
                    _float_value(entry.get("markup_override")) - group_markup
                )
                < 0.0000001
            ])

        group_layouts: list[dict[str, object]] = []
        next_group_row = pricing_start_row
        # The hidden calculation sheet also supplies frozen alternative
        # comparisons. Its component sum needs the same shared base as the
        # visible sheet (packaging plus additional tax).
        calculation_groups = list(pricing_groups)
        shared = _dict_value(shipping.get("global_pricing"))
        if not standard_detail_split and _float_value(shared.get("pricing_base_hkd")) > 0:
            calculation_groups.append({**shared, "name": "包装及附加税"})
        for index, group in enumerate(calculation_groups):
            entries = detached_group_entries(index, group)
            detail_row_start = next_group_row
            cost_row = detail_row_start + len(entries)
            markup_row = cost_row + 1
            settlement_row = cost_row + 2
            quote_row = cost_row + 3
            group_layouts.append(
                {
                    "index": index,
                    "group": group,
                    "entries": entries,
                    "detail_row_start": detail_row_start,
                    "cost_row": cost_row,
                    "markup_row": markup_row,
                    "settlement_row": settlement_row,
                    "quote_row": quote_row,
                }
            )
            next_group_row = quote_row + (
                2
                if standard_detail_split and index < len(pricing_groups) - 1
                else 1
            )

        group_quote_rows: list[int] = []
        detached_purchase_rows: set[int] = set()
        # Displayed assembly labels include headcount and productivity. Match
        # the source group even when two groups have the same name.
        assembly_rows = {
            label.source_key: detail_start_row + offset
            for offset, (_, category, label, _) in enumerate(detail_rows)
            if category == "装配工" and isinstance(label, SourceLabel)
        }
        first_markup_row = int(group_layouts[0]["markup_row"])
        for layout in group_layouts:
            index = int(layout["index"])
            group = layout["group"]
            assert isinstance(group, dict)
            entries = layout["entries"]
            assert isinstance(entries, list)
            detail_row_start = int(layout["detail_row_start"])
            cost_row = int(layout["cost_row"])
            markup_row = int(layout["markup_row"])
            settlement_row = int(layout["settlement_row"])
            quote_row = int(layout["quote_row"])
            group_quote_rows.append(quote_row)
            group_name = _safe_text(group.get("name")) or f"分项 {index + 1}"

            for entry_offset, entry in enumerate(entries):
                detail_row = detail_row_start + entry_offset
                category = ordinary_purchase_category(entry) if standard_detail_split else _pricing_entry_summary_category(entry)
                description = _purchase_detail_label(entry, category)
                entry_carton_index = next((
                    index for index, row in enumerate(cartons)
                    if str(entry.get("kind") or "") == "carton" and _safe_text(row.get("item")) == description
                ), None)
                source_row = assembly_rows.get(getattr(description, "source_key", "")) or next(
                    (
                        row
                        for row in range(detail_start_row, detail_formula_end_row + 1)
                        if _safe_text(sheet.cell(row, 2).value) == category
                        and _safe_text(sheet.cell(row, 3).value) == description
                        and (entry.get("kind") not in {"material", "packaging_material"}
                             or (sheet.cell(row, 1).value or "") == _pricing_entry_tax_tag(entry, line_tax=line_tax))
                        and row not in detached_purchase_rows
                    ),
                    None,
                )
                if entry_carton_index is not None:
                    source_row = detail_start_row + carton_detail_offsets[entry_carton_index]
                    description = _carton_detail_label(entry_carton_index, len(cartons))
                elif source_row is not None and entry.get("source_unit_price") is not None:
                    detached_purchase_rows.add(source_row)
                if source_row is None:
                    source_row = next(
                        (
                            row
                            for row in range(detail_start_row, detail_formula_end_row + 1)
                            if _safe_text(sheet.cell(row, 2).value) == category
                        ),
                        None,
                    )
                amount_numeric = _float_value(entry.get("amount_hkd"))
                carton_entry_formula = None
                if source_row is not None and amount_numeric > 0:
                    source_cell = sheet.cell(source_row, 4)
                    source_value = source_cell.value
                    amount_label = format(amount_numeric, ".10g")
                    if entry_carton_index is not None:
                        carton_entry_formula = str(source_value)
                        source_cell.value = "=0"
                        flat_terms = [term for term, (_, owner) in zip(flat_card_formulas, flat_card_row_offsets) if owner == entry_carton_index]
                        if paperboard_detail_offset is not None and flat_terms:
                            flat_formula = "+".join(flat_terms)
                            carton_entry_formula += f"+({flat_formula})"
                            flat_cell = sheet.cell(detail_start_row + paperboard_detail_offset, 4)
                            flat_cell.value = f"=({str(flat_cell.value)[1:]})-({flat_formula})"
                    elif isinstance(source_value, str) and source_value.startswith("="):
                        detached_amount = _pricing_entry_amount(entry)
                        detached_expression = str(detached_amount)[1:] if isinstance(detached_amount, str) else amount_label
                        source_cell.value = "=0" if source_value[1:] == detached_expression else f"=({source_value[1:]})-({detached_expression})"
                    else:
                        remaining = _float_value(source_value) - amount_numeric
                        source_cell.value = 0.0 if abs(remaining) < 0.0000001 else remaining
                    if entry.get("kind") == "department_summary" and source_cell.value == 0.0:
                        # The same worksheet row contains packaging fields on
                        # the right. Clear only the empty left-side detail.
                        for column in (1, 2, 3):
                            sheet.cell(source_row, column).value = ""
                amount_formula = carton_entry_formula or _pricing_entry_amount(entry)
                if not (
                    isinstance(amount_formula, str) and amount_formula.startswith("=")
                ):
                    amount_formula = f"={format(_float_value(amount_formula), '.10g')}"
                for column, value in enumerate(
                    (
                        _pricing_entry_tax_tag(entry, line_tax=line_tax),
                        category,
                        description,
                        amount_formula,
                    ),
                    start=1,
                ):
                    _template_cell(
                        sheet,
                        detail_row,
                        column,
                        value,
                        horizontal="left" if column in {2, 3} else "center",
                        wrap_text=False,
                        number_format="0.000" if column == 4 else None,
                        border=(
                            Border(left=TEMPLATE_MEDIUM)
                            if column == 1 and not standard_detail_split
                            else None
                        ),
                    )
                for column in range(route_start_column, route_end_column + 1):
                    _template_cell(
                        sheet,
                        detail_row,
                        column,
                        f"=$D${detail_row}",
                        wrap_text=False,
                        number_format="0.000",
                        border=None,
                    )

            if entries:
                detached_detail_ranges.append(
                    (detail_row_start, detail_row_start + len(entries) - 1)
                )

            _template_cell(sheet, cost_row, 2, group_name, horizontal="left", wrap_text=False, border=None)
            _template_cell(sheet, cost_row, 3, "成本", horizontal="right", wrap_text=False, border=None)
            _template_cell(sheet, markup_row, 3, "×", horizontal="right", wrap_text=False, border=None)
            _template_cell(sheet, settlement_row, 3, "÷", horizontal="right", wrap_text=False, border=None)
            _template_cell(
                sheet,
                quote_row,
                2,
                f"{group_name}报价",
                horizontal="left",
                wrap_text=False,
                border=(
                    None
                    if standard_detail_split
                    else Border(bottom=TEMPLATE_THIN)
                ),
            )
            for column in price_columns:
                letter = get_column_letter(column)
                pricing_base = _float_value(
                    group.get("pricing_base_hkd", group.get("cost_hkd"))
                )
                if standard_detail_split and index == 0 and column == 4:
                    # The main multiplier reuses the original subtotal row.
                    # Preserve its SUM formula instead of replacing it with a
                    # circular self-reference such as ``=D38``.
                    cost_value: object = sheet.cell(cost_row, column).value
                elif standard_detail_split and index > 0 and entries and column == 4:
                    cost_value = (
                        f"=SUM(D{detail_row_start}:D{cost_row - 1})"
                    )
                elif standard_detail_split and column != 4:
                    cost_value = f"=$D${cost_row}"
                else:
                    cost_value = pricing_base
                if index == 0 and column != 4 and rendered_route_fee_rows:
                    route_fee_terms = "+".join(f"{letter}{row}" for row in rendered_route_fee_rows)
                    cost_value = f"=$D${cost_row}+{route_fee_terms}"
                _template_cell(sheet, cost_row, column, cost_value, wrap_text=False, number_format="0.000", border=None)
                _template_cell(
                    sheet,
                    markup_row,
                    column,
                    (
                        _float_value(group.get("markup"))
                        if column == 4
                        else f"=$D${markup_row}"
                    ),
                    wrap_text=False,
                    number_format="0.00",
                    border=None,
                )
                _template_cell(
                    sheet,
                    settlement_row,
                    column,
                    "=1-$Q$6" if column == 4 else f"=$D${settlement_row}",
                    wrap_text=False,
                    number_format="0.0000",
                    border=Border(bottom=TEMPLATE_THIN),
                )
                _template_cell(sheet, quote_row, column, f"={letter}{cost_row}*{letter}{markup_row}/{letter}{settlement_row}", bold=True, wrap_text=False, number_format="0.00", border=Border(bottom=TEMPLATE_THIN))
            if standard_detail_split:
                # Ordinary-customer multiplier segments use horizontal
                # separators only, matching the released management sheet.
                for column in price_columns:
                    _replace_border_sides(
                        sheet.cell(detail_row_start, column),
                        top=TEMPLATE_THIN,
                    )
            else:
                _apply_outline_border(
                    sheet,
                    detail_row_start,
                    quote_row,
                    2,
                    max(price_columns),
                    TEMPLATE_MEDIUM,
                )
    if split_pricing and not (standard_detail_split and len(markup_tiers) > 1):
        total_quote_row = next_group_row
        usd_row = total_quote_row + 1
        included_row = total_quote_row + 2 if testing_fee_enabled else usd_row
        _template_cell(
            sheet,
            total_quote_row,
            2,
            "报价合计",
            horizontal="left",
            wrap_text=False,
            bold=True,
            border=(
                None
                if standard_detail_split
                else Border(bottom=TEMPLATE_THIN)
            ),
        )
        if testing_fee_enabled:
            _template_cell(sheet, included_row, 2, "包含测试费用（US）：", horizontal="left", wrap_text=False, border=None)
        for column in price_columns:
            letter = get_column_letter(column)
            quote_terms = "+".join(f"{letter}{row}" for row in group_quote_rows) or "0"
            if shipping.get("pricing_mode") == "component" and _float_value(shipping.get("customer_supplied_hkd")):
                quote_terms += f"+{_float_value(shipping['customer_supplied_hkd'])}"
            _template_cell(sheet, total_quote_row, column, f"={quote_terms}", bold=True, wrap_text=False, number_format="0.00", border=Border(bottom=TEMPLATE_THIN))
            _template_cell(sheet, usd_row, column, f"={letter}{total_quote_row}/$R$4", bold=True, wrap_text=False, number_format="0.00", border=None)
            if testing_fee_enabled:
                _template_cell(sheet, included_row, column, f"={letter}{usd_row}", bold=True, wrap_text=False, number_format="0.00", border=None)
        pricing_rows.append({
            "moq": int(active_tier["moq"]),
            "markup": float(active_tier["markup"]),
            "markup_row": first_markup_row,
            "settlement_row": first_markup_row + 1,
            "quote_row": total_quote_row,
            "usd_row": usd_row,
            "included_row": included_row,
        })
    else:
        # Cost and detached detail blocks are shared across all output tiers.
        # Only the main cost (including that column's route fees) changes rate.
        if standard_detail_split:
            pricing_start_row = next_group_row + 1
        pricing_row_stride = 6 if testing_fee_enabled else 5
        for index, tier in enumerate(markup_tiers):
            markup_row = pricing_start_row + index * pricing_row_stride
            settlement_row = markup_row + 1
            quote_row = markup_row + 2
            usd_row = markup_row + 3
            included_row = markup_row + 4 if testing_fee_enabled else usd_row
            pricing_rows.append({
                "moq": int(tier["moq"]),
                "markup": float(tier["markup"]),
                "markup_row": markup_row,
                "settlement_row": settlement_row,
                "quote_row": quote_row,
                "usd_row": usd_row,
                "included_row": included_row,
            })
            _template_cell(sheet, markup_row, 3, "×", border=None, horizontal="right")
            _template_cell(sheet, settlement_row, 3, "÷", border=None, horizontal="right")
            _template_cell(sheet, quote_row, 2, f"报价（{_moq_label(tier['moq'])}）", horizontal="left", wrap_text=False, border=Border(bottom=TEMPLATE_THIN))
            if testing_fee_enabled:
                _template_cell(sheet, included_row, 2, "包含测试费用（US）：", horizontal="left", wrap_text=False, border=None)
            for column in price_columns:
                letter = get_column_letter(column)
                rate = float(tier["markup"])
                if standard_detail_split:
                    if tier["is_active"]:
                        rate = f"=$D${first_markup_row}"
                    elif column != 4:
                        rate = f"=$D${markup_row}"
                _template_cell(sheet, markup_row, column, rate, wrap_text=False, number_format="0.00", border=None)
                _template_cell(sheet, settlement_row, column, "=1-$Q$6", wrap_text=False, number_format="0.0000", border=Border(bottom=TEMPLATE_THIN))
                formula = f"={letter}{subtotal_row}*{letter}{markup_row}/{letter}{settlement_row}"
                if standard_detail_split:
                    formula += "".join(f"+{letter}{row}" for row in group_quote_rows[1:])
                _template_cell(sheet, quote_row, column, formula, bold=True, wrap_text=False, number_format="0.00", border=Border(bottom=TEMPLATE_THIN))
                _template_cell(sheet, usd_row, column, f"={letter}{quote_row}/$R$4", bold=True, wrap_text=False, number_format="0.00", border=None)
                if testing_fee_enabled:
                    _template_cell(sheet, included_row, column, f"={letter}{usd_row}", bold=True, wrap_text=False, number_format="0.00", border=None)
    pricing_end_row = pricing_rows[-1]["included_row"]
    pricing_by_moq = {int(row["moq"]): row for row in pricing_rows}
    active_pricing = pricing_by_moq.get(int(active_tier["moq"]), pricing_rows[-1])
    edu_route_column = None
    if edu_molding_detail_indices:
        sheet._quote_output_price_cell = f"D{active_pricing['quote_row']}"
    if is_edu and rendered_route_fee_rows:
        sheet._edu_offer_cells = {}
        _highlight_edu_route_prices(sheet, route_rows, route_start_column, pricing_by_moq)
        selected = sheet._edu_offer_cells.get(str(active_pricing["moq"]), [])
        if len(selected) == 1:
            edu_route_column = sheet[selected[0]].column_letter
            sheet._quote_output_price_cell = selected[0]
        sheet._edu_amount_cells = [
            f"D{row}" for row in range(detail_start_row, detail_data_end_row + 1)
        ] + [f"D{subtotal_row}", f"E{mold_total_row}"]
        # A detail with its own rate is subtracted from the main block. Its
        # own subtotal follows the last detail row and belongs in the BOM once.
        for start, end in detached_detail_ranges:
            sheet._edu_amount_cells.extend(f"D{r}" for r in range(start, end + 2))
        for refs in sheet._edu_offer_cells.values():
            if len(refs) == 1:
                sheet._edu_amount_cells.extend(f"{sheet[refs[0]].column_letter}{r}" for r in rendered_route_fee_rows)

    test_adjusted_cells: dict[int, str] = {}
    for offset, test_tier in enumerate(testing_display_rows, start=1):
        assert test_header_row is not None
        row_index = test_header_row + offset
        moq = int(test_tier["moq"])
        _template_cell(
            sheet,
            row_index,
            side_start_column,
            moq,
            wrap_text=False,
            number_format="#,##0",
        )
        _template_cell(
            sheet,
            row_index,
            side_start_column + 1,
            _float_value(test_tier.get("unit_price_usd")),
            wrap_text=False,
            number_format='"US$"0.00',
        )
        pricing = pricing_by_moq.get(moq)
        if pricing is not None:
            adjusted_formula = (
                f"={get_column_letter(side_start_column + 1)}{row_index}"
                f"*D{pricing['markup_row']}"
            )
        else:
            adjusted_formula = (
                f"={get_column_letter(side_start_column + 1)}{row_index}"
                f"*D{active_pricing['markup_row']}"
            )
        _template_cell(
            sheet,
            row_index,
            side_start_column + 2,
            adjusted_formula,
            wrap_text=False,
            number_format='"US$"0.00',
        )
        test_adjusted_cells[moq] = (
            f"${get_column_letter(side_start_column + 2)}${row_index}"
        )
    test_end_row = function_end_row
    if test_header_row is not None:
        test_end_row = test_header_row + len(testing_display_rows)
        _apply_table_borders(
            sheet,
            test_header_row,
            test_end_row,
            side_start_column,
            side_start_column + 2,
        )
    for pricing in pricing_rows:
        adjusted_reference = test_adjusted_cells.get(int(pricing["moq"]))
        if adjusted_reference is None:
            continue
        for column in price_columns:
            letter = get_column_letter(column)
            sheet.cell(int(pricing["included_row"]), column).value = (
                f"={letter}{pricing['usd_row']}+{adjusted_reference}"
            )

    adaptive_content_end_row = max(
        int(pricing_end_row),
        test_end_row,
        color_end_row,
        function_end_row,
    )

    if is_edu:
        adaptive_content_end_row = _write_edu_offers(
            sheet, adaptive_content_end_row + 2, active_pricing["moq"], freight_row, lifting_row,
            route_header_row if rendered_route_fee_rows else None,
        )
    # C:P — formula-driven summary, anchored below whichever of the adaptive
    # left/right regions is longer. Detached multiplier details remain in the
    # original row flow and are aggregated directly by the summary formulas.
    summary_start_row = adaptive_content_end_row + 2
    amount_format = "0.00_);[Red]\\(0.00\\)"
    summary_detail_ranges = [
        (detail_start_row, detail_formula_end_row),
        *detached_detail_ranges,
    ]

    def sum_category(label_cell: str) -> str:
        return "=" + "+".join(
            f"SUMIF($B${start}:$B${end},{label_cell},$D${start}:$D${end})"
            for start, end in summary_detail_ranges
        )

    additional_tax_formula = sum_category('"附加税"')[1:]
    indonesia_formula = sum_category('"印尼运费"')[1:]

    def style_summary_pair(
        header_row: int,
        headers: list[object],
        values: list[object],
        *,
        first_header_fill: str | None = None,
    ) -> None:
        for column in range(3, 17):
            index = column - 3
            header = headers[index] if index < len(headers) else ""
            value = values[index] if index < len(values) else ""
            fill = None
            if column == 3:
                fill = first_header_fill
            elif column <= 14:
                fill = "FFFF00"
            _template_cell(
                sheet,
                header_row,
                column,
                header,
                bold=column == 4,
                color=TEMPLATE_BLACK,
                fill=fill,
                size=10,
                wrap_text=False,
                number_format=amount_format,
            )
            _template_cell(
                sheet,
                header_row + 1,
                column,
                value,
                bold=column == 4,
                color=TEMPLATE_BLACK,
                size=10,
                wrap_text=False,
                number_format=amount_format,
            )

    first_header_row = summary_start_row
    first_value_row = first_header_row + 1
    style_summary_pair(
        first_header_row,
        ["旺季价", "货价", "料价", "吹气", "搪胶", "车发", "车衣", "五金", "电子", "马达", "吸塑", "彩盒/内卡"],
        [
            (f"{_moq_label(active_pricing['moq'])} · {route_rows[sheet[selected[0]].column - route_start_column].get('name', '')} 货价"
             if edu_route_column else "EDU 路线待核（出厂价）" if is_edu else "按出厂货价核"),
            f"={edu_route_column or 'D'}{active_pricing['quote_row']}",
            sum_category(f"E{first_header_row}"),
            sum_category(f"F{first_header_row}"),
            sum_category(f"G{first_header_row}"),
            sum_category(f"H{first_header_row}"),
            sum_category(f"I{first_header_row}"),
            sum_category(f"J{first_header_row}"),
            sum_category(f"K{first_header_row}"),
            sum_category(f"L{first_header_row}"),
            sum_category(f"M{first_header_row}"),
            sum_category(f"N{first_header_row}"),
        ],
        first_header_fill="FFC000",
    )

    second_header_row = summary_start_row + 3
    second_value_row = second_header_row + 1
    third_header_row = summary_start_row + 6
    third_value_row = third_header_row + 1
    tax_header_row = summary_start_row + 9
    deduction_row = tax_header_row + 3
    style_summary_pair(
        second_header_row,
        ["ABS料价成本", "未减税前码数", "减税后码数", "电池", "利宝/说明书", "电镀", "其他外购", "纸箱", "运费", "吊柜费", "杂项", "不含人工成本"],
        [
            f'=SUMIF($D${mold_start_row}:$D${mold_end_row},"*ABS*",$K${mold_start_row}:$K${mold_end_row})',
            f"=IFERROR(D{first_value_row}/N{third_value_row},0)",
            f"=IFERROR(D{first_value_row}/P{deduction_row},0)",
            sum_category(f"F{second_header_row}"),
            sum_category(f"G{second_header_row}"),
            sum_category(f"H{second_header_row}"),
            sum_category(f"I{second_header_row}"),
            sum_category(f"J{second_header_row}"),
            f"={edu_route_column}{freight_row}" if edu_route_column and freight_row else 0.0,
            f"={edu_route_column}{lifting_row}" if edu_route_column and lifting_row else 0.0,
            f"=D{first_value_row}*$Q$6",
            (
                f"=SUM(E{first_value_row}:N{first_value_row},"
                f"F{second_value_row}:M{second_value_row},G{third_value_row})"
                f"+({additional_tax_formula})+({indonesia_formula})"
            ),
        ],
    )
    sheet.cell(second_header_row, 3).fill = PatternFill(fill_type=None)
    sheet.cell(second_header_row, 4).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_BLUE)
    sheet.cell(second_header_row, 5).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_RED)
    sheet.cell(second_value_row, 4).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_BLUE)
    sheet.cell(second_value_row, 5).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_RED)

    style_summary_pair(
        third_header_row,
        ["ABS占货价%", "", "啤工", "喷油工", "油漆", "装配工", "人工比例", "毛利", "毛利率", "利润", "利润率", "总成本"],
        [
            f"=IFERROR(C{second_value_row}/D{first_value_row},0)",
            "",
            sum_category(f"E{third_header_row}"),
            sum_category(f"F{third_header_row}"),
            sum_category(f"G{third_header_row}"),
            sum_category(f"H{third_header_row}"),
            f"=IFERROR((E{third_value_row}+F{third_value_row}+H{third_value_row})/D{first_value_row},0)",
            f"=D{first_value_row}-N{second_value_row}",
            f"=IFERROR(J{third_value_row}/D{first_value_row},0)",
            f"=D{first_value_row}-N{third_value_row}",
            f"=IFERROR(L{third_value_row}/D{first_value_row},0)",
            f"=N{second_value_row}+E{third_value_row}+F{third_value_row}+H{third_value_row}",
        ],
    )
    sheet.cell(third_header_row, 3).fill = PatternFill(fill_type=None)
    sheet.cell(third_value_row, 3).number_format = "0.0%"
    for column in (9, 11, 13):
        sheet.cell(third_value_row, column).number_format = "0.0%"
    sheet.cell(third_header_row, 14).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_BLUE)
    sheet.cell(third_value_row, 14).font = Font(name="宋体", size=10, bold=True, color=TEMPLATE_BLUE)

    tax_headers = ["人民币外购件成本", "含税13%类成本", ""] + [
        _safe_text(t4.get(key, {}).get("label", "")) for key in _TAX_COLUMNS
    ]
    for column in range(3, 17):
        value = tax_headers[column - 3] if column - 3 < len(tax_headers) else ""
        _template_cell(
            sheet,
            tax_header_row,
            column,
            value,
            color=TEMPLATE_BLACK,
            fill=TEMPLATE_SKY if 6 <= column <= 14 else None,
            size=10,
            wrap_text=False,
        )

    tax_amount_row = tax_header_row + 1
    for column in range(3, 17):
        if column <= 5:
            value: object = ""
            number_format = amount_format
        elif 6 <= column <= 14:
            key = _TAX_COLUMNS[column - 6]
            rate_percent = t4.get(key, {}).get("rate_percent")
            value = (
                ""
                if t4.get(key, {}).get("rate_percent") is None
                else _float_value(rate_percent) / 100 if line_tax else _percent_fraction(rate_percent)
            )
            number_format = "0.00%"
        elif column == 15:
            value = "合计减税"
            number_format = amount_format
        else:
            value = "减税后成本"
            number_format = amount_format
        _template_cell(
            sheet,
            tax_amount_row,
            column,
            value,
            bold=column in {15, 16},
            color=TEMPLATE_RED if column in {15, 16} else TEMPLATE_BLACK,
            fill=TEMPLATE_SKY if 6 <= column <= 14 else None,
            size=9 if column in {15, 16} else 10,
            wrap_text=False,
            number_format=number_format,
        )

    for column in range(3, 17):
        _template_cell(
            sheet,
            deduction_row,
            column,
            "",
            bold=column in {15, 16},
            color=TEMPLATE_RED if column in {15, 16} else TEMPLATE_BLACK,
            fill=TEMPLATE_SKY if 6 <= column <= 14 else None,
            size=9 if column in {15, 16} else 10,
            wrap_text=False,
            number_format=amount_format,
        )
    _write_tax_formulas(sheet, rr2_cost_summary, t4, first_value_row, summary_detail_ranges, line_tax, outer_right_column)

    # Workbook presentation/printing settings.
    tax_point_width = max([2, *(len(key.removeprefix("purchase_tax_")) for key in t4
                                if key.startswith("purchase_tax_"))])
    widths = {
        "A": tax_point_width + 3.5 if line_tax else 3.5833333333,
        "B": 7.5,
        "C": 26.5,
        "D": 10.3333333333,
        "E": 12.625,
        "F": 16.75,
        "G": 13,
        "H": 13,
        "I": 13,
        "J": 13,
        "K": 11.0833333333,
        "L": 13,
        "M": 13,
        "N": 10.3333333333,
        "O": 8.25,
        "P": 13,
        "Q": 13,
        "R": 13,
    }
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for column in range(19, outer_right_column + 1):
        sheet.column_dimensions[get_column_letter(column)].width = 13
    _add_product_image_to_region(
        sheet,
        attachments,
        min_row=8,
        max_row=packaging_start_row - 1,
        min_column=side_start_column,
        max_column=side_end_column,
    )
    for row in range(summary_start_row, deduction_row + 1):
        sheet.row_dimensions[row].height = 15
    if is_edu:
        sheet.cell(first_value_row, 3).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sheet.row_dimensions[first_value_row].height = 30
    for row in (summary_start_row + 2, summary_start_row + 5, summary_start_row + 8):
        sheet.row_dimensions[row].height = 7
    sheet.row_dimensions[tax_header_row + 2].height = 6
    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    sheet.freeze_panes = "A8"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = 0.2
    sheet.page_margins.right = 0.2
    sheet.page_margins.top = 0.35
    sheet.page_margins.bottom = 0.35
    _apply_outline_border(
        sheet,
        1,
        deduction_row,
        1,
        outer_right_column,
        TEMPLATE_MEDIUM,
    )
    _apply_outline_border(
        sheet,
        7,
        7,
        1,
        outer_right_column,
        TEMPLATE_MEDIUM,
    )
    sheet.print_area = (
        f"A1:{get_column_letter(outer_right_column)}{deduction_row}"
    )
    sheet.sheet_properties.outlinePr.summaryBelow = True
    if shipping.get("pricing_mode") == "component" and pricing_groups:
        _replace_with_component_summary_sheet(
            workbook,
            quote,
            sections,
            rr2_cost_summary,
            attachments,
            sales_payload=sales_payload,
            side_start_column=side_start_column,
            side_end_column=side_end_column,
            outer_right_column=outer_right_column,
        )


def _justplay_electronic_category(name: object, specification: object = "") -> str:
    """Classify purchased parts, keeping holders/contacts and PCB assemblies in PCB."""
    value = _plain_text(name).upper()
    if re.search(r"电池(?:盒|座|片|扣|弹簧)|BATTERY\s*(?:HOLDER|BOX|CONTACT|CLIP)|PCB", value):
        return "PCB"
    if re.search(r"电池|BATTER(?:Y|IES)", value):
        return "电池"
    if re.search(r"喇叭|扬声器|SPEAKER|LOUDSPEAKER", value):
        return "喇叭"
    if re.search(r"(?<![A-Z])LEDS?(?![A-Z])|发光二极管", value):
        return "LED"
    if re.search(r"(?<![A-Z])IC(?![A-Z])|集成电路|芯片", value):
        return "IC"
    # Imported child rows often have no name, only a specification.
    if not value and specification:
        return _justplay_electronic_category(specification)
    return "PCB"


def _justplay_electronic_source_parts(section: InternalQuoteSection | None) -> list[dict[str, Any]]:
    """Read original calculated line costs, before the summary's overhead allocation."""
    payload = _section_payload(section)
    source_rows: list[dict[str, Any]] = []

    def walk(rows, parent_name="", parent_component=""):
        for row in _list_of_dicts(rows):
            name = _plain_text(row.get("item")) or parent_name
            component = _plain_text(row.get("pricing_component_id")) or parent_component
            walk(row.get("children"), name, component)
            source_rows.append({**row, "source_name": name, "pricing_component_id": component})

    if payload.get("quote_mode") == "quick":
        walk(payload.get("quick_quotes"))
    else:
        walk(payload.get("components"))
    lines = _purchase_source_lines(section)
    # The calculator emits children before parents. Only pair identical row
    # sequences; a legacy snapshot must never borrow another row's identity.
    paired = len(source_rows) == len(lines) and all(
        _plain_text(source.get("item")) == _plain_text(line.get("item"))
        for source, line in zip(source_rows, lines)
    )
    result = []
    for index, line in enumerate(lines):
        source = source_rows[index] if paired else line
        name = source.get("source_name", line.get("item"))
        specification = source.get("specification", line.get("specification", ""))
        result.append({
            "source_amount": _pricing_entry_amount(line),
            "source_path": line.get("source_path"),
            "section": "electronic",
            "category": _justplay_electronic_category(name, specification),
            "name": _plain_text(name),
            "specification": _plain_text(specification),
            "quantity": line.get("quantity"),
            "unit": line.get("unit", ""),
            "amount_hkd": _float_value(line.get("amount_hkd", line.get("line_hkd"))),
            "pricing_component_id": line.get("pricing_component_id") or source.get("pricing_component_id", ""),
        })
    return result


def _replace_with_component_summary_sheet(
    workbook: Workbook,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    rr2_cost_summary: dict[str, Any],
    attachments: list[InternalQuoteAttachment] | None,
    *,
    sales_payload: dict[str, Any],
    side_start_column: int,
    side_end_column: int,
    outer_right_column: int,
) -> None:
    """Replace the compact JustPlay view with the released component layout.

    The original formula sheet is retained as a hidden calculation source for
    the unchanged carton, testing-fee and final cost-summary blocks.  The first
    visible sheet then mirrors the business workbook: each component owns one
    complete molding/cost/pricing segment, followed by one packaging and
    transport segment and one final summary.
    """

    source = workbook["报价明细"]
    source.title = "_报价明细计算"
    target = workbook.create_sheet("报价明细", 0)
    target._quote_material_cells = source._quote_material_cells
    line_tax = _uses_line_tax(quote, rr2_cost_summary)
    shipping = _dict_value(rr2_cost_summary.get("shipping_pricing", {}))
    pricing_groups = _list_of_dicts(shipping.get("pricing_groups", []))
    pricing_entries = _purchase_pricing_entries(_list_of_dicts(shipping.get("pricing_entries", [])), sections)
    global_pricing = _dict_value(shipping.get("global_pricing", {}))
    global_entries = _purchase_pricing_entries(_list_of_dicts(global_pricing.get("entries", [])), sections)
    customer_supplied_entries = _list_of_dicts(_dict_value(shipping.get("customer_supplied_pricing", {})).get("entries", []))
    by_code = {section.department: section for section in sections}
    cartons = _list_of_dicts(sales_payload.get("cartons", []))
    source_summary_start = next(
        (
            row
            for row in range(1, source.max_row + 1)
            if str(source.cell(row, 3).value or "") == "旺季价"
        ),
        source.max_row + 1,
    )
    source_packaging_start = next(
        (
            row
            for row in range(8, source_summary_start)
            if str(source.cell(row, side_start_column).value or "").startswith(
                ("外箱", "内箱", "彩盒尺寸", "产品尺寸")
            )
        ),
        source_summary_start,
    )
    source_packaging_total_row = next(
        (
            row
            for row in range(source_packaging_start, source_summary_start)
            if str(source.cell(row, side_start_column).value or "") == "合计"
        ),
        None,
    )

    def copy_cell(source_cell, target_cell, *, link_computed: bool = False) -> None:
        value = source_cell.value
        if link_computed and value not in (None, ""):
            if isinstance(value, str) and not value.startswith("="):
                target_cell.value = value
            else:
                target_cell.value = (
                    f"={quote_sheetname(source.title)}!{source_cell.coordinate}"
                )
        else:
            target_cell.value = value
        if source_cell.has_style:
            target_cell.font = copy(source_cell.font)
            target_cell.fill = copy(source_cell.fill)
            target_cell.border = copy(source_cell.border)
            target_cell.alignment = copy(source_cell.alignment)
            target_cell.protection = copy(source_cell.protection)
            target_cell.number_format = source_cell.number_format
        if source_cell.hyperlink is not None:
            target_cell._hyperlink = copy(source_cell.hyperlink)
        if source_cell.comment is not None:
            target_cell.comment = copy(source_cell.comment)

    def copy_block(
        min_row: int,
        max_row: int,
        min_column: int,
        max_column: int,
        destination_row: int,
        *,
        link_computed: bool = False,
    ) -> int:
        row_offset = destination_row - min_row
        for source_row in range(min_row, max_row + 1):
            target_row = source_row + row_offset
            target.row_dimensions[target_row].height = source.row_dimensions[source_row].height
            for column in range(min_column, max_column + 1):
                copy_cell(
                    source.cell(source_row, column),
                    target.cell(target_row, column),
                    link_computed=link_computed,
                )
        for merged_range in list(source.merged_cells.ranges):
            if (
                merged_range.min_row >= min_row
                and merged_range.max_row <= max_row
                and merged_range.min_col >= min_column
                and merged_range.max_col <= max_column
            ):
                target.merge_cells(
                    start_row=merged_range.min_row + row_offset,
                    start_column=merged_range.min_col,
                    end_row=merged_range.max_row + row_offset,
                    end_column=merged_range.max_col,
                )
        return max_row + row_offset

    for column in range(1, outer_right_column + 1):
        letter = get_column_letter(column)
        target.column_dimensions[letter].width = source.column_dimensions[letter].width
        target.column_dimensions[letter].hidden = source.column_dimensions[letter].hidden
    copy_block(1, 7, 1, outer_right_column, 1)
    material_reference_cells: list[tuple[str, float, str]] = []
    machine_reference_cells: list[tuple[str, float, str]] = []
    for header_row, start_column, end_column in (
        (1, 4, 13),
        (3, 4, 11),
        (5, 4, 13),
    ):
        candidates = (
            machine_reference_cells if header_row == 5 else material_reference_cells
        )
        for column in range(start_column, end_column + 1):
            label = _safe_text(source.cell(header_row, column).value)
            price = _float_value(source.cell(header_row + 1, column).value)
            if label and price > 0:
                candidates.append(
                    (
                        label,
                        price,
                        f"{get_column_letter(column)}${header_row + 1}",
                    )
                )

    mold_lines = _molding_cost_lines(by_code.get("molding"))
    component_ids = {str(group.get("id") or "") for group in pricing_groups}
    default_component_id = str(pricing_groups[0].get("id") or "")

    def assigned_component_id(row: dict[str, Any]) -> str:
        component_id = str(row.get("pricing_component_id") or "")
        return component_id if component_id in component_ids else default_component_id

    component_usd_rows: list[int] = []
    component_mold_ranges: list[tuple[int, int]] = []
    visible_detail_ranges: list[tuple[int, int]] = []
    customer_supplied_cost_rows: list[int] = []
    separate_departments = (("electronic", "电子"), ("sewing", "车缝"), ("hair", "车发"))
    separate_codes = {code for code, _ in separate_departments}
    electronic_parts = _justplay_electronic_source_parts(by_code.get("electronic"))

    def render_department_block(start_row, component_id, component_name, department_name, entries, markup):
        _template_cell(target, start_row, 3, f"{component_name} · {department_name}",
                       color=TEMPLATE_BLUE, fill="FFFF00", bold=True, horizontal="left", wrap_text=False)
        _template_cell(target, start_row, 4, "出厂价", wrap_text=False)
        row = start_row + 1
        if department_name == "电子":
            electronic_entries = [entry for entry in entries if entry.get("section") == "electronic"]
            battery_entries = [entry for entry in entries if entry.get("section") != "electronic"]
            parts = [part for part in electronic_parts if assigned_component_id(part) == component_id]
            if not parts:
                # Old/manual snapshots may not retain the source section. Keep
                # their amount intact, classifying only the labels they do have.
                parts = [{"category": _justplay_electronic_category(entry.get("label")),
                          "name": _safe_text(entry.get("label")), "specification": "",
                          "amount_hkd": _float_value(entry.get("amount_hkd"))}
                         for entry in electronic_entries]
            buckets = {key: sum(part["amount_hkd"] for part in parts if part["category"] == key)
                       for key in ("IC", "LED", "喇叭", "电池")}
            included_battery = buckets["电池"]
            external_battery = sum(_float_value(entry.get("amount_hkd")) for entry in battery_entries)
            electronic_total = sum(_float_value(entry.get("amount_hkd")) for entry in electronic_entries)
            residual = electronic_total - included_battery - sum(buckets[key] for key in ("IC", "LED", "喇叭"))
            if residual < -0.0005:
                raise ValueError(f"{component_name}电子总价不足以覆盖 IC、LED、喇叭和电池明细，请核对上传报价及配件归属")
            # The visible source total excludes batteries. If a battery came
            # from the electronic quote, subtract it here before adding its
            # standalone detail, preserving the authoritative component total.
            _merge_and_style(target, f"F{start_row}:G{start_row}", "电子总价 HKD（不含电池）", size=9)
            detail_values = []
            for key in ("IC", "LED", "喇叭", "PCB", "电池"):
                category = "电池" if key == "电池" else "电子"
                selected = [part for part in parts if part["category"] == key and part["amount_hkd"] > 0]
                for part in selected:
                    label = _purchase_detail_label({**part, "kind": "electronic_component", "label": part["name"]}, key)
                    detail_values.append(("¥13%", category, label, part.get("source_amount", part["amount_hkd"])))
                if key == "PCB":
                    pcb_offset = len(detail_values)
                    label = "PCB其他费用/调整" if selected else "PCB"
                    detail_values.append(("¥13%", category, label, f"=H{start_row}-SUM(D{row}:D{row + pcb_offset - 1})"))
                if key == "电池":
                    for entry in battery_entries:
                        detail_values.append((_pricing_entry_tax_tag(entry, line_tax=line_tax), category, _purchase_detail_label(entry, key),
                                              _pricing_entry_amount(entry)))
                if not selected and key != "PCB" and not (key == "电池" and battery_entries):
                    detail_values.append(("¥13%", category, key, 0))
            total_formula = f"={format(electronic_total, '.12g')}"
            if included_battery:
                battery_start = row + pcb_offset + 1
                total_formula += f"-SUM(D{battery_start}:D{row + len(detail_values) - 1})"
                if external_battery:
                    total_formula += f"+{format(external_battery, '.12g')}"
            _template_cell(target, start_row, 8, total_formula, number_format="0.000")
        else:
            detail_values = [(_pricing_entry_tax_tag(entry, line_tax=line_tax), _pricing_entry_summary_category(entry),
                              _purchase_detail_label(entry, department_name), _pricing_entry_amount(entry))
                             for entry in entries]
        for values in detail_values:
            for column, value in enumerate(values, 1):
                _template_cell(target, row, column, value, horizontal="left" if column in {2, 3} else "center",
                               number_format="0.000" if column == 4 else None, wrap_text=False,
                               border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None)
            if department_name == "电子":
                target.cell(row, 3).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                target.row_dimensions[row].height = min(409, max(15, 15 * ((len(str(values[2])) + 17) // 18)))
            row += 1
        visible_detail_ranges.append((start_row + 1, row - 1))
        # Every block contributes once to the final USD sum. Department costs are
        # excluded from the component's primary block, including its adjustment.
        formulas = [
            ("成本金额：", f"=SUM(D{start_row + 1}:D{row - 1})", "0.00"),
            ("×", markup, "0.000"),
            ("÷", "=1-$Q$6", "0.0000"),
            (f"{department_name}报价（HKD）：", f"=D{row}*D{row + 1}/D{row + 2}", "0.00"),
            ("美金兑港币汇率：", "=$R$4", "0.00"),
            (f"{department_name}单价（USD）：", f"=D{row + 3}/D{row + 4}", "0.000"),
        ]
        for offset, (label, value, number_format) in enumerate(formulas):
            border = Border(bottom=TEMPLATE_MEDIUM) if offset == 2 else None
            color = TEMPLATE_BLUE if offset >= 3 else TEMPLATE_BLACK
            for column, cell_value in ((3, label), (4, value)):
                _template_cell(target, row + offset, column, cell_value,
                               horizontal="right" if column == 3 else "center", border=border,
                               color=color, bold=offset in {0, 3, 5},
                               number_format=number_format if column == 4 else None)
        end_row = row + 5
        _apply_outline_border(target, start_row, end_row, 1, 8, TEMPLATE_MEDIUM)
        component_usd_rows.append(end_row)
        return end_row + 3

    def render_customer_supplied_block(start_row, component_name, entries):
        _template_cell(target, start_row, 3, f"{component_name} · 客供物料",
                       color=TEMPLATE_BLUE, fill="FFFF00", bold=True, horizontal="left", wrap_text=False)
        _template_cell(target, start_row, 4, "出厂价", wrap_text=False)
        row = start_row + 1
        for entry in entries:
            unit_price = format(_float_value(entry.get("unit_price_hkd")), ".12g")
            fee_rate = format(_float_value(entry.get("fee_rate_percent")) / 100, ".12g")
            for col, value in ((2, "其他外购"), (3, _purchase_detail_label(entry)),
                               (4, f"=ROUND({unit_price}*{fee_rate},4)")):
                _template_cell(target, row, col, value, horizontal="left" if col in {2, 3} else "center",
                               number_format="0.0000" if col == 4 else None)
            target.cell(row, 4).comment = Comment("物料单价 HKD × 保管费率；仅收保管费，不加倍率、杂项率或税；金额按系统精度保留四位小数。", "Royal Regent Nexus")
            row += 1
        visible_detail_ranges.append((start_row + 1, row - 1))
        customer_supplied_cost_rows.append(row)
        for offset, (label, value, fmt) in enumerate((
            ("成本金额：", f"=SUM(D{start_row + 1}:D{row - 1})", "0.00"),
            ("美金兑港币汇率：", "=$R$4", "0.00"),
            ("保管费单价（USD）：", f"=D{row}/D{row + 1}", "0.000"),
        )):
            for col, cell_value in ((3, label), (4, value)):
                _template_cell(target, row + offset, col, cell_value,
                               horizontal="right" if col == 3 else "center",
                               color=TEMPLATE_BLUE if offset else TEMPLATE_BLACK,
                               bold=offset in {0, 2}, number_format=fmt if col == 4 else None,
                               border=Border(top=TEMPLATE_MEDIUM) if offset == 0 else None)
        _apply_outline_border(target, start_row, row + 2, 1, 8, TEMPLATE_MEDIUM)
        component_usd_rows.append(row + 2)
        return row + 5

    current_row = 8
    for index, group in enumerate(pricing_groups):
        component_id = str(group.get("id") or "")
        component_name = _safe_text(group.get("name")) or f"配件 {index + 1}"
        component_molds = [
            line for line in mold_lines if assigned_component_id(line) == component_id
        ]
        component_entries = [
            entry
            for entry in pricing_entries
            if not bool(entry.get("is_global"))
            and assigned_component_id(entry) == component_id
            and str(entry.get("kind") or "") != "injection"
        ]

        department_entries = {
            code: [entry for entry in component_entries if entry.get("section") == code]
            for code, _ in separate_departments
        }
        component_batteries = [entry for entry in component_entries
                              if entry.get("section") == "engineering" and _pricing_entry_category(entry) == "电池"]
        department_entries["electronic"].extend(component_batteries)
        component_entries = [entry for entry in component_entries
                             if entry.get("section") not in separate_codes and entry not in component_batteries]
        separated_cost = sum(_float_value(entry.get("amount_hkd"))
                             for entries in department_entries.values() for entry in entries)

        title_row = current_row
        target.merge_cells(
            start_row=title_row,
            start_column=1,
            end_row=title_row,
            end_column=len(MOLDING_DETAIL_HEADERS),
        )
        _template_cell(
            target,
            title_row,
            1,
            f"{component_name}-明细",
            color=TEMPLATE_BLUE,
            fill="FFFF00",
            bold=True,
            wrap_text=False,
        )
        target.cell(title_row, 1).alignment = Alignment(horizontal="center", vertical="center")
        target.row_dimensions[title_row].height = 18

        header_row = title_row + 1
        for column, header in enumerate(MOLDING_DETAIL_HEADERS, start=1):
            _template_cell(
                target,
                header_row,
                column,
                header,
                color=TEMPLATE_RED if column not in {1, 2} else TEMPLATE_BLACK,
                wrap_text=False,
            )
        mold_start_row = header_row + 1
        mold_slots = max(6, len(component_molds))
        mold_end_row = mold_start_row + mold_slots - 1
        for mold_index in range(mold_slots):
            row_index = mold_start_row + mold_index
            line = component_molds[mold_index] if mold_index < len(component_molds) else {}
            material_price_g = _float_value(line.get("material_price_hkd_g"))
            if material_price_g <= 0:
                material_price_g = _float_value(line.get("material_price_hkd_lb")) / 454
            values = (
                mold_index + 1 if line else "",
                "",
                _safe_text(line.get("item") or line.get("chinese_name") or line.get("mold_no") or ""),
                _safe_text(line.get("material") or line.get("material_type") or ""),
                _number(line.get("loss_weight_g", line.get("net_weight_g", ""))),
                material_price_g if line and material_price_g > 0 else "",
                _safe_text(line.get("machine_code") or line.get("machine_name") or ""),
                _number(line.get("sets", line.get("cavity", ""))),
                _number(line.get("target_output", "")),
                _number(line.get("molding_cost_hkd", "")),
                _number(line.get("material_cost_hkd", "")),
            )
            for column, value in enumerate(values, start=1):
                _template_cell(
                    target,
                    row_index,
                    column,
                    value,
                    horizontal="left" if column in {2, 3, 4} else "center",
                    wrap_text=False,
                    number_format=(
                        "0.0000_ " if column in {6, 10} else "0.000_ " if column == 11 else None
                    ),
                    font_name="Times New Roman" if column in {1, 5, 6, 8, 9, 10, 11} else "宋体",
                )
            if line:
                _apply_molding_row_formulas(
                    target,
                    row_index,
                    line,
                    material_reference_cells,
                    machine_reference_cells,
                )
            target.row_dimensions[row_index].height = 15

        _merge_molding_labor_jobs(target, component_molds, mold_start_row)
        mold_total_row = mold_end_row + 1
        for column in range(1, len(MOLDING_DETAIL_HEADERS) + 1):
            _template_cell(target, mold_total_row, column, "", color=TEMPLATE_RED, wrap_text=False)
        target.cell(mold_total_row, 3).value = "模具合计"
        target.cell(mold_total_row, 3).font = Font(
            name="宋体", size=10, bold=True, color=TEMPLATE_BLUE
        )
        for column in (5, 10, 11):
            letter = get_column_letter(column)
            target.cell(mold_total_row, column).value = (
                f"=SUM({letter}{mold_start_row}:{letter}{mold_end_row})"
            )
            target.cell(mold_total_row, column).number_format = (
                "0.0000_ " if column == 10 else "0.000_ "
            )
        _apply_table_borders(target, header_row, mold_total_row, 1, len(MOLDING_DETAIL_HEADERS))
        component_mold_ranges.append((mold_start_row, mold_end_row))

        detail_title_row = mold_total_row + 3
        _template_cell(
            target,
            detail_title_row,
            3,
            f"{component_name}明细",
            color=TEMPLATE_BLUE,
            fill="FFFF00",
            bold=True,
            horizontal="left",
            wrap_text=False,
        )
        _template_cell(target, detail_title_row, 4, "出厂价", wrap_text=False)
        detail_row = detail_title_row + 1
        if component_molds:
            detail_values: list[tuple[str, str, str, object]] = [
                ("", "料价", "料价", f"=K{mold_total_row}"),
                ("", "啤工", "啤工", f"=J{mold_total_row}"),
            ]
        else:
            detail_values = []
        for entry in component_entries:
            category = _pricing_entry_summary_category(entry)
            detail_values.append(
                (
                    _pricing_entry_tax_tag(entry, line_tax=line_tax),
                    category,
                    _purchase_detail_label(entry, category),
                    _pricing_entry_amount(entry),
                )
            )
        expected_cost = _float_value(group.get("cost_hkd")) - separated_cost
        mold_cost = sum(
            _float_value(line.get("material_cost_hkd"))
            + _float_value(line.get("molding_cost_hkd"))
            for line in component_molds
        )
        listed_cost = mold_cost + sum(
            _float_value(entry.get("amount_hkd")) for entry in component_entries
        )
        residual = expected_cost - listed_cost
        if abs(residual) >= 0.0005:
            detail_values.append(("", "其他成本", "分配调整", residual))
        if not detail_values:
            detail_values.append(("", "其他成本", "配件成本", expected_cost))

        for tax_tag, category, description, amount in detail_values:
            for column, value in enumerate((tax_tag, category, description, amount), start=1):
                _template_cell(
                    target,
                    detail_row,
                    column,
                    value,
                    horizontal="left" if column in {2, 3} else "center",
                    wrap_text=False,
                    number_format="0.000" if column == 4 else None,
                    border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None,
                )
            detail_row += 1

        subtotal_row = detail_row
        visible_detail_ranges.append((detail_title_row + 1, subtotal_row - 1))
        _template_cell(target, subtotal_row, 3, "成本金额：", bold=True, horizontal="right", border=None)
        _template_cell(
            target,
            subtotal_row,
            4,
            f"=SUM(D{detail_title_row + 1}:D{subtotal_row - 1})",
            bold=True,
            number_format="0.00",
            border=None,
        )
        markup_row = subtotal_row + 1
        settlement_row = subtotal_row + 2
        hkd_row = subtotal_row + 3
        _template_cell(target, markup_row, 3, "×", horizontal="right", border=None)
        _template_cell(target, markup_row, 4, _float_value(group.get("markup")), number_format="0.000", border=None)
        _template_cell(target, settlement_row, 3, "÷", horizontal="right", border=Border(bottom=TEMPLATE_MEDIUM))
        _template_cell(target, settlement_row, 4, "=1-$Q$6", number_format="0.0000", border=Border(bottom=TEMPLATE_MEDIUM))
        _template_cell(target, hkd_row, 3, "配件报价（HKD）：", bold=True, color=TEMPLATE_BLUE, horizontal="right", border=None)
        _template_cell(target, hkd_row, 4, f"=D{subtotal_row}*D{markup_row}/D{settlement_row}", bold=True, color=TEMPLATE_BLUE, number_format="0.00", border=None)
        fx_row = hkd_row + 1
        usd_row = hkd_row + 2
        _template_cell(
            target,
            fx_row,
            3,
            "美金兑港币汇率：",
            color=TEMPLATE_BLUE,
            horizontal="right",
            border=None,
        )
        _template_cell(
            target,
            fx_row,
            4,
            "=$R$4",
            color=TEMPLATE_BLUE,
            number_format="0.00",
            border=None,
        )
        _template_cell(
            target,
            usd_row,
            3,
            "配件单价（USD）：",
            bold=True,
            color=TEMPLATE_BLUE,
            horizontal="right",
            border=None,
        )
        _template_cell(
            target,
            usd_row,
            4,
            f"=D{hkd_row}/D{fx_row}",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.000",
            border=None,
        )
        _apply_outline_border(target, detail_title_row, usd_row, 1, 8, TEMPLATE_MEDIUM)
        component_usd_rows.append(usd_row)
        _add_product_image_to_region(
            target, attachments, min_row=title_row, max_row=usd_row,
            min_column=side_start_column, max_column=side_end_column,
            image_department=f"component-image:{component_id}",
        )
        current_row = usd_row + 3
        for code, department_name in separate_departments:
            if department_entries[code]:
                current_row = render_department_block(current_row, component_id, component_name, department_name,
                                                      department_entries[code], _float_value(group.get("markup")))
        supplied = [entry for entry in customer_supplied_entries if assigned_component_id(entry) == component_id]
        if supplied:
            current_row = render_customer_supplied_block(current_row, component_name, supplied)

    all_route_rows = _list_of_dicts(shipping.get("rows", []))
    if all_route_rows and _safe_text(all_route_rows[0].get("name")) == "出厂价":
        route_rows = all_route_rows[1:]
    else:
        route_rows = all_route_rows
    route_rows = route_rows[: max(0, outer_right_column - 4)]
    quote_price_columns = [4, *range(5, 5 + len(route_rows))]
    quote_price_end_column = max(quote_price_columns)

    packaging_title_row = current_row
    packaging_inputs = resolve_justplay_packaging_inputs(sales_payload) if cartons else None
    _template_cell(target, packaging_title_row, 3, "包装明细", fill="FFFF00", bold=True, color=TEMPLATE_BLUE, wrap_text=False)
    _template_cell(target, packaging_title_row, 4, "出厂价", fill="FFFF00", bold=True, color=TEMPLATE_BLUE, wrap_text=False)
    for column, route in enumerate(route_rows, start=5):
        _template_cell(
            target,
            packaging_title_row,
            column,
            _safe_text(route.get("name") or route.get("item"))
            or f"运输方案{column - 4}",
            fill="FFFF00",
            bold=True,
            color=TEMPLATE_BLUE,
            wrap_text=False,
        )
    packaging_detail_row = packaging_title_row + 1
    target_packaging_total_row = (
        packaging_title_row + source_packaging_total_row - source_packaging_start
        if source_packaging_total_row is not None
        and source_packaging_start < source_summary_start
        else None
    )
    source_outer_carton_row = next(
        (
            row
            for row in range(source_packaging_start, source_summary_start)
            if str(source.cell(row, side_start_column).value or "").startswith("外箱")
        ),
        None,
    )
    source_packing_qty_row = next(
        (
            row
            for row in range(source_packaging_start, source_summary_start)
            if str(source.cell(row, side_start_column).value or "") == "装箱："
        ),
        None,
    )
    target_outer_carton_row = (
        packaging_title_row + source_outer_carton_row - source_packaging_start
        if source_outer_carton_row is not None
        else None
    )
    target_packing_qty_row = (
        packaging_title_row + source_packing_qty_row - source_packaging_start
        if source_packing_qty_row is not None
        else None
    )
    carton_rendered = False
    ordered_global_entries = sorted(
        global_entries,
        key=lambda item: str(item.get("kind") or "") == "carton",
    )
    if len(cartons) > 1 and any(str(entry.get("kind") or "") == "carton" for entry in global_entries):
        ordered_global_entries = [entry for entry in ordered_global_entries if str(entry.get("kind") or "") != "carton"]
        for index in [*range(1, len(cartons)), 0]:
            ordered_global_entries.append({
                "section": "sales", "kind": "carton", "label": _carton_detail_label(index, len(cartons)),
                "carton_price_label": _carton_price_label(index, len(cartons)),
                "source_path": ["cartons", index],
            })
        if any(row.get("flat_cards") for row in cartons):
            ordered_global_entries.append({"section": "sales", "kind": "carton", "label": "平卡", "carton_price_label": "纸板价"})
    for entry in ordered_global_entries:
        category = _pricing_entry_summary_category(entry)
        is_carton = category == "纸箱" or str(entry.get("kind") or "") == "carton"
        if is_carton and carton_rendered and not entry.get("carton_price_label"):
            continue
        description = _purchase_detail_label(entry, category)
        if (
            str(entry.get("section") or "") == "assembly"
            and str(entry.get("category") or "") == "packaging"
        ):
            description = (
                "包装人工"
                if description == "包装人工"
                else f"包装人工 - {description}"
            )
        if is_carton:
            carton_rendered = True
            source_price_row = next((
                row for row in range(source_packaging_start, source_summary_start)
                if source.cell(row, side_start_column).value == entry.get("carton_price_label")
            ), None) if entry.get("carton_price_label") else None
            target_price_row = (
                packaging_title_row + source_price_row - source_packaging_start
                if source_price_row is not None else target_packaging_total_row
            )
            description = _safe_text(entry.get("label")) if source_price_row is not None else "纸箱"
            amount: object = (
                f"={get_column_letter(side_start_column + 1)}{target_price_row}"
                if target_price_row is not None
                else _pricing_entry_amount(entry)
            )
        elif (
            str(entry.get("kind") or "") == "justplay_fixed_packaging"
            and packaging_inputs is not None
            and target_outer_carton_row is not None
            and target_packing_qty_row is not None
        ):
            length_ref = f"{get_column_letter(side_start_column + 1)}{target_outer_carton_row}"
            width_ref = f"{get_column_letter(side_start_column + 2)}{target_outer_carton_row}"
            if cartons and _dimension_unit(cartons[0].get("size_unit")) == "cm":
                length_ref += "/2.54"
                width_ref += "/2.54"
            quantity_ref = _carton_quantity_reference(
                f"{get_column_letter(side_start_column + 1)}{target_packing_qty_row}", 0, len(cartons),
            )
            # Keep the cost arithmetic in the detail cell, as in the customer template.
            # Pallet capacity is the calculated export-time count, not another Excel formula.
            if str(entry.get("formula_code") or "") == "adhesive":
                amount = (
                    f"=3.9/2150*({length_ref}*2+{width_ref}*4+6)/{quantity_ref}"
                    f"+{packaging_inputs['adhesive_extra_hkd']:.1f}"
                )
            elif packaging_inputs["cartons_per_pallet"] > 0:
                amount = (
                    f"=19/{packaging_inputs['cartons_per_pallet']:.0f}/{quantity_ref}"
                    f"+{packaging_inputs['paper_pallet_extra_hkd']:.1f}"
                )
            else:
                amount = "=0"
        else:
            source_detail_row = next(
                (
                    row
                    for row in range(8, source_summary_start)
                    if _safe_text(source.cell(row, 2).value) == category
                    and _safe_text(source.cell(row, 3).value) == description
                ),
                None,
            )
            amount = (
                f"={quote_sheetname(source.title)}!D{source_detail_row}"
                if source_detail_row is not None and entry.get("source_unit_price") is None
                else _pricing_entry_amount(entry)
            )
        if entry.get("source_path") and (not is_carton or entry.get("carton_price_label")):
            description = SourceLabel(description, entry["section"], entry["source_path"])
        for column, value in enumerate(
            (_pricing_entry_tax_tag(entry, line_tax=line_tax), category, description, amount), start=1,
        ):
            _template_cell(
                target,
                packaging_detail_row,
                column,
                value,
                horizontal="left" if column in {2, 3} else "center",
                wrap_text=False,
                number_format="0.000" if column == 4 else None,
                border=Border(left=TEMPLATE_MEDIUM) if column == 1 else None,
            )
        packaging_detail_row += 1
    if not global_entries:
        for column, value in enumerate(("", "包装", "包装及纸箱", _float_value(global_pricing.get("cost_hkd"))), start=1):
            _template_cell(target, packaging_detail_row, column, value, number_format="0.000" if column == 4 else None, border=None)
        packaging_detail_row += 1

    # The server applies the packaging multiplier to this direct cost. Keep
    # it out of purchase tax bands and within the editable subtotal range.
    additional_tax = _float_value(shipping.get("additional_tax_hkd"))
    if additional_tax > 0:
        for column, value in enumerate(("", "附加税", "附加税", additional_tax), start=1):
            _template_cell(target, packaging_detail_row, column, value, number_format="0.000" if column == 4 else None, border=None)
        packaging_detail_row += 1

    packaging_cost_end_row = packaging_detail_row - 1
    visible_detail_ranges.append((packaging_title_row + 1, packaging_cost_end_row))
    source_cuft_row = next((row for row in range(source_packaging_start, source_summary_start)
                            if source.cell(row, side_start_column).value == "CUFT:"), None)
    cuft_ref = (f"${get_column_letter(side_start_column + 1)}${packaging_title_row + source_cuft_row - source_packaging_start}"
                if source_cuft_row is not None else None)
    quantity_ref = (_carton_quantity_reference(f"{get_column_letter(side_start_column + 1)}{target_packing_qty_row}", 0, len(cartons))
                    if target_packing_qty_row is not None else None)
    packaging_freight_row, route_formulas = _write_transport_inputs(
        target, packaging_detail_row, route_rows, by_code.get("sales"), cuft_ref, quantity_ref,
        freight_enabled=shipping.get("freight_enabled", shipping.get("enabled", True)) is not False,
        lifting_enabled=shipping.get("lifting_enabled", shipping.get("enabled", True)) is not False,
    )
    _template_cell(
        target,
        packaging_freight_row,
        3,
        "运费",
        horizontal="left",
        wrap_text=False,
        border=None,
    )
    for column, route in enumerate(route_rows, start=5):
        _template_cell(
            target,
            packaging_freight_row,
            column,
            route_formulas[column - 5]["freight_hkd"],
            number_format="0.000",
            border=None,
        )

    packaging_subtotal_row = packaging_freight_row + 1
    _template_cell(target, packaging_subtotal_row, 3, "成本金额：", bold=True, horizontal="right", border=None)
    for column in quote_price_columns:
        letter = get_column_letter(column)
        formula = f"=SUM(D{packaging_title_row + 1}:D{packaging_cost_end_row})"
        if column != 4:
            formula = f"=$D${packaging_subtotal_row}+{letter}{packaging_freight_row}"
        _template_cell(
            target,
            packaging_subtotal_row,
            column,
            formula,
            bold=True,
            number_format="0.00",
            border=None,
        )
    packaging_markup_row = packaging_subtotal_row + 1
    packaging_settlement_row = packaging_subtotal_row + 2
    packaging_hkd_row = packaging_subtotal_row + 3
    packaging_fx_row = packaging_subtotal_row + 4
    packaging_usd_row = packaging_subtotal_row + 5
    _template_cell(target, packaging_markup_row, 3, "×", horizontal="right", border=None)
    _template_cell(target, packaging_settlement_row, 3, "÷", horizontal="right", border=Border(bottom=TEMPLATE_MEDIUM))
    _template_cell(target, packaging_hkd_row, 3, "单价（HK$）：", bold=True, color=TEMPLATE_BLUE, horizontal="right", border=None)
    _template_cell(target, packaging_fx_row, 3, "美金兑港币汇率：", color=TEMPLATE_BLUE, horizontal="right", border=None)
    _template_cell(target, packaging_usd_row, 3, "包装成本（USD）：", bold=True, color=TEMPLATE_BLUE, horizontal="right", border=None)
    packaging_markup = _float_value(
        global_pricing.get("markup"),
        _float_value(pricing_groups[0].get("markup")),
    )
    for column in quote_price_columns:
        letter = get_column_letter(column)
        _template_cell(
            target,
            packaging_markup_row,
            column,
            packaging_markup if column == 4 else f"=$D${packaging_markup_row}",
            number_format="0.000",
            border=None,
        )
        _template_cell(
            target,
            packaging_settlement_row,
            column,
            "=1-$Q$6" if column == 4 else f"=$D${packaging_settlement_row}",
            number_format="0.0000",
            border=Border(bottom=TEMPLATE_MEDIUM),
        )
        _template_cell(
            target,
            packaging_hkd_row,
            column,
            f"={letter}{packaging_subtotal_row}*{letter}{packaging_markup_row}/{letter}{packaging_settlement_row}",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.00",
            border=None,
        )
        _template_cell(
            target,
            packaging_fx_row,
            column,
            "=$R$4",
            color=TEMPLATE_BLUE,
            number_format="0.00",
            border=None,
        )
        _template_cell(
            target,
            packaging_usd_row,
            column,
            f"={letter}{packaging_hkd_row}/{letter}{packaging_fx_row}",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.000",
            border=None,
        )
    _apply_outline_border(
        target,
        packaging_title_row,
        packaging_usd_row,
        1,
        max(8, quote_price_end_column),
        TEMPLATE_MEDIUM,
    )

    side_end_row = packaging_title_row
    if source_packaging_start < source_summary_start:
        side_end_row = copy_block(
            source_packaging_start,
            source_summary_start - 2,
            side_start_column,
            side_end_column,
            packaging_title_row,
            link_computed=True,
        )
        if source_packaging_total_row is not None:
            # Keep carton inputs and formulas on the visible JustPlay sheet;
            # moving the block must not turn its formulas into hidden-sheet links.
            for source_row in range(source_packaging_start, source_packaging_total_row + 1):
                target_row = packaging_title_row + source_row - source_packaging_start
                for column in range(side_start_column, side_end_column + 1):
                    source_cell = source.cell(source_row, column)
                    target_cell = target.cell(target_row, column)
                    value = source_cell.value
                    target_cell.value = (
                        Translator(value, origin=source_cell.coordinate).translate_formula(target_cell.coordinate)
                        if isinstance(value, str) and value.startswith("=") else value
                    )

    lift_cost_row = packaging_usd_row + 3
    lift_markup_row = lift_cost_row + 1
    lift_settlement_row = lift_cost_row + 2
    lift_hkd_row = lift_cost_row + 3
    lift_fx_row = lift_cost_row + 4
    lift_usd_row = lift_cost_row + 5
    _template_cell(target, lift_cost_row, 3, "吊柜费", horizontal="left", border=None)
    _template_cell(target, lift_markup_row, 3, "×", horizontal="right", border=None)
    _template_cell(target, lift_settlement_row, 3, "÷", horizontal="right", border=Border(bottom=TEMPLATE_MEDIUM))
    _template_cell(target, lift_hkd_row, 3, "单价（HK$）：", bold=True, color=TEMPLATE_BLUE, horizontal="right", border=None)
    _template_cell(target, lift_fx_row, 3, "美金兑港币汇率：", color=TEMPLATE_BLUE, horizontal="right", border=None)
    _template_cell(target, lift_usd_row, 3, "吊柜费（USD）：", fill="FFFF00", bold=True, color=TEMPLATE_BLUE, horizontal="right", border=None)
    _template_cell(
        target,
        lift_markup_row,
        4,
        packaging_markup,
        number_format="0.000",
        border=None,
    )
    _template_cell(
        target,
        lift_settlement_row,
        4,
        "=1-$Q$6",
        number_format="0.0000",
        border=Border(bottom=TEMPLATE_MEDIUM),
    )
    for column, route in enumerate(route_rows, start=5):
        letter = get_column_letter(column)
        _template_cell(
            target,
            lift_cost_row,
            column,
            route_formulas[column - 5]["lift_hkd"],
            number_format="0.000",
            border=None,
        )
        _template_cell(
            target,
            lift_markup_row,
            column,
            f"=$D${lift_markup_row}",
            number_format="0.000",
            border=None,
        )
        _template_cell(
            target,
            lift_settlement_row,
            column,
            f"=$D${lift_settlement_row}",
            number_format="0.0000",
            border=Border(bottom=TEMPLATE_MEDIUM),
        )
        _template_cell(
            target,
            lift_hkd_row,
            column,
            f"={letter}{lift_cost_row}*{letter}{lift_markup_row}/{letter}{lift_settlement_row}",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.00",
            border=None,
        )
        _template_cell(
            target,
            lift_fx_row,
            column,
            "=$R$4",
            color=TEMPLATE_BLUE,
            number_format="0.00",
            border=None,
        )
        _template_cell(
            target,
            lift_usd_row,
            column,
            f"={letter}{lift_hkd_row}/{letter}{lift_fx_row}",
            fill="FFFF00",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.000",
            border=None,
        )
    _apply_outline_border(
        target,
        lift_cost_row,
        lift_usd_row,
        3,
        quote_price_end_column,
        TEMPLATE_MEDIUM,
    )

    final_header_row = lift_usd_row + 3
    freight_total_row = final_header_row + 1
    combined_total_row = final_header_row + 3
    _template_cell(
        target,
        final_header_row,
        3,
        "",
        bold=True,
        wrap_text=False,
    )
    _template_cell(
        target,
        final_header_row,
        4,
        "出厂价",
        bold=True,
        wrap_text=False,
    )
    for index, route in enumerate(route_rows, start=5):
        _template_cell(
            target,
            final_header_row,
            index,
            _safe_text(route.get("name") or route.get("item"))
            or f"运输方案{index - 4}",
            bold=True,
            wrap_text=False,
        )
    for row_index, label in (
        (freight_total_row, "产品价（含运费）（USD）："),
        (combined_total_row, "产品价（含吊柜费）（USD）："),
    ):
        _template_cell(
            target,
            row_index,
            3,
            label,
            fill="FFFF00",
            bold=True,
            color=TEMPLATE_BLUE,
            horizontal="right",
            wrap_text=False,
            border=None,
        )
    component_usd_terms = "+".join(f"$D${row}" for row in component_usd_rows) or "0"
    for column in quote_price_columns:
        letter = get_column_letter(column)
        _template_cell(
            target,
            freight_total_row,
            column,
            f"={component_usd_terms}+{letter}{packaging_usd_row}",
            fill="FFFF00",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.00",
            wrap_text=False,
        )
        _template_cell(
            target,
            combined_total_row,
            column,
            (
                f"={letter}{freight_total_row}"
                if column == 4
                else f"={letter}{freight_total_row}+{letter}{lift_usd_row}"
            ),
            fill="FFFF00",
            bold=True,
            color=TEMPLATE_BLUE,
            number_format="0.00",
            wrap_text=False,
        )
    _apply_outline_border(
        target,
        final_header_row,
        combined_total_row,
        3,
        quote_price_end_column,
        TEMPLATE_MEDIUM,
    )

    selected_summary_column = quote_price_columns[-1]
    selected_summary_letter = get_column_letter(selected_summary_column)
    selected_route = route_rows[-1] if route_rows else {}
    summary_destination_row = max(combined_total_row, side_end_row) + 3
    summary_end_row = summary_destination_row - 1
    if source_summary_start <= source.max_row:
        summary_end_row = copy_block(
            source_summary_start,
            source.max_row,
            1,
            outer_right_column,
            summary_destination_row,
            link_computed=True,
        )

        first_header_row = summary_destination_row
        first_value_row = first_header_row + 1
        second_header_row = first_header_row + 3
        second_value_row = second_header_row + 1
        third_header_row = first_header_row + 6
        third_value_row = third_header_row + 1
        tax_header_row = first_header_row + 9
        deduction_row = tax_header_row + 3

        def visible_sumif(
            criteria_column: str,
            criteria: str,
            *,
            amount_column: str = "D",
        ) -> str:
            return "=" + "+".join(
                f"SUMIF(${criteria_column}${start}:${criteria_column}${end},"
                f"{criteria},${amount_column}${start}:${amount_column}${end})"
                for start, end in visible_detail_ranges
            )

        def visible_sum_amounts() -> str:
            return "+".join(
                f"SUM($D${start}:$D${end})"
                for start, end in visible_detail_ranges
            ) or "0"

        for column in range(5, 15):
            target.cell(first_value_row, column).value = visible_sumif(
                "B", f"{get_column_letter(column)}{first_header_row}"
            )
        target.cell(first_value_row, 4).value = (
            f"={selected_summary_letter}{combined_total_row}*$R$4"
        )
        for column in range(6, 11):
            target.cell(second_value_row, column).value = visible_sumif(
                "B", f"{get_column_letter(column)}{second_header_row}"
            )
        target.cell(second_value_row, 11).value = _float_value(
            selected_route.get("freight_hkd")
        )
        target.cell(second_value_row, 12).value = _float_value(
            selected_route.get("lift_hkd")
        )
        if route_formulas:
            for column, key, fee_row in [(11, "freight_hkd", packaging_freight_row), (12, "lift_hkd", lift_cost_row)]:
                if isinstance(route_formulas[-1][key], str) and route_formulas[-1][key].startswith("="):
                    target.cell(second_value_row, column).value = f"={selected_summary_letter}{fee_row}"
        custody_cost_formula = "+".join(f"$D${row}" for row in customer_supplied_cost_rows)
        target.cell(second_value_row, 13).value = (
            f"=(D{first_value_row}-({custody_cost_formula}))*$Q$6"
            if custody_cost_formula else f"=D{first_value_row}*$Q$6"
        )
        additional_tax_formula = visible_sumif("B", '"附加税"')[1:]
        indonesia_formula = visible_sumif("B", '"印尼运费"')[1:]
        target.cell(second_value_row, 14).value = (
            f"=SUM(E{first_value_row}:N{first_value_row},"
            f"F{second_value_row}:M{second_value_row},G{third_value_row})"
            f"+({additional_tax_formula})+({indonesia_formula})"
        )
        target.cell(second_value_row, 4).value = (
            f"=IFERROR(D{first_value_row}/N{third_value_row},0)"
        )
        target.cell(second_value_row, 5).value = (
            f"=IFERROR(D{first_value_row}/P{deduction_row},0)"
        )

        abs_terms = [
            f'SUMIF($D${start}:$D${end},"*ABS*",$K${start}:$K${end})'
            for start, end in component_mold_ranges
        ]
        target.cell(second_value_row, 3).value = (
            "=" + "+".join(abs_terms) if abs_terms else "=0"
        )
        for column in range(5, 9):
            target.cell(third_value_row, column).value = visible_sumif(
                "B", f"{get_column_letter(column)}{third_header_row}"
            )
        target.cell(third_value_row, 3).value = (
            f"=IFERROR(C{second_value_row}/D{first_value_row},0)"
        )
        target.cell(third_value_row, 9).value = (
            f"=IFERROR((E{third_value_row}+F{third_value_row}+H{third_value_row})/"
            f"D{first_value_row},0)"
        )
        target.cell(third_value_row, 10).value = (
            f"=D{first_value_row}-N{second_value_row}"
        )
        target.cell(third_value_row, 11).value = (
            f"=IFERROR(J{third_value_row}/D{first_value_row},0)"
        )
        target.cell(third_value_row, 12).value = (
            f"=D{first_value_row}-N{third_value_row}"
        )
        target.cell(third_value_row, 13).value = (
            f"=IFERROR(L{third_value_row}/D{first_value_row},0)"
        )
        target.cell(third_value_row, 14).value = (
            f"=N{second_value_row}+E{third_value_row}+F{third_value_row}+H{third_value_row}"
        )
        target.cell(third_value_row, 15).value = (
            f"={visible_sum_amounts()}+K{second_value_row}+L{second_value_row}"
            f"+M{second_value_row}"
        )

        t4 = _applicable_tax_rows(rr2_cost_summary, str(getattr(quote, "factory_id", "")))
        _write_tax_formulas(target, rr2_cost_summary, t4, first_value_row, visible_detail_ranges, line_tax, outer_right_column)

    target.freeze_panes = "A8"
    target.sheet_view.showGridLines = source.sheet_view.showGridLines
    target.sheet_properties.pageSetUpPr.fitToPage = True
    target.page_setup.orientation = "landscape"
    target.page_setup.paperSize = target.PAPERSIZE_A3
    target.page_setup.fitToWidth = 1
    target.page_setup.fitToHeight = 0
    target.page_margins = copy(source.page_margins)
    target.print_area = f"A1:{get_column_letter(outer_right_column)}{summary_end_row}"
    target.sheet_properties.outlinePr.summaryBelow = True
    _apply_outline_border(
        target,
        1,
        summary_end_row,
        1,
        outer_right_column,
        TEMPLATE_MEDIUM,
    )
    workbook.active = 0


def _walk_components(rows: list[dict[str, Any]], parent: str = ""):
    for row in rows:
        if not isinstance(row, dict):
            continue
        yield parent, row
        children = row.get("children", [])
        if isinstance(children, list):
            yield from _walk_components(children, str(row.get("item", "")))


def _build_electronic_sheet(
    workbook: Workbook,
    section: InternalQuoteSection | None,
    reference_snapshot: dict[str, Any],
    *,
    sheet_name: str = "电子明细",
    quote_name: str = "电子报价明细",
    allow_incomplete: bool = False,
) -> None:
    payload = _json_object(section.payload_json) if section else {}
    if "quote_groups" in payload:
        from types import SimpleNamespace
        from app.services.internal_quote_electronic import electronic_quote_groups
        calculations = {item["id"]: item for item in _section_calculation(section).get("quote_groups", [])}
        for index, group in enumerate(electronic_quote_groups(payload), 1):
            if group["id"] not in calculations and not allow_incomplete:
                raise ValueError("电子报价计算快照不完整，请重新保存并审核后导出")
            individual = SimpleNamespace(payload_json=json.dumps(group, ensure_ascii=False), calculation_json=json.dumps(calculations.get(group["id"], {}), ensure_ascii=False))
            _build_electronic_sheet(workbook, individual, reference_snapshot, sheet_name=f"电子明细{index}", quote_name=group["name"], allow_incomplete=allow_incomplete)
        return
    sheet = workbook.create_sheet(sheet_name)
    _style_title(sheet, quote_name, 10)
    _header_row(sheet, 3, ("父项", "零件名称", "规格", "用量", "单价RMB", "单价HKD", "金额HKD", "税点%", "备注", "来源"))
    row_index = 4
    payload = _json_object(section.payload_json) if section else {}
    fx_value = _number(reference_snapshot.get("fx", {}).get("rmb_hkd"))
    fx = fx_value if isinstance(fx_value, float) and fx_value > 0 else 0.85
    components = ([{**row, "quantity": 1, "children": []} for row in payload.get("quick_quotes", [])]
                  if payload.get("quote_mode") == "quick" else payload.get("components", []))
    for parent, row in _walk_components(components if isinstance(components, list) else []):
        quantity = _number(row.get("quantity"))
        unit_price_rmb = _number(row.get("unit_price_rmb"))
        unit_price_hkd = _number(row.get("unit_price_hkd"))
        if "unit_price_rmb" not in row and isinstance(unit_price_hkd, float):
            unit_price_rmb = unit_price_hkd * fx
        if "unit_price_rmb" in row:
            unit_price_hkd = unit_price_rmb / fx if isinstance(unit_price_rmb, float) else ""
        amount_hkd = quantity * unit_price_hkd if isinstance(quantity, float) and isinstance(unit_price_hkd, float) else ""
        _body_row(
            sheet,
            row_index,
            (
                _safe_text(parent),
                _safe_text(row.get("item", "")),
                _safe_text(row.get("specification", "")),
                quantity,
                unit_price_rmb,
                unit_price_hkd,
                amount_hkd,
                "" if payload.get("quote_mode") == "quick" else _number(row.get("tax_rate_percent")),
                _safe_text(row.get("remark", row.get("note", ""))),
                _safe_text(f"{row.get('source_currency', '')} row {row.get('source_row', '')}"),
            ),
            amount_columns={5, 6, 7, 8},
        )
        row_index += 1
    calculation = _json_object(section.calculation_json) if section else {}
    totals = calculation.get("totals", {}) if isinstance(calculation.get("totals", {}), dict) else {}
    row_index += 1
    quick = payload.get("quote_mode") == "quick"
    _header_row(sheet, row_index, ("电子快捷报价汇总" if quick else "电子成本汇总", "RMB", "HKD", "公式口径"))
    row_index += 1
    if quick:
        _body_row(sheet, row_index, ("最终报价", _number(totals.get("total_rmb")),
                  _number(totals.get("total_hkd")), "最终报价 RMB ÷ 冻结 RMB/HKD 汇率"), amount_columns={2, 3})
        _finish_sheet(sheet, (20, 28, 28, 12, 15, 15, 15, 12, 28, 20))
        return
    for label, rmb_key, hkd_key, formula in (
        ("零件成本", "component_rmb", "component_hkd", "用量 × 单价"),
        ("成本合计（不含税）", "pre_tax_rmb", "pre_tax_hkd", "零件 + 邦定/贴片/人工/测试/包装"),
        ("含利润价", "with_profit_rmb", "with_profit_hkd", "不含税成本 × (1 + 利润率)"),
        ("抵税差额", "tax_credit_difference_rmb", "tax_credit_difference_hkd", "含利润价 × 13% - 零件进项抵扣"),
        ("应交税负", "tax_payable_rmb", "tax_payable_hkd", "抵税差额 × 10%"),
        ("含税报价", "total_rmb", "total_hkd", "含利润价 + 抵税差额 + 应交税负"),
    ):
        _body_row(sheet, row_index, (label, _number(totals.get(rmb_key)), _number(totals.get(hkd_key)), formula), amount_columns={2, 3})
        row_index += 1
    _finish_sheet(sheet, (20, 28, 28, 12, 15, 15, 15, 12, 28, 20))


def _build_sewing_sheet(
    workbook: Workbook,
    section: InternalQuoteSection | None,
    reference_snapshot: dict[str, Any],
) -> None:
    sheet = workbook.create_sheet("车缝明细")
    _style_title(sheet, "车缝报价明细", 15)
    _header_row(
        sheet,
        3,
        (
            "物料名称",
            "裁片部位",
            "供应商",
            "布料MOQ/Y",
            "低于MOQ/每色费用 RMB",
            "用量/码",
            "单价",
            "汇率",
            "成本 HKD",
            "码点",
            "价钱 HKD",
            "备注",
            "单价币种",
            "额外倍率",
            "暂用原价 HKD",
        ),
    )
    row_index = 4
    payload = _json_object(section.payload_json) if section else {}
    fx = _float_value(_dict_value(reference_snapshot.get("fx", {})).get("rmb_hkd"), 0.85)
    if fx <= 0:
        fx = 0.85
    for group in payload.get("groups", []) if isinstance(payload.get("groups", []), list) else []:
        if not isinstance(group, dict):
            continue
        group_name = _safe_text(group.get("name")) or "车缝产品组"
        group_category = "车发" if str(group.get("category")) == "hair" else "车衣"
        sheet.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=15)
        group_cell = sheet.cell(row_index, 1)
        group_cell.value = f"{group_name} · {group_category}"
        group_cell.fill = PatternFill("solid", fgColor="F8CBAD")
        group_cell.font = Font(name="宋体", size=10, bold=True, color="7F6000")
        group_cell.alignment = Alignment(horizontal="left", vertical="center")
        group_cell.border = Border(
            left=TEMPLATE_THIN,
            right=TEMPLATE_THIN,
            top=TEMPLATE_THIN,
            bottom=TEMPLATE_THIN,
        )
        sheet.row_dimensions[row_index].height = 20
        row_index += 1
        for row in group.get("materials", []) if isinstance(group.get("materials", []), list) else []:
            if not isinstance(row, dict):
                continue
            usage = _number(row.get("usage"))
            source_currency = str(row.get("unit_price_source_currency") or (
                "HKD" if row.get("unit_price_rmb") in (None, "") and row.get("unit_price_hkd") not in (None, "") else "RMB"
            )).strip().upper()
            unit_price = _number(row.get("unit_price_hkd" if source_currency == "HKD" else "unit_price_rmb"))
            exchange_rate = _number(row.get("exchange_rate"))
            if not isinstance(exchange_rate, float) or exchange_rate <= 0:
                exchange_rate = fx
            markup = _number(row.get("markup")) or 1
            extra_multiplier = _number(row.get("extra_multiplier")) or 1
            using_quoted_price = uses_sewing_quoted_price(row)
            extra_evidence = []
            if row.get("craft"):
                extra_evidence.append(f"工艺：{_safe_text(row.get('craft'))}")
            if _float_value(row.get("pieces")) > 0:
                extra_evidence.append(f"裁片数：{_compact_number_label(row.get('pieces'))}")
            if row.get("source_row") not in (None, ""):
                extra_evidence.append(f"来源行：{_safe_text(row.get('source_row'))}")
            remark = _safe_text(row.get("remark") or row.get("note") or "")
            if using_quoted_price:
                extra_evidence.append("待补用量、单价，暂用原价；补齐后按公式重算")
            if extra_evidence:
                remark = "；".join([remark, *extra_evidence] if remark else extra_evidence)
            _body_row(
                sheet,
                row_index,
                (
                    _safe_text(row.get("item", "")),
                    _safe_text(row.get("part", "")),
                    _safe_text(row.get("supplier", "")),
                    _number(row.get("fabric_moq_y")),
                    _number(row.get("below_moq_fee_rmb")),
                    usage,
                    unit_price,
                    exchange_rate,
                    "",
                    markup,
                    "",
                    remark,
                    source_currency,
                    extra_multiplier,
                    _number(row.get("quoted_price_hkd")) if using_quoted_price else "",
                ),
                amount_columns={4, 5, 6, 7, 8, 9, 10, 11},
            )
            sheet.cell(row_index, 9).value = f'=IF(M{row_index}="HKD",F{row_index}*G{row_index},F{row_index}*G{row_index}/H{row_index})'
            sheet.cell(row_index, 9).number_format = "#,##0.0000"
            sheet.cell(row_index, 11).value = (
                f'=IF(AND(O{row_index}<>"",OR(F{row_index}="",G{row_index}="")),O{row_index},I{row_index}*J{row_index}*N{row_index})'
            )
            sheet.cell(row_index, 11).number_format = "#,##0.0000"
            row_index += 1
    if row_index > 4:
        _body_row(sheet, row_index, ("", "", "", "", "", "", "", "", "", "合计", "", ""))
        sheet.cell(row_index, 11).value = f"=SUM(K4:K{row_index - 1})"
        sheet.cell(row_index, 11).number_format = "#,##0.0000"
        sheet.cell(row_index, 10).fill = PatternFill("solid", fgColor="FFF200")
        sheet.cell(row_index, 11).fill = PatternFill("solid", fgColor="FFF200")
        sheet.cell(row_index, 10).font = Font(name="宋体", size=10, bold=True)
        sheet.cell(row_index, 11).font = Font(name="宋体", size=10, bold=True)
    _finish_sheet(sheet, (34, 18, 18, 15, 24, 14, 14, 12, 15, 12, 15, 36, 12, 14, 18))


def _build_painting_image_sheet(workbook, section, attachments) -> None:
    if section is None or not section.is_required:
        return
    rows = _list_of_dicts(_json_object(section.payload_json).get("rows", []))
    if not any(row.get("image_attachment_ids") for row in rows):
        return
    images = {item.id: item for item in attachments or []
              if item.quote_id == section.quote_id and item.department == "painting" and item.content_type.startswith("image/")}
    sheet = workbook.create_sheet("喷油图片明细")
    _style_title(sheet, "喷油部位与图片", 4)
    _header_row(sheet, 3, ("名称", "位置", "图片", "备注"))
    output_row = 4
    for row in rows:
        attachment_ids = row.get("image_attachment_ids", []) or [None]
        for attachment_id in attachment_ids:
            _body_row(sheet, output_row, (_safe_text(row.get("name")), _safe_text(row.get("position")), "", _safe_text(row.get("remark"))), amount_columns=set())
            if attachment_id in images:
                image = OpenpyxlImage(BytesIO(images[attachment_id].content))
                ratio = min(150 / image.width, 95 / image.height, 1)
                image.width, image.height = image.width * ratio, image.height * ratio
                sheet.add_image(image, f"C{output_row}")
                sheet.row_dimensions[output_row].height = 76
            output_row += 1
    _finish_sheet(sheet, (28, 26, 24, 40))


def _build_hair_sheet(workbook: Workbook, section: InternalQuoteSection | None) -> None:
    sheet = workbook.create_sheet("车发明细")
    _style_title(sheet, "车发报价明细", 8)
    _header_row(sheet, 3, ("#", "名称", "工艺", "重量(g)", "单价(HKD)", "单位", "备注", "金额(HKD)"))
    row_index = 4
    payload = _json_object(section.payload_json) if section else {}
    calculation = _json_object(section.calculation_json) if section else {}
    breakdown = calculation.get("line_breakdown", [])
    amounts = [
        _number(row.get("amount_hkd"))
        for row in breakdown
        if isinstance(row, dict) and row.get("kind") == "hair"
    ] if isinstance(breakdown, list) else []
    for item_index, row in enumerate(
        payload.get("lines", []) if isinstance(payload.get("lines", []), list) else [],
        start=1,
    ):
        if not isinstance(row, dict):
            continue
        amount = amounts[item_index - 1] if item_index - 1 < len(amounts) else _number(row.get("unit_price_hkd"))
        _body_row(
            sheet,
            row_index,
            (
                item_index,
                _safe_text(row.get("name", row.get("item", ""))),
                _safe_text(row.get("craft", row.get("process", ""))),
                _number(row.get("weight_g")),
                _number(row.get("unit_price_hkd")),
                _safe_text(row.get("unit", "")),
                _safe_text(row.get("remark", row.get("note", ""))),
                amount,
            ),
            amount_columns={4, 5, 8},
        )
        row_index += 1
    _finish_sheet(sheet, (8, 28, 24, 14, 16, 14, 32, 16))


def _build_assembly_sheet(workbook: Workbook, section: InternalQuoteSection | None) -> None:
    sheet = workbook.create_sheet("装配明细")
    _style_title(sheet, "装配排拉工序明细", 8)
    _header_row(sheet, 3, ("产品组", "分类", "工序", "人数", "小组数", "生产量", "备注", "来源行"))
    row_index = 4
    payload = _json_object(section.payload_json) if section else {}
    for group in payload.get("groups", []) if isinstance(payload.get("groups", []), list) else []:
        if not isinstance(group, dict):
            continue
        for process in group.get("processes", []) if isinstance(group.get("processes", []), list) else []:
            if not isinstance(process, dict):
                continue
            _body_row(
                sheet,
                row_index,
                (
                    _safe_text(group.get("name", "")),
                    _safe_text(group.get("category", "")),
                    _safe_text(process.get("name", "")),
                    _number(process.get("persons")),
                    _number(process.get("teams")),
                    _number(process.get("production_qty")),
                    _safe_text(process.get("note", "")),
                    process.get("source_row", ""),
                ),
            )
            row_index += 1
    _finish_sheet(sheet, (24, 14, 30, 12, 12, 15, 32, 12))


def _build_structured_data_sheet(
    workbook: Workbook,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    reference_snapshot: dict[str, Any],
    customer_mapping: dict[str, Any] | None = None,
) -> None:
    sheet = workbook["结构化数据"] if "结构化数据" in workbook.sheetnames else workbook.create_sheet("结构化数据")
    _style_title(sheet, "P4 客价转换结构化数据", 12)
    _body_row(
        sheet,
        2,
        (
            "结构版本",
            STRUCTURED_DATA_SCHEMA_VERSION,
            "说明",
            "按记录类型、分段和分片序号重组 JSON；禁止从展示明细反推原始参数",
        ),
    )
    _header_row(
        sheet,
        3,
        (
            "记录类型",
            "分段代码",
            "分段名称",
            "状态",
            "revision",
            "计算状态",
            "依赖状态",
            "计算hash",
            "分片序号",
            "分片总数",
            "JSON分片",
            "是否参与",
        ),
    )
    row_index = 4
    snapshot_chunks = _json_chunks(reference_snapshot)
    for chunk_index, chunk in enumerate(snapshot_chunks, start=1):
        _body_row(
            sheet,
            row_index,
            (
                "reference_snapshot",
                "quote",
                "报价参考快照",
                "frozen",
                quote.header_revision,
                "valid",
                "current",
                quote.reference_snapshot_id,
                chunk_index,
                len(snapshot_chunks),
                chunk,
                "是",
            ),
            text_columns={11},
        )
        row_index += 1
    if customer_mapping is not None:
        chunks = _json_chunks(customer_mapping)
        for chunk_index, chunk in enumerate(chunks, start=1):
            _body_row(sheet, row_index, (
                "customer_mapping", "quote", "客户映射", "approved", quote.header_revision,
                "valid", "current", quote.reference_snapshot_id, chunk_index, len(chunks), chunk, "是",
            ), text_columns={11})
            row_index += 1
    by_code = {section.department: section for section in sections}
    for code in SECTION_ORDER:
        section = by_code.get(code)
        if section is None:
            continue
        records = (
            ("payload", _json_object(section.payload_json)),
            ("calculation", _json_object(section.calculation_json)),
        )
        for record_type, value in records:
            chunks = _json_chunks(value)
            for chunk_index, chunk in enumerate(chunks, start=1):
                _body_row(
                    sheet,
                    row_index,
                    (
                        record_type,
                        section.department,
                        _safe_text(section.department_name),
                        section.status,
                        section.revision,
                        section.calculation_status,
                        section.dependency_status,
                        section.calculation_hash,
                        chunk_index,
                        len(chunks),
                        chunk,
                        "是" if section.is_required else "否",
                    ),
                    text_columns={11},
                )
                row_index += 1
    _finish_sheet(sheet, (16, 16, 20, 18, 10, 16, 16, 66, 10, 10, 76, 12))


def _build_approval_sheet(
    workbook: Workbook,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    manifest: dict[str, Any],
) -> None:
    sheet = workbook.create_sheet("审批与版本")
    _style_title(sheet, "审批、公式与版本清单", 8)
    is_direct = manifest.get("release_stage") == "p4_direct_issued"
    is_final_release = manifest.get("release_stage") in {"p4_final_approved", "p4_direct_issued"}
    template_version = str(manifest.get("template_version") or P3_TEMPLATE_VERSION)
    release_label = "P4 最终业务放行" if is_final_release else "P3 分段审批后内部成本快照"
    boundary_label = (
        "最终业务放行完成，可交接客价转换台"
        if is_final_release
        else "最终业务放行与客价交接在 P4 实施"
    )
    if is_direct:
        release_label = "P4 直接输出"
        boundary_label = ("报价版本已冻结，可交接客价转换台" if manifest.get("source_frozen", True)
                          else "输出文件保留，报价仍可修改；需锁定请在报价首页手动冻结")
    summary = (
        ("模板版本", template_version, "公式版本", quote.formula_version),
        ("参考快照", quote.reference_snapshot_id, "报价头revision", quote.header_revision),
        ("导出阶段", release_label, "清单SHA-256", manifest.get("manifest_sha256", "")),
        ("边界说明", boundary_label, "", ""),
        (
            "输出人" if is_direct else "最终提交人",
            manifest.get("issued_by_name" if is_direct else "final_submitted_by_name", ""),
            "输出时间" if is_direct else "最终放行人/时间",
            manifest.get("issued_at", "") if is_direct else f"{manifest.get('final_reviewed_by_name', '')} {manifest.get('final_reviewed_at', '')}".strip(),
        ),
    )
    for row_index, values in enumerate(summary, start=2):
        _body_row(sheet, row_index, (_safe_text(value) for value in values))
    _header_row(sheet, 7, ("分段", "是否必需", "状态", "revision", "计算状态", "依赖状态", "审核人", "审核时间"))
    row_index = 8
    by_code = {section.department: section for section in sections}
    for code in SECTION_ORDER:
        section = by_code.get(code)
        if section is None:
            continue
        _body_row(
            sheet,
            row_index,
            (
                _safe_text(section.department_name),
                "是" if section.is_required else "否",
                section.status,
                section.revision,
                section.calculation_status,
                section.dependency_status,
                _safe_text(section.reviewed_by),
                section.reviewed_at,
            ),
        )
        row_index += 1
    row_index += 1
    _header_row(sheet, row_index, ("清单字段", "值"))
    row_index += 1
    for key, value in manifest.items():
        _body_row(sheet, row_index, (_safe_text(key), _safe_text(_json_text(value) if isinstance(value, (dict, list)) else value)))
        row_index += 1
    _finish_sheet(sheet, (24, 24, 20, 16, 18, 18, 20, 22))


def _build_mold_quote_sheet(workbook: Workbook, section: InternalQuoteSection | None) -> None:
    payload = _section_payload(section)
    molds = _list_of_dicts(payload.get("molds", []))
    fees = _list_of_dicts(payload.get("production_mold_costs", []))
    if not molds and not fees:
        return
    sheet = workbook.create_sheet("工模报价")
    _style_title(sheet, "工模报价明细", 7)
    _body_row(sheet, 2, ("模具费用分摊", "已启用" if payload.get("mold_allocation_enabled", True) else "未启用",
                        "模价为整副模具人民币金额，套数仅作记录；本页不重复计入产品单价。"))
    _header_row(sheet, 4, ("序号", "模号", "名称", "料型", "套数（记录）", "整模报价 RMB", "备注"))
    for index, mold in enumerate(molds, 1):
        _body_row(sheet, index + 4, (index, _safe_text(mold.get("mold_no")),
                  _safe_text(mold.get("item") or mold.get("chinese_name")), _safe_text(mold.get("material")),
                  _number(mold.get("quantity", 1)), _number(mold.get("cost_rmb")),
                  _safe_text(mold.get("remark"))), amount_columns={6})
    row = len(molds) + 5
    _body_row(sheet, row, ("", "", "模具报价合计", "", "", f"=SUM(F5:F{row-1})" if molds else 0), amount_columns={6})
    if fees:
        row += 2
        _header_row(sheet, row, ("序号", "费用项目", "生产费用 RMB"))
        for index, fee in enumerate(fees, 1):
            _body_row(sheet, row + index, (index, _safe_text(fee.get("item")), _number(fee.get("cost_rmb"))), amount_columns={3})
        _body_row(sheet, row + len(fees) + 1, ("", "生产费用合计", f"=SUM(C{row+1}:C{row+len(fees)})"), amount_columns={3})
    _finish_sheet(sheet, (10, 22, 48, 18, 18, 22, 48))


def _unique_sheet_title(raw_title: str, used_titles: set[str]) -> str:
    cleaned = re.sub(r"[\[\]:*?/\\\x00-\x1f]", " ", raw_title).strip().strip("'")
    cleaned = re.sub(r"\s+", " ", cleaned) or "上传表格"
    base = cleaned[:31]
    candidate = base
    suffix = 2
    while candidate.casefold() in used_titles:
        marker = f"-{suffix}"
        candidate = f"{base[:31 - len(marker)]}{marker}"
        suffix += 1
    used_titles.add(candidate.casefold())
    return candidate


def _rewrite_attachment_formula(
    formula: object,
    sheet_names: dict[str, str],
) -> object:
    if not isinstance(formula, str) or not formula.startswith("="):
        return formula
    try:
        tokens = Tokenizer(formula).items
    except TokenizerError:
        return formula
    names = {name.casefold(): renamed for name, renamed in sheet_names.items()}
    for token in tokens:
        if token.type != "OPERAND" or token.subtype != "RANGE" or "!" not in token.value:
            continue
        sheet_ref, address = token.value.rsplit("!", 1)
        name = sheet_ref.strip("'").replace("''", "'")
        if name.casefold() in names:
            token.value = f"{quote_sheetname(names[name.casefold()])}!{address}"
    return "=" + "".join(token.value for token in tokens)


def _copy_attachment_worksheet(
    source,
    target,
    sheet_names: dict[str, str],
    cached_source=None,
) -> None:
    for row in source.iter_rows():
        for source_cell in row:
            target_cell = target.cell(source_cell.row, source_cell.column)
            target_cell.value = _rewrite_attachment_formula(
                source_cell.value,
                sheet_names,
            ) if source_cell.data_type == "f" else source_cell.value
            target_cell.data_type = source_cell.data_type
            if cached_source is not None and source_cell.data_type == "f":
                cached_cell = cached_source.cell(source_cell.row, source_cell.column)
                target_cell.value = cached_cell.value
                target_cell.data_type = cached_cell.data_type
                if cached_cell.value is None:
                    target._quote_missing_formula_cache.add(target_cell.coordinate)
            if source_cell.has_style:
                # Style-array indexes are workbook-local.  Copy the concrete
                # objects so openpyxl registers them in the destination book.
                target_cell.font = copy(source_cell.font)
                target_cell.fill = copy(source_cell.fill)
                target_cell.border = copy(source_cell.border)
                target_cell.alignment = copy(source_cell.alignment)
                target_cell.protection = copy(source_cell.protection)
                target_cell.number_format = source_cell.number_format
            if source_cell.hyperlink is not None:
                target_cell._hyperlink = copy(source_cell.hyperlink)
            if source_cell.comment is not None:
                target_cell.comment = copy(source_cell.comment)

    for merged_range in source.merged_cells.ranges:
        target.merge_cells(str(merged_range))
    for index, dimension in source.row_dimensions.items():
        target_dimension = target.row_dimensions[index]
        target_dimension.height = dimension.height
        target_dimension.hidden = dimension.hidden
        target_dimension.outlineLevel = dimension.outlineLevel
        target_dimension.collapsed = dimension.collapsed
    for index, dimension in source.column_dimensions.items():
        target_dimension = target.column_dimensions[index]
        target_dimension.width = dimension.width
        target_dimension.hidden = dimension.hidden
        target_dimension.bestFit = dimension.bestFit
        target_dimension.outlineLevel = dimension.outlineLevel
        target_dimension.collapsed = dimension.collapsed

    target.freeze_panes = source.freeze_panes
    target.sheet_view.showGridLines = source.sheet_view.showGridLines
    target.sheet_view.zoomScale = source.sheet_view.zoomScale
    target.sheet_format.defaultRowHeight = source.sheet_format.defaultRowHeight
    target.sheet_format.defaultColWidth = source.sheet_format.defaultColWidth
    target.page_margins = copy(source.page_margins)
    target.page_setup = copy(source.page_setup)
    target.print_options = copy(source.print_options)
    target.print_area = str(source.print_area).split("!", 1)[-1] if source.print_area else None
    target.print_title_rows = source.print_title_rows
    target.print_title_cols = source.print_title_cols
    target.sheet_properties = copy(source.sheet_properties)
    target.auto_filter.ref = source.auto_filter.ref
    target.data_validations = copy(source.data_validations)
    target.conditional_formatting = copy(source.conditional_formatting)

    for image in getattr(source, "_images", []):
        try:
            copied_image = copy(image)
            copied_image.anchor = copy(image.anchor)
            target.add_image(copied_image)
        except Exception:
            # Cell values and styles remain authoritative even when a source
            # drawing uses a format that openpyxl cannot clone across books.
            continue
    for chart in getattr(source, "_charts", []):
        try:
            copied_chart = copy(chart)
            copied_chart.anchor = copy(chart.anchor)
            target.add_chart(copied_chart)
        except Exception:
            continue


def _append_spreadsheet_attachment_sheets(
    workbook: Workbook,
    attachments: list[InternalQuoteAttachment],
    *,
    cached_values_only: bool = False,
) -> list[str]:
    appended_titles: list[str] = []
    used_titles = {sheet.title.casefold() for sheet in workbook.worksheets}
    supported_suffixes = {".xlsx", ".xlsm", ".xls"}
    seen_hashes: set[str] = set()
    for attachment in attachments:
        suffix = Path(attachment.file_name).suffix.lower()
        if suffix not in supported_suffixes or attachment.sha256 in seen_hashes:
            continue
        seen_hashes.add(attachment.sha256)
        source_workbook = None
        cached_workbook = None
        try:
            source_workbook = _legacy_attachment_workbook(attachment.content) if suffix == ".xls" else load_workbook(
                BytesIO(attachment.content),
                data_only=False,
                read_only=False,
                keep_links=False,
            )
            if cached_values_only and suffix != ".xls":
                cached_workbook = load_workbook(BytesIO(attachment.content), data_only=True, keep_links=False)
        except (BadZipFile, InvalidFileException, OSError, ValueError, KeyError):
            if source_workbook is not None:
                source_workbook.close()
            title = _unique_sheet_title(
                f"{Path(attachment.file_name).stem}-附件异常",
                used_titles,
            )
            sheet = workbook.create_sheet(title)
            sheet._quote_source = {"file_name": attachment.file_name, "department": attachment.department}
            _style_title(sheet, "上传表格未能嵌入", 4)
            _body_row(
                sheet,
                3,
                (
                    "文件名",
                    _safe_text(attachment.file_name),
                    "SHA-256",
                    _safe_text(attachment.sha256),
                ),
            )
            _body_row(
                sheet,
                4,
                ("说明", "该文件仍保留在系统附件中，请重新另存为有效 xlsx 后上传。"),
            )
            _finish_sheet(sheet, (18, 56, 18, 66))
            appended_titles.append(title)
            continue

        try:
            source_sheets = list(source_workbook.worksheets)
            stem = Path(attachment.file_name).stem
            sheet_names: dict[str, str] = {}
            for source_sheet in source_sheets:
                raw_title = (
                    stem
                    if len(source_sheets) == 1
                    else f"{stem}-{source_sheet.title}"
                )
                sheet_names[source_sheet.title] = _unique_sheet_title(
                    raw_title,
                    used_titles,
                )
            for source_sheet in source_sheets:
                target = workbook.create_sheet(sheet_names[source_sheet.title])
                target._quote_source = {"file_name": attachment.file_name, "department": attachment.department}
                target._quote_missing_formula_cache = set()
                _copy_attachment_worksheet(
                    source_sheet, target, sheet_names,
                    cached_workbook[source_sheet.title] if cached_workbook is not None else None,
                )
                target.sheet_state = "visible"
                appended_titles.append(target.title)
        finally:
            source_workbook.close()
            if cached_workbook is not None:
                cached_workbook.close()
    return appended_titles


def _legacy_attachment_workbook(content: bytes) -> Workbook:
    """Carry BIFF source values (including saved formula results) without executing them."""
    import xlrd

    try:
        source = xlrd.open_workbook(file_contents=content, formatting_info=True)
    except xlrd.XLRDError as error:
        raise ValueError("无效的 XLS 附件") from error
    target = Workbook()
    target.remove(target.active)
    try:
        for original in source.sheets():
            sheet = target.create_sheet(original.name)
            for row in range(original.nrows):
                for column in range(original.ncols):
                    cell = original.cell(row, column)
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, source.datemode)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        value = bool(value)
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = xlrd.error_text_from_code.get(value, "#VALUE!")
                    elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        value = None
                    dest = sheet.cell(row + 1, column + 1, value)
                    if cell.ctype == xlrd.XL_CELL_TEXT:
                        dest.data_type = "s"
                    xf = source.xf_list[cell.xf_index]
                    dest.number_format = source.format_map[xf.format_key].format_str or 'General'
                    font = source.font_list[xf.font_index]
                    dest.font = Font(name=font.name, size=font.height / 20, bold=bool(font.bold), italic=bool(font.italic))
                    dest.alignment = Alignment(wrap_text=bool(xf.alignment.text_wrapped))
            for index, info in original.rowinfo_map.items():
                sheet.row_dimensions[index + 1].height = info.height / 20
                sheet.row_dimensions[index + 1].hidden = bool(info.hidden)
            for index, info in original.colinfo_map.items():
                sheet.column_dimensions[get_column_letter(index + 1)].width = info.width / 256
                sheet.column_dimensions[get_column_letter(index + 1)].hidden = bool(info.hidden)
            for first_row, last_row, first_col, last_col in original.merged_cells:
                sheet.merge_cells(start_row=first_row + 1, end_row=last_row, start_column=first_col + 1, end_column=last_col)
    except Exception:
        target.close()
        raise
    finally:
        source.release_resources()
    return target


def _append_purchase_formulas(workbook, section, material_cells):
    lines = [line for line in _purchase_source_lines(section) if line.get("resin_processing_formula")]
    if not lines:
        return
    sheet = workbook.create_sheet("外购计价")
    summary = workbook["报价明细"]
    sheet.append(["零件名称", "胶料", "料型", "胶料价 HKD/lb", "单条重量 g", "单条啤工 RMB", "用量", "损耗率", "单价 HKD/条"])
    for line in lines:
        inputs = line["resin_processing_formula"]
        row = line["formula_sheet_row"]
        key = f"{inputs['material']}|{inputs['grade']}"
        price_cell = material_cells.get(key)
        price = f"='采用价目表'!{price_cell}" if price_cell else float(inputs["price_hkd_lb"])
        header = summary._quote_material_cells.get(key)
        if header:
            summary[header] = price
            price = f"='报价明细'!{header}"
        for column, label in enumerate((line["item"], inputs["material"], inputs["grade"]), 1):
            sheet.cell(row, column, _safe_text(label)).data_type = "s"
        sheet.cell(row, 4, price)
        for column, value in enumerate((inputs["weight_g"], inputs["labor_rmb"], line["quantity"], line["loss_rate"]), 5):
            sheet.cell(row, column, _float_value(value))
        sheet.cell(row, 9, "=" + _buzzbee_unit_expression(row, fx_sheet="'报价明细'!")).number_format = "0.0000"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color=WHITE)
        cell.fill = PatternFill("solid", fgColor=TEAL)
    for column, width in zip("ABCDEFGHI", (32, 16, 24, 20, 18, 20, 12, 12, 18)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"


def build_internal_quote_workbook_model(
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    manifest: dict[str, Any],
    reference_snapshot: dict[str, Any] | None = None,
    rr2_cost_summary: dict[str, Any] | None = None,
    cost_context: dict[str, Any] | None = None,
    attachments: list[InternalQuoteAttachment] | None = None,
    *,
    allow_incomplete: bool = False,
    preview_images: bool = False,
) -> Workbook:
    workbook = Workbook()
    workbook._quote_preview_images = preview_images
    workbook.properties.creator = "Royal Regent Nexus"
    workbook.properties.title = f"{quote.quote_no} 内部报价"
    _build_summary_sheet(
        workbook,
        quote,
        sections,
        reference_snapshot or {},
        rr2_cost_summary or {},
        cost_context or {},
        attachments or [],
        allow_incomplete=allow_incomplete,
    )
    by_code = {section.department: section for section in sections}
    _build_painting_image_sheet(workbook, by_code.get("painting"), attachments)
    _build_electronic_sheet(workbook, by_code.get("electronic"), reference_snapshot or {}, allow_incomplete=allow_incomplete)
    _build_sewing_sheet(workbook, by_code.get("sewing"), reference_snapshot or {})
    if quote.factory_id == "huaxing" and by_code.get("sewing"):
        from app.services.internal_quote import _caixing_customer
        from app.services.internal_quote_caixing_sewing import append_sewing_sheet
        if _caixing_customer(quote):
            append_sewing_sheet(workbook, quote.batch_quote_no or quote.quote_no, quote.product_name,
                                _section_calculation(by_code["sewing"]))
    _build_hair_sheet(workbook, by_code.get("hair"))
    _build_assembly_sheet(workbook, by_code.get("assembly"))
    edu_mapping = None
    if manifest.get("release_stage") in {"p4_final_approved", "p4_direct_issued"}:
        from app.services.internal_quote_dickie import build_dickie_handoff
        customer_mapping = build_dickie_handoff(quote, sections, reference_snapshot or {}, cost_context or {})
        edu = _is_huaxing_edu(quote)
        if edu or (quote.factory_id == "huaxing" and quote.customer.strip().lower() == "buzzbee"):
            customer_mapping = {
                "version": "edu-v1" if edu else "buzzbee-v2", "factory_id": quote.factory_id,
                "quote_no": quote.quote_no, "version_label": quote.version_label,
                "customer": quote.customer, "product_name": quote.product_name,
                "quote_date": str(quote.created_at)[:10],
                "formula_version": quote.formula_version,
                "reference_snapshot_id": quote.reference_snapshot_id,
            }
            if edu:
                customer_mapping["offer_cells"] = getattr(workbook["报价明细"], "_edu_offer_cells", {})
                edu_mapping = customer_mapping
        if edu_mapping is None:
            _build_structured_data_sheet(workbook, quote, sections, reference_snapshot or {}, customer_mapping)
        else:
            # Preserve the original sheet position until price-basis formulas are bound.
            workbook.create_sheet("结构化数据")
    _build_approval_sheet(workbook, quote, sections, manifest)
    for technical_sheet in workbook.worksheets[1:]:
        technical_sheet.sheet_state = "veryHidden"
    electronic_payload = _json_object(by_code["electronic"].payload_json) if by_code.get("electronic") else {}
    if "quote_groups" in electronic_payload:
        for index in range(1, len(electronic_payload["quote_groups"]) + 1):
            workbook[f"电子明细{index}"].sheet_state = "visible"
    _build_mold_quote_sheet(workbook, by_code.get("engineering"))
    from app.services.internal_quote_price_notes import append_price_notes
    append_price_notes(workbook, sections, attachments, quote.region_code, reference_snapshot)
    from app.services.internal_quote_price_basis import append_price_basis
    material_cells = append_price_basis(workbook, quote, sections, reference_snapshot or {})
    _append_purchase_formulas(workbook, by_code.get("engineering"), material_cells)
    if edu_mapping is not None:
        from app.services.internal_quote_workbook_view import WorkbookValues
        summary = workbook["报价明细"]
        evaluator = WorkbookValues(workbook)
        addresses = list(getattr(summary, "_edu_amount_cells", ()))
        for references in edu_mapping["offer_cells"].values():
            addresses.extend(references)
        amounts = {}
        for address in addresses:
            try:
                amounts[address] = evaluator.cell(summary.title, address)
            except (ArithmeticError, ValueError):
                amounts[address] = None
        edu_mapping["amount_cells"] = amounts
        _build_structured_data_sheet(workbook, quote, sections, reference_snapshot or {}, edu_mapping)
    workbook.active = 0
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    return workbook


def build_internal_quote_workbook(
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    manifest: dict[str, Any],
    reference_snapshot: dict[str, Any] | None = None,
    rr2_cost_summary: dict[str, Any] | None = None,
    cost_context: dict[str, Any] | None = None,
    attachments: list[InternalQuoteAttachment] | None = None,
) -> bytes:
    workbook = build_internal_quote_workbook_model(
        quote, sections, manifest, reference_snapshot, rr2_cost_summary, cost_context, attachments,
    )
    # Downloads retain source formulas; the output view uses saved values only
    # and never exposes source cells as editable quote inputs.
    from app.services.edu_bom_originals import add_originals_sheet, embed_originals
    originals = []
    if manifest.get("edu_original_ids"):
        attached = {attachment.id: attachment for attachment in attachments or []}
        for key in manifest["edu_original_ids"]:
            source = attached.get(key)
            if source is None:
                raise ValueError("EDU 成套原件不完整，请重新导入")
            originals.append((source.file_name, source.content))
        add_originals_sheet(workbook, originals)
    _append_spreadsheet_attachment_sheets(workbook, attachments or [])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return embed_originals(buffer.getvalue(), originals)
