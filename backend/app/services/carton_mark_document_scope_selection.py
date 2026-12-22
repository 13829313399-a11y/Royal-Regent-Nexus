"""Select the Excel scope that is supported by PDF evidence."""
from __future__ import annotations

from app.schemas.carton_mark import CartonMarkDocumentTextItem
from app.services.carton_mark_document_scope_fields import (
    CartonMarkDocumentScopeDiagnostics,
    CartonMarkDocumentScopeResult,
    _ExcelRow,
    _SheetCandidate,
    _annotate_expected_item,
    _build_excel_rows,
    _is_signal_key,
    _is_strong_anchor,
    _location_deduplicate,
    _pdf_page_keys,
    _relevant_header_columns,
    _selected_row_items,
    _semantic_key,
    _usable_excel_items,
    clean_pdf_document_items,
)
from app.services.carton_mark_document_scope_rows import (
    _build_sheet_candidates,
    _has_explicit_unmatched_item_blocks,
    _include_adjacent_static_rows,
    _select_body_rows,
    _select_sheets,
)


def prepare_carton_mark_document_scope(
    excel_items: list[CartonMarkDocumentTextItem],
    pdf_items: list[CartonMarkDocumentTextItem],
) -> CartonMarkDocumentScopeResult:
    """Select reliable Excel body rows and clean both comparison sides.

    Selection is evidence-based: exact, meaningful Excel values must occur in the
    PDF text.  Once a row is selected, *all* usable cells on that row are retained,
    including unmatched weights, dimensions or quantities.  The PDF side is never
    scoped to matched text, so genuine additions remain available to the existing
    comparison engine as unexpected residuals.
    """

    original_excel = list(excel_items)
    original_pdf = list(pdf_items)
    usable_excel, ignored_errors = _usable_excel_items(original_excel)
    cleaned_pdf = clean_pdf_document_items(original_pdf)
    deduped_pdf, actual_duplicates = _location_deduplicate(cleaned_pdf)

    if not usable_excel or not deduped_pdf:
        fallback_excel, expected_duplicates = _location_deduplicate(usable_excel)
        note = (
            "Excel 没有可用正文文字，无法建立可靠核对选区，请人工复核。"
            if not usable_excel
            else "PDF 清洗后没有可用文字，无法建立可靠核对选区，请人工复核。"
        )
        diagnostics = _diagnostics(
            original_excel=original_excel,
            usable_excel=usable_excel,
            selected_excel=usable_excel,
            output_excel=fallback_excel,
            original_pdf=original_pdf,
            cleaned_pdf=cleaned_pdf,
            output_pdf=deduped_pdf,
            ignored_errors=ignored_errors,
            expected_duplicates=expected_duplicates,
            actual_duplicates=actual_duplicates,
            rows=[],
            selected_rows=[],
            selected_sheets=[],
            strong_anchor_count=0,
        )
        return CartonMarkDocumentScopeResult(
            excel_items=fallback_excel,
            pdf_items=deduped_pdf,
            requires_review=True,
            confidence=0.0,
            review_note=f"{note} {diagnostics.describe()}",
            diagnostics=diagnostics,
        )

    page_keys = _pdf_page_keys(deduped_pdf)
    rows = _build_excel_rows(usable_excel, page_keys)
    sheets = _build_sheet_candidates(rows)
    selected_sheets, ambiguous = _select_sheets(sheets)
    selected_sheet_names = {sheet.name for sheet in selected_sheets}
    sheet_rows = [
        row
        for row in rows
        if row.candidate and row.sheet in selected_sheet_names
    ]
    selected_rows, selector_ambiguous = _select_body_rows(
        sheet_rows,
        all_rows=rows,
    )
    selected_rows = _include_adjacent_static_rows(rows, selected_rows, page_keys)
    ambiguous = (
        ambiguous
        or selector_ambiguous
        or _has_explicit_unmatched_item_blocks(
            usable_excel,
            selected_sheet_names,
            page_keys,
        )
    )
    relevant_columns, header_categories, header_ambiguous = _relevant_header_columns(
        usable_excel,
        page_keys,
        selected_sheet_names=selected_sheet_names,
    )
    ambiguous = ambiguous or header_ambiguous
    selected_excel = [
        _annotate_expected_item(
            item,
            row,
            header_categories.get(row.sheet, ()),
            selected_rows,
        )
        for row in selected_rows
        for item in _selected_row_items(row, relevant_columns.get(row.sheet, ()))
    ]

    # A tiny flat contract (for example three cells containing PO, ITEM and an
    # unmatched weight) has no need for layout inference.  Two exact identifiers
    # are sufficient evidence to keep the sibling value and compare it.
    if not selected_excel and len(usable_excel) <= 3:
        small_matches = [
            item
            for item in usable_excel
            if _is_strong_anchor(item.text, _semantic_key(item.text))
            and any(_semantic_key(item.text) in page for page in page_keys)
        ]
        if len(small_matches) >= 2:
            selected_excel = list(usable_excel)
            selected_rows = rows
            selected_sheets = sheets

    if not selected_excel:
        # Keep the usable Excel evidence in the result.  Returning an empty expected
        # side could otherwise turn a failed selection into an accidental pass.
        fallback_excel, expected_duplicates = _location_deduplicate(usable_excel)
        diagnostics = _diagnostics(
            original_excel=original_excel,
            usable_excel=usable_excel,
            selected_excel=usable_excel,
            output_excel=fallback_excel,
            original_pdf=original_pdf,
            cleaned_pdf=cleaned_pdf,
            output_pdf=deduped_pdf,
            ignored_errors=ignored_errors,
            expected_duplicates=expected_duplicates,
            actual_duplicates=actual_duplicates,
            rows=rows,
            selected_rows=[],
            selected_sheets=[],
            strong_anchor_count=0,
        )
        note = "未找到同时具备强匹配锚点和足够正文密度的 Excel 行，请人工选择箱唛正文。"
        return CartonMarkDocumentScopeResult(
            excel_items=fallback_excel,
            pdf_items=deduped_pdf,
            requires_review=True,
            confidence=0.0,
            review_note=f"{note} {diagnostics.describe()}",
            diagnostics=diagnostics,
        )

    output_excel, expected_duplicates = _location_deduplicate(selected_excel)
    selected_anchors = {
        row.keys[index]
        for row in selected_rows
        for index in row.anchor_indexes
    }
    all_candidate_anchors = {
        row.keys[index]
        for row in rows
        if row.candidate
        for index in row.anchor_indexes
    }
    selected_signal_count = sum(
        _is_signal_key(key)
        for row in selected_rows
        for key in row.keys
    )
    selected_match_count = sum(
        _is_signal_key(row.keys[index])
        for row in selected_rows
        for index in row.matched_indexes
    )
    precision = selected_match_count / max(1, selected_signal_count)
    recall = len(selected_anchors) / max(1, len(all_candidate_anchors))
    anchor_strength = min(1.0, len(selected_anchors) / 3)
    confidence = round(min(1.0, 0.40 * precision + 0.35 * recall + 0.25 * anchor_strength), 3)
    small_unambiguous_document = (
        len(usable_excel) <= 3
        and len(selected_anchors) >= 1
        and precision >= 0.65
    )
    reliable = (
        not ambiguous
        and precision >= 0.45
        and (len(selected_anchors) >= 2 or small_unambiguous_document)
        and confidence >= 0.60
    )

    diagnostics = _diagnostics(
        original_excel=original_excel,
        usable_excel=usable_excel,
        selected_excel=selected_excel,
        output_excel=output_excel,
        original_pdf=original_pdf,
        cleaned_pdf=cleaned_pdf,
        output_pdf=deduped_pdf,
        ignored_errors=ignored_errors,
        expected_duplicates=expected_duplicates,
        actual_duplicates=actual_duplicates,
        rows=rows,
        selected_rows=selected_rows,
        selected_sheets=selected_sheets,
        strong_anchor_count=len(selected_anchors),
    )
    review_reasons: list[str] = []
    if ambiguous:
        review_reasons.append("有多个得分接近但内容不同的 Excel 候选区")
    if len(selected_anchors) < 2 and not small_unambiguous_document:
        review_reasons.append("强匹配锚点不足 2 个")
    if precision < 0.45:
        review_reasons.append("候选行中未匹配文字比例过高")
    if confidence < 0.60:
        review_reasons.append("正文选区置信度偏低")
    review_note = ""
    if not reliable:
        reason = "；".join(review_reasons) or "正文选区证据不足"
        review_note = f"{reason}，本次结果必须人工复核。 {diagnostics.describe()}"

    return CartonMarkDocumentScopeResult(
        excel_items=output_excel,
        pdf_items=deduped_pdf,
        requires_review=not reliable,
        confidence=confidence,
        review_note=review_note,
        diagnostics=diagnostics,
    )


