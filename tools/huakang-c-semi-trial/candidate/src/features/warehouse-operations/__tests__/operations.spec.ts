import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { parseDate } from '@internationalized/date'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import Workspace from '../WarehouseOperationsWorkspace.vue'
import { documentProgress, remaining, sumQuantities } from '../operations'
import type { WarehouseDocument, WarehouseDocumentInput, WarehouseDomain, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'

const api = vi.hoisted(() => ({ workspace: vi.fn(), semiDocuments: vi.fn(), post: vi.fn(), recover: vi.fn(), bulkIssue: vi.fn(), cuttingReturnLimit: vi.fn() }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: api }))
let wrapper: VueWrapper | undefined
const empty = (): WarehouseOperationsWorkspace => ({ revision: 3, locations: ['A01', 'A02', 'B03'].map(code => ({ id: code, warehouse: '一仓', code, label: `一仓／${code}`, status: 'ACTIVE', revision: 1, category: 'FABRIC' })), stock: [], documents: [], permissions: { read: true, operate: true, quality: false, correct: false } })
async function open(section = 'inventory', view = 'pending-issues', data = empty(), warehouse: WarehouseDomain = 'fabric') {
  data.stock = data.stock.map(row => ({ location_id: row.location, location_verified: true, location_status: 'ACTIVE', ...row }))
  api.workspace.mockResolvedValue(data)
  api.semiDocuments.mockResolvedValue({ ...data, rows: data.documents, total: data.documents.length, page: 1, page_size: 50, actors: [], related: [] })
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: Workspace, props: { warehouse, section, view } },
    { path: '/modules/pmc-warehouse/fabric-warehouse/receipts', component: { template: '<div />' } },
  ] })
  await router.push('/'); await router.isReady()
  const pinia=createPinia(),auth=useAuthStore(pinia)
  auth.currentUser={id:'test-warehouse'} as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated=true
  wrapper = mount(Workspace, { props: { warehouse, section, view }, global: { plugins: [router,pinia] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
beforeEach(() => { vi.clearAllMocks() })
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks() })
async function fillRequest(body: DOMWrapper<Element>) {
  await wrapper!.findAll('button').find(button => button.text() === '登记领料申请')!.trigger('click')
  await body.get('[aria-label="来源单号"]').setValue('REQ-0001')
  await body.get('[aria-label="物料产品编码"]').setValue('00012')
  await body.get('[aria-label="名称规格"]').setValue('白色布')
  await body.get('[aria-label="原单位"]').setValue('码')
  await body.get('[aria-label="往来单位"]').setValue('车间一')
  await body.get('[aria-label="用途工序"]').setValue('生产领料')
  await body.get('[aria-label="本次数量"]').setValue('0.3')
}
describe('warehouse actual operations', () => {
  const subcontractSend = {id:'FB-send', kind:'ISSUE', sequence:1, business_date:'2026-01-01', actor_name:'仓管', occurred_at:'',
    data:{source_no:'发-1', item_name:'原布', quantity:'8', unit:'米', allocations:[],
      subcontract_order_id:'WW-order', subcontract_stage:'SEND'}} as WarehouseDocument
  it('routes the original subcontract send to its raw-return form and excludes historical subcontract returns from ordinary correction', async () => {
    const legacy = {...subcontractSend, kind:'RETURN', id:'FB-legacy', data:{...subcontractSend.data, source_no:'历史退-1',
      original_id:subcontractSend.id, subcontract_order_id:undefined, subcontract_stage:undefined}} as WarehouseDocument
    const body = await open('inventory','movements',{...empty(), documents:[subcontractSend,legacy],
      permissions:{...empty().permissions,correct:true}})
    const rows = wrapper!.findAll('tbody tr')
    const returned = rows.find(row=>row.text().includes('历史退-1'))!
    expect(returned.text()).toContain('委外原料退回')
    expect(returned.findAll('button').map(b=>b.text())).toEqual(['详情'])
    const send = rows.find(row=>row.text().includes('发-1'))!
    await send.findAll('button').find(b=>b.text()==='委外原料退回')!.trigger('click')
    await flushPromises()
    expect(wrapper!.vm.$router.currentRoute.value.query).toEqual({factory:'huakang-c',view:'subcontract',subcontract_id:'WW-order',raw_return_from:'FB-send'})
    expect(body.find('form[role=dialog]').exists()).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
  it('filters rework as a separate movement, shows details, and excludes it from the issue export', async () => {
    const rework = {...subcontractSend, kind:'SUB_REWORK', id:'FB-rework', data:{...subcontractSend.data,
      subcontract_stage:'REWORK', source_no:'退修-1', counterparty:'原加工厂', reason:'起皱'}} as WarehouseDocument
    const body = await open('inventory','movements',{...empty(), documents:[subcontractSend,rework]})
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('SUB_REWORK')
    await flushPromises()
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    const row = wrapper!.get('tbody tr')
    expect(row.text()).toContain('委外退厂返工')
    expect(row.findAll('button').map(button => button.text())).toEqual(['详情'])
    expect(wrapper!.findAll('button').find(button => button.text() === '导出领用记录')!.attributes()).toHaveProperty('disabled')
    await row.get('button').trigger('click')
    const detail = body.get('[role=dialog]')
    expect(detail.text()).toContain('委外退厂返工详情')
    expect(detail.text()).toContain('退修原因起皱')
    expect(detail.text()).toContain('加工厂原加工厂')
  })
  const semiRelease = {
    id: 'REL-1', kind: 'SEMI_RELEASE', sequence: 1, business_date: '2026-11-01', actor_name: '仓管', occurred_at: '',
    data: { item_code: 'TEST-01', item_name: '测试车衣', process_state: '车缝完成', production_no: 'JP-TEST',
      part: '头', label_code: '2606HK', source_no: 'PLAN-1', source_line: '2', unit: '件', quantity: '100', allocations: [] },
  } as WarehouseDocument
  const semiProgress = { release_id: semiRelease.id, received: '80', pending_receipt: '20', extra_received: '0', stock: [],
    processing: [], packaging: [], document_ids: [] }

  it('applies the shared date range to semi handoff records without posting', async () => {
    const first = { ...semiRelease, id: 'PACK-1', kind: 'PACK_SEND', business_date: '2026-10-31', data: { ...semiRelease.data, source_no: '交接原单一' } } as WarehouseDocument
    const second = { ...first, id: 'PACK-2', business_date: '2026-11-01', data: { ...first.data, source_no: '交接原单二' } }
    await open('inventory', 'packaging', { ...empty(), documents: [first, second] }, 'semi')
    const calendar = wrapper!.getComponent(DateRangeFilter)
    calendar.vm.$emit('update:modelValue', { start: parseDate('2026-11-01'), end: parseDate('2026-11-01') })
    await flushPromises()
    expect(wrapper!.get('article').text()).toContain('交接原单二')
    expect(wrapper!.get('article').text()).not.toContain('交接原单一')
    calendar.vm.$emit('update:modelValue', { start: undefined, end: undefined })
    await flushPromises()
    expect(wrapper!.findAll('article')).toHaveLength(2)
    expect(api.post).not.toHaveBeenCalled()
  })

  it('opens linked semi receipt with the correct release line and separate physical evidence', async () => {
    api.post.mockResolvedValueOnce({ id: 'RECEIPT-1' })
    const body = await open('receipts', 'pending', { ...empty(), documents: [semiRelease], order_progress: [semiProgress] }, 'semi')
    expect(api.workspace).toHaveBeenCalledWith('semi', false, true)
    await wrapper!.get('[aria-label="搜索放产明细"]').setValue('JP-TEST 2606HK')
    expect(wrapper!.get('article').text()).toContain('待收 20 件')
    const selectFilter = async (label: string) => {
      await wrapper!.findAll('[aria-label="放产实收进度"] button').find(button => button.text().startsWith(label))!.trigger('click')
      await flushPromises()
    }
    await selectFilter('实收超计划')
    expect(wrapper!.get('[role="status"]').text()).toContain('当前「实收超计划」中无匹配')
    await selectFilter('待收货')
    await wrapper!.findAll('button').find(button => button.text() === '查看进度')!.trigger('click')
    await flushPromises()
    const trace = body.get('[role="dialog"]')
    expect(trace.text()).toContain('PLAN-1 / 2')
    await trace.findAll('button').find(button => button.text() === '登记实收')!.trigger('click')
    await flushPromises()
    const form = body.get('form[role="dialog"]')
    expect(form.get('[aria-label="已关联放产明细"]').text()).toContain('JP-TEST · 头 · 2606HK')
    expect(form.find('[aria-label="物料产品编码"]').exists()).toBe(false)
    await form.get('[aria-label="来源单号"]').setValue('DEL-1')
    await form.get('[aria-label="往来单位"]').setValue('车间甲')
    await form.get('[aria-label="目标仓位"]').setValue('一仓／A02')
    await form.get('[aria-label="本次数量"]').setValue('20')
    await form.trigger('submit')
    await flushPromises()
    expect(api.post).toHaveBeenCalledWith('semi', expect.objectContaining({ kind: 'RECEIPT', release_id: 'REL-1',
      production_no: 'JP-TEST', item_code: 'TEST-01', unit: '件', quantity: '20', source_no: 'DEL-1', location_id: 'A02' }))
    expect(body.get('[role="dialog"]').text()).toContain('放产追货 · JP-TEST')
  })

  it('shows release evidence to read-only staff and pins a processing return to its send for operators', async () => {
    const send = {
      ...semiRelease, id: 'SEND-1', kind: 'PROCESS_SEND', consumed_quantity: '4', returned_quantity: '2',
      data: { ...semiRelease.data, release_id: semiRelease.id, source_no: 'PROCESS-42', quantity: '10' },
      batch_snapshot: { unit: '件' },
    } as WarehouseDocument
    const view = { ...empty(), documents: [send, semiRelease], order_progress: [{ ...semiProgress, document_ids: [send.id] }] }
    view.permissions.operate = false
    const body = await open('receipts', 'pending', view, 'semi')
    const openTrace = () => wrapper!.findAll('button').find(button => button.text() === '查看进度')!.trigger('click')
    expect(wrapper!.findAll('button').some(button => button.text() === '登记放产明细')).toBe(false)
    await openTrace()
    const trace = body.get('[role="dialog"]')
    expect(trace.text()).toContain('PROCESS-42')
    expect(trace.findAll('button').some(button => button.text() === '登记回货')).toBe(false)
    await trace.get('[aria-label="关闭放产追货"]').trigger('click')
    api.workspace.mockResolvedValue({ ...view, permissions: { ...view.permissions, operate: true } })
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
    await flushPromises()
    await openTrace()
    await body.get('[role="dialog"]').findAll('button').find(button => button.text() === '登记回货')!.trigger('click')
    const original = body.get<HTMLSelectElement>('form [aria-label="关联原单"]')
    expect(original.element.value).toBe(send.id)
    expect(original.element.disabled).toBe(true)
    expect(api.post).not.toHaveBeenCalled()
  })

  it('shows every in-stock and outside state on the release axis and traces both processing rounds', async () => {
    const item = { item_code: '00001', item_name: '演练车衣', process_state: '车缝完成', unit: '件' }
    const filled = { ...item, process_state: '充棉完成', unit: '套' }
    const shaped = { ...filled, process_state: '整形完成' }
    const stock = [{ ...item, quantity: '18' }, { ...filled, quantity: '6' }, { ...shaped, quantity: '3' }]
    const processing = [{ ...item, quantity: '12' }, { ...filled, quantity: '4' }]
    const send = { ...semiRelease, id: 'first-send', kind: 'PROCESS_SEND', sequence: 2,
      data: { ...semiRelease.data, source_no: '发出-00001' } } as WarehouseDocument
    const next = { ...send, id: 'second-send', sequence: 3, data: { ...send.data, source_no: '发出-00002' } }
    const order_progress = [{ ...semiProgress, stock, processing, document_ids: [send.id, next.id],
      packaging: [{ ...shaped, sent: '8', received: '5', returned: '2', pending: '1' }],
      rework: [{ ...shaped, defect_returned: '3', defect_stock: '1', rework_sent: '2', rework_returned: '1',
        rework_closed: '0', rework_pending: '1' }] }]
    const body = await open('receipts', 'pending', { ...empty(), documents: [send, next, semiRelease], order_progress }, 'semi')
    const axis = wrapper!.get('article')
    const nodes = axis.findAll('ol li')
    expect(nodes.map(node => node.get('h3').text().replace('，已完成', '')))
      .toEqual(['放产计划', '实收入仓', '加工 / 在库', '交去包装'])
    for (const fact of ['在库 18 件', '在外 12 件', '充棉完成', '在库 6 套', '在外 4 套', '整形完成', '在库 3 套']) {
      expect(nodes[2]!.text()).toContain(fact)
    }
    expect(nodes[2]!.text()).not.toMatch(/在库 27|在外 16/)
    expect(nodes[3]!.text()).toContain('签收 5 套')
    expect(nodes[3]!.text()).toContain('未签退回 2 套')
    expect(nodes[3]!.text()).not.toContain('不良退回')
    expect(axis.text()).toContain('不良退回 3 套')
    await axis.get('button').trigger('click'); await flushPromises()
    const trace = body.get('[role="dialog"]')
    expect(trace.get('tbody').findAll('tr').map(row => row.text().match(/发出-0000\d/)?.[0])).toEqual(['发出-00002', '发出-00001'])
    expect(trace.text()).toContain('登记加工任务')
    const detail = trace.get('tbody tr button')
    detail.element.focus()
    await detail.trigger('click'); await flushPromises()
    await body.get('[aria-label="返回放产追货"]').trigger('click'); await flushPromises()
    await vi.waitFor(() => expect(document.activeElement).toBe(body.get('[role="dialog"] tbody tr button').element))
  })

  it('finds both processing rounds by the original production number and keeps task and return lanes usable', async () => {
    const firstTask = { ...semiRelease, id: 'task-a', kind: 'TASK',
      data: { ...semiRelease.data, source_no: '加工单一', counterparty: '外发组', process_state: '充棉完成', unit: '套', quantity: '22' } } as WarehouseDocument
    const secondTask = { ...firstTask, id: 'task-b', data: { ...firstTask.data, source_no: '加工单二', counterparty: '内车间', process_state: '整形完成' } }
    const send = { ...semiRelease, id: 'send-a', kind: 'PROCESS_SEND', consumed_quantity: '25', returned_quantity: '15', raw_returned_quantity: '5',
      data: { ...semiRelease.data, production_no: '', task_id: firstTask.id, source_no: '发出单一', counterparty: '外发组', quantity: '40' } } as WarehouseDocument
    const next = { ...send, id: 'send-b', consumed_quantity: '10', returned_quantity: '8', raw_returned_quantity: '0',
      data: { ...send.data, task_id: secondTask.id, source_no: '发出单二', counterparty: '内车间', process_state: '充棉完成', unit: '套', quantity: '12' } }
    const returned = { ...next, id: 'received-b', kind: 'PROCESS_RETURN' as const,
      data: { ...next.data, task_id: '', original_id: next.id, source_no: '回仓单二' } }
    await open('receipts', 'processing', { ...empty(), documents: [firstTask, secondTask, send, next, returned] }, 'semi')
    await wrapper!.get('[aria-label="查找仓库收发"]').setValue('JP-TEST')
    const axes = wrapper!.findAll('article')
    expect(axes).toHaveLength(2)
    const first = axes.find(axis => axis.text().includes('发出单一'))!
    const second = axes.find(axis => axis.text().includes('发出单二'))!
    expect(first.findAll('ol li h3').map(node => node.text().replace('，已完成', '')))
      .toEqual(['加工计划 / 发出', '原料发出与核销', '成品回仓'])
    expect(first.text()).toContain('车缝完成 → 充棉完成')
    expect(first.findAll('ol li')[1]!.text()).toContain('原物料退回 5 件')
    expect(first.findAll('ol li')[2]!.text()).toContain('已回 15 套')
    expect(second.text()).toContain('充棉完成 → 整形完成')
    expect(second.text()).toContain('已回 8 套')
    const lane = async (name: string) => {
      await wrapper!.findAll('[aria-label="加工记录范围"] button').find(b => b.text() === name)!.trigger('click')
      await flushPromises()
    }
    await lane('加工任务')
    expect(wrapper!.get('tbody').findAll('button').map(button => button.text())).toContain('手动结单')
    await lane('加工回货与退料')
    expect(wrapper!.get('tbody').text()).toContain('回仓单二')
  })

  it('separates packaging and rework branches from their signed and returned quantities for read-only staff', async () => {
    const pack = { ...semiRelease, id: 'pack', kind: 'PACK_SEND', received_quantity: '5', returned_quantity: '2', defect_returned_quantity: '3',
      data: { ...semiRelease.data, quantity: '8', unit: '套', source_no: '交接-0001' } } as WarehouseDocument
    const data = { ...empty(), permissions: { ...empty().permissions, operate: false }, documents: [pack] }
    await open('inventory', 'packaging', data, 'semi')
    const card = wrapper!.get('article')
    const nodes = card.findAll('ol li')
    expect(nodes.map(node => node.get('h3').text().replace('，已完成', ''))).toEqual(['发出交接', '包装签收', '交接结清'])
    expect(nodes[1]!.text()).toContain('已签收 5 套')
    expect(nodes[1]!.text()).toContain('未签退回 2 套')
    expect(nodes[1]!.text()).not.toContain('不良')
    expect(nodes[2]!.text()).toContain('待签 1 套')
    expect(card.text()).toContain('已签收不良退回 3 套')
    expect(card.findAll('button').map(button => button.text())).toEqual(['详情', '打印交接单'])
    wrapper!.unmount()

    const fullReturn = { ...pack, received_quantity: '0', returned_quantity: '8', defect_returned_quantity: '0' }
    await open('inventory', 'packaging', { ...data, documents: [fullReturn] }, 'semi')
    const settled = wrapper!.get('article')
    expect(settled.findAll('ol li')[1]!.get('h3').text()).toBe('包装签收')
    expect(settled.findAll('ol li')[2]!.text()).toContain('已结清')
    expect(settled.text()).not.toContain('已签收不良退回')
    wrapper!.unmount()

    const send = { ...pack, id: 'repair', kind: 'REWORK_SEND' as const, received_quantity: '2',
      data: { ...pack.data, quantity: '4', source_no: '送修-0001' } }
    const returned = { ...send, id: 'repair-return', kind: 'REWORK_RETURN' as const,
      data: { ...send.data, original_id: send.id, quantity: '1', batch_bucket: 'DEFECT_PENDING' as const } }
    await open('exceptions', 'rework', { ...data, documents: [send, returned] }, 'semi')
    expect(wrapper!.find('article').exists()).toBe(false)
    await wrapper!.findAll('button').find(button => button.text().startsWith('查看送修在外'))!.trigger('click')
    await flushPromises()
    expect(wrapper!.vm.$route.query).toMatchObject({ rework_lane: 'sends', followup: 'pending' })
    const repair = wrapper!.get('article')
    const repairNodes = repair.findAll('ol li')
    expect(repairNodes.map(node => node.get('h3').text().replace('，已完成', ''))).toEqual(['登记送修', '返修回仓', '送修结案'])
    expect(repairNodes[1]!.text()).toContain('已回仓 2 套')
    expect(repairNodes[2]!.text()).toContain('在修 2 套')
    expect(repair.text()).toContain('返修回仓仍不良 1 套')
    expect(repair.findAll('button').map(button => button.text())).toEqual(['详情'])
  })

  it.each([false, true])('prints fabric issues without posting, refreshing or closing details (reversed: %s)', async reversed => {
    const issue = { id: 'ISSUE-PRINT', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '', reversed,
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const data = { ...empty(), documents: [issue] }
    data.permissions.operate = false
    const before = structuredClone(data)
    const note = { document: { write: vi.fn(), close: vi.fn() }, focus: vi.fn(), print: vi.fn(), closed: false }
    const popup = vi.spyOn(window, 'open').mockReturnValue(note as unknown as Window)
    const body = await open('inventory', 'movements', data)
    expect(wrapper!.get('.warehouse-record-actions').findAll('button').map(button => button.text())).toEqual(['详情'])
    await wrapper!.findAll('button').find(button => button.text() === '详情')!.trigger('click')
    const dialog = body.get('[role="dialog"]')
    const action = dialog.findAll('button').find(button => button.text() === '打印发料单')!
    expect(action.attributes('disabled')).toBeUndefined()
    vi.useFakeTimers()
    try {
      await action.trigger('click')
      await vi.advanceTimersByTimeAsync(300)
      expect(popup).toHaveBeenCalledWith('', '_blank', 'width=960,height=1280')
      expect(note.document.write).toHaveBeenCalledWith(expect.stringContaining('ISSUE-PRINT'))
      expect(note.document.write.mock.calls[0]![0].includes('已冲销，仅供存档')).toBe(reversed)
      expect(note.document.close).toHaveBeenCalledOnce()
      expect(note.focus).toHaveBeenCalledOnce()
      expect(note.print).toHaveBeenCalledOnce()
      expect(body.find('[role="dialog"]').exists()).toBe(true)
      expect(api.workspace).toHaveBeenCalledOnce()
      expect(api.post).not.toHaveBeenCalled()
      expect(data).toEqual(before)
    } finally { vi.useRealTimers() }
  })
  it('shows a blocked-print message inside the open issue detail', async () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    const issue = { id: 'ISSUE-PRINT', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [issue] })
    await wrapper!.findAll('button').find(button => button.text() === '详情')!.trigger('click')
    await body.get('[role="dialog"]').findAll('button').find(button => button.text() === '打印发料单')!.trigger('click')
    expect(body.get('[role="dialog"] [role="alert"]').text()).toBe('浏览器拦截了打印窗口，请允许本页弹窗后重试。')
    expect(api.workspace).toHaveBeenCalledOnce()
    expect(api.post).not.toHaveBeenCalled()
  })
  it('clears blocked-print errors when closing a detail and opening another document', async () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    const issue = { id: 'ISSUE-ONE', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [issue, { ...issue, id: 'ISSUE-TWO', sequence: 2 }] })
    await wrapper!.findAll('tbody button').filter(button => button.text() === '详情')[0]!.trigger('click')
    await body.get('[role="dialog"]').findAll('button').find(button => button.text() === '打印发料单')!.trigger('click')
    expect(body.get('[role="dialog"] [role="alert"]').text()).toContain('浏览器拦截了打印窗口')
    expect(wrapper!.find('.warehouse-operations-live > [role="alert"]').exists()).toBe(false)
    await body.get('[aria-label="关闭业务单据详情"]').trigger('click')
    await wrapper!.findAll('tbody button').filter(button => button.text() === '详情')[1]!.trigger('click')
    expect(body.get('[role="dialog"]').text()).toContain('ISSUE-ONE')
    expect(body.find('[role="dialog"] [role="alert"]').exists()).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
  it('keeps page load errors outside details and clears only print errors on retry', async () => {
    const popup = vi.spyOn(window, 'open').mockReturnValue(null)
    const issue = { id: 'ISSUE-PRINT', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [issue] })
    await wrapper!.findAll('button').find(button => button.text() === '详情')!.trigger('click')
    api.workspace.mockRejectedValueOnce(new Error('读取失败'))
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    const loadError = wrapper!.get('.warehouse-operations-live > [role="alert"]').text()
    expect(body.find('[role="dialog"] [role="alert"]').exists()).toBe(false)
    const action = body.get('[role="dialog"]').findAll('button').find(button => button.text() === '打印发料单')!
    await action.trigger('click')
    expect(body.get('[role="dialog"] [role="alert"]').text()).toContain('浏览器拦截了打印窗口')
    const note = { document: { write: vi.fn(), close: vi.fn() }, focus: vi.fn(), print: vi.fn(), closed: false }
    popup.mockReturnValue(note as unknown as Window)
    vi.useFakeTimers()
    try {
      await action.trigger('click')
      await vi.advanceTimersByTimeAsync(300)
      expect(body.find('[role="dialog"] [role="alert"]').exists()).toBe(false)
      expect(wrapper!.get('.warehouse-operations-live > [role="alert"]').text()).toBe(loadError)
      expect(note.print).toHaveBeenCalledOnce()
      expect(body.find('[role="dialog"]').exists()).toBe(true)
      expect(api.post).not.toHaveBeenCalled()
    } finally { vi.useRealTimers() }
  })
  it('exports all filtered issues in page order with UTF-8 BOM without posting or closing details', async () => {
    const issue = { id: 'ISSUE-CSV', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const documents = Array.from({ length: 52 }, (_, index) => ({ ...issue, id: `ISSUE-${index}`, sequence: index + 1 }))
    const data = { ...empty(), documents: [...documents, { ...issue, id: 'RECEIPT-EXCLUDED', kind: 'RECEIPT' as const },
      { ...issue, id: 'REVERSED-EXCLUDED', reversed: true }, { ...issue, id: 'DATE-EXCLUDED', business_date: '2026-10-01' },
      { ...issue, id: 'SEARCH-EXCLUDED', data: { ...issue.data, item_name: '黑布' } }] }
    const before = structuredClone(data)
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fabric-issues')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    let filename = ''
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { filename = this.download })
    const body = await open('inventory', 'movements', data)
    await wrapper!.get('[aria-label="查找仓库收发"]').setValue('白布')
    await wrapper!.get('[aria-label="收发单据状态"]').setValue('ACTIVE')
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('ISSUE'); await flushPromises()
    await wrapper!.get('[aria-label="收发记录排序"]').setValue('DATE_ASC')
    wrapper!.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: parseDate('2026-10-23'), end: parseDate('2026-10-23') }); await flushPromises()
    expect(wrapper!.findAll('tbody tr')).toHaveLength(50)
    const action = wrapper!.findAll('button').find(button => button.text() === '导出领用记录')!
    expect(action.attributes('disabled')).toBeUndefined()
    await wrapper!.findAll('tbody button').find(button => button.text() === '详情')!.trigger('click')
    vi.useFakeTimers()
    try {
      await action.trigger('click')
      expect(createUrl).toHaveBeenCalledOnce()
      expect(revokeUrl).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(30000)
      expect(revokeUrl).toHaveBeenCalledWith('blob:fabric-issues')
    } finally { vi.useRealTimers() }
    const blob = createUrl.mock.calls[0]![0] as Blob
    expect(blob.type).toBe('text/csv;charset=utf-8')
    const bytes = new Uint8Array(await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(reader.result as ArrayBuffer)
      reader.onerror = () => reject(reader.error)
      reader.readAsArrayBuffer(blob)
    }))
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf])
    const csv = new TextDecoder().decode(bytes)
    expect(csv).toContain('业务日期,单据编号,放产单号,领用方,物料编码,物料名称/规格,缸号,卷号,仓位,单位,数量,用途/备注,经办人,状态')
    expect(csv.split('\r\n').slice(1).map(line => line.split(',')[1])).toEqual(documents.map(row => row.id))
    const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
    expect(filename).toBe(`布料仓领用记录-${today}.csv`)
    expect(body.get('[role="dialog"]').text()).toContain('ISSUE-0')
    expect(wrapper!.get<HTMLInputElement>('[aria-label="查找仓库收发"]').element.value).toBe('白布')
    expect(api.workspace).toHaveBeenCalledOnce()
    expect(api.post).not.toHaveBeenCalled()
    expect(data).toEqual(before)
  })
  it('disables exporting when the current filters contain no issues', async () => {
    const issue = { id: 'ISSUE-CSV', kind: 'ISSUE', sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fabric-issues')
    await open('inventory', 'movements', { ...empty(), documents: [issue] })
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('RECEIPT'); await flushPromises()
    const action = wrapper!.findAll('button').find(button => button.text() === '导出领用记录')!
    expect(action.attributes('disabled')).toBeDefined()
    await action.trigger('click')
    expect(createUrl).not.toHaveBeenCalled()
    expect(api.post).not.toHaveBeenCalled()
  })
  it.each([['semi', 'movements'], ['fabric', 'pending-issues']] as const)('hides issue export for %s / %s', async (warehouse, view) => {
    await open('inventory', view, empty(), warehouse)
    expect(wrapper!.text()).not.toContain('导出领用记录')
  })
  it.each([['fabric', 'RECEIPT'], ['semi', 'ISSUE']] as const)('does not offer fabric issue printing for %s / %s', async (warehouse, kind) => {
    const row = { id: 'DOC-PRINT', kind, sequence: 1, business_date: '2026-10-23', actor_name: '仓管', occurred_at: '',
      data: { quantity: '12.5', unit: '码', item_name: '白布', allocations: [] } } as unknown as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [row] }, warehouse)
    await wrapper!.findAll('button').find(button => button.text() === '详情')!.trigger('click')
    expect(body.get('[role="dialog"]').text()).not.toContain('打印发料单')
  })
  it('shows frozen cutting identities and closes only the unissued remainder', async () => {
    const data=empty()
    const input={quantity:'6.5',unit:'米',source_no:'CUT-1',item_code:'FAB1',item_name:'蓝布',counterparty:'本厂',allocations:[],
      cutting_request:{line_id:'line',order_no:'O1',task_name:'裁剪任务',resource_name:'本厂',bom_version:2,plan_version:8,mapping_basis:'规格颜色原单位一致',
        cutting_material:{code:'M1',name:'蓝布',specification:'规格A',color:'蓝'},warehouse_material:{code:'FAB1',name:'蓝布',revision:3,spec:'规格A',color:'蓝',unit:'米',category:'FABRIC'}}} as WarehouseDocumentInput
    const partial: WarehouseDocument = { id: 'REQ', kind: 'REQUEST', sequence: 1, business_date: '2026-10-01',
      actor_name: '文员', occurred_at: '', data: input, issued_quantity: '2' }
    data.documents = [
      partial,
      { ...partial, id: 'COMPLETE', issued_quantity: '6.50', data: { ...input, source_no: 'CUT-COMPLETE' } },
      { ...partial, id: 'REVERSED', reversed: true, data: { ...input, source_no: 'CUT-REVERSED' } },
    ]
    const body=await open('inventory','pending-issues',data)
    expect(wrapper!.text()).toContain('裁床订单 O1')
    expect(wrapper!.text()).toContain('规格颜色原单位一致')
    await wrapper!.vm.$router.push('/?record=REQ'); await flushPromises()
    const linkedDetail = body.get('[role="dialog"]')
    expect(linkedDetail.text()).toContain('领料申请详情')
    expect(linkedDetail.text()).toContain('待发数量')
    await linkedDetail.get('[aria-label="关闭业务单据详情"]').trigger('click')
    for (const source of ['CUT-COMPLETE', 'CUT-REVERSED']) {
      const row = wrapper!.findAll('tbody tr').find(entry => entry.text().includes(source))!
      expect(row.findAll('button').map(button => button.text())).toEqual(['详情'])
    }
    await wrapper!.findAll('button').find(b=>b.text()==='关闭未发余量')!.trigger('click')
    const original = body.get<HTMLSelectElement>('[aria-label="关联原单"]')
    expect(Array.from(original.element.options, option => option.value)).toEqual(['', 'REQ'])
    expect(body.find('[aria-label="本次数量"]').exists()).toBe(false)
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeDefined()
    await body.get('[aria-label="业务依据"]').setValue('计划改版，关闭尚未发出的余量')
    api.post.mockResolvedValue({id:'CLOSE'})
    await body.get('form').trigger('submit');await flushPromises()
    expect(api.post).toHaveBeenCalledWith('fabric',expect.objectContaining({kind:'REQUEST_CLOSE',original_id:'REQ',quantity:''}))
    data.documents[0]!.closed=true
    await wrapper!.findAll('button').find(b=>b.text()==='刷新')!.trigger('click');await flushPromises()
    expect(wrapper!.findAll('button').some(b=>b.text()==='办理出库')).toBe(false)
    expect(wrapper!.findAll('button').some(b=>b.text()==='关闭未发余量')).toBe(false)
  })
  it.each([true, false])('keeps the selected cutting request and takes or offers only matching stock (multiple: %s)', async multiple => {
    const stock: WarehouseOperationsWorkspace['stock'][number] = {
      id: 'blue', item_code: 'FAB1', item_name: '蓝布', unit: '米', process_state: '', material_category: 'FABRIC',
      location: 'A01', lot: '01', roll_no: 'R1', quantity: '20', available_quantity: '20',
      quality_status: 'PENDING_INSPECTION', source_no: '', source_document: 'receipt',
      received_on: '2026-10-01', counterparty: '供应商', production_no: '',
    }
    const request: WarehouseDocument = {
      id: 'CUT-1', kind: 'REQUEST', sequence: 1, business_date: '2026-10-01', actor_name: '文员', occurred_at: '',
      data: {
        item_code: 'FAB1', item_name: '蓝布', unit: '米', process_state: '', material_category: 'FABRIC',
        quantity: '6', counterparty: '裁床组', source_no: 'CUT-1',
        cutting_request: {
          line_id: 'line', order_no: 'O1', task_name: '裁剪任务', resource_name: '裁床组',
          bom_version: 2, plan_version: 8, mapping_basis: '规格颜色原单位一致',
          cutting_material: { code: 'M1', name: '蓝布', specification: '规格A', color: '蓝' },
          warehouse_material: { code: 'FAB1', name: '蓝布', revision: 3, spec: '规格A', color: '蓝', unit: '米', category: 'FABRIC' },
        },
      } as WarehouseDocumentInput,
    }
    const unmatched = { ...request, id: 'CUT-2', data: { ...request.data, source_no: 'CUT-2', item_code: 'FAB2', item_name: '绿布' } }
    const body = await open('inventory', 'pending-issues', {
      ...empty(), documents: [request, unmatched],
      stock: [
        stock,
        ...(multiple ? [{ ...stock, id: 'blue-second-roll', roll_no: 'R2' }] : []),
        { ...stock, id: 'other-code', item_code: 'OTHER' },
        { ...stock, id: 'other-unit', unit: '码' },
        { ...stock, id: 'other-name', item_name: '黑布' },
        { ...stock, id: 'other-category', material_category: 'ACCESSORY' },
        { ...stock, id: 'other-state', process_state: '已加工' },
        { ...stock, id: 'hold', quality_status: 'HOLD' },
        { ...stock, id: 'empty', quantity: '0', available_quantity: '0' },
        { ...stock, id: 'unverified', location_verified: false },
      ],
    })
    const unmatchedRow = wrapper!.findAll('tbody tr').find(row => row.text().includes('CUT-2'))!
    await unmatchedRow.findAll('button').find(button => button.text() === '办理出库')!.trigger('click')
    expect(body.text()).toContain('该申请暂无匹配的可出库批次')
    expect(body.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await body.get('form[role="dialog"]').trigger('submit')
    expect(api.post).not.toHaveBeenCalled()
    await body.get('[role="dialog"] header button').trigger('click')

    const requestRow = wrapper!.findAll('tbody tr').find(row => row.text().includes('CUT-1'))!
    await requestRow.findAll('button').find(button => button.text() === '办理出库')!.trigger('click')
    expect(body.find('select[aria-label="关联原单"]').exists()).toBe(false)
    const original = body.get('[aria-label="已关联领料申请"]')
    expect(original.text()).toContain('蓝布 · FAB1 · 订单 O1 · 裁床任务 裁剪任务')
    expect(original.text()).toContain('本单待发 6 米')
    expect(body.get<HTMLInputElement>('[aria-label="领用方"]').element.value).toBe('裁床组')

    const quantity = body.get<HTMLInputElement>('[aria-label="本次数量"]')
    expect(quantity.element.value).toBe('')
    if (multiple) {
      const batch = body.get<HTMLSelectElement>('[aria-label="实际批次"]')
      expect(batch.element.value).toBe('')
      expect(body.get('button[type="submit"]').attributes('disabled')).toBeDefined()
      expect(Array.from(batch.element.options, option => [option.value, option.text])).toEqual([
        ['', '请选择实际出库的批次'],
        ['blue', 'A01 · 缸号 01 · 卷号 R1 · 可发 20 米'],
        ['blue-second-roll', 'A01 · 缸号 01 · 卷号 R2 · 可发 20 米'],
      ])
      await batch.setValue('blue-second-roll')
    } else {
      expect(body.find('select[aria-label="实际批次"]').exists()).toBe(false)
      expect(body.get('[aria-label="出库批次"]').text()).toContain('A01 · 缸号 01 · 卷号 R1 · 可发 20 米')
    }

    await quantity.setValue('2')
    api.post.mockResolvedValue({ id: 'issue' })
    await body.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    expect(api.post).toHaveBeenCalledWith('fabric', expect.objectContaining({
      kind: 'ISSUE', original_id: 'CUT-1', batch_id: multiple ? 'blue-second-roll' : 'blue', counterparty: '裁床组', quantity: '2',
    }))
  })
  it.each([true, false])('links receipt details to the original receipt without duplicating reversal (%s)', async correct => {
    const receipt = { id: 'OP-1', kind: 'RECEIPT', sequence: 1, business_date: '2026-10-10', actor_name: '仓管', occurred_at: '',
      receipt_record_id: 'FM-1', data: { quantity: '10', unit: '码', item_name: '白布', source_no: 'DN-1', allocations: [] } } as WarehouseDocument
    const issue = { ...receipt, id: 'ISSUE-1', receipt_record_id: undefined, kind: 'ISSUE', data: { ...receipt.data, source_no: 'ISSUE-DN' } } as WarehouseDocument
    const data = { ...empty(), documents: [receipt, issue] }
    data.permissions.correct = correct
    const body = await open('inventory', 'movements', data)
    const rows = wrapper!.findAll('tbody tr')
    expect(rows.find(row => row.text().includes('DN-1'))!.text()).not.toContain('冲销')
    const issueRow = rows.find(row => row.text().includes('ISSUE-DN'))!
    expect(issueRow.text()).toContain('退料')
    const issueCorrection = issueRow.findAll('button').find(button => button.text() === '冲销')
    expect(Boolean(issueCorrection)).toBe(correct)
    if (correct) expect(issueCorrection!.attributes('disabled')).toBeUndefined()
    await wrapper!.vm.$router.push('/?record=OP-1'); await flushPromises()
    const dialog = body.get('[role="dialog"]')
    expect(dialog.get('h2').text()).toBe('入库详情')
    expect(dialog.get('[aria-label="业务概览"]').text()).toContain('本笔入库10 码')
    expect(dialog.text()).toContain('DN-1')
    expect(dialog.text()).not.toContain('冲销本笔入库')
    expect(dialog.get('a').text()).toBe('查看入库单详情')
    expect(dialog.get('a').attributes('href')).toContain('view=history&receipt=FM-1')
    expect(api.post).not.toHaveBeenCalled()
  })
  it('opens the exact issue and blocks a dated cutting return while the balance is unknown or zero', async () => {
    const row = { id: 'CUT-ISSUE', kind: 'ISSUE', sequence: 1, business_date: '2026-10-10', actor_name: '仓管', occurred_at: '',
      returned_quantity: '0.05', cutting_return_limit: { day: '2026-10-11', quantity: '0', reason: '没有可退余料' },
      data: { quantity: '1.375019', unit: '米', item_code: 'FAB-01', item_name: '蓝布', allocations: [] } } as WarehouseDocument
    api.cuttingReturnLimit.mockImplementation(async (_id, day: string) => ({ day, quantity: '0', reason: '没有可退余料' }))
    const body = await open('inventory', 'movements', { ...empty(), documents: [row] })
    expect(wrapper!.get('tbody').text()).toContain('2026-10-11 可退 0 米')
    await wrapper!.vm.$router.push('/?record=CUT-ISSUE'); await flushPromises()
    const issueDetail = body.get('[role="dialog"]')
    expect(issueDetail.get('h2').text()).toBe('出库详情')
    expect(issueDetail.get('details').attributes('open')).toBeUndefined()
    expect(issueDetail.get('details').text()).toContain('CUT-ISSUE')
    await issueDetail.get('[aria-label="关闭业务单据详情"]').trigger('click')
    await wrapper!.findAll('button').find(button => button.text() === '退料')!.trigger('click'); await flushPromises()
    const dialog = body.get('[aria-label="登记退料"]')
    expect(dialog.text()).toContain('没有可退余料')
    expect(dialog.get('[type="submit"]').attributes('disabled')).toBeDefined()
    let resolveBalance!: (value: { day: string; quantity: string; reason: string }) => void
    api.cuttingReturnLimit.mockReturnValueOnce(new Promise(resolve => { resolveBalance = resolve }))
    await dialog.get('[aria-label="业务日期"]').setValue('2026-10-10')
    expect(api.cuttingReturnLimit).toHaveBeenLastCalledWith('CUT-ISSUE', '2026-10-10')
    expect(dialog.get('[type="submit"]').attributes('disabled')).toBeDefined()
    resolveBalance({ day: '2026-10-10', quantity: '0.000001', reason: '' }); await flushPromises()
    expect(dialog.get('[type="submit"]').attributes('disabled')).toBeUndefined()
    await dialog.get('[aria-label="本次数量"]').setValue('0.000002')
    expect(dialog.get('[type="submit"]').attributes('disabled')).toBeDefined()
    await dialog.trigger('submit')
    expect(api.post).not.toHaveBeenCalled()
  })
  it('shows only completed corrections in fabric exceptions and combines original business, actor, date and ordering filters', async () => {
    const correction = { id: 'C1', kind: 'CORRECTION', sequence: 3, business_date: '2026-10-10', actor_name: '仓管甲', occurred_at: '',
      data: { quantity: '1', unit: '码', item_name: '白色布', source_no: 'COR-1', reversed_kind: 'ISSUE', original_id: 'I1', reason: '数量录错', allocations: [] },
    } as WarehouseDocument
    const documents: WarehouseDocument[] = [correction, { ...correction, id: 'C2', sequence: 4, business_date: '2026-10-11', actor_name: '仓管乙', data: { ...correction.data, source_no: 'COR-2', reversed_kind: 'TRANSFER' } },
      { ...correction, id: 'C3', sequence: 5, business_date: '2026-10-12', data: { ...correction.data, source_no: 'COR-3' } },
      { ...correction, id: 'R1', kind: 'RETURN', data: { ...correction.data, source_no: '正常退料' } }]
    await open('exceptions', 'differences', { ...empty(), documents })
    expect(wrapper!.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper!.get('tbody').text()).not.toContain('正常退料')
    expect(wrapper!.get('tbody').text()).toContain('数量录错')
    await wrapper!.get('[aria-label="更正原业务"]').setValue('ISSUE')
    await wrapper!.get('[aria-label="更正经办人"]').setValue('仓管甲')
    await wrapper!.get('[aria-label="收发记录排序"]').setValue('DATE_ASC')
    expect(wrapper!.get('tbody tr').text()).toContain('COR-1')
    wrapper!.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: parseDate('2026-10-12'), end: parseDate('2026-10-12') }); await flushPromises()
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper!.get('tbody').text()).toContain('COR-3')
    expect(api.post).not.toHaveBeenCalled()
  })
  it('filters and sorts actual movement records before pagination, retaining reversed originals for review', async () => {
    const documents = Array.from({ length: 52 }, (_, index) => ({ id: `IS-${index}`, kind: 'ISSUE', sequence: index,
      business_date: '2026-10-10', actor_name: '仓管', occurred_at: '', reversed: index === 0,
      data: { quantity: '1', unit: '码', item_name: `材料-${index}`, source_no: `IS-${index}`, allocations: [] },
    } as WarehouseDocument))
    const receipt = { ...documents[0]!, id: 'ORIGINAL', kind: 'RECEIPT', read_only: true, reversed: false, business_date: '2026-10-01', data: { ...documents[0]!.data, source_no: '旧实收来源' } } as WarehouseDocument
    await open('inventory', 'movements', { ...empty(), documents, original_receipts: [receipt] })
    expect(wrapper!.findAll('tbody tr')).toHaveLength(50)
    await wrapper!.get('[aria-label="收发单据状态"]').setValue('REVERSED')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper!.get('tbody').text()).toContain('IS-0')
    await wrapper!.get('[aria-label="收发单据状态"]').setValue('ACTIVE')
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('RECEIPT'); await flushPromises()
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper!.get('tbody').text()).toContain('旧实收来源')
    await wrapper!.get('[aria-label="收发业务类型"]').setValue(''); await flushPromises()
    await wrapper!.get('[aria-label="收发记录排序"]').setValue('DATE_ASC')
    expect(wrapper!.get('tbody tr').text()).toContain('旧实收来源')
    wrapper!.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: parseDate('2026-10-10'), end: parseDate('2026-10-13') }); await flushPromises()
    expect(wrapper!.get('tbody tr').text()).toContain('IS-1')
    await wrapper!.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(wrapper!.get('[aria-label="收发记录日期范围"]').text()).toContain('选择日期范围')
    expect(api.post).not.toHaveBeenCalled()
  })
  it('distinguishes unfinished, fully issued and reversed requests without changing their progress', async () => {
    const request = { id: 'PARTIAL', kind: 'REQUEST', sequence: 1, business_date: '2026-10-10', actor_name: '仓管', occurred_at: '', issued_quantity: '0.1',
      data: { quantity: '0.3', unit: '码', source_no: '部分领料', allocations: [] } } as WarehouseDocument
    await open('inventory', 'pending-issues', { ...empty(), documents: [request, { ...request, id: 'DONE', issued_quantity: '0.3', data: { ...request.data, source_no: '全部领料' } }, { ...request, id: 'VOID', reversed: true, data: { ...request.data, source_no: '作废申请' } }] })
    for (const [state, label] of [['PENDING', '部分领料'], ['COMPLETE', '全部领料'], ['REVERSED', '作废申请']]) {
      await wrapper!.get('[aria-label="收发单据状态"]').setValue(state)
      expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper!.get('tbody').text()).toContain(label)
    }
    expect(api.post).not.toHaveBeenCalled()
  })
  it.each([true, false])('defaults to the full returnable batch and allows partial supplier returns (%s)', async full => {
    const receipt = { id: 'ROLL-1', kind: 'RECEIPT', read_only: true, sequence: 0, business_date: '2026-11-01',
      data: { quantity: '10', unit: '米', item_name: '蓝布', source_no: 'DN-1', counterparty: '样布供应商' },
      supplier_return_batches: [{ id: 'ROLL-1', quantity: '7', location: 'A01' }] } as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), original_receipts: [receipt] })
    await wrapper!.findAll('tbody button').find(button => button.text() === '退给供应商')!.trigger('click')
    const quantity = body.get<HTMLInputElement>('[aria-label="本次数量"]')
    expect(quantity.element.value).toBe('7')
    expect(quantity.element.readOnly).toBe(true)
    if (!full) {
      await body.get('[aria-label="退料方式"]').setValue('partial')
      await quantity.setValue('2')
      await body.get('[aria-label="退料原因"]').setValue('色差或缸差')
      await body.get('[aria-label="退货处理方式"]').setValue('NO_REPLACEMENT')
    }
    await body.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    expect(api.post.mock.calls[0]?.[1]).toMatchObject({ kind: 'SUPPLIER_RETURN', original_id: 'ROLL-1',
      batch_id: 'ROLL-1', quantity: full ? '7' : '2', reason: full ? '' : '色差或缸差',
      supplier_return_policy: full ? 'SUPPLIER_FREE' : 'NO_REPLACEMENT' })
  })
  it('shows a no-replacement return without offering replenishment or counting it as due', async () => {
    const row = { id: 'RT', kind: 'SUPPLIER_RETURN', business_date: '2026-11-01', occurred_at: '2026-11-01T10:00:00+08:00',
      data: { quantity: '5', unit: '米', supplier_return_policy: 'NO_REPLACEMENT', allocations: [] } } as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [row] })
    expect(wrapper!.get('tbody').text()).toContain('退货不补 · 直接扣减对账')
    expect(wrapper!.get('tbody').text()).not.toMatch(/待补|登记补回/)
    await wrapper!.get('tbody').findAll('button').find(button => button.text() === '详情')!.trigger('click')
    expect(body.text()).toContain('退货处理方式')
    const original = { ...row, kind: 'RECEIPT', supplier_returned_quantity: '7', no_replacement_quantity: '5', replaced_quantity: '1' } as WarehouseDocument
    expect(documentProgress(original)).toContain('待补 1 米')
    expect(documentProgress({ ...row, kind: 'CORRECTION', data: {...row.data, reversed_kind: 'SUPPLIER_RETURN'} }))
      .toBe('冲销退给供应商，恢复库存 5 米')
  })
  it('opens replacement from its supplier return and posts the actual new lot and quantity', async () => {
    const row = { id: 'RT-1', kind: 'SUPPLIER_RETURN', sequence: 2, business_date: '2026-07-18', replaced_quantity: '2',
      data: { quantity: '5', unit: '米', item_name: '蓝布', location_id: 'A01', material_category: 'FABRIC',
        counterparty: '样布供应商', original_id: 'RC-1', allocations: [] } } as unknown as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [row] })
    expect(wrapper!.text()).toContain('已退 5 · 已补 2 · 待补 3 米')
    await wrapper!.findAll('button').find(button => button.text() === '登记补回')!.trigger('click')
    expect(body.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('3')
    await body.get('[aria-label="本次数量"]').setValue('1')
    await body.get('[aria-label="缸号批号"]').setValue('NEW-LOT')
    await body.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    expect(api.post).toHaveBeenCalledWith('fabric', expect.objectContaining({ kind: 'SUPPLIER_REPLACEMENT',
      original_id: 'RT-1', quantity: '1', lot: 'NEW-LOT', location_id: 'A01' }))
  })
  it('opens an issue row reversal with the locked original, reason and whole confirmation', async () => {
    const input = { quantity: '2.2', unit: '码', item_name: '紫色布', counterparty: '车间二', source_no: 'ISS-1', allocations: [] } as unknown as WarehouseDocumentInput
    const row = { id: 'ISS-1', kind: 'ISSUE', sequence: 3, business_date: '2026-09-01', actor_name: '仓管', data: input, occurred_at: '' } as WarehouseDocument
    const body = await open('inventory', 'issues', { ...empty(), documents: [row], permissions: { ...empty().permissions, correct: true } })
    await wrapper!.findAll('tbody button').find(button => button.text() === '冲销')!.trigger('click')
    expect(body.get('[aria-label="关联原单"]').attributes('disabled')).toBeDefined()
    expect(body.get<HTMLSelectElement>('[aria-label="关联原单"]').element.value).toBe(row.id)
    expect(body.text()).toContain('2.2 码')
    await body.get('[aria-label="业务依据"]').setValue('数量录错')
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    expect(api.post).not.toHaveBeenCalled()
    await body.get('[aria-label="确认整单冲销"]').setValue(true)
    api.post.mockResolvedValueOnce({ id: 'REV' })
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[0]![1]).toMatchObject({ kind: 'CORRECTION', original_id: row.id, confirmed: true, reason: '数量录错' })
    expect(wrapper!.text()).toContain('库存与关联进度已恢复')
  })
  it('keeps the overview request action and omits the old fabric receipt entry', async () => {
    await open('overview', 'pending')
    expect(wrapper!.text()).toContain('登记领料申请')
    expect(wrapper!.text()).not.toContain('登记实收')
    expect(wrapper!.text()).toContain('只建立申请')
    expect(api.post).not.toHaveBeenCalled()
  })
  it.each(['issues', 'transfers', 'returns'])('keeps the fabric %s toolbar for querying existing records', async view => {
    await open('inventory', view)
    expect(wrapper!.findAll('.warehouse-operation-toolbar button').map(button => button.text())).toEqual(['选择日期范围', '清空筛选'])
    expect(api.post).not.toHaveBeenCalled()
  })
  it.each(['issues', 'movements'])('returns stock from an eligible original issue in %s with locked identity and actual returned quantity', async view => {
    const issue = { id: 'ISS-1', kind: 'ISSUE', sequence: 3, business_date: '2026-09-01', actor_name: '仓管', occurred_at: '', returned_quantity: '0.2',
      data: { material_category: 'FABRIC', quantity: '2.2', unit: '码', item_code: '00012', item_name: '紫色布', counterparty: '车间二', source_no: 'OUT-1', allocations: [] },
    } as WarehouseDocument
    const documents = [issue, { ...issue, id: 'DONE', returned_quantity: '2.2' }, { ...issue, id: 'VOID', reversed: true }, { ...issue, id: 'READONLY', read_only: true }]
    const body = await open('inventory', view, { ...empty(), documents })
    const returns = wrapper!.findAll('tbody button').filter(button => button.text() === '退料')
    expect(returns).toHaveLength(1)
    expect(wrapper!.get('tbody tr').text()).toContain('已退 0.2 · 可退 2 码')
    await returns[0]!.trigger('click')
    expect(api.post).not.toHaveBeenCalled()
    const original = body.get<HTMLSelectElement>('[aria-label="关联原单"]')
    expect(original.element.value).toBe(issue.id)
    expect(original.attributes('disabled')).toBeDefined()
    expect(body.get('[role="dialog"]').text()).toContain('领用方：车间二')
    expect(body.get('[role="dialog"]').text()).toContain('可退 2 码')
    expect(body.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('')
    expect(body.find('[aria-label="物料产品编码"]').exists()).toBe(false)
    expect(body.get('[aria-label="来源单号"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeUndefined()
    await body.get('[aria-label="本次数量"]').setValue('0.3')
    await body.get('[aria-label="目标仓位"]').setValue('一仓／B03')
    expect((body.get('form').element as HTMLFormElement).checkValidity()).toBe(true)
    api.post.mockResolvedValueOnce({ id: 'RETURN-1' })
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[0]).toMatchObject(['fabric', { kind: 'RETURN', original_id: issue.id, counterparty: '车间二', location_id: 'B03', quantity: '0.3', source_no: '', reason: '', allocations: [] }])
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper!.text()).toContain('退料已登记，可在收发记录筛选“车间退料”查看')
  })
  it.each(['issues', 'movements'])('requires existing operate permission to open an issue return in %s', async view => {
    const issue = { id: 'ISS-1', kind: 'ISSUE', sequence: 3, business_date: '2026-09-01', actor_name: '仓管', occurred_at: '',
      data: { quantity: '1', unit: '码', item_name: '白布', allocations: [] },
    } as WarehouseDocument
    const body = await open('inventory', view, { ...empty(), documents: [issue], permissions: { ...empty().permissions, operate: false } })
    const action = wrapper!.findAll('tbody button').find(button => button.text() === '退料')
    if (view === 'movements') {
      expect(action).toBeUndefined()
    } else {
      expect(action!.attributes('disabled')).toBeDefined()
      await action!.trigger('click')
    }
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
  it.each<WarehouseDomain>(['fabric', 'semi'])('issues %s stock directly without a warehouse quality step', async warehouse => {
    api.post.mockResolvedValue({ id: 'quality' })
    const data = { ...empty(), permissions: { read: true, operate: true, quality: true, correct: true } }
    data.stock = [{ id: 'B1', item_code: '00012', item_name: '白布', unit: '码', process_state: '', material_category: 'FABRIC',
      location: 'A01', lot: '01', roll_no: '', quantity: '1', available_quantity: '1', quality_status: 'PENDING_INSPECTION',
      source_no: '', source_document: 'RECEIPT-ID', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }]
    const body = await open('inventory', 'stock', data, warehouse)
    expect(wrapper!.text()).toContain('白布')
    expect(wrapper!.text()).not.toContain('RECEIPT-ID')
    expect(wrapper!.findAll('button').some(button => button.text().includes('质检'))).toBe(false)
    await wrapper!.findAll('button').find(button => button.text() === '出库')!.trigger('click')
    expect(body.get<HTMLSelectElement>('[aria-label="实际批次"]').element.value).toBe('B1')
    if (warehouse === 'fabric') {
      expect(body.get<HTMLSelectElement>('[aria-label="实际批次"]').element.selectedOptions[0]?.text)
        .toBe('白布 · 00012 · A01 · 缸号 01 · 可发 1 码')
    }
    expect(body.get('[aria-label="关联原单"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="来源单号"]').attributes('required')).toBeUndefined()
    const form = body.get('form').element as HTMLFormElement
    expect(form.checkValidity()).toBe(false)
    await body.get('[aria-label="领用方"]').setValue('车间一')
    await body.get('[aria-label="本次数量"]').setValue('0.3')
    expect(form.checkValidity()).toBe(true)
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[0]).toMatchObject([warehouse, { kind: 'ISSUE', batch_id: 'B1', original_id: '', counterparty: '车间一', quantity: '0.3', source_no: '', reason: '', allocations: [] }])
  })
  it.each([
    ['transfers', '登记调仓', 'semi'], ['returns', '登记退料', 'semi'],
    ['processing', '登记加工回货', 'semi'], ['packaging', '代录包装接收回执', 'semi'],
  ] as const)('makes %s notes optional while retaining linked identities', async (view, action, warehouse) => {
    const body = await open('inventory', view, empty(), warehouse)
    await wrapper!.findAll('button').find(button => button.text() === action)!.trigger('click')
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="来源单号"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="本次数量"]').attributes('required')).toBeDefined()
    expect(body.get(view === 'transfers' ? '[aria-label="实际批次"]' : '[aria-label="关联原单"]').attributes('required')).toBeDefined()
  })
  it('allows omitted request purpose but retains source identity', async () => {
    const body = await open('overview', 'pending'); await fillRequest(body)
    await body.get('[aria-label="用途工序"]').setValue('')
    expect(body.get('[aria-label="用途工序"]').attributes('required')).toBeUndefined()
    expect((body.get('form').element as HTMLFormElement).checkValidity()).toBe(true)
    await body.get('[aria-label="来源单号"]').setValue('')
    expect((body.get('form').element as HTMLFormElement).checkValidity()).toBe(false)
  })
  it('shows received material totals and opens a transfer with the exact selected batch', async () => {
    api.post.mockResolvedValue({ id: 'transfer' })
    const batch: WarehouseOperationsWorkspace['stock'][number] = { id: 'B1', item_code: '001', item_name: '紫色布', unit: '码', process_state: '', material_category: 'FABRIC', location: 'A01', lot: '01', roll_no: 'R1', quantity: '1', available_quantity: '1', quality_status: 'PENDING_INSPECTION', source_no: 'DN1', source_document: 'DOC1', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }
    const body = await open('inventory', 'stock', { ...empty(), stock: [batch, { ...batch, id: 'B2', location: 'A02', quantity: '11', available_quantity: '11' }] })
    expect(wrapper!.get('.stock-total-quantity').text()).toContain('12码')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(2)
    await wrapper!.get('[aria-label="库存仓位"]').setValue('A02')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    await wrapper!.findAll('tbody button').find(button => button.text() === '调仓')!.trigger('click')
    expect(body.get<HTMLSelectElement>('[aria-label="实际批次"]').element.value).toBe('B2')
    await body.get('[aria-label="目标仓位"]').setValue('一仓／B03')
    await body.get('[aria-label="本次数量"]').setValue('2')
    expect((body.get('form').element as HTMLFormElement).checkValidity()).toBe(true)
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[0]![1]).toMatchObject({ kind: 'TRANSFER', batch_id: 'B2', location_id: 'B03', location: '一仓／B03', quantity: '2', reason: '' })
  })
  it('retains a required explanation for stock reversal', async () => {
    const receipt = { ...semiRelease, kind: 'RECEIPT' as const }
    const body = await open('receipts', 'history', { ...empty(), documents: [receipt], permissions: { ...empty().permissions, correct: true } }, 'semi')
    await wrapper!.get('tbody tr').findAll('button').find(button => button.text() === '冲销')!.trigger('click')
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeDefined()
    expect(body.text()).toContain('冲销原因（必填）')
    expect(body.get('[aria-label="关联原单"]').attributes('required')).toBeDefined()
  })
  it('locks semi requests from the list and detail, with an exact, usable product/state/unit batch', async () => {
    const request = { ...semiRelease, kind:'REQUEST' as const, data:{ ...semiRelease.data, counterparty:'包装组', source_no:'SF-aabb0123456789abcdef' } }
    const batch = { id:'b', ...request.data, lot:'实物批', location:'A01', quantity:'5', available_quantity:'5', quality_status:'QUALIFIED', received_on:'2026-11-01' } as WarehouseOperationsWorkspace['stock'][number]
    const data = { ...empty(), documents:[request], stock:[batch, { ...batch, id:'wrong-state', process_state:'充棉完成' },
      { ...batch, id:'wrong-unit', unit:'套' }, { ...batch, id:'held', quality_status:'HOLD' as const, available_quantity:'0' }] }
    const body = await open('inventory','pending-issues',data,'semi')
    const findButton = (root: DOMWrapper<Element>, text: string) => root.findAll('button').find(b => b.text() === text)!
    await findButton(wrapper!.get('tbody tr'),'详情').trigger('click'); await flushPromises()
    await findButton(body.get('[role=dialog]'),'办理出库').trigger('click'); await flushPromises()
    let form = body.get('form[role=dialog]')
    expect(form.get('[aria-label="已关联领料申请"]').text()).toContain(request.data.process_state)
    expect(form.find('[aria-label="关联原单"]').exists()).toBe(false)
    expect(form.get('[aria-label="出库批次"]').text()).toContain('实物批')
    expect(form.get<HTMLInputElement>('[aria-label="领用方"]').element.readOnly).toBe(true)
    expect(form.text()).not.toMatch(/SF-aabb0123456789abcdef|放产单用料分配|来源版本|纸单行号/)
    await form.get('[aria-label="本次数量"]').setValue('2')
    api.post.mockResolvedValueOnce({ id:'new' })
    await form.trigger('submit'); await flushPromises()
    expect(api.post).toHaveBeenLastCalledWith('semi', expect.objectContaining({ kind:'ISSUE', original_id:request.id, source_line:'', batch_id:'b', counterparty:'包装组' }))
    api.workspace.mockResolvedValueOnce({ ...data,stock:[] })
    await findButton(body,'刷新').trigger('click'); await flushPromises()
    await findButton(wrapper!.get('tbody tr'),'办理出库').trigger('click'); await flushPromises()
    form = body.get('form[role=dialog]')
    expect(form.text()).toContain('暂无匹配的可出库批次')
    expect(form.get('button[type=submit]').attributes('disabled')).toBeDefined()
    await form.trigger('submit')
    expect(api.post).toHaveBeenCalledTimes(1)
  })

  it('filters the optional request after choosing an issue batch and omits fabric allocations', async () => {
    const request = { ...semiRelease, kind:'REQUEST' as const, data:{ ...semiRelease.data, source_no:'领料单', counterparty:'包装组' } }
    const data = { ...empty(), documents:[request,{ ...request, id:'fulfilled',issued_quantity:'100' },{ ...request,id:'other',data:{ ...request.data,process_state:'已充棉' } }],
      stock:[{ id:'b',...request.data,location:'A01', location_verified:true, available_quantity:'4', quantity:'4' } as WarehouseOperationsWorkspace['stock'][number]] }
    const body = await open('inventory','pending-issues',data,'semi')
    await wrapper!.findAll('button').find(b => b.text() === '登记出库')!.trigger('click')
    const form = body.get('form[role=dialog]')
    await form.get('[aria-label="实际批次"]').setValue('b')
    expect(form.get('[aria-label="关联原单"]').findAll('option').map(option=>option.attributes('value'))).toEqual(['', request.id])
    expect(form.text()).not.toContain('放产单用料分配')
  })

  it('updates product defaults on reselection and preserves edits even if the intervening product has the same defaults', async () => {
    const records = ['件','套','双'].map((name,i) => ({ id:'u'+i, kind:'UNIT', code:'u'+i,name,status:'ACTIVE' }))
    const products = records.map((unit,i) => ({ id:'p'+i, kind:'PRODUCT',code:'p'+i,name:'产品'+i,unit_code:unit.code,part:'部位'+i,style_no:'货号'+i,status:'ACTIVE' }))
    const body = await open('receipts','pending',{...empty(),order_progress:[],master_records: [...records,...products] as WarehouseOperationsWorkspace['master_records']},'semi')
    await wrapper!.findAll('button').find(b=>b.text()==='登记放产明细')!.trigger('click')
    const form = body.get('form[role=dialog]')
    const product = form.get('[aria-label="物料产品编码"]')
    await product.setValue('p0'); await product.trigger('change')
    const unit = form.get<HTMLInputElement>('[aria-label="原单位"]')
    expect(unit.element.value).toBe('件')
    await unit.setValue('套')
    await product.setValue('p1'); await product.trigger('change')
    await product.setValue('p2'); await product.trigger('change')
    expect(unit.element.value).toBe('套')
    expect(form.get<HTMLInputElement>('[aria-label="货号 / 款号"]').element.value).toBe('货号2')
    expect(form.get<HTMLInputElement>('[placeholder="如头、身体、衣服"]').element.value).toBe('部位2')
  })

  it('keeps a manually edited paper line until reopening the receipt', async () => {
    const receipt = { ...semiRelease, kind:'RECEIPT' as const, data:{ ...semiRelease.data, source_system:'MANUAL', source_no:'0009', source_line:'2' } }
    const body = await open('receipts','history',{ ...empty(),documents:[receipt] },'semi')
    const create = async () => {
      await wrapper!.findAll('button').find(b => b.text() === '登记实收')!.trigger('click')
      await flushPromises()
      return body.get('form[role=dialog]')
    }
    let form = await create()
    expect(form.find('[aria-label="来源版本"]').exists()).toBe(false)
    await form.get('[aria-label="来源单号"]').setValue('0009')
    expect(form.get<HTMLInputElement>('[aria-label="纸单行号"]').element.value).toBe('3')
    await form.get('[aria-label="纸单行号"]').setValue('A-9')
    await form.get('[aria-label="来源单号"]').setValue('0010')
    expect(form.get<HTMLInputElement>('[aria-label="纸单行号"]').element.value).toBe('A-9')
    vi.spyOn(window,'confirm').mockReturnValue(true)
    await form.trigger('keydown',{ key:'Escape' }); await flushPromises()
    form = await create()
    await form.get('[aria-label="来源单号"]').setValue('0010')
    expect(form.get<HTMLInputElement>('[aria-label="纸单行号"]').element.value).toBe('1')
  })

  it('retains the full booking context and original inputs on a paged movement conflict', async () => {
    const batch = { id:'b',...semiRelease.data,location:'A01',location_verified:true,available_quantity:'4',quantity:'4' } as WarehouseOperationsWorkspace['stock'][number]
    const state = { ...empty(), stock:[batch] }
    const body = await open('inventory','movements',state,'semi')
    await wrapper!.findAll('button').find(b=>b.text()==='快捷登记')!.trigger('keydown',{key:'ArrowDown'}); await flushPromises()
    await body.findAll('[role=menuitem]').find(item=>item.text()==='登记调仓')!.trigger('click'); await flushPromises()
    const form = body.get('form[role=dialog]')
    await form.get('[aria-label="实际批次"]').setValue('b')
    await form.get('[aria-label="目标仓位"]').setValue('一仓／A02')
    await form.get('[aria-label="本次数量"]').setValue('2')
    api.post.mockRejectedValueOnce({isAxiosError:true,response:{status:409,data:{detail:'版本变化'}}})
    api.workspace.mockResolvedValueOnce({...state,revision:4})
    await form.trigger('submit'); await flushPromises()
    expect(form.get('button[type=submit]').attributes('disabled')).toBeUndefined()
    expect(form.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('2')
    api.post.mockResolvedValueOnce({id:'done'})
    await form.trigger('submit'); await flushPromises()
    expect(api.post).toHaveBeenLastCalledWith('semi',expect.objectContaining({kind:'TRANSFER',batch_id:'b',quantity:'2',location_id:'A02',expected_revision:4}))
    expect(api.post.mock.calls[0]![1].request_id).not.toBe(api.post.mock.calls[1]![1].request_id)
  })

  it('keeps movement actions in two stable slots and exposes registration only to operators', async () => {
    const issue = { ...semiRelease,kind:'ISSUE' as const }, transfer = { ...issue,id:'move',kind:'TRANSFER' as const }
    const data = { ...empty(), documents:[issue,transfer], permissions:{ ...empty().permissions,correct:true } }
    const body = await open('inventory','movements',data,'semi')
    const rows = wrapper!.findAll('tbody tr')
    expect(rows.map(row=>row.findAll('button').map(b=>b.text()))).toEqual([['退料','详情'],['详情']])
    const trigger = wrapper!.findAll('button').find(b=>b.text() === '快捷登记')!
    await trigger.trigger('keydown',{ key:'ArrowDown' }); await flushPromises()
    expect(body.findAll('[role="menuitem"]').map(item=>item.text())).toEqual(['登记出库','登记调仓','登记退料'])
    await body.get('[role="menu"]').trigger('keydown',{ key:'Escape' }); await flushPromises()
    await rows[1]!.get('button').trigger('click'); await flushPromises()
    expect(body.get('[role=dialog]').findAll('button').some(b=>b.text()==='冲销')).toBe(true)
    wrapper!.unmount()
    await open('inventory','movements',{ ...data,permissions:{ ...data.permissions,operate:false,correct:false } },'semi')
    expect(wrapper!.findAll('button').some(b=>b.text()==='快捷登记')).toBe(false)
    expect(wrapper!.findAll('tbody tr').every(row=>row.findAll('button').map(b=>b.text()).join()==='详情')).toBe(true)
  })

  it('keeps original identifiers and submits an actual source-bound request', async () => {
    api.post.mockResolvedValue({ id: 'new' })
    const body = await open('overview', 'pending')
    await fillRequest(body)
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    const input = api.post.mock.calls[0]![1] as WarehouseDocumentInput
    expect(input).toMatchObject({ factory_id: 'huakang-c', item_code: '00012', kind: 'REQUEST', quantity: '0.3', expected_revision: 3, source_no: 'REQ-0001', allocations: [] })
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper!.text()).toContain('单据已保存')
  })
  it('freezes unknown outcomes and retries the exact same id and body', async () => {
    api.post.mockRejectedValueOnce(new Error('network disconnected')).mockResolvedValueOnce({ id: 'new' })
    const body = await open('overview', 'pending'); await fillRequest(body)
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    const first = JSON.parse(JSON.stringify(api.post.mock.calls[0]![1]))
    expect(body.get('fieldset').attributes('disabled')).toBeDefined()
    expect(body.text()).toContain('用原内容重试')
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[1]![1]).toEqual(first)
  })
  it('retries frozen return content even after the destination location category changes', async () => {
    api.post.mockRejectedValueOnce(new Error('network disconnected')).mockResolvedValueOnce({ id: 'returned' })
    const state = empty()
    state.documents = [{ id: 'ISS-1', kind: 'ISSUE', sequence: 3, business_date: '2026-09-01', actor_name: '仓管', occurred_at: '',
      data: { material_category: 'FABRIC', quantity: '2', unit: '码', item_code: 'M1', item_name: '布料', counterparty: '车间', source_no: 'OUT-1', allocations: [] },
    } as WarehouseDocument]
    const body = await open('inventory', 'movements', state)
    await wrapper!.findAll('tbody button').find(button => button.text() === '退料')!.trigger('click')
    await body.get('[aria-label="本次数量"]').setValue('1')
    await body.get('[aria-label="目标仓位"]').setValue('一仓／A01')
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    const first = JSON.parse(JSON.stringify(api.post.mock.calls[0]![1]))
    expect(first).toMatchObject({ kind: 'RETURN', original_id: 'ISS-1', location_id: 'A01', quantity: '1' })
    state.locations![0]!.category = 'THREAD'
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[1]![1]).toEqual(first)
  })
  it('does not expose quality confirmation as an ordinary receiving action', async () => {
    await open('inventory', 'stock')
    expect(wrapper!.findAll('button').some(button => button.text().includes('质检'))).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
  it('keeps legacy receipt movements while excluding requests and quality from the stock ledger', async () => {
    const input = { quantity: '2.2', unit: '码', source_no: 'OLD-DN', allocations: [] } as unknown as WarehouseDocumentInput
    const legacy = { id: 'OLD-BATCH', kind: 'RECEIPT', sequence: 0, business_date: '2026-09-01', actor_name: '仓管', data: input, occurred_at: '', read_only: true } as WarehouseDocument
    await open('inventory', 'movements', { ...empty(), original_receipts: [legacy], documents: [{ ...legacy, id: 'REQ', kind: 'REQUEST', data: { ...input, source_no: 'REQUEST-HIDDEN' } }] })
    expect(wrapper!.text()).toContain('OLD-DN')
    expect(wrapper!.text()).not.toContain('REQUEST-HIDDEN')
  })
  it('does not turn a failed read into an empty-stock success', async () => {
    const body = await open(); api.workspace.mockRejectedValueOnce(new Error('connection failed'))
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    expect(body.find('[role="alert"]').exists()).toBe(true)
    expect(wrapper!.text()).not.toContain('暂无业务记录')
  })
  it('keeps decimal progress exact', () => {
    expect(remaining('0.3', '0.1')).toBe('0.2')
    expect(sumQuantities(['0.1', '0.2'])).toBe('0.3')
    expect(sumQuantities(['1', '11'])).toBe('12')
    expect(sumQuantities(['9007199254740992', '1.000001'])).toBe('9007199254740993.000001')
    expect(documentProgress({ kind: 'REQUEST', data: { quantity: '0.3', unit: '码' }, issued_quantity: '0.1' } as WarehouseDocument)).toContain('待发 0.2 码')
  })
  it('describes return reversals as removing returned stock instead of restoring issued stock', () => {
    const correction = (kind: string) => documentProgress({kind:'CORRECTION',data:{reversed_kind:kind,quantity:'1.25',unit:'米'}} as WarehouseDocument)
    expect(correction('RETURN')).toBe('冲销退料入库，扣回库存 1.25 米')
    expect(correction('RECEIPT')).toContain('入库，扣回库存')
    expect(correction('ISSUE')).toContain('发出，恢复库存')
    expect(correction('TRANSFER')).toContain('移库，退回原仓位')
  })
  it('keeps legacy quantities visible but requires explicit location reconciliation', async () => {
    const data = empty(); data.permissions.correct = true
    data.stock = [{ id: 'OLD', item_code: '001', item_name: '旧布料', unit: '码', process_state: '', material_category: 'FABRIC',
      location: '随手填的仓位', location_id: '', location_verified: false, lot: '01', roll_no: '', quantity: '12', available_quantity: '0', quality_status: 'HOLD',
      source_no: 'DN1', source_document: 'ORIGINAL', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }]
    const body = await open('inventory', 'stock', data)
    expect(wrapper!.get('.stock-total-quantity').text()).toContain('12码')
    expect(wrapper!.text()).toContain('仓位待核实')
    expect(wrapper!.findAll('tbody button').some(button => button.text() === '出库')).toBe(false)
    await wrapper!.findAll('button').find(button => button.text() === '核实仓位')!.trigger('click')
    expect(body.get<HTMLSelectElement>('[aria-label="实际批次"]').element.value).toBe('OLD')
    expect(body.find('[aria-label="本次数量"]').exists()).toBe(false)
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeDefined()
    await body.get('[aria-label="目标仓位"]').setValue('一仓／A01')
    await body.get('[aria-label="业务依据"]').setValue('现场核实')
    await body.get('input[type="checkbox"][required]').setValue(true)
    api.post.mockResolvedValue({ id: 'BIND' })
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.post.mock.calls[0]![1]).toMatchObject({ kind: 'LOCATION_BIND', batch_id: 'OLD', location_id: 'A01', quantity: '', confirmed: true, reason: '现场核实' })
  })
  it('blocks receiving when no formal location exists', async () => {
    const data = empty(); data.locations = []
    const body = await open('receipts', 'receipts', data, 'semi')
    await wrapper!.findAll('button').find(button => button.text() === '登记实收')!.trigger('click')
    expect(body.text()).toContain('没有可用仓位')
    expect(body.findAll('button').find(button => button.text() === '确认保存')!.attributes('disabled')).toBeDefined()
    await body.get('form').trigger('submit')
    expect(api.post).not.toHaveBeenCalled()
  })
  it('validates each selected stock row and retries bulk issue with the exact frozen request', async () => {
    const batch = { id: 'B1', item_code: '001', item_name: '白布', unit: '码', process_state: '', material_category: 'FABRIC' as const,
      location: 'A01', lot: '1', roll_no: '', quantity: '10', available_quantity: '10', quality_status: 'QUALIFIED' as const,
      source_no: 'DN1', source_document: 'DOC1', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }
    const body = await open('inventory', 'stock', { ...empty(), stock: [batch, { ...batch, id: 'B2', quantity: '2' }] })
    await wrapper!.get('[aria-label="选择库存 B1"]').setValue(true)
    await wrapper!.get('[aria-label="选择库存 B2"]').setValue(true)
    await wrapper!.findAll('button').find(button => button.text() === '登记所选库存出库')!.trigger('click')
    await body.get('[aria-label="批量领用方"]').setValue('车间一')
    await body.get('[aria-label="本次出库数量 B1"]').setValue('3')
    await body.get('[aria-label="本次出库数量 B2"]').setValue('3')
    await body.get('form').trigger('submit'); expect(api.bulkIssue).not.toHaveBeenCalled()
    await body.get('[aria-label="本次出库数量 B2"]').setValue('1')
    api.bulkIssue.mockRejectedValueOnce(new Error('lost response')).mockResolvedValueOnce([])
    await body.get('form').trigger('submit'); await flushPromises()
    const first = JSON.parse(JSON.stringify(api.bulkIssue.mock.calls[0]![1]))
    expect(body.get('fieldset').attributes('disabled')).toBeDefined()
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.bulkIssue.mock.calls[1]![1]).toEqual(first)
    expect(first.items).toEqual([{ batch_id: 'B1', quantity: '3', counterparty: '' }, { batch_id: 'B2', quantity: '1', counterparty: '' }])
    expect(body.find('[aria-label="批量出库"]').exists()).toBe(false)
  })
  it('refreshes a conflicting bulk issue without discarding entered quantities', async () => {
    const batch = { id: 'B1', item_code: '001', item_name: '白布', unit: '码', process_state: '', material_category: 'FABRIC' as const,
      location: 'A01', location_id: 'A01', location_verified: true, lot: '1', roll_no: '', quantity: '10', available_quantity: '10', quality_status: 'QUALIFIED' as const,
      source_no: 'DN1', source_document: 'DOC1', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }
    const body = await open('inventory', 'stock', { ...empty(), stock: [batch] })
    await wrapper!.get('[aria-label="选择库存 B1"]').setValue(true)
    await wrapper!.findAll('button').find(button => button.text() === '登记所选库存出库')!.trigger('click')
    await body.get('[aria-label="批量领用方"]').setValue('车间一')
    await body.get('[aria-label="本次出库数量 B1"]').setValue('3')
    api.bulkIssue.mockRejectedValueOnce({ response: { status: 409 } }).mockResolvedValueOnce([])
    api.workspace.mockResolvedValue({ ...empty(), revision: 8, stock: [{ ...batch, quantity: '2', available_quantity: '2' }] })
    await body.get('form').trigger('submit'); await flushPromises()
    expect(body.get<HTMLInputElement>('[aria-label="本次出库数量 B1"]').element.value).toBe('3')
    expect(body.text()).toContain('已保留填写内容')
    await body.get('form').trigger('submit'); expect(api.bulkIssue).toHaveBeenCalledTimes(1)
    await body.get('[aria-label="本次出库数量 B1"]').setValue('2')
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.bulkIssue.mock.calls[1]![1]).toMatchObject({ expected_revision: 8, items: [{ batch_id: 'B1', quantity: '2' }] })
  })
})


