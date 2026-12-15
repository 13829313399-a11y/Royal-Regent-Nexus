"""Coordinate carton-mark document and photo verification."""
from __future__ import annotations

from app.schemas.carton_mark import (
    CartonMarkAutoCheckResponse,
    CartonMarkBatchCheckItem,
    CartonMarkBatchCheckResponse,
    CartonMarkComparisonItem,
    CartonMarkDocumentCheckResponse,
    CartonMarkDocumentComparisonItem,
    CartonMarkExtractionStatus,
)
from app.services.carton_mark_document_scope import prepare_carton_mark_document_scope
from app.services.carton_mark_document_compare import (
    compare_document_text_items,
    summarize_document_comparisons,
)
from app.services.carton_mark_excel import extract_excel_document_items
from app.services.carton_mark_fields import (
    enrich_expected_fields_from_actual_values,
    enrich_fields_from_expected_values,
    extract_fields,
    merge_metadata_fields,
)
from app.services.carton_mark_ocr import extract_image_text
from app.services.carton_mark_pdf_document import extract_pdf_document_items
from app.services.carton_mark_pdf_photo import extract_pdf_template_side_texts, extract_pdf_text
from app.services.carton_mark_photo_compare import (
    cap_comparisons_for_unresolved_pdf_page,
    compare_observed_photo_fields,
    summarize_comparisons,
)
from app.services.carton_mark_source import validate_carton_mark_document_file
from app.services.carton_mark_types import (
    CartonMarkDocumentError,
    DocumentExtraction,
    MAX_DOCUMENT_TOTAL_TEXT_CHARS,
    clip_text,
)


def build_carton_mark_document_check(
    *,
    excel_file_name: str,
    excel_bytes: bytes,
    pdf_file_name: str,
    pdf_bytes: bytes,
) -> CartonMarkDocumentCheckResponse:
    excel_name = validate_carton_mark_document_file(
        excel_file_name,
        excel_bytes,
        kind="excel",
    )
    pdf_name = validate_carton_mark_document_file(
        pdf_file_name,
        pdf_bytes,
        kind="pdf",
    )
    excel = extract_excel_document_items(excel_name, excel_bytes)
    if not excel.items and not excel.reviews:
        raise CartonMarkDocumentError("客户 Excel 没有可核对的可见非空单元格文字")
    pdf = extract_pdf_document_items(pdf_bytes)
    if sum(len(item.text) for item in excel.items) > MAX_DOCUMENT_TOTAL_TEXT_CHARS:
        raise CartonMarkDocumentError("客户 Excel 的可核对显示文字总量过大")
    if sum(len(item.text) for item in pdf.items) > MAX_DOCUMENT_TOTAL_TEXT_CHARS:
        raise CartonMarkDocumentError("打印 PDF 的可核对文字总量过大")

    scope = prepare_carton_mark_document_scope(excel.items, pdf.items)
    scope_message = (
        f"正文选区置信度 {scope.confidence:.0%}。{scope.diagnostics.describe()}"
    )
    scope_status = CartonMarkExtractionStatus(
        source="document_scope",
        ok=not scope.requires_review,
        engine="evidence-based-document-scope",
        message=scope.review_note or scope_message,
        raw_text=clip_text("\n".join(item.text for item in scope.excel_items)),
        match_confidence=scope.confidence,
        requires_review=scope.requires_review,
        review_reason=scope.review_note,
    )

    comparisons: list[CartonMarkDocumentComparisonItem]
    if scope.pdf_items:
        comparisons = compare_document_text_items(scope.excel_items, scope.pdf_items)
    else:
        comparisons = []

    for location, note in (*excel.reviews, *pdf.reviews):
        comparisons.append(CartonMarkDocumentComparisonItem(
            status="review",
            expected_location=location,
            note=note,
        ))

    if scope.requires_review:
        comparisons.append(CartonMarkDocumentComparisonItem(
            status="review",
            expected_location="Excel 箱唛正文选区",
            note=scope.review_note or "无法可靠确定 Excel 箱唛正文选区，请人工复核。",
        ))

    if not scope.pdf_items and not pdf.reviews:
        comparisons.append(CartonMarkDocumentComparisonItem(
            status="review",
            note=pdf.status.message or "打印 PDF 未能提取可核对文字，请人工复核。",
        ))

    summary = summarize_document_comparisons(
        comparisons,
        force_review=scope.requires_review or _pdf_document_requires_review(pdf),
    )
    return CartonMarkDocumentCheckResponse(
        excel_file_name=excel_name,
        pdf_file_name=pdf_name,
        summary=summary,
        excel_items=scope.excel_items,
        pdf_items=scope.pdf_items,
        comparisons=comparisons,
        extraction=[excel.status, pdf.status, scope_status],
    )


