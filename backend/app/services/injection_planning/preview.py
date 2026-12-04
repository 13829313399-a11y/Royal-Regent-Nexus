import re
from collections import deque
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import HTTPException

from app.models.injection_planning import tables as T

from .importing import intake_batch, review_scope
from .ledger import digest, find, insert
from .master_data import effective
from .workbook import numeric, ordinal
from .workbook_layout import V1, layout_for, plan_sheet

SHANGHAI = ZoneInfo("Asia/Shanghai")


def blocked(reason):
    raise HTTPException(422, reason)


def current_version(db, f, ident, kind, at):
    m = find(db, "masters", f, ident)
    v = effective(db, f, ident, at)
    if m["kind"] != kind or not v:
        blocked("截止时缺少本厂已核实的" + kind + "版本")
    return v


def time_windows(db, f, vid, cutoff):
    v = find(db, "versions", f, vid)
    current = current_version(
        db, f, v["master_id"], "shift", cutoff.astimezone(timezone.utc).isoformat()
    )
    if current["id"] != vid:
        blocked("班次版本在截止时无效")
    windows = {
        w["label"]: (
            time.fromisoformat(w["start"][:5]),
            time.fromisoformat(w["end"][:5]),
        )
        for w in v["fields"]["shift_windows"]
    }
    if cutoff.astimezone(SHANGHAI).time() not in {end for _, end in windows.values()}:
        blocked("截止必须是本厂已核实的交班瞬间")

    class VersionedWindows(dict):
        def at_date(self, iso, label):
            day = datetime.fromisoformat(iso).date()
            probe = (
                datetime.combine(day, self[label][0], SHANGHAI)
                .astimezone(timezone.utc)
                .isoformat()
            )
            version = effective(db, f, v["master_id"], probe)
            if not version:
                blocked("历史班次缺少适用的已核定时段")
            times = {
                w["label"]: (
                    time.fromisoformat(w["start"][:5]),
                    time.fromisoformat(w["end"][:5]),
                )
                for w in version["fields"]["shift_windows"]
            }
            if label not in times:
                blocked("历史班次归属待核实")
            start, end = times[label]
            a = datetime.combine(day, start, SHANGHAI)
            b = datetime.combine(day, end, SHANGHAI) + timedelta(days=int(end <= start))
            for instant in (a, b - timedelta(microseconds=1)):
                active = effective(
                    db, f, v["master_id"], instant.astimezone(timezone.utc).isoformat()
                )
                if not active or active["id"] != version["id"]:
                    blocked("班内的配置修订需现场划分")
            return start, end

    return VersionedWindows(windows)


