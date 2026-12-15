"""Rank candidate sheets and select their supported row clusters."""
from __future__ import annotations

from app.schemas.carton_mark import CartonMarkDocumentTextItem
from app.services.carton_mark_document_scope_fields import (
    _ExcelRow,
    _REQUIRED_PRINT_TABLE_CATEGORIES,
    _RowCluster,
    _SheetCandidate,
    _excel_group,
    _excel_position,
    _is_field_label_key,
    _is_instruction_text,
    _is_signal_key,
    _is_strong_anchor,
    _print_header_category,
    _semantic_key,
)


def _build_sheet_candidates(rows: list[_ExcelRow]) -> list[_SheetCandidate]:
    grouped: dict[str, list[_ExcelRow]] = {}
    for row in rows:
        if row.candidate:
            grouped.setdefault(row.sheet, []).append(row)

    candidates: list[_SheetCandidate] = []
    all_anchor_values = {
        row.keys[index]
        for row in rows
        if row.candidate
        for index in row.anchor_indexes
    }
    for sheet, sheet_rows in grouped.items():
        anchors = frozenset(
            row.keys[index]
            for row in sheet_rows
            for index in row.anchor_indexes
        )
        signal_count = sum(_is_signal_key(key) for row in sheet_rows for key in row.keys)
        match_count = sum(
            _is_signal_key(row.keys[index])
            for row in sheet_rows
            for index in row.matched_indexes
        )
        precision = match_count / max(1, signal_count)
        coverage = len(anchors) / max(1, len(all_anchor_values))
        anchor_strength = min(1.0, len(anchors) / 4)
        score = 0.55 * precision + 0.30 * coverage + 0.15 * anchor_strength
        candidates.append(_SheetCandidate(
            name=sheet,
            order=min(row.order for row in sheet_rows),
            rows=tuple(sheet_rows),
            anchors=anchors,
            score=score,
            precision=precision,
        ))
    return sorted(
        candidates,
        key=lambda candidate: (
            -candidate.score,
            -len(candidate.anchors),
            -candidate.precision,
            candidate.order,
        ),
    )


def _select_sheets(
    candidates: list[_SheetCandidate],
) -> tuple[list[_SheetCandidate], bool]:
    if not candidates:
        return [], False
    primary = candidates[0]
    selected = [primary]
    covered = set(primary.anchors)
    all_anchors = set().union(*(candidate.anchors for candidate in candidates))
    primary_coverage = len(covered) / max(1, len(all_anchors))
    ambiguous = False
    for candidate in candidates[1:]:
        new_anchors = set(candidate.anchors) - covered
        new_share = len(new_anchors) / max(1, len(all_anchors))
        source_table_beside_layout = (
            _looks_like_wide_source_table(candidate)
            and not _looks_like_wide_source_table(primary)
        )
        can_extend = (
            primary_coverage < 0.65
            and new_share >= 0.20
            and len(new_anchors) >= 2
            and candidate.score >= max(0.55, primary.score * 0.80)
            and not source_table_beside_layout
        )
        if can_extend:
            selected.append(candidate)
            covered.update(candidate.anchors)
            primary_coverage = len(covered) / max(1, len(all_anchors))
            continue

        # A near-tied alternative with genuinely different identifiers is unsafe
        # to choose automatically.  Lower-scoring raw tables remain useful source
        # material, but are not themselves a second printable body.
        if (
            new_anchors
            and candidate.score >= primary.score - 0.06
            and candidate.score >= 0.60
        ):
            ambiguous = True
    return selected, ambiguous


def _looks_like_wide_source_table(candidate: _SheetCandidate) -> bool:
    if not candidate.rows:
        return False
    wide_rows = sum(len(row.items) >= 7 for row in candidate.rows)
    return wide_rows / len(candidate.rows) >= 0.60


