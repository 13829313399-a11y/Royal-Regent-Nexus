import type { HandoverPurchaseSource, HandoverReceiptPrice } from '@/api/materialHandover'
import { quantityText, quotaQuantity, receiptAmount, receiptQuantity } from '../warehouse-operations/receiptQuantities'

export type PriceEdit = { key: string; source: HandoverReceiptPrice['source'] | ''; manual: string }
export const priceLabels = { PRIOR: '前批确认价', PURCHASE: '采购单价', DELIVERY: '送货单价', MANUAL: '手填单价' }

export function selectReceiptPrice(options: HandoverReceiptPrice[], unit: string, source: HandoverPurchaseSource | undefined,
  edit: PriceEdit | undefined) {
  options = options.filter(price => price.currency === 'CNY' && price.price_unit === unit)
  // A different purchase revision or price list needs its own choice.
  const key = JSON.stringify([source?.id, source?.revision, unit, options])
  const current: PriceEdit = edit?.key === key ? edit : {
    key, source: options[0]?.source ?? '', manual: '',
  }
  const choice: HandoverReceiptPrice | undefined = current.source === 'MANUAL'
    ? { source: 'MANUAL', unit_price: current.manual.trim(), currency: 'CNY', price_unit: unit }
    : options.find(price => price.source === current.source)
  const invalid = !!current.source && (!choice || receiptQuantity(choice.unit_price) === undefined)
  return { options, current, choice, invalid }
}

// Apply the quota to the whole delivery line before rounding once.
export function previewReceipt(parts: (bigint | undefined)[], source: HandoverPurchaseSource | undefined,
  occupied: Map<string, bigint>, selected: boolean, price?: HandoverReceiptPrice) {
  const limit = source?.ordered_quantity ? quotaQuantity(source.ordered_quantity) : undefined
  let used = source ? occupied.get(source.id) ?? quotaQuantity(source.quota_occupied_quantity ?? '0') : 0n
  // A known but unrepresentable limit must never become an unlimited paid quantity.
  if ((source?.ordered_quantity && limit === undefined) || used === undefined) {
    return { unavailable: true, free: '0', amount: undefined }
  }
  let free = 0n
  let paid = 0n
  for (const quantity of parts) {
    if (quantity === undefined) return
    const remaining = limit === undefined ? quantity : limit > used ? limit - used : 0n
    const priced = quantity < remaining ? quantity : remaining
    used += priced
    free += quantity - priced
    paid += priced
  }
  if (source && selected) occupied.set(source.id, used)
  return { unavailable: false, free: quantityText(free), amount: price ? receiptAmount(quantityText(paid), price.unit_price) : undefined }
}
