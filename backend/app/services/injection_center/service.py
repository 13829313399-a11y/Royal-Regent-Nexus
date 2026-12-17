"""All mutations bump every participating draft within a single transaction."""

import json
from collections import Counter
from copy import deepcopy
from datetime import date, datetime
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.time import business_now
from app.models.injection_center import Change, Draft, Master, Release, Shipment, Shot

from .core_pull import OPTIONS, UNKNOWN, apply_requirement
from .engine import (
    HOLD,
    PLANTS,
    amount,
    blank,
    current,
    fit,
    move,
    ordered,
    plan,
    require,
    respects_locks,
)
from .excel import EDITABLE, day_text, number, preview_standard, preview_warehouse, txt

CONFLICT = "其他窗口已更新排期，输入已保留。请刷新核对后再提交。"


def uid():
    return uuid4().hex


def hydrate(db, factory, rows: list[dict]):
    """Read only the relevant factory's masters. Keep the live requirement out of the draft."""
    groups = {}
    for row in rows:
        groups.setdefault(row["mold"].strip().upper(), []).append(row)
    codes = list(groups)
    for start in range(0, len(codes), 500):
        chunk = codes[start : start + 500]
        catalog = {
            m.mold: m.data
            for m in db.scalars(
                select(Master).where(Master.factory == factory, Master.mold.in_(chunk))
            )
        }
        for code in chunk:
            for row in groups[code]:
                apply_requirement(row, catalog.get(code, {}))


def read(db, f):
    d = db.get(Draft, f)
    if not d:
        return 0, blank()
    data = deepcopy(d.data)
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


def release(db, f):
    return db.scalar(
        select(Release)
        .where(Release.factory == f)
        .order_by(Release.version.desc())
        .limit(1)
    )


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
    ]
    return {
        **{k: row.get(k) for k in keep},
        **{k: slot.get(k) for k in ("start", "end", "prepare", "change", "setup")},
    }


def board(db, f, floor=False):
    v, data = read(db, f)
    shots, totals = journal(db, data)
    pub = release(db, f)
    if floor:
        visible = []
        held = set()
        released = deepcopy(pub.rows) if pub else []
        for row in released:
            live = data["orders"].get(row["id"])
            if (
                live
                and live.get("mold") == row["mold"]
                and live.get("needsCore") is True
            ):
                row["needsCore"] = True
            if live and live.get("loan") and live["loan"] == row.get("loan"):
                row["loanCore"] = live.get("loanCore")
        hydrate(db, f, released)
        for row in released:
            live = data["orders"].get(row["id"])
            if (
                not live
                or live.get("withdrawn", 0) >= pub.version
                or live.get("status") in {"外发", "等模", "已归档"}
            ):
                continue
            machine = data["machines"][row["machine"]]
            # Apply current safety constraints without exposing new draft scheduling.
            match = fit(data, row, machine)
            if (
                row["machine"] in held
                or match["coreIssue"]
                or match["level"] == "不可接"
            ):
                held.add(row["machine"])
                continue
            row.pop("coreEvidence", None)
            row.pop("loanCore", None)
            visible.append(
                {
                    **row,
                    "done": totals[row["id"]],
                    "left": row["qty"] - totals[row["id"]],
                }
            )
        visible_ids = {x["id"] for x in visible}
        return {
            "rows": visible,
            "held": sorted(held),
            "version": pub.version if pub else 0,
            "stamp": pub.stamp if pub else "",
            "updated": max(
                [x.stamp for x in shots if x.line in visible_ids]
                + [pub.stamp if pub else ""]
            ),
        }
    at = base_time(data)
    slots = plan(data, totals, at)
    rows = [
        {**r, **amount(r, totals[r["id"]]), "slot": slots.get(r["id"])}
        for r in ordered(data["orders"])
    ]
    return {
        "version": v,
        "at": at.isoformat(),
        "rows": rows,
        "source": data["source"],
        "anchor": data["anchor"],
        "daysOff": data["daysOff"],
        "releases": pub.version if pub else 0,
        "issues": data["issues"],
        "rates": data["rates"],
        "machines": list(data["machines"].values()),
        "tools": data["tools"],
        "shipments": receipts(db, f),
        "shots": [
            {
                "id": x.id,
                "line": x.line,
                "qty": x.qty,
                "shift": x.shift,
                "day": x.day,
                "note": x.note,
                "actor": x.actor,
                "stamp": x.stamp,
                "factory": x.factory,
            }
            for x in shots
        ],
    }


def check_edit(r):
    require(
        not r.get("locked") and r["status"] not in {"外发", "已归档", "等模", "生产中"},
        "订单已锁定、在制、已归档或外发",
    )


