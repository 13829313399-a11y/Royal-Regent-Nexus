"""Evidence rules for projecting the weekly schedule without altering the ledger."""

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING

from sqlalchemy import select, tuple_
from sqlalchemy.orm import aliased

from app.models.carton_procurement import CartonInventoryMovement
from app.services.carton_schedule_decisions import PLACED
from app.services.carton_schedule_quantity_matching import packing
from app.services.carton_schedule_tracking import normalized


def template_example(row):
    note = normalized(row.get("note"))
    return (row.get("template") == "unified-item" and not normalized(row.get("shipping_item_no"))
            and normalized(row.get("contract_no")) in {"ctr-2608-001", "ctr-2608-002", "ctr-2608-003"}
            and note in {"模拟数据:首单", "模拟数据:加单", "模拟数据:正单"})


def shipped_without_contract(factory, row):
    # The approved Green Toys archive is the one source with verified shipped
    # markers and a known contract-column gap. Other customers retain review.
    return (factory == "huakang-a" and normalized(row.get("schedule_customer_name")) == "green toys"
            and row.get("schedule_section") == "SHIPPED" and bool(row.get("schedule_customer_code"))
            and not normalized(row.get("contract_no")) and bool(normalized(row.get("item_no"))))


def unresolved_cancellation_quantity(row):
    if row.get("schedule_section") != "CANCELLED":
        return False
    try:
        amount = Decimal(str(row.get("quantity")))
        return amount.is_finite() and amount != 0
    except InvalidOperation:
        return False


def positive(value):
    try:
        amount = Decimal(str(value))
        return amount if amount.is_finite() and amount > 0 else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def order_key(row):
    return row.get("schedule_customer_code"), normalized(row.get("contract_no")), normalized(row.get("item_no"))


def split_candidates(row, entries):
    from app.services.carton_order_split import target_po_matches

    return [(parent, plan, target) for parent, plan, target in entries if target_po_matches(row, target)]


def covers_packing(row, demand, target):
    rules = packing(row.get("carton_rule"))
    if not rules:
        return False
    allocated = defaultdict(Decimal)
    for line in target.get("lines", ()):
        kind = line.get("packaging_type")
        if kind in {"普通箱", "半翼箱"}:
            kind = "外箱"
        if kind in {"内箱", "外箱"} and line.get("unit") in {"箱", "个", "只", "件"}:
            allocated[kind] += positive(line.get("pending_quantity")) + sum(
                (positive(part["quantity"]) for part in line.get("stock", ())), Decimal(0))
    return all(allocated[kind] >= (demand / capacity).to_integral_value(rounding=ROUND_CEILING)
               for kind, capacity in zip(("内箱", "外箱"), rules) if capacity)


def confirmed_split(row, entries):
    if len(entries) != 1:
        return None
    parent, plan, target = entries[0]
    demand = positive(row.get("quantity"))
    if demand and parent["status"] in PLACED and plan["status"] == "ACTIVE" and (
            demand <= positive(target.get("product_quantity")) <= positive(parent.get("product_order_quantity"))
            and covers_packing(row, demand, target)):
        return parent
    return None


def has_split_note(row):
    return "拆单" in str(row.get("note") or "") or bool(row.get("split_source"))


def parent_mentions(row):
    if not has_split_note(row):
        return set()
    text = normalized(f"{row.get('split_source') or ''} {row.get('note') or ''}")
    return set(re.findall(r"(?<![a-z0-9-])rl-\d+-\d+(?![a-z0-9-])", text)) - {normalized(row.get("contract_no"))}


def mother_from_note(row, history, orders):
    if not has_split_note(row):
        return None
    customer, contract, item = order_key(row)
    if not all((customer, contract, item)):
        return None
    seen = {contract}
    mentions = parent_mentions(row) or history.get((customer, contract, item), ())
    while len(mentions) == 1:
        parent = next(iter(mentions))
        if parent in seen:
            return None
        seen.add(parent)
        key = (customer, parent, item)
        matches = [order for order in orders.get(key, ()) if order["status"] in PLACED]
        if matches:
            return matches[0] if len(matches) == 1 else None
        mentions = history.get(key, ())
    return None


def mother_stock(db, factory, parents):
    by_key = {(p["customer_code"], p["contract_no"], p["item_no"]): p["id"] for p in parents}
    if not by_key:
        return {}
    movement = CartonInventoryMovement
    original = aliased(movement)
    groups = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0), Decimal(0), Decimal(0)]))
    query = select(movement.customer_code, movement.contract_no, movement.item_no, movement.packaging_type,
                   movement.unit, movement.quantity, movement.source_type, movement.movement_type,
                   original.movement_type, original.source_type).outerjoin(
        original, (original.id == movement.reversal_of_movement_id) & (original.factory_id == movement.factory_id)
    ).where(movement.factory_id == factory,
            tuple_(movement.customer_code, movement.contract_no, movement.item_no).in_(by_key))
    for customer, contract, item, packaging, unit, qty, source, kind, original_kind, original_source in db.execute(query):
        values = groups[by_key[customer, contract, item]][packaging, unit]
        values[3] += qty
        if kind == "REVERSAL":
            kind, source = original_kind, original_source
        if source == "HISTORY_INVENTORY":
            values[2] += qty
        elif kind == "INBOUND":
            values[0] += qty
        elif kind == "OUTBOUND":
            values[1] -= qty
    return {identifier: [dict(packaging_type=pkg, unit=unit, inbound=str(inbound),
                              outbound=str(outbound), opening=str(opening), balance=str(balance))
                         for (pkg, unit), (inbound, outbound, opening, balance) in sorted(stock.items())]
            for identifier, stock in groups.items()}
