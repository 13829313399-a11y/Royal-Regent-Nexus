"""Locate and read PDF mark panels for photo verification."""
from __future__ import annotations

import re
from io import BytesIO
from app.schemas.carton_mark import CartonMarkExtractionStatus
from app.services.carton_mark_fields import (
    barcode_candidate_is_safe,
    build_flexible_alias_pattern,
    extract_carton_certification_values,
    extract_fields,
    field_values_match,
    is_searchable_expected_value,
    normalize_alias_key,
    normalize_compare_value,
    normalize_identifier_value,
    normalize_ocr_lines,
    photo_text_matches_expected_value,
)
from app.services.carton_mark_geometry import dedupe_boxes, expand_box, find_connected_boxes
from app.services.carton_mark_ocr import extract_certification_stamp_ocr_texts, merge_ocr_text_outputs
from app.services.carton_mark_ocr_config import (
    configure_tesseract,
    get_rapidocr_engine,
    missing_tesseract_message,
)
from app.services.carton_mark_pdf_document import _clean_pdf_document_line
from app.services.carton_mark_types import (
    FIELD_BY_KEY,
    FIELD_DEFINITIONS,
    MAX_DOCUMENT_PDF_PAGES,
    PdfMarkRegion,
    PdfTextSpan,
    clip_text,
    fallback_decode_bytes,
)


def extract_pdf_text(pdf_bytes: bytes) -> tuple[str, CartonMarkExtractionStatus]:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        text = fallback_decode_bytes(pdf_bytes)
        return text, CartonMarkExtractionStatus(
            source="pdf_template",
            ok=bool(text.strip()),
            engine="fallback-bytes",
            message="未安装 pypdf，已使用文本字节兜底解析；扫描型 PDF 需要安装 OCR/PDF 解析引擎。",
            raw_text=clip_text(text),
        )

    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        page_texts = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(page_texts)
        return text, CartonMarkExtractionStatus(
            source="pdf_template",
            ok=bool(text.strip()),
            engine="pypdf",
            message="" if text.strip() else "PDF 没有可抽取文本，可能是扫描图或纯图片 PDF，需要 OCR。",
            raw_text=clip_text(text),
        )
    except Exception as exc:
        text = fallback_decode_bytes(pdf_bytes)
        return text, CartonMarkExtractionStatus(
            source="pdf_template",
            ok=bool(text.strip()),
            engine="fallback-bytes",
            message=f"pypdf 解析失败，已尝试兜底文本解析：{exc}",
            raw_text=clip_text(text),
        )


def extract_pdf_vector_mark_regions(pdf_bytes: bytes) -> list[PdfMarkRegion]:
    """Read repeated mark layouts from vector PDF text before falling back to OCR.

    Customer carton-mark PDFs are commonly exported as one very wide page with
    front / side / front / side marks laid out horizontally.  Raster OCR can
    identify the outer boxes but loses table cells, while the original PDF
    already contains text at precise coordinates.  This path keeps that text
    and splits only deliberately wide pages into their horizontal mark areas.
    """
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        return []

    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        regions: list[PdfMarkRegion] = []

        for page_index, page in enumerate(reader.pages):
            page_width = float(page.mediabox.width)
            page_height = float(page.mediabox.height)
            spans: list[PdfTextSpan] = []

            def collect_text(text, _cm, tm, _font_dict, _font_size):
                value = str(text or "").strip()
                if not value:
                    return
                try:
                    x = float(tm[4])
                    y = float(tm[5])
                except (IndexError, TypeError, ValueError):
                    return
                spans.append(PdfTextSpan(text=value, x=x, y=y))

            plain_text = page.extract_text(visitor_text=collect_text) or ""
            page_regions = classify_pdf_mark_regions(build_pdf_vector_mark_regions(
                spans,
                page_width=page_width,
                page_height=page_height,
                page_index=page_index,
            ))
            regions.extend(page_regions)

            # Most production PDFs are ordinary landscape pages rather than a
            # single extra-wide sheet.  Preserve a layout-mode full-page text
            # region for page anchoring and table values (PI/GW/NW/size).  This
            # avoids raster-OCRing every page merely to find an ITEM number.
            try:
                layout_text = page.extract_text(extraction_mode="layout") or ""
            except (TypeError, ValueError):
                layout_text = plain_text
            full_text = normalize_pdf_layout_text(layout_text or plain_text)
            full_fields = {field.key for field in extract_fields(full_text, source="pdf_page_text")}
            if full_text and full_fields.intersection({"po", "pi_no", "item", "sku", "description", "barcode"}):
                regions.append(PdfMarkRegion(
                    kind="full",
                    text=full_text,
                    box=(0, 0, max(1, int(page_width)), max(1, int(page_height))),
                    page_index=page_index,
                ))

        return sorted(regions, key=pdf_region_position_key)
    except Exception:
        return []


