// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import * as XLSX from 'xlsx'
import FactoryHxg from './FactoryHxg'
import { invalidateSession, startSession } from '../lib/session.js'

const runtime = vi.hoisted(() => ({ generate: vi.fn() }))
const parsed = () => ({ invoices: [{ customer: 'buzz', variant: 'buzz', ym: '2026-09', invNo: 'TEST-INV' }], warnings: [],
  summary: { customers: { buzz: { count: 1, variants: { buzz: 1 }, months: { '2026-09': 1 } } } } })
vi.mock('../lib/huaxing.js', async importOriginal => {
  const engine = await importOriginal<Record<string, unknown>>()
  return { ...engine, parseHxgFeed: () => parsed(), mergeHxgParsed: () => parsed(),
    generateHxgFiles: (...args: unknown[]) => runtime.generate(...args) }
})
let identity: Record<string, unknown>
let finish: (files: unknown[]) => void
const output = [{ label: 'buzz', fileName: 'TEST-OUTPUT.xlsx', buffer: new ArrayBuffer(8), sheetCount: 1, invoices: [] }]
beforeEach(async () => {
  identity = {}
  runtime.generate.mockReset().mockImplementation(() => new Promise(resolve => { finish = resolve }))
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (!url.includes('/context?')) return new Response(new ArrayBuffer(8))
    return new Response(JSON.stringify({ factory_id: 'huaxing', user_id: 'TEST-USER', employment_epoch: 1,
      templates: { '/hx-tpl/华兴-buzz.xlsx': 'hx-buzz', '/hx-tpl/华兴-套打.xlsx': 'hx-preprinted' }, ...identity }))
  }))
  await startSession('huaxing')
})
afterEach(() => { cleanup(); invalidateSession(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

function file(name = 'BUZZ.xlsx') {
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([['synthetic']]), '出货发票')
  const buffer = XLSX.write(wb, { bookType: 'xlsx', type: 'array' })
  const input = new File([buffer], name)
  input.arrayBuffer = async () => buffer
  return input
}
async function upload(input = file()) {
  await act(async () => fireEvent.change(screen.getByLabelText('记录文件上传'), { target: { files: [input] } }))
}
async function begin() {
  render(<FactoryHxg />)
  await upload()
  fireEvent.click(screen.getByRole('button', { name: '解析预览' }))
  fireEvent.click(screen.getByRole('button', { name: /生成发票工作簿/ }))
  await waitFor(() => expect(runtime.generate).toHaveBeenCalledTimes(1))
}

describe('HuaXing authorized asynchronous generation', () => {
  it('uses automatic per-customer print mode and publishes only while the originating identity remains valid', async () => {
    await begin()
    expect(runtime.generate.mock.calls[0][2].noHead).toBe('auto')
    await act(async () => finish(output))
    expect(screen.getByText('TEST-OUTPUT.xlsx')).toBeTruthy()
  })
  it.each([{ user_id: 'OTHER-USER' }, { employment_epoch: 2 }])('does not publish a late result after identity changes: %j', async changed => {
    await begin()
    identity = changed
    await act(async () => finish(output))
    expect(screen.queryByText('TEST-OUTPUT.xlsx')).toBeNull()
    expect(screen.getByText(/账号或任职身份已变化/)).toBeTruthy()
  })
  it('discards generation when the source changes before it finishes', async () => {
    await begin()
    await upload(file('BUZZ-new.xlsx'))
    await act(async () => finish(output))
    expect(screen.queryByText('TEST-OUTPUT.xlsx')).toBeNull()
    expect(screen.getByText('BUZZ-new.xlsx')).toBeTruthy()
  })
  it('discards generation when a selected month changes before it finishes', async () => {
    await begin()
    fireEvent.click(screen.getByRole('checkbox', { name: '2026年9月' }))
    await act(async () => finish(output))
    expect(screen.queryByText('TEST-OUTPUT.xlsx')).toBeNull()
  })
  it('does not let a slower earlier upload replace the latest source', async () => {
    render(<FactoryHxg />)
    const slow = file('BUZZ-old.xlsx')
    let release: (value: ArrayBuffer) => void
    const buffer = await slow.arrayBuffer()
    slow.arrayBuffer = () => new Promise(resolve => { release = resolve })
    fireEvent.change(screen.getByLabelText('记录文件上传'), { target: { files: [slow] } })
    await upload(file('BUZZ-new.xlsx'))
    await act(async () => release(buffer))
    expect(screen.queryByText('BUZZ-old.xlsx')).toBeNull()
    expect(screen.getByText('BUZZ-new.xlsx')).toBeTruthy()
  })
})
