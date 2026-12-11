"""Explicit old-asset targets, including pre-purchase schedule identity snapshots."""
import hashlib,json
from collections import defaultdict
from dataclasses import dataclass
from sqlalchemy import select
from fastapi import HTTPException
from app.services.carton_asset_read_inputs import asset_inputs, target_row
from app.models.carton_procurement import CartonImportBatch,CartonAuditEvent
from app.services import carton_mark_assets as assets
from app.services.carton_schedule_tracking import effective_po, identity as schedule_identity, material_identity, normalized, tracked

EVENT='CARTON_ASSET_TARGETS_V1'
EXTEND_EVENT = 'CARTON_ASSET_TARGETS_V1_EXTENDED'
OPENING_EVENT = 'CARTON_MARK_OPENING_PURCHASE_LINKED'
LEGACY_BIND_EVENT = 'CARTON_MARK_ASSET_BOUND'


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()


def identity(row):
    return list(material_identity(row))


def schedules(db,factory,*,warehouse=False,contract_key=""):
    seen=set(); result=[]
    from app.services import carton_procurement as core
    from app.services.carton_schedule_tracking import mark_for_row
    from app.services.carton_schedule_coverage import batches
    entries = batches(db, factory)
    listing = db.info.get("carton_asset_listing")
    if listing is not None:
        for entry in entries:
            batch = entry["batch"]
            listing["target_rows"][CartonImportBatch, factory, batch.id] = batch
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory)
    state=core.schedule_order_state(db,factory)
    purchase_identities = {material_identity(dict(customer_code=order.customer_code, contract_no=order.contract_no,
        item_no=order.item_no, customer_po=order.customer_po)) for order in assets.available_orders(db, factory)
        if order.order_kind == 'REGULAR'}
    # Reimports may share the same second. The existing immutable import audit
    # sequence, rather than random batch IDs, defines the newest source.
    for entry in entries:
        batch=entry['batch']
        if batch.status=='REJECTED':continue
        summary=scope.projection(batch) if scope else core.import_batch_out(batch).parse_summary
        customer=summary.get('schedule_customer') or {};code=customer.get('customer_code','')
        if not code or assets.identity(code) in seen:continue
        seen.add(assets.identity(code))
        for row in summary.get('rows',[]):
            if not isinstance(row,dict) or row.get('schedule_section') not in (None,'','PENDING'): continue
            if contract_key and assets.identity(row.get('contract_no') or '') != contract_key:
                continue
            item=dict(kind='SCHEDULE',id=batch.id,sheet=row.get('source_sheet',''),row=row.get('source_row',0),
                customer_code=row.get('schedule_customer_code') or code,customer_name=customer.get('customer_name',''),
                contract_no=row.get('contract_no',''),item_no=row.get('item_no',''),supplier_id='',
                customer_po=row.get('customer_po') or '', schedule_po=row.get('customer_po') or '',
                schedule_so=row.get('source_reference') or '')
            if not item['sheet'] or not item['row']:continue
            item['identity']=identity(dict(item, source_reference=item['schedule_so']))
            item['fingerprint']=digest(dict(batch=batch.id,row=row,customer=code))
            mark = mark_for_row(row, state)
            order_state = state.get(row.get('schedule_identity'), {})
            item['ordered'] = bool(mark.get('marked') or order_state.get('order_ids')
                                   or tuple(item['identity']) in purchase_identities)
            if warehouse:
                if not tracked(row) or not isinstance(row.get('quantity'), (int, float)) or row['quantity'] <= 0:
                    continue
                item.update(schedule_state='EXTERNAL' if mark.get('marked') else 'REVIEW'
                            if item['ordered'] or order_state.get('matching_order_ids') or order_state.get('ambiguous_order_ids')
                            else 'PENDING')
            result.append(item)
    return result


def customer_allowed(db,user,factory,code):
    # Reuse the existing current customer responsibility rule; no quote customers.
    from app.services.carton_customer_assignment import ensure_customer_operation
    if not code:raise HTTPException(403,'资料目标缺少受管客户')
    ensure_customer_operation(db,user,factory,code)


