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
from app.services import carton_business_customers, carton_schedule_coverage, huakang_b_order_sync
from app.services.carton_schedule_tracking import TRACKED_TYPES, identity, normalized

FACTORY = "huakang-b"
# PostgreSQL limits kind to 24 characters. Older SQLite archives used a longer key.
ARCHIVE_KIND = "carton-hkb-original"
ARCHIVE_KINDS = (ARCHIVE_KIND, "carton-huakang-b-original")
ARCHIVE_CUSTOMER = "__HK_B_SCHEDULE__"
ARCHIVE_EVENT = "HUAKANG_B_SCHEDULE_IMPORTED"


def authorize_business(db, user, factory, permission):
    from app.services.business_authz import canonical_permission_for_departments, ensure_permission_for_departments
    if factory != FACTORY:
        raise HTTPException(404, "本厂没有华康 B 多客排期入口")
    departments = ("sales-business",)
    ensure_permission_for_departments(db, user, permission, factory, departments)
    if not canonical_permission_for_departments(user, permission, factory, departments):
        raise HTTPException(403, "没有华康 B 业务排期操作权限")


def authorize(db, user, factory, origin, *, customer_code=None):
    if factory != FACTORY:
        raise HTTPException(404, "本厂没有华康 B 多客排期入口")
    if origin == "business":
        from app.services.carton_special_requests import ensure_customer_operation
        authorize_business(db, user, factory, "customer_order:write")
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


def _remembered(db, user):
    # Only this operator's explicit confirmations. Recheck the live master and assignments below.
    saved = {}
    history = db.scalars(select(CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == FACTORY, CartonAuditEvent.actor_user_id == user.id,
        CartonAuditEvent.event_type == ARCHIVE_EVENT).order_by(CartonAuditEvent.sequence.desc())
        .execution_options(yield_per=20))
    for raw in history:
        event = json.loads(raw)
        if event.get("origin") == "business":
            for label, customer_id in event.get("confirmed_aliases", {}).items():
                saved.setdefault(label, customer_id)
    return saved


def jp_customer(customers, allowed):
    matches = []
    for code, customer in customers.items():
        # An explicit master link has precedence over an informal warehouse nickname.
        master = normalized(customer.business_customer_code)
        codes = {master} if master else {normalized(code), normalized(customer.customer_name)}
        if codes & {"jp", "justplay", "just play"}:
            matches.append(customer)
    if len(matches) != 1:
        raise HTTPException(422, "JP 专用排期需要本厂唯一有效的 JP 客户，请先核对客户档案")
    if matches[0].customer_code not in allowed:
        raise HTTPException(403, "当前账号无权办理 JP 排期，请由本厂客户负责人处理")
    return matches[0]


