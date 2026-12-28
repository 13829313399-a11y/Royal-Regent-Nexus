"""Fact-based handovers against the published snapshot, independent of shot entry."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from json import dumps

from .engine import require

ISSUE_TYPES = ("物料未到", "模具异常", "机台故障", "工艺异常", "缺夹具")


def installed(data, mid):
    state = data.get("mounted", {}).get(mid)
    if state is not None:
        return state
    machine = data["machines"][mid]
    return {
        "tool": machine.get("tool") or "",
        "color": machine.get("color"),
        "powder": machine.get("powder"),
    }


def occupancy(data, tool, except_mid=""):
    return any(
        mid != except_mid
        and installed(data, mid).get("tool", "").upper() == tool.upper()
        for mid in data["machines"]
    )


def installed_group(queue, state, head):
    """One uninterrupted installation in the published order, including completed lines."""
    tool = state["tool"]
    if not tool:
        return []
    index = next(
        (
            i
            for i, r in enumerate(queue)
            if r["id"] == state.get("line") and r["tool"] == tool
        ),
        None,
    )
    if index is None:
        # An initial installation can predate the first release. A later A
        # beyond a pending B is never part of the current A → B → A segment.
        limit = queue.index(head) + 1 if head else len(queue)
        index = next(
            (i for i in range(limit - 1, -1, -1) if queue[i]["tool"] == tool), None
        )
    if index is None:
        return []
    first = last = index
    while first > 0 and queue[first - 1]["tool"] == tool:
        first -= 1
    while last + 1 < len(queue) and queue[last + 1]["tool"] == tool:
        last += 1
    return queue[first : last + 1]


def _net_runs(data, factory, shots, eligible, *, check_shift=False):
    """Last shift with net local output for each uninterrupted line and station."""
    # Corrections can arrive on a different station. Cap this run at each
    # shift's net along the way, so a reversed slip cannot be revived later.
    balances = Counter()
    on_station = Counter()
    last = {}
    stations = data.get("runStations", {})
    for shot in shots:
        if shot.line not in eligible or shot.factory != factory or shot.shift == "期初":
            continue
        key = (shot.line, shot.day, shot.shift)
        balances[key] += shot.qty
        start, station = eligible[shot.line]
        # A slip entered after a restart can belong to an earlier shift.
        # The cutoff itself is excluded for a run, inclusive for release colors.
        counts = shot.stamp >= start
        if check_shift and start:
            counts = (
                shot.stamp > start
                and _shift_end(shot.day, shot.shift == "夜班") > start
            )
        if counts and stations.get(shot.id, station) == station:
            on_station[key] += shot.qty
            if shot.qty > 0:
                last[key] = shot.stamp
        if shot.qty < 0:
            on_station[key] = max(0, min(on_station[key], balances[key]))
    result = {}
    for key, qty in on_station.items():
        if qty > 0:
            line, day, shift = key
            result[line] = max(result.get(line, ()), (day, shift == "夜班", last[key]))
    return result


def _shift_end(day, night):
    return (
        datetime.fromisoformat(day) + timedelta(hours=32 if night else 20)
    ).isoformat()


def end_tool_run(data, tool, stamp):
    """An interruption follows the physical mold, even across orders and machines."""
    if tool and stamp:
        key = tool.upper()
        cutoffs = data.setdefault("toolRunAfter", {})
        cutoffs[key] = max(cutoffs.get(key, ""), stamp)


def local_output(data, factory, shots, totals=None):
    """A release is not a machine change. Do not lose actual output on republish."""
    resets = data.setdefault("runAfter", {})
    # Legacy drafts can still have the old station recorded on the slip but
    # no move boundary. Retain that lower bound before publication clears
    # the temporary station mapping used for color changes.
    stations = data.get("runStations", {})
    if stations:
        for shot in shots:
            prior = stations.get(shot.id)
            row = data["orders"].get(shot.line)
            if (
                prior
                and shot.factory == factory
                and row
                and row.get("machine")
                and prior != [row["machine"], row["tool"]]
            ):
                resets[shot.line] = max(resets.get(shot.line, ""), shot.stamp)
    tool_cutoffs = data.get("toolRunAfter", {})
    eligible = {}
    for row in data["orders"].values():
        mid = row.get("machine")
        if (
            not mid
            or row.get("detached")
            or row["status"] in {"已归档", "外发", "等模"}
        ):
            continue
        state = installed(data, mid)
        start = max(
            resets.get(row["id"], ""),
            state.get("downAt") or "",
            tool_cutoffs.get(row["tool"].upper(), ""),
        )
        eligible[row["id"]] = (start, [mid, row["tool"]])
    recorded = _net_runs(data, factory, shots, eligible, check_shift=True)
    result = {}
    for oid, output in recorded.items():
        row = data["orders"][oid]
        mid = row["machine"]
        # Late completion of a paused task also advances this machine's
        # clock. It does not prove the mold is still on the machine.
        if totals is not None and totals.get(oid, 0) >= row["qty"]:
            advanced = data.setdefault("advancedAt", {})
            advanced[mid] = max(advanced.get(mid, ""), output[2])
        tool = installed(data, mid)["tool"]
        if row["status"] in {"已排", "生产中"} and (not tool or tool == row["tool"]):
            result[oid] = output
    return result


def completed_runs(data, totals, pub, now):
    """Carry a finished run into the next estimate, never into the floor log."""
    orders = data["orders"]
    released = {r["id"]: r for r in pub.rows} if pub else {}
    latest = {}
    station = {}
    # Keep a lower bound even when a correction later reopens the finished
    # line. Otherwise the running successor jumps back to the old anchor.
    advanced = data.get("advancedAt", {})
    previous = data.get("runFacts", {})
    facts = {}
    for oid, (day, night, stamp) in data["_localOutput"].items():
        row = orders[oid]
        mid, tool = row["machine"], row["tool"]
        cutoff = data.get("stationRunAfter", {}).get(mid)
        if cutoff and (stamp <= cutoff or _shift_end(day, night) <= cutoff):
            continue
        # Retain the context of an uninterrupted run, including corrections
        # after the line leaves the release. Zero net output or a real
        # interruption removes it from _localOutput and clears the context.
        fact = previous.get(oid)
        if not fact or fact["machine"] != mid or fact["tool"] != tool:
            approved = released.get(oid, {})
            if approved.get("machine") == mid and approved.get("tool") == tool:
                row = approved
            fact = {
                k: row.get(k)
                for k in (
                    "id",
                    "machine",
                    "tool",
                    "color",
                    "powder",
                    "material",
                    "rank",
                )
            }
        facts[oid] = fact
        key = (day, night, fact["rank"] or 0, stamp, oid)
        if mid not in latest or key > latest[mid][0]:
            latest[mid] = (key, fact)
        station[tool] = max(station.get(tool, ()), (day, night, stamp, mid))
    data["runFacts"] = facts
    data["_startAt"] = {
        mid: max(now, datetime.fromisoformat(stamp)).replace(second=0, microsecond=0)
        for mid, stamp in advanced.items()
    }
    prior = {}
    installed_tools = {installed(data, mid)["tool"] for mid in data["machines"]}
    for mid, (_, row) in latest.items():
        tool, oid = row["tool"], row["id"]
        physical = data["tools"].get(tool, {})
        if (
            totals.get(oid, 0) >= orders[oid]["qty"]
            and station[tool][-1] == mid
            and tool not in installed_tools
            and not physical.get("away")
            and not physical.get("inUseElsewhere")
        ):
            prior[mid] = {
                k: row.get(k) for k in ("tool", "color", "powder", "material")
            }
    data["_previousRuns"] = prior


def with_run_colors(data, factory, pub, shots, totals):
    """Project the last color actually run without modifying the installation.

    A shift slip can arrive out of order. Count net local output since both
    publication and installation, then follow the published run, never draft
    order or draft color. Starting from the baseline makes corrections reversible.
    """
    if not pub or not shots:
        return data
    queues = defaultdict(list)
    for row in pub.rows:
        queues[row["machine"]].append(row)
    runs = {}
    eligible = {}
    for mid, queue in queues.items():
        state = installed(data, mid)
        if not state["tool"]:
            continue
        head = next((r for r in queue if totals.get(r["id"], 0) < r["qty"]), None)
        runs[mid] = installed_group(queue, state, head)
        start = max(pub.stamp, state.get("upAt") or "")
        for r in runs[mid]:
            oid = r["id"]
            live = data["orders"].get(oid)
            if (
                live
                and live.get("withdrawn", 0) < pub.version
                and data.get("unloaded", {}).get(oid, 0) < pub.version
            ):
                eligible[oid] = (start, [mid, state["tool"]])
    if not eligible:
        return data
    produced = _net_runs(data, factory, shots, eligible)
    mounted = data.get("mounted", {}).copy()
    for mid, group in runs.items():
        last = next((r for r in reversed(group) if r["id"] in produced), None)
        if last:
            mounted[mid] = {
                **installed(data, mid),
                "color": last.get("color"),
                "powder": last.get("powder"),
            }
    return {**data, "mounted": mounted}


def steps(data, rows, version, held, visible_ids):
    by = defaultdict(list)
    for r in rows:
        by[r["machine"]].append(r)
    result = {}
    for mid in data["machines"]:
        state = installed(data, mid)
        tool = state["tool"]
        queue = by[mid]
        if not version or not (queue or tool or state.get("downAt") or mid in held):
            continue
        # Physical unloading follows the published run even while a stopped
        # machine hides tasks. Only visible lines may be shown or mounted.
        head = next((r for r in queue if r["left"] > 0), None)
        group = installed_group(queue, state, head)
        active = [r for r in queue if r["id"] in visible_ids and r["left"] > 0]
        showing = [r for r in group if r["id"] in visible_ids]
        outstanding = [r for r in showing if r["left"] > 0]
        current = outstanding[0] if outstanding else showing[-1] if showing else None
        # A replacement release may have withdrawn the original line.
        if tool and not group and state.get("line"):
            prior = data["orders"].get(state["line"])
            if (
                prior
                and prior.get("machine") == mid
                and prior["tool"] == tool
                and not prior.get("detached")
                and prior["status"] not in {"已归档", "外发", "等模"}
            ):
                group = [prior]
        continues = len(outstanding) > 1
        group_ids = {r["id"] for r in group}
        target = next((r for r in active if r["id"] not in group_ids), None)
        next_row = outstanding[1] if continues else target
        action = "down" if tool else "up" if target else ""
        blocked = ""
        if action == "up" and occupancy(data, target["tool"], mid):
            blocked = "实物模具仍在其他机台，请先确认下模"
        last_only = bool(action == "down" and not target and outstanding)
        status = {
            "tool": tool,
            "currentId": current["id"] if current else "",
            "nextId": next_row["id"] if next_row else "",
            "nextTool": next_row["tool"] if next_row else "",
            "afterId": target["id"] if target else "",
            "groupIds": [r["id"] for r in group],
            "action": action,
            "blocked": blocked,
            "continues": continues,
            "lastOnly": last_only,
            "held": mid in held,
            **{
                k: state[k]
                for k in ("upAt", "upBy", "downAt", "downBy", "previous")
                if state.get(k)
            },
        }
        status["token"] = sha256(
            dumps([version, mid, status, state.get("nonce")], sort_keys=True).encode()
        ).hexdigest()[:32]
        result[mid] = status
    return result


def preparations(data, factory, pub, rows, steps, shots):
    """Near-term work on released lines only. A reminder is not an instruction to unload."""
    if not pub:
        return []
    now = data["_asOf"]
    morning = now.replace(hour=8, minute=0, second=0, microsecond=0)
    start = morning + timedelta(
        hours=-12 if now.hour < 8 else 12 if now.hour >= 20 else 0
    )
    end = start + timedelta(hours=12)
    pending = {r["id"]: r for r in rows if r["left"] > 0}
    eligible = {
        oid: (
            max(pub.stamp, steps[r["machine"]].get("upAt") or ""),
            [r["machine"], r["tool"]],
        )
        for oid, r in pending.items()
    }
    runs = _net_runs(data, factory, shots, eligible)
    result, previous = [], {}
    for oid, r in pending.items():
        mid = r["machine"]
        step = steps[mid]
        ahead = previous.get(mid)
        previous[mid] = r
        if (
            step["held"]
            or not r.get("prepare")
            or r.get("change") not in ("转模", "转模转色", "转色")
        ):
            continue
        if oid in runs and _shift_end(*runs[oid][:2]) > eligible[oid][0]:
            continue
        if (
            r["change"] != "转色"
            and oid == step["currentId"]
            and step["tool"] == r["tool"]
        ):
            continue
        when = datetime.fromisoformat(r["prepare"])
        if when >= end + timedelta(hours=12):
            continue
        result.append(
            {
                "id": oid,
                "machine": mid,
                "prepare": r["prepare"],
                "period": "已到计划时间"
                if when <= now
                else "本班"
                if when < end
                else "下一班",
                "ahead": ahead["id"] if ahead else "",
                "occupied": occupancy(data, r["tool"], mid),
            }
        )
    return sorted(result, key=lambda x: (x["prepare"], x["machine"]))


def confirm(data, floor, p, actor, stamp):
    mid = p["machine"]
    step = floor["steps"].get(mid)
    require(
        step
        and p.get("release") == floor["version"]
        and p.get("token") == step["token"],
        "交接或发布安排已变化，请刷新核对",
        409,
    )
    kind = p["operation"]
    require(kind in {"up", "down", "issue"}, "请选择交接动作")
    current = step["currentId"]
    target = step["afterId"]
    after = next((r for r in floor["rows"] if r["id"] == target), None)
    event = {
        "machine": mid,
        "operation": kind,
        "release": floor["version"],
        "ids": list(dict.fromkeys([*step["groupIds"], *([target] if target else [])])),
        "fromTool": step["tool"],
        "toTool": after["tool"] if after else "",
        "currentId": current,
        "nextId": target,
    }
    if kind == "issue":
        category = p.get("category", "")
        require(category == "" or category in ISSUE_TYPES, "请核对现场异常类型")
        note = p.get("note", "")
        require(isinstance(note, str), "请核对异常说明")
        note = note.strip() or category
        require(
            0 < len(note) <= 400,
            "请填写 400 字内的异常说明",
        )
        line = p.get("line", current or step["nextId"])
        allowed = {current, step["nextId"], target}
        allowed.update(
            item["id"]
            for item in floor.get("preparations", [])
            if item["machine"] == mid
        )
        require(line in allowed, "现场任务已变更，请核对后反馈", 409)
        subject = next(
            (r for r in floor["rows"] if r["machine"] == mid and r["id"] == line), None
        )
        require(not line or subject, "现场任务已撤下，请核对后反馈", 409)
        alerts = data.setdefault("floorIssues", {})
        require(
            not any(
                a["machine"] == mid
                and a["note"] == note
                and a.get("category", "") == category
                and (not a.get("line") or a["line"] == line)
                for a in alerts.values()
            ),
            "这条异常已反馈，请勿重复提交",
            409,
        )
        issue = {
            "machine": mid,
            "note": note,
            "category": category,
            "release": floor["version"],
            "line": line,
            "stamp": stamp,
            "actor": actor,
            "tool": subject["tool"] if subject else step["tool"] or step["nextTool"],
            "bill": subject.get("bill") if subject else "",
            "name": subject.get("name") if subject else "",
        }
        alerts[p["key"]] = issue
        return {**event, **issue, "ids": [line] if line else event["ids"]}
    require(kind == step["action"], "现场状态已变化，不能重复确认", 409)
    require(not step["blocked"], step["blocked"], 409)
    state = installed(data, mid)
    if kind == "down":
        if state.get("upAt"):
            event["upAt"] = state["upAt"]
            event["upLine"] = state.get("line")
        end_tool_run(data, step["tool"], stamp)
        for line in step["groupIds"]:
            live = data["orders"][line]
            # Keep the station and the opening balance for the later shift slip.
            if live.get("machine") == mid and live["tool"] == step["tool"]:
                if live["status"] == "生产中":
                    live["status"] = "已排"
                live["detached"] = stamp
            data.setdefault("unloaded", {})[line] = floor["version"]
        state = {
            "tool": "",
            "downAt": stamp,
            "downBy": actor,
            "previous": step["tool"],
            "color": state.get("color"),
            "powder": state.get("powder"),
        }
    else:
        row = next(r for r in floor["rows"] if r["id"] == target)
        require(
            row["machine"] == mid
            and row["left"] > 0
            and not occupancy(data, row["tool"], mid),
            "当前机模状态已变化，请刷新核对",
            409,
        )
        state = {
            **state,
            "tool": row["tool"],
            "mold": row["mold"],
            "color": row.get("color"),
            "powder": row.get("powder"),
            "upAt": stamp,
            "upBy": actor,
            "line": target,
        }
    data.setdefault("mounted", {})[mid] = {**state, "nonce": p["key"]}
    return event
