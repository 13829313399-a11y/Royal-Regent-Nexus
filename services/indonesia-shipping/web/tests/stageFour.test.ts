// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createMemoryHistory } from 'vue-router'
import { AxiosError } from 'axios'
import { api } from '../src/api/client'
import { createShippingAuth } from '../src/auth/useAuth'
import { saveSession } from '../src/auth/permissions'
import { createShippingRouter } from '../src/router'
import { navigationState } from '../src/auth/navigationState'
import App from '../src/App.vue'
import { shipmentGateway } from './fixtures/shipmentGateway'
import { toast } from '../src/components/ui/toast'
import * as exporter from '../src/utils/customsExport'
const previous = api.defaults.adapter
let dispose: () => void = () => {}
const initialWidth = window.innerWidth
beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => setTimeout(() => f(0), 0))
  vi.stubGlobal('cancelAnimationFrame', clearTimeout)
})
afterEach(() => {
  dispose()
  saveSession(null)
  document.head.querySelector('meta[name=nexus-shipping-base]')?.remove()
  document.body.replaceChildren()
  api.defaults.adapter = previous
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: initialWidth })
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function start(onlyRead = false) {
  const gate = shipmentGateway(onlyRead),
    base = '/api/indonesia-shipping/' + (onlyRead ? 'huadeng' : 'huaxing') + '/app'
  const meta = document.createElement('meta')
  meta.name = 'nexus-shipping-base'
  meta.content = base + '/'
  document.head.append(meta)
  api.defaults.adapter = async (config) => {
    const u = new URL(config.url!, 'http://local.invalid')
    for (const [k, v] of Object.entries(config.params || {})) u.searchParams.set(k, String(v))
    const result = gate.request(config.method!.toUpperCase(), u, config.data ? JSON.parse(config.data) : null)
    const resp = { ...result, config, statusText: String(result.status) }
    if (result.status >= 400)
      throw new AxiosError('fixture ' + result.status, 'ERR_BAD_RESPONSE', config, {}, resp)
    return resp
  }
  const auth = createShippingAuth(),
    router = createShippingRouter(auth, createMemoryHistory(base))
  await router.push('/shipments')
  const view = mount(App, { attachTo: document.body, props: { auth }, global: { plugins: [router] } })
  dispose = () => {
    view.unmount()
    auth.dispose()
  }
  await flushPromises()
  return { gate, view, router }
}
const dialogs = () => Array.from(document.querySelectorAll<HTMLElement>('[role=dialog]'))
const dialog = () => dialogs().at(-1)!
const buttons = (label: string, root: ParentNode = document) =>
  Array.from(root.querySelectorAll<HTMLButtonElement>('button')).filter(
    (b) => b.textContent?.trim() === label || b.getAttribute('aria-label') === label,
  )
async function click(label: string, root: ParentNode = document) {
  const b = buttons(label, root)[0]
  expect(b, label).toBeTruthy()
  b.click()
  await flushPromises()
}
async function open(readonly = false) {
  const ctx = await start(readonly)
  await click(readonly ? '查看' : '编辑')
  await flushPromises()
  return ctx
}
const cell = (r: number, c: number) =>
  document.querySelector<HTMLElement>('[data-sheet-row="' + r + '"][data-sheet-col="' + c + '"]')!
