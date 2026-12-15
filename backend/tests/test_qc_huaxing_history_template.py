from io import BytesIO

from fastapi import HTTPException
from openpyxl import load_workbook
import pytest

from app.services import qc_cumulative, qc_inspection_summary, qc_workbook_upload
from scripts.qc_huaxing_history_template import build


def test_new_baseline_has_no_records_and_accepts_both_layouts(tmp_path, monkeypatch):
    folder = build(tmp_path)
    monkeypatch.setattr(qc_cumulative, "TEMPLATES", tmp_path)
    baseline = qc_cumulative.template("huaxing")
    book = load_workbook(BytesIO(baseline))
    assert len(book.sheetnames) == 11
    for sheet in book:
        assert sheet.max_row == 2
        assert all(cell.value is None for cell in sheet[2])
    with pytest.raises(HTTPException, match="没有识别到"):
        qc_inspection_summary.parse_history(baseline)
    book["ZURU行验货"].append(["ZURU", "PO-A", "US", "A"])
    book["BUZZBEE行验货"].append(["PO-B", "US", "B"])
    stream = BytesIO()
    book.save(stream)
    content, _ = qc_workbook_upload.prepare("history.xlsx", stream.getvalue(), baseline)
    rows, _ = qc_inspection_summary.parse_history(content)
    assert {r["poNo"] for r in rows} == {"PO-A", "PO-B"}
    with pytest.raises(FileExistsError):
        build(tmp_path)
    assert qc_cumulative.template("huaxing") == baseline
    with pytest.raises(HTTPException, match="尚未配置"):
        qc_cumulative.template("huadeng")
    (folder / "initial.xlsx").write_bytes(content)
    with pytest.raises(HTTPException, match="校验未通过"):
        qc_cumulative.template("huaxing")
