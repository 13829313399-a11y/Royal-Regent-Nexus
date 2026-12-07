import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as shippingMailApi from '@/api/shippingMail'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import ShippingEmailImportPanel from '../ShippingEmailImportPanel.vue'
import ShippingManagementView from '../ShippingManagementView.vue'

const routeState = vi.hoisted(() => ({
  path: '/modules/pmc-warehouse/shipping-management',
  name: 'shipping-management',
  params: {} as Record<string, string>,
  query: {} as Record<string, string>,
}))
const replaceMock = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  RouterLink: {
    name: 'RouterLink',
    props: ['to'],
    template: '<a :href="typeof to === \'string\' ? to : \'\'"><slot /></a>',
  },
  useRoute: () => routeState,
  useRouter: () => ({ replace: replaceMock }),
}))

type Factory = 'huaxing' | 'huadeng' | 'huakang-a' | 'huakang-b' | 'huakang-d' | 'huakang-c' | 'group'

function mountView(factory: Factory) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useAppStore()
  store.setActiveFactory(factory)
  const wrapper = mount(ShippingManagementView, {
    global: { plugins: [pinia], stubs: { AccountMenu: true } },
  })
  return { store, wrapper }
}

const rows = (wrapper: ReturnType<typeof mountView>['wrapper']) => wrapper.findAll('tbody tr')

async function openMenu(wrapper: ReturnType<typeof mountView>['wrapper'], label: string) {
  const button = wrapper.findAll('aside[aria-label="船务系统菜单"] button').find((entry) => entry.text().includes(label))
  expect(button).toBeTruthy()
  await button!.trigger('click')
}

async function mountOrders(factory: Factory = 'huaxing') {
  const context = mountView(factory)
  await openMenu(context.wrapper, '工厂排期单')
  return context
}

function deferred<T>() {
  let resolve!: (data: T) => void
  const promise = new Promise<T>(finish => { resolve = finish })
  return { promise, resolve }
}

function stubMappingStorage() {
  const data = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    removeItem: (key: string) => data.delete(key),
  })
}

