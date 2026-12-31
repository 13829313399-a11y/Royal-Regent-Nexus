from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.time import parse_business_timestamp
from app.db import get_db
from app.schemas.molding_sample import (
    InventoryBatchCreateRequest,
    InventoryBatchOut,
    InventoryMovementOut,
    MaterialPricesResponse,
    MaterialPricesUpdateRequest,
    MoldingSampleBoardPageResponse,
    MoldingSampleBoardStatus,
    MoldingSampleBoardSummaryResponse,
    MoldingSampleCreateRequest,
    MoldingSampleDetailResponse,
    MoldingSampleEditRequest,
    MoldingSampleFactoryCapabilityOut,
    MoldingSampleItemOut,
    MoldingSampleItemsPatchRequest,
    MoldingSampleNotificationOut,
    MoldingSampleNotificationUpdateRequest,
    MoldingSampleOrderOut,
    MoldingSampleProblemCreateRequest,
    MoldingSampleProblemOut,
    MoldingSampleProblemStatusRequest,
    MoldingSampleProductionAssignmentRequest,
    MoldingSampleStatusRequest,
    MoldingSampleTrialReportOut,
    MoldingSampleTrialReportUpsertRequest,
    RequisitionCreateRequest,
    RequisitionOut,
    RequisitionStatusRequest,
    SensitiveAuditLogOut,
    TotalCostSummary,
)
from app.services.auth import AuthContext, get_current_user
from app.services.business_authz import (
    MANAGEMENT_DEPARTMENTS,
    can_view_molding_cost,
    molding_read_access,
    without_shipping_grants,
)
from app.services.molding_sample import (
    build_total_cost_summary,
    can_view_quote_target,
    create_inventory_batch,
    create_order,
    create_problem,
    create_requisition,
    delete_order,
    delete_requisition,
    ensure_any_local_molding_read,
    ensure_export_permission,
    ensure_molding_create_access,
    ensure_molding_cost_read,
    ensure_permission_in_any_factory,
    factory_label,
    get_exchange_rate,
    get_board_summary,
    get_prices,
    list_inventory_batches,
    list_inventory_movements,
    list_molding_factory_capabilities,
    list_board_page,
    list_notifications,
    list_orders,
    list_production_tasks,
    list_problems,
    list_requisitions,
    list_sensitive_audit_logs,
    load_order,
    material_unit_prices,
    monthly_export_warehouse_records,
    order_authorization_factory_id,
    has_notification_scope_permission,
    notification_module_permission,
    replace_material_prices,
    transition_status,
    update_notification,
    update_order,
    update_order_items,
    update_production_assignment,
    update_problem_status,
    update_requisition_status,
    upsert_trial_report,
)
from app.services.molding_sample_excel import (
    XLSX_MIME,
    build_engineering_import_template,
    export_order_to_excel,
    export_orders_to_excel,
    parse_order_excel,
)
from app.services.molding_sample_monthly_excel import build_production_month_workbook

router = APIRouter()


def get_molding_commercial_user(current_user: AuthContext = Depends(get_current_user)) -> AuthContext:
    # Excel uses the original ORM documents. Check the entire request, from
    # loading orders to executing the export, with independent entitlements.
    return without_shipping_grants(current_user)


def serialize_order_timing(order) -> MoldingSampleOrderOut:
    order_out = MoldingSampleOrderOut.model_validate(order)
    parsed_audits = [
        (parsed, audit)
        for audit in order.audit_logs
        # Edits to an already completed order are not workflow date evidence.
        if (audit.from_status, audit.to_status) != ("已完成", "已完成")
        if (parsed := parse_business_timestamp(audit.created_at)) is not None
    ]
    updates: dict[str, str] = {}

    if parsed_audits:
        _, first_audit = min(parsed_audits, key=lambda entry: entry[0])
        updates["created_at"] = first_audit.created_at

    if order.status == "已完成":
        completion_audits = [
            entry for entry in parsed_audits if entry[1].to_status == "已完成"
        ]
        if completion_audits:
            completed_at, _ = max(completion_audits, key=lambda entry: entry[0])
            updates["completed_date"] = completed_at.date().isoformat()

    return order_out.model_copy(update=updates) if updates else order_out


