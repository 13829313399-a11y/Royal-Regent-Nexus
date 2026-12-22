"""Extract carton-mark fields and canonicalize field values."""
from __future__ import annotations

import re
from decimal import Decimal
from app.schemas.carton_mark import CartonMarkComparisonItem, CartonMarkExtractedField
from app.services.carton_mark_types import (
    FIELD_BY_KEY,
    FIELD_DEFINITIONS,
    FIELD_ORDER,
    FieldDefinition,
    IDENTIFIER_FIELD_KEYS,
    OCR_IDENTIFIER_TRANSLATION,
    PHOTO_COUNTRY_PANEL_RE,
    PHOTO_PANEL_COUNT_RE,
)


def extract_fields(text: str, *, source: str) -> list[CartonMarkExtractedField]:
    fields: dict[str, CartonMarkExtractedField] = {}
    normalized_lines = normalize_ocr_lines(text)

    for definition in FIELD_DEFINITIONS:
        value = find_field_value(normalized_lines, definition)
        if value:
            fields[definition.key] = CartonMarkExtractedField(
                key=definition.key,
                label=definition.label,
                value=normalize_extracted_field_value(value, definition),
                confidence=0.76,
                source=source,
            )

    if "wall_type" not in fields:
        wall_match = re.search(r"\b(SINGLE|DOUBLE|TRIPLE)\s+WALL\b", text, re.IGNORECASE)
        if wall_match:
            fields["wall_type"] = CartonMarkExtractedField(
                key="wall_type",
                label=FIELD_BY_KEY["wall_type"].label,
                value=re.sub(r"\s+", " ", wall_match.group(0)).upper(),
                confidence=0.82,
                source=source,
            )

    if "measurement" not in fields:
        measurement_match = re.search(
            r"\b\d+(?:[.,]\d+)?\s*[X×]\s*\d+(?:[.,]\d+)?\s*[X×]\s*\d+(?:[.,]\d+)?\s*(?:CM|CMS|IN|INCHES)?\b",
            text,
            re.IGNORECASE,
        )
        if measurement_match:
            fields["measurement"] = CartonMarkExtractedField(
                key="measurement",
                label=FIELD_BY_KEY["measurement"].label,
                value=re.sub(r"\s+", " ", measurement_match.group(0)).strip(),
                confidence=0.68,
                source=source,
            )

    # Certification stamps are compact tables and OCR often returns their
    # values in reading order while slightly damaging the tiny row labels.
    # A structured stamp parser is more reliable than letting SIZE LIMIT absorb
    # all four adjacent values as one field.
    for key, value in extract_carton_certification_values(text).items():
        definition = FIELD_BY_KEY[key]
        fields[key] = CartonMarkExtractedField(
            key=key,
            label=definition.label,
            value=value,
            confidence=0.78,
            source=source,
        )

    if "barcode" not in fields:
        barcode = find_barcode_candidate(text)
        if barcode:
            fields["barcode"] = CartonMarkExtractedField(
                key="barcode",
                label=FIELD_BY_KEY["barcode"].label,
                value=barcode,
                confidence=0.62,
                source=source,
            )

    return [fields[key] for key in FIELD_ORDER if key in fields]


