"""Huakang B multi-customer preview and incremental import."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonCustomer, CartonImportBatch
from app.models.customer_order_ledger import OrderLedgerSource
from app.services import carton_business_customers, carton_schedule_coverage
from app.services.carton_schedule_tracking import TRACKED_TYPES, identity, normalized

FACTORY = "huakang-b"
ARCHIVE_KIND = "carton-huakang-b-original"
ARCHIVE_CUSTOMER = "__HK_B_SCHEDULE__"
ARCHIVE_EVENT = "HUAKANG_B_SCHEDULE_IMPORTED"


def authorize(db, user, factory, origin, *, customer_code=None):
    if factory != FACTORY:
        raise HTTPException(404, "本厂没有华康 B 多客排期入口")
    if origin == "business":
        from app.services.business_authz import ensure_permission_for_departments
        from app.services.carton_special_requests import ensure_customer_operation
        ensure_permission_for_departments(db, user, "customer_order:write", factory, ("sales-business",))
        if customer_code:
            ensure_customer_operation(db, user, factory, customer_code)
    else:
        carton_schedule_coverage.authorize(db, user, factory, customer_code, write=True)


def customer_index(db):
    customers = list(db.scalars(select(CartonCustomer).where(
        CartonCustomer.factory_id == FACTORY, CartonCustomer.status == "ACTIVE",
    )))
    index = defaultdict(dict)
    for customer in carton_business_customers.decorate(db, FACTORY, customers):
        for label in (customer.customer_code, customer.customer_name,
                      customer.business_customer_code, customer.business_customer_name):
            if key := normalized(label):
                index[key][customer.customer_code] = customer
    return index, {customer.customer_code: customer for customer in customers}


def build_plan(db, user, origin, parsed, source_digest, as_of_date, overrides=None):
    if not parsed.get("huakang_b_format"):
        raise HTTPException(422, "请选用含子货号、验货状态和原表行号的华康 B 统一 ITEM 排期")
    index, customers = customer_index(db)
    allowed = {}
    for code, customer in customers.items():
        try:
            authorize(db, user, FACTORY, origin, customer_code=code)
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
        else:
            allowed[code] = customer
    supplied = overrides or {}
    assigned = {normalized(label): code for label, code in supplied.items()}
    if len(assigned) != len(supplied) or any(code not in allowed for code in assigned.values()):
        raise HTTPException(422, "映射客户未启用、重复或不在当前账号办理范围内")
    groups = defaultdict(list)
    history = defaultdict(list)
    evidence = {}
    for row in [*parsed["rows"], *parsed["huakang_b_history"]]:
        label = row["source_customer_name"]
        account = normalized(label)
        if account not in evidence:
            candidates = index.get(account, {})
            customer = next(iter(candidates.values())) if len(candidates) == 1 else None
            state = "MAPPED" if customer else "AMBIGUOUS" if candidates else "UNMATCHED"
            if customer and customer.customer_code not in allowed:
                customer, state = None, "RESTRICTED"
            if account in assigned:
                if not account or state == "RESTRICTED" or (customer and customer.customer_code != assigned[account]):
                    raise HTTPException(422, "现有唯一匹配、无权限或客名为空的行不能改绑")
                if state == "AMBIGUOUS" and assigned[account] not in candidates:
                    raise HTTPException(422, "请从该客名现有的匹配候选中选择客户")
                customer, state = allowed[assigned[account]], "MAPPED"
            evidence[account] = dict(source_customer=label, customer_code=customer.customer_code if customer else "",
                customer_name=customer.customer_name if customer else "", state=state,
                active_count=0, history_count=0, source_rows=[], history_rows=[],
                candidate_codes=sorted(candidates.keys() & allowed.keys()) if state == "AMBIGUOUS" else [])
        entry = evidence[account]
        code = entry["customer_code"]
        archived = row["schedule_section"] in {"INSPECTED", "HISTORY"}
        entry["history_count" if archived else "active_count"] += 1
        entry["history_rows" if archived else "source_rows"].append(row["source_row"])
        if code:
            (history if archived else groups)[code].append(row)
    if assigned.keys() - evidence.keys():
        raise HTTPException(422, "部分映射客名已不在当前原表，请刷新预览")
    mapping = sorted(evidence.values(), key=lambda row: normalized(row["source_customer"]))
    preview = dict(archive_key=source_digest, as_of_date=as_of_date, mapping=mapping,
        active_count=len(parsed["rows"]), history_count=len(parsed["huakang_b_history"]),
        customer_count=len(groups.keys() | history.keys()),
        customers=[dict(code=customer.customer_code, name=customer.customer_name)
                   for customer in sorted(allowed.values(), key=lambda item: (item.customer_name, item.customer_code))],
        unresolved_count=sum(row["active_count"] + row["history_count"] for row in mapping if row["state"] != "MAPPED"))
    material = json.dumps(preview, sort_keys=True, ensure_ascii=False)
    preview["fingerprint"] = sha256(f"{user.id}:{origin}:{material}".encode()).hexdigest()
    return preview, groups, history


def confirm(db, user, origin, filename, content, parsed, as_of_date, fingerprint, content_type, *, refresh_actor, overrides=None):
    from app.services import carton_procurement as core
    from app.services.carton_special_requests import locked_actor

    locked_actor(db, user, FACTORY)
    user = refresh_actor()
    authorize(db, user, FACTORY, origin)
    digest = sha256(content).hexdigest()
    preview, groups, history = build_plan(db, user, origin, parsed, digest, as_of_date, overrides)
    if preview["fingerprint"] != fingerprint:
        raise HTTPException(409, "客户归属或权限有变化，请重新预览确认")
    archive = db.scalar(select(OrderLedgerSource).where(OrderLedgerSource.factory_id == FACTORY,
        OrderLedgerSource.customer_code == ARCHIVE_CUSTOMER, OrderLedgerSource.kind == ARCHIVE_KIND,
        OrderLedgerSource.sha256 == digest))
    eligible = {}
    for batch in db.scalars(select(CartonImportBatch).where(CartonImportBatch.factory_id == FACTORY,
            CartonImportBatch.import_type == "WEEKLY_SCHEDULE", CartonImportBatch.source_sha256 == digest,
            CartonImportBatch.status != "REJECTED")):
        data = carton_schedule_coverage.summary(batch)
        code = carton_schedule_coverage.customer_of(data)
        if code and data.get("huakang_b_archive") == digest:
            original_date = (data.get("schedule_coverage") or {}).get("as_of_date")
            if original_date != as_of_date:
                raise HTTPException(409, f"该原件已按 {original_date} 导入，请按原版本日期办理")
            eligible[code] = batch
    prior_maps = db.execute(select(CartonAuditEvent.actor_user_id, CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == FACTORY, CartonAuditEvent.event_type == ARCHIVE_EVENT,
        CartonAuditEvent.entity_id == digest).order_by(CartonAuditEvent.sequence))
    current = {normalized(entry["source_customer"]): entry["customer_code"] for entry in preview["mapping"]}
    has_receipt = False
    for actor_id, raw in prior_maps:
        saved = json.loads(raw)
        if actor_id == user.id and saved.get("origin") == origin and saved.get("fingerprint") == fingerprint:
            has_receipt = True
        if saved.get("as_of_date") != as_of_date:
            raise HTTPException(409, f"该原件已按 {saved.get('as_of_date')} 保存，请按原版本日期办理")
        saved_batch_ids = {batch["customer_code"]: batch["batch_id"] for batch in saved.get("batches", ())}
        for entry in saved.get("mapping", ()):
            target = current.get(normalized(entry["source_customer"]))
            previous = eligible.get(entry["customer_code"])
            if (target and previous and saved_batch_ids.get(entry["customer_code"]) == previous.id
                    and entry["customer_code"] != target):
                raise HTTPException(409, "同一原件已按另一客户归属导入，请先核对并撤回原批次")
    if archive is None:
        db.add(OrderLedgerSource(id=core.uuid4().hex, factory_id=FACTORY, customer_code=ARCHIVE_CUSTOMER,
            sha256=digest, file_name=Path(filename.replace("\\", "/")).name[:255], kind=ARCHIVE_KIND, content=content))
    results = []
    for code in sorted(groups.keys() | history.keys()):
        rows = groups.get(code, [])
        archived = history.get(code, [])
        if code in eligible:
            batch = eligible[code]
            data = carton_schedule_coverage.summary(batch)
            recorded_rows = {row["source_row"] for row in data.get("rows", ())}
            recorded_history = set(data.get("huakang_b_history_points", ()))
            if (any(row["source_row"] not in recorded_rows for row in rows)
                    or any(row["source_row"] not in recorded_history for row in archived)):
                raise HTTPException(409, "同一原件新增了该客户的归属行，请先核对并撤回原批次")
            results.append(dict(batch_id=batch.id, customer_code=code, row_count=len(rows),
                                history_count=data.get("huakang_b_archive_count", 0), duplicate=True))
            continue
        protected = {identity(dict(row, schedule_customer_code=code)) for row in rows}
        historical = [row for row in archived if row["order_type"] in TRACKED_TYPES]
        keys = [(identity(dict(row, schedule_customer_code=code)), row) for row in historical]
        counts = Counter(key for key, _ in keys if key)
        terminal_rows = [row for key, row in keys if key and key not in protected and counts[key] == 1]
        data = {key: value for key, value in parsed.items() if key not in {"rows", "huakang_b_history"}}
        data.update(rows=rows, huakang_b_archive=digest, huakang_b_archive_count=len(archived),
                    huakang_b_terminal_rows=terminal_rows, huakang_b_history_points=[row["source_row"] for row in archived])
        profile = dict(customer_code=code, scope_mode="INCREMENTAL", as_of_date=as_of_date)
        batch = core.create_import_batch(db, FACTORY, "WEEKLY_SCHEDULE",
            SimpleNamespace(filename=filename, content_type=content_type), content, user, profile,
            parsed_source=data, multi_customer_slice=True,
            authorize_import=lambda db, actor, factory, customer_code: actor)
        results.append(dict(batch_id=batch.id, customer_code=code, row_count=len(rows),
                            history_count=len(archived), duplicate=batch.duplicate))
    if not has_receipt or any(not batch["duplicate"] for batch in results):
        core._audit(db, user, FACTORY, ARCHIVE_EVENT, "huakang_b_schedule", digest,
                    {**{key: value for key, value in preview.items() if key != "customers"}, "batches": results, "origin": origin, "filename": archive.file_name if archive else Path(filename.replace("\\", "/")).name[:255]})
    db.commit()
    return dict(preview=preview, batches=results)
