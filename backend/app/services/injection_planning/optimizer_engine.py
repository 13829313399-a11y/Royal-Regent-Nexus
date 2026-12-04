"""Reproducible bounded dispatch. Eligibility is decided before comparing objectives."""

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from fastapi import HTTPException
from app.schemas.injection_daily import Edit
from app.schemas.injection_optimizer import SolverMoves
from .assist_basis import allocations
from .compatibility import failures, resource_checks
from .daily_facts import number
from .forecast import evaluate
from .ledger import digest
from .local_plan import calculate, endpoint
from .optimizer_snapshot import metrics
from .schedule import select_job

OBJECTIVES = [
    "受保护作业及 H01–H10",
    "急单及整体延期单数、延期时长",
    "同款齐料喷油优先",
    "保持原队列稳定",
    "连续用模、材料、色粉与浅至深",
    "减少空转和过大机安",
]


def tie(seed, value):
    return sha256(f"{seed}/{value}".encode()).hexdigest()


def sorted_demands(snap):
    facts = snap.facts
    urgent = set(snap.request.urgent_ids)

    def priority(d):
        f = snap.fault_before.get(d, {})
        slack = f.get("slack")
        due = f.get("due") or facts.fields(d).get("due") or "9999-12-31"
        return d not in urgent, slack is None or Decimal(slack) >= 0, due

    groups = defaultdict(list)
    for d in snap.demands:
        groups[priority(d)].append(d)
    ordered = []
    for weight in sorted(groups):
        ids = sorted(groups[weight], key=lambda d: tie(snap.request.seed, d))
        # Only confirmed peers in the same part family compete for the spray preference.
        families = defaultdict(list)
        for i, d in enumerate(ids):
            field = facts.fields(d)
            if (
                field.get("part_family")
                and field.get("requires_spray") is not None
                and facts.status(d)["material"]
            ):
                families[field["part_family"]].append(i)
        for positions in families.values():
            ranked = sorted(
                (ids[i] for i in positions),
                key=lambda d: not facts.fields(d)["requires_spray"],
            )
            for pos, d in zip(positions, ranked):
                ids[pos] = d
        ordered.extend(ids)
    return ordered


def options(snap, d, checkpoint):
    facts = snap.facts
    old = snap.by_id.get(d) or {}
    candidates = facts.candidates.get(d, [])
    if len(candidates) > 1 and not old.get("candidate_id"):
        return [], ["H01 多个接管记录需要人工指定来源"]
    source = candidates[0] if len(candidates) == 1 else {}
    proc_id = (
        old.get("process_version")
        or source.get("process_version")
        or facts.fields(d).get("references", {}).get("process")
    )
    proc = facts.versions.get(proc_id, {}).get("fields", {})
    pinned = facts.linked(proc, "instance").get("master_id")
    definition = proc.get("references", {}).get("definition")
    molds = [pinned] if pinned else snap.instances.get(definition, [])
    if not proc_id or not molds:
        return [], ["H01 工艺有效版本或可追溯的实体工模待核"]
    choices, reasons = [], set()
    for machine in sorted(snap.machines):
        checkpoint()
        if machine == snap.request.failed_machine_id:
            continue
        for mold in molds:
            job = select_job(
                facts,
                Edit(
                    demand_id=d,
                    candidate_id=old.get("candidate_id") or source.get("id"),
                    machine_id=machine,
                    mold_id=mold,
                    process_version=proc_id,
                    sequence=1,
                ),
                old,
            )
            row = facts.planning_row(job)
            blocked = failures(resource_checks(facts, job, row))
            if blocked:
                reasons.update(f"{rule} {why}" for rule, why in blocked)
                continue
            choices.append((job, row))
    return choices, sorted(reasons)


def colour_transition(left, right):
    """A new unlike-colour boundary requires both approved ranks. Identical material/pigment/colour needs neither."""
    if not left:
        return number(right, "color_rank") is not None
    if all(
        left.get(k) and left[k] == right.get(k)
        for k in ("material", "color", "pigment")
    ):
        return True
    return (
        number(left, "color_rank") is not None
        and number(right, "color_rank") is not None
    )


