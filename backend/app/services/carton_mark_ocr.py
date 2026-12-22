"""Extract and normalize OCR evidence from carton photos."""
from __future__ import annotations

import re
from io import BytesIO
from app.schemas.carton_mark import CartonMarkExtractionStatus
from app.services.carton_mark_fields import (
    clean_field_value,
    extract_carton_certification_values,
    extract_country_of_origin_value,
    extract_fields,
    is_plausible_field_value,
    line_looks_like_alias,
    normalize_alias_key,
    normalize_compare_value,
    normalize_identifier_value,
    normalize_ocr_lines,
)
from app.services.carton_mark_geometry import dedupe_boxes, expand_box, find_connected_boxes
from app.services.carton_mark_ocr_config import (
    configure_tesseract,
    get_rapidocr_engine,
    missing_tesseract_message,
)
from app.services.carton_mark_types import FIELD_DEFINITIONS, FieldDefinition, OcrWord, clip_text


def extract_image_text(image_bytes: bytes, *, source: str) -> tuple[str, CartonMarkExtractionStatus]:
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps  # type: ignore
    except Exception:
        return "", CartonMarkExtractionStatus(
            source=source,
            ok=False,
            engine="unconfigured",
            message="图片 OCR 引擎未配置。请在后端安装 Pillow 及 RapidOCR 或 Tesseract。",
            raw_text="",
        )

    try:
        image = ImageOps.exif_transpose(Image.open(BytesIO(image_bytes))).convert("RGB")
        variants = build_photo_ocr_variants(image, ImageEnhance, ImageFilter, ImageOps)
        rapidocr_texts = []
        spatial_evidence_lines: list[str] = []
        rapidocr_engine = get_rapidocr_engine()

        if rapidocr_engine is not None:
            # PP-OCR can detect text lines on perspective/low-contrast carton
            # labels.  Test the whole label plus the most relevant crops before
            # falling back to the older character-level Tesseract path.
            for variant_index, variant in enumerate(variants[:8]):
                try:
                    rapidocr_result = rapidocr_engine(variant)
                except Exception:
                    rapidocr_result = None
                text = rapidocr_result_to_text(rapidocr_result)
                if text.strip():
                    rapidocr_texts.append(text)
                if variant_index == 0 and rapidocr_result is not None:
                    spatial_evidence_lines = rapidocr_photo_panel_evidence_lines(
                        rapidocr_result
                    )
                    rapidocr_texts.extend(extract_certification_stamp_ocr_texts(
                        rapidocr_engine,
                        variant,
                        rapidocr_result,
                        ImageEnhance,
                        ImageFilter,
                        ImageOps,
                    ))
                candidate_text = merge_ocr_text_outputs([
                    *rapidocr_texts,
                    "\n".join(spatial_evidence_lines),
                ])
                if len(extract_fields(candidate_text, source=source)) >= 3:
                    break

        rapidocr_text = merge_ocr_text_outputs([
            *rapidocr_texts,
            "\n".join(spatial_evidence_lines),
        ])
        if rapidocr_text and len(extract_fields(rapidocr_text, source=source)) >= 3:
            return rapidocr_text, CartonMarkExtractionStatus(
                source=source,
                ok=True,
                engine="rapidocr-pp-ocrv6",
                message="",
                raw_text=clip_text(rapidocr_text),
            )

        try:
            import pytesseract  # type: ignore
        except Exception:
            if rapidocr_text:
                return rapidocr_text, CartonMarkExtractionStatus(
                    source=source,
                    ok=True,
                    engine="rapidocr-pp-ocrv6",
                    message="RapidOCR 已识别到部分文字；请根据核验结果复核未提取字段。",
                    raw_text=clip_text(rapidocr_text),
                )
            raise RuntimeError("RapidOCR 与 pytesseract 均不可用")

        tesseract_cmd, tesseract_lang = configure_tesseract(pytesseract)
        if not tesseract_cmd:
            if rapidocr_text:
                return rapidocr_text, CartonMarkExtractionStatus(
                    source=source,
                    ok=True,
                    engine="rapidocr-pp-ocrv6",
                    message="RapidOCR 已识别到部分文字；请根据核验结果复核未提取字段。",
                    raw_text=clip_text(rapidocr_text),
                )
            return "", CartonMarkExtractionStatus(
                source=source,
                ok=False,
                engine="rapidocr+pytesseract",
                message=missing_tesseract_message(),
                raw_text="",
            )

        texts = list(rapidocr_texts)
        primary_configs = (
            "--oem 3 --psm 6 -c preserve_interword_spaces=1",
            "--oem 3 --psm 4 -c preserve_interword_spaces=1",
            "--oem 3 --psm 11",
        )
        crop_configs = (
            "--oem 3 --psm 6 -c preserve_interword_spaces=1",
            "--oem 3 --psm 11",
        )
        for index, variant in enumerate(variants):
            configs = primary_configs if index < 3 else crop_configs
            for config in configs:
                text = tesseract_image_to_string(
                    pytesseract,
                    variant,
                    lang=tesseract_lang,
                    config=config,
                    timeout=10,
                )
                if text.strip():
                    texts.append(text)
            if index < 8:
                table_text = tesseract_image_to_table_text(
                    pytesseract,
                    variant,
                    lang=tesseract_lang,
                    config="--oem 3 --psm 6 -c preserve_interword_spaces=1",
                    timeout=10,
                )
                if table_text.strip():
                    texts.append(table_text)

        text = merge_ocr_text_outputs(texts)
        return text, CartonMarkExtractionStatus(
            source=source,
            ok=bool(text.strip()),
            engine="rapidocr-pp-ocrv6+pytesseract-fallback" if rapidocr_engine is not None else "pytesseract-multi-pass",
            message="" if text.strip() else "图片 OCR 已尝试 PP-OCR、整图、箱唛候选区域裁剪和轻微旋转，仍未识别到文字；请镜头正对单块箱唛、让标签占画面约 70%，避开反光后重拍，或先框选箱唛区域再核对。",
            raw_text=clip_text(text),
        )
    except Exception as exc:
        return "", CartonMarkExtractionStatus(
            source=source,
            ok=False,
            engine="rapidocr+pytesseract",
            message=f"图片 OCR 失败：{exc}",
            raw_text="",
        )


