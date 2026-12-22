import { describe, expect, it } from 'vitest'
import type { HandoverPurchaseSource, HandoverReceiptPrice } from '@/api/materialHandover'
import { previewReceipt, selectReceiptPrice } from '../receiptPrice'

const price: HandoverReceiptPrice = { source: 'PURCHASE', unit_price: '8', currency: 'CNY', price_unit: '码' }
const source: HandoverPurchaseSource = {
  id: 'P1', revision: 1, receipt_count: 1, remaining: '30', received: '0', order_no: 'PO-1', production_no: '',
  plan_no: '', contract_no: '', supplier: '供方', item_code: 'A', item_name: '布料', unit: '码',
  can_receive: true, suggested: true, ordered_quantity: '30.0000000', quota_occupied_quantity: '0.0000000',
}

describe('扫码选价和分仓预览', () => {
  it('按同一采购明细的勾选顺序占用额度，尾零不影响计价', () => {
    const used = new Map<string, bigint>()
    expect(previewReceipt([40_000_000n], source, used, false, price)).toMatchObject({ amount: '240.00', free: '10' })
    expect(previewReceipt([12_000_000n, 3_000_000n], source, used, true, price)?.amount).toBe('120.00')
    expect(previewReceipt([25_000_000n], source, used, true, price)).toMatchObject({ amount: '120.00', free: '10' })
  })
  it.each([{ ordered_quantity: '30.0000001' }, { quota_occupied_quantity: '1.0000001' }])('无法准确预览时不报全额 %o', value => {
    const used = new Map<string, bigint>()
    for (const qty of [40_000_000n, 12_000_000n]) {
      expect(previewReceipt([qty], { ...source, ...value }, used, true, price)).toMatchObject({ unavailable: true, amount: undefined })
    }
  })
  it('同一送货行分仓合计后取到分，采购版本变更后重新带价', () => {
    expect(previewReceipt([100_000n, 100_000n], source, new Map(), true, { ...price, unit_price: '0.05' })?.amount).toBe('0.01')
    expect(previewReceipt([10_500_000n, 10_500_000n], source, new Map(), true, { ...price, unit_price: '8.25' })?.amount).toBe('173.25')
    const edit = selectReceiptPrice([price], '码', source, undefined).current
    const manual = { ...edit, source: 'MANUAL' as const, manual: '0' }
    expect(selectReceiptPrice([price], '码', source, manual).choice?.unit_price).toBe('0')
    expect(selectReceiptPrice([price], '码', { ...source, revision: 2 }, manual).choice).toEqual(price)
  })
})
