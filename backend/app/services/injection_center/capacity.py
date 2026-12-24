"""Read-only shift comparisons. A rate is never a plan parameter or device signal."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.models.injection_center import Change

from . import pace
from .engine import INTERRUPTIONS
from .schedule_history import last_clear

HISTORY = timedelta(days=14)
WEEK = timedelta(days=7)


def _events(db, factory, data, first, cutoff, net):
    """Only field facts interrupt historical time. Closing an issue doesn't erase it."""
    station, line = set(), set()
    paused, stopped = {}, {}
    moves = defaultdict(list)
    query = (
        select(Change.kind, Change.stamp, Change.details)
        .where(
            Change.factory == factory,
            Change.version > last_clear(factory),
            Change.kind.in_(("handover", "resolve", "status", "machine", "move")),
            Change.stamp >= first.isoformat(timespec="minutes"),
        )
        .order_by(Change.version)
        .execution_options(yield_per=200)
    )

    def mark(target, key, start, end):
        if start >= end or start >= cutoff:
            return
        at = max(first, pace._shift_start(start))
        while at < min(cutoff, end):
            target.add((key, at))
            at += pace.SHIFT

    def feedback(issue, end):
        if not issue.get("stamp") or not issue.get("machine"):
            return
        at = datetime.fromisoformat(issue["stamp"])
        if issue.get("line") and issue.get("category") != "机台故障":
            mark(line, issue["line"], at, end)
        else:
            mark(station, issue["machine"], at, end)

    for issue in data.get("floorIssues", {}).values():
        feedback(issue, cutoff)
    for kind, stamp, event in db.execute(query):
        time = datetime.fromisoformat(stamp)
        if kind == "resolve":
            feedback(event["alert"], time)
            continue
        # A stop/resume in the currently open shift can also end a halt
        # which began before the first shift shown in the comparison.
        if (
            kind == "handover"
            and event["operation"] in ("up", "down")
            and time < cutoff
        ):
            start = pace._shift_start(time)
            if event["operation"] == "down" or time > start:
                station.add((event["machine"], start))
        if kind == "status":
            for oid in event.get("ids", []):
                old = (event.get("old", {}).get(oid) or [""])[0]
                if old in INTERRUPTIONS:
                    mark(line, oid, paused.pop(oid, first), time)
                if event.get("status") in INTERRUPTIONS:
                    paused[oid] = time
        if kind == "move":
            for move in event.get("moves", []):
                for oid in move["ids"]:
                    prior = (event.get("before", {}).get(oid) or [None])[0]
                    if oid in net and prior != move["machine"]:
                        moves[oid].append((time, prior, move["machine"]))
        if kind == "machine":
            before, after = event.get("before") or {}, event.get("after") or {}
            mid = after["id"]
            if before and before.get("tool") != after.get("tool") and time < cutoff:
                station.add((mid, pace._shift_start(time)))
            if before.get("stopped"):
                mark(station, mid, stopped.pop(mid, first), time)
            if after.get("stopped"):
                stopped[mid] = time
    for mid, machine in data["machines"].items():
        if machine.get("stopped"):
            mark(station, mid, stopped.get(mid, first), cutoff)
    for oid, row in data["orders"].items():
        if row["status"] in INTERRUPTIONS:
            mark(line, oid, paused.get(oid, first), cutoff)
    return station, line, moves


def _period(samples):
    values = [s["qty"] for s in samples]
    return {"count": len(values), "median": pace.stable_rate(values)}


def _ledger(factory, data, shots, cutoff, first):
    """Corrections belong to their original production day, not the entry date."""
    net = defaultdict(Counter)
    external = set()
    opening = Counter()
    for shot in shots:
        if shot.line not in data["orders"]:
            continue
        if shot.factory != factory or shot.shift not in ("白班", "夜班"):
            external.add(shot.line)
            continue
        start = datetime.fromisoformat(shot.day) + timedelta(
            hours=8 if shot.shift == "白班" else 20
        )
        if start < first:
            opening[shot.line] += shot.qty
        elif start < cutoff:
            net[shot.line][start] += shot.qty
    return net, opening, external