def reconciled_shots(row, cutoff, windows, layout=V1):
    d = row["decision"]
    if not d["coverage_evidence"].strip():
        blocked("班次或现场覆盖依据不足")
    known = 0
    total = 0
    observed = {}
    future = 0
    included = 0
    for shift in row["shifts"]:
        if not shift["date"] or shift["shift"] not in windows or shift["value"] is None:
            blocked("存在未归属的班次实绩")
        key = shift["date"], shift["shift"]
        if key in observed:
            blocked("日期班次重复")
        qty = Decimal(shift["value"])
        if qty < 0 or qty % 1:
            blocked("有效啤数须为非负整数")
        start, end = (
            windows.at_date(shift["date"], shift["shift"])
            if hasattr(windows, "at_date")
            else windows[shift["shift"]]
        )
        a = datetime.combine(
            datetime.fromisoformat(shift["date"]).date(), start, SHANGHAI
        )
        b = datetime.combine(a.date(), end, SHANGHAI) + timedelta(
            days=int(end <= start)
        )
        if a < cutoff < b:
            blocked("班次跨越截止，请先分清实绩依据")
        observed[key] = int(qty)
        total += int(qty)
        if b <= cutoff:
            known += int(qty)
            included += 1
        elif a >= cutoff:
            future += int(qty)
    cell = row["cells"].get(layout.columns["cumulative"], {})
    cached = numeric(cell)
    if d["basis"] == "shifts" and cell.get("formula_type"):
        formula = (
            (cell.get("verified_sum") or cell.get("formula") or "")
            .upper()
            .replace("$", "")
            .replace(" ", "")
            .lstrip("=")
        )
        match = re.fullmatch(
            rf"SUM\({layout.shift_start}([0-9]+):([A-Z]{{1,3}})([0-9]+)\)", formula
        )
        if (
            not match
            or int(match[1]) != row["row_no"]
            or int(match[3]) != row["row_no"]
            or any(ordinal(s["column"]) > ordinal(match[2]) for s in row["shifts"])
        ):
            blocked("累计公式覆盖范围未经核对，请核对现场及班次依据")
    if cached is not None and (cached < 0 or cached % 1):
        blocked("累计原值不是有效啤数")
    if d["basis"] == "field_observation":
        amount = d["field_shots"]
        if amount is None or (included and amount != known):
            blocked("现场期初与截止前已核实的班次记录不符")
    else:
        if not included:
            blocked("截止前未登记班次，须提供独立的现场累计及依据")
        if cached is not None and cached != total:
            blocked("整行累计与班次明细存在差异")
        amount = known
    if sum(a["shots"] for a in d["allocations"]) != amount:
        blocked("分摊量与截止前核实数量不守恒")
    return {
        "opening": amount,
        "before": known,
        "after": future,
        "observations": len(observed),
        "cached": str(cached) if cached is not None else None,
        "basis": d["basis"],
    }


