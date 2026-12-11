import io

import pytest
from fastapi import HTTPException
from pypdf import PdfReader

from test_molding_sample_api import make_client
from test_carton_supplier_mark_check import prepare, SCOPE
from test_carton_supplier_portal import revoke_supplier_permission, restore_supplier_permission
from test_carton_mark_api import _pdf_bytes, _workbook_bytes

BASE = "/api/carton-supplier/carton-mark/generate-pdf-draft"


def test_draft_upload_needs_neither_factory_nor_order_but_rechecks_access_and_never_saves(monkeypatch):
    with make_client(monkeypatch) as client:
        prepare(client)
        from app.services import carton_supplier_mark_draft as draft, carton_mark_model
        from app.db import SessionLocal
        from app.models.carton_mark import CartonMarkAsset, CartonMarkTemplate
        from sqlalchemy import select, func
        calls = []
        def render(original):
            calls.append(original)
            assert set(original) == {"excel_file_name", "excel_bytes"}
            return _pdf_bytes(), 1, ["仅供审阅"]
        monkeypatch.setattr(draft, "prepare", render)
        monkeypatch.setattr(carton_mark_model, "status", lambda: {"available": True})
        assert client.get("/api/carton-supplier/carton-mark/pdf-draft-status").json()["available"]
        files = {"excel": ("original.xlsx", _workbook_bytes())}
        response = client.post(BASE, files=files)
        assert response.status_code == 200, response.text
        assert response.content == _pdf_bytes() and response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-carton-pdf-pages"] == "1"
        assert calls[0]["excel_file_name"] == "original.xlsx"
        assert client.post(BASE, data={"factory_id": "huakang-b"}, files=files).status_code == 403
        assert client.post(BASE, data={"engine": "deepseek_zumiez"}, files=files).status_code == 422
        assert client.post(BASE, data={"excel_asset_id": "excel-source"}, files=files).status_code == 422
        assert len(calls) == 1
        def revoked(original):
            revoke_supplier_permission("carton_supplier:edit")
            return render(original)
        monkeypatch.setattr(draft, "prepare", revoked)
        assert client.post(BASE, files=files).status_code == 403
        assert client.get("/api/carton-supplier/carton-mark/pdf-draft-status").status_code == 403
        restore_supplier_permission("carton_supplier:edit")
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonMarkAsset)) == 1
            assert db.scalar(select(func.count()).select_from(CartonMarkTemplate)) == 0


def test_stored_draft_rechecks_factory_visibility_and_source_revision_without_order(monkeypatch):
    with make_client(monkeypatch) as client:
        _, payload, excel = prepare(client)
        from app.services import carton_supplier_mark_draft as draft
        from app.db import SessionLocal
        from app.models.carton_mark import CartonMarkAsset
        calls = []
        def render(original):
            calls.append(original)
            assert original["excel_bytes"] == excel
            return _pdf_bytes(), 1, []
        monkeypatch.setattr(draft, "prepare", render)
        body = dict(**SCOPE, excel_asset_id=payload["excel_asset_id"], expected_revision=payload["expected_revision"])
        response = client.post(BASE, data=body)
        assert response.status_code == 200, response.text
        assert client.post(BASE, data={**body, "expected_revision": 99}).status_code == 409
        assert client.post(BASE, data={**body, "excel_asset_id": "foreign"}).status_code == 404
        assert client.post(BASE, data={**body, "factory_id": "huakang-b"}).status_code == 403
        assert len(calls) == 1
        def changed(original):
            with SessionLocal() as db:
                db.get(CartonMarkAsset, "excel-source").revision += 1
                db.commit()
            return render(original)
        monkeypatch.setattr(draft, "prepare", changed)
        assert client.post(BASE, data=body).status_code == 409


def test_native_draft_uses_isolated_office_options_and_removes_working_files(monkeypatch, tmp_path):
    from app.services import carton_supplier_mark_draft as draft
    from app.services.document_tools import office_engine
    monkeypatch.setattr(draft, "root", lambda: tmp_path)
    inputs = []
    workbook_bytes = _workbook_bytes()
    def render(source, output, options, work, cancelled):
        inputs.append(source)
        assert options == {"secure_load": True, "recalculate": False}
        assert source.read_bytes() == workbook_bytes and not cancelled()
        output.write_bytes(_pdf_bytes())
    monkeypatch.setattr(office_engine, "render_office", render)
    original = draft.original("../../original.xlsx", workbook_bytes)
    content, pages, notes = draft.prepare(original)
    assert len(PdfReader(io.BytesIO(content)).pages) == pages == 1 and notes
    assert all(not source.exists() for source in inputs) and not list(tmp_path.iterdir())
    with pytest.raises(HTTPException):
        draft.original("original.pdf", _workbook_bytes())
