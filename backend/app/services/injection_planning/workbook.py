"""Read-only streaming OOXML evidence. Never evaluates formulas or follows relationships."""

import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import PurePosixPath
from posixpath import join, normpath
from time import monotonic
from zipfile import ZipFile

from lxml import etree as ET

from .ledger import digest
from .workbook_layout import (
    FORECAST_HEADERS,
    NOV_SAMPLE,
    OLD_SAMPLE,
    SAMPLE_REGIONS,
    V1,
    V2,
    machine_amps,
)

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
KNOWN = OLD_SAMPLE
MIB = 1024 * 1024
MAX_FILE, MAX_MEMBER, MAX_TOTAL = 64 * MIB, 128 * MIB, 512 * MIB
COL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})$")


class WorkbookError(ValueError):
    pass


def file_digest(path):
    h = sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(MIB), b""):
            h.update(chunk)
    return h.hexdigest()


class BoundedXML:
    def __init__(self, stream):
        self.stream, self.read_bytes, self.tail = stream, 0, b""

    def read(self, n=-1):
        block = self.stream.read(n)
        self.read_bytes += len(block)
        sample = self.tail + block
        if (
            self.read_bytes > MAX_MEMBER
            or b"<!DOCTYPE" in sample.upper()
            or b"<!ENTITY" in sample.upper()
            or b"\x00" in block
        ):
            raise WorkbookError("XML 内容或体积超出解析范围")
        self.tail = sample[-16:]
        return block


def clear(node):
    node.clear()
    while node.getprevious() is not None:
        del node.getparent()[0]


def numeric(cell):
    if not cell or cell.get("t") != "n" or cell.get("v") in (None, ""):
        return None
    try:
        n = Decimal(cell["v"])
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


def ordinal(col):
    n = 0
    for char in col:
        n = n * 26 + ord(char) - 64
    return n


def value(cells, key):
    return str(cells.get(key, {}).get("v") or "").strip()


def read_cell(c, strings):
    typ = c.get("t", "n")
    v, f = c.find(NS + "v"), c.find(NS + "f")
    raw = v.text if v is not None else None
    if typ == "s" and raw is not None:
        ix = int(raw)
        if ix < 0 or ix >= len(strings):
            raise WorkbookError("共享字符串索引无效")
        raw = strings[ix]
    if typ == "inlineStr":
        raw = "".join(t.text or "" for t in c.iter(NS + "t"))
    entry = {"v": raw, "t": typ, "style": c.get("s", "0")}
    if f is not None:
        entry.update(
            formula=f.text,
            formula_type=f.get("t", "normal"),
            shared_index=f.get("si"),
            formula_range=f.get("ref"),
        )
    if max(len(raw or ""), len((f.text if f is not None else "") or "")) > 32768:
        raise WorkbookError("单元格内容过长")
    return entry


def read_small(z, name):
    if z.getinfo(name).file_size > 12 * MIB:
        raise WorkbookError("工作簿元数据过大")
    with z.open(name) as stream:
        return ET.fromstring(
            BoundedXML(stream).read(),
            parser=ET.XMLParser(resolve_entities=False, no_network=True),
        )


def discover_plan(archive, sheets, paths, strings, fingerprint, heartbeat):
    found = []
    for sh in sheets:
        sheet = sh.get("name", "")
        member = paths.get(sh.get(RID), "")
        if not member.startswith("xl/worksheets/") or member not in archive.namelist():
            raise WorkbookError("工作表引用无效")
        if fingerprint in (OLD_SAMPLE, NOV_SAMPLE) and sheet != (
            "计划表" if fingerprint == OLD_SAMPLE else "Sheet1"
        ):
            continue
        with archive.open(member) as stream:
            for _, row in ET.iterparse(
                BoundedXML(stream),
                events=("end",),
                tag=NS + "row",
                resolve_entities=False,
                no_network=True,
                huge_tree=fingerprint == KNOWN,
            ):
                n = int(row.get("r", 0))
                if n > 32:
                    break
                heartbeat()
                labels = {}
                for c in row.iterchildren(NS + "c"):
                    match = COL.fullmatch(c.get("r", ""))
                    if (
                        match
                        and ordinal(match[1]) <= 52
                        and c.get("t") in ("s", "str", "inlineStr")
                    ):
                        labels[match[1]] = (read_cell(c, strings)["v"] or "").strip()
                layout = next((item for item in (V1, V2) if item.matches(labels)), None)
                if layout:
                    found.append((sheet, n, layout))
                    break
                clear(row)
    if len(found) > 1:
        raise WorkbookError("多个工作表具有计划结构，须核实唯一业务工作表")
    return found[0] if found else (None, None, None)


