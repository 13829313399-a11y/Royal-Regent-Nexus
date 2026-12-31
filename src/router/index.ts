import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import DashboardView from '@/views/DashboardView.vue'
import {
  hasRoutePermissions,
  shouldEnforcePagePermissions,
  shouldRedirectForbiddenPageToHome,
} from '@/config/pageAccessPolicy'
import { getDepartmentModule, isFactoryContextId, isModuleDepartmentId } from '@/data/enterpriseMock'
import { canOpenShipping } from '@/data/shippingFactories'
import { canChangeFactory } from '@/lib/factoryChangeGuard'
import { guardSprayNavigation } from '@/features/spray-production/navigationGuard'
import { guardThreeDNavigation } from '@/features/three-d-printing/navigationGuard'
import { guardCartonNavigation } from '@/features/carton-procurement/navigationGuard'
import { guardQuoteNavigation } from '@/features/internal-quote/navigationGuard'
import { guardUvNavigation } from '@/features/uv-operations/navigationGuard'
import { guardShippingNavigation } from '@/features/indonesia-shipping/navigationGuard'
import { sprayProductionRoutes } from '@/features/spray-production/routes'
import { uvOperationsRoutes } from '@/features/uv-operations/routes'
import { cuttingOperationsRoutes } from '@/features/cutting-operations/routes'
import { warehouseOperationsRoutes } from '@/features/warehouse-operations/routes'
import { UV_BASE, UV_FACTORY } from '@/features/uv-operations/contracts'
import { installBrowserBackExitGuard } from '@/lib/browserBackExitGuard'
import { applyDefaultLanding, resolvePostLoginRedirect } from '@/lib/postLoginRedirect'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { messagingCapabilities, messagingEnabled } from '@/features/collaboration/capabilities'
import { setPageTitle } from '@/lib/documentTitle'
import { installRouteMotionNavigation } from '@/features/route-motion/navigation'
import { installCuttingResourceRecovery } from '@/features/cutting-operations/resourceRecovery'

const qcInspectionOperationsView = () => import('@/views/QcOperationsCenterView.vue')
import { identityUiEnabled, positionWorkbenchEnabled, consolidatedIamEnabled, iamStudioEnabled } from '@/components/iam/workspace/iam-navigation'
import { legacyIamAccountTarget, consolidatedIamTarget } from './iamCompatibility'
const qcInspectionFullPageMeta = {
  qcFactoryWorkspace: true,
  fullPage: true,
  requiresAuth: true,
  permissions: ['qc_inspection:read'],
  enforcePermissions: true,
  allowAuthenticatedReadOnly: true,
  permissionDepartment: 'qc',
}

