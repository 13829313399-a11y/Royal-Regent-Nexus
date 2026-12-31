"""Read-only carton receipt comparison. The caller must authorize both views."""
from collections import Counter, defaultdict
from decimal import Decimal
import json

from app.services.carton_schedule_decisions import row_dates

from app.services.carton_schedule_business_evidence import template_example
from app.services.carton_schedule_display_evidence import summary_list, summary_object, source_kind
from app.services.carton_schedule_read import schedule_read
from app.services.carton_schedule_summary import for_read, valid_quantity
from app.services.carton_schedule_tracking import effective_po, normalized, TRACKED_TYPES

CATEGORIES = ("OK", "MISSING", "WAREHOUSE", "CHECK", "HISTORY")


def indonesia_lines(db, factory):
    from sqlalchemy import select
    from app.models.customer_order_ledger import OrderLedgerLine as Line, OrderLedgerLineSource as Link, OrderLedgerSource as File

    sources = select(Line.id, File.file_name).join(Link, Link.line_id == Line.id).join(
        File, File.id == Link.source_id).where(Line.factory_id == factory, File.factory_id == factory,
        File.customer_code == Line.customer_code, Line.customer_code == "jakks", File.kind == "schedule")
    flags = defaultdict(set)
    for line_id, name in db.execute(sources):
        flags[line_id].add("indonesia" in normalized(name) or "印尼" in name)
    return {key for key, values in flags.items() if values == {True}}


def ledger_rows(db, factory, exclude_indonesia):
    from app.services.customer_order_queries import Line, statement
    excluded = indonesia_lines(db, factory) if exclude_indonesia else set()
    query = statement(factory, view="unshipped").with_only_columns(
        Line.id, Line.customer_code, Line.customer_name, Line.reference_no, Line.product_no, Line.quantity,
        Line.data["reference_no"].as_string().label("raw_so"),
        *(Line.data[key].as_string().label(key) for key in ("contract_no", "po_no", "requested_ship_date", "order_type"))
    ).order_by(Line.customer_code, Line.reference_no, Line.product_no, Line.id)
    for entry in db.execute(query):
        if entry.id in excluded:
            continue
        # The indexed reference falls back to contract or PO when the original SO is empty.
        so = entry.raw_so
        if so is None and normalized(entry.reference_no) not in {normalized(entry.contract_no), normalized(entry.po_no)}:
            so = entry.reference_no
        yield dict(customer_code=entry.customer_code, customer_name=entry.customer_name,
                   source_reference=so or "", item_no=entry.product_no, quantity=entry.quantity,
                   contract_no=entry.contract_no, customer_po=entry.po_no, customer_due_date=entry.requested_ship_date,
                   order_type=entry.order_type)


def scope(code, row):
    return (normalized(code), normalized(row.get("contract_no")), normalized(row.get("item_no")))


def bound_clients(read):
    """Consult local bindings only. Never create a customer or infer one by name."""
    from sqlalchemy import select
    from app.models.carton_procurement import CartonCustomer
    from app.services.carton_business_customers import records

    mappings = defaultdict(set)
    uncertain = set()
    customers = {row.id: row for row in read.db.scalars(select(CartonCustomer).where(
        CartonCustomer.factory_id == read.factory, CartonCustomer.status == "ACTIVE"))}
    for record in records(read.db, read.factory):
        code = normalized(record.code)
        try:
            customer = customers.get(json.loads(record.data_json)["customer_id"])
        except (TypeError, ValueError, KeyError):
            customer = None
        if record.status != "ACTIVE" or not customer:
            uncertain.add(code)
        else:
            mappings[normalized(customer.customer_code)].add(code)
    return mappings, uncertain


def build_index(read, effective, bindings):
    mappings, uncertain = bindings
    receipts = []
    business_batches = set()
    for batch, _ in read.ordered_entries:
        if batch.status == "REJECTED":
            continue
        data = read.projection(batch)
        customer = summary_object(data, "schedule_customer")
        business = summary_object(data, "business_source")
        code = normalized(business.get("customer_code") or customer.get("business_customer_code"))
        owner = normalized(customer.get("customer_code"))
        if source_kind(data) in {"UPLOADED", "GENERATED"} and code and owner:
            mappings[owner].add(code)
            business_batches.add(batch.id)
        for row in summary_list(data, "rows"):
            if not isinstance(row, dict) or template_example(row):
                continue
            local = normalized(row.get("schedule_customer_code"))
            key = effective.key(row)
            if key and local:
                receipts.append((local, key, row))
    targets = defaultdict(set)
    for local, codes in mappings.items():
        if len(codes) > 1:
            uncertain.update(codes)
        for code in codes:
            targets[code].add(local)
    uncertain.update(code for code, local_ids in targets.items() if len(local_ids) > 1)
    by_scope = defaultdict(set)
    exact = defaultdict(set)
    for local, key, row in receipts:
        for code in mappings.get(local, (local,)):
            if code in targets and local not in targets[code]:
                uncertain.add(code)
            base = scope(code, row)
            by_scope[base].add(key)
            exact[base + (effective_po(row),)].add(key)
    return by_scope, exact, uncertain, business_batches


