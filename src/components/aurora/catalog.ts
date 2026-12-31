import { computed, type Component } from 'vue'
import { useRoute, useRouter, type Router, type RouteLocationRaw } from 'vue-router'
import { Blocks, ClipboardCheck, Inbox } from '@lucide/vue'
import {
  departments,
  getDepartmentModule,
  isModuleDepartmentId,
  type EnterpriseModule,
  type ModuleDepartmentId,
} from '@/data/enterpriseMock'
import { homePrismPresentation } from '@/components/portal/homePrismPresentation'
import { useVisibleModules } from '@/composables/useVisibleModules'
import { canOpenShipping } from '@/data/shippingFactories'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { hasRoutePermissions, shouldEnforcePagePermissions } from '@/config/pageAccessPolicy'
import { getHomeExperienceScope } from '@/lib/portalRouteScope'

export const offices = departments.flatMap((d) => (isModuleDepartmentId(d.id) ? [{ ...d, id: d.id }] : []))
export interface Launch {
  id: string
  key: string
  title: string
  icon: Component
  department?: ModuleDepartmentId
  note: string
  keywords?: string[]
  to: string
  kind: 'department' | 'module' | 'service'
}

export function entryNote(module: EnterpriseModule, department?: string) {
  if (module.id === 'carton-mark-check' && department === 'pmc-warehouse')
    return module.owner === '供应商协同' ? '本供应商订单 · 印刷资料核对' : '纸箱采购 · 客人原件与排版核对'
  if (module.id === 'inspection-operations' && department === 'qa') return '质量部协同 · 验货审核与报表'
  if (module.id === 'inspection-operations') return '业务部协同 · 客排期暂未接通'
  if (module.id === 'supplier-quality') return 'IQC · 查看来料评分与供应商档案'
  if (module.id === 'carton-mark-check') return '按纸箱部确认的 PDF 核对现场箱唛照片'
  return module.owner
}

const aliases: Record<string, string> = {
  engineering: 'gongcheng gc',
  'pmc-warehouse': 'cangguan cg cangku ck',
  shipping: 'chuanwu cw cwb',
  'shipping-management': 'chuanwu cw cwgl dingcang tidan 订舱 提单 柜单 车单',
  production: 'shengchan sc',
  qa: 'pinzhi',
  qc: 'yanhuo yh zhijian zj',
  'sales-business': 'yewu yw',
  accounting: 'kuaiji kj caiwu cw',
  'injection-scheduling': 'zhusu zs zhusupaichan zspc paichan pc',
  'inspection-operations': 'yanhuo yh yanhuogongzuotai',
  'carton-mark-check': 'xiangma xm xiangmaheyan xmhy',
  'three-d-printing': '3ddayin dy',
  'uv-printing': 'uvdayin',
  cutting: 'caichuang cc',
  'spray-production': 'penyou py',
  'production-plan': 'shengchanjihua scjh',
  'bom-process': 'gongchengbom',
  'molding-sample': 'biban bb',
  'molding-sample-production-task': 'bibanrenwu bbrw',
  'carton-procurement': 'zhixiangcaigou zxcg',
  tools: 'gongju gj',
  workbench: 'shenpi sp gongzuotai gzt',
  notifications: '事项 待办 通知 daiban db shixiang sx tongzhi tz',
}
const normalize = (s: string) =>
  s
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\s·/_-]+/g, '')
export function searchLaunch(items: Launch[], query: string) {
  const q = normalize(query)
  if (!q) return items
  return items
    .map((item) => {
      const title = normalize(item.title)
      const rank =
        title === q
          ? 0
          : title.startsWith(q)
            ? 1
            : title.includes(q)
              ? 2
              : [item.id, ...(aliases[item.id] ?? '').split(' ')].some((s) => normalize(s).startsWith(q))
                ? 3
                : normalize(item.note + item.title).includes(q)
                  ? 4
                  : item.keywords?.some((word) => normalize(word).includes(q))
                    ? 5
                    : 6
      return { item, rank }
    })
    .filter((r) => r.rank < 6)
    .sort((a, b) => a.rank - b.rank)
    .map((r) => r.item)
}

