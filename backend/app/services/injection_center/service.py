"""All mutations bump every participating draft within a single transaction."""

import json
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.time import business_now
from app.models.injection_center import Change, Draft, Master, Release, Shipment, Shot

from . import (
    catalog,
    catalog_excel,
    deadlines,
    engine,
    handover,
    joint,
    material_limits,
    pace,
    pace_moves,
    schedule_reset,
    shift_review,
    shift_sheet,
    tool_order,
    warehouse_review,
)
from .catalog import hydrate
from .core_pull import UNKNOWN, normalized_size
from .engine import (
    HOLD,
    INTERRUPTIONS,
    PLANTS,
    RATES,
    amount,
    blank,
    current,
    fit,
    last_shift,
    move,
    ordered,
    plan,
    production_status,
    refresh_running,
    require,
    respects_locks,
    scheduled,
)
from .excel import EDITABLE, day_text, number, preview_standard, preview_warehouse, txt
from .schedule_history import last_clear, release

CONFLICT = "其他窗口已更新排期，输入已保留。请刷新核对后再提交。"


def uid():
    return uuid4().hex


def recover_run_cutoffs(db, factory, data):
    """Reconstruct pre-automation interruptions on the working copy only."""
    data["toolRunAfter"] = {}
    cutoffs = data.setdefault("runAfter", {})
    stations = {}
    detached = set()
    for state in data.get("mounted", {}).values():
        handover.end_tool_run(data, state.get("previous"), state.get("downAt"))
    events = (
        select(Change.kind, Change.stamp, Change.details)
        .where(
            Change.factory == factory,
            Change.kind.in_(("handover", "machine", "move", "status", "restore")),
        )
        .order_by(Change.version)
        .execution_options(yield_per=250)
    )
    for kind, stamp, event in db.execute(events):
        interrupted = set()
        if kind == "handover" and event.get("operation") == "down":
            mid, tool = event.get("machine"), event.get("fromTool")
            handover.end_tool_run(data, tool, stamp)
            # A down event also references the next job. Only the installed
            # group needs a fresh start when requeued on the very same machine.
            for oid in event.get("ids", []):
                row = data["orders"].get(oid)
                if (
                    row
                    and oid != event.get("nextId")
                    and row["tool"] == tool
                    and stations.get(oid, mid) == mid
                ):
                    detached.add(oid)
        elif kind == "machine":
            former = (event.get("before") or {}).get("tool")
            if former and former != (event.get("after") or {}).get("tool"):
                handover.end_tool_run(data, former, stamp)
        elif kind == "move":
            for change in event.get("moves", []):
                mid = change["machine"]
                for oid in change["ids"]:
                    before = (event.get("before", {}).get(oid) or [None])[0]
                    old = stations.get(oid, before)
                    if oid in detached or (old and old != mid):
                        interrupted.add(oid)
                    detached.discard(oid)
                    stations[oid] = mid
        elif kind == "status" and event.get("status") == "恢复":
            interrupted.update(
                oid
                for oid, old in event.get("old", {}).items()
                if old and old[0] in INTERRUPTIONS
            )
        elif kind == "restore":
            interrupted.update(event.get("ids", []))
        for oid in interrupted:
            if oid in data["orders"]:
                cutoffs[oid] = max(cutoffs.get(oid, ""), stamp)
    for info in db.scalars(select(Shipment.data).where(Shipment.origin == factory)):
        handover.end_tool_run(data, info.get("tool"), info.get("arrived"))


def read(db, f):
    require(f in PLANTS, "此厂区没有注塑部", 403)
    d = db.get(Draft, f)
    if not d:
        return 0, blank()
    data = deepcopy(d.data)
    if "toolRunAfter" not in data:
        recover_run_cutoffs(db, f, data)
    # Pre-field handoffs have no loanCore. Only consult the exact sender line
    # for an active accepted shipment; never copy the other plant's catalog.
    for row in data["orders"].values():
        if not row.get("loan") or "loanCore" in row or row.get("status") == "已归档":
            continue
        shipment = db.get(Shipment, row["loan"])
        if not (
            shipment
            and shipment.target == f
            and shipment.data["state"] == "已接模"
            and row["id"] in shipment.data.get("loanIds", [])
        ):
            continue
        origin = db.get(Draft, shipment.origin)
        sent = origin.data["orders"].get(row.get("sourceId")) if origin else None
        if (
            sent
            and sent.get("shipment") == shipment.id
            and sent["mold"] == row["mold"]
            and row["id"] in sent.get("linked", [])
        ):
            original = deepcopy(sent)
            hydrate(db, shipment.origin, [original])
            row["loanCore"] = original["coreRequirement"]
    hydrate(db, f, [*data["orders"].values(), *data["tools"].values()])
    catalog.mark_unavailable(data, f, catalog.coordinator(db)[1])
    # Earlier offline fixtures defaulted every unmarked machine to True.
    if data.get("source"):
        for m in data["machines"].values():
            if m.get("core") is True and not m.get("coreConfirmedAt"):
                m["core"] = None
    return d.version, data


def base_time(data):
    return (
        datetime.fromisoformat(data["anchor"])
        if data["anchor"]
        else current().replace(second=0)
    )


def journal(db, data):
    # Each handoff has a private line ID. An owner can roll up those lines,
    # while a receiver only sees its own events and the agreed opening balance.
    owners = {
        loan: r["id"] for r in data["orders"].values() for loan in r.get("linked", [])
    }
    keys = [*data["orders"], *owners]
    rows = []
    for i in range(0, len(keys), 800):
        rows.extend(
            db.scalars(
                select(Shot)
                .where(Shot.line.in_(keys[i : i + 800]))
                .order_by(Shot.stamp, Shot.id)
            )
        )
    for i, x in enumerate(rows):
        if x.line in owners:
            rows[i] = Shot(
                id=x.id,
                line=owners[x.line],
                factory=x.factory,
                day=x.day,
                shift=x.shift,
                qty=x.qty,
                actor=x.actor,
                stamp=x.stamp,
                note=x.note,
            )
    for row in data["orders"].values():
        if row.get("opening"):
            rows.append(
                Shot(
                    id="opening-" + row["id"],
                    line=row["id"],
                    factory=row["owner"],
                    day=row["accepted"][:10],
                    shift="期初",
                    qty=row["opening"],
                    actor="交接",
                    stamp=row["accepted"],
                    note="外发前已啤",
                )
            )
    rows.sort(key=lambda x: (x.stamp, x.id))
    totals = Counter()
    for x in rows:
        totals[x.line] += x.qty
    return rows, totals


def receipts(db, f):
    return [
        dict(**s.data, id=s.id, origin=s.origin, target=s.target)
        for s in db.scalars(
            select(Shipment).where(or_(Shipment.origin == f, Shipment.target == f))
        )
    ]


def planning_state(db, f, data):
    """One view of current production for the board, simulation and export."""
    require(
        all(
            not row.get("machine") or row["machine"] in data["machines"]
            or row["status"] in {"已归档", "等模", "外发"} or row.get("detached")
            for row in data["orders"].values()
        ),
        "排期中有明细的机台不存在，请先核对机台资料。", 409,
    )
    shots, totals = journal(db, data)
    pub = release(db, f)
    project_running(data, f, shots, totals, pub)
    return handover.with_run_colors(data, f, pub, shots, totals), shots, totals, pub


def project_running(data, factory, shots, totals, pub):
    # Current status follows the local ledger, including pre-automation drafts.
    # This evidence is private to this working copy, not a second ledger.
    data["_localOutput"] = handover.local_output(data, factory, shots, totals)
    if "_asOf" not in data:
        data["_asOf"] = current()
    handover.completed_runs(data, totals, pub, data["_asOf"])
    refresh_running(data, totals)


def public_row(row, slot):
    keep = [
        "id",
        "machine",
        "rank",
        "tool",
        "mold",
        "bill",
        "name",
        "sku",
        "qty",
        "color",
        "powder",
        "material",
        "fixture",
        "arm",
        "kind",
        "needsCore",
        "rating",
        "coreRequirement",
        "screw",
        "loan",
        "note",
        "special",
        "limits",
    ]
    return {
        **{k: row.get(k) for k in keep},
        **{k: slot.get(k) for k in ("start", "end", "prepare", "change", "setup")},
    }


