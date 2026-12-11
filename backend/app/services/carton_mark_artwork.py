"""Approved artwork available to generic read-and-review rendering."""
import re
from pathlib import Path

from app.services.carton_mark_flexible import constraints

_BRAND_LOGO = Path(__file__).resolve().parents[1] / "templates/carton_marks/zuru_brand_logo.png"


def brand_logo_available(source):
    return constraints(source)["logo"] or any(
        re.search(r"\bZURU\b", note.text, re.I)
        for note in source["notes"] if note.kind == "image_reference_text"
    )


def brand_logo_bytes():
    return _BRAND_LOGO.read_bytes()
