import { describe, expect, it } from 'vitest'
import type { BulkTruckLine } from '@/api/shippingMail'
import { applyNameRemoval, cabinetNameEdit, cabinetNameState, previewNameRemoval, productNameGroups, sourceProductNames, syncProductNames } from '../cabinetProductNames'

describe('删除本单相同文字', () => {
  it('仅删除当前名称中的所有完全匹配片段，允许不同或空货号，保留原名和其他字段', () => {
    const lines = ['Hello Kitty 4款盲盒混装(1L版', '(1L版车(1L版', '车(1l版', '车（1L版', '(1L版', '其他'].map((name, i) =>
      ({ contract: String(i), filingCode: i ? String(i) : '', name, quantity: 3, remark: '(1L版' } as BulkTruckLine))
    lines[1]!.productNames = { zh: '玩具车', en: 'Toy', display: 'custom', custom: lines[1]!.name }
    lines[5]!.productNames = { zh: '其他', en: 'Toy(1L版', display: 'zh' }
    expect(previewNameRemoval(lines, '  ')).toEqual([])
    const changes = previewNameRemoval(lines, '(1L版')
    expect(changes.map(c => c.index)).toEqual([0, 1, 4])
    expect(lines[1]!.name).toBe('(1L版车(1L版')
    applyNameRemoval(lines, changes)
    expect(lines.map(line => line.name)).toEqual(['Hello Kitty 4款盲盒混装', '车', '车(1l版', '车（1L版', '', '其他'])
    expect(lines[1]!.productNames).toEqual({ zh: '玩具车', en: 'Toy', custom: '车', display: 'custom' })
    expect(lines[4]!.productNames?.display).toBe('custom')
    expect(lines[5]!.productNames?.en).toBe('Toy(1L版')
    expect(lines.every(line => line.remark === '(1L版' && line.quantity === 3)).toBe(true)
    expect(previewNameRemoval(lines, '(1L版')).toEqual([])
  })

  it('替换行或异步更新货名后不应用旧预览', () => {
    const lines = ['甲.X', '乙.X'].map(name => ({ name } as BulkTruckLine))
    const changes = previewNameRemoval(lines, '.X')
    lines[1]!.name = '新.X'
    applyNameRemoval(lines, changes)
    expect(lines[0]!.name).toBe('甲.X')
    const preview = previewNameRemoval(lines, '.X')
    lines[1] = { ...lines[1]! }
    applyNameRemoval(lines, preview)
    expect(lines.map(l => l.name)).toEqual(['甲.X', '新.X'])
  })
})

describe('same-code name sync', () => {
  it('rechecks code and identity on confirmation and never propagates an empty name or code', () => {
    const lines = [' A01 ', 'a01', 'A01', 'A01', 'A1', ' ', ''].map((filingCode, i) =>
      ({ filingCode, name: '名称' + i, declareCode: 'A01' } as BulkTruckLine))
    const groups = productNameGroups(lines)
    const group = groups[0]!
    expect(group.map(row => row.index)).toEqual([0, 1, 2, 3])
    expect(groups[5]).toBeUndefined()
    expect(groups[6]).toBeUndefined()
    lines[2]!.filingCode = 'other'
    lines[3] = { ...lines[3]! }
    syncProductNames(lines, 0, [...group, ...groups[4]!])
    expect(lines.map(line => line.name)).toEqual(['名称0', '名称0', '名称2', '名称3', '名称4', '名称5', '名称6'])
    expect(lines[0]!.productNames).toBeUndefined()
    lines[0]!.name = '  '
    syncProductNames(lines, 0, group)
    expect(lines[1]!.name).toBe('名称0')
    syncProductNames(lines, 5, [{ index: 6, line: lines[6]! }])
    expect(lines[6]!.name).toBe('名称6')
  })
})

describe('Casdon product names', () => {
  it('uses separate schedule names without changing which name the source supplied for display', () => {
    const names = sourceProductNames({ product_name: '玩具车', product_name_en: 'Toy car' })
    expect(cabinetNameState('玩具车', names)).toEqual({ zh: '玩具车', en: 'Toy car', display: 'zh' })
    expect(cabinetNameState('Toy car', names).display).toBe('en')
    expect(cabinetNameState('Toy car')).toEqual({ zh: '', en: 'Toy car', display: 'en' })
    expect(sourceProductNames({ product_name_zh: 'Toys', product_name_en: 'Toys' })).toBeUndefined()
  })

  it('reads legacy bilingual names and restores an edited single-language selection from a saved sheet', () => {
    const pair = { zh: 'BFF狗仔(36个装)新包装', en: 'BFF Single Pack CDU Wave 3' }
    for (const raw of [pair.en + '\r\n' + pair.zh, pair.zh + ' / ' + pair.en, pair.zh + '（' + pair.en + '）']) {
      expect(cabinetNameState(raw)).toEqual({ ...pair, display: 'both' })
    }
    const edited = cabinetNameEdit({ ...pair, en: 'BFF Single Pack', display: 'en' })
    const saved = JSON.parse(JSON.stringify(edited))
    const restored = cabinetNameState(saved.description, sourceProductNames(saved))
    expect(restored).toEqual({ ...pair, en: 'BFF Single Pack', display: 'en' })
    expect(cabinetNameEdit({ ...restored, display: 'both' }).description).toBe(pair.zh + ' / BFF Single Pack')
  })

  it.each(['装饰品 (HS 9505.90)', '玩具（22413 Buzz x 3）', '玩具车 (ABC-123)', '纺织品 (Ocean Line)'])(
    'keeps the annotation in %s intact', raw => {
      expect(cabinetNameState(raw, undefined, 'OCEAN LINE')).toEqual({ zh: raw, en: '', display: 'zh' })
    },
  )
})
