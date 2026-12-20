"""Complete shared standards. Plant master rows remain private, read-only references."""

import re
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
from math import isfinite

from fastapi import HTTPException
from sqlalchemy import select, update

from app.models.injection_center import Draft, Master, Release

from .core_pull import (
    NOT_REQUIRED,
    REQUIRED,
    UNKNOWN,
    apply_requirement,
    marked_rating,
    master_view,
    normalized_size,
)
from .engine import PLANTS, require


def valid_key(value):
    return bool(value and len(value) <= 180 and not any(c in value for c in "\n\r\t"))


# Reserved keys cannot be addressed via a factory route. No schema/data migration.
SHARED = "@injection-standard"
FIELDS = {
    "mold": "工模编号",
    "name": "工模名称",
    "rating": "机安",
    "coreRequirement": "抽芯要求",
    "arm": "机械手要求",
    "target": "标准日产量(啤)",
    "weight": "整啤净重(g)",
    "gross": "整啤毛重(g)",
    "pieceWeight": "单件净重(g)",
    "pieceGross": "单件毛重(g)",
    "water": "水口比例",
    "fixture": "夹具要求",
    "limits": "工艺要求及备注",
}
REQUIRED_FIELDS = (
    "mold",
    "name",
    "rating",
    "coreRequirement",
    "arm",
    "target",
    "weight",
)
NUMBERS = {"weight", "gross", "pieceWeight", "pieceGross", "water", "target"}
ORDER_FIELDS = set(FIELDS) - {"mold"}
CORE = {
    "是": REQUIRED,
    "需要": REQUIRED,
    REQUIRED: REQUIRED,
    "否": NOT_REQUIRED,
    "无需": NOT_REQUIRED,
    NOT_REQUIRED: NOT_REQUIRED,
}
ARMS = {
    "0": "无需",
    "无": "无需",
    "无需": "无需",
    "单": "单臂",
    "双": "双臂",
    "单臂": "单臂",
    "双臂": "双臂",
}


def clean(value):
    return "" if value is None else str(value).strip()


def code(value):
    return clean(value).upper()


def numeric(value):
    """Accept Excel thousands groups without silently turning 1,5 into 15."""
    text = clean(value)
    if "," in text:
        require(
            re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text), "千位分隔符有误"
        )
    try:
        return float(text.replace(",", ""))
    except (TypeError, ValueError):
        require(False, "应填数字")


def field(k, value):
    if value is None or not clean(value):
        require(k not in REQUIRED_FIELDS, "待填写")
        return None if k in NUMBERS else ""
    require(not isinstance(value, (bool, list, dict)), "格式有误")
    x = clean(value)
    if k in NUMBERS:
        percent = k == "water" and x.endswith("%")
        n = numeric(x[:-1] if percent else x)
        require(isfinite(n), "应填有限数值")
        if k == "water":
            n = n / 100 if percent else n
            require(0 <= n <= 1, "请用百分比或 0 至 1 小数")
        else:
            require(0 < n <= 1_000_000_000, "应大于零")
        if k == "target":
            require(n.is_integer(), "日产量须为整数")
            return int(n)
        return n
    require(
        isinstance(value, (str, int, float))
        and len(x) <= (180 if k == "mold" else 1000),
        "内容过长或格式有误",
    )
    if k == "rating":
        require(normalized_size(x), "请填有效机安，如 14A")
        return normalized_size(x)
    if k == "coreRequirement":
        require(x in CORE, "请选择需要抽芯或无需抽芯")
        return CORE[x]
    if k == "arm":
        require(x in ARMS, "请选择无需、单臂或双臂")
        return ARMS[x]
    if k == "mold":
        require(valid_key(code(x)), "模号格式有误")
        return code(x)
    return x


def validate(values):
    record, errors = {}, {}
    for k in FIELDS:
        try:
            record[k] = field(k, values.get(k))
        except HTTPException as exc:
            errors[k] = exc.detail
    if (
        marked_rating(values.get("rating"))
        and record.get("coreRequirement") != REQUIRED
    ):
        errors["coreRequirement"] = "机安含抽芯标注，请核对要求"
    for net, gross in (("weight", "gross"), ("pieceWeight", "pieceGross")):
        if record.get(gross) and record.get(net) and record[gross] < record[net]:
            errors[gross] = "毛重不能小于净重"
    return record, errors


