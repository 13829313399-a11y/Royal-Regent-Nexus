"""Download-only conversion. No customer lookup, archive, ledger or warehouse mutation."""
from datetime import date
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.huakang_b_justplay import ITEM, MAIN, SECTIONS, SUMMARY, details, is_jp, label, native_sheets


def export_heyuan(content: bytes, filename: str) -> bytes:
    from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS, MAX_IMPORT_ROWS, _b_item_header
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(info.file_size for info in archive.infolist()) > 200 * 1024**2:
                raise HTTPException(422, "排期解压后超过 200MB 限制")
        source = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = source.worksheets
            if len(sheets) <= 24 and not any(label(sheet.title) == MAIN for sheet in sheets) and any(
                sheet.sheet_state == "visible" and sheet.title.casefold() == "item表"
                and _b_item_header(sheet.title, list(sheet.iter_rows(
                    min_row=1, max_row=4, max_col=64, values_only=True)))
                for sheet in sheets
            ):
                raise HTTPException(422, "文件已有 ITEM 表，无需转换。请选择 Justplay 原表")
            tables = native_sheets(source, include_history=True)
        finally:
            source.close()
    except (BadZipFile, KeyError, ValueError, OSError) as exc:
        raise HTTPException(422, "无法读取 Justplay 原表，请使用完整的 .xlsx 文件") from exc

    sections = [(name, raw[2] if len(raw) > 2 else (), list(details(name, raw, epoch)))
                for name, raw, epoch in tables]
    total = sum(len(rows) for _, _, rows in sections)
    if not sections[0][2]:
        raise HTTPException(422, "「华康B」页没有排货明细，请核对原表")
    if total + 8 > B_SCHEDULE_SCAN_ROWS or sum(len(rows) for name, _, rows in sections
                                               if name != "华康B已验货") > MAX_IMPORT_ROWS:
        raise HTTPException(422, "明细超过统一排期可回读范围，请分批导出")

    report_name = "华康B Justplay" if is_jp(tables) else "华康B"
    book = Workbook(write_only=True)
    book.epoch = source.epoch
    styles = {}
    positions = {}

    def cells(sheet, values, fill="EFF8F1", *, formulas=(), bold=False, height=None):
        positions[sheet] = positions.get(sheet, 0) + 1
        if height:
            sheet.row_dimensions[positions[sheet]].height = height
        row = []
        for col, value in enumerate(values, 1):
            cell = WriteOnlyCell(sheet, value=value)
            # Only formulas generated below may execute. Treat even '=' prefixed PO text as data.
            if isinstance(value, str) and col not in formulas:
                cell.data_type = "s"
            fmt = "yyyy-mm-dd" if isinstance(value, date) else "General"
            if col in formulas:
                fmt = "#,##0.00##"
            background = "FFE6AB" if sheet.title == "接单表" and positions[sheet] == 1 and col == 16 else fill
            key = (background, bold, fmt)
            if key not in styles:
                cell.font = Font(name="Microsoft YaHei", size=10, bold=bold,
                                 color="FFFFFF" if background in {"183656", "234A70"} else "173C55")
                cell.fill = PatternFill("solid", fgColor=background)
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                cell.number_format = fmt
                styles[key] = cell._style
            cell._style = styles[key]
            row.append(cell)
        sheet.append(row)

    def table(title, headers, subtitle, *, prices=False):
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "C4"
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.sheet_properties.tabColor = "167F73" if title == "ITEM表" else "234A70"
        sheet.sheet_format.defaultRowHeight = 31
        for index, header in enumerate(headers, 1):
            width = 36 if header in {"备注", "订单备注", "产品中文名称", "产品名称", "资料提醒"} else (
                25 if header in {"合同", "Contract No.", "P/O#:", "客PO", "客名", "子货号", "SO#/Reference"} else 16)
            sheet.column_dimensions[get_column_letter(index)].width = 24 if index == 1 else width
        sheet.merged_cells.add("A1:H1")
        sheet.merged_cells.add("A2:M2")
        heading = [f"{title} ｜ {report_name} · 河源业务统一排期"] + [None] * (len(headers) - 1)
        if prices:
            heading[13] = "汇率（港币/美元）"
            sheet.merged_cells.add("N1:O1")
            if title == "正单评审表":
                heading[15] = '=IF(接单表!P1="","",接单表!P1)'
        cells(sheet, heading, "183656", bold=True, formulas=(16,) if prices else (), height=29)
        cells(sheet, [subtitle], "E4EEF6", height=24)
        cells(sheet, headers, "234A70", bold=True, height=35)
        return sheet

    tip = "港币单价取原货价，金额取原产值（万）× 10,000。在接单表 P1 输入汇率后自动换算美元。"
    summaries = [table(name, SUMMARY, tip, prices=True) for name in ("接单表", "正单评审表")]
    item = table("ITEM表", ITEM, "按原接单类型分区。验货日期取行Q期，客要求走货期取截数期。走货另行确认。")
    output_row = 3
    warnings = []
    for name, headers, records in sections:
        trace = table("原始_" + name, ["来源工作表", "原表行号", "验货状态",
                      *[h or "原表" + get_column_letter(i) + "列" for i, h in enumerate(headers, 1)], "资料提醒"],
                      "仅保留原表明细值，汇总行不重复计数。原表行号用于回查。")
        output_row += 1
        for sheet in [*summaries, item]:
            cells(sheet, [SECTIONS[name]], "FFE6AB", bold=True)
        for detail in records:
            output_row += 1
            fill = "F1F8F2" if output_row % 2 else "E7F3EB"
            if detail.issues:
                warnings.extend((detail.number, detail.item[4], issue) for issue in detail.issues)
            cells(trace, [name, detail.number, detail.item[34], *detail.raw, "；".join(detail.issues)], fill)
            cells(item, detail.item, fill)
            summary = detail.summary()
            for idx, letter in ((15, "N"), (16, "O")):
                ref = f"{letter}{output_row}"
                summary[idx] = f'=IF(AND(ISNUMBER($P$1),$P$1>0,ISNUMBER({ref})),{ref}/$P$1,"")'
            for sheet in summaries:
                cells(sheet, summary, fill, formulas=(16, 17))
        trace.auto_filter.ref = f"A3:{get_column_letter(len(headers)+4)}{3+len(records)}"
    for sheet in [*summaries, item]:
        cells(sheet, ["已走货订单（待另行确认）"], "FFE6AB", bold=True)
        sheet.auto_filter.ref = f"A3:{'AS' if sheet == item else 'AA'}{output_row+1}"
    guide = book.create_sheet("映射说明")
    guide.freeze_panes = "A2"
    guide.sheet_format.defaultRowHeight = 30
    for key, width in zip("ABC", (22, 26, 84)):
        guide.column_dimensions[key].width = width
    cells(guide, ["华康B · 来源核对", "明细行数", "说明"], "183656", bold=True)
    cells(guide, ["原表", total, filename])
    for name, _, records in sections:
        cells(guide, [name, len(records), "仅归属明确的在排正单可确认入账" if name == MAIN else "分区保留，不新增在排正单"])
    cells(guide, ["订单编号", "SO#/Reference", "合同、客 PO 与原表订单编号分别保留，完整子货号另列。"])
    cells(guide, ["日期", "行Q期 / 截数期", "分别对应验货日期和客要求走货期。原表出货日期不代表已走货。"])
    cells(guide, ["华康B 原表行号", "订单编号", f"正单核对提醒（{len(warnings)} 项，保留原值）"], "234A70", bold=True)
    for warning in warnings:
        cells(guide, warning, "FFF4D8")
    result = BytesIO()
    book.save(result)
    return result.getvalue()
