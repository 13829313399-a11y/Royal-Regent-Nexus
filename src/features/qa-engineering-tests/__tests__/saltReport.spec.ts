// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { strFromU8, unzipSync } from 'fflate'
import { expect, it } from 'vitest'
import { readStageWorkbook } from '../../../../scripts/qa-stage-workbook'
import { exportSaltReport, newSaltReport } from '../salt/report'

const template = readFileSync(resolve('src/features/qa-engineering-tests/salt/silverlit-salt-01.xlsx'))
const sample = { name: '样板 & A', sku: '00123', customer: '银辉', source: '工程送测', quantity: 6 }
it('fills the two-page salt template from the current sample and keeps only the salt test checked', () => {
  const report = newSaltReport('huaxing', sample, '测试样品', '测试一号', '2027-01-01')
  const output = exportSaltReport(report, template)
  const parts = unzipSync(output)
  const xml = (p: string) => new DOMParser().parseFromString(strFromU8(parts[p]!), 'application/xml')
  const sheet = xml('xl/worksheets/sheet1.xml')
  const strings = xml('xl/sharedStrings.xml').getElementsByTagNameNS('*', 'si')
  const cell = (ref: string) => {
    const c = sheet.querySelector('c[r="' + ref + '"]')!
    return c.getAttribute('t') === 's' ? strings[Number(c.textContent)]?.textContent : c.textContent
  }
  expect(readStageWorkbook(output, globalThis, true)).toMatchObject({ kind: 'salt-spray', format: '01',
    name: sample.name, sku: sample.sku, customer: sample.customer, source: sample.source, quantity: '6PCS' })
  expect(() => readStageWorkbook(output, globalThis)).toThrow()
  expect(cell('B52')).toBe('在浓度（盐：5％水：95％）的盐水环境里放置到盐水挥发完')
  expect(['C8', 'L34', 'D52'].map(cell)).toEqual(['6PCS', '6PCS', '6PCS'])
  expect(['M44', 'M72'].map(cell)).toEqual(['2027.01.01', '2027.01.01'])
  expect(cell('A44')).toContain('张海鸿')
  expect(cell('H72')).toBe('何洪铭')
  expect(['N34', 'F52', 'L52'].map(cell)).toEqual(['', '', ''])
  expect(Array.from(strings).map(s => s.textContent).join('')).not.toMatch(/81206|2026\.9|马口铁|氧化生锈/)
  expect(Object.keys(parts).some(path => path.startsWith('xl/media/'))).toBe(false)
  const drawing = xml('xl/drawings/drawing1.xml')
  expect(drawing.getElementsByTagNameNS('*','pic')).toHaveLength(0)
  const controls = Array.from(sheet.getElementsByTagNameNS('*', 'control'))
  const relationships = xml('xl/worksheets/_rels/sheet1.xml.rels')
  const boxes = Array.from(xml('xl/drawings/vmlDrawing1.vml').getElementsByTagNameNS('*', 'ClientData'))
  expect(controls).toHaveLength(59)
  expect(boxes).toHaveLength(controls.length)
  const positions = controls.map(control => {
    const id = control.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id')
    const target = relationships.querySelector(`Relationship[Id="${id}"]`)!.getAttribute('Target')!
    const properties = xml('xl/' + target.replace(/^\.\.\//, '')).documentElement
    expect(properties.getAttribute('objectType')).toBe('CheckBox')
    const legacy = boxes.find(box => box.parentElement?.getAttributeNS('urn:schemas-microsoft-com:office:office', 'spid')
      === '_x0000_s' + control.getAttribute('shapeId'))!
    const checked = properties.getAttribute('checked') === 'Checked'
    expect(legacy.getAttribute('ObjectType')).toBe('Checkbox')
    expect(legacy.getElementsByTagNameNS('*', 'Checked')[0]?.textContent === '1').toBe(checked)
    const start = control.getElementsByTagNameNS('*', 'from')[0]!
    return { row: Number(start.getElementsByTagNameNS('*', 'row')[0]!.textContent) + 1,
      col: Number(start.getElementsByTagNameNS('*', 'col')[0]!.textContent) + 1, checked }
  })
  expect(positions.filter(p => p.checked)).toEqual([{ row: 34, col: 7, checked: true }])
  expect([13, 14, 42].map(row => positions.filter(p => p.row === row).length)).toEqual([9, 5, 3])
  for (let row = 18; row <= 38; row++) {
    expect(positions.filter(p => p.row === row).map(p => p.col).sort()).toEqual([1, 7])
  }
  expect(xml('xl/workbook.xml').querySelector('definedName')?.textContent).toContain('$A$46:$O$72')
  expect(['A57', 'B64'].map(cell)).toEqual(['以上为测试前图片', '以上为测试后图片'])
})