def checked_group(db, f, batch, body):
    t = T["rows"]
    layout = layout_for(batch["coverage"])
    if not layout or not batch["profile_id"] or not batch["region_end"]:
        blocked("请先批准字段映射和接管区域")
    profile = find(db, "profiles", f, batch["profile_id"])
    if profile["state"] != "approved" or profile["signature"] != batch["coverage"].get(
        "signature"
    ):
        blocked("字段映射已停用或结构变化")
    if batch["mode"] == "history":
        blocked("历史参考批次仅供核对")
    rows = (
        db.execute(
            sa.select(t)
            .where(
                t.c.factory_id == f,
                t.c.batch_id == batch["id"],
                t.c.sheet == plan_sheet(batch["coverage"]),
                t.c.row_no <= batch["region_end"],
                t.c.category.in_(("detail", "inspect")),
            )
            .order_by(t.c.row_no)
        )
        .mappings()
        .all()
    )
    if any(not r["decision"].get("resolution") for r in rows):
        blocked("区域内仍有未决定的业务行，请核对或填写排除原因")
    if (
        batch["coverage"]
        .get("sheets", {})
        .get(plan_sheet(batch["coverage"]), {})
        .get("last_xml_row", 0)
        < batch["region_end"]
    ):
        blocked("所选区域超出已扫描范围")
    verified = {
        r["id"]: r
        for r in rows
        if r["decision"]["resolution"] == "verified"
        and not r["decision"].get("committed_preview")
    }
    if body.row_id not in verified:
        blocked("请选择已核实的接管行")
    owners = {}

    def keys(row):
        d = row["decision"]
        return [
            k
            for k in [
                ("machine", d["machine_id"]),
                ("mold", d["mold_id"]),
                *(("demand", a["demand_id"]) for a in d["allocations"]),
            ]
            if k[1]
        ]

    for r in verified.values():
        for key in keys(r):
            owners.setdefault(key, []).append(r["id"])
    queue = deque([body.row_id])
    selected = set()
    while queue:
        ident = queue.popleft()
        if ident in selected:
            continue
        selected.add(ident)
        for key in keys(verified[ident]):
            queue.extend(n for n in owners.pop(key, []) if n not in selected)
    cutoff = body.cutoff
    if batch["mode"] == "initial" and not body.shift_version:
        blocked("期初必须指定已核实的班次版本")
    windows = (
        time_windows(db, f, body.shift_version, cutoff)
        if batch["mode"] == "initial"
        else {}
    )
    at = cutoff.astimezone(timezone.utc).isoformat()
    entries = []
    updates = {}
    prices = {}
    pairs = {}
    items = T["candidates"]
    occupied = db.execute(
        sa.select(items.c.machine_id, items.c.mold_id).where(
            items.c.factory_id == f, items.c.observed_state == "in_machine"
        )
    ).all()

    def occupy(machine, mold):
        for key, value in [(("machine", machine), mold), (("mold", mold), machine)]:
            if key in pairs and pairs[key] != value:
                blocked("已核在机记录存在机台或实体模占用冲突")
            pairs[key] = value

    for machine_id, mold_id in occupied:
        occupy(machine_id, mold_id)
    observations = {}
    for r in sorted((verified[k] for k in selected), key=lambda x: x["row_no"]):
        d = r["decision"]
        if d["observed_state"] == "in_machine":
            occupy(d["machine_id"], d["mold_id"])
        machine = (
            current_version(db, f, d["machine_id"], "machine", at)
            if d["machine_id"]
            else None
        )
        mold = (
            current_version(db, f, d["mold_id"], "mold_instance", at)
            if d["mold_id"]
            else None
        )
        proc = (
            find(db, "versions", f, d["process_version"])
            if d["process_version"]
            else None
        )
        if (
            proc
            and current_version(db, f, proc["master_id"], "process", at)["id"]
            != proc["id"]
        ):
            blocked("工程版本已失效")
        if mold:
            definition = mold["fields"]["references"].get("definition")
            refs = proc["fields"]["references"] if proc else {}
            if (
                not definition
                or not refs.get("definition")
                or find(db, "versions", f, definition)["master_id"]
                != find(db, "versions", f, refs["definition"])["master_id"]
            ):
                blocked("工艺与实体模定义不符")
            if (
                refs.get("instance")
                and find(db, "versions", f, refs["instance"])["master_id"]
                != d["mold_id"]
            ):
                blocked("工艺限定另一实体模")
        if d.get("price"):
            if proc["master_id"] in prices and prices[proc["master_id"]] != d["price"]:
                blocked("同一工程版本存在相互矛盾的计价依据")
            prices[proc["master_id"]] = d["price"]
        differences = []
        for a in d["allocations"]:
            demand = current_version(db, f, a["demand_id"], "demand", at)
            if (
                proc
                and demand["fields"].get("references", {}).get("process") != proc["id"]
            ):
                blocked("需求尚未绑定该工程口径")
            if a["measure"] != "shots":
                blocked("P1 开账需采用已核定的有效啤计量口径")
            if batch["mode"] == "incremental":
                proposed = a.get("demand_update")
                # Confirm current demand revision independently of the historical handover cutoff.
                parent = find(db, "masters", f, a["demand_id"])
                v = T["versions"]
                current = (
                    db.execute(
                        sa.select(v).where(
                            v.c.factory_id == f,
                            v.c.master_id == parent["id"],
                            v.c.version == parent["version"],
                        )
                    )
                    .mappings()
                    .one()
                )
                if current["status"] != "confirmed":
                    blocked("增量需求当前版本未核实")
                delta = {}
                if proposed:
                    if proposed["expected_version"] != parent["version"]:
                        raise HTTPException(409, "需求版本已更新")
                    quantities = current["fields"].get("quantities", {})
                    for k in ("required_sets", "required_shots"):
                        new = proposed.get(k)
                        old = quantities.get(k, {})
                        if new is not None and (
                            old.get("state") != "confirmed"
                            or old.get("value") is None
                            or Decimal(str(old["value"])) != new
                        ):
                            delta[k] = new
                    due = proposed.get("internal_due")
                    if due is not None and due != current["fields"].get("due"):
                        delta["due"] = due
                if "required_shots" in delta:
                    o = T["openings"]
                    actual = (
                        db.scalar(
                            sa.select(sa.func.sum(o.c.net)).where(
                                o.c.factory_id == f, o.c.demand_id == parent["id"]
                            )
                        )
                        or 0
                    )
                    if delta["required_shots"] < actual:
                        blocked("拟修订订单少于已确认有效期初")
                if delta and parent["id"] in updates and updates[parent["id"]] != delta:
                    blocked("同一需求存在不同修改提议")
                if delta:
                    updates[parent["id"]] = delta
                c = T["candidates"]
                prior = (
                    db.execute(
                        sa.select(c.c.id, c.c.machine_id, c.c.mold_id).where(
                            c.c.factory_id == f, c.c.demand_id == parent["id"]
                        )
                    )
                    .mappings()
                    .all()
                )
                if (
                    prior
                    and machine
                    and not any(
                        x["machine_id"] == d["machine_id"]
                        and x["mold_id"] == d["mold_id"]
                        for x in prior
                    )
                ):
                    blocked("已有候选位置与增量原件不一致")
                differences.append(
                    {
                        "demand_id": parent["id"],
                        "version_id": current["id"],
                        "delta": delta,
                        "classification": "changed"
                        if delta
                        else "unchanged"
                        if prior
                        else "new",
                        "existing": bool(prior),
                    }
                )
        totals = (
            reconciled_shots(r, cutoff, windows, layout)
            if batch["mode"] == "initial"
            else None
        )
        if totals:
            for a in d["allocations"]:
                if a["shots"] == 0:
                    continue
                key = (a["demand_id"], a["measure"])
                before = set()
                for s in r["shifts"]:
                    if (
                        not s["date"]
                        or s["shift"] not in windows
                        or not s["value"]
                        or Decimal(s["value"]) <= 0
                    ):
                        continue
                    start, end = windows.at_date(s["date"], s["shift"])
                    stop = datetime.combine(
                        datetime.fromisoformat(s["date"]).date(), end, SHANGHAI
                    ) + timedelta(days=int(end <= start))
                    if stop <= cutoff:
                        before.add((s["date"], s["shift"]))
                old = observations.get(key)
                if old is not None and (
                    not old
                    or not before
                    or d["basis"] == "field_observation"
                    or old & before
                ):
                    blocked(
                        "同一需求的多行累计覆盖相同或未分明的班次，请选择唯一依据并核实分摊"
                    )
                observations[key] = (
                    (old or set()) | before if d["basis"] == "shifts" else set()
                )
        if totals is None and any(a["shots"] for a in d["allocations"]):
            blocked("增量接管不得增加期初")
        entries.append(
            {
                "row_id": r["id"],
                "row_no": r["row_no"],
                "row_version": r["version"],
                "decision": d,
                "machine_version": machine["id"] if machine else None,
                "mold_version": mold["id"] if mold else None,
                "totals": totals,
                "changes": differences,
                "machine_code": machine["fields"].get("archive_code")
                if machine
                else None,
                "mold_code": mold["fields"].get("archive_code") if mold else None,
                "process_code": proc["fields"].get("archive_code") if proc else None,
                "demand_codes": {
                    a["demand_id"]: current_version(
                        db, f, a["demand_id"], "demand", at
                    )["fields"].get("archive_code")
                    for a in d["allocations"]
                },
            }
        )
    return {
        "batch": batch["id"],
        "batch_version": batch["version"],
        "factory": f,
        "digest": batch["coverage"]["sha256"],
        "mode": batch["mode"],
        "region_end": batch["region_end"],
        "profile": profile["id"],
        "mapping": profile["mapping"],
        "excluded": digest(
            [
                (r["id"], r["version"], r["decision"])
                for r in rows
                if r["decision"]["resolution"] == "ignore"
            ]
        ),
        "cutoff": at,
        "shift_version": body.shift_version,
        "base_revision": body.expected_revision,
        "entries": entries,
    }


