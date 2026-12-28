import { describe, expect, it, vi } from 'vitest'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { openSemiVoucher, semiVoucherHtml } from '../semiVoucherPrint'

const pack = {
  id: 'SF-012abcd0011223344556',
  kind: 'PACK_SEND',
  sequence: 9,
  business_date: '2026-11-26',
  actor_name: '仓管甲',
  occurred_at: '2026-11-26T13:30:00+08:00',
  data: {
    source_no: '',
    item_code: '00018',
    item_name: '<带规格>产品',
    process_state: '车缝完成',
    counterparty: '包装一组',
    production_no: '0002',
    lot: '001',
    quantity: '2.250000',
    unit: '件',
    reason: '核对 SF-012abcd0011223344556 归档',
    location: '半成品一仓／A01',
  },
} as WarehouseDocument

describe('半成品纸面打印', () => {
  it('包装交接单包含可手写差异和签字，按实发量显示且过滤内部编号', () => {
    const paper = semiVoucherHtml(pack)
    for (const text of [
      'A4 portrait',
      '华康 C',
      '半成品包装交接单',
      '交接-2026-11-26-9',
      '实收数量',
      '差异说明',
      '仓库发料人',
      '包装实点签收人',
      '签收日期',
      '00018',
      '&lt;带规格&gt;产品',
      '>2.25<',
    ])
      expect(paper).toContain(text)
    expect(paper).not.toMatch(/SF-012abcd0011223344556|PACK_SEND|\+08:00|已冲销，仅供存档/)
  })
  it('加工单显示任务、工序、回期及醒目的原单已冲销标识', () => {
    const task = {
      ...pack,
      kind: 'TASK',
      data: { ...pack.data, source_no: 'GX-008', source_line: '01', due_date: '2026-11-28', purpose: '充棉工序' },
    } as WarehouseDocument
    const paper = semiVoucherHtml({ ...pack, kind: 'PROCESS_SEND', reversed: true }, { task })
    for (const text of [
      '半成品加工发出单',
      'GX-008 / 01',
      '充棉工序',
      '2026-11-28',
      '加工方领料人',
      '已冲销，仅供存档',
    ])
      expect(paper).toContain(text)
    expect(paper).not.toContain('包装实点签收人')
  })
  it('保留真实短SF外部凭证号和产品前导零', () => {
    const task = {
      ...pack,
      kind: 'TASK',
      data: { ...pack.data, source_no: 'SF-001', source_line: '01', item_code: '00017' },
    } as WarehouseDocument
    const paper = semiVoucherHtml(
      { ...pack, kind: 'PROCESS_SEND', data: { ...pack.data, item_code: '00017' } },
      { task },
    )
    expect(paper).toContain('SF-001 / 01')
    expect(paper).toContain('00017')
  })
  it('将弹窗拦截交给当前页面提示', () => {
    const popup = vi.spyOn(window, 'open').mockReturnValue(null)
    expect(openSemiVoucher(pack)).toContain('浏览器拦截了打印窗口')
    expect(popup).toHaveBeenCalledOnce()
    popup.mockRestore()
  })
})
