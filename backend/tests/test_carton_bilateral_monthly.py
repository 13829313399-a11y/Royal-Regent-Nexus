"""Either party may sign first, but only the other party may accept or dispute."""
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from test_carton_monthly_settlement_read_only import BASE, SUPPLIER, read_month
from test_carton_monthly_snapshots import QUERY, command
from test_carton_price_corrections_integrated import actors, ok, receive


INTERNAL = BASE + "/monthly-settlements/"
EXTERNAL = SUPPLIER + "/monthly-settlements/"
REASON = {"reason": "请复核本月签收数量"}


def actions(work):
    return {name for name in ("submit", "confirm", "dispute") if work["can_" + name]}


def signed_excel(client, path, version, net):
    params = QUERY | {"scope": "CONFIRMED", "version": version}
    response = client.get(path + "export.xlsx", params=params)
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    summary = next(row for row in book["月度汇总"].values if row[0] == "本次导出合计")
    assert Decimal(str(summary[4])) == net
    assert sum(Decimal(str(row[12])) for row in list(book["逐笔对账明细"].values)[1:]) == net
    return response.content


def test_supplier_first_confirmation_reopen_and_sign_new_total(actors):
    admin, vendor = actors.supervisor, actors.supplier
    receive(actors, quantity="3", price="2.50", vendor_price="2.50")
    initial = read_month(vendor, SUPPLIER, QUERY)
    assert actions(initial) == actions(read_month(admin, BASE, QUERY)) == {"submit"}
    first = command(initial)
    assert vendor.post(EXTERNAL + "submit", json=first | {"factory_id": "huakang-c"}).status_code == 409
    assert vendor.post(EXTERNAL + "submit?search=x", json=first).status_code == 422
    result = ok(vendor.post(EXTERNAL + "submit", json=first))
    assert result["version"] == 1 and result["status"] == "SUBMITTED"
    assert ok(vendor.post(EXTERNAL + "submit", json=first)) == result

    waiting = read_month(vendor, SUPPLIER, QUERY)
    review = read_month(admin, BASE, QUERY)
    assert waiting["current_submission"]["first_party"] == review["current_submission"]["first_party"] == "SUPPLIER"
    assert actions(waiting) == set()
    assert actions(review) == {"confirm", "dispute"}
    assert review["confirmed_versions"] == [] and review["confirmed_totals"] is None
    for action in ("submit", "confirm", "dispute"):
        body = command(waiting) | (REASON if action == "dispute" else {})
        assert vendor.post(EXTERNAL + action, json=body).status_code == 409
    assert admin.post(INTERNAL + "submit", json=command(review)).status_code == 409
    assert vendor.post(INTERNAL + "confirm", json=command(review)).status_code == 403
    second = command(review)
    assert admin.post(INTERNAL + "confirm", json=second | {"factory_id": "huakang-a"}).status_code == 403
    assert admin.post(INTERNAL + "confirm?search=x", json=second).status_code == 422
    assert admin.post(INTERNAL + "confirm", json=second | {"source_fingerprint": "0" * 64}).status_code == 409
    confirmed = ok(admin.post(INTERNAL + "confirm", json=second))
    assert ok(admin.post(INTERNAL + "confirm", json=second)) == confirmed
    assert admin.post(INTERNAL + "confirm", json=command(review)).status_code == 409

    signed = read_month(admin, BASE, QUERY)
    supplier_copy = read_month(vendor, SUPPLIER, QUERY)
    assert signed["status"] == supplier_copy["status"] == "CONFIRMED"
    assert actions(signed) == actions(supplier_copy) == set()
    assert signed["can_reopen"] and signed["confirmed_versions"] == [1]
    assert Decimal(signed["confirmed_totals"]["net"]) == Decimal("7.50")
    old = signed_excel(vendor, EXTERNAL, 1, Decimal("7.50"))
    ok(admin.post(INTERNAL + "reopen", json=command(signed) | {"reason": "补录九月送货"}))
    reopened = read_month(vendor, SUPPLIER, QUERY)
    assert actions(reopened) == {"submit"}
    assert reopened["latest_confirmed"] == supplier_copy["latest_confirmed"]
    receive(actors, quantity="2", price="2.50", vendor_price="2.50")
    ok(admin.post(INTERNAL + "submit", json=command(read_month(admin, BASE, QUERY))))
    review = read_month(vendor, SUPPLIER, QUERY)
    assert review["current_submission"]["first_party"] == "INTERNAL"
    assert actions(review) == {"confirm", "dispute"}
    ok(vendor.post(EXTERNAL + "confirm", json=command(review)))
    updated = read_month(admin, BASE, QUERY)
    assert updated["confirmed_versions"] == [1, 2]
    assert Decimal(updated["confirmed_totals"]["net"]) == Decimal("12.50")
    assert signed_excel(vendor, EXTERNAL, 1, Decimal("7.50")) == old
    signed_excel(admin, INTERNAL, 2, Decimal("12.50"))


