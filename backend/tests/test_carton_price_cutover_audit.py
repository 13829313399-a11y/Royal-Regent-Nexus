import csv
import hashlib
import io
import sqlite3
import subprocess
import sys
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.audit_carton_price_cutover import classify, csv_value, pending_proposal
from test_carton_special_requests import FACTORY, isolated_database_directory
from test_carton_warehouse_receiving import continued_legacy_note
from test_molding_sample_api import make_client


def test_spreadsheet_references_are_text_without_changing_amounts():
    for reference in ("=1+2", " +123", "-4+5", "\t@A1"):
        assert csv_value(reference) == "'" + reference
    assert csv_value("DN-0001") == "DN-0001"
    assert csv_value(Decimal("-3.00")) == Decimal("-3.00")
    assert csv_value(None) is None


@pytest.mark.parametrize("cost, payable, fixed_free, expected", [
    (None, None, False, "双边均未知"),
    (2, None, False, "仅库存已补"),
    (None, 3, False, "仅应付已确认"),
    (2, 3, False, "双边不同价"),
    (3, 3, False, "双边一致"),
    (2, 0, True, "明确免费"),
])
def test_price_states_and_finished_proposal(cost, payable, fixed_free, expected):
    proposal = {"id": "p1", "status": "PENDING_SUPPLIER"}
    row = dict(cost=cost, payable=payable, review=None, evidence=None, invalid=[],
               fixed_free=fixed_free, binding=("REGULAR", "delivery", "paper"),
               receipt=SimpleNamespace(status="POSTED"), line=SimpleNamespace(effective_quantity=2),
               state={"proposal": proposal})
    assert classify(row) == expected + " / 在途提议"
    assert pending_proposal(row)["id"] == "p1"
    for status in ("APPLIED", "WITHDRAWN", "SUPERSEDED"):
        proposal["status"] = status
        assert classify(row) == expected
        assert pending_proposal(row) is None


def test_cli_reads_only_selected_receipt_lines_and_preserves_snapshot(monkeypatch, tmp_path):
    snapshot = tmp_path / "收料 #1.sqlite"
    with make_client(monkeypatch) as client:
        first, second, _ = continued_legacy_note(client, "1")
        from app.db import engine
        with engine.connect() as source, closing(sqlite3.connect(snapshot)) as target:
            source.connection.driver_connection.backup(target)

    script = Path(__file__).resolve().parents[1] / "scripts" / "audit_carton_price_cutover.py"
    before = hashlib.sha256(snapshot.read_bytes()).digest()

    def run(factory):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(script), "--sqlite", str(snapshot), "--factory", factory],
            cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=60,
        )

    result = run(FACTORY)
    assert result.returncode == 0, result.stderr
    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    assert {row["收料行"] for row in rows} == {item["lines"][0]["id"] for item in (first, second)}
    assert len(rows) == 2
    for row in rows:
        assert row["厂区"] == FACTORY
        assert Decimal(row["库存当前价"]) == 1
        assert row["应付当前价"] == ""
        assert "仅库存已补" in row["分类"]
    other = run("huakang-a")
    assert other.returncode == 0, other.stderr
    assert other.stdout.splitlines() == result.stdout.splitlines()[:1]
    blank = run(" ")
    assert blank.returncode == 2 and not blank.stdout
    assert hashlib.sha256(snapshot.read_bytes()).digest() == before
