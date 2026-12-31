import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'

const api = vi.hoisted(() => ({ getMe: vi.fn(), login: vi.fn(), logout: vi.fn(), changePassword: vi.fn() }))
vi.mock('@/api/auth', () => ({ authApi: api }))
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, createWebHistory: actual.createMemoryHistory }
})

import { router, refreshAndRevalidateAuthorization } from '@/router'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { installIdentitySync } from '@/lib/identitySync'
import { registerFactoryChangeGuard } from '@/lib/factoryChangeGuard'
import { collaborationApi } from '@/api/collaboration'

function user(primaryFactoryId: string, id = 'a'): AuthMeResponse {
  return {
    id, username: id, display_name: id, roles: [], permissions: [], grants: [],
    factory_scopes: ['*'], department_scopes: ['*'], force_password_change: false,
    profile: { primary_factory_id: primaryFactoryId, primary_department: 'production', position: '', confirmation_status: 'confirmed' },
  }
}

describe('authenticated factory context with real navigation guards', () => {
  beforeEach(async () => {
    vi.resetAllMocks()
    setActivePinia(createPinia())
    api.getMe.mockImplementation(async () => useAuthStore().currentUser ?? user('huakang-a'))
    await router.replace('/login?logged_out=1')
  })

  it('moves old shipping bookmarks and retains the factory, panel, sheet and hash', async () => {
    api.getMe.mockResolvedValue({ ...user('huakang-a'), permissions: ['shipping:read'] })
    await router.replace('/modules/pmc-warehouse/shipping-management?factory=huadeng&tab=so&sheet=test-42#items')
    expect(router.currentRoute.value.fullPath).toBe('/modules/shipping/shipping-management?factory=huadeng&tab=so&sheet=test-42#items')
    expect(router.currentRoute.value.name).toBe('shipping-management')
    expect(useAppStore().activeFactoryId).toBe('huadeng')
    await router.replace('/modules/shipping')
    expect(router.currentRoute.value.fullPath).toBe('/modules/shipping?factory=huadeng')
    await router.replace('/modules/shipping?factory=huakang-c')
    expect(router.currentRoute.value.fullPath).toBe('/?factory=huakang-c')
    await router.replace('/modules/shipping?factory=group')
    expect(router.currentRoute.value.fullPath).toBe('/?factory=group')
  })

  it('does not use a prior factory for malformed shipping links or expose a denied department', async () => {
    api.getMe.mockResolvedValue(user('huaxing'))
    await router.replace('/modules/shipping?factory=huaxing')
    expect(router.currentRoute.value.fullPath).toBe('/?factory=huaxing')
    for (const query of ['factory=huaxing&factory=huadeng', 'factory=unknown', 'factory=']) {
      await router.replace('/modules/pmc-warehouse/shipping-management?' + query)
      expect(router.currentRoute.value.fullPath).toBe('/?factory=group')
      expect(useAppStore().activeFactoryId).toBe('group')
    }
  })

  it('initializes a login before the dashboard resolves, keeping the / route', async () => {
    api.login.mockResolvedValue(user('huakang-b'))
    await useAuthStore().login({ username: 'b', password: 'test-password' })
    const observed: string[] = []
    const remove = router.beforeResolve(() => { observed.push(useAppStore().activeFactoryId) })
    try {
      await router.replace('/')
      expect(router.currentRoute.value.fullPath).toBe('/')
      expect(observed).toEqual(['huakang-b'])
    } finally { remove() }
  })

  it('restores /auth/me before allowing the protected page', async () => {
    api.getMe.mockResolvedValue(user('huadeng'))
    expect(useAuthStore().currentUser).toBeNull()
    const observed: string[] = []
    const remove = router.beforeResolve(() => { observed.push(useAppStore().activeFactoryId) })
    try {
      await router.replace('/')
      expect(observed).toEqual(['huadeng'])
      expect(api.getMe).toHaveBeenCalled()
    } finally { remove() }
  })

  it.each([false, true])('refreshes the scheduled identity at server T, keeping an open form=%s', async (formOpen) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    // Browser wall-clock skew does not move the server's transition boundary.
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2040-01-01T00:00:00Z'))
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
    const before = user('huakang-a')
    before.identity = { identity_mode: 'v2', identity_version: 1, employment_epoch: 1, employment_status: 'active',
      primary_assignment: null, active_assignments_summary: [], assignments: [], primary_factory_id: 'huakang-a',
      primary_department: 'production', position: '', server_now: '2026-09-27T00:00:00Z',
      next_transition_at: '2026-09-27T00:00:20Z', effective_context_key: 'before' }
    useAuthStore().applySession(before)
    api.getMe.mockResolvedValue(before)
    await router.replace(formOpen ? '/modules/pmc-warehouse' : '/')
    const stop = installIdentitySync(router, pinia)
    const changed = vi.fn()
    window.addEventListener('authorization-context-changed', changed)
    try {
      api.getMe.mockClear()
      api.getMe.mockResolvedValue({ ...user('huakang-b'), identity: { ...before.identity,
        primary_factory_id: 'huakang-b', effective_context_key: 'after', server_now: '2026-09-27T00:00:20Z', next_transition_at: null } })
      await vi.advanceTimersByTimeAsync(19_999)
      expect(api.getMe).not.toHaveBeenCalled()
      expect(useAppStore().activeFactoryId).toBe('huakang-a')
      await vi.advanceTimersByTimeAsync(201)
      expect(api.getMe).toHaveBeenCalledTimes(1)
      expect(useAuthStore().currentUser?.profile?.primary_factory_id).toBe('huakang-b')
      expect(useAppStore().activeFactoryId).toBe(formOpen ? 'huakang-a' : 'huakang-b')
      expect(changed).toHaveBeenCalledTimes(1)
      if (formOpen) {
        await router.replace('/')
        expect(useAppStore().activeFactoryId).toBe('huakang-b')
      }
    } finally {
      stop()
      window.removeEventListener('authorization-context-changed', changed)
      vi.useRealTimers()
      vi.restoreAllMocks()
    }
  })

  it('opens the rebuilt UV workspace only with an explicit A factory and current permission', async () => {
    await router.replace('/modules/production/production-plan?factory=huakang-a')
    expect(router.currentRoute.value.name).toBe('module-detail')
    useAuthStore().applySession({...user('huakang-a'),permissions:['uv_ops:read'],effective_access:[{permission_code:'uv_ops:read',factory_id:'huakang-a',department:'production',effect:'allow',allowed:true,source_type:'role_binding',source_ids:['uv']} ]})
    await router.push('/modules/production/uv-printing?factory=huakang-a')
    expect(router.currentRoute.value.fullPath).toBe('/modules/production/uv-printing/live?factory=huakang-a')
    await router.replace('/modules/production/uv-printing/live?factory=huakang-b')
    expect(router.currentRoute.value.fullPath).toBe('/modules/production?factory=huakang-b')
  })

  it('lets the explicit deep link win over the registered factory', async () => {
    await router.replace('/modules/pmc-warehouse?factory=huadeng')
    expect(useAppStore().activeFactoryId).toBe('huadeng')
    expect(router.currentRoute.value.query.factory).toBe('huadeng')
    api.getMe.mockResolvedValue(user('huakang-c'))
    await refreshAndRevalidateAuthorization(useAuthStore(), router)
    expect(useAppStore().activeFactoryId).toBe('huadeng')
  })

  it('keeps a collaboration URL intact without reapplying its stale factory on refresh', async () => {
    useAuthStore().applySession({...user('huakang-a'), internal_member: true})
    const capabilities = vi.spyOn(collaborationApi, 'get')
    try {
      await router.replace('/people?factory=huakang-a&org_unit_id=huakang-a')
      const app = useAppStore()
      app.setActiveFactory('huakang-b')
      await refreshAndRevalidateAuthorization(useAuthStore(), router)
      expect(router.currentRoute.value.fullPath).toBe('/people?factory=huakang-a&org_unit_id=huakang-a')
      expect(app.activeFactoryId).toBe('huakang-b')
      expect(capabilities).not.toHaveBeenCalled()
    } finally { capabilities.mockRestore() }
  })

  it.each(['huadeng', 'group'])('returns retired material links to Sales in the %s context', async (factory) => {
    useAuthStore().applySession({ ...user('huaxing'), permissions: ['indonesia_material:read'] })
    await router.replace(`/modules/sales-business/indonesia-material-shipment?factory=${factory}&view=detail#im-main`)
    expect(router.currentRoute.value.fullPath).toBe(`/modules/sales-business?factory=${factory}`)
    expect(useAppStore().activeFactoryId).toBe(factory)
  })

  it('QC factory navigation asks the frame guard before shared context changes', async () => {
    useAuthStore().applySession({ ...user('huaxing'), permissions: ['qc_inspection:read'] })
    const path = '/modules/qc/inspection-operations'
    await router.replace(path + '?factory=huaxing')
    const guard = vi.fn().mockReturnValue(false)
    const unregister = registerFactoryChangeGuard(guard)
    try {
      await router.push(path + '?factory=huakang-a')
      expect(guard).toHaveBeenCalledTimes(1)
      expect(useAppStore().activeFactoryId).toBe('huaxing')
      expect(router.currentRoute.value.query.factory).toBe('huaxing')
      await router.push('/modules/qc?factory=huaxing')
      expect(router.currentRoute.value.path).toBe(path)
      guard.mockReturnValue(true)
      await router.push(path + '?factory=huakang-a')
      expect(useAppStore().activeFactoryId).toBe('huakang-a')
      await router.push(path + '?factory=group')
      expect(useAppStore().activeFactoryId).toBe('group')
      expect(router.currentRoute.value.query.factory).toBe('group')
    } finally { unregister() }
  })

  it.each(['not-a-factory', '*', ''])( 'ignores invalid deep link %s', async (factory) => {
    await router.replace({ path: '/modules/pmc-warehouse', query: { factory } })
    expect(useAppStore().activeFactoryId).toBe('huakang-a')
  })

  it('restores a session on /login and resolves the protected deep-link redirect', async () => {
    await router.replace('/login?redirect=' + encodeURIComponent('/modules/pmc-warehouse?factory=huadeng'))
    expect(router.currentRoute.value.fullPath).toBe('/modules/pmc-warehouse?factory=huadeng')
    expect(useAppStore().activeFactoryId).toBe('huadeng')
  })

  it('keeps explicit logout on the login page without a session probe', async () => {
    useAuthStore().applySession(user('huakang-c'))
    await router.replace('/login?logged_out=1&redirect=/')
    expect(router.currentRoute.value.name).toBe('login')
    expect(api.getMe).not.toHaveBeenCalled()
  })

  it.each([undefined, '/modules/pmc-warehouse?factory=huadeng'])(
    'preserves factory through forced password change and redirect %s', async (redirect) => {
      useAuthStore().applySession({ ...user('huakang-c'), force_password_change: true })
      await router.replace(redirect ?? '/')
      expect(router.currentRoute.value.name).toBe('change-password')
      expect(useAppStore().activeFactoryId).toBe(redirect ? 'huadeng' : 'huakang-c')
      api.changePassword.mockResolvedValue(user('huakang-c'))
      await useAuthStore().changePassword({ current_password: 'old-pass', new_password: 'new-pass', confirm_password: 'new-pass' })
      await router.replace({ name: 'change-password', query: redirect ? { redirect } : {} , force: true })
      expect(router.currentRoute.value.fullPath).toBe(redirect ?? '/')
      expect(useAppStore().activeFactoryId).toBe(redirect ? 'huadeng' : 'huakang-c')
    },
  )

  it('preserves manual choice on navigation, focus refresh and avatar responses', async () => {
    await router.replace('/')
    useAppStore().setActiveFactory('huadeng')
    await router.replace('/people')
    await refreshAndRevalidateAuthorization(useAuthStore(), router)
    useAuthStore().applySession({ ...user('huakang-a'), avatar_url: '/avatar.png' })
    expect(useAppStore().activeFactoryId).toBe('huadeng')
  })

  it('syncs an official primary-factory change once during a direct permission refresh', async () => {
    await router.replace('/')
    useAppStore().setActiveFactory('huakang-b')
    api.getMe.mockResolvedValue(user('huadeng'))
    await useAuthStore().refreshSession()
    expect(useAppStore().activeFactoryId).toBe('huadeng')
    useAppStore().setActiveFactory('huakang-d')
    await refreshAndRevalidateAuthorization(useAuthStore(), router)
    expect(useAppStore().activeFactoryId).toBe('huakang-d')
  })

  it('clears expired-session selection and initializes the next account', async () => {
    await router.replace('/')
    useAppStore().setActiveFactory('huadeng')
    api.getMe.mockRejectedValue({ response: { status: 401 } })
    await refreshAndRevalidateAuthorization(useAuthStore(), router)
    expect(router.currentRoute.value.name).toBe('login')
    expect(useAppStore().authenticatedFactoryContext).toBeNull()
    api.login.mockResolvedValue(user('huaxing', 'b'))
    await useAuthStore().login({ username: 'b', password: 'test-password' })
    await router.replace('/')
    expect(useAppStore().activeFactoryId).toBe('huaxing')
  })

  it('keeps an open business form on its original factory when the official assignment changes', async () => {
    await router.replace('/modules/pmc-warehouse')
    expect(useAppStore().activeFactoryId).toBe('huakang-a')
    api.getMe.mockResolvedValue(user('huadeng'))
    await refreshAndRevalidateAuthorization(useAuthStore(), router)
    expect(useAppStore().activeFactoryId).toBe('huakang-a')
    expect(useAuthStore().currentUser?.profile?.primary_factory_id).toBe('huadeng')
    await router.replace('/')
    expect(useAppStore().activeFactoryId).toBe('huadeng')
  })

  it('does not turn factory context into a grant for a strictly protected page', async () => {
    await router.replace('/modules/production/three-d-printing?factory=huakang-a')
    expect(router.currentRoute.value.name).not.toBe('three-d-printing-management')
    expect(useAuthStore().can('three_d_printing:read', 'huakang-a', 'three-d-printing')).toBe(false)
  })

  it('does not let a late old navigation overwrite the new account factory', async () => {
    let finishProbe: (value: AuthMeResponse) => void = () => undefined
    let probeStarted: () => void = () => undefined
    const started = new Promise<void>((resolve) => { probeStarted = resolve })
    api.getMe.mockImplementationOnce(() => new Promise<AuthMeResponse>((resolve) => {
      finishProbe = resolve
      probeStarted()
    }))
    const oldNavigation = router.push('/modules/pmc-warehouse?factory=huadeng')
    await started
    api.login.mockResolvedValue(user('huakang-b', 'b'))
    await useAuthStore().login({ username: 'b', password: 'test-password' })
    await router.replace('/')
    finishProbe(user('huakang-a'))
    await oldNavigation
    expect(router.currentRoute.value.fullPath).toBe('/')
    expect(useAuthStore().currentUser?.id).toBe('b')
    expect(useAppStore().activeFactoryId).toBe('huakang-b')
  })
})
