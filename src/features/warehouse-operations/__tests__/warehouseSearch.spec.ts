import { describe, expect, it } from 'vitest'
import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import type { CountDocument, OpeningRecord } from '@/api/fabricInventorySetup'
import { matchesBatch, matchesCount, matchesDocument, matchesOpening, searchTerm } from '../warehouseSearch'

const batch = { id: 'B-004', lot: 'LX-LAM-04', roll_no: '01', location_verified: true } as WarehouseBatch
const doc = {
  id: 'W-007', kind: 'RECEIPT', actor_name: '李仓管', batch_snapshot: batch,
  data: { factory_id: 'huakang-c', source_no: 'SH-001', reason: '色差', allocations: [{ production_no: 'P-23' }] },
} as WarehouseDocument

describe('fabric warehouse business-field search', () => {
  it('finds original documents, allocations, locations and operators without matching internal fields', () => {
    for (const text of [' W-007 ', 'sh-001', '李仓管', 'lx-lam-04', '01', 'p-23', '色差']) {
      expect(matchesDocument(doc, searchTerm(text))).toBe(true)
    }
    for (const text of ['huakang-c', 'RECEIPT', 'batch_snapshot', 'true']) {
      expect(matchesDocument(doc, searchTerm(text))).toBe(false)
    }
    expect(matchesBatch(batch, 'location_verified')).toBe(false)
  })

  it('finds a count line, its operator history and a line in the original opening import', () => {
    const count = { lines: [{ batch_id: batch.id, snapshot: batch, reason: '盘亏' }],
      events: [{ actor_name: '林仓管' }], status: 'DRAFT' } as CountDocument
    const opening = { rows: [{ item_code: '00120', customer_name: '甲客户' }] } as OpeningRecord
    for (const term of ['盘亏', '林仓管', 'b-004']) expect(matchesCount(count, term)).toBe(true)
    expect(matchesCount(count, 'draft')).toBe(false)
    expect(matchesOpening(opening, '00120')).toBe(true)
    expect(matchesOpening(opening, '客户')).toBe(true)
  })
})
