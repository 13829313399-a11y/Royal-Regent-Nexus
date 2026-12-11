"""Factory policy, ledger precision, the factory transaction lock and audit records."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonClosing, CartonOrder, CartonOrderLine, CartonSupplier,
)
from app.services.auth import ALLOWED_FACTORY_IDS, AuthContext
from app.services.carton_ledger_time import ledger_time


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
    from app.services.carton_procurement import business_now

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
    from app.services.carton_procurement import now_text, uuid4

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


def paper_item_no(order: CartonOrder, line: CartonOrderLine) -> str:
    if order.order_kind == "REGULAR":
        return order.item_no
    return line.item_no or order.item_no


def _new_number(prefix: str) -> str:
    from app.services.carton_procurement import business_now, uuid4

    return f"{prefix}-{business_now().strftime('%y%m%d')}-{uuid4().hex.upper()}"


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
    from app.services.carton_procurement import lock_transaction

    lock_transaction(db, "carton-inventory", factory_id)
    db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory_id)
               .values(updated_at=CartonSupplier.updated_at))
    db.expire_all()