// Only narrow the existing visible catalog. The router and the destination still own access checks.
export function allowedTarget(
  router: Router,
  auth: ReturnType<typeof useAuthStore>,
  factory: string,
  path?: string,
) {
  if (!path || !/^\/(?![\/\\])/.test(path)) return false
  let target = router.resolve(path)
  for (let redirects = 0; ; redirects++) {
    const record = target.matched.at(-1)
    if (
      !record ||
      record.path.includes(':pathMatch') ||
      (target.query.factory !== undefined && target.query.factory !== factory)
    )
      return false
    if (!record.redirect) {
      // Vue Router can render an unnamed workspace after following its default child redirect.
      if (!record.components?.default) return false
      break
    }
    if (redirects >= 6) return false
    const raw =
      typeof record.redirect === 'function'
        ? record.redirect(target, router.currentRoute.value)
        : record.redirect
    const next: RouteLocationRaw =
      typeof raw === 'string' ? { path: raw, query: target.query } : { query: target.query, ...raw }
    target = router.resolve(next)
  }
  if (['forbidden', 'login', 'dashboard'].includes(String(target.name))) return false
  if (target.name === 'module-detail') {
    const dept = String(target.params.department)
    if (!isModuleDepartmentId(dept)) return false
    const module = getDepartmentModule(dept, String(target.params.module))
    if (!module || module.detailPage === false) return false
  }
  const meta = target.meta
  if (typeof meta.permissionFactoryId === 'string' && meta.permissionFactoryId !== factory) return false
  const permissions = Array.isArray(meta.permissions) ? (meta.permissions as string[]) : []
  return (
    !shouldEnforcePagePermissions(meta) ||
    !permissions.length ||
    hasRoutePermissions(meta, permissions, (codes, f, d) => auth.canAny(codes, f, d), factory)
  )
}

export function useCheckedModules() {
  const app = useAppStore(),
    auth = useAuthStore(),
    route = useRoute(),
    router = useRouter()
  const selected = computed(
    () => app.activeFactoryId !== 'group' && route.query.factory === app.activeFactoryId,
  )
  function check(modules: EnterpriseModule[]) {
    if (!selected.value) return []
    return modules.map((m) => {
      const route = allowedTarget(router, auth, app.activeFactoryId, m.route) ? m.route : undefined
      const href =
        m.href && (/^https:\/\//i.test(m.href) || allowedTarget(router, auth, app.activeFactoryId, m.href))
          ? m.href
          : undefined
      return route === m.route && href === m.href ? m : { ...m, route, href }
    })
  }
  return { selected, check }
}

export function useCatalog() {
  const route = useRoute(),
    router = useRouter(),
    app = useAppStore(),
    auth = useAuthStore()
  const { selected, check } = useCheckedModules()
  const catalogs = offices.map((d) => ({ d, modules: useVisibleModules(d.id) }))
  const directories = computed<Launch[]>(() =>
    offices.filter(d => d.id !== 'shipping' || canOpenShipping(app.activeFactoryId, auth)).map((d) => ({
      id: d.id,
      key: 'department:' + d.id,
      title: d.name,
      department: d.id,
      icon: homePrismPresentation[d.id].icon,
      note: app.activeFactoryId !== 'group' ? app.activeFactory.shortName + ' · 部门门户' : '进入后选厂',
      to: router.resolve({
        path: '/modules/' + d.id,
        query:
          getHomeExperienceScope(route)
            ? { ...route.query, factory: app.activeFactoryId }
            : { factory: app.activeFactoryId },
      }).fullPath,
      kind: 'department',
    })),
  )
  const modules = computed<Launch[]>(() =>
    selected.value
      ? catalogs.flatMap(({ d, modules }) =>
          check(modules.value).flatMap((m) => {
            // Generic detail pages describe plans and examples. Keep those in the department catalog.
            const to = [m.route, m.href].find(
              (path) =>
                path && (path.startsWith('https://') || router.resolve(path).name !== 'module-detail'),
            )
            return to
              ? [
                  {
                    id: m.id,
                    key: d.id + ':' + m.id,
                    title: m.title,
                    icon: m.icon,
                    to,
                    department: d.id,
                    note: d.name + ' · ' + app.activeFactory.shortName,
                    // 仅对已有可用目标补充关键词，保留由目录和路由决定的可见范围。
                    keywords: [
                      m.summary,
                      m.owner,
                      entryNote(m, d.id),
                      ...m.children.map((child) => child.label),
                    ],
                    kind: 'module' as const,
                  },
                ]
              : []
          }),
        )
      : [],
  )
  const services = computed<Launch[]>(() =>
    [
      {
        id: 'tools',
        title: '公共工具栏',
        icon: Blocks,
        to: router.resolve({ path: '/tools', query: { factory: app.activeFactoryId } }).fullPath,
      },
      { id: 'workbench', title: '跨厂区审批', icon: ClipboardCheck, to: '/workbench' },
      ...(import.meta.env.VITE_WORK_CENTER_ENABLED !== 'false'
        ? [{ id: 'notifications', title: '事项工作台', icon: Inbox, to: '/notifications' }]
        : []),
    ]
      .filter((item) => allowedTarget(router, auth, app.activeFactoryId, item.to))
      .map((item) => ({ ...item, key: 'service:' + item.id, kind: 'service', note: '工作与工具' })),
  )
  return {
    selected,
    directories,
    modules,
    services,
    all: computed(() => [...modules.value, ...directories.value, ...services.value]),
  }
}
