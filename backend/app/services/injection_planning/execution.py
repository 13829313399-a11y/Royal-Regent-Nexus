"""Factory-serialized production events and shift reports. Published snapshots are never rewritten."""

from datetime import datetime, time, timedelta
from fastapi import HTTPException
from app.models.injection_planning import tables as T
from .daily_facts import Facts, execution_state, stamp
from .ledger import command, eq, find, insert, now
from .master_data import effective
from .preview import SHANGHAI
from .schedule import occupied

QUALITY = {"sample_pass", "sample_fail", "trial_pass", "trial_fail"}
MATERIAL = {"material_ready", "material_withdrawn"}


def reject(msg, status=422):
    raise HTTPException(status, msg)


def gate(facts, demand, state):
    fields = facts.demand(demand)
    if not state["material"] or state["hold"]:
        reject("物料未齐或任务暂停")
    if not facts.settings.get("fields", {}).get("quality_release"):
        reject("质量放行规则待核实")
    for key, result in (("sample_required", "sample"), ("trial_required", "assembly")):
        if (
            fields.get(key) is None
            or (fields[key] and state[result] is not True)
            or state[result] is False
        ):
            reject("签板或试装尚未放行")


def resource_history(facts, demand, machine, mold, at):
    for other, events in facts.events.items():
        if other == demand:
            continue
        # A later completed task's occupancy may also overlap a backdated start.
        since = None
        for e in events:
            detail = e["detail"]
            if e["kind"] in (
                "setup",
                "color_change",
                "trial",
                "start",
                "resume",
                "downtime",
            ) and (
                detail.get("machine_id") == machine or detail.get("mold_id") == mold
            ):
                if since is None:
                    since = e["occurred_at"]
            elif e["kind"] == "finish" and since is not None:
                if e["occurred_at"] > at:
                    reject("该时段已有其他任务的机台或实体模实绩", 409)
                since = None
        if since is not None:
            reject("资源仍由另一实际任务占用", 409)
    for other in facts.candidates:
        if (
            other != demand
            and (resources := occupied(facts, other))
            and (resources[0] == machine or resources[1] == mold)
        ):
            reject("其他任务尚未释放机台或实体模", 409)


def act(db, scope, demand, body, verify=None):
    kind = body.event
    action = (
        "material_ready"
        if kind in MATERIAL
        else "quality_confirm"
        if kind in QUALITY
        else "execution_write"
    )

    def apply(rev):
        facts = Facts(db, scope)
        fields = facts.demand(demand)
        if not fields:
            reject("未核实的需求不能办理生产操作")
        at = stamp(body.at)
        if at > now():
            reject("实际发生时间不能在未来")
        events = facts.events.get(demand, [])
        if events and at < events[-1]["occurred_at"]:
            reject("发生时间早于本需求已登记的事件", 409)
        if any(at < o["cutoff"] for o in facts.openings.get(demand, [])):
            reject("实际事件早于接管截止")
        task = facts.published_tasks.get(demand)
        if body.expected_task_id and (not task or task["id"] != body.expected_task_id):
            reject("正式任务已变更", 409)
        if not task and kind not in MATERIAL | {"hold", "release_hold"}:
            reject("请先发布本厂任务")
        state = facts.status(demand)
        status = state["state"]
        if status == "finished":
            reject("已完工任务仅可办理报工更正或补数")
        if kind == "material_withdrawn" and not state["material"]:
            reject("目前尚未确认齐料")
        if kind == "material_ready" and state["material"]:
            reject("已确认齐料", 409)
        if kind in QUALITY:
            if not facts.settings.get("fields", {}).get("quality_release"):
                reject("质量放行政策待核实")
            key = "sample_required" if kind.startswith("sample") else "trial_required"
            if fields.get(key) is not True:
                reject("此需求未核定该项检查为必需")
        if kind == "release_hold" and not state["hold"]:
            reject("任务尚未暂停")
        if kind == "hold" and state["hold"]:
            reject("任务已暂停", 409)
        if kind in ("setup", "color_change", "trial", "start", "resume"):
            if not state["material"] or state["hold"]:
                reject("物料未齐或任务暂停")
            for other in facts.published_tasks.values():
                if (
                    other["machine_id"] == task["machine_id"]
                    and other["sequence"] < task["sequence"]
                    and facts.status(other["demand_id"])["state"] != "finished"
                ):
                    reject("同机前序任务尚未完工释放", 409)
            resource_history(facts, demand, task["machine_id"], task["mold_id"], at)
        if kind in ("setup", "color_change", "trial", "start", "resume"):
            from .compatibility import failures, resource_checks

            changed = failures(resource_checks(facts, task, facts.row(demand, task=task)))
            hard = [
                msg
                for code, msg in changed
                if code in ("H01", "H02", "H03", "H04", "H05", "H06", "H07")
                or (code == "H09" and ("机台" in msg or "实体模" in msg))
            ]
            if hard:
                reject("开工前复验 · " + "；".join(hard))
        if kind in ("start", "resume"):
            gate(facts, demand, state)
        transitions = {
            "setup": {"queued", "setup"},
            "color_change": {"queued", "setup", "trial"},
            "trial": {"queued", "setup", "trial"},
            "start": {"queued", "trial", "setup"},
            "resume": {"downtime"},
            "downtime": {"running", "setup", "trial"},
            "finish": {"running", "downtime", "trial", "setup"},
        }
        if kind in transitions and status not in transitions[kind]:
            reject("当前执行状态不能办理所选操作", 409)
        detail = (
            {
                "machine_id": task["machine_id"],
                "mold_id": task["mold_id"],
                "process_version": task["process_version"],
            }
            if task
            else {}
        )
        if kind == "finish":
            row = facts.row(demand)
            if row["remaining"] is None or row["remaining"] != 0:
                reject("仍有欠数或期初待核，无法确认完工")
        next_event = {"kind": kind, "occurred_at": at, "detail": detail}
        after = execution_state([*events, next_event])
        detail["batch_allowed"] = bool(
            after["state"] == "running"
            and after["material"]
            and not after["hold"]
            and all(
                fields.get(k) is not None
                and (not fields[k] or after[s] is True)
                and after[s] is not False
                for k, s in (
                    ("sample_required", "sample"),
                    ("trial_required", "assembly"),
                )
            )
        )
        hypothetical = {**next_event, "task_id": task["id"] if task else None}
        if not detail["batch_allowed"]:
            for registered in facts.reports.get(demand, []):
                if registered["net"] <= 0 or at >= registered["end_at"]:
                    continue
                works = eligible_work(
                    facts,
                    demand,
                    [*events, hypothetical],
                    registered["start_at"],
                    min(registered["end_at"], now()),
                )
                if not any(
                    w["detail"]["machine_id"] == registered["machine_id"]
                    and w["detail"]["mold_id"] == registered["mold_id"]
                    for w in works
                ):
                    reject(
                        "此事件会消除已确认报工的有效作业时段，请先核对并更正原报工",
                        409,
                    )
        ident = insert(
            db,
            "events",
            scope.factory,
            demand_id=demand,
            task_id=task["id"] if task else None,
            kind=kind,
            occurred_at=at,
            actor=scope.user.id,
            reason=body.reason,
            revision=rev,
            detail=detail,
        )
        return {"id": ident, "demand_id": demand, "event": kind}

    return command(db, scope, action, body, demand, apply, verify)


