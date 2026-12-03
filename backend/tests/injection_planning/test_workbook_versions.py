"""Versioned intake regression with invented identifiers and no production workbooks."""

from datetime import datetime, time, timezone

import pytest
from app.services.injection_planning.preview import reconciled_shots
from app.services.injection_planning.shadow import (
    Observation,
    cache_columns,
    cached_cells,
    waiting_dispositions,
)
from app.services.injection_planning.workbook import (
    WorkbookError,
    read_workbook,
    shared_evidence,
)
from app.services.injection_planning.workbook_layout import NOV_SAMPLE, V2, allowed_end
from fastapi import HTTPException
from openpyxl import Workbook


def v2_source(path, duplicate=False):
    book = Workbook()
    sheet = book.active
    sheet.title = "本厂日计划"
    for col, val in {
        "B": "机号",
        "G": "单双臂",
        "H": "工模",
        "J": "单号",
        "K": "货号",
        "L": "数量(套)",
        "M": "订单数",
        "N": "已啤数",
        "O": "欠数",
        "X": "单价/啤",
        "Y": "胶件产值",
        "AT": "备注",
        "AX": "白班",
        "AY": "夜班",
        "BB": "白班",
        "BC": "夜班",
    }.items():
        sheet[col + "5"] = val
    sheet["BB4"] = 45292
    sheet["A6"], sheet["B6"], sheet["H6"] = "SYN 位", "SYN 甲", "7A 机"
    for col, val in {
        "B": "SYN 甲",
        "F": "12A",
        "H": "SYN 模",
        "J": "000013",
        "K": "SYN 件",
        "L": 30,
        "M": 30,
        "N": 1,
        "O": 29,
        "BB": 2,
        "BC": -1,
        "AX": 88,
        "AF": '=IF(H7=INDIRECT("G"&ROW()-1),0,1)',
        "AT": "合成备注",
    }.items():
        sheet[col + "7"] = val
    sheet["H8"], sheet["AH8"] = "新车间", '=IF(I8="","",1)'
    sheet["H9"], sheet["J9"] = "工模", "单号"
    sheet["A10"], sheet["B10"], sheet["H10"] = "SYN 位", "SYN 乙", "12A"
    sheet["H11"], sheet["J11"], sheet["M11"] = "SYN 模", "SYN-2", 3
    sheet["AK12"] = '=IF(I12="","",1)'
    sheet["H16"], sheet["J16"], sheet["B16"] = "SYN 模", "SYN-3", "SYN 旧机"
    if duplicate:
        book.copy_worksheet(sheet).title = "另一张同结构底表"
    book.save(path)
    return path


def test_renamed_shifted_header_and_waiting_tail(tmp_path):
    rows = []
    cov = read_workbook(v2_source(tmp_path / "v2.xlsx"), rows.append)
    by_row = {r["row_no"]: r for r in rows}
    assert cov["layout"] == {
        "profile_key": V2.key,
        "plan_sheet": "本厂日计划",
        "header_row": 5,
        "shift_start": "BB",
    }
    assert cov["region_end"] is None and cov["regions"] == {
        "scheduled": [6, 11],
        "waiting": [16, 16],
    }
    assert (
        cov["mapping"]["G"] == "arm_process" and cov["mapping"]["AT"] == "process_note"
    )
    assert by_row[7]["machine"] == "SYN 甲" and by_row[7]["cells"]["J"]["v"] == "000013"
    assert {
        "machine_reference_conflict",
        "setup_stale_reference",
        "negative_shift",
    } <= set(by_row[7]["issues"])
    assert [s["value"] for s in by_row[7]["shifts"]] == ["2", "-1"]
    assert (
        by_row[8]["category"] == "section"
        and by_row[9]["category"] == "repeated_header"
    )
    assert by_row[16]["category"] == "waiting" and not by_row[16]["machine"]
    assert allowed_end(cov, 11) and not allowed_end(cov, 16)
    cov["sha256"] = NOV_SAMPLE
    assert not allowed_end(cov, 272)
    with pytest.raises(WorkbookError, match="多个工作表"):
        read_workbook(v2_source(tmp_path / "ambiguous.xlsx", True), lambda _: None)


def test_cumulative_shared_cells_and_opening_use_the_versioned_role():
    anchors = {}
    parent = {
        "formula": "SUM(BB5:BC5)",
        "formula_type": "shared",
        "formula_range": "N5:N7",
        "shared_index": "3",
    }
    shared_evidence(parent, "N", 5, anchors, V2)
    child = {"v": "4", "t": "n", "formula_type": "shared", "shared_index": "3"}
    shared_evidence(child, "N", 6, anchors, V2)
    assert child["shared_anchor"] == "N5" and child["verified_sum"] == "SUM(BB6:BC6)"
    row = {
        "row_no": 6,
        "cells": {"M": {"t": "n", "v": "999"}, "N": child},
        "decision": {
            "coverage_evidence": "SYN",
            "basis": "shifts",
            "allocations": [{"shots": 4}],
        },
        "shifts": [
            {"column": "BB", "date": "2024-01-01", "shift": "白班", "value": "4"}
        ],
    }
    at = datetime(2024, 1, 1, 12, tzinfo=timezone.utc)
    windows = {"白班": (time(8), time(20))}
    assert reconciled_shots(row, at, windows, V2)["opening"] == 4
    child["verified_sum"] = "SUM(BA6:BC6)"
    with pytest.raises(HTTPException, match="覆盖"):
        reconciled_shots(row, at, windows, V2)
    row["shifts"][0]["value"] = "-1"
    with pytest.raises(HTTPException, match="非负"):
        reconciled_shots(row, at, windows, V2)


def test_four_way_source_cache_and_waiting_denominator():
    note = Observation(
        demand_id="SYN-D", status="unplanned", source_row="SYN-R", evidence="SYN签认"
    )
    waiting = {
        "SYN-R": {"decision": {}},
        "SYN-X": {"decision": {"resolution": "ignore", "reason": "SYN范围"}},
    }
    waiting_dispositions(waiting, [note], {"SYN-X": "SYN交接单"})
    with pytest.raises(HTTPException):
        waiting_dispositions(waiting, [], {"SYN-X": "SYN交接单"})
    with pytest.raises(HTTPException):
        waiting_dispositions(waiting, [note, note], {"SYN-X": "SYN交接单"})
    with pytest.raises(HTTPException):
        waiting_dispositions(
            waiting, [note.model_copy(update={"source_row": "SYN-X"})], {"SYN-R": "SYN"}
        )
    raw = {
        "row_no": 8,
        "cache_setup": {"t": "n", "v": "0"},
        "cache_stock": {"t": "n", "v": "2"},
    }
    fields = cache_columns(
        {"layout": {"profile_key": V2.key}, "sha256": NOV_SAMPLE}, {"mapping": {}}
    )
    cells = cached_cells(raw, fields)
    assert cells["setup"] == {"source": "AF8", "value": "0", "state": "numeric"}
    assert (
        cells["stock"]["state"] == "sentinel"
        and cells["finish"]["state"] == "unavailable"
    )
    assert not cached_cells(raw, {})
    partial = {"layout": {"profile_key": V2.key}, "mapping": {"O": "balance"}}
    assert cache_columns(partial, {"mapping": {"O": "balance", "X": "setup"}}) == {
        "balance": "O"
    }
