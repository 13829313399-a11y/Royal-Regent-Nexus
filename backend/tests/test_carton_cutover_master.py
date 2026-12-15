"""Cutover field reconciliation, fixed vendor identity and reuse of active originals."""
from hashlib import sha256
from io import BytesIO
import json
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import load_workbook
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from test_carton_asset_order_scope import ref
from test_carton_asset_quick import BASE as ASSETS, F, action, enable, grant, ok
from test_carton_mark_asset_images import photo_bytes
from test_carton_supplier_portal import grant_supplier_permissions, setup_portal, supplier_login
from test_molding_sample_api import login_as, make_client


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")


def test_existing_fixed_code_keeps_original_id_and_status():
    from app.models.carton_procurement import CartonSupplier
    from app.services.carton_procurement import (
        ALLOWED_FACTORY_IDS, CARTON_DEFAULT_SUPPLIER_CODE, configured_dongkang_supplier, seed_carton_supplier_defaults,
    )
    from app.services.carton_supplier_portal import fixed_supplier

    engine = create_engine("sqlite://")
    CartonSupplier.__table__.create(engine)
    with Session(engine) as db:
        for id_, factory, code, status in (
            ("retained", "huaxing", CARTON_DEFAULT_SUPPLIER_CODE, "ACTIVE"),
            ("disabled", "huakang-a", CARTON_DEFAULT_SUPPLIER_CODE, "INACTIVE"),
            ("same-name", "huaxing", "UNRELATED", "ACTIVE"),
        ):
            db.add(CartonSupplier(id=id_, factory_id=factory, supplier_code=code, supplier_name="同名",
                                  status=status, created_at="2026-01-01", updated_at="2026-01-01"))
        db.commit()
        assert seed_carton_supplier_defaults(db) == len(ALLOWED_FACTORY_IDS) - 2
        assert seed_carton_supplier_defaults(db) == 0
        assert fixed_supplier(db, "huaxing").id == "retained"
        assert configured_dongkang_supplier(db, "huakang-a").id == "disabled"
        with pytest.raises(HTTPException) as error:
            fixed_supplier(db, "huakang-a")
        assert error.value.status_code == 409
        assert db.get(CartonSupplier, "same-name").supplier_code == "UNRELATED"
        assert {row.factory_id for row in db.scalars(select(CartonSupplier)
                .where(CartonSupplier.supplier_code == CARTON_DEFAULT_SUPPLIER_CODE))} == ALLOWED_FACTORY_IDS