def serialize_order(order, current_user: AuthContext, *, include_history: bool = True) -> MoldingSampleDetailResponse:
    authorization_factory_id = order_authorization_factory_id(current_user, order)
    read_source = molding_read_access(current_user, authorization_factory_id) or "local"
    can_view_cost = can_view_molding_cost(
        current_user, authorization_factory_id, read_source, origin_factory_id=order.factory_id,
    )
    items = [MoldingSampleItemOut.model_validate(item) for item in order.items]
    if any(item.quote_target_daily_qty is not None for item in items) and not can_view_quote_target(current_user, order):
        for item in items:
            item.quote_target_daily_qty = None
    if not can_view_cost:
        items = [
            item.model_copy(
                update={
                    "actual_amount_hkd": None,
                    "actual_material_cost_components": [],
                    "injection_cost": None,
                    "injection_cost_hkd": None,
                    "exchange_rate_at_save": None,
                }
            )
            for item in items
        ]
    fields = dict(order=serialize_order_timing(order), items=items, read_source=read_source, can_view_cost=can_view_cost)
    if not include_history:
        return MoldingSampleDetailResponse(**fields)
    notifications = [
        notification
        for notification in order.notifications
        if has_notification_scope_permission(
            current_user,
            notification_module_permission(notification.target_module),
            notification,
        )
        and (
            notification.target_module == "production_molding_sample_task"
            or has_notification_scope_permission(
                current_user,
                "molding_sample:notification_read",
                notification,
            )
        )
    ]
    return MoldingSampleDetailResponse(
        **fields,
        audit_logs=list(order.audit_logs),
        dispatch_logs=list(order.dispatch_logs),
        notifications=notifications,
        problems=list(order.problems),
        trial_reports=list(order.trial_reports),
    )


def resolve_import_factory_id(current_user: AuthContext, factory_id: str | None) -> str | None:
    if factory_id:
        return factory_id

    factory_scopes = [scope for scope in current_user.factory_scopes if scope != "*"]
    if len(factory_scopes) == 1:
        return factory_scopes[0]

    return None


