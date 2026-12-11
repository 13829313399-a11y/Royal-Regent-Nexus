"""Native, versioned cells over the original workbook. Never creates ledger lines."""
from collections import Counter, defaultdict
import re
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit
from app.services import buzzbee_schedule_excel as excel
from app.services.auth import now_text
from app.services.transaction_lock import lock_transaction

BOOK_ID = "huaxing/buzzbee"


def book_scope(factory, customer):
    scope = f"{factory}/{customer}"
    return scope if len(scope) <= 64 else excel.digest([factory, customer])


def reserve(db, book_id=BOOK_ID):
    lock_transaction(db, "customer-online-schedule", book_id)


def cell(row, field):
    return row.cells.get(field, excel.EMPTY)


def same(a, b):
    return (a["t"], a["v"]) == (b["t"], b["v"])


def write_cell(row, field, value, revision, origin):
    row.cells = {**row.cells, field: value}
    row.versions = {**row.versions, field: revision}
    row.changes = {**row.changes, field: origin}


def audit(db, book, origin, actor, details, audit_id=None):
    db.add(Edit(book_id=book.id, id=audit_id or uuid4().hex, revision=book.revision, actor=actor,
                at=now_text(), origin=origin, details=details))


def public_row(row, columns, original):
    from app.services.buzzbee_schedule_display import display_values
    return {"id": row.id, "position": row.position, "sheet": row.sheet, "linked": bool(row.link),
            "values": {k: v["v"] for k, v in row.cells.items()}, "versions": row.versions,
            "display": display_values(row, columns, original)}


def linked_rows(records, normalize_sku=True):
    # The official order sheets carry the base SKU. ITEM may add a numeric version
    # suffix. Only join a unique full contract and SKU across the actual sheets,
    # rejecting conflicting references, ambiguous splits, and multiple ITEM rows.
    groups = defaultdict(list)
    for record in records:
        cells = record["cells"]
        def value(field):
            return cells.get(field, excel.EMPTY)["v"].strip().casefold()
        contract, product = value("contract_no"), value("product_no")
        if not record["identity"]:
            continue
        base = re.fullmatch(r"(\d+)(?:-\d+)?", product)
        canonical = (contract, base[1] if normalize_sku and base else product) if contract else (record["identity"], product)
        groups[canonical].append(record)
    links = {}
    for identity, peers in groups.items():
        sheets = [r["sheet"] for r in peers]
        if len(peers) < 2 or len(set(sheets)) != len(sheets) or sum(s not in ("order","review") for s in sheets) > 1:
            continue
        if any(len({r["cells"][f]["v"].strip().casefold() for r in peers if r["cells"].get(f, {}).get("v")}) > 1
               for f in ("reference_no", "po_no", "split_source")):
            continue
        full_skus = {r["cells"]["product_no"]["v"].strip().casefold() for r in peers}
        if len(full_skus - {identity[1]}) > 1:
            continue
        for r in peers:
            links[(r["sheet"], r["position"])] = excel.digest(identity)
    return links


def recoverable_history(incoming, existing, previous):
    from .buzzbee_schedule_po import historical_key, matches, sku_family

    prior_by_product = defaultdict(list)
    for row in existing:
        for cells in (row.cells, row.baseline):
            key = historical_key(cells)
            if key[3]:
                prior_by_product[(row.sheet, sku_family(key[3]))].append(key)
    links = linked_rows(incoming)
    groups = defaultdict(list)
    for record in incoming:
        position = (record["sheet"], record["position"])
        link = links.get(position)
        if link:
            groups[link].append(record)
    recoverable = set()
    for rows in groups.values():
        if len(rows) != 3 or not {"order", "review"} <= {r["sheet"] for r in rows}:
            continue
        keys = [(r, historical_key(r["cells"])) for r in rows]
        if any(not all(key[:2]) or (r["sheet"], r["identity"]) in previous or
               any(key[:2] == prior[:2] or matches(key, prior)
                   for prior in prior_by_product[(r["sheet"], sku_family(key[3]))])
               for r, key in keys):
            continue
        # This is a complete, independently identified existing order in the
        # source workbook, so import all three rows together or leave it alone.
        recoverable.update((r["sheet"], r["position"]) for r in rows)
    return recoverable


