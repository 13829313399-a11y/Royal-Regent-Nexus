import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _create_engine():
    # Alembic offline SQL generation only needs metadata. Avoid importing the
    # configured PostgreSQL DBAPI so `alembic upgrade --sql` stays portable.
    if os.getenv("ALEMBIC_OFFLINE_METADATA_ONLY") == "1":
        return create_engine("sqlite://", future=True)

    database_url = settings.database_url

    if database_url.startswith("sqlite:///"):
        sqlite_engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )

        # Importing ORM models must not create directories for offline tools.
        @event.listens_for(sqlite_engine, "do_connect")
        def _prepare_sqlite_directory(dialect, record, args, params):
            if args[0] != ":memory:":
                Path(args[0]).parent.mkdir(parents=True, exist_ok=True)

        @event.listens_for(sqlite_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=30000")
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

        return sqlite_engine

    return create_engine(database_url, future=True)


engine = _create_engine()
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)

SQLITE_LEGACY_COLUMNS = {
    "auth_users": [
        ("avatar_png", "avatar_png BLOB"),
        ("avatar_version", "avatar_version VARCHAR(64) NOT NULL DEFAULT ''"),
    ],
    "molding_sample_items": [
        ("quote_target_daily_qty", "quote_target_daily_qty INTEGER"),
        ("production_machine", "production_machine VARCHAR(128) NOT NULL DEFAULT ''"),
        ("mold_dimensions", "mold_dimensions VARCHAR(128) NOT NULL DEFAULT ''"),
        (
            "mold_presence_status",
            "mold_presence_status VARCHAR(20) NOT NULL DEFAULT 'unknown'",
        ),
        ("material_components", "material_components JSON NOT NULL DEFAULT '[]'"),
        (
            "material_usage_type",
            "material_usage_type VARCHAR(20) NOT NULL DEFAULT 'production'",
        ),
        (
            "actual_material_cost_components",
            "actual_material_cost_components JSON NOT NULL DEFAULT '[]'",
        ),
    ],
    "molding_sample_audit_logs": [
        ("actor_user_id", "actor_user_id VARCHAR(64) NOT NULL DEFAULT ''"),
        ("actor_roles", "actor_roles TEXT NOT NULL DEFAULT ''"),
        ("factory_scope", "factory_scope VARCHAR(255) NOT NULL DEFAULT ''"),
    ],
    "molding_sample_sensitive_audit_logs": [
        ("actor_user_id", "actor_user_id VARCHAR(64) NOT NULL DEFAULT ''"),
        ("actor_roles", "actor_roles TEXT NOT NULL DEFAULT ''"),
        ("factory_scope", "factory_scope VARCHAR(255) NOT NULL DEFAULT ''"),
    ],
    "system_notifications": [
        ("target_department", "target_department VARCHAR(64) NOT NULL DEFAULT ''"),
    ],
    "auth_permission_metadata": [
        ("access_kind", "access_kind VARCHAR(16) NOT NULL DEFAULT 'operate'"),
    ],
    "auth_role_metadata": [
        ("scope_mode", "scope_mode VARCHAR(32) NOT NULL DEFAULT 'own_factory'"),
    ],
    "internal_quotes": [
        (
            "initiator_department",
            "initiator_department VARCHAR(64) NOT NULL DEFAULT 'sales-business'",
        ),
        ("business_owner_id", "business_owner_id VARCHAR(64) NOT NULL DEFAULT ''"),
        ("business_owner_name", "business_owner_name VARCHAR(128) NOT NULL DEFAULT ''"),
        (
            "target_customer_price",
            "target_customer_price VARCHAR(128) NOT NULL DEFAULT '无'",
        ),
        ("target_date", "target_date VARCHAR(32) NOT NULL DEFAULT ''"),
        ("remark", "remark TEXT NOT NULL DEFAULT ''"),
        (
            "module_version",
            "module_version VARCHAR(32) NOT NULL DEFAULT 'legacy_rr2_compatible'",
        ),
        (
            "reference_snapshot_id",
            "reference_snapshot_id VARCHAR(96) NOT NULL DEFAULT ''",
        ),
        (
            "formula_version",
            "formula_version VARCHAR(64) NOT NULL DEFAULT 'legacy_rr2_compatible'",
        ),
        ("header_revision", "header_revision INTEGER NOT NULL DEFAULT 1"),
        (
            "cloned_from_quote_id",
            "cloned_from_quote_id VARCHAR(64) NOT NULL DEFAULT ''",
        ),
        ("archived_by", "archived_by VARCHAR(64) NOT NULL DEFAULT ''"),
        ("archived_at", "archived_at VARCHAR(32) NOT NULL DEFAULT ''"),
        ("archive_reason", "archive_reason TEXT NOT NULL DEFAULT ''"),
        (
            "final_release_status",
            "final_release_status VARCHAR(32) NOT NULL DEFAULT ''",
        ),
        (
            "final_submission_revision",
            "final_submission_revision INTEGER NOT NULL DEFAULT 0",
        ),
        (
            "final_submission_manifest_json",
            "final_submission_manifest_json TEXT NOT NULL DEFAULT '{}'",
        ),
        ("final_submitted_by", "final_submitted_by VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "final_submitted_by_name",
            "final_submitted_by_name VARCHAR(128) NOT NULL DEFAULT ''",
        ),
        ("final_submitted_at", "final_submitted_at VARCHAR(32) NOT NULL DEFAULT ''"),
        ("final_reviewed_by", "final_reviewed_by VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "final_reviewed_by_name",
            "final_reviewed_by_name VARCHAR(128) NOT NULL DEFAULT ''",
        ),
        ("final_reviewed_at", "final_reviewed_at VARCHAR(32) NOT NULL DEFAULT ''"),
        ("final_review_comment", "final_review_comment TEXT NOT NULL DEFAULT ''"),
        ("final_release_revision", "final_release_revision INTEGER NOT NULL DEFAULT 0"),
        (
            "final_release_invalidated_at",
            "final_release_invalidated_at VARCHAR(32) NOT NULL DEFAULT ''",
        ),
        (
            "final_release_invalidation_reason",
            "final_release_invalidation_reason TEXT NOT NULL DEFAULT ''",
        ),
    ],
    "internal_quote_sections": [
        ("is_required", "is_required BOOLEAN NOT NULL DEFAULT 1"),
        (
            "calculation_status",
            "calculation_status VARCHAR(32) NOT NULL DEFAULT 'pending'",
        ),
        ("calculation_hash", "calculation_hash VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "calculation_formula_version",
            "calculation_formula_version VARCHAR(64) NOT NULL DEFAULT ''",
        ),
        (
            "calculation_reference_snapshot_id",
            "calculation_reference_snapshot_id VARCHAR(96) NOT NULL DEFAULT ''",
        ),
        ("calculated_at", "calculated_at VARCHAR(32) NOT NULL DEFAULT ''"),
        ("dependency_hash", "dependency_hash VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "dependency_status",
            "dependency_status VARCHAR(32) NOT NULL DEFAULT 'current'",
        ),
    ],
    "internal_quote_audit_logs": [
        ("factory_id", "factory_id VARCHAR(64) NOT NULL DEFAULT ''"),
        ("old_revision", "old_revision INTEGER"),
        ("new_revision", "new_revision INTEGER"),
        ("reason", "reason TEXT NOT NULL DEFAULT ''"),
        ("request_id", "request_id VARCHAR(96) NOT NULL DEFAULT ''"),
        ("ip_address", "ip_address VARCHAR(128) NOT NULL DEFAULT ''"),
    ],
    "internal_quote_section_revisions": [
        ("formula_version", "formula_version VARCHAR(64) NOT NULL DEFAULT ''"),
        ("input_hash", "input_hash VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "reference_snapshot_id",
            "reference_snapshot_id VARCHAR(96) NOT NULL DEFAULT ''",
        ),
        ("dependency_hash", "dependency_hash VARCHAR(64) NOT NULL DEFAULT ''"),
        ("warnings_json", "warnings_json TEXT NOT NULL DEFAULT '[]'"),
    ],
    "internal_quote_import_batches": [
        ("source_size_bytes", "source_size_bytes INTEGER NOT NULL DEFAULT 0"),
        (
            "preview_schema_version",
            "preview_schema_version VARCHAR(32) NOT NULL DEFAULT 'p3-v1'",
        ),
        ("target_revision", "target_revision INTEGER NOT NULL DEFAULT 0"),
        ("confirm_mode", "confirm_mode VARCHAR(16) NOT NULL DEFAULT ''"),
        ("confirmed_revision", "confirmed_revision INTEGER NOT NULL DEFAULT 0"),
    ],
    "internal_quote_export_files": [
        (
            "template_version",
            "template_version VARCHAR(64) NOT NULL DEFAULT 'internal-quote-p3-v1'",
        ),
        ("formula_version", "formula_version VARCHAR(64) NOT NULL DEFAULT ''"),
        (
            "reference_snapshot_id",
            "reference_snapshot_id VARCHAR(96) NOT NULL DEFAULT ''",
        ),
        ("header_revision", "header_revision INTEGER NOT NULL DEFAULT 0"),
        (
            "release_stage",
            "release_stage VARCHAR(32) NOT NULL DEFAULT 'p3_section_approved'",
        ),
        ("export_manifest_json", "export_manifest_json TEXT NOT NULL DEFAULT '{}'"),
    ],
}

