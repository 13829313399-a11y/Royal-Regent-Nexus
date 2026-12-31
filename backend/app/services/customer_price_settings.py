"""Factory-owned pricing inputs. Totals are never accepted by this API."""
import json
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.customer_price_settings import CustomerPriceSettings, CustomerPriceSettingsSnapshot
from app.schemas.customer_price_settings import (
    CustomerPriceSettingsOut, CustomerPriceSettingsUpdate, CustomerPriceSettingsSnapshotOut,
)
from app.services.auth import AuthContext, add_auth_audit, authorization_decision, can, now_text, time_window_is_active
from app.services.business_authz import is_wildcard_super_admin, shipping_position_allows


DEFAULTS_PATH = Path(__file__).resolve().parents[3] / "shared" / "customerPriceDefaults.json"
DEFINITIONS = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
CAIXING_FOLLOWER_KEYS = frozenset({"plastic_markup_rate", "plush_markup_rate", "machine_utilization_factor"})
HUAXING_360_ALLOCATION_KEYS = frozenset({
    "testing_allocation_qty", "tooling_allocation_qty", "sample_allocation_qty",
})


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _authorize(db, user, factory_id, permission="customer_price:settings_read"):
    if permission == "customer_price:settings_read" and shipping_position_allows(
        user, permission, factory_id, "sales-business"
    ):
        return
    department = user.profile.primary_department.strip() if user.profile else ""
    sales = department == "sales-business" if department else any(
        grant.department == "sales-business" and time_window_is_active(grant.valid_from, grant.valid_until)
        for grant in user.grants
    )
    if user.identity and user.identity.get("identity_mode") == "v2":
        sales = any(a["department_code"] == "sales-business" and a["factory_id"] == factory_id for a in user.identity["active_assignments_summary"])
    if (sales or is_wildcard_super_admin(user)) and can(user, permission, factory_id, "sales-business"):
        return
    add_auth_audit(db, "permission_denied", user.username, user.id,
                   f"{permission}@{factory_id}/sales-business")
    db.commit()
    raise HTTPException(403, "仅限获授权的业务人员访问客户报价基础资料")


def _definition(factory_id, customer_id):
    definition = DEFINITIONS.get(customer_id)
    if not definition or definition["factoryId"] != factory_id:
        raise HTTPException(404, "该厂区未配置此客户的报价资料")
    return definition


def _default(factory_id, customer_id):
    definition = _definition(factory_id, customer_id)
    return CustomerPriceSettingsOut(
        factory_id=factory_id, customer_id=customer_id, revision=0,
        materials=definition["materials"],
        rates={key: row["value"] for key, row in definition["rates"].items()},
        texts={key: row["value"] for key, row in definition["texts"].items()},
        rate_definitions={key: {k: v for k, v in row.items() if k != "value"}
                          for key, row in definition["rates"].items()},
        text_definitions={key: {"label": row["label"]} for key, row in definition["texts"].items()},
        updated_at="", updated_by_name="",
    )


def _out(row, *, merge_current_defaults=False):
    result = CustomerPriceSettingsOut.model_validate_json(row.settings_json)
    if not merge_current_defaults:
        # A frozen snapshot must never acquire parameters introduced after creation.
        return result
    defaults = _default(result.factory_id, result.customer_id)
    if result.customer_id == "caixing":
        # Revision zero is a cached default created on first snapshot, never a user edit.
        if result.revision == 0:
            return defaults
        result.rate_definitions = defaults.rate_definitions
    # Current EDU settings no longer expose a multiplier on the quoted route price.
    if result.customer_id == "edu":
        result.rates.pop("small_order_multiplier", None)
        if result.rate_definitions:
            result.rate_definitions.pop("small_order_multiplier", None)
    return result.model_copy(update={
        "rates": {**defaults.rates, **result.rates},
        "texts": {**defaults.texts, **result.texts},
        "rate_definitions": {**defaults.rate_definitions, **(result.rate_definitions or {})},
        "text_definitions": {**defaults.text_definitions, **(result.text_definitions or {})},
    })


