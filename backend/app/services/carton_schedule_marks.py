"""Read-only contract hints for schedule rows, including demand before purchase creation."""
import json
from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlalchemy import select, or_

from app.models.carton_procurement import CartonImportBatch
from app.services import carton_mark_assets as assets, carton_mark_sharing as sharing
from app.services.carton_schedule_tracking import effective_po


def schedule_sources(db, factory):
    batches = db.execute(select(CartonImportBatch.id, CartonImportBatch.parse_summary_json).where(
        CartonImportBatch.factory_id == factory, CartonImportBatch.import_type == 'WEEKLY_SCHEDULE',
        CartonImportBatch.status != 'REJECTED')).all()
    result = {}
    for identifier, content in batches:
        summary = json.loads(content or '{}')
        code = (summary.get('schedule_customer') or {}).get('customer_code', '')
        result[identifier] = [{**row, 'schedule_customer_code': row.get('schedule_customer_code') or code}
                              for row in summary.get('rows', []) if isinstance(row, dict)]
    return result


def known_schedule_contracts(db, factory, user):
    from app.services.auth import has_permission_in_scope
    if not any(has_permission_in_scope(user, 'carton_procurement:read', factory, dep)
               for dep in ('carton', 'pmc-warehouse')):
        return set()
    from app.services.carton_customer_assignment import ensure_customer_operation
    result = set()
    access_by_customer = {}
    for rows in schedule_sources(db, factory).values():
        for row in rows:
            code = row.get('schedule_customer_code')
            contract = row.get('contract_no')
            if not code or not contract:
                continue
            if code not in access_by_customer:
                try:
                    ensure_customer_operation(db, user, factory, code)
                    access_by_customer[code] = True
                except HTTPException:
                    access_by_customer[code] = False
            if access_by_customer[code]:
                result.add(contract)
    return result


def project(rows, sources, orders, files, links=None):
    """Explicit order bindings never widen into automatic contract bindings."""
    normalize = lambda value: assets.identity(str(value or ''))
    owners = defaultdict(set)
    for source in sources:
        owners[normalize(source.get('contract_no'))].add(normalize(source.get('schedule_customer_code')))
    for order in orders:
        owners[normalize(order.contract_no)].add(normalize(order.customer_code))
    order_index = {order.id: order for order in orders}
    automatic, explicit = defaultdict(list), []
    for file in files:
        # Upload alone is not confirmation; this hint counts only usable-classified originals.
        if file.workflow.status != 'READY':
            continue
        if file.recognition_source in {'manual_order', 'manual_orders'} or file.bound_order_id:
            explicit.append(file)
        elif file.contract_number:
            automatic[normalize(file.contract_number)].append(file)
    output, selected = [], {}
    for row in rows:
        contract, code = normalize(row.get('contract_no')), normalize(row.get('schedule_customer_code'))
        matched = []
        review = not contract or not code
        candidates = automatic.get(contract, [])
        if candidates:
            if code and owners[contract] == {code}:
                matched.extend(candidates)
            else:
                review = True
        for file in explicit:
            for link in file.orders:
                order = order_index.get(link.id)
                if order and normalize(order.customer_code) == code and normalize(order.contract_no) == contract \
                        and normalize(order.item_no) == normalize(row.get('item_no')) \
                        and ((row.get('match_basis') != 'CONTRACT_ITEM_QUANTITY_PACKING' and row.get('order_id') == order.id)
                             or order.id in (links or {}).get(row.get('schedule_identity'), [])
                             or effective_po(row) == effective_po({'customer_po': order.customer_po})):
                    matched.append(file)
                    break
        identifiers = list(dict.fromkeys(file.id for file in matched))
        selected.update({file.id: file for file in matched})
        output.append(dict(source_sheet=row.get('source_sheet') or '', source_row=row.get('source_row') or 0,
                           status='UPLOADED' if identifiers else 'REVIEW' if review else 'MISSING', asset_ids=identifiers))
    return output, [dict(id=file.id, file_name=file.file_name, usage_status=file.workflow.status)
                    for file in selected.values()]


def workspace(db, user, factory, batch_id, *, coordinates=None):
    from app.services.carton_schedule_read import schedule_read

    with schedule_read(db, factory) as scope:
        batch = scope.batch(batch_id)
        if not batch or batch.import_type != 'WEEKLY_SCHEDULE' or batch.status == 'REJECTED':
            raise HTTPException(404, '有效的本厂业务排期不存在')
        return _workspace(db, user, factory, batch_id, scope, scope.summary(batch), coordinates)


