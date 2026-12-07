import { computed, inject, ref, type InjectionKey, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded } from 'vue-router'
import { getHomeExperienceScope } from '@/lib/portalRouteScope'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'

// Tools shares the navigation, without changing home-to-module transitions or detail routes.
export function navigationScope(route: Pick<RouteLocationNormalizedLoaded, 'name' | 'params'>) {
  return route.name === 'shared-tool-center' ? 'tools' : getHomeExperienceScope(route)
}
export const auroraKey: InjectionKey<Ref<boolean>> = Symbol('aurora-navigation')
export const useAuroraNavigation = () => inject(auroraKey, ref(false))
export const commandKey: InjectionKey<(trigger: HTMLElement) => void> = Symbol('home-command')
export const useCommand = () => inject(commandKey, () => {})
export function useIdentityScope() {
  const auth = useAuthStore(),
    app = useAppStore()
  return computed(() =>
    JSON.stringify([
      auth.currentUser?.id,
      auth.authorizationVersion,
      auth.authzMode,
      auth.currentUser?.identity?.effective_context_key,
      auth.currentUser?.identity?.employment_epoch,
      app.activeFactoryId,
    ]),
  )
}
