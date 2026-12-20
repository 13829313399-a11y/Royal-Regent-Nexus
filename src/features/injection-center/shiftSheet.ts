import { http } from '@/lib/http'
import { api, revision, type Board, type Entry } from './model'

type SheetRow = Entry & { before: number | null; cell: string }
type Review = {
  day: string
  crew: string
  digest: string
  empty: number
  same: number
  issues: {
    machine: string
    mold: string
    cell: string
    shift: string
    reason: string
  }[]
  entries: SheetRow[]
}
export type SheetBatch = Review &
  ReturnType<typeof revision> & {
    factory: string
    actor: string
    file: File
    batch: Entry[]
  }
export function matchesBoard(sheet: SheetBatch, board: Board) {
  return (
    sheet.factory === board.factory &&
    sheet.actor === board.actor &&
    sheet.version === board.version &&
    sheet.catalogVersion === (board.catalogVersion ?? 0)
  )
}
export function sendSheet<T>(factory: string, file: File, opts: object, signal?: AbortSignal) {
  const form = new FormData()
  form.append('file', file)
  form.append('options', JSON.stringify({ ...opts, type: 'shift' }))
  return http.post<T>(api(factory) + '/import', form, {
    headers: { 'Content-Type': undefined },
    signal,
    timeout: 60000,
  })
}
export function sheetBatch(file: File, b: Board, data: Review): SheetBatch {
  return {
    ...data,
    ...revision(b),
    factory: b.factory,
    actor: b.actor,
    file,
    batch: data.entries.map(({ before, cell: _, ...e }) => ({
      ...e,
      actual: e.qty,
      qty: e.qty - (before ?? 0),
    })),
  }
}

export async function checkSheet(file: File, b: Board, signal?: AbortSignal) {
  const response = await sendSheet<Review>(b.factory, file, revision(b), signal)
  return sheetBatch(file, b, response.data)
}
