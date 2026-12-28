import type { CountDocument, OpeningRecord } from '@/api/fabricInventorySetup'
import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'

export const searchTerm = (value: string) => value.trim().toLocaleLowerCase()

function contains(term: string, ...fields: (string | undefined | null)[]) {
  return fields.some(field => typeof field === 'string' && field.toLocaleLowerCase().includes(term))
}

export function matchesBatch(row: WarehouseBatch, term: string) {
  return !term || contains(term, row.id, row.item_code, row.item_name, row.location, row.location_label,
    row.warehouse_name, row.lot, row.roll_no, row.source_no, row.source_document, row.production_no,
    row.counterparty, row.style_no, row.customer_name, row.material_detail, row.release_id, row.unit,
    row.received_on, row.actor_name, row.quantity, row.available_quantity, row.procurement_receipt?.source_facts?.order_no)
}

export function matchesDocument(row: WarehouseDocument, term: string) {
  if (!term) return true
  const d = row.data, c = d.cutting_request
  return contains(term, row.id, row.actor_name, row.business_date, row.receipt_record_id, row.close_reason,
    d.item_code, d.item_name, d.unit, d.source_no, d.source_line, d.original_id, d.batch_id, d.location,
    d.lot, d.roll_no, d.counterparty, d.production_no, d.purpose, d.reason, d.responsible_person, d.quantity,
    d.task_id, d.release_id, d.part, d.label_code, d.process_state, d.handover_document_id,
    d.subcontract_order_id, d.manual_receipt_id, d.previous_location, d.issue_group?.name,
    d.issue_group?.order_no, c?.line_id, c?.order_no, c?.task_name, c?.resource_name,
    c?.cutting_material?.code, c?.cutting_material?.name, c?.cutting_material?.specification,
    c?.cutting_material?.color, c?.warehouse_material?.spec, c?.warehouse_material?.color,
    d.procurement_receipt?.source_facts?.order_no)
    || !!row.batch_snapshot && matchesBatch(row.batch_snapshot, term)
    || !!d.allocations?.some(line => contains(term, line.production_no))
}

export function matchesCount(row: CountDocument, term: string) {
  return !term || contains(term, row.id, row.actor_name, row.business_date, row.posted_on, row.reason)
    || row.lines.some(line => contains(term, line.batch_id, line.reason, line.actual, line.difference)
      || matchesBatch(line.snapshot, term))
    || (row.events ?? []).some(event => contains(term, event.actor_name, event.reason))
}

export function matchesOpening(row: OpeningRecord, term: string) {
  return !term || contains(term, row.id, row.actor_name, row.business_date, row.source_no, row.filename)
    || row.rows.some(line => contains(term, line.source_line, line.item_code, line.item_name, line.unit,
      line.location, line.location_code, line.warehouse, line.lot, line.roll_no, line.counterparty,
      line.reason, line.style_no, line.customer_name, line.material_detail, line.quantity))
}
