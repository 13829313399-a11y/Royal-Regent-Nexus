"""Product-scoped JustPlay identities shared by imports and image attachments."""
import json
import re
from copy import deepcopy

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


def validate_component_append(quote, previous: dict, incoming: dict) -> None:
    """Existing JustPlay component IDs also own department rows and image attachments."""
    if previous.get("pricing_mode") != "component":
        return
    existing = previous.get("pricing_components", [])
    rows = incoming.get("pricing_components", [])
    if not isinstance(existing, list) or not isinstance(rows, list) or len(rows) <= len(existing):
        return
    if quote.factory_id != "huakang-b" or "".join(c for c in quote.customer.lower() if c.isalnum()) != "justplay":
        raise HTTPException(400, "只有华康B JustPlay 报价可添加配件")
    if quote.status not in {"drafting", "rejected"}:
        raise HTTPException(409, "仅可在可编辑草稿中添加配件")
    if len(rows) > 50 or incoming.get("pricing_mode") != "component" or not existing:
        raise HTTPException(400, "每款必须保留主体，最多添加 49 个配件")
    ids, names = set(), set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise HTTPException(400, "配件资料无效")
        key, name = row.get("id"), row.get("name")
        if not isinstance(key, str) or not key.strip() or key.strip().casefold() in ids:
            raise HTTPException(400, "配件标识无效或重复")
        if index < len(existing):
            if not isinstance(existing[index], dict) or key != existing[index].get("id"):
                raise HTTPException(409, "原有配件已变更，请重新读取后再添加")
        elif not re.fullmatch(r"component-[0-9]{2,3}", key):
            raise HTTPException(400, "新增配件标识无效")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64 or name.strip().casefold() in names:
            raise HTTPException(400, "配件名称不能为空、重复或超过 64 个字符")
        ids.add(key.strip().casefold())
        names.add(name.strip().casefold())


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
