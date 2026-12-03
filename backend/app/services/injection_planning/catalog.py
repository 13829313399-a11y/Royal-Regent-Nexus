"""Factory eligibility and action-specific IAM catalog for the P1 pilot."""

FACTORIES = ("huaxing", "huakang-a", "huakang-b", "huadeng")
PRODUCTION = ("production", "molding", "pmc-warehouse")
ENGINEERING = ("engineering", *PRODUCTION)
COST = ("engineering", "accounting", "management")
READERS = tuple(dict.fromkeys((*ENGINEERING, *COST)))
ACTIONS = {
    "read": ("查看注塑基础资料", READERS),
    "master_write": ("维护机台、工模与工艺", ENGINEERING),
    "settings_write": ("维护厂区配置", ("production", "management")),
    "import_preview": ("解析与核对接管资料", ENGINEERING),
    "import_confirm": ("确认接管期初及候选队列", PRODUCTION),
    "template_approve": ("批准或停用字段映射", ("engineering", "production")),
    "source_download": ("下载接管原件", READERS),
    "opening_correct": ("冲正期初", ("production", "management")),
    "cost_read": ("查看注塑成本", COST),
    "cost_write": ("维护注塑成本", COST),
    "plan_read": ("查看生产日计划", READERS),
    "plan_write": ("编辑手工排程草稿", PRODUCTION),
    "plan_publish": ("发布生产计划", ("production", "management")),
    "material_ready": ("确认生产物料齐套", ("production", "pmc-warehouse")),
    "execution_write": ("登记生产与换模停机", PRODUCTION),
    "quality_confirm": ("确认签板与试装", ("qc", "engineering")),
    "report_write": ("登记班次有效啤数", PRODUCTION),
    "report_correct": ("更正班次报工", ("production", "management")),
    "board_read": ("查看已发布车间大屏", READERS),
    "history_read": ("查阅生产历史", tuple(dict.fromkeys((*READERS, "qc")))),
    "export": ("导出日计划", READERS),
}
CODES = tuple("injection_planning:" + action for action in ACTIONS)
