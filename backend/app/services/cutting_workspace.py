"""Read-only workspace projections over the existing cutting evidence.

No new ledger, stock mutation or grant. Totals are calculated before pagination;
financial sources are removed before searching/paging for unauthorized readers.
"""
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace
from decimal import Decimal, ROUND_HALF_UP, localcontext
from sqlalchemy import select, func, literal, union_all, cast, JSON, inspect, DateTime, case
from app.models.cutting_ops import (
    CuttingMaster, CuttingRevision, CuttingOrder, CuttingOrderRevision,
    CuttingProductionEvent,
)
from app.models.cutting_material_usage import CuttingMaterialEvent
from app.models.cutting_period import CuttingPeriodEvent
from app.models.cutting_settlement import CuttingSettlementEvent
from app.models.cutting_payment import CuttingPaymentEvent
from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
from app.models.warehouse_operations import WarehouseOperation
from app.services import cutting_ops as c, cutting_orders as orders, cutting_planning as plans
from app.services import cutting_reporting as reporting, cutting_usage as usage
from app.services.transaction_lock import lock_transaction
from app.services import cutting_read_batch


def paged(rows, page, *, page_size=50, **extra):
    return dict(data=rows[(page-1)*page_size:page*page_size], total=len(rows), page=page, page_size=page_size, **extra)


