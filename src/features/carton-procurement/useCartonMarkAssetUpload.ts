import { computed, nextTick, ref, type Ref } from 'vue'
import { cartonMarkApi, type CartonMarkAsset, type CartonMarkAssetUploadResult, type CartonMarkUploadOptions } from '@/api/cartonMark'
import { checkUploadReceipt, validateUploadFile } from '@/features/carton-procurement/quickUploadQueue'
import { canQuickAsset, internalDepartments, responseStatus } from '@/features/carton-procurement/quickAssets'
import { getApiErrorMessage } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import { useAuthStore } from '@/stores/auth'

interface UploadContext {
  props: {
    factoryId: string
    detailsOnly?: boolean
    managementMode?: 'association' | 'photos'
    initialAssetId?: string
    savedAudienceRevision?: number
  }
  canWrite: Readonly<Ref<boolean>>
  busy: Ref<boolean>
  error: Ref<string>
  recipients: Ref<{ id: string; name: string }[]>
  uploadSharing: Ref<'SUPPLIER' | 'INTERNAL'>
  uploadSupplierId: Ref<string>
  addedRevisionIds: Ref<string[]>
  usageOf: (asset: CartonMarkAsset) => string
  context: () => { generation: number; signal: AbortSignal }
  onSaved: () => Promise<void>
}

export function useCartonMarkAssetUpload({
  props, canWrite, busy, error, recipients, uploadSharing, uploadSupplierId, addedRevisionIds,
  usageOf, context, onSaved,
}: UploadContext) {
  const auth = useAuthStore()
  const results = ref<CartonMarkAssetUploadResult[]>([])
  const pendingFiles = ref<File[]>([])
  const pendingOptions = ref<CartonMarkUploadOptions[]>([])
  const activeUpload = ref('')
  const outcomeSlots = new Map<string, number>()
  const frozenOptions = new Map<string, CartonMarkUploadOptions>()
  const uploadOwners = computed(() => internalDepartments.filter(department => canQuickAsset(auth, props.factoryId, department, 'manage')))
  const uploadOwner = ref<import('@/api/cartonQuickAssets').AssetDepartment | ''>('')
  const replacement = ref<CartonMarkAsset | null>(null)
  const fileInput = ref<HTMLInputElement | null>(null)

  function uploadRevision(asset: CartonMarkAsset) {
    if (!canWrite.value || busy.value || props.managementMode || usageOf(asset) === 'HISTORY' || asset.workflow?.superseded_by_asset_id || asset.photo_group_id || asset.kind === 'text') return
    replacement.value = asset; pendingFiles.value = []; pendingOptions.value = []; results.value = []; outcomeSlots.clear(); frozenOptions.clear()
    void nextTick(() => fileInput.value?.click())
  }
  function selectFiles(files: File[]) {
    if (frozenOptions.size) { error.value = '请先核对上一件上传结果，再选择新文件。'; return }
    if (!canWrite.value || busy.value) return
    if (replacement.value && files.length > 1) { error.value = '每次请选择一个修改稿文件。'; return }
    pendingFiles.value = files
    pendingOptions.value = files.map(() => ({ status: replacement.value ? 'PENDING' : 'DRAFT', note: '', request_id: createRandomUuid(),
      ...(replacement.value ? { previous_asset_id: replacement.value.id,
        previous_revision: replacement.value.id === props.initialAssetId
          ? Math.max(replacement.value.revision, props.savedAudienceRevision ?? 0) : replacement.value.revision } : {}) }))
    results.value = []
    frozenOptions.clear(); outcomeSlots.clear()
    error.value = ''
    if (fileInput.value) fileInput.value.value = ''
  }

  async function upload(only?: number) {
    if (!canWrite.value || busy.value || !pendingFiles.value.length) return
    const { generation: current, signal } = context()
    const factory = props.factoryId
    const files = [...pendingFiles.value]
    const options = pendingOptions.value.map(option => ({ ...option }))
    const selected = only === undefined ? files.map((_, index) => index) : [only]
    if (!replacement.value && uploadSharing.value === 'SUPPLIER' && !recipients.value.some(row => row.id === uploadSupplierId.value)) {
      error.value = '请选择共享给哪家供应商，或选择仅内部可见。'; return
    }
    if (files.length > 50 || files.reduce((sum, file) => sum + file.size, 0) > 100 * 1024 * 1024) {
      error.value = '每批最多 50 个文件、合计 100 MB，单个文件最多 20 MB。'
      return
    }
    if (uploadOwners.value.length > 1 && !uploadOwners.value.some(owner => owner === uploadOwner.value) && !replacement.value) {
      error.value = '请选择本次资料归属部门。'; return
    }
    busy.value = true
    error.value = ''
    const done = new Set<number>()
    try {
      for (const index of selected) {
        const file = files[index]!
        const option = options[index]!
        const key = option.request_id!
        const body = frozenOptions.get(key) ?? {
          ...option,
          ...(!replacement.value ? { sharing_mode: uploadSharing.value,
            supplier_id: uploadSharing.value === 'SUPPLIER' ? uploadSupplierId.value : undefined,
            owner_department: uploadOwner.value || uploadOwners.value[0] } : {}),
        }
        activeUpload.value = file.name
        let outcome: Awaited<ReturnType<typeof cartonMarkApi.uploadAssets>>[number] | undefined
        const validation = validateUploadFile(file)
        try {
          if (validation) outcome = { file_name: file.name, status: 'failed', message: validation, asset: null }
          else [outcome] = await cartonMarkApi.uploadAssets(factory, [file], signal, [body])
        } catch (cause) {
          if (current !== context().generation) return
          const status = responseStatus(cause)
          if (status === undefined || status >= 500 || frozenOptions.has(key)) {
            outcome = await checkUploadReceipt(() => cartonMarkApi.uploadResult(factory, key, signal))
            if (current !== context().generation) return
            if (!outcome) {
              frozenOptions.set(key, body)
              error.value = `${file.name} 的保存结果待核对。请重试该件，后面的文件已暂停。`
              break
            }
          } else {
            outcome = { file_name: file.name, status: 'failed', message: getApiErrorMessage(cause), asset: null }
          }
        }
        if (current !== context().generation) return
        if (!outcome) {
          frozenOptions.set(key, body)
          error.value = `${file.name} 未返回保存结果，请原样重试该件。`
          break
        }
        frozenOptions.delete(key)
        const existing = outcomeSlots.get(key)
        if (existing === undefined) {
          outcomeSlots.set(key, results.value.length)
          results.value.push(outcome)
        } else results.value[existing] = outcome
        if (outcome.status !== 'failed') {
          done.add(index)
          if (props.detailsOnly && outcome.asset) addedRevisionIds.value.push(outcome.asset.id)
        }
      }
      pendingFiles.value = files.filter((_, index) => !done.has(index))
      pendingOptions.value = options.filter((_, index) => !done.has(index))
      if (!pendingFiles.value.length) replacement.value = null
      if (done.size) await onSaved()
    } finally {
      if (current === context().generation) { busy.value = false; activeUpload.value = '' }
    }
  }

  function chooseFiles() { if (canWrite.value && !busy.value) fileInput.value?.click() }
  function resetUpload() {
    pendingFiles.value = []
    pendingOptions.value = []
    replacement.value = null
    frozenOptions.clear()
    outcomeSlots.clear()
    uploadOwner.value = ''
    activeUpload.value = ''
  }

  return {
    results, pendingFiles, pendingOptions, activeUpload, uploadOwners, uploadOwner, replacement,
    fileInput, uploadRevision, selectFiles, upload, chooseFiles, resetUpload,
  }
}
