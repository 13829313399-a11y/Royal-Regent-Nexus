import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { parseDate } from '@internationalized/date'
import { createPinia } from 'pinia'
import { fabricApprovalsApi } from '@/api/fabricApprovals'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import Workspace from '../WarehouseOperationsWorkspace.vue'
import { documentProgress, remaining, sumQuantities } from '../operations'
import type { WarehouseDocument, WarehouseDocumentInput, WarehouseDomain, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'

const api = vi.hoisted(() => ({ workspace: vi.fn(), post: vi.fn(), recover: vi.fn(), bulkIssue: vi.fn(), issueFabricStockBatches: vi.fn(), cuttingReturnLimit: vi.fn() }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: api }))
let wrapper: VueWrapper | undefined
const empty = (): WarehouseOperationsWorkspace => ({ revision: 3, locations: ['A01', 'A02', 'B03'].map(code => ({ id: code, warehouse: '一仓', code, label: `一仓／${code}`, status: 'ACTIVE', revision: 1, category: 'FABRIC' })), stock: [], documents: [], permissions: { read: true, operate: true, quality: false, correct: false } })
async function open(section = 'inventory', view = 'pending-issues', data = empty(), warehouse: WarehouseDomain = 'fabric') {
  data.stock = data.stock.map(row => ({ location_id: row.location, location_verified: true, location_status: 'ACTIVE', ...row }))
  api.workspace.mockResolvedValue(data)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: Workspace, props: { warehouse, section, view } },
    { path: '/modules/pmc-warehouse/fabric-warehouse/receipts', component: { template: '<div />' } },
  ] })
  await router.push('/'); await router.isReady()
  wrapper = mount(Workspace, { props: { warehouse, section, view }, global: { plugins: [router, createPinia()] }, attachTo: document.body })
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
  it('refreshes fabric movements beside export without clearing filters and allows retry after failure', async () => {
    await open('inventory', 'movements')
    const refresh = () => wrapper!.findAll('button').filter(button => button.text() === '刷新')
    const toolbar = wrapper!.get('.warehouse-operation-toolbar')
    expect(refresh()).toHaveLength(1)
    expect(toolbar.findAll('button').map(button => button.text())).toContain('刷新')
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('ISSUE')
    await flushPromises()
    api.workspace.mockRejectedValueOnce(new Error('加载失败'))
    await refresh()[0]!.trigger('click')
    await flushPromises()
    expect(wrapper!.find('.warehouse-operation-toolbar').exists()).toBe(false)
    expect(refresh()).toHaveLength(1)
    await refresh()[0]!.trigger('click')
    await flushPromises()
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe('ISSUE')
    expect(refresh()).toHaveLength(1)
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
    expect(wrapper!.get('tbody').text()).toContain('交接原单二')
    expect(wrapper!.get('tbody').text()).not.toContain('交接原单一')
    calendar.vm.$emit('update:modelValue', { start: undefined, end: undefined })
    await flushPromises()
    expect(wrapper!.get('tbody').findAll('tr')).toHaveLength(2)
    expect(api.post).not.toHaveBeenCalled()
  })

  it('opens linked semi receipt with the correct release line and separate physical evidence', async () => {
    api.post.mockResolvedValueOnce({ id: 'RECEIPT-1' })
    const body = await open('orders', 'progress', { ...empty(), documents: [semiRelease], order_progress: [semiProgress] }, 'semi')
    expect(api.workspace).toHaveBeenCalledWith('semi', false, true)
    await wrapper!.get('[aria-label="查找订单进度"]').setValue('JP-TEST 2606HK')
    expect(wrapper!.get('tbody').text()).toContain('待收 20 件')
    await wrapper!.get('[aria-label="实收进度筛选"]').setValue('extra')
    expect(wrapper!.get('[role="status"]').text()).toContain('暂无符合条件的记录')
    await wrapper!.get('[aria-label="实收进度筛选"]').setValue('pending')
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
    expect(body.get('[role="dialog"]').text()).toContain('订单进度 · JP-TEST')
  })

  it('shows release evidence to read-only staff and pins a processing return to its send for operators', async () => {
    const send = {
      ...semiRelease, id: 'SEND-1', kind: 'PROCESS_SEND', consumed_quantity: '4', returned_quantity: '2',
      data: { ...semiRelease.data, release_id: semiRelease.id, source_no: 'PROCESS-42', quantity: '10' },
      batch_snapshot: { unit: '件' },
    } as WarehouseDocument
    const view = { ...empty(), documents: [send, semiRelease], order_progress: [{ ...semiProgress, document_ids: [send.id] }] }
    view.permissions.operate = false
    const body = await open('orders', 'progress', view, 'semi')
    const openTrace = () => wrapper!.findAll('button').find(button => button.text() === '查看进度')!.trigger('click')
    expect(wrapper!.findAll('button').some(button => button.text() === '登记放产明细')).toBe(false)
    await openTrace()
    const trace = body.get('[role="dialog"]')
    expect(trace.text()).toContain('PROCESS-42')
    expect(trace.findAll('button').some(button => button.text() === '登记回货')).toBe(false)
    await trace.get('[aria-label="关闭订单进度"]').trigger('click')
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
    const partialRow = wrapper!.findAll('tbody tr').find(row => row.text().includes('CUT-1'))!
    expect(partialRow.findAll('button').map(button => button.text())).toEqual(['关闭未发余量', '办理出库', '详情'])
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
  it('opens the same stock-ledger issue form for roll and no-roll rows and selects batches in its field', async () => {
    const batch: WarehouseOperationsWorkspace['stock'][number] = {
      id: 'stock-roll', item_code: 'STOCK-QA', item_name: '同料库存', unit: '码', process_state: '', material_category: 'FABRIC',
      location: 'A01', lot: '001', roll_no: 'R001', physical_roll: true, quantity: '12', available_quantity: '12',
      quality_status: 'QUALIFIED', source_no: 'STOCK-001', source_document: 'receipt', received_on: '2026-10-01',
      counterparty: '供应商', production_no: '',
    }
    const second = { ...batch, id: 'stock-no-roll', source_no: 'STOCK-002', location: 'A02', lot: '002',
      roll_no: '', physical_roll: false, quantity: '8', available_quantity: '8' }
    const body = await open('inventory', 'stock', { ...empty(), stock: [
      batch, second, { ...second, id: 'different-unit', source_no: 'STOCK-003', lot: '003', unit: '米' },
    ] })
    const openIssue = async (number: string) => {
      const row = wrapper!.findAll('tbody tr').find(row => row.text().includes(number))!
      await row.findAll('button').find(button => button.text() === '出库')!.trigger('click')
      return body.get('form[aria-label="登记出库"]')
    }

    let form = await openIssue('STOCK-002')
    expect(form.get('[aria-label="出库批次"]').text()).toContain('缸号 002')
    expect(form.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('')
    await form.get('header button').trigger('click')

    const rollRow = wrapper!.findAll('tbody tr').find(row => row.text().includes('STOCK-001'))!
    const detailButton = rollRow.findAll('button').find(button => button.text() === '详情')!
    detailButton.element.focus()
    await detailButton.trigger('click')
    await body.findAll('[role="dialog"] button').find(button => button.text() === '办理出库')!.trigger('click')
    const fromDetail = body.get('form[aria-label="登记出库"]')
    expect(fromDetail.get('[aria-label="出库批次"]').text()).toContain('卷号 R001')
    expect(fromDetail.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('')
    await fromDetail.get('header button').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(detailButton.element))
    expect(api.post).not.toHaveBeenCalled()

    form = await openIssue('STOCK-001')
    expect(form.get('[aria-label="出库批次"]').text()).toContain('卷号 R001')
    expect(form.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('')
    expect(form.find('[aria-label="逐批实发数量"]').exists()).toBe(false)
    await form.get('[aria-label="出库批次"]').trigger('click')
    await form.get('[aria-label="可选出库批次"] input:not(:disabled)').trigger('keydown', { key: 'Escape' })
    expect(form.find('[aria-label="可选出库批次"]').exists()).toBe(false)
    expect(form.get('[aria-label="出库批次"]').attributes('aria-expanded')).toBe('false')
    await form.get('[aria-label="出库批次"]').trigger('click')
    const options = form.get('[aria-label="可选出库批次"]')
    expect(options.text()).toContain('缸号 001')
    expect(options.text()).toContain('缸号 002')
    expect(options.text()).not.toContain('缸号 003')
    const chooseSecond = options.findAll('label').find(label => label.text().includes('缸号 002'))!
    await chooseSecond.get('input').setValue(true)
    expect(form.find('[aria-label="本次数量"]').exists()).toBe(false)
    const firstQuantity = form.get<HTMLInputElement>('[aria-label="第 1 批实发数量"]')
    const secondQuantity = form.get<HTMLInputElement>('[aria-label="第 2 批实发数量"]')
    await firstQuantity.setValue('5')
    await secondQuantity.setValue('9')
    const recipient = form.get<HTMLSelectElement>('select[aria-label="领用方"]')
    const purpose = form.get<HTMLSelectElement>('select[aria-label="领用用途"]')
    expect(recipient.element.required).toBe(true)
    expect(purpose.element.required).toBe(false)
    expect(Array.from(purpose.element.options, option => option.text)).toEqual(['不填写', '生产领料', '补料', '打样', '返工', '其他（手填）'])
    await recipient.setValue('车间')
    await purpose.setValue('__manual__')
    await form.get('[aria-label="手填领用用途"]').setValue('特急补裁')
    await purpose.setValue('返工')
    expect(form.find('[aria-label="手填领用用途"]').exists()).toBe(false)
    await purpose.setValue('__manual__')
    expect(form.get<HTMLInputElement>('[aria-label="手填领用用途"]').element.value).toBe('特急补裁')
    const destinationSelect = form.findAll('select').find(select => select.element.textContent?.includes('发印尼'))!
    await destinationSelect.setValue('INDONESIA')
    await form.trigger('submit')
    expect(secondQuantity.attributes('aria-invalid')).toBe('true')
    expect(firstQuantity.element.value).toBe('5')
    expect(secondQuantity.element.value).toBe('9')
    expect(api.post).not.toHaveBeenCalled()
    expect(api.issueFabricStockBatches).not.toHaveBeenCalled()
    await secondQuantity.setValue('3')
    api.issueFabricStockBatches.mockResolvedValueOnce({ documents: [{ id: 'issued' }] })
    await form.trigger('submit'); await flushPromises()
    expect(api.issueFabricStockBatches).toHaveBeenCalledOnce()
    expect(api.issueFabricStockBatches).toHaveBeenCalledWith(expect.objectContaining({
      counterparty: '车间', purpose: '特急补裁', issue_destination: 'INDONESIA',
      items: [
        expect.objectContaining({ batch_id: 'stock-roll', quantity: '5' }),
        expect.objectContaining({ batch_id: 'stock-no-roll', quantity: '3' }),
      ],
    }))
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
    const linkedRecipient = body.get<HTMLInputElement>('input[aria-label="领用方"]')
    expect(linkedRecipient.element.value).toBe('裁床组')
    expect(linkedRecipient.element.readOnly).toBe(true)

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
    expect(issueRow.text()).not.toContain('冲销')
    await wrapper!.vm.$router.push('/?record=OP-1'); await flushPromises()
    const dialog = body.get('[role="dialog"]')
    expect(dialog.get('h2').text()).toBe('入库详情')
    expect(dialog.get('[aria-label="业务概览"]').text()).toContain('本笔入库10 码')
    expect(dialog.text()).toContain('DN-1')
    expect(dialog.text()).not.toContain('冲销本笔入库')
    const originalLink = dialog.get('a[href*="view=history"]')
    expect(originalLink.text()).toBe('查看入库单详情')
    expect(originalLink.attributes('href')).toContain('view=history&receipt=FM-1')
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
      expect(wrapper!.findAll('tbody button').map(button => button.text())).toEqual(state === 'PENDING' ? ['办理出库', '详情'] : ['详情'])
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
  it('checks the original before applying and opens only the blocking return, even with duplicate paper numbers', async () => {
    const approve = vi.spyOn(fabricApprovalsApi, 'post').mockRejectedValue(new Error('不应提交'))
    const issue = { id: 'FB-issue', kind: 'ISSUE', sequence: 5, business_date: '2026-09-01', actor_name: '仓管', occurred_at: '',
      data: { quantity: '10', item_name: '松绿细斜布', unit: '码', source_no: 'ISS10', counterparty: '车缝部', allocations: [] } } as WarehouseDocument
    const returned = { ...issue, id: 'FB-return', kind: 'RETURN', sequence: 6, data: { ...issue.data, source_no: 'RT2',
      original_id: issue.id, location: '二仓／A02', quantity: '2' } } as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [issue] })
    const latest = { ...empty(), revision: 7, documents: [issue, returned, { ...returned, id: 'FB-other', reversed: true }],
      correction_check: { original_id: issue.id, reason: '暂不能冲销出库，请先核对以下记录。',
        blockers: [{ movement_id: returned.id, name: '退料', hint: '请先核对并冲销退料。' }] } }
    api.workspace.mockResolvedValue(latest)
    await wrapper!.findAll('tbody button').find(b => b.text() === '详情')!.trigger('click')
    await flushPromises()
    await body.get('[role="dialog"]').findAll('button').find(b => b.text() === '申请冲销原单')!.trigger('click')
    await flushPromises()
    expect(api.workspace).toHaveBeenLastCalledWith('fabric', true, false, issue.id)
    const panel = body.get('[aria-label="冲销受阻"]')
    expect(panel.text()).toMatch(/退料\s*2\s*码/)
    expect(panel.text()).toContain('二仓／A02')
    expect(panel.text()).toContain('RT2')
    expect(panel.text()).not.toContain('FB-other')
    expect(body.find('form button[type="submit"]').exists()).toBe(false)
    await body.get('form[role="dialog"]').trigger('submit')
    await panel.findAll('button').find(b => b.text() === '查看退料')!.trigger('click')
    await flushPromises()
    expect(wrapper!.vm.$router.currentRoute.value.query.record).toBe(returned.id)
    expect(body.findAll('[role="dialog"]')).toHaveLength(1)
    expect(body.get('[role="dialog"]').text()).toContain('退料详情')
    await body.get('[role="dialog"]').findAll('button').find(b => b.text() === '返回原出库单')!.trigger('click')
    await flushPromises()
    expect(wrapper!.vm.$router.currentRoute.value.query.record).toBe(issue.id)
    expect(body.get('[role="dialog"]').text()).toContain('出库详情')
    expect(api.post).not.toHaveBeenCalled()
    expect(approve).not.toHaveBeenCalled()
  })
  it('fails closed on a missing check, then rechecks a stale direct correction without reposting it', async () => {
    const row = { id: 'FB-move', kind: 'TRANSFER', sequence: 1, business_date: '2026-09-01', actor_name: '仓管', occurred_at: '',
      data: { quantity: '8', unit: '米', item_name: '紫布', location: 'B03', allocations: [] } } as WarehouseDocument
    const current = { ...empty(), documents: [row], permissions: { ...empty().permissions, correct: true } }
    const body = await open('inventory', 'movements', current)
    await wrapper!.findAll('tbody button').find(b => b.text() === '详情')!.trigger('click')
    await flushPromises()
    api.workspace.mockRejectedValueOnce(new Error('读取失败'))
    await body.get('[role="dialog"]').findAll('button').find(b => b.text() === '冲销原单')!.trigger('click')
    await flushPromises()
    expect(body.find('[aria-label="确认整单冲销"]').exists()).toBe(false)
    await body.get('form[role="dialog"]').trigger('submit')
    expect(api.post).not.toHaveBeenCalled()
    const clear = { ...current, revision: 4, correction_check: { original_id: row.id, reason: '', blockers: [] } }
    const retry = () => body.get('[aria-label="冲销受阻"]').findAll('button').find(b => b.text() === '重新核对')!.trigger('click')
    api.workspace.mockResolvedValueOnce(clear)
    await retry()
    await flushPromises()
    await body.get('[aria-label="业务依据"]').setValue('调错仓位')
    await body.get('[aria-label="确认整单冲销"]').setValue(true)
    api.post.mockRejectedValueOnce({ isAxiosError: true, response: { status: 409, data: { detail: '记录已变化' } } })
    api.workspace.mockResolvedValueOnce({ ...current, revision: 5, documents: [row, { ...row, id: 'FB-next', kind: 'ISSUE' }],
      correction_check: { original_id: row.id, reason: '暂不能冲销调仓', blockers: [{ movement_id: 'FB-next', name: '出库', hint: '请先核对出库' }] } })
    await body.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    expect(api.post).toHaveBeenCalledWith('fabric', expect.objectContaining({ expected_revision: 4, original_id: row.id }))
    expect(body.get('[aria-label="冲销受阻"]').text()).toContain('查看出库')
    api.workspace.mockResolvedValueOnce({ ...clear, revision: 6 })
    await retry()
    await flushPromises()
    expect(body.get<HTMLTextAreaElement>('[aria-label="业务依据"]').element.value).toBe('调错仓位')
    expect(body.get<HTMLInputElement>('[aria-label="确认整单冲销"]').element.checked).toBe(false)
    expect(api.post).toHaveBeenCalledTimes(1)
  })
  it('opens a movement reversal from details with the locked original, reason and whole confirmation', async () => {
    const input = { quantity: '2.2', unit: '码', item_name: '紫色布', counterparty: '车间二', source_no: 'ISS-1', allocations: [] } as unknown as WarehouseDocumentInput
    const row = { id: 'ISS-1', kind: 'ISSUE', sequence: 3, business_date: '2026-09-01', actor_name: '仓管', data: input, occurred_at: '' } as WarehouseDocument
    const body = await open('inventory', 'movements', { ...empty(), documents: [row], permissions: { ...empty().permissions, correct: true } })
    api.workspace.mockResolvedValueOnce({ ...empty(), documents: [row], permissions: { ...empty().permissions, correct: true },
      correction_check: { original_id: row.id, reason: '', blockers: [] } })
    expect(wrapper!.get('tbody').text()).not.toContain('冲销')
    await wrapper!.findAll('tbody button').find(button => button.text() === '详情')!.trigger('click')
    await flushPromises()
    await body.get('[role="dialog"]').findAll('button').find(button => button.text() === '冲销原单')!.trigger('click')
    await flushPromises()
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
    const quantity = body.get('[aria-label="本次数量"]')
    await quantity.setValue('2.000001')
    expect(body.get('#return-quantity-error').text()).toContain('最多可退 2 码')
    expect(body.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await body.get('form').trigger('submit')
    expect(api.post).not.toHaveBeenCalled()
    await quantity.setValue('2')
    expect(body.find('#return-quantity-error').exists()).toBe(false)
    expect(body.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    await quantity.setValue('0.3')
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
    if (warehouse === 'fabric') {
      expect(body.get('[aria-label="出库批次"]').text()).toBe('白布 · 00012 · A01 · 缸号 01 · 可发 1 码')
    } else {
      expect(body.get<HTMLSelectElement>('[aria-label="实际批次"]').element.value).toBe('B1')
    }
    expect(body.get('[aria-label="关联原单"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeUndefined()
    expect(body.get('[aria-label="来源单号"]').attributes('required')).toBeUndefined()
    const form = body.get('form').element as HTMLFormElement
    expect(form.checkValidity()).toBe(false)
    await body.get('[aria-label="本次数量"]').setValue('0.3')
    if (warehouse === 'fabric') {
      await body.get('select[aria-label="领用方"]').setValue('__manual__')
      expect(form.checkValidity()).toBe(false)
      await body.get('[aria-label="手填领用方"]').setValue('车间一')
    } else {
      await body.get('input[aria-label="领用方"]').setValue('车间一')
    }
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
    const body = await open('exceptions', 'differences', { ...empty(), permissions: { read: true, operate: true, quality: true, correct: true } }, 'semi')
    await wrapper!.findAll('button').find(button => button.text() === '冲销录错单据')!.trigger('click')
    expect(body.get('[aria-label="业务依据"]').attributes('required')).toBeDefined()
    expect(body.text()).toContain('冲销原因（必填）')
    expect(body.get('[aria-label="关联原单"]').attributes('required')).toBeDefined()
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
  it('waits for an explicit issue decision and retries only the reviewed request', async () => {
    const batch = { id: 'B1', item_code: '001', item_name: '白布', unit: '码', process_state: '', material_category: 'FABRIC' as const,
      location: 'A01', lot: '1', roll_no: '', quantity: '60', available_quantity: '60', quality_status: 'QUALIFIED' as const,
      source_no: 'DN1', source_document: 'DOC1', received_on: '2026-01-01', counterparty: '供应商', production_no: '' }
    const body = await open('inventory', 'stock', { ...empty(), stock: [batch] })
    await wrapper!.get('[aria-label="选择库存 B1"]').setValue(true)
    await wrapper!.findAll('button').find(button => button.text() === '登记所选库存出库')!.trigger('click')
    await body.get('[aria-label="批量领用方"]').setValue('车间一')
    await body.get('[aria-label="本次出库数量 B1"]').setValue('15')
    const option = { source: 'HANDOVER', document_id: 'M1', line_id: 'L1', position: 1, source_no: 'A45', description: '白布',
      remaining: '45', blocked: '', business_date: '2026-01-01' }
    const detail = { code: 'ISSUE_MATCH_REQUIRED', token: 'a'.repeat(64), message: '尚未出库', total: 1,
      rows: [{ index: 0, batch_id: 'B1', item_name: '白布', item_code: '001', counterparty: '车间一',
        location: 'A01', quantity: '15', unit: '码', options: [option] }] }
    const prompt = { response: { status: 409, data: { detail } } }
    api.bulkIssue.mockRejectedValueOnce(prompt).mockRejectedValueOnce(prompt)
      .mockRejectedValueOnce(new Error('lost response')).mockResolvedValueOnce([])
    await body.get('form').trigger('submit'); await flushPromises()
    const review = () => body.get('[aria-label="确认领料单关联"]')
    const confirm = () => review().findAll('button')[1]!
    expect(review().text()).toContain('交接领料单')
    expect(review().get<HTMLInputElement>('input').element.checked).toBe(false)
    expect(confirm().attributes('disabled')).toBeDefined()
    await body.get('form').trigger('submit')
    expect(api.bulkIssue).toHaveBeenCalledOnce()
    await review().findAll('input')[1]!.setValue(true)
    expect(confirm().text()).toContain('不关联')
    await review().findAll('button')[0]!.trigger('click')
    expect(body.get<HTMLInputElement>('[aria-label="本次出库数量 B1"]').element.value).toBe('15')
    await body.get('form').trigger('submit'); await flushPromises()
    await review().get('input').setValue(true)
    expect(review().text()).toContain('剩余待发 30 码')
    await confirm().trigger('click'); await flushPromises()
    const original = api.bulkIssue.mock.calls[1]![1]
    const reviewed = api.bulkIssue.mock.calls[2]![1]
    expect(reviewed).toEqual({ ...original, issue_review: { token: detail.token, choices: [
      { index: 0, source: 'HANDOVER', document_id: 'M1', line_id: 'L1' }] } })
    await body.get('form').trigger('submit'); await flushPromises()
    expect(api.bulkIssue.mock.calls[3]![1]).toEqual(reviewed)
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
