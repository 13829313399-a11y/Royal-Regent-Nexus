"""Read split provenance from exact, customer-bound schedule creation evidence."""
import json
from hashlib import sha256
from weakref import ref

from sqlalchemy import JSON, and_, case, cast, func, select, tuple_, type_coerce

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services.carton_schedule_read import _EvidenceCache, _version_fields
from app.services.carton_schedule_tracking import customer_key, linked_po_matches, normalized


def _object(value):
    try:
        result = json.loads(value or "{}")
        return result if isinstance(result, dict) else {}
    except (TypeError, ValueError):
        return {}


# Only cache the absence of a split source in an immutable PostgreSQL batch.
# Positive and ambiguous sources retain the original row and permission checks.
_NO_SPLITS = _EvidenceCache()


def _split_summaries(db, factory, batch_ids):
    batch = CartonImportBatch
    raw = batch.parse_summary_json
    where = (batch.factory_id == factory, batch.id.in_(batch_ids), batch.import_type == "WEEKLY_SCHEDULE")
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return {identifier: _object(payload) for identifier, payload in db.execute(select(batch.id, raw).where(*where))}
    engine_key = ref(bind.engine)
    fields = _version_fields()
    read_only = func.pg_current_xact_id_if_assigned().is_(None)
    known = []
    for identifier in batch_ids:
        version = _NO_SPLITS.recent_version((engine_key, factory, identifier))
        if version is not None:
            known.append((identifier, *version))
    payload = raw
    if known:
        unchanged = tuple_(batch.id, batch.status, batch.source_sha256, *fields).in_(known)
        payload = case((and_(read_only, unchanged), None), else_=raw)
    result = {}
    # Metadata and payload are read in one statement. Tuple versions include
    # table rewrites and uncommitted writes always read their own full content.
    query = select(batch.id, batch.status, batch.source_sha256, *fields, read_only, payload).where(*where)
    for identifier, status, source_hash, filenode, xmin, ctid, cacheable, data in db.execute(query):
        if data is None:
            continue
        summary = _object(data)
        rows = summary.get("rows", [])
        if isinstance(rows, list) and any(isinstance(row, dict) and str(row.get("split_source") or "").strip() for row in rows):
            result[identifier] = summary
        elif cacheable:
            _NO_SPLITS.put((engine_key, factory, identifier), (status, source_hash, filenode, xmin, ctid),
                           sha256(data.encode("utf-8")).digest(), ())
    return result


def schedule_split_sources(db, orders):
    """Batch once per authorized order page; never infer links by contract/name."""
    if not orders:
        return {}
    factory = orders[0].factory_id
    if any(order.factory_id != factory for order in orders):
        raise ValueError("Split provenance must belong to one factory")
    by_id = {order.id: order for order in orders}
    # Restrict the JSON order ID in SQL. PostgreSQL uses the same JSON cast as
    # existing audit projections; SQLite also tolerates malformed legacy text.
    if db.bind.dialect.name == "sqlite":
        safe_detail = case((func.json_valid(CartonAuditEvent.detail_json), CartonAuditEvent.detail_json), else_="{}")
        json_detail = type_coerce(safe_detail, JSON)
    else:
        json_detail = cast(CartonAuditEvent.detail_json, JSON)
    evidence = []
    for event in db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.event_type == "SCHEDULE_ORDER_LINKED",
        CartonAuditEvent.entity_type == "schedule_order_link",
        json_detail["order_id"].as_string().in_(list(by_id)),
    )):
        detail = _object(event.detail_json)
        order = by_id.get(detail.get("order_id"))
        if order is None or not detail.get("batch_id"):
            continue
        if any(not normalized(detail.get(key)) or normalized(detail.get(key)) != normalized(getattr(order, key))
               for key in ("order_no", "customer_code", "contract_no", "item_no")):
            continue
        evidence.append((order, detail))
    batch_ids = {detail["batch_id"] for _, detail in evidence}
    if not batch_ids:
        return {}
    from app.services.carton_schedule_read import current_read

    read = current_read(db, factory)
    if read:
        read.prefetch_batches(batch_ids)
        summaries = {}
        for identifier in batch_ids:
            batch = read.batch(identifier)
            if batch is not None and batch.import_type == "WEEKLY_SCHEDULE":
                summary = read.summary(batch)
                if isinstance(summary, dict):
                    summaries[identifier] = summary
    else:
        summaries = _split_summaries(db, factory, batch_ids)
    candidates = {}
    for order, detail in evidence:
        summary = summaries.get(detail["batch_id"], {})
        rows = summary.get("rows", [])
        if not isinstance(rows, list):
            continue
        source = [row for row in rows if isinstance(row, dict)
                  and row.get("source_sheet") == detail.get("source_sheet")
                  and row.get("source_row") == detail.get("source_row")]
        if len(source) != 1 or not detail.get("source_sheet") or not isinstance(detail.get("source_row"), int):
            continue
        row = source[0]
        # Legacy raw buyer names remain evidence; they never authorize a new mapping.
        if not customer_key(row) or customer_key(row) != detail.get("customer"):
            continue
        customer = summary.get("schedule_customer")
        batch_code = customer.get("customer_code") if isinstance(customer, dict) else None
        if any(code and normalized(code) != normalized(order.customer_code)
               for code in (row.get("schedule_customer_code"), batch_code)):
            continue
        if any(normalized(row.get(key)) != normalized(getattr(order, key)) for key in ("contract_no", "item_no")):
            continue
        if (detail.get("po_semantics") == "SOURCE_PO" and normalized(detail.get("customer_po")) != normalized(order.customer_po)
                or not linked_po_matches(row, order.customer_po)):
            continue
        source_contract = str(row.get("split_source") or "").strip()
        if not source_contract:
            continue
        trace = dict(source_contract_no=source_contract, current_contract_no=order.contract_no,
                     batch_id=detail["batch_id"], source_sheet=detail["source_sheet"], source_row=detail["source_row"])
        candidates.setdefault(order.id, []).append(trace)
    # Conflicting creation evidence is deliberately not guessed away.
    return {identifier: traces[0] for identifier, traces in candidates.items()
            if all(trace == traces[0] for trace in traces)}
