export type FabricSourceType = 'PURCHASE' | 'LOCAL' | 'CUSTOMER'
export type FabricUsage = 'LOCAL_FACTORY' | 'INDONESIA'
export type FabricCurrency = 'CNY' | 'HKD' | 'USD' | 'EUR'

export interface FabricSourceTraits {
  source_type?: FabricSourceType
  usage?: FabricUsage
}

export interface FabricOrderBasis {
  source_revision: number
  ordered_quantity: string | null
  unit: string
  order_unit_price: string | null
  order_currency: FabricCurrency
  receipt_unit_price: string | null
  receipt_currency: FabricCurrency | null
  occupied_before: string
  occupied_quantity: string
  outside_quota_quantity: string
  quota_known: boolean
  history_estimated?: boolean
  prior_delivery_reference?: string | null
}