def lookup(db, factory, molds):
    result = {}
    keys = sorted(set(molds))
    for i in range(0, len(keys), 500):
        for obj in db.scalars(
            select(Master).where(
                Master.factory == factory, Master.mold.in_(keys[i : i + 500])
            )
        ):
            result[obj.mold] = obj.data
    return result


def library(db, q=""):
    stmt = select(Master).where(Master.factory == SHARED).order_by(Master.mold)
    if q:
        term = code(q)
        return [
            m.data
            for m in db.scalars(stmt)
            if term in m.mold or term in m.data["name"].upper()
        ]
    return [m.data for m in db.scalars(stmt)]


def change(db, rows):
    # A batch may contain thousands of records. Match each primary key once.
    by_code = {r["mold"]: r for r in rows}
    keys = list(by_code)
    for i in range(0, len(keys), 500):
        for existing in db.scalars(
            select(Master).where(
                Master.factory == SHARED, Master.mold.in_(keys[i : i + 500])
            )
        ):
            existing.data = by_code.pop(existing.mold)
    db.add_all(Master(factory=SHARED, mold=k, data=v) for k, v in by_code.items())


def edit(db, mold, values):
    require(
        isinstance(values, dict) and set(values) <= ORDER_FIELDS,
        "工模参数不能包含订单、用料或价格",
    )
    mold = field("mold", mold)
    obj = db.get(Master, (SHARED, mold))
    previous = obj.data if obj else {}
    row, errors = validate({**previous, **values, "mold": mold})
    require(not errors, "，".join(FIELDS[k] + v for k, v in errors.items()))
    change(db, [row])
    return {"mold": mold, "old": previous, "values": row}


def apply(row, standard, local=None):
    original = row.get("original") or {}
    reference = row.get("reference") or original.get("reference") or {}
    if any(
        marked_rating(value)
        for value in (row.get("rating"), original.get("rating"), reference.get("机型"))
    ):
        row["needsCore"] = True
    if standard:
        if row.get("id") or row.get("bill"):
            for k in ORDER_FIELDS - {"coreRequirement"}:
                row[k] = standard.get(k)
        apply_requirement(
            row,
            {
                "fields": {"coreRequirement": [standard["coreRequirement"]]},
                "coreSource": "四厂通用",
            },
        )
        row["missingMaster"] = False
    else:
        apply_requirement(row, local or {})
        row["missingMaster"] = True


def hydrate(db, factory, rows):
    active = [r for r in rows if r.get("status") != "已归档"]
    codes = {code(r["mold"]) for r in active}
    shared = lookup(db, SHARED, codes)
    local = lookup(db, factory, codes - shared.keys())
    for r in active:
        key = code(r["mold"])
        apply(r, shared.get(key), local.get(key))


def pending(db, factory, data, ids=None):
    """Pre-fill only unambiguous reference values. Never mix tenant data."""
    groups = defaultdict(list)
    for r in data["orders"].values():
        if (
            r.get("missingMaster")
            and r.get("status") != "已归档"
            and (ids is None or r["id"] in ids)
        ):
            groups[code(r["mold"])].append(r)
    legacy = lookup(db, factory, groups)
    items = []
    for mold, rows in sorted(groups.items()):
        old = master_view(legacy.get(mold, {}))
        values = {"mold": mold}
        hints = {}
        for k in FIELDS:
            if k == "mold":
                continue
            options = old.get("fields", {}).get(k, [])
            if k == "coreRequirement":
                options = [old[k]] if old[k] != UNKNOWN else []
            refs = [r.get("original", {}).get(k, r.get(k)) for r in rows]
            if k == "rating" and not any(clean(x) for x in refs):
                refs = [
                    r.get("reference", {}).get("机型")
                    for r in rows
                    if r.get("reference", {}).get("机型") != "#N/A"
                ]
            selected = {
                x
                for x in refs
                if clean(x)
                and x != UNKNOWN
                and not (k in NUMBERS - {"water"} and not x)
            }
            if not selected:
                selected = {x for x in options if clean(x)}
            if k in NUMBERS - {"water"}:
                selected.discard(0)
            if len(selected) == 1:
                values[k] = next(iter(selected))
            elif len(selected) > 1:
                hints[k] = "参考值不同，请核对"
        if marked_rating(values.get("rating")):
            values["coreRequirement"] = REQUIRED
        record, errors = validate(values)
        for k in ("arm", "rating", "fixture"):
            if errors.get(k) and values.get(k):
                hints[k] = "原注 " + str(values[k])[:120]
        items.append(
            {
                "values": {**values, **record},
                "affected": len(rows),
                "errors": errors,
                "hints": hints,
                "ids": [r["id"] for r in rows],
            }
        )
    return items


