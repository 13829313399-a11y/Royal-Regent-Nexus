import { describe, expect, it } from 'vitest'
import {
  addDays,
  buildTestItems,
  computeEngineeringTestStats,
  createEngineeringTest,
  filterEngineeringTests,
  itemsVerdict,
  nextReportNo,
  recordVerdict,
  shanghaiToday,
  withMeasuredValue,
  withVisualResult,
} from '../catalog'
import { createDemoEngineeringTests } from '../demoData'
import type { QaEngineeringTest, QaTestItem } from '../types'

const TODAY = '2026-11-30'

function tensileValue(value: number | null): QaTestItem {
  const item = buildTestItems('tensile', 't')[0]!
  return withMeasuredValue(item, value)
}

function visual(result: 'pass' | 'fail' | null): QaTestItem {
  return withVisualResult(buildTestItems('drop', 't')[0]!, result)
}

function demoRecord(overrides: Partial<QaEngineeringTest> = {}): QaEngineeringTest {
  const demo = createDemoEngineeringTests(TODAY)[0]!
  return { ...demo, ...overrides }
}

describe('QA engineering test measurements', () => {
  it('derives numeric results from the standard limit and keeps unknown values pending', () => {
    expect(tensileValue(89.9).result).toBe('fail')
    expect(tensileValue(90).result).toBe('pass')
    expect(tensileValue(95.4).result).toBe('pass')
    expect(tensileValue(null).result).toBeNull()
    expect(tensileValue(Number.NaN).result).toBeNull()

    const aging = withMeasuredValue(buildTestItems('aging', 'a')[0]!, 3.1)
    expect(aging.result).toBe('fail')
    expect(withMeasuredValue(aging, 3).result).toBe('pass')
  })

  it('keeps visual items as explicit human decisions and does not invent a pass', () => {
    expect(visual(null).result).toBeNull()
    expect(visual('pass').result).toBe('pass')
    expect(visual('fail').result).toBe('fail')
    expect(visual('pass').value).toBeNull()
  })

  it('only returns a verdict when every item has a result', () => {
    const record = demoRecord()
    expect(recordVerdict(record)).toBeNull()
    const partial = { ...record, items: record.items.map((item, index) => index === 0 ? withVisualResult(item, 'pass') : item) }
    expect(recordVerdict(partial)).toBeNull()
    const allPass = { ...record, items: record.items.map(item => withVisualResult(item, 'pass')) }
    expect(itemsVerdict(allPass.items)).toBe('pass')
    expect(recordVerdict(allPass)).toBe('pass')
    const withFail = { ...allPass, items: allPass.items.map((item, index) => index === 1 ? withVisualResult(item, 'fail') : item) }
    expect(recordVerdict(withFail)).toBe('fail')
  })
})

describe('QA engineering test catalog stats', () => {
  const records = createDemoEngineeringTests(TODAY)
  const stats = computeEngineeringTestStats(records, TODAY)

  it('counts workflow load and overdue work from the same scoped records', () => {
    expect(records).toHaveLength(27)
    expect(stats.inProgress).toBe(11)
    expect(stats.awaitingReview).toBe(5)
    expect(stats.overdue).toBe(4)
    expect(stats.archived).toBe(10)
    expect(stats.disabled).toBe(1)
    expect(stats.completedThisMonth).toBe(8)
    expect(stats.passRate).toBe(70)
    expect(stats.typeMix.reduce((sum, item) => sum + item.count, 0)).toBe(26)
    expect(stats.stageMix.reduce((sum, item) => sum + item.count, 0)).toBe(26)
    expect(stats.typeMix.find(item => item.type === 'drop')?.count).toBe(6)
  })

  it('filters by factory, status, type and free text without leaking other factories', () => {
    expect(filterEngineeringTests(records, { status: 'all', type: 'all', query: '' }, 'huakang-a')).toHaveLength(8)
    expect(filterEngineeringTests(records, { status: 'all', type: 'all', query: '' }, 'group')).toHaveLength(27)
    expect(filterEngineeringTests(records, { status: 'review', type: 'all', query: '' }, 'group')).toHaveLength(5)
    expect(filterEngineeringTests(records, { status: 'disabled', type: 'all', query: '' }, 'group')).toHaveLength(1)
    expect(filterEngineeringTests(records, { status: 'all', type: 'all', year: '2025', query: '' }, 'group')).toHaveLength(2)
    expect(filterEngineeringTests(records, { status: 'all', type: 'all', year: '2025', query: '' }, 'huakang-a')).toHaveLength(1)
    expect(filterEngineeringTests(records, { status: 'all', type: 'all', query: 'RC-1168' }, 'group')).toHaveLength(2)
    expect(filterEngineeringTests(records, { status: 'all', type: 'tensile', query: '' }, 'huakang-a')).toHaveLength(1)
    expect(filterEngineeringTests(records, { status: 'archived', type: 'all', query: '' }, 'huakang-c')).toHaveLength(1)
  })

  it('puts urgent and earlier due work first, archived work last', () => {
    const scoped = filterEngineeringTests(records, { status: 'all', type: 'all', query: '' }, 'huakang-a')
    expect(scoped[0]?.priority).toBe('urgent')
    expect(scoped.at(-1)?.status).toBe('archived')
  })
})

describe('QA engineering test creation', () => {
  const records = createDemoEngineeringTests(TODAY)

  it('creates a pending test with generated ids, items and an audit timeline', () => {
    const created = createEngineeringTest({
      type: 'drop',
      stage: 'FEP',
      sku: 'RC-9999',
      name: '遥控车样办',
      customer: 'ZURU',
      batch: 'B2612-01',
      quantity: 4,
      source: '工程送测',
      dueDate: addDays(TODAY, 3),
      priority: 'urgent',
      note: '首办验证',
    }, records, 'huakang-a', TODAY)

    expect(created.id).toMatch(/^ET-261130-\d{3}$/)
    expect(records.some(record => record.id === created.id)).toBe(false)
    expect(created.status).toBe('pending')
    expect(created.stage).toBe('FEP')
    expect(created.verdict).toBeNull()
    expect(created.sample.factoryId).toBe('huakang-a')
    expect(created.items).toHaveLength(4)
    expect(created.items.every(item => item.result === null)).toBe(true)
    expect(created.timeline[0]?.action).toBe('创建测试单')
    expect(created.timeline[0]?.note).toBe('首办验证')
    expect(nextReportNo(records, TODAY)).toBe('QAR-261130-001')
  })
})

describe('QA engineering test dates', () => {
  it('uses the Shanghai business date rather than the host date', () => {
    expect(shanghaiToday(new Date('2026-11-29T16:30:00Z'))).toBe('2026-11-30')
    expect(shanghaiToday(new Date('2026-11-29T15:30:00Z'))).toBe('2026-11-29')
    expect(addDays('2026-11-30', 1)).toBe('2026-12-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
  })
})