def release_view(db, f, data, pub, totals):
    """Use one eligibility check for the floor and the scheduler's release alerts."""
    visible = []
    queue = []
    held = {}
    released = deepcopy(pub.rows) if pub else []
    snapshots = {row["id"]: row for row in pub.rows} if pub else {}
    for row in released:
        live = data["orders"].get(row["id"])
        if live and live.get("mold") == row["mold"] and live.get("needsCore") is True:
            row["needsCore"] = True
        if live and live.get("loan") and live["loan"] == row.get("loan"):
            row["loanCore"] = live.get("loanCore")
    hydrate(db, f, released)
    for row in released:
        live = data["orders"].get(row["id"])
        if (
            not live
            or live.get("withdrawn", 0) >= pub.version
            or data.get("unloaded", {}).get(row["id"], 0) >= pub.version
            or live.get("status") in {"外发", "等模", "已归档"}
        ):
            continue
        machine = data["machines"][row["machine"]]
        if live.get("inventoryReview"):
            row["inventoryReview"] = True
        # Apply current safety constraints without exposing new draft scheduling.
        match = fit(data, row, machine)
        approved = snapshots[row["id"]]
        # A hold hides the operation, but a real down still clears the
        # installed run in this release, including already finished lines.
        snapshot = {
            **approved,
            "done": totals[row["id"]],
            "left": row["qty"] - totals[row["id"]],
        }
        queue.append(snapshot)
        safety_changed = any(
            (row.get(k) or "") != (approved.get(k) or "")
            for k in ("rating", "coreRequirement", "arm", "fixture", "limits")
        )
        if (
            row["machine"] in held
            or safety_changed
            or match["coreIssue"]
            or match.get("checkMaterial")
            or any(reason.endswith("能力待确认") for reason in match["reasons"])
            or match["level"] == "不可接"
        ):
            held.setdefault(row["machine"], row["id"])
            continue
        visible.append(snapshot)
    return visible, held, queue


def _release_holds(data, pub, slots, held):
    """Keep current and published stations out of trials until a hold is cleared."""
    lines = list(held.values())
    stations = set(held)
    for snapshot in pub.rows if pub else ():
        oid, mid = snapshot["id"], snapshot["machine"]
        if oid not in slots:
            continue
        row = data["orders"][oid]
        # A correction can reopen an order behind a running successor.
        # Its old release is withheld even after a manual draft move.
        deferred = row.get("withdrawn", 0) >= pub.version
        if deferred:
            lines.append(oid)
        if deferred or mid in held:
            stations.update((mid, row["machine"]))
    return lines, stations


def _move_receipt(db, factory, version, actor_id, epoch, through):
    # The next draft edit (including a publication) supersedes this exact move.
    details = db.scalar(
        select(Change.details).where(
            Change.factory == factory, Change.version == version, Change.kind == "move"
        )
    )
    restore = (details or {}).get("paceRestore") or (details or {}).get("jointRestore")
    if (
        restore
        and restore["actor"] == actor_id
        and restore["catalog"] == epoch
        and restore["through"] == through
    ):
        return details
    return None


def board(db, f, floor=False, *, actor_id=None):
    # Never attach a new revision to older master data. At READ COMMITTED,
    # a second factory may update standards between any two reads.
    epoch = catalog.revision(db)
    v, data = read(db, f)
    result = _board(db, f, floor, v, data, epoch)
    if not floor and actor_id and v > result["releases"]:
        prior = _move_receipt(db, f, v, actor_id, epoch, result["pace"]["through"])
        if prior and "jointRestore" in prior:
            saved = prior["jointRestore"]
            result["jointAdopted"] = {
                "changes": saved["changes"],
                "saved": saved["saved"],
                "through": saved["through"],
            }
        elif prior:
            oid = prior["ids"][0]
            result["pace"]["adopted"] = {
                "id": oid,
                "from": prior["before"][oid][0],
                "machine": prior["moves"][0]["machine"],
                "stock": prior["paceRestore"]["stock"],
            }
    actual = db.scalar(select(Draft.version).where(Draft.factory == f)) or 0
    require(v == actual and epoch == catalog.revision(db), CONFLICT, 409)
    return result


def _responses(db, factory, *, since=None):
    query = select(Change).where(
        Change.factory == factory,
        Change.kind == "resolve",
        Change.version > last_clear(factory),
    )
    if since:
        query = query.where(Change.stamp >= since.isoformat())
    return {
        event.details["ref"]: {
            **event.details["alert"],
            "closedAt": event.stamp,
            "closedBy": event.actor,
            "reply": event.details.get("reply", ""),
        }
        for event in db.scalars(query.order_by(Change.version.desc()).limit(800))
    }


def _board(db, f, floor, v, data, epoch):
    data, shots, totals, pub = planning_state(db, f, data)
    visible, held, queue = release_view(db, f, data, pub, totals)
    if floor:
        visible_ids = {x["id"] for x in visible}
        steps = handover.steps(
            data, queue, pub.version if pub else 0, held, visible_ids
        )
        responses = _responses(db, f, since=data["_asOf"] - timedelta(days=7))
        return {
            "rows": visible,
            "stations": list(data["machines"]),
            "steps": steps,
            "preparations": handover.preparations(data, f, pub, visible, steps, shots),
            "feedback": [*data.get("floorIssues", {}).values(), *responses.values()],
            "held": sorted(held),
            "version": pub.version if pub else 0,
            "stamp": pub.stamp if pub else "",
            "updated": max(
                [x.stamp for x in shots if x.line in visible_ids]
                + [pub.stamp if pub else ""]
            ),
        }
    shift = last_shift(data["_asOf"])
    responses = _responses(db, f)
    at = base_time(data)
    slots = plan(data, totals, at)
    hold_ids, held_stations = _release_holds(data, pub, slots, held)
    timings = {}
    report = pace.outlook(
        db,
        f,
        data,
        shots,
        totals,
        pub,
        visible,
        slots,
        shift,
        at=at,
        held=held_stations,
        timings=timings,
    )
    rows = [
        {
            **r,
            **amount(r, totals[r["id"]]),
            "status": production_status(r, totals[r["id"]]),
            "slot": slots.get(r["id"]),
        }
        for r in ordered(data["orders"])
    ]
    shipments = receipts(db, f)
    return {
        "version": v,
        "scheduleReset": {
            **schedule_reset.preview(db, f, data, pub, shipments, shots),
            "backups": data.get("scheduleBackups", []),
        },
        "at": at.isoformat(),
        "shift": shift,
        "shiftChecks": shift_review.missing(db, f, data, shots, shift),
        "pace": report,
        "deadlines": deadlines.guidance(
            data, f, totals, slots, report, at, held_stations, timings
        ),
        "rows": rows,
        "catalogVersion": epoch,
        "floorIssues": data.get("floorIssues", {}),
        "mounted": data.get("mounted", {}),
        "handoverLog": [
            {
                **e.details,
                **responses.get(e.key, {}),
                "actor": e.actor,
                "stamp": e.stamp,
            }
            for e in db.scalars(
                select(Change)
                .where(
                    Change.factory == f,
                    Change.kind == "handover",
                    Change.version > last_clear(f),
                )
                .order_by(Change.version.desc())
                .limit(800)
            )
        ],
        "published": pub.rows if pub else [],
        "releaseHolds": hold_ids,
        "source": data["source"],
        "anchor": data["anchor"],
        "daysOff": data["daysOff"],
        "releases": pub.version if pub else 0,
        "issues": data["issues"],
        "rates": {**data["rates"], "10A": RATES["10A"].copy()},
        "machines": list(data["machines"].values()),
        "materialChecks": [
            {"machine": mid, "resin": resin, "note": note}
            for mid, m in data["machines"].items()
            for resin, note in material_limits.cautions(
                m, [material_limits.material_text(x) for x in engine.words(m.get("ban"))]
            )
        ],
        "sharedTools": tool_order.summary(data, totals, slots, at),
        "tools": data["tools"],
        "shipments": shipments,
        "shots": schedule_reset.ledger(shots),
    }


def check_edit(r):
    require(
        not r.get("locked") and r["status"] not in {"外发", "已归档", "等模", "生产中"},
        "订单已锁定、在制、已归档或外发",
    )


def validate_order(r, done, prior_qty=None):
    for k in (
        "qty",
        "target",
        "weight",
        "price",
        "pieces",
        "sets",
        "setup",
        "wash",
        "gross",
        "water",
    ):
        if k in r:
            r[k] = number(r[k], k == "qty", k in ("qty", "target", "pieces", "sets"))
    require(
        r.get("qty")
        and (r["qty"] >= done or r["qty"] == prior_qty or r.get("status") == "已归档"),
        "需求不能低于已啤数量",
    )
    require(
        catalog.valid_key(catalog.code(r.get("mold"))) and r.get("bill"),
        "请填写有效模号和单号",
    )
    for k in ("setup", "wash"):
        if r.get(k) is not None:
            require(0 < r[k] <= 10080, "转模或转色时长应大于 0，单位为分钟")
    for k in ["ordered", "due"]:
        r[k] = day_text(r.get(k))


