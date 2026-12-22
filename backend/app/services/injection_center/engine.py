"""Deterministic capacity planning in Shanghai wall time, one queue per machine."""

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import lru_cache
from heapq import heappop, heappush
from math import ceil

from fastapi import HTTPException

from app.core.time import business_now

from .core_pull import normalized_size, restriction, size
from .material_limits import cautions, matches_material, material_text

PLANTS = {
    "huaxing": "华兴",
    "huakang-a": "华康 A",
    "huakang-b": "华康 B",
    "huadeng": "华登",
}
INTERRUPTIONS = {"暂停", "待料", "改模", "待通知"}
HOLD = INTERRUPTIONS | {"待核", "等模", "外发", "已归档"}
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
# Only the preparation standard is shared. 10A remains a distinct machine
# requirement, even where the plant has adjusted its own 12A calendar.
RATES["10A"] = RATES["12A"].copy()


def changeover_rate(data, rating):
    """Apply the four-plant rule without rewriting a legacy plant calendar."""
    code = normalized_size(rating)
    return RATES["10A"] if code == "10A" else data["rates"].get(code)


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
        "toolRunAfter": {},
        "issues": [],
        "rates": {code: pair.copy() for code, pair in RATES.items()},
        "daysOff": [],
        "source": "",
        "anchor": "",
    }


@lru_cache(maxsize=4096)
def words(s):
    return [x.strip().upper() for x in re.split("[,，、;；\n]+", s or "") if x.strip()]


@lru_cache(maxsize=2048)
def capability_matches(key, need, offered):
    # Only positive equipment labels count. "无单臂" must not match "单臂".
    if key not in {"arm", "kind"}:
        return need in words(offered)
    for value in words(offered):
        if key == "kind" and (
            need == value
            or (
                need.removesuffix("机")
                and need.removesuffix("机") == value.removesuffix("机")
            )
        ):
            return True
        if key == "arm":
            if any(x in value for x in ("不", "无", "未", "禁", "缺", "非", "待核")):
                continue
            for label in re.split(r"[+＋/]", value):
                name = re.sub(r"\s+", "", label)
                if name == need or re.fullmatch(
                    re.escape(need) + r"(?:机械手)?(?:[一二三四五六七八九十0-9]+轴)?",
                    name,
                ):
                    return True
    return False


def fit(data, r, m):
    tool = data["tools"].get(r["tool"])
    no = []
    check = []
    if r.get("inventoryReview"):
        no.append("库存标注明细须先确认生产需求")
    if r.get("missingMaster"):
        no.append("工模资料待补")
    if tool and tool.get("inUseElsewhere"):
        no.append("实物模具在其他厂区占用")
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
    material = material_text(r.get("material"))
    bans = [material_text(x) for x in words(m.get("ban"))]
    review = False
    if any(x in material for x in bans):
        no.append("禁用材料 " + m["ban"] + " · " + (m.get("reason") or "机台限制"))
    elif m.get("limits") or m.get("reason"):
        for resin, note in cautions(m, bans):
            if matches_material(resin, material):
                review = True
                check.append(f"请核对{resin}用料限制 · {note}")
    if m.get("only") and material not in {
        material_text(x) for x in words(m["only"])
    }:
        no.append("仅限 " + m["only"])
    conflict, pending = restriction(r, m)
    if conflict:
        no.append(conflict)
    if pending:
        check.append(pending)
    rating = normalized_size(r.get("rating"))
    required = size(rating)
    capacity = size(m.get("rating"))
    if not required:
        no.append("请核对工模机安")
    if not capacity:
        no.append("请核对机台机安")
    if required and capacity and required > capacity:
        no.append(f"工模 {rating} 大于机台 {capacity:g}A，禁止大模上小机")
    for key, title in [
        ("kind", "机型"),
        ("arm", "机械手"),
        ("screw", "螺杆"),
        ("fixture", "夹具"),
    ]:
        need = (r.get(key) or "").strip().upper()
        if need in ("", "0", "无", "无需", "不需要"):
            continue
        offered = (m.get(key) or "").strip().upper()
        if not offered or offered in ("未知", "待核", "尚未确认"):
            check.append(title + "能力待确认")
        elif not capability_matches(key, need, offered):
            no.append(title + "不匹配")
    if changeover_rate(data, rating) is None:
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
        **({"checkMaterial": True} if review else {}),
    }


def amount(r, done):
    left = r["qty"] - done
    remain = max(left, 0)
    return {
        "done": done,
        "left": left,
        "kg": float(Decimal(str(r["weight"])) * remain * Decimal(".00101"))
        if not r.get("missingMaster") and r.get("weight") is not None
        else None,
        "value": float(Decimal(str(r["price"])) * remain)
        if r.get("price") is not None
        else None,
    }


def production_status(row, done):
    # Production is a projection. Preserve the underlying interruption and
    # assignment in the draft in case a shift total is corrected later.
    if row["status"] != "已归档" and done >= row["qty"]:
        return "已完工"
    return row["status"]


