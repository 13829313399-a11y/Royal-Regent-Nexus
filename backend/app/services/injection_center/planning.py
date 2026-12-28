"""Stable whole-order trial. Insertion suggestions never enter the draft implicitly."""

from collections import defaultdict

from fastapi import HTTPException

from .core_pull import size
from .engine import (
    HOLD,
    capability_matches,
    differences,
    fit,
    move,
    ordered,
    plan,
    previous_run,
    refresh_running,
    require,
    respects_locks,
    same_color,
    score,
)


def replay(data, totals, moves):
    require(
        isinstance(moves, list) and len(moves) <= 3000, "试排调整过多，请先保存草稿"
    )
    touched = set()
    for a in moves:
        ids = a["ids"]
        require(isinstance(ids, list) and 0 < len(ids) <= 2000, "请选择有效的生产明细")
        for i in ids:
            r = data["orders"].get(i)
            require(r and r["qty"] > totals.get(i, 0), "已完工或不存在的任务不能调序")
        move(data, ids, a["machine"], a.get("before", ""), totals=totals)
        touched.update(ids)
    return touched


def queues(data, slots):
    groups = defaultdict(list)
    for r in ordered(data["orders"]):
        if r["id"] in slots:
            groups[r["machine"]].append(r)
    return groups


def estimate(data, totals, at, r, mid, prev, slots):
    """Rank tails cheaply. Full scheduling below checks mold contention and previous work."""
    m = data["machines"][mid]
    if prev:
        last = slots[prev["id"]]
        if last["blocked"]:
            return None
        m = {
            **m,
            "tool": prev["tool"],
            "color": prev.get("color"),
            "powder": prev.get("powder"),
            "available": last["end"],
        }
    row = {**r, "machine": mid, "status": "已排", "detached": False}
    one = {**data, "machines": {mid: m}, "orders": {r["id"]: row}}
    if prev:
        one["mounted"] = {}
        one["_previousRuns"] = {}
    return plan(one, totals, at)[r["id"]]


def cost(data, r, mid, prev, slot, totals):
    m = data["machines"][mid]
    prev = prev or previous_run(data, mid)
    same = prev.get("tool") == r["tool"]
    same_material = prev.get("material") == r.get("material")
    fast = (
        capability_matches("kind", "高速", m.get("kind") or "")
        and r["qty"] - totals.get(r["id"], 0) >= r["target"]
    )
    late = slot.get("late") or 0
    return (
        late,
        slot["end"] if r.get("urgent") else "",
        not same,
        not same_material,
        not same_color(prev, r),
        not fast,
        size(m["rating"]) - size(r["rating"]),
        slot["end"],
        mid,
    )


def reason(r, m, prev, slot, totals):
    if slot.get("late"):
        return "晚 " + str(slot["late"]) + " 天"
    if r.get("urgent"):
        return "急单优先比较完工时间"
    if prev and prev.get("tool") == r["tool"] and slot["change"] in {"续啤", "转色"}:
        return "同模连续，无需换模"
    if prev and prev.get("material") == r.get("material") and same_color(prev, r):
        return "同料同色"
    if (
        capability_matches("kind", "高速", m.get("kind") or "")
        and r["qty"] - totals.get(r["id"], 0) >= r["target"]
    ):
        return "长单优先高速机"
    if size(m["rating"]) == size(r["rating"]):
        return "机安相同"
    return "可按期完成"


