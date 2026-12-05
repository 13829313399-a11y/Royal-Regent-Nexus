"""Warehouse receipt-price corrections; original quantity and cash facts stay immutable."""
import hashlib
import json
from collections import defaultdict
from decimal import Decimal, localcontext
from types import SimpleNamespace
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import or_, select
from app.models.carton_procurement import CartonAuditEvent, CartonReceipt, CartonReceiptLine, CartonInventoryMovement, CartonSupplier, CartonClosing
from app.models.carton_price_review import CartonPriceReview
from app.services import carton_procurement as core, carton_supplier_settlement as settlement
from app.services.carton_inventory_valuation import value_movements, cost_key
from app.services.carton_ledger_time import ledger_rows, ledger_time

ENTITY = "carton_price_correction"
EVENT = "RECEIPT_PRICE_CORRECTION_ACTION"
COST_EVENT = "INVENTORY_PRICE_CORRECTED"
LEGACY_DIRECT = "LEGACY_DIRECT"
ZERO = Decimal(0)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def number(value):
    return format(Decimal(value), "f") if value is not None else None


def events(db, factory):
    from app.services.carton_supplier_manual_evidence import PRICE_EVIDENCE

    types = (EVENT, COST_EVENT, PRICE_EVIDENCE, "PRICE_REVIEW_CORRECTION_APPLIED", "INVENTORY_PRICE_CONFIRMED",
             "RECEIPT_CONFIRMED", "INVENTORY_MOVEMENT_CREATED", "INVENTORY_MOVEMENT_REVERSED", "ORDER_RETURNED",
             "INVENTORY_BULK_OUTBOUND_CREATED", "ORDER_SPLIT_STOCK_MOVED", "RECEIPT_REPLENISHMENT_LINKED",
             "SPECIAL_RECEIPT_REPLENISHMENT_LINKED")
    return list(db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.event_type.in_(types)).order_by(CartonAuditEvent.sequence)))


def state(records, identifier):
    result = dict(revision=0, proposal=None, history=[], versions=[])
    for event in records:
        if event.entity_type != ENTITY or event.entity_id != identifier or event.event_type != EVENT: continue
        detail = json.loads(event.detail_json); data = detail["data"]; name = detail["action"]
        result["revision"] = detail["revision"]
        result["history"].append(dict(id=event.id, action=name, created_at=event.created_at, actor_name=event.actor_name,
            reason=data["reason"], proposal_id=data.get("proposal_id"), data=data))
        if name == "PROPOSE":
            if result["proposal"] and result["proposal"]["status"] in {"PENDING_APPROVAL", "PENDING_SUPPLIER", "SUPPLIER_CONFIRMED", "DISPUTED"}: result["proposal"]["status"] = "SUPERSEDED"
            proposal = dict(data, id=data["proposal_id"], version=len(result["versions"])+1, status="PENDING_APPROVAL" if data.get("warehouse_approval") else "PENDING_SUPPLIER", created_at=event.created_at, created_by=data.get("warehouse_actor") or event.actor_name)
            result["proposal"] = proposal; result["versions"].append(proposal)
        elif name in {"SUPPLIER_CONFIRM", "SUPPLIER_DISPUTE"}:
            if data.get("agreed_source_fingerprint"):
                result["proposal"]["source_fingerprint"] = data["agreed_source_fingerprint"]
            result["proposal"].update(status="SUPPLIER_CONFIRMED" if name == "SUPPLIER_CONFIRM" else "DISPUTED",
                supplier_review=dict(decision=name, by=data.get("supplier_actor") or event.actor_name, at=event.created_at, reason=data["reason"]))
        elif name == "FINAL_CONFIRM":
            result["proposal"].update(status="APPLIED", applied_at=event.created_at, applied_by=event.actor_name)
            for key in ("previous_cost_price", "previous_payable_price"):
                if key in data:
                    result["proposal"][key] = data[key]
        elif name == "WITHDRAW": result["proposal"]["status"] = "WITHDRAWN"
    return result


def price_basis_labels(current):
    receipt_no = current["receipt"].delivery_note_no
    labels = {}
    for key, original in (("cost_basis", "原收料入库凭证"), ("payable_basis", "收料与送货核价凭证")):
        basis = current[key]
        if not basis:
            labels[key] = None
            continue
        if basis == "东康责任免费补单":
            labels[key] = basis
            continue
        event = next((row for row in reversed(current["records"]) if row.id == basis), None)
        detail = json.loads(event.detail_json) if event else {}
        correction = next((v for v in current["state"]["versions"] if v["id"] == detail.get("correction_id")), None)
        if correction:
            kind = f"第 {correction['version']} 版核价凭证"
            document = correction.get("document_no") or receipt_no
        else:
            kind = "库存核价凭证" if event and key == "cost_basis" else original
            document = detail.get("document_no") or receipt_no
        labels[key] = f"{kind} · {document}" if document else kind
    return labels


def effective_price(movement, records):
    price, version = Decimal(movement.unit_price), "RAW"
    for event in records:
        if event.entity_id == movement.id and event.event_type in {"INVENTORY_PRICE_CONFIRMED", COST_EVENT}:
            price, version = Decimal(str(json.loads(event.detail_json)["unit_price"])), event.id
    return price, version, bool(price != 0 or version != "RAW")


def authorize(db, user, factory, *, external=False, role="read"):
    from app.services import carton_special_requests as special, carton_supplier_portal as portal
    core.require_carton_factory(factory)
    if external:
        supplier = portal.supplier_access(db, user, factory)
        if role != "read" and not portal.supplier_permission(user, "carton_supplier:approve", factory): raise HTTPException(403, "没有本厂供应商价格确认权限")
        return supplier.id
    permissions = ("read",) if role == "read" else ("read", "receipt_write", "inventory_write") if role == "propose" else ("read", "inventory_write", "closing_manage", "order_adjust")
    if not all(special.allowed(user, factory, permission) for permission in permissions): raise HTTPException(403, "没有本厂对应的入库单价更正权限")
    return None


def can_role(db, user, factory, role):
    try: authorize(db, user, factory, role=role); return True
    except HTTPException as exc:
        if exc.status_code != 403: raise
        return False


def legacy_direct_binding(db, receipt, line, movement, order, order_line):
    """Prove the four original records without inventing a supplier shipment."""
    from app.models.carton_special_requests import SpecialShipment
    from app.models.carton_supplier_portal import SupplierShipment
    from app.services.carton_replenishment_receipts import legacy_review_lines

    if (not order or order.order_kind != "REGULAR" or order.deleted_at
            or line.source_type != "FORMAL_ORDER" or receipt.import_batch_id
            or not receipt.delivery_note_no.strip() or movement.document_no != receipt.delivery_note_no
            or movement.order_line_id != order_line.id or line.customer_code != order.customer_code
            or line.contract_no != order.contract_no):
        return None
    if any(getattr(movement, key) != getattr(line, key) for key in (
        "customer_code", "contract_no", "item_no", "packaging_type", "paper_quality", "specification"
    )):
        return None
    if db.scalar(select(CartonInventoryMovement.id).where(CartonInventoryMovement.factory_id == receipt.factory_id,
            CartonInventoryMovement.source_type == "RECEIPT", CartonInventoryMovement.source_line_id == line.id,
            CartonInventoryMovement.id != movement.id).limit(1)):
        return None
    # An old warehouse-only receipt is different from one with an ambiguous or
    # mismatched real shipment. The latter must go through source verification.
    if db.scalar(select(SupplierShipment.id).where(SupplierShipment.factory_id == receipt.factory_id,
            or_(SupplierShipment.receipt_id == receipt.id, (SupplierShipment.supplier_id == receipt.supplier_id)
                & (SupplierShipment.delivery_note_no == receipt.delivery_note_no))).limit(1)):
        return None
    if db.scalar(select(SpecialShipment.id).where(SpecialShipment.factory_id == receipt.factory_id,
            SpecialShipment.supplier_id == receipt.supplier_id,
            SpecialShipment.delivery_note_no == receipt.delivery_note_no).limit(1)):
        return None
    if legacy_review_lines(db, receipt.factory_id, [order_line.id]):
        return None
    return (LEGACY_DIRECT, receipt.id, order_line.id)


