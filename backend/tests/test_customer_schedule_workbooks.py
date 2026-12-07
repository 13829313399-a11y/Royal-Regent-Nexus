from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from test_buzzbee_workbook_collaboration import accounts, ok, simultaneous


def file_bytes(*, lanes=("ITEM表",), extra_row=False, label="原件", reordered=False):
    book = Workbook()
    book.remove(book.active)
    for name in ("接单表", "正单评审表", *lanes):
        sheet = book.create_sheet(name)
        sku, qty, po = ("产品编号", "数量", "PO号")
        headers = [qty, sku, po] if reordered else [po, sku, qty]
        sheet.append(headers)
        if name not in lanes or name == lanes[0]:
            sheet.append([{"产品编号":"ITEM1","数量":10,"PO号":"P1"}[h] for h in headers])
            if extra_row:
                sheet.append([{"产品编号":"UNCONFIRMED","数量":25,"PO号":"NEW"}[h] for h in headers])
    book.create_sheet("客户说明")["A1"] = label
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def endpoint(customer):
    return "/api/customer-order-ledger/workbooks/" + customer


def upload(client, customer, content, revision, factory="huaxing"):
    return client.post(endpoint(customer)+"/import", params={"factory_id":factory},
                       data={"expected_revision":revision}, files={"file":("客户排期.xlsx",content)})


def read(client, customer, sheet="order", factory="huaxing"):
    return ok(client.get(endpoint(customer),params={"factory_id":factory,"sheet":sheet,"whole_sheet":True}))


def test_authoritative_reupload_layout_and_isolation(accounts):
    client = accounts("schedule_template")
    source = file_bytes()
    for customer in ("edu","dickie"):
        assert ok(upload(client,customer,source,0))["imported"] == 3
    start = read(client,"edu")
    original = start["rows"][0]
    change = dict(sheet="order", row_id=original["id"], field="quantity", base_value="10", base_version=0, value="99")
    def patch(customer):
        return client.patch(endpoint(customer)+"/cells",params={"factory_id":"huaxing"},json={"edits":[change]})
    assert patch("dickie").status_code == 404
    assert ok(patch("edu"))["updated"] == 3
    assert read(client,"dickie")["rows"][0]["values"]["quantity"] == "10"
    assert upload(client,"edu",source,start["revision"]).status_code == 409
    current = read(client,"edu")
    assert ok(upload(client,"edu",source,current["revision"]))["updated"] == 3
    current = read(client,"edu")
    new = file_bytes(lanes=("ITEM表","ITEM表-工具"), extra_row=True, label="新版附页", reordered=True)
    report = ok(upload(client,"edu",new,current["revision"]))
    assert report["unmatched"] == 3
    current = read(client,"edu")
    assert current["rows"][0]["id"] == original["id"]
    assert current["total"] == 1 and len(current["sheets"]) == 4
    assert current["sheets"][0]["columns"][0]["key"] == "quantity"
    response = client.get(endpoint("edu")+"/export",params={"factory_id":"huaxing"})
    out = load_workbook(BytesIO(response.content))
    assert out["接单表"]["A2"].value == 10 and out["接单表"]["C3"].value is None
    assert out["客户说明"]["A1"].value == "新版附页"
    assert ok(upload(client,"edu",new,current["revision"]))["duplicate"]
    assert len(read(client,"dickie")["sheets"]) == 3


def test_confirmed_po_fills_only_uploaded_customer_tabs_once(accounts):
    client = accounts("schedule_po")
    from app.api.customer_order_ledger import transaction
    from app.db import SessionLocal
    from app.services.customer_order_ledger import import_preview
    content = file_bytes(lanes=("ITEM表-甲","ITEM表-乙"))
    assert ok(upload(client,"dickie",content,0))["initialized"]
    assert ok(upload(client,"edu",file_bytes(),0))["initialized"]
    def save(customer, lane=""):
        with SessionLocal() as db:
            details = [dict(id="1", po_no="PO-02", reference_no="SO-02", product_no="ALT-1",
                            quantity=20, item_sheet_name=lane)]
            return transaction(db,lambda: import_preview(db,preview=dict(factory_id="huaxing",customer_code=customer,rows=details),
                         files=[("order.pdf",b"fixture","formal")],source_kind="formal",actor="test",reason="",
                         controls={},sync_buzzbee=True))["schedule_sync"]
    assert sorted(r["added"] for r in simultaneous(lambda:save("edu"),lambda:save("edu"))) == [0,3]
    assert save("dickie")["added"] == 2
    assert save("dickie","ITEM表-乙")["added"] == 1
    assert save("dickie","ITEM表-乙")["added"] == 0
    tabs = read(client,"dickie")["sheets"]
    second = next(t for t in tabs if t["label"] == "ITEM表-乙")
    assert read(client,"dickie",second["key"])["rows"][0]["values"]["product_no"] == "ALT-1"


