"""Compare two machine heads competing for one physical tool, without moving orders."""

from datetime import timedelta
from hashlib import sha256
from json import dumps

from . import handover
from .engine import (
    active_priorities,
    machine_ready,
    plan,
    priority_wait,
    require,
    scheduled,
    shared_heads,
)


def summary(data, totals, slots, at):
    heads = shared_heads(scheduled(data["orders"], totals))
    active = active_priorities(data, heads, totals, at)
    items = []
    for tool, pair in heads.items():
        if not all(slots[oid].get("prepare") for _, oid in pair):
            continue
        first, second = sorted(pair, key=lambda x: slots[x[1]]["prepare"])
        items.append(
            {
                "tool": tool,
                "first": first[1],
                "second": second[1],
                "reserved": tool in active,
            }
        )
    return sorted(items, key=lambda x: (not x["reserved"], x["tool"]))


def _known(s):
    return s["level"] == "可接" and not s["blocked"] and s.get("late") is not None


def _compare(view, before, after, protected):
    changed = []
    problems = set()
    late = [set(), set()]
    for oid, old in before.items():
        row, new = view["orders"][oid], after[oid]
        for i, slot in enumerate((old, new)):
            if _known(slot) and slot["late"]:
                late[i].add((row["owner"], row["bill"]))
        if old == new:
            continue
        if protected(row) or not (_known(old) and _known(new)):
            return None
        changed.append(
            {
                "id": oid,
                "before": old["stock"],
                "after": new["stock"],
                "late": old["late"],
                "nextLate": new["late"],
            }
        )
        if new["late"] > old["late"]:
            problems.add("会新增或加重迟交")
        if row.get("urgent") and new["end"] > old["end"]:
            problems.add("会推迟急单")

    # Put losses first when releasing a reservation. The initial viewport
    # should never hide a new late line below unchanged delivery outcomes.
    def impact(item):
        days = item["nextLate"] - item["late"]
        return (
            0 if days > 0 else 1 if days < 0 else 2,
            -abs(days),
            item["after"],
            item["id"],
        )

    changed.sort(key=impact)
    return {
        "before": len(late[0]),
        "after": len(late[1]),
        "changed": changed,
        "problem": "、".join(sorted(problems)),
        "improved": sum(x["nextLate"] < x["late"] for x in changed),
    }


def preview(state, factory, tool, at, slots, held):
    view, shots, totals, _pub = state
    orders = view["orders"]
    item = next(
        (s for s in summary(view, totals, slots, at) if s["tool"] == tool), None
    )
    require(item, "共模队首已变化，请刷新核对。", 409)
    a, b = (orders[item[k]] for k in ("first", "second"))
    machines = view["machines"]
    recorded = {s.line for s in shots}
    unsafe = set(held) | {x["machine"] for x in view.get("floorIssues", {}).values()}
    mounted = {handover.installed(view, m).get("tool") for m in machines}
    for oid, s in slots.items():
        if not _known(s):
            unsafe.add(orders[oid]["machine"])

    def protected(row):
        mid = row["machine"]
        return (
            mid in unsafe
            or row["owner"] != factory
            or row["status"] != "已排"
            or row.get("locked")
            or row.get("loan")
            or row.get("linked")
            or row.get("shipment")
            or row.get("inventoryReview")
            or row["id"] in recorded
            or totals.get(row["id"], 0)
            or row["tool"] in mounted
            or handover.installed(view, mid).get("tool")
        )

    result = dict(
        **item,
        at=at.isoformat(),
        firstEnd=slots[a["id"]]["end"],
        secondStart=slots[b["id"]]["prepare"],
    )
    if protected(a) or protected(b):
        return dict(
            **result,
            reason="涉及已上模、实报、锁定、在制、外发或待核任务，保留现有安排。",
        )

    def ordering(first, second):
        pair = [[r["machine"], r["id"]] for r in (first, second)]
        return {"pair": pair, "maxWait": max(0, priority_wait(view, pair, at))}

    def prefer(source, pair):
        rules = dict(source.get("toolPriority", {}))
        if pair:
            rules[tool] = pair
        else:
            rules.pop(tool, None)
        return {**source, "toolPriority": rules}

    now = max(at, view["_asOf"].replace(second=0, microsecond=0))

    def compare(source, pair, when, original=None):
        old = original if original is not None else plan(source, totals, when)
        new = plan(prefer(source, pair), totals, when)
        return _compare(view, old, new, protected)

    # A saved preference can be explicitly released. New preferences must
    # either improve late lines now or protect an otherwise identical plan.
    pair = None if item["reserved"] else ordering(b, a)
    delta = compare(view, pair, at, slots)
    if delta is None:
        return dict(**result, reason="关联机台存在受保护或时间未定的任务，不能调整。")
    result.update(comparison=delta)
    if not item["reserved"] and (not delta["improved"] or delta["problem"]):
        # Delay the leading machine's own earliest availability, never the
        # shared tool release or the entire production clock.
        mid = a["machine"]
        m = machines[mid]
        ready = machine_ready(view, mid, at)
        later = {**m, "available": (ready + timedelta(minutes=1)).isoformat()}
        delayed = {**view, "machines": {**machines, mid: later}}
        pair = ordering(a, b)
        pair["maxWait"] = max(0, priority_wait(delayed, pair["pair"], at))
        stress = compare(delayed, pair, at)
        if not stress or stress["problem"] or not stress["improved"]:
            return dict(
                **result,
                reason=delta["problem"] or "交换顺序无法减少迟交，建议保持原排期。",
            )
        result["stress"] = stress
        baseline = compare(view, pair, at, slots)
        if not baseline or baseline["changed"]:
            return dict(**result, reason="保护顺序会改变当前排期，请先核对。")
    if now != at:
        recheck = compare(view, pair, now)
        if not recheck or recheck["problem"]:
            return dict(**result, reason="从当前时间复算未通过，保留原排期。")
        result.update(recheck=recheck)
    result["priority"] = pair
    result["token"] = sha256(dumps(result, sort_keys=True).encode()).hexdigest()
    return result
