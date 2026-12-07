import os
import tempfile
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import sqlalchemy as sa
from fastapi import HTTPException

from app.core.config import settings
from app.models.injection_planning import tables as T

from .ledger import epoch, eq, find, insert, now
from .workbook import KNOWN, MAX_FILE, file_digest
from .workbook_layout import V1, layout_for, plan_sheet, reviewed_source, source_matches_factory

# Each anchor points to the original Huaxing evidence. An empty anchor denotes
# a row-level decision, with no single source cell or proposed value.
ISSUE_RULES = {
    "zero_cache_no_shifts": ("阻断确认", "cumulative", "opening"),
    "missing_total_with_shifts": ("阻断确认", "cumulative", "opening"),
    "multiple_positive_shifts": ("提醒", "cumulative", "opening"),
    "unresolved_shift": ("阻断确认", "", "shift"),
    "formula_error": ("原件参考", "", "formula"),
    "missing_quantity": ("阻断自动排产", "sets", "sets"),
    "identifier_precision": ("阻断确认", "order", "order"),
    "process_or_release_review": ("阻断自动排产", "", "release"),
    "identity_review": ("阻断确认", "order", "demand"),
    "cutoff_review": ("阻断确认", "cumulative", "opening"),
    "missing_total_no_shifts": ("阻断确认", "cumulative", "opening"),
    "cumulative_mismatch": ("阻断确认", "cumulative", "opening"),
    "negative_shift": ("阻断确认", "", "shift"),
    "machine_reference_conflict": ("阻断自动排产", "minimum_a", "machine"),
    "external_engineering_reference": ("提醒", "minimum_a", "process"),
    "setup_stale_reference": ("原件参考", "setup", "changeover"),
    "waiting_region_review": ("阻断确认", "", "region"),
    "unclassified": ("阻断确认", "", "row"),
}


def root(factory):
    from .catalog import FACTORIES

    if factory not in FACTORIES:
        raise ValueError("无效厂区")
    path = settings.injection_planning_private_dir.resolve() / factory
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def original(factory, digest):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("无效原件引用")
    return root(factory) / (digest + ".xlsx")


def require_source_factory(factory, digest):
    if not source_matches_factory(factory, digest):
        raise HTTPException(422, "该原件已核实属于华兴，请选择本厂原件")


def intake_batch(db, factory, ident, *, lock=False):
    batches, sources = T["batches"], T["sources"]
    query = (
        sa.select(batches, sources.c.digest.label("source_digest"))
        .join(sources, eq(sources, factory, batches.c.source_id))
        .where(eq(batches, factory, ident))
    )
    batch = db.execute(query.with_for_update(of=batches) if lock else query).mappings().first()
    if batch is None:
        raise HTTPException(404, "本厂记录不存在")
    require_source_factory(factory, batch["source_digest"])
    require_source_factory(factory, (batch["coverage"] or {}).get("sha256"))
    return batch


