"""Canonical application permission-code catalog.

This module intentionally has no database or authorization-service imports so
the fixed system-position catalog can depend on it without creating a cycle.
"""

INDONESIA_SHIPPING_DOMAINS = (
    "products", "materials", "customers", "schedules", "purchase", "quotes",
    "molding", "outbound", "shipments",
)
INDONESIA_SHIPPING_BUSINESS_PERMISSION_CODES = (
    "indonesia_shipping:read",
    *(f"indonesia_shipping:{domain}_{action}"
      for domain in INDONESIA_SHIPPING_DOMAINS for action in ("read", "write")),
)
# Legacy administration is retired in Nexus; preserve the catalog group for callers.
INDONESIA_SHIPPING_ADMIN_PERMISSION_CODES: tuple[str, ...] = ()
# Historical grants remain auditable, but this capability can no longer be assigned or used.
INDONESIA_SHIPPING_RETIRED_PERMISSION_CODES = frozenset({
    "indonesia_shipping:users_manage", "indonesia_shipping:database_manage",
})

INDONESIA_MATERIAL_PERMISSION_CODES = tuple('indonesia_material:' + action for action in (
    'read', 'write', 'receipt_confirm', 'export',
))
RETIRED_PERMISSION_CODES = INDONESIA_SHIPPING_RETIRED_PERMISSION_CODES.union(INDONESIA_MATERIAL_PERMISSION_CODES)


# Migrated stores retain grants and role history for the retired workspace.
RETIRED_PLANNING_PREFIX = "injection_planning:"


def is_retired_permission(code: str) -> bool:
    return code in RETIRED_PERMISSION_CODES or code.startswith(RETIRED_PLANNING_PREFIX)


# 船务管理：读取、导入邮件/附件、确认建任务、人工录入与状态推进。
SHIPPING_MANAGEMENT_PERMISSION_CODES = tuple('shipping:' + action for action in (
    'read', 'import', 'confirm', 'write',
))

UV_OPS_PERMISSION_CODES = tuple("uv_ops:" + action for action in (
    "read", "master_write", "plan_write", "production_write", "quality_write",
    "shift_write", "handover_write", "inventory_write", "cost_read", "cost_write",
    "payroll_read", "payroll_write", "agent_manage", "dispatch", "close_period",
    "import", "export", "audit_read",
))

CUTTING_OPS_PERMISSION_CODES = tuple("cutting_ops:" + action for action in (
    "payment_read", "payment_prepare", "payment_confirm", "payment_reverse",
    "settlement_read", "settlement_price", "settlement_prepare", "settlement_confirm", "settlement_reopen",
    "period_prepare", "period_lock", "period_reopen",
    "read", "master_write", "bom_write", "bom_publish", "order_receive", "requisition_submit", "eta_write", "requisition_reconcile", "plan_write", "plan_publish", "report_write", "report_review", "handover_write", "return_write", "acceptance_write", "material_request", "material_receive", "usage_write", "usage_review", "cost_read", "cost_write", "allocation_confirm",
))

SPRAY_OPS_PERMISSION_CODES = tuple("spray_ops:" + action for action in (
    "read", "plan", "report", "quality", "stock_write", "procure", "master_write",
    "cost_read", "cost_write", "payroll_read", "payroll_write", "settle", "import", "export",
))


MOLDING_SAMPLE_PERMISSION_CODES = (
    "molding_sample:read",
    "molding_sample:cross_factory_read",
    "molding_sample:cross_factory_cost_read",
    "molding_sample:export",
    "molding_sample:create",
    "molding_sample:edit_draft",
    "molding_sample:delete_draft",
    "molding_sample:supervisor_review",
    "molding_sample:manager_review",
    "molding_sample:dispatch",
    "molding_sample:raw_material_write",
    "molding_sample:warehouse_requisition",
    "molding_sample:inventory_issue",
    "molding_sample:production_read",
    "molding_sample:production_start",
    "molding_sample:production_fillback",
    "molding_sample:production_complete",
    "molding_sample:price_update",
    "molding_sample:audit_read",
    "molding_sample:notification_read",
)

CARTON_ASSET_PERMISSION_CODES = tuple('carton_asset:' + action for action in ('read','manage','confirm'))

CARTON_MARK_PERMISSION_CODES = (
    "carton_mark:read",
    "carton_mark:template_upload",
    "carton_mark:template_release",
    "carton_mark:customer_manage",
    "carton_mark:photo_upload",
    "carton_mark:review",
)

