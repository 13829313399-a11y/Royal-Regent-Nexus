import sqlalchemy as sa
from fastapi import HTTPException

from app.models.injection_planning import tables as T

from .importing import intake_batch
from .ledger import command, eq, find, insert, now
from .workbook import KNOWN, ordinal
from .workbook_layout import ALIASES, V2, allowed_end, layout_for, plan_sheet


def bind(db, f, batch, profile_id, mapping, end_row):
    old = find(db, "profiles", f, batch["profile_id"]) if batch["profile_id"] else None
    changed = not old or old["mapping"] != mapping or batch["region_end"] != end_row
    t = T["rows"]
    if changed:
        p = T["previews"]
        if db.scalar(
            sa.select(p.c.id)
            .where(
                p.c.factory_id == f,
                p.c.batch_id == batch["id"],
                p.c.state == "committed",
            )
            .limit(1)
        ):
            raise HTTPException(409, "已有确认组，不能改换接管区域或字段语义")
        db.execute(
            t.update()
            .where(
                t.c.factory_id == f,
                t.c.batch_id == batch["id"],
                t.c.decision["resolution"].as_string().is_not(None),
            )
            .values(decision={}, version=t.c.version + 1)
        )
    b = T["batches"]
    db.execute(
        b.update()
        .where(eq(b, f, batch["id"]))
        .values(profile_id=profile_id, region_end=end_row, version=b.c.version + 1)
    )


def approve(db, scope, body, verify):
    def apply(_):
        f = scope.factory
        b = intake_batch(db, f, body.batch_id, lock=True)
        if b["state"] != "ready":
            raise HTTPException(409, "先完成原件解析")
        cov = b["coverage"]
        layout = layout_for(cov)
        if not allowed_end(cov, body.region_end):
            raise HTTPException(422, "本原件的业务边界不符")
        recognized = cov.get("mapping", {}) | cov.get("forecast_mapping", {})
        if any(
            not col.isascii()
            or not col.isalpha()
            or not col.isupper()
            or ordinal(col) > 52
            or col in layout.cost
            or (
                field not in ALIASES.values()
                and (layout is not V2 or field not in layout.columns)
            )
            or (layout is V2 and recognized.get(col) != field)
            for col, field in body.mapping.items()
        ):
            raise HTTPException(422, "字段或范围未批准")
        if any(
            body.mapping.get(k) != v
            for k, v in (
                (layout.columns[field], field)
                for field in ("mold", "order", "cumulative")
            )
        ):
            raise HTTPException(422, "当前结构缺少核定的工模、单号或累计锚点")
        if any(
            list(body.mapping.values()).count(field) > 1
            for field in ("mold", "order", "cumulative", "product", "shots", "sets")
        ):
            raise HTTPException(422, "关键字段存在重复映射")
        p = T["profiles"]
        last = (
            db.scalar(
                sa.select(sa.func.max(p.c.version)).where(
                    p.c.factory_id == f, p.c.signature == cov["signature"]
                )
            )
            or 0
        )
        ident = insert(
            db,
            "profiles",
            f,
            signature=cov["signature"],
            version=last + 1,
            mapping=body.mapping,
            state="approved",
            actor=scope.user.id,
            recorded_at=now(),
        )
        bind(db, f, b, ident, body.mapping, body.region_end)
        return {"id": ident, "version": last + 1, "batch_version": b["version"] + 1}

    return command(db, scope, "template_approve", body, body.batch_id, apply, verify)


def retire(db, scope, profile_id, body, verify):
    def apply(_):
        p = T["profiles"]
        profile = find(db, "profiles", scope.factory, profile_id, lock=True)
        if profile["state"] != "approved":
            raise HTTPException(409, "模板已停用")
        db.execute(
            p.update().where(eq(p, scope.factory, profile_id)).values(state="retired")
        )
        return {"id": profile_id, "state": "retired"}

    return command(db, scope, "template_approve", body, profile_id, apply, verify)


def templates(db, scope, batch_id):
    scope.require("import_preview")
    batch = intake_batch(db, scope.factory, batch_id)
    t = T["profiles"]
    return (
        db.execute(
            sa.select(t.c.id, t.c.version, t.c.mapping)
            .where(
                t.c.factory_id == scope.factory,
                t.c.signature == batch["coverage"].get("signature"),
                t.c.state == "approved",
            )
            .order_by(t.c.version.desc())
            .limit(50)
        )
        .mappings()
        .all()
    )


