"""Lossless XLSX envelope for the six editable sheets in BuzzBee's unified schedule."""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import posixpath
import re
from zipfile import ZipFile

from fastapi import HTTPException
from lxml import etree as ET
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.cell_range import CellRange
from app.services.customer_order_unified import ORDER_HEADERS, ITEM_HEADERS
from app.services.order_workbook_compat import MAIN, DOC_REL, _xml
from app.services.order_workbook_bounds import worksheet_bounds
from app.services.order_workbook_font import BUZZBEE_NEW_ROW_COLOR, RowFontColor

SHEETS = dict(order="接单表", review="正单评审表", bullet="ITEM表-子弹枪", water="ITEM表-水枪",
              set="ITEM表-套装", figure="ITEM表-公仔")
ORDER_FIELDS = ("received_date order_type contract_no reference_no po_no market product_no product_name_zh "
                "product_name_en quantity units_per_carton carton_count standard unit_price_hkd amount_hkd "
                "unit_price_usd amount_usd inspection_date requested_ship_date").split()
ITEM_FIELDS = ("received_date order_type production_no contract_no reference_no po_no market product_no "
               "product_name_zh product_name_en quantity units_per_carton carton_count standard manual label "
               "customer_label carton_mark fabric_label packaging date_code system_status release_date sample_date "
               "inspection_date requested_ship_date agency inspection_result second_date_code item_note").split()
# Identifiers are used for matching future imports. Corrections on individual sheets
# remain possible, and never relink a physical row to another order by accident.
IDENTITY = ("contract_no", "reference_no", "po_no", "product_no", "split_source")
SHARED = set(ORDER_FIELDS) - {"order_type", "carton_count", "amount_hkd", "amount_usd"}
NUMERIC = {"quantity", "units_per_carton", "carton_count", "unit_price_hkd", "amount_hkd", "unit_price_usd", "amount_usd"}
DATES = {"received_date", "release_date", "sample_date", "requested_ship_date", "inspection_date"}
DEFAULT_WORKBOOK_MAX_MB = 45
EMPTY = {"t": "s", "v": ""}
NS = {"m": MAIN}
tag = lambda local: f"{{{MAIN}}}{local}"


def digest(parts):
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def key_for(cells):
    values = [cells.get(k, EMPTY)["v"].strip().casefold() for k in IDENTITY]
    if not values[3] or not any(values[:3]) or any(v.startswith("=") for v in values):
        return ""
    if cells.get("caixing_mix_no", EMPTY)["v"]:
        values.append(cells["caixing_mix_no"]["v"].strip().casefold())
    return digest(values)


def norm(value):
    return re.sub(r"\s+", "", str(value or "")).casefold().replace("：", ":")


def sheet_roles(names):
    roles = {}
    for name in names:
        title = norm(name)
        if title in ("接单表", "接單表", "接单", "订单接收表"):
            role = "order"
        elif title in ("正单评审表", "正單評審表", "正单评审", "订单评审表"):
            role = "review"
        elif re.search(r"it(?:em|eam)", title) and not any(word in title for word in ("汇总", "说明", "模板")):
            role = next((k for k,v in SHEETS.items() if v == name), "i" + digest(name)[:14])
        else:
            continue
        if role in roles:
            raise HTTPException(422, f"无法唯一识别工作表「{name}」")
        roles[role] = name
    if not roles:
        raise HTTPException(422, "未找到接单表、正单评审表或 ITEM 表，请选择对应客户的业务排期 XLSX")
    return roles


