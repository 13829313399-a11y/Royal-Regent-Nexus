import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import type { Component } from 'vue'
import { semiInventorySetupApi as api, type SemiCount, type SemiInventorySetup } from '@/api/semiInventorySetup'
import SemiOpeningInventory from '../SemiOpeningInventory.vue'
import SemiStocktake from '../SemiStocktake.vue'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('@/lib/http', () => ({ http, getApiErrorMessage: (e: any) => e?.response?.data?.detail || '操作未完成' }))

let wrapper: VueWrapper
const batch = {
  id: 'SF-fc495',
  item_code: '0007',
  item_name: '半成品演练件',
  unit: '件',
  process_state: '车缝完成',
  lot: '00004',
  quantity: '10',
  quality_status: 'HOLD',
  batch_bucket: 'NORMAL',
  warehouse_name: '半成品一仓',
  location_label: '半成品一仓／A01',
} as SemiInventorySetup['batches'][number]
const count: SemiCount = {
  count_no: 'PD-20261126-01',
  revision: 1,
  status: 'DRAFT',
  business_date: '2026-11-26',
  created_at: '2026-11-26T08:00:00+08:00',
  actor_name: '仓管',
  owner_id: 'test-warehouse',
  owner_name: '仓管',
  reason: '',
  events: [],
  lines: [{ batch_id: batch.id, actual: '', reason: '', snapshot: batch }],
}
const fixture = (operate: boolean, correct: boolean): SemiInventorySetup => ({
  permissions: { read: true, operate, correct },
  openings: [],
  batches: [batch],
  counts: [count],
})