def normalize_pdf_layout_text(text: str) -> str:
    """Collapse pypdf layout padding while repairing split label letters."""
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        cells = [cell.strip() for cell in re.split(r"\s{3,}", raw_line.strip()) if cell.strip()]
        if len(cells) >= 2 and len(cells) % 2 == 0:
            middle = len(cells) // 2
            if [normalize_compare_value(cell) for cell in cells[:middle]] == [
                normalize_compare_value(cell) for cell in cells[middle:]
            ]:
                cells = cells[:middle]
        deduped_cells: list[str] = []
        for cell in cells:
            if deduped_cells and normalize_compare_value(cell) == normalize_compare_value(deduped_cells[-1]):
                continue
            deduped_cells.append(cell)
        line = " ".join(deduped_cells)
        line = re.sub(r"\s+", " ", line).strip()
        for _ in range(3):
            line = re.sub(r"\b([A-Za-z])\s+(?=[a-z]{2,}\b)", r"\1", line)
            line = re.sub(r"\b([A-Z])\s+(?=[A-Z]{2,}\b)", r"\1", line)
        line = repair_spaced_field_labels(line)
        cleaned = _clean_pdf_document_line(line)
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def repair_spaced_field_labels(line: str) -> str:
    repaired = line
    aliases = sorted(
        {alias for definition in FIELD_DEFINITIONS for alias in definition.aliases if len(normalize_alias_key(alias)) >= 5},
        key=lambda value: len(normalize_alias_key(value)),
        reverse=True,
    )
    for alias in aliases:
        parts: list[str] = []
        for character in alias:
            if character.isalnum():
                parts.append(re.escape(character) + r"\s*")
            else:
                parts.append(r"[\s./_\-:]*")
        # pypdf's layout mode can collapse the boundary between a repaired
        # label and its value (``DESCRIPTIONRB`` / ``GRS WT3.18``).  Preserve
        # that boundary explicitly, otherwise the normal alias extractor quite
        # correctly refuses to treat the following value as a label suffix.
        current = repaired

        def replace_label(match: re.Match[str], *, replacement: str = alias) -> str:
            needs_separator = (
                match.end() < len(current)
                and current[match.end()].isalnum()
            )
            return replacement + (" " if needs_separator else "")

        repaired = re.sub(
            "".join(parts),
            replace_label,
            current,
            flags=re.IGNORECASE,
        )
    return repaired


def build_pdf_vector_mark_regions(
    spans: list[PdfTextSpan],
    *,
    page_width: float,
    page_height: float,
    page_index: int = 0,
) -> list[PdfMarkRegion]:
    """Build ordered mark regions from text origins on a deliberately wide page."""
    if page_width <= 0 or page_height <= 0 or page_width / page_height < 2.2:
        return []

    # Decorative footer text is often one long vector string spanning every
    # mark.  It is not part of any mark table and would otherwise bridge the
    # horizontal groups, so only use text in the primary page area.
    usable_spans = [
        span
        for span in spans
        if normalize_compare_value(span.text)
        and 0 <= span.x <= page_width
        and span.y >= page_height * 0.32
    ]
    if len(usable_spans) < 6:
        return []

    group_gap = max(80.0, page_width * 0.12)
    groups: list[list[PdfTextSpan]] = []
    last_x: float | None = None
    for span in sorted(usable_spans, key=lambda item: item.x):
        if last_x is None or span.x - last_x <= group_gap:
            if not groups:
                groups.append([])
            groups[-1].append(span)
        else:
            groups.append([span])
        last_x = span.x

    groups = [group for group in groups if len(group) >= 3]
    if len(groups) < 2:
        return []

    regions: list[PdfMarkRegion] = []
    for group in groups:
        text = build_pdf_vector_region_text(group)
        if not text:
            continue
        left = int(min(span.x for span in group))
        right = int(max(span.x for span in group))
        top = int(max(0, page_height - max(span.y for span in group)))
        bottom = int(max(0, page_height - min(span.y for span in group)))
        regions.append(PdfMarkRegion(
            kind="",
            text=text,
            box=(left, top, right, bottom),
            page_index=page_index,
        ))

    return regions


