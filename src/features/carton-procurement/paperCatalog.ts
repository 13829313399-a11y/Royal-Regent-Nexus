/** Confirmed paper names and the material/flute list supplied by the warehouse. */
export const standardPaperTypes = [
  { code: 'BOX-01', name: '普通箱', card: false },
  { code: 'BOX-02', name: '半翼箱', card: false },
  { code: 'CARD-01', name: '平卡', card: true },
  { code: 'CARD-02', name: '刀卡', card: true },
  { code: 'CARD-03', name: '压线卡', card: true },
  { code: 'CARD-04', name: '啤卡', card: true },
] as const
const single = ['B33', 'B3B', 'A3B', 'A3A', 'W3B', 'W3A', 'L3H', 'L4H', 'L+K', 'K3K', 'K3A', 'L+H', 'B9B', 'A9B', 'W9B', 'A9A', 'T+B', 'B150B']
const double = ['A=A', 'A=B', 'B=B', 'K=K', 'K535A', 'A33+A', 'A33+B', 'B33+B', 'H575A', 'L+H+H', 'R+3+R', 'A+3+A', 'A+35A', 'H3B3H', 'R535R']
export const paperQualities = [...single.map(name => ({ name, flute: '单坑' })), ...double.map(name => ({ name, flute: '双坑' }))]
const key = (value: string) => value.normalize('NFKC').replace(/\s/g, '').toUpperCase()
export const paperFlute = (value: string) => paperQualities.find(row => key(row.name) === key(value))?.flute ?? ''
export const paperStandard = (value: string) => standardPaperTypes.find(row => key(row.name) === key(value))
// Old names remain exact historical identities. Do not rename or merge their stock.
export const isCardPaper = (value: string) => !!paperStandard(value)?.card || ['卡纸', '隔卡'].includes(key(value))
export function defaultUnitForPaperType(packaging: string): string {
  const normalized = key(packaging)
  if (!normalized) return '个'
  if (!isCardPaper(packaging) && /箱|盒/.test(normalized)) return '个'
  if (isCardPaper(packaging) || /卡|滑板纸|垫纸|隔纸|隔板|垫板|纸板/.test(normalized)) return '张'
  return '个'
}
export function applyDefaultPaperUnit(currentUnit: string, nextPackaging: string, previousPackaging = ''): string {
  const nextDefault = defaultUnitForPaperType(nextPackaging)
  const trimmed = currentUnit.trim()
  if (!trimmed) return nextDefault
  if (previousPackaging && trimmed === defaultUnitForPaperType(previousPackaging)) return nextDefault
  if (!previousPackaging && (trimmed === '个' || trimmed === '张')) return nextDefault
  return currentUnit
}
// This controls order-editor inputs only; historical weights and paper identities stay intact.
export const showPaperWeightInputs = (packaging: string, quantityMode?: string) =>
  !isCardPaper(packaging) && key(packaging) !== '配卡' && quantityMode !== 'PER_CARTON'
// Preserve the entered expression. This preview is not the saved paper identity.
export function scoredCardPreview(packaging: string, specification: string, unit: string) {
  if (key(packaging) !== '压线卡') return ''
  const value = specification.normalize('NFKC').trim()
  const example = '分段示例 11 × (5+5+5+5)'
  if (!/[()+]/.test(value)) return value ? '' : example
  const invalid = '请核对压线分段，' + example
  if (value.length > 255) return invalid
  const suffix = value.match(/\s*(cm|厘米|inch|in|英寸|mm|毫米|inches)$/i)
  const aliases: Record<string, string> = { '英寸': 'in', inch: 'in', inches: 'in', '厘米': 'cm', '毫米': 'mm' }
  const embedded = suffix?.[1]?.toLowerCase()
  if (embedded && (aliases[embedded] || embedded) !== (aliases[unit] || unit)) return '原规格单位与所选单位不一致，请核对'
  const axes = value.slice(0, suffix?.index).split(/[*×xX]/).map(axis => axis.trim())
  const segmented = axes.findIndex(axis => axis.startsWith('(') && axis.endsWith(')'))
  if (axes.length !== 2 || segmented < 0) return invalid
  const parts = axes[segmented]!.slice(1, -1).split('+').map(part => part.trim())
  if (parts.length < 2 || [...parts, axes[1 - segmented]!].some(part => !/^\d+(?:\.\d+)?$/.test(part) || !(Number(part) > 0))) return invalid
  const scale = Math.max(...parts.map(part => part.split('.')[1]?.length || 0))
  const total = parts.reduce((sum, part) => {
    const [whole, decimals = ''] = part.split('.')
    return sum + BigInt(whole + decimals.padEnd(scale, '0'))
  }, 0n).toString().padStart(scale + 1, '0')
  axes[segmented] = scale ? (total.slice(0, -scale) + '.' + total.slice(-scale)).replace(/\.?0+$/, '') : total
  return '展开尺寸 ' + axes.join(' × ') + '，按原分段压线'
}

export const dimensionLabel = (unit: string) => ({ cm: '厘米（cm）', mm: '毫米（mm）', in: 'inch', inch: 'inch' })[unit.trim().toLowerCase()] || (unit ? `原单位：${unit}` : '未注明尺寸单位')

/** Display only: neither the stored specification nor its original unit is changed. */
export function dimensionReference(specification: string, unit: string, preferredUnit?: 'cm' | 'inch' | 'mm'): string {
  const factor = ({ cm: 1, mm: 0.1, in: 2.54, inch: 2.54 })[unit.trim().toLowerCase()]
  if (!factor) return '请明确选择尺寸单位'
  const match = specification.normalize('NFKC').trim().match(/^(\d+(?:\.\d+)?)\s*[*×xX]\s*(\d+(?:\.\d+)?)(?:\s*[*×xX]\s*(\d+(?:\.\d+)?))?\s*(cm|厘米|mm|毫米|inches|inch|in|英寸)?\s*$/i)
  if (!match) return '非规则规格按原文保留；换算需完整的长×宽或长×宽×高'
  const embedded = match[4]?.toLowerCase()
  const embeddedFactor = embedded ? ({ cm: 1, '厘米': 1, mm: 0.1, '毫米': 0.1, in: 2.54, inch: 2.54, inches: 2.54, '英寸': 2.54 })[embedded] : undefined
  if (embeddedFactor != null && embeddedFactor !== factor) return '原规格单位与所选单位不一致，请核对'
  const dimensions = match.slice(1, 4).filter((x): x is string => x !== undefined).map(Number)
  if (dimensions.some(value => !Number.isFinite(value) || value <= 0)) return '请核对尺寸数字'
  const format = (value: number) => Number(value.toFixed(4)).toString()
  if (preferredUnit) {
    const targetFactor = { cm: 1, inch: 2.54, mm: 0.1 }[preferredUnit]
    return `${dimensions.map(value => format(value * factor / targetFactor)).join(' × ')} ${preferredUnit}（换算参考）`
  }
  return `${dimensions.map(value => format(value * factor)).join(' × ')} cm / ${dimensions.map(value => format(value * factor / 2.54)).join(' × ')} inch（换算参考）`
}
