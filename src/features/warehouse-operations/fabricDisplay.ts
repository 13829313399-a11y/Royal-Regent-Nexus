import { unassignedCustomer } from '@/api/fabricCustomerInventory'

export function fabricCustomerLabel(name: string | null | undefined): string {
  return name?.trim() || unassignedCustomer
}

export function fabricQuantity(value: string | number | null | undefined): string {
  return String(value ?? '').replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1')
}
