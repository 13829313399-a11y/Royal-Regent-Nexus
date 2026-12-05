"""Factory-scoped field readiness. A review records evidence, never changes the underlying master or an opening."""

from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation

import sqlalchemy as sa
from fastapi import HTTPException

from app.models.injection_planning import tables as T

from .daily_facts import Facts, number
from .forecast import refs
from .importing import approved_profile
from .ledger import command, digest, now, revision
from .workbook import KNOWN
from .workbook_layout import layout_for, plan_sheet, reviewed_source, source_matches_factory

DOMAINS = {
    "machine": ("机台能力", "engineering"),
    "mold": ("工模及实体资产", "engineering"),
    "capacity": ("标准日产能", "planning"),
    "process": ("工程与用量", "engineering"),
    "calendar": ("色序、切换与班历", "planning"),
    "orders": ("订单与质量", "execution"),
    "opening": ("期初与班次对账", "takeover"),
    "source": ("原件与接管范围", "takeover"),
}
PLANNING = ("plan_read", "plan_write", "plan_publish")
IMPORT = ("import_preview",)


def permissions(scope):
    keys = ("read", *PLANNING, *IMPORT)
    grant = next((k for k in keys if scope.allows(k)), None)
    scope.require(grant or "read")
    return (
        scope.allows("read"),
        any(scope.allows(k) for k in PLANNING),
        scope.allows("import_preview"),
    )


def record(domain, key, code, issues, source, version=None, facts=None):
    return {
        "id": domain + "/" + key,
        "domain": domain,
        "impact": DOMAINS[domain][1],
        "code": code,
        "status": "pending" if issues else "checked",
        "reasons": issues,
        "source": source,
        "version": version,
        "evidence": facts or [],
    }


def missing(fields, names, quantities=()):
    return [label for key, label in names if fields.get(key) in (None, "", [])] + [
        label for key, label in quantities if number(fields, key) is None
    ]


