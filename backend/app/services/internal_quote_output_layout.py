"""Output-layout reads, non-persisting previews and atomic source-field edits."""
import hashlib
from pathlib import Path
from uuid import uuid4
from decimal import Decimal, InvalidOperation
from copy import deepcopy
from typing import Literal

from fastapi import HTTPException, Request, Response
from openpyxl import Workbook
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.models.internal_quote import InternalQuoteAlternative, InternalQuoteAttachment, InternalQuoteSection, InternalQuoteImportBatch
from app.schemas.internal_quote import InternalQuoteCostPreviewRequest, InternalQuoteWholeProductSaveRequest
from app.services.auth import AuthContext
from app.services.internal_quote import (
    ALL_QUOTE_DEPARTMENTS, MUTABLE_SECTION_STATUSES, _cost_context, _find_reference_set,
    _get_quote, _json_object, _rr2_cost_summary, ensure_quote_permission,
    ensure_section_permission, preview_quote_costs, quote_write, save_whole_product_sections,
    _project_molding_parts, _molding_projection_warning,
    _projection_pending, _authoritative_factory_quote, _pricing_completeness, _detached_sections,
)
from app.services.internal_quote_calculator import canonical_json, decimal_text
from app.services.internal_quote_rules import pending_indonesia_freight
from app.services.internal_quote_artifacts import _can_access_attachment_department
from app.services.internal_quote_document import document_archive
from app.services.internal_quote_excel import build_internal_quote_workbook_model, _append_spreadsheet_attachment_sheets
from app.services.internal_quote_output_fields import source_groups, _bind_aggregate_cells
from app.services.internal_quote_workbook_view import WorkbookValues, serialize_workbook


# A different running build must always render its own formulas and presentation.
_PREVIEW_GENERATION = uuid4().hex


def _revalidate(request, response, identity):
    tag = '"' + hashlib.sha256(canonical_json([_PREVIEW_GENERATION, identity]).encode()).hexdigest() + '"'
    headers = {"ETag": tag, "Cache-Control": "private, no-cache", "Vary": "Cookie, Authorization"}
    response.headers.update(headers)
    tags = [item.strip().removeprefix("W/") for item in request.headers.get("if-none-match", "").split(",")]
    if tag in tags or "*" in tags:
        return Response(status_code=304, headers=headers)
    return None


def _visible_attachments(db, quote, user):
    records = db.scalars(select(InternalQuoteAttachment).where(
        InternalQuoteAttachment.quote_id == quote.id,
    ).options(defer(InternalQuoteAttachment.content)).order_by(InternalQuoteAttachment.uploaded_at, InternalQuoteAttachment.id))
    return [a for a in records if _can_access_attachment_department(user, quote, a.department)]


def _source_workbooks(attachments):
    seen = set()
    result = []
    for attachment in attachments:
        if Path(attachment.file_name).suffix.lower() in {".xlsx", ".xlsm", ".xls"} and attachment.sha256 not in seen:
            seen.add(attachment.sha256)
            result.append({"id": attachment.id, "file_name": attachment.file_name,
                           "department": attachment.department, "sha256": attachment.sha256})
    return result


def get_output_source_sheets(db, quote_id, attachment_id, user, request, response):
    quote = _get_quote(db, quote_id)
    ensure_quote_permission(db, user, "internal_quote:summary_read", quote.factory_id, ALL_QUOTE_DEPARTMENTS)
    attachment = db.scalar(select(InternalQuoteAttachment).options(defer(InternalQuoteAttachment.content)).where(
        InternalQuoteAttachment.quote_id == quote.id, InternalQuoteAttachment.id == attachment_id))
    if attachment is None or not _can_access_attachment_department(user, quote, attachment.department):
        raise HTTPException(404, "找不到此报价中的原表")
    sources = _source_workbooks([attachment])
    if not sources:
        raise HTTPException(415, "请选择 Excel 原表")
    cached = _revalidate(request, response, [quote.id, sources])
    if cached is not None:
        return cached
    book = Workbook()
    try:
        book.remove(book.active)
        _append_spreadsheet_attachment_sheets(book, [attachment], cached_values_only=True)
        sheets, _ = serialize_workbook(book, compact=True)
    finally:
        book.close()
    return {"sha256": attachment.sha256, "sheets": sheets}


class PriceAnnotationEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=3000)
    image_attachment_ids: list[str] = Field(default_factory=list, max_length=4)
    new_images: list[str] = Field(default_factory=list, max_length=4)


class OutputCellEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_id: str = Field(min_length=1, max_length=512)
    value: StrictStr | StrictInt | StrictFloat | None
    annotation: PriceAnnotationEdit | None = None
    freight_entered: StrictBool = False
    adjustment_mode: Literal["formula", "per_piece", "per_carton"] | None = None


class OutputLayoutEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_token: str = Field(min_length=64, max_length=64)
    edits: list[OutputCellEdit] = Field(min_length=1, max_length=2000)


def _load(db, quote_id, user):
    quote = _get_quote(db, quote_id)
    ensure_quote_permission(db, user, "internal_quote:summary_read", quote.factory_id, ALL_QUOTE_DEPARTMENTS)
    sections = list(db.scalars(select(InternalQuoteSection).where(InternalQuoteSection.quote_id == quote_id)).all())
    reference = _find_reference_set(db, quote)
    if reference is None:
        raise HTTPException(409, "报价缺少参考资料，请返回填写页重新读取")
    alternative = db.get(InternalQuoteAlternative, quote_id)
    archive = document_archive(db, quote)
    locked = bool(quote.status in {"archived", "exported", "released", "final_pending", "final_reviewing", "fully_approved"}
                  or quote.final_release_status in {"issued", "approved", "pending"}
                  or archive or (alternative and alternative.archived))
    identity = [quote.id, quote.header_revision, quote.reference_snapshot_id, quote.status, quote.final_release_status,
                bool(alternative and alternative.archived), archive, reference.sha256,
                [(s.department, s.revision, s.status, s.is_required, s.payload_json, s.calculation_json,
                  s.calculation_status, s.dependency_status) for s in sorted(sections, key=lambda s: s.department)]]
    token = hashlib.sha256(canonical_json(identity).encode()).hexdigest()
    editable = set()
    if not locked:
        for section in sections:
            if not section.is_required or section.status not in MUTABLE_SECTION_STATUSES:
                continue
            try:
                ensure_section_permission(db, user, quote.factory_id, section.department, "edit")
                editable.add(section.department)
            except HTTPException as error:
                if error.status_code != 403:
                    raise
    return quote, sections, reference, token, editable


