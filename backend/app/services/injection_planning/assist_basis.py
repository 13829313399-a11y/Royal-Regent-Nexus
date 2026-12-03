"""Read scopes, input identity and task ordering shared by P3 read models."""

from collections import defaultdict
from fastapi import HTTPException

from .daily_facts import TRANSITIONS, Facts
from .ledger import digest, find
from .schedule import occupied, task_rows


def require_access(scope, draft=False):
    if not any(
        scope.allows(k)
        for k in (
            ("plan_write", "plan_publish")
            if draft
            else ("plan_read", "plan_write", "plan_publish")
        )
    ):
        raise HTTPException(403, "缺少本厂辅助排产授权")
    if not scope.enabled:
        raise HTTPException(503, "本厂排产尚未启用")


def dataset(db, scope, ident, *, costs=False, checkpoint=None):
    require_access(scope, draft=bool(ident) and not scope.allows("plan_read"))
    facts = Facts(db, scope, costs=costs, checkpoint=checkpoint)
    selected = ident or facts.published
    if selected and selected != facts.published:
        require_access(scope, draft=True)
    if not selected:
        return (
            facts,
            dict(id=None, status="empty", version=0, anchor=facts.at, base_plan=None),
            [],
        )
    plan = dict(find(db, "plans", scope.factory, selected))
    jobs = (
        list(facts.published_tasks.values())
        if selected == facts.published
        else task_rows(db, scope.factory, selected)
    )
    return facts, plan, jobs


def allocations(jobs):
    result = defaultdict(list)
    for job in sorted(
        jobs, key=lambda j: (j["machine_id"], j["sequence"], j["demand_id"])
    ):
        result[job["machine_id"]].append(job)
    return result


def protected(facts, job):
    d = job["demand_id"]
    if job["locked"] or facts.published_tasks.get(d, {}).get("locked"):
        return "人工锁定"
    if occupied(facts, d):
        return "现场占用未释放"
    if any(
        e["kind"] in TRANSITIONS
        or e["kind"] in ("sample_pass", "sample_fail", "trial_pass", "trial_fail")
        for e in facts.events.get(d, [])
    ):
        return "已有现场执行记录"
    if facts.reports.get(d) or any(
        x["initial"] or x["net"] for x in facts.openings.get(d, [])
    ):
        return "已登记有效啤实绩"
    return None


def working_plan(facts, plan, as_of):
    """Bind remaining work to the observation instant while preserving a later planning anchor."""
    if as_of > facts.at:
        raise HTTPException(422, "现场快照时刻不能晚于服务器当前时刻")
    latest = max(
        (e["occurred_at"] for events in facts.events.values() for e in events),
        default=as_of,
    )
    instant = max(as_of, latest)
    return dict(
        plan,
        anchor=max(plan["anchor"], instant) if plan["id"] else instant,
        remaining_as_of=instant,
    )


def basis(facts, plan, at):
    return dict(
        factory_id=facts.factory,
        factory_revision=facts.revision,
        plan_id=plan["id"],
        plan_version=plan["version"],
        published=facts.published,
        as_of=at,
        engineering=digest(sorted((k, v["id"]) for k, v in facts.current.items())),
        rule_version="P3.1",
    )


def resource(facts, ident, kind):
    if ident and facts.masters.get(ident, {}).get("kind") != kind:
        raise HTTPException(404, "本厂资源不存在")


def risk(forecast):
    from decimal import Decimal

    if forecast.get("slack") is None:
        return "unknown"
    return "late" if Decimal(str(forecast["slack"])) < 0 else "on_time"
