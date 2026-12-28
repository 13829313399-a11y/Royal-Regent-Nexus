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
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel
from openpyxl.worksheet.page import PageMargins

from . import catalog
from .core_pull import UNKNOWN
from .engine import (
    amount,
    changeover_rate,
    ordered,
    plan,
    production_status,
    require,
    words,
)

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
    "end": "预计完工",
    "stock": "预计入库",
    "late": "迟期(天)",
    "warehouse": "仓库",
    "note": "备注",
    "limits": "工艺要求",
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
    "note",
    "color",
    "powder",
    "material",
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
    n = catalog.numeric(txt(x))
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


def warehouse_values(raw, sheet, width, fields):
    """A formula with no saved result must not silently become a blank cell."""
    source = load(raw)
    try:
        originals = source.worksheets[0].iter_rows(max_col=width)
        values = sheet.iter_rows(max_col=width)
        for n, (formulas, cached) in enumerate(zip(originals, values, strict=True), 1):
            require(n < 10000, "单据过长")
            for i in fields:
                value = cached[i - 1]
                if formulas[i - 1].data_type == "f" and value.value is None:
                    require(
                        False,
                        f"第 {n} 行 {get_column_letter(i)} 列公式缺少计算结果，请在 Excel 重新计算并保存，或粘贴为数值",
                    )
                # The order list's model lookup can be explicitly unavailable.
                if value.data_type == "e" and not (
                    width in (46, 47) and i == 6 and value.value == "#N/A"
                ):
                    require(
                        False,
                        f"第 {n} 行 {get_column_letter(i)} 列为错误值，请核对仓库原表",
                    )
            yield tuple(cell.value for cell in cached)
    finally:
        source.close()


def line_key_column(sheet, header, width):
    """Use an explicit warehouse identifier only, never a row or sequence number."""
    labels = next(
        sheet.iter_rows(
            min_row=header, max_row=header, max_col=width + 1, values_only=True
        ),
        (),
    )
    keys = [
        i
        for i, cell in enumerate(labels, 1)
        if txt(cell).upper() in {"仓库明细编号", "仓库明细ID", "明细编号", "明细ID"}
    ]
    require(len(keys) <= 1, "仓库明细编号列重复，请核对表头")
    return keys[0] if keys else 0


def order_list(sheet, book, raw, existing=()):
    """Recognize the specific new-order list only, never a live schedule with production totals."""
    headers = {
        1: "机位",
        2: "机号",
        6: "机型",
        7: "工模",
        8: "名称",
        9: "单号",
        10: "货号",
        11: "订单数(套)",
        12: "需啤啤数",
        13: "已啤数",
        14: "欠数",
        15: "计划日目标",
        16: "水口比例",
        17: "颜色",
        18: "色粉",
        19: "用料",
        20: "净重",
        21: "毛重",
        26: "下单期",
        28: "交货期",
        44: "仓库",
        45: "备注",
    }
    key = line_key_column(sheet, 1, 46)
    width = max(46, key)
    it = warehouse_values(raw, sheet, width, sorted({*headers, 33, 34, 35, key} - {0}))
    head = next(it, ())
    require(
        len(head) == width
        and all(txt(head[i - 1]) == label for i, label in headers.items()),
        "请选择仓库下单表或《啤机部生产啤货表》",
    )

    def day(v):
        return day_text(
            from_excel(v, epoch=book.epoch) if isinstance(v, (int, float)) else v
        )

    rows = []
    for n, line in enumerate(it, 2):
        if not any(
            txt(line[i - 1])
            for i in (2, 7, 8, 9, 10, 11, 12, 13, 14, 15, 18, 19, 20, 26, 28, 45)
        ):
            continue
        require(
            not any(txt(line[i - 1]) for i in (1, 13, 14, 33, 34, 35))
            and txt(line[1]) in {"", "库存"},
            f"第 {n} 行含机台、排期或产量，请从新订单表导入",
        )
        bill = txt(line[8])
        mold = txt(line[6])
        require(
            bill and mold and "#N/A" not in (bill, mold), f"第 {n} 行单号或工模为空"
        )
        # "净重" on this sheet does not specify per shot vs. per piece. Keep as reference only.
        rating = txt(line[5])
        stock = txt(line[1]) == "库存"
        rows.append(
            {
                "bill": bill,
                "mold": mold,
                "name": txt(line[7]),
                "sku": txt(line[9]),
                "sets": number(line[10], False, True),
                "pieces": None,
                "qty": number(line[11], catalog.code(bill) not in existing, True),
                "target": number(line[14], False, True),
                "color": txt(line[16]),
                "powder": txt(line[17]),
                "material": txt(line[18]),
                "ordered": day(line[25]),
                "due": day(line[27]),
                "warehouse": txt(line[43]),
                "note": txt(line[44]),
                "source": f"仓库明细 {bill} · 第 {n} 行",
                **({"warehouseId": txt(line[key - 1])} if key else {}),
                "row": n,
                "urgent": False,
                "inventoryReview": stock,
                "reference": {
                    "机型": rating,
                    "净重（未标口径）": txt(line[19]),
                    "毛重（未标口径）": txt(line[20]),
                    "机号": txt(line[1]),
                },
            }
        )
    require(0 < len(rows) <= 2000, "请核对明细行数")
    return rows


