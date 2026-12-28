"""Resolve only customer facts available on the same factory's released orders."""
from collections import defaultdict
import re
import unicodedata

from fastapi import HTTPException
from sqlalchemy import inspect, select

from app.models.customer_order_ledger import OrderLedgerDispatch
from app.services.fabric_procurement_parser import digest


def key(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


def identify_customers(db, parsed, factory_id):
    requested = [row for row in parsed["rows"] if not row["errors"] and not row["facts"].get("customer_name")
        and row["facts"].get("source_category") != "RETURN"
        and any(row["facts"].get(field) for field in ("release_no", "production_no", "style_no"))]
    if not requested or not inspect(db.connection()).has_table(OrderLedgerDispatch.__tablename__):
        return digest([])
    by_release, by_style, by_code = defaultdict(list), defaultdict(list), defaultdict(list)
    seen = set()
    query = select(OrderLedgerDispatch).where(OrderLedgerDispatch.factory_id == factory_id,
        OrderLedgerDispatch.recipient == "cutting").order_by(OrderLedgerDispatch.line_id, OrderLedgerDispatch.version.desc())
    for dispatch in db.scalars(query.execution_options(yield_per=200)):
        if dispatch.line_id in seen:
            continue
        seen.add(dispatch.line_id)
        snapshot = dispatch.snapshot
        name = str(snapshot.get("customer_name") or "").strip()
        if not name or snapshot.get("status") == "cancelled":
            continue
        proof = (name, dispatch.id, dispatch.version)
        for mapping, field in ((by_release, "customer_release_no"), (by_style, "product_no"), (by_code, "customer_code")):
            if value := key(snapshot.get(field)):
                mapping[value].append(proof)
    evidence = []
    for row in requested:
        facts = row["facts"]
        release = key(facts.get("release_no") or facts.get("production_no"))
        style = key(facts.get("style_no"))
        if release:
            proofs = by_release.get(release, [])
            candidates = sorted({proof[0] for proof in proofs})
            if len(candidates) == 1:
                facts.update(customer_name=candidates[0], customer_basis="同厂放产号匹配")
            else:
                row["warnings"].append("放产号未匹配到唯一客户，保留客名为空")
        elif style:
            prefix = re.split(r"[\s_./-]+", style, maxsplit=1)[0]
            proofs = by_style.get(style, []) or (by_code.get(prefix, []) if prefix != style else [])
            candidates = sorted({proof[0] for proof in proofs})
            if candidates:
                row["customer_suggestions"] = candidates
                row["warnings"].append("货号提示仅供核对，确认后才写入客户")
        else:
            continue
        if proofs:
            evidence.append((row["row_key"], sorted(proofs)))
            row["raw"]["customer_lookup"] = sorted(proofs)
    return digest(evidence)


def confirm_customers(parsed, choices):
    candidates = {row["row_key"]: row for row in parsed["rows"] if row.get("customer_suggestions")}
    for row_key, customer in choices.items():
        row = candidates.get(row_key)
        if not row or customer not in row["customer_suggestions"]:
            raise HTTPException(409, "客户建议已变化，请重新预览并确认")
        row["facts"].update(customer_name=customer, customer_basis="货号建议人工确认")