def _prepare(db, quote_id, request, user, *, persist_images=False):
    quote, sections, reference, token, editable = _load(db, quote_id, user)
    if token != request.base_token:
        raise HTTPException(409, "报价已发生变化，当前表格修改尚未保存。请重新读取并核对后再修改")
    if _projection_pending(db, quote, sections):
        raise HTTPException(409, _molding_projection_warning()["message"] + "请先返回填写页同步，再修改输出表格。")
    snapshot = _json_object(reference.snapshot_json)
    fields = {field["id"]: (group, field) for group in source_groups(sections, quote.region_code, snapshot) for field in group["fields"]}
    by_code = {s.department: s for s in sections}
    payloads, seen = {}, set()
    adjustments = []
    if sum(len(image) for edit in request.edits if edit.annotation for image in edit.annotation.new_images) > 14_000_000:
        raise HTTPException(400, "本次调价截图合计过大，请分批保存（总计不超过 10 MB）")
    for edit in request.edits:
        if edit.field_id in seen or edit.field_id not in fields:
            raise HTTPException(400, "只允许修改现有名称和原始单价；新增、删除请返回填写页")
        seen.add(edit.field_id)
        group, field = fields[edit.field_id]
        code = group["section"]
        ensure_section_permission(db, user, quote.factory_id, code, "edit")
        if code not in editable:
            raise HTTPException(409, "当前方案版本或部门已锁定，请返回填写页处理或复制新版本")
        freight = quote.module_version == "v4" and edit.field_id == "sales:indonesia_freight_hkd"
        freight_note_only = freight and edit.annotation is not None and edit.value is None and not edit.freight_entered
        if freight_note_only:
            value = field["value"]
        elif field["kind"] == "name":
            if not isinstance(edit.value, str) or not edit.value.strip() or len(edit.value) > 500:
                raise HTTPException(400, "名称不能为空，且不能超过 500 字")
            value = edit.value.strip()
        elif edit.value in (None, "") and field["nullable"]:
            value = None
        else:
            try:
                number = Decimal(str(edit.value))
                if not number.is_finite() or number < 0 or number > Decimal("1000000000"):
                    raise ValueError()
            except (InvalidOperation, ValueError):
                raise HTTPException(400, f"{field['label']}必须是有效的非负金额")
            value = str(number)
        if code not in payloads:
            payloads[code] = _json_object(by_code[code].payload_json)
        parent = payloads[code]
        for key in field["path"][:-1]:
            parent = parent[key]
        if field.get("adjustment"):
            if edit.adjustment_mode is None:
                raise HTTPException(400, "请选择公式核算、每件金额或每箱金额")
            adjustments.append((code, field, edit, value, deepcopy(parent)))
        else:
            if edit.adjustment_mode is not None:
                raise HTTPException(400, "当前单元格不支持采用金额模式")
            if not freight_note_only:
                # Older clients resubmit an unchanged number with every note.
                # An annotated zero requires an explicit edit or a changed value.
                if freight and (edit.freight_entered or edit.annotation is None or field["value"] in (None, "")
                                or Decimal(str(field["value"])) != Decimal(str(value))):
                    parent["indonesia_freight_confirmed"] = True
                parent[field["path"][-1]] = value
        if edit.annotation is not None and not (field.get("adjustment") and edit.adjustment_mode == "formula"):
            if field["kind"] != "price":
                raise HTTPException(400, "只能为单价添加调价批注")
            from app.services.internal_quote_price_notes import make_annotation
            owner = payloads[code]
            for key in field["owner_path"]:
                owner = owner[key]
            note = make_annotation(db, quote, code, {**field, "value": value}, edit.annotation, user, persist_images)
            notes = owner.setdefault("price_annotations", {})
            if note["text"] or note["image_attachment_ids"] or edit.annotation.new_images:
                notes[field["note_key"]] = note
            else:
                notes.pop(field["note_key"], None)

    from app.services.internal_quote_amount_adjustments import KEY, HISTORY, adjustment_catalog
    from app.services.internal_quote import now_text
    for code, field, edit, value, previous in adjustments:
        owner = payloads[code]
        for key in field["owner_path"]:
            owner = owner[key]
        spec = adjustment_catalog(code, payloads[code], snapshot).get(tuple(field["owner_path"]))
        if spec is None:
            raise HTTPException(400, "请先补全原核算所需资料，再调整采用金额")
        if edit.adjustment_mode != "formula":
            if edit.adjustment_mode not in spec["allowed_modes"] or value is None:
                raise HTTPException(400, "调价方式或金额无效")
            if not owner.get("price_annotations", {}).get(KEY, {}).get("text", "").strip():
                raise HTTPException(400, "请填写调价原因")
        history = owner.setdefault(HISTORY, [])
        history.append({"previous": previous.get(KEY), "price_annotations": previous.get("price_annotations", {}),
                        "action": edit.adjustment_mode, "amount_hkd": value, "author": user.id, "updated_at": now_text(),
                        "original_per_piece_hkd": spec["original_per_piece_hkd"]})
        if edit.adjustment_mode == "formula":
            owner.pop(KEY, None)
            owner.get("price_annotations", {}).pop(KEY, None)
        else:
            owner[KEY] = {"mode": edit.adjustment_mode, "amount_hkd": value, "basis_hash": spec["basis_hash"],
                          "original_per_piece_hkd": spec["original_per_piece_hkd"], "author": user.id, "updated_at": now_text()}

    # Engineering can invalidate molding's saved dependency snapshot. Include
    # the unchanged downstream inputs in the same transaction and revision check.
    if "engineering" in payloads:
        molding = by_code.get("molding")
        if molding and molding.is_required and molding.filled_at:
            if "molding" not in editable:
                raise HTTPException(409, "模具修改需要同时重算啤机资料，请先将相关部门退回可编辑状态")
            payloads.setdefault("molding", _json_object(molding.payload_json))
    sales = by_code.get("sales")
    if sales and sales.is_required and sales.filled_at and "sales" in editable:
        payloads.setdefault("sales", _json_object(sales.payload_json))
    engineering = by_code.get("engineering")
    if "molding" in payloads and engineering and engineering.is_required and engineering.status != "not_applicable":
        payloads["molding"] = _project_molding_parts(
            payloads.get("engineering", _json_object(engineering.payload_json)), payloads["molding"],
            factory_id=quote.factory_id, material_prices=snapshot.get("material_prices"),
        )
    drafts = [{"section_code": code, "revision": by_code[code].revision, "payload": payload}
              for code, payload in payloads.items()]
    preview = preview_quote_costs(db, quote_id, InternalQuoteCostPreviewRequest(drafts=drafts), user)
    for code, calculation in preview.calculations.items():
        if calculation.get("status") != "valid":
            warnings = calculation.get("warnings", [])
            detail = "；".join(str(w.get("message", "")) for w in warnings if isinstance(w, dict))
            raise HTTPException(400, f"{by_code[code].department_name}需要核对：{detail or '资料不完整，请返回填写页补全'}")
    return (quote, sections, reference, token, editable), drafts, preview



