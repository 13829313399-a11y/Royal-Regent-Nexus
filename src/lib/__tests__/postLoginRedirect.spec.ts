import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'
import { applyDefaultLanding, logoutToLogin, resolvePostLoginRedirect } from '../postLoginRedirect'

const EmptyView = defineComponent({ template: '<div />' })

describe('logout when the login route cannot open', () => {
  it.each([true, false])('warns locally and preserves unsaved work when declined (offline=%s)', async offline => {
    const router = createTestRouter()
    await router.push('/')
    router.beforeEach(() => {
      if (offline) throw new Error('login chunk unavailable')
      return false
    })
    router.onError(() => {})
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    try {
      await logoutToLogin(router, { logout: async () => { if (offline) throw new Error('offline') } })
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining(offline ? '未能确认退出' : '已退出登录'))
      expect(router.currentRoute.value.path).toBe('/')
    } finally { confirm.mockRestore() }
  })
})

function createTestRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        path: '/',
        component: EmptyView,
        meta: { requiresAuth: true },
      },
      {
        path: '/login',
        component: EmptyView,
        meta: { requiresAuth: false },
      },
      {
        path: '/register',
        component: EmptyView,
        meta: { requiresAuth: false },
      },
      {
        path: '/modules/molding-sample',
        component: EmptyView,
        meta: { requiresAuth: true },
      },
    ],
  })
}

describe('resolvePostLoginRedirect', () => {
  const user: AuthMeResponse = {
    id: 'qc', username: 'qc', display_name: 'QC', roles: ['QC检验员'], permissions: [],
    factory_scopes: ['huaxing'], department_scopes: ['qc'], force_password_change: false,
    grants: [{ role_id: 'position_qc_inspector', role_name: 'QC检验员', factory_id: 'huaxing',
      department: 'qc', permissions: ['qc_inspection:read'], data_scope: 'department' }],
  }
  const can = (_: string, factory: string) => factory === 'huaxing'

  it.each(['position_qc_inspector', 'position_qc_supervisor', 'position_qc_manager'])(
    'defaults a single-factory %s to its workbench but preserves explicit destinations', role_id => {
      const auth = { currentUser: { ...user, grants: [{ ...user.grants[0], role_id }] }, can }
      expect(applyDefaultLanding('/', auth)).toBe('/modules/qc/inspection-operations?factory=huaxing')
      expect(applyDefaultLanding('/account/position', auth)).toBe('/account/position')
    })

  it('retains dashboard for non-QC, cross-factory, admin and data-management accounts', () => {
    for (const role_id of ['admin', 'qc_record_admin', 'position_sales_manager']) {
      expect(applyDefaultLanding('/', { currentUser: { ...user, grants: [{ ...user.grants[0], role_id }] }, can })).toBe('/')
    }
    expect(applyDefaultLanding('/', { currentUser: user, can: () => true })).toBe('/')
    expect(applyDefaultLanding('/', { currentUser: user, can: () => false })).toBe('/')
    expect(applyDefaultLanding('/', { currentUser: { ...user, profile: { primary_department: 'production',
      primary_factory_id: 'huaxing', confirmation_status: 'confirmed', position: '组长' } }, can })).toBe('/')
    expect(applyDefaultLanding('/', { currentUser: { ...user, grants: [...user.grants,
      { ...user.grants[0], factory_id: 'huadeng' }] }, can })).toBe('/')
  })
  it('falls back to the dashboard when redirect points to a public auth page', () => {
    const router = createTestRouter()

    expect(resolvePostLoginRedirect(router, '/register')).toBe('/')
    expect(resolvePostLoginRedirect(router, '/login?redirect=/register')).toBe('/')
  })

  it('keeps a valid protected-page redirect and rejects protocol-relative URLs', () => {
    const router = createTestRouter()

    expect(resolvePostLoginRedirect(router, '/modules/molding-sample?factory=huaxing')).toBe(
      '/modules/molding-sample?factory=huaxing',
    )
    expect(resolvePostLoginRedirect(router, '//example.com')).toBe('/')
  })
})
