from collections import defaultdict
from fastapi import HTTPException
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from app.schemas.injection_planning import Freeze
from .importing import intake_batch, original
from .ledger import command, eq, find, insert, digest, now
from .preview import checked_group
from .workbook import file_digest
from .master_data import append_import_version


def confirm(db, scope, batch_id, body, verify=None):
    scope.require("import_confirm")
    f = scope.factory

    def extras():
        snapshot = find(db, "previews", f, body.preview_id)
        if snapshot["batch_id"] != batch_id:
            raise HTTPException(404, "本厂批次内无此预览")
        entries = snapshot["payload"]["entries"]
        rights = (
            ["cost_read", "cost_write"]
            if any(e["decision"].get("price") for e in entries)
            else []
        )
        if any(c["delta"] for e in entries for c in e["changes"]):
            rights.append("master_write")
        return tuple(rights)

    def apply(_):
        batch = intake_batch(db, f, batch_id, lock=True)
        p = find(db, "previews", f, body.preview_id, lock=True)
        if p["batch_id"] != batch_id:
            raise HTTPException(404, "本厂批次内无此预览")
        old = p["payload"]
        if (
            p["state"] != "frozen"
            or batch["state"] != "ready"
            or p["fingerprint"] != body.fingerprint
            or batch["version"] != old["batch_version"]
            or p["base_revision"] != body.expected_revision
        ):
            raise HTTPException(409, "冻结预览已失效，请重新核对")
        src = find(db, "sources", f, batch["source_id"])
        path = original(f, src["digest"])
        if (
            not path.is_file()
            or src["digest"] != old["digest"]
            or file_digest(path) != src["digest"]
        ):
            raise HTTPException(409, "私有原件缺失或指纹变化")
        params = Freeze(
            batch_version=batch["version"],
            expected_revision=p["base_revision"],
            row_id=old["entries"][0]["row_id"],
            cutoff=old["cutoff"],
            shift_version=old["shift_version"],
        )
        rebuilt = checked_group(db, f, batch, params)
        if digest(rebuilt) != body.fingerprint:
            raise HTTPException(409, "依赖组或正式数据已变化")
        amounts = defaultdict(int)
        candidate_ids = []
        allocations = defaultdict(list)
        t = T["candidates"]
        seen = set()
        revised = set()
        cost_versions = {}
        for entry in rebuilt["entries"]:
            d = entry["decision"]
            if d.get("price") and d["process_version"] not in cost_versions:
                proc = find(db, "versions", f, d["process_version"])
                cost_versions[d["process_version"]] = append_import_version(
                    db, scope, proc, price=d["price"], reason=body.reason
                )
            existing = set()
            for change in entry["changes"]:
                demand = change["demand_id"]
                if change["existing"]:
                    existing.add(demand)
                if change["delta"] and demand not in revised:
                    v = find(db, "versions", f, change["version_id"])
                    fields = dict(v["fields"])
                    quantities = dict(fields.get("quantities", {}))
                    for field, value in change["delta"].items():
                        if field == "due":
                            fields["due"] = value
                        else:
                            quantities[field] = {
                                "value": str(value),
                                "unit": "套" if field == "required_sets" else "啤",
                                "state": "confirmed",
                                "evidence": d["coverage_evidence"],
                            }
                    fields["quantities"] = quantities
                    append_import_version(
                        db, scope, v, fields=fields, reason=body.reason
                    )
                    revised.add(demand)
            for a in d["allocations"]:
                if a["demand_id"] in existing or (
                    rebuilt["mode"] == "incremental" and not d["machine_id"]
                ):
                    continue
                key = a["demand_id"], a["measure"]
                amounts[key] += a["shots"]
                # Multiple allocations in one approved source group are allowed.
                # Earlier independent intake of the same demand and physical slot must be resolved first.
                if a["demand_id"] not in seen:
                    previous = db.scalar(
                        sa.select(t.c.id)
                        .where(t.c.factory_id == f, t.c.demand_id == a["demand_id"])
                        .limit(1)
                    )
                    if previous:
                        raise HTTPException(
                            409, "该需求已有接管候选，请核对既有事实或走主档版本修订"
                        )
                    seen.add(a["demand_id"])
                candidate = insert(
                    db,
                    "candidates",
                    f,
                    demand_id=a["demand_id"],
                    machine_id=d["machine_id"],
                    mold_id=d["mold_id"],
                    process_version=d["process_version"],
                    source_row=entry["row_id"],
                    preview_id=p["id"],
                    sequence=entry["row_no"],
                    observed_state=d["observed_state"],
                )
                allocations[key].append((candidate, a["shots"]))
                candidate_ids.append(candidate)
        opens = []
        if rebuilt["mode"] == "initial":
            for (demand, measure), amount in sorted(amounts.items()):
                opening = insert(
                    db,
                    "openings",
                    f,
                    demand_id=demand,
                    measure=measure,
                    cutoff=rebuilt["cutoff"],
                    unit="啤",
                    initial=amount,
                    net=amount,
                    version=1,
                    preview_id=p["id"],
                )
                opens.append(opening)
                for candidate, qty in allocations[(demand, measure)]:
                    insert(
                        db,
                        "allocations",
                        f,
                        opening_id=opening,
                        candidate_id=candidate,
                        initial=qty,
                        net=qty,
                    )
        db.execute(
            T["previews"]
            .update()
            .where(eq(T["previews"], f, p["id"]))
            .values(state="committed")
        )
        rows = T["rows"]
        for e in rebuilt["entries"]:
            db.execute(
                rows.update()
                .where(eq(rows, f, e["row_id"]))
                .values(decision=e["decision"] | {"committed_preview": p["id"]})
            )
        decisions = db.scalars(
            sa.select(rows.c.decision).where(
                rows.c.factory_id == f, rows.c.batch_id == batch_id
            )
        )
        if not any(
            d.get("resolution") == "verified" and not d.get("committed_preview")
            for d in decisions
        ):
            b = T["batches"]
            db.execute(
                b.update()
                .where(eq(b, f, batch_id))
                .values(state="confirmed", updated_at=now(), version=b.c.version + 1)
            )
        return {
            "preview_id": p["id"],
            "opening_ids": opens,
            "candidate_ids": candidate_ids,
            "source_rows": len(rebuilt["entries"]),
            "mode": rebuilt["mode"],
        }

    return command(db, scope, "import_confirm", body, batch_id, apply, verify, extras)


