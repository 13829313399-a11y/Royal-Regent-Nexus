// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { applicationSnapshot, blankApplication, hasTransportDetails, isApplication, testRows } from '../applications/application'
import { applicationRecords } from '../applications/applicationRecords'
import { editTransport, setTransportColor } from '../applications/transportEdits'
import { transportLayout } from '../applications/transportLayout'

const blue = '#0000FF'
const red = '#e60000'
function report() {
  const form = blankApplication('2026-12-31')
  form.description = '做运输报告'
  form.items = [31]
  return form
}

it('keeps font-only edits across saves without copying linked sample and result values into the report', async ({ onTestFinished }) => {
  const entries = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    get length() { return entries.size },
    key: (i: number) => Array.from(entries.keys())[i] ?? null,
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => entries.set(key, value),
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  const form = report()
  const item = testRows().flat().find(row => row.id === 31)!
  form.samples[item.sample] = '5pcs'
  form.results[item.result] = 'Rej'
  const records = applicationRecords({ factoryId: 'huaxing', userId: 'transport-font' })
  const original = await records.save(form)
  for (const column of ['M', 'N', 'S'] as const) setTransportColor(form, 'test:31', column, 0, blue)
  const saved = await records.save(form, original)
  expect(saved.form.transport?.['test:31']).toEqual({ colors: { M: [blue], N: [blue], S: [blue] } })
  expect(hasTransportDetails(form, 31)).toBe(false)
  const reopened = records.list().records.find(r => r.id === saved.id)!.form
  const line = transportLayout(reopened).tests.find(row => row.key === 'test:31')!
  expect(line.colors).toEqual([[blue], [blue], [], [], [], [], [blue]])
  expect(line.values[1]).toBe('5pcs')
  expect(line.values[6]).toBe('Rej')
  for (const column of ['M', 'N', 'S'] as const) setTransportColor(form, 'test:31', column, 0)
  expect(form.transport).toBeUndefined()
  expect(saved.form.transport?.['test:31']?.colors?.M).toEqual([blue])
  expect(applicationSnapshot({ ...reopened, items: [] }).transport).toBeUndefined()
  expect(applicationSnapshot({ ...reopened, description: '' }).transport).toBeUndefined()
})

it('follows each split cell through insertions, merges and reset, preserving adjacent text', () => {
  const form = report()
  form.transport = { check: { R: '外箱完整' } }
  setTransportColor(form, 'check', 'R', 0, red)
  expect(editTransport(form, 'check', 5, 'split')).toBe('')
  setTransportColor(form, 'check', 'R', 1, blue)
  const saved = applicationSnapshot(form)
  expect(editTransport(form, 'check', 5, 'split')).toBe('')
  expect(form.transport.check!.colors?.R).toEqual([red, null, blue])
  expect(saved.transport?.check?.colors?.R).toEqual([red, blue])
  expect(isApplication(form)).toBe(true)
  expect(editTransport(form, 'check', 5, 'left', 1)).toBe('')
  expect(form.transport.check!.colors?.R).toEqual([red, blue])
  expect(editTransport(form, 'check', 5, 'right')).toBe('')
  expect(form.transport.check!.colors?.R).toEqual([red])
  setTransportColor(form, 'check', 'R', 0)
  expect(form.transport.check).toEqual({ R: '外箱完整' })
})

it('keeps colors with a merged source row and clears a deleted row before its key is reused', () => {
  const form = report()
  setTransportColor(form, 'check', 'M', 0, blue)
  expect(editTransport(form, 'check', 0, 'up')).toBe('')
  const layout = transportLayout(form)
  expect(layout.tests[layout.merges[0]!.sourceRow!]!.colors[0]).toEqual([blue])
  expect(editTransport(form, 'extra:1', 0, 'split')).toBe('')
  setTransportColor(form, 'extra:1', 'M', 0, red)
  expect(editTransport(form, 'extra:1', 0, 'delete')).toBe('')
  expect(editTransport(form, 'check', 0, 'above')).toBe('')
  expect(transportLayout(form).tests[0]!.colors[0]).toEqual([])
  expect(form.transport).toEqual({ check: { colors: { M: [blue] } } })
})

it('rejects invalid colors and colors for columns or parts outside the report', () => {
  const form = report()
  for (const colors of [null, [], { T: [red] }, { R: [null] }, { M: [red, blue] }, { N: 'red' },
    { S: ['#fff'] }, { R: ['#11223344'] }, { N: ['red!important'] }, { M: [0] }]) {
    expect(isApplication({ ...form, transport: { check: { colors } } })).toBe(false)
  }
  setTransportColor(form, 'check', 'M', 0, 'var(--invalid)')
  setTransportColor(form, 'check', 'R', 1, blue)
  expect(form.transport).toBeUndefined()
})