def schedule_customer_allowed(db,user,factory,code):
    # Sales owns the upstream schedule. Warehouse responsibility assignments
    # cannot take away a sales operator's existing factory schedule authority.
    from app.services import carton_asset_access as access
    from app.services.business_authz import canonical_permission_for_departments
    from app.models.carton_procurement import CartonCustomer
    if access.allowed(user,factory,'sales-business','manage') and canonical_permission_for_departments(
            user,'customer_order:read',factory,('sales-business',)):
        scope = db.info.get("carton_asset_listing")
        if scope is None:
            active = db.scalar(select(CartonCustomer.id).where(CartonCustomer.factory_id == factory,
                CartonCustomer.customer_code == code, CartonCustomer.status == 'ACTIVE'))
        else:
            if factory not in scope["active_customers"]:
                scope["active_customers"][factory] = set(db.scalars(select(CartonCustomer.customer_code).where(
                    CartonCustomer.factory_id == factory, CartonCustomer.status == 'ACTIVE')))
            active = code in scope["active_customers"][factory]
        if active:
            return
    customer_allowed(db,user,factory,code)


def candidates(db,user,factory,contract='',*,supplier=None,scope='ALL',retain=None):
    from app.services import carton_supplier_portal as portal
    if scope == 'WAREHOUSE':
        from app.services.carton_asset_access import require_warehouse_targets
        require_warehouse_targets(user, factory, supplier=supplier, asset=retain)
        return warehouse_picker(db, user, factory, contract=contract, asset=retain).rows
    result=[]
    contract_key = assets.identity(contract)
    eligible=portal._supplier_mark_orders(db,user,factory)[2] if supplier else None
    orders = [] if scope == 'PENDING_SCHEDULE' and retain is None else assets.available_orders(db, factory)
    if not supplier and contract_key:
        orders = [order for order in orders if assets.identity(order.contract_no or '') == contract_key]
    from app.services.carton_supplier_read_inputs import latest_ordinary_issues
    issues = {} if supplier else latest_ordinary_issues(db, factory, [order.id for order in orders])
    for order in orders:
        if supplier and order.id not in eligible:continue
        snapshot = eligible[order.id] if supplier else {}
        contract_no = snapshot.get('contract_no', order.contract_no)
        if supplier and contract_key and assets.identity(contract_no) != contract_key:
            continue
        try:
            if not supplier:
                if order.order_kind == 'REGULAR':
                    customer_allowed(db, user, factory, order.customer_code)
                else:
                    from app.services.carton_procurement import ensure_order_resources
                    ensure_order_resources(db, user, order)
        except HTTPException:continue
        issue_id = snapshot['issue_id'] if supplier else getattr(issues.get(order.id), 'id', '')
        row=dict(kind=assets.target_kind(order),id=order.id,sheet='',row=0,contract_no=contract_no,
            item_no=snapshot.get('item_no',order.item_no),customer_code=order.customer_code,
            customer_name=snapshot.get('customer_name',order.customer_name),customer_po=snapshot.get('customer_po',order.customer_po),
            supplier_id=order.supplier_id,revision=order.revision,issue_id=issue_id)
        if order.order_kind != 'REGULAR':
            row.update(main_order=True, order_no=order.order_no, ordered_at=order.created_at)
        row['identity']=identity(row);row['fingerprint']=digest(row)
        if not supplier:
            row['order_no'] = order.order_no
        result.append(row)
    if not supplier and scope!='ORDERS':
        for row in schedules(db,factory,contract_key=contract_key):
            try:schedule_customer_allowed(db,user,factory,row['customer_code'])
            except HTTPException:continue
            result.append(row)
    # Do not collapse an unproven order/schedule match into a fictitious singleton.
    if contract:result=[x for x in result if assets.identity(x['contract_no'])==assets.identity(contract)]
    if supplier and retain is not None:
        from app.services.carton_asset_supplier_collaboration import internal
        if internal(retain):
            codes={row['customer_code'] for row in current(db,retain)}
            result=[row for row in result if row['customer_code'] in codes]
    if scope=='PENDING_SCHEDULE':
        retained_rows=valid(db,retain,factory) if retain else []
        retained={(x['kind'],x['id'],x['sheet'],x['row']) for x in retained_rows}
        result=[x for x in result if (x['kind']=='SCHEDULE' and not x.get('ordered')) or
            (x['kind'],x['id'],x['sheet'],x['row']) in retained]
        existing={(x['kind'],x['id'],x['sheet'],x['row']) for x in result}
        for row in retained_rows:
            if supplier or row['kind'] in {'SAMPLE','MISC'} and not row.get('main_order') or target_key(row) in existing:continue
            try:
                (schedule_customer_allowed if row['kind']=='SCHEDULE' else customer_allowed)(db,user,factory,row['customer_code'])
            except HTTPException:continue
            if not contract or assets.identity(row['contract_no'])==assets.identity(contract):result.append(row)
    return result


