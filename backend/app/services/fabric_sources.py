"""Fabric intake identity, physical quantity and frozen purchase basis."""
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4
import json

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.time import business_now
from app.models.fabric_procurement import FabricProcurementEvidence, FabricProcurementImport, FabricProcurementLine
from app.services.fabric_procurement_parser import decimal_text, digest, dump, normalize_row, number
from app.services.fabric_receipt_pricing import allocate_line_prices, evidence, purchase_receipt_default


FROZEN_QUOTA_PRICE_BASIS = "按本次冻结的计价段入账，超订段免费"


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: Literal["huakang-c"]
    request_id: UUID
    source_type: Literal["LOCAL", "CUSTOMER"]
    usage: Literal["LOCAL_FACTORY", "INDONESIA"] = "LOCAL_FACTORY"
    supplier: str = Field(min_length=1, max_length=255)
    material_code: str = Field(min_length=1, max_length=128)
    material_name: str = Field(min_length=1, max_length=255)
    material_category: Literal["FABRIC", "ACCESSORY", "THREAD"]
    unit: str = Field(min_length=1, max_length=32)
    quantity: str = Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,6})?$")
    unit_price: str = Field(default="", pattern=r"^(?:[0-9]{1,12}(\.[0-9]{1,6})?)?$")
    currency: Literal["CNY"] = "CNY"
    expected_date: date
    document_no: str = Field(default="", max_length=128)
    note: str = Field(default="", max_length=2000)


def source_traits(facts):
    return {"source_type": facts.get("source_type") or "PURCHASE", "usage": facts.get("usage") or "LOCAL_FACTORY"}


def stock_receipt_key(identifier, body):
    if body.get("manual_receipt_id"):
        return body["manual_receipt_id"]
    keys = tuple(body.get(field) for field in ("handover_document_id", "handover_request_id", "handover_line_id"))
    return digest(keys) if all(keys) else identifier


def stated_price(facts, raw):
    if source_traits(facts)["source_type"] != "CUSTOMER":
        return raw, {}
    price = raw.get("unit_price") or facts.get("unit_price")
    reference = {}
    if price not in ("", None):
        reference = {"memo_unit_price": price, "memo_price_unit": raw.get("price_unit") or facts["unit"],
                     "memo_currency": raw.get("currency") or facts.get("currency") or "CNY"}
        evidence(0, reference["memo_price_unit"], dict(unit_price=price, price_unit=reference["memo_price_unit"], currency=reference["memo_currency"]))
    zero = dict(unit_price="0", price_unit=facts["unit"], currency="CNY")
    return zero, reference


def pricing_evidence(total, facts, raw):
    if (source_traits(facts)["source_type"] == "LOCAL" and raw.get("unit_price") in ("", None)
            and (facts.get("currency") or "CNY") == "CNY"):
        raw = {**raw, "unit_price": facts.get("unit_price") or "", "price_unit": facts["unit"],
               "currency": facts.get("currency") or "CNY"}
    actual, memo = stated_price(facts, raw)
    if actual.get("currency") not in (None, "", "CNY"):
        raise HTTPException(422, "入库只按人民币计价，请核对人民币单价")
    priced = evidence(total, facts["unit"], actual)
    if source_traits(facts)["source_type"] == "CUSTOMER":
        priced["price_basis"] = "客供物料零价，参考价单列"
    return {**priced, **memo}


def intake_pricing(total, facts, raw, context, revision):
    """Resolve the intake price only for new receipts, never when replaying old stock."""
    default = purchase_receipt_default(facts, context, revision)
    selected = raw if raw.get('unit_price') or not default else default
    pricing = pricing_evidence(total, facts, selected)
    if (default and pricing.get('currency') == default['currency']
            and Decimal(pricing['unit_price']) == Decimal(default['unit_price'])):
        pricing['price_basis'] = ('沿同一采购版本前批确认单价和币种' if default['from_prior']
                                  else '按本次采购版本的单价和币种入库')
    return pricing


def quota_evidence(facts, version, already, total, pricing):
    cap = number(facts.get("ordered_quantity"))
    if source_traits(facts)["source_type"] == "CUSTOMER":
        cap = Decimal(0)
    remaining = max(cap - already, Decimal(0)) if cap is not None else Decimal(0)
    occupied = min(remaining, total)
    return dict(source_revision=version, ordered_quantity=facts.get("ordered_quantity"), unit=facts["unit"],
        order_unit_price=facts.get("unit_price"), order_currency=facts.get("currency") or "CNY",
        receipt_unit_price=pricing.get("unit_price"), receipt_currency=pricing.get("currency"),
        occupied_before=decimal_text(already), occupied_quantity=decimal_text(occupied),
        outside_quota_quantity=decimal_text(total - occupied), quota_known=cap is not None)


def price_at_frozen_quota(pricing, basis):
    if not basis["quota_known"] or not pricing.get("price_basis") or not Decimal(basis["outside_quota_quantity"]):
        return pricing
    reason = FROZEN_QUOTA_PRICE_BASIS
    if pricing.get("receipt_price_source"):
        reason = pricing["price_basis"] + "，" + reason
    return {**pricing, **evidence(Decimal(basis["occupied_quantity"]), basis["unit"], pricing),
            "price_basis": reason}


