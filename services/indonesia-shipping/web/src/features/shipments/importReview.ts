import {
  importShipmentFile,
  planShipmentImport,
  shipmentImportCandidates,
  type ExistingShipmentImportRow,
  type ShipmentImportItem,
  type ShipmentImportRow,
} from '../../utils/shipmentImport'
import { applyShipmentImport } from '../../utils/shipmentImportApply'
import { isShipmentCountUnit } from '../../utils/shipmentDeclaration'
import { computed, watch, shallowRef, watchSyncEffect, onScopeDispose } from 'vue'
import { editable } from '../orders/form'
import { orderPrompt } from '../orders/prompts'
import { toast } from '../../components/ui/toast'
import { api, type Material } from '../../api/client'
import { read, confirm } from './importActions'
import { shipmentImportBatches, SHIPMENT_IMPORT_BATCH_LIMIT } from '../../utils/shipmentImportBatch'

export const IMPORT_PAGE_SIZE = 15

export function useImportReview(
  p: {
    existing: ExistingShipmentImportRow[]
    materials: ReadonlyMap<number, Material>
    onImport: (rows: ShipmentImportItem[], targets: number[], reviewedTargets?: readonly (number | undefined)[]) => boolean | void
  },
  parseFile = importShipmentFile,
  services = { api, message: toast, modal: orderPrompt },
) {
  const [busy, setBusy] = editable(false)
  const [rowState, setRows] = editable<ShipmentImportRow[] | null>(null)
  const [warnings, setWarnings] = editable<string[]>([])
  const [fileName, setFileName] = editable('')
  const [loadImages, setLoadImages] = editable<Awaited<ReturnType<typeof importShipmentFile>>['loadImages']>()
  const page = shallowRef(1)
  const reviewed = shallowRef(new Map<string, number>())
  function resetReview() {
    page.value = 1
    reviewed.value = new Map()
  }
  // Row indices can change when an existing shipment or its material map changes.
  watch([() => p.existing, () => p.materials], resetReview, { flush: 'sync' })
  const importContext = { current: { active: true } }
  watchSyncEffect((cleanup) => {
    void p.existing
    void p.materials
    void rowState.value
    void reviewed.value
    const token = { active: true }
    importContext.current = token
    cleanup(() => {
      token.active = false
    })
  })
  onScopeDispose(() => {
    importContext.current.active = false
  })
  const selectedRef = computed(() => {
    const rows = rowState.value
    return (rows || []).filter((row) => row.selected)
  })
  const batches = computed(() => shipmentImportBatches(rowState.value || []))
  const tooManySelected = computed(() => selectedRef.value.length > SHIPMENT_IMPORT_BATCH_LIMIT)
  const reviewedTargets = computed(() => selectedRef.value.map(row => reviewed.value.get(row.key)))
  const matchingRef = computed(() => {
    const existing = p.existing
    const materials = p.materials
    return existing.map((row) => ({
      ...row,
      material_snapshot: materials.get(row.material_id!) || row.material_snapshot,
    }))
  })
  const targetsRef = computed(() => {
    const selected = selectedRef.value
    if (tooManySelected.value) return []
    return planShipmentImport(
      selected.map((row) => row.item),
      matchingRef.value,
      reviewedTargets.value,
    )
  })
  const pendingCount = computed(() => targetsRef.value.filter(target => target === -2).length)
  const targetByKeyRef = computed(() => {
    const selected = selectedRef.value
    const targets = targetsRef.value
    return new Map(selected.map((row, index) => [row.key, targets[index]]))
  })
  const linkedTargetRef = computed(() => {
    const existing = p.existing
    const targetByKey = targetByKeyRef.value
    return (row: ShipmentImportRow) => {
      const target = targetByKey.get(row.key)
      return target != null && target >= 0 && existing[target]?.outbound_id ? existing[target] : undefined
    }
  })
  const previewRef = computed(() => {
    const existing = p.existing
    const materials = p.materials
    const selected = selectedRef.value
    const targets = targetsRef.value
    return (() => {
      if (!selected.length || tooManySelected.value || targets.some((target) => target < -1)) return {}
      try {
        const items = applyShipmentImport(
            existing,
            materials,
            selected.map((row) => row.item),
            targets,
            reviewedTargets.value,
          )
        // The imported rows are contiguous in source order, not at their old indices.
        const anchor = targets.reduce((first, i) => i < 0 ? first : Math.min(first, i), existing.length)
        return { items, byKey: new Map(selected.map((row, i) => [row.key, items[anchor + i]])) }
      } catch (error) {
        return { error: (error as Error).message }
      }
    })()
  })
  const displayItemRef = computed(() => {
    const materials = p.materials
    const linkedTarget = linkedTargetRef.value
    const preview = previewRef.value
    return (row: ShipmentImportRow): ShipmentImportItem => {
      const linked = linkedTarget(row)
      const value = linked && (preview.byKey?.get(row.key) || linked)
      return value
        ? {
            ...value,
            material_snapshot:
              value.material_snapshot || materials.get(value.material_id!) || row.item.material_snapshot,
          }
        : row.item
    }
  })
  const changeRef = computed(() => {
    return (key: string, fields: Partial<ShipmentImportItem>) =>
      setRows((current) =>
        current!.map((r) => {
          if (r.key !== key) return r
          const item = { ...r.item, ...fields }
          if ('qty' in fields && isShipmentCountUnit(item.material_snapshot.unit_kg)) item.kg = fields.qty
          return { ...r, item }
        }),
      )
  })
  function selectRows(keys: (string | number)[]) {
    const selected = new Set(keys)
    setRows(current => (current || []).map(row => ({ ...row, selected: selected.has(row.key) })))
  }
  function jumpToRow(predicate: (row: ShipmentImportRow) => boolean) {
    const index = (rowState.value || []).findIndex(predicate)
    if (index >= 0) page.value = Math.floor(index / IMPORT_PAGE_SIZE) + 1
  }
  const ctx = {
    get page() { return page.value },
    setPage(value: number) { page.value = value },
    resetReview,
    get batches() { return batches.value },
    get tooManySelected() { return tooManySelected.value },
    get pendingCount() { return pendingCount.value },
    get reviewedTargets() { return reviewedTargets.value },
    get reviewed() { return reviewed.value },
    candidates(row: ShipmentImportRow) {
      return shipmentImportCandidates(row.item, matchingRef.value)
    },
    chooseTarget(key: string, index?: number | null) {
      const next = new Map(reviewed.value)
      if (index == null) next.delete(key)
      else next.set(key, index)
      reviewed.value = next
    },
    selectBatch(index: number) {
      const keys = batches.value[index]
      if (!keys || keys.length > SHIPMENT_IMPORT_BATCH_LIMIT) return
      selectRows(keys)
      jumpToRow(row => row.selected)
    },
    jumpPending() {
      jumpToRow(row => targetByKeyRef.value.get(row.key) === -2)
    },
    ...services,
    parseFile,
    importContext,
    get onImport() {
      return p.onImport
    },
    get busy() {
      return busy.value
    },
    setBusy,
    get rows() {
      return rowState.value
    },
    setRows,
    get warnings() {
      return warnings.value
    },
    setWarnings,
    get fileName() {
      return fileName.value
    },
    setFileName,
    get loadImages() {
      return loadImages.value
    },
    setLoadImages,
    get selected() {
      return selectedRef.value
    },
    get matching() {
      return matchingRef.value
    },
    get targets() {
      return targetsRef.value
    },
    get targetByKey() {
      return targetByKeyRef.value
    },
    get linkedTarget() {
      return linkedTargetRef.value
    },
    get preview() {
      return previewRef.value
    },
    get displayItem() {
      return displayItemRef.value
    },
    get change() {
      return changeRef.value
    },
  }
  return Object.assign(ctx, {
    selectRows,
    read: (file: File) => read(ctx, file),
    confirm: () => confirm(ctx),
  })
}
export type ImportReview = Pick<
  ReturnType<typeof useImportReview>,
  | 'api'
  | 'message'
  | 'modal'
  | 'parseFile'
  | 'importContext'
  | 'onImport'
  | 'setBusy'
  | 'setLoadImages'
  | 'setRows'
  | 'setWarnings'
  | 'setFileName'
  | 'busy'
  | 'selected'
  | 'targets'
  | 'resetReview'
  | 'reviewedTargets'
  | 'tooManySelected'
  | 'loadImages'
  | 'linkedTarget'
>
