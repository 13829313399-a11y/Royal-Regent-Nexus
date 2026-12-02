"""Deterministic calculations for the manually selected machine and physical mold."""

from collections import defaultdict
from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING
from .daily_facts import number, stamp
from .preview import SHANGHAI
from .schedule import occupied
from .compatibility import resource_checks, failures

D = Decimal
# Confirmed base hours for plain mold specifications, contract §3. Apply 1.2 once.
REFERENCE = dict(
    zip(
        (5, 7, 12, 14, 18, 24, 32, 60, 80, 104, 120),
        [
            (".60", ".34"),
            (".70", ".34"),
            (".90", ".50"),
            ("1.20", ".50"),
            ("1.20", ".50"),
            ("1.40", ".67"),
            ("1.70", ".67"),
            ("2.00", ".84"),
            ("2.70", "1.00"),
            ("3.30", "1.00"),
            ("4.00", "1.09"),
        ],
    )
)


def ceil_seconds(value):
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def refs(definition):
    amp = number(definition, "minimum_a")
    label = definition.get("setup_spec")
    pair = (
        REFERENCE.get(amp)
        if amp is not None and label == f"{amp.normalize():f}A"
        else None
    )
    result = []
    for i, k in enumerate(("mold_change_hours", "color_change_hours")):
        n = number(definition, k)
        if n is None and pair:
            n = D(pair[i])
        result.append(n * 72 if n is not None else None)
    return result


def working_time(instant, seconds, closed):
    """Half-open intervals, with weekends treated like every other calendar day."""
    cursor = instant.astimezone(SHANGHAI)
    while cursor.date().isoformat() in closed:
        cursor = datetime.combine(cursor.date() + timedelta(days=1), time.min, SHANGHAI)
    for day in sorted(closed):
        if day <= cursor.date().isoformat():
            continue
        stop = datetime.combine(date.fromisoformat(day), time.min, SHANGHAI)
        available = (stop - cursor).total_seconds()
        if seconds <= available:
            break
        seconds -= available
        cursor = stop + timedelta(days=1)
        while cursor.date().isoformat() in closed:
            cursor += timedelta(days=1)
    return cursor + timedelta(seconds=seconds)


