"""Cutover acceptance against the published workbooks and isolated API database."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Barrier

from openpyxl import load_workbook

from test_molding_sample_api import make_client
from carton_test_data import _customer
from test_carton_opening_preview_api import upload as opening_upload,setup as _base_opening_setup,BATCH

BASE="/api/carton-procurement"
ROOT=Path(__file__).resolve().parents[2]


def opening_setup(client, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services import carton_procurement
    result = _base_opening_setup(client, monkeypatch)
    # The published template now posts its August document dates, not BATCH's date.
    monkeypatch.setattr(carton_procurement, "business_now", lambda: datetime(2026,9,1,10,tzinfo=ZoneInfo("Asia/Shanghai")))
    return result


def examples_as_input(path,main_sheet,example_rows):
    workbook=load_workbook(ROOT/path)
    for target_row,source_row in enumerate(example_rows,3):
        for col,cell in enumerate(workbook["填写示例"][source_row],1):
            workbook[main_sheet].cell(target_row,col,cell.value)
    stream=BytesIO();workbook.save(stream);return stream.getvalue()


def test_actual_opening_template_concurrent_confirmation_one_post_and_row_audit_preserved(monkeypatch):
    with make_client(monkeypatch) as client:
        opening_setup(client,monkeypatch)
        loc=client.post(f"{BASE}/inventory/locations",json={"factory_id":"huaxing","warehouse":"A","bin_code":"A2"})
        assert loc.status_code==201,loc.text
        content=examples_as_input("public/templates/carton-history-inventory-import-template.xlsx","期初库存导入",[6,7,8,9])
        response=opening_upload(client,content);assert response.status_code==200,response.text
        preview=response.json();assert preview["errors"]==[]
        assert preview["skipped_count"]==1 and preview["missing_price_count"]==1
        assert {row["item_no"] for row in preview["rows"]}=={"000203307004","000203307005"}
        assert {row["customer_name"] for row in preview["rows"]}=={"迪奇"}
        barrier=Barrier(2)
        def confirm():
            barrier.wait(timeout=10)
            return opening_upload(client,content,preview=False,token=preview["source_fingerprint"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=[future.result(timeout=30) for future in [pool.submit(confirm),pool.submit(confirm)]]
        # The existing file-admission guard may ask one concurrent upload to retry.
        assert all(response.status_code in {201,429} for response in responses),[response.text for response in responses]
        assert any(response.status_code==201 for response in responses)
        responses=[opening_upload(client,content,preview=False,token=preview["source_fingerprint"])
                   if response.status_code==429 else response for response in responses]
        assert [response.status_code for response in responses]==[201,201],[response.text for response in responses]
        assert sorted(response.json()["imported_count"] for response in responses)==[0,3]
        assert sorted(response.json()["duplicate"] for response in responses)==[False,True]
        physical=client.get(f"{BASE}/inventory/positions",params={"factory_id":"huaxing"}).json()
        assert len(physical)==3
        assert sum(Decimal(row["balance"]) for row in physical if row["unit"]=="个")==300
        assert sum(Decimal(row["balance"]) for row in physical if row["unit"]=="张")==50
        assert next(row for row in physical if row["packaging_type"]=="内箱")["cost_amount"] is None
        assert Decimal(next(row for row in physical if row["packaging_type"]=="外箱")["cost_amount"])==250
        assert Decimal(next(row for row in physical if row["packaging_type"]=="平卡")["cost_amount"])==15
        from app import db as app_db
        from app.models.carton_procurement import CartonAuditEvent
        from sqlalchemy import select
        import json
        with app_db.SessionLocal() as db:
            audits=list(db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.event_type=="HISTORY_INVENTORY_IMPORTED")))
            assert len(audits)==1
            detail=json.loads(audits[0].detail_json)
            assert len(detail["rows"])==3
            assert detail["rows"][0]["legacy_row_no"]=="OPEN-001"
            assert detail["rows"][0]["document_no"]=="OPEN-EXAMPLE"
            assert detail["rows"][0]["source_row"]==3
            assert detail["rows"][0]["movement_id"]


def test_opening_preview_cannot_be_confirmed_in_another_factory(monkeypatch):
    with make_client(monkeypatch) as client:
        opening_setup(client,monkeypatch)
        _customer(client,"迪奇",factory="huadeng")
        opening_content=examples_as_input("public/templates/carton-history-inventory-import-template.xlsx","期初库存导入",[6])
        opening_preview=opening_upload(client,opening_content).json()
        assert opening_preview["errors"]==[]
        foreign_bin=client.post(f"{BASE}/inventory/locations",json={"factory_id":"huadeng","warehouse":"A","bin_code":"A1"})
        assert foreign_bin.status_code==201,foreign_bin.text
        import json
        rejected=client.post(f"{BASE}/inventory/history-imports",params={"factory_id":"huadeng"},
            files={"file":("opening.xlsx",opening_content)},data={"options":json.dumps(BATCH),"expected_preview_fingerprint":opening_preview["source_fingerprint"]})
        assert rejected.status_code==409,rejected.text
        for factory in ("huaxing","huadeng"):
            assert client.get(f"{BASE}/inventory/movements",params={"factory_id":factory}).json()["total"]==0


def test_legacy_unitless_opening_cannot_be_reimported_as_guessed_cm_stock(monkeypatch):
    from test_carton_procurement_api import _history_inventory_workbook_bytes
    from test_carton_opening_preview import workbook
    with make_client(monkeypatch) as client:
        opening_setup(client,monkeypatch)
        response=client.post(f"{BASE}/inventory/locations",json={"factory_id":"huaxing","warehouse":"默认仓","bin_code":"OLD1"})
        assert response.status_code==201,response.text
        row=["PRE-CUTOVER","迪奇","","PO-LEGACY","ITEM-LEGACY","外箱","A33","30*20*15","个",10,2,"CNY","OLD1","2026-08-01","LEGACY-DOC","",None]
        result=opening_upload(client,_history_inventory_workbook_bytes([row]),preview=False,options=None)
        assert result.status_code==201,result.text
        content=workbook([["PO-LEGACY","ITEM-LEGACY","A33外箱",30,20,15,"OLD1",10,2]])
        preview=opening_upload(client,content,options={**BATCH,"warehouse":"默认仓"}).json()
        assert any("未明确尺寸单位" in error for error in preview["errors"])
        rejected=opening_upload(client,content,preview=False,options={**BATCH,"warehouse":"默认仓"},token=preview["source_fingerprint"])
        assert rejected.status_code==422,rejected.text
        assert client.get(f"{BASE}/inventory/movements",params={"factory_id":"huaxing"}).json()["total"]==1
