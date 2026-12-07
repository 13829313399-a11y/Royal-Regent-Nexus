"""Take customer-specific cells from the same workbook the confirmed PO writer produced."""
from collections import defaultdict
from copy import copy
import re
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.utils import quote_sheetname

from . import buzzbee_schedule_excel as excel


def columns_map(source, target):
    by_key = {c["key"]: c for c in target}
    by_label = defaultdict(list)
    for column in target:
        by_label[excel.norm(column["label"])].append(column)
    mapped = {}
    for column in source:
        target_col = by_key.get(column["key"])
        if not target_col or excel.norm(target_col["label"]) != excel.norm(column["label"]):
            hits = by_label[excel.norm(column["label"])]
            target_col = hits[0] if len(hits) == 1 else None
        if target_col:
            mapped[column["letter"]] = target_col
    return mapped


def readdress(formula, sheet, origins, destinations, columns, layout, target_labels):
    """Translate references only when both the source row and target column are proven."""
    by_name = {spec["label"]: key for key,spec in layout.items()}
    try:
        tokens = Tokenizer(formula).items
        output = []
        for token in tokens:
            text = token.value
            if token.type == "OPERAND" and token.subtype == "RANGE":
                ref = re.fullmatch(r"(?:(.+)!)?(\$?)([A-Z]{1,3})(\$?)([1-9]\d*)", text, re.I)
                if not ref:
                    return None
                name = ref[1]
                target = by_name.get((name[1:-1].replace("''","'") if name.startswith("'") and name.endswith("'") else name)) if name else sheet
                if target not in origins or target not in destinations or target not in columns:
                    return None
                column = columns[target].get(ref[3].upper())
                if not column or int(ref[5]) != origins[target]["position"]:
                    return None
                text = ((quote_sheetname(target_labels[target])+"!") if name else "") + ref[2] + column["letter"] + ref[4] + str(destinations[target])
            output.append(text)
        return {"t":"f","v":"="+"".join(output)}
    except (ValueError, TypeError, IndexError, TokenizerError):
        return None


class ConfirmedWorkbook:
    def __init__(self, parsed, layout):
        from .buzzbee_schedule_po import historical_key
        source, rows = parsed
        self.sheets = source
        self.by_product = defaultdict(list)
        # The private standard writer may emit one ITEM sheet for several uploaded
        # categories. Map each confirmed child's native cells into its selected tab.
        item_sources = [key for key in source if key not in ("order", "review")]
        self.source_for = {key:key for key in layout if key in source}
        if len(item_sources) == 1:
            for key in layout:
                if key not in ("order", "review"):
                    self.source_for.setdefault(key, item_sources[0])
        self.layout = layout
        self.columns = {key:columns_map(source[native]["columns"], layout[key]["columns"])
                        for key, native in self.source_for.items()}
        for record in rows:
            identity = historical_key(record["cells"])
            self.by_product[identity[3]].append((identity,record))

    def matching(self, identity):
        from .buzzbee_schedule_po import matches
        hits = defaultdict(list)
        for key, record in self.by_product[identity[3]]:
            if matches(key,identity,str):
                hits[record["sheet"]].append(record)
        return {s:rows[0] for s,rows in hits.items() if len(rows)==1}

    def copy_cells(self, sheet, origins, destinations, fallback):
        source = self.source_for.get(sheet)
        record = origins.get(source)
        if not record:
            return False
        target_sheets = defaultdict(list)
        for key in destinations:
            if key in self.source_for:
                target_sheets[self.source_for[key]].append(key)
        resolved = {native:keys[0] for native, keys in target_sheets.items() if len(keys) == 1}
        resolved[source] = sheet
        positions = {native:destinations[key] for native, key in resolved.items()}
        mappings = {native:self.columns[key] for native, key in resolved.items()}
        labels = {native:self.layout[key]["label"] for native, key in resolved.items()}
        complete = True
        for column in self.sheets[source]["columns"]:
            target = self.columns[sheet].get(column["letter"])
            value = record["cells"].get(column["key"])
            if not value:
                continue
            if not target:
                complete = False
                continue
            field = target["key"]
            if value["t"] == "f":
                if field in excel.SHARED and field in fallback:
                    continue
                value = readdress(value["v"], source, origins, positions, mappings, self.sheets, labels)
                if value is None:
                    complete = False
                    continue
            elif value["t"] == "protected":
                complete = False
                continue
            fallback[field] = copy(value)
        return complete


def format_mix_headings(content, layout, rows):
    """Apply the original MIX heading fill and bold font without rewriting unrelated parts."""
    from copy import deepcopy
    from io import BytesIO
    from zipfile import ZipFile
    from lxml import etree as ET
    from openpyxl.utils import column_index_from_string
    headings = defaultdict(set)
    for row in rows:
        if row.changes and row.cells.get("order_type", {}).get("v") == "混装组头":
            headings[row.sheet].add(row.position)
    if not headings:
        return content
    output = BytesIO()
    with ZipFile(BytesIO(content)) as src, ZipFile(output,"w") as dst:
        styles = excel._xml(src.read("xl/styles.xml"))
        fonts, fills, xfs = (styles.find(excel.tag(tag)) for tag in ("fonts","fills","cellXfs"))
        fill_id = len(fills)
        fill = ET.SubElement(fills,excel.tag("fill"))
        pattern = ET.SubElement(fill,excel.tag("patternFill"),patternType="solid")
        ET.SubElement(pattern,excel.tag("fgColor"),rgb="FFDDEBF7")
        fills.set("count",str(len(fills)))
        font_cache, style_cache = {}, {}
        def heading_style(base):
            if base not in style_cache:
                xf = deepcopy(xfs[base])
                font_id = int(xf.get("fontId","0"))
                if font_id not in font_cache:
                    font = deepcopy(fonts[font_id])
                    bold = font.find(excel.tag("b"))
                    if bold is None:
                        bold = ET.SubElement(font,excel.tag("b"))
                    bold.set("val","1")
                    font_cache[font_id] = len(fonts)
                    fonts.append(font)
                xf.attrib.update({"fontId":str(font_cache[font_id]),"fillId":str(fill_id),"applyFill":"1","applyFont":"1"})
                style_cache[base] = len(xfs)
                xfs.append(xf)
            return str(style_cache[base])
        parts = {}
        for sheet, positions in headings.items():
            spec = layout[sheet]
            root = excel._xml(src.read(spec["path"]))
            for row in root.findall("m:sheetData/m:row",excel.NS):
                position = int(row.get("r"))
                if position not in positions:
                    continue
                cells = {c.get("r"):c for c in row.findall("m:c",excel.NS)}
                for column in spec["columns"]:
                    address = column["letter"]+str(position)
                    cell = cells.get(address)
                    if cell is None:
                        cell = ET.SubElement(row,excel.tag("c"),r=address)
                    cell.set("s",heading_style(int(cell.get("s","0"))))
                ordered = sorted(row.findall("m:c",excel.NS),key=lambda c:column_index_from_string(re.match(r"[A-Z]+",c.get("r"))[0]))
                for cell in ordered:
                    row.remove(cell)
                row[:0] = ordered
            parts[spec["path"]] = ET.tostring(root,encoding="utf-8")
        fonts.set("count",str(len(fonts)))
        xfs.set("count",str(len(xfs)))
        parts["xl/styles.xml"] = ET.tostring(styles,encoding="utf-8")
        for item in src.infolist():
            dst.writestr(item,parts[item.filename] if item.filename in parts else src.read(item))
    return output.getvalue()