def sources(db, q=''):
    newest = select(OrderLedgerDispatch.line_id, func.max(OrderLedgerDispatch.version).label('version')).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting'
    ).group_by(OrderLedgerDispatch.line_id).subquery()
    query = select(OrderLedgerDispatch, CuttingOrder, CuttingOrderRevision).join(newest,
        (newest.c.line_id == OrderLedgerDispatch.line_id) & (newest.c.version == OrderLedgerDispatch.version)
    ).join(OrderLedgerLine).outerjoin(CuttingOrder, CuttingOrder.line_id == OrderLedgerDispatch.line_id).outerjoin(
        CuttingOrderRevision, (CuttingOrderRevision.line_id == CuttingOrder.line_id) &
        (CuttingOrderRevision.version == CuttingOrder.version)
    ).where(OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting')
    if q.strip():
        query = query.where(OrderLedgerLine.reference_no.contains(q.strip(), autoescape=True) |
                            OrderLedgerLine.product_no.contains(q.strip(), autoescape=True))
    yield from orders.planning_rows(db, query.order_by(OrderLedgerDispatch.created_at.desc(), OrderLedgerDispatch.id))


def order_identity(dispatch):
    return dict(line_id=dispatch.line_id, order_no=dispatch.snapshot.get('reference_no', ''),
        customer=dispatch.snapshot.get('customer_name', ''), item_no=dispatch.snapshot.get('product_no', ''))


def production_sources(db, q='', *, snapshot=None):
    ready = reporting.schema_ready(db.connection()) if snapshot is not None else True
    for batch in cutting_read_batch.batches(sources(db, q)):
        ids = [order.line_id for _, order, revision in batch if order and revision
               and (snapshot is None or order.line_id in snapshot['issues'])]
        docs, versions = cutting_read_batch.production(db, ids, revisions=snapshot is not None) if ready else ({}, {})
        if snapshot is not None:
            snapshot['production'] = (ready, docs, versions)
        for dispatch, order, revision in batch:
            yield dispatch, order, revision, docs.get(order.line_id, {}) if order else {}


def production_ledger(db, q, report_status, page, changes_only=False):
    """Classify the whole order from effective production and handover facts before paging."""
    c.require(reporting.schema_ready(db.connection()), '生产台账尚未就绪', 503)
    lock_transaction(db, 'cutting-master', c.FACTORY)
    stats = dict(all=0, reported=0, unreported=0)
    counts = dict(unfinished=0, unreported=0, in_progress=0, awaiting_handover=0, completed=0)
    rows = []
    total = 0
    for dispatch, order, revision, docs in production_sources(db, q):
        if changes_only and (not order or order.dispatch_id == dispatch.id):
            continue
        reported = any(d['posted'] and d['posted']['data']['entry']['kind'] == 'daily' for d in docs.values())
        c.require(order is None or revision is not None, '裁床订单版本不存在', 404)
        balances, _ = reporting.replay(docs)
        completed = sum(b['completed'] for b in balances.values())
        handed = sum(b['handed'] for b in balances.values())
        target = revision.data.get('target_sets') if revision else None
        if not reported:
            state = 'unreported'
        elif not target or completed < target:
            state = 'in_progress'
        elif handed < completed:
            state = 'awaiting_handover'
        else:
            state = 'completed'
        stats['all'] += 1
        stats['reported' if reported else 'unreported'] += 1
        counts[state] += 1
        if state != 'completed':
            counts['unfinished'] += 1
        # Preserve the original all/reported filters for existing callers.
        matches = (report_status in ('all', state) or (report_status == 'reported' and reported)
                   or (report_status == 'unfinished' and state != 'completed'))
        if not matches:
            continue
        total += 1
        if not (page-1)*50 < total <= page*50:
            continue
        current = None if revision is None else dict(version=revision.version, data=revision.data,
            actor_id=revision.actor_id, created_at=revision.created_at, reason=revision.reason)
        row = orders.view(db, dispatch, (order, current))
        row['production'] = dict(reported=reported, completed=completed, handed=handed)
        rows.append(row)
    return dict(data=rows, total=total, page=page, page_size=50, report_counts=stats, ledger_counts=counts)


def scheduling(db, q='', status='', bucket='', page=1, plan_status=''):
    lock_transaction(db, 'cutting-master', c.FACTORY)
    from app.services.cutting_materials import receipt_reader
    receipt_entries = receipt_reader(db)
    statuses = orders.workflow_filter_statuses(status)
    stats = dict(total=0, scheduled=0, unscheduled=0, partial=0, review=0)
    rows = []
    for dispatch, order, revision in sources(db, q):
        if dispatch.snapshot.get('status') == 'cancelled':
            continue
        data = revision.data if revision else {}
        needs = order is None or order.dispatch_id != dispatch.id
        if statuses and orders.workflow_status(data, dispatch.snapshot.get('status'), needs) not in statuses:
            continue
        summary = plans.summary(db, data, needs, receipt_entries=receipt_entries)
        if plan_status and plan_status not in summary['states']:
            continue
        published = data.get('planning', {}).get('published') or {}
        quantity = sum(d['sets'] for t in published.get('tasks', []) for d in t['days'])
        scheduled = bool(quantity and not summary['published_stale'])
        partial = scheduled and quantity < (data.get('target_sets') or 0)
        stats['total'] += 1
        stats['scheduled' if scheduled else 'unscheduled'] += 1
        stats['partial'] += int(partial)
        stats['review'] += int(summary['published_stale'])
        if bucket and not {'all': True, 'scheduled': scheduled, 'unscheduled': not scheduled, 'partial': partial}.get(bucket):
            continue
        if (page-1)*50 <= len(rows) < page*50:
            current = None if revision is None else dict(version=revision.version, data=data,
                actor_id=revision.actor_id, created_at=revision.created_at, reason=revision.reason)
            rows.append(orders.view(db, dispatch, (order, current), summary))
        else:
            rows.append(None)
    return dict(data=[r for r in rows[(page-1)*50:page*50] if r is not None], total=len(rows),
                page=page, page_size=50, stats=stats)


def daily_document(docs, task_id, date):
    draft_id = None
    for document_id, document in docs.items():
        for kind in ('posted', 'draft'):
            event = document.get(kind)
            entry = event['data']['entry'] if event else {}
            if entry.get('kind') == 'daily' and entry.get('task_id') == task_id and entry.get('day') == date:
                if kind == 'posted':
                    return document_id
                draft_id = document_id
    return draft_id


def task_evidence(docs, date):
    """Keep the original reporting mode and settlement plan across later replans."""
    modes, first_posts, reported_days, handover_drafts = {}, {}, {}, {}
    for document_id, doc in docs.items():
        for event in doc['history']:
            entry = event['data']['entry']
            task_id = entry['task_id']
            modes.setdefault(task_id, entry['mode'])
            if event['action'] == 'post' and (
                task_id not in first_posts or event['version'] < first_posts[task_id]['version']
            ):
                first_posts[task_id] = event
        if doc['posted']:
            entry = doc['posted']['data']['entry']
            if entry['kind'] == 'daily':
                reported_days.setdefault(entry['task_id'], set()).add(entry['day'])
        if doc['draft']:
            entry = doc['draft']['data']['entry']
            if entry['kind'] == 'handover' and entry['day'] == date:
                handover_drafts[entry['task_id']] = document_id
    return modes, first_posts, reported_days, handover_drafts


def task_board(db, day, q='', execution='', scope='daily', page=1):
    c.require(reporting.schema_ready(db.connection()), '每日填数依据尚未就绪', 503)
    lock_transaction(db, 'cutting-master', c.FACTORY)
    from app.services.cutting_materials import receipt_reader
    receipt_entries = receipt_reader(db)
    all_rows = []
    order_rows = []
    by_order = scope in {'orders', 'production_orders'}
    production_only = scope == 'production_orders'
    attention = []
    previous = (day-timedelta(days=1)).isoformat()
    date = day.isoformat()
    today = plans.business_today().isoformat()
    order_changes = 0
    for dispatch, order, revision, docs in production_sources(db, q):
        group = None
        cancelled = dispatch.snapshot.get('status') == 'cancelled'
        if by_order and not cancelled:
            data = revision.data if revision else {}
            group = dict(**order_identity(dispatch),
                         version=order.version if order else 0, reasons=[], handed=0, unhanded=0,
                         product_name=dispatch.snapshot.get('product_name_zh') or dispatch.snapshot.get('product_name_en') or '',
                         target_sets=data.get('target_sets'), quantity=dispatch.snapshot.get('quantity'),
                         unit=dispatch.snapshot.get('order_unit'), needs_receipt=not order or order.dispatch_id != dispatch.id,
                         has_bom=bool(data.get('bom')), reconciliation=bool(data.get('purchase_reconciliation_required')),
                         started_on=reporting.started_on(docs, date), completed=0, task_rows=[], stale=False,
                         scheduled=False)
            if not order or not revision:
                if not production_only and not execution:
                    order_rows.append(group)
        if not order or not revision:
            continue
        order_changes += int(order.dispatch_id != dispatch.id)
        data = revision.data
        published = data.get('planning', {}).get('published') or {}
        summary = plans.summary(db, data, order.dispatch_id != dispatch.id, receipt_entries=receipt_entries)
        balances, _ = reporting.replay(docs, date)
        before, _ = reporting.replay(docs, previous)
        totals = reporting.reported_totals(docs)
        modes, first_posts, reported_days, handover_drafts = task_evidence(docs, date)
        task_map = {t['task_id']: t for t in reporting.active_tasks(data)}
        stale_work = not published and data.get('unplanned_task') and (
            not task_map or order.dispatch_id != dispatch.id or data.get('purchase_reconciliation_required')
            or plans.resource_changed(db, {'tasks': [data['unplanned_task']]}))
        stale = summary['published_stale'] or bool(stale_work)
        valid = not cancelled and not stale
        # Whole-order totals must include tasks outside the executor filter and page.
        completed = sum(b['completed'] for b in balances.values())
        handed = sum(b['handed'] for b in balances.values())
        progress = dict(completed=completed, handed=handed, target_sets=data.get('target_sets'),
                        product_name=dispatch.snapshot.get('product_name_zh') or dispatch.snapshot.get('product_name_en') or '',
                        requested_ship_date=dispatch.snapshot.get('requested_ship_date'))
        # Filter order cards only. Reminders still include outstanding historical work.
        if production_only and 'published' not in summary['states']:
            group = None
        if group is not None:
            group.update(stale=stale, completed=completed, handed=handed, unhanded=completed-handed,
                         scheduled=bool(valid and any(t['days'] for t in task_map.values())))
        line_reasons = []
        line_unhanded = 0
        task_ids = dict.fromkeys([*task_map, *balances])
        for task_id in task_ids:
            task = task_map.get(task_id)
            balance = balances.get(task_id, {})
            context = balance.get('context', {})
            executor = context.get('execution') or (task['resource']['data']['execution'] if task else '')
            if execution and execution != executor:
                continue
            days = task['days'] if task else []
            planned = sum(d['sets'] for d in days if d['day'] == date) if valid else 0
            effective = [d['posted'] for d in docs.values() if d['posted'] and
                d['posted']['data']['entry']['task_id'] == task_id and d['posted']['data']['entry']['day'] == date]
            daily_dates = reported_days.get(task_id, set())
            reported = date in daily_dates
            # Pin the exact original document so a long history cannot turn a
            # quick correction into a second daily report on page one.
            daily_document_id = daily_document(docs, task_id, date)
            due = max((d['day'] for d in days), default='')
            reasons = []
            if not cancelled and stale and (task or stale_work):
                reasons.append('计划依据已变更')
            target = task['target_sets'] if task else context.get('task_target', 0)
            # Keep the published quantities visible without inventing a zero report.
            completed_before = target > 0 and before.get(task_id, {}).get('completed', 0) >= target
            next_day = min((d['day'] for d in days if d['day'] > date and d['sets'] > 0), default=None) if valid else None
            finished_early = bool((planned or next_day) and completed_before and not reported and not daily_document_id)
            if task and valid and due and due < min(date, today) and balance.get('completed', 0) < target:
                reasons.append('计划已逾期未完成')
            if planned and not finished_early and task.get('actual_review_pending', True):
                reasons.append('物料及前置条件待实际核定')
            if balance.get('returned', 0) > balance.get('accepted', 0) + balance.get('rejected', 0):
                reasons.append('外发收回待验收')
            # Prioritize the selected day. A completed task needs no synthetic zero
            # report on subsequent plan days, even when today's plan is empty.
            missing_day = None
            if valid and task and not completed_before:
                if planned and date < today and not reported:
                    missing_day = date
                elif balance.get('completed', 0) < target:
                    missing_day = min((d['day'] for d in days if d['sets'] > 0
                                       and d['day'] < min(date, today) and d['day'] not in daily_dates),
                                      default=None)
            if missing_day:
                reasons.append('已结束业务日未填报')
            old = before.get(task_id, {})
            first_post = first_posts.get(task_id)
            settlement_version = first_post['data']['context']['plan_version'] if first_post else None
            plan_version = (published or task)['version'] if task else settlement_version
            unhanded = balance.get('completed', 0) - balance.get('handed', 0)
            line_unhanded += unhanded
            line_reasons.extend(reason for reason in reasons if reason not in line_reasons)
            all_rows.append(dict(**order_identity(dispatch), task_id=task_id, order_progress=progress,
                version=order.version, plan_version=plan_version, settlement_version=settlement_version,
                mode=modes.get(task_id), reported_sets=totals.get(task_id, 0),
                actual_supply=task.get('actual_supply_date') if task else context.get('actual_supply'),
                actual_review_pending=(task or context).get('actual_review_pending', True),
                handover_draft_id=handover_drafts.get(task_id), unhanded=unhanded, missing_day=missing_day,
                task_name=task['name'] if task else context.get('task_name', task_id),
                resource_name=context.get('resource_name') or (task['resource']['data']['name'] if task else ''),
                execution=executor, planned=planned, reported=reported, has_fact=bool(effective),daily_document_id=daily_document_id,
                day_completed=balance.get('completed', 0)-old.get('completed', 0),
                day_handed=balance.get('handed', 0)-old.get('handed', 0),
                completed=balance.get('completed', 0), target_sets=target,
                returned=balance.get('returned', 0), accepted=balance.get('accepted', 0),
                finished_early=finished_early, next_plan_day=next_day, handed=balance.get('handed', 0),
                pending_receipt=balance.get('pending_receipt', 0), received=balance.get('received', 0),
                historical=not task or not valid, reasons=reasons))
            if group is not None and task and (not production_only or any(d['sets'] > 0 for d in days)):
                group['task_rows'].append(all_rows[-1])
        if line_reasons or line_unhanded:
            attention.append(dict(line_id=order.line_id, reasons=line_reasons, unhanded=line_unhanded))
        if group is not None and (group['task_rows'] or (not production_only and not execution)):
            group['reasons'] = line_reasons
            order_rows.append(group)
    daily = [r for r in all_rows if r['planned'] > 0]
    required = [r for r in daily if not r['finished_early']]
    # A planned task can also need handover, acceptance and exception handling.
    # Count that task once across the full result, before scope filtering/pagination.
    pending_tasks = sum(
        1 for row in all_rows
        if (row['planned'] and not row['finished_early'] and not row['reported'])
        or row['unhanded'] > 0 or row['reasons']
    )
    stats = dict(pending_tasks=pending_tasks, tasks=len(required), reported=sum(r['reported'] for r in required),
        unreported=sum(not r['reported'] for r in required), planned=sum(r['planned'] for r in daily),
        completed=sum(r['day_completed'] for r in all_rows), handed=sum(r['day_handed'] for r in all_rows),
        abnormal=sum(bool(r['reasons']) for r in all_rows), order_changes=order_changes,
        abnormal_orders=sum(bool(a['reasons']) for a in attention),
        waiting_handover=sum(r['unhanded'] > 0 for r in all_rows), unhanded=sum(r['unhanded'] for r in all_rows),
        waiting_acceptance=sum('外发收回待验收' in r['reasons'] for r in all_rows),
        unplanned_facts=sum(r['has_fact'] and not r['planned'] for r in all_rows))
    if by_order:
        # Page on orders. Keep actual tasks for the workbench's existing quick links.
        result = paged(order_rows, page, stats=stats, day=date, attention=attention)
        result['orders'] = result['data']
        result['data'] = [t for row in result['orders'] for t in row['task_rows']]
        return result
    rows = [r for r in all_rows if
        (scope == 'daily' and r['planned']) or
        (scope == 'handover' and r['unhanded'] > 0) or
        (scope == 'acceptance' and '外发收回待验收' in r['reasons']) or
        (scope == 'abnormal' and r['reasons']) or
        (scope == 'unreported' and r['planned'] and not r['reported'] and not r['finished_early']) or
        (scope == 'advance' and not r['planned'] and r['next_plan_day'] and not r['historical']
         and (r['completed'] < r['target_sets'] or r['handed'] < r['completed'] or r['has_fact'] or r['daily_document_id'])) or
        # Posted daily reports include early and unscheduled work. A handover alone is not a report.
        (scope == 'reported' and r['reported']) or
        (scope == 'history' and r['has_fact'] and not r['planned'])]
    return paged(rows, page, stats=stats, day=date, attention=attention)


def material_snapshot(db):
    usage.ensure_schema(db)
    usage.wh.ensure_schema(db)
    lock_transaction(db, 'cutting-master', c.FACTORY)
    usage.wh.procurement.lock_factory(db)
    _, entries = usage.wh.projection(db, 'fabric')
    history = usage.events(db)
    return material_index(entries, history)


def material_index(entries, history):
    """Pure replay/indexing over captured evidence, with no session or cache."""
    docs, balances = usage.replay(entries, history)
    by_issue, by_document, by_history, by_price = {}, {}, {}, {}
    for issue in entries.values():
        if issue['kind'] == 'ISSUE':
            request = entries.get(issue['data'].get('original_id'), {})
            line = request.get('data', {}).get('cutting_request', {}).get('line_id')
            if line:
                by_issue.setdefault(line, []).append(issue)
    for identifier, doc in docs.items():
        by_document.setdefault(doc['history'][0]['line_id'], []).append((identifier, doc))
    for event in history:
        by_history.setdefault(event['line_id'], []).append(event)
        if event['action'] == 'price':
            by_price.setdefault(event['data']['context']['root_batch_id'], []).append(event)
    return dict(projection=(entries, history, docs, balances, usage.prices(history)),
        issues=by_issue, documents=by_document, history=by_history, prices=by_price,
        revision=max((e['version'] for e in history), default=0))


def capture_materials(db, q='', *, costs=False):
    # Capture all cross-ledger inputs under the existing cutting -> fabric
    # locks. Replay and presentation need no writer reservation or ORM access.
    usage.ensure_schema(db)
    usage.wh.ensure_schema(db)
    lock_transaction(db, 'cutting-master', c.FACTORY)
    usage.wh.procurement.lock_factory(db)
    stock = usage.wh.initial_stock(db, 'fabric')
    documents = [usage.wh.entry_data(row) for row in usage.wh.documents(db, 'fabric')]
    history = usage.events(db)
    newest = select(OrderLedgerDispatch.line_id, func.max(OrderLedgerDispatch.version).label('version')).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting'
    ).group_by(OrderLedgerDispatch.line_id).subquery()
    query = select(OrderLedgerDispatch).join(newest,
        (newest.c.line_id == OrderLedgerDispatch.line_id) & (newest.c.version == OrderLedgerDispatch.version)
    ).join(OrderLedgerLine).join(CuttingOrder, CuttingOrder.line_id == OrderLedgerDispatch.line_id).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting')
    if q.strip():
        query = query.where(OrderLedgerLine.reference_no.contains(q.strip(), autoescape=True) |
                            OrderLedgerLine.product_no.contains(q.strip(), autoescape=True))
    query = query.order_by(OrderLedgerDispatch.created_at.desc(), OrderLedgerDispatch.id)
    if costs:
        selected = db.execute(query.add_columns(CuttingOrderRevision.line_id).outerjoin(
            CuttingOrderRevision, (CuttingOrderRevision.line_id == CuttingOrder.line_id) &
            (CuttingOrderRevision.version == CuttingOrder.version))).all()
        identities = [order_identity(row) for row, _ in selected]
        production_ids = [row.line_id for row, current_revision in selected if current_revision is not None]
    else:
        identities = [order_identity(row) for row in db.scalars(query)]
    production = None
    if costs:
        ready = reporting.schema_ready(db.connection())
        docs, versions = cutting_read_batch.production(db, production_ids, revisions=True) if ready else ({}, {})
        # Allocation needs only .data for its exact line/plan-version checks.
        # Do not retain ORM objects that can lazily read after rollback.
        production = (ready, docs, {key: SimpleNamespace(data=row.data) for key, row in versions.items()})
    db.rollback()
    entries = {}
    sources = usage.wh.SourceIndex()
    for document in documents:
        usage.wh.apply_entry(stock, entries, document, 'fabric', sources)
    snapshot = material_index(entries, history)
    if production is not None:
        snapshot['production'] = production
    return identities, snapshot


