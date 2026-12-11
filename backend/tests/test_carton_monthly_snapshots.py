"""Bilateral monthly snapshots, original Excel evidence and price-review integration."""
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook
from test_carton_price_corrections_integrated import actors, receive, order, submit_price, finish, preview, ok
from test_carton_monthly_settlement_read_only import BASE, SUPPLIER, read_month


QUERY = dict(factory_id="huaxing", period="2026-09", currency="CNY")


def command(work):
    return dict(**QUERY, request_id=uuid4().hex, expected_version=work["version"],
                source_fingerprint=work["source_fingerprint"])


def test_signed_detail_changes_at_zero_difference_and_historical_export(actors):
    first = receive(actors, quantity="10", price="20", vendor_price="20")
    actors.line_id = next(line["id"] for line in order(actors)["lines"] if line["id"] != actors.line_id)
    second = receive(actors, quantity="10", price="20", vendor_price="20")
    admin, vendor = actors.supervisor, actors.supplier
    internal, external = BASE + "/monthly-settlements/", SUPPLIER + "/monthly-settlements/"
    def export(client, path, **params):
        response = client.get(path + "export.xlsx", params=QUERY | params)
        assert response.status_code == 200, response.text[:60] if response.status_code != 200 else ""
        assert load_workbook(BytesIO(response.content))["月度汇总"]["B2"].value == "华兴"
        return response.content
    work = read_month(admin, BASE, QUERY)
    cmd = command(work)
    assert admin.post(internal+"submit",json=cmd | {"customer_key":"unassigned"}).status_code == 422
    assert admin.post(internal+"submit?search=x",json=cmd).status_code == 422
    assert actors.warehouse.post(internal+"submit",json=cmd).status_code == 403
    reader = actors.warehouse
    readonly = read_month(reader, BASE, QUERY)
    assert readonly["can_export"] and readonly["read_only"] and not readonly["can_submit"]
    assert readonly["can_review_prices"]
    for scope in ("LIVE", "FILTERED"):
        contents = export(reader, internal, scope=scope, search=readonly["lines"][0]["document_no"] if scope == "FILTERED" else "")
        assert load_workbook(BytesIO(contents)).sheetnames == ["月度汇总", "逐笔对账明细"]
    for path in ("workspace", "export.xlsx"):
        assert reader.get(internal + path, params=QUERY | {"factory_id":"huakang-a"}).status_code == 403
        assert vendor.get(internal + path, params=QUERY).status_code == 403
    signed = ok(admin.post(internal+"submit",json=cmd))
    assert signed["version"] == 1 and ok(admin.post(internal+"submit",json=cmd)) == signed
    assert admin.post(internal+"submit",json=cmd | {"reason":"不同内容"}).status_code == 409
    assert vendor.post(external+"confirm",json=cmd).status_code == 409
    confirm = command(read_month(vendor,SUPPLIER,QUERY))
    assert vendor.post(external+"confirm",json=confirm | {"factory_id":"huakang-c"}).status_code == 409
    assert vendor.post(external+"confirm?customer_key=test",json=confirm).status_code == 422
    assert vendor.post(external+"confirm",json=confirm | {"source_fingerprint":"0"*64}).status_code == 409
    ok(vendor.post(external+"confirm",json=confirm))
    before = export(vendor,external,scope="CONFIRMED",version=1)
    warehouse_before = export(admin,internal,scope="CONFIRMED")
    assert warehouse_before == export(reader,internal,scope="CONFIRMED",version=1)
    for source, price in ((first,"30"), (second,"10")):
        submit_price(actors,source,price)
        impact = preview(actors, source)["impact"]
        assert impact["can_apply"] and impact["requires_supervisor"]
        assert impact["monthly_confirmations"] == [{"period":"2026-09","version":1}]
        finish(actors,source)
    work = read_month(admin,BASE,QUERY)
    assert work["status"] == "STALE" and work["detail_changed"] and Decimal(work["snapshot_net_diff"]) == 0
    assert work["confirmed_totals"] == work["latest_confirmed"]["totals"]
    assert before == export(vendor,external,scope="CONFIRMED") and warehouse_before == export(admin,internal,scope="CONFIRMED")
    live = load_workbook(BytesIO(export(vendor,external,scope="LIVE")))
    old = load_workbook(BytesIO(before))
    assert old.sheetnames == ["月度汇总","逐笔对账明细"]
    assert sorted(r[11] for r in list(old.worksheets[1].values)[1:]) == [20,20]
    assert sorted(r[11] for r in list(live.worksheets[1].values)[1:]) == [10,30]
    business_cells = str([r for ws in old for r in ws.values])
    for private in ("source_key", first["line_id"], first["movement_id"], first["receipt_id"], "内部成本"):
        assert private not in business_cells
    one = work["lines"][0]
    filtered = load_workbook(BytesIO(export(vendor,external,scope="FILTERED",customer_key=one["customer_key"],search=one["document_no"])))
    assert filtered.worksheets[1].max_row == 2
    assert "筛选明细" in filtered.worksheets[0]["A1"].value
    ok(admin.post(internal+"submit",json=command(work)))
    work = read_month(vendor,SUPPLIER,QUERY)
    assert work["latest_confirmed"]["version"] == 1 and work["current_submission"]["version"] == 2
    assert work["status"] == "SUBMITTED" and not work["stale"] and work["detail_changed"]
    version_two = command(work)
    receive(actors, quantity="1", price="20", vendor_price="20")
    work = read_month(admin, BASE, QUERY)
    assert work["current_submission"]["version"] == 2 and work["latest_confirmed"]["version"] == 1
    assert work["status"] == "STALE" and work["stale"] and work["detail_changed"]
    assert vendor.post(external + "confirm", json=version_two).status_code == 409
    ok(admin.post(internal + "submit", json=command(work)))
    work = read_month(vendor, SUPPLIER, QUERY)
    cmd = command(work)
    assert vendor.post(external+"dispute",json=cmd | {"reason":"短"}).status_code == 422
    ok(vendor.post(external+"dispute",json=cmd | {"reason":"请重新核对单据"}))
    work = read_month(admin, BASE, QUERY)
    assert work["status"] == "DISPUTED" and not work["stale"] and work["detail_changed"]
    ok(admin.post(internal+"submit",json=command(read_month(admin,BASE,QUERY))))
    ok(vendor.post(external+"confirm",json=command(read_month(vendor,SUPPLIER,QUERY))))
    work = read_month(admin, BASE, QUERY)
    assert work["confirmed_versions"] == [1, 4]
    assert work["status"] == "CONFIRMED" and not work["stale"] and not work["detail_changed"]
    assert before == export(vendor,external,scope="CONFIRMED",version=1)
    from test_carton_supplier_portal import revoke_supplier_permission
    revoke_supplier_permission("carton_supplier:approve")
    assert vendor.post(external+"confirm", json=confirm).status_code == 403
    assert before == export(vendor,external,scope="CONFIRMED",version=1)
    revoke_supplier_permission("carton_supplier:read")
    assert vendor.get(external+"export.xlsx",params=QUERY | {"scope":"CONFIRMED"}).status_code == 403


