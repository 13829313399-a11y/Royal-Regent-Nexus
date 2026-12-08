import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CartonScheduleSummary from '@/components/CartonScheduleSummary.vue'
import { readScheduleSummary } from '@/features/carton-procurement/scheduleSummary'

vi.mock('@/features/carton-procurement/scheduleSummary', async importActual => ({
  ...await importActual<typeof import('@/features/carton-procurement/scheduleSummary')>(),
  readScheduleSummary: vi.fn(),
}))

const read = vi.mocked(readScheduleSummary)
const source = { factory_id: 'huaxing', batch_id: 'batch2', source_sheet: 'ITEM', source_row: 17, filename: 'synthetic.xlsx',
  customer_code: 'C1', customer_name: '客户一', contract_no: 'CT-1', item_no: 'ITEM-1', product_name: null,
  source_reference: 'SO-1', customer_po: null, quantity: 100, carton_rule: '10', customer_due_date: '2026-12-13',
  queue: 'ATTENTION', label: '排期有新变动待核', changes: [], orders: [], can_order: true, can_review: false } as const
const result = { items: [{ ...source, changes: [], orders: [] }], counts: { ALL: 53, ATTENTION: 51, ORDERED: 1, FUTURE: 1 },
  customers: [{ code: 'C1', name: '客户一' }, { code: 'EMPTY', name: '空客户' }], version: 'verified' }
const props = { factoryId: 'huaxing', revision: 0, initialCustomer: '', initialSearch: '', canWork: () => false,
  canMark: () => true, actionBusy: false }

describe('factory schedule summary', () => {
  beforeEach(() => { read.mockReset() })

  it('keeps mark permission separate and emits the exact source', async () => {
    read.mockResolvedValue(result)
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    expect(view.text()).toContain('当前需处理 51')
    expect(view.find('input[type=checkbox]').exists()).toBe(false)
    await view.findAll('button').find(button => button.text() === '标记已下单')!.trigger('click')
    expect(view.emitted('mark')?.[0]?.[0]).toMatchObject({ batch_id: 'batch2', source_row: 17 })
    await view.findAll('button').find(button => button.text().includes('第 17 行'))!.trigger('click')
    expect(view.emitted('source')?.[0]).toEqual([{ batch_id: 'batch2', source_sheet: 'ITEM', source_row: 17 }])
    await view.findAll('button').find(button => button.text().includes('切回单份历史批次'))!.trigger('click')
    expect(view.emitted('history')).toHaveLength(1)
    view.unmount()
  })

  it('pins pagination to the current version, offers recovery, and shows a filtered empty set', async () => {
    read.mockResolvedValueOnce(result).mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, items: [], counts: { ALL: 0, ATTENTION: 0, ORDERED: 0, FUTURE: 0 } })
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    await view.get('[aria-label="汇总下一页"]').trigger('click')
    await flushPromises()
    expect(read.mock.calls[1]?.[0]).toMatchObject({ offset: 50, expected_version: 'verified' })
    expect(view.get('[role=alert]').text()).toContain('翻页期间已更新')
    await view.findAll('button').find(button => button.text() === '刷新并返回第一页')!.trigger('click')
    await flushPromises()
    expect(read.mock.calls[2]?.[0]).toMatchObject({ offset: 0, expected_version: '' })
    await view.get('select').setValue('EMPTY')
    await flushPromises()
    expect(read.mock.calls[3]?.[0]).toMatchObject({ customer_code: 'EMPTY', offset: 0 })
    expect(view.text()).toContain('当前筛选没有排期记录')
    view.unmount()
  })
})
