"""Windowed projections of real execution and versioned forecasts on the same resource axes."""

from collections import defaultdict
from . import daily
from .assist_basis import dataset, protected, resource, risk
from .daily_facts import stamp
from .forecast import evaluate
from .schedule import occupied

ACTIVITY = {
    "setup": "mold",
    "color_change": "color",
    "trial": "trial",
    "start": "production",
    "downtime": "downtime",
    "resume": "production",
    "finish": "finish",
}


def actual_periods(facts):
    """A takeover observation with no signed start must never create a timed actual bar."""
    for demand, events in facts.events.items():
        transitions = [e for e in events if e["kind"] in ACTIVITY]
        for index, e in enumerate(transitions):
            if e["kind"] == "finish":
                continue
            end = (
                transitions[index + 1]["occurred_at"]
                if index + 1 < len(transitions)
                else None
            )
            yield dict(
                demand_id=demand,
                machine_id=e["detail"].get("machine_id"),
                mold_id=e["detail"].get("mold_id"),
                start=e["occurred_at"],
                end=end,
                kind=ACTIVITY[e["kind"]],
                layer="actual",
                revision=e["revision"],
            )


def predicted_periods(job, f, layer):
    if not f.get("start") or not f.get("end"):
        return
    start, prod = f.get("setup_start") or f["start"], f["start"]
    boundaries = []
    if "changed_mold" in f:
        if f["changed_mold"]:
            boundaries.append(("mold", f["mold_end"]))
        if f["changed_color"]:
            boundaries.append(("color", f["color_end"]))
    boundaries.extend([("setup", prod), ("production", f["end"])])
    for kind, end in boundaries:
        if start < end:
            yield dict(
                demand_id=job["demand_id"],
                machine_id=job["machine_id"],
                mold_id=job["mold_id"],
                start=start,
                end=end,
                kind=kind,
                layer=layer,
            )
        start = end


def machine_queue(db, scope, body):
    facts, plan, jobs = dataset(db, scope, body.plan_id)
    resource(facts, body.machine_id, "machine")
    rows = []
    search = body.search.casefold()
    for j in sorted(
        (j for j in jobs if j["machine_id"] == body.machine_id),
        key=lambda j: (j["sequence"], j["demand_id"]),
    ):
        d = j["demand_id"]
        code = facts.code(d)
        order = facts.fields(d).get("order_no")
        if (
            not search
            or search in (code or "").casefold()
            or search in (order or "").casefold()
        ):
            rows.append(
                dict(demand_id=d, code=code, order_no=order, sequence=j["sequence"])
            )
    facts.consistent(db)
    return dict(
        total=len(rows),
        data=rows[body.offset : body.offset + body.limit],
        revision=facts.revision,
    )


# One immutable draft projection per database engine. Current permissions and live
# versions are read on every request; live production projections always recompute.
from threading import Lock
from weakref import WeakKeyDictionary

_draft_projections = WeakKeyDictionary()
_projection_lock = Lock()


def draft_prediction(db, scope, facts, plan, jobs):
    engine = db.get_bind()
    identity = (facts.factory, scope.user.id, scope.user.authorization_version,
                facts.revision, plan["id"], plan["version"],
                frozenset(v["id"] for v in facts.current.values()))
    with _projection_lock:
        previous = _draft_projections.get(engine)
        if previous and previous[0] == identity:
            return previous[1]
    result = evaluate(facts, plan, jobs)
    facts.consistent(db)
    with _projection_lock:
        _draft_projections[engine] = (identity, result)
    return result