async function open(component: Component) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component }] })
  await router.push('/')
  await router.isReady()
  const pinia = createPinia(),
    auth = useAuthStore(pinia)
  auth.currentUser = { id: 'test-warehouse' } as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated = true
  if (component === SemiOpeningInventory) {
    const existing = http.get.getMockImplementation()
    http.get.mockImplementation(async (path: string, ...args: unknown[]) => {
      const result = await existing?.(path, ...args)
      return path.endsWith('/unfinished')
        ? {
            data: {
              rows: [],
              original_options: [],
              permissions: result?.data?.permissions || { read: true, correct: false },
            },
          }
        : result
    })
  }
  wrapper = mount(RouterView, { global: { plugins: [router, pinia] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
function button(body: DOMWrapper<Element>, label: string) {
  return body.findAll('button').find((b) => b.text() === label)!
}
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

describe('repair01 handover and late response safety', () => {
  it('blocks dirty handover, saves explicitly, retains target and reason, transfers saved contents', async () => {
    const saved = { ...count, revision: 2, lines: [{ ...count.lines[0], actual: '9', reason: '未保存原因' }] }
    const transferred = { ...saved, owner_id: 'other-keeper', owner_name: '乙', revision: 3 }
    let current = count
    http.get.mockImplementation((path: string) =>
      Promise.resolve({
        data: path.endsWith('/assignees')
          ? { assignees: [{ id: 'other-keeper', name: '乙', username: 'keeper2' }] }
          : { ...fixture(true, true), counts: [current] },
      }),
    )
    http.post.mockImplementation((_path: string, cmd: any) => {
      current = cmd.action === 'SAVE' ? saved : transferred
      return Promise.resolve({ data: current })
    })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    await dlg.get('[aria-label="第 1 行实盘数量"]').setValue('9')
    await dlg.get('[aria-label="第 1 行差异原因"]').setValue('未保存原因')
    await button(dlg, '其他办理').trigger('click')
    await flushPromises()
    await button(dlg, '转交盘点').trigger('click')
    await flushPromises()
    expect(dlg.get('[aria-label="转交对象"]').text()).toContain('乙')
    expect(dlg.text()).not.toContain('keeper2')
    expect(dlg.text()).not.toContain('查询有权账号')
    await dlg.get('[aria-label="转交对象"]').setValue('other-keeper')
    const reason = () => dlg.findAll('input').find((x) => x.element.getAttribute('aria-label') === '办理原因（转交）')!
    await reason().setValue('交班')
    await button(dlg, '确认转交').trigger('click')
    await flushPromises()
    expect(http.post).not.toHaveBeenCalled()
    expect(body.text()).toContain('先保存实盘草稿')
    await button(dlg, '返回实盘').trigger('click')
    await flushPromises()
    expect(dlg.get<HTMLInputElement>('[aria-label="第 1 行实盘数量"]').element.value).toBe('9')
    await button(dlg, '保存实盘草稿').trigger('click')
    await flushPromises()
    await button(dlg, '其他办理').trigger('click')
    await flushPromises()
    await button(dlg, '转交盘点').trigger('click')
    await flushPromises()
    expect(dlg.get<HTMLSelectElement>('[aria-label="转交对象"]').element.value).toBe('other-keeper')
    expect(reason().element.value).toBe('交班')
    await button(dlg, '确认转交').trigger('click')
    await flushPromises()
    expect(http.post.mock.calls.map((x) => [x[1].action, x[1].expected_revision])).toEqual([
      ['SAVE', 1],
      ['HANDOVER', 2],
    ])
    expect(body.text()).toContain('未保存原因')
    expect(button(dlg, '保存实盘草稿')).toBeUndefined()
  })
  it('does not open old count after create 200 plus delayed follow-up read and switch user', async () => {
    let resolveRead: (v: unknown) => void = () => {}
    let delayedCall = false
    const delayed = new Promise((r) => (resolveRead = r))
    http.get
      .mockResolvedValueOnce({ data: { ...fixture(true, false), counts: [] } })
      .mockImplementationOnce(() => {
        delayedCall = true
        return delayed
      })
      .mockResolvedValue({ data: { ...fixture(true, false), counts: [], batches: [] } })
    http.post.mockResolvedValue({ data: count })
    const body = await open(SemiStocktake)
    await button(body, '新建盘点单').trigger('click')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(true)
    await button(body, '生成盘点单').trigger('click')
    await flushPromises()
    expect(delayedCall).toBe(true)
    expect(http.post).toHaveBeenCalled()
    const auth = useAuthStore()
    auth.currentUser = { id: 'new-warehouse' } as NonNullable<typeof auth.currentUser>
    await flushPromises()
    resolveRead({ data: fixture(true, false) })
    await flushPromises()
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(body.text()).not.toContain(count.count_no)
    expect(body.text()).not.toContain('已建单')
    expect(body.text()).not.toContain('操作未完成')
  })
  it('keeps the pending-review checkbox and original request frozen during unknown POST response', async () => {
    http.get.mockResolvedValue({ data: fixture(true, true) })
    http.post
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValue({ data: { ...count, status: 'POSTED', review_pending: true, revision: 2 } })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    const checkbox = (t: string) =>
      dlg
        .findAll<HTMLInputElement>('input[type=checkbox]')
        .find((x) => x.element.closest('label')?.textContent?.includes(t))!
    const actual = dlg.get('[aria-label="第 1 行实盘数量"]')
    await actual.setValue('10')
    expect(dlg.find('[aria-label="过账前核对"]').exists()).toBe(false)
    await actual.setValue('9')
    await dlg.get('[aria-label="第 1 行差异原因"]').setValue('现场少一件，交班后复核')
    await checkbox('已核对').setValue(true)
    await checkbox('差因尚未').setValue(true)
    await checkbox('已核对').setValue(true)
    await button(dlg, '确认过账').trigger('click')
    await flushPromises()
    expect(checkbox('差因尚未').attributes('disabled')).toBeDefined()
    expect(http.post.mock.calls[0]![1]).toMatchObject({ review_pending: true, confirmed: true })
    expect(dlg.text()).toMatch(/上次提交\s*·\s*确认过账\s*·\s*2026-11-26\s*·\s*待复核/)
    await button(dlg, '用原内容重试').trigger('click')
    await flushPromises()
    expect(http.post.mock.calls[0]![1]).toEqual(http.post.mock.calls[1]![1])
  })
  it('does not reopen conflict document when its re-read is released after account change', async () => {
    let resolveRead: (v: unknown) => void = () => {}
    const delayed = new Promise((r) => (resolveRead = r))
    http.get
      .mockResolvedValueOnce({ data: { ...fixture(true, false), counts: [] } })
      .mockImplementationOnce(() => delayed)
      .mockResolvedValue({ data: { ...fixture(true, false), counts: [], batches: [] } })
    http.post.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409, data: { detail: '所选批次已有未完盘点单 ' + count.count_no + '，请打开原盘点单' } },
    })
    const body = await open(SemiStocktake)
    await button(body, '新建盘点单').trigger('click')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(true)
    await button(body, '生成盘点单').trigger('click')
    await flushPromises()
    await button(body, '打开冲突原单').trigger('click')
    await flushPromises()
    const auth = useAuthStore()
    auth.currentUser = { id: 'new-warehouse' } as NonNullable<typeof auth.currentUser>
    await flushPromises()
    resolveRead({ data: fixture(true, false) })
    await flushPromises()
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(body.text()).not.toContain(count.count_no)
  })
  it('freezes target, search and reason after unknown transfer result, replays exact request', async () => {
    const transferred = { ...count, owner_id: 'other-keeper', owner_name: '乙', revision: 2 }
    http.get.mockImplementation((path: string) =>
      Promise.resolve({
        data: path.endsWith('/assignees')
          ? { assignees: [{ id: 'other-keeper', name: '乙', username: 'keeper2' }] }
          : fixture(true, true),
      }),
    )
    http.post.mockRejectedValueOnce(new Error('lost response')).mockResolvedValueOnce({ data: transferred })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    await button(dlg, '其他办理').trigger('click')
    await flushPromises()
    await button(dlg, '转交盘点').trigger('click')
    await flushPromises()
    expect(dlg.get('[aria-label="转交对象"]').text()).toContain('乙')
    await dlg.get('[aria-label="转交对象"]').setValue('other-keeper')
    const reason = dlg.findAll('input').find((x) => x.element.getAttribute('aria-label') === '办理原因（转交）')!
    await reason.setValue('明确交班')
    await button(dlg, '确认转交').trigger('click')
    await flushPromises()
    expect(dlg.get('[aria-label="转交对象"]').attributes('disabled')).toBeDefined()
    expect(dlg.find('input[type="search"]').exists()).toBe(false)
    expect(reason.attributes('disabled')).toBeDefined()
    expect(body.text()).toContain('对象 乙 · 明确交班')
    await button(dlg, '用原内容重试').trigger('click')
    await flushPromises()
    expect(http.post.mock.calls[0]![1]).toEqual(http.post.mock.calls[1]![1])
  })
  it('does not show an old operation error after a 409 read-back is delayed and identity changes', async () => {
    let resolveRead: (v: unknown) => void = () => {}
    const delayed = new Promise((r) => (resolveRead = r))
    http.get
      .mockResolvedValueOnce({ data: fixture(true, true) })
      .mockImplementationOnce(() => delayed)
      .mockResolvedValue({ data: { ...fixture(true, false), counts: [] } })
    http.post.mockRejectedValue({ isAxiosError: true, response: { status: 409, data: { detail: '旧角色操作冲突' } } })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    await button(dlg, '保存实盘草稿').trigger('click')
    await flushPromises()
    useAuthStore().currentUser = { id: 'new-warehouse' } as NonNullable<ReturnType<typeof useAuthStore>['currentUser']>
    await flushPromises()
    resolveRead({ data: fixture(true, true) })
    await flushPromises()
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(body.text()).not.toContain('旧角色操作冲突')
  })

  it('does not auto-open the old direct link after the account changes during its workspace read', async () => {
    let release: (v: unknown) => void = () => {}
    const delayed = new Promise((r) => (release = r))
    http.get.mockImplementationOnce(() => delayed).mockResolvedValue({ data: fixture(true, false) })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory', component: SemiStocktake }],
    })
    await router.push({
      path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory',
      query: { factory: 'huakang-c', view: 'stocktake', count: count.count_no },
    })
    await router.isReady()
    const pinia = createPinia(),
      auth = useAuthStore(pinia)
    auth.currentUser = { id: 'test-warehouse' } as NonNullable<typeof auth.currentUser>
    auth.isAuthenticated = true
    wrapper = mount(RouterView, { global: { plugins: [router, pinia] }, attachTo: document.body })
    await flushPromises()
    auth.currentUser = { id: 'new-warehouse' } as NonNullable<typeof auth.currentUser>
    await flushPromises()
    release({ data: fixture(true, false) })
    await flushPromises()
    const body = new DOMWrapper(document.body)
    expect(body.text()).toContain(count.count_no) // same-factory listed read-only record remains visible
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(http.post).not.toHaveBeenCalled()
  })
})
