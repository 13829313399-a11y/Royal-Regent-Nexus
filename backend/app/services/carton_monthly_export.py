"""Monthly ledger workbooks from one live read or a signed submission."""
from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import re

from fastapi import HTTPException
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.services import carton_monthly_settlement as monthly
from app.services.carton_supplier_portal import _excel_text
from app.services.identity_catalog import FACTORIES


SUPPLIER_COLUMNS = ("kind", "document_no", "acceptance_date", "customer_key", "customer_name", "contract_no",
    "item_no", "packaging_type", "paper_quality", "specification", "quantity", "unit", "unit_price", "amount", "issues")


def workbook(data, rows, title):
    book = Workbook()
    summary = book.active
    summary.title = "月度汇总"
    detail = book.create_sheet("逐笔对账明细")

    def append(sheet, values):
        sheet.append([_excel_text(v) if isinstance(v, str) else v for v in values])

    def numeric(value, *, deduct=False):
        if value is None:
            return None
        number = Decimal(str(value))
        return -number if deduct else number

    def amounts(label, lines):
        totals = monthly._totals(lines)
        append(summary, [label, *(numeric(totals[k]) for k in ("inbound", "returns", "refunds", "net", "verified_net")),
                         totals["pending_price_lines"]])

    append(summary, [title, data["as_of"]])
    append(summary, ["厂区", FACTORIES.get(data["factory_id"], "未识别厂区"), "供应商", data["supplier_name"], "月份", data["period"], "币种", data["currency"]])
    append(summary, ["应结净额＝有效收料货款－已确认退货贷项＋已确认现金退款。已冲销收料排除；金额空白表示待核实。"])
    if data.get("confirmed_at"):
        append(summary, ["确认时间", data["confirmed_at"]])
    append(summary, ["范围", "收料货款", "退货贷项", "现金退款", "应结净额", "已核实小计", "待核行数"])
    amounts("本次导出合计", rows)
    for label, key in (("按客户", "customer_key"), ("按纸品", "packaging_type")):
        groups = defaultdict(list)
        for row in rows:
            groups[row.get(key) or ""].append(row)
        for name, group in sorted(groups.items()):
            display = group[0].get("customer_name") if key == "customer_key" else name
            amounts(f"{label} · {display or '未填写'}", group)
    append(summary, ["业务类型", "单位", "数量合计", "原币金额"])
    units = defaultdict(list)
    kinds = {"RECEIPT": "验收送货", "RETURN": "退货贷项", "RETURN_REFUND": "现金退款"}
    for row in rows:
        units[(row["kind"], row.get("unit") or "未填写")].append(row)
    for (kind, unit), group in sorted(units.items()):
        is_return = kind == "RETURN"
        quantity = sum(Decimal(str(row["quantity"])) for row in group)
        append(summary, [kinds[kind], unit, numeric(quantity, deduct=is_return),
                         numeric(monthly._sum(group), deduct=is_return)])
    append(detail, ["类型", "单号", "验收/交接日", "客户", "合同号", "货号", "纸品", "纸质", "规格",
                    "数量", "单位", "结算单价", "结算金额", "币种", "状态/异常提示"])
    for row in rows:
        is_return = row["kind"] == "RETURN"
        append(detail, [kinds[row["kind"]], *(row.get(key) for key in ("document_no", "acceptance_date", "customer_name",
                "contract_no", "item_no", "packaging_type", "paper_quality", "specification")), numeric(row["quantity"], deduct=is_return),
                row.get("unit"), numeric(row["unit_price"]), numeric(row["amount"], deduct=is_return), data["currency"],
                "；".join(row.get("issues", [])) or ("待核价" if row["amount"] is None else "已核实")])
    for sheet in (summary, detail):
        sheet.freeze_panes = "B2"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="17655B")
        for index in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(index)].width = 28 if index in (1, 2, 15) else 16
    detail.auto_filter.ref = detail.dimensions
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def stable_archive(content, confirmed_at):
    # ZIP entries and the XLSX generator's modification date otherwise use download time.
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    when = datetime.fromisoformat(confirmed_at)
    if when.tzinfo is None:
        when = when.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    output = BytesIO()
    with ZipFile(BytesIO(content)) as original, ZipFile(output, "w") as stable:
        for name in original.namelist():
            value = original.read(name)
            if name == "docProps/core.xml":
                value = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*", lambda m: m[1]+stamp, value)
            stable.writestr(ZipInfo(name), value, compress_type=ZIP_DEFLATED)
    return output.getvalue()


def export(factory, period, currency, scope, version, customer_key, search, *, external):
    customer_key, search = customer_key.strip(), search.strip().casefold()
    if (scope == "FILTERED") != bool(customer_key or search) or (version is not None and scope != "CONFIRMED"):
        raise HTTPException(422, "筛选范围、版次与导出类型不一致")
    data = monthly.read_workspace(factory, period, currency, confirmed=scope == "CONFIRMED", version=version)
    rows = data["lines"]
    if external:
        rows = data["supplier_lines"] if scope == "CONFIRMED" else [monthly.supplier_line(row) for row in rows]
        rows = [{key: row.get(key) for key in SUPPLIER_COLUMNS} for row in rows]
    if scope == "FILTERED":
        rows = [row for row in rows if (not customer_key or row.get("customer_key") == customer_key)
                and any(search in str(row.get(k) or "").casefold() for k in ("document_no","item_no","customer_name","contract_no"))]
    title = ("已确认第 %s 版" % data["version"] if scope == "CONFIRMED" else
             "筛选明细（不代表全月确认）" if scope == "FILTERED" else "实时账本")
    caption = title
    if scope == "CONFIRMED":
        caption += " · 确认于 " + data["confirmed_at"].replace("T", " ")[:16]
    content = workbook(data, rows, caption + " · 截至 " + data["as_of"])
    if scope == "CONFIRMED":
        content = stable_archive(content, data["confirmed_at"])
    filename = quote(f"{factory}-{period}-{data['currency']}-{title}.xlsx")
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''" + filename, "Cache-Control": "no-store"})
