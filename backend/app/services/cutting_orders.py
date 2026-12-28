"""P1c evidence chain. Estimated dates never create stock or financial postings."""
from copy import deepcopy
from datetime import datetime, UTC
from zoneinfo import ZoneInfo
from decimal import Decimal, localcontext
from sqlalchemy import inspect, select, func, or_, tuple_
from app.models.cutting_ops import CuttingOrder, CuttingOrderRevision, CuttingCommand, CuttingMaster, CuttingRevision
from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerDispatch
from app.services import cutting_ops as c
from app.services.transaction_lock import lock_transaction

TABLES = (CuttingOrder.__table__, CuttingOrderRevision.__table__)
AUTOMATIC_RECEIPT_ACTOR = 'system:cutting-auto-receipt'
NOTE_RECEIPT_FIELDS = {'note', 'version', 'change_reason', 'shipped_quantity', 'remaining_quantity'}
WORKFLOW_STATUS_GROUPS = {
    'pending_confirmation': ('awaiting_receipt', 'cancelled_receipt'),
    'pending_engineering': ('awaiting_bom', 'awaiting_submission'),
    'pending_procurement': ('reconciliation', 'awaiting_reply', 'partial_reply'),
    'procurement_ready': ('complete_reply', 'no_purchase'),
}
UNCONFIRMED_STATUSES = frozenset(WORKFLOW_STATUS_GROUPS['pending_confirmation'])


def workflow_filter_statuses(status):
    return WORKFLOW_STATUS_GROUPS.get(status, (status,)) if status else ()


def schema_ready(bind):
    inspector = inspect(bind)
    names = set(inspector.get_table_names())
    return c.schema_ready(bind) and all(t.name in names and {col.name for col in t.columns} <=
        {col['name'] for col in inspector.get_columns(t.name)} for t in TABLES)


def latest(db, line_id):
    return db.scalar(select(OrderLedgerDispatch).where(OrderLedgerDispatch.line_id == line_id,
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting')
        .order_by(OrderLedgerDispatch.version.desc()).limit(1))


def revision(db, order, version=None):
    r = db.get(CuttingOrderRevision, (order.line_id, version or order.version))
    c.require(r is not None, '裁床订单版本不存在', 404)
    return dict(version=r.version, data=r.data, actor_id=r.actor_id, created_at=r.created_at, reason=r.reason)


def display_revision(current):
    if current and current['data'].get('purchase_links'):
        from app.services.cutting_purchase_links import display_batches
        data = dict(current['data'])
        data['batches'] = display_batches(data)
        data.pop('purchase_links')
        return {**current, 'data': data}
    return current


def include_note_comparisons(db, revisions):
    """Decorate response revisions from immutable cutting dispatches in one page-level read."""
    targets = []
    keys = set()
    for line_id, revision_data in revisions:
        receipt = revision_data['data'].get('receipt') if revision_data else None
        if not receipt or receipt.get('mode') != 'note_only' or not receipt.get('source_dispatch_id'):
            continue
        version = receipt['source_version']
        targets.append((line_id, version, revision_data, receipt))
        keys.update(((line_id, version - 1), (line_id, version)))
    if not keys:
        return
    query = select(OrderLedgerDispatch).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting',
        tuple_(OrderLedgerDispatch.line_id, OrderLedgerDispatch.version).in_(sorted(keys)))
    sources = {(d.line_id, d.version): d for d in db.scalars(query)}
    for line_id, version, revision_data, receipt in targets:
        before, after = sources.get((line_id, version - 1)), sources.get((line_id, version))
        if not before or not after or not before.received_at or not after.received_at or after.id != receipt['source_dispatch_id']:
            continue
        comparison = dict(before_version=before.version, before=str(before.snapshot.get('note') or ''),
                          after=str(after.snapshot.get('note') or ''))
        revision_data['data'] = {**revision_data['data'], 'receipt': {**receipt, 'note_comparison': comparison}}


