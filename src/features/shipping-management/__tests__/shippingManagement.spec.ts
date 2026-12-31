import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { shippingTestAuth } from './shippingTestAuth'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import * as shippingTasksApi from '@/api/shippingTasks'
import * as shippingMailApi from '@/api/shippingMail'
import * as shippingDownloads from '../downloadBlob'
import { Select } from '@/components/ui/select'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import ShippingEmailImportPanel from '../ShippingEmailImportPanel.vue'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import { SHIPPING_FACTORY_IDS, shippingFactoryProfiles } from '../contracts'
import { clearPackingLines, queuePackingLines } from '../packingImportQueue'
import ShippingManagementView from '../ShippingManagementView.vue'

const routeState = vi.hoisted(() => ({
  path: '/modules/shipping/shipping-management',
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

function mountView(factory: Factory, factoryScopes: string[] = [...SHIPPING_FACTORY_IDS], permissions?: string[]) {
  const pinia = shippingTestAuth(factoryScopes, permissions)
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

async function mountScheduleImporter(factory: Factory = 'huaxing') {
  const context = await mountOrders(factory)
  useAuthStore().$patch({
    currentUser: { id: 'schedule-tester' }, factoryScopes: [factory], permissions: ['shipping:read', 'shipping:write'],
  })
  const preview = vi.spyOn(shippingMailApi, 'previewScheduleFile').mockResolvedValue({
    sheet: '接单表', header_row: 1, sheets: [{ name: '接单表', reason: '' }, { name: '在排', reason: '' }],
    columns: [
      { index: 1, letter: 'A', label: '合同号', sample: 'C1' },
      { index: 2, letter: 'B', label: '货号', sample: 'A' },
    ],
    suggestions: { contract: 1, code: 2 },
    others: [{
      sheet: '在排', header_row: 2, suggestions: { contract: 1, code: 2 },
      columns: [
        { index: 1, letter: 'A', label: '合同号', sample: 'C2' },
        { index: 2, letter: 'B', label: '产品货号', sample: 'B' },
        { index: 3, letter: 'C', label: '备用编号', sample: 'B-2' },
      ],
    }],
  })
  onTestFinished(() => { preview.mockRestore() })
  await flushPromises()
  return { ...context, preview }
}

function scheduleAction(name: string) {
  const button = new DOMWrapper(document.body).findAll('[role="dialog"] button').find(b => b.text() === name)
  if (!button) throw new Error('找不到排期操作 ' + name)
  return button.trigger('click')
}

async function confirmOriginalTemplate() {
  await flushPromises()
  await scheduleAction('改用原模板')
  await scheduleAction('确认按原模板导入')
}

async function mountHuaxingOrders() {
  const first: shippingMailApi.ShippingScheduleRow = {
    task_id: 'task-file-hx', so_number: 'HX-SO', contract_no: 'HX-01', product_code: '15754',
    customer: '华兴客户', port: '盐田', destination_country: '美国', container_type: '40HQ',
    product_name: '链条枪', customer_po: 'PO-HX', planned_ship_date: '', si_deadline: '', cutoff_date: '',
    status: 'review', quantity: 10, cartons: 2, packing: 5, cbm: 1, order_date: '', inspection_date: '',
    requested_ship_date: '2026-12-19', sales_order_no: '', standard: '', remark: '',
  }
  const other = { ...first, task_id: 'task-file-hx2', so_number: 'HX-SO2', contract_no: 'HX-02',
    requested_ship_date: '', product_name: '玩具', product_code: 'HX-123' }
  const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockImplementation(async site =>
    site === 'huaxing' ? { tasks: 2, rows: [other, first] } : { tasks: 0, rows: [] })
  onTestFinished(() => { list.mockRestore() })
  const context = await mountOrders()
  await flushPromises()
  return context
}

function deferred<T>() {
  let resolve!: (data: T) => void
  const promise = new Promise<T>(finish => { resolve = finish })
  return { promise, resolve }
}

function shipment(id: string, destination: string): shippingMailApi.ShipmentSummary {
  return {
    id, module: 'so_dk', destination, soNo: 'SO-' + id, revision: 'r1', port: '盐田', containerType: '40HQ',
    shipDate: '', siDeadline: '', cutoff: '', plCount: 1, cbm: 1, special: '',
    status: 'created', contractNo: '', createdAt: '',
  }
}

function savedMail(item: shippingMailApi.ShippingMailBatchItem) {
  return {
    batch: { id: item.batch_id ?? 'saved-batch', filename: item.filename, status: 'pending', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '' },
    items: [item],
  }
}

function stubMappingStorage() {
  const data = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    removeItem: (key: string) => data.delete(key),
  })
}

async function mountHuadengMailList(tab: string, booking: string) {
  stubMappingStorage()
  routeState.query = { tab }
  const factory = 'huadeng'
  const batch = {
    id: 'imap-batch', factory_id: factory, source: 'imap', status: 'pending',
    total_count: 2, parsed_count: 2, failed_count: 0, created_at: '2026-12-20T09:00:00',
  }
  const mail = (id: string): shippingMailApi.SyncedShippingMail => ({
    factory_id: factory, id: `mail-${id}`, batch_id: batch.id, subject: `华登订舱 ${id}`,
    filename: `${id}.eml`, created_at: batch.created_at, status: 'pending', task_ids: [],
  })
  const first = mail('A')
  const second = mail('B')
  const synced = vi.mocked(shippingMailApi.listSyncedShippingMail).mockResolvedValue([first, second])
  vi.spyOn(shippingMailApi, 'getShippingMailAccount').mockResolvedValue({
    factory_id: factory, configured: true, host: 'imap.example.com', port: 993, username: 'shipping@example.com',
    folder: 'INBOX', use_ssl: true, has_password: true, enabled: false, last_sync_at: '', last_status: '', last_error: '',
  })
  vi.spyOn(shippingMailApi, 'listShippingMailRuns').mockResolvedValue([])
  vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([batch])
  const items = [
    { ...first, fields: { so_number: 'SO-A', transport_company: '甲运输' } },
    { ...second, fields: { so_number: booking, transport_company: '乙运输' } },
  ]
  const getBatch = vi.spyOn(shippingMailApi, 'getShippingMailBatch').mockResolvedValue({ batch, items })
  const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch').mockResolvedValue({ batch, tasks: [] })
  const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs').mockResolvedValue({ docs: [] })
  const listDocs = vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
  vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
  const { wrapper } = mountView(factory)
  onTestFinished(() => {
    wrapper.unmount()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })
  await flushPromises()
  const panel = () => wrapper.getComponent(ShippingGeneratedDocs)
  const review = panel().findAll('button').find(button => button.text().includes(second.subject))!
  return { wrapper, panel, review, factory, batch, first, second, items, synced, listDocs, getBatch, confirm, generate }
}

describe('shipping order management workspace', () => {
  beforeEach(() => {
    shippingTestAuth()
    clearPackingLines()
    routeState.query = {}
    replaceMock.mockReset().mockImplementation(({ query }) => {
      if (query.factory) useAppStore().setActiveFactory(query.factory)
    })
    const synced = vi.spyOn(shippingMailApi, 'listSyncedShippingMail').mockResolvedValue([])
    onTestFinished(() => { synced.mockRestore() })
  })

  it('returns to the selected shipping department and leaves the factory unchanged on a cancelled switch', async () => {
    const { wrapper, store } = mountView('huaxing')
    expect(wrapper.get('header a').attributes('href')).toBe('/modules/shipping?factory=huaxing')
    expect(wrapper.get('header a').text()).toBe('船务部')
    const selector = wrapper.get<HTMLSelectElement>('select[aria-label="切换厂区"]')
    replaceMock.mockImplementationOnce(() => Promise.resolve(false))
    await selector.setValue('huakang-d')
    expect(store.activeFactoryId).toBe('huaxing')
    expect(selector.element.value).toBe('huaxing')
    await selector.setValue('huadeng')
    expect(wrapper.get('header a').attributes('href')).toBe('/modules/shipping?factory=huadeng')
    wrapper.unmount()
  })

  it('omits the matching panels and schedule row shortcut but keeps read-only history in order details', async () => {
    const issues = vi.spyOn(shippingMailApi, 'shippingLinkIssues').mockResolvedValue([])
    const rematch = vi.spyOn(shippingMailApi, 'rematchShippingLinks')
    const history = vi.spyOn(shippingMailApi, 'getShippingTrace').mockResolvedValue({
      state: 'matched', reason: '原有排期', retryId: 'old-client', references: [], shipments: [],
      mails: [{ id: 'mail', batchId: 'b', filename: 'old.eml', subject: '历史订舱邮件',
        sender: '', receivedAt: '', so: 'SO-01', contract: 'C1', company: '', status: 'confirmed' }],
      schedules: [{ id: 't1', so: 'SO-01', customer: '原有客户', plannedDate: '', status: 'review',
        port: '盐田', linked: true, available: false, revision: 'v1', lines: [] }],
    })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [
      { task_id: 't1', so_number: 'SO-01', contract_no: 'C1', product_code: '00420' } as shippingMailApi.ShippingScheduleRow,
    ], tasks: 1 })
    const { wrapper } = mountView('huaxing')
    try {
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
      await flushPromises()
      expect(wrapper.find('[aria-label="邮件与排期关联"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="邮件导入"]').exists()).toBe(true)
      await openMenu(wrapper, '工厂排期单')
      await flushPromises()
      expect(wrapper.find('[aria-label="邮件与排期关联"]').exists()).toBe(false)
      expect(issues).not.toHaveBeenCalled()
      const contract = wrapper.get('tbody tr td:first-child')
      expect(contract.findAll('button').map(button => button.text())).toEqual(['C1'])
      await contract.get('button').trigger('click')
      expect(history).not.toHaveBeenCalled()
      const detail = new DOMWrapper(document.body).get('[role="dialog"][aria-labelledby="shipping-order-detail-title"]')
      expect(detail.text()).toContain('SO-01')
      await detail.findAll('button').find(button => button.text() === '查看关联')!.trigger('click')
      await flushPromises()
      expect(history).toHaveBeenCalledWith('huaxing', { kind: 'schedule', id: 't1' })
      const content = document.querySelector('[role="dialog"]')?.textContent
      expect(content).toContain('历史订舱邮件')
      expect(content).toContain('已关联 1')
      expect(content).not.toMatch(/重新匹配|选择此排期|确认关联/)
      expect(rematch).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('downloads the guide for readers and opens an edit copy for local writers', async () => {
    const { wrapper } = mountView('huaxing', ['huaxing'], ['shipping:read'])
    expect(wrapper.get('header').text()).not.toContain('下载位置')
    expect(wrapper.get('a[title="下载最新版船务指南"]').attributes('href')).toContain('/shipping/guide?factory_id=huaxing')
    expect(wrapper.find('button[aria-label="船务指南文件操作"]').exists()).toBe(false)
    useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
    await nextTick()
    const result = deferred<{ filename: string; edit_path: string }>()
    const open = vi.spyOn(shippingMailApi, 'openShippingGuide').mockReturnValueOnce(result.promise)
    expect(wrapper.get('header').text()).not.toContain('下载位置')
    const button = wrapper.get('button[title*="打开船务指南"]')
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    expect(open).toHaveBeenCalledExactlyOnceWith('huaxing')
    const editPath = 'C:/Users/Admin/Downloads/船务指南编辑/huaxing/船务指南-编辑-示例.ppt'
    result.resolve({ filename: '船务指南.ppt', edit_path: editPath })
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('Ctrl+S')
    expect(button.attributes('disabled')).toBeUndefined()
    open.mockRejectedValueOnce(new Error('无法打开船务指南'))
    await button.trigger('click')
    await flushPromises()
    const popover = new DOMWrapper(document.body).get('[aria-label="船务指南文件操作"][data-slot="popover-content"]')
    expect(popover.get('code').text()).toBe(editPath)
    const alert = popover.get('[role="alert"]')
    expect(alert.text()).toContain('无法打开船务指南')
    expect(popover.get('a').attributes('href')).toContain('/shipping/guide?factory_id=huaxing')
    open.mockRestore()
    wrapper.unmount()
  })

  it('downloads a guide copy and imports the saved file only after submitting', async () => {
    const { wrapper } = mountView('huaxing')
    useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
    await nextTick()
    const upload = vi.spyOn(shippingMailApi, 'importShippingGuide').mockResolvedValue({ filename: '新版船务指南.pptx' })
    try {
      await wrapper.get('button[aria-label="船务指南文件操作"]').trigger('click')
      const popover = new DOMWrapper(document.body).get('[aria-label="船务指南文件操作"][data-slot="popover-content"]')
      expect(popover.get('a').attributes('href')).toContain('/shipping/guide?factory_id=huaxing')
      const input = popover.get<HTMLInputElement>('input[type="file"]')
      const file = new File(['updated'], '新版船务指南.pptx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      expect(upload).not.toHaveBeenCalled()
      await popover.get('form').trigger('submit')
      await flushPromises()
      expect(upload).toHaveBeenCalledExactlyOnceWith('huaxing', file, expect.any(AbortSignal))
      expect(wrapper.get('[role="status"]').text()).toContain('已将《新版船务指南.pptx》保存为当前厂区的船务指南')
    } finally {
      wrapper.unmount()
      upload.mockRestore()
    }
  })

  it('keeps the Huaxing shipment register separate from schedules and removes it on factory change', async () => {
    const pending = deferred<shippingMailApi.ShipmentSummary[]>()
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockReturnValue(pending.promise)
    const { wrapper } = mountView('huaxing')
    try {
      const menu = wrapper.findAll('aside nav button').map(button => button.text())
      expect(menu[menu.indexOf('工厂映射') + 1]).toBe('出货单管理')
      await openMenu(wrapper, '出货单管理')
      expect(replaceMock).toHaveBeenCalledWith({ query: expect.objectContaining({ tab: 'shipments' }) })
      expect(list).toHaveBeenCalledExactlyOnceWith('huaxing', expect.any(AbortSignal))
      expect(wrapper.text()).toContain('正在读取出货单')
      await wrapper.get('select[aria-label="切换厂区"]').setValue('huadeng')
      expect(list.mock.calls[0]![1]?.aborted).toBe(true)
      pending.resolve([])
      await flushPromises()
      expect(wrapper.text()).not.toContain('出货单管理')
      expect(wrapper.text()).not.toContain('华兴暂无已填写 SO 号的出货单')
      expect(list).toHaveBeenCalledTimes(1)
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('includes sheets without SO and keeps removal controls out of the read-only view', async () => {
    routeState.query = { tab: 'shipments' }
    const entries = Array.from({ length: 52 }, (_, index) => ({
      id: 'private-key-' + index, module: 'so_dk' as const, revision: 'r1', soNo: index < 50 ? 'SO-1' : 'SO-2', port: index === 51 ? '蛇口' : '盐田',
      containerType: '40HQ', destination: index === 51 ? 'TAMPA' : '美国',
      shipDate: index ? '2026-12-12' : '', siDeadline: '2026-12-10T09:00', cutoff: '2026-12-11T10:00',
      plCount: 2, cbm: index === 50 ? null : 0, special: '拍照', status: 'review', contractNo: '',
      createdAt: '2026-12-01', number: 'hidden-number', containerNo: 'hidden-container',
    }))
    entries[1]!.destination = ' '
    entries[2]!.destination = '—'
    entries[3]!.destination = '美国东部'
    entries[4]!.destination = 'Houston'
    entries[5]!.destination = ' houston '
    const missing = { ...entries[0]!, id: 'unassigned', soNo: '  ', port: '空号港口', destination: '空号收货地' }
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue([...entries, missing])
    const { wrapper } = mountView('huaxing', ['huaxing'], ['shipping:read'])
    try {
      await flushPromises()
      const panel = wrapper.get('section[aria-label="出货单管理"]')
      expect(panel.findAll('thead th').map(cell => cell.attributes('aria-label') || cell.text())).toEqual([
        'SO号', '柜型', '出货时间', 'SI截止', '截数期', '港口', '收货地', 'PL项数', 'CBM', '特殊要求', '状态', '操作',
      ])
      expect(panel.find('input[type="checkbox"]').exists()).toBe(false)
      expect(panel.text()).not.toMatch(/hidden-number|hidden-container|private-key|删除/)
      expect(panel.get('[role="status"]').text()).toBe('共 53 条')
      expect(rows(wrapper)).toHaveLength(50)
      const category = panel.get('thead th:first-child select[aria-label="单据类型"]')
      expect(category.findAll('option').map(o => o.text())).toEqual(['全部类型', 'SO排出货单', 'W 柜单', '车单', '补料单'])
      await category.setValue('truck')
      expect(rows(wrapper)).toHaveLength(0)
      expect(panel.text()).toContain('没有符合筛选条件')
      expect(panel.get('thead select[aria-label="单据类型"]').element).toBe(category.element)
      await category.setValue('so')
      expect(rows(wrapper)).toHaveLength(50)
      const port = panel.get('select[aria-label="港口"]')
      const destination = panel.get('select[aria-label="收货地"]')
      const destinations = () => destination.findAll('option').map(option => option.text())
      expect(port.findAll('option').map(option => option.text())).toEqual(['全部港口', '盐田', '蛇口'])
      expect(destinations().sort()).toEqual(['全部收货地', '美国', '美国东部', 'Houston', 'TAMPA', '空号收货地'].sort())
      await destination.setValue('美国')
      expect(rows(wrapper).some(row => row.text().includes('美国东部'))).toBe(false)
      await destination.setValue('Houston')
      expect(rows(wrapper)).toHaveLength(2)
      await destination.setValue('')
      await panel.get('button[aria-label="下一页"]').trigger('click')
      expect(rows(wrapper)).toHaveLength(3)
      expect(rows(wrapper)[2]!.text()).toContain('未填 SO')
      await port.setValue('蛇口')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('TAMPA')
      expect(destinations()).toContain('美国')
      expect(panel.text()).toContain('第 1 / 1 页')
      await port.setValue('')
      await panel.get('input[type="search"]').setValue('so-2')
      expect(panel.text()).toContain('第 1 / 1 页')
      expect(rows(wrapper)).toHaveLength(2)
      await panel.get('input[type="number"]').setValue('0')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('TAMPA')
      await panel.get('input[aria-label="开始日期"]').setValue('2026-12-12')
      await panel.get('input[aria-label="结束日期"]').setValue('2026-12-12')
      expect(rows(wrapper)).toHaveLength(1)
      await destination.setValue('TAMPA')
      await port.setValue('盐田')
      expect(panel.text()).toContain('没有符合筛选条件')
      await panel.findAll('button').find(b => b.text() === '清空筛选')!.trigger('click')
      expect((port.element as HTMLSelectElement).value).toBe('')
      expect((destination.element as HTMLSelectElement).value).toBe('')
      expect((category.element as HTMLSelectElement).value).toBe('')
      expect(rows(wrapper)).toHaveLength(50)
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
      await nextTick()
      expect(rows(wrapper)[0]!.text()).not.toContain('删除')
      await destination.setValue('TAMPA')
      list.mockResolvedValueOnce([{ ...entries[0]!, destination: '东莞' }])
      await panel.get('header button:last-child').trigger('click')
      await flushPromises()
      expect(destinations()).toEqual(['全部收货地', '东莞'])
      expect((destination.element as HTMLSelectElement).value).toBe('')
      expect(rows(wrapper)).toHaveLength(1)
      list.mockResolvedValueOnce([])
      await panel.get('header button:last-child').trigger('click')
      await flushPromises()
      expect(panel.text()).toContain('华兴暂无已收录的出货单')
      expect(panel.get('[role="status"]').text()).toBe('共 0 条')
      expect(panel.get('thead select[aria-label="单据类型"]').findAll('option')).toHaveLength(5)
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('groups exported sheets with generated documents and deduplicates only matching source and ID', async () => {
    routeState.query = { tab: 'shipments' }
    const modules = ['so_dk', 'so_zuru', 'so_w217', 'truck_bulk', 'truck_buzzbee', 'supplement'] as const
    const oldCopies = ['loading', 'truck_export', 'loading', undefined].map(module => ({
      ...shipment('copy', '仅导出单有此收货地'), module, soNo: 'SO-so_dk',
    })) as shippingMailApi.ShipmentSummary[]
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue(
      [...oldCopies, ...modules.map(module => ({ ...shipment(module, '香港'), module }))],
    )
    const { wrapper } = mountView('huaxing')
    try {
      await flushPromises()
      const panel = wrapper.get('section[aria-label="出货单管理"]')
      const category = panel.get('thead select[aria-label="单据类型"]')
      const numbers = () => rows(wrapper).map(row => row.get('td:first-child button').text())
      expect(panel.get('[role="status"]').text()).toBe('共 8 条')
      expect(panel.get('select[aria-label="单据来源"]').findAll('option').map(o => o.text())).toEqual([
        '全部来源', '柜货单', '车单/散货单', 'DK 生成单', 'ZURU 柜单', 'W 柜单', '散货车单', '客上车单', '补料单',
      ])
      expect(panel.text()).toContain('仅导出单有此收货地')
      await category.setValue('so')
      expect(numbers()).toEqual(['SO-so_dk', 'SO-so_dk', 'SO-so_zuru'])
      await panel.get('select[aria-label="单据来源"]').setValue('so_zuru')
      expect(numbers()).toEqual(['SO-so_zuru'])
      await category.setValue('w217')
      expect(numbers()).toEqual(['SO-so_w217'])
      await category.setValue('truck')
      expect(numbers()).toEqual(['SO-so_dk', 'SO-truck_bulk', 'SO-truck_buzzbee'])
      await panel.get('input[type="search"]').setValue('BULK')
      expect(numbers()).toEqual(['SO-truck_bulk'])
      await category.setValue('supplement')
      expect(numbers()).toEqual([])
      await panel.get('input[type="search"]').setValue('')
      expect(numbers()).toEqual(['SO-supplement'])
      await panel.get('form button').trigger('click')
      expect(numbers()).toHaveLength(8)
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('removes checked sheets across pages or all matching pages only after confirming a frozen selection', async () => {
    routeState.query = { tab: 'shipments' }
    const entries = Array.from({ length: 53 }, (_, i) => shipment(String(i), i === 52 ? '韩国' : '英国'))
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue(entries)
    const post = vi.spyOn(shippingMailApi, 'removeShipments').mockImplementation(async (_, records) => {
      list.mockResolvedValue(entries.filter(row => !records.some(record => record.id === row.id)))
      return { removed: records.length }
    })
    const { wrapper } = mountView('huaxing')
    const dialog = () => new DOMWrapper(document.body).get('[role="dialog"]')
    const action = (name: string) => wrapper.findAll('.shipment-panel header button').find(b => b.text() === name)!
    const confirm = () => dialog().findAll('button').find(b => b.text() === '确认删除')!
    try {
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
      await flushPromises()
      expect(action('选择删除').attributes('disabled')).toBeDefined()
      await rows(wrapper)[0]!.get('input[type="checkbox"]').setValue(true)
      await wrapper.get('button[aria-label="下一页"]').trigger('click')
      await wrapper.get('input[aria-label="全选本页"]').setValue(true)
      expect(wrapper.text()).toContain('已选 4 条')
      await action('选择删除').trigger('click')
      await flushPromises()
      expect(dialog().text()).toContain('已勾选的记录，共 4 条')
      await dialog().findAll('button').find(b => b.text() === '取消')!.trigger('click')
      await flushPromises()
      expect(post).not.toHaveBeenCalled()
      await wrapper.get('select[aria-label="收货地"]').setValue('英国')
      expect(action('选择删除').attributes('disabled')).toBeDefined()
      await action('一键删除').trigger('click')
      await flushPromises()
      expect(dialog().text()).toContain('全部页，共 52 条')
      expect(dialog().text()).toContain('出货确认均保留')
      await confirm().trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledOnce()
      expect(post.mock.calls[0]![1].map(row => row.id)).toEqual(entries.slice(0, 52).map(row => row.id))
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('韩国')
      await rows(wrapper)[0]!.get('input[type="checkbox"]').setValue(true)
      await action('选择删除').trigger('click')
      await flushPromises()
      post.mockRejectedValueOnce(new Error('移除失败'))
      await confirm().trigger('click')
      await flushPromises()
      expect(dialog().get('[role="alert"]').text()).toContain('移除失败')
      expect(rows(wrapper)).toHaveLength(1)
      list.mockResolvedValue([{ ...entries[52]!, revision: 'r2' }])
      await action('刷新').trigger('click')
      await flushPromises()
      expect(confirm().attributes('disabled')).toBeDefined()
      expect(dialog().text()).toContain('已变化')
    } finally {
      wrapper.unmount()
      list.mockRestore()
      post.mockRestore()
    }
  })

  it('keeps W exports separate, summarises each SO list and finds numbers beyond the first', async () => {
    routeState.query = { tab: 'shipments' }
    const numbers = Array.from({ length: 7 }, (_, i) => 'SBK' + String(i + 1).padStart(10, '0'))
    const base = { ...shipment('new', '中国'), module: 'so_w217' as const, soNo: numbers.join(' / '), plCount: 9 }
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue([
      { ...base, createdAt: '2026-12-09T16:26:57.022078' },
      { ...base, id: 'old', createdAt: '2026-12-09T15:56:34.329758', revision: 'r2' },
      { ...base, id: 'single', soNo: 'ABC/001' },
    ])
    const detail = vi.spyOn(shippingMailApi, 'getShipmentLines').mockResolvedValue([])
    const { wrapper } = mountView('huaxing')
    try {
      await flushPromises()
      await wrapper.get('thead select[aria-label="单据类型"]').setValue('w217')
      expect(rows(wrapper)[2]!.get('td:first-child button').text()).toBe('ABC/001')
      await wrapper.get('.shipment-panel input[type="search"]').setValue(numbers[6]!.toLowerCase())
      const matches = rows(wrapper)
      expect(matches).toHaveLength(2)
      expect(matches.map(row => row.get('time').text())).toEqual(['建单 2026-12-09 16:26', '建单 2026-12-09 15:56'])
      for (const row of matches) {
        const button = row.get('td:first-child button')
        expect(button.text()).toContain(numbers[0])
        expect(button.text()).toContain('共 7 个')
        expect(row.text()).not.toContain(numbers[1])
      }
      await matches[1]!.get('td:first-child button').trigger('click')
      await flushPromises()
      expect(detail).toHaveBeenCalledWith('huaxing', 'old', 'r2', 'so_w217')
      const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
      expect(dialog.text()).toContain('建单时间 2026-12-09 15:56')
      expect(dialog.findAll('[aria-label="全部 SO 号"] li').map(item => item.text())).toEqual(numbers)
    } finally {
      wrapper.unmount()
      list.mockRestore()
      detail.mockRestore()
    }
  })

  it('filters by source and opens the correct sheet even when ids overlap, with zoom and full screen', async () => {
    routeState.query = { tab: 'shipments' }
    const base = shipment('shared', '香港')
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue([
      base, { ...base, module: 'so_w217' }, { ...base, module: 'supplement' }, { ...base, module: 'truck_bulk' },
      { ...base, module: 'loading' }, { ...base, module: 'truck_export' },
    ])
    const result = { filename: '测试单.xlsx', opened: false, path: '', sheets: [
      { name: '第一页', rows: [['柜单']], cells: [[{ v: '柜单' }]] }, { name: '第二页', rows: [['普通表格']] },
    ] }
    const preview = vi.spyOn(shippingMailApi, 'previewLoadingSheet').mockResolvedValue(result)
    const w217 = vi.spyOn(shippingMailApi, 'previewW217Export').mockResolvedValue(result)
    const generated = vi.spyOn(shippingMailApi, 'previewGeneratedDoc').mockResolvedValue(result)
    const detail = vi.spyOn(shippingMailApi, 'getShipmentLines').mockResolvedValue([])
    const file = { blob: new Blob(['test']), filename: '测试单.xlsx' }
    const save = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValue({ message: '已下载', path: null })
    const dl = vi.spyOn(shippingMailApi, 'downloadLoadingSheet').mockResolvedValue(file)
    const dw = vi.spyOn(shippingMailApi, 'downloadW217Export').mockResolvedValue(file)
    const dg = vi.spyOn(shippingMailApi, 'downloadGeneratedDocAttachment').mockResolvedValue(file)
    const { wrapper } = mountView('huaxing')
    try {
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
      await flushPromises()
      const source = wrapper.get('select[aria-label="单据来源"]')
      const modal = () => new DOMWrapper(document.querySelector<HTMLElement>('[aria-label="表格预览"]')!)
      for (const [module, label, spy, endpoint] of [
        ['so_dk', '柜单', generated, 'generated-docs'],
        ['loading', '柜单', preview, 'loading-sheets'],
        ['truck_export', '车单', generated, 'generated-docs'],
        ['so_w217', '柜单', w217, 'loading-sheets/w217/exports'],
        ['supplement', '补料单', generated, 'generated-docs'],
        ['truck_bulk', '车单', generated, 'generated-docs'],
      ] as const) {
        await source.setValue(module)
        expect(rows(wrapper)).toHaveLength(1)
        const actions = rows(wrapper)[0]!.get('.actions')
        expect(actions.findAll('button').map(button => button.text())).toEqual(['查看', '体积', label, '确认出货'])
        await actions.findAll('button').find(button => button.text() === label)!.trigger('click')
        await flushPromises()
        expect(spy).toHaveBeenCalledWith('huaxing', 'shared')
        expect(modal().get('a').attributes('href')).toContain('/shipping/' + endpoint + '/shared/download?factory_id=huaxing')
        await modal().findAll('button').find(b => b.text() === '下载原文件')!.trigger('click')
        await flushPromises()
        const folder = { loading: 'so', truck_export: 'truck', so_dk: 'so', so_w217: 'w217', truck_bulk: 'truck', supplement: 'supplement' }[module]
        expect(save).toHaveBeenLastCalledWith(file.blob, file.filename, folder, 'huaxing', expect.any(Function))
        const scale = modal().get('[aria-label="预览缩放"]')
        expect(scale.text()).toContain('100%')
        await scale.get('[aria-label="放大"]').trigger('click')
        expect(scale.text()).toContain('125%')
        await modal().findAll('button').find(b => b.text() === '第二页')!.trigger('click')
        expect(modal().text()).toContain('普通表格')
        await scale.get('[aria-label="缩小"]').trigger('click')
        await scale.get('[aria-label="缩小"]').trigger('click')
        expect(scale.text()).toContain('75%')
        await scale.get('[aria-label="还原到 100%"]').trigger('click')
        expect(scale.text()).toContain('100%')
        await modal().findAll('button').find(b => b.text() === '全屏')!.trigger('click')
        expect(modal().text()).toContain('退出全屏')
        await modal().trigger('keydown', { key: 'Escape' })
        expect(modal().text()).not.toContain('退出全屏')
        await modal().trigger('keydown', { key: 'Escape' })
        expect(document.querySelector('[aria-label="表格预览"]')).toBeNull()
      }
      expect(preview).toHaveBeenCalledTimes(1)
      expect(dl).toHaveBeenCalledTimes(1)
      expect(dw).toHaveBeenCalledTimes(1)
      expect(dg).toHaveBeenCalledTimes(4)
      await rows(wrapper)[0]!.get('.actions button').trigger('click')
      expect(detail).toHaveBeenCalledWith('huaxing', 'shared', 'r1', 'truck_bulk')
    } finally {
      wrapper.unmount()
      for (const spy of [list, preview, w217, generated, detail, dl, dw, dg, save]) spy.mockRestore()
    }
  })

  it('confirms only the selected document after review and shows the saved receipt in details', async () => {
    routeState.query = { tab: 'shipments' }
    const dk = { ...shipment('one', '香港'), status: 'review', soNo: 'SO-1 / SO-2' }
    const truck = { ...dk, id: 'two', module: 'truck_bulk' as const }
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue([dk, truck, { ...dk, id: 'three', status: 'cancelled' }])
    const detail = vi.spyOn(shippingMailApi, 'getShipmentLines').mockResolvedValue([
      { contract: 'C01', filingCode: '001', description: '积木', quantity: 80, cartons: 4, cbm: 1 },
    ])
    const pending = deferred<shippingMailApi.ShipmentConfirmation>()
    const post = vi.spyOn(shippingMailApi, 'confirmShipment').mockReturnValue(pending.promise)
    const { wrapper } = mountView('huaxing')
    const dialog = () => new DOMWrapper(document.body).get('[role="dialog"]')
    try {
      await flushPromises()
      useAuthStore().$patch({ permissions: ['shipping:read'], factoryScopes: ['huaxing'] })
      await nextTick()
      expect(wrapper.find('.confirm-shipment').exists()).toBe(false)
      expect(wrapper.get('section[aria-label="出货单管理"]').text()).not.toContain('查看关联')
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'] })
      await nextTick()
      expect(wrapper.findAll('.confirm-shipment')).toHaveLength(2)
      await rows(wrapper)[0]!.get('.confirm-shipment').trigger('click')
      await flushPromises()
      expect(detail).toHaveBeenCalledWith('huaxing', 'one', 'r1', 'so_dk')
      expect(dialog().text()).toContain('SO-2')
      expect(dialog().text()).toContain('积木')
      expect(dialog().text()).toContain('只标记当前单据')
      await dialog().get('footer button:first-child').trigger('click')
      expect(post).not.toHaveBeenCalled()
      await rows(wrapper)[0]!.get('.confirm-shipment').trigger('click')
      await flushPromises()
      const button = dialog().get('footer button:last-child')
      await button.trigger('click')
      expect(button.attributes('disabled')).toBeDefined()
      await button.trigger('click')
      expect(post).toHaveBeenCalledExactlyOnceWith('huaxing', 'one', 'r1', 'so_dk')
      expect(rows(wrapper)[0]!.text()).toContain('待复核')
      const receipt = { status: 'shipped' as const, confirmedBy: '船务甲', confirmedAt: '2026-12-14T10:23:13+08:00' }
      pending.resolve(receipt)
      await flushPromises()
      expect(rows(wrapper)[0]!.text()).toContain('已出货')
      expect(rows(wrapper)[0]!.find('.confirm-shipment').exists()).toBe(false)
      expect(rows(wrapper)[1]!.text()).toContain('待复核')
      expect(rows(wrapper)[2]!.text()).toContain('已取消')
      await wrapper.get('select[aria-label="状态"]').setValue('shipped')
      expect(rows(wrapper)).toHaveLength(1)
      list.mockResolvedValue([{ ...dk, ...receipt }, truck])
      await wrapper.get('.shipment-panel header button:last-child').trigger('click')
      await flushPromises()
      await rows(wrapper)[0]!.get('td:first-child button').trigger('click')
      await flushPromises()
      expect(dialog().text()).toContain('船务甲')
      expect(dialog().text()).toContain('2026-12-14 10:23')
    } finally {
      wrapper.unmount()
      for (const spy of [list, detail, post]) spy.mockRestore()
    }
  })

  it('keeps failed confirmations unshipped and blocks a stale or unauthorized dialog', async () => {
    routeState.query = { tab: 'shipments' }
    const row = shipment('one', '香港')
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue([row])
    const detail = vi.spyOn(shippingMailApi, 'getShipmentLines').mockRejectedValueOnce(new Error('明细读取失败')).mockResolvedValue([])
    const post = vi.spyOn(shippingMailApi, 'confirmShipment').mockRejectedValue(new Error('保存失败'))
    const { wrapper } = mountView('huaxing')
    try {
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
      await flushPromises()
      await wrapper.get('.confirm-shipment').trigger('click')
      await flushPromises()
      const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
      const button = dialog.get('footer button:last-child')
      expect(button.attributes('disabled')).toBeDefined()
      await dialog.get('[role="alert"] button').trigger('click')
      await flushPromises()
      expect(button.attributes('disabled')).toBeUndefined()
      await button.trigger('click')
      await flushPromises()
      expect(dialog.text()).toContain('保存失败')
      expect(rows(wrapper)[0]!.text()).toContain('已创建')
      useAuthStore().$patch({ permissions: ['shipping:read'] })
      await nextTick()
      expect(button.attributes('disabled')).toBeDefined()
      expect(dialog.text()).toContain('没有确认出货权限')
      useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'] })
      list.mockResolvedValue([{ ...row, revision: 'r2' }])
      await wrapper.get('.shipment-panel header button:last-child').trigger('click')
      await flushPromises()
      expect(dialog.text()).toContain('单据已更新')
      expect(button.attributes('disabled')).toBeDefined()
      expect(post).toHaveBeenCalledTimes(1)
    } finally {
      wrapper.unmount()
      for (const spy of [list, detail, post]) spy.mockRestore()
    }
  })

  it('collects new destinations across pages without interrupting the current filter, page or scroll', async () => {
    routeState.query = { tab: 'shipments' }
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    const entries = Array.from({ length: 55 }, (_, i) => shipment(String(i), '美国'))
    const list = vi.spyOn(shippingMailApi, 'listShipments').mockResolvedValue(entries)
    const { wrapper } = mountView('huaxing')
    try {
      await flushPromises()
      const destination = wrapper.get<HTMLSelectElement>('select[aria-label="收货地"]')
      const names = () => destination.findAll('option').map(option => option.text())
      await destination.setValue('美国')
      await wrapper.get('button[aria-label="下一页"]').trigger('click')
      const grid = wrapper.get<HTMLElement>('[aria-label="出货单列表"]').element
      grid.scrollTop = 60
      list.mockResolvedValue([
        ...entries, shipment('new', '香港'), shipment('same', ' 香港 '), { ...shipment('blank', '英国'), soNo: '' },
      ])
      await vi.advanceTimersByTimeAsync(10_000)
      expect(names().sort()).toEqual(['全部收货地', '美国', '香港', '英国'].sort())
      expect(destination.element.value).toBe('美国')
      expect(rows(wrapper)).toHaveLength(5)
      expect(grid.scrollTop).toBe(60)
      hidden.mockReturnValue(true)
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(20_000)
      expect(list).toHaveBeenCalledTimes(2)
      hidden.mockReturnValue(false)
      list.mockResolvedValue([shipment('new', '香港')])
      document.dispatchEvent(new Event('visibilitychange'))
      await flushPromises()
      expect(names()).toEqual(['全部收货地', '香港'])
      expect(destination.element.value).toBe('')
      expect(rows(wrapper)).toHaveLength(1)
      await openMenu(wrapper, '工厂映射')
      window.dispatchEvent(new Event('focus'))
      await vi.advanceTimersByTimeAsync(10_000)
      expect(list).toHaveBeenCalledTimes(3)
    } finally {
      wrapper.unmount()
      list.mockRestore()
      hidden.mockRestore()
      vi.useRealTimers()
    }
  })

  it('rechecks changes during a read, retries temporary failures and discards superseded responses', async () => {
    routeState.query = { tab: 'shipments' }
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    const preview = vi.spyOn(shippingMailApi, 'previewGeneratedDoc').mockResolvedValue({ opened: false, path: '', sheets: [] })
    const unsubscribe = vi.fn()
    const observe = vi.spyOn(shippingMailApi, 'onShipmentChange').mockReturnValue(unsubscribe)
    const initial = deferred<shippingMailApi.ShipmentSummary[]>()
    const list = vi.spyOn(shippingMailApi, 'listShipments')
      .mockReturnValueOnce(initial.promise).mockResolvedValue([shipment('new', '西班牙')])
    const { wrapper } = mountView('huaxing')
    try {
      const changed = observe.mock.calls[0]![1]
      changed()
      changed()
      expect(list).toHaveBeenCalledTimes(1)
      initial.resolve([])
      await flushPromises()
      expect(list).toHaveBeenCalledTimes(2)
      const destination = wrapper.get('select[aria-label="收货地"]')
      expect(destination.text()).toContain('西班牙')
      list.mockRejectedValueOnce(new Error('暂时不可用'))
      await destination.trigger('focus')
      await flushPromises()
      expect(wrapper.text()).toContain('自动更新暂时失败')
      expect(destination.text()).toContain('西班牙')
      list.mockResolvedValueOnce([shipment('other', '上海')])
      window.dispatchEvent(new Event('online'))
      await flushPromises()
      expect(wrapper.text()).not.toContain('自动更新暂时失败')
      expect(destination.text()).toContain('上海')
      const stale = deferred<shippingMailApi.ShipmentSummary[]>()
      list.mockReturnValueOnce(stale.promise)
      changed()
      await wrapper.get('.shipment-panel header button:last-child').trigger('click')
      await flushPromises()
      stale.resolve([shipment('old', '旧地点')])
      await flushPromises()
      expect(destination.text()).toContain('西班牙')
      expect(destination.text()).not.toContain('旧地点')
      await rows(wrapper)[0]!.get('.actions button[title]').trigger('click')
      await flushPromises()
      expect(document.querySelector('[aria-label="表格预览"]')).not.toBeNull()
      list.mockRejectedValueOnce({ response: { status: 403 } })
      changed()
      await flushPromises()
      expect(document.querySelector('[aria-label="表格预览"]')).toBeNull()
      expect(destination.text()).toBe('全部收货地')
      expect(rows(wrapper)).toHaveLength(0)
      window.dispatchEvent(new Event('focus'))
      await flushPromises()
      expect(rows(wrapper)).toHaveLength(0)
    } finally {
      wrapper.unmount()
      list.mockRestore()
      observe.mockRestore()
      preview.mockRestore()
      hidden.mockRestore()
    }
    expect(unsubscribe).toHaveBeenCalledOnce()
  })

  it('opens the email import page by default with upload, mailbox and record blocks', async () => {
    const history = vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    const { wrapper } = mountView('huaxing')

    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('按 Ctrl+V 粘贴文档或截图')
    expect(wrapper.text()).toContain('解析资料（0个）')
    expect(wrapper.text()).toContain('AI自动解析')
    expect(wrapper.text()).toContain('从邮箱直接导入')
    expect(wrapper.text()).toContain('保存并连接')
    expect(wrapper.text()).toContain('解析记录（0）')
    expect(wrapper.text()).not.toContain('查看员 admin')
    expect(wrapper.text()).toContain('船务权限 · 全部操作')
    const menu = wrapper.get('aside[aria-label="船务系统菜单"]')
    expect(menu.text()).not.toContain('分厂归档')
    for (const item of ['邮件导入', '工厂排期单', '货号映射', '工厂映射', '卡板统计', '找提单/核对']) {
      expect(menu.text()).toContain(item)
    }

    expect(wrapper.text()).not.toContain('SHZ8265013 出货通知')
    await wrapper.findAll('button').find((button) => button.text().includes('解析记录（0）'))!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('当前厂区暂无解析记录')
    expect(wrapper.text()).not.toContain('SHZ8265013 出货通知')
    history.mockRestore()
    expect(wrapper.get('[aria-label="出货单草稿"]').text()).toContain('0 行')
    expect(rows(wrapper)).toHaveLength(0)

    expect(wrapper.text()).toContain('立即同步')
    expect(wrapper.text()).not.toContain('每天 08:00–23:00 每小时自动收件')

    for (const label of ['码头', '国家', '航次', '订仓号', '柜S/O', '船名', '合同号', '截止日期']) {
      expect(wrapper.text()).toContain(label)
    }
    expect(wrapper.get('[aria-label="出货单草稿"]').text()).not.toContain('发货商')
    expect(wrapper.find('input[aria-label="FROM / 起运港"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="TO / 目的港"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Packing List 明细')
    expect(wrapper.text()).toContain('导入工厂排期')
    expect(wrapper.findAll('button').some(button => button.text() === '创建柜货单')).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text() === '创建W柜')).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '创建W柜单')).toBe(false)
    await wrapper.findAll('button').find((button) => button.text() === '导入工厂排期')!.trigger('click')
    expect(wrapper.text()).toContain('请先上传并解析邮件或附件，再创建单据。')

    wrapper.unmount()
  })

  it.each([
    { factory: 'huaxing', sourceKind: 'a schedule suggestion', mailPo: '', manualPo: '', sentPo: '' },
    { factory: 'huaxing', sourceKind: 'conflicting suggestions', mailPo: '', manualPo: '', sentPo: '' },
    { factory: 'huaxing', sourceKind: 'a manually accepted PO', mailPo: '', manualPo: '00007', sentPo: '00007' },
    { factory: 'huaxing', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-a', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-b', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-d', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
  ] as const)('opens the cabinet for the selected $factory mail and handles $sourceKind', async ({ factory, sourceKind, mailPo, manualPo, sentPo }) => {
    const taskId = 'selected-task'
    const batch = { id: 'mail-batch', status: 'pending', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '' }
    const source = { id: 'selected-doc', task_id: taskId, module: 'so_dk', filename: 'selected.xls', created_at: '' }
    const recent = { ...source, id: 'newer-doc', task_id: 'newer-task', filename: 'newer.xls' }
    const createBatch = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue({
      batch, items: [{ id: 'mail-item', filename: 'selected.eml', status: 'pending', fields: {
        so_number: 'SO-W', contract_no: 'CON-W', po_no: mailPo, transport_company: 'Maersk A/S', shipper: 'Example Toys',
      } }],
    })
    const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch').mockResolvedValue({ batch, tasks: [{ id: taskId }] })
    const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs').mockResolvedValue({ docs: [source] })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([recent, source])
    const getDoc = vi.spyOn(shippingMailApi, 'getGeneratedDoc').mockResolvedValue({ ...source, header: { contractNo: 'CON-W' }, lines: [] })
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockResolvedValue([
      { contract_no: 'CON-W', product_code: 'ITEM-A', customer_po: '00007' },
      ...(sourceKind === 'conflicting suggestions' ? [{ contract_no: 'CON-W', product_code: 'ITEM-B', customer_po: '00008' }] : []),
    ])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const wDraft = vi.spyOn(shippingMailApi, 'getW217Draft')
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const { wrapper } = mountView(factory)
    try {
      const file = new File(['sample mail'], 'selected.eml', { type: 'message/rfc822' })
      const picker = wrapper.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [file] })
      await picker.trigger('change')
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('input[aria-label="运输公司"]').element.value).toBe('Maersk A/S')
      const checkPo = wrapper.findAll('summary').find(summary => summary.text() === '核对箱唛')!
      await checkPo.trigger('click')
      const po = wrapper.get<HTMLInputElement>('input[aria-label="PO（箱唛）"]')
      expect(po.element.value).toBe(sourceKind === 'conflicting suggestions' ? '' : mailPo || '00007')
      if (manualPo) await po.setValue(manualPo)
      await wrapper.findAll('button').find(button => button.text() === '创建柜货单')!.trigger('click')
      await flushPromises()

      expect(createBatch).toHaveBeenCalledExactlyOnceWith(factory, [file])
      expect(confirm).toHaveBeenCalledTimes(1)
      expect(confirm.mock.calls[0]?.slice(0, 3)).toEqual(['mail-batch', factory, ['mail-item']])
      expect(confirm.mock.calls[0]?.[3]).toMatchObject({
        so_number: 'SO-W', contract_no: 'CON-W', po_no: sentPo, transport_company: 'Maersk A/S',
        shipper: 'Example Toys', container_so: '', brand: '', cutoff_date: '',
      })
      expect(generate).toHaveBeenCalledExactlyOnceWith(factory, taskId, ['so'])
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab: 'so', sheet: undefined } })
      expect(getDoc).toHaveBeenCalledExactlyOnceWith(factory, 'selected-doc', { mailSource: true })
      expect(wrapper.find('form[aria-label="W 柜出货表"]').exists()).toBe(false)
      expect(wDraft).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('Casdon')
      expect(wrapper.text()).toContain('导入柜表')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it.each([
    ['创建柜货单', 'so', 'Maersk A/S'],
    ['创建车的出货单', 'truck', '指定运输公司'],
  ])('fills the carrier separately from PO in the mail summary for %s', async (action, module, carrier) => {
    const parsed = savedMail({
      id: 'booking', filename: '281773830.pdf', status: 'pending',
      fields: { so_number: '281773830', transport_company: 'Maersk A/S', po_no: '00008' },
    })
    vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue(parsed)
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch').mockResolvedValue({
      batch: parsed.batch, tasks: [{ id: 'booking-task' }],
    })
    const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs').mockResolvedValue({ docs: [] })
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    try {
      const input = () => panel.get<HTMLInputElement>('input[aria-label="运输公司"]')
      expect(input().element.value).toBe('')
      const picker = panel.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [new File(['booking'], '281773830.pdf')] })
      await picker.trigger('change')
      await flushPromises()
      expect(input().element.value).toBe('Maersk A/S')
      expect(input().element.readOnly).toBe(false)
      expect(input().element.closest('details')).toBeNull()
      expect(panel.get('input[aria-label="PO（箱唛）"]').element.closest('details')?.open).toBe(false)
      if (module === 'truck') await input().setValue(carrier)
      await panel.findAll('button').find(button => button.text() === action)!.trigger('click')
      await flushPromises()
      expect(confirm.mock.calls[0]?.[3]).toMatchObject({ transport_company: carrier, po_no: '00008' })
      expect(generate).toHaveBeenCalledExactlyOnceWith('huaxing', 'booking-task', [module])
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('creates a cabinet only from the current parsed record after a failed or late mail lookup', async () => {
    const records = ['A', 'B', 'C', 'D'].map(id => ({
      id, subject: `来源邮件 ${id}`, status: 'confirmed', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '',
    }))
    const detail = (id: string) => ({
      batch: records.find(record => record.id === id)!,
      items: [{ id: `mail-${id}`, filename: `${id}.eml`, status: 'confirmed', task_ids: [`task-${id}`], fields: {
        so_number: `SO-${id}`, transport_company: id === 'D' ? '' : 'Maersk A/S',
      } }],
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
    const createCabinet = () => panel.findAll('button').find(button => button.text() === '创建柜货单')!
    const bookingNo = () => panel.get<HTMLInputElement>('input[aria-label="订仓号"]').element.value
    try {
      await panel.findAll('button').find(button => button.text().startsWith('解析记录'))!.trigger('click')
      await flushPromises()
      await selectRecord('A')
      await flushPromises()
      expect(bookingNo()).toBe('SO-A')
      const carrier = () => panel.get<HTMLInputElement>('input[aria-label="运输公司"]').element
      expect(carrier().value).toBe('Maersk A/S')
      expect(carrier().readOnly).toBe(true)
      await selectRecord('B')
      await flushPromises()
      await createCabinet().trigger('click')
      expect(bookingNo()).toBe('')
      expect(generate).not.toHaveBeenCalled()
      expect(panel.emitted('open-module')).toBeUndefined()
      expect(panel.text()).toContain('请先重新打开有邮件明细的解析记录')

      await selectRecord('C')
      expect(createCabinet().attributes('disabled')).toBeDefined()
      await selectRecord('D')
      await flushPromises()
      earlier.resolve(detail('C'))
      await flushPromises()
      expect(bookingNo()).toBe('SO-D')
      expect(carrier().value).toBe('')
      await createCabinet().trigger('click')
      await flushPromises()
      expect(generate).toHaveBeenCalledExactlyOnceWith('huaxing', 'task-D', ['so'])
      expect(panel.emitted('open-module')).toEqual([['so', 'task-D']])

      const rowCreation = deferred<ReturnType<typeof detail>>()
      getBatch.mockReturnValueOnce(rowCreation.promise)
      await panel.findAll('tbody tr').find(row => row.text().includes('来源邮件 A'))!
        .get('select[aria-label="从解析记录创建单据"]').setValue('so')
      expect(createCabinet().attributes('disabled')).toBeDefined()
      await createCabinet().trigger('click')
      expect(generate).toHaveBeenCalledTimes(1)
      rowCreation.resolve(detail('A'))
      await flushPromises()
      expect(generate).toHaveBeenLastCalledWith('huaxing', 'task-A', ['so'])
      expect(panel.emitted('open-module')).toEqual([['so', 'task-D'], ['so', 'task-A']])
      expect(panel.emitted('open-w217')).toBeUndefined()
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('saves pasted documents and images as records while preserving ordinary field paste', async () => {
    const documentFile = new File(['pdf sample'], 'booking.pdf', { type: 'application/pdf' })
    const screenshot = new File(['image sample'], 'clipboard', { type: 'image/png' })
    const save = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockImplementation(async (_factory, [file]) => savedMail({
      id: file!.name,
      filename: file!.name,
      fields: file!.type === 'image/png' ? { so_number: 'TEST926431', contract_no: '0001208' } : {},
      items: [], warnings: [], status: 'pending',
      attachments: file!.type === 'image/png' ? [{ filename: file!.name, kind: 'image', text: 'Booking No: TEST926431' }] : [],
    }))
    const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch')
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockResolvedValue([])
    const panel = mount(ShippingEmailImportPanel, { attachTo: document.body, props: { factoryId: 'huaxing' } })
    const paste = (target: EventTarget, data: Partial<DataTransfer>) => {
      const event = new Event('paste', { bubbles: true, cancelable: true })
      Object.defineProperty(event, 'clipboardData', { value: data })
      target.dispatchEvent(event)
      return event
    }
    try {
      const area = panel.get('[aria-label="选择、粘贴或拖入邮件、文档和图片"]')
      const pasteFiles = paste(area.element, { files: [documentFile] as unknown as FileList })
      await flushPromises()
      expect(pasteFiles.defaultPrevented).toBe(true)
      expect(save).toHaveBeenLastCalledWith('huaxing', [documentFile])

      paste(window, { items: [{ kind: 'file', getAsFile: () => screenshot }] as unknown as DataTransferItemList })
      await flushPromises()
      expect(save).toHaveBeenLastCalledWith('huaxing', [expect.objectContaining({ name: '粘贴图片.png', type: 'image/png' })])
      const booking = panel.get<HTMLInputElement>('input[aria-label="订仓号"]')
      expect(booking.element.value).toBe('TEST926431')
      expect(panel.get<HTMLInputElement>('input[aria-label="合同号"]').element.value).toBe('0001208')
      expect(panel.get('details pre').text()).toContain('Booking No: TEST926431')
      expect(confirm).not.toHaveBeenCalled()

      const fieldPaste = paste(booking.element, { getData: () => 'LOT-EDIT' })
      expect(fieldPaste.defaultPrevented).toBe(false)
      expect(save).toHaveBeenCalledTimes(2)

      paste(area.element, { getData: () => 'D:\\shipping\\booking.pdf' })
      await flushPromises()
      expect(panel.get('[role="alert"]').text()).toContain('剪贴板中只有文件路径')
      expect(save).toHaveBeenCalledTimes(2)

      paste(area.element, { getData: () => 'Booking No: TEST926432\n合同号：0001209' })
      await flushPromises()
      expect(save).toHaveBeenLastCalledWith('huaxing', [expect.objectContaining({ name: '粘贴文档.txt', type: 'text/plain' })])
      expect(panel.find('details pre').exists()).toBe(false)
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('opens the file picker from the upload area and keeps clipboard and drop actions separate', async () => {
    const read = vi.fn().mockResolvedValueOnce([
      { types: ['image/png'], getType: vi.fn().mockResolvedValue(new Blob(['screenshot'], { type: 'image/png' })) },
    ]).mockRejectedValueOnce(new DOMException('Clipboard access denied', 'NotAllowedError'))
    vi.stubGlobal('navigator', { clipboard: { read } })
    const save = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue(savedMail({
      id: 'clipboard-image', filename: '粘贴图片.png', status: 'pending', fields: {}, warnings: [], items: [],
    }))
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    const panel = mount(ShippingEmailImportPanel, { attachTo: document.body, props: { factoryId: 'huaxing' } })
    try {
      const area = panel.get('[aria-label="选择、粘贴或拖入邮件、文档和图片"]')
      const picker = vi.spyOn(panel.get<HTMLInputElement>('input[type="file"]').element, 'click')
      const button = (label: string) => panel.findAll('button').find(control => control.text() === label)!
      await area.trigger('click')
      await area.get('p').trigger('click')
      await area.trigger('keydown', { key: 'Enter' })
      await area.trigger('keydown', { key: ' ' })
      expect(picker).toHaveBeenCalledTimes(4)
      await button('选择文件').trigger('click')
      expect(picker).toHaveBeenCalledTimes(5)

      await button('粘贴图片').trigger('click')
      await flushPromises()
      expect(save).toHaveBeenCalledExactlyOnceWith('huaxing', [expect.objectContaining({ name: '粘贴图片.png', type: 'image/png' })])
      await button('粘贴图片').trigger('click')
      await flushPromises()
      expect(panel.get('[role="alert"]').text()).toContain('按 Ctrl+V 粘贴截图')
      expect(document.activeElement).toBe(area.element)
      expect(save).toHaveBeenCalledTimes(1)

      const droppedDocument = new File(['document'], 'booking.pdf', { type: 'application/pdf' })
      await area.trigger('drop', { dataTransfer: { files: [droppedDocument] } })
      await flushPromises()
      expect(save).toHaveBeenCalledTimes(2)
      expect(save).toHaveBeenLastCalledWith('huaxing', [droppedDocument])
      expect(picker).toHaveBeenCalledTimes(5)
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('shows the recognized CFS image rows and subtotals without treating several bookings as one shipment', async () => {
    const filename = 'CFS.png'
    const stored = savedMail({
      id: 'cfs-image', filename, fields: {}, status: 'needs_review', warnings: ['图片含多个订舱号，请核对明细后按订舱号分别导入出货单。'],
      packing_schedule_rows: 2,
      attachments: [{ filename, kind: 'image', layout: 'cfs_packing_list', review_only: true, text: 'CFS SO NO' }],
      items: [
        { booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00420', cartons: 10, boards: null, gross_weight: 12.35, cbm: .6 },
        { booking_no: 'SBK0000123457', customer_po: '00059', product_code: '00019', cartons: 6, boards: null, gross_weight: 3.8, cbm: .25 },
      ],
    })
    vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue(stored)
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([stored.batch])
    vi.spyOn(shippingMailApi, 'getShippingMailBatch').mockResolvedValue(stored)
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    try {
      const input = panel.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['test'], filename, { type: 'image/png' })] })
      await input.trigger('change')
      await flushPromises()
      expect(panel.text()).toContain('解析记录（1）')
      await panel.get('button[aria-expanded="false"]').trigger('click')
      await flushPromises()
      await panel.findAll('tbody tr').find(row => row.text().includes(filename))!.trigger('click')
      await flushPromises()
      const table = panel.get('[aria-label="CFS 出货明细 CFS.png"]')
      const rows = table.findAll('tbody tr')
      expect(rows).toHaveLength(2)
      expect(rows[0]!.findAll('td').map(cell => cell.text())).toEqual(['SBK0000123456', '00057', '—', '00420', '10', '—', '12.35', '0.6', '—', '—'])
      expect(rows[1]!.get('td').text()).toBe('SBK0000123457')
      expect(table.findAll('tfoot td').slice(0, 4).map(cell => cell.text())).toEqual(['16', '—', '16.15', '0.85'])
      expect(panel.get<HTMLSelectElement>('select[aria-label="导入范围"]').element.value).toBe('all')
      expect(panel.text()).not.toContain('请核对明细后按订舱号分别导入出货单')
      expect(panel.find('input[aria-label="订仓号"]').exists()).toBe(false)
      expect(panel.findAll('button').some(button => button.text() === '整表导入工厂排期（2 行）')).toBe(true)
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('imports every row from a reopened CFS file and opens the matching factory schedule groups', async () => {
    const stored = savedMail({
      id: 'cfs-image', filename: 'CFS.png', status: 'needs_review',
      attachments: [{ filename: 'CFS.png', kind: 'image', layout: 'cfs_packing_list' }],
      packing_schedule_rows: 2,
      items: [
        { booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00420' },
        { booking_no: 'SBK0000123457', customer_po: '00059', product_code: '00019' },
      ],
    })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([stored.batch])
    const openRecord = vi.spyOn(shippingMailApi, 'getShippingMailBatch').mockResolvedValue(stored)
    const importSchedule = vi.spyOn(shippingMailApi, 'importShippingPackingSchedule').mockResolvedValue({
      batch: stored.batch, tasks: [{ id: 't1' }, { id: 't2' }],
    })
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [
      { task_id: 't1', so_number: 'SBK0000123456', contract_no: '00057', product_code: '00420' } as shippingMailApi.ShippingScheduleRow,
      { task_id: 't2', so_number: 'SBK0000123457', contract_no: '00059', product_code: '00019' } as shippingMailApi.ShippingScheduleRow,
      { task_id: 'prior', so_number: 'prior-booking', contract_no: '09301', product_code: '67890' } as shippingMailApi.ShippingScheduleRow,
    ], tasks: 3 })
    const { wrapper } = mountView('huaxing')
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text().startsWith('解析记录'))!.trigger('click')
      await wrapper.findAll('tbody tr').find(row => row.text().includes('CFS.png'))!.trigger('click')
      await flushPromises()
      await wrapper.get('select[aria-label="导入范围"]').setValue('SBK0000123456')
      await wrapper.findAll('button').find(button => button.text() === '整表导入工厂排期（2 行）')!.trigger('click')
      await flushPromises()
      expect(importSchedule).toHaveBeenCalledExactlyOnceWith('saved-batch', 'huaxing', 'cfs-image')
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab: 'orders', sheet: undefined } })
      expect(rows(wrapper).map(row => [row.get('button').text(), row.get('button').attributes('aria-label')])).toEqual([
        ['00057', '查看 SO SBK0000123456'], ['00059', '查看 SO SBK0000123457'],
      ])
      await wrapper.findAll('button').find(button => button.text() === '查看全部排期')!.trigger('click')
      expect(rows(wrapper)).toHaveLength(3)

      openRecord.mockResolvedValue({ batch: stored.batch, items: [{
        ...stored.items[0]!, status: 'confirmed', packing_schedule_rows: 0, task_ids: ['t1', 't2'],
      }] })
      await openMenu(wrapper, '邮件导入')
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text().startsWith('解析记录'))!.trigger('click')
      await wrapper.findAll('tbody tr').find(row => row.text().includes('CFS.png'))!.trigger('click')
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '查看关联工厂排期')!.trigger('click')
      await flushPromises()
      expect(importSchedule).toHaveBeenCalledTimes(1)
      expect(rows(wrapper)).toHaveLength(2)
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('一次收录整批邮件的不同详细地址，跳过缺少详细地址的邮件', async () => {
    const saved = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => saved.get(key) ?? null,
      setItem: (key: string, value: string) => saved.set(key, value),
    })
    const result = savedMail({ id: 'a', filename: 'a.eml', status: 'pending', fields: { from_port: '蛇口' } })
    const addresses = ['妈湾集装箱码头，临海大道', 'MCT（海星港口），位于深圳蛇口', 'MCT (海星港口), 位于深圳蛇口']
    result.items.push(...addresses.map((origin_port_detail, i) => ({
      id: String(i), filename: i + '.eml', status: 'pending', factory_id: 'huaxing', origin_port_detail,
    })))
    vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue(result)
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    try {
      const input = panel.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { configurable: true, value: result.items.map(i => new File(['mail'], i.filename)) })
      await input.trigger('change')
      await flushPromises()
      const entry = [...saved.entries()].find(([key]) => key.startsWith('shipping-options:huaxing:') && key.endsWith(':originPortDetail'))
      expect(JSON.parse(entry![1]).added).toEqual(addresses.slice(0, 2))
    } finally {
      panel.unmount()
      vi.unstubAllGlobals()
      vi.restoreAllMocks()
    }
  })

  it('keeps booking and container references separate and displays only evidenced mail fields', async () => {
    const result = savedMail({
      id: 'booking', filename: 'example.pdf', status: 'pending', fields: {
        booking_format: 'ONE', terminal: '盐田国际码头', destination_country: '美国', voyage_no: '001E',
        booking_no: 'BN000102', so_number: 'BN000102', container_so: 'SO000103', vessel_name: 'ONE EXAMPLE',
        shipper: 'Example Toys', contract_no: 'CT001', transport_company: 'ONE', container_type: '2*40HQ',
        cutoff_date: '2026-12-18T09:00', brand: 'EXAMPLE', booking_reference: 'REF-001',
      }, items: [], attachments: [], warnings: [],
    })
    const second = savedMail({
      id: 'do', filename: 'delivery.pdf', status: 'pending',
      fields: {
        booking_format: 'Delivery Order', delivery_date: '2026-12-18', so_number: 'DO00-1234', customer: '货代',
        delivery_customer: '明细客户甲', delivery_reference: 'CQ00-1234',
      },
      items: [{ contract_no: 'CT001', product_code: 'A' }, { contract_no: 'CT002', product_code: 'B' }],
      attachments: [], warnings: [],
    })
    const upload = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValueOnce(result).mockResolvedValueOnce(second)
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockResolvedValue([])
    const panel = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    const picker = panel.get('input[type="file"]')
    const select = async (name: string) => {
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [new File(['pdf'], name)] })
      await picker.trigger('change')
      await flushPromises()
    }
    const field = (name: string) => panel.get<HTMLInputElement>(`input[aria-label="${name}"]`).element.value
    try {
      await select('example.pdf')
      expect(panel.find('input[aria-label="发货商"]').exists()).toBe(false)
      expect(['码头', '国家', '航次', '订仓号', '柜S/O', '船名', '合同号', '运输公司', '柜型', '截止日期', '品牌名称'].map(field))
        .toEqual(['盐田国际码头', '美国', '001E', 'BN000102', 'SO000103', 'ONE EXAMPLE', 'CT001',
          'ONE', '2*40HQ', '2026-12-18T09:00', 'EXAMPLE'])
      const references = () => panel.get('dl[aria-label="原件参考信息"]').findAll('dd').map(node => node.text())
      expect(references()).toEqual(['REF-001'])
      await select('delivery.pdf')
      expect(references()).toEqual(['货代', '明细客户甲', 'CQ00-1234'])
      expect(field('订仓号')).toBe('DO00-1234')
      expect(['柜S/O', '合同号', '运输公司', '截止日期', '品牌名称'].map(field)).toEqual(['', '', '', '', ''])
      expect(panel.text()).toContain('入仓日期 2026-12-18')
      for (const key of ['shipment_id', 'other_reference_2']) {
        upload.mockResolvedValueOnce(savedMail({
          id: key, filename: key + '.pdf', status: 'pending', fields: { so_number: 'BN12345', [key]: 'REF-' + key },
          items: [], attachments: [], warnings: [],
        }))
        await select(key + '.pdf')
        expect(references()).toEqual(['REF-' + key])
        expect(field('PO（箱唛）')).toBe('')
      }
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it('keeps a replacement upload and its schedule lookup isolated from earlier responses', async () => {
    const preview = (id: string) => savedMail({
      id, filename: `${id}.eml`, status: 'pending', fields: {
        so_number: `SO-${id}`, contract_no: 'SHARED-CONTRACT', transport_company: id === 'C' ? '' : 'Maersk A/S',
      }, items: [], attachments: [], warnings: [],
    })
    const first = deferred<ReturnType<typeof preview>>()
    const second = deferred<ReturnType<typeof preview>>()
    const oldSchedule = deferred<Awaited<ReturnType<typeof shippingMailApi.searchScheduleProducts>>>()
    vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
      .mockResolvedValueOnce(preview('C'))
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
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
      expect(panel.findAll('button').find(button => button.text() === '创建柜货单')?.attributes('disabled')).toBeDefined()

      second.resolve(preview('B'))
      await flushPromises()
      expect(summary('订仓号')).toBe('SO-B')
      expect(summary('运输公司')).toBe('Maersk A/S')
      await selectFile('C')
      await flushPromises()
      oldSchedule.resolve([{ contract_no: 'SHARED-CONTRACT', product_code: 'B', customer_po: 'OLD-PO', brand: '旧品牌' }])
      await flushPromises()
      expect(summary('订仓号')).toBe('SO-C')
      expect(summary('运输公司')).toBe('')
      expect(summary('PO（箱唛）')).toBe('')
      expect(summary('品牌名称')).toBe('')
    } finally {
      panel.unmount()
      vi.restoreAllMocks()
    }
  })

  it.each([
    { action: '导入柜货单', tab: 'so', sheet: undefined, factory: 'huaxing' as const },
    { action: '导入车的出货单', tab: 'truck', sheet: undefined, factory: 'huaxing' as const },
    { action: '导入柜货单', tab: 'so', sheet: undefined, factory: 'huakang-a' as const },
  ].flatMap(target => [
    { ...target, scope: 'all' },
    { ...target, scope: 'SBK0000123456' },
  ]))('imports $scope via $action in $factory and keeps edits across the schedule page', async ({ action, tab, sheet, scope, factory }) => {
    const stored = savedMail({
      id: 'cfs-image', filename: 'CFS.png', status: 'needs_review',
      attachments: [{ filename: 'CFS.png', kind: 'image', layout: 'cfs_packing_list', review_only: true }],
      items: [
        { trading_house: '甲行', client: '乙客户', booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00420', cartons: 10, gross_weight: 12, cbm: .6 },
        { trading_house: '甲行', client: '乙客户', booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00500', cartons: 3.4, gross_weight: 12, net_weight: 9, cbm: .6 },
        { booking_no: 'SBK0000123457', customer_po: '00059', product_code: '00019', cartons: 6, gross_weight: 4, cbm: .25 },
        { booking_no: 'SBK0000123458', customer_po: '00060', product_code: '00420', cartons: 8, gross_weight: 6, cbm: .4 },
        { booking_no: 'SBK0000123459', customer_po: '00061', product_code: '00501', cartons: 9, gross_weight: 10, cbm: .5 },
        { booking_no: 'SBK0000123460', customer_po: '00062', product_code: '00019', cartons: 7, gross_weight: 5, cbm: .3 },
        { booking_no: 'SBK0000123457', customer_po: '00059', product_code: '00600', cartons: 11, gross_weight: 8, cbm: .7 },
      ],
    })
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([stored.batch])
    vi.spyOn(shippingMailApi, 'getShippingMailBatch').mockResolvedValue(stored)
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const wDraft = vi.spyOn(shippingMailApi, 'getW217Draft')
    const confirm = vi.spyOn(shippingMailApi, 'confirmShippingMailBatch')
    const generate = vi.spyOn(shippingMailApi, 'generateShippingDocs')
    const draftCabinet = vi.spyOn(shippingMailApi, 'draftLoadingSheet')
    const draftTruck = vi.spyOn(shippingMailApi, 'draftBulkTruckSheet')
    vi.stubGlobal('localStorage', {
      getItem: vi.fn((key: string) => key.includes('-last-task:') ? 'unrelated-task' : null),
      setItem: vi.fn(),
    })
    const { wrapper } = mountView(factory)
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text().startsWith('解析记录'))!.trigger('click')
      await flushPromises()
      await wrapper.findAll('tbody tr').find(row => row.text().includes('CFS.png'))!.trigger('click')
      await flushPromises()
      const transfer = wrapper.findAll('button').find(button => button.text() === action)!
      expect(transfer.attributes('disabled')).toBeUndefined()
      const range = wrapper.get<HTMLSelectElement>('select[aria-label="导入范围"]')
      expect(range.element.selectedOptions[0]?.textContent).toContain('全部明细 · 7 行')
      if (scope !== 'all') await range.setValue(scope)
      await transfer.trigger('click')
      await flushPromises()
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab, sheet } })
      const editorSelector = tab === 'so' ? 'section[aria-label="柜货单"]' : 'section[aria-label="车的出货单"]'
      const editor = wrapper.get(editorSelector)
      const details = editor.findAll('tr[data-shipping-detail]')
      const expected = stored.items[0]!.items!.filter(line => scope === 'all' || line.booking_no === scope)
      if (tab === 'so') {
        expect(editor.get<HTMLInputElement>('input[aria-label="洋行/客名"]').element.value).toBe(scope === 'all' ? '' : '甲行')
        expect(editor.get<HTMLInputElement>('input[aria-label="第1行洋行/客名"]').element.value).toBe('甲行')
      }
      expect(details).toHaveLength(scope === 'all' ? 7 : 2)
      for (const [index, line] of expected.entries()) {
        const row = details[index]!
        const values = row.findAll<HTMLInputElement>('input').map(input => input.element.value)
        expect(values).toContain(line.product_code)
        expect(values).toContain(line.customer_po)
        if (sheet || tab === 'truck') expect(values).toContain(line.booking_no)
        else if (scope === 'all') {
          expect(row.get<HTMLInputElement>(`input[aria-label="第${index + 1}行SO"]`).element.value).toBe(line.booking_no)
          expect(row.get('td[data-pin="contract"]').text()).not.toContain(line.booking_no)
        }
      }
      if (scope === 'all' && !sheet) {
        const header = editor.findAll<HTMLInputElement>('label input').filter(input => !input.element.closest('tr'))
        expect(header.map(input => input.element.value)).not.toContain('SBK0000123456')
      }
      expect(wDraft).not.toHaveBeenCalled()
      const headerValue = tab === 'so' ? '南沙' : '2026-12-27'
      const headerField = tab === 'so'
        ? editor.get<HTMLInputElement>('input[aria-label="出港口"]')
        : editor.get<HTMLInputElement>('[aria-label="车单资料"] input[type="date"]')
      await headerField.setValue(headerValue)
      await headerField.trigger('blur')
      const po = details[0]!.findAll<HTMLInputElement>('input').filter(input => input.element.value === '00057').at(-1)!
      await po.setValue('000571')
      vi.stubGlobal('scrollY', 950)
      const scroll = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
      await editor.findAll('button').find(button => button.text().includes('返回工厂排期'))!.trigger('click')
      await flushPromises()
      expect(scroll).toHaveBeenCalledWith(expect.objectContaining({ top: 0, behavior: 'instant' }))
      expect(wrapper.find(editorSelector).exists()).toBe(false)
      const actionLabel = tab === 'truck' ? '车单/散货单' : '柜货单'
      await wrapper.get(`button[aria-label="${actionLabel}"]`).trigger('click')
      await flushPromises()
      const restored = wrapper.get(editorSelector)
      expect(restored.findAll<HTMLInputElement>('input').map(input => input.element.value)).toContain(headerValue)
      expect(restored.get('tr[data-shipping-detail]').findAll<HTMLInputElement>('input').map(input => input.element.value)).toContain('000571')
      expect(restored.findAll('tr[data-shipping-detail]')).toHaveLength(expected.length)
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab, sheet } })
      expect(draftCabinet).not.toHaveBeenCalled()
      expect(draftTruck).not.toHaveBeenCalled()
      expect(confirm).not.toHaveBeenCalled()
      expect(generate).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it.each([
    { tab: 'so', module: 'so_dk', action: '创建柜货单', booking: 'SO-B' },
    { tab: 'truck', module: 'truck_bulk', action: '创建车的出货单', booking: '' },
  ])('华登从 $tab 核对同批第二封同步邮件，仅在点击「$action」后确认该封并制单', async ({ tab, module, action, booking }) => {
    const list = await mountHuadengMailList(tab, booking)
    const { wrapper, panel, review, first, second, batch, factory, confirm, generate } = list
    const doc = { id: 'doc-B', task_id: 'task-B', module, filename: 'B.xlsx', created_at: batch.created_at }
    const confirmation = deferred<shippingMailApi.ShippingMailConfirmResult>()
    confirm.mockReturnValue(confirmation.promise)
    generate.mockImplementation(async () => {
      list.listDocs.mockImplementation(async (_, target) => target === tab ? [doc] : [])
      list.synced.mockResolvedValue([first, { ...second, status: 'confirmed', task_ids: [doc.task_id] }])
      return { docs: [doc] }
    })
    const getDoc = vi.spyOn(shippingMailApi, 'getGeneratedDoc').mockResolvedValue({
      ...doc, sourceFactoryId: factory, header: { bookingNo: 'SO-B' }, lines: [],
    })
    vi.spyOn(shippingMailApi, 'getMailScheduleCandidates').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'draftLoadingSheet').mockResolvedValue({
      taskId: doc.task_id, number: '', lines: [], totals: {},
      header: {
        shipper: '', consignee: '', tradingCompany: '', soNo: 'SO-B', vessel: '', voyage: '', containerType: '',
        cutoff: '', sheetDate: '', preparer: '', brandNote: '', originPort: '', transportCompany: '', number: '',
        plate: '', containerNo: '', sealNo: '', tareWeight: '', destinationCountry: '', bookingDate: '', photoNote: '', department: '',
      },
    })
    vi.spyOn(shippingMailApi, 'draftBulkTruckSheet').mockResolvedValue({
      taskId: doc.task_id, lines: [], totals: {},
      header: { toNames: [], fromName: '', sheetDate: '', vehicle: '', transport: '', truckType: '', tradeTerm: '', tableName: '', cutoff: '', originPort: '' },
    })

    expect(list.synced).toHaveBeenCalledWith(factory, expect.any(AbortSignal))
    expect(panel().text()).toContain('邮件信息资料')
    expect(panel().text()).toContain(first.subject)
    expect(review.text()).toContain('待确认')
    await review.trigger('click')
    await flushPromises()

    expect(list.getBatch).toHaveBeenCalledExactlyOnceWith(factory, batch.id)
    const draft = wrapper.get('[aria-label="邮件导入"] [aria-label="出货单草稿"]')
    expect(draft.get<HTMLSelectElement>('select').element.value).toBe(second.id)
    const carrier = draft.get<HTMLInputElement>('input[aria-label="运输公司"]').element
    expect(carrier.value).toBe('乙运输')
    expect(carrier.readOnly).toBe(true)
    const bookingInput = draft.get<HTMLInputElement>('input[aria-label="订仓号"]')
    expect(bookingInput.element.value).toBe(booking)
    expect(confirm).not.toHaveBeenCalled()
    expect(generate).not.toHaveBeenCalled()

    const create = draft.findAll('button').find(button => button.text() === action)!
    if (!booking) {
      expect(bookingInput.element.readOnly).toBe(false)
      await bookingInput.setValue('   ')
      await create.trigger('click')
      expect(draft.text()).toContain('补填订舱号')
      await bookingInput.setValue('SO-B')
      expect(confirm).not.toHaveBeenCalled()
      expect(generate).not.toHaveBeenCalled()
    }
    await create.trigger('click')
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0]?.slice(0, 4)).toEqual([batch.id, factory, [second.id], booking ? {} : { so_number: 'SO-B' }])
    expect(generate).not.toHaveBeenCalled()
    confirmation.resolve({ batch, tasks: [{ id: doc.task_id }] })
    await flushPromises()
    expect(generate).toHaveBeenCalledExactlyOnceWith(factory, doc.task_id, [tab])
    expect(list.listDocs).toHaveBeenCalledWith(factory, tab, doc.task_id)
    expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab, sheet: undefined } })
    expect(getDoc).toHaveBeenCalledExactlyOnceWith(factory, doc.id, { mailSource: true })
    expect(panel().text()).toContain(first.subject)
    expect(panel().text()).not.toContain(second.subject)
    expect(panel().text()).toContain(doc.filename)
  })

  it.each([
    { original: 'SO-old', manual: '', expected: 'SO-new' },
    { original: 'independent', manual: '', expected: 'independent' },
    { original: 'SO-old', manual: 'manual', expected: 'manual' },
  ])('更正同步邮件订舱号和截止日期，柜 S/O 从 $original 跟随或保留为 $expected', async ({ original, manual, expected }) => {
    const { wrapper, review, batch, factory, second, confirm, getBatch, items } = await mountHuadengMailList('so', 'SO-old')
    getBatch.mockResolvedValueOnce({ batch, items: [items[0]!, {
      ...items[1]!, fields: { ...items[1]!.fields, booking_no: 'SO-old', container_so: original },
    }] })
    await review.trigger('click')
    await flushPromises()
    const draft = wrapper.get('[aria-label="出货单草稿"]')
    const container = draft.get<HTMLInputElement>('input[aria-label="柜S/O"]')
    if (manual) await container.setValue(manual)
    await draft.get('input[aria-label="订仓号"]').setValue('SO-new')
    expect(container.element.value).toBe(expected)
    await draft.get('input[aria-label="截止日期"]').setValue('2026-12-29')
    await draft.findAll('button').find(button => button.text() === '创建柜货单')!.trigger('click')
    await flushPromises()
    expect(confirm.mock.calls[0]?.slice(0, 4)).toEqual([batch.id, factory, [second.id], {
      so_number: 'SO-new', cutoff_date: '2026-12-29', ...(original !== expected ? { container_so: expected } : {}),
    }])
  })

  it.each([
    { error: '关联邮件不存在', change: { id: 'replaced' } },
    { error: '邮件批次不一致', change: { batch_id: 'different-batch' } },
    { error: '邮件来源厂区不一致', change: { factory_id: 'huaxing' } },
  ])('华登打开同步邮件遇到「$error」不会回退到同批第一封或制单', async ({ error, change }) => {
    const { wrapper, review, getBatch, batch, items, confirm, generate } = await mountHuadengMailList('so', 'SO-B')
    getBatch.mockResolvedValueOnce({ batch, items: [items[0]!, { ...items[1]!, ...change }] })
    await review.trigger('click')
    await flushPromises()
    const mail = wrapper.get('[aria-label="邮件导入"]')
    expect(mail.text()).toContain(error)
    expect(mail.get<HTMLInputElement>('input[aria-label="订仓号"]').element.value).toBe('')
    await mail.findAll('button').find(button => button.text() === '创建柜货单')!.trigger('click')
    await flushPromises()
    expect(confirm).not.toHaveBeenCalled()
    expect(generate).not.toHaveBeenCalled()
  })

  it('selects the explicitly requested cabinet mail in a cached editor, including the same task again', async () => {
    stubMappingStorage()
    const stored = [
      { id: 'generated-a', task_id: 'task-a', factory_id: 'huaxing', module: 'so_dk', filename: '邮件 A.xls', created_at: '' },
      { id: 'generated-b', task_id: 'task-b', factory_id: 'huaxing', module: 'so_dk', filename: '邮件 B.xls', created_at: '' },
    ]
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue(stored)
    const detail = vi.spyOn(shippingMailApi, 'getGeneratedDoc').mockImplementation(async (_, id) => ({
      ...stored.find(record => record.id === id)!, header: {}, lines: [],
    }))
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const wDraft = vi.spyOn(shippingMailApi, 'getW217Draft')
    const { wrapper } = mountView('huaxing')
    const mail = () => wrapper.getComponent(ShippingEmailImportPanel)
    try {
      mail().vm.$emit('open-module', 'so', 'task-a')
      await flushPromises()
      expect(detail).toHaveBeenLastCalledWith('huaxing', 'generated-a', { mailSource: true })
      expect(wrapper.text()).toContain('Casdon')

      for (const taskId of ['task-b', 'task-b']) {
        const previous = detail.mock.calls.length
        await openMenu(wrapper, '邮件导入')
        mail().vm.$emit('open-module', 'so', taskId)
        await flushPromises()
        expect(detail).toHaveBeenCalledTimes(previous + 1)
        expect(detail).toHaveBeenLastCalledWith('huaxing', 'generated-b', { mailSource: true })
        expect(wDraft).not.toHaveBeenCalled()
      }
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('clears cached drafts and pending CFS lines when the account or factory changes', async () => {
    stubMappingStorage()
    routeState.query = { tab: 'so', sheet: 'w217' }
    vi.spyOn(shippingTasksApi, 'listShippingTasks').mockResolvedValue([])
    const history = vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const initial = deferred<Awaited<ReturnType<typeof shippingMailApi.listGeneratedDocs>>>()
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([]).mockReturnValueOnce(initial.promise)
    const { wrapper, store } = mountView('huakang-a')
    const auth = useAuthStore()
    const head = () => wrapper.get<HTMLInputElement>('section[aria-label="柜货单"] input[aria-label="搜索合同号或备案货号"]')
    try {
      await flushPromises()
      await head().setValue('账号切换前的搜索词')
      queuePackingLines('huakang-a', [{ product_code: '账号切换前的货号', cartons: 1 }], 'cabinet')
      auth.$patch({ currentUser: {
        id: 'next-user', username: 'next-user', display_name: '验收用户', roles: [], permissions: [], factory_scopes: [],
        department_scopes: [], grants: [], force_password_change: false,
      } })
      await flushPromises()
      initial.resolve([{ id: 'old', task_id: 'old', module: 'so_dk', filename: '旧账号请求.xls', created_at: '' }])
      await flushPromises()
      expect(wrapper.text()).not.toContain('旧账号请求.xls')
      expect(head().element.value).not.toBe('账号切换前的搜索词')
      expect(wrapper.findAll<HTMLInputElement>('input').map(field => field.element.value)).not.toContain('账号切换前的货号')
      await head().setValue('旧厂区搜索词')
      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(history.mock.calls.at(-1)?.[0]).toBe('huaxing')
      expect(head().element.value).not.toBe('旧厂区搜索词')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('reloads an explicitly requested truck task over a cached mail seed', async () => {
    stubMappingStorage()
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'searchScheduleProducts').mockResolvedValue([])
    const getDraft = vi.spyOn(shippingMailApi, 'draftBulkTruckSheet').mockImplementation(async (_, taskId) => ({
      taskId, lines: [], totals: {},
      header: { toNames: [], fromName: '', sheetDate: '', vehicle: taskId === 'mail-task' ? 'D101' : '', transport: '', truckType: '', tradeTerm: '', tableName: '', cutoff: '', originPort: '' },
    }))
    const { wrapper } = mountView('huaxing')
    const openMailTruck = () => wrapper.getComponent(ShippingEmailImportPanel).vm.$emit('open-module', 'truck', 'mail-task')
    const vehicle = () => wrapper.get<HTMLInputElement>('input[aria-label="D车编号"]')
    try {
      openMailTruck()
      await flushPromises()
      expect(vehicle().element.value).toBe('101')
      wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-truck', {
        mode: 'bulk', taskId: 'seed-task', filename: '车单.xls', header: { vehicle: 'D002车' }, lines: [],
      })
      await flushPromises()
      expect(vehicle().element.value).toBe('002')
      await openMenu(wrapper, '邮件导入')
      openMailTruck()
      await flushPromises()
      expect(getDraft).toHaveBeenLastCalledWith('huaxing', 'mail-task')
      expect(vehicle().element.value).toBe('101')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('uses the Casdon editor for old W217 bookmarks and returns to it from the schedule', async () => {
    stubMappingStorage()
    routeState.query = { tab: 'so', sheet: 'w217' }
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const getDraft = vi.spyOn(shippingMailApi, 'getW217Draft')
    const { wrapper } = mountView('huakang-a')
    try {
      await flushPromises()
      const editor = wrapper.get('section[aria-label="柜货单"]')
      expect(editor.text()).toContain('Casdon')
      await editor.findAll('button').find(button => button.text().includes('返回工厂排期'))!.trigger('click')
      await flushPromises()
      await wrapper.get('button[aria-label="柜货单"]').trigger('click')
      await flushPromises()
      expect(getDraft).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('Casdon')
      expect(wrapper.find('form[aria-label="W 柜出货表"]').exists()).toBe(false)
      expect(shippingMailApi.listW217Exports).not.toHaveBeenCalled()
      await wrapper.findAll('button').find(button => button.text() === '查看旧版柜单历史')!.trigger('click')
      await flushPromises()
      expect(shippingMailApi.listW217Exports).toHaveBeenCalledWith('huakang-a')
      const archive = wrapper.get('section[aria-label="已导出 W 柜出货单"]')
      expect(archive.text()).not.toContain('批量删除')
      expect(archive.text()).not.toContain('导入')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it.each(['只读导入表格', '自定义导入'])('华登从「%s」选文件后先预览，仅提交勾选的工作表及手选列', async entry => {
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const write = vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: '排期.xlsx', rows: 1, groups: 1, created: 1, updated: 0,
    })
    const { wrapper, preview } = await mountScheduleImporter('huadeng')
    try {
      const body = new DOMWrapper(document.body)
      const custom = entry === '自定义导入'
      await wrapper.findAll('button').find(b => b.text() === entry)!.trigger('click')
      await flushPromises()
      const input = custom ? body.get('[role="dialog"] input[type="file"]') : wrapper.get('input[type="file"]')
      const file = new File(['test'], '排期.xlsx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      await flushPromises()
      expect(preview).toHaveBeenCalledExactlyOnceWith('huadeng', file, '', '', 0, undefined)
      expect(body.get('[role="dialog"]').text()).toContain('选择工作表（可多选）')
      await scheduleAction('在排')
      await scheduleAction('接单表')
      await body.get('#map-code').setValue('3')
      expect(body.get('[role="dialog"]').text()).toContain('B-2')
      if (custom) expect(body.get('[role="dialog"]').text()).not.toContain('改用原模板')
      else {
        await scheduleAction('改用原模板')
        await scheduleAction('返回自定义')
      }
      expect(write).not.toHaveBeenCalled()
      await scheduleAction('确认导入')
      await flushPromises()
      expect(write).toHaveBeenCalledExactlyOnceWith('huadeng', file, '', {
        sheet: '在排', header_row: 2,
        columns: { contract: { index: 1, label: '合同号' }, code: { index: 3, label: '备用编号' } },
      })
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('预览失败不会自动导入，重读后切厂丢弃原文件，未授权的厂区不能导入', async () => {
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const write = vi.spyOn(shippingMailApi, 'importFactoryScheduleFile')
    const { wrapper, preview, store } = await mountScheduleImporter('huadeng')
    try {
      preview.mockRejectedValueOnce(new Error('无法读取预览'))
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['test'], '排期.xlsx')] })
      await input.trigger('change')
      await flushPromises()
      const body = new DOMWrapper(document.body)
      expect(body.get('[role="dialog"] [role="alert"]').text()).toContain('无法读取预览')
      expect(write).not.toHaveBeenCalled()
      await scheduleAction('重新读取')
      await flushPromises()
      expect(body.find('#map-contract').exists()).toBe(true)
      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(body.find('[role="dialog"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('当前账号没有华兴的船务权限')
      expect(wrapper.find('input[type="file"]').exists()).toBe(false)
      expect(write).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('shares Huaxing sizes between uploads, retaining edits, deletions and separate cartons', async () => {
    stubMappingStorage()
    const storageKey = 'shipping-code-mapping-imported:huaxing'
    const mapping = (id: string, cartons: string) => ({
      code: '00123', name: '样品', customer: '客户甲', cartons, sizeSpecId: id, source: '尺码表',
      cartonLength: '35', cartonWidth: '28', cartonHeight: '25', perCarton: '-', gross: '5.4', net: '4.1',
    } as shippingMailApi.CodeMappingImportRow)
    const sizes = [mapping('existing', '6'), mapping('removed', '8'), mapping('new', '12'), mapping('repeat', '16')]
    localStorage.setItem(storageKey, JSON.stringify([{ ...sizes[0], name: '已编辑' }]))
    localStorage.setItem('shipping-code-mapping-deleted', JSON.stringify(['size-spec:removed']))
    const file = new File([], '2027-客户甲排期.xlsx')
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: file.name, rows: 0, groups: 0, created: 0, updated: 0, size_mappings: sizes,
    })
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockImplementation(async (_, year) =>
      year === '2025' ? [{ ...mapping('previous', '16'), note: '历年登记备注' }] : [])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'importCodeMappingFile').mockResolvedValue({ filename: file.name, rows: sizes, count: sizes.length })
    const { wrapper } = await mountScheduleImporter()
    async function upload(confirmTemplate = false) {
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      if (confirmTemplate) {
        await flushPromises()
        expect(new DOMWrapper(document.body).get('[role="dialog"]').text()).toContain('如需同时收录「尺码」页')
        await confirmOriginalTemplate()
      }
      await flushPromises()
    }
    try {
      await flushPromises()
      list.mockClear()
      await upload(true)
      expect(wrapper.text()).toContain('货号映射新增 1 条')
      expect(wrapper.text()).toContain('工厂排期单未更新')
      expect(list).not.toHaveBeenCalled()
      await openMenu(wrapper, '货号映射')
      await flushPromises()
      await upload()
      expect(rows(wrapper)).toHaveLength(2)
      expect(wrapper.text()).toContain('已编辑')
      expect(wrapper.text()).toContain('没有新增记录。识别到的 4 条映射已存在或此前已删除')
      expect(JSON.parse(localStorage.getItem(storageKey)!)).toMatchObject([
        { sizeSpecId: 'new', cartons: '12' }, { sizeSpecId: 'existing', cartons: '6', name: '已编辑' },
      ])
      expect(localStorage.getItem('shipping-code-mapping-imported:huakang-a')).toBeNull()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('reports storage failure independently from order success and allows retry', async () => {
    stubMappingStorage()
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: '样本.xlsx', rows: 1, groups: 1, created: 1, updated: 0, task_ids: ['one'],
      size_mappings: [{ sizeSpecId: 'one', code: '00123' } as shippingMailApi.CodeMappingImportRow],
    })
    const { wrapper } = await mountScheduleImporter()
    try {
      await flushPromises()
      list.mockClear()
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '样本.xlsx')] })
      vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => { throw new Error('quota') })
      await input.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(wrapper.text()).toContain('尺码未保存')
      expect(wrapper.text()).toContain('1 组 / 1 行')
      expect(wrapper.text()).not.toContain('排期表导入失败')
      expect(list).toHaveBeenCalledOnce()
      await input.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(wrapper.text()).toContain('货号映射新增 1 条')
      expect(wrapper.text()).not.toContain('尺码未保存')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('saves a pending schedule upload only to the original factory when switching away', async () => {
    stubMappingStorage()
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    const response = deferred<shippingMailApi.ScheduleFileImportResult>()
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockReturnValue(response.promise)
    const { wrapper, store } = await mountScheduleImporter()
    try {
      useAuthStore().$patch({ factoryScopes: ['huaxing', 'huadeng'] })
      await flushPromises()
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '华兴排期.xlsx')] })
      await input.trigger('change')
      await confirmOriginalTemplate()
      await wrapper.get('select[aria-label="切换厂区"]').setValue('huadeng')
      await flushPromises()
      expect(store.activeFactory.id).toBe('huadeng')
      response.resolve({
        filename: '华兴排期.xlsx', rows: 0, groups: 0, created: 0, updated: 0,
        size_mappings: [{ sizeSpecId: 'huaxing-size', code: '00123' } as shippingMailApi.CodeMappingImportRow],
      })
      await flushPromises()
      expect(JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)).toEqual([
        { sourceFactoryId: 'huaxing', sizeSpecId: 'huaxing-size', code: '00123' },
      ])
      expect(localStorage.getItem('shipping-code-mapping-imported:huadeng')).toBeNull()
      expect(wrapper.text()).not.toContain('货号映射新增')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it.each(['account change', 'write permission revocation'])('ignores a late size response after %s', async change => {
    stubMappingStorage()
    const { advanceAuthenticationGeneration } = await import('@/lib/authenticationGeneration')
    const response = deferred<shippingMailApi.ScheduleFileImportResult>()
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockReturnValue(response.promise)
    const { wrapper } = await mountScheduleImporter()
    try {
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '旧账号.xlsx')] })
      await input.trigger('change')
      await confirmOriginalTemplate()
      if (change === 'account change') advanceAuthenticationGeneration()
      else useAuthStore().$patch({ permissions: ['shipping:read'] })
      response.resolve({
        filename: '旧账号.xlsx', rows: 0, groups: 0, created: 0, updated: 0,
        size_mappings: [{ sizeSpecId: 'early', code: 'AAAA' } as shippingMailApi.CodeMappingImportRow],
      })
      await flushPromises()
      expect(localStorage.getItem('shipping-code-mapping-imported:huaxing')).toBeNull()
      expect(wrapper.text()).not.toContain('货号映射新增')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('shows a persistent import error, then reveals undated rows and counts after a successful retry', async () => {
    const source: shippingMailApi.ShippingScheduleRow = {
      task_id: 'schedule-1', so_number: 'SO-101', customer: '测试客户', port: '', container_type: '',
      destination_country: '', planned_ship_date: '', si_deadline: '', cutoff_date: '', status: 'review',
      contract_no: 'CT-101', product_code: '00012', product_name: '测试货品', customer_po: '00047',
      quantity: 6, cartons: null, cbm: null, order_date: '', inspection_date: '2026-12-10', requested_ship_date: '',
      sales_order_no: 'SO-101', packing: null, standard: '', remark: '',
    }
    const otherRows = Array.from({ length: 100 }, (_, index) => ({
      ...source,
      task_id: `existing-${index}`,
      contract_no: `既有合同-${index}`,
      customer_po: `PO-既有-${index}/10`,
      requested_ship_date: '2026-12-08',
    }))
    vi.spyOn(shippingMailApi, 'listScheduleRows')
      .mockResolvedValueOnce({ rows: otherRows, tasks: 100 })
      .mockResolvedValue({ rows: [...otherRows, source], tasks: 101 })
    const importer = vi.spyOn(shippingMailApi, 'importFactoryScheduleFile')
      .mockRejectedValueOnce(new Error('Excel 读取失败'))
      .mockResolvedValueOnce({
        filename: '未定排期.xlsx', groups: 1, rows: 1, created: 1, updated: 0, undated_rows: 1, task_ids: [source.task_id],
        skipped_rows: 1, skipped_locations: [{ sheet: '接单表', row: 17 }],
      })
    const { wrapper } = await mountScheduleImporter()
    try {
      await flushPromises()
      const input = wrapper.get('input[type="file"]')
      const file = new File(['schedule'], '未定排期.xlsx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await wrapper.get('input[placeholder="搜索合同号 / 备案货号"]').setValue('不可见的货号')
      await input.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('Excel 读取失败')
      await input.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(importer).toHaveBeenLastCalledWith('huaxing', file)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('1 行走货期待定')
      expect(wrapper.text()).toContain('1 行未导入')
      expect(wrapper.text()).toContain('接单表第 17 行')
      expect(rows(wrapper)).toHaveLength(1)
      const row = rows(wrapper)[0]!
      expect(row.text()).toContain('CT-101')
      expect(row.text()).toContain('待定')
      expect(row.text()).toContain('00012')
      const search = wrapper.get<HTMLInputElement>('input[type="search"]')
      await search.setValue('PO-既有-99/10')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('既有合同-99')
      expect(wrapper.text()).toContain('正在搜索当前厂区的全部排期')
      await search.setValue('')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('CT-101')
      await search.setValue('既有合同-99')
      await wrapper.findAll('button').find(button => button.text() === '查看全部排期')!.trigger('click')
      expect(search.element.value).toBe('既有合同-99')
      expect(rows(wrapper)).toHaveLength(1)
      await search.setValue('')
      expect(rows(wrapper)).toHaveLength(50)
      expect(wrapper.text()).toContain('共 101 条')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('retries an encrypted schedule with the selected file and a fresh password', async () => {
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const encrypted = (code: string, message: string) => ({
      isAxiosError: true, response: { status: 422, data: { detail: { code, message } } },
    })
    const importer = vi.spyOn(shippingMailApi, 'importFactoryScheduleFile')
      .mockRejectedValueOnce(encrypted('PASSWORD_REQUIRED', '排期表已加密'))
      .mockRejectedValueOnce(encrypted('INVALID_PASSWORD', '打开密码不正确'))
      .mockResolvedValueOnce({ filename: '排期.xlsx', groups: 1, rows: 1, created: 1, updated: 0 })
    const { wrapper } = await mountScheduleImporter()
    try {
      const input = wrapper.get('input[type="file"]')
      const file = new File(['fixture'], '排期.xlsx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(importer).toHaveBeenLastCalledWith('huaxing', file)
      const password = wrapper.get<HTMLInputElement>('input[type="password"]')
      await password.setValue('incorrect-fixture')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('打开密码不正确')
      expect(password.element.value).toBe('')
      await password.setValue('correct-fixture')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(importer).toHaveBeenLastCalledWith('huaxing', file, 'correct-fixture')
      expect(wrapper.find('input[type="password"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('排期.xlsx 已导入')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it.each(['orders', 'email'])('shows schedule actions on entry from %s and reselect, without jumping during filter or refresh', async tab => {
    routeState.query = { tab }
    vi.spyOn(shippingMailApi, 'listShippingMailBatches').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ tasks: 0, rows: [] })
    vi.stubGlobal('scrollY', 780)
    const scroll = vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
    const { wrapper } = mountView('huaxing')
    try {
      if (tab === 'email') {
        expect(scroll).not.toHaveBeenCalled()
        await openMenu(wrapper, '工厂排期单')
      }
      await nextTick()
      expect(scroll).toHaveBeenCalledExactlyOnceWith({ top: 0, left: 0, behavior: 'instant' })
      expect(wrapper.get('[aria-label="船务作业"]').findAll('button').map(b => b.attributes('aria-label')))
        .toEqual(['柜货单', '车单/散货单', '补料'])
      await flushPromises()
      const list = wrapper.get('[aria-label="工厂货期排单"]')
      const search = list.get<HTMLInputElement>('input[type="search"]')
      await search.setValue('HX123')
      await list.findAll('button').find(b => b.text() === '刷新')!.trigger('click')
      await flushPromises()
      expect(scroll).toHaveBeenCalledTimes(1)
      await openMenu(wrapper, '工厂排期单')
      expect(scroll).toHaveBeenCalledTimes(2)
      expect(search.element.value).toBe('HX123')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('navigates from the sidebar to orders, master data and previews', async () => {
    const schedules = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ tasks: 0, rows: [] })
    onTestFinished(() => { schedules.mockRestore() })
    const { wrapper } = mountView('huaxing')

    await openMenu(wrapper, '工厂排期单')
    await flushPromises()
    expect(wrapper.text()).toContain('工厂货期排单')
    expect(wrapper.text()).toContain('华兴 暂无排单')
    expect(rows(wrapper)).toHaveLength(0)

    await openMenu(wrapper, '货号映射')
    expect(wrapper.text()).toContain('华兴 · 货号映射管理')

    const factoryList = vi.spyOn(shippingMailApi, 'listShippingFactories').mockResolvedValue([{
      ...shippingFactoryProfiles.huaxing.factoryMappings[0]!, aliases: [], titles: [], customers: [], carriers: [],
      active: true, used: false, id: 'huaxing:d0', version: 0,
    }])
    useAuthStore().$patch({ permissions: ['shipping:read'], factoryScopes: ['huaxing'] })
    await openMenu(wrapper, '工厂映射')
    await flushPromises()
    expect(wrapper.text()).toContain('工厂映射管理')
    const factoryTable = wrapper.get('section[aria-label="工厂映射管理"] table')
    expect(factoryTable.findAll('thead th').map(header => header.text())).toEqual(['中文简称', '英文名称 / 贸易抬头', '运输公司', '关联客户', '操作'])
    expect(factoryTable.text()).toContain(shippingFactoryProfiles.huaxing.factoryMappings[0]!.english)
    expect(factoryTable.findAll('button').map(b => b.text())).toEqual(['修改记录'])
    factoryList.mockRestore()
    useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:import', 'shipping:confirm', 'shipping:write'] })

    await openMenu(wrapper, '邮件导入')
    expect(wrapper.find('[aria-label="选择、粘贴或拖入邮件、文档和图片"]').exists()).toBe(true)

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
    for (const column of ['每箱毛重（kg）', '每箱净重（kg）', '玩具类别', '来源', '客户']) {
      expect(wrapper.text()).toContain(column)
    }

    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('10201')
    await wrapper.findAll('button').find((button) => button.text().trim() === '搜索')!.trigger('click')
    expect(rows(wrapper)).toHaveLength(1)
    expect(rows(wrapper)[0]!.text()).toContain('10201')

    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('')
    await wrapper.findAll('button').find((button) => button.text().trim() === '搜索')!.trigger('click')
    expect(rows(wrapper)).toHaveLength(3)

    expect(wrapper.get('[role="combobox"][aria-label="客户筛选"]').text()).toContain('全部')
    wrapper.getComponent(Select).vm.$emit('update:modelValue', 'ZURU')
    await nextTick()
    expect(rows(wrapper)).toHaveLength(2)

    await wrapper.findAll('button').find((button) => button.text().trim() === '编辑')!.trigger('click')
    expect(wrapper.get('[role="dialog"][aria-label="编辑货号映射"]')).toBeTruthy()
    await wrapper.get('[role="dialog"] button').trigger('click')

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
      await flushPromises()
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

  it('lists the active factory schedule with dated orders before undated orders', async () => {
    const { wrapper } = await mountHuaxingOrders()

    expect(wrapper.text()).toContain('船务管理')
    expect(wrapper.text()).toContain('工厂货期排单')
    expect(wrapper.text()).toContain('共 2 条')
    expect(rows(wrapper)).toHaveLength(2)
    expect(rows(wrapper)[0]!.text()).not.toContain('1001')
    expect(rows(wrapper)[0]!.get('td').text()).toBe('HX-01')
    expect(wrapper.find('[aria-label="船务指标"]').exists()).toBe(false)

    const cards = wrapper.findAll('[aria-label="船务作业"] button')
    expect(cards).toHaveLength(3)
    expect(cards[0]!.text()).toContain('柜货单')
    expect(cards[0]!.text()).toContain('按 SO 汇总出货明细')
    expect(cards[1]!.text()).toContain('车单/散货单')
    expect(cards[1]!.text()).toContain('按车汇总交仓出货明细')
    expect(cards[2]!.text()).toContain('补料')
    expect(cards[2]!.text()).toContain('SI 截止前补料与配补料提醒')

    wrapper.unmount()
  })

  it('clears Huaxing rows and detail when Huadeng has no schedule and reloads on return', async () => {
    const { store, wrapper } = await mountHuaxingOrders()
    await wrapper.get('button[aria-label="查看 SO HX-SO"]').trigger('click')
    expect(document.body.querySelector('[role="dialog"]')?.textContent).toContain('HX-SO')

    store.setActiveFactory('huadeng')
    await flushPromises()

    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    expect(wrapper.text()).toContain('华登 暂无排单')
    expect(rows(wrapper)).toHaveLength(0)
    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('HX-01')
    expect(rows(wrapper)).toHaveLength(0)
    expect((wrapper.get('select[aria-label="切换厂区"]').element as HTMLSelectElement).value).toBe('huadeng')
    store.setActiveFactory('huaxing')
    await flushPromises()
    expect(rows(wrapper)).toHaveLength(2)
    expect(wrapper.text()).toContain('HX-01')

    wrapper.unmount()
  })

  it('discards a selected workbook and a late product history response on a site switch', async () => {
    routeState.query = { tab: 'daily' }
    const pending = deferred<shippingMailApi.ProductHistoryRecord[]>()
    const history = vi.spyOn(shippingMailApi, 'listProductHistory').mockReturnValueOnce(pending.promise).mockResolvedValue([])
    const { wrapper } = mountView('huaxing')
    try {
      const picker = wrapper.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { value: [new File(['test'], 'HX.xlsx')] })
      await picker.trigger('change')
      expect(wrapper.text()).toContain('导入 (1 个文件)')
      await wrapper.get('select[aria-label="切换厂区"]').setValue('huadeng')
      pending.resolve([{ id: 'hx1', product_code: 'HX-001' } as shippingMailApi.ProductHistoryRecord])
      await flushPromises()
      expect(history).toHaveBeenLastCalledWith('huadeng', 'ZURU')
      expect(wrapper.text()).not.toContain('HX-001')
      expect(wrapper.text()).toContain('导入 (0 个文件)')
    } finally {
      wrapper.unmount()
      history.mockRestore()
    }
  })

  it('filters orders live by keyword without a separate customer filter', async () => {
    const { wrapper } = await mountHuaxingOrders()
    const input = wrapper.get('input[aria-label="搜索合同号或备案货号"]')

    expect(input.attributes('placeholder')).toBe('搜索合同号 / 备案货号')
    expect(wrapper.text()).toContain('共 2 条')
    expect(wrapper.findAll('button').some((button) => button.text().trim() === '搜索')).toBe(false)

    await input.setValue('15754')
    expect(wrapper.text()).toContain('共 1 条')
    expect(rows(wrapper)).toHaveLength(1)

    await input.setValue('链条枪')
    expect(rows(wrapper)).toHaveLength(1)

    await input.setValue('ZZZ999')
    expect(rows(wrapper)).toHaveLength(0)
    expect(wrapper.text()).toContain('没有匹配的出货单')
    await wrapper.findAll('button').find((button) => button.text().includes('清空筛选'))!.trigger('click')
    expect(wrapper.text()).toContain('共 2 条')

    expect(wrapper.text()).not.toContain('客户筛选')
    expect(rows(wrapper)).toHaveLength(2)

    wrapper.unmount()
  })

  it('shows the full order list page without row selection', async () => {
    const { wrapper } = await mountHuaxingOrders()

    expect(wrapper.text()).toContain('共 2 条')
    expect(rows(wrapper)).toHaveLength(2)
    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(wrapper.get('button[aria-label="下一页"]').attributes('disabled')).toBeDefined()

    wrapper.unmount()
  })

  it('opens the order detail from the SO link and closes with Escape', async () => {
    const { wrapper } = await mountHuaxingOrders()

    await wrapper.get('button[aria-label="查看 SO HX-SO"]').trigger('click')
    await nextTick()

    const dialog = document.body.querySelector('[role="dialog"]')
    expect(dialog).toBeTruthy()
    expect(dialog!.textContent).toContain('Shipment Order')
    expect(dialog!.textContent).toContain('HX-SO')
    expect(dialog!.textContent).toContain('盐田 · 美国')

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await nextTick()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()

    wrapper.unmount()
  })

  it('keeps a cleared Huakang A schedule empty until real rows are available again', async () => {
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows')
      .mockResolvedValueOnce({ tasks: 0, rows: [] })
      .mockResolvedValueOnce({ tasks: 1, rows: [
        { task_id: 'new', so_number: 'SO-A', contract_no: 'CT-NEW', product_code: '92120', status: 'review' } as shippingMailApi.ShippingScheduleRow,
      ] })
      .mockResolvedValueOnce({ tasks: 0, rows: [] })
    const { wrapper } = await mountOrders('huakang-a')
    const refresh = async () => {
      await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
      await flushPromises()
    }
    try {
      await flushPromises()
      expect(rows(wrapper)).toHaveLength(0)
      expect(wrapper.text()).toContain('共 0 条')
      expect(wrapper.text()).toContain('华康 A 暂无排单')
      expect(wrapper.text()).not.toContain('清空筛选')
      await refresh()
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('CT-NEW')
      expect(wrapper.text()).not.toContain('华康 A 暂无排单')
      await refresh()
      expect(rows(wrapper)).toHaveLength(0)
      expect(wrapper.text()).toContain('已刷新 · 共 0 条')
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('filters all Huakang A pages by customer together with search, and clears obsolete selections', async () => {
    const makeRow = (customer: string, contract: string, code = 'ITEM-A') => ({
      task_id: contract, so_number: contract, customer, contract_no: contract, product_code: code, status: 'review',
    } as shippingMailApi.ShippingScheduleRow)
    const source = [
      ...Array.from({ length: 51 }, (_, i) => makeRow('HeadStart', 'HS-' + i)),
      makeRow('ZURU', 'CT-1'), makeRow(' ZURU ', 'CT-2', 'ITEM-B'), makeRow('迪奇', 'CT-3'),
      makeRow(' ', 'CT-4'), makeRow('无效行', '/'),
    ]
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ tasks: source.length, rows: source })
    const { wrapper, store } = await mountOrders('huakang-a')
    const selector = 'select[aria-label="客户筛选"]'
    try {
      await flushPromises()
      const customer = wrapper.get<HTMLSelectElement>(selector)
      const search = wrapper.get('input[type="search"]')
      const options = () => customer.findAll('option').map(option => option.text())
      expect(customer.element.value).toBe('')
      expect(options()[0]).toBe('全部客户')
      expect(options().slice(1).sort()).toEqual(['HeadStart', 'ZURU', '迪奇'])
      await wrapper.get('button[aria-label="下一页"]').trigger('click')
      await customer.setValue('ZURU')
      expect(wrapper.text()).toContain('1 / 1 页')
      expect(wrapper.text()).toContain('共 2 条')
      expect(rows(wrapper)).toHaveLength(2)
      await search.setValue('ITEM-A')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('CT-1')
      await search.setValue('CT-3')
      expect(rows(wrapper)).toHaveLength(0)
      await customer.setValue('迪奇')
      expect(rows(wrapper)[0]!.text()).toContain('CT-3')
      await customer.setValue('')
      expect(rows(wrapper)).toHaveLength(1)
      await search.setValue('')
      expect(wrapper.text()).toContain('共 55 条')
      expect(list).toHaveBeenCalledTimes(1)
      await customer.setValue('ZURU')
      list.mockResolvedValue({ tasks: 1, rows: [makeRow('新客户', 'CT-5')] })
      await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
      await flushPromises()
      expect(customer.element.value).toBe('')
      expect(options()).toEqual(['全部客户', '新客户'])
      expect(rows(wrapper)[0]!.text()).toContain('CT-5')
      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(wrapper.find(selector).exists()).toBe(false)
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('restores the imported Huakang A group when its customer and keyword filters are both cleared', async () => {
    const row = {
      task_id: 'existing', contract_no: 'CT-OLD', product_code: 'ITEM', customer: 'ZURU', status: 'review',
    } as shippingMailApi.ShippingScheduleRow
    const imported = { ...row, task_id: 'new', contract_no: 'CT-NEW', customer: 'HeadStart' }
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows')
      .mockResolvedValueOnce({ tasks: 1, rows: [row] })
      .mockResolvedValue({ tasks: 2, rows: [row, imported] })
    const upload = vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: '排期.xlsx', groups: 1, rows: 1, created: 1, updated: 0, task_ids: ['new'],
    })
    const { wrapper } = await mountScheduleImporter('huakang-a')
    try {
      await flushPromises()
      const customer = wrapper.get<HTMLSelectElement>('select[aria-label="客户筛选"]')
      await customer.setValue('ZURU')
      const file = wrapper.get('input[type="file"]')
      Object.defineProperty(file.element, 'files', { value: [new File(['test'], '排期.xlsx')] })
      await file.trigger('change')
      await confirmOriginalTemplate()
      await flushPromises()
      expect(customer.element.value).toBe('')
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('CT-NEW')
      await customer.setValue('ZURU')
      expect(wrapper.text()).toContain('正在搜索当前厂区的全部排期')
      expect(rows(wrapper)[0]!.text()).toContain('CT-OLD')
      const search = wrapper.get('input[type="search"]')
      await search.setValue('CT-OLD')
      await customer.setValue('')
      expect(rows(wrapper)[0]!.text()).toContain('CT-OLD')
      await search.setValue('')
      expect(wrapper.text()).toContain('正在查看本次导入涉及的排期组')
      expect(rows(wrapper)[0]!.text()).toContain('CT-NEW')
    } finally {
      wrapper.unmount()
      list.mockRestore()
      upload.mockRestore()
    }
  })

  it('switches Huakang A product names without changing rows, search, pages or other factories', async () => {
    const bilingual = {
      task_id: 'task-file-hs', so_number: 'SO-HS', customer: 'HeadStart', status: 'review',
      contract_no: '9000001AB', product_code: '99001-0036', customer_po: '0007/10',
      product_name: 'BFF狗仔(36个装)新包装', product_name_en: 'BFF Single Pack CDU Wave 3',
      quantity: 36036, cartons: 1001, packing: 36,
    } as shippingMailApi.ShippingScheduleRow
    const source = [
      bilingual,
      { ...bilingual, task_id: 'zh', product_name: '中文单名', product_name_en: undefined },
      { ...bilingual, task_id: 'en', product_name: 'English Only', product_name_en: 'English Only' },
      ...Array.from({ length: 48 }, (_, i) => ({ ...bilingual, task_id: 'more-' + i, contract_no: 'PO-' + i })),
    ]
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ tasks: source.length, rows: source })
    const { wrapper, store } = await mountOrders('huakang-a')
    const language = 'select[aria-label="产品名称语言"]'
    const product = (index: number) => rows(wrapper)[index]!.findAll('td')[4]!.text()
    try {
      await flushPromises()
      expect(product(0)).toBe(bilingual.product_name)
      expect(wrapper.get(language).findAll('option').map(item => item.text())).toEqual(['产品中文名称', '产品英文名称'])
      await wrapper.get(language).setValue('en')
      expect(rows(wrapper)[0]!.findAll('td').map(td => td.text()).slice(0, 7)).toEqual([
        '9000001AB', '99001-0036', 'HeadStart', '0007/10', 'BFF Single Pack CDU Wave 3', '36036', '1001',
      ])
      expect([product(1), product(2)]).toEqual(['中文单名', 'English Only'])
      await wrapper.get('button[aria-label="下一页"]').trigger('click')
      expect(rows(wrapper)).toHaveLength(1)
      expect(product(0)).toBe(bilingual.product_name_en)
      await wrapper.get(language).setValue('zh')
      expect(rows(wrapper)).toHaveLength(1)
      expect(product(0)).toBe(bilingual.product_name)
      const search = wrapper.get('input[type="search"]')
      await search.setValue('single pack')
      expect(rows(wrapper)).toHaveLength(49)
      await wrapper.get(language).setValue('en')
      await search.setValue('狗仔')
      expect(rows(wrapper)).toHaveLength(49)
      expect(product(0)).toBe(bilingual.product_name_en)
      expect(list).toHaveBeenCalledTimes(1)
      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(wrapper.find(language).exists()).toBe(false)
      expect(product(0)).toBe(bilingual.product_name)
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('keeps separate schedule columns and carton semantics for Huakang A, Huaxing and Huadeng', async () => {
    const source: shippingMailApi.ShippingScheduleRow = {
      task_id: 'task-file-a', so_number: 'SO-A', customer: '测试客户', port: '', container_type: '',
      destination_country: '', planned_ship_date: '', si_deadline: '', cutoff_date: '', status: 'review',
      contract_no: '00042/10', product_code: '92120A-S001', product_name: '玩具', customer_po: '0007AX/10',
      quantity: 3000, cartons: 500, packing: 6, cbm: 1.5, order_date: '2026-11-01',
      requested_ship_date: '2026-12-09', inspection_date: '2026-12-07', sales_order_no: 'SALES-A',
      standard: '', remark: '分批',
    }
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockImplementation(async factory => (
      factory === 'huakang-a'
        ? { tasks: 5, rows: [
            source,
            { ...source, task_id: 'empty', contract_no: '', customer_po: '', cartons: null },
            { ...source, task_id: 'blank', contract_no: '   ' },
            { ...source, task_id: 'slash', contract_no: ' / ' },
            { ...source, task_id: 'zero', contract_no: 'CT-0', quantity: 0, cartons: 0 },
          ] }
        : { tasks: 1, rows: [{ ...source, task_id: 'task-file-x', so_number: 'SO-X' }] }
    ))
    const { wrapper, store } = await mountOrders('huakang-a')
    const headers = () => wrapper.findAll('thead th').map(th => th.text())
    const cells = () => rows(wrapper).map(row => row.findAll('td').map(td => td.text()))
    try {
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith('huakang-a')
      expect(headers()).toEqual(['合同号', '备案号', '客户', '箱唛数', '产品中文名称', '数量', '装箱', 'CBM', '备注'])
      expect(cells()).toEqual([
        ['00042/10', '92120A-S001', '测试客户', '0007AX/10', '玩具', '3000', '500', '1.50', '分批'],
        ['CT-0', '92120A-S001', '测试客户', '0007AX/10', '玩具', '0', '0', '1.50', '分批'],
      ])
      await wrapper.get('input[type="search"]').setValue('00042/10')
      expect(rows(wrapper)).toHaveLength(1)
      await rows(wrapper)[0]!.get('button').trigger('click')
      expect(document.body.querySelector('[role="dialog"]')?.textContent).toContain('SO-A')
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))

      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith('huaxing')
      expect(headers()).toEqual(['合同号', '备案号', '客户', '箱唛 / PO', '产品中文名称', '数量', '装箱', '客要求走货期', 'CBM', '备注'])
      expect(cells()).toEqual([['00042', '92120A-S001', '测试客户', '0007AX', '玩具', '3000', '6', '2026/12/09', '1.50', '分批']])
      await wrapper.get('input[type="search"]').setValue('SALES-A')
      expect(rows(wrapper)).toHaveLength(1)
      await rows(wrapper)[0]!.get('button').trigger('click')
      expect(document.body.querySelector('[role="dialog"]')?.textContent).toContain('SO-X')
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))

      store.setActiveFactory('huadeng')
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith('huadeng')
      expect(headers()).toEqual(['客出单日期', 'ID', '合同号', '备案号', '销售订单号', '客户', '箱唛 / PO',
        '产品中文名称', '数量', '装箱', '客要求走货期', '验货日期', 'CBM', '备注'])
      expect(cells()).toEqual([['2026/11/01', 'SO-X', '00042', '92120A-S001', 'SALES-A', '测试客户',
        '0007AX', '玩具', '3000', '6', '2026/12/09', '2026/12/07', '1.50', '分批']])
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('filters imported schedule rows by contract even when the SO repeats', async () => {
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({
      tasks: 2,
      rows: [
        { task_id: 't1', so_number: 'S-1', contract_no: '53600', product_code: '11009', product_name: '独角兽水枪', customer: 'A', quantity: 1, cartons: 1 } as shippingMailApi.ShippingScheduleRow,
        { task_id: 't2', so_number: 'S-1', contract_no: '52024', product_code: '11009', product_name: '独角兽水枪', customer: 'B', quantity: 2, cartons: 1 } as shippingMailApi.ShippingScheduleRow,
      ],
    })
    const { wrapper } = await mountOrders('huaxing')
    try {
      await flushPromises()
      await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('52024')
      await nextTick()
      expect(rows(wrapper)).toHaveLength(1)
      expect(rows(wrapper)[0]!.text()).toContain('52024')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps entry cards, refresh and contract details without order status or actions columns', async () => {
    const { wrapper } = await mountHuaxingOrders()

    await wrapper.findAll('button').find((button) => button.text().includes('刷新'))!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('已刷新 · 共 2 条')

    const headers = wrapper.findAll('thead th').map(header => header.text())
    expect(headers).not.toContain('状态')
    expect(headers).not.toContain('操作')
    expect(headers.at(-1)).toBe('备注')
    const firstRow = rows(wrapper)[0]!
    expect(firstRow.findAll('button').some(button => button.text() === '查看')).toBe(false)
    await firstRow.get('button[aria-label^="查看 SO "]').trigger('click')
    const detailActions = [...document.body.querySelectorAll<HTMLButtonElement>('[role="dialog"] footer button')]
    expect(detailActions.map(button => button.textContent?.trim())).toEqual(['查看关联', '关闭'])
    detailActions[1]!.click()
    await nextTick()

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === '柜货单')!.trigger('click')
    expect(wrapper.find('section[aria-label="柜货单"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('柜货单模块 · 使用 DK 盐田 W11 柜模板')
    await openMenu(wrapper, '工厂排期单')
    expect(wrapper.text()).toContain('工厂货期排单')

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === '车单/散货单')!.trigger('click')
    expect(wrapper.text()).toContain('车的出货单')
    expect(wrapper.find('article[aria-label="Goliath 成品出货单"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Goliath D180 版式')
    expect(wrapper.text()).not.toContain('盐田散货（W 柜）')

    wrapper.unmount()
  })

  it('shows only authorized factories, reacts to revocation and reports actual shipping actions', async () => {
    const { wrapper, store } = mountView('huaxing', ['huadeng'], ['shipping:read'])
    const auth = useAuthStore()
    const options = () => wrapper.findAll('select[aria-label="切换厂区"] option:not([disabled])').map(node => node.attributes('value'))
    expect(wrapper.text()).toContain('当前账号没有华兴的船务权限')
    expect(wrapper.findComponent(ShippingEmailImportPanel).exists()).toBe(false)
    expect(options()).toEqual(['huadeng'])
    await wrapper.get('select[aria-label="切换厂区"]').setValue('huadeng')
    expect(wrapper.text()).toContain('船务权限 · 查看')
    expect(wrapper.find('[aria-label="上传邮件"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="从邮箱直接导入"]').exists()).toBe(false)
    expect(wrapper.get('[aria-label="解析记录"]').text()).not.toContain('删除')
    expect(wrapper.find('[aria-label="出货单草稿"]').exists()).toBe(false)
    expect(wrapper.getComponent(ShippingEmailImportPanel).props('authorizedFactories')).toEqual(['huadeng'])
    auth.$patch({ permissions: ['shipping:read', 'shipping:import', 'shipping:confirm', 'shipping:write'] })
    await nextTick()
    expect(wrapper.text()).toContain('船务权限 · 全部操作')
    expect(wrapper.find('[aria-label="上传邮件"]').exists()).toBe(true)
    wrapper.getComponent(ShippingEmailImportPanel).vm.$emit('select-factory', 'huaxing')
    expect(store.activeFactory.id).toBe('huadeng')
    auth.$patch({ permissions: [] })
    await nextTick()
    expect(wrapper.findComponent(ShippingEmailImportPanel).exists()).toBe(false)
    expect(wrapper.text()).toContain('请联系管理员核对船务职位及授权厂区')
    wrapper.unmount()
  })

  it('keeps unsupported factories out of the shipping workspace', () => {
    const { wrapper } = mountView('huakang-c')

    expect(wrapper.text()).toContain('暂未开通船务管理')
    expect(wrapper.find('aside[aria-label="船务系统菜单"]').exists()).toBe(false)

    wrapper.unmount()
  })

  it('preserves the schedule and mapping tables when a reader cannot maintain them', async () => {
    const { wrapper } = mountView('huaxing', ['huaxing'], ['shipping:read'])
    try {
      await openMenu(wrapper, '工厂排期单')
      expect(wrapper.text()).toContain('工厂货期排单')
      expect(wrapper.text()).not.toMatch(/从厂区总排期导入|只读导入表格|拾取旧单/)
      await openMenu(wrapper, '货号映射')
      const mapping = wrapper.get('section[aria-label="货号映射管理"]')
      expect(mapping.text()).toContain('仅查看')
      expect(mapping.text()).toContain('搜索')
      expect(mapping.text()).not.toMatch(/新增|编辑|删除|导入文件|导出文档/)
    } finally {
      wrapper.unmount()
    }
  })

  it('switches the workspace factory from the header selector', async () => {
    const { wrapper } = await mountHuaxingOrders()

    await wrapper.get('select[aria-label="切换厂区"]').setValue('huakang-d')
    await flushPromises()

    expect(wrapper.text()).toContain('华康 D 暂无排单')
    expect(rows(wrapper)).toHaveLength(0)

    wrapper.unmount()
  })
})