def shift_window(db, facts, day, label):
    dt = datetime.combine(day, time(12), SHANGHAI)
    if not facts.settings:
        reject("厂区参数未核实")
    conf = effective(db, facts.factory, facts.settings["master_id"], stamp(dt))
    if not conf:
        reject("业务日未配置班次")
    shift = facts.linked(conf["fields"], "shift")
    if not shift:
        reject("班次版本未配置")
    window = next(
        (v for v in shift["fields"].get("shift_windows", []) if v["label"] == label),
        None,
    )
    if not window:
        reject("该班界待核实")
    a = datetime.combine(day, time.fromisoformat(window["start"]), SHANGHAI)
    b = datetime.combine(day, time.fromisoformat(window["end"]), SHANGHAI)
    if b <= a:
        b += timedelta(days=1)
    for instant in (a, b - timedelta(microseconds=1)):
        cfg = effective(db, facts.factory, conf["master_id"], stamp(instant))
        ver = effective(db, facts.factory, shift["master_id"], stamp(instant))
        if not cfg or cfg["id"] != conf["id"] or not ver or ver["id"] != shift["id"]:
            reject("班次跨版本界限，须先核对")
    return stamp(a), stamp(b), shift["id"]


def eligible_work(facts, demand, events, a, until):
    eligible = []
    active_job = None
    for i, e in enumerate(events):
        if e["kind"] in ("start", "resume"):
            active_job = e
        if e["kind"] in ("finish", "downtime"):
            active_job = None
        if not active_job:
            continue
        allowed = e["detail"].get("batch_allowed")
        if allowed is None:
            state = execution_state(events[: i + 1])
            try:
                gate(facts, demand, state)
            except HTTPException:
                continue
            allowed = state["state"] == "running"
        stop = events[i + 1]["occurred_at"] if i + 1 < len(events) else until
        if allowed and max(e["occurred_at"], a) < min(stop, until):
            eligible.append(active_job)
    return eligible