def workspace_sources(db, factory, entries, records):
    from app.models.carton_special_requests import SpecialReceiptLink
    from app.services.carton_replenishment_receipts import receipt_links
    from app.services.carton_supplier_read_inputs import batches

    movements, journals = defaultdict(list), defaultdict(list)
    reviews, special_links, reversed_ids = {}, {}, set()
    for line_ids in batches([line.id for line, _ in entries]):
        for row in db.scalars(select(CartonInventoryMovement).where(
                CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.source_type == "RECEIPT",
                CartonInventoryMovement.source_line_id.in_(line_ids))):
            movements[row.source_id, row.source_line_id].append(row)
        reviews.update((row.receipt_line_id, row) for row in db.scalars(select(CartonPriceReview).where(
            CartonPriceReview.factory_id == factory, CartonPriceReview.receipt_line_id.in_(line_ids))))
        special_links.update((row.receipt_line_id, row) for row in db.scalars(select(SpecialReceiptLink).where(
            SpecialReceiptLink.factory_id == factory, SpecialReceiptLink.receipt_line_id.in_(line_ids))))
    for ids in batches([row.id for group in movements.values() for row in group]):
        reversed_ids.update(db.scalars(select(CartonInventoryMovement.reversal_of_movement_id).where(
            CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.reversal_of_movement_id.in_(ids))))
    for event in records:
        journals[event.entity_id].append(event)
    return dict(entries={line.id: (line, receipt) for line, receipt in entries}, movements=movements,
                reviews=reviews, special_links=special_links, reversed=reversed_ids, journals=journals,
                replacements=receipt_links(db, factory), vendor_groups={}, related={})


def load_page_references(db, inputs, identifiers):
    from app.models.carton_procurement import CartonOrder, CartonOrderLine
    from app.models.carton_special_requests import SpecialRequest, SpecialShipment, SpecialShipmentLine
    from app.models.carton_supplier_portal import SupplierShipment, SupplierShipmentLine, SupplierShipmentUnmatchedLine
    from app.services.carton_supplier_read_inputs import batches

    def fetch(model, ids):
        references = inputs["related"].setdefault(model, {})
        missing = {identifier for identifier in ids if identifier} - references.keys()
        for group in batches(sorted(missing)):
            references.update(dict.fromkeys(group))
            references.update((row.id, row) for row in db.scalars(select(model).where(model.id.in_(group))))
        return references

    entries = [inputs["entries"][identifier] for identifier in identifiers]
    review_rows = [inputs["reviews"][identifier] for identifier in identifiers if identifier in inputs["reviews"]]
    regular = [row for row in review_rows if row.source_kind != "SPECIAL"]
    special = [row for row in review_rows if row.source_kind == "SPECIAL"]
    fetch(CartonSupplier, (receipt.supplier_id for _, receipt in entries))
    orders = fetch(CartonOrderLine, (line.order_line_id for line, _ in entries))
    fetch(CartonOrder, (order.order_id for order in orders.values() if order is not None))
    fetch(SupplierShipment, (row.shipment_id for row in regular))
    regular_ids = {row.shipment_line_id for row in regular}
    fetch(SupplierShipmentLine, regular_ids)
    fetch(SupplierShipmentUnmatchedLine, regular_ids)
    special_ids = {row.shipment_line_id for row in special} | {
        inputs["special_links"][identifier].shipment_line_id for identifier in identifiers
        if identifier in inputs["special_links"]}
    special_lines = fetch(SpecialShipmentLine, special_ids)
    shipments = fetch(SpecialShipment, {row.shipment_id for row in special} |
                      {line.shipment_id for line in special_lines.values() if line is not None})
    fetch(SpecialRequest, (shipment.request_id for shipment in shipments.values() if shipment is not None))


def vendor_projection(db, factory, receipt, line, groups):
    from app.services.carton_settlement_collaboration import build

    period = (receipt.acceptance_date or settlement._posting_date(receipt.confirmed_at))[:7]
    currency = core.normalize_currency(line.currency)
    key = receipt.supplier_id, period, currency
    if key not in groups:
        rows, fingerprint, _, _ = settlement.sources(db, factory, receipt.supplier_id, period, currency)
        groups[key] = {row["source_key"]: row.get("supplier_delivery") for row in
                       build(db, factory, receipt.supplier_id, period, currency, rows, fingerprint)["sources"]}
    return groups[key].get("RECEIPT:" + line.id)


def unreviewed_payable(line, movement, journal, vendor):
    correction = next((event for event in reversed(journal) if event.event_type == COST_EVENT
                       and event.entity_id == movement.id), None)
    if correction:
        return Decimal(str(json.loads(correction.detail_json)["unit_price"]))
    if vendor and vendor.get("shipment_id") and vendor.get("line_id"):
        original = vendor.get("original_unit_price")
        if original is not None and Decimal(str(original)) == line.unit_price and line.unit_price > 0:
            return Decimal(str(original))
    return None


