"""Durable, bounded preview jobs. Solver commands never advance production revision."""

from datetime import datetime, timedelta, timezone
import logging
import os
import sys
import time

from fastapi import HTTPException
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth import AuthSession
from app.models.injection_planning import tables as T
from app.schemas.injection_optimizer import Solve
from app.services.auth import authenticated_session_user
from . import optimizer_image
from .assist_basis import dataset, protected, require_access
from .authz import Scope
from .ledger import command, digest, epoch, eq, find, insert, now, revision
from .local_plan import endpoint, save_verified_draft
from .optimizer_engine import OBJECTIVES, build, chosen_moves, verify
from .optimizer_snapshot import ALGORITHM, RULES, Snapshot, metrics
from .schedule import plan_list

jobs = T["solver_jobs"]
ACTIVE = ("queued", "running", "cancelling")


def identity(scope):
    return digest(
        [
            scope.user.id,
            epoch(scope),
            scope.user.authorization_version,
            (scope.user.identity or {}).get("effective_context_key"),
        ]
    )


def private_job(db, scope, ident, *, lock=False):
    scope.require("plan_write")
    job = find(db, "solver_jobs", scope.factory, ident, lock=lock)
    if job["actor"] != scope.user.id or job["epoch"] != epoch(scope):
        raise HTTPException(404, "本人在本厂没有此项试算")
    return job


def scope_data(db, scope, plan_id, search, pool, offset, limit):
    require_access(scope)
    facts, plan, tasks = dataset(db, scope, plan_id)
    scheduled = {t["demand_id"]: t for t in tasks}
    machines = [
        {"id": mid, "code": facts.code(mid), "name": facts.fields(mid).get("name")}
        for mid, m in facts.masters.items()
        if m["kind"] == "machine"
    ]
    records = []
    text = search.casefold()
    fixed = 0
    for d, master in facts.masters.items():
        if master["kind"] != "demand":
            continue
        job = scheduled.get(d)
        why = protected(facts, job or {"demand_id": d, "locked": False})
        fixed += bool(why)
        if pool == "fixed" and not why or pool == "new" and job:
            continue
        fields = facts.fields(d)
        code = facts.code(d) or ""
        if text and not any(
            text in str(v or "").casefold()
            for v in (code, fields.get("name"), fields.get("order_no"))
        ):
            continue
        src = job or (facts.candidates.get(d) or [{}])[0]
        records.append(
            dict(
                id=d,
                code=code,
                name=fields.get("name"),
                order_no=fields.get("order_no"),
                due=fields.get("due"),
                machine_id=src.get("machine_id"),
                machine=facts.code(src.get("machine_id")),
                sequence=job["sequence"] if job else None,
                fixed=why,
                ready=facts.status(d)["material"],
            )
        )
    records.sort(key=lambda v: (v["code"], v["id"]))
    plans = plan_list(db, scope)["data"] if scope.allows("plan_write") else []
    signed = []
    for d, item in facts.published_tasks.items():
        f = (item.get("snapshot") or {}).get("forecast") or {}
        if f.get("start") and f.get("end"):
            signed.append(
                dict(
                    demand_id=d,
                    code=facts.code(d),
                    selected=False,
                    outside=False,
                    reason="正式发布时签名的作业区间",
                    before=dict(
                        machine_id=item["machine_id"],
                        machine=facts.code(item["machine_id"]),
                        sequence=item["sequence"],
                        locked=item["locked"],
                        start=f["start"],
                        end=f["end"],
                        stock_in=f.get("stock_in"),
                        due=f.get("due"),
                        slack=f.get("slack"),
                    ),
                    after=None,
                )
            )
    signed.sort(key=lambda item: (item["before"]["start"], item["code"]))
    active_slice = [item for item in signed if item["before"]["end"] >= facts.at]
    overview = (active_slice or signed)[0:36]
    facts.consistent(db)
    return dict(
        overview=overview,
        factory_id=scope.factory,
        revision=facts.revision,
        as_of=facts.at,
        plan=plan,
        published=facts.published,
        plans=[
            {k: v[k] for k in ("id", "status", "version", "reason", "base_plan")}
            for v in plans
            if v["id"] == facts.published
            or (v["status"] == "draft" and v["base_plan"] == facts.published)
        ],
        machines=sorted(machines, key=lambda m: (m["code"] or "", m["id"])),
        orders=records[offset : offset + limit],
        total=len(records),
        fixed_count=fixed,
        objectives=OBJECTIVES,
        rules=RULES,
        algorithm=ALGORITHM,
    )