def normalize(values):
    return {k: (v.strip() if isinstance(v, str) else v) for k, v in values.items()}


def select_rows(data, ids):
    require(
        ids and len(ids) == len(set(ids)) and set(ids) <= data["orders"].keys(),
        "请重新选择本厂订单",
    )
    return [data["orders"][oid] for oid in ids]


def protect_queue(data, totals, before, stamp):
    """A resumed or newly short line must not displace in-progress or locked work."""
    live = list(scheduled(data["orders"], totals))
    returning = {r["id"] for r in live if r["id"] not in before}
    if not returning:
        return
    anchors = {
        r["machine"]: r["id"]
        for r in live
        if r["id"] in before and (r.get("locked") or r["status"] == "生产中")
    }
    queues = defaultdict(list)
    for r in ordered(data["orders"]):
        if r.get("machine") in anchors:
            queues[r["machine"]].append(r)
    for mid, queue in queues.items():
        end = next(i for i, r in enumerate(queue, 1) if r["id"] == anchors[mid])
        displaced = [r for r in queue[:end] if r["id"] in returning]
        if not displaced:
            continue
        queue[:end] = [r for r in queue[:end] if r["id"] not in returning] + displaced
        for row in displaced:
            data.setdefault("runAfter", {})[row["id"]] = stamp
        for rank, task in enumerate(queue, 1):
            task["rank"] = rank


def protect_release(data, pub, before, totals):
    """Corrections can reopen a published prefix independently of the draft."""
    if not pub:
        return
    unfinished = []
    for snapshot in pub.rows:
        oid = snapshot["id"]
        live = data["orders"].get(oid)
        if (
            not live
            or live.get("withdrawn", 0) >= pub.version
            or data.get("unloaded", {}).get(oid, 0) >= pub.version
            or live["status"] in {"已归档", "外发", "等模"}
            or totals[oid] >= snapshot["qty"]
        ):
            continue
        unfinished.append((snapshot, live))
    # An operator can already have recorded output on a different draft
    # task. Never expose that draft, or reinsert old work ahead of it.
    visible = {(s["machine"], s["id"]) for s, _ in unfinished}
    protected = {
        r["machine"]
        for r in data["orders"].values()
        if r["status"] == "生产中" and (r["machine"], r["id"]) not in visible
    }
    for snapshot, live in reversed(unfinished):
        oid, mid = snapshot["id"], snapshot["machine"]
        if mid in protected and before[oid] >= snapshot["qty"]:
            # Keep the snapshot immutable. Only a subsequent publication
            # can put this corrected line back in the operator's queue.
            live["withdrawn"] = pub.version
            continue
        if (
            live.get("machine") == mid
            and (
                live.get("locked")
                or live.get("status") == "生产中"
                or oid in data["_localOutput"]
            )
        ) or handover.installed(data, mid).get("line") == oid:
            protected.add(mid)


def save_order(data, f, p, totals):
    vals = normalize(p["values"])
    for k, v in vals.items():
        if k in {"urgent", "needsCore"}:
            require(isinstance(v, bool), "工艺开关无效")
        elif k not in {
            "pieces",
            "sets",
            "qty",
            "target",
            "weight",
            "price",
            "setup",
            "wash",
            "gross",
            "water",
        }:
            require(isinstance(v, str) and len(v) <= 1000, "请核对订单字段")
    for field in ("rating", "mold"):
        if field in vals:
            vals[field] = vals[field].upper()
    keys = EDITABLE | {
        "weight",
        "target",
        "mold",
        "bill",
        "sku",
        "name",
        "tool",
        "rating",
        "arm",
        "fixture",
        "setup",
        "wash",
        "gross",
        "water",
        "kind",
        "screw",
        "needsCore",
        "urgent",
    }
    require(set(vals) <= keys, "存在不能修改的字段")
    if p.get("id"):
        r = select_rows(data, [p["id"]])[0]
        check_edit(r)
        require(
            not (r.get("needsCore") is True and vals.get("needsCore") is False),
            "原单已明确要求抽芯，不能通过订单编辑取消",
        )
        if r.get("loan"):
            require(
                set(vals) <= {"setup", "wash", "rating", "target", "note"},
                "承接任务不能修改原始订单",
            )
        if r.get("machine") or totals[r["id"]] > 0 or r.get("supplementOf"):
            require(
                all(
                    k not in vals or vals[k] == r.get(k)
                    for k in ("bill", "mold", "tool", "sku")
                ),
                "已排机、有产量或补啤的明细不能更换身份",
            )
    else:
        r = {
            "id": uid(),
            "rank": len(data["orders"]) + 1,
            "owner": f,
            "status": "待排",
            "machine": "",
            "source": "手工新增",
        }
    if vals.get("tool") and vals["tool"].upper() == vals.get("mold", r.get("mold")):
        vals["tool"] = vals["tool"].upper()
    if r.get("mold") and vals.get("mold", r["mold"]) != r["mold"]:
        for k in catalog.ORDER_FIELDS | {
            "original",
            "warehouseId",
            "warehouseValues",
            "reference",
            "tool",
            "coreEvidence",
        }:
            r.pop(k, None)
    prior_qty = r.get("qty")
    r.update(vals)
    # Surplus production does not prevent editing an unrelated field.
    validate_order(r, totals[r["id"]], prior_qty)
    tool = r.get("tool") or r["mold"]
    if tool not in data["tools"]:
        require(
            tool == r["mold"]
            and not any(t["mold"] == r["mold"] for t in data["tools"].values()),
            "请先登记实际模具",
        )
        data["tools"][tool] = {"mold": r["mold"]}
    require(data["tools"][tool]["mold"] == r["mold"], "实物模具与模号不符")
    require(
        not data["tools"][tool].get("loan")
        or r.get("loan") == data["tools"][tool].get("loan"),
        "借入模具仅可用于本次承接任务",
    )
    r["tool"] = tool
    if r.get("inventoryReview"):
        r.update(status="待核", machine="")
    elif data["tools"][tool].get("away"):
        r.update(status="等模", machine="")
    data["orders"][r["id"]] = r
    return r["id"]


def supplement(db, f, data, totals, p):
    """Create additional net demand. Never rewrite the original slip or price."""
    base = select_rows(data, [p["id"]])[0]
    require(
        base["owner"] == f
        and not base.get("loan")
        and not base.get("inventoryReview")
        and not base.get("supplementOf")
        and totals[base["id"]] >= base["qty"],
        "请从本厂已完工的原单发起补啤",
    )
    reason = p.get("reason")
    require(reason in ("不良", "少件"), "请选择不良或少件")
    qty = p.get("qty")
    require(type(qty) is int and 0 < qty <= 1_000_000_000, "请填写需要补啤的正整数啤数")
    due = p.get("due") or base.get("due") or ""
    require(isinstance(due, str), "请核对补啤交期")
    # Material and process requirements belong to this product. Delivered
    # pieces, price, opening balance and handovers belong only to the source.
    values = {
        k: base[k]
        for k in (
            "bill",
            "mold",
            "tool",
            "name",
            "sku",
            "material",
            "color",
            "powder",
            "kind",
            "screw",
            "needsCore",
            "warehouse",
        )
        if base.get(k) is not None
    }
    values.update(qty=qty, due=due)
    oid = save_order(data, f, {"values": values}, totals)
    row = data["orders"][oid]
    row.update(
        supplementOf=base["id"],
        supplementReason=reason,
        source="塑胶仓补啤",
        note=" · ".join(filter(None, ("补啤", "塑胶仓" + reason, base.get("note")))),
        special=base.get("special") or "",
    )
    hydrate(db, f, [row])
    return {"ids": [base["id"], oid], "created": oid, "qty": qty, "reason": reason}