async def upload(request, db, scope, mode, verify):
    scope.require("import_preview")
    if request.headers.get("content-type", "").split(";")[0] not in (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
    ):
        raise HTTPException(415, "请选择 XLSX 原件")
    directory = root(scope.factory)
    sha = sha256()
    size = 0
    header = bytearray()
    with tempfile.NamedTemporaryFile(
        dir=directory, delete=False, prefix="incoming-"
    ) as stream:
        tmp = Path(stream.name)
        try:
            async for chunk in request.stream():
                if len(header) < 4:
                    header.extend(chunk[: 4 - len(header)])
                size += len(chunk)
                if size > MAX_FILE:
                    raise HTTPException(413, "原件超过 64 MiB")
                sha.update(chunk)
                stream.write(chunk)
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    installed = None
    try:
        zipped = header == b"PK\x03\x04"
        if not size or not zipped:
            raise HTTPException(422, "文件缺少 XLSX 压缩包头")
        f = scope.factory
        hexdigest = sha.hexdigest()
        require_source_factory(f, hexdigest)
        table = T["factories"]
        db.execute(
            table.update().where(table.c.id == f).values(revision=table.c.revision)
        )
        scope = verify(scope)
        scope.require("import_preview")
        s, b = T["sources"], T["batches"]
        existing = (
            db.execute(sa.select(s).where(s.c.factory_id == f, s.c.digest == hexdigest))
            .mappings()
            .first()
        )
        source = (
            existing["id"]
            if existing
            else insert(db, "sources", f, digest=hexdigest, size=size)
        )
        previous = (
            db.execute(
                sa.select(b).where(
                    b.c.factory_id == f,
                    b.c.source_id == source,
                    b.c.owner == scope.user.id,
                    b.c.epoch == epoch(scope),
                    b.c.mode == mode,
                    b.c.state.not_in(("cancelled",)),
                )
            )
            .mappings()
            .first()
        )
        count = db.scalar(
            sa.select(sa.func.count())
            .select_from(b)
            .where(b.c.factory_id == f, b.c.state.in_(("queued", "parsing")))
        )
        if not previous and count >= 6:
            raise HTTPException(503, "解析队列繁忙，请稍后重试")
        dest = original(f, hexdigest)
        if not dest.exists():
            os.replace(tmp, dest)
            installed = dest
        elif dest.stat().st_size != size or file_digest(dest) != hexdigest:
            raise HTTPException(409, "私有原件校验失败")
        if previous:
            db.commit()
            return {"id": previous["id"], "state": previous["state"], "duplicate": True}
        ident = insert(
            db,
            "batches",
            f,
            owner=scope.user.id,
            epoch=epoch(scope),
            mode=mode,
            state="queued",
            source_id=source,
            version=1,
            lease="",
            updated_at=now(),
            coverage={},
            failure="",
        )
        db.commit()
        return {"id": ident, "state": "queued", "duplicate": False}
    except BaseException:
        db.rollback()
        if installed:
            db.execute(
                table.update().where(table.c.id == f).values(revision=table.c.revision)
            )
            if (
                db.scalar(
                    sa.select(s.c.id).where(
                        s.c.factory_id == f, s.c.digest == hexdigest
                    )
                )
                is None
            ):
                installed.unlink(missing_ok=True)
            db.rollback()
        raise
    finally:
        tmp.unlink(missing_ok=True)


def review_scope(scope, *, template=False):
    if scope.allows("import_preview"):
        scope.require("import_preview")
    elif template and scope.allows("template_approve"):
        scope.require("template_approve")
    elif template and scope.allows("source_download") and scope.allows("cost_read"):
        scope.require("source_download", "cost_read")
    else:
        scope.require("import_confirm")


def visible_coverage(coverage, scope):
    # Aggregate structure is safe; raw format strings or unknown column labels can contain prices.
    keys = (
        "sha256",
        "sheet_count",
        "expanded_bytes",
        "external_links",
        "date1904",
        "signature",
        "paired_dates",
        "date_gaps",
        "region_end",
        "counts",
        "categories",
        "layout",
        "regions",
        "forecast_mapping",
        "mapping",
    )
    result = {k: coverage[k] for k in keys if k in coverage}
    result["sheets"] = {
        s: {k: v for k, v in meta.items() if k not in ("merges", "hidden_columns")}
        for s, meta in coverage.get("sheets", {}).items()
    }
    return result


def approved_profile(db, factory, batch):
    if not batch["profile_id"]:
        return None
    profile = find(db, "profiles", factory, batch["profile_id"])
    if profile["state"] == "approved" and profile["signature"] == batch["coverage"].get(
        "signature"
    ):
        return profile
    return None


def batch_info(db, scope, ident):
    review_scope(scope, template=True)
    b = intake_batch(db, scope.factory, ident)
    if not any(
        scope.allows(a)
        for a in ("import_preview", "import_confirm", "template_approve")
    ):
        return {k: b[k] for k in ("id", "mode", "state", "version", "updated_at")} | {
            "coverage": {}
        }
    profile = approved_profile(db, scope.factory, b)
    return {
        k: b[k]
        for k in (
            "id",
            "mode",
            "state",
            "version",
            "failure",
            "updated_at",
            "region_end",
            "profile_id",
        )
    } | {
        "coverage": visible_coverage(b["coverage"], scope),
        "approved_mapping": profile["mapping"] if profile else None,
        "profile_version": profile["version"] if profile else None,
    }