def recover_abandoned(db):
    # A worker holds its slot through cancellation. A dead process has a bounded recovery interval.
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=45)).isoformat(
        timespec="microseconds"
    )
    db.execute(
        jobs.update()
        .where(
            jobs.c.slot.is_not(None),
            jobs.c.expires_at < cutoff,
            jobs.c.updated_at < cutoff,
        )
        .values(
            slot=None,
            state="timed_out",
            stage="工作进程中断或超时，请重新计算",
            updated_at=now(),
        )
    )


def create(db, scope, body, verify_access, replay=None, *, session_id=None):
    scope.require("plan_write")
    if not all(
        sa.inspect(db.get_bind()).has_table(t.name) for t in (jobs, T["solver_images"])
    ):
        raise HTTPException(503, "本环境尚未安装 P4 优化作业表")
    external = settings.injection_optimizer_dispatch == "worker"
    if external and not sa.inspect(db.get_bind()).has_table(T["solver_dispatch"].name):
        raise HTTPException(503, "独立求解服务需要 0210 迁移")
    if external and not session_id:
        raise HTTPException(401, "缺少有效的本厂登录会话")
    req = body.model_dump(mode="json")
    signature = digest([req, replay])
    if body.as_of and body.as_of > datetime.now(timezone.utc):
        raise HTTPException(422, "影子观察时刻不能晚于现在")
    try:
        factory = T["factories"]
        rev = db.execute(
            factory.update()
            .where(factory.c.id == scope.factory)
            .values(revision=factory.c.revision)
            .returning(factory.c.revision)
        ).scalar_one()
        if verify_access:
            verify_access(scope).require("plan_write")
        recover_abandoned(db)
        old = db.execute(
            sa.select(jobs.c.id, jobs.c.request_hash, jobs.c.request).where(
                jobs.c.factory_id == scope.factory,
                jobs.c.actor == scope.user.id,
                jobs.c.epoch == epoch(scope),
                jobs.c.operation_id == body.operation_id,
            )
        ).first()
        if old:
            existing = old.request.get("input", {})
            legacy = (
                not replay
                and not old.request.get("replay")
                and old.request_hash == digest(existing)
                and Solve.model_validate(existing).model_dump(mode="json") == req
            )
            if old.request_hash != signature and not legacy:
                raise HTTPException(409, "此试算操作号已用于其他输入")
            db.commit()
            return old.id, False
        if not replay and rev != body.expected_revision:
            raise HTTPException(409, "厂区修订已更新，请刷新范围")
        occupied = jobs.c.slot.is_not(None)
        if external:
            occupied = sa.and_(occupied, sa.or_(jobs.c.factory_id == scope.factory, jobs.c.slot == "factory-solver"))
        if db.scalar(sa.select(jobs.c.id).where(occupied).limit(1)):
            raise HTTPException(429, "求解资源正在使用，当前试算结束后可再次发起")
        created = now()
        expires = datetime.fromisoformat(created) + timedelta(
            seconds=min(body.budget_seconds, settings.injection_optimizer_max_seconds)
        )
        ident = insert(
            db,
            "solver_jobs",
            scope.factory,
            actor=scope.user.id,
            epoch=epoch(scope),
            operation_id=body.operation_id,
            request_hash=signature,
            request={"input": req, "auth": identity(scope), "replay": replay},
            state="queued",
            stage="等待读取厂区快照",
            progress=0,
            slot=scope.factory if external else "factory-solver",
            created_at=created,
            expires_at=expires.isoformat(timespec="microseconds"),
            updated_at=created,
            result=None,
        )
        if external:
            db.execute(T["solver_dispatch"].insert().values(factory_id=scope.factory, id=ident, session_id=session_id))
        db.commit()
        return ident, True
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(429, "求解资源已被其他会话取得，请稍后重试") from exc
    except BaseException:
        db.rollback()
        raise


def memory_mib():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t)
                for n in (
                    "peak",
                    "working",
                    "quota_pp",
                    "pp",
                    "quota_pn",
                    "pn",
                    "page",
                    "page_peak",
                    "private",
                )
            ]

        c = Counters()
        c.size = ctypes.sizeof(c)
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(c), c.size
        ):
            return c.private / (1024 * 1024)
        return None
    if sys.platform.startswith("linux"):
        with open("/proc/self/status", encoding="ascii") as file:
            for line in file:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    return None


