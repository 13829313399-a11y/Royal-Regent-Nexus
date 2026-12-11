"""Supplier portal entry points and existing shipping-mark resources."""
import json
from types import SimpleNamespace
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_mark import CartonMarkAsset, CartonMarkDocument, CartonMarkTemplate
from app.services import carton_mark_assets as mark_assets
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
)
from app.schemas.carton_supplier_portal import SupplierMarkTemplateOut
from app.services import carton_supplier_notifications as shipment_notifications
from app.services import carton_supplier_receipt_link as receipt_link
from app.services.carton_procurement import (
    _audit,
    _lock_receipt_factory,
    _pending_received_by_line,
    _purchase_order_snapshot,
    fulfilled_by_line,
    now_text,
)

from app.services.carton_supplier_access import (
    OPEN_STATES,
    TABLES,
    VISIBLE_STATES,
    _sample_link_id,
    fingerprint,
    fixed_supplier,
    internal_permission,
    supplier_access,
    supplier_factories,
    supplier_permission,
)
from app.services.carton_supplier_attachments import MAX_FILE, attachment_download, validate_file
from app.services.carton_supplier_delivery_corrections import (
    change_non_arrival,
    link_sample_receipt,
    link_shipment_line,
    reopen_reversed_shipment,
)
from app.services.carton_supplier_delivery_status import (
    _closed_source_linkable,
    _shipment_sources,
    attachment_out,
    blocked_replacement_lines,
    ensure_shipment_customers,
    outstanding,
    pending_shipments,
    shipment_out,
    shipment_sources,
    visible_shipment,
    visible_shipment_ids,
)
from app.services.carton_supplier_dispatch import create_shipment
from app.services.carton_supplier_documents import (
    SUPPLIER_ORDER_IMPORT_HEADERS,
    _document_projection,
    _dongkang_production_remark,
    _dongkang_remark,
    _excel_text,
    _supplier_import_dimensions,
    documents,
    export_documents,
    export_supplier_order_import,
)
from app.services.carton_supplier_orders import (
    _snapshot_line_no,
    accept_line,
    accept_lines,
    acceptance_order_ids,
    acceptance_summary,
    acknowledge_cancellation,
    acknowledge_rush,
    cancellation_notice,
    executable,
    latest_issue,
    order_out,
    supplier_order,
)
from app.services.carton_supplier_receiving import receive_shipment
from app.services.carton_supplier_workspace import supplier_activity, supplier_activity_page, workspace


def _mark_identity(customer_name, po, item, contract_number):
    return tuple(" ".join(value.strip().split()).casefold() for value in
        (customer_name, po, item, contract_number))


def _supplier_mark_orders(db, user, factory):
    """Current issued identities; unissued orders still take part in ambiguity checks."""
    from app.services.carton_asset_targets import identity
    from app.services.carton_supplier_read_inputs import latest_ordinary_issues

    supplier = supplier_access(db, user, factory)
    projections, eligible = [], {}
    orders = mark_assets.available_orders(db, factory)
    latest = latest_ordinary_issues(db, factory, [order.id for order in orders])
    for order in orders:
        issue = latest.get(order.id)
        header = _purchase_order_snapshot(issue).get("order", {}) if issue else {}
        if not isinstance(header, dict):
            header = {}
        # Unissued orders still participate in detecting cross-customer collisions.
        projections.append(SimpleNamespace(id=order.id, order_no=order.order_no, order_kind=order.order_kind,
            contract_no=str(header.get("contract_no", order.contract_no)),
            customer_code=str(header.get("customer_code", order.customer_code)),
            customer_name=str(header.get("customer_name", order.customer_name)),
            item_no=str(header.get("item_no", order.item_no)), current_source_matches=identity(header) == identity(dict(
                customer_code=order.customer_code, contract_no=order.contract_no, item_no=order.item_no, customer_po=order.customer_po))))
        if (issue and order.supplier_id == supplier.id
                and header.get("supplier_id") == supplier.id
                and order.status in OPEN_STATES | {"COMPLETED"}):
            eligible[order.id] = dict(id=order.id, issue_id=issue.id, document_no=issue.document_no, order_kind=mark_assets.target_kind(order),
                customer_name=str(header.get("customer_name") or ""),
                contract_no=str(header.get("contract_no") or ""),
                customer_po=str(header.get("customer_po") or ""),
                item_no=str(header.get("item_no") or ""))
    return supplier, projections, eligible