def build_pdf_vector_region_text(spans: list[PdfTextSpan]) -> str:
    if not spans:
        return ""

    row_threshold = 8.0
    rows: list[list[PdfTextSpan]] = []
    for span in sorted(spans, key=lambda item: (-item.y, item.x)):
        row = next(
            (
                candidate
                for candidate in rows
                if abs(span.y - sum(item.y for item in candidate) / len(candidate)) <= row_threshold
            ),
            None,
        )
        if row is None:
            rows.append([span])
        else:
            row.append(span)

    lines = []
    for row in rows:
        line = " | ".join(item.text for item in sorted(row, key=lambda item: item.x))
        if line.strip():
            lines.append(line)
    return "\n".join(lines)


def extract_pdf_template_side_texts(
    pdf_bytes: bytes,
    *,
    fallback_text: str,
    photo_text: str = "",
    metadata: dict[str, str] | None = None,
) -> tuple[str, str, CartonMarkExtractionStatus]:
    regions, status = extract_pdf_mark_regions(pdf_bytes)
    if not regions:
        return fallback_text, fallback_text, status

    selected_regions, status = select_pdf_mark_page(
        regions,
        photo_text=photo_text,
        metadata=metadata or {},
        extraction_status=status,
    )
    if not selected_regions and status.engine == "pdf-page-selection":
        # Do not populate the UI with fields merged from arbitrary pages.  The
        # photo remains visible, but every result is held for manual review.
        return "", "", status
    front_region = next((region for region in selected_regions if region.kind == "front"), None)
    side_region = next((region for region in selected_regions if region.kind == "side"), None)
    full_text = merge_region_texts(region for region in selected_regions if region.kind == "full")
    front_text = merge_ocr_text_outputs([
        full_text,
        front_region.text if front_region else "",
    ])
    side_text = merge_ocr_text_outputs([
        full_text,
        side_region.text if side_region else "",
    ])
    selected_text = merge_region_texts(selected_regions)

    if not front_text:
        front_text = selected_text or fallback_text
    if not side_text:
        side_text = selected_text or fallback_text

    photo_certification = extract_carton_certification_values(photo_text)
    if photo_certification:
        page_index = (
            (status.matched_page - 1)
            if status.matched_page is not None
            else selected_regions[0].page_index
        )
        certification_text = extract_pdf_certification_stamp_text(pdf_bytes, page_index=page_index)
        if certification_text:
            # The certification seal is normally a separate carton face.  Add
            # it to the side template while keeping the selected page body.
            side_text = merge_ocr_text_outputs([side_text, certification_text])
        else:
            review_reason = "照片包含纸箱认证章，但所选 PDF 页未能可靠提取认证章，请人工复核。"
            status = status.model_copy(update={
                "message": f"{status.message} {review_reason}".strip(),
                "requires_review": True,
                "review_reason": review_reason,
            })

    return front_text, side_text, status


def extract_pdf_certification_stamp_text(pdf_bytes: bytes, *, page_index: int) -> str:
    """OCR only the selected page's certification seal, never every PDF page."""
    try:
        from PIL import ImageEnhance, ImageFilter, ImageOps  # type: ignore
        import pypdfium2 as pdfium  # type: ignore
    except Exception:
        return ""
    engine = get_rapidocr_engine()
    if engine is None:
        return ""
    try:
        try:
            document = pdfium.PdfDocument(pdf_bytes)
        except Exception:
            document = pdfium.PdfDocument(BytesIO(pdf_bytes))
        if page_index < 0 or page_index >= len(document):
            return ""
        image = document[page_index].render(scale=3).to_pil().convert("RGB")
        result = engine(image)
        texts = extract_certification_stamp_ocr_texts(
            engine,
            image,
            result,
            ImageEnhance,
            ImageFilter,
            ImageOps,
        )
        return merge_ocr_text_outputs(texts)
    except Exception:
        return ""


