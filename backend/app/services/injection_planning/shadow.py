"""Read-only source evidence and three contract-based queues on one factory image."""

import itertools
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import AwareDatetime, Field

from app.models.injection_planning import tables as T
from app.schemas.injection_assist import Move, Resource
from app.schemas.injection_daily import Edit
from app.schemas.injection_optimizer import Solve
from app.schemas.injection_planning import Strict

from . import optimizer_image
from .assist_basis import allocations
from .daily_facts import number, stamp
from .forecast import evaluate, shift_ranges
from .importing import approved_profile
from .ledger import digest, find
from .optimizer_engine import verify
from .optimizer_jobs import identity, private_job, variant_for
from .optimizer_snapshot import ALGORITHM, RULES, Snapshot, metrics
from .preview import SHANGHAI
from .schedule import select_job
from .workbook import file_digest, numeric
from .workbook_layout import V2, layout_for, plan_sheet, reviewed_source


class Observation(Strict):
    demand_id: Resource
    status: Literal["queued", "unplanned"]
    source_row: Resource | None = None
    evidence: str = Field(min_length=1, max_length=400)


class Manifest(Strict):
    factory: Literal["huaxing"]
    dataset: Literal["isolated_synthetic", "authorized_field"]
    job_id: Resource
    snapshot_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    observation: AwareDatetime
    cutoff: AwareDatetime
    source_batch: Resource
    file_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_receipt: str = Field(min_length=1, max_length=400)
    latest_file_receipt: str = Field(min_length=1, max_length=400)
    p3_receipt: str = Field(min_length=1, max_length=400)
    universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manual: list[Observation] = Field(min_length=1, max_length=30000)
    waiting_exclusions: dict[Resource, Resource] = Field(
        default_factory=dict, max_length=30000
    )
    p3_moves: list[Move] = Field(max_length=1000)
    p4_variant: Literal["stable", "delivery"]
    # Record actual operator interventions only from a traceable activity log.
    operator_log: dict[Literal["excel", "p3", "p4"], list[Resource]] = Field(
        default_factory=dict
    )


def refused(message):
    raise HTTPException(422, message)


def load_snapshot(db, scope, job_id):
    scope.require("plan_write", "export", "import_preview")
    job = private_job(db, scope, job_id)
    result = job["result"] or {}
    if job["state"] not in ("completed", "timed_out") or job["request"][
        "auth"
    ] != identity(scope):
        refused("求解未结束或任职已变更")
    if (
        result.get("algorithm") != ALGORITHM
        or result.get("rules") != RULES
        or not result.get("snapshot_id")
    ):
        refused("没有可复验的同版规则及工艺快照")
    frozen = optimizer_image.read(db, scope.factory, result["snapshot_id"], None)
    snap = Snapshot(
        db,
        scope,
        Solve.model_validate(job["request"]["input"]),
        result["observation"],
        frozen=frozen,
    )
    if snap.identity != result.get("basis"):
        refused("快照与原作业基准不一致")
    return snap, job


def universe(snap):
    # Includes every existing job even when the request selects just one machine.
    return sorted(set(snap.demands) | set(snap.by_id))


def waiting_dispositions(waiting, manual, exclusions):
    """Every waiting row has one stable demand or a reviewed out-of-pilot decision."""
    assigned = [
        obs.source_row for obs in manual if obs.status == "unplanned" and obs.source_row
    ]
    if (
        len(assigned) != len(set(assigned))
        or set(assigned) & set(exclusions)
        or set(assigned) | set(exclusions) != set(waiting)
    ):
        refused("待排候选须逐笔归入共同分母或注明已核的试点范围外依据")
    if any(
        (waiting[rid]["decision"] or {}).get("resolution") == "ignore"
        for rid in assigned
    ):
        refused("待排原行已审核排除，须重新核对才能列入共同范围")
    for rid, evidence in exclusions.items():
        decision = waiting[rid]["decision"] or {}
        if (
            decision.get("resolution") != "ignore"
            or not decision.get("reason")
            or not evidence.strip()
        ):
            refused("排除待排来源须有该行已审核的排除记录与范围凭据")


