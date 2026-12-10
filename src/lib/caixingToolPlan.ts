import catalog from '../../shared/caixingToolMaterials.json'

// Summary columns C:D in the controlled customer workbooks, in code order.
export const caixingTemplateMaterials = { plastic: catalog.plastic, plush: catalog.plush }
export type CaixingTemplate = keyof typeof caixingTemplateMaterials
type Source = Record<string, unknown>
const stringValue = (value: unknown) => String(value ?? '').trim()
const token = (value: unknown) => stringValue(value).normalize('NFKC').toUpperCase().replace(/\s+/g, '')
const aliases: Record<string, string> = catalog.aliases

export function readCaixingMaterialChoice(row: Source) {
  const choice = row.caixing_material_choice as Source | undefined
  if (!choice || (choice.template !== 'plastic' && choice.template !== 'plush')) return {}
  const code = Number(choice.code)
  if (!Number.isInteger(code) || code < 1 || code > 14) return {}
  return { caixing_material_choice: { template: choice.template, material: stringValue(choice.material), grade: stringValue(choice.grade), code } }
}

function materialKey(row: Source) {
  const material = token(row.material)
  return { material, grade: token(row.grade ?? row.material_grade), family: aliases[material] ?? material }
}

function matchMaterials(sources: Source[], template: CaixingTemplate, prices: readonly (number | undefined)[]) {
  const labels = caixingTemplateMaterials[template]
  const all = labels.map((_, i) => i + 1)
  const entries = sources.map((source, index) => {
    const key = materialKey(source)
    const candidates = all.filter(code => labels[code - 1] && token(labels[code - 1]) === key.family)
    return { ...key, source, index, price: prices[index], candidates }
  })
  const reserved = new Set(entries.flatMap(row => row.candidates))
  const used = new Map<number, { price?: number; label: string }>()
  const matches: Array<{ automatic: boolean; options: number[]; code: number; label: string; material: string; grade: string; alternate: boolean }> = []
  // Allocate matching rates consistently even when the user reorders the molding lines.
  const compare = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0
  entries.sort((a, b) => Number(!a.candidates.length) - Number(!b.candidates.length)
    || compare(a.family, b.family) || compare(a.grade, b.grade))
  for (const { source, index, price, candidates, material, grade } of entries) {
    const labelFor = (code: number, alternate: boolean) => (alternate ? labels[candidates[0]! - 1] : labels[code - 1]) || stringValue(source.material)
    const available = (code: number, alternate: boolean) => {
      const taken = used.get(code)
      return !taken || (taken.label === labelFor(code, alternate) && (price === undefined || taken.price === undefined || taken.price === price))
    }
    let options = (candidates.length ? candidates : all).filter(code => available(code, false))
    const alternate = candidates.length > 0 && options.length === 0
    if (alternate) options = all.filter(code => !reserved.has(code) && available(code, true))
    const automatic = candidates.length > 0 && !alternate && options.length === 1
    const choice = readCaixingMaterialChoice(source).caixing_material_choice
    const confirmed = choice?.template === template && choice.material === material && choice.grade === grade && options.includes(choice.code)
    const defaultPvc = material === 'PVC' && grade === '普通本白' && options.includes(2)
    const code = automatic ? options[0]! : confirmed ? choice!.code : defaultPvc ? 2 : 0
    const label = labelFor(code, alternate)
    matches[index] = { automatic, options, code, label, material, grade, alternate }
    if (code) used.set(code, { label, price })
  }
  return matches
}

export function selectCaixingMaterial(row: Source, template: CaixingTemplate, match: ReturnType<typeof matchMaterials>[number], code: number) {
  if (!match.automatic && match.options.includes(code)) {
    row.caixing_material_choice = { template, material: match.material, grade: match.grade, code }
  } else {
    delete row.caixing_material_choice
  }
}

export function caixingMachineSize(value: unknown) {
  const machine = token(value)
  const sizes = /^(\d+(?:\.\d+)?)A?(?:[-–—~至](\d+(?:\.\d+)?)A?)?$/.exec(machine)
  if (!sizes) return machine
  return String(Math.min(Number(sizes[1]), Number(sizes[2] ?? sizes[1])))
}

function outputCount(value: unknown) {
  const match = token(value).match(/^(?:1出)?(\d+(?:\.\d+)?)$/)
  return match ? Number(match[1]) : 0
}

export function caixingPlanRows(payload: Source, template: CaixingTemplate, sku: string, prices: readonly (number | undefined)[] = []) {
  const rows = (key: string): Source[] => Array.isArray(payload[key]) ? payload[key] : []
  const sources = [
    ...rows('injection_lines').map(source => ({ source, process: 'IN' as const })),
    ...rows('blow_lines').map(source => ({ source, process: 'BL' as const })),
  ]
  const matches = matchMaterials(sources.map(row => row.source), template, prices)
  return sources.map(({ source, process }, index) => {
    const blow = process === 'BL'
    const up = blow ? outputCount(source.output_count ?? source.cavity_note) : Number(source.sets)
    const target = Number(blow ? source.daily_capacity ?? source.capacity : source.target_output ?? source.target)
    const match = matches[index]!
    const machineSize = blow ? 'BL' : caixingMachineSize(source.machine_code ?? source.machine_model)
    // Injection targets are shots per day. Blow molding still reports finished pieces per 22 hours.
    const cycleSeconds = blow ? 22 * 3600 * up / target : 24 * 3600 / target
    return { source, match, fields: {
      ref_no: String(index + 1), process_type: process,
      tool_no: stringValue(source.mold_no), description: stringValue(source.item ?? source.name), sku_no: sku,
      cavities: outputCount(blow ? source.output_count ?? source.cavity_note : source.cavity),
      up, net_weight_g: Number(blow ? source.estimated_weight_g ?? source.weight_g : source.net_weight_g ?? source.weight_g),
      material_code: match.code, material: match.label, color: stringValue(source.color), machine_size: machineSize,
      cycle_time_seconds: target > 0 && up > 0 ? cycleSeconds : 0,
    } }
  })
}
