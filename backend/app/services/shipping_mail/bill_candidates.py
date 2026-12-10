"""Identify bill-of-lading candidates from email metadata."""
import re
from pathlib import PurePath
from unicodedata import normalize


_BILL_MARKER = re.compile(
    r'提[单單]|\bbill[\s-]+of[\s-]+lading\b|\bb\s*/\s*l\b'
    r'|\b(?:draft|final|original|copy)[\s-]+bl\b|\bbl[\s-]+(?:draft|final|original|copy)\b',
    re.IGNORECASE,
)
_DOCUMENT_SUFFIXES = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.xlsm', '.tif', '.tiff'}


def has_bill_marker(text: str) -> bool:
    return bool(_BILL_MARKER.search(normalize('NFKC', text).replace('_', ' ')))


def is_bill_attachment(filename: str) -> bool:
    suffix = PurePath(filename).suffix
    return suffix.lower() in _DOCUMENT_SUFFIXES and has_bill_marker(filename[:-len(suffix)])
