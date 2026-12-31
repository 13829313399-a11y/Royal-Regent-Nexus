from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, PrivateAttr, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # Only a deployer-defined origin may be embedded permanently in accounting files.
    fabric_report_public_origin: str = ""
    # Explicit activation after both the ledger outbox and local archive migration.
    qc_photo_preview_max_edge: int = Field(default=1920, ge=960, le=2560)
    qc_photo_preview_quality: int = Field(default=85, ge=75, le=95)
    qc_photo_preview_target_bytes: int = Field(default=350000, ge=50000, le=1000000)
    qc_dossier_enabled: bool = False
    qc_dossier_emergency_disabled: bool = False

    @model_validator(mode="after")
    def dossier_emergency_switch(self):
        if self.qc_dossier_emergency_disabled:
            self.qc_dossier_enabled = False
        return self

    qc_dossier_factories: str = "huaxing"
    qc_dossier_poll_seconds: int = 30
    qc_department_managed: bool = False
    iqc_archive_dir: Path | None = None
    # One private sidecar and dedicated database per explicitly configured factory.
    indonesia_shipping_upstreams: dict[str, str] = {}
    indonesia_shipping_bridge_key: SecretStr = SecretStr("")
    indonesia_shipping_timeout_seconds: int = Field(default=180, ge=5, le=900)
    indonesia_shipping_max_upload_mb: int = Field(default=100, ge=1, le=200)
    qc_department_data_dir: str = str(BACKEND_DIR / "data" / "qc-department" / "companies")
    qc_department_url: str = "http://127.0.0.1:3411"
    qc_department_gateway_token: SecretStr = SecretStr("")
    shipping_mail_imap_enabled: bool = False
    shipping_mail_imap_secret: SecretStr = SecretStr("")
    shipping_mail_imap_weekdays: str = "0,1,2,3,4,5,6"
    shipping_mail_imap_hour: int = Field(default=8, ge=0, le=23)
    shipping_mail_imap_end_hour: int = Field(default=23, ge=0, le=23)
    shipping_mail_imap_poll_seconds: int = Field(default=300, ge=30, le=86400)
    shipping_mail_imap_factories: str = "huaxing,huadeng,huakang-a,huakang-b,huakang-d"
    shipping_schedule_import_enabled: bool = False
    # Mail collection and schedule imports run independently of historical link creation.
    shipping_mail_schedule_linking_enabled: bool = False
    shipping_guide_path: Path | None = None
    shipping_guide_app_path: Path | None = None
    shipping_guide_storage_dir: Path = BACKEND_DIR / "data" / "shipping-guides"
    shipping_guide_edit_dir: Path | None = None
    app_name: str = "Royal Regent Nexus API"
    app_env: str = "development"
    injection_center_enabled: bool = False
    injection_center_postgres_enabled: bool = False
    injection_center_local_trial: bool = False
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'royal_regent_nexus.db'}"
    session_cookie_secure: bool = False
    qc_mobile_public_origin: str = ""
    qc_mobile_require_https: bool = False
    qc_mobile_lan_interface: str = ""
    qc_mobile_lan_port: int = Field(default=5298, ge=1, le=65535)
    _qc_mobile_lan_bind_errno: int | None = PrivateAttr(default=None)
    seed_default_accounts: bool = True
    seed_admin_password: str = ""
    qc_record_admin_bootstrap_secret: SecretStr = SecretStr("")
    authz_mode: Literal["legacy", "shadow", "enforce"] = "legacy"
    authz_writes_enabled: bool = False
    iam_identity_writes_enabled: bool = False
    iam_identity_scheduling_enabled: bool = False
    iam_position_workbench_enabled: bool = False
    iam_access_studio_writes_enabled: bool = False
    three_d_asset_dir: str = str(BACKEND_DIR / "data" / "three-d-printing-assets")
    three_d_edge_agent_token: str = ""
    three_d_network_health_token: str = ""
    spray_ops_enabled: bool = False
    cutting_ops_enabled: bool = False
    engineering_bom_enabled: bool = False
    material_plan_enabled: bool = False
    material_purchase_enabled: bool = False
    cutting_period_admin_acceptance: bool = False
    uv_ops_enabled: bool = False
    uv_ops_dispatch_enabled: bool = False
    three_d_connector_enabled: bool = False
    three_d_connector_token: str = ""
    three_d_connector_control_enabled: bool = False
    three_d_telemetry_sparse_history: bool = True
    three_d_connector_verified_machines: list[int] = []
    three_d_command_ttl_seconds: int = 120
    three_d_command_poll_interval_seconds: int = 3
    three_d_reconciliation_sweep_seconds: int = 60
    three_d_reconciliation_terminal_grace_seconds: int = 120
    three_d_reconciliation_stale_open_seconds: int = 12 * 3600
    three_d_reconciliation_same_file_window_seconds: int = 600
    # Optional rollout guard: when set, only runs observed at or after this instant may
    # create records. Unset means no guard, so set it deliberately when turning the
    # record switch on for a connection that was already being observed.
    three_d_record_reconcile_since: str = ""
    # Earlier business dates keep their historical numbers and must not match a
    # different device after those display numbers are reused.
    three_d_record_numbering_since: date | None = None
    customer_order_test_duplicate_confirmation_enabled: bool | None = None
    document_translation_model_dir: str = str(
        BACKEND_DIR / "models" / "document-translation"
    )
    document_translation_device: Literal["cpu", "cuda", "auto"] = "cpu"
    document_tools_enabled: bool = True
    mainland_invoice_enabled: bool = False
    mainland_invoice_template_dir: str = str(BACKEND_DIR / "data" / "mainland-invoice-templates")
    online_documents_enabled: bool = False
    onlyoffice_jwt_secret: SecretStr = SecretStr("")
    onlyoffice_internal_url: str = "http://onlyoffice"
    onlyoffice_public_url: str = ""
    onlyoffice_callback_base: str = "http://api:8000"
    carton_mark_ai_enabled: bool = False
    carton_asset_v1_enabled: bool = False
    carton_asset_v1_writes_enabled: bool = False
    carton_mark_ai_connection_file: str = ""
    carton_mark_template_font_file: str = ""
    assistant_enabled: bool = False
    assistant_durable_runs_enabled: bool = False
    assistant_step_timeout_seconds: int = Field(default=300, ge=1, le=3600)
    assistant_operations_query_timeout_ms: int = Field(default=1500, ge=100, le=10000)
    collaboration_enabled: bool = False
    collaboration_storage_dir: str = str(BACKEND_DIR / "data" / "collaboration-assets")
    assistant_provider: Literal["qwen_openai_compatible"] = "qwen_openai_compatible"
    assistant_qwen_api_key: SecretStr = SecretStr("")
    assistant_qwen_base_url: str = ""
    assistant_model: str = ""
    assistant_model_capabilities_file: str = ""
    assistant_search_endpoint: str = ""
    assistant_search_region: str = "cn-beijing"
    assistant_search_capabilities_file: str = ""
    assistant_max_document_pages: int = Field(default=100, ge=1, le=500)
    assistant_max_document_characters: int = Field(default=200000, ge=1000, le=1000000)
    assistant_file_parse_concurrency: int = Field(default=2, ge=1, le=4)
    assistant_file_parse_queue_limit: int = Field(default=16, ge=1, le=64)
    assistant_file_parse_timeout_seconds: int = Field(default=60, ge=1, le=300)
    assistant_file_parse_memory_mb: int = Field(default=512, ge=128, le=2048)
    assistant_connect_timeout_seconds: int = Field(default=10, ge=1, le=60)
    assistant_upstream_idle_timeout_seconds: int = Field(default=180, ge=1, le=600)
    assistant_run_timeout_seconds: int = Field(default=900, ge=1, le=3600)
    assistant_max_output_tokens: int | None = Field(default=None, ge=1)
    assistant_context_character_budget: int = Field(default=100000, ge=1000)
    assistant_per_user_concurrency: int = Field(default=2, ge=1, le=32)
    assistant_global_concurrency: int = Field(default=8, ge=1, le=128)
    assistant_storage_dir: str = str(BACKEND_DIR / "data" / "assistant")
    assistant_trusted_origins: list[str] = []
    assistant_max_file_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    assistant_max_tool_rounds: int = Field(default=5, ge=0, le=16)
    assistant_daily_token_budget: int | None = Field(default=None, ge=1)
    assistant_retention_days: int | None = Field(default=None, ge=1)

    @field_validator("assistant_max_output_tokens", "assistant_daily_token_budget", "assistant_retention_days", mode="before")
    @classmethod
    def assistant_blank_is_unlimited(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    document_tools_storage_dir: str = str(BACKEND_DIR / "data" / "document-tools")
    document_tools_worker_concurrency: int = Field(default=2, ge=1, le=8)
    document_tools_lease_seconds: int = Field(default=90, ge=15, le=600)
    document_tools_max_attempts: int = Field(default=3, ge=1, le=10)
    document_tools_max_file_bytes: int = Field(default=100 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    document_tools_max_pages: int = Field(default=200, ge=1, le=1000)
    document_tools_retention_days: int | None = Field(default=None, ge=1)
    document_tools_ai_mode: Literal["auto", "off"] = "auto"
    document_tools_office_command: str = "soffice"
    document_tools_office_timeout_seconds: int = Field(default=300, ge=10, le=1800)
    document_tools_uno_python: str = "/usr/bin/python3"
    document_tools_qwen_api_key: SecretStr = SecretStr("")
    document_tools_qwen_base_url: str = ""
    document_tools_qwen_protocol: Literal["dashscope", "openai"] = "dashscope"
    document_tools_qwen_ocr_model: str = "qwen3.5-ocr"
    document_tools_qwen_layout_model: str = "qwen3-vl-plus"
    document_tools_translation_model: str = "qwen3-vl-plus"
    document_tools_translation_api_key: SecretStr = SecretStr("")
    document_tools_translation_base_url: str = ""
    document_tools_translation_protocol: Literal["inherit", "dashscope", "openai", "mimo"] = "inherit"
    document_tools_qwen_timeout_seconds: int = Field(default=90, ge=5, le=300)
    buzzbee_schedule_excel_import: bool = True
    customer_order_ai_enabled: bool = False
    customer_order_ai_connection: Literal["document_tools", "assistant"] = "document_tools"
    customer_order_ai_model: str = ""
    customer_order_ai_cache_dir: str = str(BACKEND_DIR / "data" / "order-ai-snapshots")
    customer_order_ai_timeout_seconds: int = Field(default=25, ge=5, le=60)
    customer_order_ai_batch_seconds: int = Field(default=75, ge=5, le=120)
    customer_order_ai_revision: str = "1"
    image_translation_model_dir: str = str(BACKEND_DIR / "models" / "image-translation")
    image_translation_runner: str = str(BACKEND_DIR.parent / "shinobu-web" / "server" / "dist" / "runner.mjs")
    image_translation_node: str = "node"
    image_translation_timeout_seconds: int = Field(default=1800, ge=30, le=7200)
    image_translation_max_pixels: int = Field(default=24_000_000, ge=1, le=40_000_000)
    image_translation_max_total_pixels: int = Field(default=80_000_000, ge=1, le=200_000_000)

    @property
    def injection_center_store(self) -> Literal["primary", "local_trial", "postgresql"] | None:
        env = self.app_env.strip().lower()
        # Keep the legacy SQLite switch off on managed deployments. Older
        # images ignore the PostgreSQL switch and cannot expose trial access.
        if self.injection_center_postgres_enabled:
            if self.injection_center_enabled or self.injection_center_local_trial:
                return None
            if env not in {"production", "prod", "development", "local", "test"}:
                return None
            if self.database_url.partition(":")[0].partition("+")[0] != "postgresql":
                return None
            return "postgresql"
        if not self.injection_center_enabled:
            return None
        if env not in {"development", "local", "test"} or not self.database_url.startswith("sqlite:///"):
            return None
        if not self.injection_center_local_trial:
            return "primary"
        # A test run or a different main database must never inherit this worktree's data.
        if env == "test":
            return None
        path = Path(self.database_url.removeprefix("sqlite:///"))
        if path.resolve() != (BACKEND_DIR / "data" / "royal_regent_nexus.db").resolve():
            return None
        return "local_trial"

    @property
    def effective_session_cookie_secure(self) -> bool:
        return self.session_cookie_secure

    @property
    def effective_customer_order_test_duplicate_confirmation_enabled(self) -> bool:
        configured = self.customer_order_test_duplicate_confirmation_enabled
        if configured is not None:
            return configured
        return self.app_env.strip().lower() not in {"production", "prod"}

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

if settings.authz_writes_enabled and settings.authz_mode != "enforce":
    raise RuntimeError("AUTHZ_WRITES_ENABLED=true requires AUTHZ_MODE=enforce")
