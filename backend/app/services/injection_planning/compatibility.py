"""The same evidence and three-way verdict feed machine recommendations and formal validation."""

from .daily_facts import number

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
SINGLE = ("单臂", "single")
DOUBLE = ("双臂", "double")


def equipment_rules(facts, job):
    key = (job["machine_id"], job["mold_id"], job["process_version"])
    if key in facts.equipment_checks:
        return facts.equipment_checks[key]
    machine = facts.fields(job["machine_id"])
    mold = facts.fields(job["mold_id"])
    definition = facts.linked(mold, "definition")
    version = facts.versions.get(job["process_version"], {})
    proc = version.get("fields", {})
    spec = definition.get("fields", {})
    checks = []

    def add(rule, label, result, reason):
        checks.append(
            dict(
                rule=rule,
                label=label,
                status=UNKNOWN if result is None else PASS if result else FAIL,
                reason=reason,
            )
        )

    def minimum(rule, label, actual, needed, unit):
        known = actual is not None and needed is not None
        add(
            rule,
            label,
            actual >= needed if known else None,
            f"机台 {actual if actual is not None else '待核'} / 需求 {needed if needed is not None else '待核'} {unit}",
        )

    proc_def = facts.linked(proc, "definition")
    add(
        "H01",
        "实体与工程",
        proc_def.get("id") == definition.get("id") if proc_def and definition else None,
        "工程与实体模须引用同一版模具定义",
    )
    minimum("H02", "机安", number(machine, "machine_a"), number(spec, "minimum_a"), "A")
    minimum(
        "H03", "安装宽度", number(machine, "max_width"), number(spec, "width"), "mm"
    )
    material, supported = proc.get("material"), machine.get("materials") or []
    add(
        "H04",
        "材料牌号",
        material in supported if material and supported else None,
        f"工程 {material or '待核'} / 机台 {', '.join(supported) or '待核'}",
    )
    bound = machine.get("injection_material") or (
        supported[0] if len(supported) == 1 else None
    )
    cap, required = (
        number(machine, "effective_injection"),
        number(proc, "required_injection"),
    )
    applicable = (
        None
        if not (bound and material) or cap is None or required is None
        else bound == material and cap >= required
    )
    add(
        "H05",
        "实际注射胶量",
        applicable,
        f"机台 {bound or '料型待核'} {cap if cap is not None else '待核'} g / 工艺需 {required if required is not None else '待核'} g",
    )
    arm, need = machine.get("robot_arm"), spec.get("robot_arm")
    permitted = None
    if arm in SINGLE + DOUBLE and need in SINGLE + DOUBLE:
        if arm in SINGLE and (need in DOUBLE or spec.get("require_dual_arm") is True):
            if spec.get("require_dual_arm") is True or len(proc.get("outputs", [])) > 1:
                permitted = False
            elif len(proc.get("outputs", [])) == 1:
                permitted = proc.get("single_arm_approved")
        else:
            permitted = True
    add(
        "H06",
        "机械手取件",
        permitted,
        f"模 {need or '待核'} / 机 {arm or '待核'}；双臂模改单臂须单一输出且有工艺许可",
    )
    caps, req = machine.get("special_capabilities"), proc.get("special_requirements")
    add(
        "H07",
        "特殊工艺",
        set(req) <= set(caps) if req is not None and caps is not None else None,
        "工艺 "
        + ("待核" if req is None else "、".join(req) or "无附加要求")
        + " / 设备 "
        + ("待核" if caps is None else "、".join(caps) or "无附加能力"),
    )
    for obj, label in ((machine, "机台"), (mold, "实体模")):
        state = obj.get("machine_state")
        add(
            "H09",
            label + "可用性",
            state == "available" if state in ("available", "unavailable") else None,
            label
            + {"available": "已核可用", "unavailable": "不可用"}.get(state, "状态待核"),
        )
    # This cache belongs to one read of the factory and its effective versions.
    if len(facts.equipment_checks) < 4096:
        facts.equipment_checks[key] = checks
    return checks


def resource_checks(facts, job, row):
    machine = facts.fields(job["machine_id"])
    mold = facts.fields(job["mold_id"])
    definition = facts.linked(mold, "definition")
    version = facts.versions.get(job["process_version"], {})
    proc = version.get("fields", {})
    demand = facts.fields(job["demand_id"])
    checks = []

    def add(rule, label, result, reason):
        checks.append(
            dict(
                rule=rule,
                label=label,
                status=UNKNOWN if result is None else PASS if result else FAIL,
                reason=reason,
            )
        )

    valid = bool(
        machine
        and mold
        and demand
        and facts.live_version(version)
        and facts.live_version(definition)
    )
    add(
        "H01",
        "厂区与档案",
        True if valid else None,
        "本厂生效档案" if valid else "机台、需求、实体模或工程有效版本待核",
    )
    equipment = equipment_rules(facts, job)
    checks.append(equipment[0])
    pinned = demand.get("references", {}).get("process")
    instance = facts.linked(proc, "instance")
    add(
        "H01",
        "工艺适用范围",
        (not pinned or pinned == job["process_version"])
        and (not instance or instance["master_id"] == job["mold_id"]),
        "核对需求绑定工艺与工艺限定的实体模",
    )
    checks.extend(equipment[1:])
    state = facts.status(job["demand_id"])
    add(
        "H09",
        "备料与暂停",
        row["ready"] and not row["hold"],
        "已齐料且未暂停" if row["ready"] and not row["hold"] else "物料未齐或需求暂停",
    )
    add(
        "H09",
        "质量状态",
        not any(state[k] is False for k in ("sample", "assembly")),
        "签板或试装失败会阻止排产",
    )
    known_quality = (
        demand.get("sample_required") is not None
        and demand.get("trial_required") is not None
        and bool(facts.settings.get("fields", {}).get("quality_release"))
    )
    add(
        "H09",
        "质量规则",
        True if known_quality else None,
        "已核质量规则" if known_quality else "签板、试装或质量规则待核",
    )
    target, rest = row["target"], row["remaining"]
    add(
        "H10",
        "剩余量与产能",
        rest > 0 and target > 0 if rest is not None and target is not None else None,
        f"欠 {rest if rest is not None else '待核'} 啤 / 日目标 {target if target is not None else '待核'} 啤",
    )
    add(
        "H10",
        "工程换算",
        row["engineering_shots"] is None or row["engineering_shots"] == row["required"],
        "工程换算与已确认啤数须一致",
    )
    return checks


def failures(checks):
    return [(c["rule"], c["reason"]) for c in checks if c["status"] != PASS]

