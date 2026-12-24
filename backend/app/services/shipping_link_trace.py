"""Trace the actual saved task links; same-SO references are always labelled separately."""
import json
from datetime import datetime
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import defer

from app.core.config import settings
from app.models.shipping_mail import ShippingMailItem
from app.services import shipping_shipments as shipments
from app.services.shipping_links import Linker, Match, _key, _packing, _read, _rows, choice_revision, verified_ids
from app.services.shipping_mail_service import authorize
from app.services.transaction_lock import lock_transaction


_DISMISS_RULE = 'SHIP-LINK-DISMISS'


def _mail(mail):
    fields = _read(mail.fields_json, {})
    return {
        'id': mail.id, 'batchId': mail.batch_id, 'filename': mail.filename, 'subject': mail.subject,
        'sender': mail.sender, 'receivedAt': mail.received_at or mail.created_at,
        'so': fields.get('so_number') or '', 'company': fields.get('transport_company') or '',
        'contract': fields.get('contract_no') or '', 'status': mail.status,
    }


def _schedule(task, linked, *, reserved=False):
    return {
        'id': task.id, 'so': task.so_number, 'customer': task.customer, 'plannedDate': task.planned_ship_date,
        'status': task.status, 'port': task.port, 'linked': linked,
        'revision': choice_revision(task),
        'available': not reserved and not task.mail_item_id and task.status in ('waiting', 'review', 'shipment'),
        'lines': [{'contract': row.get('contract_no') or '', 'code': row.get('product_code') or '',
                   'po': row.get('customer_po') or '', 'quantity': row.get('quantity')}
                  for row in _rows(task.items_json)],
    }


def _issue_revision(linker, mail, match):
    # Reimporting unchanged schedules updates timestamps. Only a change in the
    # underlying evidence or problem should bring a dismissed alert back.
    choices = [(t.id, t.mail_item_id, t.so_number, t.customer, t.planned_ship_date, t.port,
                t.status, t.items_json, t.container_type, t.destination_country, t.si_deadline,
                t.cutoff_date, linker._has_documents(t)) for t in match.choices]
    evidence = (mail.factory_id, mail.id, mail.fields_json, mail.items_json, mail.task_ids_json,
                match.status, match.reason, choices)
    return sha256(json.dumps(evidence).encode()).hexdigest()


def _active_issues(db, factory):
    linker = Linker(db, factory)
    problems = linker.proposals()
    for mail in linker.mails.values():
        if linker.owner(mail) is None:
            problems[mail.id] = (mail, linker.evaluate(mail))
    rows = {mail.id: {**_mail(mail), 'state': result.status, 'reason': result.reason,
                      'revision': _issue_revision(linker, mail, result)}
            for mail, result in problems.values() if result.status != 'matched'}
    if rows:
        # Traces may contain large previews. Keep them out of the matching index.
        traces = select(ShippingMailItem.id, ShippingMailItem.trace_json).where(
            ShippingMailItem.factory_id == factory, ShippingMailItem.id.in_(rows),
            ShippingMailItem.trace_json.contains(_DISMISS_RULE),
        ).execution_options(yield_per=8)
        for key, raw in db.execute(traces):
            latest = next((entry.get('result') for entry in reversed(_rows(raw))
                           if entry.get('rule_id') == _DISMISS_RULE), None)
            if isinstance(latest, dict) and latest.get('revision') == rows[key]['revision']:
                del rows[key]
    return rows


def issues(db, user, factory):
    authorize(user, factory)
    if not settings.shipping_mail_schedule_linking_enabled:
        return {'issues': []}
    rows = _active_issues(db, factory).values()
    return {'issues': sorted(rows, key=lambda r: (r['state'] == 'waiting', r['so'], r['id']))}


def dismiss_issues(db, user, factory, items):
    """Dismiss only the reviewed alerts. The linker still considers every mail."""
    authorize(user, factory, 'write')
    if not settings.shipping_mail_schedule_linking_enabled:
        raise HTTPException(409, '邮件与工厂排期自动关联已关闭，请刷新页面')
    selected = {item.id: item.revision for item in items}
    if not selected or len(selected) != len(items):
        raise HTTPException(422, '请选择待核对记录，同一条记录只能选择一次')
    lock_transaction(db, 'shipping-mail-records', factory)
    active = _active_issues(db, factory)
    if any(key not in active or active[key]['revision'] != version for key, version in selected.items()):
        raise HTTPException(409, '待核对记录已变化，请重新读取后再选择')
    mails = db.scalars(select(ShippingMailItem).where(
        ShippingMailItem.factory_id == factory, ShippingMailItem.id.in_(selected),
        ShippingMailItem.status == 'confirmed',
    )).all()
    if len(mails) != len(selected):
        raise HTTPException(409, '待核对记录已变化，请重新读取后再选择')
    now = datetime.now().isoformat(timespec='seconds')
    for mail in mails:
        try:
            history = json.loads(mail.trace_json)
        except (ValueError, TypeError):
            history = None
        if not isinstance(history, list):
            raise HTTPException(409, '邮件历史记录不完整，未删除待核对提醒')
        history.append({'rule_id': _DISMISS_RULE, 'result': {
            'revision': selected[mail.id], 'state': active[mail.id]['state'], 'actor': user.id, 'at': now,
        }})
        mail.trace_json = json.dumps(history, ensure_ascii=False)
    db.commit()
    return {'deleted': len(mails)}


def _stored_reason(item):
    return next((entry['result'].get('reason') for entry in reversed(_rows(item.trace_json))
                 if entry.get('rule_id') == 'SHIP-LINK-001' and isinstance(entry.get('result'), dict)), '')