def save_report(db, scope, demand, body, facts, reason, rev):
    facts.demand(demand)
    openings = facts.openings.get(demand, [])
    if len(openings) != 1:
        reject("报工须有唯一已核实的有效啤期初")
    a, b, shift = shift_window(db, facts, body.business_date, body.shift)
    teams = facts.versions[shift]["fields"].get("shift_teams") or []
    if body.team is not None and body.team not in teams:
        reject("班组不在该班次版本已核目录内")
    if a < openings[0]["cutoff"]:
        reject("所选班次已在期初范围或跨接管截止")
    until = min(b, now())
    if until <= a:
        reject("所选班次尚未开始")
    events = facts.events.get(demand, [])
    eligible = eligible_work(facts, demand, events, a, until)
    if not eligible:
        reject("该班次缺少已放行的批量生产时段；试啤不计入有效量")
    matches = [
        e
        for e in eligible
        if not body.expected_task_id or e["task_id"] == body.expected_task_id
    ]
    if not matches and body.expected_task_id:
        published = facts.published_tasks.get(demand)
        if published and published["id"] == body.expected_task_id:
            matches = [
                e
                for e in eligible
                if e["detail"]["machine_id"] == published["machine_id"]
                and e["detail"]["mold_id"] == published["mold_id"]
            ]
    if not matches:
        reject("该班实际任务与所选版本不一致", 409)
    task = find(db, "tasks", scope.factory, matches[-1]["task_id"])
    if any(
        r["machine_id"] == task["machine_id"]
        and r["business_date"] == str(body.business_date)
        and r["shift"] == body.shift
        for r in facts.reports.get(demand, [])
    ):
        reject("该需求机台班次已报，请使用关联更正", 409)
    ident = insert(
        db,
        "reports",
        scope.factory,
        demand_id=demand,
        task_id=task["id"],
        machine_id=task["machine_id"],
        mold_id=task["mold_id"],
        shift_version=shift,
        business_date=str(body.business_date),
        shift=body.shift,
        start_at=a,
        end_at=b,
        initial=body.effective_shots,
        net=body.effective_shots,
        version=1,
        actor=scope.user.id,
        reason=reason,
        recorded_at=now(),
    )
    machine = effective(db, scope.factory, task["machine_id"], a)
    target = (
        facts.target(
            machine["fields"],
            facts.versions.get(task["process_version"], {}).get("fields", {}),
        )
        if machine
        else None
    )
    hours = (
        datetime.fromisoformat(b) - datetime.fromisoformat(a)
    ).total_seconds() / 3600
    from decimal import Decimal

    shift_target = (
        str(target * Decimal(str(hours)) / 24) if target is not None else None
    )
    insert(
        db,
        "events",
        scope.factory,
        demand_id=demand,
        task_id=task["id"],
        kind="shift_summary",
        occurred_at=now(),
        actor=scope.user.id,
        reason=reason,
        revision=rev,
        detail={
            "report_id": ident,
            "machine_id": task["machine_id"],
            "business_date": str(body.business_date),
            "shift": body.shift,
            "team": body.team,
            "target": shift_target,
            "reasons": list(dict.fromkeys(body.shortfall_reasons)),
        },
    )
    return {"id": ident, "demand_id": demand, "net": body.effective_shots, "version": 1}


def report(db, scope, demand, body, verify=None):
    def apply(rev):
        return save_report(db, scope, demand, body, Facts(db, scope), body.reason, rev)

    return command(db, scope, "report_write", body, demand, apply, verify)


def correct(db, scope, ident, body, verify=None):
    def apply(_):
        row = find(db, "reports", scope.factory, ident, lock=True)
        net = row["net"] + body.delta
        if row["version"] != body.expected_version:
            reject("原报工已被更正", 409)
        if not 0 <= net <= 2147483647:
            reject("更正后本笔有效啤数超出范围")
        if net > 0 and row["net"] == 0:
            fact = Facts(db, scope)
            works = eligible_work(
                fact,
                row["demand_id"],
                fact.events.get(row["demand_id"], []),
                row["start_at"],
                min(now(), row["end_at"]),
            )
            if not any(
                w["detail"]["machine_id"] == row["machine_id"]
                and w["detail"]["mold_id"] == row["mold_id"]
                for w in works
            ):
                reject("该班次没有可归属的有效作业时段", 409)
        version = row["version"] + 1
        t = T["reports"]
        db.execute(
            t.update()
            .where(eq(t, scope.factory, ident))
            .values(version=version, net=net)
        )
        change = insert(
            db,
            "report_changes",
            scope.factory,
            report_id=ident,
            delta=body.delta,
            after_version=version,
            actor=scope.user.id,
            recorded_at=now(),
            reason=body.reason,
        )
        return {"id": change, "report_id": ident, "version": version, "net": net}

    return command(db, scope, "report_correct", body, ident, apply, verify)


def report_batch(db, scope, body, verify=None):
    def apply(rev):
        facts = Facts(db, scope)
        registered = []
        for i, item in enumerate(body.entries, 1):
            try:
                result = save_report(
                    db, scope, item.demand_id, item, facts, body.reason, rev
                )
                # Include writes made earlier in this transaction in the duplicate check.
                facts.reports[item.demand_id].append(
                    find(db, "reports", scope.factory, result["id"])
                )
                registered.append(result)
            except HTTPException as exc:
                raise HTTPException(
                    exc.status_code, f"第 {i} 行 · {exc.detail}"
                ) from exc
        return {"reports": registered, "count": len(registered)}

    return command(db, scope, "report_write", body, "shift-batch", apply, verify)
