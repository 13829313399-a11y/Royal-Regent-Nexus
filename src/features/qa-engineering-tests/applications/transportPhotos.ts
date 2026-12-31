export type PhotoPlacement = {
  x: number
  y: number
  /** Horizontal scale. Older placements use the same scale on both axes. */
  scale: number
  scaleY?: number
  /** Clockwise degrees from the original orientation, defaulting to zero. */
  rotation?: number
}
export const minPhotoScale = 0.25
export const maxPhotoScale = 3
export const maxPhotoOffset = 400
export const maxPhotoShiftX = 800

export interface TransportPhoto {
  src: string
  width: number
  height: number
  /** Older records and untagged photos stay above the packaging caption. */
  group?: 1 | 2
  /** Travels with this image when it is edited, moved or saved. */
  caption?: string
  /** New uploads fit by strip size. Missing on photos using the legacy seven-row baseline. */
  fitVersion?: 2
  /** Report-only adjustments relative to this photo's automatic fit. */
  placement?: PhotoPlacement
}

export const photosPerStrip = 4
export const photoStripRows = 7
export const photoLimit = 12
export const photoCaptionLimit = 200
export type PhoneDetails = { group: 1 | 2; note: string }
export type PhotoGroup = 1 | 2
export type PhotoNotes = Partial<Record<PhotoGroup, string>>
export type NoteLimits = Record<PhotoGroup, number>
export const photoGroups = [1, 2] as const
export const photoNoteLimit = 32767 - '第一组备注：'.length

export function validNoteLimits(value: unknown): value is NoteLimits {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  return photoGroups.every(group => {
    const n = (value as NoteLimits)[group]
    return Number.isInteger(n) && n >= 0 && n <= photoNoteLimit
  })
}

export function validPhotoNotes(value: unknown, limits?: NoteLimits): value is PhotoNotes {
  return !!value && typeof value === 'object' && !Array.isArray(value)
    && Object.entries(value).every(([key, note]) =>
      (key === '1' || key === '2') && validPhoneDetails({ group: Number(key), note }, limits?.[Number(key) as PhotoGroup] ?? photoNoteLimit))
}

export function validGroupedUpload(photos: TransportPhoto[], notes: unknown, limits: NoteLimits): notes is PhotoNotes {
  return validPhotoNotes(notes, limits) && photos.every(p => p.group === 1 || p.group === 2)
    && photoGroups.every(group => !notes[group]?.trim() || photos.some(p => p.group === group))
}

export function appendPhotoNotes(previous: PhotoNotes | undefined, added: PhotoNotes) {
  const result: PhotoNotes = { ...previous }
  for (const group of photoGroups) {
    const text = added[group]?.trim()
    if (text) result[group] = [result[group], text].filter(Boolean).join('\n')
  }
  if (!validPhotoNotes(result)) throw new Error('请检查照片备注的长度和内容。')
  return result
}

function validNoteText(value: unknown, limit: number): value is string {
  return typeof value === 'string' && value.length <= limit
    && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff\ud800-\udfff]/u.test(value)
}

export function validPhotoCaption(value: unknown): value is string {
  return validNoteText(value, photoCaptionLimit)
}

// Also used for older phones that send one group at a time.
export function validPhoneDetails(value: unknown, limit: number): value is PhoneDetails {
  if (!value || typeof value !== 'object') return false
  const { group, note } = value as Partial<PhoneDetails>
  return (group === 1 || group === 2) && validNoteText(note, limit)
}

const maxSide = 1280
// Keep even a full set below the local workbook service's 16 MiB request limit.
const maxDataLength = 1024 * 1024

// Store camera frames and files in the same JPEG format used by the worksheet drawing.
export function encodeTransportPhoto(source: CanvasImageSource, width: number, height: number): TransportPhoto {
  if (!(width > 0 && height > 0)) throw new Error('照片尺寸无效')
  const scale = Math.min(1, maxSide / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(width * scale))
  canvas.height = Math.max(1, Math.round(height * scale))
  const context = canvas.getContext('2d')
  if (!context) throw new Error('无法处理照片')
  context.fillStyle = '#fff'
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(source, 0, 0, canvas.width, canvas.height)
  for (const quality of [0.9, 0.78, 0.6, 0.45]) {
    const photo = { src: canvas.toDataURL('image/jpeg', quality), width: canvas.width, height: canvas.height }
    if (validTransportPhotos([photo])) return photo
  }
  throw new Error('无法压缩照片')
}

export async function readTransportPhoto(file: File) {
  if (!/^image\/(jpeg|png|webp|heic|heif)$/i.test(file.type)) throw new Error('不支持的照片格式')
  const url = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    return encodeTransportPhoto(image, image.naturalWidth, image.naturalHeight)
  } finally {
    URL.revokeObjectURL(url)
  }
}

export function samePhotoPlacement(a?: PhotoPlacement, b?: PhotoPlacement) {
  return a?.x === b?.x && a?.y === b?.y && a?.scale === b?.scale
    && (a?.scaleY ?? a?.scale) === (b?.scaleY ?? b?.scale)
    && (a?.rotation ?? 0) === (b?.rotation ?? 0)
}

function validScale(scale: number) {
  return Number.isFinite(scale) && scale >= minPhotoScale && scale <= maxPhotoScale
}

function validPlacement(value: unknown): value is PhotoPlacement {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const { x, y, scale, scaleY, rotation } = value as PhotoPlacement
  return Number.isFinite(x) && Math.abs(x) <= maxPhotoShiftX
    && Number.isFinite(y) && Math.abs(y) <= maxPhotoOffset
    && validScale(scale) && (scaleY === undefined || validScale(scaleY))
    && (rotation === undefined || (Number.isFinite(rotation) && rotation >= 0 && rotation < 360))
}

export function validTransportPhotos(value: unknown): value is TransportPhoto[] {
  const validSize = (size: unknown) => typeof size === 'number' && Number.isInteger(size) && size > 0 && size <= maxSide
  return Array.isArray(value) && value.length <= photoLimit && value.every(photo =>
    photo && validSize(photo.width) && validSize(photo.height)
    && (photo.group === undefined || photo.group === 1 || photo.group === 2)
    && (photo.caption === undefined || validPhotoCaption(photo.caption))
    && (photo.fitVersion === undefined || photo.fitVersion === 2)
    && (photo.placement === undefined || validPlacement(photo.placement))
    && typeof photo.src === 'string' && photo.src.length <= maxDataLength
    && /^data:image\/jpeg;base64,\/9j\/[a-zA-Z0-9+/]+={0,2}$/.test(photo.src))
}