def extract_carton_certification_values(text: str) -> dict[str, str]:
    normalized = re.sub(r"\s+", " ", str(text or "")).upper()
    markers = (
        "SINGLE WALL", "DOUBLE WALL", "TRIPLE WALL", "SINGLEWALL", "DOUBLEWALL", "TRIPLEWALL",
        "BOX MEET", "CONSTRUCTION",
        "FREIGHT CLASS", "BURSTING", "BUASTING", "MIN.COMB", "MIN COMB",
        "WT.FAC", "WTFAC", "SIZE LIMIT", "GROSS WT", "WT.LT",
    )
    marker_positions = [normalized.find(marker) for marker in markers if normalized.find(marker) >= 0]
    if len(marker_positions) < 2:
        return {}
    stamp_text = normalized[min(marker_positions):]

    values: dict[str, str] = {}
    wall_match = re.search(r"\b(SINGLE|DOUBLE|TRIPLE)\s*WALL\b", stamp_text)
    if wall_match:
        values["wall_type"] = f"{wall_match.group(1)} WALL"

    numeric_values = [int(value) for value in re.findall(r"(?<![A-Z0-9.])([0-9]{2,3})(?![A-Z0-9.])", stamp_text)]
    best_sequence: tuple[int, int, int, int] | None = None
    for index in range(max(0, len(numeric_values) - 3)):
        candidate = tuple(numeric_values[index:index + 4])
        if len(candidate) != 4:
            continue
        bursting, combined, size_limit, gross_limit = candidate
        if 100 <= bursting <= 400 and 20 <= combined <= 150 and 20 <= size_limit <= 120 and 20 <= gross_limit <= 120:
            best_sequence = candidate
            break
    if best_sequence:
        bursting, combined, size_limit, gross_limit = best_sequence
        values.update({
            "bursting_test": str(bursting),
            "min_combined_weight": str(combined),
            "size_limit": str(size_limit),
            "gross_weight_limit": str(gross_limit),
        })
    return values


def enrich_fields_from_expected_values(
    fields: list[CartonMarkExtractedField],
    expected_fields: list[CartonMarkExtractedField],
    text: str,
    *,
    source: str,
) -> list[CartonMarkExtractedField]:
    merged = {field.key: field for field in fields}
    if not normalize_compare_value(text):
        return fields

    for expected in expected_fields:
        if expected.key in merged:
            continue

        expected_value = expected.value.strip()
        if not photo_text_matches_expected_value(text, expected_value, expected.key):
            continue

        definition = FIELD_BY_KEY.get(expected.key)
        if not definition:
            continue

        merged[expected.key] = CartonMarkExtractedField(
            key=definition.key,
            label=definition.label,
            value=expected_value,
            confidence=0.58,
            source=source,
        )

    return [merged[key] for key in FIELD_ORDER if key in merged]


def enrich_expected_fields_from_actual_values(
    expected_fields: list[CartonMarkExtractedField],
    actual_fields: list[CartonMarkExtractedField],
    template_text: str,
    *,
    source: str,
) -> list[CartonMarkExtractedField]:
    merged = {field.key: field for field in expected_fields}
    if not normalize_compare_value(template_text):
        return expected_fields

    for actual in actual_fields:
        if actual.key in merged:
            continue

        actual_value = actual.value.strip()
        if not actual_value:
            continue
        if not photo_text_matches_expected_value(template_text, actual_value, actual.key):
            continue

        definition = FIELD_BY_KEY.get(actual.key)
        if not definition:
            continue

        merged[actual.key] = CartonMarkExtractedField(
            key=definition.key,
            label=definition.label,
            value=actual_value,
            confidence=min(0.62, actual.confidence),
            source=source,
        )

    return [merged[key] for key in FIELD_ORDER if key in merged]


def photo_text_matches_expected_value(text: str, expected_value: str, key: str) -> bool:
    normalized_expected = normalize_compare_value(expected_value)
    if not is_searchable_expected_value(key, normalized_expected):
        return False

    normalized_text = normalize_compare_value(text)
    if normalized_expected in normalized_text:
        return True
    if key not in IDENTIFIER_FIELD_KEYS:
        return False

    numeric_bias = key in {"po", "pi_no", "item", "carton_no", "barcode"}
    expected_identifier = normalize_identifier_value(expected_value, numeric_bias=numeric_bias)
    if not is_searchable_expected_value(key, expected_identifier):
        return False

    candidates = build_identifier_candidates(text, numeric_bias=numeric_bias)
    if any(expected_identifier in candidate for candidate in candidates):
        return True

    max_distance = 2 if len(expected_identifier) >= 8 else 1
    return any(
        fuzzy_contains_identifier(candidate, expected_identifier, max_distance)
        for candidate in candidates
    )