def inventory(db, q='', execution='', page=1, view='issues', *, day=None, material=None, line_id=None, positive_only=False):
    if line_id is not None:
        c.require(view == 'orders' and material is not None, '请指定订单明细对应的物料', 422)
    if view == 'order-balances':
        c.require(material is not None, '请先选择物料', 422)
    if view in {'stock', 'order-balances'} or (view == 'orders' and (day is not None or material is not None)):
        today = usage.wh.business_now().date()
        day = day or today
        c.require(day <= today, '业务日期不能晚于今天', 422)
        if view == 'stock':
            identities, snapshot = capture_materials(db)
            return stock_inventory(identities, snapshot, day.isoformat(), q, page, positive_only=positive_only)
        if view == 'order-balances' or line_id is not None:
            identities, snapshot = capture_materials(db)
            matches, selected = material_order_requests(identities, snapshot, day.isoformat(), material, q, execution, line_id)
            if view == 'order-balances':
                return order_balances(identities, snapshot, matches, selected, day.isoformat(), page)
            return order_material_summary(identities, snapshot, day.isoformat(), execution, page,
                                          material=material, selection=(matches, selected))
        identities, snapshot = capture_materials(db, q)
        return order_material_summary(identities, snapshot, day.isoformat(), execution, page, material=material)
    identities, snapshot = capture_materials(db, q)
    rows = []
    units = {}
    for identity in identities:
        if identity['line_id'] not in snapshot['issues']:
            continue
        ledger = usage.read(None, identity['line_id'], _snapshot=snapshot)
        for issue in ledger['issues']:
            if issue['reversed'] or (execution and issue['context']['execution'] != execution):
                continue
            row = dict(**identity, **issue)
            row['unsigned_quantity'] = usage.wh.text(Decimal(issue['issued_quantity'])-Decimal(issue['received_quantity']))
            rows.append(row)
            totals = units.setdefault(issue['context']['unit'], {k: Decimal(0) for k in
                ('received_quantity', 'returned_quantity', 'consumed_quantity', 'loss_quantity', 'remaining_quantity', 'unsigned_quantity')})
            with localcontext() as ctx:
                ctx.prec = 60
                for key in totals:
                    totals[key] += Decimal(row[key])
    if view == 'orders':
        grouped = {}
        quantities = ('issued_quantity','received_quantity','returned_quantity','consumed_quantity','loss_quantity','remaining_quantity','unsigned_quantity')
        for row in rows:
            context = row['context']
            key = material_summary_key(context, context['unit'])
            target = grouped.setdefault(key, dict(row, issue_id='|'.join(map(str,key)), issue_count=0,
                **{k:'0' for k in quantities}))
            target['issue_count'] += 1
            with localcontext() as ctx:
                ctx.prec=60
                for field in quantities:
                    target[field] = usage.wh.text(Decimal(target[field])+Decimal(row[field]))
        rows = list(grouped.values())
    return paged(rows, page, units={unit: {k: usage.wh.text(v) for k, v in totals.items()} for unit, totals in units.items()})


