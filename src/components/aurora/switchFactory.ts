import { useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { canChangeFactory } from '@/lib/factoryChangeGuard'
import type { FactoryContextId } from '@/data/enterpriseMock'
import { useWorkCenterStore } from '@/stores/workCenter'
import { navigationScope } from './scope'

let selection = 0
export function useFactorySwitch() {
  const appStore = useAppStore(),
    route = useRoute(),
    router = useRouter()
  let pendingWorkSelection: number | undefined
  return function selectFactory(factoryId: FactoryContextId) {
    const scope = navigationScope(route)
    const workCenter = scope === 'work-center'
    const queryFactory = workCenter && factoryId === 'group' ? undefined : factoryId
    if (appStore.activeFactoryId === factoryId && (scope === 'collaboration' || (
      route.query.factory === queryFactory && (!workCenter || pendingWorkSelection === undefined)
    ))) return
    if (!canChangeFactory()) return
    if (scope === 'collaboration') {
      appStore.setRequestedFactoryContext(undefined)
      appStore.setActiveFactory(factoryId)
      return
    }

    const previous = appStore.activeFactoryId,
      path = route.fullPath,
      version = ++selection
    const replacesPendingSelection = workCenter && pendingWorkSelection !== undefined
    const query: LocationQueryRaw = { ...route.query, factory: queryFactory }
    if (route.name === 'supplier-quality' && route.query.factory !== queryFactory) {
      // Supplier and arrival IDs are local to one factory archive.
      delete query.supplier
      delete query.record
    }
    if (workCenter) {
      pendingWorkSelection = version
      const entryId = query.entry
      if (factoryId !== 'group' && entryId !== undefined) {
        const center = useWorkCenterStore()
        const entry = center.selected?.id === entryId
          ? center.selected
          : center.snapshot?.items.find(item => item.id === entryId)
        if (entry?.source_factory?.id !== factoryId && entry?.execution_factory?.id !== factoryId) query.entry = undefined
      }
      query.cursor = undefined
    }
    const changesQuery = route.query.factory !== queryFactory || (workCenter && (
      route.query.cursor !== undefined || query.entry !== route.query.entry
    ))
    // The router confirms URL changes. A work-center selection can also change only the capsule.
    const restore = () => {
      if (changesQuery && selection === version && route.fullPath === path && appStore.activeFactoryId === factoryId) {
        appStore.setActiveFactory(previous)
        appStore.setRequestedFactoryContext(route.query.factory)
      }
    }
    void router
      .replace({ path: route.path, query, hash: route.hash, force: replacesPendingSelection && !changesQuery })
      .then((failure) => {
        if (failure && changesQuery) restore()
        else if (workCenter && selection === version && route.name === 'notification-center') appStore.setActiveFactory(factoryId)
      }, restore)
      .finally(() => {
        if (pendingWorkSelection === version) pendingWorkSelection = undefined
      })
  }
}
