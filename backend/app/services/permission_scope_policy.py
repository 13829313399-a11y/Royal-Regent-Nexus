from dataclasses import dataclass

from app.services.injection_center import PLANTS as INJECTION_CENTER_PLANTS
from app.services.permission_codes import INJECTION_CENTER_MANAGE, INJECTION_CENTER_READ
from app.services.shipping_scope import SHIPPING_FACTORIES
from app.services.system_positions import SHIPPING_ADMIN_ROLE_ID, SYSTEM_POSITION_DEFINITIONS


@dataclass(frozen=True)
class ScopePolicy:
    departments: tuple[str, ...] = ()
    requires_global_factory: bool = False
    guidance: str = ""
    required_factory_id: str = ""
    explicit_factories: tuple[str, ...] = ()


ENGINEERING_DEPARTMENTS = ("engineering",)
PRODUCTION_DEPARTMENTS = ("production", "molding")
WAREHOUSE_DEPARTMENTS = ("pmc-warehouse", "warehouse")
MANAGEMENT_DEPARTMENTS = ("management",)
INTERNAL_QUOTE_SECTION_DEPARTMENTS = {
    "sales": ("sales-business",),
    "engineering": ENGINEERING_DEPARTMENTS,
    "electronic": ("electronic",),
    "molding": PRODUCTION_DEPARTMENTS,
    "painting": ("production", "painting"),
    "slush": ("slush",),
    "sewing": ("sewing",),
    "hair": ("hair",),
    "assembly": ("assembly",),
}
INTERNAL_QUOTE_ALL_DEPARTMENTS = tuple(
    dict.fromkeys(
        department
        for departments in INTERNAL_QUOTE_SECTION_DEPARTMENTS.values()
        for department in departments
    )
)
SHARED_MOLDING_DEPARTMENTS = (
    *ENGINEERING_DEPARTMENTS,
    *PRODUCTION_DEPARTMENTS,
    *WAREHOUSE_DEPARTMENTS,
    *MANAGEMENT_DEPARTMENTS,
)
MOLDING_PERMISSION_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    "molding_sample:read": ScopePolicy(
        SHARED_MOLDING_DEPARTMENTS,
        guidance="在工程、生产/啤机、PMC/仓库或管理范围生效",
    ),
    "molding_sample:export": ScopePolicy(
        SHARED_MOLDING_DEPARTMENTS,
        guidance="在啤办相关部门范围生效；跨厂只读仍禁止导出",
    ),
    "molding_sample:create": ScopePolicy(
        ENGINEERING_DEPARTMENTS,
        guidance="仅在工程部或全部部门范围生效",
    ),
    "molding_sample:edit_draft": ScopePolicy(
        (*ENGINEERING_DEPARTMENTS, *MANAGEMENT_DEPARTMENTS),
        guidance="仅在工程部、总务或全部部门范围生效",
    ),
    "molding_sample:delete_draft": ScopePolicy(
        (*ENGINEERING_DEPARTMENTS, *MANAGEMENT_DEPARTMENTS),
        guidance="仅在工程部、总务或全部部门范围生效",
    ),
    "molding_sample:supervisor_review": ScopePolicy(
        ENGINEERING_DEPARTMENTS,
        guidance="仅工程主管在工程部范围使用",
    ),
    "molding_sample:manager_review": ScopePolicy(
        MANAGEMENT_DEPARTMENTS,
        guidance="仅总务或全部部门范围生效",
    ),
    "molding_sample:dispatch": ScopePolicy(
        (*ENGINEERING_DEPARTMENTS, *MANAGEMENT_DEPARTMENTS),
        guidance="仅工程部、总务或全部部门范围可分派啤办生产任务",
    ),
    "molding_sample:raw_material_write": ScopePolicy(
        (*ENGINEERING_DEPARTMENTS, *WAREHOUSE_DEPARTMENTS),
        guidance="仅工程部、PMC/仓库或全部部门范围生效",
    ),
    "molding_sample:warehouse_requisition": ScopePolicy(
        WAREHOUSE_DEPARTMENTS,
        guidance="仅 PMC/仓库范围生效",
    ),
    "molding_sample:inventory_issue": ScopePolicy(
        WAREHOUSE_DEPARTMENTS,
        guidance="仅 PMC/仓库范围生效",
    ),
    "molding_sample:production_read": ScopePolicy(
        PRODUCTION_DEPARTMENTS,
        guidance="自定义角色仅生产部范围生效；系统内置职位由固定模板获得全厂生产任务只读",
    ),
    "molding_sample:production_start": ScopePolicy(
        PRODUCTION_DEPARTMENTS,
        guidance="仅生产部（啤喷装）范围生效",
    ),
    "molding_sample:production_fillback": ScopePolicy(
        PRODUCTION_DEPARTMENTS,
        guidance="仅生产部（啤喷装）范围生效",
    ),
    "molding_sample:production_complete": ScopePolicy(
        PRODUCTION_DEPARTMENTS,
        guidance="仅生产部（啤喷装）范围生效",
    ),
    "molding_sample:price_update": ScopePolicy(
        MANAGEMENT_DEPARTMENTS,
        guidance="仅总务或全部部门范围生效",
    ),
    "molding_sample:audit_read": ScopePolicy(
        MANAGEMENT_DEPARTMENTS,
        guidance="读取集团敏感操作审计，仅总务或全部部门范围生效",
    ),
    "molding_sample:notification_read": ScopePolicy(
        SHARED_MOLDING_DEPARTMENTS,
        guidance="按通知目标部门在对应范围生效",
    ),
    "molding_sample:cross_factory_read": ScopePolicy(
        ("*",),
        requires_global_factory=True,
        guidance="必须配置在全部厂区 / 全部部门范围；外厂仅查看且默认隐藏成本",
    ),
    "molding_sample:cross_factory_cost_read": ScopePolicy(
        ("*",),
        requires_global_factory=True,
        guidance="必须配置在全部厂区 / 全部部门范围，并同时拥有跨厂查看权限",
    ),
}

