from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable


MANUAL_EDITABLE_FIELDS: dict[str, dict[str, str]] = {
    "po_no": {"label": "P/O#", "input_type": "text"},
    "so_no": {"label": "SO", "input_type": "text"},
    "reference_no": {"label": "EDU 生产单号", "input_type": "text"},
    "contract_no": {"label": "Contract No.", "input_type": "text"},
    "customer_country": {"label": "客名/国家", "input_type": "text"},
    "customer_name": {"label": "客户名称", "input_type": "text"},
    "country": {"label": "国家", "input_type": "text"},
    "product_no": {"label": "产品编号", "input_type": "text"},
    "product_name_zh": {"label": "中文名称", "input_type": "text"},
    "product_name_en": {"label": "产品名称", "input_type": "text"},
    "quantity": {"label": "数量", "input_type": "number"},
    "units_per_carton": {"label": "装箱数", "input_type": "number"},
    "edu_reservation_row": {"label": "EDU 备料行号（原 ITEM表）", "input_type": "text"},
    "buzzbee_item_lane": {"label": "ITEM 分类（子弹枪、水枪、套装、公仔）", "input_type": "text"},
    "carton_count": {"label": "箱数", "input_type": "number"},
    "standard": {"label": "国家标准", "input_type": "text"},
    "unit_price_hkd": {"label": "单价 HKD", "input_type": "number"},
    "amount_hkd": {"label": "金额 HKD", "input_type": "number"},
    "packaging": {"label": "包装", "input_type": "text"},
    "product_version": {"label": "版本", "input_type": "text"},
    "shipping_item": {"label": "出货货号", "input_type": "text"},
    "line_q": {"label": "行Q/验货日期", "input_type": "date"},
    "customer_q": {"label": "客Q/FCD", "input_type": "date"},
    "requested_ship_date": {"label": "客要求走货期", "input_type": "date"},
    # Customer-specific schedule fields that are not part of the 17-column preview.
    "inspection_result": {"label": "验货结果", "input_type": "text"},
    "inspection_date": {"label": "验货日期", "input_type": "date"},
    "fcd_date": {"label": "FCD期", "input_type": "date"},
    "po_ship_date": {"label": "走货期", "input_type": "date"},
    "date_code": {"label": "日期码", "input_type": "text"},
    "po_unit_prices": {"label": "各PO单价(HKD)，每行PO=单价", "input_type": "textarea"},
    "factory_price_hkd": {"label": "出厂价 HKD", "input_type": "number"},
    "outer_pack": {"label": "外箱装箱数", "input_type": "number"},
    "cartons": {"label": "箱数", "input_type": "number"},
    "customer_release_no": {"label": "客户 Release 号", "input_type": "text"},
    "merchandiser": {"label": "跟单", "input_type": "text"},
    "unit_price_usd": {"label": "订单单价 USD", "input_type": "number"},
    "factory_unit_price_hkd": {"label": "出厂价 HKD", "input_type": "number"},
    "contact": {"label": "联系人", "input_type": "text"},
    "item": {"label": "产品编号", "input_type": "text"},
    "item_no": {"label": "产品编号", "input_type": "text"},
    "product_name": {"label": "产品名称", "input_type": "text"},
    "description": {"label": "产品名称", "input_type": "text"},
    "po_number": {"label": "P/O#", "input_type": "text"},
    "customer_po": {"label": "客户 P/O#", "input_type": "text"},
    "customer": {"label": "客户名称", "input_type": "text"},
    "ship_date": {"label": "走货期", "input_type": "date"},
    "factory_commit_date": {"label": "FCD期", "input_type": "date"},
    "planned_inspection_date": {"label": "验货日期", "input_type": "date"},
    "case_pack": {"label": "装箱数", "input_type": "number"},
    "pack_qty": {"label": "装箱数", "input_type": "number"},
    "master_carton_qty": {"label": "装箱数", "input_type": "number"},
    "unit_price": {"label": "单价", "input_type": "number"},
}

