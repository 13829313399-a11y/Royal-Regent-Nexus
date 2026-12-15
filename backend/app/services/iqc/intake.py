"""Mobile archive validation, revision checks and immutable photo storage."""
import hashlib
import io
import json
import os
import re
import tempfile
import unicodedata
import warnings
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageOps, UnidentifiedImageError

from .business import factory_ids_match, iso_day
from .repository import refresh_record
from .history import retain
from .rules import STANDARD, registered, totals
from app.services.identity_catalog import FACTORIES

ROOT = Path(__file__).resolve().parent
PHOTO_BYTE_LIMIT = 1_000_000  # Exclusive; archived historical photos are grandfathered.
KEY = r"[a-zA-Z0-9_-]{1,100}"
# Limits mirror the existing form definitions; do not calculate or combine forms here.
FORM_LIMITS = {"performance": (10,15,5,3,3,5,5,5,5,4),
               "assessment": (10,15,5,5,5,5,5,5,5)}
FORMATS = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
           "GIF": "image/gif", "BMP": "image/bmp", "AVIF": "image/avif", "TIFF": "image/tiff"}
class Problem(Exception):
    def __init__(self, status, message, **details):
        self.status, self.message, self.details = status, message, details


def supplier_key(name):
    return "".join(c for c in unicodedata.normalize("NFKC", name).lower()
                   if not c.isspace() and not unicodedata.category(c).startswith("P"))


def supplier_scope(record):
    return record.get("factory") or (record.get("rating") or {}).get("factory") or ""


def link_supplier(db, record, used, allow_create):
    name = record["supplier"].strip()
    key, scope = supplier_key(name), supplier_scope(record)
    if not key:
        raise Problem(400, "请输入供应商全称，不能只有空格或标点")
    row = db.execute("SELECT id FROM suppliers WHERE scope=? AND name_key=?", (scope, key)).fetchone()
    if not row:
        if not allow_create:
            raise Problem(400, "请核对供应商全称后重试", code="supplier_confirmation_required")
        sid = db.execute("INSERT INTO suppliers(scope,name_key,name) VALUES(?,?,?)",
                         (scope, key, name)).lastrowid
    else:
        sid = row[0]
    db.execute("""INSERT INTO supplier_arrivals(record_id,supplier_id,used) VALUES(?,?,?)
        ON CONFLICT(record_id) DO UPDATE SET supplier_id=excluded.supplier_id,used=excluded.used
        WHERE supplier_arrivals.supplier_id != excluded.supplier_id""", (record["id"], sid, used))
    return sid


def validate_issue_links(record, previous=None, *, draft=False):
    issues = record.get("issues")
    ids = set()
    if issues is None:
        if (previous or {}).get("issues") is not None:
            raise Problem(409, "此记录使用分组随手记，请刷新后再保存")
        if record.get("note", "").strip():
            ids.add("original-note")
    else:
        if not isinstance(issues, list):
            raise Problem(400, "验货问题格式有误")
        for issue in issues:
            if (not isinstance(issue, dict) or not isinstance(issue.get("id"), str)
                    or not re.fullmatch(KEY, issue["id"]) or issue["id"] in ids
                    or not isinstance(issue.get("note"), str)):
                raise Problem(400, "验货问题编号或描述有误")
            if any(k in issue and not isinstance(issue[k], str) for k in ("materialNo", "productName", "description")):
                raise Problem(400, "料号、品名和问题描述必须是文字")
            ids.add(issue["id"])
        if record.get("note", "") != "\n\n".join(i["note"] for i in issues if i["note"]):
            raise Problem(409, "随手记文字与分组不一致，请核对版本")
    pictured = set()
    for photo in record.get("photos", []):
        if "issueId" in photo:
            if photo["kind"] != "issue" or not isinstance(photo["issueId"], str) or photo["issueId"] not in ids:
                raise Problem(400, "照片必须属于本次验货的问题")
            pictured.add(photo["issueId"])
    if not draft and issues and any(not i["note"].strip() and i["id"] not in pictured for i in issues):
        raise Problem(400, "空白问题不能归档")
    rating = record.get("rating") or {}
    if not isinstance(rating, dict) or not isinstance(rating.get("standard", {}), dict):
        raise Problem(400, "评分格式有误")
    for field in rating.get("standard", {}).get("items", []):
        item = rating["items"][field["key"]]
        if not isinstance(item, dict):
            raise Problem(400, "评分项目格式有误")
        links = item.get("issueIds", [])
        if (not isinstance(links, list) or any(not isinstance(key, str) or key not in ids for key in links)
                or len(set(links)) != len(links)):
            raise Problem(400, "扣分依据不属于本次验货")
        value = item["score"]
        reason = item.get("reason", "")
        if not isinstance(reason, str):
            raise Problem(400, "其他原因必须是文字")
        if (links or reason) and (value is None or value == field["max"]):
            raise Problem(400, "未评或满分项不应关联扣分依据")