class PositionCheck:
    """The resource graph connects machines via shared tools. Only that component can change."""

    def __init__(self, data, totals, at, base, oid):
        self.data = data
        self.totals = totals
        self.at = at
        self.base = base
        self.oid = oid
        self.machines = defaultdict(list)
        self.links = defaultdict(set)
        owner = {}
        for row in data["orders"].values():
            mid = row.get("machine")
            if mid:
                self.machines[mid].append(row)
            if row["id"] not in base:
                continue
            other = owner.setdefault(row["tool"], mid)
            self.links[mid].add(other)
            self.links[other].add(mid)
        self.row = data["orders"][oid]
        self.fixed = {
            s for s in (self.row.get("machine"), owner.get(self.row["tool"])) if s
        }

    def test(self, mid, anchor="", stable=False):
        machines = self.fixed | {mid}
        pending = list(machines)
        while pending:
            peers = self.links[pending.pop()] - machines
            pending.extend(peers)
            machines.update(peers)
        orders = {r["id"]: r.copy() for m in machines for r in self.machines[m]}
        orders[self.oid] = self.row.copy()
        work = {**self.data, "orders": orders}
        try:
            move(work, [self.oid], mid, anchor, totals=self.totals)
        except HTTPException:
            return None
        result = plan(work, self.totals, self.at)
        slot = result.get(self.oid)
        if not slot or slot["blocked"] or slot["level"] != "可接":
            return None
        if stable and any(
            self.base.get(i) != v for i, v in result.items() if i != self.oid
        ):
            return None
        if not respects_locks(orders, self.base, result):
            return None
        return result


def tails(data, totals, at, base, oid, limit):
    r = data["orders"][oid]
    if r.get("locked") or r["status"] in HOLD | {"生产中"} or r.get("missingMaster"):
        return []
    by = queues(data, base)
    positions = []
    for mid, m in data["machines"].items():
        if fit(data, r, m)["level"] != "可接":
            continue
        prev = by[mid][-1] if by[mid] else None
        slot = estimate(data, totals, at, r, mid, prev, base)
        if slot and not slot["blocked"]:
            positions.append((cost(data, r, mid, prev, slot, totals), mid, prev))
    ranked = []
    check = PositionCheck(data, totals, at, base, oid)
    for lower, mid, prev in sorted(positions):
        if len(ranked) >= limit and lower >= ranked[-1][0]:
            break
        result = check.test(mid, stable=True)
        if result:
            slot = result[oid]
            rank = cost(data, r, mid, prev, slot, totals)
            ranked.append(
                (
                    rank,
                    {
                        "machine": mid,
                        "reason": reason(
                            r,
                            data["machines"][mid],
                            prev or previous_run(data, mid),
                            slot,
                            totals,
                        ),
                        "slot": slot,
                    },
                    result,
                )
            )
            ranked.sort(key=lambda x: x[0])
            del ranked[limit:]
    return [(cost, option, {**base, **result}) for cost, option, result in ranked]


def alternative(data, totals, at, slots, oid):
    """Look for an earlier feasible position. Do not apply it or displace a protected task."""
    r = data["orders"][oid]
    if r.get("locked") or r["status"] == "生产中" or not slots.get(oid, {}).get("late"):
        return None
    candidates = []
    for mid, queue in queues(data, slots).items():
        if fit(data, r, data["machines"][mid])["level"] != "可接":
            continue
        prev = None
        for anchor in queue:
            if anchor["id"] == oid:
                break
            if anchor.get("locked") or anchor["status"] == "生产中":
                prev = anchor
                continue
            est = estimate(data, totals, at, r, mid, prev, slots)
            if est and not est["blocked"] and est["late"] < slots[oid]["late"]:
                candidates.append(
                    (
                        est["late"],
                        -slots[anchor["id"]].get("wait", 0),
                        mid,
                        anchor["id"],
                    )
                )
            prev = anchor
    best = None
    check = PositionCheck(data, totals, at, slots, oid)
    for lower, _, mid, anchor in sorted(candidates):
        if best and lower > best[0][0]:
            break
        trial = check.test(mid, anchor)
        if not trial or trial[oid]["late"] >= slots[oid]["late"]:
            continue
        diff = differences({i: slots[i] for i in trial}, trial)
        if any(
            (x["new"] or {}).get("blocked") and not (x["old"] or {}).get("blocked")
            for x in diff
        ):
            continue
        delay = sum(
            max(0, (x["new"].get("late") or 0) - (x["old"].get("late") or 0))
            for x in diff
            if x["id"] != oid and x["new"] and x["old"]
        )
        rank = (trial[oid]["late"], delay, len(diff))
        if best is None or rank < best[0]:
            best = (
                rank,
                {
                    "ids": [oid],
                    "machine": mid,
                    "before": anchor,
                    "slot": trial[oid],
                    "diff": diff,
                },
            )
            if rank[:2] == (0, 0):
                break
    return best and best[1]


