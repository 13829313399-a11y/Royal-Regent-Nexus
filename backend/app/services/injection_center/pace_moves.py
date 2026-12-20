"""A pace warning may offer one independently reversible, single-line draft move."""

from datetime import datetime, timedelta
from math import ceil
from typing import NamedTuple

from fastapi import HTTPException

from .delivery import _connected, _copy, _known
from .engine import fit, move, ordered, plan, require, respects_locks, working
from .handover import installed
from .planning import queues


class Schedule(NamedTuple):
    data: dict
    at: datetime
    slots: dict


# No search limit ever relaxes the validation of the selected position.
MAX_PROBES = 128
MAX_PROBE_ROWS = 12000
MAX_REPLAY_ROWS = 4800


def unchanged(orders, old, new, oid):
    return unchanged_others(orders, old, new, {oid})


def unchanged_others(orders, old, new, moved):
    """Only unused slack may vary. In particular, an earlier/later setup is a change."""
    if old.keys() != new.keys() or not respects_locks(orders, old, new):
        return False
    return all(
        i in moved
        or slot == new[i]
        or {k: v for k, v in slot.items() if k != "idle"}
        == {k: v for k, v in new[i].items() if k != "idle"}
        for i, slot in old.items()
    )


def _cases(standard, forecast, current, totals):
    """Compare equal origins, including both now and any frozen calendar anchor."""
    yield forecast
    yield current
    yield standard
    now = current.data["_asOf"].replace(second=0, microsecond=0)
    if now != current.at:
        yield Schedule(current.data, now, plan(current.data, totals, now))
    # Preserve actual machine availability for the live pass, including
    # the floor derived from completions since the last shift.
    live = {**current.data, "orders": forecast.data["orders"]}
    for at in sorted({now, current.at}):
        yield Schedule(live, at, plan(live, totals, at))


def _candidate(schedule, totals, oid, mid, before, scope=None):
    view, at, baseline = schedule
    trial = _copy(view, scope)
    try:
        move(trial, [oid], mid, before, totals=totals)
    except HTTPException as error:
        if error.status_code != 422:
            raise
        return None
    slots = plan(trial, totals, at)
    if scope is not None:
        baseline = {i: baseline[i] for i in scope if i in baseline}
    row = trial["orders"][oid]
    if (
        not _known(row, slots.get(oid))
        or slots[oid]["late"] != 0
        or not unchanged(trial["orders"], baseline, slots, oid)
    ):
        return None
    return slots[oid]


def _openings(forecast, by_machine, unavailable):
    """Index free tails and real gaps once, without testing any new order yet."""
    data, at, slots = forecast
    result = []
    for mid, machine in data["machines"].items():
        if mid in unavailable or machine.get("stopped"):
            continue
        ready = max(at, data.get("_startAt", {}).get(mid, at))
        if machine.get("available"):
            ready = max(ready, datetime.fromisoformat(machine["available"]))
        openings = []
        for r in by_machine.get(mid, ()):
            slot = slots[r["id"]]
            if not _known(r, slot):
                break
            if r.get("locked") or r["status"] == "生产中":
                openings.clear()
            elif slot["idle"] > 0:
                openings.append((ready, mid, r["id"], slot["idle"]))
            ready = datetime.fromisoformat(slot["end"])
        else:
            result.extend(openings)
            result.append((ready, mid, "", None))
    return sorted(result)


def _positions_for(row, data, openings):
    """Cheap lower bounds only. A gap still needs to fit setup and days off."""
    duration = ceil(row["qty"] * 1440 / row["target"])
    due = datetime.fromisoformat(row["due"])
    # Even without preparation or days off, production plus the three-day
    # stock lag must end before midnight after the due date.
    minimum = timedelta(days=2, minutes=duration)
    for ready, mid, before, gap in openings:
        if due - ready <= minimum:
            break
        if mid == row["machine"] or (gap is not None and gap < duration):
            continue
        if fit(data, row, data["machines"][mid])["level"] == "可接":
            yield mid, before


def _blocked(data, slots, lines, held):
    unavailable = set(held)
    unavailable.update(item["machine"] for item in data.get("floorIssues", {}).values())
    for oid, slot in slots.items():
        row = data["orders"][oid]
        if not _known(row, slot) or (
            row["status"] == "生产中" and not lines.get(oid, {}).get("median")
        ):
            unavailable.add(row["machine"])
    return unavailable