def view(db, dispatch, loaded=None, planning_summary=None):
    order = db.get(CuttingOrder, dispatch.line_id) if loaded is None else loaded[0]
    current = (revision(db, order) if order else None) if loaded is None else loaded[1]
    needs_receipt = order is None or order.dispatch_id != dispatch.id
    data = current['data'] if current else {}
    status = workflow_status(data, dispatch.snapshot.get('status'), needs_receipt)
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    overdue = any(b['expected_date'] < today for b in data.get('batches', []))
    pending_version = pending_purchase_version(db, order, data) if order else None
    pending = purchase_snapshot(db, order.line_id, pending_version) if pending_version else None
    from app.services.cutting_planning import summary
    return dict(planning_summary=summary(db, data, needs_receipt) if planning_summary is None else planning_summary, line_id=dispatch.line_id, dispatch_id=dispatch.id, source_version=dispatch.version,
        snapshot=dispatch.snapshot, received_at=dispatch.received_at,
        needs_receipt=needs_receipt, current=display_revision(current), workflow_status=status,
        expected_date_passed=overdue, pending_purchase=pending)


def workflow_status(data, source_status='active', needs_receipt=False):
    if needs_receipt:
        return 'cancelled_receipt' if source_status == 'cancelled' else 'awaiting_receipt'
    if data.get('purchase_reconciliation_required'):
        return 'reconciliation'
    if source_status == 'cancelled':
        return 'cancelled'
    req = data.get('requisition')
    if not req:
        return 'awaiting_submission' if data.get('bom') else 'awaiting_bom'
    quantities = [Decimal(r['quantity']) for r in req['lines']]
    if not any(quantities):
        return 'no_purchase'
    totals = {r['row']: Decimal(0) for r in req['lines']}
    for b in data.get('batches', []):
        totals[b['row']] += Decimal(b['quantity'])
    if not any(totals.values()):
        return 'awaiting_reply'
    return 'complete_reply' if all(totals[r['row']] == Decimal(r['quantity']) for r in req['lines']) else 'partial_reply'


def purchase_snapshot(db, line_id, version):
    from app.services.cutting_purchase_links import display_batches
    scope = (CuttingOrderRevision.line_id == line_id,
             CuttingOrderRevision.data['requisition']['version'].as_integer() == version)
    r = db.scalar(select(CuttingOrderRevision).where(*scope).order_by(CuttingOrderRevision.version.desc()).limit(1))
    c.require(r is not None, '待核对的原需求版本缺失，请核对历史', 409)
    batches = display_batches(r.data)
    # A revised reply can remove batches without removing the original procurement evidence.
    prior_reply = None
    if not batches:
        history = db.execute(select(CuttingOrderRevision.version, CuttingOrderRevision.data['batches'],
                                    CuttingOrderRevision.data['purchase_links']).where(
            *scope, CuttingOrderRevision.version < r.version).order_by(
            CuttingOrderRevision.version.desc()).execution_options(yield_per=50))
        previous = next(((revision, reply, links) for revision, reply, links in history if reply), None)
        history.close()
        if previous:
            prior_reply = dict(revision=previous[0], batches=display_batches(dict(
                batches=previous[1], purchase_links=previous[2], requisition=dict(version=version))))
    return dict(requisition=r.data['requisition'], bom=r.data['bom'], order=r.data['order'], batches=batches,
                has_purchase_evidence=bool(batches or prior_reply), prior_purchase_reply=prior_reply)


def pending_purchase_version(db, order, data):
    if not data.get('purchase_reconciliation_required'):
        return None
    if data.get('pending_requisition_version'):
        return data['pending_requisition_version']
    # Compatibility with the initial P1c source-change snapshots, which only stored a flag.
    r = db.scalar(select(CuttingOrderRevision).where(CuttingOrderRevision.line_id == order.line_id,
        CuttingOrderRevision.version <= order.version,
        CuttingOrderRevision.data['requisition']['version'].as_integer().is_not(None))
        .order_by(CuttingOrderRevision.version.desc()).limit(1))
    c.require(r is not None, '原采购需求缺失，不能直接解除核对', 409)
    return r.data['requisition']['version']