def master_rows(db, scope, facts, can_master, can_plan):
    physical = T["physical_molds"]
    assets = dict(
        db.execute(
            sa.select(physical.c.id, physical.c.asset_id).where(
                physical.c.factory_id == scope.factory
            )
        ).all()
    )
    seen = set()
    for ident, obj in facts.masters.items():
        k = obj["kind"]
        domain = {
            "machine": "machine",
            "mold_definition": "mold",
            "mold_instance": "mold",
            "process": "process",
            "settings": "capacity",
            "shift": "calendar",
            "calendar": "calendar",
            "demand": "orders",
        }.get(k)
        if not domain or not (can_master or (can_plan and k == "demand")):
            continue
        ver = facts.current.get(ident) or {}
        if obj.get("status") == "inactive" and not ver:
            continue
        seen.add(k)
        fields = ver.get("fields", {})
        issues = []
        if not ver:
            issues.append("没有当前生效的已确认版本")
        source = (
            {"kind": "master", "type": k, "id": ident}
            if can_master
            else {"kind": "plan", "id": ident}
        )
        label = facts.code(ident) or obj["code"]
        detail = []
        if k == "machine":
            issues += missing(
                fields,
                [("robot_arm", "机械手类型"), ("materials", "可用料型")],
                [
                    ("machine_a", "实测机安"),
                    ("max_width", "安装宽度"),
                    ("effective_injection", "有效设备胶量"),
                ],
            )
            if (
                not fields.get("injection_material")
                and len(fields.get("materials", [])) != 1
            ):
                issues.append("有效胶量对应的料型")
            if fields.get("special_capabilities") is None:
                issues.append("特殊工艺能力范围")
            if fields.get("machine_state") != "available":
                issues.append(
                    "机台停用"
                    if fields.get("machine_state") == "unavailable"
                    else "设备可用状态"
                )
            target = facts.target(fields, {})
            yield record(
                "capacity",
                ident,
                label,
                ["机安对应的已核标准日产能"] if target is None else [],
                source,
                ver.get("version"),
                [f"{target} 有效啤/24h"] if target is not None else [],
            )
        elif k == "mold_definition":
            issues += missing(
                fields,
                [("robot_arm", "取件机械手")],
                [("minimum_a", "最低机安"), ("width", "实测模宽")],
            )
            times = refs(fields)
            yield record(
                "calendar",
                ident,
                label,
                [
                    s
                    for s, v in zip(("转模参考时间", "转色参考时间"), times)
                    if v is None
                ],
                source,
                ver.get("version"),
                [
                    f"{s} {v} 分钟（含 1.2 系数）"
                    for s, v in zip(("转模", "转色"), times)
                    if v is not None
                ],
            )
        elif k == "mold_instance":
            if not fields.get("asset_id") or assets.get(ident) != fields["asset_id"]:
                issues.append("独立实体资产编号与实物登记")
            if not facts.linked(fields, "definition"):
                issues.append("关联工模定义的已核版本")
        elif k == "process":
            issues += missing(
                fields,
                [
                    ("material", "材料牌号"),
                    ("outputs", "胶件出模数及每套用量"),
                    ("process_mode", "出模工艺"),
                ],
                [("required_injection", "实际所需胶量"), ("net_weight", "工程净重")],
            )
            if fields.get("special_requirements") is None:
                issues.append("特殊工艺要求")
            if not facts.linked(fields, "definition"):
                issues.append("适用工模定义")
            yield record(
                "calendar",
                ident,
                label,
                missing(
                    fields,
                    [("color", "颜色"), ("pigment", "色粉")],
                    [("color_rank", "颜色深浅等级")],
                ),
                source,
                ver.get("version"),
            )
        elif k == "settings":
            if not fields.get("capacity_standards"):
                issues.append("厂区按机安的标准产能表")
            detail.append(f"已配置 {len(fields.get('capacity_standards', []))} 档")
            if not fields.get("quality_release"):
                yield record(
                    "orders",
                    "rules-" + ident,
                    label,
                    ["现场质量放行规则"],
                    source,
                    ver.get("version"),
                )
        elif k == "shift":
            if {v.get("label") for v in fields.get("shift_windows", [])} != {
                "白班",
                "夜班",
            }:
                issues.append("白夜班交班边界")
        elif k == "calendar":
            if fields.get("timezone") != "Asia/Shanghai":
                issues.append("上海厂历时区与生效规则")
        elif k == "demand":
            issues += missing(fields, [("due", "注塑内部交期")])
            for key, title in (
                ("requires_spray", "喷油标识"),
                ("sample_required", "签板适用规则"),
                ("trial_required", "试装适用规则"),
            ):
                if fields.get(key) is None:
                    issues.append(title)
            if fields.get("requires_spray") and not fields.get("part_family"):
                issues.append("同款胶件身份")
            if can_plan:
                state = facts.status(ident)
                if not state["material"]:
                    issues.append("齐料岗位尚未确认可投料")
                if fields.get("sample_required") and state["sample"] is not True:
                    issues.append("签板尚未放行")
                if fields.get("trial_required") and state["assembly"] is not True:
                    issues.append("试装尚未放行")
        yield record(domain, ident, label, issues, source, ver.get("version"), detail)
    if can_plan and not can_master and "demand" not in seen:
        yield record(
            "orders",
            "empty-demand",
            "订单资料",
            ["尚无本厂需求，无法核对交期、齐料和质量"],
            {"kind": "plan"},
        )
    if can_master:
        for k, domain in (
            ("machine", "machine"),
            ("mold_definition", "mold"),
            ("mold_instance", "mold"),
            ("process", "process"),
            ("settings", "capacity"),
            ("calendar", "calendar"),
            ("shift", "calendar"),
            ("demand", "orders"),
        ):
            if k not in seen:
                yield record(
                    domain,
                    "empty-" + k,
                    DOMAINS[domain][0],
                    ["本厂缺少该类资料"],
                    {"kind": "master", "type": k},
                )


