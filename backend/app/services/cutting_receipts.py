"""Huakang C cutting handovers. Receipt acknowledges custody, never inventory."""
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.models.cutting_ops import CuttingOrder, CuttingOrderRevision, CuttingProductionEvent as Event
from app.services import cutting_ops as c, cutting_orders as orders
from app.services.auth import authorization_decision
from app.services.cutting_schemas import OperationIdentity
from app.services.cutting_period_guards import guard_days

# Department receipt capabilities are reserved for future integration. No implicit grants.
SCOPES = {
    'semi': ('pmc-warehouse', ('semi_operations:read', 'semi_operations:operate', 'semi_operations:cutting_receive')),
    'sewing': ('sewing', ('sewing:cutting_receive',)),
}


class Confirm(OperationIdentity):
    handover_id: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{16,64}$')]


def authorize(user, factory, recipient):
    c.require(factory == c.FACTORY, '请选择华康C厂区', 422)
    department, permissions = SCOPES[recipient]
    # Do not use a wildcard, cross-factory visit or personal allow as a receiving post.
    local = replace(user, grants=tuple(
        grant for grant in user.grants
        if grant.factory_id == factory and grant.department == department
    ), overrides=tuple(o for o in user.overrides if o.effect == 'deny'))
    c.require(all(authorization_decision(local, code, factory, department)[0] for code in permissions),
              '没有该接收部门的签收权限', 403)


def pending_query(recipient):
    # A correction draft suspends receipt until posted or discarded. Check the
    # latest action across ALL recipients so rerouting invalidates the old queue.
    later = aliased(Event)
    related = (later.factory_id == Event.factory_id, later.line_id == Event.line_id,
               later.document_id == Event.document_id, later.version > Event.version)
    superseded = select(later.id).where(*related, later.action.in_(('post', 'void', 'receive'))).exists()
    last_edit = select(later.action).where(*related, later.action.in_(('save', 'discard'))).order_by(
        later.version.desc()).limit(1).scalar_subquery()
    return select(Event).where(
        Event.factory_id == c.FACTORY, Event.action == 'post',
        Event.data['handover_status'].as_string() == 'pending_receipt',
        Event.data['entry']['kind'].as_string() == 'handover',
        Event.data['entry']['recipient'].as_string() == recipient,
        ~superseded, func.coalesce(last_edit, '') != 'save')


def inbox(db, recipient, page, page_size):
    revision = CuttingOrderRevision
    query = pending_query(recipient).join(revision, (revision.line_id == Event.line_id) &
        (revision.version == Event.version)).add_columns(
            revision.data['order']['reference_no'].as_string(),
            revision.data['order']['product_no'].as_string())
    rows = db.execute(query.order_by(Event.created_at, Event.id).offset((page-1)*page_size).limit(page_size+1)).all()
    items = []
    for event, order_no, item_no in rows[:page_size]:
        entry = event.data['entry']
        items.append(dict(handover_id=event.id, order_no=order_no, item_no=item_no,
                          day=entry['day'], sets=entry['sets'], sent_at=event.created_at,
                          exceptional=bool(entry.get('handover_exception')),
                          exception_reason=entry['exception_reason'] if entry.get('handover_exception') else ''))
    return dict(recipient=recipient, data=items, page=page, page_size=page_size, has_more=len(rows)>page_size)


def confirm(db, user, recipient, body):
    # Called under the same factory transaction lock as posting, correcting and voiding.
    sent = db.scalar(pending_query(recipient).where(Event.id == body.handover_id))
    c.require(sent is not None, '本部门无此待签收交接，请刷新', 404)
    c.require(db.get(Event, body.operation_id) is None, '操作编号已使用，请刷新')
    orders.lock_source(db, sent.line_id)
    order = db.get(CuttingOrder, sent.line_id)
    c.require(order and order.factory_id == c.FACTORY, '裁床订单不存在', 404)
    c.require(sent.actor_id != user.id and sent.data.get('sender_id') != user.id,
              '发出人或更正人不能签收本单', 403)
    # Closing retains the complete document history, including corrections
    # moved to another month. A receipt must not change any locked evidence.
    earliest = db.scalar(select(func.min(Event.data['entry']['day'].as_string())).where(
        Event.factory_id == c.FACTORY, Event.line_id == sent.line_id,
        Event.document_id == sent.document_id))
    guard_days(db, earliest)
    now = datetime.now(UTC).isoformat()
    receipt = dict(handover_id=sent.id, recipient=recipient, sets=sent.data['entry']['sets'],
                   received_at=now, received_by=dict(id=user.id, username=user.username, name=user.display_name))
    payload = dict(deepcopy(sent.data), handover_status='received', receipt=receipt)
    reason = '半成品仓签收裁床交接' if recipient == 'semi' else '车缝部签收裁床交接'
    snapshot = deepcopy(orders.revision(db, order)['data'])
    db.add(Event(id=body.operation_id, line_id=order.line_id, factory_id=c.FACTORY,
                 version=order.version+1, document_id=sent.document_id, action='receive',
                 data=payload, actor_id=user.id, created_at=now, reason=reason))
    orders.append_revision(db, user.id, order, snapshot, reason, created_at=now)
    db.flush()
    return dict(handover_status='received', receipt=receipt)