def planning_rows(db, query):
    """Request-local ORM prefetch; no cross-request cache of dynamic statuses."""
    for rows in db.execute(query).yield_per(50).partitions(50):
        ids = set()
        for _, _, revision_row in rows:
            data = revision_row.data if revision_row else {}
            planning = data.get('planning', {})
            if data.get('unplanned_task'):
                ids.add(data['unplanned_task']['resource_id'])
            if not planning and not data.get('unplanned_task'):
                continue
            ids.update(r['material_id'] for r in (data.get('bom') or {}).get('data', {}).get('requirements', []))
            for plan in (planning.get('draft'), planning.get('published')):
                ids.update(t['resource_id'] for t in (plan or {}).get('tasks', []))
        # Strong references keep identity-map entries alive throughout this batch.
        references = []
        ordered = sorted(ids)
        for offset in range(0, len(ordered), 200):
            references.extend(db.execute(select(CuttingMaster, CuttingRevision).outerjoin(
                CuttingRevision, (CuttingRevision.master_id == CuttingMaster.id) &
                (CuttingRevision.version == CuttingMaster.version)).where(
                CuttingMaster.factory_id == c.FACTORY, CuttingMaster.id.in_(ordered[offset:offset+200]))).all())
        yield from rows


def list_orders(db, page, q, status=None, plan_status=None, *, changes_only=False):
    statuses = workflow_filter_statuses(status)
    newest = select(OrderLedgerDispatch.line_id, func.max(OrderLedgerDispatch.version).label('version')).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting').group_by(
        OrderLedgerDispatch.line_id).subquery()
    query = select(OrderLedgerDispatch).join(newest, (newest.c.line_id == OrderLedgerDispatch.line_id) &
        (newest.c.version == OrderLedgerDispatch.version)).join(OrderLedgerLine).where(
        OrderLedgerDispatch.factory_id == c.FACTORY, OrderLedgerDispatch.recipient == 'cutting')
    if q.strip():
        query = query.where(OrderLedgerLine.reference_no.contains(q.strip(), autoescape=True) |
                            OrderLedgerLine.product_no.contains(q.strip(), autoescape=True))
    if changes_only:
        changed = select(CuttingOrder.line_id).where(
            CuttingOrder.line_id == OrderLedgerDispatch.line_id, CuttingOrder.factory_id == c.FACTORY,
            CuttingOrder.dispatch_id != OrderLedgerDispatch.id).correlate(OrderLedgerDispatch).exists()
        query = query.where(changed)
    if plan_status:
        from app.services.cutting_planning import summary
        # Read the current order and its snapshot together. Unreceived orders
        # must not issue one db.get miss per row; only selected rows need the
        # full purchasing detail. Dynamic plan checks still run on every match.
        joined = query.add_columns(CuttingOrder, CuttingOrderRevision).outerjoin(
            CuttingOrder, CuttingOrder.line_id == OrderLedgerDispatch.line_id).outerjoin(
            CuttingOrderRevision, (CuttingOrderRevision.line_id == CuttingOrder.line_id) &
            (CuttingOrderRevision.version == CuttingOrder.version))
        matches, total = [], 0
        for dispatch, order, current_row in planning_rows(db, joined.order_by(
                OrderLedgerDispatch.created_at.desc(), OrderLedgerDispatch.id)):
            c.require(order is None or current_row is not None, '裁床订单版本不存在', 404)
            current = None if current_row is None else dict(version=current_row.version, data=current_row.data,
                actor_id=current_row.actor_id, created_at=current_row.created_at, reason=current_row.reason)
            data = current['data'] if current else {}
            needs_receipt = order is None or order.dispatch_id != dispatch.id
            if statuses and workflow_status(data, dispatch.snapshot.get('status'), needs_receipt) not in statuses: continue
            state = summary(db, data, needs_receipt)
            if plan_status not in state['states']: continue
            if (page-1)*50 <= total < page*50:
                matches.append(view(db, dispatch, (order, current), state))
            total += 1
        return dict(data=matches, total=total, page=page, page_size=50)
    if statuses:
        query = query.outerjoin(CuttingOrder, CuttingOrder.line_id == OrderLedgerDispatch.line_id).outerjoin(
            CuttingOrderRevision, (CuttingOrderRevision.line_id == CuttingOrder.line_id) &
            (CuttingOrderRevision.version == CuttingOrder.version))
        stale = or_(CuttingOrder.line_id.is_(None), CuttingOrder.dispatch_id != OrderLedgerDispatch.id)
        if UNCONFIRMED_STATUSES.issuperset(statuses):
            query = query.where(stale)
        else:
            recorded_status = CuttingOrderRevision.data['workflow_status'].as_string()
            query = query.where(~stale, or_(recorded_status.in_(statuses), recorded_status.is_(None)))
        # Only legacy snapshots lacking the derived status need a compatibility scan.
        matches, total = [], 0
        for dispatch in db.scalars(query.order_by(OrderLedgerDispatch.created_at.desc(), OrderLedgerDispatch.id)).yield_per(50):
            result = view(db, dispatch)
            if result['workflow_status'] not in statuses:
                continue
            if (page-1)*50 <= total < page*50:
                matches.append(result)
            total += 1
        return dict(data=matches, total=total, page=page, page_size=50)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(OrderLedgerDispatch.created_at.desc(), OrderLedgerDispatch.id)
                      .offset((page-1)*50).limit(50))
    return dict(data=[view(db, d) for d in rows], total=total, page=page, page_size=50)


