import type { FabricSourceType, FabricSourceTraits, FabricUsage } from '@/api/fabricSources'

export const sourceLabels: Record<FabricSourceType, string> = {
  PURCHASE: '采购部采购', LOCAL: '仓内自采', CUSTOMER: '客供物料',
}
export const usageLabels: Record<FabricUsage, string> = { LOCAL_FACTORY: '本厂用', INDONESIA: '发印尼' }
export const sourceLabel = (source?: FabricSourceTraits) => sourceLabels[source?.source_type ?? 'PURCHASE']
export const usageLabel = (source?: FabricSourceTraits) => usageLabels[source?.usage ?? 'LOCAL_FACTORY']
