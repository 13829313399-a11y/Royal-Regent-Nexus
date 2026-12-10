"""Presentation-only metadata for retained weekly schedule evidence."""
from app.services.carton_schedule_decisions import row_dates

FIELDS = ("order_type", "inspection_window", "customer_due_date", "schedule_section")
TEXT = {
    "order_type": "订单类型",
    "inspection_window": "验货期",
    "customer_due_date": "客户走货期",
    "schedule_section": "排期分区",
}
STANDARD_TABS = {"正单评审表", "接单表"}
ITEM_WARNING = "以下工作表未按 ITEM 识别："
ITEM_WARNING_END = "；本次只导入 ITEM 表，请核对这些表是否还有业务明细。"


def summary_object(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def summary_list(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, (list, tuple)) else ()


def source_kind(data):
    source = data.get("business_source")
    if "business_source" not in data:
        return ""
    if isinstance(source, dict) and source.get("system") == "CUSTOMER_ORDER_CENTER":
        kind = source.get("source_kind")
        if isinstance(kind, str) and kind in {"UPLOADED", "GENERATED"}:
            if all(isinstance(source[key], str) for key in ("received_at", "semantic_sha256") if key in source):
                return kind
    return "UNKNOWN"


def field_capability(data, row):
    engine = data.get("engine")
    mappings = data.get("field_mappings")
    if not isinstance(mappings, (list, tuple)):
        mappings = ()
    fields = next((m.get("fields") for m in mappings if isinstance(m, dict)
                   and m.get("sheet") == row.get("source_sheet")), None)
    item = engine == "unified-item-header-mapping" or (
        row.get("template") == "unified-item" and str(data.get("parser_version") or "").startswith("schedule-item-")
    )
    represented = {}
    for field in FIELDS:
        source_field = "source_" + field if field in ("inspection_window", "customer_due_date") else field
        raw = row.get(source_field)
        if engine == "excel-header-mapping" and field != "inspection_window" and field not in row:
            state = "NOT_COLLECTED"
        elif item and isinstance(fields, dict) and field != "schedule_section" and field not in fields and not raw:
            state = "COLUMN_NOT_FOUND"
        elif source_field in row and raw in (None, "") and (engine == "excel-header-mapping" or item and isinstance(fields, dict)):
            state = "EMPTY"
        elif raw not in (None, "") or row.get(field) not in (None, ""):
            state = "INVALID" if field in ("inspection_window", "customer_due_date") and not row_dates(row, field) else "AVAILABLE"
        else:
            state = "UNKNOWN"
        represented[field] = state
    return represented


def field_reason(field, state):
    name = TEXT[field]
    return {
        "NOT_COLLECTED": f"旧版导入未留存{name}，需核对或补导原表",
        "COLUMN_NOT_FOUND": f"原表未识别到{name}栏，需核对表头",
        "EMPTY": f"原表{name}未填",
        "INVALID": f"{name}需核对原文",
        "UNKNOWN": f"{name}来源证据不明，需核对原表",
    }.get(state, "")


def field_notes(states):
    return {field: text for field, state in states.items() if (text := field_reason(field, state))}


def batch_alerts(data):
    """Read-time correction. Never mutate the stored summary or its nested objects."""
    coverage = data.get("coverage_parse")
    warnings = data.get("warnings")
    warnings = list(warnings) if isinstance(warnings, (list, tuple)) else []
    if not isinstance(coverage, dict):
        return {"sheet_warning_count": 0, "warnings": warnings}
    original = coverage.get("unrecognized_sheets")
    unknown = list(original) if isinstance(original, (list, tuple)) else []
    mappings = data.get("field_mappings")
    item_proof = data.get("engine") == "unified-item-header-mapping" and isinstance(mappings, (list, tuple)) and any(
        isinstance(m, dict) and "item" in str(m.get("sheet") or "").casefold() and
        isinstance(m.get("fields"), dict) and "quantity" in m["fields"] for m in mappings
    )
    filtered = [name for name in unknown if not isinstance(name, str) or name.strip() not in STANDARD_TABS] if item_proof else unknown
    if filtered != unknown:
        combined = ITEM_WARNING + "、".join(str(name) for name in filtered) + ITEM_WARNING_END if filtered else None
        warnings = [w for w in warnings if not (isinstance(w, str) and w.startswith(ITEM_WARNING) and w.endswith(ITEM_WARNING_END))]
        if combined:
            warnings.append(combined)
    return {"coverage_parse": {**coverage, "unrecognized_sheets": filtered},
            "sheet_warning_count": len(filtered), "warnings": warnings}


def present_batch(data, *, rows=False):
    result = {**data, **batch_alerts(data)}
    for key in ("schedule_customer", "schedule_coverage", "business_source"):
        if key in result and not isinstance(result[key], dict):
            result.pop(key)
    if rows and isinstance(data.get("rows"), (list, tuple)):
        rows_with_evidence = []
        for row in data["rows"]:
            if isinstance(row, dict):
                states = field_capability(data, row)
                row = {**row, "field_capability": states, "field_notes": field_notes(states)}
            rows_with_evidence.append(row)
        result["rows"] = rows_with_evidence
    return result
