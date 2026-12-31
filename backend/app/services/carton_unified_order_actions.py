"""One typed selection and atomic command boundary for all carton order kinds."""
from fastapi import HTTPException
from app.schemas import carton_procurement as regular_schema
from app.services import carton_procurement as core, carton_special_requests as special
from app.services.carton_order_projection import order_page_out


def main_reference(db, user, factory, item, *, view_only=False):
    from sqlalchemy import select
    from app.models.carton_procurement import CartonOrder
    order = db.scalar(select(CartonOrder).where(CartonOrder.factory_id == factory,
        CartonOrder.deleted_at.is_(None), CartonOrder.order_no == item.id))
    if order:
        expected = "REGULAR" if item.kind == "PURCHASE" else item.kind
        if order.order_kind != expected:
            raise HTTPException(404, "订单来源类型不符")
        if order.order_kind == "REGULAR":
            if not special.allowed(user, factory, "read"):
                raise HTTPException(403, "没有本厂订单读取权限")
            if not (view_only and special.can_view_factory_orders(user, factory)):
                core.ensure_customer_operation(db, user, factory, order.customer_code)
        else:
            core.ensure_order_resources(db, user, order, view_only=view_only)
    return order


def selected(db, user, payload):
    special.access(db, user, payload.factory_id)
    result, main = [], []
    for item in payload.items:
        order = main_reference(db, user, payload.factory_id, item, view_only=True)
        if order:
            entry = {"kind": item.kind}
            result.append(entry)
            main.append((entry, order))
        elif item.kind != "PURCHASE":
            try:
                row = special.detail(db, user, payload.factory_id, item.id)
            except HTTPException as error:
                if error.status_code == 404:
                    continue
                raise
            if row["kind"] == item.kind and not row["deleted"]:
                result.append({"kind": item.kind, "special": row})
    for (entry, _), projected in zip(main, order_page_out(db, [order for _, order in main])):
        entry["order"] = projected
    return result


def perform(db, user, payload, *, refresh_actor=None):
    user = special.locked_actor(db, user, payload.factory_id)
    if refresh_actor is not None:
        user = refresh_actor()
    if not special.allowed(user, payload.factory_id, "order_write"): raise HTTPException(403, "没有本厂订单操作权限")
    if payload.action == "DELETE" and not (special.allowed(user, payload.factory_id, "inventory_write") or special.allowed(user, payload.factory_id, "order_adjust")):
        raise HTTPException(403, "只有本厂主管或仓管可删除订单")
    digest, saved = special.replay(db, user, payload, "UNIFIED_" + payload.action)
    if saved:
        # Filling the customer after issue immediately changes who can see the order.
        for reference in payload.items:
            main_reference(db, user, payload.factory_id, reference)
        for item in saved["processed"]:
            special.ensure_customer_operation(db, user, payload.factory_id, item["customer_code"])
        return saved
    regular, processed = [], []
    # Authorize and validate every source before issuing any state transition.
    for item in payload.items:
        row = main_reference(db, user, payload.factory_id, item)
        if row:
            core.ensure_customer_operation(db, user, payload.factory_id, row.customer_code)
            if row.revision != item.expected_revision: raise HTTPException(409, f"订单 {item.id} 已更新，请刷新")
            if payload.action == "CONFIRM":
                if row.status not in {"DRAFT", "CONFIRMED"}: raise HTTPException(409, "所选订单已锁定或结束")
                core._require_order_complete(db, row)
            elif payload.action == "CANCEL":
                if row.status not in {"DRAFT", "CONFIRMED", "PENDING_SUPPLIER"}: raise HTTPException(409, "所选订单已有收料或已结束，请按退单流程处理")
                core._guard_no_supplier_transit(db, row)
                if core._order_has_business_activity(db, row): raise HTTPException(409, "所选订单已有收发记录")
            elif core.order_deletion_block_reason(db, row): raise HTTPException(409, core.order_deletion_block_reason(db, row))
            regular.append({"order_no": row.order_no, "expected_revision": row.revision})
        else:
            raise HTTPException(409, "历史订单仅供追溯，无法批量修改")
        processed.append({"kind": item.kind, "id": item.id, "customer_code": row.customer_code})
    try:
        if regular:
            args = dict(factory_id=payload.factory_id, items=regular)
            if payload.action == "CONFIRM": core.bulk_submit_orders_to_supplier(db, regular_schema.CartonOrderBulkSubmitRequest(**args), user, commit=False)
            elif payload.action == "CANCEL": core.bulk_cancel_orders(db, regular_schema.CartonOrderBulkCancelRequest(**args, reason=payload.reason), user, commit=False)
            else: core.bulk_delete_orders(db, regular_schema.CartonOrderBulkDeleteRequest(**args, reason=payload.reason), user, commit=False)
        response = {"processed": processed, "count": len(processed)}
        audit = core._audit(db, user, payload.factory_id, "UNIFIED_ORDER_" + payload.action, "carton_unified_order_batch", payload.request_id,
            {"fingerprint": digest, "request_id": payload.request_id, "reason": payload.reason, "response": response})
        audit.id = special.replay_id(user, payload)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise
