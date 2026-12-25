import { enableAutoUnmount, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { AxiosError } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ShippingMailAccount, ShippingMailSyncRun } from '@/api/shippingMail'
import { useAuthStore } from '@/stores/auth'
import ShippingEmailImportPanel from '../ShippingEmailImportPanel.vue'
import { shippingTestAuth } from './shippingTestAuth'

const api = vi.hoisted(() => ({
  createShippingMailBatch: vi.fn(),
  getShippingMailAccount: vi.fn(),
  saveShippingMailAccount: vi.fn(),
  testShippingMailAccount: vi.fn(),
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

const duplicate = new File(['duplicate'], '相同原件.pdf')
const fresh = new File(['fresh'], '新增资料.eml')

function reviewResponse() {
  return Object.assign(new AxiosError('Conflict'), { response: { status: 409,
    data: { detail: { code: 'shipping_duplicate_confirmation', indices: [0], confirmation: 'review-id' } } } })
}

async function selectMail(wrapper: VueWrapper, files: File[]) {
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: files, configurable: true })
  await input.trigger('change')
  await flushPromises()
}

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
    api.listShippingMailRuns.mockResolvedValueOnce([syncRun({ fetched: 1, imported: 1, confirmed: 0,
      message: '拉取 1 封，新增 1 封，本次仅收件，等待有确认权限的人员核对' })])
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()
    expect(wrapper.text()).toContain('手动同步仅收件')
    expect(wrapper.get('[role=status]').text()).toContain('本次仅收件，等待有确认权限的人员核对')
    expect(wrapper.text()).not.toContain('创建柜货单')
    auth.$patch({ permissions: ['shipping:read', 'shipping:import', 'shipping:confirm'] })
    await flushPromises()
    expect(wrapper.text()).toContain('自动制单需维护权限')
    expect(wrapper.text()).toContain('导入工厂排期')
    expect(wrapper.text()).not.toContain('创建柜货单')
    api.listShippingMailBatches.mockRejectedValueOnce(new Error('读取失败'))
    auth.$patch({ permissions: ['shipping:read'] })
    await flushPromises()
    const records = wrapper.get('[aria-label="解析记录"]')
    expect(records.find('[role="alert"]').exists()).toBe(true)
    expect(records.text()).not.toMatch(/出货通知|暂无解析记录|删除/)
  })

  it('waits for explicit confirmation for the shown site before retrying a duplicate', async () => {
    api.createShippingMailBatch.mockRejectedValueOnce(reviewResponse()).mockResolvedValue({ batch: null, items: [] })
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huadeng' } })
    await selectMail(wrapper, [duplicate, fresh])
    const review = wrapper.get('[role=alert]')
    expect(review.text()).toContain('相同原件.pdf')
    expect(review.text()).not.toContain('新增资料.eml')
    expect(api.createShippingMailBatch).toHaveBeenCalledTimes(1)
    await review.findAll('button').find(b => b.text() === '确认收录到华登')!.trigger('click')
    await flushPromises()
    expect(api.createShippingMailBatch).toHaveBeenLastCalledWith('huadeng', [duplicate, fresh], 'review-id')
    expect(wrapper.text()).not.toContain('确认收录到')
  })

  it('allows only new files, cancellation and clearing pending reviews on switching site', async () => {
    api.createShippingMailBatch.mockRejectedValueOnce(reviewResponse()).mockResolvedValueOnce({ batch: null, items: [] })
      .mockRejectedValue(reviewResponse())
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await selectMail(wrapper, [duplicate, fresh])
    await wrapper.get('[role=alert]').findAll('button').find(b => b.text().includes('只收录其余'))!.trigger('click')
    await flushPromises()
    expect(api.createShippingMailBatch).toHaveBeenLastCalledWith('huaxing', [fresh])
    await selectMail(wrapper, [duplicate])
    await wrapper.get('[role=alert]').findAll('button').find(b => b.text() === '取消本批')!.trigger('click')
    expect(wrapper.text()).not.toContain('相同原件.pdf')
    await selectMail(wrapper, [duplicate])
    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    expect(wrapper.text()).not.toContain('确认收录到')
    expect(wrapper.text()).not.toContain('相同原件.pdf')
    expect(api.createShippingMailBatch).toHaveBeenCalledTimes(4)
  })

  it('discards a late duplicate warning, account, batch and sync history from another factory', async () => {
    let reject!: (error: AxiosError) => void
    api.createShippingMailBatch.mockReturnValueOnce(new Promise((_resolve, fail) => { reject = fail }))
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await selectMail(wrapper, [duplicate])
    api.getShippingMailAccount.mockResolvedValue(mailbox)
    api.listShippingMailBatches.mockResolvedValue([{ factory_id: 'huaxing', id: 'hx' }])
    api.listShippingMailRuns.mockResolvedValue([syncRun()])
    await wrapper.setProps({ factoryId: 'huakang-a' })
    reject(reviewResponse())
    await flushPromises()
    expect(wrapper.text()).toContain('解析记录（0）')
    expect(wrapper.text()).not.toContain('确认收录到')
    expect(wrapper.text()).not.toContain('相同原件.pdf')
    expect(wrapper.get('[role=status]').text()).toBe('')
    expect(wrapper.text()).toContain('尚未配置邮箱')
  })

  it('shows the cross-site skip count even when nothing new was imported', async () => {
    api.listShippingMailRuns.mockResolvedValue([syncRun({ fetched: 1, imported: 0, confirmed: 0,
      message: '拉取 1 封，新增 0 封，已跳过其他厂区收录的相同邮件 1 封' })])
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()
    expect(wrapper.get('[role=status]').text()).toContain('已跳过其他厂区收录的相同邮件 1 封')
  })

  it('keeps the current mailbox folder and scheduled collection setting on save', async () => {
    const config = { ...mailbox, enabled: true, folder: 'Shipping/HX' }
    api.getShippingMailAccount.mockResolvedValue(config)
    api.saveShippingMailAccount.mockResolvedValue(config)
    api.testShippingMailAccount.mockResolvedValue({ ok: true })
    const wrapper = mount(ShippingEmailImportPanel, { props: { factoryId: 'huaxing' } })
    await flushPromises()
    const folder = wrapper.get<HTMLInputElement>('input[placeholder="INBOX"]')
    expect(folder.element.value).toBe('Shipping/HX')
    await folder.setValue(' 华兴专用 ')
    await wrapper.findAll('button').find(button => button.text() === '保存并连接')!.trigger('click')
    await flushPromises()
    expect(api.saveShippingMailAccount).toHaveBeenCalledWith(expect.objectContaining({
      factory_id: 'huaxing', enabled: true, folder: '华兴专用',
    }))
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