def material_summary_key(context, unit):
    material = context['warehouse_material']
    return (context['line_id'], context['dispatch_id'], context['bom_id'], context['bom_version'],
            context['task_id'], context['resource_id'], context['resource_version'], material['id'], material['revision'], unit)


def dated_material_requests(identities, entries, day):
    order_ids = {identity['line_id'] for identity in identities}
    return {entry['id']: entry for entry in entries.values()
            if entry['kind'] == 'REQUEST' and not entry.get('reversed') and entry['business_date'] <= day
            and entry['data'].get('cutting_request', {}).get('line_id') in order_ids}


def dated_material_positions(identities, snapshot, requests, day):
    entries, history, docs, _, _ = snapshot['projection']
    issues = {issue['id']: issue for identity in identities for issue in snapshot['issues'].get(identity['line_id'], [])
              if not issue.get('reversed') and issue['business_date'] <= day and issue['data']['original_id'] in requests}
    return issues, usage.wh.cutting_return_positions(issues, entries, docs, history, day) if issues else {}


def stock_material(request):
    data = request['data']
    frozen = data['cutting_request']['warehouse_material']
    spec, color = frozen.get('spec') or '', frozen.get('color') or ''
    identity = (frozen['id'], data['item_code'], spec, color, data['unit'])
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    return dict(key=key, code=data['item_code'], name=data['item_name'], spec=spec, color=color, unit=data['unit'])


