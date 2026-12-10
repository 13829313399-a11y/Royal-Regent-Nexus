from __future__ import annotations
from app.services import carton_master as master_data
from app.services.carton_purchase_batches import new_purchase_batch, purchase_batch_out
from app.services.carton_replenishment import fulfilled_by_line, replenished_by_line, protected_by_line
from app.services.carton_schedule_inspection import PLACED_DATE_EXCEPTION_TITLE

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from app.services.carton_quantity import requirements as paper_requirements, rule_data, rule_json, rule as paper_rule
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from app.services.carton_dimensions import dimension_unit_for_display, specification_unit
from app.services.transaction_lock import lock_transaction
from app.core.time import business_now, business_today
from app.models.carton_supplier_settlement import CartonSupplierSettlement  # noqa: F401 - register additive schema
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonClosing,
    CartonCustomer,
    CartonException,
    CartonImportBatch,
    CartonInventoryMovement,
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
    CartonReceipt,
    CartonReceiptLine,
    CartonSupplier,
)
from app.schemas.carton_procurement import (
    CartonClosingGenerateRequest,
    CartonClosingOut,
    CartonClosingUnitQuantities,
    CartonPricingIssueOut,
    CartonClosingStatusRequest,
    CartonClosingUnlockRequest,
    CartonInventoryPriceConfirmRequest,
    CartonAuditEventOut,
    CartonCustomerCreate,
    CartonCustomerUpdate,
    CartonDashboardOut,
    CartonExceptionListOut,
    CartonExceptionOut,
    CartonExceptionUpdate,
    CartonImportBatchOut,
    CartonImportBatchUndoRequest,
    CartonHistoryOrderBulkDeleteRequest,
    CartonOrderBulkDeleteRequest,
    CartonInventoryBalanceOut,
    CartonInventoryBulkCreate,
    CartonInventoryFlowSummaryOut,
    CartonInventoryMovementCreate,
    CartonInventoryMovementOut,
    CartonInventoryReversalRequest,
    CartonInventoryRelocateRequest,
    CartonOrderAppendRequest,
    CartonOrderBulkCancelRequest,
    CartonOrderBulkSubmitRequest,
    CartonOrderCancelRequest,
    CartonOrderReturnRequest,
    CartonOrderStockReturnRequest,
    CartonOrderCreate,
    CartonOrderDatesRequest,
    CartonOrderRushRequest,
    CartonOrderLineOut,
    CartonOrderHistoryLineOut,
    CartonOrderHistorySuggestionOut,
    CartonOrderOut,
    CartonPurchaseOrderContextOut,
    CartonPurchaseOrderIssueOut,
    CartonOrderReduceRequest,
    CartonOrderSubmitRequest,
    CartonOrderUpdate,
    CartonReceiptConfirmRequest,
    CartonReceiptReverseRequest,
    CartonReceiptCreate,
    CartonReceiptLineOut,
    CartonReceiptOut,
    DEFAULT_CARTON_SAFETY_LEAD_DAYS,
    derive_carton_plan_due_date,
)
from app.models.carton_supplier_portal import SupplierShipment, SupplierShipmentLine, SupplierCommitment, SupplierAttachment
from app.services.auth import ALLOWED_FACTORY_IDS, AuthContext, can
from app.services.carton_customer_assignment import ensure_customer_operation, ensure_receipt_operation, ensure_receipt_customer, can_receive_all_customers, customer_predicate, unrestricted as unrestricted_customer
from app.schemas.carton_procurement import CartonLocationAllocation
from app.services import carton_positions as positions
from app.services.carton_inventory_valuation import cost_key, load_valuation, value_movements, Valuation
from app.services.carton_ledger_time import ledger_rows, ledger_time, ordered_ledger_rows
from app.services.carton_procurement_imports import (
    DELIVERY_IMPORT_PARSER_VERSION,
    INSPECTION_IMPORT_PARSER_VERSION,
    SCHEDULE_360_FALLBACK_VERSION,
    SCHEDULE_IMPORT_PARSER_VERSION,
    parse_carton_import,
    weekly_schedule_parser_version,
)
from app.services.carton_schedule_tracking import annotate_changes, customer_key, identity, legacy_identity, normalized, operation_identity, tracked, so_identity, effective_po, demand_snapshot, mark_changes, mark_for_row, material_identity


CARTON_DEPARTMENTS = ("pmc-warehouse", "carton")
CARTON_DEFAULT_SUPPLIER_CODE = "HEYUAN-DONGKANG"
CARTON_DEFAULT_SUPPLIER_NAME = "河源东康纸品有限公司"
QUANTITY_QUANTUM = Decimal("0.0001")
MONEY_QUANTUM = Decimal("0.0001")
MAX_IMPORT_BYTES = 20 * 1024 * 1024
MAX_SCHEDULE_IMPORT_BYTES = 35 * 1024 * 1024
ALLOWED_IMPORT_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".pdf", ".png", ".jpg", ".jpeg", ".heic", ".heif"}
CURRENCY_ALIASES = {
    "RMB": "CNY",
    "人民币": "CNY",
    "人民币元": "CNY",
    "¥": "CNY",
    "￥": "CNY",
    "港币": "HKD",
    "港元": "HKD",
    "HK$": "HKD",
}


def import_byte_limit(import_type: str | None = None) -> int:
    return MAX_SCHEDULE_IMPORT_BYTES if import_type == "WEEKLY_SCHEDULE" else MAX_IMPORT_BYTES


def now_text() -> str:
    return business_now().isoformat(timespec="seconds")


def quantity(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(QUANTITY_QUANTUM, rounding=ROUND_HALF_UP)


def required_carton_quantity(
    product_order_quantity: Decimal | int | str,
    units_per_carton: Decimal | int | str,
) -> Decimal:
    normalized_units_per_carton = Decimal(units_per_carton)
    if normalized_units_per_carton <= 0:
        raise ValueError("每箱个数必须大于 0")
    cartons = (Decimal(product_order_quantity) / normalized_units_per_carton).to_integral_value(
        rounding=ROUND_CEILING
    )
    return quantity(cartons)


def normalize_currency(value: str) -> str:
    normalized = value.strip().upper()
    return CURRENCY_ALIASES.get(normalized, normalized or "CNY")


def require_carton_factory(factory_id: str) -> str:
    normalized = factory_id.strip()
    if normalized not in ALLOWED_FACTORY_IDS:
        raise HTTPException(status_code=422, detail="纸箱采购厂区无效")
    return normalized


def _audit(
    db: Session,
    user: AuthContext,
    factory_id: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    detail: dict[str, object] | None = None,
) -> CartonAuditEvent:
    event = CartonAuditEvent(
        id=f"CAE-{uuid4().hex}",
        factory_id=factory_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        detail_json=json.dumps(detail or {}, ensure_ascii=False, sort_keys=True, default=str),
        actor_user_id=user.id,
        actor_name=user.display_name,
        created_at=now_text(),
    )
    db.add(event)
    return event


def seed_carton_supplier_defaults(db: Session) -> int:
    created = 0
    timestamp = now_text()
    for factory_id in sorted(ALLOWED_FACTORY_IDS):
        supplier_id = f"CSP-{factory_id}-{CARTON_DEFAULT_SUPPLIER_CODE}"
        if db.get(CartonSupplier, supplier_id) is not None:
            continue
        db.add(
            CartonSupplier(
                id=supplier_id,
                factory_id=factory_id,
                supplier_code=CARTON_DEFAULT_SUPPLIER_CODE,
                supplier_name=CARTON_DEFAULT_SUPPLIER_NAME,
                status="ACTIVE",
                created_at=timestamp,
                updated_at=timestamp,
            )
        )
        created += 1
    db.commit()
    return created


def get_active_supplier(db: Session, factory_id: str, supplier_id: str | None) -> CartonSupplier:
    if supplier_id:
        supplier = db.get(CartonSupplier, supplier_id)
        if supplier is None or supplier.factory_id != factory_id or supplier.status != "ACTIVE":
            raise HTTPException(status_code=422, detail="纸箱供应商不存在、已停用或不属于当前厂区")
        return supplier
    supplier = db.scalar(
        select(CartonSupplier).where(
            CartonSupplier.factory_id == factory_id,
            CartonSupplier.status == "ACTIVE",
        )
    )
    if supplier is None:
        raise HTTPException(status_code=409, detail="当前厂区尚未配置有效纸箱供应商")
    return supplier


def paper_item_no(order: CartonOrder, line: CartonOrderLine) -> str:
    if order.order_kind == "REGULAR":
        return order.item_no
    return line.item_no or order.item_no


def order_supplier(db, factory, supplier_id, kind):
    if kind == "REGULAR":
        return get_active_supplier(db, factory, supplier_id)
    from app.services.carton_supplier_portal import fixed_supplier
    supplier = fixed_supplier(db, factory)
    if supplier_id and supplier_id != supplier.id:
        raise HTTPException(422, "样板或杂单只能发给本厂河源东康供应商")
    return supplier


def list_customers(
    db: Session,
    factory_id: str,
    *,
    include_inactive: bool = False,
    search: str = "",
) -> list[CartonCustomer]:
    statement = select(CartonCustomer).where(CartonCustomer.factory_id == factory_id)
    if not include_inactive:
        statement = statement.where(CartonCustomer.status == "ACTIVE")
    if search:
        term = f"%{search}%"
        statement = statement.where(
            or_(
                CartonCustomer.customer_code.ilike(term),
                CartonCustomer.customer_name.ilike(term),
                CartonCustomer.country_region.ilike(term),
                CartonCustomer.contact_name.ilike(term),
            )
        )
    from app.services.carton_business_customers import decorate
    return decorate(db, factory_id, list(
        db.scalars(
            statement.order_by(CartonCustomer.status, CartonCustomer.customer_name, CartonCustomer.customer_code)
        ).all()
    ))


def get_active_customer(db: Session, factory_id: str, customer_code: str) -> CartonCustomer:
    customer = db.scalar(
        select(CartonCustomer).where(
            CartonCustomer.factory_id == factory_id,
            CartonCustomer.customer_code == customer_code.strip().upper(),
        )
    )
    if customer is None:
        raise HTTPException(status_code=422, detail="客户不存在或不属于当前厂区，请先由纸箱部主管维护客户资料")
    if customer.status != "ACTIVE":
        raise HTTPException(status_code=422, detail="客户已停用，不能用于新建纸箱订单")
    return customer


def get_active_customer_by_name(
    db: Session,
    factory_id: str,
    customer_name: str,
) -> CartonCustomer:
    normalized_name = " ".join(customer_name.strip().split()).casefold()
    matches = [
        customer
        for customer in db.scalars(
            select(CartonCustomer).where(
                CartonCustomer.factory_id == factory_id,
                CartonCustomer.status == "ACTIVE",
            )
        ).all()
        if " ".join(customer.customer_name.strip().split()).casefold() == normalized_name
    ]
    if not matches:
        raise HTTPException(
            status_code=422,
            detail=f"客户名称“{customer_name.strip()}”不存在或未启用，请先由纸箱部主管维护客户资料",
        )
    if len(matches) > 1:
        raise HTTPException(
            status_code=422,
            detail=f"客户名称“{customer_name.strip()}”对应多个客户，请先合并或更正客户资料",
        )
    return matches[0]


def create_customer(db: Session, payload: CartonCustomerCreate, user: AuthContext) -> CartonCustomer:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    timestamp = now_text()
    duplicate_name = next(
        (
            item
            for item in db.scalars(
                select(CartonCustomer).where(CartonCustomer.factory_id == factory_id)
            ).all()
            if " ".join(item.customer_name.strip().split()).casefold()
            == " ".join(payload.customer_name.strip().split()).casefold()
        ),
        None,
    )
    if duplicate_name is not None:
        raise HTTPException(status_code=409, detail="当前厂区已存在相同客户名称")
    internal_code = payload.customer_code.upper() or (
        "CUST-" + hashlib.sha256(payload.customer_name.casefold().encode("utf-8")).hexdigest()[:12].upper()
    )
    customer = CartonCustomer(
        id=f"CCU-{uuid4().hex}",
        factory_id=factory_id,
        customer_code=internal_code,
        customer_name=payload.customer_name,
        country_region=payload.country_region,
        contact_name=payload.contact_name,
        contact_phone=payload.contact_phone,
        note=payload.note,
        status=payload.status,
        revision=1,
        created_by=user.id,
        created_by_name=user.display_name,
        updated_by=user.id,
        updated_by_name=user.display_name,
        created_at=timestamp,
        updated_at=timestamp,
    )
    db.add(customer)
    _audit(db, user, factory_id, "CUSTOMER_CREATED", "carton_customer", customer.id, {
        "customer_code": customer.customer_code,
        "customer_name": customer.customer_name,
    })
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="当前厂区已存在相同客户名称或内部编号") from exc
    db.refresh(customer)
    return customer


def _get_customer(db: Session, factory_id: str, customer_id: str) -> CartonCustomer:
    customer = db.get(CartonCustomer, customer_id)
    if customer is None or customer.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="客户资料不存在")
    return customer


def update_customer(
    db: Session,
    customer_id: str,
    payload: CartonCustomerUpdate,
    user: AuthContext,
) -> CartonCustomer:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    customer = _get_customer(db, factory_id, customer_id)
    ensure_customer_operation(db, user, factory_id, customer.customer_code)
    if customer.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="客户资料已被其他人更新，请刷新后重试")
    changes = payload.model_dump(exclude={"factory_id", "expected_revision"}, exclude_none=True)
    if "customer_name" in changes and changes["customer_name"] != customer.customer_name:
        normalized_name = " ".join(changes["customer_name"].strip().split()).casefold()
        duplicate_name = next(
            (
                item
                for item in db.scalars(
                    select(CartonCustomer).where(
                        CartonCustomer.factory_id == factory_id,
                        CartonCustomer.id != customer.id,
                    )
                ).all()
                if " ".join(item.customer_name.strip().split()).casefold() == normalized_name
            ),
            None,
        )
        if duplicate_name is not None:
            raise HTTPException(status_code=409, detail="当前厂区已存在相同客户名称")
    if "customer_code" in changes:
        changes["customer_code"] = changes["customer_code"].upper()
        from app.services.carton_business_customers import source_code
        if changes["customer_code"] != customer.customer_code and source_code(db, factory_id, customer.id):
            raise HTTPException(409, "来自业务的客户可以改名，内部编号须保留以延续排期关联")
        if changes["customer_code"] != customer.customer_code and db.scalar(select(CartonOrder.id).where(
                CartonOrder.factory_id == factory_id,
                CartonOrder.customer_code.in_([customer.customer_code, changes["customer_code"]])).limit(1)):
            raise HTTPException(409, "客户已有订单，内部编号不能修改；请保留客户身份以延续历史订单和责任范围")
    previous = {field: getattr(customer, field) for field in changes}
    for field, value in changes.items():
        setattr(customer, field, value)
    customer.revision += 1
    customer.updated_by = user.id
    customer.updated_by_name = user.display_name
    customer.updated_at = now_text()
    _audit(db, user, factory_id, "CUSTOMER_UPDATED", "carton_customer", customer.id, {
        "before": previous,
        "after": changes,
    })
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="当前厂区已存在相同客户名称或内部编号") from exc
    db.refresh(customer)
    from app.services.carton_business_customers import decorate
    return decorate(db, factory_id, [customer])[0]


def delete_customer(db: Session, factory_id: str, customer_id: str, user: AuthContext) -> None:
    factory_id = require_carton_factory(factory_id)
    _lock_receipt_factory(db, factory_id)
    customer = _get_customer(db, factory_id, customer_id)
    ensure_customer_operation(db, user, factory_id, customer.customer_code)
    order_count = db.scalar(
        select(func.count(CartonOrder.id)).where(
            CartonOrder.factory_id == factory_id,
            CartonOrder.customer_code == customer.customer_code,
        )
    ) or 0
    if order_count:
        raise HTTPException(status_code=409, detail="客户已有纸箱订单，不能删除；如不再使用请改为停用")
    _audit(db, user, factory_id, "CUSTOMER_DELETED", "carton_customer", customer.id, {
        "customer_code": customer.customer_code,
        "customer_name": customer.customer_name,
    })
    from app.services.carton_business_customers import remember_deletion
    remember_deletion(db, factory_id, customer)
    db.delete(customer)
    db.commit()


def _new_number(prefix: str) -> str:
    return f"{prefix}-{business_now().strftime('%y%m%d')}-{uuid4().hex.upper()}"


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
               and audit_event != "HISTORY_ORDER_IMPORTED" else payload.due_date)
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
    timestamp = now_text()
    order_id = f"CTO-{uuid4().hex}"
    if payload.workshop_id:
        master_data.workshop_snapshot(db, factory_id, payload.workshop_id)
    order = CartonOrder(
        id=order_id,
        factory_id=factory_id,
        order_no=order_no or (_new_number("CT") if regular else "SP-" + uuid4().hex[:16].upper()),
        order_kind=payload.order_kind,
        requester_name=payload.requester_name.strip() or ("" if regular else user.display_name),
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
    today = business_now().date()
    if required_date < today:
        raise HTTPException(422, "需用日期早于本次下单日，请核实并补正本单计划交期")
    return today.isoformat()


def create_imported_demand(db, user, demand):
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
    order = db.get(CartonOrder, identifier)
    if order and order.factory_id == factory and not order.deleted_at:
        ensure_draft_editor(db, user, factory, order=order)
        ensure_customer_operation(db, user, factory, order.customer_code)
    else:
        from app.services.carton_special_requests import access
        access(db, user, factory, identifier)


def create_order_response(db: Session, payload: CartonOrderCreate, user: AuthContext) -> CartonOrderOut:
    """Keep a durable response for a single browser submission, including blank PO orders."""
    if payload.request_id is None:
        return order_out(db, create_order(db, payload, user, normalize_new_specifications=True))
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    ensure_customer_operation(db, user, factory_id, payload.customer_code.strip().upper())
    scope = json.dumps([factory_id, user.id, payload.request_id], separators=(",", ":"))
    event_id = f"CAE-OCR-{hashlib.sha256(scope.encode()).hexdigest()}"

    def canonical(value):
        if isinstance(value, Decimal):
            return str(value.normalize())
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return value

    body = canonical(payload.model_dump(exclude={"request_id"}))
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


def _purchase_order_issue_out(issue: CartonPurchaseOrderIssue) -> CartonPurchaseOrderIssueOut:
    return CartonPurchaseOrderIssueOut(
        purchase_order_batch=purchase_batch_out(issue),
        is_replenishment=bool(_purchase_order_snapshot(issue).get("replenishment")),
        is_cancellation=bool(_purchase_order_snapshot(issue).get("cancellation")),
        id=issue.id,
        factory_id=issue.factory_id,
        order_no=issue.order_no,
        document_no=issue.document_no,
        document_type=issue.document_type,
        issue_sequence=issue.issue_sequence,
        source_order_revision=issue.source_order_revision,
        before_product_quantity=issue.before_product_quantity,
        after_product_quantity=issue.after_product_quantity,
        product_quantity_delta=issue.product_quantity_delta,
        generated_by=issue.generated_by,
        generated_by_name=issue.generated_by_name,
        generated_at=issue.generated_at,
    )


def _purchase_order_issues(db: Session, order_id: str) -> list[CartonPurchaseOrderIssue]:
    return list(
        db.scalars(
            select(CartonPurchaseOrderIssue)
            .where(CartonPurchaseOrderIssue.order_id == order_id)
            .order_by(CartonPurchaseOrderIssue.issue_sequence.desc())
        ).all()
    )


def _purchase_order_snapshot(issue: CartonPurchaseOrderIssue | None) -> dict[str, object]:
    if issue is None:
        return {}
    try:
        snapshot = json.loads(issue.snapshot_json or "{}")
    except (TypeError, ValueError):
        return {}
    return snapshot if isinstance(snapshot, dict) else {}


def _purchase_order_pending_change(
    order: CartonOrder,
    lines: list[CartonOrderLine],
    latest_issue: CartonPurchaseOrderIssue | None,
) -> tuple[str, Decimal, int, dict[str, object]]:
    order_kind = getattr(order, "order_kind", "REGULAR")
    previous = _purchase_order_snapshot(latest_issue)
    cancelled = order.status == "CANCELLED"
    before_product_quantity = quantity(Decimal(str(previous.get("after_product_quantity") or 0)))
    before_due_date = str(previous.get("after_due_date", ""))
    previous_lines = {
        str(item.get("id", "")): item
        for item in previous.get("lines", [])
        if isinstance(item, dict)
    }
    effective_product_quantity = Decimal(0) if cancelled and order.product_order_quantity is not None else order.product_order_quantity
    product_delta = quantity(effective_product_quantity - before_product_quantity) if effective_product_quantity is not None else Decimal(0)
    line_snapshots: list[dict[str, object]] = []
    for line in lines:
        previous_line = previous_lines.get(line.id, {})
        before_required = quantity(
            Decimal(str(previous_line.get("after_required_quantity", 0)))
        )
        after_required = Decimal(0) if cancelled else quantity(line.required_quantity)
        line_snapshots.append(
            {
                "id": line.id,
                "line_no": line.line_no,
                **({"item_no": line.item_no} if order_kind != "REGULAR" else {}),
                "packaging_type": line.packaging_type,
                "paper_quality": line.paper_quality,
                "specification": line.specification,
                "dimension_unit": line.dimension_unit,
                "usage_quantity": str(line.usage_quantity) if line.usage_quantity is not None else None,
                "quantity_rule": rule_data(line),
                "net_weight_kg": str(line.net_weight_kg) if line.net_weight_kg is not None else None,
                "gross_weight_kg": str(line.gross_weight_kg) if line.gross_weight_kg is not None else None,
                "unit": line.unit,
                "unit_price": str(line.unit_price),
                "currency": line.currency,
                "price_source": line.price_source,
                "note": line.note,
                "process_note": line.process_note,
                "before_required_quantity": str(before_required),
                "after_required_quantity": str(after_required),
                "required_quantity_delta": str(quantity(after_required - before_required)),
            }
        )

    changed_line_count = sum(
        Decimal(str(item["required_quantity_delta"])) != 0 for item in line_snapshots
    )
    due_date_changed = bool(before_due_date and before_due_date != order.due_date)
    customer_date_changed = bool(latest_issue and previous.get("order", {}).get("customer_due_date") != order.customer_due_date)
    paper_delta = sum((Decimal(item["required_quantity_delta"]) for item in line_snapshots), Decimal(0))
    if cancelled:
        pending_type = "REDUCE" if latest_issue and not previous.get("cancellation") else "NONE"
    elif latest_issue is None:
        pending_type = "INITIAL"
    elif product_delta > 0 or paper_delta > 0:
        pending_type = "APPEND"
    elif product_delta < 0 or paper_delta < 0:
        pending_type = "REDUCE"
    elif changed_line_count or due_date_changed or customer_date_changed:
        pending_type = "ADJUSTMENT"
    else:
        pending_type = "NONE"

    snapshot: dict[str, object] = {
        "supplier_document_after_acceptance": True,
        "cancellation": cancelled,
        "order": {
            "id": order.id,
            "factory_id": order.factory_id,
            "order_no": order.order_no,
            **({"order_kind": order_kind} if order_kind != "REGULAR" else {}),
            "customer_code": order.customer_code,
            "customer_name": order.customer_name,
            "supplier_id": order.supplier_id,
            "supplier_name": order.supplier_name_snapshot,
            "contract_no": order.contract_no,
            "customer_po": order.customer_po,
            "item_no": order.item_no,
            "product_name": order.product_name,
            "net_weight_kg": str(order.net_weight_kg) if order.net_weight_kg is not None else None,
            "gross_weight_kg": str(order.gross_weight_kg) if order.gross_weight_kg is not None else None,
            "order_date": order.order_date,
            "customer_due_date": order.customer_due_date,
            "safety_lead_days": order.safety_lead_days,
            "due_date": order.due_date,
            "status": order.status,
            "note": order.note,
            "revision": order.revision,
        },
        "before_product_quantity": str(before_product_quantity) if order.quantity_basis == "CALCULATED" or previous.get("after_product_quantity") is not None else None,
        "after_product_quantity": str(quantity(effective_product_quantity)) if effective_product_quantity is not None else None,
        "quantity_basis": order.quantity_basis,
        "product_quantity_delta": str(product_delta) if order.quantity_basis == "CALCULATED" else None,
        "before_due_date": before_due_date,
        "after_due_date": order.due_date,
        "lines": line_snapshots,
    }
    return pending_type, product_delta, changed_line_count, snapshot


def register_history_order_placed(db: Session, order: CartonOrder, user: AuthContext):
    """Record already placed demand without issuing a supplier purchase document."""
    if _purchase_order_issues(db, order.id):
        return
    if order.status != "CONFIRMED" or _order_has_business_activity(db, order):
        raise HTTPException(409, "仅未收料的历史待下单订单可以转为历史已下单")
    if not db.scalar(select(CartonAuditEvent.id).where(
        CartonAuditEvent.factory_id == order.factory_id,
        CartonAuditEvent.entity_id == order.id,
        CartonAuditEvent.event_type == "HISTORY_ORDER_IMPORTED",
    ).limit(1)):
        raise HTTPException(409, "订单没有历史导入来源，不允许跳过正常下单流程")
    previous_status = order.status
    order.status = "PENDING_SUPPLIER"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _, _, _, snapshot = _purchase_order_pending_change(order, _order_lines(db, order.id), None)
    db.add(CartonPurchaseOrderIssue(
        id=f"CPOI-{uuid4().hex}", factory_id=order.factory_id, order_id=order.id,
        order_no=order.order_no, document_no=f"{order.order_no}-HISTORY",
        document_type="LEGACY_BASELINE", issue_sequence=0, source_order_revision=order.revision,
        before_product_quantity=order.product_order_quantity, after_product_quantity=order.product_order_quantity,
        product_quantity_delta=Decimal(0) if order.product_order_quantity is not None else None,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        generated_by=user.id, generated_by_name=user.display_name, generated_at=now_text(),
    ))
    _audit(db, user, order.factory_id, "HISTORY_ORDER_PLACED", "carton_order", order.id,
           {"order_no": order.order_no, "previous_status": previous_status, "status": order.status,
            "reason": "历史订单已在系统外下单，直接待收料，不重复生成采购单"})
    db.flush()


def purchase_order_context(
    db: Session,
    order: CartonOrder,
) -> CartonPurchaseOrderContextOut:
    issues = _purchase_order_issues(db, order.id)
    ordinary_issues = [issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")]
    latest_issue = ordinary_issues[0] if ordinary_issues else None
    lines = _order_lines(db, order.id)
    pending_type, product_delta, changed_line_count, _ = _purchase_order_pending_change(
        order, lines, latest_issue
    )
    eligible_status = order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"} or (
        order.status == "CANCELLED" and latest_issue is not None)
    visible_issues = [issue for issue in issues if issue.document_type != "LEGACY_BASELINE"]
    return CartonPurchaseOrderContextOut(
        factory_id=order.factory_id,
        order_no=order.order_no,
        order_revision=order.revision,
        pending_type=pending_type,
        pending_product_quantity=product_delta if order.quantity_basis == "CALCULATED" else None,
        pending_line_count=changed_line_count,
        can_generate=eligible_status and pending_type != "NONE",
        latest_document_no=visible_issues[0].document_no if visible_issues else "",
        historical_baseline=any(issue.document_type == "LEGACY_BASELINE" for issue in issues),
        issues=[_purchase_order_issue_out(issue) for issue in visible_issues],
    )


def create_purchase_order_issue(
    db: Session,
    order: CartonOrder,
    expected_revision: int,
    user: AuthContext,
    *,
    commit: bool = True,
    already_locked: bool = False,
    reuse_initial: bool = False,
    purchase_batch: dict | None = None,
    issue_id: str | None = None,
    print_split_id: str | None = None,
) -> CartonPurchaseOrderIssue:
    if not already_locked:
        _lock_receipt_factory(db, order.factory_id)
    from app.services.carton_print_split import held
    print_hold = held(db, order)
    if print_hold and print_hold["id"] != print_split_id:
        raise HTTPException(409, "印刷拆单待回应，暂不能发布其他采购变更")
    ensure_customer_operation(db, user, order.factory_id, order.customer_code)
    if order.revision != expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    issues = _purchase_order_issues(db, order.id)
    ordinary_issues = [issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")]
    latest_issue = ordinary_issues[0] if ordinary_issues else None
    if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"} and not (
        order.status == "CANCELLED" and latest_issue is not None):
        raise HTTPException(status_code=409, detail="只有已确认并锁定的订单可以生成供应商采购单")

    from app.services.carton_material_correction import guard_issue
    guard_issue(db, order)

    # Issued historical snapshots keep their original unit evidence. New order
    # confirmation validates units before entering this existing issue workflow.
    _require_order_complete(db, order, require_dimensions=False, allow_zero=bool(print_split_id and order.status == "CANCELLED"))
    pending_type, product_delta, _, snapshot = _purchase_order_pending_change(
        order, _order_lines(db, order.id), latest_issue
    )
    source_event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == order.factory_id,
        CartonAuditEvent.entity_type == "carton_order", CartonAuditEvent.entity_id == order.id,
        CartonAuditEvent.event_type.in_(["ORDER_APPENDED", "ORDER_REDUCED", "ORDER_DATES_CHANGED", "ORDER_CANCELLED", "ORDER_RETURNED"]))
        .order_by(CartonAuditEvent.sequence.desc()).limit(1))
    if source_event:
        source_detail = json.loads(source_event.detail_json)
        if source_detail.get("revision") == order.revision:
            snapshot["change_reason"] = str(source_detail.get("reason") or "")
    if pending_type == "NONE":
        if (reuse_initial and latest_issue and latest_issue.document_type == "INITIAL"
                and latest_issue.source_order_revision == order.revision):
            return latest_issue
        raise HTTPException(status_code=409, detail="当前订单没有尚未生成采购单的数量或交期变化")

    next_issue_sequence = max((issue.issue_sequence for issue in issues), default=0) + 1
    type_sequence = 1 + sum(issue.document_type == pending_type and not _purchase_order_snapshot(issue).get("replenishment") for issue in issues)
    if pending_type == "INITIAL":
        document_no = f"{order.order_no}-P00"
    else:
        prefix = {"APPEND": "A", "REDUCE": "R", "ADJUSTMENT": "C"}[pending_type]
        document_no = f"{order.order_no}-{prefix}{type_sequence:02d}"
    if purchase_batch is not None:
        if (pending_type != "INITIAL" or order.factory_id != purchase_batch["factory_id"]
                or order.supplier_id != purchase_batch["supplier_id"]
                or issue_id not in purchase_batch["issue_ids"]):
            raise HTTPException(status_code=409, detail="合并采购单的订单范围已变化，请刷新后重试")
        snapshot["purchase_batch"] = purchase_batch
    before_quantity = quantity(Decimal(str(snapshot["before_product_quantity"]))) if snapshot["before_product_quantity"] is not None else None
    after_quantity = quantity(Decimal(str(snapshot["after_product_quantity"]))) if snapshot["after_product_quantity"] is not None else None
    timestamp = purchase_batch["generated_at"] if purchase_batch else now_text()
    issue = CartonPurchaseOrderIssue(
        id=issue_id or f"CPOI-{uuid4().hex}",
        factory_id=order.factory_id,
        order_id=order.id,
        order_no=order.order_no,
        document_no=document_no,
        document_type=pending_type,
        issue_sequence=next_issue_sequence,
        source_order_revision=order.revision,
        before_product_quantity=before_quantity,
        after_product_quantity=after_quantity,
        product_quantity_delta=product_delta if order.quantity_basis == "CALCULATED" else None,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        generated_by=user.id,
        generated_by_name=user.display_name,
        generated_at=timestamp,
    )
    db.add(issue)
    _audit(
        db,
        user,
        order.factory_id,
        "PURCHASE_ORDER_ISSUED",
        "carton_purchase_order_issue",
        issue.id,
        {
            "order_no": order.order_no,
            "document_no": document_no,
            "document_type": pending_type,
            "cancellation": order.status == "CANCELLED",
            "source_order_revision": order.revision,
            "before_product_quantity": before_quantity,
            "after_product_quantity": after_quantity,
            "product_quantity_delta": product_delta,
            "line_deltas": {
                str(item["id"]): item["required_quantity_delta"]
                for item in snapshot["lines"]
                if isinstance(item, dict)
            },
        },
    )
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="采购单已由其他操作生成，请刷新后查看记录") from exc
    if commit:
        db.refresh(issue)
    return issue


def create_purchase_order_issues_batch(
    db: Session,
    payload: CartonOrderBulkSubmitRequest,
    user: AuthContext,
) -> list[CartonPurchaseOrderIssue]:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    pending_orders: list[tuple[CartonOrder, int]] = []
    reusable_issues: dict[str, CartonPurchaseOrderIssue] = {}
    selected_order_nos: list[str] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        selected_order_nos.append(order.order_no)
        if order.revision != item.expected_revision:
            db.rollback()
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        issues = _purchase_order_issues(db, order.id)
        pending_type, _, _, _ = _purchase_order_pending_change(
            order,
            _order_lines(db, order.id),
            issues[0] if issues else None,
        )
        if (
            order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"}
            and pending_type != "NONE"
        ):
            pending_orders.append((order, item.expected_revision))
            continue
        latest_visible_issue = next(
            (issue for issue in issues if issue.document_type != "LEGACY_BASELINE"),
            None,
        )
        if latest_visible_issue is not None:
            reusable_issues[order.order_no] = latest_visible_issue

    if not pending_orders and not reusable_issues:
        raise HTTPException(status_code=409, detail="所选订单没有待生成变化或可重新下载的历史采购单")

    created_by_order: dict[str, CartonPurchaseOrderIssue] = {}
    try:
        for order, expected_revision in pending_orders:
            created_by_order[order.order_no] = create_purchase_order_issue(
                db,
                order,
                expected_revision,
                user,
                commit=False,
            )
        if created_by_order:
            db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="采购单批次与其他操作冲突，请刷新后重试") from exc
    for issue in created_by_order.values():
        db.refresh(issue)
    return [
        issue
        for order_no in selected_order_nos
        if (issue := created_by_order.get(order_no) or reusable_issues.get(order_no)) is not None
    ]