const routes: RouteRecordRaw[] = [
  {
    path: '/supplier-quality/:client(mobile)?',
    name: 'supplier-quality',
    component: () => import('@/views/SupplierQualityView.vue'),
    meta: { title: '供应商质量管理', requiresAuth: true, qcFactoryWorkspace: true, fullPage: true },
  },
  { path: '/modules/sales-business/material-planning', name: 'material-planning', component: () => import('@/features/material-planning/MaterialPlanningView.vue'), meta: { title: '需求试算草稿', requiresAuth: true, permissions: ['material_plan:read'], strictPermissions: true, enforcePermissions: true, permissionFactoryId: 'huakang-c', permissionDepartment: 'sales-business' } },
  { path: '/modules/pmc-warehouse/process-material-dates', name: 'process-material-dates', component: () => import('@/features/material-planning/ProcessDatesView.vue'), meta: { title: '工序物料期', requiresAuth: true, permissions: ['material_plan:dates_read'], strictPermissions: true, enforcePermissions: true, permissionFactoryId: 'huakang-c', permissionDepartment: 'pmc-warehouse' } },
  { path: '/modules/pmc-warehouse/material-purchasing', name: 'material-purchasing', component: () => import('@/features/material-planning/MaterialPurchasingView.vue'), meta: { title: '采购制单与审核', requiresAuth: true, permissions: ['material_purchase:read'], strictPermissions: true, enforcePermissions: true, permissionFactoryId: 'huakang-c', permissionDepartment: 'pmc-warehouse' } },
  { path: '/modules/engineering/bom', name: 'engineering-bom', component: () => import('@/features/engineering-bom/EngineeringBomView.vue'), meta: { title: '工程 BOM', requiresAuth: true, permissions: ['engineering_bom:read'], strictPermissions: true, enforcePermissions: true, permissionFactoryId: 'huakang-c', permissionDepartment: 'engineering' } },
  { path: '/online-documents', name: 'online-documents', component: () => import('@/views/OnlineDocumentsView.vue'), meta: { title: '在线文档', fullPage: true, requiresAuth: true } },
  { path: '/account/position', name: 'account-position', component: () => import('@/features/identity-management/MyPositionPanel.vue'), meta: { title: '我的岗位与权限', fullPage: iamStudioEnabled, requiresAuth: true } },
  { path: '/modules/pmc-warehouse/material-handover', name: 'material-handover', component: () => import('@/features/material-handover/MaterialHandoverView.vue'), meta: { title: '制单与扫码交接', fullPage: true, requiresAuth: true, permissions: ['fabric_operations:read'], enforcePermissions: true, strictPermissions: true, permissionFactoryId: 'huakang-c', permissionDepartment: 'pmc-warehouse' } },
  { path: '/material-handover/prepare', name: 'material-handover-external', component: () => import('@/features/material-handover/MaterialHandoverView.vue'), props: { external: true }, meta: { title: '物料单据制单', fullPage: true, requiresAuth: false } },
  { path: '/messages', name: 'messages', component: () => import('@/views/MessagesView.vue'), meta: { title: '私信', requiresAuth: true } },
  { path: '/me', name: 'my-space', component: () => import('@/views/MySpaceView.vue'), meta: { title: '我的空间', requiresAuth: true } },
  { path: '/notifications', name: 'notification-center', component: () => import('@/views/NotificationCenterView.vue'), meta: { title: '事项工作台', requiresAuth: true } },
  {
    path: '/carton-supplier', name: 'carton-supplier', component: () => import('@/views/CartonSupplierView.vue'),
    meta: { title: '纸箱供应商协同', fullPage: true, requiresAuth: true, permissions: ['carton_supplier:read'], enforcePermissions: true, strictPermissions: true, permissionFactoryContext: true, permissionDepartment: '*' },
  },
  {
    path: '/carton-supplier/carton-mark', name: 'carton-supplier-carton-mark', component: () => import('@/views/CartonSupplierMarkTemplatesView.vue'),
    meta: { title: '供应商箱唛资料库', fullPage: true, requiresAuth: true, permissions: ['carton_supplier:read'], enforcePermissions: true, strictPermissions: true, permissionFactoryContext: true, permissionDepartment: '*' },
  },
  {
    path: '/carton-supplier-management', name: 'carton-supplier-management', redirect: to => ({ path: '/modules/pmc-warehouse/carton-procurement', query: { ...to.query, tab: 'receipts', receipt_page: 'supplier' } }),
    meta: { title: '供应商协同管理', fullPage: true, requiresAuth: true, permissions: ['carton_procurement:read'], enforcePermissions: true, strictPermissions: true },
  },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: {
      title: '账号登录',
      fullPage: true,
      requiresAuth: false,
    },
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/RegisterView.vue'),
    meta: {
      title: '账号申请',
      fullPage: true,
      requiresAuth: false,
    },
  },
  {
    path: '/reset-password',
    name: 'reset-password',
    component: () => import('@/views/PasswordResetCompleteView.vue'),
    meta: {
      title: '设置新密码',
      fullPage: true,
      requiresAuth: false,
    },
  },
  {
    path: '/',
    name: 'dashboard',
    component: DashboardView,
    meta: {
      title: '集团运营总览',
      requiresAuth: true,
    },
  },
  {
    path: '/people',
    name: 'people-directory',
    component: () => import('@/views/PeopleDirectoryView.vue'),
    meta: {
      title: '成员目录',
      requiresAuth: true,
    },
  },
  {
    path: '/modules',
    redirect: '/modules/engineering',
  },
  {
    path: '/tools',
    name: 'shared-tool-center',
    component: () => import('@/views/ToolCenterView.vue'),
    meta: {
      title: '公共工具栏',
      requiresAuth: true,
    },
  },
  {
    path: '/modules/:department',
    name: 'modules-department',
    component: () => import('@/views/ModuleCenterView.vue'),
    meta: {
      title: '部门模块中心',
      requiresAuth: true,
    },
    beforeEnter: (to) => {
      const department = String(to.params.department ?? '')
      if (!isModuleDepartmentId(department)) {
        return { path: '/modules/engineering', replace: true }
      }

      return true
    },
  },
  {
    path: '/modules/production/injection-scheduling',
    name: 'injection-scheduling',
    component: () => import('@/views/InjectionSchedulingView.vue'),
    meta: { title: '注塑排产中枢', fullPage: true, requiresAuth: true },
  },
  {
    path: '/modules/production/customer-order-inbox',
    name: 'customer-order-inbox-production',
    component: () => import('@/views/CustomerOrderInboxView.vue'),
    meta: {
      title: '啤机部订单收件箱',
      fullPage: true,
      requiresAuth: true,
      permissions: ['customer_order:inbox_read'],
      permissionDepartment: 'production',
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/production/molding-sample-tasks',
    name: 'molding-sample-production-tasks',
    component: () => import('@/views/MoldingSampleProductionTaskView.vue'),
    meta: {
      title: '啤办生产任务单',
      fullPage: true,
      requiresAuth: true,
      permissions: ['molding_sample:production_read'],
      enforcePermissions: true,
    },
  },
  {
    path: '/change-password',
    name: 'change-password',
    component: () => import('@/views/ForcePasswordChangeView.vue'),
    meta: {
      title: '设置正式密码',
      fullPage: true,
      requiresAuth: true,
    },
  },
  {
    path: '/modules/production/three-d-printing',
    name: 'three-d-printing-management',
    component: () => import('@/views/ThreeDPrintingManagementView.vue'),
    meta: {
      title: '3D打印机管理',
      fullPage: true,
      requiresAuth: true,
      permissions: ['three_d_printing:read'],
      enforcePermissions: true,
      strictPermissions: true,
      permissionFactoryId: 'huakang-a',
      permissionDepartment: 'three-d-printing',
    },
  },
  ...sprayProductionRoutes,
  ...uvOperationsRoutes,
  ...cuttingOperationsRoutes,
  ...warehouseOperationsRoutes,
  {
    path: '/modules/pmc-warehouse/raw-material-management',
    name: 'raw-material-management',
    component: () => import('@/views/RawMaterialManagementView.vue'),
    meta: {
      title: '原料管理模块',
      fullPage: true,
      requiresAuth: true,
      permissions: ['molding_sample:raw_material_write'],
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/pmc-warehouse/shipping-management',
    redirect: to => ({ name: 'shipping-management', query: to.query, hash: to.hash }),
  },
  {
    path: '/modules/shipping/shipping-management',
    name: 'shipping-management',
    component: () => import('@/features/shipping-management/ShippingManagementView.vue'),
    meta: {
      title: '船务管理',
      fullPage: true,
      requiresAuth: true,
    },
  },
  {
    path: '/modules/sales-business/mainland-invoice',
    redirect: to => ({ name: 'mainland-invoice', query: to.query, hash: to.hash }),
  },
  {
    path: '/modules/accounting/mainland-invoice',
    name: 'mainland-invoice',
    component: () => import('@/views/MainlandInvoiceView.vue'),
    meta: {
      title: '大陆发票',
      fullPage: true,
      requiresAuth: true,
      permissions: ['mainland_invoice:generate'],
      permissionDepartment: 'accounting',
      permissionFactoryContext: true,
      enforcePermissions: true,
      strictPermissions: true,
    },
  },
  {
    path: '/modules/sales-business/customer-price-conversion',
    name: 'customer-price-conversion',
    component: () => import('@/views/CustomerPriceConversionView.vue'),
    meta: {
      title: '客价转换台',
      fullPage: true,
      requiresAuth: true,
      permissions: ['customer_price:read', 'customer_price:import_internal_quote'],
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/sales-business/internal-quote-desk',
    component: () => import('@/views/InternalQuoteDeskView.vue'),
    meta: {
      title: '内部报价台',
      fullPage: true,
      requiresAuth: true,
      permissions: ['internal_quote:read'],
      enforcePermissions: true,
    },
    children: [
      {
        path: '',
        name: 'internal-quote-desk-home',
        component: () => import('@/components/modules/sales/internal-quote/InternalQuoteHome.vue'),
        meta: { title: '内部报价台', fullPage: true, requiresAuth: true },
      },
      {
        path: ':quoteId/collaboration',
        name: 'internal-quote-collaboration',
        component: () => import('@/components/modules/sales/internal-quote/InternalQuoteCollaboration.vue'),
        meta: { title: '内部报价协作', fullPage: true, requiresAuth: true },
      },
      {
        path: ':quoteId/summary',
        name: 'internal-quote-summary',
        component: () => import('@/components/modules/sales/internal-quote/InternalQuoteSummary.vue'),
        meta: { title: '内部报价汇总与放行', fullPage: true, requiresAuth: true },
      },
      {
        path: ':quoteId/export',
        name: 'internal-quote-export-summary',
        component: () => import('@/components/modules/sales/internal-quote/InternalQuoteExportSummary.vue'),
        meta: { title: '内部报价导出汇总', fullPage: true, requiresAuth: true },
      },
    ],
  },
  {
    path: '/modules/sales-business/quote-center',
    redirect: '/modules/sales-business/customer-price-conversion',
  },
  {
    path: '/modules/sales-business/quote-center/customer-price-conversion',
    redirect: '/modules/sales-business/customer-price-conversion',
  },
  {
    path: '/modules/sales-business/order-approval',
    redirect: '/modules/sales-business',
  },
  {
    path: '/modules/sales-business/zuru-intake',
    redirect: { name: 'customer-order-center', query: { factory: 'huakang-a', customer: 'zuru', section: 'import' } },
  },
  {
    path: '/modules/sales-business/po-schedule-intake',
    name: 'customer-order-center',
    component: () => import('@/views/CustomerOrderCenterView.vue'),
    meta: {
      title: '客户订单中心',
      fullPage: true,
      requiresAuth: true,
      permissions: ['customer_order:read'],
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/sales-business/indonesia-shipping',
    name: 'indonesia-shipping',
    component: () => import('@/views/IndonesiaShippingView.vue'),
    meta: {
      title: '印尼走货明细', fullPage: true, requiresAuth: true,
      permissions: ['indonesia_shipping:read'], permissionDepartment: 'sales-business',
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/sales-business/indonesia-material-shipment',
    redirect: ({ query }) => ({
      path: '/modules/sales-business',
      query: typeof query.factory === 'string' && isFactoryContextId(query.factory)
        ? { factory: query.factory }
        : {},
      hash: '',
    }),
  },
  {
    path: '/modules/pmc-warehouse/carton-mark-check',
    name: 'carton-mark-template',
    component: () => import('@/views/CartonMarkTemplateView.vue'),
    meta: {
      title: '箱唛资料模板',
      fullPage: true,
      requiresAuth: true,
    },
  },
  {
    path: '/modules/pmc-warehouse/carton-procurement',
    name: 'carton-procurement',
    component: () => import('@/views/CartonProcurementRoute.vue'),
    meta: {
      title: '纸箱采购协同',
      fullPage: true,
      requiresAuth: true,
      permissions: ['carton_procurement:read', 'carton_procurement:special_request_submit'],
      permissionFactoryContext: true,
      permissionDepartments: ['pmc-warehouse', 'carton'],
      enforcePermissions: true,
      strictPermissions: true,
    },
  },
  {
    path: '/modules/pmc-warehouse/customer-order-inbox',
    name: 'customer-order-inbox-pmc',
    component: () => import('@/views/CustomerOrderInboxView.vue'),
    meta: {
      title: 'PMC / 仓库订单收件箱',
      fullPage: true,
      requiresAuth: true,
      permissions: ['customer_order:inbox_read'],
      permissionDepartment: 'pmc-warehouse',
      enforcePermissions: true,
    },
  },
  {
    path: '/modules/qc/carton-mark-check',
    name: 'qc-carton-mark-check',
    component: () => import('@/views/CartonMarkQcVerificationView.vue'),
    meta: {
      title: 'QC 箱唛核验',
      fullPage: true,
      requiresAuth: true,
      permissions: ['carton_mark:read'],
      enforcePermissions: true,
      strictPermissions: true,
      permissionDepartment: 'qc',
    },
  },
  {
    path: '/modules/qa/engineering-tests',
    name: 'qa-engineering-tests',
    component: () => import('@/features/qa-engineering-tests/EngineeringTestWorkspace.vue'),
    meta: { title: 'QA 工程测试', fullPage: true, requiresAuth: true },
  },
  {
    path: '/modules/qa/carton-mark-check',
    name: 'carton-mark-check',
    component: () => import('@/views/CartonMarkVerificationView.vue'),
    meta: {
      title: '箱唛核验',
      fullPage: true,
      requiresAuth: true,
      permissions: ['carton_mark:read'],
      enforcePermissions: true,
      strictPermissions: true,
      permissionDepartment: 'qa',
    },
  },
  {
    path: '/modules/qc/inspection-operations',
    name: 'qc-inspection-schedule',
    component: qcInspectionOperationsView,
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 验货总排期',
    },
  },
  {
    path: '/modules/qc/inspection-operations/schedule-details',
    name: 'qc-inspection-schedule-details',
    component: qcInspectionOperationsView,
    meta: { ...qcInspectionFullPageMeta, title: 'QC 排期明细' },
  },
  {
    path: '/modules/qc/inspection-operations/order-records',
    name: 'qc-inspection-order-records',
    component: qcInspectionOperationsView,
    meta: { ...qcInspectionFullPageMeta, title: 'QC 全部验货记录' },
  },
  {
    path: '/modules/qc/inspection-operations/orders/new',
    name: 'qc-inspection-order-new',
    redirect: (to) => ({ name: 'qc-inspection-schedule', query: { ...to.query, add: '1' } }),
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 临时订单录入',
    },
  },
  {
    path: '/modules/qc/inspection-operations/orders/:orderId',
    name: 'qc-inspection-order-detail',
    component: qcInspectionOperationsView,
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 验货主单详情',
    },
  },
  {
    path: '/modules/qc/inspection-operations/problems',
    name: 'qc-inspection-problems',
    component: qcInspectionOperationsView,
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 验货问题统计',
    },
  },
  {
    path: '/modules/qc/inspection-operations/reports',
    name: 'qc-inspection-reports',
    component: qcInspectionOperationsView,
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 报表中心',
    },
  },
  {
    path: '/modules/qc/inspection-operations/report-renaming',
    name: 'qc-inspection-report-renaming',
    redirect: (to) => ({ name: 'qc-inspection-reports', query: to.query }),
    meta: {
      ...qcInspectionFullPageMeta,
      title: 'QC 报表中心',
    },
  },
  {
    path: '/modules/accounting/indonesia-invoice-reconciliation',
    name: 'indonesia-invoice-reconciliation',
    component: () => import('@/views/IndonesiaInvoiceReconciliationView.vue'),
    meta: {
      title: '印尼票据核对',
      fullPage: true,
      requiresAuth: true,
    },
  },
  {
    path: '/modules/:department/:module',
    name: 'module-detail',
    component: () => import('@/views/ModuleDetailView.vue'),
    meta: {
      title: '模块详情',
      requiresAuth: true,
    },

  },
  {
    path: '/modules/molding-sample',
    name: 'molding-sample',
    component: () => import('@/views/MoldingSampleView.vue'),
    meta: {
      title: '啤办进度追踪',
      fullPage: true,
      requiresAuth: true,
      permissions: ['molding_sample:read', 'molding_sample:cross_factory_read'],
      enforcePermissions: true,
      allowAuthenticatedReadOnly: true,
    },
  },
  {
    path: '/workbench',
    name: 'workbench',
    component: () => import('@/views/ApprovalWorkbenchView.vue'),
    meta: {
      title: '业务审批工作台',
      requiresAuth: true,
    },
  },
  {
    path: '/system',
    component: () => import('@/components/iam/workspace/IamWorkspaceLayout.vue'),
    meta: { fullPage: true, requiresAuth: true, enforcePermissions: true, strictPermissions: true, permissions: ['system:user_manage'] },
    children: [
  {
    path: '/system/users',
    name: 'system-users',
    component: identityUiEnabled
      ? positionWorkbenchEnabled ? consolidatedIamEnabled ? () => import('@/features/identity-management/PositionWorkbench.vue') : () => import('@/features/identity-management/LegacyPositionWorkbench.vue') : () => import('@/features/identity-management/PeopleCenter.vue')
      : () => import('@/views/SystemUserManagementView.vue'),
    meta: {
      title: '账号与权限管理',
      fullPage: true,
      requiresAuth: true,
      permissions: consolidatedIamEnabled ? ['system:user_manage', 'system:access_manage'] : ['system:user_manage'],
      enforcePermissions: true,
    },
  },
  {
    path: '/system/users/position-reviews', name: 'position-workbench-compatible',
    component: () => import('@/features/identity-management/LegacyPositionWorkbench.vue'),
    meta: { title: '岗位待办与权限', fullPage: true, requiresAuth: true, permissions: ['system:user_manage'], enforcePermissions: true },
  },
  {
    path: '/system/users/advanced', name: 'system-people-advanced', component: () => import('@/features/identity-management/PeopleCenter.vue'),
    meta: { title: '任职与工作交接', fullPage: true, requiresAuth: true, permissions: ['system:user_manage'], enforcePermissions: true },
  },
  {
    path: '/system/users/registration',
    name: 'system-registration',
    component: () => import('@/views/SystemUserManagementView.vue'),
    meta: { title: '注册审核与密码找回', fullPage: true, requiresAuth: true, permissions: ['system:user_manage'], enforcePermissions: true },
  },
  {
    path: '/system/users/:userId/access',
    name: 'system-user-access',
    component: () => import('@/views/UserAccessManagementView.vue'),
    meta: {
      title: '调整权限职位',
      fullPage: true,
      requiresAuth: true,
      permissions: ['system:access_manage'],
      enforcePermissions: true,
    },
  },
  {
    path: '/system/iam/roles',
    name: 'iam-role-templates',
    component: () => import('@/views/IamRoleTemplatesView.vue'),
    meta: {
      title: '内置职位权限',
      fullPage: true,
      requiresAuth: true,
      permissions: ['system:permission_catalog_read'],
      enforcePermissions: true,
    },
  },
  {
    path: '/system/iam/permissions',
    redirect: '/system/iam/roles',
  },
  {
    path: '/system/iam/requests',
    ...(identityUiEnabled ? {
      component: () => import('@/features/identity-management/IdentityRecords.vue'),
      meta: { title: '变更办理', fullPage: true, requiresAuth: true, permissions: ['system:access_manage'], enforcePermissions: true },
    } : { redirect: '/system/users' }),
  },
  {
    path: '/system/iam/audit',
    ...(identityUiEnabled ? {
      component: consolidatedIamEnabled ? () => import('@/features/identity-management/workspace/WorkspaceRecords.vue') : () => import('@/features/identity-management/IdentityRecords.vue'),
      meta: { title: consolidatedIamEnabled ? '操作记录' : '授权与人员记录', fullPage: true, requiresAuth: true, permissions: consolidatedIamEnabled ? ['system:user_manage', 'system:access_manage', 'system:audit_read'] : ['system:audit_read'], enforcePermissions: true },
    } : { redirect: '/system/users' }),
  },
    ],
  },
  {
    path: '/forbidden',
    name: 'forbidden',
    component: () => import('@/views/ForbiddenView.vue'),
    meta: {
      title: '无权限访问',
      fullPage: true,
      requiresAuth: true,
    },
    beforeEnter: () => shouldRedirectForbiddenPageToHome()
      ? { name: 'dashboard', replace: true }
      : true,
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/',
  },
]

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})
const routeMotionNavigation = installRouteMotionNavigation(router)

