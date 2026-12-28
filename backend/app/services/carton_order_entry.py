"""Create procurement orders and validate their materials, quantities and ownership."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonAuditEvent, CartonOrder, CartonOrderLine
from app.schemas.carton_procurement import CartonOrderCreate, CartonOrderOut, derive_carton_plan_due_date
from app.services import carton_master as master_data
from app.services.auth import AuthContext
from app.services.carton_procurement_customers import get_active_customer, order_supplier
from app.services.carton_procurement_shared import (
    _new_number, normalize_currency, quantity, require_carton_factory,
)
from app.services.carton_quantity import (
    requirements as paper_requirements, rule as paper_rule, rule_data, rule_json, validate_carton_parents,
)
from app.services.carton_schedule_tracking import customer_key


def _input_required(payload, line, *, allow_zero=False):
    if payload.quantity_basis == "EXPLICIT":
        if paper_rule(line) is not None:
            raise HTTPException(422, "直接填写需求的订单不能同时指定自动计算规则")
        if line.required_quantity is None or line.required_quantity < 0 or (line.required_quantity == 0 and not allow_zero):
            raise HTTPException(422, "直接填写需求时，每行纸品需求数量必须大于 0")
        return quantity(line.required_quantity)
    if payload.product_order_quantity is None:
        raise HTTPException(422, "按装箱数计算需求必须填写产品订单数量和每箱个数")
    if not line.paper_quality or not line.specification:
        raise HTTPException(422, "请补全纸质和规格")
    papers = getattr(payload, "lines", [line])
    result = quantity(paper_requirements(payload.product_order_quantity, papers)[next(i for i, value in enumerate(papers) if value is line)])
    if result == 0 and not allow_zero:
        raise HTTPException(422, "新建订单的每行纸品需求数量必须大于 0")
    return result


def _require_receipt_material(line):
    if not line.paper_quality.strip() or not line.specification.strip() or not line.unit.strip():
        raise HTTPException(422, f"{line.contract_no} / {line.packaging_type}：入库前请补齐纸质、规格和单位")


def _require_order_complete(db, order, *, require_dimensions=True, allow_zero=False):
    lines = _order_lines(db, order.id)
    if not lines or any(not line.paper_quality.strip() or not line.specification.strip() or not line.unit.strip() for line in lines):
        raise HTTPException(422, "订单纸质、规格或单位尚未完善，请先修改订单")
    if order.quantity_basis == "CALCULATED" and order.status in {"DRAFT", "CONFIRMED"}:
        validate_carton_parents(lines)
    if require_dimensions:
        from app.services.carton_material_identity import dimension_unit
        for index, line in enumerate(lines, 1):
            declared, embedded = dimension_unit(line.dimension_unit), dimension_unit(line.specification)
            if not (declared or embedded):
                raise HTTPException(422, f"第 {index} 条纸品未明确尺寸单位，请标注厘米（cm）、英寸（inch）或毫米（mm）后再下单")
            if declared and embedded and declared != embedded:
                raise HTTPException(422, f"第 {index} 条纸品原规格与尺寸单位冲突，请先核对")
    if not allow_zero and not any(line.required_quantity > 0 for line in lines):
        raise HTTPException(422, "订单没有可执行的纸品需求")
    if order.quantity_basis == "CALCULATED" and (order.product_order_quantity is None or any(line.usage_quantity is None and not (paper_rule(line) and paper_rule(line).mode == "PER_CARTON") for line in lines)):
        raise HTTPException(422, "按装箱数计算的订单缺少数量依据")


def _set_manual_quantity(line, value):
    data = rule_data(line) or {"mode": "PACKING"}
    data["manual_quantity"] = str(value)
    line.quantity_rule_json = json.dumps(data, sort_keys=True)


def _apply_manual_targets(lines, targets, products):
    # Mark changed totals first, then keep explicitly retained child quantities
    # from drifting after a parent carton total was manually adjusted.
    for line in lines:
        if line.required_quantity != targets[line.id]:
            _set_manual_quantity(line, targets[line.id])
    for line, expected in zip(lines, paper_requirements(products, lines)):
        if expected != targets[line.id]:
            _set_manual_quantity(line, targets[line.id])


def _explicit_targets(order, lines, targets, *, append):
    target = {item.order_line_id: quantity(item.required_quantity) for item in targets}
    if len(target) != len(targets) or set(target) != {line.id for line in lines}:
        raise HTTPException(422, "直接填写需求的订单必须逐行提供全部纸品的目标需求，不能重复或遗漏")
    deltas = [target[line.id] - line.required_quantity for line in lines]
    if append and (any(delta < 0 for delta in deltas) or not any(delta > 0 for delta in deltas)):
        raise HTTPException(422, "追加须至少增加一种纸品，其他纸品需求不得减少")
    if not append and (any(delta > 0 for delta in deltas) or not any(delta < 0 for delta in deltas)):
        raise HTTPException(422, "减单须至少减少一种纸品，其他纸品需求不得增加")
    return target


def _validate_customer_po_identity(db, factory, customer, contract, item, customer_po, exclude_id=""):
    # Legacy blank-PO orders remain valid. A supplied PO disambiguates otherwise identical demand.
    if not customer_po:
        return
    candidates = db.scalars(select(CartonOrder).where(CartonOrder.factory_id == factory,
        CartonOrder.order_kind == "REGULAR", CartonOrder.customer_code == customer, CartonOrder.status != "CANCELLED",
        CartonOrder.deleted_at.is_(None),
        CartonOrder.id != exclude_id)).all()
    key = tuple(value.strip().casefold() for value in (contract, item, customer_po))
    if any(tuple(value.strip().casefold() for value in (o.contract_no, o.item_no, o.customer_po)) == key for o in candidates):
        raise HTTPException(409, "同客户、合同号、货号及客户 PO 的订单已存在，请核对或在原单追加")


def _paper_weight_key(line, *, normalize_specification=False):
    get = line.get if isinstance(line, dict) else lambda key: getattr(line, key, None)
    specification = str(get("specification") or "").strip()
    if normalize_specification:
        from app.services.carton_material_identity import normalize_order_specification
        specification = normalize_order_specification(specification, "", require_box_height=False)
    return (*(str(get(key) or "").strip() for key in ("packaging_type", "paper_quality")), specification,
            *(str(get(key) or "").strip() for key in ("dimension_unit", "unit")),
        str(Decimal(str(get("usage_quantity"))).normalize()) if get("usage_quantity") is not None else "",)


def _merge_paper_weights(lines, sources, *, preserve_positions=False, normalize_specification=False):
    """Inherit omitted paper settings from an explicitly selected source or saved order."""
    from app.schemas.carton_procurement import CartonOrderLineCreate
    grouped = {}
    same_paper = {}
    for source in sources:
        key = _paper_weight_key(source, normalize_specification=normalize_specification)
        grouped.setdefault(key, []).append(source)
        same_paper.setdefault(key[:-1], []).append(source)
    merged = []
    for index, line in enumerate(lines, 1):
        key = _paper_weight_key(line, normalize_specification=normalize_specification)
        matches = grouped.get(key, [])
        # Order edits already identify persisted line slots by position. Keep
        # their snapshots even when two papers share the same material key.
        if preserve_positions and index <= len(sources) and _paper_weight_key(sources[index - 1]) == key:
            matches = [sources[index - 1]]
        defaults = {}
        # A schedule can override products per carton without changing the physical paper.
        note_matches = matches or same_paper.get(key[:-1], [])
        if line.process_note is None and len(note_matches) == 1:
            source = note_matches[0]
            defaults["process_note"] = (source.get("process_note") if isinstance(source, dict) else source.process_note) or ""
        if len(matches) == 1:
            source = matches[0]
            for field in ("net_weight_kg", "gross_weight_kg", "quantity_rule"):
                if field not in line.model_fields_set:
                    defaults[field] = source.get(field) if isinstance(source, dict) else getattr(source, field)
        try:
            merged.append(CartonOrderLineCreate.model_validate({**line.model_dump(), **defaults}))
        except ValueError as exc:
            raise HTTPException(422, f"第 {index} 条纸品重量无效：毛重不能小于净重，请核对所选包装资料") from exc
    return merged


def create_order(
    db: Session,
    payload: CartonOrderCreate,
    user: AuthContext,
    *,
    order_no: str | None = None,
    commit: bool = True,
    audit_event: str = "ORDER_CREATED",
    normalize_new_specifications: bool = False,
) -> CartonOrder:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text, uuid4,
    )
    from app.services.carton_schedule_order_actions import _schedule_source_for_order

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    payload.customer_code = payload.customer_code.strip().upper()
    ensure_customer_operation(db, user, factory_id, payload.customer_code)
    schedule_source = _schedule_source_for_order(db, factory_id, payload)
    regular = payload.order_kind == "REGULAR"
    if normalize_new_specifications:
        from app.services.carton_material_identity import normalize_order_specification
        for index, line in enumerate(payload.lines, 1):
            try:
                line.specification = normalize_order_specification(
                    line.specification, line.packaging_type,
                    require_box_height=regular, allow_empty=payload.quantity_basis == "EXPLICIT",
                )
            except ValueError as error:
                raise HTTPException(422, f"第 {index} 条纸品：{error}") from error
    if not regular and (schedule_source or payload.master_config_id):
        raise HTTPException(422, "排期及货号配置仅可用于正单")
    rules = (master_data.validate_order(db, factory_id, payload.customer_code, payload.contract_no, payload.item_no,
        customer_po=payload.customer_po, config_id=payload.master_config_id, config_revision=payload.master_config_revision)
        if regular else master_data.due_rules(db, factory_id, payload.customer_code))
    # Source validation holds the factory lock and checks current ownership. Distinct
    # SO demands may legitimately share the same actual P/O#.
    if regular and not schedule_source:
        _validate_customer_po_identity(db, factory_id, payload.customer_code, payload.contract_no, payload.item_no, payload.customer_po)
    planned = (derive_carton_plan_due_date(payload.order_date, payload.customer_due_date, rules["lead_days"])
               if payload.customer_due_date and payload.quantity_basis == "CALCULATED" and not payload.plan_date_manual
               else payload.due_date)
    if payload.master_config_id:
        from app.models.carton_master import CartonMasterRecord
        config = json.loads(db.get(CartonMasterRecord, payload.master_config_id).data_json)
        payload.lines = _merge_paper_weights(
            payload.lines, config.get("lines", []), normalize_specification=normalize_new_specifications,
        )
    customer = get_active_customer(db, factory_id, payload.customer_code) if payload.customer_code else None
    from app.services.carton_order_split import schedule_matches
    if regular and not schedule_source and schedule_matches(db, factory_id, {"schedule_customer_code": customer.customer_code,
            "contract_no": payload.contract_no, "item_no": payload.item_no, "customer_po": payload.customer_po}):
        raise HTTPException(409, "该合同货号已关联拆分采购，请核对原单拆分记录；增加需求请另行追加，勿重复下单")
    supplier = order_supplier(db, factory_id, payload.supplier_id, payload.order_kind)
    product_name = payload.product_name
    product_name_source = "submitted"
    if regular and not product_name:
        historical_product_name = db.scalar(
            select(CartonOrder.product_name)
            .where(
                CartonOrder.factory_id == factory_id,
                CartonOrder.order_kind == "REGULAR",
                CartonOrder.item_no == payload.item_no,
                CartonOrder.customer_code == customer.customer_code,
                CartonOrder.product_name != "",
            )
            .order_by(CartonOrder.created_at.desc())
            .limit(1)
        )
        if historical_product_name:
            product_name = historical_product_name
            product_name_source = "item_history"
    from app.services import carton_pack_completion as pack
    decision = pack.intent(db,user,factory_id,payload.item_no,product_name,payload.lines,payload.master_config_id,
                           payload.master_config_revision,payload.master_config_action,schedule_source) if regular and (pack.enabled(factory_id) or payload.master_config_action) and audit_event=="ORDER_CREATED" else None
    timestamp = now_text()
    order_id = f"CTO-{uuid4().hex}"
    if payload.workshop_id:
        master_data.workshop_snapshot(db, factory_id, payload.workshop_id)
    order = CartonOrder(
        id=order_id,
        factory_id=factory_id,
        order_no=order_no or (_new_number("CT") if regular else "SP-" + uuid4().hex[:16].upper()),
        order_kind=payload.order_kind,
        requester_name=payload.requester_name.strip() or ("" if regular or audit_event == "OPENING_PURCHASE_IMPORTED" else user.display_name),
        workshop_id=payload.workshop_id.strip(),
        customer_code=customer.customer_code if customer else "",
        customer_name=customer.customer_name if customer else "",
        supplier_id=supplier.id,
        supplier_name_snapshot=supplier.supplier_name,
        customer_po=payload.customer_po,
        contract_no=payload.contract_no,
        item_no=payload.item_no,
        product_name=product_name,
        net_weight_kg=payload.net_weight_kg,
        gross_weight_kg=payload.gross_weight_kg,
        quantity_basis=payload.quantity_basis,
        product_order_quantity=payload.product_order_quantity,
        order_date=payload.order_date,
        customer_due_date=payload.customer_due_date,
        safety_lead_days=rules["lead_days"],
        plan_date_manual=payload.plan_date_manual,
        master_config_id=payload.master_config_id,
        master_config_revision=payload.master_config_revision,
        due_date=planned,
        rush=payload.rush,
        rush_reason=payload.rush_reason if payload.rush else "",
        rush_at=timestamp if payload.rush else None,
        rush_by=user.id if payload.rush else None,
        status="CONFIRMED" if regular else "DRAFT",
        note=payload.note,
        revision=1,
        created_by=user.id,
        created_by_name=user.display_name,
        updated_by=user.id,
        updated_by_name=user.display_name,
        created_at=timestamp,
        updated_at=timestamp,
    )
    db.add(order)
    for index, line in enumerate(payload.lines, start=1):
        required_quantity = _input_required(payload, line)
        if required_quantity <= 0:
            raise HTTPException(status_code=422, detail=f"第 {index} 行计算后的需求数量必须大于 0")
        db.add(
            CartonOrderLine(
                id=f"CTL-{uuid4().hex}",
                factory_id=factory_id,
                order_id=order_id,
                line_no=index,
                customer_code=customer.customer_code if customer else "",
                contract_no=payload.contract_no,
                item_no=(line.item_no if line.item_no is not None and not regular else payload.item_no),
                packaging_type=line.packaging_type,
                paper_quality=line.paper_quality,
                specification=line.specification,
                dimension_unit=line.dimension_unit or "cm",
                usage_quantity=line.usage_quantity,
                quantity_rule_json=rule_json(line),
                net_weight_kg=line.net_weight_kg,
                gross_weight_kg=line.gross_weight_kg,
                required_quantity=required_quantity,
                unit=line.unit,
                unit_price=line.unit_price,
                currency=normalize_currency(line.currency),
                price_source=line.price_source,
                note=line.note,
                process_note=line.process_note or "",
            )
        )
    _audit(
        db,
        user,
        factory_id,
        audit_event,
        "carton_order",
        order_id,
        {
            "order_no": order.order_no,
            "line_count": len(payload.lines),
            "contract_no": payload.contract_no,
            "customer_po": payload.customer_po,
            "customer_code": order.customer_code,
            "customer_name": order.customer_name,
            "item_no": order.item_no,
            "product_name": order.product_name,
            "net_weight_kg": order.net_weight_kg,
            "gross_weight_kg": order.gross_weight_kg,
            "product_order_quantity": order.product_order_quantity,
            "quantity_basis": order.quantity_basis,
            "paper_demand": [{"packaging_type": line.packaging_type, "paper_quality": line.paper_quality, "specification": line.specification, "unit": line.unit, "net_weight_kg": str(line.net_weight_kg) if line.net_weight_kg is not None else None, "gross_weight_kg": str(line.gross_weight_kg) if line.gross_weight_kg is not None else None, "required_quantity": str(_input_required(payload, line)), "usage_quantity": str(line.usage_quantity) if line.usage_quantity is not None else None, "quantity_rule": rule_data(line)} for line in payload.lines],
            "status": order.status, "order_kind": order.order_kind,
            "product_name_source": product_name_source,
        },
    )
    if decision: pack.record_intent(db,user,order,decision)
    if schedule_source:
        _audit(db, user, factory_id, "SCHEDULE_ORDER_LINKED", "schedule_order_link", str(schedule_source["schedule_identity"]), {
            **payload.schedule_source.model_dump(),
            "order_id": order.id, "order_no": order.order_no,
            "customer": customer_key(schedule_source), "customer_code": order.customer_code,
            "contract_no": order.contract_no, "item_no": order.item_no,
            "source_reference": schedule_source.get("source_reference"),
            "customer_po": order.customer_po, "po_semantics": "SOURCE_PO",
        })
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="纸箱订单编号冲突，请重试") from exc
    if commit:
        db.refresh(order)
    return order


def get_order_by_no(db: Session, factory_id: str, order_no: str, *, order_kind: str | None = None) -> CartonOrder:
    query = select(CartonOrder).where(CartonOrder.factory_id == factory_id,
        CartonOrder.order_no == order_no, CartonOrder.deleted_at.is_(None))
    if order_kind is not None:
        query = query.where(CartonOrder.order_kind == order_kind)
    order = db.scalar(query)
    if order is None:
        raise HTTPException(status_code=404, detail="纸箱订单不存在")
    return order


def get_regular_order_by_no(db, factory_id, order_no):
    return get_order_by_no(db, factory_id, order_no, order_kind="REGULAR")


def ensure_draft_editor(db, user, factory, *, order=None, kind=None):
    from app.services.carton_procurement import ensure_customer_operation
    from app.services.carton_special_requests import allowed
    if allowed(user, factory, "order_write"):
        return
    if not allowed(user, factory, "special_request_submit") or (order.order_kind if order else kind) not in {"SAMPLE", "WORKSHOP_MISC"}:
        raise HTTPException(403, "当前岗位仅可提报自己的样板或杂单草稿")
    if order and (order.created_by != user.id or order.status not in {"DRAFT", "CONFIRMED"}):
        raise HTTPException(403, "只可办理本人未锁定的样板或杂单草稿")
    if order:
        ensure_customer_operation(db, user, factory, order.customer_code)


def ensure_order_resources(db, user, order):
    """Native sample/miscellaneous detail uses the same scope as its ledger."""
    from app.services.carton_procurement import ensure_customer_operation

    if order.order_kind == "REGULAR":
        return
    from app.services.carton_special_requests import allowed, can_read_others
    if not can_read_others(user, order.factory_id) and not allowed(user, order.factory_id, "order_adjust"):
        if not (allowed(user, order.factory_id, "read") or allowed(user, order.factory_id, "special_request_submit")):
            raise HTTPException(403, "没有本厂纸箱订单读取权限")
        if order.created_by != user.id or order.status not in {"DRAFT", "CONFIRMED"}:
            raise HTTPException(403, "只可查看本人未锁定的样板或杂单草稿")
    ensure_customer_operation(db, user, order.factory_id, order.customer_code)


def imported_demand_order_date(required_date):
    from app.services.carton_procurement import business_now

    today = business_now().date()
    if required_date < today:
        raise HTTPException(422, "需用日期早于本次下单日，请核实并补正本单计划交期")
    return today.isoformat()


def create_imported_demand(db, user, demand):
    from app.services.carton_procurement import create_order

    ensure_draft_editor(db, user, demand.factory_id, kind=demand.kind)
    if demand.kind not in {"SAMPLE", "WORKSHOP_MISC"}:
        raise HTTPException(422, "仅可提报样板或杂单")
    customer = get_active_customer(db, demand.factory_id, demand.customer_code) if demand.customer_code else None
    item_nos = {paper.item_no for paper in demand.lines if paper.item_no}
    body = CartonOrderCreate(factory_id=demand.factory_id, order_kind=demand.kind, quantity_basis="EXPLICIT",
        customer_code=customer.customer_code if customer else "", customer_name=customer.customer_name if customer else "",
        requester_name=demand.requester_name, workshop_id=demand.workshop_id, product_name=demand.title,
        item_no=next(iter(item_nos)) if len(item_nos) == 1 else "", note=demand.purpose, order_date=imported_demand_order_date(demand.required_date),
        due_date=demand.required_date.isoformat(), lines=[dict(item_no=item.item_no, packaging_type=item.packaging_type,
            paper_quality=item.paper_quality, specification=item.specification, dimension_unit=item.dimension_unit,
            required_quantity=item.quantity, unit=item.unit) for item in demand.lines])
    return create_order(db, body, user, commit=False)


def authorize_import_result(db, user, factory, identifier):
    from app.services.carton_procurement import ensure_customer_operation

    order = db.get(CartonOrder, identifier)
    if order and order.factory_id == factory and not order.deleted_at:
        ensure_draft_editor(db, user, factory, order=order)
        ensure_customer_operation(db, user, factory, order.customer_code)
    else:
        from app.services.carton_special_requests import access
        access(db, user, factory, identifier)


def _order_submission_event_id(factory_id, user_id, request_id):
    scope = json.dumps([factory_id, user_id, request_id], separators=(",", ":"))
    return f"CAE-OCR-{hashlib.sha256(scope.encode()).hexdigest()}"


def submitted_schedule_order(db: Session, factory: str, request_id: str, user: AuthContext):
    from app.services.carton_order_ledger import order_out
    from app.services.carton_procurement import ensure_customer_operation, lock_transaction

    factory = require_carton_factory(factory)
    ensure_draft_editor(db, user, factory, kind="REGULAR")
    # Wait behind an in-flight create before interpreting an absent audit row.
    lock_transaction(db, "carton-inventory", factory)
    event_id = _order_submission_event_id(factory, user.id, request_id)
    event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if event is None:
        return None
    order = db.get(CartonOrder, event.entity_id)
    if order is None or order.factory_id != factory:
        raise HTTPException(409, "原采购资料无法核实，请查台账历史。")
    ensure_customer_operation(db, user, factory, order.customer_code)
    ensure_draft_editor(db, user, factory, order=order)
    if order.deleted_at is not None:
        raise HTTPException(410, "原提交生成的采购单已删除，可查台账历史并放弃本机草稿。")
    return order_out(db, order)


def create_order_response(db: Session, payload: CartonOrderCreate, user: AuthContext) -> CartonOrderOut:
    """Keep a durable response for a single browser submission, including blank PO orders."""
    from app.services.carton_order_ledger import order_out
    from app.services.carton_procurement import (
        _lock_receipt_factory, create_order, ensure_customer_operation,
    )

    if payload.request_id is None:
        return order_out(db, create_order(db, payload, user, normalize_new_specifications=True))
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    ensure_customer_operation(db, user, factory_id, payload.customer_code.strip().upper())
    event_id = _order_submission_event_id(factory_id, user.id, payload.request_id)

    def canonical(value):
        if isinstance(value, Decimal):
            return str(value.normalize())
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return value

    body = canonical(payload.model_dump(exclude={"request_id"}))
    if body.get("master_config_action") is None: body.pop("master_config_action",None)
    # Preserve the pre-unification fingerprint for unchanged regular requests.
    if body["order_kind"] == "REGULAR":
        del body["order_kind"]
    for key in ("requester_name", "workshop_id"):
        if not body[key]:
            del body[key]
    for line in body["lines"]:
        if line["item_no"] is None:
            del line["item_no"]
        if line["process_note"] is None:
            del line["process_note"]
    body["customer_code"] = payload.customer_code.strip().upper()
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous is not None:
        evidence = json.loads(previous.detail_json).get("request", {})
        if evidence.get("fingerprint") != fingerprint:
            raise HTTPException(409, "本次提交标识已用于不同的订单内容，请核对原订单结果")
        order = db.get(CartonOrder, previous.entity_id)
        if order is None or order.factory_id != factory_id or order.deleted_at is not None:
            raise HTTPException(409, "本次提交的原订单已删除，请核对历史记录后重新新建")
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        ensure_draft_editor(db, user, factory_id, order=order)
        result = CartonOrderOut.model_validate(evidence["result"])
        db.commit()
        return result
    if payload.order_kind != "REGULAR":
        from app.services.carton_special_requests import replay_id
        archived = db.scalar(select(CartonAuditEvent.id).where(CartonAuditEvent.id == replay_id(user, payload),
            CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.entity_type == "carton_special_request"))
        if archived:
            raise HTTPException(409, "此提交标识已有历史纸品单据，请先核对原记录")
    try:
        order = create_order(db, payload, user, commit=False, normalize_new_specifications=True)
        result = order_out(db, order)
        event = db.scalar(select(CartonAuditEvent).where(
            CartonAuditEvent.entity_id == order.id, CartonAuditEvent.event_type == "ORDER_CREATED"))
        event.id = event_id
        detail = json.loads(event.detail_json)
        detail["request"] = {"fingerprint": fingerprint, "result": result.model_dump(mode="json")}
        event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def _order_lines(db: Session, order_id: str) -> list[CartonOrderLine]:
    return list(
        db.scalars(
            select(CartonOrderLine)
            .where(CartonOrderLine.order_id == order_id)
            .order_by(CartonOrderLine.line_no)
        ).all()
    )


def get_order_lines(db: Session, order_id: str) -> list[CartonOrderLine]:
    return _order_lines(db, order_id)
