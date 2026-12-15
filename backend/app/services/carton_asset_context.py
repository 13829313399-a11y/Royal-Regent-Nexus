"""Read an existing carton source in the authority of a single business document."""
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_mark import CartonMarkAsset
from app.models.carton_procurement import CartonAuditEvent, CartonOrder, CartonPurchaseOrderIssue
from app.models.carton_supplier_portal import SupplierAttachment
from app.services import carton_asset_targets as targets, carton_mark_assets as assets
from app.services import carton_procurement as procurement, carton_supplier_portal as portal
from app.services import carton_special_requests as archive


def main_order(db, user, factory, identifier, supplier=None):
    if supplier:
        order = portal.supplier_order(db, identifier, factory, supplier.id)
        issue = portal.latest_issue(db, order)
        header = portal._purchase_order_snapshot(issue).get('order', {})
        if header.get('supplier_id') != supplier.id:
            raise HTTPException(404, '采购版本不属于当前供应商')
    else:
        order = db.get(CartonOrder, identifier)
        if not order or order.factory_id != factory or order.deleted_at:
            raise HTTPException(404, '未找到本厂订单')
        if order.order_kind == 'REGULAR':
            portal.internal_permission(user, factory, 'carton_procurement:read')
            targets.customer_allowed(db, user, factory, order.customer_code)
        else:
            procurement.ensure_order_resources(db, user, order)
    return order


def source(db, user, factory, ctx, supplier):
    procurement.require_carton_factory(factory)
    if ctx.source == 'SCHEDULE':
        if supplier or ctx.kind != 'SCHEDULE' or not ctx.sheet or not ctx.row or not ctx.fingerprint or ctx.issue_id:
            raise HTTPException(422, '请选择完整的排期来源')
        portal.internal_permission(user, factory, 'carton_procurement:read')
        from app.services.carton_schedule_marks import workspace
        rows = workspace(db, user, factory, ctx.id)['rows']
        matches = [r for r in rows if (r['source_sheet'], r['source_row']) == (ctx.sheet, ctx.row)]
        if len(matches) != 1 or matches[0]['status'] == 'RESTRICTED':
            raise HTTPException(404, '排期行不存在或不可见')
        if matches[0]['source_fingerprint'] != ctx.fingerprint:
            raise HTTPException(409, '排期已更新，请重新核对')
        return dict(label=f'{ctx.sheet} · 第 {ctx.row} 行', ids=set(matches[0]['asset_ids']), attachments=[])
    if ctx.sheet or ctx.row or ctx.kind == 'SCHEDULE':
        raise HTTPException(422, '订单资料来源不符')
    if ctx.source == 'ARCHIVE':
        order = archive.access(db, user, factory, ctx.id, external=bool(supplier))
        if not archive.flags(db, user, order, bool(supplier))['can_view_order_resources']:
            raise HTTPException(403, '没有历史订单资料权限')
        if ctx.kind != ('SAMPLE' if order.kind == 'SAMPLE' else 'MISC'):
            raise HTTPException(404, '历史订单类型不符')
        from app.services.carton_special_marks import associated_files
        from app.services import carton_special_purchase as purchase
        from app.models.carton_special_requests import SpecialVersion
        files = archive.attachments(db, order)
        issue_id = ctx.issue_id or order.current_version_id
        issues = purchase.issues(db, order)
        visible_issues = purchase.supplier_visible_issues(db, order, issues) if supplier else issues
        version = next((v for v in visible_issues if v['id'] == issue_id), None)
        if supplier and not version and any(v['id'] == issue_id for v in issues):
            raise HTTPException(404, '历史采购版本未向本供应商开放')
        if issue_id and issue_id != order.current_version_id:
            if not version:
                raise HTTPException(404, '历史采购版本不存在或不可见')
            frozen = json.loads(db.get(SpecialVersion, issue_id).snapshot_json)
            manifest = {(r['id'], r['sha256']) for r in frozen.get('material_manifest', [])}
            files = [f for f in files if (f.id, f.sha256) in manifest]
            # The archive stored immutable copies of confirmed originals in its manifest.
            return dict(label=order.request_no, issue=issue_id, document_no=version['document_no'],
                        ids=set(), attachments=[portal.attachment_out(r) for r in files])
        marks = associated_files(db, user, factory, external=bool(supplier), request_ids={order.id})
        return dict(label=order.request_no, issue=issue_id, document_no=version['document_no'] if version else '',
                    ids={r['id'] for r in marks.get(order.id, [])},
                    attachments=[portal.attachment_out(r) for r in files])
    order = main_order(db, user, factory, ctx.id, supplier)
    issue = portal.latest_issue(db, order)
    if ctx.kind != assets.target_kind(order):
        raise HTTPException(404, '订单类型与来源不符')
    historical = bool(ctx.issue_id and (not issue or issue.id != ctx.issue_id))
    if historical:
        issue = db.get(CartonPurchaseOrderIssue, ctx.issue_id)
        if not issue or issue.factory_id != factory or issue.order_id != order.id:
            raise HTTPException(409, '采购版本与本单不符，请重新核对')
        if supplier:
            published, _ = portal._document_projection(db, user, factory)
            if not any(r['kind'] == 'PURCHASE' and r['id'] == issue.id for r in published):
                raise HTTPException(404, '历史采购版本未向本供应商开放')
    label = (portal._purchase_order_snapshot(issue).get('order', {}).get('order_no') or issue.document_no) if supplier else order.order_no
    return dict(label=label, issue=issue.id if issue else '', historical=historical, document_no=issue.document_no if issue else '',
                order=order, attachments=[portal.attachment_out(r) for r in db.scalars(select(SupplierAttachment).where(
                    SupplierAttachment.factory_id == factory, SupplierAttachment.order_id == order.id
                ).order_by(SupplierAttachment.filename, SupplierAttachment.version.desc()))])