def recommend(data, totals, at, moves, oid):
    """Evaluate one line against all other choices in the current proposal."""
    replay(data, totals, moves)
    row = data["orders"].get(oid)
    require(row and row["qty"] > totals.get(oid, 0), "请选择有效的未完任务")
    options = [
        {"machine": mid, **fit(data, row, m)} for mid, m in data["machines"].items()
    ]
    if row.get("locked") or row["status"] in HOLD | {"生产中"}:
        return {"options": options, "insertion": None, "top": []}
    before = plan(data, totals, at)
    insertion = alternative(data, totals, at, before, oid)
    original = row.get("machine")
    base = before
    if original:
        # Price each tail against the real queue left behind by this line.
        # Keep the original assignment for the final position probe so a
        # cross-machine move still discards output reported on the old one.
        data = {**data, "orders": {i: r.copy() for i, r in data["orders"].items()}}
        row = data["orders"][oid]
        row["machine"] = ""
        if data.get("_localOutput"):
            refresh_running(data, totals)
        base = plan(data, totals, at)
        row["machine"] = original
    ranked = tails(data, totals, at, base, oid, 3)
    return {
        "options": options,
        "insertion": insertion,
        "top": [
            v for _, v, slots in ranked if respects_locks(data["orders"], before, slots)
        ],
    }


def simulate(data, totals, at, ids, mid, before, moves, suggestions):
    require(
        isinstance(ids, list) and len(set(ids)) == len(ids) <= 2000 and (ids or moves),
        "请选择不同的生产任务",
    )
    orders = data["orders"]
    require(
        all(i in orders and totals.get(i, 0) < orders[i]["qty"] for i in ids),
        "已完工或不存在的任务不能调序",
    )
    baseline = plan(data, totals, at)
    proposed = list(moves)
    if mid:
        proposed.append({"ids": ids, "machine": mid, "before": before})
    manual = replay(data, totals, proposed)
    slots = plan(data, totals, at) if proposed else baseline
    require(respects_locks(orders, baseline, slots), "该调整将占用锁定或在制任务的时间")
    skipped = []
    picks = {}
    for i in sorted(
        ids, key=lambda i: (not orders[i].get("urgent"), orders[i].get("due") or "9999")
    ):
        if i in manual or mid:
            continue
        if orders[i].get("machine") and not orders[i].get("detached"):
            continue
        options = tails(data, totals, at, slots, i, 3 if len(ids) == 1 else 1)
        if not options:
            skipped.append(i)
            continue
        picks[i] = [item[1] for item in options]
        choice = options[0][1]["machine"]
        move(data, [i], choice, totals=totals)
        slots = options[0][2]
        proposed.append({"ids": [i], "machine": choice, "before": ""})
    # The full queue must remain stable outside the newly priced tail.
    from .changeover import group_new

    slots, grouped = group_new(data, totals, at, slots, proposed, picks)
    alternatives = []
    if suggestions:
        for oid in ids:
            if oid not in manual and oid in picks:
                item = alternative(data, totals, at, slots, oid)
                if item:
                    alternatives.append(item)
    return {
        "moves": proposed,
        "skipped": skipped,
        "diff": differences(baseline, slots),
        "previous": score(baseline, at),
        "next": score(slots, at),
        "recommendations": picks,
        **({"grouped": grouped} if grouped else {}),
        "alternatives": alternatives,
    }
