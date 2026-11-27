"""Explicit, bounded human adjustments. Preview never persists or publishes anything."""

from collections import defaultdict
from datetime import datetime
from fastapi import HTTPException
from app.models.injection_planning import tables as T
from app.schemas.injection_daily import Edit
from .assist_basis import (
    allocations,
    basis,
    dataset,
    protected,
    resource,
    risk,
    working_plan,
)
from .daily_facts import number, stamp
from .forecast import evaluate
from .ledger import command, digest, eq, insert, now
from .schedule import IDENTITY, occupied, select_job, task_rows, writable


def overlaps(forecast, start, end):
    return bool(
        forecast.get("setup_start")
        and forecast.get("end")
        and forecast["setup_start"] < end
        and start < forecast["end"]
    )


def preferential(facts, queues, movable, forecasts):
    """Only exchange slots of eligible peers in an explicitly confirmed part family."""
    for machine, queue in queues.items():
        families = defaultdict(list)
        for i, job in enumerate(queue):
            d = job["demand_id"]
            family = facts.fields(d).get("part_family")
            if d in movable and family:
                families[family].append(i)
        for indexes in families.values():

            def priority(job):
                d = job["demand_id"]
                f = forecasts.get(d, {})
                # Protect delivery priority before spray and confirmed colour preference.
                return (risk(f) != "late", f.get("due") or "9999-12-31")

            ordered = sorted((queue[i] for i in indexes), key=priority)
            peers = defaultdict(list)
            for pos, job in enumerate(ordered):
                peers[priority(job)].append(pos)
            for positions in peers.values():
                # Only compare explicitly classified orders. Missing spray facts retain their slot.
                known = [
                    i
                    for i in positions
                    if facts.fields(ordered[i]["demand_id"]).get("requires_spray")
                    is not None
                ]
                classified = sorted(
                    (ordered[i] for i in known),
                    key=lambda j: not facts.fields(j["demand_id"])["requires_spray"],
                )
                for i, j in zip(known, classified):
                    ordered[i] = j
                colors = defaultdict(list)
                for i in known:
                    job = ordered[i]
                    p = facts.versions[job["process_version"]]["fields"]
                    rank = number(p, "color_rank")
                    if rank is not None:
                        family_key = (
                            facts.fields(job["demand_id"])["requires_spray"],
                            p.get("material"),
                            p.get("process_mode"),
                        )
                        colors[family_key].append((i, rank))
                for values in colors.values():
                    ranked = [ordered[i] for i, _ in sorted(values, key=lambda v: v[1])]
                    for (i, _), job in zip(values, ranked):
                        ordered[i] = job
            for i, job in zip(indexes, ordered):
                queue[i] = job


def endpoint(facts, job, f):
    if not job:
        return None
    return dict(
        machine_id=job["machine_id"],
        machine=facts.code(job["machine_id"]),
        sequence=job["sequence"],
        mold_id=job["mold_id"],
        process_version=job["process_version"],
        locked=job["locked"],
        start=f.get("start"),
        end=f.get("end"),
        stock_in=f.get("stock_in"),
        slack=f.get("slack"),
        due=f.get("due"),
        setup_minutes=f.get("setup_minutes"),
        risk=risk(f),
    )


