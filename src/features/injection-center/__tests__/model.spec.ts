import { describe, expect, it } from 'vitest'
import {
  matchFilter,
  parts,
  quantities,
  sum,
  prefs,
  paperCols,
  type Entry,
  type Shot,
} from '../model'

describe('排单员工作表', () => {
  it('白夜班分开显示追加和更正，切换生产日不混入上一班', () => {
    const day = '2026-11-26'
    const a: Entry = { id: 'x', qty: 200, day, shift: '白班', note: '' }
    const past: Shot = {
      ...a,
      day: '2026-11-25',
      line: 'x',
      stamp: '',
      factory: 'huaxing',
      actor: '登记员',
    }
    const events = quantities([past], day, [a, { ...a, qty: 50 }, { ...a, qty: 40, shift: '夜班' }])
    expect(parts(events.get('x白班'))).toBe('200 + 50')
    expect(sum(events.get('x白班'))).toBe(250)
    expect(sum(events.get('x夜班'))).toBe(40)
    expect(parts([200, 50, -20])).toBe('200 + 50 − 20')
  })
  it('按实际数值筛选，空白不充当零', () => {
    const check = { field: 'left', op: '小于', value: '500' }
    expect(matchFilter(5000, check)).toBe(false)
    expect(matchFilter(90, check)).toBe(true)
    expect(matchFilter(null, check)).toBe(false)
    expect(matchFilter(0, check)).toBe(true)
    expect(matchFilter('ABS KF', { field: 'material', op: '包含', value: 'abs' })).toBe(true)
  })
  it('纸质登记留白，编辑视图互不污染', () => {
    expect(paperCols).toEqual(expect.arrayContaining(['handDay', 'handNight', 'sign']))
    expect(paperCols).not.toContain('price')
    const first = prefs(true)
    first.fields.splice(0)
    expect(prefs(true).fields).toContain('day')
    expect(prefs(true).fields).not.toContain('night')
    expect(prefs(false).fields).toEqual([
      'machine',
      'mold',
      'bill',
      'color',
      'done',
      'left',
      'end',
      'due',
      'status',
    ])
  })
})