def is_searchable_expected_value(key: str, normalized_value: str) -> bool:
    if key == "barcode":
        return len(normalized_value) >= 8
    if key in {"po", "pi_no", "item", "sku", "carton_no"}:
        return len(normalized_value) >= 4

    return len(normalized_value) >= 6


def normalize_identifier_value(value: str, *, numeric_bias: bool) -> str:
    normalized = value.upper()
    if numeric_bias:
        normalized = normalized.translate(OCR_IDENTIFIER_TRANSLATION)
    return re.sub(r"[^A-Z0-9]+", "", normalized)


def build_identifier_candidates(text: str, *, numeric_bias: bool) -> list[str]:
    tokens = [
        normalize_identifier_value(token, numeric_bias=numeric_bias)
        for token in re.findall(r"[A-Z0-9|]+", text.upper())
    ]
    tokens = [token for token in tokens if token]

    candidates: list[str] = []
    seen: set[str] = set()

    def add_candidate(candidate: str) -> None:
        if candidate and candidate not in seen:
            seen.add(candidate)
            candidates.append(candidate)

    for token in tokens:
        add_candidate(token)

    max_window_size = min(6, len(tokens))
    for window_size in range(2, max_window_size + 1):
        for start in range(0, len(tokens) - window_size + 1):
            add_candidate("".join(tokens[start:start + window_size]))

    joined = "".join(tokens)
    if len(joined) <= 300:
        add_candidate(joined)

    return candidates


def fuzzy_contains_identifier(candidate: str, expected: str, max_distance: int) -> bool:
    if not candidate or not expected:
        return False
    if expected in candidate:
        return True

    min_length = max(1, len(expected) - max_distance)
    max_length = len(expected) + max_distance
    for length in range(min_length, max_length + 1):
        if length > len(candidate):
            continue
        for start in range(0, len(candidate) - length + 1):
            segment = candidate[start:start + length]
            if levenshtein_distance_at_most(expected, segment, max_distance):
                return True

    return False


def levenshtein_distance_at_most(left: str, right: str, max_distance: int) -> bool:
    if abs(len(left) - len(right)) > max_distance:
        return False

    previous = list(range(len(right) + 1))
    for left_index, left_char in enumerate(left, start=1):
        current = [left_index]
        row_min = current[0]
        for right_index, right_char in enumerate(right, start=1):
            cost = 0 if left_char == right_char else 1
            current.append(min(
                current[right_index - 1] + 1,
                previous[right_index] + 1,
                previous[right_index - 1] + cost,
            ))
            row_min = min(row_min, current[-1])

        if row_min > max_distance:
            return False
        previous = current

    return previous[-1] <= max_distance


def levenshtein_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for left_index, left_char in enumerate(left, start=1):
        current = [left_index]
        for right_index, right_char in enumerate(right, start=1):
            cost = 0 if left_char == right_char else 1
            current.append(min(
                current[right_index - 1] + 1,
                previous[right_index] + 1,
                previous[right_index - 1] + cost,
            ))
        previous = current

    return previous[-1]


def merge_metadata_fields(
    fields: list[CartonMarkExtractedField],
    metadata: dict[str, str],
    *,
    source: str,
) -> list[CartonMarkExtractedField]:
    merged = {field.key: field for field in fields}

    for key, value in metadata.items():
        normalized_value = value.strip()
        if not normalized_value or key in merged or key not in FIELD_BY_KEY:
            continue
        definition = FIELD_BY_KEY[key]
        merged[key] = CartonMarkExtractedField(
            key=definition.key,
            label=definition.label,
            value=normalized_value,
            confidence=0.9,
            source=source,
        )

    return [merged[key] for key in FIELD_ORDER if key in merged]