describe('shipping order management workspace', () => {
  beforeEach(() => {
    routeState.query = {}
    replaceMock.mockReset()
  })

  it('downloads the guide for readers and opens the editable original once for local writers', async () => {
    const { wrapper } = mountView('huaxing')
    expect(wrapper.get('a[title="下载最新版船务指南"]').attributes('href')).toContain('/shipping/guide?factory_id=huaxing')
    useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
    await nextTick()
    const result = deferred<{ filename: string }>()
    const open = vi.spyOn(shippingMailApi, 'openShippingGuide').mockReturnValueOnce(result.promise)
    const button = wrapper.get('button[title*="打开船务指南"]')
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    expect(open).toHaveBeenCalledExactlyOnceWith('huaxing')
    result.resolve({ filename: '船务指南.ppt' })
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('Ctrl+S')
    expect(button.attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('opens the email import page by default with upload, mailbox and record blocks', async () => {
    const { wrapper } = mountView('huaxing')

    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('将邮件或扫描件拖到此处，或点击上传（支持多封）')
    expect(wrapper.text()).toContain('解析邮件（0封）')
    expect(wrapper.text()).toContain('AI自动解析')
    expect(wrapper.text()).toContain('从邮箱直接导入')
    expect(wrapper.text()).toContain('保存并连接')
    expect(wrapper.text()).toContain('解析记录（0）')
    expect(wrapper.text()).toContain('查看员 admin')
    for (const item of ['邮件导入', '工厂排期单', '货号映射', '厂商映射', '一键出货', '卡板统计', '找提单/核对']) {
      expect(wrapper.text()).toContain(item)
    }

    expect(wrapper.text()).not.toContain('SHZ8265013 出货通知')
    await wrapper.findAll('button').find((button) => button.text().includes('解析记录（0）'))!.trigger('click')
    expect(wrapper.text()).toContain('SHZ8265013 出货通知')

    expect(wrapper.text()).toContain('立即同步')
    expect(wrapper.text()).not.toContain('每天 08:00–23:00 每小时自动收件')

    for (const label of ['码头', '国家', '航次', '订仓号', '柜S/O', '船名', '发货商', '合同号', '截止日期']) {
      expect(wrapper.text()).toContain(label)
    }
    expect(wrapper.find('input[aria-label="FROM / 起运港"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="TO / 目的港"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Packing List 明细')
    expect(wrapper.text()).toContain('确认创建出货单')
    expect(wrapper.findAll('button').some(button => button.text() === '创建W车')).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text() === '创建补料单')).toBe(false)
    await wrapper.findAll('button').find((button) => button.text().includes('确认创建出货单'))!.trigger('click')
    expect(wrapper.text()).toContain('请先上传并解析邮件或附件，再创建单据。')

    wrapper.unmount()
  })

  it.each([
    { sourceKind: 'a schedule suggestion', mailPo: '', manualPo: '', sentPo: '' },
    { sourceKind: 'a manually accepted PO', mailPo: '', manualPo: '00007', sentPo: '00007' },
    { sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
  ])('opens the W car for the selected Huaxing mail and handles $sourceKind', async ({ mailPo, manualPo, sentPo }) => {
    const taskId = 'selected-task'
    const batch = { id: 'mail-batch', status: 'pending', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '' }
    const source = { id: 'selected-doc', task_id: taskId, module: 'so_dk', filename: 'selected.xls', created_at: '' }
    const recent = { ...source, id: 'newer-doc', task_id: 'newer-task', filename: 'newer.xls' }
    vi.spyOn(shippingMailApi, 'previewShippingMail').mockResolvedValue({
      filename: 'selected.eml', fields: { so_number: 'SO-W', contract_no: 'CON-W', po_no: mailPo }, items: [], attachments: [], warnings: [],
    })
    const createBatch = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue({
      batch, items: [{ id: 'mail-item', filename: 'selected.eml', status: 'pending' }],
    })
    const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch').mockResolvedValue({ batch, tasks: [{ id: taskId }] })
    const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs').mockResolvedValue({ docs: [source] })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([recent, source])
    const getDoc = vi.spyOn(shippingMailApi, 'getGeneratedDoc').mockResolvedValue({ ...source, header: { contractNo: 'CON-W' }, lines: [] })
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockResolvedValue([
      { contract_no: 'CON-W', product_code: 'ITEM-A', customer_po: '00007' },
      { contract_no: 'CON-W', product_code: 'ITEM-B', customer_po: '00008' },
    ])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'getW217Draft').mockResolvedValue({
      header: { recipient: '', secondRecipient: '', truckHead: 'W 217 车', sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', transportCompany: '' },
      lines: [],
    })
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const { wrapper } = mountView('huaxing')
    try {
      const file = new File(['sample mail'], 'selected.eml', { type: 'message/rfc822' })
      const picker = wrapper.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [file] })
      await picker.trigger('change')
      await flushPromises()
      const po = wrapper.get<HTMLInputElement>('input[aria-label="PO（箱唛）"]')
      expect(po.element.value).toBe(mailPo || '00007')
      if (manualPo) await po.setValue(manualPo)
      await wrapper.findAll('button').find(button => button.text() === '创建W车')!.trigger('click')
      await flushPromises()

      expect(createBatch).toHaveBeenCalledExactlyOnceWith('huaxing', [file])
      expect(confirm).toHaveBeenCalledExactlyOnceWith('mail-batch', 'huaxing', ['mail-item'], expect.objectContaining({
        so_number: 'SO-W', contract_no: 'CON-W', po_no: sentPo,
      }), ['so'])
      expect(generate).toHaveBeenCalledExactlyOnceWith('huaxing', taskId, ['so'])
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab: 'so', sheet: 'w217' } })
      expect(getDoc).toHaveBeenCalledExactlyOnceWith('huaxing', 'selected-doc')
      expect(wrapper.findAll('button').find(button => button.text() === 'W车')?.attributes('aria-pressed')).toBe('true')
      expect(wrapper.get('form[aria-label="W 车出货表"]').findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.text()).toContain('导入 W217 明细')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('creates W car only from the current parsed record after a failed or late mail lookup', async () => {
    const records = ['A', 'B', 'C', 'D'].map(id => ({
      id, subject: `来源邮件 ${id}`, status: 'confirmed', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '',
    }))
    const detail = (id: string) => ({
      batch: records.find(record => record.id === id)!,
      items: [{ id: `mail-${id}`, filename: `${id}.eml`, status: 'confirmed', task_ids: [`task-${id}`], fields: { so_number: `SO-${id}` } }],
    })
    const earlier = deferred<ReturnType<typeof detail>>()
    const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs').mockResolvedValue({ docs: [] })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue(records)
    const getBatch = vi.spyOn(shippingMailApi, 'getShippingMailBatch').mockImplementation(async (_factory, id) => {
      if (id === 'B') throw new Error('详情读取失败')
      if (id === 'C') return earlier.promise
      return detail(id)
    })
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    const selectRecord = (id: string) => panel.findAll('tbody tr').find(row => row.text().includes(`来源邮件 ${id}`))!.trigger('click')
    const createW = () => panel.findAll('button').find(button => button.text() === '创建W车')!
    const bookingNo = () => panel.get<HTMLInputElement>('input[aria-label="订仓号"]').element.value
    try {
      await panel.findAll('button').find(button => button.text().startsWith('解析记录'))!.trigger('click')
      await flushPromises()
      await selectRecord('A')
      await flushPromises()
      expect(bookingNo()).toBe('SO-A')
      await selectRecord('B')
      await flushPromises()
      await createW().trigger('click')
      expect(bookingNo()).toBe('')
      expect(generate).not.toHaveBeenCalled()
      expect(panel.emitted('open-w217')).toBeUndefined()
      expect(panel.text()).toContain('请先重新打开有邮件明细的解析记录')

      await selectRecord('C')
      expect(createW().attributes('disabled')).toBeDefined()
      await selectRecord('D')
      await flushPromises()
      earlier.resolve(detail('C'))
      await flushPromises()
      expect(bookingNo()).toBe('SO-D')
      await createW().trigger('click')
      await flushPromises()
      expect(generate).toHaveBeenCalledExactlyOnceWith('huaxing', 'task-D', ['so'])
      expect(panel.emitted('open-w217')).toEqual([['task-D']])

      const rowCreation = deferred<ReturnType<typeof detail>>()
      getBatch.mockReturnValueOnce(rowCreation.promise)
      await panel.findAll('tbody tr').find(row => row.text().includes('来源邮件 A'))!
        .get('select[aria-label="从解析记录创建单据"]').setValue('so')
      expect(createW().attributes('disabled')).toBeDefined()
      await createW().trigger('click')
      expect(generate).toHaveBeenCalledTimes(1)
      rowCreation.resolve(detail('A'))
      await flushPromises()
      expect(generate).toHaveBeenLastCalledWith('huaxing', 'task-A', ['so'])
      expect(panel.emitted('open-module')).toEqual([['so']])
      expect(panel.emitted('open-w217')).toEqual([['task-D']])
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('keeps a replacement upload and its schedule lookup isolated from earlier responses', async () => {
    const preview = (id: string) => ({
      filename: `${id}.eml`, fields: { so_number: `SO-${id}`, contract_no: 'SHARED-CONTRACT' }, items: [], attachments: [], warnings: [],
    })
    const first = deferred<ReturnType<typeof preview>>()
    const second = deferred<ReturnType<typeof preview>>()
    const oldSchedule = deferred<Awaited<ReturnType<typeof shippingMailApi.searchScheduleProducts>>>()
    vi.spyOn(shippingMailApi, 'previewShippingMail').mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
      .mockResolvedValueOnce(preview('C'))
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockReturnValueOnce(oldSchedule.promise).mockResolvedValueOnce([])
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    const selectFile = async (id: string) => {
      const picker = panel.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [new File(['mail'], `${id}.eml`)] })
      await picker.trigger('change')
    }
    const summary = (label: string) => panel.get<HTMLInputElement>(`input[aria-label="${label}"]`).element.value
    try {
      await selectFile('A')
      await selectFile('B')
      first.resolve(preview('A'))
      await flushPromises()
      expect(summary('订仓号')).toBe('')
      expect(panel.findAll('button').find(button => button.text() === '创建W车')?.attributes('disabled')).toBeDefined()

      second.resolve(preview('B'))
      await flushPromises()
      expect(summary('订仓号')).toBe('SO-B')
      await selectFile('C')
      await flushPromises()
      oldSchedule.resolve([{ contract_no: 'SHARED-CONTRACT', product_code: 'B', customer_po: 'OLD-PO', brand: '旧品牌' }])
      await flushPromises()
      expect(summary('订仓号')).toBe('SO-C')
      expect(summary('PO（箱唛）')).toBe('')
      expect(summary('品牌名称')).toBe('')
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('navigates from the sidebar to orders, master data and previews', async () => {
    const { wrapper } = mountView('huaxing')

    await openMenu(wrapper, '工厂排期单')
    expect(wrapper.text()).toContain('工厂货期排单')
    expect(rows(wrapper)).toHaveLength(12)

    await openMenu(wrapper, '货号映射')
    expect(wrapper.text()).toContain('华兴 · 货号映射管理')

    await openMenu(wrapper, '厂商映射')
    expect(wrapper.text()).toContain('客户与柜号序列')
    expect(wrapper.text()).toContain('下一柜号')

    await openMenu(wrapper, '一键出货')
    expect(wrapper.text()).toContain('每日新增出货资料')

    await openMenu(wrapper, '邮件导入')
    expect(wrapper.text()).toContain('将邮件或扫描件拖到此处')

    wrapper.unmount()
  })

  it('renders the code mapping page with search, customer filter and row actions', async () => {
    stubMappingStorage()
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const storageKey = 'shipping-code-mapping-imported:huaxing'
    localStorage.setItem(storageKey, JSON.stringify([
      { code: '10201', customer: 'ZURU' }, { code: '10202', customer: 'ZURU' }, { code: '10301', customer: 'BB' },
    ]))
    const { wrapper } = mountView('huaxing')
    await openMenu(wrapper, '货号映射')
    await flushPromises()

    expect(wrapper.text()).toContain('华兴 · 货号映射管理')
    expect(wrapper.text()).toContain('10201')
    expect(rows(wrapper)).toHaveLength(3)
    for (const column of ['每箱毛重（kg）', '每箱净重（kg）', '玩具类别', '来源', '客户', '状态']) {
      expect(wrapper.text()).toContain(column)
    }

    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('10201')
    await wrapper.findAll('button').find((button) => button.text().trim() === '搜索')!.trigger('click')
    expect(rows(wrapper)).toHaveLength(1)
    expect(rows(wrapper)[0]!.text()).toContain('10201')

    await wrapper.findAll('button').find((button) => button.text().trim() === '重置')!.trigger('click')
    expect(rows(wrapper)).toHaveLength(3)

    await wrapper.findAll('button').find((button) => button.text().trim() === 'ZURU')!.trigger('click')
    expect(rows(wrapper)).toHaveLength(2)

    await wrapper.findAll('button').find((button) => button.text().trim() === '编辑')!.trigger('click')
    expect(wrapper.text()).toContain('界面预览：编辑货号映射 10201尚未接入后端接口')

    wrapper.unmount()
    localStorage.removeItem(storageKey)
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('keeps the active factory on a late registration response and isolates same-code deletions', async () => {
    stubMappingStorage()
    const old = deferred<shippingMailApi.CodeMappingImportRow[]>()
    const registrations = vi.spyOn(shippingMailApi, 'fetchMappingYear').mockImplementation(async () => [])
    registrations.mockImplementationOnce(() => old.promise)
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const custom = (factory: string) => 'shipping-code-mapping-imported:' + factory
    for (const [id, customer] of Object.entries({ huaxing: '华兴客户', huadeng: '华登客户' })) {
      localStorage.setItem(custom(id), JSON.stringify([{ code: 'SAME', customer }]))
    }
    routeState.query = { tab: 'codes' }
    const { wrapper } = mountView('huaxing')
    const factory = wrapper.get('select[aria-label="切换厂区"]')
    try {
      await factory.setValue('huadeng')
      await flushPromises()
      old.resolve([])
      await flushPromises()
      expect(registrations).toHaveBeenCalledWith('huadeng', '2026')
      expect(rows(wrapper)[0]?.text()).toContain('华登客户')
      expect(wrapper.text()).not.toContain('华兴客户')
      await wrapper.findAll('button').find(button => button.text() === '删除')!.trigger('click')
      expect(wrapper.text()).toContain('华登暂无货号映射')
      await factory.setValue('huaxing')
      await flushPromises()
      expect(rows(wrapper)[0]?.text()).toContain('华兴客户')
      for (const id of ['huakang-a', 'huakang-b', 'huakang-d', 'huadeng']) {
        await factory.setValue(id)
        await flushPromises()
        expect(rows(wrapper)).toHaveLength(0)
        expect(wrapper.text()).not.toContain('华兴客户')
      }
    } finally {
      wrapper.unmount()
      localStorage.removeItem(custom('huaxing'))
      localStorage.removeItem(custom('huadeng'))
      localStorage.removeItem('shipping-code-mapping-deleted:huadeng')
      vi.unstubAllGlobals()
      vi.restoreAllMocks()
    }
  })

  it('merges a pending file import with new records after returning to its factory', async () => {
    stubMappingStorage()
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const pending = deferred<Awaited<ReturnType<typeof shippingMailApi.importCodeMappingFile>>>()
    const importer = vi.spyOn(shippingMailApi, 'importCodeMappingFile').mockReturnValue(pending.promise)
    routeState.query = { tab: 'codes' }
    const { wrapper } = mountView('huaxing')
    try {
      await flushPromises()
      const upload = wrapper.get('input[type=file]')
      const file = new File([''], 'mapping.xlsx')
      Object.defineProperty(upload.element, 'files', { value: [file] })
      await upload.trigger('change')
      expect(importer).toHaveBeenCalledWith('huaxing', file)
      const factory = wrapper.get('select[aria-label="切换厂区"]')
      await factory.setValue('huadeng')
      await flushPromises()
      await factory.setValue('huaxing')
      await flushPromises()
      const button = (name: string) => wrapper.findAll('button').find(entry => entry.text() === name)!
      await button('新增').trigger('click')
      await wrapper.get('[aria-label="新增货号映射"] input').setValue('MANUAL')
      await button('保存').trigger('click')
      const imported = { code: 'IMPORT', date: '', contractNo: '', name: '', quantity: '', cartons: '', perCarton: '', category: '',
        note: '', gross: '', net: '', volume: '', source: '导入', country: '', customer: '', transport: '', containerMode: '', trip: '',
        containerType: '', plate: '', containerNo: '', sealNo: '', port: '', mode: '', po: '', status: '', tone: 'blue' as const }
      pending.resolve({ filename: file.name, rows: [imported], count: 1 })
      await flushPromises()
      expect(rows(wrapper).map(row => row.text())).toEqual([expect.stringContaining('IMPORT'), expect.stringContaining('MANUAL')])
      await factory.setValue('huadeng')
      await flushPromises()
      expect(rows(wrapper)).toHaveLength(0)
      await factory.setValue('huaxing')
      await flushPromises()
      expect(rows(wrapper)).toHaveLength(2)
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
      vi.restoreAllMocks()
    }
  })

  it('lists factory-scoped orders with the newest departure date first', async () => {
    const { wrapper } = await mountOrders('huaxing')

    expect(wrapper.text()).toContain('船务管理')
    expect(wrapper.text()).toContain('工厂货期排单')
    expect(wrapper.text()).toContain('共 12 条')
    expect(rows(wrapper)).toHaveLength(12)
    expect(rows(wrapper)[0]!.text()).toContain('1001')
    expect(rows(wrapper)[0]!.text()).toContain('SHZ8265013')
    expect(rows(wrapper)[0]!.text()).toContain('美国 · 洛杉矶')
    expect(wrapper.find('[aria-label="船务指标"]').exists()).toBe(false)

    const cards = wrapper.findAll('[aria-label="船务作业"] button')
    expect(cards).toHaveLength(3)
    expect(cards[0]!.text()).toContain('SO排出货单')
    expect(cards[0]!.text()).toContain('按 SO 汇总出货明细')
    expect(cards[1]!.text()).toContain('车的出货单')
    expect(cards[1]!.text()).toContain('按车汇总交仓出货明细')
    expect(cards[2]!.text()).toContain('补料')
    expect(cards[2]!.text()).toContain('SI 截止前补料与配补料提醒')

    wrapper.unmount()
  })

  it('switches the whole order catalog with the active factory', async () => {
    const { store, wrapper } = await mountOrders('huaxing')
    expect(wrapper.text()).toContain('SHZ8265013')

    store.setActiveFactory('huadeng')
    await nextTick()

    expect(wrapper.text()).toContain('共 10 条')
    expect(wrapper.text()).toContain('HDX77500')
    expect(wrapper.text()).not.toContain('SHZ8265013')
    expect((wrapper.get('select[aria-label="切换厂区"]').element as HTMLSelectElement).value).toBe('huadeng')

    wrapper.unmount()
  })

  it('filters live by keyword, port, container type, status and departure range', async () => {
    const { wrapper } = await mountOrders('huaxing')
    const input = wrapper.get('input[aria-label="搜索合同号或备案货号"]')

    expect(input.attributes('placeholder')).toBe('搜索合同号 / 备案货号')
    expect(wrapper.text()).toContain('共 12 条')
    expect(wrapper.findAll('button').some((button) => button.text().trim() === '搜索')).toBe(false)

    await input.setValue('15754')
    expect(wrapper.text()).toContain('共 4 条')
    expect(rows(wrapper)).toHaveLength(4)

    await input.setValue('链条枪')
    expect(rows(wrapper)).toHaveLength(4)

    await input.setValue('ZZZ999')
    expect(rows(wrapper)).toHaveLength(0)
    expect(wrapper.text()).toContain('没有匹配的出货单')
    await wrapper.findAll('button').find((button) => button.text().includes('清空筛选'))!.trigger('click')
    expect(wrapper.text()).toContain('共 12 条')

    await wrapper.get('select[aria-label="筛选港口"]').setValue('蛇口')
    expect(rows(wrapper)).toHaveLength(1)
    expect(rows(wrapper)[0]!.text()).toContain('1009')
    await wrapper.get('select[aria-label="筛选港口"]').setValue('')

    await wrapper.get('select[aria-label="筛选柜型"]').setValue('1*20GP')
    expect(wrapper.text()).toContain('共 3 条')
    await wrapper.get('select[aria-label="筛选柜型"]').setValue('')

    await wrapper.get('select[aria-label="筛选状态"]').setValue('已取消')
    expect(rows(wrapper)).toHaveLength(1)
    expect(rows(wrapper)[0]!.text()).toContain('1012')
    await wrapper.get('select[aria-label="筛选状态"]').setValue('')

    await wrapper.get('input[aria-label="开航日期起"]').setValue('2000-01-01')
    await wrapper.get('input[aria-label="开航日期止"]').setValue('2000-12-31')
    expect(rows(wrapper)).toHaveLength(0)
    expect(wrapper.text()).toContain('没有匹配的出货单')

    await wrapper.findAll('button').find((button) => button.text().includes('清空筛选'))!.trigger('click')
    expect(wrapper.text()).toContain('共 12 条')

    wrapper.unmount()
  })

  it('shows the full order list page without row selection', async () => {
    const { wrapper } = await mountOrders('huaxing')

    expect(wrapper.text()).toContain('第 1 / 1 页')
    expect(rows(wrapper)).toHaveLength(12)
    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(wrapper.get('button[aria-label="下一页"]').attributes('disabled')).toBeDefined()

    wrapper.unmount()
  })

  it('opens the order detail from the SO link and closes with Escape', async () => {
    const { wrapper } = await mountOrders('huaxing')

    await wrapper.get('button[aria-label="查看 SO SHZ8265013"]').trigger('click')
    await nextTick()

    const dialog = document.body.querySelector('[role="dialog"]')
    expect(dialog).toBeTruthy()
    expect(dialog!.textContent).toContain('Shipment Order')
    expect(dialog!.textContent).toContain('C260304887')
    expect(dialog!.textContent).toContain('美国 · 洛杉矶')

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await nextTick()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()

    wrapper.unmount()
  })

  it('keeps entry cards, refresh and row actions explicit previews', async () => {
    const { wrapper } = await mountOrders('huaxing')

    await wrapper.findAll('button').find((button) => button.text().includes('刷新'))!.trigger('click')
    expect(wrapper.text()).toContain('已刷新 · 共 12 条')

    await rows(wrapper)[0]!.findAll('button').find((button) => button.text() === '修改')!.trigger('click')
    expect(wrapper.text()).toContain('界面预览：修改出货单 SHZ8265013（1001）尚未接入后端接口')

    await rows(wrapper)[0]!.findAll('button').find((button) => button.text() === '柜单')!.trigger('click')
    expect(wrapper.text()).toContain('界面预览：柜单 SHZ8265013尚未接入后端接口')

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === 'SO排出货单')!.trigger('click')
    expect(wrapper.find('section[aria-label="柜货单"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('柜货单模块 · 使用 DK 盐田 W11 柜模板')
    await openMenu(wrapper, '工厂排期单')
    expect(wrapper.text()).toContain('工厂货期排单')

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === '车的出货单')!.trigger('click')
    expect(wrapper.text()).toContain('车的出货单')
    expect(wrapper.text()).toContain('盐田散货（W 车）')

    wrapper.unmount()
  })

  it('keeps unsupported factories out of the shipping workspace', () => {
    const { wrapper } = mountView('huakang-c')

    expect(wrapper.text()).toContain('暂未开通船务管理')
    expect(wrapper.find('aside[aria-label="船务系统菜单"]').exists()).toBe(false)

    wrapper.unmount()
  })

  it('switches the workspace factory from the header selector', async () => {
    const { wrapper } = await mountOrders('huaxing')

    await wrapper.get('select[aria-label="切换厂区"]').setValue('huakang-d')

    expect(wrapper.text()).toContain('共 5 条')
    expect(wrapper.text()).toContain('KDX10245')
    expect(wrapper.text()).not.toContain('SHZ8265013')

    wrapper.unmount()
  })
})
