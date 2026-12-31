import type { FactoryContextId } from '@/data/enterpriseMock'
import { shanghaiToday } from '../catalog'
import { applicationParts, initialCheck, type EpAssets } from '../ep/report'
import type { QaEngineeringTest, QaEngineeringTestStage, ReportExport } from '../types'
import {
  blankApplication, fields, resultCell, saltFogId, sourceSample, stages, standards, testRows, verdictOptions,
  type ApplicationForm, type TestPlan,
} from './application'
import { applicationBook, type XmlRuntime } from './workbookSheets'

export function tableApplication(factory: FactoryContextId, records: QaEngineeringTest[], stage: QaEngineeringTestStage | 'all', plan?: TestPlan) {
  const single = records.length === 1 ? records[0] : undefined
  const sample = single?.sample
  const form = blankApplication(shanghaiToday(), factory === 'group' ? sample?.factoryId : factory)
  form.testPlan = plan
  form.stage = stage === 'all' ? single?.stage ?? '' : stage
  form.department = sample?.source ?? ''
  if (sample) {
    form.product = sample.name
    form.sku = sample.sku
    form.customer = sample.customer
    form.quantity = sample.quantity > 0 ? String(sample.quantity) : ''
    form.reportNumber = single?.reportNo ?? ''
  }
  return form
}

function reportApplication(report: ReportExport) {
  const salt = report.kind === 'salt-spray'
  const paper = report.kind === 'paper'
  const cells = report.cells
  const form = blankApplication(shanghaiToday(), report.cover?.factoryId)
  form.testPlan = report.cover?.testPlan
  if (salt) {
    form.product = cells.A6 ?? ''
    form.sku = cells.C6 ?? ''
    form.customer = cells.H6 ?? ''
    form.department = cells.M8 ?? ''
    form.quantity = cells.C8 ?? ''
    form.description = cells.A10 ?? ''
    form.date = cells.A8?.replaceAll('.', '-') || form.date
  } else {
    for (const [key, ref] of Object.entries(fields)) {
      const value = cells['1!' + ref]
      if (value !== undefined) form[key as keyof typeof fields] = value
    }
    form.remarks = cells['1!A37'] ?? ''
    form.tester = cells['1!B41'] ?? (paper ? '张海鸿' : '')
    form.reviewer = cells['1!F41'] ?? (paper ? '何洪铭' : '')
    form.reportDate = cells['1!J41'] ?? ''
  }
  const checked = (id: number) => report.checks[id] ?? initialCheck(id)
  if (!report.kind) {
    form.stage = stages.find((_, i) => checked(i + 1)) ?? ''
    form.standards = standards.filter((_, i) => checked(i + 6))
    form.verdict = verdictOptions.find(option => checked(option.id))?.value ?? ''
  }
  for (const { id, sample, result } of testRows(form.testPlan).flat()) {
    if (salt ? id !== saltFogId : paper ? id !== 36 && id !== 39 : !checked(id)) continue
    form.items.push(id)
    const legacy = sourceSample(id, sample, undefined)
    const count = report.kind ? form.quantity : cells['1!' + legacy]
    const value = cells['1!' + resultCell(legacy)]
    if (count) form.samples[sample] = count
    if (value) form.results[result] = value
  }
  return form
}

export function withApplicationCover(report: ReportExport, body: Uint8Array, assets: EpAssets, runtime: XmlRuntime = globalThis) {
  const form = reportApplication(report)
  const heading = report.cells['1!A1'] ?? report.cells.issuer
  // An explicit empty issuer is intentional for reports outside Huaxing.
  const parts = applicationParts(form, assets, runtime, heading)
  const output = applicationBook(parts, runtime)
  output.addReport(body, report.kind === 'salt-spray')
  return output.finish()
}

export function exportCustomerTable(form: ApplicationForm, rows: string[][], assets: EpAssets, omitHeading = false) {
  const parts = applicationParts(form, assets, globalThis, omitHeading ? '' : undefined)
  const book = applicationBook(parts, globalThis)
  const ns = book.styles.documentElement.namespaceURI!
  const sheet = document.implementation.createDocument(ns, 'worksheet')
  const root = sheet.documentElement
  const header = rows[4]!
  const col = (index: number) => String.fromCharCode(65 + index)
  const last = col(header.length - 1)
  const widths = sheet.createElementNS(ns, 'cols')
  header.forEach((label, i) => {
    const node = sheet.createElementNS(ns, 'col')
    node.setAttribute('min', String(i + 1))
    node.setAttribute('max', String(i + 1))
    node.setAttribute('width', label === '序号' ? '8' : /标准|描述|备注|名称|品名/.test(label) ? '32' : '19')
    node.setAttribute('customWidth', '1')
    widths.append(node)
  })
  const data = sheet.createElementNS(ns, 'sheetData')
  rows.forEach((values, i) => {
    const row = sheet.createElementNS(ns, 'row')
    row.setAttribute('r', String(i + 1))
    values.forEach((value, j) => {
      const cell = sheet.createElementNS(ns, 'c')
      cell.setAttribute('r', col(j) + (i + 1))
      cell.setAttribute('t', 'inlineStr')
      const inline = sheet.createElementNS(ns, 'is')
      const text = sheet.createElementNS(ns, 't')
      text.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve')
      text.textContent = value.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '')
      if (i === 0 || i === 4) {
        const run = sheet.createElementNS(ns, 'r')
        const props = sheet.createElementNS(ns, 'rPr')
        const color = sheet.createElementNS(ns, 'color')
        color.setAttribute('rgb', 'FF00695C')
        props.append(sheet.createElementNS(ns, 'b'), color)
        run.append(props, text)
        inline.append(run)
      } else inline.append(text)
      cell.append(inline)
      row.append(cell)
    })
    data.append(row)
  })
  const filter = sheet.createElementNS(ns, 'autoFilter')
  filter.setAttribute('ref', 'A5:' + last + rows.length)
  const merges = sheet.createElementNS(ns, 'mergeCells')
  merges.setAttribute('count', '3')
  for (const i of [1, 2, 3]) {
    const merge = sheet.createElementNS(ns, 'mergeCell')
    merge.setAttribute('ref', 'A' + i + ':' + last + i)
    merges.append(merge)
  }
  root.append(widths, data, filter, merges)
  book.addSheet('测试明细', sheet)
  return book.finish()
}
