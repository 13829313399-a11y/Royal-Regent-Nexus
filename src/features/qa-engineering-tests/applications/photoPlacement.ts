import {
  maxPhotoOffset, maxPhotoScale, maxPhotoShiftX, minPhotoScale, photoStripRows, type PhotoPlacement, type TransportPhoto,
} from './transportPhotos'
import { transportWidth } from './transportStructure'

export const originalPlacement: PhotoPlacement = { x: 0, y: 0, scale: 1 }
const padding = 6
const rowHeight = 28
const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(n, high))

// Side-by-side editing can stretch cover rows. Do not let these extra pixels redefine 100%.
export function photoBaseHeight(heights?: number[], start = 0, rows = photoStripRows) {
  const standard = rows * rowHeight
  const actual = heights?.slice(start, start + rows).reduce((a, b) => a + b, 0)
  return Math.min(standard, actual || standard)
}

// Fit to the report width before applying manual adjustments. Portraits share the
// row with landscape shots without stretching or setting an unbounded row height.
function automaticSize(photo: TransportPhoto, slotWidth: number, count: number) {
  // Splitting the description column can widen the editor beyond the printed
  // report. Keep the initial zoom within the row height reserved for that report.
  const reportWidth = Math.min(transportWidth, slotWidth * count)
  const available = reportWidth / count - 2 * padding
  const maxWidth = count === 1 ? Math.min(available, reportWidth * 0.52) : available
  const maxHeight = reportWidth * (count === 1 ? 0.39 : count === 2 ? 0.36 : count === 3 ? 0.25 : 0.22)
  const scale = Math.min(Math.max(1, maxWidth) / photo.width, maxHeight / photo.height)
  return { width: photo.width * scale, height: photo.height * scale }
}

export function photoFit(photo: TransportPhoto, slotWidth: number, baseHeight: number, count = 1) {
  const maxWidth = Math.max(1, slotWidth - 2 * padding)
  if (photo.fitVersion === 2) {
    return { ...automaticSize(photo, slotWidth, count), maxWidth, slotWidth, baseHeight }
  }
  // Saved placements without a fit version use the original seven-row baseline.
  const fit = Math.min(maxWidth / photo.width, Math.max(1, baseHeight - 2 * padding) / photo.height)
  return { width: photo.width * fit, height: photo.height * fit, maxWidth, slotWidth, baseHeight }
}

type Fit = ReturnType<typeof photoFit>
export function axes(degrees: number) {
  const radians = degrees * Math.PI / 180
  return { cos: Math.cos(radians), sin: Math.sin(radians) }
}

function dimensions(fit: Fit, p: PhotoPlacement) {
  const rotation = ((p.rotation ?? 0) % 360 + 360) % 360
  const { cos, sin } = axes(rotation)
  const horizontal = Math.abs(cos) * fit.width
  const vertical = Math.abs(sin) * fit.height
  let sx = clamp(p.scale, minPhotoScale, maxPhotoScale)
  let sy = clamp(p.scaleY ?? p.scale, minPhotoScale, maxPhotoScale)
  const total = horizontal * sx + vertical * sy
  if (total > fit.maxWidth + 1e-8) {
    // Rotating a tall image into a narrow cell can require a smaller frame.
    const ratio = fit.maxWidth / total
    sx = Math.max(minPhotoScale, sx * ratio)
    sy = Math.max(minPhotoScale, sy * ratio)
    if (sx === minPhotoScale && vertical > 0) sy = (fit.maxWidth - horizontal * sx) / vertical
    else if (sy === minPhotoScale && horizontal > 0) sx = (fit.maxWidth - vertical * sy) / horizontal
  }
  const width = fit.width * sx
  const height = fit.height * sy
  const boundWidth = horizontal * sx + vertical * sy
  const boundHeight = Math.abs(sin) * width + Math.abs(cos) * height
  const top = Math.max(padding, (fit.baseHeight - boundHeight) / 2)
  return { sx, sy, rotation, width, height, boundWidth, boundHeight, top }
}

// x is measured from the slot centre. y is measured from the default top of the rotated bounds.
export function constrainPhoto(fit: Fit, p: PhotoPlacement): PhotoPlacement {
  const { sx, sy, rotation, boundWidth, top } = dimensions(fit, p)
  const room = Math.max(0, Math.min(maxPhotoShiftX, (fit.maxWidth - boundWidth) / 2))
  return {
    x: clamp(p.x, -room, room),
    y: clamp(p.y, Math.max(-maxPhotoOffset, -top), maxPhotoOffset),
    scale: sx,
    ...(Math.abs(sy - sx) > 1e-9 && { scaleY: sy }),
    ...(rotation && { rotation }),
  }
}

