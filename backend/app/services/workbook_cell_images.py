"""Resolve embedded worksheet cell images to internal OOXML package parts."""
from collections import defaultdict
import posixpath
import re
from xml.etree import ElementTree as ET

NS = {
    's': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'xdr': 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
}

RICH = "{http://schemas.microsoft.com/office/spreadsheetml/2017/richdata}"
RICH_REL = "{http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel}"
S = "{" + NS["s"] + "}"
RID = "{" + NS["r"] + "}id"
DISPIMG = re.compile(r'=?\s*(?:_xlfn\.)?DISPIMG\(\s*"([^"\r\n]{1,200})"\s*[,;]\s*[01]\s*\)\s*', re.I)


def relationships(archive, part):
    path = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
    # Some workbook producers store the relationship part with an OPC-leading slash.
    if path not in archive.NameToInfo:
        path = '/' + path
    if path not in archive.NameToInfo:
        return {}
    result, seen = {}, set()
    for node in ET.fromstring(archive.read(path)):
        relation_id = node.get('Id')
        if relation_id in seen:
            result.pop(relation_id, None)
            continue
        seen.add(relation_id)
        target = node.get('Target', '')
        if node.get('TargetMode') == 'External' or not target or '\\' in target or ':' in target:
            continue
        resolved = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(posixpath.dirname(part), target))
        if resolved.startswith('xl/') and resolved in archive.NameToInfo:
            result[relation_id] = (resolved, node.get('Type', ''))
    return result


def cell_image_candidates(archive, references, part="xl/cellimages.xml"):
    """Resolve static WPS DISPIMG IDs only; never evaluate formulas or fetch links."""
    result = defaultdict(list)
    if not references or part not in archive.NameToInfo:
        return result
    rels = relationships(archive, part)
    for picture in ET.fromstring(archive.read(part)).iter('{'+NS['xdr']+'}pic'):
        name = picture.find('xdr:nvPicPr/xdr:cNvPr', NS)
        if name is None or name.get('name') not in references:
            continue
        blip = picture.find('xdr:blipFill/a:blip', NS)
        image = rels.get(blip.get('{'+NS['r']+'}embed')) if blip is not None else None
        result[name.get('name')].append(image[0] if image and image[1].endswith('/image') else None)
    return result


def _part_by_type(rels, kind):
    parts = [path for path, relation_type in rels.values() if relation_type.rsplit("/", 1)[-1] == kind]
    return parts[0] if len(parts) == 1 else None


def _index(value):
    return int(value) if value and re.fullmatch(r"[0-9]{1,9}", value) else -1


def _excel_image_paths(archive, rels):
    """Map one-based cell vm metadata indexes through XLRICHVALUE to local image parts."""
    meta, data, structure, links = (_part_by_type(rels, kind) for kind in
        ("sheetMetadata", "rdRichValue", "rdRichValueStructure", "richValueRel"))
    if not all((meta, data, structure, links)):
        return {}
    metadata = ET.fromstring(archive.read(meta))
    types = metadata.findall(f"{S}metadataTypes/{S}metadataType")
    rich_types = {str(i) for i, node in enumerate(types, 1) if node.get("name") == "XLRICHVALUE"}
    future = metadata.findall(f"{S}futureMetadata[@name='XLRICHVALUE']/{S}bk")
    values = ET.fromstring(archive.read(data)).findall(RICH + "rv")
    structures = ET.fromstring(archive.read(structure)).findall(RICH + "s")
    image_keys = {}
    for i, node in enumerate(structures):
        if node.get("t") == "_localImage":
            keys = [j for j, key in enumerate(node.findall(RICH + "k")) if key.get("n") == "_rvRel:LocalImageIdentifier"]
            if len(keys) == 1:
                image_keys[i] = keys[0]
    link_ids = [link.get(RID) for link in ET.fromstring(archive.read(links)).findall(RICH_REL + "rel")]
    media = relationships(archive, links)
    paths = {}
    for vm, block in enumerate(metadata.findall(f"{S}valueMetadata/{S}bk"), 1):
        records = [rc for rc in block.findall(S + "rc") if rc.get("t") in rich_types]
        if len(records) != 1:
            continue
        offset = _index(records[0].get("v"))
        if not 0 <= offset < len(future):
            continue
        index = future[offset].find(".//" + RICH + "rvb")
        rich_id = _index(index.get("i")) if index is not None else -1
        if not 0 <= rich_id < len(values):
            continue
        value = values[rich_id]
        key = image_keys.get(_index(value.get("s")))
        fields = value.findall(RICH + "v")
        if key is None or key >= len(fields):
            continue
        link_index = _index(fields[key].text)
        if 0 <= link_index < len(link_ids):
            image = media.get(link_ids[link_index])
            if image and image[1].endswith("/image"):
                paths[vm] = image[0]
    return paths


def worksheet_cell_image_paths(archive, sheet_name, column_letter, min_row, max_row):
    """Yield (row, part). A missing part denotes a referenced image that needs attention."""
    workbook_part = "xl/workbook.xml"
    rels = relationships(archive, workbook_part)
    wps_part = _part_by_type(rels, "cellImage") or "xl/cellimages.xml"
    workbook = ET.fromstring(archive.read(workbook_part))
    sheet = next((node for node in workbook.findall(f"{S}sheets/{S}sheet") if node.get("name") == sheet_name), None)
    relation = rels.get(sheet.get(RID)) if sheet is not None else None
    if not relation or not relation[1].endswith("/worksheet"):
        return
    cells = ET.fromstring(archive.read(relation[0]))
    excel_cells, wps_cells = {}, {}
    coordinate = re.compile(column_letter + r"([1-9][0-9]{0,6})")
    for cell in cells.iter(S + "c"):
        match = coordinate.fullmatch(cell.get("r", ""))
        if not match or not min_row <= (row := int(match[1])) <= max_row:
            continue
        formula = (cell.findtext(S + "f") or cell.findtext(S + "v") or "").strip()
        if re.match(r"^=?(?:_xlfn\.)?DISPIMG\s*\(", formula, re.I):
            ref = DISPIMG.fullmatch(formula)
            wps_cells[row] = ref[1] if ref else None
        elif cell.get("vm"):
            excel_cells[row] = _index(cell.get("vm"))
    if excel_cells:
        try:
            paths = _excel_image_paths(archive, rels)
        except ET.ParseError:
            paths = {}
        for row, vm in excel_cells.items():
            yield row, paths.get(vm)
    if wps_cells:
        try:
            candidates = cell_image_candidates(archive, set(wps_cells.values()) - {None}, wps_part)
        except ET.ParseError:
            candidates = {}
        for row, name in wps_cells.items():
            paths = candidates.get(name, [])
            yield row, paths[0] if len(paths) == 1 else None
