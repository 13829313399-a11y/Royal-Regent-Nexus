"""Manual, versioned queues. Factory serialization is shared with P1 takeover and execution."""

from fastapi import HTTPException
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from .daily_facts import Facts, ACTIVE_STATES, stamp
from .ledger import command, eq, find, insert, now, revision

IDENTITY = (
    "demand_id",
    "candidate_id",
    "machine_id",
    "mold_id",
    "process_version",
    "sequence",
    "locked",
)


def task_rows(db, factory, plan):
    t = T["tasks"]
    return [
        dict(r)
        for r in db.execute(
            sa.select(t)
            .where(t.c.factory_id == factory, t.c.plan_id == plan)
            .order_by(t.c.machine_id, t.c.sequence, t.c.id)
        ).mappings()
    ]


def require_planner(scope):
    if not any(scope.allows(a) for a in ("plan_write", "plan_publish")):
        raise HTTPException(403, "缺少本厂排程或发布授权")
    if not scope.enabled:
        raise HTTPException(503, "本厂尚未启用")


def plan_list(db, scope):
    require_planner(scope)
    t = T["plans"]
    rows = db.execute(
        sa.select(t)
        .where(t.c.factory_id == scope.factory)
        .order_by(t.c.created_at.desc())
        .limit(100)
    ).mappings()
    return {"revision": revision(db, scope.factory), "data": list(rows)}


def writable(db, scope, ident, expected):
    plan = find(db, "plans", scope.factory, ident, lock=True)
    if plan["status"] != "draft" or plan["version"] != expected:
        raise HTTPException(409, "草稿状态或版本已更新")
    return plan


def make_draft(db, scope, body, verify=None):
    def apply(rev):
        facts = Facts(db, scope)
        source = body.from_version or facts.published
        if source and find(db, "plans", scope.factory, source)["status"] not in (
            "published",
            "superseded",
        ):
            raise HTTPException(422, "仅可从正式版本另建草稿")
        ident = insert(
            db,
            "plans",
            scope.factory,
            status="draft",
            base_plan=facts.published,
            base_revision=rev,
            version=1,
            anchor=stamp(body.anchor),
            actor=scope.user.id,
            created_at=now(),
            reason=body.reason,
        )
        if source and source != facts.published:
            historical = {
                j["demand_id"]: j for j in task_rows(db, scope.factory, source)
            }
            for demand, live in facts.published_tasks.items():
                if live["locked"] or occupied(facts, demand):
                    restore = historical.get(demand)
                    if not restore or any(live[k] != restore[k] for k in IDENTITY):
                        raise HTTPException(
                            409, "历史版本与当前锁定或在机任务冲突，须从现行版本调整"
                        )
        if source:
            for old in task_rows(db, scope.factory, source):
                if facts.status(old["demand_id"])["state"] == "finished":
                    continue
                insert(
                    db,
                    "tasks",
                    scope.factory,
                    plan_id=ident,
                    snapshot=old["snapshot"],
                    **{k: old[k] for k in IDENTITY},
                )
        return {"id": ident, "version": 1}

    return command(db, scope, "plan_write", body, "draft", apply, verify)


def occupied(facts, demand):
    state = facts.status(demand)
    if state["state"] in ACTIVE_STATES:
        return state["machine_id"], state["mold_id"]
    if state["state"] == "queued":
        for candidate in facts.candidates.get(demand, []):
            if candidate["observed_state"] == "in_machine":
                return candidate["machine_id"], candidate["mold_id"]
    return None