def test_field_workbook_shows_only_factory_mapping_and_blank_reconciliation(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.services.carton_supplier_portal import fixed_supplier
        login_as(client, "warehouse_keeper")
        url = "/api/carton-procurement/master-data/cutover/field-workbook"
        response = client.get(url, params=F)
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        book = load_workbook(BytesIO(response.content))
        with SessionLocal() as db:
            fixed = fixed_supplier(db, F["factory_id"])
            assert list(book["东康身份"].values)[1][:4] == (F["factory_id"], fixed.supplier_code, fixed.id, "启用")
            assert list(book["月首往来底表"].values)[1][:2] == (F["factory_id"], fixed.supplier_code)
        for name in ("客户责任", "纸品包装", "仓库仓位", "价格币种", "箱唛对应"):
            assert book[name].max_row == 1
        assert "我方凭证号／依据" in next(book["月首往来底表"].values)
        assert client.get(url, params={"factory_id": "huadeng"}).status_code == 403
        login_as(client, "engineer")
        assert client.get(url, params=F).status_code == 403


def test_unfinished_order_without_customer_po_reuses_active_original_and_supplier_visibility(monkeypatch):
    with make_client(monkeypatch) as client:
        unrelated = setup_portal(client)
        login_as(client, "admin")
        # A retained pre-ownership original belongs to the original uploader's business entry.
        monkeypatch.setenv("CARTON_ASSET_V1_ENABLED", "false")
        old_bytes = photo_bytes(color="green")
        archive_api = "/api/carton-mark/assets"
        old = ok(client.post(archive_api + "/batch", data={**F, "options_json": json.dumps([{
            "status": "READY", "sharing_mode": "INTERNAL", "request_id": uuid4().hex}])},
            files={"files": ("retained.png", old_bytes, "image/png")}))[0]["asset"]
        enable(monkeypatch)
        images = [photo_bytes(color="red"), photo_bytes(color="blue")]

        def create_version(content, previous=None):
            metadata = dict(request_id=uuid4().hex, owner_department="pmc-warehouse", association="NONE",
                            target_scope="WAREHOUSE", sharing_mode="SUPPLIER")
            if previous:
                metadata.update(previous_asset_id=previous["id"], previous_revision=previous["revision"])
            asset = ok(client.post(ASSETS, params=F, data={"metadata": json.dumps(metadata)},
                                   files={"file": ("original.png", content, "image/png")}))
            return ok(action(client, asset, "READY"))

        first = create_version(images[0])
        active = create_version(images[1], first)
        assert active["workflow"]["version"] == 2 and active["can_associate"]
        url = "/api/carton-procurement/opening-purchases"
        template = client.get(url + "/template", params=F)
        assert template.status_code == 200
        sheet = load_workbook(BytesIO(template.content))
        source_no = "OPEN-00001"
        sheet["在途采购期初"].append(["2026-06-01", source_no, "DICKIE", "SC912345678", "001923456",
              "", "2026-05-16", "2026-06-10", "外箱", "A33", "30x20x15", "cm", "个", 12, 3, "2.05", "CNY", "正单", ""])
        stream = BytesIO()
        sheet.save(stream)
        files = {"file": ("opening.xlsx", stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        preview = ok(client.post(url + "/preview", data=F, files=files))
        assert preview["errors"] == [] and preview["rows"][0]["order_no"] == source_no
        confirmed = ok(client.post(url + "/confirm", data={**F, "expected_fingerprint": preview["fingerprint"]}, files=files))
        assert confirmed["imported_count"] == 1
        grant("warehouse_keeper", "pmc-warehouse", True)
        login_as(client, "warehouse_keeper")
        assert ok(client.get(f"{ASSETS}/{active['id']}", params=F))["can_associate"]
        candidates = ok(client.get(ASSETS + "/candidates", params={
            **F, "owner_department": "pmc-warehouse", "target_scope": "WAREHOUSE", "asset_id": active["id"],
        }))["items"]
        found = [row for row in candidates if row["kind"] == "REGULAR" and row["order_no"] == source_no]
        assert len(found) == 1 and found[0]["id"] != unrelated["id"]
        linked = ok(client.post(f"{ASSETS}/{active['id']}/associations", params=F, json={
            "revision": active["revision"], "request_id": uuid4().hex, "target_scope": "WAREHOUSE", "targets": [ref(found[0])],
        }))
        assert linked["id"] == active["id"] and linked["workflow"]["version"] == 2
        assert [(r["kind"], r["id"]) for r in linked["targets"]] == [("REGULAR", found[0]["id"])]
        assert linked["sharing_mode"] == active["sharing_mode"] == "SUPPLIER"
        for asset, content, expected_state in zip([first, linked], images, ["HISTORY", "READY"], strict=True):
            details = ok(client.get(f"{ASSETS}/{asset['id']}", params=F))
            assert details["sha256"] == sha256(content).hexdigest() and details["workflow"]["status"] == expected_state
            assert client.get(f"{ASSETS}/{asset['id']}/document", params=F).content == content
        purchase_files = ok(client.get("/api/carton-mark/assets", params={**F, "order_id": found[0]["id"]}))
        assert active["id"] in {row["id"] for row in purchase_files}
        check_retained_original(client, archive_api, old, old_bytes, found[0]["id"])
        grant_supplier_permissions(permissions=("carton_asset:read",))
        supplier_login(client)
        supplier_assets = ok(client.get("/api/carton-supplier/carton-mark/assets", params=F))
        projected = next(row for row in supplier_assets if row["id"] == active["id"])
        assert found[0]["id"] in {row["id"] for row in projected["orders"]}
        assert client.get(f"{ASSETS}/{active['id']}/document", params={**F, "supplier_view": True}).content == images[1]
        assert old["id"] not in {row["id"] for row in supplier_assets}


def check_retained_original(client, archive_api, old, content, order_id):
    details = ok(client.get(f"{ASSETS}/{old['id']}", params=F))
    assert details["legacy_source"] and not details["can_manage_original"]
    assert client.get(f"{ASSETS}/{old['id']}/document", params=F).content == content
    login_as(client, "admin")
    editable = ok(client.get(f"{ASSETS}/{old['id']}", params=F))
    assert editable["legacy_source"] and editable["can_manage_original"]
    rows = ok(client.get(archive_api + "/binding-targets", params=F))
    target = next(row for row in rows if row["order_id"] == order_id)
    linked = ok(client.put(f"{archive_api}/{old['id']}/associations", params=F, json={
        "revision": editable["revision"], "request_id": uuid4().hex, "targets": [{
            "order_id": order_id, "order_kind": target["order_kind"], "expected_revision": target["revision"],
            "issue_id": target["issue_id"], "line_id": "",
        }]}))
    assert linked["id"] == old["id"] and order_id in linked["bound_order_ids"]
    assert client.get(f"{ASSETS}/{old['id']}/document", params=F).content == content
