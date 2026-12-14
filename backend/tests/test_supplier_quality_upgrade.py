from io import BytesIO
import sqlite3
import json

import pytest
from PIL import Image

from app.core.config import settings
from app.services.iqc import intake, storage
from app.services.iqc.repository import Repository


@pytest.fixture
def factory(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "iqc_archive_dir", tmp_path)
    with storage.archive("huaxing") as pair:
        yield pair


def sample(rid, score, hour=8, day="2026-12-10", rated=None, name="模拟·同日两批"):
    record = dict(id=rid, supplier=name, date=day, note="模拟划痕",
                  issues=[dict(id="scratch", note="模拟划痕")],
                  photos=[dict(id="receipt", kind="receipt"), dict(id="issue", kind="issue", issueId="scratch")])
    if hour is not None:
        record["createdAt"] = f"{day}T{hour:02}:00:00Z"
    if score is not None:
        standard = intake.STANDARD
        items = {f["key"]: dict(status="rated", score=f["max"]) for f in standard["items"]}
        items["quality"].update(score=score-40, issueIds=["scratch"] if score < 60 else [])
        record["rating"] = dict(standard=standard, items=items, date=rated or day, state="submitted")
    return record


def add(factory, record, actor="模拟登记员"):
    db, folder = factory
    writer = intake.Intake(folder, {"If-Match": "0", "X-IQC-New-Supplier": "1"}, actor, folder.name)
    for p in record["photos"]:
        buf = BytesIO()
        Image.new("RGB", (160, 120), "teal" if p["kind"] == "receipt" else "salmon").save(buf, "PNG")
        writer.upload(db, record["id"], p["id"], buf.getvalue())
    return writer.save_record(db, record["id"], record)


def query(factory, **params):
    return Repository(factory[0], ["华兴"], params, factory[1])


def test_latest(factory):
    add(factory, sample("a-late", 50, 9))
    add(factory, sample("z-early", 59))
    repo = query(factory)
    s = repo.suppliers()["items"][0]
    assert (s["score"], s["latestId"], s["recentAvg"]) == (50, "a-late", 54.5)
    assert repo.supplier(s["id"])["evaluations"]["items"][0]["id"] == "a-late"
    assert query(factory, status="pass").suppliers()["total"] == 0
    assert query(factory, month="2026-11").suppliers()["items"][0]["score"] is None
    add(factory, sample("zz-missing", 58, None))
    add(factory, sample("b-tie", 56, 9))
    assert repo.suppliers()["items"][0]["latestId"] == "b-tie"


@pytest.mark.parametrize("field", ["arrival", "rating"])
def test_noncanonical_dates_cannot_bypass_the_score_index(factory, field):
    record = sample("compact", 55)
    (record if field == "arrival" else record["rating"])["date"] = "20261212"
    with pytest.raises(intake.Problem) as error:
        add(factory, record)
    assert error.value.status == 400
    db, _ = factory
    assert not db.execute("SELECT 1 FROM records").fetchone()
    assert not db.execute("SELECT 1 FROM evaluation_lookup").fetchone()
    assert add(factory, sample("compact", 55, rated="2026-12-12"))["rating"]["total"] == 55
    assert query(factory, month="2026-12").suppliers()["items"][0]["score"] == 55


def test_backfill(factory):
    add(factory, sample("backfill", 40, day="2026-11-01", rated="2026-12-12"))
    for i in range(5):
        add(factory, sample(f"r{i}", 56, day=f"2026-11-{20+i}"))
    add(factory, sample("unrated", None))
    s = query(factory, month="2026-12").suppliers()["items"][0]
    assert (s["score"], s["evaluationCount"], s["recentAvg"]) == (40, 1, 56)


def test_snapshot_versions(factory, monkeypatch):
    from app.services.iqc import rules
    for score in (54, 55, 56):
        add(factory, sample(str(score), score, name=f"模拟·旧{score}"))
    old = sample("old", 56, name="模拟·旧草稿")
    db, folder = factory
    writer = intake.Intake(folder, {"If-Match": "0", "X-IQC-New-Supplier": "1"}, "模拟登记员", "huaxing")
    for photo in old["photos"]:
        writer.upload(db, "old", photo["id"], next(folder.glob("*.hd")).read_bytes())
    writer.save_draft(db, "old", dict(record=old, progress={}, baseRev=0))
    newer = dict(intake.STANDARD, version="模拟-v2", passScore=58)
    monkeypatch.setitem(rules.STANDARDS, newer["version"], newer)
    monkeypatch.setattr(intake, "STANDARD", newer)
    writer.headers["X-IQC-Draft-Revision"] = "1"
    assert writer.save_record(db, "old", old)["rating"]["passed"]
    for score in (56, 58):
        add(factory, sample(f"v{score}", score, name=f"模拟·新版{score}"))
    repo = query(factory)
    for status, ids in [("fail", {"54", "v56"}), ("pass", {"55", "56", "old", "v58"})]:
        rows = query(factory, status=status).suppliers()["items"]
        assert {r["latestId"] for r in rows} == ids
        for row in rows:
            detail = repo.detail(row["latestId"], "rating")
            assert row["passed"] == detail["passed"] == (status == "pass")
            assert row["passScore"] == detail["passScore"]
            assert row["recentCount"] == 1
            assert row["risk"] == (row["score"] < 55)
    forged = sample("bad", 56)
    forged["rating"]["standard"] = dict(newer, passScore=1)
    with pytest.raises(intake.Problem):
        add(factory, forged)
    monkeypatch.delitem(rules.STANDARDS, newer["version"])
    assert repo.detail("v58", "rating")["passed"] is None
    assert query(factory, status="pass").suppliers()["total"] == 3