def changed_colour_edges(snap, jobs):
    def edges(groups):
        mapped = {}
        for m, queue in groups.items():
            prev = None
            proc = snap.facts.linked(snap.facts.fields(m), "installed_process").get(
                "id"
            )
            for j in queue:
                d = j["demand_id"]
                mapped[(m, d)] = (prev, proc, j["process_version"])
                prev, proc = d, j["process_version"]
        return mapped

    old = edges(snap.queues)
    errors = []
    for key, edge in edges(allocations(jobs)).items():
        if old.get(key) == edge:
            continue
        _, prior, current = edge
        if not colour_transition(
            snap.facts.versions.get(prior, {}).get("fields", {}),
            snap.facts.versions[current]["fields"],
        ):
            d = key[1]
            errors.append(
                dict(
                    rule="H10",
                    demand_id=d,
                    code=snap.facts.code(d),
                    reason="新工艺衔接两端的材料、颜色及色粉不一致，颜色级别待核",
                )
            )
    return errors


def slots(queue, job, snap, variant):
    d = job["demand_id"]
    base = snap.by_id.get(d)
    floor = max(
        (i + 1 for i, j in enumerate(queue) if j["demand_id"] in snap.protection),
        default=0,
    )
    if snap.request.mode == "incremental" and variant == "stable":
        return [len(queue)]
    if len(queue) <= 18:
        return range(floor, len(queue) + 1)
    positions = {len(queue), floor}
    if base and base["machine_id"] == job["machine_id"]:
        positions.add(
            min(len(queue), max(floor, snap.queues[base["machine_id"]].index(base)))
        )
    due = snap.facts.fields(d).get("due") or "9999"
    before_due = next(
        (
            i
            for i in range(floor, len(queue))
            if (snap.before.get(queue[i]["demand_id"], {}).get("due") or "9999") > due
        ),
        None,
    )
    if before_due is not None:
        positions.add(before_due)
    previous = next(
        (
            i
            for i in range(len(queue) - 1, floor - 1, -1)
            if queue[i]["mold_id"] == job["mold_id"]
        ),
        None,
    )
    if previous is not None:
        positions.add(previous + 1)
    return sorted(positions)


def numbered(snap, queues):
    jobs = []
    for m, q in queues.items():
        prior = snap.queues.get(m, [])
        for i, job in enumerate(q):
            seq = (
                prior[i]["sequence"]
                if i < len(prior)
                else (prior[-1]["sequence"] if prior else 0) + i - len(prior) + 1
            )
            jobs.append(dict(job, sequence=seq))
    return jobs


def quick_rank(snap, q, index, job, row, variant):
    d, machine = job["demand_id"], job["machine_id"]
    fields = snap.facts.fields(d)
    proc = snap.facts.versions[job["process_version"]]["fields"]
    prev = q[index - 1] if index else None
    prev_proc = snap.facts.versions[prev["process_version"]]["fields"] if prev else {}
    base = snap.by_id.get(d) or {}
    anchor = snap.plan["anchor"]
    when = (
        (snap.fault_before.get(prev["demand_id"], {}).get("end") or anchor)
        if prev
        else anchor
    )
    finish = datetime.fromisoformat(when) + timedelta(
        seconds=float(Decimal(row["remaining"]) * 86400 / row["target"])
    )
    until = fields.get("due") or snap.before.get(d, {}).get("due")
    reserve = number(snap.facts.settings.get("fields", {}), "reserve_days")
    stock = finish + timedelta(days=float(3 if reserve is None else reserve))
    late = (
        max(0, (stock.date() - datetime.fromisoformat(until).date()).days)
        if until
        else 0
    )
    move = int(base.get("machine_id") != machine)
    next_job = q[index] if index < len(q) else None
    family = fields.get("part_family")
    spray_violation = 0
    if family and fields.get("requires_spray") is not None:
        for peer in (prev, next_job):
            if not peer:
                continue
            other = snap.facts.fields(peer["demand_id"])
            if (
                family == other.get("part_family")
                and other.get("requires_spray") is not None
            ):
                spray_violation += (
                    peer is prev
                    and fields["requires_spray"]
                    and not other["requires_spray"]
                ) or (
                    peer is next_job
                    and not fields["requires_spray"]
                    and other["requires_spray"]
                )
    colour, prior = number(proc, "color_rank"), number(prev_proc, "color_rank")
    switching = (
        prev is None or prev["mold_id"] != job["mold_id"],
        prev_proc.get("material") != proc.get("material"),
        prev_proc.get("pigment") != proc.get("pigment"),
        bool(prior is not None and colour is not None and prior > colour),
    )
    amp = number(snap.facts.fields(machine), "machine_a")
    continuity = (move, abs(index + 1 - base["sequence"])) if base else (0, 0)
    return (
        late > 0,
        late,
        spray_violation,
        continuity if variant == "stable" else (0, 0),
        switching,
        finish,
        continuity,
        amp is None,
        amp or 0,
        tie(snap.request.seed, machine + job["mold_id"]),
        index,
    )