async function input(el: HTMLInputElement, value: string) {
  el.value = value
  el.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
}
async function event(el: Element, type: string, props: Record<string, unknown>) {
  const e = new Event(type, { bubbles: true, cancelable: true })
  Object.assign(e, props)
  el.dispatchEvent(e)
  await flushPromises()
  return e
}
it('挂载走货目录，以真实四票聚合状态和客户，搜索及刷新无写入', async () => {
  const { view, gate } = await start()
  expect(view.get('h1').text()).toBe('走货明细')
  expect(view.get('.dispatch-count').text()).toContain('4')
  expect(view.findAll('.dispatch-labels b').map((e) => e.text())).toEqual(['1', '1', '1', '1'])
  await click('RRM (2)')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await input(view.get('input[type=search]').element as HTMLInputElement, 'SLOW')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await click('刷新')
  expect(gate.calls.every((c) => c.method === 'GET')).toBe(true)
})
it('大抽屉七项真实汇总、48 列与虚拟行，窄屏取消冻结并能调整列宽与同步横滚', async () => {
  const { gate } = await open()
  expect(dialog().querySelectorAll('.ship-totals dd')).toHaveLength(7)
  expect(dialog().querySelector('.ship-totals dd')!.textContent).toContain('68')
  expect(dialog().querySelectorAll('.sheet-head [role=columnheader]')).toHaveLength(49)
  expect(cell(0, 42).getAttribute('aria-label')).toBe('物料编码')
  expect(cell(0, 30).getAttribute('aria-readonly')).toBe('true')
  expect(cell(0, 47).getAttribute('aria-label')).toBe('操作')
  expect(cell(0, 47).querySelector('button[aria-label="删除明细行"]')).not.toBeNull()
  const fill = buttons('向下填充选区', dialog())[0]
  expect(fill.disabled).toBe(true)
  expect(dialog().querySelector('.sheet-head [role=columnheader]:last-child [role=separator]')).toBeNull()
  cell(0, 21).click()
  await flushPromises()
  expect(fill.disabled).toBe(false)
  const v = dialog().querySelectorAll('.sheet-row').length
  expect(v).toBeGreaterThan(0)
  expect(v).toBeLessThan(68)
  expect(cell(0, 4).style.position).toBe('sticky')
  const body = dialog().querySelector<HTMLElement>('.shipment-viewport')!
  Object.defineProperties(body, { scrollWidth: { value: 4800 }, clientWidth: { value: 390 } })
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 })
  window.dispatchEvent(new Event('resize'))
  await flushPromises()
  expect(cell(0, 4).style.position).not.toBe('sticky')
  const h = dialog().querySelector<HTMLElement>('[aria-label="调整第 5 列宽"]')!
  const before = parseInt(cell(0, 4).style.width)
  await event(h, 'pointerdown', { clientX: 220 })
  await event(document.body, 'pointermove', { clientX: 252 })
  window.dispatchEvent(new Event('pointerup'))
  expect(parseInt(cell(0, 4).style.width)).toBe(before + 32)
  const rail = dialog().querySelector<HTMLElement>('.shipment-sheet-top-scroll')!
  rail.scrollLeft = 412
  rail.dispatchEvent(new Event('scroll'))
  await vi.waitFor(() => expect(body.scrollLeft).toBe(412))
  // jsdom does not fire the native scroll event after the programmatic viewport write.
  body.dispatchEvent(new Event('scroll'))
  body.scrollLeft = 218
  body.dispatchEvent(new Event('scroll'))
  await vi.waitFor(() => expect(rail.scrollLeft).toBe(218))
  expect(gate.calls.every((c) => c.method === 'GET')).toBe(true)
})
it('新增、撤销、重做和再次撤销恢复最初的干净状态', async () => {
  await open()
  const dirtyButton = () => buttons('取消修改', dialog())[0]
  expect(dirtyButton().disabled).toBe(true)
  await click('加一行')
  expect(dirtyButton().disabled).toBe(false)
  await click('撤销')
  expect(dirtyButton().disabled).toBe(true)
  await event(cell(0, 21), 'keydown', { key: 'y', ctrlKey: true })
  expect(dirtyButton().disabled).toBe(false)
  await click('撤销')
  await event(cell(0, 21), 'keydown', { key: 'Z', ctrlKey: true, shiftKey: true })
  expect(dirtyButton().disabled).toBe(false)
  await click('撤销')
  expect(dirtyButton().disabled).toBe(true)
  await click('关闭')
  expect(document.querySelector('[role=dialog]')).toBeNull()
})