def source(db, factory, identifier, records=None, *, inputs=None):
    def lookup(model, identifier):
        if inputs is None:
            return db.get(model, identifier)
        references = inputs["related"].setdefault(model, {})
        if identifier not in references:
            references[identifier] = db.get(model, identifier) if identifier else None
        return references[identifier]

    records = events(db, factory) if records is None else records
    if inputs is None:
        line = lookup(CartonReceiptLine, identifier)
        receipt = lookup(CartonReceipt, line.receipt_id) if line and line.factory_id == factory else None
    else:
        line, receipt = inputs["entries"][identifier]
    if not receipt or receipt.factory_id != factory: raise HTTPException(404, "本厂收料纸品不存在")
    movements = inputs["movements"][receipt.id, line.id] if inputs is not None else list(db.scalars(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == factory,
        CartonInventoryMovement.source_type == "RECEIPT", CartonInventoryMovement.source_id == receipt.id, CartonInventoryMovement.source_line_id == line.id)))
    movement = movements[0] if len(movements) == 1 else None
    supplier = lookup(CartonSupplier, receipt.supplier_id)
    review = inputs["reviews"].get(identifier) if inputs is not None else db.scalar(select(CartonPriceReview).where(
        CartonPriceReview.factory_id == factory, CartonPriceReview.receipt_line_id == identifier))
    movement_events = inputs["journals"][movement.id] if inputs is not None and movement else records
    line_events = inputs["journals"][identifier] if inputs is not None else records
    price, price_version, known = effective_price(movement, movement_events) if movement else (None, "", False)
    payable = review.proposed_unit_price if review and review.status == "CONFIRMED" else None
    payable_event = None
    if review:
        review_events = inputs["journals"][review.id] if inputs is not None else records
        for entry in reversed(review_events):
            if entry.event_type == "PRICE_REVIEW_CORRECTION_APPLIED" and entry.entity_id == review.id:
                version = json.loads(entry.detail_json)
                if version.get("receipt_line_id") == identifier:
                    payable_event = entry.id
                    payable = Decimal(version["proposed_unit_price"])
                    break
    from app.services.carton_replenishment_receipts import receipt_links
    replacement = (inputs["replacements"] if inputs is not None else receipt_links(db, factory)).get(identifier, {})
    if replacement.get("responsibility") == "SUPPLIER":
        payable = ZERO  # Contractual free replacement never exposes carrying cost as payable.
    frozen = ""
    binding = None
    from app.services.carton_supplier_manual_evidence import price_evidence
    evidence = price_evidence(line_events, identifier)
    original_supplier_price = number(review.original_unit_price) if review else None
    from app.services.carton_source_links import classified_gift
    gift = classified_gift(db, line, review.shipment_id if review else None, review.shipment_line_id if review else None)
    if review:
        from app.models.carton_supplier_portal import SupplierShipmentLine, SupplierShipmentUnmatchedLine, SupplierShipment
        from app.models.carton_special_requests import SpecialShipmentLine, SpecialShipment, SpecialRequest
        models = (SpecialShipmentLine,) if review.source_kind == "SPECIAL" else (SupplierShipmentLine, SupplierShipmentUnmatchedLine)
        originals = [row for model in models if (row := lookup(model, review.shipment_line_id)) is not None
                     and row.factory_id == factory and row.shipment_id == review.shipment_id
                     and (not isinstance(row, SupplierShipmentLine) or row.order_line_id == line.order_line_id)]
        shipment = lookup(SpecialShipment if review.source_kind == "SPECIAL" else SupplierShipment, review.shipment_id)
        if (len(originals) == 1 and shipment and shipment.factory_id == factory and
                review.supplier_id == shipment.supplier_id == receipt.supplier_id):
            frozen = originals[0].snapshot_json
            binding = (review.source_kind, shipment.id, originals[0].id)
            if review.source_kind == "SPECIAL":
                request = lookup(SpecialRequest, shipment.request_id)
                gift = gift or bool(request and request.kind == "SUPPLIER_GIFT")
    elif movement and receipt.status == "POSTED" and (receipt.acceptance_date or receipt.confirmed_at):
        vendor = vendor_projection(db, factory, receipt, line, inputs["vendor_groups"] if inputs is not None else {})
        if vendor:
            gift = gift or classified_gift(db, line, vendor.get("shipment_id"), vendor.get("line_id"))
            frozen = encoded({key:vendor.get(key) for key in ("shipment_id","line_id","document_no","delivery_date","original_unit_price","original_quantity")})
            original_supplier_price = vendor.get("original_unit_price")
            if vendor.get("shipment_id") and vendor.get("line_id"):
                binding = ("REGULAR", vendor["shipment_id"], vendor["line_id"])
        payable = unreviewed_payable(line, movement, movement_events, vendor)
    invalid = []
    from app.models.carton_special_requests import SpecialReceiptLink,SpecialShipmentLine,SpecialShipment,SpecialRequest
    special_link = inputs["special_links"].get(identifier) if inputs is not None else db.scalar(select(SpecialReceiptLink).where(
        SpecialReceiptLink.factory_id==factory, SpecialReceiptLink.receipt_line_id==identifier))
    if special_link:
        special_line=lookup(SpecialShipmentLine,special_link.shipment_line_id)
        special_shipment=lookup(SpecialShipment,special_line.shipment_id) if special_line and special_line.factory_id==factory else None
        special_request=lookup(SpecialRequest,special_shipment.request_id) if special_shipment and special_shipment.factory_id==factory else None
        if not special_request or special_request.factory_id!=factory or special_request.supplier_id!=receipt.supplier_id:
            invalid.append("旧特殊收料原需求或供应商来源无法明确，请先核实原单")
        else:
            gift=gift or special_request.kind=="SUPPLIER_GIFT"
            if not review:
                binding = ("SPECIAL", special_shipment.id, special_line.id)
                frozen = special_line.snapshot_json
            if replacement.get("responsibility") == "SUPPLIER":
                original = json.loads(special_line.snapshot_json)
                original_supplier_price = None if original.get("source_origin") == "WAREHOUSE_MANUAL" else number(original.get("unit_price"))
    elif review and review.source_kind=="SPECIAL": invalid.append("特殊收料缺少精确原收料关联，请先核实原单")
    if receipt.status != "POSTED" or line.effective_quantity <= 0 or not movement or movement.movement_type != "INBOUND": invalid.append("须关联唯一有效已入库收料及其原入库流水")
    elif (movement.quantity != line.effective_quantity or movement.unit != line.unit or core.normalize_currency(movement.currency) != core.normalize_currency(line.currency)
            or movement.unit_price != line.unit_price): invalid.append("原收料数量、单位、币种或入库价证据不一致，请先核实来源")
    movement_reversed = movement is not None and (movement.id in inputs["reversed"] if inputs is not None else db.scalar(select(CartonInventoryMovement.id).where(
        CartonInventoryMovement.factory_id == factory,
        CartonInventoryMovement.reversal_of_movement_id == movement.id).limit(1)) is not None)
    if movement_reversed:
        invalid.append("原入库已冲销，不可更正价格")
    if not supplier or supplier.status != "ACTIVE" or supplier.factory_id != factory or supplier.supplier_code != "HEYUAN-DONGKANG": invalid.append("原收料未明确可协同的本厂东康供应商")
    if not receipt.acceptance_date: invalid.append("原收料实际验收日期待核实，请先沿实际验收日期补证入口核实，再更正价格；不能按记账月份猜测供应商归月")
    order_line = order = None
    if line.order_line_id:
        from app.models.carton_procurement import CartonOrderLine, CartonOrder
        order_line = lookup(CartonOrderLine, line.order_line_id)
        order = lookup(CartonOrder, order_line.order_id) if order_line and order_line.factory_id == factory else None
        if not order or order.factory_id != factory or order.supplier_id != receipt.supplier_id: invalid.append("原收料与关联订单供应商不一致，请先核实来源归属")
    if not binding and not invalid and not (review or evidence or special_link or replacement or gift):
        binding = legacy_direct_binding(db, receipt, line, movement, order, order_line)
    if not binding:
        invalid.append("收料行缺少唯一有效的原送货行及供应商凭据，请核实来源")
    if frozen:
        snapshot = json.loads(frozen)
        if ((snapshot.get("unit") and snapshot["unit"] != line.unit)
                or (snapshot.get("currency") and core.normalize_currency(snapshot["currency"]) != core.normalize_currency(line.currency))):
            invalid.append("原送货行与实际收料的币种或单位不一致，请核实凭证")
    supplier_replacement = replacement.get("responsibility") == "SUPPLIER"
    if supplier_replacement:
        payable = ZERO
    pending_gift = gift and review and review.status in {"PENDING", "PROPOSED"} and payable is None and (not known or price == ZERO)
    if pending_gift and review.proposed_unit_price not in (None, ZERO):
        invalid.append("免费原单与已有收费提议冲突，请先核实仓库依据")
    if supplier_replacement or (gift and not pending_gift): invalid.append("免费赠送或供应商责任换补不能通过价格更正变成收费采购")
    facts = [receipt.id, receipt.revision, receipt.status, receipt.supplier_id, receipt.acceptance_date,
        [getattr(line, key) for key in ("id", "order_line_id", "effective_quantity", "unit", "unit_price", "currency")],
        [movement.id, movement.quantity, movement.unit_price, movement.currency] if movement else None, number(price), price_version,
        [review.id, review.revision, review.status, number(review.proposed_unit_price)] if review else None, frozen, replacement]
    legacy_direct = bool(binding and binding[0] == LEGACY_DIRECT)
    if legacy_direct:
        facts.append([LEGACY_DIRECT, order.id, order_line.id, supplier.id, movement.id])
    fp = digest(facts + ([evidence] if evidence else []) + ([payable_event] if payable_event else []))
    return dict(line=line, receipt=receipt, movement=movement, movement_reversed=movement_reversed,
        supplier=supplier, review=review, cost=price if known else None, payable=payable,
        binding=binding, legacy_direct=legacy_direct, evidence=evidence, fixed_free=gift or replacement.get("responsibility") == "SUPPLIER",
        payable_basis=("东康责任免费补单" if supplier_replacement else payable_event or (review.id if review else "原送货行")) if payable is not None else None, cost_basis=price_version if known else None,
        known=known, source_fingerprint=fp, records=records, state=state(line_events, identifier), invalid=invalid,
        original_supplier_price=original_supplier_price)


