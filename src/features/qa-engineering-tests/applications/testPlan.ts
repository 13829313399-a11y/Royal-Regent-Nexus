import {
  basePlan, maxTestRows, testId, testNameKey, testRows, validTestPlan,
  type ApplicationForm, type TestEntry, type TestPlan,
} from './application'
import type { ApplicationScope } from './factory'
import { transportStructure } from './transportStructure'

export type TestAction = '添加' | '删除' | '替换'
export type TestSide = 0 | 1
export interface TestEdit { side: TestSide; target?: number; text?: string }

type TestRow = ReturnType<typeof testRows>[number][number]
interface EditError { message: string; edit?: TestEdit }
interface PlanChange { next: TestPlan; removed: Map<number, TestRow>; added: number[] }

function matches(row: TestRow, name: string) {
  const key = testNameKey(name)
  return testNameKey(row.label) === key || testNameKey(row.caption) === key
}

function planKey(scope: ApplicationScope) {
  return 'rr.qa.application-test-plan.v1:' + scope.factoryId + ':' + encodeURIComponent(scope.userId)
}

export function readTestPlan(scope: ApplicationScope): TestPlan | undefined {
  const raw = window.localStorage.getItem(planKey(scope))
  if (raw === null) return
  const plan: unknown = JSON.parse(raw)
  if (!validTestPlan(plan)) throw new Error('测试项目清单格式无效。')
  return plan
}

// Resolve every old row before assigning new names or IDs. This makes swaps
// independent of selection order and never touches data outside the batch.
function preparePlan(current: TestPlan, action: TestAction, edits: TestEdit[], source?: Map<number, TestRow>): PlanChange | EditError {
  const rows = testRows(current)
  const removed = new Map<number, TestRow>()
  const targets = new Map<TestEdit, number>()
  if (action !== '添加') {
    for (const edit of edits) {
      // Old sheets and toy extras can reuse custom IDs for unrelated names.
      const old = source?.get(edit.target!)
      const row = rows[edit.side]!.find(item => old ? matches(item, old.label) : item.id === edit.target)
      if (source && !row) continue
      if (!row || removed.has(row.id)) return { message: '请重新选择要' + action + '的测试项目。', edit }
      removed.set(row.id, row)
      targets.set(edit, row.id)
    }
  }

  const kept = rows.map(group => group.filter(row => !removed.has(row.id)))
  const used = new Set(kept.flat().map(row => row.id))
  const names = kept.map(group => new Set(group.flatMap(row => [testNameKey(row.label), testNameKey(row.caption)])))
  const catalog = testRows()
  const replacements = new Map<number, TestEntry>()
  const appended: TestPlan = [[], []]
  const added: number[] = []
  const counts = [kept[0]!.length, kept[1]!.length] as [number, number]
  if (action !== '删除') {
    for (const edit of edits) {
      const { side } = edit
      const name = edit.text?.trim()
      const target = targets.get(edit)
      if (!name) return { message: '请填写项目名称。', edit }
      if (name.length > 60) return { message: '每个项目名称最多 60 个字符。', edit }
      const original = catalog[side]!.find(row => matches(row, name))
      const keys = (original ? [original.label, original.caption] : [name]).map(testNameKey)
      if (keys.some(key => names[side]!.has(key))) {
        if (source) continue // Already present in the latest defaults.
        return { message: '本栏已有同名项目「' + name + '」，请修改后再确认。', edit }
      }
      if (target && matches(removed.get(target)!, name)) return { message: '新名称与原项目同名，请修改。', edit }
      if (counts[side] >= maxTestRows) return { message: '每栏最多 ' + maxTestRows + ' 项，请减少添加数量。', edit }
      counts[side]++
      keys.forEach(key => names[side]!.add(key))
      let id = original?.id ?? 65
      while (used.has(id)) id++
      used.add(id)
      added.push(id)
      const entry = original ? original.id : { id, name }
      if (target) replacements.set(target, entry)
      else appended[side].push(entry)
    }
  }
  function column(side: TestSide) {
    const entries: TestEntry[] = []
    for (const entry of current[side]) {
      const id = testId(entry)
      const next = removed.has(id) ? replacements.get(id) : entry
      if (next !== undefined) entries.push(next)
    }
    return entries.concat(appended[side])
  }
  const next: TestPlan = [column(0), column(1)]
  if (!validTestPlan(next)) return { message: '项目名称无效或重复，请检查后重试。' }
  return { next, removed, added }
}

// Validate both lists, then commit the defaults in a single write before
// mutating the live form. Toy presets edit the draft alone.
export function changeTests(form: ApplicationForm, action: TestAction, edits: TestEdit[], scope?: ApplicationScope): EditError | undefined {
  if (!edits.length) return { message: '请先选择或填写测试项目。' }
  const draft = preparePlan(form.testPlan ?? basePlan, action, edits)
  if ('message' in draft) return draft
  if (scope) {
    try {
      const current = readTestPlan(scope) ?? basePlan
      const saved = preparePlan(current, action, edits, draft.removed)
      if ('message' in saved) return { ...saved, message: '新申请清单未更新。' + saved.message }
      if (saved.removed.size || saved.added.length) window.localStorage.setItem(planKey(scope), JSON.stringify(saved.next))
    } catch {
      return { message: '未能保存测试项目，当前申请单未更改。请检查浏览器本地存储后重试。' }
    }
  }

  if (draft.removed.size) {
    form.items = form.items.filter(id => !draft.removed.has(id))
    // Replacement tests can reuse a custom ID. Don't hide the new test on the appendix.
    if (form.transportOmitted) {
      const removed = new Set([...draft.removed.keys()].map(id => 'test:' + id))
      form.transportOmitted = form.transportOmitted.filter(key => !removed.has(key))
      if (!form.transportOmitted.length) delete form.transportOmitted
    }
    // Detach inserted rows and drop affected merges before a removed ID can
    // be reused by a replacement test.
    if (form.transportRows?.length || form.transportMerges?.length) {
      const layout = transportStructure(form, testRows(form.testPlan).flat())
      if (layout.rows.length) form.transportRows = layout.rows
      if (layout.merges.length) form.transportMerges = layout.merges
      else delete form.transportMerges
    }
    for (const row of draft.removed.values()) {
      delete form.samples[row.sample]
      delete form.results[row.result]
      delete form.transport?.['test:' + row.id]
      if (row.other) form[row.other] = ''
    }
  }
  form.testPlan = draft.next
  if (draft.added.length) form.items = [...form.items, ...draft.added]
}

export function changeTest(form: ApplicationForm, side: TestSide, action: TestAction, target: number, text: string, scope?: ApplicationScope) {
  return changeTests(form, action, [{ side, target, text }], scope)?.message ?? ''
}