INTERNAL_QUOTE_PERMISSION_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    "internal_quote:read": ScopePolicy(INTERNAL_QUOTE_ALL_DEPARTMENTS),
    "internal_quote:create": ScopePolicy(("sales-business", "engineering")),
    "internal_quote:clone": ScopePolicy(("sales-business", "engineering")),
    "internal_quote:header_edit": ScopePolicy(("sales-business",)),
    "internal_quote:summary_read": ScopePolicy(INTERNAL_QUOTE_ALL_DEPARTMENTS),
    "internal_quote:timeline_read": ScopePolicy(INTERNAL_QUOTE_ALL_DEPARTMENTS),
    "internal_quote:archive": ScopePolicy(("sales-business",)),
    "internal_quote:baseline_read": ScopePolicy(("sales-business",)),
    "internal_quote:baseline_manage": ScopePolicy(("sales-business",)),
    "internal_quote:customer_manage": ScopePolicy(
        ("sales-business", "engineering"),
        guidance="仅本厂业务主管、业务经理、工程主管或工程经理可维护内部报价客户资料",
    ),
    "internal_quote:reference_manage": ScopePolicy(("sales-business", "engineering")),
    "internal_quote:export": ScopePolicy(("sales-business",)),
    "internal_quote:final_submit": ScopePolicy(("sales-business",)),
    "internal_quote:final_approve": ScopePolicy(("sales-business",)),
    "internal_quote:self_review": ScopePolicy(
        ("sales-business",),
        guidance="仅允许获授权业务人员审核本人创建且由本人负责的内部报价",
    ),
    "customer_price:read": ScopePolicy(("sales-business",)),
    "customer_price:settings_read": ScopePolicy(("sales-business",)),
    "customer_price:settings_manage": ScopePolicy(("sales-business",)),
    "customer_price:import_internal_quote": ScopePolicy(("sales-business",)),
    "customer_price:export_customer_quote": ScopePolicy(("sales-business",)),
    "customer_price:compare": ScopePolicy(("sales-business",)),
    "customer_order:read": ScopePolicy(
        ("sales-business",),
        guidance="仅在业务部范围查看客户订单与排期数据",
    ),
    **{f"customer_order:{action}": ScopePolicy(("sales-business",)) for action in ("write", "dispatch", "shipment_confirm")},
    **{f"customer_order:{action}": ScopePolicy(("pmc-warehouse", "warehouse", "production", "molding")) for action in ("inbox_read", "inbox_receive")},
    "customer_order:export": ScopePolicy(
        ("sales-business",),
        guidance="仅在业务部范围确认订单并导出客户排期",
    ),
    **{
        f"internal_quote:{section_code}_{action}": ScopePolicy(departments)
        for section_code, departments in INTERNAL_QUOTE_SECTION_DEPARTMENTS.items()
        for action in ("edit", "review")
    },
}

QC_INSPECTION_PERMISSION_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    permission_code: ScopePolicy(
        ("qc",),
        guidance="仅在 QC 部和当前厂区范围生效",
    )
    for permission_code in (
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
        "qc_inspection:audit_read",
        "qc_inspection:factory_summary",
    )
}
QC_INSPECTION_PERMISSION_SCOPE_POLICIES["qc_inspection:group_summary"] = ScopePolicy(
    ("*",),
    requires_global_factory=True,
    guidance="集团汇总必须单独绑定到全部厂区 / 全部部门范围",
)

