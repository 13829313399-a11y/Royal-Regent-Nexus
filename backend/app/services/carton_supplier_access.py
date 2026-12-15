"""Supplier identity, factory permissions and request fingerprints."""
import hashlib
import json
import re
from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from app.models.carton_mark import CartonMarkAsset
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonPurchaseOrderIssue,
    CartonSupplier,
)
from app.models.carton_supplier_portal import SupplierShipment
from app.services.auth import authorization_decision, has_permission_in_scope
from app.services.carton_procurement import (
    CARTON_DEFAULT_SUPPLIER_CODE,
    CARTON_DEPARTMENTS,
    configured_dongkang_supplier,
    require_carton_factory,
)

OPEN_STATES = {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}

VISIBLE_STATES = OPEN_STATES | {"COMPLETED", "CANCELLED"}

TABLES = ("carton_supplier_members", "carton_supplier_commitments", "carton_supplier_shipments", "carton_supplier_shipment_lines", "carton_supplier_unmatched_lines", "carton_supplier_attachments")


def _sample_link_id(receipt_line_id):
    return f"CAE-SAMPLE-LINK-{receipt_line_id}"


def _dimension_unit(value):
    match = re.search(r"(inch|in|英寸|cm|厘米)\s*$", str(value or ""), re.IGNORECASE)
    if not match:
        return ""
    return "in" if match.group(1).casefold() in {"inch", "in", "英寸"} else "cm"


def internal_permission(user, factory, *permissions):
    factory = require_carton_factory(factory)
    for permission in permissions:
        if not any(has_permission_in_scope(user, permission, factory, dept) for dept in CARTON_DEPARTMENTS):
            raise HTTPException(403, "没有当前厂区的供应商协同管理权限")
    return factory


def fixed_supplier(db, factory):
    supplier = configured_dongkang_supplier(db, factory)
    if not supplier or supplier.status != "ACTIVE":
        raise HTTPException(409, "当前厂区未配置有效的河源东康供应商")
    return supplier


def _supplier_has_sources(db, supplier):
    """Service evidence for one factory; never confers actor authorization."""
    from app.models.carton_special_requests import SpecialRequest
    from app.services import carton_mark_sharing as sharing
    def has_shared_sources(supplier):
        from app.services.carton_materials import has_supplier_folders
        if has_supplier_folders(db, supplier.factory_id, supplier.id): return True
        audiences = sharing.states(db, supplier.factory_id)
        shared_ids = [identifier for identifier, state in audiences.items()
            if state['sharing_mode'] == 'SUPPLIER' and state['shared_supplier_id'] == supplier.id]
        return bool(shared_ids and db.scalar(select(CartonMarkAsset.id).where(
            CartonMarkAsset.factory_id == supplier.factory_id, CartonMarkAsset.is_archived.is_(False),
            CartonMarkAsset.id.in_(shared_ids)).limit(1)))
    return bool(db.scalar(select(SupplierShipment.id).where(
        SupplierShipment.factory_id == supplier.factory_id, SupplierShipment.supplier_id == supplier.id).limit(1)) or db.scalar(
        select(CartonOrder.id).join(CartonPurchaseOrderIssue, and_(
            CartonPurchaseOrderIssue.order_id == CartonOrder.id,
            CartonPurchaseOrderIssue.factory_id == CartonOrder.factory_id)).where(
                CartonOrder.factory_id == supplier.factory_id,
                CartonOrder.supplier_id == supplier.id,
                CartonOrder.status.in_(VISIBLE_STATES)).limit(1)) or db.scalar(select(SpecialRequest.id).where(
                    SpecialRequest.factory_id == supplier.factory_id, SpecialRequest.supplier_id == supplier.id,
                    SpecialRequest.status != "SUBMITTED").limit(1)) or has_shared_sources(supplier) or db.scalar(select(CartonAuditEvent.id).where(
                        CartonAuditEvent.factory_id == supplier.factory_id,
                        or_(and_(CartonAuditEvent.entity_type == "carton_supplier_payables", CartonAuditEvent.event_type == "SUPPLIER_PAYABLES_ACTION"),
                            and_(CartonAuditEvent.entity_type == "carton_price_correction", CartonAuditEvent.event_type == "RECEIPT_PRICE_CORRECTION_ACTION"))).limit(1)))


def supplier_factories(db, user):
    """Dongkang service factories with issued formal or published special requests."""
    if not supplier_permission(user, "carton_supplier:read", "*"):
        return []
    suppliers = db.scalars(select(CartonSupplier).where(CartonSupplier.supplier_code == CARTON_DEFAULT_SUPPLIER_CODE,
        CartonSupplier.status == "ACTIVE").order_by(CartonSupplier.factory_id)).all()
    return [supplier for supplier in suppliers if supplier_permission(
        user, "carton_supplier:read", supplier.factory_id) and _supplier_has_sources(db, supplier)]


def supplier_permission(user, permission, factory):
    # This module uses the evaluated IAM decision even during the legacy rollout;
    # its dedicated global overrides never change authorization in other modules.
    return (authorization_decision(user, permission, "*", "*")[0]
        and authorization_decision(user, permission, factory, "*")[0])


def supplier_access(db, user, factory, permission="carton_supplier:read", *, require_sources=True):
    factory = require_carton_factory(factory)
    # A scoped guard needs only this factory's evidence, not a scan of every
    # service factory. Keep read and operation permissions live on every call.
    if not supplier_permission(user, "carton_supplier:read", factory) or not supplier_permission(user, permission, factory):
        raise HTTPException(403, "账号无权访问此厂区的供应商订单")
    scope = db.info.get("carton_asset_listing")
    key = (factory, require_sources)
    if scope is not None and key in scope["supplier"]:
        return scope["supplier"][key]
    supplier = configured_dongkang_supplier(db, factory)
    if supplier is None or supplier.status != "ACTIVE" or (require_sources and not _supplier_has_sources(db, supplier)):
        raise HTTPException(403, "账号无权访问此厂区的供应商订单")
    if scope is not None:
        scope["supplier"][key] = supplier
    return supplier


def fingerprint(payload):
    data = payload.model_dump(mode="json")
    # Preserve request identities of ordinary shipments/receipts submitted before late-document support.
    if data.get("registration_mode") == "SHIPMENT":
        data.pop("registration_mode")
    if data.get("new_delivery_confirmation") is False:
        data.pop("new_delivery_confirmation")
    if data.get("remaining_action") == "CLOSE":
        data.pop("remaining_action")  # Preserve pre-batch receipt request fingerprints.
    for line in data.get("lines", []):
        if line.get("workshop_id") == "":
            line.pop("workshop_id")  # Preserve historical receipt retry fingerprints.
        if line.get("close_remaining") is False:
            line.pop("close_remaining", None)
        if line.get("replenishment_issue_id") is None:
            line.pop("replenishment_issue_id", None)  # Keep pre-bridge receipt retry identities.
        if line.get("unit_price", "provided") is None:
            line.pop("unit_price")
        if line.get("free_confirmed") is False:
            line.pop("free_confirmed")
        if line.get("price_action") == "MATCH":
            line.pop("price_action")
        if line.get("price_reason") == "":
            line.pop("price_reason")
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
