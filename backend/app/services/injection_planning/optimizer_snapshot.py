"""Factory-local immutable calculation input for one bounded P4 solve or recheck."""

from datetime import datetime
from decimal import Decimal
from fastapi import HTTPException
from .assist_basis import allocations, basis, dataset, protected, resource, working_plan
from .daily_facts import number, stamp
from .forecast import evaluate
from .ledger import digest, find
from .local_plan import overlaps
from .schedule import task_rows

ALGORITHM = "hx-dispatch-1.1"
RULES = "H01-H10/P4.2"


class Snapshot:
    def __init__(self, db, scope, request, as_of, checkpoint=None, frozen=None):
        scope.require("plan_write")
        facts, plan, jobs = (
            frozen[:3]
            if frozen
            else dataset(db, scope, request.plan_id, checkpoint=checkpoint)
        )
        if facts.revision != request.expected_revision:
            raise HTTPException(409, "求解基线已过期，请按当前厂区修订重新计算")
        if plan["status"] not in ("empty", "published", "draft") or (
            plan["status"] == "draft" and plan["base_plan"] != facts.published
        ):
            raise HTTPException(409, "选中的排程已经失去正式基线")
        self.facts, self.source, self.jobs = facts, plan, jobs
        self.request, self.scope = request, scope
        self.plan = working_plan(facts, plan, as_of)
        self.as_of = as_of
        self.start, self.end = stamp(request.start), stamp(request.end)
        self.by_id = {j["demand_id"]: j for j in jobs}
        self.queues = allocations(jobs)
        self.machines = set(request.machine_ids)
        for mid in self.machines:
            resource(facts, mid, "machine")
        self.before, self.issues = evaluate(facts, self.plan, jobs)
        self.prepared = facts, plan, jobs, self.before, self.issues
        self.fault = None
        self.fault_before = self.before
        self.fault_issues = []
        if request.fault:
            self.fault = (
                request.failed_machine_id,
                request.fault.start,
                request.fault.end,
            )
            self.fault_before, self.fault_issues = evaluate(
                facts, self.plan, jobs, assumed_outage=self.fault
            )
        self.demands = (
            sorted(request.demand_ids)
            if not request.all_in_range
            else sorted(
                d
                for d, m in facts.masters.items()
                if m["kind"] == "demand" and self.in_scope(d)
            )
        )
        if not set(request.urgent_ids) <= set(self.demands):
            raise HTTPException(422, "本次急单不在确定的订单范围")
        self.protection = {
            d: reason for d, j in self.by_id.items() if (reason := protected(facts, j))
        }
        self.last_protected = {}
        for d in self.protection:
            m = self.by_id[d]["machine_id"]
            self.last_protected[m] = max(
                self.last_protected.get(m, 0), self.by_id[d]["sequence"]
            )
        families = {}
        for ident, v in facts.current.items():
            if facts.masters[ident]["kind"] == "mold_instance":
                definition = v["fields"].get("references", {}).get("definition")
                if definition:
                    families.setdefault(definition, []).append(ident)
        self.instances = {k: sorted(v) for k, v in families.items()}
        self.identity = basis(facts, plan, self.plan["remaining_as_of"]) | {
            "rules": RULES,
            "algorithm": ALGORITHM,
            "seed": request.seed,
            "scope_hash": digest(
                [
                    self.demands,
                    sorted(self.machines),
                    self.start,
                    self.end,
                    request.mode,
                    sorted(request.urgent_ids),
                    request.model_dump(mode="json")["fault"],
                    request.failed_machine_id,
                ]
            ),
        }
        self.reference = frozen[3] if frozen else None
        if request.reference_plan_id and not frozen:
            reference = dict(
                find(db, "plans", scope.factory, request.reference_plan_id)
            )
            if (
                reference["status"] != "draft"
                or reference["base_plan"] != facts.published
            ):
                raise HTTPException(409, "P3 人工对照须选同一正式基线下的草稿")
            ref_jobs = task_rows(db, scope.factory, reference["id"])
            forecasts, issues = evaluate(facts, self.plan, ref_jobs)
            self.reference = {
                "id": reference["id"],
                "version": reference["version"],
                "metrics": metrics(
                    forecasts, ref_jobs, self.by_id, facts, request.urgent_ids
                ),
                "blockers": len(issues),
            }
        if not frozen:
            facts.consistent(db)

    def in_scope(self, d):
        j = self.by_id.get(d)
        if j:
            old = (
                (self.facts.published_tasks.get(d) or {})
                .get("snapshot", {})
                .get("forecast", {})
            )
            f = self.before.get(d) or {}
            return j["machine_id"] in self.machines and overlaps(
                f if f.get("start") else old, self.start, self.end
            )
        sources = self.facts.candidates.get(d, [])
        return not sources or any(c["machine_id"] in self.machines for c in sources)

    def reason(self, d):
        self.facts.demand(d)
        job = self.by_id.get(d)
        reason = self.protection.get(d) or protected(
            self.facts, job or {"demand_id": d, "locked": False}
        )
        if reason:
            return reason
        if job and not self.in_scope(d):
            return "既有任务不在已选机台时窗内，或缺少可核时段"
        if self.request.mode == "incremental" and job:
            return "增量模式保留已有队列"
        if self.fault:
            if not job or job["machine_id"] != self.fault[0]:
                return "保留故障机台以外任务"
            before = self.before.get(d, {})
            if before.get("end") and before["end"] <= stamp(self.fault[1]):
                return "作业将在故障前结束，保留原位"
        if (
            job
            and len(self.jobs) > 96
            and job["sequence"] < self.last_protected.get(job["machine_id"], 0)
        ):
            return "同机后续有受保护时段，保留其前序作业"
        return None


