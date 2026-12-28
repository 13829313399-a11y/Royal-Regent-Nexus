"""Mold requirements and machine capability are independent facts."""

import re
from functools import lru_cache

REQUIRED = "需要抽芯"
NOT_REQUIRED = "无需抽芯"
UNKNOWN = "尚未确认"
OPTIONS = (REQUIRED, NOT_REQUIRED, UNKNOWN)

# Parse the compact annotations used by the Huaxing catalog. Negative or
# ambiguous free text must never be promoted to a confirmed capability.
_MARK = re.compile(
    r"^(\d+(?:\.\d+)?A)(?:(?:模小长/|模小长/电热\+|两边|双\+?)?抽芯模?)$"
)


def marked_rating(value):
    return _MARK.fullmatch(re.sub(r"\s+", "", str(value)).upper().replace("Ａ", "A"))


def rating_code(value):
    mark = marked_rating(value)
    return mark[1] if mark else value


@lru_cache(maxsize=1000)
def size(value):
    """Parse an A rating, never a tonnage, range or a machine number."""
    raw = str(value or "").strip().upper().replace("Ａ", "A")
    match = re.fullmatch(
        r"(\d{1,4}(?:\.\d{1,2})?)\s*A(?:\s+\d+\s*T)?", rating_code(raw)
    )
    return float(match[1]) if match and float(match[1]) > 0 else None


def normalized_size(value):
    capacity = size(value)
    return f"{capacity:g}A" if capacity else ""


def master_view(data):
    fields = data.get("fields", {})
    ratings = fields.get("rating", [])
    marked = [str(x) for x in ratings if marked_rating(x)]
    evidence = []
    assigned = fields.get("coreRequirement", [])
    if len(assigned) == 1 and assigned[0] in OPTIONS:
        need = assigned[0]
        evidence.append(data.get("coreSource") or "工模资料")
    elif marked and len(marked) == len(ratings):
        need = REQUIRED
    else:
        need = UNKNOWN
    if marked:
        evidence.append("机安原文 " + " / ".join(marked))
    return {
        **data,
        "coreRequirement": need,
        "coreEvidence": " · ".join(evidence),
    }


def apply_requirement(row, source):
    """Keep positive legacy evidence and the sending plant's requirement.
    A historic unchecked checkbox did not establish that the mold needed no core pull.
    """
    info = master_view(source)
    need = info["coreRequirement"]
    evidence = info["coreEvidence"]
    if row.get("needsCore") is True:
        need, evidence = REQUIRED, "原订单明确登记需要抽芯"
    elif row.get("loanCore") == REQUIRED:
        need, evidence = REQUIRED, "接模资料要求抽芯"
    elif row.get("loanCore") == NOT_REQUIRED and need == UNKNOWN and not evidence:
        need, evidence = NOT_REQUIRED, "接模资料确认无需抽芯"
    elif marked_rating(row.get("rating")) and not source.get("fields", {}).get(
        "coreRequirement"
    ):
        need, evidence = REQUIRED, "原单机安 " + row["rating"]
    row.update(coreRequirement=need, coreEvidence=evidence)


def restriction(row, machine):
    """Return a hard incompatibility or a missing confirmation, never an approval."""
    need = (
        REQUIRED
        if row.get("needsCore") is True
        else row.get("coreRequirement", UNKNOWN)
    )
    capable = machine.get("core")
    if need == NOT_REQUIRED or capable is True:
        return "", ""
    if capable is False:
        if need == REQUIRED:
            return "工模需要抽芯，机台无抽芯功能", ""
        return "", "机台无抽芯功能，请确认工模是否需要抽芯"
    if need == REQUIRED:
        return "", "工模需要抽芯，请核实机台抽芯能力"
    return "", "请核实工模抽芯要求或机台抽芯能力"