def columns_for(sheet, headers):
    item = sheet not in ("order", "review")
    expected = ITEM_HEADERS if item else ORDER_HEADERS
    fields = ITEM_FIELDS if item else [*ORDER_FIELDS, sheet + "_note"]
    lookup = {norm(label): field for label, field in zip(expected, fields)}
    lookup.update({"mix编号":"caixing_mix_no", "日期码": "date_code", "拆单来源": "split_source", "合同号": "contract_no",
                   "合同编号": "contract_no", "po": "po_no", "po号": "po_no", "客户po": "po_no",
                   "订单号": "po_no", "货号": "product_no", "产品货号": "product_no",
                   "itemno.": "product_no", "itemno": "product_no", "数量": "quantity",
                   "so号": "reference_no", "交期": "requested_ship_date"})
    used = set()
    columns = []
    for i, header in enumerate(headers):
        letter = get_column_letter(i + 1)
        label = norm(header)
        key = lookup.get(label)
        if key == "date_code" and key in used:
            key = "second_date_code"
        if not key or key in used:
            key = f"{sheet}_{letter}"
        used.add(key)
        columns.append(dict(key=key, label=str(header or letter).replace("\n", ""), letter=letter))
    return columns


def typed(cell):
    v = cell.value
    if isinstance(v, (datetime, date)):
        return {"t": "d", "v": v.isoformat().removesuffix("T00:00:00")}
    if cell.data_type == "f":
        if not isinstance(v, str):
            return {"t": "protected", "v": "数组公式"}
        return {"t": "f", "v": v}
    if isinstance(v, bool):
        return {"t": "b", "v": "TRUE" if v else "FALSE"}
    if isinstance(v, (float, int)):
        if re.fullmatch(r"0{2,}", cell.number_format or "") and float(v).is_integer():
            return {"t": "s", "v": str(int(v)).zfill(len(cell.number_format))}
        return {"t": "n", "v": str(v)}
    return {"t": "e" if cell.data_type == "e" else "s", "v": str(v or "")}


def parse(content, *, max_mb=DEFAULT_WORKBOOK_MAX_MB):
    if len(content) > max_mb * 1024**2:
        raise HTTPException(413, f"排期文件不能超过 {max_mb} MB")
    try:
        with ZipFile(BytesIO(content)) as z:
            if len(z.infolist()) > 5000 or sum(i.file_size for i in z.infolist()) > 200 * 1024**2:
                raise HTTPException(422, "排期文件解压后超出范围")
            wb_xml = _xml(z.read("xl/workbook.xml"))
            rels = {i.get("Id"): i.get("Target") for i in _xml(z.read("xl/_rels/workbook.xml.rels"))}
            paths = {}
            for s in wb_xml.findall("m:sheets/m:sheet", NS):
                dest = rels.get(s.get(f"{{{DOC_REL}}}id"), "")
                paths[s.get("name")] = dest.lstrip("/") if dest.startswith("/") else posixpath.normpath("xl/" + dest)
        book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        cached = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
        layout, rows = {}, []
        try:
            for key, name in sheet_roles(book.sheetnames).items():
                sheet = book[name]
                height, width = worksheet_bounds(book, sheet, 20000, 128, "工作表范围超出试点支持范围")
                data = sheet.iter_rows(max_row=height, max_col=width)
                recognized = False
                for header, raw in enumerate(data, 1):
                    headers = [c.value for c in raw]
                    while headers and not headers[-1]:
                        headers.pop()
                    columns = columns_for(key, headers)
                    fields = {c["key"] for c in columns}
                    if "product_no" in fields and fields.intersection(IDENTITY[:3]):
                        recognized = True
                        break
                    if header >= 30:
                        break
                if not recognized:
                    if key not in ("order","review") and not re.search(r"it(?:em|eam)表",norm(name)):
                        continue
                    raise HTTPException(422, f"「{name}」缺少可识别的订单号、货号表头")
                layout[key] = dict(label=name, header=header, columns=columns, path=paths[name])
                cache_rows = cached[name].iter_rows(min_row=header+1, max_row=height, max_col=len(columns))
                for position, (row, cache) in enumerate(zip(data, cache_rows), header+1):
                    cells = {}
                    for col, cell, cv in zip(columns, row, cache):
                        if cell.value is None:
                            continue
                        value = typed(cell)
                        if value["t"] == "f" and cv.value is not None:
                            value["c"] = typed(cv)["v"]
                        cells[col["key"]] = value
                    if cells:
                        rows.append(dict(sheet=key, position=position, cells=cells, identity=key_for(cells)))
        finally:
            cached.close()
            book.close()
        if not layout:
            raise HTTPException(422, "文件中没有可识别的业务排期工作表")
        return layout, rows
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "无法读取客户排期，请选择完整的 XLSX 工作簿") from exc


