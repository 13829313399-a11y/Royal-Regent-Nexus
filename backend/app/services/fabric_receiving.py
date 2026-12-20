"""Atomic warehouse confirmation. Procurement references never post inventory."""
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4, uuid5
import json
import re

from fastapi import HTTPException
from sqlalchemy import inspect, select, literal, or_

from app.core.time import business_now
from app.models.fabric_procurement import FabricProcurementLine, FabricProcurementEvidence, FabricProcurementImport
from app.models.fabric_receiving import FabricReceipt, FabricStockBatch, FabricInventoryMovement
from app.models.fabric_master import FabricChaseResolution
from app.services import fabric_procurement as source
from app.services.fabric_procurement_parser import number, decimal_text, digest, dump
from app.services.fabric_receipt_pricing import omit_empty_prices, purchase_price_reference
from app.services.fabric_sources import intake_pricing, quota_evidence, source_traits

MODELS = (FabricReceipt, FabricStockBatch, FabricInventoryMovement)


def receipt_request_body(payload):
    body = omit_empty_prices(payload.model_dump(mode='json'))
    for item in body.get('items', [body]):
        if item.get('customer_name') is None:
            item.pop('customer_name', None)
        # Old committed requests must retain their exact canonical hash.
        if not item.get('delivery_quantity'):
            item.pop('delivery_quantity', None)
        for part in item.get('batches', []):
            # Omitted defaults must not change a pre-v2 committed request hash.
            for field, default in (('counted_quantity', ''), ('damaged_quantity', '0'),
                                   ('rejected_quantity', '0'), ('other_unusable_quantity', '0')):
                if part.get(field) == default:
                    part.pop(field, None)
    return body


def receipt_customer(source_customer, supplied):
    customer = (source_customer or '').strip()
    if supplied is not None and supplied.strip() != customer:
        raise HTTPException(422, '客户名称由关联的采购明细带出，不能在入库时手工修改')
    return customer


def validate_delivery_quantity(total, declared, *, label='本单该采购明细到货量'):
    limit = quantity(declared, label)
    if total > limit:
        raise HTTPException(422, f'实点合计超过{label}，请核对数量；填写超收说明不能放行')
    return limit


def schema_ready(db):
    inspector = inspect(db.connection())
    return {model.__tablename__ for model in MODELS} <= set(inspector.get_table_names()) and "baseline_known" in {c["name"] for c in inspector.get_columns("fabric_receipts")}


def ensure_schema(db):
    source.ensure_schema(db)
    if not schema_ready(db):
        raise HTTPException(503, "布料仓实际收料数据库尚未升级，请先备份并执行迁移 20261008_0143")


def valid_reference(value):
    amount = number(value)
    return amount if amount is not None and 0 <= amount < Decimal("1e12") and amount.as_tuple().exponent >= -6 else None


