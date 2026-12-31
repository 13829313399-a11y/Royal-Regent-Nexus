// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { strFromU8, unzipSync } from 'fflate'
import { expect, it, vi } from 'vitest'
import {
  applicationName, applicationSnapshot, basePlan, blankApplication, isApplication, requestsTransportReport,
  sampleQuantity, testId, type ApplicationForm,
} from '../applications/application'
import { applicationRecords } from '../applications/applicationRecords'
import { syncCustomExtras } from '../applications/functionalToyExtras'
import { parseApplication } from '../applications/importApplication'
import { changeTest } from '../applications/testPlan'
import { transportLayout } from '../applications/transportLayout'
import { addTransportRow, editTransport, pickTransportDescription, pickTransportItem, pickTransportRowItem, preservePickedMeasurements, restoreTransportCheck } from '../applications/transportEdits'
import { exportApplication } from '../ep/report'

const assetsDir = 'src/features/qa-engineering-tests/applications/'
const assets = {
  template: unzipSync(readFileSync(assetsDir + 'silverlit-engineering.xlsx')),
  variants: unzipSync(readFileSync(assetsDir + 'checkbox-variants.zip')),
}
const filledAt = Date.parse('2026-05-02T17:00:00Z')

function exported(form: ApplicationForm) {
  const bytes = exportApplication(form, assets)
  const parts = unzipSync(bytes)
  const xml = (path: string) => new DOMParser().parseFromString(strFromU8(parts[path]!), 'application/xml')
  const book = xml('xl/workbook.xml')
  const sheets = Array.from(book.querySelectorAll('sheet'), s => s.getAttribute('name'))
  const sheet = xml('xl/worksheets/sheet1.xml')
  const printArea = book.querySelector('definedName[name="_xlnm.Print_Area"][localSheetId="0"]')?.textContent
  const cell = (ref: string) => sheet.querySelector('c[r="' + ref + '"]')
  const appendix = Array.from(sheet.querySelectorAll('sheetData c'))
    .filter(c => /^[M-S]\d+$/.test(c.getAttribute('r')!)).map(c => c.textContent).join(' ')
  return { bytes, parts, sheets, sheet, printArea, cell, appendix, book, xml }
}

function expectPhotoGrid({ sheet, printArea, xml }: ReturnType<typeof exported>, lastTest: number) {
  const end = Number(/^首页!\$A\$1:\$S\$(\d+)$/.exec(printArea ?? '')?.[1]) - 1
  expect(end).toBeGreaterThanOrEqual(lastTest + 9)
  const merges = Array.from(sheet.querySelectorAll('mergeCell'), m => m.getAttribute('ref')!)
    .filter(ref => /^[M-S]\d+:/.test(ref))
  expect(merges.sort()).toEqual(['M1:S2', 'M3:S3', 'M4:S4', 'O5:Q5', 'M16:S16'].sort())
  const cells = new Map(Array.from(sheet.querySelectorAll('sheetData c'), c => [c.getAttribute('r'), c]))
  expect(cells.get('M16')?.textContent).toBe('包装产品图')
  expect(cells.has('S' + (end + 1))).toBe(false)

  const styles = xml('xl/styles.xml')
  const formats = styles.querySelectorAll('cellXfs > xf')
  const fills = styles.querySelectorAll('fills > fill')
  const borders = styles.querySelectorAll('borders > border')
  const checked = new Set<string>()
  for (let row = 5; row <= end; row++) {
    for (const col of 'MNOPQRS') {
      const ref = col + row
      const cell = cells.get(ref)
      expect(cell, ref).toBeDefined()
      if ((row >= 7 && row <= 15) || row > lastTest) expect(cell!.textContent, ref).toBe('')
      const style = cell!.getAttribute('s')!
      const merged = row === 16 || (row === 5 && 'OPQ'.includes(col))
      const outer = col === 'M' ? 'left' : col === 'S' ? 'right' : ''
      const key = style + '-' + outer + (merged ? '-merged' : '') + (row === end ? '-bottom' : '')
      if (checked.has(key)) continue
      checked.add(key)
      const format = formats[Number(style)]!
      const fill = fills[Number(format.getAttribute('fillId'))]!
      expect(fill.querySelector('patternFill')?.getAttribute('patternType'), ref).toBe('none')
      const border = borders[Number(format.getAttribute('borderId'))]!
      for (const edge of merged ? ['top', 'bottom'] : ['left', 'right', 'top', 'bottom']) {
        const perimeter = edge === outer || (edge === 'bottom' && row === end)
        expect(border.querySelector(edge)?.getAttribute('style'), ref + ' ' + edge).toBe(perimeter ? 'medium' : 'thin')
      }
    }
  }
}

it.each(['', '请注意运输包装', '无需做运输测试报告'])('keeps just the cover for "%s" even if transport is checked', description => {
  const form = { ...blankApplication('2026-04-28'), description, items: [31], remarks: '做运输测试报告', product: '运输车' }
  expect(applicationName(form, filledAt)).toContain('全面测试报告')
  const cover = exported({ ...form, documentName: '运输报告' })
  expect(cover.sheets).toEqual(['首页'])
  expect(cover.printArea).toContain('$A$1:$L$51')
  expect(cover.appendix.trim()).toBe('')
})

it('uses the transport naming rule unless the applicant supplies a file name', () => {
  const form = { ...blankApplication('2026-04-28'), product: '运输车' }
  for (const description of ['做运输报告', '做运输测试报告。', '做老化、运输测试。', '做運輸 測試報告']) {
    form.description = description
    expect(applicationName({ ...form, customer: '客户甲', sku: '#008' }, filledAt, 2))
      .toBe('客户甲#008运输车做运输测试报告X2026-5-3-02')
    expect(applicationName({ ...form, documentName: '自定名称.xlsx' }, filledAt)).toBe('自定名称')
  }
})

it('honours explicit instructions not to issue a report, including combined tests', () => {
  for (const text of ['只做运输测试，不出运输报告', '做运输测试，运输报告取消', '运输测试，不用出报告',
    '本次不要求运输报告', '做老化测试，不做运输测试', '不需要做老化、运输测试']) {
    expect(requestsTransportReport(text), text).toBe(false)
  }
  expect(requestsTransportReport('不做老化，只做运输测试')).toBe(true)
  expect(requestsTransportReport('安排运输及跌落测试')).toBe(true)
})

it('persists only the requested appendix and selected measurements without sharing edits across records', async ({ onTestFinished }) => {
  const entries = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    get length() { return entries.size },
    key: (i: number) => Array.from(entries.keys())[i] ?? null,
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => entries.set(key, value),
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  const store = applicationRecords({ factoryId: 'huaxing', userId: 'transport-draft' })
  const form = blankApplication('2026-05-03')
  form.description = '做运输报告'
  form.items = [31]
  form.transport = {
    check: { R: '外箱完整' },
    'test:31': { R: '本单震箱数据', O: '0' },
    'test:32': { R: '临时取消的投箱数据' },
  }
  const first = await store.save(form)
  expect(first.form.transport).toEqual({ check: { R: '外箱完整' }, 'test:31': { R: '本单震箱数据', O: '0' } })
  form.transport.check!.R = '草稿已修改'
  form.transport['test:31']!.O = '2'
  form.items.push(32)
  expect(applicationSnapshot(form).transport?.['test:32']?.R).toBe('临时取消的投箱数据')
  expect(first.form.transport?.check?.R).toBe('外箱完整')
  expect(first.form.transport?.['test:31']?.O).toBe('0')
  form.description = '无需做运输报告'
  const next = await store.save(form)
  expect(next.form.transport).toBeUndefined()
  expect(store.list().records.find(r => r.id === first.id)?.form).toEqual(first.form)
  expect(exported(next.form).appendix.trim()).toBe('')
  expect(exported({ ...blankApplication('2026-05-04'), description: '做运输报告', items: [31] }).appendix)
    .not.toMatch(/外箱完整|数据|草稿已修改/)
})

