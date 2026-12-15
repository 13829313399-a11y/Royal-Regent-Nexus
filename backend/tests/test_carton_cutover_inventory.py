"""Cutover stock uses original documents, physical bins and a separate posting month."""
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException

from test_carton_opening_preview import HEADERS, workbook
from test_carton_opening_preview_api import setup, upload, balances, ROW_OPTIONS, BASE
from test_molding_sample_api import make_client


OPTIONS = {**ROW_OPTIONS, "cutover_date": "2026-08-01"}
EXTRA = ["原入库时间", "原供应商", "原凭证号"]


def post(client, rows):
    content = workbook(rows, HEADERS + EXTRA)
    preview = upload(client, content, options=OPTIONS).json()
    assert preview["errors"] == [], preview
    posted = upload(client, content, options=OPTIONS, preview=False, token=preview["source_fingerprint"])
    assert posted.status_code == 201, posted.text
    return preview, posted.json(), content


def issue(client, position, amount, **evidence):
    return client.post(BASE + "/inventory/movements", json={
        "factory_id": "huaxing", "request_id": uuid4().hex, "reference_movement_id": position["latest_movement_id"],
        "location_id": position["location_id"], "movement_type": "OUTBOUND", "quantity": amount,
        "document_no": "TEST-RETURN", "reason": "旧库存核实退货", "issue_kind": "RETURN",
        "return_date": "2026-08-04", **evidence})


def closing(client):
    response = client.post(BASE + "/closings/generate", json={"factory_id": "huaxing", "period": "2026-08"})
    assert response.status_code == 200, response.text
    return response.json()[0]


def test_split_bin_cost_and_supplier_proof_follow_the_same_opening(monkeypatch):
    with make_client(monkeypatch) as client:
        setup(client, monkeypatch)
        client.post(BASE + "/inventory/locations", json={"factory_id":"huaxing","warehouse":"A","bin_code":"B1"}).raise_for_status()
        rows = [["P", "I", "A33外箱", 3, 4, 5, "A1", 20, 2, "2026-05-12 10:15", "东康", "OLD-1"],
                ["P", "I", "A33外箱", 3, 4, 5, "B1", 10, 5, "2026-06-09", "", ""]]
        preview, result, content = post(client, rows)
        assert result["standalone_count"] == 2
        assert preview["rows"][0]["original_inbound_at"].startswith("2026-05-12T10:15")
        assert all(row["occurred_at"] == "2026-08-01T00:00:00+08:00" for row in preview["rows"])
        replay = upload(client, content, options=OPTIONS, preview=False, token=preview["source_fingerprint"]).json()
        assert replay["duplicate"] and replay["imported_count"] == 0
        changed_rows = [rows[0][:-1] + ["OTHER"], rows[1]]
        changed = upload(client, workbook(changed_rows, HEADERS + EXTRA), options=OPTIONS).json()
        assert changed["errors"]
        july = client.post(BASE + "/closings/generate", json={"factory_id":"huaxing","period":"2026-07"})
        assert july.json() == []
        positions = {Decimal(row["balance"]): row for row in balances(client)}
        assert set(positions) == {10, 20}
        assert {n: Decimal(row["cost_amount"]) for n, row in positions.items()} == {20: 60, 10: 30}
        assert positions[20]["latest_inbound_at"].startswith("2026-06-09")
        initial = closing(client)
        assert Decimal(initial["ending_amount"]) == 90
        assert Decimal(initial["quantities_by_unit"][0]["opening_quantity"]) == 30
        assert Decimal(initial["adjustment_quantity"]) == 0
        missing = issue(client, positions[10], 1)
        assert missing.status_code == 409 and "旧备份" in missing.text
        wrong = issue(client, positions[20], 1, original_supplier="东康", original_document_no="WRONG")
        assert wrong.status_code == 409
        # Six returns at moving average (20*2 + 10*5)/30 = 3, closing 24 units / 72 CNY.
        a = issue(client, positions[20], 4)
        assert a.status_code == 201, a.text
        b = issue(client, positions[10], 2, original_supplier="东康", original_document_no="BACKUP-2")
        assert b.status_code == 201, b.text
        assert {Decimal(p["balance"]): Decimal(p["cost_amount"]) for p in balances(client)} == {16: 48, 8: 24}
        final = closing(client)
        assert [Decimal(final[k]) for k in ("opening_quantity","inbound_quantity","outbound_quantity","adjustment_quantity","ending_quantity","ending_amount")] == [30,0,6,0,24,72]
        report = client.get(BASE + "/inventory/report", params={"factory_id":"huaxing","date_from":"2026-08-01","date_to":"2026-08-31"}).json()
        assert len(report["order_rows"]) == 1
        order = report["order_rows"][0]
        assert [Decimal(order[k]) for k in ("opening_quantity","outbound_quantity","adjustment_quantity","ending_quantity")] == [30,6,0,24]
        assert sum(Decimal(r["flow_quantity"]) for r in report["movements"] if r["flow_category"] == "OPENING") == 30
        assert len([r for r in report["movements"] if r["source_type"] == "OPENING_RETURN"]) == 2
        supplier = client.get(BASE + "/supplier-settlements/workspace",params={"factory_id":"huaxing","period":"2026-08","currency":"CNY"}).json()
        returns = [r for r in supplier["sources"] if r["kind"] == "RETURN"]
        assert sum(Decimal(r["quantity"]) for r in returns) == 6