SIDE_WEIGHTED_FIELD_KEYS = {
    "description",
    "quantity",
    "carton_no",
    "box_no",
    "size",
    "gw",
    "nw",
    "measurement",
    "section",
    "pi_no",
    "wall_type",
    "bursting_test",
    "min_combined_weight",
    "size_limit",
    "gross_weight_limit",
}


CERTIFICATION_FIELD_KEYS = {
    "wall_type",
    "bursting_test",
    "min_combined_weight",
    "size_limit",
    "gross_weight_limit",
}


COUNTRY_OF_ORIGIN_NAMES = (
    "UNITED STATES",
    "BANGLADESH",
    "CAMBODIA",
    "INDONESIA",
    "THAILAND",
    "VIETNAM",
    "MALAYSIA",
    "PHILIPPINES",
    "MEXICO",
    "CHINA",
    "INDIA",
    "TAIWAN",
    "USA",
)


def extract_country_of_origin_value(text: str) -> str:
    canonical = normalize_alias_key(str(text or ""))
    for country in COUNTRY_OF_ORIGIN_NAMES:
        country_key = normalize_alias_key(country)
        if f"MADEIN{country_key}" in canonical or f"COUNTRYOFORIGIN{country_key}" in canonical:
            return country
    return ""


def extract_photo_country_panel_evidence(text: str) -> tuple[int, list[str]]:
    panel_matches = [int(value) for value in PHOTO_PANEL_COUNT_RE.findall(str(text or ""))]
    panel_count = max(panel_matches, default=0)
    marked_origins = [
        origin.strip().upper()
        for _index, origin in PHOTO_COUNTRY_PANEL_RE.findall(str(text or ""))
        if origin.strip()
    ]
    if marked_origins:
        return max(panel_count, len(marked_origins)), marked_origins

    origins: list[str] = []
    for line in normalize_ocr_lines(text):
        origin = extract_country_of_origin_value(line)
        if origin and origin not in origins:
            origins.append(origin)
    return max(panel_count, 1 if origins else 0), origins


def compare_country_origin_panels(
    upload_side: str,
    *,
    photo_text: str,
    front_template_text: str,
    side_template_text: str,
) -> list[CartonMarkComparisonItem]:
    expected_faces = [
        ("front", extract_country_of_origin_value(front_template_text)),
        ("side", extract_country_of_origin_value(side_template_text)),
    ]
    expected_faces = [(side, value) for side, value in expected_faces if value]
    if not expected_faces:
        return []

    photo_panel_count, actual_origins = extract_photo_country_panel_evidence(photo_text)
    # Require both template faces only when spatial OCR proves that the single
    # upload contains two repeated product panels.  A close-up of one face must
    # not fail for an unphotographed face, and OCR crop duplicates never increase
    # this count because only primary detector boxes produce the marker.
    required_faces = min(
        len(expected_faces),
        max(1, photo_panel_count),
    )
    expected_origins = [value for _side, value in expected_faces[:required_faces]]
    unmatched_actual = list(actual_origins)
    matching_count = 0
    for expected in expected_origins:
        if expected not in unmatched_actual:
            continue
        unmatched_actual.remove(expected)
        matching_count += 1
    expected_value = f"{' / '.join(expected_origins)}（{required_faces} 面）"
    actual_value = (
        f"{' / '.join(actual_origins)}（{len(actual_origins)} 面）"
        if actual_origins
        else "未识别到产地标识"
    )
    if matching_count >= required_faces:
        status = "pass"
        note = ""
    elif actual_origins and any(origin not in expected_origins for origin in actual_origins):
        status = "mismatch"
        note = "现场照片的产地文字与所选 PDF 页面不一致。"
    else:
        status = "missing_actual"
        note = (
            f"照片空间识别到 {max(1, photo_panel_count)} 个箱唛面板，"
            f"但产地标识仅覆盖 {matching_count}/{required_faces} 面。"
        )
    return [CartonMarkComparisonItem(
        side="side" if required_faces > 1 else upload_side,
        field_key="country_of_origin_panels",
        label="产地标识面板",
        comparison_scope="right_value",
        expected=expected_value,
        actual=actual_value,
        status=status,
        confidence=0.88 if actual_origins else 0.45,
        note=note,
    )]


