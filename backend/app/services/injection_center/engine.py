"""Deterministic capacity planning in Shanghai wall time, one queue per machine."""

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from heapq import heappop, heappush
from math import ceil

from fastapi import HTTPException

from app.core.time import business_now

from .core_pull import rating_code, restriction

PLANTS = {
    "huaxing": "华兴",
    "huakang-a": "华康 A",
    "huakang-b": "华康 B",
    "huadeng": "华登",
}
HOLD = {"暂停", "待料", "改模", "待通知", "待核", "等模", "外发", "已归档"}
# Minutes including the original 1.2 allowance. No fallback for unknown ratings.
RATES = {
    key: [round(x * 72, 3) for x in pair]
    for key, pair in {
        "5A": (0.6, 0.34),
        "7A": (0.7, 0.34),
        "12A": (0.9, 0.5),
        "14A": (1.2, 0.5),
        "18A": (1.2, 0.5),
        "24A": (1.4, 0.67),
        "32A": (1.7, 0.67),
        "60A": (2, 0.84),
        "80A": (2.7, 1),
        "104A": (3.3, 1),
        "120A": (4, 1.09),
    }.items()
}


def require(condition, message, status=422):
    if not condition:
        raise HTTPException(status, message)


def current():
    return business_now().replace(tzinfo=None, microsecond=0)


def last_shift(now):
    return {
        "day": (now.date() - timedelta(days=int(now.hour < 20))).isoformat(),
        "shift": "夜班" if 8 <= now.hour < 20 else "白班",
    }


def blank():
    return {
        "machines": {},
        "orders": {},
        "tools": {},
        "issues": [],
        "rates": dict(RATES),
        "daysOff": [],
        "source": "",
        "anchor": "",
    }


def words(s):
    return [x.strip().upper() for x in re.split("[,，、;；\n]+", s or "") if x.strip()]


def fit(data, r, m):
    tool = data["tools"].get(r["tool"])
    no = []
    check = []
    if not tool or tool.get("away"):
        no.append("模具已外发或不在本厂")
    elif tool.get("mold") != r["mold"]:
        no.append("实物模具和模号不符")
    if tool and tool.get("loan") and tool.get("loan") != r.get("loan"):
        no.append("非本次承接任务")
    if m.get("stopped"):
        no.append("机台已停用")
    if r["mold"].upper() in words(m.get("forbid")):
        no.append("此机台禁用该模具")
    material = (r.get("material") or "").upper()
    if any(x in material for x in words(m.get("ban"))):
        no.append("禁用材料 " + m["ban"] + " · " + (m.get("reason") or "机台限制"))
    if m.get("only") and not any(x in material for x in words(m["only"])):
        no.append("仅限 " + m["only"])
    conflict, pending = restriction(r, m)
    if conflict:
        no.append(conflict)
    if pending:
        check.append(pending)
    rating = rating_code(r.get("rating"))
    approved = r["mold"].upper() in words(m.get("allow"))
    for key, title in [
        ("kind", "机型"),
        ("arm", "机械手"),
        ("screw", "螺杆"),
        ("fixture", "夹具"),
    ]:
        if r.get(key) and r[key] != "0" and r[key] not in m.get(key, ""):
            if key in ("screw", "fixture") and m.get(key):
                no.append(title + "不匹配")
            elif not approved:
                check.append(title + "需确认")
    if not approved:
        if rating != m.get("rating"):
            check.append(
                "机安 " + (rating or "未知") + " / " + (m.get("rating") or "未知")
            )
        check.append("机模组合未核准")
        if m.get("limits"):
            check.append(m["limits"])
    if rating not in data["rates"]:
        check.append("缺机安转模转色参数，单次时长仅供试算")
    if not material:
        check.append("缺用料")
    if not r.get("target"):
        check.append("缺日产量")
    if not r.get("due"):
        check.append("缺交期")
    return {
        "level": "不可接" if no else "待核" if check else "可接",
        "reasons": no + check,
        "coreIssue": conflict or pending,
    }


def amount(r, done):
    left = r["qty"] - done
    remain = max(left, 0)
    return {
        "done": done,
        "left": left,
        "kg": float(Decimal(str(r["weight"])) * remain * Decimal(".00101"))
        if r.get("weight") is not None
        else None,
        "value": float(Decimal(str(r["price"])) * remain)
        if r.get("price") is not None
        else None,
    }