def _supplier_special_orders(db, factory, supplier, audiences):
    from app.models.carton_special_requests import SpecialRequest, SpecialVersion
    from app.services.carton_supplier_read_inputs import batches
    identifiers = {link['order_id'] for audience in audiences.values() for link in audience.get('special_orders', [])}
    visible = {}
    for part in batches(sorted(identifiers)):
        deleted = select(SpecialVersion.id).where(SpecialVersion.request_id == SpecialRequest.id, SpecialVersion.action == 'DELETED').exists()
        for order in db.scalars(select(SpecialRequest).where(SpecialRequest.factory_id == factory,
                SpecialRequest.supplier_id == supplier.id, SpecialRequest.status.not_in(['SUBMITTED', 'CANCELLED']),
                SpecialRequest.id.in_(part), ~deleted)):
            visible[order.id] = order
    return visible


def _mark_library_rows(db, factory, asset_ids):
    from sqlalchemy.orm import selectinload
    query = select(CartonMarkAsset).where(CartonMarkAsset.factory_id == factory, CartonMarkAsset.is_archived.is_(False),
        CartonMarkAsset.recognition_source != 'materials_folder')
    if asset_ids is not None:
        query = query.where(CartonMarkAsset.id.in_(asset_ids))
    return list(db.scalars(query.options(selectinload(CartonMarkAsset.order_bindings))
        .order_by(CartonMarkAsset.created_at.desc(), CartonMarkAsset.id.desc())))


def _supplier_mark_assets(db, user, factory, *, asset_ids=None, audiences=None, orders_input=None, special_orders=None, rows=None):
    """Share source files by contract using issued headers, with factory-wide ambiguity checks."""
    from contextlib import nullcontext
    from app.services import carton_asset_access as ownership, carton_mark_sharing as sharing
    from app.services.carton_asset_read_inputs import listing_inputs, asset_inputs, target_row
    from app.services.carton_asset_context import revision_would_replace_issued_original
    from app.services.carton_mark_asset_workflow import current as workflow
    supplier, projections, eligible = orders_input or _supplier_mark_orders(db, user, factory)
    audiences = sharing.states(db, factory) if audiences is None else audiences
    current_matches = {row.id for row in projections if row.current_source_matches}
    result = []
    if rows is None:
        rows = _mark_library_rows(db, factory, asset_ids)
    if special_orders is None:
        special_orders = _supplier_special_orders(db, factory, supplier, audiences)
    scope = nullcontext() if all(asset_inputs(db, row) is not None for row in rows) else listing_inputs(db, rows, factory)
    with scope:
        for asset in rows:
            if asset.asset_purpose=='EVIDENCE':continue
            if ownership.managed(asset) and not ownership.visible(db,user,asset,supplier=supplier):continue
            audience = audiences.get(asset.id, {})
            if audience.get('sharing_mode') == 'INTERNAL':
                continue
            explicitly_shared = audience.get('sharing_mode') == 'SUPPLIER'
            if explicitly_shared and audience.get('shared_supplier_id') != supplier.id:
                continue
            matches = mark_assets.matching_asset_orders(asset, projections)
            explicit = asset.recognition_source in {"manual_order", "manual_orders"} or bool(asset.bound_order_id)
            ambiguous = not explicit and len({mark_assets.identity(o.customer_code) for o in matches}) > 1
            orders = [eligible[o.id] for o in matches if o.id in eligible]
            if asset.owner_department:
                orders = [order for order in orders if order['id'] in current_matches]
            else:
                from app.services.carton_asset_targets import opening_purchase_order_ids
                carried = opening_purchase_order_ids(db, asset)
                orders = [order for order in orders if order['id'] not in carried or order['id'] in current_matches]
            if orders and workflow(db, asset).previous_asset_id:
                orders = [row for row in orders if not revision_would_replace_issued_original(
                    db, asset, target_row(db, CartonOrder, factory, row['id']), row['issue_id'])]
            special_visible = any(link['order_id'] in special_orders for link in audience.get('special_orders', []))
            if explicitly_shared or (not ambiguous and orders) or special_visible:
                result.append((asset, orders))
    return result