it('rejects malformed appendix data and duplicate owners for linked quantities and results', () => {
  const form = { ...blankApplication('2026-05-03'), description: '运输报告', items: [31] }
  expect(isApplication(form)).toBe(true)
  expect(isApplication({ ...form, transport: { check: { N: '1CTN', S: 'ACC' }, 'test:31': { O: '0', P: '', Q: '2' } } })).toBe(true)
  for (const transport of [
    null, [], { check: [] }, { check: null }, { other: { R: '错误行' } }, { size: { T: '错误列' } },
    { 'test:999': { R: '无此项目' } }, { 'test:31': { N: '覆盖' } }, { 'test:31': { S: '覆盖' } },
    { check: { R: { ref: 'A1' } } }, { check: { R: '禁用\u0002' } }, { check: { R: 'a'.repeat(32768) } },
    { check: { O: -1 } }, { weight: { P: '-1' } }, { size: { Q: '1.5' } }, { check: { P: '=1+2' } },
    { 'test:31': { O: '9007199254740992' } },
  ]) expect(isApplication({ ...form, transport })).toBe(false)
})

it('keeps a measured preset until explicitly removed and clears appendix edits when an ID is reused', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  const added = new Set<number>()
  syncCustomExtras(form, [{ side: 1, name: '包装检查', checked: true }], added)
  const id = form.items[0]!
  const key = 'test:' + id
  form.transport = { [key]: { R: '包装完好' } }
  syncCustomExtras(form, [], added)
  expect(applicationSnapshot(form).transport?.[key]?.R).toBe('包装完好')
  expect(changeTest(form, 1, '替换', id, '密封检查')).toBe('')
  expect(form.items).toEqual([id])
  expect(form.transport[key]).toBeUndefined()
  form.transport[key] = { P: '2' }
  expect(changeTest(form, 1, '删除', id, '')).toBe('')
  expect(form.transport[key]).toBeUndefined()
})

it('writes exactly the displayed appendix cells, preserving text, defect counts and live cover links', () => {
  const form = blankApplication('2026-05-03')
  form.description = '做运输测试报告'
  form.testPlan = [[57], [30, 31]]
  form.items = [31, 57]
  form.samples = { E19: sampleQuantity(' 2 '), K21: sampleQuantity('1CTN') }
  form.results = { F19: 'ACC', L21: '参考' }
  form.transport = {
    check: { M: '包装预检', N: '1CTN', O: '0', P: '1', Q: '2', R: '封口 & 边角 <复查>', S: 'Rej' },
    size: { M: '', R: '  20 × 30 × 18 cm ' },
    weight: { R: '=1+1', S: '+本次结果' },
    'test:57': { R: '外观记录', P: '0' },
    'test:31': { M: '本次震箱', O: '1', Q: '02', R: '待复核' },
  }
  const { tests } = transportLayout(form)
  expect(tests.map(t => t.key)).toEqual(['check', 'size', 'weight', 'test:57', 'test:31'])
  expect(tests[1]!.values[0]).toBe('包装尺寸 Master Carton Size')
  expect(tests[4]).toMatchObject({
    name: expect.stringContaining('运输'), sampleKey: 'K21', resultKey: 'L21',
    quantity: { ref: 'K20', value: '1CTN' }, result: { ref: 'L20', value: '参考' },
    values: ['本次震箱', '1CTN', '1', '', '02', '待复核', '参考'],
  })
  expect(tests[3]!.values[1]).toBe('2pcs')
  const book = exported(form)
  expectPhotoGrid(book, 21)
  for (const [index, line] of tests.entries()) {
    for (const [i, col] of Array.from('MNOPQRS').entries()) {
      const cell = book.cell(col + (17 + index))!
      const link = col === 'N' ? line.quantity : col === 'S' ? line.result : undefined
      const formula = cell.querySelector('f')
      if (link) {
        expect(formula?.textContent).toContain(link.ref)
        expect(cell.querySelector('v')?.textContent).toBe(line.values[i])
      } else {
        expect(formula).toBeNull()
        expect(cell.textContent).toBe(line.values[i])
      }
    }
  }
  expect(book.cell('O17')?.querySelector('v')?.textContent).toBe('0')
  expect(book.cell('R19')?.getAttribute('t')).toBe('inlineStr')
  expect(parseApplication(book.bytes, '运输报告.xlsx').transport).toBeUndefined()
})

it('exports descriptions in selection order below an occupied inspection and package measurement', () => {
  const form = blankApplication('2026-12-30')
  form.description = '做运输报告'
  form.transportPickMode = true
  pickTransportItem(form, '包装尺寸 Master Carton Size')
  form.transport = { check: { R: '做运输报告' }, 'extra:1': { R: '666' } }
  pickTransportDescription(form, 'check', 0, '外箱')
  pickTransportDescription(form, 'check', 0, '内盒')
  const { cell } = exported(applicationSnapshot(form))
  expect(['R17', 'R18', 'R19', 'R20'].map(ref => cell(ref)?.textContent)).toEqual(['做运输报告', '666', '外箱', '内盒'])
  expect(cell('M18')?.textContent).toContain('包装尺寸')
})

it.each(['up', 'down', 'split'] as const)('exports the first description cell after %s without overwriting the photo caption', action => {
  const form = blankApplication('2026-12-30')
  form.description = '运输报告'
  form.transportPickMode = true
  form.transport = { check: { N: '2CTN', R: '外箱检查' } }
  expect(editTransport(form, 'check', 5, action)).toBe('')
  if (action === 'split') form.transport.check!.splits!.R![0] = '内盒检查'
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const { sheet, cell } = exported(saved)
  const last = action === 'split' ? 'T' : 'S'
  expect(sheet.querySelector(`mergeCell[ref="M16:${last}16"]`)).not.toBeNull()
  expect(cell('M16')?.textContent).toBe('包装产品图')
  expect(cell('N' + (action === 'up' ? 18 : 17))?.textContent).toBe('2CTN')
  expect(cell('R17')?.textContent).toBe('外箱检查')
  const merged = (ref: string) => sheet.querySelector(`mergeCell[ref="${ref}"]`) !== null
  expect(merged('R17:R18')).toBe(action !== 'split')
  expect(cell('R18')?.textContent).toBe('')
  if (action === 'split') {
    expect(cell('S17')?.textContent).toBe('内盒检查')
    expect(cell('T6')?.textContent).toBe('结果')
    expect(merged('R6:S6')).toBe(true)
    expect(merged('R17:S17')).toBe(false)
    expect(merged('R18:S18')).toBe(true)
    expect(merged('M17:M18')).toBe(false)
  }
})

it('aligns two and three description fields on different rows and remaps result formulas and print area', () => {
  const form = blankApplication('2026-12-30')
  form.description = '运输报告'
  form.items = [31]
  form.results.L21 = 'ACC'
  form.transport = {
    check: { R: '甲', splits: { R: ['乙', '丙'] } },
    size: { R: '宽度', splits: { R: ['长度'] } },
  }
  expect(editTransport(form, 'weight', 5, 'right')).toBe('')
  const { sheet, cell, printArea } = exported(applicationSnapshot(form))
  expect(['R17', 'S17', 'T17', 'U17'].map(ref => cell(ref)?.textContent)).toEqual(['甲', '乙', '', '丙'])
  expect(['R18', 'T18'].map(ref => cell(ref)?.textContent)).toEqual(['宽度', '长度'])
  for (const ref of ['M1:V2', 'R6:U6', 'S17:T17', 'R18:S18', 'T18:U18', 'R19:V19', 'R20:U20']) {
    expect(sheet.querySelector(`mergeCell[ref="${ref}"]`), ref).not.toBeNull()
  }
  expect(cell('V20')?.querySelector('f')?.textContent).toContain('L21')
  expect(cell('V20')?.querySelector('v')?.textContent).toBe('ACC')
  expect(printArea).toContain('$V$')
  expect(sheet.querySelector('dimension')?.getAttribute('ref')).toMatch(/^A1:V/)
})

