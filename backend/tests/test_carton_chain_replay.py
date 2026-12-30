"""Replay synthetic XLSX schedules through the HTTP API in one isolated six-factory database."""

from carton_test_data import BASE, _customer
from test_carton_schedule_coverage_integrated import (
    business_snapshot, mark, order_body, prepare, row, source, upload, workbook,
)
from test_carton_schedule_import_undo import weekly_undo_body
from test_molding_sample_api import login_as, make_client


SUMMARY = BASE + "/schedule-summary"
FACTORIES = ("huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-c", "huakang-d")


def summary(client, factory="huaxing", queue="ALL", **filters):
    response = client.get(SUMMARY, params={"factory_id": factory, "queue": queue, **filters})
    assert response.status_code == 200, response.text
    result = response.json()
    counts = result["counts"]
    assert counts["ALL"] == sum(counts[group] for group in ("ATTENTION", "FUTURE", "ORDERED"))
    assert all(item["factory_id"] == factory for item in result["items"])
    return result


def test_shared_schedule_replay_preserves_sources_and_factory_boundaries(monkeypatch, tmp_path):
    monkeypatch.setattr("test_molding_sample_api.TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        prepare(client, monkeypatch)
        baseline = workbook([row("UPDATE"), row("KEEP")])
        initial = {}
        for factory in FACTORIES:
            if factory != "huaxing":
                _customer(client, "Dickie", factory)
            response = client.post(BASE + "/weekly-imports", params={"factory_id": factory},
                                   data={"customer_code": "DICKIE"}, files={"file": ("base.xlsx", baseline)})
            assert response.status_code == 201, response.text
            initial[factory] = response.json()
        assert len({batch["id"] for batch in initial.values()}) == len(FACTORIES)
        before = business_snapshot()

        # Only the first factory receives this revision and new contract.
        revision = workbook([row("UPDATE", 720), row("NEW", 240)])
        revised = upload(client, "rev.xlsx", content=revision)
        repeated = upload(client, "renamed.xlsx", content=revision)
        assert repeated["duplicate"] and repeated["id"] == revised["id"]
        changed = summary(client)
        assert changed["counts"]["ALL"] == 3
        assert {(i["contract_no"], i["quantity"], i["batch_id"]) for i in changed["items"]} == {
            ("UPDATE", 720, revised["id"]), ("NEW", 240, revised["id"]), ("KEEP", 360, initial["huaxing"]["id"]),
        }

        # A blank type cannot authorize a purchase or a manual placement, even via stale coordinates.
        uncertain = upload(client, "uncertain.xlsx", [["", *row("UPDATE", 840)[1:]], ["补充合同", *row("OTHER")[1:]]])
        for batch, mark_status in ((revised, 409), (uncertain, 422)):
            params = {"factory_id": "huaxing", **source(batch, "UPDATE")}
            assert client.get(SUMMARY + "/source", params=params).status_code == 409
            assert client.post(BASE + "/orders", json=order_body(batch, "UPDATE")).status_code == 409
            mark(client, batch, "UPDATE", expected=mark_status)
        for factory in FACTORIES[1:]:
            remote = summary(client, factory)
            assert remote["counts"]["ALL"] == 2
            assert {(i["contract_no"], i["quantity"], i["batch_id"]) for i in remote["items"]} == {
                ("UPDATE", 360, initial[factory]["id"]), ("KEEP", 360, initial[factory]["id"]),
            }
            assert not remote["source_count"] and not summary(client, factory, "DATA_ISSUE")["items"]

        issues = summary(client, queue="DATA_ISSUE")
        assert issues["source_count"] == len(issues["items"]) == 2
        assert {(i["contract_no"], i["batch_id"]) for i in issues["items"]} == {
            ("UPDATE", uncertain["id"]), ("OTHER", uncertain["id"]),
        }
        assert all(not i["can_order"] and not i["batch_orderable"] and not i["supplier_send_candidate"]
                   and not i["can_review"] and not i["manual_mark_action"]
                   for i in issues["items"])
        assert issues["counts"]["ALL"] == 3
        filtered = summary(client, queue="DATA_ISSUE", search="UPDATE", order_type="MISSING")
        assert filtered["source_count"] == 1
        assert [i["contract_no"] for i in filtered["items"]] == ["UPDATE"]
        prior, = summary(client, queue="ATTENTION", search="UPDATE")["items"]
        assert prior["batch_id"] == revised["id"] and not prior["can_order"] and not prior["orders"]

        body = weekly_undo_body(client, uncertain, "撤回本次资料不全的排期")
        assert client.get(SUMMARY, params={"factory_id": "huadeng", "queue": "DATA_ISSUE"}).status_code == 403
        undo = client.post(f"{BASE}/imports/{uncertain['id']}/undo", json=body)
        assert undo.status_code == 200, undo.text
        login_as(client, "admin")
        assert not summary(client, queue="DATA_ISSUE")["items"]
        restored, = summary(client, search="UPDATE")["items"]
        assert (restored["batch_id"], restored["quantity"], restored["can_order"]) == (revised["id"], 720, True)
        assert business_snapshot() == before