def target_key(row):
    return row['kind'], row['id'], row['sheet'], row['row']


def resolve_selected(choices, selected):
    by_key = {target_key(row): row for row in choices}
    result = {}
    for target in selected:
        key = target.kind, target.id, target.sheet, target.row
        row = by_key.get(key)
        if row is None or row.get('association_locked'):
            raise HTTPException(404, '关联目标不存在、已失效或无当前权限，请刷新重新选择')
        if target.fingerprint != row['fingerprint']:
            raise HTTPException(409, '关联目标已更新，请刷新重新选择')
        if key in result:
            raise HTTPException(422, '关联订单不能重复')
        result[key] = row
    return list(result.values())


def states(db,factory,ids=None):
    query=select(CartonAuditEvent).where(CartonAuditEvent.factory_id==factory,
        CartonAuditEvent.entity_type=='carton_mark_asset',CartonAuditEvent.event_type.in_((EVENT, EXTEND_EVENT)))
    if ids is not None:
        if not ids:return {}
        query=query.where(CartonAuditEvent.entity_id.in_(ids))
    result={}
    for event in db.scalars(query.order_by(CartonAuditEvent.sequence)):
        result[event.entity_id]=json.loads(event.detail_json).get('targets',[])
    return result


def _base_targets(db, asset, factory=None):
    factory=factory or asset.factory_id
    projected = asset_inputs(db, asset, factory)
    if projected is not None:
        if projected["saved_targets"] is None and 'legacy_targets' not in projected:
            projected['legacy_targets'] = legacy_targets(db, asset) if factory == asset.factory_id else []
        return projected["saved_targets"] if projected["saved_targets"] is not None else projected['legacy_targets']
    saved=states(db,factory,[asset.id])
    # A recorded empty target set is an explicit unlink. Fallback is limited to
    # trustworthy owned legacy originals with physical, explicit bindings.
    return saved[asset.id] if asset.id in saved else legacy_targets(db,asset) if factory==asset.factory_id else []


def opening_targets(db, asset):
    from app.services.carton_mark_sharing import ASSOCIATED

    replacing_events = (EVENT,) if asset.owner_department else (EVENT, ASSOCIATED, LEGACY_BIND_EVENT)
    projected = asset_inputs(db, asset)
    if projected is not None:
        events = projected["events"][OPENING_EVENT]
        cutoff = max((event.sequence for kind in replacing_events for event in projected["events"][kind]), default=0)
    else:
        base = select(CartonAuditEvent.sequence).where(
            CartonAuditEvent.factory_id == asset.factory_id,
            CartonAuditEvent.entity_type == 'carton_mark_asset',
            CartonAuditEvent.entity_id == asset.id, CartonAuditEvent.event_type.in_(replacing_events),
        ).order_by(CartonAuditEvent.sequence.desc()).limit(1).scalar_subquery()
        from sqlalchemy import func
        cutoff = 0
        events = db.scalars(select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == asset.factory_id,
            CartonAuditEvent.entity_type == 'carton_mark_asset',
            CartonAuditEvent.entity_id == asset.id, CartonAuditEvent.event_type == OPENING_EVENT,
            CartonAuditEvent.sequence > func.coalesce(base, 0),
        ).order_by(CartonAuditEvent.sequence))
    rows = {}
    for event in events:
        if event.sequence <= cutoff:
            continue
        detail = json.loads(event.detail_json)
        if detail["sha256"] == asset.sha256:
            rows.update((target_key(row), row) for row in detail["targets"])
    return list(rows.values())


