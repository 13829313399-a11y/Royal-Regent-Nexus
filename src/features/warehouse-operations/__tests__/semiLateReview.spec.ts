import { beforeEach, afterEach, describe, it, expect, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import SemiLateReview from '../SemiLateReview.vue'
const mock = vi.hoisted(() => ({ auth: undefined as any, get: vi.fn(), post: vi.fn() }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => mock.auth }))
vi.mock('@/lib/http', () => ({ http: { get: mock.get, post: mock.post }, getApiErrorMessage: () => '业务已变化' }))
let w: VueWrapper | undefined
const state = (status = 'PENDING', can_review = true) => ({
  data: {
    revision: 12,
    receipt_id: 'R',
    status,
    can_review,
    reversed: false,
    basis: { confirmed: true, disputed: false, unconfirmed: false, deduction: true },
    current_basis: { confirmed: true },
    review:
      status === 'FINANCE_PENDING'
        ? { evidence: 'PAPER', reason: '核对原件', actor: '主管', day: '2026-12-08' }
        : undefined,
  },
})
const button = (s: string) => w!.findAll('button').find((b) => b.text() === s)!
beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
  mock.auth = reactive({ currentUser: { id: 'a' }, authorizationVersion: 1, isConfirmingSession: false })
  const pinia = createPinia()
  setActivePinia(pinia)
  mock.get.mockResolvedValue(state())
  w = mount(SemiLateReview, { props: { id: 'R', allow: true }, global: { plugins: [pinia] } })
})
afterEach(() => {
  w?.unmount()
  sessionStorage.clear()
})
describe('semi original late receipt review', () => {
  it('requires supervisor and does not give an ordinary receipt a repeated approval', async () => {
    mock.get.mockResolvedValue(state('NOT_REQUIRED'))
    await w!.setProps({ id: 'R2' })
    await flushPromises()
    expect(w!.text()).toContain('无需重复复核')
    expect(button('主管核对本次补回')).toBeUndefined()
    mock.get.mockResolvedValue(state('PENDING', false))
    await w!.setProps({ id: 'R3' })
    await flushPromises()
    expect(button('主管核对本次补回')).toBeUndefined()
  })
  it('keeps unsaved fields on refresh and posts only a bounded conclusion; financial follow-up stays visible', async () => {
    await flushPromises()
    await button('主管核对本次补回').trigger('click')
    await w!.get('select').setValue('FINANCE_PENDING')
    await w!.get('input[maxlength="128"]').setValue('PAPER')
    await w!.get('textarea').setValue('核对原件')
    mock.get.mockResolvedValue({ ...state(), data: { ...state().data, revision: 13 } })
    await button('刷新核对（保留填写）').trigger('click')
    await flushPromises()
    expect((w!.get('textarea').element as HTMLTextAreaElement).value).toBe('核对原件')
    expect((w!.get('input[maxlength="128"]').element as HTMLInputElement).value).toBe('PAPER')
    await w!.get('input[type="checkbox"]').setValue(true)
    mock.post.mockResolvedValue({ data: { id: 'review' } })
    mock.get.mockResolvedValue(state('FINANCE_PENDING'))
    await w!.get('form').trigger('submit')
    await flushPromises()
    expect(mock.post).toHaveBeenCalledWith(
      '/warehouse-operations/semi/late-review',
      expect.objectContaining({
        original_id: 'R',
        outcome: 'FINANCE_PENDING',
        evidence: 'PAPER',
        expected_revision: 13,
        reason: '核对原件',
      }),
    )
    expect(mock.post.mock.calls[0]![1]).not.toHaveProperty('quantity')
    expect(w!.text()).toContain('待财务处理')
    expect(button('主管核对本次补回')).toBeUndefined()
  })
  it('never applies a late read to a changed identity', async () => {
    await flushPromises()
    let release: (v: unknown) => void = () => {}
    mock.get.mockImplementationOnce(() => new Promise((r) => (release = r)))
    await w!.setProps({ id: 'OLD' })
    mock.get.mockResolvedValue(state('NOT_REQUIRED'))
    mock.auth.currentUser = { id: 'b' }
    mock.auth.authorizationVersion++
    await flushPromises()
    release(state('PENDING'))
    await flushPromises()
    expect(w!.text()).toContain('无需重复复核')
    expect(mock.post).not.toHaveBeenCalled()
  })
})
