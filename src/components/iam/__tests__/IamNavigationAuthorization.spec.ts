import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'
import IamNavigation from '@/components/iam/IamNavigation.vue'
import { shouldShowPageNavigation } from '@/config/pageAccessPolicy'
import { navigationGroups } from '@/data/enterpriseMock'
import { useAuthStore } from '@/stores/auth'

function session(
  roleId: string,
  permissions: string[],
  overrides: Partial<AuthMeResponse> = {},
): AuthMeResponse {
  return {
    id: `user-${roleId}`,
    username: roleId,
    display_name: roleId === 'position_general_manager' ? '集团总经理' : '测试用户',
    roles: [roleId],
    permissions,
    factory_scopes: roleId === 'admin' ? ['*'] : ['huaxing', '*'],
    department_scopes: roleId === 'admin' ? ['*'] : ['management', '*'],
    grants: [{
      role_id: roleId,
      role_code: roleId,
      role_name: roleId,
      factory_id: roleId === 'admin' ? '*' : 'huaxing',
      department: roleId === 'admin' ? '*' : 'management',
      permissions,
      scope_mode: roleId === 'position_general_manager' ? 'cross_factory_operate' : 'own_factory',
      unrestricted_department: roleId === 'position_general_manager',
      data_scope: roleId === 'admin' ? 'all' : 'factory',
    }],
    authz_mode: 'enforce',
    effective_access: roleId === 'admin' ? permissions.map(permission_code => ({
      permission_code, factory_id: '*', department: '*', effect: 'allow',
      allowed: true, source_type: 'superadmin', source_ids: ['admin-global'],
    })) : [],
    force_password_change: false,
    ...overrides,
  }
}

function mountNavigation(compact = false) {
  return mount(IamNavigation, {
    props: { title: '权限管理', compact },
    global: {
      stubs: {
        RouterLink: {
          props: ['to'],
          template: '<a :href="to"><slot /></a>',
        },
      },
    },
  })
}

describe('IAM navigation authorization', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('uses the shared page-access policy for the global sidebar', () => {
    const sidebarSource = readFileSync(
      join(process.cwd(), 'src/components/layout/SidebarNav.vue'),
      'utf8',
    )

    expect(sidebarSource).toContain("from '@/config/pageAccessPolicy'")
    expect(sidebarSource).toContain('shouldShowPageNavigation(')
  })

  it.each(['position_shipping_admin', 'position_general_manager', 'engineer'])('hides both management destinations from %s', roleId => {
    const authStore = useAuthStore()
    authStore.applySession(session(roleId, [
      'shipping:read',
      'shipping:write',
      'molding_sample:read',
      'internal_quote:create',
      'customer_price:read',
    ]))

    const wrapper = mountNavigation()
    expect(wrapper.text()).not.toContain('用户与授权')
    expect(wrapper.text()).not.toContain('内置职位权限')

    const visibleSystemPaths = navigationGroups
      .flatMap((group) => group.items)
      .filter((item) => shouldShowPageNavigation(
        item.permissions,
        (permission) => authStore.can(permission),
      ))
      .map((item) => item.to)
      .filter((path) => path.startsWith('/system/'))
    expect(visibleSystemPaths).toEqual([])
  })

  it('keeps account and fixed-position navigation available to the wildcard administrator', () => {
    const authStore = useAuthStore()
    authStore.applySession(session('admin', [
      'system:user_manage',
      'system:access_manage',
      'system:permission_catalog_read',
    ]))

    const wrapper = mountNavigation()
    expect(wrapper.text()).toContain('用户与授权')
    expect(wrapper.text()).toContain('内置职位权限')

    const visibleSystemPaths = navigationGroups
      .flatMap((group) => group.items)
      .filter((item) => shouldShowPageNavigation(
        item.permissions,
        (permission) => authStore.can(permission),
      ))
      .map((item) => item.to)
      .filter((path) => path.startsWith('/system/'))
    expect(visibleSystemPaths).toEqual([
      '/system/users',
      '/system/iam/roles',
    ])
  })

  it.each(['factory_permission_admin', 'department_permission_admin', 'position_shipping_admin'])(
    'ignores stale system grants and administrator display names for %s', role => {
      const auth = useAuthStore()
      const permissions = ['system:user_manage', 'system:permission_catalog_read', 'system:access_manage', 'system:audit_read']
      for (const authz_mode of ['legacy', 'shadow', 'enforce'] as const) {
        auth.applySession(session(role, permissions, {
          authz_mode, roles: ['系统管理员'],
          effective_access: permissions.map(permission_code => ({
            permission_code, factory_id: '*', department: '*', allowed: true, effect: 'allow',
            source_type: 'user_override', source_ids: ['old-allow'],
          })),
        }))
        expect(auth.canAny(permissions)).toBe(false)
        expect(mountNavigation().findAll('a[href^="/system/"]')).toHaveLength(0)
      }
    },
  )

  it('removes management links on account change and observes a global admin denial', () => {
    const auth = useAuthStore()
    auth.applySession(session('admin', ['system:user_manage']))
    const nav = mountNavigation()
    expect(nav.find('a[href="/system/users"]').exists()).toBe(true)
    expect(auth.can('system:permission_catalog_read')).toBe(false)
    auth.applySession(session('admin', ['system:user_manage'], { effective_access: [] }))
    expect(auth.can('system:user_manage')).toBe(false)
    auth.applySession(session('admin', ['system:permission_catalog_read']))
    expect(auth.can('system:permission_catalog_read')).toBe(false)
    auth.applySession(session('admin', ['system:user_manage'], { effective_access: [{
      permission_code: 'system:user_manage', factory_id: '*', department: '*',
      effect: 'deny', allowed: false, source_type: 'user_override', source_ids: ['deny'],
    }] }))
    expect(auth.can('system:permission_catalog_read')).toBe(false)
    auth.applySession(session('position_shipping_admin', ['shipping:read']))
    return nav.vm.$nextTick().then(() => expect(nav.findAll('a[href^="/system/"]')).toHaveLength(0))
  })

  it('uses the compact workspace header without changing authorization visibility', () => {
    const authStore = useAuthStore()
    authStore.applySession(session('admin', ['system:user_manage', 'system:access_manage', 'system:permission_catalog_read']))

    const wrapper = mountNavigation(true)
    expect(wrapper.get('a[href="/system/users"]').text()).toContain('用户与授权')
    expect(wrapper.get('a[href="/system/iam/roles"]').text()).toContain('内置职位权限')
    const links = (nav: typeof wrapper) => nav.findAll('a').map(link => link.attributes('href')).sort()
    expect(links(wrapper)).toEqual(links(mountNavigation()))
  })
})
