import dayjs from 'dayjs'
import { computed, defineComponent, Fragment, shallowRef, watch } from 'vue'
import { api } from '../../api/client'
import { sessionFingerprint } from '../../auth/permissions'
import { useAuth } from '../../auth/useAuth'
import SchedulePoTrackingDrawer from '../../components/SchedulePoTrackingDrawer.vue'
import type { TrackingSelection } from './poTracking'
import { toast } from '../../components/ui/toast'
import { purchaseItemCodes } from '../../utils/purchaseCustoms'
import {
  scheduleActualProduction,
  scheduleAutoPlaced,
  scheduleManualPlaced,
  scheduleProductionOverride,
  schedulePurchasePlaced,
  toggleScheduleManual,
} from '../../utils/scheduleLineStatus'
import {
  Blank,
  GridFoot,
  Hint,
  node,
  OrderGrid,
  SearchField,
  Stack,
  StatusTag,
  ViewTabs,
} from '../orders/controls'
import { editable } from '../orders/form'
import {
  FX_PER_USD,
  placedKeyOf,
  safeParse,
  schedKeyOf,
  significantChangedDiff,
  type Diff,
  type SchedRow,
  type ScheduleDetail,
} from './SchedulesDomain'
export const DetailView = defineComponent({
  name: 'DetailView',
  props: ['detail'] as unknown as (keyof { detail: ScheduleDetail })[],
  setup(incoming) {
    const props = incoming as unknown as { detail: ScheduleDetail }
    const [placedKeysRef, setPlacedKeys] = editable<Set<string>>(new Set())
    const [manualKeysRef, setManualKeys] = editable<Set<string>>(new Set())
    const [productionPlacedPosRef, setProductionPlacedPos] = editable<Set<string>>(new Set())
    const [productionManualRef, setProductionManual] = editable<Map<string, boolean>>(new Map())
    const [productionDataLoadedRef, setProductionDataLoaded] = editable(false)
    const [matCostRef, setMatCost] = editable<Map<string, { cost: number; currency: string }>>(new Map())
    const [qRef, setQ] = editable('')
    const auth = useAuth()
    const canTrack = computed(() =>
      auth.canAccess('schedules') && auth.canAccess('purchase') &&
      auth.canAccess('outbound') && auth.canAccess('shipments'),
    )
    const tracking = shallowRef<TrackingSelection | null>(null)
    const showTracking = (selection: TrackingSelection) => {
      if (canTrack.value) tracking.value = selection
    }
    watch([() => props.detail.id, () => sessionFingerprint(auth.session.value)], () => {
      tracking.value = null
    })
    const view = computed(() => {
      const { detail } = props
      const message = toast
      const placedKeys = placedKeysRef.value
      const manualKeys = manualKeysRef.value
      const productionPlacedPos = productionPlacedPosRef.value
      const productionManual = productionManualRef.value
      const productionDataLoaded = productionDataLoadedRef.value
      const matCost = matCostRef.value
      const q = qRef.value
      const rawRows = (() => safeParse<SchedRow[]>(detail.raw_rows) ?? [])()
      const diff = (() => safeParse<Diff>(detail.diff_from_prev) ?? {})()
      const added = (() => diff.added ?? [])()
      const removed = (() => diff.removed ?? [])()
      const changed = (() => diff.changed ?? [])()
      const addedKeys = (() => new Set(added.map(schedKeyOf)))()
      const changedKeys = (() => new Set(changed.map((c) => schedKeyOf(c.to ?? c.from ?? {}))))()
      const changedFields = (() => {
        const m = new Map<string, Record<string, { from: any; to: any }>>()
        for (const c of changed) {
          m.set(schedKeyOf(c.to ?? c.from ?? {}), significantChangedDiff(c.from ?? {}, c.to ?? {}))
        }
        return m
      })()
      const matCostInfo = (r: SchedRow): { usd: number; orig: string } | null => {
        const m = matCost.get(r.code ?? '')
        if (!m || !(m.cost > 0)) return null
        const per = FX_PER_USD[m.currency] ?? FX_PER_USD['¥']
        return { usd: m.cost / per, orig: `${m.currency} ${m.cost.toFixed(3)}` }
      }
      const matCostTotalUsd = (() => {
        let s = 0
        for (const m of matCost.values())
          s += m.cost > 0 ? m.cost / (FX_PER_USD[m.currency] ?? FX_PER_USD['¥']) : 0
        return s
      })()
      async function toggleManual(r: SchedRow) {
        if (!r.orderNo || !r.code) {
          message.warning('该行缺少订单 PO 或货号，无法标记')
          return
        }
        const k = placedKeyOf(r)
        if (!k) {
          message.warning('请刷新排期后再标记')
          return
        }
        const removing = scheduleManualPlaced(r, manualKeys)
        const next = toggleScheduleManual(r, manualKeys)
        // 分开取消采购时，保留取消前的生产状态，之后可单独取消生产。
        const productionNext = new Map(productionManual)
        if (removing && isProductionPlaced(r) && !isActualProductionPlaced(r)) productionNext.set(k, true)
        setManualKeys(next)
        setProductionManual(productionNext)
        try {
          await Promise.all([
            api.put('/schedules/placed-manual', [...next]),
            api.put('/schedules/production-placed-manual', Object.fromEntries(productionNext)),
          ])
          message.success(next.has(k) ? '已标记已下单' : '已取消标记')
        } catch (e: any) {
          setManualKeys(manualKeys) // 回滚
          setProductionManual(productionManual)
          message.error('保存失败: ' + (e?.message ?? e))
        }
      }
      const isAutoPlaced = (r: SchedRow) => scheduleAutoPlaced(r, placedKeys)
      const isPlaced = (r: SchedRow) => schedulePurchasePlaced(r, placedKeys, manualKeys)
      const isActualProductionPlaced = (r: SchedRow) => scheduleActualProduction(r, productionPlacedPos)
      const isProductionPlaced = (r: SchedRow) => {
        if (isActualProductionPlaced(r)) return true
        const override = scheduleProductionOverride(r, productionManual)
        return override ?? isPlaced(r)
      }
      async function toggleProductionManual(r: SchedRow) {
        if (!r.orderNo || !r.code) {
          message.warning('该行缺少订单 PO 或货号，无法标记')
          return
        }
        if (isActualProductionPlaced(r)) {
          message.warning('该订单 PO 已生成真实生产单，不能手动取消')
          return
        }
        const k = placedKeyOf(r)
        if (!k) {
          message.warning('请刷新排期后再标记')
          return
        }
        const nextValue = !isProductionPlaced(r)
        const next = new Map(productionManual)
        next.set(k, nextValue)
        setProductionManual(next)
        try {
          await api.put('/schedules/production-placed-manual', Object.fromEntries(next))
          message.success(nextValue ? '已标记生产已下' : '已取消生产标记')
        } catch (e: any) {
          setProductionManual(productionManual)
          message.error('保存失败: ' + (e?.message ?? e))
        }
      }
      function statusOf(r: SchedRow): 'new' | 'modified' | 'overdue' | 'normal' {
        const k = schedKeyOf(r)
        if (addedKeys.has(k)) return 'new'
        if (changedKeys.has(k)) return 'modified'
        // 导入超 7 天且仍未下单 → 红
        const ageDays = detail.upload_date ? dayjs().diff(dayjs(detail.upload_date), 'day') : 0
        if (ageDays > 7 && !isPlaced(r)) return 'overdue'
        return 'normal'
      }
      const placedCount = (() => rawRows.filter(isPlaced).length)()
      const productionPlacedCount = (() => rawRows.filter(isProductionPlaced).length)()
      const match = (r: SchedRow) => {
        if (!q) return true
        const s = q.toLowerCase()
        return [r.code, r.productName, r.orderNo, r.customerPO, r.endCustomer, r.customer, r.source].some((v) =>
          String(v ?? '')
            .toLowerCase()
            .includes(s),
        )
      }
      const fRows = rawRows.filter(match)
      const fUnplaced = rawRows.filter((r) => !isPlaced(r) && match(r))
      const fAdded = added.filter(match)
      const fRemoved = removed.filter(match)
      const fChanged = changed.filter((c) => match(c.to ?? c.from ?? {}))
      return {
        rawRows,
        diff,
        added,
        removed,
        changed,
        addedKeys,
        changedKeys,
        changedFields,
        message,
        placedKeys,
        setPlacedKeys,
        manualKeys,
        setManualKeys,
        productionPlacedPos,
        setProductionPlacedPos,
        productionManual,
        setProductionManual,
        productionDataLoaded,
        setProductionDataLoaded,
        matCost,
        setMatCost,
        matCostInfo,
        matCostTotalUsd,
        toggleManual,
        isAutoPlaced,
        isPlaced,
        isActualProductionPlaced,
        isProductionPlaced,
        toggleProductionManual,
        statusOf,
        placedCount,
        productionPlacedCount,
        q,
        setQ,
        match,
        fRows,
        fUnplaced,
        fAdded,
        fRemoved,
        fChanged,
        render: () =>
          node(
            Fragment,
            null,
            node(
              'div',
              { class: 'order-context' },
              node(StatusTag, { color: 'blue' }, '总订单 ' + rawRows.length),
              node(StatusTag, { color: 'green' }, '已排采购 ' + placedCount),
              node(StatusTag, { color: 'orange' }, '已排生产 ' + productionPlacedCount),
            ),
            node(SearchField, {
              allowClear: true,
              placeholder: '搜索 货号 / 品名 / 订单 PO / CUST PO / 第三客户',
              style: { maxWidth: 420, marginBottom: 12 },
              onChange: (e) => setQ(e.target.value),
              onSearch: setQ,
            }),
            node(ViewTabs, {
              items: [
                {
                  key: 'rows',
                  label: `本周明细 (${fRows.length}${placedCount ? ` · 采购已下 ${placedCount}` : ''}${productionPlacedCount ? ` · 生产已下 ${productionPlacedCount}` : ''})`,
                  children: node(SchedRowsTable, {
                    rows: fRows,
                    onTrack: canTrack.value ? showTracking : undefined,
                    statusOf: statusOf,
                    changedFields: changedFields,
                    isPlaced: isPlaced,
                    isAutoPlaced: isAutoPlaced,
                    onToggleManual: toggleManual,
                    isProductionPlaced: isProductionPlaced,
                    isActualProductionPlaced: isActualProductionPlaced,
                    productionDataLoaded: productionDataLoaded,
                    onToggleProductionManual: toggleProductionManual,
                    matCostInfo: matCostInfo,
                    matCostTotalUsd: matCostTotalUsd,
                  }),
                },
                {
                  key: 'unplaced',
                  label: `未下单 (${fUnplaced.length})`,
                  children:
                    fUnplaced.length === 0
                      ? node(Blank, { description: '暂无未下单排期' })
                      : node(SchedRowsTable, {
                          rows: fUnplaced,
                          onTrack: canTrack.value ? showTracking : undefined,
                          statusOf: statusOf,
                          changedFields: changedFields,
                          isPlaced: isPlaced,
                          isAutoPlaced: isAutoPlaced,
                          onToggleManual: toggleManual,
                          isProductionPlaced: isProductionPlaced,
                          isActualProductionPlaced: isActualProductionPlaced,
                          productionDataLoaded: productionDataLoaded,
                          onToggleProductionManual: toggleProductionManual,
                          matCostInfo: matCostInfo,
                          matCostTotalUsd: matCostTotalUsd,
                        }),
                },
                {
                  key: 'add',
                  label: `新增 (${fAdded.length})`,
                  children:
                    fAdded.length === 0
                      ? node(Blank, { description: '无新增' })
                      : node(SchedRowsTable, {
                          rows: fAdded,
                          onTrack: canTrack.value ? showTracking : undefined,
                          highlight: 'add',
                        }),
                },
                {
                  key: 'rm',
                  label: `删除 (${fRemoved.length})`,
                  children:
                    fRemoved.length === 0
                      ? node(Blank, { description: '无删除' })
                      : node(SchedRowsTable, { rows: fRemoved, highlight: 'rm' }),
                },
                {
                  key: 'chg',
                  label: `修改 (${fChanged.length})`,
                  children:
                    fChanged.length === 0
                      ? node(Blank, { description: '无修改' })
                      : node(ChangedTable, { changed: fChanged }),
                },
              ],
            }),
            node(SchedulePoTrackingDrawer, {
              scheduleId: detail.id,
              selection: canTrack.value ? tracking.value : null,
              onClose: () => {
                tracking.value = null
              },
            }),
          ),
      }
    })
    watch(
      [],
      (_now, _old, cleanup) => {
        const {
          rawRows,
          setPlacedKeys,
          setManualKeys,
          setProductionPlacedPos,
          setProductionManual,
          setProductionDataLoaded,
          setMatCost,
        } = view.value
        const dispose = (() => {
          ;(async () => {
            try {
              const { data } =
                await api.get<{ tomy_po?: string; product_code?: string }[]>('/purchase/placed-keys')
              const set = new Set<string>()
              // 合并同名后 tomy_po 可能是 "o1; o2"、货号 "a / b"，拆开做交叉对，保证合并单也能匹配
              for (const x of data) {
                const pos = String(x.tomy_po || '')
                  .split(/\s*[;；]\s*/)
                  .map((s) => s.trim())
                  .filter(Boolean)
                const codes = purchaseItemCodes(
                  x.product_code,
                  rawRows.map((r) => r.code),
                )
                for (const po of pos) for (const c of codes) set.add(`${po}|${c}`)
              }
              setPlacedKeys(set)
            } catch {}
            try {
              const { data } = await api.get<string[]>('/schedules/placed-manual')
              setManualKeys(new Set(Array.isArray(data) ? data : []))
            } catch {}
            try {
              const { data } = await api.get<Record<string, boolean>>('/schedules/production-placed-manual')
              setProductionManual(new Map(Object.entries(data && typeof data === 'object' ? data : {})))
            } catch {}
            try {
              const { data } = await api.get<any[]>('/molding-pos/blob')
              const set = new Set<string>()
              for (const mpo of Array.isArray(data) ? data : []) {
                if (mpo.category === '车缝') continue
                for (const it of Array.isArray(mpo.items) ? mpo.items : []) {
                  const pos = String(it.orderNo || '')
                    .split(/\s*[;；]\s*/)
                    .map((s) => s.trim())
                    .filter(Boolean)
                  for (const po of pos) set.add(po)
                }
              }
              setProductionPlacedPos(set)
            } catch {
            } finally {
              setProductionDataLoaded(true)
            }
            try {
              const { data } = await api.get<{ code?: string; cost?: number; currency?: string }[]>(
                '/purchase/material-cost-by-code',
              )
              const m = new Map<string, { cost: number; currency: string }>()
              for (const x of data)
                if (x.code) m.set(x.code, { cost: Number(x.cost) || 0, currency: x.currency || '¥' })
              setMatCost(m)
            } catch {}
          })()
        })()
        if (typeof dispose === 'function') cleanup(dispose as () => void)
      },
      { immediate: true },
    )
    return () => view.value.render()
  },
})
export function SchedRowsTable({
  rows,
  onTrack,
  highlight,
  statusOf,
  changedFields,
  isPlaced,
  isAutoPlaced,
  isProductionPlaced,
  isActualProductionPlaced,
  productionDataLoaded,
  onToggleManual,
  onToggleProductionManual,
  matCostInfo,
  matCostTotalUsd,
}: {
  rows: SchedRow[]
  onTrack?: (selection: TrackingSelection) => void
  highlight?: 'add' | 'rm'
  statusOf?: (r: SchedRow) => 'new' | 'modified' | 'overdue' | 'normal'
  changedFields?: Map<string, Record<string, { from: any; to: any }>>
  isPlaced?: (r: SchedRow) => boolean
  isAutoPlaced?: (r: SchedRow) => boolean
  isProductionPlaced?: (r: SchedRow) => boolean
  isActualProductionPlaced?: (r: SchedRow) => boolean
  productionDataLoaded?: boolean
  onToggleManual?: (r: SchedRow) => void
  onToggleProductionManual?: (r: SchedRow) => void
  matCostInfo?: (r: SchedRow) => { usd: number; orig: string } | null
  matCostTotalUsd?: number
}) {
  function classOf(r: SchedRow): string {
    if (highlight === 'add') return 'sched-row-add'
    if (highlight === 'rm') return 'sched-row-rm'
    if (statusOf) {
      const s = statusOf(r)
      if (s === 'new') return 'sched-row-add'
      if (s === 'modified') return 'sched-row-mod'
      if (s === 'overdue') return 'sched-row-rm'
    }
    return ''
  }
  // 变动单元格醒目高亮（橙色），仅对该行实际变动的关键字段
  const diffOf = (r: SchedRow, field: string) => changedFields?.get(schedKeyOf(r))?.[field]
  const cellHi = (field: string) => (r: SchedRow) =>
    diffOf(r, field) ? { className: 'sched-cell-changed' as const } : {}
  // 改动单元格：显示新值 + tooltip 标出 原值→新值
  const cellTip =
    (field: string, fmt: (v: any) => any = (v) => v) =>
    (val: any, r: SchedRow) => {
      const d = diffOf(r, field)
      const shown = fmt(val)
      if (!d) return shown
      return node(Hint, { title: `原: ${d.from ?? '-'} → 新: ${d.to ?? '-'}` }, node('span', null, shown))
    }
  return node(
    Fragment,
    null,
    node(OrderGrid, {
      rowKey: (_, i) => String(i),
      size: 'small',
      dataSource: rows,
      pagination: { defaultPageSize: 50, showSizeChanger: true },
      rowClassName: (r) => classOf(r),
      scroll: { x: 1500 },
      columns: [
        { title: '#', width: 45, render: (_v, _r, i) => i + 1 },
        ...(isPlaced
          ? [
              {
                title: '下单状态',
                width: 380,
                fixed: 'left' as const,
                render: (_v: any, r: SchedRow) => {
                  const auto = isAutoPlaced?.(r)
                  const placed = isPlaced(r)
                  const productionPlaced = isProductionPlaced?.(r)
                  const actualProduction = isActualProductionPlaced?.(r)
                  return node(
                    Stack,
                    { size: 4 },
                    node(
                      Stack,
                      { size: 2 },
                      placed
                        ? node(
                            StatusTag,
                            { color: 'success', style: { margin: 0 } },
                            '采购已下',
                            auto ? '' : '(手动)',
                          )
                        : node(StatusTag, { style: { margin: 0, color: '#bbb' } }, '采购未下'),
                      onToggleManual &&
                        !auto &&
                        node(
                          'button',
                          {
                            style: { fontSize: 12 },
                            onClick: () => onToggleManual(r),
                            type: 'button',
                            class: 'data-link',
                          },
                          placed ? '取消采购' : '标记采购',
                        ),
                    ),
                    node(
                      Stack,
                      { size: 2 },
                      productionPlaced
                        ? node(StatusTag, { color: 'blue', style: { margin: 0 } }, '生产已下')
                        : node(StatusTag, { style: { margin: 0, color: '#bbb' } }, '生产未下'),
                      onToggleProductionManual &&
                        productionDataLoaded &&
                        !actualProduction &&
                        node(
                          'button',
                          {
                            style: { fontSize: 12 },
                            onClick: () => onToggleProductionManual(r),
                            type: 'button',
                            class: 'data-link',
                          },
                          productionPlaced ? '取消生产' : '标记生产',
                        ),
                    ),
                  )
                },
              },
            ]
          : []),
        { title: '来源', dataIndex: 'source', width: 70 },
        { title: '国家', dataIndex: 'country', width: 80 },
        { title: '第三客户', dataIndex: 'endCustomer', width: 140, ellipsis: true },
        { title: '货号', dataIndex: 'code', width: 100 },
        {
          title: '品名',
          dataIndex: 'productName',
          width: 200,
          ellipsis: true,
          onCell: cellHi('productName'),
          render: cellTip('productName'),
        },
        {
          title: '订单 PO',
          dataIndex: 'orderNo',
          width: 150,
          render: (value, row: SchedRow) => {
            const orderNo = String(value ?? ''),
              code = String(row.code ?? '')
            if (!onTrack || !orderNo.trim() || !code.trim()) return value
            return node(
              'button',
              {
                type: 'button',
                class: 'data-link',
                style: { whiteSpace: 'normal', overflowWrap: 'anywhere' },
                'aria-label': '查看 ' + orderNo + ' 的物料走货进度',
                onClick: () => onTrack({ orderNo, code, source: row.source }),
              },
              orderNo,
            )
          },
        },
        { title: 'CUST PO', dataIndex: 'customerPO', width: 110 },
        {
          title: '数量',
          dataIndex: 'qty',
          width: 80,
          align: 'right',
          onCell: cellHi('qty'),
          render: cellTip('qty'),
        },
        { title: '总箱数', dataIndex: 'cartons', width: 80, align: 'right' },
        {
          title: '单价USD',
          dataIndex: 'unitPrice',
          width: 90,
          align: 'right',
          onCell: cellHi('unitPrice'),
          render: cellTip('unitPrice', (v) => (v ? Number(v).toFixed(3) : '')),
        },
        ...(matCostInfo
          ? [
              {
                title: '物料单价合计(US$)',
                width: 140,
                align: 'right' as const,
                render: (_v: any, r: SchedRow) => {
                  const m = matCostInfo(r)
                  if (!m)
                    return node('span', { style: { color: '#bbb' }, title: '该货号未生成 PO 或物料未填单价' }, '—')
                  return node(
                    Hint,
                    { title: `原值 ${m.orig}（按 ¥7.1 / HK$7.8 折美金）` },
                    node('span', { style: { fontWeight: 600, color: '#3a7bc0' } }, 'US$', m.usd.toFixed(3)),
                  )
                },
              },
            ]
          : []),
        { title: 'PO走货期', dataIndex: 'eta', width: 110, onCell: cellHi('eta'), render: cellTip('eta') },
        { title: '验货期', dataIndex: 'inspDate', width: 110 },
      ],
      summary: matCostInfo
        ? () =>
            node(
              GridFoot,
              { fixed: true },
              node(
                'tr',
                null,
                node(
                  'td',
                  { index: 0, colSpan: 99 },
                  node(
                    'span',
                    { style: { color: '#3a7bc0', fontWeight: 600 } },
                    '物料单价合计（全部货号去重）：US$ ',
                    (matCostTotalUsd ?? 0).toFixed(3),
                  ),
                  node(
                    'span',
                    { style: { color: '#63767b', marginLeft: 8, fontSize: 12 } },
                    '※ 物料成本来自采购单 Σ(单价×用量)，按 ¥7.1 / HK$7.8 折算美金',
                  ),
                ),
              ),
            )
        : undefined,
    }),
  )
}
export function ChangedTable({ changed }: { changed: { from?: SchedRow; to?: SchedRow }[] }) {
  return node(OrderGrid, {
    rowKey: (_, i) => String(i),
    size: 'small',
    dataSource: changed,
    scroll: { x: 1000 },
    pagination: { defaultPageSize: 50, showSizeChanger: true },
    columns: [
      { title: '#', width: 50, render: (_v, _r, i) => i + 1 },
      { title: '货号', width: 110, render: (_v, r) => r.to?.code ?? r.from?.code },
      { title: '客户', width: 90, render: (_v, r) => r.to?.customer ?? r.from?.customer },
      { title: '订单 PO', width: 120, render: (_v, r) => r.to?.orderNo ?? r.from?.orderNo },
      { title: 'CUST PO', width: 120, render: (_v, r) => r.to?.customerPO ?? r.from?.customerPO },
      {
        title: '变化',
        render: (_v, r) => node(FieldDiff, { from: r.from ?? {}, to: r.to ?? {} }),
      },
    ],
  })
}
export function FieldDiff({ from, to }: { from: SchedRow; to: SchedRow }) {
  const keys = new Set([...Object.keys(from), ...Object.keys(to)])
  const diffs: { k: string; from: any; to: any }[] = []
  for (const k of keys) {
    if (JSON.stringify(from[k]) !== JSON.stringify(to[k])) diffs.push({ k, from: from[k], to: to[k] })
  }
  if (!diffs.length) return node('span', { style: { color: '#63767b' } }, '无差异')
  const SIG = new Set(['qty', 'eta', 'productName', 'unitPrice'])
  // 关键字段排前面并醒目标注
  diffs.sort((a, b) => (SIG.has(b.k) ? 1 : 0) - (SIG.has(a.k) ? 1 : 0))
  return node(
    'div',
    null,
    diffs.map((d) => {
      const sig = SIG.has(d.k)
      return node(
        'div',
        {
          key: d.k,
          style: {
            fontSize: 12,
            ...(sig
              ? {
                  background: '#fff7e6',
                  borderLeft: '3px solid #fa8c16',
                  padding: '1px 6px',
                  margin: '2px 0',
                  borderRadius: 3,
                }
              : {}),
          },
        },
        node('b', { style: sig ? { color: '#97520e' } : undefined }, d.k),
        '：',
        node('span', { style: { color: '#a82939' } }, String(d.from ?? '-')),
        ' → ',
        node('span', { style: { color: '#116440', fontWeight: sig ? 700 : 400 } }, String(d.to ?? '-')),
      )
    }),
  )
}