class Stopped(Exception):
    def __init__(self, state, why):
        self.state, self.why = state, why


def run(engine, original, ident, session_id):
    started = time.monotonic()
    state, stage = "completed", "已完成全厂复验"
    metrics_time = {
        "prepare_seconds": 0.0,
        "solve_seconds": 0.0,
        "verify_seconds": 0.0,
        "peak_memory_mib": None,
    }
    result = {
        "variants": [],
        "timings": metrics_time,
        "objectives": OBJECTIVES,
        "algorithm": ALGORITHM,
        "rules": RULES,
    }
    f = original.factory
    cond = eq(jobs, f, ident)
    next_check = 0
    try:
        with Session(engine) as db:
            job = private_job(db, original, ident)
            if job["state"] not in ("queued", "cancelling"):
                return
            deadline = datetime.fromisoformat(job["expires_at"]).timestamp()
            request = Solve.model_validate(job["request"]["input"])
            replay = job["request"].get("replay")
            signature = job["request"]["auth"]
            as_of = (replay or {}).get("as_of") or (
                request.as_of.astimezone(timezone.utc).isoformat(
                    timespec="microseconds"
                )
                if request.as_of
                else job["created_at"]
            )

        def checkpoint(label, percent, force=False, read_only=False):
            nonlocal next_check
            if time.time() >= deadline:
                raise Stopped("timed_out", "已到本次时间预算")
            if not force and time.monotonic() < next_check:
                return
            next_check = time.monotonic() + 0.5
            with Session(engine) as worker:
                live = worker.execute(sa.select(jobs.c.state).where(cond)).scalar_one()
                if live in ("cancelling", "cancelled", "discarded"):
                    raise Stopped("cancelled", "排期员取消了本次求解")
                if live not in ACTIVE:
                    raise Stopped("stale", "求解租约已结束")
                user = authenticated_session_user(
                    worker,
                    worker.get(AuthSession, session_id),
                    method="POST",
                    path="/api/injection-planning/optimizer/jobs",
                )
                scope = Scope(f, user)
                scope.require("plan_write")
                if identity(scope) != signature or (
                    not replay and revision(worker, f) != request.expected_revision
                ):
                    raise Stopped("stale", "厂区修订、任职或授权已变更")
                sample = memory_mib()
                if sample is not None:
                    metrics_time["peak_memory_mib"] = round(
                        max(metrics_time["peak_memory_mib"] or 0, sample), 2
                    )
                    if sample > settings.injection_optimizer_memory_mib:
                        raise Stopped("timed_out", "达到内存预算")
                if not read_only:
                    worker.execute(
                        jobs.update()
                        .where(cond, jobs.c.state.in_(("queued", "running")))
                        .values(
                            state="running",
                            stage=label,
                            progress=percent,
                            updated_at=now(),
                        )
                    )
                    worker.commit()

        checkpoint("正在冻结版本与全厂占用", 4, True)
        mark = time.monotonic()
        try:
            with Session(engine) as db:
                check = lambda: checkpoint("冻结全厂事实", 4, read_only=True)
                frozen = (
                    optimizer_image.read(db, f, replay["id"], check) if replay else None
                )
                snap = Snapshot(
                    db, original, request, as_of, checkpoint=check, frozen=frozen
                )
                if replay:
                    result["snapshot_id"] = replay["id"]
                else:
                    encoded = optimizer_image.encode(snap)
                    result["snapshot_id"] = optimizer_image.keep(db, f, encoded)
                    db.commit()
                result["observation"] = as_of
        finally:
            metrics_time["prepare_seconds"] = round(time.monotonic() - mark, 4)
        snap.facts.checkpoint = lambda: checkpoint("核对剩余资源", 5, read_only=True)
        result.update(
            basis=snap.identity,
            fixed_count=len(snap.protection),
            selected_count=len(snap.demands),
            baseline=metrics(
                snap.before, snap.jobs, snap.by_id, snap.facts, request.urgent_ids
            ),
            baseline_blockers=len(snap.issues),
            reference=snap.reference,
            fault_baseline=metrics(
                snap.fault_before, snap.jobs, snap.by_id, snap.facts, request.urgent_ids
            )
            if snap.fault
            else None,
        )
        result["order_labels"] = {
            d: snap.facts.code(d) for d in request.demand_ids[:60]
        }
        baseline_issues = snap.issues + (
            [dict(i, scenario="故障假设") for i in snap.fault_issues]
            if snap.fault
            else []
        )
        result["fault_baseline_blockers"] = len(snap.fault_issues)
        result["incumbent_feasible"] = not baseline_issues
        result["search_positions_scope"] = (
            "每个方案最多精查24笔可动工单，其余逐笔保留并参加全厂复验"
            if len(snap.jobs) > 1000
            else "按确定性优先序搜索候选位置"
        )
        metrics_time["prepare_seconds"] = round(time.monotonic() - mark, 4)
        for idx, variant in enumerate(("stable", "delivery")):
            start = 10 + idx * 42

            def pulse(done, count):
                checkpoint(
                    "稳定队列试算" if idx == 0 else "交期优先试算",
                    start + int(28 * done / max(1, count)),
                )

            checkpoint("建立候选空间", start, True)
            mark = time.monotonic()
            snap.facts.checkpoint = lambda: checkpoint(
                "核对本厂约束", start, read_only=True
            )
            try:
                moves, unplaced = build(snap, variant, pulse)
            finally:
                metrics_time["solve_seconds"] += round(time.monotonic() - mark, 4)
            checkpoint("逐单全厂约束复验", start + 30, True)
            mark = time.monotonic()
            try:
                if moves:
                    proposed = list(moves)
                    verified, *_ = verify(snap, moves)
                    if verified["blockers"] and len(snap.jobs) > 96:
                        # Roll back bounded search batches. Every retained subset is replayed
                        # from the signed baseline, including its untouched machine queues.
                        ordered = sorted(
                            proposed,
                            key=lambda m: (
                                m["demand_id"] in snap.by_id,
                                m["demand_id"],
                            ),
                        )
                        sizes = sorted(
                            {len(ordered) // 2, min(4, len(ordered) - 1), 1},
                            reverse=True,
                        )
                        for size in sizes:
                            if not 0 < size < len(ordered):
                                continue
                            checkpoint("回退冲突试探并复验较小组合", start + 32, True)
                            trial = chosen_moves(
                                proposed,
                                [m["demand_id"] for m in ordered[:size]],
                                snap.by_id,
                            )
                            checked, *_ = verify(snap, trial)
                            if checked["applicable"]:
                                moves, verified = trial, checked
                                break
                        if verified["blockers"] and not baseline_issues:
                            blocked_examples = list(
                                dict.fromkeys(
                                    i["rule"] + " " + i["reason"]
                                    for i in verified["blockers"]
                                )
                            )[:3]
                            moves = []
                            verified = {
                                "blockers": [],
                                "differences": [],
                                "metrics": result["fault_baseline"]
                                or result["baseline"],
                                "applicable": False,
                            }
                            fallback = "试探未通过全厂复验，保留已核基线。" + "；".join(
                                blocked_examples
                            )
                        else:
                            fallback = (
                                "候选组合发生资源冲突，已回退此项调整并复验其他订单"
                            )
                        kept = {m["demand_id"] for m in moves}
                        unplaced.extend(
                            {
                                "demand_id": m["demand_id"],
                                "code": snap.facts.code(m["demand_id"]),
                                "reason": fallback,
                            }
                            for m in proposed
                            if m["demand_id"] not in kept
                        )
                    feasible = not verified["blockers"]
                    differences = verified["differences"]
                    issues = verified["blockers"]
                    summary = verified["metrics"]
                else:
                    feasible = not baseline_issues
                    differences = []
                    if snap.fault:
                        included = set(snap.demands)
                        for d, j in snap.by_id.items():
                            ordinary, assumed = (
                                snap.before.get(d, {}),
                                snap.fault_before.get(d, {}),
                            )
                            if all(
                                ordinary.get(k) == assumed.get(k)
                                for k in ("start", "end", "stock_in", "slack")
                            ):
                                continue
                            point = endpoint(snap.facts, j, ordinary)
                            point.update(
                                {
                                    "scenario_" + k: assumed.get(k)
                                    for k in ("start", "end", "stock_in", "slack")
                                }
                            )
                            differences.append(
                                dict(
                                    demand_id=d,
                                    code=snap.facts.code(d),
                                    selected=d in included,
                                    outside=d not in included,
                                    direct=False,
                                    before=point,
                                    after=point,
                                    reason="故障影响既有作业，保留原队列",
                                )
                            )
                    issues = baseline_issues
                    summary = result["fault_baseline"] or result["baseline"]
                presented = {
                    "id": variant,
                    "feasible": feasible,
                    "applicable": bool(moves) and feasible and verified["applicable"],
                    "moves": moves,
                    "differences": differences,
                    "unplaced": unplaced,
                    "blockers": issues,
                    "metrics": summary,
                }
                checkpoint("记录已经复验的方案", start + 34, True)
                result["variants"].append(presented)
            finally:
                metrics_time["verify_seconds"] += round(time.monotonic() - mark, 4)
        if not any(v["applicable"] for v in result["variants"]):
            stage = "已检查所选范围，未发现可接受的队列变更"
    except Stopped as exc:
        state, stage = exc.state, exc.why
    except HTTPException as exc:
        state, stage = (
            ("stale" if exc.status_code in (401, 403, 409) else "failed"),
            str(exc.detail),
        )
    except Exception:
        logging.getLogger(__name__).exception("injection optimizer failed")
        state, stage = "failed", "求解失败，请检查试算输入并重试"
    finally:
        metrics_time["total_seconds"] = round(time.monotonic() - started, 4)
        if state not in ("completed", "timed_out"):
            result["variants"] = []
        with Session(engine) as db:
            current = db.execute(
                sa.select(jobs.c.state).where(cond).with_for_update()
            ).scalar_one_or_none()
            if current in ACTIVE:
                if current == "cancelling":
                    state, stage = "cancelled", "排期员取消了本次求解"
                    result["variants"] = []
                db.execute(
                    jobs.update()
                    .where(cond, jobs.c.state == current)
                    .values(
                        state=state,
                        stage=stage,
                        progress=100,
                        slot=None,
                        updated_at=now(),
                        result=result,
                    )
                )
                db.commit()


def stop(db, scope, ident, discard=False, verify_access=None):
    job = private_job(db, scope, ident, lock=True)
    if verify_access:
        verify_access(scope).require("plan_write")
    if discard and job["state"] in ACTIVE:
        raise HTTPException(409, "请先取消正在运行的求解")
    if not discard and job["state"] not in ACTIVE:
        return {"id": ident, "state": job["state"]}
    state = "discarded" if discard else "cancelling"
    changed = db.execute(
        jobs.update()
        .where(eq(jobs, scope.factory, ident), jobs.c.state == job["state"])
        .values(
            state=state,
            stage="已放弃只读方案" if discard else "正在取消求解",
            updated_at=now(),
        )
    )
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "试算状态已变化，请刷新")
    db.commit()
    return {"id": ident, "state": state}