PREVIEW_VALUE_FIELDS = frozenset({
    "po_no", "reference_no", "contract_no", "customer_country", "customer_name", "country",
    "product_no", "product_name_zh", "product_name_en", "quantity",
    "units_per_carton", "carton_count", "standard", "unit_price_hkd",
    "amount_hkd", "packaging", "line_q", "customer_q", "requested_ship_date", "product_version", "shipping_item", "date_code", "edu_reservation_row",
})
DUPLICATE_CONFIRMATION_CODES = frozenset({
    "duplicate_reference",
    "existing_order_line",
    "duplicate_batch_order_line",
    "duplicate_existing_order",
})


def _manual_field(issue: dict[str, Any]) -> str:
    field = str(issue.get("field") or "").strip()
    if field in MANUAL_EDITABLE_FIELDS:
        return field
    code = str(issue.get("code") or "").strip()
    if code.startswith("missing_"):
        candidate = code.removeprefix("missing_")
        if candidate in MANUAL_EDITABLE_FIELDS:
            return candidate
    message = str(issue.get("message") or "")
    message_fields = (
        ("验货日期已过，结果未登记", "inspection_result"),
        ("缺验货结果", "inspection_result"),
        ("缺验货日期", "inspection_date"),
        ("缺外箱装箱数", "outer_pack"),
        ("缺日期码", "date_code"),
    )
    return next((target for token, target in message_fields if token in message), "")


# Only known non-identity fields may be deferred. Unknown/classification/source
# errors do not become "missing information" merely because their code starts missing_.
OPTIONAL_INTAKE_FIELDS = frozenset(MANUAL_EDITABLE_FIELDS) - {
    "po_no", "so_no", "contract_no", "product_no", "quantity", "po_number",
    "customer_po", "item", "item_no", "edu_reservation_row",
}
INTAKE_FIELD_ALIASES = {
    "outer_pack": "units_per_carton", "case_pack": "units_per_carton",
    "pack_qty": "units_per_carton", "master_carton_qty": "units_per_carton",
    "cartons": "carton_count",
}


def pending_field_has_value(row: dict[str, Any], field: str) -> bool:
    value = row.get(field)
    if value is None or not str(value).strip():
        return False
    if field in {"units_per_carton", "outer_pack", "case_pack", "pack_qty", "master_carton_qty"}:
        try:
            number = Decimal(str(value))
            return number.is_finite() and number > 0
        except InvalidOperation:
            return False
    return True


def mark_pending_information(row: dict[str, Any]) -> None:
    """Keep identified optional gaps visible without requiring a waiver."""
    is_parent = row.get("row_role") == "parent"
    cleaned = []
    for issue in row.get("issues", []):
        field = str(issue.get("field") or "")
        field = INTAKE_FIELD_ALIASES.get(field, field)
        if row.get("_huakang_customer"):
            field = {"factory_commit_date": "requested_ship_date", "planned_inspection_date": "line_q"}.get(field, field)
        code = str(issue.get("code") or "")
        if (code.startswith("missing_") and field in OPTIONAL_INTAKE_FIELDS
                and not issue.get("requires_source_correction")):
            # A present but invalid packing value is not missing information.
            # It must be corrected rather than exported as a negative/nonfinite pack.
            if (field == "units_per_carton" and row.get(field) is not None and str(row[field]).strip()
                    and not pending_field_has_value(row, field)):
                issue.update(severity="blocked", pending_information=False, field=field,
                             requires_manual_correction=True,
                             message="装箱数必须为有效正数，请核对并更正；不能将无效数值作为暂缺放行。")
                cleaned.append(issue)
                continue
            # A unique, supported historical mapping may have filled the gap.
            if pending_field_has_value(row, field):
                continue
            issue.update(severity="warning", pending_information=True, field=field,
                         can_skip=True, skip_label="")
            # Dickie's PO-by-PO prices are edited by its dedicated writer;
            # replacing that control with a single mean price loses PO evidence.
            specialized_editor = (not is_parent and issue.get("can_edit")
                                  and issue.get("edit_field") == "po_unit_prices")
            if not specialized_editor:
                meta = MANUAL_EDITABLE_FIELDS[field]
                editable = not is_parent and field in PREVIEW_VALUE_FIELDS
                issue.update(can_edit=editable, edit_field=field if editable else "", edit_label=meta["label"] if editable else "",
                             edit_input_type=meta["input_type"])
        cleaned.append(issue)
    if not is_parent and not str(row.get("requested_ship_date") or "").strip() and not any(
        issue.get("field") == "requested_ship_date" for issue in cleaned
    ):
        cleaned.append({"code": "missing_requested_ship_date", "field": "requested_ship_date",
            "severity": "warning", "pending_information": True,
            "message": "客要求走货期待补，可先保存或生成排期；确认货期后再发送订单。",
            "can_skip": True, "skip_key": "", "skip_label": "", "can_edit": True,
            "edit_field": "requested_ship_date", "edit_label": "客要求走货期", "edit_input_type": "date"})
    row["issues"] = cleaned