def build_plan(db, user, origin, parsed, source_digest, as_of_date, overrides=None):
    if not parsed.get("huakang_b_format"):
        raise HTTPException(422, "请上传含「华康B」页的 Justplay 原表或华康 B 统一 ITEM 排期")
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
    jp = jp_customer(customers, allowed) if parsed.get("jp_report") else None
    if jp and supplied:
        raise HTTPException(422, "JP 专用报表按整份确认，不能将原表客名改绑到其他客户")
    memories = _remembered(db, user) if not jp and origin == "business" else {}
    by_id = {customer.id: customer for customer in customers.values()}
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
            candidates = {jp.customer_code: jp} if jp else dict(index.get(account, {}))
            prior = by_id.get(memories.get(account)) if account else None
            if candidates and prior and prior.customer_code not in candidates:
                # A newly created customer can collide with an established alias.
                # Never transfer ownership silently in either direction.
                candidates[prior.customer_code] = prior
            customer = next(iter(candidates.values())) if len(candidates) == 1 else None
            state = "MAPPED" if customer else "AMBIGUOUS" if candidates else "UNMATCHED"
            remembered = False
            if not candidates and prior:
                customer = prior
                if customer and customer.customer_code not in allowed:
                    customer, state = None, "RESTRICTED"
                elif account in assigned:
                    customer = None
                elif customer:
                    state, remembered = "MAPPED", True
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
            if remembered and customer:
                evidence[account]["remembered"] = True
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
    if parsed.get("engine") == "huakang-b-justplay":
        preview["source_sheet"] = "华康B"
    if parsed.get("source_warnings"):
        preview["source_warnings"] = parsed["source_warnings"]
    if jp:
        preview.update(jp_customer=jp.customer_name, section_counts=parsed["section_counts"],
                       jp_complete=parsed["jp_complete"])
        groups.setdefault(jp.customer_code, [])
        preview["jp_changes"] = jp_changes(db, jp.customer_code, parsed, as_of_date, source_digest, user.id, origin)
    held = huakang_b_order_sync.hold_changed_items(db, groups, business=origin == "business")
    if jp:
        groups.setdefault(jp.customer_code, [])
    if held:
        preview["held_items"] = held
        preview["customer_count"] = len(groups.keys() | history.keys())
    if origin == "business":
        orders = huakang_b_order_sync.orders(groups, parsed.get("business_details"))
        preview["order_count"] = sum(map(len, orders.values()))
        preview["confirmed_aliases"] = {label: allowed[code].id for label, code in assigned.items()}
        # Include competing versions for these customers, excluding this exact
        # workbook so retries after a lost response remain idempotent.
        from app.services.carton_import_batches import _import_summary_json
        customer_key = _import_summary_json(db)["schedule_customer"]["customer_code"].as_string()
        others = db.scalars(select(CartonImportBatch.id).where(
            CartonImportBatch.factory_id == FACTORY, CartonImportBatch.import_type == "WEEKLY_SCHEDULE",
            CartonImportBatch.status != "REJECTED", CartonImportBatch.source_sha256 != source_digest,
            customer_key.in_(groups.keys() | history.keys())).order_by(CartonImportBatch.id))
        preview["prior_versions"] = sha256(json.dumps(list(others)).encode()).hexdigest()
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
        raise HTTPException(409, "排期版本、客户归属或权限有变化，请重新预览确认")
    archive = db.scalar(select(OrderLedgerSource).where(OrderLedgerSource.factory_id == FACTORY,
        OrderLedgerSource.customer_code == ARCHIVE_CUSTOMER, OrderLedgerSource.kind.in_(ARCHIVE_KINDS),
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
    published = set()
    for actor_id, raw in prior_maps:
        saved = json.loads(raw)
        if actor_id == user.id and saved.get("origin") == origin and saved.get("fingerprint") == fingerprint:
            has_receipt = True
        if saved.get("as_of_date") != as_of_date:
            raise HTTPException(409, f"该原件已按 {saved.get('as_of_date')} 保存，请按原版本日期办理")
        saved_batch_ids = {batch["customer_code"]: batch["batch_id"] for batch in saved.get("batches", ())}
        if saved.get("origin") == "business" and "ledger" in saved:
            published.update(code for code, batch_id in saved_batch_ids.items()
                             if code in eligible and eligible[code].id == batch_id)
        for entry in saved.get("mapping", ()):
            target = current.get(normalized(entry["source_customer"]))
            previous = eligible.get(entry["customer_code"])
            if (target and previous and saved_batch_ids.get(entry["customer_code"]) == previous.id
                    and entry["customer_code"] != target):
                raise HTTPException(409, "此原件已按另一客户归属导入，请先核对原批次。正式定稿后请用更正版本办理。")
    for code in eligible.keys() & (groups.keys() | history.keys()):
        data = carton_schedule_coverage.summary(eligible[code])
        points = set(data.get("huakang_b_history_points", ()))
        if (Counter((row["source_sheet"], row["source_row"]) for row in data.get("rows", ())) !=
                Counter((row["source_sheet"], row["source_row"]) for row in groups.get(code, ()))
                or points != {row["source_row"] for row in history.get(code, ())}):
            raise HTTPException(409, f"客户 {code} 与原批次的行号范围不同，请核对简称归属。补充新行请使用新的增量排期文件。")
    if origin == "business":
        names = {customer["code"]: customer["name"] for customer in preview["customers"]}
        # A warehouse backfill may already exist. Do not resurrect a stale customer
        # version when the same workbook later receives business confirmation.
        promotions = (eligible.keys() & (groups.keys() | history.keys())) - published
        if promotions:
            # Same-day backfills have an order too: reusing a batch does not
            # move it ahead of subsequent imports in the effective schedule.
            latest = {}
            for item in carton_schedule_coverage.batches(db, FACTORY):
                if item["batch"].status != "REJECTED":
                    latest.setdefault(carton_schedule_coverage.customer_of(item["summary"]), item["batch"].id)
            for code in promotions:
                if latest.get(code) != eligible[code].id:
                    raise HTTPException(409, f"客户 {code} 已有更新的仓库批次，请按最新排期确认，或仅补入新行。")
        preview["ledger"] = huakang_b_order_sync.publish(
            db, user, huakang_b_order_sync.orders(groups, parsed.get("business_details")), names, digest, as_of_date, published)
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
            results.append(dict(batch_id=batch.id, customer_code=code, row_count=len(rows),
                                history_count=data.get("huakang_b_archive_count", 0), duplicate=True))
            continue
        protected = {identity(dict(row, schedule_customer_code=code)) for row in rows}
        historical = [row for row in archived if row["order_type"] in TRACKED_TYPES]
        keys = [(identity(dict(row, schedule_customer_code=code)), row) for row in historical]
        counts = Counter(key for key, _ in keys if key)
        terminal_rows = [row for key, row in keys if key and key not in protected and counts[key] == 1]
        data = {key: value for key, value in parsed.items() if key not in {"rows", "huakang_b_history", "business_details", "source_warnings", "workbook_scope"}}
        data.update(rows=rows, huakang_b_archive=digest, huakang_b_archive_count=len(archived),
                    huakang_b_terminal_rows=terminal_rows, huakang_b_history_points=[row["source_row"] for row in archived])
        if parsed.get("jp_report"):
            data["jp_holds"] = preview["jp_changes"]["holds"]
        if origin == "business":
            data["business_source"] = dict(system="CUSTOMER_ORDER_CENTER", source_kind="GENERATED")
        profile = dict(customer_code=code, scope_mode="INCREMENTAL", as_of_date=as_of_date)
        batch = core.create_import_batch(db, FACTORY, "WEEKLY_SCHEDULE",
            SimpleNamespace(filename=filename, content_type=content_type), content, user, profile,
            parsed_source=data, multi_customer_slice=True,
            authorize_import=lambda db, actor, factory, customer_code: actor)
        results.append(dict(batch_id=batch.id, customer_code=code, row_count=len(rows),
                            history_count=len(archived), duplicate=batch.duplicate))
    if origin == "business":
        for batch in results:
            code = batch["customer_code"]
            if batch["duplicate"] and code not in published:
                core._audit(db, user, FACTORY, "BUSINESS_SCHEDULE_SYNCED", "carton_import_batch",
                            batch["batch_id"], dict(customer_code=code, source_kind="GENERATED"))
    if not has_receipt or any(not batch["duplicate"] for batch in results):
        core._audit(db, user, FACTORY, ARCHIVE_EVENT, "huakang_b_schedule", digest,
                    {**{key: value for key, value in preview.items() if key != "customers"}, "batches": results,
                     "workbook_scope": parsed.get("workbook_scope", "review"),
                     "origin": origin, "filename": archive.file_name if archive else Path(filename.replace("\\", "/")).name[:255]})
    db.commit()
    return dict(preview=preview, batches=results)


def jp_changes(db, code, parsed, day, digest, actor, origin):
    """Compare with the effective warehouse copy, never retire a missing SO by inference."""
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read
    from app.services.carton_schedule_tracking import demand_snapshot
    from app.services.carton_schedule_decisions import changes

    def key(row):
        return identity(dict(row, schedule_customer_code=code))

    def describe(row):
        return f"{row.get('item_no')} · {row.get('packaging_version') or '版本未填'} · {row.get('quantity')} 件 · {row.get('carton_rule') or '?'} 件/箱 · {row.get('carton_count') or '?'} 箱"

    rows = [row for row in parsed["rows"] if row["order_type"] in TRACKED_TYPES or row["schedule_section"] == "CANCELLED"]
    incoming = {key(row): row for row in rows}
    history = Counter(key(row) for row in parsed["huakang_b_history"] if row["order_type"] in TRACKED_TYPES)
    by_so = defaultdict(list)
    for row in rows:
        if row.get("source_reference"):
            by_so[normalized(row["source_reference"])].append(row)
    holds = {}
    changed, cancelled, inspected, restored = [], [], 0, []
    with schedule_read(db, FACTORY) as read:
        effective = for_read(read)
        for batch, _ in read.ordered_entries:
            if batch.status == "REJECTED":
                continue
            meta = read.projection(batch)
            if (meta.get("schedule_customer") or {}).get("customer_code") != code:
                continue
            # The same operator may have lost the confirmation response. Reuse the
            # original comparison only for this exact file and still-active batch.
            if batch.source_sha256 == digest:
                events = db.scalars(select(CartonAuditEvent.detail_json).where(
                    CartonAuditEvent.factory_id == FACTORY, CartonAuditEvent.actor_user_id == actor,
                    CartonAuditEvent.event_type == ARCHIVE_EVENT, CartonAuditEvent.entity_id == digest
                ).order_by(CartonAuditEvent.sequence))
                for body in events:
                    saved = json.loads(body)
                    if (saved.get("origin") == origin and saved.get("as_of_date") == day
                            and saved.get("jp_changes") and any(entry["batch_id"] == batch.id
                            and entry["customer_code"] == code for entry in saved["batches"])):
                        return saved["jp_changes"]
            previous_day = (meta.get("schedule_coverage") or {}).get("as_of_date")
            if day and previous_day and day < previous_day and batch.source_sha256 != digest:
                raise HTTPException(409, f"JP 已有 {previous_day} 的更新排期，请核对版本日期")
        for prior_key, source in effective.good.items():
            old = source.row
            if old.get("schedule_customer_code") != code:
                continue
            current = incoming.get(prior_key)
            so = old.get("source_reference") or old.get("contract_no")
            if old.get("schedule_section") == "CANCELLED":
                if current and current["schedule_section"] == "PENDING":
                    restored.append(f"{so} · 已从取消单恢复，请先核对原采购及余量")
                continue
            if old.get("schedule_section") != "PENDING" or old.get("order_type") != "正单":
                continue
            if current:
                if current["schedule_section"] == "CANCELLED":
                    cancelled.append(str(so))
                else:
                    before, after = demand_snapshot(old), demand_snapshot(current)
                    delta = changes(before, after)
                    if delta:
                        dates = [f"{k} {before[v]} → {after[v]}" for k, v in
                                 (("验货日期", "inspection_window"), ("客户交期", "customer_due_date")) if k in delta]
                        changed.append(f"{so} · {'、'.join(delta)} · {describe(old)} → {describe(current)}"
                                       + (" · " + "、".join(dates) if dates else ""))
                continue
            if history[prior_key] == 1:
                inspected += 1
                continue
            candidates = by_so.get(normalized(old.get("source_reference")), [])
            if candidates:
                holds[prior_key] = f"{so} · 货号或包装待核对 · {describe(old)} → " + " / ".join(map(describe, candidates))
            elif parsed["jp_complete"]:
                holds[prior_key] = f"{so} · 新排期未找到原单，请查拆单、转单或合并备注"
        for row in rows:
            ident = key(row)
            if ident in effective.archived_b_keys and ident not in effective.good and row["schedule_section"] == "PENDING":
                restored.append(f"{row['source_reference']} · 已验货后重新出现，请核实返工或重验及原采购")
    return dict(holds=holds, changed=changed, cancelled=cancelled, inspected=inspected, restored=restored)
