"""Versioned exchange workbook and warehouse order intake. No legacy schedule reader."""

import hashlib
import math
import re
from collections import defaultdict
from datetime import date, datetime
from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.page import PageMargins
from sqlalchemy import select

from app.models.injection_center import Master

from .core_pull import UNKNOWN, apply_requirement, rating_code
from .engine import amount, ordered, plan, require, words

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LABELS = {
    "machine": "机台",
    "workshop": "车间",
    "rank": "机序",
    "status": "状态",
    "mold": "工模",
    "tool": "实物模具",
    "name": "工模名称",
    "bill": "单号",
    "sku": "货号",
    "pieces": "件数",
    "sets": "套数",
    "qty": "需啤数",
    "day": "白班",
    "night": "夜班",
    "done": "已啤数",
    "left": "欠数",
    "target": "计划日目标",
    "rating": "机安",
    "coreRequirement": "抽芯要求",
    "kind": "机型",
    "arm": "机械手",
    "fixture": "夹具",
    "screw": "螺杆",
    "color": "颜色",
    "powder": "色粉号",
    "material": "用料",
    "water": "水口比例",
    "weight": "整啤净重(g)",
    "gross": "整啤毛重(g)",
    "kg": "剩余用料(kg)",
    "price": "单价/啤",
    "value": "剩余产值",
    "ordered": "下单日期",
    "due": "交货日期",
    "change": "转模转色",
    "setup": "准备分钟",
    "start": "开工",
    "end": "完工",
    "stock": "预计入库",
    "late": "迟期(天)",
    "warehouse": "仓库",
    "note": "备注",
    "source": "来源",
    "id": "明细编号",
    "handDay": "白班手写",
    "handNight": "夜班手写",
    "sign": "登记人",
    "handNote": "现场备注",
}
# Machine, line identity and production history cannot be edited through Excel.
EDITABLE = {
    "due",
    "target",
    "note",
    "color",
    "powder",
    "material",
    "weight",
    "price",
    "warehouse",
    "qty",
    "pieces",
    "sets",
    "ordered",
}
MAIN = [
    "id",
    "machine",
    "rank",
    "bill",
    "sku",
    "mold",
    "tool",
    "name",
    "pieces",
    "sets",
    "qty",
    "done",
    "left",
    "target",
    "color",
    "powder",
    "material",
    "weight",
    "kg",
    "price",
    "value",
    "ordered",
    "due",
    "start",
    "end",
    "stock",
    "late",
    "note",
    "status",
    "rating",
    "warehouse",
    "source",
]


def txt(x):
    return "" if x is None else str(x).strip()


def day_text(x):
    if isinstance(x, datetime):
        return x.date().isoformat()
    if not x:
        return ""
    return date.fromisoformat(txt(x)).isoformat()


def number(x, required=False, integer=False):
    if x is None or txt(x) == "":
        require(not required, "缺少数量或日产量")
        return None
    n = float(txt(x).replace(",", ""))
    require(
        math.isfinite(n)
        and n >= 0
        and n <= 1_000_000_000
        and (not integer or n.is_integer())
        and (not required or n > 0),
        "数量或单位有误",
    )
    return int(n) if integer else n


def load(raw, values=False):
    with ZipFile(BytesIO(raw)) as archive:
        require(
            len(archive.infolist()) < 600
            and sum(i.file_size for i in archive.infolist()) < 90_000_000,
            "工作簿过大，请拆分",
        )
    return load_workbook(
        BytesIO(raw), read_only=True, data_only=values, keep_links=False
    )


def masters(book, source):
    """Source data by field, retaining multiple variants for explicit resolution."""
    rows = defaultdict(lambda: defaultdict(list))

    def add(k, c, x):
        if x not in (None, "", "#N/A", "#REF!", "#VALUE!") and x not in rows[k][c]:
            rows[k][c].append(x)

    for row in book["机安"].iter_rows(min_row=2, max_col=16, values_only=True):
        k = txt(row[0]).upper()
        if not k:
            continue
        for c, i in {
            "name": 1,
            "rating": 6,
            "arm": 7,
            "fixture": 8,
            "limits": 14,
        }.items():
            add(k, c, txt(row[i]))
    for row in book["单价"].iter_rows(min_row=3, max_col=26, values_only=True):
        k = txt(row[4]).upper()
        if not k:
            continue
        for c, i in {"material": 10, "weight": 15, "target": 22, "price": 25}.items():
            x = row[i]
            if c == "material":
                add(k, c, txt(x))
            elif isinstance(x, (float, int)) and x >= 0 and (x or c == "price"):
                add(k, c, x)
    return {k: {"fields": dict(v), "source": source} for k, v in rows.items()}


