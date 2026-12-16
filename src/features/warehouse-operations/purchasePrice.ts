import type { PurchaseDetail } from '@/api/fabricProcurement'
import type { ReceiptPriceInput } from '@/api/fabricReceiving'
import { quantityText, receiptQuantity } from './receiptQuantities'

type IntakePrice = { unitPrice: string; currency: NonNullable<ReceiptPriceInput['currency']> }

export function initialReceiptPrice(source?: PurchaseDetail): IntakePrice {
  const facts = source?.facts
  const currency = facts?.currency || 'CNY'
  if (!facts || (facts.source_type && facts.source_type !== 'PURCHASE')) {
    return { unitPrice: facts?.unit_price ?? '', currency }
  }
  const suggested = source?.receipt_price_default
  if (suggested !== undefined) {
    return suggested && suggested.price_unit === facts.unit
      ? { unitPrice: suggested.unit_price, currency: suggested.currency }
      : { unitPrice: '', currency }
  }
  const value = canonicalPurchasePrice(facts.unit_price)
  return { unitPrice: value !== undefined && receiptQuantity(value) !== undefined ? value : '', currency }
}

export function priceEdited(source: PurchaseDetail | undefined, price: string, currency: IntakePrice['currency']) {
  const initial = initialReceiptPrice(source)
  return price !== initial.unitPrice || currency !== initial.currency
}

export function validIntakePrice(source: PurchaseDetail | undefined, price: string, currency: IntakePrice['currency']) {
  if (price.trim()) return !!currency && receiptQuantity(price) !== undefined
  return !source || source.facts.source_type === 'CUSTOMER' || !initialReceiptPrice(source).unitPrice
}

// Older tracking sheets can contain the 16th significant digit of an Excel
// binary value. Compare scaled integers so a genuine seventh decimal survives.
function displayReference(price: string) {
  const match = /^(\d{1,12})\.(\d{7,40})$/.exec(price)
  if (!match) return price
  const fraction = match[2]!
  const digits = (match[1]! + fraction).replace(/^0+/, '')
  const value = BigInt(digits || '0')
  const precisionStep = 10n ** BigInt(Math.max(0, digits.length - 15))
  const significant = value / precisionStep
  const twiceRemainder = (value % precisionStep) * 2n
  // Match the server's Decimal .15g rounding, including exact halfway values.
  const roundUp = twiceRemainder > precisionStep || (twiceRemainder === precisionStep && significant % 2n === 1n)
  const rounded = (significant + (roundUp ? 1n : 0n)) * precisionStep
  const scale = 10n ** BigInt(fraction.length - 6)
  const delta = value - rounded
  const difference = delta < 0n ? -delta : delta
  if (rounded % scale !== 0n || difference * 10n ** 9n > 10n ** BigInt(fraction.length)) return price
  return quantityText(rounded / scale)
}

export function purchasePriceText(price: string | null | undefined, unit: string, currency = 'CNY') {
  return price ? `${displayReference(price)} ${currency === 'CNY' ? '元' : currency}／${unit}` : '待补价'
}

export function canonicalPurchasePrice(price: string | null | undefined) {
  const match = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(displayReference(price?.trim() ?? ''))
  if (!match) return undefined
  const whole = match[2]!.replace(/^0+(?=\d)/, '')
  const fraction = match[3]?.replace(/0+$/, '')
  if (match[1] === '-' && (whole !== '0' || fraction)) return undefined
  return fraction ? `${whole}.${fraction}` : whole
}