CUSTOMER_PRICE_PERMISSION_CODES = (
    "customer_price:settings_read",
    "customer_price:settings_manage",
    "customer_price:read",
    "customer_price:import_internal_quote",
    "customer_price:export_customer_quote",
    "customer_price:compare",
)

CUSTOMER_ORDER_PERMISSION_CODES = (
    "customer_order:read",
    "customer_order:export",
    "customer_order:duplicate_confirm",
    "customer_order:audit_read",
    "customer_order:write",
    "customer_order:dispatch",
    "customer_order:shipment_confirm",
    "customer_order:inbox_read",
    "customer_order:inbox_receive",
)

# Request-only access is an explicit grant, separate from built-in carton jobs.
CARTON_SPECIAL_REQUEST_PERMISSION_CODES = ("carton_procurement:special_request_submit",)

CARTON_SCHEDULE_WITHDRAW = "carton_procurement:schedule_withdraw"

CARTON_PROCUREMENT_PERMISSION_CODES = (
    "carton_procurement:read",
    "carton_procurement:order_write",
    "carton_procurement:order_adjust",
    "carton_procurement:receipt_write",
    "carton_procurement:inventory_write",
    "carton_procurement:closing_manage",
    "carton_procurement:import",
    "carton_procurement:exception_manage",
    "carton_procurement:customer_manage",
    "carton_procurement:master_manage",
)

CARTON_SUPPLIER_PERMISSION_CODES = (
    "carton_supplier:read",
    "carton_supplier:edit",
    "carton_supplier:approve",
)

# External material access additionally requires the corresponding supplier
# capability. Never include internal material confirmation in this exception.
CARTON_SUPPLIER_MATERIAL_PERMISSIONS = {
    "carton_asset:read": "carton_supplier:read",
    "carton_asset:manage": "carton_supplier:edit",
}

FABRIC_WAREHOUSE_PERMISSION_CODES = (
    "fabric_warehouse:read",
    "fabric_warehouse:import",
    "fabric_warehouse:receive",
)

# Fabric controls are distinct from the shared warehouse role scopes.
FABRIC_READ_CODES = ("fabric_warehouse:read", "fabric_operations:read")
FABRIC_ROLL_APPROVE = "fabric_operations:approve_issue"
FABRIC_STOCK_MANAGE = "fabric_operations:master"
FABRIC_MONTH_CONTROL = "fabric_operations:close_month"
FABRIC_CONTROL_CODES = (FABRIC_ROLL_APPROVE, "fabric_operations:correct", FABRIC_STOCK_MANAGE, FABRIC_MONTH_CONTROL)
WAREHOUSE_OPERATIONS_PERMISSION_CODES = tuple(
    f"{family}:{action}"
    for family in ("fabric_operations", "semi_operations")
    for action in ("read", "operate", "quality", "correct")
) + ("semi_operations:master", FABRIC_ROLL_APPROVE, FABRIC_STOCK_MANAGE, FABRIC_MONTH_CONTROL)

THREE_D_PRINTING_PERMISSION_CODES = (
    "three_d_printing:read",
    "three_d_printing:operate",
    "three_d_printing:image_upload",
    "three_d_printing:export",
    "three_d_printing:printer_control",
    "three_d_printing:audit_read",
)

QC_INSPECTION_PERMISSION_CODES = (
    "qc_inspection:read",
    "qc_inspection:schedule_write",
    "qc_inspection:order_write",
    "qc_inspection:result_write",
    "qc_inspection:review",
    "qc_inspection:problem_write",
    "qc_inspection:report_export",
    "qc_inspection:report_rename_preview",
    "qc_inspection:report_rename_execute",
    "qc_inspection:customer_manage",
    "qc_inspection:record_delete",
    "qc_inspection:audit_read",
    "qc_inspection:factory_summary",
    "qc_inspection:group_summary",
)

INTERNAL_QUOTE_SECTION_CODES = (
    "engineering",
    "molding",
    "assembly",
    "painting",
    "electronic",
    "slush",
    "sewing",
    "hair",
    "sales",
)

INTERNAL_QUOTE_SELF_REVIEW_PERMISSION_CODE = "internal_quote:self_review"