def select_pdf_mark_page(
    regions: list[PdfMarkRegion],
    *,
    photo_text: str,
    metadata: dict[str, str],
    extraction_status: CartonMarkExtractionStatus,
) -> tuple[list[PdfMarkRegion], CartonMarkExtractionStatus]:
    """Choose one PDF page from strong, unique anchors found in the photo.

    A PO repeated on every page is deliberately not useful.  An anchor only
    contributes when it identifies exactly one page; this prevents a partial
    or noisy OCR result from silently comparing the photo with page one.
    """
    pages: dict[int, list[PdfMarkRegion]] = {}
    for region in regions:
        pages.setdefault(region.page_index, []).append(region)
    if not pages:
        return [], extraction_status

    ordered_page_indexes = sorted(pages)
    if len(ordered_page_indexes) == 1:
        page_index = ordered_page_indexes[0]
        selected = select_pdf_page_regions(pages[page_index])
        extraction_note = (
            f" {extraction_status.message}"
            if not extraction_status.ok and extraction_status.message
            else ""
        )
        return selected, CartonMarkExtractionStatus(
            source=extraction_status.source,
            ok=extraction_status.ok,
            engine=extraction_status.engine,
            message=f"PDF 仅 1 页，已选择第 {page_index + 1} 页。{extraction_note}".strip(),
            raw_text=clip_text(merge_region_texts(selected)),
            matched_page=page_index + 1,
            page_count=1,
            match_confidence=1.0,
            requires_review=not extraction_status.ok,
            review_reason=extraction_status.message if not extraction_status.ok else "",
        )

    page_texts = {page_index: merge_region_texts(page_regions) for page_index, page_regions in pages.items()}
    page_fields = {
        page_index: {field.key: field.value for field in extract_fields(text, source="pdf_page_anchor")}
        for page_index, text in page_texts.items()
    }
    photo_fields = {field.key: field.value for field in extract_fields(photo_text, source="photo_page_anchor")}
    page_anchor_values = {
        page_index: extract_strong_anchor_values(text)
        for page_index, text in page_texts.items()
    }
    photo_anchor_values = extract_strong_anchor_values(photo_text)
    for key, value in photo_fields.items():
        if key in {"barcode", "item", "sku", "pi_no", "po", "description"} and value:
            photo_anchor_values.setdefault(key, set()).add(value)

    # Metadata is only a photo anchor when OCR also saw that value.  The caller
    # may hold a stale item number, so metadata alone must never select a page.
    for key in ("barcode", "item", "sku", "pi_no", "po"):
        value = (metadata.get(key) or "").strip()
        if key not in photo_fields and value and photo_text_matches_expected_value(photo_text, value, key):
            photo_fields[key] = value
            photo_anchor_values.setdefault(key, set()).add(value)

    anchor_weights = {
        "barcode": 10,
        "item": 9,
        "sku": 9,
        "pi_no": 8,
        "description": 7,
        "po": 5,
    }
    scores = {page_index: 0 for page_index in ordered_page_indexes}
    reasons: dict[int, list[str]] = {page_index: [] for page_index in ordered_page_indexes}
    for key, weight in anchor_weights.items():
        for actual_value in sorted(photo_anchor_values.get(key, set()), key=len):
            actual_value = actual_value.strip()
            if not actual_value:
                continue
            matching_pages = [
                page_index
                for page_index in ordered_page_indexes
                if any(
                    pdf_page_anchor_matches(key, expected, page_texts[page_index], actual_value)
                    for expected in (
                        page_anchor_values[page_index].get(key, set())
                        or {page_fields[page_index].get(key, "")}
                    )
                )
            ]
            if len(matching_pages) != 1:
                continue
            matched_page = matching_pages[0]
            scores[matched_page] += weight
            reason = f"{FIELD_BY_KEY[key].label}={actual_value}"
            if reason not in reasons[matched_page]:
                reasons[matched_page].append(reason)

    best_score = max(scores.values(), default=0)
    best_pages = [page_index for page_index, score in scores.items() if score == best_score]
    if best_score < 5 or len(best_pages) != 1:
        review_reason = (
            f"PDF 共 {len(ordered_page_indexes)} 页；照片未识别到可唯一定位页面的 ITEM、SKU、条码、PI、描述或 PO 强锚点，"
            "未自动选择页面，请人工复核。"
        )
        return [], CartonMarkExtractionStatus(
            source="pdf_template_regions",
            ok=False,
            engine="pdf-page-selection",
            message=review_reason,
            raw_text=clip_text(photo_text),
            page_count=len(ordered_page_indexes),
            match_confidence=0.0,
            requires_review=True,
            review_reason=review_reason,
        )

    page_index = best_pages[0]
    selected = select_pdf_page_regions(pages[page_index])
    reason = "、".join(reasons[page_index])
    extraction_note = (
        f" {extraction_status.message}"
        if not extraction_status.ok and extraction_status.message
        else ""
    )
    return selected, CartonMarkExtractionStatus(
        source=extraction_status.source,
        ok=extraction_status.ok,
        engine=f"{extraction_status.engine}+photo-anchor",
        message=(
            f"已根据照片强锚点（{reason}）从 {len(ordered_page_indexes)} 页中选择 PDF 第 {page_index + 1} 页。"
            f"{extraction_note}"
        ).strip(),
        raw_text=clip_text(merge_region_texts(selected)),
        matched_page=page_index + 1,
        page_count=len(ordered_page_indexes),
        match_confidence=min(1.0, best_score / 10),
        requires_review=not extraction_status.ok,
        review_reason=extraction_status.message if not extraction_status.ok else "",
    )