def receipt_context(db, *, source_ids=None):
    if source_ids is not None and not source_ids:
        return {}
    totals = {}
    # Derive the starting chase reference from active import evidence, never stock.
    # Later spreadsheet receipts may include our own postings: don't subtract twice.
    evidence_query = select(FabricProcurementEvidence, FabricProcurementImport).join(FabricProcurementImport,
        FabricProcurementImport.id == FabricProcurementEvidence.import_id).where(FabricProcurementEvidence.factory_id == source.FACTORY)
    if source_ids is not None:
        evidence_query = evidence_query.where(FabricProcurementEvidence.line_id.in_(source_ids))
    events = db.execute(evidence_query)
    imports = []
    for event, batch in events:
        metadata = json.loads(batch.result_json)
        if not metadata.get("withdrawal"):
            sequence = metadata.get("sequence", 0)
            order = (1, sequence) if sequence else (0, batch.occurred_at)
            imports.append((order, batch.id, event.id, event.line_id, json.loads(event.after_json)))
    for order, batch_id, event_id, line_id, facts in sorted(imports, key=lambda item: item[:3]):
        reported = valid_reference(facts.get("reported_received_quantity"))
        if reported is None:
            continue
        item = totals.setdefault(line_id, {"receipt_count": 0, "warehouse_received_quantity": Decimal(0),
            "prior_received_quantity": reported, "source_facts": facts, "reference_order": order,
            "chase_reference": {"quantity": decimal_text(reported), "import_id": batch_id, "evidence_id": event_id}})
        if item["reference_order"] == order and (reported != item["prior_received_quantity"] or
            any(facts.get(key) != item["source_facts"].get(key) for key in ("material_code", "material_name", "unit", "supplier"))):
            item["reference_review_required"] = True
    inspector = inspect(db.connection())
    if "fabric_receipts" not in inspector.get_table_names():
        return totals
    known_column = FabricReceipt.baseline_known if "baseline_known" in {c["name"] for c in inspector.get_columns("fabric_receipts")} else literal(True).label("baseline_known")
    # Existing 0135 receipts remain readable until the explicit additive upgrade.
    receipt_query = select(FabricReceipt.id, FabricReceipt.source_line_id, FabricReceipt.source_revision, FabricReceipt.prior_received_quantity,
        FabricReceipt.source_json, FabricReceipt.payload_json, FabricReceipt.quantity, FabricReceipt.occurred_at, known_column).where(FabricReceipt.factory_id == source.FACTORY)
    if source_ids is not None:
        receipt_query = receipt_query.where(FabricReceipt.source_line_id.in_(source_ids))
    receipt_rows = db.execute(receipt_query)
    frozen_receipts = []
    for receipt in receipt_rows:
        payload = json.loads(receipt.payload_json)
        frozen_receipts.append(dict(id=receipt.id, source_line_id=receipt.source_line_id,
            prior_received_quantity=receipt.prior_received_quantity, baseline_known=receipt.baseline_known,
            facts=json.loads(receipt.source_json), chase_reference=payload.get('chase_reference'),
            quota=(payload.get('order_basis') or {}).get('occupied_quantity'), source_revision=receipt.source_revision,
            pricing={key: payload.get(key) for key in ('unit_price', 'price_unit', 'currency')} if payload.get('price_basis') else {},
            quantity=Decimal(receipt.quantity), original_quantity=Decimal(receipt.quantity), occurred_at=receipt.occurred_at))
    from app.services.fabric_receipt_corrections import reversal_rows
    reversed_originals = reversal_rows(db)
    for receipt in frozen_receipts:
        if receipt['id'] in reversed_originals:
            receipt['quantity'] = Decimal(0)
    from app.services.material_handover_procurement import linked_operations
    # Linked handover operations already own the physical stock. Only project their
    # effective quantities here; do not create a second FabricReceipt or movement.
    grouped = {}
    selected_sources = set(source_ids) if source_ids is not None else None
    for receipt, body, link, reversed_receipt in linked_operations(db):
        if selected_sources is not None and link['source_line_id'] not in selected_sources:
            continue
        amount = Decimal(0) if reversed_receipt else Decimal(body['quantity'])
        allocation = body.get('order_basis') or link.get('order_basis') or {}
        quota = number(allocation.get('occupied_quantity'))
        group_id = body.get('manual_receipt_id')
        if group_id in grouped:
            grouped[group_id]['quantity'] += amount
            grouped[group_id]['original_quantity'] += Decimal(body['quantity'])
            if quota is not None and amount > 0:
                grouped[group_id]['quota'] = (number(grouped[group_id].get('quota')) or Decimal(0)) + min(quota, amount)
            continue
        linked = dict(id=receipt.id, source_line_id=link['source_line_id'], prior_received_quantity=link['prior_received_quantity'],
            baseline_known=link['baseline_known'], facts=link['source_facts'], chase_reference=link.get('chase_reference'),
            source_revision=link.get('source_revision'), pricing={key: body.get(key) for key in ('unit_price', 'price_unit', 'currency')}
            if body.get('price_basis') else {},
            quantity=amount, original_quantity=Decimal(body['quantity']),
            quota=min(quota, amount) if quota is not None else None, occurred_at=receipt.occurred_at)
        frozen_receipts.append(linked)
        if group_id:
            grouped[group_id] = linked
    legacy_reserved = defaultdict(Decimal)
    for receipt in sorted(frozen_receipts, key=lambda receipt: (receipt['occurred_at'], receipt['id'])):
        item = totals.setdefault(receipt['source_line_id'], {"receipt_count": 0, "warehouse_received_quantity": Decimal(0)})
        if not item["receipt_count"]:
            item.update(prior_received_quantity=Decimal(receipt['prior_received_quantity']) if receipt['baseline_known'] else None,
                source_facts=receipt['facts'], chase_reference=receipt['chase_reference'], reference_review_required=False)
            item["first_receipt_id"] = receipt['id']
        item["receipt_count"] += 1
        item["warehouse_received_quantity"] += receipt['quantity']
        if receipt['quantity'] > 0 and receipt['pricing'] and all(receipt['pricing'].values()):
            item.setdefault('confirmed_prices', {})[receipt['source_revision']] = receipt['pricing']
        already = item.get("quota_occupied", Decimal(0))
        allocation = number(receipt.get('quota'))
        if allocation is None:
            identifier = receipt['source_line_id']
            allocation = number(quota_evidence(receipt['facts'], 0, legacy_reserved[identifier], receipt['original_quantity'], {})['occupied_quantity'])
            legacy_reserved[identifier] += allocation
            if receipt['quantity'] > 0:
                item['quota_history_estimated'] = True
        item["quota_occupied"] = already + min(receipt['quantity'], allocation)
    from app.services.fabric_master import ready
    if ready(db):
        resolution_query = select(FabricChaseResolution).where(FabricChaseResolution.factory_id == source.FACTORY)
        if source_ids is not None:
            resolution_query = resolution_query.where(FabricChaseResolution.source_line_id.in_(source_ids))
        for resolution in db.scalars(resolution_query.order_by(FabricChaseResolution.revision)):
            item = totals.setdefault(resolution.source_line_id, {"receipt_count": 0, "warehouse_received_quantity": Decimal(0)})
            item["resolution"] = {"id": resolution.id, "revision": resolution.revision, "starting_quantity": resolution.starting_quantity,
                "facts": json.loads(resolution.source_json), "cutoff": json.loads(resolution.cutoff_json), "evidence": resolution.evidence,
                "actor_name": resolution.actor_name, "occurred_at": resolution.occurred_at}
            item.setdefault("source_facts", json.loads(resolution.source_json))
    return totals


