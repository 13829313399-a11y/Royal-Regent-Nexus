"""Freeze reference packaging once on the original receipt."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException


def freeze(packaging, category, unit, batches):
    if packaging is None:
        return None
    from app.services.fabric_receiving import quantity, decimal_text

    if category != 'FABRIC':
        raise HTTPException(422, '交接包装只用于有缸号的布料实收')
    standard = quantity(packaging.standard_quantity, '整捆标准')
    note = packaging.note.strip()
    grouped = defaultdict(list)
    for batch in batches:
        location = batch['location_record']
        grouped[(batch['dye_lot'], location['id'])].append(batch)
    groups = []
    for (lot, location_id), items in grouped.items():
        counted = sum((Decimal(item['counted_quantity']) for item in items), Decimal(0))
        if not counted:
            continue
        quantity(decimal_text(counted), '同缸同仓位包装实点合计')
        whole, tail = divmod(counted, standard)
        group_id = str(len(groups) + 1)
        group = dict(id=group_id, dye_lot=lot, location_id=location_id, location=items[0]['location'],
                     counted_quantity=decimal_text(counted), whole_bundle_count=str(int(whole)))
        if tail:
            group['tail_quantity'] = decimal_text(tail)
        groups.append(group)
        for item in items:
            item['packaging_group_id'] = group_id
    return dict(unit=unit, standard_quantity=decimal_text(standard), note=note, groups=groups)
