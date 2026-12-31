import { defineStore } from 'pinia'
import { useAppStore } from '@/stores/app'
import { productionFactoryContextIds } from '@/data/enterpriseMock'
import { advanceAuthenticationGeneration, announceSessionBoundary, getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import {
  authApi,
  type AuthEffectiveAccess,
  type AuthGrant,
  type AuthMeResponse,
  type AuthzMode,
  type ChangePasswordRequest,
  type LoginRequest,
} from '@/api/auth'

function scopeValueMatches(granted: string, requested?: string) {
  return !requested || granted === '*' || granted === requested
}

function grantUsesScopedPositionContract(grant: AuthGrant) {
  return grant.unrestricted_department === true
}

const crossFactoryReadLocalOnlyPermissions = new Set([
  'molding_sample:notification_read',
  'customer_price:settings_read',
])

const systemPositionCrossFactoryReadPermissions = new Set([
  'molding_sample:production_read',
])

const positionDepartmentAliasGroups = [
  new Set(['production', 'molding']),
  new Set(['pmc-warehouse', 'warehouse']),
]

const positionDepartmentSensitivePermissions = new Set([
  'material_purchase:read', 'material_purchase:write', 'material_purchase:approve', 'material_purchase:release',
  'material_plan:read', 'material_plan:draft_write', 'material_plan:submit', 'material_plan:self_review', 'material_plan:dates_read', 'material_plan:dates_write',
  'engineering_bom:read', 'engineering_bom:material_write', 'engineering_bom:material_approve',
  'engineering_bom:bom_write', 'engineering_bom:bom_approve', 'engineering_bom:import',
  'carton_asset:read',
  'carton_asset:manage',
  'carton_asset:confirm',
  'molding_sample:dispatch',
  'molding_sample:notification_read',
  'internal_quote:create',
  'internal_quote:clone',
  'carton_mark:read',
  'carton_mark:template_upload',
  'carton_mark:template_release',
  'carton_mark:customer_manage',
  'carton_mark:photo_upload',
  'carton_mark:review',
])

const cartonQcWorkspacePositionRoles = new Set([
  'position_carton_manager',
  'position_carton_supervisor',
])

const cartonQcWorkspacePermissions = new Set([
  'carton_mark:read',
  'carton_mark:photo_upload',
  'carton_mark:review',
])

function grantDepartmentMatches(grant: AuthGrant, permission: string, department?: string) {
  if (!grant.unrestricted_department) {
    return scopeValueMatches(grant.department, department)
  }
  // The warehouse manager shares these codes with the injection inbox.
  if (
    grant.role_id === 'position_warehouse_manager'
    && ['customer_order:inbox_read', 'customer_order:inbox_receive'].includes(permission)
    && department && department !== '*'
  ) {
    return department === 'pmc-warehouse' || department === 'warehouse'
  }
  if (!positionDepartmentSensitivePermissions.has(permission) || !department || department === '*') {
    return true
  }
  if (grant.role_id === 'position_general_manager' || grant.department === '*') {
    return true
  }
  if (
    department === 'qc'
    && cartonQcWorkspacePositionRoles.has(grant.role_id)
    && cartonQcWorkspacePermissions.has(permission)
  ) {
    return true
  }
  if (grant.department === department) {
    return true
  }
  return positionDepartmentAliasGroups.some((aliases) =>
    aliases.has(grant.department) && aliases.has(department),
  )
}

function grantFactoryMatches(grant: AuthGrant, permission: string, factoryId?: string) {
  if (!factoryId) return true

  if (grant.scope_mode === 'cross_factory_operate') return true
  if (
    systemPositionCrossFactoryReadPermissions.has(permission)
    && (grant.read_permission_codes ?? []).includes(permission)
  ) {
    return true
  }
  if (
    grant.scope_mode === 'cross_factory_read'
    && (grant.read_permission_codes ?? []).includes(permission)
    && !crossFactoryReadLocalOnlyPermissions.has(permission)
  ) {
    return true
  }

  return grant.factory_id === factoryId
}

function responseStatus(error: unknown) {
  if (!error || typeof error !== 'object' || !('response' in error)) return undefined
  const response = (error as { response?: { status?: unknown } }).response
  return typeof response?.status === 'number' ? response.status : undefined
}

export function grantMatchesScope(
  grant: Pick<AuthGrant, 'factory_id' | 'department'>,
  factoryId?: string,
  department?: string,
) {
  return scopeValueMatches(grant.factory_id, factoryId)
    && scopeValueMatches(grant.department, department)
}

export function grantAllowsPermission(
  grant: AuthGrant,
  permission: string,
  factoryId?: string,
  department?: string,
) {
  if (factoryId && grant.factory_ceiling && !grant.factory_ceiling.includes(factoryId)) return false
  // Shipping can project a read into more than one business department.
  // Only the server snapshot knows the approved targets for each factory.
  if (grant.role_id === 'position_shipping_admin' || !grant.permissions.includes(permission)) return false
  if (!grantUsesScopedPositionContract(grant)) {
    return grantMatchesScope(grant, factoryId, department)
  }
  return grantFactoryMatches(grant, permission, factoryId)
    && grantDepartmentMatches(grant, permission, department)
}

export function effectiveAccessMatchesScope(
  access: Pick<AuthEffectiveAccess, 'factory_id' | 'department'>,
  factoryId?: string,
  department?: string,
) {
  return scopeValueMatches(access.factory_id, factoryId)
    && scopeValueMatches(access.department, department)
}

interface AuthState {
  currentUser: AuthMeResponse | null
  roles: string[]
  permissions: string[]
  grants: AuthGrant[]
  effectiveAccess: AuthEffectiveAccess[]
  hasEffectiveAccessSnapshot: boolean
  authorizationVersion: number
  authzMode: AuthzMode
  factoryScopes: string[]
  departmentScopes: string[]
  isAuthenticated: boolean
  hasLoadedSession: boolean
  sessionVersion: number
  isConfirmingSession: boolean
}

export const useAuthStore = defineStore('auth', {
  state: (): AuthState => ({
    currentUser: null,
    roles: [],
    permissions: [],
    grants: [],
    effectiveAccess: [],
    hasEffectiveAccessSnapshot: false,
    authorizationVersion: 0,
    authzMode: 'legacy',
    factoryScopes: [],
    departmentScopes: [],
    isAuthenticated: false,
    hasLoadedSession: false,
    sessionVersion: 0,
    isConfirmingSession: false,
  }),
  actions: {
    applySession(user: AuthMeResponse) {
      if (this.currentUser?.id !== user.id) advanceAuthenticationGeneration()
      this.currentUser = user
      this.roles = user.roles ?? []
      this.permissions = user.permissions ?? []
      this.grants = user.grants ?? []
      this.effectiveAccess = user.effective_access ?? []
      this.hasEffectiveAccessSnapshot = Array.isArray(user.effective_access)
      this.authorizationVersion = user.authorization_version ?? 0
      this.authzMode = user.authz_mode ?? 'legacy'
      this.factoryScopes = user.factory_scopes ?? []
      this.departmentScopes = user.department_scopes ?? []
      this.isAuthenticated = true
      this.hasLoadedSession = true
      this.sessionVersion += 1
      useAppStore().syncAuthenticatedFactoryContext({
        userId: user.id,
        primaryFactoryId: user.profile?.primary_factory_id,
      })
    },
    clearSession() {
      advanceAuthenticationGeneration()
      useAppStore().resetAuthenticatedFactoryContext()
      this.currentUser = null
      this.roles = []
      this.permissions = []
      this.grants = []
      this.effectiveAccess = []
      this.hasEffectiveAccessSnapshot = false
      this.authorizationVersion = 0
      this.authzMode = 'legacy'
      this.factoryScopes = []
      this.departmentScopes = []
      this.isAuthenticated = false
      this.hasLoadedSession = true
      this.sessionVersion += 1
    },
    async login(payload: LoginRequest) {
      const generation = advanceAuthenticationGeneration()
      const user = await authApi.login(payload)
      if (generation !== getAuthenticationGeneration()) throw new Error('登录状态已变化，请重试')
      // Even a new login by the same account starts a fresh factory selection.
      useAppStore().resetAuthenticatedFactoryContext()
      this.applySession(user)
      announceSessionBoundary()
      return user
    },
    async changePassword(payload: ChangePasswordRequest) {
      const generation = getAuthenticationGeneration()
      const user = await authApi.changePassword(payload)
      if (generation !== getAuthenticationGeneration()) throw new Error('登录状态已变化，请重新确认')
      advanceAuthenticationGeneration()
      this.applySession(user)
      announceSessionBoundary()
      return user
    },
    async ensureSession() {
      if (this.currentUser) {
        return true
      }

      const sessionVersionAtRequestStart = this.sessionVersion
      const generationAtRequestStart = getAuthenticationGeneration()

      try {
        const user = await authApi.getMe()
        if (this.sessionVersion !== sessionVersionAtRequestStart || generationAtRequestStart !== getAuthenticationGeneration()) {
          return this.isAuthenticated
        }

        this.applySession(user)
        return true
      } catch {
        if (this.sessionVersion !== sessionVersionAtRequestStart || generationAtRequestStart !== getAuthenticationGeneration()) {
          return this.isAuthenticated
        }

        this.clearSession()
        return false
      }
    },
    async refreshSession() {
      if (!this.isAuthenticated && !this.currentUser) {
        return false
      }

      const sessionVersionAtRequestStart = this.sessionVersion
      const generationAtRequestStart = getAuthenticationGeneration()
      try {
        const user = await authApi.getMe()
        if (this.sessionVersion !== sessionVersionAtRequestStart || generationAtRequestStart !== getAuthenticationGeneration()) {
          return this.isAuthenticated
        }

        this.applySession(user)
        return true
      } catch (error) {
        if (this.sessionVersion !== sessionVersionAtRequestStart || generationAtRequestStart !== getAuthenticationGeneration()) {
          return this.isAuthenticated
        }
        if (responseStatus(error) === 401) {
          this.clearSession()
        }
        return false
      }
    },
    async logout() {
      this.clearSession()
      const generation = getAuthenticationGeneration()
      try {
        await authApi.logout()
      } finally {
        if (generation === getAuthenticationGeneration()) announceSessionBoundary()
      }
    },
    hasPermission(permission: string) {
      return this.permissions.includes(permission)
    },
    hasAnyPermission(permissions: string[]) {
      return permissions.some((permission) => this.hasPermission(permission))
    },
    hasFactoryScope(factoryId: string) {
      return this.factoryScopes.includes('*') || this.factoryScopes.includes(factoryId)
    },
    matchingGrants(permission: string, factoryId?: string, department?: string) {
      return this.grants.filter((grant) =>
        grantAllowsPermission(grant, permission, factoryId, department),
      )
    },
    matchingEffectiveAccess(permission: string, factoryId?: string, department?: string) {
      return this.effectiveAccess.filter((access) =>
        access.permission_code === permission
        && effectiveAccessMatchesScope(access, factoryId, department),
      )
    },
    can(permission: string, factoryId?: string, department?: string) {
      const hasWildcardAdmin = this.grants.some((grant) =>
        grant.role_id === 'admin' && (grant.role_code ?? grant.role_id) === 'admin' && grant.factory_id === '*'
        && ['*', 'system'].includes(grant.department) && !grant.factory_ceiling,
      )
      if (permission.startsWith('system:') && permission !== 'system:feedback_manage') {
        if (!hasWildcardAdmin || !this.hasEffectiveAccessSnapshot) return false
        const checks = [permission, 'system:user_manage']
        if (!checks.every(code => this.effectiveAccess.some(a => a.permission_code === code
          && a.factory_id === '*' && a.department === '*' && a.source_type === 'superadmin'
          && a.allowed && a.effect === 'allow'))) return false
        return !this.effectiveAccess.some(a => checks.includes(a.permission_code)
          && effectiveAccessMatchesScope(a, factoryId ?? '*', department ?? '*')
          && (a.effect === 'deny' || a.allowed === false)
          && ['override', 'user_override', 'inactive_permission', 'inactive_account', 'account_unavailable', 'system_admin_required'].includes(a.source_type))
      }
      // Nexus evaluates the two sales roles per factory, even in legacy mode.
      // Do not widen their grants for unrelated customer orders or pricing.
      if (permission.startsWith('indonesia_shipping:') && factoryId) {
        if ((department && department !== 'sales-business')
          || !productionFactoryContextIds.some(id => id === factoryId)) return false
        const shipping = this.matchingEffectiveAccess(permission, factoryId, department ?? 'sales-business')
        if (shipping.some(a => a.source_type === 'user_override' && !a.allowed)) return false
        const exact = shipping.find(a => a.factory_id === factoryId && a.department === 'sales-business')
        if (exact) return exact.effect === 'allow' && exact.allowed !== false
        if (this.grants.some(g => ['position_sales_business', 'sales_customer_owner'].includes(g.role_id)
          && g.permissions.includes(permission))) return false
      }
      if (permission.startsWith('carton_supplier:')) {
        if (!this.hasEffectiveAccessSnapshot) return false
        const global = this.matchingEffectiveAccess(permission, '*', '*')
        if (!global.some(access => access.effect === 'allow' && access.allowed !== false)) return false
        const matching = this.matchingEffectiveAccess(permission, factoryId, department)
        if (matching.some(access => (access.effect === 'deny' || access.allowed === false)
          && ['override', 'user_override', 'inactive_permission', 'inactive_account'].includes(access.source_type))) return false
        return true
      }
      if (permission.startsWith('uv_ops:')) {
        if (factoryId !== 'huakang-a' || department !== 'production' || !this.hasEffectiveAccessSnapshot) return false
        const matching = this.matchingEffectiveAccess(permission, factoryId, department)
        if (matching.some(access => (access.effect === 'deny' || access.allowed === false)
          && ['override','user_override','inactive_permission','inactive_account'].includes(access.source_type))) return false
        return matching.some(access => access.effect === 'allow' && access.allowed !== false)
      }
      if (permission === 'customer_price:settings_read' || permission === 'customer_price:settings_manage') {
        // Private commercial parameters always use evaluated IAM, including legacy/shadow sessions.
        const primaryDepartment = this.currentUser?.profile?.primary_department?.trim()
        const sales = primaryDepartment ? primaryDepartment === 'sales-business' : this.grants.some(g => g.department === 'sales-business')
        const shippingRead = permission === 'customer_price:settings_read' && !!factoryId && department === 'sales-business'
          && this.grants.some(g => g.role_id === 'position_shipping_admin' && g.factory_id === factoryId && g.permissions.includes(permission))
        if ((!sales && !hasWildcardAdmin && !shippingRead) || !this.hasEffectiveAccessSnapshot) return false
        const matching = this.matchingEffectiveAccess(permission, factoryId, department)
        if (matching.some(a => (a.effect === 'deny' || a.allowed === false) && ['override', 'user_override', 'inactive_permission', 'inactive_account'].includes(a.source_type))) return false
        if (matching.some(a => a.effect === 'allow' && a.allowed !== false)) return true
        const evaluated = this.effectiveAccess.some(a => a.permission_code === permission)
        return evaluated && this.grants.some(g => grantUsesScopedPositionContract(g) && grantAllowsPermission(g, permission, factoryId, department))
      }
      // Shipping endpoints enforce the server decision in every rollout mode.
      // A factory-specific deny must also win over raw grants and wildcard admin.
      if (!this.hasEffectiveAccessSnapshot && !hasWildcardAdmin
        && this.grants.some(g => g.role_id === 'position_shipping_admin' && g.permissions.includes(permission))
        && !this.grants.some(g => grantAllowsPermission(g, permission, factoryId, department))) return false
      const useShippingDecision = this.hasEffectiveAccessSnapshot && (
        permission.startsWith('shipping:')
        || this.grants.some(g => g.role_id === 'position_shipping_admin' && g.permissions.includes(permission))
      )
      if (hasWildcardAdmin && !useShippingDecision) {
        return true
      }

      if (this.authzMode !== 'enforce' && !useShippingDecision) {
        const permissionGrants = this.grants.filter((grant) =>
          grant.permissions.includes(permission),
        )
        if (permissionGrants.length) {
          return permissionGrants.some((grant) =>
            grantAllowsPermission(grant, permission, factoryId, department),
          )
        }

        const hasLegacyFactoryScope = !factoryId
          || this.factoryScopes.includes('*')
          || this.factoryScopes.includes(factoryId)
        return this.hasPermission(permission) && hasLegacyFactoryScope
      }

      if (!this.hasEffectiveAccessSnapshot) return false

      const matchingAccess = this.matchingEffectiveAccess(permission, factoryId, department)
      if (!factoryId && !department) {
        const permissionWasEvaluated = this.effectiveAccess.some((access) =>
          access.permission_code === permission,
        )
        if (!permissionWasEvaluated) return false

        const hasWildcardExplicitDeny = this.effectiveAccess.some((access) =>
          access.permission_code === permission
          && access.factory_id === '*'
          && access.department === '*'
          && (access.effect === 'deny' || access.allowed === false)
          && ['override', 'user_override', 'inactive_permission', 'inactive_account'].includes(access.source_type),
        )
        return !hasWildcardExplicitDeny && this.hasPermission(permission)
      }

      if (matchingAccess.some((access) =>
        (access.effect === 'deny' || access.allowed === false)
        && ['override', 'user_override', 'inactive_permission', 'inactive_account'].includes(access.source_type),
      )) {
        return false
      }
      if (matchingAccess.some((access) => access.effect === 'allow' && access.allowed !== false)) {
        return true
      }

      const hasCanonicalAnchor = this.effectiveAccess.some((access) =>
        access.permission_code === permission
        && access.effect === 'allow'
        && access.allowed !== false,
      )
      const hasEvaluatedScopedGrantAnchor = this.effectiveAccess.some((access) =>
        access.permission_code === permission,
      ) && this.grants.some((grant) =>
        grantUsesScopedPositionContract(grant)
        && grant.permissions.includes(permission),
      )
      if (!hasCanonicalAnchor && !hasEvaluatedScopedGrantAnchor) return false

      return this.grants.some((grant) =>
        grantUsesScopedPositionContract(grant)
        && grantAllowsPermission(grant, permission, factoryId, department),
      )
    },
    canAny(permissions: string[], factoryId?: string, department?: string) {
      return permissions.some((permission) => this.can(permission, factoryId, department))
    },
  },
})
