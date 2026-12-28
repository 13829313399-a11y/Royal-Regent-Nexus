"""Shared decisions for saved inputs, draft calculations and direct output.

Keep calculation eligibility separate from permission and transaction checks.
An output-only freight confirmation never changes a saved section or a freeze.
"""
import json
from decimal import Decimal, InvalidOperation

from app.services.internal_quote_molding_costs import missing_molding_cost_reason


def json_object(value: str) -> dict[str, object]:
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def has_saved_input(section, *, draft=False) -> bool:
    # Initial flags, prefilled customer headers and default JustPlay components
    # are not evidence of a save. Preview may use explicitly submitted drafts.
    return bool(section and (draft or section.filled_at) and json_object(section.payload_json))


def pending_indonesia_freight(quote, sections) -> bool:
    if quote.module_version != "v4" or quote.region_code != "indonesia" or quote.final_release_status == "issued":
        return False
    sales = next((s for s in sections if s.department == "sales" and s.is_required), None)
    data = json_object(sales.payload_json) if sales else {}
    try:
        amount = Decimal(str(data.get("indonesia_freight_hkd")))
    except InvalidOperation:
        return True
    return not (amount.is_finite() and (amount > 0 or (amount == 0 and data.get("indonesia_freight_confirmed") is True)))


def section_problem(quote, section, formula_version, *, draft=False) -> str:
    reason = ""
    if not has_saved_input(section, draft=draft):
        reason = "尚未填写并保存"
    elif section.calculation_status != "valid":
        reason = {"stale": "计算已失效", "blocked": "计算待补全", "pending": "尚未计算"}.get(section.calculation_status, "计算未完成")
        if section.calculation_status == "blocked":
            calculation = json_object(section.calculation_json)
            messages = [str(item["message"]) for item in calculation.get("warnings", [])
                        if isinstance(item, dict) and item.get("severity") == "blocking" and item.get("message")]
            messages += [str(item["message"]) for item in calculation.get("validation_errors", [])
                         if isinstance(item, dict) and item.get("message")]
            if messages:
                reason = "；".join(dict.fromkeys(messages))
    elif section.dependency_status != "current":
        reason = "上游资料已变更，待重新计算"
    elif section.calculation_formula_version != formula_version:
        reason = "计算公式待更新"
    elif section.calculation_reference_snapshot_id != quote.reference_snapshot_id:
        reason = "参考价格快照待更新"
    return reason


def pricing_issues(quote, sections, formula_version, *, draft_codes=(), confirm_zero_freight=False):
    """Return at most one actionable problem per department, in dependency order."""
    direct = quote.module_version == "v4"
    if direct and quote.final_release_status == "issued":
        return []
    incomplete = []
    for section in sections:
        if not section.is_required or section.status == "not_applicable":
            continue
        reason = section_problem(quote, section, formula_version, draft=section.department in draft_codes)
        if reason:
            incomplete.append({"section_code": section.department, "section_name": section.department_name, "reason": reason})
    missing_molding = missing_molding_cost_reason(sections)
    if missing_molding and not any(row["section_code"] == "molding" for row in incomplete):
        incomplete.append({"section_code": "molding", "section_name": "啤机部", "reason": missing_molding})
    if (not confirm_zero_freight and pending_indonesia_freight(quote, sections)
            and not any(row["section_code"] == "sales" for row in incomplete)):
        incomplete.append({"section_code": "sales", "section_name": "业务部", "state": "freight",
                           "reason": "印尼运费待确认，免运费请填 0 并保存"})
    return incomplete


def baseline_sales_payload(incoming, destination, target, *, legacy, copy_tax):
    """Apply destination-owned fields after remapping the source attachment IDs."""
    protected = set()
    if not legacy and not copy_tax:
        protected.add("additional_tax_hkd")
    if target.module_version == "v4":
        # Includes customer identities, agreed prices, dates and conversion data.
        # An absent destination value must not silently inherit the source's.
        protected.add("customer_quote_fields")
    freight = {"indonesia_freight_hkd", "indonesia_freight_confirmed"}
    if target.region_code == "indonesia":
        protected.update(freight)
    else:
        for key in freight:
            incoming.pop(key, None)
    for key in protected:
        if key in destination:
            incoming[key] = destination[key]
        else:
            incoming.pop(key, None)
    return incoming