def rapidocr_image_to_text(engine, image) -> str:
    try:
        return rapidocr_result_to_text(engine(image))
    except Exception:
        return ""


def rapidocr_result_to_text(result) -> str:
    if result is None:
        return ""

    try:
        texts = tuple(str(value or "").strip() for value in getattr(result, "txts", ()) or ())
    except Exception:
        return ""

    raw_lines = [text for text in texts if text]
    boxes = getattr(result, "boxes", None)
    scores = getattr(result, "scores", None)
    words: list[OcrWord] = []

    if boxes is not None:
        for index, text in enumerate(texts):
            if not text:
                continue
            try:
                points = boxes[index]
                xs = [float(point[0]) for point in points]
                ys = [float(point[1]) for point in points]
                score = float(scores[index]) if scores is not None else 0.8
            except (IndexError, TypeError, ValueError):
                continue
            if not xs or not ys:
                continue
            left = int(min(xs))
            top = int(min(ys))
            words.append(OcrWord(
                text=text,
                left=left,
                top=top,
                right=max(left + 1, int(max(xs))),
                bottom=max(top + 1, int(max(ys))),
                confidence=score * 100,
            ))

    table_text = build_ocr_word_table_text(words)
    lines = []
    if table_text.strip():
        lines.append(table_text)
    lines.extend(raw_lines)
    return merge_ocr_text_outputs(lines)