def _block(code, message, kind="SOURCE", identifier=None, period=None):
    return dict(code=code, message=message, kind=kind, id=identifier, period=period)


def _price(value, free, current):
    if value is None: raise HTTPException(422, "请填写明确的新单价")
    if current["fixed_free"] and value != 0: raise HTTPException(409, "免费原单不能按收费采购核定")
    if value == 0 and not free: raise HTTPException(422, "新价为零须明确免费凭证")
    if free and value != 0: raise HTTPException(422, "免费确认仅适用于零单价")
    if current["cost"] == value and current["payable"] == value: raise HTTPException(409, "新价与当前成本价及应付价相同，无须生成更正")
    from app.schemas.carton_supplier_settlement import StatementLine
    from pydantic import ValidationError
    from decimal import DecimalException
    try:
        with localcontext() as context:
            context.prec=48
            StatementLine(id="correction-preview",quantity=current["line"].effective_quantity,unit_price=value,amount=settlement.money(current["line"].effective_quantity*value))
    except (ValidationError,DecimalException) as exc: raise HTTPException(422,"更正金额超过月结允许位数或精度") from exc
    return Decimal(value)


def impact(db, current, price, *, new_proposal=False):
    records, movement, line, receipt = current["records"], current["movement"], current["line"], current["receipt"]
    rows = ledger_rows(db, receipt.factory_id)
    before = value_movements(rows, records)
    synthetic = SimpleNamespace(id="PREVIEW-CORRECTION", entity_id=movement.id, event_type=COST_EVENT,
        sequence=max((event.sequence for event in records), default=0)+1, detail_json=encoded(dict(unit_price=number(price))))
    after = value_movements(rows, records+[synthetic])
    # Probe one distinct positive price to trace dependencies even for unknown -> free.
    probe = SimpleNamespace(**{**vars(synthetic), "detail_json": encoded(dict(unit_price=number(price + 1)))})
    sensitivity = value_movements(rows, records + [probe])
    changed = [row for row in rows if row.id == movement.id or sensitivity.amounts[row.id] != after.amounts[row.id]]
    # Stocktakes and positive adjustments in the affected pool require review as well.
    touched = {cost_key(row) for row in changed}
    changed_ids = {row.id for row in changed}
    changed.extend(row for row in rows if row.id not in changed_ids and cost_key(row) in touched
                   and row.movement_type == "ADJUSTMENT" and ledger_time(row.occurred_at) >= ledger_time(movement.occurred_at))
    keys = {cost_key(row) for row in changed} | {cost_key(movement)}
    blockers = [_block("INVALID_SOURCE", message) for message in current["invalid"]]
    proposal = current["state"]["proposal"]
    if not new_proposal and proposal and proposal["source_fingerprint"] != current["source_fingerprint"] and proposal["status"] not in {"APPLIED", "WITHDRAWN"}: blockers.append(_block("STALE_SOURCE", "原收料或价格依据已变化，请核对最新凭证后重新提交"))
    for row, message in after.errors:
        if cost_key(row) in keys: blockers.append(_block("AMBIGUOUS_REPLENISHMENT" if "补货" in message else "VALUATION_ERROR", message, "VALUATION", row.id))
    unknown = {row.id for row in after.missing if cost_key(row) in keys}
    unknown.update(row.id for row in changed if row.id in after.unpriced_movements)
    for identifier in sorted(unknown):
        blockers.append(_block("UNRESOLVED_PRICE", f"关联流水 {identifier} 仍有无法解释的原价", "VALUATION", identifier))
    movements = [dict(movement_id=row.id, **{key: getattr(row, key) for key in ("document_no", "movement_type", "issue_kind", "source_type", "occurred_at", "unit", "currency", "customer_name", "contract_no", "item_no")},
        quantity=number(row.quantity), old_cost_amount=None if row.id in before.unpriced_movements else number(before.amounts[row.id]),
        new_cost_amount=number(after.amounts[row.id]), cost_difference=None if row.id in before.unpriced_movements else number(after.amounts[row.id]-before.amounts[row.id])) for row in changed]
    pools = []
    for key in sorted(keys):
        a, b = before.balances.get(key), after.balances.get(key)
        if a is None or b is None: continue
        pools.append(dict(id=digest(key), customer_code=key[1], currency=key[-1], unit=key[-2], quantity=number(a.quantity), old_amount=None if key in before.unpriced_pools else number(a.amount), new_amount=number(b.amount), difference=None if key in before.unpriced_pools else number(b.amount-a.amount)))
    closings, closing_versions = [], []
    for closing in db.scalars(select(CartonClosing).where(CartonClosing.factory_id == receipt.factory_id)):
        earliest = min((ledger_time(row.occurred_at).strftime("%Y-%m") for row in changed if row.customer_code == closing.customer_code and core.normalize_currency(row.currency) == closing.currency), default=None)
        if not earliest or closing.period < earliest: continue
        _, end = core._period_bounds(closing.period)
        period_rows = [row for row in rows if ledger_time(row.occurred_at) < ledger_time(end)]
        a, b = value_movements(period_rows, records), value_movements(period_rows, records+[synthetic])
        old = sum((a.amounts[row.id] for row in period_rows if row.customer_code == closing.customer_code and core.normalize_currency(row.currency) == closing.currency), ZERO)
        new = sum((b.amounts[row.id] for row in period_rows if row.customer_code == closing.customer_code and core.normalize_currency(row.currency) == closing.currency), ZERO)
        scoped_keys = {key for key in keys if key[1] == closing.customer_code and key[-1] == closing.currency}
        period_touched = any(row.customer_code == closing.customer_code and core.normalize_currency(row.currency) == closing.currency
                             and ledger_time(row.occurred_at).strftime("%Y-%m") == closing.period for row in changed)
        if not period_touched:
            test_price = value_movements(period_rows, records+[probe])
            if not any(test_price.balances[key].amount != b.balances[key].amount for key in scoped_keys if key in b.balances):
                continue
        closings.append(dict(id=closing.id, period=closing.period, customer_code=closing.customer_code, currency=closing.currency, status=closing.status,
            revision=closing.revision, old_ending_amount=None if a.unpriced_pools & scoped_keys else number(old), new_ending_amount=number(new), amount_difference=None if a.unpriced_pools & scoped_keys else number(new-old)))
        closing_versions.append([closing.id, closing.revision, closing.status])
        if closing.status == "LOCKED":
            from app.services.carton_procurement_export import FACTORY_NAMES
            factory_name = FACTORY_NAMES.get(receipt.factory_id, "本厂")
            customer = closing.customer_name.strip() or closing.customer_code.strip() or "未填写客户"
            message = f"{factory_name} · {customer} 的 {closing.period} 库存成本月结已锁账，请主管从最近的锁账月份开始依次解锁，再核对单价。"
            blockers.append(_block("LOCKED_CLOSING", message, "INVENTORY_CLOSING", closing.id, closing.period))
    period = (receipt.acceptance_date or "")[:7]
    periods = {period} if period else set()
    from app.services import carton_return_dates
    return_days = carton_return_dates.dates(db, receipt.factory_id)
    return_evidence = []
    # A first payable confirmation at the existing carrying price leaves cost intact.
    first_payable_at_cost = current["payable"] is None and current["cost"] == price
    from app.services import carton_return_collaboration as returns
    for row in changed:
        if carton_return_dates.is_return(row):
            facts = returns.ledger(returns.events(db, receipt.factory_id, row.id))
            return_evidence.append([row.id, facts])
            for credit in facts["credits"]:
                if credit["status"] == "CONFIRMED" and credit.get("credit_date"):
                    credit_period = credit["credit_date"][:7]
                    periods.add(credit_period)
                    if credit_period != period:
                        blockers.append(_block("CROSS_MONTH_CREDIT", f"退货 {row.document_no} 有跨月已确认贷项，请人工核对凭证", "RETURN", row.id, credit_period))
            day = return_days.get(row.id)
            if not day:
                blockers.append(_block("RETURN_DATE", f"退货 {row.document_no} 缺实际退货日期，请补证重核", "RETURN", row.id))
            else:
                periods.add(day[:7])
                unchanged_return_cost = (
                    first_payable_at_cost and row.id not in before.unpriced_movements
                    and row.id not in after.unpriced_movements and before.amounts[row.id] == after.amounts[row.id]
                )
                if day[:7] != period and not unchanged_return_cost:
                    blockers.append(_block("CROSS_MONTH_RETURN", f"退货 {row.document_no} 跨月，请财务人工核对贷项与退款凭证", "RETURN", row.id, day[:7]))
    bills, allocations = settlement.period_evidence(db, receipt.factory_id, receipt.supplier_id, periods, line.currency)
    from app.services import carton_monthly_settlement as monthly
    snapshot_versions = []
    for month in sorted(periods):
        key = monthly.entity_id(receipt.supplier_id, month, core.normalize_currency(line.currency))
        signed = monthly.latest_confirmation_basis(db, receipt.factory_id, key)
        if signed:
            snapshot_versions.append((month, signed["version"], signed["fingerprint"]))
    for bill in bills:
        if bill.status == "CONFIRMED":
            blockers.append(_block("CONFIRMED_SUPPLIER_MONTH",
                f"{receipt.factory_id} {bill.currency} {bill.period} 供应商月结 {bill.id} 已确认，请先解除分配并说明原因重开",
                "SUPPLIER_SETTLEMENT", bill.id, bill.period))
    for allocation in allocations: blockers.append(_block("ACTIVE_ALLOCATION", f"{allocation.get('source_document_no') or '付款/贷项'} → {allocation.get('target_document_no') or period} 第{allocation.get('target_version', '')}版已有核销，请明确解除；付款本身保留", "ALLOCATION", allocation["id"], period))
    with localcontext() as ctx:
        ctx.prec = 48
        incoming = sum((after.amounts[row.id]-before.amounts[row.id] for row in changed if row.movement_type == "INBOUND"), ZERO)
        outgoing = -sum((after.amounts[row.id]-before.amounts[row.id] for row in changed if row.movement_type == "OUTBOUND"), ZERO)
        other = sum((after.amounts[row.id]-before.amounts[row.id] for row in changed if row.movement_type not in {"INBOUND", "OUTBOUND"}), ZERO)
        ending = sum((after.balances[key].amount-before.balances[key].amount for key in keys), ZERO)
        summary = dict(currency=core.normalize_currency(line.currency), source_cost_difference=number(after.amounts[movement.id]-before.amounts[movement.id]),
            inbound_cost_difference=number(incoming), outbound_cost_difference=number(outgoing), other_cost_difference=number(other), ending_cost_difference=number(ending), bridge_difference=number(incoming-outgoing+other-ending),
            payable_difference=number(settlement.money(line.effective_quantity*price)-settlement.money(line.effective_quantity*current["payable"])) if current["payable"] is not None else None)
    if any(row.id in before.unpriced_movements for row in changed):
        for key in ("source_cost_difference", "inbound_cost_difference", "outbound_cost_difference", "other_cost_difference", "bridge_difference"):
            summary[key] = None
        if before.unpriced_pools & keys:
            summary["ending_cost_difference"] = None
    fingerprint = digest([current["source_fingerprint"], number(price), [[row.id, row.quantity, row.unit_price, row.occurred_at, number(before.amounts[row.id])] for row in rows],
        [[event.id, event.sequence, event.detail_json] for event in records if event.event_type in {COST_EVENT, "INVENTORY_PRICE_CONFIRMED", "RECEIPT_REPLENISHMENT_LINKED", "SPECIAL_RECEIPT_REPLENISHMENT_LINKED", "ORDER_SPLIT_STOCK_MOVED"}],
        closing_versions, [[bill.id,bill.revision,bill.status] for bill in bills], allocations, return_days, return_evidence, snapshot_versions])
    return dict(impact_fingerprint=fingerprint, return_documents=[dict(movement_id=identifier,
        signed_receipts=len(facts["receipts"]), confirmed_credits=sum(c["status"] == "CONFIRMED" for c in facts["credits"]),
        confirmed_refunds=sum(r["status"] == "CONFIRMED" for r in facts["refunds"]),
        cross_period_refund=any(r["status"] == "CONFIRMED" and (r.get("refund_date") or "")[:7] != period for r in facts["refunds"])) for identifier,facts in return_evidence], monthly_confirmations=[dict(period=m, version=v) for m, v, _ in snapshot_versions],
        requires_supervisor=True, can_apply=not blockers, blockers=blockers, summary=summary, movements=movements, pools=pools, closings=closings)


