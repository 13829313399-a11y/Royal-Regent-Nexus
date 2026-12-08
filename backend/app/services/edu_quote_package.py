"""Assemble the reviewed EDU customer tabs with the exact uploaded internal version."""
from io import BytesIO
from contextlib import ExitStack, closing
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from app.services.edu_bom_originals import embed_originals, read_originals
from app.services.internal_quote_import import _validate_ooxml
from app.services.internal_quote_excel import _copy_attachment_worksheet, _unique_sheet_title


def edu_quote_package(internal_file, customer_file):
    for data in (internal_file, customer_file):
        _validate_ooxml(data)
    try:
        with ExitStack() as stack:
            internal, customer = [stack.enter_context(closing(load_workbook(BytesIO(data), keep_links=False)))
                                  for data in (internal_file, customer_file)]
            if not {'总表', 'BOM'}.issubset(customer.sheetnames):
                raise ValueError("EDU 客表缺少总表或 BOM")
            cover = customer['总表']
            if not all(cover[cell].data_type == 'f' for cell in ('B14', 'C14', 'D14')):
                raise ValueError("EDU 三档报价缺少内部公式")
            originals = read_originals(internal_file, internal)
            used = {name.casefold() for name in internal.sheetnames}
            renamed = {name: _unique_sheet_title('EDU 报客' + name, used) for name in ('总表', 'BOM')}
            for index, name in enumerate(renamed):
                sheet = customer[name]
                if sheet.max_row > 500 or sheet.max_column > 100:
                    raise ValueError("EDU 客表超出模板范围")
                new = internal.create_sheet(renamed[name], index)
                _copy_attachment_worksheet(sheet, new, renamed)
            internal.active = 0
            internal.calculation.fullCalcOnLoad = True
            internal.calculation.calcMode = 'auto'
            out = BytesIO()
            internal.save(out)
            return embed_originals(out.getvalue(), originals)
    except (KeyError, BadZipFile, ParseError, InvalidFileException, OSError, IndexError) as error:
        raise ValueError("无法合并 EDU 工作簿，请重新导入有效的内部报价和客表") from error
