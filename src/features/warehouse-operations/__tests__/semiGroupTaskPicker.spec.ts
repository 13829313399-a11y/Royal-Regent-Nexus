import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { flushPromises, DOMWrapper, mount, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory } from 'vue-router'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { http } from '@/lib/http'
import type { WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import SemiProcessingGroupDesk from '../SemiProcessingGroupDesk.vue'

let wrapper: VueWrapper | undefined
function workspace() {
  const documents = ['A', 'B', 'C', 'D'].flatMap((id, index) => {
    const party = id === 'C' ? 'P2' : 'P1'
    const data = {
      counterparty: party,
      semi_processor_id: party,
      item_name: '成品套',
      item_code: 'MT-02',
      task_origin: 'EXTERNAL',
      source_no: 'WW-' + id,
      source_line: '1',
      quantity: id === 'A' ? '8' : '5',
      unit: '只',
      production_no: 'SC-1',
      due_date: '2026-08-30',
    }
    const plan = {
      id,
      kind: 'TASK',
      sequence: index * 2 + 1,
      data,
      business_date: '2026-08-03',
      pending_output_quantity: data.quantity,
    }
    const send = {
      id: 'FH-' + id,
      kind: 'PROCESS_SEND',
      sequence: index * 2 + 2,
      business_date: '2026-08-04',
      data: { ...data, task_id: id, source_no: 'FH-' + id, quantity: id === 'A' ? '12' : '10', unit: '片' },
      input_pending_quantity: id === 'A' ? '12' : '10',
    }
    return id === 'D' ? [plan] : [plan, send]
  })
  return {
    revision: 12,
    documents,
    stock: [],
    locations: ['A04', 'A05'].map((id) => ({ id, status: 'ACTIVE', label: id })),
    permissions: { operate: true },
  } as unknown as WarehouseOperationsWorkspace
}
const post = () => vi.spyOn(http, 'post').mockResolvedValue({ data: { data: { rows: [{}, {}] } } })
async function setup(data = workspace()) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: SemiProcessingGroupDesk }],
  })
  await router.push('/')
  await router.isReady()
  const pinia = createPinia(),
    auth = useAuthStore(pinia)
  auth.currentUser = { id: 'r6-keeper' } as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated = true
  const vm = mount(SemiProcessingGroupDesk, {
    props: { workspace: data },
    global: { plugins: [router, pinia] },
    attachTo: document.body,
  })
  wrapper = vm
  await flushPromises()
  vm.vm.begin()
  await flushPromises()
  const body = new DOMWrapper(document.body)
  await body.get('#f3-processing-group input[type="date"]').setValue('2026-08-07')
  await body.get('#f3-processing-group .grid-pair input:not([type="date"])').setValue('TH-31')
  await body.get('#f3-processing-group select').setValue('P1')
  return body
}
beforeEach(() => sessionStorage.clear())
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
  sessionStorage.clear()
  vi.restoreAllMocks()
})
describe('同一张纸单勾选多个加工任务', () => {
  it('只出现同厂已发料的原单，按勾选顺序填写，逐笔限制耗用，普通点收一次入账', async () => {
    const saved = post(),
      body = await setup()
    expect(body.find('[aria-label^="选择原单 WW-C"]').exists()).toBe(false)
    expect(body.find('[aria-label^="选择原单 WW-D"]').exists()).toBe(false)
    for (const id of ['B', 'A']) await body.get('[aria-label="选择原单 WW-' + id + ' / 1"]').setValue(true)
    for (const [i, n, used, loc] of [
      ['1', '3', '6', 'A05'],
      ['2', '6', '13', 'A04'],
    ] as const) {
      await body.get('[aria-label="第 ' + i + ' 行实际点收"]').setValue(n)
      await body.get('[aria-label="第 ' + i + ' 行实耗"]').setValue(used)
      await body.get('[aria-label="第 ' + i + ' 行入库仓位"]').setValue(loc)
    }
    expect(body.text()).toContain('第 2 行：原发累计核销超量')
    await body.get('#f3-processing-group').trigger('submit')
    expect(saved).not.toHaveBeenCalled()
    await body.get('[aria-label="第 2 行实耗"]').setValue('9')
    await body.get('#f3-processing-group').trigger('submit')
    await flushPromises()
    expect(saved).toHaveBeenCalledTimes(1)
    expect(saved.mock.calls[0]![1]).toMatchObject({
      paper: 'TH-31',
      processor_id: 'P1',
      rows: [
        {
          task_id: 'B',
          location_id: 'A05',
          source_line: '1',
          point_no: 'TH-31',
          point_line: '1',
          arrived_quantity: '3',
          point_quantity: '3',
          allocations: [{ send_id: 'FH-B', consumed_quantity: '6', output_quantity: '3' }],
        },
        {
          task_id: 'A',
          location_id: 'A04',
          source_line: '2',
          point_no: 'TH-31',
          point_line: '2',
          arrived_quantity: '6',
          point_quantity: '6',
          allocations: [{ send_id: 'FH-A', consumed_quantity: '9', output_quantity: '6' }],
        },
      ],
    })
  })
  it('同任务有多次原发，仓管指定本次只用一笔后带出全部产出，已核清的旧发不重扣', async () => {
    const saved = post(),
      data = workspace()
    const first = data.documents.find((s) => s.id === 'FH-A')!
    data.documents.push({
      ...first,
      id: 'FH-OLD',
      data: { ...first.data, source_no: 'FL-1201' },
      input_pending_quantity: '0',
      consumed_quantity: '12',
    })
    const body = await setup(data)
    await body.get('[aria-label="选择原单 WW-A / 1"]').setValue(true)
    await body.get('[aria-label="第 1 行实际点收"]').setValue('3')
    await body.get('[aria-label="第 1 行入库仓位"]').setValue('A04')
    const form = body.get('#f3-processing-group')
    const consumed = form.get<HTMLInputElement>('[aria-label="第 1 行原发核销量1"]')
    expect(consumed.element.value).toBe('')
    await consumed.setValue('6')
    expect(form.get('[aria-label="第 1 行只用原发2"]').attributes('disabled')).toBeDefined()
    await form.get('[aria-label="第 1 行只用原发1"]').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(consumed.element)
    const output = form.get<HTMLInputElement>('[aria-label="第 1 行原发产出分配1"]')
    expect(output.element.readOnly).toBe(true)
    expect(output.element.value).toBe('3')
    await body.get('[aria-label="第 1 行实际点收"]').setValue('4')
    expect(output.element.value).toBe('4')
    expect(form.find('[aria-label="核对差异及原发分配"]').exists()).toBe(false)
    await form.trigger('submit')
    await flushPromises()
    expect(saved.mock.calls[0]![1]).toMatchObject({
      rows: [
        {
          task_id: 'A',
          point_quantity: '4',
          allocations: [{ send_id: 'FH-A', consumed_quantity: '6', output_quantity: '4' }],
        },
      ],
    })
    expect(JSON.stringify(saved.mock.calls[0]![1])).not.toContain('onlySend')
  })

  it('包装实数带出点收量，测算重分配必须保留手填退出路径', async () => {
    const data = workspace()
    const first = data.documents.find((s) => s.id === 'FH-A')!
    data.documents.push({ ...first, id: 'FH-A2', data: { ...first.data, source_no: 'FL-2' } })
    const body = await setup(data)
    const form = body.get('#f3-processing-group')
    await form.get('[aria-label="选择原单 WW-A / 1"]').setValue(true)
    const packs = form.get('[aria-label="箱袋明细（选填）"]')
    expect(packs.element.closest('details')).toBeNull()
    const fields = packs.findAll('input')
    await fields[0]!.setValue('2')
    await fields[1]!.setValue('3')
    expect(form.get<HTMLInputElement>('[aria-label="第 1 行实际点收"]').element.value).toBe('6')
    const consumed = form.get<HTMLInputElement>('[aria-label="第 1 行原发核销量1"]')
    await consumed.setValue('4')
    await form.get('.group-suggest input').setValue('10')
    const suggest = form.get('.group-suggest button')
    await suggest.trigger('click')
    await flushPromises()
    await body
      .get('[role="alertdialog"]')
      .findAll('button')
      .find((b) => b.text() === '保留已填分配')!
      .trigger('click')
    await flushPromises()
    expect(consumed.element.value).toBe('4')
    await suggest.trigger('click')
    await flushPromises()
    await body
      .get('[role="alertdialog"]')
      .findAll('button')
      .find((b) => b.text() === '替换本行分配')!
      .trigger('click')
    await flushPromises()
    expect(consumed.element.value).toBe('5')
    expect(form.get<HTMLInputElement>('[aria-label="第 1 行原发核销量2"]').element.value).toBe('5')
    expect(form.get<HTMLInputElement>('[aria-label="第 1 行原发产出分配2"]').element.value).toBe('3')
    expect(form.get<HTMLInputElement>('[aria-label="核对差异及原发分配"]').element.checked).toBe(false)
  })
  it('改回多笔分摊保留手填耗用，核实分摊后才能提交，改数后取消确认', async () => {
    const saved = post(),
      data = workspace()
    const first = data.documents.find((s) => s.id === 'FH-A')!
    data.documents.push({ ...first, id: 'FH-A2', data: { ...first.data, source_no: 'FL-2' } })
    const form = (await setup(data)).get('#f3-processing-group')
    await form.get('[aria-label="选择原单 WW-A / 1"]').setValue(true)
    await form.get('[aria-label="第 1 行实际点收"]').setValue('4')
    await form.get('[aria-label="第 1 行入库仓位"]').setValue('A04')
    await form.get('[aria-label="第 1 行只用原发1"]').trigger('click')
    await form.get('[aria-label="第 1 行原发核销量1"]').setValue('3')
    await form.get('[aria-label="第 1 行改为多笔分配"]').trigger('click')
    expect(form.get<HTMLInputElement>('[aria-label="第 1 行原发核销量1"]').element.value).toBe('3')
    await form.get('[aria-label="第 1 行原发核销量2"]').setValue('3')
    await form.get('[aria-label="第 1 行原发产出分配1"]').setValue('2')
    await form.get('[aria-label="第 1 行原发产出分配2"]').setValue('2')
    await form.trigger('submit')
    expect(saved).not.toHaveBeenCalled()
    const confirmation = form.get<HTMLInputElement>('input[aria-label="核对差异及原发分配"]')
    await confirmation.setValue(true)
    await form.get('[aria-label="第 1 行原发核销量2"]').setValue('4')
    expect(confirmation.element.checked).toBe(false)
    await confirmation.setValue(true)
    await form.trigger('submit')
    await flushPromises()
    expect(saved.mock.calls[0]![1]).toMatchObject({
      rows: [
        {
          allocations: [
            { send_id: 'FH-A', consumed_quantity: '3', output_quantity: '2' },
            { send_id: 'FH-A2', consumed_quantity: '4', output_quantity: '2' },
          ],
        },
      ],
    })
  })

  it('原到厂单分次点收时换了送货单，旧点收凭证不能带到新单', async () => {
    const saved = post(),
      data = workspace()
    const task = data.documents.find((t) => t.id === 'A')!
    data.documents.push({
      ...task,
      id: 'arrive-A',
      kind: 'PROCESS_ARRIVAL',
      received_quantity: '2',
      data: { ...task.data, task_id: 'A', quantity: '5', source_no: 'TH-31' },
    })
    const body = await setup(data)
    await body.get('[aria-label="选择原单 WW-A / 1"]').setValue(true)
    await body.get('[aria-label="第 1 行实际点收"]').setValue('3')
    await body.get('[aria-label="第 1 行实耗"]').setValue('4')
    await body.get('[aria-label="第 1 行入库仓位"]').setValue('A04')
    const proof = body.findAll('label').find((l) => l.text() === '实际点收凭证')!
    await proof.get('input').setValue('DS-31')
    await body.get('#f3-processing-group .grid-pair input:not([type="date"])').setValue('TH-32')
    expect(body.text()).toContain('已清除上张单的点收凭证')
    await body.get('#f3-processing-group').trigger('submit')
    await flushPromises()
    expect(saved.mock.calls[0]![1]).toMatchObject({
      paper: 'TH-32',
      rows: [
        {
          arrival_id: '',
          task_id: 'A',
          point_no: 'TH-32',
          point_line: '1',
          arrived_quantity: '3',
          point_quantity: '3',
        },
      ],
    })
  })
  it('取消移除保留原数据，改选其他原单必须确认并清除旧数量和仓位', async () => {
    const body = await setup()
    await body.get('[aria-label="选择原单 WW-A / 1"]').setValue(true)
    await body.get('[aria-label="第 1 行实际点收"]').setValue('6')
    await body.get('[aria-label="第 1 行实耗"]').setValue('9')
    await body.get('[aria-label="第 1 行入库仓位"]').setValue('A04')
    await body.get('[aria-label="选择原单 WW-A / 1"]').setValue(false)
    await flushPromises()
    await body
      .get('[role="alertdialog"]')
      .findAll('button')
      .find((b) => b.text() === '保留明细')!
      .trigger('click')
    await flushPromises()
    expect(body.get<HTMLInputElement>('[aria-label="第 1 行实际点收"]').element.value).toBe('6')
    expect(body.get<HTMLInputElement>('[aria-label="选择原单 WW-A / 1"]').element.checked).toBe(true)
    await body.get('[aria-label="第 1 行原加工任务"]').setValue('B')
    await flushPromises()
    await body
      .get('[role="alertdialog"]')
      .findAll('button')
      .find((b) => b.text() === '改选并清空本行')!
      .trigger('click')
    await flushPromises()
    for (const field of ['实际点收', '实耗', '入库仓位']) {
      expect(body.get<HTMLInputElement>('[aria-label="第 1 行' + field + '"]').element.value).toBe('')
    }
    expect(body.get<HTMLSelectElement>('[aria-label="第 1 行原加工任务"]').element.value).toBe('B')
  })
})
