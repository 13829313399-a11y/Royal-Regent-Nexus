"""Check original receipts against a physical roll, independent of the purchase line."""
import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import inspect, select

from app.models.fabric_master import FabricMasterRecord
from app.models.fabric_procurement import FabricProcurementLine
from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh
from app.services.fabric_supplier_identity import supplier_aliases
from app.services.material_handover_procurement import reference_key


def roll_key(lot, number):
    return reference_key(lot), reference_key(number)


def same_supplier(original, supplier, supplier_id, aliases):
    original_name = original['counterparty']
    known = aliases.get(supplier, set())
    previous = aliases.get(original_name, set())
    if supplier_id:
        known = {supplier_id}
    if original['supplier_id']:
        previous = {original['supplier_id']}
    if known or previous:
        return len(known) == 1 and known == previous
    return bool(supplier and supplier == original_name)


class RollCheck:
    def __init__(self, db, reference, *, entries=None, batch_source_ids=()):
        from app.services.material_handover_receipts import manual_receipts, reversals_by_receipt

        key = reference_key(reference)
        if entries is None:
            entries = ({row['id']: row for row in wh.operation_entries(db, 'fabric')}
                       if inspect(db.connection()).has_table(WarehouseOperation.__tablename__) else {})
        self.aliases = supplier_aliases(db)
        self.reversals = reversals_by_receipt(entries)
        self.originals = list(manual_receipts(db, entries, reference=key, include_returned=True))
        self.batch_item_numbers = {source_id: index for index, source_id in enumerate(batch_source_ids, 1)}
        self.reference = reference
        self.db = db
        self.links = None

    def inspect(self, facts, keys, *, supplier_id='', day=None, source_line_id='', excluded=(), stock_keys=()):
        messages, warnings, reentered = [], [], set()
        draft_conflicts = []
        legacy_reentries = {}
        active_same_origin = False
        for original in self.originals:
            if (original['id'] in excluded or original['item_code'] != facts['material_code']
                    or not same_supplier(original, facts['supplier'], supplier_id, self.aliases)):
                continue
            parts = original['parts']
            reversal = self.reversals.get(original['id'])
            same_origin = (
                original['channel'] == 'PURCHASE' and bool(source_line_id) and original['purchase_ids'][:1] == (source_line_id,)
                or original['channel'] == 'MANUAL' and not source_line_id
            )
            legacy_origin = day is not None and same_origin and original['unit'] == facts['unit']
            # All counted rolls can conflict. Only stocked rolls participate in reversal and re-entry.
            active_same_origin |= legacy_origin and not reversal and Decimal(original['quantity']) > 0
            for part in parts:
                previous = roll_key(part['lot'], part['roll_no'])
                if reversal and (part.get('returned') or previous not in stock_keys):
                    continue
                if all(previous) and previous in keys:
                    if reversal:
                        if day is not None:
                            self._check_reentry(original, reversal, day, source_line_id)
                            reentered.add(original['id'])
                        continue
                    if first_item := original.get('batch_item'):
                        second_item = self.batch_item_numbers[source_line_id]
                        first_order = original['order_no'] or '采购明细'
                        second_order = facts.get('order_no') or '采购明细'
                        draft_conflicts.append(f"第 {first_item} 项（{first_order}）与第 {second_item} 项（{second_order}）"
                                               f"的卷号 {part['roll_no']} 重复。")
                        continue
                    if part.get('returned'):
                        messages.append(f"送货单 {self.reference}，缸号 {part['lot']}，卷号 {part['roll_no']} "
                                        f"已退回供应商 {part['returned']} {original['unit']}。请在入库记录核对原差异，"
                                        "如已重新送货，请填写新送货单号。")
                        continue
                    order = original.get('original_order_no') or original['order_no'] or '待补采购关联'
                    messages.append(f"已有入库记录：原采购单 {order}，卷号 {part['roll_no']}，"
                                    f"已收 {part['quantity'] or original['quantity']} {original['unit']}（送货单 {self.reference}）。")
                elif legacy_origin and reversal and previous[0] and not previous[1] and previous in keys:
                    legacy_reentries[original['id']] = (original, reversal)
                elif not reversal and any(not all(current) or not all(previous) or previous[1] == current[1]
                                          for current in keys):
                    record = '收货差异' if part.get('returned') else '入库记录'
                    warnings.append(f'同一送货单的同一物料已有{record}，卷号或缸号证据不足，请按实物和原单核对。')
        if not active_same_origin and not reentered and len(legacy_reentries) == 1:
            # Retain the old correction rule for a sole reversed original in the
            # same receiving channel with the same lot and no roll identifier.
            original, reversal = next(iter(legacy_reentries.values()))
            self._check_reentry(original, reversal, day, source_line_id)
            reentered.add(original['id'])
        if draft_conflicts and not messages:
            # The current request must roll back. The draft can be corrected
            # directly without refreshing a conflicting persisted source.
            raise HTTPException(422, ' '.join(dict.fromkeys(draft_conflicts)) + '整批尚未入库，请核对卷号后重试。')
        if not warnings and any(not all(key) for key in keys):
            warnings.append('有实物缺缸号或卷号，请对照送货单和原入库记录核对。')
        return list(dict.fromkeys(messages)), list(dict.fromkeys(warnings)), sorted(reentered)

    def remember_purchase(self, receipt):
        from app.services.fabric_receipt_corrections import PREFIX
        from app.services.material_handover_receipts import returned_rolls

        facts = receipt['facts']
        supplier = (receipt.get('master_references') or {}).get('supplier') or {}
        self.originals.append(dict(id=PREFIX + receipt['id'], channel='PURCHASE',
            counterparty=facts['supplier'], supplier_id=supplier.get('id', ''), item_code=facts['material_code'],
            unit=receipt['unit'], quantity=receipt['quantity'], order_no=facts.get('order_no', ''),
            batch_item=self.batch_item_numbers[receipt['source_line_id']],
            purchase_ids=(receipt['source_line_id'],),
            parts=[dict(lot=batch['dye_lot'], roll_no=batch['roll_no'], quantity=batch['quantity'])
                   for batch in receipt['batches']] + returned_rolls(receipt)))

    def _check_reentry(self, original, reversal, day, source_line_id):
        if day < reversal['business_date']:
            if source_line_id and original['purchase_ids'][:1] == (source_line_id,):
                raise HTTPException(422, '更正重收日期不能早于原单冲销日期，请保留原期间记录')
            raise HTTPException(409, '重新登记日期不能早于原入库的冲销日期')
        if self.links is None:
            from app.services.material_handover_receipts import receipt_links
            self.links = receipt_links(self.db)
        if original['id'] in self.links:
            raise HTTPException(409, '原入库已关联送货单，冲销后请在对应送货单按实重收')


