"""Read PDF text and graphics evidence for document verification."""
from __future__ import annotations

import re
import unicodedata
from io import BytesIO
from app.schemas.carton_mark import CartonMarkDocumentTextItem, CartonMarkExtractionStatus
from app.services.carton_mark_document_text import (
    _document_field_key,
    _document_is_unlabelled_numeric_or_physical,
    _pdf_vector_label_info,
    document_canonical_value,
)
from app.services.carton_mark_fields import extract_fields
from app.services.carton_mark_ocr import rapidocr_image_to_text, resize_for_ocr, tesseract_image_to_string
from app.services.carton_mark_ocr_config import (
    configure_tesseract,
    get_rapidocr_engine,
    missing_tesseract_message,
)
from app.services.carton_mark_types import (
    CartonMarkDocumentConfigurationError,
    CartonMarkDocumentError,
    DocumentExtraction,
    MAX_DOCUMENT_ITEM_CHARS,
    MAX_DOCUMENT_PDF_PAGES,
    MAX_DOCUMENT_TEXT_ITEMS,
    PdfGraphicRegion,
    PdfTextSpan,
    _PdfVectorDocumentLine,
    clip_text,
)


def _clean_pdf_document_line(value: str) -> str:
    """Drop broken embedded-font output without losing ordinary business text."""

    cleaned: list[str] = []
    script_counts: dict[str, int] = {}
    supported_letters = 0
    unsupported_letters = 0
    for character in str(value or ""):
        category = unicodedata.category(character)
        if (
            character in {"\ufffd", "\ufffc", "\ufeff", "\u00ad"}
            or category in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
        ):
            cleaned.append(" ")
            continue
        cleaned.append(character)
        name = unicodedata.name(character, "")
        script = next((
            candidate
            for candidate in (
                "LATIN", "CJK", "HIRAGANA", "KATAKANA", "HANGUL", "CYRILLIC",
                "ARABIC", "GREEK", "HEBREW", "DEVANAGARI", "BENGALI", "GUJARATI",
                "GURMUKHI", "TAMIL", "TELUGU", "KANNADA", "MALAYALAM", "THAI",
                "LAO", "GEORGIAN", "ARMENIAN", "TIBETAN", "MYANMAR",
            )
            if candidate in name
        ), "")
        if not character.isalpha() and not (category.startswith("M") and script):
            continue
        if script:
            script_counts[script] = script_counts.get(script, 0) + 1
            supported_letters += 1
        else:
            unsupported_letters += 1

    text = re.sub(r"\s+", " ", "".join(cleaned)).strip()
    letter_count = supported_letters + unsupported_letters
    if not document_canonical_value(text) or not any(character.isalnum() for character in text):
        return ""
    # Legitimate carton text in this workflow may mix Latin with Chinese,
    # Cyrillic or Arabic.  Broken subset fonts instead produce several unrelated
    # scripts (Tibetan, Georgian, Hebrew, Indic glyphs, etc.) in one short line.
    if unsupported_letters > max(1, int(letter_count * 0.12)):
        return ""
    significant_scripts = sum(count >= 2 for count in script_counts.values())
    if len(script_counts) >= 3 or significant_scripts > 2:
        return ""
    if (
        len(script_counts) >= 2
        and letter_count <= 4
        and "LATIN" not in script_counts
    ):
        return ""
    compact = document_canonical_value(text)
    if text.upper() in {"PAP", "RESY"}:
        return ""
    if (
        len([character for character in text if character.isalnum()]) <= 2
        and any(ord(character) > 127 and "LATIN" in unicodedata.name(character, "") for character in text)
    ):
        return ""
    return text