def refresh_machine(db, factory, data, p, actor, stamp):
    m = normalize(p["values"])
    keys = [
        "id",
        "workshop",
        "spec",
        "rating",
        "kind",
        "arm",
        "core",
        "screw",
        "fixture",
        "stopped",
        "available",
        "limits",
        "allow",
        "forbid",
        "ban",
        "only",
        "reason",
        "color",
        "powder",
        "tool",
    ]
    require(set(m) <= set(keys) and m.get("id"), "机号或字段无效")
    for k, v in m.items():
        require(
            (isinstance(v, bool) or (k == "core" and v is None))
            if k in {"core", "stopped"}
            else isinstance(v, str) and len(v) <= 6000,
            "机台字段有误",
        )
    if m.get("available"):
        require(not datetime.fromisoformat(m["available"]).tzinfo, "请填写本地可用时间")
    require(not any(c in m["id"] for c in "\n\r\t"), "机号不能含换行或制表符")
    old = data["machines"].get(m["id"], {})
    rating = normalized_size(m.get("rating", old.get("rating")))
    require(rating, "请填写有效机台机安，如 14A")
    m["rating"] = rating
    if any(k in m and m[k] != old.get(k, "") for k in ("tool", "color", "powder")):
        require(
            m["id"] not in data.get("mounted", {})
            and not (old.get("tool") and release(db, factory)),
            "当前实物已登记，请通过换模交接更新",
        )
        if "tool" in m and not m["tool"] and old.get("tool"):
            m.update(color="", powder="")
    if m.get("tool") and m["tool"] != old.get("tool"):
        require(
            m["tool"] in data["tools"] and not data["tools"][m["tool"]].get("away"),
            "请核对本厂实物编号",
        )
        require(
            not handover.occupancy(data, m["tool"], m["id"]), "实物模具已装在其他机台"
        )
        physical = data["tools"][m["tool"]]
        master = db.get(Master, (catalog.SHARED, catalog.code(physical["mold"])))
        require(master, "请先补齐工模资料，再登记初始在机模具")
        installed = {**master.data, "tool": m["tool"], "loan": physical.get("loan")}
        match = fit(data, installed, {**old, **m, "only": ""})
        require(
            match["level"] != "不可接"
            and not match["coreIssue"]
            and not any(reason.endswith("能力待确认") for reason in match["reasons"]),
            "初始实物不适配，请核对机安、抽芯和机械手等限制",
        )

    if any(
        m.get(k, old.get(k)) != old.get(k)
        for k in ("ban", "only", "forbid", "stopped")
        if m.get(k) or old.get(k)
    ):
        require(m.get("reason"), "请登记限制变更原因")
    if "core" in m and (m["core"] != old.get("core") or not old.get("coreConfirmedAt")):
        m["coreConfirmedAt"] = stamp if m["core"] is not None else None
    if "tool" in m and old.get("tool") != m["tool"]:
        handover.end_tool_run(data, old.get("tool"), stamp)
        m["initialToolAt"] = stamp if m["tool"] else ""
    elif old.get("tool") and not old.get("initialToolAt"):
        # Preserve the last known initial installation when editing machine notes.
        m["initialToolAt"] = old.get("changedAt") or stamp
    data["machines"][m["id"]] = {**old, **m, "changedBy": actor, "changedAt": stamp}
    return {"before": old, "after": data["machines"][m["id"]]}


def warehouse_preview(db, f, data, raw):
    preview = preview_warehouse(db, f, data, raw)
    if preview["duplicateBills"]:
        actual, shots, totals, pub = planning_state(db, f, data)
        preview["review"] = warehouse_review.compare(
            actual, f, totals, shots, pub, base_time(data), preview
        )
    return preview


def apply_import(db, f, v, data, state, p, raw, actor, stamp, at):
    actual, shots, totals, pub = state
    if p["type"] == "standard":
        changes = preview_standard(data, raw, f, v)["rows"]
        require(changes, "没有可回导的更改")
        for x in changes:
            save_order(
                data, f, {"id": x["id"], "values": {x["field"]: x["value"]}}, totals
            )
        return {"ids": list({x["id"] for x in changes}), "changes": changes}
    if p["type"] in catalog_excel.HEADS:
        preview = catalog_excel.preview(db, f, data, raw, p["type"])
        require(p.get("digest") == preview["digest"], "文件已变更，请重新预览", 409)
        changes = [
            item for item in preview["rows"] if item["state"] in {"新增", "更新"}
        ]
        require(changes, "没有可写入的资料")
        if p["type"] == "catalog":
            catalog.change(db, [x["values"] for x in changes])
        else:
            for item in changes:
                refresh_machine(db, f, data, {"values": item["values"]}, actor, stamp)
        return {
            "type": p["type"],
            "digest": preview["digest"],
            "changes": changes,
            "summary": preview["summary"],
        }
    require(p["type"] == "warehouse", "请选择正确的工作簿类型")
    preview = preview_warehouse(db, f, data, raw)
    updates = []
    if p.get("reviewToken"):
        require(preview["duplicateBills"], "改单对应的订单已变化，请重新预览", 409)
        review = warehouse_review.compare(actual, f, totals, shots, pub, at, preview)
        require(
            review["token"] and p["reviewToken"] == review["token"],
            "改单内容或影响已变化，请重新预览",
            409,
        )
        updates = warehouse_review.changes(review["items"])
    require(updates or not preview["duplicate"], "该单号已导入，不能重复登记", 409)
    selected = p.get("bills") if len(preview["bills"]) > 1 else preview["bills"]
    if updates and preview["duplicate"]:
        require(not p.get("bills"), "已导入的订单不可再次新增")
        selected = []
    require(
        isinstance(selected, list)
        and (selected or updates)
        and len(set(selected)) == len(selected)
        and set(selected) <= set(preview["bills"]),
        "请选择本次要导入的整张订单",
    )
    require(
        set(selected).isdisjoint(preview["duplicateBills"]),
        "部分单号已导入，请重新选择",
        409,
    )
    ids = []
    chosen = set(selected)
    for update_row in updates:
        values = {item["key"]: item["value"] for item in update_row["fields"]}
        oid = save_order(data, f, {"id": update_row["id"], "values": values}, totals)
        data["orders"][oid].setdefault("warehouseValues", {}).update(values)
    warehouse_review.remember(data, preview, updates)
    for r in preview["rows"]:
        if r["bill"] not in chosen:
            continue
        r.pop("conflicts", None)
        mold = r["mold"] = r["mold"].upper()
        tool = next(
            (
                t
                for t, a in data["tools"].items()
                if a["mold"] == mold and not a.get("loan")
            ),
            mold,
        )
        require(
            tool not in data["tools"]
            or (
                data["tools"][tool]["mold"] == mold
                and not data["tools"][tool].get("loan")
            ),
            "实物编号冲突，请核对资料",
        )
        if tool not in data["tools"]:
            data["tools"][tool] = {"mold": mold}
        if data["tools"][tool].get("loan") or r.get("inventoryReview"):
            recv_status = "待核"
        elif data["tools"][tool].get("away"):
            recv_status = "等模"
        else:
            recv_status = "待排"
        r.update(
            id=uid(),
            owner=f,
            tool=tool,
            status=recv_status,
            machine="",
            rank=len(data["orders"]) + 1,
        )
        validate_order(r, 0)
        data["orders"][r["id"]] = r
        ids.append(r["id"])
    for i, bill in enumerate(preview["bills"]):
        if bill in chosen:
            key = preview["digest"] + (f":{i}" if len(preview["bills"]) > 1 else "")
            data.setdefault("imports", {})[key] = bill
    return {
        "ids": ids + [item["id"] for item in updates],
        "digest": preview["digest"],
        "bills": selected,
        **({"revisions": updates} if updates else {}),
    }


def preview_progress(db, f, p):
    """Calculate the entire queue against the uncommitted ledger, without adding events."""
    v, data = read(db, f)
    require(p["version"] == v, CONFLICT, 409)
    actual, shots, totals, pub = planning_state(db, f, data)
    at = base_time(data)
    before = plan(actual, totals, at)
    peers = {}

    def other(code):
        if code not in peers:
            peers[code] = read(db, code)[1]
        return peers[code]

    stamp = business_now().replace(tzinfo=None).isoformat(timespec="microseconds")
    _, details = post_shots(
        db, data, f, p, "", stamp, shots, totals, other, pub, preview=True
    )
    after = plan(handover.with_run_colors(data, f, pub, shots, totals), totals, at)
    changed = set(details["ids"]) | {
        oid for oid in before.keys() | after.keys() if before.get(oid) != after.get(oid)
    }
    return {
        oid: {
            **amount(data["orders"][oid], totals[oid]),
            "status": production_status(data["orders"][oid], totals[oid]),
            "slot": after.get(oid),
            # Compare on the exact same planning clock. Requests from older
            # clients retain their original per-line response shape.
            **(
                {"beforeSlot": before.get(oid)} if p.get("withBaseline") is True else {}
            ),
        }
        for oid in changed
    }


def _active_loan(row, orders):
    origin = orders.get(row["sourceId"])
    return bool(
        origin
        and origin.get("shipment") == row["loan"]
        and origin.get("status") == "外发"
    )


