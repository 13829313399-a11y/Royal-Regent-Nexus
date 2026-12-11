"""Change the font color of inserted XLSX rows without rebuilding their styles."""
from copy import deepcopy

from lxml import etree as ET
from openpyxl.utils.cell import coordinate_to_tuple

from .order_workbook_compat import MAIN, NS


BUZZBEE_NEW_ROW_COLOR = "FF271CFA"


class RowFontColor:
    def __init__(self, styles, color):
        self.color = color
        self.fonts = styles.find("m:fonts", NS)
        self.formats = styles.find("m:cellXfs", NS)
        self.colored_fonts = {}
        self.colored_formats = {}

    def apply(self, sheet, row):
        row_style = row.get("s")
        column_styles = [(int(col.get("min")), int(col.get("max")), col.get("style"))
                         for col in sheet.findall("m:cols/m:col[@style]", NS)]
        for cell in row.findall("m:c", NS):
            style = cell.get("s", row_style)
            if style is None and column_styles:
                _, column = coordinate_to_tuple(cell.get("r"))
                style = next((s for first, last, s in column_styles if first <= column <= last), None)
            cell.set("s", self._colored_format(int(style or "0")))

    def _colored_format(self, style_id):
        if style_id not in self.colored_formats:
            cell_format = self.formats[style_id]
            font_id = int(cell_format.get("fontId", "0"))
            colored_font_id = self._colored_font(font_id)
            colored_style_id = style_id
            if colored_font_id != font_id or cell_format.get("applyFont") == "0":
                colored_format = deepcopy(cell_format)
                colored_format.attrib.update({"fontId": str(colored_font_id), "applyFont": "1"})
                colored_style_id = len(self.formats)
                self.formats.append(colored_format)
                self.formats.set("count", str(len(self.formats)))
            self.colored_formats[style_id] = str(colored_style_id)
        return self.colored_formats[style_id]

    def _colored_font(self, font_id):
        if font_id not in self.colored_fonts:
            font = self.fonts[font_id]
            color = font.find("m:color", NS)
            colored_font_id = font_id
            if color is None or dict(color.attrib) != {"rgb": self.color}:
                colored_font = deepcopy(font)
                color = colored_font.find("m:color", NS)
                if color is None:
                    color = ET.SubElement(colored_font, f"{{{MAIN}}}color")
                color.attrib.clear()
                color.set("rgb", self.color)
                colored_font_id = len(self.fonts)
                self.fonts.append(colored_font)
                self.fonts.set("count", str(len(self.fonts)))
            self.colored_fonts[font_id] = colored_font_id
        return self.colored_fonts[font_id]
