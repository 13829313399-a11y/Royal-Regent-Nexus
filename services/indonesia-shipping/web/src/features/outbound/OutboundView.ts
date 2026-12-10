import dayjs from 'dayjs'
import { computed, watch as watchState } from 'vue'
import { api } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import { toast } from '../../components/ui/toast'
import { useLoadState } from '../orders/loadState'
import { type AuditRow, type LedgerRow, type OutboundRow, type StockRow, type SummaryRow } from './OutboundDomain'
import { OutboundState } from './OutboundState'
import { createStock } from './stock'
export function useOutboundWorkspace() {
  const state = OutboundState()
  const fetchState = useLoadState()
  const filteredCache = computed(() => {
    const { rows, filter } = state
    return (() =>
      rows.filter((r) => {
        if (!filter) return true
        const s = filter.toLowerCase()
        return ((r.po_no || '') + (r.material_name || '') + (r.spec || '') + (r.notes || ''))
          .toLowerCase()
          .includes(s)
      }))()
  })
  const summaryByPoCache = computed(() => {
    const { summary } = state
    return (() => {
      const m = new Map<string, number>()
      for (const s of summary) {
        const k = s.po_no || '(无 PO)'
        m.set(k, (m.get(k) ?? 0) + (s.total_out ?? 0))
      }
      return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]))
    })()
  })
  const stockGroupsCache = computed(() => {
    const { filter, poFilter, stockRows } = state
    return (() => {
      const groups = new Map<
        number,
        {
          po_id: number
          po_no?: string
          supplier?: string
          items: StockRow[]
          received: number
          out: number
          available: number
        }
      >()
      for (const item of stockRows) {
        const group = groups.get(item.po_id) || {
          po_id: item.po_id,
          po_no: item.po_no,
          supplier: item.supplier,
          items: [],
          received: 0,
          out: 0,
          available: 0,
        }
        group.items.push(item)
        group.received += Number(item.received_qty ?? 0)
        group.out += Number(item.total_out ?? 0)
        group.available += Number(item.available_qty ?? 0)
        groups.set(item.po_id, group)
      }
      const q = `${poFilter} ${filter}`.trim().toLowerCase()
      return [...groups.values()].filter((group) => {
        if (!q) return true
        return `${group.po_no || ''} ${group.supplier || ''} ${group.items.map((x) => `${x.product_code || ''} ${x.material_name || ''} ${x.spec || ''}`).join(' ')}`
          .toLowerCase()
          .includes(q)
      })
    })()
  })
  const inventoryStatsCache = computed(() => {
    const { rows, stockRows } = state
    return (() => {
      const byItem = new Map<number, { received: number; out: number; available: number }>()
      for (const r of stockRows) {
        byItem.set(r.po_item_id, {
          received: Number(r.received_qty ?? 0),
          out: Number(r.total_out ?? 0),
          available: Number(r.available_qty ?? 0),
        })
      }
      for (const r of rows) {
        if (!r.po_item_id) continue
        byItem.set(r.po_item_id, {
          received: Number(r.received_qty ?? 0),
          out: Number(r.total_out ?? 0),
          available: Number(r.available_qty ?? 0),
        })
      }
      const values = [...byItem.values()]
      return {
        materialCount: byItem.size,
        received: values.reduce((sum, x) => sum + x.received, 0),
        out: values.reduce((sum, x) => sum + x.out, 0),
        available: values.reduce((sum, x) => sum + x.available, 0),
      }
    })()
  })
  const view = computed(() => {
    const {
      rows,
      filter,
      poFilter,
      loading,
      editing,
      creating,
      stockRows,
      ledgerRows,
      auditRows,
      bulkPo,
      bulkQty,
      bulkOutDate,
      bulkNotes,
      setRows,
      setSummary,
      setFilter,
      setPoFilter,
      setLoading,
      setEditing,
      setCreating,
      setStockRows,
      setLedgerRows,
      setAuditRows,
      setBulkPo,
      setBulkQty,
      setBulkOutDate,
      setBulkNotes,
    } = state
    const message = toast
    const readOutbound = async () => {
      setLoading(true)
      try {
        const [list, sum, stock, ledger, audit] = await Promise.all([
          api.get<OutboundRow[]>('/outbound', { params: poFilter ? { po_no: poFilter } : {} }),
          api.get<SummaryRow[]>('/outbound/summary/by-po'),
          api.get<StockRow[]>('/outbound/available'),
          api.get<LedgerRow[]>('/outbound/ledger'),
          api.get<AuditRow[]>('/outbound/audit-logs'),
        ])
        setRows(Array.isArray(list.data) ? list.data : [])
        setSummary(Array.isArray(sum.data) ? sum.data : [])
        setStockRows(Array.isArray(stock.data) ? stock.data : [])
        setLedgerRows(Array.isArray(ledger.data) ? ledger.data : [])
        setAuditRows(Array.isArray(audit.data) ? audit.data : [])
      } finally {
        setLoading(false)
      }
    }
    const load = fetchState.wrap(readOutbound)
    function openCreate() {
      setCreating(true)
      setEditing({ id: 0, qty: 0, out_date: dayjs().format('YYYY-MM-DD') })
    }
    function openEdit(r: OutboundRow) {
      setCreating(false)
      setEditing({ ...r })
    }
    async function save() {
      if (!editing) return
      if (!editing.po_item_id) {
        message.warning('请选择有可用库存的采购物料')
        return
      }
      if (Number(editing.qty) > Number(selectedStock?.available_qty ?? 0)) {
        message.warning('出库数量超过可用库存')
        return
      }
      if (!editing.qty || editing.qty <= 0) {
        message.warning('数量必须 > 0')
        return
      }
      try {
        if (creating) {
          await api.post('/outbound', editing)
          message.success('已新增')
        } else {
          await api.put(`/outbound/${editing.id}`, editing)
          message.success('已更新')
        }
        setEditing(null)
        setCreating(false)
        load()
      } catch {
        /* 拦截器已提示 */
      }
    }
    async function del(id: number) {
      try {
        await api.delete(`/outbound/${id}`)
        message.success('已删除')
        load()
      } catch {
        /* 拦截器已提示 */
      }
    }
    function openBulkOutbound(group: { po_id: number; po_no?: string; supplier?: string; items: StockRow[] }) {
      setBulkPo(group)
      setBulkQty(Object.fromEntries(group.items.map((x) => [x.po_item_id, 0])))
      setBulkOutDate(dayjs())
      setBulkNotes('')
    }
    async function saveBulkOutbound() {
      if (!bulkPo) return
      const items = Object.entries(bulkQty)
        .map(([po_item_id, qty]) => ({ po_item_id: Number(po_item_id), qty: Number(qty) || 0 }))
        .filter((x) => x.qty > 0)
      if (!items.length) {
        message.warning('请至少填写一项本次出库数量')
        return
      }
      if (
        items.some(
          (line) =>
            line.qty > Number(bulkPo.items.find((row) => row.po_item_id === line.po_item_id)?.available_qty ?? 0),
        )
      ) {
        message.warning('本次出库数量超过可用库存')
        return
      }
      await api.post('/outbound/bulk', {
        po_id: bulkPo.po_id,
        out_date: bulkOutDate.format('YYYY-MM-DD'),
        notes: bulkNotes,
        items,
      })
      message.success(`采购单 ${bulkPo.po_no || ''} 已统一出库 ${items.length} 项`)
      setBulkPo(null)
      await load()
    }
    const filtered = filteredCache.value
    const summaryByPo = summaryByPoCache.value
    const stockGroups = stockGroupsCache.value
    const { selectedStock } = createStock({ rows, editing, creating, stockRows })
    const inventoryStats = inventoryStatsCache.value

    return {
      readError: fetchState.error.value,
      retry: () => load().catch(() => undefined),
      inventoryStats,
      stockGroups,
      filter,
      setFilter,
      load,
      loading,
      openBulkOutbound,
      filtered,
      poFilter,
      setPoFilter,
      openCreate,
      openEdit,
      del,
      summaryByPo,
      ledgerRows,
      auditRows,
      bulkPo,
      setBulkPo,
      saveBulkOutbound,
      bulkOutDate,
      setBulkOutDate,
      bulkNotes,
      setBulkNotes,
      setBulkQty,
      bulkQty,
      editing,
      creating,
      setEditing,
      setCreating,
      save,
      stockRows,
      selectedStock,
    }
  })
  watchState(
    () => state.poFilter,
    () => {
      void view.value.retry()
    },
    { immediate: true },
  )
  useNavigationDraft(() => {
    const { editing, creating, bulkPo } = view.value
    return editing !== null || creating || bulkPo !== null
  })
  return view
}
export type OutboundWorkspace = ReturnType<typeof useOutboundWorkspace>['value']
