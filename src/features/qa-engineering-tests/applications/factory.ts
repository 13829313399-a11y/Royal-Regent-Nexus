import type { AuthMeResponse } from '@/api/auth'
import type { FactoryContextId, ProductionFactoryContextId } from '@/data/enterpriseMock'

export interface ApplicationScope {
  factoryId: ProductionFactoryContextId
  userId: string
}

// A missing factory identifies the original Huaxing template and its local records.
const factoryNames = {
  'huakang-a': ['华康A', 'HUAKANG A'],
  'huakang-b': ['华康B', 'HUAKANG B'],
  'huakang-c': ['华康C', 'HUAKANG C'],
  'huakang-d': ['华康D', 'HUAKANG D'],
  huadeng: ['华登', 'HUADENG'],
  huaxing: null,
} as const satisfies Record<ProductionFactoryContextId, readonly [string, string] | null>

export function isApplicationFactory(id: unknown): id is ProductionFactoryContextId {
  return typeof id === 'string' && Object.hasOwn(factoryNames, id)
}

export function applicationHeading(factoryId: ProductionFactoryContextId = 'huaxing') {
  const names = factoryNames[factoryId]
  return names ? names[0] + '玩具制品（河源）有限公司\n' + names[1] + ' TOYS' : undefined
}

// Local QA applications use the current session's factory/department bindings.
// A group context, a URL or cross-factory read access alone cannot enable editing.
export function applicationScopeFor(user: AuthMeResponse | null, factoryId: FactoryContextId): ApplicationScope | undefined {
  if (!user?.id || user.force_password_change || !isApplicationFactory(factoryId)) return
  const denied = user.effective_access?.some(access =>
    (access.factory_id === factoryId || access.factory_id === '*')
    && (access.department === 'qa' || access.department === '*')
    && (access.permission_code === '*' || access.permission_code.startsWith('qa_test:'))
    && (!access.allowed || access.effect === 'deny'))
  if (denied) return
  const permitted = user.grants?.some(grant => {
    if (!grant.role_id || (grant.factory_ceiling && !grant.factory_ceiling.includes(factoryId))) return false
    const admin = (grant.role_code === 'admin' || grant.role_id === 'admin') && grant.department === 'system'
    const generalManager = grant.unrestricted_department && grant.role_id === 'position_general_manager'
    if (!admin && !generalManager && grant.department !== '*' && grant.department !== 'qa') return false
    if (grant.factory_id === factoryId) return true
    // A system position's wildcard is not a home factory. Only its operate mode
    // grants cross-factory writes. Legacy bindings use their explicit factory.
    if (grant.unrestricted_department) return grant.scope_mode === 'cross_factory_operate'
    return grant.factory_id === '*' && grant.scope_mode !== 'cross_factory_read'
  })
  if (permitted) return { factoryId, userId: user.id }
}
