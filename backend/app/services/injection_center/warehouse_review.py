"""Compare a warehouse reissue with this plant's orders, without guessing row order."""

from collections import defaultdict
from hashlib import sha256
from json import dumps

from .catalog import code
from .engine import differences, fit, plan, respects_locks
from .excel import EDITABLE, LABELS, txt

# The shared mold library owns weights, capacities and the production name.
FIELDS = (
    "qty",
    "pieces",
    "sets",
    "due",
    "material",
    "color",
    "powder",
    "ordered",
    "warehouse",
    "note",
    "special",
    "inventoryReview",
    "company",
    "name",
    "model",
)
CAPTIONS = {
    **LABELS,
    "special": "特别注明",
    "inventoryReview": "库存标注",
    "company": "公司名称",
    "name": "原单名称",
    "model": "仓库机型",
}


def _value(r, field):
    if field == "model":
        return (r.get("reference") or {}).get("机型", "")
    if field == "inventoryReview":
        return "库存" if r.get(field) else "未标"
    value = r.get(field)
    return value if value is not None else ""


def _identity(r):
    return code(r["mold"]), txt(r.get("sku"))


def _key(r):
    if r.get("warehouseId"):
        return ("明细", r["warehouseId"])
    return ("工模货号", *_identity(r))


def _fingerprint(bill, rows):
    # Workbook metadata, styles and row order are not business revisions.
    lines = sorted(
        dumps(
            [
                row.get("warehouseId") or "",
                *_identity(row),
                *(_value(row, k) for k in FIELDS),
            ]
        )
        for row in rows
    )
    return sha256(dumps([code(bill), lines]).encode()).hexdigest()


def remember(data, preview, updates):
    if not updates:
        return
    changed = {change["bill"] for change in updates}
    incoming = _group(
        (r["original"] for r in preview["rows"] if r["bill"] in changed),
        lambda r: r["bill"],
    )
    for bill, rows in incoming.items():
        key = preview["digest"] + ":revision:" + _fingerprint(bill, rows)
        data.setdefault("imports", {})[key] = bill


def _spec(r):
    return tuple(_value(r, k) for k in ("material", "color", "powder"))


def _group(rows, key):
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    return groups


def _pairs(old, new):
    """Only a one-to-one identity can be written. Repeated variants aid visual review."""
    left, right = _group(old, _key), _group(new, _key)
    for key in dict.fromkeys([*right, *left]):
        a, b = left[key], right[key]
        if len(a) <= 1 and len(b) <= 1:
            yield a, b, False
            continue
        variants, incoming = _group(a, _spec), _group(b, _spec)
        for variant in dict.fromkeys([*incoming, *variants]):
            yield variants[variant], incoming[variant], True


def _summary(r, totals=None):
    if totals is None:
        return {
            k: r.get(k)
            for k in (
                "row",
                "warehouseId",
                "mold",
                "sku",
                "name",
                "qty",
                "due",
                "material",
                "color",
                "powder",
                "pieces",
                "sets",
                "note",
            )
        }
    done = totals.get(r["id"], 0)
    return {
        **_summary(r),
        "id": r["id"],
        "machine": r.get("machine") or "",
        "done": done,
        "left": r["qty"] - done,
    }


def _fields(order, incoming):
    diffs = []
    source = order.get("original") or order
    previous = {**source, **order.get("warehouseValues", {})}
    for k in FIELDS:
        # Catalog fields must be compared against the warehouse source, not a newer master.
        old = _value(order if k in EDITABLE else source, k)
        value = _value(incoming, k)
        if old != value:
            diffs.append(
                {
                    "key": k,
                    "label": CAPTIONS[k],
                    "old": old,
                    "value": value,
                    "prior": _value(previous, k),
                }
            )
    return diffs


def _reason(data, order, incoming, fields, published, totals, repeat, seen, reported):
    oid = order["id"]
    done = totals.get(oid, 0)
    if _identity(order) != _identity(incoming):
        return "工模或货号改变，请核对明细身份"
    if not incoming.get("warehouseId") and not txt(incoming.get("sku")):
        return "缺少货号和仓库明细编号，无法确认对应行"
    if incoming["qty"] is None:
        return "需啤数留空，保留原需求"
    if not incoming["qty"]:
        return "零需求不自动撤单"
    if incoming["qty"] < done:
        return "新需求低于已啤数，保留实报"
    if repeat:
        return "同模同货号有多行，未按颜色猜配"
    if not order.get("original") or not order.get("source", "").startswith("仓库"):
        return "缺少原仓库明细，仅供对照"
    original = order["original"]
    if code(original.get("bill")) != code(order["bill"]) or _identity(
        original
    ) != _identity(order):
        return "系统已改过单号、工模或货号，请核对原单"
    if order.get("inventoryReview"):
        return "原单标为库存，请先核对生产需求"
    if order.get("locked"):
        return "任务已锁定"
    if order.get("detached"):
        return "任务已下模，等待重新排机"
    if order.get("status") not in {"待排", "已排"}:
        return "任务状态为" + order.get("status", "待核")
    if order.get("shipments") or order.get("linked"):
        return "已有外发记录"
    if done or oid in reported:
        return "已有产量记录"
    if oid in published:
        return "已有现场安排，需先核对"
    if seen:
        return "这版订单已处理过，避免回退"
    if any(d["key"] not in EDITABLE for d in fields):
        return "原单标注或工艺资料变化"
    if any(d["prior"] != d["old"] for d in fields):
        return "系统已另行修改，保留现值"
    if any(d["value"] == "" for d in fields):
        return "新版有字段留空，需确认是否清除"
    if any(len(str(d["value"])) > 1000 for d in fields):
        return "字段过长，需核对"
    if mid := order.get("machine"):
        proposed = {**order, **{d["key"]: d["value"] for d in fields}}
        match = fit(data, proposed, data["machines"][mid])
        if match["level"] != "可接":
            return "现机台请核对 · " + "、".join(match["reasons"])
    return ""


