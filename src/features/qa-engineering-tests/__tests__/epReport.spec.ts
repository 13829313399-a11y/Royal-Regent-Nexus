// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { strFromU8, unzipSync } from 'fflate'
import { describe, expect, it, vi } from 'vitest'
import { emptyReport, epLayout, exportEpReport, newEpReport, setReportCell, toggleControl } from '../ep/report'
import type { EpFormat } from '../types'

const folder = resolve('src/features/qa-engineering-tests/ep')
const assets = {
  template: unzipSync(readFileSync(resolve(folder, 'silverlit-ep.xlsx'))),
  variants: unzipSync(readFileSync(resolve(folder, 'checkbox-variants.zip'))),
}

function xml(part: Uint8Array) {
  return new DOMParser().parseFromString(strFromU8(part), 'application/xml')
}

function expectEmptyProductPictureArea(format: EpFormat, parts: ReturnType<typeof unzipSync>) {
  const appendix = epLayout(format).sheets[1]!
  expect(appendix.photos.some(photo => photo.label === '产品照片')).toBe(false)
  expect(appendix.cells.find(cell => cell.ref === 'I14')?.text).toBe('产品图')
  const drawing = xml(parts['xl/drawings/drawing2.xml']!)
  for (const anchor of Array.from(drawing.documentElement.children)) {
    const start = anchor.getElementsByTagNameNS('*', 'from')[0]!
    expect(Number(start.getElementsByTagNameNS('*', 'row')[0]!.textContent)).toBeGreaterThan(13)
  }
}

function expectRightForcePicture(format: EpFormat, parts: ReturnType<typeof unzipSync>) {
  const pictures = epLayout(format).sheets[2]!.photos
  expect(pictures.map(p => p.label)).toEqual(['受力图二'])
  const drawing = xml(parts['xl/drawings/drawing3.xml']!)
  const anchors = drawing.getElementsByTagNameNS('*', 'twoCellAnchor')
  expect(anchors).toHaveLength(1)
  expect(anchors[0]!.getElementsByTagNameNS('*', 'from')[0]!.firstElementChild?.textContent).toBe('6')
  const relations = xml(parts['xl/drawings/_rels/drawing3.xml.rels']!).documentElement.children
  expect(relations).toHaveLength(1)
  expect(relations[0]!.getAttribute('Target')).toBe(pictures[0]!.media.replace('xl/', '../'))
}

