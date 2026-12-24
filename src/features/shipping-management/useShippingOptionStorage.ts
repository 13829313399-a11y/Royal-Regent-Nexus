import { getActivePinia } from 'pinia'
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'

export type ShippingOptionKind =
  | 'tradingHouse' | 'brand' | 'clerk' | 'shipper' | 'consignee' | 'recipient' | 'preparer'
  | 'factoryCarrier' | 'factoryCustomer' | 'carrier' | 'warehouseManager' | 'consolidation'
  | 'containerNo' | 'loadingNote' | 'destinationCountry' | 'originPort' | 'originPortDetail' | 'sharedTruck' | 'warehouseAddress'

export type SavedOptions = { added: string[]; hidden: string[] }

function isNameList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string')
}

export function useShippingOptionStorage(factoryId: () => string, kind: () => ShippingOptionKind) {
  const pinia = getActivePinia()
  const auth = pinia ? useAuthStore(pinia) : undefined
  const storageKey = computed(() => `shipping-options:${factoryId()}:${auth?.currentUser?.id ?? 'preview'}:${kind()}`)

  function readSaved(): SavedOptions {
    const data: unknown = JSON.parse(window.localStorage.getItem(storageKey.value) ?? '[]')
    // Earlier versions stored only an array of added names.
    if (isNameList(data)) return { added: data, hidden: [] }
    if (data && typeof data === 'object' && 'added' in data && 'hidden' in data
      && isNameList(data.added) && isNameList(data.hidden)) {
      return { added: data.added, hidden: data.hidden }
    }
    throw new Error('选项格式无效')
  }

  function writeSaved(next: SavedOptions) {
    window.localStorage.setItem(storageKey.value, JSON.stringify(next))
  }

  return { storageKey, readSaved, writeSaved }
}