def test_cutover_reversal_offsets_first_month_opening_and_allows_reimport(monkeypatch):
    with make_client(monkeypatch) as client:
        setup(client, monkeypatch)
        rows = [["P", "I", "A33外箱", 3, 4, 5, "A1", 20, 2, "2026-05-12", "", ""]]
        post(client, rows)
        batches = BASE + "/inventory/history-imports/batches"
        batch = client.get(batches, params={"factory_id":"huaxing"}).json()["items"][0]
        url = batches + "/" + batch["batch_id"]
        preview = client.post(url + "/reversal-preview", params={"factory_id":"huaxing"}).json()
        assert preview["errors"] == []
        revoked = client.post(url + "/reverse", json={"factory_id":"huaxing","request_id":uuid4().hex,
            "reason":"合成验收核对撤销","expected_fingerprint":preview["source_fingerprint"]})
        assert revoked.status_code == 200, revoked.text
        after = closing(client)
        assert all(Decimal(after[k]) == 0 for k in ("opening_quantity","adjustment_quantity","ending_quantity","ending_amount"))
        post(client, rows)
        assert Decimal(closing(client)["opening_quantity"]) == 20


def test_later_receipt_for_exact_same_paper_cannot_prove_opening_supplier(monkeypatch):
    from test_carton_procurement_api import _seed_legacy_ad_hoc_draft
    with make_client(monkeypatch) as client:
        setup(client, monkeypatch)
        preview, _, _ = post(client, [["P", "I", "A33外箱", 3, 4, 5, "A1", 20, 2, "2026-05-12", "", ""]])
        target = balances(client)[0]
        source = preview["rows"][0]
        from app.db import SessionLocal
        from app.services.carton_procurement import configured_dongkang_supplier
        with SessionLocal() as db:
            supplier_id = configured_dongkang_supplier(db, "huaxing").id
        paper = {key: source[key] for key in ("customer_code","contract_no","item_no","packaging_type","paper_quality","specification","unit")}
        paper.update(source_type="AD_HOC", order_line_id=None, delivered_quantity="5", received_quantity="5",
            damaged_quantity="0", rejected_quantity="0", unusable_quantity="0", currency="CNY", unit_price="3", location="")
        receipt = _seed_legacy_ad_hoc_draft({"supplier_id":supplier_id, "customer_name":source["customer_name"]},
            {"factory_id":"huaxing","delivery_date":"2026-08-05","delivery_note_no":"LATER-TEST","lines":[paper]})
        received = client.post(BASE + "/receipts/" + receipt + "/confirm", json={"factory_id":"huaxing","expected_revision":1})
        assert received.status_code == 200, received.text
        from app.models.carton_procurement import CartonInventoryMovement
        from app.services.carton_supplier_settlement import return_supplier
        with SessionLocal() as db:
            assert return_supplier(db, db.get(CartonInventoryMovement, target["latest_movement_id"])) is None
        refused = issue(client, target, 1)
        assert refused.status_code == 409 and "旧备份" in refused.text
        assert sum(Decimal(r["balance"]) for r in balances(client)) == 25


@pytest.mark.parametrize("other_cutover", ["2026-07-01", ""])
def test_mixed_file_or_missing_cutover_day_names_the_exact_row(other_cutover):
    from app.services.carton_opening_preview import options_from_json, parse_rows
    base = ["P", "I", "A33外箱", 3, 4, 5, "A1", 3, 2, "2026-04-01", "", ""]
    data = workbook([[*base, "2026-08-01"], [*base, other_cutover]], HEADERS + EXTRA + ["月首切账生效日"])
    with pytest.raises(HTTPException) as rejected:
        parse_rows("cutover.xlsx", data, options_from_json(ROW_OPTIONS))
    assert "第 4 行" in rejected.value.detail and "同一月首" in rejected.value.detail