def _pdf_document_requires_review(extraction: DocumentExtraction) -> bool:
    engine = extraction.status.engine.casefold()
    return (
        bool(extraction.reviews)
        or not extraction.status.ok
        or "ocr" in engine
        or "pytesseract" in engine
    )


def build_carton_mark_auto_check(
    *,
    pdf_bytes: bytes,
    front_image_bytes: bytes,
    side_image_bytes: bytes,
    customer_name: str = "",
    po: str = "",
    item: str = "",
) -> CartonMarkAutoCheckResponse:
    pdf_text, pdf_status = extract_pdf_text(pdf_bytes)
    front_text, front_status = extract_image_text(front_image_bytes, source="front_photo")
    side_text, side_status = extract_image_text(side_image_bytes, source="side_photo")

    metadata = {
        "customer_name": customer_name,
        "po": po,
        "item": item,
    }
    front_pdf_text, side_pdf_text, pdf_layout_status = extract_pdf_template_side_texts(
        pdf_bytes,
        fallback_text=pdf_text,
        photo_text=f"{front_text}\n{side_text}",
        metadata=metadata,
    )
    selected_pdf_text = f"{front_pdf_text}\n{side_pdf_text}"
    template_fields = merge_metadata_fields(
        extract_fields(selected_pdf_text, source="pdf_template"),
        metadata,
        source="template_metadata",
    )
    front_template_fields = merge_metadata_fields(
        extract_fields(front_pdf_text, source="pdf_front_mark"),
        metadata,
        source="template_metadata",
    )
    side_template_fields = merge_metadata_fields(
        extract_fields(side_pdf_text, source="pdf_side_mark"),
        metadata,
        source="template_metadata",
    )

    front_extracted_fields = extract_fields(front_text, source="front_photo")
    side_extracted_fields = extract_fields(side_text, source="side_photo")
    front_expected_fields = enrich_expected_fields_from_actual_values(
        front_template_fields or template_fields,
        front_extracted_fields,
        front_pdf_text,
        source="pdf_front_value_match",
    )
    side_expected_fields = enrich_expected_fields_from_actual_values(
        side_template_fields or template_fields,
        side_extracted_fields,
        side_pdf_text,
        source="pdf_side_value_match",
    )
    front_fields = enrich_fields_from_expected_values(
        front_extracted_fields,
        front_expected_fields,
        front_text,
        source="front_photo_value_match",
    )
    front_fields = enrich_fields_from_expected_values(
        front_fields,
        side_expected_fields,
        front_text,
        source="front_photo_cross_side_value_match",
    )
    side_fields = enrich_fields_from_expected_values(
        side_extracted_fields,
        side_expected_fields,
        side_text,
        source="side_photo_value_match",
    )
    side_fields = enrich_fields_from_expected_values(
        side_fields,
        front_expected_fields,
        side_text,
        source="side_photo_cross_side_value_match",
    )
    comparisons = [
        *compare_observed_photo_fields(
            "front",
            photo_text=front_text,
            photo_status=front_status,
            photo_fields=front_fields,
            front_template_text=front_pdf_text,
            side_template_text=side_pdf_text,
            front_template_fields=front_expected_fields,
            side_template_fields=side_expected_fields,
        ),
        *compare_observed_photo_fields(
            "side",
            photo_text=side_text,
            photo_status=side_status,
            photo_fields=side_fields,
            front_template_text=front_pdf_text,
            side_template_text=side_pdf_text,
            front_template_fields=front_expected_fields,
            side_template_fields=side_expected_fields,
        ),
    ]
    comparisons = cap_comparisons_for_unresolved_pdf_page(comparisons, pdf_layout_status)

    summary = summarize_comparisons(comparisons)
    return CartonMarkAutoCheckResponse(
        summary=summary,
        template_fields=template_fields,
        front_template_fields=front_expected_fields,
        side_template_fields=side_expected_fields,
        front_photo_fields=front_fields,
        side_photo_fields=side_fields,
        comparisons=comparisons,
        extraction=[pdf_status, pdf_layout_status, front_status, side_status],
    )


