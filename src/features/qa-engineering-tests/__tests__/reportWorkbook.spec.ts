// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { posix } from 'node:path'
import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { expect, it } from 'vitest'
import { readStageWorkbook } from '../../../../scripts/qa-stage-workbook'
import { basePlan, type TestPlan } from '../applications/application'
import { parseApplication } from '../applications/importApplication'
import { exportCustomerTable, tableApplication, withApplicationCover } from '../applications/reportWorkbook'
import { exportEpReport, newEpReport, setReportCell } from '../ep/report'
import { exportPaperReport, newPaperReport } from '../paper/report'
import { exportSaltReport, newSaltReport } from '../salt/report'
import type { QaEngineeringTest } from '../types'
import { readArchiveWorkbook } from '../archiveWorkbook'
import { createXlsxWorkbook } from '@/lib/customerPriceConverters/xlsxLite'

const file = (path: string) => readFileSync('src/features/qa-engineering-tests/' + path)
const assets = (dir: string, name: string) => ({
  template: unzipSync(file(dir + '/' + name + '.xlsx')),
  variants: unzipSync(file(dir + '/checkbox-variants.zip')),
})
const app = assets('applications', 'silverlit-engineering')
const sample = { name: '样品 & 甲', sku: '0003', quantity: 3, customer: '自填客户', source: '工程送测' }
const testPlan: TestPlan = [basePlan[0], [...basePlan[1], { id: 65, name: '自定义加测' }]]
const cover = { factoryId: 'huakang-a' as const, testPlan }
const scope = { factoryId: cover.factoryId, userId: 'archive-test' }

it('identifies application copies by their QA labels and keeps other spreadsheets out of the application count', () => {
  const personal = { ...scope, factoryId: 'huaxing' as const }
  const original = file('applications/silverlit-engineering.xlsx')
  expect(readArchiveWorkbook(original, '申请表.xlsx', personal).info).toMatchObject({ group: 'application', documentName: '申请表' })
  const other = createXlsxWorkbook([{ name: '首页', rows: [['登记清单']] }])
  expect(readArchiveWorkbook(other, '登记清单.xlsx', personal).info).toMatchObject({ group: 'open', type: '其他报告' })
  expect(() => readArchiveWorkbook(other, '错误格式.xls', personal)).toThrow('.xlsx')
  expect(() => readArchiveWorkbook(zipSync({}), '缺少工作表.xlsx', personal)).toThrow('无法识别')
})

function check(bytes: Uint8Array, names: string[]) {
  const parts = unzipSync(bytes)
  const xml = (path: string) => new DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  const book = xml('xl/workbook.xml')
  expect(Array.from(book.querySelectorAll('sheet'), s => s.getAttribute('name'))).toEqual(['首页', ...names])
  expect(book.querySelector('workbookView')!.getAttribute('activeTab')).toBe('0')
  expect(book.querySelector('definedName[localSheetId="0"]')!.textContent).toBe('首页!$A$1:$L$52')
  const sheet = (n: number) => xml('xl/worksheets/sheet' + n + '.xml')
  expect(sheet(1).querySelector('sheetView')!.getAttribute('tabSelected')).toBe('1')
  expect(sheet(2).querySelector('sheetView')?.getAttribute('tabSelected')).toBeFalsy()
  expect(sheet(1).querySelector('c[r="A3"]')!.textContent).toContain('QA 测试申请单')
  expect(sheet(1).querySelector('c[r="G45"]')?.textContent).toBe('自定义加测')
  expect(sheet(1).querySelector('c[r="E6"]')?.textContent).toBe(sample.sku)
  expect(sheet(1).querySelector('c[r="H6"]')?.textContent).toBe(sample.customer)
  for (const key of Object.keys(parts).filter(k => k.endsWith('.rels'))) {
    for (const rel of xml(key).documentElement.children) {
      const path = posix.join(posix.dirname(key), '..', rel.getAttribute('Target')!)
      expect(Boolean(parts[path]), path).toBe(true)
    }
  }
  return { parts, book, sheet }
}

for (const format of ['01', '02'] as const) {
  it('keeps EP ' + format + ' appendices, pictures, controls and stage copies after expanding the cover', () => {
    const source = format === '02' ? assets('ep/02', '02') : assets('ep', 'silverlit-ep')
    const report = newEpReport(cover.factoryId, format)
    report.cells['1!K8'] = sample.source
    setReportCell(report, '1!E6', sample.sku)
    setReportCell(report, '1!H6', sample.customer)
    report.cells['1!A37'] = '备注'
    const bytes = withApplicationCover({ ...report, cover }, exportEpReport(report, source), app)
    const { sheet, parts } = check(bytes, ['附页', '受力图'])
    expect(readArchiveWorkbook(bytes, '原件.xlsx', scope).info).toMatchObject({ group: 'open', type: 'EP', sku: '0003' })
    expect(strFromU8(parts['xl/sharedStrings.xml']!)).not.toContain('华兴玩具制品')
    expect(parseApplication(bytes, '申请表.xlsx', cover.factoryId)).toMatchObject({ stage: 'EP', sku: sample.sku, testPlan })
    expect(sheet(1).querySelector('c[r="A47"]')?.textContent).toBe('备注')
    expect(sheet(1).querySelector('c[r="B51"]')?.textContent).toBe('张海鸿')
    expect(sheet(3).querySelector('c[r="K1"] f')?.textContent).toContain("'首页'!E6")
    expect(parts['xl/jdecontrols/report-jdecontrol48.xml']).toBeDefined()
    const saved = { ...parts }
    saved['xl/workbook.xml'] = strToU8(strFromU8(saved['xl/workbook.xml']!).replace('activeTab="0"', 'activeTab="1"'))
    const ep = readStageWorkbook(zipSync(saved), globalThis)
    expect(ep).toMatchObject({ format, stage: 'EP', sku: '0003' })
    for (const stage of ['FEP', 'PP'] as const) {
      const copy = ep.copy(stage, source.template, source.variants)
      expect(readArchiveWorkbook(copy, '原件.xlsx', scope).info.type).toBe(stage)
      expect(readStageWorkbook(copy, globalThis)).toMatchObject({ format, stage, customer: sample.customer })
      const output = unzipSync(copy)
      expect(strFromU8(output['xl/worksheets/sheet1.xml']!)).toContain('自定义加测')
      expect(strFromU8(output['xl/workbook.xml']!)).toContain('activeTab="0"')
    }
  }, 20000)
}

