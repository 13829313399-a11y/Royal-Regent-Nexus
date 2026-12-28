import type { RouteLocationGeneric, RouteLocationNormalized, RouteRecordRaw } from 'vue-router'
import { SEMI_MOVEMENT_KIND_BY_VIEW, fabricWarehouseRouteNames, WAREHOUSES, WAREHOUSE_HOME, isWarehouseFactory, warehousePath } from './navigation'

export function redirectSemiView(section: string, to: RouteLocationGeneric) {
  const view = typeof to.query.view === 'string' ? to.query.view : ''
  const base = `${WAREHOUSE_HOME}/semi-finished-warehouse`
  const common = { ...to.query }
  if (section === 'orders') {
    if (['tasks', 'purchases', 'outsourcing'].includes(view)) {
      return { path: `${base}/receipts`, query: { ...common, view: 'processing', processing_lane: common.processing_lane ?? 'tasks' }, hash: to.hash }
    }
    return { path: `${base}/receipts`, query: { ...common, view: 'pending',
      receipt_progress: common.receipt_progress ?? (view === 'progress' ? 'all' : undefined) }, hash: to.hash }
  }
  if (section === 'inventory' && view === 'processing') {
    return { path: `${base}/receipts`, query: { ...common, view: 'processing' }, hash: to.hash }
  }
  if (section === 'receipts' && view === 'processing-returns') {
    return { path: `${base}/receipts`, query: { ...common, view: 'processing', processing_lane: common.processing_lane ?? 'returns' }, hash: to.hash }
  }
  if (section === 'inventory' && Object.hasOwn(SEMI_MOVEMENT_KIND_BY_VIEW, view)) {
    return { path: `${base}/inventory`, query: { ...common, view: 'movements', kind: SEMI_MOVEMENT_KIND_BY_VIEW[view] }, hash: to.hash }
  }
}

export function guardWarehouseFactory(to: RouteLocationNormalized) {
  return isWarehouseFactory(to.query.factory) ? true : {
    path: WAREHOUSE_HOME,
    query: { factory: typeof to.query.factory === 'string' ? to.query.factory : 'group' },
    replace: true,
  }
}

export const warehouseOperationsRoutes: RouteRecordRaw[] = WAREHOUSES.map(warehouse => ({
  path: `${WAREHOUSE_HOME}/${warehouse.id}`,
  component: () => import('./WarehouseShell.vue'),
  props: { warehouse },
  beforeEnter: guardWarehouseFactory,
  meta: { requiresAuth: true, fullPage: true, title: warehouse.title },
  children: [
    { path: '', redirect: to => ({ path: warehousePath(warehouse), query: to.query }) },
    ...(warehouse.id === 'fabric-warehouse' ? [{
      path: 'orders',
      redirect: (to: RouteLocationGeneric) => ({
        path: warehousePath(warehouse, 'receipts'),
        query: {
          ...to.query,
          view: to.query.view === 'purchases' || to.query.view === 'purchase-history' ? 'import-review' : 'pending',
          source: to.query.view === 'purchases' ? 'all' : to.query.view === 'purchase-history' ? 'returned' : undefined,
        },
      }),
    }] : [{ path: 'orders', redirect: (to: RouteLocationGeneric) => redirectSemiView('orders', to)! }]),
    ...warehouse.sections.map(section => ({
      path: section.path,
      name: warehouse.id === 'fabric-warehouse' ? fabricWarehouseRouteNames[section.path] : undefined,
      component: () => import('./WarehousePage.vue'),
      props: { warehouse, section },
      beforeEnter: warehouse.id === 'semi-finished-warehouse' ? (to: RouteLocationNormalized) => redirectSemiView(section.path, to) ?? true : undefined,
      meta: { requiresAuth: true, fullPage: true, title: `${warehouse.title} · ${section.title}` },
    })),
  ],
}))
