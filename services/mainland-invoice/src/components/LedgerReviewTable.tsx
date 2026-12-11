import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'

const labels = {
  generated: '按生成票填充',
  repaired: '补齐空格',
  fallback: '沿用左侧原额',
  kept: '已完整保留',
  blocked: '未填待核对',
  overwritten: '覆盖重填',
}
export type LedgerReviewRow = {
  sheet: string
  row: number
  invoiceNo: string
  status: keyof typeof labels
  reason: string
  leftUsd: number | null
  amount: number | null
  total?: number | null
  needsReview?: boolean
}
const isReview = (row: LedgerReviewRow) => row.needsReview || row.status === 'fallback' || row.status === 'blocked'
const amountFormat = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const money = (value: number | null | undefined) => value == null ? '—' : amountFormat.format(value)
const pageSize = 25

export function LedgerReviewTable({ rows }: { rows: LedgerReviewRow[] }) {
  const title = useId()
  const [filter, setFilter] = useState(rows.some(isReview) ? 'review' : 'changed')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const count = rows.filter(isReview).length
  const filtered = rows.filter(row => {
    if (!row.invoiceNo.toUpperCase().includes(query.trim().toUpperCase())) return false
    if (filter === 'all') return true
    if (filter === 'review') return isReview(row)
    if (filter === 'changed') return row.status !== 'kept' && row.status !== 'blocked'
    return row.status === filter
  })
  const last = Math.max(0, Math.ceil(filtered.length / pageSize) - 1)
  const active = Math.min(page, last)
  const visible = filtered.slice(active * pageSize, (active + 1) * pageSize)
  return (
    <section aria-labelledby={title} className="overflow-hidden rounded-lg border border-neutral-200 bg-white">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-neutral-200 px-3 py-3">
        <div>
          <h3 id={title} className="text-sm font-semibold text-neutral-900">回填核对明细</h3>
          <p className="mt-1 text-xs text-neutral-600">{rows.length} 行已检查，{count} 行需核对</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-xs text-neutral-700">
            <span className="mb-1 block">发票号</span>
            <input type="search" value={query} placeholder="输入票号查找"
              className="h-9 w-36 rounded-md border border-neutral-300 px-2 text-sm"
              onChange={event => { setQuery(event.target.value); setPage(0) }} />
          </label>
          <label className="text-xs text-neutral-700">
            <span className="mb-1 block">查看范围</span>
            <select value={filter} onChange={event => { setFilter(event.target.value); setPage(0) }}
              className="h-9 max-w-full rounded-md border border-neutral-300 bg-white px-2 text-sm">
              <option value="review">需核对</option>
              <option value="changed">本次填充</option>
              <option value="repaired">补齐空格</option>
              <option value="fallback">沿用左侧原额</option>
              <option value="blocked">未填待核对</option>
              <option value="all">全部检查行</option>
            </select>
          </label>
        </div>
      </div>
      {visible.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[690px] text-xs">
            <thead className="border-b border-neutral-200 bg-neutral-50 text-left text-neutral-700">
              <tr>
                <th scope="col" className="p-2.5">发票号</th>
                <th scope="col" className="p-2.5">台账位置</th>
                <th scope="col" className="p-2.5 text-right">左侧 USD</th>
                <th scope="col" className="p-2.5 text-right">生成票合计</th>
                <th scope="col" className="p-2.5 text-right">右侧 USD</th>
                <th scope="col" className="p-2.5">处理结果</th>
              </tr>
            </thead>
            <tbody>
              {visible.map(row => (
                <tr key={row.sheet + ':' + row.row} className="border-b border-neutral-100 align-top last:border-0">
                  <th scope="row" className="p-2.5 text-left font-mono font-semibold">{row.invoiceNo}</th>
                  <td className="whitespace-nowrap p-2.5 text-neutral-700">{row.sheet}<br />第 {row.row} 行</td>
                  <td className="whitespace-nowrap p-2.5 text-right tabular-nums">{money(row.leftUsd)}</td>
                  <td className="whitespace-nowrap p-2.5 text-right tabular-nums">{money(row.total)}</td>
                  <td className="whitespace-nowrap p-2.5 text-right font-medium tabular-nums">{money(row.amount)}</td>
                  <td className="min-w-[180px] p-2.5">
                    <div className={isReview(row) ? 'font-semibold text-amber-800' : 'font-medium text-neutral-800'}>{labels[row.status]}</div>
                    <div className="mt-1 text-neutral-700">{row.reason}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="px-3 py-4 text-sm text-neutral-600">当前条件没有符合的记录。</p>}
      {filtered.length > pageSize && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-neutral-200 px-3 py-2 text-xs text-neutral-700">
          <span aria-live="polite">{active * pageSize + 1}–{active * pageSize + visible.length} 行，共 {filtered.length} 行</span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={active === 0} onClick={() => setPage(active - 1)}>上一页</Button>
            <Button variant="outline" size="sm" disabled={active === last} onClick={() => setPage(active + 1)}>下一页</Button>
          </div>
        </div>
      )}
    </section>
  )
}