def warehouse(raw, existing=()):
    wb = load(raw, True)
    try:
        sheet = wb.worksheets[0]
        require((sheet.max_row or 0) < 10000, "单据过长")
        if (
            txt(next(sheet.iter_rows(max_row=1, max_col=1, values_only=True), ("",))[0])
            == "机位"
        ):
            return order_list(sheet, wb, raw, existing)
        key = line_key_column(sheet, 3, 18)
        width = max(18, key)
        grid = list(warehouse_values(raw, sheet, width, range(1, width + 1)))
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
                r[c] = number(
                    v,
                    c == "qty" and catalog.code(bill) not in existing,
                    c in {"pieces", "sets", "qty", "target"},
                )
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
                **({"warehouseId": txt(line[key - 1])} if key else {}),
                row=n,
                urgent=False,
            )
        )
    require(0 < len(rows) <= 2000, "请核对明细行数")
    return rows


def preview_warehouse(db, f, data, raw):
    imported = data.get("imports", {})
    existing = {catalog.code(v) for v in imported.values()} | {
        catalog.code(a.get("bill"))
        for a in data["orders"].values()
        if not a.get("loan")
    }
    # Zero or blank demand can only be compared with an existing bill. Such
    # rows are held for review and are never allowed into a new order.
    rows = warehouse(raw, existing)
    identifiers = {}
    for r in rows:
        if ref := r.get("warehouseId"):
            key = (catalog.code(r["bill"]), ref)
            require(
                key not in identifiers,
                f"第 {r['row']} 行与第 {identifiers.get(key)} 行仓库明细编号重复，请核对",
            )
            identifiers[key] = r["row"]
    codes = {r["mold"].upper() for r in rows}
    standards = catalog.lookup(db, catalog.SHARED, codes)
    local = catalog.lookup(db, f, codes)
    for r in rows:
        key = catalog.code(r["mold"])
        r.update(original=dict(r), conflicts={})
        # Price is plant-private. Material is always the warehouse order's.
        prices = local.get(key, {}).get("fields", {}).get("price", [])
        if len(prices) == 1:
            r["price"] = prices[0]
        catalog.apply(r, standards.get(key), local.get(key))
    bills = list(dict.fromkeys(r["bill"] for r in rows))
    require(
        len(bills) == len({catalog.code(bill) for bill in bills}),
        "单号大小写不一致，请核对",
    )
    digest = hashlib.sha256(raw).hexdigest()
    duplicates = [
        bill for bill in bills if catalog.code(bill) in existing or digest in imported
    ]
    duplicate = len(duplicates) == len(bills)
    return {
        "type": "warehouse",
        "rows": rows,
        "duplicate": duplicate,
        "bills": bills,
        "duplicateBills": duplicates,
        "digest": digest,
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


def finish(wb, title="", *, decorate=None):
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
    if decorate:
        decorate(wb)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def export_fields(row, done=None):
    fields = row.copy()
    if row.get("missingMaster"):
        # Warehouse values are references until confirmed.
        fields.update(weight=None, target=None)
    if done is not None and row["status"] != "已归档":
        if done >= row["qty"]:
            fields["status"] = production_status(row, done)
        elif row.get("detached") and row["status"] in {"已排", "待排"}:
            fields["status"] = "待重排"
    return fields


def export_standard(f, v, data, shots, totals, at, ships):
    wb = Workbook()
    sheet = wb.active
    sheet.title = "排期主表"
    put(sheet, [*[LABELS[k] for k in MAIN], "厂区", "版本", "模板 v1"])
    slots = plan(data, totals, at)
    for n, r in enumerate(ordered(data["orders"]), 2):
        fields = {**export_fields(r, totals.get(r["id"], 0)), **slots.get(r["id"], {})}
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
            "历史核准记录（不作放行依据）",
            "禁用机台",
            "机械手",
            "夹具",
            "转模分钟",
            "转色分钟",
            "抽芯要求",
            "抽芯依据",
        ],
    )
    # Per-order material and price remain distinct from the shared standard.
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
            r = export_fields(r)
            rates = changeover_rate(data, r.get("rating")) or (None, None)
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
        slot = slots.get(oid, {})
        # The order's setup is just a mold-change override. Only a complete
        # computed slot can supply the total (including a genuine zero).
        incomplete = any(
            i in {"缺转模时长", "缺转色时长"} for i in slot.get("issues", [])
        )
        fields_row = {
            **export_fields(r, totals.get(oid, 0)),
            **slot,
            "setup": None if incomplete else slot.get("setup"),
            **amount(r, totals.get(oid, 0)),
            "workshop": data["machines"].get(r.get("machine"), {}).get("workshop"),
            "day": period.get((oid, "白班")),
            "night": period.get((oid, "夜班")),
        }
        put(sheet, [fields_row.get(k) for k in fields])
    return finish(wb, title)