def projected(
    row,
    scope,
    public_cols,
    verified_shifts,
    mapping,
    formats,
    known_history=False,
    source_id=None,
    layout=V1,
    sheet="计划表",
):
    cells = row["cells"]
    cost = scope.allows("cost_read")
    anchors = (
        [layout.columns[k] for k in ("order", "cumulative")]
        if layout and row["sheet"] == sheet
        else []
    )
    allowed = set()
    if not cost:
        # Only known nonsensitive planning evidence is visible. Reference sheets
        # can contain interleaved or displaced prices and stay wholly restricted.
        allowed = (
            public_cols
            if row["sheet"] == sheet
            else {"G", "H", "I", "J"}
            if known_history and row["sheet"].startswith("已啤记录")
            else set()
        )
        cells = {
            k: {
                a: v
                for a, v in cell.items()
                if a in ("t", "v", "style", "formula_type")
            }
            for k, cell in cells.items()
            if k in allowed
        }
    mapped = {}
    if row["sheet"] == sheet and row["category"] in ("detail", "waiting"):
        for col, field in mapping.items():
            if col not in cells:
                continue
            cell = cells[col]
            raw = cell.get("v")
            normalized = raw.strip() if isinstance(raw, str) else raw
            fmt = formats.get(cell.get("style"))
            if (
                field in ("order", "product", "mold")
                and cell["t"] == "n"
                and isinstance(fmt, str)
                and fmt.strip("0") == ""
                and normalized
                and normalized.isdigit()
            ):
                normalized = normalized.zfill(min(len(fmt), 80))
            mapped[col] = {
                "field": field,
                "source": col + str(row["row_no"]),
                "value": normalized,
            }
    decision = row["decision"]
    if not cost and decision.get("price"):
        decision = {"resolution": decision.get("resolution"), "restricted": True}
    negative = {
        s["column"]: s["value"]
        for s in row["shifts"]
        if "negative_shift" in row["issues"]
        and verified_shifts
        and s["value"] is not None
        and Decimal(s["value"]) < 0
        and (cost or s["date"] and s["shift"] in ("白班", "夜班"))
    }
    return {
        k: row[k] for k in ("id", "sheet", "row_no", "category", "issues", "version")
    } | {
        "decision": decision,
        "evidence_columns": anchors,
        "visible_evidence_columns": [col for col in anchors if cost or col in allowed],
        "issue_details": [
            {
                "code": code,
                "severity": severity,
                "factory_id": scope.factory,
                "source_id": source_id,
                "sheet": row["sheet"],
                "row": row["row_no"],
                "cell": col + str(row["row_no"]) if col else None,
                "raw": negative.get(col)
                if code == "negative_shift"
                else cells.get(col, {}).get("v"),
                "candidate": mapped.get(col, {}).get("value"),
                "target_field": field,
                "reason": decision.get("reason"),
                "resolution": decision.get("resolution"),
                "reviewer": decision.get("actor"),
                "reviewed_at": decision.get("at"),
            }
            for code in row["issues"]
            for severity, role, field in [ISSUE_RULES.get(code, ("提醒", "", "row"))]
            for col in (
                list(negative)
                if code == "negative_shift" and negative
                else [layout.columns.get(role, "") if layout else ""]
            )
        ],
        "machine": row["machine"] if "B" in public_cols else "",
        "cells": cells,
        "mapped": mapped,
        "shifts": [
            {
                "column": s["column"],
                "date": s["date"],
                "shift": s["shift"],
                "value": s["value"]
                if cost or (s["date"] and s["shift"] in ("白班", "夜班"))
                else None,
            }
            for s in row["shifts"]
        ]
        if verified_shifts
        else [],
    }


