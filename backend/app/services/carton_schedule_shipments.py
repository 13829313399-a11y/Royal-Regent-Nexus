"""Read-only proof that a bound carton schedule demand was fully shipped."""

import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from sqlalchemy import and_, func, select

from app.models.carton_master import CartonMasterRecord
from app.models.carton_procurement import CartonCustomer
from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerShipment, OrderLedgerShipmentReversal
from app.services.carton_business_customers import KIND as BUSINESS_CUSTOMER
from app.services.carton_schedule_tracking import normalized


def _positive_quantity(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def _business_codes(db, factory, warehouse_codes):
    # The private registry is the cross-module customer identity. Neither a
    # similar display name nor an unlinked order-center code proves ownership.
    binding, customer = CartonMasterRecord, CartonCustomer
    registered = db.execute(select(binding.customer_code, binding.code, binding.data_json, customer.id).outerjoin(
        customer, and_(customer.factory_id == binding.factory_id, customer.customer_code == binding.customer_code,
                       customer.status == "ACTIVE"),
    ).where(binding.factory_id == factory, binding.kind == BUSINESS_CUSTOMER, binding.status == "ACTIVE")).all()
    warehouse_counts = Counter(normalized(warehouse) for warehouse, _, _, _ in registered)
    business_counts = Counter(normalized(business) for _, business, _, _ in registered)
    result = {}
    for warehouse, business, payload, customer_id in registered:
        if (warehouse not in warehouse_codes or not customer_id or not normalized(business)
                or warehouse_counts[normalized(warehouse)] != 1 or business_counts[normalized(business)] != 1):
            continue
        try:
            record = json.loads(payload)
        except (TypeError, ValueError):
            continue
        if isinstance(record, dict) and record.get("customer_id") == customer_id:
            result[warehouse] = business
    return result


def full_shipment_rows(db, factory, rows):
    """Return the object IDs of independently proven missing-contract rows."""
    demands = defaultdict(dict)
    for row in rows:
        if row.get("schedule_section") == "CANCELLED":
            continue
        customer = row.get("schedule_customer_code")
        po = normalized(row.get("customer_po"))
        sku = normalized(row.get("item_no"))
        quantity = _positive_quantity(row.get("quantity"))
        if customer and po and sku and quantity is not None:
            demands[(customer, po, sku, quantity)][id(row)] = not normalized(row.get("contract_no"))
    # Shipment is a one-to-one witness. A second live schedule row claiming
    # the same demand leaves it unresolved even if that row has a contract.
    candidates = {}
    for demand, sources in demands.items():
        if len(sources) != 1:
            continue
        (identifier, missing_contract), = sources.items()
        if missing_contract:
            candidates[demand] = identifier
    if not candidates:
        return set()

    business_codes = _business_codes(db, factory, {key[0] for key in candidates})
    by_demand = {
        (business_codes[customer], po, sku, quantity): identifier
        for (customer, po, sku, quantity), identifier in candidates.items()
        if customer in business_codes
    }
    if not by_demand:
        return set()

    line, shipment = OrderLedgerLine, OrderLedgerShipment
    reversal = OrderLedgerShipmentReversal
    # Generic reference_no can be a contract or other reference for some
    # templates. Use the explicit ledger customer PO and the effective SKU.
    ledger_po = line.data["po_no"].as_string()
    # Pull demand and non-reversed movement quantity in the same DB statement.
    shipped = select(func.sum(shipment.quantity)).outerjoin(reversal, reversal.shipment_id == shipment.id).where(
        shipment.factory_id == factory, shipment.line_id == line.id, reversal.shipment_id.is_(None),
    ).correlate(line).scalar_subquery()
    query = select(line.customer_code, ledger_po, line.product_no, line.quantity, line.status, shipped).where(
        line.factory_id == factory, line.customer_code.in_({key[0] for key in by_demand}),
        line.quantity.in_({key[3] for key in by_demand}),
    )
    matching = defaultdict(list)
    for customer, po, sku, quantity, status, total in db.execute(query):
        key = (customer, normalized(po), normalized(sku), quantity)
        if key in by_demand:
            matching[key].append((status, total))
    return {
        identifier for key, identifier in by_demand.items()
        if matching[key] == [("active", key[3])]
    }