def freeze(db, scope, batch_id, body, verify=None):
    scope.require("import_preview")
    f = scope.factory
    ft = T["factories"]
    try:
        current = db.execute(
            ft.update()
            .where(ft.c.id == f)
            .values(revision=ft.c.revision)
            .returning(ft.c.revision)
        ).scalar_one()
        if verify:
            scope = verify(scope)
            scope.require("import_preview")
        batch = intake_batch(db, f, batch_id, lock=True)
        if (
            batch["state"] != "ready"
            or batch["version"] != body.batch_version
            or body.expected_revision != current
        ):
            raise HTTPException(409, "批次或厂区资料已更新")
        payload = checked_group(db, f, batch, body)
        if any(e["decision"].get("price") for e in payload["entries"]):
            scope.require("cost_read")
        mark = digest(payload)
        p = T["previews"]
        ident = db.scalar(
            sa.select(p.c.id).where(
                p.c.factory_id == f,
                p.c.batch_id == batch_id,
                p.c.fingerprint == mark,
                p.c.state == "frozen",
            )
        )
        if not ident:
            ident = insert(
                db,
                "previews",
                f,
                batch_id=batch_id,
                fingerprint=mark,
                payload=payload,
                state="frozen",
                actor=scope.user.id,
                base_revision=current,
            )
        db.commit()
        return {
            "id": ident,
            "fingerprint": mark,
            "base_revision": current,
            "rows": len(payload["entries"]),
        }
    except BaseException:
        db.rollback()
        raise


