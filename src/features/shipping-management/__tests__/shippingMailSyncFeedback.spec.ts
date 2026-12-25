import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { AxiosError } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ShippingMailAccount, ShippingMailSyncRun } from '@/api/shippingMail'
import { useAuthStore } from '@/stores/auth'
import ShippingEmailImportPanel from '../ShippingEmailImportPanel.vue'
import { shippingTestAuth } from './shippingTestAuth'

const api = vi.hoisted(() => ({
  getShippingMailAccount: vi.fn(),
  listShippingMailBatches: vi.fn(),
  listShippingMailRuns: vi.fn(),
  syncShippingMailAccount: vi.fn(),
}))

vi.mock('@/api/shippingMail', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/shippingMail')>(),
  ...api,
}))

const mailbox: ShippingMailAccount = {
  configured: true,
  factory_id: 'huaxing',
  host: 'imap.example.com',
  port: 993,
  username: 'shipping@example.com',
  use_ssl: true,
  folder: 'INBOX',
  enabled: false,
  has_password: true,
  last_sync_at: '',
  last_status: 'idle',
  last_error: '',
}

function syncRun(overrides: Partial<ShippingMailSyncRun> = {}): ShippingMailSyncRun {
  return {
    id: 'mailrun-test', factory_id: 'huaxing', trigger: 'manual', status: 'ok',
    fetched: 50, imported: 46, confirmed: 4, failed: 0, message: '',
    started_at: '2026-11-30T10:00:00', finished_at: '2026-11-30T10:08:00', ...overrides,
  }
}

function syncButton(wrapper: VueWrapper) {
  const button = wrapper.findAll('button').find((item) => /立即同步|同步中/.test(item.text()))
  if (!button) throw new Error('找不到邮箱同步按钮')
  return button
}

function pendingRun() {
  let finish!: (run: ShippingMailSyncRun) => void
  const promise = new Promise<ShippingMailSyncRun>((resolve) => { finish = resolve })
  api.syncShippingMailAccount.mockReturnValueOnce(promise)
  return finish
}

enableAutoUnmount(afterEach)

describe('shipping mailbox sync feedback', () => {
  beforeEach(() => {
    shippingTestAuth()
    vi.resetAllMocks()
    api.getShippingMailAccount.mockImplementation(async (factoryId: string) => ({ ...mailbox, factory_id: factoryId }))
    api.listShippingMailBatches.mockResolvedValue([])
    api.listShippingMailRuns.mockResolvedValue([])
  })

  afterEach(() => vi.useRealTimers())

  it('explains the available sync steps and never shows sample records as mailbox history', async () => {
    const auth = useAuthStore()
    auth.$patch({ permissions: ['shipping:read', 'shipping:import'] })
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()
    expect(wrapper.text()).toContain('手动同步仅收件')
    expect(wrapper.text()).not.toContain('创建SO出货表')
    auth.$patch({ permissions: ['shipping:read', 'shipping:import', 'shipping:confirm'] })
    await flushPromises()
    expect(wrapper.text()).toContain('自动制单需维护权限')
    expect(wrapper.text()).toContain('导入工厂排期')
    expect(wrapper.text()).not.toContain('创建SO出货表')
    api.listShippingMailBatches.mockRejectedValueOnce(new Error('读取失败'))
    auth.$patch({ permissions: ['shipping:read'] })
    await flushPromises()
    const records = wrapper.get('[aria-label="解析记录"]')
    expect(records.find('[role="alert"]').exists()).toBe(true)
    expect(records.text()).not.toMatch(/出货通知|暂无解析记录|删除/)
  })

  it('shows a local progress message and keeps the completed counts next to the action', async () => {
    const finish = pendingRun()
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()

    await syncButton(wrapper).trigger('click')
    expect(wrapper.get('[role="status"]').text()).toContain('正在同步邮箱')
    expect((syncButton(wrapper).element as HTMLButtonElement).disabled).toBe(true)

    finish(syncRun())
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toContain('拉取 50 封，新增 46 封，生成 4 条 SO 排期')
    expect((syncButton(wrapper).element as HTMLButtonElement).disabled).toBe(false)
    expect(api.listShippingMailBatches).toHaveBeenCalledWith('huaxing')
    expect(api.syncShippingMailAccount).toHaveBeenCalledTimes(1)
  })

  it('displays the backend failure even when the HTTP request succeeds', async () => {
    api.syncShippingMailAccount.mockResolvedValue(syncRun({ status: 'error', message: '邮箱授权码失效' }))
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()

    await syncButton(wrapper).trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toBe('同步失败。邮箱授权码失效')
  })

  it('recovers a running sync after a gateway timeout and displays its eventual result', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    api.syncShippingMailAccount.mockImplementationOnce(async (factoryId: string, options: { requestId: string }) => {
      const id = `mailrun-${factoryId}-${options.requestId}`
      api.listShippingMailRuns.mockResolvedValueOnce([syncRun({ id, status: 'running', finished_at: '' })])
        .mockResolvedValueOnce([syncRun({ id })])
      throw Object.assign(new AxiosError('Gateway timeout'), { response: { status: 504 } })
    })
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()

    await syncButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('正在同步邮箱')
    expect((syncButton(wrapper).element as HTMLButtonElement).disabled).toBe(true)

    await vi.advanceTimersByTimeAsync(3000)

    expect(wrapper.get('[role="status"]').text()).toContain('新增 46 封')
    expect(api.listShippingMailBatches.mock.calls).toEqual([['huaxing'], ['huaxing']])
    expect(api.syncShippingMailAccount).toHaveBeenCalledTimes(1)
  })

  it('does not report a different run as the result of a timed-out submission', async () => {
    api.listShippingMailRuns.mockResolvedValueOnce([syncRun({ id: 'previous-run' })])
      .mockResolvedValueOnce([syncRun({ id: 'unrelated-run' })])
    api.syncShippingMailAccount.mockRejectedValue(Object.assign(new AxiosError('Gateway timeout'), { response: { status: 504 } }))
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()

    await syncButton(wrapper).trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toContain('暂未确认同步结果')
    expect(api.syncShippingMailAccount).toHaveBeenCalledWith('huaxing', { requestId: expect.stringMatching(/^[0-9a-f]{32}$/) })
  })

  it('restores completed history on load and distinguishes a successful empty sync', async () => {
    api.listShippingMailRuns.mockResolvedValue([syncRun({ fetched: 0, imported: 0, confirmed: 0 })])
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toBe('同步完成。没有新邮件。')
    expect(api.syncShippingMailAccount).not.toHaveBeenCalled()
  })

  it('does not show a previous factory result when the factory changes during sync', async () => {
    const finish = pendingRun()
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()
    await syncButton(wrapper).trigger('click')

    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    finish(syncRun())
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toBe('')
    expect(api.listShippingMailBatches.mock.calls).toEqual([['huaxing'], ['huadeng']])
    expect(api.getShippingMailAccount).toHaveBeenLastCalledWith('huadeng')
  })
})