describe('Silverlit EP workbook', () => {
  it('generates format 02 with its own test rows, units, sign-off and native controls', () => {
    const report = newEpReport('huaxing', '02')
    const assets02 = {
      template: unzipSync(readFileSync(resolve(folder, '02/02.xlsx'))),
      variants: unzipSync(readFileSync(resolve(folder, '02/checkbox-variants.zip'))),
    }
    toggleControl(report, 48)
    setReportCell(report, '1!B6', '新样品')
    setReportCell(report, '1!K8', '业务送测')
    const result = unzipSync(exportEpReport(report, assets02))
    expectRightForcePicture('02', result)
    expectEmptyProductPictureArea('02', result)
    const appendix = xml(result['xl/worksheets/sheet2.xml']!)
    const value = (ref: string) => appendix.querySelector(`c[r="${ref}"]`)?.textContent
    expect(value('C15')).toBe('')
    expect(value('D15')).toBe('')
    expect(value('I19')).toBe('')
    expect(value('G19')).toBe('0')
    expect(value('K19')).toBe('参考')
    const modes = Array.from(appendix.querySelectorAll('c is t'), cell => cell.textContent)
      .filter(text => text?.startsWith('玩法模式'))
    expect(modes).toEqual(['玩法模式1', '玩法模式2', '玩法模式3', '玩法模式4', '玩法模式5'])
    expect(value('A32')).toBe('4.6 脚垫固定')
    expect(value('K53')).toBe('参考')
    expect(value('G59')).toBe('何洪铭')
    const styles = xml(result['xl/styles.xml']!)
    for (const [ref, number, unit] of [['E15', '6', 'PCS'], ['E39', '2', 'CTN'], ['E40', '2', 'CTN']]) {
      const cell = appendix.querySelector(`c[r="${ref}"]`)!
      expect(cell.querySelector('v')?.textContent).toBe(number)
      const style = styles.querySelector('cellXfs')!.children[Number(cell.getAttribute('s'))]!
      expect(styles.querySelector(`numFmt[numFmtId="${style.getAttribute('numFmtId')}"]`)?.getAttribute('formatCode')).toBe(`0"${unit}"`)
    }
    expect(xml(result['xl/jdecontrols/jdecontrol48.xml']!).querySelector('value')?.textContent).toBe('true')
    expect(xml(result['xl/worksheets/sheet3.xml']!).querySelector('c[r="K2"] v')?.textContent).toBe('新样品')
    expect(xml(result['xl/worksheets/sheet1.xml']!).querySelector('c[r="K8"] t')?.textContent).toBe('业务送测')
    expect(strFromU8(result['xl/sharedStrings.xml']!)).not.toMatch(/81282|章应国|待结果|配对指示灯/)
    expect(strFromU8(result['xl/drawings/drawing3.xml']!)).not.toContain('all buttons')
    const legacy = { ...report, appendixVersion: undefined, cells: { '2!I32': '旧玩法6', '2!I37': '脚垫实测', '2!G64': '原审核人' } }
    const previous = xml(unzipSync(exportEpReport(legacy, assets02))['xl/worksheets/sheet2.xml']!)
    expect(previous.querySelector('c[r="I32"] t')?.textContent).toBe('脚垫实测')
    expect(previous.querySelector('c[r="G59"] t')?.textContent).toBe('原审核人')
  })
  it('writes the names and fixed Shanghai creation date to all three signature blocks', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      vi.setSystemTime(new Date('2026-12-01T15:59:59Z'))
      const report = newEpReport()
      vi.setSystemTime(new Date('2026-12-01T16:00:00Z'))
      expect(newEpReport().cells['1!J41']).toBe('2026-12-02')
      const parts = unzipSync(exportEpReport(report, assets))
      const serial = String(Date.UTC(2026, 11, 1) / 86400000 + 25569)
      const blocks = [
        { sheet: 1, author: 'B41', reviewer: 'F41', dates: ['J41'] },
        { sheet: 2, author: 'B54', reviewer: 'G54', dates: ['J54'] },
        { sheet: 3, author: 'B36', reviewer: 'J36', dates: ['F36', 'M36'] },
      ]
      for (const { sheet, author, reviewer, dates } of blocks) {
        const doc = xml(parts[`xl/worksheets/sheet${sheet}.xml`]!)
        expect(doc.querySelector(`c[r="${author}"] t`)?.textContent).toBe('张海鸿')
        expect(doc.querySelector(`c[r="${reviewer}"] t`)?.textContent).toBe('何洪铭')
        for (const ref of dates) {
          const cell = doc.querySelector(`c[r="${ref}"]`)
          expect(cell?.querySelector('v')?.textContent).toBe(serial)
          expect(cell?.querySelector('f')).toBeNull()
        }
      }
      expect(report.cells['1!B8']).toBeUndefined()
    } finally {
      vi.useRealTimers()
    }
  })

  it('prefills only the appendix test lines in a new workbook and exports manual overrides', () => {
    const report = newEpReport()
    const inspections = [22, 24, 26, 28, 29, 30, 31, 32, 33, 34, 36, 37, 38, 39, 40, 41, 43, 44]
    const measured = new Set([15, 16, 17, 18, 19, 20, ...inspections, 46])
    const result = unzipSync(exportEpReport(report, assets))
    const appendix = xml(result['xl/worksheets/sheet2.xml']!)
    const styles = xml(result['xl/styles.xml']!)
    const formats = styles.querySelector('cellXfs')!.children
    const sampleSizes = new Map([
      [15, 1], [16, 1], [17, 1], [18, 1], [19, 1], [20, 1], [22, 12], [24, 12],
      [26, 2], [28, 2], [29, 2], [30, 2], [31, 2], [32, 2], [33, 2],
      [36, 2], [37, 1], [38, 1], [39, 4], [40, 1], [41, 1], [43, 2], [44, 2], [46, 1],
    ])
    for (let row = 6; row <= 50; row++) {
      const sample = appendix.querySelector(`c[r="E${row}"]`)!
      const size = sampleSizes.get(row)
      expect(sample.textContent).toBe(size?.toString() ?? '')
      if (size !== undefined) expect(sample.querySelector('v')?.textContent).toBe(String(size))
      const formatId = formats[Number(sample.getAttribute('s'))]!.getAttribute('numFmtId')
      expect(styles.querySelector(`numFmt[numFmtId="${formatId}"]`)?.getAttribute('formatCode')).toBe('0"PCS"')
      for (const column of ['F', 'G', 'H']) {
        const cell = appendix.querySelector(`c[r="${column}${row}"]`)
        if (measured.has(row)) expect(cell?.querySelector('v')?.textContent).toBe('0')
        else expect(cell?.textContent ?? '').toBe('')
      }
      const verdict = appendix.querySelector(`c[r="K${row}"]`)?.textContent ?? ''
      const expected = row === 15 || row === 46 ? '参考' : inspections.includes(row) ? 'ACC' : ''
      expect(verdict).toBe(expected)
    }
    expect(appendix.querySelector('mergeCell[ref="K15:K20"]')).not.toBeNull()
    setReportCell(report, '2!G34', '2')
    setReportCell(report, '2!K34', 'REJ')
    setReportCell(report, '2!F44', '')
    setReportCell(report, '2!E34', '7')
    setReportCell(report, '2!E22', '')
    const edited = xml(unzipSync(exportEpReport(report, assets))['xl/worksheets/sheet2.xml']!)
    expect(edited.querySelector('c[r="G34"] v')?.textContent).toBe('2')
    expect(edited.querySelector('c[r="K34"] t')?.textContent).toBe('REJ')
    expect(edited.querySelector('c[r="F44"]')?.textContent).toBe('')
    expect(edited.querySelector('c[r="E34"] v')?.textContent).toBe('7')
    expect(edited.querySelector('c[r="E22"]')?.textContent).toBe('')
  })

  it('leaves the issuing company blank outside Huaxing and links the entered title across the workbook', () => {
    const report = emptyReport('huadeng')
    expect(report.cells['1!A1']).toBe('')
    setReportCell(report, '2!A1', '测试单位\nExample issuer')
    expect(report.cells['1!A1']).toBe('测试单位\nExample issuer')
    expect(report.cells['3!A1']).toBe('测试单位')
  })
  it('exports typed entries, linked product fields, pictures and both checkbox representations into a fresh template', () => {
    const report = emptyReport()
    setReportCell(report, '1!E6', '0012')
    setReportCell(report, '1!B8', '2026-05-15')
    setReportCell(report, '1!K8', '客诉复测')
    setReportCell(report, '2!F15', '0')
    setReportCell(report, '2!I15', '=literal & <sample>')
    setReportCell(report, '2!C37', '填写本次测试方法')
    setReportCell(report, '3!A33', '填写本次受力要求')
    toggleControl(report, 8)
    const photo = assets.template['xl/media/image1.png']!
    report.photos['xl/media/image54.png'] = 'data:image/png;base64,' + Buffer.from(photo).toString('base64')
    const result = unzipSync(exportEpReport(report, assets))
    const doc = (index: number) => xml(result[`xl/worksheets/sheet${index}.xml`]!)
    for (const sheet of [1, 2, 3])
      expect(doc(sheet).querySelector('sheetView')?.getAttribute('zoomScale')).toBe('100')
    expect(doc(1).querySelector('c[r="E6"] t')?.textContent).toBe('0012')
    expect(doc(3).querySelector('c[r="K1"] v')?.textContent).toBe('0012')
    expect(doc(3).querySelector('c[r="K1"] f')?.textContent).toContain("'首页'!E6")
    expect(doc(1).querySelector('c[r="B8"] v')?.textContent).toBe('46157')
    expect(doc(1).querySelector('c[r="K8"] t')?.textContent).toBe('客诉复测')
    expect(doc(2).querySelector('c[r="F15"] v')?.textContent).toBe('0')
    expect(doc(2).querySelector('c[r="I15"] t')?.textContent).toBe('=literal & <sample>')
    expect(doc(2).querySelector('c[r="C37"] t')?.textContent).toBe('填写本次测试方法')
    expect(doc(3).querySelector('c[r="A33"] t')?.textContent).toBe('拉力：填写本次受力要求 （PP前 lbs）')
    expect(xml(result['xl/jdecontrols/jdecontrol8.xml']!).querySelector('value')?.textContent).toBe('true')
    expect(result['xl/media/image8.png']).toEqual(assets.variants['xl/media/image8.png'])
    expectRightForcePicture('01', result)
    expectEmptyProductPictureArea('01', result)
    expect(result['xl/media/image54.png']).toEqual(photo)
    expect(result['xl/styles.xml']).toEqual(assets.template['xl/styles.xml'])
    const blank = unzipSync(exportEpReport(emptyReport(), assets))
    expect(xml(blank['xl/worksheets/sheet1.xml']!).querySelector('c[r="E6"] t')).toBeNull()
    expect(xml(blank['xl/worksheets/sheet2.xml']!).querySelector('c[r="C37"]')?.children.length).toBe(0)
    const force = xml(blank['xl/worksheets/sheet3.xml']!)
    for (const [ref, name] of Object.entries({
      A33: '拉力', E33: '扭力', H33: '拉力', K33: '扭力',
      A34: '压力', E34: '跌落', H34: '压力', K34: '跌落',
    })) {
      const line = force.querySelector(`c[r="${ref}"] is`)?.textContent
      expect(line).toMatch(new RegExp('^' + name + '：.*（PP前 lbs）$'))
      expect(line).not.toMatch(/\d/)
    }
    expect(blank['xl/media/image8.png']).toEqual(assets.template['xl/media/image8.png'])
  })

  it('rejects fractional and negative defect counts without treating a blank as a measured zero', () => {
    for (const value of ['-1', '1.5']) {
      const report = emptyReport()
      setReportCell(report, '2!F15', value)
      expect(() => exportEpReport(report, assets)).toThrow('缺陷数量')
    }
    const result = unzipSync(exportEpReport(emptyReport(), assets))
    expect(xml(result['xl/worksheets/sheet2.xml']!).querySelector('c[r="F15"] v')).toBeNull()
  })
})