def extract_strong_anchor_values(text: str) -> dict[str, set[str]]:
    """Extract standalone identifier tokens even when OCR appends a label/value."""
    anchors: dict[str, set[str]] = {}
    lines = normalize_ocr_lines(text)
    for key in ("barcode", "item", "sku", "pi_no", "po"):
        definition = FIELD_BY_KEY[key]
        values: set[str] = set()
        for line in lines:
            for alias in sorted(definition.aliases, key=lambda value: len(normalize_alias_key(value)), reverse=True):
                match = re.search(
                    rf"(?<![A-Z0-9]){build_flexible_alias_pattern(alias)}(?![A-Z0-9])"
                    rf"\s*(?:(?:N[O0]|NUMBER|NUM)\.?\s*)?[:：#=.\-]*\s*"
                    rf"([A-Z0-9][A-Z0-9./\-]{{2,}})",
                    line,
                    re.IGNORECASE,
                )
                if not match:
                    continue
                token = match.group(1).strip(" .-/")
                if key in {"item", "sku"}:
                    token = re.sub(r"(?:ITEM(?:NO)?|DESC(?:RIPTION)?|CTN|QTY)$", "", token, flags=re.IGNORECASE)
                if token.upper() in {"NUMBER", "MADE", "CHINA", "PIECES", "WAREHOUSE"}:
                    continue
                if key == "barcode" and not barcode_candidate_is_safe(token, line):
                    continue
                if is_searchable_expected_value(key, normalize_compare_value(token)):
                    values.add(token)
        extracted = next((field.value for field in extract_fields(text, source="anchor") if field.key == key), "")
        if extracted and is_searchable_expected_value(key, normalize_compare_value(extracted)):
            values.add(extracted)
        if values:
            anchors[key] = values

    descriptions = [field.value for field in extract_fields(text, source="anchor") if field.key == "description"]
    if descriptions:
        anchors["description"] = set(descriptions)
    return anchors


def select_pdf_page_regions(page_regions: list[PdfMarkRegion]) -> list[PdfMarkRegion]:
    """Keep the primary mark pair plus the selected page's full text layer."""
    full_regions = [region for region in page_regions if region.kind == "full"]
    mark_regions = [region for region in page_regions if region.kind != "full"]
    selected = select_primary_pdf_mark_regions(mark_regions or full_regions)
    seen_text = {normalize_compare_value(region.text) for region in selected}
    for region in sorted(full_regions, key=pdf_region_position_key):
        key = normalize_compare_value(region.text)
        if key and key not in seen_text:
            selected.append(region)
            seen_text.add(key)
    return selected