describe('warehouse uncertain outcome recovery',()=>{
  it.each([401,403,409])('retains the original request after uncertain retry %s',async status=>{
    api.post.mockRejectedValueOnce(new Error('timeout')).mockRejectedValueOnce({isAxiosError:true,response:{status}}).mockResolvedValueOnce({id:'ok'})
    const body=await open('overview','');await fillRequest(body)
    await body.get('form').trigger('submit');await flushPromises()
    const original=structuredClone(api.post.mock.calls[0]![1])
    await body.get('form').trigger('submit');await flushPromises()
    expect(body.get('fieldset').attributes('disabled')).toBeDefined()
    await body.get('form').trigger('submit');await flushPromises()
    expect(api.post.mock.calls[2]![1]).toEqual(original)
  })
  it.each(['committed','abandoned'])('resolves uncertain %s results through the server',async state=>{
    api.post.mockRejectedValueOnce(new Error('timeout'));api.recover.mockResolvedValue({state})
    const body=await open('overview','');await fillRequest(body)
    await body.get('form').trigger('submit');await flushPromises()
    const original=structuredClone(api.post.mock.calls[0]![1])
    await body.findAll('button').find(b=>b.text()==='核对保存结果／停止未执行操作')!.trigger('click');await flushPromises()
    expect(api.recover).toHaveBeenCalledWith('fabric',original)
    if(state==='committed')expect(body.find('form').exists()).toBe(false)
    else{expect(body.get('[aria-label="本次数量"]').element).toHaveProperty('value','0.3');expect(body.get('fieldset').attributes('disabled')).toBeUndefined()}
  })
})
