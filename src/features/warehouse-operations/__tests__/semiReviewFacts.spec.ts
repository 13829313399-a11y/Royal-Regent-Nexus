import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import SemiTaskPrice from '../SemiTaskPrice.vue'
import SemiReviewFacts from '../SemiReviewFacts.vue'
import { reviewAmount, searchReview, type ReviewFacts } from '../semiReviewFacts'
import type { TaskPrice } from '@/api/semiFees'
import type { WarehouseDocumentInput } from '@/api/warehouseOperations'

const api = vi.hoisted(() => ({ price: vi.fn() }))
const session = vi.hoisted(() => ({
  auth: undefined as unknown as {
    currentUser: { id: string }
    can: (op: string) => boolean
    authorizationVersion: number
    operate: boolean
  },
}))
vi.mock('@/api/semiFees', () => ({ semiFeesApi: { taskPrice: api.price } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => session.auth }))

const plan: Partial<WarehouseDocumentInput> = {
  task_origin: 'EXTERNAL',
  semi_processor_id: 'proc',
  business_date: '2026-09-02',
  unit: '只',
  item_code: 'MT-02',
  process_state: '待包装',
  quantity: '25',
  purpose: '缝制',
  planned_inputs: [{ item_code: 'MT-01', process_state: '车缝完成', unit: '片', quantity: '40' }],
}
const data: ReviewFacts = {
  review_kind: 'TASK',
  source_no: 'WW-12',
  source_line: '001',
  requester: '仓管',
  original_id: '',
  status: 'PENDING',
  item_name: '成品套',
  quantity: '25',
  unit: '只',
  counterparty: '星禾加工厂',
  reason: '加工申请',
  plan,
}
const price: TaskPrice = { purposes: ['缝制'], rate: '2.345', free: false, total: '58.63' }

beforeEach(() => {
  vi.useFakeTimers()
  setActivePinia(createPinia())
  session.auth = reactive({
    currentUser: { id: 'a' },
    operate: true,
    authorizationVersion: 1,
    can: (op: string) => op === 'semi_operations:read' || (op === 'semi_operations:operate' && session.auth.operate),
  })
  api.price.mockReset()
})
afterEach(() => vi.useRealTimers())

describe('外发开单与原方案复核', () => {
  it.each(['Method Not Allowed', '无法连接服务器，请检查网络或确认后端服务是否可用'])(
    '核价服务中断使用办理说明，保留原方案且可原地重试 %s',
    async (error) => {
      api.price.mockRejectedValueOnce(new Error(error)).mockResolvedValue(price)
      const w = mount(SemiTaskPrice, { props: { plan, editable: true } })
      await vi.advanceTimersByTimeAsync(500)
      expect(w.text()).not.toContain(error)
      expect(w.text()).toContain('工序报价')
      expect(w.text()).toContain('未核价不计应付')
      expect(w.text()).not.toContain('58.63')
      await w.get('button').trigger('click')
      await vi.advanceTimersByTimeAsync(500)
      expect(api.price.mock.calls[0]![0]).toEqual(api.price.mock.calls[1]![0])
      expect(w.text()).toContain('58.63')
      expect(w.text()).not.toContain('重新核价')
      w.unmount()
    },
  )

  it('只按当前单的产品、厂、状态与原单位给出可选工序，不自动改写工序', async () => {
    api.price.mockResolvedValueOnce({ ...price, rate: null, total: null }).mockResolvedValue(price)
    const w = mount(SemiTaskPrice, { props: { plan: { ...plan, purpose: '' }, editable: true } })
    await vi.advanceTimersByTimeAsync(500)
    expect(api.price).toHaveBeenCalledWith(
      expect.objectContaining({ purpose: '', item_code: 'MT-02', unit: '只', processor_id: 'proc' }),
      expect.any(AbortSignal),
    )
    expect(w.emitted('purpose')).toBeUndefined()
    await w.get('button').trigger('click')
    expect(w.emitted('purpose')).toEqual([['缝制']])
    await w.setProps({ plan })
    await vi.advanceTimersByTimeAsync(500)
    expect(w.text()).toContain('2.345 元 / 只')
    expect(w.text()).toContain('58.63 元')
    session.auth.operate = false
    session.auth.authorizationVersion++
    await flushPromises()
    expect(w.text()).toBe('')
    w.unmount()
  })

  it('更换加工厂后旧请求晚到，也不能把旧报价或其他工序补到新单', async () => {
    let resolveOld!: (p: TaskPrice) => void
    api.price
      .mockImplementationOnce(
        () =>
          new Promise<TaskPrice>((res) => {
            resolveOld = res
          }),
      )
      .mockResolvedValueOnce({ purposes: ['包缝'], free: true, rate: '0', total: '0.00' })
    const w = mount(SemiTaskPrice, { props: { plan } })
    await vi.advanceTimersByTimeAsync(500)
    await w.setProps({ plan: { ...plan, semi_processor_id: 'b', purpose: '包缝' } })
    await vi.advanceTimersByTimeAsync(500)
    resolveOld(price)
    await flushPromises()
    expect(w.text()).toContain('本工序免费')
    expect(w.text()).not.toContain('58.63')
    await w.setProps({ plan: { ...plan, task_origin: 'INTERNAL' } })
    await vi.advanceTimersByTimeAsync(500)
    expect(api.price).toHaveBeenCalledTimes(2)
    expect(w.text()).toBe('')
    w.unmount()
  })

  it('审批看到原料逐项、产出与原因，查看历史不向当前报价询价', async () => {
    const proposal = {
      ...data,
      approval: { actor_name: '主管', business_date: '2026-09-04', reason: '第二种原料有误' },
      status: 'REJECTED',
    }
    const w = mount(SemiReviewFacts, { props: { data: proposal } })
    expect(w.text()).toContain('MT-01')
    expect(w.text()).toContain('40 片')
    expect(w.text()).toContain('25 只')
    expect(w.text()).toContain('第二种原料有误')
    expect(searchReview(proposal)).toContain('第二种原料有误')
    await vi.advanceTimersByTimeAsync(500)
    expect(api.price).not.toHaveBeenCalled()
    w.unmount()
  })

  it('只结产出时，主管核对实际欠回 18 只以及应继续追的 25 片', async () => {
    const row = {
      ...data,
      review_kind: 'TASK_CLOSE',
      plan: undefined,
      quantity: '18',
      close_scope: 'OUTPUT_ONLY',
      close_facts: {
        planned: '25',
        received: '7',
        shortage: '18',
        due_date: '2026-09-16',
        inputs: [{ source_no: 'FH-01', item_code: 'MT-01', unit: '片', process_state: '车缝完成', quantity: '25' }],
      },
    }
    const w = mount(SemiReviewFacts, { props: { data: row } })
    expect(reviewAmount(row)).toBe('结差 18 只')
    expect(w.text()).toContain('本次结差 18 只')
    expect(w.text()).toContain('原料继续追收')
    expect(w.text()).toContain('FH-01')
    expect(w.text()).toContain('25 片')
    expect(w.text()).toContain('2026-09-16')
    w.unmount()
  })
})