def _validate(payload, definition):
    if set(payload.rates) != set(definition["rates"]):
        raise HTTPException(422, "报价参数必须完整且不能包含未知参数")
    if set(payload.texts) != set(definition["texts"]):
        raise HTTPException(422, "报价文字必须完整且不能包含未知字段")
    for key, value in payload.rates.items():
        kind = definition["rates"][key]["kind"]
        if ((kind in {"multiplier", "exchange"} and value <= 0)
                or (kind == "rate" and not 0 <= value <= 1)
                or (kind == "price" and value < 0)):
            raise HTTPException(422, f"报价参数数值无效：{key}")
    if definition.get("name") == "彩星":
        if payload.rates["minimum_order_qty"] <= 0 or not payload.rates["minimum_order_qty"].is_integer():
            raise HTTPException(422, "彩星最低订量必须为正整数")
        if payload.rates["machine_hours_per_day"] <= 0:
            raise HTTPException(422, "彩星啤机每日计价小时必须大于 0")
        if payload.rates["machine_utilization_factor"] <= 0:
            raise HTTPException(422, "彩星报客换算系数必须大于 0")
    if any(len(value) > 10000 for value in payload.texts.values()):
        raise HTTPException(422, "报价文字不能超过10000字")
    if definition.get("name") == "360（华兴临时）":
        if payload.rates["scrap_include_labor"] not in (0, 1):
            raise HTTPException(422, "360损耗基数必须为0（仅材料）或1（材料加人工）")
        for key in HUAXING_360_ALLOCATION_KEYS:
            quantity = payload.rates[key]
            if quantity <= 0 or quantity != int(quantity):
                raise HTTPException(422, "费用摊分数量必须为正整数")
        if any(row.currency != "USD" or row.unit != "kg" for row in payload.materials):
            raise HTTPException(422, "华兴360报客料价须使用USD/公斤")
        import re
        aliases = re.split(r"[;；\n]+", payload.texts["material_aliases"])
        seen = set()
        materials = {row.material.strip().upper() for row in payload.materials
                     if row.currency == "USD" and row.unit == "kg"}
        for alias in aliases:
            if not alias.strip():
                continue
            pair = [part.strip().upper() for part in alias.split("=")]
            if len(pair) != 2 or not all(pair) or pair[0] in seen or pair[1] not in materials:
                raise HTTPException(422, "料型对应须为唯一的 原料型=已维护USD/kg料型")
            seen.add(pair[0])


def _condition(factory_id, customer_id, revision):
    return (
        CustomerPriceSettings.factory_id == factory_id,
        CustomerPriceSettings.customer_id == customer_id,
        CustomerPriceSettings.revision == revision,
    )


def _conflict(db):
    db.rollback()
    raise HTTPException(409, "客户报价资料已更新，请刷新后重试")


def _audit(db, user, action, output, request=None):
    add_auth_audit(db, action, user.username, user.id, _json(output), request)


def get_settings(db: Session, factory_id: str, customer_id: str, user: AuthContext):
    _authorize(db, user, factory_id)
    _definition(factory_id, customer_id)
    row = db.get(CustomerPriceSettings, (factory_id, customer_id))
    return _out(row, merge_current_defaults=True) if row else _default(factory_id, customer_id)


