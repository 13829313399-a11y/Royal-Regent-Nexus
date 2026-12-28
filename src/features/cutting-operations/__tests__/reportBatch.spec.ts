import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import type { ReportBatch } from '../batchReportingApi'
import type { BatchKind } from '../workbenchTasks'
import type { TaskRow, WorkOrder } from '../workspaceApi'
import CuttingReportBatch from '../CuttingReportBatch.vue'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() } }))
const day = '2025-10-05'
const task: TaskRow = {
  customer: '客户甲', item_no: 'A1', order_no: 'PO1', line_id: 'l1', task_id: 't1', task_name: '任务甲',
  version: 12, plan_version: 11, settlement_version: 7, execution: 'internal', resource_name: '一组',
  actual_supply: '2025-10-10', actual_review_pending: false, reported_sets: 25, completed: 25, handed: 10,
  target_sets: 100, planned: 20, mode: 'sets', reported: false, has_fact: false, historical: false,
  day_completed: 0, day_handed: 0, returned: 0, accepted: 0, reasons: [],
}
const second: TaskRow = { ...task, task_id: 't2', task_name: '任务乙', planned: 30, mode: null }
const first: WorkOrder = {
  customer: '客户乙', item_no: 'A2', order_no: 'PO2', product_name: '新款', line_id: 'l2', version: 8,
  target_sets: 100, has_bom: true, needs_receipt: false, reconciliation: false, scheduled: false,
  stale: false, started_on: null, completed: 0, task_rows: [],
}
const url = '/cutting-operations/report-batches'
const submit = vi.mocked(http.post)
let wrapper: VueWrapper
function open(kind: BatchKind, rows: Array<TaskRow | WorkOrder>, execution = '') {
  wrapper = mount(CuttingReportBatch, { props: { kind, rows, day, execution }, attachTo: document.body })
}
async function click(text: string) {
  const target = wrapper.findAll('button').find(b => b.text() === text)
  if (!target) throw Error('Missing ' + text)
  await target.trigger('click')
  await flushPromises()
}
const all = () => wrapper.get('[aria-label="全选任务"]').setValue(true)
const quantity = (index = 0) => wrapper.findAll<HTMLInputElement>('input[name=sets]')[index]!
const payload = () => submit.mock.calls[0]![1] as ReportBatch
beforeEach(() => {
  vi.resetAllMocks()
  submit.mockResolvedValue({ data: { count: 2 } })
})
afterEach(() => {
  wrapper.unmount()
  vi.restoreAllMocks()
})