def get_purchase_order_issue(
    db: Session,
    factory_id: str,
    order: CartonOrder,
    issue_id: str,
) -> CartonPurchaseOrderIssue:
    issue = db.scalar(
        select(CartonPurchaseOrderIssue).where(
            CartonPurchaseOrderIssue.id == issue_id,
            CartonPurchaseOrderIssue.factory_id == factory_id,
            CartonPurchaseOrderIssue.order_id == order.id,
            CartonPurchaseOrderIssue.document_type != "LEGACY_BASELINE",
        )
    )
    if issue is None:
        raise HTTPException(status_code=404, detail="采购单记录不存在")
    return issue


def _guard_no_supplier_transit(db: Session, order: CartonOrder) -> None:
    from app.services.carton_order_split import guard_order_change
    guard_order_change(db, order)
    from app.services.carton_supplier_portal import outstanding
    ids = [line.id for line in _order_lines(db, order.id)]
    if any(quantity > 0 for quantity in outstanding(db, ids).values()):
        raise HTTPException(409, "订单有供应商在途发货，请先由仓库核实收到或确认整单未收到并退回，再办理减单或取消")


def _order_has_business_activity(db: Session, order: CartonOrder) -> bool:
    from app.services.carton_order_split import live_plans
    if live_plans(db, order.factory_id, order.id):
        return True
    line_ids = [line.id for line in _order_lines(db, order.id)]
    if not line_ids:
        return False
    receipt_line_count = db.scalar(
        select(func.count(CartonReceiptLine.id)).where(
            CartonReceiptLine.order_line_id.in_(line_ids)
        )
    ) or 0
    if receipt_line_count:
        return True
    movement_count = db.scalar(
        select(func.count(CartonInventoryMovement.id)).where(
            CartonInventoryMovement.order_line_id.in_(line_ids)
        )
    ) or 0
    return bool(movement_count)


def _order_has_supplier_evidence(db: Session, order: CartonOrder) -> bool:
    line_ids = [line.id for line in _order_lines(db, order.id)]
    return bool(db.scalar(select(SupplierShipmentLine.id).where(SupplierShipmentLine.order_line_id.in_(line_ids)).limit(1))
        or db.scalar(select(SupplierCommitment.order_line_id).where(SupplierCommitment.order_line_id.in_(line_ids)).limit(1))
        or db.scalar(select(SupplierAttachment.id).where(SupplierAttachment.order_id == order.id).limit(1)))


def order_deletion_block_reason(db: Session, order: CartonOrder, *, projection=None) -> str:
    from app.services.carton_print_split import records
    if any(p["order_id"] == order.id or any(m["order_id"] == order.id for m in p["members"]) for p in records(db, order.factory_id)):
        return "已有拆单记录，须保留订单来源与变更依据，不能删除"
    if order.deleted_at:
        return "订单已删除"
    issues = projection["issues"] if projection is not None else _purchase_order_issues(db, order.id)
    ordinary = next((issue for issue in issues if not _purchase_order_snapshot(issue).get("replenishment")), None)
    if order.status == "CANCELLED" and ordinary:
        from app.services.carton_supplier_portal import cancellation_notice
        notice = cancellation_notice(db, order, ordinary)
        if not notice or not notice["issued"] or not notice["acknowledged"]:
            return "请先由供应商确认收到当前停止通知，再归档删除；历史单缺取消版本时请先生成取消采购单"
    if order.status == "CANCELLED":
        return ""
    if any(purchase_batch_out(issue) for issue in (projection["issues"] if projection is not None else _purchase_order_issues(db, order.id))):
        return "已生成合并采购单，不能直接删除，请按减单或退单流程处理以保留整单历史"
    from app.services.carton_order_split import plans
    if (projection["plans"] if projection is not None else plans(db, order.factory_id, order.id)):
        return "已有拆单历史及归属记录，不能删除"
    if order.status in {"PARTIALLY_RECEIVED", "COMPLETED"} or (projection["business_activity"] if projection is not None else _order_has_business_activity(db, order)):
        return "已有收料或库存记录（含待确认、作废或已冲销），不能删除"
    if (projection["supplier_evidence"] if projection is not None else _order_has_supplier_evidence(db, order)):
        return "已有供应商接单、发货或附件记录，不能删除，请核实后按取消或退单流程处理"
    if ordinary:
        return "已发送供应商的订单须按取消或退单流程停止执行，取得供应商当前停止回执后才能归档删除"
    return ""


def can_delete_history_order(db: Session, order: CartonOrder, *, block_reason: str | None = None) -> bool:
    imported = db.scalar(select(CartonAuditEvent.id).where(
        CartonAuditEvent.factory_id == order.factory_id,
        CartonAuditEvent.entity_id == order.id,
        CartonAuditEvent.event_type == "HISTORY_ORDER_IMPORTED",
    ).limit(1))
    return bool(imported) and not (order_deletion_block_reason(db, order) if block_reason is None else block_reason)


def delete_order(db: Session, order_no: str, payload: CartonOrderCancelRequest, user: AuthContext) -> None:
    if len(payload.reason.strip()) < 4:
        raise HTTPException(422, "删除原因至少需要四个字符")
    bulk_delete_orders(db, CartonOrderBulkDeleteRequest(
        factory_id=payload.factory_id, reason=payload.reason,
        items=[{"order_no": order_no, "expected_revision": payload.expected_revision}],
    ), user)


def delete_history_order(db: Session, order_no: str, payload: CartonOrderCancelRequest, user: AuthContext) -> None:
    if len(payload.reason.strip()) < 4:
        raise HTTPException(422, "删除原因至少需要四个字符")
    bulk_delete_history_orders(db, CartonHistoryOrderBulkDeleteRequest(
        factory_id=payload.factory_id, reason=payload.reason,
        items=[{"order_no": order_no, "expected_revision": payload.expected_revision}],
    ), user)


def _delete_order(db: Session, order: CartonOrder, reason: str, user: AuthContext, operation_id: str, event_type: str) -> None:
    snapshot = order_out(db, order).model_dump(mode="json")
    lines = _order_lines(db, order.id)
    # Preserve stored lineage fields too (master configuration, factory and parent IDs).
    snapshot.update({column.name: getattr(order, column.name) for column in order.__table__.columns})
    public_lines = {line["id"]: line for line in snapshot["lines"]}
    snapshot["lines"] = [{**public_lines[line.id], **{
        column.name: getattr(line, column.name) for column in line.__table__.columns
    }} for line in lines]
    issues = _purchase_order_issues(db, order.id)
    exceptions = list(db.scalars(select(CartonException).where(
        CartonException.factory_id == order.factory_id,
        CartonException.source_type == "ORDER",
        CartonException.source_id == order.id,
    )).all())
    _audit(db, user, order.factory_id, event_type, "carton_order", order.id,
           {"order_no": order.order_no, "reason": reason, "order": snapshot, "operation_id": operation_id,
            "history_retained": order.status != "DRAFT",
            "exceptions": [CartonExceptionOut.model_validate(item).model_dump(mode="json") for item in exceptions],
            "purchase_issues": [{**{column.name: getattr(issue, column.name) for column in issue.__table__.columns},
                                 "snapshot": json.loads(issue.snapshot_json)} for issue in issues]})
    if order.status != "DRAFT":
        timestamp = now_text()
        order.deleted_at = timestamp
        order.revision += 1
        order.updated_at = timestamp
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        for exception in exceptions:
            if exception.status not in {"RESOLVED", "CLOSED"}:
                exception.status = "CLOSED"
                exception.resolution_note = f"订单从台账删除：{reason}"
                exception.revision += 1
                exception.updated_at = exception.resolved_at = timestamp
                exception.updated_by = exception.resolved_by = user.id
                exception.updated_by_name = exception.resolved_by_name = user.display_name
        return
    for exception in exceptions:
        db.delete(exception)
    for issue in issues:
        db.delete(issue)
    for line in lines:
        db.delete(line)
    db.flush()
    db.delete(order)


def bulk_delete_history_orders(db: Session, payload: CartonHistoryOrderBulkDeleteRequest, user: AuthContext) -> None:
    bulk_delete_orders(db, payload, user, history_only=True)


def bulk_delete_orders(db: Session, payload: CartonOrderBulkDeleteRequest, user: AuthContext, *, history_only: bool = False, commit: bool = True) -> None:
    delete_reason = (getattr(payload, "reason", "") or "").strip()
    if len(delete_reason) < 4:
        raise HTTPException(422, "删除原因至少需要四个字符")
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders = []
    # Validate the entire selection before writing any deletion or audit.
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        if order.revision != item.expected_revision:
            raise HTTPException(409, f"订单 {item.order_no} 已更新，请刷新后重试")
        reason = order_deletion_block_reason(db, order)
        if reason:
            raise HTTPException(409, f"订单 {item.order_no} 不可删除：{reason}")
        if history_only and not can_delete_history_order(db, order):
            raise HTTPException(409, f"订单 {item.order_no} 不是历史导入订单，请使用订单删除入口")
        orders.append(order)
    operation_id = f"{'HDEL' if history_only else 'ODEL'}-{uuid4().hex}"
    for order in orders:
        _delete_order(db, order, delete_reason, user, operation_id, "HISTORY_ORDER_DELETED" if history_only else "ORDER_DELETED")
    db.commit() if commit else db.flush()


def _order_line_signature(line: CartonOrderLine | object) -> tuple[str, ...]:
    return (
        str(line.packaging_type),
        str(line.paper_quality),
        str(line.specification),
        str(line.dimension_unit),
        str(Decimal(line.usage_quantity).normalize()) if line.usage_quantity is not None else "",
        str(line.unit),
        str(Decimal(line.unit_price).normalize()),
        normalize_currency(str(line.currency)),
        str(line.price_source),
        str(line.note),
        line.process_note or "",
        rule_json(line) or "",
        str(line.net_weight_kg.normalize()) if line.net_weight_kg is not None else "",
        str(line.gross_weight_kg.normalize()) if line.gross_weight_kg is not None else "",
    )


def set_order_rush(
    db: Session, order_no: str, payload: CartonOrderRushRequest, user: AuthContext, *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)

    def permitted(permission: str) -> bool:
        return any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS)

    if not permitted("order_write"):
        raise HTTPException(403, "标记急单需要当前厂区的订单维护权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.status == "CANCELLED":
        raise HTTPException(409, "已取消订单不能标记急单")
    reason = payload.reason.strip()
    if order.rush == payload.rush and (not payload.rush or order.rush_reason == reason):
        raise HTTPException(422, "急单标记没有发生变化")
    before = {"rush": order.rush, "rush_reason": order.rush_reason, "rush_at": order.rush_at}
    timestamp = now_text()
    order.rush = payload.rush
    order.rush_reason = reason if payload.rush else ""
    order.rush_at = timestamp if payload.rush else None
    order.rush_by = user.id if payload.rush else None
    order.rush_ack_at = None
    order.rush_ack_by = None
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = timestamp
    _audit(db, user, factory_id, "ORDER_RUSH_MARKED" if payload.rush else "ORDER_RUSH_CLEARED",
           "carton_order", order.id, {"order_no": order.order_no, "before": before,
           "rush": order.rush, "rush_reason": order.rush_reason, "rush_at": order.rush_at})
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def update_order_dates(
    db: Session, order_no: str, payload: CartonOrderDatesRequest, user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)

    def permitted(permission: str) -> bool:
        return any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS)

    if not permitted("order_write"):
        raise HTTPException(403, "调整交期需要当前厂区的订单维护权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"} and not (
        permitted("order_adjust") or permitted("inventory_write")
    ):
        raise HTTPException(403, "已锁定订单调整交期需要订单调整权限或库存操作权限")
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单已被其他人更新，请刷新后重试")
    if order.status not in {"CONFIRMED", "PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(409, "仅待下单、已确认锁定或部分到货的订单可以调整交期")
    target_customer_date = payload.customer_due_date or order.customer_due_date
    target_due_date = payload.due_date or order.due_date
    manual_plan = order.plan_date_manual if payload.plan_date_manual is None else payload.plan_date_manual
    if not manual_plan and order.quantity_basis == "CALCULATED" and target_customer_date is not None:
        try:
            target_due_date = derive_carton_plan_due_date(order.order_date, target_customer_date, order.safety_lead_days)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if target_due_date < order.order_date or (target_customer_date and target_customer_date < order.order_date):
        raise HTTPException(422, "交期不能早于下单日期")
    if (target_customer_date, target_due_date) == (order.customer_due_date, order.due_date):
        raise HTTPException(422, "交期没有发生变化")
    before = {"customer_due_date": order.customer_due_date, "due_date": order.due_date, "revision": order.revision}
    order.customer_due_date = target_customer_date
    order.plan_date_manual = manual_plan
    order.due_date = target_due_date
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(db, user, factory_id, "ORDER_DATES_CHANGED", "carton_order", order.id, {
        "order_no": order.order_no, "reason": payload.reason, "before": before,
        "customer_due_date": order.customer_due_date, "due_date": order.due_date,
        "safety_lead_days": order.safety_lead_days, "revision": order.revision,
    })
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def supplement_sent_order(db, user, order_no, payload):
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    factory = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory)
    order = get_order_by_no(db, factory, order_no)
    ensure_customer_operation(db, user, factory, order.customer_code)
    additions = {name: getattr(payload, name).strip() for name in ("customer_code", "contract_no", "item_no")
                 if getattr(payload, name).strip()}
    if order.order_kind == "REGULAR" or order.status != "PENDING_SUPPLIER" or any(getattr(order, key) for key in additions):
        raise HTTPException(409, "只可补录已锁定样板或杂单上尚未填写的资料")
    customer = None
    if "customer_code" in additions:
        customer = get_active_customer(db, factory, additions["customer_code"].upper())
        ensure_customer_operation(db, user, factory, customer.customer_code)
        additions["customer_code"] = customer.customer_code
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单版本已变化，请刷新核对")
    rows = _order_lines(db, order.id)
    if db.scalar(select(CartonReceiptLine.id).where(CartonReceiptLine.order_line_id.in_([row.id for row in rows])).limit(1)):
        raise HTTPException(409, "已有收料记录，请先按原单核实收料和库存归属")
    timestamp = now_text()
    for code in {order.customer_code, additions.get("customer_code", order.customer_code)}:
        for day in {order.order_date, timestamp[:10]}:
            _ensure_period_open(db, factory, code, day)
    ensure_evidence_open(db, factory, order.supplier_id, order.order_date, timestamp[:10])
    for field, value in additions.items():
        if any(getattr(row, field) and getattr(row, field) != value for row in rows):
            raise HTTPException(409, "纸品已有不同资料，请核对逐行来源")
    for field, value in additions.items():
        setattr(order, field, value)
        for row in rows:
            setattr(row, field, value)
    if customer:
        order.customer_name = customer.customer_name
    order.revision += 1
    order.updated_by, order.updated_by_name, order.updated_at = user.id, user.display_name, timestamp
    _audit(db, user, factory, "ORDER_INFO_SUPPLEMENTED", "carton_order", order.id,
           {"order_no": order.order_no, "supplemented": additions,
            "reason": payload.reason, "revision": order.revision})
    db.commit()
    return order


def update_order(
    db: Session,
    order_no: str,
    payload: CartonOrderUpdate,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_draft_editor(db, user, factory_id, order=order)
    if payload.order_kind != order.order_kind:
        raise HTTPException(422, "订单类型创建后不可修改")
    if order.customer_code and not payload.customer_code:
        raise HTTPException(422, "已确定的客户不得清空")
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="已取消订单不能修改")
    if order.status == "COMPLETED":
        raise HTTPException(status_code=409, detail="已完成订单不能修改；如有差异请通过库存调整处理")
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(
            status_code=409,
            detail="订单已确认并锁定，不能再修改；收料差异请通过收料或库存流水处理",
        )

    payload.customer_code = payload.customer_code.strip().upper()
    ensure_customer_operation(db, user, factory_id, payload.customer_code)
    if "customer_po" not in payload.model_fields_set:
        payload.customer_po = order.customer_po
    # Older callers omit weights; absence must not erase an existing snapshot.
    for field in ("net_weight_kg", "gross_weight_kg"):
        if field not in payload.model_fields_set:
            setattr(payload, field, getattr(order, field))
    from app.schemas.carton_weights import CartonPackingWeights
    try:
        CartonPackingWeights(net_weight_kg=payload.net_weight_kg, gross_weight_kg=payload.gross_weight_kg)
    except ValueError as exc:
        raise HTTPException(422, "每箱毛重不能小于净重") from exc
    existing_lines = _order_lines(db, order.id)
    payload.lines = _merge_paper_weights(payload.lines, existing_lines, preserve_positions=True)
    customer = (
        get_active_customer(db, factory_id, payload.customer_code)
        if payload.customer_code != order.customer_code
        else None
    )
    supplier = (
        order_supplier(db, factory_id, payload.supplier_id, order.order_kind)
        if payload.supplier_id and payload.supplier_id != order.supplier_id
        else None
    )
    target_customer_code = customer.customer_code if customer else order.customer_code
    target_customer_name = customer.customer_name if customer else order.customer_name
    target_supplier_id = supplier.id if supplier else order.supplier_id
    target_supplier_name = supplier.supplier_name if supplier else order.supplier_name_snapshot
    target_line_signatures = [
        (
            line.packaging_type,
            line.paper_quality,
            line.specification,
            line.dimension_unit,
            str(Decimal(line.usage_quantity).normalize()) if line.usage_quantity is not None else "",
            line.unit,
            str(Decimal(line.unit_price).normalize()),
            normalize_currency(line.currency),
            line.price_source,
            line.note,
            line.process_note or "",
            rule_json(line) or "",
            str(line.net_weight_kg.normalize()) if line.net_weight_kg is not None else "",
            str(line.gross_weight_kg.normalize()) if line.gross_weight_kg is not None else "",
        )
        for line in payload.lines
    ]
    metadata_changes = {
        name: getattr(payload, name).strip() for name in ("requester_name", "workshop_id")
        if name in payload.model_fields_set and getattr(payload, name).strip() != getattr(order, name)
    }
    if metadata_changes.get("workshop_id"):
        master_data.workshop_snapshot(db, factory_id, metadata_changes["workshop_id"])
    structural_changed = bool(metadata_changes) or any(
        (
            target_customer_code != order.customer_code,
            target_supplier_id != order.supplier_id,
            payload.contract_no != order.contract_no,
            payload.customer_po != order.customer_po,
            payload.item_no != order.item_no,
            payload.product_name != order.product_name,
            payload.net_weight_kg != order.net_weight_kg,
            payload.gross_weight_kg != order.gross_weight_kg,
            payload.product_order_quantity != order.product_order_quantity,
            payload.quantity_basis != order.quantity_basis,
            payload.quantity_basis == "EXPLICIT" and [line.required_quantity for line in payload.lines] != [line.required_quantity for line in existing_lines],
            payload.order_date != order.order_date,
            order.order_kind != "REGULAR" and any(
                new.item_no is not None and new.item_no != old.item_no
                for new, old in zip(payload.lines, existing_lines)
            ),
            target_line_signatures != [_order_line_signature(line) for line in existing_lines],
        )
    )
    target_customer_due_date = payload.customer_due_date if payload.customer_due_date is not None else order.customer_due_date
    manual_plan = order.plan_date_manual if payload.plan_date_manual is None else payload.plan_date_manual
    if manual_plan:
        target_due_date = payload.due_date
        if target_due_date < payload.order_date:
            raise HTTPException(status_code=422, detail="计划交期不能早于下单日期")
    elif target_customer_due_date and payload.quantity_basis == "CALCULATED":
        target_due_date = derive_carton_plan_due_date(payload.order_date, target_customer_due_date, order.safety_lead_days)
    else:
        target_due_date = payload.due_date
    # Existing orders retain their snapshot: changing a date/note must not reapply
    # newly introduced master rules or invalidate a previously selected configuration.
    if structural_changed and order.order_kind == "REGULAR":
        master_data.validate_order(db, factory_id, target_customer_code, payload.contract_no, payload.item_no, customer_po=payload.customer_po, config_id=payload.master_config_id, config_revision=payload.master_config_revision)
    if structural_changed and order.order_kind == "REGULAR":
        _validate_customer_po_identity(db, factory_id, target_customer_code, payload.contract_no, payload.item_no, payload.customer_po, order.id)
    schedule_changed = (
        target_customer_due_date != order.customer_due_date
        or target_due_date != order.due_date
        or payload.note != order.note
    )
    if not structural_changed and not schedule_changed:
        raise HTTPException(status_code=422, detail="订单内容没有发生变化")
    if structural_changed and _order_has_business_activity(db, order):
        raise HTTPException(
            status_code=409,
            detail="订单已有收料或库存流水，只能修改客户交期、自动计划交期和备注",
        )
    if target_supplier_id != order.supplier_id and _order_has_supplier_evidence(db, order):
        raise HTTPException(
            status_code=409,
            detail="订单已有供应商接单、送货或附件记录，不能改派供应商",
        )

    before = {
        "revision": order.revision,
        "customer_code": order.customer_code,
        "contract_no": order.contract_no,
        "customer_po": order.customer_po,
        "item_no": order.item_no,
        "product_order_quantity": order.product_order_quantity,
        "net_weight_kg": order.net_weight_kg,
        "gross_weight_kg": order.gross_weight_kg,
        "order_date": order.order_date,
        "customer_due_date": order.customer_due_date,
        "safety_lead_days": order.safety_lead_days,
        "due_date": order.due_date,
        "note": order.note,
        "lines": [_order_line_signature(line) for line in existing_lines],
        "quantity_basis": order.quantity_basis,
        "required_quantities": [str(line.required_quantity) for line in existing_lines],
    }
    if structural_changed:
        for name, value in metadata_changes.items():
            setattr(order, name, value)
        order.customer_code = target_customer_code
        order.customer_name = target_customer_name
        order.supplier_id = target_supplier_id
        order.supplier_name_snapshot = target_supplier_name
        order.customer_po = payload.customer_po
        order.contract_no = payload.contract_no
        order.item_no = payload.item_no
        order.product_name = payload.product_name
        order.net_weight_kg = payload.net_weight_kg
        order.gross_weight_kg = payload.gross_weight_kg
        order.quantity_basis = payload.quantity_basis
        order.product_order_quantity = payload.product_order_quantity
        order.order_date = payload.order_date
        for index, input_line in enumerate(payload.lines, start=1):
            required_quantity = _input_required(payload, input_line, allow_zero=(index <= len(existing_lines) and existing_lines[index - 1].required_quantity == 0))
            line = existing_lines[index - 1] if index <= len(existing_lines) else CartonOrderLine(
                id=f"CTL-{uuid4().hex}",
                factory_id=factory_id,
                order_id=order.id,
                line_no=index,
            )
            line.line_no = index
            line.customer_code = target_customer_code
            line.contract_no = payload.contract_no
            if order.order_kind == "REGULAR":
                line.item_no = payload.item_no
            elif input_line.item_no is not None:
                line.item_no = input_line.item_no
            elif payload.item_no or not line.item_no:
                line.item_no = payload.item_no
            line.packaging_type = input_line.packaging_type
            line.paper_quality = input_line.paper_quality
            line.specification = input_line.specification
            line.dimension_unit = input_line.dimension_unit
            line.usage_quantity = input_line.usage_quantity
            line.quantity_rule_json = rule_json(input_line)
            line.net_weight_kg = input_line.net_weight_kg
            line.gross_weight_kg = input_line.gross_weight_kg
            line.required_quantity = required_quantity
            line.unit = input_line.unit
            line.unit_price = input_line.unit_price
            line.currency = normalize_currency(input_line.currency)
            line.price_source = input_line.price_source
            line.note = input_line.note
            line.process_note = input_line.process_note or ""
            if index > len(existing_lines):
                db.add(line)
        for line in existing_lines[len(payload.lines):]:
            db.delete(line)

    order.customer_due_date = target_customer_due_date
    order.plan_date_manual = manual_plan
    if structural_changed:
        order.master_config_id = payload.master_config_id
        order.master_config_revision = payload.master_config_revision
    order.due_date = target_due_date
    order.note = payload.note
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_UPDATED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "structural_changed": structural_changed,
            "before": before,
            "after": {
                "revision": order.revision,
                "customer_code": order.customer_code,
                "contract_no": order.contract_no,
                "customer_po": order.customer_po,
                "item_no": order.item_no,
                "product_order_quantity": order.product_order_quantity,
                "net_weight_kg": order.net_weight_kg,
                "gross_weight_kg": order.gross_weight_kg,
                "quantity_basis": order.quantity_basis,
                "required_quantities": [str(line.required_quantity) for line in _order_lines(db, order.id)],
                "order_date": order.order_date,
                "customer_due_date": order.customer_due_date,
                "safety_lead_days": order.safety_lead_days,
                "due_date": order.due_date,
                "note": order.note,
                "lines": target_line_signatures,
            },
        },
    )
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        if commit:
            db.rollback()
        raise HTTPException(status_code=409, detail="订单修改与现有业务数据冲突，请刷新后重试") from exc
    db.refresh(order)
    return order


def submit_order_to_supplier(
    db: Session,
    order_no: str,
    payload: CartonOrderSubmitRequest,
    user: AuthContext,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status == "PENDING_SUPPLIER":
        raise HTTPException(status_code=409, detail="订单已经确认并锁定")
    if order.status not in {"CONFIRMED", "DRAFT"}:
        raise HTTPException(status_code=409, detail="只有待下单且尚未确认锁定的订单可以确认")
    _require_order_complete(db, order)

    if order.order_kind == "REGULAR":
        master_data.validate_order(db, factory_id, order.customer_code, order.contract_no, order.item_no, customer_po=order.customer_po)
    from app.services.carton_schedule_decisions import submission_snapshots
    snapshots = submission_snapshots(db, factory_id, {order.id}) if order.order_kind == "REGULAR" else {}
    previous_status = order.status
    order.status = "PENDING_SUPPLIER"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_SUBMITTED_SUPPLIER",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "previous_status": previous_status,
            "status": order.status,
            "supplier_id": order.supplier_id,
            "supplier_name": order.supplier_name_snapshot,
            "revision": order.revision,
            "schedule_snapshots": snapshots.get(order.id, []),
        },
    )
    if order.order_kind == "REGULAR":
        master_data.seed_first_number_formats(db, factory_id, order, user)
    create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    master_data.sync_history(db, factory_id)
    db.commit()
    db.refresh(order)
    return order


def bulk_submit_orders_to_supplier(
    db: Session,
    payload: CartonOrderBulkSubmitRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> list[CartonOrder]:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders: list[CartonOrder] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        if order.status not in {"CONFIRMED", "DRAFT"}:
            continue
        _require_order_complete(db, order)
        if order.revision != item.expected_revision:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        orders.append(order)

    timestamp = now_text()
    by_supplier = defaultdict(list)
    for order in orders:
        if order.order_kind == "REGULAR":
            by_supplier[order.supplier_id].append(order)
    batches_by_order = {}
    for supplier_orders in by_supplier.values():
        if len(supplier_orders) > 1:
            batch = new_purchase_batch(supplier_orders, timestamp)
            for order, issue_id in zip(supplier_orders, batch["issue_ids"]):
                batches_by_order[order.id] = (batch, issue_id)
    from app.services.carton_schedule_decisions import submission_snapshots
    snapshots = submission_snapshots(db, factory_id, {o.id for o in orders if o.order_kind == "REGULAR"})
    for order in orders:
        if order.order_kind == "REGULAR":
            master_data.validate_order(db, factory_id, order.customer_code, order.contract_no, order.item_no, customer_po=order.customer_po)
        previous_status = order.status
        order.status = "PENDING_SUPPLIER"
        order.revision += 1
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        order.updated_at = timestamp
        _audit(
            db,
            user,
            factory_id,
            "ORDER_SUBMITTED_SUPPLIER",
            "carton_order",
            order.id,
            {
                "order_no": order.order_no,
                "previous_status": previous_status,
                "status": order.status,
                "supplier_id": order.supplier_id,
                "supplier_name": order.supplier_name_snapshot,
                "revision": order.revision,
                "bulk": True, "schedule_snapshots": snapshots.get(order.id, []),
            },
        )
        if order.order_kind == "REGULAR":
            master_data.seed_first_number_formats(db, factory_id, order, user)
        batch, issue_id = batches_by_order.get(order.id, (None, None))
        create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True,
                                    purchase_batch=batch, issue_id=issue_id)

    for supplier_orders in by_supplier.values():
        if len(supplier_orders) > 1:
            batch = batches_by_order[supplier_orders[0].id][0]
            _audit(db, user, factory_id, "PURCHASE_ORDER_BATCH_ISSUED", "carton_purchase_order_batch",
                   batch["id"], {"document_no": batch["document_no"], "issue_ids": batch["issue_ids"],
                                 "order_nos": [order.order_no for order in supplier_orders]})

    master_data.sync_history(db, factory_id)
    db.commit() if commit else db.flush()
    for order in orders:
        db.refresh(order)
    return orders


def cancel_order(
    db: Session,
    order_no: str,
    payload: CartonOrderCancelRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"DRAFT", "CONFIRMED", "PENDING_SUPPLIER"}:
        raise HTTPException(status_code=409, detail="已有收料的订单请按退单流程处理；已结束订单不能重复取消")
    if _order_has_business_activity(db, order):
        raise HTTPException(status_code=409, detail="订单已有收料或库存流水，不能取消")

    previous_status = order.status
    order.status = "CANCELLED"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_CANCELLED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "previous_status": previous_status,
            "revision": order.revision,
        },
    )
    _issue_order_cancellation(db, order, user)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def append_order(
    db: Session,
    order_no: str,
    payload: CartonOrderAppendRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_print_split import guard as print_guard
    print_guard(db, order)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {
        "DRAFT",
        "CONFIRMED",
        "PENDING_SUPPLIER",
        "PARTIALLY_RECEIVED",
        "COMPLETED",
    }:
        raise HTTPException(status_code=409, detail="当前订单状态不能追加")
    if payload.customer_due_date and order.quantity_basis == "CALCULATED":
        try:
            target_due_date = derive_carton_plan_due_date(
                order.order_date,
                payload.customer_due_date,
                order.safety_lead_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        target_customer_due_date = payload.customer_due_date
    else:
        if order.quantity_basis == "CALCULATED" and order.customer_due_date is not None and payload.due_date and payload.due_date != order.due_date:
            raise HTTPException(
                status_code=422,
                detail="已有客户交期的订单必须通过客户交期自动计算计划交期",
            )
        target_customer_due_date = payload.customer_due_date or order.customer_due_date
        target_due_date = payload.due_date or order.due_date
    if target_due_date < order.order_date:
        raise HTTPException(status_code=422, detail="计划交期不能早于下单日期")

    previous_status = order.status
    before_quantity = quantity(order.product_order_quantity) if order.product_order_quantity is not None else None
    before_customer_due_date = order.customer_due_date
    before_due_date = order.due_date
    lines = _order_lines(db, order.id)
    before_required = {line.id: quantity(line.required_quantity) for line in lines}
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        if payload.additional_quantity is not None:
            raise HTTPException(422, "直接填写需求的订单请逐纸品追加，不能以产品数量换算")
        target = _explicit_targets(order, lines, payload.line_quantities, append=True)
        after_quantity = before_quantity
        if order.quantity_basis == "CALCULATED":
            _apply_manual_targets(lines, target, after_quantity)
        for line in lines:
            line.required_quantity = target[line.id]
    else:
        if payload.additional_quantity is None or payload.line_quantities:
            raise HTTPException(422, "按装箱数计算的订单必须填写产品追加数量")
        after_quantity = quantity(before_quantity + payload.additional_quantity)
        for line, demand in zip(lines, paper_requirements(after_quantity, lines)):
            line.required_quantity = quantity(demand)
    order.product_order_quantity = after_quantity
    if previous_status == "COMPLETED":
        received = fulfilled_by_line(db, [line.id for line in lines])
        order.status = "COMPLETED" if all(
            received.get(line.id, Decimal(0)) >= line.required_quantity for line in lines
        ) else "PARTIALLY_RECEIVED"
    order.customer_due_date = target_customer_due_date
    order.due_date = target_due_date
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_APPENDED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "additional_quantity": payload.additional_quantity,
            "quantity_basis": order.quantity_basis,
            "line_labels": {line.id: {"packaging_type": line.packaging_type, "paper_quality": line.paper_quality, "specification": line.specification, "unit": line.unit} for line in lines},
            "before_quantity": before_quantity,
            "after_quantity": after_quantity,
            "before_customer_due_date": before_customer_due_date,
            "after_customer_due_date": order.customer_due_date,
            "safety_lead_days": order.safety_lead_days,
            "before_due_date": before_due_date,
            "after_due_date": order.due_date,
            "before_required": before_required,
            "after_required": {line.id: quantity(line.required_quantity) for line in lines},
            "previous_status": previous_status,
            "status": order.status,
            "revision": order.revision,
        },
    )
    timestamp = now_text()
    db.add(
        CartonException(
            id=f"CEX-{uuid4().hex}",
            factory_id=factory_id,
            exception_no=_new_number("EX"),
            source_type="ORDER",
            source_id=order.id,
            category="ORDER_APPENDED",
            severity="MEDIUM",
            customer_code=order.customer_code,
            customer_name=order.customer_name,
            contract_no=order.contract_no,
            item_no=order.item_no,
            title=f"追加订单 {order.order_no} 待仓库复核",
            description=(
                (f"纸品需求由 {before_required} 调整至 {target}；" if order.quantity_basis == "EXPLICIT" else f"产品订单数量由 {before_quantity} 追加 {payload.additional_quantity} 至 {after_quantity}；") +
                f"原因：{payload.reason}"
            ),
            owner_department="纸箱仓",
            status="OPEN",
            resolution_note="",
            revision=1,
            created_by=user.id,
            created_by_name=user.display_name,
            updated_by=user.id,
            updated_by_name=user.display_name,
            created_at=timestamp,
            updated_at=timestamp,
            resolved_by="",
            resolved_by_name="",
            resolved_at="",
        )
    )
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    if commit:
        db.commit()
        db.refresh(order)
    else:
        db.flush()
    return order


