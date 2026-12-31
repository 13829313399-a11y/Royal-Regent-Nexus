import type { ApplicationScope } from './factory'
import { applicationName, applicationSnapshot, blankSignOff, currentApplication, isApplication, type ApplicationForm } from './application'
import { newWorkbookId } from '../ep/localWorkbook'
import { photoLimit, validTransportPhotos } from './transportPhotos'
import { transportPhotoStore } from './transportPhotoStore'

export interface ApplicationRecord {
  id: string
  workbookId: string
  // Display only. The Windows service resolves the original by workbookId.
  filePath?: string
  // Retain a number even when this revision was saved without the desktop service.
  sequence?: number
  photoCount?: number
  createdAt: number
  updatedAt: number
  form: ApplicationForm
}

const idPattern = /^\d{8}-\d{6}-[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/
const clock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
export const applicationTime = (time: number) => clock.format(time).replaceAll('/', '-')

// Read the prefix from the saved number even if the option has since been removed.
export function reportNumberParts(value: string) {
  const match = /^(.+?)(\d{4}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))(\d{3,16})$/.exec(value.trim())
  return match && { prefix: match[1]!, date: match[2]!, sequence: match[3]! }
}

export function applicationFileName(record: ApplicationRecord) {
  const saved = record.filePath?.split(/[\\/]/).pop()
  return saved || applicationName(record.form, record.createdAt, record.sequence) + '.xlsx'
}

function nextSequence(name: string, records: ApplicationRecord[]) {
  const prefix = name.slice(0, -2).toLowerCase()
  let number = 1
  for (const record of records) {
    const filename = applicationFileName(record).toLowerCase()
    if (!filename.startsWith(prefix)) continue
    const match = /^(\d{2,8})\.xlsx$/.exec(filename.slice(prefix.length))
    if (match) number = Math.max(number, Number(match[1]) + 1)
  }
  return number
}

export function applicationForSave(form: ApplicationForm, filledAt: number, workbookId: string, records: ApplicationRecord[]) {
  if (form.documentName.trim()) return form
  const existing = records.find(record => record.workbookId === workbookId)
  const name = applicationName(form, filledAt)
  const sequence = existing ? existing.sequence ?? 1 : nextSequence(name, records)
  return { ...form, documentName: applicationName(form, filledAt, sequence) }
}

// Old page-only drafts have neither a path nor a number. Assign in filing order
// without rewriting their storage or renumbering a registered workbook.
function numberLegacyRecords(records: ApplicationRecord[]) {
  const missing = records.filter(r => !r.filePath && !r.sequence && !r.form.documentName.trim())
  if (!missing.length) return
  const taken = new Set(records.filter(r => r.filePath || r.sequence || r.form.documentName.trim())
    .map(record => applicationFileName(record).toLowerCase()))
  const next = new Map<string, number>()
  for (const record of missing.sort((a, b) => a.createdAt - b.createdAt || a.id.localeCompare(b.id))) {
    const prefix = applicationName(record.form, record.createdAt).slice(0, -2).toLowerCase()
    let sequence = next.get(prefix) ?? 1
    while (taken.has(prefix + String(sequence).padStart(2, '0') + '.xlsx')) sequence++
    record.sequence = sequence
    next.set(prefix, sequence + 1)
  }
}

function validTime(value: unknown) {
  return typeof value === 'number' && Number.isFinite(new Date(value).getTime())
}

function withLock<T>(key: string, commit: () => T) {
  return navigator.locks ? navigator.locks.request(key, commit) : Promise.resolve().then(commit)
}