def guard(db, reference, facts, batches, day, *, supplier_id='', source_line_id='', entries=None, check=None):
    keys = {roll_key(part['dye_lot'], part['roll_no']) for part in batches
            if Decimal(part['counted_quantity']) > 0}
    if not keys:
        return []
    check = check if check is not None else RollCheck(db, reference, entries=entries)
    stock_keys = {roll_key(part['dye_lot'], part['roll_no']) for part in batches if Decimal(part['quantity']) > 0}
    duplicates, _, reentered = check.inspect(facts, keys, supplier_id=supplier_id, day=day, source_line_id=source_line_id,
                                            stock_keys=stock_keys)
    require_new_roll(duplicates)
    return reentered


def require_new_roll(duplicates):
    if duplicates:
        raise HTTPException(409, ' '.join(duplicates))


def preview(db, payload):
    check = RollCheck(db, payload.delivery_reference)
    duplicates, warnings = [], []
    for origin in payload.origins:
        keys = [roll_key(part.dye_lot, part.roll_no) for part in origin.rolls]
        if origin.source_line_id:
            line = db.scalar(select(FabricProcurementLine).where(FabricProcurementLine.factory_id == wh.FACTORY,
                FabricProcurementLine.id == origin.source_line_id, FabricProcurementLine.status != 'WITHDRAWN'))
            if not line:
                continue
            facts = json.loads(line.payload_json)
            supplier_id = ''
        else:
            records = {row.kind: row for row in db.scalars(select(FabricMasterRecord).where(
                FabricMasterRecord.factory_id == wh.FACTORY, FabricMasterRecord.status == 'ACTIVE',
                FabricMasterRecord.id.in_([origin.material_id, origin.supplier_id])))}
            material, supplier = records.get('MATERIAL'), records.get('SUPPLIER')
            if not material or not supplier or material.id != origin.material_id or supplier.id != origin.supplier_id:
                continue
            facts = {'material_code': material.code, 'supplier': supplier.name}
            supplier_id = supplier.id
        confirmed, possible, _ = check.inspect(facts, keys, supplier_id=supplier_id)
        duplicates.extend(confirmed)
        warnings.extend(possible)
    return {'duplicates': list(dict.fromkeys(duplicates)), 'warnings': list(dict.fromkeys(warnings))}
