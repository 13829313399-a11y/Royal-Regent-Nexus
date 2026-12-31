import type { ApplicationScope } from './factory'
import {
  basePlan, maxTestRows, otherSafetyId, reliabilityTests, safetyTests, stages, standards, testGroups, testNameKey, testRows, toyTestItems,
  hasTransportDetails, validTestPlan, type ApplicationForm, type BuiltInToyType, type TestPlan, type ToyType,
} from './application'
import { changeTest, type TestSide } from './testPlan'

// Both free-text 其它 rows are filled on the individual application.
const safety = safetyTests.filter(([id]) => id !== otherSafetyId)
const reliability = reliabilityTests.filter(([, label]) => !['生熟度', '温升', '其它'].includes(label))

// Built-in types link matching names across columns. User-defined types start
// empty and address each WPS row independently, even for namesakes.
function makeCatalog(type?: BuiltInToyType) {
  const defaults = new Set<number>(type ? toyTestItems[type].map(([id]) => id) : [])
  function choices(tests: readonly (readonly [number, string, string])[]) {
    return tests.map(([id, label, english]) => ({
      id, label, english, fixed: defaults.has(id),
      choiceId: type ? reliability.find(([, name]) => name === label)?.[0] ?? id : id,
    }))
  }
  const groups = [
    { side: 0, title: '安全性测试', items: choices(safety) },
    { side: 1, title: '可靠性测试', items: choices(reliability) },
  ] as const
  const optional = [...groups[1].items, ...groups[0].items].filter(item => !item.fixed)
  const storedOrder = [...new Set(optional.map(item => item.choiceId))]
  return { groups, optional, storedOrder }
}

const functionalCatalog = makeCatalog('功能玩具')
export const customCatalog = makeCatalog()
export function toyCatalog(type: ToyType) {
  if (typeof type !== 'string') return customCatalog
  return type === '功能玩具' ? functionalCatalog : makeCatalog(type)
}
type Catalog = ReturnType<typeof makeCatalog>

export interface CustomExtra {
  side: TestSide
  name: string
  checked: boolean
}

export interface FunctionalExtras {
  ids: number[]
  custom: CustomExtra[]
  hidden: number[]
  stage?: string
  standards?: string[]
}

// Hidden entries use individual sheet IDs. A shared choice (压力、屈曲、寿命)
// remains active only for the side(s) still included in the list.
function normalize(value: unknown, hidden: number[], { optional, storedOrder }: Catalog) {
  if (!Array.isArray(value)) throw new Error('加测项目格式无效')
  const selected = new Set(optional.filter(item => value.includes(item.id)).map(item => item.choiceId))
  const visible = new Set(optional.filter(item => !hidden.includes(item.id)).map(item => item.choiceId))
  return storedOrder.filter(id => selected.has(id) && visible.has(id))
}

export function preferences(value: FunctionalExtras, catalog: Catalog): FunctionalExtras {
  const { ids, custom, hidden: removed = [], stage, standards: selected } = value
  if (!validCustom(custom) || !Array.isArray(removed)) throw new Error('加测项目格式无效')
  const hidden = catalog.optional.filter(item => removed.includes(item.id)).map(item => item.id)
  const result: FunctionalExtras = { ids: normalize(ids, hidden, catalog), custom, hidden }
  if (stages.some(name => name === stage)) result.stage = stage
  if (Array.isArray(selected)) {
    const choices = standards.filter(name => selected.includes(name))
    if (choices.length) result.standards = choices
  }
  return result
}

export function hideOriginalExtra(draft: FunctionalExtras, id: number, catalog = functionalCatalog) {
  if (!catalog.optional.some(item => item.id === id) || draft.hidden.includes(id)) return
  draft.hidden.push(id)
  draft.ids = normalize(draft.ids, draft.hidden, catalog)
}

