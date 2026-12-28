"""Read-only carton receipt comparison. The caller must authorize both views."""
from collections import Counter, defaultdict
from decimal import Decimal
import json

from app.services.carton_schedule_business_evidence import template_example
from app.services.carton_schedule_display_evidence import summary_list, summary_object
from app.services.carton_schedule_read import schedule_read
from app.services.carton_schedule_summary import for_read, valid_quantity
from app.services.carton_schedule_tracking import effective_po, normalized, reuse_source_values

CATEGORIES = ("OK", "MISSING", "WAREHOUSE", "CHECK", "HISTORY")


def ledger_rows(db, factory):
    from app.services.customer_order_queries import Line, statement
    query = statement(factory, view="unshipped").with_only_columns(
        Line.customer_code, Line.customer_name, Line.reference_no, Line.product_no, Line.quantity,
        *(Line.data[key].as_string().label(key) for key in ("contract_no", "po_no", "requested_ship_date", "order_type"))
    ).order_by(Line.customer_code, Line.reference_no, Line.product_no, Line.id)
    for entry in db.execute(query):
        yield dict(customer_code=entry.customer_code, customer_name=entry.customer_name,
                   source_reference=entry.reference_no, item_no=entry.product_no, quantity=entry.quantity,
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
    # Business and warehouse customer codes can differ. Use the explicit binding
    # retained with the upload, never a substring of a customer's display name.
    mappings, uncertain = bindings or (defaultdict(set), set())
    receipts = []
    seen = set()
    for batch, _ in read.ordered_entries:
        if batch.id in seen or batch.status == "REJECTED":
            continue
        seen.add(batch.id)
        data = read.projection(batch)
        customer = summary_object(data, "schedule_customer")
        business = summary_object(data, "business_source")
        code = business.get("customer_code") or customer.get("business_customer_code")
        multi = batch.factory_id == "huakang-b" and data.get("huakang_b_format") and customer.get("customer_code")
        if multi:
            for past in summary_list(data, "huakang_b_terminal_rows"):
                if not isinstance(past, dict) or past.get("supplement_skipped") or template_example(past):
                    continue
                row = dict(past, schedule_customer_code=multi)
                key = effective.key(row)
                if key:
                    receipts.append((normalized(multi), key, row, True))
        for row in summary_list(data, "rows"):
            if not isinstance(row, dict) or row.get("supplement_skipped") or template_example(row):
                continue
            key = effective.key(row)
            if not key:
                continue
            local = normalized(row.get("schedule_customer_code"))
            if code and batch.id in effective.business_batches and not (multi and normalized(code) == local):
                mappings[local].add(normalized(code))
            receipts.append((local, key, row, bool(multi)))

    targets = defaultdict(set)
    for local, codes in mappings.items():
        if len(codes) > 1:
            uncertain.update(codes)
        for code in codes:
            targets[code].add(local)
    uncertain.update(code for code, local_ids in targets.items() if len(local_ids) > 1)
    by_scope = defaultdict(set)
    exact = defaultdict(set)
    for local, key, row, multi in receipts:
        # The multi-customer ledger uses the warehouse code directly and stores
        # the contract as its reference only when both SO and PO are absent.
        codes = set(mappings.get(local, (local,)))
        if multi:
            codes.add(local)
        for code in codes:
            if code in targets and local not in targets[code]:
                uncertain.add(code)
            base = scope(code, row)
            reference = effective_po(row) or (base[1] if multi else "")
            by_scope[base].add(key)
            exact[base + (reference,)].add(key)
    return by_scope, exact, uncertain


def assess(line, effective, by_scope, exact, duplicates, uncertain):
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
    if key in effective.jp_holds:
        return "CHECK", "华康 B 排期需核对"
    if effective.blocked(key):
        problems = effective.conflicts.get(key) or [effective.other_types.get(key)]
        return "CHECK", effective.reference_holds.get(key) or (problems[0] and problems[0].problem) or "新版排期冲突"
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
    if current.batch.id not in effective.business_batches:
        return "WAREHOUSE", "仅仓库导入有效，请沿用原采购关联"
    return "OK", "业务收件与有效排期相符"


def compare(read, lines, *, bindings=None, status="ISSUES", search="", offset=0, limit=50):
    effective = for_read(read)
    by_scope, exact, uncertain = build_index(read, effective, bindings)
    duplicates = Counter(scope(line["customer_code"], line) + (effective_po(line),) for line in lines)
    counts = dict.fromkeys(CATEGORIES, 0)
    keywords = normalized(search).split()
    items = []
    total = 0
    for line in lines:
        category, reason = assess(line, effective, by_scope, exact, duplicates, uncertain)
        counts[category] += 1
        if status == "ISSUES" and category == "OK" or status not in ("ALL", "ISSUES", category):
            continue
        text = normalized(" ".join(str(v or "") for v in (*line.values(), reason)))
        if not all(word in text for word in keywords):
            continue
        if offset <= total < offset + limit:
            items.append(dict(line, status=category, reason=reason))
        total += 1
    return dict(counts=counts, scanned=len(lines), total=total, offset=offset, items=items)


def handoff_check(db, factory, **filters):
    with reuse_source_values(), schedule_read(db, factory) as read:
        return compare(read, list(ledger_rows(db, factory)), bindings=bound_clients(read), **filters)
