from datetime import date, time
from decimal import Decimal
from typing import Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Kind = Literal[
    "settings",
    "workshop",
    "machine",
    "mold_definition",
    "mold_instance",
    "process",
    "demand",
    "customer_warehouse",
    "calendar",
    "shift",
    "price_rule",
]
Status = Literal["review_required", "confirmed", "inactive"]


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


class Command(Strict):
    operation_id: str = Field(min_length=1, max_length=96)
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=600)


class Quantity(Strict):
    value: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=5)
    unit: str = Field(min_length=1, max_length=24)
    state: Literal["review_required", "confirmed", "not_applicable"] = "review_required"
    evidence: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def verified(self):
        if self.state == "confirmed" and (self.value is None or not self.evidence):
            raise ValueError("确认数值需要数值、单位及依据")
        return self


class Output(Strict):
    code: str = Field(min_length=1, max_length=96)
    per_shot: int = Field(gt=0)
    per_set: int = Field(gt=0)


class ShiftWindow(Strict):
    label: Literal["白班", "夜班"]
    start: time
    end: time


class CapacityStandard(Strict):
    machine_a: Decimal = Field(gt=0, max_digits=12, decimal_places=4)
    shots_per_day: int = Field(gt=0, le=2147483647)
    evidence: str = Field(min_length=1, max_length=300)


class Fields(Strict):
    name: str = Field(min_length=1, max_length=180)
    asset_id: str | None = Field(None, min_length=1, max_length=160)
    material: str | None = Field(None, max_length=180)
    materials: list[str] = Field(default_factory=list, max_length=80)
    machine_type: str | None = Field(None, max_length=120)
    automation: str | None = Field(None, max_length=80)
    robot_arm: str | None = Field(None, max_length=80)
    machine_state: Literal["unknown", "available", "unavailable"] = "unknown"
    process_mode: Literal["standard", "blocked_cavity", "runner_transfer"] | None = None
    color: str | None = Field(None, max_length=80)
    mix: str | None = Field(None, max_length=150)
    quantities: dict[str, Quantity] = Field(default_factory=dict, max_length=32)
    outputs: list[Output] = Field(default_factory=list, max_length=100)
    capacity_standards: list[CapacityStandard] = Field(
        default_factory=list, max_length=150
    )
    runner_limit: Decimal | None = Field(
        None, ge=0, le=1, max_digits=8, decimal_places=6
    )
    order_no: str | None = Field(None, max_length=180)
    order_date: date | None = None
    final_due: date | None = None
    pigment: str | None = Field(None, max_length=120)
    runner_ratio: Decimal | None = Field(
        None, ge=0, le=1, max_digits=8, decimal_places=6
    )
    sample_required: bool | None = None
    trial_required: bool | None = None
    special_capabilities: list[str] | None = Field(None, max_length=80)
    special_requirements: list[str] | None = Field(None, max_length=80)
    setup_origin: Literal["empty", "installed"] | None = None
    injection_material: str | None = Field(None, max_length=180)
    setup_spec: str | None = Field(None, max_length=80)
    require_dual_arm: bool | None = None
    single_arm_approved: bool | None = None
    requires_spray: bool | None = None
    part_family: str | None = Field(None, min_length=1, max_length=120)
    dispatch_note: str | None = Field(None, max_length=400)
    shift_teams: list[str] | None = Field(None, max_length=32)
    shift_windows: list[ShiftWindow] = Field(default_factory=list, max_length=2)
    closed_days: list[date] = Field(default_factory=list, max_length=730)
    timezone: Literal["Asia/Shanghai"] | None = None
    quality_release: str | None = Field(None, max_length=240)
    warehouse: str | None = Field(None, max_length=120)
    customer: str | None = Field(None, max_length=120)
    due: date | None = None
    product: str | None = Field(None, max_length=120)
    source_identity: str | None = Field(None, max_length=180)
    identity_evidence: str | None = Field(None, max_length=300)
    references: dict[str, str] = Field(default_factory=dict, max_length=16)
    notes: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def known_measures(self):
        units = {
            "tonnage": "t",
            "machine_a": "A",
            "target_machine_a": "A",
            "minimum_a": "A",
            "effective_injection": "g",
            "width": "mm",
            "length": "mm",
            "height": "mm",
            "weight": "kg",
            "max_width": "mm",
            "target": "啤/24h",
            "required_injection": "g",
            "net_weight": "g",
            "required_sets": "套",
            "required_shots": "啤",
            "reserve_days": "天",
            "lead_days": "天",
            "loss": "%",
            "changeover": "分钟",
            "mold_change_hours": "小时",
            "color_change_hours": "小时",
            "color_rank": "级",
            "cavities": "腔",
        }
        if len({s.machine_a for s in self.capacity_standards}) != len(
            self.capacity_standards
        ):
            raise ValueError("同一机安只允许一个已核标准")
        if (
            self.runner_ratio is not None
            and self.runner_limit is not None
            and self.runner_ratio > self.runner_limit
        ):
            raise ValueError("计划水口比例超过核定上限")
        for key, qty in self.quantities.items():
            if key not in units or qty.unit != units[key]:
                raise ValueError("参数类型或单位不符")
            if (
                qty.state == "confirmed"
                and key
                not in (
                    "required_sets",
                    "required_shots",
                    "reserve_days",
                    "lead_days",
                    "loss",
                    "changeover",
                )
                and qty.value == 0
            ):
                raise ValueError("已确认的能力参数须大于零")
            if (
                key in ("required_sets", "required_shots", "cavities")
                and qty.value is not None
                and qty.value % 1
            ):
                raise ValueError("数量必须为整数")
        if len({o.code for o in self.outputs}) != len(self.outputs):
            raise ValueError("同一工艺的输出编号不能重复")
        return self


