import { mount, flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Component from '../CartonOrderStockReturnDialog.vue'
import { cartonOrderStockReturnApi as api, type OrderStockReturnPreview } from '@/api/cartonOrderStockReturn'

const auth = reactive({ currentUser: { id: 'warehouse' }, authorizationVersion: 1, permitted: true })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({
  get currentUser() { return auth.currentUser }, get authorizationVersion() { return auth.authorizationVersion },
  can: () => auth.permitted,
}) }))
vi.mock('@/lib/http', () => ({ http: {}, getApiErrorMessage: (error: Error) => error.message }))
vi.mock('@/api/cartonOrderStockReturn', () => ({
  cartonOrderStockReturnApi: { preview: vi.fn(), submit: vi.fn() },
}))
const preview = (): OrderStockReturnPreview => ({
  order_no: 'CT-001', revision: 5, status: 'COMPLETED', source_fingerprint: 'stock-basis-1', blockers: [],
  lines: [{ order_line_id: 'P1', location_id: 'BIN1', location_label: '一仓A', packaging_type: '外箱', paper_quality: 'A33',
    specification: '20*10*5', dimension_unit: 'cm', unit: '个', safe_quantity: '8', blockers: [] }],
})
function open() {
  return mount(Component, { props: { factoryId: 'huaxing', orderNo: 'CT-001', viewerKey: 'viewer' }, global: { stubs: {
    DialogRoot: { template: '<div><slot /></div>' }, DialogOverlay: true, DialogContent: { template: '<section role="dialog"><slot /></section>' },
    DialogTitle: { template: '<h2><slot /></h2>' }, DialogDescription: { template: '<p><slot /></p>' },
  } } })
}
const button = (w: ReturnType<typeof open>, text: string) => w.findAll('button').find(b => b.text() === text)!
async function fill(w: ReturnType<typeof open>, qty = '3') {
  await w.get('[aria-label="CT-001 外箱 一仓A 本次数量"]').setValue(qty)
  await w.get('[aria-label="办理原因"]').setValue('核实实际退回')
}
beforeEach(() => {
  vi.resetAllMocks(); localStorage.clear(); auth.currentUser = { id: 'warehouse' }; auth.authorizationVersion = 1; auth.permitted = true
  vi.mocked(api.preview).mockResolvedValue(preview()); vi.mocked(api.submit).mockResolvedValue(undefined)
})
afterEach(() => vi.restoreAllMocks())

