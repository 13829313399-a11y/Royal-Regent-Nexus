"""Bounded asset/audit inputs scoped to one read-only listing. Writes always read fresh."""
import json
from collections import defaultdict
from contextlib import contextmanager

from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent
from app.services.carton_supplier_read_inputs import batches


@contextmanager
def listing_inputs(db, assets, view_factory):
    from app.services import carton_mark_asset_workflow as workflow, carton_mark_sharing as sharing
    from app.services import carton_asset_supplier_collaboration as collaboration, carton_asset_targets as targets
    from app.services import carton_asset_visibility as visibility

    originals = {asset.id: asset for asset in assets}
    groups = defaultdict(set)
    for asset in assets:
        groups[asset.factory_id].add(asset.id)
        groups[view_factory].add(asset.id)
    context = dict(assets={}, orders={}, source_indexes={}, purchase_links={}, schedule_rows={},
                   supplier={}, assignments={}, active_customers={}, actors={}, choices={}, target_rows={}, deleted_special=set(), special_lines={})
    for factory, identifiers in groups.items():
        for ids in batches(sorted(identifiers)):
            workflows = workflow.states(db, factory, ids)
            audiences = sharing.states(db, factory, ids)
            saved = targets.states(db, factory, ids)
            by_asset = defaultdict(lambda: defaultdict(list))
            kinds = [collaboration.TARGETS, collaboration.FACTORIES, visibility.EVENT,
                     'CARTON_MARK_ASSET_CREATED', targets.EVENT, targets.EXTEND_EVENT, targets.OPENING_EVENT, targets.LEGACY_BIND_EVENT, sharing.SHARED, sharing.ASSOCIATED, sharing.SPECIAL]
            for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                    CartonAuditEvent.entity_type == 'carton_mark_asset', CartonAuditEvent.entity_id.in_(ids),
                    CartonAuditEvent.event_type.in_(kinds)).order_by(CartonAuditEvent.sequence)):
                by_asset[event.entity_id][event.event_type].append(event)
            for identifier in ids:
                context["assets"][factory, identifier] = dict(workflow=workflows.get(identifier),
                    audience=audiences.get(identifier), saved_targets=saved.get(identifier), events=by_asset[identifier])
            _target_rows(db, factory, ids, originals, context)
    previous = db.info.get("carton_asset_listing")
    db.info["carton_asset_listing"] = context
    try:
        yield context
    finally:
        if previous is None:
            db.info.pop("carton_asset_listing", None)
        else:
            db.info["carton_asset_listing"] = previous


def asset_inputs(db, asset, factory=None):
    scope = db.info.get("carton_asset_listing")
    return scope["assets"].get((factory or asset.factory_id, asset.id)) if scope else None


def customer_assignees(db, factory, code):
    """None outside a list; an empty set is an unclaimed customer in this factory."""
    scope = db.info.get("carton_asset_listing")
    if scope is None:
        return None
    if factory not in scope["assignments"]:
        from app.models.carton_customer_assignment import CartonCustomerAssignment as Assignment
        from app.models.carton_procurement import CartonCustomer
        assignments = defaultdict(set)
        for customer, user_id in db.execute(select(CartonCustomer.customer_code, Assignment.user_id)
                .join(Assignment, Assignment.customer_id == CartonCustomer.id)
                .where(CartonCustomer.factory_id == factory, Assignment.factory_id == factory)):
            assignments[customer].add(user_id)
        scope["assignments"][factory] = assignments
    return scope["assignments"][factory][code.strip().upper()]


def target_row(db, model, factory, identifier):
    scope = db.info.get("carton_asset_listing")
    key = (model, factory, identifier)
    if scope is not None and key in scope["target_rows"]:
        return scope["target_rows"][key]
    return db.get(model, identifier)


def _target_rows(db, factory, identifiers, originals, context):
    from app.models.carton_procurement import CartonImportBatch, CartonOrder, CartonPurchaseOrderIssue
    from app.models.carton_special_requests import SpecialRequest, SpecialLine, SpecialVersion
    from app.services.carton_mark_assets import purchase_target
    from app.services.carton_asset_targets import OPENING_EVENT
    regular, special, line_ids, schedules, issues = set(), set(), set(), set(), set()
    for identifier in identifiers:
        asset = originals[identifier]
        data = context["assets"][factory, identifier]
        if factory == asset.factory_id:
            regular.update(link.order_id for link in asset.order_bindings)
            if asset.bound_order_id:
                regular.add(asset.bound_order_id)
            if asset.owner_department and data["saved_targets"] is None:
                for event in data["events"]["CARTON_MARK_ASSET_CREATED"]:
                    if event.actor_user_id == asset.created_by:
                        issue = json.loads(event.detail_json).get("supplier_context", {}).get("issue_id")
                        if issue:
                            issues.add(issue)
        appended_orders = {
            row["id"] for event in data["events"][OPENING_EVENT]
            for row in json.loads(event.detail_json)["targets"]
        }
        regular.update(appended_orders)
        for target in data["saved_targets"] or []:
            if target["kind"] == "SCHEDULE":
                schedules.add(target["id"])
            elif purchase_target(target):
                regular.add(target["id"])
            elif target["kind"] in {"SAMPLE", "MISC"}:
                special.add(target["id"])
                if target.get("line_id"):
                    line_ids.add(target["line_id"])
        for link in (data["audience"] or {}).get("special_orders", []):
            special.add(link["order_id"])
            if link.get("line_id"):
                line_ids.add(link["line_id"])
    # Keep missing and out-of-factory identifiers unavailable for this read as well.
    for model, ids in [(CartonOrder, regular), (SpecialRequest, special), (CartonImportBatch, schedules), (CartonPurchaseOrderIssue, issues)]:
        pending = [key for key in sorted(ids) if (model, factory, key) not in context["target_rows"]]
        for part in batches(pending):
            context["target_rows"].update(((model, factory, key), None) for key in part)
            for row in db.scalars(select(model).where(model.factory_id == factory, model.id.in_(part))):
                context["target_rows"][model, factory, row.id] = row
    for part in batches(sorted(special)):
        context["deleted_special"].update(db.scalars(select(SpecialVersion.request_id).where(
            SpecialVersion.request_id.in_(part), SpecialVersion.action == 'DELETED')))
    for part in batches(sorted(line_ids)):
        context["special_lines"].update(db.execute(select(SpecialLine.id, SpecialLine.request_id)
            .where(SpecialLine.id.in_(part))).all())
