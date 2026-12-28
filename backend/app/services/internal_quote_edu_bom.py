"""Read the two EDU customer workbooks without pricing their reference BOMs."""
import re
from decimal import Decimal, InvalidOperation
from hashlib import sha256

from app.services.internal_quote_import import ParsedInternalQuoteImport, workbook_rows


EDU_ROUTE_BY_MOQ = {3000: 'yt5t', 5000: 'yt20', 10000: 'yt40'}


def is_edu(factory_id, customer):
    return factory_id == "huaxing" and re.fullmatch(r"edu(?:[\s-]*science)?", str(customer).strip(), re.I) is not None


def edu_route_key(row):
    # Older snapshots stored only the label. A frozen key always takes precedence.
    from app.services.internal_quote_calculator import FREIGHT_ROUTE_DEFINITIONS
    key = row.get("route_key") or row.get("key")
    if key:
        return str(key)
    label = str(row.get("name") or row.get("item") or row.get("label") or "")
    return next((code for code, name, *_ in FREIGHT_ROUTE_DEFINITIONS
                 if "".join(name.lower().split()) == "".join(label.lower().split())), "")


def validate_edu_runs(molds, factory_id, customer):
    """Validate imported production groups before projecting client-submitted drafts."""
    text_fields = {"id", "shot", "item", "color", "material", "material_type", "machine_code",
                   "machine_tons", "cavity", "remark"}
    number_fields = {"source_row", "cycle_time_seconds", "theoretical_output", "target_output",
                     "source_daily_sets", "quantity", "net_weight_g", "gross_weight_g"}
    for mold in molds or []:
        if not isinstance(mold, dict) or "edu_runs" not in mold:
            continue
        runs = mold["edu_runs"]
        if not is_edu(factory_id, customer) or not isinstance(runs, list) or not runs:
            raise ValueError("EDU 生产组仅适用于华兴 EDU 的成套工模资料")
        seen = set()
        for run in runs:
            if (not isinstance(run, dict) or set(run) - text_fields - number_fields - {"parts", "reference_only"}
                    or any(not isinstance(run.get(key, ""), str) for key in text_fields)
                    or not re.fullmatch(r"[0-9a-f]{20}", run.get("id", "")) or run["id"] in seen
                    or not isinstance(run.get("reference_only", False), bool)
                    or not isinstance(run.get("parts"), list)
                    or any(not isinstance(p, dict) for p in run["parts"])):
                raise ValueError("EDU 生产组资料无效，请重新导入客户工模表")
            seen.add(run["id"])
            for key in number_fields:
                try:
                    value = Decimal(str(run.get(key, 0)))
                    if not value.is_finite() or value < 0 or (key == "target_output" and value != 0):
                        raise InvalidOperation
                except InvalidOperation:
                    raise ValueError("EDU 生产组数值无效，正式目标数请在啤机部分填写") from None


def _text(value):
    return str(value or "").strip()


def _positive(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and number > 0 else None
    except InvalidOperation:
        return None


def _product_key(rows):
    for row in rows[:4]:
        for cell in row:
            match = re.search(r"\bF\d+-([A-Z]+\d+)-([A-Z]\d{3})(?:0000)?\b", _text(cell), re.I)
            if match:
                return "-".join(match.groups()).upper()
    raise ValueError("EDU BOM 表头缺少完整产品编号")


def _headers(row):
    return [_text(v).replace(" ", "").translate(str.maketrans("編號稱顏數產機淨週備註", "编号称颜数产机净周备注")) for v in row]


# 华兴 2026 年《机器设备明细》E 列安数、J 列合模力，同规格设备合并。
HUAXING_MACHINE_AMPS_BY_TONS = {
    50: 5, 55: 5, 85: 14, 90: 7, 100: 7, 110: 7, 120: 12, 130: 12,
    150: 12, 160: 14, 180: 14, 200: 18, 250: 24, 260: 24, 320: 32,
    350: 35, 400: 50, 500: 60, 800: 104, 1100: 120,
}


def _machine_band(label, unit):
    """Read the bounds of a frozen price row, e.g. 60–80T or 7A-9A."""
    number = r"(\d+(?:\.\d+)?)"
    match = re.fullmatch(rf"{number}(?:\s*{unit}?\s*[-~–—至]\s*{number})?\s*{unit}", label.strip(), re.I)
    if match:
        lower, upper = Decimal(match[1]), Decimal(match[2] or match[1])
        if 0 < lower <= upper:
            return lower, upper
    return None


def _machine_quote(tonnage, snapshot):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:T|吨|噸)?", tonnage, re.I)
    tons = _positive(match[1]) if match else None
    if tons is None:
        return "", ""
    ranges = {}
    direct = []
    for row in snapshot.get("machine_prices", []):
        label = _text(row.get("range"))
        if not label:
            continue
        amps = _machine_band(label, "A")
        if amps:
            ranges[label] = amps
        rated = _machine_band(_text(row.get("machine")), "T")
        if rated and rated[0] <= tons <= rated[1]:
            direct.append(label)

    if len(set(direct)) == 1:
        return direct[0], ""
    if direct:
        if any(label not in ranges for label in direct):
            return "", ""
        label = max(direct, key=lambda key: (ranges[key][1], ranges[key][0], key))
        return label, f"{tons:g}T 同时符合多个报价档，取较大安数 {label}"

    equipment = min((t for t in HUAXING_MACHINE_AMPS_BY_TONS if t >= tons), default=None)
    if equipment is None:
        return "", ""
    machine_a = HUAXING_MACHINE_AMPS_BY_TONS[equipment]
    # Match the equipment rating first. In a gap, round up to the next priced A rating.
    eligible = [max(machine_a, low) for low, high in ranges.values() if high >= machine_a]
    if not eligible:
        return "", ""
    priced_a = min(eligible)
    bands = [label for label, (low, high) in ranges.items() if low <= priced_a <= high]
    label = max(bands, key=lambda key: (ranges[key][1], ranges[key][0], key))
    return label, f"{tons:g}T 按华兴设备 {equipment}T／{machine_a}A，报价取 {label}"


