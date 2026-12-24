import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { closingRoot, type LockCheck, type MonthCloseResult } from '@/api/fabricMonthClose'
import FabricMonthClose from '../FabricMonthClose.vue'

const api = vi.hoisted(() => ({ read: vi.fn(), archive: vi.fn(), checkLock: vi.fn(), update: vi.fn(), requestStatus: vi.fn() }))
vi.mock('@/api/fabricMonthClose', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/fabricMonthClose')>(), fabricMonthCloseApi: api,
}))
const auth = reactive({ currentUser: { id: 'lead' }, authorizationVersion: 1 })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))
const position = { sequence: 3, receipt_at: '', receipt_ids: [] }
const baseline = { inbound: 1, outbound: 0, closing_cents: { CNY: '10000' }, token: 'before', position }
const period: MonthCloseResult['period'] = { month: '2026-07', locked: false, revision: 2, available: true,
  latest_lock: '', inbound_day: 28, outbound_day: 28, hkd_to_cny: null, budget_amount: null, budget_currency: 'CNY' }
const empty = { count: 0, totals: [], rows: [] }
const gaps = { count: 1, totals: [{ unit: '码', quantity: '2' }], rows: [{ batch_id: 'B-1', item_code: 'A',
  item_name: '湖蓝斜纹布', quantity: '2', unit: '码', location: 'P1', lot: 'D1', roll_no: 'R1',
  source_no: 'DN-01', reason: '缺少有效单价' }] }
const initial = { period, lock_review: baseline, pricing_gaps: empty, summary: [], warehouse: [], can_manage: true }
const clear: LockCheck = { period, future: false, review: baseline, pricing_gaps: empty, vouchers: [] }
const changed: LockCheck = {
  ...clear, review: { ...baseline, token: 'after', outbound: 1 }, pricing_gaps: gaps,
  vouchers: ['RECEIPT', 'ISSUE', 'CORRECTION'].map((kind, index) => ({
    kind, id: 'V' + index, date: '2026-07-18', accounting_month: '2026-07', source_no: '',
    original_id: index === 2 ? 'V1' : '', href: '/inventory?record=V' + index,
  })),
}
let wrapper: VueWrapper
const body = () => new DOMWrapper(document.body)
const dialog = () => body().get('[role=dialog]')
const button = (name: string) => body().findAll('button').find(b => b.text() === name)
async function click(name: string) {
  await button(name)!.trigger('click')
  await flushPromises()
}
async function open(filters = '') {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: closingRoot, component: FabricMonthClose },
    { path: '/:pathMatch(.*)*', component: { template: '<p>原始凭证</p>' } },
  ] })
  await router.push(closingRoot + '?factory=huakang-c&view=records&month=2026-07' + filters)
  await router.isReady()
  wrapper = mount(RouterView, { attachTo: document.body, global: { plugins: [router] } })
  await flushPromises()
}
beforeEach(() => {
  vi.resetAllMocks()
  auth.currentUser.id = 'lead'
  sessionStorage.clear()
  api.read.mockResolvedValue(initial)
  api.checkLock.mockResolvedValue(clear)
})
afterEach(() => { wrapper?.unmount(); sessionStorage.clear(); vi.restoreAllMocks() })

async function openHistory() {
  const record = { action: 'LOCK', actor_name: '主管', occurred_at: '2026-07-31T18:00:00+08:00', affected: [] }
  api.read.mockResolvedValue({ ...initial, history: [
    { ...record, revision: 4, has_archive: true }, { ...record, revision: 3, action: 'UNLOCK' },
    { ...record, revision: 2, has_archive: true }, { ...record, revision: 1, has_archive: false },
  ] })
  await open()
  await click('版本与锁月记录')
  return body().findAll('button').filter(node => node.text() === '下载原版报表')
}