def current(db, asset, factory=None, *, include_opening=True):
    base = _base_targets(db, asset, factory)
    if not include_opening or factory not in (None, asset.factory_id):
        return base
    appended = [row for row in opening_targets(db, asset) if _matches_purchase_order(db, asset, row, freeze_identity=True)]
    if not appended:
        return base
    rows = {target_key(row): row for row in base}
    rows.update((target_key(row), row) for row in appended)
    return list(rows.values())


def _matches_purchase_order(db, asset, target, *, freeze_identity=False):
    from app.models.carton_procurement import CartonOrder

    order = target_row(db, CartonOrder, asset.factory_id, target['id'])
    if (order is None or assets.target_kind(order) != target['kind'] or order.factory_id != asset.factory_id
            or order.deleted_at or order.status == 'CANCELLED' or order.supplier_id != target.get('supplier_id')):
        return False
    if freeze_identity:
        live = {key: getattr(order, key) for key in ('customer_code', 'contract_no', 'item_no', 'customer_po')}
        return identity(live) == target['identity']
    return order_identity_matches(order, target)


def opening_purchase_order_ids(db, asset):
    return {row['id'] for row in opening_targets(db, asset) if _matches_purchase_order(db, asset, row, freeze_identity=True)}


def legacy_targets(db,asset,*,current_authorized=False):
    if not asset.owner_department:
        # Read the original matcher without changing its mode, IDs or bindings.
        # In particular, manual_orders + [] is an intentional empty selection.
        orders=assets.matching_asset_orders(asset,assets.available_orders(db,asset.factory_id),include_opening=False)
        if asset.recognition_source not in {'manual_orders','manual_order'} and not asset.bound_order_id:
            if len({assets.identity(o.customer_code) for o in orders})>1:orders=[]
        result=[]
        for order in orders:
            row=dict(kind=assets.target_kind(order),id=order.id,sheet='',row=0,customer_code=order.customer_code,
                customer_name=order.customer_name,contract_no=order.contract_no,item_no=order.item_no,
                customer_po=order.customer_po,supplier_id=order.supplier_id,revision=order.revision)
            if order.order_kind != 'REGULAR':row['main_order'] = True
            row['identity']=identity(row);row['fingerprint']=digest(row);result.append(row)
        # Special links already carry their frozen customer/supplier evidence.
        from app.services.carton_mark_sharing import current as sharing_current
        for link in sharing_current(db,asset)['special_orders']:
            if not link.get('customer_code') or not link.get('supplier_id'):continue
            row=dict(kind=link['order_kind'],id=link['order_id'],sheet='',row=0,
                customer_code=link['customer_code'],contract_no='',item_no='',customer_po='',
                supplier_id=link['supplier_id'],line_id=link.get('line_id',''))
            row['identity']=identity(row);row['fingerprint']=digest(row);result.append(row)
        return result
    from app.models.carton_procurement import CartonOrder
    from app.models.carton_special_requests import SpecialRequest
    from app.services import carton_mark_sharing as sharing
    ids={x.order_id for x in asset.order_bindings}
    if asset.bound_order_id:ids.add(asset.bound_order_id)
    result=[]
    snapshots={}
    audience=sharing.current(db,asset)
    for target in audience.get('associations',[]):
        if (target['order_kind']=='REGULAR' or target.get('main_order')) and target.get('customer_code'):
            snapshots[target['order_id']]=target
    from app.models.carton_procurement import CartonPurchaseOrderIssue
    projected = asset_inputs(db, asset)
    created = (e for e in projected["events"]['CARTON_MARK_ASSET_CREATED'] if e.actor_user_id == asset.created_by) if projected is not None else db.scalars(
        select(CartonAuditEvent).where(CartonAuditEvent.factory_id == asset.factory_id, CartonAuditEvent.entity_id == asset.id,
            CartonAuditEvent.entity_type == 'carton_mark_asset', CartonAuditEvent.event_type == 'CARTON_MARK_ASSET_CREATED',
            CartonAuditEvent.actor_user_id == asset.created_by))
    for event in created:
        context=json.loads(event.detail_json).get('supplier_context',{})
        issue = target_row(db, CartonPurchaseOrderIssue, asset.factory_id, context['issue_id']) if context.get('issue_id') else None
        if issue and issue.factory_id==asset.factory_id:
            from app.services.carton_supplier_portal import _purchase_order_snapshot
            frozen=_purchase_order_snapshot(issue).get('order',{})
            if frozen.get('supplier_id')==asset.owner_supplier_id:
                snapshots[context.get('order_id','')]=frozen
    for identifier in sorted(ids):
        order=target_row(db,CartonOrder,asset.factory_id,identifier)
        if not order or order.factory_id!=asset.factory_id:continue
        original=snapshots.get(identifier)
        if not current_authorized and not original:continue
        value=(dict(customer_code=order.customer_code,contract_no=order.contract_no,item_no=order.item_no,
            customer_po=order.customer_po,supplier_id=order.supplier_id) if current_authorized else original)
        row=dict(kind=assets.target_kind(order),id=order.id,sheet='',row=0,customer_code=order.customer_code,
            contract_no=order.contract_no,item_no=order.item_no,customer_po=order.customer_po,
            supplier_id=order.supplier_id,revision=order.revision)
        if order.order_kind != 'REGULAR':row['main_order'] = True
        row.update({k:value.get(k,'') for k in ('customer_code','contract_no','item_no','customer_po','supplier_id')})
        row['identity']=identity(row);row['fingerprint']=digest(row);result.append(row)
    for link in audience['special_orders']:
        order=target_row(db,SpecialRequest,asset.factory_id,link['order_id'])
        if not order or order.factory_id!=asset.factory_id:continue
        # Link audit is the original customer/supplier evidence, not the current
        # mutable order alone. Old links without that evidence cannot project.
        if not link.get('customer_code') or not link.get('supplier_id'):continue
        row=dict(kind='SAMPLE' if order.kind=='SAMPLE' else 'MISC',id=order.id,sheet='',row=0,
            customer_code=link['customer_code'],contract_no='',item_no='',customer_po='',
            supplier_id=link['supplier_id'],line_id=link.get('line_id',''))
        row['identity']=identity(row);row['fingerprint']=digest(row);result.append(row)
    return result


