import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingTruckExportHistory from '../ShippingTruckExportHistory.vue'
import { queuePackingLines } from '../packingImportQueue'

const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const getGeneratedDoc = vi.hoisted(() => vi.fn())
const exportTruck = vi.hoisted(() => vi.fn())
const searchSchedule = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const listShippingTasksMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/shippingMail', () => ({
  draftBulkTruckSheet: draftBulkTruckSheetMock,
  getGeneratedDoc,
  exportBulkTruckSheet: exportTruck,
  searchScheduleProducts: searchSchedule,
  listGeneratedDocs: vi.fn().mockResolvedValue([]),
  listShippingMailCarriers: vi.fn().mockResolvedValue(['HMM']),
}))

vi.mock('../downloadBlob', () => ({ saveShippingDownload: vi.fn().mockResolvedValue({ message: '已导出', path: null }) }))

vi.mock('@/api/shippingTasks', () => ({
  listShippingTasks: listShippingTasksMock,
}))

describe('ShippingBulkTruckSheetPanel tableName formatting', () => {
  afterEach(() => {
    // A new sheet must not restore the previous test's saved task before its own draft loads.
    for (const site of ['huaxing', 'huakang-a']) localStorage.removeItem(`shipping-truck-last-task:${site}`)
  })

  it('华康车单初始发货商不使用公司抬头，保留识别名称与历史单据', async () => {
    const draft = { taskId: 'task-shipper', header: { shipper: '华康A' }, lines: [] }
    listShippingTasksMock.mockResolvedValue([])
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huakang-a' }, global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const field = () => wrapper.get<HTMLInputElement>('input[aria-label="发货商"]').element
      expect(wrapper.find('[aria-label="选择工厂排期"]').exists()).toBe(false)
      expect(field().value).toBe('')
      expect(wrapper.find('[aria-label="选择品牌"]').exists()).toBe(true)
      draftBulkTruckSheetMock.mockResolvedValueOnce(structuredClone(draft))
      await wrapper.setProps({ initialTaskId: draft.taskId })
      await flushPromises()
      expect(field().value).toBe('')
      expect(wrapper.find('[aria-label="选择发货商"]').exists()).toBe(true)
      draftBulkTruckSheetMock.mockResolvedValueOnce({ ...draft, header: { shipper: '邮件公司' } })
      await wrapper.setProps({ initialTaskRevision: 2 })
      await flushPromises()
      expect(field().value).toBe('邮件公司')
      getGeneratedDoc.mockResolvedValueOnce({ ...draft, filename: '旧单.xlsx' })
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'saved')
      await flushPromises()
      expect(field().value).toBe('华康A')
    } finally {
      wrapper.unmount()
      draftBulkTruckSheetMock.mockClear()
      listShippingTasksMock.mockReset()
      getGeneratedDoc.mockClear()
    }
  })

  it('fixes only the Huaxing truck shipper on blank, mail and reopened forms', async () => {
    const draft = {
      taskId: 'mail', header: { shipper: '邮件发货商' },
      lines: [{ id: 'row', filingCode: 'TEST', contract: 'A', name: '玩具' }],
    }
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing', initialHeader: { shipper: '其他发货商' } },
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    const check = () => {
      const field = wrapper.get<HTMLInputElement>('input[aria-label="发货商"]').element
      expect(field.readOnly).toBe(true)
      expect(field.value).toBe('华兴玩具制品（河源）有限公司')
      expect(wrapper.find('[aria-label="选择发货商"]').exists()).toBe(false)
    }
    try {
      await flushPromises()
      check()
      draftBulkTruckSheetMock.mockResolvedValueOnce(structuredClone(draft))
      await wrapper.setProps({ initialTaskId: 'mail' })
      await flushPromises()
      check()
      getGeneratedDoc.mockResolvedValueOnce({ ...draft, filename: '旧车单.xlsx' })
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'saved')
      await flushPromises()
      check()
      expect(draft.header.shipper).toBe('邮件发货商')
    } finally {
      wrapper.unmount()
      draftBulkTruckSheetMock.mockClear()
    }
  })

  it('uses distinct row SO numbers, falling back to mail when all row references are empty', async () => {
    const lines = [' 001/ABC ', 'DO26-3221', '001/abc', ''].map((booking_no, i) => ({
      booking_no, product_code: 'T' + i, contract_no: 'C' + i, product_name: '玩具',
    }))
    queuePackingLines('huaxing', lines, 'truck')
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      const footer = () => wrapper.findAll('label').find(item => item.text().startsWith('SO号码'))!
        .get<HTMLInputElement | HTMLTextAreaElement>('input,textarea').element
      expect(footer().value).toBe('看右侧')
      expect(footer().title).toBe('001/ABC\nDO26-3221')
      expect(footer().readOnly).toBe(true)
      await wrapper.get('input[aria-label="第1行SO"]').setValue('SC700151139-2700')
      expect(footer().value).toBe('看右侧')
      expect(footer().title).toBe('SC700151139-2700\nDO26-3221\n001/abc')
      await wrapper.findAll('button[aria-label="删除明细"]')[1]!.trigger('click')
      await wrapper.get('input[aria-label="第2行SO"]').setValue('')
      expect(footer().value).toBe('SC700151139-2700')
      await wrapper.get('input[aria-label="第1行SO"]').setValue('')
      expect(footer().value).toBe('001/ABC')
    } finally { wrapper.unmount() }
  })

  it('uses the actual truck row references before linked mail numbers', async () => {
    draftBulkTruckSheetMock.mockResolvedValueOnce({
      taskId: 'mail', header: { bookingNo: 'PO1', mailSoNumbers: ['001/ABC'] },
      lines: [{ id: 'a', contract: 'C', filingCode: 'CODE', so: 'SC700151139-2700', name: '玩具' }],
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing', initialTaskId: 'mail' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      searchSchedule.mockResolvedValueOnce(['', '001/ABC', 'DO26-3221'].map((mail_so, i) => ({
        product_code: 'T' + i, contract_no: 'C' + i, so_number: 'PO' + i, mail_so, product_name: '玩具',
      })))
      await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('T')
      await wrapper.findAll('button').find(item => item.text() === '搜索')!.trigger('click')
      await flushPromises()
      const footer = wrapper.get<HTMLInputElement>('.handover label input').element
      expect(footer.value).toBe('看右侧')
      expect(footer.title).toBe('SC700151139-2700\nPO0\nPO1\nPO2')
    } finally { wrapper.unmount() }
  })

  it('confirms all or selected matching filing codes across contracts without changing unrelated truck rows', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    draftBulkTruckSheetMock.mockResolvedValueOnce({
      taskId: 'sync-names', header: {},
      lines: ['OTHER', '40499', '40499', '40499', '040499', '', ''].map((filingCode, i) => ({
        id: String(i), filingCode, declareCode: '40499', contract: 'C' + i, po: 'PO' + i,
        name: i ? '怪兽喷液枪' : '其他货物', productNames: { zh: i ? '怪兽喷液枪' : '其他货物', en: 'Toy ' + i },
        quantity: 24, cartons: 4,
      })),
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body, props: { factoryId: 'huaxing', initialTaskId: 'sync-names' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    const page = new DOMWrapper(document.body)
    const name = (n: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${n}行货物名称"]`)
    const open = async () => {
      await wrapper.get('button[aria-label="第2行同步货物名称"]').trigger('click')
      await flushPromises()
      return page.get('[role="dialog"]')
    }
    const click = async (label: string) => {
      await page.get('[role="dialog"]').findAll('button').find(b => b.text() === label)!.trigger('click')
      await flushPromises()
    }
    const all = 'input[aria-label="全选同备案货号的其他行"]'
    try {
      await flushPromises()
      await name(2).setValue('怪兽')
      expect(name(3).element.value).toBe('怪兽喷液枪')
      expect(wrapper.findAll('button[aria-label$="行同步货物名称"]')).toHaveLength(3)
      const dialog = await open()
      expect(dialog.findAll('input[aria-label^="同步到"]').map(el => el.attributes('aria-label')))
        .toEqual(['同步到第3行', '同步到第4行'])
      expect(dialog.text()).toContain('PO2')
      await dialog.get(all).setValue(true)
      await click('取消')
      expect(name(3).element.value).toBe('怪兽喷液枪')
      const partial = await open()
      expect(partial.get<HTMLInputElement>(all).element.checked).toBe(false)
      await partial.get('input[aria-label="同步到第4行"]').setValue(true)
      expect(partial.get<HTMLInputElement>(all).element.indeterminate).toBe(true)
      await click('确认同步')
      expect(name(3).element.value).toBe('怪兽喷液枪')
      expect(name(4).element.value).toBe('怪兽')
      await (await open()).get(all).setValue(true)
      await click('确认同步')
      expect([1, 2, 3, 4, 5, 6, 7].map(n => name(n).element.value))
        .toEqual(['其他货物', '怪兽', '怪兽', '怪兽', '怪兽喷液枪', '怪兽喷液枪', '怪兽喷液枪'])
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportTruck.mock.calls.at(-1)![1].lines[2]).toMatchObject({
        contract: 'C2', quantity: 24, name: '怪兽',
        productNames: { zh: '怪兽喷液枪', en: 'Toy 2', display: 'custom', custom: '怪兽' },
      })
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('车单从自选文字拖选删除，不限合同货号，重开旧单导出时不会带回旧名', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const custom = 'Car (HS 123.4)'
    getGeneratedDoc.mockResolvedValueOnce({
      filename: '历史.xlsx', header: {}, lines: [
        { contract: 'A', filingCode: '1', name: custom, productNames: { zh: '玩具车', en: 'Car', display: 'custom', custom } },
        { contract: 'B', filingCode: '2', productName: '公仔(HS 123.4)' },
        { contract: 'C', filingCode: '3', name: '公仔(HS 123X4)' },
      ],
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body, props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'saved')
      await flushPromises()
      await wrapper.get('[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      const menu = new DOMWrapper(document.body).get('[aria-label="第1行货物名称显示方式"]')
      const source = menu.get<HTMLTextAreaElement>('textarea[aria-label="自选文字"]')
      source.element.setSelectionRange(4, custom.length)
      await source.trigger('select')
      await source.trigger('click')
      expect(source.element.value).toBe(custom)
      await menu.findAll('button').find(b => b.text() === '删除相同文字')!.trigger('click')
      const preview = menu.get('[aria-label="批量删除相同文字"]')
      const field = preview.get<HTMLTextAreaElement>('textarea')
      expect(field.element.value).toBe('(HS 123.4)')
      const confirm = preview.findAll('button').find(b => b.text() === '确认删除')!
      await field.setValue('找不到')
      expect(confirm.attributes('disabled')).toBeDefined()
      await field.setValue('(HS 123.4)')
      await confirm.trigger('click')
      await flushPromises()
      await wrapper.findAll('button').find(b => b.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const saved = exportTruck.mock.calls.at(-1)![1]
      expect(saved.lines[0]).toMatchObject({ name: 'Car', productNames: { zh: '玩具车', en: 'Car', custom: 'Car' } })
      expect(saved.lines[1]).toMatchObject({ name: '公仔', contract: 'B', filingCode: '2' })
      expect(saved.lines[1].productName).toBeUndefined()
      expect(saved.lines[2].name).toBe('公仔(HS 123X4)')
    } finally { wrapper.unmount(); exportTruck.mockClear() }
  })

  it('keeps the HS code in the source and allows filling a missing English name without changing the other rows', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const zh = '万圣节装饰品 (HS 9505.90)'
      const field = wrapper.get<HTMLInputElement>('input[aria-label="第1行货物名称"]')
      await field.setValue(zh)
      await wrapper.get('button[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      const panel = new DOMWrapper(document.body).get('[aria-label="第1行货物名称显示方式"]')
      const english = panel.get<HTMLTextAreaElement>('textarea[placeholder="可补填英文名称"]')
      const showEnglish = panel.findAll('button').find(b => b.text() === '显示英文名称')!
      expect(english.element.value).toBe('')
      await showEnglish.trigger('click')
      expect(panel.get('[role="alert"]').text()).toContain('请先补填英文名称')
      expect(field.element.value).toBe(zh)
      await english.setValue('Halloween decoration')
      await showEnglish.trigger('click')
      await flushPromises()
      expect(field.element.value).toBe('Halloween decoration')
      searchSchedule.mockResolvedValueOnce([{ product_code: 'A', contract_no: 'TEST', product_name: '排期货名' }])
      await wrapper.get('[aria-label="车单资料"] section label input').setValue('TEST')
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行货物名称"]').element.value).toBe('Halloween decoration')
    } finally { wrapper.unmount() }
  })

  it('selects multiple parts of a truck product name, allows editing and keeps both sources across export and reopening', async () => {
    const zh = '万圣节装饰品（HS 9505.90）'
    const en = 'Halloween decoration'
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    draftBulkTruckSheetMock.mockResolvedValueOnce({
      taskId: 'names', header: {},
      lines: [
        { id: 'a', contract: 'TEST', filingCode: 'A', name: zh, productNames: { zh, en }, quantity: 24, cartons: 4 },
        { id: 'b', contract: 'TEST', filingCode: 'B', name: '拼装车', quantity: 6, cartons: 1 },
      ],
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body, props: { factoryId: 'huaxing', initialTaskId: 'names' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    const page = new DOMWrapper(document.body)
    const name = () => wrapper.get<HTMLInputElement>('[aria-label="第1行货物名称"]')
    const menu = async () => {
      await wrapper.get('button[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      return page.get('[aria-label="第1行货物名称显示方式"]')
    }
    const click = async (label: string) => {
      await page.get('[aria-label="第1行货物名称显示方式"]').findAll('button').find(b => b.text() === label)!.trigger('click')
      await flushPromises()
    }
    try {
      await flushPromises()
      const panel = await menu()
      const custom = panel.get<HTMLTextAreaElement>('textarea[aria-label="自选文字"]')
      for (const [lang, start, end] of [['中', 0, 6], ['英', 10, 20]] as const) {
        const source = panel.get<HTMLTextAreaElement>('textarea[placeholder="可补填' + lang + '文名称"]')
        source.element.focus()
        source.element.setSelectionRange(start, end)
        await source.trigger('select')
        // A real click moves focus before the click handler runs.
        custom.element.focus()
        await custom.trigger('click')
        expect(custom.element.selectionStart).toBe(custom.element.value.length)
        expect(source.element.selectionStart).toBe(source.element.selectionEnd)
        await custom.trigger('click')
      }
      expect(custom.element.value).toBe('万圣节装饰品decoration')
      expect(panel.findAll('button').find(b => b.text() === '添加选中文字')!.attributes('disabled')).toBeDefined()
      await custom.setValue('万圣节装饰品 decoration')
      custom.element.setSelectionRange(3, 3)
      await custom.trigger('click')
      expect(custom.element.selectionStart).toBe(3)
      await click('应用自选')
      expect(name().element.value).toBe('万圣节装饰品 decoration')
      await name().setValue('万圣节装饰品')
      await menu()
      await click('显示英文名称')
      expect(name().element.value).toBe(en)
      await menu()
      await click('显示中英文名称')
      expect(name().element.value).toBe(zh)
      expect(wrapper.get<HTMLInputElement>('[aria-label="第1行货物英文名称"]').element.value).toBe(en)
      await menu()
      await click('应用自选')
      expect(name().element.value).toBe('万圣节装饰品')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第2行货物名称"]').element.value).toBe('拼装车')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const saved = exportTruck.mock.calls.at(-1)![1]
      expect(saved.lines[0]).toMatchObject({ name: '万圣节装饰品', productNames: { zh, en, custom: '万圣节装饰品', display: 'custom' } })
      getGeneratedDoc.mockResolvedValueOnce({ ...saved, filename: '车单.xlsx' })
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'saved')
      await flushPromises()
      expect(name().element.value).toBe('万圣节装饰品')
      await menu()
      await click('清空自选')
      await click('取消')
      expect(name().element.value).toBe('万圣节装饰品')
      await menu()
      await click('显示中文名称')
      expect(name().element.value).toBe(zh)
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it.each([
    ['拼柜', 'sharedTruck'], ['交仓地址', 'warehouseAddress'], ['装货要求', 'loadingNote'],
  ] as const)('collects and selects %s and confirms partial or full removal without clearing the sheet', async (fieldName, kind) => {
    const key = `shipping-options:huaxing:preview:${kind}`
    const storage = new Map([
      [key, JSON.stringify(['甲厂拼车', '乙厂拼车'])],
      ['shipping-options:huaxing:preview:consolidation', '["拼柜资料"]'],
    ])
    vi.stubGlobal('localStorage', {
      getItem: (id: string) => storage.get(id) ?? null,
      setItem: (id: string, value: string) => storage.set(id, value),
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    const page = new DOMWrapper(document.body)
    const open = async () => {
      await wrapper.get(`button[aria-label="选择${fieldName}"]`).trigger('keydown', { key: 'Enter' })
      await flushPromises()
      return page.get('[role="menu"]')
    }
    const choose = async (label: string) => {
      const menu = await open()
      await menu.findAll('[role="menuitem"]').find(item => item.text() === label)!.trigger('click')
      await flushPromises()
    }
    const close = async (label: string) => {
      await page.get('[role="dialog"]').findAll('button').find(item => item.text() === label)!.trigger('click')
      await flushPromises()
    }
    try {
      const field = wrapper.findAll('label').find(label => label.text() === fieldName)!.get('input')
      await field.setValue('丙厂拼车')
      await choose('添加并收录')
      expect(page.get<HTMLInputElement>('[role="dialog"] input').element.value).toBe('丙厂拼车')
      await page.get('[role="dialog"] form').trigger('submit')
      await flushPromises()
      await choose('甲厂拼车')
      expect(field.element.value).toBe('甲厂拼车')
      await choose('选择删除')
      const dialog = page.get('[role="dialog"]')
      expect(dialog.get('[role="status"]').text()).toBe('已选 0 项')
      await dialog.get('input[value="乙厂拼车"]').setValue(true)
      await close('确认删除')
      expect(JSON.parse(storage.get(key)!).added).toEqual(['丙厂拼车', '甲厂拼车'])
      await choose('全部删除')
      expect(page.get('[role="dialog"] [role="status"]').text()).toBe('已选 2 项')
      await close('取消')
      expect(JSON.parse(storage.get(key)!).added).toHaveLength(2)
      await choose('全部删除')
      await close('确认删除')
      const empty = await open()
      expect(empty.text()).toContain(`暂无可选${fieldName}`)
      expect(empty.findAll('[role="menuitem"][aria-disabled="true"]')).toHaveLength(2)
      expect(field.element.value).toBe('甲厂拼车')
      expect(storage.get('shipping-options:huaxing:preview:consolidation')).toBe('["拼柜资料"]')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('keeps the truck consolidation value while changing only its export switch', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    const button = (name: string) => wrapper.findAll('button').find(item => item.text() === name)!
    const input = () => wrapper.findAll('label').find(label => label.text() === '拼柜')!.get('input')
    const save = async (included: boolean) => {
      await button('生成柜货单').trigger('click')
      await flushPromises()
      expect(exportTruck.mock.calls.at(-1)![1].header).toMatchObject({
        sharedTruck: '同柜 A', includeConsolidation: included,
      })
      expect(input().element.value).toBe('同柜 A')
    }
    try {
      await flushPromises()
      expect(button('确认拼柜').attributes('disabled')).toBeDefined()
      await input().setValue('同柜 A')
      await button('取消拼柜').trigger('click')
      expect(button('取消拼柜').attributes('aria-pressed')).toBe('true')
      await save(false)
      await button('确认拼柜').trigger('click')
      expect(button('确认拼柜').attributes('aria-pressed')).toBe('true')
      await save(true)
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('appends, inserts and removes loading requirements without adding cargo lines', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      const note = (n: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${n}行装货要求"]`)
      const add = (n = 1) => wrapper.get(`button[aria-label="在第${n}行装货要求下方添加明细"]`).trigger('click')
      await note(1).setValue('装货拍照')
      await add()
      expect(document.activeElement).toBe(note(2).element)
      expect(wrapper.find('button[aria-label="第2行选择装货要求"]').exists()).toBe(true)
      await note(2).setValue('核对箱数')
      await note(1).trigger('keydown', { key: 'Enter', isComposing: true })
      expect(note(2).element.value).toBe('核对箱数')
      await note(1).trigger('keydown', { key: 'Enter' })
      await note(2).setValue('贴标签')
      expect(note(3).element.value).toBe('核对箱数')
      await add(2)
      expect(document.activeElement).toBe(note(3).element)
      expect(note(3).element.value).toBe('')
      expect(note(4).element.value).toBe('核对箱数')
      expect(wrapper.findAll('button[aria-label$="行装货要求下方添加明细"]')).toHaveLength(4)
      await note(3).setValue('检查外箱')
      await add(4)
      expect(document.activeElement).toBe(note(5).element)
      await wrapper.get('button[aria-label="删除第5行装货要求"]').trigger('click')
      await wrapper.get('button[aria-label="删除第1行装货要求"]').trigger('click')
      expect(note(1).element.value).toBe('贴标签')
      await wrapper.findAll('button').find(item => item.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const sent = exportTruck.mock.calls.at(-1)![1]
      expect(sent.header.loadingNote).toBe('贴标签\n检查外箱\n核对箱数')
      expect(sent.lines).toHaveLength(1)
      await wrapper.get('button[aria-label="删除第3行装货要求"]').trigger('click')
      await wrapper.get('button[aria-label="删除第2行装货要求"]').trigger('click')
      await note(1).setValue('')
      await add()
      expect(note(2).element.value).toBe('')
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('syncs a typed or reselected truck house to automatic rows only, including the ZURU default', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    draftBulkTruckSheetMock.mockResolvedValueOnce({
      taskId: 'mixed', header: { tradingHouse: '仙霸' },
      lines: ['ZURU', '其他洋行', '原客户', '清空前'].map((tradingHouse, i) => ({
        id: String(i), filingCode: 'P' + i, contract: 'TEST', name: '玩具', tradingHouse, quantity: 24, cartons: 4,
      })),
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body, props: { factoryId: 'huaxing', initialTaskId: 'mixed' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      const house = (n?: number) => wrapper.get<HTMLInputElement>(`input[aria-label="${n ? '第' + n + '行' : ''}洋行"]`)
      const values = () => [1, 2, 3, 4].map(n => house(n).element.value)
      expect(values()).toEqual(['ZURU', '其他洋行', '原客户', '清空前'])
      await house(3).setValue('彩星')
      await house(4).setValue('')
      await wrapper.get('button[aria-label="选择洋行"]').trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const menu = new DOMWrapper(document.body).get('[role="menu"]')
      await menu.findAll('[role="menuitem"]').find(item => item.text() === '仙霸')!.trigger('click')
      await flushPromises()
      expect(values()).toEqual(['仙霸', '仙霸', '彩星', ''])
      expect(wrapper.findAll('input[aria-label$="行内装箱"]')).toHaveLength(2)
      await house().setValue('彩星')
      await house().setValue('')
      expect(values()).toEqual(['', '', '彩星', ''])
      await house().setValue('仙霸')
      expect(values()).toEqual(['仙霸', '仙霸', '彩星', ''])
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const saved = exportTruck.mock.calls.at(-1)![1]
      expect(saved.lines.map((row: { tradingHouse: string }) => row.tradingHouse)).toEqual(values())
      getGeneratedDoc.mockResolvedValueOnce({ ...saved, filename: '车单.xlsx' })
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'saved')
      await flushPromises()
      await house().setValue('迪士尼')
      expect(values()).toEqual(['迪士尼', '迪士尼', '彩星', ''])
      expect(wrapper.findAll('input[aria-label$="行内装箱"]')).toHaveLength(0)
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('keeps the selected house and manual overrides when a contract lookup replaces blank truck lines', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      const field = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${name}"]`)
      await field('洋行').setValue('仙霸')
      expect(field('第1行洋行').element.value).toBe('仙霸')
      await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
      expect(field('第2行洋行').element.value).toBe('仙霸')
      await field('第2行洋行').setValue('彩星')
      searchSchedule.mockResolvedValueOnce(['A', 'B'].map(product_code => ({
        product_code, contract_no: 'TEST', trading_house: 'ZURU', inner_pack: 3,
      })))
      await wrapper.get('[aria-label="车单资料"] section label input').setValue('TEST')
      await flushPromises()
      expect(field('第1行洋行').element.value).toBe('仙霸')
      expect(field('第1行内装箱').element.value).toBe('3')
      await field('洋行').setValue('迪士尼')
      expect(field('第1行洋行').element.value).toBe('迪士尼')
      expect(field('第2行洋行').element.value).toBe('彩星')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps each schedule house for mixed truck search results even with a header house', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      await wrapper.get('input[aria-label="洋行"]').setValue('彩星')
      searchSchedule.mockResolvedValueOnce(['彩星', '仙霸'].map((trading_house, index) => ({
        trading_house, customer: '彩星', inner_pack: 3, product_code: 'A' + index, contract_no: 'MIX',
      })))
      const search = wrapper.get('[role="search"]')
      await search.get('input[type="search"]').setValue('MIX')
      await search.get('button').trigger('click')
      await flushPromises()
      expect(wrapper.find('input[aria-label="第1行内装箱"]').exists()).toBe(false)
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第2行洋行"]').element.value).toBe('仙霸')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第2行内装箱"]').element.value).toBe('3')
    } finally {
      wrapper.unmount()
    }
  })

  it('offers inner packs only on Simba truck lines and leaves carton calculations unchanged', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const click = (text: string) => wrapper.findAll('button').find(item => item.text() === text)!.trigger('click')
      const field = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="第1行${name}"]`)
      const columns = () => wrapper.findAll('thead th').map(th => th.text())
      await field('品牌').setValue('仙霸')
      expect(columns()).not.toContain('内装箱')
      await field('洋行').setValue('仙霸')
      await click('添加明细')
      await wrapper.get('input[aria-label="第2行洋行"]').setValue('彩星')
      expect(columns().slice(7, 11)).toEqual(['数量', '内装箱', '装箱数', '箱数'])
      expect(wrapper.find('input[aria-label="第2行内装箱"]').exists()).toBe(false)
      const total = wrapper.get('tbody tr:last-child')
      expect(total.findAll<HTMLTableCellElement>('td').reduce((n, td) => n + td.element.colSpan, 0)).toBe(columns().length)
      await field('数量').setValue('24')
      await field('装箱数').setValue('6')
      await field('内装箱').setValue('1.5')
      await click('生成柜货单')
      expect(wrapper.text()).toContain('第 1 行内装箱请填写每内箱只数')
      expect(exportTruck).not.toHaveBeenCalled()
      await field('内装箱').setValue('3')
      expect(field('箱数').element.value).toBe('4')
      await click('生成柜货单')
      await flushPromises()
      const lines = exportTruck.mock.calls.at(-1)![1].lines
      expect(lines[0]).toMatchObject({ innerPack: 3, quantity: 24, coefficient: 6, cartons: 4 })
      expect(lines[1].innerPack).toBeUndefined()
      for (const name of ['SIMBA HUNGARIA', 'SIMBA', 'Simba Dickie Toys HK Ltd.', '仙霸玩具有限公司', 'SIMBAX']) {
        await field('洋行').setValue(name)
        expect(columns()).not.toContain('内装箱')
      }
      await click('生成柜货单')
      await flushPromises()
      expect(exportTruck.mock.calls.at(-1)![1].lines[0].innerPack).toBeUndefined()
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('shares only selected truck cells across spacers and exports the edited values and groups', async () => {
    exportTruck.mockResolvedValue({ blob: new Blob(), filename: '测试车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const page = new DOMWrapper(document.body)
      const click = (text: string) => wrapper.findAll('button').find(item => item.text() === text)!.trigger('click')
      const input = (n: number, name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="第${n}行${name}"]`)
      async function select(label: string, numbers: number[] = []) {
        await wrapper.get(`button[aria-label="合并${label}单元格"]`).trigger('click')
        await flushPromises()
        const menu = page.get(`[role="dialog"][aria-label="合并${label}单元格"]`)
        const button = (name: string) => menu.findAll('button').find(item => item.text() === name)!
        for (const n of numbers) await menu.get(`input[aria-label="选择第${n}行${label}"]`).setValue(true)
        async function confirm(name = '合并所选') {
          expect(button(name).attributes('disabled')).toBeUndefined()
          await button(name).trigger('click')
          await flushPromises()
        }
        return { menu, button, confirm }
      }
      await click('添加明细')
      await click('添加明细')
      await input(1, 'SO').setValue('001')
      await input(2, 'SO').setValue('002')
      const so = await select('SO', [1, 2])
      expect(so.button('合并所选').attributes('disabled')).toBeDefined()
      await so.menu.get('select').setValue('002')
      await so.confirm()
      expect(input(1, 'SO').element.value).toBe('002')
      await input(1, 'SO').setValue('003')
      const country = await select('目的国')
      await country.button('全选').trigger('click')
      await country.confirm()
      await input(1, '出口国家').setValue('加拿大')
      await (await select('备注', [1, 2])).confirm()
      await input(1, '备注').setValue('同车')
      await wrapper.get('button[aria-label="第 1 行下方的空白行"]').trigger('click')
      expect(wrapper.findAll('td[rowspan="3"]')).toHaveLength(2)
      expect(wrapper.findAll('td[rowspan="4"]')).toHaveLength(1)
      const widths = () => wrapper.findAll<HTMLTableCellElement>('tr[aria-label="空白分隔行"] td').map(td => td.element.colSpan)
      expect(widths()).toEqual([14, 5, 2])
      await wrapper.findAll('label').find(label => label.text() === '显示船期')!.get('input').setValue(true)
      expect(widths()).toEqual([14, 6, 2])
      await input(1, '洋行').setValue('Simba Dickie Toys HK Ltd.')
      expect(widths()).toEqual([14, 6, 2])
      await input(1, '洋行').setValue('仙霸')
      expect(widths()).toEqual([15, 6, 2])
      expect(input(1, '内装箱').element.value).toBe('')
      await click('生成柜货单')
      await flushPromises()
      const { lines } = exportTruck.mock.calls.at(-1)![1]
      expect(lines[0]).toMatchObject({ country: '加拿大', so: '003', remark: '同车', blankAfter: true,
        sharedCells: { so: expect.any(String), country: expect.any(String), remark: expect.any(String) } })
      expect(lines[1]).toMatchObject({ country: '加拿大', so: '003', remark: '同车', sharedCells: lines[0].sharedCells })
      expect(lines[2].sharedCells).toEqual({ country: lines[0].sharedCells.country })
      await click('客上车出货')
      await click('生成柜货单')
      await flushPromises()
      const pickup = exportTruck.mock.calls.at(-1)![1]
      expect(pickup.header.customerPickup).toBe(true)
      expect(pickup.lines).toEqual(lines)
      await (await select('SO')).confirm('拆分第1–2行')
      expect(input(2, 'SO').element.value).toBe('003')
      await input(2, 'SO').setValue('004')
      expect(input(1, 'SO').element.value).toBe('003')
      await wrapper.get('button[aria-label="删除明细"]').trigger('click')
      expect(input(1, '备注').element.value).toBe('同车')
      expect(wrapper.findAll('td[rowspan="2"]')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('shares inch conversion, full-precision totals and clearing across both truck size controls', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const page = new DOMWrapper(document.body)
      const open = async (name: string) => {
        await wrapper.get(`button[aria-label="第1行${name}"]`).trigger('click')
        await flushPromises()
        return page.get('[data-slot="popover-content"][aria-label="第1行外箱尺寸"]')
      }
      const total = wrapper.get<HTMLInputElement>('input[aria-label="第1行总体积"]')
      const count = wrapper.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
      await count.setValue('60')
      await wrapper.get('input[aria-label="第1行单箱体积（ft³）"]').setValue('3.534')
      expect(total.element.placeholder).toBe('6.00')
      const picker = await open('编辑外箱尺寸')
      expect(picker.findAll('label').map(label => label.text())).toEqual([
        'L（inch）', 'W（inch）', 'H（inch）', '长（cm）', '宽（cm）', '高（cm）',
      ])
      const inputs = picker.findAll('input')
      await inputs[0]!.setValue('20')
      await inputs[1]!.setValue('12.5')
      await inputs[2]!.setValue('15.25')
      expect(inputs.slice(3).map(input => input.element.value)).toEqual(['51.4', '32.4', '40.0'])
      expect(picker.text()).toContain('每箱 CBM 0.067')
      expect(picker.text()).toContain('60 箱 · 本行总 CBM 4.00')
      expect(total.element.placeholder).toBe('4.00')
      await wrapper.get('button[aria-label="第1行编辑外箱尺寸"]').trigger('click')
      await flushPromises()
      await total.setValue('0')
      await count.setValue('30')
      const reopened = await open('外箱尺寸')
      expect(reopened.findAll('input').slice(0, 3).map(input => input.element.value)).toEqual(['20', '12.5', '15.25'])
      expect(reopened.text()).toContain('30 箱 · 本行总 CBM 0.00')
      await total.setValue('')
      expect(reopened.text()).toContain('30 箱 · 本行总 CBM 2.00')
      await reopened.get('button').trigger('click')
      expect(total.element.placeholder).toBe('3.00')
      expect(wrapper.get('button[aria-label="第1行编辑外箱尺寸"]').text()).toBe('长 × 宽 × 高')
    } finally {
      wrapper.unmount()
    }
  })

  it('toggles pickup per truck and preserves both line remarks, the truck number and tonnage', async () => {
    exportTruck.mockClear().mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      const button = (name: string) => wrapper.findAll('button').find(item => item.text() === name)!
      const toggle = button('客上车出货')
      const note = (n: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${n}行备注"]`)
      const fields = wrapper.get('[aria-label="车单资料"]')
      const vehicle = fields.get<HTMLInputElement>('input[aria-label="D车编号"]')
      expect(vehicle.element.value).toBe('')
      expect(vehicle.attributes('inputmode')).toBe('numeric')
      await vehicle.setValue('Ｄ００７车')
      expect(vehicle.element.value).toBe('007')
      await vehicle.setValue('W2!18')
      expect(vehicle.element.value).toBe('007')
      await vehicle.setValue('')
      expect(vehicle.element.value).toBe('')
      await vehicle.setValue('180')
      expect(vehicle.element.value).toBe('180')
      await fields.get('select:has(option[value="10T"])').setValue('10T')
      await note(1).setValue('先装')
      await wrapper.get('input[aria-label="第1行SO"]').setValue('00123')
      expect(toggle.attributes('aria-pressed')).toBe('false')
      await toggle.trigger('click')
      await button('添加明细').trigger('click')
      await note(2).setValue('后装')
      expect(toggle.attributes('aria-pressed')).toBe('true')
      expect(wrapper.text()).toContain('客上车出货如下：')
      for (const enabled of [true, false]) {
        if (!enabled) await toggle.trigger('click')
        expect(wrapper.text().includes('客上车出货如下：')).toBe(enabled)
        const order = ['备注', 'SO']
        const labels = order.map(label => '第1行' + label)
        expect(wrapper.findAll('thead th').map(th => th.attributes('aria-label')).filter(name => order.includes(name!))).toEqual(order)
        expect(wrapper.findAll('tbody input').map(input => input.attributes('aria-label')).filter(name => labels.includes(name!))).toEqual(labels)
        expect(note(1).element.value).toBe('先装')
        await button('生成柜货单').trigger('click')
        await flushPromises()
        const sheet = exportTruck.mock.calls.at(-1)![1]
        expect(sheet.header).toMatchObject({ customerPickup: enabled, vehicle: 'D180', truckType: '10T' })
        expect(sheet.lines[0]?.so).toBe('00123')
        expect(sheet.lines.map((line: { remark: string }) => line.remark)).toEqual(['先装', '后装'])
      }
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('keeps Goliath measurements, handover fields and line notes on the exported draft', async () => {
    exportTruck.mockResolvedValue({ blob: new Blob(), filename: '测试车单.xlsx' })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' }, attachTo: document.body,
      global: { stubs: { ShippingTruckExportHistory: true, ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      expect(wrapper.get('article').text()).toContain('华兴（河源）玩具制品有限公司')
      const row = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="第1行${name}"]`)
      const field = (name: string) => wrapper.findAll('label').find(label => label.text().trim() === name)!.get('input')
      await row('货物名称').setValue('测试')
      await row('客PO').setValue('00123')
      await row('数量').setValue(120)
      await row('装箱数').setValue(12)
      expect(row('箱数').element.value).toBe('10')
      await row('单箱毛重').setValue('1.25')
      expect(row('总毛重').element.value).toBe('13')
      const size = wrapper.get('button[aria-label="第1行编辑外箱尺寸"]')
      await size.trigger('click')
      await flushPromises()
      const picker = new DOMWrapper(document.body).get('[data-slot="popover-content"][aria-label="第1行外箱尺寸"]')
      const measure = (name: string) => picker.findAll('label').find(label => label.text() === name)!.get('input')
      await measure('长（cm）').setValue('50.125')
      expect(size.text()).toBe('长 50.1 × 宽 — × 高 —')
      await measure('宽（cm）').setValue('40')
      await measure('高（cm）').setValue('20')
      expect(measure('L（inch）').element.value).toBe('19.484')
      expect(picker.text()).toContain('每箱 CBM 0.040')
      expect(picker.text()).toContain('10 箱 · 本行总 CBM 0.40')
      await size.trigger('click')
      await flushPromises()
      expect(size.text()).toBe('长 50.1 × 宽 40.0 × 高 20.0')
      expect(row('总体积').element.placeholder).toBe('0.40')
      expect(wrapper.get('tbody tr').findAll('td').map(cell => cell.text())).toContain('1.42')
      await row('总体积').setValue('2.75')
      await row('箱数').setValue('12')
      expect(row('数量').element.value).toBe('144')
      await row('SO').setValue('SO1')
      await field('拼柜').setValue('拼车资料')
      await field('交仓名称').setValue('甲仓')
      await field('交仓地址').setValue('地址')
      await field('装货要求').setValue('要求')
      expect(wrapper.findAll('article label').some(label => label.text() === '备注')).toBe(false)
      const endColumns = () => wrapper.findAll('thead tr:first-child th')
        .map(cell => cell.find('button').exists() ? cell.attributes('aria-label') : cell.text()).slice(-4)
      expect(endColumns()).toEqual(['备注', 'SO', '插入空行', ''])
      await row('备注').setValue('逐行备注')
      await field('显示船期').setValue(true)
      expect(endColumns()).toEqual(['备注', 'SO', '插入空行', ''])
      await row('船期').setValue('本周五')
      await field('显示船期').setValue(false)
      await wrapper.findAll('button').find(item => item.text() === '添加明细')!.trigger('click')
      expect(wrapper.find('button[aria-label="明细末尾的空白行"]').exists()).toBe(false)
      const spacer = wrapper.get('button[aria-label="第 2 行下方的空白行"]')
      await spacer.trigger('click')
      expect(wrapper.findAll('tr[aria-label="空白分隔行"]')).toHaveLength(1)
      for (const show of [true, false]) {
        await field('显示船期').setValue(show)
        const columns = wrapper.findAll('thead th').length
        expect(wrapper.get<HTMLTableCellElement>('tr[aria-label="空白分隔行"] td').element.colSpan).toBe(columns)
        const totalColumns = wrapper.get('tbody tr:last-child').findAll<HTMLTableCellElement>('td')
        expect(totalColumns.reduce((sum, cell) => sum + cell.element.colSpan, 0)).toBe(columns)
      }
      await spacer.trigger('click')
      expect(wrapper.find('tr[aria-label="空白分隔行"]').exists()).toBe(false)
      await wrapper.get('input[aria-label="第2行SO"]').setValue('SO2')
      const nextRemark = wrapper.get<HTMLInputElement>('input[aria-label="第2行备注"]')
      expect(nextRemark.element.value).toBe('')
      await nextRemark.setValue('第二行备注')
      expect(row('备注').element.value).toBe('逐行备注')
      expect((field('SO号码').element as HTMLInputElement).value).toBe('看右侧')
      await wrapper.findAll('button').find(item => item.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportTruck).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({
          sharedTruck: '拼车资料', warehouseName: '甲仓', warehouseAddress: '地址', loadingNote: '要求',
        }),
        lines: [
          expect.objectContaining({
            name: '测试', po: '00123', cartons: 12, coefficient: 12, cbmOverride: 2.75, remark: '逐行备注', shippingNote: '本周五',
            cartonDimensions: expect.objectContaining({ cartonLength: 50.125, cartonWidth: 40, cartonHeight: 20 }),
          }),
          expect.objectContaining({ so: 'SO2', remark: '第二行备注' }),
        ],
      }))
    } finally {
      wrapper.unmount()
      exportTruck.mockClear()
    }
  })

  it('orders the truck form by order, booking and dispatch before the detail search', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body, props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const fields = wrapper.get('article [aria-label="车单资料"]')
      const table = wrapper.get('table[aria-label="Goliath 出货明细"]')
      expect(fields.element.compareDocumentPosition(table.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      expect(fields.findAll('section').map(section => [
        section.get('h4').text(),
        ...section.findAll('label').map(label => label.element.firstChild?.textContent?.trim().split(/\s+/)[0]),
      ])).toEqual([
        ['订单与客户', '合同号', '发货商', '洋行', '品牌', '成交方式'],
        ['订舱与出货', '出货日期', '运输公司', '出口国家', '船名', '航次'],
        ['派车与交仓', '车编号', '车型（吨数）', '车牌'],
      ])
      expect(wrapper.text()).not.toContain('更多设置')
      const search = fields.get('[role="search"]')
      expect(search.element.nextElementSibling?.textContent?.trim()).toBe('客上车出货')
      const query = search.get('input[type="search"]')
      expect(query.isVisible()).toBe(true)
      await query.setValue(' CT-101 ')
      await query.trigger('keyup', { key: 'Enter' })
      await flushPromises()
      expect(searchSchedule).toHaveBeenLastCalledWith('huaxing', 'CT-101')
      expect(search.get('[role="status"]').text()).toContain('未找到备案号 CT-101')
      await query.setValue('SKU-002')
      expect(search.find('[role="status"]').exists()).toBe(false)
      await search.get('button').trigger('click')
      await flushPromises()
      expect(searchSchedule).toHaveBeenLastCalledWith('huaxing', 'SKU-002')
      expect(search.get('[role="status"]').text()).toContain('未找到备案号 SKU-002')
    } finally {
      wrapper.unmount()
    }
  })

  it('uses the current Beijing calendar day on new and imported truck forms, including midnight', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
    vi.setSystemTime(new Date('2026-12-31T15:59:59Z'))
    exportTruck.mockResolvedValue({ blob: new Blob(), filename: '测试车单.xlsx' })
    draftBulkTruckSheetMock.mockResolvedValueOnce({
      taskId: 'dated', header: { preparedDate: '2026-02-01', sheetDate: '2027-01-12' },
      lines: [{ id: 'row', filingCode: 'TEST', name: '玩具', contract: 'TEST' }],
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing', initialHeader: { preparedDate: '2026-08-01T12:41:02' } },
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      const date = () => wrapper.findAll('label').find(item => item.text().trim() === '制表日期')!.get('input').element
      expect(date().value).toBe('2026-12-31')
      expect(date().readOnly).toBe(true)
      await wrapper.setProps({ initialTaskId: 'dated' })
      await flushPromises()
      expect(date().value).toBe('2026-12-31')
      await vi.advanceTimersByTimeAsync(1000)
      expect(date().value).toBe('2027-01-01')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportTruck.mock.calls.at(-1)![1].header).toMatchObject({
        preparedDate: '2027-01-01', sheetDate: '2027-01-12',
      })
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
      draftBulkTruckSheetMock.mockClear()
    }
  })

  it('exports the single shipment date without changing deadlines or automatic tab names', async () => {
    listShippingTasksMock.mockResolvedValue([
      { id: 'task-1', so_number: 'SOHX261101', port: '盐田', planned_ship_date: '2026-12-08' },
    ])
    draftBulkTruckSheetMock.mockResolvedValue({
      taskId: 'task-1',
      header: {
        toNames: ['苏迪', '罗梓良'],
        fromName: '农建壮',
        sheetDate: '2026-11-23',
        vehicle: 'W15',
        transport: '成隆达',
        truckType: '3T',
        tradeTerm: 'EXW',
        tableName: '盐客上车W15车',
        cutoff: '2026-12-06',
        originPort: '盐田',
        warehouseNo: '2',
        truckCount: '1',
        brandName: 'BUZZBEE',
        brandNote: 'BUZZBEE',
        tradingHouse: 'BUZZBEE',
        shipper: '华兴玩具制品（河源）有限公司',
        plate: '粤BE7959',
        consignee: '',
        country: '美国',
        arrivalCutoff: '2026-12-05T09:00',
        consolidator: '',
        scheduleText: '',
      },
      lines: [],
      totals: { quantity: 0, cartons: 0, grossWeight: 0, netWeight: 0, cbm: 0 },
    })

    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      attachTo: document.body,
      props: {
        factoryId: 'huaxing',
        initialHeader: {
          transportCompany: '成隆达',
          originPort: '盐田',
          tableName: '盐客上车W15车',
        },
      },
      global: {
        stubs: {
          ShippingTruckExportHistory: true,
        },
      },
    })

    await flushPromises()
    expect(wrapper.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    expect(wrapper.element.firstElementChild).toBe(wrapper.get('article').element)
    expect(wrapper.text()).not.toContain('排期与制单设置')
    expect(wrapper.get('article + footer').text()).toContain('生成柜货单')
    expect(wrapper.get('input[aria-label="搜索合同号或备案货号"]').isVisible()).toBe(true)
    await wrapper.setProps({ initialTaskId: 'task-1' })
    await flushPromises()
    expect(draftBulkTruckSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'task-1')
    expect(listShippingTasksMock).not.toHaveBeenCalled()
    expect(wrapper.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    expect(wrapper.element.firstElementChild).toBe(wrapper.get('article').element)
    const search = wrapper.get('input[aria-label="搜索合同号或备案货号"]')
    expect(wrapper.get('footer').text()).toContain('返回工厂排期单')
    expect(search.isVisible()).toBe(true)

    const findInputByLabel = (labelText: string) => {
      const label = wrapper.findAll('label').find((item) => item.text().trim().startsWith(labelText))
      expect(label, `missing label ${labelText}`).toBeTruthy()
      return label!.get('input')
    }

    const header = wrapper.get('[aria-label="车单资料"]')
    const labels = header.findAll('label').map(label => label.text().trim())
    for (const removed of ['备案货号', '箱唛（PO）', '截单日期', '到货截止日期', '表格名称', '车辆数量']) {
      expect(labels).not.toContain(removed)
    }
    expect(wrapper.text()).not.toContain('工厂归属')
    expect(labels).toContain('文件名')
    expect(labels.filter(label => label === '出货日期')).toHaveLength(1)
    const shipDate = header.get<HTMLInputElement>('input[type="date"]')
    expect(shipDate.element.value).toBe('2026-11-23')
    await shipDate.setValue('2026-11-25')
    expect(shipDate.element.value).toBe('2026-11-25')
    const transportInput = findInputByLabel('运输公司')
    const name = findInputByLabel('交仓名称')
    const address = findInputByLabel('交仓地址')
    expect(name.element.value).toBe('2')
    expect(address.element.value).toBe('盐田')
    expect(wrapper.find('button[aria-label="选择交仓地址"]').exists()).toBe(true)

    exportTruck.mockResolvedValue({ blob: new Blob(), filename: '模拟车单.xlsx' })
    const exportButton = wrapper.findAll('button').find(item => item.text() === '生成柜货单')!
    const checkExport = async (transport: string, tableName: string) => {
      await exportButton.trigger('click')
      await flushPromises()
      expect(exportTruck).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({
          transport, transportCompanyName: transport, tableName, sheetDate: '2026-11-25',
          cutoff: '2026-12-06', arrivalCutoff: '2026-12-05T09:00', truckCount: '1',
        }),
      }))
    }
    await checkExport('成隆达', '成隆达运输，出盐田')

    await wrapper.get('[aria-label="选择运输公司"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = new DOMWrapper(document.body).get('[role="menu"]')
    await menu.findAll('[role="menuitem"]').find(item => item.text() === 'HMM')!.trigger('click')
    await flushPromises()
    expect(transportInput.element.value).toBe('HMM')
    await checkExport('HMM', 'HMM运输，出盐田')
    await transportInput.setValue('')
    await checkExport('', '出盐田')

    await transportInput.setValue('建联派运输')
    await checkExport('建联派运输', '建联派运输，出盐田')

    await name.setValue('甲仓')
    await address.setValue('仓库新地址')
    await checkExport('建联派运输', '建联派运输，出盐田')
    expect(exportTruck.mock.lastCall![1].header).toMatchObject({
      warehouseNo: '2', warehouseName: '甲仓', warehouseAddress: '仓库新地址', originPort: '盐田',
    })
    await wrapper.get('button[aria-label="清空交仓名称"]').trigger('click')
    await wrapper.get('button[aria-label="清空交仓地址"]').trigger('click')
    await wrapper.setProps({ initialHeader: { originPort: '盐田', warehouseNo: '2' } })
    await flushPromises()
    expect(name.element.value).toBe('')
    expect(address.element.value).toBe('')
    await checkExport('建联派运输', '建联派运输，出盐田')
    expect(exportTruck.mock.lastCall![1].header).toMatchObject({
      warehouseNo: '', warehouseName: '', warehouseAddress: '', originPort: '盐田',
    })

    await wrapper.setProps({ initialHeader: { originPort: '蛇口', warehouseNo: '0009' } })
    await flushPromises()
    expect(name.element.value).toBe('0009')
    expect(address.element.value).toBe('蛇口')
    await checkExport('建联派运输', '建联派运输，出蛇口')

    await wrapper.setProps({ initialHeader: { originPort: '南沙' } })
    await flushPromises()
    await checkExport('建联派运输', '建联派运输，出南沙')

    await wrapper.setProps({ initialHeader: { originPort: '' } })
    await flushPromises()
    await checkExport('建联派运输', '建联派运输')
    expect(search.isVisible()).toBe(true)
    expect(address.element.value).toBe('')
    expect(exportButton.isVisible()).toBe(true)

    wrapper.unmount()
  })
})
