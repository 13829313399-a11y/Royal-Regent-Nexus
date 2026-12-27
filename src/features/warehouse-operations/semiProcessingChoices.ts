import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import { remaining, sumQuantities } from './operations'

type Input = { item_code: string; process_state: string; unit: string }
const sameInput = (a: Input, b: Input) =>
  a.item_code === b.item_code && a.process_state === b.process_state && a.unit === b.unit

// Display the existing external-task input contract; the server remains authoritative.
// Like semi_outside, approved executed supplements do not consume the ordinary plan.
export function externalInputPlans(task: WarehouseDocument, documents: WarehouseDocument[], day: string) {
  return (task.data.planned_inputs || []).map((plan) => {
    const sends = documents.filter(
      (row) => row.kind === 'PROCESS_SEND' && row.data.task_id === task.id && sameInput(row.data, plan),
    )
    const reversals = (row: WarehouseDocument) =>
      documents.filter((rev) => rev.kind === 'CORRECTION' && !rev.reversed && rev.data.original_id === row.id)
    const activeAt = (row: WarehouseDocument, date: string) =>
      row.business_date <= date &&
      (row.reversed ? reversals(row).some((rev) => rev.business_date > date) : true) &&
      !reversals(row).some((rev) => rev.business_date <= date)
    const dates = [
      ...new Set([
        day,
        ...sends
          .flatMap((row) => [row.business_date, ...reversals(row).map((r) => r.business_date)])
          .filter((d) => d >= day),
      ]),
    ]
    const rest = dates
      .map((date) =>
        remaining(
          plan.quantity,
          sumQuantities(
            sends
              .filter((row) => activeAt(row, date) && !(row.data.supplement_approved && row.data.review_request_id))
              .map((row) => row.data.quantity),
          ),
        ),
      )
      .reduce((min, value) => (Number(value) < Number(min) ? value : min), plan.quantity)
    return { ...plan, remaining: Number(rest) > 0 ? rest : '0' }
  })
}
export function externalInputAllowed(
  batch: WarehouseBatch,
  task: WarehouseDocument,
  plans: ReturnType<typeof externalInputPlans>,
  supplement: boolean,
  day: string,
) {
  const release = task.data.release_id || ''
  return (
    (batch.release_id || '') === release &&
    (!!release || (batch.production_no || '') === (task.data.production_no || '')) &&
    Number(batch.available_quantity) > 0 &&
    batch.received_on <= day &&
    task.business_date <= day &&
    plans.some((plan) => sameInput(batch, plan) && (supplement || Number(plan.remaining) > 0))
  )
}

// Presentation only: already-arrived uncounted units are not an additional
// quantity to chase. Keep actual extra deliveries visible; no posting changes.
export function externalOutputProgress(task: WarehouseDocument, documents: WarehouseDocument[]) {
  const arrived = sumQuantities(
    documents
      .filter((r) => r.kind === 'PROCESS_ARRIVAL' && !r.reversed && r.data.task_id === task.id)
      .map((r) => remaining(r.data.quantity, r.received_quantity))
      .filter((q) => Number(q) > 0),
  )
  const pending = task.pending_output_quantity || '0'
  const notArrived = remaining(pending, arrived)
  const excess = remaining(sumQuantities([task.received_quantity || '0', arrived]), task.data.quantity)
  return { arrived, notArrived: Number(notArrived) > 0 ? notArrived : '0', excess: Number(excess) > 0 ? excess : '0' }
}