CARTON_MARK_PERMISSION_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    "carton_mark:read": ScopePolicy(
        (*WAREHOUSE_DEPARTMENTS, "carton", "qa", "qc"),
        guidance="纸箱部维护源文件；QA 旧入口和 QC 现场核验入口可按本厂查看",
    ),
    "carton_mark:template_upload": ScopePolicy(
        (*WAREHOUSE_DEPARTMENTS, "carton"),
        guidance="仅纸箱部或 PMC/仓管范围可上传 Excel、打印 PDF 并核对",
    ),
    "carton_mark:template_release": ScopePolicy(
        (*WAREHOUSE_DEPARTMENTS, "carton"),
        guidance="仅纸箱部主管、经理或系统管理员可在保留自动核对结果的前提下人工放行",
    ),
    "carton_mark:customer_manage": ScopePolicy(
        (*WAREHOUSE_DEPARTMENTS, "carton"),
        guidance="仅纸箱部主管、经理或更高权限可维护本厂箱唛客户主数据",
    ),
    "carton_mark:photo_upload": ScopePolicy(
        ("carton", "qa", "qc"),
        guidance="纸箱部主管以上、QA 旧入口和 QC 部可上传现场箱唛照片",
    ),
    "carton_mark:review": ScopePolicy(
        ("carton", "qa", "qc"),
        guidance="纸箱部主管以上、QA 旧入口和 QC 部可复核打印 PDF 与现场照片",
    ),
}

CARTON_SUPPLIER_PERMISSION_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    code: ScopePolicy(
        ("*",),
        requires_global_factory=True,
        guidance="供应商协同权限须授予全部厂区 / 全部部门；只显示本供应商已下单的服务厂区和单据",
    )
    for code in ("carton_supplier:read", "carton_supplier:edit", "carton_supplier:approve")
}

ROLE_SCOPE_POLICIES: dict[str, ScopePolicy] = {
    "admin": ScopePolicy(
        ("*",),
        requires_global_factory=True,
        guidance="受保护的集团超级管理员角色必须绑定到全部厂区 / 全部部门",
    ),
    "group_molding_readonly": ScopePolicy(
        ("*",),
        requires_global_factory=True,
        guidance="必须绑定到全部厂区 / 全部部门，外厂只读且默认隐藏成本",
    ),
    "engineer": ScopePolicy(ENGINEERING_DEPARTMENTS, guidance="仅适用于工程部范围"),
    "engineering_supervisor": ScopePolicy(
        ENGINEERING_DEPARTMENTS, guidance="仅适用于工程部范围"
    ),
    "manager": ScopePolicy(MANAGEMENT_DEPARTMENTS, guidance="仅适用于总务范围"),
    "warehouse_keeper": ScopePolicy(
        WAREHOUSE_DEPARTMENTS, guidance="仅适用于 PMC/仓库范围"
    ),
    "carton_warehouse_keeper": ScopePolicy(
        WAREHOUSE_DEPARTMENTS, guidance="仅适用于 PMC/仓库范围"
    ),
    "qa_inspector": ScopePolicy(("qa",), guidance="仅适用于品质部范围"),
    "molding_clerk": ScopePolicy(
        PRODUCTION_DEPARTMENTS, guidance="仅适用于生产部（啤喷装）范围"
    ),
    "molding_production_observer": ScopePolicy(
        PRODUCTION_DEPARTMENTS,
        guidance="仅适用于生产部（啤喷装）范围，只读查看生产任务和进度",
    ),
    "molding_operator": ScopePolicy(
        PRODUCTION_DEPARTMENTS, guidance="仅适用于生产部（啤喷装）范围"
    ),
    "molding_supervisor": ScopePolicy(
        PRODUCTION_DEPARTMENTS, guidance="仅适用于生产部（啤喷装）范围"
    ),
    "sales_customer_owner": ScopePolicy(
        ("sales-business",), guidance="仅适用于营业部范围"
    ),
    "sales_customer_supervisor": ScopePolicy(
        ("sales-business",), guidance="仅适用于营业部范围"
    ),
}

ROLE_SCOPE_POLICIES.update(
    {
        item.role_id: ScopePolicy(
            (item.department,),
            guidance=item.description if item.required_factory_id or item.role_id == SHIPPING_ADMIN_ROLE_ID else f"仅适用于{item.department_name}范围",
            required_factory_id=item.required_factory_id,
            explicit_factories=SHIPPING_FACTORIES if item.role_id == SHIPPING_ADMIN_ROLE_ID else (),
        )
        for item in SYSTEM_POSITION_DEFINITIONS
    }
)


