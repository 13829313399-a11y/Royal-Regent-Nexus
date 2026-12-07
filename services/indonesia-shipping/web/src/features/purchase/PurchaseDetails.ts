import { type VNodeChild } from 'vue'
import { node, Panel, Stack, StatusTag } from '../orders/controls'
import { STATUS, type PoItem, type PoSummary } from './PurchaseDomain'
export function FillablePurchaseCell({
  rowIndex,
  field,
  onFill,
  onFillToEnd,
  children,
}: {
  rowIndex: number
  field: keyof PoItem
  onFill: (sourceIndex: number, targetIndex: number, field: keyof PoItem) => void
  onFillToEnd: (sourceIndex: number, field: keyof PoItem) => void
  children: VNodeChild
}) {
  return node(
    'div',
    {
      class: 'purchase-fillable-cell',
      onDragover: (event) => {
        if (event.dataTransfer.types.includes('application/x-purchase-fill')) event.preventDefault()
      },
      onDrop: (event) => {
        event.preventDefault()
        try {
          const payload = JSON.parse(event.dataTransfer.getData('application/x-purchase-fill'))
          if (payload.field === field) onFill(Number(payload.rowIndex), rowIndex, field)
        } catch {
          /* 忽略其它拖动内容 */
        }
      },
    },
    children,
    node(
      'button',
      {
        type: 'button',
        class: 'purchase-fill-handle',
        draggable: true,
        role: 'button',
        'aria-label': '复制到下面全部行',
        title: '点击复制到下面全部行；拖动可复制到指定行',
        onClick: (event) => {
          event.preventDefault()
          event.stopPropagation()
          onFillToEnd(rowIndex, field)
        },
        onDragstart: (event) => {
          event.dataTransfer.effectAllowed = 'copy'
          event.dataTransfer.setData('application/x-purchase-fill', JSON.stringify({ rowIndex, field }))
        },
      },
      '↓',
    ),
  )
}
export function Field({ label, children }: { label: string; children: VNodeChild }) {
  return node(
    'label',
    { style: { display: 'flex', flexDirection: 'column', gap: 4 } },
    node('span', { style: { fontSize: 12, color: '#666' } }, label),
    children,
  )
}
export function StatsView({
  rows,
  filtered,
  statsByStatus,
}: {
  rows: PoSummary[]
  filtered: PoSummary[]
  statsByStatus: Map<string, number>
}) {
  const totalAmount = rows.reduce((s, r) => s + (r.total_amount ?? 0), 0)
  const filteredAmount = filtered.reduce((s, r) => s + (r.total_amount ?? 0), 0)
  const totalItems = rows.reduce((s, r) => s + (r.item_count ?? 0), 0)
  const suppliers = new Set(rows.map((r) => r.supplier).filter(Boolean))
  return node(
    Stack,
    { direction: 'vertical', style: { width: '100%' }, size: 'middle' },
    node(
      Panel,
      { size: 'small', title: '全库' },
      node(
        'div',
        { style: { display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8 } },
        node('div', null, ' PO 总张数:', node('b', null, rows.length)),
        node('div', null, ' 供应商数:', node('b', null, suppliers.size)),
        node('div', null, ' 明细行数:', node('b', null, totalItems)),
        node('div', null, ' 金额合计:', node('b', null, totalAmount.toFixed(2))),
      ),
    ),
    node(
      Panel,
      { size: 'small', title: '按状态' },
      node(
        'div',
        { style: { display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8 } },
        STATUS.map((s) =>
          node(
            'div',
            { key: s.value },
            node(StatusTag, { color: s.color }, s.label),
            node('b', null, statsByStatus.get(s.value) ?? 0),
            ' 张',
          ),
        ),
      ),
    ),
    node(
      Panel,
      { size: 'small', title: '当前筛选' },
      node(
        'div',
        { style: { display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8 } },
        node('div', null, '过滤后张数:', node('b', null, filtered.length)),
        node('div', null, '过滤后金额:', node('b', null, filteredAmount.toFixed(2))),
      ),
    ),
  )
}