def _select_body_rows(
    rows: list[_ExcelRow],
    *,
    all_rows: list[_ExcelRow],
) -> tuple[list[_ExcelRow], bool]:
    """Keep the page/item blocks supported by the strongest PDF evidence.

    A workbook may contain four item marks while the supplied PDF is for only one
    of them.  Row-level label matches used to pull all four into scope.  Contiguous
    blocks make the comparison unit explicit: equally supported blocks are all
    retained (multi-page PDF), while weaker blocks with different identifiers are
    excluded and force a human review.
    """

    selected: list[_ExcelRow] = []
    cluster_ambiguous = False
    by_sheet: dict[str, list[_ExcelRow]] = {}
    for row in rows:
        by_sheet.setdefault(row.sheet, []).append(row)

    for sheet_rows in by_sheet.values():
        clusters = _row_clusters(sheet_rows)
        if not clusters:
            continue
        top_score = max(cluster.score for cluster in clusters)
        top_cluster = max(clusters, key=lambda cluster: cluster.score)
        kept_clusters = [top_cluster]
        kept_clusters.extend(
            cluster
            for cluster in clusters
            if cluster is not top_cluster
            and cluster.score >= max(0.56, top_score * 0.88)
        )
        kept_anchor_values = set().union(*(cluster.anchors for cluster in kept_clusters))
        # A compact static template (for example supplier label/value) can sit
        # several rows away from the multi-page data table and therefore score
        # lower than it.  When every cell is directly supported by the PDF and
        # the cluster introduces new evidence, retain it as a second printed
        # section.  Isolated selector cells and wide source rows do not qualify.
        kept_clusters.extend(
            cluster
            for cluster in clusters
            if cluster not in kept_clusters
            and _is_fully_supported_static_cluster(cluster)
            and bool(set(cluster.anchors) - kept_anchor_values)
        )
        kept_anchors = set().union(*(cluster.anchors for cluster in kept_clusters))

        for cluster in clusters:
            if cluster in kept_clusters:
                selected.extend(cluster.rows)
                continue
            novel = set(cluster.anchors) - kept_anchors
            if novel and cluster.score >= 0.52:
                cluster_ambiguous = True

        # Purchase/order headings often sit above the first item block.  They are
        # part of the printed contract, not an alternative item candidate.
        clustered_rows = {id(row) for cluster in kept_clusters for row in cluster.rows}
        for row in sheet_rows:
            if id(row) not in clustered_rows and _is_document_header_row(row):
                selected.append(row)

    selected, selector_ambiguous = _drop_redundant_control_rows(
        selected,
        all_rows=all_rows,
    )
    selected.sort(key=lambda row: row.order)
    # Cluster ambiguity is intentionally not promoted here: unmatched explicit
    # ITEM blocks are handled by _has_explicit_unmatched_item_blocks, while
    # lower-scoring raw/static clusters routinely coexist with the print body.
    _ = cluster_ambiguous
    return selected, selector_ambiguous


def _is_fully_supported_static_cluster(cluster: _RowCluster) -> bool:
    return (
        bool(cluster.rows)
        and all(row.precision >= 0.99 and not row.has_instruction for row in cluster.rows)
        and any(
            len(row.items) >= 2
            and any(_is_field_label_key(key) for key in row.keys)
            for row in cluster.rows
        )
        and all(len(row.items) < 7 for row in cluster.rows)
    )


def _include_adjacent_static_rows(
    all_rows: list[_ExcelRow],
    selected_rows: list[_ExcelRow],
    page_keys: tuple[str, ...],
) -> list[_ExcelRow]:
    """Include fully PDF-supported static text directly beside a body block."""

    output = list(selected_rows)
    selected_ids = {id(row) for row in output}
    selected_numbers: dict[str, set[int]] = {}
    for row in selected_rows:
        if row.row.isdigit() and _can_seed_narrow_template_block(row):
            selected_numbers.setdefault(row.sheet, set()).add(int(row.row))

    # Expand to a fixed point.  A printed template commonly has a strong ITEM
    # row followed by several static/physical rows (brand, weights, dimensions,
    # origin).  A single adjacency pass kept only the first neighbour and left
    # the rest looking like PDF-only additions.  Requiring every value on each
    # newly added row to be present in the PDF prevents this walk from entering
    # blank helper templates or source-only notes.
    changed = True
    while changed:
        changed = False
        for row in all_rows:
            if id(row) in selected_ids or not row.row.isdigit() or row.has_instruction:
                continue
            neighbors = selected_numbers.get(row.sheet, set())
            if not any(abs(int(row.row) - number) == 1 for number in neighbors):
                continue
            meaningful = [
                key
                for item, key in zip(row.items, row.keys)
                if not _is_instruction_text(item.text)
                and len(key) >= 3
                and key not in {"FRONTMARK", "SIDEMARK"}
            ]
            fully_supported = meaningful and all(
                any(key in page for page in page_keys) for key in meaningful
            )
            missing_critical_field = _is_narrow_critical_field_row(row)
            if fully_supported or missing_critical_field:
                output.append(row)
                selected_ids.add(id(row))
                if _can_seed_narrow_template_block(row):
                    selected_numbers.setdefault(row.sheet, set()).add(int(row.row))
                changed = True

    output.sort(key=lambda row: row.order)
    return output