def test_missing_date_only_blocks_related_currency_and_provisional_period(actors):
    receipt = receive(actors)
    from app.db import SessionLocal
    from app.models.carton_procurement import CartonReceipt
    with SessionLocal() as db:
        row = db.get(CartonReceipt, receipt["receipt_id"])
        row.acceptance_date = None
        note = row.delivery_note_no
        db.commit()
    work = read_month(actors.supervisor, BASE, QUERY)
    assert any(note in issue for issue in work["blockers"])
    assert not work["lines"]
    assert any(note in issue for issue in read_month(actors.supplier, SUPPLIER, QUERY)["global_issues"])
    for other in ({"currency":"HKD"}, {"period":"2026-08"}):
        assert all(note not in issue for issue in read_month(actors.supervisor, BASE, QUERY | other)["blockers"])
    with SessionLocal() as db:
        row = db.get(CartonReceipt, receipt["receipt_id"])
        row.confirmed_at = ""
        row.created_at = "2026-08-31T16:05:00Z"  # September in Shanghai.
        db.commit()
    assert any(note in msg for msg in read_month(actors.supervisor, BASE, QUERY)["blockers"])
    assert not read_month(actors.supervisor, BASE, QUERY | {"period": "2026-08"})["blockers"]


def test_signed_period_requires_supervisor_for_otherwise_automatic_first_price(actors):
    admin, vendor = actors.supervisor, actors.supplier
    internal, external = BASE + "/monthly-settlements/", SUPPLIER + "/monthly-settlements/"
    empty = read_month(admin, BASE, QUERY)
    for other in ({"currency": "USD"}, {"factory_id": "huakang-c"}, {"period": "2026-08"}):
        assert read_month(vendor, SUPPLIER, QUERY | other)["source_fingerprint"] != empty["source_fingerprint"]
    ok(admin.post(internal + "submit", json=command(empty)))
    cmd = command(read_month(vendor, SUPPLIER, QUERY))
    ok(vendor.post(external + "confirm", json=cmd))
    source = receive(actors, quantity="2", price="0", zero_kind="PENDING")
    agreed = submit_price(actors, source, "4")
    assert agreed["status"] != "APPLIED"
    impact = preview(actors, source)["impact"]
    assert impact["requires_supervisor"] and impact["can_apply"] and not impact["blockers"]
    assert impact["monthly_confirmations"] == [{"period": QUERY["period"], "version": 1}]
    finish(actors, source)
    assert read_month(admin, BASE, QUERY)["detail_changed"]