// The browser and DrawingML both rotate the unturned rectangle about its centre.
export function photoBox(photo: TransportPhoto, slotWidth: number, baseHeight: number, height: number, count = 1) {
  const fit = photoFit(photo, slotWidth, baseHeight, count)
  const p = constrainPhoto(fit, photo.placement ?? originalPlacement)
  const d = dimensions(fit, p)
  const ratio = Math.min(1, Math.max(1, height - 2 * padding) / d.boundHeight)
  const w = d.width * ratio
  const h = d.height * ratio
  const boundHeight = d.boundHeight * ratio
  const centerX = slotWidth / 2 + p.x
  const centerY = clamp(d.top + p.y, 0, height - boundHeight) + boundHeight / 2
  return {
    left: centerX - w / 2, top: centerY - h / 2, width: w, height: h, rotation: d.rotation,
    centerX, centerY, boundWidth: d.boundWidth * ratio, boundHeight,
  }
}

export type PhotoBox = ReturnType<typeof photoBox>

function centered(fit: Fit, p: PhotoPlacement, centerX: number, centerY: number) {
  const d = dimensions(fit, p)
  return constrainPhoto(fit, { ...p, x: centerX - fit.slotWidth / 2, y: centerY - d.boundHeight / 2 - d.top })
}

export function rotatePhoto(fit: Fit, p: PhotoPlacement, box: PhotoBox, rotation: number) {
  return centered(fit, { ...p, rotation }, box.centerX, box.centerY)
}

// Shared by the +/- buttons and all four corners. Keep the current aspect ratio after stretching.
export function scalePhoto(fit: Fit, p: PhotoPlacement, factor: number): PhotoPlacement {
  const d = dimensions(fit, p)
  const min = minPhotoScale / Math.min(d.sx, d.sy)
  const max = Math.min(maxPhotoScale / Math.max(d.sx, d.sy), fit.maxWidth / d.boundWidth)
  const ratio = clamp(factor, min, max)
  return constrainPhoto(fit, { ...p, scale: Number((d.sx * ratio).toFixed(10)), scaleY: Number((d.sy * ratio).toFixed(10)) })
}

// A side changes one local axis. Project the pointer into image coordinates, then turn the
// change in centre back into sheet coordinates so the opposite handle stays fixed until an edge.
export function resizePhoto(fit: Fit, p: PhotoPlacement, box: PhotoBox, dir: { x: number; y: number },
  dx: number, dy: number) {
  const { cos, sin } = axes(box.rotation)
  const localX = (cos * dx + sin * dy) * dir.x
  const localY = (cos * dy - sin * dx) * dir.y
  const { width: w, height: h } = box
  const spare = Math.max(0, fit.maxWidth - box.boundWidth)
  let next: PhotoPlacement
  if (dir.x && dir.y) {
    next = scalePhoto(fit, p, 1 + (localX * w + localY * h) / (w * w + h * h))
  } else if (dir.x) {
    const change = Math.abs(cos) < 1e-9 ? localX : Math.min(localX, spare / Math.abs(cos))
    next = { ...p, scale: (w + change) / fit.width, scaleY: p.scaleY ?? p.scale }
  } else {
    const change = Math.abs(sin) < 1e-9 ? localY : Math.min(localY, spare / Math.abs(sin))
    next = { ...p, scaleY: (h + change) / fit.height }
  }
  const d = dimensions(fit, next)
  const x = dir.x * (d.width - w) / 2
  const y = dir.y * (d.height - h) / 2
  return centered(fit, next, box.centerX + cos * x - sin * y, box.centerY + sin * x + cos * y)
}

// Use one centre line for mixed orientations. Changes to a neighbour's zoom
// can extend the strip but must not move that centre line.
export function stripBaseRows(photos: TransportPhoto[], reportWidth: number) {
  let rows = photoStripRows
  for (const photo of photos) {
    if (photo.fitVersion !== 2) continue
    const { height } = automaticSize(photo, reportWidth / photos.length, photos.length)
    rows = Math.max(rows, Math.ceil((height + 2 * padding) / rowHeight))
  }
  return rows
}

export function stripRows(photos: TransportPhoto[], reportWidth: number, baseRows = stripBaseRows(photos, reportWidth)) {
  let rows = baseRows
  for (const photo of photos) {
    if (!photo.placement) continue
    const base = photoBaseHeight(undefined, 0, photo.fitVersion === 2 ? baseRows : photoStripRows)
    const box = photoBox(photo, reportWidth / photos.length, base, Infinity, photos.length)
    const bottom = box.centerY + box.boundHeight / 2
    rows = Math.max(rows, Math.ceil((bottom + padding) / rowHeight - 1e-8))
  }
  return rows
}