CACHE_FIELDS = ("balance", "setup", "finish", "stock", "slack")


def cache_columns(coverage, profile):
    layout = layout_for(coverage)
    if not layout:
        return {}
    recognized = coverage.get("mapping", {}) | coverage.get("forecast_mapping", {})
    selected = {}
    for field in CACHE_FIELDS:
        col = layout.columns[field]
        if reviewed_source(coverage) or (
            recognized.get(col) == field and profile["mapping"].get(col) == field
        ):
            selected[field] = col
    return selected


def cached_cells(row, columns):
    if not row:
        return {}
    result = {}
    for field, col in columns.items():
        cell = row.get("cache_" + field) or {}
        amount = numeric(cell)
        state = (
            "numeric"
            if amount is not None
            else "error"
            if cell.get("t") == "e"
            else "unavailable"
        )
        if field in ("finish", "stock") and amount is not None and amount <= 366:
            state = "sentinel"
        result[field] = {
            "source": col + str(row["row_no"]),
            "value": cell.get("v"),
            "state": state,
        }
    return result


def source_queue(db, scope, snap, manifest, path):
    batch = find(db, "batches", scope.factory, manifest.source_batch)
    source = find(db, "sources", scope.factory, batch["source_id"])
    profile = approved_profile(db, scope.factory, batch)
    if (
        batch["mode"] not in ("initial", "incremental")
        or batch["state"] not in ("ready", "confirmed")
        or not batch["region_end"]
        or not profile
    ):
        refused("原件缺少已批准的映射或核定的业务行界")
    if (
        source["digest"] != manifest.file_digest
        or file_digest(Path(path)) != manifest.file_digest
    ):
        refused("本地原件、隔离批次及清单的摘要不一致")
    coverage = batch["coverage"] or {}
    layout = layout_for(coverage)
    if (
        manifest.dataset == "authorized_field"
        and layout is V2
        and (batch["mode"] != "initial" or batch["state"] != "confirmed")
    ):
        refused("新版真实原件须先完成现场签认和隔离期初确认")
    cutoff_basis = "signed_manifest"
    if batch["mode"] == "initial" and batch["state"] == "confirmed":
        previews = T["previews"]
        times = {
            p.get("cutoff")
            for p in db.scalars(
                sa.select(previews.c.payload).where(
                    previews.c.factory_id == scope.factory,
                    previews.c.batch_id == batch["id"],
                    previews.c.state == "committed",
                )
            )
        }
        if (
            not times
            or None in times
            or {stamp(datetime.fromisoformat(t)) for t in times}
            != {stamp(manifest.cutoff)}
        ):
            refused("原子确认的交班截止与清单不一致，需重新核对")
        cutoff_basis = "frozen_opening"
    table = T["rows"]
    columns = cache_columns(coverage, profile)
    projections = [
        table.c.cells[col].label("cache_" + field) for field, col in columns.items()
    ]
    rows = {
        r["id"]: r
        for r in db.execute(
            sa.select(
                table.c.id,
                table.c.row_no,
                table.c.decision,
                table.c.category,
                *projections,
            ).where(
                table.c.factory_id == scope.factory,
                table.c.batch_id == batch["id"],
                table.c.sheet == plan_sheet(batch["coverage"]),
                table.c.row_no <= batch["region_end"],
                table.c.category.in_(("detail", "inspect")),
            )
        ).mappings()
    }
    waiting = {
        r["id"]: r
        for r in db.execute(
            sa.select(table.c.id, table.c.row_no, table.c.decision, *projections).where(
                table.c.factory_id == scope.factory,
                table.c.batch_id == batch["id"],
                table.c.sheet == plan_sheet(coverage),
                table.c.category == "waiting",
            )
        ).mappings()
    }
    waiting_dispositions(waiting, manifest.manual, manifest.waiting_exclusions)
    expected = set(universe(snap))
    observations = {m.demand_id: m for m in manifest.manual}
    if set(observations) != expected or len(observations) != len(manifest.manual):
        refused("人工底表必须逐笔覆盖同一订单全集，明确列出未排订单")
    if any(
        (row["decision"] or {}).get("resolution") not in ("verified", "ignore")
        for row in rows.values()
    ):
        refused("已核行界内仍有未处置的订单或未分类来源")
    # Keep every approved assignment. Disallow hiding a queued order as manually unplanned.
    links = defaultdict(set)
    for rid, r in rows.items():
        decision = r["decision"] or {}
        if decision.get("resolution") == "verified":
            for allocation in decision.get("allocations", []):
                links[allocation["demand_id"]].add(rid)
    if set(links) - expected:
        refused("原件含所选快照之外的需求，须扩大并重新签认共同分母")
    candidates_table = T["candidates"]
    origin_by_id = (
        dict(
            db.execute(
                sa.select(candidates_table.c.id, candidates_table.c.source_row).where(
                    candidates_table.c.factory_id == scope.factory,
                    candidates_table.c.source_row.in_(rows.keys()),
                )
            ).all()
        )
        if rows.keys()
        else {}
    )
    manual = []
    for obs in observations.values():
        eligible = links[obs.demand_id]
        if obs.status == "unplanned":
            if eligible or (obs.source_row and obs.source_row not in waiting):
                refused("已核原表排队行不能改列未排")
            continue
        if not obs.source_row or eligible != {obs.source_row}:
            refused("缺少唯一已核原行或多行拆分尚待业务签认")
        row = rows[obs.source_row]
        d = row["decision"]
        if not all(d.get(k) for k in ("machine_id", "mold_id", "process_version")):
            refused("原机台、实体工模或工艺版本未落实")
        edit = Edit(
            demand_id=obs.demand_id,
            machine_id=d["machine_id"],
            mold_id=d["mold_id"],
            process_version=d["process_version"],
            sequence=row["row_no"],
            locked=bool(snap.by_id.get(obs.demand_id, {}).get("locked")),
        )
        old = snap.by_id.get(obs.demand_id)
        frozen_candidates = snap.facts.candidates.get(obs.demand_id, [])
        candidates = [
            c
            for c in frozen_candidates
            if (c.get("source_row") or origin_by_id.get(c["id"])) == obs.source_row
        ]
        if len(candidates) > 1 or (frozen_candidates and not candidates):
            refused("原件行与快照中的接管候选无法唯一对应")
        if candidates:
            edit.candidate_id = candidates[0]["id"]
        manual.append(select_job(snap.facts, edit, old if candidates else None))
    positions = [(j["machine_id"], j["sequence"]) for j in manual]
    if len(set(positions)) != len(positions):
        refused("同一原行对应多个待排作业，需要签认独立队位")
    cache_orders = []
    for demand_id in sorted(observations):
        obs = observations[demand_id]
        row = rows.get(obs.source_row) or waiting.get(obs.source_row)
        cache_orders.append(
            {
                "demand_id": demand_id,
                "status": obs.status,
                "source_row": obs.source_row,
                "cells": cached_cells(row, columns),
            }
        )
    source_cache = {
        "orders": cache_orders,
        "sheet": plan_sheet(coverage),
        "date1904": coverage.get("date1904"),
        "units": {
            "balance": "shots",
            "setup": "days",
            "finish": "excel_serial",
            "stock": "excel_serial",
            "slack": "days",
        },
        "waiting_exclusions": manifest.waiting_exclusions,
        "projected_columns": columns,
        "unmapped_fields": [field for field in CACHE_FIELDS if field not in columns],
        "basis": "原表已保存的缓存，只读核对。待排日期与无效日期不计入交期或优化收益。",
    }
    return manual, cutoff_basis, source_cache