def build_carton_mark_batch_auto_check(
    *,
    pdf_bytes: bytes,
    front_images: list[tuple[str, bytes]],
    side_images: list[tuple[str, bytes]],
    customer_name: str = "",
    po: str = "",
    item: str = "",
) -> CartonMarkBatchCheckResponse:
    """Check every uploaded front/side image independently against one PDF template."""
    pdf_text, pdf_status = extract_pdf_text(pdf_bytes)
    metadata = {
        "customer_name": customer_name,
        "po": po,
        "item": item,
    }

    def build_item(side: str, image_bytes: bytes) -> CartonMarkAutoCheckResponse:
        source = f"{side}_photo"
        photo_text, photo_status = extract_image_text(image_bytes, source=source)
        front_pdf_text, side_pdf_text, pdf_layout_status = extract_pdf_template_side_texts(
            pdf_bytes,
            fallback_text=pdf_text,
            photo_text=photo_text,
            metadata=metadata,
        )
        template_fields = merge_metadata_fields(
            extract_fields(f"{front_pdf_text}\n{side_pdf_text}", source="pdf_template"),
            metadata,
            source="template_metadata",
        )
        front_template_fields = merge_metadata_fields(
            extract_fields(front_pdf_text, source="pdf_front_mark"),
            metadata,
            source="template_metadata",
        )
        side_template_fields = merge_metadata_fields(
            extract_fields(side_pdf_text, source="pdf_side_mark"),
            metadata,
            source="template_metadata",
        )
        extracted_fields = extract_fields(photo_text, source=source)
        front_expected_fields = enrich_expected_fields_from_actual_values(
            front_template_fields or template_fields,
            extracted_fields,
            front_pdf_text,
            source="pdf_front_value_match",
        )
        side_expected_fields = enrich_expected_fields_from_actual_values(
            side_template_fields or template_fields,
            extracted_fields,
            side_pdf_text,
            source="pdf_side_value_match",
        )
        photo_fields = enrich_fields_from_expected_values(
            extracted_fields,
            front_expected_fields,
            photo_text,
            source=f"{side}_photo_front_value_match",
        )
        photo_fields = enrich_fields_from_expected_values(
            photo_fields,
            side_expected_fields,
            photo_text,
            source=f"{side}_photo_side_value_match",
        )
        comparisons = compare_observed_photo_fields(
            side,
            photo_text=photo_text,
            photo_status=photo_status,
            photo_fields=photo_fields,
            front_template_text=front_pdf_text,
            side_template_text=side_pdf_text,
            front_template_fields=front_expected_fields,
            side_template_fields=side_expected_fields,
        )
        comparisons = cap_comparisons_for_unresolved_pdf_page(comparisons, pdf_layout_status)
        is_front = side == "front"
        return CartonMarkAutoCheckResponse(
            summary=summarize_comparisons(comparisons),
            template_fields=template_fields,
            front_template_fields=front_expected_fields,
            side_template_fields=side_expected_fields,
            front_photo_fields=photo_fields if is_front else [],
            side_photo_fields=photo_fields if not is_front else [],
            comparisons=comparisons,
            extraction=[pdf_status, pdf_layout_status, photo_status],
        )

    items: list[CartonMarkBatchCheckItem] = []
    all_comparisons: list[CartonMarkComparisonItem] = []
    for side, images in (("front", front_images), ("side", side_images)):
        for file_index, (file_name, image_bytes) in enumerate(images):
            result = build_item(side, image_bytes)
            items.append(CartonMarkBatchCheckItem(
                side=side,
                file_name=file_name,
                file_index=file_index,
                result=result,
            ))
            all_comparisons.extend(result.comparisons)

    return CartonMarkBatchCheckResponse(
        summary=summarize_comparisons(all_comparisons),
        items=items,
    )