let routeLoadingStartedAt = 0
let routeLoadingTimer: number | undefined
let lastAuthorizationRefreshAt = 0
let latestNavigationVersion = 0
const loadingVersions = new WeakMap<object, number>()
const browserBackExitGuard = installBrowserBackExitGuard(router)

type AuthorizationRefreshResult = 'refreshed' | 'password-change' | 'forbidden' | 'login' | 'unchanged'

interface AuthorizationRefreshStore {
  isAuthenticated: boolean
  currentUser?: { id?: string; profile?: { primary_factory_id?: string } | null; force_password_change?: boolean } | null
  refreshSession: () => Promise<boolean>
  canAny: (permissions: string[], factoryId?: string, department?: string) => boolean
}

interface AuthorizationRefreshRouter {
  currentRoute: {
    value: {
      name?: unknown
      fullPath?: string
      query?: Record<string, unknown>
      meta: Record<string, unknown>
    }
  }
  replace: (location: { name: string; query?: Record<string, string> }) => unknown
}

const collaborationRoutes = new Set(['messages', 'my-space', 'people-directory'])

function factoryQueryForRoute(route: { name?: unknown; query?: Record<string, unknown> }) {
  const query = route.query ?? {}
  const target = route.name === 'login' || route.name === 'change-password'
    ? router.resolve(applyDefaultLanding(resolvePostLoginRedirect(router, query.redirect), useAuthStore()))
    : route
  // Collaboration links carry their own page filters, independent of the capsule.
  return collaborationRoutes.has(String(target.name)) ? {} : target.query ?? {}
}