INTERNAL_QUOTE_PERMISSION_CODES = (
    "internal_quote:read",
    "internal_quote:create",
    "internal_quote:clone",
    "internal_quote:header_edit",
    "internal_quote:summary_read",
    "internal_quote:timeline_read",
    "internal_quote:archive",
    "internal_quote:baseline_read",
    "internal_quote:baseline_manage",
    "internal_quote:customer_manage",
    "internal_quote:reference_manage",
    "internal_quote:export",
    "internal_quote:final_submit",
    "internal_quote:final_approve",
    INTERNAL_QUOTE_SELF_REVIEW_PERMISSION_CODE,
    *(
        permission_code
        for section_code in INTERNAL_QUOTE_SECTION_CODES
        for permission_code in (
            f"internal_quote:{section_code}_edit",
            f"internal_quote:{section_code}_review",
        )
    ),
)

SYSTEM_MANAGEMENT_PERMISSION_CODES = (
    "system:feedback_manage",
    "system:user_manage",
    "system:role_manage",
    "system:access_manage",
    "system:access_request",
    "system:access_approve",
    "system:audit_read",
    "system:permission_catalog_read",
)

# A delegated business scope never substitutes for the protected administrator.
IAM_ADMIN_PERMISSIONS = frozenset(SYSTEM_MANAGEMENT_PERMISSION_CODES) - {"system:feedback_manage"}

MATERIAL_PURCHASE_PERMISSION_CODES = tuple('material_purchase:' + action for action in ('read', 'write', 'approve', 'release'))

MATERIAL_PLAN_PERMISSION_CODES = ('material_plan:read', 'material_plan:draft_write', 'material_plan:submit',
    'material_plan:self_review', 'material_plan:dates_read', 'material_plan:dates_write')

ENGINEERING_BOM_PERMISSION_CODES = tuple('engineering_bom:' + action for action in (
    'read', 'material_write', 'material_approve', 'bom_write', 'bom_approve', 'import',
))

BUSINESS_PERMISSION_CODES = (
    *INDONESIA_SHIPPING_BUSINESS_PERMISSION_CODES,
    *ENGINEERING_BOM_PERMISSION_CODES,
    *MATERIAL_PLAN_PERMISSION_CODES,
    *MATERIAL_PURCHASE_PERMISSION_CODES,
    *INDONESIA_MATERIAL_PERMISSION_CODES,
    *SHIPPING_MANAGEMENT_PERMISSION_CODES,
    *WAREHOUSE_OPERATIONS_PERMISSION_CODES,
    *CUTTING_OPS_PERMISSION_CODES,
    *FABRIC_WAREHOUSE_PERMISSION_CODES,
    *UV_OPS_PERMISSION_CODES,
    *SPRAY_OPS_PERMISSION_CODES,
    *MOLDING_SAMPLE_PERMISSION_CODES,
    *CARTON_MARK_PERMISSION_CODES,
    *CARTON_ASSET_PERMISSION_CODES,
    *CARTON_SPECIAL_REQUEST_PERMISSION_CODES,
    *CARTON_PROCUREMENT_PERMISSION_CODES,
    CARTON_SCHEDULE_WITHDRAW,
    *CARTON_SUPPLIER_PERMISSION_CODES,
    *CUSTOMER_PRICE_PERMISSION_CODES,
    *CUSTOMER_ORDER_PERMISSION_CODES,
    *THREE_D_PRINTING_PERMISSION_CODES,
    *QC_INSPECTION_PERMISSION_CODES,
    *INTERNAL_QUOTE_PERMISSION_CODES,
)

# Private employee submission and developer review are separate from business
# entitlements. Submission defaults to confirmed home-factory employees; its
# catalog entry supports independent disabling and explicit IAM denies.
MODULE_FEEDBACK_PERMISSION_CODES = ("module_feedback:submit", "module_feedback:manage")

# Explicit per-factory/department grants; never expand built-in business roles.
MAINLAND_INVOICE_PERMISSION_CODES = ("mainland_invoice:generate",)
# Viewing an enabled board never authorizes changes, imports or exports.
INJECTION_CENTER_READ = "injection_center:read"
INJECTION_CENTER_MANAGE = "injection_center:manage"

APPLICATION_PERMISSION_CODES = tuple(
    dict.fromkeys((*BUSINESS_PERMISSION_CODES, *SYSTEM_MANAGEMENT_PERMISSION_CODES, *MODULE_FEEDBACK_PERMISSION_CODES, *MAINLAND_INVOICE_PERMISSION_CODES, INJECTION_CENTER_MANAGE, INJECTION_CENTER_READ, *INDONESIA_SHIPPING_ADMIN_PERMISSION_CODES))
)
