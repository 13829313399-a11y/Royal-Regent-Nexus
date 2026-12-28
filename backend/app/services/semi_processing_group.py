"""One processor and delivery document, multi-task actual point receipt, one transaction."""

from typing import Literal
from uuid import UUID, uuid5
from pydantic import Field
from fastapi import HTTPException
from app.services import warehouse_operations as wh, semi_receipt_flow as flow
from app.schemas.warehouse_operations import WarehouseDocumentRequest, SemiPointAllocation, SemiReceiptPack
from app.models.warehouse_operations import WarehouseOperation
from sqlalchemy import select


class Row(flow.Model):
    task_id: str
    arrival_id: str = ''
    source_line: str = Field(min_length=1, max_length=128)
    arrived_quantity: str = ''
    point_quantity: str
    receipt_packs: list[SemiReceiptPack] = Field(
        default_factory=list, max_length=100, exclude_if=lambda v: not v
    )
    confirmed_pack_difference: bool = Field(default=False, exclude_if=lambda v: not v)
    point_no: str = Field(min_length=1, max_length=128)
    point_line: str = Field(min_length=1, max_length=128)
    location_id: str
    lot: str = ''
    allocations: list[SemiPointAllocation] = Field(min_length=1, max_length=100)


class Group(flow.Model):
    factory_id: Literal['huakang-c'] = 'huakang-c'
    request_id: UUID
    expected_revision: int = Field(ge=0)
    business_date: __import__('datetime').date
    confirmed: bool
    processor_id: str
    paper: str = Field(min_length=1, max_length=128)
    rows: list[Row] = Field(min_length=1, max_length=100)


def post(db, actor, p: Group):
    from app.services import semi_outside

    try:
        wh.ensure_schema(db, 'semi')
        state = wh.lock_warehouse(db, 'semi')
        sig = wh.digest(['F3_PROCESS_GROUP', actor.id, p.model_dump(mode='json')])
        old = db.scalar(
            select(WarehouseOperation).where(
                WarehouseOperation.factory_id == wh.FACTORY,
                WarehouseOperation.warehouse == 'semi',
                WarehouseOperation.request_id == str(p.request_id),
            )
        )
        if old:
            if old.request_hash != sig or old.kind != 'F3_PROCESS_GROUP':
                raise HTTPException(409, '该原请求编号已用于其他内容')
            result = wh.entry_data(old)
            db.rollback()
            return result
        stock, entries = wh.projection(db, 'semi')
        rev = wh.business_revision('semi', entries.values())
        if rev != p.expected_revision:
            raise HTTPException(409, '原单已变，请刷新')
        if not p.confirmed or p.business_date > wh.business_now().date():
            raise HTTPException(422, '需确认实际点收事实与日期')
        from app.services.semi_paper import voucher_key

        if len({(voucher_key(r.point_no), voucher_key(r.point_line)) for r in p.rows}) != len(p.rows):
            raise HTTPException(422, '同一加工方点收凭证行不可重复')
        if len({voucher_key(r.source_line) for r in p.rows}) != len(p.rows):
            raise HTTPException(422, '同趟送货原行不得重复')
        output = []
        for i, row in enumerate(p.rows):
            stock, entries = wh.projection(db, 'semi')
            t = semi_outside.task_for(entries, row.task_id)
            if t['data'].get('semi_processor_id') != p.processor_id:
                raise HTTPException(422, '所有行必须属于所选同一加工方')
            base = dict(
                factory_id=p.factory_id,
                business_date=p.business_date,
                expected_revision=rev,
                counterparty=t['data']['counterparty'],
                task_id=t['id'],
                reason='原加工方同趟实际交接',
            )
            if row.arrival_id:
                a = wh.original_for(entries, row.arrival_id, {'PROCESS_ARRIVAL'})
                if (
                    a['data']['task_id'] != t['id']
                    or voucher_key(a['data']['source_no']) != voucher_key(p.paper)
                    or voucher_key(a['data']['source_line']) != voucher_key(row.source_line)
                    or row.arrived_quantity
                ):
                    raise HTTPException(422, '已登记到厂需沿原送货凭证及行号点收，不重复报到厂')
            else:
                # New arrival quantity is a factual count, distinct from point.
                arrived = wh.quantity(row.arrived_quantity, '实际到厂数量')
                if wh.quantity(row.point_quantity, '本次点收') > arrived:
                    raise HTTPException(409, '点收超过本次到厂量')
                a = wh.post(
                    db,
                    actor,
                    'semi',
                    WarehouseDocumentRequest(
                        **base,
                        request_id=uuid5(p.request_id, f'arrival-{i}'),
                        kind='PROCESS_ARRIVAL',
                        source_no=p.paper,
                        source_line=row.source_line,
                        quantity=row.arrived_quantity,
                    ),
                    _state=state,
                    _commit=False,
                    _metadata={'processing_group_id': str(p.request_id), 'processing_group_hash': sig},
                )
                rev = a['sequence']
            command = WarehouseDocumentRequest(
                **{**base, 'expected_revision': rev},
                request_id=uuid5(p.request_id, f'point-{i}'),
                kind='PROCESS_RETURN',
                source_no=row.point_no,
                source_line=row.point_line,
                arrival_id=a['id'],
                original_id=row.allocations[0].send_id,
                quantity=row.point_quantity,
                receipt_packs=row.receipt_packs,
                confirmed_pack_difference=row.confirmed_pack_difference,
                location_id=row.location_id,
                lot=row.lot,
                processing_allocations=row.allocations,
            )
            point = wh.post(
                db,
                actor,
                'semi',
                command,
                _state=state,
                _commit=False,
                _metadata={'processing_group_id': str(p.request_id), 'processing_group_hash': sig},
            )
            rev = point['sequence']
            output.append(
                {
                    'task_id': t['id'],
                    'arrival_id': a['id'],
                    'point_id': point['id'],
                    'paper': p.paper,
                    'source_line': row.source_line,
                    'point_no': row.point_no,
                    'point_line': row.point_line,
                    'quantity': row.point_quantity,
                }
            )
        stock, entries = wh.projection(db, 'semi')
        event = flow.append(
            db,
            actor,
            'F3_PROCESS_GROUP',
            p.business_date.isoformat(),
            p.request_id,
            sig,
            {
                'source_no': p.paper,
                'processor_id': p.processor_id,
                'rows': output,
                'reason': '同厂同趟实际点收，逐行原任务与发出',
            },
            stock,
            entries,
        )
        db.commit()
        return event
    except Exception:
        db.rollback()
        raise
