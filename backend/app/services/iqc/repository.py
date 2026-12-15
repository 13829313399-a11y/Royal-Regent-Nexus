"""Server-side read model. Each instance is bound to one authorized workspace database."""
import json
from . import rules
from .history import revisions
from app.core.time import business_today

from .business import (Filters, LEGACY, Problem, criteria, fold, has_issue, iso_day,
                      issue_photos, material_numbers, pending_rating, string)


# Updated in the same transaction as each formal mobile archive.
INDEX_SCHEMA = """
CREATE TABLE arrival_lookup (
    id TEXT NOT NULL UNIQUE, supplier_id INTEGER NOT NULL, day TEXT, materials TEXT NOT NULL,
    po TEXT, excerpt TEXT NOT NULL, photo_count INTEGER NOT NULL, issue INTEGER NOT NULL, terms TEXT NOT NULL,
    created TEXT, pending_rating TEXT
);
CREATE INDEX issues_by_date ON arrival_lookup(issue,day DESC,created DESC,id DESC);
CREATE INDEX issues_by_supplier ON arrival_lookup(supplier_id,issue,day DESC,created DESC,id DESC);
CREATE INDEX arrivals_by_day ON arrival_lookup(day DESC,created DESC,id DESC);
CREATE INDEX arrivals_by_directory ON arrival_lookup(supplier_id,day DESC,created DESC,id DESC);
CREATE TABLE evaluation_lookup (
    id TEXT NOT NULL, form TEXT NOT NULL, supplier_id INTEGER NOT NULL, day TEXT,
    total INTEGER NOT NULL, maximum INTEGER NOT NULL, scorer TEXT, PRIMARY KEY(id,form)
);
CREATE INDEX ratings_by_supplier ON evaluation_lookup(supplier_id,form,day DESC,id DESC);
CREATE INDEX ratings_by_date ON evaluation_lookup(form,day DESC,supplier_id);
CREATE VIRTUAL TABLE record_terms USING fts5(terms,tokenize='trigram');
"""


def evaluation_rows(record, sid):
    rating = record.get("rating") or {}
    for form in ("rating", *LEGACY):
        fields = criteria(record, form)
        if fields:
            yield (record["id"], form, sid, rating["date"] if form == "rating" else iso_day(record.get("date")),
                   sum(f["score"] for f in fields), sum(f["max"] for f in fields),
                   string(rating.get("scorer")) if form == "rating" else None)


def refresh_record(db, rid):
    db.execute("DELETE FROM record_terms WHERE rowid IN (SELECT rowid FROM arrival_lookup WHERE id=?)", (rid,))
    db.execute("DELETE FROM arrival_lookup WHERE id=?", (rid,))
    db.execute("DELETE FROM evaluation_lookup WHERE id=?", (rid,))
    source = db.execute("""SELECT r.body,r.id,s.id,s.name,s.scope FROM records r
        JOIN supplier_arrivals a ON a.record_id=r.id JOIN suppliers s ON s.id=a.supplier_id WHERE r.id=?""", (rid,))
    for body, rid, sid, name, scope in source:
        r = json.loads(body)
        rating = r.get("rating") or {}
        if (r.get("id") != rid or (r.get("factory") or rating.get("factory") or "") != scope
                or (rating.get("factory") and scope != rating["factory"])):
            continue
        codes = material_numbers(r)
        po = string(r.get("poNo")) or string(r.get("po"))
        note = r.get("note") or ""
        day = iso_day(r.get("date"))
        terms = fold("\n".join(filter(None, [name, r.get("supplier"), *codes, po, string(r.get("orderNo")), note])))
        db.execute("INSERT INTO arrival_lookup VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (rid, sid, day, json.dumps(codes, ensure_ascii=False), po, note[:140],
                     len(issue_photos(r)), int(has_issue(r)), terms, string(r.get("createdAt")), pending_rating(r)))
        db.executemany("INSERT INTO evaluation_lookup VALUES (?,?,?,?,?,?,?)", evaluation_rows(r, sid))
        db.execute("INSERT INTO record_terms(rowid,terms) SELECT rowid,terms FROM arrival_lookup WHERE id=?", (rid,))


PASS_LINE = """(SELECT iqc_line(body,e.total) FROM records WHERE id=e.id AND e.form='rating')"""
ISSUE_COLS = f"""a.id,s.id AS supplierId,s.name AS supplier,s.scope AS factory,a.day AS date,
    a.materials,a.po,a.excerpt,a.photo_count AS photoCount,e.total AS score,e.maximum,{PASS_LINE} AS passScore"""
