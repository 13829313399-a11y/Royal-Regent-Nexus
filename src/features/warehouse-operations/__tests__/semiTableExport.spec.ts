import { describe, it, expect } from 'vitest'
import { unzipSync, strFromU8 } from 'fflate'
import { semiWorkbook } from '../semiTableExport'
describe('semi filtered workbook', () => {
  it('keeps the same-unit summary on a separate real worksheet', () => {
    const files = unzipSync(
      semiWorkbook(['编码', '数量'], [['00001', { number: '4' }]], '库存', {
        name: '按原单位汇总',
        headers: ['原单位', '实物合计'],
        rows: [['片', { number: '4' }]],
      }),
    )
    expect(strFromU8(files['xl/workbook.xml']!)).toContain('按原单位汇总')
    expect(strFromU8(files['xl/worksheets/sheet2.xml']!)).toContain('<c r="B2"><v>4</v>')
  })

  it('preserves leading zeros and treats untrusted text as text, numeric quantities as numbers', () => {
    const files = unzipSync(
      semiWorkbook(
        ['编码', '数量', '原单'],
        [
          ['00017', { number: '10.5' }, '=1+1'],
          ['00023', { number: '0' }, 'P<&'],
          [null, undefined, '原单后列'],
        ],
        '库存',
      ),
    )
    const sheet = strFromU8(files['xl/worksheets/sheet1.xml']!)
    expect(sheet).toContain('<c r="A2" t="inlineStr"><is><t xml:space="preserve">00017')
    expect(sheet).toContain('<c r="B2"><v>10.5</v>')
    expect(sheet).toContain('<c r="B3"><v>0</v>')
    expect(sheet).toContain('=1+1')
    expect(sheet).not.toContain('<f>')
    expect(sheet).toContain('P&lt;&amp;')
    expect(sheet).toContain('<c r="A4"/><c r="B4"/><c r="C4" t="inlineStr"')
    expect(sheet).not.toContain('undefined')
  })
})