def pdf_page_anchor_matches(key: str, expected: str, page_text: str, actual: str) -> bool:
    if expected:
        if key == "description":
            expected_key = normalize_compare_value(expected)
            actual_key = normalize_compare_value(actual)
            if min(len(expected_key), len(actual_key)) >= 6 and (
                expected_key in actual_key or actual_key in expected_key
            ):
                return True
        elif key in {"barcode", "item", "sku", "pi_no", "po"}:
            numeric_bias = key in {"barcode", "item", "pi_no", "po"}
            expected_key = normalize_identifier_value(expected, numeric_bias=numeric_bias)
            actual_key = normalize_identifier_value(actual, numeric_bias=numeric_bias)
            return bool(expected_key and expected_key == actual_key)
        elif field_values_match(key, expected, actual):
            return True
    if key in {"barcode", "item", "sku", "pi_no", "po"}:
        return False
    return photo_text_matches_expected_value(page_text, actual, key)


def extract_pdf_mark_regions(pdf_bytes: bytes) -> tuple[list[PdfMarkRegion], CartonMarkExtractionStatus]:
    vector_regions = extract_pdf_vector_mark_regions(pdf_bytes)
    if vector_regions:
        return vector_regions, CartonMarkExtractionStatus(
            source="pdf_template_regions",
            ok=True,
            engine="pypdf-vector-coordinates",
            message="已读取 PDF 全部页面的原始文字坐标，待按照片强锚点选择对应页。",
            raw_text=clip_text(merge_region_texts(vector_regions)),
        )

    try:
        from PIL import ImageFilter  # type: ignore
        import pypdfium2 as pdfium  # type: ignore
        import pytesseract  # type: ignore
    except Exception:
        return [], CartonMarkExtractionStatus(
            source="pdf_template_regions",
            ok=False,
            engine="unconfigured",
            message="PDF 正唛/侧唛区域识别引擎未配置。请安装 pypdfium2、Pillow、pytesseract，并部署 Tesseract 或接入 PaddleOCR。",
            raw_text="",
        )

    try:
        try:
            document = pdfium.PdfDocument(pdf_bytes)
        except Exception:
            document = pdfium.PdfDocument(BytesIO(pdf_bytes))

        if not document:
            raise ValueError("PDF 没有页面")

        regions: list[PdfMarkRegion] = []
        tesseract_cmd, tesseract_lang = configure_tesseract(pytesseract)
        if not tesseract_cmd:
            return [], CartonMarkExtractionStatus(
                source="pdf_template_regions",
                ok=False,
                engine="pypdfium2+pytesseract",
                message=f"{missing_tesseract_message()} 已退回使用 PDF 全文模板字段。",
                raw_text="",
            )

        page_count = min(len(document), MAX_DOCUMENT_PDF_PAGES)
        for page_index in range(page_count):
            rendered = document[page_index].render(scale=3).to_pil().convert("RGB")
            page_regions: list[PdfMarkRegion] = []
            boxes = locate_pdf_mark_boxes(rendered, ImageFilter)
            if len(boxes) < 2:
                boxes = dedupe_boxes([
                    *boxes,
                    *locate_pdf_ocr_text_boxes(rendered, pytesseract, tesseract_lang, ImageFilter),
                ])

            for box in boxes[:8]:
                crop = rendered.crop(box)
                text = pytesseract.image_to_string(crop, lang=tesseract_lang)
                if len(normalize_compare_value(text)) < 4:
                    continue
                page_regions.append(PdfMarkRegion(
                    kind="",
                    text=text,
                    box=box,
                    page_index=page_index,
                ))

            page_regions = classify_pdf_mark_regions(page_regions)
            if not page_regions:
                full_page_text = pytesseract.image_to_string(rendered, lang=tesseract_lang)
                if full_page_text.strip():
                    full_page_box = (0, 0, rendered.width, rendered.height)
                    page_regions = [
                        PdfMarkRegion(
                            kind="front",
                            text=full_page_text,
                            box=full_page_box,
                            page_index=page_index,
                        ),
                        PdfMarkRegion(
                            kind="side",
                            text=full_page_text,
                            box=full_page_box,
                            page_index=page_index,
                        ),
                    ]
            regions.extend(page_regions)

        combined_text = merge_region_texts(regions)
        if not regions:
            return [], CartonMarkExtractionStatus(
                source="pdf_template_regions",
                ok=False,
                engine="pypdfium2+pytesseract",
                message="未能在 PDF 中定位正唛/侧唛区域，已退回使用 PDF 全文模板字段。",
                raw_text="",
            )

        return regions, CartonMarkExtractionStatus(
            source="pdf_template_regions",
            ok=True,
            engine="pypdfium2+pytesseract",
            message=f"已 OCR 提取 PDF 全部 {page_count} 页，待按照片强锚点选择对应页。",
            raw_text=clip_text(combined_text),
        )
    except Exception as exc:
        return [], CartonMarkExtractionStatus(
            source="pdf_template_regions",
            ok=False,
            engine="pypdfium2+pytesseract",
            message=f"PDF 正唛/侧唛区域识别失败，已退回使用 PDF 全文模板字段：{exc}",
            raw_text="",
        )


