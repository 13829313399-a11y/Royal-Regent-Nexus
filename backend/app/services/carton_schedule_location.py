"""Read-only navigation from a saved source coordinate into the effective schedule."""

from fastapi import HTTPException

from app.services.carton_schedule_business_evidence import template_example
from app.services.carton_schedule_summary import EffectiveSchedule, WORK_QUEUES, displayed, for_read, point, priority_key, summary_version

PAGE_SIZE = 50


def coordinates(source):
    return source.batch.id, *point(source.row)


def as_point(source):
    batch_id, sheet, row = coordinates(source)
    return dict(batch_id=batch_id, source_sheet=sheet, source_row=row)


def resolve_location(read, context, batch_id, sheet, number, *, view=None):
    batch = read.batch(batch_id)
    if not batch:
        raise HTTPException(404, "本厂没有该历史批次")
    if batch.status == "REJECTED":
        return dict(status="WITHDRAWN")
    if batch.import_type != "WEEKLY_SCHEDULE":
        return dict(status="NOT_WEEKLY")

    requested = (batch_id, sheet, number)
    matching_rows = [row for row in read.projection(batch).get("rows", ())
                     if isinstance(row, dict) and point(row) == (sheet, number)]
    if not matching_rows:
        return dict(status="MISSING")
    if len(matching_rows) != 1:
        return dict(status="AMBIGUOUS")
    row = matching_rows[0]
    if template_example(row):
        return dict(status="NO_CURRENT")
    if not EffectiveSchedule.customer_code(row):
        return dict(status="UNBOUND")

    if view is None:
        effective = for_read(read)
        items = displayed(effective, context, read.references)
    else:
        items = view.schedule_queue
    exact = [item for item in items if coordinates(item.source) == requested]
    folded = [item for item in items if any(coordinates(member.source) == requested for member in item.folded)]
    if len(exact) + len(folded) > 1:
        return dict(status="AMBIGUOUS")
    if exact:
        status, target = "CURRENT", exact[0]
    elif folded:
        status, target = "FOLDED", folded[0]
    else:
        identity = EffectiveSchedule.key(row)
        blocked = effective.blocked(identity) if view is None else identity in view.blocked
        if row.get("schedule_identity_duplicate") or identity and blocked:
            return dict(status="AMBIGUOUS")
        if view is None:
            source = effective.good.get(identity)
            latest = coordinates(source) if source else None
        else:
            latest = view.latest.get(identity)
        if not latest:
            return dict(status="NO_CURRENT")
        candidates = [item for item in items if coordinates(item.source) == latest]
        if len(candidates) != 1:
            return dict(status="AMBIGUOUS" if candidates else "NO_CURRENT")
        status, target = "SUPERSEDED", candidates[0]

    if target.queue not in WORK_QUEUES:
        return dict(status="SOURCE_ONLY")
    target_point = as_point(target.source)
    if not target_point["source_sheet"] or not target_point["source_row"]:
        return dict(status="NO_CURRENT")
    queue_items = sorted((item for item in items if item.queue == target.queue), key=priority_key)
    page = next(index for index, item in enumerate(queue_items) if item is target) // PAGE_SIZE
    return dict(status=status, location=dict(
        status=status, factory_id=batch.factory_id, target=target_point,
        requested=dict(batch_id=batch_id, source_sheet=sheet, source_row=number),
        filename=target.source.batch.original_filename, queue=target.queue,
        page=page + 1, offset=page * PAGE_SIZE, version=view.version if view is not None else summary_version(effective, context, items),
    ))
