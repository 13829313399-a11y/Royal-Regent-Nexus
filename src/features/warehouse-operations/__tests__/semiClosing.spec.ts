import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import type { SemiClosingView } from '@/api/semiClosing'
import SemiClosingWorkspace from '../SemiClosingWorkspace.vue'
import { shanghaiToday } from '../semiInventorySetup'

const api = vi.hoisted(() => ({
  monthly: vi.fn(),
  reconciliation: vi.fn(),
  records: vi.fn(),
  export: vi.fn(),
  changePeriod: vi.fn(),
  cutoff: vi.fn(),
}))
vi.mock('@/api/semiClosing', () => ({ semiClosingApi: api }))
const identity = vi.hoisted(() => ({ id: 'warehouse' }))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ currentUser: identity, authorizationVersion: 1, can: () => identity.id === 'fee-keeper' }),
}))

let wrapper: VueWrapper | undefined
const month = shanghaiToday().slice(0, 7)
const quantity = { opening: '4', opening_import: '0', inbound: '5', outbound: '1', adjustment: '0', closing: '8' }
const row = {
  ...quantity,
  bucket_name: '正常库存',
  batch_bucket: 'NORMAL',
  unit: '件',
  item_name: '样件',
  item_code: '0001',
  warehouse: '半成品一仓',
  process_state: '车缝完成',
  balanced: true,
}
const record = (correct: boolean, locked = false) => ({
  month,
  current_month: month,
  verification_version: 'review-a',
  periods: [{ month, locked, last_event: locked ? { lock_version: 'v1' } : null }],
  history: [],
  permissions: { correct },
  metrics: { open_tasks: 2, pending_pack: 1, defect_batches: 3, documents: 4, drafts: 0, anomalies: 0 },
  basis: '数量按原单位核对。加工费和金额待财务口径接入。',
})
async function open(view: SemiClosingView, query: Record<string, string> = {}) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: SemiClosingWorkspace, props: { view } }],
  })
  await router.push({ path: '/', query })
  await router.isReady()
  wrapper = mount(RouterView, { global: { plugins: [router, createPinia()] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
const button = (body: DOMWrapper<Element>, caption: string) => body.findAll('button').find((b) => b.text() === caption)
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.resetAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
  sessionStorage.clear()
  identity.id = 'warehouse'
})

describe('semi closing workspace', () => {
  it('keeps scoped cross-month original fees separate from the unrelated signed monthly reconciliation', async () => {
    identity.id = 'fee-keeper'
    api.reconciliation.mockResolvedValue({
      month: '2026-11',
      counterparties: [],
      tasks: [],
      reworks: [],
      archive_status: 'ARCHIVED',
      version: 'signed',
    })
    const body = await open('reconciliation', { month: '2026-11', fee_task: 'F4S-TASK' })
    expect(body.text()).toContain('原单加工费用')
    expect(body.text()).toContain('按实际点收日期跨月核对原单')
    expect(body.text()).not.toContain('当前有效签时原件')
    expect(body.find('[aria-label="月结筛选"]').exists()).toBe(false)
    expect(body.find('[aria-label="加工任务对账"]').exists()).toBe(false)
    expect(api.reconciliation).not.toHaveBeenCalled()
    expect(api.monthly).not.toHaveBeenCalled()
    expect(button(body, '导出 Excel')).toBeUndefined()
  })

  it('shows signed quantity rows and protects the export with the visible report version', async () => {
    api.monthly.mockResolvedValue({
      month,
      options: { warehouses: ['半成品一仓'], process_states: ['车缝完成'], units: ['件'] },
      rows: [row, { ...row, bucket_name: '待处理不良', batch_bucket: 'DEFECT_PENDING', unit: '套', adjustment: '-2' }],
      totals: [row],
      version: 'snapshot-a',
    })
    api.export.mockRejectedValue({ isAxiosError: true, response: { status: 409 } })
    const body = await open('monthly')
    const byUnit = body.get('[aria-label="按原单位汇总"] tbody')
    expect(byUnit.text()).toContain('正常库存 · 件')
    expect(byUnit.findAll('td').map((cell) => cell.text())).toEqual(['4', '5', '1', '0', '8'])
    const lines = body.get('[aria-label="月报明细"] tbody')
    expect(lines.text()).toContain('0001')
    expect(lines.text()).toContain('待处理不良')
    expect(lines.text()).toContain('-2')
    await button(body, '导出 Excel')!.trigger('click')
    await flushPromises()
    expect(api.export).toHaveBeenCalledWith('monthly', expect.objectContaining({ month }), 'snapshot-a')
    expect(body.get('[role=alert]').text()).toContain('刷新核对后再导出')
  })

  it.each([
    ['monthly', '半成品收发存月报'],
    ['reconciliation', '半成品加工交接对账'],
  ] as const)('downloads %s with its Chinese workbook name', async (view, name) => {
    api.monthly.mockResolvedValue({ month, options: {}, rows: [row], totals: [row], version: 'snapshot' })
    api.reconciliation.mockResolvedValue({
      month,
      counterparties: [],
      tasks: [],
      reworks: [{ unit: '件' }],
      version: 'snapshot',
    })
    api.export.mockResolvedValue(new Blob(['sheet']))
    const names: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download)
    })
    const objectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:report')
    try {
      const body = await open(view)
      await button(body, '导出 Excel')!.trigger('click')
      await flushPromises()
      expect(names).toEqual([name + '-' + month + '.xlsx'])
    } finally {
      click.mockRestore()
      objectURL.mockRestore()
    }
  })

  it.each([false, true])('keeps lock and unlock out of read-only month-end records (%s)', async (locked) => {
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
    expect(body.get('#semi-closing-drafts-notice').text()).toContain('取消或有据延期后才能锁账')
    expect(button(body, '查看月结检查')).toBeUndefined()
    expect(button(body, '月结检查')).toBeDefined()
    expect(body.findAll('button').filter((b) => b.text() === '月结检查')).toHaveLength(1)
    await lock.trigger('click')
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(api.changePeriod).not.toHaveBeenCalled()
  })

  it('requires a confirmed lock and keeps the error in the confirmation dialog if a draft appears after review', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409, data: { detail: '该月仍有未完成的盘点草稿，请先完成过账或取消后再确认月结' } },
    })
    const body = await open('records')
    await button(body, '确认月结')!.trigger('click')
    const dialog = body.get('[role=dialog]')
    expect(button(dialog, '锁定本月')!.attributes('disabled')).toBeDefined()
    await dialog.get('[role=checkbox]').trigger('click')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith(
      'lock',
      expect.objectContaining({ month, confirmed: true, expected_version: 'review-a' }),
    )
    expect(dialog.get('[role=alert]').text()).toContain('未完成的盘点草稿')
  })

  it('retains original request after an uncertain 500 and same-account remount; clears on success', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod
      .mockRejectedValueOnce({ isAxiosError: true, response: { status: 500 } })
      .mockResolvedValueOnce({ month, locked: true })
    let body = await open('records')
    await button(body, '确认月结')!.trigger('click')
    await body.get('[role=checkbox]').trigger('click')
    await body.get('form').trigger('submit')
    await flushPromises()
    const first = api.changePeriod.mock.calls[0]![1]
    expect(body.text()).toContain('原内容重试')
    wrapper?.unmount()
    wrapper = undefined
    document.body.innerHTML = ''
    body = await open('records')
    expect(body.text()).toContain('上次提交结果未明')
    await body.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod.mock.calls[1]![1]).toEqual(first)
    expect(sessionStorage.getItem('semi-closing-pending-huakang-c')).toBeNull()
  })
  it('does not show or replay another account’s unresolved command', async () => {
    api.records.mockResolvedValue(record(true))
    api.changePeriod.mockRejectedValueOnce({ isAxiosError: true, response: { status: 401 } })
    let body = await open('records')
    await button(body, '确认月结')!.trigger('click')
    await body.get('[role=checkbox]').trigger('click')
    await body.get('form').trigger('submit')
    await flushPromises()
    wrapper?.unmount()
    wrapper = undefined
    document.body.innerHTML = ''
    identity.id = 'another'
    body = await open('records')
    expect(body.find('[role=dialog]').exists()).toBe(false)
    expect(api.changePeriod).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem('semi-closing-pending-huakang-c')).toBeNull()
  })
  it('blocks unknown or settled status and submits an unlock only with written reason and verified-unsettled evidence', async () => {
    api.records.mockResolvedValueOnce(record(true, true)).mockResolvedValueOnce(record(true))
    api.changePeriod.mockResolvedValue({ month, locked: false })
    const body = await open('records')
    await button(body, '留痕解锁')!.trigger('click')
    const dialog = body.get('[role=dialog]')
    expect(button(dialog, '确认解锁')!.attributes('disabled')).toBeDefined()
    await dialog.get('textarea').setValue('按主管核对依据办理')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).not.toHaveBeenCalled()
    await dialog.get('select').setValue('SETTLED')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).not.toHaveBeenCalled()
    await dialog.get('select').setValue('UNSETTLED')
    await dialog.get('input[maxlength="128"]').setValue('虚构未结原依据')
    await dialog.get('input[type="checkbox"]').setValue(true)
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith(
      'unlock',
      expect.objectContaining({
        month,
        reason: '按主管核对依据办理',
        expected_lock_version: 'v1',
        financial_status: 'UNSETTLED',
        financial_reference: '虚构未结原依据',
        confirmed_unsettled: true,
      }),
    )
    expect(body.text()).toContain('已保留解锁依据')
  })
  it('shows historical blocker and latest ended status for single and multi count without suggesting duplicate posting', async () => {
    const historical = {
      count_no: 'PD-20261128-01',
      status: 'DRAFT',
      blocking_month: '2026-11',
      latest_date: '2026-12-02',
      latest_status: 'POSTED',
      historical_mismatch: true,
    }
    api.records.mockResolvedValue({
      ...record(true),
      metrics: { ...record(true).metrics, drafts: 1 },
      unfinished_counts: [historical],
    })
    const body = await open('records')
    const notice = body.get('#semi-closing-drafts-notice')
    expect(notice.text()).toContain('历史原月仍需核对')
    expect(notice.text()).toContain('不要重复过账或取消')
    expect(button(body, '查看月结检查')).toBeUndefined()
    expect(button(body, '月结检查')).toBeDefined()
    expect(body.findAll('button').filter((b) => b.text() === '月结检查')).toHaveLength(1)
    expect(button(body, '月结检查')).toBeDefined()
    expect(button(body, '确认月结')!.attributes('disabled')).toBeDefined()
  })

  it('opens monthly checklist even while blocked and links the original count; only fresh checks clear the gate', async () => {
    const check = {
      id: 'COUNT:PD-X',
      level: 'REQUIRED',
      title: 'PD-X',
      count_no: 'PD-X',
      assignee: '仓管甲',
      reason: '未实盘',
      action: '续办原单',
      refs: [],
      search: '',
      destination: '',
      assignee_id: 'keeper',
      assignee_username: 'keeper',
    }
    api.records.mockResolvedValue({
      ...record(true),
      ready_to_lock: false,
      metrics: { ...record(true).metrics, drafts: 1 },
      checks: [check],
    })
    const body = await open('records')
    await button(body, '月结检查')!.trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    expect(dlg.text()).toContain('必须解决')
    expect(dlg.text()).toContain('仓管甲')
    expect(dlg.get('a').attributes('href')).toContain('count=PD-X')
    expect(button(dlg, '确认月结')!.attributes('disabled')).toBeDefined()
    api.records.mockResolvedValue({ ...record(true), ready_to_lock: true, checks: [] })
    await button(dlg, '重新检查')!.trigger('click')
    await flushPromises()
    expect(dlg.text()).not.toContain('PD-X')
    expect(button(dlg, '确认月结')!.attributes('disabled')).toBeUndefined()
    expect(api.changePeriod).not.toHaveBeenCalled()
  })

  it('lets the supervisor set prospective receipt and issue days separately with exact revision', async () => {
    api.records.mockResolvedValue({
      ...record(true),
      policy_revision: 12,
      active_cutoff: { receipt_day: 0, issue_day: 0 },
      cutoff_rules: [],
    })
    api.cutoff.mockResolvedValue({ effective_month: month, receipt_day: 28, issue_day: 27 })
    const body = await open('records')
    await button(body, '收发截账设置')!.trigger('click')
    await flushPromises()
    const dlg = body.get('[role=dialog]')
    const sels = dlg.findAll('select')
    await sels[0]!.setValue('28')
    await sels[1]!.setValue('27')
    await dlg.get('textarea').setValue('虚构截账审批')
    await dlg.get('form').trigger('submit')
    await flushPromises()
    expect(api.cutoff).toHaveBeenCalledWith(
      expect.objectContaining({ effective_month: month, receipt_day: 28, issue_day: 27, expected_revision: 12 }),
    )
  })

  it('requires a separate early-lock acknowledgement and never leaks it into a new review', async () => {
    api.records.mockResolvedValue({ ...record(true), early_lock_required: true, natural_end: month + '-30' })
    api.changePeriod.mockResolvedValue({ month, locked: true })
    const body = await open('records')
    await button(body, '提前锁账')!.trigger('click')
    const dlg = body.get('[role=dialog]')
    expect(dlg.text()).toContain(month + '-30')
    await dlg.get('[aria-label="已核对本月账目"]').trigger('click')
    await dlg.get('form').trigger('submit')
    expect(api.changePeriod).not.toHaveBeenCalled()
    await dlg.get('[aria-label="确认提前锁账的影响"]').trigger('click')
    await dlg.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith(
      'lock',
      expect.objectContaining({ month, confirmed: true, confirmed_early: true, expected_version: 'review-a' }),
    )
    await button(body, '提前锁账')!.trigger('click')
    expect(body.get('[aria-label="确认提前锁账的影响"]').attributes('aria-checked')).toBe('false')
  })

  it('manually verifies an unsettled month without inventing an external number and resets approval on status change', async () => {
    api.records.mockResolvedValueOnce(record(true, true)).mockResolvedValueOnce(record(true))
    api.changePeriod.mockResolvedValue({ month, locked: false })
    const body = await open('records')
    await button(body, '留痕解锁')!.trigger('click')
    const dlg = body.get('[role=dialog]')
    const status = dlg.get('select')
    await status.setValue('UNSETTLED')
    await dlg.get('textarea').setValue('已和财务当面核实账未结未付款，补录昨日收货')
    await dlg.get('input[type=checkbox]').setValue(true)
    await status.setValue('SETTLED')
    await status.setValue('UNSETTLED')
    await dlg.get('form').trigger('submit')
    expect(api.changePeriod).not.toHaveBeenCalled()
    await dlg.get('input[type=checkbox]').setValue(true)
    await dlg.get('form').trigger('submit')
    await flushPromises()
    expect(api.changePeriod).toHaveBeenCalledWith(
      'unlock',
      expect.objectContaining({
        month,
        confirmed_unsettled: true,
        financial_reference: '',
        expected_lock_version: 'v1',
      }),
    )
  })

  it('blocks reopening when a later month depends on the signed closing and labels each signed version', async () => {
    const now = record(true, true)
    const event = { month, locked: true, recorded_at: '2026-03-31T22:03:50+08:00', action: '确认月结锁账' }
    api.records.mockResolvedValue({
      ...now,
      periods: [...now.periods, { month: '2099-12', locked: true }],
      history: [
        { ...event, archive_version: 'deadbeef12345' },
        { ...event, locked: false, action: '留痕解锁' },
        { ...event, archive_version: 'deadbeef33333', early_lock: true },
      ],
    })
    const body = await open('records')
    expect(button(body, '留痕解锁')!.attributes('disabled')).toBeDefined()
    expect(body.text()).toContain('2099-12 已锁账')
    expect(body.text()).not.toContain('deadbeef')
    expect(body.text()).toContain('2026-03-31 22:03')
    expect(body.text()).toContain('第 2 次签认')
    expect(body.text()).toContain('第 1 次签认')
    expect(body.text()).toContain('提前锁账')
    expect(body.findAll('a').filter((a) => a.attributes('href')?.includes('deadbeef33333'))).toHaveLength(2)
  })

  it('opens on the first valid cutoff month, inherits the scheduled rule and prevents backdating', async () => {
    api.records.mockResolvedValue({
      ...record(true),
      policy_revision: 41,
      first_cutoff_month: '2099-11',
      active_cutoff: { receipt_day: 0, issue_day: 0 },
      cutoff_rules: [{ effective_month: '2099-10', receipt_day: 23, issue_day: 29 }],
    })
    const body = await open('records')
    await button(body, '收发截账设置')!.trigger('click')
    const dlg = body.get('[role=dialog]')
    expect((dlg.get('input[type=month]').element as HTMLInputElement).value).toBe('2099-11')
    expect(dlg.findAll('select').map((s) => s.element.value)).toEqual(['23', '29'])
    await dlg.get('input[type=month]').setValue('2099-10')
    await dlg.get('textarea').setValue('调整下月收货')
    await dlg.get('form').trigger('submit')
    expect(api.cutoff).not.toHaveBeenCalled()
    expect(button(dlg, '确认新截账规则')!.attributes('disabled')).toBeDefined()
  })
})
