"""Import, read and withdraw carton schedule and delivery batches."""
from __future__ import annotations

from app.services.carton_sites import CARTON_SITES
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonException, CartonImportBatch, CartonReceipt,
)
from app.schemas.carton_procurement import (
    CartonExceptionOut, CartonImportBatchOut, CartonImportBatchUndoRequest,
)
from app.services.auth import AuthContext
from app.services.carton_procurement_customers import get_active_customer
from app.services.carton_procurement_imports import (
    DELIVERY_IMPORT_PARSER_VERSION, INSPECTION_IMPORT_PARSER_VERSION,
    SCHEDULE_360_FALLBACK_VERSION, SCHEDULE_IMPORT_PARSER_VERSION, parse_carton_import,
)
from app.services.carton_procurement_shared import (
    ALLOWED_IMPORT_SUFFIXES, _new_number, import_byte_limit, require_carton_factory,
)
from app.services.carton_schedule_inspection import PLACED_DATE_EXCEPTION_TITLE
from app.services.carton_schedule_tracking import (
    annotate_changes, customer_key, identity, legacy_identity, normalized, operation_identity,
    tracked,
)


_OLD_ITEM_DUPLICATE_SUGGESTION = "同合同、客户PO和货号存在多行正单，请先确认是重复还是分批需求；不会自动合并"


_SO_DUPLICATE_SUGGESTION = "合同、货号和 SO#/Reference 相同，待人工确认是否重复或分批；核实前暂停标记和下单"


def _project_item_schedule_rows(batch_id: str, summary: dict[str, object]) -> None:
    """Expose independent actions for repeated SO rows without rewriting import evidence."""
    rows = [row for row in summary.get("rows", []) if isinstance(row, dict) and row.get("template") == "unified-item"]
    keys = [identity(row) for row in rows]
    counts = Counter(key for row, key in zip(rows, keys) if key and tracked(row))
    from app.services.carton_procurement_imports import B_SCHEDULE_VERSION
    from app.services.carton_schedule_supplements import legacy_supplement
    effective_po_versions = {SCHEDULE_360_FALLBACK_VERSION, SCHEDULE_IMPORT_PARSER_VERSION, B_SCHEDULE_VERSION,
        "schedule-item-source-customer-po-v8", "schedule-item-360-shipping-fallback-v9",
        "schedule-item-shipping-split-source-v7", "schedule-item-amendment-v6", "schedule-item-effective-po-v5"}
    legacy = summary.get("parser_version") not in effective_po_versions | {"schedule-item-so-identity-v4-complete"}
    before_po_fallback = summary.get("parser_version") not in effective_po_versions
    for row, key in zip(rows, keys):
        duplicate = bool(key and counts[key] > 1)
        row["schedule_batch_id"] = batch_id
        row["schedule_identity_duplicate"] = duplicate
        row["schedule_identity"] = operation_identity(row, batch_id, True) if duplicate else key
        if key and not duplicate and legacy_supplement(row):
            row.update(schedule_change="BASELINE", match_status="MISSING_ORDER",
                       suggestion="原批次未识别补充合同，请在排期汇总核对最新需求和已有采购单")
        legacy_key = legacy_identity(row)
        so_key = key if normalized(row.get("source_reference")) else legacy_key
        row["schedule_identity_aliases"] = sorted({legacy_key, so_key} - {row["schedule_identity"]})
        if legacy or duplicate:
            # Old snapshots used the three-field key. Current audit decisions,
            # remapped per SO, are the only authority for the live mark state.
            row["manual_ordered"] = False
        if legacy and not duplicate and key and row.get("schedule_change") == "REVIEW_REQUIRED":
            # v2 could merge SO rows in either this or the preceding batch.
            row["schedule_change"] = "BASELINE"
            row["legacy_match_stale"] = True
        if legacy and row.get("suggestion") == _OLD_ITEM_DUPLICATE_SUGGESTION:
            if duplicate:
                row["suggestion"] = _SO_DUPLICATE_SUGGESTION
            else:
                # The old P/O# collision was not an SO collision. Matching in a
                # stored preview cannot be rerun without the source workbook.
                row.update(match_status="MISSING_ORDER", schedule_change="BASELINE",
                           suggestion="旧批次曾按 P/O#: 判重；此行 SO 不同，可继续操作。请核对现有订单，重新导入原文件可刷新匹配结果",
                           legacy_match_stale=True)
        if legacy and row.get("source_reference") and row.get("order_id"):
            # v2 could match P/O#: to an unrelated SO. Explicit source links
            # remain available separately through remapped audit evidence.
            for field in ("order_id", "order_no", "order_status", "match_basis", "date_difference"):
                row.pop(field, None)
            if row.get("schedule_section") == "PENDING":
                row.update(match_status="MISSING_ORDER", procurement_state="NEEDS_ORDER",
                           suggestion="旧批次曾按 P/O#: 关联订单；请按 SO 核对现有订单，重新导入原文件可刷新匹配结果",
                           legacy_match_stale=True)
        if before_po_fallback and not row.get("source_reference") and row.get("customer_po") and row.get("order_id"):
            for field in ("order_id", "order_no", "order_status", "match_basis", "date_difference"):
                row.pop(field, None)
            row.update(match_status="MISSING_ORDER", procurement_state="NEEDS_ORDER", legacy_match_stale=True,
                       suggestion="旧批次未按备用 P/O 区分来源，请重新核对原订单或导入原文件刷新匹配")
    if legacy and rows:
        summary["review_count"] = sum(row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required", False) for row in rows)
        summary["matched_count"] = sum(row.get("match_status") == "MATCHED" for row in rows)


def _project_weekly_import_summary(batch_id: str, parse_summary):
    if not isinstance(parse_summary, dict):
        return
    _project_item_schedule_rows(batch_id, parse_summary)
    for row in parse_summary.get("rows", []):
        if isinstance(row, dict) and row.get("match_basis") == "CONTRACT_ITEM_QUANTITY_PACKING":
            for field in ("order_id", "order_no", "order_status"):
                row.pop(field, None)


def _history_sources(db, factory, batch_ids):
    # Business may adopt a warehouse upload without changing its original owner.
    sources = {}
    if batch_ids:
        events = db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.event_type).where(
            CartonAuditEvent.factory_id == factory, CartonAuditEvent.entity_id.in_(batch_ids),
            CartonAuditEvent.event_type.in_(("IMPORT_BATCH_CREATED", "BUSINESS_SCHEDULE_SYNCED"))))
        for identifier, event in events:
            if event == "BUSINESS_SCHEDULE_SYNCED":
                sources[identifier] = "BUSINESS"
            else:
                sources.setdefault(identifier, "WAREHOUSE")
    return sources