def locate_pdf_mark_boxes(image, image_filter) -> list[tuple[int, int, int, int]]:
    max_analysis_width = 1800
    scale = min(1.0, max_analysis_width / max(image.width, 1))
    analysis_image = image
    if scale < 1:
        analysis_image = image.resize((int(image.width * scale), int(image.height * scale)))

    gray = analysis_image.convert("L")
    mask = gray.point(lambda pixel: 255 if pixel < 125 else 0)
    mask = mask.filter(image_filter.MaxFilter(21))
    mask = mask.filter(image_filter.MinFilter(5))
    boxes = find_connected_boxes(mask)

    scaled_boxes = []
    for left, top, right, bottom in boxes:
        scaled_boxes.append(expand_box(
            (
                int(left / scale),
                int(top / scale),
                int(right / scale),
                int(bottom / scale),
            ),
            image.width,
            image.height,
            padding=28,
        ))

    return dedupe_boxes(scaled_boxes)


def locate_pdf_ocr_text_boxes(image, pytesseract_module, tesseract_lang: str, image_filter) -> list[tuple[int, int, int, int]]:
    try:
        from PIL import Image, ImageDraw  # type: ignore
        from pytesseract import Output  # type: ignore
    except Exception:
        return []

    try:
        data = pytesseract_module.image_to_data(
            image,
            lang=tesseract_lang,
            output_type=Output.DICT,
            config="--psm 11",
        )
    except Exception:
        return []

    max_analysis_width = 1800
    scale = min(1.0, max_analysis_width / max(image.width, 1))
    analysis_size = (int(image.width * scale), int(image.height * scale))
    mask = Image.new("L", analysis_size, 0)
    draw = ImageDraw.Draw(mask)
    padding_x = max(10, int(analysis_size[0] * 0.012))
    padding_y = max(8, int(analysis_size[1] * 0.018))

    for index, raw_text in enumerate(data.get("text", [])):
        text = str(raw_text or "").strip()
        if len(normalize_compare_value(text)) < 2:
            continue

        try:
            confidence = float(data.get("conf", [])[index])
        except Exception:
            confidence = 0
        if confidence < 15:
            continue

        left = int(data.get("left", [])[index] * scale)
        top = int(data.get("top", [])[index] * scale)
        width = int(data.get("width", [])[index] * scale)
        height = int(data.get("height", [])[index] * scale)
        if width < 3 or height < 3:
            continue

        draw.rectangle(
            (
                max(0, left - padding_x),
                max(0, top - padding_y),
                min(analysis_size[0], left + width + padding_x),
                min(analysis_size[1], top + height + padding_y),
            ),
            fill=255,
        )

    mask = mask.filter(image_filter.MaxFilter(31))
    mask = mask.filter(image_filter.MinFilter(5))
    boxes = find_connected_boxes(mask)
    boxes = filter_plausible_mark_boxes(boxes, analysis_size[0], analysis_size[1])

    scaled_boxes = []
    for left, top, right, bottom in boxes:
        scaled_boxes.append(expand_box(
            (
                int(left / scale),
                int(top / scale),
                int(right / scale),
                int(bottom / scale),
            ),
            image.width,
            image.height,
            padding=36,
        ))

    return scaled_boxes


