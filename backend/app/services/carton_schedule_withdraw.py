"""Transactional, versioned withdrawal for persisted weekly schedules."""
from collections import Counter, defaultdict, deque
import hmac
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services import carton_dashboard, carton_procurement as core, carton_schedule_summary as summary
from app.services.auth import authorization_decision
from app.services.carton_schedule_coverage import customer_of, digest
from app.services.carton_schedule_display_evidence import source_kind, summary_object
from app.services.carton_schedule_read import schedule_read
from app.services.carton_schedule_references import automatic_exception, purchase_evidence
from app.services.permission_codes import CARTON_SCHEDULE_WITHDRAW

MAX_PREVIEW_ROWS = 25


def allowed(user, factory):
    # Evaluate both recognized warehouse department aliases. A deny in either
    # alias also applies when the position itself was granted in the other.
    decisions = [authorization_decision(user, CARTON_SCHEDULE_WITHDRAW, factory, department)
                 for department in ("pmc-warehouse", "warehouse")]
    return not any(item[1] == "user_override" for item in decisions) and any(item[0] for item in decisions)


def require(user, factory):
    if not allowed(user, factory):
        raise HTTPException(403, "仅仓库主管可退回本厂周排期，仓库经理限授权厂区")


def _context(read):
    context, _ = carton_dashboard.read_context(read.db, read.factory)
    effective = summary.for_read(read)
    return context, effective


def _key(item):
    row = item.source.row
    return item.source.batch.id, *summary.point(row)


def _is_following_generated(read, batch_id, customer):
    if not customer:
        return False
    for later, _ in read.ordered_entries:
        if later.id == batch_id:
            break
        if later.status != "REJECTED":
            data = read.projection(later)
            if customer_of(data) == customer and (source_kind(data) == "GENERATED" or later.id in read.references.promoted):
                return True
    return False


def _profile(read, batch, items, context):
    refs = read.references
    raw = read.summary(batch)
    rows = raw.get("rows") if isinstance(raw, dict) else None
    reasons = set()
    if not isinstance(rows, list):
        reasons.add("批次解析摘要无法核实")
        rows = []
    else:
        reasons.update(refs.batch_reasons(batch.id, rows))
    kind = source_kind(raw) if isinstance(raw, dict) else "UNKNOWN"
    if kind == "GENERATED":
        reasons.add("正式定稿批次")
    elif kind == "UNKNOWN":
        reasons.add("业务同步来源无法核实")
    if any(purchase_evidence(context, row) for row in rows if isinstance(row, dict)):
        reasons.add("存在采购关联或待核实匹配")
    if batch.status == "REJECTED":
        reasons.add("批次已撤销")
    if "业务同步来源无法核实" not in reasons and not rows:
        reasons.add("批次没有可核实的原始明细")
    exceptions = refs.exceptions.get(batch.id, ())
    automatic = [item for item in exceptions if automatic_exception(item, refs, batch)]
    if len(automatic) != len(exceptions):
        reasons.add("存在人工办理或证据不明的异常")
    for key, reason in (("schedule_customer", "客户绑定证据无法核实"),
                        ("schedule_coverage", "范围声明证据无法核实")):
        if isinstance(raw, dict) and key in raw and not isinstance(raw[key], dict):
            reasons.add(reason)
    customer = summary_object(raw, "schedule_customer").get("customer_code")
    if customer is not None and not isinstance(customer, str):
        reasons.add("客户绑定证据无法核实")
        customer = ""
    return {
        "source_kind": kind, "created_at": batch.created_at, "customer_code": customer or "",
        "row_count": len(rows), "effective_rows": sum(item.source.batch.id == batch.id for item in items),
        "represented_sources": sum(item.source.batch.id == batch.id for item in items)
            + sum(member.source.batch.id == batch.id for item in items for member in item.folded),
        "later_generated": _is_following_generated(read, batch.id, customer),
        "blockers": sorted(reasons), "automatic_exceptions": len(automatic),
    }, automatic


def history(db, user, factory, batches):
    if not allowed(user, factory):
        return {}
    candidates = [batch for batch in batches if batch.import_type == "WEEKLY_SCHEDULE" and batch.status != "REJECTED"]
    if not candidates:
        return {}
    with schedule_read(db, factory) as read:
        context, effective = _context(read)
        items = summary.displayed(effective, context, read.references)
        return {batch.id: _profile(read, batch, items, context)[0]
                for result in candidates if (batch := read.batch(result.id)) is not None}


def _preview_row(item):
    batch, sheet, number = _key(item)
    row = item.source.row
    return dict(batch_id=batch, source_sheet=sheet, source_row=number, filename=item.source.batch.original_filename,
                contract_no=row.get("contract_no"), item_no=row.get("item_no"), order_type=row.get("order_type"),
                quantity=row.get("quantity"), queue=item.queue)


def _counts(rows):
    counts = Counter(item.queue for item in rows)
    return {name: counts[name] for name in summary.QUEUES}