def lock_source(db, line_id):
    # Share the ledger's row lock on PostgreSQL; command() reserves SQLite's writer.
    line = db.scalar(select(OrderLedgerLine).where(OrderLedgerLine.id == line_id,
        OrderLedgerLine.factory_id == c.FACTORY).with_for_update().execution_options(populate_existing=True))
    c.require(line is not None, '华康C来源订单不存在', 404)
    dispatch = latest(db, line_id)
    c.require(dispatch is not None, '订单尚未向裁床下发', 404)
    c.require(dispatch.version == line.version, '来源订单已有新版本，请等待重新下发')
    return line, dispatch


def lock_sources(db, line_ids):
    """Same source fences/lock order as lock_source, in bounded sorted batches."""
    from app.services.cutting_read_batch import batches, dispatches
    ids=sorted(set(line_ids));lines={}
    for batch in batches(ids,200):
        query=select(OrderLedgerLine).where(OrderLedgerLine.factory_id==c.FACTORY,
            OrderLedgerLine.id.in_(batch)).order_by(OrderLedgerLine.id).with_for_update().execution_options(populate_existing=True)
        lines.update({line.id:line for line in db.scalars(query)})
    latest_dispatches=dispatches(db,ids)
    for identifier in ids:
        line=lines.get(identifier);dispatch=latest_dispatches.get(identifier)
        c.require(line is not None,'华康C来源订单不存在',404)
        c.require(dispatch is not None,'订单尚未向裁床下发',404)
        c.require(dispatch.version==line.version,'来源订单已有新版本，请等待重新下发')


def append_revision(db, actor_id, order, data, reason, *, created_at=None):
    data['workflow_status'] = workflow_status(data, data['order'].get('status'))
    order.version += 1
    db.add(CuttingOrderRevision(line_id=order.line_id, version=order.version, data=data,
        actor_id=actor_id, created_at=created_at or datetime.now(UTC).isoformat(), reason=reason))


def append(db, user, order, data, reason):
    append_revision(db, user.id, order, data, reason)
    db.flush()
    return view(db, latest(db, order.line_id))


def stamp_receipt(dispatch, actor_id, mode):
    dispatch.received_at = datetime.now(UTC).isoformat()
    dispatch.received_by = {'automatic': '系统自动接单', 'note_only': '系统同步备注'}.get(mode, actor_id)
    return dict(mode=mode, source_version=dispatch.version, received_at=dispatch.received_at)


