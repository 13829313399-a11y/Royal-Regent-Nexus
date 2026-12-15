import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CartonHuakangBScheduleDialog from '../CartonHuakangBScheduleDialog.vue'

const download = vi.hoisted(() => vi.fn())
const list = vi.hoisted(() => vi.fn())
vi.mock('@/api/cartonHuakangBSchedule', () => ({ listHuakangBEvidence: list, exportHuakangBHeyuan: download }))

it('shows every matched customer when switching from a filtered receipt to a resolved one', async () => {
  const matched = { source_customer: 'AA', customer_name: '客户甲', state: 'MAPPED', active_count: 1, history_count: 0 }
  const open = { ...matched, source_customer: '简称', state: 'UNMATCHED', customer_name: '', source_rows: [5], history_rows: [] }
  const base = { as_of_date: '2026-12-03', filename: '排期.xlsx', active_count: 2, history_count: 0, customer_count: 1 }
  list.mockResolvedValue([
    { ...base, record_id: 'old', unresolved_count: 1, mapping: [matched, open] },
    { ...base, record_id: 'new', unresolved_count: 0, mapping: [matched], batches: [{}],
      ledger: { created: 1, updated: 0, unchanged: 0 } },
  ])
  const wrapper = mount(CartonHuakangBScheduleDialog, {
    props: { origin: 'business' },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot/><slot name="footer"/></div>' } } },
  })
  await wrapper.findAll('button').find(b => b.text() === '查看我的导入记录')!.trigger('click')
  await flushPromises()
  const select = wrapper.get('select[aria-label="我的导入记录"]')
  await select.setValue('old')
  await wrapper.get('input[type="checkbox"]').setValue(true)
  expect(wrapper.text()).not.toContain('客户甲')
  await select.setValue('new')
  expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('客户甲')
  expect(wrapper.text()).toContain('纸箱仓已收到 1 个客户批次')
  wrapper.unmount()
})

it('exports the original from a read-only business account without a version date or confirmation', async () => {
  const wrapper = mount(CartonHuakangBScheduleDialog, {
    props: { origin: 'business', readOnly: true },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot/><slot name="footer"/></div>' } } },
  })
  const file = new File(['native'], 'Justplay.xlsx')
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: [file] })
  await input.trigger('change')
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(download).toHaveBeenCalledWith(file, expect.any(AbortSignal))
  expect(wrapper.text()).toContain('本次下载未写入台账或纸箱仓')
  expect(wrapper.find('input[type=date]').exists()).toBe(false)
  expect(wrapper.find('button[type=submit]').exists()).toBe(false)
  expect(wrapper.emitted('imported')).toBeUndefined()
  wrapper.unmount()
})