function postLoginRedirectLocation(fullPath: string) {
  // A path-only route object does not carry the query/hash parsed from a URL.
  const { path, query, hash } = router.resolve(fullPath)
  return { path, query, hash, replace: true }
}

function syncAuthenticatedFactoryContextForRoute(
  authStore: Pick<AuthorizationRefreshStore, 'currentUser'>,
  query: Record<string, unknown>,
) {
  const user = authStore.currentUser
  if (!user?.id) return
  const appStore = useAppStore()
  appStore.setRequestedFactoryContext(query.factory)
  appStore.syncAuthenticatedFactoryContext({
    userId: user.id,
    primaryFactoryId: user.profile?.primary_factory_id,
  })
}

export async function refreshAndRevalidateAuthorization(
  authStore: AuthorizationRefreshStore,
  activeRouter: AuthorizationRefreshRouter,
): Promise<AuthorizationRefreshResult> {
  const refreshSucceeded = await authStore.refreshSession()
  const currentRoute = activeRouter.currentRoute.value
  const isPublicRoute = currentRoute.name === 'login' || currentRoute.meta.requiresAuth === false

  if (!refreshSucceeded) {
    if (!authStore.isAuthenticated && !isPublicRoute) {
      const redirect = currentRoute.fullPath && currentRoute.fullPath !== '/login'
        ? currentRoute.fullPath
        : '/'
      await activeRouter.replace({ name: 'login', query: { redirect } })
      return 'login'
    }
    return 'unchanged'
  }

  syncAuthenticatedFactoryContextForRoute(authStore, factoryQueryForRoute(currentRoute))

  if (isPublicRoute) return 'refreshed'

  if (authStore.currentUser?.force_password_change && currentRoute.name !== 'change-password') {
    const redirect = resolvePostLoginRedirect(router, currentRoute.fullPath)
    await activeRouter.replace({
      name: 'change-password',
      query: redirect === '/' ? {} : { redirect },
    })
    return 'password-change'
  }

  const permissions = Array.isArray(currentRoute.meta.permissions)
    ? currentRoute.meta.permissions.filter((permission): permission is string => typeof permission === 'string')
    : []
  if (
    currentRoute.name !== 'forbidden'
    && shouldEnforcePagePermissions(currentRoute.meta)
    && permissions.length
    && !hasRoutePermissions(currentRoute.meta, permissions, (codes, factory, department) => authStore.canAny(codes, factory, department), useAppStore().activeFactoryId)
  ) {
    await activeRouter.replace({ name: 'forbidden' })
    return 'forbidden'
  }

  return 'refreshed'
}