def shift_ranges(windows):
    segments = []
    for w in windows:
        a, b = (time.fromisoformat(w[k]) for k in ("start", "end"))
        lo, hi = a.hour * 3600 + a.minute * 60, b.hour * 3600 + b.minute * 60
        segments.extend([(lo, hi)] if lo < hi else [(0, hi), (lo, 86400)])
    merged = []
    for a, b in sorted(segments):
        if a == b:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def staffed_time(instant, seconds, closed, ranges):
    if ranges == [(0, 86400)]:
        return working_time(instant, seconds, closed)
    capacity = sum(b - a for a, b in ranges)
    if not capacity:
        raise ValueError("缺少可生产班段")
    cursor = instant.astimezone(SHANGHAI)
    while True:
        day = cursor.date()
        midnight = datetime.combine(day, time.min, SHANGHAI)
        if day.isoformat() not in closed:
            if cursor == midnight and seconds > capacity:
                whole = int((seconds - 1) // capacity)
                next_stop = min(
                    (date.fromisoformat(v) for v in closed if v > day.isoformat()),
                    default=None,
                )
                if next_stop:
                    whole = min(whole, (next_stop - day).days)
                if whole:
                    cursor += timedelta(days=whole)
                    seconds -= whole * capacity
                    continue
            for a, b in ranges:
                start = max(cursor, midnight + timedelta(seconds=a))
                end = midnight + timedelta(seconds=b)
                if start >= end:
                    continue
                available = (end - start).total_seconds()
                if seconds <= available:
                    return start + timedelta(seconds=seconds)
                seconds -= available
        cursor = midnight + timedelta(days=1)


def overlapping_reservations(intervals, begin, end):
    """Intervals within one machine queue are chronological and do not overlap."""
    index = bisect_right(intervals, begin, key=lambda item: item[1])
    while index < len(intervals) and intervals[index][0] < end:
        yield intervals[index][2]
        index += 1


def through_outage(instant, seconds, closed, ranges, outage=None):
    """Advance working seconds across one explicitly hypothetical equipment outage."""
    if not outage:
        return staffed_time(instant, seconds, closed, ranges)
    stop, release = outage
    begin = staffed_time(instant, 0, closed, ranges)
    if begin >= release:
        return staffed_time(begin, seconds, closed, ranges)
    if begin >= stop:
        return staffed_time(release, seconds, closed, ranges)
    finish = staffed_time(begin, seconds, closed, ranges)
    if finish <= stop:
        return finish
    # Only work that falls in confirmed staffed intervals before the failure counts.
    day = begin.astimezone(SHANGHAI).date()
    available = 0
    while day <= stop.astimezone(SHANGHAI).date():
        midnight = datetime.combine(day, time.min, SHANGHAI)
        if day.isoformat() not in closed:
            for left, right in ranges:
                a = max(begin, midnight + timedelta(seconds=left))
                b = min(stop, midnight + timedelta(seconds=right))
                available += max(0, (b - a).total_seconds())
        day += timedelta(days=1)
    return staffed_time(release, seconds - available, closed, ranges)


def evaluate(facts, plan, jobs, *, live=False, assumed_outage=None, all_demands=None):
    notices, forecasts = [], {}

    def issue(job, rule, text):
        notices.append(
            {
                "demand_id": job["demand_id"],
                "code": facts.code(job["demand_id"]),
                "rule": rule,
                "reason": text,
            }
        )

    groups = defaultdict(list)
    for j in jobs:
        groups[j["machine_id"]].append(j)
    settings = facts.settings.get("fields", {})
    calendar = facts.linked(settings, "calendar")
    shift = facts.linked(settings, "shift")
    closed = set(calendar.get("fields", {}).get("closed_days", []))
    ranges = shift_ranges(shift.get("fields", {}).get("shift_windows", []))
    anchor = datetime.fromisoformat(plan["anchor"])
    reservations = defaultdict(lambda: defaultdict(list))
    occupied_by = {
        k: occupied(facts, k) for k in set(facts.events) | set(facts.candidates)
    }
    occupied_by = {k: v for k, v in occupied_by.items() if v}
    included = (
        all_demands if all_demands is not None else {j["demand_id"] for j in jobs}
    )
    for demand, old in facts.published_tasks.items():
        if demand not in included and (
            occupied_by.get(demand)
            or (old["locked"] and facts.status(demand)["state"] != "finished")
        ):
            issue(old, "H08", "遗漏已占用或锁定任务")
    last_release = {}
    for events in facts.events.values():
        for event in events:
            if event["kind"] == "finish":
                mid = event["detail"].get("machine_id")
                if mid not in last_release or event["occurred_at"] > last_release[mid]["occurred_at"]:
                    last_release[mid] = event
    molds_in_use, missing_by_machine = defaultdict(lambda: defaultdict(set)), defaultdict(set)
    for demand, (mid, mold_id) in occupied_by.items():
        molds_in_use[mold_id][mid].add(demand)
        if demand not in included:
            missing_by_machine[mid].add(demand)
    for machine in sorted(groups):
        queue = groups[machine]
        cursor = anchor
        outage = (
            assumed_outage[1:]
            if assumed_outage and assumed_outage[0] == machine
            else None
        )

        def advance(instant, seconds):
            return through_outage(instant, seconds, closed, ranges, outage)

        equipment = facts.fields(machine)
        previous_mold = facts.linked(equipment, "installed_instance").get("master_id")
        previous_proc = facts.linked(equipment, "installed_process").get("fields", {})
        known_origin = equipment.get("setup_origin") in ("empty", "installed")
        last = last_release.get(machine)
        if last:
            previous_mold = last["detail"]["mold_id"]
            previous_proc = facts.versions.get(
                last["detail"].get("process_version"), {}
            ).get("fields", {})
            known_origin = True
            cursor = max(cursor, datetime.fromisoformat(last["occurred_at"]))
        active = next((j for j in queue if occupied_by.get(j["demand_id"])), None)
        if active:
            observed = (
                facts.at
                if live
                else (
                    plan.get("remaining_as_of")
                    or (active.get("snapshot") or {}).get("remaining_as_of")
                )
            )
            if observed:
                cursor = datetime.fromisoformat(observed)
        first_sequence = min(j["sequence"] for j in queue)
        slots = set()
        for index,j in enumerate(sorted(queue, key=lambda x: (x["sequence"], x["demand_id"]))):
            if facts.checkpoint and index % 128 == 0:
                facts.checkpoint()
            demand = j["demand_id"]
            row = facts.planning_row(j)
            defects = failures(resource_checks(facts, j, row))
            if not (facts.live_version(calendar) and facts.live_version(shift)):
                defects.append(("H09", "已核实日历或班次尚未配置"))
            if j["sequence"] in slots:
                defects.append(("H08", "同机队列序号重复"))
            slots.add(j["sequence"])
            occ = occupied_by.get(demand)
            if occ:
                if occ != (machine, j["mold_id"]) or j["sequence"] != first_sequence:
                    defects.append(("H08", "实际占用与机台、实体模或首位冲突"))
                else:
                    previous_mold = j["mold_id"]
                    previous_proc = facts.versions[j["process_version"]]["fields"]
                    known_origin = True
            if facts.status(demand)["state"] in ("finished", "downtime"):
                defects.append(("H09", "已完工或停机尚未释放"))
            if (any(mid != machine and (owners != {demand})
                    for mid, owners in molds_in_use.get(j["mold_id"], {}).items())
                    or missing_by_machine.get(machine, set()) - {demand}):
                defects.append(("H08", "已接管或实际生产仍占用机台/实体模"))
            definition = facts.linked(facts.fields(j["mold_id"]), "definition").get(
                "fields", {}
            )
            proc = facts.versions[j["process_version"]]["fields"]
            if j["mold_id"] not in facts.setup_references:
                facts.setup_references[j["mold_id"]] = refs(definition)
            mold_min, color_min = facts.setup_references[j["mold_id"]]
            if not known_origin:
                defects.append(("H10", "起始装模工艺待核"))
            mold_change = previous_mold != j["mold_id"]
            color_change = (
                not previous_proc
                or proc.get("color") != previous_proc.get("color")
                or proc.get("pigment") != previous_proc.get("pigment")
            )
            if not proc.get("color") or not proc.get("pigment"):
                defects.append(("H10", "颜色或色粉未核实"))
            extra = D(0)
            if previous_proc and any(
                previous_proc.get(k) != proc.get(k)
                for k in ("material", "process_mode", "pigment")
            ):
                extra = number(proc, "changeover")
                if extra is None:
                    defects.append(("H10", "材料、色粉或模式转换时间未配置"))
            if (mold_change and mold_min is None) or (
                color_change and color_min is None
            ):
                defects.append(("H10", "该工模规格的切换基准未确认"))
            due = facts.fields(demand).get("due")
            if not due and facts.fields(demand).get("final_due"):
                lead = number(settings, "lead_days")
                due = (
                    date.fromisoformat(facts.fields(demand)["final_due"])
                    - timedelta(days=float(lead if lead is not None else 20))
                ).isoformat()
            if not due:
                defects.append(("H10", "内部交期待核"))
            forecast = {
                "mold_minutes": str(mold_min) if mold_min is not None else None,
                "color_minutes": str(color_min) if color_min is not None else None,
                "due": due,
            }
            setup = None
            if (
                known_origin
                and (not mold_change or mold_min is not None)
                and (not color_change or color_min is not None)
                and extra is not None
            ):
                setup = (
                    (mold_min if mold_change else 0)
                    + (color_min if color_change else 0)
                    + extra
                )
                forecast["setup_minutes"] = str(setup)
            if cursor is None:
                defects.append(("H10", "同机前序完工时刻尚未确定"))
            if not defects and setup is not None:
                try:
                    start_setup = advance(cursor, 0)
                    setup_end = advance(start_setup, ceil_seconds(setup * 60))
                    start = advance(setup_end, 0)
                    end = advance(
                        start, ceil_seconds(D(row["remaining"]) * 86400 / row["target"])
                    )
                    reserve = number(settings, "reserve_days")
                    stock = end + timedelta(
                        days=float(3 if reserve is None else reserve)
                    )
                    cutoff = datetime.combine(
                        date.fromisoformat(due) + timedelta(days=1), time.min, SHANGHAI
                    )
                except (OverflowError, ValueError):
                    issue(j, "H10", "工时或交期超出有效日期范围，请核对数量及参数")
                    forecasts[demand] = forecast
                    cursor = None
                    continue
                mold_seconds = ceil_seconds(mold_min * 60) if mold_change else 0
                color_seconds = ceil_seconds(color_min * 60) if color_change else 0
                mold_end = advance(start_setup, mold_seconds)
                color_end = advance(start_setup, mold_seconds + color_seconds)
                forecast.update(
                    mold_end=stamp(mold_end),
                    color_end=stamp(color_end),
                    changed_mold=mold_change,
                    changed_color=color_change,
                    setup_start=stamp(start_setup),
                    start=stamp(start),
                    end=stamp(end),
                    completion_month=end.strftime("%Y-%m"),
                    stock_in=stamp(stock),
                    slack=str(
                        (D(str((cutoff - stock).total_seconds())) / 86400).quantize(
                            D(".0001")
                        )
                    ),
                    basis="内部交期按上海当日结束，预计入库按自然日；交期差供核对",
                    conditional=any(
                        facts.fields(demand).get(k) and not facts.status(demand)[s]
                        for k, s in (
                            ("sample_required", "sample"),
                            ("trial_required", "assembly"),
                        )
                    ),
                )
                prior = facts.published_tasks.get(demand)
                if (
                    not live
                    and not assumed_outage
                    and prior
                    and prior["locked"]
                    and j["locked"]
                    and not occ
                ):
                    earlier = prior["snapshot"].get("forecast", {})
                    if any(
                        forecast.get(k) != earlier.get(k)
                        for k in ("setup_start", "start", "end")
                    ):
                        defects.append(
                            ("H08", "前序变更会移动锁定区间，请先核对并解锁")
                        )
                # Only other machines can contend for an instance in a sequential queue.
                by_machine = reservations[j["mold_id"]]
                for other_machine, periods in by_machine.items():
                    if other_machine != machine:
                        for other_code in overlapping_reservations(
                            periods, start_setup, end
                        ):
                            defects.append(
                                ("H08", "与 " + other_code + " 的实体模占用区间重叠")
                            )
                by_machine[machine].append((start_setup, end, row["demand_code"]))
                dependencies = [
                    facts.current.get(demand),
                    facts.current.get(machine),
                    facts.current.get(j["mold_id"]),
                    facts.versions.get(j["process_version"]),
                    facts.settings,
                    calendar,
                    shift,
                    facts.linked(facts.fields(j["mold_id"]), "definition"),
                ]
                for version in dependencies:
                    if not version:
                        continue
                    next_change = facts.next_effective.get(version["id"])
                    until = min(
                        (x for x in (next_change, version["effective_until"]) if x),
                        default=None,
                    )
                    if forecast["setup_start"] < version["effective_from"] or (
                        until and forecast["end"] > until
                    ):
                        defects.append(("H09", "任务跨越已核参数的有效区间"))
                        break
                cursor = end
            else:
                cursor = None
            if defects:
                for key in (
                    "start",
                    "end",
                    "setup_start",
                    "stock_in",
                    "slack",
                    "completion_month",
                ):
                    forecast.pop(key, None)
                cursor = None
            for rule, reason in defects:
                issue(j, rule, reason)
            forecasts[demand] = forecast
            previous_mold, previous_proc, known_origin = j["mold_id"], proc, True
    return forecasts, notices
