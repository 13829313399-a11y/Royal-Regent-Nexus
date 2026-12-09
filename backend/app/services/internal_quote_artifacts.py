from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.models.internal_quote import (
    InternalQuote,
    InternalQuoteAlternative,
    InternalQuoteArtifactHandoff,
    InternalQuoteAttachment,
    InternalQuoteExportFile,
    InternalQuoteImportBatch,
    InternalQuoteReferenceSet,
    InternalQuoteSection,
)
from app.schemas.internal_quote import (
    InternalQuoteAttachmentOut,
    InternalQuoteAttachmentContentPreviewOut,
    InternalQuoteAttachmentPreviewSheetOut,
    InternalQuoteExportFileOut,
    InternalQuoteImportConfirmOut,
    InternalQuoteImportConfirmRequest,
    InternalQuotePaintingSourcePreview,
    InternalQuoteImportPreviewOut,
)
from app.services.auth import AuthContext, has_permission_in_scope, now_text
from app.services.internal_quote import (
    quote_write,
    list_quote_batch_products,
    MUTABLE_SECTION_STATUSES,
    SECTION_DEPARTMENTS,
    _add_audit,
    _add_revision,
    _calculate_and_apply,
    _caixing_customer,
    _apply_uncalculated_state,
    _check_revision,
    _cost_context,
    _derive_quote_status,
    _downstream_dependency_hashes,
    _ensure_active,
    _ensure_section_participates,
    _get_quote,
    _get_section,
    _invalidate_downstream_dependencies,
    _invalidate_final_release,
    _json_object,
    _rr2_cost_summary,
    _section_out,
    ensure_quote_formula_current,
    ensure_molding_projection_current,
    ensure_current_molding_pricing,
    ensure_quote_permission,
    ensure_quote_read,
    ensure_section_permission,
)
from app.services.internal_quote_document import document_products, document_versions
from app.services.internal_quote_calculator import CalculationInputError, canonical_json, content_hash
from app.services.internal_quote_excel import (
    ENGINEERING_WORKBOOK_TEMPLATE_VERSION,
    P3_TEMPLATE_VERSION,
    P4_TEMPLATE_VERSION,
    WORKBOOK_LAYOUT_VERSION,
    build_internal_quote_engineering_workbook,
    engineering_electronic_options,
    build_internal_quote_workbook,
)
from app.services.internal_quote_components import (
    COMPONENT_IMAGE_PREFIX, quote_components, component_image_department,
    import_assignment_rows, apply_import_assignments,
)


from app.services.internal_quote_import import IMPORT_TYPE_DEPARTMENTS, MAX_ATTACHMENT_SIZE, PaintingStyleInputError, parse_internal_quote_workbook
from app.services.internal_quote_prefill import reuse_huadeng_import_identities


MAX_IMPORT_SIZE = 15 * 1024 * 1024
IMPORT_EXTENSIONS = {".xlsx", ".xlsm"}
ATTACHMENT_CONTENT_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
OOXML_EXTENSIONS = {".xlsx", ".xlsm", ".docx"}
OLE_EXTENSIONS = {".xls", ".doc"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
EXPORT_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_FILE_NAME_VERSION = "quote-product-date-v1"
IMPORT_LIST_FIELDS = {
    "mold": ("molds",),
    "hardware": ("materials",),
    "auxiliary": ("materials",),
    "electronic": ("components",),
    "molding": ("injection_lines", "blow_lines"),
    "painting": ("rows",),
    "slush": ("lines",),
    "sewing": ("groups",),
    "hair": ("lines",),
    "assembly": ("groups",),
}
IMPORT_BATCH_FIELD = "import_batch_id"


@dataclass(frozen=True)
class EngineeringWorkbookDownload:
    file_name: str
    content_type: str
    content: bytes
    sha256: str
    template_version: str


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def safe_file_name(value: str) -> str:
    normalized = (value or "").replace("\\", "/")
    name = Path(normalized).name.strip()
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="文件名无效")
    return name[:255]


def internal_quote_export_file_name(
    quote: InternalQuote,
    exported_at: str,
) -> str:
    """Build the user-facing XLSX name from quote number, product and export date."""

    def clean_component(value: object, fallback: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(value or ""))
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
        return cleaned or fallback

    quote_no = clean_component(quote.quote_no, "未编号报价")
    product_name = clean_component(quote.product_name, "未命名产品")
    date_match = re.match(r"\d{4}-\d{2}-\d{2}", str(exported_at or ""))
    export_date = date_match.group(0) if date_match else "未注明日期"
    suffix = f"_{export_date}.xlsx"
    stem = f"{quote_no}_{product_name}"
    if quote.module_version == "v4":
        stem += "_" + clean_component(quote.version_label, "V1")
    stem = stem[: 255 - len(suffix)].rstrip(" ._")
    return safe_file_name(f"{stem}{suffix}")


def _validate_file_size(content: bytes, limit: int, label: str) -> None:
    if not content:
        raise HTTPException(status_code=400, detail=f"{label}为空")
    if len(content) > limit:
        raise HTTPException(status_code=413, detail=f"{label}超过 {limit // 1024 // 1024}MB 限制")


def _validate_import_file(file_name: str, content: bytes, *, import_type: str) -> None:
    extension = Path(file_name).suffix.lower()
    is_legacy_xls = import_type in {"hair", "sewing"} and extension == ".xls"
    if extension not in IMPORT_EXTENSIONS and not is_legacy_xls:
        raise HTTPException(status_code=400, detail="导入仅支持 .xlsx/.xlsm；旧 .xls 请先另存为 xlsx")
    _validate_file_size(content, MAX_IMPORT_SIZE, "Excel 文件")
    signature = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" if is_legacy_xls else b"PK"
    if not content.startswith(signature):
        raise HTTPException(status_code=400, detail="Excel 文件头无效")