def ordered(orders):
    return sorted(orders.values(), key=lambda r: (r.get("rank", 0), r["id"]))


def working(t, holidays):
    while (t - timedelta(hours=8)).date().isoformat() in holidays:
        t = datetime.combine(
            (t - timedelta(hours=8)).date() + timedelta(days=1), time(8)
        )
    return t


def advance(t, minutes, holidays):
    if not holidays:
        return t + timedelta(minutes=minutes)
    t = working(t, holidays)
    end = t + timedelta(minutes=minutes)
    for day in sorted(holidays):
        off = datetime.fromisoformat(day) + timedelta(hours=8)
        if t <= off < end:
            end += timedelta(days=1)
    return end


def transitions(data, r, prev):
    if r.get("status") == "生产中":
        return 0, "生产中", []
    new = not prev or r["tool"] != prev.get("tool")
    color = (
        not prev
        or r.get("color") != prev.get("color")
        or r.get("powder") != prev.get("powder")
    )
    rates = data["rates"].get(rating_code(r.get("rating")), [None, None])
    minutes = 0
    issues = []
    for i, (needed, key, name) in enumerate(
        ((new, "setup", "转模"), (color, "wash", "转色"))
    ):
        if not needed:
            continue
        value = r.get(key)
        if value is None:
            value = rates[i]
        if value is None:
            issues.append("缺" + name + "时长")
        else:
            minutes += value
    return (
        minutes,
        ("转模转色" if color else "转模") if new else ("转色" if color else "续啤"),
        issues,
    )


def plan(data, totals, at):
    """Run the earliest ready queue head, reserving the physical mold including setup."""
    orders = data["orders"]
    slots = {}
    queues = defaultdict(list)
    free = {}
    ready = {}
    location = {}
    heap = []
    off = set(data["daysOff"])
    for r in ordered(orders):
        if (
            r.get("machine")
            and r.get("status") not in HOLD
            and r["qty"] > totals.get(r["id"], 0)
        ):
            queues[r["machine"]].append(r)

    def enqueue(key, i, when):
        if i < len(queues[key]):
            ready[key] = working(when, off)
            head = queues[key][i]
            heappush(
                heap,
                (
                    working(max(when, free.get(head["tool"], at)), off),
                    head.get("status") != "生产中",
                    key,
                    i,
                ),
            )

    for mid in queues:
        mac = data["machines"][mid]
        enqueue(
            mid,
            0,
            max(
                at,
                datetime.fromisoformat(mac["available"])
                if mac.get("available")
                else at,
            ),
        )
    while heap:
        when, _, mid, i = heappop(heap)
        queue = queues[mid]
        row = queue[i]
        rid = row["id"]
        mac = data["machines"][mid]
        if free.get(row["tool"], at) > when:
            enqueue(mid, i, when)
            continue
        fit_info = fit(data, row, mac)
        prev = queue[i - 1] if i else mac
        # A matching previous order does not imply the mold remained installed.
        if location.get(row["tool"], mid) != mid:
            prev = {**prev, "tool": None}
        setup, change, issues = transitions(data, row, prev)
        if i and slots[queue[i - 1]["id"]].get("blocked"):
            issues.append("上单时间待核")
        if row.get("status") == "生产中" and (i or when > at):
            issues.append("在制任务冲突")
        if fit_info["level"] == "不可接":
            issues.append("机台不可接")
        if not row.get("target"):
            issues.append("缺日产量")
        slot = slots[rid] = dict(
            **fit_info,
            machine=mid,
            change=change,
            setup=round(setup, 2),
            issues=issues,
            blocked=bool(issues),
        )
        if issues:
            continue_after = when
        else:
            started = working(advance(when, setup, off), off)
            finished = advance(
                started,
                ceil((row["qty"] - totals.get(rid, 0)) * 1440 / row["target"]),
                off,
            )
            stock = finished + timedelta(days=3)
            late = (
                max((stock.date() - date.fromisoformat(row["due"])).days, 0)
                if row.get("due")
                else None
            )
            slot.update(
                prepare=when.isoformat(),
                start=started.isoformat(),
                end=finished.isoformat(),
                stock=stock.isoformat(),
                late=late,
                idle=round((when - ready[mid]).total_seconds() / 60),
                wait=round((when - at).total_seconds() / 60),
            )
            location[row["tool"]] = mid
            free[row["tool"]] = finished
            continue_after = finished
        enqueue(mid, i + 1, continue_after)
    return slots