def issue_pins(db, asset, order_id):
    factory = asset.factory_id
    pins = set()
    # A purchase-version-specific supplier original cannot migrate to a later issue.
    for event in db.scalars(select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory, CartonAuditEvent.entity_id == asset.id,
            CartonAuditEvent.entity_type == 'carton_mark_asset', CartonAuditEvent.actor_user_id == asset.created_by,
            CartonAuditEvent.event_type == 'CARTON_MARK_ASSET_CREATED')):
        evidence = json.loads(event.detail_json).get('supplier_context', {})
        if evidence.get('order_id') == order_id and evidence.get('issue_id'):
            pins.add(evidence['issue_id'])
    pins.update(link['issue_id'] for link in targets.current(db, asset)
                if assets.purchase_target(link) and link['id'] == order_id and link.get('issue_id'))
    return pins


def listing(db, user, factory, ctx, supplier, *, identifier=None):
    from app.services import carton_asset_access as access, carton_asset_quick as quick
    from app.services import carton_mark_sharing as sharing
    origin = source(db, user, factory, ctx, supplier)
    query = select(CartonMarkAsset).where(CartonMarkAsset.factory_id == factory,
        CartonMarkAsset.is_archived.is_(False), CartonMarkAsset.recognition_source != 'materials_folder',
        CartonMarkAsset.asset_purpose == 'MATERIAL')
    if 'ids' in origin:
        query = query.where(CartonMarkAsset.id.in_(origin['ids']))
    if identifier is not None:
        query = query.where(CartonMarkAsset.id == identifier)
    supplier_legacy = None
    items = []
    for asset in db.scalars(query.order_by(CartonMarkAsset.created_at.desc(), CartonMarkAsset.id)):
        if not access.visible(db, user, asset, supplier=supplier, view_factory=factory):
            continue
        if supplier and not asset.owner_department:
            if supplier_legacy is None:
                supplier_legacy = {r.id: {o['id'] for o in orders} for r, orders in portal._supplier_mark_assets(db, user, factory)}
            if asset.id not in supplier_legacy:
                continue
        if ctx.source == 'MAIN':
            linked = supplier_legacy[asset.id] if supplier and not asset.owner_department else targets.purchase_order_ids(db, asset)
            if not origin['historical'] and ctx.id not in linked:
                continue
            pins = issue_pins(db, asset, ctx.id)
            if (pins or origin['historical']) and pins != {origin['issue']}:
                continue
        if not supplier and not asset.owner_department:
            try:
                legacy_origin_access(db, user, asset)
                sharing.ensure_asset_access(db, user, asset)
            except HTTPException:
                continue
        if identifier is not None:
            return asset
        item = quick.output(db, user, asset, supplier=supplier, view_factory=factory, supplier_candidates=[])
        # Display only the resource verified above; global collaboration targets may be unrelated.
        item['targets'] = []
        if ctx.source == 'MAIN':
            item['linked_document_no'] = origin['document_no'] if pins else ''
        items.append(item)
    if identifier is not None:
        raise HTTPException(404, '本单没有可访问的这份资料')
    anchor = None
    if ctx.source == 'MAIN' and not origin['historical'] and origin['order'].status != 'CANCELLED':
        anchor = next((r for r in targets.candidates(db, user, factory, supplier=supplier, scope='ORDERS')
                       if r['id'] == ctx.id and r['kind'] == ctx.kind), None)
    return dict(items=items, total=len(items), document_label=origin['label'], document_no=origin.get('document_no', ''),
                issue_id=origin.get('issue', ''), attachments=origin['attachments'],
                anchor={k: anchor[k] for k in ('id', 'kind', 'sheet', 'row', 'fingerprint')} if anchor else None)


