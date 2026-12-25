"""Product-scoped JustPlay identities shared by imports and image attachments."""
import json
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import select

from app.models.internal_quote import InternalQuoteSection

COMPONENT_IMAGE_PREFIX = "component-image:"


def quote_components(db, quote) -> list[dict]:
    if quote.factory_id != "huakang-b" or "".join(c for c in quote.customer.lower() if c.isalnum()) != "justplay":
        return []
    section = db.scalar(select(InternalQuoteSection).where(
        InternalQuoteSection.quote_id == quote.id, InternalQuoteSection.department == "sales",
    ))
    payload = json.loads(section.payload_json or "{}") if section else {}
    return payload.get("pricing_components", []) if payload.get("pricing_mode") == "component" else []


def _validate_markup(previous, incoming, label):
    if incoming in (None, ""):
        if previous not in (None, ""):
            raise HTTPException(409, f"{label}已设置独立倍率，请重新读取后保留或修改倍率")
        return  # Legacy rows without explicit prices still follow the selected MOQ.
    try:
        value = Decimal(str(incoming))
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or not Decimal("0.01") <= value <= Decimal("9.99"):
        raise HTTPException(400, f"{label}倍率必须在 0.01 至 9.99 之间")


def validate_component_change(quote, previous: dict, incoming: dict) -> None:
    """Validate the complete identity list, even on a price-only or whole-product save."""
    was_component = previous.get("pricing_mode") == "component"
    if not was_component and incoming.get("pricing_mode") != "component":
        return
    existing = previous.get("pricing_components") if was_component else []
    rows = incoming.get("pricing_components")
    if not isinstance(existing, list) or (was_component and not existing):
        raise HTTPException(409, "原报价分项资料不完整，请先核对原有分项")
    if incoming.get("pricing_mode") != "component" or not isinstance(rows, list) or len(rows) < len(existing):
        raise HTTPException(409, "不能移除原报价分项或切换计价方式，请重新读取后再保存")
    if not 1 <= len(rows) <= 50:
        raise HTTPException(400, "每款必须保留主体，最多添加 49 个配件")
    if was_component and len(rows) > len(existing):
        if quote.factory_id != "huakang-b" or "".join(c for c in quote.customer.lower() if c.isalnum()) != "justplay":
            raise HTTPException(400, "只有华康B JustPlay 报价可添加配件")
        if quote.status not in {"drafting", "rejected"}:
            raise HTTPException(409, "仅可在可编辑草稿中添加配件")
    ids, names = set(), set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise HTTPException(400, "配件资料无效")
        key, name = row.get("id"), row.get("name")
        if not isinstance(key, str) or not key.strip() or key != key.strip() or key.casefold() in ids:
            raise HTTPException(400, "配件标识无效或重复")
        if index < len(existing):
            if not isinstance(existing[index], dict) or key != existing[index].get("id"):
                raise HTTPException(409, "原有分项标识和顺序不能修改，请重新读取后再保存")
        elif was_component and not re.fullmatch(r"component-[0-9]{2,3}", key):
            raise HTTPException(400, "新增配件标识无效")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64 or name.strip().casefold() in names:
            raise HTTPException(400, "配件名称不能为空、重复或超过 64 个字符")
        old = existing[index] if index < len(existing) else {}
        _validate_markup(old.get("markup_x"), row.get("markup_x"), name.strip())
        ids.add(key.casefold())
        names.add(name.strip().casefold())

    def packaging_markup(data):
        shipping = data.get("shipping")
        return shipping.get("packaging_markup_x") if isinstance(shipping, dict) else None

    _validate_markup(packaging_markup(previous), packaging_markup(incoming), "业务部包装")


def component_image_department(component_id: str) -> str:
    department = COMPONENT_IMAGE_PREFIX + component_id
    if not component_id or len(department) > 64:
        raise HTTPException(400, "分项标识无效")
    return department


def import_assignment_rows(import_type: str, fragment: dict) -> list[dict]:
    field = {"mold": "molds", "painting": "rows"}.get(import_type)
    if not field:
        return []
    return [
        {"key": f"{field}:{index}", "label": str(row.get("item") or row.get("name") or row.get("chinese_name") or row.get("part_name") or row.get("mold_no") or f"明细 {index + 1}"),
         "source_row": row.get("source_row", ""), "mold_no": row.get("mold_no", "")}
        for index, row in enumerate(fragment.get(field, [])) if isinstance(row, dict)
    ]


def apply_import_assignments(import_type: str, fragment: dict, assignments: dict[str, str], components: list[dict]) -> dict:
    rows = import_assignment_rows(import_type, fragment)
    expected = {row["key"] for row in rows}
    valid_ids = {str(c["id"]) for c in components}
    if set(assignments) != expected:
        raise HTTPException(400, "请给每条映射明细选择应用分项或不采用")
    if any(value != "__skip__" and value not in valid_ids for value in assignments.values()):
        raise HTTPException(400, "映射分项不属于当前产品，请重新选择")
    result = deepcopy(fragment)
    field = "molds" if import_type == "mold" else "rows"
    selected = []
    for index, row in enumerate(result.get(field, [])):
        component_id = assignments[f"{field}:{index}"]
        if component_id != "__skip__":
            row["pricing_component_id"] = component_id
            selected.append(row)
    if not selected:
        raise HTTPException(400, "至少选择一条需要采用的映射明细")
    result[field] = selected
    return result
