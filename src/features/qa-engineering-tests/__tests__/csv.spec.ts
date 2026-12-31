import { describe, expect, it } from 'vitest'
import { buildCsv, parseCsv } from '../csv'

describe('QA engineering test CSV helpers', () => {
  it('parses quoted commas, escaped quotes and CRLF rows', () => {
    const rows = parseCsv('名称,货号,备注\r\n"遥控车, 1:16",RC-1,"含 ""防撞"" 结构"\r\n毛绒熊,PL-2,\r\n')
    expect(rows).toEqual([
      ['名称', '货号', '备注'],
      ['遥控车, 1:16', 'RC-1', '含 "防撞" 结构'],
      ['毛绒熊', 'PL-2', ''],
    ])
  })

  it('builds CSV with quoted cells and escaped quotes', () => {
    expect(buildCsv([['名称', '备注'], ['遥控车', '含 "防撞" 结构']])).toBe(
      '"名称","备注"\r\n"遥控车","含 ""防撞"" 结构"',
    )
  })
})