def record_receipt(db, dispatch, order, actor_id, reason, *, automatic=False):
    previous = revision(db, order)['data'] if order and order.version else None
    if order is None:
        order = CuttingOrder(line_id=dispatch.line_id, factory_id=c.FACTORY, dispatch_id=dispatch.id, version=0)
        db.add(order)
        db.flush()
    # An updated source never cancels a purchase order or erases its planning history.
    pending_version = None
    if previous:
        pending_version = previous['requisition']['version'] if previous.get('requisition') else pending_purchase_version(db, order, previous)
    order.dispatch_id = dispatch.id
    receipt = stamp_receipt(dispatch, actor_id, 'automatic' if automatic else 'manual')
    data = dict(order=deepcopy(dispatch.snapshot), dispatch_id=dispatch.id, bom=None, requisition=None,
                receipt=receipt,
                batches=[], purchase_reconciliation_required=bool(pending_version), pending_requisition_version=pending_version,
                reconciliation_request={'kind': 'source_change', 'actor_id': actor_id, 'reason': reason} if pending_version else None)
    if previous and previous.get('planning'):
        data['planning'] = deepcopy(previous['planning'])
    append_revision(db, actor_id, order, data, reason, created_at=receipt['received_at'])
    db.flush()


def add_dispatch_with_first_receipt(db, dispatch):
    # The sales writer holds the source row lock, or direct intake has just inserted the line.
    first = (dispatch.factory_id == c.FACTORY and dispatch.recipient == 'cutting'
             and dispatch.snapshot.get('status') == 'active' and latest(db, dispatch.line_id) is None)
    db.add(dispatch)
    if first:
        db.flush()  # Persist the immutable source before creating its dependent receipt.
        record_receipt(db, dispatch, None, AUTOMATIC_RECEIPT_ACTOR, '首次有效下发自动接单', automatic=True)


def add_dispatch_with_note_receipt(db, dispatch, previous_version):
    from app.core.config import settings

    # Called only by the ledger amendment transaction while it holds the source row lock.
    if not settings.cutting_ops_enabled or not schema_ready(db.connection()):
        db.add(dispatch)
        return
    previous = latest(db, dispatch.line_id)
    order = db.get(CuttingOrder, dispatch.line_id)
    if (not previous or not order or order.dispatch_id != previous.id or not previous.received_at
            or previous.version != previous_version or dispatch.version != previous_version + 1
            or previous.snapshot.get('status') != 'active' or dispatch.snapshot.get('status') != 'active'
            or any(previous.snapshot.get(key, '') != value for key, value in dispatch.snapshot.items()
                   if key not in NOTE_RECEIPT_FIELDS)):
        db.add(dispatch)
        return

    data = deepcopy(revision(db, order)['data'])
    # Carry forward archived source fields from direct intake. Both dispatch snapshots remain immutable.
    dispatch.snapshot = {**previous.snapshot, **dispatch.snapshot}
    receipt = stamp_receipt(dispatch, AUTOMATIC_RECEIPT_ACTOR, 'note_only')
    receipt['source_dispatch_id'] = dispatch.id
    db.add(dispatch)
    db.flush()
    # Advance the live receipt while keeping the production dispatch and its snapshot
    # pinned for planning, procurement, material, reporting and month-close evidence.
    order.dispatch_id = dispatch.id
    data['receipt'] = receipt
    append_revision(db, AUTOMATIC_RECEIPT_ACTOR, order, data, '仅备注变更，沿用生产依据', created_at=receipt['received_at'])
    db.flush()


def receive(db, user, line_id, body):
    _, dispatch = lock_source(db, line_id)
    c.require(dispatch.id == body.dispatch_id, '只能接收最新下发版本')
    order = db.get(CuttingOrder, line_id)
    if order and order.dispatch_id == dispatch.id:
        return view(db, dispatch)  # Separate retries cannot create another receipt revision.
    c.require((order.version if order else 0) == body.expected_version, '裁床记录已更新，请重新读取')
    record_receipt(db, dispatch, order, user.id, body.reason)
    return view(db, dispatch)


