"""Request-scoped live evidence and bounded reuse of immutable PostgreSQL import JSON."""

import json
from collections import OrderedDict
from contextlib import contextmanager
from functools import cached_property
from threading import Lock
from time import monotonic
from weakref import ref

from sqlalchemy import JSON, case, cast, event, func, literal_column, or_, select, tuple_
from sqlalchemy.orm import defer

from app.models.carton_procurement import CartonImportBatch

_INVALID_SUMMARY = object()
_CACHE_LIMIT_BYTES = 192 * 1024 * 1024
_CACHE_LIMIT_ENTRIES = 256
_CACHE_MAX_AGE = 600



def _read_only(*args, **kwargs):
    raise TypeError("Stored schedule evidence is read-only")


class _FrozenDict(dict):
    __slots__ = ()
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _read_only

    def __deepcopy__(self, memo):
        return _thaw(self)


class _FrozenList(list):
    __slots__ = ()
    __setitem__ = __delitem__ = append = clear = extend = insert = pop = remove = reverse = sort = __iadd__ = __imul__ = _read_only

    def __deepcopy__(self, memo):
        return _thaw(self)


def _thaw(value):
    if isinstance(value, _FrozenDict):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, _FrozenList):
        return [_thaw(item) for item in value]
    return value


def _freeze(value):
    if type(value) is dict:
        return _FrozenDict({key: _freeze(item) for key, item in value.items()})
    if type(value) is list:
        return _FrozenList([_freeze(item) for item in value])
    return value


class _EvidenceCache:
    def __init__(self, *, limit_bytes=_CACHE_LIMIT_BYTES, limit_entries=_CACHE_LIMIT_ENTRIES):
        self.entries = OrderedDict()
        self.size = 0
        self.lock = Lock()
        self.limit_bytes = limit_bytes
        self.limit_entries = limit_entries

    def get(self, key, version):
        with self.lock:
            if key not in self.entries:
                return None
            stored_version, evidence, size, loaded_at = self.entries[key]
            now = monotonic()
            if stored_version != version or now - loaded_at > _CACHE_MAX_AGE:
                self.entries.pop(key)
                self.size -= size
                return None
            self.entries[key] = (stored_version, evidence, size, now)
            self.entries.move_to_end(key)
            return evidence

    def recent_version(self, key):
        with self.lock:
            entry = self.entries.get(key)
            if entry and monotonic() - entry[3] <= _CACHE_MAX_AGE:
                return entry[0]
        return None

    def put(self, key, version, evidence, size):
        if size > self.limit_bytes:
            return
        with self.lock:
            old = self.entries.pop(key, None)
            if old:
                self.size -= old[2]
            self.entries[key] = (version, evidence, size, monotonic())
            self.size += size
            while self.size > self.limit_bytes or len(self.entries) > self.limit_entries:
                _, (_, _, removed, _) = self.entries.popitem(last=False)
                self.size -= removed


_CACHE = _EvidenceCache()
_CUSTOMER_CODES = _EvidenceCache(limit_bytes=2 * 1024 * 1024, limit_entries=4096)
_INVALID_MESSAGE = _FrozenDict(message="历史导入批次的解析摘要无法读取，请重新导入原文件")


def _version_fields():
    return (
        func.pg_relation_filenode(literal_column("carton_import_batches.tableoid")),
        literal_column("carton_import_batches.xmin::text"),
        literal_column("carton_import_batches.ctid::text"),
    )


def _version(batch, fields):
    return (batch.status, batch.source_sha256, *fields)


def filter_import_customer(db, query, factory, customer, customer_code):
    """Resolve customer headers once per tuple version, preserving the SQL filter."""
    def matches(expression):
        if customer_code == "__UNBOUND__":
            return or_(expression.is_(None), expression == "")
        return expression == customer_code

    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return query.where(matches(customer))
    batch = CartonImportBatch
    fields = (batch.status, batch.source_sha256, *_version_fields())
    namespace = ref(bind.engine)
    cacheable = func.pg_current_xact_id_if_assigned().is_(None)
    metadata = query.with_only_columns(batch.id, *fields, cacheable, maintain_column_froms=True)
    candidates = list(db.execute(metadata.limit(2001)))
    if len(candidates) > 2000 or any(not row[-1] for row in candidates):
        return query.where(matches(customer))

    known = []
    unknown = []
    for identifier, *version, _ in candidates:
        entry = _CUSTOMER_CODES.get((namespace, factory, identifier), tuple(version))
        if entry is None:
            unknown.append(identifier)
        else:
            known.append((identifier, tuple(version), entry[0]))
    if unknown:
        headers = metadata.with_only_columns(batch.id, *fields, cacheable, customer,
                                            maintain_column_froms=True).where(batch.id.in_(unknown))
        for identifier, *version, share, code in db.execute(headers):
            version = tuple(version)
            if share:
                _CUSTOMER_CODES.put((namespace, factory, identifier), version, (code,), 256 + 4 * len(code or ""))
            known.append((identifier, version, code))

    unbound = customer_code == "__UNBOUND__"
    matching, other = [], []
    for identifier, version, code in known:
        group = matching if (code in (None, "") if unbound else code == customer_code) else other
        group.append((identifier, *version))
    versions = tuple_(batch.id, *fields)
    conditions = [(versions.in_(keys), value) for keys, value in ((matching, True), (other, False)) if keys]
    # A concurrent import or update between statements falls through to the
    # original expression. A cached header can only decide its exact tuple.
    return query.where(case(*conditions, else_=matches(customer))) if conditions else query.where(matches(customer))