def issue_reason(source):
    kind = str(source.row.get("order_type") or "").strip()
    if not kind:
        return "未填订单类型，需核对原表"
    if kind == "补充合同":
        return "补充合同，先核对正式单及原采购记录"
    if kind == "已恢复订单":
        return "已恢复订单，先核对退单和恢复依据"
    return source.problem or "订单类型待核实"


def exceptions(read, effective):
    # Reuse the same active version and rejection rules as the purchase summary.
    from itertools import chain
    issues = chain(effective.other_types.values(), *effective.conflicts.values(), effective.unidentified)
    for source in issues:
        row = source.row
        if row.get("schedule_section") != "PENDING" or str(row.get("order_type") or "").strip() in TRACKED_TYPES:
            continue
        customer = summary_object(read.projection(source.batch), "schedule_customer")
        yield dict(customer_name=customer.get("customer_name") or row.get("customer_name")
                   or row.get("schedule_customer_code") or "未绑定客户",
                   **{key: row.get(key) for key in ("contract_no", "item_no", "source_reference", "customer_po",
                                                    "quantity", "order_type", "source_sheet", "source_row")},
                   customer_due_date=row.get("customer_due_date") or row.get("source_customer_due_date"),
                   received_at=str(source.batch.created_at)[:10], status="CHECK", reason=issue_reason(source))


def assess(line, effective, by_scope, exact, duplicates, uncertain, business_batches):
    base = scope(line["customer_code"], line)
    identifier = base + (effective_po(line),)
    if not all(base):
        return "CHECK", "台账缺少客户、合同或完整货号"
    if base[0] in uncertain:
        return "CHECK", "本厂业务客户与仓库客户的对应关系待核对"
    if duplicates[identifier] > 1:
        return "CHECK", "台账有多行同一标识，需核对分批"
    keys = exact.get(identifier)
    if not keys:
        if base in by_scope:
            return "CHECK", "合同和货号相同，SO 或 PO 不同"
        return "MISSING", "仓库未查到对应收件" + ("，台账缺订单类型" if not line.get("order_type") else "")
    if len(keys) != 1:
        return "CHECK", "对应多个仓库客户，需核对绑定"
    key, = keys
    if effective.blocked(key):
        problems = effective.conflicts.get(key) or [effective.other_types[key]]
        return "CHECK", issue_reason(problems[0])
    current = effective.good.get(key)
    if not current or current.row.get("schedule_section") != "PENDING":
        return "HISTORY", "仅有历史收件、退单或走货记录"
    row = current.row
    if effective.missing_hold(row, current.batch.id):
        return "CHECK", "全量缺行或纠错待核实"
    if normalized(line.get("customer_po")) != normalized(row.get("customer_po")):
        return "CHECK", "同一 SO 的客户 PO 不同"
    if not valid_quantity(line) or normalized(line.get("customer_due_date")) == "":
        return "CHECK", "台账数量或交期待补"
    if (not valid_quantity(row) or Decimal(str(line["quantity"])) != Decimal(str(row["quantity"]))
            or normalized(line["customer_due_date"]) != normalized(row.get("customer_due_date"))):
        return "CHECK", "数量或走货期不同"
    if current.batch.id not in business_batches:
        return "WAREHOUSE", "仅仓库导入有效，请沿用原采购关联"
    return "OK", "业务收件与有效排期相符"


def handoff_check(db, factory, *, warehouse, status, search, offset, limit, start=None, end=None, exclude_indonesia=False):
    with schedule_read(db, factory) as read:
        effective = for_read(read)
        if warehouse:
            rows = exceptions(read, effective)
        else:
            lines = list(ledger_rows(db, factory, exclude_indonesia))
            by_scope, exact, uncertain, business_batches = build_index(read, effective, bound_clients(read))
            duplicates = Counter(scope(line["customer_code"], line) + (effective_po(line),) for line in lines)

            def checked(line):
                category, reason = assess(line, effective, by_scope, exact, duplicates, uncertain, business_batches)
                return dict(line, status=category, reason=reason)

            rows = map(checked, lines)
        return filtered(rows, status, search, offset, limit, start, end)


def filtered(rows, status, search, offset, limit, start, end):
    words = normalized(search).split()
    counts = dict.fromkeys(CATEGORIES, 0)
    matches = []
    for row in rows:
        if (start or end) and not any((not start or date >= start) and (not end or date <= end)
                                      for date in row_dates(row, "customer_due_date")):
            continue
        if words:
            text = normalized(" ".join(str(v or "") for v in row.values()))
            if not all(word in text for word in words):
                continue
        category = row["status"]
        counts[category] += 1
        if status == "ALL" or status == category or (status == "ISSUES" and category != "OK"):
            matches.append(row)
    matches.sort(key=lambda row: (str(row.get("customer_due_date") or "9999"), str(row.get("contract_no")),
                                  str(row.get("item_no")), str(row.get("source_reference"))))
    return dict(counts=counts, scanned=sum(counts.values()), total=len(matches),
                offset=offset, items=matches[offset:offset + limit])
