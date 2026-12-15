"""Detect sheet fields, row signals and print columns."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable
from app.schemas.carton_mark import CartonMarkDocumentTextItem


_EXCEL_CELL_RE = re.compile(
    r"^\$?(?P<column>[A-Z]{1,4})\$?(?P<row>\d+)$",
    re.IGNORECASE,
)


_EXCEL_ERROR_RE = re.compile(
    r"^#(?:N/A|REF!?|VALUE!?|DIV/0!?|NAME\??|NULL!?|NUM!?|SPILL!?|CALC!?|"
    r"GETTING_DATA|FIELD!?|BLOCKED!?|CONNECT!?|UNKNOWN!?)$",
    re.IGNORECASE,
)


_SAFE_LAYOUT_SEPARATORS = str.maketrans({
    ":": "",
    "：": "",
    "|": "",
    "｜": "",
    "·": "",
    "•": "",
    "‧": "",
    "_": "",
})


_GENERIC_ANCHORS = {
    "PO",
    "PONO",
    "PURCHASEORDER",
    "ITEM",
    "ITEMNO",
    "STYLE",
    "STYLENO",
    "SKU",
    "SKUNO",
    "QTY",
    "QUANTITY",
    "PCPERCARTON",
    "NOCARTONS",
    "PCS",
    "CTN",
    "CTNS",
    "DESCRIPTION",
    "GROSSWEIGHT",
    "NETWEIGHT",
    "MEASUREMENT",
    "MADEINCHINA",
    "CUSTOMER",
    "CUSTOMERNAME",
    "ARTICLENO",
    "ARTICLENUMBER",
    "ARTICLEQUANTITY",
    "BARCODE",
    "BARCODENO",
    "BARCODENUMBER",
    "BRAND",
    "CARTONCBM",
    "CARTONGROSSWEIGHT",
    "CARTONNETWEIGHT",
    "CARTONNO",
    "CARTONNUMBER",
    "CARTONQTY",
    "CARTONSIZE",
    "CARTONSIZE(CM)",
    "COUNTRYOFORIGIN",
    "DEPTNO",
    "FTYPO",
    "FRONTMARK",
    "G.RW",
    "GRSWT",
    "GTIN",
    "ITEMDESCRIPTION",
    "ITEMNUMBER",
    "LOINO",
    "NAMEOFSUPPLIER",
    "NETWT",
    "NUMBEROFPIECES",
    "ORDERNO",
    "PINO",
    "PRODUCTDESCRIPTION",
    "PURCHASEORDERNO",
    "QUANTITYPERCTN",
    "SUPPLIER",
    "SIDEMARK",
    "WGR",
    "WNET",
}


_NARRATIVE_PREFIXES = (
    "NOTE",
    "NOTES",
    "REMARK",
    "REMARKS",
    "INSTRUCTION",
    "INSTRUCTIONS",
    "说明",
    "备注",
    "制作说明",
    "注意",
    "数据引用",
)


# Headers used to retain a value which is deliberately blank in the PDF.  This
# matters for the central use-case: an identifier on the same wide source-data
# row proves which item it is, while the missing G.W./N.W./measurement values are
# precisely the differences that must remain visible to the comparison engine.
_PRINT_FIELD_HEADER_PARTS = (
    "PO",
    "PURCHASEORDER",
    "ORDERNO",
    "PI",
    "PINO",
    "ITEM",
    "ARTICLE",
    "STYLE",
    "SKU",
    "DESCRIPTION",
    "QTY",
    "QUANTITY",
    "PCPERCARTON",
    "NOCARTONS",
    "CARTONNO",
    "CARTONNUMBER",
    "CARTONQTY",
    "GROSSWEIGHT",
    "NETWEIGHT",
    "GRSWT",
    "WGR",
    "WNET",
    "MEASUREMENT",
    "DIMENSION",
    "CARTONSIZE",
    "BARCODE",
    "GTIN",
)


@dataclass(frozen=True)
class CartonMarkDocumentScopeDiagnostics:
    excel_input_count: int
    excel_usable_count: int
    excel_selected_count: int
    excel_output_count: int
    pdf_input_count: int
    pdf_cleaned_count: int
    pdf_output_count: int
    ignored_excel_error_count: int
    expected_duplicate_count: int
    actual_duplicate_count: int
    candidate_row_count: int
    selected_row_count: int
    selected_sheet_count: int
    strong_anchor_count: int
    selected_sheets: tuple[str, ...]

    def describe(self) -> str:
        """Return a compact audit trail suitable for an extraction status message."""

        selected = "、".join(self.selected_sheets) if self.selected_sheets else "无可靠选区"
        return (
            f"Excel 抽取 {self.excel_input_count} 项，忽略模板错误 "
            f"{self.ignored_excel_error_count} 项，正文选中 {self.excel_selected_count} 项，"
            f"位置内去重后 {self.excel_output_count} 项；PDF 抽取 {self.pdf_input_count} 项，"
            f"清洗后 {self.pdf_cleaned_count} 项，位置内去重后 {self.pdf_output_count} 项；"
            f"选区：{selected}。"
        )


@dataclass(frozen=True)
class CartonMarkDocumentScopeResult:
    """Pure comparison-scope result; callers decide how to render review evidence."""

    excel_items: list[CartonMarkDocumentTextItem]
    pdf_items: list[CartonMarkDocumentTextItem]
    requires_review: bool
    confidence: float
    review_note: str
    diagnostics: CartonMarkDocumentScopeDiagnostics


@dataclass(frozen=True)
class _ExcelRow:
    sheet: str
    row: str
    order: int
    items: tuple[CartonMarkDocumentTextItem, ...]
    keys: tuple[str, ...]
    matched_indexes: tuple[int, ...]
    anchor_indexes: tuple[int, ...]
    candidate: bool
    precision: float
    has_instruction: bool


@dataclass(frozen=True)
class _SheetCandidate:
    name: str
    order: int
    rows: tuple[_ExcelRow, ...]
    anchors: frozenset[str]
    score: float
    precision: float


@dataclass(frozen=True)
class _RowCluster:
    rows: tuple[_ExcelRow, ...]
    anchors: frozenset[str]
    score: float


def clean_pdf_document_text(value: str) -> str:
    """Remove PDF extraction artefacts while preserving business punctuation.

    Controls, replacement glyphs, private-use font codes and Unicode line/paragraph
    separators become spaces.  Hyphens, slashes, decimal points, currency signs,
    copyright marks and ordinary punctuation are intentionally retained.
    """

    cleaned: list[str] = []
    for character in str(value or ""):
        category = unicodedata.category(character)
        if (
            character in {"\ufffd", "\ufffc", "\ufeff", "\u00ad"}
            or category in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
        ):
            cleaned.append(" ")
            continue
        cleaned.append(character)
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


def clean_pdf_document_items(
    items: Iterable[CartonMarkDocumentTextItem],
) -> list[CartonMarkDocumentTextItem]:
    """Return cleaned non-empty PDF items without mutating extraction results."""

    cleaned: list[CartonMarkDocumentTextItem] = []
    for item in items:
        text = clean_pdf_document_text(item.text)
        if not _semantic_key(text):
            continue
        cleaned.append(CartonMarkDocumentTextItem(
            text=text,
            location=item.location,
            field_key=item.field_key,
            is_graphic_text=item.is_graphic_text,
        ))
    return cleaned


def _usable_excel_items(
    items: list[CartonMarkDocumentTextItem],
) -> tuple[list[CartonMarkDocumentTextItem], int]:
    usable: list[CartonMarkDocumentTextItem] = []
    ignored = 0
    for item in items:
        text = str(item.text or "").strip()
        compact = re.sub(r"\s+", "", text)
        if _EXCEL_ERROR_RE.fullmatch(compact):
            ignored += 1
            continue
        if not _semantic_key(text):
            continue
        usable.append(CartonMarkDocumentTextItem(
            text=text,
            location=item.location,
            field_key=item.field_key,
        ))
    return usable, ignored


def _semantic_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).translate(
        _SAFE_LAYOUT_SEPARATORS
    ).casefold().upper()
    values: list[str] = []
    for character in normalized:
        category = unicodedata.category(character)
        if character.isspace() or category in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            continue
        values.append(character)
    return "".join(values)


def _location_deduplicate(
    items: Iterable[CartonMarkDocumentTextItem],
) -> tuple[list[CartonMarkDocumentTextItem], int]:
    """Remove duplicate extraction artefacts only at the same source position.

    A repeated value on another Excel row or another PDF page is a separate
    business occurrence.  Global value de-duplication used to hide missing fields
    in multi-item contracts, so the location is deliberately part of the key.
    """

    output: list[CartonMarkDocumentTextItem] = []
    seen: set[tuple[str, str]] = set()
    duplicate_count = 0
    for item in items:
        key = _semantic_key(item.text)
        if not key:
            continue
        signature = (str(item.location or ""), key)
        if signature in seen:
            duplicate_count += 1
            continue
        seen.add(signature)
        output.append(item)
    return output, duplicate_count


def _pdf_page_keys(items: list[CartonMarkDocumentTextItem]) -> tuple[str, ...]:
    pages: dict[str, list[str]] = {}
    for item in items:
        page = item.location.split(" · ", 1)[0]
        pages.setdefault(page, []).append(_semantic_key(item.text))
    return tuple("".join(values) for values in pages.values() if any(values))


def _excel_group(location: str, fallback_index: int) -> tuple[str, str]:
    if "!" in location:
        sheet, cell = location.rsplit("!", 1)
        match = _EXCEL_CELL_RE.fullmatch(cell.strip())
        if match:
            return sheet.strip() or "未命名工作表", match.group("row")
    return "未识别位置", f"item-{fallback_index}"


def _excel_position(location: str) -> tuple[str, str, str] | None:
    if "!" not in location:
        return None
    sheet, cell = location.rsplit("!", 1)
    match = _EXCEL_CELL_RE.fullmatch(cell.strip())
    if not match:
        return None
    return (
        sheet.strip() or "未命名工作表",
        match.group("column").upper(),
        match.group("row"),
    )


def _relevant_header_columns(
    items: list[CartonMarkDocumentTextItem],
    page_keys: tuple[str, ...],
    *,
    selected_sheet_names: set[str] | None = None,
) -> tuple[
    dict[str, tuple[tuple[int, frozenset[str]], ...]],
    dict[str, tuple[tuple[int, dict[str, str]], ...]],
    bool,
]:
    """Find source-table columns whose field label is present in the PDF body.

    A customer workbook may carry source-only columns such as ``Customer PO#``.
    Merely recognising that as a carton-related header is not enough: if no PO
    label is printed in the scoped PDF body, its repeated values must not become
    false missing items.  Alias groups still retain blank-but-required fields
    such as G.W./N.W./measurement when the PDF contains their labels.
    """

    by_sheet_row: dict[tuple[str, int], list[tuple[str, str]]] = {}
    for item in items:
        position = _excel_position(item.location)
        if position is None:
            continue
        sheet, column, row = position
        if selected_sheet_names is not None and sheet not in selected_sheet_names:
            continue
        if not row.isdigit():
            continue
        by_sheet_row.setdefault((sheet, int(row)), []).append((column, item.text))

    recognised_rows: dict[
        tuple[str, int],
        list[tuple[str, str, str]],
    ] = {}
    for (sheet, row_number), values in by_sheet_row.items():
        recognised = []
        for column, value in values:
            header = _semantic_key(value)
            category = _print_header_category(header)
            if category:
                recognised.append((column, header, category))
        # Repeated templates above a source table often use the same physical
        # columns for unrelated labels.  Treat only a row with several field
        # headings as a table header, then apply it to the following data rows.
        recognised_categories = {category for _column, _header, category in recognised}
        recognised_columns = {column for column, _header, _category in recognised}
        has_embedded_business_value = any(
            column not in recognised_columns
            and any(character.isdigit() for character in _semantic_key(value))
            and _is_strong_anchor(value, _semantic_key(value))
            for column, value in values
        )
        if (
            len(recognised) >= 3
            and len(recognised_categories) >= 3
            and not has_embedded_business_value
        ):
            recognised_rows[(sheet, row_number)] = recognised

    result: dict[str, list[tuple[int, frozenset[str]]]] = {}
    category_result: dict[str, list[tuple[int, dict[str, str]]]] = {}
    ambiguous = False
    for (sheet, row_number), recognised in recognised_rows.items():
        next_header_row = min(
            (
                other_row
                for other_sheet, other_row in recognised_rows
                if other_sheet == sheet and other_row > row_number
            ),
            default=10**9,
        )
        evidence_columns = {
            column
            for column, header, _category in recognised
            if _print_header_is_in_pdf(header, page_keys)
            or _column_has_pdf_value(
                items,
                sheet=sheet,
                column=column,
                first_row=row_number + 1,
                last_row=next_header_row - 1,
                page_keys=page_keys,
            )
        }
        category_columns: dict[str, list[str]] = {}
        for column, _header, category in recognised:
            category_columns.setdefault(category, []).append(column)

        core_categories = {
            category
            for category in category_columns
            if category in _REQUIRED_PRINT_TABLE_CATEGORIES
        }
        evidenced_categories = {
            category
            for column, _header, category in recognised
            if column in evidence_columns
        }
        table_proven = (
            len(core_categories) >= 3
            and len(evidenced_categories & core_categories) >= 2
        ) or (
            len(core_categories) >= 2
            and bool(core_categories & {"item", "description", "barcode"})
            and bool(evidenced_categories & core_categories)
        )

        columns = set(evidence_columns)
        for category, category_values in category_columns.items():
            missing_columns = [
                column for column in category_values if column not in evidence_columns
            ]
            if not missing_columns:
                continue
            if category in _SOURCE_ONLY_WITHOUT_PDF_EVIDENCE:
                # "Customer PO" and bare PI columns are common planning/source
                # selectors.  They only become printable evidence when their label
                # or value is actually present in the PDF.
                continue
            if category not in _REQUIRED_PRINT_TABLE_CATEGORIES:
                continue
            if table_proven and len(category_values) == 1:
                # A proven carton-mark table must not silently lose an entire
                # ITEM/QTY/CTN/BARCODE/PO column merely because the PDF omitted
                # both its label and value -- that omission is the defect.
                columns.update(missing_columns)
            else:
                # Multiple columns claim the same role (or the table itself is not
                # proven).  Retaining one arbitrarily risks comparing an internal
                # code; dropping all risks a false pass.  Keep direct evidence and
                # force a human review.
                ambiguous = True

        if columns:
            result.setdefault(sheet, []).append((row_number, frozenset(columns)))
            category_result.setdefault(sheet, []).append((
                row_number,
                {
                    column: category
                    for column, _header, category in recognised
                    if column in columns
                },
            ))
    return ({
        sheet: tuple(sorted(sections, key=lambda section: section[0]))
        for sheet, sections in result.items()
    }, {
        sheet: tuple(sorted(sections, key=lambda section: section[0]))
        for sheet, sections in category_result.items()
    }, ambiguous)


def _is_print_field_header(key: str) -> bool:
    return bool(_print_header_category(key))


_REQUIRED_PRINT_TABLE_CATEGORIES = frozenset({
    "po",
    "order",
    "item",
    "description",
    "qty",
    "carton",
    "carton_qty",
    "gross_weight",
    "net_weight",
    "measurement",
    "barcode",
})


_SOURCE_ONLY_WITHOUT_PDF_EVIDENCE = frozenset({"customer_po", "pi"})


_FIELD_KEY_BY_CATEGORY = {
    "po": "po",
    "order": "po",
    "customer_po": "po",
    "pi": "pi_no",
    "item": "item",
    "description": "description",
    "qty": "quantity",
    "carton": "carton_no",
    "carton_qty": "quantity",
    "gross_weight": "gross_weight",
    "net_weight": "net_weight",
    "measurement": "measurement",
    "barcode": "barcode",
}


def _print_header_category(key: str) -> str:
    compact = re.sub(r"[^A-Z0-9]", "", key.replace(".", "").replace("#", ""))
    if not compact:
        return ""
    if compact.startswith("CUSTOMERPO"):
        return "customer_po"
    if compact in {"PI", "PINO", "PINUMBER"}:
        return "pi"
    if compact in {"PO", "PONO", "PONUMBER", "PURCHASEORDER", "PURCHASEORDERNO"}:
        return "po"
    if compact in {"ORDER", "ORDERNO", "ORDERNUMBER", "FTYPO"}:
        return "order"
    if compact in {"DESCRIPTION", "ITEMDESCRIPTION", "PRODUCTDESCRIPTION", "NEWDESCRIPTION"}:
        return "description"
    if compact in {
        "ITEM", "ITEMNO", "ITEMNUMBER",
        "ARTICLE", "ARTICLENO", "ARTICLENUMBER",
        "STYLE", "STYLENO", "STYLENUMBER",
        "SKU", "SKUNO", "SKUNUMBER",
    }:
        return "item"
    if compact in {
        "QTY", "QTYPCS", "QTYCTN", "QTYPERCTN", "QTYCARTON",
        "QUANTITY", "ARTICLEQUANTITY", "ITEMQUANTITY", "PCPERCARTON",
        "QUANTITYPERCTN", "NUMBEROFPIECES",
    }:
        return "qty"
    if compact in {"CTNQTY", "CARTONQTY"}:
        return "carton_qty"
    if compact in {
        "NOCARTONS", "CARTONNO", "CARTONNOOF", "CARTONNUMBER",
        "CTNNO", "CTNNOOF", "CTNNUMBER",
    }:
        return "carton"
    if compact in {"GW", "GROSS", "GROSSWEIGHT", "GRSWT", "WGR", "CARTONGROSSWEIGHT"}:
        return "gross_weight"
    if compact in {"NW", "NET", "NETWT", "NETWEIGHT", "WNET", "CARTONNETWEIGHT"}:
        return "net_weight"
    if (
        compact in {"MEAS", "MEASUREMENT", "DIMENSION", "DIMENSIONS"}
        or (compact.startswith("CARTONSIZE") and not any(character.isdigit() for character in compact))
    ):
        return "measurement"
    if compact.startswith("BARCODE") or compact == "GTIN":
        return "barcode"
    return ""


def _column_has_pdf_value(
    items: list[CartonMarkDocumentTextItem],
    *,
    sheet: str,
    column: str,
    first_row: int,
    last_row: int,
    page_keys: tuple[str, ...],
) -> bool:
    for item in items:
        position = _excel_position(item.location)
        if position is None:
            continue
        item_sheet, item_column, item_row = position
        if (
            item_sheet != sheet
            or item_column != column
            or not item_row.isdigit()
            or not first_row <= int(item_row) <= last_row
        ):
            continue
        key = _semantic_key(item.text)
        if _is_signal_key(key) and any(key in page for page in page_keys):
            same_row_values = [
                _semantic_key(other.text)
                for other in items
                if (
                    (other_position := _excel_position(other.location)) is not None
                    and other_position[0] == sheet
                    and other_position[2] == item_row
                    and other_position[1] != column
                )
            ]
            if len(key) >= 6 and any(
                len(other_key) > len(key)
                and key in other_key
                and any(other_key in page for page in page_keys)
                for other_key in same_row_values
            ):
                continue
            return True
    return False


def _annotate_expected_item(
    item: CartonMarkDocumentTextItem,
    row: _ExcelRow,
    header_sections: tuple[tuple[int, dict[str, str]], ...],
    selected_rows: list[_ExcelRow],
) -> CartonMarkDocumentTextItem:
    """Attach a field identity without changing displayed text or location."""

    field_key = item.field_key
    position = _excel_position(item.location)
    if position is not None and row.row.isdigit():
        _sheet, column, row_value = position
        row_number = int(row_value)
        categories = next((
            mapping
            for header_row, mapping in reversed(header_sections)
            if header_row < row_number
        ), {})
        category = categories.get(column, "")
        if category:
            field_key = _FIELD_KEY_BY_CATEGORY.get(category, "")

    if not field_key:
        category = _row_item_category(item, row)
        field_key = _FIELD_KEY_BY_CATEGORY.get(category, "")
    if not field_key:
        category = _adjacent_column_category(item, row, selected_rows)
        field_key = _FIELD_KEY_BY_CATEGORY.get(category, "")
    if not field_key:
        return item
    return CartonMarkDocumentTextItem(
        text=item.text,
        location=item.location,
        field_key=field_key,
    )


def _adjacent_column_category(
    target: CartonMarkDocumentTextItem,
    row: _ExcelRow,
    selected_rows: list[_ExcelRow],
) -> str:
    """Inherit a narrow-template label only from the cell immediately above.

    Some printable layouts put ``/ Order #`` on one row and its value directly
    below it.  Requiring the same sheet, adjacent row and physical column keeps
    this useful inference away from wide data tables and unrelated nearby text.
    The source cell must itself be a pure recognised label; a value-bearing cell
    can therefore never leak its field identity into the following row.
    """

    position = _excel_position(target.location)
    if position is None or not row.row.isdigit():
        return ""
    target_key = _semantic_key(target.text)
    if _is_field_label_key(target_key) or _combined_value_category(target_key):
        # A labelled/static field on the next row starts a new contract line;
        # it is not the value belonging to the label above (for example
        # ``MADE IN CHINA`` after quantity or ``Brand`` after barcode).
        return ""
    sheet, column, row_value = position
    previous_number = int(row_value) - 1
    previous_row = next((
        candidate
        for candidate in selected_rows
        if (
            candidate.sheet == sheet
            and candidate.row.isdigit()
            and int(candidate.row) == previous_number
        )
    ), None)
    if previous_row is None:
        return ""
    previous_item = next((
        candidate
        for candidate in previous_row.items
        if (
            (candidate_position := _excel_position(candidate.location)) is not None
            and candidate_position[1] == column
        )
    ), None)
    if previous_item is None:
        return ""
    previous_key = _semantic_key(previous_item.text)
    category = _print_header_category(previous_key)
    # ``_print_header_category`` accepts only a label spelling, never a
    # value-bearing prefix.  It also handles layout punctuation such as the
    # leading slash in ``/ Order #`` which the broader label predicate keeps.
    if not category:
        return ""
    return _resolve_row_category(category, row)


def _row_item_category(
    target: CartonMarkDocumentTextItem,
    row: _ExcelRow,
) -> str:
    """Infer a narrow-template value field from a label on the same row."""

    target_index = next(
        (index for index, item in enumerate(row.items) if item is target),
        -1,
    )
    if target_index < 0:
        return ""
    labelled = [
        (index, _print_header_category(key))
        for index, key in enumerate(row.keys)
        if _print_header_category(key)
    ]
    if not labelled:
        # Self-contained cells such as "ITEM ABC-900" still carry useful type.
        return _combined_value_category(row.keys[target_index])
    preceding = [entry for entry in labelled if entry[0] <= target_index]
    if preceding:
        return _resolve_row_category(preceding[-1][1], row)
    # Cells before the first field label are unrelated static text, not values of
    # that later field (for example FTC/Dept/LOI before Order and Article).
    return ""


def _resolve_row_category(category: str, row: _ExcelRow) -> str:
    if category != "carton_qty":
        return category
    combined = " ".join(str(item.text or "").upper() for item in row.items)
    if re.search(r"\b(?:CTNS?|CARTONS?)\b", combined) and not re.search(
        r"(?:PCS|PIECES)\b",
        combined,
    ):
        return "carton"
    # In carton-mark templates CTN QTY followed by `50PCS` means pieces per
    # carton.  A repeated label whose formula cache is blank inherits this common
    # interpretation rather than becoming a carton-number field.
    return "qty"


def _combined_value_category(key: str) -> str:
    compact = re.sub(r"[^A-Z0-9]", "", key.replace(".", "").replace("#", ""))
    if any(token in compact for token in ("ITEMDESCRIPTION", "PRODUCTDESCRIPTION")):
        return "description"
    if re.search(r"PONUMBER[A-Z0-9]+", compact):
        return "po"
    if re.search(r"(?:ITEMNO|ITEMNUMBER|ARTICLENO|ARTICLENUMBER)[A-Z0-9]+", compact):
        return "item"
    numbers = re.findall(r"\d+(?:\.\d+)?", str(key or ""))
    if len(numbers) >= 3 and re.search(r"[X×]", str(key or ""), re.IGNORECASE):
        return "measurement"
    for prefix, category in (
        ("PURCHASEORDER", "po"),
        ("PONO", "po"),
        ("ORDERNO", "order"),
        ("ARTICLE", "item"),
        ("ITEM", "item"),
        ("SKU", "item"),
        ("STYLE", "item"),
        ("DESCRIPTION", "description"),
        ("BARCODE", "barcode"),
        ("GTIN", "barcode"),
        ("QUANTITY", "qty"),
        ("QTY", "qty"),
        ("CARTONNO", "carton"),
        ("CTNNO", "carton"),
        ("GRSWT", "gross_weight"),
        ("GROSSWEIGHT", "gross_weight"),
        ("NETWEIGHT", "net_weight"),
        ("MEASUREMENT", "measurement"),
    ):
        if compact.startswith(prefix) and len(compact) > len(prefix):
            return category
    return ""


_PRINT_HEADER_ALIAS_GROUPS = (
    (("CUSTOMERPO", "PURCHASEORDER", "PONO", "PO#", "PO"),
     ("PURCHASEORDER", "PONO", "PO#")),
    (("ITEM", "ARTICLE", "STYLE", "SKU"),
     ("ITEM", "ARTICLE", "STYLE", "SKU")),
    (("DESCRIPTION",), ("DESCRIPTION",)),
    (("PCPERCARTON", "QTY", "QUANTITY"),
     ("NUMBEROFPIECES", "PCPERCARTON", "QTY", "QUANTITY", "PCS")),
    (("NOCARTONS", "CARTONNO", "CARTONNUMBER", "CARTONQTY"),
     ("NOCARTONS", "CARTONNO", "CARTONNUMBER", "CARTONQTY", "CTNNO", "CTNQTY")),
    (("GROSSWEIGHT", "GRSWT", "WGR"),
     ("GROSSWEIGHT", "GRSWT", "WGR")),
    (("NETWEIGHT", "NETWT", "WNET"),
     ("NETWEIGHT", "NETWT", "WNET")),
    (("MEASUREMENT", "DIMENSION", "CARTONSIZE"),
     ("MEASUREMENT", "DIMENSION", "CARTONSIZE", "MEAS")),
    (("BARCODE", "GTIN"), ("BARCODE", "GTIN")),
    (("PINO", "PI"), ("PINO", "PI#")),
    (("ORDERNO",), ("ORDERNO",)),
)


def _print_header_is_in_pdf(header: str, page_keys: tuple[str, ...]) -> bool:
    compact = header.replace(".", "")
    for header_aliases, pdf_aliases in _PRINT_HEADER_ALIAS_GROUPS:
        if not any(
            compact == alias or compact.startswith(alias) or compact.endswith(alias)
            for alias in header_aliases
        ):
            continue
        # These are safety-critical physical values.  A completely blank PDF
        # field is exactly the defect we must detect, so the source value stays
        # in scope even when neither its value nor its label was extractable.
        if any(alias in {"GROSSWEIGHT", "GRSWT", "WGR", "NETWEIGHT", "NETWT", "WNET", "MEASUREMENT", "DIMENSION", "CARTONSIZE"} for alias in header_aliases):
            return True
        return any(alias in page for page in page_keys for alias in pdf_aliases)
    return False


def _selected_row_items(
    row: _ExcelRow,
    header_sections: tuple[tuple[int, frozenset[str]], ...],
) -> tuple[CartonMarkDocumentTextItem, ...]:
    """Retain printable siblings while removing notes and source-only columns."""

    filtered = tuple(
        item
        for item in row.items
        if (
            not _is_instruction_text(item.text)
            and _semantic_key(item.text) not in {"/", "\\", "|", "｜"}
        )
    )
    if _is_table_header_context_row(row):
        return ()
    has_field_label = any(
        _is_field_label_key(key) or bool(_print_header_category(key))
        for key in row.keys
    )
    value_only_table_row = (
        len(row.items) >= 4
        and not has_field_label
    )
    # A wide *source data* row needs header-based column filtering.  A printable
    # template row may also span seven cells (label, three dimensions, two X
    # separators and a unit); its field label makes the whole row intentional.
    if has_field_label:
        label_items = tuple(
            item
            for item, key in zip(row.items, row.keys)
            if _print_header_category(key)
        )
        value_items = tuple(
            item
            for item, key in zip(row.items, row.keys)
            if not _print_header_category(key)
            and not _is_instruction_text(item.text)
        )
        if not value_items:
            # A blank field label is layout context, not customer content.
            categories = {
                _print_header_category(key)
                for key in row.keys
                if _print_header_category(key)
            }
            return label_items if categories <= {"carton", "carton_qty"} else ()
        if all(_is_placeholder_field_text(item.text) for item in value_items):
            # Keep the meaningful label but not formatting such as "/ CTNS";
            # inserted values in the PDF remain visible as additions.
            return label_items
        return filtered
    if len(row.items) < 7 and not value_only_table_row:
        return filtered

    relevant_columns: frozenset[str] = frozenset()
    if row.row.isdigit():
        row_number = int(row.row)
        relevant_columns = next((
            columns
            for header_row, columns in reversed(header_sections)
            if header_row < row_number
        ), frozenset())

    output: list[CartonMarkDocumentTextItem] = []
    for index, item in enumerate(row.items):
        if _is_instruction_text(item.text):
            continue
        position = _excel_position(item.location)
        column = position[1] if position is not None else ""
        # Direct PDF evidence is always safe.  A relevant header is the only
        # reason to retain an unmatched cell from a wide raw-data row.
        direct_match = index in row.matched_indexes
        if direct_match and column not in relevant_columns:
            # Do not let a source-only value become "matched" solely because it
            # is a substring of a longer printable value on the same row (PI
            # 1100037622 versus Order 1100037622-Warehouse 1).  A genuine ITEM,
            # PO or BARCODE column is retained above by its table-header role.
            key = row.keys[index]
            direct_match = not (
                len(key) >= 6
                and any(
                    other_index != index
                    and len(other_key) > len(key)
                    and key in other_key
                    and other_index in row.matched_indexes
                    for other_index, other_key in enumerate(row.keys)
                )
            )
        if direct_match or column in relevant_columns:
            output.append(item)
    return tuple(output)


def _is_table_header_context_row(row: _ExcelRow) -> bool:
    recognised_indexes = {
        index
        for index, key in enumerate(row.keys)
        if _print_header_category(key)
    }
    categories = {
        _print_header_category(row.keys[index])
        for index in recognised_indexes
    }
    has_embedded_business_value = any(
        index not in recognised_indexes
        and any(character.isdigit() for character in row.keys[index])
        and _is_strong_anchor(item.text, row.keys[index])
        for index, item in enumerate(row.items)
    )
    return (
        len(recognised_indexes) >= 3
        and len(categories) >= 3
        and not has_embedded_business_value
    )


def _is_placeholder_field_text(value: str) -> bool:
    compact = _semantic_key(value)
    for token in ("PCS", "PIECES", "CTNS", "CTN", "CARTONS", "OF", "KG", "KGS", "CM"):
        compact = compact.replace(token, "")
    compact = re.sub(r"[/_\-–—.,()]+", "", compact)
    return not compact


def _build_excel_rows(
    items: list[CartonMarkDocumentTextItem],
    page_keys: tuple[str, ...],
) -> list[_ExcelRow]:
    grouped: dict[tuple[str, str], list[tuple[int, CartonMarkDocumentTextItem]]] = {}
    for index, item in enumerate(items):
        grouped.setdefault(_excel_group(item.location, index), []).append((index, item))

    rows: list[_ExcelRow] = []
    for (sheet, row), entries in grouped.items():
        row_items = tuple(item for _, item in entries)
        keys = tuple(_semantic_key(item.text) for item in row_items)
        matched = tuple(
            index
            for index, key in enumerate(keys)
            if _is_signal_key(key) and any(key in page for page in page_keys)
        )
        anchors = tuple(index for index in matched if _is_strong_anchor(row_items[index].text, keys[index]))
        signal_count = sum(_is_signal_key(key) for key in keys)
        precision = len(matched) / max(1, signal_count)
        unmatched_count = max(0, signal_count - len(matched))
        candidate = bool(anchors) and (
            signal_count <= 3
            or (len(matched) >= 2 and precision >= 0.40)
            or precision >= 0.60
            or (len(anchors) >= 2 and unmatched_count <= 3)
        )
        rows.append(_ExcelRow(
            sheet=sheet,
            row=row,
            order=min(index for index, _ in entries),
            items=row_items,
            keys=keys,
            matched_indexes=matched,
            anchor_indexes=anchors,
            candidate=candidate,
            precision=precision,
            has_instruction=any(_is_instruction_text(item.text) for item in row_items),
        ))
    return sorted(rows, key=lambda row_value: row_value.order)


def _is_signal_key(key: str) -> bool:
    return len(key) >= 3 and not _is_field_label_key(key)


def _is_field_label_key(key: str) -> bool:
    if key in _GENERIC_ANCHORS:
        return True
    # Punctuation has already been normalized out of the semantic key.  Exact
    # label stems cover common variants such as "ITEM NO." and "G.W.(KGS)"
    # without treating a value-bearing line ("ITEM 92120") as a label.
    compact = key.replace(".", "").replace("#", "")
    if compact in _GENERIC_ANCHORS:
        return True
    label_suffixes = ("NO", "NUMBER", "QTY", "QUANTITY", "WEIGHT", "SIZE")
    label_roots = (
        "ARTICLE",
        "BARCODE",
        "CARTON",
        "CUSTOMER",
        "DESCRIPTION",
        "DEPT",
        "GROSS",
        "ITEM",
        "MEASUREMENT",
        "NET",
        "ORDER",
        "PO",
        "PRODUCTDESCRIPTION",
        "PURCHASEORDER",
        "SKU",
        "STYLE",
        "SUPPLIER",
    )
    return any(
        compact == root or compact == f"{root}{suffix}"
        for root in label_roots
        for suffix in ("", *label_suffixes)
    )


def _is_strong_anchor(text: str, key: str) -> bool:
    if not _is_signal_key(key):
        return False
    stripped = str(text or "").strip().upper()
    if _is_instruction_text(stripped):
        return False
    has_digit = any(character.isdigit() for character in key)
    has_cjk = any("\u4e00" <= character <= "\u9fff" for character in key)
    if has_digit:
        return len(key) >= 5
    if has_cjk:
        return len(key) >= 4
    return 8 <= len(key) <= 80


def _is_instruction_text(value: str) -> bool:
    stripped = str(value or "").strip().upper()
    compact = re.sub(r"\s+", "", stripped)
    if any(stripped.startswith(prefix) for prefix in _NARRATIVE_PREFIXES):
        return True
    return any(
        marker in compact
        for marker in (
            "数据引用",
            "不要打印",
            "无需打印",
            "仅供参考",
            "请以实际为准",
            "调整空间排版",
            "制作说明",
        )
    )