def use_template(db, scope, batch_id, body, verify):
    def apply(_):
        f = scope.factory
        batch = intake_batch(db, f, batch_id, lock=True)
        if batch["version"] != body.batch_version or batch["state"] != "ready":
            raise HTTPException(409, "批次已变化")
        profile = find(db, "profiles", f, body.profile_id)
        if (
            profile["state"] != "approved"
            or profile["signature"] != batch["coverage"].get("signature")
            or not allowed_end(batch["coverage"], body.region_end)
        ):
            raise HTTPException(422, "模板、结构或接管区域不符")
        bind(db, f, batch, profile["id"], profile["mapping"], body.region_end)
        return {
            "id": batch_id,
            "profile_id": profile["id"],
            "batch_version": batch["version"] + 1,
        }

    return command(db, scope, "import_preview", body, batch_id, apply, verify)


def decide(db, scope, batch_id, body, verify):
    priced = any(d.price is not None for d in body.decisions)

    def apply(_):
        f = scope.factory
        b = intake_batch(db, f, batch_id, lock=True)
        if b["state"] != "ready" or b["version"] != body.batch_version:
            raise HTTPException(409, "核对批次已变化")
        ids = [d.row_id for d in body.decisions]
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "重复行")
        t = T["rows"]
        audit = []
        for d in body.decisions:
            row = find(db, "rows", f, d.row_id, lock=True)
            if row["batch_id"] != batch_id:
                raise HTTPException(404, "批次内无此行")
            if row["decision"].get("committed_preview"):
                raise HTTPException(409, "该来源行已有接管回执，原决策已锁定")
            if row["version"] != d.expected_version:
                raise HTTPException(409, "行决策已更新")
            if row["decision"].get("price") and not scope.allows("cost_read"):
                raise HTTPException(403, "该行包含独立授权的工程价格")
            if d.resolution == "verified":
                if (
                    not b["region_end"]
                    or row["sheet"] != plan_sheet(b["coverage"])
                    or row["row_no"] > b["region_end"]
                    or row["category"] != "detail"
                    or b["mode"] == "history"
                ):
                    raise HTTPException(422, "该行仅可作为原件参考")
                assigned = bool(
                    d.machine_id or d.mold_id or d.observed_state == "in_machine"
                )
                if (
                    not d.allocations
                    or not d.coverage_evidence
                    or (
                        (b["mode"] == "initial" or assigned)
                        and not all((d.machine_id, d.mold_id, d.process_version))
                    )
                ):
                    raise HTTPException(
                        422, "请核实机台、实体模、工程版本、分摊与现场依据"
                    )
                keys = [(a.demand_id, a.measure) for a in d.allocations]
                if len(set(keys)) != len(keys):
                    raise HTTPException(422, "行内计量对象重复")
                if b["mode"] != "incremental" and any(
                    a.demand_update for a in d.allocations
                ):
                    raise HTTPException(422, "只有增量模式可以修订订单")
                if d.price:
                    from .workbook import numeric

                    if b["coverage"].get("sha256") != KNOWN:
                        raise HTTPException(422, "此文件的价格来源尚未单独核准")
                    if not d.process_version:
                        raise HTTPException(422, "计价需要明确工程版本")
                    if numeric(row["cells"].get("W")) != d.price.amount:
                        raise HTTPException(422, "工程单价与该源格不符")
                for ident, kind in [
                    (d.machine_id, "machine"),
                    (d.mold_id, "mold_instance"),
                    *((a.demand_id, "demand") for a in d.allocations),
                ]:
                    if not ident:
                        continue
                    if find(db, "masters", f, ident)["kind"] != kind:
                        raise HTTPException(422, "主档类型不符")
                if d.mold_id:
                    find(db, "physical_molds", f, d.mold_id)
                if d.process_version:
                    v = find(db, "versions", f, d.process_version)
                    if find(db, "masters", f, v["master_id"])["kind"] != "process":
                        raise HTTPException(422, "工艺引用无效")
            decision = d.model_dump(mode="json") | {"actor": scope.user.id, "at": now()}
            audit.append(
                {
                    "row_id": d.row_id,
                    "from_version": row["version"],
                    "before": row["decision"],
                    "after": decision,
                }
            )
            db.execute(
                t.update()
                .where(eq(t, f, d.row_id))
                .values(decision=decision, version=t.c.version + 1)
            )
        t = T["batches"]
        db.execute(
            t.update()
            .where(eq(t, f, batch_id))
            .values(version=t.c.version + 1, updated_at=now())
        )
        return {
            "id": batch_id,
            "reviewed": len(ids),
            "batch_version": b["version"] + 1,
            "_audit": audit,
        }

    return command(
        db,
        scope,
        "import_preview",
        body,
        batch_id,
        apply,
        verify,
        ("cost_read",) if priced else (),
    )