def _history_access(batch, raw, actor_id, source):
    from app.services.carton_schedule_display_evidence import source_kind

    if isinstance(raw, dict) and raw.get("warehouse_correction"):
        return "CORRECTION"
    if source == "BUSINESS":
        return "BUSINESS"
    if not isinstance(raw, dict):
        return "UNKNOWN"
    kind = source_kind(raw)
    if kind in ("UPLOADED", "GENERATED"):
        return "BUSINESS"
    # Older customer-order handoffs also recorded the origin in their import
    # profile. Scoped weekly profiles are digests, not JSON.
    profile = batch.import_profile or ""
    if profile and not profile.startswith("schedule-coverage-v1:"):
        try:
            metadata = json.loads(profile)
        except ValueError:
            return "UNKNOWN"
        if not isinstance(metadata, dict):
            return "UNKNOWN"
        if metadata.get("source_system") == "CUSTOMER_ORDER_CENTER":
            return "BUSINESS"
        if metadata.get("source_system"):
            return "UNKNOWN"
    if kind or source != "WAREHOUSE" or not (batch.imported_by or "").strip() or not isinstance(raw.get("rows"), list):
        return "UNKNOWN"
    return "OWN" if batch.imported_by == actor_id else "OTHER"


def require_own_upload(db, user, batch, raw):
    source = _history_sources(db, batch.factory_id, [batch.id]).get(batch.id)
    access = _history_access(batch, raw, user.id, source)
    if access != "OWN":
        raise HTTPException(403, {"BUSINESS": "业务同步的排期不能在仓库撤销",
                                  "CORRECTION": "已审核的单行更正不能整批撤销",
                                  "OTHER": "只能撤销本人在仓库上传的批次",
                                  "UNKNOWN": "无法核实上传来源或上传人，不能撤销"}[access])


def import_batch_out(batch: CartonImportBatch, *, duplicate: bool = False, summary_only: bool = False,
                     history_actor_id: str = "", history_source: str | None = None) -> CartonImportBatchOut:
    try:
        parse_summary = json.loads(batch.parse_summary_json or "{}")
    except (TypeError, json.JSONDecodeError):
        parse_summary = {"message": "历史导入批次的解析摘要无法读取，请重新导入原文件"}
    access = None
    if summary_only and history_actor_id and batch.factory_id in CARTON_SITES and batch.import_type in (
            "WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"):
        access = _history_access(batch, parse_summary, history_actor_id, history_source)
    if batch.import_type == "WEEKLY_SCHEDULE" and isinstance(parse_summary, dict):
        from app.services.carton_schedule_display_evidence import present_batch

        parse_summary = present_batch(parse_summary, rows=not summary_only)
    if summary_only:
        source_engine = parse_summary.get("engine") if isinstance(parse_summary, dict) else None
        raw_source = parse_summary.get("business_source") if isinstance(parse_summary, dict) else None
        if (batch.import_type == "WEEKLY_SCHEDULE" and batch.factory_id in CARTON_SITES
                and batch.status != "REJECTED" and isinstance(parse_summary, dict)):
            from app.services.carton_schedule_supplements import intake_check
            if report := intake_check(parse_summary):
                parse_summary["intake_check"] = report
        keys = {"intake_check", "supplement_report", "sheet_warning_count", "row_count", "matched_count", "issue_count", "reminder_count", "advance_days", "schedule_customer", "review_count", "change_counts", "huakang_b_archive", "huakang_b_archive_count"}
        from app.services.carton_schedule_coverage import compact_coverage
        coverage = compact_coverage(parse_summary.get("schedule_coverage")) if isinstance(parse_summary, dict) else None
        parse_summary = {key: value for key, value in parse_summary.items() if key in keys} if isinstance(parse_summary, dict) else {}
        if (batch.import_type == "WEEKLY_SCHEDULE" and batch.factory_id in ("huakang-a", "huaxing", "huadeng")
                and isinstance(raw_source, dict) and raw_source.get("system") == "CUSTOMER_ORDER_CENTER"
                and not raw_source.get("ledger_line_id")):
            parse_summary["history_access"] = "BUSINESS"
        if (batch.import_type == "WEEKLY_SCHEDULE" and batch.factory_id in CARTON_SITES
                and source_engine == "unified-item-header-mapping" and isinstance(raw_source, dict)
                and raw_source.get("system") == "CUSTOMER_ORDER_CENTER"
                and raw_source.get("source_kind") in {"GENERATED", "UPLOADED"}
                and not raw_source.get("ledger_line_id") and raw_source.get("customer_code")):
            parse_summary["received_candidate"] = True
        if access:
            parse_summary["history_access"] = access
            if (parse_summary.get("huakang_b_archive") and source_engine == "unified-item-header-mapping"):
                parse_summary["engine"] = source_engine
        if coverage: parse_summary["schedule_coverage"] = coverage
        return CartonImportBatchOut.model_validate(batch).model_copy(update={"parse_summary": parse_summary, "detail_loaded": False})
    if batch.import_type == "WEEKLY_SCHEDULE":
        _project_weekly_import_summary(batch.id, parse_summary)
    if batch.import_type == "DELIVERY_NOTE" and parse_summary.get("parser_version") != DELIVERY_IMPORT_PARSER_VERSION:
        parse_summary["material_review_required"] = True
        for row in parse_summary.get("rows", []):
            row.update(match_status="REVIEW_REQUIRED", suggestion="历史预览缺少原始物料校验证据，请重新导入原文件")
            row.pop("order_line_id", None)
        parse_summary["matched_count"] = 0
    return CartonImportBatchOut.model_validate(batch).model_copy(
        update={"parse_summary": parse_summary, "duplicate": duplicate}
    )