def permission_scope_policy(permission_code: str) -> ScopePolicy:
    if permission_code.startswith("indonesia_shipping:"):
        return ScopePolicy(("sales-business",), guidance="仅在明确厂区的业务部范围生效；每厂使用独立印尼走货数据库")
    if permission_code in (INJECTION_CENTER_MANAGE, INJECTION_CENTER_READ):
        return ScopePolicy(
            ("production",),
            explicit_factories=tuple(INJECTION_CENTER_PLANTS),
            guidance=("限华康 A/B、华兴、华登生产部，只读排期、进度、单价和产值。"
                      if permission_code == INJECTION_CENTER_READ else
                      "限华康 A/B、华兴、华登生产部，按厂单独授权。含单价产值、共享工模维护、排期发布、班产、换模、外发及导入导出。"),
        )
    if permission_code == "mainland_invoice:generate":
        return ScopePolicy(
            ("accounting",),
            guidance="仅华兴、华登、华康 A/B/C/D 会计部按厂区单独授权，不自动授予现有职位或用户",
        )
    if permission_code == "carton_procurement:schedule_withdraw":
        return ScopePolicy(WAREHOUSE_DEPARTMENTS, guidance="仅仓库主管本厂及仓库经理授权厂区；禁止通配或单用户放行")
    if permission_code in {'carton_asset:read','carton_asset:manage','carton_asset:confirm'}:
        return ScopePolicy(('sales-business','pmc-warehouse','carton','*'),
            guidance='部门原件权限；供应商同时校验东康服务范围，确认权限不授予供应商，不等于QC放行')
    if permission_code.startswith('indonesia_material:'):
        action = permission_code.partition(':')[2]
        departments = ('sales-business', 'pmc-warehouse') if action in {'read', 'receipt_confirm'} else ('sales-business',)
        return ScopePolicy(departments, guidance='送印尼物料已下线，原授权仅供历史审计')
    if permission_code.startswith("cutting_ops:"):
        action = permission_code.partition(":")[2]
        departments = ("engineering",) if action in {"bom_write", "bom_publish", "requisition_submit"} else ("production",)
        if action in {"eta_write", "requisition_reconcile", "cost_write"}:
            departments = ("pmc-warehouse",)
        if action == "cost_read":
            departments = ("production", "pmc-warehouse", "accounting")
        if action == "settlement_read":
            departments = ("production", "accounting")
        if action in {"period_lock", "period_reopen", "settlement_confirm", "settlement_reopen"}:
            departments = ("accounting",)
        if action in {"payment_read", "payment_prepare", "payment_confirm", "payment_reverse"}:
            departments = ("accounting",)
        if action == "read":
            departments = ("production", "engineering", "pmc-warehouse", "accounting")
        return ScopePolicy(departments, guidance="仅华康C裁床；BOM与需求提交归工程，生产操作及月结编制归生产，采购交期归PMC/仓库，月结复核锁月及反结归会计；各操作和成本查询须单独授权")
    if permission_code == "module_feedback:submit":
        return ScopePolicy(guidance="已确认员工默认仅可在所属厂区提交及查看本人反馈；可单独禁止，允许授权不能扩大到其他厂区")
    if permission_code == "module_feedback:manage":
        return ScopePolicy(("system",), guidance="开发反馈专用权限，仅按明确授权的厂区和系统部门生效；普通业务职位不继承")
    if permission_code.startswith("uv_ops:"):
        return ScopePolicy(("production",), guidance="仅华康 A 生产部。船务管理员只读本厂业务、成本和工资，其余权限须单独授权")
    return MOLDING_PERMISSION_SCOPE_POLICIES.get(
        permission_code,
        QC_INSPECTION_PERMISSION_SCOPE_POLICIES.get(
            permission_code,
            CARTON_MARK_PERMISSION_SCOPE_POLICIES.get(
                permission_code,
                CARTON_SUPPLIER_PERMISSION_SCOPE_POLICIES.get(
                    permission_code,
                    INTERNAL_QUOTE_PERMISSION_SCOPE_POLICIES.get(
                        permission_code,
                        ScopePolicy(),
                    ),
                ),
            ),
        ),
    )


def role_scope_policy(role_code: str) -> ScopePolicy:
    return ROLE_SCOPE_POLICIES.get(role_code, ScopePolicy())


def scope_is_applicable(policy: ScopePolicy, factory_id: str, department: str, *, deny: bool = False) -> bool:
    if policy.explicit_factories:
        return (
            (factory_id in policy.explicit_factories or (deny and factory_id == "*"))
            and (department in policy.departments or (deny and department == "*"))
        )
    if policy.required_factory_id:
        return factory_id == policy.required_factory_id and department in policy.departments
    if policy.requires_global_factory and (factory_id != "*" or department != "*"):
        return False
    if not policy.departments or department == "*":
        return True
    return department in policy.departments
