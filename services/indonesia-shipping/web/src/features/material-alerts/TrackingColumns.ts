import {
  materialTrackingCategory,
  materialTrackingSteps,
  type MaterialTrackingFilters,
  type TrackingRangeField,
} from '../../utils/materialTrackingFilters'
import { statusMeta, type AlertItem } from './MaterialAlertsDomain'

export type MultipleField = 'suppliers' | 'categories' | 'steps' | 'risks'
export interface TrackingColumn {
  title: string
  text?: ['productKeyword' | 'orderKeyword', string]
  choices?: [MultipleField, string][]
  numbers?: [TrackingRangeField, string][]
  date?: 'accepted' | 'due'
}

export const trackingColumns = {
  risk: { title: '风险', choices: [['risks', '风险']] },
  product: {
    title: '货号 / 物料',
    text: ['productKeyword', '货号物料'],
    choices: [
      ['suppliers', '供应商或车间'],
      ['categories', '物料类别'],
    ],
  },
  progress: {
    title: '流程 / 完成率',
    choices: [['steps', '流程状态']],
    numbers: [['completion', '完成率（%）']],
  },
  order: { title: '对应订单', text: ['orderKeyword', '对应订单号'], numbers: [['order_count', '订单张数']] },
  accepted: { title: '最早接单日', date: 'accepted' },
  lead: {
    title: '周期/产能',
    numbers: [
      ['lead_days', '交货周期（天）'],
      ['capacity_per_day', '日产能'],
    ],
  },
  due: { title: '最早应交日', date: 'due' },
  required: { title: '订单需求', numbers: [['required_qty', '需求数量']] },
  ordered: { title: '已采购/已排产', numbers: [['ordered_qty', '采购/排产数量']] },
  stock: {
    title: '入库 / 出库 / 库存',
    numbers: [
      ['received_qty', '入库数量'],
      ['outbound_qty', '出库数量'],
      ['available_qty', '实际库存'],
    ],
  },
  shortage: {
    title: '欠数',
    numbers: [
      ['purchase_shortage_qty', '采购/排产欠数'],
      ['receipt_shortage_qty', '入库欠数'],
      ['outbound_shortage_qty', '出库欠数'],
    ],
  },
} satisfies Record<string, TrackingColumn>

export function trackingOptions(rows: AlertItem[]) {
  const options = (values: string[], empty: string) =>
    [...new Set(values)]
      .sort((a, b) => a.localeCompare(b, 'zh-CN'))
      .map((value) => ({ value, label: value || empty }))
  return {
    risks: Object.entries(statusMeta).map(([value, meta]) => ({ value, label: meta.text })),
    suppliers: options(
      rows.map((row) => (row.supplier || '').trim()),
      '未填写供应商/车间',
    ),
    categories: options(rows.map(materialTrackingCategory), '未分类'),
    steps: options(
      rows.flatMap((row) => materialTrackingSteps(row.workflow_status)),
      '未填写状态',
    ),
  }
}

export function clearTrackingColumn(filters: MaterialTrackingFilters, column: TrackingColumn) {
  const ranges = { ...filters.columns?.ranges }
  for (const [field] of column.numbers || []) delete ranges[field]
  const result = { ...filters, columns: { ...filters.columns, ranges } }
  for (const [field] of column.choices || []) delete result[field]
  if (column.text) delete result.columns[column.text[0]]
  if (column.date === 'accepted') delete result.columns.acceptedRange
  if (column.date === 'due') {
    delete result.dueFrom
    delete result.dueTo
  }
  return result
}
