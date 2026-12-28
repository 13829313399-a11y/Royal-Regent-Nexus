import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import FabricRollPaste from '../FabricRollPaste.vue'
import { parseRollPaste } from '../receiptRollPaste'
import { newReceiptRow } from '../receiptQuantities'

const location = { id: 'A01', label: '一仓／A01', category: 'FABRIC' }
const originals = () => [
  { ...newReceiptRow(1), counted_quantity: '18', damaged_quantity: '2', dye_lot: '001', location_id: 'A01', roll_no: '旧卷' },
  { ...newReceiptRow(2), dye_lot: '001', location_id: 'A01' },
]

function panel(maxRows = 200) {
  let serial = 3
  return mount(FabricRollPaste, { props: { rows: originals(), unit: '码', locations: [location], maxRows,
    requestId: '3856a510-9014-4ebd-a065-7b6f38461dc9', nextKey: () => serial++ } })
}

describe('paste the lengths of physical fabric rolls', () => {
  it('preserves leading-zero roll labels and sums exact six-place lengths', () => {
    expect(parseRollPaste('0002\t0.000001\r\n\r\n2×0.3\r\n45.5', 4)).toMatchObject({
      total: '46.100001', rolls: [{ quantity: '0.000001', rollNo: '0002' }, { quantity: '0.3' }, { quantity: '0.3' }, { quantity: '45.5' }],
    })
    expect(parseRollPaste('0002\t', 1).error).toContain('第 1 行')
    expect(parseRollPaste('0002\t0.1\n0002\t0.2', 2).error).toContain('卷号「0002」')
    expect(parseRollPaste('3×4', 2).error).toContain('还可录入 2 支')
    expect(parseRollPaste('50\n0', 2).error).toContain('第 2 行')
  })

  it('fills a matching empty row, keeps the entered roll and damage, and issues a unique label per new roll', async () => {
    const wrapper = panel()
    await wrapper.get('button').trigger('click')
    expect((wrapper.get('[aria-label="码单缸号"]').element as HTMLInputElement).value).toBe('001')
    expect((wrapper.get('[aria-label="码单仓位"]').element as HTMLSelectElement).value).toBe('A01')
    await wrapper.get('[aria-label="每卷码数"]').setValue('交接卷01\t50\n2×48.5')
    expect(wrapper.get('[role="status"]').text()).toContain('3 支 · 实点合计 147 码')
    await wrapper.findAll('button').find(button => button.text() === '展开为逐卷明细')!.trigger('click')
    await flushPromises()
    const [rows] = wrapper.emitted('update:rows')![0]!
    expect(rows).toEqual([
      originals()[0],
      { ...originals()[1], counted_quantity: '50', roll_no: '交接卷01' },
      { ...newReceiptRow(3), counted_quantity: '48.5', dye_lot: '001', location_id: 'A01', roll_no: 'R-BDA0657B6F38461DC9-03' },
      { ...newReceiptRow(4), counted_quantity: '48.5', dye_lot: '001', location_id: 'A01', roll_no: 'R-BDA0657B6F38461DC9-04' },
    ])
    expect(wrapper.get('[role="status"]').text()).toContain('已展开 3 支')
    wrapper.unmount()
  })

  it('keeps the draft editable when a pasted label matches an existing roll', async () => {
    const wrapper = panel(2)
    await wrapper.get('button').trigger('click')
    await wrapper.get('[aria-label="每卷码数"]').setValue('旧卷\t50')
    await wrapper.findAll('button').find(button => button.text() === '展开为逐卷明细')!.trigger('click')
    expect(wrapper.emitted('update:rows')).toBeUndefined()
    expect(wrapper.get('[role="alert"]').text()).toContain('已有卷号「旧卷」')
    expect((wrapper.get('[aria-label="每卷码数"]').element as HTMLTextAreaElement).value).toBe('旧卷\t50')
    wrapper.unmount()
  })
})