def extract_field_labels(text: str) -> dict[str, str]:
    candidates = extract_label_candidates(text)
    labels: dict[str, str] = {}
    used_candidates: set[str] = set()
    for definition in FIELD_DEFINITIONS:
        available = [
            candidate
            for candidate in candidates
            if normalize_alias_key(candidate) not in used_candidates
        ]
        exact = find_exact_field_label(available, definition)
        if exact:
            labels[definition.key] = exact
            used_candidates.add(normalize_alias_key(exact))
            continue

        approximate = find_approximate_field_label(available, definition)
        if approximate:
            labels[definition.key] = approximate
            used_candidates.add(normalize_alias_key(approximate))

    return labels


def extract_label_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    seen = set()
    for line in normalize_ocr_lines(text):
        first_cell = line.split("|", 1)[0].strip(" :：|#.-")
        if re.match(r"^\d", first_cell):
            first_cell = re.sub(r"^\d+(?:[.,]\d+)?", "", first_cell).strip(" :：|#.-")
        else:
            first_cell = re.split(r"\d", first_cell, maxsplit=1)[0].strip(" :：|#.-")
        if not first_cell or not re.search(r"[A-Z一-龥]", first_cell, re.IGNORECASE):
            continue
        key = normalize_alias_key(first_cell)
        if not key or key in seen:
            continue
        seen.add(key)
        candidates.append(first_cell)
    return candidates


def find_exact_field_label(candidates: list[str], definition: FieldDefinition) -> str:
    for candidate in candidates:
        candidate_key = normalize_alias_key(candidate)
        for alias in sorted(definition.aliases, key=lambda value: len(normalize_alias_key(value)), reverse=True):
            if candidate_key == normalize_alias_key(alias):
                return candidate
    return ""


def find_approximate_field_label(candidates: list[str], definition: FieldDefinition) -> str:
    best_candidate = ""
    best_distance: int | None = None
    for candidate in candidates:
        candidate_key = normalize_alias_key(candidate)
        if len(candidate_key) < 5:
            continue
        for alias in definition.aliases:
            alias_key = normalize_alias_key(alias)
            if len(alias_key) < 6:
                continue
            distance_limit = max(2, int(max(len(candidate_key), len(alias_key)) * 0.42))
            if not levenshtein_distance_at_most(candidate_key, alias_key, distance_limit):
                continue
            distance = levenshtein_distance(candidate_key, alias_key)
            if best_distance is None or distance < best_distance:
                best_candidate = candidate
                best_distance = distance
    return best_candidate


def field_label_values_match(expected: str, actual: str) -> bool:
    def canonical(value: str) -> str:
        normalized = normalize_alias_key(value)
        return re.sub(r"(?:OF|DE)$", "", normalized)

    expected_key = canonical(expected)
    actual_key = canonical(actual)
    if expected_key == actual_key:
        return True

    # Equivalent labels (for example ``ITEM`` and ``Item No.``) are layout
    # variants of the same field, not changed carton-mark content.  Keep the
    # comparison generic by deriving equivalence from FIELD_DEFINITIONS rather
    # than maintaining customer-specific pairs.
    for definition in FIELD_DEFINITIONS:
        aliases = {canonical(alias) for alias in definition.aliases}
        if expected_key in aliases and actual_key in aliases:
            return True
    return False


