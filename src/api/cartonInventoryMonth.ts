import { http } from '@/lib/http'
import type { CartonClosingUnitQuantities } from './cartonProcurement'

export interface InventoryMonthRow {
  customer_code: string
  customer_name: string
  currency: string
  quantities_by_unit: CartonClosingUnitQuantities[]
  ending_amount: string | null
}

export async function readInventoryMonth(factoryId: string, period: string, signal: AbortSignal) {
  const { data } = await http.get<InventoryMonthRow[]>('/carton-procurement/closings/live', {
    params: { factory_id: factoryId, period }, signal,
  })
  return data
}
