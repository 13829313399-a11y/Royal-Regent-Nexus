"""Current file-imported lines. Never delete a mail, ledger or shipment record."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.models.shipping_mail import ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingTask
from app.services.shipping_links import choice_revision
from app.services.shipping_mail_service import authorize
from app.services.shipping_shipments import export_origins
from app.services.transaction_lock import lock_transaction


def protected_references(db, factory_id):
    docs = set(export_origins(db, factory_id).values())
    for model in (ShippingLoadingSheet, ShippingGeneratedDoc):
        docs.update(db.scalars(select(model.task_id).where(model.factory_id == factory_id)))
    # Removing a paired mail batch keeps its original task for old sheets.
    # The retained task points back to the schedule via source_group_key.
    mail = set(db.scalars(select(ShippingTask.source_group_key).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source == 'mail',
        ShippingTask.source_group_key.startswith('task-file-'),
    )))
    for raw in db.scalars(select(ShippingMailItem.task_ids_json).where(ShippingMailItem.factory_id == factory_id)):
        try:
            ids = json.loads(raw or '[]')
        except ValueError:
            continue
        if isinstance(ids, list):
            mail.update(key for key in ids if isinstance(key, str))
    return mail, docs


def _file_tasks(factory_id):
    return select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.source == 'schedule',
        ShippingTask.id.startswith('task-file-'),
    )


def _batch(task, item):
    source = item.get('_schedule_file') or {}
    # Historic rows have no filename. A time is not proof of a common file.
    return source.get('id') or f'legacy-{task.created_at[:10]}'


def protection_reason(task, protected):
    mail, docs = protected
    if task.mail_item_id or task.id in mail:
        return '已关联邮件'
    if task.id in docs:
        return '已有单据'
    if task.status not in ('waiting', 'review'):
        return '已流转或已取消'
    return ''


def _lines(tasks, protected):
    for task in tasks:
        reason = protection_reason(task, protected)
        try:
            items = json.loads(task.items_json)
        except ValueError:
            continue
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            continue
        revision = choice_revision(task)
        for index, item in enumerate(items):
            yield task, item, index, f'{revision}.{index}', reason


def list_imports(db, user, factory_id):
    authorize(user, factory_id, 'write')
    batches = {}
    tasks = db.scalars(_file_tasks(factory_id).order_by(ShippingTask.created_at.desc(), ShippingTask.id))
    for task, item, _, token, reason in _lines(tasks, protected_references(db, factory_id)):
        source = item.get('_schedule_file') or {}
        key = _batch(task, item)
        batch = batches.setdefault(key, {
            'id': key, 'filename': source.get('filename') or '历史导入（未记录文件名）',
            'at': source.get('at') or task.created_at[:10], 'rows': [],
        })
        batch['rows'].append({
            'token': token, 'protected': reason, 'sheet': source.get('sheet', ''), 'row': source.get('row'),
            'contract': item.get('contract_no') or task.so_number, 'code': item.get('product_code'),
            'po': item.get('customer_po'), 'customer': item.get('schedule_file_customer') or task.customer,
            'name': item.get('product_name'), 'quantity': item.get('quantity'),
            'date': item.get('requested_ship_date') or task.planned_ship_date,
        })
    for batch in batches.values():
        batch['rows'].sort(key=lambda r: (r['sheet'], r['row'] or 0))
    return sorted(batches.values(), key=lambda b: b['at'], reverse=True)


def delete_import_rows(db, user, factory_id, batch_id, tokens):
    authorize(user, factory_id, 'write')
    requested = set(tokens)
    if not requested or len(requested) != len(tokens):
        raise HTTPException(422, '请勾选需要删除的排期明细，不要重复选择。')
    lock_transaction(db, 'shipping-mail-records', factory_id)
    lock_transaction(db, 'shipping-schedule-file', factory_id)
    tasks = db.scalars(_file_tasks(factory_id).with_for_update()).all()
    selected = defaultdict(set)
    for task, item, index, token, reason in _lines(tasks, protected_references(db, factory_id)):
        if token in requested and _batch(task, item) == batch_id:
            if reason:
                raise HTTPException(409, f'选中的排期{reason}，未删除任何明细。请刷新后重选。')
            selected[task].add(index)
    if sum(map(len, selected.values())) != len(requested):
        raise HTTPException(409, '排期已变更或不在当前批次，未删除任何明细。请刷新后重选。')

    now = datetime.now().isoformat(timespec='microseconds')
    for task, indices in selected.items():
        items = json.loads(task.items_json)
        kept = [item for i, item in enumerate(items) if i not in indices]
        if not kept:
            db.delete(task)
            continue
        if 0 in indices:
            task.destination_country = str(kept[0].get('country') or '')[:64]
        task.items_json = json.dumps(kept, ensure_ascii=False)
        task.updated_at = now
    db.commit()
    return {'deleted': len(requested)}