it('电子表编辑与拖拽、区域粘贴复制和清空可逐步撤销，草稿拦截离开', async () => {
  const { router, gate } = await open()
  const original = cell(0, 21).textContent!.trim()
  cell(0, 21).click()
  await flushPromises()
  const editor = cell(0, 21).querySelector('input')!
  await input(editor, 'TEST-EDIT')
  editor.dispatchEvent(new Event('blur'))
  await flushPromises()
  expect(navigationState().dirty).toBe(true)
  await event(cell(1, 21), 'drop', {
    dataTransfer: { getData: () => JSON.stringify({ row: 0, field: 'contract_no' }) },
  })
  expect(cell(1, 21).textContent).toContain('TEST-EDIT')
  await event(cell(0, 21), 'paste', { clipboardData: { getData: () => 'ONE\nTWO' } })
  expect(cell(1, 21).textContent).toContain('TWO')
  cell(0, 21).click()
  await flushPromises()
  cell(1, 21).dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true }))
  await flushPromises()
  const copy = vi.fn()
  await event(cell(1, 21), 'copy', { clipboardData: { setData: copy } })
  expect(copy).toHaveBeenCalledWith('text/plain', 'ONE\nTWO')
  await click('清空选区')
  expect(cell(1, 21).textContent?.trim()).toBe('')
  await click('撤销')
  expect(cell(1, 21).textContent).toContain('TWO')
  await event(cell(0, 21), 'keydown', { key: 'z', ctrlKey: true })
  expect(cell(1, 21).textContent).toContain('TEST-EDIT')
  await click('撤销')
  await click('撤销')
  expect(cell(0, 21).querySelector('input')?.value ?? cell(0, 21).textContent?.trim()).toBe(original)
  await click('加一行')
  const leaving = router.push('/customers')
  await flushPromises()
  expect(document.querySelector('[role=alertdialog]')).toBeTruthy()
  await click('继续留在工作区')
  await leaving
  expect(router.currentRoute.value.path).toBe('/shipments')
  expect(gate.calls.every((c) => c.method === 'GET')).toBe(true)
})
it('合并箱数只计一次，核对报告分级且不禁止导出', async () => {
  await open()
  const before = Number(
    dialog()
      .querySelectorAll('.ship-totals dd')[4]
      .textContent!.replace(/[^\d.]/g, ''),
  )
  for (let i = 1; i <= 2; i++) {
    const b = dialog().querySelector<HTMLInputElement>('[aria-label="选择第 ' + i + ' 行"]')!
    b.click()
    await flushPromises()
  }
  await click('合并箱数')
  expect(dialog().textContent).toContain('仅计算一次')
  await click('确认', dialog())
  expect(
    Number(
      dialog()
        .querySelectorAll('.ship-totals dd')[4]
        .textContent!.replace(/[^\d.]/g, ''),
    ),
  ).toBe(before - 2)
  await click('运行核对')
  expect(dialog().textContent).toContain('核对')
  expect(dialog().textContent).toContain('警告')
  expect(buttons('导出报关明细')[0].disabled).toBe(false)
})
it('同物料多批次关联需逐行分配并确认导入资料，保存保留两个来源', async () => {
  const { gate } = await open()
  await click('关联出库', cell(0, 1))
  const picker = dialog()
  const checks = picker.querySelectorAll<HTMLInputElement>('tbody input[type=checkbox]')
  expect(checks).toHaveLength(2)
  checks[0].click()
  await flushPromises()
  checks[1].click()
  await flushPromises()
  expect(buttons('确认物料并关联', picker)[0].disabled).toBe(true)
  picker
    .querySelectorAll<HTMLInputElement>('input[type=checkbox]')
    .item(picker.querySelectorAll('input[type=checkbox]').length - 1)
    .click()
  await flushPromises()
  await click('确认物料并关联', picker)
  expect(dialog().querySelector('.shipment-sheet')).toBeTruthy()
  await click('保存')
  const saved = gate.calls.find((c) => c.method === 'PUT' && c.path === '/shipments/11')
  expect(saved).toBeTruthy()
  expect(saved!.body.items.filter((x: any) => x.outbound_id).map((x: any) => [x.outbound_id, x.qty])).toEqual([
    [101, 60],
    [102, 40],
  ])
})
it('只读可查看和核对，禁止所有编辑，工作簿生成期间失效不会下载', async () => {
  const { gate } = await open(true)
  expect(buttons('新建走货')).toHaveLength(0)
  expect(dialog().querySelector('fieldset')!.disabled).toBe(true)
  expect(buttons('保存')).toHaveLength(0)
  expect(dialog().querySelector('.shipment-fill-handle')).toBeNull()
  const headers = [...dialog().querySelectorAll<HTMLElement>('.sheet-head [role=columnheader]')]
  expect(headers).toHaveLength(47)
  expect(headers.at(-1)?.textContent?.trim()).toBe('单个净重')
  expect(dialog().querySelector('[role=grid]')?.getAttribute('aria-colcount')).toBe('47')
  expect(dialog().querySelector('[data-sheet-col="47"]')).toBeNull()
  expect(dialog().querySelector<HTMLElement>('.shipment-sheet-top-scroll > div')?.style.width).toBe(
    headers.reduce((width, col) => width + parseFloat(col.style.width), 0) + 'px',
  )
  await event(cell(0, 45), 'keydown', { key: 'ArrowRight' })
  expect(cell(0, 46).getAttribute('aria-selected')).toBe('true')
  await event(cell(0, 46), 'keydown', { key: 'ArrowRight' })
  expect(cell(0, 46).getAttribute('aria-selected')).toBe('true')
  expect(buttons('合并箱数')).toHaveLength(0)
  await event(cell(0, 21), 'paste', { clipboardData: { getData: () => 'ILLEGAL\nCHANGE' } })
  expect(cell(0, 21).textContent).not.toContain('ILLEGAL')
  await click('运行核对')
  await click('关闭', dialog())
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) })),
  )
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const built = vi.spyOn(exporter, 'buildCustomsWorkbook').mockImplementation(async () => {
    saveSession(null)
    return new Blob()
  })
  const prior = gate.calls.filter((x) => x.path === '/session').length
  await click('导出报关明细')
  expect(built).toHaveBeenCalledOnce()
  expect(gate.calls.filter((x) => x.path === '/session').length).toBeGreaterThan(prior)
  expect(download).not.toHaveBeenCalled()
  expect(gate.calls.every((c) => c.method === 'GET')).toBe(true)
})
it('详情失败提供重读，写入和导出持续被阻断', async () => {
  const { gate } = await start()
  buttons('编辑')[1].click()
  await flushPromises()
  expect(dialog().querySelector('[role=alert]')?.textContent).toContain('重新加载')
  expect(buttons('保存', dialog())[0].disabled).toBe(true)
  expect(buttons('导出报关明细', dialog())[0].disabled).toBe(true)
  expect(dialog().querySelector('.shipment-sheet')).toBeNull()
  await click('重新加载')
  expect(gate.calls.filter((c) => c.path === '/shipments/12')).toHaveLength(2)
})

