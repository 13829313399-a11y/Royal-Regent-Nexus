import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import Correction from '../CartonScheduleCorrection.vue'

const post = vi.hoisted(() => vi.fn())
vi.mock('@/lib/http', () => ({ http: { post }, getApiErrorMessage: () => '原排期已变，请刷新' }))
beforeEach(() => { post.mockReset().mockResolvedValue({}) })
const render = (correction: ScheduleSummaryRow['correction'] = {}) => mount(Correction, {
  props: { row: { factory_id: 'huaxing', batch_id: 'W1', source_sheet: 'ITEM', source_row: 8,
    contract_no: 'EDIT', quantity: 408, correction } as ScheduleSummaryRow },
  global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot /><slot name="footer" /></div>' } } },
})
it('submits only the changed value, keeps the original on errors and allows a retry', async () => {
  const view = render()
  await view.get('button').trigger('click')
  expect(post).not.toHaveBeenCalled()
  await view.get('input[type=number]').setValue('410')
  await view.get('textarea').setValue('核实数量')
  post.mockRejectedValueOnce(new Error('stale'))
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('请刷新')
  expect(view.emitted('saved')).toBeUndefined()
  await view.get('button').trigger('click')
  await flushPromises()
  const payload = post.mock.calls[0]![1]
  expect(payload).toMatchObject({ factory_id: 'huaxing', batch_id: 'W1', action: 'REQUEST',
    quantity: 410, source_row: 8, source_sheet: 'ITEM', reason: '核实数量' })
  expect(payload).not.toHaveProperty('customer_due_date')
  expect(post.mock.calls[1]![1]).toEqual(payload)
  expect(view.emitted('saved')).toHaveLength(1)
})
it('shows only role-appropriate actions, with the recorded change frozen', async () => {
  const details = { request_id: 'Q1', changes: { quantity: 410 }, reason: '误录' }
  const own = render({ ...details, can_withdraw: true })
  expect(own.findAll('button').map(b => b.text())).toEqual(['撤回申请'])
  expect(own.find('input').exists()).toBe(false)
  const lead = render({ ...details, can_review: true, can_withdraw: true })
  expect(lead.findAll('button').map(b => b.text())).toEqual(['撤回申请', '退回申请', '确认更正'])
  const other = render({ ...details, can_review: true })
  expect(other.findAll('button').map(b => b.text())).toEqual(['退回申请', '确认更正'])
  expect(other.text()).toContain('410')
  await other.get('textarea').setValue('已核实原表')
  await other.findAll('button')[1]!.trigger('click')
  await flushPromises()
  expect(post.mock.calls[0]![1]).toMatchObject({ request_id:'Q1', action:'APPROVE' })
  expect(post.mock.calls[0]![1]).not.toHaveProperty('quantity')
  expect(render(details).find('button').exists()).toBe(false)
})