it('opens paper on the expanded request and preserves both methods and print areas', () => {
  const report = newPaperReport(cover.factoryId, sample)
  const bytes = withApplicationCover({ ...report, cover }, exportPaperReport(report, file('paper/silverlit-paper-01.xlsx')), app)
  const { sheet, book } = check(bytes, ['附页'])
  expect(readArchiveWorkbook(bytes, '盐雾配件.xlsx', scope).info.type).toBe('水溶模胶纸老化/跌落')
  expect(sheet(2).querySelector('c[r="E20"]')?.textContent).toBe('3PCS')
  expect(book.querySelectorAll('definedName[name="_xlnm.Print_Area"]')).toHaveLength(2)
  expect(readStageWorkbook(bytes, globalThis, true)).toMatchObject({ kind: 'paper', sku: sample.sku, name: sample.name })
  expect(() => readStageWorkbook(bytes, globalThis)).toThrow('不支持阶段转换')
}, 20000)

it('keeps both original salt pages, reads changes from the new request and still recognizes the old one-sheet report', () => {
  const report = newSaltReport(cover.factoryId, sample)
  const body = exportSaltReport(report, file('salt/silverlit-salt-01.xlsx'))
  const bytes = withApplicationCover({ ...report, cover }, body, app)
  const { sheet, book, parts } = check(bytes, ['测试报告首页 '])
  expect(readArchiveWorkbook(bytes, '原件.xlsx', scope).info).toMatchObject({ type: '盐雾测试报告', product: sample.name })
  expect(book.querySelector('definedName[localSheetId="1"]')!.textContent).toContain('$A$46:$O$72')
  expect(sheet(2).getElementsByTagNameNS('*', 'control')).toHaveLength(59)
  expect(sheet(2).querySelector('c[r="A52"]')!.textContent).toBe('盐雾')
  expect(sheet(2).querySelector('c[r="C6"] f')!.textContent).toContain("'首页'!E6")
  expect(sheet(2).querySelector('c[r="C6"] v')!.textContent).toBe(sample.sku)
  expect(sheet(2).querySelector('c[r="D52"] f')!.textContent).toContain("'首页'!E8")
  const path = 'xl/worksheets/sheet1.xml'
  parts[path] = strToU8(strFromU8(parts[path]!).replace(sample.sku, '修订货号'))
  expect(readStageWorkbook(zipSync(parts), globalThis, true)).toMatchObject({ kind: 'salt-spray', sku: '修订货号', name: sample.name })
  expect(readStageWorkbook(body, globalThis, true)).toMatchObject({ kind: 'salt-spray', sku: sample.sku })
}, 20000)

it('exports customer rows as literal text and only populates sample fields for a single record', () => {
  const record = { sample, stage: 'PP' } as QaEngineeringTest
  const form = tableApplication(cover.factoryId, [record], 'all', testPlan)
  const rows = [['运输报告'], ['模板'], ['日期'], [], ['货号', '品名'], ['0003', '=1+1 & <文本>']]
  const bytes = exportCustomerTable(form, rows, app)
  const { sheet, parts } = check(bytes, ['测试明细'])
  const archive = readArchiveWorkbook(bytes, '盐雾配件.xlsx', scope)
  expect(archive.info).toMatchObject({ type: '运输报告', sku: '0003', customer: sample.customer, product: sample.name })
  expect(archive.sheets[1]?.rows.find(row => row.row === 6)?.cells[1]).toBe('=1+1 & <文本>')
  expect(() => readArchiveWorkbook(bytes, '原件.xlsx', { ...scope, factoryId: 'huaxing' })).toThrow('厂区不一致')
  expect(strFromU8(parts['xl/sharedStrings.xml']!)).toContain('华康A')
  expect(sheet(2).querySelector('c[r="B6"]')?.textContent).toBe('=1+1 & <文本>')
  expect(sheet(2).querySelector('f')).toBeNull()
  expect(tableApplication(cover.factoryId, [record, record], 'FEP')).toMatchObject({ stage: 'FEP', sku: '', product: '', customer: '' })
}, 20000)