def field_values_match(key: str, expected: str, actual: str) -> bool:
    if normalize_compare_value(expected) == normalize_compare_value(actual):
        return True
    if key == "description":
        expected_key = normalize_compare_value(expected)
        actual_key = normalize_compare_value(actual)
        return min(len(expected_key), len(actual_key)) >= 8 and (
            expected_key in actual_key or actual_key in expected_key
        )
    if key in {"quantity", "gw", "nw", "measurement", "bursting_test", "min_combined_weight", "size_limit", "gross_weight_limit"}:
        expected_numbers = [Decimal(value.replace(",", ".")) for value in re.findall(r"\d+(?:[.,]\d+)?", expected)]
        actual_numbers = [Decimal(value.replace(",", ".")) for value in re.findall(r"\d+(?:[.,]\d+)?", actual)]
        if expected_numbers and expected_numbers == actual_numbers:
            return True
    if key == "carton_no":
        expected_numbers = re.findall(r"\d+", expected)
        actual_numbers = re.findall(r"\d+", actual)
        if expected_numbers and actual_numbers:
            if expected_numbers == actual_numbers:
                return True
            if len(expected_numbers) == 1 and len(actual_numbers) == 1:
                return expected_numbers[0].lstrip("0") == actual_numbers[0].lstrip("0")
    if key in IDENTIFIER_FIELD_KEYS:
        numeric_bias = key in {"po", "pi_no", "item", "carton_no", "barcode"}
        return normalize_identifier_value(expected, numeric_bias=numeric_bias) == normalize_identifier_value(
            actual,
            numeric_bias=numeric_bias,
        )

    return False


def find_field_value(lines: list[str], definition: FieldDefinition) -> str:
    for index, line in enumerate(lines):
        for alias in sorted(definition.aliases, key=lambda value: len(normalize_compare_value(value)), reverse=True):
            if (
                definition.key == "quantity"
                and normalize_alias_key(alias) == "PCSCTN"
                and not re.match(
                    rf"^\s*(?:\d+(?:[.,]\d+)?\s*)?{build_flexible_alias_pattern(alias)}\b",
                    line,
                    re.IGNORECASE,
                )
            ):
                continue
            if alias_is_shadowed_by_other_field(line, alias, definition):
                continue
            value = extract_value_after_alias(line, alias)
            if is_plausible_field_value(value, definition):
                return clean_field_value(value)
            if len(normalize_compare_value(alias)) >= 6:
                value = extract_value_before_alias(line, alias)
                if is_plausible_field_value(value, definition):
                    return clean_field_value(value)
            if line_looks_like_alias(line, alias):
                next_value = find_next_line_value(lines, index, definition)
                if next_value:
                    return next_value

    return ""


def alias_is_shadowed_by_other_field(line: str, alias: str, definition: FieldDefinition) -> bool:
    """Do not parse a short field alias inside a longer label from another field."""
    alias_key = normalize_alias_key(alias)
    line_key = normalize_alias_key(line)
    if not alias_key or not line_key:
        return False

    for other_definition in FIELD_DEFINITIONS:
        if other_definition.key == definition.key:
            continue
        for other_alias in other_definition.aliases:
            other_key = normalize_alias_key(other_alias)
            if len(other_key) <= len(alias_key):
                continue
            if alias_key in other_key and other_key in line_key:
                return True

    return False


def normalize_alias_key(value: str) -> str:
    return re.sub(r"[^A-Z0-9一-龥]+", "", value.upper())


