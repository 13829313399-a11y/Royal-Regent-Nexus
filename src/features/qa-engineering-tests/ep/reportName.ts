import { shanghaiToday } from '../catalog'
import type { EpReportData, QaEngineeringTestSample, QaEngineeringTestStage } from '../types'
import { epWorkbookNameError } from './workbookName'

export type ReportKind = QaEngineeringTestStage | 'salt' | 'paper' | 'transport'
export type ReportSample = Pick<QaEngineeringTestSample, 'name' | 'sku' | 'customer'>

const titles: Record<ReportKind, string> = {
  EP: 'EP全面测试报告',
  FEP: 'FEP全面测试报告',
  PP: 'PP全面测试报告',
  salt: '用两种材质（1、不锈铁 2、马口铁）做盐雾测试报告',
  paper: '针对水溶模胶纸做老化、跌落测试报告',
  transport: '做运输测试报告',
}

function part(value: string, length: number) {
  return value.trim().replace(/[\\/:*?"<>|\u0000-\u001f]/g, '-')
    .slice(0, length).replace(/[\uD800-\uDBFF]$/, '').trimEnd()
}

// Reserve space for a Windows-safe suffix and a sequence of up to nine digits.
// Never normalize the actual sample or workbook cell values.
export function reportName(kind: ReportKind, sample: ReportSample, date = shanghaiToday(), sequence = 1) {
  const [year, month, day] = date.split('-')
  const tail = titles[kind] + 'X' + year + '-' + Number(month) + '-' + Number(day) + '-'
  const customer = part(sample.customer, 36).replace(/[＃#]+$/, '')
  const sku = part(sample.sku.replace(/^[\s＃#]+/, ''), 40)
  const prefix = customer + (sku ? '#' + sku : '')
  const product = part(sample.name, 140 - prefix.length - tail.length)
  const name = prefix + product + tail + String(sequence).padStart(2, '0')
  return epWorkbookNameError(name) ? '_' + name : name
}

export function epReportName(report: EpReportData) {
  const cells = report.cells
  if (report.kind === 'salt-spray') {
    return reportName('salt', { customer: cells.H6 ?? '', sku: cells.C6 ?? '', name: cells.A6 ?? '' })
  }
  const stage = report.checks[2] ? 'FEP' : report.checks[3] ? 'PP' : 'EP'
  return reportName(report.kind === 'paper' ? 'paper' : stage, {
    customer: cells['1!H6'] ?? '', sku: cells['1!E6'] ?? '', name: cells['1!B6'] ?? '',
  })
}

export function stageCopyName(source: string, stage: QaEngineeringTestStage, sample: ReportSample) {
  // A saved source may have been edited in WPS since the original file was named.
  const date = /全面测试报告X(\d{4}-\d{1,2}-\d{1,2})-\d+$/.exec(source)?.[1]
  if (date || sample.sku || sample.name || sample.customer) return reportName(stage, sample, date)
  // Older blank workbooks have no sample metadata. Retain their identifying name.
  return source.replace(/[-_]\s*(EP|FEP|PP)(?: \(\d+\))?$/i, '').slice(0, 143) + '-' + stage
}

// Preview and download use the same counter. Only a requested download advances it.
export function reportDownloadSeries(filename: string, factory: string) {
  if (!/测试报告X\d{4}-\d{1,2}-\d{1,2}-01\.xlsx$/.test(filename)) return
  const stem = filename.slice(0, -'01.xlsx'.length)
  const key = 'rr.qa.download-sequence.v1:' + factory + ':' + stem.toLowerCase()
  function next() {
    let sequence = 1
    try {
      const previous = Number(localStorage.getItem(key))
      if (Number.isSafeInteger(previous) && previous > 0) sequence = previous + 1
    } catch { /* Storage may be unavailable in a private window. */ }
    return { sequence, filename: stem + String(sequence).padStart(2, '0') + '.xlsx' }
  }
  return { key, next }
}