def pending_warehouse_proposal(current):
    review = current["review"]
    if not review or review.status != "PROPOSED" or review.proposed_unit_price is None:
        return False
    evidence = current["evidence"]
    return not evidence or review.proposed_unit_price == Decimal(evidence["supplier_unit_price"])


def detail(db, user, factory, identifier, *, external=False, loaded=None, include_impact_blockers=True, workspace_access=None):
    supplier = authorize(db, user, factory, external=external) if workspace_access is None else workspace_access[0]
    if loaded is None:
        core._lock_receipt_factory(db, factory)
    if loaded is None and not external and identifier.startswith("CPR-"):
        legacy = db.get(CartonPriceReview, identifier)
        if not legacy or legacy.factory_id != factory:
            raise HTTPException(404, "未找到本厂历史核价依据")
        identifier = legacy.receipt_line_id
    current = loaded or source(db, factory, identifier)
    line, receipt, movement = current["line"], current["receipt"], current["movement"]
    if supplier and receipt.supplier_id != supplier: raise HTTPException(404, "本供应商收料更正不存在")
    record, proposal = current["state"], current["state"]["proposal"]
    legacy_pending = pending_warehouse_proposal(current)
    if external and not proposal and not legacy_pending and not current["evidence"]: raise HTTPException(404, "尚未发布此批次价格更正")
    status = proposal["status"] if proposal else "PENDING_SUPPLIER" if legacy_pending else "PENDING_WAREHOUSE" if current["evidence"] else "NONE"
    stale = bool(proposal and proposal["status"] not in {"APPLIED", "WITHDRAWN"} and (current["invalid"] or proposal["source_fingerprint"] != current["source_fingerprint"]))
    if stale: status = "STALE"
    allowed = []
    can_manage_proposal, can_approve = (not external and can_role(db, user, factory, "propose"),
        not external and can_role(db, user, factory, "final")) if workspace_access is None else workspace_access[1:]
    if not external and workspace_access is None:
        from app.services.carton_special_requests import ensure_customer_operation
        ensure_customer_operation(db, user, factory, line.customer_code)
    can_propose = (can_approve or (can_manage_proposal and not current["legacy_direct"])) and not current["invalid"]
    if can_propose: allowed.append("PROPOSE")
    if external and legacy_pending and not proposal and not current["invalid"]:
        from app.services.carton_supplier_portal import supplier_permission
        if supplier_permission(user, "carton_supplier:approve", factory):
            allowed.extend(["SUPPLIER_CONFIRM", "SUPPLIER_DISPUTE"])
    if proposal and status not in {"APPLIED", "WITHDRAWN"}:
        if external and not stale and status == "PENDING_SUPPLIER":
            from app.services.carton_supplier_portal import supplier_permission
            if supplier_permission(user, "carton_supplier:approve", factory): allowed.extend(["SUPPLIER_CONFIRM", "SUPPLIER_DISPUTE"])
        elif can_manage_proposal: allowed.append("WITHDRAW")
    if can_approve and not stale and not current["invalid"] and ((proposal and status not in {"APPLIED", "WITHDRAWN"}) or (not proposal and legacy_pending)):
        allowed.append("FINAL_CONFIRM")
    result = dict(receipt_line_id=line.id, receipt_id=receipt.id, movement_id=movement.id if movement else None, factory_id=factory, supplier_id=receipt.supplier_id,
        currency=core.normalize_currency(line.currency), quantity=number(line.effective_quantity), unit=line.unit, document_no=receipt.delivery_note_no,
        acceptance_date=receipt.acceptance_date, **{key:getattr(line,key) for key in ("customer_name","contract_no","item_no","packaging_type","paper_quality","specification")},
        revision=record["revision"], source_fingerprint=current["source_fingerprint"], status=status, can_propose=can_propose, allowed_actions=allowed,
        current_unit_price=number(current["payable"]), original_supplier_unit_price=current["original_supplier_price"], proposed_unit_price=proposal["proposed_unit_price"] if proposal else number(current["review"].proposed_unit_price) if legacy_pending else None,
        supplemental_supplier_unit_price=current["evidence"]["supplier_unit_price"] if current["evidence"] else None,
        proposal=proposal, history=record["history"], versions=record["versions"], blockers=[_block("INVALID_SOURCE",message) for message in current["invalid"]])
    if not external:
        result.update(raw_unit_price=number(line.unit_price), current_cost_unit_price=number(current["cost"]))
        result["supplier_evidence"] = current["evidence"]
        basis_labels = price_basis_labels(current)
        result.update(cost_basis=current["cost_basis"], payable_basis=current["payable_basis"],
                      cost_basis_label=basis_labels["cost_basis"],
                      payable_basis_label=basis_labels["payable_basis"], fixed_free=current["fixed_free"])
        candidate = (proposal or {}).get("proposed_unit_price")
        if candidate is None: candidate = current["payable"] if current["payable"] is not None else current["cost"]
        if status == "APPLIED":
            last = next((e for e in reversed(record["history"]) if e["action"] == "FINAL_CONFIRM"), None)
            result["approval_path"] = last["data"].get("approval_path", "BILATERAL" if last["reason"] == "双方已确认同一版本，首次价格同步生效" else "CORRECTION") if last else "CORRECTION"
        elif include_impact_blockers and movement:
            affected = impact(db, current, Decimal(candidate or 0))
            result["blockers"] = affected["blockers"]
            if affected["blockers"]:
                result["approval_path"] = "BLOCKED"
            else:
                result["approval_path"] = "SUPERVISOR"
        elif current["invalid"]:
            result["approval_path"] = "BLOCKED"
    else:
        result.pop("movement_id", None)
        result["blockers"] = []
        commercial_fields = {"id", "version", "status", "proposed_unit_price", "free_confirmed", "document_no",
                             "document_date", "reason", "source_fingerprint", "created_at", "created_by", "supplier_review", "applied_at"}
        def public_proposal(value):
            public = {key: item for key, item in value.items() if key in commercial_fields}
            if value.get("supervisor_direct"):
                public.update(reason="仓库已核定本批单价", created_by="仓库", document_no="", document_date="")
            return public
        result["proposal"] = public_proposal(proposal) if proposal else None
        result["versions"] = [public_proposal(version) for version in record["versions"]]
        result["history"] = []
        for event in record["history"]:
            visible = {key:value for key,value in event.items() if key != "data"}
            visible["data"] = {key:value for key,value in event["data"].items() if key in {"reason","proposed_unit_price","free_confirmed","document_no","document_date","proposal_id"}}
            if event["data"].get("supervisor_direct"):
                visible.update(actor_name="仓库", reason="仓库已核定本批单价", data={"proposal_id": event["proposal_id"]})
            if event["action"] == "FINAL_CONFIRM": visible.update(actor_name="", reason="价格更正已生效", data={"proposal_id":event["proposal_id"]})
            result["history"].append(visible)
    return result