def receipt_progress(facts, context=None):
    item = context or {}
    received = item.get("warehouse_received_quantity", Decimal(0))
    prior = item.get("prior_received_quantity")
    mismatch = bool(item.get("source_facts") and any(facts.get(key) != item["source_facts"].get(key) for key in ("material_code", "material_name", "unit", "supplier")))
    ordered = valid_reference(facts.get("ordered_quantity"))
    reported = valid_reference(facts.get("reported_received_quantity"))
    needs_review = prior is None or ordered is None or reported is None or prior > ordered or reported < prior or bool(item.get("reference_review_required"))
    quantity_conflict = bool(item.get("reference_review_required")) or (prior is not None and ordered is not None and prior > ordered) or (prior is not None and reported is not None and reported < prior)
    resolution = item.get("resolution")
    starting = ordered - prior if not needs_review and not mismatch else None
    if item.get("receipt_count") and item.get("source_facts"):
        original_ordered = valid_reference(item["source_facts"].get("ordered_quantity"))
        if ordered != original_ordered:
            needs_review = True
            quantity_conflict = True
            starting = None
    if resolution:
        needs_review = ordered is None or resolution["facts"].get("ordered_quantity") != facts.get("ordered_quantity")
        quantity_conflict = needs_review
        starting = Decimal(resolution["starting_quantity"]) if not needs_review and not mismatch else None
    occupied = item.get("quota_occupied", Decimal(0))
    reduced_below_quota = ordered is not None and ordered < occupied
    if reduced_below_quota:
        quantity_conflict = needs_review = True
        starting = None
    outstanding = max(starting - received, Decimal(0)) if starting is not None else None
    return {"receipt_count": item.get("receipt_count", 0), "warehouse_received_quantity": decimal_text(received),
            "prior_received_quantity": decimal_text(prior), "warehouse_outstanding_quantity": decimal_text(outstanding),
            "starting_chase_quantity": decimal_text(starting), "chase_resolution": resolution,
            "receipt_reconciliation_required": mismatch, "receipt_quantity_review_required": needs_review,
            "quota_occupied_quantity": decimal_text(occupied), "reduced_below_quota": reduced_below_quota,
            "quota_history_estimated": bool(item.get("quota_history_estimated")),
            "receipt_quantity_conflict": quantity_conflict,
            "receipt_identity_review_required": mismatch or not all(str(facts.get(key) or "").strip() for key in ("material_code", "material_name", "unit", "supplier"))}


def quantity(value, label, allow_zero=False):
    result = number(value)
    if result is None or result < 0 or (not allow_zero and result == 0) or result >= Decimal("1e12") or result.as_tuple().exponent < -6:
        raise HTTPException(422, f"{label}须为{'非负数' if allow_zero else '正数'}，最多六位小数且小于一万亿")
    return result


def receipt_data(db, receipt, *, reversals=None, periods=None):
    from app.services.fabric_periods import load
    periods = periods or load(db)
    rows = db.execute(select(FabricStockBatch, FabricInventoryMovement).join(FabricInventoryMovement,
        FabricInventoryMovement.batch_id == FabricStockBatch.id).where(FabricStockBatch.factory_id == source.FACTORY,
        FabricStockBatch.receipt_id == receipt.id).order_by(FabricStockBatch.id))
    from app.services.fabric_receipt_corrections import reversal_rows
    reversal = (reversal_rows(db) if reversals is None else reversals).get(receipt.id)
    facts = json.loads(receipt.source_json)
    payload = json.loads(receipt.payload_json)
    return {"id": receipt.id, "source_line_id": receipt.source_line_id, "source_revision": receipt.source_revision,
        "facts": facts, **payload, "quantity": receipt.quantity,
        'accounting_month': periods.date_month(receipt.receipt_date, 'RECEIPT'),
        **source_traits(facts),
        'customer_name': payload.get('customer_name', facts.get('customer_name', '')),
        'purchase_price': purchase_price_reference(facts),
        "unit": receipt.unit, "actor_name": receipt.actor_name, "occurred_at": receipt.occurred_at, "stock_posted": Decimal(receipt.quantity) > 0,
        'reversed': reversal is not None, 'reversal': {'id': reversal.id, 'date': reversal.business_date,
            'reason': json.loads(reversal.payload_json)['reason'], 'actor_name': reversal.actor_name} if reversal else None,
        "batches": [{"id": batch.id, "location": batch.location, "dye_lot": batch.dye_lot, "roll_no": batch.roll_no,
                     "quality_status": batch.quality_status, "quantity": movement.quantity} for batch, movement in rows]}


