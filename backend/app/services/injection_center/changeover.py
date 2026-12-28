"""Shorten preparation only when the complete schedule confirms a real saving."""

from collections import defaultdict
from heapq import nsmallest
from itertools import groupby

from fastapi import HTTPException

from .delivery import _connected, _copy, _effect, _known
from .engine import move, plan, previous_run, require, respects_locks, transitions
from .planning import queues, replay

MAX_PROBES = 96
# Background suggestions are optional. Bound the work when many machines
# share the same physical molds and each probe must replay the full plant.
MAX_PROBE_ROWS = 12000


def _recipe(row):
    # A missing color isn't evidence for joining two runs. Keep process notes
    # separate even on the same mold and don't fold similar material names.
    return tuple(
        str(row.get(k) or "").strip()
        for k in ("material", "color", "powder", "note", "special")
    )


def _ready(row, slots, totals):
    oid = row["id"]
    return (
        row["status"] == "已排"
        and not row.get("locked")
        and not row.get("urgent")
        and oid not in totals
        and _known(row, slots.get(oid))
        and bool(_recipe(row)[1])
    )


def _measure(diff, key):
    slots = [d[key] for d in diff]
    return {
        "molds": sum("转模" in s["change"] for s in slots),
        "colors": sum("转色" in s["change"] for s in slots),
        "minutes": round(sum(s["setup"] for s in slots), 2),
    }


def _saving(orders, baseline, candidate, allowed=None, protected=()):
    diff = _effect(orders, baseline, candidate)
    if not diff:
        return None
    for d in diff:
        oid = d["id"]
        old, new = d["old"], d["new"]
        if (
            (allowed is not None and oid not in allowed)
            or oid in protected
            or new["late"] > old["late"]
            or (
                orders[oid].get("urgent")
                and (new["end"] > old["end"] or new["prepare"] > old["prepare"])
            )
        ):
            return None
    old, new = _measure(diff, "old"), _measure(diff, "new")
    molds = old["molds"] - new["molds"]
    colors = old["colors"] - new["colors"]
    saved = round(old["minutes"] - new["minutes"], 2)
    if min(molds, colors) < 0 or molds + colors == 0 or saved <= 0:
        return None
    return {
        "molds": molds,
        "colors": colors,
        "minutes": saved,
        "before": old,
        "after": new,
        "pushed": sum(d["new"]["end"] > d["old"]["end"] for d in diff),
        "diff": diff,
    }


def _now(data, at):
    now = data.get("_asOf")
    if data.get("anchor") and now:
        live = now.replace(second=0, microsecond=0)
        if live > at:
            return live
    return None


def _grouped(block, previous):
    # A fresh pair can already save a setup by continuing the queue's last run.
    # Preserve original order within every recipe and physical tool.
    batches = defaultdict(lambda: defaultdict(list))
    for r in block:
        batches[_recipe(r)][r["tool"]].append(r)
    current = _recipe(previous) if previous else None
    previous_tool = previous.get("tool") if previous else None
    return [
        r
        for recipe in sorted(batches, key=lambda key: key != current)
        for tool in sorted(batches[recipe], key=lambda key: key != previous_tool)
        for r in batches[recipe][tool]
    ]


def group_new(data, totals, at, slots, proposed, picks):
    """Only permute equal-due fresh automatic tails. Keep every previous slot and manual choice."""
    if len(picks) < 2:
        return slots, None

    eligible = {i for i in picks if _ready(data["orders"][i], slots, totals)}

    def priority(r):
        if r["id"] in eligible:
            return r["due"]
        return None

    replace = {}
    for queue in queues(data, slots).values():
        previous = None
        for due, items in groupby(queue, key=priority):
            block = list(items)
            grouped = _grouped(block, previous) if due and len(block) > 1 else block
            previous = grouped[-1]
            for old, new in zip(block, grouped, strict=True):
                if old["id"] != new["id"]:
                    replace[old["id"]] = new["id"]
    if not replace:
        return slots, None
    view = _copy(data)
    for old, new in replace.items():
        view["orders"][new]["rank"] = data["orders"][old]["rank"]
    candidate = plan(view, totals, at)
    saving = _saving(view["orders"], slots, candidate, allowed=eligible)
    if not saving:
        return slots, None
    live = _now(data, at)
    if live and not _saving(
        view["orders"],
        plan(data, totals, live),
        plan(view, totals, live),
        allowed=eligible,
    ):
        return slots, None
    for i, step in enumerate(proposed):
        if len(step["ids"]) == 1 and step["ids"][0] in replace:
            proposed[i] = {**step, "ids": [replace[step["ids"][0]]]}
    for oid in replace:
        data["orders"][oid]["rank"] = view["orders"][oid]["rank"]
    for oid in picks:
        if slots[oid] != candidate[oid]:
            picks[oid] = [
                {
                    "machine": candidate[oid]["machine"],
                    "reason": "同料同色连排",
                    "slot": candidate[oid],
                }
            ]
    return candidate, {k: saving[k] for k in ("minutes", "molds", "colors")}


def _pairs(by_machine, totals, slots, selected, protected, neighbors):
    pairs = defaultdict(list)
    for mid, queue in by_machine.items():
        for row in queue:
            oid = row["id"]
            if oid in protected or not _ready(row, slots, totals):
                continue
            recipe = _recipe(row)
            pairs[0, row["tool"], recipe].append(row)
            pairs[1, mid, recipe].append(row)
    # Favor an uninterrupted run on the very same tool, then same-color
    # runs on the same station. Only move a line from the selected order.
    seen = set()
    for (kind, _, _), group in sorted(pairs.items()):
        if len(group) < 2:
            continue
        for j, r in enumerate(group):
            oid = r["id"]
            if selected is not None and oid not in selected:
                continue
            for mate in group[max(0, j - 2) : j] + group[j + 1 : j + 3]:
                other = mate["id"]
                if other in neighbors[oid] or (kind == 1 and r["tool"] == mate["tool"]):
                    continue
                mid = mate["machine"]
                for before in (neighbors[other][1], other):
                    step = oid, mid, before
                    if step not in seen:
                        seen.add(step)
                        yield oid, mid, before, other