def validate_rating(record, previous, correct_score=False, draft_rule=None):
    rating, old = record.get("rating"), previous.get("rating")
    if old and not rating:
        raise Problem(409, "不能移除已有评分，请刷新记录")
    if rating is None:
        return
    if not isinstance(rating, dict) or not registered(rating.get("standard")):
        raise Problem(409, "评分版本待核，已保留原值和依据，请核对标准", code="rule_review")
    if old and old["state"] == "submitted":
        if record["supplier"] != previous["supplier"]:
            raise Problem(409, "已提交的评分不能覆盖")
        # The archive stores server-derived totals. Normalize them before comparing a replay.
        if isinstance(rating, dict) and rating.get("standard") == old["standard"] and rating != old:
            validate_rating_values(rating, old["standard"])
        if rating == old:
            return
        # Removing an observation from a saved notebook can only remove its
        # references. All scores, reasons and other links must remain identical.
        if isinstance(record.get("issues"), list):
            ids = {i["id"] for i in record["issues"]}
            retained = {key: ({**item, "issueIds": [v for v in item["issueIds"] if v in ids]}
                              if "issueIds" in item else item) for key, item in old["items"].items()}
            if rating == {**old, "items": retained}:
                return
        if (not correct_score or not isinstance(rating, dict)
                or any(rating.get(k) != old.get(k) for k in ("state", "factory", "date"))
                or any(record.get(k) != previous.get(k) for k in record.keys() | previous.keys() if k != "rating")):
            raise Problem(409, "请从评分结果页保存修改")
    standard = old["standard"] if old else draft_rule or STANDARD
    if not isinstance(rating, dict) or rating.get("standard") != standard:
        raise Problem(409, "请人工核对旧版评分标准后确认", code="rule_review")
    if rating.get("scorer") != (old or {}).get("scorer"):
        raise Problem(400, "评分人员不能手动指定")
    validate_rating_values(rating, standard)


def validate_rating_values(rating, standard):
    if rating.get("factory") is not None and rating["factory"] not in FACTORIES.values():
        raise Problem(400, "来料记录的厂区无效")
    if not iso_day(rating.get("date")):
        raise Problem(400, "评分日期须为有效的 YYYY-MM-DD 日期")
    try:
        rating.update(totals(rating, standard))
    except ValueError as exc:
        raise Problem(400, str(exc)) from None


def valid_marks(marks):
    if not isinstance(marks, list):
        return False
    for mark in marks:
        if not isinstance(mark, dict):
            return False
        def within(key, low, high):
            value = mark.get(key)
            return type(value) in (float, int) and low <= value <= high
        if mark.get("type") in ("circle", "arrow"):
            if not all(within(k, 0, 1) for k in ("x1", "y1", "x2", "y2")):
                return False
        elif mark.get("type") == "text":
            if not (isinstance(mark.get("text"), str) and 0 < len(mark["text"]) <= 100
                    and all(within(k, 0, 1) for k in ("x", "y"))
                    and within("size", .025, .14) and within("rotation", -180, 180)
                    and mark.get("color") in ("white", "black", "red", "yellow", "green", "blue")):
                return False
        else:
            return False
    return True


