import type { PurchaseMaterialChoice } from '../../utils/purchaseMaterialSelection'
// Display fields shared by the picker header and its row cells.
export const materialColumns = [
  { key: 'supplier', label: '供应商' },
  { key: 'name_zh', label: '物料名称' },
  { key: 'material_code', label: '物料编码' },
  { key: 'spec', label: '规格' },
  { key: 'category', label: '类别' },
] as const
export const materialKey = (row: PurchaseMaterialChoice) => row.key
