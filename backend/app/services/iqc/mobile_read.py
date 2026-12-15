"""Bounded mobile reads inside the gateway's authorized SQLite read snapshot."""
import hashlib
import json
import re

from app.services.identity_catalog import FACTORIES
from . import rules
from .business import Filters, Problem
from .intake import KEY, supplier_key
from .repository import Repository


def stem(key):
    return re.sub(r"(股份有限公司|有限责任公司|有限公司)$", "", key) or key


class Mobile:
    def __init__(self, db, folder, actor, grant, params):
        self.db, self.actor, self.params = db, actor, params
        self.factory = FACTORIES[folder.name]
        self.repo = Repository(db, [self.factory], {}, folder)
        f = Filters(params, parse_dates=False)
        self.page = f.number("page", 1, 1_000_000)
        self.size = f.number("size", 20, 50)
        self.scope = hashlib.sha256(f"{grant}:{folder.name}:{actor}".encode()).hexdigest()[:24]
        self.high = db.execute("SELECT COALESCE(MAX(seq),0) FROM sync_changes").fetchone()[0]

    def cursor(self, seq):
        return f"{self.scope}.{seq}"

    def read(self, path):
        if path == "work":
            # A new session cannot use the previous cursor. Confirm deletions by
            # owner and ID; absence from a paginated work list proves nothing.
            if "checkDrafts" in self.params:
                ids = self.params["checkDrafts"].split(",")
                if len(ids) > 20 or not all(re.fullmatch(KEY, rid) for rid in ids):
                    raise Problem(400, "草稿核对参数无效")
                rows = self.db.execute("""SELECT d.id,d.rev FROM drafts d JOIN owners o ON o.id=d.id
                    WHERE o.actor=? AND d.body IS NULL AND d.id IN (SELECT value FROM json_each(?))""",
                                       (self.actor, json.dumps(ids)))
                return {"deleted": [dict(row) for row in rows]}
            page = self.work()
            if self.params.get("initial") == "1":
                page["directory"] = self.suppliers()
                self.compress(page, set())
            return page
        if path == "changes":
            return self.changes()
        if path == "suppliers":
            return self.suppliers()
        if match := re.fullmatch(r"suppliers/([1-9]\d{0,17})/arrivals", path):
            return self.arrivals(int(match[1]))
        if match := re.fullmatch(rf"records/({KEY})", path):
            return self.one(match[1])
        raise Problem(404, "未找到档案")

    @staticmethod
    def compress(summary, known):
        # A changed page can reorder or evict an unchanged row. Send the new
        # ordering and only the summaries the caller doesn't already have.
        for page in (summary, summary["directory"]):
            for i, item in enumerate(page["items"]):
                raw = json.dumps(item, sort_keys=True, ensure_ascii=False)
                tag = hashlib.sha256(raw.encode()).hexdigest()[:24]
                if tag in known:
                    page["items"][i] = tag
                else:
                    item["tag"] = tag

    def paginate(self, sql, args, order):
        total = self.db.execute(f"SELECT COUNT(*) FROM ({sql})", args).fetchone()[0]
        rows = self.db.execute(f"{sql} ORDER BY {order} LIMIT ? OFFSET ?",
                               [*args, self.size, (self.page-1)*self.size])
        return dict(items=[dict(r) for r in rows], total=total, page=self.page, size=self.size,
                    nextPage=self.page+1 if self.page*self.size < total else None, cursor=self.cursor(self.high))

    def work(self):
        sql = """WITH pending AS (
            SELECT o.id,r.rev,d.rev AS draftRev,CASE WHEN json_extract(d.body,'$.baseRev')=coalesce(r.rev,0)
                THEN json_extract(d.body,'$.record') ELSE r.body END AS doc
            FROM owners o LEFT JOIN records r ON r.id=o.id LEFT JOIN drafts d ON d.id=o.id
            LEFT JOIN evaluation_lookup e ON e.id=r.id AND e.form='rating'
            WHERE o.actor=? AND (r.id IS NOT NULL OR d.id IS NOT NULL)
              AND (d.id IS NULL OR d.body IS NOT NULL)
              AND (e.id IS NULL OR (json_extract(d.body,'$.baseRev')=r.rev AND
                (json_extract(d.body,'$.progress.correction') IS NOT NULL OR
                 json_extract(d.body,'$.record.rating.state') IS NOT 'submitted' OR
                 json_extract(d.body,'$.record.date') IS NOT json_extract(r.body,'$.date') OR
                 json_extract(d.body,'$.record.issues') IS NOT json_extract(r.body,'$.issues') OR
                 json_extract(d.body,'$.record.note') IS NOT json_extract(r.body,'$.note') OR
                 json_extract(d.body,'$.record.photos') IS NOT json_extract(r.body,'$.photos')))))
            SELECT id,rev,draftRev,substr(json_extract(doc,'$.supplier'),1,200) supplier,
            json_extract(doc,'$.date') date,json_extract(doc,'$.createdAt') createdAt,
            json_extract(doc,'$.rating.state') state FROM pending WHERE doc IS NOT NULL"""
        return self.paginate(sql, [self.actor], "date DESC,createdAt DESC,id DESC")

    def suppliers(self, sid=None):
        key = supplier_key(self.params.get("q", ""))
        sql = """SELECT s.id,s.name,s.scope,(SELECT MAX(used) FROM supplier_arrivals WHERE supplier_id=s.id) used
            FROM suppliers s WHERE s.scope=? AND EXISTS
            (SELECT 1 FROM supplier_arrivals a WHERE a.supplier_id=s.id)"""
        args = [self.factory]
        if sid is not None:
            row = self.db.execute(sql+" AND s.id=?", [self.factory, sid]).fetchone()
            if not row:
                raise Problem(404, "未找到供方")
            item = dict(row)
            self.repo.recent(item)
            return item
        if key:
            sql += " AND instr(s.name_key,?)>0"
            args.append(stem(key))
        page = self.paginate(sql, args, "used DESC,s.id")
        for item in page["items"]:
            self.repo.recent(item)
        if key:
            self.db.create_function("stem", 1, stem, deterministic=True)
            exact = self.db.execute(sql+" AND s.name_key=?", [*args, key]).fetchone()
            page["exact"] = dict(exact) if exact else None
            page["similar"] = [dict(r) for r in self.db.execute(
                sql+" AND stem(s.name_key)=? ORDER BY s.id LIMIT 2", [*args, key])]
        return page

    def arrivals(self, sid):
        supplier = self.suppliers(sid)
        self.repo.filters = Filters({"page": self.page, "size": self.size})
        page = self.repo.records("arrivals", sid=sid)
        self.repo.preview_photos(page, "receipt")
        page.update(supplier=supplier, cursor=self.cursor(self.high),
                    nextPage=self.page+1 if self.page*self.size < page["total"] else None)
        return page

    def one(self, rid):
        result = {}
        row = self.db.execute("""SELECT r.body,r.rev,a.supplier_id,o.actor FROM records r
            JOIN arrival_lookup a ON r.id=a.id JOIN owners o ON r.id=o.id
            JOIN suppliers s ON s.id=a.supplier_id WHERE r.id=? AND s.scope=?""", (rid, self.factory)).fetchone()
        if row:
            raw, rev, sid, owner = row
            record = json.loads(raw)
            rating = record.get("rating") or {}
            if rating.get("state") == "submitted":
                line = rules.line(raw, rating.get("total"))
                rating["passed"] = rating["total"] >= line if line is not None else None
            result.update(record=record, rev=rev, supplierId=sid, editable=owner == self.actor)
        draft = self.db.execute("""SELECT d.body,d.rev FROM drafts d JOIN owners o ON o.id=d.id
                                WHERE d.id=? AND o.actor=?""", (rid, self.actor)).fetchone()
        if draft and draft[0] is not None:
            result.update(draft=dict(draft=json.loads(draft[0]), rev=draft[1]), editable=True)
        elif draft and row:
            result.update(draftRev=draft[1], dismissed=True)
        if not result:
            raise Problem(404, "未找到可查看的记录")
        return result

    def changes(self):
        token = self.params.get("cursor", "")
        match = re.fullmatch(r"([0-9a-f]{24})\.(\d{1,19})", token)
        if not match or match[1] != self.scope or int(match[2]) > self.high:
            raise Problem(410, "游标失效，请重新读取摘要")
        rows = self.db.execute("""SELECT seq,kind,object_id AS id,rev,supplier_id AS supplierId,
            prior_supplier_id AS previousSupplierId FROM sync_changes WHERE seq>? AND seq<=?
            AND (private_actor IS NULL OR private_actor=?) ORDER BY seq LIMIT ?""",
            (int(match[2]), self.high, self.actor, self.size+1)).fetchall()
        more = len(rows) > self.size
        items = [dict(row) for row in rows[:self.size]]
        result = dict(items=items, cursor=self.cursor(items[-1]["seq"] if more else self.high), hasMore=more)
        if items and not more and "known" in self.params:
            known = self.params["known"]
            if len(known) > 2500:
                raise Problem(400, "摘要参数过长")
            summary = self.work()
            summary["directory"] = self.suppliers()
            self.compress(summary, set(known.split(",")))
            result["summary"] = summary
        return result