def _create_import_exceptions(
    db: Session,
    batch: CartonImportBatch,
    parse_summary: dict[str, object],
    user: AuthContext, *, decisions=None,
) -> int:
    from app.services.carton_procurement import now_text, uuid4

    created = 0
    timestamp = now_text()
    for row in parse_summary.get("rows", []):
        if not isinstance(row, dict):
            continue
        if row.get("supplement_skipped"):
            continue
        match_status = str(row.get("match_status") or "")
        if batch.import_type == "INSPECTION_SCHEDULE":
            reminder_status = str(row.get("reminder_status") or "")
            inspection_exception = {
                "MISSING_ORDER": ("INSPECTION_ORDER_MISSING", "HIGH", "下周查货合同未找到纸箱订单"),
                "AMBIGUOUS": ("INSPECTION_ORDER_AMBIGUOUS", "HIGH", "下周查货合同存在多个候选订单"),
                "INVALID_DATE": ("INSPECTION_DATE_INVALID", "MEDIUM", "查货合同的验货日期无法识别"),
                "OVERDUE": ("INSPECTION_DELIVERY_OVERDUE", "HIGH", "纸箱最迟交货日已逾期"),
                "DUE_SOON": ("INSPECTION_DELIVERY_DUE", "HIGH", "纸箱最迟交货日临近"),
                "UPCOMING": ("INSPECTION_DELIVERY_REMINDER", "MEDIUM", "下周查货纸箱交货提醒"),
            }.get(reminder_status)
            if inspection_exception is None:
                continue
            category, severity, title = inspection_exception
        else:
            if batch.import_type == "WEEKLY_SCHEDULE":
                change = str(row.get("schedule_change") or "")
                section = str(row.get("schedule_section") or "PENDING")
                decision = (decisions or {}).get(row.get("schedule_identity"))
                if decision and decision["batch_id"] == batch.id:
                    if not decision["changes"] or decision["change_batch_id"] != batch.id:
                        continue
                    if "退单" in decision["changes"]:
                        category, severity, title = "SCHEDULE_CANCELLED_AFTER_ORDER", "HIGH", "下单后业务排期退单"
                    elif "数量" in decision["changes"]:
                        category, severity, title = "QUANTITY_MISMATCH", "MEDIUM", "下单后业务排期改量"
                    else:
                        category, severity, title = "SCHEDULE_DATE_MISMATCH", "MEDIUM", PLACED_DATE_EXCEPTION_TITLE
                elif change == "CANCELLED_AFTER_ORDER":
                    category, severity, title = "SCHEDULE_CANCELLED_AFTER_ORDER", "HIGH", "已下单业务订单转入取消单区"
                elif change == "CANCELLED":
                    category, severity, title = "SCHEDULE_CANCELLED", "MEDIUM", "业务订单转入取消单区"
                elif section in {"CANCELLED", "SHIPPED"}:
                    continue
                elif match_status == "REVIEW_REQUIRED":
                    # The business schedule already shows this row-level review
                    # warning; it is not a separate warehouse work item.
                    continue
                elif row.get("manual_ordered") and match_status == "MISSING_ORDER":
                    continue
                elif change == "NEW" and not row.get("manual_ordered") and not row.get("order_id"):
                    category = "SCHEDULE_NEW_ORDER"
                    severity = "MEDIUM"
                    title = "业务排期新增待下单订单" if match_status == "MISSING_ORDER" else "业务排期新增订单待核对"
                else:
                    category = ""
            else:
                category = ""
            if not category:
                if match_status == "MATCHED":
                    continue
                if match_status == "MISSING_ORDER":
                    category = "MISSING_ORDER" if batch.import_type == "WEEKLY_SCHEDULE" else "RECEIPT_UNMATCHED"
                    severity = "MEDIUM" if batch.import_type == "WEEKLY_SCHEDULE" else "HIGH"
                    title = "周排期未找到正式纸箱订单" if batch.import_type == "WEEKLY_SCHEDULE" else "送货明细未找到订单纸品"
                elif match_status == "QUANTITY_MISMATCH":
                    category = "QUANTITY_MISMATCH"
                    severity = "MEDIUM"
                    title = "排期数量与纸箱订单数量不一致"
                elif match_status == "DATE_MISMATCH":
                    category = "SCHEDULE_DATE_MISMATCH"
                    severity = "MEDIUM"
                    title = "业务走货期与纸箱订单客户交期不一致"
                elif match_status == "REVIEW_REQUIRED":
                    category = "RECEIPT_REVIEW_REQUIRED"
                    severity = "MEDIUM"
                    title = "送货明细待人工确认"
                else:
                    category = "AMBIGUOUS_MATCH"
                    severity = "MEDIUM"
                    title = "导入明细存在多个候选订单"
        description = str(row.get("suggestion") or "请人工复核导入内容并关联正式纸箱订单")
        if batch.import_type == "WEEKLY_SCHEDULE" and row.get("template") == "unified-item" and row.get("source_sheet") and row.get("source_row"):
            sheet = str(row["source_sheet"]).replace("\n", " ").replace("\r", " ")
            so = str(row.get("source_reference") or "未填").replace("\n", " ").replace("\r", " ")
            description += f"\n来源：{sheet} · 第 {row['source_row']} 行 · SO：{so}"
        exception = CartonException(
            id=f"CEX-{uuid4().hex}",
            factory_id=batch.factory_id,
            exception_no=_new_number("EX"),
            source_type=batch.import_type,
            source_id=batch.id,
            category=category,
            severity=severity,
            customer_code=str(row.get("customer_code") or ""),
            customer_name=str(row.get("customer_name") or ""),
            contract_no=str(row.get("contract_no") or row.get("reference") or ""),
            item_no=str(row.get("item_no") or ""),
            title=title,
            description=description,
            owner_department=(
                "纸箱部"
                if batch.import_type == "INSPECTION_SCHEDULE"
                else "纸箱下单" if batch.import_type == "WEEKLY_SCHEDULE" else "纸箱仓管"
            ),
            status="OPEN",
            resolution_note="",
            revision=1,
            created_by=user.id,
            created_by_name=user.display_name,
            updated_by=user.id,
            updated_by_name=user.display_name,
            created_at=timestamp,
            updated_at=timestamp,
            resolved_by="",
            resolved_by_name="",
            resolved_at="",
        )
        db.add(exception)
        created += 1
    return created