it('keeps links in the first part and treats the second as an independent editable Excel cell', () => {
  const form = blankApplication('2026-12-30')
  form.description = '运输报告'
  form.items = [31]
  form.samples.K21 = '3pcs'
  form.results.L21 = 'ACC'
  form.transport = { 'test:31': { splits: { N: ['备用'], O: ['2'], S: ['复测'] } } }
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const { cell, sheet } = exported(saved)
  expect(cell('N20')?.querySelector('f')?.textContent).toContain('K21')
  expect(cell('O20')?.textContent).toBe('备用')
  expect(cell('Q20')?.querySelector('v')?.textContent).toBe('2')
  expect(cell('U20')?.querySelector('f')?.textContent).toContain('L21')
  expect(cell('V20')?.textContent).toBe('复测')
  expect(sheet.querySelector('mergeCell[ref="P5:S5"]')).not.toBeNull()
})

it('exports font colours by visible cell, including merged owners, split fields, numbers and cover links', () => {
  const form = blankApplication('2026-12-30')
  form.description = '运输报告'
  form.items = [31]
  form.samples.K21 = '3pcs'
  form.results.L21 = 'ACC'
  form.transportRows = [{ key: 'extra:1', after: '' }]
  form.transportMerges = [{ rows: ['extra:1', 'check'], start: 'M', end: 'M', source: 'check' }]
  form.transport = {
    check: {
      O: '1', P: '2', R: '整箱', splits: { R: ['内盒'] },
      colors: { M: ['#0000FF'], O: ['#d93212'], P: ['#D93212'], R: [null, '#0000FF'] },
    },
    'test:31': { colors: { N: ['#0000FF'], S: ['#D93212'] } },
  }
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const { sheet, cell, xml } = exported(saved)
  const styles = xml('xl/styles.xml')
  const formats = styles.querySelectorAll('cellXfs > xf')
  const fonts = styles.querySelectorAll('fonts > font')
  const style = (ref: string) => formats[Number(cell(ref)!.getAttribute('s'))]!
  const ink = (ref: string) => fonts[Number(style(ref).getAttribute('fontId'))]!.querySelector('color')?.getAttribute('rgb')
  expect(sheet.querySelector('mergeCell[ref="M17:M18"]')).toBeTruthy()
  expect(cell('M17')?.textContent).toBe('测试前检查')
  expect(ink('M17')).toBe('FF0000FF')
  expect(style('M17').getAttribute('borderId')).toBe(style('M19').getAttribute('borderId'))
  expect(style('M17').querySelector('alignment')?.getAttribute('horizontal')).toBe('left')
  expect(cell('O18')?.querySelector('v')?.textContent).toBe('1')
  expect(ink('O18')).toBe('FFD93212')
  expect(style('P18')).toBe(style('O18'))
  expect(ink('R18')).toBe('FF000000')
  expect(cell('S18')?.textContent).toBe('内盒')
  expect(ink('S18')).toBe('FF0000FF')
  expect(style('S18').getAttribute('fontId')).toBe(style('M17').getAttribute('fontId'))
  expect(cell('N21')?.querySelector('f')?.textContent).toContain('K21')
  expect(cell('T21')?.querySelector('f')?.textContent).toContain('L21')
  expect(ink('N21')).toBe('FF0000FF')
  expect(ink('T21')).toBe('FFD93212')
  expect(style('T21').getAttribute('borderId')).toBe(style('T20').getAttribute('borderId'))
  expect(style('T21').querySelector('alignment')?.getAttribute('horizontal')).toBe('center')
  expect(ink('L21')).not.toBe('FFD93212')
  expect(ink('M19')).toBe('FF000000')
})

it('exports added rows and native appendix merges, then restores covered cells on split', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  form.items = [31, 32]
  form.testPlan = [[57], [31, 32]]
  form.samples = { K21: '3pcs' }
  form.results = { L21: 'ACC' }
  form.transportRows = [{ key: 'extra:1', after: 'check' }]
  form.transport = {
    check: { O: '0', R: '外箱完整' },
    'extra:1': { M: '封箱检查', N: '1CTN' },
  }
  form.transportMerges = [
    { rows: ['check'], start: 'O', end: 'Q' },
    { rows: ['check', 'extra:1'], start: 'R', end: 'S' },
    { rows: ['size', 'weight'], start: 'M', end: 'M' },
    { rows: ['test:32'], start: 'R', end: 'S' },
  ]
  const { sheet, cell } = exported(form)
  const merges = sheet.querySelector('mergeCells')!
  expect(Number(merges.getAttribute('count'))).toBe(merges.children.length)
  for (const ref of ['O17:Q17', 'R17:S18', 'M19:M20', 'R22:S22']) {
    expect(merges.querySelectorAll('mergeCell[ref="' + ref + '"]')).toHaveLength(1)
  }
  expect(cell('O17')?.querySelector('v')?.textContent).toBe('0')
  expect(cell('R17')?.textContent).toBe('外箱完整')
  expect(cell('M18')?.textContent).toBe('封箱检查')
  expect(cell('N18')?.textContent).toBe('1CTN')
  expect(cell('M19')?.textContent).toContain('包装尺寸')
  for (const ref of ['P17', 'Q17', 'S17', 'R18', 'S18', 'M20', 'S22']) {
    expect(cell(ref)?.hasAttribute('s'), ref).toBe(true)
    expect(cell(ref)?.childElementCount, ref).toBe(0)
  }
  expect(cell('M21')?.textContent).toContain('震箱')
  expect(cell('N21')?.querySelector('f')?.textContent).toContain('K19')
  expect(cell('S21')?.querySelector('f')?.textContent).toContain('L19')
  expect(cell('N21')?.querySelector('v')?.textContent).toBe('3pcs')
  expect(cell('S21')?.querySelector('v')?.textContent).toBe('ACC')

  delete form.transportMerges
  const split = exported(form)
  expectPhotoGrid(split, 22)
  expect(split.cell('M20')?.textContent).toContain('包装重量')
  expect(split.cell('M18')?.textContent).toBe('封箱检查')
  expect(split.cell('S22')?.querySelector('f')?.textContent).toContain('L20')
})

