"""Compare carton-photo evidence against a selected template."""
from __future__ import annotations

from app.schemas.carton_mark import (
    CartonMarkAutoCheckSummary,
    CartonMarkComparisonItem,
    CartonMarkExtractedField,
    CartonMarkExtractionStatus,
)
from app.services.carton_mark_fields import (
    CERTIFICATION_FIELD_KEYS,
    SIDE_WEIGHTED_FIELD_KEYS,
    compare_country_origin_panels,
    extract_field_labels,
    field_label_values_match,
    field_values_match,
)
from app.services.carton_mark_types import FIELD_BY_KEY, FIELD_DEFINITIONS, FIELD_ORDER


def compare_observed_photo_fields(
    upload_side: str,
    *,
    photo_text: str,
    photo_status: CartonMarkExtractionStatus,
    photo_fields: list[CartonMarkExtractedField],
    front_template_text: str,
    side_template_text: str,
    front_template_fields: list[CartonMarkExtractedField],
    side_template_fields: list[CartonMarkExtractedField],
) -> list[CartonMarkComparisonItem]:
    """Compare only what the photo actually shows, against either mark face.

    A single photo often contains an unfolded carton with both the front and
    side mark.  Conversely, a true single-face photo should not fail merely
    because fields printed on the other face are outside the frame.
    """
    if not photo_fields:
        if not photo_status.ok:
            seed = front_template_fields if upload_side == "front" else side_template_fields
            return compare_side(upload_side, seed, [], photo_status)
        return [CartonMarkComparisonItem(
            side=upload_side,
            field_key="photo_fields",
            label="照片字段",
            comparison_scope="right_value",
            expected="",
            actual="",
            status="review",
            confidence=0.35,
            note="照片 OCR 有文字，但未能可靠提取核对字段，请人工复核。",
        )]

    front_map = {field.key: field for field in front_template_fields}
    side_map = {field.key: field for field in side_template_fields}
    comparisons: list[CartonMarkComparisonItem] = []
    chosen_sides: dict[str, str] = {}
    for actual_field in photo_fields:
        front_expected = front_map.get(actual_field.key)
        side_expected = side_map.get(actual_field.key)
        candidates = [
            ("front", front_expected),
            ("side", side_expected),
        ]
        matching = [
            (side, expected)
            for side, expected in candidates
            if expected and field_values_match(actual_field.key, expected.value, actual_field.value)
        ]
        if matching:
            chosen_side, expected_field = next(
                ((side, field) for side, field in matching if side == upload_side),
                matching[0],
            )
        else:
            preferred_side = "side" if actual_field.key in SIDE_WEIGHTED_FIELD_KEYS else upload_side
            preferred = side_expected if preferred_side == "side" else front_expected
            fallback = front_expected if preferred_side == "side" else side_expected
            expected_field = preferred or fallback
            chosen_side = preferred_side if preferred else ("front" if front_expected else "side")

        chosen_sides[actual_field.key] = chosen_side
        expected = expected_field.value if expected_field else ""
        if not expected:
            status = "missing_expected"
            note = "所选 PDF 页面正唛和侧唛均未识别到该实拍字段。"
            confidence = min(0.45, actual_field.confidence)
        elif field_values_match(actual_field.key, expected, actual_field.value):
            status = "pass"
            note = ""
            confidence = min(expected_field.confidence, actual_field.confidence)
        else:
            status = "mismatch"
            note = f"实拍字段已按{('正唛' if chosen_side == 'front' else '侧唛')}对齐，与 PDF 模板值不一致。"
            confidence = min(expected_field.confidence, actual_field.confidence)

        comparisons.append(CartonMarkComparisonItem(
            side=chosen_side,
            field_key=actual_field.key,
            label=actual_field.label,
            comparison_scope="right_value",
            expected=expected,
            actual=actual_field.value,
            status=status,
            confidence=confidence,
            note=note,
        ))

    # Check a label only when that label was actually seen in the photo.  This
    # avoids treating the unphotographed face as a column of missing labels.
    actual_labels = extract_field_labels(photo_text)
    front_labels = extract_field_labels(front_template_text)
    side_labels = extract_field_labels(side_template_text)
    for key, actual_label in actual_labels.items():
        if key not in chosen_sides:
            continue
        chosen_side = chosen_sides[key]
        expected_label = (front_labels if chosen_side == "front" else side_labels).get(key, "")
        if not expected_label:
            continue
        if (
            key in CERTIFICATION_FIELD_KEYS
            and any(
                item.field_key == key
                and item.comparison_scope == "right_value"
                and item.expected
                and item.actual
                for item in comparisons
            )
        ):
            # Tiny circular-stamp labels are frequently damaged by OCR.  Once
            # the same structured certification row has been compared by value,
            # a second label mismatch is duplicate noise, not new evidence.
            continue
        comparisons.append(CartonMarkComparisonItem(
            side=chosen_side,
            field_key=f"left_label:{key}",
            label=f"左侧字段名 · {FIELD_BY_KEY[key].label}",
            comparison_scope="left_label",
            expected=expected_label,
            actual=actual_label,
            status="pass" if field_label_values_match(expected_label, actual_label) else "mismatch",
            confidence=0.82,
            note="" if field_label_values_match(expected_label, actual_label) else "PDF 模板左侧字段名与实拍不一致。",
        ))

    comparisons.extend(compare_country_origin_panels(
        upload_side,
        photo_text=photo_text,
        front_template_text=front_template_text,
        side_template_text=side_template_text,
    ))

    observed_keys = {field.key for field in photo_fields}
    strong_product_keys = observed_keys.intersection({"item", "sku", "barcode"})
    meaningful_keys = observed_keys.difference({"customer_name", "po"})
    if (
        comparisons
        and not any(item.status in {"mismatch", "missing_expected"} for item in comparisons)
        and (not strong_product_keys or len(meaningful_keys) < 2)
    ):
        comparisons.append(CartonMarkComparisonItem(
            side=upload_side,
            field_key="photo_coverage",
            label="照片覆盖范围",
            comparison_scope="right_value",
            expected="ITEM/SKU/条码及至少一个箱唛内容字段",
            actual="、".join(FIELD_BY_KEY[key].label for key in FIELD_ORDER if key in meaningful_keys),
            status="review",
            confidence=0.4,
            note="照片识别范围不足以确认对应商品及箱唛主体，请补拍或人工复核。",
        ))

    return comparisons


