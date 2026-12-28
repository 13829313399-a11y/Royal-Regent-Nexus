import { readFileSync, mkdirSync, writeFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import JSZip from 'jszip'
import { buildCustomsWorkbook } from './customsExport'

it.each(['rri', 'rrm', 'legacy'])('顶部不添加柜号封号栏，首份装箱单填写，后续单据同表引用（%s）', async variant => {
  const input = readFileSync(new URL(`../../public/${variant === 'legacy' ? 'template-customs.xlsx' : `template-customs-${variant}.xlsx`}`, import.meta.url))
  const items = [1, 2].map(id => ({ material_id: id, qty: 1, kg: 1, price: 1, currency: 'US$', supplier: 'SYNTHETIC',
    contract_no: `CONTRACT-${id}`, invoice_no: `INVOICE-${id}`, bl_head: 'RRI' }))
  const blob = await buildCustomsWorkbook({ templateBuffer: Uint8Array.from(input).buffer,
    items, materials: new Map(items.map(item => [item.material_id, { id: item.material_id, name_zh: `Synthetic ${item.material_id}`, unit_kg: 'PCE', net_per_pc: 1 }])),
    images: new Map(), productHs: new Map(), form: { customer: variant === 'rrm' ? 'RRM' : 'RRI', containerNo: 'SYNTHETIC-CNTR', blNo: 'SYNTHETIC-SEAL' } })
  const bytes = await blob.arrayBuffer(), book = XLSX.read(bytes, { type: 'array' }), sheet = book.Sheets['装箱单']
  for (const column of 'ABCDEFGHIJK') {
    expect(sheet[`${column}4`]?.v || '').toBe('')
    expect(sheet[`${column}4`]?.f).toBeUndefined()
  }
  expect(Object.values(sheet).some(cell => cell.v === '柜号 / Container' || cell.v === '封号 / Seal No.')).toBe(false)
  expect(sheet.A1.v).toMatch(/Royal Regent|ROYAL REGENT/)
  expect(sheet.A6.v).toContain('PACKING LIST')
  const headers = Object.values(sheet).filter(cell => cell.f === 'IF($D$17="","",$D$17)' || cell.f === 'IF($H$17="","",$H$17)')
  expect(headers).toHaveLength(2)
  expect(sheet.D17).toMatchObject({ v: 'SYNTHETIC-CNTR' }); expect(sheet.D17.f).toBeUndefined()
  expect(sheet.H17).toMatchObject({ v: 'SYNTHETIC-SEAL' }); expect(sheet.H17.f).toBeUndefined()
  expect(Object.keys((await JSZip.loadAsync(bytes)).files).some(path => path.startsWith('xl/externalLinks/'))).toBe(false)
  expect(sheet['!merges']).not.toEqual(expect.arrayContaining([XLSX.utils.decode_range('C4:E4')]))
  expect(Object.values(sheet).some(cell => /\$(?:C|H)\$4(?:\D|$)/.test(cell.f || ''))).toBe(false)
  if (process.env.RR_PACKING_QA_DIR) {
    mkdirSync(process.env.RR_PACKING_QA_DIR, { recursive: true }); writeFileSync(`${process.env.RR_PACKING_QA_DIR}/${variant}.xlsx`, new Uint8Array(bytes))
  }
}, 60000)


it('续页全部引用首份装箱单的柜号封号，复制装箱单后这两个字段仍保持同表引用', async () => {
  const items = Array.from({ length: 17 }, (_, i) => ({ material_id: i + 1, outbound_id: i + 1, qty: 1, kg: 1,
    price: 1, currency: 'US$', supplier: 'SYNTHETIC', contract_no: `STACK-${i}`, invoice_no: `INV-${i}`, bl_head: 'RRI' }))
  const output = await buildCustomsWorkbook({
    templateBuffer: Uint8Array.from(readFileSync(new URL('../../public/template-customs-rri.xlsx', import.meta.url))).buffer,
    items, materials: new Map(items.map(item => [item.material_id, { id: item.material_id, name_zh: `Stack ${item.material_id}`, unit_kg: 'PCE', net_per_pc: 1 }])),
    images: new Map(), productHs: new Map(), form: { customer: 'RRI', containerNo: 'STACK-CNTR', blNo: '' },
  })
  const book = XLSX.read(await output.arrayBuffer(), { type: 'array' }), sheet = book.Sheets['装箱单']
  expect(sheet.D17).toMatchObject({ v: 'STACK-CNTR' }); expect(sheet.H17.v || '').toBe('')
  expect(sheet.D17.f).toBeUndefined(); expect(sheet.H17.f).toBeUndefined()
  expect(Object.values(sheet).filter(c => c.v === '柜号 / Container')).toHaveLength(0)
  expect(Object.values(sheet).filter(c => c.f === 'IF($D$17="","",$D$17)')).toHaveLength(16)
  expect(Object.values(sheet).filter(c => c.f === 'IF($H$17="","",$H$17)')).toHaveLength(16)
  expect(Object.values(sheet).filter(c => c.f === 'IF($H$17="","",$H$17)').every(c => c.v === '')).toBe(true)
  const detached = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(detached, sheet, '装箱单')
  const copied = XLSX.read(XLSX.write(detached, { type: 'array', bookType: 'xlsx' }), { type: 'array' }).Sheets['装箱单']
  for (const [address, cell] of Object.entries(sheet)) {
    if (!['IF($D$17="","",$D$17)', 'IF($H$17="","",$H$17)'].includes(cell.f || '')) continue
    expect(copied[address].f).toBe(cell.f)
    expect(copied[address].f).not.toMatch(/!|\[|file:|xwechat_files/)
  }
}, 60000)
