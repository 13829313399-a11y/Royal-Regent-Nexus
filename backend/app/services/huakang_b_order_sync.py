"""Publish only confirmed, customer-scoped Huakang B orders in the warehouse transaction."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from unicodedata import normalize

from fastapi import HTTPException
from sqlalchemy import select

from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
from app.services import customer_order_ledger as ledger
from app.services.carton_schedule_tracking import normalized

FACTORY = "huakang-b"


def _facts(row):
    contract = normalize("NFKC", row["contract_no"]).strip()
    reference = normalize("NFKC", row.get("source_reference") or row.get("customer_po") or contract).strip()
    product = normalize("NFKC", row["item_no"]).strip()
    if not reference or not product or not contract or max(len(reference), len(product)) > 255:
        raise HTTPException(422, f"请核对 {row['source_sheet']} 第 {row['source_row']} 行合同、SO 和完整子货号")
    return dict(reference_no=reference, contract_no=contract, po_no=row.get("customer_po", ""),
                product_no=product, parent_product_no=row.get("source_item_no", ""),
                product_name_zh=row.get("product_name", ""), product_version=row.get("packaging_version", ""),
                quantity=ledger.decimal_text(ledger.number(row["quantity"])),
                requested_ship_date=row.get("customer_due_date", ""), line_q=row.get("inspection_window", ""),
                units_per_carton=row.get("carton_rule", ""), carton_count=row.get("carton_count", ""),
                note=row.get("note", ""), production_note=row.get("production_note", ""),
                sampling_date=row.get("sampling_date", ""))


def hold_changed_items(db, groups, *, business):
    """An incremental report cannot prove that a changed sub-item is additional demand."""
    incoming = defaultdict(set)
    explicit = set()
    old = defaultdict(set)
    references = defaultdict(set)

    def po_key(code, row):
        return (code, normalized(row.get("contract_no")), normalized(row.get("customer_po")),
                normalized(row.get("item_no")))

    def active(row):
        return row.get("schedule_section") == "PENDING" and row.get("order_type") == "正单"

    def remember(code, so, contract, po, product):
        if code not in groups:
            return
        sku = normalized(product)
        reference = normalized(so)
        if reference and (code, reference) in incoming:
            old[code, reference].add(sku)
        references[code, normalized(contract), normalized(po), sku].add(reference or normalized(po or contract))

    for code, rows in groups.items():
        for row in rows:
            if active(row):
                incoming[code, normalized(row.get("source_reference"))].add(normalized(row["item_no"]))
                if row.get("source_reference"):
                    explicit.add(po_key(code, row))
    if not incoming:
        return []

    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read

    # A warehouse backfill may precede any ledger entries. Use the same effective
    # scope as the warehouse summary (withdrawn/archived rows are not live).
    with schedule_read(db, FACTORY) as scope:
        for source in for_read(scope).good.values():
            row = source.row
            if active(row):
                remember(row.get("schedule_customer_code"), row.get("source_reference"), row.get("contract_no"),
                         row.get("customer_po"), row.get("item_no"))
    if business:
        for code, so, product, contract, po in db.execute(select(
                OrderLedgerLine.customer_code, OrderLedgerLine.reference_no, OrderLedgerLine.product_no,
                OrderLedgerLine.data["contract_no"].as_string(), OrderLedgerLine.data["po_no"].as_string(),
        ).where(OrderLedgerLine.factory_id == FACTORY, OrderLedgerLine.customer_code.in_(groups))):
            remember(code, so, contract, po, product)
    held = []
    for code in list(groups):
        keep = []
        for row in groups[code]:
            if not active(row):
                keep.append(row)
                continue
            key = code, normalized(row.get("source_reference"))
            product = normalized(row["item_no"])
            prior = old.get(key, set())
            if not key[1] and po_key(code, row) in explicit:
                held.append(f"{row['source_sheet']} 第 {row['source_row']} 行 · 本行缺 SO，"
                            "同批已有相同合同、客 PO 及子货号的正单，请核对原 SO")
                continue
            known = references.get(po_key(code, row), set())
            fallback = normalized(row.get("customer_po") or row.get("contract_no"))
            # A legacy fallback and a real SO can describe the same line, in either upload order.
            if known and (key[1] or fallback) not in known and (not key[1] or fallback in known):
                held.append(f"{row['source_sheet']} 第 {row['source_row']} 行 · 同合同、客 PO 和子货号"
                            "已有记录，订单编号与旧单的替代编号无法唯一对应，请核对原 SO")
                continue
            # A complete split (old SKU still present) retains each distinct child.
            if product and product not in prior and prior - incoming.get(key, set()):
                held.append(f"{row['source_sheet']} 第 {row['source_row']} 行 · {row['source_reference']} "
                            f"原子货号 {'、'.join(sorted(prior))}，现为 {row['item_no']}，请核对是否改单")
                continue
            keep.append(row)
        if keep:
            groups[code] = keep
        else:
            del groups[code]
    return held


def orders(groups, business_details=None):
    """The schedule is incremental. Never infer cancellations or shipments from missing rows."""
    by_customer = defaultdict(list)
    for code, rows in groups.items():
        seen = set()
        for row in rows:
            if row["schedule_section"] != "PENDING" or row["order_type"] != "正单":
                continue
            if row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required"):
                raise HTTPException(422, f"请核对 {row['source_sheet']} 第 {row['source_row']} 行的单号、子货号、数量或日期")
            facts = _facts(row)
            if business_details is not None:
                facts.update(business_details[row["source_row"]])
            key = (normalized(facts["reference_no"]), normalized(facts["product_no"]))
            if key in seen:
                raise HTTPException(422, f"{row['source_sheet']} 第 {row['source_row']} 行与本客户其他正单的 SO 和子货号重复，请核对")
            seen.add(key)
            by_customer[code].append((row["source_sheet"], row["source_row"], facts))
    return by_customer


def publish(db, user, by_customer, names, digest, as_of_date, published):
    """Reuse normal ledger identities, versions and reconciliation. Caller owns commit/rollback."""
    counts = dict(created=0, updated=0, unchanged=0)
    actor = ledger.actor_name(user)
    for code, entries in by_customer.items():
        if code in published:
            counts["unchanged"] += len(entries)
            continue
        if len(code) > 64 or len(names[code]) > 128:
            raise HTTPException(422, "客户编码或名称过长，请先核对客户档案")
        new = []

        def save(rows, existing=None):
            controls = dict(huakang_b_archive=digest, as_of_date=as_of_date,
                            order_version=existing.version + 1 if existing else 1)
            return ledger.import_preview(db, preview=dict(factory_id=FACTORY, customer_code=code,
                customer_name=names[code], rows=rows), files=[], source_kind="formal",
                actor=actor, reason=f"华康 B 统一排期定稿 {as_of_date}", controls=controls,
                reconcile_line=existing, expected_revision=existing.revision if existing else None)

        for sheet, number, facts in entries:
            line = ledger.resolve_existing_line(db, FACTORY, code, facts)
            data = dict(facts, id=f"ITEM-{number}", item_sheet_name=sheet,
                        lineage={"source": f"华康 B 排期 {as_of_date} · {sheet} 第 {number} 行"})
            if not line:
                new.append(data)
                continue
            previous = line.data.get("import_controls") or {}
            if (line.factory_id != FACTORY or line.customer_code != code or line.status != "active"
                    or not previous.get("huakang_b_archive") or line.data.get("contract_no") != facts["contract_no"]
                    or previous.get("as_of_date", "") > as_of_date):
                raise HTTPException(409, f"{sheet} 第 {number} 行已有其他来源、更新版本或不同状态的订单，请先核对台账")
            # Excel may serialize the same HKD value with fewer trailing zeros.
            for key in ("unit_price_hkd", "amount_hkd"):
                if facts.get(key) and line.data.get(key):
                    try:
                        if Decimal(str(facts[key])) == Decimal(str(line.data[key])):
                            facts[key] = data[key] = line.data[key]
                    except InvalidOperation:
                        raise HTTPException(409, f"{sheet} 第 {number} 行原币金额无法核对，请先确认台账")
            if all(line.data.get(k) == value for k, value in facts.items()):
                counts["unchanged"] += 1
                continue
            if (line.revision != previous.get("order_version") or line.version != previous.get("order_version")
                    or line.shipped_quantity
                    or db.scalar(select(OrderLedgerDispatch.id).where(OrderLedgerDispatch.line_id == line.id))):
                raise HTTPException(409, f"{sheet} 第 {number} 行订单已经人工变更、下发或走货，请先在台账核对")
            protected = {"unit_price_hkd": "港币单价", "amount_hkd": "港币金额", "po_no": "客 PO",
                         "requested_ship_date": "截数期", "line_q": "行Q期", "received_date": "来单日期"}
            if sheet == "华康B":
                protected.update(units_per_carton="装箱数", carton_count="箱数", product_version="版本", date_code="日期码")
            lost = [label for key, label in protected.items() if key in facts and not facts[key] and line.data.get(key)]
            if lost:
                raise HTTPException(409, f"{sheet} 第 {number} 行缺少原有的{'、'.join(lost)}，请核对后重新导入，未覆盖旧单")
            if "unit_price_hkd" not in facts and "unit_price_hkd" in line.data:
                raise HTTPException(409, f"{sheet} 第 {number} 行涉及已入账的原表资料变更，请用最新 Justplay 原表更新")
            save([data], line)
            counts["updated"] += 1
        if new:
            result = save(new)
            if result["created_count"] != len(new):
                raise HTTPException(409, "订单已有变化，请重新预览华康 B 排期")
            counts["created"] += len(new)
    return counts