def _saved_schedule_source(db, factory, target, cache):
    from app.services import carton_procurement as core

    batch = target_row(db, CartonImportBatch, factory, target['id'])
    if not batch or batch.factory_id != factory or batch.import_type != 'WEEKLY_SCHEDULE' or batch.status == 'REJECTED':
        return None, '', False
    _, source, key = core._schedule_event_source(db, factory, '', {
        'batch_id': batch.id, 'source_sheet': target['sheet'], 'source_row': target['row'],
    }, cache)
    if source is None:
        return None, '', False
    index = cache[batch.id]
    code = source.get('schedule_customer_code') or index.customer_code
    if identity({**source, 'customer_code': code}) != target['identity']:
        return None, '', False
    unique = key == schedule_identity(source) and index.pending_source_is_unique(source)
    return source, key, unique


def _purchase_links(db, factory):
    from app.services import carton_procurement as core

    scope = db.info.get("carton_asset_listing")
    if scope is not None and factory in scope["purchase_links"]:
        return scope["purchase_links"][factory]
    links = defaultdict(list)
    if scope is not None:
        scope["purchase_links"][factory] = links
    for key, order, evidence, detail in core._schedule_order_link_evidence(db, factory):
        if evidence is not None:
            links[key].append((order, evidence, detail))
    return links


def _schedule_purchase_ids(target, source, unique, links):
    source_po = normalized(source.get('customer_po'))
    result = set()
    for order, (original, original_unique), detail in links:
        exact = (detail.get('batch_id'), detail.get('source_sheet'), detail.get('source_row')) == (
            target['id'], target['sheet'], target['row'])
        if not exact and (not unique or not original_unique or not tracked(source)):
            continue
        # SO identifies the schedule row. The actual P/O# belongs to the
        # purchase; only legacy creation evidence can treat SO as that PO.
        if source_po != normalized(original.get('customer_po')):
            continue
        order_po = normalized(order.customer_po)
        po_matches = order_po == source_po or (detail.get('po_semantics') != 'SOURCE_PO' and order_po == effective_po(source))
        order_identity = identity(dict(customer_code=order.customer_code, contract_no=order.contract_no, item_no=order.item_no))
        if po_matches and order_identity[:3] == target['identity'][:3]:
            result.add(order.id)
    return result


