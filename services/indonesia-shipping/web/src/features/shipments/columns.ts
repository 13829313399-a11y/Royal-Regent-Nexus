import { mergedFieldEditable } from '../../utils/shipmentMergedEditor'
import { isShipmentCountUnit } from '../../utils/shipmentDeclaration'
import type { ShipmentContext } from './types'
import type { SheetColumn } from '../../components/shipmentSheetGeometry'
export const sheetColumns: (SheetColumn & { title: string; resizable?: boolean })[] = [
  {
    title: '序号',
    width: 50,
    fixed: 'left',
  },
  {
    title: '出库来源',
    width: 158,
  },
  {
    title: '图片',
    width: 80,
  },
  {
    title: '物料ID',
    width: 100,
  },
  {
    title: '产品中文名称',
    width: 160,
    fixed: 'left',
  },
  {
    title: '货号',
    width: 100,
    fixed: 'left',
  },
  {
    title: '中国HSCODE',
    width: 150,
  },
  {
    title: '印尼HSCODE',
    width: 140,
  },
  {
    title: '套公式名称栏',
    width: 150,
  },
  {
    title: '产品英文名称',
    width: 160,
  },
  {
    title: '规格',
    width: 110,
  },
  {
    title: '类别',
    width: 150,
  },
  {
    title: '申报单位',
    width: 130,
  },
  {
    title: '申报数量',
    width: 120,
  },
  {
    title: '送货数量',
    width: 120,
  },
  {
    title: '数量单位',
    width: 80,
  },
  {
    title: '毛重总重',
    width: 90,
  },
  {
    title: '净重总重',
    width: 90,
  },
  {
    title: '立方数/每箱',
    width: 100,
  },
  {
    title: '总立方数',
    width: 90,
  },
  {
    title: '产品用途',
    width: 140,
  },
  {
    title: '合同号码',
    width: 180,
  },
  {
    title: '合同日期',
    width: 155,
  },
  {
    title: '发票号',
    width: 180,
  },
  {
    title: '发票日期',
    width: 155,
  },
  {
    title: '发票单价',
    width: 120,
  },
  {
    title: '金额',
    width: 90,
  },
  {
    title: '供应商',
    width: 160,
  },
  {
    title: '采购单日期',
    width: 160,
  },
  {
    title: '采购单号',
    width: 160,
  },
  {
    title: '采购单价',
    width: 178,
  },
  {
    title: '币种',
    width: 90,
  },
  {
    title: '采购金额',
    width: 112,
  },
  {
    title: '报关出口公司',
    width: 240,
  },
  {
    title: '提单抬头',
    width: 180,
  },
  {
    title: '箱数',
    width: 90,
  },
  {
    title: '每箱数量',
    width: 190,
  },
  {
    title: '卡板',
    width: 140,
  },
  {
    title: '箱号',
    width: 120,
  },
  {
    title: '长',
    width: 90,
  },
  {
    title: '宽',
    width: 90,
  },
  {
    title: '高',
    width: 90,
  },
  {
    title: '物料编码',
    width: 135,
  },
  {
    title: '每箱重量',
    width: 100,
  },
  {
    title: '称重数量',
    width: 100,
  },
  {
    title: '单个毛重',
    width: 100,
  },
  {
    title: '单个净重',
    width: 100,
  },
  {
    title: '操作',
    resizable: false,
    width: 44,
    fixed: 'right',
  },
]
export function sheetPermissions(workspace: ShipmentContext) {
  const { readOnly, consolidatedItems, matMap } = workspace
  return {
    editableAt: (row: number, field: string) => {
      if (readOnly || field === 'price') return false
      const item = consolidatedItems[row]
      const material = item?.material_id != null ? matMap.get(item.material_id) : undefined
      return mergedFieldEditable(item, field) && (field !== 'kg' || !isShipmentCountUnit(material?.unit_kg))
    },
    extraEditorAt: (row: number, col: number) =>
      !readOnly &&
      (col === 3
        ? !consolidatedItems[row]?.material_id && !consolidatedItems[row]?.material_snapshot
        : col === 11 &&
          !consolidatedItems[row]?.outbound_id &&
          consolidatedItems[row]?.material_id != null &&
          matMap.has(consolidatedItems[row].material_id)),
  }
}
