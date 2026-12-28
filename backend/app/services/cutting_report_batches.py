"""Submit new production documents in one factory transaction and one retry receipt."""
from collections import Counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator

from app.services import cutting_ops as c, cutting_read_batch, cutting_reporting as reporting
from app.services.cutting_reporting_schemas import Count, InitialResource, ProductionInput, ReportCommand
from app.services.cutting_schemas import OperationIdentity, Strict


ACTION = 'report-batch'


class Entry(ProductionInput):
    # A blank cell must never become an implicit zero report.
    sets: Count


class Row(Strict):
    line_id: Annotated[str, Field(min_length=1, max_length=64)]
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    document_id: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,64}$')]
    entry: Entry
    initial_resource: InitialResource | None = None


class Submit(OperationIdentity):
    kind: Literal['daily', 'handover']
    rows: Annotated[list[Row], Field(min_length=1, max_length=100)]

    @model_validator(mode='after')
    def consistent(self):
        tasks, documents, versions = set(), set(), {}
        for index, row in enumerate(self.rows, 1):
            entry = row.entry
            if entry.kind != self.kind or entry.day != self.rows[0].entry.day:
                raise ValueError(f'第 {index} 行与本批业务类型或业务日期不符')
            if self.kind == 'daily' and entry.mode != 'sets':
                raise ValueError(f'第 {index} 行请单独按裁片填报')
            if (row.line_id, entry.task_id) in tasks or row.document_id in documents:
                raise ValueError(f'第 {index} 行重复选择任务或单据')
            if versions.setdefault(row.line_id, row.expected_version) != row.expected_version:
                raise ValueError(f'第 {index} 行订单版本不一致，请刷新')
            tasks.add((row.line_id, entry.task_id))
            documents.add(row.document_id)
        return self


class Recover(Strict):
    command: Submit


def check_new(row, docs):
    c.require(row.document_id not in docs, '原单据不能通过批量提交更正，请重新读取')
    for document in docs.values():
        if not document['draft']:
            continue
        entry = document['draft']['data']['entry']
        if (entry['task_id'] == row.entry.task_id and entry['kind'] == row.entry.kind
                and entry['day'] == row.entry.day.isoformat()):
            raise HTTPException(409, '当日已有草稿，请先在生产台账处理')


def submit(db, user, body):
    # The caller owns the factory lock. Acquire source rows in stable order,
    # retaining the displayed row numbers for validation failures.
    docs, _ = cutting_read_batch.production(db, {row.line_id for row in body.rows})
    applied = Counter()
    for index, row in sorted(enumerate(body.rows, 1), key=lambda pair: pair[1].line_id):
        try:
            check_new(row, docs[row.line_id])
            # Each post appends one order revision. Only our own successful
            # preceding rows can advance the supplied version within this batch.
            command = ReportCommand(
                factory_id=body.factory_id, operation_id=uuid4().hex,
                expected_version=row.expected_version + applied[row.line_id],
                document_id=row.document_id, entry=row.entry, initial_resource=row.initial_resource,
                reason='批量交接' if body.kind == 'handover' else '',
            )
            reporting.apply(db, user, row.line_id, command, 'post')
            applied[row.line_id] += 1
        except HTTPException as exc:
            raise HTTPException(exc.status_code, f'第 {index} 行，{exc.detail}') from exc
    return {'count': len(body.rows)}
