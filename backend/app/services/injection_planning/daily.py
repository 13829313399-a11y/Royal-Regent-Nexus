"""The daily table, saved views and exports share one authorized field registry."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import csv
from io import StringIO
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from .daily_facts import Facts
from .ledger import epoch, revision, uid
from .preview import SHANGHAI

# key, original field name, filter type, unit, provenance.
COLUMNS = [
    ("machine", "机号", "text", "", "档案"),
    ("automation", "是否全自动", "text", "", "档案"),
    ("mold", "工模", "text", "", "档案"),
    ("name", "名称", "text", "", "需求"),
    ("order_no", "单号", "text", "", "需求"),
    ("product", "货号", "text", "", "需求"),
    ("sets", "数量(套)", "number", "套", "需求"),
    ("required", "订单数", "number", "啤", "工程"),
    ("completed", "已啤数", "number", "啤", "实绩"),
    ("balance", "欠数", "number", "啤", "计算"),
    ("target", "计划目标", "number", "啤/24h", "档案"),
    ("runner_ratio", "水口比例", "number", "比例", "工程"),
    ("color", "颜色", "text", "", "工程"),
    ("pigment", "色粉", "text", "", "工程"),
    ("material", "用料", "text", "", "工程"),
    ("net_weight", "净重", "number", "g/啤", "工程"),
    ("material_kg", "用料重（KG）", "number", "kg", "预测"),
    ("price", "单价/啤", "number", "币/啤", "成本"),
    ("order_date", "下单期", "date", "", "需求"),
    ("due", "交货完成期", "date", "", "内部交期"),
    ("mold_minutes", "转模参考时间", "number", "min", "预测"),
    ("color_minutes", "转色参考时间", "number", "min", "预测"),
    ("setup_minutes", "转模/色时间", "number", "min", "预测"),
    ("downtime", "机/模故时间", "number", "min", "实绩"),
    ("start", "计划生产期", "time", "", "预测"),
    ("end", "计划完成期", "time", "", "预测"),
    ("completion_month", "计划完成月", "text", "", "预测"),
    ("stock_in", "入库期", "time", "", "预计入库"),
    ("slack", "交期差", "number", "天", "预测"),
    ("warehouse", "仓库", "text", "", "档案"),
    ("note", "备注", "text", "", "调度"),
    ("day_shots", "白班", "number", "啤", "实绩"),
    ("night_shots", "夜班", "number", "啤", "实绩"),
]
OPERATIONAL = (
    "plan_read",
    "plan_write",
    "plan_publish",
    "material_ready",
    "execution_write",
    "quality_confirm",
    "report_write",
    "report_correct",
)
AUX = {
    "actual": "text",
    "ready": "bool",
    "review": "bool",
    "locked": "bool",
    "demand_code": "text",
    "excess": "number",
}


def require_day(scope):
    if not any(scope.allows(a) for a in OPERATIONAL):
        raise HTTPException(403, "缺少本厂日计划岗位授权")
    if not scope.enabled:
        raise HTTPException(503, "本厂尚未启用")


def columns(scope):
    cost = scope.allows("cost_read")
    return [
        dict(key=k, label=l, type=t, unit=u, source=s)
        for k, l, t, u, s in COLUMNS
        if k != "price" or cost
    ]


def comparable(value, kind):
    if value is None or value == "":
        return None
    try:
        if kind == "number":
            n = Decimal(str(value))
            if not n.is_finite():
                raise ValueError()
            return n
        if kind == "date":
            return date.fromisoformat(str(value))
        if kind == "time":
            d = datetime.fromisoformat(str(value))
            return d if d.tzinfo else d.replace(tzinfo=SHANGHAI)
        if kind == "bool":
            if str(value).lower() not in ("true", "false"):
                raise ValueError()
            return str(value).lower() == "true"
        return str(value).casefold()
    except (ValueError, InvalidOperation, OverflowError) as exc:
        raise HTTPException(422, "筛选值与字段类型不符") from exc


def validate_query(query, allowed):
    if query.sort and query.sort not in allowed:
        raise HTTPException(403, "不可使用该排序字段")
    result = []
    for rule in query.filters:
        if rule.field not in allowed:
            raise HTTPException(403, "不可使用该筛选字段")
        kind = allowed[rule.field]
        if rule.op == "contains" and kind != "text":
            raise HTTPException(422, "包含匹配仅适用于文本")
        if rule.op in ("empty", "known"):
            if rule.values:
                raise HTTPException(422, "空值筛选无需输入值")
        elif rule.op == "range":
            if (
                len(rule.values) != 2
                or not any(rule.values)
                or kind not in ("number", "date", "time")
            ):
                raise HTTPException(422, "请填写有效的数值或日期范围")
        elif not rule.values or (rule.op != "in" and len(rule.values) != 1):
            raise HTTPException(422, "筛选值数量不符")
        values = [comparable(x, kind) for x in rule.values]
        if (
            rule.op == "range"
            and all(v is not None for v in values)
            and values[0] > values[1]
        ):
            raise HTTPException(422, "范围起点不可晚于终点")
        result.append((rule.field, kind, rule.op, values))
    return result


def matches(row, rules):
    for key, kind, op, values in rules:
        v = comparable(row.get(key), kind)
        if op == "empty":
            ok = v is None
        elif op == "known":
            ok = v is not None
        elif v is None:
            ok = False
        elif op == "range":
            ok = (values[0] is None or v >= values[0]) and (
                values[1] is None or v <= values[1]
            )
        elif op == "contains":
            ok = bool(values[0]) and values[0] in v
        else:
            ok = v in values
        if not ok:
            return False
    return True


def search_match(row, text, exact):
    if not text:
        return True
    term = text.casefold()
    values = (str(row[k]).casefold() for k in ("demand_code", "order_no", "product", "machine", "mold", "name") if row.get(k) is not None)
    return any(term == value if exact else term in value for value in values)


def query_rows(db, scope, query, *, export=False):
    require_day(scope)
    if export:
        scope.require("export")
    fields = columns(scope)
    types = {c["key"]: c["type"] for c in fields} | AUX
    rules = validate_query(query, types)
    facts = Facts(db, scope, costs=True)
    facts.project_current(db)
    by = query.search.casefold()
    hits, dataset_size = [], 0
    for ident, master in facts.masters.items():
        if master["kind"] != "demand":
            continue
        dataset_size += 1
        row = facts.row(ident, query.business_date)
        if search_match(row, by, query.exact) and matches(row, rules):
            hits.append(row)
    hits.sort(
        key=lambda r: (
            r["machine"] is None,
            r["machine"] or "",
            r["sequence"] or 0,
            r["id"],
        )
    )
    if query.sort:
        key = query.sort
        present = [r for r in hits if r.get(key) is not None]
        present.sort(
            key=lambda r: comparable(r[key], types[key]), reverse=query.descending
        )
        hits = present + [r for r in hits if r.get(key) is None]
    if revision(db, scope.factory) != facts.revision:
        raise HTTPException(409, "日计划已更新，请刷新")
    if export:
        out = StringIO(newline="")
        writer = csv.writer(out)

        def safe(value):
            value = "" if value is None else str(value)
            return (
                "'" + value
                if value.lstrip().startswith(("=", "+", "-", "@"))
                or value.startswith(("\t", "\r", "\n"))
                else value
            )

        writer.writerow([c["label"] for c in fields])
        for row in hits:
            writer.writerow(
                [
                    safe(row.get(c["key"]))
                    if c["type"] == "text"
                    else row.get(c["key"])
                    for c in fields
                ]
            )
        return "\ufeff" + out.getvalue()
    return {
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": facts.revision,
            "as_of": facts.at,
            "shift_teams": facts.linked(facts.settings.get("fields", {}), "shift")
            .get("fields", {})
            .get("shift_teams", []),
            "business_date": query.business_date or facts.today,
            "published": facts.published,
            "source_count": dataset_size,
            "unknown": sum(r["review"] for r in hits),
            "total_remaining": sum(
                r["remaining"] for r in hits if r["remaining"] is not None
            ),
            "total_excess": sum(r["excess"] for r in hits if r["excess"] is not None),
            "known_balance": sum(
                r["balance"] for r in hits if r["balance"] is not None
            ),
        },
        "columns": fields,
        "data": hits[query.offset : query.offset + query.limit],
        "pagination": {
            "offset": query.offset,
            "limit": query.limit,
            "total": len(hits),
        },
    }


def private_views(db, scope):
    require_day(scope)
    t = T["views"]
    allowed = {c["key"] for c in columns(scope)}
    rows = db.execute(
        sa.select(t)
        .where(
            t.c.factory_id == scope.factory,
            t.c.actor == scope.user.id,
            t.c.epoch == epoch(scope),
        )
        .order_by(t.c.name)
    ).mappings()
    result = []
    for item in rows:
        cfg = item["config"]
        if any(
            f["field"] not in allowed | set(AUX) for f in cfg["query"]["filters"]
        ) or cfg["query"].get("sort") not in allowed | set(AUX) | {None}:
            continue
        result.append(
            {
                "name": item["name"],
                "version": item["version"],
                "columns": [c for c in cfg["columns"] if c["key"] in allowed],
                "query": cfg["query"],
            }
        )
    return result


def save_view(db, scope, body, verify):
    require_day(scope)
    ft, t = T["factories"], T["views"]
    try:
        db.execute(
            ft.update().where(ft.c.id == scope.factory).values(revision=ft.c.revision)
        )
        scope = verify(scope)
        require_day(scope)
        fields = {c["key"]: c["type"] for c in columns(scope)}
        keys = [c.key for c in body.columns]
        if (
            len(keys) != len(set(keys))
            or any(k not in fields for k in keys)
            or not any(c.visible for c in body.columns)
        ):
            raise HTTPException(422, "列配置无效")
        validate_query(body.query, fields | AUX)
        cond = (
            (t.c.factory_id == scope.factory)
            & (t.c.actor == scope.user.id)
            & (t.c.epoch == epoch(scope))
            & (t.c.name == body.name)
        )
        old = db.execute(sa.select(t).where(cond)).mappings().first()
        config = jsonable_encoder({"query": body.query, "columns": body.columns})
        if old and old["config"] == config:
            db.rollback()
            return {"version": old["version"]}
        if (old["version"] if old else 0) != body.expected_version:
            raise HTTPException(409, "视图版本已更新")
        version = body.expected_version + 1
        if old:
            db.execute(t.update().where(cond).values(version=version, config=config))
        else:
            db.execute(
                t.insert().values(
                    factory_id=scope.factory,
                    id=uid(),
                    actor=scope.user.id,
                    epoch=epoch(scope),
                    name=body.name,
                    config=config,
                    version=version,
                )
            )
        db.commit()
        return {"version": version}
    except BaseException:
        db.rollback()
        raise