def decorate_manual_resolution_policy(preview: dict[str, Any]) -> dict[str, Any]:
    """Keep business findings visible without requiring a waiver to save/export.

    File validity, authorization and source fingerprints are separate checks.
    No reminder is automatically recorded as reviewed or corrected.
    """
    from .customer_order_prices import apply_reference
    apply_reference(preview)
    for row in preview.get("rows", []):
        for issue in row.get("issues", []):
            # Warning-only issues also cross the typed preview API boundary.
            issue.setdefault("skip_label", "")
            if not issue.get("skip_key"):
                issue["skip_key"] = "|".join((
                    str(row.get("id") or "row"),
                    str(issue.get("code") or "issue"),
                    str(issue.get("field") or "row"),
                ))
            issue.setdefault("can_edit", False)
            issue.setdefault("edit_field", "")
            issue.setdefault("edit_label", "")
            issue.setdefault("edit_input_type", "text")
            if issue.get("code") in {"existing_quantity_conflict", "quantity_conflict", "price_amount_conflict", "invalid_quantity"}:
                issue["requires_source_correction"] = True
            # Caixing parent rows are calculated summaries and have no physical
            # output row of their own. They may be confirmed, but presenting an
            # edit box would falsely imply that the entered value is exported.
            field = "" if row.get("row_role") == "parent" else _manual_field(issue)
            if (field and not issue.get("requires_source_correction") and not issue.get("can_edit")
                    and not row.get("_edu_existing_order") and issue.get("code") not in DUPLICATE_CONFIRMATION_CODES):
                meta = MANUAL_EDITABLE_FIELDS[field]
                issue.update({
                    "can_edit": True,
                    "edit_field": field,
                    "edit_label": meta["label"],
                    "edit_input_type": meta["input_type"],
                })
            if issue.get("can_edit") and issue.get("edit_field"):
                value = row.get(issue["edit_field"])
                issue["edit_value"] = str(value) if value is not None else ""
            if issue.get("severity") in {"blocked", "confirmation"}:
                issue.setdefault("source_severity", issue["severity"])
                issue["severity"] = "warning"
            issue["can_skip"] = True  # Accept optional acknowledgements from older clients.
            issue["skip_label"] = "已查看提醒（可选）"
            message = str(issue.get("message") or "")
            for old, new in (
                ("按修改/补单阻断", "请留意是否为修改/补单；保留本次原始明细"),
                ("不能作为新单导入", "本次明细另行保留，不覆盖已有订单"),
                ("当前不能放行", "请留意"),
                ("仍有阻断项", "资料提醒"),
                ("必须补齐", "资料待补"),
                ("不能将无效数值作为暂缺放行。", "原值保留供核对，不影响保存或生成。"),
            ):
                message = message.replace(old, new)
            issue["message"] = message
        row["status"] = "warning" if row.get("issues") else "valid"
        row["status_label"] = "有提醒" if row.get("issues") else "可导出"
    rows = [row for row in preview.get("rows", []) if row.get("row_role") != "parent"]
    preview.setdefault("summary", {}).update(total=len(rows),
        valid=sum(row["status"] == "valid" for row in rows),
        warning=sum(row["status"] == "warning" for row in rows), blocked=0)
    preview["confirmation_count"] = 0
    return preview


