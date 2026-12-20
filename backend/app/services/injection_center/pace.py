"""Read-only end-of-shift progress and a separate, conditional pace scenario."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import chain
from statistics import median
from typing import NamedTuple

from sqlalchemy import select

from app.models.injection_center import Change, Release

from . import pace_moves
from .handover import installed

SHIFT = timedelta(hours=12)
DAY = 2 * SHIFT
HISTORY = 7 * DAY
MIN_SAMPLES = 3
MAX_SAMPLES = 5


class _Window(NamedTuple):
    stamp: datetime
    end: datetime
    version: int
    off: set[str]
    rows: dict[str, tuple[str | None, str | None]]


def _day(t):
    return (t - timedelta(hours=8)).date().isoformat()


def _same(row, published):
    return published and all(
        (row.get(key) or "") == (published.get(key) or "")
        for key in (
            "machine",
            "tool",
            "mold",
            "qty",
            "bill",
            "sku",
            "color",
            "powder",
            "material",
        )
    )


def _local(row, factory):
    return row.get("owner") == factory and not any(
        row.get(k)
        for k in ("shipment", "loan", "linked", "detached", "inventoryReview")
    )


def _usable(slot):
    return bool(
        slot
        and slot.get("level") == "可接"
        and not slot.get("blocked")
        and slot.get("stock")
    )


def _windows(db, factory, pub, cutoff, tracked):
    def exact(release):
        return {
            r["id"]: (r.get("start"), r.get("end"))
            for r in release.rows
            if r["id"] in tracked and _same(tracked[r["id"]], r)
        }

    return release_windows(db, factory, pub, cutoff, HISTORY, exact)


def release_windows(db, factory, pub, cutoff, history, select_times):
    """Release intervals and the calendars in force at publication, never today's draft."""
    first = cutoff - history
    if datetime.fromisoformat(pub.stamp) < first:
        releases = [pub]
    else:
        query = select(Release).where(
            Release.factory == factory, Release.version <= pub.version
        )
        begin = first.isoformat(timespec="minutes")
        prior = db.scalar(
            query.where(Release.stamp < begin).order_by(Release.version.desc()).limit(1)
        )
        within = db.scalars(
            query.where(
                Release.stamp >= begin,
                Release.stamp < cutoff.isoformat(timespec="minutes"),
            )
            .order_by(Release.version)
            .execution_options(yield_per=1)
        )
        releases = chain([prior] if prior else (), within)
    # Stream each full release once. Each comparison keeps only what it needs.
    windows = []
    for release in releases:
        windows.append(
            _Window(
                datetime.fromisoformat(release.stamp),
                cutoff,
                release.version,
                set(),
                select_times(release),
            )
        )
    if not windows:
        return []
    calendars = select(Change.version, Change.details).where(
        Change.factory == factory, Change.kind == "calendar"
    )
    previous = db.execute(
        calendars.where(Change.version <= windows[0].version)
        .order_by(Change.version.desc())
        .limit(1)
    ).first()
    off = set(previous.details.get("daysOff", [])) if previous else set()
    updates = (
        iter(
            db.execute(
                calendars.where(
                    Change.version > windows[0].version,
                    Change.version <= windows[-1].version,
                ).order_by(Change.version)
            )
        )
        if len(windows) > 1
        else iter(())
    )
    change = next(updates, None)
    for i, window in enumerate(windows):
        while change and change.version <= window.version:
            off = set(change.details.get("daysOff", []))
            change = next(updates, None)
        end = windows[i + 1].stamp if i + 1 < len(windows) else cutoff
        windows[i] = window._replace(end=end, off=off)
    return windows


def _working_span(start, end, off):
    # Do not walk through every minute or every date of a long order.
    duration = end - start
    for day in off:
        begin = datetime.fromisoformat(day) + timedelta(hours=8)
        duration -= max(
            timedelta(), min(DAY, end - begin) - max(timedelta(), start - begin)
        )
    return duration


def _baseline(db, factory, window, events):
    """A reissue plans the balance. Corrections must not rewrite that balance."""
    stamp = window.stamp
    initial = Counter()
    tied = set()
    for event in events:
        recorded = datetime.fromisoformat(event.stamp)
        if recorded < stamp:
            initial[event.line] += event.qty
        elif recorded == stamp:
            tied.add(event.line)
    if tied:
        # Old timestamps and imported test clocks may tie. The factory's
        # journal has a strict version order even in that case.
        prior = {}
        for v, details in db.execute(
            select(Change.version, Change.details)
            .where(
                Change.factory == factory,
                Change.kind == "progress",
                Change.stamp.startswith(stamp.isoformat(timespec="seconds")),
            )
            .order_by(Change.version)
        ):
            for entry in details.get("entries", []):
                oid = entry["id"]
                if oid in tied:
                    if v < window.version:
                        prior[oid] = entry.get("after")
                    else:
                        prior.setdefault(oid, entry.get("before"))
        for oid in tied:
            initial[oid] = prior.get(oid, -1)
    return initial