def validate_order(r, done):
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
        r.get("qty") and (r["qty"] >= done or r.get("status") == "已归档"),
        "需求不能低于已啤数量",
    )
    require(r.get("mold") and r.get("bill"), "请填写模号和单号")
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
        if totals[r["id"]] > 0:
            require(
                all(
                    k not in vals or vals[k] == r.get(k)
                    for k in ("bill", "mold", "tool", "sku")
                ),
                "有产量的订单不能更换身份",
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
    r.update(vals)
    validate_order(r, totals[r["id"]])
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
    if data["tools"][tool].get("away"):
        r.update(status="等模", machine="")
    data["orders"][r["id"]] = r
    return r["id"]


def refresh_machine(data, p, actor, stamp):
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
    old = data["machines"].get(m["id"], {})
    if any(
        m.get(k, old.get(k)) != old.get(k)
        for k in ("ban", "only", "forbid", "stopped")
        if m.get(k) or old.get(k)
    ):
        require(m.get("reason"), "请登记限制变更原因")
    if "core" in m and (m["core"] != old.get("core") or not old.get("coreConfirmedAt")):
        m["coreConfirmedAt"] = stamp if m["core"] is not None else None
    data["machines"][m["id"]] = {**old, **m, "changedBy": actor, "changedAt": stamp}
    return {"before": old, "after": data["machines"][m["id"]]}


def apply_import(db, f, v, data, totals, p, raw):
    if p["type"] == "standard":
        changes = preview_standard(data, raw, f, v)["rows"]
        require(changes, "没有可回导的更改")
        for x in changes:
            save_order(
                data, f, {"id": x["id"], "values": {x["field"]: x["value"]}}, totals
            )
        return {"ids": list({x["id"] for x in changes}), "changes": changes}
    preview = preview_warehouse(db, f, data, raw)
    require(not preview["duplicate"], "该单号已导入，不能重复登记", 409)
    ids = []
    for r in preview["rows"]:
        for k, options in r.pop("conflicts").items():
            choice = p.get("choices", {}).get(str(r["row"]) + "." + k)
            require(
                isinstance(choice, int) and -1 <= choice < len(options),
                "请先核对全部资料差异",
            )
            if choice >= 0:
                r[k] = options[choice]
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
        if data["tools"][tool].get("loan"):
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
    data.setdefault("imports", {})[preview["digest"]] = preview["rows"][0]["bill"]
    return {"ids": ids, "digest": preview["digest"]}


def preview_progress(db, f, p):
    """Calculate the entire queue against the uncommitted ledger, without adding events."""
    v, data = read(db, f)
    require(p["version"] == v, CONFLICT, 409)
    _, totals = journal(db, data)
    at = base_time(data)
    before = plan(data, totals, at)
    peers = {}

    def other(code):
        if code not in peers:
            peers[code] = read(db, code)[1]
        return peers[code]

    _, details = post_shots(
        db, data, f, p, "", current().isoformat(), totals, other, preview=True
    )
    after = plan(data, totals, at)
    changed = set(details["ids"]) | {
        oid for oid in before.keys() | after.keys() if before.get(oid) != after.get(oid)
    }
    return {
        oid: {**amount(data["orders"][oid], totals[oid]), "slot": after.get(oid)}
        for oid in changed
    }


def post_shots(db, data, f, p, actor, stamp, totals, other, *, preview=False):
    entries = p["entries"]
    require(0 < len(entries) <= 3000, "请填写产量")
    affected = set()
    balances = {}
    logs = []
    batch = uid()
    for index, e in enumerate(entries):
        r = select_rows(data, [e["id"]])[0]
        require(
            r["status"] not in ("外发", "等模", "已归档", "待核") and r.get("machine"),
            "请在生产厂已排机的订单上登记",
        )
        if r.get("loan"):
            origin = other(r["owner"])["orders"][r["sourceId"]]
            require(
                origin.get("shipment") == r["loan"] and origin["status"] == "外发",
                "原厂已归档或交接已终止，请先恢复原订单",
            )
        rid = r["id"]
        n = int(e["qty"])
        require(
            n != 0
            and str(n) == str(e["qty"])
            and abs(n) <= 1000000000
            and (n > 0 or txt(e.get("note"))),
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
        if n < 0:
            existing = sum(
                db.scalars(
                    select(Shot.qty).where(
                        Shot.line == rid,
                        Shot.factory == f,
                        Shot.day == day,
                        Shot.shift == shift,
                    )
                )
            )
            require(
                existing + balances.get(key, 0) + n >= 0,
                "不能扣减超过本厂本班已录的啤数",
            )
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
            note=txt(e.get("note")),
        )
        if not preview:
            db.add(x)
        logs.append(
            {
                "id": rid,
                "day": day,
                "shift": shift,
                "before": totals[rid],
                "added": n,
                "after": totals[rid] + n,
            }
        )
        totals[rid] += n
        affected.add(r["owner"])
    return affected, {"ids": [x["id"] for x in logs], "entries": logs}


def ship(db, f, p, data, totals, actor, stamp, other):
    """Only explicit shipments bridge tenant drafts. No receiver access to source pricing."""
    origin_tool = p["tool"]
    rows = select_rows(data, p["ids"])
    to = p["target"]
    require(to != f and to in set(PLANTS) | {"hunan"}, "请选择有效承接厂")
    tool = data["tools"].get(origin_tool)
    require(
        tool and not tool.get("away") and not tool.get("loan"), "模具已外发或非自有"
    )
    items = []
    for r in rows:
        require(
            r["tool"] == origin_tool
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
        require(local not in data["tools"], "本厂已有同名模具，请指定接收编号")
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
        if dest and t.get("local"):
            dest["tools"].pop(t["local"], None)
        for r in root["orders"].values():
            if r["tool"] != t["tool"] or r["status"] == "已归档":
                continue
            if r["status"] == "等模" or (
                r["id"] in ids and (cancelled or (dest and totals[r["id"]] < r["qty"]))
            ):
                r.update(
                    status=r.get("previous")
                    if r.get("previous") in HOLD - {"等模", "外发"}
                    else "待排",
                    machine="",
                )
                if cancelled and r.get("shipment") == s.id:
                    r.pop("shipment", None)
        t.update(state="已撤回" if cancelled else "已还模", arrived=stamp)
    s.data = t
    return {"ids": ids, "ref": s.id, "state": t["state"]}


def execute(db, f, user, p, raw=b""):
    """Validate, change and record once. A stale peer aborts the entire transaction."""
    key = p["key"]
    kind = p["kind"]
    require(isinstance(key, str) and 8 <= len(key) <= 80, "缺少请求编号")
    digest = sha256(
        user.id.encode() + json.dumps(p, sort_keys=True).encode() + raw
    ).hexdigest()
    prior = db.scalar(select(Change).where(Change.factory == f, Change.key == key))
    if prior:
        require(prior.digest == digest, "请求编号已用于其他操作", 409)
        return {"version": prior.version, "replayed": True}
    states = {f: read(db, f)}

    def other(code):
        if code not in states:
            states[code] = read(db, code)
        return states[code][1]

    v, data = states[f]
    require(v == p["version"], CONFLICT, 409)
    actor = user.display_name or user.username
    stamp = business_now().replace(tzinfo=None).isoformat(timespec="microseconds")
    _, totals = journal(db, data)
    details = {}
    at = base_time(data)
    baseline = plan(data, totals, at) if kind == "move" else None
    if kind == "import":
        details = apply_import(db, f, v, data, totals, p, raw)
    elif kind == "machine":
        details = refresh_machine(data, p, actor, stamp)
    elif kind == "master":
        code = txt(p["mold"]).upper()
        require(0 < len(code) <= 180, "请输入模号")
        obj = db.get(Master, (f, code))
        old = deepcopy(obj.data) if obj else {}
        fields = deepcopy(old.get("fields", {}))
        updated = {**old, "fields": fields, "source": actor + " · " + stamp}
        for k, x in p["values"].items():
            if k == "coreRequirement":
                require(x in OPTIONS, "请选择需要抽芯、无需抽芯或尚未确认")
                fields[k] = [x]
                source_label = "人工设为待核" if x == UNKNOWN else "人工确认"
                updated["coreSource"] = " · ".join((source_label, actor, stamp[:10]))
                continue
            require(
                k
                in {
                    "arm",
                    "rating",
                    "fixture",
                    "material",
                    "limits",
                    "price",
                    "weight",
                    "target",
                    "name",
                },
                "资料列无效",
            )
            if x not in (None, ""):
                fields[k] = [
                    number(x, k == "target", k == "target")
                    if k in {"price", "weight", "target"}
                    else txt(x)
                ]
        db.merge(Master(factory=f, mold=code, data=updated))
        affected = []
        for row in data["orders"].values():
            if row["mold"].strip().upper() != code:
                continue
            previous = row.get("coreRequirement")
            apply_requirement(row, updated)
            if row["coreRequirement"] != previous:
                affected.append(row["id"])
        if affected:
            # Only accepted, explicitly selected loan lines follow an owner correction.
            for shipment in db.scalars(select(Shipment).where(Shipment.origin == f)):
                transfer_data = shipment.data
                if (
                    transfer_data["state"] != "已接模"
                    or transfer_data["mold"].strip().upper() != code
                ):
                    continue
                for loan_id, sent in zip(
                    transfer_data["loanIds"], transfer_data["lines"], strict=True
                ):
                    if sent["id"] in affected:
                        loan = other(shipment.target)["orders"][loan_id]
                        require(loan.get("loan") == shipment.id, "接模记录已变更", 409)
                        loan["loanCore"] = data["orders"][sent["id"]]["coreRequirement"]
        details = {
            "mold": code,
            "old": old or None,
            "ids": affected,
            "values": p["values"],
        }
    elif kind == "tool":
        tool, mold = txt(p["tool"]), txt(p["mold"]).upper()
        require(tool and mold and tool not in data["tools"], "实物编号重复或缺失")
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
            data["rates"][p["rating"]] = [number(p[k], True) for k in ("setup", "wash")]
        details = {"anchor": data["anchor"], "daysOff": data["daysOff"]}
    elif kind == "order":
        old = deepcopy(data["orders"].get(p.get("id")))
        oid = save_order(data, f, p, totals)
        details = {"ids": [oid], "old": old}
    elif kind == "progress":
        peers, details = post_shots(db, data, f, p, actor, stamp, totals, other)
        for code in peers:
            other(code)
    elif kind == "move":
        require(0 < len(p["moves"]) <= 80, "没有要应用的排机方案")
        before = {}
        for a in p["moves"]:
            for row in select_rows(data, a["ids"]):
                require(row["qty"] > totals[row["id"]], "已完工")
                before[row["id"]] = [row.get("machine"), row.get("rank")]
            move(data, a["ids"], a["machine"], a.get("before"))
        details = {"ids": list(before), "before": before, "moves": p["moves"]}
    elif kind == "publish":
        slots = plan(data, totals, base_time(data))
        chosen = set(p.get("ids") or slots.keys())
        require(chosen and chosen <= slots.keys(), "请选择有有效排机的任务")
        old = release(db, f)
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
        for row in select_rows(data, p["ids"]):
            oid = row["id"]
            changes[oid] = [row["status"], row.get("locked", False)]
            if kind == "archive":
                require(
                    row["status"] != "已归档" and not row.get("loan"),
                    "已归档或非本厂订单",
                )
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
                row.update(archivedFrom=row["status"], status="已归档", locked=False)
            elif kind == "restore":
                require(
                    row["status"] == "已归档" and not row.get("loan"), "非本厂归档单"
                )
                row["status"] = row.pop("archivedFrom", "待排")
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
                    require(
                        not row.get("locked")
                        and status
                        in {"暂停", "改模", "待料", "待通知", "生产中", "恢复"},
                        "请解锁或核对状态",
                    )
                    if status == "生产中":
                        slot = plan(data, totals, base_time(data)).get(oid)
                        require(
                            slot
                            and slot["level"] == "可接"
                            and not slot["blocked"]
                            and not any(
                                a.get("status") == "生产中"
                                and totals[a["id"]] < a["qty"]
                                and (
                                    a["tool"] == row["tool"]
                                    or a["machine"] == row["machine"]
                                )
                                for a in data["orders"].values()
                            ),
                            "请先核准机台并结束前一任务",
                        )
                        require(
                            not any(
                                a.get("machine") == row["machine"]
                                and a["rank"] < row["rank"]
                                and a["id"] in plan(data, totals, base_time(data))
                                for a in data["orders"].values()
                            ),
                            "请先移至队首",
                        )
                    row["status"] = (
                        status
                        if status != "恢复"
                        else "已排"
                        if row.get("machine")
                        else "待排"
                    )
        details = {"ids": p["ids"], "old": changes, "status": p.get("status")}
    else:
        raise HTTPException(422, "未知操作")
    if kind in {"calendar", "machine", "move", "order", "import", "status"}:
        candidate = plan(data, totals, base_time(data) if kind == "calendar" else at)
        if baseline is not None:
            require(
                respects_locks(data["orders"], baseline, candidate),
                "该调整将占用锁定或在制任务的时间",
            )
    for version, state in states.values():
        for record in [*state["orders"].values(), *state["tools"].values()]:
            record.pop("coreRequirement", None)
            record.pop("coreEvidence", None)
        for r in state["orders"].values():
            if r.get("status") in {"已归档", "外发", "等模"}:
                r["withdrawn"] = version + 1
    try:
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
        db.commit()
        db.expire_all()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, CONFLICT)
    return {"version": v + 1, "replayed": False}