def select_job(facts, edit, old):
    fields = facts.demand(edit.demand_id)
    candidates = facts.candidates.get(edit.demand_id, [])
    ident = edit.candidate_id or (old or {}).get("candidate_id")
    if not ident and len(candidates) == 1:
        ident = candidates[0]["id"]
    candidate = next((c for c in candidates if c["id"] == ident), {})
    if ident and not candidate:
        raise HTTPException(404, "本厂需求无此接管候选")
    if not ident and len(candidates) > 1:
        raise HTTPException(422, "请选择已核实的来源候选")

    def choice(key):
        return getattr(edit, key) or (old or {}).get(key) or candidate.get(key)

    machine, mold, process = (
        choice("machine_id"),
        choice("mold_id"),
        choice("process_version"),
    )
    process = process or fields.get("references", {}).get("process")
    if not all((machine, mold, process)):
        raise HTTPException(422, "请核对需求的实体模、工程版本和机台")
    if (
        facts.masters.get(machine, {}).get("kind") != "machine"
        or facts.masters.get(mold, {}).get("kind") != "mold_instance"
        or facts.masters.get(facts.versions.get(process, {}).get("master_id"), {}).get(
            "kind"
        )
        != "process"
    ):
        raise HTTPException(404, "本厂排产资源不存在")
    return dict(
        demand_id=edit.demand_id,
        candidate_id=ident,
        machine_id=machine,
        mold_id=mold,
        process_version=process,
        sequence=edit.sequence,
        locked=edit.locked,
    )


def changes(db, scope, ident, body, verify=None):
    def apply(rev):
        plan = writable(db, scope, ident, body.expected_version)
        facts = Facts(db, scope)
        if plan["base_plan"] != facts.published:
            raise HTTPException(409, "正式版本已替换，请从最新版本重新建立草稿")
        current = {r["demand_id"]: r for r in task_rows(db, scope.factory, ident)}
        if body.discard and body.edits:
            raise HTTPException(422, "撤销草稿不能同时编辑任务")
        if len({e.demand_id for e in body.edits}) != len(body.edits):
            raise HTTPException(422, "同一批编辑不能重复包含需求")
        table = T["tasks"]
        for edit in body.edits:
            old = current.get(edit.demand_id)
            new = None if edit.remove else select_job(facts, edit, old)
            active = occupied(facts, edit.demand_id)
            actual_version = (facts.published_tasks.get(edit.demand_id) or {}).get(
                "process_version"
            )
            if active and (
                not new
                or active != (new["machine_id"], new["mold_id"])
                or new["sequence"] != 1
                or (actual_version and new["process_version"] != actual_version)
            ):
                raise HTTPException(409, "实际占用的任务须保留原机、实体模及首位")
            if (
                old
                and old["locked"]
                and (
                    not new or any(old[k] != new[k] for k in IDENTITY if k != "locked")
                )
            ):
                raise HTTPException(409, "请先单独解锁并说明原因")
            if old and edit.remove:
                db.execute(table.delete().where(eq(table, scope.factory, old["id"])))
            elif new and old:
                db.execute(
                    table.update()
                    .where(eq(table, scope.factory, old["id"]))
                    .values(
                        **new,
                        snapshot={
                            k: v
                            for k, v in (old.get("snapshot") or {}).items()
                            if k == "remaining_as_of"
                        },
                    )
                )
            elif new:
                insert(db, "tasks", scope.factory, plan_id=ident, snapshot={}, **new)
            else:
                raise HTTPException(404, "草稿中无此任务")
        t = T["plans"]
        db.execute(
            t.update()
            .where(eq(t, scope.factory, ident))
            .values(
                version=plan["version"] + 1,
                base_revision=rev,
                status="discarded" if body.discard else "draft",
                reason=body.reason,
            )
        )
        return {"id": ident, "version": plan["version"] + 1}

    return command(db, scope, "plan_write", body, ident, apply, verify)


def differences(facts, jobs, forecasts):
    prior = facts.published_tasks
    current = {j["demand_id"]: j for j in jobs}
    result = []
    for demand in sorted(set(prior) | set(current)):
        old, new = prior.get(demand), current.get(demand)

        def view(job, forecast):
            return (
                {
                    "machine": facts.code(job["machine_id"]),
                    "sequence": job["sequence"],
                    "locked": job["locked"],
                    "start": forecast.get("start"),
                    "end": forecast.get("end"),
                }
                if job
                else None
            )

        before = view(old, old["snapshot"].get("forecast", {}) if old else {})
        after = view(new, forecasts.get(demand, {}))
        if before != after:
            result.append(
                {
                    "demand": facts.code(demand),
                    "demand_id": demand,
                    "before": before,
                    "after": after,
                }
            )
    return result


