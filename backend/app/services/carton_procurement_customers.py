"""Carton customers, fixed suppliers and factory-specific customer settings."""
from __future__ import annotations

import hashlib

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonCustomer, CartonOrder, CartonSupplier
from app.schemas.carton_procurement import CartonCustomerCreate, CartonCustomerUpdate
from app.services.auth import ALLOWED_FACTORY_IDS, AuthContext
from app.services.carton_procurement_shared import (
    CARTON_DEFAULT_SUPPLIER_CODE, CARTON_DEFAULT_SUPPLIER_NAME, require_carton_factory,
)


def configured_dongkang_supplier(db: Session, factory_id: str) -> CartonSupplier | None:
    return db.scalar(select(CartonSupplier).where(
        CartonSupplier.factory_id == factory_id,
        CartonSupplier.supplier_code == CARTON_DEFAULT_SUPPLIER_CODE,
    ))


def seed_carton_supplier_defaults(db: Session) -> int:
    from app.services.carton_procurement import now_text

    created = 0
    timestamp = now_text()
    for factory_id in sorted(ALLOWED_FACTORY_IDS):
        supplier_id = f"CSP-{factory_id}-{CARTON_DEFAULT_SUPPLIER_CODE}"
        if configured_dongkang_supplier(db, factory_id) is not None or db.get(CartonSupplier, supplier_id) is not None:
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


def _protect_b_ledger_customer(db, factory_id, *codes):
    if factory_id != "huakang-b":
        return
    from app.models.customer_order_ledger import OrderLedgerLine
    if db.scalar(select(OrderLedgerLine.id).where(
            OrderLedgerLine.factory_id == factory_id, OrderLedgerLine.customer_code.in_(codes)).limit(1)):
        raise HTTPException(409, "客户编号已有华康 B 业务订单，不能更换、删除或复用。可修改名称或停用客户。")


def create_customer(db: Session, payload: CartonCustomerCreate, user: AuthContext) -> CartonCustomer:
    from app.services.carton_procurement import _audit, _lock_receipt_factory, now_text, uuid4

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
    _protect_b_ledger_customer(db, factory_id, internal_code)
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
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, now_text,
    )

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
        if changes["customer_code"] != customer.customer_code:
            _protect_b_ledger_customer(db, factory_id, customer.customer_code, changes["customer_code"])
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
    from app.services.carton_procurement import _audit, _lock_receipt_factory, ensure_customer_operation

    factory_id = require_carton_factory(factory_id)
    _lock_receipt_factory(db, factory_id)
    customer = _get_customer(db, factory_id, customer_id)
    ensure_customer_operation(db, user, factory_id, customer.customer_code)
    _protect_b_ledger_customer(db, factory_id, customer.customer_code)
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
