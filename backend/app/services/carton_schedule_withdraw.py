"""Transactional, versioned withdrawal for persisted weekly schedules."""
from app.services.carton_sites import CARTON_SITES
from collections import Counter, defaultdict, deque
import hmac
import json

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services import carton_dashboard, carton_procurement as core, carton_schedule_summary as summary
from app.services.auth import authorization_decision, time_window_is_active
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


def local_carton_lead(user, factory):
    # A local role may review corrections within the same customer scope.
    # This is not a grant to undo other people's imports.
    if factory not in CARTON_SITES:
        return False
    return any(grant.factory_id == factory and grant.department == "carton"
               and grant.role_id in {"position_carton_supervisor", "position_carton_manager"}
               and (grant.factory_ceiling is None or factory in grant.factory_ceiling)
               and time_window_is_active(grant.valid_from, grant.valid_until)
               and "carton_procurement:import" in grant.permissions
               and authorization_decision(user, "carton_procurement:import", factory, "carton")[0]
               for grant in user.grants)


def restricted(user, factory):
    departments = ("pmc-warehouse", "warehouse", "carton")
    restrictions = [authorization_decision(user, CARTON_SCHEDULE_WITHDRAW, factory, dept) for dept in departments]
    return any(decision[1] in {"user_override", "inactive_permission", "account_unavailable"}
               for decision in restrictions)


def can_review_correction(user, factory):
    return not restricted(user, factory) and (local_carton_lead(user, factory) or allowed(user, factory))


def can_withdraw_own(user, factory):
    if restricted(user, factory):
        return False
    if local_carton_lead(user, factory):
        return True
    roles = {"position_warehouse_keeper": {"pmc-warehouse", "warehouse"},
             "position_carton_warehouse_keeper": {"carton"},
             "carton_warehouse_keeper": {"carton"}}
    return any(grant.factory_id == factory and grant.department in roles.get(grant.role_id, ())
               and (grant.factory_ceiling is None or factory in grant.factory_ceiling)
               and time_window_is_active(grant.valid_from, grant.valid_until)
               and authorization_decision(user, "carton_procurement:import", factory, grant.department)[0]
               for grant in user.grants)