def correct(factory, rid, score, rev, actor="模拟登记员"):
    db, folder = factory
    body = json.loads(db.execute("SELECT body FROM records WHERE id=?", (rid,)).fetchone()[0])
    body["rating"]["items"]["quality"]["score"] = score-40
    writer = intake.Intake(folder, {"If-Match": str(rev), "X-IQC-Correct-Score": "1"},
                           actor, folder.name)
    return writer.save_record(db, rid, body)


def test_history_and_rollback(factory, monkeypatch):
    db, _ = factory
    add(factory, sample("track", 50))
    for rev, score in [(1, 52), (2, 51), (2, 51)]:
        assert correct(factory, "track", score, rev)["rev"] == rev+1
    with pytest.raises(intake.Problem) as conflict:
        correct(factory, "track", 53, 2)
    assert conflict.value.status == 409
    with pytest.raises(intake.Problem) as denied:
        correct(factory, "track", 53, 3, "模拟其他人")
    assert denied.value.status == 403
    def fail(*args):
        raise sqlite3.OperationalError("模拟索引异常")
    monkeypatch.setattr(intake, "refresh_record", fail)
    with pytest.raises(sqlite3.OperationalError):
        correct(factory, "track", 49, 3)
    repo = query(factory)
    assert repo.suppliers()["items"][0]["recentAvg"] == 51
    assert repo.records("arrivals")["total"] == 1
    history = repo.detail("track", "rating")["record"]["revisions"]
    assert [row["score"] for row in history] == [50, 52, 51]
    assert history[1]["actor"] == "模拟登记员" and history[1]["previousScore"] == 50
    assert "digest" not in json.dumps(history)
    assert db.execute("SELECT COUNT(*) FROM sync_changes").fetchone()[0] == 3
    assert db.execute("SELECT COUNT(*) FROM revision_media").fetchone()[0] == 6
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM record_revisions")


def as_v1(db):
    with db:
        for table in ("record_revisions", "revision_media", "sync_changes"):
            db.execute(f"DROP TABLE IF EXISTS {table}")
        db.execute("UPDATE records SET rev=4")
        db.execute("PRAGMA user_version=1")


@pytest.mark.parametrize("damage", ["draft", "media", "blank_owner", "rating_factory", "day", "maximum", "created"])
def test_v1_refuses_unowned_private_objects_and_index_drift(factory, damage):
    db, folder = factory
    add(factory, sample("existing", 55))
    as_v1(db)
    with db:
        if damage == "media":
            db.execute("INSERT INTO media SELECT 'orphan',id,digest,mime,bytes,width,height FROM media WHERE id='issue'")
        elif damage in ("draft", "blank_owner", "rating_factory"):
            r = dict(id="private", factory="华兴", photos=[])
            if damage == "rating_factory":
                r["rating"] = dict(factory="华登")
            if damage != "draft":
                db.execute("INSERT INTO owners VALUES ('private', ?)",
                           ("  " if damage == "blank_owner" else "operator",))
            db.execute("INSERT INTO drafts VALUES ('private',1,?)", (json.dumps(dict(record=r, baseRev=0)),))
        elif damage == "created":
            db.execute("UPDATE arrival_lookup SET created=NULL")
        elif damage == "day":
            db.execute("UPDATE evaluation_lookup SET day='2026-11-01'")
        else:
            db.execute("UPDATE evaluation_lookup SET maximum=100")
    with pytest.raises(storage.Problem):
        storage.upgrade(db, folder, "huaxing")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert storage.structure(db) == storage.expected(1)


