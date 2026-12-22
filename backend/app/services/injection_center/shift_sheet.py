"""One production day's Excel return. All postings use the normal shift ledger."""

import json
from collections import Counter
from datetime import date
from hashlib import sha256

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import excel
from .engine import PLANTS, require

SHEET = "班产登记"
VERSION = "IC-SHIFT-1"
CREWS = {"白班": ("白班",), "夜班": ("夜班",), "白夜班": ("白班", "夜班")}
HEAD = ("机台", "工模", "品名", "单号", "货号", "颜色 / 色粉", "原料", "实物模具")
HELP = "只填黄格内本班有效总啤数，已扣废品。空白保留原记录，0 表示本班未生产。蓝色数字为已录合计，改数将按差额更正。"
LIMIT = 3000


def _checksum(value):
    # A consistency check for sorting, accidental copy/paste and stale slips.
    # Authorization and eligibility always come from the current database.
    return sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _local_cells(factory, shots, day):
    sums, revisions = Counter(), Counter()
    for x in shots:
        if x.factory == factory and x.day == day and x.shift in ("白班", "夜班"):
            key = x.line, x.shift
            sums[key] += x.qty
            # Ledger entries are append-only. Timestamps can tie on bulk returns.
            revisions[key] += 1
    return sums, revisions


def _identity(r):
    return [str(r.get(k) or "") for k in ("machine", "mold", "name", "bill", "sku")] + [
        " / ".join(str(r[k]) for k in ("color", "powder") if r.get(k)),
        str(r.get("material") or ""),
        str(r.get("tool") or ""),
    ]


def _eligible(r):
    return (
        r
        and r.get("machine")
        and not r.get("inventoryReview")
        and r["status"]
        not in (
            "外发",
            "等模",
            "已归档",
            "待核",
        )
    )


def _labels(crews):
    return [*HEAD, *(c + "（啤）" for c in crews), "明细标识", "登记依据", "行校验"]


def _context(row, data):
    return _checksum(
        [
            row["qty"],
            row.get("owner"),
            row.get("loan"),
            data.get("runAfter", {}).get(row["id"]),
        ]
    )


def workbook(factory, data, rows, shots, day, crew):
    require(
        day == date.fromisoformat(day).isoformat() and crew in CREWS,
        "请先选择生产日和班次",
    )
    crews = CREWS[crew]
    require(
        0 < len(rows) * len(crews) <= LIMIT, "每次最多导出 3000 个班产格，请缩小范围"
    )
    require(all(_eligible(r) for r in rows), "请重新选择本厂可登记的明细")
    sums, revisions = _local_cells(factory, shots, day)
    wb = Workbook()
    sheet = wb.active
    sheet.title = SHEET
    meta = [PLANTS[factory], day, crew]
    labels = _labels(crews)
    last = len(labels) - 3
    ids = sorted(r["id"] for r in rows)
    manifest = _checksum([VERSION, factory, *meta, ids])
    excel.put(
        sheet,
        [
            "厂区",
            meta[0],
            "生产日",
            day,
            "班次",
            crew,
            "有效啤数",
            "班产登记",
            *([None] * len(crews)),
            manifest,
            VERSION,
        ],
    )
    excel.put(sheet, [HELP])
    sheet.merge_cells(start_row=2, end_row=2, start_column=1, end_column=last)
    excel.put(sheet, labels)
    for r in rows:
        oid = r["id"]
        fields = _identity(r)
        values = [sums.get((oid, c)) for c in crews]
        base = json.dumps(
            [
                _context(r, data),
                [[n, revisions[(oid, c)]] for c, n in zip(crews, values)],
            ],
            separators=(",", ":"),
        )
        check = _checksum([manifest, oid, fields, base])
        excel.put(sheet, [*fields, *values, oid, base, check])

    def style(_):
        end = get_column_letter(last)
        # Metadata must not appear in input columns or on printed sheets.
        sheet.freeze_panes = "C4"
        sheet.print_title_rows = "1:3"
        sheet.print_area = f"A1:{end}{sheet.max_row}"
        sheet.auto_filter.ref = f"A3:{get_column_letter(len(labels))}{sheet.max_row}"
        sheet.row_dimensions[2].height = 27
        sheet.row_dimensions[3].height = 25
        for i, width in enumerate(
            [13, 17, 22, 18, 16, 22, 16, 18] + [16] * len(crews), 1
        ):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for i in range(last + 1, len(labels) + 1):
            sheet.column_dimensions[get_column_letter(i)].hidden = True
        sheet["A2"].font = Font(name="Microsoft YaHei", color="455B73", size=10)
        for cell in sheet[3]:
            cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
            cell.fill = PatternFill(
                "solid", fgColor="216E83" if cell.column <= len(HEAD) else "146248"
            )
            cell.alignment = Alignment(vertical="center", horizontal="center")
        numbers = DataValidation(
            type="whole",
            operator="between",
            formula1="0",
            formula2="1000000000",
            allow_blank=True,
        )
        numbers.showErrorMessage = True
        numbers.error = "请填 0 到 10 亿之间的整数啤数。"
        numbers.errorTitle = "核对班产"
        sheet.add_data_validation(numbers)
        numbers.add(f"I4:{end}{sheet.max_row}")
        for row in sheet.iter_rows(min_row=4, max_col=last):
            for field in row[: len(HEAD)]:
                field.data_type = "s"
            for cell in row[len(HEAD) :]:
                cell.fill = PatternFill("solid", fgColor="FFF1B8")
                cell.font = Font(name="Microsoft YaHei", color="15539B", bold=True)
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.number_format = "#,##0"
                cell.protection = Protection(locked=False)

    return excel.finish(wb, f"{meta[0]} · {day} {crew} · 班产登记", decorate=style)