def _current_schedule_match(db, factory, target, latest, source_cache, original=None, unique=False):
    exact = [row for row in latest if target_key(row) == target_key(target) and row['identity'] == target['identity']]
    if len(exact) == 1:
        return exact[0]
    if unique:
        matches = [row for row in latest if row['identity'] == target['identity']]
        if len(matches) == 1:
            source, _, _ = _saved_schedule_source(db, factory, matches[0], source_cache)
            if source is not None and normalized(source.get('customer_po')) == normalized(original.get('customer_po')):
                return matches[0]
    return None


@dataclass
class WarehousePicker:
    rows: list[dict]
    bindings: dict[tuple, list[dict]]
    preserved: list[dict]

    def save(self, selected):
        result = {target_key(row): row for row in self.preserved}
        for row in selected:
            key = target_key(row)
            if key in self.bindings:
                result.update((target_key(saved), saved) for saved in self.bindings[key])
                continue
            result[key] = {name: value for name, value in row.items() if name not in {'association_selected', 'association_locked'}}
            if row['kind'] == 'SCHEDULE':
                result[key]['warehouse_association'] = True
        return list(result.values())


def warehouse_picker(db, user, factory, *, contract='', asset=None):
    purchases = candidates(db, user, factory, contract, scope='ORDERS')
    regular = {row['id']: target_key(row) for row in purchases if row['kind'] == 'REGULAR'}
    authorization = {}

    def allowed(row):
        code = row['customer_code']
        if code not in authorization:
            try:
                customer_allowed(db, user, factory, code)
                authorization[code] = True
            except HTTPException:
                authorization[code] = False
        return authorization[code]

    source_cache = {}
    links = _purchase_links(db, factory) if regular else {}
    latest = [row for row in schedules(db, factory, warehouse=True)
              if (not contract or assets.identity(row['contract_no']) == assets.identity(contract)) and allowed(row)]
    # Suppress a schedule row only if its own source evidence proves an
    # available regular order. Similar contracts and external marks are separate.
    pending = []
    purchase_matches = {}
    for row in latest:
        source, key, unique = _saved_schedule_source(db, factory, row, source_cache) if links else (None, '', False)
        matched = _schedule_purchase_ids(row, source, unique, links[key]) & regular.keys() if key in links else set()
        purchase_matches[target_key(row)] = matched
        if not matched:
            pending.append(row)

    choices = {target_key(row): row for row in purchases + pending}
    bindings = defaultdict(list)
    preserved, protected_choices = [], set()
    for saved in current(db, asset, factory) if asset else []:
        saved_key = target_key(saved)
        if saved['kind'] != 'SCHEDULE':
            option = choices.get(saved_key)
            if option and option['identity'] == saved['identity'] and option['supplier_id'] == saved.get('supplier_id'):
                bindings[saved_key].append(option)
            else:
                preserved.append(saved)
            continue

        source, key, unique = _saved_schedule_source(db, factory, saved, source_cache)
        matched = purchase_matches.get(saved_key) if source is not None else set()
        if matched is None:
            matched = _schedule_purchase_ids(saved, source, unique, links[key]) & regular.keys() if key in links else set()
        keys = [regular[order_id] for order_id in sorted(matched)]
        if not keys and source is not None:
            active = _current_schedule_match(db, factory, saved, latest, source_cache, source, unique)
            if active and target_key(active) in choices:
                keys = [target_key(active)]
        if not keys or not saved.get('warehouse_association'):
            preserved.append(saved)
            protected_choices.update(keys)
            if not keys and allowed(saved):
                choices[saved_key] = dict(saved, schedule_state='REVIEW')
                protected_choices.add(saved_key)
            continue
        for option_key in keys:
            bindings[option_key].append(saved)

    rows = [dict(row, association_selected=key in bindings or key in protected_choices,
                 association_locked=key in protected_choices and key not in bindings)
            for key, row in choices.items()]
    return WarehousePicker(rows, bindings, preserved)


def order_identity_matches(order, target):
    fields = dict(customer_code=order.customer_code, contract_no=order.contract_no,
                  item_no=order.item_no, customer_po=order.customer_po)
    if target.get('main_order'):
        # Native samples can be explicitly bound with incomplete identifying fields.
        # Keep checking every frozen value and authorize against the current customer.
        for key in fields:
            if not target.get(key):
                fields[key] = ''
    return identity(fields) == target['identity']


