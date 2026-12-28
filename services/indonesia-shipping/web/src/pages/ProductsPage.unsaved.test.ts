// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../api/client'
import { activeConfirm, finishConfirm } from '../components/ui/confirm'
import { navigationState } from '../auth/navigationState'
import { readEngineering, uploadEngineeringImages } from '../features/products/productImport'
import ProductsPage from './ProductsPage.vue'

vi.mock('../auth/useAuth', () => ({ useAuth: () => ({ canEdit: () => true }) }))
vi.mock('../features/products/productImport', () => ({
  readEngineering: vi.fn(), uploadEngineeringImages: vi.fn(), readMaterialWorkbook: vi.fn(),
}))

const meta = document.createElement('meta')
const product = { code: 'SYN/001', name: '样品', customer: '样本客户', materials: [], moldings: [] }
const lookup = vi.fn()
let release: () => void
beforeEach(() => {
  meta.name = 'nexus-shipping-base'
  meta.content = '/api/indonesia-shipping/huaxing/app/'
  document.head.append(meta)
  lookup.mockReset().mockResolvedValue({ status: 200, data: structuredClone(product) })
  vi.spyOn(api, 'get').mockImplementation(async url => {
    if (url.includes('by-code')) return lookup(url)
    return { data: url === '/products' ? [product] : [] }
  })
  vi.spyOn(api, 'put').mockResolvedValue({ data: {} })
  vi.mocked(readEngineering).mockResolvedValue(structuredClone(product))
})
afterEach(() => {
  release?.()
  finishConfirm(false)
  meta.remove()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

async function renderPage() {
  const view = mount(ProductsPage, { global: { stubs: {
    IndoDrawer: {
      props: ['open'],
      template: '<section v-if="open" role="dialog"><button @click="$emit(\'update:open\', false)">关闭</button><slot name="extra" /><slot /></section>',
    },
  } } })
  release = () => view.unmount()
  await flushPromises()
  const button = (label: string) => view.findAll('button').find(el => el.text() === label)!
  const click = async (label: string) => {
    await button(label).trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
  }
  async function importSheet() {
    const input = view.get('[name=product-engineering-import]')
    Object.defineProperty(input.element, 'files', { value: [new File([], 'synthetic.xls')], configurable: true })
    await input.trigger('change')
    await vi.dynamicImportSettled()
    await flushPromises()
  }
  return { view, click, button, importSheet }
}
function unloadBlocked() {
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  return event.defaultPrevented
}

it.each(['新建货号', '编辑'])('pristine %s opens and closes without a discard prompt', async action => {
  const { view, click } = await renderPage()
  await click(action)
  expect(navigationState().dirty).toBe(false)
  expect(unloadBlocked()).toBe(false)
  await click('关闭')
  expect(activeConfirm.value).toBeNull()
  expect(view.find('[role=dialog]').exists()).toBe(false)
})

it.each([['编辑', '新增模具'], ['样品', '新增物料']])('tracks nested %s changes via %s and protects drawer close and reload', async (action, change) => {
  const { view, click } = await renderPage()
  await click(action)
  await click(change)
  expect(navigationState().dirty).toBe(true)
  expect(unloadBlocked()).toBe(true)
  expect(view.text()).toContain('有未保存的修改')
  await click('关闭')
  expect(activeConfirm.value?.title).toBe('有未保存的修改')
  finishConfirm(false)
  await flushPromises()
  expect(view.find('[role=dialog]').exists()).toBe(true)
  await click('关闭')
  finishConfirm(true)
  await flushPromises()
  expect(navigationState().dirty).toBe(false)
  expect(view.find('[role=dialog]').exists()).toBe(false)
  expect(api.put).not.toHaveBeenCalled()
})

it('keeps renamed code after a failed material save and clears the draft only after a complete retry', async () => {
  const { view, click } = await renderPage()
  await click('编辑')
  await view.get('[name=product-code]').setValue('NEW/2')
  vi.mocked(api.put).mockResolvedValueOnce({data:{}}).mockRejectedValueOnce(new Error('failed'))
  await click('保存')
  expect(navigationState().dirty).toBe(true)
  lookup.mockResolvedValue({ status: 200, data: { ...product, code: 'NEW/2' } })
  await click('保存')
  expect(vi.mocked(api.put).mock.calls.map(call => call[0])).toEqual([
    '/products/by-code?code=SYN%2F001', '/materials/bulk/by-code?code=NEW%2F2',
    '/products/by-code?code=NEW%2F2', '/materials/bulk/by-code?code=NEW%2F2',
  ])
  expect(navigationState().dirty).toBe(false)
})

it('blocks duplicate updates while saving and disables save if detail refresh fails', async () => {
  const { view, click, button } = await renderPage()
  await click('编辑')
  await view.get('[name=product-name]').setValue('修改')
  let finish!: () => void
  vi.mocked(api.put).mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve({data:{}} as never) }))
  await button('保存').trigger('click')
  expect(navigationState().pending).toBe(true)
  expect(unloadBlocked()).toBe(true)
  await click('关闭')
  await click('保存')
  expect(view.find('[role=dialog]').exists()).toBe(true)
  expect(api.put).toHaveBeenCalledOnce()
  lookup.mockResolvedValue({ status: 200, data: { code: product.code, moldings: [] } })
  finish()
  await flushPromises()
  expect(button('保存').attributes('disabled')).toBeDefined()
  expect(view.text()).toContain('重新加载详情')
  expect(navigationState().dirty).toBe(false)
})

it('ignores late responses after switching from an existing product to a new draft', async () => {
  const { view, click } = await renderPage()
  let finish!: () => void
  lookup.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve({status: 200, data: product}) }))
  await click('编辑')
  await click('关闭')
  await click('新建货号')
  await view.get('[name=product-name]').setValue('草稿')
  finish()
  await flushPromises()
  expect((view.get('[name=product-name]').element as HTMLInputElement).value).toBe('草稿')
  expect(navigationState().dirty).toBe(true)
})

it('checks original records before uploading engineering images, including inactive products', async () => {
  const { view, importSheet } = await renderPage()
  lookup.mockResolvedValueOnce({ status: 200, data: { code: product.code, materials: [] } })
  await importSheet()
  expect(uploadEngineeringImages).not.toHaveBeenCalled()
  expect(view.find('[role=dialog]').exists()).toBe(false)
  lookup.mockResolvedValueOnce({status: 200, data: {...product, active: false}})
  await importSheet()
  expect(lookup).toHaveBeenCalledWith('/products/by-code?code=SYN%2F001')
  expect(uploadEngineeringImages).toHaveBeenCalledOnce()
  expect(navigationState().dirty).toBe(true)
  expect(api.put).not.toHaveBeenCalled()
})