def _shortlist(view, totals, slots, selected, protected):
    """Rank possible joins by the few transitions they touch, not by mold code.

    The estimate is for ordering the search only. Shared-tool availability,
    deadlines and the actual saving are evaluated by the full scheduling engine.
    """
    orders = view["orders"]
    by_machine = queues(view, slots)
    neighbors = {}
    for mid, queue in by_machine.items():
        installed = view.get("mounted", {}).get(mid, view["machines"][mid])
        if installed.get("tool") == queue[0]["tool"]:
            protected.add(queue[0]["id"])
        for j, row in enumerate(queue):
            neighbors[row["id"]] = (
                queue[j - 1]["id"] if j else "",
                queue[j + 1]["id"] if j + 1 < len(queue) else "",
            )
    order = {oid: i for i, oid in enumerate(slots)}

    def cost(left, right, mid):
        if not right:
            return 0
        previous = orders[left] if left else previous_run(view, mid)
        return transitions(view, orders[right], previous)[0]

    def priority(step):
        oid, mid, before, mate = step
        source = orders[oid]["machine"]
        left, right = neighbors[oid]
        prior = neighbors[before][0] if before else mate
        removed = (
            cost(left, oid, source)
            + cost(oid, right, source)
            - cost(left, right, source)
        )
        added = (
            cost(prior, oid, mid) + cost(oid, before, mid) - cost(prior, before, mid)
        )
        # Prefer staying on the same machine and disturbing fewer later jobs.
        return round(added - removed, 2), source != mid, -min(order[oid], order[mate])

    candidates = _pairs(by_machine, totals, slots, selected, protected, neighbors)
    return nsmallest(MAX_PROBES + 1, candidates, key=priority)


def suggest(data, totals, at, ids=None, moves=None):
    """One optional move. Recompute all affected machines at both time bases."""
    if ids is not None:
        require(
            isinstance(ids, list)
            and 0 < len(ids) <= 2000
            and all(isinstance(i, str) and i in data["orders"] for i in ids)
            and len(set(ids)) == len(ids),
            "请选择本厂有效的生产明细",
        )
    view = _copy(data)
    if moves is not None:
        replay(view, totals, moves)
    orders = view["orders"]
    slots = plan(view, totals, at)
    base = plan(data, totals, at) if moves else slots
    require(respects_locks(orders, base, slots), "试排会占用锁定或在制任务的时间")
    # A ledger total of zero is still a confirmed report, including corrections.
    protected = {i for i in slots if i in totals}
    protected.update(
        s.get("line") for s in view.get("mounted", {}).values() if s.get("tool")
    )
    checks = _shortlist(
        view, totals, slots, set(ids) if ids is not None else None, protected
    )
    result = {
        "at": at.isoformat(),
        "checked": 0,
        "partial": len(checks) > MAX_PROBES,
        "option": None,
    }
    if not checks:
        return result
    now = _now(view, at)
    live = plan(view, totals, now) if now else None
    graph = _connected(view, slots)

    def evaluate(step, relevant=None):
        oid, mid, before, mate = step
        same_tool = orders[mate]["tool"] == orders[oid]["tool"]
        second = mate if before == mate else oid
        trial = _copy(view, relevant)
        try:
            move(trial, [oid], mid, before, totals=totals)
        except HTTPException:
            return None

        def check(prior, time):
            baseline = (
                prior
                if relevant is None
                else {i: prior[i] for i in relevant if i in prior}
            )
            new = plan(trial, totals, time)
            # An intervening use on another machine can require a remount
            # despite adjacency on this machine. Verify the actual transition.
            transition = new.get(second, {}).get("change")
            if transition != ("续啤" if same_tool else "转模"):
                return None
            if time == at and not respects_locks(trial["orders"], base, new):
                return None
            return _saving(trial["orders"], baseline, new, protected=protected)

        saving = check(slots, at)
        if not saving:
            return None
        current = None
        if now:
            current = check(live, now)
            if not current:
                return None
        return {
            **saving,
            "partner": mate,
            "sameTool": same_tool,
            "move": {"ids": [oid], "machine": mid, "before": before},
            "recheck": {
                "at": now.isoformat(),
                "minutes": current["minutes"],
                "pushed": current["pushed"],
            }
            if now
            else None,
        }

    best = None
    remaining = MAX_PROBE_ROWS
    for step in checks[:MAX_PROBES]:
        oid, mid, _, _ = step
        relevant = graph[orders[oid]["machine"]] | graph[mid]
        if len(relevant) > remaining and result["checked"]:
            result["partial"] = True
            break
        remaining -= len(relevant)
        result["checked"] += 1
        option = evaluate(step, relevant)
        if not option:
            continue
        current = option.get("recheck") or option
        rank = (
            -min(option["minutes"], current["minutes"]),
            -option["molds"],
            -option["colors"],
            max(option["pushed"], current["pushed"]),
            len(option["diff"]),
            mid != orders[oid]["machine"],
        )
        if best is None or rank < best[0]:
            best = rank, step
    if best:
        result["option"] = evaluate(best[1])
    return result