def _quantity(cell):
    if cell.data_type in ("f", "e", "b", "d"):
        return None
    value = cell.value
    if isinstance(value, str):
        value = value.strip()
        if not value.isascii() or not value.isdecimal() or len(value) > 10:
            return None
        value = int(value)
    if (
        isinstance(value, (int, float))
        and 0 <= value <= 1_000_000_000
        and int(value) == value
    ):
        return int(value)
    return None


def review(factory, data, shots, raw, actor_id, active_loan):
    wb = excel.load(raw)
    try:
        require(wb.sheetnames == [SHEET], "请使用产量登记中导出的班产表")
        sheet = wb[SHEET]
        require(
            (sheet.max_row or 0) <= LIMIT + 3 and (sheet.max_column or 0) <= 13,
            "班产表范围有误，请使用原表",
        )
        # Do not trust the optional workbook dimensions when reading a return.
        sheet.reset_dimensions()
        lines = sheet.iter_rows()
        first = [c.value for c in next(lines)]
        require(
            first[0] == "厂区" and first[1] == PLANTS[factory],
            "班产表厂区不符，请切换到对应厂区核对",
        )
        day, crew = first[3], first[5]
        require(
            crew in CREWS and date.fromisoformat(day).isoformat() == day,
            "请保留导出的生产日、班次",
        )
        crews = CREWS[crew]
        labels = _labels(crews)
        last = len(labels) - 3
        manifest = first[last]
        require(
            first[last + 1] == VERSION
            and first[2:8:2] == ["生产日", "班次", "有效啤数"],
            "班产表模板有误，请重新导出",
        )
        next(lines)
        require(
            [c.value for c in next(lines)] == labels, "班产表表头已变化，请保留原列"
        )
        sums, revisions = _local_cells(factory, shots, day)
        entries, issues, seen = [], [], set()
        empty = same = 0
        for n, cells in enumerate(lines, 4):
            require(n - 3 <= LIMIT // len(crews), "班产表过长，请重新导出")
            if all(c.value is None for c in cells):
                continue
            require(len(cells) == len(labels), f"第 {n} 行列数已变化，请保留原列")
            oid, base, check = (c.value for c in cells[-3:])
            require(
                isinstance(oid, str) and oid and oid not in seen,
                f"第 {n} 行缺少明细标识或重复，请保留每条明细一行",
            )
            seen.add(oid)
            require(
                all(
                    c.data_type not in ("f", "e", "b", "d") for c in cells[: len(HEAD)]
                ),
                f"第 {n} 行资料格式已变化，请用原表只填黄格",
            )
            identity = [
                "" if c.value is None else str(c.value) for c in cells[: len(HEAD)]
            ]
            require(
                check == _checksum([manifest, oid, identity, base]),
                f"第 {n} 行资料已改动或错位，请用原表只填黄格",
            )
            row = data["orders"].get(oid)
            context, prior = json.loads(base)
            for i, shift in enumerate(crews):
                cell = cells[len(HEAD) + i]
                if cell.value is None or (
                    isinstance(cell.value, str) and not cell.value.strip()
                ):
                    empty += 1
                    continue
                value = _quantity(cell)
                key = oid, shift
                current = sums.get(key)
                reason = ""
                if value is None:
                    reason = "只填非负整数，不用公式"
                elif (
                    not _eligible(row)
                    or _identity(row) != identity
                    or _context(row, data) != context
                ):
                    reason = "机台或明细已变，请核对原班记录"
                elif (
                    day + ("T08:00" if shift == "白班" else "T20:00")
                    > data["_asOf"].isoformat()
                ):
                    reason = "班次尚未开始"
                elif current == value:
                    same += 1
                    continue
                elif row.get("loan") and not active_loan(row):
                    reason = "承接任务已结束，请先核对原订单"
                elif prior[i] != [current, revisions[key]]:
                    reason = (
                        "导出后已登记 "
                        + str(current if current is not None else "变更")
                        + "，请重新导表核对"
                    )
                if reason:
                    issues.append(
                        {
                            "cell": cell.coordinate,
                            "machine": identity[0],
                            "mold": identity[1],
                            "shift": shift,
                            "reason": reason,
                        }
                    )
                else:
                    entries.append(
                        {
                            "id": oid,
                            "day": day,
                            "shift": shift,
                            "mode": "total",
                            "qty": value,
                            "note": f"班产表 {cell.coordinate}",
                            "before": current,
                            "cell": cell.coordinate,
                        }
                    )
        require(
            seen
            and manifest
            == _checksum([VERSION, factory, first[1], day, crew, sorted(seen)]),
            "班产表日期、班次或明细范围已变化，请使用原表",
        )
        result = {
            "day": day,
            "crew": crew,
            "entries": entries,
            "same": same,
            "empty": empty,
            "issues": issues,
        }
        return {
            **result,
            "digest": _checksum([factory, actor_id, sha256(raw).hexdigest(), result]),
        }
    finally:
        wb.close()
