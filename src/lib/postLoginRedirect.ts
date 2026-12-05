import type { Router } from 'vue-router'
import type { AuthMeResponse } from '@/api/auth'
import { productionFactoryContextIds } from '@/data/enterpriseMock'

const DASHBOARD_PATH = '/'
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
