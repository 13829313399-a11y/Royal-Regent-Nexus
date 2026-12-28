import { unassignedCustomer } from '@/api/fabricCustomerInventory'

export function fabricCustomerLabel(name: string | null | undefined): string {
  return name?.trim() || unassignedCustomer
}

export function fabricQuantity(value: string | number | null | undefined): string {
  return String(value ?? '').replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1')
}

const internalReference = /^(?:(?:CUT-)?(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})|FB-[0-9a-f]{20}|FM-[0-9a-f]{32})$/i

export function isFabricInternalReference(value: string | null | undefined): boolean {
  return internalReference.test(value ?? '')
}

export function fabricReference(value: string | null | undefined, label = ''): string {
  return value && isFabricInternalReference(value)
    ? [/^CUT-/i.test(value) ? '裁床领料' : label, '尾号 ' + value.slice(-6)].filter(Boolean).join(' · ')
    : value || label
}
