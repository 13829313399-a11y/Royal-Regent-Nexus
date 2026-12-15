import hashlib
import json
import sqlite3
from contextlib import closing
from io import BytesIO

import pytest
from PIL import Image
from test_molding_sample_api import grant_permission_override, login_as, make_client


def entry(client, factory):
    response = client.get(f"/api/supplier-quality/{factory}/entry")
    assert response.status_code == 200, response.text
    base = response.json()["base"]
    grant = client.get(base + "web/api/session").json()
    return base, {"X-IQC-Workspace": grant["workspace"]}


def publish(client, base, scope, deduction, color):
    api = base + "mobile/api/"
    photo = BytesIO()
    Image.new("RGB", (12, 16), color).save(photo, "PNG")
    for pid in ("receipt", "issue"):
        response = client.put(api + "media/check/" + pid, headers=scope, content=photo.getvalue())
        assert response.status_code == 200, response.text
    record = {"id": "check", "supplier": "同名测试供方", "date": "2026-12-10", "note": "测试划痕",
              "issues": [{"id": "scratch", "note": "测试划痕"}],
              "photos": [{"id": "receipt", "kind": "receipt"}, {"id": "issue", "kind": "issue", "issueId": "scratch"}]}
    standard = client.get(base + "mobile/score-standard.json").json()
    items = {item["key"]: {"score": item["max"], "status": "rated"} for item in standard["items"]}
    items["quality"].update(score=items["quality"]["score"] - deduction, issueIds=["scratch"])
    record["rating"] = dict(standard=standard, items=items, date=record["date"], state="submitted")
    headers = {**scope, "If-Match": "0", "X-IQC-New-Supplier": "1"}
    draft = {"record": record, "progress": {}, "baseRev": 0}
    assert client.put(api + "drafts/check", headers=headers, json=draft).status_code == 200
    web = base + "web/api/"
    assert client.get(web + "overview", headers=scope).json()["evaluatedCount"] == 0
    assert client.get(web + "media/check/issue", headers=scope).status_code == 404
    headers["X-IQC-Draft-Revision"] = "1"
    for _ in range(2):
        response = client.put(api + "records/check", headers=headers, json=record)
        assert response.status_code == 200, response.text
        assert response.json()["rev"] == 1
    assert client.get(web + "media/check/issue", headers=scope).content == photo.getvalue()
    assert client.get(web + "media/check/issue/thumb", headers=scope).headers["content-type"] == "image/jpeg"
    assert client.get(web + "arrivals/check", headers=scope).json()["record"]["note"] == "测试划痕"
    assert client.get(web + "issues/check", headers=scope).json()["record"]["issues"][0]["id"] == "scratch"
    assert client.get(web + "suppliers/1?section=arrivals", headers=scope).json()["arrivals"]["total"] == 1
    assert client.get(web + "search?q=测试划痕", headers=scope).json()["arrivals"]["total"] == 1
    result = client.get(web + "evaluations/check/rating", headers=scope).json()
    assert result["evaluation"]["total"] == 60 - deduction
    assert result["passed"] == (60 - deduction >= 55)
    assert next(i for i in result["items"] if i["key"] == "quality")["issueIds"] == ["scratch"]
    return record


