import { ref } from 'vue'
import type { ShippingMailLine } from '@/api/shippingMail'

export type PackingImportTarget = 'cabinet' | 'w217' | 'truck'

const pending = ref<{
  factoryId: string
  target: PackingImportTarget
  lines: ShippingMailLine[]
} | null>(null)
export const packingImportVersion = ref(0)

export function queuePackingLines(factoryId: string, lines: ShippingMailLine[], target: PackingImportTarget) {
  pending.value = { factoryId, target, lines: lines.map(line => ({ ...line })) }
  packingImportVersion.value += 1
}

export function takePackingLines(factoryId: string, target: PackingImportTarget) {
  const entry = pending.value
  if (!entry || entry.factoryId !== factoryId || entry.target !== target) return []
  pending.value = null
  return entry.lines
}

export function clearPackingLines() {
  pending.value = null
}
