import { strFromU8, strToU8, unzipSync, zipSync, type Unzipped } from 'fflate'
import type { CSSProperties } from 'vue'
import layout from './layout.json'
import layout02 from './02/layout.json'
import templateUrl from './silverlit-ep.xlsx?url'
import variantsUrl from './checkbox-variants.zip?url'
import template02Url from './02/02.xlsx?url'
import variants02Url from './02/checkbox-variants.zip?url'
import { shanghaiToday } from '../catalog'
import { applicationCellColor, applicationValues, extraRows, requestsTransportReport, verdictInk, verdictOptions, type ApplicationForm } from '../applications/application'
import { transportWorkbook } from '../applications/transportWorkbook'
import { applyTestPlan } from '../applications/testWorkbook'
import { verdictPicture } from '../applications/verdictPicture'
import { applicationHeading } from '../applications/factory'
import { buildApplicationSheet } from '../applications/applicationLayout'
import applicationTemplateUrl from '../applications/silverlit-engineering.xlsx?url'
import applicationVariantsUrl from '../applications/checkbox-variants.zip?url'
import type { EpFormat, EpReportData } from '../types'

export interface EpCell {
  ref: string
  forceLabel?: string
  x: number
  y: number
  w?: number
  h?: number
  style: number
  text?: string
  label?: string
  kind?: 'date' | 'count' | 'sampleSize'
  initialSampleSize?: number
  sampleUnit?: 'CTN'
}
export interface EpPicture {
  label: string
  box: number[]
  media: string
}
export interface EpControl extends EpPicture {
  id: number
  part: string
}
export interface Sheet {
  name: string
  widths: number[]
  heights: number[]
  cells: EpCell[]
  controls: EpControl[]
  photos: EpPicture[]
  lines: number[][]
}
export function epLayout(format: EpFormat = '01'): { sheets: Sheet[]; styles: CSSProperties[] } {
  return (format === '02' ? layout02 : layout) as { sheets: Sheet[]; styles: CSSProperties[] }
}
export const applicationSheet = buildApplicationSheet(epLayout('02').sheets[0]!)

export function emptyReport(factoryId = 'huaxing', format: EpFormat = '01'): EpReportData {
  const report: EpReportData = { format, cells: {}, checks: {}, photos: {} }
  if (format === '02') report.appendixVersion = 2
  if (factoryId !== 'huaxing') setReportCell(report, '1!A1', '')
  return report
}

export function currentEpReport(report: EpReportData): EpReportData {
  if (report.format !== '02' || report.appendixVersion === 2) return report
  // Earlier 02 snapshots address the ten-mode appendix by worksheet coordinates.
  const cells: Record<string, string> = {}
  for (const [key, value] of Object.entries(report.cells)) {
    const address = /^2!([A-Z]+)(\d+)$/.exec(key)
    const row = Number(address?.[2])
    if (!address || row < 32) cells[key] = value
    else if (row > 36) cells[`2!${address[1]}${row - 5}`] = value
  }
  return { ...report, cells, appendixVersion: 2 }
}

export function newEpReport(factoryId = 'huaxing', format: EpFormat = '01'): EpReportData {
  const report = emptyReport(factoryId, format)
  const issueDate = shanghaiToday()
  const signatureRow = format === '02' ? 59 : 54
  for (const key of ['1!B41', `2!B${signatureRow}`, '3!B36']) report.cells[key] = '张海鸿'
  for (const key of ['1!F41', `2!G${signatureRow}`, '3!J36']) report.cells[key] = '何洪铭'
  for (const key of ['1!J41', `2!J${signatureRow}`, '3!F36', '3!M36']) report.cells[key] = issueDate

  const appendix = epLayout(format).sheets[1]!
  for (const cell of appendix.cells) {
    if (cell.initialSampleSize !== undefined)
      report.cells[cellKey(1, cell.ref)] = `${cell.initialSampleSize}${cell.sampleUnit ?? 'PCS'}`
  }

  const inspectionRows = [
    22, 24, 26,                     // 功能、外观、噪音
    28, 29, 30, 31, 32, 33, 34,    // 可靠滥用性测试
    36, 37, 38, 39, 40, 41,        // 产品寿命
    43, 44,                        // 安全滥用性测试
  ]
  const currentRows = [15, 16, 17, 18, 19, 20]
  const diagram = format === '02' ? 53 : 46
  const rows = format === '02' ? appendix.cells.filter(c => c.initialSampleSize !== undefined).map(c => c.y)
    : [...currentRows, ...inspectionRows, diagram]
  for (const row of rows) {
    for (const column of ['F', 'G', 'H']) report.cells[`2!${column}${row}`] = '0'
    if (!currentRows.includes(row)) report.cells[`2!K${row}`] = row === diagram ? '参考' : 'ACC'
  }
  // Format 01 has a single merged result for all six current measurements.
  for (const row of format === '02' ? currentRows : [15]) report.cells[`2!K${row}`] = '参考'
  return report
}

