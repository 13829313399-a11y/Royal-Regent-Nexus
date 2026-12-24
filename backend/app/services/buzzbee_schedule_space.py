"""Place confirmed POs inside the active section without rebuilding the user's Excel package."""
from copy import deepcopy
from pathlib import PurePosixPath
import posixpath
import re


from lxml import etree as ET
from openpyxl import Workbook
from openpyxl.utils import column_index_from_string, get_column_letter
from sqlalchemy import update

from . import buzzbee_schedule_excel as excel
from .customer_order_top_area import boundary
from .customer_order_unified import CustomerOrderUnifiedError
from .huaxing_order_legacy.new_order_excel import _rewrite_formula_for_insert
from app.models.buzzbee_schedule import BuzzBeeScheduleRow as Row


def first_boundary(sheet, records, layout):
    # The same business rule is used by the normal PO Excel writer. A simple
    # historical template without sections can grow immediately after its last row.
    wb = Workbook()
    ws = wb.active
    ws.title = layout["label"]
    columns = {c["key"]: c["letter"] for c in layout["columns"]}
    last = layout.get("header", 3)
    for record in records:
        if record.sheet == sheet:
            last = max(last, record.position)
            for field, value in record.cells.items():
                ws[columns[field] + str(record.position)] = value["v"]
    try:
        identity_columns = [column_index_from_string(columns[f]) for f in excel.IDENTITY if f in columns]
        return boundary(ws, layout.get("header", 3) + 1, identity_columns)[0]
    except CustomerOrderUnifiedError:
        return last + 1
    finally:
        wb.close()


def rewrite(formula, sheet, position, shifts):
    for target, (cut, count) in shifts.items():
        formula = _rewrite_formula_for_insert(formula, formula_sheet=sheet, target_sheet=target,
                                              formula_row=position, insert_row=cut, amount=count)
    return formula


def shifted_formula(formula, sheet, position, column, shifts, first_detail=4):
    formula = rewrite(formula, sheet, position, shifts)
    shift = shifts.get(sheet)
    if shift and position == shift[0]:
        total = re.fullmatch(r"(SUM\(\$?([A-Z]+)\$?(\d+):\$?\2\$?)(\d+)(\))", formula[1:], re.I)
        if total and total[2] == column and int(total[3]) <= first_detail and int(total[4]) < shift[0]:
            formula = "=" + total[1] + str(shift[0] + shift[1] - 1) + total[5]
    return formula


def make_room(db, book, records, counts, revision):
    layout = deepcopy(book.layout)
    shifts = {}
    for sheet, count in counts.items():
        spec = layout[sheet]
        if "po_boundary" not in spec:
            start = first_boundary(sheet, records, spec)
            spec["po_boundary"] = min(start, spec.get("po_section_limit", start))
        start = spec["po_boundary"] + spec.get("po_count", 0)
        shifts[spec["label"]] = (start, count)
        spec["po_count"] = spec.get("po_count", 0) + count
    # Park moved positions in a disjoint range first (SQLite constraints are immediate).
    for sheet in counts:
        cut, count = shifts[layout[sheet]["label"]]
        db.execute(update(Row).where(Row.book_id == book.id, Row.sheet == sheet, Row.position >= cut)
                   .values(position=-Row.position).execution_options(synchronize_session=False))
    letters = {s:{c["key"]:c["letter"] for c in spec["columns"]} for s,spec in layout.items()}
    for row in records:
        old = row.position
        cut, count = shifts.get(layout[row.sheet]["label"], (old + 1, 0))
        if old >= cut:
            row.position = old + count
            # A draft formula may refer to the previous physical address.
            row.versions = {c["key"]: revision for c in layout[row.sheet]["columns"]}
        for attr in ("cells", "baseline"):
            cells = getattr(row, attr)
            edits = {}
            for field, value in cells.items():
                if value["t"] == "f":
                    formula = shifted_formula(value["v"], layout[row.sheet]["label"], old, letters[row.sheet][field], shifts, layout[row.sheet].get("header", 3)+1)
                    if formula != value["v"]:
                        edits[field] = {"t":"f", "v":formula}
                        if attr == "cells":
                            row.versions = {**row.versions, field:revision}
            if edits:
                setattr(row, attr, {**cells, **edits})
    db.flush()
    book.layout = layout
    return {sheet: shifts[layout[sheet]["label"]][0] for sheet in counts}


def related_parts(archive, path):
    parent = PurePosixPath(path).parent
    relpath = str(parent / "_rels" / (PurePosixPath(path).name + ".rels"))
    if relpath not in archive.namelist():
        return {}
    return {r.get("Id"): (r.get("Type", "").rsplit("/", 1)[-1],
                           posixpath.normpath(str(parent / r.get("Target", ""))).lstrip("/"))
            for r in excel._xml(archive.read(relpath)) if r.get("TargetMode") != "External"}


def moved_range(refs, cut, count):
    def shift(match):
        number = int(match[2])
        return match[1] + str(min(1048576, number + count) if number >= cut else number)
    return re.sub(r"(\$?[A-Za-z]{1,3}\$?)([1-9][0-9]*)", shift, refs)


