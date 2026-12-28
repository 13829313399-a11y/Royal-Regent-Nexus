"""Production facts separate from plans, stock, costs and payable quantities."""
from copy import deepcopy
from contextlib import nullcontext
from datetime import UTC, datetime
from sqlalchemy import inspect, select, text
from app.models.cutting_ops import CuttingOrder, CuttingProductionEvent as Event
from app.services import cutting_ops as c, cutting_orders as orders, cutting_planning as planning

TABLE = Event.__table__


def schema_ready(bind):
    inspector = inspect(bind)
    if TABLE.name not in inspector.get_table_names() or not {x.name for x in TABLE.columns} <= {x['name'] for x in inspector.get_columns(TABLE.name)}:
        return False
    with (bind.connect() if hasattr(bind, 'connect') else nullcontext(bind)) as connection:
        if connection.dialect.name == 'sqlite':
            names=set(connection.execute(text("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='cutting_ops_production_events'")).scalars())
            return {'cutting_production_no_update','cutting_production_no_delete'} <= names
        if connection.dialect.name == 'postgresql':
            return bool(connection.execute(text("SELECT 1 FROM pg_trigger WHERE tgrelid = to_regclass('cutting_ops_production_events') AND tgname='cutting_production_immutable' AND tgenabled IN ('O','A')")).scalar())
    return False


def events(db, line_id):
    return [dict(id=r.id, version=r.version, document_id=r.document_id, action=r.action,
                 data=r.data, actor_id=r.actor_id, created_at=r.created_at, reason=r.reason)
            for r in db.scalars(select(Event).where(Event.line_id == line_id, Event.factory_id == c.FACTORY).order_by(Event.version))]


def documents(history):
    result = {}
    for event in history:
        document = result.setdefault(event['document_id'], dict(document_id=event['document_id'], posted=None, draft=None,
            review=None, voided=False, history=[], first_version=event['version'], first_post_version=None))
        document['history'].append(event)
        action = event['action']
        if action == 'save': document['draft'] = event
        if action == 'post':
            document['first_post_version'] = document['first_post_version'] or event['version']
            document.update(posted=event, draft=None, review=None, voided=False)
        if action == 'void': document.update(posted=None, draft=None, review=None, voided=True)
        if action == 'discard': document['draft'] = None
        if action == 'review': document['review'] = event
        if action == 'receive':
            posted = document['posted']
            c.require(posted and posted['id'] == event['data']['receipt']['handover_id'], '签收来源版本不匹配')
            # Project the acknowledgement without mutating the original post or adding output.
            document['posted'] = dict(posted, data=dict(posted['data'], handover_status='received',
                                                        receipt=event['data']['receipt']))
    return result


def empty_balance(context):
    return dict(context=context, produced=0, completed=0, claimed=0, returned=0, accepted=0, rejected=0,
                handed=0, daily_rejected=0, daily_scrap=0,
                loose={p['code']: 0 for p in context['parts']}, part_rejected={p['code']: 0 for p in context['parts']},
                part_scrap={p['code']: 0 for p in context['parts']}, matchable=0)


