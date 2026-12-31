import type { ApplicationScope } from './factory'
import { departments, validDepartment, validSingleLineText, validText, validTransportCount } from './application'
import { transportItemChoices } from './transportStructure'

// Show the explanation in the menus, but keep the original short codes in the sheet.
const resultLabels = new Map([
  ['ACC', 'ACC 合格'], ['Rej', 'Rej 不合格'], ['1CTN', '1CTN 一箱'], ['参考', '参考'], ['待结果', '待结果'],
])
const resultAliases = new Map([...resultLabels].map(([code, label]) => [optionKey(label), optionKey(code)]))
const defaults = {
  reportPrefix: ['QAT', 'Q', 'E', 'W'],
  department: [...departments], customer: ['银辉'], applicant: [], age: ['3+'],
  description: [], tester: [], reviewer: [], result: [...resultLabels.keys()],
  transportItem: [...transportItemChoices], transportSample: [...resultLabels.keys()],
  transportCritical: [], transportMajor: [], transportMinor: [],
}
const ageOrder = new Intl.Collator('zh-CN', { numeric: true })
export type OptionField = keyof typeof defaults

export function splitTransportSample(value: string) {
  const text = value.trim()
  const quantity = text.match(/^[0-9０-９]+/)?.[0] ?? ''
  return { quantity, code: text.slice(quantity.length).trim() }
}

export function validReportPrefix(value: string) {
  // Allow room in K4 for the date and a safe integer sequence.
  return validSingleLineText(value) && value.length <= 32767 - 8 - 16
}

function optionKey(value: string) {
  return value.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase()
}

function isList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string' && optionKey(item))
}

// Store changes to the built-in choices so future additions to the catalog still appear.
export function applicationOptions(scope: ApplicationScope, field: OptionField) {
  const key = `rr.qa.application-options.v1:${scope.factoryId}:${encodeURIComponent(scope.userId)}:${field}`
  const initial = new Map(defaults[field].map(value => [optionKey(value), value]))
  // Sample sizes start with the same codes, but have their own saved choices.
  const usesResultCodes = field === 'result' || field === 'transportSample'
  const isDefectCount = field === 'transportCritical' || field === 'transportMajor' || field === 'transportMinor'

  function labelOf(value: string) {
    return usesResultCodes ? resultLabels.get(value) ?? value : value
  }

  function idFor(value: string) {
    // A line break in B10 can separate two distinct instructions.
    if (field === 'description') return value.trim().replace(/\r\n?/g, '\n')
    const id = optionKey(value)
    return usesResultCodes ? resultAliases.get(id) ?? id : id
  }

  function collectionValue(value: string) {
    if (field !== 'transportSample') return value
    // Keep the built-in “1CTN 一箱” choice intact. Other leading quantities belong to the sheet.
    return initial.get(idFor(value)) ?? splitTransportSample(value).code
  }

  function validationError(value: string) {
    if (field === 'description' && !validText(value)) return '样办描述不能包含无效控制字符或超过 32767 个字符。'
    if (field === 'department' && !validDepartment(value)) return '请填写单行部门名称。'
    if (field === 'reportPrefix' && !validReportPrefix(value)) return '请填写有效的单行报告编号前缀。'
    if (isDefectCount && (!validSingleLineText(value) || !validTransportCount(value))) {
      return '缺陷数请填写 0 或正整数。'
    }
    if ((field === 'transportItem' || field === 'transportSample') && !validSingleLineText(value)) {
      return '请填写有效的单行内容。'
    }
    return ''
  }

  function read() {
    const raw = window.localStorage.getItem(key)
    if (raw === null) return new Map(initial)
    const data = JSON.parse(raw)
    if (!isList(data?.added) || !isList(data?.hidden) || data.added.some(validationError)) throw new Error('选项格式无效')
    const choices = new Map<string, string>()
    for (const value of data.added) choices.set(idFor(value), value)
    const hidden = new Set(data.hidden)
    for (const [id, value] of initial) {
      if (!hidden.has(id) && !choices.has(id)) choices.set(id, value)
    }
    return field === 'age'
      ? new Map([...choices].sort(([a], [b]) => ageOrder.compare(a, b)))
      : choices
  }

  function write(choices: Map<string, string>) {
    const added = [...choices.values()].filter(value => !initial.has(idFor(value)))
    const hidden = [...initial.keys()].filter(id => !choices.has(id))
    if (added.length || hidden.length) window.localStorage.setItem(key, JSON.stringify({ added, hidden }))
    else window.localStorage.removeItem(key)
  }

  function add(name: string) {
    const error = validationError(name)
    if (error) throw new Error(error)
    const choice = collectionValue(name)
    const id = idFor(choice)
    if (!id) throw new Error('选项不能为空')
    const latest = read()
    const existing = latest.get(id)
    if (existing) return existing
    const value = initial.get(id) ?? choice.trim()
    write(new Map([[id, value], ...latest]))
    return value
  }

  function remove(ids: string[]) {
    const latest = read()
    for (const id of ids) latest.delete(id)
    write(latest)
  }

  return { initial, read, add, remove, idFor, labelOf, validationError, isDefectCount, collectionValue }
}