def metrics(forecasts, jobs, original, facts, urgent_ids=()):
    urgent = set(urgent_ids)
    late = urgent_late = 0
    delay = urgent_delay = setup = Decimal(0)
    unknown_setup = unknown_mold = unknown_color = unknown_rank = 0
    excess_a = Decimal(0)
    unknown_size = idle_seconds = spray_conflicts = 0
    unknown = moved = mold_changes = color_changes = color_reversals = (
        material_changes
    ) = 0
    for queue in allocations(jobs).values():
        previous = None
        prior_end = None
        family_seen = {}
        for job in queue:
            d = job["demand_id"]
            f = forecasts.get(d, {})
            slack = f.get("slack")
            if slack is None:
                unknown += 1
            elif Decimal(slack) < 0:
                late += 1
                days = -Decimal(slack)
                delay += days
                if d in urgent:
                    urgent_late += 1
                    urgent_delay += days
            unknown_setup += f.get("setup_minutes") is None
            setup += Decimal(f.get("setup_minutes") or 0)
            unknown_mold += f.get("changed_mold") is None
            unknown_color += f.get("changed_color") is None
            mold_changes += bool(f.get("changed_mold"))
            color_changes += bool(f.get("changed_color"))
            old = original.get(d) or {}
            moved += (
                old.get("machine_id") != job["machine_id"]
                or old.get("sequence") != job["sequence"]
            )
            proc = facts.versions.get(job["process_version"], {}).get("fields", {})
            demand = facts.fields(d)
            family = demand.get("part_family")
            if family and facts.status(d)["material"]:
                if demand.get("requires_spray") is False:
                    family_seen[family] = family_seen.get(family, 0) + 1
                elif demand.get("requires_spray") is True:
                    spray_conflicts += family_seen.get(family, 0)
            amp = number(facts.fields(job["machine_id"]), "machine_a")
            needed = number(
                facts.linked(facts.fields(job["mold_id"]), "definition").get(
                    "fields", {}
                ),
                "minimum_a",
            )
            if amp is None or needed is None:
                unknown_size += 1
            else:
                excess_a += max(Decimal(0), amp - needed)
            if prior_end and f.get("setup_start"):
                idle_seconds += max(
                    0,
                    (
                        datetime.fromisoformat(f["setup_start"])
                        - datetime.fromisoformat(prior_end)
                    ).total_seconds(),
                )
            prior_end = f.get("end")
            if previous is not None:
                material_changes += previous.get("material") != proc.get("material")
                if previous.get("material") == proc.get("material"):
                    left, right = (
                        number(previous, "color_rank"),
                        number(proc, "color_rank"),
                    )
                    unknown_rank += left is None or right is None
                    color_reversals += (
                        left is not None and right is not None and left > right
                    )
            previous = proc
    return dict(
        jobs=len(jobs),
        unknown=unknown,
        late=late,
        late_days=float(delay),
        urgent_late=urgent_late,
        urgent_late_days=float(urgent_delay),
        setup_minutes=float(setup),
        setup_unknown=unknown_setup,
        mold_unknown=unknown_mold,
        color_unknown=unknown_color,
        rank_unknown=unknown_rank,
        mold_changes=mold_changes,
        color_changes=color_changes,
        material_changes=material_changes,
        spray_conflicts=spray_conflicts,
        queue_gap_minutes=round(idle_seconds / 60, 2),
        excess_machine_a=float(excess_a),
        size_unknown=unknown_size,
        color_reversals=color_reversals,
        changed=moved,
    )