@router.get("/api/injection", response_model=list[MoldingSampleDetailResponse])
def get_injection_orders(
    factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return [serialize_order(order, current_user) for order in list_orders(db, current_user, factory_id=factory_id)]


@router.get("/api/injection/export-excel")
def export_injection_orders_excel(
    order_ids: list[str] = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_molding_commercial_user),
):
    normalized_order_ids = list(dict.fromkeys(order_id for order_id in order_ids if order_id.strip()))

    if not normalized_order_ids:
        raise HTTPException(status_code=400, detail="请选择需要导出的啤办单")

    orders = [load_order(db, order_id, current_user) for order_id in normalized_order_ids]
    for order in orders:
        ensure_export_permission(db, current_user, order.factory_id)
    content = export_orders_to_excel(orders, get_prices(db))
    filename = f"molding-sample-{len(orders)}-orders.xlsx"
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/injection/import-excel-template")
def download_engineering_import_template(
    factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    resolved_factory_id = resolve_import_factory_id(current_user, factory_id)
    ensure_molding_create_access(db, current_user, resolved_factory_id)
    return Response(
        content=build_engineering_import_template(resolved_factory_id),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="engineering-molding-sample-import-template.xlsx"'},
    )


@router.get("/api/injection/board/page", response_model=MoldingSampleBoardPageResponse)
def get_injection_board_page(
    factory_id: str = Query(..., min_length=1),
    board_status: MoldingSampleBoardStatus = Query(..., alias="status"),
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    orders, total, normalized_page, page_count = list_board_page(
        db,
        current_user,
        factory_id=factory_id,
        board_status=board_status,
        keyword=q,
        page=page,
        page_size=page_size,
    )
    return MoldingSampleBoardPageResponse(
        rows=[serialize_order(order, current_user) for order in orders],
        total=total,
        page=normalized_page,
        page_size=page_size,
        page_count=page_count,
    )


@router.get("/api/injection/board/summary", response_model=MoldingSampleBoardSummaryResponse)
def get_injection_board_summary(
    factory_id: str = Query(..., min_length=1),
    q: str = "",
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return MoldingSampleBoardSummaryResponse.model_validate(
        get_board_summary(
            db,
            current_user,
            factory_id=factory_id,
            keyword=q,
        )
    )


@router.get(
    "/api/injection/factory-capabilities",
    response_model=list[MoldingSampleFactoryCapabilityOut],
)
def get_injection_factory_capabilities(
    _current_user: AuthContext = Depends(get_current_user),
):
    return list_molding_factory_capabilities()


@router.get("/api/injection/production-tasks", response_model=list[MoldingSampleDetailResponse])
def get_injection_production_tasks(
    production_factory_id: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return [
        serialize_order(order, current_user)
        for order in list_production_tasks(
            db,
            current_user,
            production_factory_id=production_factory_id,
        )
    ]


@router.get("/api/injection/production-tasks/monthly-export")
def export_production_task_month(
    production_factory_id: str = Query(..., min_length=1),
    month: str = Query(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_molding_commercial_user),
):
    ensure_export_permission(db, current_user, production_factory_id)
    orders = list_production_tasks(db, current_user, production_factory_id, order_month=month)
    if not orders:
        return Response(status_code=204)

    # A dispatched task remains a document of its origin factory. Preserve the
    # same document export boundary as the engineering single/batch endpoints.
    for origin_id in sorted({order.factory_id for order in orders} - {production_factory_id}):
        try:
            ensure_export_permission(db, current_user, origin_id)
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            raise HTTPException(403, f"该月包含来自{factory_label(origin_id)}的啤办单，需要该来源厂的导出权限") from exc

    factory = factory_label(production_factory_id)
    records = [serialize_order(order, current_user, include_history=False) for order in orders]
    prices = material_unit_prices(get_prices(db)) if any(record.can_view_cost for record in records) else {}
    requisitions, movements = monthly_export_warehouse_records(
        db, current_user, production_factory_id, [order.id for order in orders],
    )
    filename = quote(f"{factory}-{month}-啤办单对账明细.xlsx")
    return Response(
        content=build_production_month_workbook(
            records, factory, month, prices=prices, requisitions=requisitions, movements=movements,
        ),
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": (
                f'attachment; filename="molding-sample-{production_factory_id}-{month}.xlsx"; '
                f"filename*=UTF-8''{filename}"
            ),
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/injection/{order_id}", response_model=MoldingSampleDetailResponse)
def get_injection_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(load_order(db, order_id, current_user), current_user)


@router.post("/api/injection", response_model=MoldingSampleDetailResponse, status_code=status.HTTP_201_CREATED)
def post_injection_order(
    payload: MoldingSampleCreateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(create_order(db, payload, current_user), current_user)


@router.get("/api/injection/{order_id}/export-excel")
def export_injection_order_excel(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_molding_commercial_user),
):
    order = load_order(db, order_id, current_user)
    ensure_export_permission(db, current_user, order.factory_id)
    content = export_order_to_excel(order, get_prices(db))
    filename = f"{order.id}-molding-sample.xlsx"
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/injection/import-excel", response_model=MoldingSampleDetailResponse, status_code=status.HTTP_201_CREATED)
def import_injection_order_excel(
    body: bytes = Body(..., media_type=XLSX_MIME),
    order_id: str | None = None,
    factory_id: str | None = None,
    production_factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    try:
        payload = parse_order_excel(
            body,
            order_id_override=order_id,
            factory_id_override=resolve_import_factory_id(current_user, factory_id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if production_factory_id is not None:
        payload.order.production_factory_id = production_factory_id.strip() or None

    return serialize_order(create_order(db, payload, current_user), current_user)


@router.post("/api/injection/import-excel-preview", response_model=MoldingSampleCreateRequest)
def preview_injection_order_excel(
    body: bytes = Body(..., media_type=XLSX_MIME),
    order_id: str | None = None,
    factory_id: str | None = None,
    production_factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    try:
        payload = parse_order_excel(
            body,
            order_id_override=order_id,
            factory_id_override=resolve_import_factory_id(current_user, factory_id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if production_factory_id is not None:
        payload.order.production_factory_id = production_factory_id.strip() or None
    ensure_molding_create_access(db, current_user, payload.order.factory_id)
    return payload


@router.put("/api/injection/{order_id}", response_model=MoldingSampleDetailResponse)
def put_injection_order(
    order_id: str,
    payload: MoldingSampleEditRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(update_order(db, order_id, payload, current_user), current_user)


@router.delete("/api/injection/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_injection_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_order(db, order_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/api/injection/{order_id}/status", response_model=MoldingSampleDetailResponse)
def patch_injection_status(
    order_id: str,
    payload: MoldingSampleStatusRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(transition_status(db, order_id, payload, current_user), current_user)


@router.patch(
    "/api/injection/{order_id}/production-assignment",
    response_model=MoldingSampleDetailResponse,
)
def patch_injection_production_assignment(
    order_id: str,
    payload: MoldingSampleProductionAssignmentRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(
        update_production_assignment(db, order_id, payload, current_user),
        current_user,
    )


@router.patch("/api/injection/{order_id}/items", response_model=MoldingSampleDetailResponse)
def patch_injection_items(
    order_id: str,
    payload: MoldingSampleItemsPatchRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return serialize_order(update_order_items(db, order_id, payload.items, current_user), current_user)


@router.put(
    "/api/injection/{order_id}/trial-reports/{item_id}",
    response_model=MoldingSampleTrialReportOut,
)
def put_injection_trial_report(
    order_id: str,
    item_id: str,
    payload: MoldingSampleTrialReportUpsertRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return upsert_trial_report(db, order_id, item_id, payload, current_user)


@router.get("/api/molding-sample-notifications", response_model=list[MoldingSampleNotificationOut])
def get_molding_sample_notifications(
    target_module: str | None = None,
    target_role: str | None = None,
    factory_id: str | None = None,
    order_id: str | None = None,
    status: str | None = None,
    changed_after: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    normalized_changed_after = None
    if changed_after:
        parsed_changed_after = parse_business_timestamp(changed_after)
        if parsed_changed_after is None:
            raise HTTPException(status_code=422, detail="通知增量游标格式无效")
        normalized_changed_after = parsed_changed_after.strftime("%Y-%m-%d %H:%M:%S")

    return list_notifications(
        db,
        current_user=current_user,
        target_module=target_module,
        target_role=target_role,
        factory_id=factory_id,
        order_id=order_id,
        status=status,
        changed_after=normalized_changed_after,
    )


@router.patch("/api/molding-sample-notifications/{notification_id}", response_model=MoldingSampleNotificationOut)
def patch_molding_sample_notification(
    notification_id: str,
    payload: MoldingSampleNotificationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_notification(db, notification_id, payload, current_user)


@router.get("/api/problems", response_model=list[MoldingSampleProblemOut])
def get_molding_sample_problems(
    order_id: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_problems(db, current_user=current_user, order_id=order_id, status=status)


@router.post("/api/problems", response_model=MoldingSampleProblemOut, status_code=status.HTTP_201_CREATED)
def post_molding_sample_problem(
    payload: MoldingSampleProblemCreateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_problem(db, payload, current_user)


@router.patch("/api/problems/{problem_id}", response_model=MoldingSampleProblemOut)
def patch_molding_sample_problem(
    problem_id: str,
    payload: MoldingSampleProblemStatusRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_problem_status(db, problem_id, payload, current_user)


@router.get("/api/material-prices", response_model=MaterialPricesResponse)
def get_material_prices(
    factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    if factory_id:
        ensure_molding_cost_read(db, current_user, factory_id)
    else:
        ensure_any_local_molding_read(db, without_shipping_grants(current_user))
    return {
        "prices": get_prices(db),
        "rmb_to_hkd_rate": get_exchange_rate(db),
    }


@router.post("/api/manager-update-prices", response_model=MaterialPricesResponse)
def post_material_prices(
    payload: MaterialPricesUpdateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return replace_material_prices(
        db,
        prices=payload.prices,
        rmb_to_hkd_rate=payload.rmb_to_hkd_rate,
        current_user=current_user,
    )


@router.get("/api/sensitive-audit-logs", response_model=list[SensitiveAuditLogOut])
def get_sensitive_audit_logs(
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    ensure_permission_in_any_factory(
        db,
        current_user,
        "molding_sample:audit_read",
        MANAGEMENT_DEPARTMENTS,
    )
    return list_sensitive_audit_logs(db)


@router.get("/api/requisitions", response_model=list[RequisitionOut])
def get_requisitions(
    order_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_requisitions(db, current_user, order_id=order_id)


@router.get("/api/inventory-batches", response_model=list[InventoryBatchOut])
def get_inventory_batches(
    factory_id: str | None = None,
    material: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_inventory_batches(
        db,
        current_user,
        factory_id=factory_id,
        material=material,
    )


@router.get("/api/inventory-movements", response_model=list[InventoryMovementOut])
def get_inventory_movements(
    factory_id: str | None = None,
    batch_id: str | None = None,
    material: str | None = None,
    requisition_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return list_inventory_movements(
        db,
        current_user,
        factory_id=factory_id,
        batch_id=batch_id,
        material=material,
        requisition_id=requisition_id,
    )


@router.post("/api/inventory-batches", response_model=InventoryBatchOut, status_code=status.HTTP_201_CREATED)
def post_inventory_batch(
    payload: InventoryBatchCreateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_inventory_batch(db, payload, current_user)


@router.post("/api/requisitions", response_model=RequisitionOut, status_code=status.HTTP_201_CREATED)
def post_requisition(
    payload: RequisitionCreateRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_requisition(db, payload, current_user)


@router.patch("/api/requisitions/{requisition_id}/status", response_model=RequisitionOut)
def patch_requisition_status(
    requisition_id: str,
    payload: RequisitionStatusRequest,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_requisition_status(db, requisition_id, payload, current_user)


@router.delete("/api/requisitions/{requisition_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_requisition_route(
    requisition_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_requisition(db, requisition_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/injection-total-costs", response_model=list[TotalCostSummary])
def get_injection_total_costs(
    factory_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    if factory_id:
        ensure_molding_cost_read(db, current_user, factory_id)
    return [
        build_total_cost_summary(order)
        for order in list_orders(db, current_user, factory_id=factory_id)
        if order.status == "已完成"
        and can_view_molding_cost(
            current_user,
            order.factory_id,
            molding_read_access(current_user, order.factory_id),
        )
    ]
