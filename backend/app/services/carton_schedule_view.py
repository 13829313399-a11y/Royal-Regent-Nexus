"""Factory-scoped carton read views. Only GET handlers opt in, after checking factory permissions.

The cached object is internal. Never use it to authorize orders, marks or exports.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
from sys import getsizeof
from threading import Lock
from weakref import ref

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services import carton_dashboard as dashboard, carton_schedule_summary as summary
from app.services.auth import ALLOWED_FACTORY_IDS
from app.services.carton_schedule_tracking import reuse_source_values
from app.services.carton_schedule_read import _EvidenceCache, current_read, schedule_read

# Every dependency of read_context / displayed / build_alerts. In particular,
# marks, decisions, splits, asset references and withdrawals also depend on audit
# records. A shipment reversal has no factory column, so scope it via shipment.
_TABLES = (
    "carton_import_batches", "carton_audit_events", "carton_orders", "carton_order_lines",
    "carton_purchase_order_issues", "carton_customers", "carton_master_records",
    "carton_inventory_movements", "carton_exceptions", "order_ledger_lines",
    "order_ledger_shipments", "order_ledger_shipment_reversals",
)


# These only affect the live, user-specific parts of the dashboard. A change
# should refresh those totals without evicting the shared schedule calculation.
_DASHBOARD_TABLES = ("carton_customer_assignments", "carton_locations", "carton_position_entries")


def _stamp_sql(table):
    # Only fixed application table names are interpolated. No JSON or business
    # values leave the database. Include replacements, deletes and table rewrites,
    # even for old rows whose timestamps and business IDs did not change.
    predicate = "r.factory_id = :factory"
    if table == "order_ledger_shipment_reversals":
        predicate = ("r.shipment_id IN (SELECT id FROM order_ledger_shipments "
                     "WHERE factory_id = :factory)")
    return f"""(SELECT sha256(convert_to(coalesce(string_agg(
        concat_ws('/', r.tableoid, pg_relation_filenode(r.tableoid), r.ctid, r.xmin),
        ',' ORDER BY r.tableoid, r.ctid), ''), 'UTF8'))
        FROM {table} r WHERE {predicate})"""


_STAMP = text("SELECT pg_current_xact_id_if_assigned() IS NULL AND "
              "(:snapshot OR current_setting('transaction_isolation') = 'read committed'), "
              "current_database(), current_user, "
              + ", ".join(map(_stamp_sql, _TABLES + _DASHBOARD_TABLES)))
_VIEWS = _EvidenceCache(limit_entries=len(ALLOWED_FACTORY_IDS), limit_bytes=96 * 1024 * 1024)
_BUILD = {factory: Lock() for factory in ALLOWED_FACTORY_IDS}


@dataclass(frozen=True)
class _Batch:
    id: str
    factory_id: str
    original_filename: str


@dataclass(frozen=True)
class _View:
    today: date
    customers: tuple
    schedule_queue: tuple
    version: str
    processed_rows: int
    latest: dict
    blocked: frozenset
    quiet_exceptions: frozenset
    orders: tuple
    exceptions: tuple
    alerts: tuple


def _retained_size(view):
    # Do not charge every historical workbook to a view that keeps only the
    # effective rows. Count shared objects once and reserve room for lazy fields.
    size = 512 * len(view.schedule_queue)
    seen = set()
    pending = [view]
    while pending and size <= _VIEWS.limit_bytes:
        obj = pending.pop()
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        size += getsizeof(obj)
        if isinstance(obj, dict):
            pending.extend(obj.keys())
            pending.extend(obj.values())
        elif isinstance(obj, (list, tuple, frozenset, set)):
            pending.extend(obj)
        elif isinstance(obj, (_Batch, _View, summary.Item, summary.Source)):
            pending.append(vars(obj))
    return size


def _build(db, factory):
    from app.services.carton_schedule_location import coordinates

    with reuse_source_values(), schedule_read(db, factory) as read:
        context, orders, exceptions, alerts = dashboard.read_alerts(db, factory, include_weekly=True)
        effective = summary.for_read(read)
        items = context.schedule_queue
        version = summary.summary_version(effective, context, items)
        # Detach the only ORM reference on each source. Do not retain the
        # session, identity map, original workbooks or full historical batches.
        batches = {}

        def detach(item):
            batch = item.source.batch
            if batch.id not in batches:
                batches[batch.id] = _Batch(batch.id, batch.factory_id, batch.original_filename)
            source = replace(item.source, batch=batches[batch.id])
            return replace(item, source=source, folded=tuple(map(detach, item.folded)))

        view = _View(
            context.today, tuple(context.customers), tuple(map(detach, items)), version,
            effective.processed_rows, {k: coordinates(v) for k, v in effective.good.items()},
            frozenset(effective.conflicts) | frozenset(effective.other_types) | frozenset(effective.reference_holds),
            frozenset(context.quiet_exceptions), tuple(orders), tuple(exceptions), tuple(alerts),
        )
        return view, _retained_size(view)


def _stamp(db, factory):
    if db.new or db.dirty or db.deleted or db.in_nested_transaction() or current_read(db, factory):
        return None
    connection = db.connection()
    if connection.dialect.name == "postgresql":
        if not db.info.get("carton_view_request"):
            return None
        clean, *versions = connection.execute(_STAMP, {
            "factory": factory, "snapshot": db.info.get("carton_view_snapshot", False),
        }).one()
        return (dashboard.core.business_now().date(), *versions) if clean else None
    if connection.dialect.name == "sqlite":
        # data_version is connection-local and excludes this connection's own
        # commits. total_changes covers those. Never publish uncommitted data.
        raw = connection.connection.driver_connection
        if raw.in_transaction:
            return None
        token = connection.info.setdefault("carton_view_connection", object())
        data = connection.exec_driver_sql("PRAGMA data_version").scalar_one()
        schema = connection.exec_driver_sql("PRAGMA schema_version").scalar_one()
        return dashboard.core.business_now().date(), token, raw.total_changes, data, schema
    return None


def _rebuild(db, factory):
    if db.get_bind().dialect.name == "postgresql":
        # Only a clean, request-owned GET transaction can reach this point.
        # Release it BEFORE checking out the one repeatable-read connection.
        # A separate snapshot prevents a transient insert+delete from polluting
        # the result even when the input versions before and after are identical.
        engine = db.get_bind()
        db.rollback()
        with engine.connect().execution_options(isolation_level="REPEATABLE READ",
                                                 postgresql_readonly=True) as conn:
            with Session(conn, info={"carton_view_request": True, "carton_view_snapshot": True}) as snapshot:
                stamp = _stamp(snapshot, factory)
                view, size = _build(snapshot, factory)
                return stamp, view, size
    # Same physical SQLite connection, but no stale ORM identity map or
    # per-session print split state from the previous projection.
    with Session(db.connection()) as snapshot:
        stamp = _stamp(snapshot, factory)
        view, size = _build(snapshot, factory)
        return stamp, view, size


def _schedule_stamp(stamp):
    # SQLite uses a connection-local change counter for the whole database.
    if len(stamp) == 3 + len(_TABLES) + len(_DASHBOARD_TABLES):
        return stamp[:-len(_DASHBOARD_TABLES)]
    return stamp


def _revision(factory, stamp, viewer):
    # No database identifiers, account information or row values in the response.
    scope = (factory, viewer.id, viewer.authorization_version)
    return sha256(repr((scope, stamp)).encode()).hexdigest()


def revision(db, factory, viewer):
    stamp = _stamp(db, factory)
    if stamp is None:
        raise HTTPException(503, "暂时无法核对数据版本，请稍后刷新")
    return _revision(factory, stamp, viewer)


def _read(db, factory, render, live, *, viewer=None):
    if factory not in _BUILD or (stamp := _stamp(db, factory)) is None:
        return live()
    key = (ref(db.get_bind()), factory)
    for _ in range(3):
        view = _VIEWS.get(key, _schedule_stamp(stamp))
        if view is None:
            # Never hold a pool slot while waiting for the first reader.
            if db.get_bind().dialect.name == "postgresql":
                db.rollback()
            with _BUILD[factory]:
                # A concurrent first visitor may have done all the work.
                stamp = _stamp(db, factory)
                if stamp is None:
                    return live()
                view = _VIEWS.get(key, _schedule_stamp(stamp))
                if view is None:
                    built, view, size = _rebuild(db, factory)
                    stamp = _stamp(db, factory)
                    if stamp is None:
                        return live()
                    if built != stamp or view.today != stamp[0]:
                        continue
                    _VIEWS.put(key, _schedule_stamp(stamp), view, size)
        # A response must never expose nested dictionaries owned by the view.
        result = deepcopy(render(view))
        latest = _stamp(db, factory)
        if latest == stamp:
            if viewer is not None:
                result["live_revision"] = _revision(factory, stamp, viewer)
            return result
        if latest is None:
            return live()
        stamp = latest
    raise HTTPException(409, "排期数据持续变化，请刷新后重试")


def schedule_page(db, factory, *, viewer=None, **filters):
    filters.get("filters", summary.DEFAULT_FILTERS).validate_range()

    def live():
        with schedule_read(db, factory) as read:
            context, _ = dashboard.read_context(db, factory)
            return summary.page(summary.for_read(read), context, refs=read.references, **filters)

    def render(view):
        return summary.page_from_items(view.schedule_queue, view.customers, view.version,
                                       view.processed_rows, **filters)

    return _read(db, factory, render, live, viewer=viewer)


def schedule_location(db, factory, batch_id, sheet, number):
    from app.services.carton_schedule_location import resolve_location

    def render(view=None):
        with schedule_read(db, factory) as read:
            context = dashboard.read_context(db, factory)[0] if view is None else None
            return resolve_location(read, context, batch_id, sheet, number, view=view)

    return _read(db, factory, render, render)


def workspace(db, factory, user, *, watch_updates=False, **filters):
    def render(view=None):
        prepared = None if view is None else (view, view.orders, view.exceptions, view.alerts)
        return dashboard.workspace(db, factory, user, prepared=prepared, **filters)

    return _read(db, factory, render, render, viewer=user if watch_updates else None)
