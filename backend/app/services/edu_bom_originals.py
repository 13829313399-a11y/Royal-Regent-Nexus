"""Embed the two original EDU workbooks as Excel attachments on a dedicated worksheet."""
from io import BytesIO
import re
from pathlib import PurePosixPath
from posixpath import dirname, join, normpath
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as ET

from PIL import Image, ImageDraw

SHEET = "EDU 客户原件"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
MIMES = {".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12"}


def add_originals_sheet(book, files):
    page = book.create_sheet(SHEET)
    page["A1"] = "双击左侧图标打开客户原始工作簿"
    page.column_dimensions["A"].width = 15
    page.column_dimensions["B"].width = 68
    for i, (name, _) in enumerate(files):
        page.cell(3 + 4 * i, 2, name).data_type = "s"


def _relationships_path(part):
    path = PurePosixPath(part)
    return str(path.parent / "_rels" / (path.name + ".rels"))


def _related_part(archive, part, relationship_id):
    relationships = ET.fromstring(archive.read(_relationships_path(part)))
    relation = next((r for r in relationships if r.get("Id") == relationship_id), None)
    if relation is None or relation.get("TargetMode") == "External":
        raise ValueError("EDU 客户原件关联不完整，请重新输出内部报价")
    target = relation.get("Target", "")
    return normpath(target.lstrip("/") if target.startswith("/") else join(dirname(part), target))


def _originals_sheet_path(archive, title=SHEET):
    sheets = ET.fromstring(archive.read("xl/workbook.xml")).findall(f".//{{{MAIN}}}sheet")
    sheet = next(s for s in sheets if s.get("name") == title)
    return _related_part(archive, "xl/workbook.xml", sheet.get(f"{{{REL}}}id"))


def read_originals(content, book):
    if SHEET not in book.sheetnames or book[SHEET]["A1"].value != "双击左侧图标打开客户原始工作簿":
        return []
    with ZipFile(BytesIO(content)) as archive:
        page = book[SHEET]
        sheet_path = _originals_sheet_path(archive)
        xml = ET.fromstring(archive.read(sheet_path))
        # Excel may rename embedding parts on Save As and emit both Choice and Fallback for one icon.
        parts = list(dict.fromkeys(_related_part(archive, sheet_path, node.get(f"{{{REL}}}id"))
                                  for node in xml.iter(f"{{{MAIN}}}oleObject")))
        if len(parts) != 2 or any(not path.startswith("xl/embeddings/") for path in parts):
            raise ValueError("EDU 客户原件页缺少两份完整工作簿，请重新输出内部报价")
        files = []
        for i, path in enumerate(parts):
            name = page.cell(3 + 4 * i, 2).value
            if not isinstance(name, str) or PurePosixPath(name).suffix.lower() not in MIMES:
                raise ValueError("EDU 客户原件缺少文件名称，请重新输出内部报价")
            files.append((name, archive.read(path)))
        return files


def _icon():
    picture = Image.new("RGB", (78, 38), "#16704b")
    ImageDraw.Draw(picture).text((20, 10), "Excel", fill="white")
    image = BytesIO()
    picture.save(image, format="PNG")
    return image.getvalue()


def embed_originals(content, files):
    return embed_original_pages(content, [(SHEET, files)] if files else [])