def rapidocr_photo_panel_evidence_lines(result) -> list[str]:
    """Preserve first-pass spatial evidence before OCR variants are merged.

    Re-running crops and rotations is useful for text recovery but duplicates
    lines, so plain-text occurrence counts cannot prove that two carton faces
    were photographed.  The primary detector has stable boxes: repeated strong
    identifiers establish the number of visible mark panels, while an origin
    phrase is counted only at its own detected box.
    """

    try:
        texts = tuple(str(value or "").strip() for value in getattr(result, "txts", ()) or ())
        raw_boxes = getattr(result, "boxes", None)
        boxes = tuple(raw_boxes) if raw_boxes is not None else ()
    except Exception:
        return []
    if not texts or not boxes:
        return []

    anchors: dict[tuple[str, str], list[tuple[float, float]]] = {}
    origins: list[tuple[str, float, float]] = []
    for index, detected_text in enumerate(texts):
        try:
            points = boxes[index]
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
        except (IndexError, TypeError, ValueError):
            continue
        if not xs or not ys:
            continue
        center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        origin = extract_country_of_origin_value(detected_text)
        if origin:
            origins.append((origin, *center))

        for field in extract_fields(detected_text, source="photo_panel_evidence"):
            if field.key not in {"item", "sku", "barcode"}:
                continue
            value = normalize_identifier_value(field.value, numeric_bias=True)
            if len(value) < 3 or not any(character.isdigit() for character in value):
                continue
            anchors.setdefault((field.key, value), []).append(center)

    panel_count = max((len(centers) for centers in anchors.values()), default=0)
    lines: list[str] = []
    if panel_count:
        lines.append(f"[PHOTO_PANEL_COUNT:{panel_count}]")
    for index, (origin, _x, _y) in enumerate(origins, start=1):
        lines.append(f"[PHOTO_COUNTRY_PANEL:{index}:{origin}]")
    return lines


def extract_certification_stamp_ocr_texts(
    engine,
    image,
    result,
    image_enhance,
    image_filter,
    image_ops,
) -> list[str]:
    """Enlarge a certification stamp located by its isolated CHINA footer."""
    try:
        texts = tuple(str(value or "").strip() for value in getattr(result, "txts", ()) or ())
        raw_boxes = getattr(result, "boxes", None)
        boxes = tuple(raw_boxes) if raw_boxes is not None else ()
    except Exception:
        return []
    if not texts or not boxes:
        return []

    detections: list[tuple[str, float, float, float, float]] = []
    for index, detected_text in enumerate(texts):
        try:
            points = boxes[index]
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
        except (IndexError, TypeError, ValueError):
            continue
        if xs and ys:
            detections.append((detected_text, min(xs), min(ys), max(xs), max(ys)))

    stamp_texts: list[str] = []
    radius = max(120, int(min(image.width, image.height) * 0.16))
    for detected_text, left, top, right, bottom in detections:
        if normalize_alias_key(detected_text) != "CHINA":
            continue
        center_x = (left + right) / 2
        center_y = (top + bottom) / 2
        nearby_numbers = 0
        for candidate_text, candidate_left, candidate_top, candidate_right, candidate_bottom in detections:
            candidate_x = (candidate_left + candidate_right) / 2
            candidate_y = (candidate_top + candidate_bottom) / 2
            if abs(candidate_x - center_x) > radius * 1.4 or abs(candidate_y - center_y) > radius * 2.2:
                continue
            nearby_numbers += len(re.findall(r"(?<!\d)\d{2,3}(?!\d)", candidate_text))
        if nearby_numbers < 3:
            continue

        crop_box = (
            max(0, int(center_x - radius)),
            max(0, int(center_y - radius * 1.25)),
            min(image.width, int(center_x + radius)),
            min(image.height, int(center_y + radius * 0.35)),
        )
        crop = image.crop(crop_box)
        if (bottom - top) > (right - left) * 1.25:
            crop = crop.rotate(270, expand=True, fillcolor="white")

        variants: list = []
        add_photo_region_variants(
            crop,
            variants,
            set(),
            image_enhance,
            image_filter,
            image_ops,
        )
        for variant in variants[:2]:
            text = rapidocr_image_to_text(engine, variant)
            if extract_carton_certification_values(text):
                stamp_texts.append(text)
        if stamp_texts:
            break
    return stamp_texts


def tesseract_image_to_string(pytesseract_module, image, *, lang: str, config: str, timeout: int) -> str:
    try:
        return pytesseract_module.image_to_string(image, lang=lang, config=config, timeout=timeout)
    except TypeError:
        return pytesseract_module.image_to_string(image, lang=lang, config=config)
    except RuntimeError:
        return ""