def warehouse(raw):
    wb = load(raw, True)
    try:
        sheet = wb.worksheets[0]
        require((sheet.max_row or 0) < 10000, "单据过长")
        grid = list(sheet.iter_rows(max_col=18, values_only=True))
    finally:
        wb.close()

    def clean(x):
        return re.sub(r"\s+", "", txt(x))

    require(
        len(grid) >= 4 and clean(grid[0][0]) == "啤机部生产啤货表",
        "请选择《啤机部生产啤货表》或四厂标准工作簿",
    )

    def caption(name):
        for row in [grid[1], *grid[-5:]]:
            for i, x in enumerate(row):
                if clean(x).startswith(name):
                    return clean(x)[len(name) :].lstrip(":：") or txt(row[i + 1])
        return ""

    bill = caption("单号")
    due = day_text(caption("交货日期"))
    cols = {clean(x): i for i, x in enumerate(grid[2])}
    names = {
        "sku": "款号",
        "mold": "模具编号",
        "name": "工模名称",
        "pieces": "数量",
        "sets": "总套数",
        "qty": "啤数",
        "color": "颜色",
        "powder": "色粉号",
        "material": "用料名称",
        "target": "模具日产量",
        "gross": "整啤毛重",
        "weight": "整啤净重",
        "water": "水口比例",
        "note": "备注",
    }
    require(bill and set(names.values()) <= cols.keys(), "单号或表头缺失，请核对模板")
    rows = []
    special = next(
        (txt(x) for line in grid[-5:] for x in line if txt(x).startswith("特别注明")),
        "",
    )
    for n, line in enumerate(grid[3:], 4):
        if clean(line[1]) == "备注" or clean(line[1]).startswith("下单日期"):
            break
        if not any(txt(x) for x in line):
            continue
        r = {c: line[cols[label]] for c, label in names.items()}
        require(txt(r["mold"]), f"第 {n} 行缺少模号")
        for c, v in r.items():
            if c in {"pieces", "sets", "qty", "target", "gross", "weight", "water"}:
                r[c] = number(v, c == "qty", c in {"pieces", "sets", "qty", "target"})
            else:
                r[c] = txt(v)
        rows.append(
            dict(
                **r,
                bill=bill,
                due=due,
                warehouse=caption("交货地点"),
                ordered=day_text(caption("下单日期")),
                company=caption("公司名称"),
                special=special,
                source=f"仓库单 {bill} · 第 {n} 行",
                row=n,
                urgent=any(
                    word in r["note"] for word in ("移印", "喷油", "电镀", "车衣")
                ),
            )
        )
    require(0 < len(rows) <= 2000, "请核对明细行数")
    return rows


def preview_warehouse(db, f, data, raw):
    rows = warehouse(raw)
    codes = {r["mold"].upper() for r in rows}
    catalog = {
        m.mold: m.data
        for m in db.scalars(
            select(Master).where(Master.factory == f, Master.mold.in_(codes))
        )
    }
    for r in rows:
        m = catalog.get(r["mold"].upper(), {})
        r.update(conflicts={}, master=m.get("source", ""), original=dict(r))
        apply_requirement(r, m)
        for key, values in m.get("fields", {}).items():
            if (
                key
                not in {
                    "rating",
                    "arm",
                    "fixture",
                    "material",
                    "weight",
                    "target",
                    "price",
                    "limits",
                }
                or not values
            ):
                continue
            if key == "rating":
                values = list(dict.fromkeys(rating_code(x) for x in values))
            if r.get(key) in ("", None) and len(values) == 1:
                r[key] = values[0]
            elif r.get(key) not in values:
                r["conflicts"][key] = values
    imported = data.get("imports", {})
    duplicate = (
        hashlib.sha256(raw).hexdigest() in imported
        or rows[0]["bill"] in imported.values()
        or any(
            a.get("bill") == rows[0]["bill"] and not a.get("loan")
            for a in data["orders"].values()
        )
    )
    return {
        "type": "warehouse",
        "rows": rows,
        "duplicate": duplicate,
        "digest": hashlib.sha256(raw).hexdigest(),
    }


def put(sheet, values):
    # Construct literals in one pass. Indexing sheet.max_row on every append is quadratic.
    cells = []
    for value in values:
        cell = Cell(sheet, value=value)
        if cell.data_type == "f":
            cell.data_type = "s"
        cells.append(cell)
    sheet.append(cells)