def final_machine_marker(archive, member, layout, strings, heartbeat):
    """A gap before a later machine heading cannot start the unassigned tail."""
    last = None
    with archive.open(member) as stream:
        for _, row in ET.iterparse(
            BoundedXML(stream),
            events=("end",),
            tag=NS + "row",
            resolve_entities=False,
            no_network=True,
        ):
            n = int(row.get("r", 0))
            if n > 4096:
                break
            if n % 256 == 0:
                heartbeat()
            cols = layout.columns
            selected = {"A", cols["machine"], cols["mold"], cols["order"]}
            cells = {}
            for c in row.iterchildren(NS + "c"):
                match = COL.fullmatch(c.get("r", ""))
                if match and match[1] in selected:
                    cells[match[1]] = read_cell(c, strings)
            mold, order = value(cells, cols["mold"]), value(cells, cols["order"])
            if (
                value(cells, "A")
                and value(cells, cols["machine"])
                and mold
                and not (mold in ("工模", "模号") and order in ("单号", "订单号"))
            ):
                last = n
            clear(row)
    return last


def shared_evidence(cell, col, row, anchors, layout):
    if not cell or cell.get("formula_type") != "shared":
        return
    key = col, cell.get("shared_index")
    if key[1] is None:
        return
    if cell.get("formula"):
        span = re.fullmatch(rf"{col}(\d+):{col}(\d+)", cell.get("formula_range") or "")
        if not span or int(span[1]) != row or int(span[2]) < row:
            anchors.pop(key, None)
            return
        anchors[key] = row, int(span[2]), cell["formula"]
    source = anchors.get(key)
    if not source or not source[0] <= row <= source[1]:
        return
    first, _, formula = source
    cell["shared_anchor"] = f"{col}{first}"
    if row != first:
        cell["anchor_formula"] = formula
    if col == layout.columns["cumulative"]:
        start = layout.shift_start
        match = re.fullmatch(
            rf"=?SUM\(\$?{start}(\d+):\$?([A-Z]{{1,3}})(\d+)\)",
            formula.upper().replace(" ", ""),
        )
        if match and int(match[1]) == first == int(match[3]):
            cell["verified_sum"] = f"SUM({start}{row}:{match[2]}{row})"


def source_formula(cell):
    return (
        (cell.get("formula") or cell.get("anchor_formula") or "")
        .upper()
        .replace(" ", "")
    )


