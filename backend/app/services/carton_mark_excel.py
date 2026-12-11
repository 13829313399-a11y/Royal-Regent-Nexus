"""Read visible, saved Excel values and original cell locations."""
from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from app.schemas.carton_mark import CartonMarkDocumentTextItem, CartonMarkExtractionStatus
from app.services.carton_mark_document_text import document_canonical_value
from app.services.carton_mark_types import (
    CartonMarkDocumentConfigurationError,
    CartonMarkDocumentError,
    DIRECT_OOXML_REFERENCE_RE,
    DocumentExtraction,
    MAX_DOCUMENT_ITEM_CHARS,
    MAX_DOCUMENT_SCANNED_CELLS,
    MAX_DOCUMENT_SHEET_COLUMNS,
    MAX_DOCUMENT_SHEET_ROWS,
    MAX_DOCUMENT_TEXT_ITEMS,
    MAX_DOCUMENT_WORKSHEETS,
    clip_text,
)


def extract_excel_document_items(file_name: str, content: bytes) -> DocumentExtraction:
    suffix = Path(file_name).suffix.lower()
    if suffix == ".xls":
        return _extract_xls_document_items(content)
    return _extract_ooxml_document_items(content)


def _extract_ooxml_document_items(content: bytes) -> DocumentExtraction:
    try:
        from openpyxl import load_workbook  # type: ignore
        from openpyxl.utils import get_column_letter  # type: ignore
    except Exception as exc:
        raise CartonMarkDocumentConfigurationError(
            "服务器未配置 OOXML Excel 读取组件"
        ) from exc

    try:
        value_book = load_workbook(
            BytesIO(content),
            read_only=False,
            data_only=True,
            keep_links=False,
        )
        formula_book = load_workbook(
            BytesIO(content),
            read_only=False,
            data_only=False,
            keep_links=False,
        )
    except Exception as exc:
        raise CartonMarkDocumentError(f"客户 Excel 无法读取：{exc}") from exc

    items: list[CartonMarkDocumentTextItem] = []
    reviews: list[tuple[str, str]] = []
    scanned_cells = 0
    try:
        visible_sheets = [sheet for sheet in value_book.worksheets if sheet.sheet_state == "visible"]
        if len(visible_sheets) > MAX_DOCUMENT_WORKSHEETS:
            raise CartonMarkDocumentError("客户 Excel 的可见工作表过多")
        sheet_details = []
        for sheet in visible_sheets:
            if sheet.max_row > MAX_DOCUMENT_SHEET_ROWS or sheet.max_column > MAX_DOCUMENT_SHEET_COLUMNS:
                raise CartonMarkDocumentError(
                    f"工作表 {sheet.title} 的有效范围过大，无法安全核对"
                )
            sheet_cells = sheet.max_row * sheet.max_column
            scanned_cells += sheet_cells
            if scanned_cells > MAX_DOCUMENT_SCANNED_CELLS:
                raise CartonMarkDocumentError("客户 Excel 的单元格范围过大，无法安全核对")
            formula_sheet = formula_book[sheet.title]
            hidden_columns = {
                index
                for index in range(1, sheet.max_column + 1)
                if sheet.column_dimensions[get_column_letter(index)].hidden
            }
            sheet_details.append((sheet, formula_sheet, hidden_columns))

        referenced_formula_cells: set[tuple[str, str]] = set()
        for sheet, formula_sheet, hidden_columns in sheet_details:
            for row_index in range(1, sheet.max_row + 1):
                if sheet.row_dimensions[row_index].hidden:
                    continue
                for column_index in range(1, sheet.max_column + 1):
                    if column_index in hidden_columns:
                        continue
                    formula = formula_sheet.cell(row_index, column_index).value
                    if not isinstance(formula, str) or not formula.startswith("="):
                        continue
                    identity = _direct_ooxml_reference_identity(sheet.title, formula)
                    if identity is not None:
                        referenced_formula_cells.add(identity)

        for sheet, formula_sheet, hidden_columns in sheet_details:
            for row_index in range(1, sheet.max_row + 1):
                if sheet.row_dimensions[row_index].hidden:
                    continue
                for column_index in range(1, sheet.max_column + 1):
                    if column_index in hidden_columns:
                        continue
                    cell = sheet.cell(row_index, column_index)
                    formula_cell = formula_sheet.cell(row_index, column_index)
                    location = f"{sheet.title}!{cell.coordinate}"
                    value = cell.value
                    formula = formula_cell.value
                    if value is None and isinstance(formula, str) and formula.startswith("="):
                        value = _resolve_direct_ooxml_reference_value(
                            value_book,
                            formula_book,
                            sheet.title,
                            formula,
                        )
                        if value is None:
                            reviews.append((
                                location,
                                "该公式单元格没有已保存的显示结果，服务器不会执行公式，请在 Excel 中重新计算并保存后再核对。",
                            ))
                            continue
                    if (
                        isinstance(formula, str)
                        and _direct_ooxml_reference_identity(sheet.title, formula) is not None
                        and (sheet.title, cell.coordinate) in referenced_formula_cells
                    ):
                        # Intermediate mirror cells are controls feeding another
                        # visible formula.  The downstream printable mirror keeps
                        # the same source wording; counting both creates a false
                        # third occurrence beside the front/side PDF panels.
                        continue
                    text = display_excel_cell_value(value, cell.number_format)
                    _append_document_item(items, text, location)
    finally:
        value_book.close()
        formula_book.close()

    status_message = ""
    if reviews:
        status_message = f"有 {len(reviews)} 个公式单元格没有已保存的显示结果。"
    return DocumentExtraction(
        items=items,
        status=CartonMarkExtractionStatus(
            source="customer_excel",
            ok=bool(items),
            engine="openpyxl",
            message=status_message,
            raw_text=clip_text("\n".join(item.text for item in items)),
        ),
        reviews=reviews,
    )