def adopt_uploaded_layout(db, book, existing, incoming, layout, content, filename, revision, report):
    """Reuse physical IDs and PO receipts when replacing the Excel envelope is lossless."""
    def locator(sheet, identity, position):
        return (sheet, identity or ("row", position))
    previous = defaultdict(list)
    for row in existing:
        previous[locator(row.sheet, row.identity, row.position)].append(row)
    incoming_by_key = defaultdict(dict)
    for record in incoming:
        key = locator(record["sheet"], record["identity"], record["position"])
        incoming_by_key[key][record["position"]] = record
    matched = {}
    for key, rows in previous.items():
        candidates = incoming_by_key.get(key, {})
        if len(rows) == len(candidates) == 1:
            matched[(key, next(iter(candidates)))] = rows[0]
            continue
        # Duplicate identities cannot be reassigned. An unchanged set at the
        # same physical addresses does not make other rows unsafe to restore.
        if book.id != BOOK_ID or len(rows) != len(candidates) or set(candidates) != {r.position for r in rows}:
            return False
        for row in rows:
            cells = candidates[row.position]["cells"]
            if book.layout[row.sheet]["columns"] != layout[row.sheet]["columns"] or any(
                    not same(cell(row, field), cells.get(field, excel.EMPTY)) for field in row.cells.keys() | cells.keys()):
                return False
            matched[(key, row.position)] = row
    recovered = recoverable_history(incoming, existing, previous) if book.id == BOOK_ID else set()
    registered = {r.identity for r in existing if r.identity}
    pairs = []
    skipped = []
    for record in incoming:
        key = locator(record["sheet"], record["identity"], record["position"])
        row = matched.get((key, record["position"]))
        if row is None and (record["sheet"], record["position"]) not in recovered and (
                len(incoming_by_key[key]) > 1 or record["sheet"] in book.layout or
                (record["identity"] and record["identity"] not in registered)):
            skipped.append(record)
            continue
        pairs.append((record, row))
    # Under the book write lock, park positions before moving or swapping two rows.
    db.execute(update(Row).where(Row.book_id == book.id).values(position=-Row.position)
               .execution_options(synchronize_session=False))
    from sqlalchemy.orm.attributes import flag_modified
    for record in skipped:
        spec = layout[record["sheet"]]
        spec.setdefault("excluded_positions", []).append(record["position"])
        key = locator(record["sheet"], record["identity"], record["position"])
        kind = "ambiguous" if len(incoming_by_key[key]) > 1 else "unmatched"
        report[kind] += 1
        if len(report["issues"]) < 100:
            report["issues"].append(dict(kind=kind, sheet=spec["label"], row=record["position"], field=""))
    links = linked_rows([r for r,_ in pairs], book.id == BOOK_ID)
    for sheet, spec in layout.items():
        old = book.layout.get(sheet)
        if old:
            spec["schema_revision"] = (revision if old["columns"] != spec["columns"] else old.get("schema_revision", 0))
    for record, row in pairs:
        if row is None:
            db.add(Row(id=uuid4().hex, book_id=book.id, link=links.get((record["sheet"],record["position"]), ""),
                       baseline=record["cells"], changes={}, versions={c["key"]:revision for c in layout[record["sheet"]]["columns"]}, **record))
            report["imported"] += 1
            continue
        fields = {c["key"] for c in layout[row.sheet]["columns"]}
        values = record["cells"]
        changed = {field for field in fields if not same(cell(row, field), values.get(field, excel.EMPTY))}
        report["updated"] += len(changed)
        versions = {field:revision for field in fields} if (row.position != record["position"] or book.layout[row.sheet]["columns"] != layout[row.sheet]["columns"]) else {
            **row.versions, **{field:revision for field in changed}}
        row.position = record["position"]
        flag_modified(row, "position")
        row.cells, row.baseline, row.versions, row.changes = values, values, versions, {}
        row.link = links.get((row.sheet, row.position), "")
    book.source, book.filename, book.layout, book.revision = content, filename, layout, revision
    return True


