"""Shared carton-mark extraction types, aliases and limits."""
from __future__ import annotations

import re
import string
from dataclasses import dataclass
from pathlib import Path
from app.schemas.carton_mark import CartonMarkDocumentTextItem, CartonMarkExtractionStatus


@dataclass(frozen=True)
class FieldDefinition:
    key: str
    label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class PdfMarkRegion:
    kind: str
    text: str
    box: tuple[int, int, int, int]
    # Zero-based PDF page number.  Keep this separate from ``box`` so page
    # selection never has to infer a page from synthetic coordinate offsets.
    page_index: int = 0


@dataclass(frozen=True)
class PdfTextSpan:
    text: str
    x: float
    y: float
    is_graphic_text: bool = False


@dataclass(frozen=True)
class PdfGraphicRegion:
    left: float
    bottom: float
    right: float
    top: float


@dataclass
class _PdfVectorDocumentLine:
    text: str
    x: float
    y: float
    order: int
    field_key: str
    label_only: bool
    starts_field_label: bool
    is_graphic_text: bool = False


@dataclass(frozen=True)
class OcrWord:
    text: str
    left: int
    top: int
    right: int
    bottom: int
    confidence: float


@dataclass(frozen=True)
class DocumentExtraction:
    items: list[CartonMarkDocumentTextItem]
    status: CartonMarkExtractionStatus
    reviews: list[tuple[str, str]]


@dataclass(frozen=True)
class DocumentCharacter:
    value: str
    item_index: int
    original_index: int
    break_before: bool


FIELD_DEFINITIONS = [
    FieldDefinition("customer_name", "客名", ("CUSTOMER", "CLIENT", "CLIENTE", "NOMBRE", "CUSTOMER NAME")),
    FieldDefinition("po", "PO", (
        "PO", "P.O.", "P/O", "PO NO", "PO NO.", "P.O. NO", "P.O.NO", "PO NUMBER", "ORDER NO",
        "ORDER NO.", "ORDER NUMBER", "NUMERO DE PEDIDO", "NÚMERO DE PEDIDO", "PEDIDO",
    )),
    FieldDefinition("pi_no", "PI No", (
        "PI NO", "PI NO.", "P.I. NO", "P.I. NO.", "PINO", "PINO.",
        "PROFORMA INVOICE", "PROFORMA INVOICE NO", "INVOICE NO", "INVOICE NO.",
    )),
    FieldDefinition("item", "ITEM", (
        "ITEM", "ITEM NO", "ITEM NO.", "ITEM NUMBER", "ITEM#", "STYLE", "STYLE NO", "STYLE NO.",
        "MODEL", "MODELO", "ART NO", "ART NO.", "ARTICLE", "ARTICLE NO", "ARTICLE NO.",
        "ARTICLE NUMBER", "REF", "REFERENCE",
    )),
    FieldDefinition("description", "描述", ("DESCRIPTION", "DESCRIPCION", "DESCRIPCIÓN")),
    FieldDefinition("sku", "SKU", ("SKU", "S.K.U.", "SKU NO", "SKU NO.")),
    FieldDefinition("color", "颜色", ("COLOR", "COLOUR", "COL")),
    FieldDefinition("quantity", "数量", (
        "QTY", "QUANTITY", "CANTIDAD", "PCS", "PZAS", "CTN QTY", "QTY/CTN", "QTY PER CTN",
        "QTY PER CARTON", "PCS/CTN", "PIEZAS POR BULTO",
        "NUMBER OF PIECES", "NUMBEROFPIECES",
    )),
    FieldDefinition("carton_no", "箱号", (
        "CARTON NO", "CARTON NO.", "CARTON NUMBER", "CTN NO", "CTN NO.", "CTN#", "C/NO",
        "BULTO", "BULTOS", "BULTO NO",
        "BULTO NO.", "NO DE BULTO", "NO. DE BULTO", "NRO BULTO", "NRO. BULTO",
    )),
    FieldDefinition("box_no", "箱序", ("CAJA NUMERO", "CAJA NÚMERO", "BOX NO", "BOX NUMBER")),
    FieldDefinition("size", "尺码", ("SIZE", "TALLA")),
    FieldDefinition("gw", "G.W", (
        "G.W", "G.W.", "GW", "GROSS WEIGHT", "CARTON GROSS WEIGHT", "PESO BRUTO",
        "GRS.WT", "GRS WT", "W.G.R", "W. G.R.", "WGR",
    )),
    FieldDefinition("nw", "N.W", (
        "N.W", "N.W.", "NW", "NET WEIGHT", "CARTON NET WEIGHT", "PESO NETO",
        "W.NET", "W. NET", "W NET",
    )),
    FieldDefinition("measurement", "尺寸", (
        "MEAS", "MEAS.", "MEASUREMENT", "DIMENSION", "CARTON SIZE", "CARTON MEAS",
        "MEDIDA",
    )),
    FieldDefinition("section", "分区", ("SECCION / UNECO", "SECCIÓN / UNECO", "SECCION/UNECO", "SECCIÓN/UNECO", "SECCION", "SECCIÓN")),
    FieldDefinition("barcode", "条码", (
        "BARCODE", "BAR CODE", "BARCODE NO", "BAR CODE NO", "CODE", "EAN", "UPC",
        "CODIGO DE BARRAS", "CÓDIGO DE BARRAS",
    )),
    FieldDefinition("wall_type", "纸板层型", ("WALL TYPE", "BOARD TYPE", "WALL CONSTRUCTION")),
    FieldDefinition("bursting_test", "耐破强度", (
        "BURSTING TEST", "BURST TEST", "BUASTING TEST",
    )),
    FieldDefinition("min_combined_weight", "面纸最低克重", (
        "MIN COMB WT FACINGS", "MIN. COMB. WT. FACINGS", "MIN COMBINED WEIGHT FACINGS",
        "MIN COMB WT", "MINIMUM COMBINED WEIGHT",
    )),
    FieldDefinition("size_limit", "尺寸上限", ("SIZE LIMIT", "SIZE LT")),
    FieldDefinition("gross_weight_limit", "毛重上限", (
        "GROSS WT LT", "GROSS WT LIMIT", "GROSS WEIGHT LIMIT", "MAX GROSS WEIGHT",
    )),
]