def receipt_line_quantities(batch, *, counts=None):
    def parse(value, label):
        if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,6})?', value.strip()):
            raise HTTPException(422, f'{label}须为非负普通数字，最多六位小数')
        return quantity(value, label, True)

    counts = batch if counts is None else counts
    accepted = parse(batch.quantity, '入库量')
    damaged = parse(counts.damaged_quantity, '破损量')
    rejected = parse(counts.rejected_quantity, '拒收量')
    other = parse(counts.other_unusable_quantity, '其他不可用量')
    returned = damaged + rejected + other
    counted = parse(counts.counted_quantity, '实点量') if counts.counted_quantity.strip() else accepted + returned
    quantity(decimal_text(counted), '实点量', True)
    if returned > counted:
        raise HTTPException(422, '破损、拒收和其他不可用合计不能超过实点量')
    if counted - returned != accepted:
        raise HTTPException(422, '入库量须等于实点量减去破损、拒收和其他不可用量')
    return {key: decimal_text(value) for key, value in dict(counted_quantity=counted,
        damaged_quantity=damaged, rejected_quantity=rejected, other_unusable_quantity=other,
        accepted_quantity=accepted, returned_to_supplier=returned).items()}


def validate_receipt_roll(roll_keys, lot, roll_no, location_id):
    key = (lot.strip(), roll_no.strip(), location_id)
    if all(key):
        if key in roll_keys:
            raise HTTPException(422, '同缸号、卷号和仓位重复，请合并核对')
        roll_keys.add(key)


def prepare_receipt(db, facts, payload, *, supplier=None):
    """The same count, category and physical split rules apply to both manual paths."""
    from app.services.fabric_master import receipt_references
    master_references = receipt_references(db, facts, payload, supplier=supplier)
    location_records = {row['id']: row for row in master_references['locations']}
    batches, roll_keys = [], set()
    for batch in payload.batches:
        amounts = receipt_line_quantities(batch)
        if not batch.location.strip():
            raise HTTPException(422, '请填写每项实物的仓位')
        if payload.material_category == 'FABRIC' and not batch.dye_lot.strip():
            raise HTTPException(422, '布料每项实物须填写缸号')
        if payload.material_category != 'FABRIC' and (batch.dye_lot.strip() or batch.roll_no.strip()):
            raise HTTPException(422, '辅料和线无需填写布料缸号、卷号，请核对分类')
        location = location_records[batch.location_id]
        lot, roll_no = batch.dye_lot.strip(), batch.roll_no.strip()
        validate_receipt_roll(roll_keys, lot, roll_no, location['id'])
        batches.append({**amounts, 'quantity': amounts['accepted_quantity'], 'location': location['label'],
                        'dye_lot': lot, 'roll_no': roll_no, 'location_record': location})
    totals = {field: sum((Decimal(batch[field]) for batch in batches), Decimal(0)) for field in
        ('counted_quantity', 'damaged_quantity', 'rejected_quantity', 'other_unusable_quantity', 'accepted_quantity', 'returned_to_supplier')}
    quantity(decimal_text(totals['accepted_quantity']), '本次入库总数', True)
    delivered = validate_delivery_quantity(totals['counted_quantity'], payload.delivery_quantity)
    return batches, totals, delivered, decimal_text(delivered - totals['counted_quantity']), master_references


def line_evidence(item, category, unit, shortage):
    return {**{key: value for key, value in item.items() if key not in {'quantity', 'location_record'}},
            'batch_id': None, 'location_id': item['location_record']['id'], 'material_category': category, 'unit': unit,
            # Delivery is declared at header level; never allocate a guessed per-roll shortage.
            'shortage_quantity': shortage, 'shortage_scope': 'RECEIPT',
            'disposition': 'RETURNED_TO_SUPPLIER' if Decimal(item['returned_to_supplier']) > 0 else 'ACCEPTED'}


