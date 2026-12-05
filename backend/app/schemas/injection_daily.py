from datetime import date
from typing import Literal
from pydantic import AwareDatetime, Field, model_validator
from .injection_planning import Strict, Command


class Filter(Strict):
    field: str = Field(min_length=1, max_length=64)
    op: Literal["eq", "contains", "in", "range", "empty", "known"]
    values: list[str] = Field(default_factory=list, max_length=100)


class Query(Strict):
    business_date: date | None = None
    search: str = Field(default="", max_length=180)
    exact: bool = True
    filters: list[Filter] = Field(default_factory=list, max_length=40)
    sort: str | None = Field(None, max_length=64)
    descending: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(80, ge=1, le=200)


class Column(Strict):
    key: str = Field(max_length=64)
    width: int = Field(ge=64, le=640)
    visible: bool = True
    frozen: bool = False


class View(Strict):
    name: str = Field(min_length=1, max_length=60)
    expected_version: int = Field(ge=0)
    columns: list[Column] = Field(min_length=1, max_length=45)
    query: Query


class Draft(Command):
    anchor: AwareDatetime
    from_version: str | None = Field(None, max_length=96)


class Edit(Strict):
    demand_id: str = Field(min_length=1, max_length=96)
    candidate_id: str | None = Field(None, max_length=96)
    machine_id: str | None = Field(None, max_length=96)
    mold_id: str | None = Field(None, max_length=96)
    process_version: str | None = Field(None, max_length=96)
    sequence: int = Field(default=1, ge=1, le=100000)
    locked: bool = False
    remove: bool = False


class DraftChanges(Command):
    expected_version: int = Field(ge=1)
    edits: list[Edit] = Field(default_factory=list, max_length=1000)
    discard: bool = False


class Publish(Command):
    expected_version: int = Field(ge=1)


class Execution(Command):
    event: Literal[
        "material_ready",
        "material_withdrawn",
        "sample_pass",
        "sample_fail",
        "trial_pass",
        "trial_fail",
        "setup",
        "color_change",
        "trial",
        "start",
        "downtime",
        "resume",
        "finish",
        "hold",
        "release_hold",
    ]
    at: AwareDatetime
    expected_task_id: str | None = Field(None, max_length=96)


Shortfall = Literal[
    "转模",
    "转色",
    "调色",
    "机坏",
    "模坏",
    "无料",
    "无色粉",
    "待单",
    "立式机待单",
    "啤版",
    "其他",
]


class ReportEntry(Strict):
    team: str | None = Field(None, min_length=1, max_length=80)
    demand_id: str = Field(min_length=1, max_length=96)
    business_date: date
    shift: Literal["白班", "夜班"]
    effective_shots: int = Field(ge=0, le=2147483647, strict=True)
    expected_task_id: str | None = Field(None, max_length=96)
    shortfall_reasons: list[Shortfall] = Field(default_factory=list, max_length=11)


class BatchReports(Command):
    entries: list[ReportEntry] = Field(min_length=1, max_length=100)


class Report(Command):
    team: str | None = Field(None, min_length=1, max_length=80)
    shortfall_reasons: list[Shortfall] = Field(default_factory=list, max_length=11)
    business_date: date
    shift: Literal["白班", "夜班"]
    effective_shots: int = Field(ge=0, le=2147483647, strict=True)
    expected_task_id: str | None = Field(None, max_length=96)


class ReportChange(Command):
    expected_version: int = Field(ge=1)
    delta: int = Field(ge=-2147483647, le=2147483647, strict=True)

    @model_validator(mode="after")
    def meaningful(self):
        if self.delta == 0:
            raise ValueError("更正差额不能为零")
        return self
