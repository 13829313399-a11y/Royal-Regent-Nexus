"""Supplier and warehouse workspaces and activity queries."""
from sqlalchemy import and_, func, or_, select
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
    CartonSupplier,
)
from app.models.carton_supplier_portal import SupplierShipment, SupplierShipmentLine
from app.services import carton_supplier_receipt_link as receipt_link
from app.services.carton_procurement import _purchase_order_snapshot

from app.services.carton_supplier_access import (
    VISIBLE_STATES,
    fixed_supplier,
    internal_permission,
    supplier_access,
    supplier_factories,
)
from app.services.carton_supplier_delivery_status import shipment_out, visible_shipment_ids
from app.services.carton_supplier_documents import _papers_required_for_purchase_document


def workspace(db, user, factory, *, internal=False, responsibility_scope="OWN", include_shipments=True):
    from app.services.carton_customer_assignment import can_receive_all_customers
    if internal:
        internal_permission(user, factory, "carton_procurement:read")
        supplier_id = fixed_supplier(db, factory).id
    else:
        supplier_id = supplier_access(db, user, factory).id
    order_query = select(CartonOrder).where(CartonOrder.factory_id == factory, CartonOrder.supplier_id == supplier_id,
        CartonOrder.deleted_at.is_(None),
        CartonOrder.status.in_(VISIBLE_STATES | {"DRAFT", "CONFIRMED"} if internal else VISIBLE_STATES))
    if internal:
        from app.services.carton_procurement import readable_order_predicate
        resource_scope = readable_order_predicate(user, factory, receiving=True)
        order_query = order_query.where(resource_scope)
        if responsibility_scope == "OWN" and not can_receive_all_customers(user, factory):
            from app.services.carton_customer_assignment import customer_predicate
            order_query = order_query.where(customer_predicate(user, factory, CartonOrder.customer_code))
    orders = list(db.scalars(order_query.order_by(CartonOrder.due_date, CartonOrder.order_no)))
    from app.services.carton_supplier_projection import order_page_out, shipment_page_inputs
    result = order_page_out(db, orders, internal=internal)
    supplier_name = db.get(CartonSupplier, supplier_id).supplier_name
    if not include_shipments:
        return {"factory_id": factory, "supplier_name": supplier_name,
                "orders": [row for row in result if row], "shipments": []}
    shipment_query = select(SupplierShipment).where(SupplierShipment.factory_id == factory, SupplierShipment.supplier_id == supplier_id)
    if internal:
        hidden = (select(SupplierShipmentLine.shipment_id)
            .join(CartonOrderLine, CartonOrderLine.id == SupplierShipmentLine.order_line_id)
            .join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id)
            .where(CartonOrder.factory_id == factory, ~resource_scope))
        shipment_query = shipment_query.where(SupplierShipment.id.not_in(hidden))
    shipments = list(db.scalars(shipment_query.order_by(SupplierShipment.created_at.desc())))
    allowed = visible_shipment_ids(db, user, factory, shipments) if internal else set()
    if internal and responsibility_scope == "OWN":
        shipments = [row for row in shipments if row.id in allowed]
    projected = shipment_page_inputs(db, shipments, internal=internal)
    return {"factory_id": factory, "supplier_name": supplier_name,
        "orders": [row for row in result if row], "shipments": [dict(shipment_out(db, row, internal=internal, projection=projected[row.id]), **({"can_operate": row.id in allowed} if internal else {})) for row in shipments]}


