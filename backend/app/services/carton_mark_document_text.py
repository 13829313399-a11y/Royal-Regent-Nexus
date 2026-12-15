"""Shared PDF and Excel document label and text normalization."""
from __future__ import annotations

import re
import unicodedata
from app.services.carton_mark_types import (
    CANONICAL_DOCUMENT_PUNCTUATION,
    DOCUMENT_LAYOUT_SEPARATORS,
    DocumentCharacter,
    FIELD_DEFINITIONS,
)


_PDF_VECTOR_FIELD_PREFIXES: tuple[tuple[str, str], ...] = (
    # More specific carton/table labels must precede their shorter aliases.
    ("CARTONNETWEIGHT", "nw"),
    ("CARTONGROSSWEIGHT", "gw"),
    ("CARTONSIZECM", "measurement"),
    ("CARTONMEASUREMENT", "measurement"),
    ("CARTONSIZE", "measurement"),
    ("PRODUCTDESCRIPTION", "description"),
    ("ITEMDESCRIPTION", "description"),
    ("NUMBEROFPIECES", "quantity"),
    ("ARTICLEQUANTITY", "quantity"),
    ("QTYPERCARTON", "quantity"),
    ("QTYPERCTN", "quantity"),
    ("PIEZASPORBULTO", "quantity"),
    ("CARTONNUMBER", "carton_no"),
    ("CARTONNO", "carton_no"),
    ("CTNNUMBER", "carton_no"),
    ("CTNNO", "carton_no"),
    ("CARTONCBM", ""),
    ("BARCODENUMBER", "barcode"),
    ("BARCODENO", "barcode"),
    ("BARCODE", "barcode"),
    ("BARCODE", "barcode"),
    ("ITEMNUMBER", "item"),
    ("ITEMNO", "item"),
    ("ARTICLENUMBER", "item"),
    ("ARTICLENO", "item"),
    ("DESCRIPTION", "description"),
    ("CTNQTY", "quantity"),
    ("QTYCTN", "quantity"),
    ("PCSCTN", "quantity"),
    ("QUANTITY", "quantity"),
    ("NETWEIGHT", "nw"),
    ("NETWT", "nw"),
    ("GROSSWEIGHT", "gw"),
    ("GROSSWT", "gw"),
    ("MEASUREMENT", "measurement"),
    ("MEAS", "measurement"),
    ("WNET", "nw"),
    ("WGR", "gw"),
    ("GRSWT", "gw"),
    ("PINO", "pi_no"),
    ("ORDERNUMBER", "po"),
    ("ORDERNO", "po"),
    ("PONUMBER", "po"),
    ("PONO", "po"),
    ("BOXNUMBER", "box_no"),
    ("BOXNO", "box_no"),
    ("BARCODE", "barcode"),
    ("EAN", "barcode"),
    ("UPC", "barcode"),
    ("STYLE", "item"),
    ("MODEL", "item"),
    ("SKU", "sku"),
    ("BRAND", ""),
    ("CBM", ""),
    ("ARTICLE", "item"),
    ("ITEM", "item"),
    ("QTY", "quantity"),
    ("GW", "gw"),
    ("NW", "nw"),
)


def _pdf_vector_label_info(text: str) -> tuple[bool, str, bool]:
    """Return (label-only, field key, starts with a known table label).

    Some production PDFs draw the complete left label column before drawing the
    complete right value column.  Visitor order is therefore not visual reading
    order, and a single pending-label state can assign every value to the final
    label.  Keep unsupported-but-real slots (BRAND/CBM) with an empty key so they
    still consume their corresponding value during ordered column pairing.
    """

    canonical = re.sub(r"[^A-Z0-9]", "", document_canonical_value(text))
    for prefix, field_key in _PDF_VECTOR_FIELD_PREFIXES:
        if not canonical.startswith(prefix):
            continue
        remainder = canonical[len(prefix):]
        placeholder = re.sub(r"(?:KGS?|LBS?|CMS?|CBM|PCS|CTNS?|OF|X)+", "", remainder)
        label_only = not placeholder
        return label_only, field_key, True
    return False, "", False


def document_canonical_value(value: str) -> str:
    return "".join(character.value for character in _document_text_characters(str(value), 0))


def _document_field_key(text: str) -> str:
    """Infer a line's explicit field without guessing from a bare value."""

    value = str(text or "").strip()
    if not value:
        return ""
    if re.fullmatch(r"\d(?:\s+\d){7,}", value):
        # Human-readable digits printed beneath barcode bars are often emitted
        # one glyph at a time and have no adjacent BARCODE label.
        return "barcode"
    _label_only, prefixed_key, starts_field_label = _pdf_vector_label_info(value)
    if starts_field_label:
        return prefixed_key
    # Prefer a field whose longest alias starts the line.  This disambiguates
    # compact rows such as ITEM DESCRIPTION without using the numeric value as
    # evidence for a different field.
    canonical = document_canonical_value(value)
    candidates: list[tuple[int, str]] = []
    extra_aliases = (("ITEM DESCRIPTION", "description"), ("PRODUCT DESCRIPTION", "description"))
    for alias, key in extra_aliases:
        alias_key = document_canonical_value(alias)
        if canonical.startswith(alias_key):
            candidates.append((len(alias_key), key))
    for definition in FIELD_DEFINITIONS:
        for alias in definition.aliases:
            alias_key = document_canonical_value(alias)
            if alias_key and canonical.startswith(alias_key):
                candidates.append((len(alias_key), definition.key))
    if candidates:
        return max(candidates)[1]
    return ""


def _document_text_characters(text: str, item_index: int) -> list[DocumentCharacter]:
    characters: list[DocumentCharacter] = []
    for original_index, original in enumerate(text):
        normalized = unicodedata.normalize("NFKC", original).translate(
            CANONICAL_DOCUMENT_PUNCTUATION
        ).casefold().upper()
        for value in normalized:
            category = unicodedata.category(value)
            if (
                value.isspace()
                or category in {"Cf", "Cc"}
                or value in DOCUMENT_LAYOUT_SEPARATORS
                or value == "_"
            ):
                continue
            characters.append(DocumentCharacter(
                value=value,
                item_index=item_index,
                original_index=original_index,
                break_before=False,
            ))
    return characters


def _document_is_unlabelled_numeric_or_physical(value: str) -> bool:
    text = str(value or "").upper()
    if not re.search(r"\d", text):
        return False
    without_units = re.sub(
        r"(?:(?<=\d)|\b)(?:KGS?|LBS?|CM|CMS|CBM|PCS|CTNS?|OF)\b|[X×]",
        "",
        text,
    )
    return not bool(re.search(r"[A-WYZ一-龥]", without_units))