def validated_moves(snap, moves):
    if not moves:
        return snap.jobs, list(snap.issues) + list(snap.fault_issues)
    item, _, _, jobs, _ = verify(snap, moves)
    return jobs, item["blockers"]


def occupied_seconds(intervals, window):
    low, high = window
    parts = sorted(
        (max(a, low), min(b, high)) for a, b in intervals if a < high and b > low
    )
    total = 0.0
    end = low
    for a, b in parts:
        if b > max(a, end):
            total += (b - max(a, end)).total_seconds()
        end = max(end, b)
    return round(total, 3)


def staffing(snap, machine, low, high):
    fields = snap.facts.settings.get("fields", {})
    cal = snap.facts.linked(fields, "calendar")
    shift = snap.facts.linked(fields, "shift")
    if not cal or not shift:
        return None
    state = snap.facts.fields(machine).get("machine_state")
    if state not in ("available", "unavailable"):
        return None
    if state == "unavailable":
        return []
    windows = shift_ranges(shift["fields"].get("shift_windows", []))
    if not windows:
        return None
    closed = set(cal["fields"].get("closed_days", []))
    day, end = low.astimezone(SHANGHAI).date(), high.astimezone(SHANGHAI).date()
    outage = snap.fault[1:] if snap.fault and snap.fault[0] == machine else None
    slots = []
    while day <= end:
        if day.isoformat() not in closed:
            midnight = datetime.combine(day, time.min, SHANGHAI)
            for a, b in windows:
                start, stop = (
                    max(low, midnight + timedelta(seconds=a)),
                    min(high, midnight + timedelta(seconds=b)),
                )
                if stop <= start:
                    continue
                if outage and start < outage[1] and stop > outage[0]:
                    if start < outage[0]:
                        slots.append((start, outage[0]))
                    if stop > outage[1]:
                        slots.append((outage[1], stop))
                else:
                    slots.append((start, stop))
        day += timedelta(days=1)
    return slots