def receive(db, actor, line_id, payload, *, _state=None, _batch_metadata=None, _roll_check=None, _commit=True):
    ensure_schema(db)
    body = receipt_request_body(payload)
    for item in body.get("items", [body]):
        for part in item.get("batches", []):
            if not part.get("location_id"):
                part.pop("location_id", None)
    if not payload.confirmed:
        raise HTTPException(422, "请核实本次实物数量并确认入库")
    request_hash = digest([actor.id, line_id, body])
    state = _state if _state is not None else source.lock_factory(db)
    # Batch roots are durable request identities even though each receipt stores a child UUID.
    if _commit:
        root_candidates = db.scalars(select(FabricReceipt).where(FabricReceipt.factory_id == source.FACTORY,
            FabricReceipt.payload_json.contains(str(payload.request_id)))).all()
        if any(json.loads(row.payload_json).get("batch_request_id") == str(payload.request_id) for row in root_candidates):
            raise HTTPException(409, "该请求编号已用于批量入库，请查询入库记录核对")
    previous = db.scalar(select(FabricReceipt).where(FabricReceipt.factory_id == source.FACTORY, FabricReceipt.request_id == str(payload.request_id)))
    if previous:
        if previous.request_hash != request_hash:
            raise HTTPException(409, "这个收料请求已用于其他内容或账号，请查询入库记录核对")
        result = receipt_data(db, previous)
        if _commit:
            db.rollback()
        return result
    line = db.scalar(select(FabricProcurementLine).where(FabricProcurementLine.id == line_id, FabricProcurementLine.factory_id == source.FACTORY).execution_options(populate_existing=True))
    if not line or line.status == "WITHDRAWN":
        raise HTTPException(404, "找不到有效的采购来源，请重新查询")
    if line.revision != payload.expected_source_revision:
        raise HTTPException(409, "采购来源已变化，请重新查看后登记入库")
    facts = json.loads(line.payload_json)
    customer = receipt_customer(facts.get('customer_name'), payload.customer_name)
    context = receipt_context(db, source_ids=[line_id]).get(line_id)
    progress = receipt_progress(facts, context)
    if payload.expected_receipt_count != progress["receipt_count"] or progress["receipt_identity_review_required"]:
        raise HTTPException(409, "收料次数或来源物料、单位、供应商已变化，请重新核对入库记录")
    if progress["reduced_below_quota"]:
        raise HTTPException(422, "订货量低于已占计价额度，请先处理异常")
    if progress["receipt_quantity_conflict"]:
        raise HTTPException(422, "来源数量回退、订单数量变化或历史先后冲突，请负责人核对起始待收量")
    prior = valid_reference(progress["prior_received_quantity"])
    if payload.prior_received_quantity is not None and (prior is None or quantity(payload.prior_received_quantity, "导入已回参考", True) != prior):
        raise HTTPException(409, "追货参考由导入数据确定，请刷新来源后登记")
    if payload.receipt_date > business_now().date():
        raise HTTPException(422, "实际收货日期不能晚于今天")
    from app.services.fabric_periods import intake
    month = intake(db, payload.receipt_date.isoformat())
    if payload.accounting_month is not None and payload.accounting_month != month:
        raise HTTPException(422, f"实际收货日期对应 {month} 账期，请刷新后核对")
    if not payload.delivery_reference.strip():
        raise HTTPException(422, "请填写送货单号或手工收料依据编号")
    reference = payload.delivery_reference.strip()
    from app.services.material_handover_procurement import guard_manual_delivery
    from app.services.fabric_receipt_corrections import PREFIX, same_reference_receipts, reversal_rows
    same_notes = same_reference_receipts(db, reference, line_id)
    reversed_originals = reversal_rows(db)
    active_notes = any(receipt.id not in reversed_originals for receipt in same_notes)
    if payload.material_category != 'FABRIC':
        from app.services.fabric_manual_receipts import guard_same_receipt
        guard_same_receipt(db, reference, facts, payload.receipt_date.isoformat())
        if active_notes:
            raise HTTPException(409, "该来源的这张送货依据已入库，请查看入库记录；同单分仓位在一次收料中填写")
    # A previous immutable row can still occupy the storage key after its
    # displayed reference was corrected. Give the new receipt its own key.
    occupied = db.scalar(select(FabricReceipt.id).where(FabricReceipt.factory_id == source.FACTORY,
        FabricReceipt.source_line_id == line_id, FabricReceipt.delivery_reference == reference))
    storage_reference = ('reposted:' + str(payload.request_id)) if same_notes or occupied else reference
    batches, totals, delivered, shortage, master_references = prepare_receipt(db, facts, payload)
    if payload.material_category == 'FABRIC':
        from app.services.fabric_receipt_roll_check import guard
        reentered = guard(db, reference, facts, batches, payload.receipt_date.isoformat(),
                          supplier_id=(master_references.get('supplier') or {}).get('id', ''),
                          source_line_id=line_id, check=_roll_check)
        replaced_ids = [identifier.removeprefix(PREFIX) for identifier in reentered if identifier.startswith(PREFIX)]
    else:
        if same_notes and payload.receipt_date.isoformat() < max(reversed_originals[receipt.id].business_date for receipt in same_notes):
            raise HTTPException(422, '更正重收日期不能早于原单冲销日期，请保留原期间记录')
        replaced_ids = [receipt.id for receipt in same_notes]
    guard_manual_delivery(db, reference, facts['material_code'], facts['unit'], facts['supplier'], source_id=line_id)
    total = totals['accepted_quantity']
    if total == 0 and not any(check['name'] == 'ck_fabric_receipt_quantity' and '>=' in check['sqltext']
            for check in inspect(db.connection()).get_check_constraints('fabric_receipts')):
        raise HTTPException(503, '零入库差异单需要数据库迁移 20261023_0176，请先备份并升级')
    pricing = intake_pricing(total, facts, body, context, line.revision)
    remaining = valid_reference(progress["warehouse_outstanding_quantity"])
    if remaining is not None and total > remaining and not payload.difference_reason.strip():
        raise HTTPException(422, "本次实收超过待收数量，请填写超收说明")
    now = business_now().isoformat()
    frozen_body = {k: v for k, v in body.items() if k not in {"request_id", "factory_id", "confirmed", "batches", "expected_source_revision", "expected_receipt_count"}}
    if _batch_metadata:
        frozen_body.update(_batch_metadata)
    frozen_body.update(delivery_reference=reference, prior_received_quantity=decimal_text(prior), accounting_month=month,
        starting_chase_quantity=progress["starting_chase_quantity"], chase_resolution=progress["chase_resolution"], master_references=master_references)
    frozen_body['customer_name'] = customer
    if replaced_ids:
        frozen_body['replaces_receipt_ids'] = replaced_ids
    frozen_body.update(pricing)
    frozen_body["order_basis"] = quota_evidence(facts, line.revision,
        number(progress["quota_occupied_quantity"]) or Decimal(0), total, pricing)
    frozen_body["order_basis"].update(history_estimated=progress["quota_history_estimated"], prior_delivery_reference=decimal_text(prior))
    from app.services.fabric_rolls import frozen_segments
    valuation = frozen_segments(total, frozen_body["order_basis"])
    if valuation:
        frozen_body["valuation_segments"] = valuation
    if valuation and Decimal(valuation["free_quantity"]) and pricing.get("price_basis") and facts.get("source_type") != "CUSTOMER":
        from app.services.fabric_receipt_pricing import evidence as price_evidence
        frozen_body.update(price_evidence(Decimal(valuation["priced_quantity"]), facts["unit"], pricing))
        frozen_body["price_basis"] = "按本次冻结的计价段入账，超订段免费"
        frozen_body.update(memo_unit_price=pricing['unit_price'], memo_price_unit=pricing['price_unit'], memo_currency=pricing['currency'])
    frozen_body.update({field: decimal_text(value) for field, value in totals.items()})
    frozen_body.update(delivered_quantity=decimal_text(delivered), shortage_quantity=shortage, receipt_lines=[])
    from app.services.fabric_receipt_packaging import freeze
    if packaging := freeze(payload.packaging, payload.material_category, facts['unit'], batches):
        frozen_body['packaging'] = packaging
    if context and context.get("chase_reference"):
        frozen_body["chase_reference"] = context["chase_reference"]
    receipt = FabricReceipt(id=uuid4().hex, factory_id=source.FACTORY, source_line_id=line_id, source_revision=line.revision,
        request_id=str(payload.request_id), request_hash=request_hash, delivery_reference=storage_reference,
        receipt_date=payload.receipt_date.isoformat(), accounting_month=month, quantity=decimal_text(total),
        unit=facts["unit"], prior_received_quantity=decimal_text(prior) if prior is not None else "0", baseline_known=prior is not None,
        source_json=dump(facts), payload_json=dump(frozen_body),
        actor_id=actor.id, actor_name=actor.display_name, occurred_at=now)
    db.add(receipt)
    db.flush()
    movements = []
    frozen_body["batch_locations"] = {}
    priced_remaining = Decimal(valuation["priced_quantity"]) if valuation else None
    for item in batches:
        evidence = line_evidence(item, payload.material_category, facts['unit'], shortage)
        frozen_body['receipt_lines'].append(evidence)
        if Decimal(item['quantity']) == 0:
            continue
        batch = FabricStockBatch(id=uuid4().hex, factory_id=source.FACTORY, receipt_id=receipt.id,
            material_category=payload.material_category, quality_status="PENDING_INSPECTION", **{k: item[k] for k in ('location', 'dye_lot', 'roll_no')})
        evidence['batch_id'] = batch.id
        if payload.material_category == "FABRIC" and item["roll_no"]:
            evidence["physical_roll"] = True
        if priced_remaining is not None:
            from app.services.fabric_rolls import segments
            rolled = Decimal(item["quantity"])
            priced = min(priced_remaining, rolled)
            evidence["valuation_segments"] = segments(priced, rolled - priced)
            priced_remaining -= priced
        frozen_body["batch_locations"][batch.id] = item["location_record"]
        db.add(batch)
        movements.append(FabricInventoryMovement(id=uuid4().hex, factory_id=source.FACTORY, receipt_id=receipt.id,
            batch_id=batch.id, kind="RECEIPT", quantity=item["quantity"]))
    from app.services import fabric_spool_flow
    fabric_spool_flow.receive(db, actor, receipt, facts, frozen_body, payload.material_category)
    receipt.payload_json = dump(frozen_body)
    if remaining is not None and total > remaining:
        from app.services.fabric_reasons import record
        record(db, 'batch' if _batch_metadata else 'single', 'FR-' + receipt.id, receipt.receipt_date,
               actor, payload.difference_reason, reference=reference, material=facts.get('material_name', ''),
               quantity=receipt.quantity, unit=receipt.unit)
    db.flush()
    db.add_all(movements)
    state.revision += 1
    db.flush()
    result = receipt_data(db, receipt)
    if _roll_check is not None and payload.material_category == 'FABRIC':
        _roll_check.remember_purchase(result)
    if _commit:
        db.commit()
    return result