def check_upload(db, user, factory, body, supplier):
    ctx = body.order_context
    if ctx.source != 'MAIN' or body.association != 'MANUAL' or body.target_scope != 'ORDERS':
        raise HTTPException(422, '从订单上传时必须明确关联本单')
    origin = source(db, user, factory, ctx, supplier)
    if origin['historical']:
        raise HTTPException(409, '采购版本已变化，请重新核对后上传')
    choices = targets.candidates(db, user, factory, supplier=supplier, scope='ORDERS')
    selected = targets.resolve_selected(choices, body.targets or ([body.target] if body.target else []))
    for row in selected:
        if row['id'] != ctx.id:
            main_order(db, user, factory, row['id'], supplier)
    if origin['order'].status == 'CANCELLED' or not any(
            r['id'] == ctx.id and r['kind'] == ctx.kind and r['fingerprint'] == ctx.fingerprint for r in selected):
        raise HTTPException(409, '订单或客户权限已变更，请重新核对本单')

def legacy_origin_access(db, user, asset, supplier=None):
    """Existing indirect file URLs must enforce the original document's scope too."""
    if asset.owner_department:
        return
    from app.services import carton_mark_sharing as sharing
    if supplier:
        visible = portal._supplier_mark_assets(db, user, asset.factory_id, asset_ids=[asset.id])
        if not visible:
            raise HTTPException(404, '历史原件未向本供应商开放')
        bindings = {link.order_id for link in asset.order_bindings} | targets.opening_purchase_order_ids(db, asset)
        if asset.bound_order_id:
            bindings.add(asset.bound_order_id)
        special = sharing.current(db, asset).get('special_orders', [])
        if bindings or special:
            for _, orders in visible:
                for order in orders:
                    if order['id'] not in bindings:
                        continue
                    pins = issue_pins(db, asset, order['id'])
                    if not pins or pins == {order['issue_id']}:
                        return
            for link in special:
                try:
                    archive.access(db, user, asset.factory_id, link['order_id'], external=True)
                    return
                except HTTPException:
                    continue
            raise HTTPException(404, '原单不在当前供应商授权范围')
    else:
        for row in sharing.related_orders(db, asset):
            if isinstance(row, CartonOrder) and row.order_kind != 'REGULAR':
                procurement.ensure_order_resources(db, user, row)
            else:
                sharing.ensure_customer(db, user, row)
        for link in sharing.current(db, asset).get('special_orders', []):
            archive.access(db, user, asset.factory_id, link['order_id'])


def picker(db, user, factory, supplier):
    from app.services import carton_mark_sharing as sharing, carton_asset_quick as quick
    if supplier:
        sources = portal.supplier_mark_assets(db, user, factory)
    else:
        sources = [s.model_dump() for s in sharing.filter_internal(db, user, assets.list_assets(db, factory))]
    items = []
    for row in sources:
        asset = assets.active_asset(db, factory, row['id'])
        try:
            legacy_origin_access(db, user, asset, supplier)
            item = quick.output(db, user, asset, supplier=supplier, view_factory=factory)
        except HTTPException:
            continue
        item['picker_source'] = dict(row, factory_id=factory)
        items.append(item)
    return dict(items=items, total=len(items))


def legacy_write_access(user, asset):
    """Carton operations revise historical originals with a distinct owned source."""
    if asset.owner_department is not None:
        return
    from app.services.business_authz import canonical_permission_for_departments
    # The shared sales editor retains its existing permission contract.
    from app.services.carton_asset_access import allowed, enabled
    sales_write = allowed(user, asset.factory_id, 'sales-business', 'manage') if enabled() else canonical_permission_for_departments(
        user, 'carton_mark:template_upload', asset.factory_id, ('sales-business',))
    if sales_write and canonical_permission_for_departments(
            user, 'customer_order:read', asset.factory_id, ('sales-business',)):
        return
    raise HTTPException(403, '历史原件只读，请上传独立新版资料')
