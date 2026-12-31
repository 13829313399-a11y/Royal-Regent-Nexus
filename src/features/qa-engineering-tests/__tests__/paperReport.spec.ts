// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { strFromU8, unzipSync } from 'fflate'
import { expect, it } from 'vitest'
import { readStageWorkbook } from '../../../../scripts/qa-stage-workbook'
import { exportPaperReport, newPaperReport } from '../paper/report'

it('fills both sheets, preserves the two methods and separates the report from EP conversion', () => {
  const template = readFileSync('src/features/qa-engineering-tests/paper/silverlit-paper-01.xlsx')
  const report = newPaperReport('huaxing', { name: '样品 & A', sku: '0001', customer: '银辉', quantity: 3, source: '工程送测' }, '复测', '', '2026-12-02')
  const bytes = exportPaperReport(report, template)
  expect(readStageWorkbook(bytes, globalThis, true)).toMatchObject({ kind: 'paper', sku: '0001', name: '样品 & A', quantity: '3PCS', source: '工程送测' })
  expect(() => readStageWorkbook(bytes, globalThis)).toThrow('不支持阶段转换')
  const parts = unzipSync(bytes)
  const xml = (path: string) => new DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  const strings = xml('xl/sharedStrings.xml').getElementsByTagNameNS('*', 'si')
  const appendix = xml('xl/worksheets/sheet2.xml')
  const cell = (ref: string) => {
    const c = appendix.querySelector(`c[r="${ref}"]`)!
    return c.getAttribute('t') === 's' ? strings[Number(c.textContent)]!.textContent : c.textContent
  }
  expect([cell('C15'), cell('C20')]).toEqual(['可靠/安全36"*10次', '在58℃的焗炉里放置48小时'])
  expect([cell('E15'), cell('E20'), cell('J33')]).toEqual(['3PCS', '3PCS', '46358'])
  expect(['F15','G15','H15','K15','F20','G20','H20','K20'].map(cell)).toEqual(Array(8).fill(''))
  expect(Array.from(strings).map(n => n.textContent).join('')).not.toMatch(/89090|跳舞水宠物|黄建波|ACC/)
  const controls = Object.keys(parts).filter(path => /^xl\/jdecontrols\/.+\.xml$/.test(path)).map(xml)
  expect(controls.filter(c => c.querySelector('value')?.textContent === 'true').map(c => c.querySelector('caption')?.textContent).sort())
    .toEqual(['投掷TOY DROP', '老化AGING'].sort())
  for (const n of [1, 2]) {
    const pics = xml(`xl/drawings/drawing${n}.xml`).getElementsByTagNameNS('*', 'pic')
    for (const pic of Array.from(pics)) expect(pic.getElementsByTagNameNS('*', 'jdecontrolRef')).toHaveLength(1)
  }
})