def workspace(db, user, factory, *, external=False, status="PENDING", keyword="", limit=50, offset=0):
    from app.services.carton_special_requests import ensure_customer_operation
    from app.services.carton_supplier_manual_evidence import price_evidence

    supplier = authorize(db, user, factory, external=external)
    # The list is read-only. Each write locks the factory and rechecks the source revision.
    if status not in {"ALL", "PENDING"}:
        raise HTTPException(422, "更正筛选状态无效")
    query = select(CartonReceiptLine, CartonReceipt).join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id).where(
        CartonReceiptLine.factory_id == factory, CartonReceipt.factory_id == factory)
    if status == "PENDING":
        query = query.where(CartonReceipt.status == "POSTED", CartonReceiptLine.effective_quantity > 0)
    if supplier:
        query = query.where(CartonReceipt.supplier_id == supplier)
    entries, access = [], {}
    for line, receipt in db.execute(query.order_by(CartonReceiptLine.id)):
        customer = line.customer_code
        if not external and customer not in access:
            try:
                ensure_customer_operation(db, user, factory, customer)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                access[customer] = False
            else:
                access[customer] = True
        if external or access[customer]:
            entries.append((line, receipt))

    records = events(db, factory)
    inputs = workspace_sources(db, factory, entries, records)
    loaded = {}

    def get_source(identifier):
        if identifier not in loaded:
            loaded[identifier] = source(db, factory, identifier, records, inputs=inputs)
        return loaded[identifier]

    pending_count, matching = 0, []
    search = keyword.strip().casefold()
    for line, receipt in entries:
        journal = inputs["journals"][line.id]
        proposal = state(journal, line.id)["proposal"]
        evidence = price_evidence(journal, line.id)
        review = inputs["reviews"].get(line.id)
        proposed = review and review.status == "PROPOSED" and review.proposed_unit_price is not None
        if external and not (proposal or evidence or proposed):
            continue
        pending = False
        if receipt.status == "POSTED" and line.effective_quantity > 0:
            if external:
                if proposal and proposal["status"] == "PENDING_SUPPLIER":
                    current = get_source(line.id)
                    pending = not current["invalid"] and proposal["source_fingerprint"] == current["source_fingerprint"]
                elif not proposal and proposed:
                    pending = not evidence or review.proposed_unit_price == Decimal(evidence["supplier_unit_price"])
            elif proposal:
                pending = proposal["status"] not in {"APPLIED", "WITHDRAWN"}
            elif proposed or evidence:
                pending = True
            else:
                pending = pending_unpriced(db, factory, line, receipt, review, inputs, get_source)
        pending_count += int(pending)
        if not pending and status != "ALL":
            continue
        if search and search not in " ".join([receipt.delivery_note_no, *(str(getattr(line, key) or "") for key in (
                "customer_name", "contract_no", "item_no", "packaging_type", "paper_quality", "specification"))]).casefold():
            continue
        matching.append(line.id)
    access_for_page = (supplier, not external and can_role(db, user, factory, "propose"),
                       not external and can_role(db, user, factory, "final"))
    page = matching[offset:offset+limit]
    load_page_references(db, inputs, page)
    items = [detail(db, user, factory, identifier, external=external, loaded=get_source(identifier),
                    include_impact_blockers=False, workspace_access=access_for_page)
             for identifier in page]
    return dict(items=items, total=len(matching), limit=limit, offset=offset, pending_count=pending_count)


