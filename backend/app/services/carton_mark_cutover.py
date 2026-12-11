"""Explicit, append-only links from a confirmed original to carried purchase orders."""
from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonOrder
from app.services import carton_asset_access as access, carton_asset_targets as targets
from app.services import carton_mark_assets as assets, carton_mark_sharing as sharing
from app.services.carton_supplier_access import OPEN_STATES


def ensure_source(db, user, factory, asset, *, supplier=None, department=None):
    access.require_warehouse_targets(user, factory, department=department, supplier=supplier, asset=asset)
    if asset is None or asset.asset_purpose != "MATERIAL" or asset.photo_group_id:
        raise HTTPException(422, "请选择同厂的单份普通箱唛原件")
    access.ensure(db, user, asset, write=True, view_factory=factory, collaborate=True,
                  collaboration_action="associate")
    if not asset.owner_department:
        from app.services.carton_asset_context import legacy_origin_access

        legacy_origin_access(db, user, asset)
        if (asset.recognition_source not in {"manual_orders", "manual_order"}
                and not asset.bound_order_id and not asset.order_bindings
                and (asset.contract_number or (asset.candidates_json or '[]').strip() != '[]')):
            raise HTTPException(422, "旧资料的原关联仍待核实，请先确认旧关联")


def available(db, user, factory, asset, *, supplier=None, department=None):
    ensure_source(db, user, factory, asset, supplier=supplier, department=department)
    return eligible_orders(db, user, factory, asset)


def eligible_orders(db, user, factory, asset):
    carried = select(CartonAuditEvent.entity_id).where(
        CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_type == "carton_order",
        CartonAuditEvent.event_type == "OPENING_PURCHASE_IMPORTED",
    )
    open_ids = set(db.scalars(select(CartonOrder.id).where(
        CartonOrder.factory_id == factory, CartonOrder.id.in_(carried),
        CartonOrder.deleted_at.is_(None), CartonOrder.status.in_(OPEN_STATES),
    )))
    if not open_ids:
        return []
    existing = targets.current(db, asset)
    bound_ids = {row["id"] for row in existing if row["kind"] != "SCHEDULE"}
    related = sharing.related_orders(db, asset)
    customer_codes = {row['customer_code'] for row in existing if row.get('customer_code')}
    customer_codes.update(order.customer_code for order in related if order.customer_code)
    supplier_ids = {row['supplier_id'] for row in existing if row.get('supplier_id')}
    supplier_ids.update(order.supplier_id for order in related if order.supplier_id)
    audience = sharing.current(db, asset)
    recipient = audience["shared_supplier_id"] if audience["sharing_mode"] == "SUPPLIER" else ""
    return [
        row for row in targets.candidates(db, user, factory, scope="ORDERS")
        if row["id"] in open_ids and row["id"] not in bound_ids
        and (not customer_codes or row["customer_code"] in customer_codes)
        and (not supplier_ids or row["supplier_id"] in supplier_ids)
        and (not recipient or row["supplier_id"] == recipient)
        and (not asset.owner_supplier_id or row["supplier_id"] == asset.owner_supplier_id)
    ]


def append(db, user, factory, asset, selected):
    if not selected:
        raise HTTPException(422, "请明确选择要追加关联的在途采购单")
    choices = eligible_orders(db, user, factory, asset)
    rows = targets.resolve_selected(choices, selected)
    # The original is pinned by asset ID and SHA, not by the opening purchase
    # issue number. Later issues retain the link only for the same order identity.
    for row in rows:
        row.pop("issue_id", None)
    return rows


def save_links(db, user, asset, added):
    # Keep original target and supplier collaboration events intact. Ordinary
    # association writes can still replace the displayed targets in the usual way.
    assets.audit(db, user, asset, targets.OPENING_EVENT, dict(
        revision=asset.revision, targets=added, sha256=asset.sha256,
    ))
    db.flush()