def _diagnostics(
    *,
    original_excel: list[CartonMarkDocumentTextItem],
    usable_excel: list[CartonMarkDocumentTextItem],
    selected_excel: list[CartonMarkDocumentTextItem],
    output_excel: list[CartonMarkDocumentTextItem],
    original_pdf: list[CartonMarkDocumentTextItem],
    cleaned_pdf: list[CartonMarkDocumentTextItem],
    output_pdf: list[CartonMarkDocumentTextItem],
    ignored_errors: int,
    expected_duplicates: int,
    actual_duplicates: int,
    rows: list[_ExcelRow],
    selected_rows: list[_ExcelRow],
    selected_sheets: list[_SheetCandidate],
    strong_anchor_count: int,
) -> CartonMarkDocumentScopeDiagnostics:
    return CartonMarkDocumentScopeDiagnostics(
        excel_input_count=len(original_excel),
        excel_usable_count=len(usable_excel),
        excel_selected_count=len(selected_excel),
        excel_output_count=len(output_excel),
        pdf_input_count=len(original_pdf),
        pdf_cleaned_count=len(cleaned_pdf),
        pdf_output_count=len(output_pdf),
        ignored_excel_error_count=ignored_errors,
        expected_duplicate_count=expected_duplicates,
        actual_duplicate_count=actual_duplicates,
        candidate_row_count=sum(row.candidate for row in rows),
        selected_row_count=len(selected_rows),
        selected_sheet_count=len(selected_sheets),
        strong_anchor_count=strong_anchor_count,
        selected_sheets=tuple(sheet.name for sheet in selected_sheets),
    )
