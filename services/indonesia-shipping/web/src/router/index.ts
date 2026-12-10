import { createRouter, createWebHistory, type RouterHistory } from 'vue-router'
import { nexusBase, publicBase } from '../deployment'
import { moduleForPath, PERMISSION_MODULES } from '../auth/permissions'
import type { ShippingAuth } from '../auth/useAuth'
import { confirmNavigation } from '../auth/navigationState'
import { workspaceMenu } from '../layouts/workspaceMenu'
import AppLayout from '../layouts/AppLayout.vue'
import AccessNotice from '../pages/AccessNotice.vue'
import LoginPage from '../pages/LoginPage.vue'

const directories: Record<string, () => Promise<{ default: import('vue').Component }>> = {
  '/shipments': () => import('../pages/ShipmentsPage.vue'),
  '/schedules': () => import('../pages/SchedulesPage.vue'),
  '/purchase': () => import('../pages/PurchasePage.vue'),
  '/molding-pos': () => import('../pages/MoldingPosPage.vue'),
  '/material-alerts': () => import('../pages/MaterialAlertsPage.vue'),
  '/outbound': () => import('../pages/OutboundPage.vue'),
  '/customers': () => import('../pages/CustomersPage.vue'),
  '/products': () => import('../pages/ProductsPage.vue'),
  '/tool-materials': () => import('../pages/ToolMaterialsPage.vue'),
  '/supplier-summary': () => import('../pages/SupplierSummaryPage.vue'),
  '/quotes': () => import('../pages/QuotesPage.vue'),
  '/dictionaries': () => import('../pages/DictionariesPage.vue'),
}
export const businessRoutes = workspaceMenu(() => true).flatMap((group) =>
  group.children.map((item) => ({
    path: item.path,
    name: item.path.slice(1),
    component: directories[item.path],
    meta: {
      title: item.name,
      group: group.name,
      module: moduleForPath(item.path)!.key,
      stage: group.key === 'basic-data' ? 2 : item.path === '/shipments' ? 4 : 3,
    },
  })),
)
export function homeRedirect(auth: ShippingAuth) {
  return PERMISSION_MODULES.find((m) => auth.canAccess(m.key))?.path || '/access'
}
export function createShippingRouter(auth: ShippingAuth, history?: RouterHistory) {
  const base = publicBase(import.meta.env.BASE_URL)
  const router = createRouter({
    history: history ?? createWebHistory(base === '.' ? '/' : base || '/'),
    routes: [
      { path: '/login', name: 'login', component: LoginPage },
      { path: '/access', name: 'access', component: AccessNotice },
      {
        path: '/',
        component: AppLayout,
        children: [
          { path: '', name: 'HomeRedirect', component: AccessNotice },
          ...businessRoutes,
          { path: 'users', redirect: '/' },
          { path: 'db-admin', redirect: '/' },
        ],
      },
      { path: '/:pathMatch(.*)*', redirect: '/' },
    ],
  })
  router.beforeEach(async (to, from) => {
    await auth.initialize()
    if (!auth.session.value) {
      if (nexusBase()) return to.name === 'access' || { name: 'access', replace: true }
      return (
        to.name === 'login' || {
          name: 'login',
          query: businessRoutes.some((r) => r.path === to.path) ? { from: to.path } : {},
          replace: true,
        }
      )
    }
    if (nexusBase() && from.matched.length && to.path !== from.path && !(await confirmNavigation())) return false
    if (to.name === 'login' || to.name === 'HomeRedirect') return { path: homeRedirect(auth), replace: true }
    const module = moduleForPath(to.path)
    if (module && !auth.canAccess(module.key)) return { path: homeRedirect(auth), replace: true }
    return true
  })
  return router
}