def finish(wb, title=""):
    for sheet in wb:
        sheet.freeze_panes = "C2"
        sheet.sheet_view.showGridLines = False
        sheet.print_title_rows = "1:1"
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_margins = PageMargins(
            left=0.25, right=0.25, top=0.65, bottom=0.5, header=0.25, footer=0.2
        )
        sheet.oddHeader.center.text = title or sheet.title
        sheet.oddFooter.right.text = "第 &P 页 / 共 &N 页"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="203958")
            cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
            sheet.column_dimensions[cell.column_letter].width = (
                20 if cell.column <= 8 else 17
            )
        sheet.row_dimensions[1].height = 25
        for n, line in enumerate(sheet.iter_rows(min_row=2), 2):
            sheet.row_dimensions[n].height = 32 if title else 22
            for cell in line:
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                if n % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="EFF4FA")
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def export_standard(f, v, data, shots, totals, at, ships):
    wb = Workbook()
    sheet = wb.active
    sheet.title = "排期主表"
    put(sheet, [*[LABELS[k] for k in MAIN], "厂区", "版本", "模板 v1"])
    slots = plan(data, totals, at)
    for n, r in enumerate(ordered(data["orders"]), 2):
        fields = {**r, **slots.get(r["id"], {})}
        put(sheet, [*[fields.get(k) for k in MAIN], f, v, "IC1"])
        for col, formula in {
            "L": "SUMIF(班次明细!A:A,A@,班次明细!D:D)",
            "M": "K@-L@",
            "S": 'IF(R@="","",MAX(0,M@)*R@/1000*1.01)',
            "U": 'IF(T@="","",MAX(0,M@)*T@)',
        }.items():
            sheet[f"{col}{n}"] = "=" + formula.replace("@", str(n))
        for k in EDITABLE:
            sheet.cell(n, MAIN.index(k) + 1).font = Font(color="245DD0")
    tab = wb.create_sheet("班次明细")
    put(
        tab,
        [
            "明细编号",
            "生产日",
            "班次",
            "啤数",
            "录入人",
            "登记时间",
            "备注",
            "报产厂区",
            "流水号",
        ],
    )
    for x in shots:
        put(
            tab,
            [x.line, x.day, x.shift, x.qty, x.actor, x.stamp, x.note, x.factory, x.id],
        )
    tab = wb.create_sheet("机台资料")
    put(
        tab,
        [
            "机台",
            "车间",
            "机安",
            "机型",
            "机械手",
            "限制",
            "禁用料",
            "禁用原因",
            "核准模号",
            "禁用模号",
            "可用时间",
            "抽芯能力",
            "螺杆",
            "夹具",
            "仅限用料",
            "停用",
            "当前实物模具",
            "当前颜色",
            "当前色粉",
            "最近变更人",
            "最近变更时间",
        ],
    )
    for m in data["machines"].values():
        put(
            tab,
            [
                (
                    {True: "有抽芯功能", False: "无抽芯功能"}.get(m.get(k), UNKNOWN)
                    if k == "core"
                    else m.get(k)
                )
                for k in [
                    "id",
                    "workshop",
                    "rating",
                    "kind",
                    "arm",
                    "limits",
                    "ban",
                    "reason",
                    "allow",
                    "forbid",
                    "available",
                    "core",
                    "screw",
                    "fixture",
                    "only",
                    "stopped",
                    "tool",
                    "color",
                    "powder",
                    "changedBy",
                    "changedAt",
                ]
            ],
        )
    tab = wb.create_sheet("工模资料")
    put(
        tab,
        [
            "实物模具",
            "模号",
            "去向",
            "机安",
            "用料",
            "单价",
            "整啤净重",
            "日目标",
            "资料来源",
            "对应明细",
            "核准机台",
            "禁用机台",
            "机械手",
            "夹具",
            "转模分钟",
            "转色分钟",
            "抽芯要求",
            "抽芯依据",
        ],
    )
    # One tool can have several materials, prices or daily targets across its orders.
    known = defaultdict(list)
    for r in data["orders"].values():
        known[r["tool"]].append(r)
    for tool, t in data["tools"].items():

        def machines(key, mold=t["mold"]):
            return "、".join(
                m["id"] for m in data["machines"].values() if mold in words(m.get(key))
            )

        allowed, denied = machines("allow"), machines("forbid")
        for r in known[tool] or [{}]:
            rates = data["rates"].get(rating_code(r.get("rating")), [None, None])
            put(
                tab,
                [
                    tool,
                    t["mold"],
                    t.get("away") or f,
                    *[
                        r.get(k)
                        for k in ("rating", "material", "price", "weight", "target")
                    ],
                    r.get("master") or r.get("source"),
                    r.get("id"),
                    allowed,
                    denied,
                    r.get("arm"),
                    r.get("fixture"),
                    r.get("setup") or rates[0],
                    r.get("wash") or rates[1],
                    r.get("coreRequirement", t.get("coreRequirement", UNKNOWN)),
                    r.get("coreEvidence", t.get("coreEvidence", "")),
                ],
            )
    tab = wb.create_sheet("外发明细")
    put(
        tab,
        [
            "外发编号",
            "发出厂",
            "接收厂",
            "实物模具",
            "状态",
            "明细编号",
            "胶件",
            "单位",
            "应收",
            "已收",
            "预计交回",
            "发出时间",
            "接模时间",
            "发起还模时间",
            "收模时间",
            "分批收货记录",
        ],
    )
    for t in ships:
        for index, item in enumerate(t["items"]):
            put(
                tab,
                [
                    t["id"],
                    t["origin"],
                    t["target"],
                    t["tool"],
                    t["state"],
                    item["line"],
                    item["name"],
                    item["unit"],
                    item["qty"],
                    item["received"],
                    t["due"],
                    t["sent"],
                    t.get("accepted"),
                    t.get("returned"),
                    t.get("arrived"),
                    "\n".join(
                        f"{x['stamp']} · {x['actor']} +{x['qty']}{item['unit']}"
                        for x in t["receipts"]
                        if x["index"] == index
                    ),
                ],
            )
    return finish(wb)