describe('fabric lock archives', () => {
  it('downloads only the selected lock without any current export filters, even after unlocking', async () => {
    const zip = new Blob(['original'])
    const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    api.archive.mockResolvedValue(zip)
    const actions = await openHistory()
    expect(actions).toHaveLength(2)
    expect(body().text()).toContain('当时未保存原版报表')
    expect(actions[1]!.attributes('aria-label')).toContain('版本 2')
    await actions[1]!.trigger('click')
    await flushPromises()
    expect(api.archive).toHaveBeenCalledWith('2026-07', 2, expect.any(AbortSignal))
    expect(save).toHaveBeenCalledOnce()
    expect((save.mock.instances[0] as unknown as HTMLAnchorElement).download).toBe('布料仓 2026-07 锁月原版 v2.zip')
  })

  it('opens history even when supplier dates are reversed and preserves the live export range', async () => {
    api.read.mockRejectedValueOnce(new Error('截止日期不能早于开始日期'))
    await open('&close_tab=supplier&supplier=ABC&from_date=2026-07-27&to_date=2026-07-02')
    await click('版本与锁月记录')
    expect(api.read.mock.calls.at(-1)![0]).toEqual({ month: '2026-07', view: 'history' })
    await click('导出交账套件')
    expect(dialog().text()).toContain('ABC')
    expect(dialog().text()).toContain('2026-07-27 至 2026-07-02')
  })

  it('keeps failed downloads retryable and cancels pending downloads on a permission change', async () => {
    const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const [newest] = await openHistory()
    api.archive.mockRejectedValueOnce({ response: { status: 409, data: { detail: '原版报表校验失败' } } })
    await newest!.trigger('click')
    await flushPromises()
    expect(body().get('[role=alert]').text()).toContain('版本 4 下载失败')
    let resolve!: (zip: Blob) => void
    api.archive.mockReturnValueOnce(new Promise<Blob>(done => { resolve = done }))
    await newest!.trigger('click')
    expect(newest!.attributes('disabled')).toBeDefined()
    auth.authorizationVersion++
    await flushPromises()
    expect(api.archive.mock.calls[1]![2].aborted).toBe(true)
    resolve(new Blob(['old']))
    await flushPromises()
    expect(save).not.toHaveBeenCalled()
  })
})