def cap_comparisons_for_unresolved_pdf_page(
    comparisons: list[CartonMarkComparisonItem],
    page_status: CartonMarkExtractionStatus,
) -> list[CartonMarkComparisonItem]:
    if not page_status.requires_review and not (
        page_status.engine == "pdf-page-selection" and not page_status.ok
    ):
        return comparisons
    if not comparisons:
        return [CartonMarkComparisonItem(
            side="front",
            field_key="pdf_page_selection",
            label="PDF 页面",
            comparison_scope="right_value",
            expected="",
            actual="",
            status="review",
            confidence=0.3,
            note=page_status.message,
        )]
    return [CartonMarkComparisonItem(
        side=item.side,
        field_key=item.field_key,
        label=item.label,
        comparison_scope=item.comparison_scope,
        expected=item.expected,
        actual=item.actual,
        status="review",
        confidence=min(item.confidence, 0.45),
        note=page_status.message,
    ) for item in comparisons]


def compare_side(
    side: str,
    template_fields: list[CartonMarkExtractedField],
    photo_fields: list[CartonMarkExtractedField],
    photo_status: CartonMarkExtractionStatus,
) -> list[CartonMarkComparisonItem]:
    template_map = {field.key: field for field in template_fields}
    photo_map = {field.key: field for field in photo_fields}
    comparisons: list[CartonMarkComparisonItem] = []

    for key in FIELD_ORDER:
        expected_field = template_map.get(key)
        actual_field = photo_map.get(key)
        if not expected_field and not actual_field:
            continue

        label = (expected_field or actual_field).label  # type: ignore[union-attr]
        expected = expected_field.value if expected_field else ""
        actual = actual_field.value if actual_field else ""
        confidence = min(
            expected_field.confidence if expected_field else 0.4,
            actual_field.confidence if actual_field else 0.4,
        )

        if not expected:
            status = "missing_expected"
            note = "PDF 模板未识别到该字段。"
        elif not actual:
            status = "review" if not photo_status.ok else "missing_actual"
            note = photo_status.message if not photo_status.ok else "照片未识别到该字段。"
        elif field_values_match(key, expected, actual):
            status = "pass"
            note = ""
        else:
            status = "mismatch"
            note = "PDF 模板值与实拍识别值不一致。"

        comparisons.append(CartonMarkComparisonItem(
            side=side,
            field_key=key,
            label=label,
            comparison_scope="right_value",
            expected=expected,
            actual=actual,
            status=status,
            confidence=confidence,
            note=note,
        ))

    return comparisons


def compare_label_column(
    side: str,
    template_text: str,
    photo_text: str,
    photo_status: CartonMarkExtractionStatus,
) -> list[CartonMarkComparisonItem]:
    """Compare the printed left-column field names, not only their values."""
    expected_labels = extract_field_labels(template_text)
    actual_labels = extract_field_labels(photo_text)
    comparisons: list[CartonMarkComparisonItem] = []

    for definition in FIELD_DEFINITIONS:
        expected = expected_labels.get(definition.key, "")
        if not expected:
            continue

        actual = actual_labels.get(definition.key, "")
        if not actual:
            status = "review" if not photo_status.ok else "missing_actual"
            note = photo_status.message if not photo_status.ok else "照片左侧字段名未识别，或与 PDF 模板字段名不符。"
        elif field_label_values_match(expected, actual):
            status = "pass"
            note = ""
        else:
            status = "mismatch"
            note = "PDF 模板左侧字段名与实拍不一致。"

        comparisons.append(CartonMarkComparisonItem(
            side=side,
            field_key=f"left_label:{definition.key}",
            label=f"左侧字段名 · {definition.label}",
            comparison_scope="left_label",
            expected=expected,
            actual=actual,
            status=status,
            confidence=0.82 if actual else 0.45,
            note=note,
        ))

    return comparisons


def summarize_comparisons(comparisons: list[CartonMarkComparisonItem]) -> CartonMarkAutoCheckSummary:
    pass_count = sum(1 for item in comparisons if item.status == "pass")
    mismatch_count = sum(1 for item in comparisons if item.status == "mismatch")
    missing_count = sum(1 for item in comparisons if item.status in {"missing_expected", "missing_actual"})
    review_count = sum(1 for item in comparisons if item.status == "review")

    if mismatch_count:
        overall_status = "发现异常"
    elif review_count or missing_count:
        overall_status = "需复核"
    elif pass_count:
        overall_status = "核对通过"
    else:
        overall_status = "未识别"

    return CartonMarkAutoCheckSummary(
        overall_status=overall_status,
        pass_count=pass_count,
        mismatch_count=mismatch_count,
        missing_count=missing_count,
        review_count=review_count,
    )