def _parse_molds(rows, usages, snapshot, product):
    header = next((i for i, row in enumerate(rows) if _headers(row)[1:6] == ["注塑件编号", "零件编号", "零件名称", "出模数", "出模套数"]), None)
    if header is None or _headers(rows[header])[8:13] != ["材料", "颜色", "机型(TON)", "周期(秒)", "日产(套)"]:
        raise ValueError("EDU 工模表缺少零件、出模数、吨位或周期表头")
    molds, warnings = {}, []
    machine_notes = {}
    mold = run = None
    model_code = product.split('-')[0]
    for row in rows[:header]:
        for pos, value in enumerate(row[:-1]):
            if '产品编号' in _headers([value])[0] and _text(row[pos + 1]) and _text(row[pos + 1]).upper() not in (model_code, product):
                raise ValueError('工模表内的产品编号与 BOM 不一致')
    for n, raw in enumerate(rows, 1):
        row = list(raw) + [""] * 16
        marker = re.search(r"模具[编編][号號]\s*[:：]\s*(\S+)", _text(row[0]))
        if marker:
            no = marker[1].strip()
            mold = molds.setdefault(no, dict(mold_no=no, item=no, quantity=1, cost_rmb=0, process="注塑",
                                            source_row=n, parts=[], edu_runs=[]))
            run = None
            continue
        part_no, name = _text(row[2]), _text(row[3])
        if n <= header + 2 or not part_no or not name:
            continue
        if not mold:
            raise ValueError(f"工模表第 {n} 行胶件缺少所属模号")
        # A continuation with a separate gross shot weight is another production setup,
        # including a transfer gate or a colored part following a plugged cavity.
        separate_shot = run is not None and bool(run["components"]) and _positive(row[6]) is not None
        if _text(row[1]) or run is None or separate_shot:
            shot = _text(row[1]) or part_no
            run = dict(shot=shot, source_row=n, components=[])
            mold["edu_runs"].append(run)
        component = dict(code=part_no, name=name, pieces=_positive(row[4]), sets=_positive(row[5]),
                         gross=_positive(row[6]), net=_positive(row[7]), material=_text(row[8]), color=_text(row[9]),
                         machine=_text(row[10]), cycle=_positive(row[11]), daily=_positive(row[12]), note=_text(row[13]),
                         usage=usages.get(part_no), source_row=n)
        run["components"].append(component)
    if not molds or any(not mold["edu_runs"] for mold in molds.values()):
        raise ValueError("EDU 工模表存在缺少胶件的模具，请核对模具编号和零件行")
    for mold in molds.values():
        for run in mold["edu_runs"]:
            components = run.pop("components")
            plugged = [p for p in components if "塞模" in (p["machine"] + p["note"]) and p["code"] not in usages]
            parts = [p for p in components if p not in plugged]
            run["reference_only"] = not parts
            if plugged:
                warnings.append(f'工模表第 {plugged[0]["source_row"]} 行塞模件未列入产品 BOM，保留工模记录，请核对。')
            if not parts:
                parts = plugged
            def values(key):
                return list(dict.fromkeys(p[key] for p in parts if p[key]))
            def unique(key):
                options = values(key)
                return options[0] if len(options) == 1 else None
            sets, cycle, daily = unique("sets"), unique("cycle"), unique("daily")
            machine, material = unique("machine") or "", unique("material") or ""
            code, machine_note = _machine_quote(machine, snapshot)
            if machine_note and not run["reference_only"]:
                machine_notes[machine_note] = None
            # H is net grams per shot for that component. The BOM gives pieces per finished product.
            weight_known = all(p["net"] and p["pieces"] and p["usage"] for p in parts)
            weight = sum(p["net"] * p["usage"] / p["pieces"] for p in parts) if weight_known else 0
            theoretical = int(Decimal(79200) * sets / cycle) if cycle and sets else 0
            names = "、".join(p["name"] for p in parts)
            raw_notes = [f'{p["code"]} {p["name"]} 出模数 {p["pieces"] or "待核"}，出模套数 {p["sets"] or "同组"}' for p in parts]
            gross = unique("gross")
            notes = "；".join(filter(None, [*values("note"), *values("machine"), machine_note, *raw_notes]))
            family, _, grade = material.partition("-")
            run.update(item=names, color="/".join(values("color")), material=family, material_type=grade,
                       machine_code=code, machine_tons="/".join(values("machine")), cycle_time_seconds=float(cycle or 0),
                       theoretical_output=theoretical, target_output=0, source_daily_sets=float(daily or 0), quantity=float(sets or 0), net_weight_g=float(weight),
                       gross_weight_g=float(gross or 0), cavity="/".join(str(p["pieces"] or "") for p in parts),
                       remark=notes, parts=[])
            for p in components:
                part = dict(name=p["name"], source_row=p["source_row"], color=p["color"] or run["color"],
                            process="注塑", process_unit_price_hkd=0, output_count=float(p["pieces"] or 0),
                            quantity=float(p["usage"] or 0), unit_net_weight_g=float(p["net"]/p["pieces"]) if p["net"] and p["pieces"] else 0,
                            remark=p["code"], edu_shot=run["shot"])
                mold["parts"].append(part)
                if p in parts:
                    run["parts"].append(part)
            checks = []
            if not sets: checks.append("出模套数")
            if not theoretical: checks.append("理论产量条件")
            if not code: checks.append("机型 " + (run["machine_tons"] or "未填"))
            if not weight_known: checks.append("零件用量或净重")
            if not material: checks.append("材料")
            if checks and not run["reference_only"]:
                warnings.append(f'工模表第 {run["source_row"]} 行 {names} 请核对' + "、".join(checks))
        mold["item"] = "、".join(dict.fromkeys(p["name"] for p in mold["parts"]))
        keys = [r["shot"] for r in mold["edu_runs"]]
        for r in mold["edu_runs"]:
            identity = f'{product}/{mold["mold_no"]}/{r["shot"]}'
            if keys.count(r["shot"]) > 1:
                identity += f'/{r["source_row"]}'
                warnings.append(f'工模表第 {r["source_row"]} 行注塑件编号重复，请核对独立生产组')
            r["id"] = sha256(identity.encode()).hexdigest()[:20]
    return ParsedInternalQuoteImport("engineering", "工模表", header + 1, len(molds), {"molds": list(molds.values())}, [*machine_notes, *warnings])