it('generates only the selected tests with empty evidence and no inherited sample data across exports', () => {
  const form = {
    ...blankApplication('2026-04-28'), companyHeading: '甲厂 & 样品部', product: '样品一号',
    description: '做老化、运输测试。', items: [32, 31, 39],
    samples: { K21: '3CTN', K22: '2CTN', K31: '1CTN', E19: '未选数量' },
    results: { L21: 'ACC', L22: 'Rej', F19: '未选结果' },
  }
  const first = exported(form)
  expectPhotoGrid(first, 19 + form.items.length)
  expect(first.sheets).toEqual(['首页'])
  expect(first.parts['xl/worksheets/sheet2.xml']).toBeUndefined()
  expect(first.book.querySelector('workbookView')?.getAttribute('activeTab')).toBe('0')
  expect(first.printArea).toBe('首页!$A$1:$S$51')
  expect(first.xml('xl/sharedStrings.xml').documentElement.textContent).not.toContain('银辉')
  const { sheet, cell } = first
  expect(sheet.querySelector('sheetView')!.getAttribute('view') ?? 'normal').toBe('normal')
  expect(sheet.querySelector('pageSetup')?.getAttribute('orientation')).toBe('landscape')
  expect(sheet.querySelector('pageSetup')?.getAttribute('fitToWidth')).toBe('1')
  expect(sheet.querySelector('row[r="48"]')?.getAttribute('ht')).toBe('9')
  for (const range of ['M1:S2', 'M3:S3', 'M4:S4']) {
    expect(sheet.querySelector('mergeCell[ref="' + range + '"]')).not.toBeNull()
  }
  expect(cell('A3')?.textContent).toContain('QA 测试申请单')
  expect(cell('M1')?.querySelector('v')?.textContent?.trim()).toBe(form.companyHeading)
  expect(cell('M1')?.querySelector('f')?.textContent?.replaceAll('$', '')).toMatch(/\bA1\b/)
  expect(cell('M3')?.textContent).toContain('Q.A Test Report (Attached Page)')
  expect(cell('M4')?.textContent).toMatch(/Q\.A\s*测试报告附件页/)
  expect(cell('M4')?.textContent).toContain('运输报告')
  expect(['M5', 'N5', 'O5', 'R5', 'S5'].map(ref => cell(ref)?.textContent))
    .toEqual([/Testing\s+Item/i, /Sample\s+Size/i, /Defect Class/i, /Description/i, /Result/i].map(re => expect.stringMatching(re)))
  expect(['M6', 'N6', 'O6', 'P6', 'Q6', 'R6', 'S6'].map(ref => cell(ref)?.textContent))
    .toEqual(['测试项目', '样板数', 'Cri', 'Maj', 'Min', '描述', '结果'].map(s => expect.stringContaining(s)))
  expect(['M17', 'M18', 'M19', 'M20', 'M21', 'M22'].map(ref => cell(ref)?.textContent))
    .toEqual(['测试前检查', '包装尺寸', '包装重量', '老化', '震箱', '投箱'].map(s => expect.stringContaining(s)))
  expect(first.appendix).not.toMatch(/未选|外观|迷你球|宠物猫|220RPM|4\.807KG/)
  expect(sheet.querySelectorAll('drawing')).toHaveLength(1)
  const media = (files: typeof first.parts) => Object.keys(files).filter(k => /^xl\/(media|drawings)\//.test(k)).sort()
  expect(media(first.parts)).toEqual(media(assets.template))
  for (const row of [17, 18, 19, 20, 21, 22]) {
    for (const col of 'OPQR') expect(cell(col + row)?.textContent).toBe('')
  }
  expect(parseApplication(first.bytes, '测试.xlsx')).toMatchObject({
    description: form.description, items: [31, 32, 39], samples: { K21: '3CTN', K22: '2CTN', K31: '1CTN' }, results: {},
  })
  const next = exported({ ...blankApplication('2026-05-03'), description: '做运输报告' })
  expect(next.sheets).toEqual(['首页'])
  expect(next.appendix).toContain('测试前检查')
  expect(next.appendix).not.toMatch(/甲厂|样品一号|老化|震箱|投箱|CTN|ACC|Rej/)
  expect(next.sheet.documentElement.textContent).not.toMatch(/样品一号|CTN|ACC|Rej/)
})

it('places second-group photos after the last test, keeping the footer and drawing identities intact', () => {
  const form = blankApplication('2026-12-30')
  form.description = '做运输报告'
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 420 }
  const lower = { ...photo, group: 2 as const }
  form.transportPhotos = [lower, photo, ...Array(5).fill(lower)]
  form.transportRows = Array.from({ length: 13 }, (_, i) => ({ key: 'extra:' + (i + 1), after: 'check' }))
  const saved = applicationSnapshot(form)
  const layout = transportLayout(saved)
  expect(layout.captionRow).toBe(16)
  expect(layout.bodyEnd).toBe(32)
  expect(layout.strips.map(strip => [strip.row, strip.indices])).toEqual([[7, [1]], [33, [0, 2, 3, 4]], [40, [5, 6]]])
  const { cell, xml, printArea } = exported(saved)
  expect(cell('M32')?.textContent).toContain('包装重量')
  expect(printArea).toBe('首页!$A$1:$S$51')
  const anchors = Array.from(xml('xl/drawings/drawing1.xml').getElementsByTagNameNS('*', 'oneCellAnchor'))
  expect(anchors).toHaveLength(7)
  expect(anchors.map(a => Number(a.getElementsByTagNameNS('*', 'row')[0]!.textContent) + 1))
    .toEqual([7, 33, 33, 33, 33, 40, 40])
  expect(anchors.map(a => a.getElementsByTagNameNS('*', 'blip')[0]!.getAttribute('r:embed')))
    .toEqual([2, 1, 3, 4, 5, 6, 7].map(n => 'rIdTransport' + n))
  const footer = addTransportRow(form, 'footer')
  pickTransportRowItem(form, footer, 0, '投掷 TOY DROP')
  form.transportPhotos = Array(12).fill(lower)
  const full = transportLayout(form)
  expect(full.strips.map(strip => strip.row)).toEqual([38, 45, 52])
  const extended = exported(form)
  expect(extended.cell('M37')?.textContent).toBe('投掷 TOY DROP')
  expect(extended.printArea).toBe('首页!$A$1:$S$' + (full.end + 1))
  expect(full.end).toBe(59)
})

it('exports new pictures at half width alone and full slot width in rows of three or four', () => {
  const form = blankApplication('2026-12-31')
  form.description = '做运输报告'
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 1280, height: 720, fitVersion: 2 as const }
  form.transportPhotos = [
    photo, photo, photo, { ...photo, width: 360 }, { ...photo, caption: '补拍' },
    ...Array.from({ length: 3 }, () => ({ ...photo, group: 2 as const })),
  ]
  const saved = applicationSnapshot(form)
  const strips = transportLayout(saved).strips
  expect(strips.map(s => s.photos.length)).toEqual([4, 1, 3])
  const book = exported(saved)
  const width = Array.from(book.sheet.querySelectorAll('cols > col'))
    .filter(col => Number(col.getAttribute('min')) >= 13)
    .reduce((sum, col) => sum + Math.round(Number(col.getAttribute('width')) * 7), 0)
  const drawing = book.xml('xl/drawings/drawing1.xml')
  const anchors = Array.from(drawing.getElementsByTagNameNS('*', 'oneCellAnchor'))
  expect(anchors).toHaveLength(8)
  for (const [i, anchor] of anchors.entries()) {
    const extent = anchor.getElementsByTagNameNS('*', 'ext')[0]!
    const w = Number(extent.getAttribute('cx')) / 9525
    const h = Number(extent.getAttribute('cy')) / 9525
    expect(w / h).toBeCloseTo(i === 3 ? 0.5 : 16 / 9)
    if (i === 3) expect(h).toBeCloseTo(width * 0.22)
    else if (i === 4) expect(w).toBeCloseTo(width * 0.52)
    else expect(w).toBeCloseTo(width / (i < 4 ? 4 : 3) - 12)
  }
  expect(book.cell('M' + (strips[1]!.row + strips[1]!.rows))?.textContent).toBe('补拍')
})