MOLDING_SAMPLE_DISPATCH_REVISION = "20260720_0028"
MOLDING_SAMPLE_DISPATCH_PREVIOUS_REVISION = "20260720_0027"
MOLDING_SAMPLE_DISPATCH_REQUIRED_COLUMNS = {
    "molding_sample_orders": {
        "production_factory_id",
        "production_assigned_at",
        "production_assigned_by",
        "production_assignment_version",
    },
    "molding_sample_requisitions": {"factory_id"},
    "molding_sample_inventory_batches": {"factory_id"},
    "molding_sample_inventory_movements": {"factory_id"},
}
MOLDING_SAMPLE_DISPATCH_REQUIRED_TABLES = {"molding_sample_dispatch_logs"}
INTERNAL_QUOTE_CUSTOMER_REVISION = "20260721_0029"
INTERNAL_QUOTE_CUSTOMER_PREVIOUS_REVISION = "20260720_0028"
INTERNAL_QUOTE_CUSTOMER_TABLE = "internal_quote_customers"
INTERNAL_QUOTE_BASELINE_FREIGHT_REVISION = "20260723_0030"
INTERNAL_QUOTE_BASELINE_FREIGHT_PREVIOUS_REVISION = "20260721_0029"
INTERNAL_QUOTE_BASELINE_TABLE = "internal_quote_pricing_baselines"
INTERNAL_QUOTE_BASELINE_FREIGHT_COLUMN = "freight_routes_json"
THREE_D_PRINTING_REVISION = "20260917_0117"
THREE_D_PRINTING_PREVIOUS_REVISIONS = frozenset({"20260728_0039", "20260729_0040"})
THREE_D_PRINTING_V2_TABLES = {
    "three_d_printing_telemetry_ticks", "three_d_printing_retention_cursors",
    "three_d_printing_operations_items",
    "three_d_printing_sites", "three_d_printing_network_gateways",
    "three_d_printing_connector_instances", "three_d_printing_printer_connections",
    "three_d_printing_printer_state_events", "three_d_printing_material_aliases",
    "three_d_printing_migration_batches", "three_d_printing_migration_row_results",
}
THREE_D_PRINTING_V2_COLUMNS = {
    "three_d_printing_production_records": {
        "site_id", "device_job_key", "legacy_status", "run_status",
        "reconciliation_status", "data_quality_flags_json", "product_snapshot_json",
        "cost_profile_version", "calculated_cost_snapshot_json", "migration_batch_id", "source_system",
    },
    "three_d_printing_inventory_movements": {
        "idempotency_key", "movement_status", "reversal_of_movement_id", "reservation_id",
        "source_event_id", "migration_batch_id", "raw_material_name", "affects_balance",
    },
    "three_d_printing_printer_commands": {
        "connector_instance_id", "lease_id", "leased_until", "attempt_count", "next_attempt_at", "result_evidence_json",
    },
    "three_d_printing_printers": {"site_id"},
    "three_d_printing_product_images": {"legacy_sha256"},
    'three_d_printing_sites': {'timezone', 'name', 'updated_at', 'id', 'site_code', 'created_at', 'enabled', 'factory_id'},
    'three_d_printing_network_gateways': {'tunnel_address', 'packet_loss_percent', 'factory_id', 'advertised_cidr', 'status', 'site_id', 'last_error', 'config_revision', 'id', 'latency_ms', 'last_handshake_at', 'gateway_key', 'vpn_type'},
    'three_d_printing_connector_instances': {'capabilities_json', 'status', 'instance_id', 'site_id', 'last_error', 'id', 'started_at', 'last_seen_at', 'connector_key', 'leader_printer_count', 'version', 'factory_id'},
    'three_d_printing_printer_connections': {'last_disconnect_at', 'lan_host', 'printer_id', 'connection_revision', 'site_id', 'mqtt_port', 'leader_instance_id', 'leader_lease_id', 'leader_leased_until', 'connection_owner', 'credential_ref', 'certificate_fingerprint', 'connection_enabled', 'last_connect_at', 'factory_id', 'record_reconcile_enabled'},
    'three_d_printing_printer_state_events': {'connection_session_id', 'error_text', 'printer_id', 'machine_no', 'current_file', 'payload_version', 'raw_payload_json', 'observed_at', 'progress', 'id', 'temperatures_json', 'remaining_minutes', 'state', 'connector_instance_id', 'received_at', 'error_code', 'sequence', 'factory_id'},
    'three_d_printing_material_aliases': {'source', 'approved_by', 'raw_name', 'id', 'canonical_material_id', 'approved_at', 'normalized_name', 'factory_id'},
    'three_d_printing_migration_batches': {'image_count', 'checkpoint_json', 'started_at', 'source_updated_at_ms', 'source_sha256', 'summary_json', 'reconciliation_json', 'status', 'source_size_bytes', 'leased_until', 'id', 'error_code', 'factory_id', 'code_revision', 'migration_version', 'completed_at', 'site_id', 'image_bytes', 'source_system', 'lease_id', 'expected_counts_json'},
    'three_d_printing_migration_row_results': {'target_id', 'status', 'batch_id', 'updated_at', 'source_hash', 'id', 'legacy_id', 'error_code', 'entity_type', 'attempt_count', 'target_hash', 'factory_id'},
}
QC_INSPECTION_REVISION = "20260824_0082"
QC_INSPECTION_REQUIRED_TABLES = {
    "qc_customer_configs",
    "qc_schedule_import_batches",
    "qc_schedule_import_rows",
    "qc_inspection_orders",
    "qc_inspection_events",
    "qc_inspection_event_lines",
    "qc_inspection_defects",
    "qc_inspection_test_results",
    "qc_inspection_dispositions",
    "qc_inspection_report_packages",
    "qc_inspection_report_documents",
    "qc_inspection_problems",
    "qc_schedule_change_decisions",
    "qc_inspection_reports",
    "qc_report_rename_batches",
    "qc_report_rename_groups",
    "qc_report_rename_source_files",
    "qc_inspection_audit_events",
    "qc_inspection_idempotency_records",
}
CARTON_MARK_LIBRARY_REVISION = "20261006_0139"
CARTON_MARK_LIBRARY_REQUIRED_TABLES = {
    "carton_mark_customers",
    "carton_mark_templates",
    "carton_mark_documents",
    "carton_mark_assets",
}
def ensure_carton_mark_library_schema_ready() -> None:
    """Refuse to let create_all silently bypass the persistent library migration."""

    with engine.connect() as connection:
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        if "alembic_version" not in table_names:
            return
        current_revision = connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one_or_none()
        missing = sorted(CARTON_MARK_LIBRARY_REQUIRED_TABLES - table_names)
        if "carton_mark_assets" in table_names:
            asset_columns={c['name'] for c in inspector.get_columns('carton_mark_assets')}
            missing.extend('carton_mark_assets.'+c+' (0187)' for c in ('owner_department','owner_supplier_id','asset_purpose') if c not in asset_columns)
            kind_constraint = next((c["sqltext"] for c in inspector.get_check_constraints("carton_mark_assets")
                if c["name"] == "ck_carton_mark_asset_kind"), "")
            if "'image'" not in kind_constraint:
                missing.append("carton_mark_assets 图片格式约束")
            if "'text'" not in kind_constraint:
                missing.append('carton_mark_assets 纯文字约束 (0187)')
            if "photo_group_id" not in {c["name"] for c in inspector.get_columns("carton_mark_assets")}:
                missing.append("carton_mark_assets 照片分组字段")
        if missing:
            raise RuntimeError(
                "检测到箱唛资料库尚未完整迁移 "
                f"{CARTON_MARK_LIBRARY_REVISION}；当前版本：{current_revision}；"
                f"缺少结构：{', '.join(missing)}。"
                "请先备份数据库并执行 Alembic upgrade head，再启动应用。"
            )
        qc_tables = ("carton_mark_qc_records", "carton_mark_qc_photos", "carton_mark_qc_events")
        qc_missing = []
        for name in qc_tables:
            if name not in table_names:
                qc_missing.append(name)
            else:
                columns = {c["name"] for c in inspector.get_columns(name)}
                qc_missing.extend(name + "." + c.name for c in Base.metadata.tables[name].columns if c.name not in columns)
        if not qc_missing and engine.dialect.name == "sqlite":
            guards = set(connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='trigger'").scalars())
            qc_missing.extend(name + "_no_" + action for name in qc_tables for action in ("update", "delete")
                              if name + "_no_" + action not in guards)
        elif not qc_missing and engine.dialect.name == "postgresql":
            guards = set(connection.exec_driver_sql(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE NOT t.tgisinternal AND t.tgenabled='O' AND n.nspname=current_schema()"
            ).scalars())
            qc_missing.extend(name + "_immutable" for name in qc_tables if name + "_immutable" not in guards)
        if qc_missing:
            raise RuntimeError("QC 箱唛留档需要先备份并迁移至 20261010_0153：" + ", ".join(qc_missing))
        layout_columns = {c["name"] for c in inspector.get_columns("carton_mark_layouts")} if "carton_mark_layouts" in table_names else set()
        if any(c.name not in layout_columns for c in Base.metadata.tables["carton_mark_layouts"].columns):
            raise RuntimeError("客户箱唛排版模板需要先备份并迁移至 20261010_0154")


def ensure_qc_inspection_schema_ready() -> None:
    """Refuse to run a partially migrated QC inspection domain."""

    with engine.connect() as connection:
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        if "alembic_version" not in table_names:
            return
        current_revision = connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one_or_none()
        missing = sorted(QC_INSPECTION_REQUIRED_TABLES - table_names)
        if not missing:
            return
    raise RuntimeError(
        "检测到 QC 验货数据库尚未完整迁移 "
        f"{QC_INSPECTION_REVISION}；当前版本：{current_revision}；"
        f"缺少表：{', '.join(missing)}。"
        "请先备份数据库并执行 Alembic upgrade head，再启动应用。"
    )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_molding_dispatch_schema_ready() -> None:
    """Refuse to mutate a pre-0028 database during application startup."""

    with engine.connect() as connection:
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        if "molding_sample_orders" not in table_names:
            return

        missing_schema: list[str] = []
        if "alembic_version" in table_names:
            current_revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one_or_none()
            if current_revision == MOLDING_SAMPLE_DISPATCH_PREVIOUS_REVISION:
                missing_schema.append(f"revision:{current_revision}")
        for (
            table_name,
            required_columns,
        ) in MOLDING_SAMPLE_DISPATCH_REQUIRED_COLUMNS.items():
            if table_name not in table_names:
                missing_schema.append(f"table:{table_name}")
                continue
            existing_columns = {
                column["name"] for column in inspector.get_columns(table_name)
            }
            missing_schema.extend(
                f"column:{table_name}.{column_name}"
                for column_name in sorted(required_columns - existing_columns)
            )

        missing_schema.extend(
            f"table:{table_name}"
            for table_name in sorted(
                MOLDING_SAMPLE_DISPATCH_REQUIRED_TABLES - table_names
            )
        )
        if not missing_schema:
            return

    raise RuntimeError(
        "检测到啤办数据库尚未完成 Alembic 迁移 "
        f"{MOLDING_SAMPLE_DISPATCH_REVISION}；缺少："
        f"{', '.join(missing_schema)}。请先备份数据库并执行 Alembic 迁移 "
        f"{MOLDING_SAMPLE_DISPATCH_REVISION}，再启动应用。"
    )


def ensure_internal_quote_customer_schema_ready() -> None:
    """Refuse to let create_all bypass the factory-customer data migration."""

    with engine.connect() as connection:
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        if "internal_quotes" not in table_names:
            return

        current_revision = None
        if "alembic_version" in table_names:
            current_revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one_or_none()
        if (
            INTERNAL_QUOTE_CUSTOMER_TABLE in table_names
            and current_revision != INTERNAL_QUOTE_CUSTOMER_PREVIOUS_REVISION
        ):
            return

    missing = (
        f"revision:{current_revision}"
        if current_revision == INTERNAL_QUOTE_CUSTOMER_PREVIOUS_REVISION
        else f"table:{INTERNAL_QUOTE_CUSTOMER_TABLE}"
    )
    raise RuntimeError(
        "检测到内部报价数据库尚未完成厂区客户资料迁移 "
        f"{INTERNAL_QUOTE_CUSTOMER_REVISION}；缺少：{missing}。"
        "请先备份数据库并执行 Alembic upgrade head，再启动应用。"
    )


def ensure_internal_quote_baseline_freight_schema_ready() -> None:
    """Refuse to start an existing quote database before the freight-baseline migration."""

    with engine.connect() as connection:
        inspector = inspect(connection)
        table_names = set(inspector.get_table_names())
        if INTERNAL_QUOTE_BASELINE_TABLE not in table_names:
            return

        current_revision = None
        if "alembic_version" in table_names:
            current_revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one_or_none()
        columns = {
            column["name"]
            for column in inspector.get_columns(INTERNAL_QUOTE_BASELINE_TABLE)
        }
        if (
            INTERNAL_QUOTE_BASELINE_FREIGHT_COLUMN in columns
            and current_revision != INTERNAL_QUOTE_BASELINE_FREIGHT_PREVIOUS_REVISION
        ):
            return

    missing = (
        f"revision:{current_revision}"
        if current_revision == INTERNAL_QUOTE_BASELINE_FREIGHT_PREVIOUS_REVISION
        else f"column:{INTERNAL_QUOTE_BASELINE_TABLE}.{INTERNAL_QUOTE_BASELINE_FREIGHT_COLUMN}"
    )
    raise RuntimeError(
        "检测到内部报价数据库尚未完成报价基数运费迁移 "
        f"{INTERNAL_QUOTE_BASELINE_FREIGHT_REVISION}；缺少：{missing}。"
        "请先备份数据库并执行 Alembic upgrade head，再启动应用。"
    )


def ensure_internal_quote_paper_schema_ready() -> None:
    """Never let create_all silently bypass the additive paper-price migration."""
    with engine.connect() as connection:
        inspector = inspect(connection)
        if INTERNAL_QUOTE_BASELINE_TABLE not in inspector.get_table_names():
            return
        columns = {column["name"] for column in inspector.get_columns(INTERNAL_QUOTE_BASELINE_TABLE)}
        if "paper_prices_json" in columns:
            return
    raise RuntimeError(
        "内部报价纸材目录尚未完成迁移 20261107_0193；请先备份数据库并执行 Alembic upgrade head，再启动应用。"
    )


def ensure_three_d_printing_schema_ready() -> None:
    """Reject partial/old schemas before create_all can disguise a missed migration."""
    if engine.dialect.name == "postgresql":
        from app.services import three_d_event_archive
        from app.services.three_d_pack_schema import available
        available(engine)
        three_d_event_archive.available(engine)
    with engine.connect() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if "alembic_version" not in tables and not any(name.startswith("three_d_printing_") for name in tables):
            return
        current_revision = connection.exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar_one_or_none() if "alembic_version" in tables else None
        missing = THREE_D_PRINTING_V2_TABLES - tables
        for table, required in THREE_D_PRINTING_V2_COLUMNS.items():
            if table not in tables:
                missing.add(table)
            else:
                missing.update(f"{table}.{name}" for name in required - {column["name"] for column in inspector.get_columns(table)})
    if missing.intersection({"three_d_printing_telemetry_ticks", "three_d_printing_retention_cursors"}) and "three_d_printing_printer_state_events" in tables:
        raise RuntimeError("3D 遥测归档需要先迁移至 20261116_0195，再启动应用。")
    if not missing and current_revision not in THREE_D_PRINTING_PREVIOUS_REVISIONS:
        return
    raise RuntimeError(
        "检测到数据库尚未完成 3D 打印机管理迁移 "
        f"{THREE_D_PRINTING_REVISION}；当前版本：{current_revision}。"
        "请先备份数据库并执行 Alembic upgrade head，再启动应用。"
    )


def ensure_sqlite_legacy_columns() -> None:
    if engine.dialect.name != "sqlite":
        return

    with engine.begin() as connection:
        for table_name, columns in SQLITE_LEGACY_COLUMNS.items():
            existing_columns = {
                row["name"]
                for row in connection.exec_driver_sql(
                    f"PRAGMA table_info({table_name})"
                ).mappings()
            }
            if not existing_columns:
                continue

            for column_name, column_ddl in columns:
                if column_name not in existing_columns:
                    connection.exec_driver_sql(
                        f"ALTER TABLE {table_name} ADD COLUMN {column_ddl}"
                    )

        # Adding the column defaults historical rows to the safe ``operate``
        # kind. Reconcile the known read-only permissions so an upgraded local
        # database does not silently lose cross-factory viewing access.
        permission_metadata_columns = {
            row["name"]
            for row in connection.exec_driver_sql(
                "PRAGMA table_info(auth_permission_metadata)"
            ).mappings()
        }
        permission_columns = {
            row["name"]
            for row in connection.exec_driver_sql(
                "PRAGMA table_info(auth_permissions)"
            ).mappings()
        }
        if (
            "access_kind" in permission_metadata_columns
            and {"id", "code"} <= permission_columns
        ):
            from app.services.iam_scope import READ_PERMISSION_CODES

            for permission_code in READ_PERMISSION_CODES:
                connection.exec_driver_sql(
                    "UPDATE auth_permission_metadata "
                    "SET access_kind = 'read' "
                    "WHERE permission_id = ("
                    "SELECT id FROM auth_permissions WHERE code = ?"
                    ")",
                    (permission_code,),
                )


def ensure_carton_stocktake_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        missing = []
        for name in ("carton_stocktakes", "carton_stocktake_lines"):
            if name not in names:
                missing.append(name)
            else:
                columns = {column["name"] for column in inspector.get_columns(name)}
                missing.extend(f"{name}.{column.name}" for column in Base.metadata.tables[name].columns if column.name not in columns)
        if missing:
            raise RuntimeError("库存盘点尚未迁移至 20260907_0102；请备份并完成迁移后启动。缺少：" + ", ".join(missing))


def ensure_carton_positions_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        missing = [name for name in ("carton_locations", "carton_position_entries") if name not in names]
        for table, column in (("carton_receipt_lines", "location_allocations_json"), ("carton_inventory_movements", "issue_kind")):
            if table not in names or column not in {c["name"] for c in inspector.get_columns(table)}:
                missing.append(f"{table}.{column}")
        if missing:
            raise RuntimeError("分仓库存尚未迁移至 20260908_0103；请备份并完成迁移后启动。缺少：" + ", ".join(missing))


def ensure_carton_master_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        missing = [name for name in ("carton_master_records", "carton_master_sources", "carton_customer_assignments", "carton_customer_owners", "carton_mark_asset_order_bindings") if name not in names]
        if "carton_mark_assets" in names and any(c.get("name") == "uq_carton_mark_asset_factory_sha"
                for c in inspector.get_unique_constraints("carton_mark_assets")):
            missing.append("箱唛独立副本约束迁移")
        for name, cols in (("carton_orders", ("master_config_id", "master_config_revision", "net_weight_kg", "gross_weight_kg")), ("carton_order_lines", ("net_weight_kg", "gross_weight_kg", "quantity_rule_json", "process_note")), ("carton_locations", ("status", "revision")), ("carton_inventory_movements", ("workshop_id", "workshop_name"))):
            found = {c["name"] for c in inspector.get_columns(name)} if name in names else set()
            missing.extend(f"{name}.{c}" for c in cols if c not in found)
        if missing:
            raise RuntimeError("基础资料需完成 20260908_0104、20261008_0144、纸品重量 20261008_0145 、客户认领/箱唛独立副本 20261008_0146 、纸品数量规则 20261016_0163 及工艺备注 20261119_0196 迁移；请先备份并迁移。缺少：" + ", ".join(missing))


def ensure_carton_supplier_settlement_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        missing = []
        name = "carton_supplier_settlements"
        if name not in names:
            missing.append(name)
        else:
            columns = {c["name"] for c in inspector.get_columns(name)}
            missing.extend(f"{name}.{c.name}" for c in Base.metadata.tables[name].columns if c.name not in columns)
        if "carton_receipts" not in names or "acceptance_date" not in {c["name"] for c in inspector.get_columns("carton_receipts")}:
            missing.append("carton_receipts.acceptance_date")
        if missing:
            raise RuntimeError("供应商月结尚未迁移至 20260909_0105；请先备份并迁移。缺少：" + ", ".join(missing))


def ensure_carton_supplier_portal_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        from app.services.carton_supplier_portal import TABLES
        missing = []
        for name in TABLES:
            columns = {c["name"] for c in inspector.get_columns(name)} if name in names else set()
            missing.extend(f"{name}.{c.name}" for c in Base.metadata.tables[name].columns if c.name not in columns)
        if missing:
            raise RuntimeError("供应商协同尚未迁移至 20260921_0118；请先备份并迁移。缺少：" + ", ".join(missing))


def ensure_carton_special_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "auth_users" not in names:
            return
        from app.models.carton_special_requests import TABLES, UnifiedDelivery
        missing = []
        for table in TABLES + (UnifiedDelivery.__table__,):
            columns = {column["name"] for column in inspector.get_columns(table.name)} if table.name in names else set()
            missing.extend(table.name + "." + column.name for column in table.columns if column.name not in columns)
        if missing:
            raise RuntimeError("纸品统一送货和箱唛需要显式迁移至 20261019_0169；请先完整备份并迁移。缺少：" + ", ".join(missing))
        if "carton_special_continuations" not in names:
            raise RuntimeError("旧纸箱在办单需要显式迁移至 20261130_0206；请先完整备份并迁移。")
        columns = {column["name"] for column in inspector.get_columns("carton_orders")} if "carton_orders" in names else set()
        if {"order_kind", "requester_name", "workshop_id"} - columns:
            raise RuntimeError("三类纸箱订单需要显式迁移至 20261130_0205，请先备份并迁移。")


def ensure_carton_price_review_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "auth_users" not in names:
            return
        from app.models.carton_price_review import CartonPriceReview
        table = CartonPriceReview.__table__
        columns = {column["name"] for column in inspector.get_columns(table.name)} if table.name in names else set()
        missing = [table.name + "." + column.name for column in table.columns if column.name not in columns]
        if missing:
            raise RuntimeError("纸箱双方核价需要显式迁移至 20261019_0170；请先完整备份并迁移。缺少：" + ", ".join(missing))


def ensure_carton_explicit_quantity_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        required = {"carton_orders": ("product_order_quantity",), "carton_order_lines": ("usage_quantity",),
                    "carton_purchase_order_issues": ("before_product_quantity", "after_product_quantity", "product_quantity_delta")}
        missing = []
        for name, nullable_columns in required.items():
            columns = {c["name"]: c for c in inspector.get_columns(name)} if name in names else {}
            if name == "carton_orders" and "quantity_basis" not in columns:
                missing.append("carton_orders.quantity_basis")
            missing.extend(f"{name}.{column}" for column in nullable_columns if column not in columns or not columns[column]["nullable"])
        if missing:
            raise RuntimeError("历史订单显式纸品需求尚未迁移至 20260909_0106；请先备份并迁移。缺少：" + ", ".join(missing))


def ensure_carton_customer_po_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        if "carton_orders" not in names or "customer_po" not in {c["name"] for c in inspector.get_columns("carton_orders")}:
            raise RuntimeError("客户 PO 尚未迁移至 20260912_0108；请先备份数据库并执行迁移")


def ensure_carton_order_deletion_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        if "carton_orders" not in names or "deleted_at" not in {c["name"] for c in inspector.get_columns("carton_orders")}:
            raise RuntimeError("已取消订单删除尚未迁移至 20260929_0126；请先备份数据库并执行迁移")


def ensure_document_tools_schema_ready() -> None:
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" not in names:
            return
        missing = []
        for name in ("document_tool_sources", "document_tool_jobs", "document_tool_artifacts", "document_tool_corrections"):
            if name not in names:
                missing.append(name)
            else:
                columns = {column["name"] for column in inspector.get_columns(name)}
                missing.extend(f"{name}.{column.name}" for column in Base.metadata.tables[name].columns if column.name not in columns)
        if missing:
            raise RuntimeError("文档工具尚未迁移至 20260908_0103_docs；请备份并迁移后启动。缺少：" + ", ".join(missing))


def ensure_module_feedback_schema_ready() -> None:
    """An existing database must be explicitly migrated before feedback starts."""
    from app.models import module_feedback  # noqa: F401
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if not names:
            return
        missing = []
        for name, table in Base.metadata.tables.items():
            if not name.startswith("module_feedback_"):
                continue
            if name not in names:
                missing.append(name)
            else:
                columns = {column["name"] for column in inspector.get_columns(name)}
                missing.extend(name + "." + column.name for column in table.columns if column.name not in columns)
        if missing:
            raise RuntimeError("模块反馈需要迁移至 20261005_0120；请先备份并迁移。缺少：" + ", ".join(missing))


def ensure_identity_schema_ready() -> None:
    """Existing accounts require an explicit additive migration, even with writes off."""
    with engine.connect() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        if "auth_users" not in tables:
            return
        required = {
            "employee_profiles": {"identity_mode", "identity_version", "employment_epoch", "primary_assignment_id", "primary_org_unit_id", "employment_status"},
            "auth_role_binding_metadata": {"assignment_id", "role_version_id", "scope_ceiling_json", "employment_epoch"},
            "auth_user_permission_overrides": {"assignment_id", "lifecycle_policy", "employment_epoch"},
            "auth_access_requests": {"request_type", "lifecycle_state", "revision", "effective_at", "payload_json", "result_json"},
            "auth_registration_requests": {"org_unit_id", "declared_profile_json"},
        }
        missing = [f"{table}.{column}" for table, columns in required.items()
                   for column in columns - ({c["name"] for c in inspector.get_columns(table)} if table in tables else set())]
        missing += sorted({"employee_assignments", "iam_org_units", "iam_org_departments", "iam_role_versions", "iam_delegations", "iam_handover_items", "iam_outbox", "iam_mutation_receipts"} - tables)
        if missing:
            raise RuntimeError("IAM V2 requires migration 20260926_0125 before startup: " + ", ".join(missing))


def ensure_carton_feedback_schema_ready() -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "auth_users" not in tables:
        return
    required = {"carton_feedback", "carton_feedback_replies", "carton_feedback_images", "carton_feature_updates"}
    from app.models import carton_feedback  # noqa: F401
    missing_columns = any({column.name for column in Base.metadata.tables[table].columns}
        - {column["name"] for column in inspector.get_columns(table)} for table in required & tables)
    if required - tables or missing_columns:
        raise RuntimeError("纸箱反馈结构未就绪，请先备份数据库并执行 Alembic upgrade head 再启动应用。")


def ensure_online_documents_schema_ready() -> None:
    if not settings.online_documents_enabled:
        return
    from app.models.online_documents import OnlineDocument, OnlineDocumentRevision, OnlineDocumentEvent, OnlineDocumentFolder, OnlineDocumentPlacement
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        for model in (OnlineDocument, OnlineDocumentRevision, OnlineDocumentEvent, OnlineDocumentFolder, OnlineDocumentPlacement):
            table = model.__table__
            if table.name not in names or set(table.columns.keys()) - {c["name"] for c in inspector.get_columns(table.name)}:
                raise RuntimeError("在线文档需要显式迁移至 20261026_0183（本地合并 0184）；请先备份并迁移。")
        from app.services.online_document_management import verify_evidence_guards
        verify_evidence_guards(connection)


def ensure_collaboration_schema_ready() -> None:
    if not settings.collaboration_enabled:
        return
    from app.models import collaboration  # noqa: F401
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if not names:
            return  # Fresh isolated stores follow the existing bootstrap contract.
        missing = []
        for name, table in Base.metadata.tables.items():
            if not name.startswith(("collab_", "member_")):
                continue
            if name not in names:
                missing.append(name)
            else:
                columns = {c["name"] for c in inspector.get_columns(name)}
                missing.extend(name + "." + c.name for c in table.columns if c.name not in columns)
        if missing:
            raise RuntimeError("成员协作需要显式迁移至 20261010_0156；请先备份并迁移。缺少：" + ", ".join(missing))


def validate_injection_retirement_history(connection, revisions) -> None:
    versions = set(revisions)
    if "20261116_inj_retire" not in versions:
        return
    # The pre-release copy reused this label on 0193. The published copy follows
    # 0195 and therefore guarantees the QC outbox and both 3D retention tables.
    inspector = inspect(connection)
    required = ("qc_dossier_outbox", "three_d_printing_telemetry_ticks", "three_d_printing_retention_cursors")
    if not all(inspector.has_table(name) for name in required):
        raise RuntimeError("Unrecognized injection retirement history. Verify the QC and 3D schemas on a backup before upgrading.")
    has_note = any(column["name"] == "process_note" for column in inspector.get_columns("carton_order_lines"))
    if has_note != bool(versions & {"20261119_0196", "20261119_0197"}):
        raise RuntimeError("Unrecognized injection retirement history. Verify the carton process revision on a backup before upgrading.")


def init_db() -> None:
    if settings.injection_center_store in {"primary", "postgresql"}:
        from app.models import injection_center
    with engine.connect() as connection:
        if settings.injection_center_store == "postgresql":
            injection_center.verify_schema(connection)
        if inspect(connection).has_table("alembic_version"):
            validate_injection_retirement_history(
                connection, connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalars()
            )
    from app.models import (
        indonesia_materials,  # noqa: F401
        collaboration,  # noqa: F401
        assistant,  # noqa: F401
        work_center,  # noqa: F401
        uv_operations,  # noqa: F401
        spray_ops,  # noqa: F401
        document_tools,  # noqa: F401
        online_documents,  # noqa: F401
        auth,  # noqa: F401
        position_review,  # noqa: F401
        carton_mark,  # noqa: F401
        carton_feedback,  # noqa: F401
        carton_procurement,  # noqa: F401
        carton_materials,  # noqa: F401
        fabric_procurement,  # noqa: F401
        fabric_receiving,  # noqa: F401
        fabric_master,  # noqa: F401
        engineering_bom,  # noqa: F401
        material_plan,  # noqa: F401
        material_purchase,  # noqa: F401
        material_handover,  # noqa: F401
        carton_stocktake,  # noqa: F401
        carton_positions,
        carton_master,  # noqa: F401
        carton_customer_assignment,  # noqa: F401
        carton_supplier_settlement,  # noqa: F401
        carton_supplier_portal,  # noqa: F401
        carton_special_requests,  # noqa: F401
        carton_price_review,  # noqa: F401
        customer_order,  # noqa: F401
        customer_order_ledger,  # noqa: F401
        customer_order_prices,  # noqa: F401
        huakang_b_jp,  # noqa: F401
        internal_quote,  # noqa: F401
        module_feedback,  # noqa: F401
        customer_price_settings,  # noqa: F401
        molding_sample,  # noqa: F401
        pricing,  # noqa: F401
        qc_inspection,  # noqa: F401
        raw_material,  # noqa: F401
        three_d_printing,  # noqa: F401
        shipping_mail,  # noqa: F401
    )
    from app.services.auth import seed_auth_defaults
    from app.services.carton_procurement import seed_carton_supplier_defaults
    from app.services.internal_quote_baseline import (
        seed_internal_quote_pricing_baseline_defaults,
    )
    from app.services.molding_sample import seed_molding_sample_defaults
    from app.services.raw_material import seed_raw_material_defaults
    from app.services.three_d_printing import seed_three_d_printing_defaults

    from app.services.work_center.projection import install_projection_hooks
    if not getattr(SessionLocal, "work_center_hooks_installed", False):
        install_projection_hooks(SessionLocal)
        SessionLocal.work_center_hooks_installed = True
    ensure_collaboration_schema_ready()
    ensure_online_documents_schema_ready()
    ensure_module_feedback_schema_ready()
    ensure_work_center_schema_ready()
    ensure_identity_schema_ready()
    ensure_molding_dispatch_schema_ready()
    ensure_internal_quote_customer_schema_ready()
    ensure_internal_quote_baseline_freight_schema_ready()
    ensure_internal_quote_paper_schema_ready()
    ensure_three_d_printing_schema_ready()
    ensure_qc_inspection_schema_ready()
    ensure_carton_mark_library_schema_ready()
    ensure_carton_feedback_schema_ready()
    ensure_carton_stocktake_schema_ready()
    ensure_carton_positions_schema_ready()
    ensure_carton_master_schema_ready()
    ensure_carton_supplier_settlement_schema_ready()
    ensure_carton_supplier_portal_schema_ready()
    ensure_carton_special_schema_ready()
    ensure_carton_price_review_schema_ready()
    ensure_carton_explicit_quantity_schema_ready()
    ensure_carton_customer_po_schema_ready()
    ensure_carton_order_deletion_schema_ready()
    ensure_document_tools_schema_ready()
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if "alembic_version" in names:
            missing = [name for name in Base.metadata.tables if name.startswith("order_ledger_") and name not in names]
            if missing:
                raise RuntimeError("客户订单台账需要迁移至 20260914_0112；请先备份并迁移。缺少：" + ", ".join(missing))
    with engine.connect() as connection:
        inspector = inspect(connection)
        names = set(inspector.get_table_names())
        if settings.spray_ops_enabled and names:
            missing = []
            for name, table in Base.metadata.tables.items():
                if not name.startswith("spray_ops_"):
                    continue
                if name not in names:
                    missing.append(name)
                else:
                    columns = {column["name"] for column in inspector.get_columns(name)}
                    missing.extend(name + "." + column.name for column in table.columns if column.name not in columns)
            if missing:
                raise RuntimeError("喷油模块需要显式迁移至 20260922_0119；禁止自动修改已有业务库。缺少：" + ", ".join(missing))
    with engine.connect() as connection:
        inspector = inspect(connection)
        existing_tables = set(inspector.get_table_names())
        if "internal_quotes" in existing_tables:
            missing = {"internal_quote_families", "internal_quote_alternatives"} - existing_tables
            if missing:
                raise RuntimeError("报价方案与版本需要迁移至 20260924_0119；请先备份并迁移。缺少：" + ", ".join(sorted(missing)))
    Base.metadata.create_all(bind=engine, tables=[table for name, table in Base.metadata.tables.items()
                            # Cutting, engineering and JP intake require explicit migrations.
                            if not name.startswith(("cutting_ops_", "jp_intake_", "engineering_bom_", "material_plan_", "material_purchase_", "qc_dossier_"))
                            and not name.startswith("online_document")
                            and (not name.startswith("injection_center_") or (
                                settings.injection_center_store == "primary" and "auth_users" not in existing_tables
                            ))
                            and (not name.startswith("carton_special_") or "auth_users" not in existing_tables)
                            and (name != "carton_price_reviews" or "auth_users" not in existing_tables)
                            # Existing stores add the reference cache only through canonical 0186.
                            and (name != "carton_material_references" or "auth_users" not in existing_tables)
                            # Managed stores add shipping register tables and mappings through Alembic.
                            and (name not in {"shipping_shipment_confirmations", "shipping_factory_mappings",
                                              "shipping_shipment_exclusions"}
                                 or "alembic_version" not in existing_tables)
                            and not name.startswith("indonesia_material_")
                            and (not name.startswith(("collab_", "member_")) or not existing_tables)
                            # An existing business store upgrades this new domain explicitly.
                            and (not name.startswith("fabric_") or "auth_users" not in existing_tables)
                            and (not name.startswith("warehouse_operations_") or "auth_users" not in existing_tables)
                            and (not name.startswith("material_handover_") or "auth_users" not in existing_tables)
                            and (not name.startswith("position_review") or "auth_users" not in existing_tables)
                            and not name.startswith(("uv_ops_", "nexus_assistant_"))
                            # Existing telemetry stores upgrade explicitly via
                            # 0130; startup must not create unversioned cache tables.
                            and (name not in {"three_d_printing_telemetry_rollups", "three_d_printing_telemetry_rollup_state"}
                                 or "three_d_printing_printer_state_events" not in existing_tables)
                            and (settings.spray_ops_enabled or not name.startswith("spray_ops_"))])
    if "auth_users" not in existing_tables:
        from app.models.carton_special_requests import archive_guard_statements
        from app.models.carton_legacy_guards import continuation_guard_statements
        with engine.begin() as connection:
            # The shared read-only function is also used by PostgreSQL's TRUNCATE guards.
            for statements in (archive_guard_statements, continuation_guard_statements):
                for statement in statements(connection.dialect.name):
                    connection.exec_driver_sql(statement)
    ensure_sqlite_legacy_columns()

    with SessionLocal() as db:
        if settings.spray_ops_enabled:
            from app.services.spray_ops.common import seed_factories
            seed_factories(db)
            db.commit()
        seed_auth_defaults(db)
        seed_carton_supplier_defaults(db)
        seed_internal_quote_pricing_baseline_defaults(db)
        seed_molding_sample_defaults(db)
        seed_raw_material_defaults(db)
        seed_three_d_printing_defaults(db)


def ensure_work_center_schema_ready():
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    required = {"work_center_entries", "work_center_events", "work_center_user_states", "work_center_preferences"}
    if "auth_users" in tables and (not required.issubset(tables) or
        "following" not in {c["name"] for c in inspector.get_columns("work_center_user_states")} or
        ("molding_sample_problems" in tables and "responsibility_revision" not in {c["name"] for c in inspector.get_columns("molding_sample_problems")})):
        raise RuntimeError("事项工作台需要先备份并执行 Alembic 20260928_0126 迁移；不会自动修改旧数据库")