def normalize_extracted_field_value(value: str, definition: FieldDefinition) -> str:
    cleaned = clean_field_value(value)
    cleaned = re.sub(r"\s+\*?KEYCODE\b.*$", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+MADE\s+IN\s+CHINA\b.*$", "", cleaned, flags=re.IGNORECASE).strip()
    if definition.key == "description":
        return re.split(r"\s+(?:GRS\.?\s*WT|D|DIM)\s*[:：]", cleaned, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    if definition.key in {"item", "sku", "pi_no"}:
        token_match = re.search(r"[A-Z0-9][A-Z0-9./\-]*", cleaned, re.IGNORECASE)
        token = token_match.group(0) if token_match else cleaned
        if definition.key in {"item", "sku"}:
            token = re.sub(r"(?:ITEM(?:NO)?|DESC(?:RIPTION)?|CTN|QTY)$", "", token, flags=re.IGNORECASE)
        return token
    if definition.key == "barcode":
        digit_match = re.search(r"\d{8,18}", re.sub(r"[\s-]+", "", cleaned))
        return digit_match.group(0) if digit_match else cleaned
    if definition.key in {"gw", "nw", "bursting_test", "min_combined_weight", "size_limit", "gross_weight_limit"}:
        numeric_match = re.search(
            r"[-+]?\d+(?:[.,]\d+)?(?:\s*(?:KGS?|LBS?|KG\s*S|INCHES?|M\.?(?:SQ\.?)?(?:FT\.?)?))?",
            cleaned,
            re.IGNORECASE,
        )
        return re.sub(r"\s+", " ", numeric_match.group(0)).strip() if numeric_match else cleaned
    if definition.key == "measurement":
        return re.sub(r"^\(?\s*CM\s*\)?\s*[:：-]*\s*", "", cleaned, flags=re.IGNORECASE)
    if definition.key != "quantity":
        return cleaned

    numeric_values = re.findall(r"\d+(?:[.,]\d+)?", cleaned)
    if numeric_values:
        return numeric_values[0]
    return cleaned


def extract_value_after_alias(line: str, alias: str) -> str:
    pattern = re.compile(
        rf"(?<![A-Z0-9]){build_flexible_alias_pattern(alias)}(?![A-Z0-9])\s*(?:[:：#=.\-])?\s*(.*)",
        re.IGNORECASE,
    )
    match = pattern.search(line)
    if not match:
        return ""

    value = match.group(1)
    value = strip_leading_label_noise(value)
    value = truncate_at_next_field_alias(value, alias)

    return value


def extract_value_before_alias(line: str, alias: str) -> str:
    """Recover table cells exported as `value + label` in vector PDFs."""
    match = re.search(
        rf"^(.*?){build_flexible_alias_pattern(alias)}(?![A-Z0-9])",
        line,
        re.IGNORECASE,
    )
    if not match:
        return ""

    prefix = match.group(1).strip(" \t|:/\\#=_;")
    if not prefix:
        return ""

    # Keep only the last cell/token: a row can contain another label before
    # this one, while the immediately preceding token is the actual value.
    prefix = prefix.split("|")[-1]
    tokens = re.findall(r"[A-Z0-9][A-Z0-9./-]*", prefix, re.IGNORECASE)
    return tokens[-1] if tokens else ""


def find_next_line_value(lines: list[str], index: int, definition: FieldDefinition) -> str:
    for next_line in lines[index + 1:index + 4]:
        candidate = clean_field_value(truncate_at_next_field_alias(strip_leading_label_noise(next_line), ""))
        if is_plausible_field_value(candidate, definition):
            return candidate

    return ""


def line_looks_like_alias(line: str, alias: str) -> bool:
    cleaned_line = normalize_compare_value(line)
    cleaned_alias = normalize_compare_value(alias)
    if not cleaned_line or not cleaned_alias:
        return False
    if cleaned_line == cleaned_alias:
        return True
    return bool(re.fullmatch(rf"{build_flexible_alias_pattern(alias)}(?:N[O0]|NUMBER|NUM)?", line.strip(), re.IGNORECASE))


def build_flexible_alias_pattern(alias: str) -> str:
    parts = []
    for char in alias:
        upper = char.upper()
        if upper.isspace() or upper in {".", "/", "-", "_"}:
            parts.append(r"[\s./_\-]*")
        elif upper == "O":
            parts.append("[O0]")
        elif upper == "I":
            parts.append("[I1L]")
        elif upper == "S":
            parts.append("[S5]")
        elif upper == "B":
            parts.append("[B8]")
        elif upper.isalnum():
            parts.append(re.escape(upper))
        else:
            parts.append(re.escape(char))

    return "".join(parts)


def strip_leading_label_noise(value: str) -> str:
    value = value.strip(" \t|:/\\#=_;")
    value = re.sub(r"^(?:N[O0]|NO\.|NUMBER|NUM|#)\b\s*[:：#=.\-]?\s*", "", value, flags=re.IGNORECASE)
    return value.strip(" \t|:/\\#=_;")


def truncate_at_next_field_alias(value: str, current_alias: str) -> str:
    earliest = len(value)
    current_key = normalize_compare_value(current_alias)

    for definition in FIELD_DEFINITIONS:
        for alias in definition.aliases:
            if current_key and normalize_compare_value(alias) == current_key:
                continue
            split_match = re.search(
                rf"(?<![A-Z0-9]){build_flexible_alias_pattern(alias)}(?![A-Z0-9])",
                value,
                re.IGNORECASE,
            )
            if split_match and split_match.start() < earliest:
                earliest = split_match.start()

    return value[:earliest]


def is_plausible_field_value(value: str, definition: FieldDefinition) -> bool:
    cleaned = clean_field_value(value)
    normalized = normalize_compare_value(cleaned)
    if not normalized:
        return False
    if any(normalized == normalize_compare_value(alias) for alias in definition.aliases):
        return False
    if any(normalized == normalize_compare_value(other_alias) for field in FIELD_DEFINITIONS for other_alias in field.aliases):
        return False

    if definition.key in {
        "po", "pi_no", "item", "sku", "quantity", "carton_no", "box_no", "gw", "nw",
        "measurement", "barcode", "bursting_test", "min_combined_weight", "size_limit",
        "gross_weight_limit",
    } and not re.search(r"\d", cleaned):
        return False
    if definition.key == "measurement" and len(re.findall(r"\d+(?:[.,]\d+)?", cleaned)) < 2:
        return False
    if definition.key in {"gw", "nw", "bursting_test", "min_combined_weight", "size_limit", "gross_weight_limit"}:
        return bool(re.search(r"\d+(?:[.,]\d+)?", cleaned))

    return bool(re.search(r"[A-Z0-9一-龥]", cleaned, re.IGNORECASE))


def find_barcode_candidate(text: str) -> str:
    candidates = re.findall(r"\b\d{12,14}\b", text)
    for match in re.finditer(r"(?<!\d)(?:\d[\s-]+){11,13}\d(?!\d)", text):
        candidates.append(re.sub(r"\D", "", match.group(0)))
    candidates = [candidate for candidate in candidates if barcode_candidate_is_safe(candidate, text)]
    if not candidates:
        return ""

    return max(candidates, key=len)


def barcode_candidate_is_safe(candidate: str, context: str) -> bool:
    digits = re.sub(r"\D", "", candidate)
    if len(digits) not in {12, 13, 14}:
        return False
    for match in re.finditer(re.escape(candidate), context, re.IGNORECASE):
        prefix = context[max(0, match.start() - 28):match.start()].upper()
        if re.search(r"(?:ORDER|PO|P\.O|CONTRACT|DOCUMENT|DOC|PI|ITEM|ARTICLE)\s*(?:NO|NUMBER|#)?\W*$", prefix):
            return False
    return True


def normalize_ocr_lines(text: str) -> list[str]:
    text = text.replace("\r", "\n")
    lines = []
    for raw_line in text.split("\n"):
        line = re.sub(r"\s+", " ", raw_line).strip(" \t|")
        if line:
            lines.append(line)
    return lines


def clean_field_value(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip(" :：|#.-")
    return value[:120]


def normalize_compare_value(value: str) -> str:
    value = value.upper()
    value = value.replace("O", "0") if re.fullmatch(r"[A-Z0-9\s\-/.]+", value) else value
    return re.sub(r"[^A-Z0-9一-龥]+", "", value)
