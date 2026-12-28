"""Schedule evidence at placement and at warehouse review, scoped to a single factory."""
from app.services.carton_sites import CARTON_SITES
from collections import defaultdict
from datetime import date
from functools import cached_property
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch, CartonOrder
from app.services.carton_schedule_tracking import demand_snapshot, effective_po, identity, linked_po_matches, normalized
from app.services.carton_schedule_quantity_matching import BASIS as QUANTITY_BASIS
from app.services.carton_schedule_inspection import InspectionContext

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


def invalid_date_text(value):
    return bool(isinstance(value, str) and value.strip() and not valid_dates(value))


def changes(before, after, *, manual=False):
    if not before:
        return []
    result = []
    if after.get("section") == "CANCELLED" and before.get("section") != "CANCELLED":
        return ["退单"]
    if after.get("section") == "CANCELLED":
        return []
    if after.get("section") == "SHIPPED":
        return [label for key, label in (("quantity", "数量"), ("carton_rule", "装箱"))
                if after.get(key) and before.get(key) and before[key] != after[key]]
    for key, label in (("quantity", "数量"), ("carton_rule", "装箱")):
        if before.get(key) != after.get(key):
            result.append(label)
    if ("packaging_version" in before and "packaging_version" in after
            and normalized(before["packaging_version"]) != normalized(after["packaging_version"])):
        result.append("包装版本")
    date_fields = [("customer_due_date", "客户交期")]
    if not manual:
        date_fields.append(("inspection_window", "验货日期"))
    for key, label in date_fields:
        if before.get(key) == after.get(key):
            continue
        new_dates = valid_dates(after.get(key))
        if new_dates and valid_dates(before.get(key)) != new_dates:
            result.append(label)
    return result


def field_change(label, before, after):
    field = {"包装版本": "packaging_version", "数量": "quantity", "验货日期": "inspection_window", "装箱": "carton_rule",
             "客户交期": "customer_due_date", "退单": "section", "排期分区": "section", "取消单余数": "cancel_balance"}[label]
    old, new = before.get(field), after.get(field)
    if field == "section":
        sections = {"PENDING": "待下单", "SHIPPED": "已送货", "CANCELLED": "退单"}
        old, new = sections.get(old, old), sections.get(new, new)
    return dict(field=label, before=old or None, after=new or None)


def snapshot(row, batch, sequence):
    demand = demand_snapshot(row)
    if row.get("huakang_b") and row.get("schedule_section") == "CANCELLED":
        demand["cancel_balance"] = demand_snapshot({"quantity": row.get("cancel_balance")})["quantity"]
    return dict(demand, section=row.get("schedule_section") or "PENDING",
                identity=row.get("schedule_identity") or identity(row), batch_id=batch.id,
                batch_time=batch.created_at, sequence=sequence, source_sheet=row.get("source_sheet"),
                source_row=row.get("source_row"))


def pending_return(history):
    """Find the start of the current pending run and its terminal predecessor."""
    pending_batches = set()
    for (batch, _, _), older in zip(history, history[1:]):
        pending_batches.add(batch.id)
        section = older[2].get("schedule_section") or "PENDING"
        if section == "PENDING":
            continue
        if section in {"SHIPPED", "CANCELLED"}:
            old_batch, old_sequence, old_row = older
            return snapshot(old_row, old_batch, old_sequence), pending_batches
        break
    return None


def differing_values(order, row):
    """Use the same comparison for the ledger filter and an opened order."""
    qty = order.product_order_quantity
    try:
        scheduled = Decimal(str(row.get("quantity")))
    except (ValueError, InvalidOperation):
        scheduled = None
    quantity = scheduled if qty is not None and scheduled is not None and scheduled.is_finite() and scheduled != qty else None
    due = row_dates(row, "customer_due_date")
    return quantity, due if order.customer_due_date and order.customer_due_date not in due else []


