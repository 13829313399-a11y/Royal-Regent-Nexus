// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { epReportName, reportDownloadSeries, reportName, stageCopyName } from '../ep/reportName'
import { epWorkbookNameError } from '../ep/workbookName'
import { downloadReportWorkbook } from '../ep/localWorkbook'
import { newPaperReport } from '../paper/report'
import { newSaltReport } from '../salt/report'

const sample = { customer: '银辉', sku: '88638', name: '大象', quantity: 2, source: '工程部' }
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('uses the requested titles, one hash, unpadded fill dates and a two-digit starting number', () => {
  expect(reportName('FEP', sample, '2026-05-25')).toBe('银辉#88638大象FEP全面测试报告X2026-5-25-01')
  expect(reportName('transport', { ...sample, name: '宠物猫', sku: '#89275' }, '2026-11-19'))
    .toBe('银辉#89275宠物猫做运输测试报告X2026-11-19-01')
  const salt = newSaltReport('huaxing', { ...sample, sku: '＃81206', name: '大平板' }, '', '', '2026-09-28')
  expect(salt.documentName).toBe('银辉#81206大平板用两种材质（1、不锈铁 2、马口铁）做盐雾测试报告X2026-9-28-01')
  expect(salt.cells.C6).toBe('＃81206')
  const paper = newPaperReport('huaxing', { ...sample, name: '跳舞水宠物', sku: '89090' }, '', '', '2026-11-09')
  expect(paper.documentName).toBe('银辉#89090跳舞水宠物针对水溶模胶纸做老化、跌落测试报告X2026-11-9-01')
  expect(newPaperReport('huaxing', sample, '', '自定名称').documentName).toBe('自定名称')
  expect(newSaltReport('huaxing', sample, '', '自定名称').documentName).toBe('自定名称')
})

it('uses Beijing dates, updates only the target stage and takes current sample fields from the saved workbook', () => {
  vi.useFakeTimers().setSystemTime(new Date('2026-05-24T16:00:00Z'))
  const name = epReportName({ cells: { '1!B6': '大象', '1!E6': '#88638', '1!H6': '银辉' }, checks: {}, photos: {} })
  expect(name).toBe('银辉#88638大象EP全面测试报告X2026-5-25-01')
  vi.setSystemTime(new Date('2026-06-01T16:01:00Z'))
  const fep = stageCopyName(name, 'FEP', sample)
  expect(fep).toBe('银辉#88638大象FEP全面测试报告X2026-5-25-01')
  expect(stageCopyName(fep, 'PP', { ...sample, sku: '0001' })).toBe('银辉#0001大象PP全面测试报告X2026-5-25-01')
  expect(stageCopyName('原外部工作簿', 'PP', sample)).toBe('银辉#88638大象PP全面测试报告X2026-6-2-01')
})

it('sanitizes only the generated filename while keeping the title and date intact', () => {
  const name = reportName('salt', { customer: ' A/B ', sku: ' ＃ #001 ', name: 'A:B?' + '玩具'.repeat(150) }, '2026-01-09')
  expect(epWorkbookNameError(name)).toBe('')
  expect(name.startsWith('A-B#001A-B-')).toBe(true)
  expect(name.endsWith('做盐雾测试报告X2026-1-9-01')).toBe(true)
  expect(reportName('EP', { name: '', customer: '银辉', sku: '' }, '2026-01-09')).toBe('银辉EP全面测试报告X2026-1-9-01')
})

it('does not advance the per-factory browser series until download and keeps other names unchanged', async () => {
  const values = new Map<string, string>()
  const names: string[] = []
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key), setItem: (key: string, val: string) => values.set(key, val) })
  vi.stubGlobal('URL', { createObjectURL: () => 'blob:local', revokeObjectURL: vi.fn() })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function(this: HTMLAnchorElement) { names.push(this.download) })
  const data = new Uint8Array()
  const stem = '银辉#89275宠物猫做运输测试报告X2026-11-19-'
  const original = stem + '01.xlsx'
  const series = reportDownloadSeries(original, 'huaxing')!
  expect(series.next().filename).toBe(original)
  expect(series.next().filename).toBe(original)
  await downloadReportWorkbook(data, original, 'huaxing')
  expect(series.next().filename).toBe(stem + '02.xlsx')
  await downloadReportWorkbook(data, original, 'huaxing')
  await downloadReportWorkbook(data, original, 'huadeng')
  await downloadReportWorkbook(data, '手填.xlsx', 'huaxing')
  expect(names).toEqual([original, stem + '02.xlsx', original, '手填.xlsx'])
})