it.each([
  [0, 'rri'],
  [3, 'rrm'],
] as const)('只读会话可从第 %i 票生成 %s 报关工作簿，下载前再次核验身份', async (index, customer) => {
  const { gate } = await start(true)
  buttons('查看')[index].click()
  await flushPromises()
  const fetched: string[] = [],
    blobs: Blob[] = [],
    released: string[] = []
  const fileUrl = 'blob:local-stage-four'
  class DownloadURL extends URL {
    static createObjectURL(b: Blob) {
      blobs.push(b)
      return fileUrl
    }
    static revokeObjectURL(u: string) {
      released.push(u)
    }
  }
  vi.stubGlobal('URL', DownloadURL)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const file = url.split('/').pop()!
      expect(['template-customs-' + customer + '.xlsx', 'template-customs.xlsx']).toContain(file)
      fetched.push(file)
      const buffer = Uint8Array.from(readFileSync(resolve(process.cwd(), 'public', file))).buffer
      return { ok: true, arrayBuffer: async () => buffer }
    }),
  )
  const errors = vi.spyOn(toast, 'error')
  const downloads: string[] = []
  const prior = gate.calls.filter((x) => x.path === '/session').length
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push(this.download)
  })
  await click('导出报关明细')
  await vi.waitFor(() => expect(downloads.length + errors.mock.calls.length).toBeGreaterThan(0), {
    timeout: 40000,
  })
  expect(errors.mock.calls).toEqual([])
  expect(downloads).toHaveLength(1)
  expect(downloads[0]).toMatch(/\.xlsx$/i)
  expect(blobs[0].size).toBeGreaterThan(10000)
  expect(fetched.sort()).toEqual(['template-customs-' + customer + '.xlsx', 'template-customs.xlsx'].sort())
  expect(gate.calls.filter((x) => x.path === '/session').length - prior).toBeGreaterThanOrEqual(2)
  expect(gate.calls.every((x) => x.method === 'GET')).toBe(true)
  await vi.waitFor(() => expect(released).toEqual([fileUrl]), { timeout: 2500 })
})

