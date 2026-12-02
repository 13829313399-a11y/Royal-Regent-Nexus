"""HTTP acceptance for the Huaxing BuzzBee workbook, isolated from all live stores."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from importlib import import_module
from io import BytesIO
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from test_molding_sample_api import (
    create_fixed_position_test_user,
    grant_permission_override,
    login_as,
    login_fixed_position_test_user,
    make_client_with_database,
)


BASE = "/api/customer-order-ledger/schedule/buzzbee"
LEDGER = "/api/customer-order-ledger/lines"
FACTORY = {"factory_id": "huaxing"}
ITEMS = {"bullet": "ITEM表-子弹枪", "water": "ITEM表-水枪", "set": "ITEM表-套装", "figure": "ITEM表-公仔"}
SHEETS = {"order": "接单表", "review": "正单评审表", **ITEMS}


@pytest.fixture
def accounts(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    monkeypatch.setenv("BUZZBEE_SCHEDULE_EXCEL_IMPORT", "1")
    database = tmp_path / "orders.sqlite"
    # Start the app exactly once; each TestClient below retains its own real login cookie.
    with make_client_with_database(monkeypatch, database) as server, ExitStack() as clients:
        assert Path(import_module("app.db").engine.url.database).resolve() == database.resolve()

        def login(name, factory="huaxing", role="position_sales_business"):
            client = TestClient(server.app, raise_server_exceptions=False)
            clients.callback(client.close)
            if role is None:
                login_as(client, name)
            else:
                create_fixed_position_test_user(name, role, "sales-business", factory)
                login_fixed_position_test_user(client, name)
            return client

        yield login


def template(*, name="第一版玩具", quantity=120, append_order=False, initial_price=None, duplicate_order=False):
    from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS

    wb = Workbook()
    wb.remove(wb.active)
    for key, label in SHEETS.items():
        sheet = wb.create_sheet(label)
        headers = ITEM_HEADERS if key in ITEMS else ORDER_HEADERS
        for col, header in enumerate(headers, 1):
            sheet.cell(3, col, header)
        indexes = [list(ITEMS).index(key) + 1] if key in ITEMS else [1, 2, 3, 4]
        if duplicate_order and key == "order":
            indexes.append(1)
        if append_order and key in ("order", "review", "water"):
            indexes.append(5)
        for row_num, idx in enumerate(indexes, 4):
            fields = {
                "客出单日期": "2026-11-01", "订单类型": "正单", "Contract No.": f"CT-{idx}",
                "SO#/Reference": f"SO-{idx}", "P/O#:": f"PO-{idx}", "客名": "BuzzBee",
                "产品编号": f"00{idx:03}", "产品中文名称": name, "产品英文名称": "Example",
                "數量": quantity, "装箱": 12, "客要求走货期": "2027-01-15",
                "包装": "试用包装", "备注": f"{key} 原始备注",
            }
            if duplicate_order and key == "order" and row_num == 8:
                fields["數量"] = quantity + 100
            if initial_price is not None:
                fields["单价HK"] = initial_price
            for col, header in enumerate(headers, 1):
                if header in fields:
                    sheet.cell(row_num, col, fields[header])
            if key in ("order", "review"):
                sheet.cell(row_num, headers.index("箱数") + 1, f"=J{row_num}/K{row_num}")
        sheet["A1"] = "合成验收模板"
        sheet.freeze_panes = "H4"
    untouched = wb.create_sheet("工厂查阅说明")
    untouched["A1"] = "合成说明"
    untouched.sheet_state = "hidden"
    output = BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


def ok(response):
    assert 200 <= response.status_code < 300, response.text
    return response.json()


def upload(client, content):
    return client.post(f"{BASE}/import", params=FACTORY, files={
        "file": ("BuzzBee.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    })


def book(client, sheet):
    return ok(client.get(BASE, params={**FACTORY, "sheet": sheet, "page": 1}))


def row(client, sheet, idx=1):
    return next(record for record in book(client, sheet)["rows"] if record["values"]["product_no"] == f"00{idx:03}")


def edit(snapshot, sheet, field, value):
    return {
        "row_id": snapshot["id"], "sheet": sheet, "field": field, "value": value,
        "base_value": snapshot["values"].get(field, ""), "base_version": snapshot["versions"].get(field, 0),
    }


def patch(client, edits):
    return client.patch(f"{BASE}/cells", params=FACTORY, json={"edits": edits})


def simultaneous(*requests):
    barrier = Barrier(len(requests))

    def run(send):
        barrier.wait(timeout=10)
        return send()

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        futures = [pool.submit(run, send) for send in requests]
        return [future.result(timeout=30) for future in futures]


def test_two_authenticated_editors_converge_and_conflicting_paste_is_atomic(accounts):
    alice, bob = accounts("buzzbee_alice"), accounts("buzzbee_bob")
    ok(upload(alice, template()))
    assert {sheet["key"] for sheet in book(alice, "order")["sheets"]} == set(SHEETS)
    for n, sheet in enumerate(ITEMS, 1):
        assert book(bob, sheet)["total"] == 1
        item_record = row(bob, sheet, n)
        assert item_record["values"]["product_name_zh"] == "第一版玩具"
        ok(patch(alice, [edit(item_record, sheet, "packaging", f"{sheet} 独立包装")]))
        assert row(bob, sheet, n)["values"]["packaging"] == f"{sheet} 独立包装"
    order, review, item = row(alice, "order"), row(bob, "review"), row(bob, "bullet")
    assert len({order["id"], review["id"], item["id"]}) == 3

    replies = simultaneous(
        lambda: patch(alice, [edit(order, "order", "product_name_zh", "合成玩具")]),
        lambda: patch(bob, [edit(review, "review", "review_note", "已核包装")]),
    )
    for reply in replies:
        ok(reply)
    for sheet in ("order", "review", "bullet"):
        assert row(bob, sheet)["values"]["product_name_zh"] == "合成玩具"
    assert row(alice, "review")["values"]["review_note"] == "已核包装"
    assert row(alice, "order")["values"]["order_note"] == "order 原始备注"
    assert row(alice, "bullet")["values"]["item_note"] == "bullet 原始备注"

    order, item = row(alice, "order"), row(bob, "bullet")
    competitors = simultaneous(
        lambda: patch(alice, [edit(order, "order", "product_name_zh", "甲的版本")]),
        lambda: patch(bob, [edit(item, "bullet", "product_name_zh", "乙的版本")]),
    )
    assert sorted(r.status_code for r in competitors) == [200, 409], [r.text for r in competitors]
    winner = "甲的版本" if competitors[0].status_code == 200 else "乙的版本"
    for sheet in ("order", "review", "bullet"):
        assert row(bob, sheet)["values"]["product_name_zh"] == winner
    assert row(alice, "order")["versions"]["product_name_zh"] > order["versions"]["product_name_zh"]

    unchanged = row(alice, "review")
    failed_paste = patch(bob, [
        edit(unchanged, "review", "review_note", "不得留下这项编辑"),
        edit(item, "bullet", "product_name_zh", "过期编辑"),
    ])
    assert failed_paste.status_code == 409, failed_paste.text
    after = row(alice, "review")
    assert after["values"] == unchanged["values"] and after["versions"] == unchanged["versions"]
    assert ok(alice.get(LEDGER, params=FACTORY))["total"] == 0


def test_eight_authenticated_editors_keep_distinct_writes_and_only_one_shared_cell_wins(accounts):
    editors = [accounts(f"buzzbee_team_{n}") for n in range(8)]
    ok(upload(editors[0], template()))
    # Four order notes and four review notes occupy eight independent physical cells.
    write_requests = []
    notes = {}
    for n, client in enumerate(editors):
        sheet = "order" if n < 4 else "review"
        order_no = 1 + n % 4
        field = f"{sheet}_note"
        value = f"跟客 {n + 1} 独立备注"
        change = edit(row(client, sheet, order_no), sheet, field, value)
        write_requests.append(lambda c=client, e=change: patch(c, [e]))
        notes[(sheet, order_no, field)] = value
    replies = simultaneous(*write_requests)
    assert [reply.status_code for reply in replies] == [200] * 8, [reply.text for reply in replies]
    for (sheet, order_no, field), expected in notes.items():
        assert row(editors[0], sheet, order_no)["values"][field] == expected

    # Each client reads the same cell version before any of the competing writes starts.
    same_cell_requests = []
    for n, client in enumerate(editors):
        change = edit(row(client, "order"), "order", "product_name_zh", f"跟客 {n + 1} 的候选名称")
        same_cell_requests.append(lambda c=client, e=change: patch(c, [e]))
    competitors = simultaneous(*same_cell_requests)
    winning_indexes = [n for n, reply in enumerate(competitors) if reply.status_code == 200]
    assert len(winning_indexes) == 1, [reply.text for reply in competitors]
    expected_name = f"跟客 {winning_indexes[0] + 1} 的候选名称"
    for n, response in enumerate(competitors):
        if n != winning_indexes[0]:
            assert response.status_code == 409, response.text
            conflict = response.json()["detail"]
            assert conflict["code"] == "cell_conflict"
            assert conflict["current"] == expected_name
    for sheet in ("order", "review", "bullet"):
        assert row(editors[-1], sheet)["values"]["product_name_zh"] == expected_name


def test_reimport_protects_online_edits_skips_new_rows_and_preserves_ledger(accounts):
    alice, bob = accounts("buzzbee_alice"), accounts("buzzbee_bob")
    # Seed a matching genuine ledger record through the existing import service.
    from test_customer_order_ledger import preview
    source = preview(qty="300", reference="SO-1")
    source["rows"][0].update(product_no="00001", contract_no="CT-1", po_no="PO-1")
    with import_module("app.db").SessionLocal() as db:
        ledger = import_module("app.services.customer_order_ledger")
        result = ledger.import_preview(db, preview=source, files=[("PO.pdf", b"fixture", "formal")],
                                       source_kind="formal", actor="验收业务", reason="合成文件", controls={})
        db.commit()
        line_id = result["items"][0]["id"]
    url = f"{LEDGER}/{line_id}"
    line = ok(alice.get(url, params=FACTORY))["line"]
    ok(alice.post(f"{url}/dispatch", params=FACTORY, json={"expected_revision": line["revision"], "recipients": ["pmc"]}))
    line = ok(alice.get(url, params=FACTORY))["line"]
    ok(alice.post(f"{url}/shipments", params=FACTORY, json={
        "expected_revision": line["revision"], "quantity": "12", "ship_date": "2026-11-29",
        "document_no": "SYNTHETIC-001", "idempotency_key": "synthetic-shipment",
    }))
    before = ok(alice.get(url, params=FACTORY))

    ok(upload(alice, template()))
    first = row(alice, "review")
    ok(patch(bob, [edit(first, "review", "product_name_zh", "线上核定名称")]))
    ok(upload(alice, template(name="重新导入的名称", quantity=240, append_order=True, initial_price=12)))
    assert book(bob, "order")["total"] == 4
    assert book(bob, "water")["total"] == 1
    assert row(bob, "order")["values"]["product_name_zh"] == "线上核定名称"
    assert row(bob, "review")["id"] == first["id"]
    assert str(row(bob, "bullet")["values"]["quantity"]) == "240"
    assert row(bob, "set", 3)["values"]["product_name_zh"] == "重新导入的名称"
    assert row(bob, "order")["display"]["carton_count"] == "20"
    assert row(bob, "order")["values"]["unit_price_hkd"] == "12"
    assert "unit_price_hkd" not in row(bob, "bullet")["values"]
    # An intervening file matching the online value must not erase its protection.
    ok(upload(alice, template(name="线上核定名称", quantity=240, initial_price=12)))
    ok(upload(alice, template(name="第三版名称", quantity=240, initial_price=12)))
    assert row(bob, "order")["values"]["product_name_zh"] == "线上核定名称"
    assert row(bob, "bullet")["values"]["product_name_zh"] == "线上核定名称"
    assert row(bob, "set", 3)["values"]["product_name_zh"] == "第三版名称"
    assert book(alice, "order")["can_export"] is True
    exported = alice.get(f"{BASE}/export", params=FACTORY)
    assert exported.status_code == 200, exported.text[:200]
    wb = load_workbook(BytesIO(exported.content), read_only=True, data_only=False)
    try:
        assert set(SHEETS.values()) <= set(wb.sheetnames)
        assert wb["接单表"]["H4"].value == "线上核定名称"
        assert wb["正单评审表"]["H4"].value == "线上核定名称"
        assert wb["ITEM表-子弹枪"]["I4"].value == "线上核定名称"
        assert float(wb["ITEM表-子弹枪"]["K4"].value) == 240
        assert wb["接单表"]["L4"].value == "=J4/K4"
        assert wb["工厂查阅说明"].sheet_state == "hidden"
        assert wb["工厂查阅说明"]["A1"].value == "合成说明"
    finally:
        wb.close()
    assert ok(bob.get(LEDGER, params=FACTORY))["total"] == 1
    assert ok(bob.get(url, params=FACTORY)) == before


def test_ambiguous_reimport_does_not_overwrite_the_ambiguous_row_through_its_peers(accounts):
    editor = accounts("buzzbee_unique")
    ok(upload(editor, template()))
    original = row(editor, "order")
    report = ok(upload(editor, template(quantity=240, duplicate_order=True)))
    assert report["ambiguous"] >= 1
    assert row(editor, "order")["values"]["quantity"] == original["values"]["quantity"]
    assert row(editor, "order", 2)["values"]["quantity"] == "240"
    assert book(editor, "order")["total"] == 4


def test_permissions_distinguish_factory_read_write_and_export(accounts):
    editor = accounts("buzzbee_editor")
    cross_read = accounts("buzzbee_cross_read", "huakang-a")
    outsider = accounts("buzzbee_other", "huakang-a", role="sales_customer_owner")
    reader = accounts("buzzbee_reader", role="sales_customer_owner")
    content = template()
    ok(upload(editor, content))
    before = row(editor, "bullet")
    # The fixed sales role has an explicit cross-factory read scope.
    assert book(cross_read, "order")["can_write"] is False
    assert patch(cross_read, [edit(before, "bullet", "item_note", "跨厂只读")]).status_code == 403
    assert book(reader, "order")["can_write"] is False
    grant_permission_override("huaxing_molding_a_sales", "customer_order:export",
                              factory_id="huaxing", department="sales-business", effect="deny")
    view_only = accounts("huaxing_molding_a_sales", role=None)
    assert book(view_only, "order")["can_export"] is False
    assert view_only.get(f"{BASE}/export", params=FACTORY).status_code == 403
    assert upload(reader, content).status_code == 403
    assert patch(reader, [edit(before, "bullet", "item_note", "只读账号不能写")]).status_code == 403
    assert outsider.get(BASE, params={**FACTORY, "sheet": "order"}).status_code == 403
    assert upload(outsider, content).status_code == 403
    assert patch(outsider, [edit(before, "bullet", "item_note", "无权限")]).status_code == 403
    assert outsider.get(f"{BASE}/export", params=FACTORY).status_code == 403
    assert editor.get(BASE, params={"factory_id": "huakang-a", "sheet": "order"}).status_code in (400, 403, 404, 422)
    after = row(editor, "bullet")
    assert after["values"] == before["values"] and after["versions"] == before["versions"]