@pytest.mark.parametrize("draft", [True, False])
@pytest.mark.parametrize("field", ["$.factory_id", "$.rating.factory_id", "$.rating.factoryId"])
def test_conflicting_factory_alias_rejected_on_write_and_upgrade(factory, draft, field):
    db, folder = factory
    add(factory, sample("existing", 55))
    as_v1(db)
    with db:
        raw = db.execute("SELECT json_set(body, ?, 'huadeng') FROM records", (field,)).fetchone()[0]
        if draft:
            envelope = dict(record=json.loads(raw), baseRev=4, progress={})
            db.execute("INSERT INTO drafts VALUES ('existing',1,?)", (json.dumps(envelope),))
        else:
            db.execute("UPDATE records SET body=?", (raw,))
    with pytest.raises(intake.Problem) as error:
        intake.Intake(folder, {}, "模拟登记员", folder.name).bind_factory(json.loads(raw))
    assert error.value.status == 403
    with pytest.raises(storage.Problem):
        storage.upgrade(db, folder, folder.name)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert storage.structure(db) == storage.expected(1)


def test_v1_explicit_upgrade(factory):
    db, folder = factory
    add(factory, sample("existing", 55))
    as_v1(db)
    with pytest.raises(storage.Problem):
        storage.upgrade(db, folder, "huadeng")
    photo = next(folder.glob("*.hd"))
    original = photo.read_bytes()
    photo.write_bytes(b"bad")
    with pytest.raises(storage.Problem):
        storage.upgrade(db, folder, "huaxing")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    photo.write_bytes(original)
    for _ in range(2):
        storage.upgrade(db, folder, "huaxing")
    history = query(factory).detail("existing", "rating")["record"]["revisions"]
    assert [(r["rev"], r["actor"], r["score"]) for r in history] == [(4, None, 55)]


def test_submitted_arrival_edits_stay_in_work_until_archived(factory):
    from app.services.iqc.mobile_read import Mobile
    db, folder = factory
    actor = "模拟登记员"
    record = sample("edit", 56)
    add(factory, record, actor)
    writer = intake.Intake(folder, {}, actor, folder.name)

    def work():
        return Mobile(db, folder, actor, "grant", {}).read("work")["items"]

    def save(body, rev):
        writer.headers["If-Match"] = str(rev)
        writer.save_draft(db, "edit", dict(record=body, progress={"page": "memo"}, baseRev=1))

    save(record, 0)
    assert not work()
    save(dict(record, date="2026-12-09"), 1)
    assert [r["date"] for r in work()] == ["2026-12-09"]
    save(dict(record, issues=[dict(record["issues"][0], materialNo="A01")]), 2)
    assert len(work()) == 1
    changed = dict(record, note="补记", issues=[dict(record["issues"][0], note="补记")])
    save(changed, 3)
    assert len(work()) == 1
    writer.headers.update({"If-Match": "1", "X-IQC-Draft-Revision": "4"})
    writer.save_record(db, "edit", changed)
    assert not work()


def test_mobile_pages_and_cursor(factory):
    from app.services.iqc.mobile_read import Mobile
    db, folder = factory
    def read(path, user="模拟登记员", **params):
        return Mobile(db, folder, user, "模拟会话"+user, params).read(path)
    start = read("work")["cursor"]
    for i in range(53):
        add(factory, sample(f"p{i:02}", None if i == 0 else 54))
    for i in range(24):
        add(factory, sample(f"next{i}", 55, name=f"模拟·供方{i:02}有限公司"))
    directory = read("suppliers")
    assert (len(directory["items"]), directory["total"], directory["nextPage"]) == (20, 25, 2)
    assert read("suppliers", q="供方 23")["items"][0]["name"] == "模拟·供方23有限公司"
    assert read("suppliers", q="模拟供方23有限公司")["exact"]["id"] == 25
    first = read("suppliers/1/arrivals", size="50")
    second = read("suppliers/1/arrivals", size="50", page=2)
    assert len({r["id"] for r in first["items"]+second["items"]}) == 53
    assert first["supplier"]["recentCount"] == 5 and first["supplier"]["risk"]
    assert "standard" not in json.dumps(first)
    assert read("records/p02")["record"]["id"] == "p02"
    assert not read("records/p02", user="模拟同事")["editable"]
    assert read("work")["total"] == 1
    seen = []
    while True:
        part = read("changes", cursor=start)
        seen.extend(x["id"] for x in part["items"])
        start = part["cursor"]
        if not part["hasMore"]:
            break
    assert len(seen) == len(set(seen)) == 77
    assert not read("changes", cursor=start)["items"]
    other = read("work", user="模拟同事")["cursor"]
    writer = intake.Intake(folder, {"If-Match": "0"}, "模拟登记员", "huaxing")
    draft = dict(record=dict(id="private", supplier="模拟·个人草稿", photos=[]), baseRev=0, progress={})
    writer.save_draft(db, "private", draft)
    assert read("records/private")["draft"]["rev"] == 1
    assert read("changes", cursor=start)["items"][0]["kind"] == "draft"
    assert not read("changes", user="模拟同事", cursor=other)["items"]
    for path, params in [("records/private", {}), ("changes", {"cursor": start}), ("work", {"size": 51})]:
        with pytest.raises(storage.Problem):
            read(path, user="模拟同事", **params)


