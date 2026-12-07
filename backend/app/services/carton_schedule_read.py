"""Request-scoped live evidence and bounded reuse of immutable PostgreSQL import JSON."""

import hashlib
import json
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from functools import cached_property
from sys import getsizeof
from threading import Lock
from time import monotonic
from weakref import ref

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import defer

from app.models.carton_procurement import CartonImportBatch

_INVALID_SUMMARY = object()
_CACHE_LIMIT_BYTES = 64 * 1024 * 1024
_CACHE_LIMIT_ENTRIES = 128
_CACHE_MAX_AGE = 600



def _read_only(*args, **kwargs):
    raise TypeError("Stored schedule evidence is read-only")


class _FrozenDict(dict):
    __slots__ = ()
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _read_only

    def __deepcopy__(self, memo):
        return {key: deepcopy(value, memo) for key, value in self.items()}


class _FrozenList(list):
    __slots__ = ()
    __setitem__ = __delitem__ = append = clear = extend = insert = pop = remove = reverse = sort = __iadd__ = __imul__ = _read_only

    def __deepcopy__(self, memo):
        return [deepcopy(value, memo) for value in self]


def _freeze(value):
    if isinstance(value, _FrozenDict | _FrozenList):
        return value
    if isinstance(value, dict):
        return _FrozenDict((key, _freeze(item)) for key, item in value.items())
    if isinstance(value, list):
        return _FrozenList(_freeze(item) for item in value)
    return value


def _weight(values):
    seen = set()

    def measure(value):
        if id(value) in seen:
            return 0
        seen.add(id(value))
        size = getsizeof(value)
        if isinstance(value, dict):
            return size + sum(measure(key) + measure(item) for key, item in value.items())
        if isinstance(value, list):
            return size + sum(measure(item) for item in value)
        return size

    return sum(measure(value) for value in values)


class _EvidenceCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.size = 0
        self.lock = Lock()

    def get(self, key, version):
        with self.lock:
            if key not in self.entries:
                return None
            stored_version, _content_digest, evidence, size, loaded_at = self.entries[key]
            if stored_version != version or monotonic() - loaded_at > _CACHE_MAX_AGE:
                self.entries.pop(key)
                self.size -= size
                return None
            self.entries.move_to_end(key)
            return evidence

    def recent_version(self, key):
        with self.lock:
            entry = self.entries.get(key)
            if entry and monotonic() - entry[4] <= _CACHE_MAX_AGE:
                return entry[0]
        return None

    def put(self, key, version, content_digest, evidence):
        size = _weight(evidence)
        if size > _CACHE_LIMIT_BYTES:
            return
        with self.lock:
            old = self.entries.pop(key, None)
            if old:
                self.size -= old[3]
            self.entries[key] = (version, content_digest, evidence, size, monotonic())
            self.size += size
            while self.size > _CACHE_LIMIT_BYTES or len(self.entries) > _CACHE_LIMIT_ENTRIES:
                _, (_, _, _, removed, _) = self.entries.popitem(last=False)
                self.size -= removed


_CACHE = _EvidenceCache()


def _version_fields():
    return (
        func.pg_relation_filenode(literal_column("carton_import_batches.tableoid")),
        literal_column("carton_import_batches.xmin::text"),
        literal_column("carton_import_batches.ctid::text"),
    )


def _version(batch, fields):
    return (batch.status, batch.source_sha256, *fields)


def _decode(raw):
    try:
        return json.loads(raw or "{}")
    except (ValueError, TypeError):
        return _INVALID_SUMMARY


def _project(batch, raw):
    from app.services.carton_procurement import _project_weekly_import_summary

    if raw is _INVALID_SUMMARY:
        return {"message": "历史导入批次的解析摘要无法读取，请重新导入原文件"}
    value = dict(raw) if isinstance(raw, dict) else raw
    if isinstance(value, dict) and isinstance(value.get("rows"), list):
        value["rows"] = [dict(row) if isinstance(row, dict) else row for row in value["rows"]]
    _project_weekly_import_summary(batch.id, value)
    return value