def review_shift_sheet(db, f, data, shots, raw, actor_id):
    # Check the exact sending line without enrolling a skipped loan's factory
    # as a participant in the receiving plant's write transaction.
    owners = {}

    def active(row):
        owner = row["owner"]
        if owner not in owners:
            draft = db.get(Draft, owner)
            owners[owner] = draft.data["orders"] if draft else {}
        return _active_loan(row, owners[owner])

    return shift_sheet.review(f, data, shots, raw, actor_id, active)


def post_shots(
    db, data, f, p, actor, stamp, shots, totals, other, pub, *, preview=False
):
    entries = p["entries"]
    require(0 < len(entries) <= 3000, "请填写产量")
    before = {r["id"] for r in scheduled(data["orders"], totals)}
    affected = set()
    balances = {}
    originals = Counter()
    for event in shots:
        if event.factory == f:
            originals[(event.line, event.day, event.shift)] += event.qty
    logs = []
    batch = uid()
    published = {r["id"] for r in pub.rows} if pub else set()
    prior_totals = totals.copy()
    for index, e in enumerate(entries):
        r = select_rows(data, [e["id"]])[0]
        require(
            not r.get("inventoryReview")
            and r["status"] not in ("外发", "等模", "已归档", "待核")
            and r.get("machine"),
            "请在生产厂已排机的订单上登记",
        )
        if r.get("loan"):
            require(
                _active_loan(r, other(r["owner"])["orders"]),
                "原厂已归档或交接已终止，请先恢复原订单",
            )
        rid = r["id"]
        mode = e.get("mode", "add")
        require(mode in ("add", "total"), "请选择实报或追加")
        n = int(e["qty"])
        require(
            (mode != "total" or n >= 0)
            and str(n) == str(e["qty"])
            and abs(n) <= 1000000000
            and (mode == "total" or n > 0 or txt(e.get("note"))),
            "更正扣减须填原因，产量应为整数",
        )
        day = date.fromisoformat(e["day"]).isoformat()
        shift = e["shift"]
        require(shift in {"白班", "夜班"}, "请填写白班或夜班")
        require(
            day + ("T08:00" if shift == "白班" else "T20:00") <= stamp,
            "该生产班次尚未开始",
        )
        key = (rid, day, shift)
        existing = originals.get(key, 0) + balances.get(key, 0)
        note = txt(e.get("note"))
        if mode == "total":
            actual = n
            n = actual - existing
            note = f"班产核对 {existing} → {actual}" + (" · " + note if note else "")
        require(existing + n >= 0, "不能扣减超过本厂本班已录的啤数")
        balances[key] = balances.get(key, 0) + n
        x = Shot(
            id=f"{batch}-{index:04d}",
            factory=f,
            line=rid,
            day=day,
            shift=shift,
            qty=n,
            actor=actor,
            stamp=stamp,
            note=note,
        )
        # A partially finished line can be reassigned. Freeze the reporting
        # station for this release, including in the uncommitted preview.
        if n and rid in published:
            data.setdefault("runStations", {})[x.id] = [r["machine"], r["tool"]]
        shots.append(x)
        if not preview:
            db.add(x)
        logs.append(
            {
                "id": rid,
                "day": day,
                "shift": shift,
                "before": totals[rid],
                "added": n,
                "mode": mode,
                "entered": int(e["qty"]),
                "after": totals[rid] + n,
            }
        )
        totals[rid] += n
        affected.add(r["owner"])
    # One determination per batch, after totals, additions and reversals.
    returning = {
        oid
        for oid in {log["id"] for log in logs}
        if totals[oid] < data["orders"][oid]["qty"] <= prior_totals[oid]
    }
    if returning:
        # The successor may receive its very first output in the same batch
        # as the correction. Evaluate that head before re-inserting prior work.
        retained = totals.copy()
        for oid in returning:
            retained[oid] = prior_totals[oid]
        data["_localOutput"] = handover.local_output(data, f, shots)
        refresh_running(data, retained)
        protect_queue(data, totals, before, stamp)
    project_running(data, f, shots, totals, pub)
    protect_release(data, pub, prior_totals, totals)
    return affected, {"ids": [x["id"] for x in logs], "entries": logs}


def ship(db, f, p, data, totals, actor, stamp, other):
    """Only explicit shipments bridge tenant drafts. No receiver access to source pricing."""
    origin_tool = p["tool"]
    rows = select_rows(data, p["ids"])
    to = p["target"]
    require(to != f and to in set(PLANTS) | {"hunan"}, "请选择有效承接厂")
    tool = data["tools"].get(origin_tool)
    require(not handover.occupancy(data, origin_tool), "请先确认机台已下模")
    require(
        tool and not tool.get("away") and not tool.get("loan"), "模具已外发或非自有"
    )
    items = []
    for r in rows:
        require(
            r["tool"] == origin_tool
            and not r.get("inventoryReview")
            and r["qty"] > totals[r["id"]]
            and r["status"] not in {"已归档", "外发", "等模"},
            "只可选择此模具的未完单",
        )
        listed = [it for it in p["items"] if it["line"] == r["id"]]
        require(listed, "请为每条订单指定收货明细")
        for item in listed:
            require(
                item["unit"] in ("件", "套") and txt(item["name"]), "收货单位或名称无效"
            )
            items.append(
                {
                    "line": r["id"],
                    "name": txt(item["name"]),
                    "unit": item["unit"],
                    "qty": number(item["qty"], True, True),
                    "received": 0,
                }
            )
    linked = [
        r
        for r in data["orders"].values()
        if r["tool"] == origin_tool
        and r["status"] not in {"已归档", "外发"}
        and totals[r["id"]] < r["qty"]
    ]
    require(
        all(not r.get("locked") and r["status"] != "生产中" for r in linked),
        "请先停机、解锁并完成报数",
    )
    for r in linked:
        if r.get("inventoryReview"):
            r.update(status="待核", machine="")
            continue
        r.update(
            status="外发" if r in rows else "等模", machine="", previous=r["status"]
        )
    ref = uid()
    tool.update(away=to, shipment=ref)
    info = {
        "tool": origin_tool,
        "mold": tool["mold"],
        "due": day_text(p.get("due")),
        "state": "外厂" if to == "hunan" else "在途",
        "items": items,
        "sent": stamp,
        "receipts": [],
        "actor": actor,
        "lines": [
            {
                "id": r["id"],
                "bill": r["bill"],
                "name": r.get("name", ""),
                "left": r["qty"] - totals[r["id"]],
            }
            for r in rows
        ],
    }
    for r in rows:
        r["shipment"] = ref
        r.setdefault("shipments", []).append(ref)
    db.add(Shipment(id=ref, origin=f, target=to, data=info))
    if to in PLANTS:
        other(to)
    return {"ids": p["ids"], "ref": ref, "tool": origin_tool, "target": to}


