import { describe, expect, it } from 'vitest'
import { getPositionSuggestions, positionSuggestionsByDepartment } from '../positionCatalog'

describe('position catalog', () => {
  it('offers multiple department-specific suggestions without restricting free-text positions', () => {
    expect(getPositionSuggestions('engineering')).toContain('工程部技术员')
    expect(getPositionSuggestions('engineering')).toContain('工程师')
    expect(getPositionSuggestions('production')).toContain('啤机技术员')
    expect(getPositionSuggestions('qa')).toContain('QA 检验员')
    expect(getPositionSuggestions('sales-business')).toContain('车间业务跟客')
    expect(getPositionSuggestions('accounting')).toContain('会计主管')
    expect(getPositionSuggestions('pmc-warehouse')).toContain('船务管理员')
    expect(getPositionSuggestions('warehouse')).toContain('船务管理员')
    expect(getPositionSuggestions('engineering')).not.toContain('船务管理员')
    expect(Object.entries(positionSuggestionsByDepartment).every(([department, items]) => department === 'qc' || items.length >= 8)).toBe(true)
  })

  it('returns no suggestions for an unknown department', () => {
    expect(getPositionSuggestions('unknown-department')).toEqual([])
  })
})