def receive_many(db, actor, payload):
    """One factory lock and transaction for all sources; retries bind the whole request."""
    from app.schemas.fabric_receiving import ReceiveSourceRequest
    ensure_schema(db)
    ids = [item.source_line_id for item in payload.items]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "所选采购明细重复，请合并为一项收料")
    if sum(len(item.batches) for item in payload.items) > 500:
        raise HTTPException(422, "一次最多登记 500 项实物明细，请分批收料")
    batch_id = str(payload.request_id)
    batch_body = receipt_request_body(payload)
    for item in batch_body["items"]:
        for part in item["batches"]:
            if not part.get("location_id"):
                part.pop("location_id", None)
    batch_hash = digest([actor.id, batch_body])
    child_ids = [str(uuid5(payload.request_id, line_id)) for line_id in ids]
    try:
        state = source.lock_factory(db)
        candidates = db.scalars(select(FabricReceipt).where(FabricReceipt.factory_id == source.FACTORY,
            or_(*(FabricReceipt.payload_json.contains(identity) for identity in [batch_id, *child_ids])))).all()
        previous = [row for row in candidates if json.loads(row.payload_json).get("batch_request_id") == batch_id]
        if previous:
            if len(previous) != len(ids) or {row.source_line_id for row in previous} != set(ids) or any(
                json.loads(row.payload_json).get("batch_request_hash") != batch_hash for row in previous
            ):
                raise HTTPException(409, "这个批量收料请求已用于其他内容或账号，请查询入库记录核对")
            by_source = {row.source_line_id: row for row in previous}
            result = {"request_id": batch_id, "receipts": [receipt_data(db, by_source[line_id]) for line_id in ids]}
            db.rollback()
            return result
        if any(json.loads(row.payload_json).get("batch_request_id") in child_ids for row in candidates):
            raise HTTPException(409, "批量明细编号已用于其他入库请求，请先查询记录核对")
        if db.scalar(select(FabricReceipt.id).where(FabricReceipt.factory_id == source.FACTORY,
            FabricReceipt.request_id.in_([batch_id, *child_ids]))):
            raise HTTPException(409, "该请求编号已登记入库，请先查询记录核对")
        receipts = []
        roll_check = None
        if any(item.material_category == 'FABRIC' for item in payload.items):
            from app.services.fabric_receipt_roll_check import RollCheck
            # Share one view of the original rolls under the factory lock. Each
            # posted child adds its own rolls before the next child is validated.
            roll_check = RollCheck(db, payload.delivery_reference.strip(), batch_source_ids=ids)
        common = payload.model_dump(exclude={"items", "request_id"})
        for item, child_id in zip(payload.items, child_ids):
            entry = ReceiveSourceRequest(**common, request_id=child_id,
                **item.model_dump(exclude={"source_line_id"}))
            receipts.append(receive(db, actor, item.source_line_id, entry, _state=state, _roll_check=roll_check, _commit=False,
                _batch_metadata={"batch_request_id": batch_id, "batch_request_hash": batch_hash, "batch_source_ids": ids}))
        db.commit()
        return {"request_id": batch_id, "receipts": receipts}
    except Exception:
        db.rollback()
        raise