def reduce_order(
    db: Session,
    order_no: str,
    payload: CartonOrderReduceRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        raise HTTPException(status_code=409, detail="减单仅适用于已确认锁定或部分到货的订单")

    before_quantity = quantity(order.product_order_quantity) if order.product_order_quantity is not None else None
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        if payload.reduction_quantity is not None:
            raise HTTPException(422, "直接填写需求的订单请逐纸品减单，不能以产品数量换算")
        reduction_quantity = None
        after_quantity = before_quantity
    else:
        if payload.reduction_quantity is None or payload.line_quantities:
            raise HTTPException(422, "按装箱数计算的订单必须填写产品减单数量")
        reduction_quantity = quantity(payload.reduction_quantity)
        if reduction_quantity > before_quantity:
            raise HTTPException(status_code=422, detail="减单数量不能超过当前订单数量")
        after_quantity = quantity(before_quantity - reduction_quantity)
    lines = _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    posted_received = protected_by_line(db, line_ids)
    fulfilled = fulfilled_by_line(db, line_ids)
    pending_received = _pending_received_by_line(db, line_ids)
    # Pending replacements restore the protected baseline; they do not add original demand.
    pending_received = {key: max(Decimal(0), value - (posted_received.get(key, Decimal(0)) - fulfilled.get(key, Decimal(0)))) for key, value in pending_received.items()}
    protected_quantity = {
        line.id: quantity(
            posted_received.get(line.id, Decimal(0))
            + pending_received.get(line.id, Decimal(0))
        )
        for line in lines
    }
    protected_product_quantity = _protected_product_quantity(
        db,
        order,
        lines,
        posted_received,
        pending_received,
    )
    before_required = {line.id: quantity(line.required_quantity) for line in lines}
    full_return = after_quantity == 0
    after_required = _explicit_targets(order, lines, payload.line_quantities, append=False) if order.quantity_basis == "EXPLICIT" or payload.line_quantities else {
        line.id: quantity(demand) for line, demand in zip(lines,
            [Decimal(0)] * len(lines) if full_return else paper_requirements(after_quantity, lines))
    }
    if order.quantity_basis == "EXPLICIT" or payload.line_quantities:
        full_return = not any(after_required.values())
    protected_violations = [
        line
        for line in lines
        if after_required[line.id] < protected_quantity[line.id]
    ]
    if (protected_product_quantity is not None and after_quantity < protected_product_quantity) or protected_violations:
        details = "；".join(
            f"{line.packaging_type}调整后需求 {after_required[line.id]}，"
            f"已入库及待确认 {protected_quantity[line.id]}"
            for line in protected_violations
        )
        maximum_reduction = max(
            Decimal(0), quantity(before_quantity - protected_product_quantity)
        ) if protected_product_quantity is not None else "请按各纸品已入库及待确认数量核对"
        raise HTTPException(
            status_code=409,
            detail=(
                f"减单数量超过尚未入库的可退范围，当前最大可减 {maximum_reduction}"
                + (f"：{details}" if details else "")
            ),
        )
    if not full_return:
        if order.quantity_basis == "CALCULATED" and payload.line_quantities:
            _apply_manual_targets(lines, after_required, after_quantity)
        for line in lines:
            line.required_quantity = after_required[line.id]

    previous_status = order.status
    if full_return:
        # Cancelled orders retain their original contracted quantities as immutable
        # history. The zero operational balance is recorded in the audit event.
        order.status = "CANCELLED"
    else:
        order.product_order_quantity = after_quantity
        complete = bool(lines) and all(
            fulfilled.get(line.id, Decimal(0)) >= after_required[line.id]
            for line in lines
        )
        order.status = "COMPLETED" if complete else (
            "PARTIALLY_RECEIVED"
            if sum(posted_received.values(), Decimal(0)) > 0
            else "PENDING_SUPPLIER"
        )
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = now_text()
    _audit(
        db,
        user,
        factory_id,
        "ORDER_REDUCED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "reduction_quantity": reduction_quantity,
            "quantity_basis": order.quantity_basis,
            "line_labels": {line.id: {"packaging_type": line.packaging_type, "paper_quality": line.paper_quality, "specification": line.specification, "unit": line.unit} for line in lines},
            "before_quantity": before_quantity,
            "after_quantity": after_quantity,
            "before_required": before_required,
            "after_required": after_required,
            "posted_received": posted_received,
            "pending_received": pending_received,
            "protected_quantity": protected_quantity,
            "protected_product_quantity": protected_product_quantity,
            "previous_status": previous_status,
            "status": order.status,
            "full_return": full_return,
            "revision": order.revision,
        },
    )
    if full_return:
        _issue_order_cancellation(db, order, user)
    if payload.issue_to_supplier and order.status != "CONFIRMED":
        ordinary = [issue for issue in _purchase_order_issues(db, order.id) if not _purchase_order_snapshot(issue).get("replenishment")]
        if ordinary and _purchase_order_pending_change(order, _order_lines(db, order.id), ordinary[0])[0] != "NONE":
            create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)
    db.commit() if commit else db.flush()
    db.refresh(order)
    return order


def return_order(
    db: Session,
    order_no: str,
    payload: CartonOrderReturnRequest,
    user: AuthContext,
) -> CartonOrder:
    factory_id = require_carton_factory(payload.factory_id)
    # A return posts inventory outbounds. Canonical policy (including explicit
    # denies) must protect this write even in legacy authorization rollout mode.
    for permission in ("order_write", "inventory_write"):
        if not any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS):
            raise HTTPException(403, "整单退货需要本厂订单与库存操作权限")
    _lock_receipt_factory(db, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    _guard_no_supplier_transit(db, order)
    if order.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="订单已被其他人更新，请刷新后重试")
    if order.status not in {"PARTIALLY_RECEIVED", "COMPLETED"}:
        raise HTTPException(status_code=409, detail="退单仅用于已发生入库的订单；尚未收料的待下单或已锁定订单请按取消流程停止执行")

    from app.services.carton_supplier_settlement import ensure_open
    from app.services import carton_return_dates
    return_day = carton_return_dates.require_date(payload.return_date)
    lines = _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    pending_receipts = list(
        db.scalars(
            select(CartonReceipt)
            .join(CartonReceiptLine, CartonReceiptLine.receipt_id == CartonReceipt.id)
            .where(
                CartonReceipt.factory_id == factory_id,
                CartonReceipt.status == "PENDING_CONFIRMATION",
                CartonReceiptLine.order_line_id.in_(line_ids),
            )
            .distinct()
        ).all()
    ) if line_ids else []
    if pending_receipts:
        pending_receipt_ids = [receipt.id for receipt in pending_receipts]
        cross_order_line = db.scalar(
            select(CartonReceiptLine.id)
            .where(
                CartonReceiptLine.receipt_id.in_(pending_receipt_ids),
                or_(
                    CartonReceiptLine.order_line_id.is_(None),
                    CartonReceiptLine.order_line_id.not_in(line_ids),
                ),
            )
            .limit(1)
        )
        if cross_order_line:
            raise HTTPException(
                status_code=409,
                detail="该订单存在与其他订单或非正式收料共用的待确认收料单；请先确认该收料单后再退单",
            )
    timestamp = now_text()
    for receipt in pending_receipts:
        receipt.status = "REVERSED"
        receipt.revision += 1
        receipt.updated_at = timestamp

    returned_quantities: dict[str, Decimal] = {}
    movement_ids: list[str] = []
    checked_currencies: set[str] = set()
    for line in lines:
        current = _inventory_balance_for_key(db, factory_id, line.id)
        if current <= 0:
            continue
        _ensure_period_open(db, factory_id, order.customer_code, timestamp)
        movement_id = f"CIM-{uuid4().hex}"
        movement = CartonInventoryMovement(
            id=movement_id,
            factory_id=factory_id,
            order_line_id=line.id,
            customer_code=order.customer_code,
            customer_name=order.customer_name,
            contract_no=order.contract_no,
            item_no=paper_item_no(order, line),
            packaging_type=line.packaging_type,
            paper_quality=line.paper_quality,
            specification=line.specification,
            movement_type="OUTBOUND",
            quantity=quantity(-current),
            unit=line.unit,
            unit_price=line.unit_price,
            currency=line.currency,
            location="",
            document_no=f"RET-{order.order_no}",
            source_type="ORDER_RETURN",
            source_id=order.id,
            source_line_id=f"{order.id}:{line.id}:{order.revision + 1}",
            reversal_of_movement_id=None,
            reason=payload.reason,
            actor_user_id=user.id,
            actor_name=user.display_name,
            occurred_at=timestamp,
        )
        if movement.currency not in checked_currencies:
            carton_return_dates.ensure_date_months_open(db, movement, order.supplier_id, return_day)
            checked_currencies.add(movement.currency)
        movement.unit_price = _issue_cost_price(db, movement)
        movement.issue_kind = "RETURN"
        positions.seed_unallocated(db, factory_id)
        allocations = [{"location_id": row.location_id, "quantity": str(-row.balance)}
                       for row in positions.position_balances(db, factory_id)
                       if row.inventory_key == line.id and row.balance > 0]
        positions.post(db, movement, allocations=allocations)
        carton_return_dates.record(db, user, movement, return_day, reason=payload.reason)
        from app.services.carton_return_collaboration import open_return
        open_return(db, user, movement)
        returned_quantities[line.id] = quantity(current)
        movement_ids.append(movement_id)

    # Cancelling the order also preserves its original all-currency supplier guard.
    ensure_open(db, factory_id, order.supplier_id, return_day[:7])
    previous_status = order.status
    order.status = "CANCELLED"
    order.revision += 1
    order.updated_by = user.id
    order.updated_by_name = user.display_name
    order.updated_at = timestamp
    _audit(
        db,
        user,
        factory_id,
        "ORDER_RETURNED",
        "carton_order",
        order.id,
        {
            "order_no": order.order_no,
            "reason": payload.reason,
            "previous_status": previous_status,
            "voided_pending_receipt_count": len(pending_receipts),
            "returned_quantities": returned_quantities,
            "return_date": return_day,
            "movement_ids": movement_ids,
            "revision": order.revision,
        },
    )
    _issue_order_cancellation(db, order, user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="退单库存流水冲突，请刷新后重试") from exc
    db.refresh(order)
    return order


def _issue_order_cancellation(db: Session, order: CartonOrder, user: AuthContext) -> None:
    ordinary = [issue for issue in _purchase_order_issues(db, order.id)
                if not _purchase_order_snapshot(issue).get("replenishment")]
    if ordinary and not _purchase_order_snapshot(ordinary[0]).get("cancellation"):
        create_purchase_order_issue(db, order, order.revision, user, commit=False, already_locked=True)


