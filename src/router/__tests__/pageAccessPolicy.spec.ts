import { describe, expect, it, vi } from 'vitest'
import {
  hasRoutePermissions,
  pageAccessPolicy,
  shouldEnforcePagePermissions,
  shouldRedirectForbiddenPageToHome,
  shouldShowPageNavigation,
  type PageAccessPolicy,
} from '@/config/pageAccessPolicy'

const protectedRouteMeta = {
  requiresAuth: true,
  enforcePermissions: true,
  permissions: ['molding_sample:read'],
}

describe('global authenticated page access policy', () => {
  it('requires the selected factory for routes opting into factory context', () => {
    const can = vi.fn((_codes: string[], factory?: string) => factory === 'huaxing')
    const meta = { permissionFactoryContext: true }
    expect(hasRoutePermissions(meta, ['request:submit'], can, 'huaxing')).toBe(true)
    expect(hasRoutePermissions(meta, ['request:submit'], can, 'huadeng')).toBe(false)
    expect(hasRoutePermissions(meta, ['request:submit'], can)).toBe(false)
  })
  it('checks each permitted department within the same factory and does not change the single-department default', () => {
    const can = vi.fn((_permissions: string[], factory?: string, department?: string) => factory === 'huaxing' && department === 'pmc-warehouse')
    const meta = { permissionFactoryId: 'huaxing', permissionDepartments: ['sales-business', 'pmc-warehouse'] }
    expect(hasRoutePermissions(meta, ['indonesia_material:read'], can)).toBe(true)
    expect(can.mock.calls.map(call => call.slice(1))).toEqual([['huaxing', 'sales-business'], ['huaxing', 'pmc-warehouse']])
    expect(hasRoutePermissions({ ...meta, permissionFactoryId: 'huadeng' }, ['indonesia_material:read'], can)).toBe(false)
    expect(hasRoutePermissions({ permissionDepartment: 'sales-business' }, ['indonesia_material:read'], can)).toBe(false)
    expect(hasRoutePermissions({ permissionDepartments: [] }, ['indonesia_material:read'], can)).toBe(false)
  })
  it('retains the authenticated browsing policy for ordinary business pages', () => {
    const can = vi.fn(() => false)

    expect(pageAccessPolicy.allowAuthenticatedReadOnlyAccess).toBe(true)
    expect(shouldEnforcePagePermissions(protectedRouteMeta)).toBe(false)
    expect(shouldShowPageNavigation(protectedRouteMeta.permissions, can)).toBe(true)
    expect(shouldRedirectForbiddenPageToHome()).toBe(true)
    expect(can).not.toHaveBeenCalled()
  })

  it.each(['system:user_manage', 'system:access_manage', 'system:permission_catalog_read', 'system:audit_read'])(
    'does not expose %s via the global read-only policy', (permission) => {
      const permissions = [permission]
      expect(shouldEnforcePagePermissions({ permissions, allowAuthenticatedReadOnly: true })).toBe(true)
      expect(shouldShowPageNavigation(permissions, () => false)).toBe(false)
      expect(shouldShowPageNavigation(permissions, () => true)).toBe(true)
    },
  )

  it('can restore the previous page-level permission gate through one policy switch', () => {
    const restrictedPolicy: Readonly<PageAccessPolicy> = {
      allowAuthenticatedReadOnlyAccess: false,
    }

    expect(shouldEnforcePagePermissions(protectedRouteMeta, restrictedPolicy)).toBe(true)
    expect(shouldEnforcePagePermissions({
      ...protectedRouteMeta,
      allowAuthenticatedReadOnly: true,
    }, restrictedPolicy)).toBe(false)
    expect(shouldShowPageNavigation(
      protectedRouteMeta.permissions,
      () => false,
      restrictedPolicy,
    )).toBe(false)
    expect(shouldRedirectForbiddenPageToHome(restrictedPolicy)).toBe(false)
  })

  it('always enforces explicitly strict safety-sensitive module routes', () => {
    expect(shouldEnforcePagePermissions({
      ...protectedRouteMeta,
      strictPermissions: true,
      permissions: ['three_d_printing:read'],
    })).toBe(true)
  })
})