def special_target_exists(db, asset, factory, request_id, line_id):
    from app.models.carton_special_requests import SpecialLine, SpecialVersion
    projected = asset_inputs(db, asset, factory)
    if projected is not None:
        scope = db.info["carton_asset_listing"]
        return request_id not in scope["deleted_special"] and (not line_id or scope["special_lines"].get(line_id) == request_id)
    if line_id and not db.scalar(select(SpecialLine.id).where(SpecialLine.id == line_id, SpecialLine.request_id == request_id)):
        return False
    return not db.scalar(select(SpecialVersion.id).where(SpecialVersion.request_id == request_id, SpecialVersion.action == 'DELETED').limit(1))


def valid(db,asset,factory=None,*,schedule_rows_by_factory=None,include_opening=True):
    factory=factory or asset.factory_id
    from app.models.carton_procurement import CartonOrder
    latest=None;result=[]
    scope = db.info.get("carton_asset_listing")
    if scope is not None and schedule_rows_by_factory is None:
        schedule_rows_by_factory = scope["schedule_rows"]
    source_cache = scope["source_indexes"].setdefault(factory, {}) if scope is not None else {}
    links = None
    for target in current(db,asset,factory,include_opening=include_opening):
        if target['kind']=='SCHEDULE':
            # Unassociated/ordinary-order sources do not need a factory schedule
            # scan. A library read may reuse rows within this one response only.
            if latest is None:
                if schedule_rows_by_factory is None:
                    latest=schedules(db,factory)
                else:
                    if factory not in schedule_rows_by_factory:
                        schedule_rows_by_factory[factory]=schedules(db,factory)
                    latest=schedule_rows_by_factory[factory]
            match = _current_schedule_match(db, factory, target, latest, source_cache)
            if match is None:
                original, key, unique = _saved_schedule_source(db, factory, target, source_cache)
                if original is None:
                    continue
                # A later singleton cannot identify which of two old duplicate rows survived.
                if unique:
                    match = _current_schedule_match(db, factory, target, latest, source_cache, original, unique)
            if match is not None:
                result.append(dict(match, warehouse_association=True) if target.get('warehouse_association') else match)
                continue
            if factory == asset.factory_id:
                if links is None:
                    links = _purchase_links(db, factory)
                if _schedule_purchase_ids(target, original, unique, links.get(key, ())):
                    result.append(dict(target, ordered=True, customer_po=original.get('customer_po') or '',
                        schedule_po=original.get('customer_po') or '', schedule_so=original.get('source_reference') or ''))
        elif assets.purchase_target(target):
            order=target_row(db,CartonOrder,factory,target['id'])
            if order and assets.target_kind(order)==target['kind'] and order.factory_id==factory and not order.deleted_at and order.status!='CANCELLED':
                if order_identity_matches(order, target) and order.supplier_id == target['supplier_id']:
                    result.append(dict(target, customer_code=order.customer_code, customer_name=order.customer_name))
        elif target['kind'] in {'SAMPLE','MISC'}:
            from app.models.carton_special_requests import SpecialRequest
            order=target_row(db,SpecialRequest,factory,target['id'])
            if order and order.factory_id==factory and order.status not in {'SUBMITTED','CANCELLED'} and order.supplier_id==target.get('supplier_id') \
                    and identity(dict(customer_code=order.customer_code))==target['identity'] \
                    and special_target_exists(db, asset, factory, order.id, target.get('line_id')):
                result.append(target)
    return result


def record(db,user,asset,rows,factory=None):
    factory=factory or asset.factory_id
    if factory!=asset.factory_id:
        from app.services.carton_procurement import _audit
        _audit(db,user,factory,EVENT,'carton_mark_asset',asset.id,dict(revision=asset.revision,targets=rows,sha256=asset.sha256))
        db.flush()
        return
    from app.models.carton_mark import CartonMarkAssetOrderBinding
    asset.recognition_source='manual_orders';asset.bound_order_id=None
    asset.order_bindings[:]=[CartonMarkAssetOrderBinding(asset_id=asset.id,factory_id=asset.factory_id,order_id=x['id']) for x in rows if assets.purchase_target(x)]
    assets.audit(db,user,asset,EVENT,dict(revision=asset.revision,targets=rows,sha256=asset.sha256))
    db.flush()