def calculate(db, scope, proposal, *, snapshot=None):
    scope.require("plan_write")
    facts, plan, jobs = snapshot[:3] if snapshot is not None else dataset(db, scope, proposal.plan_id)
    if plan["status"] not in ("empty", "draft", "published") or (
        plan["status"] == "draft" and plan["base_plan"] != facts.published
    ):
        raise HTTPException(409, "方案的正式基线已变更，请选择现行版本")
    as_of = stamp(proposal.as_of)
    chosen_plan = working_plan(facts, plan, as_of)
    start, end = stamp(proposal.start), stamp(proposal.end)
    for machine in proposal.machine_ids:
        resource(facts, machine, "machine")
    selected = set(proposal.movable_ids)
    allowed = set(proposal.machine_ids)
    original = {j["demand_id"]: j for j in jobs}
    before, prior_issues = snapshot[3:] if snapshot is not None else evaluate(facts, chosen_plan, jobs)
    queues = allocations([dict(j) for j in jobs])
    working = {j["demand_id"]: j for q in queues.values() for j in q}
    blocked = []

    def reject(d, why):
        blocked.append(
            dict(
                demand_id=d, code=facts.code(d) if d else None, rule="范围", reason=why
            )
        )

    for d in proposal.movable_ids:
        facts.demand(d)
        j = original.get(d)
        reason = protected(facts, j or {"demand_id": d, "locked": False})
        if reason:
            reject(d, reason + "，保留原机与作业")
        if j:
            frozen = (
                (facts.published_tasks.get(d) or {})
                .get("snapshot", {})
                .get("forecast", {})
            )
            if j["machine_id"] not in allowed or not overlaps(
                before.get(d, {}) if before.get(d, {}).get("start") else frozen,
                start,
                end,
            ):
                reject(d, "原任务不在指定机台和时间窗内，或缺少可核的时间依据")
        elif proposal.mode != "urgent":
            reject(d, "只有紧急插单可将待排需求加入已选队列")
        if proposal.mode == "priority" and (
            not facts.status(d)["material"] or not facts.fields(d).get("part_family")
        ):
            reject(d, "同款优先需已确认胶件组且已经齐料")
    if not blocked:
        if proposal.mode == "priority":
            preferential(facts, queues, selected, before)
        for move in proposal.moves:
            target = queues[move.machine_id]
            if (
                proposal.mode == "breakdown"
                and move.machine_id == proposal.failed_machine_id
            ):
                reject(move.demand_id, "故障影响分析不能将作业移入故障机台")
                continue
            old = working.get(move.demand_id)
            if (
                old
                and proposal.mode == "breakdown"
                and old["machine_id"] != proposal.failed_machine_id
            ):
                reject(move.demand_id, "只可移动本次故障机台上的候选作业")
                continue
            if move.before_id and not any(
                j["demand_id"] == move.before_id for j in target
            ):
                reject(move.demand_id, "插入参照不属于目标队列")
                continue
            if old:
                queues[old["machine_id"]].remove(old)
            edit = Edit(**move.model_dump(exclude={"before_id"}), sequence=1)
            job = select_job(facts, edit, old)
            where = next(
                (i for i, j in enumerate(target) if j["demand_id"] == move.before_id),
                len(target),
            )
            target.insert(where, job)
            working[move.demand_id] = job
    original_queues = allocations(jobs)
    for m, q in queues.items():
        prior = original_queues.get(m, [])
        if [j["demand_id"] for j in q] == [j["demand_id"] for j in prior]:
            for old, new in zip(prior, q):
                new["sequence"] = old["sequence"]
            continue
        # Preserve existing gaps whenever possible, including ordinals before an insertion.
        for i, j in enumerate(q):
            j["sequence"] = (
                prior[i]["sequence"]
                if i < len(prior)
                else (q[i - 1]["sequence"] + 1 if i else 1)
            )
    revised = [j for q in queues.values() for j in q]
    for j in revised:
        d = j["demand_id"]
        old = original.get(d)
        if old and protected(facts, old) and any(j[k] != old[k] for k in IDENTITY):
            reject(d, "调整会移动已有实绩、在机或锁定作业")
    after, issues = evaluate(facts, chosen_plan, revised)
    impacted = []
    for d in sorted(set(original) | set(working)):
        left = endpoint(facts, original.get(d), before.get(d, {}))
        right = endpoint(facts, working.get(d), after.get(d, {}))
        if left == right:
            continue
        if (
            d in original
            and protected(facts, original[d])
            and any(
                before.get(d, {}).get(k) != after.get(d, {}).get(k)
                for k in ("setup_start", "start", "end")
            )
        ):
            reject(d, "调整会改变有实绩、在机或锁定作业的计划时段")
        if (
            d in selected
            and right
            and right["start"]
            and not (start <= after[d]["setup_start"] < end and after[d]["end"] <= end)
        ):
            reject(d, "新作业时段超出人工指定时间窗")
        impacted.append(
            dict(
                demand_id=d,
                code=facts.code(d),
                selected=d in selected,
                outside=d not in selected,
                before=left,
                after=right,
            )
        )
    fault = []
    if proposal.mode == "breakdown":
        # This interruption is a what-if assumption. No execution event or calendar is written.
        assumed = (
            proposal.failed_machine_id,
            datetime.fromisoformat(start),
            datetime.fromisoformat(end),
        )
        projected, _ = evaluate(facts, chosen_plan, revised, assumed_outage=assumed)
        for j in original_queues.get(proposal.failed_machine_id, []):
            d = j["demand_id"]
            f = before.get(d, {})
            scenario = projected.get(d, {})
            moved = working[d]["machine_id"] != j["machine_id"]
            if (
                moved
                or not f.get("start")
                or overlaps(f, start, end)
                or f.get("end") != scenario.get("end")
            ):
                fault.append(
                    dict(
                        demand_id=d,
                        code=facts.code(d),
                        protected=protected(facts, j),
                        start=f.get("start"),
                        end=f.get("end"),
                        moved=moved,
                        expected_end=scenario.get("end"),
                        stock_in=scenario.get("stock_in"),
                        risk=risk(scenario),
                        outside=d not in selected,
                    )
                )
    b = basis(facts, plan, chosen_plan["remaining_as_of"])
    token = digest(
        [b, proposal.model_dump(mode="json"), impacted, blocked, issues, fault]
    )
    changed = {
        j["demand_id"]
        for j in revised
        if j["demand_id"] not in original
        or any(j[k] != original[j["demand_id"]][k] for k in IDENTITY)
    }
    output = dict(
        basis=b,
        token=token,
        differences=impacted,
        blockers=blocked + issues,
        baseline_issues=prior_issues,
        fault=fault,
        applicable=bool(changed) and not (blocked or issues),
        changed=len(changed),
    )
    return output, facts, chosen_plan, revised, changed