def compact_recipe(queues, touched):
    moves = []
    for machine in sorted(queues):
        anchor = None
        for j in reversed(queues[machine]):
            d = j["demand_id"]
            if d in touched:
                moves.append(
                    {
                        k: j.get(k)
                        for k in (
                            "demand_id",
                            "candidate_id",
                            "machine_id",
                            "mold_id",
                            "process_version",
                        )
                    }
                    | {"before_id": anchor}
                )
            anchor = d
    return moves


def build(snap, variant, pulse, *, search_budget=None):
    """Optional candidate budget is for offline shadow comparisons on the same frozen input."""
    if search_budget is not None and (type(search_budget) is not int or not 1 <= search_budget <= 10000):
        raise ValueError("搜索预算须为 1 至 10000 的整数")
    queues = {m: list(q) for m, q in snap.queues.items()}
    positions = {d: j["machine_id"] for d, j in snap.by_id.items()}
    moved, unplaced = set(), []
    ordered = sorted_demands(snap)
    # Bound candidate-position exploration, while checking every job in the final factory forecast.
    # Lower priority slots stay in place and have an explicit per-order explanation.
    frontier = (
        24 if len(snap.jobs) > 1000 else 120 if len(snap.jobs) > 96 else len(ordered)
    )
    if search_budget is not None:
        frontier = search_budget
    searched = 0
    for done, d in enumerate(ordered):
        pulse(done, len(ordered))
        reason = snap.reason(d)
        if reason:
            unplaced.append(
                {"demand_id": d, "code": snap.facts.code(d), "reason": reason}
            )
            continue
        if searched >= frontier:
            unplaced.append(
                {
                    "demand_id": d,
                    "code": snap.facts.code(d),
                    "reason": "本轮候选位置预算已用完，保留原位或待排",
                }
            )
            continue
        searched += 1
        choices, problems = options(snap, d, lambda: pulse(done, len(ordered)))
        if not choices:
            unplaced.append(
                {
                    "demand_id": d,
                    "code": snap.facts.code(d),
                    "reason": "；".join(problems) or "无可用候选机台",
                }
            )
            continue
        old = snap.by_id.get(d)
        old_index = None
        if old:
            source = queues[positions[d]]
            old_index = next(i for i, j in enumerate(source) if j["demand_id"] == d)
            source.pop(old_index)
        best, where = None, None
        shortlist = []
        for job, row in choices:
            queue = queues.setdefault(job["machine_id"], [])
            for pos in slots(queue, job, snap, variant):
                process = snap.facts.versions[job["process_version"]]["fields"]
                prior = (
                    snap.facts.versions[queue[pos - 1]["process_version"]]["fields"]
                    if pos
                    else snap.facts.linked(
                        snap.facts.fields(job["machine_id"]), "installed_process"
                    ).get("fields", {})
                )
                following = (
                    snap.facts.versions[queue[pos]["process_version"]]["fields"]
                    if pos < len(queue)
                    else None
                )
                if not colour_transition(prior, process) or (
                    following and not colour_transition(process, following)
                ):
                    problems.append("H10 颜色级别待核，缺少同材料同色粉连续生产依据")
                    continue
                rank = quick_rank(snap, queue, pos, job, row, variant)
                shortlist.append((rank, queue, pos, job))
        shortlist.sort(key=lambda item: item[0])
        exact = len(snap.jobs) <= 96 and len(ordered) <= 64
        for rank, queue, pos, job in shortlist[:16] if exact else shortlist[:1]:
            pulse(done, len(ordered))
            if exact:
                queue.insert(pos, job)
                try:
                    candidate = numbered(snap, queues)
                    prediction, errors = evaluate(
                        snap.facts, snap.plan, candidate, assumed_outage=snap.fault
                    )
                    if errors:
                        problems.extend(
                            p["rule"] + " " + p["reason"] for p in errors[:4]
                        )
                        continue
                    when = prediction[d]
                    if when["setup_start"] < snap.start or when["end"] > snap.end:
                        problems.append("拟排区间超出指定时窗")
                        continue
                    touched_fixed = any(
                        snap.by_id[j["demand_id"]]["sequence"] != j["sequence"]
                        or any(
                            prediction[j["demand_id"]].get(k)
                            != snap.fault_before.get(j["demand_id"], {}).get(k)
                            for k in ("setup_start", "start", "end")
                        )
                        for j in candidate
                        if j["demand_id"] in snap.protection
                    )
                    if touched_fixed:
                        problems.append("H08 调整将移动受保护任务或其时段")
                        continue
                    score = metrics(
                        prediction,
                        candidate,
                        snap.by_id,
                        snap.facts,
                        snap.request.urgent_ids,
                    )
                    # Lexicographic feasibility-first comparison. No scalar penalty can offset a hard rule.
                    rank = (
                        score["urgent_late"],
                        score["urgent_late_days"],
                        score["late"],
                        score["late_days"],
                        score["spray_conflicts"],
                        rank[2],
                        score["changed"] if variant == "stable" else 0,
                        score["setup_minutes"],
                        score["material_changes"],
                        score["color_reversals"],
                        score["queue_gap_minutes"],
                        score["excess_machine_a"],
                        rank,
                    )
                finally:
                    queue.pop(pos)
            if best is None or rank < best:
                best, where = rank, (queue, pos, job)
        if where:
            q, pos, j = where
            q.insert(pos, j)
            if not old or (j["machine_id"], pos, j["mold_id"]) != (
                old["machine_id"],
                old_index,
                old["mold_id"],
            ):
                moved.add(d)
        else:
            if old:
                source.insert(old_index, old)
            unplaced.append(
                {
                    "demand_id": d,
                    "code": snap.facts.code(d),
                    "reason": "；".join(dict.fromkeys(problems))
                    or "候选位置均无可行时间",
                }
            )

    return compact_recipe(queues, moved), unplaced