def apply_workbook(db, parsed, content, filename, actor, expected_import=None, book_id=BOOK_ID, upload_revision=None):
    layout, incoming = parsed
    reserve(db, book_id)
    book = db.get(Book, book_id)
    fingerprint = sha256(content).hexdigest()
    if book_id != BOOK_ID:
        fingerprint = excel.digest([book_id, fingerprint])
    report = dict(initialized=False, imported=0, updated=0, unmatched=0, ambiguous=0, unkeyed=0, conflicts=0, issues=[])
    def issue(kind, row, field=""):
        report[kind] += 1
        if kind == "unkeyed":
            return
        issues = report["issues"]
        if len(issues) >= 100:
            if kind != "conflicts":
                return
            removable = next((i for i, item in enumerate(issues) if item["kind"] != "conflicts"), None)
            if removable is None:
                return
            issues.pop(removable)
        col = next((c for c in layout[row["sheet"]]["columns"] if c["key"] == field), None)
        issues.append(dict(kind=kind, sheet=layout[row["sheet"]]["label"], row=row["position"], field=field,
                           column=f'{col["letter"]} · {col["label"]}' if col else ""))
    previous = db.get(Edit, fingerprint)
    if previous is not None and (upload_revision is None or (book and book.last_digest == fingerprint and previous.revision == book.revision)):
        return {**previous.details[0], "duplicate": True}
    if expected_import is not None and expected_import != (book.last_digest if book else "new"):
        raise HTTPException(409, "另一位跟客刚导入了排期，请刷新核对后重新选择文件")
    if book is None:
        book = Book(id=book_id, filename=filename, source=content, layout=layout, revision=1, last_digest=fingerprint)
        db.add(book)
        links = linked_rows(incoming, book_id == BOOK_ID)
        for r in incoming:
            db.add(Row(book_id=book_id, id=uuid4().hex, link=links.get((r["sheet"], r["position"]), ""),
                       baseline=r["cells"], changes={}, versions={}, **r))
        report.update(initialized=True, imported=len(incoming))
    else:
        existing = db.scalars(select(Row).where(Row.book_id == book_id)).all()
        if upload_revision is not None:
            if book.revision != upload_revision:
                raise HTTPException(409, "排期已由其他跟客更新，请刷新核对最新值后重新选择文件")
            if adopt_uploaded_layout(db, book, existing, incoming, layout, content, filename, book.revision+1, report):
                book.last_digest = fingerprint
                if previous:
                    previous.details, previous.revision = [report], book.revision
                else:
                    audit(db, book, "import", actor, [report], fingerprint)
                db.flush()
                return report
        if upload_revision is not None:
            report["kept_layout"] = True
        if set(layout) != set(book.layout) or any(layout[s]["columns"] != book.layout[s]["columns"] for s in layout):
            raise HTTPException(422, "新模板与线上明细不能逐行唯一对应，无法安全替换表结构。请核对缺失、重复或新增的订单后重传。")
        known = defaultdict(list)
        groups = defaultdict(list)
        for row in existing:
            known[(row.sheet, row.identity)].append(row)
            if row.link:
                groups[row.link].append(row)
        counts = Counter((r["sheet"], r["identity"]) for r in incoming)
        blocked_links = {row.link for key, rows in known.items()
                         if counts[key] > 1 or len(rows) > 1 for row in rows if row.link}
        changes = defaultdict(list)
        for r in incoming:
            key = (r["sheet"], r["identity"])
            if not r["identity"]:
                issue("unkeyed", r)
                continue
            if not known[key]:
                issue("unmatched", r)
                continue
            if len(known[key]) != 1 or counts[key] != 1:
                issue("ambiguous", r)
                continue
            row = known[key][0]
            if row.link and row.link in blocked_links:
                issue("ambiguous", r)
                continue
            for col in layout[row.sheet]["columns"]:
                field = col["key"]
                value = excel.translated(r["cells"].get(field, excel.EMPTY), col["letter"], r["position"], row.position)
                if value is None or (value["t"] == "protected" and not same(value, row.baseline.get(field, excel.EMPTY))):
                    issue("conflicts", r, field)
                    continue
                baseline = row.baseline.get(field, excel.EMPTY)
                if same(value, baseline) and (upload_revision is None or same(cell(row, field), value)):
                    continue
                if upload_revision is None and field in excel.SHARED and row.link:
                    key_field = (row.link, field)
                else:
                    key_field = (row.id, field)
                changes[key_field].append((row, value, r))
        book.revision += 1
        book.last_digest = fingerprint
        for (identity, field), edits in changes.items():
            first, proposed, evidence = edits[0]
            peers = groups.get(identity) or [first]
            targets = [r for r in peers if field in {c["key"] for c in layout[r.sheet]["columns"]}
                       and (any(r.id == e[0].id for e in edits) or
                            (proposed["t"] != "f" and (same(r.baseline.get(field, excel.EMPTY), first.baseline.get(field, excel.EMPTY))
                                                       or same(cell(r, field), cell(first, field)))))]
            if (any(not same(value, proposed) for _, value, _ in edits) or
                any(upload_revision is None and target.changes.get(field) == "online" and not same(cell(target, field), proposed) for target in targets)):
                issue("conflicts", evidence, field)
                continue
            for target in targets:
                if not same(cell(target, field), proposed):
                    write_cell(target, field, proposed, book.revision, "import")
                    report["updated"] += 1
            for target, value, _ in edits:
                target.baseline = {**target.baseline, field:value}
    if previous:
        previous.details, previous.revision = [report], book.revision
    else:
        audit(db, book, "import", actor, [report], fingerprint)
    db.flush()
    return report


