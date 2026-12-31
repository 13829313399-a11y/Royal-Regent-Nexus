import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { shanghaiToday } from '../catalog'
import { reportName } from '../ep/reportName'
import type { EpReportData } from '../types'
import templateUrl from './silverlit-salt-01.xlsx?url'

interface SaltSample {
  name: string
  sku: string
  customer: string
  source: string
  quantity: number
}

/** The reference contains both printed pages on the same worksheet. */
export function newSaltReport(factory: string, sample: SaltSample, note = '', documentName = '', date = shanghaiToday()): EpReportData {
  const quantity = sample.quantity > 0 ? sample.quantity + 'PCS' : ''
  const printedDate = date.replaceAll('-', '.')
  const cells: Record<string, string> = {
    A6: sample.name, C6: sample.sku, H6: sample.customer, M8: sample.source,
    A8: printedDate, A10: note, C8: quantity, L34: quantity, D52: quantity, M44: printedDate, M72: printedDate,
  }
  if (factory !== 'huaxing') cells.issuer = ''
  return { kind: 'salt-spray', format: '01', documentName: documentName || reportName('salt', sample, date), cells, checks: {}, photos: {} }
}

export async function loadSaltTemplate() {
  const response = await fetch(templateUrl)
  if (!response.ok) throw new Error('盐雾测试报告 01 模板读取失败。')
  return new Uint8Array(await response.arrayBuffer())
}

export function exportSaltReport(report: EpReportData, template: Uint8Array,
  runtime: Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'> = globalThis) {
  const parts = unzipSync(template)
  const parser = new runtime.DOMParser()
  const serializer = new runtime.XMLSerializer()
  const sheetPath = 'xl/worksheets/sheet1.xml'
  const sheet = parser.parseFromString(strFromU8(parts[sheetPath]!), 'application/xml')
  const ns = sheet.documentElement.namespaceURI!
  const labels: Record<string, string> = { A6: '产品名称:', A8: '交办日期:', A10: '样办描述:' }
  for (const address of ['A6', 'C6', 'H6', 'M8', 'A8', 'A10', 'C8', 'L34', 'D52', 'M44', 'M72']) {
    const value = report.cells[address] ?? ''
    const cell = sheet.querySelector('c[r="' + address + '"]')!
    const runs = cell.getElementsByTagNameNS(ns, 't')
    if (labels[address] && runs.length > 1) {
      runs[runs.length - 1]!.textContent = value ? ' ' + value : ''
    } else if (value) {
      const inline = sheet.createElementNS(ns, 'is')
      const text = sheet.createElementNS(ns, 't')
      text.textContent = (labels[address] ? labels[address] + ' ' : '') + value
      inline.appendChild(text)
      cell.setAttribute('t', 'inlineStr')
      cell.replaceChildren(inline)
    }
  }
  parts[sheetPath] = strToU8(serializer.serializeToString(sheet))
  if (report.cells.issuer === '') {
    const path = 'xl/drawings/drawing1.xml'
    const drawing = parser.parseFromString(strFromU8(parts[path]!), 'application/xml')
    for (const text of Array.from(drawing.getElementsByTagNameNS('*', 't'))) {
      if (/华兴玩具制品|WUA HAN TOYS|^WH$/.test(text.textContent || '')) text.textContent = ''
    }
    parts[path] = strToU8(serializer.serializeToString(drawing))
  }
  return zipSync(parts)
}