def test_six_factories_and_v2_auth(monkeypatch, tmp_path):
    from test_supplier_quality import make_client, login_as, entry, publish
    monkeypatch.setenv("IQC_ARCHIVE_DIR", str(tmp_path))
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        images = set()
        for i, factory_id in enumerate(("huaxing", "huadeng", "huakang-a", "huakang-b", "huakang-c", "huakang-d")):
            base, headers = entry(client, factory_id)
            publish(client, base, headers, i+1, (i*40, 25, 25))
            api = base+"mobile/api/"
            images.add(client.get(api+"media/check/issue", headers=headers).content)
            assert client.get(api+"v2/records/check", headers=headers).json()["record"]["rating"]["total"] == 59-i
            assert client.get(api+"v2/suppliers", headers=headers).json()["total"] == 1
        assert len(images) == 6
        login_as(client, "qc_inspector")
        assert client.get(api+"v2/work", headers=headers).status_code == 403


def test_move_supplier_and_media_privacy(factory):
    from app.services.iqc.mobile_read import Mobile
    db, folder = factory
    original = sample("rename", None)
    first = add(factory, original)
    def changes():
        return Mobile(db, folder, "模拟同事", "grant", {"cursor": cursor}).read("changes")
    cursor = Mobile(db, folder, "模拟同事", "grant", {}).read("work")["cursor"]
    writer = intake.Intake(folder, {"If-Match": "1", "X-IQC-New-Supplier": "1"}, "模拟登记员", "huaxing")
    updated = dict(original, supplier="模拟·更正全称", photos=original["photos"][:1])
    second = writer.save_record(db, "rename", updated)
    event, = changes()["items"]
    assert event["previousSupplierId"] == first["supplier"]["id"]
    assert event["supplierId"] == second["supplier"]["id"] != event["previousSupplierId"]
    assert query(factory).suppliers()["total"] == 1
    assert len(query(factory).detail("rename", arrival=True)["record"]["revisions"][0]["attachments"]) == 2
    with pytest.raises(storage.Problem):
        query(factory).media("rename", "issue", False)


def test_unverified_offline_draft_and_unknown_version(factory, monkeypatch):
    from app.services.iqc import rules
    db, folder = factory
    draft = sample("offline", 56)
    draft["photos"] = []
    writer = intake.Intake(folder, {"If-Match": "0"}, "模拟登记员", "huaxing")
    new = dict(rules.STANDARD, version="test58", passScore=58)
    monkeypatch.setitem(rules.STANDARDS, "test58", new)
    monkeypatch.setattr(intake, "STANDARD", new)
    with pytest.raises(intake.Problem) as review:
        writer.save_draft(db, "offline", dict(record=draft, baseRev=0, progress={}))
    assert review.value.details["code"] == "rule_review"
    writer.headers["X-IQC-Reviewed-Rule"] = draft["rating"]["standard"]["version"]
    assert writer.save_draft(db, "offline", dict(record=draft, baseRev=0, progress={}))["rev"] == 1
    assert db.execute("SELECT COUNT(*) FROM record_revisions").fetchone()[0] == 0
    add(factory, sample("check", 56))
    monkeypatch.delitem(rules.STANDARDS, "test58")
    assert query(factory).detail("check", "rating")["evaluation"]["review"]
    assert query(factory, status="fail").suppliers()["total"] == 0
    assert query(factory, status="pass").suppliers()["total"] == 0


def test_migration_rejects_unknown_structure(factory):
    db, folder = factory
    db.execute("CREATE TABLE unexpected(x)")
    with pytest.raises(storage.Problem):
        storage.upgrade(db, folder, "huaxing")


def test_summary_delta_replay(factory):
    from app.services.iqc.mobile_read import Mobile
    def read(path, **params):
        return Mobile(*factory, "模拟登记员", "grant", params).read(path)
    add(factory, sample("one", 50))
    add(factory, sample("two", 57, name="模拟·不变"))
    start = read("work", initial="1")
    known = ",".join(i["tag"] for i in start["directory"]["items"])
    correct(factory, "one", 52, 1)
    delta = read("changes", cursor=start["cursor"], known=known)
    assert delta == read("changes", cursor=start["cursor"], known=known)
    assert len(delta["items"]) == 1
    rows = delta["summary"]["directory"]["items"]
    assert len([r for r in rows if isinstance(r, str)]) == 1
    assert [r["recentAvg"] for r in rows if isinstance(r, dict)] == [52]
    assert "summary" not in read("changes", cursor=delta["cursor"], known=known)