def stock_inventory(identities, snapshot, day, q, page, *, positive_only=False):
    entries, *_ = snapshot['projection']
    requests = dated_material_requests(identities, entries, day)
    issues, positions = dated_material_positions(identities, snapshot, requests, day)
    materials = {identifier: stock_material(request) for identifier, request in requests.items()}
    grouped, matching = {}, set()
    keyword = q.strip().casefold()
    with localcontext() as precision:
        precision.prec = 60
        for identifier, issue in issues.items():
            request_id = issue['data']['original_id']
            material = materials[request_id]
            frozen = requests[request_id]['data']['cutting_request']
            key = material['key']
            if keyword in material['code'].casefold() or keyword in material['name'].casefold():
                matching.add(key)
            group = grouped.setdefault(key, dict(material=material, revision=-1, internal=Decimal(0), outsourced=Decimal(0)))
            revision = frozen['warehouse_material']['revision']
            if revision > group['revision']:
                group.update(material=material, revision=revision)
            group[frozen['execution']] += positions[identifier]['remaining']
        rows = [dict(**group['material'], internal_quantity=usage.wh.text(group['internal']),
                     outsourced_quantity=usage.wh.text(group['outsourced']),
                     total_quantity=usage.wh.text(group['internal'] + group['outsourced']))
                for key, group in grouped.items()
                if key in matching and (not positive_only or group['internal'] + group['outsourced'] > 0)]
    rows.sort(key=lambda row: (row['code'], row['spec'], row['color'], row['unit'], row['key']))
    return paged(rows, page, day=day)


def material_order_requests(identities, snapshot, day, material, q, execution, line_id):
    """Use the same date, storage and search scope for the list and its evidence."""
    entries, *_ = snapshot['projection']
    orders_by_id = {row['line_id']: row for row in identities}
    keyword = q.strip().casefold()
    selected, requests = None, {}
    for identifier, request in dated_material_requests(identities, entries, day).items():
        item = stock_material(request)
        if item['key'] != material:
            continue
        selected = item
        frozen = request['data']['cutting_request']
        row = orders_by_id[frozen['line_id']]
        if line_id is not None and row['line_id'] != line_id:
            continue
        if execution and frozen['execution'] != execution:
            continue
        terms = (row['order_no'], row['item_no'], frozen.get('resource_name'))
        if keyword and not any(keyword in str(value or '').casefold() for value in terms):
            continue
        requests[identifier] = request
    return requests, selected


def order_balances(identities, snapshot, requests, material, day, page):
    issues, positions = dated_material_positions(identities, snapshot, requests, day)
    groups = {}
    totals = {'internal': Decimal(0), 'outsourced': Decimal(0)}
    with localcontext() as precision:
        precision.prec = 60
        for request in requests.values():
            frozen = request['data']['cutting_request']
            group = groups.setdefault(frozen['line_id'], dict(received=Decimal(0), remaining=Decimal(0), locations={}))
            location = frozen['execution'], frozen.get('resource_name', '')
            group['locations'][location] = dict(execution=location[0], name=location[1])
        for identifier, issue in issues.items():
            frozen = requests[issue['data']['original_id']]['data']['cutting_request']
            position = positions[identifier]
            group = groups[frozen['line_id']]
            group['received'] += position['received']
            group['remaining'] += position['remaining']
            totals[frozen['execution']] += position['remaining']
        ordered = sorted((row for row in identities if row['line_id'] in groups),
                         key=lambda row: (-groups[row['line_id']]['remaining'], row['order_no'] or '', row['line_id']))
        rows = []
        for identity in ordered:
            group = groups[identity['line_id']]
            received, remaining = group['received'], group['remaining']
            percent = (remaining * 100 / received).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP) if received else None
            rows.append(dict(**identity, received_quantity=usage.wh.text(received), remaining_quantity=usage.wh.text(remaining),
                             remaining_percent=usage.wh.text(percent) if percent is not None else None,
                             locations=list(group['locations'].values())))
        return paged(rows, page, page_size=20, day=day, material=material, internal_quantity=usage.wh.text(totals['internal']),
                     outsourced_quantity=usage.wh.text(totals['outsourced']), total_quantity=usage.wh.text(sum(totals.values())))


