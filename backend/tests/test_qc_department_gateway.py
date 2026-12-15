"""Exercise the bridge with real Nexus sessions and scoped permissions."""
import importlib
import json
import httpx
import pytest

from test_molding_sample_api import make_client, login_as, grant_permission_override


@pytest.fixture(autouse=True)
def isolated_example_store(monkeypatch, tmp_path):
    monkeypatch.setenv('QC_DEPARTMENT_DATA_DIR', str(tmp_path / 'qc-companies'))
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path / 'main-test-db')


@pytest.fixture
def legacy_schedule_example(tmp_path):
    assets = tmp_path / 'schedule-assets'
    fixture = assets / 'fixtures' / 'qc-schedule-example.json'
    fixture.parent.mkdir(parents=True)
    row = {
        'id': 'schedule-example-row-1', 'customer': 'Test customer',
        'poNo': 'TEST-PO', 'productNo': 'TEST-001',
        'dateFrom': '2026-11-20', 'dateTo': '2026-11-21',
    }
    fixture.write_text(json.dumps({'factory_id': 'huaxing', 'example': True, 'items': [row]}), encoding='utf-8')
    return assets, row


def install_upstream(monkeypatch):
    module = importlib.import_module("app.api.qc_department")
    calls = []

    async def fake(method, path, params, body):
        calls.append((method, path, params, body))
        return httpx.Response(200, json={"ok": True, "records": [], "nextId": 1,
            "users": [{"username": "private-account", "password": "must-not-leak"}],
            "partners": [], "defectLib": []})

    monkeypatch.setattr(module, "upstream", fake)
    return calls


@pytest.mark.parametrize('mode', ['enforce', 'legacy'])
def test_mark_read_follows_inspection_self_review_permission_and_validates_input(monkeypatch, mode):
    monkeypatch.setenv('AUTHZ_MODE', mode)
    monkeypatch.setenv('QC_DOSSIER_EMERGENCY_DISABLED','true')
    with make_client(monkeypatch) as client:
        install_upstream(monkeypatch)
        login_as(client,'qc_inspector')
        health='/api/qc-department/huaxing/api/health'
        path = 'api/inspection-sheet/review/mark-read'
        frame = client.get(health).json()['frame_url']
        entry_id = 'a'*32
        payload = {'entryIds': [entry_id], 'revisions': {entry_id: 1}}

        def reads_allowed():
            context = client.get(frame + 'nexus-context.js')
            return json.loads(context.text.removeprefix('window.__QC_NEXUS = ').removesuffix(';'))['workflow']['reviewReads']

        assert reads_allowed() is True
        assert client.post(frame+path,json={'entryIds':[entry_id]}).status_code==422
        assert client.post(frame+path,json={'entryIds':['bad'],'revisions':{'bad':1}}).status_code==422
        response = client.post(frame + path, json=payload)
        assert response.status_code == 200 and response.json() == {'read': {}}
        assert client.post(frame.replace('/huaxing/', '/huadeng/') + path, json=payload).status_code == 403

        grant_permission_override('qc_inspector', 'qc_inspection:result_write',
                                  effect='deny', factory_id='huaxing', department='qc')
        frame = client.get(health).json()['frame_url']
        assert reads_allowed() is (mode == 'legacy')
        assert client.post(frame + path, json=payload).status_code == (200 if mode == 'legacy' else 403)