def test_registered_reordered_file_through_normal_po_preview_and_save(accounts, monkeypatch, tmp_path):
    from test_green_toys_po_integrity import html_po
    from app.services import customer_order_jobs
    monkeypatch.setattr(customer_order_jobs, "LOCK_PATH", tmp_path/"customer-schedule-worker.lock")
    client = accounts("schedule_green",factory="huakang-a")
    content = file_bytes()
    assert ok(upload(client,"green-toys",content,0,"huakang-a"))["initialized"]
    params = dict(factory_id="huakang-a",received_date="2026-11-12")
    files = [("po_files",("Purchase Order_7848.html",html_po())),("schedule_file",("客户排期.xlsx",content))]
    preview = ok(client.post("/api/customer-orders/green-toys/preview-batch", data=params,files=files))
    assert len(preview["rows"]) == 8
    confirmed = dict(**params,confirmed="true",preview_fingerprint=preview["preview_fingerprint"])
    receipt = ok(client.post("/api/customer-order-ledger/imports/green-toys",data=confirmed,files=files))
    assert receipt["schedule_sync"]["added"] == 24
    assert read(client,"green-toys","order","huakang-a")["total"] == 9
    receipt = ok(client.post("/api/customer-order-ledger/imports/green-toys",data=confirmed,files=files))
    assert receipt["schedule_sync"]["added"] == 0


@pytest.mark.parametrize("manual", [False, True])
def test_registered_layout_validates_confirmations_against_the_adapted_preview(manual):
    from app.api import customer_order as routes
    from test_green_toys_po_integrity import html_po

    params = dict(customer_code="green-toys", factory_id="huakang-a", received_date="2026-11-12",
                  registered_layout=True, schedule_file_name="客户排期.xlsx", schedule_content=file_bytes(),
                  po_files=[("Purchase Order_7848.html", html_po().replace(b"11/10/2026", b""))])
    preview = routes._create_mapped_customer_preview(**params)
    row = preview["rows"][0]
    issue = next(issue for issue in row["issues"] if issue["field"] == "requested_ship_date")
    key = issue["skip_key"]
    overrides = [{"row_id": row["id"], "issue_key": key, "field": "requested_ship_date", "value": "2026-11-16"}] if manual else []
    content, _, result = routes._export_mapped_customer_schedule(**params, skipped_issue_keys={key}, manual_overrides=overrides)
    assert len(result["rows"]) == 8
    assert load_workbook(BytesIO(content))["客户说明"]["A1"].value == "原件"
    if manual:
        assert result["rows"][0]["requested_ship_date"] == "2026-11-16"


def test_schema_change_rejects_old_empty_cell_and_preserves_custom_number_type(accounts):
    client = accounts("schedule_columns")
    def sample(labels):
        original = load_workbook(BytesIO(file_bytes()))
        for sheet in (original["接单表"],original["正单评审表"]):
            for position,text in enumerate(labels,4):
                sheet.cell(1,position,text)
            sheet["F2"] = 15
        output = BytesIO()
        original.save(output)
        return output.getvalue()
    initial = sample(["跟单人","卸货港","其他费用"])
    ok(upload(client,"edu",initial,0))
    first = read(client,"edu")
    stale = dict(row_id=first["rows"][0]["id"],sheet="order",field="order_D",
                 base_version=0,base_value="",value="跟客甲")
    ok(upload(client,"edu",sample(["卸货港","跟单人","其他费用"]),first["revision"]))
    def write(edit):
        return client.patch(endpoint("edu")+"/cells",params={"factory_id":"huaxing"},json={"edits":[edit]})
    response = write(stale)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "layout_changed"
    current = read(client,"edu")["rows"][0]
    ok(write({**stale,"field":"order_F","base_version":current["versions"]["order_F"],"base_value":"15","value":"20"}))
    output = load_workbook(BytesIO(client.get(endpoint("edu")+"/export",params={"factory_id":"huaxing"}).content))
    assert output["接单表"]["D2"].value is None and output["接单表"]["F2"].value == 20

@pytest.mark.parametrize("split_categories", [False, True])
def test_custom_mix_export_keeps_group_headings_above_each_category(monkeypatch, split_categories):
    from app.services import customer_order_caixing, customer_schedule_adapter
    from test_caixing_unified_feedback import args
    from test_customer_order_caixing import PLAYMATES_PO_TEXT

    monkeypatch.setattr(customer_order_caixing, "_extract_pdf_text", lambda *_: PLAYMATES_PO_TEXT)
    params = args()
    book = load_workbook(BytesIO(params["schedule_content"]))
    for sheet in book:
        sheet["A3"].value, sheet["B3"].value = sheet["B3"].value, sheet["A3"].value
    first = book["ITEM表"]
    first.title = "ITEM表-甲"
    second = book.copy_worksheet(first)
    second.title = "ITEM表-乙"
    first["H4"] = "58121 E8"
    (second if split_categories else first)["H5"] = "58122 E8"
    book.create_sheet("客户说明")["A1"] = "请保留此页"
    output = BytesIO()
    book.save(output)
    params["schedule_content"] = output.getvalue()

    result, _, _ = customer_schedule_adapter.process(params, exporting=True)
    actual = load_workbook(BytesIO(result))
    assert actual["客户说明"]["A1"].value == "请保留此页"
    expected = {"接单表":2, "正单评审表":2, "ITEM表-甲":1 if split_categories else 2,
                "ITEM表-乙":1 if split_categories else 0}
    for name, count in expected.items():
        sheet = actual[name]
        is_item = name.startswith("ITEM")
        po_column, quantity_column = (6, 11) if is_item else (5, 10)
        rows = [n for n in range(4, sheet.max_row+1) if sheet.cell(n, po_column).value == "OG-1931815"]
        assert len(rows) == (count + 1 if count else 0)
        if rows:
            marker = sheet.cell(rows[0], 1)
            assert marker.value == "混装组头" and marker.font.bold
            assert marker.fill.fgColor.rgb.endswith("DDEBF7")
            assert sheet.cell(rows[0], quantity_column).value is None
            assert all(sheet.cell(n, quantity_column).value == 300 for n in rows[1:])