def inspect(db, scope, ident):
    require_planner(scope)
    facts = Facts(db, scope)
    plan = find(db, "plans", scope.factory, ident)
    jobs = task_rows(db, scope.factory, ident)
    if plan["status"] == "draft":
        from .forecast import evaluate

        forecasts, issues = evaluate(facts, plan, jobs)
    else:
        forecasts = {
            j["demand_id"]: j["snapshot"]["forecast"]
            for j in jobs
            if "forecast" in j["snapshot"]
        }
        issues = []
    facts.consistent(db)
    return {
        "plan": dict(plan),
        "revision": facts.revision,
        "stale": plan["status"] == "draft" and plan["base_revision"] != facts.revision,
        "tasks": [
            {k: j[k] for k in (*IDENTITY, "id")}
            | {
                "code": j["snapshot"]
                .get("codes", {})
                .get("demand", facts.code(j["demand_id"])),
                "machine": j["snapshot"]
                .get("codes", {})
                .get("machine", facts.code(j["machine_id"])),
                "mold": j["snapshot"]
                .get("codes", {})
                .get("mold", facts.code(j["mold_id"])),
                "forecast": forecasts.get(j["demand_id"], {}),
            }
            for j in jobs
        ],
        "issues": issues,
        "diff": differences(facts, jobs, forecasts)
        if plan["status"] == "draft"
        else [],
    }


def publish(db, scope, ident, body, verify=None):
    def apply(rev):
        from .forecast import evaluate

        plan = writable(db, scope, ident, body.expected_version)
        facts = Facts(db, scope)
        if (
            facts.published != plan["base_plan"]
            or plan["base_revision"] != facts.revision
        ):
            raise HTTPException(409, "草稿依据已变化，请重验差异并保存")
        jobs = task_rows(db, scope.factory, ident)
        if not jobs:
            raise HTTPException(422, "空草稿不可发布")
        predictions, issues = evaluate(facts, plan, jobs)
        if issues:
            raise HTTPException(
                422,
                "发布阻断 · "
                + "；".join(i["rule"] + " " + i["reason"] for i in issues[:6]),
            )
        t = T["tasks"]
        for j in jobs:
            d = j["demand_id"]
            state = facts.status(d)
            basis = {
                "forecast": predictions[d],
                "machine_version": facts.current[j["machine_id"]]["id"],
                "demand_version": facts.current[d]["id"],
                "mold_version": facts.current[j["mold_id"]]["id"],
                "process_version": j["process_version"],
                "settings_version": facts.settings["id"],
                "codes": {
                    "demand": facts.code(d),
                    "machine": facts.code(j["machine_id"]),
                    "mold": facts.code(j["mold_id"]),
                },
                "material": state["material"],
                "sample": state["sample"],
                "assembly": state["assembly"],
                "as_of": facts.at,
                "completed": facts.row(d, task=j)["completed"],
                "base_revision": facts.revision,
            }
            db.execute(
                t.update().where(eq(t, scope.factory, j["id"])).values(snapshot=basis)
            )
        plans = T["plans"]
        if facts.published:
            db.execute(
                plans.update()
                .where(eq(plans, scope.factory, facts.published))
                .values(status="superseded")
            )
            db.execute(
                T["published"]
                .update()
                .where(eq(T["published"], scope.factory, "current"))
                .values(plan_id=ident)
            )
        else:
            insert(db, "published", scope.factory, id="current", plan_id=ident)
        db.execute(
            plans.update()
            .where(eq(plans, scope.factory, ident))
            .values(
                status="published",
                published_at=now(),
                publisher=scope.user.id,
                reason=body.reason,
                version=plan["version"] + 1,
            )
        )
        return {
            "id": ident,
            "status": "published",
            "version": plan["version"] + 1,
            "count": len(jobs),
        }

    return command(db, scope, "plan_publish", body, ident, apply, verify)