def move(data, ids, mid, before=""):
    require(mid in data["machines"], "请选择本厂机台")
    orders = data["orders"]
    require(
        ids and len(ids) == len(set(ids)) and all(i in orders for i in ids),
        "订单不存在或重复",
    )
    for i in ids:
        r = orders[i]
        require(
            not r.get("locked") and r.get("status") not in HOLD | {"生产中"},
            "请先解除暂停或锁定，生产中任务不能移动",
        )
        info = fit(data, r, data["machines"][mid])
        require(info["level"] != "不可接", "、".join(info["reasons"]))
    queue = [
        r for r in ordered(orders) if r.get("machine") == mid and r["id"] not in ids
    ]
    pos = next((j for j, r in enumerate(queue) if r["id"] == before), len(queue))
    require(not before or pos < len(queue), "插入位置已变更，请重选")
    require(
        not any(r.get("locked") or r.get("status") == "生产中" for r in queue[pos:]),
        "请插到锁定及在制任务之后",
    )
    for i in ids:
        old = orders[i]
        require(
            not any(
                a.get("locked")
                and a.get("machine") == old.get("machine")
                and a["rank"] > old["rank"]
                for a in orders.values()
                if old.get("machine")
            ),
            "移动会改变后方锁定任务",
        )
        old.update(machine=mid, status="已排")
    queue[pos:pos] = [orders[i] for i in ids]
    for j, r in enumerate(queue):
        r["rank"] = j + 1


def differences(old, new):
    return [
        {"id": i, "old": old.get(i), "new": new.get(i)}
        for i in dict.fromkeys([*new, *old])
        if old.get(i) != new.get(i)
    ]


def score(slots, at):
    lateness = [v.get("late") or 0 for v in slots.values()]
    return (
        sum(bool(x.get("blocked")) for x in slots.values()),
        sum(bool(x) for x in lateness),
        sum(lateness),
        sum(x["change"] in {"转模", "转模转色"} for x in slots.values()),
        sum(x["setup"] for x in slots.values()),
        sum(x.get("idle", 0) for x in slots.values()),
        sum(x.get("wait", 0) for x in slots.values()),
    )


def respects_locks(orders, before, after):
    for i, r in orders.items():
        if (r.get("locked") or r.get("status") == "生产中") and before.get(
            i
        ) != after.get(i):
            return False
    return True


def trial(data, totals, at, ids, mid="", before=""):
    require(
        0 < len(ids) <= 80 and len(set(ids)) == len(ids), "请选择 1 至 80 条不同订单"
    )
    orders = data["orders"]
    require(
        all(i in orders and totals.get(i, 0) < orders[i]["qty"] for i in ids),
        "已完工或不存在的任务不能调序",
    )
    baseline = plan(data, totals, at)
    moves = []
    skipped = []
    if mid:
        move(data, ids, mid, before)
        moves = [{"ids": ids, "machine": mid, "before": before}]
    else:
        for i in sorted(
            ids,
            key=lambda x: (not orders[x].get("urgent"), orders[x].get("due") or "9999"),
        ):
            r = orders[i]
            best = None
            for machine, m in data["machines"].items():
                if fit(data, r, m)["level"] != "可接":
                    continue
                anchors = [
                    a["id"]
                    for a in ordered(orders)
                    if a.get("machine") == machine and a["id"] != i
                ] + [""]
                for anchor in anchors:
                    candidate = {
                        **data,
                        "orders": {k: v.copy() for k, v in orders.items()},
                    }
                    try:
                        move(candidate, [i], machine, anchor)
                    except HTTPException:
                        continue
                    slots = plan(candidate, totals, at)
                    if slots[i]["blocked"] or not respects_locks(
                        orders, baseline, slots
                    ):
                        continue
                    cost = score(slots, at)
                    if best is None or cost < best[0]:
                        best = (cost, machine, anchor)
            if best:
                move(data, [i], best[1], best[2])
                moves.append({"ids": [i], "machine": best[1], "before": best[2]})
            else:
                skipped.append(i)
    after = plan(data, totals, at)
    require(respects_locks(orders, baseline, after), "该调整将占用锁定或在制任务的时间")
    return {
        "moves": moves,
        "skipped": skipped,
        "diff": differences(baseline, after),
        "previous": score(baseline, at),
        "next": score(after, at),
    }