def bulk_cancel_orders(
    db: Session,
    payload: CartonOrderBulkCancelRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> list[CartonOrder]:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    orders: list[CartonOrder] = []
    for item in payload.items:
        order = get_order_by_no(db, factory_id, item.order_no)
        ensure_customer_operation(db, user, factory_id, order.customer_code)
        _guard_no_supplier_transit(db, order)
        if order.revision != item.expected_revision:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已更新，请刷新后重试")
        if order.status not in {"DRAFT", "CONFIRMED", "PENDING_SUPPLIER"}:
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已收料或已结束，请按退单流程处理")
        if _order_has_business_activity(db, order):
            raise HTTPException(status_code=409, detail=f"订单 {item.order_no} 已有收料或库存流水，不能批量取消")
        orders.append(order)

    timestamp = now_text()
    for order in orders:
        previous_status = order.status
        order.status = "CANCELLED"
        order.revision += 1
        order.updated_by = user.id
        order.updated_by_name = user.display_name
        order.updated_at = timestamp
        _audit(
            db,
            user,
            factory_id,
            "ORDER_CANCELLED",
            "carton_order",
            order.id,
            {
                "reason": payload.reason,
                "previous_status": previous_status,
                "revision": order.revision,
                "bulk": True,
            },
        )
        _issue_order_cancellation(db, order, user)
    db.commit() if commit else db.flush()
    for order in orders:
        db.refresh(order)
    return orders


def _pending_received_by_line(db: Session, line_ids: list[str]) -> dict[str, Decimal]:
    if not line_ids:
        return {}
    rows = db.execute(
        select(
            CartonReceiptLine.order_line_id,
            func.coalesce(func.sum(CartonReceiptLine.effective_quantity), 0),
        )
        .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
        .where(
            CartonReceipt.status == "PENDING_CONFIRMATION",
            CartonReceiptLine.order_line_id.in_(line_ids),
        )
        .group_by(CartonReceiptLine.order_line_id)
    ).all()
    return {line_id: quantity(total) for line_id, total in rows}


def _posted_received_by_line(db: Session, line_ids: list[str]) -> dict[str, Decimal]:
    if not line_ids:
        return {}
    rows = db.execute(
        select(
            CartonReceiptLine.order_line_id,
            func.coalesce(func.sum(CartonReceiptLine.effective_quantity), 0),
        )
        .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
        .where(
            CartonReceipt.status == "POSTED",
            CartonReceiptLine.order_line_id.in_(line_ids),
        )
        .group_by(CartonReceiptLine.order_line_id)
    ).all()
    return {line_id: quantity(total) for line_id, total in rows}


def _latest_completed_append_baseline(
    db: Session,
    order_id: str,
    *, detail_rows=None,
) -> tuple[Decimal, dict[str, Decimal]] | None:
    detail_rows = detail_rows if detail_rows is not None else db.scalars(
        select(CartonAuditEvent.detail_json)
        .where(
            CartonAuditEvent.entity_type == "carton_order",
            CartonAuditEvent.entity_id == order_id,
            CartonAuditEvent.event_type == "ORDER_APPENDED",
        )
        .order_by(CartonAuditEvent.sequence.desc())
    ).all()
    for detail_json in detail_rows:
        try:
            detail = json.loads(detail_json or "{}")
        except (TypeError, ValueError):
            continue
        if detail.get("previous_status") != "COMPLETED":
            continue
        try:
            baseline_quantity = quantity(Decimal(str(detail["before_quantity"])))
            before_required = {
                str(line_id): quantity(Decimal(str(value)))
                for line_id, value in (detail.get("before_required") or {}).items()
            }
        except (KeyError, TypeError, ValueError):
            continue
        return baseline_quantity, before_required
    return None


def _protected_product_quantity(
    db: Session,
    order: CartonOrder,
    lines: list[CartonOrderLine],
    posted_received: dict[str, Decimal],
    pending_received: dict[str, Decimal],
    *, append_details=None,
) -> Decimal:
    if order.quantity_basis == "EXPLICIT":
        return None
    current_quantity = quantity(order.product_order_quantity)
    protected_cartons = {
        line.id: quantity(
            posted_received.get(line.id, Decimal(0))
            + pending_received.get(line.id, Decimal(0))
        )
        for line in lines
    }
    if not any(amount > 0 for amount in protected_cartons.values()):
        return Decimal(0)

    completed_append_baseline = _latest_completed_append_baseline(db, order.id, detail_rows=append_details)
    protected_candidates: list[Decimal] = []
    for line in lines:
        received_cartons = protected_cartons[line.id]
        if received_cartons <= 0:
            continue
        calculation = paper_rule(line)
        if calculation and calculation.manual_quantity is not None:
            # A deliberately fixed paper quantity is protected separately below;
            # it must never be inverted into a fictitious product capacity.
            continue
        if calculation and calculation.mode == "PER_CARTON":
            parent = lines[calculation.carton_line_no - 1]
            parent_rule = paper_rule(parent)
            if parent_rule and parent_rule.manual_quantity is not None:
                continue
            units_per_carton = quantity(parent.usage_quantity)
            received_cartons = (received_cartons / calculation.per_carton_quantity).to_integral_value(rounding=ROUND_CEILING)
            if completed_append_baseline is not None:
                baseline_quantity, baseline_required = completed_append_baseline
                baseline_cards = baseline_required.get(line.id, paper_requirements(baseline_quantity, lines)[line.line_no - 1])
                original_cartons = (baseline_cards / calculation.per_carton_quantity).to_integral_value(rounding=ROUND_CEILING)
                protected_candidates.append(quantity(baseline_quantity + (received_cartons - original_cartons) * units_per_carton)
                    if received_cartons >= original_cartons else quantity(received_cartons * units_per_carton))
            else:
                protected_candidates.append(quantity(received_cartons * units_per_carton))
            continue
        units_per_carton = quantity(line.usage_quantity)
        if completed_append_baseline is None:
            protected_candidates.append(quantity(received_cartons * units_per_carton))
            continue

        baseline_quantity, baseline_required = completed_append_baseline
        original_cartons = baseline_required.get(
            line.id,
            required_carton_quantity(baseline_quantity, units_per_carton),
        )
        if received_cartons >= original_cartons:
            extra_received_cartons = received_cartons - original_cartons
            protected_candidates.append(
                quantity(baseline_quantity + extra_received_cartons * units_per_carton)
            )
        else:
            # A later receipt reversal can make part of the old completed balance
            # unprotected again; in that case only the cartons still posted count.
            protected_candidates.append(quantity(received_cartons * units_per_carton))

    if not protected_candidates:
        return Decimal(0)
    return min(current_quantity, max(protected_candidates))


def order_out(db: Session, order: CartonOrder, *, usage=None, projection=None) -> CartonOrderOut:
    from app.services.carton_order_split import plans
    from app.services.carton_supplier_portal import acceptance_summary
    lines = projection["lines"] if projection is not None else _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    from app.services.carton_replenishment_receipts import options_by_line, legacy_review_lines
    replenishment_options = projection["options"] if projection is not None else options_by_line(db, order.factory_id, line_ids)
    replenishment_review = projection["review"] if projection is not None else legacy_review_lines(db, order.factory_id, line_ids)
    posted_received = projection["protected"] if projection is not None else protected_by_line(db, line_ids)
    received = projection["received"] if projection is not None else fulfilled_by_line(db, line_ids)
    replenished = projection["replenished"] if projection is not None else replenished_by_line(db, line_ids)
    pending_received = projection["pending"] if projection is not None else _pending_received_by_line(db, line_ids)
    protected_product_quantity = _protected_product_quantity(
        db,
        order,
        lines,
        posted_received,
        {key: max(Decimal(0), value - (posted_received.get(key, Decimal(0)) - received.get(key, Decimal(0)))) for key, value in pending_received.items()},
        append_details=projection["append_details"] if projection is not None else None,
    )
    from app.services.carton_usage import usage_by_key, aggregate_status, LABELS
    if usage is None:
        usage = usage_by_key(db, order.factory_id)
    usage_status = aggregate_status((usage.get(line.id, {}).get("status", "NOT_RECEIVED") for line in lines),
        sum((usage.get(line.id, {}).get("usage", Decimal(0)) for line in lines), Decimal(0)))
    deletion_reason = order_deletion_block_reason(db, order, projection=projection)
    initial_issue = (next((issue for issue in projection["issues"] if issue.document_type == "INITIAL"), None) if projection is not None else db.scalar(select(CartonPurchaseOrderIssue).where(
        CartonPurchaseOrderIssue.order_id == order.id,
        CartonPurchaseOrderIssue.document_type == "INITIAL",
    ).limit(1))) if order.status not in {"DRAFT", "CONFIRMED"} else None
    from app.services.carton_material_correction import records as material_records
    corrections = projection["material_corrections"] if projection is not None else material_records(db, order.factory_id, order.id)
    approved_materials = {row['order_line_id']: row['id'] for row in corrections if row['status'] == 'APPROVED'}
    from app.services.carton_order_split_trace import schedule_split_sources
    from app.services.carton_print_split import order_info as print_order_info
    from app.services.carton_order_division import order_info as division_info
    candidates = {item["replenishment_issue_id"]: item["document_no"]
                  for line in lines for item in replenishment_options.get(line.id, [])}
    if candidates:
        from app.services.carton_replenishment_receipts import used_issue_ids
        used = projection["used_replenishments"] if projection is not None else used_issue_ids(db, order.factory_id, candidates)
        candidates = {key: value for key, value in candidates.items() if key not in used}
    return CartonOrderOut(
        undoable_replenishments=[{"issue_id": key, "document_no": value} for key, value in sorted(candidates.items())],
        order_kind=order.order_kind, requester_name=order.requester_name, workshop_id=order.workshop_id,
        order_split=division_info(db, order),
        print_split=print_order_info(db, order),
        material_corrections=corrections,
        purchase_order_batch=purchase_batch_out(initial_issue) if initial_issue else None,
        supplier_acceptance=acceptance_summary(db, order, lines, projection=projection),
        split_records=projection["plans"] if projection is not None else plans(db, order.factory_id, order.id),
        schedule_split_source=projection.get("schedule_split_source") if projection is not None else schedule_split_sources(db, [order]).get(order.id),
        can_delete=not deletion_reason,
        deletion_block_reason=deletion_reason,
        can_delete_history=(projection["history_imported"] and not deletion_reason) if projection is not None else can_delete_history_order(db, order, block_reason=deletion_reason),
        usage_status=usage_status, usage_status_label=LABELS[usage_status],
        id=order.id,
        factory_id=order.factory_id,
        order_no=order.order_no,
        customer_code=order.customer_code,
        customer_name=order.customer_name,
        supplier_id=order.supplier_id,
        supplier_name=order.supplier_name_snapshot,
        customer_po=order.customer_po,
        contract_no=order.contract_no,
        item_no=order.item_no,
        product_name=order.product_name,
        net_weight_kg=order.net_weight_kg,
        gross_weight_kg=order.gross_weight_kg,
        quantity_basis=order.quantity_basis,
        product_order_quantity=order.product_order_quantity,
        order_date=order.order_date,
        customer_due_date=order.customer_due_date,
        safety_lead_days=order.safety_lead_days,
        due_date=order.due_date,
        plan_date_manual=bool(order.plan_date_manual),
        rush=bool(order.rush),
        rush_reason=order.rush_reason,
        rush_at=order.rush_at,
        rush_ack_at=order.rush_ack_at,
        rush_acknowledged=bool(order.rush and order.rush_ack_at),
        status=order.status,
        note=order.note,
        revision=order.revision,
        created_by=order.created_by,
        created_by_name=order.created_by_name,
        updated_by=order.updated_by,
        updated_by_name=order.updated_by_name,
        created_at=order.created_at,
        updated_at=order.updated_at,
        maximum_reducible_quantity=(max(Decimal(0), quantity(order.product_order_quantity - protected_product_quantity))
                                    if protected_product_quantity is not None else None),
        lines=[
            CartonOrderLineOut(
                item_no=paper_item_no(order, line),
                material_correction_id=approved_materials.get(line.id, ""),
                id=line.id,
                line_no=line.line_no,
                packaging_type=line.packaging_type,
                paper_quality=line.paper_quality,
                specification=line.specification,
                dimension_unit=dimension_unit_for_display(line.dimension_unit, line.specification),
                usage_quantity=line.usage_quantity,
                quantity_rule=rule_data(line),
                net_weight_kg=line.net_weight_kg,
                gross_weight_kg=line.gross_weight_kg,
                required_quantity=line.required_quantity,
                pending_received_quantity=pending_received.get(line.id, Decimal(0)),
                maximum_reducible_quantity=max(Decimal(0), line.required_quantity - max(posted_received.get(line.id, Decimal(0)), received.get(line.id, Decimal(0)) + pending_received.get(line.id, Decimal(0)))),
                received_quantity=received.get(line.id, Decimal(0)),
                replenished_quantity=replenished.get(line.id, Decimal(0)),
                replenishment_options=replenishment_options.get(line.id, []),
                replenishment_review_required=line.id in replenishment_review,
                remaining_quantity=max(
                    Decimal(0), quantity(line.required_quantity - received.get(line.id, Decimal(0)))
                ),
                unit=line.unit,
                unit_price=line.unit_price,
                currency=line.currency,
                price_source=line.price_source,
                note=line.note,
                process_note=line.process_note or "",
            )
            for line in lines
        ],
    )


def readable_order_predicate(user, factory_id, *, receiving=False):
    from app.services.carton_special_requests import can_read_others, allowed
    scope = customer_predicate(user, factory_id, CartonOrder.customer_code)
    if not (can_read_others(user, factory_id) or allowed(user, factory_id, "order_adjust")):
        scope = and_(scope, CartonOrder.created_by == user.id, CartonOrder.status.in_(("DRAFT", "CONFIRMED")))
    if receiving:
        from app.services.carton_customer_assignment import can_receive_all_customers
        if can_receive_all_customers(user, factory_id):
            scope = or_(scope, CartonOrder.status.in_(("PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED")))
    return or_(CartonOrder.order_kind == "REGULAR", scope)


def list_orders(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    status_filter: str | tuple[str, ...] = "",
    due_from: str = "",
    due_to: str = "",
    limit: int = 50,
    offset: int = 0,
    customer_name: str = "", order_from: str = "", order_to: str = "",
    due_filter: str = "ALL", sort: str = "ORDER_DESC", collaboration_filter: str = "ALL",
    statistics: dict | None = None,
    order_kind: str = "REGULAR", order_reader=None, include_regular: bool = True, receiving: bool = False,
    user: AuthContext | None = None,
) -> tuple[int, list[CartonOrder]]:
    query = select(CartonOrder).where(CartonOrder.factory_id == factory_id, CartonOrder.deleted_at.is_(None))
    if order_kind != "ALL":
        query = query.where(CartonOrder.order_kind == order_kind)
    if not include_regular:
        query = query.where(CartonOrder.order_kind != "REGULAR")
    if order_reader is not None:
        query = query.where(readable_order_predicate(order_reader, factory_id, receiving=receiving))
    if user is not None:
        query = query.where(customer_predicate(user, factory_id, CartonOrder.customer_code))
    if customer_code:
        query = query.where(CartonOrder.customer_code == customer_code)
    if customer_name:
        query = query.where(CartonOrder.customer_name == customer_name)
    if order_from:
        query = query.where(CartonOrder.order_date >= order_from)
    if order_to:
        query = query.where(CartonOrder.order_date <= order_to)
    today = business_now().date().isoformat()
    soon = (business_now().date() + timedelta(days=3)).isoformat()
    open_order = CartonOrder.status.notin_(["COMPLETED", "CANCELLED"])
    valid_due = and_(CartonOrder.due_date.is_not(None), CartonOrder.due_date != "")
    due_conditions = {
        "OVERDUE": and_(open_order, valid_due, CartonOrder.due_date < today),
        "TODAY": and_(open_order, CartonOrder.due_date == today),
        "DUE_SOON": and_(open_order, CartonOrder.due_date > today, CartonOrder.due_date <= soon),
        "UPCOMING": and_(open_order, CartonOrder.due_date > soon),
    }
    if due_filter in due_conditions:
        query = query.where(due_conditions[due_filter])
    if status_filter:
        statuses = (status_filter,) if isinstance(status_filter, str) else status_filter
        query = query.where(CartonOrder.status.in_(statuses))
    if due_from:
        query = query.where(CartonOrder.due_date >= due_from)
    if due_to:
        query = query.where(CartonOrder.due_date <= due_to)
    if search:
        # Match the ledger's joined display text, including translated status,
        # cross-field phrases and literal wildcard characters.
        pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        status_label = case({"DRAFT": "草稿", "CONFIRMED": "待下单", "PENDING_SUPPLIER": "已确认锁定",
            "PARTIALLY_RECEIVED": "部分收料", "COMPLETED": "已完成", "CANCELLED": "已取消"},
            value=CartonOrder.status, else_=CartonOrder.status)
        line_text = (CartonOrderLine.packaging_type + " " + CartonOrderLine.paper_quality + " "
            + CartonOrderLine.specification + case((CartonOrderLine.dimension_unit != "", " " + CartonOrderLine.dimension_unit), else_=""))
        searchable_lines = select(CartonOrderLine.order_id, CartonOrderLine.line_no, line_text.label("text")).where(
            CartonOrderLine.factory_id == factory_id).order_by(CartonOrderLine.order_id, CartonOrderLine.line_no).subquery()
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import aggregate_order_by
            material_text = func.string_agg(searchable_lines.c.text, aggregate_order_by(" ", searchable_lines.c.line_no))
        else:
            material_text = func.group_concat(searchable_lines.c.text, " ")
        materials = select(searchable_lines.c.order_id, material_text.label("text")).group_by(searchable_lines.c.order_id).subquery()
        query = query.outerjoin(materials, materials.c.order_id == CartonOrder.id)
        display_text = (CartonOrder.order_no + " " + CartonOrder.customer_name + " " + CartonOrder.contract_no + " "
            + func.coalesce(CartonOrder.customer_po, "") + " " + CartonOrder.product_name + " " + CartonOrder.item_no
            + " " + status_label + " " + func.coalesce(materials.c.text, ""))
        from app.services.carton_order_split_search import destination_predicate
        query = query.where(or_(display_text.ilike(pattern, escape="!"), destination_predicate(db, factory_id, search)))
    if collaboration_filter != "ALL":
        from app.services.carton_supplier_portal import acceptance_order_ids
        matches = acceptance_order_ids(db, list(db.scalars(query)), collaboration_filter)
        query = query.where(CartonOrder.id.in_(matches))
    unpaginated = statistics is None and limit is None and offset == 0
    if statistics is not None:
        selected_ids = query.with_only_columns(CartonOrder.id).subquery()
        totals = db.execute(select(func.count(),
            *(func.sum(case((due_conditions[key], 1), else_=0)) for key in ("OVERDUE", "TODAY", "DUE_SOON")),
            func.sum(case((open_order, 1), else_=0)),
        ).select_from(CartonOrder).where(CartonOrder.id.in_(select(selected_ids.c.id)))).one()
        total = totals[0]
        statistics.update(zip(("overdue", "today", "dueSoon", "pending"), (int(value or 0) for value in totals[1:])))
    elif not unpaginated:
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if limit == 0:
        return int(total), []
    if sort == "DUE_ASC":
        priority = case((~open_order, 5), (~valid_due, 4),
            (CartonOrder.due_date < today, 0), (CartonOrder.due_date == today, 1),
            (CartonOrder.due_date <= soon, 2), else_=3)
        ordering = (priority, CartonOrder.due_date, CartonOrder.order_no)
    elif sort == "DUE_DESC":
        ordering = (CartonOrder.due_date.desc(), CartonOrder.order_no)
    else:
        ordering = (CartonOrder.order_date.desc(), CartonOrder.order_no.desc())
    rows = list(
        db.scalars(
            query.order_by(*ordering)
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return len(rows) if unpaginated else int(total), rows


def _normalized_item_no(value: str) -> str:
    return re.sub(r"[\s._/#()（）+&-]+", "", value).casefold()


def _history_item_match(query: str, candidate: str) -> tuple[str, int] | None:
    if candidate == query:
        return "EXACT", 1000
    length_penalty = min(abs(len(candidate) - len(query)), 25)
    if candidate.startswith(query):
        return "PREFIX", 900 - length_penalty
    if query in candidate:
        return "CONTAINS", 800 - length_penalty
    ratio = SequenceMatcher(None, query, candidate).ratio()
    if ratio < 0.5:
        return None
    return "SIMILAR", int(ratio * 700) - length_penalty


def search_order_history_items(
    db: Session,
    factory_id: str,
    item_no: str,
    *,
    customer_code: str = "",
    limit: int = 8,
    user: AuthContext | None = None,
) -> list[CartonOrderHistorySuggestionOut]:
    factory_id = require_carton_factory(factory_id)
    raw_query = item_no.strip()
    normalized_query = _normalized_item_no(raw_query)
    if not normalized_query:
        raise HTTPException(status_code=422, detail="请输入要查找的历史货号")

    active_customers = dict(
        db.execute(
            select(CartonCustomer.customer_code, CartonCustomer.customer_name).where(
                CartonCustomer.factory_id == factory_id,
                CartonCustomer.status == "ACTIVE",
            )
        ).all()
    )
    if user is not None:
        permitted = set(db.scalars(select(CartonCustomer.customer_code).where(CartonCustomer.factory_id == factory_id,
            customer_predicate(user, factory_id, CartonCustomer.customer_code))))
        active_customers = {code: name for code, name in active_customers.items() if code in permitted}
    if not active_customers:
        return []

    recent_orders = list(
        db.scalars(
            select(CartonOrder)
            .where(
                CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id,
                CartonOrder.status != "CANCELLED",
                CartonOrder.customer_code.in_(list(active_customers)),
            )
            .order_by(CartonOrder.order_date.desc(), CartonOrder.created_at.desc())
            .limit(5000)
        ).all()
    )
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    for order in recent_orders:
        if order.product_order_quantity is None or any((line.usage_quantity is None and not (paper_rule(line) and paper_rule(line).mode == "PER_CARTON")) or line.required_quantity <= 0 or not line.paper_quality or not line.specification for line in _order_lines(db, order.id)):
            continue
        key = (order.customer_code, order.item_no)
        if key not in grouped:
            grouped[key] = {"order": order, "order_count": 0}
        grouped[key]["order_count"] = int(grouped[key]["order_count"]) + 1

    preferred_customer = customer_code.strip()
    ranked: list[tuple[int, str, str, CartonOrder, int]] = []
    for (candidate_customer, candidate_item_no), group in grouped.items():
        matched = _history_item_match(
            normalized_query,
            _normalized_item_no(candidate_item_no),
        )
        if matched is None:
            continue
        match_type, score = matched
        if preferred_customer and candidate_customer == preferred_customer:
            score += 25
        order = group["order"]
        assert isinstance(order, CartonOrder)
        ranked.append(
            (
                score,
                order.order_date,
                order.created_at,
                order,
                int(group["order_count"]),
            )
        )
    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    selected = ranked[:limit]
    selected_order_ids = [row[3].id for row in selected]
    lines_by_order: dict[str, list[CartonOrderLine]] = defaultdict(list)
    if selected_order_ids:
        for line in db.scalars(
            select(CartonOrderLine)
            .where(CartonOrderLine.order_id.in_(selected_order_ids))
            .order_by(CartonOrderLine.order_id, CartonOrderLine.line_no)
        ).all():
            lines_by_order[line.order_id].append(line)

    suggestions: list[CartonOrderHistorySuggestionOut] = []
    for score, _order_date, _created_at, order, order_count in selected:
        matched = _history_item_match(normalized_query, _normalized_item_no(order.item_no))
        assert matched is not None
        match_type, _ = matched
        suggestions.append(
            CartonOrderHistorySuggestionOut(
                item_no=order.item_no,
                customer_code=order.customer_code,
                customer_name=active_customers[order.customer_code],
                product_name=order.product_name,
                latest_order_no=order.order_no,
                latest_contract_no=order.contract_no,
                latest_order_date=order.order_date,
                latest_product_order_quantity=order.product_order_quantity,
                order_count=order_count,
                match_type=match_type,
                match_score=score,
                lines=[
                    CartonOrderHistoryLineOut(
                        line_no=line.line_no,
                        packaging_type=line.packaging_type,
                        paper_quality=line.paper_quality,
                        specification=line.specification,
                        dimension_unit=dimension_unit_for_display(line.dimension_unit, line.specification),
                        usage_quantity=line.usage_quantity,
                        quantity_rule=rule_data(line, reusable=True),
                        net_weight_kg=line.net_weight_kg,
                        gross_weight_kg=line.gross_weight_kg,
                        unit=line.unit,
                        unit_price=line.unit_price,
                        currency=line.currency,
                        price_source=line.price_source,
                        note=line.note,
                        process_note=line.process_note,
                    )
                    for line in lines_by_order[order.id]
                ],
            )
        )
    return suggestions


def _ensure_receipt_capacity(
    db: Session,
    order_lines: dict[str, CartonOrderLine],
    additional: dict[str, Decimal],
) -> None:
    # Call only under the factory lock. Pending documents reserve effective quantities;
    # at confirmation the current document is already included in pending, not added twice.
    line_ids = list(order_lines)
    posted = fulfilled_by_line(db, line_ids)
    pending = _pending_received_by_line(db, line_ids)
    for line_id, line in order_lines.items():
        received = posted.get(line_id, Decimal(0))
        reserved = pending.get(line_id, Decimal(0))
        incoming = additional.get(line_id, Decimal(0))
        if received + reserved + incoming > line.required_quantity:
            order = db.get(CartonOrder, line.order_id)
            label = f"{order.contract_no} / {order.item_no}" if order else "订单"
            raise HTTPException(status_code=409, detail=(
                f"{label} · {line.packaging_type} {line.paper_quality}：累计收料超过订单需求。"
                f"需求 {line.required_quantity}，已入库 {received}，待确认 {reserved}，"
                f"本次新增 {incoming} {line.unit}。请先核对或作废多余的待确认收料单。"
            ))


def _unordered_specification(specification: str, dimension_unit: str) -> str:
    # The unit belongs to the immutable standalone material identity. Never
    # reinterpret existing unmarked stock or duplicate a suffix on re-entry.
    raw = specification.strip()
    stated_unit, base = specification_unit(raw)
    if stated_unit and stated_unit != dimension_unit:
        raise HTTPException(status_code=422, detail="规格中的尺寸单位与所选单位不一致，请核对")
    if specification_unit(base)[0] or re.search(r"\d\s*(?:\[[A-Za-z]+\]|[A-Za-z]{1,12})$", base):
        raise HTTPException(status_code=422, detail="无落单规格只支持cm或in尺寸单位")
    if not base:
        raise HTTPException(status_code=422, detail="无落单入库必须填写有效规格")
    raw = base
    base = re.sub(r"\s*[×xX*]\s*", " × ", raw)
    result = f"{base} [{dimension_unit}]"
    if len(result) > 255:
        raise HTTPException(status_code=422, detail="无落单规格含尺寸单位后不能超过255字")
    return result


def create_receipt(db: Session, payload: CartonReceiptCreate, user: AuthContext) -> CartonReceipt:
    if not payload.post_immediately:
        return _create_receipt(db, payload, user)
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    scope = json.dumps([factory_id, user.id, payload.request_id], separators=(",", ":"))
    event_id = f"CAE-RCP-{hashlib.sha256(scope.encode()).hexdigest()}"
    fingerprint_payload = payload.model_dump(mode="json", exclude={"request_id"})
    if fingerprint_payload.get("legacy_correction_receipt_id") is None:
        fingerprint_payload.pop("legacy_correction_receipt_id", None)
    for paper in fingerprint_payload.get("lines", []):
        if not paper.get("supplier_extra_line_id"):
            paper.pop("supplier_extra_line_id", None)
        if not paper.get("special_source_line_id"):
            paper.pop("special_source_line_id", None)
    fingerprint = hashlib.sha256(json.dumps(fingerprint_payload,
        sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous is not None:
        if json.loads(previous.detail_json).get("request", {}).get("fingerprint") != fingerprint:
            raise HTTPException(status_code=409, detail="本次提交标识已用于不同的收料内容，请核对原入库结果")
        receipt = db.get(CartonReceipt, previous.entity_id)
        ensure_receipt_operation(db, user, factory_id, _receipt_lines(db, receipt.id))
        return receipt
    try:
        receipt = _create_receipt(db, payload, user, commit=False)
        confirm_receipt(db, receipt.id, CartonReceiptConfirmRequest(
            factory_id=factory_id, expected_revision=receipt.revision, split_confirmation=payload.split_confirmation), user, commit=False)
        event = db.scalar(select(CartonAuditEvent).where(
            CartonAuditEvent.entity_id == receipt.id, CartonAuditEvent.event_type == "RECEIPT_CONFIRMED"))
        event.id = event_id
        detail = json.loads(event.detail_json)
        detail["request"] = {"fingerprint": fingerprint}
        event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)
        db.commit()
        db.refresh(receipt)
        return receipt
    except Exception:
        db.rollback()
        raise


def _ensure_delivery_import_evidence(db, factory_id, batch_id):
    if batch_id:
        batch = db.get(CartonImportBatch, batch_id)
        if not batch or batch.factory_id != factory_id or batch.import_type != "DELIVERY_NOTE" or batch.status == "REJECTED":
            raise HTTPException(422, "送货导入批次不存在、已撤回或不属于当前厂区")
        try:
            summary = json.loads(batch.parse_summary_json or "{}")
        except (TypeError, json.JSONDecodeError):
            summary = {}
        if summary.get("parser_version") != DELIVERY_IMPORT_PARSER_VERSION:
            raise HTTPException(409, "历史送货预览未经过完整物料校验，请重新导入原文件后复核")


def _create_receipt(db: Session, payload: CartonReceiptCreate, user: AuthContext, *, commit: bool = True, supplier_shipment_id: str | None = None, corrects_receipt_id: str | None = None, shipment_batch_key: str | None = None, special_request_id: str | None = None, supplier_classified_customers: dict[str, str] | None = None) -> CartonReceipt:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    from app.services.carton_print_split import guard_receipts
    guard_receipts(db, factory_id, [line.order_line_id for line in payload.lines if line.order_line_id])
    receipt_locations = positions.selected_locations(db, factory_id, (
        part.location_id for line in payload.lines for part in line.location_allocations))
    special_sources = {}
    classified_customers = supplier_classified_customers or {}
    if classified_customers and (not supplier_shipment_id or not set(classified_customers).issubset({"__SAMPLE__", "__WORKSHOP_MISC__", "__SUPPLIER_GIFT__"})):
        raise HTTPException(422, "无单分类须沿原供应商送货单核实")
    legacy_correction = None
    if payload.legacy_correction_receipt_id:
        from app.services.carton_special_requests import validate_legacy_correction
        legacy_correction = validate_legacy_correction(db, user, payload)
    extra_ids = {line.supplier_extra_line_id for line in payload.lines if line.supplier_extra_line_id}
    if extra_ids:
        if not supplier_shipment_id:
            raise HTTPException(422, "额外行必须沿原供应商送货单验收")
        from app.models.carton_supplier_portal import SupplierShipmentUnmatchedLine
        valid = set(db.scalars(select(SupplierShipmentUnmatchedLine.id).where(
            SupplierShipmentUnmatchedLine.shipment_id == supplier_shipment_id,
            SupplierShipmentUnmatchedLine.id.in_(extra_ids))))
        if valid != extra_ids or any(line.order_line_id for line in payload.lines if line.supplier_extra_line_id):
            raise HTTPException(422, "额外行归属与原供应商送货单不一致")
    if any(line.special_source_line_id for line in payload.lines):
        if not special_request_id:
            raise HTTPException(422, "特殊需求收料必须沿原需求送货单验收，不可直接入库")
        from app.services.carton_special_requests import validate_receipt_source
        special_sources = validate_receipt_source(db, special_request_id, payload)
    if any(line.source_type == "AD_HOC" for line in payload.lines) and not special_request_id and not supplier_shipment_id and not corrects_receipt_id and not legacy_correction:
        raise HTTPException(422, "无来源到货须先异常核实并关联有效需求，不可直接按样板或赠送入库")
    if any(line.unordered_receipt for line in payload.lines) and not corrects_receipt_id and not legacy_correction:
        raise HTTPException(422, "无来源到货须先异常核实并关联有效需求，不可新建无落单应付")
    has_unordered = any(line.unordered_receipt for line in payload.lines)
    supplier_id = payload.supplier_id
    if has_unordered and not supplier_id:
        supplier_id = db.scalar(select(CartonSupplier.id).where(
            CartonSupplier.factory_id == factory_id,
            CartonSupplier.supplier_code == CARTON_DEFAULT_SUPPLIER_CODE,
            CartonSupplier.status == "ACTIVE"))
        if not supplier_id:
            raise HTTPException(status_code=409, detail="当前厂区尚未配置有效固定纸箱供应商")
    supplier = get_active_supplier(db, factory_id, supplier_id)
    if has_unordered and supplier.supplier_code != CARTON_DEFAULT_SUPPLIER_CODE:
        raise HTTPException(status_code=422, detail="无落单入库只能使用当前厂区固定纸箱供应商")
    _ensure_delivery_import_evidence(db, factory_id, payload.import_batch_id)
    from app.services.carton_supplier_settlement import date_check, ensure_open
    if payload.acceptance_date:
        date_check(payload.acceptance_date)
        ensure_open(db, factory_id, supplier.id, payload.acceptance_date[:7])
    formal_inputs = [line for line in payload.lines if line.source_type == "FORMAL_ORDER"]
    line_ids = [line.order_line_id for line in formal_inputs if line.order_line_id]
    from app.services.carton_material_correction import guard_lines
    guard_lines(db, factory_id, line_ids)
    registered_shipment = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == factory_id,
        SupplierShipment.supplier_id == supplier.id, SupplierShipment.delivery_note_no == payload.delivery_note_no))
    from app.models.carton_special_requests import SpecialShipment
    # One coordinated original note can legitimately contain both formal and
    # special children. Only its exact immutable formal link permits this path.
    from app.models.carton_special_requests import UnifiedDelivery
    from app.services.carton_source_links import delivery_children
    unified_note = db.scalar(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory_id,
        UnifiedDelivery.supplier_id == supplier.id, UnifiedDelivery.delivery_note_no == payload.delivery_note_no))
    unified_formal = bool(unified_note and supplier_shipment_id and
        delivery_children(db, unified_note).get("formal_id") == supplier_shipment_id)
    if not special_request_id and db.scalar(select(SpecialShipment.id).where(SpecialShipment.factory_id == factory_id,
        SpecialShipment.supplier_id == supplier.id, SpecialShipment.delivery_note_no == payload.delivery_note_no)) and not unified_formal:
        raise HTTPException(409, "此送货单已关联样板或车间需求，请沿原需求验收，不可重复入库")
    if registered_shipment and (registered_shipment.id != supplier_shipment_id or registered_shipment.status != "SENT"):
        raise HTTPException(409, "此送货单已由供应商登记，请从供应商协同管理核实实际收到，不可重复人工登记")
    if supplier_shipment_id and (not registered_shipment or registered_shipment.id != supplier_shipment_id):
        raise HTTPException(409, "供应商发货关联与送货单不一致")
    receipt_note_no = payload.delivery_note_no
    if legacy_correction:
        receipt_note_no = f"{legacy_correction.delivery_note_no[:90]}#LC-{uuid4().hex[:16]}"
    if shipment_batch_key:
        import hashlib
        if not registered_shipment or registered_shipment.id != supplier_shipment_id:
            raise HTTPException(409, "分次入库必须关联原供应商送货单")
        receipt_note_no = f"{payload.delivery_note_no[:96]}#B-{hashlib.sha256(shipment_batch_key.encode()).hexdigest()[:16]}"
    if corrects_receipt_id:
        previous = db.get(CartonReceipt, corrects_receipt_id)
        if not registered_shipment or registered_shipment.receipt_id != corrects_receipt_id or not previous or previous.factory_id != factory_id or previous.supplier_id != supplier.id or previous.status != "REVERSED":
            raise HTTPException(409, "更正必须关联本送货单已冲销的上一张收料")
        # Keep vendor note unique and unchanged; internal receipt revisions get a distinct evidence number.
        receipt_note_no = f"{payload.delivery_note_no[:96]}#C-{previous.id[-12:]}"
    if not supplier_shipment_id:
        from app.services.carton_supplier_portal import outstanding
        if any(quantity > 0 for quantity in outstanding(db, line_ids).values()):
            raise HTTPException(409, "本次纸品已有供应商在途发货，请先在供应商协同管理核实，避免重复入库")
    if len(line_ids) != len(set(line_ids)):
        raise HTTPException(status_code=422, detail="同一张收料单不能重复填写同一订单明细")
    order_lines = list(db.scalars(
        select(CartonOrderLine).where(
            CartonOrderLine.factory_id == factory_id,
            CartonOrderLine.id.in_(line_ids),
        )
    ).all()) if line_ids else []
    by_id = {line.id: line for line in order_lines}
    if len(by_id) != len(line_ids):
        raise HTTPException(status_code=422, detail="存在不属于当前厂区或不存在的纸箱订单明细")
    orders = {
        order.id: order
        for order in db.scalars(
            select(CartonOrder).where(CartonOrder.id.in_({line.order_id for line in order_lines}))
        ).all()
    }
    for order in orders.values():
        ensure_receipt_customer(db, user, factory_id, order.customer_code)
    for line in payload.lines:
        if line.source_type != "FORMAL_ORDER":
            ensure_receipt_customer(db, user, factory_id, line.customer_code)
    ineligible_orders = [
        order.order_no
        for order in orders.values()
        if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}
    ]
    if any(order.supplier_id != supplier.id for order in orders.values()):
        raise HTTPException(status_code=422, detail="收料供应商必须与关联订单的供应商一致，请分供应商登记")
    if ineligible_orders:
        raise HTTPException(
            status_code=409,
            detail=f"订单 {', '.join(sorted(ineligible_orders))} 必须先确认并锁定，且保持待收料状态，才能登记收料",
        )
    from app.services.carton_material_correction import latest_approved
    for input_line in formal_inputs:
        line = by_id[input_line.order_line_id]
        correction = latest_approved(db, factory_id, line.id)
        if correction and input_line.material_correction_id != correction['id']:
            raise HTTPException(409, '纸品资料已经双方确认更正，请关闭旧收料草稿，刷新订单后重新核实入库')
        if not line.paper_quality.strip() or not line.specification.strip():
            order = orders[line.order_id]
            if not any(issue.document_type == "LEGACY_BASELINE" for issue in _purchase_order_issues(db, order.id)):
                _require_receipt_material(line)
            before = {"paper_quality": line.paper_quality, "specification": line.specification}
            line.paper_quality = line.paper_quality or input_line.paper_quality.strip()
            line.specification = line.specification or input_line.specification.strip()
            _require_receipt_material(line)
            _audit(db, user, factory_id, "HISTORY_ORDER_MATERIAL_COMPLETED", "carton_order", order.id,
                   {"order_no": order.order_no, "line_id": line.id, "before": before,
                    "after": {"paper_quality": line.paper_quality, "specification": line.specification}})
            order.revision += 1
            order.updated_at = now_text()
            order.updated_by = user.id
            order.updated_by_name = user.display_name
        _require_receipt_material(line)
    _ensure_receipt_capacity(db, by_id, {
        line.order_line_id: quantity(line.received_quantity - line.damaged_quantity
                                     - line.rejected_quantity - line.unusable_quantity)
        for line in formal_inputs
    })
    ad_hoc_customers = {
        customer_code: get_active_customer(db, factory_id, customer_code)
        for customer_code in {
            line.customer_code
            for line in payload.lines
            if line.source_type == "AD_HOC" and not line.unordered_receipt and not line.special_source_line_id and line.customer_code not in classified_customers
        }
    }

    receipt_id = f"CTR-{uuid4().hex}"
    timestamp = now_text()
    receipt = CartonReceipt(
        id=receipt_id,
        factory_id=factory_id,
        receipt_no=_new_number("RC"),
        delivery_note_no=receipt_note_no,
        delivery_date=payload.delivery_date,
        acceptance_date=payload.acceptance_date,
        supplier_id=supplier.id,
        supplier_name_snapshot=supplier.supplier_name,
        import_batch_id=payload.import_batch_id,
        status="PENDING_CONFIRMATION",
        note=payload.note,
        revision=1,
        created_by=user.id,
        created_by_name=user.display_name,
        confirmed_by="",
        confirmed_by_name="",
        created_at=timestamp,
        updated_at=timestamp,
        confirmed_at="",
    )
    db.add(receipt)
    for index, input_line in enumerate(payload.lines, start=1):
        replacement_link = None
        effective = quantity(
            input_line.received_quantity
            - input_line.damaged_quantity
            - input_line.rejected_quantity
            - input_line.unusable_quantity
        )
        if input_line.source_type == "FORMAL_ORDER":
            if input_line.order_line_id is None:
                raise HTTPException(status_code=422, detail="正式订单收料必须关联订单明细")
            order_line = by_id[input_line.order_line_id]
            order = orders[order_line.order_id]
            from app.services.carton_replenishment_receipts import select_link
            replacement_link = select_link(db, factory_id, order_line, effective, input_line.replenishment_issue_id)
            from app.services.carton_material_correction import receipt_specification
            snapshot = {
                "order_line_id": order_line.id,
                "customer_code": order.customer_code,
                "customer_name": order.customer_name,
                "contract_no": order.contract_no,
                "item_no": paper_item_no(order, order_line),
                "packaging_type": order_line.packaging_type,
                "paper_quality": order_line.paper_quality,
                "specification": receipt_specification(db, order_line),
                "unit": order_line.unit,
                "unit_price": (
                    input_line.unit_price
                    if input_line.unit_price is not None
                    else order_line.unit_price
                ),
                "currency": order_line.currency,
            }
        elif input_line.special_source_line_id:
            snapshot = special_sources[input_line.special_source_line_id]
            replacement_link = snapshot.get("special_replenishment_link")
        else:
            customer = ad_hoc_customers.get(input_line.customer_code) if not input_line.unordered_receipt else None
            snapshot = {
                "order_line_id": None,
                "customer_code": "__UNORDERED__" if input_line.unordered_receipt else input_line.customer_code if input_line.customer_code in classified_customers else customer.customer_code,
                "customer_name": "无落单入库" if input_line.unordered_receipt else classified_customers[input_line.customer_code] if input_line.customer_code in classified_customers else customer.customer_name,
                "contract_no": input_line.contract_no if input_line.unordered_receipt or input_line.supplier_extra_line_id else (input_line.contract_no or payload.delivery_note_no),
                "item_no": input_line.item_no,
                "packaging_type": input_line.packaging_type,
                "paper_quality": input_line.paper_quality,
                "specification": _unordered_specification(input_line.specification, input_line.dimension_unit) if input_line.unordered_receipt else input_line.specification,
                "unit": input_line.unit,
                "unit_price": input_line.unit_price or Decimal(0),
                "currency": normalize_currency(input_line.currency),
            }
        if replacement_link:
            if replacement_link["responsibility"] == "SUPPLIER":
                snapshot["unit_price"] = Decimal(replacement_link["inventory_unit_price"])
            else:
                replacement_link["settlement_unit_price"] = str(snapshot["unit_price"])
            replacement_link["inventory_unit_price"] = str(snapshot["unit_price"])
        receipt_line_id = f"CRL-{uuid4().hex}"
        db.add(
            CartonReceiptLine(
                id=receipt_line_id,
                factory_id=factory_id,
                receipt_id=receipt_id,
                line_no=index,
                source_type=input_line.source_type,
                order_line_id=snapshot["order_line_id"],
                customer_code=snapshot["customer_code"],
                customer_name=snapshot["customer_name"],
                contract_no=snapshot["contract_no"],
                item_no=snapshot["item_no"],
                packaging_type=snapshot["packaging_type"],
                paper_quality=snapshot["paper_quality"],
                specification=snapshot["specification"],
                delivered_quantity=input_line.delivered_quantity,
                received_quantity=input_line.received_quantity,
                damaged_quantity=input_line.damaged_quantity,
                rejected_quantity=input_line.rejected_quantity,
                unusable_quantity=input_line.unusable_quantity,
                effective_quantity=effective,
                unit=snapshot["unit"],
                unit_price=snapshot["unit_price"],
                currency=snapshot["currency"],
                location=input_line.location,
                location_allocations_json=json.dumps(positions.validate_allocations(db, factory_id,
                    [a.model_dump(mode="json") for a in input_line.location_allocations], effective, locations=receipt_locations)),
                feedback_note=input_line.feedback_note,
            )
        )
        if snapshot["unit_price"] == 0 and (not replacement_link or replacement_link.get("responsibility") != "SUPPLIER"):
            from app.services.carton_receipt_pricing import EVENT as ZERO_PRICE_EVENT
            _audit(db, user, factory_id, ZERO_PRICE_EVENT, "carton_receipt_line", receipt_line_id,
                   {"receipt_id": receipt_id, "zero_price_kind": input_line.zero_price_kind or "PENDING"})
        if replacement_link:
            from app.services.carton_replenishment_receipts import EVENT as REGULAR_LINK_EVENT
            EVENT = "SPECIAL_RECEIPT_REPLENISHMENT_LINKED" if replacement_link.get("child_request_id") else REGULAR_LINK_EVENT
            _audit(db, user, factory_id, EVENT, "carton_receipt_line", receipt_line_id,
                   {**replacement_link, "receipt_id": receipt_id, "order_line_id": input_line.order_line_id})
        elif input_line.source_type == "FORMAL_ORDER":
            from app.services.carton_replenishment_receipts import NORMAL_EVENT
            _audit(db, user, factory_id, NORMAL_EVENT, "carton_receipt_line", receipt_line_id,
                   {"receipt_id": receipt_id, "order_line_id": input_line.order_line_id, "quantity": str(effective)})
    _audit(
        db,
        user,
        factory_id,
        "RECEIPT_DRAFT_CREATED",
        "carton_receipt",
        receipt_id,
        {
            "delivery_note_no": payload.delivery_note_no,
            "line_count": len(payload.lines),
            "formal_order_line_count": len(formal_inputs),
            "ad_hoc_line_count": len(payload.lines) - len(formal_inputs),
            "inventory_posted": False,
        },
    )
    if legacy_correction:
        _audit(db, user, factory_id, "LEGACY_RECEIPT_REENTERED", "carton_receipt", legacy_correction.id,
            {"replacement_receipt_id": receipt_id, "original_receipt_id": legacy_correction.id})
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该供应商送货单号已经登记") from exc
    db.refresh(receipt)
    return receipt


def _receipt_lines(db: Session, receipt_id: str) -> list[CartonReceiptLine]:
    return list(
        db.scalars(
            select(CartonReceiptLine)
            .where(CartonReceiptLine.receipt_id == receipt_id)
            .order_by(CartonReceiptLine.line_no)
        ).all()
    )


def receipt_out(db: Session, receipt: CartonReceipt) -> CartonReceiptOut:
    from app.services.carton_source_links import receipt_sources
    from app.services.carton_replenishment_receipts import receipt_links, public_link
    links = receipt_links(db, receipt.factory_id)
    receipt_lines = _receipt_lines(db, receipt.id)
    order_line_ids = [line.order_line_id for line in receipt_lines if line.order_line_id]
    order_lines = {line.id: line for line in db.scalars(select(CartonOrderLine).where(
        CartonOrderLine.factory_id == receipt.factory_id, CartonOrderLine.id.in_(order_line_ids))).all()} if order_line_ids else {}
    from app.services.carton_receipt_pricing import declarations
    zero_prices = declarations(db, receipt.factory_id, receipt.id)
    from app.services.carton_price_correction import COST_EVENT
    unpriced_lines = [line.id for line in receipt_lines
                      if line.unit_price == 0 and line.effective_quantity > 0 and zero_prices.get(line.id) != "FREE"]
    pending_costs = {}
    if receipt.status == "POSTED" and unpriced_lines:
        priced = select(CartonAuditEvent.entity_id).where(CartonAuditEvent.factory_id == receipt.factory_id,
            CartonAuditEvent.entity_type == "carton_inventory_movement",
            CartonAuditEvent.event_type.in_(["INVENTORY_PRICE_CONFIRMED", COST_EVENT]))
        pending_costs = dict(db.execute(select(CartonInventoryMovement.source_line_id, CartonInventoryMovement.id).where(
            CartonInventoryMovement.factory_id == receipt.factory_id, CartonInventoryMovement.source_id == receipt.id,
            CartonInventoryMovement.source_type == "RECEIPT", CartonInventoryMovement.movement_type == "INBOUND",
            CartonInventoryMovement.source_line_id.in_(unpriced_lines), CartonInventoryMovement.unit_price == 0,
            CartonInventoryMovement.id.not_in(priced))).all())
    from app.models.carton_special_requests import SpecialReceiptLink, SpecialShipmentLine, SpecialShipment
    special_source = db.execute(select(SpecialShipment.request_id, SpecialShipment.id).join(SpecialShipmentLine,
        SpecialShipmentLine.shipment_id == SpecialShipment.id).join(SpecialReceiptLink,
        SpecialReceiptLink.shipment_line_id == SpecialShipmentLine.id).where(
            SpecialReceiptLink.receipt_line_id.in_([line.id for line in receipt_lines]))).first()
    return CartonReceiptOut(
        **receipt_sources(db, receipt, receipt_lines),
        special_request_id=special_source[0] if special_source else None,
        special_shipment_id=special_source[1] if special_source else None,
        id=receipt.id,
        factory_id=receipt.factory_id,
        receipt_no=receipt.receipt_no,
        delivery_note_no=receipt.delivery_note_no,
        delivery_date=receipt.delivery_date,
        acceptance_date=receipt.acceptance_date,
        supplier_id=receipt.supplier_id,
        supplier_name=receipt.supplier_name_snapshot,
        import_batch_id=receipt.import_batch_id,
        status=receipt.status,
        note=receipt.note,
        revision=receipt.revision,
        created_by=receipt.created_by,
        created_by_name=receipt.created_by_name,
        confirmed_by=receipt.confirmed_by,
        confirmed_by_name=receipt.confirmed_by_name,
        created_at=receipt.created_at,
        updated_at=receipt.updated_at,
        confirmed_at=receipt.confirmed_at,
        lines=[CartonReceiptLineOut.model_validate(line).model_copy(update={**public_link(links.get(line.id)),
            "zero_price_kind": zero_prices.get(line.id, "PENDING" if line.unit_price == 0 else None),
            "pending_cost_movement_id": pending_costs.get(line.id), "unordered_receipt": line.customer_code == "__UNORDERED__",
            "dimension_unit": dimension_unit_for_display(getattr(order_lines.get(line.order_line_id), "dimension_unit", None), line.specification),
            "location_allocations": [CartonLocationAllocation.model_validate(a) for a in json.loads(line.location_allocations_json or "[]")]}) for line in receipt_lines],
    )


def list_receipts(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    limit: int = 50,
    offset: int = 0,
    user: AuthContext | None = None,
    receipt_id: str = "",
    status_filter: str = "",
    date_field: str = "DELIVERY",
    date_from: str = "",
    date_to: str = "",
    sort: str = "DESC",
    business_kind: str = "",
) -> tuple[int, list[CartonReceipt]]:
    query = select(CartonReceipt).where(CartonReceipt.factory_id == factory_id)
    if business_kind:
        from app.models.carton_special_requests import SpecialReceiptLink, SpecialShipmentLine, SpecialShipment, SpecialRequest
        linked = select(CartonReceiptLine.receipt_id).join(SpecialReceiptLink,
            SpecialReceiptLink.receipt_line_id == CartonReceiptLine.id).join(SpecialShipmentLine,
            SpecialShipmentLine.id == SpecialReceiptLink.shipment_line_id).join(SpecialShipment,
            SpecialShipment.id == SpecialShipmentLine.shipment_id).join(SpecialRequest,
            SpecialRequest.id == SpecialShipment.request_id).where(CartonReceiptLine.factory_id == factory_id,
                SpecialReceiptLink.factory_id == factory_id, SpecialRequest.factory_id == factory_id)
        native = select(CartonReceiptLine.receipt_id).join(CartonOrderLine,
            CartonOrderLine.id == CartonReceiptLine.order_line_id).join(CartonOrder,
            CartonOrder.id == CartonOrderLine.order_id).where(CartonReceiptLine.factory_id == factory_id,
            CartonOrder.factory_id == factory_id)
        if business_kind == 'PURCHASE':
            query = query.where(CartonReceipt.id.in_(native.where(CartonOrder.order_kind == 'REGULAR')))
        else:
            from app.models.carton_price_review import CartonPriceReview
            from app.services.carton_source_links import extra_classifications
            extras = db.execute(select(CartonReceiptLine.id, CartonReceiptLine.receipt_id, CartonPriceReview.shipment_id,
                CartonPriceReview.shipment_line_id).join(CartonPriceReview, CartonPriceReview.receipt_line_id == CartonReceiptLine.id)
                .where(CartonReceiptLine.factory_id == factory_id, CartonReceiptLine.order_line_id.is_(None),
                       CartonPriceReview.factory_id == factory_id, CartonPriceReview.source_kind == 'REGULAR')).all()
            classifications = extra_classifications(db, factory_id, {row.shipment_id for row in extras})
            if business_kind == 'LEGACY':
                archived_lines = select(SpecialReceiptLink.receipt_line_id).where(SpecialReceiptLink.factory_id == factory_id)
                classified_lines = [row.id for row in extras if (row.receipt_id, row.shipment_line_id) in classifications]
                unclassified = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id,
                    CartonReceiptLine.order_line_id.is_(None), CartonReceiptLine.id.not_in(archived_lines),
                    CartonReceiptLine.id.not_in(classified_lines))
                query = query.where(CartonReceipt.id.in_(unclassified))
            else:
                extra_ids = {row.receipt_id for row in extras if classifications.get((row.receipt_id, row.shipment_line_id)) == business_kind}
                query = query.where(or_(CartonReceipt.id.in_(native.where(CartonOrder.order_kind == business_kind)),
                    CartonReceipt.id.in_(linked.where(SpecialRequest.kind == business_kind)), CartonReceipt.id.in_(extra_ids)))
    if receipt_id:
        query = query.where(CartonReceipt.id == receipt_id)
    if status_filter:
        query = query.where(CartonReceipt.status == status_filter)
    from app.services.carton_query import date_bounds
    date_bounds(date_from, date_to)  # Reject invalid/inverted date ranges consistently.
    selected_date = CartonReceipt.acceptance_date if date_field == "ACCEPTANCE" else CartonReceipt.delivery_date
    if date_from:
        query = query.where(selected_date >= date_from)
    if date_to:
        query = query.where(selected_date <= date_to)
    if user is not None and not can_receive_all_customers(user, factory_id):
        hidden = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id,
            ~customer_predicate(user, factory_id, CartonReceiptLine.customer_code)) if not unrestricted_customer(user, factory_id) else None
        if hidden is not None:
            query = query.where(CartonReceipt.id.not_in(hidden))
    if customer_code or search:
        line_query = select(CartonReceiptLine.receipt_id).where(CartonReceiptLine.factory_id == factory_id)
        if customer_code:
            line_query = line_query.where(CartonReceiptLine.customer_code == customer_code)
            query = query.where(CartonReceipt.id.in_(line_query))
        if search:
            from app.services.carton_query import literal_pattern
            pattern = literal_pattern(search)
            line_query = line_query.where(
                or_(
                    CartonReceiptLine.customer_name.ilike(pattern, escape="!"),
                    CartonReceiptLine.contract_no.ilike(pattern, escape="!"),
                    CartonReceiptLine.item_no.ilike(pattern, escape="!"),
                    CartonReceiptLine.packaging_type.ilike(pattern, escape="!"),
                    CartonReceiptLine.paper_quality.ilike(pattern, escape="!"),
                    CartonReceiptLine.specification.ilike(pattern, escape="!"),
                    CartonReceiptLine.feedback_note.ilike(pattern, escape="!"),
                )
            )
        if search:
            numbered_orders = select(CartonReceiptLine.receipt_id).join(CartonOrderLine,
                CartonOrderLine.id == CartonReceiptLine.order_line_id).join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id
                ).where(CartonReceiptLine.factory_id == factory_id, CartonOrder.factory_id == factory_id,
                        CartonOrder.order_no.ilike(pattern, escape="!"))
            query = query.where(
                or_(
                    CartonReceipt.id.in_(line_query), CartonReceipt.id.in_(numbered_orders),
                    CartonReceipt.receipt_no.ilike(pattern, escape="!"),
                    CartonReceipt.delivery_note_no.ilike(pattern, escape="!"),
                    CartonReceipt.note.ilike(pattern, escape="!"),
                )
            )
        else:
            query = query.where(CartonReceipt.id.in_(line_query))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(selected_date.is_(None), selected_date.asc() if sort == "ASC" else selected_date.desc(), CartonReceipt.created_at.desc(), CartonReceipt.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return int(total), rows


def _ensure_period_open(db: Session, factory_id: str, customer_code: str, occurred_at: str) -> None:
    db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory_id)
               .values(updated_at=CartonSupplier.updated_at))
    period = ledger_time(occurred_at).strftime("%Y-%m")
    locked = db.scalar(
        select(CartonClosing.period).where(
            CartonClosing.factory_id == factory_id,
            CartonClosing.customer_code == customer_code,
            CartonClosing.period >= period,
            CartonClosing.status == "LOCKED",
        ).order_by(CartonClosing.period.desc()).limit(1)
    )
    if locked:
        raise HTTPException(status_code=409, detail=f"{locked} 已锁账，不能新增或冲销影响该月结存的库存流水；请先由主管从最新锁账月份解锁重核")