it('exports individual photo offsets and sizes inside their own slots, then restores the legacy layout on reset', () => {
  const form = blankApplication('2026-12-31')
  form.description = '做运输报告'
  form.transportRows = Array.from({ length: 23 }, (_, i) => ({ key: 'extra:' + (i + 1), after: 'check' }))
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 400 }
  form.transportPhotos = [{ ...photo, caption: '正面' }, photo, { ...photo, group: 2 }]
  form.transportPhotoNotes = { 1: '包装', 2: '外观' }
  const original = exported(form)
  form.transportPhotos[0]!.placement = { x: 25, y: 30, scale: 1.5 }
  form.transportPhotos[2]!.placement = { x: -40, y: -20, scale: 0.5 }
  const saved = applicationSnapshot(form)
  const layout = transportLayout(saved)
  const upper = layout.strips[0]!
  const lower = layout.strips[1]!
  expect(upper.rows).toBeGreaterThan(7)
  const book = exported(saved)
  const { sheet, cell, printArea } = book
  expect(cell('M' + (upper.row + upper.rows))?.textContent).toBe('正面')
  expect(cell('M' + (upper.row + upper.rows + 1))?.textContent).toBe('第一组备注：包装')
  expect(cell('M' + layout.captionRow)?.textContent).toBe('包装产品图')
  expect(cell('M' + (lower.row + lower.rows))?.textContent).toBe('第二组备注：外观')
  expect(printArea).toBe('首页!$A$1:$T$' + (layout.end + 1))

  // Decode the spreadsheet anchors independently of the placement helper.
  const cols = Array.from(sheet.querySelectorAll('cols > col')).filter(c => Number(c.getAttribute('min')) >= 13)
    .map(c => Math.round(Number(c.getAttribute('width')) * 7))
  const width = cols.reduce((sum, px) => sum + px, 0)
  const heights = new Map(Array.from(sheet.querySelectorAll('sheetData > row'), r =>
    [Number(r.getAttribute('r')), Number(r.getAttribute('ht')) * 4 / 3] as const))
  function height(row: number, count: number) {
    return Array.from({ length: count }, (_, i) => heights.get(row + i) || 28).reduce((a, b) => a + b, 0)
  }
  const drawing = book.xml('xl/drawings/drawing1.xml')
  const boxes = Array.from(drawing.getElementsByTagNameNS('*', 'oneCellAnchor'), (anchor, i) => {
    const node = (name: string) => anchor.getElementsByTagNameNS('*', name)[0]!
    const strip = i < 2 ? upper : lower
    const col = Number(node('col').textContent) - 12
    const row = Number(node('row').textContent) + 1 - strip.row
    const left = cols.slice(0, col).reduce((a, b) => a + b, 0) + Number(node('colOff').textContent) / 9525
    const top = height(strip.row, row) + Number(node('rowOff').textContent) / 9525
    const w = Number(node('ext').getAttribute('cx')) / 9525
    const h = Number(node('ext').getAttribute('cy')) / 9525
    expect(w / h).toBeCloseTo(0.75)
    expect(top).toBeGreaterThanOrEqual(0)
    expect(top + h).toBeLessThanOrEqual(height(strip.row, strip.rows))
    return { left, top, w, h }
  })
  expect(boxes).toHaveLength(3)
  const first = boxes[0]!, second = boxes[1]!, third = boxes[2]!
  expect(first.left + first.w / 2).toBeCloseTo(width / 4 + 25)
  expect(first.left + first.w).toBeLessThan(width / 2)
  expect(first.top).toBeGreaterThan(6)
  expect(first.h).toBeCloseTo(second.h * 1.5)
  expect(second.left + second.w / 2).toBeCloseTo(width * 3 / 4)
  expect(third.left + third.w / 2).toBeCloseTo(width / 2 - 40)
  expect(third.h).toBeCloseTo((height(lower.row, 7) - 12) / 2)
  expect(third.top + third.h / 2).toBeLessThan(height(lower.row, lower.rows) / 2)

  for (const item of saved.transportPhotos!) delete item.placement
  const reset = exported(saved)
  expect(reset.printArea).toBe(original.printArea)
  expect(strFromU8(reset.parts['xl/drawings/drawing1.xml']!)).toBe(strFromU8(original.parts['xl/drawings/drawing1.xml']!))
})

it('rotates the stretched original pictures about their own centres without covering adjacent slots or captions', () => {
  const form = blankApplication('2026-12-31')
  form.description = '做运输报告'
  const src = 'data:image/jpeg;base64,/9j/2Q=='
  form.transportPhotos = [
    { src, width: 500, height: 200, caption: '左侧', placement: { x: -100, y: 0, scale: 2, scaleY: 0.5, rotation: 270 } },
    { src, width: 300, height: 400, caption: '右侧', placement: { x: 20, y: 0, scale: 0.75, scaleY: 2, rotation: 90 } },
    { src, width: 300, height: 400, group: 2, caption: '底部', placement: { x: 10, y: 25, scale: 1, scaleY: 1.2, rotation: 225.5 } },
  ]
  form.transportPhotoNotes = { 1: '包装', 2: '外观' }
  const saved = applicationSnapshot(form)
  const layout = transportLayout(saved)
  const { sheet, xml, parts, cell } = exported(saved)
  const [upper, lower] = layout.strips
  expect(upper!.rows).toBeGreaterThan(7)
  expect(cell('M' + (upper!.row + upper!.rows))?.textContent).toBe('左侧')
  expect(cell('M' + (upper!.row + upper!.rows + 1))?.textContent).toBe('第一组备注：包装')
  expect(cell('M' + layout.captionRow)?.textContent).toBe('包装产品图')
  expect(cell('M' + (lower!.row + lower!.rows))?.textContent).toBe('底部')
  expect(cell('M' + (lower!.row + lower!.rows + 1))?.textContent).toBe('第二组备注：外观')

  // Reconstruct the absolute origin from the cell markers, including A:L and the header.
  const cols: number[] = []
  for (const col of sheet.querySelectorAll('cols > col')) {
    for (let i = Number(col.getAttribute('min')); i <= Number(col.getAttribute('max')); i++) {
      cols[i - 1] = Math.round(Number(col.getAttribute('width')) * 7)
    }
  }
  const rows: number[] = []
  for (const row of sheet.querySelectorAll('sheetData > row')) {
    rows[Number(row.getAttribute('r')) - 1] = Number(row.getAttribute('ht')) * 4 / 3 || 28
  }
  const sum = (values: number[], end: number) => values.slice(0, end).reduce((a, b) => a + b, 0)
  const start = sum(cols, 12)
  const drawing = xml('xl/drawings/drawing1.xml')
  const anchors = Array.from(drawing.getElementsByTagNameNS('*', 'oneCellAnchor'))
  expect(anchors).toHaveLength(3)
  for (const [i, anchor] of anchors.entries()) {
    const node = (name: string) => anchor.getElementsByTagNameNS('*', name)[0]!
    const col = Number(node('col').textContent)
    const row = Number(node('row').textContent)
    const dx = Number(node('colOff').textContent) / 9525
    const dy = Number(node('rowOff').textContent) / 9525
    expect(dx).toBeGreaterThanOrEqual(0)
    expect(dy).toBeGreaterThanOrEqual(0)
    expect(dx).toBeLessThan(cols[col]!)
    expect(dy).toBeLessThan(rows[row]!)
    if (i === 0) expect(col).toBeLessThan(12)
    if (i === 1) expect(row).toBeLessThan(upper!.row - 1)
    const left = sum(cols, col) + dx
    const top = sum(rows, row) + dy
    const transform = node('xfrm')
    const angle = Number(transform.getAttribute('rot')) / 60000
    expect(angle).toBe([270, 90, 225.5][i])
    expect(Number(node('off').getAttribute('x')) / 9525).toBeCloseTo(left)
    expect(Number(node('off').getAttribute('y')) / 9525).toBeCloseTo(top)
    const size = transform.getElementsByTagNameNS('*', 'ext')[0]!
    for (const key of ['cx', 'cy']) expect(size.getAttribute(key)).toBe(node('ext').getAttribute(key))
    const w = Number(size.getAttribute('cx')) / 9525
    const h = Number(size.getAttribute('cy')) / 9525
    expect(w / h).toBeCloseTo([10, 0.28125, 0.625][i]!)
    const strip = i < 2 ? upper! : lower!
    const slot = (sum(cols, cols.length) - start) / strip.photos.length
    const slotLeft = start + slot * (i === 1 ? 1 : 0)
    const cx = left + w / 2, cy = top + h / 2
    expect(cx).toBeCloseTo(slotLeft + slot / 2 + [-100, 20, 10][i]!)
    const sin = Math.abs(Math.sin(angle * Math.PI / 180)), cos = Math.abs(Math.cos(angle * Math.PI / 180))
    const halfWidth = (cos * w + sin * h) / 2, halfHeight = (sin * w + cos * h) / 2
    expect(cx - halfWidth).toBeGreaterThan(slotLeft)
    expect(cx + halfWidth).toBeLessThan(slotLeft + slot)
    expect(cy - halfHeight).toBeGreaterThan(sum(rows, strip.row - 1))
    expect(cy + halfHeight).toBeLessThan(sum(rows, strip.row - 1 + strip.rows))
    expect(Buffer.from(parts['xl/media/transport' + (i + 1) + '.jpeg']!).toString('base64')).toBe(src.split(',')[1])
  }
})

it('uses a signed absolute origin when a sideways picture starts above the sheet before rotation', () => {
  const form = blankApplication('2026-12-31')
  form.description = '运输报告'
  form.transportPhotos = [{
    src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 400,
    placement: { x: 0, y: 0, scale: 0.5, scaleY: 3, rotation: 90 },
  }]
  const drawing = exported(form).xml('xl/drawings/drawing1.xml')
  const picture = Array.from(drawing.getElementsByTagNameNS('*', 'absoluteAnchor'))
    .find(anchor => anchor.getElementsByTagNameNS('*', 'blip')[0]?.getAttribute('r:embed') === 'rIdTransport1')!
  const node = (name: string) => picture.getElementsByTagNameNS('*', name)[0]!
  expect(Number(node('pos').getAttribute('y'))).toBeLessThan(0)
  expect(node('off').getAttribute('y')).toBe(node('pos').getAttribute('y'))
  expect(node('xfrm').getAttribute('rot')).toBe(String(90 * 60000))
})