def current_summary(db, scope, ident):
    job = private_job(db, scope, ident)
    if (
        job["state"] in ACTIVE
        and datetime.fromisoformat(job["expires_at"]).timestamp() + 46 < time.time()
    ):
        recover_abandoned(db)
        db.commit()
        job = private_job(db, scope, ident)
    result = job["result"] or {}
    return {
        k: job[k]
        for k in ("id", "state", "stage", "progress", "created_at", "updated_at")
    } | {
        "input": job["request"]["input"],
        "replay": bool(job["request"].get("replay")),
        "stale": (
            not job["request"].get("replay")
            and job["request"]["input"]["expected_revision"]
            != revision(db, scope.factory)
        )
        or job["request"]["auth"] != identity(scope) or bool(result and result.get("algorithm") != ALGORITHM),
        "can_replay": bool(result.get("snapshot_id") and result.get("algorithm") == ALGORITHM and result.get("rules") == RULES and job["state"] in ("completed","timed_out")),
        **{k: v for k, v in result.items() if k != "variants"},
        "variants": [
            {k: v[k] for k in ("id", "feasible", "applicable", "metrics")}
            | {
                k + "_count": len(v[k])
                for k in ("moves", "differences", "unplaced", "blockers")
            }
            for v in (
                result.get("variants", [])
                if job["state"] in ("completed", "timed_out")
                else []
            )
        ],
    }