def read_edu_pair(files, snapshot, quote_no):
    found = {}
    for name, content in files:
        sheets = dict(workbook_rows(content, allow_xls=True))
        bom = sheets.get("BOM", [])
        key = _product_key(bom)
        headers = [_headers(row) for row in bom[:6]]
        if "工模表" in sheets and any(row[:2] == ["序号", "零件编号"] for row in headers):
            kind = "product"
        elif any(row[:4] == ["编码", "名称", "数量", "材料/规格"] for row in headers):
            kind = "packaging"
        else:
            raise ValueError(f"{name} 未识别到 EDU 产品物料或包装 BOM 表头")
        if kind in found:
            raise ValueError("请选择同一款的一份 BOM 工模表和一份包装 BOM")
        found[kind] = key, name, content, sheets
    if set(found) != {"product", "packaging"}:
        raise ValueError("请同时选择客户的 BOM 工模表和包装 BOM")
    product, name, content, sheets = found["product"]
    pack_key, pack_name, pack_content, _ = found["packaging"]
    quote_product = re.search(r"(?<![A-Z0-9])([A-Z]+\d+-[A-Z]\d{3})(?:0000)?(?![A-Z0-9])", quote_no, re.I)
    quote_model = re.search(r"(?<![A-Z0-9])(GM\d+)(?![A-Z0-9])", quote_no, re.I)
    if (product != pack_key or (quote_product and quote_product[1].upper() != product)
            or (quote_model and quote_model[1].upper() != product.split("-")[0])):
        raise ValueError("两份客户 BOM 与当前报价的货号不一致，请核对款号和尾码")
    usages, descriptions = {}, {}
    for row in sheets["BOM"]:
        if len(row) >= 5 and _positive(row[0]):
            part = _text(row[1])
            identity = (_text(row[2]), _text(row[3]).upper())
            qty = _positive(row[4]) if identity[1] in {'PC', 'PCS', '件', '个', '個'} else None
            if part in usages:
                qty = usages[part] + qty if qty and usages[part] and descriptions[part] == identity else None
            usages[part] = qty
            descriptions[part] = identity
    parsed = _parse_molds(sheets["工模表"], usages, snapshot, product)
    return parsed, name, content, pack_name, pack_content
