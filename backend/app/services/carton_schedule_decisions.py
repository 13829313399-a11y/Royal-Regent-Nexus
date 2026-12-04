"""Schedule evidence at placement and at warehouse review, scoped to a single factory."""
from collections import defaultdict
from datetime import date
from functools import cached_property
from decimal import Decimal, InvalidOperation
import json
import re

from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonOrder
from app.services.carton_schedule_tracking import demand_snapshot, identity, normalized
from app.services.carton_schedule_quantity_matching import BASIS as QUANTITY_BASIS

PLACED = {"PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED"}
DATE_TOKEN = re.compile(r"(?<![0-9])([0-9]{4}-[0-9]{2}-[0-9]{2})(?![0-9])")


def valid_dates(value):
    dates = set()
    for token in DATE_TOKEN.findall(str(value or "")):
        try:
            dates.add(date.fromisoformat(token).isoformat())
        except ValueError:
            continue
    return sorted(dates)


def row_dates(row, field):
    return sorted(set(valid_dates(row.get(field)) + valid_dates(row.get("source_" + field))))


def changes(before, after, *, manual=False):
    if not before:
        return []
    result = []
    if after.get("section") == "CANCELLED" and before.get("section") != "CANCELLED":
        return ["退单"]
    if after.get("section") in {"SHIPPED", "CANCELLED"}:
        return []
    for key, label in (("quantity", "数量"), ("carton_rule", "装箱")):
        if before.get(key) != after.get(key):
            result.append(label)
    date_fields = [("customer_due_date", "客户交期")]
    if not manual:
        date_fields.append(("inspection_window", "验货日期"))
    for key, label in date_fields:
        new_dates = valid_dates(after.get(key))
        if new_dates and valid_dates(before.get(key)) != new_dates:
            result.append(label)
    return result


def snapshot(row, batch, sequence):
    return dict(demand_snapshot(row), section=row.get("schedule_section") or "PENDING",
                identity=row.get("schedule_identity") or identity(row), batch_id=batch.id,
                batch_time=batch.created_at, sequence=sequence, source_sheet=row.get("source_sheet"),
                source_row=row.get("source_row"))


def differs(order, row):
    try:
        qty = order.product_order_quantity
        if qty is not None and row.get("quantity") is not None and Decimal(str(row["quantity"])) != qty:
            return True
    except (ValueError, InvalidOperation):
        pass
    due = row_dates(row, "customer_due_date")
    return bool(due and order.customer_due_date and order.customer_due_date not in due)


def purchase_identity(data, *, source=False):
    """The real PO is necessary to reconstruct an implicit historical link."""
    fields = ("schedule_customer_code" if source else "customer_code", "contract_no", "item_no", "customer_po")
    return tuple(normalized(data.get(field)) for field in fields)


