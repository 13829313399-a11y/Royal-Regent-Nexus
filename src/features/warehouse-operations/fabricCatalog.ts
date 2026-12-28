import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { subcontractApi, type SubOrder } from '@/api/fabricSubcontract'
import { directoryApi } from '@/api/directory'
import { fabricMasterApi, type MasterRecord } from '@/api/fabricMaster'
import { fabricCustomerInventoryApi } from '@/api/fabricCustomerInventory'
import { warehouseOperationsApi, type WarehouseDocument } from '@/api/warehouseOperations'

import { reasonApi } from '@/api/fabricReasons'

export function useReasonNames(page: () => string) {
  const source = useOptions('fabric-reason-choices', async () => [await reasonApi.choices()], () => !!page())
  const names = computed(() => source.items.value[0]?.[page()] ?? [])
  return { names, failed: source.failed, reload: source.reload }
}

export function uniqueNames(values: (string | undefined)[]) {
  return [...new Set(values.map(x => x?.trim() || '').filter(Boolean))]
}

export function requestNames(rows: WarehouseDocument[] = []) {
  return uniqueNames(rows.filter(r => !r.reversed && r.kind === 'REQUEST').map(r => r.data.counterparty))
}

export async function departments() {
  const { organizations } = await directoryApi.getCatalog()
  return organizations.filter(org => org.factory_id === 'huakang-c' || (!org.factory_id && org.id === 'huakang-c'))
    .flatMap(org => org.departments.map(d => ({ id: org.id + '/' + d.id, name: d.name })))
}

export const materials = async () => (await fabricMasterApi.list('MATERIAL', '', 'ACTIVE')).items
  .filter(item => item.status === 'ACTIVE' && item.data.unit && item.data.category)
export const suppliers = async () => (await fabricMasterApi.list('SUPPLIER', '', 'ACTIVE')).items
  .filter(item => item.status === 'ACTIVE').map(item => item.name)
export const customerHistory = () => fabricCustomerInventoryApi.suggestions('')
export function departmentLinks(orders: SubOrder[]) {
  return orders.flatMap(order => order.events.filter(e => e.kind === 'ISSUE' && !e.voided && !!e.recipient && !!e.destination)
    .map(e => ({ department: e.recipient!, destination: e.destination! })))
}
export const pastLinks = async () => departmentLinks((await subcontractApi.workspace()).orders)
export const recentRecipients = async () => requestNames((await warehouseOperationsApi.workspace('fabric')).documents)

// Only share concurrent reads. A new form must see newly enabled and disabled options.
const pending = new Map<string, Promise<unknown>>()
export function useOptions<T>(key: string, load: () => Promise<T[]>, enabled: () => boolean = () => true, query: () => string = () => '') {
  const auth = getActivePinia() ? useAuthStore() : undefined
  // Requests are scoped to the signed-in account and its current permissions.
  const items = shallowRef<T[]>([])
  const failed = shallowRef(false)
  const loading = shallowRef(false)
  let version = 0
  async function reload() {
    const current = ++version
    items.value = []
    failed.value = false
    loading.value = false
    if (!enabled()) return
    const id = [auth?.currentUser?.id, auth?.authorizationVersion, key, query()].join(':')
    loading.value = true
    try {
      let read = pending.get(id) as Promise<T[]> | undefined
      if (!read) {
        read = Promise.resolve().then(load).finally(() => pending.delete(id))
        pending.set(id, read)
      }
      const data = await read
      if (current === version) items.value = data
    } catch { if (current === version) failed.value = true }
    finally { if (current === version) loading.value = false }
  }
  watch([enabled, () => auth?.currentUser?.id, () => auth?.authorizationVersion], reload, { immediate: true, flush: 'sync' })
  onBeforeUnmount(() => { version++ })
  return { items, failed, loading, reload }
}

export function useRecipients(enabled: () => boolean, known?: () => WarehouseDocument[]) {
  const { items: orgs } = useOptions('departments', departments, enabled)
  const { items: recent } = useOptions('requests', recentRecipients, () => enabled() && !known)
  const units = computed(() => uniqueNames(orgs.value.map(d => d.name)))
  const people = computed(() => uniqueNames([...(known ? requestNames(known()) : recent.value), ...units.value]))
  return { units, people }
}

export function materialFields(item: MasterRecord) {
  return { material_code: item.code, material_name: item.name, material_category: item.data.category, unit: item.data.unit }
}