def test_dispute_allows_either_party_to_restart_without_accepting_old_version(actors):
    admin, vendor = actors.supervisor, actors.supplier
    receive(actors)
    ok(vendor.post(EXTERNAL + "submit", json=command(read_month(vendor, SUPPLIER, QUERY))))
    first = read_month(admin, BASE, QUERY)
    assert admin.post(INTERNAL + "dispute", json=command(first) | {"reason": "短"}).status_code == 422
    ok(admin.post(INTERNAL + "dispute", json=command(first) | REASON))
    disputed = read_month(vendor, SUPPLIER, QUERY)
    assert disputed["status"] == "DISPUTED" and disputed["disputed_reason"] == REASON["reason"]
    assert actions(disputed) == actions(read_month(admin, BASE, QUERY)) == {"submit"}
    ok(vendor.post(EXTERNAL + "submit", json=command(disputed)))
    second = read_month(admin, BASE, QUERY)
    assert second["version"] == 2 and second["source_fingerprint"] == first["source_fingerprint"]
    assert admin.post(INTERNAL + "confirm", json=command(first)).status_code == 409
    assert admin.post(INTERNAL + "dispute", json=command(first) | REASON).status_code == 409
    ok(admin.post(INTERNAL + "dispute", json=command(second) | REASON))
    ok(admin.post(INTERNAL + "submit", json=command(read_month(admin, BASE, QUERY))))
    third = read_month(admin, BASE, QUERY)
    assert third["current_submission"]["first_party"] == "INTERNAL" and not actions(third)
    assert admin.post(INTERNAL + "confirm", json=command(third)).status_code == 409
    assert admin.post(INTERNAL + "dispute", json=command(third) | REASON).status_code == 409
    ok(vendor.post(EXTERNAL + "confirm", json=command(read_month(vendor, SUPPLIER, QUERY))))
    assert read_month(admin, BASE, QUERY)["confirmed_versions"] == [3]


def test_supplier_first_requires_current_approval(actors):
    from test_carton_supplier_portal import revoke_supplier_permission

    vendor = actors.supplier
    work = read_month(vendor, SUPPLIER, QUERY)
    assert work["can_submit"]
    revoke_supplier_permission("carton_supplier:approve")
    assert not actions(read_month(vendor, SUPPLIER, QUERY))
    assert vendor.post(EXTERNAL + "submit", json=command(work)).status_code == 403
    assert read_month(actors.supervisor, BASE, QUERY)["version"] == 0


@pytest.mark.parametrize("missing", ["closing_manage", "order_adjust"])
def test_internal_review_requires_both_factory_permissions(actors, missing):
    from test_molding_sample_api import grant_permission_override

    admin, vendor = actors.supervisor, actors.supplier
    ok(vendor.post(EXTERNAL + "submit", json=command(read_month(vendor, SUPPLIER, QUERY))))
    review = read_month(admin, BASE, QUERY)
    assert actions(review) == {"confirm", "dispute"}
    grant_permission_override("carton_supervisor", "carton_procurement:" + missing,
                              factory_id=QUERY["factory_id"], effect="deny")
    assert not actions(read_month(admin, BASE, QUERY))
    assert admin.post(INTERNAL + "confirm", json=command(review)).status_code == 403
    assert admin.post(INTERNAL + "dispute", json=command(review) | REASON).status_code == 403
    assert read_month(vendor, SUPPLIER, QUERY)["status"] == "SUBMITTED"


def test_account_with_both_roles_cannot_countersign_own_version(actors):
    from app.db import SessionLocal
    from app.models.auth import AuthUser
    from test_carton_supplier_portal import grant_supplier_permissions

    with SessionLocal() as db:
        account = db.query(AuthUser).filter_by(username="carton_supervisor").one()
        account_id = account.id
    grant_supplier_permissions(user_id=account_id, permissions=("carton_supplier:read", "carton_supplier:approve"))
    receive(actors, quantity="3", price="2.50", vendor_price="2.50")
    admin, vendor = actors.supervisor, actors.supplier
    ok(admin.post(INTERNAL + "submit", json=command(read_month(admin, BASE, QUERY))))
    pending = read_month(admin, SUPPLIER, QUERY)
    assert pending["same_signer"] and not actions(pending)
    assert "_first_actor" not in pending and "_first_actor" not in read_month(admin, BASE, QUERY)
    assert admin.post(EXTERNAL + "confirm", json=command(pending)).status_code == 403
    assert admin.post(EXTERNAL + "dispute", json=command(pending) | REASON).status_code == 403
    ok(vendor.post(EXTERNAL + "confirm", json=command(read_month(vendor, SUPPLIER, QUERY))))
    assert read_month(admin, BASE, QUERY)["confirmed_versions"] == [1]