// Preferences carry names, never the temporary control IDs of an individual workbook.
function validCustom(items: unknown): items is CustomExtra[] {
  if (!Array.isArray(items) || items.length > 2 * maxTestRows) return false
  const plan: TestPlan = [[...basePlan[0]], [...basePlan[1]]]
  for (const [index, item] of items.entries()) {
    if (!item || (item.side !== 0 && item.side !== 1) || typeof item.checked !== 'boolean') return false
    plan[item.side as TestSide].push({ id: 65 + index, name: item.name })
  }
  return validTestPlan(plan)
}

export function addCustomExtra(items: CustomExtra[], side: TestSide, text: string) {
  const name = text.trim()
  if (!name) return '请填写测试项目名称。'
  if (items.filter(item => item.side === side).length + basePlan[side].length >= maxTestRows) return '本栏项目已满。'
  const item = { side, name, checked: true }
  if (!validCustom([...items, item])) return '本栏已有同名项目或名称无效，请换一个名称。'
  items.push(item)
  return ''
}

export function functionalToyExtras(scope: ApplicationScope, type: BuiltInToyType = '功能玩具') {
  const catalog = toyCatalog(type)
  // Keep the original key so existing functional toy selections work without migration.
  const key = type === '功能玩具'
    ? 'rr.qa.functional-toy-extras.v1:' + scope.factoryId + ':' + encodeURIComponent(scope.userId)
    : 'rr.qa.toy-extras.v1:' + scope.factoryId + ':' + type + ':' + encodeURIComponent(scope.userId)
  return {
    read(): FunctionalExtras {
      const raw = window.localStorage.getItem(key)
      const data = raw === null ? [] : JSON.parse(raw)
      return preferences(Array.isArray(data) ? { ids: data, custom: [], hidden: [] } : data, catalog)
    },
    save(value: FunctionalExtras | number[], custom: CustomExtra[] = [], hidden: number[] = []): FunctionalExtras {
      const additions = preferences(Array.isArray(value) ? { ids: value, custom, hidden } : value, catalog)
      if (additions.custom.length || additions.hidden.length || additions.stage || additions.standards?.length) {
        window.localStorage.setItem(key, JSON.stringify(additions))
      } else if (additions.ids.length) window.localStorage.setItem(key, JSON.stringify(additions.ids))
      else window.localStorage.removeItem(key)
      return additions
    },
  }
}

// Only retract rows created by this preset in this draft. Rows in imported/saved
// documents, manually selected rows and rows with measurements belong to the form.
export function syncCustomExtras(form: ApplicationForm, custom: CustomExtra[], added: Set<number>) {
  const wanted = custom.filter(item => item.checked)
  const matches = (item: CustomExtra, row: { side: number; label: string }) =>
    row.side === item.side && testNameKey(row.label) === testNameKey(item.name)
  const rows = testRows(form.testPlan).flat()
  for (const row of rows) {
    if (!added.has(row.id) || wanted.some(item => matches(item, row))) continue
    added.delete(row.id)
    if (!form.samples[row.sample] && !form.results[row.result] && !hasTransportDetails(form, row.id)) {
      changeTest(form, row.side as TestSide, '删除', row.id, '')
    }
  }
  const existing: (readonly [number, string, string])[] = []
  const skipped: string[] = []
  for (const item of wanted) {
    const row = rows.find(row => matches(item, row))
    if (row) existing.push([row.id, row.label, row.sample])
    else if (changeTest(form, item.side, '添加', 0, item.name)) skipped.push(item.name)
    else added.add(form.items.at(-1)!)
  }
  return { existing, skipped }
}

export function extraToyRows(ids: number[], hidden: number[] = [], catalog = functionalCatalog) {
  const selected = new Set(normalize(ids, hidden, catalog))
  const rows = new Set(catalog.optional.filter(item => selected.has(item.choiceId) && !hidden.includes(item.id)).map(item => item.id))
  return [...testGroups[0].items, ...testGroups[1].items].filter(([id]) => rows.has(id))
}