def filter_plausible_mark_boxes(
    boxes: list[tuple[int, int, int, int]],
    image_width: int,
    image_height: int,
) -> list[tuple[int, int, int, int]]:
    filtered = []
    min_width = max(45, int(image_width * 0.035))
    min_height = max(45, int(image_height * 0.07))
    max_width = int(image_width * 0.45)
    max_height = int(image_height * 0.55)

    for box in boxes:
        width = box[2] - box[0]
        height = box[3] - box[1]
        aspect_ratio = width / max(height, 1)
        if width < min_width or height < min_height:
            continue
        if width > max_width or height > max_height:
            continue
        if aspect_ratio < 0.35 or aspect_ratio > 3.6:
            continue
        filtered.append(box)

    return filtered


def classify_pdf_mark_regions(regions: list[PdfMarkRegion]) -> list[PdfMarkRegion]:
    if not regions:
        return []

    widths = [region.box[2] - region.box[0] for region in regions]
    width_threshold = (max(widths) + min(widths)) / 2 if len(widths) > 1 else widths[0]
    classified: list[PdfMarkRegion] = []

    for region in regions:
        width = region.box[2] - region.box[0]
        height = max(region.box[3] - region.box[1], 1)
        aspect_ratio = width / height
        normalized_text = normalize_compare_value(region.text)
        front_score = sum(
            marker in normalized_text
            for marker in ("IMPORTADOR", "DIRECCION", "PROVEEDOR", "RFC")
        )
        side_score = sum(
            marker in normalized_text
            for marker in ("DESCRIPCION", "PIEZASPORBULTO", "CAJANUMERO", "MEAS", "SECCION")
        )
        if front_score != side_score:
            kind = "front" if front_score > side_score else "side"
        else:
            kind = "front" if width >= width_threshold or aspect_ratio >= 1.08 else "side"
        classified.append(PdfMarkRegion(
            kind=kind,
            text=region.text,
            box=region.box,
            page_index=region.page_index,
        ))

    return sorted(classified, key=pdf_region_position_key)


def select_primary_pdf_mark_regions(regions: list[PdfMarkRegion]) -> list[PdfMarkRegion]:
    if not regions:
        return []

    ordered = sorted(regions, key=pdf_region_position_key)
    # A front/side pair must always come from the same PDF page.  Callers that
    # need a later page first narrow ``regions`` with the photo anchor selector.
    first_page_index = ordered[0].page_index
    ordered = [region for region in ordered if region.page_index == first_page_index]
    front_region = next((region for region in ordered if region.kind == "front"), None)
    if front_region is None:
        front_region = ordered[0]

    front_index = next(
        (index for index, region in enumerate(ordered) if region is front_region),
        0,
    )
    side_region = next(
        (region for region in ordered[front_index + 1:] if region.kind == "side"),
        None,
    )
    if side_region is None:
        side_region = next(
            (region for region in ordered if region.kind == "side" and region is not front_region),
            None,
        )
    if side_region is None:
        side_region = next((region for region in ordered[front_index + 1:] if region is not front_region), None)

    selected = [
        PdfMarkRegion(
            kind="front",
            text=front_region.text,
            box=front_region.box,
            page_index=front_region.page_index,
        ),
    ]
    if side_region is not None:
        selected.append(PdfMarkRegion(
            kind="side",
            text=side_region.text,
            box=side_region.box,
            page_index=side_region.page_index,
        ))

    return selected


def pdf_region_position_key(region: PdfMarkRegion) -> tuple[int, int, int, int]:
    left, top, right, bottom = region.box
    return (region.page_index, left, top, -((right - left) * (bottom - top)))


def merge_region_texts(regions) -> str:
    return "\n".join(region.text for region in regions if region.text.strip())