def coordinator(db):
    """Only hashes are used outside this projection, including on the first legacy read."""
    obj = db.get(Draft, SHARED)
    state = deepcopy(obj.data) if obj else {"epoch": 0, "uses": {}}
    missing = PLANTS.keys() - state["uses"].keys()
    if missing:
        # A draft predating the index can already have a reservation. Do not
        # hydrate, return or change a peer's records to reconstruct that index.
        for factory, draft in db.execute(
            select(Draft.factory, Draft.data).where(Draft.factory.in_(missing))
        ):
            pub = db.scalar(
                select(Release)
                .where(Release.factory == factory)
                .order_by(Release.version.desc())
                .limit(1)
            )
            state["uses"][factory] = reserved(
                draft, pub.rows if pub else [], pub.version if pub else 0
            )
    return (obj.version if obj else 0, state)


def revision(db):
    # Query the scalar so an already-loaded ORM object cannot mask a concurrent commit.
    return (
        db.scalar(
            select(Draft.data["epoch"].as_integer()).where(Draft.factory == SHARED)
        )
        or 0
    )


def serial(tool):
    return sha256(code(tool).encode()).hexdigest()


def mark_unavailable(data, factory, shared):
    others = {x for f, codes in shared["uses"].items() if f != factory for x in codes}
    for key, t in data["tools"].items():
        if serial(key) in others:
            t["inUseElsewhere"] = True
        else:
            t.pop("inUseElsewhere", None)


def reserved(data, published, version):
    used = {
        r["tool"]
        for r in data["orders"].values()
        if r.get("machine")
        and not r.get("detached")
        and r["status"] not in {"已归档", "等模", "外发"}
    }
    used.update(
        t
        for t, info in data["tools"].items()
        if info.get("away") and not info.get("loan")
    )
    used.update(s["tool"] for s in data.get("mounted", {}).values() if s.get("tool"))
    used.update(
        m["tool"]
        for m in data["machines"].values()
        if m.get("tool") and m["id"] not in data.get("mounted", {})
    )
    for r in published:
        live = data["orders"].get(r["id"], {})
        if (
            version
            and max(live.get("withdrawn", 0), data.get("unloaded", {}).get(r["id"], 0))
            >= version
        ):
            continue
        if (
            live.get("status") not in {"已归档", "外发", "等模"}
            and r["tool"] in data["tools"]
        ):
            used.add(r["tool"])
    return sorted({serial(t) for t in used})


def coordinate(db, snapshot, uses, catalog_changed):
    """CAS in the same transaction as the plant draft. Only hashed tool IDs cross this boundary."""
    version, data = snapshot
    prior = data["uses"]
    changed = catalog_changed or any(prior.get(f) != codes for f, codes in uses.items())
    if catalog_changed:
        data["epoch"] += 1
    current = {**prior, **uses}
    for f, codes in uses.items():
        require(f in PLANTS, "厂区无效")
        # Legacy overlaps stay blocked by fit. Let users report or release an
        # existing reservation while forbidding any additional competing claim.
        added = set(codes).difference(prior.get(f, []))
        require(
            all(
                added.isdisjoint(other)
                for plant, other in current.items()
                if plant != f
            ),
            "实物模具已在其他厂区占用，请先办理交接或登记独立实物",
            409,
        )
    data["uses"] = current
    if version:
        # Keep the version check and row lock for unchanged occupancy, without
        # invalidating another plant's unrelated shift submission.
        values = (
            {"version": version + 1, "data": data} if changed else {"version": version}
        )
        result = db.execute(
            update(Draft)
            .where(Draft.factory == SHARED, Draft.version == version)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        require(result.rowcount == 1, "工模资料或实物占用刚刚更新，请刷新核对", 409)
    else:
        db.add(Draft(factory=SHARED, version=1, data=data))
