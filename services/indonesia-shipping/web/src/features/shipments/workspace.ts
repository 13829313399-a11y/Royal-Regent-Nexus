import { orderPrompt } from '../orders/prompts'
import { withShipmentPurchaseBasis } from '../../utils/shipmentPurchase'
import { orderOutboundByShipmentImport } from '../../utils/shipmentOutboundOrder'
import { shipmentTotals } from './totals'
import { sortShipmentItems, cartonLayout } from '../../utils/shipmentOrder'
import { withShipmentInvoicePrices } from '../../utils/shipmentInvoice'
import { consolidateShipmentItems } from '../../utils/shipmentConsolidation'
import { roundedShipmentDeclaration } from '../../utils/shipmentDeclaration'
import { outboundCandidates } from '../../utils/shipmentOutboundRemaining'
import { HUASHENGYI_FULL_NAME } from '../../utils/supplierProfiles'
import { type ShipmentItem } from './types'

import { computed, onMounted, onScopeDispose, watchSyncEffect } from 'vue'
import { shipmentState } from './state'
import { shipmentActions } from './actions'
import type { ShipmentContext } from './types'
import { api, type Dictionaries } from '../../api/client'
import { useAuth } from '../../auth/useAuth'
import { useNavigationDraft } from '../../auth/navigationState'
import { toast } from '../../components/ui/toast'
export function useShipmentWorkspace() {
  const auth = useAuth()
  const ctx = shipmentState() as ShipmentContext
  Object.defineProperty(ctx, 'readOnly', { get: () => !auth.canEdit('shipments') })
  Object.assign(ctx, { api, message: toast, prompt: orderPrompt }, shipmentActions(ctx))
  const matMap = computed(() => {
    const { rawItems, baseMatMap } = ctx
    return (() => {
      const result = new Map(baseMatMap)
      for (const item of rawItems)
        if (item.material_snapshot && item.material_id != null && !result.has(item.material_id))
          result.set(item.material_id, item.material_snapshot)
      return result
    })()
  })
  const orderedItems = computed(() => {
    const { matMap } = ctx
    return (values: ShipmentItem[]) =>
      withShipmentInvoicePrices(withShipmentPurchaseBasis(sortShipmentItems(values, matMap)), matMap).map((it, i) => ({ ...it, seq: i + 1 }))
  })
  const items = computed(() => {
    const { rawItems, orderedItems } = ctx
    return (() => orderedItems(rawItems))()
  })
  const outCandidates = computed(() => {
    const { outRows, items } = ctx
    return (() => outboundCandidates(orderOutboundByShipmentImport(outRows, items, ctx.matMap), items))()
  })
  const selectedOutIds = computed(() => {
    const { outSel, outCandidates } = ctx
    return outSel.filter((key) => outCandidates.some((row) => String(row.outbound_id) === String(key)))
  })
  const consolidatedItems = computed(() => {
    const { matMap, items } = ctx
    return (() =>
      withShipmentInvoicePrices(
        sortShipmentItems(consolidateShipmentItems(items, matMap), matMap).map((item) =>
          roundedShipmentDeclaration(item, matMap.get(item.material_id!)),
        ),
        matMap,
      ))()
  })
  const showConsolidated = computed(() => {
    const { items, consolidatedItems } = ctx
    return consolidatedItems.length < items.length
  })
  const consolidatedCartons = computed(() => {
    const { matMap, consolidatedItems } = ctx
    return (() => cartonLayout(consolidatedItems, matMap))()
  })
  const customsOptions = computed(() => {
    const { customsNames, matMap, items } = ctx
    return (() =>
      [
        ...new Set(
          [
            HUASHENGYI_FULL_NAME,
            ...customsNames,
            ...items.flatMap((item) => {
              const material = matMap.get(item.material_id!)
              return [item.customs_company, material?.customs_company, item.supplier || material?.supplier]
            }),
          ]
            .filter((value): value is string => typeof value === 'string' && !!value.trim())
            .map((value) => value.trim()),
        ),
      ]
        .sort((a, b) => a.localeCompare(b, 'zh-CN'))
        .map((value) => ({ value, label: value })))()
  })
  const cartonRows = computed(() => {
    const { matMap, items } = ctx
    return (() => cartonLayout(items, matMap))()
  })
  const outByMat = computed(() => {
    const { outRows } = ctx
    return (() => {
      const m = new Map<number, number>()
      for (const o of outRows) {
        if (o.material_id == null) continue
        m.set(o.material_id, (m.get(o.material_id) ?? 0) + (Number(o.allocatable_qty) || 0))
      }
      return m
    })()
  })
  const num = computed(() => {
    return (v: any) => Number(v) || 0
  })
  const decimals = computed(() => {
    return (n: any) => {
      const s = String(n ?? '')
      const i = s.indexOf('.')
      return i < 0 ? 0 : s.length - i - 1
    }
  })
  const filtered = computed(() => {
    const { rows, filter, statusFilter, customerFilter } = ctx
    return (() =>
      rows.filter((r) => {
        if (statusFilter && r.status !== statusFilter) return false
        if (customerFilter && (r.customer || '(未分配)') !== customerFilter) return false
        if (!filter) return true
        const s = filter.toLowerCase()
        return ((r.customer || '') + (r.container_no || '') + (r.bl_no || '')).toLowerCase().includes(s)
      }))()
  })
  const statsByStatus = computed(() => {
    const { rows } = ctx
    return (() => {
      const m = new Map<string, number>()
      for (const r of rows) m.set(r.status || 'draft', (m.get(r.status || 'draft') ?? 0) + 1)
      return m
    })()
  })
  const customerStats = computed(() => {
    const { rows } = ctx
    return (() => {
      const m = new Map<string, number>()
      for (const r of rows) m.set(r.customer || '(未分配)', (m.get(r.customer || '(未分配)') ?? 0) + 1)
      return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]))
    })()
  })
  const tot = computed(() => shipmentTotals(ctx))
  for (const [key, value] of Object.entries({
    matMap,
    orderedItems,
    items,
    outCandidates,
    selectedOutIds,
    consolidatedItems,
    showConsolidated,
    consolidatedCartons,
    customsOptions,
    cartonRows,
    outByMat,
    num,
    decimals,
    filtered,
    statsByStatus,
    customerStats,
    tot,
  }))
    Object.defineProperty(ctx, key, { get: () => value.value })
  watchSyncEffect(() => {
    ctx.sheetRevision.current = { rawItems: ctx.rawItems, matMap: ctx.matMap, session: ctx.editorSession.current }
    ctx.latestUndoState.current = {
      rawItems: ctx.rawItems,
      baseMatMap: ctx.baseMatMap,
      dirtyMatIds: ctx.dirtyMatIds,
      editorDirty: ctx.editorDirty,
    }
    void ctx.editorLoad
    void ctx.editing
  })
  useNavigationDraft(
    () => !ctx.readOnly && !!ctx.editing && (ctx.editorDirty || ctx.linkRowKey != null || ctx.mergeOpen),
    () => ctx.saving || ctx.sheetEditing,
  )
  onScopeDispose(() => {
    ctx.editorSession.current++
    ctx.listRequest.current++
  })
  onMounted(() => {
    void ctx.load()
    void ctx.loadCustomers()
    void api
      .get<Dictionaries>('/dictionaries')
      .then(({ data }) =>
        ctx.setCustomsNames((data.suppliers || []).flatMap((s) => [s.full || '', s.customs || ''])),
      )
      .catch(() => toast.warning('报关公司字典未加载，仍可选择当前明细中的公司'))
  })
  return ctx
}