def test_monthly_workbook_displays_factory_short_names():
    from app.services.carton_monthly_export import workbook

    for factory_id, expected_name in (("huaxing", "华兴"), ("huakang-a", "华康A")):
        data = dict(QUERY, factory_id=factory_id, as_of="2026-09-30T12:05", supplier_name="东康")
        book = load_workbook(BytesIO(workbook(data, [], "实时账本")))
        assert book["月度汇总"]["B2"].value == expected_name


def test_excel_keeps_business_numbers_text_and_escapes_untrusted_formulas():
    from app.services.carton_monthly_export import workbook
    data = dict(as_of="2026-09-30T12:05", **QUERY, supplier_name="东康")
    row = dict(kind="RECEIPT", document_no="00013", contract_no="=1+1", item_no="00005", unit="个",
        quantity="1", unit_price="2", amount="2.00")
    book = load_workbook(BytesIO(workbook(data, [row], "实时账本")))
    detail = book["逐笔对账明细"]
    assert detail["B2"].value == "00013" and detail["F2"].value == "00005"
    assert detail["E2"].data_type == "s" and detail["E2"].value.endswith("=1+1") and detail["E2"].value != "=1+1"
    assert detail["M2"].data_type == "n" and detail["M2"].value == 2


def test_excel_signed_return_and_cash_refund_reconcile_to_monthly_net():
    from app.services.carton_monthly_export import workbook

    data = dict(as_of="2026-09-30T12:05", **QUERY, supplier_name="东康")
    delivery = dict(kind="RECEIPT", document_no="DN-01", quantity="10", unit="个",
                    unit_price="12.03", amount="120.30")
    credit = dict(delivery, kind="RETURN", document_no="RT-01", quantity="2", amount="24.06")
    refund = dict(kind="RETURN_REFUND", document_no="RF-01", quantity="0", unit="",
                  unit_price=None, amount="5.17")

    def sheets(return_row):
        book = load_workbook(BytesIO(workbook(data, [delivery, return_row, refund], "实时账本")))
        summary = {row[0]: row for row in book["月度汇总"].values}
        detail = {row[0]: row for row in list(book["逐笔对账明细"].values)[1:]}
        return summary, detail

    summary, detail = sheets(credit)
    assert detail["退货贷项"][9:13] == (-2, "个", 12.03, -24.06)
    assert detail["现金退款"][12] == 5.17
    assert summary["退货贷项"][1:4] == ("个", -2, -24.06)
    assert summary["本次导出合计"][1:5] == (120.30, 24.06, 5.17, 101.41)
    net = sum(Decimal(str(row[12])) for row in detail.values())
    assert net == Decimal(str(summary["本次导出合计"][4]))

    summary, detail = sheets(dict(credit, unit_price=None, amount=None))
    assert detail["退货贷项"][9:13] == (-2, "个", None, None)
    assert summary["退货贷项"][3] is None and summary["本次导出合计"][4] is None