def suggest(current, standard, forecast, totals, lines, held, *, timings=None):
    """Compute independent options. Applying any one invalidates the whole snapshot."""
    data, _, slots = current
    orders = data["orders"]
    candidates = [
        orders[oid]
        for oid, item in lines.items()
        if item.get("estimate", {}).get("warning")
        and item["estimate"]["afterRun"]
        and oid not in totals
        and orders[oid]["status"] == "已排"
        and not orders[oid].get("locked")
        and _known(orders[oid], slots.get(oid))
    ]
    if not candidates:
        return
    unavailable = _blocked(data, slots, lines, held)
    mounts = [installed(data, mid) for mid in data["machines"]]
    mounted = {(state.get("tool") or "").upper() for state in mounts}
    mounted_ids = {state.get("line") for state in mounts}
    by_machine = queues(data, slots)
    openings = _openings(forecast, by_machine, unavailable)
    if not openings:
        return
    components = _connected(data, slots)
    cases = list(_cases(standard, forecast, current, totals))
    checked = work = replays = 0
    tails = {q[-1]["id"] for q in by_machine.values() if q}

    def priority(r):
        # A tail is less likely to affect a follower. Prefer it on tied dates.
        return r["due"], r["id"] not in tails, r["machine"], r["rank"], r["id"]

    for row in sorted(candidates, key=priority):
        oid, source = row["id"], row["machine"]
        if (
            source in unavailable
            or row["tool"].upper() in mounted
            or oid in mounted_ids
        ):
            continue
        options = []
        for mid, before in _positions_for(row, data, openings):
            scope = components[source] | components[mid]
            if checked and (
                checked >= MAX_PROBES or work + len(scope) > MAX_PROBE_ROWS
            ):
                break
            checked += 1
            work += len(scope)
            slot = _candidate(forecast, totals, oid, mid, before, scope)
            if slot:
                options.append((slot["stock"], slot["setup"], mid, before))
        for _, _, mid, before in sorted(options):
            # A local screen is not proof. Replay all machines, including
            # any other users of a physical tool, in every scenario.
            if replays and replays + len(orders) > MAX_REPLAY_ROWS:
                return
            replays += len(orders)
            results = []
            for case in cases:
                result = _candidate(case, totals, oid, mid, before)
                if not result:
                    break
                results.append(result)
            else:
                position = [r["id"] for r in by_machine.get(mid, [])]
                index = position.index(before) if before else len(position)
                selected = results[0]
                # Show times at the same handoff as the warning. Quote the
                # latest stock day and only savings supported by every pass.
                saving = min(
                    case.slots[oid]["setup"] - result["setup"]
                    for case, result in zip(cases, results, strict=True)
                )
                lines[oid]["suggestion"] = {
                    "machine": mid,
                    "before": before,
                    "after": position[index - 1] if index else "",
                    "start": selected["start"],
                    "end": selected["end"],
                    "stock": max(result["stock"][:10] for result in results),
                    "change": selected["change"],
                    "setup": selected["setup"],
                    "saved": round(saving, 2),
                }
                # Keep the handoff offer stable for the apply/recheck protocol.
                # The final replay uses recent production at max(now, anchor).
                if timings is not None:
                    timings[oid] = (
                        results[-1],
                        cases[-1].slots[before]["prepare"] if before else None,
                    )
                break
        if checked >= MAX_PROBES or work >= MAX_PROBE_ROWS:
            return


def projection(data, totals, cutoff, rates):
    """Only evidenced run rates differ between the two handoff schedules."""
    orders = data["orders"]
    starts = dict(data.get("_startAt", {}))
    changed = orders.copy()
    resume = working(cutoff, set(data["daysOff"]))
    for oid, rate in rates.items():
        row = orders[oid]
        # completed_runs advances the machine to the time of reading a board.
        # This scenario is explicitly as of the close, not the time of reading.
        starts[row["machine"]] = resume
        changed[oid] = {**row, "target": rate * 2}
    base = {**data, "_startAt": starts}
    revised = {**base, "orders": changed}
    return (
        Schedule(base, cutoff, plan(base, totals, cutoff)),
        Schedule(revised, cutoff, plan(revised, totals, cutoff)),
    )


def snapshot(view):
    # A move edits the line and the destination ranks in place.
    return {**_copy(view), "runAfter": view.get("runAfter", {}).copy()}


def remember(prior, data, request, actor):
    """Only the latest draft mutation is undoable. Retain sparse ranks exactly."""
    oid = request["id"]
    orders = prior["orders"]
    source = orders[oid]["machine"]
    queue = [r["id"] for r in ordered(orders) if r.get("machine") == source]
    pos = queue.index(oid) + 1
    return {
        "actor": actor,
        "stock": request["suggestion"]["stock"],
        "catalog": request["catalogVersion"],
        "through": request["through"],
        "before": queue[pos] if pos < len(queue) else "",
        "runAfter": prior["runAfter"].get(oid),
        "ranks": {
            i: r["rank"]
            for i, r in orders.items()
            if r.get("machine") == source
            or r.get("rank") != data["orders"][i].get("rank")
        },
    }


def restore_positions(data, oid, restore):
    for i, rank in restore["ranks"].items():
        data["orders"][i]["rank"] = rank
    cutoffs = data.setdefault("runAfter", {})
    if restore["runAfter"] is None:
        cutoffs.pop(oid, None)
    else:
        cutoffs[oid] = restore["runAfter"]


def verify(oid, report, before, after, totals, at, undo):
    verify_group({oid}, report, before, after, totals, at, undo)


def scenarios(view, totals, at, report, slots=None):
    cutoff = datetime.fromisoformat(report["through"])
    rates = {i: r["median"] for i, r in report["lines"].items() if r.get("median")}
    return _cases(
        *projection(view, totals, cutoff, rates),
        Schedule(view, at, slots if slots is not None else plan(view, totals, at)),
        totals,
    )


def verify_group(moved, report, before, after, totals, at, undo):
    """Check the actual persisted queue, not just the simulation's working copy."""
    for old, new in zip(
        scenarios(before, totals, at, report),
        scenarios(after, totals, at, report),
        strict=True,
    ):
        require(
            all(
                _known(after["orders"][oid], new.slots.get(oid))
                and (undo or not new.slots[oid]["late"])
                for oid in moved
            )
            and unchanged_others(after["orders"], old.slots, new.slots, moved),
            "排期时间已变化，不能保证其他订单不受影响。请刷新核对。",
            409,
        )
