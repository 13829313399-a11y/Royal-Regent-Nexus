"""Owner regressions: file evidence stays outside the purchase approval state."""
import json
import pytest
from test_molding_sample_api import make_client, login_as
from test_carton_supplier_portal import setup_portal, supplier_login
from test_carton_mark_asset_images import photo_bytes
from test_carton_special_requests import ok, command, create_body, BASE as SPECIAL, SUP as SPECIAL_SUP

BASE = '/api/carton-mark/assets'
SUP = '/api/carton-supplier/carton-mark'
SCOPE = {'factory_id': 'huaxing'}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)


def target(row):
    return {key: row[key] for key in ('order_kind', 'order_id', 'issue_id')} | {'expected_revision': row['revision']}


def test_supplier_upload_and_direct_special_order_association_retries_without_duplicate_or_state_change(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        from test_carton_unified_deliveries import issued_sample
        row = issued_sample(client, accepted=False)
        selected = next(x for x in ok(client.get(SUP + '/binding-targets', params=SCOPE)) if x['order_id'] == row['id'])
        body = {**SCOPE, 'request_id': 'supplier-upload-simple1', 'targets_json': json.dumps([target(selected)])}
        def upload():
            return ok(client.post(SUP + '/assets/upload', data=body,
                files=[('files', ('camera.png', photo_bytes(), 'image/png'))]), 201)
        first, repeated = upload(), upload()
        assert first[0]['asset']['id'] == repeated[0]['asset']['id']
        asset = first[0]['asset']
        assert asset['associations'][0]['order_id'] == row['id']
        assert asset['associations'][0]['line_id'] == ''
        assert asset['workflow']['status'] == 'PENDING' and not asset['pending_bindings']
        workspace = ok(client.get("/api/carton-supplier/workspace", params=SCOPE))
        current = next(order for order in workspace["orders"] if order["id"] == row["id"])
        assert current["issue_id"] == row["issue_id"] and not any(p["accepted"] for p in current["lines"])
        assert asset["associations"][0]["order_kind"] == "SAMPLE"
        clear = {'revision': asset['revision'], 'request_id': 'supplier-clear-simple1', 'targets': []}
        cleared = ok(client.put(SUP + f"/assets/{asset['id']}/associations", params=SCOPE, json=clear))
        assert not cleared['associations'] and not cleared['special_orders']
        assert ok(client.put(SUP + f"/assets/{asset['id']}/associations", params=SCOPE, json=clear))['id'] == asset['id']
        assert len(ok(client.get(SUP + '/assets', params=SCOPE))) == 1
        body['targets_json'] = '[]'
        assert client.post(SUP + '/assets/upload', data=body,
            files=[('files', ('camera.png', photo_bytes(), 'image/png'))]).status_code == 409


def test_internal_upload_association_is_atomic_idempotent_and_validates_target_version(monkeypatch):
    with make_client(monkeypatch) as client:
        order = setup_portal(client)
        login_as(client, 'admin')
        selected = next(x for x in ok(client.get(BASE + '/binding-targets', params=SCOPE)) if x['order_id'] == order['id'])
        option = {'request_id': 'internal-upload-simple1', 'targets': [target(selected)], 'sharing_mode': 'SUPPLIER'}
        def upload(options):
            return ok(client.post(BASE + '/batch', data={**SCOPE, 'options_json': json.dumps([options])},
                files=[('files', ('camera.png', photo_bytes(), 'image/png'))]))[0]
        first, again = upload(option), upload(option)
        assert first['asset']['id'] == again['asset']['id'] and again['status'] == 'duplicate'
        asset = first['asset']
        bad = {**option, 'request_id': 'internal-upload-stale1', 'targets': [{**target(selected), 'expected_revision': 999}]}
        assert upload(bad)['status'] == 'failed'
        assert len(ok(client.get(BASE, params=SCOPE))) == 1
        response = client.put(BASE + f"/{asset['id']}/associations", params=SCOPE,
            json={'revision': asset['revision'], 'request_id': 'internal-stale-simple1', 'targets': bad['targets']})
        assert response.status_code == 409


def test_new_special_attachments_never_replace_historical_confirmed_material_or_execution_version(monkeypatch):
    with make_client(monkeypatch) as client:
        setup_portal(client)
        login_as(client, 'admin')
        from test_carton_unified_deliveries import issued_sample
        row = issued_sample(client, accepted=False)
        login_as(client, "admin")
        data = {**SCOPE, "expected_revision": 1, "request_id": "old-attachment-main-order", "role": "CONFIRMED"}
        response = client.post(SPECIAL + f"/{row['id']}/attachments", data=data,
                               files={"file": ("photo.png", photo_bytes(), "image/png")})
        assert response.status_code in (404, 409)
        selected = next(x for x in ok(client.get(BASE + "/binding-targets", params=SCOPE)) if x["order_id"] == row["id"])
        option = {"status":"PENDING", "request_id":"typed-attachment-main-order", "targets":[target(selected)], "sharing_mode":"SUPPLIER"}
        linked = ok(client.post(BASE + "/batch", data={**SCOPE, "options_json": json.dumps([option])},
            files=[("files", ("photo.png", photo_bytes(), "image/png"))]))[0]["asset"]
        assert linked["workflow"]["status"] == "PENDING"
        supplier_login(client)
        workspace = ok(client.get("/api/carton-supplier/workspace", params=SCOPE))
        current = next(item for item in workspace["orders"] if item["id"] == row["id"])
        assert current["issue_id"] == row["issue_id"] and not current["lines"][0]["accepted"]


def test_revision_inherits_special_evidence_without_changing_regular_contract_matching(monkeypatch):
    with make_client(monkeypatch) as client:
        order = setup_portal(client)
        login_as(client, 'admin')
        from test_carton_unified_deliveries import issued_sample
        special = issued_sample(client, accepted=False, customer_code=order["customer_code"])
        login_as(client, "admin")
        def upload(name, options):
            return ok(client.post(BASE + '/batch', data={**SCOPE, 'options_json': json.dumps([options])},
                files=[('files', (name, photo_bytes(), 'image/png'))]))[0]['asset']
        first = upload(order['contract_no'] + '.png', {'sharing_mode': 'SUPPLIER'})
        options = ok(client.get(BASE + "/binding-targets", params=SCOPE))
        targets = [target(x) for x in options if x["order_id"] in {order["id"], special["id"]}]
        assert len(targets) == 2
        ok(client.put(BASE + f"/{first['id']}/associations", params=SCOPE, json={
            "revision": first["revision"], "request_id": "link-native-and-regular", "targets": targets}))
        first = next(x for x in ok(client.get(BASE, params=SCOPE)) if x['id'] == first['id'])
        second = upload('revised.png', {'status': 'PENDING', 'previous_asset_id': first['id'], 'previous_revision': first['revision']})
        assert second['recognition_source'] == first['recognition_source']
        assert second['contract_number'] == first['contract_number']
        assert second['orders'] == first['orders']
        assert {x['order_id'] for x in second['associations']} == {special['id'], order['id']}
        assert second['workflow']['status'] == 'PENDING'
        ready = ok(client.put(BASE + f"/{second['id']}/classification", params=SCOPE,
            json={'revision': second['revision'], 'status': 'READY', 'note': '经办人独立分类核实'}))
        assert ready['workflow']['status'] == 'READY'
        supplier_login(client)
        workspace = ok(client.get("/api/carton-supplier/workspace", params=SCOPE))
        current = next(x for x in workspace["orders"] if x["id"] == special["id"])
        assert current["issue_id"] == special["issue_id"] and not current["lines"][0]["accepted"]