def supplier_mark_assets(db, user, factory, *, asset_ids=None):
    from app.services.carton_asset_read_inputs import listing_inputs
    orders = _supplier_mark_orders(db, user, factory)
    rows = _mark_library_rows(db, factory, asset_ids)
    with listing_inputs(db, rows, factory) as scope:
        audiences = {row.id: record["audience"] for row in rows if (record := scope["assets"][factory, row.id])["audience"]}
        special_orders = _supplier_special_orders(db, factory, orders[0], audiences)
        visible = _supplier_mark_assets(db, user, factory, audiences=audiences, orders_input=orders, special_orders=special_orders, rows=rows)
        workflows = {row.id: scope["assets"][factory, row.id]["workflow"] for row in rows if scope["assets"][factory, row.id]["workflow"]}
        return _supplier_asset_output(db, user, factory, visible, orders, audiences, special_orders, workflows)


def _supplier_asset_output(db, user, factory, visible, orders, audiences, special_orders, workflows):
    from app.schemas.carton_mark import CartonMarkAssetWorkflow
    supplier, _, eligible = orders
    from app.services.carton_supplier_asset_status import can_classify, legacy_origins
    origins = legacy_origins(db, [asset for asset, _ in visible])
    revisions = dict(db.execute(select(CartonOrder.id, CartonOrder.revision).where(
        CartonOrder.factory_id == factory, CartonOrder.id.in_(eligible))).all())
    def audience(asset, orders):
        state = dict(audiences.get(asset.id, {}))
        state['pending_bindings'] = [x for x in state.get('pending_bindings', [])
            if x['supplier_id'] == supplier.id and x['order_id'] in eligible]
        state['special_orders'] = [x for x in state.get('special_orders', []) if x['order_id'] in special_orders]
        from app.services.carton_mark_associations import projection
        # The public identity belongs to the issued purchase order. Only the
        # compare-and-save revision comes from the mutable internal order.
        state['associations'] = [dict(order_kind=order['order_kind'], order_id=order['id'],
            contract_no=order['contract_no'], customer_name=order['customer_name'], item_no=order['item_no'],
            expected_revision=revisions[order['id']], issue_id=order['issue_id'], line_id='')
            for order in orders if order['id'] in eligible]
        state['associations'] += projection(db, asset, [], state, special_orders=special_orders)
        return state
    result = []
    for asset, orders in visible:
        state = audience(asset, orders)
        result.append(dict(id=asset.id, revision=asset.revision, file_name=asset.file_name, kind=asset.kind,
            photo_group_id=asset.photo_group_id,
            size_bytes=asset.size_bytes, contract_number="、".join(sorted({order["contract_no"] for order in orders})),
            created_at=asset.created_at, orders=orders, binding_status='BOUND' if orders or state.get('special_orders') else 'UNBOUND', **state,
            workflow=workflows.get(asset.id, CartonMarkAssetWorkflow()).model_dump(),
            can_classify=can_classify(db, user, asset, supplier,
                workflow=workflows.get(asset.id, CartonMarkAssetWorkflow()), origins=origins)))
    return result


def supplier_mark_asset_document(db, user, factory, asset_id):
    asset = next((asset for asset, _ in _supplier_mark_assets(db, user, factory)
        if asset.id == asset_id), None)
    if asset is None:
        raise HTTPException(404, "未找到可查看的箱唛资料")
    from app.services.carton_asset_context import legacy_origin_access
    legacy_origin_access(db, user, asset, supplier_access(db, user, factory))
    return asset