ARRIVAL_COLS = """a.id,s.id AS supplierId,s.name AS supplier,s.scope AS factory,a.day AS date,
    a.materials,a.po,a.issue AS hasIssue,a.pending_rating AS pendingRating"""
EVAL_COLS = f"""e.id,e.form,s.id AS supplierId,s.name AS supplier,s.scope AS factory,
    e.day AS date,e.total,e.maximum,e.scorer,{PASS_LINE} AS passScore"""
PHOTO_FIELDS = ("id", "kind", "issueId", "caption", "marks", "w", "h")
SORT_COLUMNS = {"score": "score", "issues": "issueCount", "evaluations": "evaluationCount",
                "date": "lastDate", "name": "name"}
ARRIVAL_ORDER = "a.day DESC,a.created DESC,a.id DESC"
RECENT = f"""SELECT v.id,v.total FROM arrival_lookup a JOIN evaluation_lookup v
    ON v.id=a.id AND v.supplier_id=a.supplier_id AND v.form='rating'
    WHERE a.supplier_id=s.id ORDER BY {ARRIVAL_ORDER} LIMIT {rules.SAMPLE_SIZE}"""
RISK = f"""(SELECT AVG(iqc_comparable(r.body,recent.total)) FROM ({RECENT}) recent
            JOIN records r ON r.id=recent.id) < {rules.RISK_LINE}"""


def decision(item):
    if "passScore" in item:
        total = item.get("score", item.get("total"))
        item["passed"] = rules.verdict(total, item if item["passScore"] is not None else None)
        item["review"] = total is not None and item["passed"] is None and item.get("form", "rating") == "rating"
    return item


