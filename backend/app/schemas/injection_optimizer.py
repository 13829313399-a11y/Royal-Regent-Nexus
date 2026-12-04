"""Operator-selected search bounds and explicit acceptance of a verified subset."""

from typing import Literal
from pydantic import AwareDatetime, Field, model_validator
from .injection_assist import Move, Proposal, Resource, Window
from .injection_planning import Command, Strict


class Solve(Window):
    mode: Literal["incremental", "urgent", "breakdown", "global"] = "incremental"
    plan_id: Resource | None = None
    as_of: AwareDatetime | None = None
    machine_ids: list[Resource] = Field(min_length=1, max_length=76)
    demand_ids: list[Resource] = Field(default_factory=list, max_length=10000)
    all_in_range: bool = False
    failed_machine_id: Resource | None = None
    fault: Window | None = None
    urgent_ids: list[Resource] = Field(default_factory=list, max_length=10000)
    reference_plan_id: Resource | None = None
    seed: int = Field(0, ge=0, le=2147483647)
    budget_seconds: int = Field(60, ge=1, le=180)
    expected_revision: int = Field(ge=0)
    operation_id: Resource

    @model_validator(mode="after")
    def selected_bounds(self):
        if self.all_in_range == bool(self.demand_ids):
            raise ValueError("请选择具体订单或显式选择整个范围")
        for ids in (self.machine_ids, self.demand_ids, self.urgent_ids):
            if len(set(ids)) != len(ids):
                raise ValueError("选择范围有重复")
        if self.mode == "urgent" and not self.urgent_ids:
            raise ValueError("请选择本次急单")
        if self.urgent_ids and (
            self.mode != "urgent"
            or (
                not self.all_in_range
                and not set(self.urgent_ids) <= set(self.demand_ids)
            )
        ):
            raise ValueError("急单须在此次人工范围内")
        if self.mode == "breakdown":
            if (
                self.failed_machine_id not in self.machine_ids
                or not self.fault
                or not self.start <= self.fault.start < self.fault.end <= self.end
            ):
                raise ValueError("请核对范围内故障机台及停机时窗")
        elif self.failed_machine_id or self.fault:
            raise ValueError("非故障模式不能填入假设停机")
        return self


class SolverMoves(Proposal):
    """P3 manual input keeps its interactive limit. Internal optimizer scopes support the scale contract."""

    movable_ids: list[Resource] = Field(min_length=1, max_length=10000)
    moves: list[Move] = Field(min_length=1, max_length=10000)


class Choice(Strict):
    variant: Literal["stable", "delivery"]
    selected: list[Resource] | None = Field(None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def unique_ids(self):
        if self.selected and len(self.selected) != len(set(self.selected)):
            raise ValueError("选单有重复")
        return self


class Accept(Command):
    priority_decision: Literal["urgent_before_spray"] | None = None
    choice: Choice
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
