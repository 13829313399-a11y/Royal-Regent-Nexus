import { computed, onMounted } from 'vue'
import { api } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import { toast } from '../../components/ui/toast'
import { currentProductionFactory } from '../../deployment'
import { useLoadState } from '../orders/loadState'
import { missingUnitPrice, type Mpo, type MpoItem } from './MoldingPosDomain'
import { MoldingPosState } from './MoldingPosState'
import { createProduction } from './production'
export function useMoldingPosWorkspace() {
  const state = MoldingPosState()
  const fetchState = useLoadState()
  const placedOrderNosCache = computed(() => {
    const { rows } = state
    return (() => {
      const set = new Set<string>()
      for (const po of rows) {
        if (po.category === '车缝') continue
        for (const it of po.items ?? []) {
          const orderNos = String(it.orderNo ?? '')
            .split(/\s*[;；]\s*/)
            .map((x) => x.trim())
            .filter(Boolean)
          for (const orderNo of orderNos) set.add(orderNo)
        }
      }
      return set
    })()
  })
  const customerStatsCache = computed(() => {
    const { rows } = state
    return (() => {
      const m = new Map<string, number>()
      for (const r of rows) m.set(r.customer || '(未分配)', (m.get(r.customer || '(未分配)') ?? 0) + 1)
      return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]))
    })()
  })
  const filteredCache = computed(() => {
    const { rows, filter, customerFilter, statusFilter } = state
    return (() =>
      rows
        .map((m, sourceIndex) => ({ m, sourceIndex }))
        .filter(({ m }) => {
          if (customerFilter && (m.customer || '(未分配)') !== customerFilter) return false
          if (statusFilter && (m.status || 'draft') !== statusFilter) return false
          if (!filter) return true
          const s = filter.toLowerCase()
          return [m.no, m.customer, m.category, m.workshop, m.notes].some((value) =>
            value?.toLowerCase().includes(s),
          )
        }))()
  })
  const statsByStatusCache = computed(() => {
    const { rows } = state
    return (() => {
      const m = new Map<string, number>()
      for (const r of rows) m.set(r.status || 'draft', (m.get(r.status || 'draft') ?? 0) + 1)
      return m
    })()
  })
  const view = computed(() => {
    const {
      rows,
      customerFilter,
      statusFilter,
      loading,
      listReady,
      dirty,
      editingIdx,
      items,
      customers,
      drawerFull,
      schedRows,
      pickerOpen,
      pickerFilter,
      pickerSel,
      fallbackFactory,
      hidePlaced,
      setRows,
      setFilter,
      setCustomerFilter,
      setStatusFilter,
      setLoading,
      setListReady,
      setDirty,
      setEditingIdx,
      setItems,
      setCustomers,
      setDrawerFull,
      setSchedRows,
      setPickerOpen,
      setPickerFilter,
      setPickerSel,
      setFallbackFactory,
      setHidePlaced,
      loadRequest,
      editingForm,
      blobVersion,
    } = state
    const message = toast
    const placedOrderNos = placedOrderNosCache.value
    async function loadCustomers() {
      try {
        const { data } = await api.get<string[]>('/customers')
        setCustomers(data || [])
      } catch {}
    }
    async function loadLatestSchedule() {
      try {
        const { data } = await api.get<{ raw_rows?: string }>('/schedules/latest')
        const parsed = data.raw_rows ? JSON.parse(data.raw_rows) : []
        setSchedRows(Array.isArray(parsed) ? parsed : [])
      } catch {}
    }
    function openCreate() {
      const next: Mpo = {
        no: '',
        customer: customerFilter,
        category: '塑胶',
        workshop: currentProductionFactory(),
        status: 'draft',
        currency: 'HK$',
        items: [],
      }
      setRows((rs) => [next, ...rs])
      setDirty(true)
      openEdit(0, next)
    }
    function openEdit(idx: number, record?: Mpo) {
      const m = record ?? rows[idx]
      if (!m) {
        message.error('生产单记录已变化，请重新加载后再试')
        return
      }
      setEditingIdx(idx)
      setItems(Array.isArray(m.items) ? [...m.items] : [])
      editingForm.resetFields()
      editingForm.setFieldsValue({
        no: m.no,
        customer: m.customer,
        category: m.category,
        workshop: m.workshop,
        status: m.status || 'draft',
        orderDate: m.orderDate,
        deliveryDate: m.deliveryDate,
        currency: m.currency || 'HK$',
        notes: m.notes,
      })
    }
    function closeEdit() {
      setEditingIdx(null)
      setItems([])
      setDrawerFull(false)
    }
    function applyEdit() {
      if (editingIdx === null) return
      const v = editingForm.getFieldsValue()
      setRows((rs) => rs.map((r, i) => (i === editingIdx ? { ...r, ...v, items } : r)))
      setDirty(true)
      closeEdit()
    }
    function delMpo(idx: number) {
      setRows((rs) => rs.filter((_, i) => i !== idx))
      setDirty(true)
    }
    function patchItem(i: number, k: keyof MpoItem, v: any) {
      setItems((its) => its.map((it, idx) => (idx === i ? { ...it, [k]: v } : it)))
    }
    function addItem() {
      setItems((its) => [
        ...its,
        { qty: 0, unitPrice: 0, currency: editingForm.getFieldValue('currency') || 'HK$' },
      ])
    }
    function delItem(i: number) {
      setItems((its) => its.filter((_, idx) => idx !== i))
    }
    const customerStats = customerStatsCache.value
    const filtered = filteredCache.value
    const statsByStatus = statsByStatusCache.value
    const itemsTotal = (() => items.reduce((s, it) => s + (it.qty ?? 0) * (it.unitPrice ?? 0), 0))()
    const itemsMissingPrice = (() => items.some(missingUnitPrice))()
    const {
      load: readProduction,
      generateFromPicked,
      saveAll,
    } = createProduction({
      message,
      rows,
      setRows,
      setLoading,
      setListReady,
      loadRequest,
      setDirty,
      schedRows,
      setPickerOpen,
      pickerSel,
      setPickerSel,
      fallbackFactory,
      blobVersion,
      api,
    })
    const load = fetchState.wrap(readProduction)
    return {
      readError: fetchState.error.value,
      retry: () => load().catch(() => undefined),
      dirty,
      rows,
      setFilter,
      statusFilter,
      setStatusFilter,
      statsByStatus,
      load,
      loading,
      listReady,
      setPickerOpen,
      openCreate,
      saveAll,
      customerStats,
      customerFilter,
      setCustomerFilter,
      filtered,
      openEdit,
      message,
      delMpo,
      editingIdx,
      drawerFull,
      closeEdit,
      setDrawerFull,
      applyEdit,
      editingForm,
      setItems,
      customers,
      items,
      itemsMissingPrice,
      itemsTotal,
      addItem,
      patchItem,
      delItem,
      pickerOpen,
      setPickerSel,
      schedRows,
      pickerFilter,
      setPickerFilter,
      pickerSel,
      placedOrderNos,
      hidePlaced,
      setHidePlaced,
      fallbackFactory,
      setFallbackFactory,
      generateFromPicked,
      loadCustomers,
      loadLatestSchedule,
    }
  })
  onMounted(() => {
    void view.value.retry()
    void view.value.loadCustomers()
    void view.value.loadLatestSchedule()
  })
  useNavigationDraft(() => {
    const { dirty, editingIdx } = view.value
    return dirty || editingIdx !== null
  })
  return view
}
export type MoldingPosWorkspace = ReturnType<typeof useMoldingPosWorkspace>['value']