def trace(db, user, factory, kind, record_id, module='', revision=''):
    authorize(user, factory)
    if factory == 'huaxing':
        shipments._require_register(db)
    task_ids, mail_ids, refs = set(), set(), set()
    selected = None
    if kind == 'shipment':
        shipments._check_access(user, factory)
        if not revision or not module:
            raise HTTPException(422, '请从当前出货单版本查看关联')
        selected, document = shipments._lookup_sheet(db, factory, record_id, module, revision)
        if selected.task_id:
            task_ids.add(selected.task_id)
        refs = {_key(so) for so in document.so.split(' / ')} - {''}
    elif kind == 'mail':
        mail_ids.add(record_id)
    else:
        task_ids.add(record_id)

    # W exports keep independent task IDs. Supplements made from W/truck records use
    # the source document ID. The register query applies export precedence and exclusions.
    export_tasks = {}
    if factory == 'huaxing':
        export_tasks = shipments.export_origins(db, factory)
        if selected is not None and selected.module in ('so_w217', 'supplement'):
            source = selected.id if selected.module == 'so_w217' else selected.task_id
            if source in export_tasks:
                task_ids.add(export_tasks[source])

    linker = Linker(db, factory)
    if kind == 'schedule' and record_id not in linker.tasks:
        raise HTTPException(404, '本厂排期不存在')
    mails = linker.mails
    if kind == 'mail' and record_id not in mails:
        item = db.scalar(select(ShippingMailItem).where(
            ShippingMailItem.factory_id == factory, ShippingMailItem.id == record_id,
        ).options(defer(ShippingMailItem.trace_json)))
        if item is None:
            raise HTTPException(404, '本厂邮件不存在')
        mails[item.id] = item

    def collect():
        for key in tuple(task_ids):
            task = linker.tasks.get(key)
            if task and task.mail_item_id in mails:
                mail_ids.add(task.mail_item_id)
        for key in tuple(mail_ids):
            mail = mails[key]
            if mail.status != 'confirmed':
                continue
            task_ids.update(verified_ids(mail, linker.tasks, mails))
            for lookup in (linker.schedules, linker.origins):
                if key in lookup:
                    task_ids.add(lookup[key].id)

    collect()
    collect()  # A second mail may reuse a task whose original mail arrived before the schedule.
    anchors = {linker.tasks[k].mail_item_id for k in task_ids if k in linker.tasks}
    owners = [mails[key] for key in anchors if key in mails]
    for mail in mails.values():
        if mail.status == 'confirmed' and task_ids.intersection(verified_ids(mail, linker.tasks, mails)):
            mail_ids.add(mail.id)
    direct = {key for key in task_ids if key in linker.tasks}
    related = {key for key in direct if linker.tasks[key].source == 'schedule' or _packing(linker.tasks[key])}
    primary = next((mail for mail in owners if mail.id == record_id), None) or (owners[0] if owners else None)
    if not primary and kind == 'mail':
        primary = mails[record_id]
    match = Match('waiting', '暂未关联邮件，请同步邮箱或确认上传的邮件。')
    if not settings.shipping_mail_schedule_linking_enabled:
        match = Match('independent', '此记录未关联邮件。')
    can_retry = ''
    if primary:
        match = linker.evaluate(primary)
        if (settings.shipping_mail_schedule_linking_enabled and primary.id in linker.origins
                and match.status not in ('matched', 'packing')):
            proposal = linker.proposals().get(primary.id)
            if proposal:
                match = proposal[1]
                can_retry = primary.id
        if match.status == 'matched':
            match = Match('matched', _stored_reason(primary) or match.reason)
    elif selected is not None:
        match = Match('missing', '未找到原邮件关联。相同 SO 仅供核对，不会据此改写单据。')
    candidates = {t.id for t in match.choices} - related
    # A standalone W sheet / supplement may mix multiple bookings. Trace each explicit SO,
    # without using a generic factory reference as a confirmed link.
    references = []
    for so in sorted(refs):
        if any(_key(_mail(m)['so']) == so for m in owners):
            continue
        same = linker.by_so.get(so, [])
        likely = {t.id for t in linker.index.by_so.get(so, ())}
        likely.update(linker.schedules[m.id].id for m in same if m.id in linker.schedules)
        references.append({
            'so': so.upper(), 'mails': [_mail(m) for m in same],
            'schedules': [_schedule(linker.tasks[key], False) for key in sorted(likely - related)],
        })
    if references and primary:
        match = Match('conflict', '单据含有原邮件未覆盖的 SO，请逐一核对下方参考记录。')
    docs = []
    if factory == 'huaxing':
        query = shipments._shipment_query(factory)
        cols = query.selected_columns
        export_ids = {key for key, origin in export_tasks.items() if origin in direct}
        where = (cols.task_id.in_(direct)
                 | ((cols.module == 'supplement') & cols.task_id.in_(export_ids))
                 | (cols.module.in_(('so_w217', 'truck_export')) & cols.id.in_(export_ids)))
        if selected is not None:
            where = where | ((cols.module == selected.module) & (cols.id == selected.id))
        for row in db.execute(query.where(where).order_by(cols.created_at.desc(), cols.id)):
            doc = shipments._document(row)
            if doc:
                docs.append({'id': row.id, 'module': row.module, 'so': doc.so, 'createdAt': row.created_at,
                             'current': selected is not None and (row.module, row.id) == (selected.module, selected.id)})
    return {
        'state': match.status, 'reason': match.reason, 'retryId': can_retry,
        'mails': [_mail(mails[key]) for key in sorted(mail_ids)],
        'schedules': [_schedule(linker.tasks[key], key in related,
                                reserved=key in candidates and linker._has_documents(linker.tasks[key]))
                      for key in sorted(related) + [t.id for t in match.choices if t.id in candidates]],
        'shipments': docs, 'references': references,
    }