class Decisions:
    """Latest unambiguous source per identity plus the immutable versions needed to prove a change."""

    def __init__(self, read):
        self.read = read
        self.history = defaultdict(list)
        self.rows = {}
        self.valid_batches = set()
        self.placed_quantity_sources = defaultdict(dict)
        sources = dict(read.matching_rows)
        for batch, sequence in read.ordered_entries:
            if batch.status == "REJECTED":
                continue
            self.valid_batches.add(batch.id)
            batch_rows = sources[batch.id]
            quantity_coordinates = {(r.get("source_sheet"), r.get("source_row")): r["schedule_identity"]
                for r in batch_rows if isinstance(r, dict) and r.get("match_basis") == QUANTITY_BASIS
                and r.get("schedule_identity") and not r.get("legacy_match_stale") and not r.get("schedule_identity_duplicate")}
            if quantity_coordinates:
                # The live matching projection deliberately removes stale order IDs.
                # The immutable original proves an already placed order for historical
                # reminders only. It never authorizes an association or an operation.
                for original in read.summary(batch).get("rows", []):
                    if not isinstance(original, dict) or original.get("match_basis") != QUANTITY_BASIS:
                        continue
                    k = quantity_coordinates.get((original.get("source_sheet"), original.get("source_row")))
                    if k and original.get("order_status") in PLACED and original.get("order_id"):
                        self.placed_quantity_sources[k][batch.id] = original["order_id"]
            for row in batch_rows:
                key = row.get("schedule_identity") if isinstance(row, dict) else None
                if key:
                    self.rows.setdefault(key, row)
                    self.history[key].append((batch, sequence, row))
        self.formal = {}
        self.observed = {}
        self.links_at = {}
        self.placed_identity = {}
        active_claims = defaultdict(set)
        order_identity = {}
        self.recorded_placement = set()
        self.anchors = {}
        self.reviews = {}
        events = read.db.execute(select(CartonAuditEvent.sequence, CartonAuditEvent.entity_id,
            CartonAuditEvent.event_type, CartonAuditEvent.detail_json).where(
            CartonAuditEvent.factory_id == read.factory,
            CartonAuditEvent.event_type.in_(("ORDER_CREATED", "ORDER_UPDATED", "ORDER_CANCELLED", "ORDER_DELETED",
                                             "HISTORY_ORDER_DELETED", "SCHEDULE_ORDER_LINKED",
                                             "ORDER_SUBMITTED_SUPPLIER", "HISTORY_ORDER_PLACED", "HISTORY_ORDER_IMPORTED",
                                             "SCHEDULE_ORDER_ANCHORED", "SCHEDULE_CHANGE_REVIEWED")))
            .order_by(CartonAuditEvent.sequence))
        for seq, entity, kind, raw in events:
            try:
                detail = json.loads(raw or "{}")
            except (ValueError, TypeError):
                detail = {}
            if not isinstance(detail, dict):
                detail = {}
            if kind in {"ORDER_CANCELLED", "ORDER_DELETED", "HISTORY_ORDER_DELETED"}:
                active_claims[order_identity.pop(entity, None)].discard(entity)
                continue
            if kind in {"ORDER_CREATED", "ORDER_UPDATED", "HISTORY_ORDER_IMPORTED"}:
                facts = detail.get("after") if kind == "ORDER_UPDATED" else detail
                active_claims[order_identity.pop(entity, None)].discard(entity)
                if isinstance(facts, dict):
                    signature = purchase_identity(facts)
                    order_identity[entity] = signature
                    if all(signature):
                        active_claims[signature].add(entity)
                if kind != "HISTORY_ORDER_IMPORTED":
                    continue
            if kind == "SCHEDULE_ORDER_LINKED":
                if detail.get("batch_id") in self.valid_batches and detail.get("order_id"):
                    self.links_at.setdefault((entity, detail["order_id"]), seq)
                continue
            source = detail.get("schedule_snapshot")
            source = source if isinstance(source, dict) else {}
            if kind in {"SCHEDULE_CHANGE_REVIEWED", "SCHEDULE_ORDER_ANCHORED"} and source.get("batch_id") not in self.valid_batches:
                continue
            if kind == "SCHEDULE_CHANGE_REVIEWED":
                self.reviews[entity, detail.get("order_id", "")] = source
            elif kind == "SCHEDULE_ORDER_ANCHORED":
                if source.get("identity"):
                    self.anchors.setdefault((source["identity"], entity), source)
            else:
                if kind == "HISTORY_ORDER_IMPORTED":
                    if detail.get("status") in PLACED:
                        self.observed.setdefault(entity, seq)
                else:
                    self.formal.setdefault(entity, seq)
                    signature = order_identity.get(entity)
                    if signature and active_claims[signature] == {entity}:
                        self.placed_identity[entity] = signature
                recorded = detail.get("schedule_snapshots")
                if not isinstance(recorded, list):
                    continue
                self.recorded_placement.add(entity)
                for anchored in recorded:
                    if isinstance(anchored, dict) and anchored.get("identity") and anchored.get("batch_id") in self.valid_batches:
                        self.anchors.setdefault((anchored["identity"], entity), anchored)

    @cached_property
    def duplicate_versions(self):
        # Duplicate rows get coordinate-specific operation keys. Retain the last
        # ambiguous version of the business identity when rebuilding a lost basis.
        latest = {}
        for history in self.history.values():
            for _, sequence, row in history:
                if sequence and row.get("schedule_identity_duplicate"):
                    key = identity(row)
                    latest[key] = max(sequence, latest.get(key, 0))
        return latest

    def manual_reconstruction_basis(self, key, marked_at):
        history = self.history.get(key, ())
        barrier = self.duplicate_versions.get(key, 0)
        before = next((entry for entry in history if entry[1] and barrier < entry[1] <= marked_at), None)
        return before or next((entry for entry in reversed(history) if entry[1] and entry[1] > max(barrier, marked_at)), None)

    def latest(self, key):
        batch, seq, row = self.history[key][0]
        return snapshot(row, batch, seq)

    @cached_property
    def matches(self):
        if not self.rows:
            return {}
        result = dict(self.read.po_matches["matches"])
        ambiguous = set(self.read.po_matches["ambiguous"])
        for order_id, proofs in self.read.quantity_matches.items():
            for proof in proofs:
                key = proof["schedule_identity"]
                if proof.get("ambiguous"):
                    ambiguous.add(key)
                elif key not in ambiguous and key not in result:
                    result[key] = [order_id]

        # A placement snapshot can still prove which PO-less purchase changed after
        # a quantity amendment stops matching the live quantity-and-packing rule.
        # This association is for reminders only. Access and purchase matching use
        # the existing live solvers.
        reservations = defaultdict(set)
        for mapping in (result, self.read.po_matches["ambiguous"], self.read.links):
            for key, identifiers in mapping.items():
                for identifier in identifiers:
                    reservations[identifier].add(key)
        for identifier, proofs in self.read.quantity_matches.items():
            reservations[identifier].update(proof["schedule_identity"] for proof in proofs)
        anchored = defaultdict(set)
        for key, identifier in self.anchors:
            anchored[key].add(identifier)
            reservations[identifier].add(key)

        historical_quantity = {key: set(proofs.values()) for key, proofs in self.placed_quantity_sources.items()}
        for key, identifiers in historical_quantity.items():
            for identifier in identifiers:
                reservations[identifier].add(key)
        candidates = {}
        for key, row in self.rows.items():
            if (key in result or key in ambiguous or row.get("schedule_identity_duplicate")
                    or row.get("legacy_match_stale") or self.read.reviews.get(key, {}).get("status") == "NO_LONGER_REQUIRED"):
                continue
            identifiers = anchored[key] or ({row["order_id"]} if row.get("order_id") else historical_quantity.get(key, set()))
            if len(identifiers) == 1:
                identifier = next(iter(identifiers))
                if not reservations[identifier] - {key}:
                    candidates[key] = identifier
        if candidates:
            orders = {o.id: o for o in self.read.db.scalars(select(CartonOrder).where(
                CartonOrder.factory_id == self.read.factory, CartonOrder.id.in_(set(candidates.values())),
                CartonOrder.order_kind == "REGULAR", CartonOrder.deleted_at.is_(None), CartonOrder.status != "CANCELLED"))}
            for key, identifier in candidates.items():
                row = self.rows[key]
                order = orders.get(identifier)
                if not order or any(normalized(getattr(order, field)) != normalized(row.get(source)) for field, source in
                                    (("customer_code", "schedule_customer_code"), ("contract_no", "contract_no"), ("item_no", "item_no"))):
                    continue
                po = normalized(order.customer_po)
                if (not po and (identifier in anchored[key] or identifier in historical_quantity.get(key, set()))) or po in {normalized(row.get("source_reference")), normalized(row.get("customer_po"))}:
                    result[key] = [identifier]
        return result

    @cached_property
    def source_claims(self):
        claims = defaultdict(set)
        for key, history in self.history.items():
            for _, _, row in history:
                signature = purchase_identity(row, source=True)
                if all(signature):
                    claims[signature].add(key)
        return claims

    def linked_at(self, key, order_id, row, sequence, batch_id):
        if row.get("legacy_match_stale") or row.get("schedule_identity_duplicate"):
            return False
        if row.get("order_id"):
            return row["order_id"] == order_id
        archived = self.placed_quantity_sources.get(key, {}).get(batch_id)
        if archived:
            return archived == order_id
        linked = self.links_at.get((key, order_id))
        if linked and linked <= sequence and order_id in self.read.links.get(key, ()):
            return True
        signature = self.placed_identity.get(order_id)
        if not signature or not all(signature) or purchase_identity(row, source=True) != signature:
            return False
        # Check the latest source of each competing identity as of the actual
        # placement. Rows imported afterwards cannot establish the old link.
        for other in self.source_claims[signature] - {key}:
            prior = next((r for _, s, r in self.history[other] if s and s <= sequence), None)
            if prior and purchase_identity(prior, source=True) == signature:
                return False
        return True

    def first_association(self, key, order_id):
        history = self.history[key]
        if len(history) == 1 or order_id in self.recorded_placement:
            return True
        current = history[0][2]
        if current.get("match_basis") == QUANTITY_BASIS:
            # The live solver verified today's match. An earlier failure of
            # that solver must not become a retroactive placement snapshot.
            return all(r.get("match_basis") != QUANTITY_BASIS and r.get("order_id") != order_id
                       for _, _, r in history[1:])
        purchase = self.placed_identity.get(order_id)
        return bool(purchase and all(purchase) and purchase_identity(current, source=True) == purchase
                    and all(r.get("order_id") != order_id and purchase_identity(r, source=True) != purchase
                            for _, _, r in history[1:]))

    def for_row(self, key, order_id="", mark=None):
        if key not in self.history:
            return None
        current = self.latest(key)
        anchor = self.anchors.get((key, order_id))
        confirmed = bool(anchor)
        placed_at = self.formal.get(order_id)
        history = self.history[key]
        verified_placement = bool(placed_at)
        placed_at = placed_at or self.observed.get(order_id)
        if not placed_at and order_id:
            evidence = [s for b, s, r in history if s and (
                (r.get("order_id") == order_id and r.get("order_status") in PLACED)
                or self.placed_quantity_sources.get(key, {}).get(b.id) == order_id)]
            if evidence:
                placed_at = min(evidence)
        if not anchor and placed_at and order_id not in self.recorded_placement:
            # Same-second imports are ordered by the audit sequence. A draft event has no standing here.
            preceding = next(((b, s, r) for b, s, r in history if s and s <= placed_at), None)
            if preceding and self.linked_at(key, order_id, preceding[2], placed_at, preceding[0].id):
                b, s, r = preceding
                anchor = snapshot(r, b, s)
                confirmed = verified_placement
            else:
                later = next(((b, s, r) for b, s, r in reversed(history)
                              if s and placed_at < s < (current.get("sequence") or 0)
                              and self.linked_at(key, order_id, r, s, b.id)), None)
                if later:
                    b, s, r = later
                    anchor = snapshot(r, b, s)
        manual = bool(mark and mark.get("marked"))
        if manual:
            frozen = mark.get("effective_snapshot", mark.get("demand_snapshot"))
            sequence = mark.get("effective_sequence", mark.get("decision_sequence")) or 0
            batch_id = mark.get("effective_batch_id", mark.get("batch_id"))
            if frozen and (not anchor or sequence > (anchor.get("sequence") or 0)):
                anchor = dict(frozen, section=mark.get("effective_section", "PENDING"), sequence=next((s for b, s, _ in history if b.id == batch_id), 0))
                confirmed = not mark.get("reconstructed_basis", False)
        reviewed = self.reviews.get((key, order_id))
        if reviewed and (not anchor or (reviewed.get("sequence") or 0) >= (anchor.get("sequence") or 0)):
            anchor = reviewed
            confirmed = True
        delta = changes(anchor, current, manual=manual) if anchor else []
        if not anchor and placed_at and order_id not in self.recorded_placement and current.get("sequence") and current["sequence"] > placed_at and (
                current["section"] == "CANCELLED" and self.rows[key].get("schedule_change") in ("CANCELLED", "CANCELLED_AFTER_ORDER")
                and self.linked_at(key, order_id, self.rows[key], current["sequence"], current["batch_id"])):
            delta = ["退单"]
        # Identical reimports do not create another unresolved exception. Its source version
        # may still be reviewed until a different substantive version replaces it.
        origin = current["batch_id"]
        if delta:
            for b, seq, previous in history[1:]:
                older = snapshot(previous, b, seq)
                if changes(older, current, manual=manual) or older["section"] != current["section"]:
                    break
                if anchor and seq and seq <= (anchor.get("sequence") or 0):
                    break
                origin = b.id
        return dict(batch_id=current["batch_id"], change_batch_id=origin, changes=delta, confirmed=confirmed,
                    previous_quantity=(anchor or {}).get("quantity"))