def opening_rows(db, scope, facts):
    alloc = T["allocations"]
    sums = {
        key: (initial, net)
        for key, initial, net in db.execute(
            sa.select(
                alloc.c.opening_id,
                sa.func.sum(alloc.c.initial),
                sa.func.sum(alloc.c.net),
            )
            .where(alloc.c.factory_id == scope.factory)
            .group_by(alloc.c.opening_id)
        )
    }
    previews = T["previews"]
    snapshots = {
        ident: payload
        for ident, payload in db.execute(
            sa.select(previews.c.id, previews.c.payload).where(
                previews.c.factory_id == scope.factory, previews.c.state == "committed"
            )
        )
    }
    if not any(facts.openings.values()):
        yield record(
            "opening",
            "no-cutoff",
            "首次交班截止",
            ["尚无原子确认的交班截止与有效啤数凭据"],
            {"kind": "ledger"},
        )
    for d, obj in facts.masters.items():
        if obj["kind"] != "demand" or obj.get("status") == "inactive":
            continue
        openings = facts.openings.get(d, [])
        if not openings:
            yield record(
                "opening",
                d,
                facts.code(d),
                ["尚无原子确认的期初与截止"],
                {"kind": "ledger", "id": d},
            )
        for op in openings:
            issues, values = (
                [],
                [
                    f"已冻结期初 {op['initial']} 有效啤",
                    f"更正后 {op['net']} 有效啤",
                    f"截止 {op['cutoff']}",
                ],
            )
            if sums.get(op["id"]) != (op["initial"], op["net"]):
                issues.append("源行分摊与期初或更正后数量不符")
            snap = snapshots.get(op["preview_id"]) or {}
            if (
                not snap
                or not snap.get("cutoff")
                or datetime.fromisoformat(snap["cutoff"])
                != datetime.fromisoformat(op["cutoff"])
            ):
                issues.append("冻结凭据与交班截止无法对应")
            matching = [
                e
                for e in snap.get("entries", [])
                if any(
                    a.get("demand_id") == d and a.get("measure") == op["measure"]
                    for a in e.get("decision", {}).get("allocations", [])
                )
            ]
            if not matching:
                issues.append("缺少可追溯的冻结来源行")
            frozen_amount = sum(
                a["shots"]
                for entry in matching
                for a in entry["decision"]["allocations"]
                if a["demand_id"] == d and a["measure"] == op["measure"]
            )
            if frozen_amount != op["initial"]:
                issues.append("冻结行分摊与原始期初不守恒")
            for entry in matching:
                rec = entry.get("totals") or {}
                basis = entry["decision"].get("basis")
                if basis not in ("shifts", "field_observation"):
                    issues.append("班次或独立现场期初依据待核")
                if basis == "shifts":
                    values.append("已按冻结班次记录核定")
                elif basis == "field_observation":
                    values.append("已按独立现场观察核定")
                if (
                    not entry["decision"].get("coverage_evidence")
                    or not rec
                    or rec.get("basis") != basis
                ):
                    issues.append("冻结班次或现场核实凭据不完整")
                if basis == "shifts" and rec.get("opening") != rec.get("before"):
                    issues.append("截止前核实班次数量与冻结行期初不符")
                if rec.get("observations") is not None:
                    values.append(
                        f"来源第 {entry['row_no']} 行：截止前 {rec['before']}，截止后 {rec['after']}，原表累计 {rec.get('cached') or '空白'}"
                    )
            yield record(
                "opening",
                op["id"],
                facts.code(d),
                list(dict.fromkeys(issues)),
                {"kind": "ledger", "id": d},
                op["version"],
                list(dict.fromkeys(values)),
            )