def preview_standard(data, raw, f, v):
    wb = load(raw)
    try:
        require(
            wb.sheetnames
            == ["排期主表", "班次明细", "机台资料", "工模资料", "外发明细"],
            "只支持完整的四厂统一工作簿",
        )
        sheet = wb.worksheets[0]
        require((sheet.max_row or 0) <= 30000, "工作簿过长")
        it = sheet.iter_rows(max_col=len(MAIN) + 3, values_only=True)
        require(
            list(next(it)) == [LABELS[k] for k in MAIN] + ["厂区", "版本", "模板 v1"],
            "标准表列已变动",
        )
        changes = []
        seen = set()
        for line in it:
            if not any(line):
                continue
            require(line[-3:] == (f, v, "IC1"), "厂区或版本不符，请重新导出", 409)
            oid = line[0]
            require(oid in data["orders"] and oid not in seen, "编号重复或不存在")
            seen.add(oid)
            orig = data["orders"][oid]
            require(
                all(
                    txt(line[MAIN.index(k)]) == txt(orig.get(k))
                    for k in ("bill", "mold", "tool", "machine", "sku")
                ),
                "订单身份或机台变动，请在中枢操作",
            )
            for k in sorted(EDITABLE):
                x = line[MAIN.index(k)]
                require(
                    not (isinstance(x, str) and x.startswith("=")),
                    f"可编辑字段不支持公式 · {LABELS[k]}",
                )
                if k in ("qty", "pieces", "sets", "target", "price", "weight"):
                    x = number(x, k == "qty", k not in ("price", "weight"))
                elif k in ("due", "ordered"):
                    x = day_text(x)
                else:
                    x = txt(x)
                old = orig.get(k)
                if old != x and (old not in (None, "") or x not in (None, "")):
                    changes.append(
                        {
                            "id": oid,
                            "bill": orig["bill"],
                            "mold": orig["mold"],
                            "field": k,
                            "old": old,
                            "value": x,
                        }
                    )
        require(seen and seen == data["orders"].keys(), "排期主表缺少明细")
        return {"type": "standard", "rows": changes, "duplicate": False}
    finally:
        wb.close()


def customized(data, totals, period, at, ids, fields, title):
    require(
        0 < len(fields) <= len(LABELS)
        and set(fields) <= LABELS.keys()
        and len(fields) == len(set(fields)),
        "请选择有效字段",
    )
    require(
        ids and len(ids) == len(set(ids)) and set(ids) <= data["orders"].keys(),
        "请重新选择明细",
    )
    wb = Workbook()
    sheet = wb.active
    sheet.title = "排期清单"
    put(sheet, [LABELS[k] for k in fields])
    slots = plan(data, totals, at)
    for oid in ids:
        r = data["orders"][oid]
        fields_row = {
            **r,
            **slots.get(oid, {}),
            **amount(r, totals.get(oid, 0)),
            "workshop": data["machines"].get(r.get("machine"), {}).get("workshop"),
            "day": period.get((oid, "白班")),
            "night": period.get((oid, "夜班")),
        }
        put(sheet, [fields_row.get(k) for k in fields])
    return finish(wb, title)