class Price(Strict):
    amount: Decimal = Field(ge=0, max_digits=16, decimal_places=5)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    evidence: str = Field(min_length=1, max_length=300)


class MasterCommand(Command):
    id: str | None = Field(None, min_length=1, max_length=96)
    expected_version: int = Field(ge=0)
    code: str = Field(min_length=1, max_length=180)
    status: Status = "review_required"
    effective_from: AwareDatetime
    effective_until: AwareDatetime | None = None
    fields: Fields
    price: Price | None = None

    @model_validator(mode="after")
    def period(self):
        if self.effective_until and self.effective_until <= self.effective_from:
            raise ValueError("生效结束须晚于开始")
        return self


class ProfileCommand(Command):
    batch_id: str = Field(min_length=1, max_length=96)
    mapping: dict[str, str] = Field(min_length=1, max_length=52)
    region_end: int = Field(ge=4, le=4096)


class ProfileUse(Command):
    profile_id: str = Field(min_length=1, max_length=96)
    batch_version: int = Field(ge=1)
    region_end: int = Field(ge=4, le=4096)


class DemandUpdate(Strict):
    expected_version: int = Field(ge=1)
    required_shots: int | None = Field(None, ge=0, le=2147483647)
    required_sets: int | None = Field(None, ge=0, le=2147483647)
    internal_due: date | None = None


class Allocation(Strict):
    demand_id: str = Field(min_length=1, max_length=96)
    measure: str = Field(min_length=1, max_length=96)
    shots: int = Field(ge=0, le=2147483647)
    demand_update: DemandUpdate | None = None


class Decision(Strict):
    row_id: str = Field(min_length=1, max_length=96)
    expected_version: int = Field(ge=1)
    resolution: Literal["ignore", "verified"]
    reason: str = Field(min_length=1, max_length=400)
    machine_id: str | None = Field(None, max_length=96)
    mold_id: str | None = Field(None, max_length=96)
    process_version: str | None = Field(None, max_length=96)
    basis: Literal["shifts", "field_observation"] = "shifts"
    field_shots: int | None = Field(None, ge=0, le=2147483647)
    coverage_evidence: str = Field(default="", max_length=400)
    observed_state: Literal["in_machine", "waiting", "pending"] = "pending"
    allocations: list[Allocation] = Field(default_factory=list, max_length=64)
    price: Price | None = None


class Decisions(Command):
    batch_version: int = Field(ge=1)
    decisions: list[Decision] = Field(min_length=1, max_length=250)


class Freeze(Strict):
    batch_version: int = Field(ge=1)
    expected_revision: int = Field(ge=0)
    row_id: str = Field(min_length=1, max_length=96)
    cutoff: AwareDatetime
    shift_version: str | None = Field(None, min_length=1, max_length=96)


class Confirm(Command):
    preview_id: str = Field(min_length=1, max_length=96)
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")


class Correction(Command):
    allocation_id: str | None = Field(None, max_length=96)
    expected_version: int = Field(ge=1)
    delta: int = Field(lt=0, ge=-2147483647)


class BatchVersion(Strict):
    version: int = Field(ge=1)
