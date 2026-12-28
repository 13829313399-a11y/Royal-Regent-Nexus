import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'
import SemiDocumentRecords from '../SemiDocumentRecords.vue'
import SemiDocumentDetail from '../SemiDocumentDetail.vue'
import SemiMovementRecords from '../SemiMovementRecords.vue'

function record(id: string, kind: WarehouseOperationKind, fields: Record<string, string>): WarehouseDocument {
  return {
    id,
    kind,
    business_date: '2026-09-15',
    actor_name: '仓管甲',
    data: {
      item_name: '耳片',
      item_code: 'PT-01',
      source_no: id,
      unit: '片',
      quantity: '12',
      location: '半成品一仓 / A03',
      ...fields,
    },
  } as WarehouseDocument
}

describe('半成品原单的待办与仓内变动', () => {
  it('待核原单直接办理，已归属的从详情发起更正，其他来源不误导去关联放产', async () => {
    const linked = record('RK-01', 'RECEIPT', { release_id: 'FC-11', receipt_origin: 'PRODUCTION' })
    const pending = record('RK-02', 'RECEIPT', { receipt_origin: 'UNKNOWN' })
    const purchase = record('RK-03', 'RECEIPT', { receipt_origin: 'PURCHASE' })
    const list = mount(SemiDocumentRecords, {
      props: {
        rows: [linked, pending, purchase],
        view: 'history',
        receiptFlow: true,
        corrections: false,
        busy: false,
        issue: false,
        actions: () => [],
        canCorrect: () => false,
        destination: () => undefined,
      },
    })
    const rows = list.findAll('tbody tr')
    expect(rows[0]!.text()).not.toContain('申请归属更正')
    expect(rows[1]!.text()).toContain('来源待核')
    expect(rows[2]!.text()).toContain('采购')
    expect(rows[2]!.text()).not.toContain('关联放产')
    await rows[1]!
      .findAll('button')
      .find((b) => b.text() === '核对放产归属')!
      .trigger('click')
    expect(list.emitted('attribution')![0]![0]).toEqual(pending)
    const detail = mount(SemiDocumentDetail, {
      props: {
        detail: linked,
        canAttribute: true,
        loading: false,
        canIssue: false,
        canCorrect: false,
        progressOpen: false,
        readOnlyDesk: false,
        semiDifferences: false,
        actions: [],
        printError: '',
      },
      global: {
        plugins: [createPinia()],
        stubs: { WarehouseDetailDialog: { template: '<div><slot/><slot name="actions"/></div>' }, RouterLink: true },
      },
    })
    await detail
      .findAll('button')
      .find((b) => b.text() === '申请归属更正')!
      .trigger('click')
    expect(detail.emitted('attribution')).toHaveLength(1)
    detail.unmount()
    list.unmount()
  })

  it('盘亏可定位原仓位，冲销移库按相反方向，撤销关闭不增减库存', () => {
    const transfer = {
      ...record('YC-11', 'TRANSFER', { location: '一仓 / B01' }),
      batch_snapshot: { location_label: '一仓 / A01' },
    } as WarehouseDocument
    const rows = [
      record('PD-01', 'STOCKTAKE', { quantity: '-1' }),
      record('CX-02', 'CORRECTION', { original_id: 'YC-11', reversed_kind: 'TRANSFER' }),
      record('CX-03', 'CORRECTION', { reversed_kind: 'REQUEST_CLOSE' }),
    ]
    const w = mount(SemiMovementRecords, { props: { rows, related: [transfer], busy: false, canReturn: false } })
    const line = w.findAll('tbody tr')
    expect(line[0]!.text()).toContain('A03')
    expect(line[0]!.text()).toContain('盘点调整 -1 片')
    expect(line[1]!.text()).toContain('转出 一仓 / B01')
    expect(line[1]!.text()).toContain('转入 一仓 / A01')
    expect(line[2]!.text()).toContain('实物影响 0')
    w.unmount()
  })
})
