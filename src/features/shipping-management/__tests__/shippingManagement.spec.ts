import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { shippingTestAuth } from './shippingTestAuth'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as shippingMailApi from '@/api/shippingMail'
import { Select } from '@/components/ui/select'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import ShippingEmailImportPanel from '../ShippingEmailImportPanel.vue'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import { SHIPPING_FACTORY_IDS, shippingFactoryProfiles } from '../contracts'
import { clearPackingLines, queuePackingLines } from '../packingImportQueue'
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

function deferred<T>() {
  let resolve!: (data: T) => void
  const promise = new Promise<T>(finish => { resolve = finish })
  return { promise, resolve }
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

describe('shipping order management workspace', () => {
  beforeEach(() => {
    shippingTestAuth()
    clearPackingLines()
    routeState.query = {}
    replaceMock.mockReset()
  })

  it('downloads the guide for readers and opens an edit copy for local writers', async () => {
    const { wrapper } = mountView('huaxing', ['huaxing'], ['shipping:read'])
    expect(wrapper.get('a[title="下载最新版船务指南"]').attributes('href')).toContain('/shipping/guide?factory_id=huaxing')
    expect(wrapper.find('button[aria-label="船务指南文件操作"]').exists()).toBe(false)
    useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing'] })
    await nextTick()
    const result = deferred<{ filename: string; edit_path: string }>()
    const open = vi.spyOn(shippingMailApi, 'openShippingGuide').mockReturnValueOnce(result.promise)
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
    for (const item of ['邮件导入', '工厂排期单', '货号映射', '工厂映射', '卡板统计', '找提单/核对']) {
      expect(wrapper.text()).toContain(item)
    }

    expect(wrapper.text()).not.toContain('SHZ8265013 出货通知')
    await wrapper.findAll('button').find((button) => button.text().includes('解析记录（0）'))!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('当前厂区暂无解析记录')
    expect(wrapper.text()).not.toContain('SHZ8265013 出货通知')
    history.mockRestore()

    expect(wrapper.text()).toContain('立即同步')
    expect(wrapper.text()).not.toContain('每天 08:00–23:00 每小时自动收件')

    for (const label of ['码头', '国家', '航次', '订仓号', '柜S/O', '船名', '发货商', '合同号', '截止日期']) {
      expect(wrapper.text()).toContain(label)
    }
    expect(wrapper.find('input[aria-label="FROM / 起运港"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="TO / 目的港"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Packing List 明细')
    expect(wrapper.text()).toContain('导入工厂排期')
    expect(wrapper.findAll('button').some(button => button.text() === '创建W柜')).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text() === '创建W柜单')).toBe(false)
    await wrapper.findAll('button').find((button) => button.text() === '导入工厂排期')!.trigger('click')
    expect(wrapper.text()).toContain('请先上传并解析邮件或附件，再创建单据。')

    wrapper.unmount()
  })

  it.each([
    { factory: 'huaxing', sourceKind: 'a schedule suggestion', mailPo: '', manualPo: '', sentPo: '' },
    { factory: 'huaxing', sourceKind: 'a manually accepted PO', mailPo: '', manualPo: '00007', sentPo: '00007' },
    { factory: 'huaxing', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-a', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-b', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
    { factory: 'huakang-d', sourceKind: 'the original mail PO', mailPo: '00008', manualPo: '', sentPo: '00008' },
  ] as const)('opens the W car for the selected $factory mail and handles $sourceKind', async ({ factory, mailPo, manualPo, sentPo }) => {
    const taskId = 'selected-task'
    const batch = { id: 'mail-batch', status: 'pending', total_count: 1, parsed_count: 1, failed_count: 0, created_at: '' }
    const source = { id: 'selected-doc', task_id: taskId, module: 'so_dk', filename: 'selected.xls', created_at: '' }
    const recent = { ...source, id: 'newer-doc', task_id: 'newer-task', filename: 'newer.xls' }
    const createBatch = vi.spyOn(shippingMailApi, 'createShippingMailBatch').mockResolvedValue({
      batch, items: [{ id: 'mail-item', filename: 'selected.eml', status: 'pending', fields: { so_number: 'SO-W', contract_no: 'CON-W', po_no: mailPo } }],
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
      header: { recipient: '', secondRecipient: '', truckHead: 'W 217 车', sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', transportCompany: '', tradingHouse: '' },
      lines: [],
    })
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const { wrapper } = mountView(factory)
    try {
      const file = new File(['sample mail'], 'selected.eml', { type: 'message/rfc822' })
      const picker = wrapper.get('input[type="file"]')
      Object.defineProperty(picker.element, 'files', { configurable: true, value: [file] })
      await picker.trigger('change')
      await flushPromises()
      const po = wrapper.get<HTMLInputElement>('input[aria-label="PO（箱唛）"]')
      expect(po.element.value).toBe(mailPo || '00007')
      if (manualPo) await po.setValue(manualPo)
      await wrapper.findAll('button').find(button => button.text() === '创建W柜')!.trigger('click')
      await flushPromises()

      expect(createBatch).toHaveBeenCalledExactlyOnceWith(factory, [file])
      expect(confirm).toHaveBeenCalledTimes(1)
      expect(confirm.mock.calls[0]?.slice(0, 3)).toEqual(['mail-batch', factory, ['mail-item']])
      expect(confirm.mock.calls[0]?.[3]).toMatchObject({
        so_number: 'SO-W', contract_no: 'CON-W', po_no: sentPo,
      })
      expect(generate).toHaveBeenCalledExactlyOnceWith(factory, taskId, ['so'])
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab: 'so', sheet: 'w217' } })
      expect(getDoc).toHaveBeenCalledExactlyOnceWith(factory, 'selected-doc')
      expect(wrapper.findAll('button').find(button => button.text() === 'W柜')?.attributes('aria-pressed')).toBe('true')
      expect(wrapper.get('form[aria-label="W 柜出货表"]').findAll('tbody tr')).toHaveLength(1)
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
    const createW = () => panel.findAll('button').find(button => button.text() === '创建W柜')!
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
      expect(panel.emitted('open-module')).toEqual([['so', 'task-A']])
      expect(panel.emitted('open-w217')).toEqual([['task-D']])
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
      expect(panel.get('details').text()).toContain('Booking No: TEST926431')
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
      expect(panel.find('details').exists()).toBe(false)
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

  it('keeps a replacement upload and its schedule lookup isolated from earlier responses', async () => {
    const preview = (id: string) => savedMail({
      id, filename: `${id}.eml`, status: 'pending', fields: { so_number: `SO-${id}`, contract_no: 'SHARED-CONTRACT' }, items: [], attachments: [], warnings: [],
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
      expect(panel.findAll('button').find(button => button.text() === '创建W柜')?.attributes('disabled')).toBeDefined()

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

  it.each([
    { action: '导入 SO 排出货单', tab: 'so', sheet: undefined, factory: 'huaxing' as const },
    { action: '导入车的出货单', tab: 'truck', sheet: undefined, factory: 'huaxing' as const },
    { action: '导入 W 柜', tab: 'so', sheet: 'w217', factory: 'huaxing' as const },
    { action: '导入 W 柜', tab: 'so', sheet: 'w217', factory: 'huakang-a' as const },
  ].flatMap(target => [
    { ...target, scope: 'all' },
    { ...target, scope: 'SBK0000123456' },
  ]))('imports $scope via $action in $factory and keeps edits across the schedule page', async ({ action, tab, sheet, scope, factory }) => {
    const stored = savedMail({
      id: 'cfs-image', filename: 'CFS.png', status: 'needs_review',
      attachments: [{ filename: 'CFS.png', kind: 'image', layout: 'cfs_packing_list', review_only: true }],
      items: [
        { booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00420', cartons: 10, gross_weight: 12, cbm: .6 },
        { booking_no: 'SBK0000123456', customer_po: '00057', product_code: '00500', cartons: 3.4, gross_weight: 12, net_weight: 9, cbm: .6 },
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
    const wDraft = vi.spyOn(shippingMailApi, 'getW217Draft').mockResolvedValue({
      header: { recipient: '', secondRecipient: '', truckHead: '', sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', tradingHouse: '', transportCompany: '' },
      lines: [],
    })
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
      const editorSelector = sheet === 'w217' ? 'form[aria-label="W 柜出货表"]'
        : tab === 'so' ? 'section[aria-label="柜货单"]' : 'section[aria-label="车的出货单"]'
      const editor = wrapper.get(editorSelector)
      const details = editor.findAll('tr[data-shipping-detail]')
      const expected = stored.items[0]!.items!.filter(line => scope === 'all' || line.booking_no === scope)
      expect(details).toHaveLength(scope === 'all' ? 7 : 2)
      for (const [index, line] of expected.entries()) {
        const row = details[index]!
        const values = row.findAll<HTMLInputElement>('input').map(input => input.element.value)
        expect(values).toContain(line.product_code)
        expect(values).toContain(line.customer_po)
        if (sheet || tab === 'truck') expect(values).toContain(line.booking_no)
        else if (scope === 'all') expect(row.text()).toContain(line.booking_no)
      }
      if (scope === 'all' && !sheet) {
        const header = editor.findAll<HTMLInputElement>('label input').filter(input => !input.element.closest('tr'))
        expect(header.map(input => input.element.value)).not.toContain('SBK0000123456')
      }
      if (sheet === 'w217') {
        expect(wDraft).toHaveBeenCalledExactlyOnceWith(factory)
        expect(editor.get('input[aria-label="第1行CBM"]').attributes('placeholder')).toBe('0.60')
        const cartons = wrapper.get('input[aria-label="第2行箱数"]')
        expect(cartons.attributes('aria-invalid')).toBe('true')
        await cartons.setValue('3')
        expect(wrapper.get('output[aria-label="第2行毛重"]').text()).toBe('12')
        expect(wrapper.get('output[aria-label="第2行净重"]').text()).toBe('9')
        expect(editor.get('input[aria-label="第2行CBM"]').attributes('placeholder')).toBe('0.60')
      }
      const titleLabel = editor.findAll('label').find(label => label.text().trim() === '表格名称')!
      const titleFor = titleLabel.attributes('for')
      const title = titleFor ? editor.get<HTMLInputElement>(`input[id="${titleFor}"]`) : titleLabel.get<HTMLInputElement>('input')
      await title.setValue('往返排期保留的表名')
      await title.trigger('blur')
      const po = details[0]!.findAll<HTMLInputElement>('input').filter(input => input.element.value === '00057').at(-1)!
      await po.setValue('000571')
      await editor.findAll('button').find(button => button.text().includes('返回工厂排期'))!.trigger('click')
      await flushPromises()
      expect(wrapper.find(editorSelector).exists()).toBe(false)
      const actionLabel = tab === 'truck' ? '车的出货单' : 'SO排出货单'
      await wrapper.get(`button[aria-label="${actionLabel}"]`).trigger('click')
      await flushPromises()
      const restored = wrapper.get(editorSelector)
      expect(restored.findAll<HTMLInputElement>('input').map(input => input.element.value)).toContain('往返排期保留的表名')
      expect(restored.get('tr[data-shipping-detail]').findAll<HTMLInputElement>('input').map(input => input.element.value)).toContain('000571')
      expect(restored.findAll('tr[data-shipping-detail]')).toHaveLength(expected.length)
      expect(replaceMock).toHaveBeenLastCalledWith({ query: { tab, sheet } })
      if (sheet !== 'w217') expect(draftCabinet).not.toHaveBeenCalled()
      expect(draftTruck).not.toHaveBeenCalled()
      expect(confirm).not.toHaveBeenCalled()
      expect(generate).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('selects the explicitly requested W217 mail in a cached editor, including the same task again', async () => {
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
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'getW217Draft').mockResolvedValue({
      header: { recipient: '', secondRecipient: '', truckHead: 'W218', sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', tradingHouse: '', transportCompany: '' },
      lines: [],
    })
    const { wrapper } = mountView('huaxing')
    const mail = () => wrapper.getComponent(ShippingEmailImportPanel)
    const w217 = () => wrapper.get('form[aria-label="W 柜出货表"]')
    try {
      mail().vm.$emit('open-w217', 'task-a')
      await flushPromises()
      expect(detail).toHaveBeenLastCalledWith('huaxing', 'generated-a')
      await w217().get<HTMLInputElement>('input[id$="-truckHead"]').setValue('手填车次')

      for (const taskId of ['task-b', 'task-b']) {
        const previous = detail.mock.calls.length
        await openMenu(wrapper, '邮件导入')
        mail().vm.$emit('open-w217', taskId)
        await flushPromises()
        expect(detail).toHaveBeenCalledTimes(previous + 1)
        expect(detail).toHaveBeenLastCalledWith('huaxing', 'generated-b')
        expect(w217().get<HTMLInputElement>('input[id$="-truckHead"]').element.value).toBe('手填车次')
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
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    const baseline = (truckHead: string) => ({
      header: { recipient: '', secondRecipient: '', truckHead, sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', tradingHouse: '', transportCompany: '' },
      lines: [],
    })
    const initial = deferred<ReturnType<typeof baseline>>()
    const getDraft = vi.spyOn(shippingMailApi, 'getW217Draft').mockImplementation(async factoryId => baseline(factoryId))
      .mockReturnValueOnce(initial.promise)
    const { wrapper, store } = mountView('huakang-a')
    const auth = useAuthStore()
    const head = () => wrapper.get<HTMLInputElement>('input[id$="-truckHead"]')
    try {
      queuePackingLines('huakang-a', [{ product_code: '账号切换前的货号', cartons: 1 }], 'w217')
      auth.$patch({ currentUser: {
        id: 'next-user', username: 'next-user', display_name: '验收用户', roles: [], permissions: [], factory_scopes: [],
        department_scopes: [], grants: [], force_password_change: false,
      } })
      await flushPromises()
      initial.resolve(baseline('旧账号请求'))
      await flushPromises()
      expect(head().element.value).toBe('huakang-a')
      expect(wrapper.findAll<HTMLInputElement>('input').map(field => field.element.value)).not.toContain('账号切换前的货号')
      await head().setValue('旧厂区车次')
      store.setActiveFactory('huaxing')
      await flushPromises()
      expect(getDraft).toHaveBeenLastCalledWith('huaxing')
      expect(head().element.value).toBe('huaxing')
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
      header: { toNames: [], fromName: '', sheetDate: '', vehicle: taskId, transport: '', truckType: '', tradeTerm: '', tableName: '', cutoff: '', originPort: '' },
    }))
    const { wrapper } = mountView('huaxing')
    const openMailTruck = () => wrapper.getComponent(ShippingEmailImportPanel).vm.$emit('open-module', 'truck', 'mail-task')
    const vehicle = () => wrapper.findAll('label').find(label => label.text().includes('车头注明（车次）'))!.get<HTMLInputElement>('input')
    try {
      openMailTruck()
      await flushPromises()
      expect(vehicle().element.value).toBe('mail-task')
      wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-truck', {
        mode: 'bulk', taskId: 'seed-task', filename: '车单.xls', header: { vehicle: '旧表手填车次' }, lines: [],
      })
      await flushPromises()
      expect(vehicle().element.value).toBe('旧表手填车次')
      await openMenu(wrapper, '邮件导入')
      openMailTruck()
      await flushPromises()
      expect(getDraft).toHaveBeenLastCalledWith('huaxing', 'mail-task')
      expect(vehicle().element.value).toBe('mail-task')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('retries a failed W217 draft when returning from the schedule', async () => {
    stubMappingStorage()
    routeState.query = { tab: 'so', sheet: 'w217' }
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listW217Exports').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const getDraft = vi.spyOn(shippingMailApi, 'getW217Draft').mockRejectedValueOnce(new Error('临时失败')).mockResolvedValue({
      header: { recipient: '', secondRecipient: '', truckHead: '重试成功', sheetDate: null, title: '', tradeTerm: '', preparer: '', preparedDate: null, brand: '', tradingHouse: '', transportCompany: '' },
      lines: [],
    })
    const { wrapper } = mountView('huakang-a')
    try {
      await flushPromises()
      const editor = wrapper.get('form[aria-label="W 柜出货表"]')
      expect(editor.get('[role="alert"]').text()).toContain('临时失败')
      expect(getDraft).toHaveBeenCalledTimes(1)
      await editor.findAll('button').find(button => button.text() === '返回工厂排期单')!.trigger('click')
      await wrapper.get('button[aria-label="SO排出货单"]').trigger('click')
      await flushPromises()
      expect(getDraft).toHaveBeenCalledTimes(2)
      expect(wrapper.get<HTMLInputElement>('input[id$="-truckHead"]').element.value).toBe('重试成功')
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('shares Huaxing sizes between uploads, retaining edits, deletions and separate cartons', async () => {
    stubMappingStorage()
    const storageKey = 'shipping-code-mapping-imported:huaxing'
    const mapping = (id: string, cartons: string) => ({
      code: '00123', name: '样品', customer: '客户甲', cartons, sizeSpecId: id, source: '尺码表',
      cartonLength: '35', cartonWidth: '28', cartonHeight: '25', perCarton: '-', gross: '5.4', net: '4.1',
    } as shippingMailApi.CodeMappingImportRow)
    const sizes = [mapping('existing', '6'), mapping('removed', '8'), mapping('new', '12')]
    localStorage.setItem(storageKey, JSON.stringify([{ ...sizes[0], name: '已编辑' }]))
    localStorage.setItem('shipping-code-mapping-deleted', JSON.stringify(['size-spec:removed']))
    const file = new File([], '2027-客户甲排期.xlsx')
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: file.name, rows: 0, groups: 0, created: 0, updated: 0, size_mappings: sizes,
    })
    vi.spyOn(shippingMailApi, 'fetchMappingYear').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listGeneratedDocs').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'listLoadingSheets').mockResolvedValue([])
    vi.spyOn(shippingMailApi, 'importCodeMappingFile').mockResolvedValue({ filename: file.name, rows: sizes, count: 3 })
    const { wrapper } = await mountOrders()
    async function upload() {
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      await flushPromises()
    }
    try {
      await flushPromises()
      list.mockClear()
      await upload()
      expect(wrapper.text()).toContain('货号映射新增 1 条')
      expect(wrapper.text()).toContain('工厂排期单未更新')
      expect(list).not.toHaveBeenCalled()
      await openMenu(wrapper, '货号映射')
      await flushPromises()
      await upload()
      expect(rows(wrapper)).toHaveLength(2)
      expect(wrapper.text()).toContain('已编辑')
      expect(wrapper.text()).toContain('已新增 0 条货号映射')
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
    const list = vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockResolvedValue({
      filename: '样本.xlsx', rows: 1, groups: 1, created: 1, updated: 0, task_ids: ['one'],
      size_mappings: [{ sizeSpecId: 'one', code: '00123' } as shippingMailApi.CodeMappingImportRow],
    })
    const { wrapper } = await mountOrders()
    try {
      await flushPromises()
      list.mockClear()
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '样本.xlsx')] })
      vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => { throw new Error('quota') })
      await input.trigger('change')
      await flushPromises()
      expect(wrapper.text()).toContain('尺码未保存')
      expect(wrapper.text()).toContain('1 组 / 1 行')
      expect(wrapper.text()).not.toContain('排期表导入失败')
      expect(list).toHaveBeenCalledOnce()
      await input.trigger('change')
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
    const response = deferred<shippingMailApi.ScheduleFileImportResult>()
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    vi.spyOn(shippingMailApi, 'importFactoryScheduleFile').mockReturnValue(response.promise)
    const { wrapper } = await mountOrders()
    try {
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '华兴排期.xlsx')] })
      await input.trigger('change')
      await wrapper.get('select[aria-label="切换厂区"]').setValue('huadeng')
      await flushPromises()
      response.resolve({
        filename: '华兴排期.xlsx', rows: 0, groups: 0, created: 0, updated: 0,
        size_mappings: [{ sizeSpecId: 'huaxing-size', code: '00123' } as shippingMailApi.CodeMappingImportRow],
      })
      await flushPromises()
      expect(JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)).toEqual([
        { sizeSpecId: 'huaxing-size', code: '00123' },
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
    const { wrapper } = await mountOrders()
    try {
      const input = wrapper.get('input[type="file"]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '旧账号.xlsx')] })
      await input.trigger('change')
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
    const { wrapper } = await mountOrders()
    try {
      await flushPromises()
      const input = wrapper.get('input[type="file"]')
      const file = new File(['schedule'], '未定排期.xlsx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await wrapper.get('input[placeholder="搜索合同号 / 备案货号"]').setValue('不可见的货号')
      await input.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('Excel 读取失败')
      await input.trigger('change')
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
    const { wrapper } = await mountOrders()
    try {
      const input = wrapper.get('input[type="file"]')
      const file = new File(['fixture'], '排期.xlsx')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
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

  it('navigates from the sidebar to orders, master data and previews', async () => {
    const { wrapper } = mountView('huaxing')

    await openMenu(wrapper, '工厂排期单')
    expect(wrapper.text()).toContain('工厂货期排单')
    expect(rows(wrapper)).toHaveLength(12)

    await openMenu(wrapper, '货号映射')
    expect(wrapper.text()).toContain('华兴 · 货号映射管理')

    await openMenu(wrapper, '工厂映射')
    expect(wrapper.text()).toContain('工厂映射管理')
    const factoryTable = wrapper.get('section[aria-label="工厂映射管理"] table')
    expect(factoryTable.findAll('thead th').map(header => header.text())).toEqual(['英文名称', '中文简称', '本厂', '操作'])
    expect(factoryTable.text()).toContain(shippingFactoryProfiles.huaxing.factoryMappings[0]!.english)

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
    expect(rows(wrapper)[0]!.text()).not.toContain('1001')
    expect(rows(wrapper)[0]!.get('td').text()).toBe('SHZ8265013')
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

  it('filters orders live by keyword without a separate customer filter', async () => {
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

    expect(wrapper.text()).not.toContain('客户筛选')
    expect(rows(wrapper)).toHaveLength(12)

    wrapper.unmount()
  })

  it('shows the full order list page without row selection', async () => {
    const { wrapper } = await mountOrders('huaxing')

    expect(wrapper.text()).toContain('共 12 条')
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
    const { wrapper } = await mountOrders('huakang-a')
    try {
      await flushPromises()
      const customer = wrapper.get<HTMLSelectElement>('select[aria-label="客户筛选"]')
      await customer.setValue('ZURU')
      const file = wrapper.get('input[type="file"]')
      Object.defineProperty(file.element, 'files', { value: [new File(['test'], '排期.xlsx')] })
      await file.trigger('change')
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
    vi.spyOn(shippingMailApi, 'listScheduleRows').mockResolvedValue({ rows: [], tasks: 0 })
    const { wrapper } = await mountOrders('huaxing')

    await wrapper.findAll('button').find((button) => button.text().includes('刷新'))!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('已刷新 · 共 12 条')

    const headers = wrapper.findAll('thead th').map(header => header.text())
    expect(headers).not.toContain('状态')
    expect(headers).not.toContain('操作')
    expect(headers.at(-1)).toBe('备注')
    const firstRow = rows(wrapper)[0]!
    expect(firstRow.findAll('button').some(button => button.text() === '查看')).toBe(false)
    await firstRow.get('button[aria-label^="查看 SO "]').trigger('click')
    const detailActions = [...document.body.querySelectorAll<HTMLButtonElement>('[role="dialog"] footer button')]
    expect(detailActions.map(button => button.textContent?.trim())).toEqual(['关闭'])
    detailActions[0]!.click()
    await nextTick()

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === 'SO排出货单')!.trigger('click')
    expect(wrapper.find('section[aria-label="柜货单"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('柜货单模块 · 使用 DK 盐田 W11 柜模板')
    await openMenu(wrapper, '工厂排期单')
    expect(wrapper.text()).toContain('工厂货期排单')

    await wrapper.findAll('button').find((button) => button.attributes('aria-label') === '车的出货单')!.trigger('click')
    expect(wrapper.text()).toContain('车的出货单')
    expect(wrapper.text()).toContain('盐田散货（W 柜）')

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
      await openMenu(wrapper, '工厂映射')
      const table = wrapper.get('section[aria-label="工厂映射管理"] table')
      expect(table.text()).toContain(shippingFactoryProfiles.huaxing.factoryMappings[0]!.english)
      expect(table.find('button').exists()).toBe(false)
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
    const { wrapper } = await mountOrders('huaxing')

    await wrapper.get('select[aria-label="切换厂区"]').setValue('huakang-d')

    expect(wrapper.text()).toContain('共 5 条')
    expect(wrapper.text()).toContain('KDX10245')
    expect(wrapper.text()).not.toContain('SHZ8265013')

    wrapper.unmount()
  })
})