class Repository:
    def __init__(self, db, factories, params, media_folder, directory_query=False):
        self.db = db
        db.create_function("iqc_line", 2, rules.line, deterministic=True)
        db.create_function("iqc_comparable", 2, rules.comparable, deterministic=True)
        self.media_folder = media_folder
        self.filters = Filters(params, parse_dates=not directory_query)
        factory = params.get("factory")
        self.scopes = tuple(factories)
        if factory:
            scope = "" if factory == "@unknown" else factory
            if scope not in self.scopes:
                raise Problem(403, "该厂区不在授权范围")
            self.scopes = (scope,)

    def access(self, args):
        args.extend(self.scopes)
        return "s.scope IN (" + ",".join("?" for _ in self.scopes) + ")" if self.scopes else "0"

    def page(self, sql, args, order, key="page", default=15, preview=None):
        page = self.filters.number(key, 1, 1_000_000)
        size = preview or self.filters.number("size", default, 50)
        total = self.db.execute(f"SELECT COUNT(*) FROM ({sql})", args).fetchone()[0]
        rows = self.db.execute(f"{sql} ORDER BY {order} LIMIT ? OFFSET ?", [*args, size, (page-1)*size])
        items = [decision(dict(row)) for row in rows]
        for item in items:
            if "materials" in item:
                item["materials"] = json.loads(item["materials"])
        return dict(items=items, total=total, page=page, size=size)

    def suppliers(self, sid=None, search=False, preview=None):
        f, args = self.filters, []
        # Only the most recent individual evaluation is displayed. Never average scores.
        rated = """FROM evaluation_lookup v JOIN arrival_lookup a ON a.id=v.id AND a.supplier_id=v.supplier_id
                   WHERE v.supplier_id=s.id AND v.form='rating'"""
        issues = "FROM arrival_lookup v WHERE v.supplier_id=s.id AND v.issue=1"
        counts = (f"(SELECT COUNT(*) {rated}{f.dates('v.day', args)}) AS evaluationCount,"
                  f"(SELECT COUNT(*) {issues}{f.dates('v.day', args)}) AS issueCount")
        latest = f"SELECT v.id {rated}{f.dates('v.day', args)} ORDER BY v.day DESC,{ARRIVAL_ORDER} LIMIT 1"
        sql = f"""SELECT s.id,s.name,s.scope AS factory,e.total AS score,e.maximum,e.day AS lastDate,
            e.id AS latestId,{counts},{PASS_LINE} AS passScore FROM suppliers s LEFT JOIN evaluation_lookup e
            ON e.form='rating' AND e.id=({latest}) WHERE {self.access(args)}
            AND EXISTS (SELECT 1 FROM supplier_arrivals a WHERE a.supplier_id=s.id)"""
        if sid is not None:
            sql += " AND s.id=?"
            args.append(sid)
        for term in f.terms:
            sql += " AND instr(fold(s.name),?)>0"
            args.append(term)
        status = f.params.get("status", "")
        if status and not search and sid is None:
            if status not in ("fail", "low5", "issues", "pass", "unrated"):
                raise Problem(400, "不支持的状态筛选")
            if status == "fail":
                sql += f" AND e.total < {PASS_LINE}"
            elif status == "low5":
                sql += f" AND {RISK}"
            elif status == "issues":
                sql += f" AND EXISTS(SELECT 1 {issues}{f.dates('v.day', args)})"
            elif status == "pass":
                sql += f" AND e.total >= {PASS_LINE}"
            elif status == "unrated":
                sql += " AND e.total IS NULL"
        if search and (f.start or f.end):
            sql += (f" AND (EXISTS(SELECT 1 FROM evaluation_lookup v WHERE v.supplier_id=s.id{f.dates('v.day', args)})"
                     f" OR EXISTS(SELECT 1 FROM arrival_lookup v WHERE v.supplier_id=s.id{f.dates('v.day', args)}))")
        sort = f.params.get("sort", "date")
        direction = f.params.get("dir", "asc" if sort == "name" else "desc")
        if sort not in SORT_COLUMNS or direction not in ("asc", "desc"):
            raise Problem(400, "不支持的排序")
        col = SORT_COLUMNS[sort]
        page = self.page(sql, args, f"{col} IS NULL,{col} {direction},s.id",
                         "sp" if search else "page", 5 if search else 15, preview)
        page["riskLine"] = rules.RISK_LINE
        for item in page["items"]:
            self.recent(item)
        return page

    def recent(self, item):
        rows = self.db.execute(f"""SELECT r.body,x.total FROM ({RECENT.replace('s.id', '?')}) x
                                JOIN records r ON r.id=x.id""", (item["id"],))
        groups = {}
        for raw, total in rows:
            if rules.line(raw, total) is None:
                continue
            rule = json.loads(raw)["rating"]["standard"]
            key = "default" if rules.compatible(rule) else rule["version"]
            group = groups.setdefault(key, dict(maximum=sum(i["max"] for i in rule["items"]), scores=[]))
            group["scores"].append(total)
        for group in groups.values():
            scores = group.pop("scores")
            group.update(count=len(scores), average=rules.average(scores))
        current = groups.get("default", {})
        avg = current.get("average")
        item.update(recentAvg=avg, recentCount=current.get("count", 0), recentMaximum=current.get("maximum"),
                    risk=avg is not None and avg < rules.RISK_LINE, scoreGroups=groups)

    def records(self, kind, *, sid=None, history=False, group=False, preview=None):
        args = []
        if kind == "evaluations":
            sql = f"""SELECT {EVAL_COLS} FROM evaluation_lookup e JOIN arrival_lookup a
                ON a.id=e.id AND a.supplier_id=e.supplier_id"""
        elif kind == "issues":
            sql = f"""SELECT {ISSUE_COLS} FROM arrival_lookup a
                LEFT JOIN evaluation_lookup e ON e.id=a.id AND e.supplier_id=a.supplier_id AND e.form='rating'"""
        else:
            sql = f"SELECT {ARRIVAL_COLS} FROM arrival_lookup a"
        sql += f" JOIN suppliers s ON s.id=a.supplier_id WHERE {self.access(args)}"
        if kind == "issues":
            sql += " AND a.issue=1"
            supplier_param = self.filters.params.get("supplier", "")
            if supplier_param and sid is None and not group:
                if not supplier_param.isdigit() or int(supplier_param) < 1:
                    raise Problem(400, "供应商筛选参数无效")
                sid = int(supplier_param)
        if sid is not None:
            sql += " AND s.id=?"
            args.append(sid)
        column = "e.day" if kind == "evaluations" else "a.day"
        if not history:
            sql += self.filters.dates(column, args)
            for term in self.filters.terms:
                if len(term) >= 3:
                    sql += " AND a.rowid IN (SELECT rowid FROM record_terms WHERE record_terms MATCH ?)"
                    args.append('"' + term.replace('"', '""') + '"')
                else:
                    sql += " AND instr(a.terms,?)>0"
                    args.append(term)
        order = f"e.day DESC,{ARRIVAL_ORDER},e.form" if kind == "evaluations" else ARRIVAL_ORDER
        key = {"arrivals":"ap", "evaluations":"ep", "issues":"ip"}[kind] if group or history else "page"
        page = self.page(sql, args, order, key, 5 if group or history else 15, preview)
        if kind == "arrivals":
            by_id = {r["id"]: r for r in page["items"]}
            for item in by_id.values():
                item["evaluations"] = []
                item["hasIssue"] = bool(item["hasIssue"])
            for evaluation in self.record_evaluations(list(by_id)):
                by_id[evaluation["id"]]["evaluations"].append(evaluation)
        elif kind == "issues" and not group and not history:
            self.preview_photos(page, "issue")
            if preview is None and sid is None or (preview is None and self.filters.params.get("supplier")):
                today = business_today()
                t_args = [today]
                today_total = self.db.execute(f"""SELECT COUNT(*) FROM arrival_lookup a
                    JOIN suppliers s ON s.id=a.supplier_id
                    WHERE a.issue=1 AND a.day=? AND {self.access(t_args)}""", t_args).fetchone()[0]
                a_args = []
                all_total = self.db.execute(f"""SELECT COUNT(*) FROM arrival_lookup a
                    JOIN suppliers s ON s.id=a.supplier_id
                    WHERE a.issue=1 AND {self.access(a_args)}""", a_args).fetchone()[0]
                s_args = []
                sup_rows = self.db.execute(f"""SELECT DISTINCT s.id,s.name FROM suppliers s
                    JOIN arrival_lookup a ON a.supplier_id=s.id
                    WHERE a.issue=1 AND {self.access(s_args)} ORDER BY s.name""", s_args)
                page["today"] = today
                page["todayTotal"] = today_total
                page["allTotal"] = all_total
                page["suppliers"] = [dict(r) for r in sup_rows]
        return page

    def record_evaluations(self, rids):
        """Read only confirmed forms belonging to these already paginated archives."""
        if not rids:
            return []
        args = list(rids)
        slots = ",".join("?" for _ in rids)
        rows = self.db.execute(f"""SELECT {EVAL_COLS} FROM evaluation_lookup e
            JOIN arrival_lookup a ON a.id=e.id AND a.supplier_id=e.supplier_id
            JOIN suppliers s ON s.id=a.supplier_id WHERE a.id IN ({slots}) AND {self.access(args)}
            ORDER BY e.id,e.form""",args)
        return [decision(dict(row)) for row in rows]

    def overview(self):
        suppliers = self.suppliers(preview=4)
        issues = self.records("issues", preview=4)
        args = []
        count = self.db.execute(f"""SELECT COUNT(DISTINCT e.supplier_id) FROM evaluation_lookup e
            JOIN arrival_lookup a ON a.id=e.id AND a.supplier_id=e.supplier_id
            JOIN suppliers s ON s.id=e.supplier_id WHERE {self.access(args)} AND e.form='rating'
            {self.filters.dates('e.day', args)}""", args).fetchone()[0]
        today = business_today()
        args = [today]
        today_issues = self.db.execute(f"""SELECT COUNT(*) FROM arrival_lookup a
            JOIN suppliers s ON s.id=a.supplier_id
            WHERE a.issue=1 AND a.day=? AND {self.access(args)}""", args).fetchone()[0]
        args = []
        low_score_suppliers = self.db.execute(f"""SELECT COUNT(*) FROM suppliers s
            WHERE {self.access(args)} AND {RISK}""", args).fetchone()[0]
        return dict(supplierCount=suppliers["total"], evaluatedCount=count, issueCount=issues["total"],
                    today=today, todayIssueCount=today_issues, lowScoreSupplierCount=low_score_suppliers,
                    suppliers=suppliers, issues=issues, riskLine=rules.RISK_LINE)

    def supplier(self, sid):
        rows = self.suppliers(sid=sid)["items"]
        if not rows:
            raise Problem(404, "未找到可查看的供应商")
        section = self.filters.params.get("section")
        if section:
            if section not in ("arrivals", "issues"):
                raise Problem(400, "不支持的档案内容")
            history = self.records(section,sid=sid,history=True)
            self.preview_photos(history, "receipt" if section == "arrivals" else "issue")
            return {"supplier":rows[0], section:history}
        # v1 clients without a section still receive their two original history pages.
        return dict(supplier=rows[0], evaluations=self.records("evaluations", sid=sid, history=True),
                    issues=self.records("issues", sid=sid, history=True))

    def preview_photos(self, page, kind):
        """Small ordered references for this authorized page. Image bytes use the existing media route."""
        items = {item["id"]: item for item in page["items"]}
        if not items:
            return
        args = list(items)
        slots = ",".join("?" for _ in items)
        rows = self.db.execute(f"""SELECT r.id,json_extract(r.body,'$.photos') FROM records r
            JOIN arrival_lookup a ON a.id=r.id JOIN suppliers s ON s.id=a.supplier_id
            WHERE r.id IN ({slots}) AND {self.access(args)}""",args)
        for rid, raw in rows:
            photos = [p for p in json.loads(raw or "[]") if p["kind"] == kind]
            items[rid]["previewCount"] = len(photos)
            items[rid]["previewPhotos"] = [{k:p.get(k) for k in PHOTO_FIELDS} for p in photos[:4]]

    def search(self):
        return dict(suppliers=self.suppliers(search=True), arrivals=self.records("arrivals", group=True),
                    evaluations=self.records("evaluations", group=True),
                    issues=self.records("issues", group=True))

    def archive(self, rid):
        args = [rid]
        row = self.db.execute(f"""SELECT r.body,r.rev,r.updated,s.id,s.name,s.scope FROM arrival_lookup a
            JOIN records r ON r.id=a.id JOIN suppliers s ON s.id=a.supplier_id
            WHERE a.id=? AND {self.access(args)}""", args).fetchone()
        if not row:
            raise Problem(404, "未找到可查看的记录")
        r = json.loads(row["body"])
        photos = [{k: p.get(k) for k in PHOTO_FIELDS}
                  for p in r.get("photos") or []]
        record = dict(id=rid, rev=row["rev"], supplierId=row["id"], supplier=row["name"],
                      originalSupplier=r.get("supplier"), factory=row["scope"], date=iso_day(r.get("date")),
                      createdAt=string(r.get("createdAt")), updated=row["updated"], recorder=None,
                      materials=material_numbers(r), po=string(r.get("poNo")) or string(r.get("po")),
                      orderNo=string(r.get("orderNo")), items=r.get("items") or [], parts=r.get("parts") or [],
                      note=r.get("note") or "", photos=photos,
                      issues=r.get("issues", [{"id": "original-note", "note": r["note"]}] if r.get("note") else []))
        record["revisions"] = revisions(self.db, rid)
        return r, record

    def detail(self, rid, form=None, *, arrival=False):
        raw, record = self.archive(rid)
        rows = self.record_evaluations([rid])
        if arrival:
            return dict(record=record, evaluations=rows, pendingRating=pending_rating(raw), hasIssue=has_issue(raw))
        if not form and has_issue(raw):
            return dict(record=record, evaluations=rows, reportPath=None)
        for row in rows:
            if form == row["form"]:
                rating = raw.get("rating") if form == "rating" else {}
                standard = rating.get("standard", {})
                return dict(record=record, evaluation=row, items=criteria(raw, form),
                            version=standard.get("version"), passScore=row["passScore"],
                            passed=row["passed"], hasIssue=has_issue(raw))
        raise Problem(404, "未找到可查看的记录")

    def media(self, rid, pid, thumb):
        # Upload success alone is not membership in the published version.
        args = [rid, pid]
        table, column = "media", "digest"
        row = self.db.execute(f"""SELECT m.mime,m.{column} AS content FROM {table} m
            JOIN arrival_lookup a ON a.id=m.record_id JOIN records r ON r.id=a.id
            JOIN suppliers s ON s.id=a.supplier_id WHERE m.record_id=? AND m.id=? AND {self.access(args)}
            AND EXISTS(SELECT 1 FROM json_each(r.body,'$.photos') p WHERE json_extract(p.value,'$.id')=m.id
            AND json_extract(p.value,'$.kind') IN ('receipt','issue'))""",args).fetchone()
        if not row:
            raise Problem(404, "未找到可查看的照片")
        content = row["content"]
        if self.media_folder:
            if len(content) != 64 or any(c not in "0123456789abcdef" for c in content):
                raise Problem(503, "归档照片索引无效")
            content = (self.media_folder / (content + (".thumb" if thumb else ".hd"))).read_bytes()
        return ("image/jpeg" if thumb else row["mime"]), content