def _lock_receipt_factory(db: Session, factory_id: str) -> None:
    # Receipt confirmation, correction and dependent order edits share this lock.
    lock_transaction(db, "carton-inventory", factory_id)
    db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory_id)
               .values(updated_at=CartonSupplier.updated_at))
    db.expire_all()


def _refresh_order_statuses(db: Session, order_ids: set[str], user: AuthContext) -> None:
    if not order_ids:
        return
    orders = list(db.scalars(select(CartonOrder).where(CartonOrder.id.in_(order_ids), CartonOrder.status != "CANCELLED")))
    by_order = {}
    for line in db.scalars(select(CartonOrderLine).where(CartonOrderLine.order_id.in_([order.id for order in orders]))):
        by_order.setdefault(line.order_id, []).append(line)
    received = fulfilled_by_line(db, [line.id for lines in by_order.values() for line in lines])
    for order in orders:
        lines = by_order.get(order.id, [])
        total_received = sum((received.get(line.id, Decimal(0)) for line in lines), Decimal(0))
        complete = bool(lines) and all(received.get(line.id, Decimal(0)) >= line.required_quantity for line in lines)
        new_status = "COMPLETED" if complete else "PARTIALLY_RECEIVED" if total_received > 0 else order.status
        if new_status != order.status:
            order.status = new_status
            order.revision += 1
            order.updated_by = user.id
            order.updated_by_name = user.display_name
            order.updated_at = now_text()


def confirm_receipt(
    db: Session,
    receipt_id: str,
    payload: CartonReceiptConfirmRequest,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonReceipt:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    receipt = db.get(CartonReceipt, receipt_id)
    if receipt is None or receipt.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="收料单不存在")
    if receipt.status == "POSTED":
        return receipt
    if receipt.status != "PENDING_CONFIRMATION":
        raise HTTPException(status_code=409, detail="当前收料单状态不能确认")
    if receipt.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="收料单已被其他人更新，请刷新后重试")
    _ensure_delivery_import_evidence(db, factory_id, receipt.import_batch_id)
    from app.services.carton_supplier_settlement import date_check, ensure_open
    if receipt.acceptance_date:
        date_check(receipt.acceptance_date)
    ensure_open(db, factory_id, receipt.supplier_id, (receipt.acceptance_date or now_text()[:10])[:7])
    lines = _receipt_lines(db, receipt.id)
    ensure_receipt_operation(db, user, factory_id, lines)
    if not lines:
        raise HTTPException(status_code=409, detail="收料单没有可确认的明细")
    from app.services.carton_replenishment_receipts import receipt_links, select_link, EVENT
    replacement_links = receipt_links(db, factory_id)
    # Validate the whole receipt before posting any line, including legacy drafts.
    if any(line.effective_quantity > 0 and (line.unit_price is None or not line.unit_price.is_finite() or line.unit_price < 0) for line in lines):
        raise HTTPException(422, "入库单价须为有效的非负数，暂未定价请填 0")
    from app.services.carton_receipt_pricing import declarations
    zero_prices = declarations(db, factory_id, receipt.id)
    timestamp = now_text()
    formal_lines = [line for line in lines if line.source_type == "FORMAL_ORDER"]
    order_line_ids = [line.order_line_id for line in formal_lines if line.order_line_id]
    from app.services import carton_order_split as splits
    split_preview = splits.validate_receipt_confirmation(db, factory_id,
        [{"order_line_id": line.order_line_id, "effective_quantity": line.effective_quantity} for line in formal_lines], payload.split_confirmation)
    if len(order_line_ids) != len(formal_lines):
        raise HTTPException(status_code=409, detail="正式收料明细缺少订单关联，请联系管理员修复数据")
    order_lines = {
        line.id: line
        for line in db.scalars(
            select(CartonOrderLine).where(
                CartonOrderLine.factory_id == factory_id,
                CartonOrderLine.id.in_(order_line_ids),
            )
        ).all()
    } if order_line_ids else {}
    if len(order_lines) != len(order_line_ids):
        raise HTTPException(status_code=409, detail="收料单关联的订单明细已不存在")
    receipt_orders = {
        order.id: order
        for order in db.scalars(
            select(CartonOrder).where(CartonOrder.id.in_({line.order_id for line in order_lines.values()}))
        ).all()
    }
    ineligible_orders = [
        order.order_no
        for order in receipt_orders.values()
        if order.status not in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}
    ]
    if any(order.supplier_id != receipt.supplier_id for order in receipt_orders.values()):
        raise HTTPException(status_code=409, detail="原收料供应商与关联订单不一致，请先更正收料单")
    if ineligible_orders:
        raise HTTPException(
            status_code=409,
            detail=f"订单 {', '.join(sorted(ineligible_orders))} 当前未处于已确认锁定的待收料状态，不能确认入库",
        )
    from app.services.carton_material_correction import guard_lines
    guard_lines(db, factory_id, order_lines.keys())
    for order_line in order_lines.values():
        _require_receipt_material(order_line)
    _ensure_receipt_capacity(db, order_lines, {})
    for line in formal_lines:
        existing = replacement_links.get(line.id)
        checked = select_link(db, factory_id, order_lines[line.order_line_id], line.effective_quantity,
                              existing["replenishment_issue_id"] if existing else None, exclude_receipt=receipt.id)
        if checked and not existing:
            # Legacy unlinked drafts must be reviewed again; never silently change their payable basis.
            raise HTTPException(409, "收料草稿未关联补单，请作废后按具体补单重新登记")
    order_ids: set[str] = set()
    movements, free_prices = [], []
    checked_customers = set()
    for line in lines:
        if line.customer_code not in checked_customers:
            _ensure_period_open(db, factory_id, line.customer_code, timestamp)
            checked_customers.add(line.customer_code)
        if line.source_type == "FORMAL_ORDER":
            order_line = order_lines[line.order_line_id]
            order_ids.add(order_line.order_id)
        if line.effective_quantity <= 0:
            continue
        movement = CartonInventoryMovement(
                id=f"CIM-{uuid4().hex}",
                factory_id=factory_id,
                order_line_id=line.order_line_id,
                customer_code=line.customer_code,
                customer_name=line.customer_name,
                contract_no=line.contract_no,
                item_no=line.item_no,
                packaging_type=line.packaging_type,
                paper_quality=line.paper_quality,
                specification=line.specification,
                movement_type="INBOUND",
                quantity=line.effective_quantity,
                unit=line.unit,
                unit_price=line.unit_price,
                currency=line.currency,
                location=line.location,
                document_no=receipt.delivery_note_no,
                source_type="RECEIPT",
                source_id=receipt.id,
                source_line_id=line.id,
                reversal_of_movement_id=None,
                reason=(
                    "非正式/打板收料经人工确认后入库"
                    if line.source_type == "AD_HOC"
                    else "正式订单收料经人工确认后入库"
                ),
                actor_user_id=user.id,
                actor_name=user.display_name,
                occurred_at=timestamp,
            )
        movements.append((movement, json.loads(line.location_allocations_json or "[]"), line.location))
        if line.unit_price == 0 and (zero_prices.get(line.id) == "FREE" or replacement_links.get(line.id, {}).get("responsibility") == "SUPPLIER"):
            free_prices.append((movement.id, zero_prices.get(line.id) == "FREE"))
    positions.post_receipts(db, factory_id, movements)
    for movement_id, free in free_prices:
        _audit(db, user, factory_id, "INVENTORY_PRICE_CONFIRMED", "carton_inventory_movement", movement_id,
               {"unit_price": "0", "reason": "免费赠送，确认零应付" if free else "供应商责任免费换补，原出库库存成本为零", "zero_price_confirmed": True})
    receipt.status = "POSTED"
    receipt.revision += 1
    receipt.confirmed_by = user.id
    receipt.confirmed_by_name = user.display_name
    receipt.confirmed_at = timestamp
    receipt.updated_at = timestamp
    if receipt.import_batch_id:
        import_batch = db.get(CartonImportBatch, receipt.import_batch_id)
        if import_batch is not None and import_batch.factory_id == factory_id:
            import_batch.status = "CONFIRMED"
    db.flush()
    _refresh_order_statuses(db, order_ids, user)
    _audit(
        db,
        user,
        factory_id,
        "RECEIPT_CONFIRMED",
        "carton_receipt",
        receipt.id,
        {
            "delivery_note_no": receipt.delivery_note_no,
            "movement_count": sum(1 for line in lines if line.effective_quantity > 0),
            "formal_order_line_count": len(formal_lines),
            "ad_hoc_line_count": len(lines) - len(formal_lines),
            "included_in_month_end": True,
        },
    )
    db.flush()
    splits.allocate_receipt(db, receipt, formal_lines, split_preview, user)
    try:
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该收料单已确认或库存流水已生成") from exc
    db.refresh(receipt)
    return receipt


def _movement_key(movement: CartonInventoryMovement) -> str:
    return positions.inventory_key(movement)


def _inventory_balance_for_key(
    db: Session,
    factory_id: str,
    movement_key: str,
) -> Decimal:
    return sum(
        (
            row.quantity
            for row in db.scalars(
                select(CartonInventoryMovement).where(
                    CartonInventoryMovement.factory_id == factory_id
                )
            ).all()
            if _movement_key(row) == movement_key
        ),
        Decimal(0),
    )


def _movement_out(movement: CartonInventoryMovement, balance: Decimal, *, return_dates=None) -> CartonInventoryMovementOut:
    from app.services.carton_return_dates import info
    return CartonInventoryMovementOut(
        **{
            column: getattr(movement, column)
            for column in CartonInventoryMovementOut.model_fields
            if column not in {"balance", "cost_status", "cost_currency", "cost_amount", "cost_unit_price", "return_date", "return_date_basis", "return_posting_date"}
        },
        **info(movement, return_dates or {}),
        balance=quantity(balance),
    )


def list_movements(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    limit: int = 100,
    offset: int = 0,
) -> tuple[int, list[CartonInventoryMovementOut]]:
    all_rows = ordered_ledger_rows(db, factory_id)
    from app.services.carton_return_dates import dates
    return_dates = dates(db, factory_id)
    balances: dict[str, Decimal] = defaultdict(Decimal)
    with_balances: list[CartonInventoryMovementOut] = []
    normalized_search = search.lower()
    for row in all_rows:
        key = _movement_key(row)
        balances[key] += row.quantity
        if customer_code and row.customer_code != customer_code:
            continue
        if normalized_search and normalized_search not in " ".join(
            (
                row.document_no,
                row.customer_name,
                row.contract_no,
                row.item_no,
                row.packaging_type,
                row.paper_quality,
                row.specification,
                row.location,
            )
        ).lower():
            continue
        with_balances.append(_movement_out(row, balances[key], return_dates=return_dates))
    with_balances.reverse()
    return len(with_balances), with_balances[offset : offset + limit]


def _inventory_locations(db: Session, factory_id: str) -> dict[str, tuple[str, int]]:
    locations: dict[str, tuple[str, int]] = {}
    for event in db.scalars(
        select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "INVENTORY_LOCATION_CHANGED",
        ).order_by(CartonAuditEvent.sequence)
    ):
        detail = json.loads(event.detail_json)
        reference = db.get(CartonInventoryMovement, detail.get("reference_movement_id", ""))
        key = _movement_key(reference) if reference is not None and reference.factory_id == factory_id else detail.get("inventory_key")
        if key:
            locations[key] = (detail["to_location"], event.sequence)
    return locations


def inventory_balances(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
) -> list[CartonInventoryBalanceOut]:
    rows = ordered_ledger_rows(db, factory_id)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    latest: dict[str, CartonInventoryMovement] = {}
    latest_inbound: dict[str, str] = {}
    locations = _inventory_locations(db, factory_id)
    physical_locations = defaultdict(list)
    for position in positions.position_balances(db, factory_id):
        if position.balance > 0:
            physical_locations[position.inventory_key].append(position.latest_location)
    for key, labels in physical_locations.items():
        summary = labels[0] if len(labels) == 1 else f"{len(labels)} 个仓位（详见分仓明细）"
        locations[key] = (summary, locations.get(key, ("", 0))[1])
    for row in rows:
        if customer_code and row.customer_code != customer_code:
            continue
        key = _movement_key(row)
        totals[key] += row.quantity
        latest[key] = row
        if row.movement_type == "INBOUND" or (row.source_type == "HISTORY_INVENTORY" and row.movement_type == "ADJUSTMENT" and row.quantity > 0):
            latest_inbound[key] = row.occurred_at
    return [
        CartonInventoryBalanceOut(
            inventory_key=key,
            factory_id=row.factory_id,
            customer_code=row.customer_code,
            customer_name=row.customer_name,
            contract_no=row.contract_no,
            item_no=row.item_no,
            order_line_id=row.order_line_id,
            packaging_type=row.packaging_type,
            paper_quality=row.paper_quality,
            specification=row.specification,
            unit=row.unit,
            balance=quantity(totals[key]),
            latest_location=locations.get(key, (row.location, 0))[0],
            location_revision=locations.get(key, (row.location, 0))[1],
            latest_movement_id=row.id,
            latest_document_no=row.document_no,
            latest_movement_at=row.occurred_at,
            latest_inbound_at=latest_inbound.get(key),
        )
        for key, row in latest.items()
    ]


def relocate_inventory(db: Session, payload: CartonInventoryRelocateRequest, user: AuthContext) -> CartonInventoryBalanceOut:
    # Compatibility for older clients: only an unambiguous whole-position move.
    from app.schemas.carton_positions import PositionTransfer
    _lock_receipt_factory(db, payload.factory_id)
    reference = db.get(CartonInventoryMovement, payload.reference_movement_id)
    if reference is None or reference.factory_id != payload.factory_id:
        raise HTTPException(404, "库存结存记录不存在")
    positions.seed_unallocated(db, payload.factory_id)
    matches = [row for row in positions.position_balances(db, payload.factory_id)
               if row.inventory_key == _movement_key(reference) and row.balance > 0]
    if len(matches) != 1:
        raise HTTPException(409, "该库存已分仓，请刷新页面后按具体仓位调仓")
    source = matches[0]
    legacy_revision = _inventory_locations(db, payload.factory_id).get(source.inventory_key, ("", 0))[1]
    if legacy_revision != payload.expected_location_revision:
        raise HTTPException(409, "仓位已更新，请刷新后操作")
    from app.models.carton_positions import CartonLocation
    target = db.scalar(select(CartonLocation).where(CartonLocation.factory_id == payload.factory_id,
        CartonLocation.warehouse == "默认仓", CartonLocation.bin_code == payload.location.strip().upper()))
    if target is None:
        master_data.require_manage(db, user, payload.factory_id, "默认仓")
        target = positions.create_location(db, payload.factory_id, "默认仓", payload.location)
    positions.transfer(db, PositionTransfer(factory_id=payload.factory_id, request_id=uuid4().hex,
        position_key=source.position_key, expected_position_revision=source.position_revision,
        location_id=target.id, quantity=source.balance, note=payload.note), user)
    # Transfer commits its own transaction. Read the resulting balance and cost
    # together under the same lock used by the normal balance endpoint.
    from app.services.carton_inventory_money import annotate_balances
    _lock_receipt_factory(db, payload.factory_id)
    balances = annotate_balances(db, payload.factory_id, inventory_balances(db, payload.factory_id))
    return next(row for row in balances if row.inventory_key == source.inventory_key)


def _prepare_inventory_movement(
    db: Session,
    payload: CartonInventoryMovementCreate,
    user: AuthContext,
) -> tuple[CartonInventoryMovement, Decimal, CartonAuditEvent]:
    factory_id = require_carton_factory(payload.factory_id)
    if payload.movement_type == "ADJUSTMENT":
        raise HTTPException(409, "库存账实差异请从“库存管理 → 库存盘点”按仓位登记实盘数量。")
    from app.services.carton_order_split import PREFIX, target_origin
    if payload.order_line_id and payload.order_line_id.startswith(PREFIX):
        if not target_origin(db, factory_id, payload.order_line_id):
            raise HTTPException(404, "拆分库存不属于当前厂区")
        reference = db.scalar(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == factory_id,
            CartonInventoryMovement.order_line_id == payload.order_line_id).order_by(CartonInventoryMovement.occurred_at.desc(), CartonInventoryMovement.id.desc()))
        if not reference:
            raise HTTPException(404, "拆分库存尚未由仓库确认")
        payload = payload.model_copy(update={"order_line_id": None, "reference_movement_id": reference.id})
    order_line: CartonOrderLine | None = None
    reference: CartonInventoryMovement | None = None
    if payload.order_line_id:
        order_line = db.get(CartonOrderLine, payload.order_line_id)
        if order_line is None or order_line.factory_id != factory_id:
            raise HTTPException(status_code=404, detail="纸箱订单明细不存在")
        order = db.get(CartonOrder, order_line.order_id)
        if order is None:
            raise HTTPException(status_code=409, detail="纸箱订单主记录不存在")
        movement_key = order_line.id
        customer_code = order.customer_code
        customer_name = order.customer_name
        contract_no = order.contract_no
        item_no = paper_item_no(order, order_line)
        packaging_type = order_line.packaging_type
        paper_quality = order_line.paper_quality
        specification = order_line.specification
        unit = order_line.unit
        unit_price = order_line.unit_price
        currency = order_line.currency
    else:
        reference = db.get(CartonInventoryMovement, payload.reference_movement_id)
        if reference is None or reference.factory_id != factory_id:
            raise HTTPException(status_code=404, detail="库存结存引用流水不存在")
        movement_key = _movement_key(reference)
        customer_code = reference.customer_code
        customer_name = reference.customer_name
        contract_no = reference.contract_no
        item_no = reference.item_no
        packaging_type = reference.packaging_type
        paper_quality = reference.paper_quality
        specification = reference.specification
        unit = reference.unit
        unit_price = reference.unit_price
        currency = reference.currency
    timestamp = now_text()
    _ensure_period_open(db, factory_id, customer_code, timestamp)
    current = _inventory_balance_for_key(db, factory_id, movement_key)
    current_location = _inventory_locations(db, factory_id).get(movement_key)
    signed_quantity = -payload.quantity
    if current < payload.quantity:
        raise HTTPException(status_code=409, detail="库存不足，不能出库")
    movement_id = f"CIM-{uuid4().hex}"
    movement = CartonInventoryMovement(
        id=movement_id,
        factory_id=factory_id,
        order_line_id=order_line.id if order_line is not None else reference.order_line_id,
        customer_code=customer_code,
        customer_name=customer_name,
        contract_no=contract_no,
        item_no=item_no,
        packaging_type=packaging_type,
        paper_quality=paper_quality,
        specification=specification,
        movement_type=payload.movement_type,
        quantity=quantity(signed_quantity),
        unit=unit,
        unit_price=unit_price,
        currency=currency,
        location=current_location[0] if current_location else payload.location or (reference.location if reference is not None else ""),
        document_no=payload.document_no,
        source_type="MANUAL",
        source_id=movement_id,
        source_line_id=movement_id,
        reversal_of_movement_id=None,
        reason=payload.reason,
        issue_kind=payload.issue_kind,
        workshop_id=payload.workshop_id,
        workshop_name=master_data.workshop_snapshot(db, factory_id, payload.workshop_id),
        actor_user_id=user.id,
        actor_name=user.display_name,
        occurred_at=timestamp,
    )
    movement.unit_price = _issue_cost_price(db, movement)
    from app.services.carton_supplier_settlement import movement_guard, return_supplier
    if movement.issue_kind == "RETURN" and not return_supplier(db, movement):
        raise HTTPException(status_code=409, detail="该库存无法确定供应商，暂不能登记退供应商；请先核实原收料来源。库存尚未扣减。")
    from app.services import carton_return_dates
    return_day = carton_return_dates.require_date(payload.return_date) if carton_return_dates.is_return(movement) else None
    movement_guard(db, movement, return_date=return_day)
    positions.post(db, movement, location_id=payload.location_id, legacy_location=movement.location)
    if return_day:
        carton_return_dates.record(db, user, movement, return_day, reason=payload.reason)
        from app.services.carton_return_collaboration import open_return
        open_return(db, user, movement)
    event = _audit(db, user, factory_id, "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", movement.id, {"movement_type": movement.movement_type, "quantity": movement.quantity})
    return movement, quantity(current + signed_quantity), event


def _issue_cost_price(db: Session, movement: CartonInventoryMovement) -> Decimal:
    valuation = load_valuation(db, movement.factory_id)
    key = cost_key(movement)
    balance = valuation.balances.get(key)
    if not balance or balance.quantity < abs(movement.quantity):
        raise HTTPException(status_code=409, detail="当前物料、单位和币种的计价库存不足")
    if any(cost_key(row) == key for row, _ in valuation.errors):
        raise HTTPException(status_code=409, detail="该物料历史计价异常，请先核对后再出库或调整")
    return (balance.amount / balance.quantity).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def _inventory_request(
    db: Session,
    payload: CartonInventoryMovementCreate | CartonInventoryBulkCreate | CartonOrderStockReturnRequest,
    user: AuthContext,
    kind: str,
) -> tuple[str, str, list[CartonInventoryMovementOut] | None]:
    factory_id = require_carton_factory(payload.factory_id)
    # Serialize lookup and write together, including retries after timeout/restart.
    _lock_receipt_factory(db, factory_id)
    scope = json.dumps([factory_id, user.id, payload.request_id], separators=(",", ":"))
    event_id = f"CAE-REQ-{hashlib.sha256(scope.encode()).hexdigest()}"

    def canonical(value):
        if isinstance(value, Decimal):
            return format(value.quantize(QUANTITY_QUANTUM), "f")
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return value

    body = canonical(payload.model_dump(exclude={"request_id"}))
    if body.get("return_date") is None:
        body.pop("return_date", None)  # Preserve successful pre-date request fingerprints.
    fingerprint = hashlib.sha256(json.dumps([kind, body], sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous is None:
        return event_id, fingerprint, None
    evidence = json.loads(previous.detail_json).get("request", {})
    if evidence.get("fingerprint") != fingerprint:
        raise HTTPException(status_code=409, detail="本次提交标识已用于不同的库存操作，请核对原操作结果")
    return event_id, fingerprint, [CartonInventoryMovementOut.model_validate(row) for row in evidence["result"]]


def _record_inventory_request(
    event: CartonAuditEvent,
    event_id: str,
    fingerprint: str,
    result: list[CartonInventoryMovementOut],
) -> None:
    # Add retry evidence to the existing business audit, atomically with its movements.
    # The audit's unique ID is the durable request receipt; no extra visible log entry.
    event.id = event_id
    detail = json.loads(event.detail_json)
    detail["request"] = {"fingerprint": fingerprint, "result": [row.model_dump(mode="json") for row in result]}
    event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)


def create_inventory_movement(
    db: Session,
    payload: CartonInventoryMovementCreate,
    user: AuthContext,
) -> CartonInventoryMovementOut:
    event_id, fingerprint, replay = _inventory_request(db, payload, user, "single")
    if replay is not None:
        db.commit()
        return replay[0]
    movement, balance, event = _prepare_inventory_movement(db, payload, user)
    from app.services.carton_return_dates import dates
    result = _movement_out(movement, balance, return_dates=dates(db, payload.factory_id))
    _record_inventory_request(event, event_id, fingerprint, [result])
    db.commit()
    return result


def create_inventory_movements_bulk(
    db: Session,
    payload: CartonInventoryBulkCreate,
    user: AuthContext,
) -> list[CartonInventoryMovementOut]:
    event_id, fingerprint, replay = _inventory_request(db, payload, user, "bulk")
    if replay is not None:
        db.commit()
        return replay
    return _post_inventory_movements_bulk(db, payload, user, event_id, fingerprint)


def _post_inventory_movements_bulk(
    db: Session,
    payload: CartonInventoryBulkCreate,
    user: AuthContext,
    event_id: str,
    fingerprint: str,
) -> list[CartonInventoryMovementOut]:
    factory_id = require_carton_factory(payload.factory_id)
    prepared: list[tuple[CartonInventoryMovement, Decimal, CartonAuditEvent]] = []
    for item in payload.items:
        prepared.append(
            _prepare_inventory_movement(
                db,
                CartonInventoryMovementCreate(
                    request_id=payload.request_id,
                    factory_id=factory_id,
                    order_line_id=item.order_line_id,
                    reference_movement_id=item.reference_movement_id,
                    movement_type="OUTBOUND",
                    quantity=item.quantity,
                    location=item.location,
                    location_id=item.location_id,
                    issue_kind=payload.issue_kind,
                    return_date=payload.return_date,
                    workshop_id=item.workshop_id or payload.workshop_id,
                    document_no=payload.document_no,
                    reason=payload.reason,
                ),
                user,
            )
        )
        db.flush()
    event = _audit(
        db,
        user,
        factory_id,
        "INVENTORY_BULK_OUTBOUND_CREATED",
        "carton_inventory_batch",
        payload.document_no,
        {
            "reason": payload.reason,
            "movement_ids": [movement.id for movement, _, _ in prepared],
            "line_count": len(prepared),
        },
    )
    from app.services.carton_return_dates import dates
    return_dates = dates(db, factory_id)
    result = [_movement_out(movement, balance, return_dates=return_dates) for movement, balance, _ in prepared]
    _record_inventory_request(event, event_id, fingerprint, result)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="批量出库流水冲突，请刷新库存后重试") from exc
    return result


def _require_order_stock_return_permissions(user: AuthContext, factory_id: str) -> None:
    if not all(any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS) for permission in ("read", "order_write", "inventory_write")):
        raise HTTPException(403, "订单退货须具备本厂订单和库存操作权限")


def _stock_return_order(db: Session, user: AuthContext, factory_id: str, order_no: str) -> CartonOrder:
    _require_order_stock_return_permissions(user, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    return order


def _order_stock_return_preview(db: Session, order: CartonOrder) -> dict:
    from app.services.carton_supplier_settlement import return_supplier

    blockers: list[str] = []
    lines: list[dict] = []
    evidence = []
    if order.status not in {"PARTIALLY_RECEIVED", "COMPLETED"}:
        blockers.append("只有已发生入库的订单可退货")
    else:
        papers = {line.id: line for line in _order_lines(db, order.id)}
        supplier_check: dict[str, bool] = {}
        balances = [row for row in positions.position_balances(db, order.factory_id, order.customer_code)
                    if row.inventory_key in papers and row.balance > 0]
        balances.sort(key=lambda row: (papers[row.inventory_key].line_no, row.latest_location, row.location_id))
        for position in balances:
            paper = papers[position.inventory_key]
            if paper.id not in supplier_check:
                movement = db.get(CartonInventoryMovement, position.latest_movement_id)
                supplier_check[paper.id] = bool(movement and return_supplier(db, movement))
            line_blockers = [] if supplier_check[paper.id] else ["供应商来源未核实，请先核对原收料"]
            line = {
                "order_line_id": paper.id,
                "location_id": position.location_id,
                "location_label": position.latest_location,
                "packaging_type": paper.packaging_type,
                "paper_quality": paper.paper_quality,
                "specification": paper.specification,
                "dimension_unit": dimension_unit_for_display(paper.dimension_unit, paper.specification),
                "unit": paper.unit,
                "safe_quantity": format(quantity(0 if line_blockers else position.balance), "f"),
                "blockers": line_blockers,
            }
            lines.append(line)
            evidence.append([line, position.position_revision])
        if not lines:
            blockers.append("本单暂无可退库存，请核对已确认入库数量及仓位")
    fingerprint = hashlib.sha256(json.dumps([order.id, order.revision, evidence],
                                            ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {
        "order_no": order.order_no, "revision": order.revision, "status": order.status,
        "source_fingerprint": fingerprint, "blockers": blockers, "lines": lines,
    }


def preview_order_stock_return(db: Session, factory_id: str, order_no: str, user: AuthContext) -> dict:
    factory_id = require_carton_factory(factory_id)
    return _order_stock_return_preview(db, _stock_return_order(db, user, factory_id, order_no))


def submit_order_stock_return(
    db: Session, order_no: str, payload: CartonOrderStockReturnRequest, user: AuthContext, *, refresh_actor,
) -> list[CartonInventoryMovementOut]:
    from app.services.identity_policy import lock_mutation
    from app.services.carton_return_dates import require_date

    factory_id = require_carton_factory(payload.factory_id)
    _require_order_stock_return_permissions(user, factory_id)
    lock_mutation(db)
    _lock_receipt_factory(db, factory_id)
    user = refresh_actor()
    order = _stock_return_order(db, user, factory_id, order_no)
    event_id, fingerprint, replay = _inventory_request(db, payload, user, f"order-stock-return:{order.id}")
    if replay is not None:
        db.commit()
        return replay

    preview = _order_stock_return_preview(db, order)
    if order.revision != payload.expected_revision or preview["source_fingerprint"] != payload.source_fingerprint:
        raise HTTPException(409, "订单或仓位库存已变化，请重新核对，本次未扣减库存")
    positions_by_key = {(line["order_line_id"], line["location_id"]): Decimal(line["safe_quantity"])
                        for line in preview["lines"]}
    if any(line.quantity > positions_by_key.get((line.order_line_id, line.location_id), Decimal(0))
           for line in payload.lines):
        raise HTTPException(409, "所选纸品或仓位的可退库存不足，请重新核对")

    batch = CartonInventoryBulkCreate(
        factory_id=factory_id, request_id=payload.request_id, document_no=f"RET-{order.order_no}-{event_id[-20:]}",
        reason=payload.reason, issue_kind="RETURN", return_date=require_date(payload.return_date),
        items=payload.model_dump()["lines"],
    )
    return _post_inventory_movements_bulk(db, batch, user, event_id, fingerprint)


def list_inventory_flow_summary(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    date_from: str = "",
    date_to: str = "",
) -> list[CartonInventoryFlowSummaryOut]:
    reversed_receipts = set(db.scalars(select(CartonReceipt.id).where(
        CartonReceipt.factory_id == factory_id, CartonReceipt.status == "REVERSED")))
    groups = {}
    for row in ordered_ledger_rows(db, factory_id):
        day = ledger_time(row.occurred_at).date().isoformat()
        if row.movement_type not in {"INBOUND", "OUTBOUND"}:
            continue
        if row.source_type == "RECEIPT" and row.source_id in reversed_receipts:
            continue
        if (customer_code and row.customer_code != customer_code) or (date_from and day < date_from) or (date_to and day > date_to):
            continue
        key = (day, row.customer_code, row.customer_name, row.movement_type)
        group = groups.setdefault(key, {"documents": set(), "lines": 0, "quantity": Decimal(0)})
        group["documents"].add(row.document_no)
        group["lines"] += 1
        group["quantity"] += row.quantity
    return [CartonInventoryFlowSummaryOut(business_date=key[0], customer_code=key[1], customer_name=key[2],
        movement_type=key[3], document_count=len(value["documents"]), line_count=value["lines"],
        quantity=quantity(abs(value["quantity"])))
        for key, value in sorted(groups.items(), key=lambda pair: (-date.fromisoformat(pair[0][0]).toordinal(), pair[0][2], pair[0][3]))]



def reverse_receipt(
    db: Session, receipt_id: str, payload: CartonReceiptReverseRequest, user: AuthContext,
) -> CartonReceipt:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    receipt = db.get(CartonReceipt, receipt_id)
    if receipt is None or receipt.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="收料单不存在")
    if receipt.revision != payload.expected_revision or receipt.status not in {"PENDING_CONFIRMATION", "POSTED"}:
        raise HTTPException(status_code=409, detail="收料单状态或版本已变化，请刷新后重试")
    from app.services.carton_supplier_settlement import receipt_guard
    receipt_guard(db, receipt)
    from app.services.carton_special_stock import receipt_dependency_guard
    receipt_dependency_guard(db, receipt)
    previous_status = receipt.status
    lines = _receipt_lines(db, receipt.id)
    ensure_receipt_operation(db, user, factory_id, lines)
    if previous_status == "PENDING_CONFIRMATION" and len(payload.reason) < 4:
        raise HTTPException(status_code=422, detail="作废待确认收料单须填写至少 4 个字的原因")
    timestamp = now_text()
    reversals = []
    if previous_status == "POSTED":
        from app.services.carton_order_split import guard_order_change
        for line in lines:
            paper = db.get(CartonOrderLine, line.order_line_id) if line.order_line_id else None
            if paper:
                guard_order_change(db, db.get(CartonOrder, paper.order_id))
        movements = list(db.scalars(select(CartonInventoryMovement).where(
            CartonInventoryMovement.factory_id == factory_id,
            CartonInventoryMovement.source_type == "RECEIPT",
            CartonInventoryMovement.source_id == receipt.id,
            CartonInventoryMovement.movement_type == "INBOUND",
        )))
        expected = {line.id: line for line in lines if line.effective_quantity > 0}
        if len(movements) != len(expected) or {row.source_line_id for row in movements} != set(expected):
            raise HTTPException(status_code=409, detail="原收料明细与入库流水不一致，请先核对数据")
        balances = {}
        for original in movements:
            if original.quantity != expected[original.source_line_id].effective_quantity:
                raise HTTPException(status_code=409, detail="原收料数量与入库流水不一致，请先核对数据")
            _ensure_period_open(db, factory_id, original.customer_code, original.occurred_at)
            _ensure_period_open(db, factory_id, original.customer_code, timestamp)
            if db.scalar(select(CartonInventoryMovement.id).where(
                CartonInventoryMovement.reversal_of_movement_id == original.id,
            )):
                raise HTTPException(status_code=409, detail="原入库流水已冲销，请刷新后重试")
            key = _movement_key(original)
            if key not in balances:
                balances[key] = _inventory_balance_for_key(db, factory_id, key)
            balances[key] -= original.quantity
            if balances[key] < 0:
                raise HTTPException(status_code=409, detail="冲销后库存不足，请先核对后续出库；本次整单未作任何更改")
            reversal_id = f"CIM-{uuid4().hex}"
            snapshot = {name: getattr(original, name) for name in (
                "factory_id", "order_line_id", "customer_code", "customer_name", "contract_no",
                "item_no", "packaging_type", "paper_quality", "specification", "unit", "unit_price", "currency", "location",
            )}
            reversal = CartonInventoryMovement(
                **snapshot, id=reversal_id, movement_type="REVERSAL", quantity=-original.quantity,
                document_no=f"REV-{receipt.receipt_no}", source_type="REVERSAL", source_id=original.id,
                source_line_id=reversal_id, reversal_of_movement_id=original.id, reason=payload.reason,
                actor_user_id=user.id, actor_name=user.display_name, occurred_at=timestamp,
            )
            reversal.workshop_id = original.workshop_id
            reversal.workshop_name = original.workshop_name
            reversal.issue_kind = original.issue_kind
            positions.post(db, reversal, reverse=original)
            reversals.append(reversal)
            _audit(db, user, factory_id, "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement", original.id,
                   {"reversal_id": reversal_id, "receipt_id": receipt.id, "reason": payload.reason})
    # The original header/lines and confirmed timestamps remain available as evidence.
    receipt.status = "REVERSED"
    receipt.revision += 1
    receipt.updated_at = timestamp
    db.flush()
    order_line_ids = [line.order_line_id for line in lines if line.order_line_id]
    sample_ids = {line.id for line in lines if line.source_type == "AD_HOC"}
    if sample_ids:
        order_line_ids.extend(event.entity_id for event in db.scalars(select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_SAMPLE_LINKED",
            CartonAuditEvent.entity_type == "carton_order_line")).all()
            if json.loads(event.detail_json).get("sample_receipt_line_id") in sample_ids)
    order_ids = set(db.scalars(select(CartonOrderLine.order_id).where(
        CartonOrderLine.factory_id == factory_id, CartonOrderLine.id.in_(order_line_ids),
    )))
    if previous_status == "POSTED":
        for order_id in order_ids:
            order = db.get(CartonOrder, order_id)
            if order and order.status in {"COMPLETED", "PARTIALLY_RECEIVED", "PENDING_SUPPLIER"}:
                before_revision = order.revision
                order_lines = _order_lines(db, order.id)
                received = fulfilled_by_line(db, [line.id for line in order_lines])
                if not any(received.values()):
                    order.status = "PENDING_SUPPLIER"
                else:
                    _refresh_order_statuses(db, {order.id}, user)
                if order.revision == before_revision:
                    order.revision += 1
                order.updated_by, order.updated_by_name, order.updated_at = user.id, user.display_name, timestamp
        valuation = load_valuation(db, factory_id)
        affected = {cost_key(row) for row in reversals}
        if any(cost_key(row) in affected for row, _ in valuation.errors):
            raise HTTPException(status_code=409, detail="冲销后库存金额无法对平，请先核对后续出库；本次整单未作任何更改")
    _audit(db, user, factory_id, "RECEIPT_REVERSED", "carton_receipt", receipt.id, {
        "receipt_no": receipt.receipt_no, "delivery_note_no": receipt.delivery_note_no,
        "previous_status": previous_status, "reason": payload.reason,
        "reversal_ids": [row.id for row in reversals], "order_ids": sorted(order_ids),
    })
    from app.services.carton_supplier_portal import reopen_reversed_shipment
    reopen_reversed_shipment(db, receipt, user, payload.reason)
    from app.services.carton_special_requests import receipt_reversed
    receipt_reversed(db, receipt, user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="收料单已被处理，请刷新后重试") from exc
    db.refresh(receipt)
    return receipt


def reverse_inventory_movement(
    db: Session,
    movement_id: str,
    payload: CartonInventoryReversalRequest,
    user: AuthContext,
) -> CartonInventoryMovementOut:
    factory_id = require_carton_factory(payload.factory_id)
    lock_transaction(db, "carton-inventory", factory_id)
    original = db.get(CartonInventoryMovement, movement_id)
    if original is None or original.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="库存流水不存在")
    if original.source_type in {"ORDER_REPLENISHMENT", "SPECIAL_REPLENISHMENT"}:
        raise HTTPException(409, "补单出库已关联供应商补单，不能通过普通库存冲销取消")
    if original.source_type in {"ORDER_SPLIT", "SPLIT_REVERSAL"}:
        raise HTTPException(409, "拆单归属调整须整组撤销，不能单独冲销一侧库存")
    if original.source_type == "STOCKTAKE":
        raise HTTPException(409, "盘点差异已入账，请按实际库存重新盘点。")
    from app.services.carton_return_collaboration import reversal_guard
    reversal_guard(db, original)
    from app.services.carton_supplier_settlement import movement_guard
    movement_guard(db, original)
    if original.movement_type in {"INBOUND", "REVERSAL"}:
        raise HTTPException(status_code=409, detail="收料入库须通过收料冲销流程处理，当前流水不能直接冲销")
    if db.scalar(
        select(CartonInventoryMovement.id).where(
            CartonInventoryMovement.reversal_of_movement_id == original.id
        )
    ):
        raise HTTPException(status_code=409, detail="该库存流水已经冲销")
    timestamp = now_text()
    _ensure_period_open(db, factory_id, original.customer_code, timestamp)
    current = _inventory_balance_for_key(db, factory_id, _movement_key(original))
    if current - original.quantity < 0:
        raise HTTPException(status_code=409, detail="冲销后库存将小于 0，请先核对后续出库，或按实际库存办理盘点")
    reversal_id = f"CIM-{uuid4().hex}"
    reversal = CartonInventoryMovement(
        id=reversal_id,
        factory_id=factory_id,
        order_line_id=original.order_line_id,
        customer_code=original.customer_code,
        customer_name=original.customer_name,
        contract_no=original.contract_no,
        item_no=original.item_no,
        packaging_type=original.packaging_type,
        paper_quality=original.paper_quality,
        specification=original.specification,
        movement_type="REVERSAL",
        quantity=-original.quantity,
        unit=original.unit,
        unit_price=original.unit_price,
        currency=original.currency,
        location=original.location,
        document_no=f"REV-{original.document_no}",
        source_type="REVERSAL",
        source_id=original.id,
        source_line_id=reversal_id,
        reversal_of_movement_id=original.id,
        reason=payload.reason,
        actor_user_id=user.id,
        actor_name=user.display_name,
        occurred_at=timestamp,
    )
    reversal.workshop_id = original.workshop_id
    reversal.workshop_name = original.workshop_name
    reversal.issue_kind = original.issue_kind
    positions.post(db, reversal, reverse=original)
    _audit(db, user, factory_id, "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement", original.id, {"reversal_id": reversal_id, "reason": payload.reason})
    db.flush()
    valuation = load_valuation(db, factory_id)
    if any(cost_key(row) == cost_key(reversal) for row, _ in valuation.errors):
        raise HTTPException(status_code=409, detail="冲销后库存金额无法对平，请先核对或冲销后续出库记录")
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该库存流水已经冲销") from exc
    db.refresh(reversal)
    from app.services.carton_return_dates import dates
    return _movement_out(reversal, current - original.quantity, return_dates=dates(db, factory_id))