def order_material_summary(identities, snapshot, day, execution, page, *, material=None, selection=None):
    entries, *_ = snapshot['projection']
    requests_by_line, requests = {}, {}
    selected_material = None
    if selection is not None:
        requests, selected_material = selection
    else:
        for identifier, request in dated_material_requests(identities, entries, day).items():
            frozen = request['data']['cutting_request']
            if material:
                identity = stock_material(request)
                if identity['key'] != material:
                    continue
                selected_material = identity
            if not execution or frozen['execution'] == execution:
                requests[identifier] = request
    for request in requests.values():
        requests_by_line.setdefault(request['data']['cutting_request']['line_id'], []).append(request)
    issues, positions = dated_material_positions(identities, snapshot, requests, day)
    issue_lists = {}
    for identifier, issue in issues.items():
        position = positions[identifier]
        context = usage.issue_context(entries, identifier)
        issue_lists.setdefault(issue['data']['original_id'], []).append(dict(
            id=identifier, day=issue['business_date'], quantity=issue['data']['quantity'],
            batch_id=context['root_batch_id'], lot=context['lot'], roll_no=context['roll_no'], location=context['location'],
            received_quantity=usage.wh.text(position['received']), returnable_quantity=usage.wh.text(position['returnable']),
            return_reason=position['reason'], receipts=[dict(id=row['id'], day=row['business_date'], quantity=row['data']['quantity'])
                                                       for row in position['receipts']]))

    quantities = ('requested_quantity', 'issued_quantity', 'received_quantity', 'returned_quantity',
                  'consumed_quantity', 'loss_quantity', 'remaining_quantity', 'unsigned_quantity', 'returnable_quantity')
    grouped, units = {}, {}
    with localcontext() as precision:
        precision.prec = 60
        for identity in identities:
            for request in requests_by_line.get(identity['line_id'], []):
                data = request['data']
                frozen, unit = data['cutting_request'], data['unit']
                key = material_summary_key(frozen, unit)
                if key not in grouped:
                    context = dict(frozen, unit=unit, item_code=data['item_code'], item_name=data['item_name'],
                                   lot='', roll_no='', location='', root_batch_id='')
                    grouped[key] = dict(**identity, context=context, issue_id='|'.join(map(str, key)), reversed=False,
                                        requests=[], issue_count=0, **dict.fromkeys(quantities, Decimal(0)))
                group = grouped[key]
                request_issues = issue_lists.get(request['id'], [])
                group['requests'].append(dict(id=request['id'], day=request['business_date'], quantity=data['quantity'], issues=request_issues))
                group['requested_quantity'] += Decimal(data['quantity'])
                group['issue_count'] += len(request_issues)
                for issue in request_issues:
                    position = positions[issue['id']]
                    issued = Decimal(issue['quantity'])
                    group['issued_quantity'] += issued
                    group['unsigned_quantity'] += issued - position['received']
                    for name in ('received', 'returned', 'consumed', 'loss', 'remaining', 'returnable'):
                        group[f'{name}_quantity'] += position[name]
        for group in grouped.values():
            total = units.setdefault(group['context']['unit'], dict.fromkeys(quantities, Decimal(0)))
            for field in quantities:
                total[field] += group[field]
                group[field] = usage.wh.text(group[field])
    return paged(list(grouped.values()), page, day=day,
                 units={unit: {key: usage.wh.text(value) for key, value in sums.items()} for unit, sums in units.items()},
                 **({'material': selected_material} if material else {}))


def cost_overview(db, q='', page=1):
    identities, snapshot = capture_materials(db, q, costs=True)
    rows, currencies = [], {}
    pending = 0
    for identity in identities:
        if identity['line_id'] not in snapshot['issues']:
            continue
        ledger = usage.read(None, identity['line_id'], show_costs=True, _snapshot=snapshot)
        if not ledger['issues']:
            continue
        pending += ledger['pending_pricing']
        normal, loss = {}, {}
        for group in ledger['cost_summary']['tasks']:
            for currency, values in group['costs'].items():
                with localcontext() as ctx:
                    ctx.prec = 60
                    normal[currency] = normal.get(currency, Decimal(0)) + Decimal(values['normal'])
                    loss[currency] = loss.get(currency, Decimal(0)) + Decimal(values['loss'])
        groups = ledger.get('cost_allocation', {}).get('groups', [])
        completed, wip, incomplete = {}, {}, set()
        for group in groups:
            for currency, values in group['costs'].items():
                if values['completed'] is None or values['wip'] is None:
                    incomplete.add(currency)
                else:
                    with localcontext() as ctx:
                        ctx.prec = 60
                        completed[currency] = completed.get(currency, Decimal(0))+Decimal(values['completed'])
                        wip[currency] = wip.get(currency, Decimal(0))+Decimal(values['wip'])
        for currency in normal:
            total = currencies.setdefault(currency, dict(normal=Decimal(0), loss=Decimal(0), completed=Decimal(0), wip=Decimal(0)))
            with localcontext() as ctx:
                ctx.prec = 60
                total['normal'] += normal[currency]
                total['loss'] += loss[currency]
                for field, values in (('completed', completed), ('wip', wip)):
                    total[field] = None if total[field] is None or currency in incomplete else total[field]+values.get(currency, Decimal(0))
        rows.append(dict(**identity, pending_pricing=ledger['pending_pricing'],
            normal={k: usage.wh.text(v) for k, v in normal.items()}, loss={k: usage.wh.text(v) for k, v in loss.items()},
            completed={k: None if k in incomplete else usage.wh.text(completed.get(k, Decimal(0))) for k in normal},
            wip={k: None if k in incomplete else usage.wh.text(wip.get(k, Decimal(0))) for k in normal},
            allocation_pending=sum(g['status'] != 'confirmed' for g in groups)))
    return paged(rows, page, pending_pricing=pending,
        currencies={key: {k: None if v is None else usage.wh.text(v) for k, v in values.items()} for key, values in currencies.items()})


