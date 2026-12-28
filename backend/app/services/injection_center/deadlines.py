"""Read-only break-even estimates for a fixed, independent machine queue."""

from collections import defaultdict
from datetime import datetime, timedelta
from math import ceil

from .delivery import _known
from .engine import advance, previous_run, working
from .pace import DAY, _local, _working_span
from .planning import queues

MINUTE = timedelta(minutes=1)
TICK = timedelta(microseconds=1)


def _finish_by(row):
    # Stock on the due date is still on time. Midnight the next day is not.
    return datetime.fromisoformat(row["due"]) - 2 * DAY - TICK


def _rewind(end, duration, holidays):
    """Inverse of advance for positive production spans, including 08:00 days off."""
    for start in holidays:  # descending
        if end <= start:
            continue
        if end - duration >= start + DAY:
            break
        end -= min(DAY, end - start)
    return end - duration


def _minutes(stamp):
    return stamp.isoformat(timespec="minutes")


def _windows(rows, spans, holidays):
    # Rewind from the most restrictive due date, not just the tail's due date.
    ready = None
    limits = {}
    for row in reversed(rows):
        oid = row["id"]
        deadline = _finish_by(row)
        if ready is None or deadline <= ready:
            limit, ready = oid, deadline
        if row["status"] == "生产中":
            return limits, (limit, ready)
        ready = _rewind(ready, spans[oid], holidays)
        limits[oid] = {"latest": _minutes(ready), "limit": limit}
    return limits, None


def _run(rows, start, left, spans, off, bound, evidence):
    """Only the running job's rate changes. All successors keep standard durations."""
    limit, finish_by = bound
    available = _working_span(start, finish_by, off) // MINUTE
    required = (left * 720 + available - 1) // available if available > 0 else None
    median = evidence["median"]
    best = max(s["qty"] for s in evidence["samples"])
    run = {
        "id": rows[0]["id"],
        "count": len(rows),
        "limit": limit,
        "required": required,
        "median": median,
        "best": best,
    }
    stock = defaultdict(dict)
    for key, rate in (("usual", median), ("best", best), ("goal", required)):
        if not rate:
            continue
        end = advance(start, ceil(left * 720 / rate), off)
        for index, row in enumerate(rows):
            oid = row["id"]
            if index:
                end = advance(end, spans[oid] / MINUTE, off)
            stock[oid][key] = (end + 3 * DAY).isoformat()
    return run, stock


def _span(slot, off):
    # Read actual setup + rounded machining time from the engine. Do not round
    # a fractional setup again, or count a shift break as time spent producing.
    return _working_span(
        datetime.fromisoformat(slot["prepare"]),
        datetime.fromisoformat(slot["end"]),
        off,
    )


def _excluded(data, groups, factory, slots, held):
    # Decide eligibility for every queue before examining moves. Either end
    # can be visited first, and an empty receiving machine is possible.
    skip = set(held)
    skip.update(x["machine"] for x in data.get("floorIssues", {}).values())
    owners = defaultdict(set)
    for mid, machine in data["machines"].items():
        if machine.get("stopped"):
            skip.add(mid)
        prior = previous_run(data, mid)
        if prior.get("tool"):
            owners[prior["tool"].upper()].add(mid)
        for row in groups.get(mid, ()):
            owners[row["tool"].upper()].add(mid)
            if not (
                _local(row, factory)
                and _known(row, slots.get(row["id"]))
                and row["status"] in ("已排", "生产中")
            ):
                skip.add(mid)
    for users in owners.values():
        if len(users) > 1:
            skip.update(users)
    return skip


def _tool_remains(data, mid, rows):
    # A move can create a new cross-machine dependency even when the verified
    # insertion itself fits. A later start could block the remaining user.
    tool = rows[-1]["tool"].upper()
    prior = previous_run(data, mid).get("tool")
    return (prior or "").upper() == tool or any(
        other["tool"].upper() == tool for other in rows[:-1]
    )


def guidance(data, factory, totals, slots, report, at, held, timings=None):
    """Separate from the formal plan, the handoff comparison and the move payload."""
    now = max(at, data["_asOf"].replace(second=0, microsecond=0))
    off = set(data["daysOff"])
    holidays = [
        datetime.fromisoformat(d) + timedelta(hours=8)
        for d in sorted(off, reverse=True)
    ]
    groups = queues(data, slots)
    skip = _excluded(data, groups, factory, slots, held)
    limits, runs, trials = {}, {}, {}
    for mid, rows in groups.items():
        if mid in skip:
            continue
        head = rows[0]["id"]
        try:
            spans = {r["id"]: _span(slots[r["id"]], off) for r in rows}
            windows, bound = _windows(rows, spans, holidays)
            limits.update(windows)
            evidence = report["lines"].get(head, {})
            if not (bound and evidence.get("median") and evidence.get("estimate")):
                continue
            start = working(max(now, datetime.fromisoformat(slots[head]["start"])), off)
            left = rows[0]["qty"] - totals.get(head, 0)
            run, stocks = _run(rows, start, left, spans, off, bound, evidence)
            runs[mid] = run
            for oid, values in stocks.items():
                limits.setdefault(oid, {}).update(values)
            # A verified move preserves every other start, setup and finish.
            # Only removing the tail leaves an independent continuous queue.
            tail = rows[-1]
            oid = tail["id"]
            if not timings or oid not in timings or oid == head:
                continue
            slot, following = timings[oid]
            if slot["machine"] in skip or _tool_remains(data, mid, rows):
                continue
            _, residual = _windows(rows[:-1], spans, holidays)
            after, shifted = _run(
                rows[:-1], start, left, spans, off, residual, evidence
            )
            deadline = _finish_by(tail)
            if following:
                deadline = min(deadline, datetime.fromisoformat(following))
            latest = _rewind(deadline, _span(slot, off), holidays)
            trials[oid] = {
                "run": after,
                "head": shifted[head],
                "latest": _minutes(latest),
                "stock": slot["stock"],
                "prepare": slot["prepare"],
            }
        except OverflowError:
            # Extreme historical dates cannot be rewound before the calendar.
            # This optional estimate must not prevent loading the board.
            continue
    return {"at": _minutes(now), "lines": limits, "runs": runs, "trials": trials}