def freeze_linked_parts(link, entries, operation_ids, already):
    from app.services.fabric_rolls import frozen_segments
    allocations, prices, segments = {}, {}, {}
    facts = link["source_facts"]
    kind = source_traits(facts)["source_type"]
    for identifier in operation_ids:
        body = entries[identifier]["data"]
        total = Decimal(body["quantity"])
        pricing = {}
        if kind == "CUSTOMER":
            if body.get("price_basis") and (number(body.get("unit_price")) or 0) > 0:
                raise HTTPException(409, "原入库已有非零计价，请先核对原凭证，不能直接改挂客供来源")
            reference = body.get("handover_line_snapshot") or {}
            pricing = pricing_evidence(total, facts,
                {field: value for field, value in reference.items() if field in {"unit_price", "price_unit", "currency"}})
        elif body.get("price_basis"):
            pricing = {field: value for field, value in body.items()
                       if field in {"unit_price", "price_unit", "currency", "amount", "price_basis", "receipt_price_source"}}
        elif kind == "LOCAL":
            pricing = pricing_evidence(total, facts, {})
        basis = quota_evidence(facts, link["source_revision"], already, total, pricing or body)
        basis.update(history_estimated=link["quota_history_estimated"], prior_delivery_reference=link["prior_received_quantity"])
        allocations[identifier] = basis
        valuation = frozen_segments(total, basis)
        if valuation:
            segments[identifier] = valuation
            if kind != "CUSTOMER":
                pricing = price_at_frozen_quota(pricing, basis)
        if pricing:
            prices[identifier] = pricing
        already += Decimal(basis["occupied_quantity"])
    # A later purchase link can turn part of the original paid quantity into a free overage.
    allocate_line_prices([(price, segments[key]['priced_quantity'] if key in segments else entries[key]['data']['quantity'])
                          for key, price in prices.items() if price.get('unit_price')])
    return dict(order_bases=allocations, receipt_prices=prices, valuation_segments=segments)


def create_source(db, actor, payload):
    from app.services import fabric_procurement as procurement
    procurement.ensure_schema(db)
    if payload.source_type == "CUSTOMER" and not payload.document_no:
        raise HTTPException(422, "客供物料须填写原交接凭证号")
    if payload.source_type == "LOCAL" and not payload.unit_price:
        raise HTTPException(422, "请填写仓内自采的人民币单价")
    state = procurement.lock_factory(db)
    request_id = str(payload.request_id)
    signature = digest(["FABRIC_SOURCE", actor.id, payload.model_dump(mode="json")])
    previous = db.scalar(select(FabricProcurementImport).where(
        FabricProcurementImport.factory_id == procurement.FACTORY, FabricProcurementImport.request_id == request_id))
    if previous:
        if previous.request_hash != signature:
            raise HTTPException(409, "该建单请求已用于其他内容，请刷新核对")
        result = json.loads(previous.result_json)
        db.rollback()
        return result
    now = business_now()
    identifier = uuid4().hex
    order_no = ("ZC-" if payload.source_type == "LOCAL" else "KG-") + f"{now:%Y%m%d}-{identifier[:12].upper()}"
    facts, _, errors, warnings = normalize_row({**payload.model_dump(mode="json"), "order_no": order_no,
        "ordered_quantity": payload.quantity, "reported_received_quantity": "0", "source_line_id": identifier,
        "supplier_reply": payload.expected_date.isoformat(),
        "customer_name": payload.supplier if payload.source_type == "CUSTOMER" else ""}, "PENDING")
    if errors:
        raise HTTPException(422, "；".join(errors))
    identity = digest(["MANUAL_FABRIC_SOURCE", payload.source_type, identifier])
    from app.services import fabric_master
    material = fabric_master.material_info(facts, fabric_master.records(db))
    if material["master_material"] and material["material_category"] != payload.material_category:
        raise HTTPException(422, "该物料编号已有资料，请按已启用的物料名称、单位和分类填写")
    facts.update(source_type=payload.source_type, usage=payload.usage, material_category=payload.material_category,
                 source_document_no=payload.document_no)
    if payload.source_type == "CUSTOMER":
        # Preserve every customer's own voucher while keeping self-purchase identity separate.
        existing = db.scalars(select(FabricProcurementLine.payload_json).where(
            FabricProcurementLine.factory_id == procurement.FACTORY, FabricProcurementLine.supplier == payload.supplier,
            FabricProcurementLine.material_code == payload.material_code, FabricProcurementLine.status != "WITHDRAWN"))
        if any(f.get("source_type") == "CUSTOMER" and f.get("source_document_no") == payload.document_no and f["unit"] == payload.unit
                for raw in existing if (f := json.loads(raw))):
            raise HTTPException(409, "同客户物料的这张交接凭证已登记，请从待收料原单办理")
    label = "仓内自采单" if payload.source_type == "LOCAL" else "客供交接单"
    batch_id = uuid4().hex
    result = dict(id=batch_id, source_id=identifier, order_no=order_no, kind="MANUAL_SOURCE", source_name=label,
        occurred_at=now.isoformat(), actor_name=actor.display_name, scope="PENDING", sequence=state.revision + 1,
        counts=dict(total=1, new=1, updated=0, unchanged=0, blocked=0, warnings=0, pending=1, returned=0),
        stock_posted=False)
    data = dump(facts)
    db.add_all([
        FabricProcurementImport(id=batch_id, factory_id=procurement.FACTORY, request_id=request_id, request_hash=signature,
            source_name=label, actor_id=actor.id, actor_name=actor.display_name, occurred_at=now.isoformat(), result_json=dump(result)),
        FabricProcurementLine(id=identifier, factory_id=procurement.FACTORY, identity_key=identity, ordinal=1,
            status="PENDING", order_no=order_no, supplier=payload.supplier, material_code=payload.material_code,
            production_no="", payload_json=data, revision=1, updated_at=now.isoformat()),
    ])
    db.flush()
    db.add(FabricProcurementEvidence(id=uuid4().hex, factory_id=procurement.FACTORY, line_id=identifier,
        import_id=batch_id, sheet=label, row_number=1, before_json="{}", after_json=data, raw_json=dump({"warnings": warnings})))
    state.revision += 1
    db.commit()
    return result