def _import_sources(db, quote, sections, attachments, editable):
    if not attachments:
        return []
    revisions = {s.department: s.revision for s in sections}
    by_id, by_hash = {}, {}
    batches = db.scalars(select(InternalQuoteImportBatch).where(
        InternalQuoteImportBatch.quote_id == quote.id, InternalQuoteImportBatch.status == "confirmed"))
    for batch in batches:
        source_id = _json_object(batch.preview_json).get("source_workbook_attachment_id")
        if source_id:
            by_id.setdefault((batch.target_department, source_id), batch)
        else:
            by_hash.setdefault((batch.target_department, batch.source_sha256), batch)
    result = []
    for a in attachments:
        batch = by_id.get((a.department, a.id)) or by_hash.get((a.department, a.sha256))
        if batch:
            result.append({"id": a.id, "file_name": a.file_name, "department": a.department,
                           "import_type": batch.import_type, "editable": a.department in editable,
                           "revision": revisions[a.department]})
    return result


def _render(db, loaded, preview=None, drafts=(), *, user, include_source_workbooks=True, compact=False, request=None, response=None):
    quote, sections, reference, token, editable = loaded
    snapshot = _json_object(reference.snapshot_json)
    projection_pending = _projection_pending(db, quote, sections)
    # Detached copies: all display/preview changes must leave persisted rows intact.
    sections = _detached_sections(sections)
    if projection_pending:
        for section in sections:
            if section.department == "molding":
                section.calculation_status = section.dependency_status = "stale"
                section.calculation_json = canonical_json({"status": "stale", "warnings": [_molding_projection_warning()]})
        editable = set()
    context = _cost_context(db, quote, calculation_overrides={"molding": {"status": "stale"}} if projection_pending else None)
    summary = _rr2_cost_summary([s for s in sections if s.is_required], context, snapshot, quote.qty, factory_id=quote.factory_id, customer=quote.customer)
    if quote.module_version == "v4" and quote.final_release_status == "issued":
        summary = _json_object(quote.final_submission_manifest_json).get("rr2_cost_summary", summary)
    if preview is not None:
        overridden = {d["section_code"]: d["payload"] for d in drafts}
        for section in sections:
            if section.department in overridden:
                section.payload_json = canonical_json(overridden[section.department])
                section.calculation_json = canonical_json(preview.calculations[section.department])
                section.calculation_status = "valid"
                section.dependency_status = "current"
        context = {**context, **preview.components_hkd, "factory_price_hkd": preview.preview_factory_price_hkd}
        summary = preview.rr2_cost_summary
    # Match download ordering and include every retained workbook as read-only
    # evidence. Source sheets use saved values outside the formula evaluator.
    source_attachments = _visible_attachments(db, quote, user)
    sources = _import_sources(db, quote, sections, source_attachments, editable)
    originals = _source_workbooks(source_attachments)
    if compact and request is not None and response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        if quote.final_release_status == "issued" and not include_source_workbooks:
            # Permissions, evidence and the frozen calculation must still match on every read.
            identity = [user.id, token, summary, {k: str(v) for k, v in context.items()}, sorted(editable), sources, projection_pending,
                        [getattr(quote, c.key) for c in quote.__table__.columns],
                        [(s.department, s.calculation_formula_version) for s in sections],
                        [(a.id, a.sha256, a.file_name, a.department, a.content_type, a.uploaded_at) for a in source_attachments]]
            cached = _revalidate(request, response, identity)
            if cached is not None:
                return cached
    groups = source_groups(sections, quote.region_code, snapshot)
    pending_freight = pending_indonesia_freight(quote, sections)
    for group in groups:
        group["editable"] = group["section"] in editable
        if pending_freight and group["section"] == "sales":
            # A legacy placeholder zero must allow the user to enter an explicit 0.
            for field in group["fields"]:
                if field["id"] == "sales:indonesia_freight_hkd":
                    field["value"] = None
    workbook = build_internal_quote_workbook_model(quote, sections, {}, snapshot, summary, context, source_attachments,
                                                   allow_incomplete=True, preview_images=compact)
    try:
        _bind_aggregate_cells(workbook, groups)
        if include_source_workbooks:
            _append_spreadsheet_attachment_sheets(workbook, source_attachments, cached_values_only=True)
        evaluator = WorkbookValues(workbook)
        sheets, errors = serialize_workbook(workbook, evaluator=evaluator, compact=compact)
        sheet = workbook["报价明细"]
        price_cell = getattr(sheet, "_quote_output_price_cell", None)
        output_price = evaluator.cell(sheet.title, price_cell) if price_cell and not errors else None
    finally:
        workbook.close()
    for group in groups:
        for field in group["fields"]:
            field.pop("path")
            field.pop("owner_path")
            field.pop("note_key")
    incomplete = preview.incomplete_sections if preview is not None else _pricing_completeness(quote, sections)
    warnings = [{"message": ("印尼运费待确认，当前金额为暂估价，暂不判断是否达到目标价。免运费请填 0 并保存。"
                             if item.get("state") == "freight" else
                             f"{item['section_name']}：{item['reason']}，当前合计不完整。"),
                 "code": "freight_pending" if item.get("state") == "freight" else
                         "formula_outdated" if item["reason"] == "计算公式待更新" else "section_incomplete",
                 "section_code": item["section_code"], "section_name": item["section_name"]}
                for item in incomplete]
    warnings.extend(warning for section in sections if section.is_required and section.department == "sewing"
                    for warning in _json_object(section.calculation_json).get("warnings", [])
                    if warning.get("code") == "sewing_quoted_price_pending")
    if projection_pending:
        warnings.append(_molding_projection_warning())
    quote_price = _authoritative_factory_quote(summary, warnings or errors)
    if quote_price is not None and output_price is not None:
        quote_price = decimal_text(Decimal(str(output_price)))
    return {"quote_id": quote.id, "version_label": quote.version_label, "base_token": token,
            "sheets": sheets, "groups": groups, "formula_errors": errors,
            "factory_price_hkd": str(context["factory_price_hkd"]), "preview": preview is not None,
            "quote_price_hkd": quote_price,
            "target_customer_price": quote.target_customer_price,
            "exchange_rates": snapshot.get("fx", {}),
            "removed_adjustments": [{"name": item.get("name", "旧装工组"), "section_name": section.department_name,
                                      "amount_hkd": (item.get("adjustment") or {}).get("amount_hkd", ""),
                                      "reason": item.get("price_annotations", {}).get("quote_amount_adjustment", {}).get("text", "")}
                                     for section in sections if section.is_required
                                     for item in _json_object(section.payload_json).get("removed_amount_adjustments", [])],
            "import_sources": sources,
            "source_workbooks_pending": not include_source_workbooks and bool(originals),
            **({"source_workbooks": originals} if compact else {}),
            "read_only": not editable, "warnings": [*warnings, *(preview.warnings if preview is not None else [])]}


def get_output_layout(db: Session, quote_id: str, user: AuthContext, *, include_source_workbooks=True, compact=False, request=None, response=None):
    return _render(db, _load(db, quote_id, user), user=user, include_source_workbooks=include_source_workbooks,
                   compact=compact, request=request, response=response)


def preview_output_layout(db: Session, quote_id: str, payload: OutputLayoutEdits, user: AuthContext, *, include_source_workbooks=True, compact=False):
    loaded, drafts, preview = _prepare(db, quote_id, payload, user)
    return _render(db, loaded, preview, drafts, user=user, include_source_workbooks=include_source_workbooks, compact=compact)


@quote_write
def save_output_layout(db: Session, quote_id: str, payload: OutputLayoutEdits, user: AuthContext, request: Request | None = None):
    _, drafts, _ = _prepare(db, quote_id, payload, user, persist_images=True)
    # Already under quote_write's lock; ordinary section saving retains audit,
    # permission checks, dependency invalidation and one all-or-nothing commit.
    return save_whole_product_sections.__wrapped__(
        db, quote_id, InternalQuoteWholeProductSaveRequest(sections=drafts, reason="在输出表格修改名称与原始单价"), user, request,
    )