def tesseract_image_to_table_text(pytesseract_module, image, *, lang: str, config: str, timeout: int) -> str:
    try:
        from pytesseract import Output  # type: ignore
    except Exception:
        return ""

    try:
        data = pytesseract_module.image_to_data(
            image,
            lang=lang,
            config=config,
            output_type=Output.DICT,
            timeout=timeout,
        )
    except TypeError:
        data = pytesseract_module.image_to_data(
            image,
            lang=lang,
            config=config,
            output_type=Output.DICT,
        )
    except RuntimeError:
        return ""

    return build_ocr_word_table_text(collect_ocr_words(data))


def collect_ocr_words(data: dict) -> list[OcrWord]:
    words: list[OcrWord] = []
    texts = data.get("text", [])
    for index, raw_text in enumerate(texts):
        text = str(raw_text or "").strip()
        if not re.search(r"[A-Z0-9一-龥]", text, re.IGNORECASE):
            continue

        try:
            confidence = float(data.get("conf", [])[index])
        except Exception:
            confidence = 0
        if confidence < 8 and len(normalize_compare_value(text)) < 3:
            continue

        try:
            left = int(float(data.get("left", [])[index]))
            top = int(float(data.get("top", [])[index]))
            width = int(float(data.get("width", [])[index]))
            height = int(float(data.get("height", [])[index]))
        except Exception:
            continue
        if width <= 0 or height <= 0:
            continue

        words.append(OcrWord(
            text=text,
            left=left,
            top=top,
            right=left + width,
            bottom=top + height,
            confidence=confidence,
        ))

    return words


def build_ocr_word_table_text(words: list[OcrWord]) -> str:
    if not words:
        return ""

    rows = group_ocr_words_into_rows(words)
    lines = []
    lines.extend(words_to_spaced_line(row) for row in rows)
    lines.extend(build_label_value_lines_from_rows(rows))
    return merge_ocr_text_outputs(lines)


def group_ocr_words_into_rows(words: list[OcrWord]) -> list[list[OcrWord]]:
    sorted_words = sorted(words, key=lambda word: (word.top + word.bottom, word.left))
    median_height = median_number([word.bottom - word.top for word in sorted_words]) or 12
    row_threshold = max(10, int(median_height * 0.75))
    rows: list[list[OcrWord]] = []

    for word in sorted_words:
        center_y = (word.top + word.bottom) // 2
        best_row = None
        best_distance = row_threshold + 1
        for row in rows:
            row_center = sum((item.top + item.bottom) // 2 for item in row) // len(row)
            distance = abs(center_y - row_center)
            if distance <= row_threshold and distance < best_distance:
                best_row = row
                best_distance = distance

        if best_row is None:
            rows.append([word])
        else:
            best_row.append(word)

    return [sorted(row, key=lambda word: word.left) for row in rows]


def words_to_spaced_line(words: list[OcrWord]) -> str:
    if not words:
        return ""

    sorted_words = sorted(words, key=lambda word: word.left)
    widths = [word.right - word.left for word in sorted_words]
    median_width = median_number(widths) or 16
    parts = [sorted_words[0].text]
    previous = sorted_words[0]

    for word in sorted_words[1:]:
        gap = word.left - previous.right
        parts.append(" | " if gap > median_width * 1.8 else " ")
        parts.append(word.text)
        previous = word

    return "".join(parts)


def build_label_value_lines_from_rows(rows: list[list[OcrWord]]) -> list[str]:
    lines: list[str] = []
    for row in rows:
        if len(row) < 2:
            continue

        row_line = words_to_spaced_line(row)
        for definition in FIELD_DEFINITIONS:
            alias_match = find_alias_word_span(row, definition)
            if alias_match is None:
                continue

            alias_text, alias_right = alias_match
            value_words = [
                word
                for word in row
                if word.left >= alias_right - 2 and not word_looks_like_any_alias(word.text)
            ]
            value_text = clean_field_value(" ".join(word.text for word in value_words))
            if is_plausible_field_value(value_text, definition):
                lines.append(f"{alias_text} {value_text}")
            elif line_looks_like_alias(row_line, alias_text):
                lines.append(row_line)

    return lines


def find_alias_word_span(row: list[OcrWord], definition: FieldDefinition) -> tuple[str, int] | None:
    normalized_words = [normalize_compare_value(word.text) for word in row]
    for alias in sorted(definition.aliases, key=lambda value: len(normalize_compare_value(value)), reverse=True):
        alias_key = normalize_compare_value(alias)
        if not alias_key:
            continue

        for start in range(len(row)):
            combined = ""
            for end in range(start, min(len(row), start + 6)):
                combined += normalized_words[end]
                if combined == alias_key:
                    return alias, row[end].right
                if len(combined) > len(alias_key) + 4:
                    break

    return None


def word_looks_like_any_alias(text: str) -> bool:
    normalized = normalize_compare_value(text)
    if not normalized:
        return False
    return any(
        normalized == normalize_compare_value(alias)
        for definition in FIELD_DEFINITIONS
        for alias in definition.aliases
    )


def median_number(values: list[int]) -> float:
    if not values:
        return 0

    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])

    return (ordered[middle - 1] + ordered[middle]) / 2


