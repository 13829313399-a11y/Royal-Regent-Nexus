import { computed, inject, ref, type InjectionKey, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded } from 'vue-router'
import { getHomeExperienceScope } from '@/lib/portalRouteScope'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'

export type NavigationScope = 'dashboard' | 'department' | 'tools' | 'work-center' | 'collaboration'

// Shared navigation is independent of the home entrance experience.
export function navigationScope(
  route: Pick<RouteLocationNormalizedLoaded, 'name' | 'params'> & Partial<Pick<RouteLocationNormalizedLoaded, 'meta'>>,
): NavigationScope | null {
  if (route.meta?.fullPage) return null
  switch (route.name) {
    case 'shared-tool-center': return 'tools'
    case 'notification-center': return 'work-center'
    case 'messages':
    case 'people-directory':
    case 'my-space': return 'collaboration'
    default: return getHomeExperienceScope(route)
  }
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