def submission_snapshots(db, factory, order_ids):
    from app.services.carton_schedule_read import schedule_read
    if not order_ids:
        return {}
    with schedule_read(db, factory) as read:
        decisions = read.decisions
        result = defaultdict(list)
        for key, ids in decisions.matches.items():
            if len(ids) == 1 and ids[0] in order_ids and key in decisions.history:
                result[ids[0]].append(decisions.latest(key))
        return dict(result)


def decision_map(read, marks):
    decisions = read.decisions
    if not decisions.rows:
        return {}
    ids = {values[0] for values in decisions.matches.values() if len(values) == 1}
    placed = set(read.db.scalars(select(CartonOrder.id).where(
        CartonOrder.factory_id == read.factory, CartonOrder.status.in_(PLACED), CartonOrder.id.in_(ids)))) if ids else set()
    result = {}
    for key in decisions.rows:
        candidates = decisions.matches.get(key, [])
        order_id = candidates[0] if len(candidates) == 1 and candidates[0] in placed else ""
        mark = marks.get(key, {})
        if order_id or mark.get("marked"):
            result[key] = dict(decisions.for_row(key, order_id, mark), order_id=order_id)
    return result


def record_review(db, user, factory, batch_id, sheet, number, *, strict=True):
    from fastapi import HTTPException
    from app.services import carton_procurement as core
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory) as read:
        decisions = read.decisions
        batch = read.batch(batch_id)
        rows = [r for r in read.projection(batch).get("rows", []) if r.get("source_sheet") == sheet and
                r.get("source_row") == number] if batch and batch.status != "REJECTED" else []
        if len(rows) == 1:
            row = rows[0]
            key = row.get("schedule_identity")
            if key in decisions.rows:
                state = decision_map(read, core.schedule_order_marks(db, factory)).get(key)
                if state and (state["batch_id"] == batch_id or (not strict and state["change_batch_id"] == batch_id)):
                    core.ensure_customer_operation(db, user, factory, row.get("schedule_customer_code"))
                    if state["changes"]:
                        core._audit(db, user, factory, "SCHEDULE_CHANGE_REVIEWED", "schedule_demand", key,
                                    {"order_id": state["order_id"], "schedule_snapshot": decisions.latest(key)})
                    return
        if strict:
            raise HTTPException(409, "排期版本或关联订单已变化，请刷新后重新核对")


