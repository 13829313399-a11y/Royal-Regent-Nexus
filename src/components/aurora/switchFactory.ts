import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { canChangeFactory } from '@/lib/factoryChangeGuard'
import type { FactoryContextId } from '@/data/enterpriseMock'

let selection = 0
export function useFactorySwitch() {
  const appStore = useAppStore(),
    route = useRoute(),
    router = useRouter()
  return function selectFactory(factoryId: FactoryContextId) {
    if (route.query.factory === factoryId && appStore.activeFactoryId === factoryId) return
    if (!canChangeFactory()) return
    const previous = appStore.activeFactoryId,
      path = route.fullPath,
      version = ++selection
    // Let the existing router guard own the confirmed context. Undo a rejected selection only on the original page.
    const restore = () => {
      if (selection === version && route.fullPath === path && appStore.activeFactoryId === factoryId) {
        appStore.setActiveFactory(previous)
        appStore.setRequestedFactoryContext(route.query.factory)
      }
    }
    void router
      .replace({ path: route.path, query: { ...route.query, factory: factoryId }, hash: route.hash })
      .then((failure) => {
        if (failure) restore()
      }, restore)
  }
}
