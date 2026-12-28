import { beforeEach, afterEach, it, expect, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import SemiDamageDesk from '../SemiDamageDesk.vue'

const api = vi.hoisted(() => ({ view: vi.fn(), submit: vi.fn() }))
const user = vi.hoisted(() => ({ auth: undefined as any }))
vi.mock('@/api/semiFees', () => ({ semiFeesApi: api }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => user.auth }))

let wrapper: VueWrapper | undefined
const base = {
  revision: 4,
  tasks: [
    {
      id: 't1',
      kind: 'TASK',
      source_no: '外发单01',
      item_code: 'SKU01',
      processor: '甲厂',
      processor_id: 'p1',
      business_date: '2026-01-01',
      reversed: false,
    },
  ],
  rows: [{ id: 'back', kind: 'REWORK', task_id: 't1', source_no: '回仓01', business_date: '2026-01-02' }],
  incidents: [
    {
      id: 'i1',
      task_id: 't1',
      task_no: '外发单01',
      processor_id: 'p1',
      processor: '甲厂',
      status: 'PENDING',
      source_no: '损坏01',
      reason: '实际破损若干',
      actor_name: '登记人',
      updated: '2026-01-03',
    },
  ],
}
const start = async (supervisor = false, extra = {}, original = {}) => {
  user.auth = reactive({
    currentUser: { id: supervisor ? 's' : 'k' },
    authorizationVersion: 1,
    isConfirmingSession: false,
    can: (code: string) => supervisor || ['semi_operations:operate', 'semi_operations:read'].includes(code),
  })
  api.view.mockResolvedValue({
    ...base,
    permissions: { compare: true, maintain: supervisor, confirm: supervisor },
    ...original,
  })
  const pinia = createPinia()
  setActivePinia(pinia)
  wrapper = mount(SemiDamageDesk, {
    attachTo: document.body,
    props: { taskId: 't1', month: '2026-08', ...extra },
    global: { plugins: [pinia], stubs: { RouterLink: { template: '<a><slot/></a>' } } },
  })
  await flushPromises()
  return wrapper
}
function form() {
  return new DOMWrapper(document.body).get('#semi-damage-form')
}
beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
})
afterEach(() => {
  wrapper?.unmount()
  sessionStorage.clear()
})

it('pins the repair, processor and original and never asks the clerk for a payment', async () => {
  const w = await start(false, { repairId: 'back' })
  expect(api.view).toHaveBeenCalledWith(expect.objectContaining({ task_id: 't1' }), true)
  expect(w.text()).not.toContain('核实去向')
  await w
    .findAll('button')
    .find((b) => b.text() === '登记损坏')!
    .trigger('click')
  const f = form()
  expect(f.text()).toContain('外发单01 · 甲厂')
  expect(f.get('select').attributes('disabled')).toBeDefined()
  expect(f.find('input[inputmode=decimal]').exists()).toBe(false)
  await f.get('input[maxlength="128"]').setValue('损坏凭证02')
  await f.get('textarea').setValue('在厂实际损坏 5 只')
  await f.trigger('submit')
  await flushPromises()
  expect(api.submit).toHaveBeenCalledWith(
    expect.objectContaining({
      action: 'DAMAGE_REPORT',
      repair_id: 'back',
      task_id: 't1',
      processor_id: 'p1',
      source_no: '损坏凭证02',
      expected_revision: 4,
    }),
  )
  expect(api.submit.mock.calls[0]?.[0].amount).toBeUndefined()
})

it('keeps the original case fixed and requires an explicit non-cash agreement before offsetting', async () => {
  const w = await start(true)
  await w
    .findAll('button')
    .find((b) => b.text() === '核实去向')!
    .trigger('click')
  const f = form()
  expect(f.text()).toContain('损坏01')
  await f.get('select').setValue('DEDUCTION')
  await f.get('input[maxlength="128"]').setValue('抵扣01')
  await f.get('textarea').setValue('双方核实')
  await f.get('input[inputmode=decimal]').setValue('500')
  await f.trigger('submit')
  expect(api.submit).not.toHaveBeenCalled()
  await f.get('input[type=checkbox]').setValue(true)
  await f.trigger('submit')
  await flushPromises()
  expect(api.submit).toHaveBeenCalledOnce()
  expect(api.submit).toHaveBeenCalledWith(
    expect.objectContaining({
      action: 'DEDUCTION',
      target_id: 'i1',
      task_id: 't1',
      processor_id: 'p1',
      source_no: '抵扣01',
      amount: '500',
      deduction_disposition: 'AGREED_UNCOLLECTED',
    }),
  )
})

it('clears a previously entered deduction amount and confirmation when switching to physical goods', async () => {
  const w = await start(true)
  await w
    .findAll('button')
    .find((b) => b.text() === '核实去向')!
    .trigger('click')
  const f = form()
  await f.get('select').setValue('DEDUCTION')
  await f.get('input[inputmode=decimal]').setValue('500')
  await f.get('input[type=checkbox]').setValue(true)
  await f.get('select').setValue('REPLACEMENT')
  expect(f.find('input[inputmode=decimal]').exists()).toBe(false)
  await f.get('input[maxlength="128"]').setValue('赔料01')
  await f.get('textarea').setValue('按凭证到仓再收')
  await f.trigger('submit')
  await flushPromises()
  const payload = api.submit.mock.calls[0]?.[0]
  expect(payload).toMatchObject({
    action: 'DAMAGE_REVIEW',
    damage_outcome: 'REPLACEMENT',
    task_id: 't1',
    target_id: 'i1',
  })
  expect(payload.amount).toBeUndefined()
  expect(payload.deduction_disposition).toBeUndefined()
})

it('does not offer a self-review or register on an archived copy', async () => {
  const w = await start(true, {}, { incidents: [{ ...base.incidents[0], own_report: true }] })
  expect(w.text()).toContain('待其他主管核实')
  expect(w.text()).not.toContain('核实去向')
  await w.setProps({ taskId: undefined, archiveVersion: 'archived' })
  await flushPromises()
  expect(w.text()).not.toContain('登记损坏')
  expect(w.text()).not.toContain('核实去向')
  expect(api.submit).not.toHaveBeenCalled()
})