def productive_seconds(intervals, slots):
    """Intersect two interval unions once, including partial calendar days and outages."""
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    i = j = 0
    total = 0.0
    while i < len(merged) and j < len(slots):
        a, b = merged[i]
        c, d = slots[j]
        total += max(0.0, (min(b, d) - max(a, c)).total_seconds())
        if b <= d:
            i += 1
        else:
            j += 1
    return round(total, 3)


def measure(snap, jobs, blockers, ids, original, logs):
    forecasts, hard = evaluate(snap.facts, snap.plan, jobs, assumed_outage=snap.fault)
    index = {j["demand_id"]: j for j in jobs}
    if len(index) != len(jobs) or set(index) - set(ids):
        refused("方案含重复或范围外订单")
    ordered = {
        j["demand_id"]: (m, i)
        for m, q in allocations(jobs).items()
        for i, j in enumerate(q, 1)
    }
    changed = sum(ordered.get(d) != original.get(d) for d in ids)
    values = metrics(forecasts, jobs, snap.by_id, snap.facts, snap.request.urgent_ids)
    lo, hi = map(datetime.fromisoformat, (snap.start, snap.end))
    machines, molds = defaultdict(list), defaultdict(list)
    rows = []
    for d in ids:
        j = index.get(d)
        f = forecasts.get(d, {})
        if j and f.get("start") and f.get("end"):
            start, end = map(datetime.fromisoformat, (f["start"], f["end"]))
            machines[j["machine_id"]].append((start, end))
            molds[j["mold_id"]].append(
                (datetime.fromisoformat(f.get("setup_start") or f["start"]), end)
            )
        rows.append(
            {
                "demand_id": d,
                "code": snap.facts.code(d),
                "queued": bool(j),
                "machine": j and j["machine_id"],
                "position": ordered.get(d, (None, None))[1],
                "mold": j and j["mold_id"],
                "end": f.get("end"),
                "stock_in": f.get("stock_in"),
                "due": f.get("due") or snap.facts.fields(d).get("due"),
                "slack": f.get("slack"),
            }
        )
    slots = {m: staffing(snap, m, lo, hi) for m in sorted(snap.machines)}
    machine_time = {
        m: productive_seconds(machines[m], s) if s is not None else None
        for m, s in slots.items()
    }
    available = {
        m: sum((b - a).total_seconds() for a, b in s) if s is not None else None
        for m, s in slots.items()
    }
    denominator = sum(v for v in available.values() if v is not None)
    time_unknown = sum(
        j["machine_id"] in snap.machines
        and not forecasts.get(j["demand_id"], {}).get("end")
        for j in jobs
    )
    use = (
        round(sum(machine_time.values()) / denominator, 6)
        if denominator and None not in machine_time.values() and not time_unknown
        else None
    )
    mold_time = {m: occupied_seconds(v, (lo, hi)) for m, v in molds.items()}
    switches = {}
    for kind in ("mold", "color"):
        switches[kind + "_change_minutes_known"] = float(
            sum(
                Decimal(f[kind + "_minutes"])
                for f in forecasts.values()
                if f.get("changed_" + kind) and f.get(kind + "_minutes") is not None
            )
        )
    eligible = reversed_pairs = unknown_rank = 0
    urgent = set(snap.request.urgent_ids)
    for queue in allocations(jobs).values():
        for a, b in itertools.pairwise(queue):
            left, right = a["demand_id"], b["demand_id"]
            one, two = snap.facts.fields(left), snap.facts.fields(right)
            p, q = (snap.facts.versions[j["process_version"]]["fields"] for j in (a, b))
            if (
                not one.get("due")
                or one["due"] != two.get("due")
                or (left in urgent) != (right in urgent)
            ):
                continue
            if not p.get("material") or p["material"] != q.get("material"):
                continue
            if one.get("requires_spray") is None or one["requires_spray"] != two.get(
                "requires_spray"
            ):
                continue
            ranks = number(p, "color_rank"), number(q, "color_rank")
            if None in ranks:
                unknown_rank += 1
            else:
                eligible += 1
                reversed_pairs += ranks[0] > ranks[1]
    switches.update(
        equal_priority_color_pairs=eligible,
        equal_priority_color_reversals=reversed_pairs,
        equal_priority_unknown_rank=unknown_rank,
    )
    issues = list(
        {
            (x.get("demand_id"), x.get("rule"), x.get("reason")): x
            for x in [*blockers, *hard]
        }.values()
    )
    return {
        "orders": rows,
        "hard_issues": issues,
        "metrics": values
        | switches
        | {
            "scope_orders": len(ids),
            "unplanned": len(ids) - len(index),
            "changed_from_excel": changed,
            "manual_adjustments": len(logs) if logs is not None else None,
            "machine_productive_seconds": machine_time,
            "machine_window_utilization": use,
            "available_seconds": available,
            "unforecast_jobs_in_pool": time_unknown,
            "mold_occupied_seconds": mold_time,
            "window_seconds_per_machine": (hi - lo).total_seconds(),
        },
    }


