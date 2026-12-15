"""Append within the writer's transaction; never expose historical media URLs."""
import json
from .business import Problem
from .rules import line


def retain(db, rid, sid, actor=None, reason=None, prior_sid=None):
    rev, body, updated = db.execute("SELECT rev,body,updated FROM records WHERE id=?", (rid,)).fetchone()
    previous = db.execute("SELECT MAX(rev) FROM record_revisions WHERE record_id=?", (rid,)).fetchone()[0]
    if actor is not None and (previous or 0) != rev-1:
        raise Problem(503, "记录版本链不完整")
    action = "升级时留存" if actor is None else "更正" if previous else "归档"
    db.execute("INSERT INTO record_revisions VALUES (?,?,?,?,?,?,?,?,?)",
               (rid, rev, previous, body, sid, action, actor, updated, reason))
    for pos, photo in enumerate(json.loads(body).get("photos", [])):
        media = db.execute("SELECT digest FROM media WHERE record_id=? AND id=?", (rid, photo["id"])).fetchone()
        if not media:
            raise Problem(503, "缺少归档照片")
        db.execute("INSERT INTO revision_media VALUES (?,?,?,?,?,?,?)",
                   (rid, rev, pos, photo["id"], media[0], photo.get("issueId"), json.dumps(photo.get("marks", []))))
    if actor is not None:
        db.execute("""INSERT INTO sync_changes(kind,object_id,rev,supplier_id,prior_supplier_id)
                      VALUES ('record',?,?,?,?)""", (rid, rev, sid, prior_sid))


def revisions(db, rid):
    results = []
    before = {}
    for rev, previous, raw, action, actor, occurred, reason in db.execute("""
            SELECT rev,previous_rev,body,action,actor,occurred,reason FROM record_revisions
            WHERE record_id=? ORDER BY rev""", (rid,)):
        current = json.loads(raw)
        rating = current.get("rating") or {}
        score = rating.get("total")
        if line(raw, score) is None:
            score = None
        old_items = (before.get("rating") or {}).get("items", {})
        fields, evidence = [], []
        for f in (rating.get("standard") or {}).get("items", []):
            key = f["key"]
            item = rating.get("items", {}).get(key, {})
            if previous and item != old_items.get(key):
                fields.append(f["label"])
            if item.get("issueIds"):
                evidence.append(dict(label=f["label"], issues=item["issueIds"]))
        if previous:
            fields.extend(label for key, label in (("supplier", "供方"), ("date", "来料日"), ("issues", "问题"),
                          ("photos", "附件或标注"), ("note", "随手记")) if before.get(key) != current.get(key))
        results.append(dict(rev=rev, previousRev=previous, action=action, actor=actor, occurred=occurred,
                            reason=reason, score=score, previousScore=results[-1]["score"] if previous else None,
                            fields=fields, evidence=evidence, attachments=[
                                dict(kind=p["kind"], issue=p.get("issueId"), marked=bool(p.get("marks")))
                                for p in current.get("photos", [])]))
        before = current
    return results
