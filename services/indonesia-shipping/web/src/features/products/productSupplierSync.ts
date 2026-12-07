import { shallowRef } from 'vue'
import {
  api,
  type Dictionaries,
  type Material,
  type Molding,
  type Product,
  type SupplierDict,
} from '../../api/client'
import { materialCustomsCompany, supplierCustomsCompany } from '../../utils/supplierProfiles'
import { toast } from '../../components/ui/toast'
import { askConfirm } from '../../components/ui/confirm'

export function productDictionary(load = async () => (await api.get<Dictionaries>('/dictionaries')).data) {
  const dictionaries = shallowRef<Dictionaries>({ hs: [], suppliers: [], translations: [] })
  let generation = 0
  async function refresh() {
    const request = ++generation
    try {
      const d = await load()
      if (request === generation)
        dictionaries.value = { hs: d.hs || [], suppliers: d.suppliers || [], translations: d.translations || [] }
    } catch {
      /* 保留最近成功读取或已提交的档案 */
    }
  }
  function committed(profile: SupplierDict) {
    generation++
    const current = dictionaries.value
    const matches = (entry: SupplierDict) =>
      profile.id != null
        ? entry.id === profile.id
        : entry.keyword.trim().toLocaleLowerCase() === profile.keyword.trim().toLocaleLowerCase()
    dictionaries.value = {
      ...current,
      suppliers: current.suppliers.some(matches)
        ? current.suppliers.map((e) => (matches(e) ? { ...e, ...profile } : e))
        : [...current.suppliers, profile],
    }
    return refresh()
  }
  return { dictionaries, refresh, committed }
}
export function linkSavedProfile(row: Material, profile: SupplierDict): Material {
  return {
    ...row,
    supplier: profile.keyword?.trim() || profile.full,
    customs_company: supplierCustomsCompany(profile),
  }
}
export function materialPayload(materials: Material[], suppliers: SupplierDict[]) {
  return materials.map((m) => ({
    ...(m.id != null ? { id: m.id } : {}),
    itemNo: m.item_no ?? '',
    nameZh: m.name_zh ?? '',
    nameEn: m.name_en ?? '',
    spec: m.spec ?? '',
    category: m.category ?? '',
    materialCode: m.material_code ?? '',
    hsCN: m.hs_cn ?? '',
    hsID: m.hs_id ?? '',
    supplier: m.supplier || '',
    customsCompany: materialCustomsCompany(m, suppliers),
    unitKg: m.unit_kg ?? 'KGM',
    grossPerPc: m.gross_per_pc ?? 0,
    netPerPc: m.net_per_pc ?? 0,
    length: m.length ?? 0,
    width: m.width ?? 0,
    height: m.height ?? 0,
    qtyPerCarton: m.qty_per_carton ?? 0,
    weightPerCarton: m.weight_per_carton ?? 0,
    imageId: m.image_id ?? null,
    active: m.active !== false,
    usage_qty: m.usage_qty ?? 1,
  }))
}
function supplierChanges(materials: Material[], original: Material[], suppliers: SupplierDict[]) {
  const originalById = new Map(original.filter((m) => m.id != null).map((m) => [Number(m.id), m]))
  return materials
    .filter(
      (m) =>
        String(m.supplier || '').trim() &&
        (m.id == null ||
          String(originalById.get(Number(m.id))?.supplier || '').trim() !== String(m.supplier).trim()),
    )
    .map((m) => {
      const previous = m.id != null ? originalById.get(Number(m.id)) : undefined
      return {
        supplier: String(m.supplier || '').trim(),
        previousSupplier: String(previous?.supplier || '').trim(),
        customs: materialCustomsCompany(m, suppliers),
        previousCustoms: previous ? materialCustomsCompany(previous, suppliers) : '',
      }
    })
}
export const productEndpoint = (code: string) => '/products/by-code?code=' + encodeURIComponent(code)
export async function saveProductDetail(
  originalCode: string,
  product: Product,
  moldings: Molding[],
  materials: Material[],
  original: Material[],
  suppliers: SupplierDict[],
  productSaved: () => void,
) {
  const code = product.code.trim()
  await api.put(productEndpoint(originalCode), {
    code,
    name: product.name ?? '',
    customer: product.customer ?? '',
    ...(product.hs_cn != null ? { hs_cn: product.hs_cn } : {}),
    ...(product.hs_id != null ? { hs_id: product.hs_id } : {}),
    moldings,
  })
  productSaved()
  const { data: materialSave } = await api.put('/materials/bulk/by-code?code=' + encodeURIComponent(code), {
    materials: materialPayload(materials, suppliers),
  })
  const entries = supplierChanges(materials, original, suppliers)
  let supplierAdded = 0
  if (entries.length) {
    try {
      const { data } = await api.post('/dictionaries/suppliers/sync', { entries, confirmChanges: false })
      supplierAdded = Number(data?.added) || 0
      const conflicts: Array<{ keyword?: string; savedFull?: string; enteredFull?: string }> = Array.isArray(
        data?.conflicts,
      )
        ? data.conflicts
        : []
      if (
        conflicts.length &&
        (await askConfirm({
          title: '确认更新供应商汇总',
          description: conflicts
            .map(
              (c, i) =>
                (c.keyword || c.savedFull || '供应商 ' + (i + 1)) +
                '：' +
                (c.savedFull || '（空）') +
                ' → ' +
                (c.enteredFull || '（空）'),
            )
            .join('\n'),
          confirmLabel: '确认并更新汇总',
          cancelLabel: '仅保存货号，不改汇总',
        }))
      ) {
        const { data: confirmed } = await api.post('/dictionaries/suppliers/sync', {
          entries,
          confirmChanges: true,
        })
        toast.success('已确认更新 ' + (Number(confirmed?.updated) || 0) + ' 条供应商汇总资料')
      }
    } catch {
      toast.warning('货号已保存，但供应商汇总同步失败')
    }
  }
  const conflicts = Array.isArray(materialSave?.translation_conflicts) ? materialSave.translation_conflicts : []
  const unitLinksUpdated = Number(materialSave?.unit_links_updated) || 0
  if (conflicts.length) {
    toast.warning(
      `已保存${unitLinksUpdated ? `，已同步 ${unitLinksUpdated} 行采购走货单位` : ''}；${conflicts.length} 个中文名存在不同英文译法，翻译字典保留原译文，请到字典库确认`,
    )
  } else if (materialSave?.translation_learned > 0) {
    toast.success(
      `已保存，并记住 ${materialSave.translation_learned} 个英文译名${unitLinksUpdated ? `，同步 ${unitLinksUpdated} 行采购走货单位` : ''}`,
    )
  } else if (unitLinksUpdated > 0) {
    toast.success(`已保存，并同步 ${unitLinksUpdated} 行采购走货单位`)
  } else {
    toast.success(`已保存${supplierAdded ? `，供应商汇总自动新增 ${supplierAdded} 家` : ''}`)
  }
}
