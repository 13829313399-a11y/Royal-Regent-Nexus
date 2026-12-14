"""Build a new, data-free Huaxing history baseline in an empty release location.

Run from backend: python -m scripts.qc_huaxing_history_template STAGING_ROOT
Install only the generated huaxing directory in an image missing the template.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from openpyxl import Workbook

from app.services import qc_workbook_upload as upload, qc_workbook_xml as xml


def build(root: Path) -> Path:
    book = Workbook()
    book.remove(book.active)
    layouts = {}
    for name in sorted(set(xml.TARGETS.values())):
        sheet = book.create_sheet(name)
        layouts[name] = 2 if name in xml.SECOND else 1
        sheet.append(xml.HEAD2 if layouts[name] == 2 else xml.HEAD1)
        # Package.profile needs a formatted blank row below the header.
        sheet.cell(2, 1).number_format = "@"
    stream = BytesIO()
    book.save(stream)
    content = stream.getvalue()
    _, receipt = upload.prepare("initial.xlsx", content, content)
    if receipt["clientLayouts"] != layouts:
        raise ValueError("Unexpected history template layout")
    manifest = {"factory": "huaxing", "validated": True, "sha256": sha256(content).hexdigest()}
    folder = root / "huaxing"
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "initial.xlsx").write_bytes(content)
    (folder / "manifest.json").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging_root", type=Path)
    print(build(parser.parse_args().staging_root))