def import_decisions(db, batch, rows, user):
    from app.services import carton_procurement as core
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, batch.factory_id) as read:
        decisions = read.decisions
        results = decision_map(read, core.schedule_order_marks(db, batch.factory_id))
        for row in rows:
            key = row.get("schedule_identity")
            state = results.get(key)
            if not state or state["batch_id"] != batch.id or not state["order_id"] or state["changes"]:
                continue
            # The first uniquely matched source for an already placed order establishes its baseline.
            if (key, state["order_id"]) not in decisions.anchors and decisions.first_association(key, state["order_id"]):
                core._audit(db, user, batch.factory_id, "SCHEDULE_ORDER_ANCHORED", "carton_order", state["order_id"],
                            {"schedule_snapshot": decisions.latest(key)})
        return results


def ledger_labels(db, factory, orders):
    from app.services.carton_schedule_read import schedule_read
    eligible = {order.id: order for order in orders if order.order_kind == "REGULAR" and order.status != "CANCELLED"}
    if not eligible:
        return {}
    scopes = {(normalized(o.customer_code), normalized(o.contract_no), normalized(o.item_no)) for o in eligible.values()}
    with schedule_read(db, factory, order_scopes=scopes) as read:
        decisions = read.decisions
        if not decisions.rows:
            return {}
        labels = {}
        for key, matches in decisions.matches.items():
            if len(matches) != 1 or matches[0] not in eligible:
                continue
            order = eligible[matches[0]]
            decision = decisions.for_row(key, order.id) if order.status in PLACED else None
            if decision and decision["changes"]:
                labels[order.id] = "排期有新变动待核"
            elif differs(order, decisions.rows[key]) and labels.get(order.id) != "排期有新变动待核":
                labels[order.id] = ("与排期有差异（下单已确认）" if decision and decision["confirmed"] else
                                    "与排期有差异（历史待核）" if decision else "与排期有差异")
        return labels
