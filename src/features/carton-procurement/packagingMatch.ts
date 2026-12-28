import type { MasterPaper, MasterRecord } from '@/api/cartonMaster'
import { reusableQuantityRule } from './paperQuantity'
export type PackagingAction = 'REUSE' | 'COMPLETE' | 'NEW' | 'ONCE'
export { isCartonSite as packagingScoped } from './cartonSites'
export const isOuter = (type: string) => ['外箱','普通箱','半翼箱'].includes(type)
export function outerCount(lines: Pick<MasterPaper,'packaging_type'|'usage_quantity'|'quantity_rule'>[]): number | null {
  const rows = lines.filter(l=>isOuter(l.packaging_type))
  if (rows.length !== 1 || rows[0]?.quantity_rule?.mode === 'PER_CARTON') return null
  const value=Number(rows[0]?.usage_quantity)
  return Number.isFinite(value) && value>0 ? value : null
}
export function exactPackaging(records: MasterRecord[], item: string, amount: number|null) {
  if (!item.trim() || amount === null) return []
  return records.filter(r=>r.kind==='CONFIG' && r.status==='ACTIVE' && r.code===item.trim()
      && outerCount(r.data.lines || [])===amount)
}
const val=(v: unknown) => v==null||v===''?null:Number(v)
function pairedRule(rule: MasterPaper['quantity_rule']) {
  // Saved JSON and edited controls need not have the same property order.
  // Manual quantities belong to this order only, never to the master.
  return rule?.mode === 'PER_CARTON'
    ? [rule.mode, rule.carton_line_no ?? null, val(rule.per_carton_quantity)]
    : null
}
export function paperSignature(lines: MasterPaper[]) {
  const rules=lines.some(l=>l.quantity_rule?.mode==='PER_CARTON')
  const entries=lines.map(l=>[l.packaging_type.trim(),l.paper_quality.trim(),l.specification.trim().replace(/\s*[×xX*]\s*|\s+/g,'*'),l.dimension_unit.trim(),l.unit.trim(),
    val(l.usage_quantity),pairedRule(l.quantity_rule),val(l.net_weight_kg),val(l.gross_weight_kg)])
  return JSON.stringify(rules?entries:entries.sort((a,b)=>JSON.stringify(a).localeCompare(JSON.stringify(b))))
}
export function packagingChanged(row: MasterRecord, lines: MasterPaper[], product: string) {
  return paperSignature(row.data.lines || []) !== paperSignature(lines) || (!row.data.product_name && !!product.trim())
}


// Only a visible, applicable action may reach a submitted draft.
export function visiblePackagingAction(action: PackagingAction | '' | undefined, selected: boolean, changed: boolean, canManage = true): PackagingAction | '' {
  if (selected && !changed) return ''
  if (action === 'ONCE' || canManage && action === 'NEW') return action
  return canManage && selected && changed && action === 'COMPLETE' ? action : ''
}

export function formPackagingLines(materials: import('./orderDraft').OrderDraftMaterial[]): MasterPaper[] {
  return materials.map(l => ({
    packaging_type:l.packagingType, paper_quality:l.paperQuality, specification:l.specification,
    dimension_unit:l.dimensionUnit, unit:l.unit,
    usage_quantity:l.quantityRule?.mode==='PER_CARTON' || l.unitsPerCarton==='' ? null : l.unitsPerCarton,
    quantity_rule:reusableQuantityRule(l.quantityRule),
    net_weight_kg:l.netWeight==null||l.netWeight===''?null:Number(l.netWeight),
    gross_weight_kg:l.grossWeight==null||l.grossWeight===''?null:Number(l.grossWeight),
  }))
}

// Append, never insert or reindex: retained carton-line references keep their
// original meaning. A missing required box stays an empty slot for manual review.
export function keepRequiredBoxes<T>(lines:T[], required:T[], kind:(line:T)=>string, paired:(line:T)=>boolean):T[] {
  const boxKind=(line:T)=>isOuter(kind(line))?'外箱':kind(line)
  const present=new Set(lines.filter(line=>!paired(line)).map(boxKind))
  return [...lines,...required.filter(line=>!present.has(boxKind(line)))]
}