def chosen_moves(moves, selection, original):
    if selection is None:
        return moves
    ids = set(selection)
    indexed = {m["demand_id"]: m for m in moves}
    if not ids <= indexed.keys():
        raise HTTPException(422, "选单不属于此方案的可接受变更")
    result = []
    for m in moves:
        if m["demand_id"] not in ids:
            continue
        anchor = m["before_id"]
        while (
            anchor in indexed
            and anchor not in ids
            and (original.get(anchor) or {}).get("machine_id") != m["machine_id"]
        ):
            anchor = indexed[anchor]["before_id"]
        result.append(dict(m, before_id=anchor))
    return result


def priority_exceptions(facts, jobs, urgent_ids, changes):
    """One traceable witness per affected spray order; linear in the plant queue size."""
    urgent, affected = set(urgent_ids), set(changes)
    conflicts = []
    if not urgent or not affected:
        return conflicts
    for machine, queue in allocations(jobs).items():
        ahead, moved_ahead = {}, {}
        for job in queue:
            demand = job["demand_id"]
            field = facts.fields(demand)
            family = field.get("part_family")
            if not family or not facts.status(demand)["material"]:
                continue
            if demand in urgent and field.get("requires_spray") is False:
                ahead.setdefault(family, demand)
                if demand in affected:
                    moved_ahead.setdefault(family, demand)
            elif field.get("requires_spray") is True:
                earlier = (ahead if demand in affected else moved_ahead).get(family)
                if earlier:
                    conflicts.append(dict(machine_id=machine, family=family, urgent_id=earlier,
                                          urgent_code=facts.code(earlier), spray_id=demand,
                                          spray_code=facts.code(demand)))
    return conflicts