def variant_for(job, choice):
    value = next(
        (v for v in (job["result"] or {}).get("variants", []) if v["id"] == choice),
        None,
    )
    if value is None:
        raise HTTPException(404, "没有此已复验的试算结果")
    return value


def read_variant(db, scope, ident, name, offset, limit):
    job = private_job(db, scope, ident)
    if job["state"] not in ("completed", "timed_out"):
        raise HTTPException(409, "当前试算没有可浏览的方案")
    v = variant_for(job, name)
    codes = {d["demand_id"]: d["code"] for d in v["differences"]}
    moves = [
        m | {"code": codes.get(m["demand_id"])}
        for m in v["moves"][offset : offset + limit]
    ]
    return {
        "id": name,
        "offset": offset,
        "moves": moves,
        **{
            k: v[k][offset : offset + limit]
            for k in ("differences", "unplaced", "blockers")
        },
        **{
            k + "_count": len(v[k])
            for k in ("moves", "differences", "unplaced", "blockers")
        },
    }


def recalculate(db, scope, ident, choice):
    job = private_job(db, scope, ident)
    if job["state"] not in ("completed", "timed_out") or job["request"][
        "auth"
    ] != identity(scope):
        raise HTTPException(409, "求解状态或任职已改变，请重算")
    v = variant_for(job, choice.variant)
    if not v["feasible"] or not v["applicable"]:
        raise HTTPException(422, "此方案没有通过全厂复验的可接受变更")
    req = Solve.model_validate(job["request"]["input"])
    as_of = (
        req.as_of.astimezone(timezone.utc).isoformat(timespec="microseconds")
        if req.as_of
        else job["created_at"]
    )
    replay = job["request"].get("replay")
    frozen = (
        optimizer_image.read(db, scope.factory, replay["id"], None) if replay else None
    )
    snap = Snapshot(db, scope, req, replay["as_of"] if replay else as_of, frozen=frozen)
    if snap.identity != (job["result"] or {})["basis"]:
        raise HTTPException(409, "工艺、设备、计划或现场基准已过期，请重新求解")
    moves = chosen_moves(v["moves"], choice.selected, snap.by_id)
    checked, facts, plan, jobs_out, changed = verify(snap, moves, db)
    if any(
        d.get("direct")
        and d["after"]
        and d["after"]["end"]
        and d["after"]["end"] <= facts.at
        for d in checked["differences"]
    ):
        raise HTTPException(409, "建议区间已过去，请重新求解")
    checked["token"] = digest([ident, choice.model_dump(mode="json"), checked["token"]])
    if not replay:
        facts.consistent(db)
    return checked, facts, plan, jobs_out, changed