def pending_unpriced(db, factory, line, receipt, review, inputs, get_source):
    movements = inputs["movements"][receipt.id, line.id]
    if len(movements) != 1 or movements[0].movement_type != "INBOUND" or movements[0].id in inputs["reversed"]:
        return False
    if inputs["replacements"].get(line.id, {}).get("responsibility") == "SUPPLIER":
        return False
    if not line.order_line_id or line.id in inputs["special_links"] or (review and review.source_kind == "SPECIAL"):
        current = get_source(line.id)
        return not current["fixed_free"] and (current["cost"] is None or current["payable"] != current["cost"])
    movement = movements[0]
    journal = inputs["journals"][movement.id]
    cost, _, known = effective_price(movement, journal)
    if not known:
        return True
    if not review:
        if not (receipt.acceptance_date or receipt.confirmed_at):
            return True
        vendor = vendor_projection(db, factory, receipt, line, inputs["vendor_groups"])
        return unreviewed_payable(line, movement, journal, vendor) != cost
    payable = review.proposed_unit_price if review.status == "CONFIRMED" else None
    for event in reversed(inputs["journals"][review.id]):
        if event.event_type == "PRICE_REVIEW_CORRECTION_APPLIED":
            applied = json.loads(event.detail_json)
            if applied.get("receipt_line_id") == line.id:
                payable = Decimal(applied["proposed_unit_price"])
                break
    return payable != cost


def preview(db, user, identifier, payload):
    authorize(db, user, payload.factory_id, role="final")
    core._lock_receipt_factory(db, payload.factory_id)
    current = source(db, payload.factory_id, identifier)
    from app.services.carton_special_requests import ensure_customer_operation
    ensure_customer_operation(db,user,payload.factory_id,current["line"].customer_code)
    if payload.expected_revision != current["state"]["revision"] or payload.source_fingerprint != current["source_fingerprint"]: raise HTTPException(409, "收料或价格更正版本已变化，请刷新")
    if current["invalid"]: raise HTTPException(409, "；".join(current["invalid"]))
    proposal = current["state"]["proposal"]
    price = Decimal(proposal["proposed_unit_price"]) if proposal and proposal["status"] not in {"APPLIED","WITHDRAWN"} else _price(payload.proposed_unit_price, payload.free_confirmed, current)
    return dict(detail(db,user,payload.factory_id,identifier,loaded=current), impact=impact(db,current,price))


def rebuild_closings(db, user, current, affected, price_event):
    snapshots, previous = {}, []
    for projected in affected:
        closing = db.get(CartonClosing, projected["id"])
        previous.append(dict(id=closing.id, **core._closing_audit_snapshot(closing)))
        _, end = core._period_bounds(closing.period)
        rows = ledger_rows(db, closing.factory_id, before=end, customer=closing.customer_code)
        rows = [row for row in rows if core.normalize_currency(row.currency) == closing.currency]
        valuation = value_movements(ledger_rows(db, closing.factory_id, before=end), events(db, closing.factory_id))
        quantities = core._closing_current_snapshot(db, closing, valuation)
        for key,value in quantities.items(): setattr(closing,key,value)
        closing.status="DRAFT"; closing.revision+=1
        closing.confirmed_by=closing.confirmed_at=closing.locked_by=closing.locked_at=""
        closing.generated_by=user.id; closing.generated_by_name=user.display_name; closing.generated_at=core.now_text()
        snapshots[closing.id]=core._closing_unit_quantities(rows,closing.period)
    value=json.loads(price_event.detail_json); value.update(previous_closing_snapshots=previous,closing_unit_snapshots=snapshots)
    price_event.detail_json=encoded(value)