def update_settings(db: Session, factory_id: str, customer_id: str,
                    payload: CustomerPriceSettingsUpdate, user: AuthContext, request: Request | None = None):
    _authorize(db, user, factory_id)
    definition = _definition(factory_id, customer_id)
    management = authorization_decision(user, "customer_price:settings_manage", factory_id, "sales-business")
    # Only the customer-specific allowlist is editable by sales operators.
    # Explicit denials and inactive permissions still take precedence.
    follower_maintenance = (
        not management[0] and management[1] == "default"
        and factory_id == "huaxing" and customer_id in {"three-sixty-huaxing", "caixing"}
    )
    if follower_maintenance:
        _authorize(db, user, factory_id, "customer_price:import_internal_quote")
        current = get_settings(db, factory_id, customer_id, user)
        if payload.revision != current.revision:
            _conflict(db)
        editable_keys = CAIXING_FOLLOWER_KEYS if customer_id == "caixing" else HUAXING_360_ALLOCATION_KEYS
        if customer_id == "caixing" and payload.materials != current.materials:
            raise HTTPException(403, "彩星跟客仅可维护加价比例及报客换算系数")
        protected_rates = {key: value for key, value in current.rates.items()
                           if key not in editable_keys}
        submitted_rates = {key: value for key, value in payload.rates.items()
                           if key not in editable_keys}
        if payload.texts != current.texts or submitted_rates != protected_rates:
            if customer_id == "caixing":
                raise HTTPException(403, "彩星跟客仅可维护加价比例及报客换算系数")
            raise HTTPException(403, "跟客可维护360料价及费用摊分数量；其他参数需要基础信息维护权限")
    else:
        _authorize(db, user, factory_id, "customer_price:settings_manage")
    _validate(payload, definition)
    result = CustomerPriceSettingsOut.model_validate({
        **_default(factory_id, customer_id).model_dump(),
        **payload.model_dump(), "revision": payload.revision + 1,
        "updated_at": now_text(), "updated_by_name": user.display_name,
    })
    values = dict(revision=result.revision, settings_json=result.model_dump_json(),
                  updated_at=result.updated_at, updated_by=user.id, updated_by_name=user.display_name)
    try:
        changed = db.execute(update(CustomerPriceSettings).where(
            *_condition(factory_id, customer_id, payload.revision)
        ).values(**values).execution_options(synchronize_session=False)).rowcount
        if not changed:
            if payload.revision != 0:
                _conflict(db)
            # Composite PK makes two simultaneous first saves conflict atomically.
            db.add(CustomerPriceSettings(factory_id=factory_id, customer_id=customer_id, **values))
            db.flush()
        _audit(db, user, "customer_price_settings_updated", {
            "factory_id": factory_id, "customer_id": customer_id,
            "previous_revision": payload.revision, "revision": result.revision,
        }, request)
        db.commit()
        db.expire_all()
    except IntegrityError:
        _conflict(db)
    return result


def create_snapshot(db: Session, factory_id: str, customer_id: str, revision: int,
                    user: AuthContext, request: Request | None = None):
    _authorize(db, user, factory_id)
    _authorize(db, user, factory_id, "customer_price:import_internal_quote")
    _definition(factory_id, customer_id)
    try:
        # A conditional no-op UPDATE locks the matched row until snapshot commit.
        # Reading then inserting would race a concurrent pricing update.
        changed = db.execute(update(CustomerPriceSettings).where(
            *_condition(factory_id, customer_id, revision)
        ).values(revision=revision).execution_options(synchronize_session=False)).rowcount
        if not changed:
            if revision != 0:
                _conflict(db)
            default = _default(factory_id, customer_id)
            db.add(CustomerPriceSettings(
                factory_id=factory_id, customer_id=customer_id, revision=0,
                settings_json=default.model_dump_json(), updated_at="", updated_by="", updated_by_name="",
            ))
            db.flush()
        db.expire_all()
        current = _out(db.get(CustomerPriceSettings, (factory_id, customer_id)), merge_current_defaults=True)
        snapshot_id = str(uuid4())
        db.add(CustomerPriceSettingsSnapshot(
            id=snapshot_id, factory_id=factory_id, customer_id=customer_id, revision=revision,
            settings_json=current.model_dump_json(), created_at=now_text(), created_by=user.id,
        ))
        _audit(db, user, "customer_price_settings_snapshotted", {
            "snapshot_id": snapshot_id, "factory_id": factory_id, "customer_id": customer_id, "revision": revision,
        }, request)
        db.commit()
    except IntegrityError:
        _conflict(db)
    return CustomerPriceSettingsSnapshotOut(**current.model_dump(), snapshot_id=snapshot_id)


def get_snapshot(db: Session, snapshot_id: str, user: AuthContext):
    row = db.get(CustomerPriceSettingsSnapshot, snapshot_id)
    if row is None:
        raise HTTPException(404, "报价资料快照不存在")
    _authorize(db, user, row.factory_id)
    return CustomerPriceSettingsSnapshotOut(**_out(row).model_dump(), snapshot_id=row.id)