def _can_seed_narrow_template_block(row: _ExcelRow) -> bool:
    # Seven-cell measurement rows (label + 3 values + two X separators + unit)
    # are still printable template rows, not raw source-table rows.
    return len(row.items) <= 10 and not row.has_instruction


def _is_narrow_critical_field_row(row: _ExcelRow) -> bool:
    if not _can_seed_narrow_template_block(row):
        return False
    categories = {
        _print_header_category(key)
        for key in row.keys
        if _print_header_category(key)
    }
    if not categories & _REQUIRED_PRINT_TABLE_CATEGORIES:
        return False
    # A label-only placeholder or blank formula row is not evidence.  Require a
    # concrete sibling value, even when it is a short quantity such as "6".
    return any(
        bool(key)
        and not _print_header_category(key)
        and not _is_instruction_text(item.text)
        for item, key in zip(row.items, row.keys)
    )


def _has_unmatched_item_alternatives(
    rows: list[_ExcelRow],
    selected_rows: list[_ExcelRow],
    selected_sheet_names: set[str],
    page_keys: tuple[str, ...],
) -> bool:
    """Detect other explicit item/article blocks not represented by the PDF."""

    selected_ids = {id(row) for row in selected_rows}
    item_label_stems = ("ITEM", "ARTICLE", "STYLE", "SKU")
    for row in rows:
        if row.sheet not in selected_sheet_names or id(row) in selected_ids:
            continue
        has_item_label = any(
            any(_semantic_key(item.text).startswith(stem) for stem in item_label_stems)
            and _is_field_label_key(_semantic_key(item.text))
            for item in row.items
        )
        if not has_item_label:
            continue
        for item, key in zip(row.items, row.keys):
            if _is_field_label_key(key) or not _is_strong_anchor(item.text, key):
                continue
            if not any(key in page for page in page_keys):
                return True
    return False


def _has_explicit_unmatched_item_blocks(
    items: list[CartonMarkDocumentTextItem],
    selected_sheet_names: set[str],
    page_keys: tuple[str, ...],
) -> bool:
    """Detect a printable item block for which no supplied PDF page exists.

    Multiple item blocks are normal for a multi-page contract.  Only a concrete
    value beside an ITEM/ARTICLE/STYLE/SKU label that is absent from every PDF page
    is ambiguous (the PDF may intentionally be a selected subset).
    """

    grouped: dict[tuple[str, str], list[CartonMarkDocumentTextItem]] = {}
    for index, item in enumerate(items):
        grouped.setdefault(_excel_group(item.location, index), []).append(item)

    item_label_stems = ("ITEM", "ARTICLE", "STYLE", "SKU")
    for (sheet, _), row_items in grouped.items():
        if sheet not in selected_sheet_names:
            continue
        field_label_count = sum(
            _is_field_label_key(_semantic_key(item.text))
            for item in row_items
        )
        # A wide row containing several labels is a source-table header, not an
        # ITEM label/value pair.  Its following columns must not be interpreted
        # as alternative item values.
        if field_label_count >= 2:
            continue
        label_indexes = [
            index
            for index, item in enumerate(row_items)
            if _is_field_label_key(_semantic_key(item.text))
            and any(_semantic_key(item.text).startswith(stem) for stem in item_label_stems)
        ]
        for label_index in label_indexes:
            for item in row_items[label_index + 1:]:
                key = _semantic_key(item.text)
                if _is_field_label_key(key) or not _is_strong_anchor(item.text, key):
                    continue
                if not any(key in page for page in page_keys):
                    return True
                # The first strong value after this label is its value; remaining
                # values on a wide data row belong to other columns.
                break
    return False


def _row_clusters(rows: list[_ExcelRow]) -> list[_RowCluster]:
    ordered = sorted(rows, key=lambda row: row.order)
    groups: list[list[_ExcelRow]] = []
    current: list[_ExcelRow] = []
    previous_number: int | None = None
    for row in ordered:
        number = int(row.row) if row.row.isdigit() else None
        if (
            current
            and number is not None
            and previous_number is not None
            and number - previous_number > 4
        ):
            groups.append(current)
            current = []
        elif current and (number is None or previous_number is None):
            groups.append(current)
            current = []
        current.append(row)
        previous_number = number
    if current:
        groups.append(current)

    clusters: list[_RowCluster] = []
    for group in groups:
        anchors = frozenset(
            row.keys[index]
            for row in group
            for index in row.anchor_indexes
        )
        signal_count = sum(_is_signal_key(key) for row in group for key in row.keys)
        match_count = sum(len(row.matched_indexes) for row in group)
        precision = match_count / max(1, signal_count)
        anchor_strength = min(1.0, len(anchors) / 6)
        density = min(1.0, len(group) / 4)
        score = 0.55 * precision + 0.35 * anchor_strength + 0.10 * density
        clusters.append(_RowCluster(tuple(group), anchors, score))
    return clusters


