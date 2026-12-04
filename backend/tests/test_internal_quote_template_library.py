from io import BytesIO
from urllib.parse import quote as url_quote
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from app.services.internal_quote_import import IMPORT_TYPE_DEPARTMENTS, find_header, parse_internal_quote_workbook, workbook_rows
from app.services.internal_quote_templates import build_internal_quote_download_template
from test_internal_quote_api import ALL_SECTION_CODES, create_payload, login, logout, make_client


def test_library_before_quote_creation_and_archive_matches_every_shortcut(monkeypatch):
    base = "/api/internal-quotes/templates"
    routes = [base, base + "/painting/download", base + "/bundle"]
    scope = {"factory_id": "huaxing"}
    with make_client(monkeypatch) as client:
        for route in routes:
            assert client.get(route, params=scope).status_code == 401
        login(client, "library_unassigned", "group_molding_readonly", "molding")
        for route in routes:
            assert client.get(route, params=scope).status_code == 403
        logout(client)
        login(client, "library_engineer", "engineer", "engineering")
        for route in routes:
            assert client.get(route, params={"factory_id": "huadeng"}).status_code == 403
            assert client.get(route, params={"factory_id": "group"}).status_code == 422
            assert client.get(route).status_code == 422
        listing = client.get(base, params=scope)
        assert listing.status_code == 200
        items = listing.json()
        assert {item["import_type"] for item in items} == set(IMPORT_TYPE_DEPARTMENTS)
        assert len({item["department"] for item in items}) == 8
        response = client.get(base + "/bundle", params=scope)
        assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
        assert client.get(base + "/unknown/download", params=scope).status_code == 400
        logout(client)
        login(client, "library_sales", "sales_customer_owner", "sales-business")
        created = client.post("/api/internal-quotes", json=create_payload(suffix="LIBRARY", participating_sections=ALL_SECTION_CODES))
        assert created.status_code == 201
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            assert sorted(archive.namelist()) == sorted(f"{item['department_name']}/{item['file_name']}" for item in items)
            for item in items:
                kind, name = item["import_type"], item["file_name"]
                single = client.get(f"{base}/{kind}/download", params=scope)
                shortcut = client.get(f"/api/internal-quotes/{created.json()['id']}/imports/{kind}/template",
                                      params={"series_template": "true"} if kind == "painting" else {})
                assert single.status_code == shortcut.status_code == 200
                assert single.content == shortcut.content == archive.read(f"{item['department_name']}/{name}")
                assert single.headers["content-disposition"] == shortcut.headers["content-disposition"] == (
                    f"attachment; filename*=UTF-8''{url_quote(name)}")


@pytest.mark.parametrize("kind", [*IMPORT_TYPE_DEPARTMENTS, "legacy-painting"])
def test_published_files_have_recognizable_headers_and_no_sample_costs(kind):
    import_type = "painting" if kind == "legacy-painting" else kind
    data, _ = build_internal_quote_download_template(import_type, series_painting=kind != "legacy-painting")
    find_header(workbook_rows(data, allow_xls=True), import_type)
    if kind == "mold":
        assert parse_internal_quote_workbook(data, import_type).row_count == 0
    else:
        with pytest.raises(ValueError, match="没有|未找到"):
            parse_internal_quote_workbook(data, import_type)
    if kind == "hair":
        assert data.startswith(bytes.fromhex("D0CF11E0A1B11AE1"))
    else:
        with ZipFile(BytesIO(data)) as book:
            assert not any(path.startswith(("xl/media/", "xl/externalLinks/", "xl/embeddings/", "xl/comments")) for path in book.namelist())
    if kind == "painting":
        book = load_workbook(BytesIO(data))
        try:
            sheet = book.active
            for row in (6, 22, 38):
                assert sheet[f"Z{row}"].value == "Panton号"
                assert sheet[f"AA{row}"].value == sheet[f"D{row}"].value == "夹模"
            assert all(sheet.column_dimensions[letter].hidden for letter in "DEFGHIJKLMNOPQRSTUVWXY")
            assert not sheet.column_dimensions["Z"].hidden
        finally:
            book.close()


@pytest.mark.parametrize(("kind", "cells"), [
    ("mold", {"A12": "M01", "B12": "测试模具", "C12": "ABS", "H12": 1234}),
    ("hardware", {"A8": "测试外购", "C8": "M3", "D8": 2, "F8": 0.3}),
    ("auxiliary", {"A8": "测试辅料", "C8": "M2", "D8": 1, "F8": 0.5}),
    ("electronic", {"A7": "测试电子件", "B7": "3V", "C7": 2, "D7": 1.2}),
    ("assembly", {"C3": "测试组装", "D3": "测试工序", "E3": 1500, "F3": 2}),
    ("sewing", {"A2": "测试款", "A3": "测试布", "B3": "前片", "F3": 2, "G3": 5, "H3": 0.84, "J3": 1}),
    ("molding", {"A2": "测试模具", "B2": "M01", "C2": "ABS", "D2": "750SW", "F2": 20, "I2": 1, "K2": 2400}),
    ("slush", {"A2": "T01", "B2": "测试胶件", "C2": "PVC", "D2": 12, "E2": 1000, "F2": 1, "G2": 2.5}),
])
def test_one_product_filled_in_downloaded_template_creates_one_import_row(kind, cells):
    data, _ = build_internal_quote_download_template(kind)
    book = load_workbook(BytesIO(data))
    sheet = next(s for s in book if "明细" in s.title) if kind == "sewing" else book.active
    for address, value in cells.items():
        sheet[address] = value
    output = BytesIO()
    book.save(output)
    book.close()
    assert parse_internal_quote_workbook(output.getvalue(), kind).row_count == 1


def test_electronic_template_preserves_additional_cost_inputs_and_profit():
    data, _ = build_internal_quote_download_template("electronic")
    book = load_workbook(BytesIO(data))
    sheet = book.active
    for address, value in {"A7": "测试零件", "C7": 1, "D7": 3, "E38": 1.25, "E39": 0.5}.items():
        sheet[address] = value
    output = BytesIO()
    book.save(output)
    book.close()
    result = parse_internal_quote_workbook(output.getvalue(), "electronic")
    assert result.row_count == 1
    assert result.payload_fragment["bonding_rmb"] == "1.2500"
    assert result.payload_fragment["smt_rmb"] == "0.5000"
    assert result.payload_fragment["profit_rate_percent"] == "10.0000"