def frozen_previews(db, scope, batch_id):
    review_scope(scope)
    intake_batch(db, scope.factory, batch_id)
    t = T["previews"]
    rows = (
        db.execute(
            sa.select(t)
            .where(t.c.factory_id == scope.factory, t.c.batch_id == batch_id)
            .order_by(t.c.base_revision.desc(), t.c.id)
            .limit(100)
        )
        .mappings()
        .all()
    )
    from .ledger import epoch

    r = T["receipts"]
    own = {}
    if scope.allows("import_confirm"):
        ids = [p["id"] for p in rows if p["state"] == "committed"]
        if ids:
            receipts = db.execute(
                sa.select(r.c.operation_id, r.c.result).where(
                    r.c.factory_id == scope.factory,
                    r.c.actor == scope.user.id,
                    r.c.epoch == epoch(scope),
                    r.c.action == "import_confirm",
                    r.c.result["data"]["preview_id"].as_string().in_(ids),
                )
            ).mappings()
            for record in receipts:
                if all(scope.allows(a) for a in record["result"]["extra_actions"]):
                    own[record["result"]["data"]["preview_id"]] = record["operation_id"]
    return [
        {
            "id": p["id"],
            "fingerprint": p["fingerprint"],
            "state": p["state"],
            "base_revision": p["base_revision"],
            "operation_id": own.get(p["id"]),
            "cutoff": p["payload"]["cutoff"],
            "source_digest": p["payload"]["digest"],
            "profile": p["payload"]["profile"],
            "shift_version": p["payload"]["shift_version"],
            "entries": [
                {
                    "row_no": e["row_no"],
                    "totals": e["totals"],
                    "machine_version": e["machine_version"],
                    "mold_version": e["mold_version"],
                    "changes": e["changes"],
                    "price": e["decision"].get("price"),
                    **{
                        key: e[key]
                        for key in ("machine_code", "mold_code", "process_code")
                    },
                    "allocations": [
                        {**a, "code": e["demand_codes"][a["demand_id"]]}
                        for a in e["decision"]["allocations"]
                    ],
                    **{
                        key: e["decision"][key]
                        for key in (
                            "machine_id",
                            "mold_id",
                            "process_version",
                            "observed_state",
                            "coverage_evidence",
                        )
                    },
                }
                for e in p["payload"]["entries"]
            ],
        }
        for p in rows
        if scope.allows("cost_read")
        or not any(e["decision"].get("price") for e in p["payload"]["entries"])
    ]
