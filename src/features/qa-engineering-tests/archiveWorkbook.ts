import { strFromU8, unzipSync } from 'fflate'
import { QA_FACTORY_LABEL, shanghaiToday } from './catalog'
import type { ApplicationScope } from './applications/factory'
import { epWorkbookName } from './ep/workbookName'

export interface ArchiveFile {
  key: string
  fingerprint: string
  filename: string
  documentName: string
  type: string
  group: 'open' | 'application'
  date: string
  product: string
  sku: string
  customer: string
  number: string
}

export interface ArchiveSheet {
  name: string
  rows: { row: number; cells: string[] }[]
  clipped: boolean
}

const invalid = '无法识别此工作簿，请选择未加密的 .xlsx 文件。'
const maxBytes = 32 * 1024 * 1024
const maxRows = 200
const maxColumns = 40

// Only read cached cell values. Do not follow external links or evaluate formulas.
export function readArchiveWorkbook(bytes: Uint8Array, filename: string, scope: ApplicationScope) {
  if (!/\.xlsx$/i.test(filename) || !epWorkbookName(filename)) throw new Error(invalid)
  if (bytes.length > maxBytes) throw new Error('文件超过 32 MB。')
  let remaining = 16 * 1024 * 1024
  const seen = new Set<string>()
  const parts = unzipSync(bytes, { filter(entry) {
    if (!/^xl\/(?:workbook\.xml|_rels\/workbook\.xml\.rels|sharedStrings\.xml|worksheets\/sheet\d+\.xml|jdecontrols\/jdecontrol[123]\.xml)$/.test(entry.name)) return false
    remaining -= entry.originalSize
    if (remaining < 0 || seen.has(entry.name)) throw new Error('工作表过大或包含重复部件。')
    seen.add(entry.name)
    return true
  } })
  function xml(path: string) {
    const data = parts[path]
    if (!data) throw new Error(invalid)
    const text = strFromU8(data)
    if (/<!DOCTYPE/i.test(text)) throw new Error(invalid)
    const doc = new DOMParser().parseFromString(text, 'application/xml')
    if (doc.querySelector('parsererror')) throw new Error(invalid)
    return doc
  }
  const book = xml('xl/workbook.xml')
  const links = Array.from(xml('xl/_rels/workbook.xml.rels').querySelectorAll('Relationship'))
  const strings = parts['xl/sharedStrings.xml']
    ? Array.from(xml('xl/sharedStrings.xml').querySelectorAll('si'), node => node.textContent || '') : []
  const sheets: ArchiveSheet[] = []
  const paths = new Set<string>()
  for (const item of book.querySelectorAll('sheet')) {
    if (['hidden', 'veryHidden'].includes(item.getAttribute('state') || '')) continue
    const id = item.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id')
    const link = links.find(node => node.getAttribute('Id') === id)
    const path = link?.getAttribute('Target')?.replace(/^\/xl\//, '')
    if (!id || !path || link?.getAttribute('TargetMode') === 'External' || !/^worksheets\/sheet\d+\.xml$/.test(path) || paths.has(path)) throw new Error(invalid)
    paths.add(path)
    const sheet = xml('xl/' + path)
    if (!sheet.querySelector('sheetData')) throw new Error(invalid)
    const ranges = new Map<number, string[]>()
    let clipped = false
    for (const cell of sheet.querySelectorAll('sheetData c')) {
      const ref = /^([A-Z]{1,3})(\d+)$/.exec(cell.getAttribute('r') || '')
      if (!ref) continue
      const raw = cell.querySelector('v')?.textContent ?? ''
      const value = cell.getAttribute('t') === 's' ? strings[Number(raw)] : cell.querySelector('is')?.textContent ?? raw
      if (!value) continue
      const col = [...ref[1]!].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0)
      const row = Number(ref[2])
      if (col > maxColumns || row > maxRows) { clipped = true; continue }
      const cells = ranges.get(row) ?? []
      cells[col - 1] = value
      ranges.set(row, cells)
    }
    sheets.push({ name: item.getAttribute('name')?.trim() || '工作表', rows: Array.from(ranges, ([row, cells]) => ({ row, cells })), clipped })
  }
  if (!sheets.length) throw new Error(invalid)
  const cover = sheets.find(s => s.name === '首页')
  const salt = sheets.find(s => s.name === '测试报告首页')
  const detail = sheets.find(s => s.name === '测试明细')
  const appendix = sheets.find(s => s.name === '附页')
  const cell = (sheet: ArchiveSheet | undefined, row: number, col: number) =>
    sheet?.rows.find(r => r.row === row)?.cells[col - 1]?.trim() ?? ''
  const header = cell(cover ?? salt, 1, 1).replace(/\s/g, '')
  const factory = /^(华兴|华登|华康[ABCD])玩具制品/.exec(header)?.[1]
  if (factory && factory !== QA_FACTORY_LABEL[scope.factoryId]?.replace(/\s/g, '')) throw new Error('工作簿抬头与当前厂区不一致。')
  const heading = cell(detail, 1, 1)
  const documentName = epWorkbookName(filename)
  const qaCover = cell(cover, 6, 1).includes('产品名称') && cell(cover, 6, 4).includes('货号') && cell(cover, 6, 7).includes('客户')
  const application = qaCover && sheets.length === 1
  const stage = ['EP', 'FEP', 'PP'].find((_, index) => {
    const path = 'xl/jdecontrols/jdecontrol' + (index + 1) + '.xml'
    return parts[path] && xml(path).querySelector('value')?.textContent === 'true'
  })
  const marked = (name: string) => book.querySelector('definedName[name="' + name + '"]')
  let type = '其他报告'
  if (application) type = '部门申请表'
  else if (salt || marked('_RR_SaltReport01') || heading.includes('盐雾测试报告')) type = '盐雾测试报告'
  else if (heading.includes('运输报告')) type = '运输报告'
  else if (marked('_RR_PaperReport01') || heading.includes('水溶模胶纸') || cell(appendix, 20, 1) === '老化测试') type = '水溶模胶纸老化/跌落'
  else if (stage && qaCover) type = stage
  else if (documentName.includes('做盐雾测试报告')) type = '盐雾测试报告'
  else if (documentName.includes('运输测试报告')) type = '运输报告'
  else if (documentName.includes('水溶模胶纸')) type = '水溶模胶纸老化/跌落'
  else type = /(FEP|EP|PP)全面测试报告/.exec(documentName)?.[1] || type
  const info = {
    filename, documentName, type, group: application ? 'application' as const : 'open' as const,
    product: qaCover ? cell(cover, 6, 2) : cell(salt, 6, 1).replace(/^产品名称\s*[:：]\s*/, ''),
    sku: qaCover ? cell(cover, 6, 5) : cell(salt, 6, 3), customer: cell(qaCover ? cover : salt, 6, 8), number: qaCover ? cell(cover, 4, 11) : '',
  }
  return { info, sheets }
}

export async function prepareArchiveFile(file: File, scope: ApplicationScope) {
  if (!/\.xlsx$/i.test(file.name)) throw new Error(invalid)
  if (file.size > maxBytes) throw new Error('文件超过 32 MB。')
  const buffer = await file.arrayBuffer()
  let info
  try {
    info = readArchiveWorkbook(new Uint8Array(buffer), file.name, scope).info
  } catch (reason) {
    if (reason instanceof Error && /[\u4e00-\u9fa5]/.test(reason.message)) throw reason
    throw new Error(invalid)
  }
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', buffer))
  const fingerprint = Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('')
  const entry: ArchiveFile = { ...info, date: shanghaiToday(), fingerprint, key: 'file:' + crypto.randomUUID() }
  return { entry, buffer }
}