_OLD_ITEM_DUPLICATE_SUGGESTION = "同合同、客户PO和货号存在多行正单，请先确认是重复还是分批需求；不会自动合并"
_SO_DUPLICATE_SUGGESTION = "合同、货号和 SO#/Reference 相同，待人工确认是否重复或分批；核实前暂停标记和下单"


def _project_item_schedule_rows(batch_id: str, summary: dict[str, object]) -> None:
    """Expose independent actions for repeated SO rows without rewriting import evidence."""
    rows = [row for row in summary.get("rows", []) if isinstance(row, dict) and row.get("template") == "unified-item"]
    keys = [identity(row) for row in rows]
    counts = Counter(key for row, key in zip(rows, keys) if key and tracked(row))
    effective_po_versions = {SCHEDULE_360_FALLBACK_VERSION, SCHEDULE_IMPORT_PARSER_VERSION,
        "schedule-item-source-customer-po-v8", "schedule-item-360-shipping-fallback-v9",
        "schedule-item-shipping-split-source-v7", "schedule-item-amendment-v6", "schedule-item-effective-po-v5"}
    legacy = summary.get("parser_version") not in effective_po_versions | {"schedule-item-so-identity-v4-complete"}
    before_po_fallback = summary.get("parser_version") not in effective_po_versions
    for row, key in zip(rows, keys):
        duplicate = bool(key and counts[key] > 1)
        row["schedule_batch_id"] = batch_id
        row["schedule_identity_duplicate"] = duplicate
        row["schedule_identity"] = operation_identity(row, batch_id, True) if duplicate else key
        legacy_key = legacy_identity(row)
        so_key = key if normalized(row.get("source_reference")) else legacy_key
        row["schedule_identity_aliases"] = sorted({legacy_key, so_key} - {row["schedule_identity"]})
        if legacy or duplicate:
            # Old snapshots used the three-field key. Current audit decisions,
            # remapped per SO, are the only authority for the live mark state.
            row["manual_ordered"] = False
        if legacy and not duplicate and key and row.get("schedule_change") == "REVIEW_REQUIRED":
            # v2 could merge SO rows in either this or the preceding batch.
            row["schedule_change"] = "BASELINE"
            row["legacy_match_stale"] = True
        if legacy and row.get("suggestion") == _OLD_ITEM_DUPLICATE_SUGGESTION:
            if duplicate:
                row["suggestion"] = _SO_DUPLICATE_SUGGESTION
            else:
                # The old P/O# collision was not an SO collision. Matching in a
                # stored preview cannot be rerun without the source workbook.
                row.update(match_status="MISSING_ORDER", schedule_change="BASELINE",
                           suggestion="旧批次曾按 P/O#: 判重；此行 SO 不同，可继续操作。请核对现有订单，重新导入原文件可刷新匹配结果",
                           legacy_match_stale=True)
        if legacy and row.get("source_reference") and row.get("order_id"):
            # v2 could match P/O#: to an unrelated SO. Explicit source links
            # remain available separately through remapped audit evidence.
            for field in ("order_id", "order_no", "order_status", "match_basis", "date_difference"):
                row.pop(field, None)
            if row.get("schedule_section") == "PENDING":
                row.update(match_status="MISSING_ORDER", procurement_state="NEEDS_ORDER",
                           suggestion="旧批次曾按 P/O#: 关联订单；请按 SO 核对现有订单，重新导入原文件可刷新匹配结果",
                           legacy_match_stale=True)
        if before_po_fallback and not row.get("source_reference") and row.get("customer_po") and row.get("order_id"):
            for field in ("order_id", "order_no", "order_status", "match_basis", "date_difference"):
                row.pop(field, None)
            row.update(match_status="MISSING_ORDER", procurement_state="NEEDS_ORDER", legacy_match_stale=True,
                       suggestion="旧批次未按备用 P/O 区分来源，请重新核对原订单或导入原文件刷新匹配")
    if legacy and rows:
        summary["review_count"] = sum(row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required", False) for row in rows)
        summary["matched_count"] = sum(row.get("match_status") == "MATCHED" for row in rows)


def _project_weekly_import_summary(batch_id: str, parse_summary):
    if not isinstance(parse_summary, dict):
        return
    _project_item_schedule_rows(batch_id, parse_summary)
    for row in parse_summary.get("rows", []):
        if isinstance(row, dict) and row.get("match_basis") == "CONTRACT_ITEM_QUANTITY_PACKING":
            for field in ("order_id", "order_no", "order_status"):
                row.pop(field, None)


def import_batch_out(batch: CartonImportBatch, *, duplicate: bool = False, summary_only: bool = False) -> CartonImportBatchOut:
    try:
        parse_summary = json.loads(batch.parse_summary_json or "{}")
    except (TypeError, json.JSONDecodeError):
        parse_summary = {"message": "历史导入批次的解析摘要无法读取，请重新导入原文件"}
    if batch.import_type == "WEEKLY_SCHEDULE" and isinstance(parse_summary, dict):
        from app.services.carton_schedule_display_evidence import present_batch

        parse_summary = present_batch(parse_summary, rows=not summary_only)
    if summary_only:
        keys = {"sheet_warning_count", "row_count", "matched_count", "issue_count", "reminder_count", "advance_days", "schedule_customer", "review_count", "change_counts"}
        from app.services.carton_schedule_coverage import compact_coverage
        coverage = compact_coverage(parse_summary.get("schedule_coverage")) if isinstance(parse_summary, dict) else None
        parse_summary = {key: value for key, value in parse_summary.items() if key in keys} if isinstance(parse_summary, dict) else {}
        if coverage: parse_summary["schedule_coverage"] = coverage
        return CartonImportBatchOut.model_validate(batch).model_copy(update={"parse_summary": parse_summary, "detail_loaded": False})
    if batch.import_type == "WEEKLY_SCHEDULE":
        _project_weekly_import_summary(batch.id, parse_summary)
    if batch.import_type == "DELIVERY_NOTE" and parse_summary.get("parser_version") != DELIVERY_IMPORT_PARSER_VERSION:
        parse_summary["material_review_required"] = True
        for row in parse_summary.get("rows", []):
            row.update(match_status="REVIEW_REQUIRED", suggestion="历史预览缺少原始物料校验证据，请重新导入原文件")
            row.pop("order_line_id", None)
        parse_summary["matched_count"] = 0
    return CartonImportBatchOut.model_validate(batch).model_copy(
        update={"parse_summary": parse_summary, "duplicate": duplicate}
    )


def _create_import_exceptions(
    db: Session,
    batch: CartonImportBatch,
    parse_summary: dict[str, object],
    user: AuthContext, *, decisions=None,
) -> int:
    created = 0
    timestamp = now_text()
    for row in parse_summary.get("rows", []):
        if not isinstance(row, dict):
            continue
        match_status = str(row.get("match_status") or "")
        if batch.import_type == "INSPECTION_SCHEDULE":
            reminder_status = str(row.get("reminder_status") or "")
            inspection_exception = {
                "MISSING_ORDER": ("INSPECTION_ORDER_MISSING", "HIGH", "下周查货合同未找到纸箱订单"),
                "AMBIGUOUS": ("INSPECTION_ORDER_AMBIGUOUS", "HIGH", "下周查货合同存在多个候选订单"),
                "INVALID_DATE": ("INSPECTION_DATE_INVALID", "MEDIUM", "查货合同的验货日期无法识别"),
                "OVERDUE": ("INSPECTION_DELIVERY_OVERDUE", "HIGH", "纸箱最迟交货日已逾期"),
                "DUE_SOON": ("INSPECTION_DELIVERY_DUE", "HIGH", "纸箱最迟交货日临近"),
                "UPCOMING": ("INSPECTION_DELIVERY_REMINDER", "MEDIUM", "下周查货纸箱交货提醒"),
            }.get(reminder_status)
            if inspection_exception is None:
                continue
            category, severity, title = inspection_exception
        else:
            if batch.import_type == "WEEKLY_SCHEDULE":
                change = str(row.get("schedule_change") or "")
                section = str(row.get("schedule_section") or "PENDING")
                decision = (decisions or {}).get(row.get("schedule_identity"))
                if decision and decision["batch_id"] == batch.id:
                    if not decision["changes"] or decision["change_batch_id"] != batch.id:
                        continue
                    if "退单" in decision["changes"]:
                        category, severity, title = "SCHEDULE_CANCELLED_AFTER_ORDER", "HIGH", "下单后业务排期退单"
                    elif "数量" in decision["changes"]:
                        category, severity, title = "QUANTITY_MISMATCH", "MEDIUM", "下单后业务排期改量"
                    else:
                        category, severity, title = "SCHEDULE_DATE_MISMATCH", "MEDIUM", PLACED_DATE_EXCEPTION_TITLE
                elif change == "CANCELLED_AFTER_ORDER":
                    category, severity, title = "SCHEDULE_CANCELLED_AFTER_ORDER", "HIGH", "已下单业务订单转入取消单区"
                elif change == "CANCELLED":
                    category, severity, title = "SCHEDULE_CANCELLED", "MEDIUM", "业务订单转入取消单区"
                elif section in {"CANCELLED", "SHIPPED"}:
                    continue
                elif match_status == "REVIEW_REQUIRED":
                    # The business schedule already shows this row-level review
                    # warning; it is not a separate warehouse work item.
                    continue
                elif row.get("manual_ordered") and match_status == "MISSING_ORDER":
                    continue
                elif change == "NEW" and not row.get("manual_ordered") and not row.get("order_id"):
                    category = "SCHEDULE_NEW_ORDER"
                    severity = "MEDIUM"
                    title = "业务排期新增待下单订单" if match_status == "MISSING_ORDER" else "业务排期新增订单待核对"
                else:
                    category = ""
            else:
                category = ""
            if not category:
                if match_status == "MATCHED":
                    continue
                if match_status == "MISSING_ORDER":
                    category = "MISSING_ORDER" if batch.import_type == "WEEKLY_SCHEDULE" else "RECEIPT_UNMATCHED"
                    severity = "MEDIUM" if batch.import_type == "WEEKLY_SCHEDULE" else "HIGH"
                    title = "周排期未找到正式纸箱订单" if batch.import_type == "WEEKLY_SCHEDULE" else "送货明细未找到订单纸品"
                elif match_status == "QUANTITY_MISMATCH":
                    category = "QUANTITY_MISMATCH"
                    severity = "MEDIUM"
                    title = "排期数量与纸箱订单数量不一致"
                elif match_status == "DATE_MISMATCH":
                    category = "SCHEDULE_DATE_MISMATCH"
                    severity = "MEDIUM"
                    title = "业务走货期与纸箱订单客户交期不一致"
                elif match_status == "REVIEW_REQUIRED":
                    category = "RECEIPT_REVIEW_REQUIRED"
                    severity = "MEDIUM"
                    title = "送货明细待人工确认"
                else:
                    category = "AMBIGUOUS_MATCH"
                    severity = "MEDIUM"
                    title = "导入明细存在多个候选订单"
        description = str(row.get("suggestion") or "请人工复核导入内容并关联正式纸箱订单")
        if batch.import_type == "WEEKLY_SCHEDULE" and row.get("template") == "unified-item" and row.get("source_sheet") and row.get("source_row"):
            sheet = str(row["source_sheet"]).replace("\n", " ").replace("\r", " ")
            so = str(row.get("source_reference") or "未填").replace("\n", " ").replace("\r", " ")
            description += f"\n来源：{sheet} · 第 {row['source_row']} 行 · SO：{so}"
        exception = CartonException(
            id=f"CEX-{uuid4().hex}",
            factory_id=batch.factory_id,
            exception_no=_new_number("EX"),
            source_type=batch.import_type,
            source_id=batch.id,
            category=category,
            severity=severity,
            customer_code=str(row.get("customer_code") or ""),
            customer_name=str(row.get("customer_name") or ""),
            contract_no=str(row.get("contract_no") or row.get("reference") or ""),
            item_no=str(row.get("item_no") or ""),
            title=title,
            description=description,
            owner_department=(
                "纸箱部"
                if batch.import_type == "INSPECTION_SCHEDULE"
                else "纸箱下单" if batch.import_type == "WEEKLY_SCHEDULE" else "纸箱仓管"
            ),
            status="OPEN",
            resolution_note="",
            revision=1,
            created_by=user.id,
            created_by_name=user.display_name,
            updated_by=user.id,
            updated_by_name=user.display_name,
            created_at=timestamp,
            updated_at=timestamp,
            resolved_by="",
            resolved_by_name="",
            resolved_at="",
        )
        db.add(exception)
        created += 1
    return created


def _require_delivery_destination(factory_id: str, summary: dict[str, object]) -> None:
    raw_rows = summary.get("rows")
    if not isinstance(raw_rows, list):
        return
    rows = [row for row in raw_rows if isinstance(row, dict) and row.get("template") == "dongkang-delivery"]
    if not rows:
        return
    if len(rows) != len(raw_rows):
        raise HTTPException(422, "供应商送货文件混有未标识送货厂区的明细，请按厂区分别导出后导入")
    destinations = {str(row.get("destination_factory_id") or "") for row in rows}
    if len(destinations) != 1 or "" in destinations:
        raise HTTPException(422, "供应商送货文件包含多个或无法识别的送货厂区，请按厂区分别导出后导入")
    destination = destinations.pop()
    if destination != factory_id:
        raise HTTPException(409, detail={
            "code": "DELIVERY_FACTORY_MISMATCH",
            "factory_id": destination,
            "message": f"该送货单属于 {destination}，请在对应厂区导入；当前厂区未保存导入批次",
        })


def create_import_batch(
    db: Session,
    factory_id: str,
    import_type: str,
    upload: UploadFile,
    content: bytes,
    user: AuthContext,
    import_profile: dict[str, object] | None = None,
    *, parsed_source: dict | None = None, authorize_import=None,
) -> CartonImportBatchOut:
    factory_id = require_carton_factory(factory_id)
    filename = Path(upload.filename or "未命名文件").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_IMPORT_SUFFIXES:
        raise HTTPException(status_code=422, detail="仅支持 Excel、PDF、PNG、JPG 或 HEIC 文件")
    if not content:
        raise HTTPException(status_code=422, detail="导入文件不能为空")
    byte_limit = import_byte_limit(import_type)
    if len(content) > byte_limit:
        raise HTTPException(status_code=413, detail=f"导入文件不能超过 {byte_limit // (1024 * 1024)} MB")
    if parsed_source is None:
        from app.services.carton_procurement_imports import parse_carton_file
        parsed_source = parse_carton_file(import_type, filename, content)
    if import_type == "WEEKLY_SCHEDULE":
        from app.services import carton_schedule_coverage as coverage
        # Internal integrations may supply a narrower source-domain authority.
        # HTTP import routes never accept this callback from request data.
        user = (authorize_import or coverage.locked_import_actor)(
            db, user, factory_id, str((import_profile or {}).get("customer_code") or ""))
    elif import_type == "INSPECTION_SCHEDULE":
        _lock_receipt_factory(db, factory_id)
    sha256 = hashlib.sha256(content).hexdigest()
    effective_profile = dict(import_profile or {})
    if import_type == "WEEKLY_SCHEDULE":
        effective_profile = coverage.normalize_scope(effective_profile)
        customer_code = str(effective_profile.get("customer_code") or "").strip()
        if not customer_code:
            raise HTTPException(422, "请选择当前厂区基础资料中的排期客户")
        customer = get_active_customer(db, factory_id, customer_code)
        from app.services.carton_business_customers import source_code
        business_customer_code = source_code(db, factory_id, customer.id)
        effective_profile.update(customer_code=customer.customer_code)
        # Keep old manual-import replay keys unchanged. The source code is a
        # server-derived parsing option; only the existing business handoff
        # profile has historically included it in the durable identity.
        if effective_profile.get("source_system") == "CUSTOMER_ORDER_CENTER":
            effective_profile["business_customer_code"] = business_customer_code
        else:
            effective_profile.pop("business_customer_code", None)
    effective_profile["matching_version"] = "item-so-v2" if import_type == "WEEKLY_SCHEDULE" else "customer-po-v1"
    if import_type == "DELIVERY_NOTE":
        effective_profile["parser_version"] = DELIVERY_IMPORT_PARSER_VERSION
    elif import_type == "WEEKLY_SCHEDULE":
        effective_profile["parser_version"] = weekly_schedule_parser_version(parsed_source, {
            "customer_code": customer.customer_code, "customer_name": customer.customer_name,
            "business_customer_code": business_customer_code,
        })
    elif import_type == "INSPECTION_SCHEDULE":
        effective_profile["parser_version"] = INSPECTION_IMPORT_PARSER_VERSION
    identity_profile = dict(effective_profile)
    reimported_from_batch_id = None
    while True:
        profile_text = coverage.profile_identity(identity_profile) if import_type == "WEEKLY_SCHEDULE" else json.dumps(identity_profile, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        existing = db.scalar(
            select(CartonImportBatch).where(
                CartonImportBatch.factory_id == factory_id,
                CartonImportBatch.import_type == import_type,
                CartonImportBatch.source_sha256 == sha256,
                CartonImportBatch.import_profile == profile_text,
            )
        )
        if existing is None:
            break
        if existing.status == "REJECTED" and import_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
            # Keep withdrawn evidence immutable. Each new incarnation links to
            # its predecessor within the existing fingerprint/profile unique
            # key; the factory lock makes retries reuse the active incarnation.
            reimported_from_batch_id = existing.id
            identity_profile["reimport_of"] = existing.id
            continue
        if import_type == "DELIVERY_NOTE":
            _require_delivery_destination(factory_id, json.loads(existing.parse_summary_json))
        result = import_batch_out(existing, duplicate=True)
        if import_type == "WEEKLY_SCHEDULE":
            from app.services.carton_schedule_original import archive
            from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
            archive(db, factory_id, customer_code, filename, sha256, content)
            db.commit()
            return refresh_snapshot_matches(db, coverage.decorate(db, result))
        return result
    if import_type == "WEEKLY_SCHEDULE":
        coverage.require_current_version(db, factory_id, effective_profile)
    parse_options = dict(effective_profile)
    parse_options["reference_date"] = business_now().date().isoformat()
    if import_type == "WEEKLY_SCHEDULE":
        parse_options["customer_name"] = customer.customer_name
        parse_options["business_customer_code"] = business_customer_code
        parse_options["schedule_order_links"] = _schedule_order_links(db, factory_id)
    parse_summary = parse_carton_import(
        db,
        factory_id,
        import_type,
        filename,
        content,
        options=parse_options,
        parsed_source=parsed_source,
    )
    if import_type == "WEEKLY_SCHEDULE" and any(
        isinstance(row, dict) and row.get("template") == "unified-item"
        for row in parse_summary.get("rows", [])
    ):
        rows = [row for row in parse_summary["rows"] if isinstance(row, dict)]
        customers = {customer_key(row) for row in rows if customer_key(row)}
        previous = _previous_schedule_by_customer(db, factory_id, customers)
        marks = {key for key, detail in schedule_order_marks(db, factory_id).items() if detail["marked"]}
        annotate_changes(rows, previous, marks)
        parse_summary["change_counts"] = dict(Counter(row["schedule_change"] for row in rows))
        parse_summary["issue_count"] = sum(
            (row.get("schedule_section") == "PENDING" and row.get("match_status") != "MATCHED"
             and not (row.get("manual_ordered") and row.get("match_status") == "MISSING_ORDER"))
            or row.get("schedule_change") in {"CANCELLED", "CANCELLED_AFTER_ORDER"}
            for row in rows
        )
    if import_type == "DELIVERY_NOTE":
        _require_delivery_destination(factory_id, parse_summary)
    if reimported_from_batch_id:
        parse_summary["reimported_from_batch_id"] = reimported_from_batch_id
    batch_id = f"CIB-{uuid4().hex}"
    if import_type == "WEEKLY_SCHEDULE":
        _project_item_schedule_rows(batch_id, parse_summary)
        coverage.attach(db, factory_id, batch_id, parse_summary, effective_profile)
        from app.services.carton_schedule_original import archive
        archive(db, factory_id, customer_code, filename, sha256, content)
    batch = CartonImportBatch(
        id=batch_id,
        factory_id=factory_id,
        import_type=import_type,
        original_filename=filename,
        source_sha256=sha256,
        import_profile=profile_text,
        content_type=upload.content_type or "",
        source_size_bytes=len(content),
        status="REQUIRES_REVIEW",
        parse_summary_json=json.dumps(parse_summary, ensure_ascii=False, default=str),
        imported_by=user.id,
        imported_by_name=user.display_name,
        created_at=now_text(),
    )
    db.add(batch)
    event = _audit(
        db,
        user,
        factory_id,
        "IMPORT_BATCH_CREATED",
        "carton_import_batch",
        batch.id,
        {
            "import_type": import_type,
            "filename": filename,
            "sha256": sha256,
            "row_count": parse_summary.get("row_count", 0),
            "matched_count": parse_summary.get("matched_count", 0),
            **({"reimported_from_batch_id": reimported_from_batch_id} if reimported_from_batch_id else {}),
        },
    )
    decisions = {}
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_decisions import import_decisions
        db.flush()
        decisions = import_decisions(db, batch, parse_summary.get("rows", []), user)
    exception_count = _create_import_exceptions(db, batch, parse_summary, user, decisions=decisions)
    event.detail_json = json.dumps(dict(json.loads(event.detail_json), exception_count=exception_count), ensure_ascii=False)
    db.commit()
    db.refresh(batch)
    result = import_batch_out(batch)
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
        return refresh_snapshot_matches(db, coverage.decorate(db, result))
    return result


class _ScheduleEventSourceIndex:
    """Index immutable source evidence once per referenced batch during audit replay."""

    def __init__(self, rows, customer_code, *, rejected=False):
        self.rejected = rejected
        self.by_coordinate = defaultdict(list)
        self.unindexed = []
        self.customer_code = customer_code
        self.identities = Counter()
        self.pending_identities = Counter()
        self.legacy_identities = Counter()
        self.prior_identities = Counter()
        for row in rows:
            coordinate = (row.get("source_sheet"), row.get("source_row"))
            try:
                self.by_coordinate[coordinate].append(row)
            except TypeError:
                # Retain equality lookup for unusual coordinates in old JSON.
                self.unindexed.append((coordinate, row))
            if row.get('schedule_section') in (None, '', 'PENDING'):
                self.pending_identities[self._pending_identity(row)] += 1
            if tracked(row):
                self.identities[identity(row)] += 1
                self.legacy_identities[legacy_identity(row)] += 1
                self.prior_identities[so_identity(row)] += 1

    def _pending_identity(self, row):
        return material_identity({**row, 'customer_code': row.get('schedule_customer_code') or self.customer_code})

    def pending_source_is_unique(self, row):
        return self.pending_identities[self._pending_identity(row)] == 1

    def source_at(self, detail):
        coordinate = (detail.get("source_sheet"), detail.get("source_row"))
        try:
            matches = self.by_coordinate.get(coordinate, [])
        except TypeError:
            matches = [row for key, row in self.unindexed if key == coordinate]
        return matches[0] if len(matches) == 1 else None


def _schedule_event_source(
    db: Session, factory_id: str, event_key: str, detail: dict[str, object],
    cache: dict[str, _ScheduleEventSourceIndex],
) -> tuple[str, dict[str, object] | None, str]:
    batch_id = str(detail.get("batch_id") or "")
    if not batch_id:
        return event_key, None, ""
    if batch_id not in cache:
        from app.services.carton_schedule_read import current_read
        scope = current_read(db, factory_id)
        batch = scope.batch(batch_id) if scope else db.get(CartonImportBatch, batch_id)
        try:
            summary = (scope.summary(batch) if scope else json.loads(batch.parse_summary_json or "{}")) if batch and batch.factory_id == factory_id else {}
        except (TypeError, json.JSONDecodeError):
            summary = {}
        customer_code = (summary.get('schedule_customer') or {}).get('customer_code', '')
        cache[batch_id] = _ScheduleEventSourceIndex(
            (row for row in summary.get("rows", []) if isinstance(row, dict)), customer_code,
            rejected=getattr(batch, "status", None) == "REJECTED")
    sources = cache[batch_id]
    row = sources.source_at(detail)
    if row is None:
        return event_key, None, ""
    old_key = legacy_identity(row)
    prior_key = so_identity(row)
    group_key = identity(row)
    operation_key = operation_identity(row, batch_id, sources.identities[group_key] > 1)
    if (event_key == old_key and sources.legacy_identities[old_key] != 1
            or event_key == prior_key and sources.prior_identities[prior_key] != 1):
        # Legacy evidence cannot be assigned to one SO row.
        return event_key, row, operation_key
    prior_duplicate = sources.prior_identities[prior_key] > 1
    prior_operation = hashlib.sha256(json.dumps([prior_key, batch_id, row.get("source_sheet"), row.get("source_row")],
        ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest() if prior_duplicate else prior_key
    key = operation_key if event_key in {old_key, prior_key, prior_operation, group_key, operation_key} else event_key
    return key, row, operation_key


def schedule_order_marks(db: Session, factory_id: str) -> dict[str, dict[str, object]]:
    """Latest manual decision for each business order, scoped to one factory."""
    factory_id = require_carton_factory(factory_id)
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "schedule_order_mark",
        CartonAuditEvent.event_type == "SCHEDULE_ORDER_MARK_CHANGED",
    ).order_by(CartonAuditEvent.sequence)).all()
    marks: dict[str, dict[str, object]] = {}
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    cache = scope.source_indexes if scope else {}
    decisions = []
    destinations: dict[str, set[str]] = defaultdict(set)
    for event in events:
        try:
            detail = json.loads(event.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(detail, dict):
            continue
        key, source, operation_key = _schedule_event_source(db, factory_id, event.entity_id, detail, cache)
        decisions.append((event, detail, key, source, operation_key))
        destinations[event.entity_id].add(key)
    for event, detail, projected_key, source, operation_key in decisions:
        # One legacy key could have been toggled from several different SO rows.
        # Its historical final decision cannot safely be assigned to any one SO.
        key = projected_key if len(destinations[event.entity_id]) == 1 else event.entity_id
        frozen = detail.get("demand_snapshot")
        if not isinstance(frozen, dict) and source is not None and key == operation_key:
            frozen = demand_snapshot(source)
        previous = marks.get(key, {})
        marks[key] = {
            "marked": detail.get("marked") is True,
            "actor": event.actor_name,
            "updated_at": event.created_at,
            "demand_snapshot": frozen, "decision_sequence": event.sequence,
            "batch_id": detail.get("batch_id"),
        }
        index = cache.get(str(detail.get("batch_id") or ""))
        if marks[key]["marked"] and index and index.rejected:
            # Preserve what the operator actually acknowledged. A withdrawn
            # row is no longer a business version against which to raise alerts.
            prior = previous if previous.get("marked") else {}
            marks[key].update(
                effective_snapshot=prior.get("effective_snapshot", prior.get("demand_snapshot")),
                effective_batch_id=prior.get("effective_batch_id", prior.get("batch_id")),
                effective_sequence=prior.get("effective_sequence", prior.get("decision_sequence")),
            )
    missing = [(key, mark) for key, mark in marks.items() if "effective_snapshot" in mark and not mark["effective_snapshot"]]
    if missing:
        from app.services.carton_schedule_read import schedule_read
        with schedule_read(db, factory_id) as read:
            for key, mark in missing:
                basis = read.decisions.manual_reconstruction_basis(key, mark["decision_sequence"])
                if basis:
                    batch, sequence, row = basis
                    # The manual placement still stands. Only later effective
                    # changes relative to a verifiable business source are actionable.
                    mark.update(effective_snapshot=demand_snapshot(row), effective_batch_id=batch.id,
                                effective_sequence=sequence, effective_section=row.get("schedule_section") or "PENDING",
                                reconstructed_basis=True)
    return marks


def _schedule_order_link_evidence(db: Session, factory_id: str):
    """Read current orders with their validated, immutable schedule evidence."""
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "schedule_order_link",
        CartonAuditEvent.event_type == "SCHEDULE_ORDER_LINKED",
    ).order_by(CartonAuditEvent.sequence)).all()
    if not events:
        return
    orders = {order.id: order for order in db.scalars(select(CartonOrder).where(
        CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id, CartonOrder.status != "CANCELLED", CartonOrder.deleted_at.is_(None),
    )).all()}
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    cache = scope.source_indexes if scope else {}
    for event in events:
        try:
            detail = json.loads(event.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(detail, dict):
            continue
        order = orders.get(detail.get("order_id"))
        if order is None:
            continue
        if any(str(detail.get(field) or "").strip().casefold() != getattr(order, field).strip().casefold()
               for field in ("contract_no", "item_no")):
            continue
        key, original, operation_key = _schedule_event_source(db, factory_id, event.entity_id, detail, cache)
        from app.services.carton_schedule_tracking import linked_po_matches, normalized
        source_row = original if original is not None else detail
        uses_source_po = detail.get("po_semantics") == "SOURCE_PO"
        if uses_source_po:
            valid_po = normalized(detail.get("customer_po")) == normalized(order.customer_po) == normalized(source_row.get("customer_po"))
        else:
            valid_po = linked_po_matches(source_row, order.customer_po)
        if not valid_po or (detail.get("customer_code") and normalized(detail["customer_code"]) != normalized(order.customer_code)):
            continue
        # An ambiguous historical alias still appears in order state, but does
        # not establish an exact source for projecting a file onto that order.
        evidence = None
        if original is not None and key == operation_key:
            index = cache[str(detail.get('batch_id') or '')]
            evidence = (original, index.pending_source_is_unique(original))
        yield key, order, evidence, detail


def _schedule_order_links(db: Session, factory_id: str) -> dict[str, list[str]]:
    """Retain explicit source-to-order evidence, excluding deleted/cancelled orders."""
    links: dict[str, list[str]] = {}
    for key, order, _, _ in _schedule_order_link_evidence(db, factory_id):
        ids = links.setdefault(key, [])
        if order.id not in ids:
            ids.append(order.id)
    return links


def schedule_order_state(db: Session, factory_id: str, *, decisions=False) -> dict[str, dict[str, object]]:
    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    state = schedule_order_marks(db, factory_id)
    links = scope.links if scope else _schedule_order_links(db, factory_id)
    for key, order_ids in links.items():
        state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""}).update(
            order_ids=list(order_ids), explicit_order_ids=order_ids)
    from app.services.carton_schedule_order_matching import read_matches
    current = scope.po_matches if scope else read_matches(db, factory_id)
    for row in current["rows"]:
        key = str(row.get("schedule_identity") or identity(row))
        entry = state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})
        entry.update(matching_order_ids=current["matches"].get(key, []),
                     ambiguous_order_ids=current["ambiguous"].get(key, []))
    from app.services.carton_order_split import live_plans
    for plan in scope.plans if scope else live_plans(db, factory_id):
        for target in plan["targets"]:
            key = identity({"schedule_customer_code": plan["customer_code"], "contract_no": target["contract_no"], "item_no": plan["item_no"], "customer_po": target.get("customer_po")})
            entry = state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})
            ids = entry.setdefault("order_ids", [])
            if plan["order_id"] not in ids:
                ids.append(plan["order_id"])
            entry.setdefault("split_ids", []).append(plan["id"])
    if decisions:
        from app.services.carton_schedule_read import schedule_read
        from app.services.carton_schedule_decisions import decision_map
        with schedule_read(db, factory_id) as read:
            for key, decision in decision_map(read, state).items():
                state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})["decision"] = decision
    return state


