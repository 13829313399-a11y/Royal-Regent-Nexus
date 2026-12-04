"""Factory-local assisted planning contracts. Read-only previews carry no business command."""

from datetime import timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from .injection_daily import Query
from .injection_planning import Command, Strict

Resource = Annotated[str, Field(min_length=1, max_length=96)]


class Window(Strict):
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def ordered(self):
        if not timedelta(0) < self.end - self.start <= timedelta(days=366):
            raise ValueError("请选择一年以内的有效起止时刻")
        return self


class Timeline(Window):
    plan_id: Resource | None = None
    axis: Literal["machine", "mold"] = "machine"
    focus_id: Resource | None = None
    compare_published: bool = False
    query: Query = Field(default_factory=Query)
    resource_id: Resource | None = None
    risk_only: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(12, ge=1, le=76)
    task_offset: int = Field(0, ge=0)
    task_limit: int = Field(350, ge=1, le=1000)
    unknown_offset: int = Field(0, ge=0)


class QueueQuery(Strict):
    machine_id: Resource
    plan_id: Resource | None = None
    search: str = Field("", max_length=180)
    offset: int = Field(0, ge=0)
    limit: int = Field(40, ge=1, le=100)


class Recommendation(Strict):
    as_of: AwareDatetime | None = None
    demand_id: Resource
    plan_id: Resource | None = None
    mold_id: Resource | None = None
    process_version: Resource | None = None
    candidate_id: Resource | None = None
    offset: int = Field(0, ge=0)
    limit: int = Field(6, ge=1, le=20)


class Move(Strict):
    demand_id: Resource
    machine_id: Resource
    before_id: Resource | None = None
    candidate_id: Resource | None = None
    mold_id: Resource | None = None
    process_version: Resource | None = None


class Proposal(Window):
    plan_id: Resource | None = None
    as_of: AwareDatetime
    mode: Literal["manual", "urgent", "breakdown", "priority"]
    machine_ids: list[Resource] = Field(min_length=1, max_length=76)
    movable_ids: list[Resource] = Field(min_length=1, max_length=150)
    moves: list[Move] = Field(default_factory=list, max_length=150)
    failed_machine_id: Resource | None = None

    @model_validator(mode="after")
    def scope_and_moves(self):
        if len(set(self.machine_ids)) != len(self.machine_ids) or len(
            set(self.movable_ids)
        ) != len(self.movable_ids):
            raise ValueError("机台或可动任务范围有重复")
        moved = [m.demand_id for m in self.moves]
        if len(set(moved)) != len(moved) or set(moved) - set(self.movable_ids):
            raise ValueError("拟调整任务必须唯一且位于人工选择范围")
        if any(
            m.machine_id not in self.machine_ids or m.before_id == m.demand_id
            for m in self.moves
        ):
            raise ValueError("目标机台或队位不属于所选范围")
        if self.mode == "breakdown" and self.failed_machine_id not in self.machine_ids:
            raise ValueError("需选定范围内的故障机台")
        if self.mode != "breakdown" and self.failed_machine_id is not None:
            raise ValueError("只有故障分析可指定故障机台")
        if (self.mode == "priority" and self.moves) or (
            self.mode in ("manual", "urgent") and not self.moves
        ):
            raise ValueError("本次调整方式与指定的任务动作不一致")
        return self


class ApplyProposal(Command):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposal: Proposal
