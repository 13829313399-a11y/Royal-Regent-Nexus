"""Unreported work on the most recently closed Shanghai shift. No inferred output."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.models.injection_center import Change, Release

from .handover import installed, installed_group
from .schedule_history import last_clear, releases


def missing(db, factory, data, shots, shift):
    day, name = shift["day"], shift["shift"]
    start = datetime.fromisoformat(day).replace(hour=8 if name == "白班" else 20)
    stop = start + timedelta(hours=12)
    # Use the shortest ISO prefix for SQL cutoffs. Compare actual instants
    # below since releases include microseconds while slots can omit seconds.
    begin, end = start.isoformat(timespec="minutes"), stop.isoformat(timespec="minutes")
    # An explicit zero and a corrected-to-zero total both close the check.
    reported = set()
    earlier = Counter()
    for shot in shots:
        if shot.factory == factory and (shot.day, shot.shift) == (day, name):
            reported.add(shot.line)
        if shot.shift == "期初" or (shot.day, shot.shift == "夜班") < (
            day,
            name == "夜班",
        ):
            earlier[shot.line] += shot.qty
    eligible = {
        oid
        for oid, r in data["orders"].items()
        if oid not in reported
        and r.get("machine")
        and not r.get("inventoryReview")
        and r["status"] not in {"外发", "等模", "已归档", "待核"}
    }
    if not eligible:
        return []

    # Clip planned production to the lifetime of each release. Replacing a
    # schedule after the shift cannot rewrite the previous shift's checklist.
    published = releases(factory)
    prior = db.scalar(
        published.where(Release.stamp < begin).order_by(Release.version.desc()).limit(1)
    )
    within = db.scalars(
        published.where(Release.stamp >= begin, Release.stamp < end).order_by(
            Release.version
        )
    )
    snapshots = ([prior] if prior else []) + list(within)
    windows = []
    published_qty = {}
    for i, release in enumerate(snapshots):
        active = max(start, datetime.fromisoformat(release.stamp))
        until = (
            datetime.fromisoformat(snapshots[i + 1].stamp)
            if i + 1 < len(snapshots)
            else stop
        )
        if until <= active:
            continue
        windows.append((release, active, until))
        for row in release.rows:
            key = (row["id"], row["machine"])
            published_qty[key] = max(published_qty.get(key, 0), row["qty"])
    stations = defaultdict(set)
    actual = set()

    def record(oid, mid, *, handover=True):
        # A mounted line may already have been replaced by another line of
        # the same tool. Never read a newer draft quantity into the old shift.
        if oid in eligible and mid and earlier[oid] < published_qty.get((oid, mid), 0):
            if handover:
                actual.add(oid)
            stations[oid].add(mid)

    # An up can predate both the shift and the current release. A down names
    # the active task, not every queued job or the next mold on the station.
    down = {}
    mounts = defaultdict(list)

    def add_mount(mid, tool, line, up_at, until):
        if not tool or until <= start:
            return
        initial = not up_at
        if initial:
            machine = data["machines"].get(mid, {})
            if machine.get("tool") != tool:
                return
            up_at = machine.get("initialToolAt") or machine.get("changedAt")
        if up_at and (up := datetime.fromisoformat(up_at)) < min(stop, until):
            mounts[mid].append(
                (up, until, {"tool": tool, "line": line, "initial": initial})
            )

    for stamp, e in db.execute(
        select(Change.stamp, Change.details)
        .where(
            Change.factory == factory,
            Change.kind == "handover",
            Change.version > last_clear(factory),
            Change.stamp >= (prior.stamp if prior else begin),
        )
        .order_by(Change.version)
    ):
        mid = e.get("machine")
        moment = datetime.fromisoformat(stamp)
        if e.get("operation") == "down":
            for oid in e.get("ids", ()):
                if oid != e.get("nextId"):
                    down[e.get("release"), mid, oid] = moment
            if moment > start:
                if moment < stop:
                    record(e.get("currentId"), mid)
                add_mount(
                    mid, e.get("fromTool"), e.get("upLine"), e.get("upAt"), moment
                )
        elif e.get("operation") == "up" and start <= moment < stop:
            record(e.get("nextId"), mid)
    for mid in data["machines"]:
        state = installed(data, mid)
        add_mount(mid, state.get("tool"), state.get("line"), state.get("upAt"), stop)
    # A calendar edited after handoff must not change which shift was worked.
    # Ignore calendar changes on later shifts, including exactly at the boundary.
    calendar = db.scalar(
        select(Change.details)
        .where(Change.factory == factory, Change.kind == "calendar", Change.stamp < end)
        .order_by(Change.version.desc())
        .limit(1)
    )
    off = day in (calendar or {}).get("daysOff", ())

    def unfinished(row):
        return earlier[row["id"]] < row["qty"]

    for release, active, until in windows:
        queues = defaultdict(list)
        for row in release.rows:
            oid, mid = row["id"], row["machine"]
            if mid in mounts:
                queues[mid].append(row)
            if (
                off
                or oid not in eligible
                or not unfinished(row)
                or not row.get("start")
                or not row.get("end")
            ):
                continue
            finish = min(
                until,
                datetime.fromisoformat(row["end"]),
                down.get((release.version, mid, oid), stop),
            )
            if max(datetime.fromisoformat(row["start"]), active) < finish:
                stations[oid].add(mid)
        # The next line of an uninterrupted run needs no new scan. Use the
        # same segment as the floor, but the net quantities before this shift.
        for mid, queue in queues.items():
            head = next(filter(unfinished, queue), None)
            for up, unmounted, state in mounts[mid]:
                if max(active, up) >= min(until, unmounted):
                    continue
                group = installed_group(queue, state, head)
                current = next(filter(unfinished, group), None)
                if current:
                    record(current["id"], mid, handover=not state["initial"])
    return [
        {
            "id": oid,
            "machines": sorted(mids),
            "source": "交接" if oid in actual else "发布",
        }
        for oid, mids in sorted(stations.items())
    ]
