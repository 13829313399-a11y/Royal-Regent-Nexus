import { computed, reactive, ref, shallowReactive, watch, type Ref } from 'vue'
import type { ApplicationForm } from './application'
import { applicationTime, type ApplicationRecord } from './applicationRecords'
import type { PhotoDocuments } from './photoDocuments'
import type { PhoneDocument } from './phoneDocuments'
import { photoLimit, photoNoteLimit, type TransportPhoto } from './transportPhotos'

function newTray(label = '') {
  return {
    // A caption edit must update its photo without invalidating the receiving document's capacity.
    label, pending: reactive<{ 第一组: TransportPhoto[]; 第二组: TransportPhoto[] }>({ 第一组: [], 第二组: [] }),
    notes: reactive({ 第一组: '', 第二组: '' }),
  }
}
type Tray = ReturnType<typeof newTray>
const count = (tray?: Tray) => tray ? tray.pending.第一组.length + tray.pending.第二组.length : 0

export function usePhoneInbox(props: {
  documents?: PhotoDocuments; form: ApplicationForm; remaining: number; numberPreview?: string
}, destination: Ref<string>, problem: (record: ApplicationRecord) => string) {
  // Before starting phone capture the desktop file picker can still be used
  // to choose a destination after picking files. Once paired, keep separate trays.
  const local = newTray()
  const isolated = ref(false)
  const trays = shallowReactive(new Map<string, Tray>())
  const aliases = shallowReactive(new Map<string, string>())
  const draftId = ref('')
  const alias = (key: string) => {
    if (key === 'draft') return draftId.value
    if (!aliases.has(key)) aliases.set(key, crypto.randomUUID())
    return aliases.get(key)!
  }
  watch(() => props.form, () => {
    if (isolated.value) draftId.value = crypto.randomUUID()
  })
  const selectedId = computed(() => isolated.value && destination.value ? alias(destination.value) : '')
  const documents = computed(() => {
    const choices = new Map<string, { key: string; doc: PhoneDocument }>()
    if (!isolated.value) return choices
    function add(key: string, form: ApplicationForm, remaining: number, suffix: string) {
      const id = alias(key)
      const tray = trays.get(id)
      const space = (group: 1 | 2) => {
        const used = [form.transportPhotoNotes?.[group], tray?.notes[group === 1 ? '第一组' : '第二组'].trim()].filter(Boolean).join('\n')
        return Math.max(0, photoNoteLimit - used.length - (used ? 1 : 0))
      }
      const number = form.reportNumber.trim() || (key === 'draft' ? props.numberPreview : '') || '未填写编号'
      const label = [number.slice(0, 48), form.product.trim().slice(0, 48), form.sku.trim().slice(0, 40), suffix].filter(Boolean).join(' · ')
      choices.set(id, { key, doc: { id, label, limit: Math.max(0, remaining - count(tray)), noteLimits: { 1: space(1), 2: space(2) } } })
    }
    // Avoid offering both the editor and its unchanged saved copy.
    if (!props.documents?.editing || props.documents.dirty || destination.value === 'draft' || trays.has(draftId.value)) {
      add('draft', props.form, props.remaining, '当前草稿')
    }
    for (const record of props.documents?.records ?? []) {
      if (problem(record)) continue
      add(record.workbookId, record.form, photoLimit - (record.photoCount ?? record.form.transportPhotos?.length ?? 0),
        applicationTime(record.updatedAt))
    }
    return choices
  })
  function trayFor(id: string) {
    if (!isolated.value) return local
    const existing = trays.get(id)
    if (existing) return existing
    const tray = newTray(documents.value.get(id)?.doc.label)
    trays.set(id, tray)
    return tray
  }
  function separate() {
    if (isolated.value || !props.documents) return
    draftId.value = crypto.randomUUID()
    isolated.value = true
    local.label = documents.value.get(selectedId.value)?.doc.label ?? ''
    trays.set(selectedId.value, local)
  }
  function saved(id: string, nextKey?: string) {
    if (!isolated.value) return
    trays.delete(id)
    // Preserve the phone's selection only for our own successful append.
    // An unrelated storage event must require a fresh choice on the phone.
    if (nextKey) aliases.set(nextKey, id)
  }
  function draftSaved(key: string) {
    if (!isolated.value || !documents.value.has(draftId.value)) return
    // The user generated this draft in the same editor. Keep its address
    // and any unreviewed batch, even if the new sheet has a different number.
    aliases.set(key, draftId.value)
    if (destination.value === 'draft') destination.value = key
  }
  const queue = computed(() => [...trays].flatMap(([id, tray]) => {
    const size = count(tray)
    if (!size && !tray.notes.第一组.trim() && !tray.notes.第二组.trim()) return []
    const info = documents.value.get(id)
    return [{ id, key: info?.key, label: info?.doc.label || tray.label, size, tray }]
  }))
  function resolveMissing(id: string, moveTo: string) {
    const tray = trays.get(id)
    if (!tray || documents.value.has(id)) return false
    if (moveTo) {
      const target = documents.value.get(moveTo)
      if (!target || selectedId.value !== moveTo || count(tray) > target.doc.limit
        || queue.value.some(entry => entry.id === moveTo)) return false
      trays.set(moveTo, { ...tray, label: target.doc.label })
    }
    trays.delete(id)
    return true
  }
  const current = computed(() => trayFor(selectedId.value))
  return { isolated, separate, documents, selectedId, trayFor, saved, draftSaved, queue, resolveMissing,
    pending: computed(() => current.value.pending), notes: computed(() => current.value.notes) }
}
