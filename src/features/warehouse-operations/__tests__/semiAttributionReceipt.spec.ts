import { mount } from '@vue/test-utils'
import SemiAttributionFacts from '../SemiAttributionFacts.vue'
import { describe, expect, it } from 'vitest'
import type { WarehouseDocument, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import {
  attributionPermission,
  linkedIssueRequest,
  unavailableRelease,
  type AttributionRequest,
} from '../semiAttribution'

const doc = (kind: WarehouseDocument['kind'], id: string, data: Record<string, string>): WarehouseDocument =>
  ({
    kind,
    id,
    business_date: '2026-12-20',
    data: { item_code: 'M', item_name: '手套', part: '左', production_no: 'P-A', ...data },
  }) as WarehouseDocument
const source = doc('RECEIPT', 'A', {})
const target = doc('SEMI_RELEASE', 'B', { production_no: 'P-B' })
const request = doc('REQUEST', 'Q', { source_no: 'LL-63' })
const issue = doc('ISSUE', 'I', { batch_id: 'T', original_id: 'Q' })
const moved = doc('TRANSFER', 'T', { batch_id: 'A' })
const workspace = {
  documents: [issue, request, source, target, moved],
  permissions: {},
} as WarehouseOperationsWorkspace

describe('生产归属更正前核对原凭证', () => {
  it('有领料申请的实发随调仓追到原批，已冲销实发和无申请实发不误拦', () => {
    expect(linkedIssueRequest(source, workspace)).toBe('LL-63')
    expect(unavailableRelease(target, source, workspace, linkedIssueRequest(source, workspace))).toContain('LL-63')
    expect(
      linkedIssueRequest(source, { ...workspace, documents: [moved, request, { ...issue, reversed: true }] }),
    ).toBe('')
    expect(linkedIssueRequest(source, { ...workspace, documents: [doc('ISSUE', 'DIRECT', { batch_id: 'A' })] })).toBe(
      '',
    )
  })
  it('退料换仓后再次按申请发出，原批改挂也要核对这张申请', () => {
    const direct = doc('ISSUE', 'D', { batch_id: 'A' })
    const back = doc('RETURN', 'R', { original_id: 'D' })
    const again = doc('TRANSFER', 'T', { batch_id: 'R' })
    const w = { ...workspace, documents: [issue, request, again, back, direct, source] }
    expect(linkedIssueRequest(source, w)).toBe('LL-63')
    expect(linkedIssueRequest(source, { ...w, documents: w.documents.filter((d) => d.id !== 'D') })).toBe('')
  })
  it('同料更正保留申请时收发，另列当前净领用和结余', () => {
    const row: AttributionRequest = {
      id: 'R',
      stale: true,
      current_quantities: { issued: '120', on_hand: '380' },
      data: {
        source_no: 'RK-100',
        source_line: '1',
        original_id: 'A',
        status: 'PENDING',
        evidence: '签领单',
        reason: '同料更正',
        unit: '只',
        allocations: [{ release_id: 'B', quantity: '500' }],
        ordinary_impact: {
          quantity: '500',
          unit: '只',
          outgoing: '135',
          returned: '20',
          issued: '115',
          on_hand: '385',
          other: '0',
          movements: [
            {
              kind: 'RETURN',
              quantity: '20',
              paper: 'TL-20',
              line: '1',
              location: 'A01',
              unit: '只',
              day: '2026-12-20',
            },
          ],
          balances: [],
        },
      },
    }
    const view = mount(SemiAttributionFacts, { props: { row, workspace, showAmounts: false } })
    expect(view.text()).toContain('申请时')
    expect(view.text()).toContain('最新净领用 115 → 120 只')
    expect(view.text()).toContain('在库 385 → 380 只')
    expect(view.text()).not.toContain('委外')
    view.unmount()
  })
  it('同码不同规格不能改挂，普通申请变化不报委外费用', () => {
    expect(unavailableRelease(doc('SEMI_RELEASE', 'X', { item_name: '不同规格' }), source, workspace)).toContain('规格')
    const note = attributionPermission({ stale: true, data: {} } as AttributionRequest, workspace)
    expect(note).toContain('下游')
    expect(note).not.toContain('委外')
  })
})