def _decode(raw):
    try:
        return json.loads(raw or "{}")
    except (ValueError, TypeError):
        return _INVALID_SUMMARY


def _project(batch, raw):
    from app.services.carton_procurement import _project_weekly_import_summary

    if raw is _INVALID_SUMMARY:
        return _INVALID_MESSAGE
    value = dict(raw) if isinstance(raw, dict) else raw
    if isinstance(value, dict):
        for key in ("schedule_customer", "schedule_coverage", "business_source"):
            if key in value and not isinstance(value[key], dict):
                value.pop(key)
        if isinstance(value.get("rows"), list):
            value["rows"] = [dict(row) if isinstance(row, dict) else row for row in value["rows"]]
    _project_weekly_import_summary(batch.id, value)
    return value


def _reverse_changes(original, projected):
    added = tuple(projected.keys() - original.keys())
    replaced = {key: _freeze(value) for key, value in original.items()
                if key not in projected or projected[key] is not value}
    return added, replaced


def _restore(projected, changes):
    added, replaced = changes
    restored = dict(projected)
    for key in added:
        restored.pop(key)
    restored.update(replaced)
    return _FrozenDict(restored)


class _Evidence:
    """One frozen projection and only the fields needed to reconstruct the original."""

    __slots__ = ("projected", "header_changes", "row_changes", "invalid", "size")

    def __init__(self, batch, text):
        original = _decode(text)
        self.invalid = original is _INVALID_SUMMARY or batch.import_type == "WEEKLY_SCHEDULE" and (
            not isinstance(original, dict) or "rows" in original and not isinstance(original["rows"], list)
        )
        self.header_changes = None
        self.row_changes = ()
        raw_text = text or ""
        # Estimate resident data with a few native string scans instead of
        # revisiting the decoded tree. Container tokens count even when nested.
        self.size = (1024 + 3 * len(raw_text) + 256 * raw_text.count("{")
                     + 96 * raw_text.count("[") + 8 * raw_text.count(","))
        if self.invalid:
            self.projected = _INVALID_MESSAGE
        elif batch.import_type == "WEEKLY_SCHEDULE" and isinstance(original, dict):
            projected = _project(batch, original)
            original_header = {key: value for key, value in original.items() if key != "rows"}
            projected_header = {key: value for key, value in projected.items() if key != "rows"}
            self.header_changes = _reverse_changes(original_header, projected_header)
            rows = original.get("rows", [])
            if isinstance(rows, list):
                changes = []
                for index, (before, after) in enumerate(zip(rows, projected.get("rows", []))):
                    if isinstance(before, dict):
                        added, replaced = _reverse_changes(before, after)
                        if added or replaced:
                            changes.append((index, (added, replaced)))
                self.row_changes = tuple(changes)
                self.size += 256 * len(rows)
            self.projected = _freeze(projected)
        else:
            self.projected = _freeze(original)

    def original(self):
        if not self.header_changes:
            return self.projected
        restored = _restore(self.projected, self.header_changes)
        if not self.row_changes:
            return restored
        rows = list(self.projected["rows"])
        for index, changes in self.row_changes:
            rows[index] = _restore(rows[index], changes)
        return _FrozenDict({**restored, "rows": _FrozenList(rows)})


