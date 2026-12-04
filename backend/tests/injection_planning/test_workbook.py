from datetime import datetime, time, timezone, timedelta
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from fastapi import HTTPException
from app.services.injection_planning.workbook import read_workbook
from app.services.injection_planning.preview import reconciled_shots


def sample(path):
    w = Workbook()
    sheet = w.active
    sheet.title = "计划表"
    for col, header in {
        "B": "机号",
        "G": "工模",
        "I": "单号",
        "M": "已啤数",
        "BA": "白班",
        "BB": "夜班",
    }.items():
        sheet[col + "3"] = header
    sheet["BA2"] = 45292
    sheet["A4"], sheet["B4"], sheet["G4"] = "机位", "SYN-机", "测试规格"
    sheet["G5"], sheet["I5"] = "SYN-模", "00017"
    sheet["BA5"], sheet["BB5"] = 2, 3
    sheet["M5"] = "=SUM(BA5:BB5)"
    sheet["I6"], sheet["G6"] = "单号", "工模"
    h = w.create_sheet("补数")
    h.sheet_state = "hidden"
    h["P3"] = "补数原因"
    w.save(path)
    return path


def test_parser_evidence_preserves_zeros_formula_identity_hidden_and_unknown_boundary(
    tmp_path,
):
    captured = []
    coverage = read_workbook(sample(tmp_path / "sample.xlsx"), captured.append)
    assert coverage["region_end"] is None
    assert coverage["sheets"]["补数"]["state"] == "hidden"
    assert (
        coverage["categories"]["machine"]
        == coverage["categories"]["detail"]
        == coverage["categories"]["repeated_header"]
        == 1
    )
    row = next(r for r in captured if r["category"] == "detail")
    assert row["cells"]["I"]["v"] == "00017" and row["cells"]["M"]["v"] is None
    assert row["cells"]["M"]["formula"] == "SUM(BA5:BB5)"
    assert "missing_total_with_shifts" in row["issues"]
    assert [s["value"] for s in row["shifts"]] == ["2", "3"]
    assert coverage["mapping"]["M"] == "cumulative"
    row["decision"] = {
        "coverage_evidence": "SYN 签认",
        "basis": "shifts",
        "allocations": [{"shots": 2}],
    }
    cutoff = datetime(2024, 1, 1, 20, tzinfo=timezone(timedelta(hours=8)))
    windows = {"白班": (time(8), time(20)), "夜班": (time(20), time(8))}
    assert reconciled_shots(row, cutoff, windows)["after"] == 3
    row["decision"]["allocations"][0]["shots"] = 5
    with pytest.raises(HTTPException):
        reconciled_shots(row, cutoff, windows)
    future_only = dict(row, shifts=[row["shifts"][1]])
    future_only["decision"] = dict(row["decision"], allocations=[{"shots": 0}])
    future_only["cells"] = {}
    with pytest.raises(HTTPException, match="截止前未登记班次"):
        reconciled_shots(future_only, cutoff, windows)
    registered_zero = dict(future_only, shifts=[dict(row["shifts"][0], value="0")])
    assert reconciled_shots(registered_zero, cutoff, windows)["opening"] == 0
    row["shifts"] = []
    row["cells"]["M"]["v"] = "0"
    row["decision"]["allocations"][0]["shots"] = 0
    with pytest.raises(HTTPException):
        reconciled_shots(row, cutoff, windows)
    row["decision"].update(basis="field_observation", field_shots=0)
    assert reconciled_shots(row, cutoff, windows)["opening"] == 0


def test_failed_package_does_not_emit_business_facts(tmp_path):
    from app.services.injection_planning.workbook import WorkbookError

    path = tmp_path / "invalid.xlsx"
    with ZipFile(path, "w") as z:
        z.writestr("../test.txt", "sample")
    with pytest.raises(WorkbookError):
        read_workbook(path, lambda _: pytest.fail("不应产生业务数据"))