def compare(db, scope, manifest, workbook):
    snap, job = load_snapshot(db, scope, manifest.job_id)
    meta = job["result"]
    ids = universe(snap)
    if (
        manifest.factory != scope.factory
        or meta["snapshot_id"] != manifest.snapshot_id
        or stamp(manifest.observation)
        != stamp(datetime.fromisoformat(meta["observation"]))
        or manifest.cutoff > manifest.observation
        or digest(ids) != manifest.universe_hash
    ):
        refused("厂区、输入快照、共同观察时点、交班截止或订单全集不一致")
    for entries in manifest.operator_log.values():
        if len(entries) != len(set(entries)):
            refused("人工干预凭证编号重复")
    human, cutoff_basis, source_cache = source_queue(
        db, scope, snap, manifest, workbook
    )
    manual_order = {
        j["demand_id"]: (m, i)
        for m, q in allocations(human).items()
        for i, j in enumerate(q, 1)
    }
    supplied = [m.model_dump(mode="json") for m in manifest.p3_moves]
    if len(supplied) != len({m["demand_id"] for m in supplied}) or not {
        m["demand_id"] for m in supplied
    } <= set(snap.demands):
        refused("P3对照变更含重复或不属于约定范围的订单")
    local = validated_moves(snap, supplied)
    variant = variant_for(job, manifest.p4_variant)
    auto_jobs, auto_issues = validated_moves(snap, variant["moves"])
    if not variant["feasible"]:
        auto_issues = [
            *auto_issues,
            *(
                variant.get("blockers")
                or [{"rule": "validation", "reason": "原求解未留存可行方案"}]
            ),
        ]
    auto = auto_jobs, auto_issues
    human_index = {j["demand_id"]: j for j in human}
    fixed = [
        {
            "demand_id": d,
            "rule": "H08",
            "reason": "人工原表与冻结的受保护工位或实体工模不一致",
        }
        for d in snap.protection
        if any(
            human_index.get(d, {}).get(k) != snap.by_id[d].get(k)
            for k in ("machine_id", "mold_id", "process_version")
        )
    ]
    data = {
        k: measure(snap, j, b, ids, manual_order, manifest.operator_log.get(k))
        for k, (j, b) in {"excel": (human, fixed), "p3": local, "p4": auto}.items()
    }
    manual_notes = {o.demand_id: o.evidence for o in manifest.manual}
    omitted = {o["demand_id"]: o.get("reason") for o in variant.get("unplaced", [])}
    for mode, item in data.items():
        for row in item["orders"]:
            if not row["queued"]:
                row["unplanned_reason"] = (
                    manual_notes[row["demand_id"]]
                    if mode == "excel"
                    else "P3人工提案未安排此单"
                    if mode == "p3"
                    else omitted.get(row["demand_id"]) or "本次建议未安排此单"
                )
    reference = {
        r["demand_id"]
        for r in data["excel"]["orders"]
        if r["queued"] and r["slack"] is not None
    }
    for item in data.values():
        comparable = {
            r["demand_id"]
            for r in item["orders"]
            if r["queued"] and r["slack"] is not None
        }
        dropped = sorted(reference - comparable)
        item["lost_coverage"] = dropped
        item["comparable"] = (
            not dropped
            and not item["hard_issues"]
            and item["metrics"]["unplanned"] == 0
            and item["metrics"]["unknown"] == 0
        )
    comparable = all(item["comparable"] for item in data.values())
    return {
        "shadow_metrics_version": "HX-P5.0/1",
        "dataset": manifest.dataset,
        "field_signoff": "pending",
        "business_benefit": None,
        "comparable": comparable,
        "factory": scope.factory,
        "snapshot_id": manifest.snapshot_id,
        "observation": snap.as_of,
        "cutoff": manifest.cutoff.isoformat(),
        "cutoff_basis": cutoff_basis,
        "window": [snap.start, snap.end],
        "rules": RULES,
        "algorithm": ALGORITHM,
        "selected_machines": sorted(snap.machines),
        "source_sha256": manifest.file_digest,
        "universe_hash": digest(ids),
        "scope_orders": len(ids),
        "receipts": {
            "scope": manifest.scope_receipt,
            "source": manifest.latest_file_receipt,
            "p3": manifest.p3_receipt,
        },
        "plans": data,
        "source_excel": source_cache,
        "comparison_roles": {
            "excel_cache": "source_excel",
            "system_original": "plans.excel",
            "p3_assisted": "plans.p3",
            "p4_optimized": "plans.p4",
        },
    }
