import { expect, it } from 'vitest'
import { invalidCartonBoxSpecification, normalizeCartonDimensionPaste, normalizeCartonOrderSpecification } from '../cartonDimensionPaste'

it('formats new three-dimensional order specifications and keeps existing special-paper notation', () => {
  for (const input of ['25 20 15', '25*20*15', '25×20×15', '２５ ｘ ２０ Ｘ １５', '25＊20＊15']) {
    expect(normalizeCartonOrderSpecification(input)).toBe('25*20*15')
    expect(invalidCartonBoxSpecification('外箱', input)).toBe(false)
  }
  expect(normalizeCartonOrderSpecification('25 20 15 inch')).toBe('25*20*15 inch')
  for (const input of ['', '25*20', '25*20*', '25*20*0', '25*-20*15', '25cm*20*15', '25**20*15']) {
    expect(invalidCartonBoxSpecification('纸板箱', input)).toBe(true)
  }
  for (const input of ['25 × 20', '(6.25+6+6.5+5.625)*6']) {
    expect(normalizeCartonOrderSpecification(input)).toBe(input)
    expect(invalidCartonBoxSpecification('压线卡', input)).toBe(false)
  }
  expect(invalidCartonBoxSpecification('外箱', '', true)).toBe(false)
})

it.each([
  ['30\t20\t15\r\n', '30*20*15'],
  ['30\n20\n15', '30*20*15'],
  ['30.5 20.25 15', '30.5*20.25*15'],
  ['30 20', '30*20'],
  ['30 20 0', '30*20*0'],
  [' ３０　２０　１５ ', '30*20*15'],
])('normalizes only a pasted dimension pair/triple: %s', (value, expected) => {
  expect(normalizeCartonDimensionPaste(value)).toBe(expected)
})

it.each(['', '302015', '30*20*15', '30×20×15', '30 x 20 x 15', '30 20 15 cm', '长30 宽20 高15', '30 20 15\n40 30 20', '30 -20 15', 'A33 30 20', '30,5 20 15'])('leaves existing separators, descriptions and ambiguous pastes untouched: %s', value => {
  expect(normalizeCartonDimensionPaste(value)).toBeNull()
})
