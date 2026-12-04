"""Explain an actual queue placement using the same global evaluation as publish."""

from collections import defaultdict
from .assist_basis import dataset, protected, resource, working_plan
from .compatibility import FAIL, UNKNOWN, resource_checks
from .daily_facts import number, stamp
from .forecast import evaluate
from fastapi import HTTPException


class QueueComparison:
    """Re-evaluate the connected machine/mold queues, carrying every untouched factory blocker."""

    def __init__(self, facts, plan, jobs, demand_id):
        self.facts, self.plan, self.jobs = facts, plan, jobs
        self.demand_id = demand_id
        self.by_machine, self.by_mold = defaultdict(set), defaultdict(set)
        self.old_machine = None
        for j in jobs:
            m, mold = j["machine_id"], j["mold_id"]
            self.by_machine[m].add(mold)
            self.by_mold[mold].add(m)
            if j["demand_id"] == demand_id:
                self.old_machine = m
        self.all_demands = {j["demand_id"] for j in jobs} | {demand_id}
        self.baseline_issues = None

    def evaluate(self, job):
        machines = {job["machine_id"]} | self.by_mold.get(job["mold_id"], set())
        if self.old_machine:
            machines.add(self.old_machine)
        todo = list(machines)
        while todo:
            for mold in self.by_machine[todo.pop()]:
                extra = self.by_mold[mold] - machines
                todo.extend(extra)
                machines.update(extra)
        depends = {j["demand_id"] for j in self.jobs if j["machine_id"] in machines}
        affected = [
            j
            for j in self.jobs
            if j["demand_id"] in depends and j["demand_id"] != self.demand_id
        ]
        if len(depends) == len(self.jobs):
            forecasts, issues = evaluate(self.facts, self.plan, affected + [job])
        else:
            if self.baseline_issues is None:
                _, self.baseline_issues = evaluate(self.facts, self.plan, self.jobs)
            forecasts, issues = evaluate(
                self.facts, self.plan, affected + [job], all_demands=self.all_demands
            )
            # A missing protected job is part of the global validator on both runs.
            outside_ids = self.all_demands - depends - {self.demand_id}
            outside = [i for i in self.baseline_issues if i["demand_id"] in outside_ids]
            issues = issues + outside
        return forecasts.get(self.demand_id, {}), issues


def recommend(db, scope, body):
    facts, plan, jobs = dataset(db, scope, body.plan_id)
    demand = facts.demand(body.demand_id)
    old = next((j for j in jobs if j["demand_id"] == body.demand_id), {})
    candidates = facts.candidates.get(body.demand_id, [])
    cid = body.candidate_id or old.get("candidate_id")
    candidate = (
        next((c for c in candidates if c["id"] == cid), None)
        if cid
        else (candidates[0] if len(candidates) == 1 else None)
    )
    if cid and not candidate:
        raise HTTPException(404, "本厂需求无此接管候选")
    seed = candidate or {}
    process = (
        body.process_version
        or old.get("process_version")
        or seed.get("process_version")
        or demand.get("references", {}).get("process")
    )
    if (
        body.process_version
        and facts.masters.get(facts.versions.get(process, {}).get("master_id"), {}).get(
            "kind"
        )
        != "process"
    ):
        raise HTTPException(404, "本厂工程版本不存在")
    instance = facts.linked(
        facts.versions.get(process, {}).get("fields", {}), "instance"
    )
    mold = (
        body.mold_id
        or old.get("mold_id")
        or seed.get("mold_id")
        or instance.get("master_id")
    )
    resource(facts, mold, "mold_instance")
    maxima = {}
    for j in jobs:
        maxima[j["machine_id"]] = max(maxima.get(j["machine_id"], 0), j["sequence"])
    protection = protected(facts, old or {"demand_id": body.demand_id, "locked": False})
    variants = []
    for mid, machine in facts.masters.items():
        if machine["kind"] != "machine":
            continue
        staying = old.get("machine_id") == mid
        job = dict(
            machine_id=mid,
            mold_id=mold,
            process_version=process,
            demand_id=body.demand_id,
            sequence=old["sequence"] if staying else maxima.get(mid, 0) + 1,
            locked=old.get("locked", False),
            candidate_id=seed.get("id") or cid,
        )
        checks = resource_checks(facts, job, facts.row(body.demand_id, task=job))
        if protection and not staying:
            checks.append(
                dict(rule="H08", label="已保护作业", status=FAIL, reason=protection)
            )
        if not candidate and len(candidates) > 1:
            checks.append(
                dict(
                    rule="H01",
                    label="来源分摊",
                    status=UNKNOWN,
                    reason="请明确选择接管候选",
                )
            )
        grade = (
            2
            if any(c["status"] == FAIL for c in checks)
            else 1
            if any(c["status"] == UNKNOWN for c in checks)
            else 0
        )
        amp = number(facts.fields(mid), "machine_a")
        variants.append(
            (grade, amp is None, amp or 0, facts.code(mid) or "", mid, job, checks)
        )
    variants.sort(key=lambda v: v[:5])
    rows = []
    current = working_plan(facts, plan, stamp(body.as_of) if body.as_of else facts.at)
    comparisons = QueueComparison(facts, current, jobs, body.demand_id)
    for grade, _, amp, code, mid, job, checks in variants[
        body.offset : body.offset + body.limit
    ]:
        forecast, blockers = {}, []
        if not grade:
            forecast, issues = comparisons.evaluate(job)
            blockers = issues
            for problem in issues[:12]:
                checks.append(
                    dict(
                        rule=problem["rule"],
                        label="全队列发布校验",
                        status="blocked",
                        reason=f"{problem['code']} · {problem['reason']}",
                    )
                )
        status = (
            "incompatible"
            if grade == 2
            else "unknown"
            if grade == 1
            else "blocked"
            if blockers
            else "compatible"
        )
        rows.append(
            dict(
                resource_id=mid,
                code=code,
                name=facts.fields(mid).get("name"),
                sequence=job["sequence"],
                current=mid == old.get("machine_id"),
                version=facts.current.get(mid, {}).get("id"),
                version_no=facts.current.get(mid, {}).get("version"),
                status=status,
                checks=checks,
                blockers=len(blockers),
                forecast=forecast,
            )
        )
    facts.consistent(db)
    return dict(
        factory_id=facts.factory,
        revision=facts.revision,
        plan_id=plan["id"],
        demand_id=body.demand_id,
        mold_id=mold,
        mold_code=facts.code(mold),
        mold_version=facts.current.get(mold, {}).get("version"),
        process_version=process,
        process_code=facts.code(facts.versions.get(process, {}).get("master_id")),
        process_version_no=facts.versions.get(process, {}).get("version"),
        data=rows,
        total=len(variants),
        offset=body.offset,
        limit=body.limit,
    )
