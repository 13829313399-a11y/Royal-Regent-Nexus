from contextlib import contextmanager
from uuid import uuid4

import pytest

from test_molding_sample_api import login_as, make_client
from test_qc_record_delete import frame_base, install_stateful_upstream, login_qc_test, manual_row


@pytest.mark.parametrize(("fields", "allowed"), [
    ({"confirmedAt": "2026-11-29T15:59:59Z"}, False),
    ({"confirmedAt": "2026-11-29T16:00:00Z"}, True),
    ({"inspectionDateSource": "schedule", "inspectionDate": "2026-11-30"}, True),
    ({"inspectionDateSource": None, "inspectionDate": "", "dateFrom": "2026-11-30"}, False),
    ({"actualDate": "2026-11-29", "dateFrom": "2026-11-30"}, False),
    ({"actualDate": "", "dateFrom": "2026-11-30"}, True),
    ({"legacyCompleted": True, "dateFrom": "2026-11-30"}, False),
    ({}, False),
])
def test_inspector_revoke_day(fields, allowed):
    from app.services.qc_inspection_sheet import can_revoke_approved
    item = {"reviewState": "approved", **fields}
    assert can_revoke_approved(item, allow_any_date=False, today="2026-11-30") is allowed
    assert can_revoke_approved(item, allow_any_date=True, today="2026-11-30")
    assert not can_revoke_approved({"reviewState": "pending"}, allow_any_date=True)


@pytest.mark.parametrize("mode", ["legacy", "enforce"])
def test_scoped_revoke_over_midnight(monkeypatch, tmp_path, mode):
    monkeypatch.setenv("AUTHZ_MODE", mode)
    monkeypatch.setenv("QC_RECORD_ADMIN_BOOTSTRAP_SECRET", "QcFixtureOnly-2026")
    monkeypatch.setenv("QC_DEPARTMENT_DATA_DIR", str(tmp_path / "companies"))
    with make_client(monkeypatch) as client:
        from app.api import qc_department as gateway
        from app.services import qc_inspection_sheet as sheet, qc_workflow as workflow
        day = "2026-11-30"
        monkeypatch.setattr(gateway, "business_today", lambda: day)
        monkeypatch.setattr(sheet, "business_today", lambda: day)
        monkeypatch.setattr(workflow, "now", lambda: day + "T00:01:00+08:00")
        upstream = install_stateful_upstream(monkeypatch, records=[{
            "id": 99, "orderNo": "OLD",
            "productName": "样品", "qty": 1, "status": "approved", "result": "PASS",
        }])
        login_as(client, "qc_inspector")
        base = frame_base(client) + "api/"

        def post(path, body):
            response = client.post(base + "inspection-sheet/" + path, json=body)
            assert response.status_code == 200, response.text
            return response.json()

        def command(*items):
            return {"requestKey": uuid4().hex, "entries": [
                {"id": item["id"], "revision": item["revision"]} for item in items]}

        def listing():
            return client.get(base + "inspection-sheet/review/entries").json()["items"]

        def total():
            return client.get(base + "inspection-summary/records").json()["total"]

        def approve(po, planned):
            post("intake/manual", manual_row(po_no=po, date_from=planned))
            rows = client.get(base + "inspection-sheet/entries").json()["items"]
            row = next(r for r in rows if r["poNo"] == po)
            path = "entries/" + row["id"]
            row = post(path + "/save", {"revision": row["revision"], "result": "PASS", "remark": ""})
            row = post(path + "/submit", {"revision": row["revision"]})
            approved = post("review/confirm", command(row))["results"][0]["item"]
            assert approved["canRevoke"] is True
            return approved

        today = approve("today", day)
        delayed = approve("delayed", "2026-11-29")
        expired = approve("carry", "2026-11-29")
        for row in listing():
            assert row["canRevoke"] is (not row["legacyCompleted"])
        replay = command(delayed)
        assert post("review/revoke", command(today))["succeeded"] == 1
        assert post("review/revoke", replay)["succeeded"] == 1

        day = "2026-12-01"
        assert post("review/revoke", replay)["succeeded"] == 1
        old = next(row for row in listing() if row["legacyCompleted"])
        before = total()
        for item, reason in [(expired, "已过当天反审核期限"), (old, "历史已完成记录")]:
            failure = post("review/revoke", command(item))["results"][0]
            assert failure["status"] == 403 and reason in failure["message"]
        assert total() == before
        refreshed = next(row for row in listing() if row["id"] == expired["id"])
        assert refreshed["reviewState"] == "approved" and refreshed["canRevoke"] is False
        fresh = approve("fresh", day)
        mixed = post("review/revoke", command(fresh, expired))
        assert (mixed["succeeded"], mixed["failed"]) == (1, 1)
        assert mixed["results"][0]["item"]["reviewState"] == "pending"
        assert mixed["results"][1]["status"] == 403 and total() == before

        # Two expired approvals exercise both privileged identities through the write gateway.
        # Advance the clock exactly when BEGIN IMMEDIATE returns, after HTTP dispatch.
        real_store = sheet.store
        midnight = "2026-12-02"

        @contextmanager
        def store_after_wait(write=False, review=False, **kwargs):
            nonlocal day, midnight
            with real_store(write, review, **kwargs) as conn:
                if write and review and midnight:
                    day, midnight = midnight, None
                yield conn

        monkeypatch.setattr(sheet, "store", store_after_wait)
        extra = approve("extra", "2026-11-29")
        assert extra["confirmedAt"].startswith("2026-12-02")
        assert next(row for row in listing() if row["id"] == extra["id"])["canRevoke"] is True
        midnight = "2026-12-03"
        before = total()
        assert post("review/revoke", command(extra))["results"][0]["status"] == 403
        assert total() == before
        login_as(client, "qc_supervisor")
        base = frame_base(client) + "api/"
        assert all(row["canRevoke"] for row in listing() if row["id"] in {expired["id"], old["id"]})
        revoked = post("review/revoke", command(expired, old))
        assert revoked["succeeded"] == 2
        deleted = post("review/delete", command(revoked["results"][0]["item"]))
        assert deleted["succeeded"] == 1
        historical = revoked["results"][1]["item"]
        assert not historical["submittedAt"]
        historical = post("review/confirm", command(historical))["results"][0]["item"]
        login_qc_test(client)
        base = frame_base(client) + "api/"
        assert next(row for row in listing() if row["id"] == extra["id"])["canRevoke"] is True
        assert post("review/revoke", command(extra))["succeeded"] == 1

        day = "2026-12-04"
        login_as(client, "qc_inspector")
        base = frame_base(client) + "api/"
        row = next(row for row in listing() if row["id"] == historical["id"])
        assert not row["submittedAt"] and not row["canRevoke"]
        url = base + "inspection-sheet/entries/" + row["id"]
        audit = client.get(url + "/audit").json()
        before = total()
        upstream["records"][0]["orderNo"] = "来源后续变更"
        assert next(r for r in listing() if r["id"] == row["id"]) == row
        revision = {"revision": row["revision"]}
        assert client.post(url + "/save", json={**revision, "result": "FAIL", "remark": ""}).status_code == 409
        assert client.post(url + "/submit", json=revision).status_code == 409
        assert next(r for r in listing() if r["id"] == row["id"]) == row
        assert client.get(url + "/audit").json() == audit and total() == before
        login_as(client, "qc_supervisor")
        base = frame_base(client) + "api/"
        returned = post("review/revoke", command(row))["results"][0]["item"]
        assert post("review/delete", command(returned))["succeeded"] == 1
        assert total() == before - 1
