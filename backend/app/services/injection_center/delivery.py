"""Read-only, single-move comparisons for one bill on the active trial."""

from collections import defaultdict, deque

from fastapi import HTTPException

from .engine import (
    HOLD,
    differences,
    fit,
    move,
    plan,
    previous_run,
    require,
    respects_locks,
)
from .planning import queues, replay

# Bound interactive work on a full plant. The UI states when this is a sample.
MAX_PROBES = 128


def _copy(data, ids=None):
    # Engine moves replace their derived evidence maps and edit order fields.
    orders = data["orders"]
    return {
        **data,
        "orders": {i: orders[i].copy() for i in (orders if ids is None else ids)},
    }


def _connected(data, slots):
    """Queues interact via a physical mold, including a preceding run's time floor."""
    jobs, tools, users = defaultdict(set), defaultdict(set), defaultdict(set)
    for i, row in data["orders"].items():
        mid = row.get("machine")
        if mid:
            # Keep held and detached rows for move's rank and lock checks.
            jobs[mid].add(i)
            if i in slots:
                tools[mid].add(row["tool"].upper())
    for mid in data["machines"]:
        if previous := previous_run(data, mid).get("tool"):
            tools[mid].add(previous.upper())
        for tool in tools[mid]:
            users[tool].add(mid)
    connected = {}
    for mid in data["machines"]:
        if mid in connected:
            continue
        pending, visited, ids = [mid], set(), set()
        while pending:
            machine = pending.pop()
            if machine in visited:
                continue
            visited.add(machine)
            ids.update(jobs[machine])
            for tool in tools[machine]:
                pending.extend(users.pop(tool, ()))
        connected.update(dict.fromkeys(visited, frozenset(ids)))
    return connected


def _known(row, slot):
    return (
        slot is not None
        and slot["level"] == "可接"
        and not slot["blocked"]
        and slot.get("late") is not None
        and bool(row.get("material"))
        and not row.get("missingMaster")
    )


def _score(ids, slots):
    late = [slots[i]["late"] for i in ids if slots[i]["late"]]
    return max(late, default=0), len(late), sum(late)


def _positions(data, by_machine, slots, row):
    """Consider earlier positions on this station and all other compatible queues."""
    positions = []
    for mid, machine in data["machines"].items():
        if fit(data, row, machine)["level"] != "可接":
            continue
        queue = by_machine.get(mid, [])
        start = max(
            (
                i + 1
                for i, r in enumerate(queue)
                if r.get("locked") or r["status"] == "生产中"
            ),
            default=0,
        )
        for i in range(start, len(queue) + 1):
            anchor = queue[i]["id"] if i < len(queue) else ""
            if anchor == row["id"]:
                break
            previous = slots[queue[i - 1]["id"]] if i else None
            if previous and previous["blocked"]:
                continue
            available = (
                previous["end"] if previous else (machine.get("available") or "")
            )
            positions.append((available, bool(anchor), mid, anchor))
    for _, _, mid, anchor in sorted(positions):
        yield mid, anchor


def _probes(data, slots, rows):
    # Rotate between late tasks, so a long queue cannot monopolize the search.
    by_machine = queues(data, slots)
    pool = deque((r["id"], _positions(data, by_machine, slots, r)) for r in rows)
    while pool:
        oid, candidates = pool.popleft()
        pos = next(candidates, None)
        if pos is not None:
            yield oid, *pos
            pool.append((oid, candidates))


def _effect(orders, baseline, proposal):
    if not respects_locks(orders, baseline, proposal):
        return None
    diff = differences(baseline, proposal)
    # An unknown date is never counted as on-time or as an improvement.
    if any(
        not _known(orders[d["id"]], d["old"]) or not _known(orders[d["id"]], d["new"])
        for d in diff
    ):
        return None
    return diff