def replay(docs, as_of=None):
    balances, daily_keys, movements = {}, set(), []
    effective = [d for d in docs.values() if d['posted'] and (not as_of or d['posted']['data']['entry']['day'] <= as_of)]
    # Preserve original within-day business sequence through corrections.
    effective.sort(key=lambda d: (d['posted']['data']['entry']['day'], d['first_post_version']))
    for document in effective:
        event = document['posted']; entry = event['data']['entry']; context = event['data']['context']
        task_id = entry['task_id']; day = entry['day']; kind = entry['kind']; qty = entry['sets']
        b = balances.setdefault(task_id, empty_balance(context))
        before_completed, before_handed = b['completed'], b['handed']
        external = context['execution'] == 'outsourced'
        if kind == 'daily':
            key = (task_id, day)
            c.require(key not in daily_keys, '同一任务同日只能有一张有效日报，请更正原日报', 422)
            daily_keys.add(key)
            if entry['mode'] == 'parts':
                for part in entry['parts']:
                    b['loose'][part['code']] += part['good']
                    b['part_rejected'][part['code']] += part['rejected']
                    b['part_scrap'][part['code']] += part['scrap']
            else:
                b['produced'] += qty
            b['daily_rejected'] += entry['rejected']; b['daily_scrap'] += entry['scrap']
        elif kind == 'match':
            for part in context['parts']:
                b['loose'][part['code']] -= qty * part['pieces_per_set']
                c.require(b['loose'][part['code']] >= 0, '合格裁片不足，或更正影响了后续核套；请先更正后续记录', 422)
            b['produced'] += qty
        elif kind == 'return':
            c.require(external, '只有外发任务登记收回', 422)
            b['returned'] += qty
        elif kind == 'accept':
            c.require(external, '只有外发任务登记收回验收', 422)
            b['accepted'] += qty; b['rejected'] += entry['rejected']
        elif kind == 'handover':
            b['handed'] += qty
            if event['data'].get('handover_status') == 'pending_receipt':
                b['pending_receipt'] = b.get('pending_receipt', 0) + qty
            elif event['data'].get('handover_status') == 'received':
                b['received'] = b.get('received', 0) + qty
        b['claimed'] = b['produced'] if external else 0
        b['completed'] = b['accepted'] if external else b['produced']
        c.require(b['returned'] <= b['claimed'], '收回数量超过截至当日的外发报称完成数量', 422)
        c.require(b['accepted'] + b['rejected'] <= b['returned'], '验收数量超过截至当日的实际收回量', 422)
        c.require(b['handed'] <= b['completed'], '交接数量超过截至当日的合格可交接套数；先核对上游记录', 422)
        b['matchable'] = min((b['loose'][p['code']] // p['pieces_per_set'] for p in context['parts']), default=0)
        movements.append(dict(day=day, completed=b['completed']-before_completed, handed=b['handed']-before_handed))
    return balances, movements


def reported_totals(docs):
    # Include later reports when backfilling. The as-of balance is for display only.
    totals = {}
    for doc in docs.values():
        if doc['posted']:
            entry = doc['posted']['data']['entry']
            if entry['kind'] in {'daily', 'match'}:
                key = entry['task_id']
                totals[key] = totals.get(key, 0) + entry['sets']
    return totals


def has_output(entry):
    return entry['kind'] == 'daily' and (
        entry['sets'] + entry['rejected'] + entry['scrap'] > 0 or
        any(p['good'] + p['rejected'] + p['scrap'] for p in entry['parts']))


def started_on(docs, day):
    # Corrections, voids and backdated entries must affect the actual start.
    entries = (doc['posted']['data']['entry'] for doc in docs.values() if doc['posted'])
    return min((e['day'] for e in entries if e['day'] <= day and has_output(e)), default=None)


def active_tasks(data):
    published = data.get('planning', {}).get('published')
    if published:
        return published['tasks']
    task = data.get('unplanned_task')
    bom = data.get('bom')
    if (task and bom and task['dispatch_id'] == data['dispatch_id'] and
            task['bom_id'] == bom['id'] and task['bom_version'] == bom['version']
            and task['target_sets'] == data.get('target_sets')):
        return [task]
    return []


def first_output_task(db, data, entry, resource, version):
    # The first fact owns the execution reference. It never publishes a schedule.
    c.require(not data.get('planning', {}).get('published') and not data.get('unplanned_task'),
              '已有生产任务，请刷新后在原任务填报')
    c.require(data.get('bom') and data.get('target_sets'), '请先关联生产 BOM 并核定套数')
    c.require(entry['plan_version'] == version, '订单版本已变化，请重新填报')
    c.require(has_output(entry), '首次开工请填写实际产量', 422)
    c.require(all(t['task_id'] != entry['task_id'] for t in (data.get('planning', {}).get('draft') or {}).get('tasks', [])),
              '不能用未发布的草稿任务登记首次产量')
    ref = c.view(db, c.master(db, resource.id))
    c.require(ref['kind'] == 'resource' and ref['status'] == 'active' and ref['version'] == resource.version,
              '执行方已变更，请重新选择有效裁床资源')
    task = planning.PlanTask(
        task_id=entry['task_id'], name=ref['data']['name'], resource_id=resource.id,
        resource_version=resource.version, target_sets=data['target_sets'],
        preparation_workdays=ref['data'].get('preparation_workdays', 3),
        materials=[dict(row=i) for i, r in enumerate(data['bom']['data']['requirements']) if r['required_for_cutting']],
        days=[])
    record, = planning.validate_tasks(db, data, [task])
    record.update(version=version, dispatch_id=data['dispatch_id'],
                  bom_id=data['bom']['id'], bom_version=data['bom']['version'])
    data['unplanned_task'] = record


def view(db, line_id, as_of=None):
    order = db.get(CuttingOrder, line_id)
    c.require(order is not None and order.factory_id == c.FACTORY, '裁床订单不存在', 404)
    data = orders.revision(db, order)['data']
    history = events(db, line_id); docs = documents(history)
    balances, movements = replay(docs, as_of)
    today = as_of or planning.business_today().isoformat()
    published = data.get('planning', {}).get('published')
    tasks = []
    modes = {}
    for event in history:
        modes.setdefault(event['data']['entry']['task_id'], event['data']['entry']['mode'])
    for task in active_tasks(data):
        tasks.append(dict(task_id=task['task_id'], name=task['name'], execution=task['resource']['data']['execution'],
            mode=modes.get(task['task_id']), plan_version=published['version'] if published else task['version'],
            unplanned=not published, target_sets=task['target_sets'],
            actual_supply=task.get('actual_supply_date'),
            actual_review_pending=task.get('actual_review_pending', True),
            parts=data['bom']['data']['parts'] if data.get('bom') else [], historical=False,
            balance=balances.get(task['task_id'])))
    for event in history:
        task_id=event['data']['entry']['task_id']
        if any(t['task_id'] == task_id for t in tasks): continue
        context=event['data']['context']
        tasks.append(dict(task_id=task_id, name=context['task_name'], execution=context['execution'], mode=modes[task_id],
            plan_version=context['plan_version'], target_sets=context['task_target'], parts=context['parts'],
            historical=True, balance=balances.get(task_id)))
    completed=sum(b['completed'] for b in balances.values()); handed=sum(b['handed'] for b in balances.values())
    planned=sum(d['sets'] for t in (published or {}).get('tasks', []) for d in t['days'] if d['day'] <= today)
    months={}
    for t in (published or {}).get('tasks', []):
        for d in t['days']:
            if d['day'] <= today: months.setdefault(d['day'][:7], dict(planned=0, completed=0, handed=0))['planned'] += d['sets']
    for m in movements:
        bucket=months.setdefault(m['day'][:7], dict(planned=0, completed=0, handed=0))
        bucket['completed'] += m['completed']; bucket['handed'] += m['handed']
    totals = reported_totals(docs)
    for t in tasks:
        t['reported_sets'] = totals.get(t['task_id'], 0)
        first_post=next((e for e in history if e['action']=='post' and e['data']['entry']['task_id']==t['task_id']), None)
        t['settlement_context']=first_post['data']['context'] if first_post else None
    return dict(line_id=line_id, version=order.version, as_of=today, tasks=tasks, documents=list(docs.values()),
        summary=dict(order_sets=data.get('target_sets'), completed=completed, handed=handed, actual_delivery=handed,
            remaining=None if data.get('target_sets') is None else data['target_sets']-completed,
            planned=planned, plan_difference=handed-planned, completed_unhanded=completed-handed,
            day_completed=sum(m['completed'] for m in movements if m['day']==today),
            day_handed=sum(m['handed'] for m in movements if m['day']==today), months=months))


def apply(db, user, line_id, body, action):
    # Reuse order optimistic version and the enclosing factory lock, but corrections
    # may repair historical facts even after cancellation or a new dispatch.
    line, dispatch = orders.lock_source(db, line_id)
    order=db.get(CuttingOrder, line_id)
    c.require(order is not None and order.factory_id == c.FACTORY, '裁床订单不存在', 404)
    c.require(order.version == body.expected_version, '裁床记录已更新，请重新读取后操作')
    data=deepcopy(orders.revision(db, order)['data'])
    history=events(db, line_id); docs=documents(history); old=docs.get(body.document_id)
    c.require(not old or not old['voided'], '已作废记录不能重新启用，请另建业务记录')
    if old and old['posted'] and old['posted']['data'].get('handover_status') == 'received':
        c.require(action == 'review', '交接已签收，不能再修改或作废')
    reason = body.reason
    if action in {'void', 'review', 'discard'}:
        c.require(old is not None, '原记录不存在', 404)
        c.require(old['draft'] if action=='discard' else old['posted'], '没有可处理的草稿或生效记录')
        payload=deepcopy((old['draft'] if action=='discard' else old['posted'])['data'])
    else:
        entry=body.entry.model_dump(mode='json')
        c.require(entry['day'] <= planning.business_today().isoformat(), '实际生产日期不能晚于今天（北京时间）', 422)
        if body.initial_resource:
            c.require(action == 'post' and entry['kind'] == 'daily' and not old, '首次开工仅可提交新日报', 422)
            c.require(line.status == 'active' and dispatch.snapshot.get('status') == 'active'
                      and order.dispatch_id == dispatch.id and data['order'].get('status') == 'active',
                      '请先签收最新有效订单版本')
            c.require(not any(e['data']['entry']['task_id'] == entry['task_id'] for e in history),
                      '任务编号已使用，请重新读取订单')
            first_output_task(db, data, entry, body.initial_resource, order.version)
        if old:
            previous=(old['posted'] or old['draft'] or old['history'][0])['data']
            for key in ('task_id', 'mode', 'kind', 'plan_version'):
                c.require(entry[key] == previous['entry'][key], '更正不能改变原任务、报数方式、业务类型或来源计划', 422)
        first_post=next((e for e in history if e['action']=='post' and e['data']['entry']['task_id']==entry['task_id']), None)
        if old and old['posted']:
            context=deepcopy(old['posted']['data']['context'])
        elif entry['kind'] != 'daily' and first_post:
            # Existing loose pieces, completed sets and receipts must remain operable
            # after removal/cancellation. They cannot create a new daily production fact.
            context=deepcopy(first_post['data']['context'])
            c.require(entry['plan_version']==context['plan_version'], '请使用历史任务冻结的计划版本处理剩余数量', 422)
        else:
            c.require(order.dispatch_id==dispatch.id and data['order'].get('status')=='active', '请先签收最新有效订单版本')
            plan=data.get('planning', {}).get('published')
            if plan:
                c.require(plan['version']==entry['plan_version'], '请明确选择当前已发布计划')
                c.require(not planning.summary(db, data)['published_stale'], '计划依据已变更，请先复核并重新发布')
            else:
                c.require(data.get('unplanned_task') and data['unplanned_task']['version']==entry['plan_version'],
                          '请明确选择当前已发布计划')
                c.require(line.status == 'active' and not data.get('purchase_reconciliation_required'),
                          '订单已取消或采购需求待复核')
                c.require(active_tasks(data), '订单或 BOM 已变更，请先核对生产任务')
                c.validate_references(db, data['bom']['data'], publishing=True)
                c.require(not planning.resource_changed(db, {'tasks':[data['unplanned_task']]}),
                          '执行方已变更，请先核对生产任务')
            task=next((t for t in active_tasks(data) if t['task_id']==entry['task_id']), None)
            c.require(task is not None, '任务不属于当前发布计划', 422)
            context=dict(plan_version=entry['plan_version'], dispatch_id=data['dispatch_id'], bom_id=data['bom']['id'],
                bom_version=data['bom']['version'], parts=deepcopy(data['bom']['data']['parts']),
                task_name=task['name'], task_target=task['target_sets'], resource_id=task['resource_id'],
                resource_name=task['resource']['data']['name'], execution=task['resource']['data']['execution'],
                actual_issue_date=task.get('actual_issue_date'), actual_ready=task.get('actual_readiness_date'),
                actual_supply=task.get('actual_supply_date'), actual_review_pending=task.get('actual_review_pending', True))
            if not plan:
                context['unplanned'] = True
        for event in history:
            prior=event['data']
            if prior['entry']['task_id'] != entry['task_id']: continue
            c.require(prior['entry']['mode']==entry['mode'], '任务报数方式已固定，不能混用直接报套与裁片核套', 422)
            c.require(all(prior['context'][key]==context[key] for key in ('bom_id','bom_version','resource_id','execution')),
                '已有实绩的任务不能混入不同 BOM 或执行方，请在计划中另建任务', 422)
        if entry['kind']=='daily' and entry['mode']=='parts':
            c.require({p['code'] for p in entry['parts']}=={p['code'] for p in context['parts']}, '裁片日报须逐项覆盖冻结 BOM 部件，未产部件填零', 422)
        daily = entry['kind'] == 'daily'
        handover = entry['kind'] == 'handover'
        correcting = bool(old and old['posted'])
        if correcting or not (daily or handover):
            c.require(reason, '请填写更正原因' if correcting else '请填写本次操作说明', 422)
        payload = dict(entry=entry, context=context)
        if handover:
            if not reason:
                reason = '保存交接草稿' if action == 'save' else '交接下道'
            prior = old['posted']['data'] if correcting else None
            # A legacy client may submit a saved draft without the new optional field.
            source = (old['draft'] or old['posted']) if old else None
            if source and source['data']['entry'].get('recipient') and not entry.get('recipient'):
                entry['recipient'] = source['data']['entry']['recipient']
            if prior and not prior.get('handover_status'):
                c.require(not entry.get('recipient'), '历史交接不能补发至下道部门')
            if action == 'post':
                # A correction retains the original sender. The event actor identifies the editor.
                if correcting:
                    if prior.get('handover_status'):
                        payload['sender_id'] = prior.get('sender_id', old['posted']['actor_id'])
                    for key in ('sent_by', 'handover_status'):
                        if key in old['posted']['data']:
                            payload[key] = deepcopy(old['posted']['data'][key])
                else:
                    payload['sender_id'] = user.id
                    payload['sent_by'] = dict(username=user.username, name=user.display_name)
                    payload['handover_status'] = 'pending_receipt'
        if daily or entry['kind'] == 'match':
            supply = context.get('actual_supply')
            early = supply and entry['day'] < supply
            pending = context['actual_review_pending'] or not supply
            if pending or (early and not daily):
                c.require(entry['exception_reason'],
                          '领料或前置条件未核定，请填写异常说明' if pending else '提前核套，请填写异常说明', 422)
            if daily and not reason:
                reason = '保存日报草稿' if action == 'save' else ('未排期首次报产' if body.initial_resource else '提交日报')
            # Keep the automatic audit fact separate from an operator's note or correction.
            if daily and early and not pending and has_output(entry):
                payload['early_supply'] = supply
    if action in {'save', 'post', 'void'}:
        from app.services.cutting_period_guards import guard_days
        from app.services.cutting_settlement import guard_report
        guard_report(db, line_id, body.document_id, action)
        guard_days(db, payload['entry']['day'], old['posted']['data']['entry']['day'] if old and old['posted'] else None)
    event=dict(id=body.operation_id, version=order.version+1, document_id=body.document_id, action=action, data=payload,
               actor_id=user.id, created_at=datetime.now(UTC).isoformat(), reason=reason)
    prospective=documents(history+[event])
    if action in {'post', 'void'}:
        balances, _ = replay(prospective)
        # Validate the submitted revision, never demand new notes on immutable later facts.
        if action == 'post' and entry['kind'] in {'daily', 'match'}:
            if balances[entry['task_id']]['produced'] > context['task_target']:
                c.require(entry['exception_reason'], '累计超出任务目标，请填写异常说明', 422)
    first = data.get('unplanned_task')
    if first and action in {'void', 'discard'}:
        # Release the execution reference only after every live entry is gone.
        if not any(record and record['data']['entry']['task_id'] == first['task_id']
                   for doc in prospective.values() for record in (doc['posted'], doc['draft'])):
            data.pop('unplanned_task')
    db.add(Event(line_id=line_id, factory_id=c.FACTORY, **event))
    # No stock or cost mutation; source re-receipt cannot erase the separate ledger.
    orders.append(db, user, order, data, reason)
    return view(db, line_id)