def _require_delivery_destination(factory_id: str, summary: dict[str, object]) -> None:
    raw_rows = summary.get("rows")
    if not isinstance(raw_rows, list):
        return
    rows = [row for row in raw_rows if isinstance(row, dict) and row.get("template") == "dongkang-delivery"]
    if not rows:
        return
    if len(rows) != len(raw_rows):
        raise HTTPException(422, "供应商送货文件混有未标识送货厂区的明细，请按厂区分别导出后导入")
    destinations = {str(row.get("destination_factory_id") or "") for row in rows}
    if len(destinations) != 1 or "" in destinations:
        raise HTTPException(422, "供应商送货文件包含多个或无法识别的送货厂区，请按厂区分别导出后导入")
    destination = destinations.pop()
    if destination != factory_id:
        raise HTTPException(409, detail={
            "code": "DELIVERY_FACTORY_MISMATCH",
            "factory_id": destination,
            "message": f"该送货单属于 {destination}，请在对应厂区导入；当前厂区未保存导入批次",
        })


def create_import_batch(
    db: Session,
    factory_id: str,
    import_type: str,
    upload: UploadFile,
    content: bytes,
    user: AuthContext,
    import_profile: dict[str, object] | None = None,
    *, parsed_source: dict | None = None, authorize_import=None, multi_customer_slice=False, on_accepted=None,
) -> CartonImportBatchOut:
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, _schedule_order_links, business_now, now_text, uuid4,
        weekly_schedule_parser_version,
    )
    from app.services.carton_schedule_order_actions import schedule_order_marks

    factory_id = require_carton_factory(factory_id)
    filename = Path(upload.filename or "未命名文件").name
    suffix = Path(filename).suffix.lower()
    # Only the server's pre-parsed, transaction-scoped ledger change is JSON.
    ledger_delta = (import_type == "WEEKLY_SCHEDULE" and multi_customer_slice and suffix == ".json"
                    and authorize_import and parsed_source and ((parsed_source.get("business_source") or {}).get("ledger_line_id")
                    or parsed_source.get("warehouse_correction")))
    if not ledger_delta and suffix not in ALLOWED_IMPORT_SUFFIXES:
        raise HTTPException(status_code=422, detail="仅支持 Excel、PDF、PNG、JPG 或 HEIC 文件")
    if not content:
        raise HTTPException(status_code=422, detail="导入文件不能为空")
    byte_limit = import_byte_limit(import_type)
    if len(content) > byte_limit:
        raise HTTPException(status_code=413, detail=f"导入文件不能超过 {byte_limit // (1024 * 1024)} MB")
    if parsed_source is None:
        from app.services.carton_procurement_imports import parse_carton_file
        parsed_source = parse_carton_file(import_type, filename, content, factory_id)
    if parsed_source.get("huakang_b_format") and not (factory_id == "huakang-b" and multi_customer_slice):
        raise HTTPException(422, "华康 B 多客排期请先预览客户归属，再按客户确认导入")
    if import_type == "WEEKLY_SCHEDULE":
        from app.services import carton_schedule_coverage as coverage
        # Internal integrations may supply a narrower source-domain authority.
        # HTTP import routes never accept this callback from request data.
        user = (authorize_import or coverage.locked_import_actor)(
            db, user, factory_id, str((import_profile or {}).get("customer_code") or ""))
    elif import_type == "INSPECTION_SCHEDULE":
        _lock_receipt_factory(db, factory_id)
    sha256 = hashlib.sha256(content).hexdigest()
    effective_profile = dict(import_profile or {})
    if import_type == "WEEKLY_SCHEDULE":
        effective_profile = coverage.normalize_scope(effective_profile)
        customer_code = str(effective_profile.get("customer_code") or "").strip()
        if not customer_code:
            raise HTTPException(422, "请选择当前厂区基础资料中的排期客户")
        customer = get_active_customer(db, factory_id, customer_code)
        from app.services.carton_business_customers import source_code
        business_customer_code = source_code(db, factory_id, customer.id)
        effective_profile.update(customer_code=customer.customer_code)
        # Keep old manual-import replay keys unchanged. The source code is a
        # server-derived parsing option; only the existing business handoff
        # profile has historically included it in the durable identity.
        if effective_profile.get("source_system") == "CUSTOMER_ORDER_CENTER":
            effective_profile["business_customer_code"] = business_customer_code
        else:
            effective_profile.pop("business_customer_code", None)
    effective_profile["matching_version"] = "item-so-v2" if import_type == "WEEKLY_SCHEDULE" else "customer-po-v1"
    if import_type == "DELIVERY_NOTE":
        effective_profile["parser_version"] = DELIVERY_IMPORT_PARSER_VERSION
    elif import_type == "WEEKLY_SCHEDULE":
        effective_profile["parser_version"] = weekly_schedule_parser_version(parsed_source, {
            "customer_code": customer.customer_code, "customer_name": customer.customer_name,
            "business_customer_code": business_customer_code,
        })
    elif import_type == "INSPECTION_SCHEDULE":
        effective_profile["parser_version"] = INSPECTION_IMPORT_PARSER_VERSION
    identity_profile = dict(effective_profile)
    reimported_from_batch_id = None
    while True:
        profile_text = coverage.profile_identity(identity_profile) if import_type == "WEEKLY_SCHEDULE" else json.dumps(identity_profile, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        existing = db.scalar(
            select(CartonImportBatch).where(
                CartonImportBatch.factory_id == factory_id,
                CartonImportBatch.import_type == import_type,
                CartonImportBatch.source_sha256 == sha256,
                CartonImportBatch.import_profile == profile_text,
            )
        )
        if existing is None:
            break
        if existing.status == "REJECTED" and import_type in {"WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}:
            # Keep withdrawn evidence immutable. Each new incarnation links to
            # its predecessor within the existing fingerprint/profile unique
            # key; the factory lock makes retries reuse the active incarnation.
            reimported_from_batch_id = existing.id
            identity_profile["reimport_of"] = existing.id
            continue
        if import_type == "DELIVERY_NOTE":
            _require_delivery_destination(factory_id, json.loads(existing.parse_summary_json))
        result = import_batch_out(existing, duplicate=True)
        if multi_customer_slice:
            return result
        if import_type == "WEEKLY_SCHEDULE":
            from app.services.carton_schedule_original import archive
            from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
            archive(db, factory_id, customer_code, filename, sha256, content)
            if on_accepted:
                on_accepted(db, user, existing.id, customer_code)
            db.commit()
            return refresh_snapshot_matches(db, coverage.decorate(db, result))
        return result
    if import_type == "WEEKLY_SCHEDULE":
        coverage.require_current_version(db, factory_id, effective_profile)
    parse_options = dict(effective_profile)
    parse_options["reference_date"] = business_now().date().isoformat()
    if import_type == "WEEKLY_SCHEDULE":
        parse_options["customer_name"] = customer.customer_name
        parse_options["business_customer_code"] = business_customer_code
        parse_options["schedule_order_links"] = _schedule_order_links(db, factory_id)
    parse_summary = parse_carton_import(
        db,
        factory_id,
        import_type,
        filename,
        content,
        options=parse_options,
        parsed_source=parsed_source,
    )
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_authority import protect_sales
        protect_sales(db, factory_id, parse_summary, customer_code)
    if import_type == "WEEKLY_SCHEDULE" and any(
        isinstance(row, dict) and row.get("template") == "unified-item"
        for row in parse_summary.get("rows", [])
    ):
        rows = [row for row in parse_summary["rows"] if isinstance(row, dict)]
        customers = {customer_key(row) for row in rows if customer_key(row)}
        previous = _previous_schedule_by_customer(db, factory_id, customers)
        marks = {key for key, detail in schedule_order_marks(db, factory_id).items() if detail["marked"]}
        from app.services.carton_ledger_corrections import link_reupload
        link_reupload(db, factory_id, parse_summary, rows, previous)
        annotate_changes(rows, previous, marks)
        parse_summary["change_counts"] = dict(Counter(row["schedule_change"] for row in rows))
        parse_summary["issue_count"] = sum(
            (row.get("schedule_section") == "PENDING" and row.get("match_status") != "MATCHED"
             and not (row.get("manual_ordered") and row.get("match_status") == "MISSING_ORDER"))
            or row.get("schedule_change") in {"CANCELLED", "CANCELLED_AFTER_ORDER"}
            for row in rows
        )
    if import_type == "DELIVERY_NOTE":
        _require_delivery_destination(factory_id, parse_summary)
    if reimported_from_batch_id:
        parse_summary["reimported_from_batch_id"] = reimported_from_batch_id
    batch_id = f"CIB-{uuid4().hex}"
    if import_type == "WEEKLY_SCHEDULE":
        _project_item_schedule_rows(batch_id, parse_summary)
        coverage.attach(db, factory_id, batch_id, parse_summary, effective_profile)
        if not multi_customer_slice:
            from app.services.carton_schedule_original import archive
            archive(db, factory_id, customer_code, filename, sha256, content)
    batch = CartonImportBatch(
        id=batch_id,
        factory_id=factory_id,
        import_type=import_type,
        original_filename=filename,
        source_sha256=sha256,
        import_profile=profile_text,
        content_type=upload.content_type or "",
        source_size_bytes=len(content),
        status="REQUIRES_REVIEW",
        parse_summary_json=json.dumps(parse_summary, ensure_ascii=False, default=str),
        imported_by=user.id,
        imported_by_name=user.display_name,
        created_at=now_text(),
    )
    db.add(batch)
    event = _audit(
        db,
        user,
        factory_id,
        "IMPORT_BATCH_CREATED",
        "carton_import_batch",
        batch.id,
        {
            "import_type": import_type,
            "filename": filename,
            "sha256": sha256,
            "row_count": parse_summary.get("row_count", 0),
            "matched_count": parse_summary.get("matched_count", 0),
            **({"reimported_from_batch_id": reimported_from_batch_id} if reimported_from_batch_id else {}),
        },
    )
    decisions = {}
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_decisions import import_decisions
        db.flush()
        decisions = import_decisions(db, batch, parse_summary.get("rows", []), user)
    exception_count = _create_import_exceptions(db, batch, parse_summary, user, decisions=decisions)
    event.detail_json = json.dumps(dict(json.loads(event.detail_json), exception_count=exception_count), ensure_ascii=False)
    if multi_customer_slice:
        db.flush()
        return import_batch_out(batch, summary_only=True)
    if on_accepted:
        on_accepted(db, user, batch.id, customer_code)
    db.commit()
    db.refresh(batch)
    result = import_batch_out(batch)
    if import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
        return refresh_snapshot_matches(db, coverage.decorate(db, result))
    return result


def _previous_schedule_by_customer(
    db: Session, factory_id: str, customers: set[str], *, include_untracked=False,
) -> dict[str, list[dict[str, object]]]:
    from app.services.carton_schedule_business_evidence import template_example

    previous: dict[str, list[dict[str, object]]] = {}
    seen: dict[str, set[str]] = defaultdict(set)
    if not customers:
        return previous
    batches = db.scalars(select(CartonImportBatch).join(
        CartonAuditEvent,
        (CartonAuditEvent.factory_id == CartonImportBatch.factory_id)
        & (CartonAuditEvent.entity_id == CartonImportBatch.id)
        & (CartonAuditEvent.entity_type == "carton_import_batch")
        & (CartonAuditEvent.event_type == "IMPORT_BATCH_CREATED"),
    ).where(
        CartonImportBatch.factory_id == factory_id,
        CartonImportBatch.import_type == "WEEKLY_SCHEDULE",
        CartonImportBatch.status != "REJECTED",
    ).order_by(CartonAuditEvent.sequence.desc())).all()
    for batch in batches:
        try:
            summary = json.loads(batch.parse_summary_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        rows = summary.get("rows", []) if isinstance(summary, dict) else []
        if not isinstance(rows, list):
            continue
        grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
        for row in rows:
            if isinstance(row, dict) and row.get("schedule_section") and not row.get("supplement_skipped"):
                grouped[customer_key(row)].append(row)
        for customer in customers:
            source_rows = grouped.get(customer, [])
            if not source_rows:
                continue
            destination = previous.setdefault(customer, [])
            by_identity: dict[str, list[dict[str, object]]] = defaultdict(list)
            for row in source_rows:
                key = identity(row)
                if key and (not template_example(row) if include_untracked else tracked(row)):
                    by_identity[key].append(row)
            for key, matching_rows in by_identity.items():
                if key not in seen[customer]:
                    # A direct business upload from before row-level ledger links
                    # existed still owns its exact, unambiguous demand.
                    from app.services.carton_schedule_display_evidence import source_kind, summary_object
                    provenance = {}
                    if (factory_id == "huakang-b" and len(matching_rows) == 1 and summary.get("huakang_b_format")
                            and source_kind(summary) in {"GENERATED", "UPLOADED"}):
                        provenance["_business_customer"] = summary_object(summary, "schedule_customer").get("customer_code")
                    destination.extend({**row, "_batch_id": batch.id, **provenance} for row in matching_rows)
                    seen[customer].add(key)
    return previous


def get_import_batch(
    db: Session,
    factory_id: str,
    batch_id: str,
) -> CartonImportBatchOut:
    factory_id = require_carton_factory(factory_id)
    from copy import deepcopy
    from app.services.carton_schedule_coverage import decorate
    from app.services.carton_schedule_quantity_matching import refresh_snapshot_matches
    from app.services.carton_schedule_read import schedule_read

    with schedule_read(db, factory_id) as scope:
        batch = scope.batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="导入批次不存在")
        if batch.import_type == "WEEKLY_SCHEDULE":
            # Only the response batch needs mutable rows for live overlays.
            from app.services.carton_schedule_display_evidence import present_batch

            result = CartonImportBatchOut.model_validate(batch).model_copy(
                update={"parse_summary": present_batch(deepcopy(scope.projection(batch)), rows=True)}
            )
        else:
            result = import_batch_out(batch)
        return refresh_snapshot_matches(db, decorate(db, result))


def undo_schedule_import(db: Session, batch_id: str, payload: CartonImportBatchUndoRequest, user: AuthContext) -> CartonImportBatchOut:
    from app.services.carton_procurement import _audit

    factory_id = require_carton_factory(payload.factory_id)
    batch = db.get(CartonImportBatch, batch_id)
    if batch is None or batch.factory_id != factory_id:
        raise HTTPException(404, "导入批次不存在")
    if batch.import_type == "WEEKLY_SCHEDULE":
        from app.services.carton_schedule_withdraw import withdraw

        return withdraw(db, batch_id, payload, user)
    from app.services import carton_schedule_coverage as coverage

    user = coverage.locked_import_actor(db, user, factory_id)
    if batch.import_type != "INSPECTION_SCHEDULE":
        raise HTTPException(409, "仅周排期核对和查货提醒可以整批撤销")
    if factory_id in CARTON_SITES:
        db.refresh(batch)
        require_own_upload(db, user, batch, coverage.summary(batch))
    if batch.status == "REJECTED":
        raise HTTPException(409, "该导入批次已撤销，不能重复撤销")
    exceptions = list(db.scalars(select(CartonException).where(
        CartonException.factory_id == factory_id,
        CartonException.source_type == batch.import_type,
        CartonException.source_id == batch.id,
    )).all())
    summary = import_batch_out(batch).parse_summary
    _audit(db, user, factory_id, "SCHEDULE_IMPORT_UNDONE", "carton_import_batch", batch.id, {
        "batch_id": batch.id, "filename": batch.original_filename, "sha256": batch.source_sha256,
        "import_type": batch.import_type, "row_count": summary.get("row_count", len(summary.get("rows", []))),
        "exception_count": len(exceptions), "reason": payload.reason,
        "batch": import_batch_out(batch).model_dump(mode="json"),
        "exceptions": [CartonExceptionOut.model_validate(item).model_dump(mode="json") for item in exceptions],
    })
    reject_schedule_batch(batch, exceptions, user, payload.reason)
    db.commit()
    db.refresh(batch)
    return import_batch_out(batch)


def reject_schedule_batch(batch, exceptions, user, reason):
    from app.services.carton_procurement import now_text

    timestamp = now_text()
    batch.status = "REJECTED"
    for item in exceptions:
        item.status = "CLOSED"
        item.revision += 1
        item.updated_by = item.resolved_by = user.id
        item.updated_by_name = item.resolved_by_name = user.display_name
        item.updated_at = item.resolved_at = timestamp
        item.resolution_note = f"整批撤销：{reason}"


def _active_import_exception():
    return ~select(CartonImportBatch.id).where(
        CartonImportBatch.id == CartonException.source_id,
        CartonImportBatch.factory_id == CartonException.factory_id,
        CartonImportBatch.import_type == CartonException.source_type,
        CartonImportBatch.import_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
        CartonImportBatch.status == "REJECTED",
    ).exists()


# Two pre-launch weekly uploads. Never classify a replacement by filename or age.
# The indexed timestamp narrows the lookup, the digest pins the exact batch and file.
_HKB_TRIAL_IMPORTS = {
    "2026-09-30T10:47:55+08:00": {"6103f9a67d8212af253f761dc7182baee5debe6de26170a26685bf51ed796316"},
    "2026-10-07T11:21:24+08:00": {"7108a7bcc189515a8a9e9f8ead2ee97a77a82e8242323e8ff72caf0d63193768"},
}


def trial_schedule_ids(db: Session, factory_id: str) -> set[str]:
    if factory_id != "huakang-b":
        return set()
    batch = CartonImportBatch
    candidates = db.execute(select(batch.id, batch.source_sha256, batch.created_at).where(
        batch.factory_id == factory_id, batch.import_type == "WEEKLY_SCHEDULE",
        batch.created_at.in_(tuple(_HKB_TRIAL_IMPORTS)),
    ))
    return {
        bid for bid, checksum, stamp in candidates
        if hashlib.sha256(f"{bid}:{checksum}:{stamp}".encode()).hexdigest() in _HKB_TRIAL_IMPORTS[stamp]
    }


def _visible_exception(trial_ids):
    # Resolved history remains available. Retire just the pending missing-order notices.
    visible = and_(
        _active_import_exception(),
        ~and_(
            CartonException.source_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
            CartonException.category == "SCHEDULE_REVIEW_REQUIRED",
        ),
    )
    if trial_ids:
        visible &= ~and_(
            CartonException.factory_id == "huakang-b",
            CartonException.source_type == "WEEKLY_SCHEDULE",
            CartonException.category == "MISSING_ORDER",
            CartonException.status.in_(("OPEN", "IN_PROGRESS")),
            CartonException.source_id.in_(trial_ids),
        )
    return visible


def delete_unmatched_delivery_import(
    db: Session,
    factory_id: str,
    batch_id: str,
    user: AuthContext,
) -> None:
    from app.services.carton_procurement import _audit

    factory_id = require_carton_factory(factory_id)
    batch = db.scalar(
        select(CartonImportBatch)
        .where(
            CartonImportBatch.id == batch_id,
            CartonImportBatch.factory_id == factory_id,
        )
        .with_for_update()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    if batch.import_type != "DELIVERY_NOTE":
        raise HTTPException(status_code=409, detail="只有送货单导入批次可以在收料平台删除")
    if batch.status != "REQUIRES_REVIEW":
        raise HTTPException(status_code=409, detail="已确认或已拒绝的送货单导入批次不能删除")

    receipt_count = db.scalar(
        select(func.count(CartonReceipt.id)).where(
            CartonReceipt.factory_id == factory_id,
            CartonReceipt.import_batch_id == batch.id,
        )
    ) or 0
    if receipt_count:
        raise HTTPException(status_code=409, detail="该导入批次已经生成收料单，不能删除")

    parse_summary = import_batch_out(batch).parse_summary
    rows = parse_summary.get("rows", [])
    matched_count = sum(
        1
        for row in rows
        if isinstance(row, dict) and row.get("match_status") == "MATCHED"
    )
    try:
        matched_count = max(matched_count, int(parse_summary.get("matched_count", 0) or 0))
    except (TypeError, ValueError):
        pass
    if matched_count:
        raise HTTPException(status_code=409, detail="该送货单已有明细匹配正式订单，不能删除")

    exceptions = list(
        db.scalars(
            select(CartonException).where(
                CartonException.factory_id == factory_id,
                CartonException.source_type == "DELIVERY_NOTE",
                CartonException.source_id == batch.id,
            )
        ).all()
    )
    _audit(
        db,
        user,
        factory_id,
        "UNMATCHED_DELIVERY_IMPORT_DELETED",
        "carton_import_batch",
        batch.id,
        {
            "filename": batch.original_filename,
            "sha256": batch.source_sha256,
            "row_count": parse_summary.get("row_count", 0),
            "exception_count": len(exceptions),
        },
    )
    for exception in exceptions:
        db.delete(exception)
    db.delete(batch)
    db.commit()


def get_latest_import_batch(
    db: Session,
    factory_id: str,
    import_type: str,
) -> CartonImportBatchOut | None:
    batch = db.scalar(
        select(CartonImportBatch)
        .where(
            CartonImportBatch.factory_id == require_carton_factory(factory_id),
            CartonImportBatch.import_type == import_type,
        )
        .order_by(CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
        .limit(1)
    )
    return import_batch_out(batch) if batch is not None else None


def _import_summary_json(db: Session):
    from sqlalchemy import JSON, case, cast, type_coerce

    raw = CartonImportBatch.parse_summary_json
    if db.bind.dialect.name == "sqlite":
        return type_coerce(case((func.json_valid(raw), raw), else_="{}"), JSON)
    return cast(case((func.pg_input_is_valid(raw, "json"), raw), else_="{}"), JSON)


def import_customer_options(db: Session, factory_id: str):
    customer = _import_summary_json(db)["schedule_customer"]
    code, name = customer["customer_code"].as_string(), customer["customer_name"].as_string()
    query = select(code, name, func.max(CartonImportBatch.created_at)).where(
        CartonImportBatch.factory_id == factory_id,
        CartonImportBatch.import_type.in_(("WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")),
    ).group_by(code, name).order_by(func.max(CartonImportBatch.created_at).desc(), code, name)
    options = {}
    for code_value, name_value, _ in db.execute(query):
        if code_value:
            code_value = str(code_value)
            options.setdefault(code_value, str(name_value or code_value))
    return [{"code": code_value, "label": label} for code_value, label in options.items()]


def list_import_batches(
    db: Session,
    factory_id: str,
    *,
    import_type: str = "",
    import_types: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 50,
    offset: int = 0,
    summary_only: bool = False,
    search: str = "",
    customer_code: str = "",
    history_actor_id: str = "",
) -> tuple[int, list[CartonImportBatchOut]]:
    factory_id = require_carton_factory(factory_id)
    allowed_types = {"DELIVERY_NOTE", "WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"}
    if import_type and import_type not in allowed_types:
        raise HTTPException(status_code=422, detail="导入批次类型无效")
    requested_types = [value.strip() for value in import_types.split(",") if value.strip()]
    if any(value not in allowed_types for value in requested_types):
        raise HTTPException(status_code=422, detail="导入批次类型无效")
    if status not in {"", "ACTIVE", "REJECTED"}:
        raise HTTPException(status_code=422, detail="导入批次状态无效")
    for value in (date_from, date_to):
        if value and (len(value) != 10 or value[4] != "-" or value[7] != "-"
                      or not (value[:4] + value[5:7] + value[8:]).isdigit()):
            raise HTTPException(status_code=422, detail="导入批次日期须为 YYYY-MM-DD")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="导入批次日期范围无效")
    query = select(CartonImportBatch).where(CartonImportBatch.factory_id == factory_id)
    if requested_types:
        query = query.where(CartonImportBatch.import_type.in_(requested_types))
    elif import_type:
        query = query.where(CartonImportBatch.import_type == import_type)
    if status == "REJECTED":
        query = query.where(CartonImportBatch.status == "REJECTED")
    elif status == "ACTIVE":
        query = query.where(CartonImportBatch.status != "REJECTED")
    if date_from:
        query = query.where(func.substr(CartonImportBatch.created_at, 1, 10) >= date_from)
    if date_to:
        query = query.where(func.substr(CartonImportBatch.created_at, 1, 10) <= date_to)
    if search:
        from app.services.carton_query import literal_pattern
        pattern = literal_pattern(search)
        query = query.where(or_(CartonImportBatch.original_filename.ilike(pattern, escape="!"),
                               CartonImportBatch.created_at.ilike(pattern, escape="!")))
    if customer_code:
        from app.services.carton_schedule_read import filter_import_customer

        customer = _import_summary_json(db)["schedule_customer"]["customer_code"].as_string()
        query = filter_import_customer(db, query, factory_id, customer, customer_code)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    weekly_only = requested_types == ["WEEKLY_SCHEDULE"] or (not requested_types and import_type == "WEEKLY_SCHEDULE")
    if weekly_only:
        query = query.outerjoin(CartonAuditEvent,
            (CartonAuditEvent.factory_id == CartonImportBatch.factory_id)
            & (CartonAuditEvent.entity_id == CartonImportBatch.id)
            & (CartonAuditEvent.entity_type == "carton_import_batch")
            & (CartonAuditEvent.event_type == "IMPORT_BATCH_CREATED"))
        query = query.order_by(CartonAuditEvent.sequence.desc().nulls_last(), CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
    else:
        query = query.order_by(CartonImportBatch.created_at.desc(), CartonImportBatch.id.desc())
    rows = list(
        db.scalars(
            query.limit(limit).offset(offset)
        ).all()
    )
    sources = {}
    if summary_only and history_actor_id and factory_id in CARTON_SITES:
        sources = _history_sources(db, factory_id, [row.id for row in rows if row.import_type in (
            "WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE")])
    results = [import_batch_out(row, summary_only=summary_only, history_actor_id=history_actor_id,
                                history_source=sources.get(row.id)) for row in rows]
    if not summary_only and any(result.import_type == "WEEKLY_SCHEDULE" and any(
            isinstance(row, dict) and row.get("match_basis") == "CONTRACT_ITEM_QUANTITY_PACKING"
            for row in result.parse_summary.get("rows", [])) for result in results):
        from app.services.carton_schedule_quantity_matching import read_matches, refresh_snapshot_matches
        current_matches = read_matches(db, factory_id)
        results = [refresh_snapshot_matches(db, result, matches=current_matches) for result in results]
    return int(total), results
