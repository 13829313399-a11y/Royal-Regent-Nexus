"""Factory-local working set. One entry per stable demand, independent of its number of source allocations."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from fastapi import HTTPException
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from .ledger import now, revision
from .preview import SHANGHAI


def number(fields, key):
    q = fields.get("quantities", {}).get(key) or {}
    return (
        Decimal(str(q["value"]))
        if q.get("state") == "confirmed" and q.get("value") is not None
        else None
    )


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def effective_quantity(demand, process):
    sets = number(demand, "required_sets")
    verified = number(demand, "required_shots")
    outputs = process.get("outputs", [])
    converted = None
    if sets is not None and outputs:
        converted = max(
            (int(sets) * o["per_set"] + o["per_shot"] - 1) // o["per_shot"]
            for o in outputs
        )
    return (int(verified) if verified is not None else converted), converted


ACTIVE_STATES = {"setup", "trial", "running", "downtime", "paused"}
TRANSITIONS = {
    "setup": "setup",
    "color_change": "setup",
    "trial": "trial",
    "start": "running",
    "downtime": "downtime",
    "resume": "running",
    "finish": "finished",
}


def execution_state(events):
    result = {
        "state": "queued",
        "material": False,
        "sample": None,
        "assembly": None,
        "hold": False,
        "machine_id": None,
        "mold_id": None,
        "at": None,
        "down_since": None,
        "downtime_minutes": None,
    }
    total = Decimal(0)
    for e in events:
        kind = e["kind"]
        if kind.startswith("material_"):
            result["material"] = kind == "material_ready"
        elif kind.startswith("sample_"):
            result["sample"] = kind == "sample_pass"
        elif kind in ("trial_pass", "trial_fail"):
            result["assembly"] = kind == "trial_pass"
        elif kind in ("hold", "release_hold"):
            result["hold"] = kind == "hold"
        if kind in TRANSITIONS:
            if result["down_since"] and kind != "downtime":
                total += (
                    Decimal(
                        str(
                            (
                                datetime.fromisoformat(e["occurred_at"])
                                - datetime.fromisoformat(result["down_since"])
                            ).total_seconds()
                        )
                    )
                    / 60
                )
                result["down_since"] = None
                result["downtime_minutes"] = total
            if kind == "downtime":
                result["down_since"] = e["occurred_at"]
                result["downtime_minutes"] = None
            result.update(
                state=TRANSITIONS[kind],
                machine_id=e["detail"].get("machine_id"),
                mold_id=e["detail"].get("mold_id"),
                at=e["occurred_at"],
            )
    return result


class Facts:
    def __init__(self, db, scope, *, costs=False, checkpoint=None):
        self.checkpoint = checkpoint
        self.factory = scope.factory
        self.revision = revision(db, self.factory)
        self.at = now()
        self.today = datetime.fromisoformat(self.at).astimezone(SHANGHAI).date()
        self.costs = costs and scope.allows("cost_read")

        def fetch(name, *columns, criteria=(), order=()):
            t = T[name]
            rows = db.execute(
                sa.select(*(columns or (t,)))
                .where(t.c.factory_id == self.factory, *criteria)
                .order_by(*order)
            ).mappings()
            if checkpoint is None:
                return rows
            def batches():
                for batch in rows.partitions(256):
                    checkpoint()
                    yield from batch
            return batches()

        self.masters = {r["id"]: r for r in fetch("masters")}
        v = T["versions"]
        cols = [
            v.c.id,
            v.c.master_id,
            v.c.fields,
            v.c.status,
            v.c.version,
            v.c.effective_from,
            v.c.effective_until,
        ]
        if self.costs:
            cols.append(v.c.prices)
        self.versions = {
            r["id"]: r for r in fetch("versions", *cols, order=(v.c.version,))
        }
        self.next_effective = {}
        latest = {}
        for item in self.versions.values():
            if item["status"] in ("confirmed", "inactive"):
                previous = latest.get(item["master_id"])
                if previous:
                    self.next_effective[previous] = item["effective_from"]
                latest[item["master_id"]] = item["id"]
        self.rolling = {}
        self.equipment_checks = {}
        self.setup_references = {}
        self.current = {}
        for vrow in self.versions.values():
            if vrow["effective_from"] <= self.at and vrow["status"] in (
                "confirmed",
                "inactive",
            ):
                self.current[vrow["master_id"]] = vrow
        self.current = {
            k: vrow
            for k, vrow in self.current.items()
            if vrow["status"] == "confirmed"
            and (not vrow["effective_until"] or vrow["effective_until"] > self.at)
        }
        self.settings = next(
            (
                vrow
                for k, vrow in self.current.items()
                if self.masters[k]["kind"] == "settings"
            ),
            {},
        )
        self.standard_targets = {
            Decimal(str(x["machine_a"])): Decimal(x["shots_per_day"])
            for x in self.settings.get("fields", {}).get("capacity_standards", [])
        }
        self.archived_targets = defaultdict(set)
        for k, info in self.current.items():
            if self.masters[k]["kind"] == "machine":
                a = number(info["fields"], "machine_a")
                target = number(info["fields"], "target")
                if a is not None and target is not None:
                    self.archived_targets[a].add(target)
        self.candidates = defaultdict(list)
        c, r = T["candidates"], T["rows"]
        q = (
            sa.select(c, r.c.sheet, r.c.row_no, r.c.batch_id)
            .join_from(
                c,
                r,
                sa.and_(c.c.factory_id == r.c.factory_id, c.c.source_row == r.c.id),
            )
            .where(c.c.factory_id == self.factory)
        )
        for index, candidate in enumerate(db.execute(q.order_by(c.c.sequence, c.c.id)).mappings()):
            if checkpoint and index % 256 == 0:
                checkpoint()
            self.candidates[candidate["demand_id"]].append(candidate)
        # A machine's rating can be revised without changing its asset ID. Only the
        # confirmed intake captures which rating supported an engineering price.
        self.pricing_evidence = {}
        if self.costs:
            p = T["previews"]
            committed = fetch(
                "previews",
                p.c.id,
                p.c.payload,
                criteria=(
                    p.c.state == "committed",
                    p.c.id.in_(
                        sa.select(c.c.preview_id).where(c.c.factory_id == self.factory)
                    ),
                ),
            )
            for preview in committed:
                for entry in preview["payload"].get("entries", []):
                    version = self.versions.get(entry.get("machine_version"), {})
                    decision = entry["decision"]
                    self.pricing_evidence[preview["id"], entry["row_id"]] = (
                        version.get("master_id"),
                        number(version.get("fields", {}), "machine_a"),
                        decision.get("process_version"),
                        decision.get("price"),
                    )
        self.candidate_positions = {}
        by_machine = defaultdict(list)
        for candidates in self.candidates.values():
            for item in candidates:
                by_machine[item["machine_id"]].append(item)
        for group in by_machine.values():
            for i, item in enumerate(
                sorted(group, key=lambda c: (c["sequence"], c["id"])), 1
            ):
                self.candidate_positions[item["id"]] = i
        self.openings = defaultdict(list)
        for item in fetch("openings"):
            self.openings[item["demand_id"]].append(item)
        self.reports = defaultdict(list)
        for item in fetch("reports"):
            self.reports[item["demand_id"]].append(item)
        self.events = defaultdict(list)
        self.shift_metadata = {}
        for item in fetch("events", order=(T["events"].c.revision,)):
            if item["kind"] == "shift_summary":
                self.shift_metadata[item["detail"]["report_id"]] = item["detail"]
                continue
            self.events[item["demand_id"]].append(item)
        self.state = {k: execution_state(items) for k, items in self.events.items()}
        self.published = db.scalar(
            sa.select(T["published"].c.plan_id).where(
                T["published"].c.factory_id == self.factory
            )
        )
        self.published_tasks = {
            r["demand_id"]: r
            for r in fetch("tasks", criteria=(T["tasks"].c.plan_id == self.published,))
        }

    def project_current(self, db):
        if not self.published_tasks:
            return
        from .forecast import evaluate
        from .ledger import find

        plan = dict(find(db, "plans", self.factory, self.published))
        plan["anchor"] = max(self.at, plan["anchor"])
        active = [
            j
            for k, j in self.published_tasks.items()
            if self.status(k)["state"] != "finished"
        ]
        forecasts, problems = evaluate(self, plan, active, live=True)
        blocked = {i["demand_id"] for i in problems}
        for job in active:
            k = job["demand_id"]
            self.rolling[k] = forecasts[k]
            if k in blocked:
                self.rolling[k] = {
                    key: value
                    for key, value in forecasts[k].items()
                    if key in ("mold_minutes", "color_minutes", "due")
                }
        for k in set(self.published_tasks) - {j["demand_id"] for j in active}:
            self.rolling[k] = {}

    def consistent(self, db):
        if revision(db, self.factory) != self.revision:
            raise HTTPException(409, "读取期间厂区资料已更新，请刷新")

    def target(self, machine, process):
        a = number(machine, "machine_a")
        if a is None:
            return None
        special = number(process, "target")
        if special is not None and number(process, "target_machine_a") == a:
            return special
        if a in self.standard_targets:
            return self.standard_targets[a]
        return (
            number(machine, "target")
            if len(self.archived_targets.get(a, ())) == 1
            else None
        )

    def fields(self, master):
        return self.current.get(master, {}).get("fields", {})

    def linked(self, fields, key):
        return self.versions.get(fields.get("references", {}).get(key), {})

    def live_version(self, version):
        return bool(
            version
            and self.current.get(version["master_id"], {}).get("id") == version["id"]
        )

    def status(self, demand):
        if demand not in self.state:
            self.state[demand] = execution_state([])
        return self.state[demand]

    def demand(self, ident):
        if self.masters.get(ident, {}).get("kind") != "demand":
            raise HTTPException(404, "本厂需求不存在")
        return self.fields(ident)

    def code(self, ident):
        v = self.fields(ident)
        return v.get("archive_code") or self.masters.get(ident, {}).get("code")

    def price_for(self, machine_fields, process, candidates):
        current_a = number(machine_fields, "machine_a")
        if not self.costs or current_a is None or not candidates:
            return None
        verified = None
        for item in candidates:
            evidence = self.pricing_evidence.get(
                (item["preview_id"], item["source_row"])
            )
            if not evidence:
                return None
            asset, rating, process_id, intake_price = evidence
            if (
                asset != item["machine_id"]
                or rating != current_a
                or process_id != process.get("id")
            ):
                return None
            price = intake_price or process.get("prices")
            if not price or (
                verified
                and (price["amount"], price["currency"])
                != (verified["amount"], verified["currency"])
            ):
                return None
            verified = price
        return verified

    def quantity_balance(self, ident, demand, proc):
        shots, engineering_shots = effective_quantity(demand, proc)
        openings, reports = self.openings.get(ident, []), self.reports.get(ident, [])
        # Separate measures may represent different outputs of the same shot.
        # A single verified measurement is required before combining production facts.
        completed = (
            openings[0]["net"] + sum(r["net"] for r in reports)
            if len(openings) == 1
            else None
        )
        balance = (
            shots - completed if shots is not None and completed is not None else None
        )
        remaining = max(0, balance) if balance is not None else None
        return shots, engineering_shots, completed, balance, remaining

    def planning_row(self, job):
        """Only the verified quantities used by eligibility and the common forecast."""
        ident = job["demand_id"]
        state = self.status(ident)
        proc = self.versions.get(job["process_version"], {}).get("fields", {})
        shots, engineering, _, _, remaining = self.quantity_balance(ident, self.fields(ident), proc)
        return dict(demand_code=self.code(ident), ready=state["material"], hold=state["hold"],
                    required=shots, engineering_shots=engineering, remaining=remaining,
                    target=self.target(self.fields(job["machine_id"]), proc))

    def row(self, ident, day=None, task=None):
        demand = self.demand(ident)
        candidates = self.candidates.get(ident, [])
        candidate = candidates[0] if len(candidates) == 1 else {}
        task = self.published_tasks.get(ident, {}) if task is None else task
        choice = task or candidate
        machine, mold = choice.get("machine_id"), choice.get("mold_id")
        equipment = self.fields(machine)
        process_v = self.versions.get(choice.get("process_version"), {}) or self.linked(
            demand, "process"
        )
        proc = process_v.get("fields", {})
        shots, engineering_shots, completed, balance, remaining = self.quantity_balance(ident, demand, proc)
        reports = self.reports.get(ident, [])
        weight = number(proc, "net_weight")
        execution = self.status(ident)
        forecast = self.rolling.get(
            ident, (task.get("snapshot") or {}).get("forecast", {})
        )
        by_shift = defaultdict(list)
        for item in reports:
            if item["business_date"] == str(day or self.today):
                by_shift[item["shift"]].append(item["net"])
        warehouse = self.linked(demand, "warehouse").get("fields", {}).get("warehouse")
        selected_candidate = task.get("candidate_id")
        price_sources = (
            [c for c in candidates if c["id"] == selected_candidate]
            if selected_candidate
            else candidates
        )
        price = self.price_for(equipment, process_v, price_sources)
        actual = execution["state"]
        if actual == "queued" and any(
            c["observed_state"] == "in_machine" for c in candidates
        ):
            actual = "observed"
        row = dict(
            id=ident,
            demand_code=self.code(ident),
            machine=self.code(machine),
            machine_id=machine,
            mold=self.code(mold),
            mold_id=mold,
            process_version=process_v.get("id"),
            candidate_id=choice.get("candidate_id") or candidate.get("id"),
            task_id=task.get("id"),
            sequence=task.get("sequence")
            if task
            else self.candidate_positions.get(candidate.get("id")),
            queue_kind="published"
            if task
            else "candidate"
            if candidate
            else "unassigned",
            locked=task.get("locked", False),
            actual=actual,
            ready=execution["material"],
            hold=execution["hold"],
            quality_sample=execution["sample"],
            quality_trial=execution["assembly"],
            automation=equipment.get("automation"),
            name=demand.get("name"),
            order_no=demand.get("order_no"),
            product=demand.get("product"),
            sets=number(demand, "required_sets"),
            required=shots,
            engineering_shots=engineering_shots,
            completed=completed,
            balance=balance,
            remaining=remaining,
            excess=max(0, -balance) if balance is not None else None,
            target=self.target(equipment, proc),
            runner_ratio=proc.get("runner_ratio"),
            color=proc.get("color"),
            pigment=proc.get("pigment"),
            material=proc.get("material"),
            net_weight=weight,
            material_kg=remaining * weight * Decimal("0.00101")
            if remaining is not None and weight is not None
            else None,
            order_date=demand.get("order_date"),
            due=demand.get("due") or forecast.get("due"),
            downtime=execution["downtime_minutes"],
            warehouse=warehouse,
            note=demand.get("dispatch_note") or demand.get("notes") or None,
            process_note=proc.get("notes") or None,
            day_shots=sum(by_shift["白班"]) if by_shift["白班"] else None,
            night_shots=sum(by_shift["夜班"]) if by_shift["夜班"] else None,
            capability=dict(
                machine_a=number(equipment, "machine_a"),
                tonnage=number(equipment, "tonnage"),
                robot_arm=equipment.get("robot_arm"),
                material=equipment.get("materials", []),
                type=equipment.get("machine_type"),
            ),
            review=not demand
            or completed is None
            or shots is None
            or number(proc, "required_injection") is None
            or self.target(equipment, proc) is None
            or number(equipment, "effective_injection") is None
            or demand.get("sample_required") is None
            or demand.get("trial_required") is None,
            forecast_basis=forecast.get("basis"),
            workshop=self.linked(equipment, "workshop").get("fields", {}).get("name"),
        )
        row.update(
            {
                k: forecast.get(k)
                for k in (
                    "mold_minutes",
                    "color_minutes",
                    "setup_minutes",
                    "start",
                    "end",
                    "completion_month",
                    "stock_in",
                    "slack",
                )
            }
        )
        ratio = (
            Decimal(str(proc["runner_ratio"]))
            if proc.get("runner_ratio") is not None
            else None
        )
        row["recycled_kg"] = (
            row["material_kg"] * ratio
            if row["material_kg"] is not None and ratio is not None
            else None
        )
        row["virgin_kg"] = (
            row["material_kg"] - row["recycled_kg"]
            if row["recycled_kg"] is not None
            else None
        )
        if self.costs:
            row["remaining_amount"] = (
                remaining * Decimal(str(price["amount"]))
                if remaining is not None and price
                else None
            )
            row["price"] = price.get("amount") if price else None
            row["currency"] = price.get("currency") if price else None
        return row