def coerce_manual_value(field: str, value: str) -> Any:
    meta = MANUAL_EDITABLE_FIELDS[field]
    normalized = value.strip()
    if field == "buzzbee_item_lane":
        from .customer_order_huaxing_unified import BUZZBEE_SHEETS
        name = normalized if normalized.startswith("ITEM表-") else "ITEM表-" + normalized
        if name not in BUZZBEE_SHEETS:
            raise ValueError("ITEM 分类请选择子弹枪、水枪、套装或公仔")
        return name
    if meta["input_type"] == "number":
        try:
            number = Decimal(normalized.replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"{meta['label']}必须是有效数字") from exc
        if field in {"units_per_carton", "outer_pack", "case_pack", "pack_qty", "master_carton_qty"} and number.is_finite() and number <= 0:
            raise ValueError(f"{meta['label']}必须大于零；暂缺时可保持空白")
        if not number.is_finite() or number < 0:
            raise ValueError(f"{meta['label']}不能是负数或无效数字")
        return int(number) if number == number.to_integral_value() else number
    if meta["input_type"] == "date":
        try:
            return date.fromisoformat(normalized).isoformat()
        except ValueError as exc:
            raise ValueError(f"{meta['label']}必须是 YYYY-MM-DD 日期") from exc
    return normalized


def apply_overrides_to_preview(
    preview: dict[str, Any],
    overrides: Iterable[dict[str, str]],
) -> dict[str, Any]:
    overrides = list(overrides)
    rows = {str(row.get("id") or ""): row for row in preview.get("rows", [])}
    edited_by_row: dict[str, set[str]] = {}
    for override in overrides:
        row = rows.get(override["row_id"])
        if row is None:
            continue
        field = override["field"]
        value = override["value"]
        edited_by_row.setdefault(override["row_id"], set()).add(field)
        editable_usd = field == "unit_price_usd" and (
            row.get("_huaxing_customer") in {"shushupapa", "disney"}
            or field in row.get("_schedule_price_fields", ())
        )
        if field in PREVIEW_VALUE_FIELDS or editable_usd:
            row[field] = value
        for issue in row.get("issues", []):
            if (issue.get("requires_manual_correction") and issue.get("can_edit")
                    and issue.get("skip_key") == override.get("issue_key")
                    and issue.get("edit_field") == field and str(value).strip()):
                coerce_manual_value(field, value)
                issue["_manual_correction_applied"] = True
        export_record = row.get("_export_record")
        if isinstance(export_record, dict) and field in export_record:
            export_record[field] = coerce_manual_value(field, value)
    if edited_by_row:
        from .customer_order_schedule_prices import invalidate_edited_schedule_prices
        for row_id, fields in edited_by_row.items():
            invalidate_edited_schedule_prices(rows[row_id], fields)
    from .customer_order_prices import apply_reference
    apply_reference(preview, reset=True, overrides=overrides)
    return preview


def apply_overrides_to_records(
    records: list[dict[str, Any]],
    row_ids: list[str],
    overrides: Iterable[dict[str, str]],
    *,
    field_aliases: dict[str, str] | None = None,
) -> None:
    record_by_row = {
        row_id: record for row_id, record in zip(row_ids, records, strict=True)
    }
    aliases = field_aliases or {}
    for override in overrides:
        record = record_by_row.get(override["row_id"])
        if record is None:
            continue
        field = override["field"]
        record[aliases.get(field, field)] = coerce_manual_value(field, override["value"])