// Each page record has its own key. A changed revision always gets a fresh desktop file ID.
export function applicationRecords(scope: ApplicationScope) {
  const prefix = `rr.qa.application.v1:${scope.factoryId}:${encodeURIComponent(scope.userId)}:`
  // Keep the download marker separate so downloading never rewrites a legacy form.
  const downloadPrefix = prefix + 'download:'
  const numberPrefix = prefix + 'qat:'
  function read(key: string): ApplicationRecord | null {
    const raw = localStorage.getItem(key)
    if (raw === null) return null
    const data = JSON.parse(raw)
    // Upgrade older page records in memory only. Never infer a result from a tick.
    if (data?.form && typeof data.form === 'object') {
      data.form = { results: {}, safetyOtherText: '', otherText: '', reportNumber: '', ...blankSignOff, ...data.form }
      if (typeof data.filePath !== 'string' || !/\.xlsx$/i.test(data.filePath)) delete data.filePath
      if (!Number.isSafeInteger(data.sequence) || data.sequence < 1) delete data.sequence
    }
    if (typeof data?.id !== 'string' || !idPattern.test(data.id) || prefix + data.id !== key
      || typeof data.workbookId !== 'string' || !idPattern.test(data.workbookId)
      || !validTime(data.createdAt) || !validTime(data.updatedAt) || !isApplication(data.form)
      || (data.photoCount !== undefined && (!Number.isInteger(data.photoCount) || data.photoCount < 1 || data.photoCount > photoLimit))
      || (data.form.factoryId ?? 'huaxing') !== scope.factoryId) {
      throw new Error('申请表记录格式异常')
    }
    data.form = currentApplication(data.form)
    return data
  }

  function list() {
    const records: ApplicationRecord[] = []
    let unreadable = 0
    for (let index = 0; index < localStorage.length; index++) {
      const key = localStorage.key(index)
      if (!key?.startsWith(prefix) || key.startsWith(downloadPrefix) || key.startsWith(numberPrefix)) continue
      try {
        const record = read(key)
        if (record) records.push(record)
      } catch { unreadable++ }
    }
    numberLegacyRecords(records)
    return { records: records.sort((a, b) => b.updatedAt - a.updatedAt), unreadable }
  }

  // All K4 prefixes share the original daily counter and lock.
  function nextReportNumber(day: string, records: ApplicationRecord[], reportPrefix: string) {
    const date = day.replaceAll('-', '')
    let last = Number(localStorage.getItem(numberPrefix + day) ?? 0)
    for (const { form } of records) {
      const parts = reportNumberParts(form.reportNumber)
      if (parts?.date === date) last = Math.max(last, Number(parts.sequence))
    }
    if (last < 0 || !Number.isSafeInteger(last + 1)) throw new Error('当日报告编号异常，请检查本机申请表记录。')
    const sequence = last + 1
    return { number: reportPrefix + date + String(sequence).padStart(3, '0'), sequence }
  }

  function reserveReportNumber(day: string, reportPrefix = 'QAT') {
    const key = numberPrefix + day
    // Recheck under the same lock across tabs. A desktop copy can outlive its page record.
    return withLock(key, () => {
      const { number, sequence } = nextReportNumber(day, list().records, reportPrefix)
      localStorage.setItem(key, String(sequence))
      return number
    })
  }

  function change<T>(id: string, previous: ApplicationRecord | undefined, apply: (key: string) => T) {
    if (previous && (previous.form.factoryId ?? 'huaxing') !== scope.factoryId) throw new Error('申请单厂区不符。')
    const key = prefix + id
    const commit = () => {
      if (read(key)?.workbookId !== previous?.workbookId) {
        throw new Error('申请表已在其他页面修改或删除，请重新选取记录。')
      }
      return apply(key)
    }
    return withLock(key, commit)
  }

  async function withPhotos(record: ApplicationRecord): Promise<ApplicationRecord> {
    if (!record.photoCount) return record
    const photos = await transportPhotoStore.load(prefix + record.workbookId)
    if (!validTransportPhotos(photos) || photos.length !== record.photoCount) {
      throw new Error('无法读取本次包装产品图，请检查本机存储或打开原文件。')
    }
    return { ...record, form: { ...record.form, transportPhotos: photos } }
  }

  function write(key: string, record: ApplicationRecord) {
    const { transportPhotos, ...form } = record.form
    localStorage.setItem(key, JSON.stringify({ ...record, form }))
  }

  function discardPhotos(workbookId: string) {
    // Cleanup failure cannot undo an already committed record change.
    return transportPhotoStore.remove(prefix + workbookId).catch(() => undefined)
  }

  function save(form: ApplicationForm, previous?: ApplicationRecord, workbookId = newWorkbookId(), filePath?: string, savedAt = Date.now()) {
    if (!isApplication(form)) throw new Error('请检查申请资料、交办日期、报告日期和文档名称。')
    if ((form.factoryId ?? 'huaxing') !== scope.factoryId) throw new Error('申请单厂区不符。')
    const id = previous?.id ?? workbookId
    const snapshot = applicationSnapshot(form)
    return change(id, previous, async key => {
      if (previous?.workbookId === workbookId) {
        if (!filePath || previous.filePath === filePath) return previous
        // A page-only record may be linked later, without changing its form or timestamps.
        const linked = { ...previous, filePath }
        write(key, linked)
        return linked
      }
      const createdAt = previous?.createdAt ?? savedAt
      const next: ApplicationRecord = { id, workbookId, createdAt, updatedAt: savedAt, form: snapshot, filePath }
      if (!filePath && !snapshot.documentName.trim()) {
        next.sequence = nextSequence(applicationName(snapshot, createdAt), list().records)
      }
      if (snapshot.transportPhotos?.length) {
        next.photoCount = snapshot.transportPhotos.length
        await transportPhotoStore.save(prefix + workbookId, snapshot.transportPhotos)
      }
      try {
        // Re-check after the asynchronous image write on browsers without Web Locks.
        if (next.photoCount && read(key)?.workbookId !== previous?.workbookId) {
          throw new Error('申请表已在其他页面修改或删除，请重新选取记录。')
        }
        write(key, next)
      } catch (error) {
        if (next.photoCount) await discardPhotos(workbookId)
        throw error
      }
      if (previous?.photoCount) await discardPhotos(previous.workbookId)
      return next
    })
  }

  function wasDownloaded(record: ApplicationRecord) {
    return localStorage.getItem(downloadPrefix + record.id) === record.workbookId
  }

  function markDownloaded(record: ApplicationRecord) {
    return change(record.id, record, () => localStorage.setItem(downloadPrefix + record.id, record.workbookId))
  }

  function remove(record: ApplicationRecord) {
    return change(record.id, record, key => {
      localStorage.removeItem(downloadPrefix + record.id)
      localStorage.removeItem(key)
      if (record.photoCount) return discardPhotos(record.workbookId)
    })
  }

  return { prefix, list, withPhotos, save, remove, wasDownloaded, markDownloaded, nextReportNumber, reserveReportNumber }
}
