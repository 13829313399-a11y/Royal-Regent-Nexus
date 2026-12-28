import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { http } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import type { WarehouseDocument, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import SemiReceiptFlow from '../SemiReceiptFlow.vue'
import { differenceText } from '../semiOutsideImpact'

let wrapper: VueWrapper | undefined
const order = (id: string, production_no = 'FH-1') =>
  ({
    id,
    kind: 'TASK',
    business_date: '2026-08-01',
    data: {
      source_no: id,
      source_line: '1',
      quantity: '500',
      item_code: 'S1',
      item_name: '小熊',
      process_state: '待包装',
      unit: '件',
      production_no,
      purpose: '缝制',
      counterparty: '甲厂',
      semi_processor_id: 'partner-1',
      task_origin: 'EXTERNAL',
    },
  }) as WarehouseDocument
const src = {
  ...order('DS-43'),
  kind: 'PROCESS_RETURN',
  data: { ...order('DS-43').data, task_id: 'A', arrival_id: 'ARRIVE' },
} as WarehouseDocument
const preview = (id: string) => ({
  revision: 7,
  original_id: src.id,
  target_task_id: id,
  quantity: '500',
  unit: '件',
  before_rate: '2',
  rate: '2.30',
  before_amount: '1000.00',
  new_amount: '1150.00',
  billable_quantity: '500',
  impact: {
    previous: { paper: 'A', line: '1', planned: '500', before: '500', after: '0', due: '500', excess: '0' },
    target: { paper: id, line: '1', planned: '500', before: '0', after: '500', due: '0', excess: '0' },
    product: '小熊',
    item_code: 'S1',
    processor: '甲厂',
    issued: '300',
    on_hand: '200',
    before_billable: '500',
    movements: [
      { paper: 'LY-43', line: '02', kind: 'ISSUE', location: 'C01', quantity: '300', unit: '件', day: '2026-08-02' },
    ],
    balances: [{ location: 'B02', quantity: '200', unit: '件' }],
  },
})
const replacement = {
  statement_id: 'STATEMENT-1',
  paper: 'BILL-9500',
  version: 1,
  count: 2,
  held: 0,
  date_from: '2026-08-01',
  date_to: '2026-08-09',
  before: '9500.00',
  after: '9650.00',
  unchanged: '8500.00',
  supplier_total: '9650.00',
}
async function load(stale = false, replace = false, focus = false) {
  const supervisor = stale || replace
  const workspace: WarehouseOperationsWorkspace = {
    revision: 3,
    documents: [order('A'), order('B'), order('C'), order('Other', 'FH-2'), src],
    locations: [],
    stock: [],
    order_progress: [],
    permissions: { read: true, operate: true, correct: supervisor, master: supervisor, quality: false },
  }
  const approval = {
    id: 'REQ-43',
    stale,
    current_quantities: { issued: '301', on_hand: '199' },
    data: {
      ...preview('B'),
      ...(replace ? { replacement } : {}),
      scope: 'OUTSIDE',
      status: 'PENDING',
      source_no: 'DS-43',
      source_line: '1',
      allocations: [],
      reason: '改挂',
      evidence: '交接单',
    },
  }
  vi.spyOn(http, 'get').mockResolvedValue({
    data: {
      revision: 7,
      business_revision: 3,
      requests: focus ? [approval, { ...approval, id: 'REQ-44' }] : supervisor ? [approval] : [],
      deliveries: [],
    },
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: SemiReceiptFlow }] })
  await router.push(focus ? '/?review=REQ-43&review_lane=attributions' : '/')
  await router.isReady()
  const pinia = createPinia(),
    auth = useAuthStore(pinia)
  auth.currentUser = { id: 'reviewer' } as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated = true
  wrapper = mount(SemiReceiptFlow, {
    props: { mode: supervisor ? 'corrections' : 'history', workspace },
    global: { plugins: [router, pinia] },
    attachTo: document.body,
  })
  await flushPromises()
  if (!supervisor) {
    const flow = wrapper.vm as unknown as { openOutside(row: WarehouseDocument): void }
    flow.openOutside(src)
    await flushPromises()
  }
  return new DOMWrapper(document.body)
}
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

