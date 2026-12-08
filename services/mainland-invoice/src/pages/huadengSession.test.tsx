// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import * as XLSX from 'xlsx'
import App from '../App'
import { HDD_TPLS, hddInvoiceTotal } from '../lib/huadeng.js'

const runtime = vi.hoisted(() => ({ generate: vi.fn(), ledger: vi.fn(), merge: vi.fn() }))
vi.mock('../lib/huadeng.js', async importOriginal => ({
  ...await importOriginal<typeof import('../lib/huadeng.js')>(),
  generateHddFiles: (...args: unknown[]) => runtime.generate(...args),
}))
vi.mock('../lib/hddLedger.js', () => ({
  HDD_LEDGER_TPL_FILE: '/hdd-ledger-tpl.xlsx',
  generateHddLedger: (...args: unknown[]) => runtime.ledger(...args),
}))
vi.mock('../lib/hddPrintOrder.js', () => ({ mergeHddInvoiceFiles: (...args: unknown[]) => runtime.merge(...args) }))

let changed: Record<string, unknown>
let denied: boolean
let clicked: ReturnType<typeof vi.spyOn>
const ledgerOutput = { buffer: new ArrayBuffer(8), invoiceCount: 2, sheets: [{ name: '国际' }], warnings: [] }
function output(parsed: any) {
  return [{ label: 'JAKKS', fileName: '华登_JAKKS发票.xlsx', buffer: new ArrayBuffer(8), sheetCount: parsed.invoices.length,
    invoices: parsed.invoices.map((inv: any) => ({ ...inv, sheetName: inv.invNo, ledgerTotal: hddInvoiceTotal(inv) })) }]
}
function fixture() {
  const wb = XLSX.utils.book_new()
  const date = (month: number) => (Date.UTC(2026, month - 1, 10) - Date.UTC(1899, 11, 30)) / 86400000
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([
    ['客名:Test customer', null, null, '货款', '华登制品国际有限公司'],
    ['发票日期', '发票NO', '合约编号', '货号', '数量', '单价', '项目金额', '应收金额'],
    [date(1), '000123', 'PO-001', '000456', 2, 10, 20, 20],
    [date(2), '000124', 'PO-002', '000457', 3, 10, 30, 30],
  ]), 'JAKKS')
  const buffer = XLSX.write(wb, { type: 'array', bookType: 'xlsx' })
  return { name: 'synthetic-records.xlsx', arrayBuffer: async () => buffer }
}
beforeEach(() => {
  changed = {}; denied = false
  runtime.generate.mockReset().mockImplementation(async parsed => output(parsed))
  runtime.ledger.mockReset().mockResolvedValue(ledgerOutput)
  runtime.merge.mockReset().mockResolvedValue({ buffer: new ArrayBuffer(8), renames: [] })
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.spyOn(window, 'alert').mockImplementation(() => {})
  clicked = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (denied) return new Response('{"detail":"已撤权"}', { status: 403 })
    if (!url.includes('/context?')) return new Response(new ArrayBuffer(8))
    return new Response(JSON.stringify({ factory_id: 'huadeng', user_id: 'user-a', employment_epoch: 1,
      templates: { ...Object.fromEntries(Object.values(HDD_TPLS).map((tpl: any, i) => [tpl.file, `hd-${i}`])), '/hdd-ledger-tpl.xlsx': 'hd-ledger' }, ...changed }))
  }))
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

async function start() {
  window.history.replaceState({}, '', '?factory_id=huadeng')
  render(<App />)
  await screen.findByLabelText('记录文件上传')
  await act(async () => fireEvent.change(screen.getByLabelText('记录文件上传'), { target: { files: [fixture()] } }))
  fireEvent.click(screen.getByRole('button', { name: '解析预览' }))
  await screen.findByRole('button', { name: '生成发票工作簿（2 张）' })
}
async function generate() {
  fireEvent.click(screen.getByRole('button', { name: '生成发票工作簿（2 张）' }))
  await screen.findByText('华登_JAKKS发票.xlsx')
}

describe('HuaDeng online session and input lifecycle', () => {
  it.each(['invoice', 'ledger'])('discards late %s output after an account change', async kind => {
    let finish!: (value: any) => void
    const fn = kind === 'invoice' ? runtime.generate : runtime.ledger
    fn.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await start()
    fireEvent.click(screen.getByRole('button', { name: kind === 'invoice' ? '生成发票工作簿（2 张）' : '生成面单（2 张原票）' }))
    await waitFor(() => expect(fn).toHaveBeenCalledTimes(1))
    changed = { user_id: 'user-b' }
    await act(async () => finish(kind === 'invoice' ? output(fn.mock.calls[0][0]) : ledgerOutput))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('从会计部重新打开'))
    expect(screen.queryByText('华登_JAKKS发票.xlsx')).toBeNull()
    expect(screen.queryByRole('button', { name: '下载华登面单' })).toBeNull()
  })

  it('does not restore output for a previous customer/month selection', async () => {
    let finish!: (value: any) => void
    runtime.generate.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await start()
    fireEvent.click(screen.getByRole('button', { name: '生成发票工作簿（2 张）' }))
    await waitFor(() => expect(runtime.generate).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('checkbox', { name: '2026年2月' }))
    await act(async () => finish(output(runtime.generate.mock.calls[0][0])))
    expect(screen.queryByText('华登_JAKKS发票.xlsx')).toBeNull()
    expect(screen.getByRole('button', { name: '生成发票工作簿（1 张）' })).toBeTruthy()
  })

  it('does not download a late merge after employment changes', async () => {
    let finish!: (value: any) => void
    runtime.merge.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await start(); await generate()
    fireEvent.click(screen.getByRole('button', { name: /勾选合并下载/ }))
    await waitFor(() => expect(runtime.merge).toHaveBeenCalledTimes(1))
    changed = { employment_epoch: 2 }
    await act(async () => finish({ buffer: new ArrayBuffer(8), renames: [] }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('从会计部重新打开'))
    expect(clicked).not.toHaveBeenCalled()
  })

  it.each(['下载', '整包下载（zip）', '下载核对明细'])('rechecks authorization before %s', async label => {
    await start(); await generate()
    denied = true
    fireEvent.click(screen.getByRole('button', { name: label }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('从会计部重新打开'))
    expect(clicked).not.toHaveBeenCalled()
  })
})
