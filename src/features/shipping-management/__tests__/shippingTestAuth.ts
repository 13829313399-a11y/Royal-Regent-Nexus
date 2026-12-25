import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { SHIPPING_FACTORY_IDS } from '../contracts'

export function shippingTestAuth(
  factoryScopes: string[] = [...SHIPPING_FACTORY_IDS],
  permissions = ['shipping:read', 'shipping:import', 'shipping:confirm', 'shipping:write'],
) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore(pinia).$patch({ permissions, factoryScopes })
  return pinia
}