class ScheduleRead:
    def __init__(self, db, factory, order_scopes=None, excluded=frozenset()):
        self.order_scopes = order_scopes
        self.excluded = excluded
        self.db = db
        self.factory = factory
        bind = db.get_bind()
        self.namespace = ref(bind.engine) if bind.dialect.name == "postgresql" else None
        self.invalidate()

    def invalidate(self):
        self.by_id = {}
        self.versions = {}
        self.summaries = {}
        self.evidence = {}
        self.rejected_coverage = {}
        self.source_indexes = {}
        self.coordinates = {}
        for key in ("ordered_entries", "decisions", "matching_rows", "reviews",
                    "quantity_matches", "po_matches", "order_plans", "plans", "links", "order_state", "effective_summary", "references",
                    "export_lineage_events"):
            self.__dict__.pop(key, None)

    def _select(self, query):
        if self.namespace is None:
            rows = list(self.db.execute(query.execution_options(populate_existing=True)))
            self.by_id.update((row[0].id, row[0]) for row in rows)
            return rows
        # The tuple key covers table rewrites and any UPDATE, even a second
        # update in the same transaction.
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
            self.coordinates.pop(batch.id, None)
            self.summaries.pop(batch.id, None)
            self.evidence.pop(batch.id, None)
            self.rejected_coverage.pop(batch.id, None)
            if batch.import_type != "WEEKLY_SCHEDULE" or batch.status == "REJECTED":
                self.versions[batch.id] = version
                continue
            key = (self.namespace, self.factory, batch.id)
            saved = _CACHE.get(key, version) if row[-1] else None
            if saved is None:
                missing.add(batch.id)
            else:
                self.versions[batch.id] = version
                self.evidence[batch.id] = saved
        self.by_id.update((row[0].id, row[0]) for row in rows)
        if missing:
            # Read the payload and its version together so a concurrent
            # change cannot populate the cache under the previous version.
            batch_model = CartonImportBatch
            candidates = select(batch_model, column, *fields, func.pg_current_xact_id_if_assigned().is_(None)).where(
                batch_model.factory_id == self.factory, batch_model.id.in_(missing),
            ).options(defer(column)).execution_options(populate_existing=True)
            available = set()
            for batch, text, filenode, xmin, ctid, read_transaction in self.db.execute(candidates):
                available.add(batch.id)
                version = _version(batch, (filenode, xmin, ctid))
                self.versions[batch.id] = version
                if batch.status == "REJECTED":
                    continue
                value = _Evidence(batch, text)
                self.evidence[batch.id] = value
                if read_transaction:
                    key = (self.namespace, self.factory, batch.id)
                    _CACHE.put(key, version, value, value.size)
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

        return [(row[0], row[1]) for row in self._select(ordered_batch_query(self.factory))
                if row[0].id not in self.excluded]

    @cached_property
    def export_lineage_events(self):
        """Read append-only alternate file receipts once, scoped to active batches."""
        from app.models.carton_procurement import CartonAuditEvent as Event

        identifiers = list({batch.id for batch, _ in self.ordered_entries if batch.status != "REJECTED"})
        events = []
        for offset in range(0, len(identifiers), 400):
            events.extend(self.db.execute(select(Event.sequence, Event.entity_id, Event.detail_json).where(
                Event.factory_id == self.factory, Event.entity_type == "carton_import_batch",
                Event.event_type == "BUSINESS_SCHEDULE_SYNCED",
                Event.entity_id.in_(identifiers[offset:offset + 400]),
            )))
        return sorted(events, key=lambda event: event[0])

    @cached_property
    def references(self):
        from app.services.carton_schedule_references import load

        return load(self)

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
            self.summaries[batch.id] = self._evidence_for(batch).original()
        return self.summaries[batch.id]

    def coverage_summary(self, batch, *, include_rows=True):
        if batch.status == "REJECTED":
            if batch.id not in self.rejected_coverage:
                candidates = {item.id: item for item in self.by_id.values()
                              if item is not None and item.status == "REJECTED" and item.id not in self.rejected_coverage}
                candidates[batch.id] = batch
                self._load_rejected_headers(candidates)
            return self.rejected_coverage[batch.id]
        evidence = self._evidence_for(batch)
        if evidence.invalid:
            return {}
        result = self.summary(batch) if include_rows else evidence.projected
        return result if isinstance(result, dict) else {}

    def _load_rejected_headers(self, batches):
        keys = ("schedule_customer", "schedule_coverage", "business_source")
        if self.namespace is None:
            values = {identifier: _decode(batch.parse_summary_json) for identifier, batch in batches.items()}
        else:
            raw = CartonImportBatch.parse_summary_json
            # jsonb validation detects escapes PostgreSQL cannot extract.
            # Keep text JSON for the actual extraction so audit values retain
            # their number types. Legacy Python JSON still has a raw fallback.
            valid = func.pg_input_is_valid(raw, "jsonb")
            safe_json = cast(case((valid, raw), else_="{}"), JSON)
            rows = self.db.execute(select(CartonImportBatch.id, *(safe_json[key] for key in keys),
                case((valid, None), else_=raw)).where(
                CartonImportBatch.id.in_(batches), CartonImportBatch.factory_id == self.factory,
            ))
            values = {
                identifier: _decode(fallback) if fallback is not None else {
                    key: value for key, value in zip(keys, (customer, coverage, source)) if value is not None
                }
                for identifier, customer, coverage, source, fallback in rows
            }
        for identifier in batches:
            data = values.get(identifier)
            self.rejected_coverage[identifier] = _freeze(
                {key: data[key] for key in keys if key in data} if isinstance(data, dict) else {}
            )

    def _evidence_for(self, batch):
        if batch.id not in self.evidence:
            # A previously handed-out ORM instance can outlive a write that
            # invalidated this scope. Re-read it before using any deferred value.
            current = self.batch(batch.id)
            if batch.id not in self.evidence:
                self.evidence[batch.id] = _Evidence(batch, current.parse_summary_json if current else None)
        return self.evidence[batch.id]

    def projection(self, batch):
        return self._evidence_for(batch).projected

    def row_at(self, batch, sheet, number):
        if batch.id not in self.coordinates:
            rows = {}
            for row in self.projection(batch).get("rows", ()):
                if isinstance(row, dict):
                    key = row.get("source_sheet"), row.get("source_row")
                    rows[key] = None if key in rows else row
            self.coordinates[batch.id] = rows
        return self.coordinates[batch.id].get((sheet, number))

    @cached_property
    def matching_rows(self):
        from app.services.carton_schedule_quantity_matching import scope
        from app.services.carton_schedule_summary import for_read

        effective = for_read(self)
        result = []
        for batch, _ in self.ordered_entries:
            if batch.status == "REJECTED":
                continue
            rows = [row for row in self.projection(batch).get("rows", []) if isinstance(row, dict)
                    and effective.contains(row, batch.id)]
            if self.order_scopes is not None:
                # All competing orders and rows within a customer/contract/item
                # remain visible, including those on other ledger pages.
                rows = [row for row in rows if isinstance(row, dict) and scope(row, source=True) in self.order_scopes]
            result.append((batch.id, rows))
        return result

    @cached_property
    def reviews(self):
        from app.services.carton_schedule_coverage import source_reviews
        from app.services.carton_schedule_display_evidence import summary_list, summary_object

        if not any(summary_list(summary_object(self.coverage_summary(batch, include_rows=False), "schedule_coverage"), "missing_rows")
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
    def order_plans(self):
        from app.services.carton_order_split import plans

        return plans(self.db, self.factory)

    @cached_property
    def plans(self):
        return [plan for plan in self.order_plans if plan["status"] != "CANCELLED"]

    @cached_property
    def order_state(self):
        from app.services.carton_procurement import schedule_order_state

        return schedule_order_state(self.db, self.factory, decisions=True)

    @cached_property
    def links(self):
        from app.services.carton_procurement import _schedule_order_links

        return _schedule_order_links(self.db, self.factory)


def current_read(db, factory):
    scope = getattr(db, "info", {}).get(ScheduleRead)
    return scope if scope is not None and scope.factory == factory else None


@contextmanager
def schedule_read(db, factory, *, order_scopes=None, excluded=frozenset()):
    previous = db.info.get(ScheduleRead)
    if (previous is not None and previous.factory == factory
            and order_scopes == previous.order_scopes and excluded == previous.excluded):
        yield previous
        return
    scope = ScheduleRead(db, factory, order_scopes, excluded)
    db.info[ScheduleRead] = scope

    def invalidate(*_):
        scope.invalidate()

    def invalidate_before_flush(session, *_):
        if any(isinstance(batch, CartonImportBatch) for batch in session.new | session.dirty | session.deleted):
            scope.invalidate()

    def invalidate_on_write(execution):
        if execution.is_select:
            return
        # Order and audit writes retain the read snapshot used to validate a
        # locked bulk operation. Re-read evidence when the source batch changes.
        table = getattr(execution.statement, "table", None)
        if table is None or table.name == CartonImportBatch.__tablename__:
            scope.invalidate()

    listeners = (
        ("do_orm_execute", invalidate_on_write),
        ("before_flush", invalidate_before_flush),
        ("after_commit", invalidate),
        ("after_rollback", invalidate),
    )
    for name, callback in listeners:
        event.listen(db, name, callback)
    try:
        yield scope
    finally:
        for name, callback in listeners:
            event.remove(db, name, callback)
        if previous is None:
            db.info.pop(ScheduleRead, None)
        else:
            db.info[ScheduleRead] = previous
