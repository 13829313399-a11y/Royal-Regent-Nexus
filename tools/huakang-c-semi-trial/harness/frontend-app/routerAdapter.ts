import type { Router } from 'vue-router'
import type { useAuthStore } from '@/stores/auth'
export async function refreshAndRevalidateAuthorization(auth: ReturnType<typeof useAuthStore>, router: Router) {
  await auth.refreshSession()
  const route = router.currentRoute.value
  if (!auth.isAuthenticated && route.meta.requiresAuth) await router.replace({name:'login',query:{redirect:route.fullPath}})
  // Warehouse route data authorization remains actual server and warehouse guards.
}