def _history(db, factory, pub, cutoff, orders, net, moves):
    # A later draft move or reissue must not move past actuals to today's
    # station. A second job with output also occupies its original machine,
    # even if it cannot contribute a full-shift sample of its own.
    assignments = {}
    locations = defaultdict(set)

    def collect(release):
        positions = assignments[release.version] = {}
        times = {}
        for row in release.rows:
            oid = row["id"]
            if oid not in net:
                continue
            positions[oid] = (row["machine"], row["tool"])
            if pace._same({**orders[oid], "machine": row["machine"]}, row):
                times[oid] = (row.get("start"), row.get("end"))
        return times

    windows = (
        pace.release_windows(db, factory, pub, cutoff, HISTORY, collect) if pub else []
    )
    for w in windows:
        if w.stamp >= w.end:
            continue
        for oid, position in assignments.pop(w.version).items():
            for start, qty in net[oid].items():
                if qty > 0 and w.stamp < start + pace.SHIFT and start < w.end:
                    locations[oid, start].add(position)
    # The temporary runStations map is tied to the time of entry and
    # cleared on publication. A late correction cannot relocate a past run.
    # Reconstruct actual station changes against the production interval.
    for oid, changes in moves.items():
        tool = orders[oid]["tool"]
        for start, qty in net[oid].items():
            if qty <= 0:
                continue
            mid = changes[0][1]
            for at, before, after in changes:
                if at >= start + pace.SHIFT:
                    break
                if at > start and before:
                    locations[oid, start].add((before, tool))
                mid = after
            if mid:
                locations[oid, start].add((mid, tool))
    stations, tools = {}, {}
    mixed = set()
    observed = {}
    for oid, shifts in net.items():
        for start, qty in shifts.items():
            if qty <= 0:
                continue
            key = (oid, start)
            places = locations[key]
            if not places:
                places.add((orders[oid].get("machine"), orders[oid].get("tool")))
            if len(places) > 1:
                mixed.add(key)
            for mid, tool in places:
                observed[key] = mid
                for index, code in ((stations, mid), (tools, (tool or "").upper())):
                    if not code:
                        continue
                    prior = index.setdefault((code, start), key)
                    if prior != key:
                        mixed.update((prior, key))
    return windows, observed, mixed


def report(db, factory, data, shots, pub, shift):
    cutoff = datetime.fromisoformat(shift["day"]) + timedelta(
        hours=20 if shift["shift"] == "白班" else 32
    )
    first, second = cutoff - HISTORY, cutoff - WEEK
    omitted = Counter()
    result = {"through": cutoff.isoformat(), "groups": [], "omitted": omitted}
    orders = data["orders"]
    net, opening, external = _ledger(factory, data, shots, cutoff, first)
    if not net:
        return result
    tracked = {
        oid: orders[oid]
        for oid in net.keys() - external
        if orders[oid].get("owner") == factory
        and not any(
            orders[oid].get(k)
            for k in ("loan", "linked", "shipment", "inventoryReview", "opening")
        )
    }
    flagged, interrupted, moves = _events(db, factory, data, first, cutoff, net)
    windows, observed, mixed = _history(db, factory, pub, cutoff, orders, net, moves)
    groups = defaultdict(list)
    for oid in sorted(net):
        r = tracked.get(oid)
        done = opening[oid]
        for start, qty in sorted(net[oid].items()):
            done += qty
            if not r:
                omitted["非独立本厂生产"] += 1
                continue
            mid = observed.get((oid, start))
            if qty <= 0:
                omitted["零产或冲回"] += 1
            elif (oid, start) in mixed:
                omitted["同班混产或转机"] += 1
            elif (mid, start) in flagged or (oid, start) in interrupted:
                omitted["交接或现场异常"] += 1
            elif done >= r["qty"]:
                omitted["收尾班"] += 1
            elif (
                not mid
                or (
                    r.get("detached")
                    and datetime.fromisoformat(r["detached"]) < start + pace.SHIFT
                )
                or pace._shift_work(r, windows, start) != pace.SHIFT
            ):
                omitted["无完整发布依据或停产"] += 1
            else:
                key = (mid,) + tuple(
                    r.get(k) or ""
                    for k in ("mold", "tool", "material", "color", "powder")
                )
                groups[key].append(
                    (
                        start,
                        {
                            "day": pace._day(start),
                            "shift": "白班" if start.hour == 8 else "夜班",
                            "qty": qty,
                            "id": oid,
                            "bill": r["bill"],
                        },
                    )
                )
    for (mid, mold, tool, material, color, powder), records in sorted(groups.items()):
        records.sort(key=lambda x: x[0])
        r = tracked[records[-1][1]["id"]]
        recent = [s for t, s in records if t >= second]
        older = [s for t, s in records if t < second]
        result["groups"].append(
            {
                "machine": mid,
                "mold": mold,
                "tool": tool,
                "material": material,
                "color": color,
                "powder": powder,
                "name": r.get("name", ""),
                "standard": r["target"] / 2 if r.get("target") else None,
                "recent": _period(recent),
                "prior": _period(older),
                "samples": older + recent,
            }
        )
    return result