def master_summary(db):
    rows = db.execute(select(CuttingMaster.kind, CuttingRevision.status, func.count()).join(
        CuttingRevision, (CuttingRevision.master_id == CuttingMaster.id) &
        (CuttingRevision.version == CuttingMaster.version)).where(CuttingMaster.factory_id == c.FACTORY)
        .group_by(CuttingMaster.kind, CuttingRevision.status))
    stats = dict(bom=0, draft=0, material=0, resource=0)
    for kind, status, count in rows:
        if kind == 'bom':
            stats['bom'] += count
            if status == 'draft':
                stats['draft'] += count
        elif status == 'active':
            stats[kind] += count
    return stats


def monthly(db, user, month):
    lock_transaction(db, 'cutting-master', c.FACTORY)
    existing = set(inspect(db.connection()).get_table_names())
    result = dict(month=month, domains=[], frozen=[])
    definitions = [
        ('period', CuttingPeriodEvent, 'cost_read', 'lock', CuttingPeriodEvent.month),
        ('settlement', CuttingSettlementEvent, 'settlement_read', 'confirm', CuttingSettlementEvent.document_id),
        ('payment', CuttingPaymentEvent, 'payment_read', 'confirm', CuttingPaymentEvent.document_id),
    ]
    for name, model, permission, frozen_action, key in definitions:
        if not c.allowed(user, permission):
            result['domains'].append(dict(kind=name, available=False, reason='无查询权限'))
            continue
        if model.__tablename__ not in existing:
            result['domains'].append(dict(kind=name, available=False, reason='尚未完成迁移'))
            continue
        latest = select(key.label('key'), func.max(model.version).label('version')).where(
            model.factory_id == c.FACTORY, model.action != 'price').group_by(key).subquery()
        current = list(db.scalars(select(model).join(latest,
            (key == latest.c.key) & (model.version == latest.c.version)).where(model.factory_id == c.FACTORY)))
        def event_month(event):
            return event.month if name == 'period' else (
                event.data.get('snapshot', {}).get('day', '')[:7] if name == 'payment'
                else event.data.get('snapshot', {}).get('month', ''))
        states = {}
        for event in current:
            if event_month(event) == month:
                states[event.action] = states.get(event.action, 0)+1
        result['domains'].append(dict(kind=name, available=True, states=states, count=sum(states.values())))
        current_ids = {event.id for event in current}
        month_field = model.month if name == 'period' else (
            func.substr(model.data['snapshot']['day'].as_string(), 1, 7) if name == 'payment'
            else model.data['snapshot']['month'].as_string())
        events = db.scalars(select(model).where(model.factory_id == c.FACTORY, model.action == frozen_action,
            month_field == month).order_by(model.version.desc()).limit(201))
        rows = list(events)
        c.require(len(rows) <= 200, '本月冻结历史超过 200 条，请通过操作日志按来源分页追溯。', 422)
        result['frozen'].extend(dict(kind=name, event_id=e.id, document_id=e.month if name == 'period' else e.document_id,
            version=e.version, month=month, valid=e.id in current_ids, actor=e.actor_name, date=e.created_at) for e in rows)
    return result