def timeline(db, scope, body):
    facts, plan, jobs = dataset(db, scope, body.plan_id, costs=True)
    allowed = {c["key"]: c["type"] for c in daily.columns(scope)} | daily.AUX
    rules = daily.validate_query(body.query, allowed)
    kind = "machine" if body.axis == "machine" else "mold_instance"
    key = "machine_id" if body.axis == "machine" else "mold_id"
    resource(facts, body.resource_id, kind)
    start, end = stamp(body.start), stamp(body.end)
    selected = {j["demand_id"]: j for j in jobs}
    if plan["status"] == "draft":
        predictions, issues = draft_prediction(db, scope, facts, plan, jobs)
    elif plan["id"] and plan["id"] == facts.published:
        facts.project_current(db)
        predictions, issues = facts.rolling, []
    else:
        predictions, issues = (
            {d: j["snapshot"].get("forecast", {}) for d, j in selected.items()},
            [],
        )
    reasons = defaultdict(list)
    for issue in issues:
        reasons[issue["demand_id"]].append(issue["rule"] + " " + issue["reason"])
    lanes = sorted(
        (
            k
            for k, v in facts.masters.items()
            if v["kind"] == kind and (not body.resource_id or k == body.resource_id)
        ),
        key=lambda k: (facts.code(k) or "", k),
    )
    page = lanes[body.offset : body.offset + body.limit]
    visible = set(page)
    identities, unknown, taken = {}, [], []

    def info(d):
        if d not in identities:
            job = selected.get(d)
            row = facts.row(d, body.query.business_date, task=job or {})
            f = predictions.get(d, {})
            if job:
                for field in (
                    "start",
                    "end",
                    "stock_in",
                    "slack",
                    "setup_minutes",
                    "completion_month",
                ):
                    row[field] = f.get(field)
            keep = daily.search_match(
                row, body.query.search, body.query.exact
            ) and daily.matches(row, rules)
            level = risk(f)
            item = dict(
                planned=job is not None,
                queue_kind=plan["status"] if job else row["queue_kind"],
                demand_id=d,
                code=row["demand_code"],
                order_no=row["order_no"],
                name=row["name"],
                machine_id=row["machine_id"],
                machine=row["machine"],
                mold_id=row["mold_id"],
                mold=row["mold"],
                candidate_id=row.get("candidate_id"),
                process_version=row["process_version"],
                sequence=row["sequence"],
                locked=row["locked"],
                actual=row["actual"],
                protected=protected(facts, job or dict(demand_id=d, locked=False)),
                remaining=row["remaining"],
                target=row["target"],
                due=f.get("due") or row["due"],
                stock_in=f.get("stock_in"),
                slack=f.get("slack"),
                risk=level,
                ready=row["ready"],
                setup_start=f.get("setup_start"),
                start=f.get("start"),
                end=f.get("end"),
                conditional=f.get("conditional", False),
            )
            if not f.get("start"):
                item["reasons"] = reasons[d] or [
                    "尚无已排时段" if job is None else "实绩或预测依据待核"
                ]
            identities[d] = (
                keep and (not body.risk_only or level in ("unknown", "late")),
                item,
            )
        return identities[d]

    rendered = []

    def append(bar, signed=None):
        if (
            bar[key] not in visible
            or bar["start"] >= end
            or (bar["end"] or facts.at) <= start
        ):
            return
        keep, item = info(bar["demand_id"])
        if keep:
            lock, level, deadline = item["locked"], item["risk"], item["due"]
            if signed is not None:
                snap = signed["snapshot"].get("forecast", {})
                lock, level, deadline = signed["locked"], risk(snap), snap.get("due")
            layer_job = (
                signed if signed is not None else selected.get(bar["demand_id"], {})
            )
            codes = (
                (layer_job.get("snapshot") or {}).get("codes", {})
                if signed is not None
                else {}
            )
            rendered.append(
                dict(
                    **bar,
                    lane=bar[key],
                    machine=codes.get("machine") or facts.code(bar["machine_id"]),
                    sequence=None
                    if bar["layer"] == "actual"
                    else layer_job.get("sequence"),
                    order_no=item["order_no"] or item["code"],
                    locked=lock,
                    risk=level,
                    due=deadline,
                    protected=item["protected"],
                )
            )

    for j in jobs:
        if j[key] not in visible:
            continue
        f = predictions.get(j["demand_id"], {})
        for bar in predicted_periods(j, f, "plan"):
            append(bar)
    if body.compare_published and facts.published:
        for j in facts.published_tasks.values():
            if j[key] not in visible:
                continue
            for bar in predicted_periods(
                j, j["snapshot"].get("forecast", {}), "published"
            ):
                append(bar, j)
    for bar in actual_periods(facts):
        append(bar)
    for d in sorted(set(facts.events) | set(facts.candidates)):
        occ = occupied(facts, d)
        if occ and occ[0 if body.axis == "machine" else 1] in visible and info(d)[0]:
            taken.append(
                dict(
                    demand_id=d,
                    code=facts.code(d),
                    machine_id=occ[0],
                    machine=facts.code(occ[0]),
                    mold_id=occ[1],
                    mold=facts.code(occ[1]),
                    state=facts.status(d)["state"],
                    at=facts.status(d)["at"],
                )
            )
    unknown_count = 0
    for d, master in facts.masters.items():
        if master["kind"] != "demand" or predictions.get(d, {}).get("start"):
            continue
        keep, item = info(d)
        if not keep or (body.resource_id and item[key] != body.resource_id):
            continue
        if body.unknown_offset <= unknown_count < body.unknown_offset + 30:
            unknown.append(item)
        unknown_count += 1
    rendered.sort(
        key=lambda v: (
            page.index(v["lane"]),
            v["start"],
            v["layer"],
            v["demand_id"],
            v["kind"],
        )
    )
    bars = rendered[body.task_offset : body.task_offset + body.task_limit]
    required_ids = {bar["demand_id"] for bar in bars}
    fields = facts.settings.get("fields", {})
    calendar, shift = (facts.linked(fields, k) for k in ("calendar", "shift"))
    focused = None
    if body.focus_id:
        facts.demand(body.focus_id)
        matches, item = info(body.focus_id)
        if matches and (not body.resource_id or item[key] == body.resource_id):
            focused = item
    facts.consistent(db)
    return dict(
        focused=focused,
        factory_id=facts.factory,
        revision=facts.revision,
        as_of=facts.at,
        plan=plan,
        published=facts.published,
        axis=body.axis,
        start=start,
        end=end,
        machines=[
            dict(id=k, code=facts.code(k))
            for k in sorted(
                (m for m, v in facts.masters.items() if v["kind"] == "machine"),
                key=lambda k: (facts.code(k) or "", k),
            )
        ],
        resources=[
            dict(
                id=k,
                code=facts.code(k),
                name=facts.fields(k).get("name"),
                arm=facts.fields(k).get("robot_arm"),
            )
            for k in page
        ],
        resource_count=len(lanes),
        bars=bars,
        bar_count=len(rendered),
        tasks=[info(d)[1] for d in sorted(required_ids)],
        occupancy=taken,
        unknown=unknown,
        unknown_count=unknown_count,
        calendar=calendar["fields"].get("closed_days", [])
        if facts.live_version(calendar)
        else None,
        shifts=shift["fields"].get("shift_windows", [])
        if facts.live_version(shift)
        else None,
    )
