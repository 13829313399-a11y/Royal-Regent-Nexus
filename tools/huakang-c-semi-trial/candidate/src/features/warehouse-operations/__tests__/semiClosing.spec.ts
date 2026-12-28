import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import type { SemiClosingView } from '@/api/semiClosing'
import SemiClosingWorkspace from '../SemiClosingWorkspace.vue'
import { shanghaiToday } from '../semiInventorySetup'

const api = vi.hoisted(() => ({ monthly: vi.fn(), reconciliation: vi.fn(), records: vi.fn(), export: vi.fn(), changePeriod: vi.fn() }))
vi.mock('@/api/semiClosing', () => ({ semiClosingApi: api }))
const identity = vi.hoisted(() => ({ id:'warehouse' }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: identity, authorizationVersion: 1 }) }))

let wrapper: VueWrapper | undefined
const month = shanghaiToday().slice(0, 7)
const quantity = { opening: '4', opening_import: '0', inbound: '5', outbound: '1', adjustment: '0', closing: '8' }
const row = { ...quantity, bucket_name: '正常库存', batch_bucket: 'NORMAL', unit: '件', item_name: '样件', item_code: '0001',
  warehouse: '半成品一仓', process_state: '车缝完成', balanced: true }
const record = (correct: boolean, locked = false) => ({ month, current_month: month, verification_version: 'review-a',
  periods: [{ month, locked, last_event: locked ? { lock_version: 'v1' } : null }], history: [], permissions: { correct },
  metrics: { open_tasks: 2, pending_pack: 1, defect_batches: 3, documents: 4, drafts: 0, anomalies: 0 },
  basis: '数量按原单位核对。加工费和金额待财务口径接入。',
})
async function open(view: SemiClosingView) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: SemiClosingWorkspace, props: { view } }] })
  await router.push('/')
  await router.isReady()
  wrapper = mount(RouterView, { global: { plugins: [router] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
const button = (body: DOMWrapper<Element>, caption: string) => body.findAll('button').find(b => b.text() === caption)
afterEach(() => { wrapper?.unmount(); wrapper = undefined; vi.resetAllMocks(); vi.unstubAllGlobals(); document.body.innerHTML = ''; sessionStorage.clear(); identity.id='warehouse' })

describe('semi closing workspace', () => {
  it('shows signed quantity rows and protects the export with the visible report version', async () => {
    api.monthly.mockResolvedValue({ month, options: { warehouses: ['半成品一仓'], process_states: ['车缝完成'], units: ['件'] },
      rows: [row, { ...row, bucket_name: '待处理不良', batch_bucket: 'DEFECT_PENDING', unit: '套', adjustment: '-2' }],
      totals: [row], version: 'snapshot-a',
    })
    api.export.mockRejectedValue({ isAxiosError: true, response: { status: 409 } })
    const body = await open('monthly')
    expect(body.get('tbody').text()).toContain('0001')
    expect(body.get('tbody').text()).toContain('待处理不良')
    expect(body.get('tbody').text()).toContain('-2')
    await button(body, '导出 Excel')!.trigger('click')
    await flushPromises()
    expect(api.export).toHaveBeenCalledWith('monthly', expect.objectContaining({ month }), 'snapshot-a')
    expect(body.get('[role=alert]').text()).toContain('刷新核对后再导出')
  })

  it.each([['monthly','半成品收发存月报'],['reconciliation','半成品加工交接对账']] as const)('downloads %s with its Chinese workbook name', async (view, name) => {
    api.monthly.mockResolvedValue({ month, options:{}, rows:[row], totals:[row], version:'snapshot' })
    api.reconciliation.mockResolvedValue({ month, counterparties:[], tasks:[], reworks:[{ unit:'件' }], version:'snapshot' })
    api.export.mockResolvedValue(new Blob(['sheet']))
    const names: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(function (this: HTMLAnchorElement) { names.push(this.download) })
    const objectURL = vi.spyOn(URL,'createObjectURL').mockReturnValue('blob:report')
    try {
      const body = await open(view)
      await button(body,'导出 Excel')!.trigger('click'); await flushPromises()
      expect(names).toEqual([name + '-' + month + '.xlsx'])
    } finally { click.mockRestore(); objectURL.mockRestore() }
  })

  it.each([false, true])('keeps lock and unlock out of read-only month-end records (%s)', async locked => {
    api.records.mockResolvedValue(record(false, locked))
    const body = await open('records')
    expect(body.text()).toContain(locked ? '已锁账' : '未锁账')
    expect(button(body, '确认月结')).toBeUndefined()
    expect(button(body, '留痕解锁')).toBeUndefined()
  })

  it('disables lock for known draft counts and links to unfinished stocktake', async () => {
    api.records.mockResolvedValue({ ...record(true), metrics: { ...record(true).metrics, drafts: 1 } })
    const body = await open('records')
    const lock = button(body, '确认月结')!
    expect(lock.attributes('disabled')).toBeDefined()
    expect(lock.attributes('aria-describedby')).toBe('semi-closing-drafts-notice')
    expect(body.get('#semi-closing-drafts-notice').text()).toContain('完成过账或取消后才能锁账')
    expect(body.get('#semi-closing-drafts-notice a').attributes('href')).toContain('view=stocktake')
    await lock.trigger('click')
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(api.changePeriod).not.toHaveBeenCalled()
  })

  it('requires a confirmed lock and keeps the error in the confirmation dialog if a draft appears after review', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod.mockRejectedValue({ isAxiosError: true, response: { status: 409,
      data: { detail: '该月仍有未完成的盘点草稿，请先完成过账或取消后再确认月结' } } })
    const body = await open('records')
    await button(body, '确认月结')!.trigger('click')
    const dialog = body.get('[role=dialog]')
    expect(button(dialog, '锁定本月')!.attributes('disabled')).toBeDefined()
    await dialog.get('[role=checkbox]').trigger('click')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith('lock', expect.objectContaining({ month, confirmed: true, expected_version: 'review-a' }))
    expect(dialog.get('[role=alert]').text()).toContain('未完成的盘点草稿')
  })

  it('retains original request after an uncertain 500 and same-account remount; clears on success', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod.mockRejectedValueOnce({isAxiosError:true,response:{status:500}}).mockResolvedValueOnce({month,locked:true})
    let body=await open('records')
    await button(body,'确认月结')!.trigger('click')
    await body.get('[role=checkbox]').trigger('click')
    await body.get('form').trigger('submit');await flushPromises()
    const first=api.changePeriod.mock.calls[0]![1]
    expect(body.text()).toContain('原内容重试')
    wrapper?.unmount();wrapper=undefined;document.body.innerHTML=''
    body=await open('records')
    expect(body.text()).toContain('上次提交结果未明')
    await body.get('form').trigger('submit');await flushPromises()
    expect(api.changePeriod.mock.calls[1]![1]).toEqual(first)
    expect(sessionStorage.getItem('semi-closing-pending-huakang-c')).toBeNull()
  })
  it('does not show or replay another account’s unresolved command', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod.mockRejectedValueOnce({isAxiosError:true,response:{status:401}})
    let body=await open('records')
    await button(body,'确认月结')!.trigger('click')
    await body.get('[role=checkbox]').trigger('click')
    await body.get('form').trigger('submit');await flushPromises()
    wrapper?.unmount();wrapper=undefined;document.body.innerHTML='';identity.id='another'
    body=await open('records')
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(api.changePeriod).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem('semi-closing-pending-huakang-c')).toBeNull()
  })
  it('only submits an unlock once a written reason is supplied', async () => {
    api.records.mockResolvedValueOnce(record(true, true)).mockResolvedValueOnce(record(true))
    api.changePeriod.mockResolvedValue({ month, locked: false })
    const body = await open('records')
    await button(body, '留痕解锁')!.trigger('click')
    const dialog = body.get('[role=dialog]')
    expect(button(dialog, '确认解锁')!.attributes('disabled')).toBeDefined()
    await dialog.get('textarea').setValue('按主管核对依据办理')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith('unlock', expect.objectContaining({ month, reason: '按主管核对依据办理', expected_lock_version: 'v1' }))
    expect(body.text()).toContain('已保留解锁依据')
  })
})