def transfer(db, f, p, kind, data, actor, stamp, other, totals):
    s = db.get(Shipment, p["ref"])
    require(s and f in {s.origin, s.target}, "找不到本厂外发单", 404)
    t = deepcopy(s.data)
    ids = [r["id"] for r in t["lines"]]
    root = other(s.origin)
    dest = other(s.target) if s.target in PLANTS else None
    if kind == "accept":
        require(f == s.target and t["state"] == "在途", "不在待接收状态")
        local = txt(p.get("localTool")) or s.origin + "/" + t["tool"]
        require(
            (not txt(p.get("localTool")) or catalog.valid_key(local))
            and catalog.code(local) not in {catalog.code(key) for key in data["tools"]},
            "本厂已有同名模具，请指定接收编号",
        )
        data["tools"][local] = {"mold": t["mold"], "loan": s.id}
        t["loanIds"] = []
        for r in select_rows(root, ids):
            loan = {
                k: r.get(k)
                for k in [
                    "id",
                    "bill",
                    "name",
                    "mold",
                    "sku",
                    "sets",
                    "pieces",
                    "qty",
                    "target",
                    "color",
                    "powder",
                    "material",
                    "rating",
                    "arm",
                    "fixture",
                    "kind",
                    "screw",
                    "needsCore",
                    "special",
                    "weight",
                    "due",
                    "urgent",
                    "owner",
                    "note",
                ]
            }
            loan.update(
                status="待排",
                rank=len(data["orders"]) + 1,
                machine="",
                tool=local,
                loan=s.id,
                loanCore=r.get("coreRequirement", UNKNOWN),
                source="承接 " + PLANTS[s.origin],
            )
            new_id = uid()
            t["loanIds"].append(new_id)
            r.setdefault("linked", []).append(new_id)
            loan.update(
                id=new_id,
                sourceId=r["id"],
                opening=r["qty"]
                - next(a["left"] for a in t["lines"] if a["id"] == r["id"]),
                accepted=stamp,
            )
            data["orders"][new_id] = loan
        t.update(state="已接模", local=local, accepted=stamp)
    elif kind == "receive":
        require(
            f == s.origin and t["state"] in {"外厂", "已接模", "归还中", "已还模"},
            "尚未接模",
        )
        idx = p["index"]
        require(isinstance(idx, int) and 0 <= idx < len(t["items"]), "收货明细错误")
        item = t["items"][idx]
        qty = number(p["qty"], True, True)
        require(qty + item["received"] <= item["qty"], "收货超过约定数量")
        item["received"] += qty
        t["receipts"].append({"index": idx, "qty": qty, "actor": actor, "stamp": stamp})
    elif kind == "return":
        require(f == s.target and t["state"] == "已接模", "不能发起还模")
        require(not handover.occupancy(data, t["local"]), "请先确认机台已下模")
        for r in select_rows(data, t["loanIds"]):
            require(
                totals[r["id"]] >= r["qty"]
                or (not r.get("locked") and r["status"] != "生产中"),
                "请先结清在制任务",
            )
            r.update(status="已归档", machine="", locked=False)
        data["tools"][t["local"]]["away"] = s.origin
        t.update(state="归还中", returned=stamp)
    else:
        require(
            f == s.origin and t["state"] in {"在途", "归还中", "外厂"},
            "请等待承接厂发起还模",
        )
        cancelled = t["state"] == "在途"
        tool = root["tools"][t["tool"]]
        require(tool.get("shipment") == s.id, "模具流转记录已变化")
        tool.pop("away")
        tool.pop("shipment")
        # Corrections on other finished lines may have arrived while in transit.
        handover.end_tool_run(root, t["tool"], stamp)
        if dest and t.get("local"):
            dest["tools"].pop(t["local"], None)
        for r in root["orders"].values():
            if r["tool"] != t["tool"] or r["status"] == "已归档":
                continue
            if r["status"] == "等模" or (
                r["id"] in ids and (cancelled or (dest and totals[r["id"]] < r["qty"]))
            ):
                r.update(
                    status="待核"
                    if r.get("inventoryReview")
                    else r.get("previous")
                    if r.get("previous") in HOLD - {"等模", "外发"}
                    else "待排",
                    machine="",
                )
                if cancelled and r.get("shipment") == s.id:
                    r.pop("shipment", None)
        t.update(state="已撤回" if cancelled else "已还模", arrived=stamp)
    s.data = t
    return {"ids": ids, "ref": s.id, "state": t["state"]}


def result_ids(kind, details):
    if kind == "supplement":
        return [details["created"]]
    return details.get("ids", []) if kind == "import" else []


def _pace_change(db, factory, actor_id, p, state, slots, at):
    """Plan again on the server. The client can only select the offer it saw."""
    require(p.get("actor") == actor_id, "当前账号已变化，请刷新核对。", 409)
    require("catalogVersion" in p, "请刷新后核对工模资料。", 409)
    require("moves" not in p and "ids" not in p, "建议仅可调整一条明细")
    view, shots, totals, pub = state
    oid = p["id"]
    visible, held, _ = release_view(db, factory, view, pub, totals)
    _, held_stations = _release_holds(view, pub, slots, held)
    undo = p["kind"] == "pace-undo"
    report = pace.outlook(
        db,
        factory,
        view,
        shots,
        totals,
        pub,
        visible,
        slots,
        last_shift(view["_asOf"]),
        at=None if undo else at,
        held=held_stations,
    )
    require(
        p["through"] == report["through"] and oid in slots and oid not in totals,
        "班次、排期或产量已更新，请刷新后核对。",
        409,
    )
    if undo:
        details = _move_receipt(
            db, factory, p["version"], actor_id, p["catalogVersion"], report["through"]
        )
        require(
            details and "paceRestore" in details and details["ids"] == [oid],
            "这条建议已不能撤销，请刷新核对。",
            409,
        )
        restore = details["paceRestore"]
        target = details["before"][oid][0]
        anchor = restore["before"]
    else:
        option = report["lines"].get(oid, {}).get("suggestion")
        require(
            option and option == p.get("suggestion"),
            "原建议已变化或无法按期，请刷新后核对。",
            409,
        )
        target = option["machine"]
        anchor = option["before"]
        restore = None
    return {"ids": [oid], "machine": target, "before": anchor}, restore, report


def _joint_context(db, factory, actor_id, p, state, slots):
    require(p.get("actor") == actor_id, "当前账号已变化，请刷新核对。", 409)
    require("catalogVersion" in p, "请刷新后核对工模资料。", 409)
    require(
        not {"moves", "ids", "machine", "before", "id"} & p.keys(), "请使用联合试排结果"
    )
    view, shots, totals, pub = state
    visible, held, _ = release_view(db, factory, view, pub, totals)
    _, protected = _release_holds(view, pub, slots, held)
    shift = last_shift(view["_asOf"])
    report = pace.outlook(db, factory, view, shots, totals, pub, visible, slots, shift)
    require(report["through"] == p.get("through"), "已交班，请刷新后重新试排。", 409)
    closed = (shift["day"], shift["shift"] == "夜班")
    # No estimate may consume capacity on a machine with unclosed output,
    # including a confirmed zero. This also applies before the first release.
    protected.update(
        view["orders"][s.line].get("machine")
        for s in shots
        if s.factory == factory
        and s.line in view["orders"]
        and s.shift in {"白班", "夜班"}
        and (s.day, s.shift == "夜班") > closed
    )
    return report, protected


def tool_preview(db, factory, actor_id, p, state=None):
    require(p.get("actor") == actor_id, "账号已变化，请刷新核对。", 409)
    require(p.get("catalogVersion") == catalog.revision(db), CONFLICT, 409)
    if state is None:
        version, data = read(db, factory)
        require(version == p["version"], CONFLICT, 409)
        state = planning_state(db, factory, data)
    view, _, totals, pub = state
    at = base_time(view)
    slots = plan(view, totals, at)
    _, held, _ = release_view(db, factory, view, pub, totals)
    _, stations = _release_holds(view, pub, slots, held)
    return tool_order.preview(state, factory, p["tool"], at, slots, stations)


def joint_preview(db, factory, actor_id, p):
    version, data = read(db, factory)
    require(version == p["version"], CONFLICT, 409)
    state = planning_state(db, factory, data)
    view, _, totals, _ = state
    at = base_time(view)
    slots = plan(view, totals, at)
    report, held = _joint_context(db, factory, actor_id, p, state, slots)
    result = joint.FactoryTrial(view, factory, totals, slots, report, at, held).preview(
        p.get("selection")
    )
    require(
        last_shift(view["_asOf"]) == last_shift(current()),
        "已交班，请刷新后重新试排。",
        409,
    )
    return result


def _joint_change(db, factory, actor_id, p, state, slots, at):
    report, held = _joint_context(db, factory, actor_id, p, state, slots)
    view, _, totals, _ = state
    if p["kind"] == "joint-undo":
        prior = _move_receipt(
            db, factory, p["version"], actor_id, p["catalogVersion"], report["through"]
        )
        restore = (prior or {}).get("jointRestore")
        require(
            restore
            and not {"offer", "selection"} & p.keys()
            and p.get("receipt") == prior["ids"]
            and all(i in slots and i not in totals for i in prior["ids"]),
            "该组调机已不能撤销，请刷新核对。",
            409,
        )
        return restore["reverse"], restore, report, None
    preview = joint.FactoryTrial(
        view, factory, totals, slots, report, at, held
    ).preview(p.get("selection"))
    require(
        preview["offer"] and preview["offer"] == p.get("offer"),
        "联合试排结果已变化，未调整草稿。请核对最新方案。",
        409,
    )
    moves = [
        joint.Step(s["id"], s["machine"], s["before"]).move() for s in preview["offer"]
    ]
    return moves, None, report, preview


