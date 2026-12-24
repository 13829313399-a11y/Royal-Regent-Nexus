"""Extract machine-readable text and rows from shipping attachments."""
import io
import threading
from bisect import bisect_right
from dataclasses import dataclass

import openpyxl
import pdfplumber

from .booking_profiles import booking_layout_pages, booking_profile, is_vendor_booking

# 扫描件整份几乎提取不到字符时，不能当作"空内容"处理，必须提示人工录入。
SCANNED_TEXT_THRESHOLD = 40
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp'}
MAX_IMAGE_PIXELS = 10_000_000


@dataclass
class DocumentText:
    text: str
    pages: int
    scanned: bool
    layout: str = ''


@dataclass
class ImageText:
    text: str
    rows: list[list[str]]


def read_pdf_text(data: bytes) -> DocumentText:
    """Extract text fast with pypdf, falling back to pdfplumber for layout-heavy PDFs."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        fast_texts = [((page.extract_text() or '') if hasattr(page, 'extract_text') else '').strip() for page in reader.pages]
        fast_text = '\n'.join(item for item in fast_texts if item).strip()
        lines = [line.strip() for line in fast_text.splitlines() if line.strip()]
        short_ratio = (sum(1 for line in lines if len(line) <= 2) / len(lines)) if lines else 1
        if len(fast_text) >= SCANNED_TEXT_THRESHOLD and short_ratio < 0.15 and not is_vendor_booking(fast_text):
            # These forms store labels and values in separate PDF text runs.
            # Keep the original stream for IDs and use rendered rows for the affected fields.
            layout = ''
            if count := booking_layout_pages(fast_text):
                try:
                    with pdfplumber.open(io.BytesIO(data), pages=list(range(1, count + 1))) as pdf:
                        layout = '\n'.join(page.extract_text() or '' for page in pdf.pages)
                except Exception:  # noqa: BLE001 - a missing layout must not lose the original text
                    pass
            return DocumentText(text=fast_text, pages=len(fast_texts), scanned=False, layout=layout)
    except Exception:  # noqa: BLE001 - fall back to the layout-aware extractor
        pass
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        texts = [(page.extract_text() or '').strip() for page in pdf.pages]
        if is_vendor_booking('\n'.join(texts)):
            layout = '\n'.join(page.extract_text(layout=True, x_density=4) or '' for page in pdf.pages)
            return DocumentText(text='\n'.join(texts), pages=len(texts), scanned=False, layout=layout)
    text = '\n'.join(item for item in texts if item).strip()
    return DocumentText(text=text, pages=len(texts), scanned=bool(texts) and len(text) < SCANNED_TEXT_THRESHOLD,
                        layout='\n'.join(texts[:booking_layout_pages(text)]))


_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()


class ShippingImageReadError(ValueError):
    pass


def _ocr(image):
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE(image)


def _ocr_lines(result) -> list[str]:
    texts = getattr(result, 'txts', None) or []
    indices = [i for i, text in enumerate(texts) if text and str(text).strip()]
    lines = [str(texts[i]).strip() for i in indices]
    boxes = getattr(result, 'boxes', None)
    if boxes is not None and len(boxes) == len(texts) and booking_profile('\n'.join(lines)) == 'Hapag-Lloyd':
        return _hapag_ocr_columns(lines, [boxes[i] for i in indices])
    return lines


def _hapag_ocr_columns(lines: list[str], boxes) -> list[str]:
    """Read the short vertical fields before moving on to the next column."""
    # OCR otherwise interleaves the contact's reference with the contract,
    # and the two port names with the vessel and voyage. Keep the remaining
    # rows (notably the horizontal deadline table) in their original order.
    identifiers = {'bookingnumber', 'quotation/contractno'}
    counts = {'vessel': 3, 'exportterminaldelivery': 1}
    ordered = []
    moved = set()
    for i, line in enumerate(lines):
        if i in moved:
            continue
        ordered.append(line)
        key = ''.join(line.casefold().split()).rstrip('.:：')
        count = 1 if key in identifiers else counts.get(key)
        if not count:
            continue
        left, top = boxes[i][0]
        height = max(point[1] for point in boxes[i]) - top
        # Scale the tolerance to the print size, independent of scan DPI.
        for j in range(i + 1, len(lines)):
            x, y = boxes[j][0]
            if y - top > 3 * height:
                break
            if j in moved or y <= top or abs(x - left) > height:
                continue
            if key in identifiers and not any(ch.isdigit() for ch in lines[j]):
                break
            ordered.append(lines[j])
            moved.add(j)
            top = y
            count -= 1
            if not count:
                break
        if key in identifiers and count:
            # Block the text parser's next-line fallback into the adjacent column.
            ordered[-1] += ' -'
    return ordered


def _ruling_centers(counts, minimum: float) -> list[int]:
    import numpy as np

    positions = np.flatnonzero(counts >= minimum)
    if not positions.size:
        return []
    groups = np.split(positions, np.flatnonzero(np.diff(positions) > 1) + 1)
    return [int((group[0] + group[-1]) // 2) for group in groups]


def _read_grid(image, result) -> list[list[str]]:
    boxes = getattr(result, 'boxes', None)
    texts = getattr(result, 'txts', None) or ()
    if boxes is None or not any('cfsso' in ''.join(text.lower().replace('/', '').split()) for text in texts):
        return []

    import cv2
    import numpy as np

    grayscale = np.asarray(image.convert('L'))
    _, ink = cv2.threshold(grayscale, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(16, image.width // 4)), dtype=np.uint8))
    coverage = np.count_nonzero(horizontal, axis=1)
    y_lines = _ruling_centers(coverage, max(image.width * 0.35, coverage.max() * 0.85))
    if not 3 <= len(y_lines) <= 257:
        return []

    table = ink[y_lines[0]:y_lines[-1] + 1, :]
    vertical = cv2.morphologyEx(table, cv2.MORPH_OPEN, np.ones((max(10, len(table) // 3), 1), dtype=np.uint8))
    x_lines = _ruling_centers(np.count_nonzero(vertical, axis=0), len(table) * 0.85)
    if not 7 <= len(x_lines) <= 33:
        return []

    cells: dict[tuple[int, int], list[tuple[float, str]]] = {}
    for box, text in zip(boxes, texts):
        x, y = np.asarray(box).mean(axis=0)
        column = bisect_right(x_lines, x) - 1
        row = bisect_right(y_lines, y) - 1
        if text.strip() and 0 <= column < len(x_lines) - 1 and 0 <= row < len(y_lines) - 1:
            cells.setdefault((row, column), []).append((x, text.strip()))
    return [
        [' '.join(text for _, text in sorted(cells.get((row, col), []))) for col in range(len(x_lines) - 1)]
        for row in range(len(y_lines) - 1)
    ]


def read_image_ocr_text(data: bytes) -> ImageText:
    from PIL import Image, ImageOps

    with _OCR_LOCK:
        try:
            with Image.open(io.BytesIO(data), formats=('PNG', 'JPEG', 'WEBP')) as source:
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise ShippingImageReadError('图片超过 1000 万像素，请裁剪后重试')
                if getattr(source, 'n_frames', 1) != 1:
                    raise ShippingImageReadError('请将需要识别的页面保存为静态图片')
                image = ImageOps.exif_transpose(source).convert('RGBA')
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise ShippingImageReadError('图片超过 1000 万像素，请裁剪后重试') from error
        except OSError as error:
            raise ShippingImageReadError('无法读取图片，请使用有效的 PNG、JPG 或 WebP') from error
        background = Image.new('RGB', image.size, 'white')
        background.paste(image, mask=image.getchannel('A'))
        result = _ocr(background)
        return ImageText('\n'.join(_ocr_lines(result)), _read_grid(background, result))


def read_pdf_ocr_text(data: bytes, resolution: int = 180, max_pages: int = 3) -> DocumentText:
    """OCR a scanned PDF page-by-page with RapidOCR (offline ONNX models)."""
    lines: list[str] = []
    with _OCR_LOCK:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = len(pdf.pages)
            for page in pdf.pages[:max_pages]:
                image = page.to_image(resolution=resolution).original
                lines.extend(_ocr_lines(_ocr(image)))
    return DocumentText(text='\n'.join(lines).strip(), pages=pages, scanned=False)


def read_pdf_tables(data: bytes) -> list[list[list]]:
    tables: list[list[list]] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables.extend(page.extract_tables() or [])
    return tables


def read_xlsx_rows(data: bytes) -> list[list]:
    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    try:
        sheet = workbook.worksheets[0]
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


def read_xls_rows(data: bytes) -> list[list]:
    import xlrd

    workbook = xlrd.open_workbook(file_contents=data)
    sheet = workbook.sheet_by_index(0)
    return [[sheet.cell_value(row, col) for col in range(sheet.ncols)] for row in range(sheet.nrows)]


def read_docx_text(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append(' | '.join(cell.text.strip() for cell in row.cells))
    return '\n'.join(line for line in lines if line).strip()