it('aligns caption cells with their pictures across split columns, a footer and both photo groups', () => {
  const form = blankApplication('2026-12-30')
  form.description = '做运输报告'
  form.remarks = '申请单原备注'
  form.items = [31]
  form.results.L21 = 'ACC'
  form.transport = { check: { R: '外箱', splits: { R: ['内盒'] } } }
  const footer = addTransportRow(form, 'footer')
  form.transport[footer] = { M: '末行记录' }
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 420 }
  const lower = { ...photo, group: 2 as const }
  const detail = '跌落后局部照片'.repeat(4)
  form.transportPhotos = [
    { ...lower, caption: detail }, { ...photo, caption: '正面\n边角' }, photo,
    { ...photo, caption: '=1+2' }, { ...photo, caption: '侧面 & <封条>' }, { ...photo, caption: '  ' },
    lower, { ...lower, caption: '底部' },
  ]
  form.transportPhotoNotes = { 1: '包装全貌', 2: '测试结果' }
  const saved = applicationSnapshot(form)
  const layout = transportLayout(saved)
  expect(layout.strips.map(s => [s.row, s.indices])).toEqual([[7, [1, 2, 3, 4]], [16, [5]], [48, [0, 6, 7]]])
  expect(layout.photoNotes.map(note => note.row)).toEqual([23, 58])
  const { sheet, cell, xml, printArea } = exported(saved)
  const values = (...refs: string[]) => refs.map(ref => cell(ref)?.textContent)
  expect(values('M14', 'O14', 'T14', 'X14')).toEqual(['正面\n边角', '', '=1+2', '侧面 & <封条>'])
  expect(values('M55', 'Q55', 'V55')).toEqual([detail, '', '底部'])
  expect(values('M23', 'M58', 'A46')).toEqual(['第一组备注：包装全貌', '第二组备注：测试结果', '申请单原备注'])
  expect(values('M26', 'U27', 'W27', 'M47')).toEqual(['包装产品图', '外箱', '内盒', '末行记录'])
  expect(cell('Y30')?.querySelector('f')?.textContent).toContain('L21')
  expect(cell('T14')?.getAttribute('t')).toBe('inlineStr')
  expect(cell('T14')?.querySelector('f')).toBeNull()
  const format = xml('xl/styles.xml').querySelectorAll('cellXfs > xf')[Number(cell('M55')?.getAttribute('s'))]
  expect(format?.querySelector('alignment')?.getAttribute('wrapText')).toBe('1')
  const widths = Array.from(sheet.querySelectorAll('cols > col')).filter(col => Number(col.getAttribute('min')) >= 13)
    .map(col => Number(col.getAttribute('width')))
  const columns = 'MNOPQRSTUVWXY'
  const fullWidth = widths.reduce((sum, value) => sum + value, 0)
  for (const ranges of [['M14:N15', 'O14:S15', 'T14:W15', 'X14:Y15'], ['M55:P57', 'Q55:U57', 'V55:Y57']]) {
    for (const ref of ranges) {
      expect(sheet.querySelectorAll('mergeCell[ref="' + ref + '"]'), ref).toHaveLength(1)
      const [left, right] = ref.split(':').map(cell => columns.indexOf(cell[0]!))
      const slot = widths.slice(left, right! + 1).reduce((sum, value) => sum + value, 0)
      expect(slot).toBeCloseTo(fullWidth / ranges.length)
    }
  }
  const anchors = Array.from(xml('xl/drawings/drawing1.xml').getElementsByTagNameNS('*', 'oneCellAnchor'))
  expect(anchors.map(a => Number(a.getElementsByTagNameNS('*', 'row')[0]!.textContent) + 1))
    .toEqual([7, 7, 7, 7, 16, 48, 48, 48])
  expect(printArea).toBe('首页!$A$1:$Y$60')
})

it('matches the test item font size for bold captions and group notes while keeping room for wrap and breaks', () => {
  const form = blankApplication('2026-12-31')
  form.description = '做运输报告'
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 600, height: 300 }
  form.transportPhotos = [{ ...photo, caption: '正面' }, { ...photo, group: 2, caption: '背面' }]
  form.transportPhotoNotes = { 1: '包装完整'.repeat(8), 2: '外观正常\n功能正常' }
  const { photoNotes, photoTextRows, rowNumber } = transportLayout(form)
  expect(photoNotes.map(note => note.span)).toEqual([2, 2])
  const { cell, sheet, xml } = exported(form)
  const styles = xml('xl/styles.xml')
  function cellFont(row: number) {
    const style = styles.querySelectorAll('cellXfs > xf')[Number(cell('M' + row)!.getAttribute('s'))]!
    const font = styles.querySelectorAll('fonts > font')[Number(style.getAttribute('fontId'))]!
    return { style, font, size: font.querySelector('sz')!.getAttribute('val') }
  }
  const item = cellFont(rowNumber(0))
  expect(photoTextRows).toHaveLength(4)
  for (const line of photoTextRows) {
    const { row, span } = line
    expect(cell('M' + row)?.textContent).toBe('captions' in line ? line.captions[0] : line.text)
    expect(sheet.querySelector(`mergeCell[ref="M${row}:S${row + span - 1}"]`)).toBeTruthy()
    const { style, font, size } = cellFont(row)
    expect(size).toBe(item.size)
    expect(font.querySelector('b')).toBeTruthy()
    expect(style.querySelector('alignment')?.getAttribute('wrapText')).toBe('1')
  }
})

it('anchors selected packaging images above the grid without replacing checkboxes, text, or the next application', () => {
  const form = blankApplication('2026-05-03')
  form.description = '做运输报告'
  const src = 'data:image/jpeg;base64,/9j/2Q=='
  form.transportPhotos = [{ src, width: 600, height: 300 }, { src, width: 300, height: 600 }]
  const key = addTransportRow(form, 'photoAbove')
  form.transport = { [key]: { M: '封箱' }, check: { N: '556ACC', splits: { R: ['右侧'] } } }
  const { xml, cell, parts } = exported(form)
  const drawing = xml('xl/drawings/drawing1.xml')
  const rels = xml('xl/drawings/_rels/drawing1.xml.rels')
  const pictures = Array.from(drawing.getElementsByTagNameNS('*', 'oneCellAnchor'))
  expect(pictures).toHaveLength(2)
  expect(drawing.getElementsByTagNameNS('*', 'jdecontrolRef').length).toBeGreaterThan(0)
  for (const [i, picture] of pictures.entries()) {
    const node = (name: string) => picture.getElementsByTagNameNS('*', name)[0]!
    expect(Number(node('col').textContent)).toBeGreaterThanOrEqual(12)
    expect(Number(node('row').textContent)).toBeGreaterThanOrEqual(6)
    expect(Number(node('row').textContent)).toBeLessThan(13)
    expect(Number(node('ext').getAttribute('cx')) / Number(node('ext').getAttribute('cy'))).toBeCloseTo(i ? 0.5 : 2)
    const id = node('blip').getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'embed')
    const path = rels.querySelector('[Id="' + id + '"]')!.getAttribute('Target')!.replace('../', 'xl/')
    expect(Buffer.from(parts[path]!).toString('base64')).toBe(src.split(',')[1])
  }
  expect(xml('[Content_Types].xml').querySelector('Default[Extension="jpeg"]')?.getAttribute('ContentType')).toBe('image/jpeg')
  expect(cell('M14')?.textContent).toBe('封箱')
  expect(cell('M16')?.textContent).toBe('包装产品图')
  expect(cell('N17')?.textContent).toBe('556ACC')
  const next = exported({ ...blankApplication('2026-05-04'), description: '做运输报告' })
  expect(Object.keys(next.parts).some(path => path.includes('media/transport'))).toBe(false)
  expect(next.xml('xl/drawings/drawing1.xml').getElementsByTagNameNS('*', 'oneCellAnchor')).toHaveLength(0)
})