def differs(order, row):
    quantity, dates = differing_values(order, row)
    return quantity is not None or bool(dates)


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
        self.purchase_sources = defaultdict(list)
        self.draft_edits = {}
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
                                             "OPENING_PURCHASE_IMPORTED", "OPENING_PURCHASE_CARRIED",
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
            if kind in {"ORDER_CREATED", "ORDER_UPDATED", "HISTORY_ORDER_IMPORTED", "OPENING_PURCHASE_IMPORTED"}:
                if kind in {"ORDER_CREATED", "ORDER_UPDATED"}:
                    self.draft_edits[entity] = seq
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
                    self.purchase_sources[detail["order_id"]].append((entity, detail))
                continue
            source = detail.get("schedule_snapshot")
            source = source if isinstance(source, dict) else {}
            if kind in {"SCHEDULE_CHANGE_REVIEWED", "SCHEDULE_ORDER_ANCHORED"} and source.get("batch_id") not in self.valid_batches:
                continue
            if kind == "SCHEDULE_CHANGE_REVIEWED":
                self.reviews[entity, detail.get("order_id", "")] = {**source, "audit_sequence": seq}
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
        from app.services.carton_schedule_summary import for_read
        barrier = max(self.duplicate_versions.get(key, 0), for_read(self.read).review_barriers.get(key, 0))
        before = next((entry for entry in history if entry[1] and barrier < entry[1] <= marked_at), None)
        return before or next((entry for entry in reversed(history) if entry[1] and entry[1] > max(barrier, marked_at)), None)

    def draft_basis(self, key, identifier):
        """Return the schedule in force when this purchase was last saved."""
        edited = self.draft_edits.get(identifier) or self.links_at.get((key, identifier))
        if not edited:
            return None, None
        original = next((row for _, seq, row in self.history.get(key, ()) if seq and seq <= edited), None)
        return edited, original

    def latest(self, key):
        batch, seq, row = self.history[key][0]
        return snapshot(row, batch, seq)

    @cached_property
    def ambiguous_sources(self):
        keys = set(self.read.po_matches["ambiguous"])
        for proofs in self.read.quantity_matches.values():
            keys.update(proof["schedule_identity"] for proof in proofs if proof.get("ambiguous"))
        return keys

    def bulk_source_allowed(self, key, *, incremental=False):
        from app.services.carton_schedule_coverage import source_allowed
        from app.services.carton_order_split import schedule_matches
        row = self.rows[key]
        if key in self.ambiguous_sources or row.get("schedule_identity_duplicate") or row.get("legacy_match_stale"):
            return False
        if row.get("schedule_change") == "REVIEW_REQUIRED" and not incremental:
            return False
        if (row.get("match_status") == "AMBIGUOUS" and row.get("match_basis") != QUANTITY_BASIS
                and not self.matches.get(key)):
            return False
        if schedule_matches(self.read.db, self.read.factory, row, self.read.plans):
            # A split represents a separate purchasing workflow. It cannot stand
            # in for a single original order in the warehouse bulk decision.
            return False
        coverage = None if incremental else self.read.reviews.get(identity(row))
        return not coverage or source_allowed(coverage, row, self.history[key][0][0].id)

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

    def placement_basis(self, key, order_id):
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
        return anchor, confirmed, placed_at

    @cached_property
    def placed_orders(self):
        ids = {values[0] for values in self.matches.values() if len(values) == 1}
        if not ids:
            return {}
        return {order.id: order for order in self.read.db.scalars(select(CartonOrder).where(
            CartonOrder.factory_id == self.read.factory, CartonOrder.status.in_(PLACED),
            CartonOrder.deleted_at.is_(None), CartonOrder.id.in_(ids)))}

    @cached_property
    def archived_placements(self):
        index = defaultdict(list)
        if not any(row.get("schedule_section") == "CANCELLED" for row in self.rows.values()):
            return index
        for order in self.read.db.scalars(select(CartonOrder).where(
                CartonOrder.factory_id == self.read.factory, CartonOrder.status == "CANCELLED",
                CartonOrder.order_kind == "REGULAR", CartonOrder.deleted_at.is_(None))):
            if order.id in self.formal or order.id in self.observed:
                key = tuple(normalized(getattr(order, field)) for field in ("customer_code", "contract_no", "item_no"))
                index[key].append(order)
        return index

    def archived_placement(self, key, row):
        candidates = self.archived_placements[purchase_identity(row, source=True)[:3]]
        matches = [order for order in candidates if (key, order.id) in self.anchors or
                   (effective_po(row) and linked_po_matches(row, order.customer_po))]
        return matches[0].id if len(matches) == 1 else ""

    @cached_property
    def cancelled_split_placements(self):
        from app.services.carton_order_split import target_po_matches
        from app.services.carton_schedule_business_evidence import order_key, positive

        cancelled = {key: row for key, row in self.rows.items() if row.get("schedule_section") == "CANCELLED"}
        if not cancelled:
            return {}
        plans = defaultdict(list)
        for plan in self.read.plans:
            if plan["status"] == "ACTIVE":
                for target in plan["targets"]:
                    if target.get("lines") and positive(target.get("product_quantity")):
                        edge = (plan["customer_code"], normalized(target["contract_no"]), normalized(plan["item_no"]))
                        plans[edge].append((plan, target))
        matches = {}
        for key, row in cancelled.items():
            candidates = [plan["order_id"] for plan, target in plans.get(order_key(row), ())
                          if target_po_matches(row, target)]
            if len(candidates) == 1:
                matches[key] = candidates[0]
        if not matches:
            return {}
        ids = set(self.read.db.scalars(select(CartonOrder.id).where(
            CartonOrder.factory_id == self.read.factory, CartonOrder.id.in_(set(matches.values())),
            CartonOrder.status.in_(PLACED), CartonOrder.deleted_at.is_(None))))
        return {key: order_id for key, order_id in matches.items() if order_id in ids}

    @cached_property
    def inspection_context(self):
        return InspectionContext(self.read.db, self.read.factory, self.placed_orders)

    def transitions(self, key, order_id, anchor, *, latest_first=False):
        """Compare consecutive valid source versions following a proven order association."""
        if not anchor or not anchor.get("sequence"):
            return
        newer = []
        for batch, sequence, row in self.history[key]:
            if not sequence or sequence <= anchor["sequence"]:
                break
            newer.append((batch, sequence, row))
        prior = anchor
        pairs = []
        for batch, sequence, row in reversed(newer):
            current = snapshot(row, batch, sequence)
            if row.get("legacy_match_stale") or row.get("schedule_identity_duplicate") or (
                    row.get("order_id") and row["order_id"] != order_id):
                prior = None
                continue
            if prior:
                pairs.append((prior, current))
            prior = current
        yield from reversed(pairs) if latest_first else pairs

    def lost_customer_due_basis(self, key, order_id, current, anchor, reviewed):
        anchor_sequence = (anchor or {}).get("sequence") or 0
        if (current["section"] == "CANCELLED" or not invalid_date_text(current.get("customer_due_date"))
                or (anchor_sequence and anchor_sequence >= (current.get("sequence") or 0))):
            return None
        reviewed_at = (reviewed or {}).get("sequence") or 0
        for batch, sequence, row in self.history[key][1:]:
            if (sequence or 0) <= reviewed_at or (sequence or 0) < anchor_sequence:
                break
            if row.get("legacy_match_stale") or row.get("schedule_identity_duplicate") or (
                    order_id and row.get("order_id") and row["order_id"] != order_id):
                break
            if row_dates(row, "customer_due_date"):
                return snapshot(row, batch, sequence)
        return anchor if valid_dates((anchor or {}).get("customer_due_date")) else None

    def for_row(self, key, order_id="", mark=None):
        if key not in self.history:
            return None
        current = self.latest(key)
        history = self.history[key]
        anchor, confirmed, placed_at = self.placement_basis(key, order_id)
        manual = bool(mark and mark.get("marked"))
        if manual:
            frozen = mark.get("effective_snapshot", mark.get("demand_snapshot"))
            sequence = mark.get("effective_sequence", mark.get("decision_sequence")) or 0
            batch_id = mark.get("effective_batch_id", mark.get("batch_id"))
            if frozen and (not anchor or sequence > (anchor.get("sequence") or 0)):
                anchor = dict(frozen, section=mark.get("effective_section", "PENDING"), sequence=next((s for b, s, _ in history if b.id == batch_id), 0))
                confirmed = not mark.get("reconstructed_basis", False)
        reviewed = self.reviews.get((key, order_id))
        manual_only = manual and not order_id
        if manual_only and reviewed:
            mark_sequence = mark.get("decision_sequence") or 0
            if ("manual_mark_sequence" in reviewed and reviewed["manual_mark_sequence"] != mark_sequence
                    or reviewed["audit_sequence"] <= mark_sequence):
                reviewed = None
        return_before = None
        return_acknowledged = False
        if reviewed and (not anchor or (reviewed.get("sequence") or 0) >= (anchor.get("sequence") or 0)):
            anchor = reviewed
            confirmed = True
        # A manual-only mark has no supplier plan. If an actual
        # purchase is also linked, its open lines and plan are independently known.
        huakang_b_order = self.read.factory == "huakang-b" and bool(order_id) and self.rows[key].get("huakang_b")
        inspection_order = self.read.factory in CARTON_SITES and bool(order_id)
        manual_comparison = manual and not inspection_order
        delta = changes(anchor, current, manual=manual_comparison) if anchor else []
        cancellation = current["section"] == "CANCELLED" and bool(order_id or manual)
        if cancellation:
            previous_episode = next((sequence or 0 for _, sequence, row in history
                                     if row.get("schedule_section") != "CANCELLED"), 0)
            cancellation_fields = ("quantity", "carton_rule")
            if "cancel_balance" in current:
                cancellation_fields += ("cancel_balance",)
            acknowledged = reviewed and reviewed["section"] == "CANCELLED" and (
                (reviewed.get("sequence") or 0) > previous_episode
                and all(reviewed.get(field) == current.get(field) for field in cancellation_fields))
            delta = [] if acknowledged else ["退单"]
            if delta and "cancel_balance" in current:
                delta.append("取消单余数")
        if manual_only and current["section"] == "PENDING":
            transition = pending_return(history)
            if transition:
                before_return, pending_batches = transition
                marked_batch = mark.get("effective_batch_id") or mark.get("batch_id")
                return_acknowledged = ((reviewed or {}).get("batch_id") in pending_batches
                                       or marked_batch in pending_batches)
                if not return_acknowledged:
                    delta.insert(0, "排期分区")
                    return_before = before_return
        if not cancellation and not anchor and placed_at and order_id not in self.recorded_placement and current.get("sequence") and current["sequence"] > placed_at and (
                current["section"] == "CANCELLED" and self.rows[key].get("schedule_change") in ("CANCELLED", "CANCELLED_AFTER_ORDER")
                and self.linked_at(key, order_id, self.rows[key], current["sequence"], current["batch_id"])):
            delta = ["退单"]
        if current["section"] == "SHIPPED" and (manual or order_id) and not delta:
            review_sequence = (reviewed or {}).get("sequence") or 0
            for (batch, sequence, row), (old_batch, old_sequence, old_row) in zip(history, history[1:]):
                if (sequence or 0) <= review_sequence or row.get("schedule_section") != "SHIPPED":
                    break
                prior_shipment = snapshot(old_row, old_batch, old_sequence)
                ship_edit = changes(prior_shipment, snapshot(row, batch, sequence), manual=manual_comparison)
                if ship_edit:
                    delta = ship_edit
                    anchor = prior_shipment
                    break
        inspection = None
        silent_inspection = False
        if inspection_order and anchor and current["section"] not in {"SHIPPED", "CANCELLED"}:
            # Compare the latest actual edit, even if it follows an unreviewed extension.
            # An identical reimport never moves the date of this transition.
            latest_edit = next(((before, after) for before, after in self.transitions(key, order_id, anchor, latest_first=True)
                                if "验货日期" in changes(before, after)), None)
            if latest_edit and valid_dates(current["inspection_window"]):
                before, after = latest_edit
                order = self.placed_orders.get(order_id)
                if order:
                    inspection = self.inspection_context.review(order, before, current, self.rows[key])
                    silent_inspection = inspection is None
                    delta = [change for change in delta if change != "验货日期"]
                    if inspection:
                        delta.append("验货日期")
        lost_due = self.lost_customer_due_basis(key, order_id, current, anchor, reviewed) if manual or order_id else None
        if lost_due and "客户交期" not in delta:
            delta.append("客户交期")
        # Anchor the alert to the last edit of an actionable field. A quiet
        # inspection extension must not move an outstanding quantity change.
        origin = current["batch_id"]
        if delta:
            for b, seq, previous in history[1:]:
                older = snapshot(previous, b, seq)
                older_changes = changes(older, current, manual=manual_comparison)
                if lost_due and valid_dates(older.get("customer_due_date")):
                    older_changes.append("客户交期")
                if ((set(older_changes).intersection(delta) if silent_inspection else older_changes)
                        or older["section"] != current["section"]):
                    break
                if anchor and seq and seq <= (anchor.get("sequence") or 0):
                    break
                origin = b.id
            if inspection and delta == ["验货日期"]:
                origin = after["batch_id"]
        result = dict(batch_id=current["batch_id"], change_batch_id=origin, changes=delta, confirmed=confirmed,
                      previous_quantity=(anchor or {}).get("quantity"))
        if silent_inspection and not delta:
            result["inspection_history_only"] = True
        if lost_due:
            result["date_lost"] = True
            result["lost_date_fields"] = [field_change("客户交期", lost_due, current)]
        if inspection:
            result["inspection_review"] = inspection
        if manual_only and not delta and (reviewed or return_acknowledged):
            result["manual_reviewed"] = True
        if cancellation:
            result["cancellation_placement"] = True
        if delta and (cancellation or (self.read.factory in CARTON_SITES or manual_only or lost_due)
                      and self.bulk_source_allowed(key)):
            field_bases = {"验货日期": before} if inspection else {}
            if lost_due:
                field_bases["客户交期"] = lost_due
            if return_before:
                field_bases["排期分区"] = return_before
            result["review_fields"] = [
                field_change(label, field_bases.get(label, anchor or {}), current) for label in delta
            ]
            order = self.placed_orders.get(order_id)
            evidence = [self.read.factory, key, current, (anchor or {}).get("sequence"),
                        (mark or {}).get("decision_sequence"), order_id, order.revision if order else None,
                        order.status if order else None, result["review_fields"], (inspection or {}).get("fingerprint")]
            encoded = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            if cancellation:
                result["cancellation_review_fingerprint"] = fingerprint
            if manual_only:
                if return_before:
                    result["manual_return_source"] = {field: return_before[field] for field in (
                        "batch_id", "source_sheet", "source_row", "sequence")}
                    fingerprint = hashlib.sha256(json.dumps(
                        [fingerprint, result["manual_return_source"]], sort_keys=True,
                        ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
                result["manual_review_fingerprint"] = fingerprint
            if huakang_b_order and not cancellation:
                result["huakang_b_review_fingerprint"] = fingerprint
            if self.read.factory in CARTON_SITES and (not manual_only or current["section"] == "CANCELLED"):
                result["review_fingerprint"] = fingerprint
        return result


def order_history(db, order):
    """Show attributable import differences, regardless of warehouse acknowledgement."""
    from app.services.carton_schedule_read import schedule_read
    if order.order_kind != "REGULAR":
        return []
    scope = (normalized(order.customer_code), normalized(order.contract_no), normalized(order.item_no))
    entries = []
    # The creation audit remains attributable after its batch is withdrawn, and
    # a draft already has an origin before it has a formal placement snapshot.
    citations = []
    for sequence, raw in db.execute(select(CartonAuditEvent.sequence, CartonAuditEvent.detail_json).where(
            CartonAuditEvent.factory_id == order.factory_id, CartonAuditEvent.event_type == "SCHEDULE_ORDER_LINKED",
            CartonAuditEvent.detail_json.contains(order.id))):
        try:
            detail = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if (isinstance(detail, dict) and detail.get("order_id") == order.id and detail.get("batch_id")
                and detail.get("source_sheet") and detail.get("source_row")):
            citations.append((sequence, detail))
    batch_ids = {detail["batch_id"] for _, detail in citations}
    if batch_ids:
        batches = dict(db.execute(select(CartonImportBatch.id, CartonImportBatch.created_at).where(
            CartonImportBatch.factory_id == order.factory_id, CartonImportBatch.id.in_(batch_ids))).all())
        for sequence, detail in citations:
            if detail["batch_id"] in batches:
                entries.append((sequence, dict(batch_id=detail["batch_id"], imported_at=batches[detail["batch_id"]],
                    source_sheet=detail["source_sheet"], source_row=detail["source_row"], changes=[])))
    with schedule_read(db, order.factory_id, order_scopes={scope}) as read:
        decisions = read.decisions
        for key, matches in decisions.matches.items():
            if matches != [order.id] or key not in decisions.history:
                continue
            anchor, _, _ = decisions.placement_basis(key, order.id)
            if anchor and anchor.get("batch_id") and anchor.get("source_sheet") and anchor.get("source_row"):
                entries.append((anchor["sequence"], dict(batch_id=anchor["batch_id"], imported_at=anchor["batch_time"],
                    source_sheet=anchor["source_sheet"], source_row=anchor["source_row"], changes=[])))
            for before, after in decisions.transitions(key, order.id, anchor):
                details = []
                labels = changes(before, after)
                # Record explicit blanks and TBD in the history even though an unknown
                # date cannot establish a valid new warehouse deadline.
                for label, name in (("验货日期", "inspection_window"), ("客户交期", "customer_due_date")):
                    if (label not in labels and (not valid_dates(after.get(name)) or not valid_dates(before.get(name)))
                            and before.get(name) != after.get(name)):
                        labels.append(label)
                for label in labels:
                    details.append(field_change(label, before, after))
                if details:
                    entries.append((after["sequence"], dict(batch_id=after["batch_id"], imported_at=after["batch_time"],
                                    source_sheet=after["source_sheet"], source_row=after["source_row"], changes=details)))
    entries.sort(key=lambda entry: entry[0] or 0, reverse=True)
    with_coordinates = {}
    for _, item in entries:
        coordinate = (item["batch_id"], item["source_sheet"], item["source_row"])
        if coordinate not in with_coordinates or item["changes"]:
            with_coordinates[coordinate] = item
    return list(with_coordinates.values())


def submission_snapshots(db, factory, order_ids):
    from fastapi import HTTPException
    from app.services.carton_schedule_read import schedule_read
    if not order_ids:
        return {}
    with schedule_read(db, factory) as read:
        decisions = read.decisions
        from app.services.carton_schedule_summary import for_read
        from app.services.carton_schedule_display_evidence import source_kind
        effective = for_read(read)
        # A draft predating a correction must be checked again at the actual
        # single or combined supplier submission, under the factory lock.
        for key in set(read.links) | set(decisions.matches):
            linked = order_ids.intersection(read.links.get(key, ())) | order_ids.intersection(decisions.matches.get(key, ()))
            if not linked:
                continue
            if key in effective.pending:
                raise HTTPException(409, "该排期纠错待审核，暂不能发送供应商")
            if key in effective.jp_holds:
                raise HTTPException(409, "原排期已暂停下单，请先核对最新 JP 排期及包装版本")
            if factory in CARTON_SITES and effective.blocked(key):
                raise HTTPException(409, "原排期有冲突，请先核对合同、SO 或 PO，暂不能发送采购草稿")
            current = effective.good.get(key)
            if key in effective.archived_b_keys and not current:
                raise HTTPException(409, "原排期已验货或已取消，请先核实原采购，不可直接发送")
            if not current:
                continue
            data = read.projection(current.batch)
            business = (source_kind(data) in {"GENERATED", "UPLOADED"} or bool(current.row.get("ledger_link"))
                        or key in effective.sales_keys or current.batch.id in read.references.promoted)
            if current.row.get("schedule_section") == "CANCELLED" and (business or current.row.get("huakang_b")):
                raise HTTPException(409, "原排期已验货或已取消，请先核实原采购，不可直接发送")
            if data.get("warehouse_correction") and current.row.get("schedule_section") == "CANCELLED":
                raise HTTPException(409, "仓库已撤掉误录需求，请先核实原采购")
            if factory in CARTON_SITES and (current.row.get("schedule_section") in {"SHIPPED", "CANCELLED"}
                                            or effective.missing_hold(current.row, current.batch.id)):
                raise HTTPException(409, "原排期已取消、走货或暂停，请先核对原采购草稿")
            if current.row.get("schedule_section") != "PENDING":
                continue
            # Compare with the demand in force when the warehouse last saved
            # this draft, including cleared dates and packaging-only changes.
            # Identical retries and drafts already revised against it may pass.
            for identifier in linked:
                _, original = decisions.draft_basis(key, identifier)
                if original and factory in CARTON_SITES and (
                        read.po_matches.get("formal_fills", {}).get(key) != identifier and
                        normalized(original.get("customer_po")) != normalized(current.row.get("customer_po"))):
                    raise HTTPException(409, "客户 PO 已变化，请先核对原采购草稿并重新保存")
                if (original and (factory in CARTON_SITES or business or data.get("warehouse_correction"))
                        and demand_snapshot(original) != demand_snapshot(current.row)):
                    raise HTTPException(409, "排期已更正，原采购草稿可能已过期，请先核对数量、装箱和交期并重新保存")
        from app.services.carton_pack_completion import check_before_issue
        check_before_issue(read, order_ids)
        result = defaultdict(list)
        for key, ids in decisions.matches.items():
            if len(ids) == 1 and ids[0] in order_ids and key in decisions.history:
                result[ids[0]].append(decisions.latest(key))
        return dict(result)


def decision_map(read, marks):
    decisions = read.decisions
    if not decisions.rows:
        return {}
    placed = decisions.placed_orders
    result = {}
    for key in decisions.rows:
        candidates = decisions.matches.get(key, [])
        order_id = candidates[0] if len(candidates) == 1 and candidates[0] in placed else ""
        row = decisions.rows[key]
        if row.get("schedule_section") == "CANCELLED" and not order_id and len(candidates) <= 1:
            order_id = decisions.archived_placement(key, row) or decisions.cancelled_split_placements.get(key, "")
        mark = marks.get(key, {})
        if order_id or mark.get("marked"):
            result[key] = dict(decisions.for_row(key, order_id, mark), order_id=order_id)
    return result


def _write_review(db, user, decisions, key, state, inspection_action, *, expected_fingerprint=None,
                  manual_mark_sequence=None, reason=""):
    from app.services import carton_procurement as core
    from app.services.carton_schedule_inspection import apply_inspection_action
    factory = decisions.read.factory
    if inspection_action:
        apply_inspection_action(db, user, factory, inspection_action, state)
    if state["changes"]:
        reviewed_snapshot = decisions.latest(key)
        if expected_fingerprint:
            reviewed_snapshot["review_fingerprint"] = expected_fingerprint
            reviewed_snapshot["manual_mark_sequence"] = manual_mark_sequence
            reviewed_snapshot["review_fields"] = state.get("review_fields", [])
            if state.get("manual_return_source"):
                reviewed_snapshot["manual_return_source"] = state["manual_return_source"]
        detail = {"order_id": state["order_id"], "schedule_snapshot": reviewed_snapshot}
        if reason.strip():
            detail["reason"] = reason.strip()
        core._audit(db, user, factory, "SCHEDULE_CHANGE_REVIEWED", "schedule_demand", key, detail)


def record_review(db, user, factory, batch_id, sheet, number, *, strict=True, inspection_action=None,
                  from_date_exception=False, expected_fingerprint=None, reason=""):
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
                marks = core.schedule_order_marks(db, factory)
                state = decision_map(read, marks).get(key)
                from app.services.carton_schedule_summary import for_read
                if row.get("schedule_identity") in for_read(read).pending:
                    raise HTTPException(409, "该行纠错待审核，请先处理纠错申请")
                if state and (state["batch_id"] == batch_id or (not strict and state["change_batch_id"] == batch_id)):
                    customer = row.get("schedule_customer_code")
                    if state.get("date_lost"):
                        from app.services.carton_schedule_summary import for_read

                        for_read(read).guard(row, batch_id)
                        order = decisions.placed_orders.get(state["order_id"])
                        if not customer or (state["order_id"] and (
                                not order or normalized(order.customer_code) != normalized(customer))):
                            raise HTTPException(409, "排期客户与原采购客户不一致，请先核对")
                    if factory in CARTON_SITES and not customer:
                        order = decisions.placed_orders.get(state["order_id"])
                        customer = order.customer_code if order else core.schedule_source_customer(db, factory, row)
                        if not customer:
                            if strict:
                                raise HTTPException(409, "排期来源缺少可核实的客户，请先核实原表")
                            return
                    core.ensure_customer_operation(db, user, factory, customer)
                    mark_sequence = marks.get(key, {}).get("decision_sequence")
                    if state.get("cancellation_placement"):
                        from app.services.carton_schedule_summary import for_read

                        for_read(read).guard(row, batch_id)
                        if inspection_action is not None:
                            raise HTTPException(409, "退单核对只记录确认，不修改原采购或验货计划")
                        if row.get("huakang_b") and not expected_fingerprint:
                            raise HTTPException(409, "请从当前排期重新打开退单核对")
                        if expected_fingerprint and state.get("cancellation_review_fingerprint") != expected_fingerprint:
                            receipt = decisions.reviews.get((key, state["order_id"]), {})
                            if (not state["changes"] and receipt.get("batch_id") == batch_id
                                    and receipt.get("manual_mark_sequence") == mark_sequence
                                    and receipt.get("review_fingerprint") == expected_fingerprint):
                                return
                            raise HTTPException(409, "退单版本或下单依据已变化，请刷新后重新核对")
                    elif state.get("date_lost") and state["order_id"] and not state.get("inspection_review"):
                        if inspection_action is not None:
                            raise HTTPException(409, "失效交期核对只记录确认，不修改原采购或验货计划")
                        if row.get("huakang_b") and (not expected_fingerprint
                                or expected_fingerprint != state.get("huakang_b_review_fingerprint")):
                            raise HTTPException(409, "交期或原采购依据已变化，请刷新后重新核对")
                    elif row.get("huakang_b") and state["order_id"]:
                        from app.services.carton_schedule_summary import for_read

                        for_read(read).guard(row, batch_id)
                        if inspection_action is not None or not expected_fingerprint:
                            raise HTTPException(409, "请从当前排期重新确认变动，核对不会修改原采购")
                        if state.get("huakang_b_review_fingerprint") != expected_fingerprint:
                            receipt = decisions.reviews.get((key, state["order_id"]), {})
                            if not state["changes"] and receipt.get("batch_id") == batch_id and receipt.get("review_fingerprint") == expected_fingerprint:
                                return
                            raise HTTPException(409, "排期或原采购依据已变化，请刷新后重新核对")
                    elif expected_fingerprint:
                        if state["order_id"] or inspection_action is not None:
                            raise HTTPException(409, "人工下单核对不支持修改原订单或验货计划")
                        from app.services.carton_schedule_summary import for_read

                        for_read(read).guard(row, batch_id)
                        if state.get("manual_review_fingerprint") != expected_fingerprint:
                            receipt = decisions.reviews.get((key, ""), {})
                            if (not state["changes"] and receipt.get("batch_id") == batch_id
                                    and receipt.get("manual_mark_sequence") == mark_sequence
                                    and receipt.get("review_fingerprint") == expected_fingerprint):
                                return
                            raise HTTPException(409, "排期或核对依据已变化，请刷新后重新核对")
                    elif state["changes"] and not state["order_id"]:
                        if strict:
                            if state.get("manual_review_fingerprint"):
                                raise HTTPException(409, "请刷新排期，重新确认当前变动和人工下单依据")
                            raise HTTPException(409, "请通过“待复核·重新确认”核实并更新人工下单依据")
                        return
                    if state.get("inspection_review") and not inspection_action:
                        if strict or from_date_exception:
                            raise HTTPException(409, "请到排期点“确认已核对”，核对计划交期和急单选择")
                        # An independently managed exception can close, but does not
                        # acknowledge the inspection date on the warehouse's behalf.
                        return
                    _write_review(db, user, decisions, key, state, inspection_action,
                                  expected_fingerprint=expected_fingerprint, manual_mark_sequence=mark_sequence,
                                  reason=reason)
                    return
        if strict:
            raise HTTPException(409, "排期版本或关联订单已变化，请刷新后重新核对")


def record_bulk_reviews(db, user, factory, items):
    from fastapi import HTTPException
    from app.services import carton_procurement as core
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_inspection import validate_inspection_action
    from app.services.carton_schedule_summary import for_read

    if factory not in CARTON_SITES:
        raise HTTPException(422, "当前厂区暂不支持批量核对排期变更")
    requested = {(item.batch_id, item.source_sheet, item.source_row) for item in items}
    if not 1 <= len(items) <= 100 or len(requested) != len(items):
        raise HTTPException(422, "请选择 1 至 100 条不同的排期来源")
    core._lock_receipt_factory(db, factory)
    with schedule_read(db, factory) as read:
        marks = core.schedule_order_marks(db, factory)
        states = decision_map(read, marks)
        sources = defaultdict(list)
        selected_batches = {item.batch_id for item in items}
        for batch_id, rows in read.matching_rows:
            if batch_id not in selected_batches:
                continue
            for row in rows:
                if isinstance(row, dict):
                    source = (batch_id, row.get("source_sheet"), row.get("source_row"))
                    if source in requested:
                        sources[source].append(row)
        pending = []
        seen_keys = set()
        orders = defaultdict(list)
        for item in items:
            source = (item.batch_id, item.source_sheet, item.source_row)
            if len(sources[source]) != 1:
                raise HTTPException(409, "排期来源不存在、已撤销或不唯一，请刷新")
            row = sources[source][0]
            key = row.get("schedule_identity")
            if key in for_read(read).pending:
                raise HTTPException(409, "当前排期正在纠错，请审核后再核对")
            state = states.get(key)
            if (not state or key in seen_keys or state["batch_id"] != item.batch_id
                    or state.get("review_fingerprint") != item.expected_fingerprint):
                raise HTTPException(409, "排期、关联订单或核对依据已变化，请刷新后重新选择")
            date_lost = state.get("date_lost")
            if date_lost or state.get("manual_review_fingerprint"):
                for_read(read).guard(row, item.batch_id)
            order = read.decisions.placed_orders.get(state["order_id"])
            if date_lost:
                customer = row.get("schedule_customer_code")
                if state["order_id"] and not order:
                    raise HTTPException(409, "原采购已变化，请刷新后重新核对")
            else:
                customer = core.schedule_source_customer(db, factory, row) or (order.customer_code if order else None)
            if not customer:
                raise HTTPException(409, "排期来源缺少可核实的客户，请先核实原表")
            if order and normalized(order.customer_code) != normalized(customer):
                raise HTTPException(409, "排期客户与原订单客户不一致，请先核对")
            core.ensure_customer_operation(db, user, factory, customer)
            seen_keys.add(key)
            action = item.inspection_action
            if state.get("inspection_review") and not action:
                raise HTTPException(409, "请逐单核对计划交期和急单选择")
            edits_order = False
            if action:
                review = validate_inspection_action(action, state)
                edits_order = bool(action.planned_arrival and action.planned_arrival != review["planned_arrival"]
                                   or action.mark_rush and not review["rush"])
            if order:
                orders[order.id].append(edits_order)
            pending.append((key, state, action))
        if any(len(edits) > 1 and any(edits) for edits in orders.values()):
            raise HTTPException(409, "多条排期涉及同一采购单的修改，请逐单核对")
        try:
            for key, state, action in pending:
                manual_fingerprint = state.get("manual_review_fingerprint")
                _write_review(db, user, read.decisions, key, state, action,
                              expected_fingerprint=manual_fingerprint,
                              manual_mark_sequence=marks.get(key, {}).get("decision_sequence"))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"reviewed_count": len(pending)}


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
            if (not state.get("inspection_history_only") and (key, state["order_id"]) not in decisions.anchors
                    and decisions.first_association(key, state["order_id"])):
                core._audit(db, user, batch.factory_id, "SCHEDULE_ORDER_ANCHORED", "carton_order", state["order_id"],
                            {"schedule_snapshot": decisions.latest(key)})
        return results


def ledger_labels(db, factory, orders, *, include_details=False):
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import draft_review, for_read
    eligible = {order.id: order for order in orders if order.order_kind == "REGULAR" and order.status != "CANCELLED"}
    if not eligible:
        return {}
    scopes = {(normalized(o.customer_code), normalized(o.contract_no), normalized(o.item_no)) for o in eligible.values()}
    with schedule_read(db, factory, order_scopes=scopes) as read:
        decisions = read.decisions
        if not decisions.rows:
            return {}
        labels = {}
        groups = defaultdict(list)
        if include_details:
            from app.services.carton_schedule_comparison import comparison, creation_evidence
            origins = creation_evidence(db, factory, eligible)
        for key, matches in decisions.matches.items():
            if len(matches) != 1 or matches[0] not in eligible:
                continue
            order = eligible[matches[0]]
            decision = decisions.for_row(key, order.id) if order.status in PLACED else None
            if order.status in {"DRAFT", "CONFIRMED"}:
                effective = for_read(read)
                source = effective.good.get(key)
                if (source and source.row.get("schedule_section") == "PENDING" and not effective.blocked(key)
                        and not effective.missing_hold(source.row, source.batch.id) and key not in decisions.ambiguous_sources):
                    _, fields = draft_review(source, *decisions.draft_basis(key, order.id))
                    if fields:
                        decision = {"changes": fields}
            if decision and decision["changes"]:
                labels[order.id] = "排期有新变动待核"
            elif differs(order, decisions.rows[key]):
                labels.setdefault(order.id, "与排期有差异（下单已确认）" if decision and decision["confirmed"] else
                                  "与排期有差异（历史待核）" if decision else "与排期有差异")
            else:
                continue
            if include_details:
                groups[order.id].append(comparison(order, decisions, key, origins.get(order.id), decision))
        if include_details:
            return {identifier: dict(label=label, groups=groups[identifier]) for identifier, label in labels.items()}
        return labels
