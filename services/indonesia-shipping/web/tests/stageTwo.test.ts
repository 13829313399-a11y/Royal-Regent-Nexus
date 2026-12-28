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
import App from '../src/App.vue'
import MaterialImportReview from '../src/components/MaterialImportReview.vue'
import { directoryGateway } from './fixtures/directoryGateway'
const base = '/api/indonesia-shipping/huaxing/app',
  original = api.defaults.adapter
let unmount: (() => void) | undefined
beforeEach(() =>
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })),
)
afterEach(() => {
  unmount?.()
  unmount = undefined
  saveSession(null)
  document.head.querySelector('meta[name=nexus-shipping-base]')?.remove()
  document.body.innerHTML = ''
  api.defaults.adapter = original
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function workspace(path: string, readOnly = false) {
  const m = document.createElement('meta')
  m.name = 'nexus-shipping-base'
  m.content = (readOnly ? base.replace('huaxing', 'huadeng') : base) + '/'
  document.head.append(m)
  const fixture = directoryGateway(readOnly)
  api.defaults.adapter = async (config) => {
    const url = new URL(config.url!, 'http://fixture.invalid')
    for (const [k, v] of Object.entries(config.params || {})) url.searchParams.set(k, String(v))
    const h = Object.fromEntries(
      Object.entries(config.headers.toJSON()).map(([k, v]) => [k.toLowerCase(), String(v)]),
    )
    const r = fixture.request(config.method!.toUpperCase(), url, config.data ? JSON.parse(config.data) : null, h)
    const resp = { ...r, config, statusText: r.status === 200 ? 'OK' : 'Conflict' }
    if (r.status >= 400) throw new AxiosError('fixture ' + r.status, 'ERR_BAD_RESPONSE', config, {}, resp)
    return resp
  }
  const auth = createShippingAuth(),
    router = createShippingRouter(auth, createMemoryHistory(base))
  await router.push(path)
  const view = mount(App, { attachTo: document.body, props: { auth }, global: { plugins: [router] } })
  unmount = () => view.unmount()
  await flushPromises()
  return { ...fixture, router, view, writes: () => fixture.calls.filter((c) => c.method !== 'GET') }
}
const scope = () => new DOMWrapper(document.body)
const dialog = () => new DOMWrapper(document.querySelector<HTMLElement>('[role=dialog]')!)
function button(label: string, element: ParentNode = document) {
  const b = Array.from(element.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === label || b.getAttribute('aria-label') === label,
  )
  expect(b, 'button ' + label).toBeTruthy()
  return b!
}
async function click(label: string, element: ParentNode = document) {
  const target = button(label, element)
  target.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))
  target.click()
  await vi.dynamicImportSettled()
  await flushPromises()
}
async function confirm(label: string) {
  await click(label, document.querySelector('[role=alertdialog]')!)
}
function field(label: string, container: ParentNode = document) {
  const lab = Array.from(container.querySelectorAll('label')).find(
    (l) => l.firstChild?.textContent?.trim() === label,
  )
  const el =
    lab?.querySelector<HTMLInputElement>('input,select') ||
    container.querySelector<HTMLInputElement>('[aria-label="' + label + '"]')
  expect(el, 'field ' + label).toBeTruthy()
  return new DOMWrapper(el!)
}
describe('stage two directory routes', () => {
  it('loads detailed customers, filters, rejects duplicates, creates, disables, restores and deletes by name', async () => {
    const ctx = await workspace('/customers')
    expect(
      ctx.calls.some(
        (c) => c.path === '/customers' && c.query.detailed === 'true' && c.query.includeInactive === 'false',
      ),
    ).toBe(true)
    await scope().get('input[type=search]').setValue('甲')
    expect(ctx.view.findAll('tbody tr')).toHaveLength(1)
    const name = field('新增客人名称')
    await name.setValue('合成客户甲')
    await scope().get('form').trigger('submit')
    expect(ctx.writes()).toHaveLength(0)
    await name.setValue(' 新客户 ')
    expect(navigationState().dirty).toBe(true)
    await scope().get('form').trigger('submit')
    await flushPromises()
    expect(ctx.writes()[0].body).toEqual({ name: '新客户' })
    await scope().get('input[type=search]').setValue('新客户')
    await scope().get('input[role=switch]').setValue(true)
    await flushPromises()
    await click('停用')
    await confirm('停用')
    expect(ctx.view.text()).toContain('已停用')
    await click('启用')
    await click('彻底删除')
    await confirm('彻底删除')
    expect(ctx.writes().map((c) => [c.method, c.path, c.query])).toEqual([
      ['POST', '/customers', {}],
      ['DELETE', '/customers', { name: '新客户' }],
      ['POST', '/customers/restore', { name: '新客户' }],
      ['DELETE', '/customers', { name: '新客户', hard: 'true' }],
    ])
  })
  it('saves slash SKUs with new supplier data and blocks leaving a product draft', async () => {
    const ctx = await workspace('/products')
    await click('装配工具组')
    expect(dialog().text()).toContain('外购物料 (1)')
    expect(navigationState().dirty).toBe(false)
    await field('名称', dialog().element).setValue('编辑装配工具组')
    expect(navigationState().dirty).toBe(true)
    const attempt = ctx.router.push('/customers')
    await flushPromises()
    await click('继续留在工作区')
    await attempt
    expect(ctx.router.currentRoute.value.path).toBe('/products')
    await click('编辑供应商资料')
    const dialogs = document.querySelectorAll<HTMLElement>('[role=dialog]')
    const prof = dialogs[dialogs.length - 1]
    await field('对应报关公司', prof).setValue('合成报关乙')
    await click('保存本供应商档案', prof)
    expect(ctx.writes()[0].body.customs).toBe('合成报关乙')
    expect((dialog().get('input[aria-label="报关公司"]').element as HTMLInputElement).value).toBe('合成报关乙')
    await click('保存', dialog().element)
    const writes = ctx.writes()
    expect(writes.at(-2)!.body).toMatchObject({ hs_cn: '00012345', hs_id: '000234' })
    expect(writes.slice(-2).map((c) => [c.path, c.query.code])).toEqual([
      ['/products/by-code', 'TEST/200/300'],
      ['/materials/bulk/by-code', 'TEST/200/300'],
    ])
    expect(writes.at(-1)!.body.materials[0]).toMatchObject({
      id: 41,
      supplier: '海岬五金',
      customsCompany: '合成报关乙',
      unitKg: 'SET',
      netPerPc: 0.125,
    })
    await click('全屏')
    expect(dialog().attributes('data-full')).toBe('true')
    await click('关闭', dialog().element)
    expect(navigationState().dirty).toBe(false)
  })
  it('protects the drawer header and fields in a read-only factory', async () => {
    const ctx = await workspace('/products', true)
    await click('装配工具组')
    const save = button('保存', dialog().element)
    expect(save.disabled).toBe(true)
    expect(save.closest('[data-business-actions]')).toBeTruthy()
    expect(field('编码', dialog().element).element.matches(':disabled')).toBe(true)
    save.click()
    await flushPromises()
    expect(ctx.writes()).toHaveLength(0)
    expect(navigationState().dirty).toBe(false)
  })
  it('filters tools and saves a complete revisioned DTO, keeping zero as a price and confirming HS candidates', async () => {
    const ctx = await workspace('/tool-materials')
    await scope().get('input[type=search]').setValue('扳手')
    expect(ctx.view.findAll('tbody tr')).toHaveLength(1)
    await click('编辑')
    await field('采购单价', dialog().element).setValue('0')
    await field('供应商', dialog().element).setValue('远帆包装')
    await click('保存', dialog().element)
    expect(ctx.writes()[0]).toMatchObject({
      method: 'PUT',
      path: '/materials/tools',
      body: [
        {
          id: 12,
          revision: 3,
          supplier: '远帆包装',
          purchase_price: 0,
          purchase_currency: 'CNY',
          tool_kind: '工具',
          qty_per_carton: 0,
        },
      ],
    })
    expect(ctx.writes()[1].body.entries).toEqual([{ supplier: '远帆包装', customs: '' }])
    await click('HS 自动匹配')
    expect(dialog().text()).toContain('820410')
    await click('确认填入并保存')
    expect(ctx.writes().at(-2)!.body[0]).toMatchObject({ id: 12, hs_cn: '8204', hs_id: '820410' })
  })
  it('creates, edits and deletes supplier archives and shows the 409 usage report', async () => {
    const ctx = await workspace('/supplier-summary')
    await click('新增供应商')
    await field('公司中文名称', dialog().element).setValue('合成新供应商')
    await field('对应报关公司', dialog().element).setValue('合成报关丙')
    await click('保存', dialog().element)
    expect(ctx.writes()[0]).toMatchObject({
      path: '/dictionaries/suppliers',
      body: { full: '合成新供应商', keyword: '合成新供应商', customs: '合成报关丙' },
    })
    const search = scope().get('input[type=search]')
    await search.setValue('合成新供应商')
    await click('编辑')
    await field('联系人', dialog().element).setValue('合成经办员')
    await click('保存', dialog().element)
    expect(ctx.writes()[1]).toMatchObject({
      method: 'PUT',
      path: '/dictionaries/suppliers/9',
      body: { contact: '合成经办员' },
    })
    await click('删除')
    await confirm('删除')
    expect(ctx.writes()[2].method).toBe('DELETE')
    await search.setValue('海岬')
    await click('删除')
    await confirm('删除')
    expect(dialog().text()).toContain('共被 1 条资料占用')
    expect(dialog().text()).toContain('TEST/200/300')
  })
  it('keeps clearing all quotes behind a separate confirmation and leaves rows untouched on cancel', async () => {
    const ctx = await workspace('/quotes')
    const count = scope().findAll('tbody tr').length
    expect(count).toBeGreaterThan(0)
    await click('清空全部')
    const confirmBox = document.querySelector('[role=alertdialog]')!
    expect(confirmBox.textContent).toContain('清空全部报价')
    await click('取消', confirmBox)
    expect(scope().findAll('tbody tr')).toHaveLength(count)
    expect(ctx.writes()).toHaveLength(0)
  })
  it('fills only visible quotes, uses returned blob versions, and reloads on a real 409', async () => {
    const ctx = await workspace('/quotes')
    await scope().get('input[type=search]').setValue('扳手')
    const edits = scope().findAll('input[aria-label="单价"]')
    expect(edits).toHaveLength(2)
    await edits[0].setValue('8.7654')
    const source = edits[0].element.closest('.quote-fillable-cell')!,
      target = edits[1].element.closest('.quote-fillable-cell')!
    const data: Record<string, string> = {}
    const transfer = {
      types: ['application/x-quote-fill'],
      setData: (k: string, v: string) => {
        data[k] = v
      },
      getData: (k: string) => data[k],
    }
    await new DOMWrapper(source.querySelector('.quote-fill-handle')!).trigger('dragstart', {
      dataTransfer: transfer,
    })
    expect(source.hasAttribute('data-dragging')).toBe(true)
    expect(JSON.parse(data['application/x-quote-fill'])).toEqual({ field: 'unitPrice', rowIndex: 0 })
    await new DOMWrapper(target).trigger('drop', { dataTransfer: transfer })
    expect(navigationState().dirty).toBe(true)
    await click('保存全部')
    expect(ctx.writes()[0].headers['x-expected-version']).toBe('v4')
    expect(ctx.writes()[0].body.map((q: { unitPrice: number }) => q.unitPrice)).toEqual([8.7654, 3, 8.7654])
    await edits[0].setValue('7')
    ctx.advanceQuoteVersion()
    await click('保存全部')
    expect(ctx.writes()[1].headers['x-expected-version']).toBe('v5')
    expect(ctx.calls.filter((c) => c.path === '/quotes/blob' && c.method === 'GET')).toHaveLength(2)
    expect(navigationState().dirty).toBe(false)
  })
  it('saves both dictionaries and only synchronizes HS after saving', async () => {
    const ctx = await workspace('/dictionaries')
    await field('中国 HS CODE').setValue('820400')
    expect(button('同步到物料/走货').disabled).toBe(true)
    await click('中英翻译字典')
    await field('英文名').setValue('Spanner')
    await click('保存全部')
    expect(ctx.writes()[0].body).toMatchObject({
      hs: [{ hsCN: '820400' }],
      translations: [{ keyword: '扳手', english: 'Spanner' }],
    })
    await click('HS 编码字典')
    await click('同步到物料/走货')
    expect(ctx.writes()[1].path).toBe('/dictionaries/hs/sync')
  })
  it('imports an Excel tool only after reviewing its category, price and currency', async () => {
    const ctx = await workspace('/tool-materials')
    const XLSX = await import('xlsx')
    const book = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(
      book,
      XLSX.utils.aoa_to_sheet([
        ['货号', '产品中文名称', '类别', '采购单价', '供应商'],
        ['TEST/1', '新扳手', '工具', 7.5, '海岬五金'],
      ]),
      '工具',
    )
    const bytes = XLSX.write(book, { type: 'array', bookType: 'xlsx' })
    const input = ctx.view.get('input[type=file]')
    Object.defineProperty(input.element, 'files', {
      value: [{ name: '合成工具.xlsx', size: bytes.byteLength, arrayBuffer: async () => bytes }],
    })
    await input.trigger('change')
    await vi.waitFor(() => expect(document.querySelector('[role=dialog]')?.textContent).toContain('新扳手'))
    expect(ctx.writes()).toHaveLength(0)
    await click('确认并保存', dialog().element)
    expect(ctx.writes()).toHaveLength(0)
    await dialog().get('select[aria-label="未注明币种统一设为"]').setValue('USD')
    await click('确认并保存', dialog().element)
    expect(ctx.writes()[0].body[0]).toMatchObject({
      name_zh: '新扳手',
      tool_kind: '工具',
      related_product_code: 'TEST/1',
      purchase_price: 7.5,
      purchase_currency: 'USD',
    })
  })
  it('shows hard-delete conflicts without removing the product and includes inactive products on request', async () => {
    const ctx = await workspace('/products')
    await scope().get('input[role=switch]').setValue(true)
    await flushPromises()
    expect(ctx.view.text()).toContain('历史样本')
    await scope().get('input[type=search]').setValue('TEST/200')
    await click('彻底删除')
    await confirm('彻底删除')
    expect(ctx.writes()[0]).toMatchObject({
      method: 'DELETE',
      path: '/products/by-code',
      query: { hard: 'true', code: 'TEST/200/300' },
    })
    expect(ctx.view.text()).toContain('装配工具组')
    expect(document.body.textContent).toContain('有单据引用')
  })
  it('reviews recommendations per incoming row and prevents duplicate overwrite targets', async () => {
    const v = mount(MaterialImportReview, {
      props: {
        rows: [{ id: 41, name_zh: '旧件' }],
        pending: [{ name_zh: '待核一' }, { name_zh: '待核二' }],
        recommended: [0, 'skip'],
      },
    })
    unmount = () => v.unmount()
    expect(v.findAll('select')[1].get('option[value="0"]').attributes('disabled')).toBeDefined()
    await v.findAll('select')[0].setValue('add')
    expect(v.emitted('change')?.at(-1)).toEqual([['add', 'skip']])
    await v
      .findAll('button')
      .find((b) => b.text() === '恢复推荐')!
      .trigger('click')
    expect(v.emitted('change')?.at(-1)).toEqual([[0, 'skip']])
  })
})