def source_purchase_order_ids(db,asset,*,schedule_target=None,include_opening=True):
    """Follow explicit schedule creation evidence, never a contract-wide guess.

    Read the saved source batch so later schedule removal cannot erase a purchase
    link. Current order identity and factory still have to match that source.
    """
    result=set()
    scope = db.info.get("carton_asset_listing")
    source_cache = scope["source_indexes"].setdefault(asset.factory_id, {}) if scope is not None else {}
    links = None
    for target in [schedule_target] if schedule_target else current(db,asset,include_opening=include_opening):
        if assets.purchase_target(target):
            if _matches_purchase_order(db, asset, target):
                result.add(target['id'])
            continue
        if target['kind']!='SCHEDULE':continue
        source, key, unique = _saved_schedule_source(db, asset.factory_id, target, source_cache)
        if not key:
            continue
        if links is None:
            links = _purchase_links(db, asset.factory_id)
        result.update(_schedule_purchase_ids(target, source, unique, links.get(key, ())))
    return result


def purchase_order_ids(db,asset,*,schedule_target=None,include_opening=True):
    from app.services.carton_asset_supplier_collaboration import purchase_ids
    source_ids=source_purchase_order_ids(db,asset,schedule_target=schedule_target,include_opening=include_opening)
    return source_ids if schedule_target is not None else purchase_ids(db,asset,source_ids,include_opening=include_opening)


def shared_with_internal(db,user,asset):
    for target in valid(db,asset):
        try:
            if target.get('main_order'):
                from app.models.carton_procurement import CartonOrder
                from app.services.carton_procurement import ensure_order_resources
                ensure_order_resources(db, user, target_row(db,CartonOrder,asset.factory_id,target['id']))
                return True
            if target['kind'] in {'SAMPLE','MISC'}:
                from app.services import carton_special_requests
                carton_special_requests.access(db,user,asset.factory_id,target['id'])
            customer_allowed(db,user,asset.factory_id,target['customer_code']);return True
        except HTTPException:continue
    return False


def shared_with_supplier(db,asset,supplier):
    from app.services import carton_mark_sharing as sharing
    state=sharing.current(db,asset)
    if asset.asset_purpose!='MATERIAL' or state['sharing_mode']=='INTERNAL':return False
    if state['sharing_mode']=='SUPPLIER' and state['shared_supplier_id']==supplier.id:
        from app.services.carton_asset_access import DEPARTMENTS
        # A named, same-factory supplier audience grants source access independently
        # of purchasing. Order projections still require their own explicit links.
        if asset.owner_department in DEPARTMENTS and asset.factory_id == supplier.factory_id:
            return True
        rows=valid(db,asset)
        from app.services import carton_supplier_portal as portal
        from app.models.carton_procurement import CartonOrder
        for identifier in source_purchase_order_ids(db,asset):
            order=target_row(db,CartonOrder,asset.factory_id,identifier)
            issue=portal.latest_issue(db,order)
            header=portal._purchase_order_snapshot(issue).get('order',{}) if issue else {}
            if order.supplier_id==supplier.id and header.get('supplier_id')==supplier.id and order.status in portal.OPEN_STATES | {'COMPLETED'} and identity(header)==identity(dict(
                customer_code=order.customer_code,contract_no=order.contract_no,item_no=order.item_no,customer_po=order.customer_po)):
                return True
        return any(not x.get('main_order') and x['kind'] in {'SAMPLE','MISC'} and x.get('supplier_id')==supplier.id for x in rows)
    return False


def sync_legacy(db,user,asset,*,preserve_opening=False):
    """Refresh legacy order choices while retaining warehouse schedule provenance."""
    if not asset.owner_department:return
    rows=legacy_targets(db,asset,current_authorized=True)
    rows.extend(row for row in current(db,asset)
                if row['kind']=='SCHEDULE' and row.get('warehouse_association'))
    # Never rebuild an implicit contract-wide match for an owned source.
    event = EXTEND_EVENT if preserve_opening and opening_targets(db, asset) else EVENT
    assets.audit(db,user,asset,event,dict(revision=asset.revision,targets=rows,sha256=asset.sha256))
    db.flush()
