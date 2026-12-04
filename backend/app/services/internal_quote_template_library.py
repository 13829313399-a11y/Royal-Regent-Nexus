from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from app.services.internal_quote import SECTION_NAMES
from app.services.internal_quote_import import IMPORT_TYPE_DEPARTMENTS
from app.services.internal_quote_templates import build_internal_quote_download_template, internal_quote_template_filename


def template_catalog() -> list[dict[str, str]]:
    titles = {
        "mold": "工模报价单", "hardware": "五金报价单", "auxiliary": "辅助材料／外购件报价单",
        "molding": "注塑及吹气报价单", "painting": "同系列喷油报价单", "slush": "搪胶报价单",
        "electronic": "电子报价单", "sewing": "车缝报价单", "hair": "车发报价单", "assembly": "生产排拉工序表",
    }
    return [
        {
            "import_type": kind,
            "department": IMPORT_TYPE_DEPARTMENTS[kind],
            "department_name": SECTION_NAMES[IMPORT_TYPE_DEPARTMENTS[kind]],
            "title": title,
            "note": {"painting": "单款也可用，含 Panton号", "mold": "展兴工模报价格式"}.get(kind, ""),
            "file_name": internal_quote_template_filename(kind, series_painting=True),
        }
        for kind, title in titles.items()
    ]


def build_template_bundle() -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for item in template_catalog():
            data, name = build_internal_quote_download_template(item["import_type"])
            archive.writestr(f"{item['department_name']}/{name}", data)
    return output.getvalue()