export const initialCheck = (id: number) => id === 1
export const cellKey = (sheet: number, ref: string) => `${sheet + 1}!${ref}`
export function reportFieldText(cell: EpCell, value: string) {
  if (!cell.forceLabel) return value
  if (!value.trim()) return cell.text ?? ''
  // Older reports stored just the measured value beside a separate worksheet label.
  const name = cell.forceLabel
  const line = value.startsWith(name + '：') || value.startsWith(name + ':') ? value : name + '：' + value
  return line.includes('PP前') ? line : line + ' （PP前 lbs）'
}
export function sampleQuantity(text = '', unit: 'PCS' | 'CTN' = 'PCS') {
  const pattern = unit === 'CTN' ? /^([1-9]\d*)\s*(?:ctn)?$/i : /^([1-9]\d*)\s*(?:pcs?|件)?$/i
  const match = pattern.exec(text.trim())
  const value = Number(match?.[1])
  return Number.isSafeInteger(value) ? value : undefined
}
export function invalidCount(report: EpReportData) {
  return epLayout(report.format).sheets[1]!.cells.find((cell) => {
    const value = report.cells[cellKey(1, cell.ref)]
    return (
      cell.kind === 'count' &&
      value !== undefined &&
      value !== '' &&
      (!/^\d+$/.test(value) || !Number.isSafeInteger(Number(value)))
    )
  })
}
export function toggleControl(report: EpReportData, id: number) {
  const checked = !(report.checks[id] ?? initialCheck(id))
  const group = [
    [1, 2, 3, 4, 5],
    [13, 14, 15],
    [48, 49, 50],
  ].find((ids) => ids.includes(id))
  if (checked && group) for (const sibling of group) report.checks[sibling] = false
  report.checks[id] = checked
}

const matchingFields = [
  ['1!B6', '3!K2'],
  ['1!E6', '3!K1'],
  ['1!H6', '3!M1'],
  ['1!H8', '3!M2'],
]
export function setReportCell(report: EpReportData, key: string, value: string) {
  if (['1!A1', '2!A1', '3!A1'].includes(key)) {
    report.cells['1!A1'] = value
    report.cells['2!A1'] = value
    report.cells['3!A1'] = value.split('\n')[0] ?? ''
    return
  }
  for (const address of matchingFields.find((group) => group.includes(key)) ?? [key]) {
    report.cells[address] = value
  }
}

export interface EpAssets {
  template: Unzipped
  variants: Unzipped
}
type Template = EpFormat | 'application'
const cachedAssets: Partial<Record<Template, Promise<EpAssets>>> = {}
async function loadZip(url: string) {
  const response = await fetch(url)
  if (!response.ok) throw new Error('未能读取 EP 模板')
  return unzipSync(new Uint8Array(await response.arrayBuffer()))
}
export function loadEpAssets(format: Template = '01') {
  const urls = format === 'application' ? [applicationTemplateUrl, applicationVariantsUrl] as const
    : format === '02' ? [template02Url, variants02Url] as const : [templateUrl, variantsUrl] as const
  return (cachedAssets[format] ??= Promise.all([loadZip(urls[0]), loadZip(urls[1])])
    .then(([template, variants]) => ({ template, variants }))
    .catch((error: unknown) => {
      delete cachedAssets[format]
      throw error
    }))
}