def _is_document_header_row(row: _ExcelRow) -> bool:
    texts = " ".join(str(item.text or "").upper() for item in row.items)
    has_order_word = "SHIPPING MARK" in texts or "PURCHASE ORDER" in texts or "PO#" in texts
    return has_order_word and bool(row.anchor_indexes)


def _drop_redundant_control_rows(
    rows: list[_ExcelRow],
    *,
    all_rows: list[_ExcelRow],
) -> tuple[list[_ExcelRow], bool]:
    result: list[_ExcelRow] = []
    ambiguous = False
    clean_signatures = [
        tuple(
            key
            for item, key in zip(row.items, row.keys)
            if not _is_instruction_text(item.text) and _is_signal_key(key)
        )
        for row in rows
    ]
    singleton_columns: list[str] = []
    singleton_has_item_label: list[bool] = []
    for row, signature in zip(rows, clean_signatures):
        column = ""
        if len(signature) == 1:
            matching_item = next(
                (
                    item
                    for item, key in zip(row.items, row.keys)
                    if not _is_instruction_text(item.text)
                    and _is_signal_key(key)
                    and key == signature[0]
                ),
                None,
            )
            position = (
                _excel_position(matching_item.location)
                if matching_item is not None
                else None
            )
            column = position[1] if position is not None else ""
        singleton_columns.append(column)
        singleton_has_item_label.append(
            any(_is_item_field_label(_semantic_key(item.text)) for item in row.items)
        )

    for index, row in enumerate(rows):
        signature = clean_signatures[index]
        if row.has_instruction and signature and any(
            other_index != index
            and set(signature).issubset(set(other_signature))
            for other_index, other_signature in enumerate(clean_signatures)
        ):
            continue
        # Repeated print templates often have one selector/control cell above the
        # front and side mark bodies.  When the same single business identifier
        # appears twice in another column, the odd-column singleton is the input
        # selector, not a third printed occurrence.  Keeping it used to create a
        # false missing item even when both printed faces were present in the PDF.
        if (
            len(signature) == 1
            and singleton_columns[index]
            and not singleton_has_item_label[index]
        ):
            same_signature = [
                other_index
                for other_index, other_signature in enumerate(clean_signatures)
                if other_signature == signature and singleton_columns[other_index]
            ]
            current_column_count = sum(
                singleton_columns[other_index] == singleton_columns[index]
                for other_index in same_signature
            )
            labelled_body_columns = {
                singleton_columns[other_index]
                for other_index in same_signature
                if singleton_columns[other_index] != singleton_columns[index]
                and singleton_has_item_label[other_index]
            }
            repeated_labelled_body = any(
                sum(
                    singleton_columns[other_index] == column
                    and singleton_has_item_label[other_index]
                    for other_index in same_signature
                ) >= 2
                for column in labelled_body_columns
            )
            repeated_other_column = any(
                sum(
                    singleton_columns[other_index] == column
                    for other_index in same_signature
                ) >= 2
                for column in {
                    singleton_columns[other_index]
                    for other_index in same_signature
                    if singleton_columns[other_index] != singleton_columns[index]
                }
            )
            if current_column_count == 1 and repeated_labelled_body:
                if _has_adjacent_item_label(row, all_rows):
                    # The value may belong to a split label/value layout rather
                    # than a selector.  Preserve it so a missing third print is
                    # never hidden, and require human confirmation.
                    ambiguous = True
                else:
                    continue
            elif current_column_count == 1 and repeated_other_column:
                # Selector-like repetition without two explicitly labelled body
                # occurrences is not strong enough evidence to delete anything.
                ambiguous = True
        result.append(row)
    return result, ambiguous


def _has_adjacent_item_label(row: _ExcelRow, all_rows: list[_ExcelRow]) -> bool:
    if not row.row.isdigit():
        return False
    row_number = int(row.row)
    for other in all_rows:
        if other.sheet != row.sheet or not other.row.isdigit():
            continue
        if abs(int(other.row) - row_number) > 1:
            continue
        if any(_is_item_field_label(_semantic_key(item.text)) for item in other.items):
            return True
    return False


def _is_item_field_label(key: str) -> bool:
    compact = key.replace(".", "").replace("#", "")
    return any(
        compact == root or compact in {f"{root}NO", f"{root}NUMBER"}
        for root in ("ITEM", "ARTICLE", "STYLE", "SKU")
    )
