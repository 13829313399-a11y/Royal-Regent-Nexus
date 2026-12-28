"""Whole-file access for Huakang B history. Never infer ownership from a filename."""
import json
from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services import carton_schedule_huakang_b as hkb
from app.services.carton_customer_assignment import assigned_codes
from app.services.carton_schedule_coverage import customer_of
from app.services.carton_schedule_tracking import normalized
from app.services.carton_special_requests import allowed
from app.services.huakang_b_justplay import SECTIONS, label

_WAREHOUSE_DUPLICATE = object()


def _single_receipt(raw, batch, code, index, pending):
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("origin") not in ("business", "warehouse"):
        return None
    batches = record.get("batches")
    mapping = record.get("mapping")
    if not (record.get("archive_key") == batch.source_sha256
            and record.get("unresolved_count") == 0 and record.get("customer_count") == 1
            and isinstance(batches, list) and len(batches) == 1 and isinstance(batches[0], dict)
            and batches[0].get("batch_id") == batch.id and batches[0].get("customer_code") == code
            and isinstance(mapping, list) and mapping):
        return None
    native = record.get("source_sheet") == "华康B"
    if native and not record.get("jp_customer"):
        return None
    if not native and batch.parse_summary.get("engine") != "unified-item-header-mapping":
        return None
    for entry in mapping:
        if not isinstance(entry, dict) or entry.get("state") != "MAPPED" or entry.get("customer_code") != code:
            return None
        name = normalized(entry.get("source_customer"))
        if not name or (native and name.startswith("jakks")) or set(index.get(name, {})) - {code}:
            return None
    if record["origin"] == "warehouse":
        # A same-day repeat does not publish or withdraw a business workbook.
        # Only skip a proven duplicate. Missing or conflicting evidence is final.
        coverage = batch.parse_summary.get("schedule_coverage") or {}
        if (batches[0].get("duplicate") is True and coverage.get("as_of_date")
                and record.get("as_of_date") == coverage["as_of_date"]
                and ("workbook_scope" not in record or record["workbook_scope"] == "verified")):
            return _WAREHOUSE_DUPLICATE
        return None
    if "ledger" not in record:
        return None
    if "workbook_scope" not in record:
        if pending is not None:
            pending[batch.id] = {normalized(entry["source_customer"]) for entry in mapping}
    elif record["workbook_scope"] != "verified":
        return None
    return "JP" if native else "UNIFIED"


def modes(db, user, batches, *, pending=None):
    """The full source must match one verified business customer, not one slice."""
    factory = hkb.FACTORY
    candidates = [b for b in batches if b.factory_id == factory and b.import_type == "WEEKLY_SCHEDULE"
                  and b.status != "REJECTED" and b.source_sha256
                  and b.parse_summary.get("huakang_b_archive") == b.source_sha256]
    if not candidates or not (allowed(user, factory, "read") and allowed(user, factory, "import")):
        return {}
    manager = allowed(user, factory, "order_adjust")
    result = {b.id: "ORIGINAL" for b in candidates} if manager else {}
    index, active = hkb.customer_index(db)
    try:
        jp = hkb.jp_customer(active, active).customer_code
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        jp = None
    codes = set(active) if manager else assigned_codes(db, user, factory) & set(active)
    by_digest = {b.source_sha256: b for b in candidates if customer_of(b.parse_summary) in codes
                 and b.parse_summary.get("history_access") == "BUSINESS"}
    if not by_digest:
        return result
    receipts = db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == hkb.ARCHIVE_EVENT,
        CartonAuditEvent.entity_id.in_(by_digest)).order_by(CartonAuditEvent.sequence.desc()))
    for digest, raw in receipts:
        batch = by_digest.get(digest)
        if not batch:
            continue
        code = customer_of(batch.parse_summary)
        mode = _single_receipt(raw, batch, code, index, pending)
        if mode is _WAREHOUSE_DUPLICATE:
            continue
        # The latest business decision wins, including a refusal.
        del by_digest[digest]
        if mode == "UNIFIED" or (mode == "JP" and code == jp):
            result[batch.id] = mode
    return result


def require_download(db, user, digest, batch_id, *, heyuan, legacy=None):
    from app.services.carton_import_batches import _history_sources, import_batch_out

    # Preserve the pre-existing digest-only route for supervisors.
    if not batch_id and not heyuan and allowed(user, hkb.FACTORY, "order_adjust"):
        return "ORIGINAL"
    query = select(CartonImportBatch).where(
        CartonImportBatch.factory_id == hkb.FACTORY, CartonImportBatch.import_type == "WEEKLY_SCHEDULE",
        CartonImportBatch.source_sha256 == digest, CartonImportBatch.status != "REJECTED")
    if batch_id:
        query = query.where(CartonImportBatch.id == batch_id)
    rows = db.scalars(query.limit(2)).all()
    if len(rows) == 1:
        row = rows[0]
        item = import_batch_out(row, summary_only=True, history_actor_id=user.id,
                                history_source=_history_sources(db, row.factory_id, [row.id]).get(row.id))
        pending = {}
        mode = modes(db, user, [item], pending=pending).get(row.id)
        if legacy is not None:
            legacy.update(pending.get(row.id, ()))
        if mode == "JP" or (mode in ("ORIGINAL", "UNIFIED") and not heyuan):
            return mode
    raise HTTPException(403, "没有该批排期的整表下载权限，请核对客户归属和经办授权")


def check_jp_sheets(content, *, unified=False):
    # Check hidden tabs too. Return the original bytes, never an edited copy.
    known = set(SECTIONS) | {"接单汇总", "每月生意额情况", "车衣部", "车衣部已验货", "条件格式规则(取消)"}
    try:
        with ZipFile(BytesIO(content)) as archive:
            info = archive.getinfo("xl/workbook.xml")
            if info.file_size > 2 * 1024 * 1024:
                raise ValueError
            root = ElementTree.fromstring(archive.read(info))
            names = [label(sheet.get("name")) for sheet in root.findall("./{*}sheets/{*}sheet")]
            if unified:
                known = {"接单表", "正单评审表", "ITEM表", "映射说明", "原始_华康B", "原始_问单", "原始_取消单", "原始_华康B已验货"}
                known = {label(title) for title in known}
            required = label("ITEM表" if unified else "华康B")
            if required in names and len(names) == len(set(names)) and set(names) <= known:
                return
    except (BadZipFile, KeyError, ValueError, ElementTree.ParseError):
        pass
    raise HTTPException(403, "原件含未核实的工作表，请主管核对整份文件的客户归属")
