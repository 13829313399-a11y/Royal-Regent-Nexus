import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { shanghaiToday } from '../catalog'
import { reportName } from '../ep/reportName'
import type { EpReportData, QaEngineeringTestSample } from '../types'
import templateUrl from './silverlit-paper-01.xlsx?url'

export function newPaperReport(factory: string, sample: Pick<QaEngineeringTestSample, 'name' | 'sku' | 'customer' | 'source' | 'quantity'>,
  note = '', documentName = '', date = shanghaiToday()): EpReportData {
  const quantity = sample.quantity > 0 ? sample.quantity + 'PCS' : ''
  const cells: Record<string, string> = {
    '1!B6': sample.name, '1!E6': sample.sku, '1!H6': sample.customer, '1!K8': sample.source, '1!B10': note,
    '1!E8': quantity, '1!K25': quantity, '1!K27': quantity, '2!E15': quantity, '2!E20': quantity,
    '1!B8': date, '1!J41': date, '2!J33': date,
  }
  if (factory !== 'huaxing') { cells['1!A1'] = ''; cells['2!A1'] = '' }
  return { kind: 'paper', format: '01', documentName: documentName || reportName('paper', sample, date), cells, checks: {}, photos: {} }
}

export async function loadPaperTemplate() {
  const response = await fetch(templateUrl)
  if (!response.ok) throw new Error('水溶模胶纸老化/跌落报告 01 模板读取失败。')
  return new Uint8Array(await response.arrayBuffer())
}

export function exportPaperReport(report: EpReportData, template: Uint8Array,
  runtime: Pick<typeof globalThis, 'DOMParser' | 'XMLSerializer'> = globalThis) {
  const parts = unzipSync(template)
  const dates = ['1!B8', '1!J41', '2!J33']
  for (const page of [1, 2]) {
    const path = `xl/worksheets/sheet${page}.xml`
    const sheet = new runtime.DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
    const ns = sheet.documentElement.namespaceURI!
    for (const cell of Array.from(sheet.getElementsByTagNameNS(ns, 'c'))) {
      const key = page + '!' + cell.getAttribute('r')
      const value = report.cells[key]
      if (value === undefined) continue
      cell.replaceChildren()
      cell.removeAttribute('t')
      if (!value) continue
      if (dates.includes(key)) {
        const serial = (Date.parse(value + 'T00:00:00Z') - Date.UTC(1899, 11, 30)) / 86400000
        if (!Number.isInteger(serial)) throw new Error('报告日期无效。')
        const number = sheet.createElementNS(ns, 'v')
        number.textContent = String(serial)
        cell.appendChild(number)
      } else {
        const inline = sheet.createElementNS(ns, 'is')
        const text = sheet.createElementNS(ns, 't')
        text.textContent = value
        inline.appendChild(text)
        cell.setAttribute('t', 'inlineStr')
        cell.appendChild(inline)
      }
    }
    parts[path] = strToU8(new runtime.XMLSerializer().serializeToString(sheet))
  }
  return zipSync(parts)
}