def test_transferred_lots_only_accept_reachable_vouchers_and_net_quantity(monkeypatch):
    with make_client(monkeypatch) as client:
        a = setup(client, monkeypatch)["id"]
        def location(code):
            response = client.post(BASE + "/inventory/locations", json={"factory_id":"huaxing","warehouse":"A","bin_code":code})
            response.raise_for_status()
            return response.json()["id"]
        b, c = location("B1"), location("C1")
        post(client, [["P","I","A33外箱",3,4,5,"A1",20,2,"2026-05-12","东康","A-OLD"],
                      ["P","I","A33外箱",3,4,5,"B1",10,2,"2026-05-18","东康","B-OLD"]])
        def at(loc):
            return next(p for p in balances(client) if p["location_id"] == loc)
        def move(src, dst, qty):
            pos = at(src)
            res = client.post(BASE + "/inventory/transfers", json={"factory_id":"huaxing","request_id":uuid4().hex,
                "position_key":pos["position_key"],"expected_position_revision":pos["position_revision"],"location_id":dst,"quantity":qty})
            assert res.status_code == 200, res.text
        def ret(qty, doc):
            return issue(client, at(c), qty, original_supplier="东康", original_document_no=doc)
        move(a, c, 5)
        assert ret(1, "B-OLD").status_code == 409
        move(c, a, 2)
        move(b, c, 6)
        assert issue(client, at(c), 1).status_code == 409
        assert ret(4,"A-OLD").status_code == 409
        assert ret(3,"A-OLD").status_code == 201
        assert ret(1,"A-OLD").status_code == 409
        assert ret(6,"B-OLD").status_code == 201
        assert Decimal(at(c)["balance"]) == 0
        # One A voucher reaches B. Passing one mixed unit through C and back
        # must not make two copies of that only voucher at B.
        move(a, b, 1)
        move(b, c, 1)
        move(c, b, 1)
        before = Decimal(at(b)["balance"])
        claimed = issue(client, at(b), 2, original_supplier="东康", original_document_no="A-OLD")
        assert claimed.status_code == 409 and Decimal(at(b)["balance"]) == before
        allowed = issue(client, at(b), 1, original_supplier="东康", original_document_no="A-OLD")
        assert allowed.status_code == 201, allowed.text
        assert issue(client, at(b), 1, original_supplier="东康", original_document_no="A-OLD").status_code == 409