FIELD_BY_KEY = {field.key: field for field in FIELD_DEFINITIONS}


FIELD_ORDER = [field.key for field in FIELD_DEFINITIONS]


IDENTIFIER_FIELD_KEYS = {"po", "pi_no", "item", "sku", "carton_no", "barcode"}


OCR_IDENTIFIER_TRANSLATION = str.maketrans({
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "|": "1",
    "S": "5",
    "Z": "2",
    "B": "8",
    "G": "6",
})


TEXT_CHARS = set(string.printable) | set("，。：；、（）【】《》±×")


PROJECT_ROOT = Path(__file__).resolve().parents[3]


TESSERACT_CANDIDATE_PATHS = (
    PROJECT_ROOT / "tools" / "Tesseract-OCR" / "tesseract.exe",
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)


DOCUMENT_EXCEL_SUFFIXES = {".xls", ".xlsx", ".xlsm"}


DOCUMENT_PDF_SUFFIXES = {".pdf"}


MAX_DOCUMENT_FILE_BYTES = 20 * 1024 * 1024


MAX_DOCUMENT_ZIP_ENTRIES = 20_000


MAX_DOCUMENT_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024


MAX_DOCUMENT_WORKSHEETS = 50


MAX_DOCUMENT_SHEET_ROWS = 10_000


MAX_DOCUMENT_SHEET_COLUMNS = 512


MAX_DOCUMENT_SCANNED_CELLS = 250_000


MAX_DOCUMENT_TEXT_ITEMS = 20_000


MAX_DOCUMENT_ITEM_CHARS = 4_000


MAX_DOCUMENT_TOTAL_TEXT_CHARS = 1_000_000


MAX_DOCUMENT_PDF_PAGES = 100


MAX_DOCUMENT_EXACT_SEARCH_STEPS = 250_000


MAX_DOCUMENT_FUZZY_CHECKS = 100_000


XLS_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")


DIRECT_OOXML_REFERENCE_RE = re.compile(
    r"^\s*=\s*(?:(?:'(?P<quoted>(?:[^']|'')+)'|(?P<plain>[A-Z0-9_.\u4e00-\u9fff]+))!)?"
    r"\$?(?P<column>[A-Z]{1,4})\$?(?P<row>\d+)\s*$",
    re.IGNORECASE,
)


CANONICAL_DOCUMENT_PUNCTUATION = str.maketrans({
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
})


DOCUMENT_LAYOUT_SEPARATORS = {
    ":",
    "|",
    "·",
    "•",
    "‧",
    "∙",
    "⋅",
    "◦",
    "●",
    "○",
    "▪",
    "▫",
    "■",
    "□",
    "◆",
    "◇",
    "►",
    "▸",
    "▶",
}


class CartonMarkDocumentError(ValueError):
    pass


class CartonMarkDocumentConfigurationError(RuntimeError):
    pass


PHOTO_PANEL_COUNT_RE = re.compile(r"\[PHOTO_PANEL_COUNT:(\d+)\]", re.IGNORECASE)


PHOTO_COUNTRY_PANEL_RE = re.compile(
    r"\[PHOTO_COUNTRY_PANEL:(\d+):([A-Z][A-Z .'-]{1,40})\]",
    re.IGNORECASE,
)


def fallback_decode_bytes(content: bytes) -> str:
    decoded = content.decode("utf-8", errors="ignore") or content.decode("latin-1", errors="ignore")
    return "".join(char if char in TEXT_CHARS or "\u4e00" <= char <= "\u9fff" else " " for char in decoded)


def clip_text(text: str, limit: int = 4000) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]