def correct(db, scope, ident, body, verify=None):
    def apply(_):
        f = scope.factory
        opening = find(db, "openings", f, ident, lock=True)
        if opening["version"] != body.expected_version:
            raise HTTPException(409, "期初已被冲正，请重新载入")
        a = T["allocations"]
        query = sa.select(a).where(a.c.factory_id == f, a.c.opening_id == ident)
        if body.allocation_id:
            query = query.where(a.c.id == body.allocation_id)
        choices = db.execute(query.limit(2).with_for_update()).mappings().all()
        if not choices:
            raise HTTPException(404, "该期初无此分摊")
        if len(choices) > 1:
            raise HTTPException(422, "请选择要冲正的原分摊")
        allocation = choices[0]
        if allocation["net"] + body.delta < 0:
            raise HTTPException(422, "冲正超过该笔分摊的可冲额度")
        net = opening["net"] + body.delta
        if net < 0:
            raise HTTPException(422, "冲正超过当前可冲额度")
        ver = opening["version"] + 1
        db.execute(
            T["openings"]
            .update()
            .where(eq(T["openings"], f, ident))
            .values(net=net, version=ver)
        )
        correction = insert(
            db, "corrections", f, opening_id=ident, delta=body.delta, after_version=ver
        )
        db.execute(
            a.update()
            .where(eq(a, f, allocation["id"]))
            .values(net=allocation["net"] + body.delta)
        )
        insert(
            db,
            "correction_allocations",
            f,
            id=correction,
            allocation_id=allocation["id"],
        )
        return {
            "id": ident,
            "correction_id": correction,
            "allocation_id": allocation["id"],
            "net": net,
            "version": ver,
        }

    return command(db, scope, "opening_correct", body, ident, apply, verify)