def _legacy_schedule_orders(db: Session, factory_id: str, row, customer_code: str):
    if row.get("schedule_customer_code") or row.get("schedule_identity_duplicate") or not customer_code:
        return []
    from app.services.carton_schedule_tracking import normalized
    current_orders = db.scalars(select(CartonOrder).where(CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id,
        CartonOrder.customer_code == customer_code, CartonOrder.status != "CANCELLED", CartonOrder.deleted_at.is_(None)))
    return [order for order in current_orders if normalized(order.contract_no) == normalized(row.get("contract_no"))
            and normalized(order.item_no) == normalized(row.get("item_no"))
            and (not effective_po(row) or normalized(order.customer_po) in {
                normalized(row.get("customer_po")), effective_po(row)})]


def _schedule_source_for_order(db: Session, factory_id: str, payload: CartonOrderCreate) -> dict[str, object] | None:
    source = payload.schedule_source
    if source is None:
        return None
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        return _valid_schedule_purchase_source(db, read, factory_id, payload, source)


def _valid_schedule_purchase_source(db, read, factory_id, payload, source):
    from app.services.carton_schedule_summary import guard_source
    batch = read.batch(source.batch_id)
    if batch is None or batch.import_type != "WEEKLY_SCHEDULE" or batch.status == "REJECTED":
        raise HTTPException(404, "有效的业务排期批次不存在")
    row = read.row_at(batch, source.source_sheet, source.source_row)
    if row is None:
        raise HTTPException(404, "排期明细不存在")
    resolved_customer = "" if row.get("schedule_customer_code") else schedule_source_customer(db, factory_id, row)
    bound = guard_source(db, factory_id, row, batch.id, resolved_customer=resolved_customer)
    key = identity(row)
    if row.get("schedule_customer_code") and row["schedule_customer_code"] != payload.customer_code:
        raise HTTPException(422, "新订单客户必须与导入排期时选择的基础客户一致")
    if not key or not tracked(row) or row.get("schedule_section") != "PENDING":
        raise HTTPException(422, "只能使用待下单区的正单、加单、改单或正式 PO 新建订单")
    if row.get("schedule_change") == "REVIEW_REQUIRED" and not row.get("schedule_identity_duplicate") and not bound:
        raise HTTPException(409, "业务订单身份不唯一，请先核对排期")
    if not isinstance(row.get("quantity"), (int, float)) or row["quantity"] <= 0:
        raise HTTPException(422, "来源排期数量无效，请先核对")
    if any(str(row.get(field) or "").strip().casefold() != getattr(payload, field).strip().casefold()
           for field in ("contract_no", "item_no")):
        raise HTTPException(422, "来源排期的合同和货号与新订单不一致，请重新核对")
    from app.services.carton_schedule_tracking import normalized
    if normalized(row.get("customer_po")) != normalized(payload.customer_po):
        raise HTTPException(422, "来源排期的客户 PO 与新订单不一致，请核对原表 P/O#；SO 不能代替客户 PO")
    if not bound:
        customer = customer_key(row)
        history = _previous_schedule_by_customer(db, factory_id, {customer}, include_untracked=True)
        latest = [item for item in history.get(customer, ()) if identity(item) == key]
        if not latest or (len(latest) != 1 and not row.get("schedule_identity_duplicate")) or any(
            not tracked(item) or item.get("schedule_section") != "PENDING" for item in latest
        ):
            raise HTTPException(409, "最新排期已退单、走货或身份不唯一，请刷新后核对")
        if row.get("schedule_identity_duplicate") and any(item.get("_batch_id") != batch.id for item in latest):
            raise HTTPException(409, "该重复 SO 来源不是最新有效批次，请在最新排期中核对后操作")
        if any(normalized(item.get("customer_po")) != normalized(row.get("customer_po")) for item in latest):
            raise HTTPException(409, "最新排期的客户 PO 已变化，请刷新最新来源后重新核对")
        if not row.get("schedule_identity_duplicate") and any(demand_snapshot(item) != demand_snapshot(row) for item in latest):
            raise HTTPException(409, "最新排期的数量、装箱或交期已变化，请刷新最新来源后重新核对")
    operation_key = str(row["schedule_identity"])
    source_mark = mark_for_row(row, schedule_order_marks(db, factory_id))
    if source_mark.get("marked") or source_mark.get("review_required") or _schedule_order_links(db, factory_id).get(operation_key):
        raise HTTPException(409, "该业务排期已标记下单或已建订单，请查看原订单，勿重复下单")
    from app.services.carton_order_split import schedule_matches
    if not row.get("schedule_identity_duplicate") and schedule_matches(db, factory_id, row):
        raise HTTPException(409, "该业务排期已关联拆分采购，请查看原订单拆单记录，勿重复下单")
    from app.services.carton_schedule_quantity_matching import read_matches, proof_matches, BASIS
    if any(proof_matches(row, proof) for proofs in read_matches(db, factory_id).values() for proof in proofs):
        raise HTTPException(409, "该排期已有数量及装箱一致的手动订单或待核对候选，请查看原订单，勿重复下单")
    from app.services.carton_schedule_order_matching import read_matches as read_po_matches
    current = read_po_matches(db, factory_id)
    if current["matches"].get(operation_key) or current["ambiguous"].get(operation_key):
        raise HTTPException(409, "该业务排期已有客户 PO / SO 匹配订单或待核对候选，请查看原订单，勿重复下单")
    if _legacy_schedule_orders(db, factory_id, row, payload.customer_code):
        raise HTTPException(409, "该旧排期已有客户 PO / SO 匹配订单，请核对原订单，勿重复下单")
    existing = db.get(CartonOrder, row.get("order_id")) if row.get("order_id") and row.get("match_basis") != BASIS else None
    if existing and existing.factory_id == factory_id and existing.status != "CANCELLED" and existing.deleted_at is None:
        raise HTTPException(409, "该业务排期已关联订单，请查看原订单，勿重复下单")
    return row


def _schedule_mark_order_conflict(db, factory_id, selected):
    """Use live association evidence before recording an external order mark."""
    from app.services.carton_order_split import annotate_schedule, live_plans, schedule_matches
    from app.services.carton_schedule_order_matching import read_matches as read_po_matches
    from app.services.carton_schedule_quantity_matching import proof_matches, read_matches as read_quantity_matches

    links = _schedule_order_links(db, factory_id)
    current = read_po_matches(db, factory_id)
    splits = live_plans(db, factory_id)
    remaining = []
    for key, row, customer_code in selected:
        matched = current["matches"].get(key, [])
        if any(order_id in links.get(key, []) for order_id in matched):
            return row
        candidates = [] if row.get("schedule_identity_duplicate") else schedule_matches(db, factory_id, row, splits)
        if candidates:
            if len(candidates) == 1 and not (matched or current["ambiguous"].get(key)):
                projected = dict(row, split_id=None)
                annotate_schedule(db, factory_id, projected, [candidates[0][0]])
                if projected["split_id"]:
                    return row
            continue
        if matched or len(_legacy_schedule_orders(db, factory_id, row, customer_code)) == 1:
            return row
        remaining.append((key, row))
    if not remaining:
        return None
    quantity = defaultdict(list)
    for proofs in read_quantity_matches(db, factory_id).values():
        for proof in proofs:
            if proof.get("ambiguous") is False:
                quantity[proof["schedule_identity"]].append(proof)
    return next((row for key, row in remaining if any(proof_matches(row, proof) for proof in quantity[key])), None)


def set_schedule_order_mark(
    db: Session, factory_id: str, batch_id: str, source_sheet: str,
    source_row: int, marked: bool, user: AuthContext, *, reason: str = "",
) -> dict[str, object]:
    result = set_schedule_order_marks(db, factory_id, batch_id, [(source_sheet, source_row)], marked, user, reason=reason)
    return result["items"][0]


def schedule_source_customer(db, factory, row):
    code = str(row.get("schedule_customer_code") or "")
    if code:
        return code
    name = " ".join(str(row.get("source_customer_name") or row.get("customer_name") or "").split()).casefold()
    matches = [customer for customer in list_customers(db, factory)
               if " ".join(customer.customer_name.split()).casefold() == name]
    return matches[0].customer_code if len(matches) == 1 else ""


def set_schedule_order_marks(
    db: Session, factory_id: str, batch_id: str, sources: list[tuple[str, int]],
    marked: bool, user: AuthContext, *, reason: str = "", bulk_registration: bool = False,
) -> dict[str, object]:
    """Validate the entire selection before recording one atomic manual decision."""
    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        points = [(batch_id, source_sheet, source_row) for source_sheet, source_row in sources]
        return _set_schedule_order_marks(db, factory_id, points, marked, user, reason=reason,
                                         bulk_registration=bulk_registration, read=read)


def set_effective_schedule_order_marks(db, factory_id, sources, marked, user, *, reason=""):
    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        try:
            return _set_schedule_order_marks(db, factory_id, sources, marked, user, reason=reason,
                                             bulk_registration=True, read=read, require_current=True)
        except Exception:
            db.rollback()
            raise


def _set_schedule_order_marks(db, factory_id, sources, marked, user, *, reason, bulk_registration, read,
                              require_current=False):
    if not sources or len(sources) > 100 or len(set(sources)) != len(sources):
        raise HTTPException(422, "每次请选择 1 至 100 条不同的业务排期记录")
    if factory_id == "huakang-a" and not marked and len(sources) > 1:
        raise HTTPException(422, "请逐条撤销人工已下单标记")
    _lock_receipt_factory(db, factory_id)
    marks = schedule_order_marks(db, factory_id)
    huakang_positive = factory_id == "huakang-a" and marked
    selected: list[tuple[str, dict[str, object], str]] = []
    selected_batches: list[str] = []
    selected_identities: set[str] = set()
    for batch_id, source_sheet, source_row in sources:
        batch = read.batch(batch_id)
        if batch is None or batch.import_type != "WEEKLY_SCHEDULE" or batch.status == "REJECTED":
            raise HTTPException(404, "有效的业务排期批次不存在")
        row = read.row_at(batch, source_sheet, source_row)
        if row is None:
            raise HTTPException(404, "排期明细不存在，所选记录均未修改")
        key = str(row.get("schedule_identity") or "")
        if not key or not tracked(row) or row.get("schedule_section") != "PENDING":
            raise HTTPException(422, "只有身份完整且位于待下单区的正单、加单、改单或正式 PO 可标记已下单")
        if row.get("schedule_change") == "REVIEW_REQUIRED" and not row.get("schedule_identity_duplicate") and not row.get("schedule_customer_code"):
            raise HTTPException(409, "本批次业务订单身份不唯一，请先人工核对，所选记录均未修改")
        if not isinstance(row.get("quantity"), (int, float)) or row["quantity"] <= 0:
            raise HTTPException(422, "来源排期数量无效，所选记录均未修改")
        code = schedule_source_customer(db, factory_id, row)
        if huakang_positive and not code:
            raise HTTPException(409, "排期来源缺少可核实的客户，请先核实原表")
        ensure_customer_operation(db, user, factory_id, code)
        if marked or require_current:
            from app.services.carton_schedule_summary import guard_source
            if not guard_source(db, factory_id, row, batch.id, resolved_customer=code):
                if require_current:
                    raise HTTPException(409, "来源排期未绑定有效客户，所选记录均未修改")
                customer = customer_key(row)
                history = _previous_schedule_by_customer(db, factory_id, {customer}, include_untracked=True)
                latest = [item for item in history.get(customer, ()) if identity(item) == identity(row)]
                if (len(latest) != 1 or not tracked(latest[0]) or latest[0].get("schedule_section") != "PENDING"
                        or demand_snapshot(latest[0]) != demand_snapshot(row)):
                    raise HTTPException(409, "最新排期的状态或需求已变化，请在最新排期中核对后标记")
        if require_current:
            if key in selected_identities or bool(mark_for_row(row, marks).get("marked")) == marked:
                raise HTTPException(409, "所选排期已有相同标记或来源重复，请刷新后重新选择")
            selected_identities.add(key)
        selected.append((key, row, code))
        selected_batches.append(batch_id)
    if huakang_positive:
        from app.services.carton_schedule_read import schedule_read
        with schedule_read(db, factory_id) as read:
            decisions = read.decisions
            for (key, row, code), batch_id in zip(selected, selected_batches):
                mark = mark_for_row(row, marks)
                if mark.get("review_required") or bulk_registration and mark.get("marked"):
                    raise HTTPException(409, "排期已有下单标记或下单依据待核实，请重新选择")
                if key not in decisions.rows or decisions.latest(key)["batch_id"] != batch_id:
                    raise HTTPException(409, "排期批次已更新，请刷新后重新选择")
                if not decisions.bulk_source_allowed(key, incremental=bool(row.get("schedule_customer_code"))):
                    raise HTTPException(409, "来源或候选订单待核实，请先核对原单，再办理下单标记")
                if read.links.get(key) or decisions.matches.get(key) or _legacy_schedule_orders(db, factory_id, row, code):
                    raise HTTPException(409, "已有正式采购单或候选订单，请先核实原单")
    else:
        conflict = _schedule_mark_order_conflict(db, factory_id, selected)
        if conflict is not None:
            raise HTTPException(409, f"排期 {conflict.get('contract_no')} {conflict.get('item_no')} 已关联正式订单，请查看原订单。本次标记未保存。")
    operation_id = f"SM-{uuid4().hex}"
    changed_count = 0
    for (key, row, _), batch_id in zip(selected, selected_batches):
        current = marks.get(key, {}).get("marked") is True
        if current != marked or mark_for_row(row, marks).get("review_required") or (marked and mark_changes(row, mark_for_row(row, marks))):
            _audit(db, user, factory_id, "SCHEDULE_ORDER_MARK_CHANGED", "schedule_order_mark", key, {
                "marked": marked, "batch_id": batch_id, "source_sheet": row["source_sheet"],
                "source_row": row["source_row"], "customer": row.get("source_customer_name") or row.get("customer_name"),
                "contract_no": row.get("contract_no"), "customer_po": row.get("customer_po"),
                "item_no": row.get("item_no"), "source_reference": row.get("source_reference"),
                "operation_id": operation_id,
                "demand_snapshot": demand_snapshot(row), "reason": reason.strip(),
            })
            changed_count += 1
    db.commit()
    return {"items": [{"identity": key, "marked": marked, "demand_snapshot": demand_snapshot(row)} for key, row, _ in selected], "changed_count": changed_count}


def _previous_schedule_by_customer(
    db: Session, factory_id: str, customers: set[str], *, include_untracked=False,
) -> dict[str, list[dict[str, object]]]:
    from app.services.carton_schedule_business_evidence import template_example

    previous: dict[str, list[dict[str, object]]] = {}
    seen: dict[str, set[str]] = defaultdict(set)
    if not customers:
        return previous
    batches = db.scalars(select(CartonImportBatch).join(
        CartonAuditEvent,
        (CartonAuditEvent.factory_id == CartonImportBatch.factory_id)
        & (CartonAuditEvent.entity_id == CartonImportBatch.id)
        & (CartonAuditEvent.entity_type == "carton_import_batch")
        & (CartonAuditEvent.event_type == "IMPORT_BATCH_CREATED"),
    ).where(
        CartonImportBatch.factory_id == factory_id,
        CartonImportBatch.import_type == "WEEKLY_SCHEDULE",
        CartonImportBatch.status != "REJECTED",
    ).order_by(CartonAuditEvent.sequence.desc())).all()
    for batch in batches:
        try:
            summary = json.loads(batch.parse_summary_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        rows = summary.get("rows", []) if isinstance(summary, dict) else []
        if not isinstance(rows, list):
            continue
        grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
        for row in rows:
            if isinstance(row, dict) and row.get("schedule_section"):
                grouped[customer_key(row)].append(row)
        for customer in customers:
            source_rows = grouped.get(customer, [])
            if not source_rows:
                continue
            destination = previous.setdefault(customer, [])
            by_identity: dict[str, list[dict[str, object]]] = defaultdict(list)
            for row in source_rows:
                key = identity(row)
                if key and (not template_example(row) if include_untracked else tracked(row)):
                    by_identity[key].append(row)
            for key, matching_rows in by_identity.items():
                if key not in seen[customer]:
                    destination.extend({**row, "_batch_id": batch.id} for row in matching_rows)
                    seen[customer].add(key)
    return previous


def get_import_batch(
    db: Session,
    factory_id: str,
    batch_id: str,
) -> CartonImportBatchOut:
    factory_id = require_carton_factory(factory_id)
    from copy import deepcopy
    from app.services.carton_schedule_coverage import decorate
    from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
    from app.services.carton_schedule_read import schedule_read

    with schedule_read(db, factory_id) as scope:
        batch = scope.batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="导入批次不存在")
        if batch.import_type == "WEEKLY_SCHEDULE":
            # Only the response batch needs mutable rows for live overlays.
            from app.services.carton_schedule_display_evidence import present_batch

            result = CartonImportBatchOut.model_validate(batch).model_copy(
                update={"parse_summary": present_batch(deepcopy(scope.projection(batch)), rows=True)}
            )
        else:
            result = import_batch_out(batch)
        return refresh_snapshot_matches(db, decorate(db, result))


def undo_schedule_import(db: Session, batch_id: str, payload: CartonImportBatchUndoRequest, user: AuthContext) -> CartonImportBatchOut:
    factory_id = require_carton_factory(payload.factory_id)
    batch = db.get(CartonImportBatch, batch_id)
    if batch is None or batch.factory_id != factory_id:
        raise HTTPException(404, "导入批次不存在")
    if batch.import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_withdraw import withdraw

        return withdraw(db, batch_id, payload, user)
    from app.services import carton_schedule_coverage as coverage

    user = coverage.locked_import_actor(db, user, factory_id)
    if batch.import_type != "INSPECTION_SCHEDULE":
        raise HTTPException(409, "仅周排期核对和查货提醒可以整批撤销")
    if batch.status == "REJECTED":
        raise HTTPException(409, "该导入批次已撤销，不能重复撤销")
    exceptions = list(db.scalars(select(CartonException).where(
        CartonException.factory_id == factory_id,
        CartonException.source_type == batch.import_type,
        CartonException.source_id == batch.id,
    )).all())
    summary = import_batch_out(batch).parse_summary
    _audit(db, user, factory_id, "SCHEDULE_IMPORT_UNDONE", "carton_import_batch", batch.id, {
        "batch_id": batch.id, "filename": batch.original_filename, "sha256": batch.source_sha256,
        "import_type": batch.import_type, "row_count": summary.get("row_count", len(summary.get("rows", []))),
        "exception_count": len(exceptions), "reason": payload.reason,
        "batch": import_batch_out(batch).model_dump(mode="json"),
        "exceptions": [CartonExceptionOut.model_validate(item).model_dump(mode="json") for item in exceptions],
    })
    reject_schedule_batch(batch, exceptions, user, payload.reason)
    db.commit()
    db.refresh(batch)
    return import_batch_out(batch)


def reject_schedule_batch(batch, exceptions, user, reason):
    timestamp = now_text()
    batch.status = "REJECTED"
    for item in exceptions:
        item.status = "CLOSED"
        item.revision += 1
        item.updated_by = item.resolved_by = user.id
        item.updated_by_name = item.resolved_by_name = user.display_name
        item.updated_at = item.resolved_at = timestamp
        item.resolution_note = f"整批撤销：{reason}"


def _active_import_exception():
    return ~select(CartonImportBatch.id).where(
        CartonImportBatch.id == CartonException.source_id,
        CartonImportBatch.factory_id == CartonException.factory_id,
        CartonImportBatch.import_type == CartonException.source_type,
        CartonImportBatch.import_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
        CartonImportBatch.status == "REJECTED",
    ).exists()


def _visible_exception():
    return and_(
        _active_import_exception(),
        ~and_(
            CartonException.source_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
            CartonException.category == "SCHEDULE_REVIEW_REQUIRED",
        ),
    )


def delete_unmatched_delivery_import(
    db: Session,
    factory_id: str,
    batch_id: str,
    user: AuthContext,
) -> None:
    factory_id = require_carton_factory(factory_id)
    batch = db.scalar(
        select(CartonImportBatch)
        .where(
            CartonImportBatch.id == batch_id,
            CartonImportBatch.factory_id == factory_id,
        )
        .with_for_update()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    if batch.import_type != "DELIVERY_NOTE":
        raise HTTPException(status_code=409, detail="只有送货单导入批次可以在收料平台删除")
    if batch.status != "REQUIRES_REVIEW":
        raise HTTPException(status_code=409, detail="已确认或已拒绝的送货单导入批次不能删除")

    receipt_count = db.scalar(
        select(func.count(CartonReceipt.id)).where(
            CartonReceipt.factory_id == factory_id,
            CartonReceipt.import_batch_id == batch.id,
        )
    ) or 0
    if receipt_count:
        raise HTTPException(status_code=409, detail="该导入批次已经生成收料单，不能删除")

    parse_summary = import_batch_out(batch).parse_summary
    rows = parse_summary.get("rows", [])
    matched_count = sum(
        1
        for row in rows
        if isinstance(row, dict) and row.get("match_status") == "MATCHED"
    )
    try:
        matched_count = max(matched_count, int(parse_summary.get("matched_count", 0) or 0))
    except (TypeError, ValueError):
        pass
    if matched_count:
        raise HTTPException(status_code=409, detail="该送货单已有明细匹配正式订单，不能删除")

    exceptions = list(
        db.scalars(
            select(CartonException).where(
                CartonException.factory_id == factory_id,
                CartonException.source_type == "DELIVERY_NOTE",
                CartonException.source_id == batch.id,
            )
        ).all()
    )
    _audit(
        db,
        user,
        factory_id,
        "UNMATCHED_DELIVERY_IMPORT_DELETED",
        "carton_import_batch",
        batch.id,
        {
            "filename": batch.original_filename,
            "sha256": batch.source_sha256,
            "row_count": parse_summary.get("row_count", 0),
            "exception_count": len(exceptions),
        },
    )
    for exception in exceptions:
        db.delete(exception)
    db.delete(batch)
    db.commit()


def get_latest_import_batch(
    db: Session,
    factory_id: str,
    import_type: str,
) -> CartonImportBatchOut | None:
    batch = db.scalar(
        select(CartonImportBatch)
        .where(
            CartonImportBatch.factory_id == require_carton_factory(factory_id),
            CartonImportBatch.import_type == import_type,
        )
        .order_by(CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
        .limit(1)
    )
    return import_batch_out(batch) if batch is not None else None


def _import_summary_json(db: Session):
    from sqlalchemy import JSON, case, cast, type_coerce

    raw = CartonImportBatch.parse_summary_json
    if db.bind.dialect.name == "sqlite":
        return type_coerce(case((func.json_valid(raw), raw), else_="{}"), JSON)
    return cast(case((func.pg_input_is_valid(raw, "json"), raw), else_="{}"), JSON)


def import_customer_options(db: Session, factory_id: str):
    customer = _import_summary_json(db)["schedule_customer"]
    code, name = customer["customer_code"].as_string(), customer["customer_name"].as_string()
    query = select(code, name, func.max(CartonImportBatch.created_at)).where(
        CartonImportBatch.factory_id == factory_id,
        CartonImportBatch.import_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
    ).group_by(code, name).order_by(func.max(CartonImportBatch.created_at).desc(), code, name)
    options = {}
    for code_value, name_value, _ in db.execute(query):
        if code_value:
            code_value = str(code_value)
            options.setdefault(code_value, str(name_value or code_value))
    return [{"code": code_value, "label": label} for code_value, label in options.items()]


def list_import_batches(
    db: Session,
    factory_id: str,
    *,
    import_type: str = "",
    import_types: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 50,
    offset: int = 0,
    summary_only: bool = False,
    search: str = "",
    customer_code: str = "",
) -> tuple[int, list[CartonImportBatchOut]]:
    factory_id = require_carton_factory(factory_id)
    allowed_types = {"DELIVERY_NOTE", "WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}
    if import_type and import_type not in allowed_types:
        raise HTTPException(status_code=422, detail="导入批次类型无效")
    requested_types = [value.strip() for value in import_types.split(",") if value.strip()]
    if any(value not in allowed_types for value in requested_types):
        raise HTTPException(status_code=422, detail="导入批次类型无效")
    if status not in {"", "ACTIVE", "REJECTED"}:
        raise HTTPException(status_code=422, detail="导入批次状态无效")
    for value in (date_from, date_to):
        if value and (len(value) != 10 or value[4] != "-" or value[7] != "-"
                      or not (value[:4] + value[5:7] + value[8:]).isdigit()):
            raise HTTPException(status_code=422, detail="导入批次日期须为 YYYY-MM-DD")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="导入批次日期范围无效")
    query = select(CartonImportBatch).where(CartonImportBatch.factory_id == factory_id)
    if requested_types:
        query = query.where(CartonImportBatch.import_type.in_(requested_types))
    elif import_type:
        query = query.where(CartonImportBatch.import_type == import_type)
    if status == "REJECTED":
        query = query.where(CartonImportBatch.status == "REJECTED")
    elif status == "ACTIVE":
        query = query.where(CartonImportBatch.status != "REJECTED")
    if date_from:
        query = query.where(func.substr(CartonImportBatch.created_at, 1, 10) >= date_from)
    if date_to:
        query = query.where(func.substr(CartonImportBatch.created_at, 1, 10) <= date_to)
    if search:
        from app.services.carton_query import literal_pattern
        pattern = literal_pattern(search)
        query = query.where(or_(CartonImportBatch.original_filename.ilike(pattern, escape="!"),
                               CartonImportBatch.created_at.ilike(pattern, escape="!")))
    if customer_code:
        from app.services.carton_schedule_read import filter_import_customer

        customer = _import_summary_json(db)["schedule_customer"]["customer_code"].as_string()
        query = filter_import_customer(db, query, factory_id, customer, customer_code)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    weekly_only = requested_types == ["WEEKLY_SCHEDULE"] or (not requested_types and import_type == "WEEKLY_SCHEDULE")
    if weekly_only:
        query = query.outerjoin(CartonAuditEvent,
            (CartonAuditEvent.factory_id == CartonImportBatch.factory_id)
            & (CartonAuditEvent.entity_id == CartonImportBatch.id)
            & (CartonAuditEvent.entity_type == "carton_import_batch")
            & (CartonAuditEvent.event_type == "IMPORT_BATCH_CREATED"))
        query = query.order_by(CartonAuditEvent.sequence.desc().nulls_last(), CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
    else:
        query = query.order_by(CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
    rows = list(
        db.scalars(
            query.limit(limit).offset(offset)
        ).all()
    )
    results = [import_batch_out(row, summary_only=summary_only) for row in rows]
    if not summary_only and any(result.import_type == "WEEKLY_SCHEDULE" and any(
            isinstance(row, dict) and row.get("match_basis") == "CONTRACT_ITEM_QUANTITY_PACKING"
            for row in result.parse_summary.get("rows", [])) for result in results):
        from app.services.carton_schedule_quantity_matching import read_matches, refresh_snapshot_matches
        current_matches = read_matches(db, factory_id)
        results = [refresh_snapshot_matches(db, result, matches=current_matches) for result in results]
    return int(total), results


def list_exceptions(
    db: Session,
    factory_id: str,
    *,
    status_filter: str = "",
    search: str = "",
    limit: int = 100,
    offset: int = 0,
) -> tuple[int, list[CartonException]]:
    query = select(CartonException).where(CartonException.factory_id == factory_id, _visible_exception())
    if factory_id == "huakang-a" and status_filter in {"", "OPEN", "IN_PROGRESS"}:
        from app.services.carton_schedule_inspection import quiet_exception_ids
        quiet = quiet_exception_ids(db, factory_id)
        if quiet:
            query = query.where(CartonException.id.not_in(quiet))
    if status_filter:
        query = query.where(CartonException.status == status_filter)
    if search:
        pattern = f"%{search}%"
        query = query.where(
            or_(
                CartonException.exception_no.ilike(pattern),
                CartonException.customer_name.ilike(pattern),
                CartonException.contract_no.ilike(pattern),
                CartonException.item_no.ilike(pattern),
                CartonException.title.ilike(pattern),
                CartonException.description.ilike(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(CartonException.created_at.desc()).limit(limit).offset(offset)
        ).all()
    )
    return int(total), rows


def update_exception(
    db: Session,
    exception_id: str,
    payload: CartonExceptionUpdate,
    user: AuthContext,
    *, commit: bool = True,
) -> CartonException:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    exception = db.get(CartonException, exception_id)
    if exception is None or exception.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="异常记录不存在")
    if (factory_id == "huakang-a" and exception.source_type == "WEEKLY_SCHEDULE"
            and exception.category == "SCHEDULE_DATE_MISMATCH"):
        from app.services.carton_schedule_inspection import quiet_exception_ids
        if quiet_exception_ids(db, factory_id, exception):
            raise HTTPException(409, "此排期差异已归入历史，请刷新后查看")
    if exception.category == "STOCKTAKE_REVIEW":
        from app.services.carton_stocktake_policy import require
        require(user, "carton_procurement:order_adjust", factory_id)
        if payload.status in {"RESOLVED", "CLOSED"} and not payload.resolution_note.strip():
            raise HTTPException(422, "请填写盘点抽查或复核结论，不能直接清除差异标记")
    if exception.source_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
        batch = db.get(CartonImportBatch, exception.source_id)
        if batch is not None and batch.factory_id == factory_id and batch.status == "REJECTED":
            raise HTTPException(409, "来源导入批次已整批撤销，异常不能继续处理或重新打开")
    if exception.source_type == "ORDER":
        source_order = db.get(CartonOrder, exception.source_id)
        if source_order is not None and source_order.factory_id == factory_id and source_order.deleted_at:
            raise HTTPException(409, "来源订单已从台账删除，历史异常不能重新打开")
    if exception.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="异常记录已更新，请刷新后重试")
    if exception.status == "CLOSED" and payload.status != "OPEN":
        raise HTTPException(status_code=409, detail="已关闭异常只能重新打开")
    timestamp = now_text()
    exception.status = payload.status
    if payload.owner_department:
        exception.owner_department = payload.owner_department
    exception.resolution_note = payload.resolution_note
    exception.revision += 1
    exception.updated_by = user.id
    exception.updated_by_name = user.display_name
    exception.updated_at = timestamp
    if payload.status in {"RESOLVED", "CLOSED"}:
        if exception.source_type == "WEEKLY_SCHEDULE" and batch is not None:
            from app.services.carton_dashboard import SourceIndex
            from app.services.carton_schedule_decisions import record_review
            source = SourceIndex(import_batch_out(batch).parse_summary.get("rows", [])).find(
                CartonExceptionOut.model_validate(exception).model_dump())
            if source:
                derived_date = exception.category == "SCHEDULE_DATE_MISMATCH" and exception.title == PLACED_DATE_EXCEPTION_TITLE
                record_review(db, user, factory_id, batch.id, source.get("source_sheet"), source.get("source_row"),
                              strict=False, from_date_exception=derived_date)
        exception.resolved_by = user.id
        exception.resolved_by_name = user.display_name
        exception.resolved_at = timestamp
    else:
        exception.resolved_by = ""
        exception.resolved_by_name = ""
        exception.resolved_at = ""
    _audit(
        db,
        user,
        factory_id,
        "EXCEPTION_STATUS_UPDATED",
        "carton_exception",
        exception.id,
        {"status": payload.status, "resolution_note": payload.resolution_note},
    )
    db.flush()
    if commit:
        db.commit()
        db.refresh(exception)
    return exception


def audit_query_options(db, factory_id):
    from app.services.carton_query import AUDIT_LABELS
    events = list(db.scalars(select(CartonAuditEvent.event_type).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.entity_type.notin_(['carton_material_folder', 'carton_material_default', 'carton_material_request', 'carton_print_split'])).distinct()))
    actors = db.execute(select(CartonAuditEvent.actor_user_id, CartonAuditEvent.actor_name).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.entity_type.notin_(['carton_material_folder', 'carton_material_default', 'carton_material_request', 'carton_print_split'])).distinct()).all()
    names = dict(actors)
    return dict(event_types={code: AUDIT_LABELS.get(code, "其他纸箱操作") for code in sorted(events)},
                actors=[{"id": key, "name": value or key} for key, value in sorted(names.items(), key=lambda pair: pair[1] or pair[0])])


def list_audit_events(
    db: Session,
    factory_id: str,
    *,
    search: str = "",
    event_type: str = "",
    actor_user_id: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 100,
    offset: int = 0,
    sort: str = "DESC",
    summary_only: bool = False,
) -> tuple[int, list[CartonAuditEventOut]]:
    from app.services.carton_query import AUDIT_LABELS, date_bounds, literal_pattern
    first, after = date_bounds(date_from, date_to)
    query = select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type.notin_(['carton_material_folder', 'carton_material_default', 'carton_material_request', 'carton_print_split']))
    if event_type:
        query = query.where(CartonAuditEvent.event_type == event_type)
    if actor_user_id:
        query = query.where(CartonAuditEvent.actor_user_id == actor_user_id)
    if first:
        query = query.where(CartonAuditEvent.created_at >= first)
    if after:
        query = query.where(CartonAuditEvent.created_at < after)
    if search:
        pattern = literal_pattern(search)
        query = query.where(
            or_(
                CartonAuditEvent.event_type.ilike(pattern, escape="!"),
                CartonAuditEvent.entity_type.ilike(pattern, escape="!"),
                CartonAuditEvent.entity_id.ilike(pattern, escape="!"),
                CartonAuditEvent.actor_name.ilike(pattern, escape="!"),
                CartonAuditEvent.detail_json.ilike(pattern, escape="!"),
                CartonAuditEvent.event_type.in_([key for key, label in AUDIT_LABELS.items() if search.casefold() in label.casefold()]),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if summary_only:
        query = query.options(defer(CartonAuditEvent.detail_json, raiseload=True))
    rows = list(
        db.scalars(
            query.order_by(CartonAuditEvent.sequence.asc() if sort == "ASC" else CartonAuditEvent.sequence.desc()).limit(limit).offset(offset)
        ).all()
    )
    items: list[CartonAuditEventOut] = []
    for row in rows:
        try:
            detail = {} if summary_only else json.loads(row.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            detail = {"message": "历史操作详情无法解析"}
        if row.entity_type == "carton_monthly_settlement" and isinstance(detail, dict):
            detail = {key: detail[key] for key in ("version", "reason", "fingerprint", "totals") if key in detail}
        if row.id.startswith(("CAE-REQ-", "CAE-OCR-")) and isinstance(detail, dict):
            detail.pop("request", None)  # Transport retry evidence is not a business log field.
        items.append(
            CartonAuditEventOut(
                sequence=row.sequence,
                id=row.id,
                factory_id=row.factory_id,
                event_type=row.event_type,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                detail=detail if isinstance(detail, dict) else {"value": detail},
                detail_loaded=not summary_only,
                actor_user_id=row.actor_user_id,
                actor_name=row.actor_name,
                created_at=row.created_at,
            )
        )
    return int(total), items


def get_audit_event(db: Session, factory_id: str, event_id: str) -> CartonAuditEventOut:
    row = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory_id, CartonAuditEvent.id == event_id))
    if row is None or row.entity_type in {'carton_material_folder', 'carton_material_default', 'carton_material_request', 'carton_print_split'}:
        raise HTTPException(404, "操作记录不存在")
    try:
        detail = json.loads(row.detail_json or "{}")
    except (TypeError, json.JSONDecodeError):
        detail = {"message": "历史操作详情无法解析"}
    if row.id.startswith(("CAE-REQ-", "CAE-OCR-")) and isinstance(detail, dict):
        detail.pop("request", None)
    return CartonAuditEventOut(sequence=row.sequence, id=row.id, factory_id=row.factory_id,
        event_type=row.event_type, entity_type=row.entity_type, entity_id=row.entity_id,
        detail=detail if isinstance(detail, dict) else {"value": detail}, actor_user_id=row.actor_user_id,
        actor_name=row.actor_name, created_at=row.created_at)


def _period_bounds(period: str) -> tuple[str, str]:
    year, month = (int(part) for part in period.split("-"))
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start.isoformat(), end.isoformat()


def _pricing_issues(valuation: Valuation, customer_code: str, currency: str) -> list[dict]:
    issues = [(row, "入库单价待核实（原单价为 0）", True) for row in valuation.missing]
    issues += [(row, message, False) for row, message in valuation.errors]
    result = []
    seen = set()
    for row, message, can_price in issues:
        if row.customer_code != customer_code or normalize_currency(row.currency) != currency:
            continue
        if (row.id, message) in seen:
            continue
        seen.add((row.id, message))
        result.append(dict(movement_id=row.id, source_type=row.source_type,
                           receipt_line_id=row.source_line_id if row.source_type == "RECEIPT" else None,
                           document_no=row.document_no, item_no=row.item_no,
                           packaging_type=row.packaging_type, occurred_at=row.occurred_at,
                           unit=row.unit, currency=currency, message=message, can_price=can_price))
    return result


_CLOSING_FIELDS = ("opening_quantity", "inbound_quantity", "outbound_quantity", "adjustment_quantity", "ending_quantity", "ending_amount")


def _closing_unit_quantities(rows, period):
    start, end = (ledger_time(day) for day in _period_bounds(period))
    units = defaultdict(lambda: {field: Decimal(0) for field in _CLOSING_FIELDS[:-1]})
    for row in rows:
        timestamp = ledger_time(row.occurred_at)
        if timestamp >= end:
            continue
        values = units[row.unit]
        field = ("opening_quantity" if timestamp < start else
                 "inbound_quantity" if row.movement_type == "INBOUND" else
                 "outbound_quantity" if row.movement_type == "OUTBOUND" else "adjustment_quantity")
        values[field] += -row.quantity if field == "outbound_quantity" else row.quantity
        values["ending_quantity"] += row.quantity
    return [{"unit": unit, **{field: format(quantity(value), "f") for field, value in values.items()}}
            for unit, values in sorted(units.items())]


def _saved_closing_units(db, closing, context=None):
    if context is not None:
        return context["units"].get(closing.id)
    # Extend existing immutable generation/price evidence; never rewrite a locked row.
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == closing.factory_id,
        CartonAuditEvent.event_type.in_(["CLOSING_GENERATED", "INVENTORY_PRICE_CONFIRMED", "INVENTORY_PRICE_CORRECTED"]),
        CartonAuditEvent.detail_json.contains(f'"{closing.id}"'),
    ).order_by(CartonAuditEvent.sequence.desc()))
    for event in events:
        snapshots = json.loads(event.detail_json or "{}").get("closing_unit_snapshots", {})
        if closing.id in snapshots:
            return snapshots[closing.id]
    return None