def test_scoped_read_only_account_exports_but_cannot_post_writes(monkeypatch, request):
    # Overrides without legacy roles use the same enforced IAM mode as the desktop deployment.
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    actors = request.getfixturevalue("actors")
    from sqlalchemy import delete, select
    from app.db import SessionLocal
    from app.models.auth import AuthUser, AuthUserRole, AuthUserPermissionOverride
    from test_molding_sample_api import grant_permission_override
    from test_carton_price_corrections_integrated import outbound, detail as read_price, act as price_action

    batch = receive(actors, quantity="10", price="3", vendor_price="3")
    internal = BASE + "/monthly-settlements/"
    external = SUPPLIER + "/monthly-settlements/"
    admin, vendor, reader = actors.supervisor, actors.supplier, actors.warehouse
    ok(admin.post(internal + "submit", json=command(read_month(admin, BASE, QUERY))))
    ok(vendor.post(external + "confirm", json=command(read_month(vendor, SUPPLIER, QUERY))))
    returned = outbound(actors, "1", kind="RETURN")
    grant_permission_override("warehouse_keeper", "carton_procurement:read", factory_id="huaxing", department="pmc-warehouse")
    with SessionLocal() as db:
        user_id = db.scalar(select(AuthUser.id).where(AuthUser.username == "warehouse_keeper"))
        db.execute(delete(AuthUserRole).where(AuthUserRole.user_id == user_id))
        grants = list(db.scalars(select(AuthUserPermissionOverride).where(AuthUserPermissionOverride.user_id == user_id)))
        assert len(grants) == 1
        db.commit()

    work = read_month(reader, BASE, QUERY)
    assert work["read_only"] and work["can_export"] and not work["can_submit"] and not work["can_review_prices"]
    for params in ({"scope":"LIVE"}, {"scope":"FILTERED", "search": work["lines"][0]["document_no"]},
                   {"scope":"CONFIRMED", "version":1}):
        response = reader.get(internal + "export.xlsx", params=QUERY | params)
        assert response.status_code == 200
        assert load_workbook(BytesIO(response.content)).sheetnames == ["月度汇总", "逐笔对账明细"]
        assert reader.get(internal + "export.xlsx", params=QUERY | params | {"factory_id":"huakang-a"}).status_code == 403
        assert vendor.get(internal + "export.xlsx", params=QUERY | params).status_code == 403
    assert reader.post(internal + "submit", json=command(work)).status_code == 403
    price = read_price(actors, batch)
    assert price["allowed_actions"] == []
    price_action(actors, batch, "PROPOSE", current=price, proposed_unit_price="5", document_no="采购核价单",
                 document_date=actors.clock["day"], expected=403)
    path = BASE + "/returns/" + returned["id"]
    receipt = ok(reader.get(path, params={"factory_id":"huaxing"}))
    assert receipt["allowed_actions"] == []
    assert reader.post(path + "/actions", json=dict(factory_id="huaxing", request_id=uuid4().hex,
        expected_revision=receipt["revision"], source_fingerprint=receipt["source_fingerprint"],
        action="CONFIRM_CREDIT", reason="仓库核对收货凭证")).status_code == 403


def test_monthly_submit_and_export_require_read_despite_finance_permissions(actors):
    from sqlalchemy import select
    from app.api.carton_procurement_access import _ensure_permission
    from app.db import SessionLocal
    from app.models.auth import AuthPermission, AuthUser, AuthUserPermissionOverride
    from app.services.auth import authorization_decision, build_auth_context

    admin = actors.supervisor
    internal = BASE + "/monthly-settlements/"
    work = read_month(admin, BASE, QUERY)
    assert work["can_submit"]
    cmd = command(work)
    with SessionLocal() as db:
        user = db.scalar(select(AuthUser).where(AuthUser.username == "carton_supervisor"))
        read = db.scalar(select(AuthPermission).where(AuthPermission.code == "carton_procurement:read"))
        db.add(AuthUserPermissionOverride(id="monthly-deny-read", user_id=user.id, permission_id=read.id,
            effect="deny", factory_id=QUERY["factory_id"], department="*", status="active", reason="全月对账读取权限已撤销"))
        db.commit()
        actor = build_auth_context(db, user)
        assert authorization_decision(actor, "carton_procurement:read", QUERY["factory_id"], "pmc-warehouse")[:2] == (False, "user_override")
        for permission in ("carton_procurement:closing_manage", "carton_procurement:order_adjust"):
            _ensure_permission(db, actor, permission, QUERY["factory_id"])

    assert admin.post(internal + "submit", json=cmd).status_code == 403
    assert admin.get(internal + "export.xlsx", params=QUERY).status_code == 403