def writable(db, line_id, expected, *, allow_cancelled=False):
    line, dispatch = lock_source(db, line_id)
    c.require(allow_cancelled or line.status == 'active', '订单已取消，仅可签收通知及核对旧采购需求')
    order = db.get(CuttingOrder, line_id)
    c.require(order is not None and order.dispatch_id == dispatch.id, '请先签收最新订单版本')
    c.require(order.version == expected, '裁床记录已更新，请重新读取后再操作')
    return order, deepcopy(revision(db, order)['data'])


def bind_bom(db, user, line_id, body):
    order, data = writable(db, line_id, body.expected_version)
    c.require(not data['requisition'], '需求已提交，不能直接替换 BOM；需先核对原需求')
    item = c.master(db, body.bom_id)
    c.require(item.kind == 'bom', '请选择生产 BOM', 422)
    bom = c.view(db, item, body.bom_version)
    c.require(bom['status'] == 'published', '只能明确选择已发布 BOM 版本', 422)
    c.require(bom['data']['item_no'] == data['order']['product_no'] or body.bom_match_basis,
              '订单与 BOM 货号不同，请工程明确填写对应依据', 422)
    c.validate_references(db, bom['data'], publishing=True)
    previous = data.get('bom')
    if previous and (previous['id'], previous['version'], data['target_sets']) != (bom['id'], bom['version'], body.target_sets):
        c.require(not data.get('unplanned_task'),
                  '已有未排期报产记录，不能直接更换 BOM 或修改目标套数，请先核对报产记录')
        # Keep the signed fabric, remaining quantities and planning snapshot on the same production basis.
        from app.services import warehouse_operations as wh
        from app.services.cutting_direct_requests import effective_requests
        wh.ensure_schema(db)
        wh.procurement.lock_factory(db)
        _, entries = wh.projection(db, 'fabric')
        direct = {key: entry for key, entry in entries.items()
                  if (entry['data'].get('cutting_request') or {}).get('scope') == 'order'}
        c.require(not effective_requests(direct, {line_id: data}), '已有有效领料记录，不能直接更换 BOM 或修改目标套数，请先核对领料')
    data.update(bom=bom, target_sets=body.target_sets, quantity_basis=body.quantity_basis, bom_match_basis=body.bom_match_basis)
    return append(db, user, order, data, body.reason)


def submit(db, user, line_id, body):
    order, data = writable(db, line_id, body.expected_version)
    c.require(data['bom'] is not None, '工程需先关联已发布 BOM')
    c.require(not data['requisition'], '物料需求已提交，不可重复提交')
    c.require(not data['purchase_reconciliation_required'], '旧版已有采购需求，请先由采购确认变更核对')
    requirements = data['bom']['data']['requirements']
    c.validate_references(db, data['bom']['data'], publishing=True)
    c.require(sorted(r.row for r in body.lines) == list(range(len(requirements))), '需求必须逐行覆盖 BOM，不可重复或遗漏', 422)
    check = None
    if body.stock_check:
        from app.services.cutting_coverage import recheck
        check = recheck(db, user, line_id, body.stock_check, 'short')
        for line in body.lines:
            gap = Decimal(check['lines'][line.row]['gap'])
            c.require(line.quantity == gap, '自动需求须与当前物料缺口一致，调整时请改用人工核定', 422)
    lines = []
    with localcontext() as ctx:
        ctx.prec = 50
        for row in sorted(body.lines, key=lambda r: r.row):
            req = requirements[row.row]
            ref = data['bom']['material_references'][f"{req['material_id']}:{req['material_version']}"]
            lines.append(dict(req, row=row.row, material=ref, quantity=str(row.quantity),
                purchase_mode=row.purchase_mode, no_purchase_reason=row.no_purchase_reason,
                replied_quantity='0', awaiting_reply_quantity=str(row.quantity),
                theoretical_quantity=format(Decimal(req['quantity_per_set']) * data['target_sets'], 'f')))
    data['requisition'] = dict(version=order.version+1, lines=lines, actor_id=user.id,
        created_at=datetime.now(UTC).isoformat(), supersedes_version=data.get('reconciliation', {}).get('requisition_version'))
    if check:
        data['requisition']['stock_check'] = check['token']
    data['batches'] = []
    data.pop('purchase_links', None)
    return append(db, user, order, data, body.reason)


