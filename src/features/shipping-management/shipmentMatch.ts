import type { BulkTruckLine, LoadingLine, ShipmentMatch, ShipmentMatchKey } from '@/api/shippingMail'
import { cartonCbmFromDimensions, mappingDimensionFields, type CartonDimensions } from './cartonDimensions'
import { cartonsFromPacking, roundShippingNumber, shipmentAutomaticCbm, shipmentCbm, shipmentLineCbm, shippingNumber } from './shipmentNumbers'

export type CargoLine = LoadingLine | BulkTruckLine
type Values = Omit<ShipmentMatch['values'], 'manualCbm'>
type Patch = Partial<Values & { cbmOverride: number }>
const fields = {
  quantity: '数量', coefficient: '装箱数', cartons: '箱数', grossWeight: '总毛重', netWeight: '总净重',
  cbm: '总体积 (m³)', country: '目的国', cartonDimensions: '外箱尺寸 (cm)',
} satisfies Record<keyof Values, string>

export function shipmentMatchKey(line: CargoLine): ShipmentMatchKey {
  const cabinet = 'tradingCompany' in line
  return {
    customer: (cabinet ? line.tradingCompany : line.tradingHouse)?.trim() || '',
    contract: line.contract?.trim() || '',
    filingCode: line.filingCode?.trim() || '',
    description: (cabinet ? line.description : line.name)?.trim() || '',
  }
}

function display(value: Values[keyof Values]) {
  if (value == null || value === '') return '—'
  if (typeof value === 'object') {
    const axes = mappingDimensionFields.map(({ key }) => value[key])
    return axes.some(axis => axis != null) ? axes.map(axis => axis ?? '—').join(' × ') : '—'
  }
  return typeof value === 'number' ? String(Number(value.toFixed(8))) : value
}

function hasSize(size?: CartonDimensions | null) {
  return size?.cbmPerCarton != null || mappingDimensionFields.some(({ key, rawKey }) => size?.[key] != null || size?.[rawKey] != null)
}

// Only these fields may change. In particular, never spread a saved row into an editable row.
export function planShipmentFill(line: CargoLine, saved: ShipmentMatch['values'], countryFallback = '') {
  const patch: Patch = {}
  const current: Values = {
    quantity: shippingNumber(line.quantity), coefficient: shippingNumber(line.coefficient),
    cartons: shippingNumber(line.cartons), grossWeight: shippingNumber(line.grossWeight),
    netWeight: shippingNumber(line.netWeight), cbm: shipmentLineCbm(line),
    country: line.country?.trim() || ('tradingCompany' in line
      ? line.source?.country?.trim() || (!line.mailCargo && countryFallback.trim()) || '' : ''),
    cartonDimensions: line.cartonDimensions,
  }
  const different = (a: number | null, b: number | null) => a != null && b != null && a !== b
  const quantityFor = (cartons: number, pack: number) => 'tradingCompany' in line
    ? roundShippingNumber(cartons * pack) : Math.round(cartons * pack * 1000) / 1000
  // Older truck rows may have saved only two of quantity, pack and carton count.
  const savedQty = saved.quantity ?? (saved.cartons != null && saved.coefficient != null && saved.coefficient > 0
    ? quantityFor(saved.cartons, saved.coefficient) : null)
  const savedCount = saved.cartons ?? roundShippingNumber(cartonsFromPacking(saved.quantity, saved.coefficient))
  const qtyChanged = different(current.quantity, savedQty)
  const countChanged = different(current.cartons, savedCount)
  const packChanged = different(current.coefficient, saved.coefficient)
  const calculated = new Set<keyof Values>()
  if (current.coefficient == null && saved.coefficient != null && saved.coefficient > 0) patch.coefficient = saved.coefficient
  const pack = current.coefficient ?? patch.coefficient
  if (current.quantity == null && saved.quantity != null && (current.cartons == null || (!countChanged && !packChanged))) {
    patch.quantity = saved.quantity
  }
  const qty = current.quantity ?? patch.quantity ?? null
  if (current.cartons == null) {
    if (!qtyChanged && !packChanged && saved.cartons != null) patch.cartons = saved.cartons
    else {
      const count = roundShippingNumber(cartonsFromPacking(qty, pack))
      if (count != null) {
        patch.cartons = count
        calculated.add('cartons')
      }
    }
  }
  const count = current.cartons ?? patch.cartons ?? null
  if (qty == null && count != null && pack != null && pack > 0) {
    patch.quantity = quantityFor(count, pack)
    calculated.add('quantity')
  }
  const mismatch = qtyChanged || countChanged || packChanged || different(count, savedCount)
  for (const key of ['grossWeight', 'netWeight'] as const) {
    if (current[key] != null) continue
    const rate = shippingNumber(key === 'grossWeight' ? line.grossPerCarton : line.netPerCarton)
    if (rate != null && count != null) {
      patch[key] = roundShippingNumber(rate * count)
      calculated.add(key)
    } else if (!mismatch && saved[key] != null) patch[key] = saved[key]
  }
  // One confirmed row must never change another row through a shared destination.
  if (!current.country && !line.sharedCells?.country && saved.country?.trim()) patch.country = saved.country.trim()
  const dims = saved.cartonDimensions
  const rate = shippingNumber(line.cartonVolume)
  const savedSizeCbm = cartonCbmFromDimensions(dims)
  const keepsTotal = current.cbm == null || line.cbmOverride != null
    || (count != null && savedSizeCbm != null && count * savedSizeCbm === current.cbm)
  if (!hasSize(current.cartonDimensions) && dims && savedSizeCbm != null && rate == null && keepsTotal) {
    patch.cartonDimensions = { cartonLength: dims.cartonLength, cartonWidth: dims.cartonWidth, cartonHeight: dims.cartonHeight }
  }
  const projected = { ...line, ...patch, cartons: count }
  const measured = shipmentAutomaticCbm(projected)
  const auto = measured ?? shipmentCbm(count, rate)
  if (current.cbm == null) {
    if (!mismatch && saved.manualCbm && saved.cbm != null) {
      patch.cbmOverride = saved.cbm
    } else if (auto != null) {
      calculated.add('cbm')
      if (measured == null) patch.cbm = auto
    } else if (!mismatch && saved.cbm != null) patch.cbm = saved.cbm
  }
  const after = { ...current, ...patch, cbm: current.cbm ?? patch.cbmOverride ?? patch.cbm ?? auto }
  const preview = (Object.keys(fields) as (keyof Values)[]).map(key => {
    const before = display(current[key])
    const next = display(after[key])
    const action = before !== '—' ? '保留' : calculated.has(key) ? '按规格计算' : next !== '—' ? '补入'
      : key === 'country' && line.sharedCells?.country ? '已合并，跳过' : saved[key] != null && display(saved[key]) !== '—' ? '跳过' : '留空'
    return { label: fields[key], before, saved: display(saved[key]), next, action }
  })
  return { patch, mismatch, preview }
}

export function applyShipmentFill(line: CargoLine, patch: Patch) {
  // SO and shipping instructions belong to this booking, even when blank.
  // cbmOverride is the manual value of the same 总体积 field.
  const entries = Object.entries(patch).filter(([key, value]) =>
    value != null && (Object.hasOwn(fields, key) || key === 'cbmOverride'))
  Object.assign(line, Object.fromEntries(entries))
}
