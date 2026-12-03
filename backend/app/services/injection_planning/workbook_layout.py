"""Huaxing worksheet roles. Layout evidence and site approval have separate lifetimes."""

import re
from dataclasses import dataclass
from decimal import Decimal
from string import ascii_uppercase

OLD_SAMPLE = "08bc1b18c872c56342e16181f93a036d132e474d78e72045010d730c23658644"
NOV_SAMPLE = "7e85b2198fa8e04a0a69abf63b3036573e2288a8dcf29814ef24f1a41da7ed33"

ALIASES = {
    "机号": "machine",
    "工模": "mold",
    "模号": "mold",
    "单号": "order",
    "货号": "product",
    "名称": "name",
    "数量(套)": "sets",
    "数量（套）": "sets",
    "订单数": "shots",
    "已啤数": "cumulative",
    "欠数": "balance",
    "交货完成期": "internal_due",
    "备注": "note",
    "计划目标": "daily_target",
    "计划日目标": "daily_target",
    "夹具": "gripper",
}


@dataclass(frozen=True)
class PlanLayout:
    key: str
    columns: dict
    shift_start: str
    cost: frozenset
    safe: frozenset

    def matches(self, labels):
        return all(
            labels.get(self.columns[field]) in names
            for field, names in (
                ("mold", ("工模", "模号")),
                ("order", ("单号", "订单号")),
                ("cumulative", ("已啤数",)),
            )
        ) and (
            self is V1
            or all(
                labels.get(self.columns[field]) == name
                for field, name in (
                    ("arm_process", "单双臂"),
                    ("shots", "订单数"),
                    ("balance", "欠数"),
                )
            )
        )

    def mapping(self, labels):
        mapping = {
            col: ALIASES[label] for col, label in labels.items() if label in ALIASES
        }
        if self is V2:
            # Duplicate Chinese labels refer to different roles in these positions.
            for field, names in V2_HEADERS.items():
                col = self.columns[field]
                label = "".join(labels.get(col, "").split())
                if label in names:
                    mapping[col] = field
            if labels.get("J") == "订单号":
                mapping["J"] = "order"
        return mapping


def public_columns(last, restricted):
    # Only used for byte-verified source layouts. Unknown files use approved roles.
    fixed = list(ascii_uppercase) + ["A" + col for col in ascii_uppercase]
    return frozenset(fixed[: fixed.index(last) + 1]).difference(restricted)


V1 = PlanLayout(
    "huaxing-plan-v1",
    {
        "machine": "B",
        "mold": "G",
        "name": "H",
        "order": "I",
        "product": "J",
        "sets": "K",
        "shots": "L",
        "cumulative": "M",
        "balance": "N",
        "daily_target": "O",
        "process_note": "AS",
        "release": "AR",
        "minimum_a": "F",
        "price": "W",
        "setup": "AE",
        "finish": "AH",
        "stock": "AJ",
        "slack": "AK",
    },
    "BA",
    frozenset(("W", "X")),
    public_columns("AX", {"C", "W", "X", "Y"}),
)
V2 = PlanLayout(
    "huaxing-plan-v2",
    {
        "machine": "B",
        "mold": "H",
        "name": "I",
        "order": "J",
        "product": "K",
        "sets": "L",
        "shots": "M",
        "cumulative": "N",
        "balance": "O",
        "daily_target": "P",
        "process_note": "AT",
        "release": "AS",
        "minimum_a": "F",
        "price": "X",
        "setup": "AF",
        "finish": "AI",
        "stock": "AK",
        "slack": "AL",
        "arm_process": "G",
        "note": "E",
        "internal_due": "AC",
        "gripper": "AW",
    },
    "BB",
    frozenset(("X", "Y")),
    public_columns("AY", {"C", "X", "Y", "Z"}),
)
V2_HEADERS = {
    "arm_process": ("单双臂",),
    "process_note": ("备注",),
    "minimum_a": ("机型",),
    "internal_due": ("交货完成期",),
    "gripper": ("夹具",),
    "note": ("备注",),
}

FORECAST_HEADERS = {
    "setup": ("转模/色时间",),
    "finish": ("计划完成期",),
    "stock": ("入库期",),
    "slack": ("交期差",),
}


# Evidence tied to these exact original bytes. Only V1 has a previously approved boundary.
SAMPLE_REGIONS = {
    OLD_SAMPLE: {"scheduled": [4, 272]},
    NOV_SAMPLE: {"scheduled": [4, 421], "waiting": [428, 484]},
}


def source_matches_factory(factory, fingerprint):
    return factory == "huaxing" or fingerprint not in SAMPLE_REGIONS


def layout_for(coverage):
    # Pre-versioned P1 batches were parsed only against the original V1 layout.
    meta = coverage.get("layout")
    if meta is None:
        return None if coverage.get("sha256") == NOV_SAMPLE else V1
    return {V1.key: V1, V2.key: V2}.get(meta.get("profile_key"))


def plan_sheet(coverage):
    return coverage.get("layout", {}).get("plan_sheet", "计划表")


def reviewed_source(coverage):
    expected = {OLD_SAMPLE: V1, NOV_SAMPLE: V2}.get(coverage.get("sha256"))
    return expected is not None and layout_for(coverage) is expected


def allowed_end(coverage, end):
    layout = layout_for(coverage)
    sheet = plan_sheet(coverage)
    if not layout or not sheet or sheet not in coverage.get("sheets", {}):
        return False
    region = SAMPLE_REGIONS.get(coverage.get("sha256"))
    if region:
        return end == region["scheduled"][1]
    suggestion = coverage.get("regions", {})
    if suggestion.get("waiting") and end != suggestion["scheduled"][1]:
        return False
    return (
        (coverage.get("layout", {}).get("header_row") or 3)
        < end
        <= min(4096, coverage["sheets"][sheet].get("last_xml_row", 0))
    )


def machine_amps(value):
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[AaＡａ](?:\b|\s|$)", value)
    return Decimal(match[1]) if match else None