describe('cutting batch reports and handovers', () => {
  it('prevents blank reports and fills only selected blank plan rows, preserving explicit zero', async () => {
    open('daily', [task, second, { ...task, task_id: 't3', planned: 0 }])
    expect(wrapper.get<HTMLInputElement>('[aria-label="全选任务"]').element.checked).toBe(false)
    await quantity().setValue('0')
    await wrapper.findAll('input[type=checkbox]')[2]!.setValue(true)
    await click('确认提交报产')
    expect(submit).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(quantity(1).element)
    await click('按计划填入空项')
    expect(quantity().element.value).toBe('0')
    expect(quantity(1).element.value).toBe('30')
    expect(quantity(2).element.value).toBe('')
    await wrapper.findAll('input[name=rejected]')[1]!.setValue('1')
    await wrapper.findAll('input[name=scrap]')[1]!.setValue('2')
    await click('确认提交报产')
    expect(submit).toHaveBeenCalledWith(url, expect.objectContaining({ factory_id: 'huakang-c', kind: 'daily' }))
    const body = payload()
    expect(body.rows).toHaveLength(2)
    expect(body.rows[0]).toMatchObject({ line_id: 'l1', expected_version: 12, entry: { sets: 0, task_id: 't1', day } })
    expect(body.rows[1]).toMatchObject({ line_id: 'l1', expected_version: 12, entry: {
      task_id: 't2', mode: 'sets', sets: 30, rejected: 1, scrap: 2, exception_reason: '', plan_version: 11,
    } })
    expect(body.rows[0]!.document_id).not.toBe(body.rows[1]!.document_id)
    expect(wrapper.emitted('handled')).toEqual([[2]])
  })
  it('requires actual first output and binds only an active matching resource, applying notes only to exceptions', async () => {
    const resource = { id: 'r1', factory_id: 'huakang-c', version: 3, status: 'active', kind: 'resource',
      data: { name: '一组', execution: 'internal' } }
    vi.mocked(http.get).mockResolvedValueOnce({ data: { data: [
      { ...resource, factory_id: 'huakang-d' }, { ...resource, status: 'inactive' },
      { ...resource, data: { name: '二组', execution: 'outsourced' } },
    ], page_size: 3, total: 4 } }).mockResolvedValueOnce({ data: { data: [resource], page_size: 3, total: 4 } })
    open('daily', [first, task], 'internal')
    await flushPromises()
    await all()
    expect(wrapper.findAll('select option')).toHaveLength(2)
    await quantity().setValue('0')
    await click('确认提交报产')
    expect(wrapper.text()).toContain('首次开工请填写实际产量')
    await quantity().setValue('8')
    await quantity(1).setValue('1')
    await click('确认提交报产')
    expect(submit).not.toHaveBeenCalled()
    await wrapper.get('input[id$="-note"]').setValue('现场已核实')
    await click('确认提交报产')
    expect(payload().rows[0]).toMatchObject({
      line_id: 'l2', expected_version: 8, initial_resource: { id: 'r1', version: 3 },
      entry: { plan_version: 8, sets: 8, exception_reason: '现场已核实' },
    })
    expect(payload().rows[1]!.entry.exception_reason).toBe('')
    expect(payload().rows[1]).not.toHaveProperty('initial_resource')
  })
  it('detects cumulative excess using full reported sets, keeps rejected input and permits correction', async () => {
    submit.mockRejectedValueOnce({ response: { status: 422, data: { detail: '第 1 行 · 数量有误' } } })
    open('daily', [{ ...task, reported_sets: 90 }])
    await quantity().setValue('11')
    expect(wrapper.text()).toContain('超目标 1 套')
    await wrapper.get('input[id$="-note"]').setValue('已核对超产')
    await click('确认提交报产')
    expect(wrapper.text()).toContain('PO1 · 第 1 行 · 数量有误')
    expect(document.activeElement).toBe(quantity().element)
    expect(quantity().element.value).toBe('11')
    await quantity().setValue('10')
    await click('确认提交报产')
    expect(submit.mock.calls[1]![1]).toMatchObject({ rows: [{ entry: { sets: 10, exception_reason: '' } }] })
  })
  it('defaults to unhanded balances, omits manual evidence and uses frozen versions even for historical parts', async () => {
    open('handover', [task, { ...second, mode: 'parts', historical: true, unhanded: 6 }])
    await all()
    expect(quantity().element.value).toBe('15')
    expect(quantity(1).element.value).toBe('6')
    expect(wrapper.find('input[id$="-receiver"]').exists()).toBe(false)
    await quantity().setValue('16')
    await click('确认交接')
    expect(submit).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('1 至 15 套')
    await quantity().setValue('9')
    await click('确认交接')
    expect(payload().rows[0]!.entry).toMatchObject({ kind: 'handover', plan_version: 7, evidence: '', sets: 9 })
    expect(payload().rows[1]!.entry).toMatchObject({ mode: 'parts', plan_version: 7, evidence: '', sets: 6 })
  })
  it('requires a reason only on a marked handover row and isolates it from the other rows', async () => {
    open('handover', [task, second])
    await all()
    await wrapper.get('input[name=handover_exception]').setValue(true)
    await click('确认交接')
    expect(submit).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请填写异常原因')
    await wrapper.get('input[name=exception_reason]').setValue(' 外包装破损 ')
    await click('确认交接')
    expect(payload().rows[0]!.entry).toMatchObject({ handover_exception: true, exception_reason: '外包装破损' })
    expect(payload().rows[1]!.entry.exception_reason).toBe('')
    expect(payload().rows[1]!.entry.handover_exception).toBeUndefined()
  })
  it('keeps an uncertain batch immutable through retries and confirms the original submission once', async () => {
    submit.mockRejectedValueOnce(new Error('timeout'))
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce({ data: { state: 'committed', result: { count: 1 } } })
    open('daily', [task])
    await quantity().setValue('7')
    await click('确认提交报产')
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('dismiss')).toBeUndefined()
    await click('重试原批次')
    expect(submit.mock.calls[1]![1]).toEqual(payload())
    await click('核对结果并停止未执行操作')
    expect(submit).toHaveBeenLastCalledWith(url + '/recover', { command: payload() })
    expect(wrapper.emitted('handled')).toEqual([[1]])
  })
  it('preserves input when the original operation is confirmed abandoned', async () => {
    submit.mockRejectedValueOnce({ response: { status: 503 } }).mockResolvedValueOnce({ data: { state: 'abandoned' } })
    open('daily', [task])
    await quantity().setValue('7')
    await click('确认提交报产')
    await click('核对结果并停止未执行操作')
    expect(wrapper.emitted('handled')).toBeUndefined()
    expect(quantity().element.value).toBe('7')
    await quantity().setValue('3')
    await click('确认提交报产')
    expect((submit.mock.calls[2]![1] as ReportBatch).operation_id).not.toBe(payload().operation_id)
  })
})