type XmlRuntime = Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'>
function xml(bytes: Uint8Array, runtime: XmlRuntime) {
  return new runtime.DOMParser().parseFromString(strFromU8(bytes), 'application/xml')
}
function bytes(doc: Document, runtime: XmlRuntime) {
  return strToU8(new runtime.XMLSerializer().serializeToString(doc))
}
function putValue(doc: Document, field: EpCell, value: string, color?: string) {
  const ns = doc.documentElement.namespaceURI!
  const row = doc.querySelector(`row[r="${field.y}"]`)!
  let cell = row.querySelector(`c[r="${field.ref}"]`)
  if (!cell) {
    cell = doc.createElementNS(ns, 'c')
    cell.setAttribute('r', field.ref)
    // The source sheet orders cells by column. This template ends at column M.
    const next = Array.from(row.children).find(
      (child) => (child.getAttribute('r') ?? '')[0]! > field.ref[0]!,
    )
    row.insertBefore(cell, next ?? null)
  }
  cell.replaceChildren()
  cell.removeAttribute('t')
  if (!value) return
  const size = field.kind === 'sampleSize' ? sampleQuantity(value, field.sampleUnit) : undefined
  if (field.kind === 'date' || field.kind === 'count' || size !== undefined) {
    const number =
      field.kind === 'date' ? Date.parse(value + 'T00:00:00Z') / 86400000 + 25569 : size ?? Number(value)
    if (!Number.isFinite(number)) throw new Error(`请检查${field.label}`)
    const v = doc.createElementNS(ns, 'v')
    v.textContent = String(number)
    cell.append(v)
    return
  }
  cell.setAttribute('t', 'inlineStr')
  const inline = doc.createElementNS(ns, 'is')
  const text = doc.createElementNS(ns, 't')
  text.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve')
  text.textContent = value
  if (color) {
    // Override only the text colour, preserving the template's borders and alignment.
    const run = doc.createElementNS(ns, 'r')
    const properties = doc.createElementNS(ns, 'rPr')
    const ink = doc.createElementNS(ns, 'color')
    ink.setAttribute('rgb', 'FF' + color.slice(1))
    properties.append(ink)
    run.append(properties, text)
    inline.append(run)
  } else inline.append(text)
  cell.append(inline)
}

function setWorkbookCheck(parts: Unzipped, control: Pick<EpControl, 'part' | 'media'>, checked: boolean, image: Unzipped[string], runtime: XmlRuntime, fill?: string) {
  const config = xml(parts[control.part]!, runtime)
  config.getElementsByTagName('value')[0]!.textContent = String(checked)
  // WPS can redraw its native control instead of using the embedded PNG.
  // Its foreground and background are unsigned, opaque ARGB values.
  if (fill && checked) {
    const argb = (color: string) => String(0xff000000 + parseInt(color.slice(1), 16))
    config.getElementsByTagName('back_color')[0]!.textContent = argb(fill)
    config.getElementsByTagName('fore_color')[0]!.textContent = argb(verdictInk(fill))
  }
  parts[control.part] = bytes(config, runtime)
  parts[control.media] = image
}

export function exportApplication(form: ApplicationForm, assets: EpAssets, runtime: XmlRuntime = globalThis) {
  const parts = applicationParts(form, assets, runtime)
  return requestsTransportReport(form.description) ? transportWorkbook(form, parts, runtime) : zipSync(parts)
}

export function applicationParts(form: ApplicationForm, assets: EpAssets, runtime: XmlRuntime,
  heading = form.companyHeading ?? applicationHeading(form.factoryId)) {
  const parts = { ...assets.template }
  const path = 'xl/worksheets/sheet1.xml'
  const doc = xml(parts[path]!, runtime)
  if (heading !== undefined) {
    // Keep the WPS template's merged A1 cell, blue font and original line breaks.
    const key = 'xl/sharedStrings.xml'
    const strings = xml(parts[key]!, runtime)
    const index = doc.querySelector('c[r="A1"][t="s"] v')?.textContent
    const title = index && strings.querySelectorAll('si')[Number(index)]?.querySelector('t')
    if (!title) throw new Error('申请单模板缺少公司抬头。')
    title.textContent = heading ? heading.trimEnd() + '\n' : ''
    parts[key] = bytes(strings, runtime)
  }
  const sheet = form.testPlan ? buildApplicationSheet(epLayout('02').sheets[0]!, form.testPlan) : applicationSheet
  const { cells, checked, fills } = applicationValues(form)
  if (form.testPlan) applyTestPlan(parts, doc, form.testPlan, checked, runtime)
  for (const field of sheet.cells) {
    const value = cells[field.ref]
    if (value !== undefined) {
      putValue(doc, field, value, applicationCellColor(field.ref, value, 'workbook', extraRows(form.testPlan)))
    }
  }
  parts[path] = bytes(doc, runtime)
  for (const control of sheet.controls) {
    const fill = fills[control.id]
    const selected = checked.has(control.id)
    if (control.id <= 64 && selected) setWorkbookCheck(parts, control, true, assets.variants[control.media]!, runtime, fill)
    if (fill || (selected && verdictOptions.some(option => option.id === control.id))) {
      parts[control.media] = verdictPicture(parts[control.media]!, fill ?? '#ffffff', selected)
    }
  }
  return parts
}