def list_receipts(db, search="", offset=0, limit=50, *, supplier="", category="", receipt_from="", receipt_to="", state="", sort="RECEIPT_DESC"):
    ensure_schema(db)
    needle = search.strip().casefold()
    records = db.scalars(select(FabricReceipt).where(FabricReceipt.factory_id == source.FACTORY).order_by(FabricReceipt.receipt_date.desc(), FabricReceipt.occurred_at.desc(), FabricReceipt.id))
    from app.services.fabric_receipt_corrections import display_reference, reversal_rows
    from app.services.fabric_receipt_metadata import ReceiptMetadata, events
    metadata = ReceiptMetadata(events(db))
    reversals = reversal_rows(db)
    items, suppliers = [], set()
    for record in records:
        facts, payload = json.loads(record.source_json), json.loads(record.payload_json)
        name = facts.get("supplier") or ""
        if name:
            suppliers.add(name)
        if supplier and name != supplier:
            continue
        if category and payload.get("material_category") != category:
            continue
        if receipt_from and record.receipt_date < receipt_from or receipt_to and record.receipt_date > receipt_to:
            continue
        if state == "ACTIVE" and record.id in reversals or state == "REVERSED" and record.id not in reversals:
            continue
        identifiers = metadata.headers.get(record.id, {})
        if needle and needle not in (record.source_json + identifiers.get('delivery_reference', display_reference(record))
                                    + identifiers.get('note', payload.get('note', '')) + record.id + record.actor_name).casefold():
            continue
        items.append((record, name))
    # Stable secondary order keeps equal dates/suppliers consistent between pages.
    if sort == "RECEIPT_ASC":
        items.sort(key=lambda item: item[0].receipt_date)
    elif sort == "RECORDED_DESC":
        items.sort(key=lambda item: item[0].occurred_at, reverse=True)
    elif sort == "SUPPLIER":
        items.sort(key=lambda item: item[1].casefold())
    from app.services import fabric_periods
    periods = fabric_periods.load(db)
    return {"total": len(items), "offset": offset, "limit": limit, "options": {"suppliers": sorted(suppliers, key=str.casefold)},
        "items": [metadata.receipt(receipt_data(db, record, reversals=reversals, periods=periods)) for record, _ in items[offset:offset+limit]]}