def replacement_pairs(removed, surfaced):
    available = {_key(item): item for item in surfaced}
    pending = []
    pairs = []
    for item in removed:
        match = next((_key(old) for old in item.folded if _key(old) in available), None)
        if match is None:
            pending.append(item)
        else:
            pairs.append((item, available.pop(match)))
    by_identity = defaultdict(deque)
    for item in available.values():
        key = summary.EffectiveSchedule.key(item.source.row)
        if key:
            by_identity[key].append(item)
    unique = []
    for item in pending:
        matches = by_identity[summary.EffectiveSchedule.key(item.source.row)]
        if matches:
            pairs.append((item, matches.popleft()))
        else:
            unique.append(item)
    return pairs, unique


def build_preview(db, user, factory, batch_id):
    require(user, factory)
    with schedule_read(db, factory) as read:
        batch = read.batch(batch_id)
        if batch is None or batch.import_type != "WEEKLY_SCHEDULE":
            raise HTTPException(404, "本厂周排期批次不存在")
        context, effective = _context(read)
        refs = read.references
        before = summary.displayed(effective, context, refs)
        info, automatic = _profile(read, batch, before, context)
        public = dict(info, factory_id=factory, batch_id=batch_id, filename=batch.original_filename)
        if info["blockers"]:
            return public, []
        before_version = summary.summary_version(effective, context, before)
        with schedule_read(db, factory, excluded=frozenset({batch_id})) as alternate:
            after_context, after_effective = _context(alternate)
            after = summary.displayed(after_effective, after_context, refs)
            after_version = summary.summary_version(after_effective, after_context, after)
    before_positions, after_positions = {_key(item) for item in before}, {_key(item) for item in after}
    removed = [item for item in before if _key(item) not in after_positions]
    surfaced = [item for item in after if _key(item) not in before_positions]
    replacement, unique = replacement_pairs(removed, surfaced)
    fingerprint = digest([user.id, factory, batch_id, before_version, after_version, refs.audit_version,
                          sorted((x.id, x.revision) for x in automatic)])
    public.update(
        before=_counts(before), after=_counts(after), removed_count=len(removed), unique_count=len(unique),
        resurfaced_count=len(surfaced), replacement_count=len(replacement), net_difference=len(after) - len(before),
        unique_rows=[_preview_row(item) for item in unique[:MAX_PREVIEW_ROWS]],
        resurfaced_rows=[_preview_row(item) for item in surfaced[:MAX_PREVIEW_ROWS]],
        replacement_rows=[dict(_preview_row(item), replacement=_preview_row(older))
                          for item, older in replacement[:MAX_PREVIEW_ROWS]],
        preview_fingerprint=fingerprint,
    )
    return public, automatic


def withdraw(db, batch_id, payload, user):
    from app.services.carton_special_requests import locked_actor

    factory = core.require_carton_factory(payload.factory_id)
    user = locked_actor(db, user, factory)
    require(user, factory)
    if not payload.confirmed or not payload.preview_fingerprint or not payload.request_id:
        raise HTTPException(422, "请先预演，确认影响并填写退回原因")
    # IAM locking serializes this actor-scoped request key across factories.
    event_id = "CAE-SUW-" + digest([user.id, payload.request_id])
    request_fingerprint = digest([batch_id, payload.model_dump(mode="json")])
    prior = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if prior:
        detail = json.loads(prior.detail_json)
        if detail.get("request_fingerprint") != request_fingerprint:
            raise HTTPException(409, "该提交标识已用于其他退回内容")
        db.rollback()
        return detail["result"]
    preview, automatic = build_preview(db, user, factory, batch_id)
    if preview["blockers"]:
        raise HTTPException(409, "禁止退回：" + "；".join(preview["blockers"]))
    if not hmac.compare_digest(preview["preview_fingerprint"].encode(), payload.preview_fingerprint.encode()):
        raise HTTPException(409, "排期或关联证据已变化，请重新预演")
    batch = db.scalar(select(CartonImportBatch).where(CartonImportBatch.id == batch_id,
                                                    CartonImportBatch.factory_id == factory))
    original = core.import_batch_out(batch).model_dump(mode="json")
    original["parse_summary"] = json.loads(batch.parse_summary_json)
    from app.schemas.carton_procurement import CartonExceptionOut

    original_exceptions = [CartonExceptionOut.model_validate(item).model_dump(mode="json") for item in automatic]
    core.reject_schedule_batch(batch, automatic, user, payload.reason)
    result = core.import_batch_out(batch).model_dump(mode="json")
    event = core._audit(db, user, factory, "SCHEDULE_IMPORT_UNDONE", "carton_import_batch", batch_id, {
        "reason": payload.reason, "batch_id": batch_id, "batch": original, "exceptions": original_exceptions,
        "filename": batch.original_filename, "sha256": batch.source_sha256, "import_type": batch.import_type,
        "row_count": preview["row_count"], "exception_count": len(automatic),
        "confirmed": payload.confirmed, "preview": preview, "request_id": payload.request_id,
        "request_fingerprint": request_fingerprint, "result": result,
    })
    event.id = event_id
    db.commit()
    return result