def read_workbook(
    path, emit, *, expected_digest=None, heartbeat=lambda: None, history=False
):
    if path.stat().st_size > MAX_FILE:
        raise WorkbookError("压缩文件超限")
    fingerprint = file_digest(path)
    if expected_digest and fingerprint != expected_digest:
        raise WorkbookError("原件指纹不一致")
    deadline = monotonic() + 240
    counts = Counter()
    sheets = {}
    with ZipFile(path) as z:
        info = z.infolist()
        if (
            len(info) > 2048
            or sum(i.file_size for i in info) > MAX_TOTAL
            or len({i.filename for i in info}) != len(info)
        ):
            raise WorkbookError("压缩包成员或展开量异常")
        for item in info:
            name = item.filename.lower()
            p = PurePosixPath(name)
            if (
                item.flag_bits & 1
                or p.is_absolute()
                or ".." in p.parts
                or "\\" in name
                or ":" in name
                or item.file_size > MAX_MEMBER
                or name.endswith((".bin", ".exe", ".dll", ".vbs"))
            ):
                raise WorkbookError("不支持的压缩包成员")
        content = read_small(z, "[Content_Types].xml")
        if any("macroenabled" in el.get("ContentType", "").lower() for el in content):
            raise WorkbookError("不接受宏工作簿")
        book = read_small(z, "xl/workbook.xml")
        rels = read_small(z, "xl/_rels/workbook.xml.rels")
        paths = {
            r.get("Id"): normpath(join("xl", r.get("Target", ""))).lstrip("/")
            for r in rels
            if r.get("TargetMode") != "External"
        }
        props = book.find(NS + "workbookPr")
        date1904 = props is not None and props.get("date1904", "0") in ("1", "true")
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as stream:
                nbytes = 0
                for _, s in ET.iterparse(
                    BoundedXML(stream),
                    events=("end",),
                    tag=NS + "si",
                    resolve_entities=False,
                    no_network=True,
                ):
                    if len(strings) % 2048 == 0:
                        heartbeat()
                    word = "".join(t.text or "" for t in s.iter(NS + "t"))
                    nbytes += len(word)
                    if len(strings) > 800000 or nbytes > 32 * MIB or len(word) > 32767:
                        raise WorkbookError("共享字符串超限")
                    strings.append(word)
                    clear(s)
        formats = {}
        if "xl/styles.xml" in z.namelist():
            styles = read_small(z, "xl/styles.xml")
            defs = {
                x.get("numFmtId"): x.get("formatCode")
                for x in styles.iter(NS + "numFmt")
            }
            xfs = styles.find(NS + "cellXfs")
            if xfs is not None:
                formats = {
                    str(i): defs.get(x.get("numFmtId"), x.get("numFmtId", "0"))
                    for i, x in enumerate(xfs)
                }
        groups = Counter()
        mappings = {}
        anchors = {}
        day_columns = {}
        dynamic = {}
        sheet_list = book.find(NS + "sheets")
        plan_name, header, layout = discover_plan(
            z, sheet_list, paths, strings, fingerprint, heartbeat
        )
        regions = SAMPLE_REGIONS.get(fingerprint, {})
        cols = layout.columns if layout else {}
        shift_first = ordinal(layout.shift_start) if layout else None
        last_machine = ""
        machine_capacity = None
        header_labels = {}
        last_queue_row = None
        waiting_start = None
        waiting_end = None
        for sh in sheet_list:
            sheet = sh.get("name", "")
            member = paths.get(sh.get(RID), "")
            if not member.startswith("xl/worksheets/") or member not in z.namelist():
                raise WorkbookError("工作表引用无效")
            plan = sheet == plan_name
            last_marker = (
                final_machine_marker(z, member, layout, strings, heartbeat)
                if plan and layout is V2 and not regions
                else None
            )
            history_sheet = history and (
                sheet.startswith("已啤记录")
                or sheet in ("补数", "每班啤数记录", "机台完成时间")
            )
            stats = Counter()
            shared_totals = {}
            merges, hidden = [], []
            with z.open(member) as stream:
                tags = tuple(NS + n for n in ("row", "mergeCell", "col"))
                for _, row in ET.iterparse(
                    BoundedXML(stream),
                    events=("end",),
                    tag=tags,
                    resolve_entities=False,
                    no_network=True,
                    huge_tree=fingerprint == KNOWN,
                ):
                    if row.tag != NS + "row":
                        if row.tag == NS + "mergeCell":
                            if len(merges) >= 40000:
                                raise WorkbookError("合并范围超限")
                            merges.append(row.get("ref"))
                        elif row.get("hidden") in ("1", "true"):
                            hidden.append([row.get("min"), row.get("max")])
                        clear(row)
                        continue
                    n = int(row.get("r", 0))
                    if not 1 <= n <= 1048576:
                        raise WorkbookError("无效行号")
                    stats["xml_rows"] += 1
                    if stats["xml_rows"] % 256 == 0:
                        if monotonic() > deadline:
                            raise WorkbookError("解析超时")
                        heartbeat()
                    stats["last_xml_row"] = max(n, stats["last_xml_row"])
                    cells = {}
                    has_value = 0
                    retain = plan and n <= 4096 or not plan and n <= 8 or history_sheet
                    for c in row.iterchildren(NS + "c"):
                        stats["xml_cells"] += 1
                        if not len(c):
                            continue
                        if (
                            c.find(NS + "v") is None
                            and c.find(NS + "f") is None
                            and c.find(NS + "is") is None
                        ):
                            continue
                        has_value += 1
                        if not retain:
                            continue
                        match = COL.fullmatch(c.get("r", ""))
                        if not match or int(match[2]) != n or ordinal(match[1]) > 16384:
                            raise WorkbookError("无效单元格坐标")
                        if (
                            history_sheet
                            and n > 8
                            and match[1]
                            not in ("B", "G", "H", "I", "J", "K", "L", "M", "P")
                        ):
                            continue
                        if match[1] in cells:
                            raise WorkbookError("重复单元格")
                        cells[match[1]] = read_cell(c, strings)
                    stats["cells_with_value_formula_or_inline"] += has_value
                    stats["rows_with_value_formula_or_inline"] += int(has_value > 0)
                    if stats["xml_cells"] + counts["all_cells"] > 12000000:
                        raise WorkbookError("单元格计数超限")
                    known_blank = (
                        plan
                        and bool(regions)
                        and regions["scheduled"][0] <= n <= regions["scheduled"][1]
                        and not has_value
                    )
                    if retain and (has_value or known_blank):
                        if plan:
                            for col in (
                                cols["cumulative"],
                                cols["setup"],
                                cols["minimum_a"],
                                cols["price"],
                                cols.get("arm_process"),
                            ):
                                shared_evidence(
                                    cells.get(col), col, n, shared_totals, layout
                                )
                        category = "reference"
                        issues = []
                        shifts = []
                        machine = ""
                        if plan and n == header - 1:
                            anchors = {
                                col: numeric(v)
                                for col, v in cells.items()
                                if ordinal(col) >= shift_first
                            }
                        if plan and n == header:
                            header_labels = {
                                col: value(cells, col)
                                for col in cells
                                if ordinal(col) <= 52
                            }
                            mappings = layout.mapping(header_labels)
                            previous = None
                            for col, v in sorted(
                                cells.items(), key=lambda it: ordinal(it[0])
                            ):
                                label = value(cells, col)
                                if ordinal(col) < shift_first or label not in (
                                    "白班",
                                    "夜班",
                                ):
                                    continue
                                anchor = anchors.get(col)
                                if (
                                    anchor is None
                                    and label == "夜班"
                                    and previous
                                    and ordinal(col) == previous[0] + 1
                                ):
                                    anchor = previous[1]
                                iso = None
                                if (
                                    anchor is not None
                                    and anchor == int(anchor)
                                    and 366 < anchor < 100000
                                ):
                                    iso = (
                                        (
                                            date(1904, 1, 1)
                                            if date1904
                                            else date(1899, 12, 30)
                                        )
                                        + timedelta(days=int(anchor))
                                    ).isoformat()
                                dynamic[col] = (iso, label)
                                if label == "白班":
                                    previous = (ordinal(col), anchor)
                                if iso:
                                    day_columns.setdefault(iso, []).append(label)
                        in_scheduled = not regions or n <= regions["scheduled"][1]
                        waiting_region = regions.get("waiting", ())
                        in_waiting = bool(
                            waiting_region
                            and waiting_region[0] <= n <= waiting_region[1]
                        )
                        if plan and n > header and (in_scheduled or in_waiting):
                            mold = value(cells, cols["mold"])
                            order = value(cells, cols["order"])
                            source_machine = value(cells, cols["machine"])
                            marker = bool(value(cells, "A") and source_machine and mold)
                            repeated = mold in ("模号", "工模") and order in (
                                "单号",
                                "订单号",
                            )
                            section = (
                                layout is V2
                                and mold.endswith("车间")
                                and not any(
                                    value(cells, cols[k])
                                    for k in ("name", "product", "order", "shots")
                                )
                            )
                            # A block of empty/formula-only lines can separate unassigned orders.
                            # Mark the whole tail as candidates; old machine text cannot reassign it.
                            if (
                                last_marker
                                and n > last_marker
                                and (mold or order)
                                and not (marker or repeated or section)
                                and (
                                    waiting_start
                                    or last_queue_row
                                    and n - last_queue_row > 3
                                )
                            ):
                                waiting_start = waiting_start or n
                            in_waiting = in_waiting or waiting_start is not None
                            if repeated:
                                category = "repeated_header"
                            elif in_scheduled and not in_waiting and marker:
                                category = "machine"
                                last_machine = source_machine
                                machine_capacity = machine_amps(mold)
                            elif section:
                                category = "section"
                                last_machine, machine_capacity = "", None
                            elif mold or order:
                                category = "waiting" if in_waiting else "detail"
                                machine = last_machine if category == "detail" else ""
                            else:
                                category = "blank" if known_blank else "inspect"
                                if layout is V2 and not any(
                                    value(cells, k) for k in cells
                                ):
                                    category = "reference" if cells else "blank"
                            if not in_waiting and category in (
                                "machine",
                                "detail",
                                "repeated_header",
                                "section",
                            ):
                                last_queue_row = n
                            if category == "waiting":
                                waiting_end = n
                        if category in ("detail", "waiting"):
                            counts[category] += 1
                            m = numeric(cells.get(cols["cumulative"]))
                            for col, cell in cells.items():
                                if ordinal(col) < shift_first:
                                    continue
                                qty = numeric(cell)
                                if (
                                    qty is None
                                    and cell.get("v") is None
                                    and "formula_type" not in cell
                                ):
                                    continue
                                dt, label = dynamic.get(col, (None, None))
                                shifts.append(
                                    {
                                        "column": col,
                                        "date": dt,
                                        "shift": label,
                                        "value": str(qty) if qty is not None else None,
                                        "cell": cell,
                                    }
                                )
                            numeric_shifts = [
                                s for s in shifts if s["value"] is not None
                            ]
                            if m == 0 and not numeric_shifts:
                                issues.append("zero_cache_no_shifts")
                            if m is None and numeric_shifts:
                                issues.append("missing_total_with_shifts")
                            if (
                                sum(Decimal(s["value"]) > 0 for s in numeric_shifts)
                                >= 2
                            ):
                                issues.append("multiple_positive_shifts")
                                if m is not None:
                                    counts["multiple_positive_with_total"] += 1
                            if any(
                                not s["date"]
                                or s["value"] is None
                                or Decimal(s["value"]) < 0
                                for s in shifts
                            ):
                                issues.append("unresolved_shift")
                            if any(
                                v.get("t") == "e"
                                for k, v in cells.items()
                                if k not in layout.cost
                            ):
                                issues.append("formula_error")
                            if not value(cells, cols["sets"]):
                                issues.append("missing_quantity")
                            if (
                                cells.get(cols["order"], {}).get("t") == "n"
                                and len(value(cells, cols["order"]).split(".")[0]) >= 15
                            ):
                                issues.append("identifier_precision")
                            if value(cells, cols["process_note"]) or value(
                                cells, cols["release"]
                            ):
                                issues.append("process_or_release_review")
                            if layout is V2:
                                if m is None and not numeric_shifts:
                                    issues.append("missing_total_no_shifts")
                                if any(Decimal(s["value"]) < 0 for s in numeric_shifts):
                                    issues.append("negative_shift")
                                if (
                                    m is not None
                                    and numeric_shifts
                                    and m
                                    != sum(Decimal(s["value"]) for s in numeric_shifts)
                                ):
                                    issues.append("cumulative_mismatch")
                                minimum = machine_amps(value(cells, cols["minimum_a"]))
                                if (
                                    category == "detail"
                                    and machine_capacity is not None
                                    and minimum is not None
                                    and minimum > machine_capacity
                                ):
                                    issues.append("machine_reference_conflict")
                                if any(
                                    "[" in source_formula(cells.get(c, {}))
                                    for c in (cols["minimum_a"], cols["arm_process"])
                                ):
                                    issues.append("external_engineering_reference")
                                setup = source_formula(cells.get(cols["setup"], {}))
                                if (
                                    'INDIRECT("G"&ROW()-1)' in setup
                                    or 'INDIRECT("Q"&ROW()-1)' in setup
                                ):
                                    issues.append("setup_stale_reference")
                                if category == "waiting":
                                    issues.append("waiting_region_review")
                            issues.extend(["identity_review", "cutoff_review"])
                            counts.update(issues)
                        elif category == "inspect":
                            issues = ["unclassified"]
                        groups[category] += 1
                        # Preserve coordinates/styles/formulas. Other sheets retain only bounded reference samples.
                        base = {
                            k: v
                            for k, v in cells.items()
                            if not plan or ordinal(k) < shift_first or n <= header
                        }
                        emit(
                            {
                                "sheet": sheet,
                                "row_no": n,
                                "category": category,
                                "machine": machine,
                                "cells": base,
                                "issues": issues,
                                "shifts": shifts,
                            }
                        )
                        stats["retained_rows"] += 1
                    clear(row)
            counts["all_cells"] += stats["xml_cells"]
            sheets[sheet] = {
                **stats,
                "state": sh.get("state", "visible"),
                "merges": merges,
                "hidden_columns": hidden,
                "coverage": "计划范围与有值行；超出保留范围仅计数"
                if plan
                else "只读参考；有值行保留编号与主要参考列"
                if history_sheet
                else "只读参考；逐行计数，保留前八行样证",
            }
        signature = digest(
            [
                sorted(sheets),
                mappings,
                list(dynamic),
                sorted({label for _, label in dynamic.values()}),
                date1904,
            ]
        )
        if waiting_start and waiting_end and last_queue_row:
            regions = {
                "scheduled": [header + 1, last_queue_row],
                "waiting": [waiting_start, waiting_end],
            }
        if layout is V2 or plan_name != "计划表" or header != 3:
            signature = digest(
                [
                    signature,
                    plan_name,
                    header,
                    layout.key if layout else None,
                    header_labels,
                ]
            )
        return {
            "layout": {
                "profile_key": layout.key if layout else None,
                "plan_sheet": plan_name,
                "header_row": header,
                "shift_start": layout.shift_start if layout else None,
            },
            "regions": regions,
            "forecast_mapping": {
                layout.columns[k]: k
                for k, names in FORECAST_HEADERS.items()
                if "".join(header_labels.get(layout.columns[k], "").split()) in names
            }
            if layout
            else {},
            "sha256": fingerprint,
            "sheets": sheets,
            "sheet_count": len(sheets),
            "expanded_bytes": sum(i.file_size for i in info),
            "external_links": sum(
                r.get("Type", "").endswith("/externalLink") for r in rels
            ),
            "date1904": date1904,
            "formats": formats,
            "mapping": mappings,
            "signature": signature,
            "paired_dates": sum(
                sorted(labels) == ["夜班", "白班"] for labels in day_columns.values()
            ),
            "date_gaps": sum(
                (date.fromisoformat(b) - date.fromisoformat(a)).days > 1
                for a, b in zip(sorted(day_columns), sorted(day_columns)[1:])
            ),
            "region_end": 272 if fingerprint == KNOWN else None,
            "counts": dict(counts),
            "categories": dict(groups),
        }
