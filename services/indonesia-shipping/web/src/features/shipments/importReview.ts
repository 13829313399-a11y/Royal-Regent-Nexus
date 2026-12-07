import {
  importShipmentFile,
  planShipmentImport,
  type ExistingShipmentImportRow,
  type ShipmentImportItem,
  type ShipmentImportRow,
} from '../../utils/shipmentImport'
import { applyShipmentImport } from '../../utils/shipmentImportApply'
import { isShipmentCountUnit } from '../../utils/shipmentDeclaration'
import { computed, watchSyncEffect, onScopeDispose } from 'vue'
import { editable } from '../orders/form'
import { orderPrompt } from '../orders/prompts'
import { toast } from '../../components/ui/toast'
import { api, type Material } from '../../api/client'
import { read, confirm } from './importActions'
export function useImportReview(
  p: {
    existing: ExistingShipmentImportRow[]
    materials: ReadonlyMap<number, Material>
    onImport: (rows: ShipmentImportItem[], targets: number[]) => boolean | void
  },
  parseFile = importShipmentFile,
  services = { api, message: toast, modal: orderPrompt },
) {
  const [busy, setBusy] = editable(false)
  const [rowState, setRows] = editable<ShipmentImportRow[] | null>(null)
  const [warnings, setWarnings] = editable<string[]>([])
  const [fileName, setFileName] = editable('')
  const [loadImages, setLoadImages] = editable<Awaited<ReturnType<typeof importShipmentFile>>['loadImages']>()
  const importContext = { current: { active: true } }
  watchSyncEffect((cleanup) => {
    void p.existing
    void p.materials
    void rowState.value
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
    const matching = matchingRef.value
    return planShipmentImport(
      selected.map((row) => row.item),
      matching,
    )
  })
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
      if (!selected.length || targets.some((target) => target < -1)) return {}
      try {
        return {
          items: applyShipmentImport(
            existing,
            materials,
            selected.map((row) => row.item),
            targets,
          ),
        }
      } catch (error) {
        return { error: (error as Error).message }
      }
    })()
  })
  const displayItemRef = computed(() => {
    const materials = p.materials
    const targetByKey = targetByKeyRef.value
    const linkedTarget = linkedTargetRef.value
    const preview = previewRef.value
    return (row: ShipmentImportRow): ShipmentImportItem => {
      const target = targetByKey.get(row.key),
        linked = linkedTarget(row)
      const value = linked && (preview.items?.[target!] || linked)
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
  const ctx = {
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
    selectRows: (keys: (string | number)[]) =>
      setRows((current) => (current || []).map((r) => ({ ...r, selected: keys.includes(r.key) }))),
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
  | 'loadImages'
  | 'linkedTarget'
>
