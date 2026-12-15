"""Compare external gross only. No supplier data or production files in tests."""
import pytest
from fastapi import HTTPException

from app.services.carton_dongkang_compare import compare_statements
from test_carton_dongkang_reader import _book, _read
from test_carton_master_api import prepare
from test_molding_sample_api import make_client, login_as


def line(no, amount, key, kind="RECEIPT", issues=()):
    return dict(kind=kind, document_no=no, amount=amount, source_key=key, issues=issues,
                acceptance_date="2024-02-20")


def ledger(lines, inbound):
    return dict(factory_id="huakang-a", period="2024-02", currency="CNY", source_fingerprint="test",
                totals=dict(inbound=inbound), lines=lines)


def test_split_receipt_and_separate_credit():
    data = ledger([line("0012", "7.99", "a"), line("0012", "2", "b"),
                   line("0013", "1.01", "c"), line("0012", "-4", "d", "RETURN")], "11.00")
    result = compare_statements(data, [("a.xlsx", _read(_book()))])
    assert [result[k] for k in ("gross", "net", "deducted", "difference")] == ["10.00", "7.00", "3.00", "-1.00"]
    first, second = result["rows"]
    assert first["status"] == "MATCH" and first["sources"] == ["a", "b"] and first["amount"] == "9.99"
    assert second["status"] == "DIFFERENT" and second["difference"] == "-1.00"


def test_missing_sides_pending_review_and_duplicates():
    data = ledger([line("12", "9.99", "x"), line("0013", None, "y"),
                   line("0014", "9.99", "z", issues=["凭证缺失"])], None)
    books = [("a.xlsx", _read(_book())), ("b.xlsx", _read(_book({(4, 2): "0014", (5, 2): "0015"})))]
    result = compare_statements(data, books)
    assert [r["status"] for r in result["rows"]] == ["NO_RECEIPT", "UNPRICED", "REVIEW", "NO_RECEIPT", "NO_BILL"]
    assert result["gross"] == "20.00" and result["difference"] is None
    with pytest.raises(HTTPException) as conflict:
        compare_statements(data, books + [books[0]])
    assert conflict.value.status_code == 422 and "第 3 份第 4 行" in conflict.value.detail


def test_compare_route_respects_scope_and_formats(monkeypatch):
    endpoint = "/api/carton-procurement/monthly-settlements/compare"
    with make_client(monkeypatch) as client:
        prepare(client)
        params = dict(factory_id="huakang-a", period="2024-02", currency="CNY")
        files = [("files", ("a.xls", _book(legacy=True))), ("files", ("b.xlsx", _book({(4, 2): "02", (5, 2): "03"})))]
        login_as(client, "admin")
        response = client.post(endpoint, data=params, files=files)
        assert response.status_code == 200, response.text
        assert response.json()["gross"] == "20.00" and len(response.json()["rows"]) == 4
        for overrides in [dict(factory_id="huaxing"), dict(period="2024-03"), dict(currency="HKD")]:
            assert client.post(endpoint, data=params | overrides, files=files).status_code == 422
        assert client.post(endpoint, data=params, files=files * 6).status_code == 422
