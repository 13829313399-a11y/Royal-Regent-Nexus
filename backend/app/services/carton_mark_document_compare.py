"""Compare Excel and PDF evidence with source positions intact."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import lru_cache
from app.schemas.carton_mark import (
    CartonMarkDocumentCheckSummary,
    CartonMarkDocumentComparisonItem,
    CartonMarkDocumentTextItem,
)
from app.services.carton_mark_document_text import (
    _PDF_VECTOR_FIELD_PREFIXES,
    _document_field_key,
    _document_is_unlabelled_numeric_or_physical,
    _document_text_characters,
    _pdf_vector_label_info,
    document_canonical_value,
)
from app.services.carton_mark_fields import extract_fields
from app.services.carton_mark_types import (
    DOCUMENT_LAYOUT_SEPARATORS,
    DocumentCharacter,
    FIELD_DEFINITIONS,
    IDENTIFIER_FIELD_KEYS,
    MAX_DOCUMENT_EXACT_SEARCH_STEPS,
    MAX_DOCUMENT_FUZZY_CHECKS,
)


DOCUMENT_FIELD_COMPATIBILITY_GROUPS = (
    frozenset({"item", "sku"}),
    frozenset({"carton_no", "box_no"}),
)


def _document_fields_compatible(expected_key: str, actual_key: str) -> bool:
    expected_key = _document_normalized_field_key(expected_key)
    actual_key = _document_normalized_field_key(actual_key)
    if not expected_key or not actual_key:
        return False
    if expected_key == actual_key:
        return True
    return any(
        expected_key in group and actual_key in group
        for group in DOCUMENT_FIELD_COMPATIBILITY_GROUPS
    )


def _document_normalized_field_key(key: str) -> str:
    key_aliases = {
        "gross_weight": "gw",
        "net_weight": "nw",
    }
    return key_aliases.get(key, key)


def compare_document_text_items(
    expected_items: list[CartonMarkDocumentTextItem],
    actual_items: list[CartonMarkDocumentTextItem],
) -> list[CartonMarkDocumentComparisonItem]:
    actual_characters: list[DocumentCharacter] = []
    previous_page = ""
    for item_index, item in enumerate(actual_items):
        page = item.location.split(" · ", 1)[0]
        if previous_page and page != previous_page:
            actual_characters.append(DocumentCharacter("\x00", -1, -1, True))
        actual_characters.extend(_document_text_characters(item.text, item_index))
        previous_page = page
    actual_text = "".join(character.value for character in actual_characters)
    used = [character.item_index < 0 for character in actual_characters]
    matches: dict[int, tuple[int, int]] = {}
    canonical_expected = [document_canonical_value(item.text) for item in expected_items]
    exact_search_steps = 0

    for expected_index in sorted(
        range(len(expected_items)),
        key=lambda index: (-len(canonical_expected[index]), index),
    ):
        needle = canonical_expected[expected_index]
        if not needle:
            continue
        start = actual_text.find(needle)
        while start >= 0:
            exact_search_steps += 1
            if exact_search_steps > MAX_DOCUMENT_EXACT_SEARCH_STEPS:
                return [CartonMarkDocumentComparisonItem(
                    status="review",
                    note="文档中存在过多重复文字组合，无法在单次请求内可靠完成逐项配对，请人工复核。",
                )]
            end = start + len(needle)
            if (
                not any(used[start:end])
                and _document_exact_match_is_safe(
                    expected_items[expected_index],
                    actual_items,
                    actual_characters[start:end],
                )
            ):
                matches[expected_index] = (start, end)
                for position in range(start, end):
                    used[position] = True
                break
            start = actual_text.find(needle, start + 1)

    _mark_layout_separators_used(actual_characters, used)
    _mark_repeated_actual_items_used(actual_items, actual_characters, used)
    residuals, partial_residuals = _document_residual_items(
        actual_items,
        actual_characters,
        used,
    )
    ignored_residuals = _document_ignored_residual_indexes(
        residuals,
        expected_items,
        partial_residuals,
        actual_items,
    )
    unmatched_expected = [index for index in range(len(expected_items)) if index not in matches]
    changed_matches: dict[int, int] = {}
    used_residuals: set[int] = set()
    fuzzy_checks = 0
    fuzzy_exhausted = False
    for expected_index in unmatched_expected:
        expected_value = canonical_expected[expected_index]
        best_index = -1
        best_score = 0.0
        for residual_index, residual in enumerate(residuals):
            if residual_index in used_residuals or residual_index in ignored_residuals:
                continue
            actual_value = document_canonical_value(residual.text)
            if not actual_value:
                continue
            if not _document_fuzzy_change_is_safe(
                expected_items[expected_index].text,
                residual.text,
                expected_field_key=expected_items[expected_index].field_key,
                actual_field_key=residual.field_key,
            ):
                continue
            fuzzy_checks += 1
            if fuzzy_checks > MAX_DOCUMENT_FUZZY_CHECKS:
                fuzzy_exhausted = True
                break
            score = _document_changed_similarity(expected_value, actual_value)
            if score > best_score:
                best_score = score
                best_index = residual_index
        if best_index >= 0 and best_score >= 0.62:
            changed_matches[expected_index] = best_index
            used_residuals.add(best_index)
        if fuzzy_exhausted:
            break

    if fuzzy_exhausted:
        return [CartonMarkDocumentComparisonItem(
            status="review",
            note="未配对文字过多，无法在单次请求内可靠区分改字、缺字与新增文字，请人工复核。",
        )]

    comparisons: list[CartonMarkDocumentComparisonItem] = []
    for expected_index, expected in enumerate(expected_items):
        if expected_index in matches:
            start, end = matches[expected_index]
            actual_text_value, actual_location = _document_span_value(
                actual_items,
                actual_characters[start:end],
            )
            comparisons.append(CartonMarkDocumentComparisonItem(
                status="pass",
                expected=expected.text,
                actual=actual_text_value,
                expected_location=expected.location,
                actual_location=actual_location,
            ))
        elif expected_index in changed_matches:
            residual = residuals[changed_matches[expected_index]]
            comparisons.append(CartonMarkDocumentComparisonItem(
                status="changed",
                expected=expected.text,
                actual=residual.text,
                expected_location=expected.location,
                actual_location=residual.location,
                note="Excel 原文在打印 PDF 中存在近似文字，但内容已发生变化。",
            ))
        else:
            comparisons.append(CartonMarkDocumentComparisonItem(
                status="missing",
                expected=expected.text,
                expected_location=expected.location,
                note="Excel 的该段显示文字未在打印 PDF 中找到。",
            ))

    for residual_index, residual in enumerate(residuals):
        if residual_index in used_residuals or residual_index in ignored_residuals:
            continue
        comparisons.append(CartonMarkDocumentComparisonItem(
            status="unexpected",
            actual=residual.text,
            actual_location=residual.location,
            note="打印 PDF 中出现了客户 Excel 没有的文字。",
        ))
    return comparisons


def _document_exact_match_is_safe(
    expected_item: CartonMarkDocumentTextItem,
    actual_items: list[CartonMarkDocumentTextItem],
    characters: list[DocumentCharacter],
) -> bool:
    expected_text = expected_item.text
    expected = document_canonical_value(expected_text)
    item_indexes = {
        character.item_index
        for character in characters
        if character.item_index >= 0
    }
    actual_field_keys = {
        _document_match_field_key(
            actual_items[item_index],
            [character for character in characters if character.item_index == item_index],
        )
        for item_index in item_indexes
    }
    actual_field_keys.discard("")
    expected_field_key = expected_item.field_key
    expected_label_only, expected_label_key, starts_expected_label = (
        _pdf_vector_label_info(expected_text)
    )
    if expected_label_only and starts_expected_label and expected_label_key:
        if any(
            _pdf_vector_label_info(actual_items[item_index].text)[1]
            == expected_label_key
            and _pdf_vector_label_info(actual_items[item_index].text)[2]
            for item_index in item_indexes
        ):
            # A source cell containing only a label can be mis-keyed by a
            # neighbouring Excel header.  The printed label text itself is the
            # stronger evidence; consume only those label characters so a PDF
            # value appended to the same line remains independently auditable.
            return True
    if expected_field_key and any(
        not _document_fields_compatible(expected_field_key, actual_key)
        for actual_key in actual_field_keys
    ):
        return False
    if (
        expected_field_key
        and not actual_field_keys
        and _document_is_unlabelled_numeric_or_physical(expected_text)
    ):
        expected_key = _document_normalized_field_key(expected_field_key)
        if not (
            expected_key in IDENTIFIER_FIELD_KEYS
            and len(expected) >= 6
            and any(
                _document_match_is_slash_delimited_identifier(
                    actual_items[item_index],
                    [
                        character
                        for character in characters
                        if character.item_index == item_index
                    ],
                    expected,
                )
                for item_index in item_indexes
            )
        ):
            return False
    if (
        not expected_field_key
        and actual_field_keys
        and _document_is_unlabelled_numeric_or_physical(expected_text)
    ):
        return False
    if (
        not expected_field_key
        and not actual_field_keys
        and expected.isdigit()
        and len(expected) <= 3
    ):
        return False

    if not expected.isdigit() or len(expected) > 3:
        return True
    identifier_label = re.compile(
        r"\b(?:ITEM|ARTICLE|STYLE|SKU|BAR\s*CODE|BARCODE|PO|P\.O\.?|ORDER|PI)"
        r"\s*(?:NO|NUMBER|#)?\b",
        re.IGNORECASE,
    )
    for item_index in item_indexes:
        actual_text = actual_items[item_index].text
        if not identifier_label.search(actual_text):
            continue
        identifier_values = {
            document_canonical_value(field.value)
            for field in extract_fields(actual_text, source="document_exact_context")
            if field.key in IDENTIFIER_FIELD_KEYS
        }
        if expected not in identifier_values:
            return False
    return True


def _document_match_field_key(
    item: CartonMarkDocumentTextItem,
    characters: list[DocumentCharacter],
) -> str:
    """Resolve field context at the matched substring, not just the whole line."""

    if not characters:
        return item.field_key or _document_field_key(item.text)
    match_start = min(character.original_index for character in characters)
    match_end = max(character.original_index for character in characters) + 1
    matched_text = re.sub(
        r"[^A-Z0-9]",
        "",
        document_canonical_value(item.text[match_start:match_end]),
    )
    matched_candidates = [
        (len(prefix), field_key)
        for prefix, field_key in _PDF_VECTOR_FIELD_PREFIXES
        if field_key and matched_text.startswith(prefix)
    ]
    if matched_candidates:
        return max(matched_candidates)[1]
    before_match = re.sub(
        r"[^A-Z0-9]",
        "",
        document_canonical_value(item.text[:match_start]),
    )
    candidates: list[tuple[int, int, str]] = []
    for prefix, field_key in _PDF_VECTOR_FIELD_PREFIXES:
        if not field_key:
            continue
        position = before_match.rfind(prefix)
        if position >= 0:
            candidates.append((position, len(prefix), field_key))
    if candidates:
        return max(candidates)[2]
    return item.field_key or _document_field_key(item.text)


def _document_match_is_slash_delimited_identifier(
    item: CartonMarkDocumentTextItem,
    characters: list[DocumentCharacter],
    expected: str,
) -> bool:
    if not characters or item.text.count("/") < 2:
        return False
    components = [component.strip() for component in item.text.split("/")]
    if len(components) < 3 or any(not component or len(component) > 40 for component in components):
        return False
    return any(document_canonical_value(component) == expected for component in components)


@lru_cache(maxsize=1)
def _document_field_label_canonicals() -> tuple[str, ...]:
    values = {
        document_canonical_value(value)
        for definition in FIELD_DEFINITIONS
        for value in (definition.label, *definition.aliases)
    }
    values.update({
        document_canonical_value(value)
        for value in (
            "NAME OF SUPPLIER",
            "SUPPLIER NAME",
            "COUNTRY OF ORIGIN",
            "CARTON SIZE(CM)",
            "CARTON SIZE",
            "ITEM DESCRIPTION",
            "PRODUCT DESCRIPTION",
        )
    })
    values.discard("")
    return tuple(sorted(values, key=len, reverse=True))


def _document_ignored_residual_indexes(
    residuals: list[CartonMarkDocumentTextItem],
    expected_items: list[CartonMarkDocumentTextItem],
    partial_residuals: list[bool],
    actual_items: list[CartonMarkDocumentTextItem],
) -> set[int]:
    expected_signatures = {
        document_canonical_value(item.text)
        for item in expected_items
        if document_canonical_value(item.text)
    }
    expected_numbers_by_field: dict[str, set[str]] = {}
    for item in expected_items:
        field_key = _document_normalized_field_key(item.field_key)
        if not field_key:
            continue
        expected_numbers_by_field.setdefault(field_key, set()).update(
            _document_numeric_tokens(item.text)
        )
    actual_by_location = {item.location: item for item in actual_items}
    partial_panel_signatures = {
        (
            residual.location.split(" · ", 1)[0],
            document_canonical_value(actual_by_location[residual.location].text),
        )
        for index, residual in enumerate(residuals)
        if (
            index < len(partial_residuals)
            and partial_residuals[index]
            and residual.location in actual_by_location
        )
    }

    ignored: set[int] = set()
    for index, residual in enumerate(residuals):
        if residual.is_graphic_text:
            ignored.add(index)
            continue
        signature = document_canonical_value(residual.text)
        if not signature:
            ignored.add(index)
            continue
        if (
            not (partial_residuals[index] if index < len(partial_residuals) else False)
            and (
                residual.location.split(" · ", 1)[0],
                signature,
            ) in partial_panel_signatures
        ):
            # The same complete PDF line is printed on another panel of the
            # same page.  One occurrence was already partially consumed by an
            # Excel match, so this is an explicit repeated panel—not an
            # independent substring addition.
            ignored.add(index)
            continue
        if _document_residual_is_layout_only(
            residual.text,
            expected_signatures,
            expected_numbers_by_field,
            actual_field_key=residual.field_key or _document_field_key(residual.text),
            is_partial=(
                partial_residuals[index]
                if index < len(partial_residuals)
                else False
            ),
        ):
            ignored.add(index)
    return ignored


def _document_residual_is_layout_only(
    text: str,
    expected_signatures: set[str],
    expected_numbers_by_field: dict[str, set[str]],
    *,
    actual_field_key: str = "",
    is_partial: bool = False,
) -> bool:
    remaining = document_canonical_value(text)
    if not remaining:
        return True
    if not any(character.isalnum() for character in str(text or "")):
        return True

    # A duplicated side panel may be split differently from the front panel.
    # A sufficiently long fragment that is already contained in one Excel value
    # is still the same source wording, not a PDF addition.
    if is_partial and len(remaining) >= 8 and any(
        remaining in expected
        for expected in expected_signatures
        if len(expected) >= len(remaining)
    ):
        return True

    # Remove exact source wording first.  This tolerates the same ITEM, supplier
    # or static origin line being repeated on another panel while still leaving
    # any newly added suffix/prefix behind for reporting.
    cover_values = sorted(
        (
            value
            for value in expected_signatures
            if len(value) >= 3 and (not value.isdigit() or len(value) >= 4)
        ),
        key=len,
        reverse=True,
    )
    if is_partial:
        for value in cover_values:
            remaining = remaining.replace(value, "")
    if not remaining:
        return True

    before_labels = remaining
    remaining = _strip_document_layout_tokens(
        remaining,
        _document_field_label_canonicals(),
    )
    had_explicit_label = remaining != before_labels
    if not remaining:
        return True
    if is_partial and len(remaining) >= 8 and any(
        remaining in expected
        for expected in expected_signatures
        if len(expected) >= len(remaining)
    ):
        return True
    if (
        is_partial
        and remaining.isdigit()
        and len(remaining) <= 2
        and remaining != before_labels
        and document_canonical_value(text).startswith(("DESCRIPTION", "PRODUCTDESCRIPTION"))
        and any(
            expected.startswith(remaining) and len(expected) >= 8
            for expected in expected_signatures
        )
    ):
        return True

    physical_context = bool(re.search(
        r"(?:\b(?:KG|KGS|CM|CBM|PCS|CTNS?)\b|[X×])",
        str(text or "").upper(),
    ))
    if physical_context:
        numbers = _document_numeric_tokens(remaining)
        if not numbers and had_explicit_label:
            placeholder = _strip_document_layout_tokens(
                remaining,
                ("KGS", "KG", "CTNS", "CTN", "PCS", "CBM", "CM", "OF", "X"),
            )
            if not placeholder:
                return True
        expected_numbers = expected_numbers_by_field.get(
            _document_normalized_field_key(actual_field_key),
            set(),
        )
        if numbers and all(number in expected_numbers for number in numbers):
            non_numeric = re.sub(r"[0-9.,+\-]", "", remaining)
            non_numeric = _strip_document_layout_tokens(
                non_numeric,
                ("KGS", "KG", "CTNS", "CTN", "PCS", "CBM", "CM", "OF", "X"),
            )
            if not non_numeric:
                return True
    return False


def _strip_document_layout_tokens(value: str, tokens: tuple[str, ...]) -> str:
    remaining = value
    changed = True
    while remaining and changed:
        changed = False
        for token in tokens:
            if not token:
                continue
            if remaining == token:
                return ""
            # Very short aliases such as PO/X/OF may only consume a whole edge;
            # longer labels can safely be removed when attached to their value.
            if len(token) >= 3 and remaining.startswith(token):
                remaining = remaining[len(token):]
                changed = True
                break
            if len(token) >= 3 and remaining.endswith(token):
                remaining = remaining[:-len(token)]
                changed = True
                break

        if changed:
            continue
        for token in ("KGS", "KG", "CTNS", "CTN", "PCS", "CBM", "CM", "OF", "X"):
            if remaining == token:
                return ""
            if remaining.startswith(token):
                remaining = remaining[len(token):]
                changed = True
                break
            if remaining.endswith(token):
                remaining = remaining[:-len(token)]
                changed = True
                break
    return remaining


def _document_numeric_tokens(value: str) -> set[str]:
    tokens: set[str] = set()
    for match in re.findall(r"[-+]?\d+(?:[.,]\d+)?", str(value or "")):
        try:
            number = Decimal(match.replace(",", "."))
        except InvalidOperation:
            continue
        normalized = format(number.normalize(), "f")
        tokens.add("0" if normalized in {"-0", "+0"} else normalized)
    return tokens


def _document_fuzzy_change_is_safe(
    expected: str,
    actual: str,
    *,
    expected_field_key: str = "",
    actual_field_key: str = "",
) -> bool:
    """Reserve fuzzy changes for wording/labelled identifiers, never bare values.

    A short weight such as 3.12 must not be paired with an unrelated residual 12.
    Without field context the safe result is missing + unexpected, not a confident
    claim that the customer text was changed.
    """

    if (
        expected_field_key
        and actual_field_key
        and not _document_fields_compatible(expected_field_key, actual_field_key)
    ):
        return False
    if (
        not expected_field_key
        and actual_field_key
        and _document_is_unlabelled_numeric_or_physical(expected)
    ):
        return False
    return not (
        _document_is_unlabelled_numeric_or_physical(expected)
        or _document_is_unlabelled_numeric_or_physical(actual)
    )


def _document_residual_items(
    actual_items: list[CartonMarkDocumentTextItem],
    characters: list[DocumentCharacter],
    used: list[bool],
) -> tuple[list[CartonMarkDocumentTextItem], list[bool]]:
    by_item: dict[int, list[tuple[int, DocumentCharacter]]] = {}
    for position, character in enumerate(characters):
        if character.item_index < 0:
            continue
        by_item.setdefault(character.item_index, []).append((position, character))

    residuals: list[CartonMarkDocumentTextItem] = []
    partial_residuals: list[bool] = []
    for item_index, entries in by_item.items():
        has_used = any(used[position] for position, _character in entries)
        has_unused = any(not used[position] for position, _character in entries)
        is_partial = has_used and has_unused
        group: list[DocumentCharacter] = []
        for position, character in entries:
            if not used[position]:
                group.append(character)
                continue
            if character.value in DOCUMENT_LAYOUT_SEPARATORS:
                continue
            if group:
                _append_document_residual(
                    residuals,
                    partial_residuals,
                    actual_items[item_index],
                    group,
                    is_partial=is_partial,
                )
                group = []
        if group:
            _append_document_residual(
                residuals,
                partial_residuals,
                actual_items[item_index],
                group,
                is_partial=is_partial,
            )
    return residuals, partial_residuals


def _mark_layout_separators_used(
    characters: list[DocumentCharacter],
    used: list[bool],
) -> None:
    for position, character in enumerate(characters):
        if not used[position] and character.value in DOCUMENT_LAYOUT_SEPARATORS:
            used[position] = True


def _mark_repeated_actual_items_used(
    actual_items: list[CartonMarkDocumentTextItem],
    characters: list[DocumentCharacter],
    used: list[bool],
) -> None:
    positions_by_item: dict[int, list[int]] = {}
    for position, character in enumerate(characters):
        if character.item_index >= 0:
            positions_by_item.setdefault(character.item_index, []).append(position)

    fully_used_by_signature: dict[str, list[int]] = {}
    for item_index, positions in positions_by_item.items():
        if not positions or not all(used[position] for position in positions):
            continue
        signature = document_canonical_value(actual_items[item_index].text)
        if signature:
            fully_used_by_signature.setdefault(signature, []).append(item_index)
    if not fully_used_by_signature:
        return

    for item_index, positions in positions_by_item.items():
        signature = document_canonical_value(actual_items[item_index].text)
        source_indexes = fully_used_by_signature.get(signature, [])
        if any(
            (
                _document_locations_are_repeated_panels(
                    actual_items[source_index].location,
                    actual_items[item_index].location,
                )
                or (
                    actual_items[source_index].location.split(" · ", 1)[0]
                    != actual_items[item_index].location.split(" · ", 1)[0]
                    and _document_cross_page_repetition_is_safe(actual_items[item_index])
                )
            )
            for source_index in source_indexes
            if source_index != item_index
        ):
            for position in positions:
                used[position] = True


def _document_locations_are_repeated_panels(left: str, right: str) -> bool:
    left_parts = [part.strip() for part in str(left or "").split(" · ")]
    right_parts = [part.strip() for part in str(right or "").split(" · ")]
    if not left_parts or not right_parts or left_parts[0] != right_parts[0]:
        return False
    panel_names = {"正唛", "侧唛"}
    left_panel = next((part for part in left_parts if part in panel_names), "")
    right_panel = next((part for part in right_parts if part in panel_names), "")
    return bool(left_panel and right_panel and left_panel != right_panel)


def _document_cross_page_repetition_is_safe(item: CartonMarkDocumentTextItem) -> bool:
    canonical = document_canonical_value(item.text)
    if not canonical:
        return False
    if not _document_numeric_tokens(item.text):
        return True
    return (
        (item.field_key or _document_field_key(item.text)) == "description"
        and len(canonical) >= 20
    )


def _append_document_residual(
    residuals: list[CartonMarkDocumentTextItem],
    partial_residuals: list[bool],
    item: CartonMarkDocumentTextItem,
    characters: list[DocumentCharacter],
    *,
    is_partial: bool,
) -> None:
    start = min(character.original_index for character in characters)
    end = max(character.original_index for character in characters) + 1
    text = item.text[start:end].strip(" \t|")
    if document_canonical_value(text):
        residuals.append(CartonMarkDocumentTextItem(
            text=text,
            location=item.location,
            field_key=item.field_key or _document_field_key(item.text),
            is_graphic_text=item.is_graphic_text,
        ))
        partial_residuals.append(is_partial)


def _document_span_value(
    actual_items: list[CartonMarkDocumentTextItem],
    characters: list[DocumentCharacter],
) -> tuple[str, str]:
    ranges: dict[int, tuple[int, int]] = {}
    for character in characters:
        if character.item_index < 0:
            continue
        current = ranges.get(character.item_index)
        if current is None:
            ranges[character.item_index] = (character.original_index, character.original_index + 1)
        else:
            ranges[character.item_index] = (
                min(current[0], character.original_index),
                max(current[1], character.original_index + 1),
            )
    values: list[str] = []
    locations: list[str] = []
    for item_index, (start, end) in ranges.items():
        values.append(actual_items[item_index].text[start:end])
        locations.append(actual_items[item_index].location)
    return " ".join(values).strip(), " → ".join(locations[:4])


def _document_changed_similarity(expected: str, actual: str) -> float:
    if not expected or not actual:
        return 0.0
    shortest = min(len(expected), len(actual))
    longest = max(len(expected), len(actual))
    if shortest / longest < 0.45:
        return 0.0
    ratio = SequenceMatcher(None, expected, actual, autojunk=False).ratio()
    if expected.isdigit() and actual.isdigit() and len(expected) == len(actual):
        distance = sum(left != right for left, right in zip(expected, actual))
        if distance <= max(1, len(expected) // 5):
            ratio = max(ratio, 0.72)
    return ratio


def summarize_document_comparisons(
    comparisons: list[CartonMarkDocumentComparisonItem],
    *,
    force_review: bool = False,
) -> CartonMarkDocumentCheckSummary:
    pass_count = sum(item.status == "pass" for item in comparisons)
    changed_count = sum(item.status == "changed" for item in comparisons)
    missing_count = sum(item.status == "missing" for item in comparisons)
    unexpected_count = sum(item.status == "unexpected" for item in comparisons)
    review_count = sum(item.status == "review" for item in comparisons)
    if force_review:
        overall_status = "需复核"
    elif changed_count or missing_count or unexpected_count:
        overall_status = "发现差异"
    elif review_count:
        overall_status = "需复核"
    else:
        overall_status = "核对通过"
    return CartonMarkDocumentCheckSummary(
        overall_status=overall_status,
        pass_count=pass_count,
        changed_count=changed_count,
        missing_count=missing_count,
        unexpected_count=unexpected_count,
        review_count=review_count,
    )
