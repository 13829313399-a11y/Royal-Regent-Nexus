import { describe, expect, it } from 'vitest'
import type { WarehouseDocument, WarehouseBatch, SemiOrderProgress } from '@/api/warehouseOperations'
import { externalInputAllowed, externalInputPlans } from '../semiProcessingChoices'
import { associatedOpening } from '../semiReceiptFacts'
const raw = { item_code: 'A', process_state: '车缝完成', unit: '片' }
const doc = (id: string, kind: string, fields: object, extra: object = {}) =>
  ({ id, kind, business_date: '2026-12-01', data: fields, ...extra }) as WarehouseDocument
const task = doc('task', 'TASK', { release_id: 'rel', planned_inputs: [{ ...raw, quantity: '40' }] })
const send = (qty: string, extra: object = {}, data: object = {}) =>
  doc('send', 'PROCESS_SEND', { ...raw, task_id: 'task', quantity: qty, ...data }, extra)
const batch = (extra: object = {}) =>
  ({ ...raw, release_id: 'rel', received_on: '2026-12-01', available_quantity: '40', ...extra }) as WarehouseBatch
describe('external input choice', () => {
  it('shows legitimate remaining raw but not returned product, wrong release, unavailable or future batch', () => {
    const plan = externalInputPlans(task, [send('20')], '2026-12-23')
    expect(plan[0]?.remaining).toBe('20')
    for (const x of [
      batch({ item_code: 'OUT', unit: '只' }),
      batch({ release_id: 'other' }),
      batch({ available_quantity: '0' }),
      batch({ received_on: '2026-12-24' }),
      batch({ process_state: '待包装' }),
    ])
      expect(externalInputAllowed(x, task, plan, false, '2026-12-23')).toBe(false)
    expect(externalInputAllowed(batch(), task, plan, false, '2026-12-23')).toBe(true)
  })
  it('exhausted ordinary plan remains exhausted even after return; approved supplement stays separate', () => {
    const plan = externalInputPlans(
      task,
      [
        send('40'),
        doc('s2', 'PROCESS_SEND', {
          ...raw,
          task_id: 'task',
          quantity: '5',
          supplement_approved: true,
          review_request_id: 'approval',
        }),
        doc('return', 'PROCESS_RETURN', { ...raw, task_id: 'task', quantity: '7' }),
      ],
      '2026-12-23',
    )
    expect(plan[0]?.remaining).toBe('0')
    expect(externalInputAllowed(batch(), task, plan, false, '2026-12-23')).toBe(false)
    expect(externalInputAllowed(batch(), task, plan, true, '2026-12-23')).toBe(true)
  })
  it('uses future cumulative constraint and known reversal history', () => {
    const late = send('30', { business_date: '2026-12-22', reversed: true })
    const correction = doc('rev', 'CORRECTION', { original_id: 'send' }, { business_date: '2026-12-23' })
    expect(externalInputPlans(task, [late, correction], '2026-12-21')[0]?.remaining).toBe('10')
    expect(externalInputPlans(task, [late, correction], '2026-12-23')[0]?.remaining).toBe('40')
  })
})
describe('opening evidence is not receipt', () => {
  it('uses only active exact-source openings and leaves received/difference unchanged', () => {
    const order = {
      release_id: 'rel',
      received: '0',
      pending_receipt: '80',
      document_ids: ['opening', 'wrong', 'reversed'],
    } as SemiOrderProgress
    const release = doc('rel', 'SEMI_RELEASE', raw)
    const opening = doc('opening', 'OPENING', { ...raw, release_id: 'rel', quantity: '80' })
    const wrong = doc('wrong', 'OPENING', { ...raw, release_id: 'another', quantity: '80' })
    const reversed = doc('reversed', 'OPENING', { ...raw, release_id: 'rel', quantity: '80' }, { reversed: true })
    expect(associatedOpening(order, release, [opening, wrong, reversed])?.quantity).toBe('80')
    expect(associatedOpening(order, release, [wrong, reversed])).toBeUndefined()
    expect([order.received, order.pending_receipt]).toEqual(['0', '80'])
  })
})