const refreshAuthorizationSnapshot = () => {
  const authStore = useAuthStore()
  const now = Date.now()
  if (!authStore.isAuthenticated || now - lastAuthorizationRefreshAt < 15_000) return
  lastAuthorizationRefreshAt = now
  void refreshAndRevalidateAuthorization(authStore, router)
}

window.addEventListener('focus', refreshAuthorizationSnapshot)

const finishRouteLoading = (version: number | undefined) => {
  if (version !== latestNavigationVersion) return
  if (routeLoadingTimer) {
    window.clearTimeout(routeLoadingTimer)
  }

  const elapsed = window.performance.now() - routeLoadingStartedAt
  const remainingTime = Math.max(180 - elapsed, 0)

  routeLoadingTimer = window.setTimeout(() => {
    if (version === latestNavigationVersion) useAppStore().finishRouteLoading()
  }, remainingTime)
}

router.beforeEach(async (to, from) => {
  const navigationVersion = ++latestNavigationVersion
  loadingVersions.set(to, navigationVersion)
  if (routeLoadingTimer) window.clearTimeout(routeLoadingTimer)
  const consolidatedTarget = consolidatedIamTarget(to, consolidatedIamEnabled, iamStudioEnabled)
  if (consolidatedTarget) return consolidatedTarget
  if (to.path === '/system/users') {
    const legacyTarget = legacyIamAccountTarget(to, identityUiEnabled, positionWorkbenchEnabled)
    if (legacyTarget) return legacyTarget
  }
  if (to.path.startsWith(UV_BASE) && to.query.factory !== UV_FACTORY) {
    return { path:'/modules/production', query:{factory:String(to.query.factory ?? 'group')}, replace:true }
  }
  if (!await guardSprayNavigation(to, from)) return false
  if (!guardThreeDNavigation(to, from)) return false
  if (!guardCartonNavigation(to, from)) return false
  if (!await guardQuoteNavigation(to, from)) return false
  if (!guardUvNavigation(to, from)) return false
  if (!await guardShippingNavigation(to, from)) return false
  if (to.name === 'three-d-printing-management' && to.query.factory !== 'huakang-a') {
    return { name: to.name, query: { ...to.query, factory: 'huakang-a', printer: undefined }, replace: true }
  }
  if (navigationVersion !== latestNavigationVersion) return false
  // Reject ambiguous shipping links before the store can apply a previous or first-listed factory.
  const shippingDestination = to.params.department === 'shipping' || to.name === 'shipping-management'
  if (shippingDestination && to.query.factory !== undefined
    && (typeof to.query.factory !== 'string' || !isFactoryContextId(to.query.factory))) {
    return { path: '/', query: { factory: 'group' }, replace: true }
  }
  // QC's same-origin frame owns drafts. Check before the global factory context
  // changes, including query-only navigation and leaving the full-page host.
  if (from.meta.qcFactoryWorkspace && to.fullPath !== from.fullPath
      && to.meta.requiresAuth !== false && to.name !== 'forbidden'
      && !canChangeFactory()) return false
  routeLoadingStartedAt = window.performance.now()
  const appStore = useAppStore()
  appStore.startRouteLoading()

  const factoryQuery = factoryQueryForRoute(to)
  appStore.pinBusinessFactoryContext(to.path.startsWith('/modules/'))
  appStore.setRequestedFactoryContext(factoryQuery.factory)

  const authStore = useAuthStore()
  if (to.name === 'login') {
    if (to.query.logged_out === '1') {
      return true
    }

    if (authStore.isAuthenticated || await authStore.ensureSession()) {
      if (navigationVersion !== latestNavigationVersion) return false
      syncAuthenticatedFactoryContextForRoute(authStore, factoryQuery)
      if (authStore.currentUser?.force_password_change) {
        const redirect = applyDefaultLanding(resolvePostLoginRedirect(router, to.query.redirect), authStore)
        return {
          name: 'change-password',
          query: redirect === '/' ? {} : { redirect },
          replace: true,
        }
      }
      return postLoginRedirectLocation(applyDefaultLanding(resolvePostLoginRedirect(router, to.query.redirect), authStore))
    }

    return true
  }

  const requiresAuth = to.meta.requiresAuth !== false
  if (requiresAuth) {
    const hasSession = await authStore.ensureSession()
    // An older /auth/me may finish after a newer login/navigation has already won.
    if (navigationVersion !== latestNavigationVersion) return false
    if (!hasSession) {
      return {
        name: 'login',
        query: { redirect: to.fullPath },
        replace: true,
      }
    }
  }

  syncAuthenticatedFactoryContextForRoute(authStore, factoryQuery)

  if (authStore.currentUser?.force_password_change) {
    if (to.name === 'change-password') return true
    const redirect = resolvePostLoginRedirect(router, to.fullPath)
    return {
      name: 'change-password',
      query: redirect === '/' ? {} : { redirect },
      replace: true,
    }
  }

  if (to.name === 'change-password') {
    return postLoginRedirectLocation(applyDefaultLanding(resolvePostLoginRedirect(router, to.query.redirect), authStore))
  }

  if (shippingDestination) {
    const factory = appStore.activeFactoryId
    if (to.params.department === 'shipping' && !canOpenShipping(factory, authStore)) {
      return { path: '/', query: { factory }, replace: true }
    }
    if (to.query.factory === undefined) return { path: to.path, query: { ...to.query, factory }, hash: to.hash, replace: true }
  }

  if (to.name === 'people-directory' || to.name === 'my-space') {
    if (!authStore.currentUser?.internal_member) return { name: 'forbidden', replace: true }
  } else if (collaborationRoutes.has(String(to.name))) {
    if (!messagingEnabled) return { name: authStore.currentUser?.internal_member ? 'people-directory' : 'forbidden', replace: true }
    try {
      const capability = await messagingCapabilities()
      if (navigationVersion !== latestNavigationVersion) return false
      if (!capability.eligible || !capability.enabled) return { name: authStore.currentUser?.internal_member ? 'people-directory' : 'forbidden', replace: true }
    } catch { return { name: 'forbidden', replace: true } }
  }

  if (to.name === 'module-detail') {
    const department = String(to.params.department ?? '')
    const moduleId = String(to.params.module ?? '')

    if (!isModuleDepartmentId(department)) {
      return { path: '/modules/engineering', replace: true }
    }

    const module = getDepartmentModule(department, moduleId)
    if (!module || module.detailPage === false) {
      return { path: `/modules/${department}`, query: to.query, replace: true }
    }
  }

  const permissions = Array.isArray(to.meta.permissions) ? to.meta.permissions as string[] : []
  if (
    shouldEnforcePagePermissions(to.meta)
    && permissions.length
    && !hasRoutePermissions(to.meta, permissions, (codes, factory, department) => authStore.canAny(codes, factory, department), appStore.activeFactoryId)
  ) {
    return {
      name: 'forbidden',
      replace: true,
    }
  }

  return true
})

router.afterEach((to, _from, failure) => {
  finishRouteLoading(loadingVersions.get(to))
  if (failure) return
  if (to.meta.requiresAuth === false) {
    browserBackExitGuard.unlock()
  } else {
    browserBackExitGuard.lock(to.fullPath)
    refreshAuthorizationSnapshot()
  }

  const routeTitle = typeof to.meta.title === 'string' ? to.meta.title : 'Workspace'
  const department = String(to.params.department ?? '')
  const moduleId = String(to.params.module ?? '')

  const title = isModuleDepartmentId(department) && moduleId
    ? getDepartmentModule(department, moduleId)?.title ?? routeTitle
    : routeTitle

  setPageTitle(`${title} | Royal Regent Nexus`)
})

router.onError((_error, to) => {
  finishRouteLoading(loadingVersions.get(to))
})

export const cuttingResourceRecovery = installCuttingResourceRecovery(router)

if (import.meta.hot) import.meta.hot.dispose(() => {
  cuttingResourceRecovery.dispose()
  routeMotionNavigation.dispose()
  window.removeEventListener('focus', refreshAuthorizationSnapshot)
  if (routeLoadingTimer) window.clearTimeout(routeLoadingTimer)
})