it.each(['导航格', '横向滚动条'])('%s 上的 Escape 关闭未修改的走货单，焦点回到原编辑按钮', async (target) => {
  const { gate } = await start()
  const trigger = buttons('编辑')[0]
  trigger.focus()
  await click('编辑')
  const amount = dialog().querySelector<HTMLElement>('[role="gridcell"][aria-label="采购金额"]')!
  amount.click()
  await flushPromises()
  expect(amount.dataset.sheetMode).toBe('navigate')
  const from = target === '导航格' ? amount : dialog().querySelector<HTMLElement>('.shipment-sheet-top-scroll')!
  from.focus()
  from.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
  await vi.waitFor(() => {
    expect(dialogs()).toHaveLength(0)
    expect(document.activeElement).toBe(trigger)
  })
  expect(gate.calls.every((request) => request.method === 'GET')).toBe(true)
})

it('组合录入保持原输入框，Escape 返回导航，方向键、Tab 和 Enter 连续定位', async () => {
  await open()
  const at = cell(0, 21)
  at.click()
  await flushPromises()
  const el = at.querySelector('input')!
  expect(document.activeElement).toBe(el)
  expect(at.dataset.sheetMode).toBe('navigate')
  await event(el, 'compositionstart', {})
  expect(at.dataset.sheetMode).toBe('edit')
  await event(el, 'keydown', { key: 'Escape', isComposing: true, keyCode: 229 })
  expect(dialog().contains(el)).toBe(true)
  expect(at.dataset.sheetMode).toBe('edit')
  el.value = '箱号甲'
  await event(el, 'keydown', { key: 'Process', isComposing: true, keyCode: 229 })
  expect(at.querySelector('input')).toBe(el)
  await event(el, 'compositionend', {})
  await event(el, 'keydown', { key: 'Escape' })
  expect(at.dataset.sheetMode).toBe('navigate')
  await event(el, 'keydown', { key: 'ArrowRight' })
  expect(cell(0, 22).classList.contains('sheet-active')).toBe(true)
  await event(document.activeElement!, 'keydown', { key: 'Tab' })
  expect(cell(0, 23).dataset.sheetMode).toBe('edit')
  await event(document.activeElement!, 'keydown', { key: 'Enter' })
  expect(cell(1, 23).dataset.sheetMode).toBe('edit')
  expect(at.textContent).toContain('箱号甲')
})
