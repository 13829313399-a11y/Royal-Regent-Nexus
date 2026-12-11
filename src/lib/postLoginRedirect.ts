import type { Router } from 'vue-router'
import type { AuthMeResponse } from '@/api/auth'
import { productionFactoryContextIds } from '@/data/enterpriseMock'

const DASHBOARD_PATH = '/'

export async function logoutToLogin(router: Router, auth: { logout: () => Promise<void> }) {
  // The store clears local state even if the server could not revoke its HttpOnly cookie.
  const query: Record<string, string> = { logged_out: '1' }
  try {
    await auth.logout()
  } catch {
    query.logout_failed = '1'
  }
  const target = { name: 'login', query }
  try {
    if (!await router.replace(target)) return
  } catch {
    // Offline clients may not have the login page chunk. Warn without loading it.
  }
  const status = query.logout_failed
    ? '未能确认退出，本浏览器可能仍处于登录状态。请恢复网络后重试退出。'
    : '已退出登录，但未能关闭当前页面。'
  if (window.confirm(status + '\n重新打开登录页可能丢失未保存的内容。现在打开吗？')) {
    window.location.replace(router.resolve(target).href)
  }
}

const qcPositions = new Set(['position_qc_inspector', 'position_qc_supervisor', 'position_qc_manager'])

export function resolveDefaultLandingPath(user: AuthMeResponse | null, canReadQc: (factory: string) => boolean) {
  if (!user?.grants?.length || user.roles.includes('admin')) return DASHBOARD_PATH
  if (user.profile?.primary_department && user.profile.primary_department !== 'qc') return DASHBOARD_PATH
  const factory = user.grants[0].factory_id
  if (user.grants.some(grant => grant.factory_id !== factory || grant.department !== 'qc'
    || !qcPositions.has(grant.role_id || grant.role_code || ''))) return DASHBOARD_PATH
  if (user.profile?.primary_factory_id && user.profile.primary_factory_id !== factory) return DASHBOARD_PATH
  const readable = productionFactoryContextIds.filter(canReadQc)
  return readable.length === 1 && readable[0] === factory
    ? `/modules/qc/inspection-operations?factory=${encodeURIComponent(factory)}`
    : DASHBOARD_PATH
}

export function applyDefaultLanding(target: string, auth: {
  currentUser: AuthMeResponse | null
  can: (permission: string, factory: string, department: string) => boolean
}) {
  return target === DASHBOARD_PATH
    ? resolveDefaultLandingPath(auth.currentUser, factory => auth.can('qc_inspection:read', factory, 'qc'))
    : target
}

export function resolvePostLoginRedirect(router: Router, redirect: unknown) {
  if (
    typeof redirect !== 'string'
    || !redirect.startsWith('/')
    || redirect.startsWith('//')
    || redirect.startsWith('/\\')
  ) {
    return DASHBOARD_PATH
  }

  const destination = router.resolve(redirect)
  return destination.meta.requiresAuth === false ? DASHBOARD_PATH : destination.fullPath
}
