"""Purchase orders, amendments and procurement documents."""
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from typing import Literal
from urllib.parse import quote as url_quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import (
    _ensure_carton_reader_action,
    _ensure_order_adjustment_permission,
    _ensure_order_deletion_permission,
    _ensure_permission,
)
from app.core.time import business_now
from app.db import get_db
from app.schemas.carton_contract_merge import ContractMerge
from app.schemas.carton_material_correction import MaterialCorrectionAction, MaterialCorrectionCreate
from app.schemas.carton_order_division import OrderDivisionCreate
from app.schemas.carton_order_groups import OrderGroupCreate
from app.schemas.carton_order_split import SplitAction, SplitCreate, SplitReceiptPreview
from app.schemas.carton_print_split import PrintSplitAction, PrintSplitCreate
from app.schemas.carton_procurement import (
    CartonInventoryMovementOut,
    CartonOrderAppendRequest,
    CartonOrderBulkCancelRequest,
    CartonOrderBulkDeleteRequest,
    CartonOrderBulkSubmitRequest,
    CartonOrderCancelRequest,
    CartonOrderCreate,
    CartonOrderDatesRequest,
    CartonOrderHistorySuggestionListOut,
    CartonOrderListOut,
    CartonOrderOut,
    CartonOrderReduceRequest,
    CartonOrderReturnRequest,
    CartonOrderRushRequest,
    CartonOrderSelectionRequest,
    CartonOrderStockReturnRequest,
    CartonOrderSubmitRequest,
    CartonOrderSupplement,
    CartonOrderUpdate,
    CartonPurchaseOrderContextOut,
    CartonPurchaseOrderIssueCreate,
    CartonReplenishmentCreate,
    CartonReplenishmentOut,
    CartonReplenishmentUndo,
    PromiseNoticeAck,
)
from app.schemas.carton_schedule_batch import ScheduleBatchCreate, ScheduleBatchOrderOut
from app.services import (
    carton_file_jobs as file_jobs,
    carton_material_correction as material_corrections,
    carton_order_division as divisions,
    carton_order_split as order_splits,
    carton_print_split as print_splits,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import (
    acknowledge_promise_notice,
    append_order,
    bulk_cancel_orders,
    bulk_submit_orders_to_supplier,
    cancel_order,
    create_order_response,
    create_purchase_order_issue,
    create_purchase_order_issues_batch,
    get_order_by_no,
    get_order_lines,
    get_purchase_order_issue,
    list_orders,
    order_out,
    preview_order_stock_return,
    purchase_order_context,
    reduce_order,
    require_carton_factory,
    return_order,
    search_order_history_items,
    set_order_rush,
    submit_order_stock_return,
    submit_order_to_supplier,
    supplier_promise_notices,
    update_order,
    update_order_dates,
)
from app.services.carton_procurement_export import (
    XLSX_MEDIA_TYPE,
    build_purchase_order_issue_batch_workbook,
    build_purchase_order_issue_workbook,
    build_purchase_order_workbook,
)
from app.services.carton_purchase_batches import load_purchase_batch


router = APIRouter()


@router.get("/orders/{order_no}/splits")
def get_order_splits(order_no: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    from app.services.carton_procurement import get_regular_order_by_no
    order = get_regular_order_by_no(db, factory_id, order_no)
    from app.services.carton_customer_assignment import ensure_customer_operation
    from app.services.carton_special_requests import can_view_factory_orders
    if not can_view_factory_orders(current_user, factory_id):
        ensure_customer_operation(db, current_user, factory_id, order.customer_code)
    return order_splits.context(db, factory_id, order_no)


@router.post("/orders/{order_no}/splits", status_code=201)
def post_order_split(order_no: str, payload: SplitCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    _ensure_order_adjustment_permission(db, current_user, payload.factory_id)
    raise HTTPException(409, "旧数量归属拆单已停用，请刷新页面，通过订单拆分建立独立子订单")


@router.post("/order-splits/{split_id}/confirm")
def confirm_order_split(split_id: str, payload: SplitAction, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    for permission in ("read", "receipt_write", "inventory_write"):
        _ensure_permission(db, current_user, f"carton_procurement:{permission}", payload.factory_id)
    raise HTTPException(409, "旧库存归属拆单不再新增过账，请核对历史记录并使用独立订单拆分")


@router.post("/order-splits/{split_id}/cancel")
def cancel_order_split(split_id: str, payload: SplitAction, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    _ensure_order_adjustment_permission(db, current_user, payload.factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, payload.factory_id)
    plan = next((row for row in order_splits.plans(db, payload.factory_id) if row["id"] == split_id), None)
    if plan and plan["pairs"]:
        _ensure_permission(db, current_user, "carton_procurement:inventory_write", payload.factory_id)
    return order_splits.act(db, split_id, payload, current_user, cancel=True)


@router.post("/order-splits/receipt-preview")
def preview_receipt_split(payload: SplitReceiptPreview, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, payload.factory_id)
    return order_splits.receipt_preview(db, payload.factory_id, [line.model_dump() for line in payload.lines])


@router.get("/orders", response_model=CartonOrderListOut)
def get_orders(
    factory_id: str,
    order_kind: Literal["ALL", "REGULAR", "SAMPLE", "WORKSHOP_MISC"] = "REGULAR",
    responsibility_scope: Literal["OWN", "ALL"] = "OWN",
    receiving: bool = False,
    customer_code: str = Query(default="", max_length=64),
    search: str = Query(default="", max_length=128),
    status_filter: str = Query(default="", max_length=32),
    due_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    due_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    customer_name: str = Query(default="", max_length=128),
    order_from: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    order_to: str = Query(default="", pattern=r"^$|^\d{4}-\d{2}-\d{2}$"),
    due_filter: Literal["ALL", "OVERDUE", "TODAY", "DUE_SOON", "UPCOMING"] = "ALL",
    sort: Literal["ORDER_DESC", "DUE_ASC", "DUE_DESC"] = "ORDER_DESC",
    collaboration_filter: Literal["ALL", "NOT_ISSUED", "PENDING_CHANGE", "PENDING", "PARTIAL", "ACCEPTED", "NOT_REQUIRED", "CANCELLED", "LATE_PROMISE"] = "ALL",
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    statistics = {}
    total, items = list_orders(
        db,
        factory_id,
        order_kind=order_kind, order_reader=current_user, receiving=receiving,
        customer_code=customer_code.strip(),
        search=search.strip(),
        status_filter=status_filter.strip(),
        due_from=due_from.strip(),
        due_to=due_to.strip(),
        limit=limit,
        offset=offset,
        customer_name=customer_name, order_from=order_from, order_to=order_to, due_filter=due_filter, sort=sort,
        statistics=statistics, collaboration_filter=collaboration_filter, user=current_user if responsibility_scope == "OWN" else None,
    )
    from app.services.carton_order_projection import order_page_out
    return CartonOrderListOut(factory_id=factory_id, total=total, limit=limit,
        offset=offset, items=order_page_out(db, items), statistics=statistics)


@router.post("/orders/selection")
def read_selected_orders(payload: CartonOrderSelectionRequest, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from sqlalchemy import select
    from app.models.carton_procurement import CartonOrder
    from app.services.carton_order_projection import order_page_out
    factory = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    orders = list(db.scalars(select(CartonOrder).where(CartonOrder.factory_id == factory,
        CartonOrder.deleted_at.is_(None), CartonOrder.order_no.in_(payload.order_nos))))
    from app.services.carton_unified_order_actions import main_reference
    from app.schemas.carton_unified_orders import OrderRef
    for order in orders:
        if order.order_kind != "REGULAR":
            main_reference(db, current_user, factory, OrderRef(kind=order.order_kind, id=order.order_no), view_only=True)
    return {"items": order_page_out(db, orders)}


@router.get("/order-history/item-suggestions", response_model=CartonOrderHistorySuggestionListOut)
def get_order_history_item_suggestions(
    factory_id: str,
    item_no: str = Query(min_length=1, max_length=128),
    customer_code: str = Query(default="", max_length=64),
    limit: int = Query(default=8, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(
        db, current_user, "carton_procurement:read", factory_id
    )
    items = search_order_history_items(
        db,
        factory_id,
        item_no,
        customer_code=customer_code,
        limit=limit,
    )
    return CartonOrderHistorySuggestionListOut(
        factory_id=factory_id,
        query=item_no.strip(),
        total=len(items),
        items=items,
    )


@router.post("/order-groups/convert", response_model=list[CartonOrderOut], status_code=201)
def convert_order_group(payload: OrderGroupCreate, request: Request, db: Session = Depends(get_db),
                        current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_order_groups import create
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return create(db, payload, current_user,
        refresh_user=lambda: get_current_user(request=request, db=db),
        authorize=lambda user: _ensure_permission(db, user, "carton_procurement:order_write", payload.factory_id))


@router.post("/orders/merge-contract", response_model=list[CartonOrderOut])
def merge_order_contract(payload: ContractMerge, request: Request, db: Session = Depends(get_db),
                         current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_contract_merge import merge
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return merge(db, payload, current_user,
        refresh_user=lambda: get_current_user(request=request, db=db),
        authorize=lambda user: _ensure_permission(db, user, "carton_procurement:order_write", payload.factory_id))


@router.post("/orders/from-schedule-batch", response_model=list[ScheduleBatchOrderOut], status_code=201)
def post_schedule_batch(payload: ScheduleBatchCreate, request: Request, verify_only: bool = False, db: Session = Depends(get_db),
                        current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_schedule_batch import create
    from app.services.carton_schedule_read import schedule_read
    factory = _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    with schedule_read(db, factory):
        return create(db, payload, current_user, verify_only=verify_only,
            refresh_user=lambda: get_current_user(request=request, db=db),
            authorize=lambda user: _ensure_permission(db, user, "carton_procurement:order_write", factory))


@router.post("/orders", response_model=CartonOrderOut, status_code=201)
def post_order(
    payload: CartonOrderCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import ensure_draft_editor
    ensure_draft_editor(db, current_user, payload.factory_id, kind=payload.order_kind)
    return create_order_response(db, payload, current_user)


@router.patch("/orders/{order_no}", response_model=CartonOrderOut)
def patch_order(
    order_no: str,
    payload: CartonOrderUpdate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return order_out(db, update_order(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/submit-supplier", response_model=CartonOrderOut)
def post_order_submit_supplier(
    order_no: str,
    payload: CartonOrderSubmitRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return order_out(db, submit_order_to_supplier(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/dates", response_model=CartonOrderOut)
def post_order_dates(
    order_no: str,
    payload: CartonOrderDatesRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, require_carton_factory(payload.factory_id))
    order = get_order_by_no(db, require_carton_factory(payload.factory_id), order_no)
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED"}:
        _ensure_order_adjustment_permission(db, current_user, payload.factory_id)
    return order_out(db, update_order_dates(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/rush", response_model=CartonOrderOut)
def post_order_rush(
    order_no: str,
    payload: CartonOrderRushRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return order_out(db, set_order_rush(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/append", response_model=CartonOrderOut)
def post_order_append(
    order_no: str,
    payload: CartonOrderAppendRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import _lock_receipt_factory
    _lock_receipt_factory(db, require_carton_factory(payload.factory_id))
    order = get_order_by_no(db, require_carton_factory(payload.factory_id), order_no)
    if order.status in {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"}:
        _ensure_order_adjustment_permission(db, current_user, payload.factory_id)
    else:
        _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return order_out(db, append_order(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/replenish", response_model=CartonReplenishmentOut, status_code=201)
def post_order_replenish(
    order_no: str,
    payload: CartonReplenishmentCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_replenishment import replenish_order
    for permission in ("order_write", "inventory_write"):
        _ensure_permission(db, current_user, f"carton_procurement:{permission}", payload.factory_id)
    return replenish_order(db, order_no, payload, current_user)


@router.patch("/orders/{order_no}/supplement", response_model=CartonOrderOut)
def supplement_order_info(order_no: str, payload: CartonOrderSupplement, db: Session = Depends(get_db),
                              current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import supplement_sent_order
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return order_out(db, supplement_sent_order(db, current_user, order_no, payload))


@router.post("/orders/{order_no}/replenishments/{issue_id}/undo")
def undo_order_replenishment(order_no: str, issue_id: str, payload: CartonReplenishmentUndo,
                            db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_replenishment import undo_replenishment
    for action in ("order_write", "inventory_write"):
        _ensure_permission(db, current_user, f"carton_procurement:{action}", payload.factory_id)
    return undo_replenishment(db, order_no, issue_id, payload, current_user)


@router.post("/orders/{order_no}/reduce", response_model=CartonOrderOut)
def post_order_reduce(
    order_no: str,
    payload: CartonOrderReduceRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_order_adjustment_permission(db, current_user, payload.factory_id)
    return order_out(db, reduce_order(db, order_no, payload, current_user))


@router.post("/orders/bulk-delete", status_code=204)
def post_orders_bulk_delete(
    payload: CartonOrderBulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import bulk_delete_orders
    _ensure_order_deletion_permission(db, current_user, payload.factory_id)
    bulk_delete_orders(db, payload, current_user)


@router.post("/orders/{order_no}/delete", status_code=204)
def post_order_delete(
    order_no: str,
    payload: CartonOrderCancelRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    from app.services.carton_procurement import delete_order
    _ensure_order_deletion_permission(db, current_user, payload.factory_id)
    delete_order(db, order_no, payload, current_user)


@router.post("/orders/{order_no}/cancel", response_model=CartonOrderOut)
def post_order_cancel(
    order_no: str,
    payload: CartonOrderCancelRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    return order_out(db, cancel_order(db, order_no, payload, current_user))


@router.post("/orders/{order_no}/return", response_model=CartonOrderOut)
def post_order_return(
    order_no: str,
    payload: CartonOrderReturnRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    for permission in ("order_write", "inventory_write"):
        _ensure_permission(db, current_user, f"carton_procurement:{permission}", payload.factory_id)
    return order_out(db, return_order(db, order_no, payload, current_user))


@router.get("/orders/{order_no}/return-stock")
def get_order_stock_return(
    order_no: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return preview_order_stock_return(db, factory_id, order_no, current_user)


@router.post("/orders/{order_no}/return-stock", response_model=list[CartonInventoryMovementOut], status_code=201)
def post_order_stock_return(
    order_no: str,
    payload: CartonOrderStockReturnRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return submit_order_stock_return(db, order_no, payload, current_user,
                                     refresh_actor=lambda: get_current_user(request, db))


@router.post("/orders/bulk-cancel", response_model=list[CartonOrderOut])
def post_orders_bulk_cancel(
    payload: CartonOrderBulkCancelRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    from app.services.carton_order_projection import order_page_out
    return order_page_out(db, bulk_cancel_orders(db, payload, current_user))


@router.post("/orders/bulk-submit-supplier", response_model=list[CartonOrderOut])
def post_orders_bulk_submit_supplier(
    payload: CartonOrderBulkSubmitRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    from app.services.carton_order_projection import order_page_out
    return order_page_out(db, bulk_submit_orders_to_supplier(db, payload, current_user))


@router.get("/orders/{order_no}/purchase-order.xlsx")
def get_purchase_order_workbook(
    order_no: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_procurement import ensure_order_resources
    ensure_order_resources(db, current_user, order, view_only=True)
    content = build_purchase_order_workbook(
        order,
        get_order_lines(db, order.id),
        generated_at=business_now(),
    )
    file_name = f"{order.order_no}_纸箱采购单.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}"},
    )


@router.get("/orders/{order_no}/schedule-changes")
def get_order_schedule_changes(order_no: str, factory_id: str, db: Session = Depends(get_db),
                               current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import ensure_order_resources
    from app.services.carton_schedule_decisions import order_history
    factory = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    order = get_order_by_no(db, factory, order_no)
    ensure_order_resources(db, current_user, order, view_only=True)
    return {"items": order_history(db, order)}


@router.get(
    "/orders/{order_no}/purchase-order-context",
    response_model=CartonPurchaseOrderContextOut,
)
def get_purchase_order_context(
    order_no: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_procurement import ensure_order_resources
    ensure_order_resources(db, current_user, order, view_only=True)
    return purchase_order_context(db, order)


@router.post("/orders/{order_no}/purchase-order-issues.xlsx")
def post_purchase_order_issue_workbook(
    order_no: str,
    payload: CartonPurchaseOrderIssueCreate,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(
        db, current_user, "carton_procurement:order_write", payload.factory_id
    )
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_procurement import ensure_order_resources
    ensure_order_resources(db, current_user, order)
    issue = create_purchase_order_issue(db, order, payload.expected_revision, current_user, reuse_initial=True)
    content = build_purchase_order_issue_workbook(issue)
    file_name = f"{issue.document_no}_{issue.document_type}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}",
            "X-Purchase-Order-Issue-Id": issue.id,
            "X-Purchase-Order-Document-No": issue.document_no,
        },
    )


@router.get("/orders/{order_no}/purchase-order-issues/{issue_id}.xlsx")
def get_purchase_order_issue_workbook(
    order_no: str,
    issue_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_procurement import ensure_order_resources
    ensure_order_resources(db, current_user, order, view_only=True)
    issue = get_purchase_order_issue(db, factory_id, order, issue_id)
    content = build_purchase_order_issue_workbook(issue)
    file_name = f"{issue.document_no}_{issue.document_type}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}"},
    )


@router.post("/orders/purchase-orders.xlsx")
def post_combined_purchase_order_workbook(
    payload: CartonOrderSelectionRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    generated_at = business_now()
    orders = _export_order_snapshot(db, factory_id, payload.order_nos)
    db.rollback()
    content = file_jobs.run_file_job("combined_export", orders, generated_at)
    file_name = f"纸箱累计对账表_{generated_at.strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}"},
    )


def _export_order_snapshot(db, factory, numbers):
    from collections import defaultdict
    from sqlalchemy import select
    from app.models.carton_procurement import CartonOrder, CartonOrderLine
    orders = {order.order_no: order for order in db.scalars(select(CartonOrder).where(
        CartonOrder.factory_id == factory, CartonOrder.deleted_at.is_(None), CartonOrder.order_no.in_(numbers)))}
    if any(number not in orders for number in numbers):
        raise HTTPException(404, "部分订单不存在或不属于当前厂区，请刷新后重试")
    lines = defaultdict(list)
    def snapshot(record):
        return SimpleNamespace(**{column.name: getattr(record, column.name) for column in record.__table__.columns})
    for line in db.scalars(select(CartonOrderLine).where(CartonOrderLine.order_id.in_([order.id for order in orders.values()])).order_by(CartonOrderLine.line_no)):
        lines[line.order_id].append(snapshot(line))
    return [(snapshot(orders[number]), lines[orders[number].id]) for number in numbers]


@router.post("/file-jobs/exports", status_code=202)
def start_export_job(payload: CartonOrderSelectionRequest, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory = _ensure_permission(db, current_user, "carton_procurement:read", payload.factory_id)
    snapshot = _export_order_snapshot(db, factory, payload.order_nos)
    generated = business_now()
    db.rollback()
    return file_jobs.start_job(current_user.id, factory, "combined_export", (snapshot, generated),
        {"filename": f"纸箱累计对账表_{generated.strftime('%Y%m%d_%H%M%S')}.xlsx", "order_nos": payload.order_nos})


@router.get("/file-jobs/{job_id}/download")
def download_export_job(job_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    job = file_jobs.get_job(job_id, current_user.id, factory_id)
    if job.operation != "combined_export":
        raise HTTPException(422, "此任务不是导出任务")
    _export_order_snapshot(db, factory_id, job.metadata.get("order_nos", []))
    with file_jobs.result(job) as (content, _):
        job.status = "COMPLETED"
        return StreamingResponse(BytesIO(content), media_type=XLSX_MEDIA_TYPE,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(job.metadata['filename'])}"})


@router.get("/purchase-order-batches/{batch_id}.xlsx")
def get_purchase_order_batch_workbook(
    batch_id: str,
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    batch, issues = load_purchase_batch(db, factory_id, batch_id)
    content = build_purchase_order_issue_batch_workbook(
        issues, generated_at=datetime.fromisoformat(batch["generated_at"]),
        batch_document_no=batch["document_no"],
    )
    return StreamingResponse(BytesIO(content), media_type=XLSX_MEDIA_TYPE, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(batch['document_no'] + '_合并采购单.xlsx')}",
        "X-Purchase-Order-Document-No": batch["document_no"],
    })


@router.post("/orders/purchase-order-issues.xlsx")
def post_purchase_order_issue_batch_workbook(
    payload: CartonOrderBulkSubmitRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    _ensure_permission(db, current_user, "carton_procurement:order_write", payload.factory_id)
    generated_at = business_now()
    issues = create_purchase_order_issues_batch(db, payload, current_user)
    content = build_purchase_order_issue_batch_workbook(issues, generated_at=generated_at)
    file_name = f"供应商采购单批次_{generated_at.strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(file_name)}",
            "X-Purchase-Order-Issue-Count": str(len(issues)),
        },
    )


@router.get("/orders/{order_no}/material-corrections")
def material_correction_context(order_no: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return material_corrections.context(db, current_user, factory_id, order_no)


@router.post("/orders/{order_no}/material-corrections", status_code=201)
def request_material_correction(order_no: str, payload: MaterialCorrectionCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return material_corrections.create(db, current_user, order_no, payload)


@router.post("/material-corrections/{identifier}/actions")
def withdraw_material_correction(identifier: str, payload: MaterialCorrectionAction, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return material_corrections.act(db, current_user, identifier, payload)


@router.get("/supplier-promise-changes")
def supplier_promise_change_list(factory_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                                 db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    from app.services.carton_procurement import _lock_receipt_factory
    factory_id = _ensure_permission(db, current_user, "carton_procurement:read", factory_id)
    _lock_receipt_factory(db, factory_id)
    return supplier_promise_notices(db, factory_id, limit, offset)


@router.post("/promise-notices/ack")
def acknowledge_promise_notice_route(payload: PromiseNoticeAck,
                                     db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    factory_id = _ensure_carton_reader_action(db, current_user, payload.factory_id)
    payload.factory_id = factory_id
    return acknowledge_promise_notice(db, current_user, payload)


@router.get('/orders/{order_no}/independent-splits')
def independent_split_context(order_no: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return divisions.context(db, current_user, factory_id, order_no)


@router.post('/orders/{order_no}/independent-splits', status_code=201)
def divide_order(order_no: str, payload: OrderDivisionCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    return divisions.create(db, order_no, payload, current_user)


@router.get('/orders/{order_no}/print-splits')
def get_print_splits(order_no: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, 'carton_procurement:read', factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    from app.services.carton_customer_assignment import ensure_customer_operation
    ensure_customer_operation(db, current_user, factory_id, order.customer_code)
    from app.services.carton_asset_access import visible
    from app.models.carton_mark import CartonMarkAsset
    from sqlalchemy import select
    files = [dict(id=file.id, revision=file.revision, file_name=file.file_name, sha256=file.sha256)
        for file in db.scalars(select(CartonMarkAsset).where(CartonMarkAsset.factory_id == factory_id,
            CartonMarkAsset.is_archived.is_(False), CartonMarkAsset.asset_purpose == 'MATERIAL'))
        if visible(db, current_user, file, view_factory=factory_id)]
    files.extend(print_splits.material_candidates(db, current_user, factory_id, order.customer_code))
    current_print = print_splits.order_info(db, order)
    return dict(revision=order.revision, files=files, inherited_original_files=print_splits.source_files(db, current_user, order), fixed_original_files=current_print["files"] if current_print and current_print["status"] == "ACTIVE" else [], plans=[p for p in print_splits.records(db, factory_id)
        if p.get('workflow') != 'ORDER' and (p['order_id'] == order.id or any(m['order_id'] == order.id for m in p['members']))])


@router.post('/orders/{order_no}/print-splits', status_code=201)
def post_print_split(order_no: str, payload: PrintSplitCreate, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, current_user, 'carton_procurement:order_write', payload.factory_id)
    raise HTTPException(409, '拆单已简化为独立订单，请刷新后从订单的拆单入口确认，不再创建印刷拆单提案')


@router.post('/print-splits/{identifier}/{action}')
def act_print_split(identifier: str, action: Literal['send', 'withdraw'], payload: PrintSplitAction,
        db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    if action == 'send':
        _ensure_permission(db, current_user, 'carton_procurement:order_write', payload.factory_id)
        raise HTTPException(409, '旧拆单草稿不能继续发送，请撤销后使用独立订单拆分')
    return print_splits.act(db, identifier, action, payload, current_user)


@router.get('/print-splits/{identifier}/files/{asset_id}')
def print_split_file(identifier: str, asset_id: str, factory_id: str, db: Session = Depends(get_db), current_user: AuthContext = Depends(get_current_user)):
    asset, frozen = print_splits.download(db, current_user, factory_id, identifier, asset_id)
    return StreamingResponse(BytesIO(asset.content), media_type=frozen['content_type'],
        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + url_quote(frozen['file_name'])})