def import_rows(db, scope):
    b, r, s = T["batches"], T["rows"], T["sources"]
    batches = (
        db.execute(
            sa.select(
                b.c.id,
                b.c.state,
                b.c.mode,
                b.c.coverage,
                b.c.profile_id,
                b.c.region_end,
                b.c.version,
                s.c.digest,
            ).join(s, (s.c.id == b.c.source_id) & (s.c.factory_id == b.c.factory_id))
            .where(b.c.factory_id == scope.factory)
        )
        .mappings()
        .all()
    )
    if not batches:
        yield record(
            "source",
            "no-batch",
            "Excel 批次",
            ["本厂尚未上传待核对原件"],
            {"kind": "imports"},
        )
    for batch in batches:
        ident = batch["id"]
        if batch["state"] == "cancelled":
            continue
        info = batch["coverage"] or {}
        if not all(source_matches_factory(scope.factory, value) for value in (batch["digest"], info.get("sha256"))):
            yield record("source", ident, "批次 " + ident[:10], ["该原件已核实属于华兴，请选择本厂原件"],
                         {"kind": "imports", "batch": ident}, batch["version"])
            continue
        issues = []
        if batch["state"] not in ("ready", "confirmed"):
            issues.append("原件状态：" + batch["state"])
        if not batch["profile_id"] or not batch["region_end"]:
            issues.append("字段映射或接管行界尚未批准")
        yield record(
            "source",
            ident,
            "批次 " + ident[:10],
            issues,
            {"kind": "imports", "batch": ident},
            batch["version"],
            ["历史结构基线" if info.get("sha256") == KNOWN else "已留存文件摘要"],
        )
        if batch["mode"] not in ("initial", "incremental") or batch["state"] not in (
            "ready",
            "confirmed",
        ):
            continue
        profile = approved_profile(db, scope.factory, batch)
        column = (
            layout_for(info).columns["cumulative"]
            if reviewed_source(info)
            else next(
                (
                    c
                    for c, field in (profile or {}).get("mapping", {}).items()
                    if field == "cumulative"
                ),
                None,
            )
        )
        cached_column = r.c.cells[column] if column else sa.null()
        query = sa.select(
            r.c.id,
            r.c.row_no,
            r.c.sheet,
            r.c.version,
            r.c.decision,
            r.c.issues,
            r.c.category,
            cached_column.label("cached_cell"),
            r.c.shifts,
        ).where(
            r.c.factory_id == scope.factory,
            r.c.batch_id == ident,
            r.c.sheet == plan_sheet(info),
            r.c.category.in_(("detail", "inspect", "waiting")),
        )
        if batch["region_end"]:
            query = query.where(sa.or_(r.c.row_no <= batch["region_end"], r.c.category == "waiting"))
        for item in db.execute(query).mappings():
            decision = item["decision"] or {}
            if decision.get("resolution") == "ignore":
                continue
            reasons = []
            if item["category"] == "waiting":
                reasons.append("待排候选区，须核对区域和需求身份，尚无已确认机台")
            if (
                item["category"] == "inspect"
                and decision.get("resolution") != "verified"
            ):
                reasons.append("未分类来源行，须核实业务身份或有据忽略")
            if decision.get("resolution") != "verified":
                reasons.append(
                    "历史班次、空值、累计公式及接管截止需逐行核对"
                    if batch["mode"] == "initial"
                    else "增量需求身份、差异与衔接待核对"
                )
            if batch["mode"] == "initial" and not decision.get("coverage_evidence"):
                reasons.append("缺少班次覆盖或独立现场证据")
            details = (
                ["增量来源，本批不增加期初"] if batch["mode"] == "incremental" else []
            )
            if column and item["sheet"] == plan_sheet(info):
                cell = item["cached_cell"] or {}
                cached = cell.get("v")
                shifts = [
                    s["value"]
                    for s in (item["shifts"] or [])
                    if s.get("value") not in (None, "")
                ]
                zero = 0
                for value in shifts:
                    try:
                        zero += Decimal(str(value)) == 0
                    except InvalidOperation:
                        reasons.append("班次原值须核对")
                details.append(
                    f"{column}{item['row_no']} 累计缓存 {cached if cached is not None else '空白'} · 已登记 {len(shifts)} 笔，其中零值 {zero} 笔"
                )
                if (
                    decision.get("resolution") != "verified"
                    and batch["mode"] == "initial"
                ):
                    if cached is None and shifts:
                        reasons.append("累计空白但存在班次记录")
                    elif str(cached) in ("0", "0.0") and not shifts:
                        reasons.append("累计为零且未登记班次，需独立现场依据")
            if item["issues"]:
                (
                    details if decision.get("resolution") == "verified" else reasons
                ).append("原件含解析异常，须追溯逐项处置记录")
            src = {
                "kind": "imports",
                "batch": ident,
                "row": item["id"],
                "sheet": item["sheet"],
                "number": item["row_no"],
            }
            yield record(
                "source",
                item["id"],
                f"{item['sheet']} · 第 {item['row_no']} 行",
                reasons,
                src,
                item["version"],
                details,
            )