def ordered(orders):
    return sorted(orders.values(), key=lambda r: (r.get("rank", 0), r["id"]))


def scheduled(orders, totals):
    for row in ordered(orders):
        if (
            row.get("machine")
            and not row.get("detached")
            and row.get("status") not in HOLD
            and row["qty"] > totals.get(row["id"], 0)
        ):
            yield row


def refresh_running(data, totals):
    """Only an eligible unfinished queue head can be running, once per tool."""
    orders = data["orders"]
    output = data["_localOutput"]
    for row in orders.values():
        if row.get("status") == "生产中":
            row["status"] = "已排" if row.get("machine") else "待排"
    if not output:
        return
    installed = {
        state["tool"].upper(): mid
        for mid, machine in data["machines"].items()
        if (state := data.get("mounted", {}).get(mid, machine)).get("tool")
    }
    seen = set()
    running = {}
    for row in scheduled(orders, totals):
        mid = row["machine"]
        if mid in seen:
            continue
        seen.add(mid)
        oid = row["id"]
        if oid not in output or row["status"] != "已排":
            continue
        tool = row["tool"].upper()
        if installed.get(tool, mid) != mid:
            continue
        if fit(data, row, data["machines"][mid])["level"] != "可接":
            continue
        # If the same physical mold has slips on two machines, the latest
        # effective shift wins unless a recorded installation rules it out.
        if tool not in running or output[oid] > output[running[tool]]:
            running[tool] = oid
    for oid in running.values():
        orders[oid]["status"] = "生产中"


def working(t, holidays):
    if not holidays or (t.date() == date.min and t.hour < 8):
        return t
    while (t - timedelta(hours=8)).date().isoformat() in holidays:
        day = (t - timedelta(hours=8)).date()
        if day == date.max:
            # Mark this queue blocked in plan(), like any impossible end date.
            return datetime.combine(date.max, time.max)
        t = datetime.combine(day + timedelta(days=1), time(8))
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


def same_color(a, b):
    """Hand entry, the workbook and released snapshots encode blanks differently."""

    def value(row, key):
        raw = row.get(key)
        return "" if raw is None else str(raw).strip()

    return all(value(a, key) == value(b, key) for key in ("color", "powder"))


def transitions(data, r, prev):
    if r.get("status") == "生产中":
        return 0, "生产中", []
    new = not prev or r["tool"] != prev.get("tool")
    color = not prev or not same_color(r, prev)
    rates = changeover_rate(data, r.get("rating")) or (None, None)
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


def previous_run(data, mid):
    """Preparation evidence only. It never serves as a physical handover."""
    state = data.get("mounted", {}).get(mid, data["machines"][mid])
    return state if state.get("tool") else data.get("_previousRuns", {}).get(mid, state)


def shared_heads(rows):
    """Only two opposing heads can make a bilateral, cycle-free reservation."""
    heads = {}
    for row in rows:
        heads.setdefault(row["machine"], row)
    tools = defaultdict(list)
    for mid, row in heads.items():
        tools[row["tool"]].append([mid, row["id"]])
    return {tool: pair for tool, pair in tools.items() if len(pair) == 2}


def machine_ready(data, mid, at):
    available = data["machines"][mid].get("available")
    return max(at, data.get("_startAt", {}).get(mid, at),
               datetime.fromisoformat(available) if available else at)


def priority_wait(data, pair, at):
    first, second = (machine_ready(data, mid, at) for mid, _ in pair)
    return (first - second).total_seconds()


