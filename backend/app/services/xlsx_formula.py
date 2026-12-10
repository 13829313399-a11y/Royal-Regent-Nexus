"""Save numeric results alongside editable formulas in generated XLSX files."""

from io import BytesIO
from zipfile import ZipFile

from lxml import etree
from openpyxl.compat import safe_string
from openpyxl.xml.constants import SHEET_MAIN_NS


def save_with_formula_results(workbook, sheet, results: dict[str, int | float]) -> bytes:
    source = BytesIO()
    workbook.save(source)
    if not results:
        return source.getvalue()

    worksheet_path = sheet.path.lstrip('/')
    output = BytesIO()
    tag = f'{{{SHEET_MAIN_NS}}}'
    with ZipFile(source) as original, ZipFile(output, 'w') as exported:
        for part in original.infolist():
            content = original.read(part)
            if part.filename == worksheet_path:
                worksheet = etree.fromstring(content, parser=etree.XMLParser(resolve_entities=False, no_network=True))
                for cell in worksheet.iter(f'{tag}c'):
                    coordinate = cell.get('r')
                    if coordinate not in results or cell.find(f'{tag}f') is None:
                        continue
                    value = cell.find(f'{tag}v')
                    if value is None:
                        value = etree.SubElement(cell, f'{tag}v')
                    value.text = safe_string(results[coordinate])
                content = etree.tostring(worksheet)
            exported.writestr(part, content)
    return output.getvalue()