def activity(db, user, source='', q='', page=1, expected_token='', order_q='', month=''):
    """Union only authorized immutable metadata. Never serialize raw snapshots."""
    lock_transaction(db, 'cutting-master', c.FACTORY)
    existing = set(inspect(db.connection()).get_table_names())
    empty = literal('')
    queries = []
    def add(model, name, identifier, line, action, date, document, reason, reference=empty, month=empty, predicate=None, join=None):
        if model.__tablename__ not in existing or (source and source != name):
            return
        query = select(literal(name).label('source'), identifier.label('id'), line.label('line_id'),
            model.version.label('version'), action.label('action'), model.created_at.label('occurred_at'),
            date.label('business_day'), document.label('document_id'), model.actor_id.label('actor'),
            reason.label('reason'), reference.label('related_id'), month.label('month'))
        if join is not None:
            query = query.select_from(join)
        if hasattr(model, 'factory_id'):
            query = query.where(model.factory_id == c.FACTORY)
        if predicate is not None:
            query = query.where(predicate)
        queries.append(query)
    add(CuttingRevision, 'master', CuttingRevision.master_id, empty, CuttingRevision.status, empty,
        CuttingRevision.master_id, CuttingRevision.reason, predicate=CuttingMaster.factory_id == c.FACTORY,
        join=CuttingRevision.__table__.join(CuttingMaster))
    add(CuttingOrderRevision, 'order', CuttingOrderRevision.line_id, CuttingOrderRevision.line_id, literal('revision'),
        empty, CuttingOrderRevision.line_id, CuttingOrderRevision.reason, predicate=CuttingOrder.factory_id == c.FACTORY,
        join=CuttingOrderRevision.__table__.join(CuttingOrder))
    e = CuttingProductionEvent
    add(e, 'production', e.id, e.line_id, e.action, e.data['entry']['day'].as_string(), e.document_id, e.reason)
    e = CuttingMaterialEvent
    add(e, 'material', e.id, e.line_id, e.action, e.data['entry']['day'].as_string(), e.document_id, e.reason,
        case((e.action == 'allocate', e.data['replaces_id'].as_string()), else_=e.data['replaces_document_id'].as_string()),
        predicate=None if c.allowed(user, 'cost_read') else ~e.action.in_(['price', 'allocate']))
    if c.allowed(user, 'cost_read'):
        e = CuttingPeriodEvent
        add(e, 'period', e.id, empty, e.action, empty, e.month, e.reason, month=e.month)
    if c.allowed(user, 'settlement_read'):
        e = CuttingSettlementEvent
        add(e, 'settlement', e.id, e.data['line_id'].as_string(), e.action, empty, e.document_id, e.reason,
            e.data['replaces_id'].as_string(), month=e.data['snapshot']['month'].as_string())
    if c.allowed(user, 'payment_read'):
        e = CuttingPaymentEvent
        add(e, 'payment', e.id, empty, e.action, e.data['input']['day'].as_string(), e.document_id, e.reason,
            e.data['input']['replaces_document_id'].as_string(), month=func.substr(e.data['input']['day'].as_string(), 1, 7))
    if WarehouseOperation.__tablename__ in existing and source in ('', 'warehouse'):
        w = WarehouseOperation
        payload = cast(w.payload_json, JSON) if db.bind.dialect.name != 'sqlite' else func.json(w.payload_json, type_=JSON)
        related = select(w.id.label('id'), payload['cutting_request']['line_id'].as_string().label('line_id')).where(
            w.factory_id == c.FACTORY, w.warehouse == 'fabric', w.kind == 'REQUEST',
            payload['cutting_request']['line_id'].as_string().is_not(None)).cte('cutting_linked', recursive=True)
        related = related.union_all(select(w.id, related.c.line_id).join(related,
            payload['original_id'].as_string() == related.c.id).where(w.factory_id == c.FACTORY,
            w.warehouse == 'fabric', w.kind != 'COMMAND_ABANDONED'))
        queries.append(select(literal('warehouse').label('source'), w.id.label('id'), related.c.line_id.label('line_id'),
            w.sequence.label('version'), w.kind.label('action'), w.occurred_at.label('occurred_at'),
            w.business_date.label('business_day'), w.id.label('document_id'), w.actor_id.label('actor'),
            payload['reason'].as_string().label('reason'), payload['original_id'].as_string().label('related_id'),
            func.substr(w.business_date, 1, 7).label('month')).join(related, related.c.id == w.id))
    if not queries:
        return paged([], page)
    combined = union_all(*queries).subquery()
    orders_ready = OrderLedgerLine.__tablename__ in existing
    query = (select(combined, OrderLedgerLine.reference_no.label('order_no')).outerjoin(
        OrderLedgerLine, (OrderLedgerLine.id == combined.c.line_id) & (OrderLedgerLine.factory_id == c.FACTORY))
        if orders_ready else select(combined, empty.label('order_no')))
    if month:
        query = query.where((combined.c.month == month) |
            (func.substr(combined.c.business_day, 1, 7) == month))
    if order_q.strip() and not orders_ready:
        query = query.where(literal(False))
    elif order_q.strip():
        matched_lines = select(OrderLedgerLine.id).where(
            OrderLedgerLine.factory_id == c.FACTORY,
            OrderLedgerLine.reference_no.contains(order_q.strip(), autoescape=True) |
            OrderLedgerLine.product_no.contains(order_q.strip(), autoescape=True))

        def array_values(value, name):
            if db.bind.dialect.name == 'sqlite':
                return func.json_each(value).table_valued('key', 'value').alias(name)
            from sqlalchemy.dialects.postgresql import JSONB
            return func.jsonb_array_elements(cast(value, JSONB)).table_valued('value').alias(name)

        def json_value(column):
            return func.json(column, type_=JSON) if db.bind.dialect.name == 'sqlite' else cast(column, JSON)

        fee = CuttingSettlementEvent
        fee_rows = array_values(fee.data['snapshot']['rows'], 'fee_order_rows')
        matching_fees = select(fee.id).where(fee.factory_id == c.FACTORY,
            select(literal(1)).select_from(fee_rows).where(
                json_value(fee_rows.c.value)['line_id'].as_string().in_(matched_lines)).exists())
        payment = CuttingPaymentEvent
        allocations = array_values(payment.data['snapshot']['allocations'], 'payment_order_rows')
        matching_payments = select(payment.id).where(payment.factory_id == c.FACTORY,
            select(literal(1)).select_from(allocations).where(
                json_value(allocations.c.value)['settlement_event_id'].as_string().in_(matching_fees)).exists())
        matches = combined.c.line_id.in_(matched_lines)
        if fee.__tablename__ in existing:
            if c.allowed(user, 'settlement_read'):
                matches = matches | ((combined.c.source == 'settlement') & combined.c.id.in_(matching_fees))
            if payment.__tablename__ in existing and c.allowed(user, 'payment_read'):
                matches = matches | ((combined.c.source == 'payment') & combined.c.id.in_(matching_payments))
        query = query.where(matches)
    if q.strip():
        query = query.where(combined.c.document_id.contains(q.strip(), autoescape=True) |
            combined.c.actor.contains(q.strip(), autoescape=True) | combined.c.reason.contains(q.strip(), autoescape=True))
    filtered = query.subquery()
    total = db.scalar(select(func.count()).select_from(filtered))
    counts = db.execute(select(filtered.c.source, func.count()).group_by(filtered.c.source)).all()
    token = hashlib.sha256(json.dumps([source, q.strip(), order_q.strip(), month, sorted(tuple(r) for r in counts)]).encode()).hexdigest()
    c.require(not expected_token or expected_token == token, '操作日志已新增或查看范围已变化，请刷新第一页后继续。')
    instant = func.julianday(combined.c.occurred_at) if db.bind.dialect.name == 'sqlite' else cast(combined.c.occurred_at, DateTime(timezone=True))
    rows = db.execute(query.order_by(instant.desc(), combined.c.source, combined.c.id,
        combined.c.version.desc()).offset((page-1)*50).limit(50)).mappings().all()
    output = [dict(r) for r in rows]
    # Price confirmation is a source event, not a monthly settlement document.
    price_ids = [r['id'] for r in output if r['source'] == 'settlement' and r['action'] == 'price']
    prices = {e.id: e for e in db.scalars(select(CuttingSettlementEvent).where(
        CuttingSettlementEvent.factory_id == c.FACTORY, CuttingSettlementEvent.id.in_(price_ids)))} if price_ids else {}
    for row in output:
        if row['id'] in prices and row['source'] == 'settlement':
            data = prices[row['id']].data
            row['price_evidence'] = {key: data.get(key) for key in ('line_id', 'task_id', 'unit_price', 'currency', 'evidence')}
    return dict(data=output, total=total, page=page, page_size=50, token=token)