def _closing_current_snapshot(db: Session, closing: CartonClosing, valuation: Valuation, context=None) -> dict[str, Decimal]:
    start, end = _period_bounds(closing.period)
    rows = (ledger_rows(db, closing.factory_id, before=end, customer=closing.customer_code) if context is None else
            [row for row in context["rows"] if row.customer_code == closing.customer_code and ledger_time(row.occurred_at) < ledger_time(end)])
    result = {field: Decimal(0) for field in _CLOSING_FIELDS}
    for row in rows:
        if normalize_currency(row.currency) != normalize_currency(closing.currency):
            continue
        if ledger_time(row.occurred_at) < ledger_time(start):
            result["opening_quantity"] += row.quantity
        elif row.movement_type == "INBOUND":
            result["inbound_quantity"] += row.quantity
        elif row.movement_type == "OUTBOUND":
            result["outbound_quantity"] -= row.quantity
        else:
            result["adjustment_quantity"] += row.quantity
        result["ending_quantity"] += row.quantity
        result["ending_amount"] += valuation.amounts[row.id]
    result["ending_amount"] = result["ending_amount"].quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    return result


def _closing_snapshot_stale(db: Session, closing: CartonClosing, valuation: Valuation, context=None) -> bool:
    if any(getattr(closing, field) != value for field, value in _closing_current_snapshot(db, closing, valuation, context).items()):
        return True
    saved = _saved_closing_units(db, closing, context)
    if saved is None:
        return False  # Missing legacy evidence is disclosed separately, never invented.
    rows = [row for row in (context["rows"] if context is not None else ledger_rows(db, closing.factory_id))
            if row.customer_code == closing.customer_code and normalize_currency(row.currency) == normalize_currency(closing.currency)]
    return saved != _closing_unit_quantities(rows, closing.period)


def _closing_audit_snapshot(closing: CartonClosing) -> dict:
    return {name: getattr(closing, name) for name in (*_CLOSING_FIELDS, "period", "customer_code", "currency",
        "status", "revision", "confirmed_by", "confirmed_at", "locked_by", "locked_at", "generated_at")}


def closing_out(db: Session, closing: CartonClosing, context=None) -> CartonClosingOut:
    if context is None:
        context = _closing_read_context(db, closing.factory_id)
    result = CartonClosingOut.model_validate(closing)
    saved = _saved_closing_units(db, closing, context)
    result.quantities_by_unit = [CartonClosingUnitQuantities(**item) for item in saved or []]
    result.quantity_snapshot_missing = saved is None
    _, end = _period_bounds(closing.period)
    if context is None:
        valuation = load_valuation(db, closing.factory_id, before=end)
    else:
        if end not in context["valuations"]:
            context["valuations"][end] = value_movements(
                [row for row in context["rows"] if ledger_time(row.occurred_at) < ledger_time(end)], context["events"])
        valuation = context["valuations"][end]
    result.snapshot_stale = _closing_snapshot_stale(db, closing, valuation, context)
    if closing.status != "LOCKED":
        result.pricing_issues = [CartonPricingIssueOut(**issue) for issue in
                                 _pricing_issues(valuation, closing.customer_code, closing.currency)]
        result.pricing_issues.extend(_prior_locked_price_issues(db, closing, context))
    return result


def _closing_read_context(db, factory):
    # Serialize header/evidence/ledger reads with all inventory writers. Acquiring
    # the lock expires any ORM header loaded before a concurrent regeneration.
    lock_transaction(db, "carton-inventory", factory)
    events = list(db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory).order_by(CartonAuditEvent.sequence.desc())))
    units = {}
    for event in events:
        if event.event_type in {"CLOSING_GENERATED", "INVENTORY_PRICE_CONFIRMED", "INVENTORY_PRICE_CORRECTED"}:
            for identifier, values in json.loads(event.detail_json or "{}").get("closing_unit_snapshots", {}).items():
                units.setdefault(identifier, values)
    return {"rows": ledger_rows(db, factory), "events": events, "units": units, "valuations": {}}


def closing_outputs(db, closings):
    contexts = {factory: _closing_read_context(db, factory) for factory in sorted({row.factory_id for row in closings})}
    return [closing_out(db, closing, contexts[closing.factory_id]) for closing in closings]


def _prior_locked_price_issues(db: Session, closing: CartonClosing, context=None) -> list[CartonPricingIssueOut]:
    previous = db.scalar(select(CartonClosing).where(
        CartonClosing.factory_id == closing.factory_id,
        CartonClosing.customer_code == closing.customer_code,
        CartonClosing.currency == closing.currency,
        CartonClosing.period < closing.period,
        CartonClosing.status == "LOCKED",
    ).order_by(CartonClosing.period.desc()).limit(1))
    if previous is None:
        return []
    _, end = _period_bounds(previous.period)
    if context is None:
        valuation = load_valuation(db, closing.factory_id, before=end)
    else:
        if end not in context["valuations"]:
            context["valuations"][end] = value_movements(
                [row for row in context["rows"] if ledger_time(row.occurred_at) < ledger_time(end)], context["events"])
        valuation = context["valuations"][end]
    amount = sum((b.amount for key, b in valuation.balances.items()
                  if key[1] == closing.customer_code and key[-1] == closing.currency), Decimal(0))
    if amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP) == previous.ending_amount and not _closing_snapshot_stale(db, previous, valuation, context):
        return []
    return [CartonPricingIssueOut(
        movement_id=previous.id, document_no=f"{previous.period} 已锁账月结", item_no="", packaging_type="",
        occurred_at=f"{previous.period}-01", unit="", currency=closing.currency,
        message="历史锁账数量或金额与当前库存计价不一致，须先单独核对历史账务；系统不会改写已锁账快照",
    )]


def confirm_inventory_price(db: Session, movement_id: str, payload: CartonInventoryPriceConfirmRequest, user: AuthContext) -> None:
    factory_id = require_carton_factory(payload.factory_id)
    lock_transaction(db, "carton-inventory", factory_id)
    # Serialize price decisions with one another; original quantity/price evidence
    # is never overwritten. The existing closing permission guards this action.
    db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory_id)
               .values(updated_at=CartonSupplier.updated_at))
    row = db.get(CartonInventoryMovement, movement_id)
    if row is None or row.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="库存流水不存在")
    if row.source_type == "RECEIPT":
        raise HTTPException(409, f"收料行 {row.source_line_id} 请进入核价 / 改价，由双方核对")
    imported = row.source_type == "HISTORY_INVENTORY" and row.movement_type == "ADJUSTMENT" and db.scalar(
        select(CartonAuditEvent.id).where(CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.entity_id == row.source_id, CartonAuditEvent.event_type == "HISTORY_INVENTORY_IMPORTED").limit(1))
    if not imported or row.reversal_of_movement_id or db.scalar(select(CartonInventoryMovement.id).where(
            CartonInventoryMovement.factory_id == factory_id, CartonInventoryMovement.reversal_of_movement_id == row.id)):
        raise HTTPException(409, "单边补价仅适用于有期初导入凭证且未冲销的库存")
    from app.services.carton_supplier_settlement import movement_guard
    movement_guard(db, row)
    if row.quantity <= 0 or row.movement_type == "REVERSAL" or row.unit_price != 0:
        raise HTTPException(status_code=409, detail="仅可核实缺价的入库或期初正调整记录")
    from app.services.carton_price_correction import COST_EVENT
    existing = db.scalar(select(CartonAuditEvent.id).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "carton_inventory_movement",
        CartonAuditEvent.event_type.in_(["INVENTORY_PRICE_CONFIRMED", COST_EVENT]),
        CartonAuditEvent.entity_id == row.id,
    ))
    if existing:
        raise HTTPException(status_code=409, detail="该单价已核实，请刷新月结")
    affected = list(db.scalars(select(CartonClosing).where(
        CartonClosing.factory_id == factory_id, CartonClosing.customer_code == row.customer_code,
        CartonClosing.currency == normalize_currency(row.currency),
        CartonClosing.period >= ledger_time(row.occurred_at).strftime("%Y-%m"),
    )).all())
    if any(c.status == "LOCKED" for c in affected):
        raise HTTPException(status_code=409, detail="补价会影响已锁账月份，须先由主管单独核对历史账务")
    price_event = _audit(db, user, factory_id, "INVENTORY_PRICE_CONFIRMED", "carton_inventory_movement", row.id,
           {"unit_price": payload.unit_price, "zero_price_confirmed": payload.zero_price_confirmed,
            "reason": payload.reason, "document_no": row.document_no, "item_no": row.item_no,
            "currency": row.currency, "unit": row.unit})
    # Price evidence changes require another review of affected unlocked snapshots.
    for closing in affected:
        closing.status = "DRAFT"
        closing.revision += 1
        closing.confirmed_by = closing.confirmed_at = ""
    db.flush()
    unit_snapshots = {}
    for closing in affected:
        start, end = _period_bounds(closing.period)
        valuation = load_valuation(db, factory_id, before=f"{end}T")
        rows = ledger_rows(db, factory_id, before=end, customer=closing.customer_code)
        rows = [row for row in rows if normalize_currency(row.currency) == closing.currency]
        closing.opening_quantity = quantity(sum((row.quantity for row in rows if ledger_time(row.occurred_at) < ledger_time(start)), Decimal(0)))
        current = [row for row in rows if ledger_time(row.occurred_at) >= ledger_time(start)]
        closing.inbound_quantity = quantity(sum((row.quantity for row in current if row.movement_type == "INBOUND"), Decimal(0)))
        closing.outbound_quantity = quantity(-sum((row.quantity for row in current if row.movement_type == "OUTBOUND"), Decimal(0)))
        closing.adjustment_quantity = quantity(sum((row.quantity for row in current if row.movement_type not in {"INBOUND", "OUTBOUND"}), Decimal(0)))
        closing.ending_quantity = quantity(sum((row.quantity for row in rows), Decimal(0)))
        closing.ending_amount = sum((valuation.amounts[row.id] for row in rows), Decimal(0)).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
        closing.generated_by = user.id
        closing.generated_by_name = user.display_name
        closing.generated_at = now_text()
        unit_snapshots[closing.id] = _closing_unit_quantities(rows, closing.period)
    price_detail = json.loads(price_event.detail_json)
    price_detail["closing_unit_snapshots"] = unit_snapshots
    price_event.detail_json = json.dumps(price_detail, ensure_ascii=False, sort_keys=True)
    db.commit()


def generate_closings(
    db: Session,
    payload: CartonClosingGenerateRequest,
    user: AuthContext,
) -> list[CartonClosing]:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    start, end = _period_bounds(payload.period)
    movements = ledger_rows(db, factory_id, before=end)
    if payload.customer_code:
        movements = [row for row in movements if row.customer_code == payload.customer_code]
    valuation = load_valuation(db, factory_id, before=f"{end}T")
    customer_names: dict[str, str] = {}
    aggregates: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(
        lambda: {
            "opening": Decimal(0),
            "inbound": Decimal(0),
            "outbound": Decimal(0),
            "adjustment": Decimal(0),
            "ending": Decimal(0),
            "amount": Decimal(0),
        }
    )
    for movement in movements:
        customer_names[movement.customer_code] = movement.customer_name
        currency = normalize_currency(movement.currency)
        values = aggregates[(movement.customer_code, currency)]
        if ledger_time(movement.occurred_at) < ledger_time(start):
            values["opening"] += movement.quantity
        else:
            if movement.movement_type == "INBOUND":
                values["inbound"] += movement.quantity
            elif movement.movement_type == "OUTBOUND":
                values["outbound"] += -movement.quantity
            else:
                values["adjustment"] += movement.quantity
        values["ending"] += movement.quantity
        values["amount"] += valuation.amounts[movement.id]

    timestamp = now_text()
    closings: list[CartonClosing] = []
    previous_snapshots = []
    unit_snapshots = {}
    for (customer_code, currency), values in sorted(aggregates.items()):
        existing = db.scalar(
            select(CartonClosing).where(
                CartonClosing.factory_id == factory_id,
                CartonClosing.period == payload.period,
                CartonClosing.customer_code == customer_code,
                CartonClosing.currency == currency,
            )
        )
        if existing is not None and existing.status == "LOCKED":
            closings.append(existing)
            continue
        if existing is not None:
            previous_snapshots.append({"id": existing.id, **_closing_audit_snapshot(existing)})
        closing = existing or CartonClosing(
            id=f"CCL-{uuid4().hex}",
            factory_id=factory_id,
            period=payload.period,
            customer_code=customer_code,
            customer_name=customer_names[customer_code],
            opening_quantity=Decimal(0),
            inbound_quantity=Decimal(0),
            outbound_quantity=Decimal(0),
            adjustment_quantity=Decimal(0),
            ending_quantity=Decimal(0),
            ending_amount=Decimal(0),
            currency=currency,
            status="DRAFT",
            revision=1,
            generated_by=user.id,
            generated_by_name=user.display_name,
            generated_at=timestamp,
            confirmed_by="",
            confirmed_at="",
            locked_by="",
            locked_at="",
        )
        if existing is not None:
            closing.revision += 1
            closing.confirmed_by = closing.confirmed_at = ""
        closing.customer_name = customer_names[customer_code]
        closing.currency = currency
        closing.opening_quantity = quantity(values["opening"])
        closing.inbound_quantity = quantity(values["inbound"])
        closing.outbound_quantity = quantity(values["outbound"])
        closing.adjustment_quantity = quantity(values["adjustment"])
        closing.ending_quantity = quantity(values["ending"])
        closing.ending_amount = values["amount"].quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
        closing.status = "DRAFT"
        closing.generated_by = user.id
        closing.generated_by_name = user.display_name
        closing.generated_at = timestamp
        if existing is None:
            db.add(closing)
        closings.append(closing)
        unit_snapshots[closing.id] = _closing_unit_quantities(
            [row for row in movements if row.customer_code == customer_code and normalize_currency(row.currency) == currency],
            closing.period,
        )
    _audit(
        db,
        user,
        factory_id,
        "CLOSING_GENERATED",
        "carton_closing_period",
        payload.period,
        {
            "closing_count": len(closings),
            "previous_snapshots": previous_snapshots,
            "closing_unit_snapshots": unit_snapshots,
            "customer_code": payload.customer_code or "",
            "currencies": sorted({closing.currency for closing in closings}),
        },
    )
    db.commit()
    return closings


def list_closings(
    db: Session,
    factory_id: str,
    *,
    period: str = "",
    customer_code: str = "",
) -> list[CartonClosing]:
    lock_transaction(db, "carton-inventory", factory_id)
    query = select(CartonClosing).where(CartonClosing.factory_id == factory_id)
    if period:
        query = query.where(CartonClosing.period == period)
    if customer_code:
        query = query.where(CartonClosing.customer_code == customer_code)
    return list(
        db.scalars(
            query.order_by(
                CartonClosing.period.desc(),
                CartonClosing.customer_name,
                CartonClosing.currency,
            )
        ).all()
    )


def unlock_closing(db: Session, closing_id: str, payload: CartonClosingUnlockRequest, user: AuthContext) -> CartonClosing:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    closing = db.get(CartonClosing, closing_id)
    if closing is None or closing.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="月结记录不存在")
    if closing.status != "LOCKED" or closing.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="月结状态或版本已变化，请刷新后重试")
    later = db.scalar(select(CartonClosing).where(
        CartonClosing.factory_id == factory_id, CartonClosing.customer_code == closing.customer_code,
        CartonClosing.currency == closing.currency, CartonClosing.period > closing.period,
        CartonClosing.status == "LOCKED",
    ).order_by(CartonClosing.period.desc()).limit(1))
    if later:
        raise HTTPException(status_code=409, detail=f"{later.period} 已最终锁账，请先从最新月份依次解锁，避免后续账目失去核对依据")
    before = _closing_audit_snapshot(closing)
    closing.status = "DRAFT"
    closing.revision += 1
    closing.confirmed_by = closing.confirmed_at = ""
    closing.locked_by = closing.locked_at = ""
    _audit(db, user, factory_id, "CLOSING_UNLOCKED", "carton_closing", closing.id,
           {"reason": payload.reason, "before": before, "after_status": "DRAFT", "period": closing.period,
            "customer_code": closing.customer_code, "currency": closing.currency})
    db.commit()
    db.refresh(closing)
    return closing


def update_closing_status(
    db: Session,
    closing_id: str,
    payload: CartonClosingStatusRequest,
    user: AuthContext,
) -> CartonClosing:
    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    closing = db.get(CartonClosing, closing_id)
    if closing is None or closing.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="月结记录不存在")
    if closing.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="月结记录已更新，请刷新后重试")
    transitions = {"DRAFT": "PENDING", "PENDING": "CONFIRMED", "CONFIRMED": "LOCKED"}
    if transitions.get(closing.status) != payload.status:
        raise HTTPException(status_code=409, detail="月结状态必须依次经过待核对、已确认和锁账")
    if payload.status == "LOCKED" and closing.period >= business_now().strftime("%Y-%m"):
        raise HTTPException(status_code=409, detail="该月份尚未结束，只能核对确认，不能最终锁账；不影响正常收发货")
    if payload.status in {"CONFIRMED", "LOCKED"}:
        _, end = _period_bounds(closing.period)
        valuation = load_valuation(db, factory_id, before=f"{end}T")
        issues = _pricing_issues(valuation, closing.customer_code, closing.currency)
        if issues:
            summary = "；".join(f"{item['document_no']} / {item['item_no']}：{item['message']}" for item in issues[:5])
            raise HTTPException(status_code=409, detail=f"存在 {len(issues)} 项计价问题，不能确认或锁账。{summary}")
        historical_issues = _prior_locked_price_issues(db, closing)
        if historical_issues:
            raise HTTPException(status_code=409, detail=historical_issues[0].message)
        if _saved_closing_units(db, closing) is None:
            raise HTTPException(status_code=409, detail="旧月结尚未保存分单位数量，请重新生成草稿后核对")
        if _closing_snapshot_stale(db, closing, valuation):
            raise HTTPException(status_code=409, detail="核对快照的数量或金额已变化，请重新生成草稿并核对确认后再操作")
    timestamp = now_text()
    closing.status = payload.status
    closing.revision += 1
    if payload.status == "CONFIRMED":
        closing.confirmed_by = user.id
        closing.confirmed_at = timestamp
    elif payload.status == "LOCKED":
        closing.locked_by = user.id
        closing.locked_at = timestamp
    _audit(
        db,
        user,
        factory_id,
        f"CLOSING_{payload.status}",
        "carton_closing",
        closing.id,
        {
            "period": closing.period,
            "customer_code": closing.customer_code,
            "currency": closing.currency,
        },
    )
    db.commit()
    db.refresh(closing)
    return closing


def dashboard(db: Session, factory_id: str) -> CartonDashboardOut:
    open_order_count = db.scalar(
        select(func.count()).select_from(CartonOrder).where(
            CartonOrder.factory_id == factory_id,
            CartonOrder.status.not_in(("COMPLETED", "CANCELLED")),
        )
    ) or 0
    partial_order_count = db.scalar(
        select(func.count()).select_from(CartonOrder).where(
            CartonOrder.factory_id == factory_id,
            CartonOrder.status == "PARTIALLY_RECEIVED",
        )
    ) or 0
    pending_receipt_count = db.scalar(
        select(func.count()).select_from(CartonReceipt).where(
            CartonReceipt.factory_id == factory_id,
            CartonReceipt.status == "PENDING_CONFIRMATION",
        )
    ) or 0
    inventory_balance = db.scalar(
        select(func.coalesce(func.sum(CartonInventoryMovement.quantity), 0)).where(
            CartonInventoryMovement.factory_id == factory_id
        )
    ) or Decimal(0)
    unlocked_closing_count = db.scalar(
        select(func.count()).select_from(CartonClosing).where(
            CartonClosing.factory_id == factory_id,
            CartonClosing.status != "LOCKED",
        )
    ) or 0
    open_exception_count = db.scalar(
        select(func.count()).select_from(CartonException).where(
            CartonException.factory_id == factory_id,
            CartonException.status.in_(("OPEN", "IN_PROGRESS")),
            _visible_exception(),
        )
    ) or 0
    if open_exception_count and factory_id == "huakang-a":
        from app.services.carton_schedule_inspection import quiet_exception_ids
        open_exception_count -= len(quiet_exception_ids(db, factory_id))
    return CartonDashboardOut(
        factory_id=factory_id,
        open_order_count=int(open_order_count),
        partial_order_count=int(partial_order_count),
        pending_receipt_count=int(pending_receipt_count),
        inventory_balance=quantity(inventory_balance),
        unlocked_closing_count=int(unlocked_closing_count),
        open_exception_count=int(open_exception_count),
    )

def supplier_promise_changes(db: Session, factory_id: str, limit: int | None = 20,
                             *, acknowledged: set[str] | None = None) -> list[dict]:
    """Supplier acceptance promise changes after the first commitment, newest first."""
    factory_id = require_carton_factory(factory_id)
    events = db.scalars(
        select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_PAPER_ACCEPTED",
        ).order_by(CartonAuditEvent.sequence.desc())
    )
    items: list[dict] = []
    lines, orders = {}, {}
    for event in events:
        if acknowledged is not None and f"CHANGE:{event.id}" in acknowledged:
            continue
        try:
            detail = json.loads(event.detail_json or "{}")
        except json.JSONDecodeError:
            continue
        previous = str(detail.get("previous_promised_date") or "")
        current = str(detail.get("promised_date") or "")
        if not detail.get("promise_updated") or not previous or not current or previous == current:
            continue
        line_id = str(detail.get("line_id") or "")
        if line_id not in lines:
            lines[line_id] = db.get(CartonOrderLine, line_id)
        if event.entity_id not in orders:
            orders[event.entity_id] = db.get(CartonOrder, event.entity_id)
        line, order = lines[line_id], orders[event.entity_id]
        if (line is None or order is None or line.factory_id != factory_id
                or order.factory_id != factory_id or line.order_id != order.id):
            continue
        items.append({
            "id": event.id, "order_id": order.id, "order_no": order.order_no,
            "customer_name": order.customer_name, "packaging_type": line.packaging_type,
            "line_no": line.line_no, "previous_promised_date": previous, "promised_date": current,
            "actor_name": event.actor_name, "created_at": event.created_at,
        })
        if limit is not None and len(items) >= limit:
            break
    return items

def promise_notice_acks(db: Session, factory_id: str) -> list[str]:
    factory_id = require_carton_factory(factory_id)
    return list(db.scalars(
        select(CartonAuditEvent.entity_id).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "SUPPLIER_PROMISE_ACKNOWLEDGED",
            CartonAuditEvent.entity_type == "carton_promise_notice",
        ).distinct()
    ))


def acknowledge_promise_notice(db: Session, user, payload) -> dict:
    factory_id = require_carton_factory(payload.factory_id)
    _audit(db, user, factory_id, "SUPPLIER_PROMISE_ACKNOWLEDGED", "carton_promise_notice",
           payload.key, {"key": payload.key})
    db.commit()
    return {"key": payload.key}

def supplier_promise_notices(db: Session, factory_id: str, limit: int = 20, offset: int = 0) -> dict:
    """One inbox payload: promise-late orders, post-acceptance promise changes and acknowledgements."""
    factory_id = require_carton_factory(factory_id)
    from app.services import carton_supplier_portal as portal
    acknowledged = promise_notice_acks(db, factory_id)
    acknowledged_keys = set(acknowledged)
    late = []
    _, orders = list_orders(db, factory_id, limit=None, offset=0, collaboration_filter="LATE_PROMISE")
    for order in orders:
        summary = portal.acceptance_summary(db, order, get_order_lines(db, order.id))
        differences = [item for item in summary.get("delivery_differences", [])
                       if int(item.get("difference_days") or 0) > 0]
        if not differences:
            continue
        worst = max(differences, key=lambda item: int(item["difference_days"]))
        key = f"LATE:{order.order_no}:{worst.get('promised_date', '')}"
        if key in acknowledged_keys:
            continue
        late.append({
            "order_no": order.order_no, "customer_name": order.customer_name,
            "packaging_type": worst.get("packaging_type", ""), "promised_date": worst.get("promised_date", ""),
            "difference_days": int(worst["difference_days"]),
            "key": key,
        })
    changes = [{**item, "key": f"CHANGE:{item['id']}"} for item in supplier_promise_changes(
        db, factory_id, None, acknowledged=acknowledged_keys)]
    from app.services.carton_replenishment_promises import notices as replacement_notices
    replacement_late, replacement_changes = replacement_notices(db, factory_id, acknowledged_keys)
    late.extend(replacement_late)
    changes.extend(replacement_changes)
    return {"late": late[offset:offset + limit], "changes": changes[offset:offset + limit],
            "acknowledged": acknowledged, "total": len(late) + len(changes),
            "late_total": len(late), "change_total": len(changes),
            "has_more": offset + limit < max(len(late), len(changes))}
