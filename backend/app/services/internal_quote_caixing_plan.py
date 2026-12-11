"""Check automatic Tool Plan source fields while the molding quote is still editable."""
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _catalog():
    return json.loads((Path(__file__).resolve().parents[3] / "shared/caixingToolMaterials.json").read_text(encoding="utf-8"))


def _token(value):
    return "".join(unicodedata.normalize("NFKC", str(value or "")).upper().split())


def _number(value):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else Decimal(0)
    except (InvalidOperation, ValueError):
        return Decimal(0)


def retain_caixing_import_prices(imported, previous):
    """Bind saved prices by mold number, disambiguating repeated numbers by name."""
    def name(row):
        return _token(row.get("item") or row.get("chinese_name"))

    def mold_key(row):
        number = _token(row.get("mold_no"))
        return ("number", number) if number else ("name", name(row))

    def group(rows, key):
        groups = {}
        for row in rows:
            if isinstance(row, dict):
                groups.setdefault(key(row), []).append(row)
        return groups

    def manual(row):
        mode = row.get("caixing_mold_price_mode")
        return mode == "manual" or (mode is None and _number(row.get("caixing_customer_mold_cost_hkd")) > 0)

    def retain(target, source):
        if manual(source):
            target.update(caixing_mold_price_mode="manual", caixing_customer_mold_cost_hkd=source["caixing_customer_mold_cost_hkd"])
        for field in ("mold_id", "caixing_tool_plan_ref"):
            if source.get(field):
                target[field] = source[field]

    old_groups = group(previous, mold_key)
    for key, new_rows in group(imported, mold_key).items():
        old_rows = old_groups.get(key, [])
        if not old_rows or not key[1]:
            continue
        if len(new_rows) == len(old_rows) == 1:
            retain(new_rows[0], old_rows[0])
            continue
        old_names, new_names = group(old_rows, name), group(new_rows, name)
        paired = {n for n in new_names if n and len(new_names[n]) == len(old_names.get(n, [])) == 1}
        for n in paired:
            retain(new_names[n][0], old_names[n][0])
        if any(name(row) not in paired for row in new_rows) and any(
            name(row) not in paired and (manual(row) or row.get("caixing_tool_plan_ref")) for row in old_rows
        ):
            raise ValueError(f"模具 {key[1]} 的原报客资料无法唯一匹配，请先区分模号或模具名称后再导入。")


def _count(value):
    match = re.fullmatch(r"(?:1出)?(\d+(?:\.\d+)?)", _token(value))
    return _number(match[1]) if match else 0


def caixing_plan_issue(template, payload, breakdown):
    if template not in {"plastic", "plush"} or payload.get("caixing_tool_plan_rows"):
        return ""
    catalog = _catalog()
    labels = catalog[template]
    costs = [row for row in breakdown if row.get("kind") in {"injection", "blow"}]
    entries = []
    machines = set()
    for process, rows in (("IN", payload.get("injection_lines", [])), ("BL", payload.get("blow_lines", []))):
        for row in rows:
            ref = len(entries) + 1
            if process == "IN":
                up, cavities, target = _number(row.get("sets")), _count(row.get("cavity")), _number(row.get("target_output"))
            else:
                up = cavities = _count(row.get("output_count"))
                target = _number(row.get("daily_capacity"))
            if up <= 0 or target <= 0:
                target_label = "目标数" if process == "IN" else "22 小时成品件数"
                return f"彩星 Tool Plan 第 {ref} 行请补齐每啤出数及{target_label}。"
            if cavities <= 0:
                return f"彩星 Tool Plan 第 {ref} 行请填写出模数。"
            if not str(row.get("item") or "").strip():
                return f"彩星 Tool Plan 第 {ref} 行请填写零件名称。"
            if _number(row.get("quantity", 1)) <= 0:
                return f"彩星 Tool Plan 第 {ref} 行成品用量须大于 0。"
            if _number(row.get("net_weight_g" if process == "IN" else "estimated_weight_g")) <= 0:
                return f"彩星 Tool Plan 第 {ref} 行净重须大于 0。"
            if process == "IN":
                machine = _token(row.get("machine_code"))
                if not machine:
                    return f"彩星 Tool Plan 第 {ref} 行请选择啤机机型。"
                if machine in {"IN", "BL", "CP", "DC", "RC"}:
                    return f"彩星 Tool Plan 第 {ref} 行机型与客表工艺编号重复。"
                sizes = re.fullmatch(r"(\d+(?:\.\d+)?)A?(?:[-–—~至](\d+(?:\.\d+)?)A?)?", machine)
                machines.add(min(Decimal(n) for n in sizes.groups() if n) if sizes else machine)
            material, grade = _token(row.get("material")), _token(row.get("grade"))
            family = catalog["aliases"].get(material, material)
            candidates = [i for i, label in enumerate(labels, 1) if label and _token(label) == family]
            price = _number(costs[ref - 1].get("material_price_hkd_lb")) if ref <= len(costs) else None
            entries.append((not candidates, family, grade, ref, material, candidates, price, row))
    if len(machines) > 10:
        return "彩星本单啤机规格超过模板可容纳的 10 种。"
    if len(entries) > (100 if template == "plastic" else 51):
        return "彩星 Tool Plan 行数超过本单客户模板容量。"
    reserved = {code for *_, candidates, _price, _row in entries for code in candidates}
    used = {}
    for _, family, grade, ref, material, candidates, price, row in sorted(entries, key=lambda entry: entry[:4]):
        def label_for(code, alternate):
            return labels[candidates[0] - 1 if alternate else code - 1] or str(row.get("material") or "").strip()

        def available(code, alternate=False):
            return code not in used or used[code] == (price, label_for(code, alternate))

        options = [code for code in candidates or range(1, 15) if available(code)]
        alternate = bool(candidates) and not options
        if alternate:
            options = [code for code in range(1, 15) if code not in reserved and available(code, True)]
        if candidates and len(options) == 1 and not alternate:
            code = options[0]
        else:
            choice = row.get("caixing_material_choice") or {}
            code = choice.get("code") if isinstance(choice, dict) else None
            if code not in options or choice.get("template") != template or choice.get("material") != material or choice.get("grade") != grade:
                if material == "PVC" and grade == "普通本白" and 2 in options:
                    code = 2
                else:
                    return f"请在啤机部为彩星 Tool Plan 第 {ref} 行「{row.get('material', '')}」选择客表材料编号。"
        used[code] = (price, label_for(code, alternate))
    return ""