def shift_attachments(root, kind, cut, count):
    if kind == "comments":
        for node in root.xpath('//*[local-name()="comment"]'):
            node.set("ref", moved_range(node.get("ref"), cut, count))
    elif kind == "vmlDrawing":
        for node in root.xpath('//*[local-name()="Row" or local-name()="Anchor"]'):
            parts = (node.text or "").split(",")
            for i in ((0,) if len(parts) == 1 else (2, 6)):
                if len(parts) > i and parts[i].strip().isdigit() and int(parts[i]) >= cut - 1:
                    parts[i] = str(int(parts[i]) + count)
            node.text = ",".join(parts)
    elif kind == "drawing":
        for node in root.xpath('//*[local-name()="from" or local-name()="to"]/*[local-name()="row"]'):
            if int(node.text) >= cut - 1:
                node.text = str(int(node.text) + count)
    elif kind == "table":
        for node in root.iter():
            if node.get("ref"):
                node.set("ref", moved_range(node.get("ref"), cut, count))


def expanded_parts(archive, workbook, layout):
    """Patch only affected XML parts, keeping photos, extensions, styles and original assets."""
    shifts = {v["label"]:(v["po_boundary"],v["po_count"]) for v in layout.values() if v.get("po_count")}
    if not shifts:
        return {}
    parts = {}
    paths = related_parts(archive, "xl/workbook.xml")
    sheets = workbook.findall("m:sheets/m:sheet", excel.NS)
    for defined in workbook.findall("m:definedNames/m:definedName", excel.NS):
        if defined.text:
            idx = defined.get("localSheetId")
            context = sheets[int(idx)].get("name") if idx is not None else ""
            defined.text = rewrite("=" + defined.text, context, 0, shifts)[1:]
    for sheet in sheets:
        name = sheet.get("name")
        path = paths[sheet.get(f"{{{excel.DOC_REL}}}id")][1]
        root = excel._xml(archive.read(path))
        first_detail = next((spec.get("header",3)+1 for spec in layout.values() if spec["label"] == name), 4)
        shift = shifts.get(name)
        dirty = bool(shift)
        for node in root.xpath('//*[local-name()="f" or local-name()="formula" or local-name()="formula1" or local-name()="formula2"]'):
            if not node.text:
                continue
            address = re.fullmatch(r"([A-Z]+)(\d+)", node.getparent().get("r", ""))
            number = int(address[2]) if address else 0
            formula = shifted_formula("=" + node.text, name, number, address[1] if address else "", shifts, first_detail)[1:]
            if formula != node.text:
                node.text = formula
                dirty = True
        if shift:
            cut, count = shift
            for node in root.iter():
                for attr in ("ref","sqref","activeCell","topLeftCell"):
                    if node.get(attr):
                        node.set(attr, moved_range(node.get(attr), cut, count))
            data = root.find("m:sheetData", excel.NS)
            rows = data.findall("m:row", excel.NS)
            # Transfer styles only, never formulas, values, hidden flags or comments.
            sample = next((r for r in reversed(rows) if first_detail <= int(r.get("r")) < cut
                           and any(c.find("m:v", excel.NS) is not None or c.find("m:is", excel.NS) is not None
                                   for c in r.findall("m:c", excel.NS))), None)
            # EDU green rows represent stock. If no ordinary sample exists,
            # leave new formal orders unstyled rather than creating more stock.
            style_row = next((spec.get("po_style_row") for spec in layout.values() if spec["label"] == name), None)
            if style_row is not None:
                sample = next((r for r in rows if int(r.get("r")) == style_row < cut), None)
            insertion = len(rows)
            for i, row in enumerate(rows):
                if int(row.get("r")) >= cut:
                    insertion = min(insertion, i)
                    row.set("r", str(int(row.get("r")) + count))
                    for cell in row.findall("m:c", excel.NS):
                        cell.set("r", moved_range(cell.get("r"), cut, count))
            for offset in range(count):
                number = cut + offset
                row = ET.Element(excel.tag("row"), r=str(number))
                if sample is not None:
                    for attr in ("ht", "customHeight", "s", "customFormat"):
                        if sample.get(attr):
                            row.set(attr, sample.get(attr))
                    for cell in sample.findall("m:c", excel.NS):
                        if cell.get("s"):
                            col = re.match(r"[A-Z]+", cell.get("r"))[0]
                            ET.SubElement(row, excel.tag("c"), r=col+str(number), s=cell.get("s"))
                data.insert(insertion + offset, row)
            dimension = root.find("m:dimension", excel.NS)
            if dimension is not None:
                from openpyxl.utils.cell import range_boundaries
                left, top, right, bottom = range_boundaries(dimension.get("ref"))
                dimension.set("ref", f"{get_column_letter(left)}{top}:{get_column_letter(right)}{max(bottom,cut+count-1)}")
            for kind, target in related_parts(archive, path).values():
                if kind in {"comments","vmlDrawing","drawing","table"}:
                    attached = excel._xml(archive.read(target))
                    shift_attachments(attached, kind, cut, count)
                    parts[target] = ET.tostring(attached, encoding="utf-8")
        if dirty:
            parts[path] = ET.tostring(root, encoding="utf-8")
    return parts