def embed_original_pages(content, pages):
    """Wire all source worksheets in one ZIP pass, including multi-product exports."""
    if not pages:
        return content
    out = BytesIO()
    with ZipFile(BytesIO(content)) as src, ZipFile(out, "w", ZIP_DEFLATED) as dst:
        types = ET.fromstring(src.read("[Content_Types].xml"))
        ET.SubElement(types, f"{{{TYPES}}}Override", PartName="/xl/media/edu-files.png", ContentType="image/png")
        dst.writestr("xl/media/edu-files.png", _icon())
        replaced = {"[Content_Types].xml"}
        # Excel requires unique shape IDs across all VML parts, including worksheet comments.
        maximum_shape = max((int(value) for part in src.namelist() if part.lower().endswith(".vml")
                             for value in re.findall(rb'_x0000_s([0-9]+)', src.read(part))), default=0)
        # DrawingML pictures may acquire a VML shape block when desktop Excel opens the file.
        # Reserve a block for every existing sheet and drawing before assigning our objects.
        drawing_parts = [p for p in src.namelist() if p.startswith(("xl/worksheets/", "xl/drawings/"))
                         and p.endswith((".xml", ".vml")) and "/_rels/" not in p]
        first_group = max(maximum_shape // 1024, len(drawing_parts)) + 1
        for index, (title, files) in enumerate(pages, first_group):
            path = _originals_sheet_path(src, title)
            _write_original_page(src, dst, path, files, types, index)
            replaced.update((path, _relationships_path(path)))
        dst.writestr("[Content_Types].xml", ET.tostring(types, encoding="utf-8", xml_declaration=True))
        for part in src.namelist():
            if part not in replaced:
                dst.writestr(part, src.read(part))
    return out.getvalue()


def _write_original_page(src, dst, path, files, types, index):
    prefix = f"edu-files-{index}"
    rel_path = _relationships_path(path)
    worksheet = ET.fromstring(src.read(path))
    rels = ET.Element("Relationships", xmlns=PKG)
    ET.SubElement(rels, "Relationship", Id="drawing", Type=REL+"/vmlDrawing", Target=f"../drawings/{prefix}.vml")
    ET.SubElement(worksheet, f"{{{MAIN}}}legacyDrawing", {f"{{{REL}}}id": "drawing"})
    objects = ET.SubElement(worksheet, f"{{{MAIN}}}oleObjects")
    shapes = []
    for i, (name, data) in enumerate(files):
        ext = PurePosixPath(name).suffix.lower()
        obj_id, shape = f"file{i}", index * 1024 + 1 + i
        part = f"xl/embeddings/{prefix}-{i}{ext}"
        relationship = "oleObject" if ext == ".xls" else "package"
        ET.SubElement(rels, "Relationship", Id=obj_id, Type=REL+"/"+relationship, Target="../"+part[3:])
        ET.SubElement(types, f"{{{TYPES}}}Override", PartName="/"+part, ContentType=MIMES[ext])
        ET.SubElement(objects, f"{{{MAIN}}}oleObject", {"progId": {".xls": "Excel.Sheet.8", ".xlsx": "Excel.Sheet.12", ".xlsm": "Excel.SheetMacroEnabled.12"}[ext],
                      "dvAspect": "DVASPECT_ICON", "shapeId": str(shape), f"{{{REL}}}id": obj_id})
        row = 2 + 4*i
        shapes.append(f'<v:shape id="_x0000_s{shape}" type="#_x0000_t75" style="position:absolute;margin-left:3pt;margin-top:{row*15}pt;width:60pt;height:30pt" o:ole="">'
                      f'<v:imagedata o:relid="icon"/><x:ClientData ObjectType="Pict"><x:Anchor>0,4,{row},0,0,84,{row+2},0</x:Anchor>'
                      '<x:CF>Pict</x:CF><x:AutoPict/></x:ClientData></v:shape>')
        dst.writestr(part, data)
    ET.SubElement(types, f"{{{TYPES}}}Override", PartName=f"/xl/drawings/{prefix}.vml", ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing")
    vml = ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:x="urn:schemas-microsoft-com:office:excel">'
           f'<o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="{index}"/></o:shapelayout>'
           '<v:shapetype id="_x0000_t75" coordsize="21600,21600" o:spt="75" o:preferrelative="t" filled="f" stroked="f"><v:path o:connecttype="rect"/></v:shapetype>'
           + "".join(shapes) + "</xml>")
    dst.writestr(f"xl/drawings/{prefix}.vml", vml)
    image_rels = ET.Element("Relationships", xmlns=PKG)
    ET.SubElement(image_rels, "Relationship", Id="icon", Type=REL+"/image", Target="../media/edu-files.png")
    dst.writestr(f"xl/drawings/_rels/{prefix}.vml.rels", ET.tostring(image_rels))
    for key, root in ((rel_path, rels), (path, worksheet)):
        dst.writestr(key, ET.tostring(root, encoding="utf-8", xml_declaration=True))
