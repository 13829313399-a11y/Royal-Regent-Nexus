import type { Material, Process, Quote } from '@/api/fabricSubcontract'

export const pricePattern = '(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,6})?'
export const rollsPattern = '[1-9][0-9]{0,11}'
export const isPrice = (s: string) => new RegExp('^'+pricePattern+'$').test(s)
export const isRollCount = (s: string) => new RegExp('^'+rollsPattern+'$').test(s)

export function newChoice() {
  return { quote_id: '', temporary: false, override_price: '', price_reason: '', billing_quantity: '' }
}
export type PriceChoice = ReturnType<typeof newChoice>

// Narrow the choices for the form. The server verifies applicability and computes all amounts.
export function applicableQuotes(quotes: Quote[] | undefined, processorId: string, process: Process,
  date: string, material: Material | undefined, specification: string) {
  const options = new Map<string, Quote>()
  if (!material) return []
  for (const row of quotes ?? []) {
    if (row.processor_id !== processorId || row.process !== process || row.effective_date > date
      || (row.item_code && row.item_code !== material.item_code)
      || (row.specification && row.specification !== specification)
      || (row.unit !== '匹' && row.unit !== material.unit)) continue
    const key = JSON.stringify([row.item_code, row.specification, row.unit])
    if (row.effective_date > (options.get(key)?.effective_date ?? '')) options.set(key, row)
  }
  return [...options.values()]
}

export function quoteFor(rows: Quote[], choice: PriceChoice) {
  return rows.length === 1 ? rows[0] : rows.find(q => q.id === choice.quote_id)
}
export function choiceReady(rows: Quote[], choice: PriceChoice) {
  const quote = quoteFor(rows, choice)
  return !rows.length || (!!quote && (quote.unit !== '匹' || isRollCount(choice.billing_quantity)) &&
    (!choice.temporary || (isPrice(choice.override_price) && !!choice.price_reason)))
}
export function priceSelection(rows: Quote[], choice: PriceChoice) {
  const quote = quoteFor(rows, choice)
  return !quote ? {} : {
    quote_id: quote.id,
    ...(choice.temporary ? {override_price:choice.override_price, price_reason:choice.price_reason} : {}),
    ...(quote.unit === '匹' ? {billing_quantity:choice.billing_quantity} : {}),
  }
}