def test_photo_upload_retries_after_thumbnail_replace_fails(monkeypatch, tmp_path):
    from app.services.iqc import intake
    from app.services.iqc.storage import SCHEMA

    with BytesIO() as photo:
        Image.new("RGB", (12, 16), "red").save(photo, "PNG")
        raw = photo.getvalue()
    digest = hashlib.sha256(raw).hexdigest()
    original = tmp_path / (digest + ".hd")
    thumbnail = tmp_path / (digest + ".thumb")
    service = intake.Intake(tmp_path, {}, "inspector", "huaxing")
    temp_files = {}
    new_temp = intake.tempfile.NamedTemporaryFile
    replace = intake.os.replace

    def track_temp(*args, **kwargs):
        tmp = new_temp(*args, **kwargs)
        temp_files[tmp.name] = tmp
        return tmp

    def fail_thumbnail(source, destination):
        assert temp_files[source].closed
        if destination == thumbnail:
            raise OSError("thumbnail replacement failed")
        return replace(source, destination)

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        with monkeypatch.context() as patch:
            patch.setattr(intake.tempfile, "NamedTemporaryFile", track_temp)
            patch.setattr(intake.os, "replace", fail_thumbnail)
            with pytest.raises(OSError, match="thumbnail replacement failed"):
                service.upload(db, "check", "receipt", raw)

        assert set(tmp_path.iterdir()) == {original}
        assert original.read_bytes() == raw
        assert db.execute("SELECT COUNT(*) FROM media").fetchone() == (0,)

        for _ in range(2):
            assert service.upload(db, "check", "receipt", raw) == {"id": "receipt", "bytes": len(raw)}
        assert db.execute("SELECT record_id, id, digest, bytes FROM media").fetchall() == [
            ("check", "receipt", digest, len(raw))
        ]
        assert set(tmp_path.iterdir()) == {original, thumbnail}
        with Image.open(thumbnail) as preview:
            assert preview.format == "JPEG" and preview.size == (12, 16)