def build_photo_ocr_variants(image, image_enhance, image_filter, image_ops) -> list:
    base = resize_for_ocr(image.convert("RGB"))
    variants = []
    seen_sizes: set[tuple[int, int, int]] = set()

    def add_variant(variant) -> None:
        key = (variant.width, variant.height, len(variants))
        if variant.width < 120 or variant.height < 80:
            return
        if key in seen_sizes:
            return
        seen_sizes.add(key)
        variants.append(variant)

    gray = image_ops.grayscale(base)
    contrast = image_ops.autocontrast(gray)
    enhanced = image_enhance.Contrast(contrast).enhance(1.8)
    sharpened = image_enhance.Sharpness(enhanced).enhance(2.0)
    denoised = sharpened.filter(image_filter.MedianFilter(size=3))
    threshold = estimate_binary_threshold(denoised)
    binary = denoised.point(lambda pixel: 255 if pixel > threshold else 0)

    add_variant(base)
    add_variant(denoised)
    add_variant(binary)

    content_crop = crop_to_dark_content(base)
    if content_crop is not None:
        add_photo_region_variants(content_crop, variants, seen_sizes, image_enhance, image_filter, image_ops)

    for box in locate_photo_mark_boxes(base, image_filter, image_ops)[:4]:
        region = base.crop(box)
        add_photo_region_variants(region, variants, seen_sizes, image_enhance, image_filter, image_ops)

    rotated = [
        base.rotate(angle, expand=True, fillcolor=(255, 255, 255))
        for angle in (-2, 2)
    ]
    for rotated_base in rotated:
        rotated_crop = crop_to_dark_content(rotated_base)
        if rotated_crop is not None:
            add_photo_region_variants(rotated_crop, variants, seen_sizes, image_enhance, image_filter, image_ops)

    return variants[:12]


def add_photo_region_variants(region, variants: list, seen_sizes: set[tuple[int, int, int]], image_enhance, image_filter, image_ops) -> None:
    def add_variant(variant) -> None:
        key = (variant.width, variant.height, len(variants))
        if variant.width < 120 or variant.height < 80:
            return
        if key in seen_sizes:
            return
        seen_sizes.add(key)
        variants.append(variant)

    region = resize_for_ocr(region.convert("RGB"))
    crop_gray = image_ops.grayscale(region)
    crop_contrast = image_ops.autocontrast(crop_gray)
    crop_enhanced = image_enhance.Contrast(crop_contrast).enhance(2.2)
    crop_sharp = image_enhance.Sharpness(crop_enhanced).enhance(2.4)
    crop_denoised = crop_sharp.filter(image_filter.MedianFilter(size=3))
    crop_threshold = estimate_binary_threshold(crop_denoised)
    crop_binary = crop_denoised.point(lambda pixel: 255 if pixel > crop_threshold else 0)

    add_variant(region)
    add_variant(crop_denoised)
    add_variant(crop_binary)