class Intake:
    def __init__(self, folder, headers, actor, factory):
        self.folder = folder
        self.headers = headers
        self.actor = actor
        self.factory_id = factory
        self.factory = FACTORIES[factory]

    def bind_factory(self, record):
        rating = record.get("rating") or {}
        if not factory_ids_match(record, self.factory_id):
            raise Problem(403, "不能变更记录归属")
        if record.get("factory") not in (None, "", self.factory) or rating.get("factory") not in (None, self.factory):
            raise Problem(403, "记录厂区与授权入口不一致")
        record["factory"] = self.factory
        record["factoryId"] = self.factory_id
        if rating and not rating.get("factory"):
            rating["factory"] = self.factory

    def claim(self, db, rid):
        db.execute("INSERT OR IGNORE INTO owners VALUES (?,?)", (rid, self.actor))
        if db.execute("SELECT actor FROM owners WHERE id=?", (rid,)).fetchone()[0] != self.actor:
            raise Problem(403, "记录不属于本账号")

    def upload(self, db, rid, pid, raw):
        with db:
            self.claim(db, rid)
        digest = hashlib.sha256(raw).hexdigest()
        old = db.execute("SELECT digest FROM media WHERE record_id=? AND id=?", (rid, pid)).fetchone()
        if old:
            if old[0] != digest:
                raise Problem(409, "照片编号已被其他内容使用")
            archive, thumb = self.folder / (digest + ".hd"), self.folder / (digest + ".thumb")
            if (archive.is_file() and archive.read_bytes() == raw and thumb.is_file() and thumb.stat().st_size):
                return {"id": pid, "bytes": len(raw)}
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as im:
                    mime = FORMATS.get(im.format)
                    if not mime or im.width * im.height > 52_000_000:
                        raise Problem(415, "图片格式不支持或超过 5200 万像素，请选用 JPEG、PNG 或 WebP")
                    width, height = im.size
                    if im.getexif().get(274, 1) in (5, 6, 7, 8):
                        width, height = height, width
                    im.draft("RGB", (1024, 1024))
                    thumb = ImageOps.exif_transpose(im)
                    thumb.thumbnail((520, 520), Image.Resampling.LANCZOS)
                    preview = io.BytesIO()
                    thumb.convert("RGB").save(preview, "JPEG", quality=82, optimize=True)
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise Problem(415, "图片无法读取，请重新选择")
        # Files are immutable and content-addressed. Commit the association only after both files exist.
        for suffix, data in ((".hd", raw), (".thumb", preview.getvalue())):
            dest = self.folder / (digest + suffix)
            if old or not dest.exists():
                tmp = tempfile.NamedTemporaryFile(dir=self.folder, delete=False)
                try:
                    with tmp:
                        tmp.write(data)
                        tmp.flush()
                        os.fsync(tmp.fileno())
                    # Windows requires a closed handle for both replace and unlink.
                    os.replace(tmp.name, dest)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        with db:
            db.execute("INSERT OR IGNORE INTO media VALUES (?,?,?,?,?,?,?)",
                       (rid, pid, digest, mime, len(raw), width, height))
            saved = db.execute("SELECT digest FROM media WHERE record_id=? AND id=?", (rid, pid)).fetchone()
            if saved[0] != digest:
                raise Problem(409, "照片内容冲突")
        return {"id": pid, "bytes": len(raw)}

    def media_size(self, db, rid, pid):
        row = db.execute("SELECT bytes,digest FROM media WHERE record_id=? AND id=?", (rid, pid)).fetchone()
        if not row:
            raise Problem(400, "未收到属于此记录的照片", code="missing_media", photo=pid)
        size, digest = row
        archive, thumb = self.folder / (digest + ".hd"), self.folder / (digest + ".thumb")
        if not (archive.is_file() and archive.stat().st_size == size and thumb.is_file() and thumb.stat().st_size):
            raise Problem(503, "服务器照片不完整，请从本机副本恢复", code="missing_media", photo=pid)
        return size

    def discard_draft(self, db, rid):
        """Forget this actor's working copy, never an arrival or its history."""
        expected = self.headers.get("If-Match")
        base = self.headers.get("X-IQC-Record-Revision")
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT d.rev,d.body,coalesce(r.rev,0) AS base FROM owners o
                LEFT JOIN drafts d ON d.id=o.id LEFT JOIN records r ON r.id=o.id
                WHERE o.id=? AND o.actor=?""", (rid, self.actor)).fetchone()
            if not row:
                raise Problem(404, "未找到本人的草稿")
            rev = row["rev"] or 0
            if base != str(row["base"]):
                raise Problem(409, "归档已更新，请刷新后核对")
            if rev and row["body"] is None and expected == str(rev - 1):
                return {"id": rid, "discarded": True, "rev": rev}
            if expected != str(rev):
                raise Problem(409, "草稿已更新，请刷新后核对")
            # Keep only a revision fence so an offline tab cannot replay the deleted draft.
            rev += 1
            db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,NULL)", (rid, rev))
            db.execute("INSERT INTO sync_changes(kind,object_id,rev,private_actor) VALUES ('draft_deleted',?,?,?)",
                       (rid, rev, self.actor))
        return {"id": rid, "discarded": True, "rev": rev}

    def save_draft(self, db, rid, envelope):
        record = envelope["record"]
        if (record.get("id") != rid or not isinstance(envelope["progress"], dict)
                or type(envelope["baseRev"]) is not int or not isinstance(record.get("note", ""), str)):
            raise Problem(400, "草稿格式有误")
        self.bind_factory(record)
        validate_issue_links(record, draft=True)
        encoded = json.dumps(envelope, ensure_ascii=False, sort_keys=True)
        with db:
            db.execute("BEGIN IMMEDIATE")
            self.claim(db, rid)
            previous = db.execute("SELECT rev,body FROM drafts WHERE id=?", (rid,)).fetchone()
            rev = previous[0] if previous else 0
            archived = db.execute("SELECT rev,body FROM records WHERE id=?", (rid,)).fetchone()
            if envelope["baseRev"] != (archived[0] if archived else 0):
                raise Problem(409, "归档版本已改变，请核对服务器记录")
            historical = {p["id"] for p in json.loads(archived[1]).get("photos", [])} if archived else set()
            seen = set()
            for p in record["photos"]:
                pid = p["id"]
                if (pid in seen or p["kind"] not in ("receipt", "issue") or not valid_marks(p.get("marks", []))
                        or not re.fullmatch(KEY, pid)):
                    raise Problem(400, "草稿照片关联有误")
                seen.add(pid)
                if self.media_size(db, rid, pid) >= PHOTO_BYTE_LIMIT and pid not in historical:
                    raise Problem(413, "新增草稿照片必须小于 1,000,000 字节")
            if previous and previous[1] is None and not archived:
                raise Problem(409, "草稿已删除，请重新登记")
            saved = json.loads(previous[1]) if previous and previous[1] is not None else None
            if saved is not None:
                self.bind_factory(saved["record"])
            if record.get("rating"):
                snapshot = record["rating"].get("standard")
                prior = (json.loads(archived[1]).get("rating") or {}) if archived else {}
                prior = prior or ((saved or {}).get("record", {}).get("rating") or {})
                expected = prior.get("standard") or STANDARD
                if (not registered(snapshot) or (snapshot != expected and
                        (prior or unquote(self.headers.get("X-IQC-Reviewed-Rule", "")) != snapshot["version"]))):
                    raise Problem(409, "旧草稿标准待核，原值与照片保留在本机", code="rule_review")
            if saved != envelope:
                if self.headers.get("If-Match") != str(rev):
                    raise Problem(409, "这笔草稿已在其他设备更新")
                rev += 1
                db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?)", (rid, rev, encoded))
                db.execute("INSERT INTO sync_changes(kind,object_id,rev,private_actor) VALUES ('draft',?,?,?)",
                           (rid, rev, self.actor))
        return {"id": rid, "rev": rev}

    def save_record(self, db, rid, record):
        if not isinstance(record, dict) or record.get("id") != rid:
            raise Problem(400, "记录编号不一致")
        if not isinstance(record.get("supplier"), str) or not record["supplier"].strip():
            raise Problem(400, "请填写供应商")
        self.bind_factory(record)
        is_legacy = bool(record.get("items") or record.get("parts"))
        if (not is_legacy or record.get("date")) and not iso_day(record.get("date")):
            raise Problem(400, "来料日期须为有效的 YYYY-MM-DD 日期")
        sessions = record.get("sessions")
        for form, limits in (FORM_LIMITS.items() if sessions is not None else ()):
            length = len(limits)
            s = sessions[form]
            if (not isinstance(s["scores"], list) or len(s["scores"]) != length
                    or not isinstance(s["finished"], bool)
                    or not isinstance(s["index"], int) or not 0 <= s["index"] < length
                    or any(v is not None and (type(v) is not int or not 0 <= v <= limit)
                           for v, limit in zip(s["scores"], limits))
                    or (s["finished"] and None in s["scores"])):
                raise Problem(400, "评分状态不完整")
        if (sessions is not None and record.get("selected") not in FORM_LIMITS) or not isinstance(record.get("note", ""), str):
            raise Problem(400, "记录格式错误")
        photos = record.get("photos", [])
        if not isinstance(photos, list) or (not is_legacy and not any(p["kind"] == "receipt" for p in photos)):
            raise Problem(400, "请先归档至少一张来料单")
        seen = set()
        for p in photos:
            pid = p["id"]
            if not valid_marks(p.get("marks", [])):
                raise Problem(400, "照片标注格式有误，请核对后重试")
            if pid in seen or not re.fullmatch(KEY, pid) or p["kind"] not in ("receipt", "issue"):
                raise Problem(400, "照片未上传完成或不属于此记录")
            seen.add(pid)
        with db:
            db.execute("BEGIN IMMEDIATE")
            self.claim(db, rid)
            row = db.execute("SELECT rev,body FROM records WHERE id=?", (rid,)).fetchone()
            rev = row[0] if row else 0
            previous = json.loads(row[1]) if row else {}
            # Older records in this bound factory database may lack the rating's display name.
            # Compare normalized snapshots in memory; a replay must not rewrite history.
            if row:
                self.bind_factory(previous)
            previous_ids = {p["id"] for p in previous.get("photos", [])}
            for pid in seen:
                if self.media_size(db, rid, pid) >= PHOTO_BYTE_LIMIT and pid not in previous_ids:
                    raise Problem(413, "新增归档照片必须小于 1,000,000 字节，请重新选择照片")
            if "sessions" in previous and record.get("sessions") != previous["sessions"]:
                raise Problem(409, "旧评分保留为历史记录，不能覆盖")
            draft = db.execute("SELECT rev,body FROM drafts WHERE id=?", (rid,)).fetchone()
            rule = None
            if draft and draft["body"] is None and not row:
                raise Problem(409, "草稿已删除，请重新登记")
            if draft and draft["body"] is not None:
                saved = json.loads(draft["body"])
                if saved["baseRev"] == rev:
                    rule = registered((saved["record"].get("rating") or {}).get("standard"))
            snapshot = registered((record.get("rating") or {}).get("standard"))
            if not rule and snapshot and unquote(self.headers.get("X-IQC-Reviewed-Rule", "")) == snapshot["version"]:
                rule = snapshot
            validate_rating(record, previous, self.headers.get("X-IQC-Correct-Score") == "1", rule)
            validate_issue_links(record, previous)
            encoded = json.dumps(record, ensure_ascii=False, sort_keys=True)
            # A replay after a lost acknowledgement must not duplicate or overwrite an edit.
            changed = not row or previous != record
            if changed:
                if self.headers.get("If-Match") != str(rev):
                    raise Problem(409, "这笔记录已在其他设备更新，请先核对服务器版本")
                draft_rev = draft
                expected_draft = self.headers.get("X-IQC-Draft-Revision")
                if (draft_rev or expected_draft is not None) and expected_draft != str(draft_rev[0] if draft_rev else 0):
                    raise Problem(409, "另一设备已保存新的工作草稿，请先核对")
                rev += 1
                # Membership is the ordered photo list in this version. Keep immutable
                # media accessible to its owner for pending edits and older conflict copies.
                db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?,?)",
                           (rid, rev, encoded, datetime.now(timezone.utc).isoformat()))
            prior = db.execute("SELECT supplier_id FROM supplier_arrivals WHERE record_id=?", (rid,)).fetchone()
            sid = link_supplier(db, record, datetime.now(timezone.utc).isoformat(),
                                self.headers.get("X-IQC-New-Supplier") == "1"
                                 or (previous.get("supplier") == record["supplier"]
                                     and supplier_scope(previous) == supplier_scope(record)))
            if changed:
                reason = unquote(self.headers.get("X-IQC-Correction-Reason", "")).strip()
                if len(reason) > 500:
                    raise Problem(400, "更正原因请限制在 500 字以内")
                retain(db, rid, sid, self.actor, reason or None, prior[0] if prior else None)
                refresh_record(db, rid)
            supplier = db.execute("SELECT name,scope FROM suppliers WHERE id=?", (sid,)).fetchone()
            used, = db.execute("SELECT MAX(used) FROM supplier_arrivals WHERE supplier_id=?", (sid,)).fetchone()
        return {"id": rid, "rev": rev, "rating": record.get("rating"),
                   "supplier": {"id": sid, "name": supplier[0], "scope": supplier[1], "used": used}}

