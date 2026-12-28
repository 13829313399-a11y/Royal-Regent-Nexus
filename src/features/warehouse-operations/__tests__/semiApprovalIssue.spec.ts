import { describe, it, expect, vi, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import SemiFlowReviewDesk from '../SemiFlowReviewDesk.vue'

const { mockGet, mockPost } = vi.hoisted(() => ({ mockGet: vi.fn(), mockPost: vi.fn() }))
vi.mock('@/lib/http', () => ({ http: { get: mockGet, post: mockPost }, getApiErrorMessage: String }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: { id: 'keeper' }, authorizationVersion: 1 }) }))
const request = {
  id: 'a',
  business_date: '2026-12-01',
  actor_name: '李姐',
  data: {
    review_kind: 'BORROW',
    source_no: 'LL-052',
    source_line: '01',
    status: 'APPROVED',
    source_order: 'SC-1204',
    target_order: 'SC-052',
    counterparty: '一组',
    item_code: 'PT-01',
    item_name: '配套耳片',
    quantity: '4',
    unit: '片',
    source_batch_no: 'RK-1204',
    batch_line: '01',
    batch_lot: '001',
    batch_location: '成品一仓／A01',
    batch_balance: '19',
    requester: '李姐',
    requester_id: 'keeper',
    reason: '借用同料',
    original_id: 'req',
  },
}
const rows = [
  request,
  { ...request, id: 'b', data: { ...request.data, source_no: 'LL-053', stale: true } },
  { ...request, id: 'c', data: { ...request.data, source_no: 'LL-054', status: 'PENDING' } },
  { ...request, id: 'd', data: { ...request.data, source_no: 'LL-055', status: 'EXECUTED', result_id: 'sent' } },
]
async function open(operate: boolean, ready: boolean, review = '') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: SemiFlowReviewDesk }],
  })
  await router.push(review ? '/?review=' + review + '&log_return_row=FLOW12' : ready ? '/?review_status=READY' : '/')
  await router.isReady()
  mockGet.mockResolvedValue({ data: { requests: rows, revision: 4 } })
  const w = mount(SemiFlowReviewDesk, {
    global: {
      plugins: [router, createPinia()],
      stubs: { WarehouseDetailDialog: { template: '<section role="dialog"><slot/><slot name="actions"/></section>' } },
    },
    props: {
      workspace: {
        revision: 4,
        documents: [],
        permissions: { read: true, operate, correct: false },
      } as unknown as WarehouseOperationsWorkspace,
    },
  })
  await flushPromises()
  return w
}
afterEach(() => {
  mockGet.mockReset()
  mockPost.mockReset()
})
describe('业务审批与待发料', () => {
  it('从历史日志只看那一笔已实发，退出定位后能查全部且保留日志返回途径', async () => {
    const w = await open(true, false, 'd')
    expect(w.findAll('article')).toHaveLength(1)
    expect(w.get('article').text()).toContain('LL-055')
    expect(w.get('article').text()).toContain('已实发')
    expect(w.text()).not.toContain('待审批')
    await w
      .findAll('button')
      .find((b) => b.text() === '查看全部审批')!
      .trigger('click')
    await flushPromises()
    expect(w.vm.$route.query).toEqual({ log_return_row: 'FLOW12' })
    expect(w.findAll('article')).toHaveLength(4)
    await w.get('select').setValue('PENDING')
    expect(w.findAll('article')).toHaveLength(1)
    expect(w.get('article').text()).toContain('LL-054')
    w.unmount()
  })
  it('指定申请未读到时禁止误落到其他待审批记录', async () => {
    const w = await open(true, false, 'missing')
    expect(w.findAll('article')).toHaveLength(0)
    expect(w.text()).toContain('未找到指定的申请')
    w.unmount()
  })
  it('从看板进入只显示有效未实发的批准和来源批次，可查仓位及完整原行号', async () => {
    const w = await open(true, true)
    expect(w.findAll('article')).toHaveLength(1)
    const row = w.get('article')
    expect(row.text()).toContain('LL-052')
    expect(row.text()).toContain('来源批 RK-1204 · 行 01')
    expect(row.text()).toContain('申请时结余 19 片')
    expect(row.text()).toContain('实际发料')
    await w.setProps({ search: 'ＲＫ－１２０４ 001' })
    expect(w.findAll('article')).toHaveLength(1)
    w.unmount()
  })
  it('默认待审批，能切到有效待发，不能把过期批准作为当前发料依据', async () => {
    const w = await open(true, false)
    expect(w.findAll('article')).toHaveLength(1)
    expect(w.get('article').text()).toContain('LL-054')
    await w
      .findAll('button')
      .find((b) => b.text().includes('借料与补料待发'))!
      .trigger('click')
    expect(w.findAll('article')).toHaveLength(1)
    expect(w.get('article').text()).toContain('LL-052')
    await w.findAll('select')[0]!.setValue('APPROVED')
    expect(w.findAll('article')).toHaveLength(2)
    const old = w.findAll('article').find((r) => r.text().includes('LL-053'))!
    expect(old.text()).toContain('原批准待重核')
    expect(old.get('button').attributes('disabled')).toBeDefined()
    w.unmount()
  })
  it('保存时账本已变会重读同一个批准，保留日期，只有再次确认才实发', async () => {
    const w = await open(true, true)
    await w.get('article button').trigger('click')
    const form = w.get('form')
    await form.get('input[type=date]').setValue('2026-12-08')
    mockPost.mockRejectedValueOnce({ response: { status: 409 }, toString: () => '账本已变化，请重新读取原单' })
    mockGet.mockResolvedValueOnce({ data: { requests: [rows[1], request], revision: 5 } })
    await form.trigger('submit')
    await flushPromises()
    expect(mockPost).toHaveBeenCalledTimes(1)
    expect(w.get('[role=dialog]').text()).toContain('已重新读取同一张申请')
    expect(w.get('[role=dialog]').text()).not.toContain('请重新读取原单')
    expect(w.get<HTMLInputElement>('input[type=date]').element.value).toBe('2026-12-08')
    mockPost.mockResolvedValueOnce({ data: {} })
    await form.trigger('submit')
    await flushPromises()
    expect(mockPost.mock.calls[1]?.[1]).toMatchObject({
      original_id: 'a',
      expected_revision: 5,
      business_date: '2026-12-08',
    })
    w.unmount()
  })

  it('重读发现已由别人办理，不能将确认按钮转到另一张单', async () => {
    const w = await open(true, true)
    await w.get('article button').trigger('click')
    mockPost.mockRejectedValueOnce({ response: { status: 409 } })
    mockGet.mockResolvedValueOnce({
      data: {
        requests: [
          { ...request, id: 'other' },
          { ...request, data: { ...request.data, status: 'EXECUTED', result_id: 'ok' } },
        ],
        revision: 6,
      },
    })
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.get('[role=dialog]').text()).toContain('已实发')
    expect(w.get('button[type=submit]').attributes('disabled')).toBeDefined()
    await w.get('form').trigger('submit')
    expect(mockPost).toHaveBeenCalledTimes(1)
    w.unmount()
  })

  it('只读角色不能凭链接进入实际发料队列', async () => {
    const w = await open(false, true)
    expect(w.text()).not.toContain('借料与补料待发')
    await w.findAll('select')[0]!.setValue('APPROVED')
    expect(w.findAll('button').some((b) => b.text() === '实际发料')).toBe(false)
    w.unmount()
  })
})