it('writes added rows above the photo caption and shifts appendix merges without moving the cover links', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  form.items = [31]
  form.samples = { K21: '3pcs' }
  addTransportRow(form, 'photo')
  addTransportRow(form, 'photo')
  form.transport = { 'extra:1': { M: '包装检查', N: '1CTN', O: '2' }, 'extra:2': { R: '记录照片' } }
  expect(editTransport(form, 'extra:1', 2, 'right')).toBe('')
  expect(editTransport(form, 'check', 2, 'right')).toBe('')
  const { sheet, cell, appendix } = exported(applicationSnapshot(form))
  for (const ref of ['O15:P15', 'M17:S17', 'O18:P18']) {
    expect(sheet.querySelector(`mergeCell[ref="${ref}"]`)).not.toBeNull()
  }
  expect(['M14', 'M15', 'N15', 'O15', 'R16', 'M17', 'M18'].map(ref => cell(ref)?.textContent))
    .toEqual(['', '包装检查', '1CTN', '2', '记录照片', '包装产品图', '测试前检查'])
  expect(cell('N21')?.querySelector('f')?.textContent).toContain('K21')
  expect(cell('N21')?.querySelector('v')?.textContent).toBe('3pcs')
  expect(appendix).not.toContain('添加单元格')
})

it('exports consecutive photo entries including both shortcut rows with their merges', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  const first = addTransportRow(form, 'photoAbove')
  const lower = addTransportRow(form, 'photo')
  const second = addTransportRow(form, 'photoAbove')
  form.transport = { [first]: { M: '外箱', N: '2pcs' }, [second]: { M: '内盒', O: '1' }, [lower]: { R: '正面照片' } }
  expect(editTransport(form, second, 2, 'down')).toBe('')
  const { sheet, cell, appendix } = exported(applicationSnapshot(form))
  expect(['M13', 'O13', 'M14', 'N14', 'R15', 'M16', 'M17'].map(ref => cell(ref)?.textContent))
    .toEqual(['内盒', '1', '外箱', '2pcs', '正面照片', '包装产品图', '测试前检查'])
  expect(sheet.querySelector('mergeCell[ref="O13:O14"]')).not.toBeNull()
  expect(sheet.querySelector('mergeCell[ref="M16:S16"]')).not.toBeNull()
  expect(appendix).not.toContain('添加单元格')
})

it('preserves the headings and emits the photo caption once when only upper photo entries remain', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  form.transportPickMode = true
  expect(editTransport(form, 'check', 0, 'delete')).toBe('')
  for (let i = 1; i <= 9; i++) {
    const key = addTransportRow(form, 'photoAbove')
    form.transport ??= {}
    form.transport[key] = { M: '照片' + i }
  }
  const { sheet, cell, appendix } = exported(applicationSnapshot(form))
  expect(['M6', 'M7', 'M14', 'M15', 'M16', 'M17', 'M18'].map(ref => cell(ref)?.textContent))
    .toEqual(['测试项目', '照片9', '照片2', '照片1', '', '包装产品图', ''])
  expect(sheet.querySelector('mergeCell[ref="M17:S17"]')).not.toBeNull()
  expect(appendix.match(/包装产品图/g)).toHaveLength(1)
})

it('exports footer entries and their merges at the displayed rows without shifting the cover or photo section', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  form.items = [31]
  const first = addTransportRow(form, 'footer')
  addTransportRow(form, 'photo')
  const second = addTransportRow(form, 'footer')
  form.transport = { [first]: { M: '复查', O: '2' }, [second]: { R: '外箱完好', S: 'ACC' } }
  expect(editTransport(form, first, 2, 'down')).toBe('')
  const { sheet, cell, printArea, appendix } = exported(applicationSnapshot(form))
  expect(sheet.querySelector('mergeCell[ref="O37:O38"]')).not.toBeNull()
  expect(['M16', 'M17', 'M36', 'M37', 'O37', 'R38', 'S38', 'M50'].map(ref => cell(ref)?.textContent))
    .toEqual(['包装产品图', '测试前检查', '', '复查', '2', '外箱完好', 'ACC', ''])
  expect(cell('N20')?.querySelector('f')?.textContent).toContain('K21')
  expect(sheet.querySelector('row[r="37"]')?.getAttribute('ht')).toBe('21')
  expect(printArea).toBe('首页!$A$1:$S$51')
  expect(appendix).not.toContain('添加单元格')
  for (let i = 39; i < 50; i++) addTransportRow(form, 'footer')
  const third = addTransportRow(form, 'footer')
  form.transport[third] = { M: '追加检查' }
  const extended = exported(applicationSnapshot(form))
  expect(extended.cell('M37')?.textContent).toBe('复查')
  expect(extended.cell('M50')?.textContent).toBe('追加检查')
  expect(extended.cell('S51')).not.toBeNull()
  expect(extended.printArea).toBe('首页!$A$1:$S$52')
})

it('preserves the starting row of selected footer items and their sample through a save and workbook export', () => {
  const form = blankApplication('2026-12-30')
  form.transportPickMode = true
  form.description = '做运输报告'
  const first = addTransportRow(form, 'footerAbove')
  const lower = addTransportRow(form, 'footer')
  form.transport = { [first]: { N: '556Rej' }, [lower]: { M: '下方记录' } }
  for (const name of ['外箱复查', '投掷 TOY DROP', '包装重量 Master Carton Weight']) {
    pickTransportRowItem(form, first, 0, name)
  }
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const { cell } = exported(saved)
  expect(['M17', 'M18', 'M37', 'N37', 'M38', 'M39', 'M40', 'M45', 'M48'].map(ref => cell(ref)?.textContent))
    .toEqual(['测试前检查', '', '外箱复查', '556Rej', '投掷 TOY DROP', '包装重量 Master Carton Weight', '下方记录', '', ''])
})

it('exports upward and downward footer rows in sheet order around the common starting row', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  const first = addTransportRow(form, 'footerAbove')
  const lower = addTransportRow(form, 'footer')
  const second = addTransportRow(form, 'footerAbove')
  const last = addTransportRow(form, 'footer')
  form.transport = {
    [first]: { M: '开箱检查', S: 'ACC' }, [second]: { M: '外观检查', O: '1' },
    [lower]: { M: '装箱' }, [last]: { M: '封箱' },
  }
  expect(editTransport(form, second, 2, 'down')).toBe('')
  const { sheet, cell, printArea, appendix } = exported(applicationSnapshot(form))
  expect(['M16', 'M36', 'M37', 'M38', 'M39', 'M45', 'M48'].map(ref => cell(ref)?.textContent))
    .toEqual(['包装产品图', '外观检查', '开箱检查', '装箱', '封箱', '', ''])
  expect(sheet.querySelector('mergeCell[ref="O36:O37"]')).not.toBeNull()
  expect(cell('O36')?.textContent).toBe('1')
  expect(cell('S37')?.textContent).toBe('ACC')
  expect(printArea).toBe('首页!$A$1:$S$51')
  expect(appendix).not.toContain('添加单元格')
})