class ScheduleRead:
    def __init__(self, db, factory, order_scopes=None):
        self.order_scopes = order_scopes
        self.db = db
        self.factory = factory
        bind = db.get_bind()
        self.namespace = ref(bind.engine) if bind.dialect.name == "postgresql" else None
        self.by_id = {}
        self.versions = {}
        self.summaries = {}
        self.projections = {}
        self.source_indexes = {}

    def _select(self, query):
        if self.namespace is None:
            rows = list(self.db.execute(query))
            self.by_id.update((row[0].id, row[0]) for row in rows)
            return rows
        # The tuple key covers table rewrites and any UPDATE, even a second
        # update in the same transaction. The SHA-256 recorded on fill is
        # therefore bound to exactly the content version witnessed here.
        column = CartonImportBatch.parse_summary_json
        fields = _version_fields()
        metadata = query.options(defer(column)).add_columns(
            *fields, func.pg_current_xact_id_if_assigned().is_(None),
        ).execution_options(populate_existing=True)
        rows = list(self.db.execute(metadata))
        missing = set()
        for row in rows:
            batch = row[0]
            version = _version(batch, row[-4:-1])
            if self.versions.get(batch.id) == version:
                continue
            self.source_indexes.pop(batch.id, None)
            if batch.import_type != "WEEKLY_SCHEDULE" or not row[-1]:
                missing.add(batch.id)
                continue
            key = (self.namespace, self.factory, batch.id)
            saved = _CACHE.get(key, version)
            if saved is None:
                missing.add(batch.id)
            else:
                self.versions[batch.id] = version
                self.summaries[batch.id], self.projections[batch.id] = saved
        self.by_id.update((row[0].id, row[0]) for row in rows)
        if missing:
            # Read the payload and its version together so a concurrent
            # change cannot populate the cache under the previous version.
            batch_model = CartonImportBatch
            candidates = select(batch_model, *fields, func.pg_current_xact_id_if_assigned().is_(None)).where(
                batch_model.factory_id == self.factory, batch_model.id.in_(missing),
            ).execution_options(populate_existing=True)
            available = set()
            for batch, filenode, xmin, ctid, read_transaction in self.db.execute(candidates):
                available.add(batch.id)
                raw = _freeze(_decode(batch.parse_summary_json))
                projected = _freeze(_project(batch, raw)) if batch.import_type == "WEEKLY_SCHEDULE" else raw
                self.summaries[batch.id] = raw
                self.projections[batch.id] = projected
                version = _version(batch, (filenode, xmin, ctid))
                self.versions[batch.id] = version
                if batch.import_type == "WEEKLY_SCHEDULE" and read_transaction:
                    content = hashlib.sha256((batch.parse_summary_json or "").encode("utf-8")).digest()
                    key = (self.namespace, self.factory, batch.id)
                    _CACHE.put(key, version, content, (raw, projected))
            for identifier in missing - available:
                self.by_id[identifier] = None
        return [row for row in rows if self.by_id[row[0].id] is not None]

    @cached_property
    def decisions(self):
        from app.services.carton_schedule_decisions import Decisions
        return Decisions(self)

    @cached_property
    def ordered_entries(self):
        from app.services.carton_schedule_coverage import ordered_batch_query

        return [(row[0], row[1]) for row in self._select(ordered_batch_query(self.factory))]

    def prefetch_batches(self, identifiers):
        missing = set(identifiers) - self.by_id.keys()
        if missing:
            self._select(select(CartonImportBatch).where(
                CartonImportBatch.factory_id == self.factory, CartonImportBatch.id.in_(missing),
            ))
            for identifier in missing:
                self.by_id.setdefault(identifier, None)

    def batch(self, identifier):
        self.prefetch_batches((identifier,))
        return self.by_id[identifier]

    def summary(self, batch):
        if batch.id not in self.summaries:
            self.summaries[batch.id] = _decode(batch.parse_summary_json)
        result = self.summaries[batch.id]
        return {"message": "历史导入批次的解析摘要无法读取，请重新导入原文件"} if result is _INVALID_SUMMARY else result

    def coverage_summary(self, batch):
        self.summary(batch)
        result = self.summaries[batch.id]
        return result if isinstance(result, dict) else {}

    def projection(self, batch):
        if batch.id not in self.projections:
            self.summary(batch)
            self.projections[batch.id] = _project(batch, self.summaries[batch.id])
        return self.projections[batch.id]

    @cached_property
    def matching_rows(self):
        from app.services.carton_schedule_quantity_matching import scope
        result = []
        for batch, _ in self.ordered_entries:
            if batch.status == "REJECTED":
                continue
            rows = self.projection(batch).get("rows", [])
            if self.order_scopes is not None:
                # All competing orders and rows within a customer/contract/item
                # remain visible, including those on other ledger pages.
                rows = [row for row in rows if isinstance(row, dict) and scope(row, source=True) in self.order_scopes]
            result.append((batch.id, rows))
        return result

    @cached_property
    def reviews(self):
        from app.services.carton_schedule_coverage import source_reviews

        if not any(self.coverage_summary(batch).get("schedule_coverage", {}).get("missing_rows")
                   for batch, _ in self.ordered_entries):
            return {}
        return source_reviews(self.db, self.factory)

    @cached_property
    def quantity_matches(self):
        from app.services.carton_schedule_quantity_matching import read_matches

        return read_matches(self.db, self.factory)

    @cached_property
    def po_matches(self):
        from app.services.carton_schedule_order_matching import read_matches

        return read_matches(self.db, self.factory)

    @cached_property
    def plans(self):
        from app.services.carton_order_split import live_plans

        return live_plans(self.db, self.factory)

    @cached_property
    def links(self):
        from app.services.carton_procurement import _schedule_order_links

        return _schedule_order_links(self.db, self.factory)


def current_read(db, factory):
    scope = getattr(db, "info", {}).get(ScheduleRead)
    return scope if scope is not None and scope.factory == factory else None


@contextmanager
def schedule_read(db, factory, *, order_scopes=None):
    previous = db.info.get(ScheduleRead)
    if previous is not None and previous.factory == factory and order_scopes == previous.order_scopes:
        yield previous
        return
    scope = ScheduleRead(db, factory, order_scopes)
    db.info[ScheduleRead] = scope
    try:
        yield scope
    finally:
        if previous is None:
            db.info.pop(ScheduleRead, None)
        else:
            db.info[ScheduleRead] = previous
