import { reactive } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SystemUserManagementView from '../SystemUserManagementView.vue'

enableAutoUnmount(afterEach)

const apiMocks = vi.hoisted(() => ({
  listRegistrationRequests: vi.fn(),
  listUsers: vi.fn(),
  listSystemPositions: vi.fn(),
  listPasswordResetRequests: vi.fn(),
  getPasswordResetRequest: vi.fn(),
  searchPasswordResetCandidates: vi.fn(),
  approvePasswordResetRequest: vi.fn(),
  rejectPasswordResetRequest: vi.fn(),
  reissuePasswordResetRequest: vi.fn(),
  approveRegistrationRequest: vi.fn(),
  rejectRegistrationRequest: vi.fn(),
  updateUserStatus: vi.fn(),
}))

vi.mock('vue-router', () => ({
  onBeforeRouteLeave: vi.fn(),
  onBeforeRouteUpdate: vi.fn(),
  useRouter: () => ({ replace: vi.fn() }),
  useRoute: () => ({ query: { tab: 'password-reset', request_id: 'password-reset-1' } }),
}))

const authContext = vi.hoisted(() => ({
  can: () => true,
  authorizationVersion: 1,
  currentUser: { id: 'qa-reviewer', username: 'admin', display_name: '系统管理员' },
}))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => reactive(authContext) }))

vi.mock('@/api/identity', () => ({ identityApi: { catalog: async () => ({ organizations: [] }) } }))

vi.mock('@/api/system', () => ({ systemApi: apiMocks }))

const matchedRequest = {
  id: 'password-reset-1',
  user_id: 'user-employee',
  username: 'employee',
  display_name: '员工甲',
  contact: '13800000000',
  note: '华兴，工程部',
  factory_id: 'huaxing',
  department: 'engineering',
  status: 'pending',
  reviewer_user_id: null,
  review_comment: '',
  notification_id: 'notification-1',
  submitted_at: '2026-08-02T10:00:00+08:00',
  approved_at: '',
  expires_at: '',
  completed_at: '',
  rejected_at: '',
  created_at: '2026-08-02T10:00:00+08:00',
  updated_at: '2026-08-02T10:00:00+08:00',
  issue_count: 0,
  matched_user: {
    id: 'user-employee',
    username: 'employee',
    display_name: '员工甲',
    status: 'active',
    factory_id: 'huaxing',
    department: 'engineering',
    position: '工程师',
    phone: '13800000000',
    email: 'employee@example.com',
  },
  match_checks: { username: true, display_name: true, contact: true, scope: true },
  can_select_target: false,
  available_actions: ['approve', 'reject'],
} as const

function mountView() {
  return mount(SystemUserManagementView, {
    global: {
      stubs: {
        teleport: { template: '<div><slot /></div>' },
        RouterLink: { template: '<a><slot /></a>' },
      },
    },
  })
}

