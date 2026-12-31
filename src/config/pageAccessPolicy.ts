export interface PageAccessPolicy {
  /**
   * 普通业务页可允许已登录用户只读浏览。账号与权限管理不参加此策略。
   *
   * 页面内的新增、编辑、删除、审核、导出等操作仍必须继续使用
   * `authStore.can(...)` 和后端权限校验。后续需要恢复页面级 403 时，
   * 只需把此值改为 `false`。
   */
  allowAuthenticatedReadOnlyAccess: boolean
}

export const pageAccessPolicy: Readonly<PageAccessPolicy> = Object.freeze({
  allowAuthenticatedReadOnlyAccess: true,
})

type RoutePermissionMeta = Record<string, unknown>

function isManagementPage(permissions: unknown) {
  return Array.isArray(permissions) && permissions.some(
    code => typeof code === 'string' && code.startsWith('system:'),
  )
}

export function hasRoutePermissions(
  meta: RoutePermissionMeta,
  permissions: string[],
  canAny: (permissions: string[], factory?: string, department?: string) => boolean,
  activeFactoryId?: string,
) {
  const factory = typeof meta.permissionFactoryId === 'string' ? meta.permissionFactoryId
    : meta.permissionFactoryContext === true ? activeFactoryId : undefined
  if (meta.permissionFactoryContext === true && !factory) return false
  if (Array.isArray(meta.permissionDepartments)) {
    return meta.permissionDepartments.some(department =>
      typeof department === 'string' && department.length > 0 && canAny(permissions, factory, department))
  }
  return canAny(permissions, factory, typeof meta.permissionDepartment === 'string' ? meta.permissionDepartment : undefined)
}

export function shouldEnforcePagePermissions(
  meta: RoutePermissionMeta,
  policy: Readonly<PageAccessPolicy> = pageAccessPolicy,
) {
  if (isManagementPage(meta.permissions) || (meta.strictPermissions === true && meta.enforcePermissions === true)) {
    return true
  }
  return !policy.allowAuthenticatedReadOnlyAccess
    && meta.enforcePermissions === true
    && meta.allowAuthenticatedReadOnly !== true
}

export function shouldShowPageNavigation(
  permissions: readonly string[] | undefined,
  can: (permission: string) => boolean,
  policy: Readonly<PageAccessPolicy> = pageAccessPolicy,
) {
  return (policy.allowAuthenticatedReadOnlyAccess && !isManagementPage(permissions))
    || !permissions?.length
    || permissions.some((permission) => can(permission))
}

export function shouldRedirectForbiddenPageToHome(
  policy: Readonly<PageAccessPolicy> = pageAccessPolicy,
) {
  return policy.allowAuthenticatedReadOnlyAccess
}