def _activity_rules(db, user, factory):
    supplier = supplier_access(db, user, factory)
    order_rows = db.scalars(select(CartonOrder).where(
        CartonOrder.factory_id == factory, CartonOrder.supplier_id == supplier.id,
        CartonOrder.status.in_(VISIBLE_STATES))).all()
    order_nos = {row.id: row.order_no for row in order_rows}
    order_ids = set(order_nos)
    issue_rows = db.scalars(select(CartonPurchaseOrderIssue).where(
        CartonPurchaseOrderIssue.factory_id == factory,
        CartonPurchaseOrderIssue.order_id.in_(order_ids),
        CartonPurchaseOrderIssue.document_type != "LEGACY_BASELINE")).all()
    issue_nos = {row.id: row.document_no for row in issue_rows}
    issue_actions = {row.id: ("待接单版本已发送" if _papers_required_for_purchase_document(_purchase_order_snapshot(row))
                             else "采购单已生成") for row in issue_rows}
    shipments = db.scalars(select(SupplierShipment).where(
        SupplierShipment.factory_id == factory, SupplierShipment.supplier_id == supplier.id)).all()
    shipment_nos = {row.id: row.delivery_note_no for row in shipments}
    allowed = {
        "PURCHASE_ORDER_ISSUED": ("carton_purchase_order_issue", issue_nos, issue_actions),
        "ORDER_DATES_CHANGED": ("carton_order", order_nos, "内部订单交期已变更"),
        "ORDER_CANCELLED": ("carton_order", order_nos, "内部订单已取消"),
        "ORDER_REDUCED": ("carton_order", order_nos, "内部订单已减单"),
        "ORDER_RETURNED": ("carton_order", order_nos, "内部订单已退单"),
        "SUPPLIER_CANCELLATION_ACKNOWLEDGED": ("carton_order", order_nos, "供应商已收到取消通知"),
        "SUPPLIER_SHIPMENT_DEFERRED": ("supplier_shipment", shipment_nos, "仓库反馈暂未到货，继续待收"),
        "SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED": ("supplier_shipment", shipment_nos, "未到货反馈已更正，重新待收"),
        "DELIVERY_SHORTFALL_REOPENED": ("supplier_shipment", shipment_nos, "短送结束已更正，选中余量重新待收"),
        "SUPPLIER_PAPER_ACCEPTED": ("carton_order", order_nos, "纸品已确认接单"),
        "SUPPLIER_SHIPMENT_CREATED": ("supplier_shipment", shipment_nos, "供应商已确认发货"),
        "SUPPLIER_SHIPMENT_RECEIVED": ("supplier_shipment", shipment_nos, "仓库已核实送货"),
        receipt_link.EVENT: ("supplier_shipment", shipment_nos, "仓库已关联原入库凭证"),
        "SUPPLIER_SHIPMENT_NOT_RECEIVED": ("supplier_shipment", shipment_nos, "仓库反馈未收到"),
        "SUPPLIER_SHIPMENT_RECEIPT_REVERSED": ("supplier_shipment", shipment_nos, "原收料已冲销，等待仓库更正"),
        "SUPPLIER_SHIPMENT_LINE_LINKED": ("supplier_shipment", shipment_nos, "无单纸品已关联正式订单"),
    }
    return allowed


def _supplier_activity_label(rule, identifier):
    return rule[2][identifier] if isinstance(rule[2], dict) else rule[2]


def supplier_activity_page(db, user, factory="", *, search="", event_type="", date_from="", date_to="", sort="DESC", limit=50, offset=0):
    from app.services.carton_query import date_bounds, literal_pattern
    first, after = date_bounds(date_from, date_to)
    factories = [factory] if factory else [supplier.factory_id for supplier in supplier_factories(db, user)]
    rules = {scope: _activity_rules(db, user, scope) for scope in factories}
    # Match each event to its allowed entity and supplier-owned ID before both
    # counting and paging. Never search or return the raw internal detail JSON.
    scopes = [and_(CartonAuditEvent.factory_id == scope, CartonAuditEvent.event_type == code,
                   CartonAuditEvent.entity_type == rule[0], CartonAuditEvent.entity_id.in_(rule[1]))
              for scope, allowed in rules.items() for code, rule in allowed.items()]
    query = select(CartonAuditEvent).where(or_(*scopes) if scopes else CartonAuditEvent.id.in_([]))
    if event_type:
        query = query.where(CartonAuditEvent.event_type == event_type)
    if first:
        query = query.where(CartonAuditEvent.created_at >= first)
    if after:
        query = query.where(CartonAuditEvent.created_at < after)
    if search:
        term = search.casefold()
        matches = [and_(CartonAuditEvent.factory_id == scope, CartonAuditEvent.event_type == code,
                        CartonAuditEvent.entity_id.in_([key for key, number in rule[1].items()
                            if term in number.casefold() or term in _supplier_activity_label(rule, key).casefold()]))
                   for scope, allowed in rules.items() for code, rule in allowed.items()]
        query = query.where(or_(CartonAuditEvent.actor_name.ilike(literal_pattern(search), escape="!"), *matches))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(CartonAuditEvent.sequence.asc() if sort == "ASC" else CartonAuditEvent.sequence.desc()).limit(limit).offset(offset))
    result = []
    for row in rows:
        rule = rules[row.factory_id][row.event_type]
        result.append({
            "id": row.id, "created_at": row.created_at, "action": _supplier_activity_label(rule, row.entity_id),
            "reference_no": rule[1][row.entity_id], "actor_name": row.actor_name or "系统",
            "factory_id": row.factory_id, "event_type": row.event_type,
        })
    return {"items": result, "total": total, "limit": limit, "offset": offset}


def supplier_activity(db, user, factory):
    return supplier_activity_page(db, user, factory, limit=500)["items"]