def verify(snap, moves, db=None):
    req = snap.request
    move_ids = [m["demand_id"] for m in moves]
    proposal = SolverMoves(
        mode="urgent",
        as_of=snap.as_of,
        start=req.start,
        end=req.end,
        plan_id=req.plan_id,
        machine_ids=req.machine_ids,
        movable_ids=move_ids,
        moves=moves,
    )
    result, facts, plan, jobs, changed = calculate(
        db, snap.scope, proposal, snapshot=snap.prepared
    )
    result["blockers"].extend(changed_colour_edges(snap, jobs))
    projected, checks = evaluate(facts, plan, jobs, assumed_outage=snap.fault)
    if snap.fault:
        result["blockers"].extend(dict(i, scenario="故障假设") for i in checks)
        # Include jobs whose only change is propagation of the simulated outage.
        differences = {item["demand_id"]: item for item in result["differences"]}
        selected = set(move_ids)
        moved_jobs = {job["demand_id"]: job for job in jobs}
        for d in sorted(set(snap.by_id) | set(moved_jobs)):
            prior, after = snap.fault_before.get(d, {}), projected.get(d, {})
            ordinary = snap.before.get(d, {})
            if d not in differences and all(
                ordinary.get(k) == prior.get(k) == after.get(k)
                for k in ("start", "end", "stock_in", "slack")
            ):
                continue
            if d not in differences:
                differences[d] = dict(
                    demand_id=d,
                    code=facts.code(d),
                    selected=d in selected,
                    outside=d not in selected,
                    before=endpoint(facts, snap.by_id.get(d), snap.before.get(d, {})),
                    after=endpoint(facts, moved_jobs.get(d), after),
                )
            for side, forecast in (("before", prior), ("after", after)):
                point = differences[d][side]
                if point:
                    for key in ("start", "end", "stock_in", "slack"):
                        point["scenario_" + key] = forecast.get(key)
        result["differences"] = list(differences.values())
        for d in move_ids:
            f = projected.get(d, {})
            if not f.get("end") or f["end"] > snap.end or f["setup_start"] < snap.start:
                result["blockers"].append(
                    dict(
                        demand_id=d,
                        code=facts.code(d),
                        rule="时窗",
                        reason="故障假设下超出人工时窗或缺少时段",
                    )
                )
    scope_ids = set(snap.demands)
    direct_ids = set(move_ids)
    for item in result["differences"]:
        d = item["demand_id"]
        item["direct"] = d in direct_ids
        item["selected"] = d in scope_ids
        item["outside"] = d not in scope_ids
        prior, after = item["before"], item["after"]
        if not item["direct"]:
            item["reason"] = (
                "范围外连带" if item["outside"] else "选内连带"
            ) + "：前序或实体工模占用变化"
        elif d in req.urgent_ids:
            item["reason"] = "人工指定的紧急订单，已核对新位置及延期影响"
        elif not prior:
            item["reason"] = "接管候选已齐料，在指定机台找到可行位置"
        elif snap.fault:
            item["reason"] = "从假设故障机台移出，已核对替代机台与实体模"
        elif prior["machine_id"] != after["machine_id"]:
            item["reason"] = "目标机通过机模资格与全厂占用复验，比较了交期、切换和机安"
        else:
            item["reason"] = "同机队位调整，已复核交期、同款喷油及工艺衔接"
    result["priority_conflicts"] = priority_exceptions(facts, jobs, req.urgent_ids, direct_ids)
    result["applicable"] = bool(changed) and not result["blockers"]
    result["metrics"] = metrics(projected, jobs, snap.by_id, facts, req.urgent_ids)
    result["token"] = digest(
        [
            snap.identity,
            moves,
            result["token"],
            result["metrics"],
            result["priority_conflicts"],
            result["blockers"],
            result["differences"],
        ]
    )
    return result, facts, plan, jobs, changed
