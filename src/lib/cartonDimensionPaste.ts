export const cartonBoxSpecificationError = '请按 长*宽*高 填写三组正数，例如 25*20*15'
const boxTypes = new Set(['普通箱', '普通型', '半翼箱', '外箱', '内箱', '纸箱', '纸板箱'])

export function isCartonBox(packaging: string) {
  return boxTypes.has(packaging.normalize('NFKC').replace(/\s+/gu, ''))
}

export function orderDimensionParts(specification: string) {
  const value = specification.normalize('NFKC').trim()
  const suffix = value.match(/\s*(cm|厘米|inch|in|英寸|mm|毫米|inches)\s*$/iu)
  const parts = value.slice(0, suffix?.index).trimEnd().split(/\s*[*×xX]\s*|\s+/u)
  if (parts.length < 2 || parts.length > 3 || parts.some(part => !/^[0-9]+(?:\.[0-9]+)?$/.test(part) || !(Number(part) > 0))) return null
  return { parts, unit: suffix?.[1] }
}

export function normalizeCartonOrderSpecification(specification: string): string {
  const parsed = orderDimensionParts(specification)
  if (parsed?.parts.length !== 3) return specification.trim()
  return parsed.parts.join('*') + (parsed.unit ? ' ' + parsed.unit : '')
}

export function invalidCartonBoxSpecification(packaging: string, specification: string, allowEmpty = false): boolean {
  return isCartonBox(packaging)
    && (Boolean(specification.trim()) || !allowEmpty)
    && orderDimensionParts(specification)?.parts.length !== 3
}

/** Normalize only a complete pasted pair/triple of dimensions, without guessing units. */
export function normalizeCartonDimensionPaste(value: string): string | null {
  const parts = value.normalize('NFKC').trim().split(/\s+/u)
  if (parts.length < 2 || parts.length > 3 || parts.some(part => !/^\d+(?:\.\d+)?$/.test(part))) return null
  return parts.join('*')
}

export function applyCartonDimensionPaste(event: ClipboardEvent, update: (value: string) => void): boolean {
  const input = event.target
  if (!(input instanceof HTMLInputElement) || input.disabled || input.readOnly) return false
  const dimensions = normalizeCartonDimensionPaste(event.clipboardData?.getData('text/plain') ?? '')
  if (!dimensions) return false
  const start = input.selectionStart ?? input.value.length
  const end = input.selectionEnd ?? start
  const value = `${input.value.slice(0, start)}${dimensions}${input.value.slice(end)}`
  event.preventDefault()
  input.value = value
  update(value)
  input.setSelectionRange(start + dimensions.length, start + dimensions.length)
  return true
}