def _resolve_direct_ooxml_reference_value(
    value_book,
    formula_book,
    current_sheet: str,
    formula: str,
    *,
    seen: frozenset[tuple[str, str]] = frozenset(),
    depth: int = 0,
):
    """Resolve only a direct cell mirror, never execute an Excel expression.

    Customer carton templates often use ``=B17`` to mirror a source-table value
    into the printable mark.  openpyxl deliberately does not calculate formulas,
    but following an exact cell reference is deterministic and avoids a needless
    manual review.  Functions, arithmetic, external links and cycles stay review.
    """

    # Direct mirrors are deterministic, but a malicious or simply malformed
    # workbook can contain an arbitrarily long acyclic chain.  Bound recursion
    # before resolving the next target so such a chain becomes the existing
    # formula-review path instead of raising RecursionError.
    if depth >= 128:
        return None

    identity = _direct_ooxml_reference_identity(current_sheet, formula)
    if identity is None:
        return None
    sheet_name, coordinate = identity
    if sheet_name not in value_book.sheetnames or sheet_name not in formula_book.sheetnames:
        return None
    if identity in seen:
        return None

    target_value = value_book[sheet_name][coordinate].value
    if target_value is not None:
        return target_value
    target_formula = formula_book[sheet_name][coordinate].value
    if isinstance(target_formula, str) and target_formula.startswith("="):
        return _resolve_direct_ooxml_reference_value(
            value_book,
            formula_book,
            sheet_name,
            target_formula,
            seen=seen | {identity},
            depth=depth + 1,
        )
    return None


def _direct_ooxml_reference_identity(
    current_sheet: str,
    formula: str,
) -> tuple[str, str] | None:
    match = DIRECT_OOXML_REFERENCE_RE.fullmatch(str(formula or ""))
    if not match:
        return None
    sheet_name = match.group("quoted") or match.group("plain") or current_sheet
    sheet_name = sheet_name.replace("''", "'")
    coordinate = f"{match.group('column').upper()}{match.group('row')}"
    return sheet_name, coordinate


def _extract_xls_document_items(content: bytes) -> DocumentExtraction:
    try:
        import xlrd  # type: ignore
    except Exception as exc:
        raise CartonMarkDocumentConfigurationError(
            "服务器未配置旧版 .xls 读取组件"
        ) from exc

    try:
        workbook = xlrd.open_workbook(file_contents=content, formatting_info=True)
    except Exception as exc:
        raise CartonMarkDocumentError(f"客户 .xls 无法读取：{exc}") from exc
    if workbook.nsheets > MAX_DOCUMENT_WORKSHEETS:
        raise CartonMarkDocumentError("客户 Excel 的工作表过多")

    items: list[CartonMarkDocumentTextItem] = []
    scanned_cells = 0
    for sheet in workbook.sheets():
        if getattr(sheet, "visibility", 0):
            continue
        if sheet.nrows > MAX_DOCUMENT_SHEET_ROWS or sheet.ncols > MAX_DOCUMENT_SHEET_COLUMNS:
            raise CartonMarkDocumentError(f"工作表 {sheet.name} 的有效范围过大，无法安全核对")
        scanned_cells += sheet.nrows * sheet.ncols
        if scanned_cells > MAX_DOCUMENT_SCANNED_CELLS:
            raise CartonMarkDocumentError("客户 Excel 的单元格范围过大，无法安全核对")
        for row_index in range(sheet.nrows):
            if getattr(sheet.rowinfo_map.get(row_index), "hidden", False):
                continue
            for column_index in range(sheet.ncols):
                if getattr(sheet.colinfo_map.get(column_index), "hidden", False):
                    continue
                cell = sheet.cell(row_index, column_index)
                value = cell.value
                if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
                    continue
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(value, workbook.datemode)
                    except (TypeError, ValueError, OverflowError):
                        pass
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    value = xlrd.error_text_from_code.get(value, f"#{value}")

                number_format = "General"
                try:
                    xf = workbook.xf_list[cell.xf_index]
                    number_format = workbook.format_map[xf.format_key].format_str
                except (AttributeError, IndexError, KeyError):
                    pass
                location = f"{sheet.name}!{xlrd.formula.cellname(row_index, column_index)}"
                _append_document_item(
                    items,
                    display_excel_cell_value(value, number_format),
                    location,
                )

    return DocumentExtraction(
        items=items,
        status=CartonMarkExtractionStatus(
            source="customer_excel",
            ok=bool(items),
            engine="xlrd",
            message="",
            raw_text=clip_text("\n".join(item.text for item in items)),
        ),
        reviews=[],
    )


