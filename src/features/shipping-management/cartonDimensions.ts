export const mappingDimensionFields = [
  { key: 'cartonLength', rawKey: 'rawLength', label: '长（cm）', shortLabel: 'L', inchAllowance: 0.25 },
  { key: 'cartonWidth', rawKey: 'rawWidth', label: '宽（cm）', shortLabel: 'W', inchAllowance: 0.25 },
  { key: 'cartonHeight', rawKey: 'rawHeight', label: '高（cm）', shortLabel: 'H', inchAllowance: 0.5 },
] as const

export type CartonDimensionField = typeof mappingDimensionFields[number]
type DimensionKey = CartonDimensionField['key'] | CartonDimensionField['rawKey']
export type CartonDimensions = Partial<Record<DimensionKey, number | null>> & { cbmPerCarton?: number }
export type CartonSizeOption = { dimensions: CartonDimensions; customer: string; perCarton: string }

const cartonCentimetersFormat = new Intl.NumberFormat('en-US', { useGrouping: false, minimumFractionDigits: 1, maximumFractionDigits: 1 })
const cartonCbmFormat = new Intl.NumberFormat('en-US', { useGrouping: false, minimumFractionDigits: 3, maximumFractionDigits: 3 })

export function formatCartonCentimeters(value: number) {
  return cartonCentimetersFormat.format(value)
}

export function formatCartonCbm(value: number) {
  return cartonCbmFormat.format(value)
}

function positive(value: unknown) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : null
}

export function centimetersFromInches(value: number | null, field: CartonDimensionField) {
  return value === null ? null : positive((value + field.inchAllowance) * 2.54)
}

export function inchesFromCentimeters(value: number | null, field: CartonDimensionField) {
  return value === null ? null : positive((value / 2.54 - field.inchAllowance).toFixed(3))
}

export function mappedCartonDimensions(row: Partial<Record<DimensionKey, string>> & { sizeSpecId?: string }) {
  const dimensions: CartonDimensions = {}
  for (const field of mappingDimensionFields) {
    const inches = positive(row[field.rawKey])
    const cm = positive(row[field.key])
    dimensions[field.key] = row.sizeSpecId ? cm ?? centimetersFromInches(inches, field) : centimetersFromInches(inches, field) ?? cm
    dimensions[field.rawKey] = inches ?? inchesFromCentimeters(cm, field)
  }
  return mappingDimensionFields.some(field => dimensions[field.key] !== null) ? dimensions : null
}

export function readCartonDimensions(value: unknown): CartonDimensions | null | undefined {
  if (value === null) return null
  if (!value || typeof value !== 'object') return undefined
  const record = value as Partial<Record<DimensionKey, unknown>>
  const dimensions: CartonDimensions = {}
  for (const { key, rawKey } of mappingDimensionFields) {
    dimensions[key] = positive(record[key])
    dimensions[rawKey] = positive(record[rawKey])
  }
  const cbmPerCarton = positive((value as { cbmPerCarton?: unknown }).cbmPerCarton)
  if (cbmPerCarton !== null) dimensions.cbmPerCarton = cbmPerCarton
  return dimensions
}

export function cartonCbmFromDimensions(dimensions: CartonDimensions | null | undefined) {
  if (!dimensions) return null
  const { cartonLength, cartonWidth, cartonHeight } = dimensions
  if (!cartonLength || !cartonWidth || !cartonHeight || Math.min(cartonLength, cartonWidth, cartonHeight) <= 0) return null
  return positive(cartonLength * cartonWidth * cartonHeight / 1_000_000)
}

export function cartonCbmFromSpecification(dimensions: CartonDimensions | null | undefined) {
  return cartonCbmFromDimensions(dimensions) ?? positive(dimensions?.cbmPerCarton)
}

export function preferredCartonSizes(sizes: CartonSizeOption[]) {
  const measured = sizes.filter(size => cartonCbmFromDimensions(size.dimensions) !== null)
  if (measured.length) return measured
  const volume = sizes.filter(size => cartonCbmFromSpecification(size.dimensions) !== null)
  return volume.length ? volume : sizes
}
