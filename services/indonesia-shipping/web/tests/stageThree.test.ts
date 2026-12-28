// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory } from 'vue-router'
import { AxiosError } from 'axios'
import { api } from '../src/api/client'
import { createShippingAuth } from '../src/auth/useAuth'
import { saveSession } from '../src/auth/permissions'
import { navigationState } from '../src/auth/navigationState'
import { createShippingRouter } from '../src/router'
import { MATERIAL_ALERT_REFRESH } from '../src/utils/materialAlertRefresh'
import { printContractSheet } from '../src/features/purchase/printContract'
import * as XLSX from 'xlsx'
import App from '../src/App.vue'
import { orderGateway } from './fixtures/orderGateway'
const adapter = api.defaults.adapter
let dispose: (() => void) | undefined
beforeEach(() =>
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })),
)
afterEach(() => {
  dispose?.()
  dispose = undefined
  saveSession(null)
  document.head.querySelector('meta[name=nexus-shipping-base]')?.remove()
  document.body.replaceChildren()
  api.defaults.adapter = adapter
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function start(path: string, readonly = false) {
  const gateway = orderGateway(readonly),
    base = '/api/indonesia-shipping/' + (readonly ? 'huadeng' : 'huaxing') + '/app'
  const meta = document.createElement('meta')
  meta.name = 'nexus-shipping-base'
  meta.content = base + '/'
  document.head.append(meta)
  let hold: { path: string; promise: Promise<void> } | undefined
  api.defaults.adapter = async (config) => {
    const url = new URL(config.url!, 'http://fixture.invalid')
    for (const [key, value] of Object.entries(config.params || {}))
      if (value !== undefined) url.searchParams.set(key, String(value))
    const headers = Object.fromEntries(
      Object.entries(config.headers.toJSON()).map(([k, v]) => [k.toLowerCase(), String(v)]),
    )
    const result = gateway.request(
      config.method!.toUpperCase(),
      url,
      config.data ? JSON.parse(config.data) : null,
      headers,
    )
    if (hold?.path === url.pathname) await hold.promise
    const response = { ...result, config, statusText: String(result.status) }
    if (result.status >= 400)
      throw new AxiosError('fixture ' + result.status, 'ERR_BAD_RESPONSE', config, {}, response)
    return response
  }
  const auth = createShippingAuth(),
    router = createShippingRouter(auth, createMemoryHistory(base))
  await router.push(path)
  const view = mount(App, { attachTo: document.body, props: { auth }, global: { plugins: [router] } })
  dispose = () => {
    view.unmount()
    auth.dispose()
  }
  await flushPromises()
  return {
    ...gateway,
    view,
    router,
    write: () => gateway.calls.filter((r) => r.method !== 'GET'),
    hold: (path: string) => {
      let resolve!: () => void
      hold = { path, promise: new Promise((done) => (resolve = done)) }
      return () => {
        hold = undefined
        resolve()
      }
    },
  }
}
const dialog = () => [...document.querySelectorAll<HTMLElement>('[role=dialog]')].at(-1)!
function button(label: string, root: ParentNode = document) {
  const b = [...root.querySelectorAll<HTMLButtonElement>('button')].find(
    (n) => n.textContent?.trim() === label || n.getAttribute('aria-label') === label,
  )
  expect(b, '按钮 ' + label).toBeTruthy()
  return b!
}
async function click(label: string, root: ParentNode = document) {
  const b = button(label, root)
  b.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))
  b.click()
  await flushPromises()
}
describe('订单与走货 Vue 工作台', () => {
  it.each([
    ['/schedules', '排期', 'W48'],
    ['/purchase', '采购订单', 'IRRIHS0405'],
    ['/molding-pos', '生产单', 'MP-01'],
    ['/material-alerts', '物料追踪', 'FIX/430/12'],
    ['/outbound', '出库', 'IRRIHS0405'],
  ])('实际挂载 %s 并显示服务记录', async (path, title, value) => {
    const ctx = await start(path)
    expect(ctx.view.get('h1').text()).toBe(title)
    expect(ctx.view.get('.orders-page').text()).toContain(value)
    expect(ctx.view.find('#migration-heading').exists()).toBe(false)
    expect(ctx.write()).toEqual([])
  })
  it('只读用户可查看采购明细，不能新建、进收货编辑或登记供应商复期', async () => {
    const ctx = await start('/purchase', true)
    await click('新建 PO')
    expect(dialog()).toBeUndefined()
    await click('展开明细 4')
    await click('单项入库')
    expect(dialog()).toBeUndefined()
    expect(ctx.view.get('input[aria-label="供应商复期 纸盒"]').attributes('disabled')).toBeDefined()
    expect(ctx.write()).toEqual([])
  })
  it('复期按行合并重复事件并保持等待直至刷新完成', async () => {
    const ctx = await start('/purchase')
    await click('展开明细 4')
    const el = ctx.view.get<HTMLInputElement>('input[aria-label="供应商复期 纸盒"]').element
    const release = ctx.hold('/purchase/items')
    el.value = '2027-01-12'
    el.dispatchEvent(new Event('change', { bubbles: true }))
    el.dispatchEvent(new Event('change', { bubbles: true }))
    await flushPromises()
    expect(ctx.write().map((r) => [r.path, r.body.expected_date, r.body.reply_date])).toEqual([
      ['/purchase/items/11/supplier-reply', null, '2027-01-12'],
    ])
    expect(navigationState().pending).toBe(true)
    release()
    await flushPromises()
    expect(navigationState().pending).toBe(false)
    expect(ctx.view.get<HTMLInputElement>('input[aria-label="供应商复期 纸盒"]').element.value).toBe('2027-01-12')
  })
  it('新生产单默认本厂，草稿拦截路由，409 后按服务器版本重读', async () => {
    const ctx = await start('/molding-pos')
    await click('手动新增')
    expect([...dialog().querySelectorAll('select')].some((el) => el.value === '华兴')).toBe(true)
    expect(navigationState().dirty).toBe(true)
    const moving = ctx.router.push('/outbound')
    await flushPromises()
    await click('继续留在工作区')
    await moving
    expect(ctx.router.currentRoute.value.path).toBe('/molding-pos')
    await click('关闭', dialog())
    ctx.state.conflict = true
    await click('保存全部')
    const req = ctx.calls.filter((c) => c.path === '/molding-pos/blob')
    expect(req.map((r) => r.method)).toEqual(['GET', 'PUT', 'GET'])
    expect(req[1].headers['x-expected-version']).toBe('3')
    expect(navigationState().dirty).toBe(false)
    expect(ctx.view.text()).toContain('旧车间')
  })
  it('累计追踪保留调整基准，保存后同步侧栏，历史版本禁用调整', async () => {
    const ctx = await start('/material-alerts'),
      updated = vi.fn()
    window.addEventListener(MATERIAL_ALERT_REFRESH, updated)
    try {
      expect(ctx.view.findAll('.risk-kpi').map((card) => card.get('strong').text())).toEqual(['1', '0', '0', '0'])
      await click('查看 FIX/430/12 纸盒 对应订单')
      expect(dialog().textContent).toContain('晚 2 天')
      expect(dialog().textContent).toContain('合计')
      await click('调整追踪', dialog())
      const box = new DOMWrapper(dialog())
      await box.findAll('input[type=number]')[2].setValue('75')
      await box.get('textarea').setValue('实物复核')
      await click('保存追踪调整', dialog())
      expect(ctx.write()[0]).toMatchObject({
        path: '/material-alerts/adjustment',
        body: {
          order_key: 'k-order',
          received_qty: 75,
          expected_version: 3,
          expected_revision_id: 8,
          expected_source_received: 60,
          expected_source_outbound: 50,
          note: '实物复核',
          reset: false,
        },
      })
      expect(updated).toHaveBeenCalled()
      expect(ctx.view.find('.nav-count').exists()).toBe(false)
      await click('关闭', dialog())
      await ctx.view.get('select[aria-label="追踪排期范围"]').setValue('8')
      await flushPromises()
      await click('全部 1')
      await click('查看 FIX/430/12 纸盒 对应订单')
      expect(button('调整追踪', dialog()).disabled).toBe(true)
      expect(ctx.calls.some((c) => c.path === '/material-alerts' && c.query.revisionId === '8')).toBe(true)
    } finally {
      window.removeEventListener(MATERIAL_ALERT_REFRESH, updated)
    }
  })
  it('按原出库数量回加上限，保存后批量出库只发正数行', async () => {
    const ctx = await start('/outbound')
    await click('出库明细记录')
    await click('编辑')
    let qty = new DOMWrapper(dialog()).get<HTMLInputElement>('input[type=number]')
    expect(qty.attributes('max')).toBe('60')
    await qty.setValue('55')
    expect(qty.attributes('max')).toBe('60')
    await click('确认', dialog())
    expect(ctx.write()[0]).toMatchObject({
      method: 'PUT',
      path: '/outbound/6',
      body: { po_item_id: 11, qty: 55 },
    })
    await click('按订单统一出库')
    await click('统一出库')
    qty = new DOMWrapper(dialog()).get('input[type=number]')
    expect(qty.attributes('max')).toBe('5')
    await qty.setValue('3')
    await click('确认本次统一出库', dialog())
    expect(ctx.write()[1]).toMatchObject({
      method: 'POST',
      path: '/outbound/bulk',
      body: { po_id: 4, items: [{ po_item_id: 11, qty: 3 }] },
    })
  })
  it('排期详情不把独立车缝单计入已排生产，目录不提供删除周次', async () => {
    const ctx = await start('/schedules')
    await click('查看明细 + 差异')
    expect(dialog().textContent).toContain('已排生产 0')
    await click('关闭', dialog())
    expect([...document.querySelectorAll('button')].some((b) => b.textContent?.includes('删除周次'))).toBe(false)
    expect(ctx.write()).toEqual([])
    expect(ctx.view.text()).toContain('W48')
  })
  it('自定义编号打印合同要求确认主体，取消后保留草稿且不写入采购单', async () => {
    const ctx = await start('/purchase')
    await click('编辑订单')
    await click('保持采购单原值', dialog())
    await new DOMWrapper(dialog()).get('input[name="po_no"]').setValue('2026-1234')
    await click('打印采购合同', dialog())
    await vi.waitFor(() => expect(dialog().textContent).toContain('采购单 2026-1234 无法识别买方'))
    await click('确认主体', dialog())
    expect(dialog().querySelector('[aria-label="下单主体"]')).toBeTruthy()
    await click('取消', dialog())
    expect(dialog().querySelector<HTMLInputElement>('input[name="po_no"]')?.value).toBe('2026-1234')
    expect(document.querySelector('iframe')).toBeNull()
    expect(ctx.write()).toEqual([])
  })
  it('合同打印保留 A:J 与合并区域并在输出时复核会话', async () => {
    const sheet = XLSX.utils.aoa_to_sheet([
      Array.from({ length: 10 }, (_, i) => '字段' + (i + 1)),
      ['采购说明'],
      ['', '', '', '', '大写', '人民币', -10.5],
    ])
    sheet['!merges'] = [{ s: { r: 1, c: 0 }, e: { r: 1, c: 9 } }]
    await printContractSheet(sheet, async () => false)
    expect(document.querySelector('iframe')).toBeNull()
    const print = vi.fn()
    await printContractSheet(sheet, async () => {
      const frame = document.querySelector('iframe')!
      const doc = frame.contentDocument!
      expect(doc.querySelectorAll('col')).toHaveLength(10)
      expect(doc.querySelectorAll('tr')[0].cells[9].textContent).toBe('字段10')
      expect(doc.querySelectorAll('tr')[1].cells[0].colSpan).toBe(10)
      expect(doc.querySelectorAll('tr')[2].cells[6].textContent).toBe('负壹拾元伍角整')
      expect(doc.querySelector('style')!.textContent).toMatch(/@page\{size:A4 landscape/)
      frame.contentWindow!.print = print
      frame.contentWindow!.focus = vi.fn()
      return true
    })
    expect(print).toHaveBeenCalledOnce()
    document.querySelector('iframe')!.contentWindow!.dispatchEvent(new Event('afterprint'))
    expect(document.querySelector('iframe')).toBeNull()
  })
  it('批量选料先确认主体，再核对车间，返回选料不提交也不丢失草稿', async () => {
    const ctx = await start('/purchase')
    await click('新建 PO')
    await new DOMWrapper(dialog()).get('input[name="notes"]').setValue('未保存草稿')
    await click('从物料库选择', dialog())
    const picker = new DOMWrapper(dialog())
    await picker.get('input[list]').setValue('FIX/430/12')
    await picker.get('input[list]').trigger('change')
    await flushPromises()
    await picker.get('[aria-label="选择本页物料"]').setValue(true)
    await picker.get('[aria-label="订单量 纸盒"]').setValue('10')
    await click('批量下单', dialog())
    await new DOMWrapper(dialog()).get('[aria-label="下单主体"]').setValue('HD_GLOBAL')
    await click('下一步', dialog())
    expect(dialog().textContent).toContain('确认批量下单')
    expect(dialog().querySelector('[aria-label="批量下单车间代号"]')).toBeTruthy()
    await click('返回勾选', dialog())
    expect(dialog().textContent).toContain('纸盒')
    expect(ctx.write()).toEqual([])
  })
  it('从物料库选择真实行加入草稿，并用采购拖动手柄向下填充', async () => {
    const ctx = await start('/purchase')
    await click('新建 PO')
    await click('从物料库选择', dialog())
    let box = new DOMWrapper(dialog())
    await box.get('input[list]').setValue('FIX/430/12')
    await box.get('input[list]').trigger('change')
    await flushPromises()
    expect(box.text()).toContain('纸盒')
    await box.get('[aria-label="选择本页物料"]').setValue(true)
    await box.get('[aria-label="订单量 纸盒"]').setValue('10')
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue('HS')
    await click('加入当前采购单', dialog())
    expect(dialog().textContent).toContain('选择下单主体')
    await click('下一步', dialog())
    expect(prompt).not.toHaveBeenCalled()
    await click('返回选料', dialog())
    expect(dialog().textContent).toContain('纸盒')
    await click('加入当前采购单', dialog())
    await new DOMWrapper(dialog()).get('[aria-label="下单主体"]').setValue('HD_INDUSTRY')
    await click('下一步', dialog())
    expect(prompt).toHaveBeenCalledTimes(1)
    expect(dialog().querySelector<HTMLInputElement>('input[name="po_no"]')?.value).toBe('IRRIHS0406')
    expect(dialog().textContent).toContain('新建采购订单') // Draft remains in the purchase editor.
    await click('加一行', dialog())
    box = new DOMWrapper(dialog())
    const rows = box.findAll('.purchase-fillable-cell').filter((cell) => cell.find('input').exists())
    expect(rows.length).toBeGreaterThan(1)
    const allRows = Array.from(dialog().querySelectorAll('tr')).filter((tr) =>
      tr.querySelector('.purchase-fillable-cell'),
    )
    const first = allRows[0].querySelector('.purchase-fillable-cell')!,
      second = allRows[1].querySelector('.purchase-fillable-cell')!
    await new DOMWrapper(first.querySelector('input')!).setValue('SYN/FILLED')
    const payload = new Map<string, string>(),
      transfer = {
        effectAllowed: '',
        types: ['application/x-purchase-fill'],
        setData: (k: string, v: string) => payload.set(k, v),
        getData: (k: string) => payload.get(k),
      }
    function drag(el: Element, type: string) {
      const e = new Event(type, { bubbles: true, cancelable: true })
      Object.defineProperty(e, 'dataTransfer', { value: transfer })
      el.dispatchEvent(e)
    }
    drag(first.querySelector('.purchase-fill-handle')!, 'dragstart')
    expect(payload.get('application/x-purchase-fill')).toBeDefined()
    drag(second, 'dragover')
    drag(second, 'drop')
    await flushPromises()
    expect(second.querySelector('input')!.value).toBe('SYN/FILLED')
    expect(ctx.write()).toEqual([])
  })
})