def rows_page(
    db,
    scope,
    ident,
    category,
    issue,
    offset,
    limit,
    q="",
    resolution="",
    *,
    row_id=None,
):
    scope.require("import_preview")
    batch = intake_batch(db, scope.factory, ident)
    coverage = batch["coverage"]
    layout, sheet = layout_for(coverage), plan_sheet(coverage)
    known = reviewed_source(coverage)
    history = coverage.get("sha256") == KNOWN and batch["mode"] == "history"
    profile = approved_profile(db, scope.factory, batch)
    public_cols = (
        layout.safe if known else set(profile["mapping"]) if profile else set()
    )
    t = T["rows"]
    query = sa.select(t).where(t.c.factory_id == scope.factory, t.c.batch_id == ident)
    if row_id is not None:
        query = query.where(t.c.id == row_id)
    if category:
        query = query.where(t.c.category == category)
    result = t.c.decision["resolution"].as_string()
    if resolution in ("verified", "ignore"):
        query = query.where(result == resolution)
    elif resolution in ("pending", "blocking"):
        query = query.where(
            result.is_(None), t.c.category.in_(("detail", "inspect", "waiting"))
        )
        if resolution == "blocking":
            query = query.where(
                sa.or_(
                    *(
                        sa.cast(t.c.issues, sa.Text).contains('"' + key + '"')
                        for key, (severity, _, _) in ISSUE_RULES.items()
                        if severity == "阻断确认"
                    )
                )
            )
    if q:
        clauses = []
        if q.isdecimal() and len(q) < 8:
            clauses.append(t.c.row_no == int(q))
        for key in (
            (layout.columns[k] for k in ("mold", "name", "order", "product"))
            if layout
            else ()
        ):
            if key in public_cols:
                visible = t.c.sheet == sheet
                if history:
                    visible = visible | t.c.sheet.startswith("已啤记录")
                clauses.append(
                    visible
                    & t.c.cells[key]["v"].as_string().contains(q, autoescape=True)
                )
        query = query.where(sa.or_(*clauses) if clauses else sa.false())
    if issue:
        if issue not in ISSUE_RULES:
            raise HTTPException(422, "未知异常类别")
        query = query.where(sa.cast(t.c.issues, sa.Text).contains('"' + issue + '"'))
    mapping = profile["mapping"] if profile else batch["coverage"].get("mapping", {})
    page = [
        projected(
            r,
            scope,
            public_cols,
            known or bool(profile),
            mapping,
            batch["coverage"].get("formats", {}),
            history,
            source_id=batch["source_id"],
            layout=layout,
            sheet=sheet,
        )
        for r in db.execute(
            query.order_by(t.c.sheet, t.c.row_no).offset(offset).limit(limit)
        ).mappings()
    ]
    masters = T["masters"]
    versions = T["versions"]
    refs_by_row = {}
    for row in page:
        decision = row["decision"]
        refs_by_row[row["id"]] = {
            ref
            for ref in (
                decision.get("machine_id"),
                decision.get("mold_id"),
                decision.get("process_version"),
                *(a["demand_id"] for a in decision.get("allocations", ())),
            )
            if ref
        }
    refs = {ref for ids in refs_by_row.values() for ref in ids}
    if refs:
        # Only project the identifiers already visible on this page. Limit both
        # branches to the same factory and to the non-price archive types.
        codes = dict(
            db.execute(
                sa.select(masters.c.id, masters.c.code).where(
                    masters.c.factory_id == scope.factory,
                    masters.c.id.in_(refs),
                    masters.c.kind.in_(("machine", "mold_instance", "demand")),
                )
            )
            .tuples()
            .all()
        )
        codes.update(
            db.execute(
                sa.select(versions.c.id, versions.c.fields["archive_code"].as_string())
                .join_from(
                    versions,
                    masters,
                    (masters.c.factory_id == versions.c.factory_id)
                    & (masters.c.id == versions.c.master_id),
                )
                .where(
                    versions.c.factory_id == scope.factory,
                    versions.c.id.in_(refs),
                    masters.c.kind == "process",
                )
            )
            .tuples()
            .all()
        )
        for row in page:
            row["reference_codes"] = {
                key: codes[key] for key in refs_by_row[row["id"]] if codes.get(key)
            }
    return page


def transition(db, scope, batch_id, version, state, verify):
    scope.require("import_preview")
    b = T["batches"]
    ft = T["factories"]
    db.execute(
        ft.update().where(ft.c.id == scope.factory).values(revision=ft.c.revision)
    )
    verify(scope).require("import_preview")
    # A legacy mismatched source can be cancelled, but must not be requeued.
    item = (
        intake_batch(db, scope.factory, batch_id, lock=True)
        if state == "queued" else find(db, "batches", scope.factory, batch_id, lock=True)
    )
    allowed = (
        ("failed", "cancelled") if state == "queued" else ("queued", "parsing", "ready")
    )
    if item["version"] != version or item["state"] not in allowed:
        raise HTTPException(409, "批次状态或版本已变化")
    p = T["previews"]
    if db.scalar(
        sa.select(p.c.id)
        .where(
            p.c.factory_id == scope.factory,
            p.c.batch_id == batch_id,
            p.c.state == "committed",
        )
        .limit(1)
    ):
        raise HTTPException(409, "批次已有入账组，不能取消或覆盖已核对的原件证据")
    db.execute(
        b.update()
        .where(eq(b, scope.factory, batch_id))
        .values(
            state=state, version=version + 1, lease="", updated_at=now(), failure=""
        )
    )
    from .ledger import revision

    insert(
        db,
        "audit",
        scope.factory,
        actor=scope.user.id,
        action="cancel_import" if state == "cancelled" else "retry_import",
        subject=batch_id,
        reason="操作者取消批次" if state == "cancelled" else "操作者恢复解析",
        recorded_at=now(),
        revision=revision(db, scope.factory),
    )
    db.commit()
    return {"id": batch_id, "state": state, "version": version + 1}
