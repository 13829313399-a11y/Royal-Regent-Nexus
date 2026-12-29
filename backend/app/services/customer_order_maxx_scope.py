"""Protect Huaxing MAXX PO totals from a second posting by assortment."""
from collections import defaultdict
import re

from fastapi import HTTPException
from sqlalchemy import select

from app.models.customer_order_ledger import OrderLedgerLine as Line


def _scope(row):
    sku = str(row.get('product_no') or '').strip()
    part = re.fullmatch(r'(\d{6}-\d{3})(-\d+)?', sku)
    if not part:
        return
    for field in ('po_no', 'reference_no', 'contract_no'):
        po = str(row.get(field) or '').strip().upper()
        if re.fullmatch(r'PO-HK-\d+', po):
            yield (po, part[1]), bool(part[2])


def conflicts(rows, db=None):
    """Return per-row warnings. Never identify siblings by stripping a suffix."""
    scopes = [set(_scope(row)) for row in rows]
    found = defaultdict(set)
    for entries in scopes:
        for key, detail in entries:
            found[key].add(detail)
    if found and db is not None:
        statement = select(Line.reference_no, Line.product_no, Line.data['po_no'].as_string(),
                           Line.data['contract_no'].as_string()).where(
            Line.factory_id == 'huaxing', Line.customer_code == 'maxx')
        for ref, product, po, contract in db.execute(statement):
            for key, detail in _scope(dict(reference_no=ref, product_no=product, po_no=po, contract_no=contract)):
                if key in found:
                    found[key].add(detail)
    for entries in scopes:
        yield next((f'{po} / {sku} 同时出现总货号和分款货号，请核对台账与本批明细，只按一个口径入账'
                    for (po, sku), _ in sorted(entries) if len(found[po, sku]) > 1), '')


def check_posting(db, rows):
    from .buzzbee_schedule import book_scope, reserve
    reserve(db, book_scope('huaxing', 'maxx'))
    for message in conflicts(rows, db):
        if message:
            raise HTTPException(409, message)