def reply_eta(db, user, line_id, body):
    order, data = writable(db, line_id, body.expected_version)
    c.require(not data['purchase_reconciliation_required'], '需求变更待采购核对，不能继续回复原交期')
    req = data['requisition']
    c.require(req and req['version'] == body.requisition_version, '请针对当前已提交需求回复交期')
    totals = {row['row']: Decimal(0) for row in req['lines']}
    for batch in body.batches:
        c.require(batch.row in totals, '交期批次未对应当前需求行', 422)
        totals[batch.row] += batch.quantity
    for row in req['lines']:
        c.require(totals[row['row']] <= Decimal(row['quantity']), '分批交期数量合计不能超过需求量', 422)
        row['replied_quantity'] = str(totals[row['row']])
        row['awaiting_reply_quantity'] = str(Decimal(row['quantity']) - totals[row['row']])
    from app.services.cutting_purchase_links import display_batches, save_batches, validate_sources
    previous = display_batches(data)
    validate_sources(db, user, req, body.batches, previous)
    save_batches(db, data, body.batches, previous)
    return append(db, user, order, data, body.reason)


def withdraw(db, user, line_id, body):
    order, data = writable(db, line_id, body.expected_version)
    req = data.get('requisition')
    c.require(req and req['version'] == body.requisition_version, '只能申请撤回当前已提交需求')
    c.require(not data['purchase_reconciliation_required'], '需求已在核对中，请等待采购处理')
    data.update(purchase_reconciliation_required=True, pending_requisition_version=req['version'],
        reconciliation_request=dict(kind='engineering_withdrawal', actor_id=user.id, reason=body.reason,
                                    created_at=datetime.now(UTC).isoformat()))
    return append(db, user, order, data, body.reason)


def reconcile(db, user, line_id, body):
    order, data = writable(db, line_id, body.expected_version, allow_cancelled=True)
    pending = pending_purchase_version(db, order, data)
    c.require(pending and pending == body.requisition_version, '请核对当前待处理的原需求版本')
    snapshot = purchase_snapshot(db, line_id, pending)
    c.require(body.disposition != 'not_ordered' or not snapshot['has_purchase_evidence'],
              '原需求已有采购交期证据，请按已采购处置并说明，不可声明尚未采购', 422)
    data.update(requisition=None, batches=[], purchase_reconciliation_required=False, pending_requisition_version=None,
        reconciliation=dict(requisition_version=pending, disposition=body.disposition, evidence=body.evidence, all_handled=True,
                            actor_id=user.id, created_at=datetime.now(UTC).isoformat()), reconciliation_request=None)
    data.pop('purchase_links', None)
    return append(db, user, order, data, body.reason)


def recover_operation(db, user, body, action, *, invalid_payload=None):
    """Resolve an own command or fence it off, atomically with any delayed writer."""
    fingerprint = c.command_fingerprint(body, action) if invalid_payload is None else c.payload_fingerprint(invalid_payload, action)
    try:
        lock_transaction(db, 'cutting-master', c.FACTORY)
        receipt = db.get(CuttingCommand, body.operation_id)
        if receipt:
            c.require(receipt.factory_id == c.FACTORY and receipt.actor_id == user.id and receipt.fingerprint == fingerprint,
                      '操作编号与当前账号或原请求不一致', 409)
            result = dict(state='abandoned') if receipt.result.get('operation_status') == 'abandoned' else dict(state='committed', result=receipt.result)
        else:
            db.add(CuttingCommand(operation_id=body.operation_id, factory_id=c.FACTORY, actor_id=user.id,
                action=action, fingerprint=fingerprint, result={'operation_status': 'abandoned'}, created_at=datetime.now(UTC).isoformat()))
            result = dict(state='abandoned')
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
