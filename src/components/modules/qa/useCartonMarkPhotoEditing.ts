import { reactive, ref, type Ref } from 'vue'
import { getApiErrorMessage } from '@/lib/http'
import type { CartonMarkPhotoSide } from './cartonMarkRecords'
import {
  clampRatio,
  cropImageBlob,
  getContainedImageFrame,
  isUsableCropSelection,
  normalizeCropSelection,
  rotateImageBlob,
  type NormalizedCropSelection,
} from '@/lib/imageCrop'

interface PhotoCropState {
  enabled: boolean
  isDragging: boolean
  startPoint: { x: number, y: number } | null
  selection: NormalizedCropSelection | null
  applied: boolean
  errorMessage: string
}

export function useCartonMarkPhotoEditing(
  captureContext: () => () => boolean,
  createImageUrl: (blob: Blob) => string,
  revokeImageUrl: (url: string) => void,
  clearPhotoSelection: (side: CartonMarkPhotoSide, clearComparison: boolean) => void,
  photoErrorMessage: Ref<string>,
  photoSuccessMessage: Ref<string>,
) {
  const selectedFrontPhotoFile = ref<File | null>(null)
  const selectedSidePhotoFile = ref<File | null>(null)
  const selectedFrontBatchFiles = ref<File[]>([])
  const selectedSideBatchFiles = ref<File[]>([])
  const activeFrontBatchPhotoIndex = ref(0)
  const activeSideBatchPhotoIndex = ref(0)
  const croppedBatchPhotoIndexes = reactive<Record<CartonMarkPhotoSide, number[]>>({
    front: [],
    side: [],
  })
  const selectedFrontPreviewUrl = ref('')
  const selectedSidePreviewUrl = ref('')
  const frontPreviewImage = ref<HTMLImageElement | null>(null)
  const sidePreviewImage = ref<HTMLImageElement | null>(null)
  const photoPreviewRenderTick = ref(0)
  const photoCropState = reactive<Record<CartonMarkPhotoSide, PhotoCropState>>({
    front: createPhotoCropState(),
    side: createPhotoCropState(),
  })
  const isRotatingPhoto = reactive<Record<CartonMarkPhotoSide, boolean>>({
    front: false,
    side: false,
  })


  function createPhotoCropState(): PhotoCropState {
    return {
      enabled: false,
      isDragging: false,
      startPoint: null,
      selection: null,
      applied: false,
      errorMessage: '',
    }
  }

  function resetPhotoCropState(side: CartonMarkPhotoSide, keepApplied = false) {
    const state = photoCropState[side]
    state.enabled = false
    state.isDragging = false
    state.startPoint = null
    state.selection = null
    state.errorMessage = ''
    if (!keepApplied) {
      state.applied = false
    }
  }

  function getPhotoPreviewImage(side: CartonMarkPhotoSide) {
    return side === 'front' ? frontPreviewImage.value : sidePreviewImage.value
  }

  function getSelectedPhotoFile(side: CartonMarkPhotoSide) {
    return side === 'front' ? selectedFrontPhotoFile.value : selectedSidePhotoFile.value
  }

  function setSelectedPhotoFile(side: CartonMarkPhotoSide, file: File) {
    if (side === 'front') {
      selectedFrontPhotoFile.value = file
      if (selectedFrontPreviewUrl.value) {
        revokeImageUrl(selectedFrontPreviewUrl.value)
      }
      selectedFrontPreviewUrl.value = createImageUrl(file)
      return
    }

    selectedSidePhotoFile.value = file
    if (selectedSidePreviewUrl.value) {
      revokeImageUrl(selectedSidePreviewUrl.value)
    }
    selectedSidePreviewUrl.value = createImageUrl(file)
  }

  function getBatchPhotoFiles(side: CartonMarkPhotoSide) {
    return side === 'front' ? selectedFrontBatchFiles.value : selectedSideBatchFiles.value
  }

  function setBatchPhotoFiles(side: CartonMarkPhotoSide, files: File[]) {
    if (side === 'front') {
      selectedFrontBatchFiles.value = files
      return
    }

    selectedSideBatchFiles.value = files
  }

  function getActiveBatchPhotoIndex(side: CartonMarkPhotoSide) {
    return side === 'front' ? activeFrontBatchPhotoIndex.value : activeSideBatchPhotoIndex.value
  }

  function setActiveBatchPhotoIndex(side: CartonMarkPhotoSide, index: number) {
    if (side === 'front') {
      activeFrontBatchPhotoIndex.value = index
      return
    }

    activeSideBatchPhotoIndex.value = index
  }

  function getBatchPhotoPositionLabel(side: CartonMarkPhotoSide) {
    const files = getBatchPhotoFiles(side)
    if (!files.length) return '未选择图片'

    return `第 ${getActiveBatchPhotoIndex(side) + 1} / ${files.length} 张`
  }

  function canMoveBatchPhoto(side: CartonMarkPhotoSide, direction: -1 | 1) {
    const nextIndex = getActiveBatchPhotoIndex(side) + direction
    return nextIndex >= 0 && nextIndex < getBatchPhotoFiles(side).length
  }

  function isActiveBatchPhotoCropped(side: CartonMarkPhotoSide) {
    return croppedBatchPhotoIndexes[side].includes(getActiveBatchPhotoIndex(side))
  }

  function resetBatchPhotoCropMarks(side: CartonMarkPhotoSide) {
    croppedBatchPhotoIndexes[side] = []
  }

  function markActiveBatchPhotoCropped(side: CartonMarkPhotoSide) {
    const index = getActiveBatchPhotoIndex(side)
    if (!croppedBatchPhotoIndexes[side].includes(index)) {
      croppedBatchPhotoIndexes[side].push(index)
    }
  }

  function showBatchPhotoAt(side: CartonMarkPhotoSide, index: number) {
    const files = getBatchPhotoFiles(side)
    const nextFile = files[index]
    if (!nextFile) return

    clearPhotoSelection(side, false)
    setActiveBatchPhotoIndex(side, index)
    setSelectedPhotoFile(side, nextFile)
    photoPreviewRenderTick.value += 1
  }

  function switchActiveBatchPhoto(side: CartonMarkPhotoSide, direction: -1 | 1) {
    if (!canMoveBatchPhoto(side, direction)) return
    showBatchPhotoAt(side, getActiveBatchPhotoIndex(side) + direction)
  }

  function enablePhotoCrop(side: CartonMarkPhotoSide) {
    const state = photoCropState[side]
    state.enabled = true
    state.isDragging = false
    state.startPoint = null
    state.selection = null
    state.errorMessage = ''
    photoErrorMessage.value = ''
    photoSuccessMessage.value = ''
    photoPreviewRenderTick.value += 1
  }

  function cancelPhotoCrop(side: CartonMarkPhotoSide) {
    resetPhotoCropState(side, true)
  }

  function getCropPointFromPointer(event: PointerEvent) {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
    return {
      x: clampRatio((event.clientX - rect.left) / Math.max(1, rect.width)),
      y: clampRatio((event.clientY - rect.top) / Math.max(1, rect.height)),
    }
  }

  function startPhotoCrop(event: PointerEvent, side: CartonMarkPhotoSide) {
    const state = photoCropState[side]
    if (!state.enabled) return

    event.preventDefault()
    ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
    const point = getCropPointFromPointer(event)
    state.isDragging = true
    state.startPoint = point
    state.selection = {
      x: point.x,
      y: point.y,
      width: 0,
      height: 0,
    }
  }

  function movePhotoCrop(event: PointerEvent, side: CartonMarkPhotoSide) {
    const state = photoCropState[side]
    if (!state.enabled || !state.isDragging || !state.startPoint) return

    event.preventDefault()
    state.selection = normalizeCropSelection(state.startPoint, getCropPointFromPointer(event))
  }

  function finishPhotoCrop(event: PointerEvent, side: CartonMarkPhotoSide) {
    const state = photoCropState[side]
    if (!state.isDragging) return

    movePhotoCrop(event, side)
    state.isDragging = false
    state.startPoint = null
    ;(event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId)
  }

  function getPhotoCropFrameStyle(side: CartonMarkPhotoSide) {
    photoPreviewRenderTick.value
    const image = getPhotoPreviewImage(side)
    if (!image) {
      return {
        inset: '0px',
      }
    }

    const frame = getContainedImageFrame(
      image.clientWidth,
      image.clientHeight,
      image.naturalWidth,
      image.naturalHeight,
    )

    return {
      left: `${frame.left}px`,
      top: `${frame.top}px`,
      width: `${frame.width}px`,
      height: `${frame.height}px`,
    }
  }

  function getPhotoCropSelectionStyle(side: CartonMarkPhotoSide) {
    const selection = photoCropState[side].selection
    if (!selection) {
      return {
        display: 'none',
      }
    }

    return {
      left: `${selection.x * 100}%`,
      top: `${selection.y * 100}%`,
      width: `${selection.width * 100}%`,
      height: `${selection.height * 100}%`,
    }
  }

  function handlePhotoPreviewLoad() {
    photoPreviewRenderTick.value += 1
  }

  function buildCroppedPhotoFileName(fileName: string) {
    const dotIndex = fileName.lastIndexOf('.')
    if (dotIndex <= 0) {
      return `${fileName}-crop.png`
    }

    return `${fileName.slice(0, dotIndex)}-crop.png`
  }

  function buildRotatedPhotoFileName(fileName: string, direction: 'left' | 'right') {
    const dotIndex = fileName.lastIndexOf('.')
    const baseName = dotIndex > 0 ? fileName.slice(0, dotIndex) : fileName
    return `${baseName}-rotate-${direction}.png`
  }

  async function rotateActiveBatchPhoto(side: CartonMarkPhotoSide, degrees: -90 | 90) {
    const file = getSelectedPhotoFile(side)
    if (!file || isRotatingPhoto[side]) return
    const isCurrent = captureContext()
    const requestedIndex = getActiveBatchPhotoIndex(side)

    isRotatingPhoto[side] = true
    photoErrorMessage.value = ''
    photoSuccessMessage.value = ''
    try {
      const direction = degrees < 0 ? 'left' : 'right'
      const rotatedFile = await rotateImageBlob(
        file,
        degrees,
        buildRotatedPhotoFileName(file.name, direction),
      )
      if (!isCurrent()) return
      const files = [...getBatchPhotoFiles(side)]
      if (!files[requestedIndex]) return
      files[requestedIndex] = rotatedFile
      setBatchPhotoFiles(side, files)
      if (getActiveBatchPhotoIndex(side) === requestedIndex) {
        setSelectedPhotoFile(side, rotatedFile)
        resetPhotoCropState(side, true)
        photoPreviewRenderTick.value += 1
      }
      photoSuccessMessage.value = `${side === 'front' ? '正唛' : '侧唛'}第 ${requestedIndex + 1} 张已${degrees < 0 ? '向左' : '向右'}旋转 90°，将使用旋转后的图片核对。`
    } catch (error) {
      if (isCurrent()) {
        photoErrorMessage.value = getApiErrorMessage(error)
      }
    } finally {
      isRotatingPhoto[side] = false
    }
  }

  async function applyPhotoCrop(side: CartonMarkPhotoSide) {
    const state = photoCropState[side]
    const file = getSelectedPhotoFile(side)
    if (!file) return

    if (!isUsableCropSelection(state.selection)) {
      state.errorMessage = '请框选完整箱唛区域后再应用。'
      return
    }

    const isCurrent = captureContext()
    try {
      const croppedFile = await cropImageBlob(file, state.selection as NormalizedCropSelection, buildCroppedPhotoFileName(file.name))
      if (!isCurrent() || getSelectedPhotoFile(side) !== file) return
      setSelectedPhotoFile(side, croppedFile)
      const files = [...getBatchPhotoFiles(side)]
      files[getActiveBatchPhotoIndex(side)] = croppedFile
      setBatchPhotoFiles(side, files)
      markActiveBatchPhotoCropped(side)
      resetPhotoCropState(side)
      photoCropState[side].applied = true
      photoSuccessMessage.value = side === 'front'
        ? '正唛已裁剪为箱唛区域，将使用裁剪图自动核对。'
        : '侧唛已裁剪为箱唛区域，将使用裁剪图自动核对。'
      photoPreviewRenderTick.value += 1
    } catch (error) {
      if (isCurrent() && getSelectedPhotoFile(side) === file) state.errorMessage = getApiErrorMessage(error)
    }
  }

  return {
    selectedFrontPhotoFile,
    selectedSidePhotoFile,
    selectedFrontBatchFiles,
    selectedSideBatchFiles,
    croppedBatchPhotoIndexes,
    selectedFrontPreviewUrl,
    selectedSidePreviewUrl,
    frontPreviewImage,
    sidePreviewImage,
    photoPreviewRenderTick,
    photoCropState,
    isRotatingPhoto,
    resetPhotoCropState,
    setSelectedPhotoFile,
    getBatchPhotoFiles,
    setBatchPhotoFiles,
    setActiveBatchPhotoIndex,
    getBatchPhotoPositionLabel,
    canMoveBatchPhoto,
    isActiveBatchPhotoCropped,
    resetBatchPhotoCropMarks,
    showBatchPhotoAt,
    switchActiveBatchPhoto,
    enablePhotoCrop,
    cancelPhotoCrop,
    startPhotoCrop,
    movePhotoCrop,
    finishPhotoCrop,
    getPhotoCropFrameStyle,
    getPhotoCropSelectionStyle,
    handlePhotoPreviewLoad,
    rotateActiveBatchPhoto,
    applyPhotoCrop,
  }
}
