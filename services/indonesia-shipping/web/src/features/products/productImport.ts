import type { EngineeringImportResult } from '../../utils/engineeringImport'
import type { Material, Dictionaries } from '../../api/client'
import { materialCustomsCompany } from '../../utils/supplierProfiles'
import { currentProductionFactory } from '../../deployment'
import { toast } from '../../components/ui/toast'
export async function readEngineering(file: File, dicts: Dictionaries) {
  const { importEngineeringFile } = await import('../../utils/engineeringImport')
  return importEngineeringFile(file, { hsDict: dicts.hs, productionFactory: currentProductionFactory() })
}

export async function uploadEngineeringImages(r: EngineeringImportResult) {
  // 内嵌图片(dataURL) → 上传换 image_id（物料用 image_id；排模件直接把 image 换成 image_id 字符串）
  const matImg = r.materials.filter((m) => m.image?.startsWith('data:'))
  const partImg = r.moldings.flatMap((md) => md.parts ?? []).filter((p) => p.image?.startsWith('data:'))
  if (matImg.length || partImg.length) {
    const { uploadImageDataUrl } = await import('../../utils/imageUpload')
    const results = await Promise.all([
      ...matImg.map(async (m) => {
        const id = await uploadImageDataUrl(m.image!)
        if (id) m.image_id = id
        delete m.image
        return id
      }),
      ...partImg.map(async (p) => {
        const id = await uploadImageDataUrl(p.image!)
        p.image = id || undefined
        return id
      }),
    ])
    const failures = results.filter((id) => !id).length
    if (failures)
      toast.warning(`已上传 ${results.length - failures} 张图片，另有 ${failures} 张上传失败，请核对后补图`)
    else toast.info(`已上传物料图片 ${matImg.length} 张、排模件图片 ${partImg.length} 张`)
  }
}
export async function readMaterialWorkbook(
  file: File,
  productCode: string,
  dicts: Dictionaries,
): Promise<Material[]> {
  const XLSX = await import('xlsx')
  const buf = await file.arrayBuffer()
  const wb = XLSX.read(buf, { type: 'array' })
  const ws = wb.Sheets[wb.SheetNames[0]]
  if (!ws) throw new Error('Excel 无数据')
  const arr = XLSX.utils.sheet_to_json<any>(ws, { defval: '' })
  // Only identifiers use Excel's displayed text; keep raw numeric values for weights and quantities.
  const displayedRows = XLSX.utils.sheet_to_json<any>(ws, { defval: '', raw: false })
  const norm = (k: string) => k.replace(/\s+/g, '').toLowerCase()
  const pick = (row: any, names: string[]) => {
    for (const n of names) for (const k of Object.keys(row)) if (norm(k) === norm(n)) return row[k]
    return undefined
  }
  return arr
    .map((r, rowIndex): Material => {
      const number = (names: string[]) => {
        const value = pick(r, names)
        if (value == null || String(value).trim() === '') return undefined
        const result = Number(value)
        if (!Number.isFinite(result)) throw new Error(`${names[0]}不是有效数值：${value}`)
        return result
      }
      const nameZh = String(pick(r, ['中文名', '名称', 'namezh', 'name_zh']) ?? '')
      const importedNameEn = String(pick(r, ['英文名', 'nameen', 'name_en']) ?? '')
      return {
        product_code: productCode,
        item_no: String(pick(r, ['料号', 'itemno', 'item_no']) ?? ''),
        name_zh: nameZh,
        name_en: importedNameEn,
        spec: String(pick(r, ['规格', 'spec']) ?? ''),
        category: String(pick(r, ['类别', 'category']) ?? ''),
        material_code: String(
          pick(displayedRows[rowIndex] || r, ['物料编码', '物料编号', 'materialcode', 'material_code']) ?? '',
        ).trim(),
        supplier: String(pick(r, ['供应商', 'supplier']) ?? ''),
        customs_company: String(pick(r, ['报关公司', 'customs', 'customscompany', 'customs_company']) ?? ''),
        hs_cn: String(pick(r, ['HSCN', '中国HS', 'hs_cn']) ?? ''),
        hs_id: String(pick(r, ['HSID', '印尼HS', 'hs_id']) ?? ''),
        unit_kg: String(pick(r, ['单位', 'unit', 'unitkg', 'unit_kg']) ?? ''),
        gross_per_pc: number(['毛重/件', '毛重', 'grossperpc']),
        net_per_pc: number(['净重/件', '净重', 'netperpc']),
        length: number(['长', 'length']),
        width: number(['宽', 'width']),
        height: number(['高', 'height']),
        qty_per_carton: number(['件/箱', '装箱量', 'qtypercarton']),
        weight_per_carton: number(['箱重', 'weightpercarton']),
        active: true,
        usage_qty: number(['用量', 'usage', 'usageqty', 'usage_qty']),
      }
    })
    .filter((m) => m.name_zh || m.item_no || m.material_code)
    .map((material) => ({
      ...material,
      supplier: material.supplier,
      customs_company: materialCustomsCompany(material, dicts.suppliers),
    }))
}