def test_factory_archives(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        assert client.get("/api/supplier-quality/huaxing/entry").status_code == 401
        login_as(client, "admin")
        a, a_scope = entry(client, "huakang-a")
        b, b_scope = entry(client, "huakang-b")
        r = publish(client, a, a_scope, 2, "red")
        assert client.get(b + "web/api/suppliers", headers=b_scope).json()["total"] == 0
        publish(client, b, b_scope, 9, "blue")
        for base, scope, low in ((a, a_scope, 0), (b, b_scope, 1)):
            summary = client.get(base + "web/api/overview", headers=scope).json()
            assert (summary["supplierCount"], summary["evaluatedCount"], summary["lowScoreSupplierCount"]) == (1, 1, low)
        assert client.get(b + "web/api/suppliers", headers=a_scope).status_code == 403
        assert client.put(a + "mobile/api/records/check", headers=a_scope,
                          json={**r, "factoryId": "huakang-b"}).status_code == 403
        # Earlier scoped archives could store a null rating factory in the four Huakang plants.
        with closing(sqlite3.connect(tmp_path / "huakang-a/archive.sqlite3")) as db:
            old = json.loads(db.execute("SELECT body FROM records WHERE id='check'").fetchone()[0])
            old["rating"]["factory"] = None
            original = json.dumps(old, ensure_ascii=False, sort_keys=True)
            with db:
                db.execute("UPDATE records SET body=? WHERE id='check'", (original,))
            url = a + "mobile/api/records/check"
            assert client.put(url, headers=a_scope, json=old).json()["rev"] == 1
            assert db.execute("SELECT body FROM records WHERE id='check'").fetchone()[0] == original
            old["rating"]["items"]["quality"]["score"] -= 1
            correction = {**a_scope, "If-Match": "1", "X-IQC-Draft-Revision": "1", "X-IQC-Correct-Score": "1"}
            for _ in range(2):
                result = client.put(url, headers=correction, json=old).json()
                assert (result["rev"], result["rating"]["total"], result["rating"]["factory"]) == (2, 57, "华康A")
        assert client.get(a + "web/api/search?factory=华康B", headers=a_scope).status_code == 403
        assert client.delete(a + "mobile/api/records/check", headers=a_scope).status_code == 405
        assert client.get(a + "mobile/api/report-permission", headers=a_scope).status_code == 200
        login_as(client, "qc_inspector")
        assert client.get("/api/supplier-quality/group/entry").status_code == 422
        assert client.get(b + "web/api/media/check/issue", headers=b_scope).status_code == 403
        assert client.get(b + "mobile/api/report-permission", headers=b_scope).status_code == 403
        base, _ = entry(client, "huaxing")
        login_as(client, "qc_supervisor")
        assert client.get(base + "web/api/session").status_code == 403


def test_explicit_denial_and_actor_media(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        login_as(client, "qc_inspector")
        base, scope = entry(client, "huaxing")
        publish(client, base, scope, 5, "green")
        with BytesIO() as photo:
            Image.new("RGB", (2, 2)).save(photo, "PNG")
            assert client.put(base + "mobile/api/media/check/unpublished", headers=scope, content=photo.getvalue()).status_code == 200
        login_as(client, "qc_supervisor")
        other, headers = entry(client, "huaxing")
        assert client.get(other + "mobile/api/drafts", headers=headers).json() == []
        assert client.get(other + "mobile/api/records", headers=headers).json() == []
        archived = client.get(other + "mobile/api/archive", headers=headers).json()
        assert [(r["editable"], r["record"]["rating"]["total"]) for r in archived] == [(False, 55)]
        assert client.get(other + "mobile/api/media/check/issue", headers=headers).status_code == 200
        assert client.get(other + "mobile/api/media/check/unpublished", headers=headers).status_code == 404
        assert client.get(other + "web/api/media/check/issue", headers=headers).status_code == 200
        grant_permission_override("qc_supervisor", "qc_inspection:report_export", factory_id="huaxing", effect="deny")
        other, headers = entry(client, "huaxing")
        assert client.get(other + "mobile/api/report-permission", headers=headers).status_code == 403
        assert client.get(other + "web/api/report-permission", headers=headers).json()["code"] == "export_denied"
        assert client.get(other + "mobile/api/suppliers", headers=headers).status_code == 200


def test_discard_draft_private_revision_and_archive_protection(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        login_as(client, "qc_inspector")
        base, scope = entry(client, "huaxing")
        api = base + "mobile/api/"
        draft = dict(record=dict(id="temp", supplier="临时来料", photos=[]), baseRev=0, progress={})
        url = api + "drafts/temp"
        assert client.put(url, headers={**scope, "If-Match": "0"}, json=draft).json()["rev"] == 1
        start = client.get(api + "v2/work", headers=scope).json()
        assert start["total"] == 1
        headers = {**scope, "If-Match": "1", "X-IQC-Record-Revision": "0"}
        assert client.delete(url, headers={**headers, "If-Match": "0"}).status_code == 409
        assert client.delete(url, headers={**headers, "X-IQC-Workspace": "other"}).status_code == 403
        assert client.delete(url, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
        login_as(client, "qc_supervisor")
        other, other_scope = entry(client, "huaxing")
        assert client.delete(other + "mobile/api/drafts/temp", headers={**headers, **other_scope}).status_code == 404
        login_as(client, "qc_inspector")
        base, scope = entry(client, "huaxing")
        api = base + "mobile/api/"
        start = client.get(api + "v2/work", headers=scope).json()
        url = api + "drafts/temp"
        for _ in range(2):
            assert client.delete(url, headers=headers).json() == dict(id="temp", discarded=True, rev=2)
        assert client.get(api + "drafts", headers=scope).json() == []
        assert client.get(api + "v2/records/temp", headers=scope).status_code == 404
        delta = client.get(api + "v2/changes", params={"cursor": start["cursor"], "known": ""}, headers=scope).json()
        assert [item["kind"] for item in delta["items"]] == ["draft_deleted"]
        assert delta["summary"]["total"] == 0
        assert client.put(url, headers={**headers, "If-Match": "0"}, json=draft).status_code == 409
        record = publish(client, base, scope, 2, "yellow")
        url = api + "drafts/check"
        assert client.delete(url, headers=headers).status_code == 409
        assert client.delete(url, headers={**headers, "X-IQC-Record-Revision": "1"}).status_code == 200
        row = client.get(api + "v2/records/check", headers=scope).json()
        assert row["rev"] == 1 and row["draftRev"] == 2 and "draft" not in row
        assert client.get(base + "web/api/media/check/issue", headers=scope).status_code == 200
        assert client.delete(api + "records/check", headers=headers).status_code == 405
        new = dict(record=record, baseRev=1, progress={"page": "memo"})
        assert client.put(url, headers={**headers, "If-Match": "2"}, json=new).json()["rev"] == 3


def test_cached_draft_check_after_another_session_edits_and_discards(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        def open_mobile(role):
            login_as(client, role)
            base, headers = entry(client, "huaxing")
            return base + "mobile/api/", headers

        record = dict(id="cached", supplier="同一笔来料", photos=[])
        body = dict(record=record, baseRev=0, progress={})
        for rev in (0, 1):
            api, headers = open_mobile("qc_inspector")
            if rev:
                record["note"] = "另一台手机更新"
            saved = client.put(api + "drafts/cached", headers={**headers, "If-Match": str(rev)}, json=body)
            assert saved.json()["rev"] == rev + 1
        check = "v2/work?checkDrafts=cached"
        assert client.get(api + check, headers=headers).json() == {"deleted": []}
        assert client.delete(api + "drafts/cached", headers={**headers, "If-Match": "2",
                             "X-IQC-Record-Revision": "0"}).json()["rev"] == 3
        api, headers = open_mobile("qc_supervisor")
        assert client.get(api + check, headers=headers).json() == {"deleted": []}
        api, headers = open_mobile("qc_inspector")
        assert client.get(api + check, headers=headers).json() == {"deleted": [{"id": "cached", "rev": 3}]}
        assert client.get(api + "v2/work?checkDrafts=" + ",".join(["cached"] * 21), headers=headers).status_code == 400
        assert client.put(api + "drafts/cached", headers={**headers, "If-Match": "1"}, json=body).status_code == 409


def test_home_entry_lists_only_effective_mobile_factories(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    path = "/api/supplier-quality/mobile-factories"
    with make_client(monkeypatch) as client:
        assert client.get(path).status_code == 401
        login_as(client, "admin")
        assert set(client.get(path).json()["factories"]) == {
            "huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-c", "huakang-d"}
        login_as(client, "qc_inspector")
        assert client.get(path).json()["factories"] == ["huaxing"]
        grant_permission_override("qc_inspector", "qc_inspection:result_write", factory_id="huaxing", effect="deny")
        assert client.get(path).json()["factories"] == []
        assert not list(tmp_path.rglob("archive.sqlite3"))
        base, _ = entry(client, "huaxing")  # Desktop read still allowed.
        assert client.get(base + "mobile/api/session").status_code == 403


def test_archive_required_and_unused_supplier_excluded(monkeypatch, tmp_path):
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        login_as(client, "qc_inspector")
        base, scope = entry(client, "huaxing")
        record = publish(client, base, scope, 1, "white")
        url = base + "mobile/api/drafts/older"
        draft = {"baseRev": 0, "progress": {}, "record": {**record, "id": "older", "photos": []}}
        headers = {**scope, "If-Match": "0"}
        assert client.put(url, headers=headers, json=draft).json()["rev"] == 1
        with closing(sqlite3.connect(tmp_path / "huaxing/archive.sqlite3")) as db, db:
            db.execute("INSERT INTO suppliers(scope,name_key,name) VALUES ('华兴','old','历史误填全称')")
            old = json.loads(db.execute("SELECT body FROM drafts WHERE id='older'").fetchone()[0])
            old["record"]["rating"]["factory"] = None
            encoded = json.dumps(old, ensure_ascii=False, sort_keys=True)
            db.execute("UPDATE drafts SET body=? WHERE id='older'", (encoded,))
            db.commit()
            assert client.put(url, headers=headers, json=draft).json()["rev"] == 1
            assert db.execute("SELECT body FROM drafts WHERE id='older'").fetchone()[0] == encoded
            assert client.put(url, headers=headers, json={**draft, "progress": {"page": "memo"}}).status_code == 409
        assert client.get(base + "web/api/overview", headers=scope).json()["supplierCount"] == 1
        assert len(client.get(base + "mobile/api/suppliers", headers=scope).json()) == 1
        from app.core.config import settings
        monkeypatch.setattr(settings, "iqc_archive_dir", None)
        assert client.get("/api/supplier-quality/huaxing/entry").status_code == 503
        assert client.get(base + "mobile/api/session").status_code == 503
