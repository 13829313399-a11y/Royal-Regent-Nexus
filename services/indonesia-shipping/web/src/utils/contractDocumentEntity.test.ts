import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import { buildCustomsWorkbook, contractDocumentEntity, isIndonesiaDocument } from './customsExport'

it.each([
  ['RPIRRI261022', 'industry'], [' RWCRRM260277 ', 'global'],
  ['YN260053', 'indonesia'], ['ry260053', 'indonesia'], ['', undefined], ['OTHER-001', undefined],
])('按合同号 %s 判断单据主体', (number, entity) => expect(contractDocumentEntity(number)).toBe(entity))

it('没有合同号时可用发票号识别；已有合同号时不被发票号覆盖', () => {
  expect(isIndonesiaDocument({ invoice_no: 'RYI260053' })).toBe(true)
  expect(isIndonesiaDocument({ contract_no: 'RPIRRI261022', invoice_no: 'RYI260053' })).toBe(false)
  expect(isIndonesiaDocument({ contract_no: 'OTHER-001', invoice_no: 'YNA260053' })).toBe(false)
})

it.each(['RRI', 'RRM'])('合同与发票按号段分组，不受提单抬头文字影响（%s）', async customer => {
  const buffer = (name: string) => Uint8Array.from(readFileSync(new URL(`../../public/${name}`, import.meta.url))).buffer
  const items = [
    { material_id: 1, contract_no: customer === 'RRI' ? 'RPIRRI261022' : 'RWCRRM260277', invoice_no: 'PRIMARY-INVOICE', bl_head: '东莞市雅洛轩进出口贸易有限公司' },
    { material_id: 2, contract_no: customer === 'RRI' ? 'YN260053' : 'RY260053', invoice_no: 'INDONESIA-INVOICE', bl_head: '华登製品實業有限公司 RRI RRM' },
  ].map(item => ({ ...item, qty: 1, kg: 1, price: 2, currency: 'US$' }))
  const blob = await buildCustomsWorkbook({ templateBuffer: buffer(`template-customs-${customer.toLowerCase()}.xlsx`),
    indonesiaTemplateBuffer: buffer('template-customs.xlsx'), items,
    materials: new Map(items.map(item => [item.material_id, { id: item.material_id, name_zh: `Synthetic ${item.material_id}`, unit_kg: 'PCE', net_per_pc: 1 }])),
    images: new Map(), productHs: new Map(), form: { customer, containerNo: 'ENTITY-SYN' } })
  const book = XLSX.read(await blob.arrayBuffer(), { type: 'array' })
  const serials = (name: string) => Object.entries(book.Sheets[name]).filter(([address, cell]) => /^A\d+$/.test(address) && typeof cell.v === 'number').map(([, cell]) => cell.v)
  expect(serials(customer === 'RRI' ? '实业合同' : '全球合同')).toEqual([1])
  expect(serials(customer === 'RRI' ? '实业发票' : '全球发票')).toEqual([1])
  expect(serials('印尼合同')).toEqual([2]); expect(serials('印尼发票')).toEqual([2])
  expect(book.Sheets['ENTITY-SYN'].V4.v).toBe(items[0].contract_no)
  expect(book.Sheets['ENTITY-SYN'].V5.v).toBe(items[1].contract_no)
}, 60000)

it.each([['RPIRRI261022', 'RRM', '实业'], ['RWCRRM260277', 'RRI', '全球']])('主体不符时阻止将 %s 套进 %s 模板', async (contract, customer, label) => {
  await expect(buildCustomsWorkbook({ templateBuffer: new ArrayBuffer(0), items: [{ contract_no: contract }],
    materials: new Map(), productHs: new Map(), images: new Map(), form: { customer } })).rejects.toThrow(`属于${label}`)
})