def list_stock(db, search="", offset=0, limit=50):
    ensure_schema(db)
    from app.services import fabric_periods
    periods = fabric_periods.load(db)
    from app.services.fabric_receipt_metadata import ReceiptMetadata, events
    metadata = ReceiptMetadata(events(db))
    rows = db.execute(select(FabricStockBatch, FabricReceipt, FabricInventoryMovement).join(FabricReceipt,
        FabricReceipt.id == FabricStockBatch.receipt_id).join(FabricInventoryMovement, FabricInventoryMovement.batch_id == FabricStockBatch.id)
        .where(FabricStockBatch.factory_id == source.FACTORY).order_by(FabricReceipt.receipt_date.desc(), FabricStockBatch.id))
    items, needle = [], search.strip().casefold()
    for batch, receipt, movement in rows:
        facts = json.loads(receipt.source_json)
        item = {"id": batch.id, "receipt_id": receipt.id, "movement_id": movement.id, "kind": movement.kind,
            "source_line_id": receipt.source_line_id, "facts": facts, "quantity": movement.quantity, "unit": receipt.unit,
            "location": batch.location, "dye_lot": batch.dye_lot, "roll_no": batch.roll_no, "material_category": batch.material_category,
            "quality_status": batch.quality_status, "receipt_date": receipt.receipt_date,
            "accounting_month": periods.date_month(receipt.receipt_date, 'RECEIPT'),
            "delivery_reference": json.loads(receipt.payload_json).get('delivery_reference', receipt.delivery_reference), "actor_name": receipt.actor_name, "occurred_at": receipt.occurred_at}
        item = metadata.batch({**item, **metadata.headers.get(receipt.id, {})})
        if not needle or needle in dump(item).casefold():
            items.append(item)
    # Deliberately no total across different materials/units and no inferred opening balance.
    return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset+limit]}


def guard_source_withdrawal(db, line_ids):
    from app.services.material_handover_procurement import guard_withdrawal
    guard_withdrawal(db, line_ids)
    if "fabric_receipts" in inspect(db.get_bind()).get_table_names() and line_ids and db.scalar(select(FabricReceipt.id).where(FabricReceipt.factory_id == source.FACTORY,
        FabricReceipt.source_line_id.in_(line_ids)).limit(1)):
        raise HTTPException(409, "本次导入涉及已登记入库的来源，不能撤销；请保留来源和入库证据后另行更正")
    from app.services.fabric_master import ready
    if ready(db) and line_ids and db.scalar(select(FabricChaseResolution.id).where(FabricChaseResolution.factory_id == source.FACTORY,
        FabricChaseResolution.source_line_id.in_(line_ids)).limit(1)):
        raise HTTPException(409, "本次导入涉及已确认起始待收量的来源，不能撤销；请保留核对证据后另行更正")


def resolve_chase(db, actor, line_id, payload):
    ensure_schema(db)
    from app.services.fabric_master import ensure_schema as ensure_master
    ensure_master(db)
    request_hash = digest([actor.id, line_id, payload.model_dump(mode="json")])
    state = source.lock_factory(db)
    previous = db.scalar(select(FabricChaseResolution).where(FabricChaseResolution.factory_id == source.FACTORY, FabricChaseResolution.request_id == str(payload.request_id)))
    if previous:
        if previous.request_hash != request_hash:
            raise HTTPException(409, "该核对请求已用于其他内容或账号")
        db.rollback()
        return {"id": previous.id, "revision": previous.revision, "starting_quantity": previous.starting_quantity, "stock_posted": False}
    line = db.scalar(select(FabricProcurementLine).where(FabricProcurementLine.id == line_id, FabricProcurementLine.factory_id == source.FACTORY))
    if not line or line.status == "WITHDRAWN":
        raise HTTPException(404, "找不到有效采购来源")
    facts = json.loads(line.payload_json)
    context = receipt_context(db).get(line_id, {})
    progress = receipt_progress(facts, context)
    resolution_revision = (context.get("resolution") or {}).get("revision", 0)
    if line.revision != payload.expected_source_revision or progress["receipt_count"] != payload.expected_receipt_count or resolution_revision != payload.expected_resolution_revision:
        raise HTTPException(409, "来源、收料次数或追货核对已变化，请刷新后核对")
    if progress["receipt_identity_review_required"]:
        raise HTTPException(409, "来源身份或单位已变化，不能用数量核对消除身份差异")
    if not payload.confirmed_start or not payload.evidence.strip():
        raise HTTPException(422, "请说明依据并确认填的是本系统首次入库之前的起始待收量")
    amount = quantity(payload.starting_quantity, "起始待收数量", True)
    ordered = quantity(facts.get("ordered_quantity"), "来源订单数量", True)
    if amount > ordered:
        raise HTTPException(422, "起始待收量不能超过当前订单数量，请先核对采购来源")
    cutoff = {"first_receipt_id": context.get("first_receipt_id"), "receipt_count_at_confirmation": progress["receipt_count"],
              "warehouse_received_at_confirmation": progress["warehouse_received_quantity"], "before_all_system_receipts": True}
    resolution = FabricChaseResolution(id=uuid4().hex, factory_id=source.FACTORY, source_line_id=line_id, revision=resolution_revision + 1,
        request_id=str(payload.request_id), request_hash=request_hash, starting_quantity=decimal_text(amount), source_json=dump(facts),
        evidence=payload.evidence.strip(), cutoff_json=dump(cutoff), actor_id=actor.id, actor_name=actor.display_name, occurred_at=business_now().isoformat())
    db.add(resolution)
    line.revision += 1
    state.revision += 1
    db.commit()
    return {"id": resolution.id, "revision": resolution.revision, "starting_quantity": resolution.starting_quantity, "stock_posted": False}
