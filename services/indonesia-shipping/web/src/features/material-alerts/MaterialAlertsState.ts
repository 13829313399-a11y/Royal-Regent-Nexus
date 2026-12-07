import { shallowRef } from 'vue'
import { editable, recordForm } from '../orders/form'
import {
  type AdjustmentHistoryEntry,
  type AlertItem,
  type AlertResponse,
  type LeadProfile,
  type TrackingOrder,
  type TrackingRevision,
} from './MaterialAlertsDomain'
export function MaterialAlertsState() {
  const fileRef = shallowRef<HTMLInputElement | null>(null)
  const [dataRef, setData] = editable<AlertResponse>({ items: [] })
  const [profilesRef, setProfiles] = editable<LeadProfile[]>([])
  const [loadingRef, setLoading] = editable(false)
  const [revisionIdRef, setRevisionId] = editable<number | undefined>(undefined)
  const [revisionsRef, setRevisions] = editable<TrackingRevision[]>([])
  const loadSequence = shallowRef(0)
  const [qRef, setQ] = editable('')
  const [scopeRef, setScope] = editable<string>('待处理')
  const [typeScopeRef, setTypeScope] = editable<string>('全部类型')
  const [previewRef, setPreview] = editable<LeadProfile[]>([])
  const [previewOpenRef, setPreviewOpen] = editable(false)
  const [savingRef, setSaving] = editable(false)
  const [profileSearchRef, setProfileSearch] = editable('')
  const [profileEditorOpenRef, setProfileEditorOpen] = editable(false)
  const [editingCodeRef, setEditingCode] = editable<string | null>(null)
  const [profileSavingRef, setProfileSaving] = editable(false)
  const [orderDetailItemRef, setOrderDetailItem] = editable<AlertItem | null>(null)
  const profileForm = recordForm()
  const [adjustingOrderRef, setAdjustingOrder] = editable<TrackingOrder | null>(null)
  const [adjustmentSavingRef, setAdjustmentSaving] = editable(false)
  const adjustmentForm = recordForm()
  const [historyOrderRef, setHistoryOrder] = editable<TrackingOrder | null>(null)
  const [adjustmentHistoryRef, setAdjustmentHistory] = editable<{
    items: AdjustmentHistoryEntry[]
    total: number
  }>({ items: [], total: 0 })
  const [historyPageRef, setHistoryPage] = editable(1)
  const [historyLoadingRef, setHistoryLoading] = editable(false)
  const historySequence = shallowRef(0)
  return {
    get data() {
      return dataRef.value
    },
    get profiles() {
      return profilesRef.value
    },
    get loading() {
      return loadingRef.value
    },
    get revisionId() {
      return revisionIdRef.value
    },
    get revisions() {
      return revisionsRef.value
    },
    get q() {
      return qRef.value
    },
    get scope() {
      return scopeRef.value
    },
    get typeScope() {
      return typeScopeRef.value
    },
    get preview() {
      return previewRef.value
    },
    get previewOpen() {
      return previewOpenRef.value
    },
    get saving() {
      return savingRef.value
    },
    get profileSearch() {
      return profileSearchRef.value
    },
    get profileEditorOpen() {
      return profileEditorOpenRef.value
    },
    get editingCode() {
      return editingCodeRef.value
    },
    get profileSaving() {
      return profileSavingRef.value
    },
    get orderDetailItem() {
      return orderDetailItemRef.value
    },
    get adjustingOrder() {
      return adjustingOrderRef.value
    },
    get adjustmentSaving() {
      return adjustmentSavingRef.value
    },
    get historyOrder() {
      return historyOrderRef.value
    },
    get adjustmentHistory() {
      return adjustmentHistoryRef.value
    },
    get historyPage() {
      return historyPageRef.value
    },
    get historyLoading() {
      return historyLoadingRef.value
    },
    setData,
    setProfiles,
    setLoading,
    setRevisionId,
    setRevisions,
    setQ,
    setScope,
    setTypeScope,
    setPreview,
    setPreviewOpen,
    setSaving,
    setProfileSearch,
    setProfileEditorOpen,
    setEditingCode,
    setProfileSaving,
    setOrderDetailItem,
    setAdjustingOrder,
    setAdjustmentSaving,
    setHistoryOrder,
    setAdjustmentHistory,
    setHistoryPage,
    setHistoryLoading,
    fileRef,
    loadSequence,
    profileForm,
    adjustmentForm,
    historySequence,
  }
}