def test_session_factory_boundary_and_no_local_accounts(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        base = "/api/qc-department/huaxing/"
        assert client.get(base).status_code == 401
        login_as(client, "qc_inspector")
        base = client.get(base + "api/health").json()["frame_url"]
        calls.clear()
        assert client.get(base).status_code == 200
        context = client.get(base + "nexus-context.js")
        assert context.status_code == 200
        account = json.loads(context.text.removeprefix("window.__QC_NEXUS = ").removesuffix(";"))["user"]
        assert account["username"].startswith("nexus:")
        assert "password" not in account and "users" not in account["perms"]
        asset = client.get(base + "qc-schedule.js")
        assert asset.status_code == 200
        assert "root.renderSalesSchedule=refresh" in asset.text
        assert asset.headers["cache-control"] == "no-store"
        annotation = client.get(base + "qc-photo-annotation.js")
        assert annotation.status_code == 200
        assert "root.QcPhotoAnnotation=" in annotation.text
        for path in ("empty-art/clerk-inspection-rest.webp", "empty-art/clerk-reports-middle.webp"):
            frame = client.get(base + path)
            assert frame.status_code == 200 and frame.headers["content-type"] == "image/webp"
            assert frame.content[8:12] == b"WEBP"
            assert frame.headers["cache-control"] == "private, max-age=86400"
        assert client.get(base + "empty-art/unknown.webp").status_code == 404
        assert client.post(base + "qc-schedule.js").status_code == 404
        data = client.get(base + "api/bootstrap").json()
        assert "users" not in data
        assert "must-not-leak" not in str(data)
        assert calls[-1][2] == [("company", "hy-huaxing")]
        before = len(calls)
        assert client.get(base + "api/bootstrap?company=hy-huakang-a").status_code == 403
        assert client.get(base + "api/bootstrap?company=hy-huaxing&company=hy-huakang-a").status_code == 403
        assert client.get("/api/qc-department/huakang-a/api/bootstrap").status_code == 403
        assert client.get("/api/qc-department/group/api/bootstrap").status_code == 422
        assert client.get(base + "vendor/%2e%2e%2fserver%2fserver.js").status_code == 404
        assert client.get(base + "server/seed.json").status_code == 404
        assert client.get(base + "server/data/hy-huaxing/qc.db").status_code == 404
        assert client.post(base + "api/users", json={"users": []}).status_code == 404
        assert client.post(base + "api/sso-verify", json={}).status_code == 404
        assert len(calls) == before


def test_report_photo_scoped_read_only_preview(monkeypatch):
    with make_client(monkeypatch) as client:
        install_upstream(monkeypatch)
        route = 'api/report-workbook/photo?entry=test&revision=2&photo=image'
        assert client.get('/api/qc-department/huaxing/' + route).status_code == 401
        login_as(client, 'qc_inspector')
        base = client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        service = importlib.import_module('app.services.qc_monthly_excel')
        calls = []
        def approved(*args):
            calls.append(args)
            return b'preview', 'image/jpeg'
        monkeypatch.setattr(service, 'approved_photo', approved)
        response = client.get(base + route)
        assert response.content == b'preview' and response.headers['content-type'] == 'image/jpeg'
        assert response.headers['cache-control'] == 'no-store'
        head = client.head(base + route)
        assert head.content == b'' and head.headers['content-length'] == response.headers['content-length']
        assert client.get(base.replace('/huaxing/', '/huadeng/') + route).status_code == 403
        assert client.get('/api/qc-department/huaxing/' + route).status_code == 409
        assert client.get(base + route + '&variant=original').status_code == 422
        assert client.get(base + route + '&revision=3').status_code == 422
        assert client.post(base + route).status_code == 405
        assert calls == [('huaxing', 'test', 2, 'image')] * 2


def test_schedule_reads_formal_source_without_importing_or_using_examples(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        login_as(client, "qc_inspector")
        endpoint = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"] + "api/schedule-source"
        calls.clear()
        response = client.get(endpoint)
        assert response.status_code == 200
        data = response.json()
        assert data["contract_version"] == "2" and data["status"] == "ready"
        assert data["mapping_version"] == "qc-task-v1" and data["source_available"] is True
        assert data["factory_id"] == "huaxing" and data["items"] == []
        assert data["import_enabled"] is False
        assert client.post(endpoint, json={"items": [{"id": 1}]}).status_code == 404
        assert calls == []


def test_writes_require_permissions_and_deletes_cannot_hide_in_sync(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        login_as(client, "qc_inspector")
        base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        calls.clear()
        assert client.post(base + "api/records", json={"records": []}).status_code == 200
        for path, body in [("api/records", {"records": [], "deletedIds": [1]}),
                           ("api/records/delete", {"ids": [1]}),
                           ("api/reference-data/clear", {}),
                           ("api/records/replace", {"records": []}),
                           ("api/partners", {"partners": []})]:
            assert client.post(base + path, json=body).status_code == 403
        assert client.post(base + "api/records", content='{}', headers={"Content-Type": "text/plain"}).status_code == 415
        assert client.post(base + "api/records", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert len(calls) == 1
        login_as(client, "engineer")
        assert client.get(base + "api/bootstrap").status_code == 403
        assert client.post(base + "api/records", json={"records": []}).status_code == 403


def test_upstream_failure_is_visible(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, "qc_inspector")
        module = importlib.import_module("app.api.qc_department")
        original = module.upstream
        install_upstream(monkeypatch)
        base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        monkeypatch.setattr(module, "upstream", original)
        from pydantic import SecretStr
        monkeypatch.setattr(module.settings, "qc_department_gateway_token", SecretStr(""))
        response = client.get(base + "api/bootstrap")
        assert response.status_code == 503
        assert "records" not in response.json()


def test_old_actor_url_cannot_write_after_account_change(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        login_as(client, "qc_inspector")
        old_url = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        login_as(client, "qc_supervisor")
        calls.clear()
        assert client.get(old_url + "api/bootstrap").status_code == 409
        assert client.post(old_url + "api/records", json={"records": []}).status_code == 409
        assert calls == []


def test_denied_order_write_cannot_create_through_record_sync(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        login_as(client, "qc_inspector")
        grant_permission_override("qc_inspector", "qc_inspection:order_write", effect="deny", factory_id="huaxing", department="qc")
        base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        calls.clear()
        assert client.post(base + "api/records", json={"records": [{"id": 1}]}).status_code == 403
        assert client.post(base + "api/reference-data/clear", json={}).status_code == 403
        assert calls == []


def check_retained_legacy_exports(client, sidecar):
    from uuid import uuid4
    from test_qc_record_delete import frame_base
    from app.services import qc_workflow

    base = frame_base(client, "huakang-b")
    other = frame_base(client, "huakang-c")
    company = {"company": "hy-huakang-b"}
    names = ("records.csv", "factory-excel.xls")
    original = {"id": 601, "status": "approved", "result": "PASS", "orderNo": "PO-WITHDRAWN",
                "updatedAt": "2026-11-26T01:00:00Z"}
    assert client.post(base + "api/records", json={"records": [original]}).status_code == 200
    assert client.post(other + "api/records", json={
        "records": [{**original, "orderNo": "PO-OTHER-FACTORY"}],
    }).status_code == 200
    entry, = client.get(base + "api/inspection-sheet/review/entries").json()["items"]
    # Change the original's version in the private store while preserving its generation.
    update = sidecar.post("/api/records", params=company, json={
        "records": [{**original, "updatedAt": "2026-11-26T02:00:00Z", "remark": "newer private version"}],
    })
    assert update.status_code == 200 and update.json()["accepted"] == 1
    deleted = client.post(base + "api/inspection-sheet/review/approved/delete", json={
        "entries": [{"id": entry["id"], "revision": entry["revision"]}], "requestKey": uuid4().hex,
    }).json()["results"][0]
    assert deleted["ok"] and deleted["legacyArchive"] == "retained"

    def check_exports(*, included=()):
        for name in names:
            route = base + "api/export/" + name
            for query in ("", "?dateBasis=inspection-plan"):
                result = client.get(route + query)
                assert result.status_code == 200 and "PO-WITHDRAWN" not in result.text
                assert all(po in result.text for po in included)
                head = client.head(route + query)
                assert head.status_code == 200 and head.content == b""
                assert head.headers["content-disposition"] == result.headers["content-disposition"]

    check_exports()
    for name in names:
        result = client.get(other + "api/export/" + name)
        assert result.status_code == 200 and "PO-OTHER-FACTORY" in result.text
    manual = qc_workflow.record_execution({"orderNo": "PO-MANUAL", "productNo": "SKU", "qty": 5})
    task = client.post(base + "api/workflow/manual", json={
        "requestKey": "manual-export-withdrawal", "method": "internal", "execution": manual,
    })
    assert task.status_code == 200, task.text
    check_exports(included=("PO-MANUAL",))

    def restore(id, records):
        snapshot = sidecar.get("/api/bootstrap", params={**company, "sheetVersions": "1"}).json()
        receipt = {"id": id, "version": snapshot["recordVersions"][str(id)], "actor": "isolated-test"}
        result = sidecar.post("/api/records/archive-sheet", params=company, json={"items": [receipt]})
        assert result.status_code == 200 and result.json()["results"] == ["archived"]
        result = sidecar.post("/api/records/replace", params=company, json={"records": records})
        assert result.status_code == 200, result.text
        current = sidecar.get("/api/bootstrap", params={**company, "sheetVersions": "1"}).json()
        assert current["recordGenerations"][str(id)] != snapshot["recordGenerations"][str(id)]

    replacement = {**original, "orderNo": "PO-RESTORED"}
    restore(601, [replacement])
    check_exports(included=("PO-RESTORED", "PO-MANUAL"))
    linked = {**original, "id": 602, "status": "rejected", "orderNo": "PO-LINKED-OLD"}
    assert client.post(base + "api/records", json={"records": [linked]}).status_code == 200
    revision = client.post(base + "api/workflow/legacy", json={"recordId": 602})
    assert revision.status_code == 200, revision.text
    check_exports(included=("PO-LINKED-OLD", "PO-RESTORED"))
    restore(602, [replacement, {**linked, "orderNo": "PO-LINKED-RESTORED", "status": "approved"}])
    check_exports(included=("PO-LINKED-OLD", "PO-LINKED-RESTORED", "PO-RESTORED"))
    bootstrap = client.get(base + "api/bootstrap?sheetVersions=1").json()
    assert not {"recordVersions", "recordGenerations", "recordGenerationStarts"} & bootstrap.keys()


def test_real_node_service_roundtrip_and_private_port(monkeypatch, tmp_path):
    import os
    import secrets
    import shutil
    import socket
    import subprocess
    import time
    from pathlib import Path
    from pydantic import SecretStr
    from test_qc_record_delete import login_qc_test

    token = secrets.token_hex(32)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    root = Path(__file__).resolve().parents[2]
    child = subprocess.Popen([shutil.which("node"), str(root / "services/qc-department/server/server.js")],
        env={**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "DATA_PATH": str(tmp_path),
             "QC_DEPARTMENT_GATEWAY_TOKEN": token}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                if httpx.get(url + "/api/health", trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        else:
            raise AssertionError("Test sidecar did not start")
        assert httpx.get(url + "/api/bootstrap?company=hy-huaxing", trust_env=False).status_code == 403
        with httpx.Client(base_url=url, headers={"X-QC-Gateway-Token": token}, trust_env=False) as sidecar:
            assert sidecar.get("/api/companies").status_code == 200
            bootstrap = sidecar.get("/api/bootstrap?company=hy-huaxing")
            assert bootstrap.status_code == 200
            assert "users" not in bootstrap.json()
            assert sidecar.post("/api/sso-verify", json={}).status_code == 404
            assert sidecar.post("/api/users?company=hy-huaxing", json={"users": []}).status_code == 404
        monkeypatch.setenv("QC_RECORD_ADMIN_BOOTSTRAP_SECRET", "QcFixtureOnly-2026")
        with make_client(monkeypatch) as client:
            module = importlib.import_module("app.api.qc_department")
            monkeypatch.setattr(module.settings, "qc_department_url", url)
            monkeypatch.setattr(module.settings, "qc_department_gateway_token", SecretStr(token))
            login_as(client, "qc_inspector")
            base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
            assert client.get(base).status_code == 200
            assert client.get(base + "app.js").status_code == 200
            assert client.get(base + "vendor/tesseract/core/tesseract-core-simd-lstm.wasm").status_code == 200
            assert client.get(base + "api/bootstrap").json()["records"] == []
            record = {"id": 1, "orderNo": "0000123", "productNo": "0000456", "result": "PASS", "qty": 10,
                      "updatedAt": "2026-10-26T01:00:00Z"}
            response = client.post(base + "api/records", json={"records": [record]})
            assert response.status_code == 200
            stored = client.get(base + "api/bootstrap").json()["records"]
            assert len(stored) == 1 and stored[0]["orderNo"] == "0000123"
            exported = client.get(base + "api/export/records.csv")
            assert exported.status_code == 200 and "0000123" in exported.text
            wf=importlib.import_module('app.services.qc_workflow')
            execution=wf.record_execution({'supplier':'验货供应商','client':'ZURU','productNo':'NEW-001','productName':'新验货产品','orderNo':'PO-NEW-001','qty':20,'sampleQty':5,'result':'','qc':'QC'})
            created=client.post(base+'api/workflow/manual',json={'requestKey':'manual-export-check','method':'internal','execution':execution})
            assert created.status_code==200,created.text
            for export_name in ['records.csv','factory-excel.xls']:
                export=client.get(base+'api/export/'+export_name)
                assert export.status_code==200 and 'PO-NEW-001' in export.text and '0000123' in export.text
                assert export.text.count('NEW-001')==2
                filtered=client.get(base+'api/export/'+export_name+'?search=NO-MATCH')
                assert 'PO-NEW-001' not in filtered.text
            assert client.get(base+'api/bootstrap').json()['records']==stored
            login_as(client, "admin")
            admin_base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
            cleared = client.post(admin_base + "api/reference-data/clear", json={})
            assert cleared.status_code == 403
            assert len(client.get(admin_base + "api/bootstrap").json()["records"]) == 1
            other = client.get("/api/qc-department/huakang-a/api/health").json()["frame_url"]
            assert client.get(other + "api/bootstrap").json()["records"] == []

            login_qc_test(client)
            base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
            initial = client.get(base + "api/bootstrap").json()
            assert initial["catalogVersions"] == {"partners": 0, "defectLib": 0}
            for endpoint, key, existing, added in (
                ("partners", "partners", initial["partners"], {"name": "测试供应商", "type": "supplier"}),
                ("defects", "defectLib", initial["defectLib"], {"name": "测试不良项", "enabled": True}),
            ):
                route = base + "api/" + endpoint
                for invalid in [True, -1, "0", None, 10**100]:
                    assert client.post(route, json={key: existing, "baseRevision": invalid}).status_code == 422
                new_list = [*existing, added]
                added_response = client.post(route, json={key: new_list, "baseRevision": 0})
                assert added_response.status_code == 200, added_response.text
                assert added_response.json()["revision"] == 1
                removed = client.post(route, json={key: existing, "baseRevision": 1})
                assert removed.status_code == 200, removed.text
                assert removed.json()["revision"] == 2
                for stale in ({key: new_list, "baseRevision": 1}, {key: new_list}):
                    assert client.post(route, json=stale).status_code == 409
                fresh = client.get(base + "api/bootstrap").json()
                assert fresh[key] == existing and fresh["catalogVersions"][key] == 2
                restored = client.post(route, json={
                    key: new_list, "baseRevision": fresh["catalogVersions"][key],
                    "_qc": {"baseRevision": 999, "actor": ""},
                })
                assert restored.status_code == 200, restored.text
                assert restored.json()["revision"] == 3
                assert any(entry["name"] == added["name"] for entry in client.get(base + "api/bootstrap").json()[key])

            # A locked legacy row can be retained verbatim while replacing unrelated records.
            delete_url = base + "api/records/delete"
            replace_url = base + "api/records/replace"
            assert stored[0]["status"] is None
            assert client.post(delete_url, json={"ids": [1]}).status_code == 409
            assert client.post(replace_url, json={"records": []}).status_code == 409
            new = {"id": 2, "status": "rejected", "productNo": "ADDED-002"}
            response = client.post(replace_url, json={"records": [*stored, new]})
            assert response.status_code == 200, response.text
            after = client.get(base + "api/bootstrap").json()["records"]
            assert after[0] == stored[0] and after[1]["productNo"] == "ADDED-002"
            changed = {**stored[0], "productNo": "OVERWRITE"}
            assert client.post(replace_url, json={"records": [changed]}).status_code == 409
            assert client.get(base + "api/bootstrap").json()["records"] == after

            login_as(client, "qc_supervisor")
            reviewer = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
            returned = client.post(reviewer + "api/workflow/legacy-review", json={
                "recordId": 1, "updatedAt": stored[0]["updatedAt"], "action": "return", "reason": "补充照片",
            })
            assert returned.status_code == 200, returned.text
            assert returned.json()["status"] == "rejected"
            login_qc_test(client)
            base = client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
            assert client.post(base + "api/records/delete", json={"ids": [1]}).status_code == 200

            # Exercise the versioned archive through the real API and Node stores.
            legacy = {"id": 3, "status": "approved", "result": "PASS", "orderNo": "LEGACY-RECEIPT"}
            assert client.post(base + "api/records", json={"records": [legacy]}).status_code == 200
            browser_bootstrap = client.get(base + "api/bootstrap?sheetVersions=1").json()
            assert not {"recordVersions", "recordGenerations", "recordGenerationStarts"} & browser_bootstrap.keys()
            assert client.post(base + "api/records/archive-sheet", json={"items": []}).status_code in {403, 404}
            rows = client.get(base + "api/inspection-sheet/review/entries").json()["items"]
            entry = next(row for row in rows if row.get("legacyId") == 3)
            request = {"requestKey": secrets.token_hex(16), "entries": [{"id": entry["id"], "revision": entry["revision"]}]}
            route = base + "api/inspection-sheet/review/approved/delete"
            deleted = client.post(route, json=request)
            assert deleted.status_code == 200 and deleted.json()["results"][0]["legacyArchive"] == "archived", deleted.text
            remaining = client.get(base + "api/bootstrap").json()["records"]
            assert [row["id"] for row in remaining] == [2]
            replacement = {**legacy, "orderNo": "REPLACEMENT"}
            restored = client.post(base + "api/records/replace", json={"records": [*remaining, replacement]})
            assert restored.status_code == 200, restored.text
            assert client.post(route, json=request).json()["results"][0]["replayed"] is True
            assert client.get(base + "api/bootstrap").json()["records"][-1]["orderNo"] == "REPLACEMENT"
            restored_rows = client.get(base + "api/inspection-sheet/review/entries").json()["items"]
            assert any(row["poNo"] == "REPLACEMENT" and row["id"] != entry["id"] for row in restored_rows)
            with httpx.Client(base_url=url, headers={"X-QC-Gateway-Token": token}, trust_env=False) as sidecar:
                check_retained_legacy_exports(client, sidecar)
    finally:
        child.terminate()
        child.wait(timeout=10)


def test_removed_examples_return_gone_without_loading_or_writing_data(monkeypatch, legacy_schedule_example):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        assert client.get('/api/qc-department/huaxing/api/schedule-example').status_code == 401
        login_as(client, 'qc_inspector')
        base = client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        calls.clear()
        assert client.get(base+'api/schedule-example').status_code == 410
        assert client.post(base+'api/schedule-example/feedback',json={}).status_code == 410
        assert client.get(base+'fixtures/qc-schedule-example.json').status_code == 404
        assert client.get('/api/qc-department/huakang-a/api/schedule-example').status_code == 403
        assert 'scheduleExampleWriteAllowed' not in client.get(base+'nexus-context.js').text
        assert calls == []
        gateway = importlib.import_module('app.api.qc_department')
        assets, row = legacy_schedule_example
        monkeypatch.setattr(gateway, 'ASSETS', assets)
        assert gateway.schedule_example('huaxing')['items'] == [row]


def test_removed_schedule_download_is_unavailable(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        login_as(client, 'qc_inspector')
        base = client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        calls.clear()
        assert client.post(base + 'api/schedule-export', content=b'workbook').status_code == 404
        assert client.get(base + 'api/schedule-export/old-ticket').status_code == 404
        assert client.head(base + 'api/schedule-export/old-ticket').status_code == 404
        assert calls == []


def test_inspection_print_uses_actor_factory_and_export_permission(monkeypatch):
    with make_client(monkeypatch) as client:
        calls = install_upstream(monkeypatch)
        service = importlib.import_module('app.services.qc_inspection_print')
        render_calls = []
        def preview(factory, body):
            render_calls.append((factory, body))
            return {'count': 1}

        monkeypatch.setattr(service, 'preview', preview)
        login_as(client, 'qc_inspector')
        health = '/api/qc-department/huaxing/api/health'
        base = client.get(health).json()['frame_url']
        target = base + 'api/inspection-sheet/print-preview'
        body = {'template': '各客验货排期', 'entries': [{'id': 'a' * 32, 'revision': 0}]}
        calls.clear()
        response = client.post(target, json=body)
        assert response.status_code == 200 and response.json() == {'count': 1}
        assert response.headers['cache-control'] == 'no-store'
        assert client.post(target, json=body, headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert client.post(target.replace('/huaxing/', '/huakang-a/'), json=body).status_code == 403
        assert render_calls == [('huaxing', body)]
        assert calls == []


def test_workbench_template_import_requires_bound_factory_and_write_permissions(monkeypatch, tmp_path):
    from app.services.qc_inspection_schedule_excel import schedule_workbook

    with make_client(monkeypatch) as client:
        monkeypatch.setattr(importlib.import_module('app.services.qc_inspection_intake'), 'business_today', lambda: '2026-11-20')
        calls = install_upstream(monkeypatch)
        # The private example is not installed in this environment.
        monkeypatch.setattr(importlib.import_module('app.api.qc_department'), 'ASSETS', tmp_path)
        login_as(client, 'qc_inspector')
        base = client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        target = base + 'api/inspection-sheet/intake/'
        book = schedule_workbook([{'dateFrom': '2026-11-20', 'customer': '测试客户', 'productNo': '00002'}])
        headers = {'Content-Type': 'application/octet-stream'}
        calls.clear()
        assert client.post(target + 'import', content=book, headers=headers).status_code == 409
        assert client.post(target + 'preview', content=book, headers={**headers, 'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert client.post(target.replace('/huaxing/', '/huakang-a/') + 'preview', content=book, headers=headers).status_code == 403
        preview = client.post(target + 'preview', content=book, headers=headers)
        assert preview.status_code == 200 and preview.json()['rows'][0]['productNo'] == '00002'
        assert client.get(base + 'api/inspection-sheet/entries').json()['items'] == []
        calls.clear()
        confirmed = client.post(target + 'import', content=book, headers={**headers, 'X-QC-Preview-Digest': preview.json()['digest']})
        assert confirmed.status_code == 200 and confirmed.json() == {'count': 1, 'existing': 0}
        assert calls == []
        saved, = client.get(base + 'api/inspection-sheet/entries').json()['items']
        assert saved['productNo'] == '00002' and saved['reviewState'] == ''
        fixture = tmp_path / 'fixtures' / 'qc-schedule-example.json'
        fixture.parent.mkdir()
        fixture.write_text('invalid JSON', encoding='utf-8')
        assert client.get(base + 'api/inspection-sheet/entries').status_code == 503
        login_as(client, 'engineer')
        assert client.post(target + 'preview', content=book, headers=headers).status_code == 403


def test_real_sessions_inspector_submit_supervisor_review_complete_workflow(monkeypatch):
    from decimal import Decimal
    import base64
    from io import BytesIO
    import zipfile
    with make_client(monkeypatch) as client:
        install_upstream(monkeypatch)
        module = importlib.import_module("app.db")
        models = importlib.import_module("app.models.customer_order_ledger")
        with module.SessionLocal() as db:
            db.add(models.OrderLedgerLine(id="workflow-test-order", factory_id="huaxing", customer_code="buzzbee",
                customer_name="测试客户", identity_key="workflow-isolated-key", reference_no="00001", product_no="00002",
                quantity=Decimal("100"), shipped_quantity=Decimal("0"), status="active", version=1, revision=1,
                data={"po_no":"00123", "product_name_zh":"隔离测试产品", "requested_ship_date":"2026-10-30"},
                created_at="2026-10-26T00:00:00Z", updated_at="2026-10-26T00:00:00Z"))
            db.commit()
        login_as(client,"qc_inspector")
        base=client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        context=client.get(base+"nexus-context.js").text
        assert '"review": false' in context
        t=client.post(base+"api/workflow/tasks",json={"requestKey":"seeded-role-journey", "items":[{
            "sourceId":"workflow-test-order", "sourceRevision":1, "method":"external", "batch":"首验",
            "plannedDate":"2026-10-26", "plannedQuantity":"100"}]}).json()["items"][0]
        path=base+"api/workflow/tasks/"+t["id"]
        e=t["execution"];e.update(actualDate="2026-10-26",actualQuantity="100",sampleQuantity="10",inspector="机构验货员",
            institution="测试第三方",reportNo="TEST-001",result="FAIL",remark="依据机构原报告")
        t=client.post(path+"/save",json={"revision":t["revision"],"execution":e}).json()
        t=client.post(path+"/attach",json={"revision":t["revision"],"name":"第三方报告.pdf","caption":"机构原件",
            "content":base64.b64encode(b"%PDF-1.4 isolated-test").decode()}).json()
        attachment=t["attachments"][0]
        t=client.post(path+"/submit",json={"revision":t["revision"]}).json()
        assert t["state"]=="pending"
        assert client.post(path+"/approve",json={"revision":t["revision"],"reason":""}).status_code==403
        assert client.post(path+"/save",json={"revision":t["revision"],"execution":e}).status_code==409
        login_as(client,"qc_supervisor")
        reviewer=client.get("/api/qc-department/huaxing/api/health").json()["frame_url"]
        path=reviewer+"api/workflow/tasks/"+t["id"]
        details=client.get(path).json()
        assert details["execution"]=={**e,"inspector":"华兴QC检验员"} and details["attachments"][0]["id"]==attachment["id"]
        assert client.get(path+"/files/"+attachment["id"]).content==b"%PDF-1.4 isolated-test"
        t=client.post(path+"/return",json={"revision":t["revision"],"reason":"补充具体问题"}).json()
        assert t["state"]=="returned"
        login_as(client,"qc_inspector")
        base=client.get("/api/qc-department/huaxing/api/health").json()["frame_url"];path=base+"api/workflow/tasks/"+t["id"]
        e["remark"]="机构原报告：箱唛错误，附报告原件"
        t=client.post(path+"/save",json={"revision":t["revision"],"execution":e}).json()
        t=client.post(path+"/submit",json={"revision":t["revision"]}).json()
        login_as(client,"qc_supervisor")
        base=client.get("/api/qc-department/huaxing/api/health").json()["frame_url"];path=base+"api/workflow/tasks/"+t["id"]
        response=client.post(path+"/approve",json={"revision":t["revision"],"reason":"已核对原报告"})
        assert response.status_code==200 and response.json()["state"]=="approved"
        assert response.json()["execution"]["result"]=="FAIL"
        assert len(client.get(base+"api/workflow/projections").json()["items"])==1
        exported=client.post(base+"api/workflow/export",json={"ids":[t["id"]],"formal":True})
        assert exported.status_code==200
        with zipfile.ZipFile(BytesIO(exported.content)) as archive:
            assert any(name.endswith("第三方报告.pdf") for name in archive.namelist())
        ticket = client.post(base+"api/workflow/export-prepare",json={"ids":[t["id"]],"formal":True})
        assert ticket.status_code == 200, ticket.text
        download = client.get(base+ticket.json()["url"])
        assert download.status_code == 200 and download.content.startswith(b"PK")
        assert client.get(base+"api/bootstrap").json()["records"]==[]


def test_historical_return_uses_new_form_with_full_permission_lock_and_attachments(monkeypatch):
    from copy import deepcopy
    import json, base64
    from io import BytesIO
    from PIL import Image
    with make_client(monkeypatch) as client:
        gateway=importlib.import_module('app.api.qc_department')
        original={'id':22,'status':'approved','supplier':'名发','client':'ZURU','date':'2026-04-20','inspDate':'2026-04-20','qty':600,'sampleQty':80,'pass':72,'fail':8,'defectRate':'10.00%','result':'REJ','productNo':'15755','productName':'粉色熊','deliveryNo':'0005501','qc':'原检验员','remark':'原备注','defects':[],'measurements':[],'updatedAt':'old'}
        rows=[deepcopy(original)]
        async def fake(method,path,params,body):
            if path != 'api/health':
                expected = [('company', 'hy-huaxing')]
                if path == 'api/bootstrap' and ('sheetVersions', '1') in params:
                    expected.append(('sheetVersions', '1'))
                assert params == expected
            if method=='POST':
                for r in json.loads(body).get('records',[]):rows[0]=r
            return httpx.Response(200,json={'records':deepcopy(rows),'nextId':23,'referenceData':{'ids':[22],'count':1},'users':[]})
        monkeypatch.setattr(gateway,'upstream',fake)
        login_as(client,'qc_inspector');base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        review={'recordId':22,'updatedAt':'old','action':'return','reason':'请补照片'}
        assert client.post(base+'api/workflow/legacy-review',json=review).status_code==403
        assert client.post(base+'api/workflow/legacy',json={'recordId':22}).status_code==409
        login_as(client,'qc_supervisor');base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        assert client.post(base+'api/workflow/legacy-review',json=review).status_code==200
        baseline=deepcopy(rows[0]);assert baseline['status']=='rejected'
        login_as(client,'qc_inspector');base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        response=client.post(base+'api/workflow/legacy',json={'recordId':22});assert response.status_code==200,response.text
        t=response.json();path=base+'api/workflow/tasks/'+t['id'];e=t['execution'];e['remark']='补充现场照片';e['result']='FAIL'
        t=client.post(path+'/save',json={'revision':t['revision'],'execution':e,'method':'internal'}).json()
        photo=BytesIO();Image.new('RGB',(2,2),'red').save(photo,format='PNG')
        t=client.post(path+'/attach',json={'revision':t['revision'],'name':'验货照片.png','caption':'问题位置','content':base64.b64encode(photo.getvalue()).decode()}).json()
        t=client.post(path+'/submit',json={'revision':t['revision']}).json();assert t['state']=='pending'
        assert client.post(path+'/save',json={'revision':t['revision'],'execution':e}).status_code==409
        assert client.post(path+'/approve',json={'revision':t['revision'],'reason':''}).status_code==403
        login_as(client,'qc_supervisor');base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url'];path=base+'api/workflow/tasks/'+t['id']
        full=client.get(path).json();assert full['execution']['remark']=='补充现场照片' and full['attachments']
        t=client.post(path+'/approve',json={'revision':full['revision'],'reason':''}).json();assert t['state']=='approved'
        assert rows[0]==baseline and t['legacyOriginal']==baseline
        projected=client.get(base+'api/workflow/projections').json()['items'][0]
        assert projected['deliveryNo']=='0005501' and projected['reference'] and projected['result']=='FAIL'


def test_inspection_plan_join_is_readonly_scoped_and_requires_verified_origin(monkeypatch, legacy_schedule_example):
    import copy
    module = importlib.import_module("app.api.qc_department")
    assets, row = legacy_schedule_example
    monkeypatch.setattr(module, 'ASSETS', assets)
    record = {'id':31, 'client':row['customer'], 'orderNo':row['poNo'], 'productNo':row['productNo'],
              'date':'', 'inspDate':'', 'remark':'来源：测试；'+row['id']+'\n计划日期：2099-01-01'}
    original=copy.deepcopy(record)
    monkeypatch.setattr(module.qc_workflow,'test_entry_allowed',lambda factory,r:factory=='huaxing' and r==original)
    expected={'31':{'from':row['dateFrom'],'to':row['dateTo'] or row['dateFrom']}}
    assert module.inspection_plan_dates('huaxing',[record]) == expected
    assert record == original
    assert module.inspection_plan_dates('huakang-a',[record]) == {}
    assert module.inspection_plan_dates('huaxing',[{**record,'client':'other'}]) == {}
    assert module.inspection_plan_dates('huaxing',[{**record,'remark':'计划日期：2099-01-01'}],[31]) == {}
    assert module.inspection_plan_dates('huaxing',[{**record,'orderNo':'other'}],[31]) == {}


def test_dossier_real_read_api_scopes_identity_permissions_and_read_only(monkeypatch):
    from hashlib import sha256
    with make_client(monkeypatch) as client:
        calls=install_upstream(monkeypatch)
        endpoint='/api/qc-department/huaxing/api/inspection-dossier/records/'+'a'*32
        assert client.get(endpoint).status_code==401
        login_as(client,'qc_inspector')
        base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        summary=importlib.import_module('app.services.qc_inspection_summary')
        archive=importlib.import_module('app.services.qc_dossier')
        with summary.store() as conn:
            sid=summary.upsert(conn,'huaxing','legacy-api-example',dict(status='unverified',sourceKind='legacy',result='PASS',quantity='0',verificationIssues=['历史未采集']))
            foreign=summary.upsert(conn,'huadeng','foreign-example',dict(status='unverified',sourceKind='legacy',result='FAIL'))
        path=summary.Path(archive.settings.qc_department_data_dir)/'_summary'/'summaries.sqlite3'
        before=sha256(path.read_bytes()).hexdigest();calls.clear()
        endpoint=base+'api/inspection-dossier/records/'+sid
        response=client.get(endpoint);assert response.status_code==200
        assert response.json()['qc']['quantity']=='0' and response.json()['business']['status']=='not_initialized'
        assert response.json()['qc']['verificationIssues']==['历史未采集']
        assert response.headers['cache-control']=='no-store'
        assert client.get(base+'api/inspection-dossier/records/'+foreign).status_code==404
        assert client.get(base+'api/inspection-dossier/records/not-a-summary-id').status_code==404
        assert client.get(endpoint+'?company=hy-huadeng').status_code==403
        assert client.get('/api/qc-department/huadeng/'+base.split('/huaxing/')[1]+'api/inspection-dossier/records/'+foreign).status_code==403
        assert client.post(endpoint,json={}).status_code==405
        assert client.get('/api/qc-department/huaxing/u-'+'0'*32+'/api/inspection-dossier/records/'+sid).status_code==409
        assert not archive.path().exists() and sha256(path.read_bytes()).hexdigest()==before and not calls
        archive.migrate()
        payload={'schemaVersion':1,'sourceSystem':archive.SYSTEM,'record':{'id':'source-permission-test','factory_id':'huaxing','version':1,'revision':1,'updated_at':archive.now()},'data':{'packaging':'业务包装','contact':'受限联系人','unit_price_hkd':'10.50','future_field':False},'sources':[{'id':'private-source-id','file_name':'private.xlsx'}],'legacyProjection':{}}
        with archive.connect(True) as conn:archive.capture(conn,payload,archive.now(),'permission-fixture')
        with summary.store() as conn:
            sid=summary.upsert(conn,'huaxing','legacy-api-example',dict(status='unverified',sourceKind='legacy',result='PASS',sourceRecord={'id':'source-permission-test','factory':'huaxing'}))
        public=client.get(endpoint).json()['business']['latest']
        assert public['data']=={'packaging':'业务包装'} and public['sources']==[]
        grant_permission_override('qc_inspector','customer_order:read',factory_id='huaxing',department='sales-business')
        login_as(client,'qc_inspector')
        base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url'];endpoint=base+'api/inspection-dossier/records/'+sid
        full=client.get(endpoint).json()['business']['latest']
        assert full['data']['contact']=='受限联系人' and full['data']['unit_price_hkd']=='10.50' and full['data']['future_field'] is False
        assert full['sources'][0]['file_name']=='private.xlsx'
        login_as(client,'engineer')
        assert client.get(endpoint).status_code in (403,409)


def test_dossier_background_collection_runs_without_opening_qc_page(monkeypatch):
    import time
    monkeypatch.setenv('QC_DOSSIER_ENABLED','true')
    monkeypatch.setenv('QC_DOSSIER_POLL_SECONDS','10')
    client=make_client(monkeypatch)
    database=importlib.import_module('app.db')
    archive=importlib.import_module('app.services.qc_dossier')
    model=importlib.import_module('app.models.qc_dossier')
    service=importlib.import_module('app.services.customer_order_ledger')
    # Explicit isolated setup, before application activation; startup itself must not migrate.
    database.init_db()
    model.QcDossierOutbox.__table__.create(database.engine)
    archive.migrate()
    with client:
        with database.SessionLocal() as db:
            result=service.import_preview(db,preview=dict(factory_id='huaxing',customer_code='buzzbee',customer_name='Synthetic',rows=[dict(id='example',reference_no='AUTO',product_no='001',quantity='10',packaging='后台采集示例')]),files=[],source_kind='formal',actor='隔离验收',reason='',controls={})
            db.commit();source_id=result['items'][0]['id']
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            with archive.connect() as conn:
                found=conn.execute('SELECT capture_id FROM source_heads WHERE factory=? AND source_id=?',('huaxing',source_id)).fetchone()
            # The archive commit and the main-database acknowledgment are
            # separate; seeing the capture alone is not the worker's receipt.
            with database.SessionLocal() as db:
                events=db.query(model.QcDossierOutbox).all()
                delivered=bool(events) and all(e.delivered_at for e in events)
            if found and delivered:break
            time.sleep(.1)
        assert found is not None
        assert delivered
        # No schedule-source or dossier GET has been made anywhere in this test.


def test_photo_variants_revalidate_private_cache_and_auth(monkeypatch):
    with make_client(monkeypatch) as client:
        install_upstream(monkeypatch)
        login_as(client, 'qc_inspector')
        base=client.get('/api/qc-department/huaxing/api/health').json()['frame_url']
        module=importlib.import_module('app.api.qc_department')
        calls=[]
        def read(factory,entry,photo,variant):
            calls.append((factory,entry,photo,variant));return b'validated-by-photo-service','image/png'
        monkeypatch.setattr(module.qc_inspection_sheet,'read_photo_version',read)
        url=base+'api/inspection-sheet/entries/entry/photos/photo?variant=original'
        first=client.get(url);assert first.status_code==200
        assert first.headers['cache-control']=='private, no-cache'
        assert first.headers['content-type']=='image/png'
        second=client.get(url,headers={'If-None-Match':first.headers['etag']})
        assert second.status_code==304 and len(calls)==2
        assert all(c==('huaxing','entry','photo','original') for c in calls)
        login_as(client,'engineer');before=len(calls)
        assert client.get(url,headers={'If-None-Match':first.headers['etag']}).status_code==403
        assert len(calls)==before
