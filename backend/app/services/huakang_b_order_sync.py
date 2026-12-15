"""Publish only confirmed, customer-scoped Huakang B orders in the warehouse transaction."""
from collections import defaultdict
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
        raise HTTPException(422, f"请核对 ITEM 第 {row['source_row']} 行合同、SO 和完整子货号")
    return dict(reference_no=reference, contract_no=contract, po_no=row.get("customer_po", ""),
                product_no=product, parent_product_no=row.get("source_item_no", ""),
                product_name_zh=row.get("product_name", ""), product_version=row.get("packaging_version", ""),
                quantity=ledger.decimal_text(ledger.number(row["quantity"])),
                requested_ship_date=row.get("customer_due_date", ""), line_q=row.get("inspection_window", ""),
                units_per_carton=row.get("carton_rule", ""), carton_count=row.get("carton_count", ""),
                note=row.get("note", ""), production_note=row.get("production_note", ""),
                sampling_date=row.get("sampling_date", ""))


def orders(groups):
    """The schedule is incremental. Never infer cancellations or shipments from missing rows."""
    by_customer = defaultdict(list)
    for code, rows in groups.items():
        seen = set()
        for row in rows:
            if row["schedule_section"] != "PENDING" or row["order_type"] != "正单":
                continue
            if row.get("match_status") == "REVIEW_REQUIRED" or row.get("date_review_required"):
                raise HTTPException(422, f"请核对 ITEM 第 {row['source_row']} 行的单号、子货号、数量或日期")
            facts = _facts(row)
            key = (normalized(facts["reference_no"]), normalized(facts["product_no"]))
            if key in seen:
                raise HTTPException(422, f"ITEM 第 {row['source_row']} 行与本客户其他正单的 SO 和子货号重复，请核对")
            seen.add(key)
            by_customer[code].append((row["source_row"], facts))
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

        for number, facts in entries:
            line = ledger.resolve_existing_line(db, FACTORY, code, facts)
            data = dict(facts, id=f"ITEM-{number}", item_sheet_name="ITEM表",
                        lineage={"source": f"华康 B 排期 {as_of_date} · ITEM表 第 {number} 行"})
            if not line:
                new.append(data)
                continue
            previous = line.data.get("import_controls") or {}
            if (line.factory_id != FACTORY or line.customer_code != code or line.status != "active"
                    or not previous.get("huakang_b_archive") or line.data.get("contract_no") != facts["contract_no"]
                    or previous.get("as_of_date", "") > as_of_date):
                raise HTTPException(409, f"ITEM 第 {number} 行已有其他来源、更新版本或不同状态的订单，请先核对台账")
            if all(line.data.get(k) == value for k, value in facts.items()):
                counts["unchanged"] += 1
                continue
            if (line.revision != previous.get("order_version") or line.version != previous.get("order_version")
                    or line.shipped_quantity
                    or db.scalar(select(OrderLedgerDispatch.id).where(OrderLedgerDispatch.line_id == line.id))):
                raise HTTPException(409, f"ITEM 第 {number} 行订单已经人工变更、下发或走货，请先在台账核对")
            save([data], line)
            counts["updated"] += 1
        if new:
            result = save(new)
            if result["created_count"] != len(new):
                raise HTTPException(409, "订单已有变化，请重新预览华康 B 排期")
            counts["created"] += len(new)
    return counts