describe('fabric month lock review', () => {
  it('shows every issue together even when a price gap was already visible', async () => {
    api.read.mockResolvedValue({ ...initial, pricing_gaps: gaps })
    api.checkLock.mockResolvedValue(changed)
    await open()
    await click('锁定本月')
    expect(api.checkLock).toHaveBeenCalledWith('2026-07', position)
    expect(dialog().text()).toContain('期末未核价库存 · 1 批')
    expect(dialog().text()).toContain('湖蓝斜纹布')
    expect(dialog().text()).toContain('缺少有效单价')
    expect(dialog().findAll('summary').map(node => node.text())).toEqual([
      '期末未核价库存 · 1 批', '入库 · 1 笔', '出库 · 1 笔', '冲销 · 1 笔',
    ])
    expect(dialog().text()).toContain('已计价结存金额未变')
    expect(dialog().text()).toContain('原凭证 V1')
    expect(dialog().findAll('a').every(link => link.attributes('target') === '_blank' && link.attributes('rel') === 'noopener')).toBe(true)
    expect(dialog().get('a').attributes('href')).toContain('batch=B-1')
    expect(dialog().get('a[aria-label="查看冲销凭证 V2"]').attributes('href')).toBe('/inventory?record=V2')
    expect(button('确认锁月')).toBeUndefined()
    await dialog().get('form').trigger('submit')
    expect(api.update).not.toHaveBeenCalled()
  })

  it('rechecks after a last-second change, refreshes away resolved items and only locks on explicit confirmation', async () => {
    api.checkLock.mockResolvedValueOnce(clear).mockResolvedValueOnce(changed)
    api.update.mockRejectedValueOnce({ response: { status: 409, data: { detail: { code: 'FABRIC_MONTH_CHANGED' } } } })
    await open()
    await click('锁定本月')
    expect(dialog().text()).toContain('100.00 元')
    await click('确认锁月')
    expect(api.checkLock).toHaveBeenCalledTimes(2)
    expect(api.update).toHaveBeenCalledWith('lock', expect.objectContaining({ review_token: 'before', expected_revision: 2 }))
    expect(dialog().text()).toContain('冲销 · 1 笔')
    expect(dialog().text()).toContain('缺少有效单价')
    const latest = { ...baseline, token: 'updated', position: { ...position, sequence: 7 } }
    api.read.mockResolvedValue({ ...initial, lock_review: latest })
    api.checkLock.mockResolvedValue({ ...clear, review: latest })
    await click('刷新并重新核对')
    expect(api.update).toHaveBeenCalledTimes(1)
    await click('锁定本月')
    expect(api.checkLock).toHaveBeenLastCalledWith('2026-07', latest.position)
    expect(dialog().text()).not.toContain('冲销')
    expect(dialog().text()).not.toContain('未核价')
    await click('确认锁月')
    expect(api.update).toHaveBeenLastCalledWith('lock', expect.objectContaining({ review_token: 'updated' }))
  })

  it('preserves currency precision and shows concurrent settings and voucher changes', async () => {
    api.checkLock.mockResolvedValue({ ...changed, period: { ...period, revision: 3 },
      review: { ...baseline, token: 'new', closing_cents: { CNY: '9999', HKD: '200' } } })
    await open()
    await click('锁定本月')
    expect(dialog().text()).toContain('减少 0.01 元，增加 2.00 HKD')
    expect(dialog().text()).toContain('月结参数或锁月状态有变化')
    expect(dialog().text()).toContain('出库 · 1 笔')
    expect(api.update).not.toHaveBeenCalled()
  })

  it('shows a change in closing value caused by cutoff settings alone', async () => {
    api.checkLock.mockResolvedValue({ ...clear, period: { ...period, revision: 3, inbound_day: 26 },
      review: { ...baseline, token: 'rebooked', closing_cents: {} } })
    await open()
    await click('锁定本月')
    expect(dialog().text()).toContain('入库截账日从 28 日改为 26 日')
    expect(dialog().text()).toContain('已计价结存金额减少 100.00 元')
    expect(dialog().text()).not.toContain('核对期间凭证变动')
    expect(button('确认锁月')).toBeUndefined()
    expect(api.update).not.toHaveBeenCalled()
  })

  it('does not accept a failed read or reveal the previous user’s pending response', async () => {
    api.checkLock.mockRejectedValueOnce(new Error('offline'))
    await open()
    await click('锁定本月')
    expect(dialog().text()).toContain('未能读取完整的核对清单')
    expect(button('确认锁月')).toBeUndefined()
    await click('取消')
    let finish!: (result: LockCheck) => void
    api.checkLock.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await click('锁定本月')
    expect(button('确认锁月')).toBeUndefined()
    auth.currentUser.id = 'other'
    await flushPromises()
    finish(changed)
    await flushPromises()
    expect(body().text()).not.toContain('湖蓝斜纹布')
    expect(api.update).not.toHaveBeenCalled()
  })

  it('can still list changed vouchers after restoring an uncertain request in this tab', async () => {
    api.update.mockRejectedValueOnce(new Error('timeout')).mockRejectedValueOnce({ response: { status: 409 } })
    api.requestStatus.mockResolvedValue({ committed: false })
    await open()
    await click('锁定本月')
    await click('确认锁月')
    wrapper.unmount()
    api.read.mockResolvedValue({ ...initial, lock_review: changed.review })
    api.checkLock.mockResolvedValue(changed)
    await open()
    await click('核对原请求')
    await click('用原请求重试')
    expect(api.update.mock.calls[1]).toEqual(api.update.mock.calls[0])
    expect(api.checkLock).toHaveBeenLastCalledWith('2026-07', position)
    expect(dialog().text()).toContain('冲销 · 1 笔')
    expect(dialog().text()).toContain('已计价结存金额未变')
    expect(button('确认锁月')).toBeUndefined()
  })

  it('allows leaving a rolled-back lock without treating an ordinary 503 as a rollback', async () => {
    const message = '原版报表保存失败，本次未锁月，请联系管理员。'
    api.update.mockRejectedValueOnce({ response: { status: 503, data: {
      detail: { code: 'FABRIC_ARCHIVE_NOT_SAVED', message },
    } } }).mockRejectedValueOnce({ response: { status: 503 } })
    await open()
    await click('锁定本月')
    await click('确认锁月')
    expect(dialog().text()).toContain(message)
    expect(button('核对原请求')).toBeUndefined()
    await click('取消')
    expect(body().find('[role=dialog]').exists()).toBe(false)
    wrapper.unmount()
    await open()
    expect(body().find('[role=dialog]').exists()).toBe(false)
    await click('锁定本月')
    await click('确认锁月')
    expect(button('核对原请求')).toBeDefined()
    expect(button('取消')!.attributes('disabled')).toBeDefined()
  })

  it('retains the original request during an uncertain lock result', async () => {
    api.update.mockRejectedValueOnce(new Error('timeout'))
    api.requestStatus.mockResolvedValue({ committed: false })
    await open()
    await click('锁定本月')
    await click('确认锁月')
    await click('核对原请求')
    await click('用原请求重试')
    expect(api.update.mock.calls[1]).toEqual(api.update.mock.calls[0])
    expect(api.checkLock).toHaveBeenCalledTimes(1)
  })
})