def act(db,user,identifier,payload,*,external=False,commit=True):
    from app.services.carton_special_requests import locked_actor, ensure_customer_operation
    user=locked_actor(db,user,core.require_carton_factory(payload.factory_id))
    name=payload.action
    if external and name not in {"SUPPLIER_CONFIRM","SUPPLIER_DISPUTE"} or not external and name not in {"PROPOSE","FINAL_CONFIRM","WITHDRAW"}: raise HTTPException(403,"当前身份不能执行此价格更正动作")
    direct = name == "PROPOSE" and not external and can_role(db, user, payload.factory_id, "final")
    supplier=authorize(db,user,payload.factory_id,external=external,role="final" if direct or name=="FINAL_CONFIRM" else "propose")
    current=source(db,payload.factory_id,identifier)
    if supplier and current["receipt"].supplier_id!=supplier: raise HTTPException(404,"本供应商收料更正不存在")
    if not external: ensure_customer_operation(db,user,payload.factory_id,current["line"].customer_code)
    request_id="CAE-PC-"+digest([payload.factory_id,user.id,payload.request_id])
    request=payload.model_dump(mode="json")
    if payload.proposed_unit_price is not None: request["proposed_unit_price"]=number(payload.proposed_unit_price.normalize())
    fingerprint=digest([identifier,request])
    prior=db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id==request_id))
    if prior:
        saved = json.loads(prior.detail_json)
        if saved["fingerprint"] != fingerprint:
            raise HTTPException(409, "提交标识已用于其他更正内容，请按原请求重试")
        if saved.get("data", {}).get("supervisor_direct") and not direct:
            raise HTTPException(403, "请由有核价审核权限的主管查看此确认结果")
        return dict(saved.get("response") or detail(db,user,payload.factory_id,identifier,external=external),replayed=True)
    record=current["state"]; proposal=record["proposal"]
    if payload.expected_revision!=record["revision"] or payload.source_fingerprint!=current["source_fingerprint"]: raise HTTPException(409,"原收料、价格依据或更正版本已变化，请刷新")
    reason=payload.reason.strip()
    if name == "SUPPLIER_DISPUTE" and len(reason) < 4:
        raise HTTPException(422, "提出价格异议请填写至少四字的说明")
    data=dict(reason=reason,proposal_id=proposal["id"] if proposal else None)
    final_impact=None
    if name=="PROPOSE":
        if current["invalid"]: raise HTTPException(409,"；".join(current["invalid"]))
        if current["legacy_direct"] and not direct:
            raise HTTPException(403, "可追溯的历史直收单须由主管核价并生效")
        price=_price(payload.proposed_unit_price,payload.free_confirmed,current)
        if payload.document_date:
            settlement.date_check(payload.document_date.isoformat())
        affected = impact(db, current, price, new_proposal=True)
        blockers = affected["blockers"] if direct else [row for row in affected["blockers"] if row["code"] == "LOCKED_CLOSING"]
        if blockers:
            raise HTTPException(409, "；".join(row["message"] for row in blockers[:6]))
        data.update(warehouse_approval=True, supervisor_direct=direct, previous_cost_price=number(current["cost"]), previous_payable_price=number(current["payable"]))
        if direct:
            final_impact = affected
        data.update(proposal_id="CPC-"+uuid4().hex,proposed_unit_price=number(price),free_confirmed=payload.free_confirmed,document_no=payload.document_no.strip(),document_date=payload.document_date.isoformat() if payload.document_date else "",source_fingerprint=current["source_fingerprint"])
    else:
        if not proposal and (external or name == "FINAL_CONFIRM") and pending_warehouse_proposal(current):
            proposal = legacy_proposal(db, user, current)
            record = state(events(db, payload.factory_id), identifier)
            data["proposal_id"] = proposal["id"]
        if not proposal or proposal["status"] in {"APPLIED","WITHDRAWN"}: raise HTTPException(409,"当前没有未完成更正提议")
        if name!="WITHDRAW" and (proposal["source_fingerprint"]!=current["source_fingerprint"] or current["invalid"]): raise HTTPException(409,"原价格或收料依据已变化，请核对最新依据后重新提交")
        if name in {"SUPPLIER_CONFIRM", "SUPPLIER_DISPUTE"} and proposal["status"] != "PENDING_SUPPLIER":
            if proposal.get("warehouse_approval"):
                raise HTTPException(409, "本版改价由仓库主管审核，供应商无须确认")
            raise HTTPException(409, "本版价格已回应，请刷新核对")
        if name=="FINAL_CONFIRM":
            final_impact=impact(db,current,Decimal(proposal["proposed_unit_price"]))
            if payload.impact_fingerprint and payload.impact_fingerprint!=final_impact["impact_fingerprint"]: raise HTTPException(409,"库存、月结或核销影响预览已变化，请主管重新预览")
            if final_impact["blockers"]: raise HTTPException(409,"；".join(row["message"] for row in final_impact["blockers"][:6]))
            data["impact"]=final_impact
            data.update(approval_path="SUPERVISOR", previous_cost_price=number(current["cost"]), previous_payable_price=number(current["payable"]), proposed_unit_price=proposal["proposed_unit_price"])
    event=core._audit(db,user,payload.factory_id,EVENT,ENTITY,identifier,dict(action=name,data=data,revision=record["revision"]+1,fingerprint=fingerprint,request_id=payload.request_id))
    event.id=request_id
    if name=="FINAL_CONFIRM":
        apply_price(db, user, current, proposal, final_impact)
    db.flush()
    if direct:
        proposal = dict(data, id=data["proposal_id"])
        apply_price(db, user, current, proposal, final_impact)
        append_step(db, user, current, "FINAL_CONFIRM", dict(reason=reason, proposal_id=proposal["id"],
                    approval_path="SUPERVISOR", previous_cost_price=data["previous_cost_price"],
                    previous_payable_price=data["previous_payable_price"], proposed_unit_price=proposal["proposed_unit_price"], impact=final_impact))
    db.flush()
    result=detail(db,user,payload.factory_id,identifier,external=external)
    if final_impact: result["impact"]=final_impact
    saved = json.loads(event.detail_json)
    saved["response"] = result
    event.detail_json = encoded(saved)
    if commit:
        db.commit()
    return result


def append_step(db, user, current, action, data):
    factory, identifier = current["receipt"].factory_id, current["line"].id
    previous = db.scalar(select(CartonAuditEvent.detail_json).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_type == ENTITY, CartonAuditEvent.entity_id == identifier,
        CartonAuditEvent.event_type == EVENT).order_by(CartonAuditEvent.sequence.desc()).limit(1))
    revision = (json.loads(previous)["revision"] if previous else 0) + 1
    core._audit(db, user, current["receipt"].factory_id, EVENT, ENTITY, current["line"].id,
                dict(action=action, data=data, revision=revision))
    db.flush()


def legacy_proposal(db, user, current):
    review = current["review"]
    data = dict(proposal_id="CPC-"+uuid4().hex, proposed_unit_price=number(review.proposed_unit_price),
                free_confirmed=review.proposed_unit_price == 0, document_no=current["receipt"].delivery_note_no,
                document_date=current["receipt"].acceptance_date, source_fingerprint=current["source_fingerprint"],
                reason=review.reason or "仓库原验收价格提议", warehouse_actor=review.updated_by)
    append_step(db, user, current, "PROPOSE", data)
    return dict(data, id=data["proposal_id"], status="PENDING_SUPPLIER")


def apply_price(db, user, current, proposal, affected):
    """Called under the factory lock. The caller commits all evidence together."""
    if affected["blockers"]:
        raise HTTPException(409, "；".join(row["message"] for row in affected["blockers"]))
    price = Decimal(proposal["proposed_unit_price"])
    receipt, line, review = current["receipt"], current["line"], current["review"]
    if current["cost"] != price or current["legacy_direct"]:
        cost_event = core._audit(db, user, receipt.factory_id, COST_EVENT, "carton_inventory_movement", current["movement"].id,
            dict(unit_price=number(price), receipt_line_id=line.id, correction_id=proposal["id"],
                 previous_price=number(current["cost"]), reason=proposal["reason"], impact=affected,
                 **({"legacy_receipt_id": receipt.id, "order_line_id": line.order_line_id, "supplier_id": receipt.supplier_id}
                    if current["legacy_direct"] else {})))
        db.flush()
        if current["cost"] != price:
            rebuild_closings(db, user, current, affected["closings"], cost_event)
    if current["legacy_direct"]:
        return  # The same correction journal feeds both cost and supplier payable.
    if review is None:
        kind, shipment_id, source_id = current["binding"]
        review = CartonPriceReview(id="CPR-"+uuid4().hex, factory_id=receipt.factory_id, supplier_id=receipt.supplier_id,
            receipt_line_id=line.id, source_kind=kind, shipment_id=shipment_id, shipment_line_id=source_id,
            original_unit_price=current["original_supplier_price"], revision=0, created_by=user.id)
        db.add(review)
    if review.status != "CONFIRMED" or current["payable"] != price:
        previous = dict(status=review.status, unit_price=number(current["payable"]), revision=review.revision,
                        reason=review.reason, updated_by=review.updated_by, updated_at=review.updated_at)
        if review.status != "CONFIRMED":
            review.proposed_unit_price = price
            review.status = "CONFIRMED"
            review.revision += 1
            review.reason = proposal["reason"]
            review.updated_by = user.id
            review.updated_at = core.now_text()
        # Once confirmed, the review itself is immutable. Subsequent prices are
        # versioned against that review in the same existing audit journal.
        core._audit(db,user,receipt.factory_id,"PRICE_REVIEW_CORRECTION_APPLIED","carton_price_review",review.id,
            dict(correction_id=proposal["id"], receipt_line_id=line.id, revision=review.revision,
                 status="CONFIRMED", proposed_unit_price=number(price), previous=previous, reason=proposal["reason"]))
    db.flush()