describe('password reset management runtime', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiMocks.listRegistrationRequests.mockResolvedValue([])
    apiMocks.listUsers.mockResolvedValue([])
    apiMocks.listSystemPositions.mockResolvedValue([])
    apiMocks.listPasswordResetRequests.mockResolvedValue([matchedRequest])
    apiMocks.getPasswordResetRequest.mockResolvedValue(matchedRequest)
    apiMocks.approvePasswordResetRequest.mockResolvedValue({
      request: { ...matchedRequest, status: 'approved', issue_count: 1 },
      expires_at: '2026-08-03T10:00:00+08:00',
      message: '已批准。申请人可在提交申请的原浏览器中设置新密码。',
    })
  })

  it('clears the prior reviewer’s records before fetching in a new authorization context', async () => {
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain(matchedRequest.contact)
    apiMocks.getPasswordResetRequest.mockRejectedValueOnce(new Error('offline'))
    apiMocks.listPasswordResetRequests.mockRejectedValueOnce(new Error('offline'))
    reactive(authContext).authorizationVersion++
    await flushPromises()
    expect(wrapper.text()).not.toContain(matchedRequest.contact)
    expect(wrapper.text()).not.toContain(matchedRequest.matched_user.email)
  })

  it('requires identity confirmation and approves without displaying any secret', async () => {
    const approved = { ...matchedRequest, status: 'approved', issue_count: 1, available_actions: [] }
    let processed = false
    apiMocks.approvePasswordResetRequest.mockImplementation(async () => {
      processed = true
      return { request: approved, message: '已批准。申请人可在提交申请的原浏览器中设置新密码。' }
    })
    apiMocks.listPasswordResetRequests.mockImplementation(async status => {
      const record = processed ? approved : matchedRequest
      return status === record.status ? [record] : []
    })
    const wrapper = mountView()
    await flushPromises()

    const approveButton = wrapper
      .findAll('button')
      .find((button) => button.text().includes('批准并开放自助改密'))
    await approveButton!.trigger('click')
    await wrapper
      .get('textarea[placeholder="例如：已电话核验员工身份"]')
      .setValue('已电话核验员工身份')
    const confirmButton = wrapper
      .findAll('button')
      .find((button) => button.text().includes('确认批准'))
    expect(confirmButton!.attributes('disabled')).toBeDefined()
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await confirmButton!.trigger('click')
    await flushPromises()

    expect(apiMocks.approvePasswordResetRequest).toHaveBeenCalledWith('password-reset-1', {
      review_comment: '已电话核验员工身份',
      identity_verified: true,
      expected_issue_count: 0,
    })
    expect(wrapper.text()).toContain('已批准。申请人可在提交申请的原浏览器中设置新密码。')
    expect(apiMocks.listPasswordResetRequests).toHaveBeenLastCalledWith('approved')
    expect(wrapper.text()).toContain(matchedRequest.id)
    expect(wrapper.text()).not.toContain('指定申请不存在')
    expect(wrapper.text()).not.toContain('复制临时密码')
    expect(wrapper.findAll('button').some((button) => button.text().includes('复制'))).toBe(false)
  })

  it('never offers approval when the request has no matched system user', async () => {
    const unmatched = { ...matchedRequest, user_id: null, matched_user: null, available_actions: ['reject'] }
    apiMocks.getPasswordResetRequest.mockResolvedValue(unmatched)
    apiMocks.listPasswordResetRequests.mockResolvedValue([unmatched])
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('待关联账号')
    expect(
      wrapper.findAll('button').some((button) => button.text().includes('批准并开放自助改密')),
    ).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text().includes('驳回'))).toBe(true)
  })

  it('labels legacy requests as requiring a fresh submission', async () => {
    const legacy = { ...matchedRequest, status: 'legacy_invalid', available_actions: [] }
    apiMocks.getPasswordResetRequest.mockResolvedValue(legacy)
    apiMocks.listPasswordResetRequests.mockResolvedValue([legacy])
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('旧版流程')
    expect(wrapper.text()).toContain('重新提交密码重置申请')
    expect(
      wrapper.findAll('button').some((button) => button.text().includes('批准并开放自助改密')),
    ).toBe(false)
  })
  it.each([true, false])('uses the server reopen eligibility, not expired alone (%s)', async (canReopen) => {
    const expired = { ...matchedRequest, status: 'expired', can_reopen: canReopen, available_actions: canReopen ? ['reissue'] : [] }
    apiMocks.getPasswordResetRequest.mockResolvedValue(expired)
    apiMocks.listPasswordResetRequests.mockResolvedValue([expired])
    const wrapper = mountView(); await flushPromises()
    expect(wrapper.findAll('button').some(button => button.text().includes('重新开放'))).toBe(canReopen)
  })
  it('lets an eligible reviewer link one of two namesakes only after choosing and checking the applicant', async () => {
    const unmatched = { ...matchedRequest, username: '', matched_user: null, user_id: null, can_select_target: true }
    apiMocks.getPasswordResetRequest.mockResolvedValue(unmatched)
    apiMocks.listPasswordResetRequests.mockResolvedValue([unmatched])
    apiMocks.searchPasswordResetCandidates.mockResolvedValue([
      matchedRequest.matched_user,
      { ...matchedRequest.matched_user, id: 'correct', username: 'right-user', factory_id: 'huadeng' },
    ])
    const wrapper = mountView()
    await flushPromises()
    const button = (name: string) => wrapper.findAll('button').find(b => b.text().trim() === name)!
    await button('选择账号并核验').trigger('click')
    await wrapper.get('input[type=search]').setValue('员工甲')
    await button('查找人员').trigger('click')
    await flushPromises()
    const candidates = wrapper.findAll('input[type=radio]')
    expect(candidates).toHaveLength(2)
    expect(candidates.every(c => !(c.element as HTMLInputElement).checked)).toBe(true)
    expect(button('关联此账号并批准').attributes('disabled')).toBeDefined()
    await candidates[1]!.setValue()
    await wrapper.get('input[type=checkbox]').setValue(true)
    await wrapper.get('textarea').setValue('已当面核实申请编号和工号')
    await button('关联此账号并批准').trigger('click')
    await flushPromises()
    expect(apiMocks.approvePasswordResetRequest).toHaveBeenCalledWith(unmatched.id, {
      target_user_id: 'correct', expected_issue_count: 0, identity_verified: true,
      review_comment: '已当面核实申请编号和工号',
    })
  })
  it('hides all review actions when the backend returns a read-only request', async () => {
    const readonly = { ...matchedRequest, available_actions: [] }
    apiMocks.getPasswordResetRequest.mockResolvedValue(readonly)
    apiMocks.listPasswordResetRequests.mockResolvedValue([readonly])
    const wrapper = mountView(); await flushPromises()
    expect(wrapper.findAll('button').some(b => /批准并开放自助改密|选择账号并核验|^驳回$/.test(b.text()))).toBe(false)
  })
  it('never substitutes another account for an unavailable explicit request link', async () => {
    apiMocks.getPasswordResetRequest.mockRejectedValue({ response: { status: 404 } })
    apiMocks.listPasswordResetRequests.mockResolvedValue([
      { ...matchedRequest, id: 'different-request', display_name: '其他可见人员' },
    ])
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('指定申请不存在或不在当前可见范围')
    expect(wrapper.findAll('button').some((b) => b.text().includes('批准并开放自助改密'))).toBe(
      false,
    )
    wrapper.unmount()
  })
})