def execute(db, f, user, p, raw=b"", *, _retry_pace=True):
    """Validate, change and record once. A stale peer aborts the entire transaction."""
    key = p["key"]
    pace_action = p["kind"] in {"pace-adopt", "pace-undo"}
    joint_action = p["kind"] in {"joint-adopt", "joint-undo"}
    protected_move = pace_action or joint_action
    kind = "move" if protected_move else p["kind"]
    resetting = kind in {schedule_reset.CLEAR, schedule_reset.RESTORE}
    require(isinstance(key, str) and 8 <= len(key) <= 80, "缺少请求编号")
    digest = sha256(
        user.id.encode() + json.dumps(p, sort_keys=True).encode() + raw
    ).hexdigest()
    prior = db.scalar(select(Change).where(Change.factory == f, Change.key == key))
    if prior:
        require(prior.digest == digest, "请求编号已用于其他操作", 409)
        return {
            "version": prior.version,
            "replayed": True,
            "ids": result_ids(kind, prior.details),
        }
    shared = catalog.coordinator(db)
    states = {f: read(db, f)}

    def other(code):
        if code not in states:
            states[code] = read(db, code)
        return states[code][1]

    v, data = states[f]
    if kind != "handover":
        require(v == p["version"], CONFLICT, 409)
        if resetting:
            require(
                type(p["version"]) is int
                and type(p.get("catalogVersion")) is int
                and p["catalogVersion"] == shared[1]["epoch"],
                "请刷新后重新核对排期和工模资料",
                409,
            )
        if kind in {
            "master",
            "import",
            "move",
            "publish",
            "order",
            "supplement",
            "status",
            "progress",
        }:
            require(
                p.get("catalogVersion", 0) == shared[1]["epoch"],
                "共享工模资料已更新，请刷新核对",
                409,
            )
    actor = user.display_name or user.username
    stamp = business_now().replace(tzinfo=None).isoformat(timespec="microseconds")
    state = planning_state(db, f, data)
    actual, shots, totals, prior_release = state
    started_at = actual["_asOf"]
    details = {}
    at = base_time(data)
    baseline = plan(actual, totals, at) if kind == "move" else None
    prior_queue = (
        {r["id"] for r in scheduled(data["orders"], totals)}
        if kind in {"order", "import", "status", "restore"}
        else None
    )
    if resetting:
        replacement, details = schedule_reset.apply(
            db, f, user, p, state, receipts(db, f), stamp, journal
        )
        states[f] = v, replacement
        # The clear is journaled below, so the previous release is still visible
        # to queries while computing the new reservations in this transaction.
        prior_release = None
    elif kind == "import":
        details = apply_import(db, f, v, data, state, p, raw, actor, stamp, at)
    elif kind == "machine":
        details = refresh_machine(db, f, data, p, actor, stamp)
    elif kind == "tool-priority":
        offer = tool_preview(db, f, user.id, p, state)
        require(offer.get("token") and offer["token"] == p.get("token"),
                "用模顺序或预计时间已变化，请重新比选。", 409)
        rules = data.setdefault("toolPriority", {})
        if offer["priority"]:
            rules[offer["tool"]] = offer["priority"]
        else:
            rules.pop(offer["tool"], None)
        details = {"tool": offer["tool"], "ids": [offer["first"], offer["second"]],
                   "priority": offer["priority"]}
    elif kind == "master":
        if p.get("create"):
            require(
                not db.get(Master, (catalog.SHARED, catalog.code(p["mold"]))),
                "此工模已建档，请从工模库选中后修改",
                409,
            )
        details = catalog.edit(db, p["mold"], p["values"])
        details["ids"] = [
            r["id"]
            for r in data["orders"].values()
            if catalog.code(r["mold"]) == details["mold"]
        ]
    elif kind == "handover":
        if p.get("operation") == "down" and p["machine"] in actual.get("mounted", {}):
            data.setdefault("mounted", {})[p["machine"]] = actual["mounted"][
                p["machine"]
            ]
        details = handover.confirm(data, board(db, f, True), p, actor, stamp)
    elif kind == "resolve":
        alert = data.get("floorIssues", {}).pop(p["ref"], None)
        require(alert, "异常已被处理", 409)
        reply = p.get("reply", "")
        require(
            isinstance(reply, str) and len(reply.strip()) <= 200,
            "处理说明请控制在 200 字内",
        )
        details = {"ref": p["ref"], "alert": alert, "reply": reply.strip()}
    elif kind == "tool":
        tool, mold = catalog.code(p["tool"]), catalog.code(p["mold"])
        require(
            catalog.valid_key(tool)
            and catalog.valid_key(mold)
            and tool not in {catalog.code(k) for k in data["tools"]},
            "实物编号重复或缺失",
        )
        require(
            db.get(Master, (catalog.SHARED, mold)), "请先补齐工模资料，再登记独立实物"
        )
        data["tools"][tool] = {"mold": mold}
        details = {"tool": tool, "mold": mold}
    elif kind == "calendar":
        data.update(
            daysOff=[date.fromisoformat(d).isoformat() for d in p["daysOff"]],
            anchor=datetime.fromisoformat(p["anchor"]).isoformat()
            if p.get("anchor")
            else "",
        )
        require(
            not data["anchor"] or not datetime.fromisoformat(data["anchor"]).tzinfo,
            "请输入北京时间",
        )
        if p.get("rating"):
            rating = normalized_size(p["rating"])
            require(rating, "机安格式无效")
            minutes = [number(p.get(k), True) for k in ("setup", "wash")]
            if rating == "10A":
                # Older clients send both fields even when changing only the date.
                require(minutes == RATES["10A"], "10A 使用四厂统一时长，不能按厂修改")
            else:
                data["rates"][rating] = minutes
        details = {"anchor": data["anchor"], "daysOff": data["daysOff"]}
    elif kind == "order":
        old = deepcopy(data["orders"].get(p.get("id")))
        oid = save_order(data, f, p, totals)
        hydrate(db, f, [data["orders"][oid]])
        details = {"ids": [oid], "old": old}
    elif kind == "supplement":
        details = supplement(db, f, data, totals, p)
    elif kind == "progress":
        sheet = None
        if p.get("type") == "shift":
            require(raw and p.get("confirm") is True, "请重新选择班产表")
            sheet = review_shift_sheet(db, f, actual, shots, raw, user.id)
            require(
                sheet["digest"] == p.get("digest"),
                "班产表核对结果已变化，请重新核对",
                409,
            )
            require(sheet["entries"], "没有需要登记的班产")
            p = {**p, "entries": sheet["entries"]}
        peers, details = post_shots(
            db, data, f, p, actor, stamp, shots, totals, other, prior_release
        )
        if data.get("scheduleBackups"):
            # Preserve where another batch actually ran, even if later reassigned.
            produced = (data["orders"][log["id"]] for log in details["entries"] if log["added"] > 0)
            details["production"] = sorted({(r["machine"], r["tool"]) for r in produced})
        if sheet:
            details["sheet"] = {
                "sha256": sha256(raw).hexdigest(),
                "day": sheet["day"],
                "crew": sheet["crew"],
                "skipped": len(sheet["issues"]),
            }
        for code in peers:
            other(code)
    elif kind == "move":
        if joint_action:
            moves, restore, pace_report, joint_previewed = _joint_change(
                db, f, user.id, p, state, baseline, at
            )
        elif pace_action:
            step, restore, pace_report = _pace_change(
                db, f, user.id, p, state, baseline, at
            )
            moves = [step]
        else:
            moves = p["moves"]
        if protected_move:
            prior_view = pace_moves.snapshot(actual)
        require(0 < len(moves) <= 3000, "没有要应用的排机方案")
        before = {}
        for a in moves:
            for row in select_rows(data, a["ids"]):
                require(row["qty"] > totals[row["id"]], "已完工")
                before[row["id"]] = [row.get("machine"), row.get("rank")]
            move(
                data,
                a["ids"],
                a["machine"],
                a.get("before"),
                totals=totals,
                stamp=stamp,
            )
        details = {"ids": list(before), "before": before, "moves": moves}
        if joint_action:
            if restore:
                joint.restore_positions(data, restore)
                details["joint"] = "undo"
            else:
                details["joint"] = "adopt"
                details["jointRestore"] = joint.remember(
                    prior_view, p, joint_previewed, user.id
                )
        elif pace_action:
            if restore:
                pace_moves.restore_positions(data, p["id"], restore)
                details["pace"] = "undo"
            else:
                details["pace"] = "adopt"
                details["paceRestore"] = pace_moves.remember(
                    prior_view, data, p, user.id
                )
    elif kind == "publish":
        # Finished lines may be absent from the next release. Their last
        # confirmed color is the starting point of the new run.
        if actual.get("mounted"):
            data["mounted"] = actual["mounted"]
        slots = plan(data, totals, base_time(data))
        chosen = set(p.get("ids") or slots.keys())
        require(chosen and chosen <= slots.keys(), "请选择有有效排机的任务")
        old = prior_release
        included = []
        for m in data["machines"]:
            gap = False
            for r in ordered(data["orders"]):
                if r.get("machine") != m or r["id"] not in slots:
                    continue
                if r["id"] not in chosen:
                    gap = True
                    continue
                require(not gap, m + " 请从首个有效任务开始连续选择")
                slot = slots[r["id"]]
                require(
                    not slot["blocked"] and slot["level"] == "可接",
                    m
                    + " · "
                    + r["mold"]
                    + "："
                    + "、".join(slot["reasons"] + slot["issues"]),
                )
                included.append(public_row(r, slot))
        removed = [r["id"] for r in old.rows if r["id"] not in chosen] if old else []
        require(
            not removed or p.get("replaceRelease") == old.version,
            "本次发布会撤下原有任务，请核对撤下清单后确认",
            409,
        )
        data["unloaded"] = {}
        data.pop("runStations", None)
        db.add(
            Release(factory=f, version=v + 1, actor=actor, stamp=stamp, rows=included)
        )
        details = {"ids": list(chosen), "previous": old.version if old else 0}
    elif kind == "ship":
        details = ship(db, f, p, data, totals, actor, stamp, other)
    elif kind in {"accept", "receive", "return", "arrive"}:
        details = transfer(db, f, p, kind, data, actor, stamp, other, totals)
    elif kind in {"archive", "restore", "status", "lock"}:
        changes = {}
        selected = select_rows(data, p["ids"])
        transferring = kind == "archive" and "tool" in p
        if transferring:
            tool = data["tools"].get(p["tool"])
            reserved = {
                r["id"]
                for r in data["orders"].values()
                if r["tool"] == p["tool"]
                and r.get("machine")
                and not r.get("detached")
                and r["status"] != "已归档"
            }
            require(
                tool
                and not tool.get("away")
                and not tool.get("loan")
                and reserved == set(p["ids"])
                and all(r["owner"] == f and not r.get("shipment") for r in selected),
                "请核对此实物在本厂的全部占用和外发记录",
            )
        for row in selected:
            oid = row["id"]
            changes[oid] = [row["status"], row.get("locked", False)]
            if kind == "archive":
                require(
                    row["status"] != "已归档" and not row.get("loan"),
                    "已归档或非本厂订单",
                )
                require(not handover.occupancy(data, row["tool"]), "请先确认机台已下模")
                external = False
                for ref in row.get("shipments", []):
                    s = db.get(Shipment, ref)
                    if s.data["state"] == "已撤回":
                        continue
                    external = external or (
                        s.target == "hunan" and row.get("shipment") == ref
                    )
                    require(
                        all(
                            x["qty"] == x["received"]
                            for x in s.data["items"]
                            if x["line"] == oid
                        ),
                        "胶件未收齐",
                    )
                require(external or totals[oid] >= row["qty"], "尚未完工")
                if transferring:
                    # Keep the station solely for corrections. Restoring the
                    # ledger must not reclaim a tool now used by another plant.
                    row["detached"] = stamp
                row.update(archivedFrom=row["status"], status="已归档", locked=False)
            elif kind == "restore":
                require(
                    row["status"] == "已归档" and not row.get("loan"), "非本厂归档单"
                )
                row["status"] = row.pop("archivedFrom", "待排")
                data.setdefault("runAfter", {})[oid] = stamp
                if row["status"] == "生产中":
                    row["status"] = "已排"
            else:
                require(
                    row["status"] not in {"外发", "等模", "已归档"}, "不能修改该状态"
                )
                if kind == "lock":
                    require(row.get("machine"), "请先排机")
                    row["locked"] = not row.get("locked")
                else:
                    status = p["status"]
                    require(status != "生产中", "生产中由系统根据已确认产量自动判断")
                    require(
                        not row.get("locked") and status in INTERRUPTIONS | {"恢复"},
                        "请解锁或核对状态",
                    )
                    if row.get("inventoryReview"):
                        require(
                            status == "恢复" and p.get("confirmDemand") is True,
                            "请先确认库存标注的明细需要生产",
                        )
                        row.pop("inventoryReview", None)
                        if data["tools"][row["tool"]].get("away"):
                            row.update(status="等模", machine="", previous="待排")
                            continue
                    if status == "恢复":
                        require(
                            row["status"] in HOLD, "仅暂停或待处理的订单需要恢复排期"
                        )
                        if row["status"] != "待核":
                            data.setdefault("runAfter", {})[oid] = stamp
                        row["status"] = "已排" if row.get("machine") else "待排"
                    else:
                        row["status"] = status
        details = {"ids": p["ids"], "old": changes, "status": p.get("status")}
        if transferring:
            details["tool"] = p["tool"]
    else:
        raise HTTPException(422, "未知操作")
    if prior_queue is not None:
        protect_queue(data, totals, prior_queue, stamp)
    if kind in {
        "machine",
        "move",
        "order",
        "import",
        "status",
        "handover",
        "restore",
        "archive",
    }:
        project_running(data, f, shots, totals, prior_release)
    if kind in {"calendar", "machine", "move", "order", "import", "status"}:
        final_view = (
            handover.with_run_colors(data, f, prior_release, shots, totals)
            if kind == "move"
            else data
        )
        candidate = plan(
            final_view, totals, base_time(data) if kind == "calendar" else at
        )
        if joint_action:
            pace_moves.verify_group(
                set(details["ids"]),
                pace_report,
                prior_view,
                final_view,
                totals,
                at,
                bool(restore),
            )
        elif pace_action:
            pace_moves.verify(
                p["id"], pace_report, prior_view, final_view, totals, at, bool(restore)
            )
        if baseline is not None:
            require(
                respects_locks(data["orders"], baseline, candidate),
                "该调整将占用锁定或在制任务的时间",
            )
    for version, state in states.values():
        if resetting:
            # Stored snapshots contain no projection-only fields. Keep their historical values.
            continue
        if state.get("toolPriority") and state is data:
            heads = engine.shared_heads(scheduled(data["orders"], totals))
            state["toolPriority"] = engine.active_priorities(data, heads, totals, base_time(data))
        state.pop("_asOf", None)
        state.pop("_localOutput", None)
        state.pop("_previousRuns", None)
        state.pop("_startAt", None)
        for record in [*state["orders"].values(), *state["tools"].values()]:
            record.pop("missingMaster", None)
            record.pop("inUseElsewhere", None)
            record.pop("coreRequirement", None)
            record.pop("coreEvidence", None)
        for r in state["orders"].values():
            if r.get("status") in {"已归档", "外发", "等模"}:
                r["withdrawn"] = version + 1
    try:
        uses = {}
        for code, (_, state) in states.items():
            pub = prior_release if code == f else release(db, code)
            snapshots = (
                included if code == f and kind == "publish" else pub.rows if pub else []
            )
            pub_version = (
                v + 1 if code == f and kind == "publish" else pub.version if pub else 0
            )
            uses[code] = catalog.reserved(state, snapshots, pub_version)
        catalog.coordinate(
            db,
            shared,
            uses,
            kind == "master" or (kind == "import" and p["type"] == "catalog"),
        )
        for code, (version, state) in sorted(states.items()):
            if version:
                result = db.execute(
                    update(Draft)
                    .where(Draft.factory == code, Draft.version == version)
                    .values(version=version + 1, data=state)
                    .execution_options(synchronize_session=False)
                )
                require(result.rowcount == 1, CONFLICT, 409)
            else:
                db.add(Draft(factory=code, version=1, data=state))
            db.add(
                Change(
                    id=uid(),
                    factory=code,
                    version=version + 1,
                    key=key if code == f else uid(),
                    digest=digest,
                    kind=kind,
                    actor=actor,
                    stamp=stamp,
                    details=details
                    if code == f
                    else {"ref": details.get("ref"), "peer": f},
                )
            )
        if kind == "tool-priority":
            require(
                started_at.replace(second=0, microsecond=0) == current().replace(second=0, microsecond=0),
                "排期基准已变化，请重新比选。",
                409,
            )
        if protected_move:
            # A lock wait can take the last minute of a feasible schedule.
            # Roll back the whole attempt and re-check the same request once.
            start, finish = prior_view["_asOf"], current()
            require(
                last_shift(start) == last_shift(finish),
                "已交班，请刷新后核对最新进度。",
                409,
            )
            if start.replace(second=0, microsecond=0) != finish.replace(
                second=0, microsecond=0
            ):
                require(_retry_pace, "排期基准已变化，请刷新核对。", 409)
                db.rollback()
                return execute(db, f, user, p, raw, _retry_pace=False)
        db.commit()
        db.expire_all()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, CONFLICT)
    return {
        "version": v + 1,
        "replayed": False,
        "ids": result_ids(kind, details),
    }