def preview(db, scope, body, offset=0, limit=40):
    result, facts, *_ = calculate(db, scope, body)
    # The signature and acceptance use every difference and every full-factory check.
    # Paging only changes the read projection, so subsequent pages can verify the same token.
    for key in ("blockers", "differences", "baseline_issues", "fault"):
        result[key + "_count"] = len(result[key])
        result[key] = result[key][offset : offset + limit]
    result.update(offset=offset, limit=limit)
    facts.consistent(db)
    return result


def apply_proposal(db, scope, body, verify=None):
    def apply(rev):
        result, facts, plan, jobs, changed = calculate(db, scope, body.proposal)
        if body.token != result["token"]:
            raise HTTPException(409, "输入、现场状态或工艺版本已变化，请重新预览")
        if not result["applicable"]:
            raise HTTPException(422, "方案尚有阻断或没有可接受的变更")
        if any(
            d["selected"]
            and d["after"]
            and d["after"]["end"]
            and d["after"]["end"] <= facts.at
            for d in result["differences"]
        ):
            raise HTTPException(409, "所选作业的预计区间已过去，请定位当前时刻重新核对")
        return save_verified_draft(db, scope, rev, facts, plan, jobs, changed, result,
                                   body.reason, body.proposal.model_dump(mode="json"))

    return command(db, scope, "plan_write", body, "assist/apply", apply, verify)


def save_verified_draft(db, scope, rev, facts, plan, jobs, changed, result, reason, origin):
    """Write a fully validated P3/P4 suggestion inside the caller's factory command transaction."""
    existing = plan["status"] == "draft"
    if existing:
        writable(db, scope, plan["id"], plan["version"])
        ident = plan["id"]
        version = plan["version"] + 1
    else:
        ident = insert(
            db,
            "plans",
            scope.factory,
            status="draft",
            base_plan=facts.published,
            base_revision=rev,
            version=1,
            anchor=plan["anchor"],
            actor=scope.user.id,
            created_at=now(),
            reason=reason,
        )
        version = 1
    table = T["tasks"]
    old_ids = (
        {t["demand_id"]: t["id"] for t in task_rows(db, scope.factory, ident)}
        if existing
        else {}
    )
    for j in jobs:
        d = j["demand_id"]
        active = occupied(facts, d)
        if existing and d not in changed and not active:
            continue
        snapshot = {"remaining_as_of": plan["remaining_as_of"]} if active else {}
        values = {k: j[k] for k in IDENTITY}
        if d in old_ids:
            db.execute(
                table.update()
                .where(eq(table, scope.factory, old_ids[d]))
                .values(**values, snapshot=snapshot)
            )
        else:
            insert(
                db,
                "tasks",
                scope.factory,
                plan_id=ident,
                snapshot=snapshot,
                **values,
            )
    if existing:
        t = T["plans"]
        db.execute(
            t.update()
            .where(eq(t, scope.factory, ident))
            .values(
                version=version,
                base_revision=rev,
                anchor=plan["anchor"],
                reason=reason,
            )
        )
    return dict(
        id=ident,
        version=version,
        status="draft",
        changed=len(changed),
        _audit=dict(
            basis=result["basis"],
            token=result["token"],
            proposal=origin,
            differences=result["differences"],
        ),
    )