def accept(db, scope, ident, body, verify_access):
    def apply(rev):
        job = private_job(db, scope, ident, lock=True)
        if job["request"]["input"].get("as_of") or job["request"].get("replay"):
            raise HTTPException(
                422, "按历史时点重放的方案仅供影子对照，生成草稿前请按当前现场重新求解"
            )
        result, facts, plan, jobs_out, changed = recalculate(
            db, scope, ident, body.choice
        )
        if body.token != result["token"]:
            raise HTTPException(409, "部分选择或业务事实已变化，请重新比较")
        if not result["applicable"]:
            raise HTTPException(422, "所选组合存在阻断或没有变更")
        conflicts = result["priority_conflicts"]
        if conflicts and body.priority_decision != "urgent_before_spray":
            raise HTTPException(422, "急单排在同款齐料喷油件之前，请明确选择交期例外并填写现场依据，或返回调整方案")
        if not conflicts and body.priority_decision:
            raise HTTPException(422, "当前选择没有该优先级冲突，请重新核对")
        decision = {"decision": body.priority_decision, "affected": conflicts, "reason": body.reason} if conflicts else None
        receipt = save_verified_draft(
            db,
            scope,
            rev,
            facts,
            plan,
            jobs_out,
            changed,
            result,
            body.reason,
            {
                "solver_job": ident,
                "priority_decision": decision,
                "algorithm": ALGORITHM,
                "choice": body.choice.model_dump(mode="json"),
            },
        )
        direct = [
            {"id": d["demand_id"], "code": d["code"]}
            for d in result["differences"]
            if d["direct"]
        ]
        receipt.update(
            priority_decision=body.priority_decision,
            priority_conflict_count=len(conflicts),
            accepted=direct[:30],
            accepted_count=len(direct),
            linked_count=len(result["differences"]) - len(direct),
        )
        return receipt

    return command(
        db,
        scope,
        "plan_write",
        body,
        "optimizer/" + ident + "/accept",
        apply,
        verify_access,
    )
