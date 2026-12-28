import { watch, type Ref } from 'vue'
import type { WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
import type { SemiMasterRecord } from '@/api/semiMaster'
import { nextPaperLine, paperLineKinds } from './semiWorkspaceHelpers'

export function useSemiFormDefaults(draft: Ref<WarehouseDocumentInput | undefined>, enabled: () => boolean,
  documents: () => WarehouseDocument[], units: () => SemiMasterRecord[], locked: () => boolean) {
  let manualLine = false
  let previous = { unit: '', part: '', style_no: '' }
  function reset() { manualLine = false; previous = { unit: '', part: '', style_no: '' } }
  function refreshPaperLine() {
    const form = draft.value
    if (form && enabled() && !manualLine && paperLineKinds.includes(form.kind)) form.source_line = nextPaperLine(form, documents())
  }
  watch([() => draft.value?.kind, () => draft.value?.source_no, () => draft.value?.source_system], () => {
    if (!locked()) refreshPaperLine()
  }, { flush: 'sync' })
  function fillProduct(record: SemiMasterRecord) {
    const form = draft.value
    if (!form) return
    form.item_code = record.code
    form.item_name = record.name
    const defaults = { unit: units().find(item => item.code === record.unit_code)?.name ?? '', part: record.part || '', style_no: record.style_no || '' }
    for (const key of ['unit', 'part', 'style_no'] as const) {
      if (key !== 'unit' && form.kind !== 'SEMI_RELEASE') continue
      if ((form[key] ?? '') === previous[key]) {
        form[key] = defaults[key]
        previous[key] = defaults[key]
      }
    }
  }
  return { reset, refreshPaperLine, fillProduct, markPaperLineEdited: () => { manualLine = true } }
}