def scan(db, scope):
    master, plan, imports = permissions(scope)
    rev = revision(db, scope.factory)
    rows = []
    if master or plan:
        facts = Facts(db, scope)
        rows.extend(master_rows(db, scope, facts, master, plan))
        if master:
            rows.extend(opening_rows(db, scope, facts))
    if imports:
        rows.extend(import_rows(db, scope))
    if revision(db, scope.factory) != rev:
        raise HTTPException(409, "厂区资料已更新，请重新核对")
    return rev, sorted(
        rows, key=lambda e: (e["status"] != "pending", e["domain"], e["code"], e["id"])
    )


def page(db, scope, domain, impact, status, query, offset, limit):
    rev, rows = scan(db, scope)
    counts = Counter(r["domain"] for r in rows if r["status"] == "pending")
    qty = Counter(r["domain"] for r in rows)
    term = query.strip().casefold()
    visible = [
        r
        for r in rows
        if (not domain or r["domain"] == domain)
        and (not impact or r["impact"] == impact)
        and (not status or status == r["status"])
        and (
            not term
            or term
            in " ".join(
                [r["code"], r["source"].get("batch", ""), *r["reasons"]]
            ).casefold()
        )
    ]
    return {
        "factory_id": scope.factory,
        "revision": rev,
        "checked_at": now(),
        "total": len(visible),
        "items": visible[offset : offset + limit],
        "domains": [
            {"id": k, "label": v[0], "pending": counts[k], "total": qty[k]}
            for k, v in DOMAINS.items()
            if qty[k]
        ],
        "field_status": "awaiting_verified_source_and_cutoff",
    }


def selected(db, scope, ids):
    rev, rows = scan(db, scope)
    lookup = {x["id"]: x for x in rows}
    if any(k not in lookup for k in ids):
        raise HTTPException(409, "选中问题已变更或已超出当前授权")
    result = [lookup[k] for k in ids]
    return {
        "revision": rev,
        "items": result,
        "signature": digest([scope.factory, rev, result]),
    }


def log_review(db, scope, body, verify):
    def apply(_rev):
        result = selected(db, scope, body.ids)
        if result["signature"] != body.signature:
            raise HTTPException(409, "选中资料已变化，请重新核对")
        return {
            "items": [
                {"id": i["id"], "status": i["status"], "version": i["version"]}
                for i in result["items"]
            ],
            "signature": body.signature,
            "outcome": "review_recorded",
        }

    # Exact department/action is required for each domain being acknowledged.
    required = []
    for key in body.ids:
        domain = key.partition("/")[0]
        candidates = (
            ("import_preview",)
            if domain == "source"
            else ("import_confirm", "opening_correct")
            if domain == "opening"
            else ("master_write", "plan_write")
            if domain == "orders"
            else ("master_write", "settings_write")
            if domain in ("capacity", "calendar")
            else ("master_write",)
        )
        required.append(next((a for a in candidates if scope.allows(a)), candidates[0]))
    actions = list(dict.fromkeys(required))
    return command(
        db,
        scope,
        actions[0],
        body,
        "readiness/review",
        apply,
        verify,
        tuple(actions[1:]),
    )