def _append_document_item(
    items: list[CartonMarkDocumentTextItem],
    text: str,
    location: str,
) -> None:
    text = str(text or "").replace("\x00", "").strip()
    if not document_canonical_value(text):
        return
    if len(text) > MAX_DOCUMENT_ITEM_CHARS:
        raise CartonMarkDocumentError(f"{location} 的显示文字过长，无法安全核对")
    if len(items) >= MAX_DOCUMENT_TEXT_ITEMS:
        raise CartonMarkDocumentError("客户 Excel 的非空文字单元格过多")
    items.append(CartonMarkDocumentTextItem(text=text, location=location))


def display_excel_cell_value(value, number_format: str = "General") -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return _format_excel_datetime(value, number_format)
    if isinstance(value, date):
        return _format_excel_datetime(datetime.combine(value, time()), number_format)
    if isinstance(value, time):
        return _format_excel_datetime(datetime.combine(date(1899, 12, 30), value), number_format)
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return _format_excel_number(value, number_format)
    return str(value).strip()


def _format_excel_number(value, number_format: str) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value).strip()
    if not number.is_finite():
        return str(value).strip()

    format_text = str(number_format or "General").split(";", 1)[0]
    simple_format = re.sub(r"\[[^\]]*\]", "", format_text)
    simple_format = re.sub(r'"([^"]*)"', r"\1", simple_format).strip()
    if "%" in simple_format:
        number *= 100
    decimal_match = re.search(r"[0#?,]+\.([0#?]+)", simple_format)
    decimal_places = len(decimal_match.group(1)) if decimal_match else 0
    integer_pattern = simple_format.split(".", 1)[0]
    zero_width = len(re.findall(r"0", integer_pattern))
    use_grouping = "," in integer_pattern

    if decimal_match:
        rendered = f"{number:,.{decimal_places}f}" if use_grouping else f"{number:.{decimal_places}f}"
    elif number == number.to_integral_value():
        rendered = str(int(number))
        if zero_width > 1 and not use_grouping:
            sign = "-" if rendered.startswith("-") else ""
            digits = rendered.lstrip("-").zfill(zero_width)
            rendered = sign + digits
        elif use_grouping:
            rendered = f"{int(number):,}"
    else:
        rendered = format(number.normalize(), "f")
    if "%" in simple_format:
        rendered += "%"
    return rendered


def _format_excel_datetime(value: datetime, number_format: str) -> str:
    fmt = str(number_format or "").lower()
    fmt = re.sub(r"\[[^\]]*\]", "", fmt)
    if not fmt or fmt == "general":
        rendered = value.isoformat(sep=" ", timespec="seconds")
        return rendered[:-9] if rendered.endswith(" 00:00:00") else rendered

    has_date = bool(re.search(r"[yd]", fmt))
    has_time = bool(re.search(r"h|s", fmt))
    if has_date:
        year = f"{value.year:04d}" if "yyyy" in fmt else f"{value.year % 100:02d}"
        month = f"{value.month:02d}" if "mm" in fmt else str(value.month)
        day = f"{value.day:02d}" if "dd" in fmt else str(value.day)
        token_positions = {
            "y": min((pos for token in ("yyyy", "yy") if (pos := fmt.find(token)) >= 0), default=10**6),
            "m": min((pos for token in ("mmmm", "mmm", "mm", "m") if (pos := fmt.find(token)) >= 0), default=10**6),
            "d": min((pos for token in ("dddd", "ddd", "dd", "d") if (pos := fmt.find(token)) >= 0), default=10**6),
        }
        order = [key for key, _ in sorted(token_positions.items(), key=lambda item: item[1])]
        values = {"y": year, "m": month, "d": day}
        if "年" in fmt or "月" in fmt or "日" in fmt:
            date_text = f"{year}年{month}月{day}日"
        else:
            separator_match = re.search(r"[ymd]+([^ymd\w]+)[ymd]+", fmt)
            separator = separator_match.group(1).replace("\\", "") if separator_match else "-"
            separator = separator or "-"
            date_text = separator.join(values[key] for key in order)
    else:
        date_text = ""

    if has_time:
        hour = value.hour
        suffix = ""
        if "am/pm" in fmt:
            suffix = " AM" if hour < 12 else " PM"
            hour = hour % 12 or 12
        hour_text = f"{hour:02d}" if "hh" in fmt else str(hour)
        minute_text = f"{value.minute:02d}"
        second_text = f":{value.second:02d}" if "s" in fmt else ""
        time_text = f"{hour_text}:{minute_text}{second_text}{suffix}"
    else:
        time_text = ""
    return " ".join(part for part in (date_text, time_text) if part)
