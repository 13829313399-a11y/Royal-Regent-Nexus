import { cartonCbmFromSpecification, type CartonDimensions } from './cartonDimensions'

export const CUBIC_FEET_PER_CBM = 35.34

type ShipmentVolume = {
  cartons: number | null
  cartonVolume?: number | null
  cbm: number | null
  cbmPerCarton?: number | null
}

export function shipmentCbm(cartons: number | null, cubicFeet: number | null, divisor = CUBIC_FEET_PER_CBM) {
  return cartons === null || cubicFeet === null ? null : cartons * (cubicFeet / divisor)
}

export function shipmentAutomaticCbm(line: { cartons?: number | null; cbm?: number | null; cartonDimensions?: CartonDimensions | null }) {
  const rate = cartonCbmFromSpecification(line.cartonDimensions)
  if (rate === null) return line.cbm ?? null
  return line.cartons == null ? null : line.cartons * rate
}

export function shipmentLineCbm(line: Parameters<typeof shipmentAutomaticCbm>[0] & { cbmOverride?: number | null }) {
  return line.cbmOverride ?? shipmentAutomaticCbm(line)
}

export function cartonRateLabel(line: { cartonDimensions?: CartonDimensions | null; cartonVolume?: number | null }) {
  const cbm = cartonCbmFromSpecification(line.cartonDimensions)
  const rate = cbm === null ? shippingNumber(line.cartonVolume) : cbm * CUBIC_FEET_PER_CBM
  return rate?.toFixed(2) ?? '—'
}

export function updateShipmentVolume(line: ShipmentVolume, cubicFeet: unknown) {
  const rate = shippingNumber(cubicFeet)
  line.cartonVolume = rate
  line.cbm = shipmentCbm(line.cartons, rate)
  if ('cbmPerCarton' in line) line.cbmPerCarton = rate === null ? null : rate / CUBIC_FEET_PER_CBM
}

export function initializeShipmentVolume(line: ShipmentVolume) {
  const total = shippingNumber(line.cbm)
  const perCarton = total !== null && line.cartons && line.cartons > 0
    ? total / line.cartons : shippingNumber(line.cbmPerCarton)
  const rate = shippingNumber(line.cartonVolume) ?? (perCarton === null ? null : perCarton * CUBIC_FEET_PER_CBM)
  if (rate !== null) updateShipmentVolume(line, rate)
}

type ShipmentMeasures = {
  cartons: number | null
  grossWeight: number | null
  netWeight: number | null
  grossPerCarton: number | null
  netPerCarton: number | null
}

export function shippingNumber(value: unknown): number | null {
  if (value == null || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

export function roundShippingNumber(value: unknown): number | null {
  const number = shippingNumber(value)
  return number === null ? null : Math.round(number)
}

export function cartonsFromPacking(quantityValue: unknown, coefficientValue: unknown) {
  const quantity = shippingNumber(quantityValue)
  const coefficient = shippingNumber(coefficientValue)
  return quantity !== null && coefficient !== null && coefficient > 0 ? quantity / coefficient : null
}

function wholeWeight(cartons: number | null, perCarton: number | null, weight: number | null, recalculate: boolean) {
  const rate = shippingNumber(perCarton)
  if (rate !== null && (recalculate || shippingNumber(weight) === null)) {
    return cartons === null ? null : roundShippingNumber(cartons * rate)
  }
  return roundShippingNumber(weight)
}

export function recalculateShipmentWeights(line: ShipmentMeasures, recalculate = true) {
  line.grossWeight = wholeWeight(line.cartons, line.grossPerCarton, line.grossWeight, recalculate)
  line.netWeight = wholeWeight(line.cartons, line.netPerCarton, line.netWeight, recalculate)
}

export function updateShipmentCartons(line: ShipmentMeasures & ShipmentVolume, cartons: number | null) {
  if (cartons === line.cartons) return
  // Older drafts can have only a total CBM. Derive the rate using the old count first.
  initializeShipmentVolume(line)
  applyCartons(line, cartons)
  initializeShipmentVolume(line)
}

function applyCartons(line: ShipmentMeasures & ShipmentVolume, cartons: number | null) {
  if (cartons === line.cartons) return
  line.cartons = cartons
  recalculateShipmentWeights(line)
  if (line.cartonVolume != null) updateShipmentVolume(line, line.cartonVolume)
}

export function editShipmentCartons(line: ShipmentMeasures & ShipmentVolume, event: Event) {
  const input = event.target as HTMLInputElement
  const value = shippingNumber(input.value)
  const cartons = value === null || value < 0 ? null : roundShippingNumber(value)
  // A row without an original count keeps its source CBM until the input is committed.
  applyCartons(line, cartons)
  const display = String(cartons ?? '')
  if (input.value !== display) input.value = display
}

export function normalizeShipmentLine(line: ShipmentMeasures) {
  const cartons = shippingNumber(line.cartons)
  line.cartons = roundShippingNumber(cartons)
  // Recalculate when rounding changes the carton count. Keep source weights for an unchanged count.
  recalculateShipmentWeights(line, cartons !== line.cartons)
}