def _workspace(db, user, factory, batch_id, scope, summary, coordinates):
    from app.services.carton_customer_assignment import ensure_customer_operation
    from app.services import carton_asset_access as ownership
    from app.services.carton_asset_targets import digest
    asset_library = ownership.enabled()
    code = (summary.get('schedule_customer') or {}).get('customer_code', '')
    permitted, restricted, customer_access = [], [], {}
    batch_rows = []
    for source in summary.get('rows', []):
        if not isinstance(source, dict):
            continue
        coordinate = (source.get('source_sheet') or '', source.get('source_row') or 0)
        selected = coordinates is None or coordinate in coordinates
        if not selected and not asset_library:
            continue
        row = {**source, 'schedule_customer_code': source.get('schedule_customer_code') or code}
        row_code = row.get('schedule_customer_code')
        if row_code not in customer_access:
            try:
                if row_code:
                    ensure_customer_operation(db, user, factory, row_code)
                customer_access[row_code] = True
            except HTTPException:
                customer_access[row_code] = False
        if customer_access[row_code]:
            if selected:
                permitted.append(row)
            if asset_library:
                batch_rows.append(row)
        elif selected:
            restricted.append(dict(source_sheet=coordinate[0], source_row=coordinate[1], status='RESTRICTED', asset_ids=[]))
    fingerprints = {(row.get('source_sheet'), row.get('source_row')): digest([factory, batch_id, row])
                    for row in permitted}
    def with_fingerprints(result):
        for item in result['rows']:
            item['source_fingerprint'] = fingerprints.get((item['source_sheet'], item['source_row']), '')
        return result

    if asset_library:
        return with_fingerprints(quick_workspace(db, user, factory, batch_id, permitted, restricted, batch_rows=batch_rows))
    if not permitted:
        return with_fingerprints(dict(factory_id=factory, batch_id=batch_id, rows=restricted, assets=[]))
    files = sharing.filter_internal(db, user, assets.list_assets(db, factory))
    contracts = {assets.identity(str(row.get('contract_no') or '')) for row in permitted}

    def ownership_sources():
        for batch, _ in scope.ordered_entries:
            if batch.status == 'REJECTED':
                continue
            candidate = scope.summary(batch)
            owner = (candidate.get('schedule_customer') or {}).get('customer_code', '')
            for row in candidate.get('rows', []):
                if isinstance(row, dict) and assets.identity(str(row.get('contract_no') or '')) in contracts:
                    yield {'contract_no': row.get('contract_no'), 'schedule_customer_code': row.get('schedule_customer_code') or owner}

    result, files = project(permitted, ownership_sources(), assets.available_orders(db, factory), files, scope.links)
    material_hints = legacy_material_hints(db, user, factory, batch_id, permitted, summary=summary)
    for item in result:
        item.update(material_hints.get((item['source_sheet'], item['source_row']), {}))
    return with_fingerprints(dict(factory_id=factory, batch_id=batch_id, rows=result + restricted, assets=files))


def legacy_material_hints(db, user, factory, batch_id, rows, *, summary=None):
    """Prefetch exact authority keys; resolve only rows with stored materials.

    Absence is cached for this read only. Existing authorities still pass through
    the canonical resolver, including explicit bindings, conflicts and ambiguity.
    """
    from app.services import carton_materials as materials, carton_procurement as core
    from app.services.carton_materials_resolver import Resolver, BINDINGS, CONTRACTS, context_id, contract_id, target_key
    from app.schemas.carton_materials import Target
    if not rows:
        return {}
    if summary is None:
        batch = db.get(CartonImportBatch, batch_id)
        if not batch or batch.factory_id != factory or batch.import_type != 'WEEKLY_SCHEDULE' or batch.status == 'REJECTED':
            return {}
        summary = json.loads(batch.parse_summary_json or '{}')
    try:
        # Match _resolve_target: the persisted batch customer is authoritative.
        customer = core.get_active_customer(db, factory, (summary.get('schedule_customer') or {}).get('customer_code') or '')
    except HTTPException:
        return {}
    counts = Counter((row.get('source_sheet'), row.get('source_row')) for row in summary.get('rows', []))
    current_rows = {(row.get('source_sheet'), row.get('source_row')): row for row in summary.get('rows', [])}
    resolver = Resolver(db, factory, 'warehouse')
    facts, keys, owners = [], [], []
    for row in rows:
        key = (row.get('source_sheet') or '', row.get('source_row') or 0)
        if not row.get('schedule_customer_code') or counts[key] != 1:
            continue
        current_row = current_rows[key]
        data = dict(customer_id=customer.id, customer_code=customer.customer_code, customer_name=customer.customer_name,
                    contract_no=str(current_row.get('contract_no') or ''), item_no=str(current_row.get('item_no') or ''),
                    po=effective_po(current_row), supplier_id='')
        try:
            root = contract_id(factory, customer.id, data['contract_no'])
        except HTTPException:
            continue
        target = Target(kind='SCHEDULE', id=batch_id, sheet=key[0], row=key[1])
        binding_key = target_key(factory, target)
        owner_keys = [materials.legacy_folder_id(factory, data), context_id(root, data)]
        facts.append((key, target, data, root, binding_key, owner_keys))
        keys.append(binding_key)
        owners.extend(owner_keys)
    resolver.prefetch(BINDINGS, keys)
    owners.extend(value['authority_id'] for (entity, _), value in list(resolver.cache.items())
                  if entity == BINDINGS and value and value.get('authority_id'))
    resolver.prefetch(materials.ENTITY, owners)
    candidates = [fact for fact in facts if resolver.read(BINDINGS, fact[4])
                  or any(resolver.read(materials.ENTITY, key) for key in fact[5])]
    resolver.prefetch(CONTRACTS, [fact[3] for fact in candidates])
    hints = {}
    for key, target, data, _, _, _ in candidates:
        try:
            entry = resolver.resolve(target=target, data=data)
            state = entry['state']
            if entry['ambiguous'] or not state:
                continue
            materials.authorize(db, user, factory, 'warehouse', state)
            hints[key] = dict(materials_folder_id=state['id'],
                              materials_status=materials.output(state, 'warehouse')['status_label'])
        except HTTPException:
            continue
    return hints


