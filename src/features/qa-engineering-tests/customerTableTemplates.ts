import { QA_VERDICT_LABEL, displayStatusMeta, testTypeDefinition } from './catalog'
import type { QaEngineeringTest } from './types'

export interface CustomerTableColumn {
  key: string
  label: string
}

export interface CustomerTableTemplate {
  id: string
  name: string
  description: string
  columns: CustomerTableColumn[]
}

export const CUSTOMER_TABLE_TEMPLATES: readonly CustomerTableTemplate[] = [
  {
    id: 'zuru',
    name: 'ZURU',
    description: '客户版报告：PO、报告号与判定列优先',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'po', label: 'PO号' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '样品名称' },
      { key: 'batch', label: '批次' },
      { key: 'type', label: '测试类型' },
      { key: 'stage', label: '阶段' },
      { key: 'standard', label: '测试标准' },
      { key: 'verdict', label: '判定' },
      { key: 'reportNo', label: '报告号' },
      { key: 'dueDate', label: '要求完成' },
    ],
  },
  {
    id: 'wmc',
    name: 'WMC',
    description: '客户版报告：测试日期、不良描述与负责人',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'customer', label: '客户' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '品名' },
      { key: 'type', label: '测试项目' },
      { key: 'date', label: '测试日期' },
      { key: 'verdict', label: '判定' },
      { key: 'note', label: '不良描述' },
      { key: 'owner', label: '负责人' },
    ],
  },
  {
    id: 'wmu',
    name: 'WMU',
    description: '订单对照版：订单号、数量与结论',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'po', label: '订单号' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '产品' },
      { key: 'quantity', label: '数量' },
      { key: 'type', label: '测试类别' },
      { key: 'stage', label: '测试阶段' },
      { key: 'standard', label: '标准' },
      { key: 'verdict', label: '结论' },
      { key: 'dueDate', label: '日期' },
    ],
  },
  {
    id: 'yinhui',
    name: '银辉',
    description: '银辉客户专用表：项目号与报告号优先',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'po', label: '项目号' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '产品' },
      { key: 'batch', label: '批次' },
      { key: 'type', label: '测试项目' },
      { key: 'stage', label: '测试阶段' },
      { key: 'standard', label: '测试标准' },
      { key: 'verdict', label: '判定' },
      { key: 'reportNo', label: '报告号' },
      { key: 'dueDate', label: '日期' },
    ],
  },
  {
    id: '360',
    name: '360',
    description: '360 项目专用表：阶段、结果与负责人',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'po', label: '项目' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '样品' },
      { key: 'type', label: '测试类型' },
      { key: 'stage', label: '阶段' },
      { key: 'standard', label: '标准' },
      { key: 'verdict', label: '结果' },
      { key: 'owner', label: '负责人' },
      { key: 'dueDate', label: '日期' },
    ],
  },
  {
    id: 'disney',
    name: '迪士尼',
    description: '迪士尼客户专用表：PO、批次与报告号',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'po', label: 'PO号' },
      { key: 'sku', label: '货号' },
      { key: 'sample', label: '产品' },
      { key: 'batch', label: '批次' },
      { key: 'type', label: '测试项目' },
      { key: 'standard', label: '标准' },
      { key: 'verdict', label: '判定' },
      { key: 'reportNo', label: '报告号' },
      { key: 'dueDate', label: '日期' },
    ],
  },
  {
    id: 'internal',
    name: '内部 QA',
    description: '内部台账：测试单号、状态与负责人',
    columns: [
      { key: 'index', label: '序号' },
      { key: 'id', label: '测试单号' },
      { key: 'stage', label: '阶段' },
      { key: 'type', label: '类型' },
      { key: 'sample', label: '样品' },
      { key: 'batch', label: '批次' },
      { key: 'standard', label: '标准' },
      { key: 'status', label: '状态' },
      { key: 'verdict', label: '判定' },
      { key: 'owner', label: '负责人' },
      { key: 'date', label: '完成日期' },
    ],
  },
]

export function customerTemplate(id: string): CustomerTableTemplate {
  return CUSTOMER_TABLE_TEMPLATES.find(template => template.id === id) ?? CUSTOMER_TABLE_TEMPLATES[0]!
}

export function customerTableCell(
  record: QaEngineeringTest,
  key: string,
  index: number,
): string {
  switch (key) {
    case 'index': return String(index + 1)
    case 'id': return record.id
    case 'po': return record.requestNo
    case 'customer': return record.sample.customer
    case 'sku': return record.sample.sku
    case 'sample': return record.sample.name
    case 'batch': return record.sample.batch
    case 'quantity': return String(record.sample.quantity)
    case 'type': return testTypeDefinition(record.type).name
    case 'stage': return record.stage
    case 'standard': return record.standard
    case 'status': return displayStatusMeta(record).label
    case 'verdict': return record.verdict ? QA_VERDICT_LABEL[record.verdict] : '未判定'
    case 'owner': return record.owner
    case 'dueDate': return record.dueDate
    case 'date': return record.archivedAt ?? record.dueDate
    case 'reportNo': return record.reportNo ?? '—'
    case 'note': return record.returnReason ?? ''
    default: return ''
  }
}