def _validate_attachment(file_name: str, content: bytes) -> tuple[str, str]:
    extension = Path(file_name).suffix.lower()
    if extension not in ATTACHMENT_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="附件格式不在允许的 Excel/PDF/Word/图片白名单内")
    _validate_file_size(content, MAX_ATTACHMENT_SIZE, "附件")
    valid = True
    if extension in OOXML_EXTENSIONS:
        valid = content.startswith(b"PK")
    elif extension in OLE_EXTENSIONS:
        valid = content.startswith(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1")
    elif extension == ".pdf":
        valid = content.startswith(b"%PDF-")
    elif extension == ".png":
        valid = content.startswith(b"\x89PNG\r\n\x1a\n")
    elif extension in {".jpg", ".jpeg"}:
        valid = content.startswith(b"\xff\xd8\xff")
    elif extension == ".webp":
        valid = len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    if not valid:
        raise HTTPException(status_code=400, detail="附件真实文件头与扩展名不匹配")
    return extension, ATTACHMENT_CONTENT_TYPES[extension]


def _painting_source_query(db: Session, quote: InternalQuote):
    batch, source = InternalQuoteImportBatch, InternalQuote
    scope = source.id.in_([member.id for member in document_versions(db, quote)])
    archived_versions = select(InternalQuoteAlternative.quote_id).where(InternalQuoteAlternative.archived.is_(True))
    return select(batch).join(source, source.id == batch.quote_id).where(
        scope, source.factory_id == quote.factory_id, source.workshop_code == quote.workshop_code,
        source.status != "archived", ~source.id.in_(archived_versions), batch.factory_id == quote.factory_id, batch.import_type == "painting",
        batch.preview_schema_version == "painting-series-v1",
    )


def list_painting_sources(db: Session, quote_id: str, user: AuthContext):
    quote = _get_quote(db, quote_id)
    ensure_section_permission(db, user, quote.factory_id, "painting", "edit")
    _ensure_active(quote)
    _ensure_section_participates(_get_section(db, quote.id, "painting"))
    batch = InternalQuoteImportBatch
    # Do not load file bytes or stored previews just to populate the file picker.
    query = _painting_source_query(db, quote).where(batch.status == "confirmed").with_only_columns(
        batch.id, batch.source_file_name, batch.source_sha256, InternalQuote.product_name,
    ).order_by(batch.confirmed_at.desc(), batch.id.desc())
    sources = {}
    for row in db.execute(query):
        sources.setdefault(row.source_sha256, {"batch_id": row.id, "file_name": row.source_file_name,
                                              "product_name": row.product_name})
    return list(sources.values())


@quote_write
def preview_painting_source(db: Session, quote_id: str, source_id: str, payload: InternalQuotePaintingSourcePreview,
                            user: AuthContext, request: Request):
    quote = _get_quote(db, quote_id)
    ensure_section_permission(db, user, quote.factory_id, "painting", "edit")
    _ensure_section_participates(_get_section(db, quote.id, "painting"))
    batch = db.scalar(_painting_source_query(db, quote).where(InternalQuoteImportBatch.id == source_id))
    if batch is None:
        raise HTTPException(404, "未找到本系列的喷油报价单")
    replace_id = None
    if batch.status == "confirmed":
        content = db.scalar(select(InternalQuoteAttachment.content).where(
            InternalQuoteAttachment.quote_id == batch.quote_id, InternalQuoteAttachment.department == "painting",
            InternalQuoteAttachment.sha256 == batch.source_sha256,
        ))
    elif batch.status == "previewed" and batch.created_by == user.id and batch.quote_id == quote.id:
        stored = _json_object(batch.preview_json)
        content = base64.b64decode(stored["source_workbook_base64"], validate=True)
        replace_id = stored.get("replace_attachment_id")
        _check_revision(batch.target_revision, payload.revision)
        # The new batch receives the workbook and a fresh id. Retire the previous
        # choice in the same transaction, so a stale browser cannot confirm it.
        batch.status = "superseded"
        batch.preview_json = canonical_json({"sheet_name": stored.get("sheet_name", "")})
    else:
        raise HTTPException(404, "未找到可用的喷油报价单")
    if not content or digest(content) != batch.source_sha256:
        raise HTTPException(409, "报价单原件已变更，请重新选择来源")
    return create_import_preview(db, quote_id, "painting", batch.source_file_name, content, user, request,
                                 draft_payload=payload.draft_payload, draft_revision=payload.revision,
                                 painting_style_row=payload.style_row, replace_attachment_id=replace_id)


def _painting_targets(db, quote, user):
    targets = []
    for member in list_quote_batch_products(db, quote.id, user):
        target = _get_quote(db, member.quote_id)
        if target.workshop_code != quote.workshop_code or target.factory_id != quote.factory_id:
            continue
        section = _get_section(db, target.id, "painting")
        if (not section.is_required or member.archived or member.working_version_warning
                or section.status not in MUTABLE_SECTION_STATUSES
                or (target.module_version == "v4" and target.final_release_status == "issued")):
            continue
        targets.append({"quote_id": target.id, "quote_no": target.quote_no, "product_name": target.product_name,
                        "version_label": target.version_label, "scenario_name": member.scenario_name,
                        "revision": section.revision, "components": quote_components(db, target)})
    return targets


def _painting_style_preview(style):
    option = next(o for o in style.painting_options if o["row"] == style.painting_style_row)
    label = " · ".join(v for v in (option["code"], option["name"]) if v)
    total = Decimal(0)
    for row in style.payload_fragment["rows"]:
        row["source_painting_style"] = label
        total += sum(Decimal(op["quantity"]) * Decimal(op["unit_price_hkd"]) for op in row["operations"].values())
    return {"sheet_name": style.sheet_name, "header_row": style.header_row, "row_count": style.row_count,
            "painting_style_row": style.painting_style_row, "payload_fragment": style.payload_fragment,
            "warnings": style.warnings, "embedded_images": _import_images(style),
            "diff_summary": {"painting_total_hkd": format(total, ".4f"), "imported_rows": style.row_count,
                             "replace_result_rows": style.row_count}}


def _import_images(parsed):
    return [{"source_row": image.source_row, "file_name": image.file_name, "content_type": image.content_type,
             "data_base64": base64.b64encode(image.content).decode("ascii")} for image in parsed.embedded_images]


def _preview_payload(batch: InternalQuoteImportBatch) -> dict[str, Any]:
    preview = _json_object(batch.preview_json)
    return {
        "batch_id": batch.id,
        "quote_id": batch.quote_id,
        "import_type": batch.import_type,
        "target_department": batch.target_department,
        "source_file_name": batch.source_file_name,
        "source_sha256": batch.source_sha256,
        "source_size_bytes": batch.source_size_bytes,
        "preview_schema_version": batch.preview_schema_version,
        "target_revision": batch.target_revision,
        "sheet_name": str(preview.get("sheet_name", "")),
        "header_row": int(preview.get("header_row", 0) or 0),
        "row_count": int(preview.get("row_count", 0) or 0),
        "sewing_options": preview.get("sewing_options", []),
        "painting_options": preview.get("painting_options", []),
        "painting_targets": preview.get("painting_targets", []),
        "painting_style_row": preview.get("painting_style_row"),
        "payload_fragment": preview.get("payload_fragment", {}),
        "embedded_images": preview.get("embedded_images", []),
        "diff_summary": preview.get("diff_summary", {}),
        "warnings": preview.get("warnings", []),
        "assignment_rows": preview.get("assignment_rows", []),
        "assignment_components": preview.get("assignment_components", []),
        "status": batch.status,
        "created_by_name": batch.created_by_name,
        "created_at": batch.created_at,
        "confirm_mode": batch.confirm_mode,
        "confirmed_revision": batch.confirmed_revision,
        "confirmed_by_name": batch.confirmed_by_name,
        "confirmed_at": batch.confirmed_at,
    }


def _import_out(batch: InternalQuoteImportBatch) -> InternalQuoteImportPreviewOut:
    return InternalQuoteImportPreviewOut.model_validate(_preview_payload(batch))


@quote_write
def create_import_preview(
    db: Session,
    quote_id: str,
    import_type: str,
    file_name: str,
    content: bytes,
    user: AuthContext,
    request: Request | None = None,
    *,
    draft_payload: dict[str, Any] | None = None,
    draft_revision: int | None = None,
    replace_attachment_id: str | None = None,
    painting_style_row: int | None = None,
    edu_companion: tuple[str, bytes] | None = None,
) -> InternalQuoteImportPreviewOut:
    if import_type not in IMPORT_TYPE_DEPARTMENTS:
        raise HTTPException(status_code=404, detail="不支持的内部报价导入类型")
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    target_department = IMPORT_TYPE_DEPARTMENTS[import_type]
    ensure_section_permission(db, user, quote.factory_id, target_department, "edit")
    section = _get_section(db, quote.id, target_department)
    _ensure_section_participates(section)
    if section.status not in MUTABLE_SECTION_STATUSES:
        raise HTTPException(409, "目标分段当前不可编辑，请先返回修改")
    replacement = _replacement_source(db, quote.id, target_department, import_type, replace_attachment_id) if replace_attachment_id else None
    if replacement and any(b.preview_schema_version == "edu-bom-v1" for b in replacement[1]):
        raise HTTPException(409, "请通过导入 EDU 来模资料更换成套 BOM")
    if draft_payload is not None and draft_revision is None:
        raise HTTPException(400, "导入预览缺少表单版本号")
    if draft_revision is not None:
        _check_revision(section.revision, draft_revision)
    clean_name = safe_file_name(file_name)
    if edu_companion is None:
        if import_type == "mold" and db.scalar(select(InternalQuoteImportBatch.id).where(
            InternalQuoteImportBatch.quote_id == quote.id,
            InternalQuoteImportBatch.status == "confirmed",
            InternalQuoteImportBatch.preview_schema_version == "edu-bom-v1",
        ).limit(1)):
            raise HTTPException(409, "请通过导入 EDU 来模资料更换本款工模和包装 BOM。如需改用普通模具表，请先清除原成套资料。")
        _validate_import_file(clean_name, content, import_type=import_type)
    else:
        from app.services.internal_quote_edu_bom import is_edu
        if import_type != 'mold' or not is_edu(quote.factory_id, quote.customer):
            raise HTTPException(400, '成套来模导入仅适用于华兴 EDU 工程部')
        for name, data in ((clean_name, content), edu_companion):
            suffix, _ = _validate_attachment(name, data)
            if suffix not in {'.xls', '.xlsx', '.xlsm'}:
                raise HTTPException(400, '请选择 Excel 工作簿')

    reference = db.get(InternalQuoteReferenceSet, quote.reference_snapshot_id)
    snapshot = _json_object(reference.snapshot_json) if reference is not None else {}
    fx_value = snapshot.get("fx", {}).get("rmb_hkd", "0.85") if isinstance(snapshot.get("fx", {}), dict) else "0.85"
    try:
        if edu_companion is not None:
            from app.services.internal_quote_edu_bom import read_edu_pair
            parsed, clean_name, content, pack_name, pack_content = read_edu_pair(
                [(clean_name, content), (safe_file_name(edu_companion[0]), edu_companion[1])], snapshot, quote.quote_no)
        else:
            parsed = parse_internal_quote_workbook(
                content,
                import_type,
                rmb_hkd=Decimal(str(fx_value)),
                fallback_qty=Decimal(str(max(quote.qty, 1))),
                fallback_product_name=quote.product_name,
                factory_id=quote.factory_id,
                caixing_sewing=import_type == "sewing" and _caixing_customer(quote),
                painting_style_row=painting_style_row,
                include_painting_styles=(import_type == "painting" and painting_style_row is None and not replacement
                                         and len(document_products(db, quote)) > 1),
            )
    except PaintingStyleInputError as error:
        raise HTTPException(422, str(error)) from error
    except (ValueError, ArithmeticError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    existing_payload = draft_payload if draft_payload is not None else _json_object(section.payload_json)
    if import_type == "mold":
        parsed.payload_fragment = reuse_huadeng_import_identities(parsed.payload_fragment, existing_payload, factory_id=quote.factory_id)
    if import_type == "electronic":
        from app.services.internal_quote_electronic import electronic_detail_payload
        existing_payload = electronic_detail_payload(existing_payload)
    if import_type == "molding":
        injection_rows = existing_payload.get("injection_lines", [])
        blow_rows = existing_payload.get("blow_lines", [])
        existing_list = [
            *(injection_rows if isinstance(injection_rows, list) else []),
            *(blow_rows if isinstance(blow_rows, list) else []),
        ]
    else:
        list_field = {
            "mold": "molds",
            "hardware": "materials",
            "auxiliary": "materials",
            "electronic": "components",
            "painting": "rows",
            "slush": "lines",
            "sewing": "groups",
            "hair": "lines",
            "assembly": "groups",
        }[import_type]
        existing_list = existing_payload.get(list_field, [])
    if not isinstance(existing_list, list):
        existing_list = []
    if import_type in {"hardware", "auxiliary"}:
        existing_list = [
            row for row in existing_list
            if isinstance(row, dict) and row.get("category") == import_type
        ]

    preview = {
        "sheet_name": parsed.sheet_name,
        "header_row": parsed.header_row,
        "row_count": parsed.row_count,
        "rmb_hkd_rate": str(fx_value),
        # Keep the original workbook only inside the server-side preview
        # record.  The public preview contract deliberately omits this field.
        # Confirmation materializes it as a normal quote attachment so the
        # final controlled XLSX can append supported source worksheets intact.
        "source_workbook_base64": base64.b64encode(content).decode("ascii"),
        "payload_fragment": parsed.payload_fragment,
        "diff_summary": {
            "target_revision": section.revision,
            "existing_rows": len(existing_list),
            "imported_rows": parsed.row_count,
            "replace_result_rows": parsed.row_count,
        },
        "warnings": parsed.warnings,
        "embedded_images": _import_images(parsed),
    }
    if edu_companion is not None:
        preview['edu_packaging'] = {'name': pack_name, 'sha256': digest(pack_content),
                                    'data': base64.b64encode(pack_content).decode('ascii')}
        preview['diff_summary']['packaging_file'] = pack_name
    if parsed.sewing_plans:
        preview["sewing_plans"] = parsed.sewing_plans
        preview["sewing_options"] = [{key: value for key, value in plan.items() if key != "payload_fragment"}
                                     for plan in parsed.sewing_plans]
    if parsed.painting_options:
        preview["painting_options"] = parsed.painting_options
        preview["painting_style_row"] = parsed.painting_style_row
        if parsed.painting_style_row:
            preview["diff_summary"].update(_painting_style_preview(parsed)["diff_summary"])
        if parsed.painting_styles:
            targets = _painting_targets(db, quote, user)
            details = {}
            for style, option in zip(parsed.painting_styles, parsed.painting_options, strict=True):
                detail = _painting_style_preview(style)
                details[str(option["row"])] = detail
                option["total_hkd"] = detail["diff_summary"]["painting_total_hkd"]
                option["lines"] = import_assignment_rows("painting", style.payload_fragment)
                for line, row in zip(option["lines"], style.payload_fragment["rows"], strict=True):
                    line["label"] = " · ".join(v for v in (row["name"], row["position"]) if v) or line["label"]
                option["image_count"] = len(style.embedded_images)
                option["warnings"] = [w for w in style.warnings if w.startswith("第")]
            preview.update(painting_targets=targets, painting_details=details,
                           row_count=sum(style.row_count for style in parsed.painting_styles))
    if draft_payload is not None:
        # Bind the user's unsaved form to this preview. Confirmation replaces
        # only the template-owned region, atomically retaining other inputs.
        preview["draft_payload"] = draft_payload
    if replacement:
        attachment, old_batches, _ = replacement
        preview["replace_attachment_id"] = attachment.id
        preview["replace_batch_ids"] = [item.id for item in old_batches]
        preview["diff_summary"]["replaced_file_name"] = attachment.file_name
        ids = {item.id for item in old_batches}
        owned = sum(1 for row in existing_list if isinstance(row, dict) and row.get(IMPORT_BATCH_FIELD) in ids)
        preview["diff_summary"]["existing_rows"] = owned
        preview["diff_summary"]["retained_rows"] = len(existing_list) - owned
        preview["warnings"].append("确认后清除所选旧报价单及其生成的明细、批注和截图引用，改用新报价；其他来源及手动新增明细保留。")
    components = quote_components(db, quote)
    if components and import_type in {"mold", "painting"}:
        preview["assignment_rows"] = import_assignment_rows(import_type, parsed.payload_fragment)
        preview["assignment_components"] = components
        preview["warnings"].append("一次映射当前产品的全部明细；逐条分配到主体/配件后再确认，将替换本部门对应模板区域。")
    preview["diff_summary"]["append_result_rows"] = (
        int(preview["diff_summary"]["existing_rows"]) + parsed.row_count
    )
    batch = InternalQuoteImportBatch(
        id=f"IQIMP-{uuid4().hex}",
        quote_id=quote.id,
        factory_id=quote.factory_id,
        import_type=import_type,
        target_department=parsed.target_department,
        source_file_name=clean_name,
        source_sha256=digest(content),
        source_size_bytes=len(content),
        status="previewed",
        preview_schema_version="edu-bom-v1" if edu_companion else ("painting-series-v1" if parsed.painting_options else "p3-v3"),
        preview_json=canonical_json(preview),
        target_revision=section.revision,
        confirm_mode="",
        confirmed_revision=0,
        created_by=user.id,
        created_by_name=user.display_name,
        created_at=now_text(),
        confirmed_by="",
        confirmed_by_name="",
        confirmed_at="",
    )
    db.add(batch)
    _add_audit(
        db,
        quote,
        user,
        "import_preview",
        department=target_department,
        detail=json.dumps(
            {
                "batch_id": batch.id,
                "import_type": import_type,
                "source_file_name": clean_name,
                "source_sha256": batch.source_sha256,
                "row_count": parsed.row_count,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        new_revision=section.revision,
        request=request,
    )
    db.commit()
    db.refresh(batch)
    return _import_out(batch)


def list_import_batches(
    db: Session,
    quote_id: str,
    user: AuthContext,
) -> list[InternalQuoteImportPreviewOut]:
    quote = _get_quote(db, quote_id)
    ensure_quote_read(db, user, quote.factory_id)
    batches = db.scalars(
        select(InternalQuoteImportBatch)
        .where(InternalQuoteImportBatch.quote_id == quote.id)
        .order_by(InternalQuoteImportBatch.created_at.desc(), InternalQuoteImportBatch.id.desc())
    ).all()
    return [_import_out(batch) for batch in batches]


def _replacement_source(db, quote_id, department, import_type, attachment_id):
    attachment = db.scalar(select(InternalQuoteAttachment).where(
        InternalQuoteAttachment.id == attachment_id, InternalQuoteAttachment.quote_id == quote_id,
        InternalQuoteAttachment.department == department))
    if attachment is None:
        raise HTTPException(409, "要更换的报价单已不存在，请重新读取")
    candidates = list(db.scalars(select(InternalQuoteImportBatch).where(
        InternalQuoteImportBatch.quote_id == quote_id, InternalQuoteImportBatch.target_department == department,
        InternalQuoteImportBatch.status == "confirmed")).all())
    batches = [item for item in candidates if _json_object(item.preview_json).get("source_workbook_attachment_id") == attachment.id
               or (not _json_object(item.preview_json).get("source_workbook_attachment_id") and item.source_sha256 == attachment.sha256)]
    if not batches or any(item.import_type != import_type for item in batches):
        raise HTTPException(409, "原报价单类型不匹配，请选择该文件对应的报价模板")
    if import_type == "electronic" and len(batches) != 1:
        raise HTTPException(409, "此文件关联多份电子报价，请在协作页逐份核对后重新导入")
    batch_ids = {item.id for item in batches}
    def owns(value):
        if isinstance(value, dict):
            return value.get(IMPORT_BATCH_FIELD) in batch_ids or any(owns(child) for child in value.values())
        return isinstance(value, list) and any(owns(child) for child in value)
    section = _get_section(db, quote_id, department)
    if not owns(_json_object(section.payload_json)):
        raise HTTPException(409, "所选旧报价单已没有在用明细，请选择当前使用的报价单；历史附件可在协作页删除")
    return attachment, batches, candidates


def _add_decimal_values(left: object, right: object) -> str:
    try:
        result = Decimal(str(left or 0)) + Decimal(str(right or 0))
    except ArithmeticError:
        result = Decimal(str(right or 0))
    return format(result, "f")


def _imported_mold_total(rows: list[dict[str, Any]]) -> str:
    # Each quote is the whole mold price; sets must not multiply it again.
    return format(sum((Decimal(str(row.get("cost_rmb") or 0)) for row in rows), Decimal(0)), "f")


def _merge_import_payload(
    import_type: str,
    current: dict[str, Any],
    fragment: dict[str, Any],
    mode: str,
    rmb_hkd_rate: object = "0.85",
) -> dict[str, Any]:
    # Every mapped workbook owns one deterministic data region. Re-importing
    # that template replaces that region so users never have to decide between
    # append/replace and repeated imports cannot duplicate quote amounts.
    mode = "replace"
    merged = json.loads(json.dumps(current, ensure_ascii=False))
    if import_type == "molding":
        for list_field in ("injection_lines", "blow_lines"):
            imported_rows = fragment.get(list_field, [])
            if not isinstance(imported_rows, list):
                raise HTTPException(status_code=400, detail="啤机导入预览结构无效")
            existing_rows = merged.get(list_field, [])
            if not isinstance(existing_rows, list):
                existing_rows = []
            merged[list_field] = imported_rows if mode == "replace" else [*existing_rows, *imported_rows]
        if fragment.get("injection_loss_rate_percent") is not None:
            if mode == "replace" or merged.get("injection_loss_rate_percent") is None:
                merged["injection_loss_rate_percent"] = fragment["injection_loss_rate_percent"]
        return merged

    list_field = {
        "mold": "molds",
        "hardware": "materials",
        "auxiliary": "materials",
        "electronic": "components",
        "painting": "rows",
        "slush": "lines",
        "sewing": "groups",
        "hair": "lines",
        "assembly": "groups",
    }[import_type]
    imported_rows = fragment.get(list_field, [])
    if not isinstance(imported_rows, list):
        raise HTTPException(status_code=400, detail="导入预览结构无效")
    existing_rows = merged.get(list_field, [])
    if not isinstance(existing_rows, list):
        existing_rows = []
    if import_type in {"hardware", "auxiliary"} and mode == "replace":
        retained_rows = [
            row for row in existing_rows
            if not isinstance(row, dict) or row.get("category") != import_type
        ]
        merged[list_field] = [*retained_rows, *imported_rows]
    else:
        merged[list_field] = imported_rows if mode == "replace" else [*existing_rows, *imported_rows]

    if import_type == "mold":
        costs = merged.get("production_mold_costs")
        if not isinstance(costs, list):
            costs = [{"item": name, "cost_rmb": "0"} for name in ("模具费用", "超声模费用", "喷油模具")]
        mold_fee = next((row for row in costs if isinstance(row, dict) and "mold_import_default_rmb" in row), None)
        if mold_fee is None:
            mold_fee = next((row for row in costs if isinstance(row, dict) and row.get("item", row.get("name")) == "模具费用"), None)
        if mold_fee is None:
            mold_fee = {"item": "模具费用"}
            costs.insert(0, mold_fee)
        mold_fee["cost_rmb"] = _imported_mold_total(imported_rows)
        mold_fee["mold_import_default_rmb"] = mold_fee["cost_rmb"]
        mold_fee.pop(IMPORT_BATCH_FIELD, None)
        if imported_rows and imported_rows[0].get(IMPORT_BATCH_FIELD):
            mold_fee[IMPORT_BATCH_FIELD] = imported_rows[0][IMPORT_BATCH_FIELD]
        merged["production_mold_costs"] = costs
        if fragment.get("amortization_qty"):
            merged["amortization_qty"] = fragment["amortization_qty"]
    elif import_type == "electronic":
        rmb_hkd_fields = (
            ("bonding_rmb", "bonding_hkd"),
            ("smt_rmb", "smt_hkd"),
            ("labor_rmb", "labor_hkd"),
            ("testing_rmb", "testing_hkd"),
            ("packaging_rmb", "packaging_hkd"),
        )
        uses_rmb_contract = fragment.get("pricing_currency") == "RMB" or any(
            rmb_field in fragment for rmb_field, _ in rmb_hkd_fields
        )
        if uses_rmb_contract:
            try:
                fx = Decimal(str(rmb_hkd_rate))
            except ArithmeticError:
                fx = Decimal("0.85")
            if fx <= 0:
                fx = Decimal("0.85")
            if mode == "append":
                for rmb_field, hkd_field in rmb_hkd_fields:
                    if rmb_field not in merged and hkd_field in merged:
                        merged[rmb_field] = format(Decimal(str(merged.get(hkd_field) or 0)) * fx, "f")
            for rmb_field, _ in rmb_hkd_fields:
                if rmb_field not in fragment:
                    continue
                merged[rmb_field] = (
                    _add_decimal_values(merged.get(rmb_field), fragment[rmb_field])
                    if mode == "append"
                    else fragment[rmb_field]
                )
            for key, value in fragment.items():
                if key == "components" or key in {item for pair in rmb_hkd_fields for item in pair} or key.startswith("tax_credit_difference_"):
                    continue
                if mode == "replace" or key not in merged:
                    merged[key] = value
            merged["pricing_currency"] = "RMB"
            for _, hkd_field in rmb_hkd_fields:
                merged.pop(hkd_field, None)
            merged.pop("tax_credit_difference_hkd", None)
            merged.pop("tax_credit_difference_rmb", None)
            return merged

        additive_fields = {
            "bonding_rmb",
            "smt_rmb",
            "labor_rmb",
            "testing_rmb",
            "packaging_rmb",
            "bonding_hkd",
            "smt_hkd",
            "labor_hkd",
            "testing_hkd",
            "packaging_hkd",
            "tax_credit_difference_hkd",
        }
        for key, value in fragment.items():
            if key == "components":
                continue
            if mode == "append" and key in additive_fields:
                merged[key] = _add_decimal_values(merged.get(key), value)
            elif mode == "replace" or key not in merged:
                merged[key] = value
    return merged


def _merge_electronic_quote(current, fragment, target, batch, rmb_hkd_rate):
    from app.services.internal_quote_electronic import electronic_quote_groups, electronic_has_content
    if target is None:
        if "quote_groups" in current:
            raise HTTPException(status_code=400, detail="请选择新增电子报价，或指定要替换的电子报价")
        return _merge_import_payload("electronic", current, fragment, "replace", rmb_hkd_rate)
    try:
        groups = json.loads(json.dumps(electronic_quote_groups(current), ensure_ascii=False))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if "quote_groups" not in current and not electronic_has_content(current):
        groups = []
    if target == "new":
        if len(groups) >= 20:
            raise HTTPException(status_code=400, detail="最多保留20份电子报价")
        if any(group.get("source_sha256") == batch.source_sha256 for group in groups):
            raise HTTPException(status_code=409, detail="这份文件已在电子报价中，请选择对应报价进行替换，避免重复计价")
        group = {"id": f"EQ-{uuid4().hex}", "name": batch.source_file_name[:200]}
        groups.append(group)
    else:
        group = next((item for item in groups if item["id"] == target), None)
        if group is None:
            raise HTTPException(status_code=409, detail="要替换的电子报价已不存在，请刷新后重新选择")
    replacement = _merge_import_payload("electronic", {}, fragment, "replace", rmb_hkd_rate)
    replacement.update(id=group["id"], name=group["name"], quote_mode="detail", import_batch_id=batch.id, source_sha256=batch.source_sha256)
    groups[groups.index(group)] = replacement
    return {"quote_groups": groups}


def _tag_import_fragment(
    import_type: str,
    fragment: dict[str, Any],
    batch_id: str,
) -> dict[str, Any]:
    tagged = json.loads(json.dumps(fragment, ensure_ascii=False))
    for list_field in IMPORT_LIST_FIELDS[import_type]:
        rows = tagged.get(list_field, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict):
                row[IMPORT_BATCH_FIELD] = batch_id
    return tagged


def _collect_attachment_ids(value: object) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        attachment_ids = value.get("image_attachment_ids", [])
        if isinstance(attachment_ids, list):
            found.update(str(item) for item in attachment_ids if str(item))
        for child in value.values():
            found.update(_collect_attachment_ids(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_collect_attachment_ids(child))
    return found


def _remove_import_rows(
    rows: object,
    batch_ids: set[str],
    *,
    hardware_only: bool = False,
) -> tuple[list[Any], list[Any]]:
    source_rows = rows if isinstance(rows, list) else []
    removed: list[Any] = []
    retained: list[Any] = []
    for row in source_rows:
        is_hardware = isinstance(row, dict) and row.get("category") == "hardware"
        if hardware_only and not is_hardware:
            retained.append(row)
            continue
        should_remove = (
            isinstance(row, dict)
            and str(row.get(IMPORT_BATCH_FIELD, "")) in batch_ids
        )
        if should_remove:
            removed.append(row)
        else:
            retained.append(row)
    return retained, removed


def _clear_import_generated_payload(
    current: dict[str, Any],
    batches: list[InternalQuoteImportBatch],
    *,
    all_batches: list[InternalQuoteImportBatch] | None = None,
) -> tuple[dict[str, Any], set[str]]:
    if "quote_groups" in current:
        from app.services.internal_quote_electronic import electronic_quote_groups
        groups = []
        removed_ids: set[str] = set()
        for group in electronic_quote_groups(current):
            # Ownership of scalar costs is local to this quotation. Historical
            # imports into a different quotation must never clear its costs.
            group_id = group["id"]
            def belongs(item):
                preview = _json_object(item.preview_json)
                return preview.get("electronic_quote_id", "legacy") == group_id
            selected = [item for item in batches if belongs(item)]
            history = [item for item in (all_batches or batches) if belongs(item)]
            cleared_group, images = _clear_import_generated_payload(group, selected, all_batches=history)
            removed_ids.update(images)
            if group.get("import_batch_id") in {item.id for item in selected}:
                cleared_group.pop("import_batch_id", None)
                cleared_group.pop("source_sha256", None)
            groups.append(cleared_group)
        return {"quote_groups": groups}, removed_ids
    cleared = json.loads(json.dumps(current, ensure_ascii=False))
    removed_attachment_ids: set[str] = set()
    batches_by_type: dict[str, list[InternalQuoteImportBatch]] = {}
    for batch in batches:
        batches_by_type.setdefault(batch.import_type, []).append(batch)

    for import_type, type_batches in batches_by_type.items():
        batch_ids = {batch.id for batch in type_batches}
        if import_type == "mold":
            for row in cleared.get("production_mold_costs", []) or []:
                if not isinstance(row, dict) or row.get(IMPORT_BATCH_FIELD) not in batch_ids or "mold_import_default_rmb" not in row:
                    continue
                # Clear the generated default with its source, but preserve
                # a fee the user has subsequently overridden.
                try:
                    if row.get("item", row.get("name")) == "模具费用" and Decimal(str(row.get("cost_rmb"))) == Decimal(str(row["mold_import_default_rmb"])):
                        row["cost_rmb"] = "0"
                except (ArithmeticError, ValueError):
                    pass
                row.pop(IMPORT_BATCH_FIELD, None)
                row.pop("mold_import_default_rmb", None)
        for list_field in IMPORT_LIST_FIELDS.get(import_type, ()):
            retained, removed = _remove_import_rows(
                cleared.get(list_field, []),
                batch_ids,
                hardware_only=import_type == "hardware",
            )
            cleared[list_field] = retained
            removed_attachment_ids.update(_collect_attachment_ids(removed))

        # Scalar costs also have an owner. Deleting an older source must not
        # remove later overheads/loss rates, or a value edited by the user.
        owners: dict[str, tuple[str, object]] = {}
        for batch in sorted(all_batches or batches, key=lambda item: (item.confirmed_revision, item.id)):
            if batch.import_type != import_type:
                continue
            fragment = _json_object(batch.preview_json).get("payload_fragment", {})
            if not isinstance(fragment, dict):
                continue
            fields = (set(fragment) - {"components"}) if import_type == "electronic" else (
                {"amortization_qty"} if import_type == "mold" else
                {"injection_loss_rate_percent"} if import_type == "molding" else set()
            )
            for key in fields & fragment.keys():
                owners[key] = (batch.id, fragment[key])
        for key, (owner_id, value) in owners.items():
            if owner_id not in batch_ids or key not in cleared:
                continue
            same = cleared[key] == value
            if not same:
                try:
                    same = Decimal(str(cleared[key])) == Decimal(str(value))
                except (ArithmeticError, ValueError):
                    pass
            if same:
                cleared.pop(key, None)
    return cleared, removed_attachment_ids


def _materialize_imported_mold_images(
    db: Session,
    quote: InternalQuote,
    section: InternalQuoteSection,
    fragment: dict[str, Any],
    preview: dict[str, Any],
    user: AuthContext,
) -> list[str]:
    image_records = preview.get("embedded_images", [])
    mold_rows = fragment.get("molds" if section.department == "engineering" else "rows", [])
    if not isinstance(image_records, list) or not isinstance(mold_rows, list):
        return []

    attachments_by_row: dict[int, list[str]] = {}
    materialized_attachment_ids: list[str] = []
    for record in image_records:
        if not isinstance(record, dict):
            continue
        try:
            source_row = int(record.get("source_row", 0) or 0)
            content = base64.b64decode(str(record.get("data_base64", "")), validate=True)
        except (ValueError, TypeError, binascii.Error) as error:
            raise HTTPException(status_code=400, detail="导入预览中的模具图片数据无效，请重新上传报价单") from error
        clean_name = safe_file_name(str(record.get("file_name", "")))
        _extension, content_type = _validate_attachment(clean_name, content)
        if not content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="导入预览包含非图片模具附件")
        sha256 = digest(content)
        attachment = db.scalar(
            select(InternalQuoteAttachment).where(
                InternalQuoteAttachment.quote_id == quote.id,
                InternalQuoteAttachment.department == section.department,
                InternalQuoteAttachment.sha256 == sha256,
            )
        )
        if attachment is None:
            attachment = InternalQuoteAttachment(
                id=f"IQATT-{uuid4().hex}",
                quote_id=quote.id,
                factory_id=quote.factory_id,
                department=section.department,
                file_name=clean_name,
                content_type=content_type,
                size_bytes=len(content),
                sha256=sha256,
                content=content,
                uploaded_by=user.id,
                uploaded_by_name=user.display_name,
                uploaded_at=now_text(),
            )
            db.add(attachment)
            db.flush()
        attachments_by_row.setdefault(source_row, []).append(attachment.id)
        materialized_attachment_ids.append(attachment.id)

    image_rows = [item for row in mold_rows if isinstance(row, dict)
                  for item in [row, *(row.get("parts", []) or [])]]
    for row in image_rows:
        if not isinstance(row, dict):
            continue
        try:
            source_row = int(row.get("source_row", 0) or 0)
        except (TypeError, ValueError):
            continue
        attachment_ids = list(dict.fromkeys(attachments_by_row.get(source_row, [])))
        if attachment_ids:
            row["image_attachment_ids"] = attachment_ids
    return list(dict.fromkeys(materialized_attachment_ids))


def _materialize_imported_source_workbook(
    db: Session,
    quote: InternalQuote,
    section: InternalQuoteSection,
    batch: InternalQuoteImportBatch,
    preview: dict[str, Any],
    user: AuthContext,
) -> str:
    encoded = str(preview.get("source_workbook_base64", ""))
    if not encoded:
        return ""
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError, binascii.Error) as error:
        raise HTTPException(
            status_code=400,
            detail="导入预览中的原始 Excel 数据无效，请重新上传报价单",
        ) from error
    if digest(content) != batch.source_sha256:
        raise HTTPException(
            status_code=400,
            detail="导入预览中的原始 Excel 校验失败，请重新上传报价单",
        )
    attachment_id = _store_source_attachment(db, quote, section, batch.source_file_name, content, batch.source_sha256, user)
    preview.pop('source_workbook_base64', None)
    batch.preview_json = canonical_json(preview)
    return attachment_id


def _store_source_attachment(db, quote, section, file_name, content, sha256, user):
    _extension, content_type = _validate_attachment(file_name, content)
    attachment = db.scalar(
        select(InternalQuoteAttachment).where(
            InternalQuoteAttachment.quote_id == quote.id,
            InternalQuoteAttachment.department == section.department,
            InternalQuoteAttachment.sha256 == sha256,
        )
    )
    if attachment is None:
        attachment = InternalQuoteAttachment(
            id=f"IQATT-{uuid4().hex}",
            quote_id=quote.id,
            factory_id=quote.factory_id,
            department=section.department,
            file_name=file_name,
            content_type=content_type,
            size_bytes=len(content),
            sha256=sha256,
            content=content,
            uploaded_by=user.id,
            uploaded_by_name=user.display_name,
            uploaded_at=now_text(),
        )
        db.add(attachment)
        db.flush()
    return attachment.id


def copy_edu_bom_sources(db, source_id, target, engineering, attachment_map, user):
    """Carry the current pair into a copy that received both engineering attachments."""
    from app.services.internal_quote_edu_bom import is_edu
    if not is_edu(target.factory_id, target.customer) or attachment_map == {}:
        return
    source = db.scalar(select(InternalQuoteImportBatch).where(
        InternalQuoteImportBatch.quote_id == source_id, InternalQuoteImportBatch.status == "confirmed",
        InternalQuoteImportBatch.preview_schema_version == "edu-bom-v1"))
    if source is None:
        return
    original = _json_object(source.preview_json)
    keys = ("source_workbook_attachment_id", "edu_packaging_attachment_id")
    if attachment_map is None:
        # The legacy clone route has no general attachment-copy step.
        attachment_map = {}
        for key in keys:
            old = db.get(InternalQuoteAttachment, original[key])
            if old is None or old.quote_id != source_id or old.department != "engineering":
                raise HTTPException(409, "来源报价的 EDU 客户原件不完整，请重新导入")
            new_id = f"IQATT-{uuid4().hex}"
            attachment_map[old.id] = new_id
            db.add(InternalQuoteAttachment(id=new_id, quote_id=target.id, factory_id=target.factory_id,
                department=old.department, file_name=old.file_name, content_type=old.content_type,
                size_bytes=old.size_bytes, sha256=old.sha256, content=old.content,
                uploaded_by=user.id, uploaded_by_name=user.display_name, uploaded_at=now_text()))
    files = {key: attachment_map.get(original.get(key)) for key in keys}
    if not all(files.values()):
        return
    batch_id = f"IQIMP-{uuid4().hex}"
    molds = [row for row in engineering.get("molds", []) if row.get("edu_runs")]
    for row in molds:
        row[IMPORT_BATCH_FIELD] = batch_id
    for row in engineering.get("production_mold_costs", []):
        if "mold_import_default_rmb" in row:
            row[IMPORT_BATCH_FIELD] = batch_id
    timestamp = now_text()
    preview = {key: original[key] for key in ("header_row", "sheet_name", "warnings", "diff_summary") if key in original}
    preview.update(files, row_count=len(molds), payload_fragment={"molds": molds}, copied_from=source.id)
    db.add(InternalQuoteImportBatch(
        id=batch_id, quote_id=target.id, factory_id=target.factory_id, import_type="mold",
        target_department="engineering", source_file_name=source.source_file_name, source_sha256=source.source_sha256,
        source_size_bytes=source.source_size_bytes, status="confirmed", preview_schema_version="edu-bom-v1",
        preview_json=canonical_json(preview), target_revision=1, confirmed_revision=1, confirm_mode="copy",
        created_by=user.id, created_by_name=user.display_name, created_at=timestamp,
        confirmed_by=user.id, confirmed_by_name=user.display_name, confirmed_at=timestamp))


def _retire_edu_sources(db, quote_id, current, keep):
    # Retire the previous pair within the confirmation transaction.
    batches = db.scalars(select(InternalQuoteImportBatch).where(
        InternalQuoteImportBatch.quote_id == quote_id, InternalQuoteImportBatch.target_department == "engineering",
        InternalQuoteImportBatch.status == "confirmed").with_for_update()).all()
    obsolete = set()
    for previous in batches:
        data = _json_object(previous.preview_json)
        if previous.preview_schema_version == "edu-bom-v1":
            previous.status = "replaced"
            previous.preview_json = canonical_json({**data, "replaced_by_batch_id": current.id})
            obsolete.update([data.get("source_workbook_attachment_id"), data.get("edu_packaging_attachment_id")])
        else:
            keep.add(data.get("source_workbook_attachment_id"))
    for attachment_id in obsolete - keep - {None}:
        attachment = db.get(InternalQuoteAttachment, attachment_id)
        if attachment and attachment.quote_id == quote_id and attachment.department == "engineering":
            db.delete(attachment)


def _confirm_painting_allocations(db, quote, batch, section, preview, allocations, user, request):
    if batch.import_type != "painting" or not preview.get("painting_targets") or not preview.get("painting_details"):
        raise HTTPException(400, "此预览没有可分配的系列喷油报价")
    if batch.created_by != user.id:
        raise HTTPException(403, "请使用本人预览的喷油报价单")
    snapshot = {target["quote_id"]: target for target in preview["painting_targets"]}
    if set(allocations) != set(snapshot) or not any(allocations.values()):
        raise HTTPException(400, "请为每份报价选择喷油款式或跳过，并至少分配一份报价")
    current = {target["quote_id"]: target for target in _painting_targets(db, quote, user)}
    selected = {}
    for target_id, allocation in allocations.items():
        if allocation is None:
            continue
        previous = snapshot[target_id]
        if target_id not in current or current[target_id]["components"] != previous["components"]:
            raise HTTPException(409, f"{previous['product_name']} 的报价状态或分项已变化，请重新预览")
        _check_revision(current[target_id]["revision"], previous["revision"], previous["product_name"] + "喷油报价")
        detail = preview["painting_details"].get(str(allocation.style_row))
        if detail is None:
            raise HTTPException(400, "请选择预览中有效的喷油款式")
        selected[target_id] = detail
    # The outer quote_write holds the document lock throughout. Child imports use the
    # normal calculation, attachment and audit path and flush into the same transaction.
    for target_id, detail in selected.items():
        target = current[target_id]
        child_preview = {**detail, "source_workbook_base64": preview["source_workbook_base64"],
                         "painting_options": preview["painting_options"], "allocation_batch_id": batch.id}
        if target_id == quote.id and "draft_payload" in preview:
            child_preview["draft_payload"] = preview["draft_payload"]
        child = InternalQuoteImportBatch(
            id=f"IQIMP-{uuid4().hex}", quote_id=target_id, factory_id=quote.factory_id, import_type="painting",
            target_department="painting", source_file_name=batch.source_file_name, source_sha256=batch.source_sha256,
            source_size_bytes=batch.source_size_bytes, status="previewed", preview_schema_version="painting-series-v1",
            preview_json=canonical_json(child_preview), target_revision=target["revision"], created_by=user.id,
            created_by_name=user.display_name, created_at=now_text())
        db.add(child)
        db.flush()
        confirm_import_batch(db, target_id, child.id, InternalQuoteImportConfirmRequest(
            revision=target["revision"], component_assignments=allocations[target_id].component_assignments),
            user, request, commit=False)
    batch.status = "allocated"
    batch.confirm_mode = "series_allocate"
    batch.confirmed_at = now_text()
    batch.confirmed_by, batch.confirmed_by_name = user.id, user.display_name
    batch.confirmed_revision = section.revision
    for field in ("source_workbook_base64", "painting_details", "draft_payload"):
        preview.pop(field, None)
    preview["allocated_quotes"] = {key: allocations[key].style_row for key in selected}
    batch.preview_json = canonical_json(preview)
    db.commit()
    return InternalQuoteImportConfirmOut(batch=_import_out(batch), section=_section_out(section))


@quote_write
def confirm_import_batch(
    db: Session,
    quote_id: str,
    batch_id: str,
    payload: InternalQuoteImportConfirmRequest,
    user: AuthContext,
    request: Request | None = None,
    *, commit: bool = True,
) -> InternalQuoteImportConfirmOut:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    batch = db.scalar(
        select(InternalQuoteImportBatch)
        .where(
            InternalQuoteImportBatch.id == batch_id,
            InternalQuoteImportBatch.quote_id == quote.id,
        )
        .with_for_update()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail="导入预览批次不存在")
    ensure_section_permission(db, user, quote.factory_id, batch.target_department, "edit")
    if batch.status != "previewed":
        raise HTTPException(status_code=409, detail="该导入批次已确认，不能重复写入")

    section = _get_section(db, quote.id, batch.target_department)
    _ensure_section_participates(section)
    _check_revision(section.revision, payload.revision)
    _check_revision(section.revision, batch.target_revision)
    if section.status not in MUTABLE_SECTION_STATUSES:
        raise HTTPException(status_code=409, detail="目标分段当前状态不可导入，请先重新打开")
    preview = _json_object(batch.preview_json)
    if payload.painting_allocations is not None:
        if payload.component_assignments or payload.electronic_quote_target is not None:
            raise HTTPException(400, "请按目标报价填写喷油分配")
        try:
            return _confirm_painting_allocations(db, quote, batch, section, preview, payload.painting_allocations, user, request)
        except Exception:
            db.rollback()
            raise
    if preview.get("painting_options") and not preview.get("painting_style_row"):
        raise HTTPException(400, "请先选择当前产品采用的喷油款式")
    if batch.import_type == "sewing":
        from app.services.internal_quote_caixing_sewing import select_plan
        try:
            select_plan(preview, payload.sewing_sheet)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    merge_base = preview.get("draft_payload", _json_object(section.payload_json))
    if not isinstance(merge_base, dict):
        raise HTTPException(400, "导入预览的表单数据无效，请重新选择文件")
    if batch.import_type == "electronic" and "quote_groups" in _json_object(section.payload_json) and "quote_groups" not in merge_base:
        raise HTTPException(409, "电子部包含多份独立报价，请重新读取后再导入")
    fragment = preview.get("payload_fragment", {})
    if not isinstance(fragment, dict):
        raise HTTPException(status_code=400, detail="导入预览批次结构无效")
    effective_mode = "replace"
    components = quote_components(db, quote)
    if components and batch.import_type in {"mold", "painting"}:
        fragment = apply_import_assignments(batch.import_type, fragment, payload.component_assignments, components)
        preview["component_assignments"] = payload.component_assignments
        detail_rows = fragment["molds"] if batch.import_type == "mold" else fragment["rows"]
        used_rows = {item.get("source_row") for row in detail_rows for item in (row, *(row.get("parts") or []))}
        preview["embedded_images"] = [image for image in preview.get("embedded_images", []) if image["source_row"] in used_rows]
    elif payload.component_assignments:
        raise HTTPException(status_code=400, detail="当前导入不支持分项分配")
    fragment = _tag_import_fragment(batch.import_type, fragment, batch.id)
    preview["payload_fragment"] = fragment
    replacement = None
    removed_images = set()
    electronic_target = payload.electronic_quote_target
    previous_molds = merge_base.get("molds", []) or []
    if preview.get("replace_attachment_id"):
        replacement = _replacement_source(db, quote.id, section.department, batch.import_type, preview["replace_attachment_id"])
        _, old_batches, candidates = replacement
        if sorted(item.id for item in old_batches) != sorted(preview.get("replace_batch_ids", [])):
            raise HTTPException(409, "原报价单关联资料已变化，请重新预览")
        if batch.import_type == "electronic":
            electronic_target = _json_object(old_batches[0].preview_json).get("electronic_quote_id")
            if electronic_target is None and "quote_groups" in merge_base:
                electronic_target = "legacy"
            if electronic_target is None:
                removed_images.update(_collect_attachment_ids(merge_base))
            else:
                removed_images.update(_collect_attachment_ids(next((g for g in merge_base.get("quote_groups", []) if g.get("id") == electronic_target), {})))
        else:
            merge_base, removed_images = _clear_import_generated_payload(merge_base, old_batches, all_batches=candidates)
        for old in old_batches:
            removed_images.update(_json_object(old.preview_json).get("embedded_image_attachment_ids", []))
    if batch.import_type == "mold" and quote.factory_id == "huaxing" and _caixing_customer(quote):
        from app.services.internal_quote_caixing_plan import retain_caixing_import_prices
        if replacement:
            replaced_ids = {old.id for old in replacement[1]}
            previous_molds = [row for row in previous_molds if isinstance(row, dict) and row.get(IMPORT_BATCH_FIELD) in replaced_ids]
        try:
            retain_caixing_import_prices(fragment.get("molds", []), previous_molds)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
    if payload.electronic_quote_target is not None and batch.import_type != "electronic":
        raise HTTPException(status_code=400, detail="只有电子报价支持选择独立报价")
    if batch.import_type == "electronic":
        merged_payload = _merge_electronic_quote(merge_base, fragment, electronic_target, batch, preview.get("rmb_hkd_rate", "0.85"))
        if electronic_target is not None:
            imported_group = next(group for group in merged_payload["quote_groups"] if group.get("import_batch_id") == batch.id)
            preview["electronic_quote_id"] = imported_group["id"]
            effective_mode = "new_quote" if payload.electronic_quote_target == "new" else "replace_quote"
    else:
        merged_payload = _merge_import_payload(batch.import_type, merge_base, fragment, effective_mode, preview.get("rmb_hkd_rate", "0.85"))
        if replacement:
            # Selected-source replacement preserves other imported/manual rows.
            for key in IMPORT_LIST_FIELDS.get(batch.import_type, ()):
                merged_payload[key] = [*(merge_base.get(key) or []), *(fragment.get(key) or [])]
            if batch.import_type == "mold":
                for fee in merged_payload.get("production_mold_costs", []):
                    if fee.get(IMPORT_BATCH_FIELD) == batch.id and "mold_import_default_rmb" in fee:
                        fee["cost_rmb"] = fee["mold_import_default_rmb"] = _imported_mold_total(merged_payload["molds"])
    if preview.get("painting_style_row") or preview.get("sewing_options"):
        merged_payload["quote_mode"] = "detail"
    if replacement:
        effective_mode = "replace_source"
    if batch.import_type == "assembly":
        from app.services.internal_quote_amount_adjustments import retain_replaced_adjustments
        merged_payload = retain_replaced_adjustments(_json_object(section.payload_json), merged_payload)
    source_workbook_attachment_id = _materialize_imported_source_workbook(
        db,
        quote,
        section,
        batch,
        preview,
        user,
    )
    if package := preview.pop('edu_packaging', None):
        data = base64.b64decode(package['data'], validate=True)
        if digest(data) != package['sha256']:
            raise HTTPException(400, '包装 BOM 校验失败，请重新预览')
        preview['edu_packaging_attachment_id'] = _store_source_attachment(
            db, quote, section, package['name'], data, package['sha256'], user)
        _retire_edu_sources(db, quote.id, batch, {source_workbook_attachment_id, preview['edu_packaging_attachment_id']})
    embedded_image_attachment_ids: list[str] = []
    if batch.import_type in {"mold", "painting"}:
        embedded_image_attachment_ids = _materialize_imported_mold_images(
            db,
            quote,
            section,
            fragment,
            preview,
            user,
        )
    preview["source_workbook_attachment_id"] = source_workbook_attachment_id
    preview["embedded_image_attachment_ids"] = embedded_image_attachment_ids
    batch.preview_json = canonical_json(preview)

    previous_dependency_hashes = _downstream_dependency_hashes(
        db,
        quote,
        section.department,
    )
    old_revision = section.revision
    from app.services.internal_quote import _normalize_mutable_section_payload
    merged_payload = _normalize_mutable_section_payload(db, quote, section.department, merged_payload)
    section.payload_json = canonical_json(merged_payload)
    if replacement:
        old_attachment, old_batches, _ = replacement
        for old in old_batches:
            old_preview = _json_object(old.preview_json)
            old_preview.update({"replaced_by_batch_id": batch.id, "replaced_by": user.id, "replaced_at": now_text()})
            old.preview_json = canonical_json(old_preview)
            old.status = "replaced"
        if old_attachment.id != source_workbook_attachment_id:
            db.delete(old_attachment)
        else:
            old_attachment.file_name = batch.source_file_name
        remaining = [_json_object(item.payload_json) for item in db.scalars(select(InternalQuoteSection).where(InternalQuoteSection.quote_id == quote.id)).all()]
        referenced = set().union(*(_collect_attachment_ids(item) for item in remaining))
        for image_id in removed_images - referenced:
            image = db.scalar(select(InternalQuoteAttachment).where(InternalQuoteAttachment.id == image_id, InternalQuoteAttachment.quote_id == quote.id))
            if image is not None:
                db.delete(image)
    if quote.module_version == "v4":
        _invalidate_final_release(db, quote, reason="报价附件或导入资料已修改")
        quote.header_revision += 1
    section.status = "draft"
    section.revision += 1
    section.filled_by = user.display_name
    section.filled_at = now_text()
    section.review_comment = ""
    section.updated_at = now_text()
    try:
        _calculate_and_apply(db, quote, section, user)
    except CalculationInputError as error:
        _apply_uncalculated_state(db, quote, section, error=error)
    reason = f"import_confirm:{batch.import_type}:{effective_mode}:{batch.id}"
    _add_revision(db, quote, section, user, reason=reason)
    _invalidate_downstream_dependencies(
        db,
        quote,
        user,
        section.department,
        request,
        previous_dependency_hashes,
    )
    _derive_quote_status(db, quote)

    batch.status = "confirmed"
    batch.confirm_mode = effective_mode
    batch.confirmed_revision = section.revision
    batch.confirmed_by = user.id
    batch.confirmed_by_name = user.display_name
    batch.confirmed_at = now_text()
    _add_audit(
        db,
        quote,
        user,
        "import_confirm",
        department=section.department,
        detail=json.dumps(
            {
                "batch_id": batch.id,
                "import_type": batch.import_type,
                "mode": effective_mode,
                "source_sha256": batch.source_sha256,
                "source_workbook_attachment_id": source_workbook_attachment_id,
                "embedded_image_count": len(embedded_image_attachment_ids),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        old_revision=old_revision,
        new_revision=section.revision,
        reason=reason,
        request=request,
    )
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(batch)
    db.refresh(section)
    return InternalQuoteImportConfirmOut(batch=_import_out(batch), section=_section_out(section))


def _attachment_out(
    attachment: InternalQuoteAttachment,
    import_batch: InternalQuoteImportBatch | None = None,
) -> InternalQuoteAttachmentOut:
    return InternalQuoteAttachmentOut(
        pricing_component_id=(attachment.department[len(COMPONENT_IMAGE_PREFIX):] if attachment.department.startswith(COMPONENT_IMAGE_PREFIX) else ""),
        id=attachment.id,
        quote_id=attachment.quote_id,
        department=attachment.department,
        file_name=attachment.file_name,
        content_type=attachment.content_type,
        size_bytes=attachment.size_bytes,
        sha256=attachment.sha256,
        uploaded_by=attachment.uploaded_by,
        uploaded_by_name=attachment.uploaded_by_name,
        uploaded_at=attachment.uploaded_at,
        is_import_source=import_batch is not None,
        import_batch_id=import_batch.id if import_batch is not None else "",
        import_type=import_batch.import_type if import_batch is not None else "",
    )


def _can_access_attachment_department(
    user: AuthContext,
    quote: InternalQuote,
    department: str,
) -> bool:
    if department == "product-image" or department.startswith(COMPONENT_IMAGE_PREFIX):
        return True
    if any(
        has_permission_in_scope(user, permission, quote.factory_id, scope_department)
        for permission, scope_department in (
            ("internal_quote:sales_edit", "sales-business"),
            ("internal_quote:engineering_edit", "engineering"),
        )
    ):
        return True
    return any(
        has_permission_in_scope(
            user,
            f"internal_quote:{department}_edit",
            quote.factory_id,
            scope_department,
        )
        for scope_department in SECTION_DEPARTMENTS.get(department, ())
    )


def _ensure_attachment_access(
    user: AuthContext,
    quote: InternalQuote,
    department: str,
) -> None:
    if not _can_access_attachment_department(user, quote, department):
        raise HTTPException(status_code=403, detail="当前账号只能访问分配给本部门的报价资料")


@quote_write
def upload_attachment(
    db: Session,
    quote_id: str,
    department: str,
    file_name: str,
    content: bytes,
    user: AuthContext,
    request: Request | None = None,
) -> InternalQuoteAttachmentOut:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    ensure_section_permission(db, user, quote.factory_id, department, "edit")
    section = _get_section(db, quote.id, department)
    _ensure_section_participates(section)
    if section.status not in {"draft", "rejected"}:
        raise HTTPException(
            status_code=409,
            detail="当前分段已提交或审核完成，请先返回修改或合法重开后再上传附件",
        )
    clean_name = safe_file_name(file_name)
    _extension, content_type = _validate_attachment(clean_name, content)
    sha256 = digest(content)
    duplicate = db.scalar(
        select(InternalQuoteAttachment.id).where(
            InternalQuoteAttachment.quote_id == quote.id,
            InternalQuoteAttachment.department == department,
            InternalQuoteAttachment.sha256 == sha256,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="该分段已存在内容相同的附件")
    attachment = InternalQuoteAttachment(
        id=f"IQATT-{uuid4().hex}",
        quote_id=quote.id,
        factory_id=quote.factory_id,
        department=department,
        file_name=clean_name,
        content_type=content_type,
        size_bytes=len(content),
        sha256=sha256,
        content=content,
        uploaded_by=user.id,
        uploaded_by_name=user.display_name,
        uploaded_at=now_text(),
    )
    db.add(attachment)
    _add_audit(
        db,
        quote,
        user,
        "upload_attachment",
        department=department,
        detail=json.dumps(
            {"attachment_id": attachment.id, "file_name": clean_name, "sha256": sha256},
            ensure_ascii=False,
            sort_keys=True,
        ),
        request=request,
    )
    if quote.module_version == "v4":
        _invalidate_final_release(db, quote, reason="报价附件或导入资料已修改")
        quote.header_revision += 1
        quote.updated_at = now_text()
    db.commit()
    db.refresh(attachment)
    return _attachment_out(attachment)


@quote_write
def upload_product_image(
    db: Session,
    quote_id: str,
    file_name: str,
    content: bytes,
    user: AuthContext,
    request: Request | None = None,
    *, revision: int | None = None,
) -> InternalQuoteAttachmentOut:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    ensure_quote_permission(
        db,
        user,
        "internal_quote:create",
        quote.factory_id,
        ("sales-business", "engineering"),
    )
    if quote.status in {"final_reviewing", "fully_approved", "exported"}:
        raise HTTPException(status_code=409, detail="产品已提交审核或完成输出，不能更换主图")
    if revision is not None:
        _check_revision(quote.header_revision, revision, "报价资料")
    clean_name = safe_file_name(file_name)
    extension, content_type = _validate_attachment(clean_name, content)
    if extension not in IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="产品主图仅支持 JPG/JPEG/PNG/WEBP 图片")
    from PIL import Image
    try:
        with Image.open(BytesIO(content)) as image:
            image.verify()
    except Exception as error:
        raise HTTPException(400, "产品主图无法读取，请上传有效图片") from error
    sha256 = digest(content)
    duplicate = db.scalar(
        select(InternalQuoteAttachment.id).where(
            InternalQuoteAttachment.quote_id == quote.id,
            InternalQuoteAttachment.department == "product-image",
            InternalQuoteAttachment.sha256 == sha256,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="该产品已使用相同主图")
    attachment = InternalQuoteAttachment(
        id=f"IQATT-{uuid4().hex}",
        quote_id=quote.id,
        factory_id=quote.factory_id,
        department="product-image",
        file_name=clean_name,
        content_type=content_type,
        size_bytes=len(content),
        sha256=sha256,
        content=content,
        uploaded_by=user.id,
        uploaded_by_name=user.display_name,
        uploaded_at=now_text(),
    )
    db.add(attachment)
    _add_audit(
        db,
        quote,
        user,
        "upload_product_image",
        detail=json.dumps(
            {"attachment_id": attachment.id, "file_name": clean_name, "sha256": sha256},
            ensure_ascii=False,
            sort_keys=True,
        ),
        request=request,
    )
    if quote.module_version == "v4":
        _invalidate_final_release(db, quote, reason="报价附件或导入资料已修改")
        quote.header_revision += 1
        quote.updated_at = now_text()
    db.commit()
    db.refresh(attachment)
    return _attachment_out(attachment)


def _component_image_quote(db, quote_id, component_id, revision, user):
    quote = db.scalar(select(InternalQuote).where(InternalQuote.id == quote_id).with_for_update())
    if quote is None:
        raise HTTPException(404, "报价不存在")
    _ensure_active(quote)
    ensure_quote_permission(db, user, "internal_quote:create", quote.factory_id, ("sales-business", "engineering"))
    _check_revision(quote.header_revision, revision, "报价资料")
    if quote.status not in {"drafting", "rejected"} or quote.final_release_status in {"pending", "approved"}:
        raise HTTPException(409, "报价已提交或审核完成，请先退回修改后维护分项图片")
    if component_id not in {str(c["id"]) for c in quote_components(db, quote)}:
        raise HTTPException(400, "分项不属于当前 JustPlay 产品")
    return quote


@quote_write
def save_component_image(db, quote_id, component_id, revision, user, *, file_name="", content=None, request=None):
    quote = _component_image_quote(db, quote_id, component_id, revision, user)
    department = component_image_department(component_id)
    attachment = None
    if content is not None:
        clean_name = safe_file_name(file_name)
        extension, content_type = _validate_attachment(clean_name, content)
        if extension not in IMAGE_EXTENSIONS:
            raise HTTPException(400, "分项主图仅支持 JPG/JPEG/PNG/WEBP 图片")
        # Validate decoded image content as well as its filename before persistence.
        from PIL import Image
        try:
            with Image.open(BytesIO(content)) as image:
                image.verify()
        except Exception as error:
            raise HTTPException(400, "分项图片无法读取，请上传有效图片") from error
        attachment = InternalQuoteAttachment(
            id=f"IQATT-{uuid4().hex}", quote_id=quote.id, factory_id=quote.factory_id,
            department=department, file_name=clean_name, content_type=content_type,
            size_bytes=len(content), sha256=digest(content), content=content,
            uploaded_by=user.id, uploaded_by_name=user.display_name, uploaded_at=now_text(),
        )
    existing = db.scalars(select(InternalQuoteAttachment).where(
        InternalQuoteAttachment.quote_id == quote.id, InternalQuoteAttachment.department == department,
    )).all()
    for old in existing:
        db.delete(old)
    if attachment is not None:
        db.add(attachment)
    old_revision = quote.header_revision
    quote.header_revision += 1
    quote.updated_at = now_text()
    _invalidate_final_release(db, quote, reason="component_image_changed")
    # Header revision is part of the export identity, even for historical exports.
    for record in db.scalars(select(InternalQuoteExportFile).where(
        InternalQuoteExportFile.quote_id == quote.id, InternalQuoteExportFile.status == "current",
    )).all():
        record.status = "superseded"
        record.superseded_at = now_text()
    _add_audit(db, quote, user, "upload_component_image" if attachment else "delete_component_image",
               detail=canonical_json({"component_id": component_id, "attachment_id": attachment.id if attachment else "",
                                      "previous_attachment_ids": [a.id for a in existing]}),
               old_revision=old_revision, new_revision=quote.header_revision, request=request)
    db.commit()
    return _attachment_out(attachment) if attachment else {"deleted": True}


def list_attachments(
    db: Session,
    quote_id: str,
    department: str,
    user: AuthContext,
) -> list[InternalQuoteAttachmentOut]:
    quote = _get_quote(db, quote_id)
    ensure_quote_read(db, user, quote.factory_id)
    if department:
        _ensure_attachment_access(user, quote, department)
    statement = select(InternalQuoteAttachment).options(defer(InternalQuoteAttachment.content)).where(InternalQuoteAttachment.quote_id == quote.id)
    if department:
        statement = statement.where(InternalQuoteAttachment.department == department)
    statement = statement.order_by(InternalQuoteAttachment.uploaded_at.desc(), InternalQuoteAttachment.id.desc())
    attachments = [
        item for item in db.scalars(statement).all()
        if _can_access_attachment_department(user, quote, item.department)
    ]
    batches = list(db.scalars(
        select(InternalQuoteImportBatch)
        .where(
            InternalQuoteImportBatch.quote_id == quote.id,
            InternalQuoteImportBatch.status == "confirmed",
        )
        .order_by(InternalQuoteImportBatch.confirmed_at.desc(), InternalQuoteImportBatch.id.desc())
    ).all())
    source_batch_by_attachment_id: dict[str, InternalQuoteImportBatch] = {}
    for batch in batches:
        preview = _json_object(batch.preview_json)
        source_attachment_id = str(preview.get("source_workbook_attachment_id", ""))
        if source_attachment_id:
            source_batch_by_attachment_id.setdefault(source_attachment_id, batch)
            continue
        # Compatibility for imports confirmed before source attachment ids were
        # written into preview metadata.
        for attachment in attachments:
            if (
                attachment.department == batch.target_department
                and attachment.sha256 == batch.source_sha256
            ):
                source_batch_by_attachment_id.setdefault(attachment.id, batch)
                break
    return [
        _attachment_out(item, source_batch_by_attachment_id.get(item.id))
        for item in attachments
    ]


@quote_write
def delete_import_attachment(
    db: Session,
    quote_id: str,
    attachment_id: str,
    revision: int,
    user: AuthContext,
    request: Request | None = None,
) -> None:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    attachment = db.scalar(
        select(InternalQuoteAttachment)
        .where(
            InternalQuoteAttachment.id == attachment_id,
            InternalQuoteAttachment.quote_id == quote.id,
        )
        .with_for_update()
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    ensure_section_permission(db, user, quote.factory_id, attachment.department, "edit")
    section = _get_section(db, quote.id, attachment.department)
    _ensure_section_participates(section)
    _check_revision(section.revision, revision)
    if section.status not in MUTABLE_SECTION_STATUSES:
        raise HTTPException(status_code=409, detail="当前分段已提交或审核完成，请先返回修改或合法重开后再删除导入附件")

    candidate_batches = list(db.scalars(
        select(InternalQuoteImportBatch)
        .where(
            InternalQuoteImportBatch.quote_id == quote.id,
            InternalQuoteImportBatch.target_department == attachment.department,
            InternalQuoteImportBatch.status == "confirmed",
        )
        .with_for_update()
    ).all())
    batches = []
    for batch in candidate_batches:
        preview = _json_object(batch.preview_json)
        source_attachment_id = str(preview.get("source_workbook_attachment_id", ""))
        if source_attachment_id == attachment.id or (
            not source_attachment_id and batch.source_sha256 == attachment.sha256
        ):
            batches.append(batch)
    if not batches:
        raise HTTPException(status_code=409, detail="该附件不是结构化报价导入源文件，不能执行联动清除")

    previous_dependency_hashes = _downstream_dependency_hashes(db, quote, section.department)
    old_revision = section.revision
    cleared_payload, imported_image_ids = _clear_import_generated_payload(
        _json_object(section.payload_json),
        batches,
        all_batches=candidate_batches,
    )
    for batch in batches:
        packaging_id = _json_object(batch.preview_json).get("edu_packaging_attachment_id")
        if packaging_id:
            imported_image_ids.add(packaging_id)
        imported_image_ids.update(
            str(image_id) for image_id in _json_object(batch.preview_json).get("embedded_image_attachment_ids", [])
        )
    section.payload_json = canonical_json(cleared_payload)
    if quote.module_version == "v4":
        _invalidate_final_release(db, quote, reason="报价附件或导入资料已修改")
        quote.header_revision += 1
    section.status = "draft"
    section.revision += 1
    section.filled_by = user.display_name
    section.filled_at = now_text()
    section.review_comment = ""
    section.updated_at = now_text()
    try:
        _calculate_and_apply(db, quote, section, user)
    except CalculationInputError as error:
        _apply_uncalculated_state(db, quote, section, error=error)

    reason = f"import_attachment_delete:{','.join(batch.id for batch in batches)}"
    _add_revision(db, quote, section, user, reason=reason)
    _invalidate_downstream_dependencies(
        db,
        quote,
        user,
        section.department,
        request,
        previous_dependency_hashes,
    )
    _derive_quote_status(db, quote)

    for batch in batches:
        preview = _json_object(batch.preview_json)
        preview["deleted_attachment_id"] = attachment.id
        preview["deleted_by"] = user.id
        preview["deleted_at"] = now_text()
        batch.preview_json = canonical_json(preview)
        batch.status = "deleted"

    db.delete(attachment)
    if imported_image_ids:
        remaining_payloads = [
            _json_object(item.payload_json)
            for item in db.scalars(
                select(InternalQuoteSection).where(InternalQuoteSection.quote_id == quote.id)
            ).all()
        ]
        referenced_ids = set().union(*(_collect_attachment_ids(item) for item in remaining_payloads))
        for image_id in imported_image_ids - referenced_ids:
            image_attachment = db.scalar(
                select(InternalQuoteAttachment).where(
                    InternalQuoteAttachment.id == image_id,
                    InternalQuoteAttachment.quote_id == quote.id,
                )
            )
            if image_attachment is not None:
                db.delete(image_attachment)

    _add_audit(
        db,
        quote,
        user,
        "delete_import_attachment",
        department=section.department,
        detail=json.dumps(
            {
                "attachment_id": attachment.id,
                "file_name": attachment.file_name,
                "batch_ids": [batch.id for batch in batches],
                "import_types": sorted({batch.import_type for batch in batches}),
                "removed_image_attachment_ids": sorted(imported_image_ids),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        old_revision=old_revision,
        new_revision=section.revision,
        reason=reason,
        request=request,
    )
    db.commit()


@quote_write
def delete_supporting_attachment(
    db: Session, quote_id: str, attachment_id: str, revision: int,
    user: AuthContext, request: Request | None = None,
) -> None:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    attachment = db.get(InternalQuoteAttachment, attachment_id)
    if attachment is None or attachment.quote_id != quote.id:
        raise HTTPException(404, "附件不存在")
    ensure_section_permission(db, user, quote.factory_id, attachment.department, "edit")
    section = _get_section(db, quote.id, attachment.department)
    _ensure_section_participates(section)
    _check_revision(section.revision, revision)
    if section.status not in MUTABLE_SECTION_STATUSES:
        raise HTTPException(409, "当前分段已提交或审核完成，请先返回修改后删除附件")
    for batch in db.scalars(select(InternalQuoteImportBatch).where(InternalQuoteImportBatch.quote_id == quote_id,
            InternalQuoteImportBatch.preview_schema_version == "edu-bom-v1", InternalQuoteImportBatch.status == "confirmed")):
        if _json_object(batch.preview_json).get("edu_packaging_attachment_id") == attachment_id:
            raise HTTPException(409, "请通过工程部的导入 EDU 来模资料更换成套 BOM")
    listed = list_attachments(db, quote_id, attachment.department, user)
    if any(item.id == attachment_id and item.is_import_source for item in listed):
        raise HTTPException(409, "导入源文件必须使用联动删除，不能只删除文件")
    for row in db.scalars(select(InternalQuoteSection).where(InternalQuoteSection.quote_id == quote.id)):
        if attachment_id in _collect_attachment_ids(_json_object(row.payload_json)):
            raise HTTPException(409, "该图片仍被报价明细引用，请先移除明细中的图片引用并保存")
    old_revision = section.revision
    section.revision += 1
    section.updated_at = now_text()
    _add_revision(db, quote, section, user, reason="delete_supporting_attachment")
    _add_audit(db, quote, user, "delete_supporting_attachment", department=section.department,
               old_revision=old_revision, new_revision=section.revision,
               detail=json.dumps({"attachment_id": attachment.id, "file_name": attachment.file_name}, ensure_ascii=False),
               request=request)
    db.delete(attachment)
    if quote.module_version == "v4":
        _invalidate_final_release(db, quote, reason="报价附件或导入资料已修改")
        quote.header_revision += 1
        quote.updated_at = now_text()
    db.commit()


def get_attachment_download(
    db: Session,
    quote_id: str,
    attachment_id: str,
    user: AuthContext,
    request: Request | None = None,
) -> InternalQuoteAttachment:
    quote = _get_quote(db, quote_id)
    ensure_quote_read(db, user, quote.factory_id)
    attachment = db.scalar(
        select(InternalQuoteAttachment).where(
            InternalQuoteAttachment.id == attachment_id,
            InternalQuoteAttachment.quote_id == quote.id,
        )
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    _ensure_attachment_access(user, quote, attachment.department)
    _add_audit(
        db,
        quote,
        user,
        "download_attachment",
        department=attachment.department,
        detail=attachment.id,
        request=request,
    )
    db.commit()
    return attachment


def get_attachment_preview(
    db: Session,
    quote_id: str,
    attachment_id: str,
    user: AuthContext,
) -> InternalQuoteAttachment:
    quote = _get_quote(db, quote_id)
    ensure_quote_read(db, user, quote.factory_id)
    attachment = db.scalar(
        select(InternalQuoteAttachment).where(
            InternalQuoteAttachment.id == attachment_id,
            InternalQuoteAttachment.quote_id == quote.id,
        )
    )
    if attachment is None:
        raise HTTPException(status_code=404, detail="附件不存在")
    _ensure_attachment_access(user, quote, attachment.department)
    if Path(attachment.file_name).suffix.lower() not in ATTACHMENT_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail="该附件不支持在线预览")
    return attachment


def _preview_cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _trim_preview_rows(rows: list[list[Any]]) -> tuple[list[list[Any]], int]:
    while rows and not any(value not in (None, "") for value in rows[-1]):
        rows.pop()
    total_columns = max((len(row) for row in rows), default=0)
    while total_columns and all(
        len(row) < total_columns or row[total_columns - 1] in (None, "")
        for row in rows
    ):
        total_columns -= 1
    return [row[:total_columns] for row in rows], total_columns


def _xlsx_content_preview(attachment: InternalQuoteAttachment) -> InternalQuoteAttachmentContentPreviewOut:
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(attachment.content), read_only=True, data_only=True)
    sheets: list[InternalQuoteAttachmentPreviewSheetOut] = []
    try:
        for worksheet in workbook.worksheets:
            total_rows = int(worksheet.max_row or 0)
            total_columns = int(worksheet.max_column or 0)
            rows = [
                [_preview_cell(value) for value in row]
                for row in worksheet.iter_rows(
                    min_row=1,
                    max_row=min(total_rows, 200),
                    min_col=1,
                    max_col=min(total_columns, 40),
                    values_only=True,
                )
            ] if total_rows and total_columns else []
            rows, _ = _trim_preview_rows(rows)
            sheets.append(InternalQuoteAttachmentPreviewSheetOut(
                name=worksheet.title,
                rows=rows,
                total_rows=total_rows,
                total_columns=total_columns,
                truncated=total_rows > 200 or total_columns > 40,
            ))
    finally:
        workbook.close()
    return InternalQuoteAttachmentContentPreviewOut(
        file_name=attachment.file_name,
        kind="excel",
        sheets=sheets,
    )


def _xls_content_preview(attachment: InternalQuoteAttachment) -> InternalQuoteAttachmentContentPreviewOut:
    import xlrd

    workbook = xlrd.open_workbook(file_contents=attachment.content, on_demand=True)
    sheets: list[InternalQuoteAttachmentPreviewSheetOut] = []
    try:
        for worksheet in workbook.sheets():
            total_rows = int(worksheet.nrows)
            total_columns = int(worksheet.ncols)
            rows = [
                [_preview_cell(worksheet.cell_value(row_index, column_index)) for column_index in range(min(total_columns, 40))]
                for row_index in range(min(total_rows, 200))
            ]
            rows, _ = _trim_preview_rows(rows)
            sheets.append(InternalQuoteAttachmentPreviewSheetOut(
                name=worksheet.name,
                rows=rows,
                total_rows=total_rows,
                total_columns=total_columns,
                truncated=total_rows > 200 or total_columns > 40,
            ))
    finally:
        workbook.release_resources()
    return InternalQuoteAttachmentContentPreviewOut(
        file_name=attachment.file_name,
        kind="excel",
        sheets=sheets,
    )


def _docx_content_preview(attachment: InternalQuoteAttachment) -> InternalQuoteAttachmentContentPreviewOut:
    from docx import Document

    document = Document(BytesIO(attachment.content))
    paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            text = " ｜ ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if text:
                paragraphs.append(text)
    truncated = len(paragraphs) > 500
    return InternalQuoteAttachmentContentPreviewOut(
        file_name=attachment.file_name,
        kind="word",
        paragraphs=paragraphs[:500],
        warnings=["文档内容较长，当前仅显示前 500 段；完整内容请下载原文件。"] if truncated else [],
    )


def _legacy_doc_content_preview(attachment: InternalQuoteAttachment) -> InternalQuoteAttachmentContentPreviewOut:
    decoded = attachment.content.decode("utf-16le", errors="ignore")
    candidates = re.findall(r"[\u3400-\u9fffA-Za-z0-9，。；：、（）()《》“”‘’\-_/ .]{4,}", decoded)
    paragraphs = []
    for candidate in candidates:
        text = re.sub(r"\s+", " ", candidate).strip(" \x00")
        if text and text not in paragraphs:
            paragraphs.append(text)
        if len(paragraphs) >= 500:
            break
    return InternalQuoteAttachmentContentPreviewOut(
        file_name=attachment.file_name,
        kind="word",
        paragraphs=paragraphs,
        warnings=["旧版 DOC 采用只读文本提取预览，原始排版、图片和部分文字可能无法还原；请下载原文件核对。"],
    )


def get_attachment_content_preview(
    db: Session,
    quote_id: str,
    attachment_id: str,
    user: AuthContext,
) -> InternalQuoteAttachmentContentPreviewOut:
    attachment = get_attachment_preview(db, quote_id, attachment_id, user)
    extension = Path(attachment.file_name).suffix.lower()
    try:
        if extension in {".xlsx", ".xlsm"}:
            return _xlsx_content_preview(attachment)
        if extension == ".xls":
            return _xls_content_preview(attachment)
        if extension == ".docx":
            return _docx_content_preview(attachment)
        if extension == ".doc":
            return _legacy_doc_content_preview(attachment)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="附件内容无法解析，请下载原文件核对") from exc
    raise HTTPException(status_code=415, detail="该附件使用原文件在线预览")


def _export_out(record: InternalQuoteExportFile) -> InternalQuoteExportFileOut:
    return InternalQuoteExportFileOut(
        id=record.id,
        quote_id=record.quote_id,
        file_name=record.file_name,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        sha256=record.sha256,
        section_revisions={
            str(key): int(value)
            for key, value in _json_object(record.section_revisions_json).items()
        },
        status=record.status,
        template_version=record.template_version,
        formula_version=record.formula_version,
        reference_snapshot_id=record.reference_snapshot_id,
        header_revision=record.header_revision,
        release_stage=record.release_stage,
        export_manifest=_json_object(record.export_manifest_json),
        exported_by=record.exported_by,
        exported_by_name=record.exported_by_name,
        exported_at=record.exported_at,
        superseded_at=record.superseded_at,
    )


def _ensure_export_permission(db: Session, quote: InternalQuote, user: AuthContext) -> None:
    ensure_quote_permission(
        db,
        user,
        "internal_quote:export",
        quote.factory_id,
        ("sales-business",),
    )


def _supersede_outdated_exports(
    db: Session,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
) -> None:
    current_revisions = {section.department: section.revision for section in sections}
    records = db.scalars(
        select(InternalQuoteExportFile).options(defer(InternalQuoteExportFile.content)).where(
            InternalQuoteExportFile.quote_id == quote.id,
            InternalQuoteExportFile.status == "current",
        )
    ).all()
    timestamp = now_text()
    superseded_ids: list[str] = []
    for record in records:
        stored_revisions = {
            str(key): int(value)
            for key, value in _json_object(record.section_revisions_json).items()
        }
        if (
            record.header_revision != quote.header_revision
            or record.reference_snapshot_id != quote.reference_snapshot_id
            or record.formula_version != quote.formula_version
            or stored_revisions != current_revisions
        ):
            record.status = "superseded"
            record.superseded_at = timestamp
            superseded_ids.append(record.id)
    if superseded_ids:
        handoffs = db.scalars(
            select(InternalQuoteArtifactHandoff).where(
                InternalQuoteArtifactHandoff.export_id.in_(superseded_ids),
                InternalQuoteArtifactHandoff.status.in_(("available", "consumed")),
            )
        ).all()
        for handoff in handoffs:
            handoff.status = "revoked"
            handoff.revoked_at = timestamp
            handoff.revoke_reason = "内部报价 revision、参考快照或公式版本已变化"


def _export_sections(db: Session, quote: InternalQuote) -> list[InternalQuoteSection]:
    return db.scalars(
        select(InternalQuoteSection)
        .where(InternalQuoteSection.quote_id == quote.id)
        .order_by(InternalQuoteSection.id)
    ).all()


def _ensure_export_sections_ready(
    sections: list[InternalQuoteSection],
    *, editable_output: bool = False,
) -> None:
    required = [section for section in sections if section.is_required]
    incomplete = [
        section.department
        for section in required
        if section.status not in ({"draft", "rejected"} if editable_output else {"approved", "sealed", "not_applicable"})
        or (editable_output and (not section.filled_at or not _json_object(section.payload_json)))
    ]
    invalid = [
        section.department
        for section in required
        if (editable_output or section.status in {"approved", "sealed"})
        and (
            section.calculation_status != "valid"
            or section.dependency_status != "current"
        )
    ]
    if incomplete or invalid:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "所有必需分段通过且计算有效后才能生成 XLSX",
                "incomplete_sections": incomplete,
                "invalid_calculations": invalid,
            },
        )


def _quote_layout_version(quote):
    from app.services.internal_quote_edu_bom import is_edu
    return WORKBOOK_LAYOUT_VERSION + "-edu2" if is_edu(quote.factory_id, quote.customer) else WORKBOOK_LAYOUT_VERSION


def _export_matches_current_state(
    record: InternalQuoteExportFile,
    quote: InternalQuote,
    sections: list[InternalQuoteSection],
    *,
    require_layout: bool = True,
) -> bool:
    manifest = _json_object(record.export_manifest_json)
    section_revisions = {section.department: section.revision for section in sections}
    section_hashes = {section.department: section.calculation_hash for section in sections}
    if require_layout and (
        manifest.get("workbook_layout_version") != _quote_layout_version(quote)
        or manifest.get("export_file_name_version") != EXPORT_FILE_NAME_VERSION
    ):
        return False
    return (
        record.formula_version == quote.formula_version
        and record.reference_snapshot_id == quote.reference_snapshot_id
        and record.header_revision == quote.header_revision
        and _json_object(record.section_revisions_json) == section_revisions
        and manifest.get("section_revisions") == section_revisions
        and manifest.get("section_calculation_hashes") == section_hashes
        and str(manifest.get("final_release_revision") or "0")
        == str(quote.final_release_revision)
    )


def _handoff_manifest(
    quote: InternalQuote,
    record: InternalQuoteExportFile,
) -> dict[str, object]:
    export_manifest = _json_object(record.export_manifest_json)
    return {
        "schema_version": "internal-quote-handoff-v1",
        "quote_id": quote.id,
        "quote_no": quote.quote_no,
        "version_label": quote.version_label,
        "customer": quote.customer,
        "product_name": quote.product_name,
        "qty": quote.qty,
        "target_customer_price": quote.target_customer_price,
        "release_revision": quote.final_release_revision,
        "release_manifest_sha256": export_manifest.get("final_release_manifest_sha256", ""),
        "export_id": record.id,
        "file_name": record.file_name,
        "file_sha256": record.sha256,
        "template_version": record.template_version,
        "workbook_layout_version": export_manifest.get("workbook_layout_version", ""),
        "export_file_name_version": export_manifest.get("export_file_name_version", ""),
        "formula_version": record.formula_version,
        "reference_snapshot_id": record.reference_snapshot_id,
        "section_revisions": _json_object(record.section_revisions_json),
    }


def _create_artifact_handoff(
    db: Session,
    quote: InternalQuote,
    record: InternalQuoteExportFile,
    user: AuthContext,
) -> InternalQuoteArtifactHandoff:
    existing = db.scalar(
        select(InternalQuoteArtifactHandoff).where(
            InternalQuoteArtifactHandoff.export_id == record.id
        )
    )
    if existing is not None:
        return existing
    handoff_manifest = _handoff_manifest(quote, record)
    handoff = InternalQuoteArtifactHandoff(
        id=f"IQHAND-{uuid4().hex}",
        quote_id=quote.id,
        export_id=record.id,
        factory_id=quote.factory_id,
        customer=quote.customer,
        quote_no=quote.quote_no,
        version_label=quote.version_label,
        release_revision=quote.final_release_revision,
        status="available",
        artifact_manifest_json=canonical_json(handoff_manifest),
        created_by=user.id,
        created_by_name=user.display_name,
        created_at=now_text(),
        consumed_by="",
        consumed_by_name="",
        consumed_at="",
        consumer_reference="",
        revoked_at="",
        revoke_reason="",
    )
    db.add(handoff)
    return handoff


@quote_write
def create_controlled_export(
    db: Session,
    quote_id: str,
    user: AuthContext,
    request: Request | None = None,
    *, commit: bool = True, prepared_direct_output: bool = False,
) -> InternalQuoteExportFileOut:
    quote = _get_quote(db, quote_id)
    _ensure_export_permission(db, quote, user)
    if quote.module_version == "v4" and quote.final_release_status == "output" and not prepared_direct_output:
        from types import SimpleNamespace
        from app.services.internal_quote_alternatives import issue_alternative
        # The old download action must not generate a different layout/content
        # under an existing output's release revision and customer handoff.
        return issue_alternative(db, quote_id, SimpleNamespace(revision=quote.header_revision),
                                 user, request, commit=commit)
    direct = quote.module_version == "v4" and quote.final_release_status in {"issued", "output"}
    if quote.module_version == "v4" and not direct:
        raise HTTPException(409, "请使用直接输出生成当前报价")
    if direct and quote.final_release_status == "issued":
        existing_records = db.scalars(select(InternalQuoteExportFile).where(
            InternalQuoteExportFile.quote_id == quote.id,
            InternalQuoteExportFile.release_stage == "p4_direct_issued",
        ).order_by(InternalQuoteExportFile.exported_at.desc(), InternalQuoteExportFile.id.desc()))
        for existing in existing_records:
            if _json_object(existing.export_manifest_json).get("final_release_revision") == quote.final_release_revision:
                return _export_out(existing)
        if not prepared_direct_output:
            raise HTTPException(409, "冻结版本缺少对应原输出文件，请核查历史文件，不能重新生成历史报价")
    _ensure_active(quote)
    sections = _export_sections(db, quote)
    ensure_molding_projection_current(db, quote, sections)
    ensure_quote_formula_current(quote, sections)
    _ensure_export_sections_ready(sections, editable_output=direct and quote.final_release_status == "output")
    ensure_current_molding_pricing(db, quote, sections)
    attachments = db.scalars(
        select(InternalQuoteAttachment)
        .where(InternalQuoteAttachment.quote_id == quote.id)
        .order_by(
            InternalQuoteAttachment.uploaded_at,
            InternalQuoteAttachment.id,
        )
    ).all()
    is_final_release = direct or (
        quote.status in {"fully_approved", "exported"}
        and quote.final_release_status == "approved"
        and quote.final_release_revision > 0
    )
    existing_handoff: InternalQuoteArtifactHandoff | None = None
    layout_refresh = False
    if is_final_release:
        current_exports = db.scalars(
            select(InternalQuoteExportFile)
            .where(
                InternalQuoteExportFile.quote_id == quote.id,
                InternalQuoteExportFile.status == "current",
                InternalQuoteExportFile.release_stage == ("p4_direct_issued" if direct else "p4_final_approved"),
            )
            .order_by(
                InternalQuoteExportFile.exported_at.desc(),
                InternalQuoteExportFile.id.desc(),
            )
        ).all()
        for current_export in current_exports:
            if _export_matches_current_state(current_export, quote, sections):
                return _export_out(current_export)
        existing_handoff = db.scalar(
            select(InternalQuoteArtifactHandoff).where(
                InternalQuoteArtifactHandoff.quote_id == quote.id,
                InternalQuoteArtifactHandoff.release_revision == quote.final_release_revision,
            )
        )
        if existing_handoff is not None:
            existing_export = db.get(InternalQuoteExportFile, existing_handoff.export_id)
            if existing_export is not None and existing_export.release_stage == "p4_final_approved":
                if _export_matches_current_state(existing_export, quote, sections):
                    return _export_out(existing_export)
                # The final-release business payload remains immutable.  A
                # presentation-only refresh gets a new export record while the
                # one-per-release customer handoff continues to reference its
                # original, structurally compatible P4 v2 artifact.
                layout_refresh = _export_matches_current_state(
                    existing_export,
                    quote,
                    sections,
                    require_layout=False,
                )
    release_stage = "p4_direct_issued" if direct else "p4_final_approved" if is_final_release else "p3_section_approved"
    template_version = P4_TEMPLATE_VERSION if is_final_release else P3_TEMPLATE_VERSION
    _supersede_outdated_exports(db, quote, sections)
    section_revisions = {section.department: section.revision for section in sections}
    manifest = {
        "template_version": template_version,
        "workbook_layout_version": _quote_layout_version(quote),
        "export_file_name_version": EXPORT_FILE_NAME_VERSION,
        "formula_version": quote.formula_version,
        "reference_snapshot_id": quote.reference_snapshot_id,
        "header_revision": quote.header_revision,
        "target_customer_price": quote.target_customer_price,
        "section_revisions": section_revisions,
        "section_calculation_hashes": {
            section.department: section.calculation_hash for section in sections
        },
        "release_stage": release_stage,
        "source_frozen": quote.final_release_status == "issued" if direct else is_final_release,
        "issued_by_name": str(_json_object(quote.final_submission_manifest_json).get("issued_by_name", "")) if direct else "",
        "issued_at": str(_json_object(quote.final_submission_manifest_json).get("issued_at", "")) if direct else "",
        "p4_final_release_required": not is_final_release,
        "final_release_revision": quote.final_release_revision if is_final_release else 0,
        "final_release_manifest_sha256": (
            str(_json_object(quote.final_submission_manifest_json).get("manifest_sha256", ""))
            if is_final_release
            else ""
        ),
        "final_submitted_by": quote.final_submitted_by if is_final_release else "",
        "final_submitted_by_name": quote.final_submitted_by_name if is_final_release else "",
        "final_submitted_at": quote.final_submitted_at if is_final_release else "",
        "final_reviewed_by": quote.final_reviewed_by if is_final_release else "",
        "final_reviewed_by_name": quote.final_reviewed_by_name if is_final_release else "",
        "final_reviewed_at": quote.final_reviewed_at if is_final_release else "",
        "spreadsheet_attachments": [
            {"id": attachment.id, "department": attachment.department,
             "file_name": attachment.file_name, "sha256": attachment.sha256}
            for attachment in attachments
            if Path(attachment.file_name).suffix.lower() in IMPORT_EXTENSIONS
        ],
        "source_spreadsheet_attachments": [
            {
                "id": attachment.id,
                "department": attachment.department,
                "file_name": attachment.file_name,
                "sha256": attachment.sha256,
            }
            for attachment in attachments
            if Path(attachment.file_name).suffix.lower() in IMPORT_EXTENSIONS
        ],
    }
    edu_batch = db.scalar(select(InternalQuoteImportBatch).where(
        InternalQuoteImportBatch.quote_id == quote.id,
        InternalQuoteImportBatch.status == "confirmed",
        InternalQuoteImportBatch.preview_schema_version == "edu-bom-v1",
    ))
    if edu_batch:
        pair = _json_object(edu_batch.preview_json)
        manifest["edu_original_ids"] = [pair["source_workbook_attachment_id"], pair["edu_packaging_attachment_id"]]
    manifest["manifest_sha256"] = content_hash(manifest)
    reference_set = db.scalar(
        select(InternalQuoteReferenceSet).where(
            InternalQuoteReferenceSet.id == quote.reference_snapshot_id,
            InternalQuoteReferenceSet.quote_id == quote.id,
        )
    )
    reference_snapshot = _json_object(reference_set.snapshot_json) if reference_set else {}
    cost_context = _cost_context(db, quote)
    rr2_cost_summary = _rr2_cost_summary(
        sections,
        cost_context,
        reference_snapshot,
        quote.qty,
        factory_id=quote.factory_id, customer=quote.customer,
    )
    content = build_internal_quote_workbook(
        quote,
        sections,
        manifest,
        reference_snapshot,
        rr2_cost_summary,
        cost_context,
        attachments,
    )
    exported_at = now_text()
    record = InternalQuoteExportFile(
        id=f"IQEXP-{uuid4().hex}",
        quote_id=quote.id,
        factory_id=quote.factory_id,
        file_name=internal_quote_export_file_name(quote, exported_at),
        content_type=EXPORT_CONTENT_TYPE,
        size_bytes=len(content),
        sha256=digest(content),
        section_revisions_json=canonical_json(section_revisions),
        status="current",
        content=content,
        template_version=template_version,
        formula_version=quote.formula_version,
        reference_snapshot_id=quote.reference_snapshot_id,
        header_revision=quote.header_revision,
        release_stage=release_stage,
        export_manifest_json=canonical_json(manifest),
        exported_by=user.id,
        exported_by_name=user.display_name,
        exported_at=exported_at,
        superseded_at="",
    )
    previous = db.scalars(
        select(InternalQuoteExportFile).where(
            InternalQuoteExportFile.quote_id == quote.id,
            InternalQuoteExportFile.status == "current",
        )
    ).all()
    for item in previous:
        if (
            layout_refresh
            and existing_handoff is not None
            and existing_handoff.status == "consumed"
            and item.id == existing_handoff.export_id
        ):
            # A consumed customer handoff is immutable.  Keep its exact P4
            # artifact current alongside the presentation-refreshed workbook.
            continue
        item.status = "superseded"
        item.superseded_at = now_text()
        handoffs = db.scalars(
            select(InternalQuoteArtifactHandoff).where(
                InternalQuoteArtifactHandoff.export_id == item.id,
                InternalQuoteArtifactHandoff.status.in_(("available", "consumed")),
            )
        ).all()
        for handoff in handoffs:
            if layout_refresh and existing_handoff is not None and handoff.id == existing_handoff.id:
                continue
            handoff.status = "revoked"
            handoff.revoked_at = now_text()
            handoff.revoke_reason = "已生成后续内部报价导出文件"
    db.add(record)
    db.flush()
    if is_final_release and existing_handoff is None:
        _create_artifact_handoff(db, quote, record, user)
    elif (
        is_final_release
        and layout_refresh
        and existing_handoff is not None
        and existing_handoff.status == "available"
    ):
        existing_handoff.export_id = record.id
        existing_handoff.artifact_manifest_json = canonical_json(
            _handoff_manifest(quote, record)
        )
    if is_final_release and not (direct and quote.final_release_status == "output"):
        quote.status = "exported"
        quote.updated_at = now_text()
    _add_audit(
        db,
        quote,
        user,
        "export",
        detail=json.dumps(
            {
                "export_id": record.id,
                "sha256": record.sha256,
                "release_stage": record.release_stage,
                "workbook_layout_version": _quote_layout_version(quote),
                "layout_refresh": layout_refresh,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        request=request,
    )
    if commit:
        db.commit()
        db.refresh(record)
    else:
        db.flush()
    return _export_out(record)


def get_engineering_export_options(db: Session, quote_id: str, user: AuthContext) -> dict[str, Any]:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    _ensure_export_permission(db, quote, user)
    sections = _export_sections(db, quote)
    electronic = next((section for section in sections if section.department == "electronic"), None)
    return {"header_revision": quote.header_revision, "electronic_revision": electronic.revision if electronic else 0,
            "items": engineering_electronic_options(electronic)}


@quote_write
def create_engineering_workbook_export(
    db: Session,
    quote_id: str,
    user: AuthContext,
    request: Request | None = None,
    *,
    electronic_selection: list[str] | None = None,
    header_revision: int | None = None,
    electronic_revision: int | None = None,
) -> EngineeringWorkbookDownload:
    quote = _get_quote(db, quote_id)
    _ensure_active(quote)
    _ensure_export_permission(db, quote, user)
    sections = _export_sections(db, quote)
    ensure_molding_projection_current(db, quote, sections)
    _ensure_export_sections_ready(sections)
    if electronic_selection is not None:
        electronic = next((section for section in sections if section.department == "electronic"), None)
        if header_revision is None or electronic_revision is None:
            raise HTTPException(400, "电子筛选缺少报价版本，请重新打开导出筛选")
        _check_revision(quote.header_revision, header_revision)
        _check_revision(electronic.revision if electronic else 0, electronic_revision)
        choices = {item["id"] for item in engineering_electronic_options(electronic)}
        if len(set(electronic_selection)) != len(electronic_selection) or not set(electronic_selection) <= choices:
            raise HTTPException(400, "电子筛选包含无效或重复的明细，请重新选择")
    content = build_internal_quote_engineering_workbook(quote, sections, set(electronic_selection) if electronic_selection is not None else None)
    download = EngineeringWorkbookDownload(
        file_name=safe_file_name(
            f"{quote.quote_no}_{quote.version_label}_工程资料.xlsx"
        ),
        content_type=EXPORT_CONTENT_TYPE,
        content=content,
        sha256=digest(content),
        template_version=ENGINEERING_WORKBOOK_TEMPLATE_VERSION,
    )
    _add_audit(
        db,
        quote,
        user,
        "engineering_data_export",
        detail=json.dumps(
            {
                "file_name": download.file_name,
                "sha256": download.sha256,
                "template_version": download.template_version,
                "electronic_selection": electronic_selection,
                "section_revisions": {
                    section.department: section.revision for section in sections
                },
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        request=request,
    )
    db.commit()
    return download


def list_export_files(
    db: Session,
    quote_id: str,
    user: AuthContext,
) -> list[InternalQuoteExportFileOut]:
    quote = _get_quote(db, quote_id)
    ensure_quote_read(db, user, quote.factory_id)
    # Export history is read-only quote metadata. Keep legacy status
    # reconciliation for local exporters, but never mutate foreign data while
    # serving a cross-factory read-only request.
    if has_permission_in_scope(
        user,
        "internal_quote:export",
        quote.factory_id,
        "sales-business",
    ):
        sections = _export_sections(db, quote)
        _supersede_outdated_exports(db, quote, sections)
        db.commit()
    records = db.scalars(
        select(InternalQuoteExportFile).options(defer(InternalQuoteExportFile.content))
        .where(InternalQuoteExportFile.quote_id == quote.id)
        .order_by(InternalQuoteExportFile.exported_at.desc(), InternalQuoteExportFile.id.desc())
    ).all()
    return [_export_out(record) for record in records]


def get_export_download(
    db: Session,
    quote_id: str,
    export_id: str,
    user: AuthContext,
    request: Request | None = None,
) -> InternalQuoteExportFile:
    quote = _get_quote(db, quote_id)
    _ensure_export_permission(db, quote, user)
    sections = _export_sections(db, quote)
    _supersede_outdated_exports(db, quote, sections)
    record = db.scalar(
        select(InternalQuoteExportFile).where(
            InternalQuoteExportFile.id == export_id,
            InternalQuoteExportFile.quote_id == quote.id,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="导出文件不存在")
    _add_audit(
        db,
        quote,
        user,
        "download_export",
        detail=record.id,
        request=request,
    )
    db.commit()
    return record