def _annotate_pdf_vector_region(lines: list[_PdfVectorDocumentLine], page_height: float) -> None:
    """Attach field context using visual rows, then safe ordered columns."""

    slots = [index for index, line in enumerate(lines) if line.label_only]
    if not slots:
        return

    used_values: set[int] = set()
    row_tolerance = max(3.0, page_height * 0.012)
    # First handle ordinary tables whose label and value share a visual row.
    for slot_index in slots:
        slot = lines[slot_index]
        candidates = [
            index
            for index, value in enumerate(lines)
            if (
                index not in used_values
                and not value.label_only
                and not value.starts_field_label
                and value.x > slot.x + 8.0
                and abs(value.y - slot.y) <= row_tolerance
            )
        ]
        if not candidates:
            continue
        value_index = min(
            candidates,
            key=lambda index: (abs(lines[index].y - slot.y), lines[index].x - slot.x),
        )
        lines[value_index].field_key = slot.field_key
        used_values.add(value_index)

    # Broken text matrices in a few vendor PDFs make later value y-coordinates
    # unusable, while callback order remains label-column then value-column.  Use
    # that fallback only for an unambiguous 1:1 block of at least three rows.
    remaining_slots = [index for index in slots if not any(
        value_index in used_values
        and abs(lines[value_index].y - lines[index].y) <= row_tolerance
        and lines[value_index].x > lines[index].x + 8.0
        for value_index in used_values
    )]
    if len(remaining_slots) < 3:
        return
    label_xs = sorted(lines[index].x for index in remaining_slots)
    label_x = label_xs[len(label_xs) // 2]
    remaining_values = [
        index
        for index, value in enumerate(lines)
        if (
            index not in used_values
            and not value.label_only
            and not value.starts_field_label
            and value.x > label_x + 8.0
        )
    ]
    if (
        len(remaining_values) != len(remaining_slots)
        or not remaining_values
        or max(lines[index].order for index in remaining_slots)
        >= min(lines[index].order for index in remaining_values)
    ):
        return
    for slot_index, value_index in zip(remaining_slots, remaining_values):
        lines[value_index].field_key = lines[slot_index].field_key


def _pdf_transform_point(
    x: float,
    y: float,
    matrix,
) -> tuple[float, float]:
    try:
        a, b, c, d, e, f = (float(value) for value in matrix[:6])
    except (TypeError, ValueError):
        a, b, c, d, e, f = 1.0, 0.0, 0.0, 1.0, 0.0, 0.0
    return a * x + c * y + e, b * x + d * y + f


def _pdf_graphic_path_region(
    points: list[tuple[float, float]],
    path_kinds: set[str],
    *,
    page_width: float,
    page_height: float,
) -> PdfGraphicRegion | None:
    """Return a small non-rectangular artwork boundary, never a form cell.

    Customer-added logos, certification marks and stamps are normally drawn as
    paths. Business tables use the PDF rectangle operator, while the outer mark
    panels are far larger than an artwork object. This geometry distinction lets
    us ignore text inside arbitrary artwork without hard-coding customer words.
    """

    if len(points) < 2 or path_kinds == {"re"}:
        return None
    left = min(point[0] for point in points)
    right = max(point[0] for point in points)
    bottom = min(point[1] for point in points)
    top = max(point[1] for point in points)
    width = right - left
    height = top - bottom
    page_area = max(page_width * page_height, 1.0)
    area_ratio = width * height / page_area
    if (
        width < page_width * 0.02
        or height < page_height * 0.025
        or area_ratio < 0.0002
        or area_ratio > 0.08
    ):
        return None
    return PdfGraphicRegion(left=left, bottom=bottom, right=right, top=top)


def _pdf_span_is_inside_graphic(
    span: PdfTextSpan,
    regions: list[PdfGraphicRegion],
    *,
    page_width: float,
    page_height: float,
) -> bool:
    margin = max(2.0, min(page_width, page_height) * 0.004)
    return any(
        region.left - margin <= span.x <= region.right + margin
        and region.bottom - margin <= span.y <= region.top + margin
        for region in regions
    )


def build_pdf_vector_document_items(
    spans: list[PdfTextSpan],
    *,
    page_width: float,
    page_height: float,
    page_index: int,
) -> list[CartonMarkDocumentTextItem]:
    """Keep the two printed mark bodies on an ordinary landscape PDF page.

    The customer's production PDF often has instructions and an order/item
    heading above the red mark frames.  The actual front and side marks occupy
    the lower-left and lower-right areas, so coordinate scoping removes that
    production-only text while retaining additions inside either mark.
    """

    if page_width <= 0 or page_height <= 0 or page_width / page_height < 1.20:
        return []

    regions = (
        ("正唛", [span for span in spans if span.x <= page_width * 0.40]),
        ("侧唛", [span for span in spans if span.x >= page_width * 0.58]),
    )
    items: list[CartonMarkDocumentTextItem] = []
    for region_name, region_spans in regions:
        region_lines: list[_PdfVectorDocumentLine] = []
        for span_order, span in enumerate(region_spans):
            # Visitor callbacks can contain several logical rows in one text
            # object.  Keep every row so additions such as quantity/carton count
            # and side-mark MADE IN CHINA remain independently auditable.
            if span.y > page_height * 0.57:
                continue
            for raw_line in str(span.text or "").replace("\r", "\n").split("\n"):
                line = _clean_pdf_document_line(raw_line)
                if not line:
                    continue
                compact_line = document_canonical_value(line)
                if (
                    compact_line == "20"
                    and (
                        page_width * 0.32 <= span.x <= page_width * 0.40
                        or span.x >= page_width * 0.82
                    )
                ):
                    # Resin/recycling artwork is commonly emitted as separate
                    # PAP and 20 glyphs at the outer edge of each mark panel.
                    continue
                label_only, prefix_key, starts_field_label = _pdf_vector_label_info(line)
                region_lines.append(_PdfVectorDocumentLine(
                    text=line,
                    x=span.x,
                    y=span.y,
                    order=span_order,
                    field_key=prefix_key if starts_field_label else _document_field_key(line),
                    label_only=label_only,
                    starts_field_label=starts_field_label,
                    is_graphic_text=span.is_graphic_text,
                ))
        _annotate_pdf_vector_region(region_lines, page_height)
        for line_number, line in enumerate(region_lines, start=1):
                items.append(CartonMarkDocumentTextItem(
                    text=line.text,
                    location=f"第 {page_index} 页 · {region_name} · 第 {line_number} 行",
                    field_key=line.field_key,
                    is_graphic_text=line.is_graphic_text,
                ))

    if len(items) < 3:
        return []
    fields = extract_fields("\n".join(item.text for item in items), source="pdf_document_vector")
    if len({field.key for field in fields}) < 2:
        return []
    return items


def _extract_pdf_page_vector_document_items(
    page,
    page_index: int,
) -> list[CartonMarkDocumentTextItem]:
    try:
        page_width = float(page.mediabox.width)
        page_height = float(page.mediabox.height)
        spans: list[PdfTextSpan] = []
        graphic_regions: list[PdfGraphicRegion] = []
        path_points: list[tuple[float, float]] = []
        path_kinds: set[str] = set()

        def collect_text(text, _cm, tm, _font_dict, _font_size):
            value = str(text or "")
            if not value.strip():
                return
            try:
                spans.append(PdfTextSpan(text=value, x=float(tm[4]), y=float(tm[5])))
            except (IndexError, TypeError, ValueError):
                return

        def collect_operand(operator, operands, cm, _tm):
            nonlocal path_points, path_kinds
            name = operator.decode("latin1") if isinstance(operator, bytes) else str(operator)
            try:
                values = [float(value) for value in operands]
            except (TypeError, ValueError):
                values = []
            if name in {"m", "l"} and len(values) >= 2:
                path_points.append(_pdf_transform_point(values[0], values[1], cm))
                path_kinds.add(name)
                return
            if name == "c" and len(values) >= 6:
                path_points.extend(
                    _pdf_transform_point(values[index], values[index + 1], cm)
                    for index in (0, 2, 4)
                )
                path_kinds.add(name)
                return
            if name in {"v", "y"} and len(values) >= 4:
                path_points.extend(
                    _pdf_transform_point(values[index], values[index + 1], cm)
                    for index in (0, 2)
                )
                path_kinds.add(name)
                return
            if name == "re" and len(values) >= 4:
                x, y, width, height = values[:4]
                path_points.extend(
                    _pdf_transform_point(point_x, point_y, cm)
                    for point_x, point_y in (
                        (x, y),
                        (x + width, y),
                        (x + width, y + height),
                        (x, y + height),
                    )
                )
                path_kinds.add(name)
                return
            if name not in {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}:
                return
            if name != "n":
                region = _pdf_graphic_path_region(
                    path_points,
                    path_kinds,
                    page_width=page_width,
                    page_height=page_height,
                )
                if region is not None:
                    graphic_regions.append(region)
            path_points = []
            path_kinds = set()

        page.extract_text(
            visitor_text=collect_text,
            visitor_operand_before=collect_operand,
        )
        spans = [
            PdfTextSpan(
                text=span.text,
                x=span.x,
                y=span.y,
                is_graphic_text=_pdf_span_is_inside_graphic(
                    span,
                    graphic_regions,
                    page_width=page_width,
                    page_height=page_height,
                ),
            )
            for span in spans
        ]
        return build_pdf_vector_document_items(
            spans,
            page_width=page_width,
            page_height=page_height,
            page_index=page_index,
        )
    except Exception:
        return []


def extract_pdf_document_items(content: bytes) -> DocumentExtraction:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception as exc:
        raise CartonMarkDocumentConfigurationError(
            "服务器未配置 PDF 文字读取组件"
        ) from exc

    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise CartonMarkDocumentError("打印 PDF 已加密，无法核对显示文字")
        page_count = len(reader.pages)
    except CartonMarkDocumentError:
        raise
    except Exception as exc:
        raise CartonMarkDocumentError(f"打印 PDF 无法读取：{exc}") from exc
    if page_count == 0:
        raise CartonMarkDocumentError("打印 PDF 没有页面")
    if page_count > MAX_DOCUMENT_PDF_PAGES:
        raise CartonMarkDocumentError("打印 PDF 页数超过 100 页")

    items: list[CartonMarkDocumentTextItem] = []
    reviews: list[tuple[str, str]] = []
    failed_pages: list[int] = []
    empty_text_pages: list[int] = []
    vector_page_count = 0
    for page_index, page in enumerate(reader.pages, start=1):
        vector_items = _extract_pdf_page_vector_document_items(page, page_index)
        if vector_items:
            items.extend(vector_items)
            vector_page_count += 1
            continue
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            failed_pages.append(page_index)
            reviews.append((f"第 {page_index} 页", f"PDF 文字层读取失败：{exc}"))
            continue
        before_count = len(items)
        _append_pdf_lines(items, text, page_index)
        if len(items) == before_count:
            empty_text_pages.append(page_index)

    if items:
        message = ""
        for page_index in empty_text_pages:
            reviews.append((
                f"第 {page_index} 页",
                "该 PDF 页没有可读取文字层，可能为空白页或图片文字页，请人工确认。",
            ))
        if failed_pages:
            message = f"有 {len(failed_pages)} 页文字层读取失败。"
        if empty_text_pages:
            message = (
                (message + " " if message else "")
                + f"有 {len(empty_text_pages)} 页没有可读取文字层。"
            )
        if vector_page_count:
            vector_message = (
                f"已按文字坐标提取 {vector_page_count} 页箱唛正文，"
                "排除红框外制作页眉与说明。"
            )
            message = f"{vector_message} {message}".strip()
        engine = (
            "pypdf-vector-coordinates"
            if vector_page_count == page_count
            else "pypdf-vector-coordinates+pypdf"
            if vector_page_count
            else "pypdf"
        )
        return DocumentExtraction(
            items=items,
            status=CartonMarkExtractionStatus(
                source="print_pdf",
                ok=not failed_pages and not empty_text_pages,
                engine=engine,
                message=message,
                raw_text=clip_text("\n".join(item.text for item in items)),
            ),
            reviews=reviews,
        )

    ocr = _extract_pdf_document_items_with_ocr(content, page_count)
    return ocr


def _append_pdf_lines(
    items: list[CartonMarkDocumentTextItem],
    text: str,
    page_index: int,
) -> None:
    page_start = len(items)
    line_number = 0
    pending_field_key = ""
    for raw_line in str(text or "").replace("\r", "\n").split("\n"):
        line = _clean_pdf_document_line(raw_line)
        if not document_canonical_value(line):
            continue
        if line_number == 0 and re.fullmatch(r"(\d)\s+\1", line):
            # Some flattened recycling artwork is exposed by pypdf as two
            # identical isolated glyphs before the mark body starts.
            continue
        line_number += 1
        if len(line) > MAX_DOCUMENT_ITEM_CHARS:
            raise CartonMarkDocumentError(f"打印 PDF 第 {page_index} 页存在异常超长文字行")
        if len(items) >= MAX_DOCUMENT_TEXT_ITEMS:
            raise CartonMarkDocumentError("打印 PDF 的文字行过多")
        explicit_field_key = _document_field_key(line)
        field_key = explicit_field_key
        if (
            not field_key
            and pending_field_key
            and _document_is_unlabelled_numeric_or_physical(line)
        ):
            field_key = pending_field_key
            pending_field_key = ""
        label_only, _prefix_key, _starts_field_label = _pdf_vector_label_info(line)
        pending_field_key = explicit_field_key if label_only else ""
        items.append(CartonMarkDocumentTextItem(
            text=line,
            location=f"第 {page_index} 页 · 第 {line_number} 行",
            field_key=field_key,
        ))
    _annotate_reverse_order_pdf_labels(items, page_start)


def _annotate_reverse_order_pdf_labels(
    items: list[CartonMarkDocumentTextItem],
    page_start: int,
) -> None:
    """Pair value rows when a PDF emits values before its label column."""

    page_items = items[page_start:]
    index = 0
    while index < len(page_items):
        label_only, _key, _starts = _pdf_vector_label_info(page_items[index].text)
        if not label_only:
            index += 1
            continue
        label_indexes: list[int] = []
        while index < len(page_items):
            is_label, _key, _starts = _pdf_vector_label_info(page_items[index].text)
            if not is_label:
                break
            label_indexes.append(index)
            index += 1
        if len(label_indexes) < 2:
            continue
        first_label = label_indexes[0]
        previous_boundary = max(
            (
                candidate
                for candidate in range(first_label - 1, -1, -1)
                if page_items[candidate].field_key in {"item", "sku", "description"}
            ),
            default=-1,
        )
        value_indexes = [
            candidate
            for candidate in range(previous_boundary + 1, first_label)
            if (
                not page_items[candidate].field_key
                and _document_is_unlabelled_numeric_or_physical(page_items[candidate].text)
            )
        ]
        if len(value_indexes) < len(label_indexes):
            continue
        value_indexes = value_indexes[-len(label_indexes):]
        for label_index, value_index in zip(label_indexes, value_indexes):
            _label_only, field_key, _starts = _pdf_vector_label_info(
                page_items[label_index].text
            )
            if not field_key:
                continue
            original_index = page_start + value_index
            items[original_index] = CartonMarkDocumentTextItem(
                text=items[original_index].text,
                location=items[original_index].location,
                field_key=field_key,
            )


def _extract_pdf_document_items_with_ocr(content: bytes, page_count: int) -> DocumentExtraction:
    if page_count > 20:
        message = "PDF 没有可读取文字层，且超过 20 页，未执行请求时 OCR。"
        return DocumentExtraction(
            items=[],
            status=CartonMarkExtractionStatus(
                source="print_pdf",
                ok=False,
                engine="pypdf",
                message=message,
                raw_text="",
            ),
            reviews=[("打印 PDF", message)],
        )
    try:
        import pypdfium2 as pdfium  # type: ignore
    except Exception as exc:
        raise CartonMarkDocumentConfigurationError(
            "PDF 没有可读取文字层，服务器未配置 PDF OCR 渲染组件"
        ) from exc

    items: list[CartonMarkDocumentTextItem] = []
    failed_pages: list[int] = []
    engines: set[str] = set()
    try:
        document = pdfium.PdfDocument(content)
        for page_index in range(page_count):
            rendered = document[page_index].render(scale=2).to_pil().convert("RGB")
            text, engine = _ocr_document_page(rendered)
            if not text.strip():
                failed_pages.append(page_index + 1)
                continue
            engines.add(engine)
            _append_pdf_lines(items, text, page_index + 1)
    except CartonMarkDocumentConfigurationError:
        raise
    except Exception as exc:
        message = f"PDF 没有可读取文字层，OCR 失败：{exc}"
        return DocumentExtraction(
            items=[],
            status=CartonMarkExtractionStatus(
                source="print_pdf",
                ok=False,
                engine="pypdfium2+ocr",
                message=message,
                raw_text="",
            ),
            reviews=[("打印 PDF", message)],
        )

    if not items:
        message = "PDF 没有可读取文字层，OCR 也未识别到文字。"
        return DocumentExtraction(
            items=[],
            status=CartonMarkExtractionStatus(
                source="print_pdf",
                ok=False,
                engine="pypdfium2+ocr",
                message=message,
                raw_text="",
            ),
            reviews=[("打印 PDF", message)],
        )
    message = "打印 PDF 没有文字层，已使用 OCR；OCR 结果必须人工复核。"
    if failed_pages:
        message += f" 另有 {len(failed_pages)} 页未识别到文字。"
    return DocumentExtraction(
        items=items,
        status=CartonMarkExtractionStatus(
            source="print_pdf",
            ok=not failed_pages,
            engine="+".join(sorted(engines)) or "pypdfium2+ocr",
            message=message,
            raw_text=clip_text("\n".join(item.text for item in items)),
        ),
        reviews=[("打印 PDF", message)],
    )


def _ocr_document_page(image) -> tuple[str, str]:
    rapidocr_engine = get_rapidocr_engine()
    if rapidocr_engine is not None:
        text = rapidocr_image_to_text(rapidocr_engine, resize_for_ocr(image))
        if text.strip():
            return text, "rapidocr-pp-ocrv6"
    try:
        import pytesseract  # type: ignore
    except Exception as exc:
        if rapidocr_engine is not None:
            return "", "rapidocr-pp-ocrv6"
        raise CartonMarkDocumentConfigurationError(
            "服务器未配置 RapidOCR 或 Tesseract OCR 组件"
        ) from exc
    tesseract_cmd, tesseract_lang = configure_tesseract(pytesseract)
    if not tesseract_cmd:
        if rapidocr_engine is not None:
            return "", "rapidocr-pp-ocrv6"
        raise CartonMarkDocumentConfigurationError(missing_tesseract_message())
    text = tesseract_image_to_string(
        pytesseract,
        resize_for_ocr(image),
        lang=tesseract_lang,
        config="--oem 3 --psm 6 -c preserve_interword_spaces=1",
        timeout=20,
    )
    return text, "pytesseract"