it('exports only picked transport entries in selection order with their source links and independent values', () => {
  const form = blankApplication('2026-05-03')
  form.transportPickMode = true
  form.description = '运输报告'
  form.items = [31, 32, 36]
  form.samples = { K21: '3pcs' }
  form.results = { L21: 'ACC' }
  expect(transportLayout(form).tests.map(row => row.name)).toEqual(['测试前检查'])
  expect(exported(form).cell('M18')?.textContent).toBe('')
  for (const item of ['运输（震箱）Vibration Test', '包装重量 Master Carton Weight', '外包装复查']) {
    pickTransportItem(form, item)
  }
  form.transport = { 'extra:2': { R: '1.2kg' }, 'extra:3': { S: '参考' } }
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(isApplication({ ...saved, transportRows: [{ key: 'extra:1', after: 'check', item: 'a\nb' }] })).toBe(false)
  const { cell, appendix } = exported(saved)
  expect(['M17', 'M18', 'M19', 'M20', 'M21'].map(ref => cell(ref)?.textContent)).toEqual([
    '测试前检查', '运输（震箱）Vibration Test', '包装重量 Master Carton Weight', '外包装复查', '',
  ])
  expect(appendix).not.toMatch(/包装尺寸|投掷|掷箱/)
  expect(cell('N18')?.querySelector('f')?.textContent).toContain('K21')
  expect(cell('S18')?.querySelector('f')?.textContent).toContain('L21')
  expect(cell('R19')?.textContent).toBe('1.2kg')
  expect(cell('S20')?.textContent).toBe('参考')
  expect(editTransport(form, 'extra:1', 0, 'delete')).toBe('')
  expect(transportLayout(form).tests.map(row => row.name)).toEqual(['测试前检查', '包装重量 Master Carton Weight', '外包装复查'])
  expect(form.items).toEqual([31, 32, 36])
  expect(form.results.L21).toBe('ACC')
  expect(transportLayout(saved).tests[1]?.name).toBe('运输（震箱）Vibration Test')
  const previous = saved.items
  saved.items = [32, 36]
  preservePickedMeasurements(saved, previous)
  const detached = applicationSnapshot(saved)
  expect(isApplication(detached)).toBe(true)
  expect(detached.samples.K21).toBeUndefined()
  expect(detached.results.L21).toBeUndefined()
  expect(transportLayout(detached).tests[1]?.values).toEqual(['运输（震箱）Vibration Test', '3pcs', '', '', '', '', 'ACC'])
  const copy = exported(detached)
  expect(copy.cell('N18')?.querySelector('f')).toBeNull()
  expect(copy.cell('N18')?.textContent).toBe('3pcs')
  expect(copy.cell('S18')?.textContent).toBe('ACC')
})

it('keeps deleted defaults out of the saved appendix while retaining the caption, added rows and left sheet', () => {
  const form = blankApplication('2026-05-03')
  form.description = '运输报告'
  form.items = [31, 32, 36]
  form.samples.K21 = '2pcs'
  form.results.L21 = 'ACC'
  form.transport = { size: { R: '旧尺寸' }, 'test:31': { O: '3' } }
  addTransportRow(form, 'photo')
  pickTransportItem(form, '独立行')
  for (const key of ['check', 'size', 'weight', 'test:36', 'test:31', 'test:32']) {
    expect(editTransport(form, key, 6, 'delete')).toBe('')
  }
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(saved.transport).toBeUndefined()
  expect(saved.items).toEqual([31, 32, 36])
  expect(saved.samples.K21).toBe('2pcs')
  expect(saved.results.L21).toBe('ACC')
  expect(exported(saved).cell('M17')?.textContent).toBe('独立行')
  expect(editTransport(form, 'extra:2', 6, 'delete')).toBe('')
  const empty = exported(applicationSnapshot(form))
  expect(empty.cell('M16')?.textContent).toBe('包装产品图')
  expect(empty.cell('M17')?.textContent).toBe('')
  expect(empty.appendix).not.toMatch(/测试前检查|包装尺寸|包装重量|掷箱|投掷|震箱|旧尺寸/)
  expect(empty.sheet.querySelector('mergeCell[ref="M16:S16"]')).not.toBeNull()
  restoreTransportCheck(form)
  expect(form.transportOmitted).not.toContain('check')
  expect(saved.transportOmitted).toContain('check')
  form.description = ''
  expect(applicationSnapshot(form).transportOmitted).toBeUndefined()
})

it('saves and exports a removed safety test only on the cover, retaining its same-named reliability row', () => {
  const form = blankApplication('2026-12-29')
  form.description = '运输报告'
  form.transportPickMode = true
  form.items = [57, 29]
  form.samples = { E19: '3pcs', K19: '6pcs' }
  form.results = { F19: 'ACC', L19: 'Rej' }
  form.transport = { 'test:57': { R: '安全检查' }, 'test:29': { R: '可靠性检查' } }
  expect(editTransport(form, 'test:57', 6, 'delete')).toBe('')
  const restored = JSON.parse(JSON.stringify(applicationSnapshot(form)))
  expect(isApplication(restored)).toBe(true)
  expect(transportLayout(restored).tests.map(t => t.key)).toEqual(['check', 'test:29'])
  const { cell, appendix } = exported(restored)
  expect(appendix).not.toContain('安全检查')
  expect(['E19', 'F19', 'M18', 'R18'].map(ref => cell(ref)?.textContent))
    .toEqual(['3pcs', 'ACC', '外观 AESTHETICS', '可靠性检查'])
  for (const [ref, source, value] of [['N18', 'K19', '6pcs'], ['S18', 'L19', 'Rej']] as const) {
    expect(cell(ref)?.querySelector('f')?.textContent).toBe('IF(' + source + '="","",' + source + ')')
    expect(cell(ref)?.querySelector('v')?.textContent).toBe(value)
  }
})

it('exports transport test names without the reliability prefix in column M', () => {
  const { cell } = exported({ ...blankApplication('2026-05-03'), description: '运输报告', items: [31, 32, 36] })
  expect(['M20', 'M21', 'M22'].map(ref => cell(ref)?.textContent))
    .toEqual(['投掷 TOY DROP', '运输（震箱）Vibration Test', '掷箱（投箱）Carton Drop'])
})

it('links measurements to physical cover rows after reordering and keeps same-named tests on both sides', () => {
  const form = blankApplication('2026-05-03')
  form.description = '做运输测试报告'
  form.testPlan = [[47, 57, 38], [{ id: 65, name: '开合 & 磨损' }, 29]]
  form.items = [57, 29, 38, 65]
  form.safetyOtherText = '包装耐磨'
  form.samples = { E19: '3pcs', K19: '6pcs', K65: '1CTN' }
  form.results = { F19: 'ACC', L19: 'Rej', L65: '参考' }
  const { sheet, appendix } = exported(form)
  const rows = Array.from(sheet.querySelectorAll('row'))
  for (const [label, quantity, count, result, value] of [
    [/安全性.*外观/s, 'E20', '3pcs', 'F20', 'ACC'],
    [/^外观 AESTHETICS$/, 'K20', '6pcs', 'L20', 'Rej'],
    [/开合 & 磨损/, 'K19', '1CTN', 'L19', '参考'],
  ] as const) {
    const selected = rows.filter(row => label.test(row.querySelector('c[r^="M"]')?.textContent ?? ''))
    expect(selected).toHaveLength(1)
    const linked = (column: string, ref: string, cached: string) => {
      const cell = selected[0]!.querySelector('c[r^="' + column + '"]')!
      expect(cell.querySelector('f')?.textContent?.replaceAll('$', '')).toMatch(new RegExp('\\b' + ref + '\\b'))
      expect(cell.querySelector('v')?.textContent).toBe(cached)
    }
    linked('N', quantity, count)
    linked('S', result, value)
  }
  expect(appendix).toContain('包装耐磨')
  expect(appendix).not.toContain('拉力')
})

it('extends the printable appendix beyond the cover without moving the expanded application footer', () => {
  const form = blankApplication('2026-05-03')
  form.description = '做运输报告'
  form.testPlan = [basePlan[0], [...basePlan[1], { id: 65, name: '开合检查' }, { id: 66, name: '磨损检查' }]]
  form.items = form.testPlan.flat().map(testId)
  form.remarks = '本单备注'
  const extended = exported(form)
  const { bytes, sheet, cell } = extended
  const lastTest = 19 + form.items.length
  expect(cell('A48')?.textContent).toBe(form.remarks)
  expect(cell('M' + lastTest)?.textContent).toContain('投箱')
  expect(Number(sheet.querySelector('row[r="50"]')?.getAttribute('ht'))).toBeGreaterThanOrEqual(18)
  expect(sheet.querySelectorAll('c[r^="N"] f')).toHaveLength(form.items.length)
  expectPhotoGrid(extended, lastTest)
  expect(parseApplication(bytes, '加长.xlsx')).toMatchObject({ testPlan: form.testPlan, remarks: form.remarks })
})