def test_inch_carry_in_matches_opening_stock_and_two_subsequent_receipts(monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook
    from sqlalchemy import select
    from test_carton_opening_purchases import workbook as order_book, upload as order_upload, RECEIVE
    from test_carton_procurement_api import _ensure_dickie_customer, _freeze_carton_time
    from test_molding_sample_api import login_as
    with make_client(monkeypatch) as client:
        login_as(client, "warehouse_keeper")
        _freeze_carton_time(monkeypatch)
        _ensure_dickie_customer(client)
        book = load_workbook(BytesIO(order_book(client)))
        book.active.cell(book.active.max_row,12,"inch")
        output = BytesIO()
        book.save(output)
        content = output.getvalue()
        order_preview = order_upload(client,content).json()
        assert order_preview["errors"] == [], order_preview
        order_upload(client, content, order_preview["fingerprint"]).raise_for_status()
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrderLine
        from app.models.carton_positions import CartonLocation
        from app.services.carton_procurement import get_order_by_no, order_out
        with SessionLocal.begin() as db:
            order = get_order_by_no(db, "huaxing", "00057")
            line = db.scalar(select(CartonOrderLine).where(CartonOrderLine.order_id == order.id))
            # Imported databases can still contain the original spelling.
            line.dimension_unit = "inch"
            paper_id = line.id
            loc = db.scalar(select(CartonLocation).where(CartonLocation.factory_id=="huaxing",CartonLocation.bin_code=="A-01"))
            loc_id, warehouse, bin_code = loc.id, loc.warehouse, loc.bin_code
            customer = order.customer_name
        stock = workbook([["CT001","00102","A33外箱",20,16,10,bin_code,12,2,"2026-06-21", "东康","ORIG-INC"]],HEADERS+EXTRA)
        options = {"warehouse":warehouse,"customer_name":customer,"dimension_unit":"in","cutover_date":"2026-07-01"}
        checked = upload(client,stock,options=options).json()
        assert checked["errors"] == [] and checked["rows"][0]["order_line_id"] == paper_id, checked
        confirmed = upload(client,stock,options=options,preview=False,token=checked["source_fingerprint"])
        assert confirmed.status_code == 201 and confirmed.json()["matched_order_line_count"] == 1, confirmed.text
        duplicate = upload(client,stock,options=options).json()
        assert duplicate["errors"] == [] and duplicate["skipped_count"] == 1
        for idx,qty in enumerate((15, 10),1):
            with SessionLocal() as db:
                revision = get_order_by_no(db,"huaxing","00057").revision
            receipt = client.post(RECEIVE,json={"factory_id":"huaxing","request_id":uuid4().hex,"delivery_note_no":f"INC-{idx}",
                "delivery_date":"2026-07-16","acceptance_date":"2026-07-16","order_revisions":{"00057":revision},
                "formal_lines":[{"order_line_id":paper_id,"delivered_quantity":qty,"received_quantity":qty,"unit_price":"2",
                                 "location_allocations":[{"location_id":loc_id,"quantity":qty}]}]})
            assert receipt.status_code == 200, receipt.text
        stocks=balances(client)
        assert [(p["order_line_id"],Decimal(p["balance"])) for p in stocks] == [(paper_id, 37)]
        with SessionLocal() as db:
            order = order_out(db, get_order_by_no(db, "huaxing", "00057"))
            assert (order.lines[0].received_quantity, order.lines[0].remaining_quantity) == (65, 35)


def test_one_voucher_cannot_be_duplicated_by_mixed_transfer_round_trip():
    from types import SimpleNamespace
    from app.services.carton_opening_evidence import bin_voucher_allocator
    ledger = []
    def post_bin(loc, qty, movement=None, transfer=None):
        ledger.append(SimpleNamespace(id=len(ledger)+1, location_id=loc, quantity=Decimal(qty),
                                      movement_id=movement, transfer_id=transfer))
    post_bin("A",10,"A-voucher")
    post_bin("B",10,"B-voucher")
    for ticket, src, dst in [("1","A","B"),("2","B","C"),("3","C","B")]:
        post_bin(src,-1,transfer=ticket)
        post_bin(dst,1,transfer=ticket)
    assert bin_voucher_allocator(ledger, "B", {}, {})("A-voucher", 10) == 1
    assert bin_voucher_allocator(ledger, "C", {}, {})("A-voucher", 10) == 0


def test_other_voucher_already_used_the_only_transfer_and_reversal_restores_its_own_lot():
    from types import SimpleNamespace
    from app.services.carton_opening_evidence import bin_voucher_allocator
    ledger = []
    def post(loc, qty, movement=None, transfer=None):
        ledger.append(SimpleNamespace(id=len(ledger)+1, location_id=loc, quantity=Decimal(qty),
                                      movement_id=movement, transfer_id=transfer))
    post("W",1,"A")
    post("W",1,"B")
    post("X",1,"C")
    post("W",-1,transfer="TX")
    post("X",1,transfer="TX")
    post("X",-1,"R")
    prior = {"R":[{"movement_id":"B","quantity":"1"}]}
    get = bin_voucher_allocator(ledger, "X", prior, {})
    assert get("A",1) == 0 and get("B",1) == 0 and get("C",1) == 1
    post("X",1,"REVERSE-R")
    restored = bin_voucher_allocator(ledger, "X", prior, {"REVERSE-R":"R"})
    assert restored("A",1) == 0 and restored("B",1) == 1 and restored("C",1) == 1
    # An independent channel remains available for its own voucher.
    post("W",-1,transfer="NEXT")
    post("X",1,transfer="NEXT")
    assert bin_voucher_allocator(ledger, "X", prior, {"REVERSE-R":"R"})("A",1) == 1


def test_later_stock_cannot_replace_the_only_old_units_already_returned_from_same_bin():
    from types import SimpleNamespace
    from app.services.carton_opening_evidence import bin_voucher_allocator
    movements = [("A",1), ("B",1), ("USAGE",-1), ("C",1), ("R",-1)]
    parts = [SimpleNamespace(id=i, location_id="W", quantity=Decimal(q), movement_id=m, transfer_id="")
             for i, (m,q) in enumerate(movements,1)]
    get = bin_voucher_allocator(parts, "W", {"R":[{"movement_id":"B","quantity":"1"}]}, {})
    assert (get("A",1), get("B",1), get("C",1)) == (0,0,1)


def test_verified_other_voucher_consumes_shared_channel_before_next_inventory_return(monkeypatch):
    with make_client(monkeypatch) as client:
        w = setup(client,monkeypatch)["id"]
        x = client.post(BASE+"/inventory/locations",json={"factory_id":"huaxing","warehouse":"A","bin_code":"X"}).json()["id"]
        post(client, [["P","I","A33外箱",3,4,5,bin_code,1,2,"2026-05-01","东康",doc]
                      for bin_code,doc in (("A1","A"),("A1","B"),("X","C"))])
        def at(loc):
            return next(p for p in balances(client) if p["location_id"] == loc)
        start = at(w)
        move = client.post(BASE+"/inventory/transfers",json={"factory_id":"huaxing","request_id":uuid4().hex,
            "position_key":start["position_key"],"expected_position_revision":start["position_revision"],
            "location_id":x,"quantity":1})
        move.raise_for_status()
        def ret(doc):
            return issue(client,at(x),1,original_supplier="东康",original_document_no=doc)
        assert ret("B").status_code == 201
        assert ret("A").status_code == 409 and Decimal(at(x)["balance"]) == 1
        assert ret("C").status_code == 201 and Decimal(at(x)["balance"]) == 0