def edited_value(field, text, previous):
    if "\ufffe" in text or "\uffff" in text or any(0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise HTTPException(422, "单元格包含 Excel 无法保存的字符")
    if not text:
        return EMPTY.copy()
    if text.startswith("="):
        # Keep existing Excel formulas losslessly. New formulas may reference cells
        # within this workbook, but cannot initiate external links or data access.
        if not re.fullmatch(r"=[0-9A-Za-z$().,+*/^%:\s-]+", text) or any(
                fn.upper() not in {"SUM", "ROUND", "CEILING", "ROUNDUP", "ROUNDDOWN", "IF", "IFERROR", "MIN", "MAX", "ABS"}
                for fn in re.findall(r"([A-Za-z]+)\s*\(", text)):
            raise HTTPException(422, "支持本表单元格引用、算术和常用汇总公式")
        return {"t": "f", "v": text}
    if previous.get("t") == "protected":
        raise HTTPException(422, "数组公式需要在原工作簿中维护")
    if previous.get("t") == "b" and text.upper() in ("TRUE", "FALSE"):
        return {"t": "b", "v": text.upper()}
    if field in DATES or previous.get("t") == "d":
        try:
            return {"t": "d", "v": date.fromisoformat(text).isoformat()}
        except ValueError:
            # Existing schedule columns may deliberately contain pending-date notes.
            return {"t": "s", "v": text}
    if field in NUMERIC or previous.get("t") == "n":
        try:
            value = Decimal(text)
            if not value.is_finite() or abs(value) > 10**18 or value.as_tuple().exponent < -12:
                raise ValueError()
            return {"t": "n", "v": format(value, "f")}
        except (ArithmeticError, ValueError):
            raise HTTPException(422, "此列需要数字或公式")
    return {"t": "s", "v": text}


def translated(value, letter, old, new):
    if value["t"] != "f" or old == new:
        return value
    try:
        if any(c in value["v"] for c in "![]:"):
            return None
        refs = re.findall(r"\b\$?[A-Z]{1,3}\$?(\d+)\b", value["v"])
        if any(int(n) != old for n in refs):
            return None
        out = Translator(value["v"], origin=letter + str(old)).translate_formula(letter + str(new))
        return {**value, "v": out}
    except Exception:
        raise HTTPException(422, "移动行中的公式无法安全换算，请核对源表")


def workbook_envelope(book):
    excluded = {spec["path"]: set(spec["excluded_positions"]) for spec in book.layout.values()
                if spec.get("excluded_positions")}
    if not excluded:
        return book.source
    output = BytesIO()
    with ZipFile(BytesIO(book.source)) as source, ZipFile(output, "w") as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename in excluded:
                root = _xml(data)
                for row in root.findall("m:sheetData/m:row", NS):
                    if int(row.get("r")) in excluded[item.filename]:
                        for cell in row.findall("m:c", NS):
                            cell.attrib.pop("t", None)
                            for child in list(cell):
                                if child.tag in {tag("v"), tag("is"), tag("f")}:
                                    cell.remove(child)
                data = ET.tostring(root, encoding="utf-8")
            elif item.filename == "xl/workbook.xml":
                root = _xml(data)
                calc = root.find("m:calcPr", NS)
                if calc is None:
                    calc = ET.SubElement(root, tag("calcPr"))
                calc.set("fullCalcOnLoad", "1")
                data = ET.tostring(root, encoding="utf-8")
            target.writestr(item, data)
    return output.getvalue()


def _duplicate_review_remark(book):
    from .buzzbee_schedule import BOOK_ID
    review = book.layout.get("review")
    if getattr(book, "id", "") != BOOK_ID or not review:
        return None
    columns = review["columns"]
    primary = next((i for i, field in enumerate(columns) if field["key"] == "review_note"), None)
    if primary is None:
        return None
    labels = [norm(field["label"]) for field in columns]
    for i in range(primary + 3, len(columns)):
        if labels[i-2:i+1] == ["彩盒编号", "系列", "备注"]:
            return review, columns[i]["letter"]
    return None


def _hide_empty_review_remark(source, root, spec, letter):
    from .buzzbee_schedule_space import related_parts
    column = column_index_from_string(letter)

    def includes_column(ref):
        area = CellRange(ref)
        return area.min_col <= column <= area.max_col

    cell_ranges = ("m:mergeCells/m:mergeCell", "m:hyperlinks/m:hyperlink")
    if root.find("m:tableParts", NS) is not None or any(
        includes_column(node.get("ref"))
        for path in cell_ranges for node in root.findall(path, NS)
    ):
        return False
    for kind, path in related_parts(source, spec["path"]).values():
        if kind == "comments" and any(includes_column(node.get("ref"))
                                     for node in _xml(source.read(path)).findall(".//m:comment", NS)):
            return False
    sheet_data = root.find("m:sheetData", NS)
    header = sheet_data.find(f"m:row/m:c[@r='{letter}{spec['header']}']", NS)
    in_column = re.compile(rf"{letter}[0-9]+").fullmatch
    value_tags = {tag("v"), tag("is"), tag("f")}
    if header is None or any(
        cell is not header and in_column(cell.get("r", ""))
        and any(child.tag in value_tags for child in cell)
        for cell in sheet_data.iter(tag("c"))
    ):
        return False
    header.attrib.pop("t", None)
    for child in list(header):
        if child.tag in value_tags:
            header.remove(child)

    columns = root.find("m:cols", NS)
    if columns is None:
        columns = ET.Element(tag("cols"))
        root.insert(root.index(sheet_data), columns)
    for index, node in enumerate(columns):
        start, end = int(node.get("min")), int(node.get("max"))
        if column < start:
            columns.insert(index, ET.Element(tag("col"), min=str(column), max=str(column), hidden="1"))
            break
        if start <= column <= end:
            columns.remove(node)
            for left, right in ((start, column - 1), (column, column), (column + 1, end)):
                if left <= right:
                    attrs = dict(node.attrib, min=str(left), max=str(right))
                    if left == column:
                        attrs["hidden"] = "1"
                    columns.insert(index, ET.Element(tag("col"), attrs))
                    index += 1
            break
    else:
        ET.SubElement(columns, tag("col"), min=str(column), max=str(column), hidden="1")
    return True


def export(book, rows):
    content = workbook_envelope(book)
    changed = {}
    for row in rows:
        if row.changes:
            changed.setdefault(row.sheet, []).append(row)
    duplicate_remark = _duplicate_review_remark(book)
    if not changed and not duplicate_remark:
        return content
    replacements = {}
    with ZipFile(BytesIO(content)) as source:
        from .buzzbee_schedule import BOOK_ID
        mark_generated_rows = getattr(book, "id", "") == BOOK_ID
        generated_font = None
        price_styles, styles = {}, None
        def disney_price_style(cell):
            nonlocal styles
            from copy import deepcopy
            if styles is None:
                styles = _xml(source.read('xl/styles.xml'))
            xfs = styles.find(tag('cellXfs'))
            formats = styles.find(tag('numFmts'))
            if formats is None:
                formats = ET.Element(tag('numFmts'), count='0')
                styles.insert(0, formats)
            code = '#,##0.00#####'
            format_id = next((f.get('numFmtId') for f in formats if f.get('formatCode') == code), None)
            if format_id is None:
                format_id = str(max([163, *(int(f.get('numFmtId')) for f in formats)]) + 1)
                ET.SubElement(formats, tag('numFmt'), numFmtId=format_id, formatCode=code)
                formats.set('count', str(len(formats)))
            base = int(cell.get('s', '0'))
            if base not in price_styles:
                style = deepcopy(xfs[base])
                style.attrib.update({'numFmtId': format_id, 'applyNumberFormat': '1'})
                price_styles[base] = str(len(xfs))
                xfs.append(style)
                xfs.set('count', str(len(xfs)))
            cell.set('s', price_styles[base])
        if changed:
            wb = _xml(source.read("xl/workbook.xml"))
            from .buzzbee_schedule_space import expanded_parts
            replacements.update(expanded_parts(source, wb, book.layout))
            calc = wb.find("m:calcPr", NS)
            if calc is None:
                calc = ET.SubElement(wb, tag("calcPr"))
            calc.attrib.update({"fullCalcOnLoad":"1", "forceFullCalc":"1", "calcMode":"auto"})
            replacements["xl/workbook.xml"] = ET.tostring(wb, encoding="utf-8")
        for sheet, records in changed.items():
            spec = book.layout[sheet]
            first_generated = spec.get("po_boundary", 0)
            end_generated = first_generated + spec.get("po_count", 0)
            root = _xml(replacements[spec["path"]] if spec["path"] in replacements else source.read(spec["path"]))
            physical = {int(n.get("r")): n for n in root.findall("m:sheetData/m:row", NS)}
            columns = {c["key"]: c["letter"] for c in spec["columns"]}
            for record in records:
                node = physical[record.position]
                for field in record.changes:
                    letter = columns[field]
                    coord = f"{letter}{record.position}"
                    cell = node.find(f"m:c[@r='{coord}']", NS)
                    if cell is None:
                        cell = ET.Element(tag("c"), r=coord)
                        for i, sibling in enumerate(node):
                            other = re.match(r"[A-Z]+", sibling.get("r", ""))
                            if sibling.tag != tag("c") or (other and column_index_from_string(other[0]) > column_index_from_string(letter)):
                                node.insert(i, cell)
                                break
                        else:
                            node.append(cell)
                    for child in list(cell):
                        if child.tag in {tag("is"), tag("v"), tag("f")}:
                            cell.remove(child)
                    cell.attrib.pop("t", None)
                    value = record.cells.get(field, EMPTY)
                    t, v = value["t"], value["v"]
                    if getattr(book, 'id', '') in {'huaxing/disney', 'huakang-d/disney'} and field == 'unit_price_usd' and t in {'n', 'f'}:
                        disney_price_style(cell)
                    if t == "f":
                        ET.SubElement(cell, tag("f")).text = v[1:]
                    elif t == "d":
                        # ISO dates also display correctly in previously unstyled empty cells.
                        cell.set("t", "d")
                        ET.SubElement(cell, tag("v")).text = v
                    elif t in ("n", "b", "e"):
                        cell.set("t", t)
                        ET.SubElement(cell, tag("v")).text = ("1" if v == "TRUE" else "0") if t == "b" else v
                    elif v:
                        cell.set("t", "inlineStr")
                        text = ET.SubElement(ET.SubElement(cell, tag("is")), tag("t"))
                        text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        text.text = v
                if mark_generated_rows and first_generated <= record.position < end_generated:
                    if generated_font is None:
                        styles = _xml(source.read("xl/styles.xml"))
                        generated_font = RowFontColor(styles, BUZZBEE_NEW_ROW_COLOR)
                    generated_font.apply(root, node)
            replacements[spec["path"]] = ET.tostring(root, encoding="utf-8")
        if duplicate_remark:
            spec, letter = duplicate_remark
            path = spec["path"]
            root = _xml(replacements[path] if path in replacements else source.read(path))
            if _hide_empty_review_remark(source, root, spec, letter):
                replacements[path] = ET.tostring(root, encoding="utf-8")
        if styles is not None:
            replacements['xl/styles.xml'] = ET.tostring(styles, encoding='utf-8')
        if not replacements:
            return content
        output = BytesIO()
        with ZipFile(output, "w") as target:
            for item in source.infolist():
                target.writestr(item, replacements[item.filename] if item.filename in replacements else source.read(item))
        return output.getvalue()