def _planned(row, window, cutoff, initial, confirmed):
    off = window.off
    times = window.rows.get(row["id"])
    if times is None:
        return None, "交班时没有相符的发布明细"
    if not all(times):
        return None, "发布记录缺少开啤或完工时间"
    start, end = map(datetime.fromisoformat, times)
    if start < window.stamp.replace(second=0, microsecond=0):
        return None, "开啤时间早于发布，无法还原计划"
    if cutoff <= start or end <= start:
        return None, "交班时还未计划开啤"
    total = _working_span(start, end, off)
    if total <= timedelta() or initial is None or not 0 <= initial < row["qty"]:
        return None, "无法还原发布时的欠数"
    # No missing production period may silently count as zero. Count slots
    # arithmetically so even far-future dates have a bounded evaluation cost.
    first = _shift_start(start)
    needed = (cutoff - first) // SHIFT
    for day in off:
        morning = datetime.fromisoformat(day) + timedelta(hours=8)
        needed -= sum(first <= t < cutoff for t in (morning, morning + SHIFT))
    known = sum(first <= t < cutoff and _day(t) not in off for t in confirmed)
    if known < needed:
        return None, "有班次未登记，空白不能按零计算"
    elapsed = _working_span(start, min(cutoff, end), off)
    unit = timedelta(microseconds=1)
    amount = (row["qty"] - initial) * (elapsed // unit) // (total // unit)
    return initial + amount, ""


def _shift_start(t):
    return datetime.fromisoformat(_day(t)) + timedelta(
        hours=8 if 8 <= t.hour < 20 else 20
    )


def _shift_work(row, windows, start):
    """Match the assignment and calendar actually in force throughout a shift."""
    stop = start + SHIFT
    covered = work = timedelta()
    for begin, end, _, off, rows in reversed(windows):
        if end <= start:
            break
        if begin >= stop:
            continue
        left, right = max(start, begin), min(stop, end)
        if left >= right:
            continue
        times = rows.get(row["id"])
        if not times or not all(times):
            return None
        covered += right - left
        if _day(start) in off:
            continue
        # A forecast finish isn't a stop. A released, unfinished run can keep
        # producing after that date. Actual interruptions and mixed shifts
        # are checked independently before accepting the sample.
        if datetime.fromisoformat(times[0]) > left:
            return None
        work += right - left
    return work if covered == SHIFT else None


def _cutoff(data, row):
    mid, tool = row["machine"], row["tool"]
    state = installed(data, mid)
    return max(
        data.get("runAfter", {}).get(row["id"], ""),
        data.get("toolRunAfter", {}).get(tool.upper(), ""),
        data.get("stationRunAfter", {}).get(mid, ""),
        state.get("downAt") or "",
        state.get("upAt") or "",
    )


def _pace(row, data, windows, cutoff, confirmed, mixed):
    values = []
    interruption = _cutoff(data, row)
    for i in range(1, HISTORY // SHIFT + 1):
        start = cutoff - SHIFT * i
        if interruption and start.isoformat(timespec="microseconds") < interruption:
            break
        work = _shift_work(row, windows, start)
        if work == timedelta():
            continue
        if (
            work != SHIFT
            or not confirmed.get(start)
            or (row["machine"], start) in mixed
        ):
            break
        values.append(
            {
                "day": _day(start),
                "shift": "白班" if start.hour == 8 else "夜班",
                "qty": confirmed[start],
            }
        )
        if len(values) == MAX_SAMPLES:
            break
    values.reverse()
    if len(values) < MIN_SAMPLES:
        return values, None, "连续有效整班不足 3 班"
    rate = stable_rate([x["qty"] for x in values])
    if rate is None:
        return values, None, "近期班产波动较大"
    return values, rate, ""


def stable_rate(values):
    if len(values) < MIN_SAMPLES:
        return None
    rate = median(values)
    steady = sum(0.65 * rate <= x <= 1.5 * rate for x in values)
    return rate if steady * 4 >= len(values) * 3 else None


def _project(data, totals, cutoff, slots, rates, lines, factory, open_stations):
    """Both passes use one origin and one queue. Only evidenced run rates differ."""
    if not rates:
        return
    orders = data["orders"]
    scenarios = pace_moves.projection(data, totals, cutoff, rates)
    standard, projected = (scenario.slots for scenario in scenarios)
    for oid, after in projected.items():
        row, before, official = orders[oid], standard[oid], slots[oid]
        if (
            row["machine"] in open_stations
            or (row["status"] == "生产中" and oid not in rates)
            or not _local(row, factory)
            or not all(_usable(s) for s in (before, after, official))
        ):
            if oid in rates:
                lines[oid]["reason"] = "机台或排期时间待核"
            continue
        # No extra alert merely because the official calculation used an old
        # anchor or because an existing late task is late by the same amount.
        warning = after["late"] > max(before["late"], official["late"])
        # A zero on a future task rules out a rate of its own. Its queue
        # position is still exposed to delays caused by earlier tasks.
        if oid not in rates and not warning:
            continue
        result = lines.setdefault(oid, {})
        result["estimate"] = {
            "end": after["end"],
            "stock": after["stock"],
            "late": after["late"],
            "standardEnd": before["end"],
            "standardStock": before["stock"],
            "standardLate": before["late"],
            "afterRun": oid not in rates,
            "warning": warning,
        }
    return scenarios


def _observations(factory, data, shots, candidates, cutoff):
    """Net corrections per shift, retaining evidence of interrupted or split runs."""
    orders = data["orders"]
    events, net = [], defaultdict(dict)
    open_stations, external = set(), set()
    mixed, stations, tools = set(), {}, {}
    since = cutoff - HISTORY
    first_day = _day(since)
    for x in shots:
        if x.line not in orders:
            continue
        if x.factory != factory or x.shift not in ("白班", "夜班"):
            external.add(x.line)
            continue
        mid = orders[x.line].get("machine")
        if x.line not in candidates and x.day < first_day:
            continue
        start = datetime.fromisoformat(x.day) + timedelta(
            hours=8 if x.shift == "白班" else 20
        )
        if start >= cutoff:
            open_stations.add(mid)
            continue
        row = net[x.line]
        row[start] = row.get(start, 0) + x.qty
        if x.line in candidates:
            events.append(x)
        station = data.get("runStations", {}).get(x.id)
        if station and station != [mid, orders[x.line]["tool"]]:
            mixed.add((mid, start))
            mixed.add((station[0], start))
    for oid, records in net.items():
        mid = orders[oid].get("machine")
        tool = orders[oid].get("tool")
        for start, qty in records.items():
            if qty <= 0 or start < since:
                continue
            key = (mid, start)
            if stations.setdefault(key, oid) != oid:
                mixed.add(key)
            if tool:
                former = tools.setdefault((tool.upper(), start), mid)
                if former != mid:
                    mixed.update((key, (former, start)))
    return events, net, mixed, open_stations, external


def outlook(
    db,
    factory,
    data,
    shots,
    totals,
    pub,
    visible,
    slots,
    shift,
    *,
    at=None,
    held=(),
    timings=None,
):
    """Only objects already present on this planning board may be referenced."""
    cutoff = datetime.fromisoformat(shift["day"]) + timedelta(
        hours=20 if shift["shift"] == "白班" else 32
    )
    report = {"through": cutoff.isoformat(), "release": 0, "lines": {}}
    if not pub:
        return report
    if datetime.fromisoformat(pub.stamp) < cutoff:
        report["release"] = pub.version
    released = {r["id"]: r for r in visible if r["left"] > 0}
    orders = data["orders"]
    # The latest release may have replaced just one workshop after handoff.
    # Its scope controls future estimates, never the plan at the last close.
    candidates = {
        oid
        for oid, row in orders.items()
        if row["status"] in ("生产中", "已排")
        and _local(row, factory)
        and slots.get(oid, {}).get("level") == "可接"
        and totals[oid] < row["qty"]
    }
    if not candidates:
        return report
    events, net, mixed, open_stations, external = _observations(
        factory, data, shots, candidates, cutoff
    )

    tracked = {
        oid: orders[oid]
        for oid in candidates - external
        if orders[oid]["status"] == "生产中" or cutoff - SHIFT in net.get(oid, {})
    }
    if not tracked:
        return report
    windows = _windows(db, factory, pub, cutoff, tracked)
    if not windows:
        return report
    lines = report["lines"]
    report["release"] = windows[-1].version
    initial = _baseline(db, factory, windows[-1], events)
    rates = {}
    for oid in sorted(tracked):
        approved = released.get(oid)
        row = orders[oid]
        recorded = net.get(oid, {})
        result = lines[oid] = {}
        if approved and not _same(row, approved):
            result["reason"] = "草稿和发布明细不一致"
            continue
        planned, reason = _planned(row, windows[-1], cutoff, initial[oid], recorded)
        if reason:
            result["reason"] = reason
            continue
        result.update(planned=planned, actual=sum(recorded.values()))
        if not approved:
            result["reason"] = "最新发布已撤下此单或现场安排待核"
            continue
        if row["machine"] in open_stations:
            result["reason"] = "本班已有登记，交班后再推算"
            continue
        if recorded.get(cutoff - SHIFT) == 0 and shift["day"] not in windows[-1].off:
            result["reason"] = "上一班未生产"
            continue
        if row["status"] != "生产中":
            result["reason"] = "当前未在本机连续生产"
            continue
        samples, rate, reason = _pace(row, data, windows, cutoff, recorded, mixed)
        result["samples"] = samples
        if rate is None:
            result["reason"] = reason
            continue
        result["median"] = rate
        rates[oid] = rate

    scenarios = _project(
        data, totals, cutoff, slots, rates, lines, factory, open_stations
    )
    if scenarios and at is not None:
        pace_moves.suggest(
            pace_moves.Schedule(data, at, slots),
            *scenarios,
            totals,
            lines,
            open_stations.union(held),
            timings=timings,
        )
    return report