def patch(db, edits, actor, book_id=BOOK_ID):
    reserve(db, book_id)
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(409, "请先初始化排期")
    journal = []
    submitted = set()
    preserved = 0
    revision = book.revision + 1
    for edit in edits:
        row = db.get(Row, edit.row_id)
        if row is None or row.book_id != book_id or row.sheet != edit.sheet:
            raise HTTPException(404, "工作表中没有此行")
        field = edit.field
        if field not in {c["key"] for c in book.layout[row.sheet]["columns"]}:
            raise HTTPException(422, "当前工作表没有此列")
        if edit.base_version < book.layout[row.sheet].get("schema_revision", 0):
            raise HTTPException(409, {"code":"layout_changed", "message":"此表列结构已更改，请复制草稿、放弃本次编辑，然后在新表重新选择目标列"})
        original = cell(row, field)
        current_version = row.versions.get(field, 0)
        if edit.base_version != current_version or edit.base_value != original["v"]:
            raise HTTPException(409, {"code":"cell_conflict", "message":"单元格已被更新，请核对后再保存",
                "row_id":row.id, "field":field, "current":original["v"], "version":current_version})
        if original["t"] == "protected":
            raise HTTPException(422, "数组公式由原工作簿维护")
        new = excel.edited_value(field, edit.value, original)
        if same(original, new) or edit.value == original["v"]:
            continue
        shared = row.link and field in excel.SHARED
        address = (row.link if shared else row.id, field)
        if address in submitted:
            raise HTTPException(422, "同一批粘贴重复修改了同一个字段")
        submitted.add(address)
        peers = db.scalars(select(Row).where(Row.book_id == book_id, Row.link == row.link)).all() if shared else [row]
        if shared and new["t"] == "f":
            raise HTTPException(422, "该字段关联多张表且含公式，请在 Excel 核对公式；在线可修改普通关联数值")
        for peer in peers:
            previous = cell(peer, field)
            if peer.id != row.id and previous["v"] != original["v"]:
                preserved += 1
                continue
            if previous["t"] == "protected":
                raise HTTPException(422, "关联单元格包含数组公式")
            if field not in {c["key"] for c in book.layout[peer.sheet]["columns"]}:
                continue
            # Spreadsheet formulas are local to the physical sheet and column layout.
            if peer.id != row.id and (new["t"] == "f" or previous["t"] == "f"):
                continue
            journal.append({"row_id":peer.id, "sheet":peer.sheet, "field":field, "old":previous["v"], "new":new["v"]})
            write_cell(peer, field, new, revision, "online")
    if journal:
        book.revision = revision
        audit(db, book, "online", actor, journal)
    db.flush()
    return {"updated":len(journal), "preserved":preserved, "revision":book.revision}
