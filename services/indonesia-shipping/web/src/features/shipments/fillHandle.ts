export const fillMime = 'application/x-shipment-fill'
type Fill = (source: number, target: number, field: string) => void
export function fillToEnd(fill: Fill, source: number, count: number, field: string) {
  fill(source, count - 1, field)
}
export function dropFill(fill: Fill, event: DragEvent, target: number, field: string) {
  const raw = event.dataTransfer?.getData(fillMime)
  if (!raw) return
  try {
    const p = JSON.parse(raw)
    if (p.field === field && Number.isInteger(p.row)) fill(p.row, target, field)
  } catch {
    /* unrelated drag content */
  }
}
