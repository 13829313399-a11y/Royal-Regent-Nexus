import { describe, expect, it } from 'vitest'
import { getPositionSuggestions, positionMatchesPosting, positionSuggestionsByDepartment } from '../positionCatalog'

describe('position catalog', () => {
  it('offers multiple department-specific suggestions without restricting free-text positions', () => {
    expect(getPositionSuggestions('engineering')).toContain('工程部技术员')
    expect(getPositionSuggestions('engineering')).toContain('工程师')
    expect(getPositionSuggestions('production')).toContain('啤机技术员')
    expect(getPositionSuggestions('qa')).toContain('QA 检验员')
    expect(getPositionSuggestions('sales-business')).toContain('车间业务跟客')
    expect(getPositionSuggestions('accounting')).toContain('会计主管')
    for (const factory of ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d']) {
      expect(getPositionSuggestions('shipping', factory)).toEqual(['船务管理员'])
      expect(getPositionSuggestions('pmc-warehouse', factory)).not.toContain('船务管理员')
      expect(getPositionSuggestions('warehouse', factory)).not.toContain('船务管理员')
    }
    for (const factory of ['group', 'group-management', 'huakang-c', '']) {
      expect(getPositionSuggestions('shipping', factory)).toEqual([])
    }
    expect(getPositionSuggestions('engineering')).not.toContain('船务管理员')
    expect(Object.entries(positionSuggestionsByDepartment).every(([department, items]) => ['qc', 'shipping'].includes(department) || items.length >= 8)).toBe(true)
  })

  it('reserves the four warehouse suggestions for Huakang C PMC and keeps generic jobs available', () => {
    const names = ['布料仓文员', '布料仓主管', '布料半成品仓文员', '布料半成品仓主管']
    expect(getPositionSuggestions('pmc-warehouse', 'huakang-c').filter(name => name.startsWith('布料'))).toEqual(names)
    for (const [org, dept] of [['huakang-b', 'pmc-warehouse'], ['huakang-c', 'warehouse'], ['', 'pmc-warehouse']] as const) {
      expect(getPositionSuggestions(dept, org).some(name => names.includes(name))).toBe(false)
      expect(positionMatchesPosting('position_semi_warehouse_supervisor', org, dept)).toBe(false)
      expect(positionMatchesPosting('position_warehouse_keeper', org, dept)).toBe(true)
    }
  })

  it('returns no suggestions for an unknown department', () => {
    expect(getPositionSuggestions('unknown-department')).toEqual([])
  })
})