def active_priorities(data, heads, totals, at):
    """A confirmation never extends the wait beyond the compared scenario."""
    rules = data.get("toolPriority")
    if not rules:
        return {}
    mounted = {
        mid: data.get("mounted", {}).get(mid, machine).get("tool")
        for mid, machine in data["machines"].items()
    }
    issues = {x["machine"] for x in data.get("floorIssues", {}).values()}
    valid = {}
    for tool, rule in rules.items():
        pair = rule["pair"]
        if tool not in heads or sorted(pair) != sorted(heads[tool]) or tool in mounted.values():
            continue
        if priority_wait(data, pair, at) > rule["maxWait"]:
            continue
        for mid, oid in pair:
            row = data["orders"][oid]
            if (
                mounted[mid] or mid in issues or oid in totals or row["status"] != "已排"
                or row.get("locked") or row.get("linked") or row.get("loan")
                or row.get("shipment") or not row.get("target")
                or fit(data, row, data["machines"][mid])["level"] != "可接"
            ):
                break
        else:
            valid[tool] = rule
    return valid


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
    for r in scheduled(orders, totals):
        queues[r["machine"]].append(r)
    starts = {mid: max(at, data.get("_startAt", {}).get(mid, at)) for mid in queues}
    for mid, when in data.get("_startAt", {}).items():
        if mid in data["machines"] and (tool := previous_run(data, mid).get("tool")):
            free[tool] = max(at, when)
    # A historical planning anchor on a different machine cannot outrun
    # physical work that has already started on an advanced queue.
    for mid, queue in queues.items():
        if queue[0].get("status") == "生产中":
            free[queue[0]["tool"]] = starts[mid]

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

    # A confirmed pair affects only these two exact heads. Release the yielding
    # head into the normal heap after the preferred head reserves its tool.
    held = {}
    if data.get("toolPriority"):
        heads = shared_heads(q[0] for q in queues.values())
        for rule in active_priorities(data, heads, totals, at).values():
            (first, _), (second, _) = rule["pair"]
            held[first] = second
    waiting = set(held.values())

    def begin(mid):
        enqueue(mid, 0, machine_ready(data, mid, at))

    for mid in queues:
        if mid not in waiting:
            begin(mid)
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
        prev = queue[i - 1] if i else previous_run(data, mid)
        # A matching previous order does not imply the mold remained installed.
        if location.get(row["tool"], mid) != mid:
            prev = {**prev, "tool": None}
        setup, change, issues = transitions(data, row, prev)
        if i and slots[queue[i - 1]["id"]].get("blocked"):
            issues.append("上单时间待核")
        if row.get("status") == "生产中" and (i or when > starts[mid]):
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
            try:
                started = working(advance(when, setup, off), off)
                finished = advance(
                    started,
                    ceil((row["qty"] - totals.get(rid, 0)) * 1440 / row["target"]),
                    off,
                )
                stock = finished + timedelta(days=3)
            except OverflowError:
                # Keep the board usable, including the catalog correction entry.
                issues.append("预计日期超出范围，请核对需啤数、日产量和排期基准")
                slot["blocked"] = True
                if i == 0 and mid in held:
                    begin(held[mid])
                enqueue(mid, i + 1, when)
                continue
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
                wait=round((when - starts[mid]).total_seconds() / 60),
            )
            location[row["tool"]] = mid
            free[row["tool"]] = finished
            continue_after = finished
        if i == 0 and mid in held:
            begin(held[mid])
        enqueue(mid, i + 1, continue_after)
    return slots


def move(data, ids, mid, before="", *, totals, stamp=None):
    require(mid in data["machines"], "请选择本厂机台")
    orders = data["orders"]
    require(
        ids and len(ids) == len(set(ids)) and all(i in orders for i in ids),
        "订单不存在或重复",
    )
    for i in ids:
        r = orders[i]
        require(r["qty"] > totals.get(i, 0), "已完工")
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
        not any(
            (r.get("locked") or r.get("status") == "生产中")
            and r["qty"] > totals.get(r["id"], 0)
            for r in queue[pos:]
        ),
        "请插到锁定及在制任务之后",
    )
    reassigned = set()
    interrupted = set()
    was_queued = False
    for i in ids:
        old = orders[i]
        require(
            not any(
                a.get("locked")
                and a["qty"] > totals.get(a["id"], 0)
                and a.get("machine") == old.get("machine")
                and a["rank"] > old["rank"]
                for a in orders.values()
                if old.get("machine")
            ),
            "移动会改变后方锁定任务",
        )
        if old.get("machine") and not old.get("detached"):
            was_queued = True
        if old.get("detached") or (old.get("machine") and old["machine"] != mid):
            reassigned.add(i)
            if i in data.get("_localOutput", {}):
                interrupted.add(old["machine"])
        old.pop("detached", None)
        old.update(machine=mid, status="已排")
    queue[pos:pos] = [orders[i] for i in ids]
    for j, r in enumerate(queue):
        r["rank"] = j + 1
    if stamp and reassigned:
        data.setdefault("runAfter", {}).update(dict.fromkeys(reassigned, stamp))
    if interrupted:
        # A transfer of a reported line cannot reveal an older, unrelated
        # installation on the vacated machine. Trials share the source maps.
        data["_previousRuns"] = {
            k: r
            for k, r in data.get("_previousRuns", {}).items()
            if k not in interrupted
        }
        if stamp:
            data.setdefault("stationRunAfter", {}).update(
                dict.fromkeys(interrupted, stamp)
            )
    if data.get("_localOutput") and (was_queued or before):
        if reassigned:
            # Trial positions share the source view. Do not consume its evidence.
            data["_localOutput"] = {
                i: value
                for i, value in data["_localOutput"].items()
                if i not in reassigned
            }
        refresh_running(data, totals)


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
        # A previously waiting line can become the head in the proposal.
        # Protect tasks which were already running in the source schedule.
        was_running = (before.get(i) or {}).get("change") == "生产中"
        if (r.get("locked") or was_running) and before.get(i) != after.get(i):
            return False
    return True


def trial(data, totals, at, ids, mid="", before="", moves=None, *, suggestions=True):
    from .planning import simulate

    return simulate(data, totals, at, ids, mid, before, moves or [], suggestions)