def _compare_bill(data, old, rows, published, totals, seen, reported):
    items = []
    unchanged = 0
    for a, b, repeat in _pairs(old, rows):
        fields = []
        reason = ""
        if len(a) == len(b) == 1:
            current, incoming = a[0], b[0]
            fields = _fields(current, incoming)
            if not fields and _identity(current) == _identity(incoming):
                unchanged += 1
                continue
            reason = _reason(
                data,
                current,
                incoming,
                fields,
                published,
                totals,
                repeat,
                seen,
                reported,
            )
        elif not b:
            reason = "新版未列这行，保留原单"
        elif not a:
            reason = "原单无对应行，不自动新增"
        else:
            # Equal multisets need no manual check, even when their order changes.
            def signature(r, existing):
                source = (r.get("original") or r) if existing else r
                return dumps(
                    [_value(r if k in EDITABLE else source, k) for k in FIELDS],
                    ensure_ascii=False,
                )

            if sorted(signature(r, True) for r in a) == sorted(
                signature(r, False) for r in b
            ):
                unchanged += len(a)
                continue
            reason = "同模同货号且配方重复，无法唯一配对"
        items.append(
            {
                "bill": rows[0]["bill"],
                "old": [_summary(r, totals) for r in a],
                "new": [_summary(r) for r in b],
                "fields": fields,
                "reason": reason,
            }
        )
    if any(item["reason"] for item in items):
        for item in items:
            item["reason"] = item["reason"] or "同单有待核行，整单保留"
    return items, unchanged


def changes(items):
    return [
        {
            "id": item["old"][0]["id"],
            "bill": item["bill"],
            "row": item["new"][0]["row"],
            "fields": item["fields"],
        }
        for item in items
        if not item["reason"]
    ]


def _impact(data, totals, at, items):
    updates = changes(items)
    if not updates:
        return []
    orders = data["orders"].copy()
    for change in updates:
        oid = change["id"]
        orders[oid] = {
            **orders[oid],
            **{d["key"]: d["value"] for d in change["fields"]},
        }
    before = plan(data, totals, at)
    after = plan({**data, "orders": orders}, totals, at)
    if not respects_locks(orders, before, after) or any(
        after[i]["blocked"] and not before[i]["blocked"] for i in before
    ):
        for item in items:
            item["reason"] = item["reason"] or "影响锁定、在制任务或导致时间待核"
        return []
    effects = []
    for change in differences(before, after):
        row = orders[change["id"]]
        effects.append(
            {
                **{k: row.get(k) for k in ("id", "bill", "machine", "mold", "name")},
                **{
                    k: {
                        field: change[k].get(field)
                        for field in ("end", "late", "setup")
                    }
                    for k in ("old", "new")
                },
            }
        )
    return sorted(
        effects, key=lambda e: (e["old"]["late"] or 0) - (e["new"]["late"] or 0)
    )


def compare(data, factory, totals, shots, pub, at, preview):
    """Rebuild on submission; neither IDs nor field changes come from the browser."""
    existing = _group(
        (
            r
            for r in data["orders"].values()
            if not r.get("loan")
            and not r.get("supplementOf")
            and r.get("owner", factory) == factory
        ),
        lambda r: code(r["bill"]),
    )
    incoming = _group((r["original"] for r in preview["rows"]), lambda r: r["bill"])
    published = {r["id"] for r in pub.rows} if pub else set()
    reported = {s.line for s in shots}
    handled = {
        code(bill)
        for ref, bill in data.get("imports", {}).items()
        if ref.split(":", 1)[0] == preview["digest"]
    }
    items = []
    unchanged = 0
    versions = {
        key.partition(":revision:")[2]
        for key in data.get("imports", {})
        if ":revision:" in key
    }
    for bill in preview["duplicateBills"]:
        original = [r["original"] for r in existing[code(bill)] if r.get("original")]
        fingerprint = _fingerprint(bill, incoming[bill])
        seen = (
            code(bill) in handled
            or fingerprint in versions
            or fingerprint == _fingerprint(bill, original)
        )
        batch, count = _compare_bill(
            data,
            existing[code(bill)],
            incoming[bill],
            published,
            totals,
            seen,
            reported,
        )
        items.extend(batch)
        unchanged += count
    effects = _impact(data, totals, at, items)
    updates = changes(items)
    # Recheck the file, matched business values and delivery impact on confirm.
    # A freely advancing clock should not expire a comparison every minute.
    signature = [
        preview["digest"],
        factory,
        updates,
        [(e["id"], e["old"]["late"], e["new"]["late"]) for e in effects],
    ]
    return {
        "items": items,
        "unchanged": unchanged,
        "count": len(updates),
        "effects": effects,
        "token": sha256(dumps(signature, sort_keys=True).encode()).hexdigest()
        if updates
        else "",
    }