def require(user, factory, batch):
    if factory in CARTON_SITES and (not batch.imported_by or batch.imported_by != user.id):
        raise HTTPException(403, "只能撤销本人在仓库上传的周排期")
    if allowed(user, factory) or (batch.imported_by == user.id and can_withdraw_own(user, factory)):
        return
    if factory in CARTON_SITES:
        raise HTTPException(403, "当前岗位没有撤销本厂周排期的权限")
    raise HTTPException(403, "仓管可退回本人在本厂导入的周排期；其他批次由授权主管或经理办理")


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
    if any(request["batch_id"] == batch.id for request in summary.for_read(read).pending.values()):
        reasons.add("本批有待审核的单行纠错，先处理纠错申请")
    customer = summary_object(raw, "schedule_customer").get("customer_code")
    history_points = []
    if read.factory == "huakang-b" and isinstance(raw, dict) and raw.get("huakang_b_format"):
        from app.models.customer_order_ledger import OrderLedgerSource
        from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS
        from app.services.carton_schedule_huakang_b import ARCHIVE_CUSTOMER, ARCHIVE_KINDS

        key = raw.get("huakang_b_archive")
        points = raw.get("huakang_b_history_points")
        if (isinstance(points, list) and all(type(number) is int and 1 <= number <= B_SCHEDULE_SCAN_ROWS for number in points)
                and len(set(points)) == len(points) == raw.get("huakang_b_archive_count")
                and points and isinstance(key, str) and key == batch.source_sha256
                and read.db.scalar(select(OrderLedgerSource.id).where(OrderLedgerSource.factory_id == read.factory,
                    OrderLedgerSource.customer_code == ARCHIVE_CUSTOMER, OrderLedgerSource.kind.in_(ARCHIVE_KINDS),
                    OrderLedgerSource.sha256 == key))):
            history_points = set(points)
        elif points:
            reasons.add("华康 B 历史原件或坐标无法核实")
    if not isinstance(rows, list):
        reasons.add("批次解析摘要无法核实")
        rows = []
    else:
        terminal = raw.get("huakang_b_terminal_rows", ()) if history_points and isinstance(customer, str) and customer else ()
        if history_points and (not isinstance(terminal, (tuple, list))
                or any(not isinstance(row, dict) or row.get("source_row") not in history_points for row in terminal)):
            reasons.add("华康 B 历史原件或坐标无法核实")
            terminal = ()
        rows = [*rows, *({**row, "schedule_customer_code": customer, "template": "unified-item"} for row in terminal)]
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
    if "业务同步来源无法核实" not in reasons and not rows and not history_points:
        reasons.add("批次没有可核实的原始明细")
    exceptions = refs.exceptions.get(batch.id, ())
    automatic = [item for item in exceptions if automatic_exception(item, refs, batch)]
    if len(automatic) != len(exceptions):
        reasons.add("存在人工办理或证据不明的异常")
    for key, reason in (("schedule_customer", "客户绑定证据无法核实"),
                        ("schedule_coverage", "范围声明证据无法核实")):
        if isinstance(raw, dict) and key in raw and not isinstance(raw[key], dict):
            reasons.add(reason)
    if customer is not None and not isinstance(customer, str):
        reasons.add("客户绑定证据无法核实")
        customer = ""
    return {
        "source_kind": kind, "created_at": batch.created_at, "customer_code": customer or "",
        "row_count": len(raw.get("rows", [])) + len(history_points) if isinstance(raw, dict) and isinstance(raw.get("rows"), list) else len(rows), "effective_rows": sum(item.source.batch.id == batch.id for item in items),
        "represented_sources": sum(item.source.batch.id == batch.id for item in items)
            + sum(member.source.batch.id == batch.id for item in items for member in item.folded),
        "later_generated": _is_following_generated(read, batch.id, customer),
        "blockers": sorted(reasons), "automatic_exceptions": len(automatic),
    }, automatic


def history(db, user, factory, batches):
    manages_factory = allowed(user, factory)
    if not manages_factory and not can_withdraw_own(user, factory):
        return {}
    candidates = [batch for batch in batches if batch.import_type == "WEEKLY_SCHEDULE" and batch.status != "REJECTED"
                  and (manages_factory or batch.imported_by == user.id)
                  and (factory not in CARTON_SITES or batch.parse_summary.get("history_access") == "OWN")]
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
    with schedule_read(db, factory) as read:
        batch = read.batch(batch_id)
        if batch is None or batch.import_type != "WEEKLY_SCHEDULE":
            raise HTTPException(404, "本厂周排期批次不存在")
        require(user, factory, batch)
        if factory in CARTON_SITES:
            from app.services.carton_import_batches import require_own_upload
            require_own_upload(db, user, batch, read.summary(batch))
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
            if factory == "huakang-b":
                from app.services.carton_ledger_corrections import conflicts_with_hkb_ledger
                exposed = (source.row for key, source in after_effective.good.items()
                           if not after_effective.blocked(key)
                           and not after_effective.missing_hold(source.row, source.batch.id)
                           and (key not in effective.good or effective.blocked(key)
                                or effective.good[key].batch.id != source.batch.id
                                or effective.missing_hold(effective.good[key].row, effective.good[key].batch.id)))
                if conflicts_with_hkb_ledger(db, exposed):
                    public["blockers"] = ["撤销会恢复与业务台账取消或更正冲突的排期，请联系业务核对原单"]
                    return public, []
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
    from app.services.carton_schedule_coverage import authorize
    authorize(db, user, factory)
    batch = db.scalar(select(CartonImportBatch).where(CartonImportBatch.id == batch_id,
        CartonImportBatch.factory_id == factory, CartonImportBatch.import_type == "WEEKLY_SCHEDULE"))
    if batch is None:
        raise HTTPException(404, "本厂周排期批次不存在")
    require(user, factory, batch)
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
