import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { AuthMeResponse } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { hasRoutePermissions } from '@/config/pageAccessPolicy'

function session(overrides: Partial<AuthMeResponse> = {}): AuthMeResponse {
  return {
    id: 'user-1',
    username: 'engineer',
    display_name: '工程师',
    roles: ['工程师'],
    permissions: ['maintenance:update', 'system:user_manage'],
    factory_scopes: ['huaxing'],
    department_scopes: ['engineering'],
    grants: [{
      role_id: 'engineer',
      role_code: 'engineer',
      role_name: '工程师',
      factory_id: 'huaxing',
      department: 'engineering',
      permissions: ['maintenance:update'],
      data_scope: 'department',
    }],
    authz_mode: 'legacy',
    force_password_change: false,
    ...overrides,
  }
}

describe('authStore scoped permission decisions', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it.each(['legacy', 'shadow', 'enforce'] as const)('uses factory-specific shipping access in %s mode', mode => {
    const store = useAuthStore()
    const read = 'indonesia_shipping:read', write = 'indonesia_shipping:shipments_write'
    const permissions = [read, write, 'customer_order:read']
    const decision = (permission_code: string, factory_id: string, allowed: boolean) => ({
      permission_code, factory_id, department: 'sales-business', allowed,
      effect: allowed ? 'allow' as const : 'deny' as const,
      source_type: allowed ? 'role_binding' : 'default', source_ids: ['legacy-owner'],
    })
    store.applySession(session({
      authz_mode: mode, permissions, department_scopes: ['sales-business'],
      grants: [{ role_id: 'sales_customer_owner', role_name: '车间业务跟客', factory_id: 'huaxing',
        department: 'sales-business', permissions, data_scope: 'department' }],
      effective_access: [
        decision(read, 'huaxing', true), decision(write, 'huaxing', true),
        decision(read, 'huadeng', true), decision(write, 'huadeng', false),
        { ...decision(read, 'huakang-a', false), source_type: 'user_override' },
      ],
    }))
    expect(store.can(read, 'huaxing', 'sales-business')).toBe(true)
    expect(store.can(write, 'huaxing', 'sales-business')).toBe(true)
    expect(store.can(read, 'huadeng', 'sales-business')).toBe(true)
    expect(store.can(write, 'huadeng', 'sales-business')).toBe(false)
    expect(store.can(read, 'huakang-a', 'sales-business')).toBe(false)
    expect(store.can(read, 'huaxing', 'engineering')).toBe(false)
    expect(store.can(read, 'group', 'sales-business')).toBe(false)
    expect(store.can(read, 'huakang-b', 'sales-business')).toBe(false)
    expect(store.can('customer_order:read', 'huadeng', 'sales-business')).toBe(false)
  })

  it.each(['engineering', 'pmc-warehouse'])('keeps material trial permissions out of an unrestricted %s position', department => {
    const store = useAuthStore(), permissions = ['material_plan:read', 'material_plan:draft_write']
    store.applySession(session({ permissions, grants: [{ role_id: 'position_test', role_name: 'Test', factory_id: 'huakang-c',
      department, permissions, unrestricted_department: true, data_scope: 'factory' }] }))
    expect(store.can('material_plan:read', 'huakang-c', 'sales-business')).toBe(false)
    expect(store.can('material_plan:draft_write', 'huakang-c', 'sales-business')).toBe(false)
  })

  it('keeps engineering BOM grants within Engineering even on an unrestricted warehouse position', () => {
    const store = useAuthStore(), permissions = ['engineering_bom:read', 'engineering_bom:bom_approve']
    store.applySession(session({ permissions, grants: [{ role_id: 'position_warehouse_clerk', role_name: '仓库',
      factory_id: 'huakang-c', department: 'pmc-warehouse', permissions, unrestricted_department: true, data_scope: 'factory' }] }))
    expect(store.can('engineering_bom:read', 'huakang-c', 'engineering')).toBe(false)
    expect(store.can('engineering_bom:bom_approve', 'huakang-c', 'engineering')).toBe(false)
  })

  it('accepts shipping read grants through the two-department route without bypassing factory-wide denies', () => {
    const store = useAuthStore()
    const permissions = ['indonesia_material:read']
    store.applySession(session({
      authz_mode: 'enforce', permissions, department_scopes: ['pmc-warehouse'],
      grants: [{ role_id: 'shipping', role_name: '船务', factory_id: 'huaxing', department: 'pmc-warehouse', permissions, data_scope: 'department' }],
      effective_access: [{ permission_code: permissions[0]!, factory_id: 'huaxing', department: 'pmc-warehouse', effect: 'allow', allowed: true, source_type: 'role_binding', source_ids: ['shipping-binding'] }],
    }))
    const meta = { permissionFactoryId: 'huaxing', permissionDepartments: ['sales-business', 'pmc-warehouse'] }
    expect(hasRoutePermissions(meta, permissions, store.canAny)).toBe(true)
    expect(hasRoutePermissions({ ...meta, permissionFactoryId: 'huadeng' }, permissions, store.canAny)).toBe(false)
    store.effectiveAccess.push({ permission_code: permissions[0]!, factory_id: 'huaxing', department: '*', effect: 'deny', allowed: false, source_type: 'user_override', source_ids: ['deny-factory'] })
    expect(hasRoutePermissions(meta, permissions, store.canAny)).toBe(false)
  })

  it('limits shipping to the exact inbox projections returned by the server', () => {
    const store = useAuthStore()
    const permissions = ['shipping:read', 'shipping:write', 'customer_order:inbox_read', 'molding_sample:production_read']
    store.applySession(session({
      authz_mode: 'enforce', permissions,
      grants: [{
        role_id: 'position_shipping_admin', role_name: '船务管理员', factory_id: 'huaxing',
        department: 'pmc-warehouse', permissions, scope_mode: 'own_factory', factory_ceiling: ['huaxing'],
        read_permission_codes: ['molding_sample:production_read'], unrestricted_department: true, data_scope: 'factory',
      }],
      effective_access: permissions.map(permission_code => ({
        permission_code, factory_id: 'huaxing', department: 'pmc-warehouse', effect: 'allow',
        allowed: true, source_type: 'role_binding', source_ids: ['shipping-binding'],
      })),
    }))
    expect(store.can('shipping:write', 'huaxing')).toBe(true)
    expect(store.can('shipping:read', 'huadeng')).toBe(false)
    expect(store.can('customer_order:inbox_read', 'huaxing', 'pmc-warehouse')).toBe(true)
    expect(store.can('customer_order:inbox_read', 'huaxing', 'production')).toBe(false)
    store.effectiveAccess.push({
      permission_code: 'customer_order:inbox_read', factory_id: 'huaxing', department: 'production',
      effect: 'allow', allowed: true, source_type: 'role_binding', source_ids: ['shipping-binding'],
    })
    expect(store.can('customer_order:inbox_read', 'huaxing', 'production')).toBe(true)
    expect(store.can('customer_order:inbox_read', 'huadeng', 'production')).toBe(false)
    expect(store.can('customer_order:inbox_receive', 'huaxing', 'pmc-warehouse')).toBe(false)
    expect(store.can('molding_sample:production_read', 'huadeng', 'production')).toBe(false)
  })

  it.each(['legacy', 'shadow', 'enforce'] as const)('uses factory-scoped shipping reads in %s', authz_mode => {
    const store = useAuthStore()
    const projected = [
      ['customer_price:settings_read', 'sales-business'], ['spray_ops:payroll_read', 'production'],
      ['uv_ops:cost_read', 'production'], ['injection_center:read', 'production'],
      ['three_d_printing:read', 'three-d-printing'], ['carton_procurement:read', 'pmc-warehouse'],
      ['indonesia_shipping:quotes_read', 'sales-business'],
    ] as const
    const permissions = projected.map(([code]) => code)
    store.applySession(session({
      authz_mode, permissions, grants: [{
        role_id: 'position_shipping_admin', role_name: '船务管理员', factory_id: 'huakang-a',
        department: 'shipping', permissions, scope_mode: 'own_factory', factory_ceiling: ['huakang-a'],
        unrestricted_department: true, data_scope: 'factory',
      }],
      effective_access: projected.map(([permission_code, department]) => ({
        permission_code, department, factory_id: 'huakang-a', effect: 'allow',
        allowed: true, source_type: 'role_binding', source_ids: ['shipping-binding'],
      })),
    }))
    for (const [code, target] of projected) {
      expect(store.can(code, 'huakang-a', target), code).toBe(true)
      expect(store.can(code, 'huaxing', target)).toBe(false)
      expect(store.can(code, 'huakang-a', 'shipping')).toBe(false)
    }
    expect(store.can('injection_center:manage', 'huakang-a', 'production')).toBe(false)
    expect(store.can('spray_ops:payroll_write', 'huakang-a', 'production')).toBe(false)
    expect(store.can('customer_price:settings_manage', 'huakang-a', 'sales-business')).toBe(false)
    store.effectiveAccess = []
    expect(store.can('spray_ops:payroll_read', 'huakang-a', 'production')).toBe(false)
  })

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'uses the server shipping decision over raw grants or wildcard admin in %s mode', (mode) => {
      const store = useAuthStore()
      for (const admin of [false, true]) {
        const permissions = ['shipping:read', 'shipping:write']
        const department = admin ? '*' : 'pmc-warehouse'
        const factory_id = admin ? '*' : 'huadeng'
        store.applySession(session({
          authz_mode: mode, permissions, grants: [{
            role_id: admin ? 'admin' : 'position_shipping_admin', role_name: admin ? '管理员' : '船务管理员',
            factory_id, department, permissions, data_scope: admin ? 'global' : 'factory',
            unrestricted_department: !admin, scope_mode: 'own_factory',
          }],
          effective_access: permissions.map(permission_code => ({
            permission_code, factory_id, department, effect: 'allow', allowed: true,
            source_type: admin ? 'superadmin' : 'role_binding', source_ids: ['test-binding'],
          })),
        }))
        expect(store.can('shipping:write', 'huadeng')).toBe(true)
        const block = (permission_code: string) => store.effectiveAccess.push({
          permission_code, factory_id: 'huadeng', department: 'pmc-warehouse', effect: 'deny',
          allowed: false, source_type: 'user_override', source_ids: ['test-deny'],
        })
        block('shipping:write')
        expect(store.can('shipping:read', 'huadeng')).toBe(true)
        expect(store.can('shipping:write', 'huadeng')).toBe(false)
        block('shipping:read')
        expect(store.can('shipping:read', 'huadeng')).toBe(false)
        expect(store.can('shipping:read', 'huaxing')).toBe(admin)
      }
    },
  )

  it.each(['manager', 'supervisor', 'keeper'] as const)(
    'keeps warehouse %s factory scope and the manager PMC inbox boundary', (position) => {
      const store = useAuthStore()
      const permissions = ['molding_sample:inventory_issue', 'molding_sample:production_read', 'customer_order:inbox_read', 'customer_order:inbox_receive']
      store.applySession(session({
        authz_mode: 'enforce', permissions,
        grants: [{
          role_id: `position_warehouse_${position}`, role_name: position,
          factory_id: 'huaxing', department: 'pmc-warehouse', permissions,
          scope_mode: position === 'manager' ? 'cross_factory_operate' : 'own_factory',
          read_permission_codes: ['molding_sample:production_read'],
          unrestricted_department: true, data_scope: position === 'manager' ? 'all' : 'factory',
        }],
        effective_access: permissions.map((permission_code) => ({
          permission_code, factory_id: 'huaxing', department: 'pmc-warehouse',
          effect: 'allow', allowed: true, source_type: 'role_binding', source_ids: ['warehouse-binding'],
        })),
      }))
      for (const factory of ['huaxing', 'huakang-a', 'huakang-b', 'huakang-c', 'huakang-d', 'huadeng']) {
        for (const permission of permissions) {
          expect(store.can(permission, factory, 'pmc-warehouse')).toBe(
            position === 'manager' || factory === 'huaxing' || permission === 'molding_sample:production_read',
          )
        }
        expect(store.can('system:user_manage', factory, 'system')).toBe(false)
        if (position === 'manager') {
          for (const permission of ['customer_order:inbox_read', 'customer_order:inbox_receive']) {
            expect(store.can(permission, factory, 'warehouse')).toBe(true)
            expect(store.can(permission, factory, 'production')).toBe(false)
            expect(store.can(permission, factory, 'molding')).toBe(false)
          }
        }
      }
      store.effectiveAccess.push({
        permission_code: 'molding_sample:inventory_issue', factory_id: 'huadeng', department: '*',
        effect: 'deny', allowed: false, source_type: 'user_override', source_ids: ['deny-huadeng'],
      })
      expect(store.can('molding_sample:inventory_issue', 'huadeng', 'pmc-warehouse')).toBe(false)
      expect(store.can('molding_sample:inventory_issue', 'huaxing', 'pmc-warehouse')).toBe(true)
    },
  )

  it('keeps the legacy flat permission plus factory-scope behavior', () => {
    const store = useAuthStore()
    store.applySession(session({ grants: [] }))

    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(true)
    expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(true)
    expect(store.can('maintenance:update', 'huadeng', 'engineering')).toBe(false)
    expect(store.matchingGrants('maintenance:update', 'huaxing', 'engineering')).toHaveLength(0)
  })

  it.each(['legacy', 'shadow'] as const)(
    'keeps ordinary grants within their factory and department in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      store.applySession(session({
        authz_mode: authzMode,
        grants: [{
          role_id: 'engineer',
          role_code: 'engineer',
          role_name: '工程师',
          factory_id: 'huaxing',
          department: 'engineering',
          permissions: ['maintenance:update'],
          scope_mode: 'own_factory',
          read_permission_codes: [],
          unrestricted_department: false,
          data_scope: 'department',
        }],
      }))

      expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(true)
      expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(false)
      expect(store.can('maintenance:update', 'huadeng', 'engineering')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow'] as const)(
    'does not expose carton warehouse operations from regular QC grants in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      const permissions = ['carton_procurement:order_write', 'carton_procurement:inventory_write']
      store.applySession(session({
        authz_mode: authzMode,
        permissions,
        grants: [{
          role_id: 'qc-order-helper',
          role_code: 'qc-order-helper',
          role_name: 'QC 订单协助',
          factory_id: 'huaxing',
          department: 'qc',
          permissions,
          unrestricted_department: false,
          data_scope: 'department',
        }],
      }))

      for (const permission of permissions) {
        expect(store.can(permission, 'huaxing', 'qc')).toBe(true)
        expect(store.can(permission, 'huaxing', 'carton')).toBe(false)
        expect(store.can(permission, 'huaxing', 'pmc-warehouse')).toBe(false)
      }

      store.applySession(session({
        authz_mode: authzMode,
        permissions,
        grants: [{
          role_id: 'warehouse-order-helper',
          role_code: 'warehouse-order-helper',
          role_name: '仓库订单协助',
          factory_id: 'huaxing',
          department: 'pmc-warehouse',
          permissions,
          unrestricted_department: false,
          data_scope: 'department',
        }],
      }))
      for (const permission of permissions) {
        expect(store.can(permission, 'huaxing', 'pmc-warehouse')).toBe(true)
        expect(store.can(permission, 'huaxing', 'qc')).toBe(false)
      }
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'lets a system position use its permissions across departments in its own factory in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      store.applySession(session({
        authz_mode: authzMode,
        permissions: ['maintenance:update'],
        grants: [{
          role_id: 'position-engineering-engineer',
          role_code: 'position_engineering_engineer',
          role_name: '工程师',
          factory_id: 'huaxing',
          department: 'engineering',
          permissions: ['maintenance:update'],
          scope_mode: 'own_factory',
          read_permission_codes: [],
          unrestricted_department: true,
          data_scope: 'department',
        }],
        effective_access: authzMode === 'enforce'
          ? [{
              permission_code: 'maintenance:update',
              factory_id: 'huaxing',
              department: 'engineering',
              effect: 'allow',
              allowed: true,
              source_type: 'role_binding',
              source_ids: ['position-binding'],
            }]
          : undefined,
      }))

      expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(true)
      expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(true)
      expect(store.can('maintenance:update', 'huadeng', 'engineering')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'limits cross-factory-read positions to their declared read permissions in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      store.applySession(session({
        authz_mode: authzMode,
        permissions: ['maintenance:read', 'maintenance:update'],
        factory_scopes: ['*'],
        grants: [{
          role_id: 'position-engineering-engineer',
          role_code: 'position_engineering_engineer',
          role_name: '工程师',
          factory_id: 'huaxing',
          department: 'engineering',
          permissions: ['maintenance:read', 'maintenance:update'],
          scope_mode: 'cross_factory_read',
          read_permission_codes: ['maintenance:read'],
          unrestricted_department: true,
          data_scope: 'all',
        }],
        effective_access: authzMode === 'enforce'
          ? [
              {
                permission_code: 'maintenance:read',
                factory_id: 'huaxing',
                department: 'engineering',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-binding'],
              },
              {
                permission_code: 'maintenance:update',
                factory_id: 'huaxing',
                department: 'engineering',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-binding'],
              },
            ]
          : undefined,
      }))

      expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(true)
      expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(true)
      expect(store.can('maintenance:update', 'huadeng', 'engineering')).toBe(false)
      expect(store.matchingGrants('maintenance:read', 'huadeng', 'qa')).toHaveLength(1)
      expect(store.matchingGrants('maintenance:update', 'huadeng', 'qa')).toHaveLength(0)
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'expands only production-task read for an own-factory system position in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      store.applySession(session({
        authz_mode: authzMode,
        permissions: ['molding_sample:production_read', 'carton_mark:read'],
        factory_scopes: ['huaxing', '*'],
        grants: [{
          role_id: 'position_qa_clerk',
          role_code: 'position_qa_clerk',
          role_name: 'QA文员',
          factory_id: 'huaxing',
          department: 'qa',
          permissions: ['molding_sample:production_read', 'carton_mark:read'],
          scope_mode: 'own_factory',
          read_permission_codes: ['molding_sample:production_read', 'carton_mark:read'],
          unrestricted_department: true,
          data_scope: 'department',
        }],
        effective_access: authzMode === 'enforce'
          ? [
              {
                permission_code: 'molding_sample:production_read',
                factory_id: 'huaxing',
                department: 'qa',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-qa-clerk'],
              },
              {
                permission_code: 'carton_mark:read',
                factory_id: 'huaxing',
                department: 'qa',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-qa-clerk'],
              },
            ]
          : undefined,
      }))

      expect(store.can('molding_sample:production_read', 'huaxing', 'production')).toBe(true)
      expect(store.can('molding_sample:production_read', 'huadeng', 'production')).toBe(true)
      expect(store.can('carton_mark:read', 'huaxing', 'qa')).toBe(true)
      expect(store.can('carton_mark:read', 'huaxing', 'qc')).toBe(false)
      expect(store.can('carton_mark:read', 'huadeng', 'qa')).toBe(false)
      expect(store.can('molding_sample:production_fillback', 'huaxing', 'production')).toBe(false)
      expect(store.can('molding_sample:production_fillback', 'huadeng', 'production')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'lets carton supervisors operate the home-factory QC carton workspace without granting carton keepers access in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      const permissions = [
        'carton_mark:read',
        'carton_mark:photo_upload',
        'carton_mark:review',
      ]
      store.applySession(session({
        authz_mode: authzMode,
        permissions,
        factory_scopes: ['huaxing'],
        department_scopes: ['carton'],
        grants: [{
          role_id: 'position_carton_supervisor',
          role_code: 'position_carton_supervisor',
          role_name: '纸箱部主管',
          factory_id: 'huaxing',
          department: 'carton',
          permissions,
          scope_mode: 'own_factory',
          read_permission_codes: ['carton_mark:read'],
          unrestricted_department: true,
          data_scope: 'department',
        }],
        effective_access: authzMode === 'enforce'
          ? permissions.map((permission) => ({
              permission_code: permission,
              factory_id: 'huaxing',
              department: 'carton',
              effect: 'allow' as const,
              allowed: true,
              source_type: 'role_binding',
              source_ids: ['position-carton-supervisor'],
            }))
          : undefined,
      }))

      for (const permission of permissions) {
        expect(store.can(permission, 'huaxing', 'qc')).toBe(true)
        expect(store.can(permission, 'huadeng', 'qc')).toBe(false)
      }

      store.applySession(session({
        authz_mode: authzMode,
        permissions: ['carton_mark:read', 'carton_mark:template_upload'],
        factory_scopes: ['huaxing'],
        department_scopes: ['carton'],
        grants: [{
          role_id: 'position_carton_warehouse_keeper',
          role_code: 'position_carton_warehouse_keeper',
          role_name: '纸箱仓管',
          factory_id: 'huaxing',
          department: 'carton',
          permissions: ['carton_mark:read', 'carton_mark:template_upload'],
          scope_mode: 'own_factory',
          read_permission_codes: ['carton_mark:read'],
          unrestricted_department: true,
          data_scope: 'department',
        }],
        effective_access: authzMode === 'enforce'
          ? [{
              permission_code: 'carton_mark:read',
              factory_id: 'huaxing',
              department: 'carton',
              effect: 'allow',
              allowed: true,
              source_type: 'role_binding',
              source_ids: ['position-carton-keeper'],
            }]
          : undefined,
      }))

      expect(store.can('carton_mark:read', 'huaxing', 'qc')).toBe(false)
      expect(store.can('carton_mark:photo_upload', 'huaxing', 'qc')).toBe(false)
      expect(store.can('carton_mark:review', 'huaxing', 'qc')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'lets fixed sales positions read other factories but initiate quotes only for their home factory and department in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      const permissions = [
        'internal_quote:read',
        'internal_quote:create',
        'internal_quote:clone',
      ]
      store.applySession(session({
        authz_mode: authzMode,
        permissions,
        factory_scopes: ['*'],
        department_scopes: ['sales-business'],
        grants: [{
          role_id: 'position_sales_business',
          role_code: 'position_sales_business',
          role_name: '业务',
          factory_id: 'huaxing',
          department: 'sales-business',
          permissions,
          scope_mode: 'cross_factory_read',
          read_permission_codes: ['internal_quote:read'],
          unrestricted_department: true,
          data_scope: 'all',
        }],
        effective_access: authzMode === 'enforce'
          ? permissions.map((permission) => ({
              permission_code: permission,
              factory_id: 'huaxing',
              department: 'sales-business',
              effect: 'allow' as const,
              allowed: true,
              source_type: 'role_binding',
              source_ids: ['sales-position-binding'],
            }))
          : undefined,
      }))

      expect(store.can('internal_quote:read', 'huadeng', 'sales-business')).toBe(true)
      expect(store.can('internal_quote:create', 'huaxing', 'sales-business')).toBe(true)
      expect(store.can('internal_quote:clone', 'huaxing', 'sales-business')).toBe(true)
      expect(store.can('internal_quote:create', 'huaxing', 'engineering')).toBe(false)
      expect(store.can('internal_quote:clone', 'huaxing', 'engineering')).toBe(false)
      expect(store.can('internal_quote:create', 'huadeng', 'sales-business')).toBe(false)
      expect(store.can('internal_quote:clone', 'huadeng', 'sales-business')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow'] as const)(
    'keeps valid custom quote grants additive beside a fixed sales position in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      const permissions = ['internal_quote:read', 'internal_quote:create']
      store.applySession(session({
        authz_mode: authzMode,
        permissions,
        factory_scopes: ['*'],
        grants: [
          {
            role_id: 'position_sales_business',
            role_code: 'position_sales_business',
            role_name: '业务',
            factory_id: 'huaxing',
            department: 'sales-business',
            permissions,
            scope_mode: 'cross_factory_read',
            read_permission_codes: ['internal_quote:read'],
            unrestricted_department: true,
            data_scope: 'all',
          },
          {
            role_id: 'custom-engineering-creator',
            role_code: 'custom-engineering-creator',
            role_name: '工程建单补充授权',
            factory_id: 'huaxing',
            department: 'engineering',
            permissions: ['internal_quote:create'],
            unrestricted_department: false,
            data_scope: 'department',
          },
          {
            role_id: 'custom-huadeng-sales-creator',
            role_code: 'custom-huadeng-sales-creator',
            role_name: '华登业务建单补充授权',
            factory_id: 'huadeng',
            department: 'sales-business',
            permissions: ['internal_quote:create'],
            unrestricted_department: false,
            data_scope: 'department',
          },
        ],
      }))

      expect(store.can('internal_quote:create', 'huaxing', 'sales-business')).toBe(true)
      expect(store.can('internal_quote:create', 'huaxing', 'engineering')).toBe(true)
      expect(store.can('internal_quote:create', 'huadeng', 'sales-business')).toBe(true)
      expect(store.can('internal_quote:create', 'huadeng', 'engineering')).toBe(false)
      expect(store.can('internal_quote:create', 'huakang-c', 'sales-business')).toBe(false)
    },
  )

  it.each(['legacy', 'shadow', 'enforce'] as const)(
    'lets cross-factory-operate positions use every selected permission across factories in %s mode',
    (authzMode) => {
      const store = useAuthStore()
      store.applySession(session({
        authz_mode: authzMode,
        permissions: ['maintenance:read', 'maintenance:update'],
        factory_scopes: ['*'],
        grants: [{
          role_id: 'position-engineering-manager',
          role_code: 'position_engineering_manager',
          role_name: '经理',
          factory_id: 'huaxing',
          department: 'engineering',
          permissions: ['maintenance:read', 'maintenance:update'],
          scope_mode: 'cross_factory_operate',
          read_permission_codes: ['maintenance:read'],
          unrestricted_department: true,
          data_scope: 'all',
        }],
        effective_access: authzMode === 'enforce'
          ? [
              {
                permission_code: 'maintenance:read',
                factory_id: 'huaxing',
                department: 'engineering',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-binding'],
              },
              {
                permission_code: 'maintenance:update',
                factory_id: 'huaxing',
                department: 'engineering',
                effect: 'allow',
                allowed: true,
                source_type: 'role_binding',
                source_ids: ['position-binding'],
              },
            ]
          : undefined,
      }))

      expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(true)
      expect(store.can('maintenance:update', 'huadeng', 'qa')).toBe(true)
    },
  )

  it('keeps cross-factory-read position notifications inside the home factory and department', () => {
    const store = useAuthStore()
    store.applySession(session({
      permissions: ['molding_sample:read', 'molding_sample:notification_read'],
      factory_scopes: ['*'],
      grants: [{
        role_id: 'position_engineering_engineer',
        role_code: 'position_engineering_engineer',
        role_name: '工程师',
        factory_id: 'huaxing',
        department: 'engineering',
        permissions: ['molding_sample:read', 'molding_sample:notification_read'],
        scope_mode: 'cross_factory_read',
        read_permission_codes: ['molding_sample:read', 'molding_sample:notification_read'],
        unrestricted_department: true,
        data_scope: 'all',
      }],
    }))

    expect(store.can('molding_sample:read', 'huadeng', 'engineering')).toBe(true)
    expect(store.can('molding_sample:notification_read', 'huaxing', 'engineering')).toBe(true)
    expect(store.can('molding_sample:notification_read', 'huaxing', 'production')).toBe(false)
    expect(store.can('molding_sample:notification_read', 'huadeng', 'engineering')).toBe(false)
  })

  it('lets a molding supervisor receive cross-factory production notifications only', () => {
    const store = useAuthStore()
    store.applySession(session({
      permissions: ['molding_sample:production_read', 'molding_sample:notification_read'],
      factory_scopes: ['*'],
      grants: [{
        role_id: 'position_molding_supervisor',
        role_code: 'position_molding_supervisor',
        role_name: '啤机主管',
        factory_id: 'huaxing',
        department: 'production',
        permissions: ['molding_sample:production_read', 'molding_sample:notification_read'],
        scope_mode: 'cross_factory_operate',
        read_permission_codes: ['molding_sample:production_read', 'molding_sample:notification_read'],
        unrestricted_department: true,
        data_scope: 'all',
      }],
    }))

    expect(store.can('molding_sample:notification_read', 'huaxing', 'molding')).toBe(true)
    expect(store.can('molding_sample:notification_read', 'huadeng', 'production')).toBe(true)
    expect(store.can('molding_sample:notification_read', 'huadeng', 'engineering')).toBe(false)
  })

  it('keeps the general manager notification scope unrestricted', () => {
    const store = useAuthStore()
    store.applySession(session({
      permissions: ['molding_sample:notification_read'],
      factory_scopes: ['*'],
      grants: [{
        role_id: 'position_general_manager',
        role_code: 'position_general_manager',
        role_name: '总经理',
        factory_id: 'huaxing',
        department: 'management',
        permissions: ['molding_sample:notification_read'],
        scope_mode: 'cross_factory_operate',
        read_permission_codes: ['molding_sample:notification_read'],
        unrestricted_department: true,
        data_scope: 'all',
      }],
    }))

    expect(store.can('molding_sample:notification_read', 'huadeng', 'engineering')).toBe(true)
    expect(store.can('molding_sample:notification_read', 'huadeng', 'production')).toBe(true)
  })

  it('does not let a wildcard system-position binding bypass its configured scope mode', () => {
    const store = useAuthStore()
    const applyPosition = (scopeMode: 'own_factory' | 'cross_factory_read' | 'cross_factory_operate') => {
      store.applySession(session({
        authz_mode: 'legacy',
        permissions: ['maintenance:read', 'maintenance:update'],
        grants: [{
          role_id: 'position_engineering_engineer',
          role_code: 'position_engineering_engineer',
          role_name: '工程师',
          factory_id: '*',
          department: '*',
          permissions: ['maintenance:read', 'maintenance:update'],
          scope_mode: scopeMode,
          read_permission_codes: ['maintenance:read'],
          unrestricted_department: true,
          data_scope: 'all',
        }],
      }))
    }

    applyPosition('own_factory')
    expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(false)
    expect(store.can('maintenance:update', 'huadeng', 'qa')).toBe(false)

    applyPosition('cross_factory_read')
    expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(true)
    expect(store.can('maintenance:update', 'huadeng', 'qa')).toBe(false)

    applyPosition('cross_factory_operate')
    expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(true)
    expect(store.can('maintenance:update', 'huadeng', 'qa')).toBe(true)
  })

  it('honors scoped denies and ignores an old delegated system management snapshot', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      effective_access: [
        {
          permission_code: 'maintenance:update',
          factory_id: 'huaxing',
          department: 'engineering',
          effect: 'allow',
          allowed: true,
          source_type: 'role',
          source_ids: ['engineer'],
        },
        {
          permission_code: 'maintenance:update',
          factory_id: 'huaxing',
          department: 'engineering',
          effect: 'deny',
          allowed: false,
          source_type: 'override',
          source_ids: ['override-1'],
        },
        {
          permission_code: 'system:user_manage',
          factory_id: 'huadeng',
          department: 'engineering',
          effect: 'allow',
          allowed: true,
          source_type: 'role',
          source_ids: ['factory-manager'],
        },
      ],
    }))

    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(false)
    expect(store.can('maintenance:update', 'huaxing')).toBe(false)
    expect(store.can('system:user_manage')).toBe(false)
    expect(store.can('system:user_manage', 'huadeng', 'engineering')).toBe(false)
    expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(false)
  })

  it('treats an explicitly empty effective snapshot as default deny', () => {
    const store = useAuthStore()
    store.applySession(session({ authz_mode: 'enforce', effective_access: [] }))

    expect(store.hasPermission('maintenance:update')).toBe(true)
    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(false)
  })

  it('lets the protected wildcard administrator access newly registered permissions', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      permissions: [],
      effective_access: [],
      grants: [{
        role_id: 'admin',
        role_code: 'admin',
        role_name: '集团超级管理员',
        factory_id: '*',
        department: '*',
        permissions: [],
        data_scope: 'global',
      }],
    }))

    expect(store.can('new_module:manage', 'huaxing', 'engineering')).toBe(true)
  })

  it('recognizes the legacy protected administrator system department binding', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      permissions: [],
      effective_access: [],
      grants: [{
        role_id: 'admin',
        role_code: 'admin',
        role_name: '集团超级管理员',
        factory_id: '*',
        department: 'system',
        permissions: [],
        data_scope: 'global',
      }],
    }))

    expect(store.can('new_module:manage', 'huaxing', 'engineering')).toBe(true)
  })

  it.each(['legacy', 'shadow'] as const)('keeps old flat permission and scope checks in %s mode', (authzMode) => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: authzMode,
      grants: [],
      effective_access: [{
        permission_code: 'maintenance:update',
        factory_id: 'huaxing',
        department: 'engineering',
        effect: 'deny',
        allowed: false,
        source_type: 'override',
        source_ids: ['deny-1'],
      }],
    }))

    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(true)
    expect(store.can('maintenance:update', 'huaxing', 'qa')).toBe(true)
    expect(store.can('maintenance:update', 'huadeng', 'engineering')).toBe(false)
    expect(store.can('unknown:read', 'huaxing', 'engineering')).toBe(false)
  })

  it('uses canonical effective access instead of flat unions in enforce mode', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      permissions: ['maintenance:update'],
      factory_scopes: ['huaxing'],
      department_scopes: ['engineering'],
      effective_access: [],
    }))

    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(false)
  })

  it('fails closed when enforce mode omits the canonical snapshot', () => {
    const store = useAuthStore()
    store.applySession(session({ authz_mode: 'enforce', effective_access: undefined }))

    expect(store.can('maintenance:update', 'huaxing', 'engineering')).toBe(false)
  })

  it('passes factory and department scope through canAny decisions', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      effective_access: [{
        permission_code: 'molding_sample:cross_factory_read',
        factory_id: '*',
        department: 'engineering',
        effect: 'allow',
        allowed: true,
        source_type: 'role',
        source_ids: ['group-molding-sample-viewer'],
      }],
    }))

    expect(store.canAny(
      ['molding_sample:read', 'molding_sample:cross_factory_read'],
      'huadeng',
      'engineering',
    )).toBe(true)
    expect(store.canAny(
      ['molding_sample:read', 'molding_sample:cross_factory_read'],
      'huadeng',
      'production',
    )).toBe(false)
  })

  it('does not let a wildcard default deny hide an exact scoped role allow', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      grants: [
        {
          role_id: 'group-molding-readonly',
          role_code: 'group-molding-readonly',
          role_name: '集团啤办只读',
          factory_id: '*',
          department: '*',
          permissions: ['molding_sample:cross_factory_read'],
          data_scope: 'all',
        },
        {
          role_id: 'engineer',
          role_code: 'engineer',
          role_name: '工程师',
          factory_id: 'huaxing',
          department: 'engineering',
          permissions: ['molding_sample:create'],
          data_scope: 'department',
        },
      ],
      effective_access: [
        {
          permission_code: 'molding_sample:create',
          factory_id: '*',
          department: '*',
          effect: 'deny',
          allowed: false,
          source_type: 'default',
          source_ids: [],
        },
        {
          permission_code: 'molding_sample:create',
          factory_id: 'huaxing',
          department: 'engineering',
          effect: 'allow',
          allowed: true,
          source_type: 'role_binding',
          source_ids: ['engineer-binding'],
        },
      ],
    }))

    expect(store.can('molding_sample:create', 'huaxing', 'engineering')).toBe(true)
    expect(store.can('molding_sample:create', 'huadeng', 'engineering')).toBe(false)
  })

  it('keeps an explicit wildcard user deny above an exact scoped role allow', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      effective_access: [
        {
          permission_code: 'molding_sample:create',
          factory_id: '*',
          department: '*',
          effect: 'deny',
          allowed: false,
          source_type: 'user_override',
          source_ids: ['deny-create'],
        },
        {
          permission_code: 'molding_sample:create',
          factory_id: 'huaxing',
          department: 'engineering',
          effect: 'allow',
          allowed: true,
          source_type: 'role_binding',
          source_ids: ['engineer-binding'],
        },
      ],
    }))

    expect(store.can('molding_sample:create', 'huaxing', 'engineering')).toBe(false)
  })

  it('keeps a home-factory deny local while a scoped position still allows another factory', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      permissions: ['maintenance:read'],
      grants: [{
        role_id: 'position_engineering_engineer',
        role_code: 'position_engineering_engineer',
        role_name: '工程师',
        factory_id: 'huaxing',
        department: 'engineering',
        permissions: ['maintenance:read'],
        scope_mode: 'cross_factory_read',
        read_permission_codes: ['maintenance:read'],
        unrestricted_department: true,
        data_scope: 'all',
      }],
      effective_access: [{
        permission_code: 'maintenance:read',
        factory_id: 'huaxing',
        department: 'engineering',
        effect: 'deny',
        allowed: false,
        source_type: 'user_override',
        source_ids: ['deny-home-read'],
      }],
    }))

    expect(store.can('maintenance:read', 'huaxing', 'engineering')).toBe(false)
    expect(store.can('maintenance:read', 'huadeng', 'qa')).toBe(true)
    expect(store.can('maintenance:read')).toBe(true)
  })

  it('keeps a wildcard explicit deny above an anywhere permission summary', () => {
    const store = useAuthStore()
    store.applySession(session({
      authz_mode: 'enforce',
      permissions: ['maintenance:read'],
      effective_access: [{
        permission_code: 'maintenance:read',
        factory_id: '*',
        department: '*',
        effect: 'deny',
        allowed: false,
        source_type: 'user_override',
        source_ids: ['deny-all-read'],
      }],
    }))

    expect(store.can('maintenance:read')).toBe(false)
  })

})