export function exportEpReport(stored: EpReportData, assets: EpAssets, runtime: XmlRuntime = globalThis) {
  const report = currentEpReport(stored)
  if (invalidCount(report)) throw new Error('缺陷数量须为非负整数')
  const parts = { ...assets.template }
  const { sheets } = epLayout(report.format)
  sheets.forEach((sheet, index) => {
    const path = `xl/worksheets/sheet${index + 1}.xml`
    const doc = xml(parts[path]!, runtime)
    for (const view of doc.getElementsByTagName('sheetView')) {
      for (const attr of ['zoomScale', 'zoomScaleNormal', 'zoomScaleSheetLayoutView', 'zoomScalePageLayoutView'])
        view.setAttribute(attr, '100')
    }
    for (const cell of sheet.cells) {
      const value = report.cells[cellKey(index, cell.ref)]
      if (cell.label && value !== undefined) putValue(doc, cell, reportFieldText(cell, value))
    }
    const linked = index === 2 ? [['1!A1', '3!A1'], ...matchingFields]
      : index === 1 ? [['1!A1', '2!A1']] : []
    for (const [source, target] of linked) {
      const ref = source!.split('!')[1]!
      const dest = target!.split('!')[1]!
      const cell = doc.querySelector(`c[r="${dest}"]`)!
      const address = `'首页'!${ref}`
      const firstLine = index === 2 && ref === 'A1'
      const formula = doc.createElementNS(cell.namespaceURI, 'f')
      formula.textContent = firstLine
        ? `LEFT(${address},FIND(CHAR(10),${address}&CHAR(10))-1)`
        : `IF(${address}="","",${address})`
      const value = report.cells[source!] ?? sheets[0]!.cells.find(field => field.ref === ref)?.text ?? ''
      const cache = doc.createElementNS(cell.namespaceURI, 'v')
      cache.textContent = firstLine ? value.split('\n')[0]! : value
      cell.setAttribute('t', 'str')
      cell.replaceChildren(formula, cache)
    }
    parts[path] = bytes(doc, runtime)
    for (const control of sheet.controls) {
      const value = report.checks[control.id] ?? initialCheck(control.id)
      if (value === initialCheck(control.id)) continue
      setWorkbookCheck(parts, control, value, assets.variants[control.media]!, runtime)
    }
    for (const picture of sheet.photos) {
      const image = report.photos[picture.media]
      if (image)
        parts[picture.media] = Uint8Array.from(atob(image.split(',')[1]!), (char) => char.charCodeAt(0))
    }
  })
  return zipSync(parts)
}

export async function fitPhoto(file: File, picture: EpPicture) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type))
    throw new Error('请选择 JPG、PNG 或 WebP 图片')
  const bitmap = await createImageBitmap(file)
  try {
    const canvas = document.createElement('canvas')
    const width = picture.box[2]!
    const height = picture.box[3]!
    const density = Math.min(4, Math.max(1, bitmap.width / width, bitmap.height / height))
    canvas.width = Math.round(width * density)
    canvas.height = Math.round(height * density)
    const scale = Math.min(canvas.width / bitmap.width, canvas.height / bitmap.height)
    const w = bitmap.width * scale
    const h = bitmap.height * scale
    canvas.getContext('2d')!.drawImage(bitmap, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h)
    return canvas.toDataURL('image/png')
  } finally {
    bitmap.close()
  }
}