def quick_workspace(db, user, factory, batch_id, rows, restricted, *, batch_rows=None):
    """One old-library projection; never count order-materials originals."""
    from app.models.carton_mark import CartonMarkAsset
    from app.services import carton_asset_access as access,carton_asset_targets as targets,carton_mark_asset_workflow as lifecycle
    from sqlalchemy.orm import selectinload
    from app.services.carton_asset_read_inputs import listing_inputs
    def identity(row):
        return tuple(targets.identity(dict(customer_code=row.get('schedule_customer_code',''), contract_no=row.get('contract_no',''),
                                           item_no=row.get('item_no',''), customer_po=effective_po(row))))

    identities = Counter(identity(row) for row in (rows if batch_rows is None else batch_rows))
    selected, matches = {}, defaultdict(dict)
    positions, by_identity = set(), defaultdict(list)
    for row in rows:
        key = row.get('source_sheet', ''), row.get('source_row', 0)
        positions.add(key)
        by_identity[identity(row)].append(key)
    assets = list(db.scalars(select(CartonMarkAsset).where(
        or_(CartonMarkAsset.factory_id == factory, CartonMarkAsset.owner_department == 'supplier'),
        CartonMarkAsset.is_archived.is_(False), CartonMarkAsset.recognition_source != 'materials_folder',
        CartonMarkAsset.asset_purpose == 'MATERIAL', CartonMarkAsset.owner_department.is_not(None))
        .options(selectinload(CartonMarkAsset.order_bindings))))
    with listing_inputs(db, assets, factory):
        for asset in assets:
            state = lifecycle.current(db, asset)
            if state.status not in {'DRAFT', 'PENDING', 'READY'} or not access.visible(db, user, asset, view_factory=factory):
                continue
            for target in targets.valid(db, asset, factory):
                if target['kind'] == 'SCHEDULE' and target['id'] == batch_id:
                    key = target['sheet'], target['row']
                    if key not in positions:
                        continue
                elif target['kind'] == 'REGULAR':
                    candidates = by_identity[tuple(target['identity'])]
                    if len(candidates) != 1 or identities[tuple(target['identity'])] != 1:
                        continue
                    key = candidates[0]
                else:
                    continue
                matches[key][asset.id] = state.status
                selected[asset.id] = dict(id=asset.id, file_name=asset.file_name, usage_status=state.status)
    result=[]
    for row in rows:
        values=matches[(row.get('source_sheet',''),row.get('source_row',0))]
        count=len(values);ready=sum(x=='READY' for x in values.values());pending=sum(x=='PENDING' for x in values.values())
        result.append(dict(source_sheet=row.get('source_sheet',''),source_row=row.get('source_row',0),
            status='UPLOADED' if count else 'MISSING',asset_ids=list(values),has_materials=bool(count),
            confirmed_count=ready,pending_count=pending,draft_count=count-ready-pending,
            status_label=('有资料 · 已确认' if ready==count else '有资料 · 部分已确认' if ready else '有资料 · 待确认' if pending else '有资料 · 待处理') if count else '暂无资料'))
    return dict(factory_id=factory,batch_id=batch_id,source_policy='ASSET_V1',rows=result+restricted,assets=list(selected.values()))