describe('订单库存动作', () => {
  it('opens read-only and submits exact source/bin, quantity and basis only after confirmation', async () => {
    const w = open(); await flushPromises()
    expect(api.submit).not.toHaveBeenCalled()
    expect(w.get('h2').text()).toBe('订单退货')
    expect(w.text()).toContain('原需求和已收记录保留')
    expect(w.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓A 本次数量"]').element.value).toBe('8')
    await fill(w); await w.get('form').trigger('submit'); await flushPromises()
    expect(api.submit).toHaveBeenCalledWith('CT-001', expect.objectContaining({ factory_id: 'huaxing', expected_revision: 5, source_fingerprint: 'stock-basis-1', action: 'RETURN', reason: '核实实际退回', return_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), lines: [{ order_line_id: 'P1', location_id: 'BIN1', quantity: '3' }] }), expect.any(AbortSignal))
    expect(w.emitted('changed')).toHaveLength(1); expect(w.text()).toContain('退货签收与退款'); expect(localStorage.length).toBe(0); w.unmount()
  })
  it('prefills the regular order positions and submits only the actual positive return quantities', async () => {
    const paper = preview().lines[0]!
    vi.mocked(api.preview).mockResolvedValue({
      ...preview(),
      lines: [
        { ...paper, order_line_id: 'P1', safe_quantity: '8.1250' },
        { ...paper, order_line_id: 'P1', location_id: 'BIN2', location_label: '一仓B', safe_quantity: '5' },
        { ...paper, order_line_id: 'P2', packaging_type: '内箱', safe_quantity: '2', blockers: ['待核实供应商'] },
      ],
    })
    const w = open(); await flushPromises()
    const first = w.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓A 本次数量"]')
    const second = w.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓B 本次数量"]')
    const blocked = w.get<HTMLInputElement>('[aria-label="CT-001 内箱 一仓A 本次数量"]')
    expect(first.element.value).toBe('8.1250')
    expect(second.element.value).toBe('5')
    expect(blocked.element.value).toBe('')
    expect(blocked.element.disabled).toBe(true)
    await first.setValue('3.25')
    await second.setValue('0')
    await w.get('[aria-label="办理原因"]').setValue('核实实际退回')
    await w.get('form').trigger('submit'); await flushPromises()
    expect(api.submit).toHaveBeenCalledWith('CT-001', expect.objectContaining({
      action: 'RETURN', lines: [{ order_line_id: 'P1', location_id: 'BIN1', quantity: '3.25' }],
    }), expect.any(AbortSignal))
    expect(api.submit).toHaveBeenCalledTimes(1)
    expect(w.emitted('changed')).toHaveLength(1)
    w.unmount()
  })
  it.each(['9', '-1', '1e2', '0.00001'])('rejects invalid or excessive quantity %s without writing', async qty => {
    const w = open(); await flushPromises(); await fill(w, qty); await w.get('form').trigger('submit'); await flushPromises()
    expect(api.submit).not.toHaveBeenCalled(); expect(w.get('[role="alert"]').text()).toContain('核对数量'); w.unmount()
  })
  it('retains an unknown result across closing/reopening and replays the exact original request after stock changes', async () => {
    vi.mocked(api.submit).mockRejectedValueOnce(new Error('网络中断'))
    const first = open(); await flushPromises(); await fill(first); await first.get('form').trigger('submit'); await flushPromises()
    const body = vi.mocked(api.submit).mock.calls[0]![1]
    expect(first.text()).toContain('结果尚未确认')
    const savedKey = 'carton-order-return:' + JSON.stringify(['warehouse', null, 'huaxing', 'CT-001', 'RETURN'])
    expect(JSON.parse(localStorage.getItem(savedKey)!)).toMatchObject({ kind: 'order', sourceId: 'CT-001', action: 'RETURN', body })
    first.unmount()
    vi.mocked(api.preview).mockResolvedValue({ ...preview(), lines: [], source_fingerprint: 'new-basis', revision: 6 })
    const second = open(); await flushPromises()
    expect(second.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓A 本次数量"]').element.value).toBe('3')
    expect(second.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓A 本次数量"]').element.disabled).toBe(true)
    expect(button(second, '核对原结果 / 重试').attributes('disabled')).toBeUndefined()
    await second.get('form').trigger('submit'); await flushPromises()
    expect(vi.mocked(api.submit).mock.calls[1]![1]).toEqual(body); expect(second.emitted('changed')).toHaveLength(1); second.unmount()
  })
  it('clears definite validation failure but keeps request-ID conflicts frozen for investigation', async () => {
    vi.mocked(api.submit).mockRejectedValueOnce(Object.assign(new Error('库存数量已变化'), { response: { status: 409 } }))
    const w = open(); await flushPromises(); await fill(w); await w.get('form').trigger('submit'); await flushPromises()
    expect(localStorage.length).toBe(0); expect(w.text()).toContain('重新核对可办理数量')
    await button(w, '重新核对来源').trigger('click'); await flushPromises()
    expect(w.get<HTMLInputElement>('[aria-label="CT-001 外箱 一仓A 本次数量"]').element.value).toBe('3')
    vi.mocked(api.submit).mockRejectedValueOnce(Object.assign(new Error('提交标识已用于其他内容'), { response: { status: 409 } }))
    await w.get('form').trigger('submit'); await flushPromises(); expect(localStorage.length).toBe(1); expect(w.text()).toContain('核对原结果 / 重试'); w.unmount()
  })
  it.each([404, 409, 422])('preserves an already-unknown request through authorization refresh and later %s', async status => {
    vi.mocked(api.submit).mockRejectedValueOnce(new Error('提交结果不明'))
    const w = open(); await flushPromises(); await fill(w); await w.get('form').trigger('submit'); await flushPromises()
    const body = vi.mocked(api.submit).mock.calls[0]![1]
    auth.authorizationVersion++; await flushPromises()
    expect(localStorage.length).toBe(1); expect(w.text()).toContain('本次内容已冻结')
    vi.mocked(api.submit).mockRejectedValueOnce(Object.assign(new Error('来源暂不可访问'), { response: { status } }))
    await w.get('form').trigger('submit'); await flushPromises()
    expect(vi.mocked(api.submit).mock.calls[1]![1]).toEqual(body); expect(localStorage.length).toBe(1)
    if (status === 404) { expect(w.text()).not.toContain('一仓A'); expect(button(w, '核对原结果 / 重试').attributes('disabled')).toBeDefined() }
    w.unmount()
  })
  it('does not display persisted private source data or replay until current source access succeeds', async () => {
    vi.mocked(api.submit).mockRejectedValueOnce(new Error('未知结果'))
    const first = open(); await flushPromises(); await fill(first); await first.get('form').trigger('submit'); await flushPromises(); first.unmount()
    vi.mocked(api.preview).mockRejectedValueOnce(Object.assign(new Error('客户责任权限已变化'), { response: { status: 403 } }))
    const second = open(); await flushPromises(); expect(second.text()).not.toContain('一仓A'); expect(localStorage.length).toBe(1)
    expect(button(second, '核对原结果 / 重试').attributes('disabled')).toBeDefined()
    await second.get('form').trigger('submit'); expect(api.submit).toHaveBeenCalledTimes(1)
    await button(second, '重新核对来源').trigger('click'); await flushPromises(); expect(second.text()).toContain('一仓A')
    await second.get('form').trigger('submit'); await flushPromises(); expect(api.submit).toHaveBeenCalledTimes(2); second.unmount()
  })
  it('ignores a previous factory read and does not carry private quantities across scope changes', async () => {
    let complete!: (value: OrderStockReturnPreview) => void
    vi.mocked(api.preview).mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const w = open(); await flushPromises()
    vi.mocked(api.preview).mockResolvedValue({ ...preview(), order_no: 'CT-002', lines: [] })
    await w.setProps({ factoryId: 'huadeng', orderNo: 'CT-002' }); await flushPromises()
    complete(preview()); await flushPromises()
    expect(w.text()).not.toContain('一仓A'); expect(w.text()).toContain('CT-002'); expect(api.submit).not.toHaveBeenCalled(); w.unmount()
  })
  it('revoking permission discards private UI and ignores an old successful write response', async () => {
    let complete!: () => void
    vi.mocked(api.submit).mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const w = open(); await flushPromises(); await fill(w); await w.get('form').trigger('submit'); await flushPromises()
    auth.permitted = false; await flushPromises(); complete(); await flushPromises()
    expect(w.text()).toContain('此操作需要本厂订单和库存权限'); expect(w.text()).not.toContain('一仓A'); expect(w.emitted('changed')).toBeUndefined(); w.unmount()
  })
  it('keeps empty or ambiguous sources blocked rather than treating them as safe stock', async () => {
    vi.mocked(api.preview).mockResolvedValue({ ...preview(), lines: [], blockers: ['原收料没有可验证仓位分摊'] })
    const w = open(); await flushPromises(); expect(w.text()).toContain('没有可验证仓位分摊')
    expect(button(w, '确认实际退货').attributes('disabled')).toBeDefined(); await w.get('form').trigger('submit'); expect(api.submit).not.toHaveBeenCalled(); w.unmount()
  })
  it('does not write if pending request cannot be persisted', async () => {
    const w = open(); await flushPromises(); await fill(w)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('storage denied') })
    await w.get('form').trigger('submit'); await flushPromises(); expect(api.submit).not.toHaveBeenCalled(); expect(w.text()).toContain('尚未提交'); w.unmount()
  })
})