def locate_photo_mark_boxes(image, image_filter, image_ops) -> list[tuple[int, int, int, int]]:
    width, height = image.size
    if width <= 0 or height <= 0:
        return []

    max_analysis_width = 1200
    scale = min(1.0, max_analysis_width / max(width, 1))
    analysis_image = image.resize((int(width * scale), int(height * scale))) if scale < 1 else image
    gray = image_ops.autocontrast(image_ops.grayscale(analysis_image))

    masks = []
    edge_mask = gray.filter(image_filter.FIND_EDGES)
    edge_threshold = estimate_highlight_threshold(edge_mask)
    masks.append(edge_mask.point(lambda pixel: 255 if pixel > edge_threshold else 0))

    dark_threshold = estimate_binary_threshold(gray)
    masks.append(gray.point(lambda pixel: 255 if pixel < dark_threshold else 0))

    candidate_boxes = []
    for mask in masks:
        grouped = mask.filter(image_filter.MaxFilter(31)).filter(image_filter.MinFilter(7))
        candidate_boxes.extend(find_connected_boxes(
            grouped,
            min_width_ratio=0.08,
            min_height_ratio=0.08,
            min_area_ratio=0.008,
            max_area_ratio=0.72,
        ))

    boxes = []
    for box in filter_plausible_photo_mark_boxes(candidate_boxes, analysis_image.width, analysis_image.height):
        boxes.append(expand_box(
            (
                int(box[0] / scale),
                int(box[1] / scale),
                int(box[2] / scale),
                int(box[3] / scale),
            ),
            width,
            height,
            padding=max(30, int(min(width, height) * 0.025)),
        ))

    return dedupe_boxes(sorted(
        boxes,
        key=lambda box: (box[2] - box[0]) * (box[3] - box[1]),
        reverse=True,
    ))


def estimate_highlight_threshold(gray_image) -> int:
    histogram = gray_image.histogram()
    total = sum(histogram)
    if not total:
        return 28

    weighted_sum = sum(index * count for index, count in enumerate(histogram))
    mean = weighted_sum / total
    return max(18, min(55, int(mean * 1.35)))


def filter_plausible_photo_mark_boxes(
    boxes: list[tuple[int, int, int, int]],
    image_width: int,
    image_height: int,
) -> list[tuple[int, int, int, int]]:
    filtered = []

    for box in boxes:
        width = box[2] - box[0]
        height = box[3] - box[1]
        if width <= 0 or height <= 0:
            continue

        area_ratio = (width * height) / max(image_width * image_height, 1)
        aspect_ratio = width / max(height, 1)
        if area_ratio < 0.02 or area_ratio > 0.78:
            continue
        if aspect_ratio < 0.35 or aspect_ratio > 4.8:
            continue
        if width < image_width * 0.12 or height < image_height * 0.10:
            continue

        filtered.append(box)

    return filtered


def resize_for_ocr(image):
    width, height = image.size
    if width <= 0 or height <= 0:
        return image

    target_width = width
    if width < 1800:
        target_width = 1800
    elif width > 2800:
        target_width = 2800

    if target_width == width:
        return image

    target_height = max(1, int(height * target_width / width))
    return image.resize((target_width, target_height))


def estimate_binary_threshold(gray_image) -> int:
    histogram = gray_image.histogram()
    total = sum(histogram)
    if not total:
        return 170

    weighted_sum = sum(index * count for index, count in enumerate(histogram))
    background_mean = weighted_sum / total
    return max(120, min(205, int(background_mean * 0.82)))


def crop_to_dark_content(image):
    width, height = image.size
    if width <= 0 or height <= 0:
        return None

    analysis = image.convert("L")
    threshold = estimate_binary_threshold(analysis)
    mask = analysis.point(lambda pixel: 255 if pixel < threshold else 0)
    box = mask.getbbox()
    if not box:
        return None

    left, top, right, bottom = expand_box(box, width, height, padding=max(24, int(min(width, height) * 0.03)))
    crop_width = right - left
    crop_height = bottom - top
    if crop_width < width * 0.25 or crop_height < height * 0.18:
        return None
    if crop_width > width * 0.96 and crop_height > height * 0.96:
        return None

    return image.crop((left, top, right, bottom))


def merge_ocr_text_outputs(texts: list[str]) -> str:
    seen = set()
    lines = []
    for text in texts:
        for line in normalize_ocr_lines(text):
            key = normalize_compare_value(line)
            if not key or key in seen:
                continue
            seen.add(key)
            lines.append(line)

    return "\n".join(lines)