def compare(data, totals, at, ids, moves):
    """Return alternatives only. Applying one still goes through normal trial and save."""
    orders = data["orders"]
    require(
        isinstance(ids, list)
        and 0 < len(ids) <= 2000
        and all(isinstance(i, str) and i in orders for i in ids)
        and len(set(ids)) == len(ids),
        "请选择本厂有效的生产明细",
    )
    group = {(orders[i]["owner"], orders[i]["bill"]) for i in ids}
    require(len(group) == 1, "请每次比较同一张订单")
    require(all(totals.get(i, 0) < orders[i]["qty"] for i in ids), "请重新核对未完明细")
    original = plan(data, totals, at)
    view = _copy(data)
    replay(view, totals, moves)
    slots = plan(view, totals, at) if moves else original
    require(
        respects_locks(view["orders"], original, slots),
        "试排会占用锁定或在制任务的时间",
    )
    orders = view["orders"]
    bill = {
        i
        for i, r in orders.items()
        if (r["owner"], r["bill"]) in group
        and r["status"] != "已归档"
        and totals.get(i, 0) < r["qty"]
    }
    known = {i for i in bill if _known(orders[i], slots.get(i))}
    before = _score(known, slots)
    # Re-evaluate historical anchors using the same confirmed balances and
    # Shanghai clock. Never overwrite the calendar or the official projection.
    now = data.get("_asOf")
    current_slots = None
    recheck = None
    if now:
        now = now.replace(second=0, microsecond=0)
    if data.get("anchor") and now and at < now:
        current_slots = plan(view, totals, now)
        measured = {i for i in bill if _known(orders[i], current_slots.get(i))}
        present = _score(measured, current_slots)
        recheck = {
            "at": now.isoformat(),
            "worst": present[0],
            "late": present[1],
            "unknown": len(bill - measured),
        }
    rows = sorted(
        (
            orders[i]
            for i in ids
            if i in known
            and slots[i]["late"]
            and not orders[i].get("locked")
            and orders[i]["status"] not in HOLD | {"生产中"}
        ),
        key=lambda r: (-slots[r["id"]]["late"], r["due"], r["mold"], r["id"]),
    )
    components = _connected(view, slots)

    def evaluate(oid, mid, anchor, relevant=None):
        candidate = _copy(view, relevant)
        try:
            move(candidate, [oid], mid, anchor, totals=totals)
        except HTTPException:
            return None

        def simulate(time, baseline):
            new = plan(candidate, totals, time)
            old = (
                baseline
                if relevant is None
                else {i: baseline[i] for i in relevant if i in baseline}
            )
            return new, _effect(candidate["orders"], old, new)

        after, diff = simulate(at, slots)
        if not diff or not respects_locks(candidate["orders"], original, after):
            return None
        if after[oid]["late"] >= slots[oid]["late"]:
            return None
        result = _score(known, slots | after)
        if result >= before:
            return None
        revised = None
        live_score = result
        live_diff = []
        if current_slots is not None:
            live, live_diff = simulate(now, current_slots)
            if live_diff is None:
                return None
            live_score = _score(measured, current_slots | live)
            if live_score > present:
                return None
            revised = {
                "worst": live_score[0],
                "late": live_score[1],
                "changes": [
                    {
                        "id": d["id"],
                        "before": d["old"]["late"],
                        "after": d["new"]["late"],
                    }
                    for d in live_diff
                    if d["old"]["late"] != d["new"]["late"]
                ],
            }
        losses = [
            d["new"]["late"] - d["old"]["late"]
            for d in diff + live_diff
            if d["new"]["late"] > d["old"]["late"]
        ]
        pushed = sum(d["new"]["end"] > d["old"]["end"] for d in diff)
        cost = (result, live_score, len(losses), sum(losses), pushed, len(diff))
        return cost, {
            "type": "tradeoff" if losses else "steady",
            "move": {"ids": [oid], "machine": mid, "before": anchor},
            "worst": result[0],
            "late": result[1],
            "recheck": revised,
            "diff": diff,
        }

    best = {}
    checked, partial = 0, False
    for oid, mid, anchor in _probes(view, slots, rows):
        if checked == MAX_PROBES:
            partial = True
            break
        checked += 1
        relevant = components[orders[oid]["machine"]] | components[mid]
        option = evaluate(oid, mid, anchor, relevant)
        if option is not None:
            key = option[1]["type"]
            if key not in best or option[0] < best[key][0]:
                best[key] = option

    # Re-run both finalists over the whole factory. Never present a faster
    # approximation as an actionable diff, even if the engine gains new rules.
    for key, (_, choice) in list(best.items()):
        step = choice["move"]
        check = evaluate(step["ids"][0], step["machine"], step["before"])
        if check is None or check[1]["type"] != key:
            del best[key]
        else:
            best[key] = check
    if (
        "steady" in best
        and "tradeoff" in best
        and best["steady"][0] <= best["tradeoff"][0]
    ):
        del best["tradeoff"]
    options = [best[k][1] for k in ("steady", "tradeoff") if k in best]
    return {
        "at": at.isoformat(),
        "checked": checked,
        "partial": partial,
        "eligible": len(rows),
        "unknown": len(bill - known),
        "worst": before[0],
        "late": before[1],
        "recheck": recheck,
        "options": options,
    }