describe('委外原单整笔改挂', () => {
  it('从原单进入只看指定审批，退出后可核对同状态的其他申请', async () => {
    const body = await load(true, false, true)
    expect(body.findAll('article')).toHaveLength(1)
    expect(body.get('article').attributes('id')).toEqual('attribution-REQ-43')
    await body
      .findAll('button')
      .find((b) => b.text() === '查看全部审批')!
      .trigger('click')
    await flushPromises()
    expect(wrapper!.vm.$route.query).toEqual({ review_lane: 'attributions' })
    expect(body.findAll('article')).toHaveLength(2)
  })
  it('uses exact differences, keeps a zero rate visible and does not treat a missing price as zero', () => {
    expect(differenceText({ before_amount: '0.29', new_amount: '0.30' })).toBe('差额 +0.01 元')
    expect(differenceText({ before_amount: '3.40', new_amount: '0.00' })).toBe('差额 -3.40 元')
    expect(differenceText({ before_amount: '0', new_amount: '0.00' })).toBe('金额不变')
    expect(differenceText({ before_amount: '5' })).toBe('')
  })
  it('binds the verified target, date and journal revision, ignoring late responses after a switch', async () => {
    const body = await load()
    const post = vi.spyOn(http, 'post').mockRejectedValue({ response: { status: 422 } })
    const form = body.get('#f2-flow-form')
    const confirm = () => body.get<HTMLButtonElement>('button[form="f2-flow-form"]').element
    expect(form.find('option[value="Other"]').exists()).toBe(false)
    const business_date = form.get<HTMLInputElement>('input[type="date"]').element.value
    let resolvePrevious!: () => void
    const earlier = { data: { ...preview('B'), new_amount: '999.00', business_date } }
    vi.mocked(http.get)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolvePrevious = () => resolve(earlier)
          }),
      )
      .mockResolvedValueOnce({ data: { ...preview('C'), business_date } })
    await form.get('select').setValue('B')
    expect(confirm().disabled).toBe(true)
    await form.get('select').setValue('C')
    await flushPromises()
    resolvePrevious()
    await flushPromises()
    expect(http.get).toHaveBeenLastCalledWith(
      '/warehouse-operations/semi/receipt-flow/outside-check',
      expect.objectContaining({
        params: { factory_id: 'huakang-c', original_id: src.id, target_task_id: 'C', business_date },
      }),
    )
    expect(form.text()).not.toContain('999.00')
    for (const text of [
      '差额 +150.00 元',
      '净领用 300 件',
      '在库 200 件',
      'LY-43 / 02',
      'B02 · 200 件',
      '已收 500 → 0 件',
      '已收 0 → 500 件',
    ])
      expect(form.text()).toContain(text)
    await form.get('input[maxlength="128"]').setValue('外发单第二行')
    await form.get('textarea').setValue('原委外选错')
    expect(confirm().disabled).toBe(true)
    await form.get('input[type=checkbox]').setValue(true)
    expect(confirm().disabled).toBe(false)
    vi.mocked(http.get).mockResolvedValueOnce({ data: { ...preview('C'), business_date: '2026-08-11', revision: 8 } })
    await form.get('input[type="date"]').setValue('2026-08-11')
    await flushPromises()
    expect(confirm().disabled).toBe(true)
    expect(form.find('input[type=checkbox]').exists()).toBe(false)
    expect(body.text()).toContain('重新读取原单')
    await form.trigger('submit')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
  })
  it.each([
    { held_excess: '20.00', resolved_excess: undefined, message: '20.00 元继续暂挂' },
    { held_excess: undefined, resolved_excess: '20.00', message: '20.00 元已解除暂挂' },
  ])('keeps an unaffected supplier overclaim separate from revised payable: $message', async (state) => {
    const body = await load()
    const form = body.get('#f2-flow-form')
    const business_date = form.get<HTMLInputElement>('input[type=date]').element.value
    vi.mocked(http.get).mockResolvedValueOnce({
      data: {
        ...preview('B'),
        business_date,
        replacement: {
          ...replacement,
          supplier_total: '9670.00',
          held_excess: state.held_excess,
          resolved_excess: state.resolved_excess,
        },
      },
    })
    await form.get('select').setValue('B')
    await flushPromises()
    expect(form.text()).toContain('整单应付 9500.00 → 9650.00 元')
    expect(form.text()).toContain('改后厂方总额 9670.00 元')
    expect(form.text()).toContain(state.message)
    expect(form.get<HTMLInputElement>('input[inputmode=decimal]').element.value).toBe('')
  })
  it('compares the real revised supplier total and submits only the current statement and entered total', async () => {
    const body = await load()
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { id: 'REQ-NEW', data: { status: 'PENDING' } } })
    const form = body.get('#f2-flow-form')
    const business_date = form.get<HTMLInputElement>('input[type=date]').element.value
    vi.mocked(http.get).mockResolvedValueOnce({ data: { ...preview('B'), business_date, replacement } })
    await form.get('select').setValue('B')
    await flushPromises()
    expect(form.text()).toContain('整单应付 9500.00 → 9650.00 元')
    expect(form.text()).toContain('其余已核定 8500.00 元沿用')
    const total = form.get<HTMLInputElement>('input[inputmode=decimal]')
    expect(total.element.value).toBe('')
    await total.setValue('9650.01')
    await form.get('input[maxlength="128"]').setValue('厂方更正单第一行')
    await form.get('textarea').setValue('委外错单')
    await form.get('input[type=checkbox]').setValue(true)
    expect(form.text()).toContain('总额不符')
    await form.trigger('submit')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    await total.setValue('9650')
    const verify = form.get<HTMLInputElement>('input[type=checkbox]')
    expect(verify.element.checked).toBe(false)
    await verify.setValue(true)
    await form.trigger('submit')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/warehouse-operations/semi/receipt-flow/outside-attribution',
      expect.objectContaining({
        replace_statement_id: 'STATEMENT-1',
        supplier_total: '9650',
        original_id: 'DS-43',
        target_task_id: 'B',
      }),
    )
    expect(post.mock.calls[0]![1]).not.toHaveProperty('rate')
    expect(post.mock.calls[0]![1]).not.toHaveProperty('unsettled_unpaid')
  })
  it('requires finance verification only to approve a whole replacement, never to reject it', async () => {
    const body = await load(false, true)
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { id: 'DEC' } })
    await body
      .findAll('button')
      .find((b) => b.text() === '驳回')!
      .trigger('click')
    await flushPromises()
    expect(body.get('#f2-flow-form').text()).not.toContain('财务核实依据')
    await body
      .findAll('button')
      .find((b) => b.text() === '返回原单')!
      .trigger('click')
    await flushPromises()
    await body
      .findAll('button')
      .find((b) => b.text() === '审批确认')!
      .trigger('click')
    await flushPromises()
    const form = body.get('#f2-flow-form')
    expect(form.text()).toContain('未付款、未结账')
    await form.get('textarea').setValue('核实无误')
    await form.trigger('submit')
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    await form.get('input[maxlength="128"]').setValue('财务经办 12 日核实')
    await form.get('input[type=checkbox]').setValue(true)
    const submit = body.get<HTMLButtonElement>('button[form="f2-flow-form"]')
    expect(submit.text()).toBe('批准并替换整张账单')
    expect(submit.element.disabled).toBe(false)
    await form.trigger('submit')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/warehouse-operations/semi/receipt-flow/decision',
      expect.objectContaining({
        original_id: 'REQ-43',
        approve: true,
        unsettled_unpaid: true,
        finance_basis: '财务经办 12 日核实',
      }),
    )
  })
  it('keeps a stale physical snapshot available for rejection, never approval', async () => {
    const body = await load(true)
    expect(body.text()).toContain('差额 +150.00 元')
    expect(body.text()).toContain('请驳回后重新核对')
    expect(body.text()).toContain('最新净领用 300 → 301 件 · 在库 200 → 199 件')
    const buttons = body.findAll('button')
    expect(buttons.some((b) => b.text() === '审批确认')).toBe(false)
    await buttons.find((b) => b.text() === '驳回')!.trigger('click')
    await flushPromises()
    expect(body.get('#f2-flow-form').text()).toContain('驳回原因')
  })
})