def _visible_supplier_mark_templates(db, user, factory):
    from app.services.carton_asset_context import issued_originals, revision_would_replace_issued_original

    supplier = supplier_access(db, user, factory)
    orders = db.scalars(select(CartonOrder).where(
        CartonOrder.factory_id == factory, CartonOrder.supplier_id == supplier.id, CartonOrder.order_kind == "REGULAR",
        CartonOrder.status.in_(OPEN_STATES | {"COMPLETED"}))).all()
    issued_identities = {}
    for order in orders:
        issue = latest_issue(db, order)
        if issue is None:
            continue
        header = _purchase_order_snapshot(issue).get("order", {})
        if not isinstance(header, dict) or header.get("supplier_id") != supplier.id:
            continue
        identity = _mark_identity(str(header.get("customer_name") or ""),
            str(header.get("customer_po") or header.get("contract_no") or ""),
            str(header.get("item_no") or ""), str(header.get("contract_no") or ""))
        issued_identities.setdefault(identity, []).append((order, issue.id, issued_originals(db, order)))
    if not issued_identities:
        return []
    candidates = db.scalars(select(CartonMarkTemplate).where(
        CartonMarkTemplate.factory_id == factory)).all()
    latest_by_identity = {}
    for template in candidates:
        identity = _mark_identity(template.customer_name, template.po, template.item,
            template.contract_number)
        if identity not in issued_identities:
            continue
        reviewed_sources = json.loads(template.check_result_json).get("source_assets", [])
        originals = [asset for row in reviewed_sources if (asset := db.get(CartonMarkAsset, row["id"]))]
        if originals and all(any(revision_would_replace_issued_original(db, asset, order, issue, evidence=evidence)
                                 for asset in originals)
                             for order, issue, evidence in issued_identities[identity]):
            continue
        previous = latest_by_identity.get(identity)
        if previous is None or (template.version, template.created_at, template.id) > (
            previous.version, previous.created_at, previous.id):
            latest_by_identity[identity] = template
    return sorted((template for template in latest_by_identity.values()
        if not template.is_archived and (template.check_status == "核对通过" or template.manual_released_at)),
        key=lambda template: (template.created_at, template.id), reverse=True)


def supplier_mark_templates(db, user, factory):
    templates = _visible_supplier_mark_templates(db, user, factory)
    if not templates:
        return []
    documents = {}
    for template_id, kind, filename in db.execute(select(
        CartonMarkDocument.template_id, CartonMarkDocument.kind, CartonMarkDocument.file_name).where(
        CartonMarkDocument.factory_id == factory,
        CartonMarkDocument.template_id.in_([template.id for template in templates]))):
        documents.setdefault(template_id, {})[kind] = filename
    return [SupplierMarkTemplateOut(id=template.id, customer_name=template.customer_name,
        po=template.po, item=template.item, contract_number=template.contract_number,
        version=template.version, check_status=template.check_status,
        manual_released=bool(template.manual_released_at),
        excel_file_name=documents[template.id]["source_excel"],
        pdf_file_name=documents[template.id]["print_pdf"], created_at=template.created_at)
        for template in templates if {"source_excel", "print_pdf"} <= documents.get(template.id, {}).keys()]


def supplier_mark_document(db, user, factory, template_id, kind):
    if kind not in {"source_excel", "print_pdf"}:
        raise HTTPException(422, "箱唛文档类型无效")
    if not any(template.id == template_id for template in _visible_supplier_mark_templates(db, user, factory)):
        raise HTTPException(404, "未找到可查看的箱唛资料")
    available_kinds = set(db.scalars(select(CartonMarkDocument.kind).where(
        CartonMarkDocument.factory_id == factory,
        CartonMarkDocument.template_id == template_id)).all())
    if not {"source_excel", "print_pdf"} <= available_kinds:
        raise HTTPException(404, "箱唛文档不完整")
    document = db.scalar(select(CartonMarkDocument).where(
        CartonMarkDocument.factory_id == factory,
        CartonMarkDocument.template_id == template_id, CartonMarkDocument.kind == kind))
    if document is None:
        raise HTTPException(404, "箱唛文档不存在")
    return document
